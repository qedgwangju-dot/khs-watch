#!/usr/bin/env python3
"""Memory spot/contract/DRAM-HBM capacity web watch for Telegram alerts.

The watcher is intentionally conservative:
- scans multiple Google News RSS queries in Korean and English,
- directly scans TrendForce Memory & Storage research pages so paid research summaries are not missed,
- scores only memory-supply/price/capacity items,
- explicitly watches DRAM wafer-start, greenfield fab and ramp-up signals,
- translates and polishes English alert titles into natural Korean,
- preserves uncertainty such as report/likely/expected instead of overstating it,
- keeps the full Korean alert sentence without character-level truncation,
- stays silent when there is no new meaningful change,
- deduplicates by normalized title/source,
- emits a compact Telegram alert only for new meaningful items.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import pathlib
import re
import time
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import currency_krw_guard

try:
    from googlenewsdecoder import gnewsdecoder
except Exception:  # pragma: no cover - optional runtime dependency
    gnewsdecoder = None

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "data" / "memory_spot_cycle_watch_state.json"
OUT_DIR = ROOT / "out"
PENDING_PATH = OUT_DIR / "memory_spot_cycle_watch_pending_state.json"
ALERT_PATH = OUT_DIR / "memory_spot_cycle_watch_telegram.txt"
STATUS_PATH = OUT_DIR / "memory_spot_cycle_watch_status.md"
KST = ZoneInfo("Asia/Seoul")
TREND_RESEARCH_URL = "https://www.trendforce.com/research/memory-storage"
HBM_MARKET_PRICE_TRACK_VERSION = 2
HBM_MARKET_ALERT_FORMAT_VERSION = 2
HBM_MARKET_PRICE_BASELINE = {
    "period": "2027",
    "blended_asp_yoy_pct": 121.0,
    "eight_hi_premium_min_pct": 10.0,
    "eight_hi_premium_max_pct": 20.0,
    "mainstream_layers": 8,
    "source": "TrendForce",
    "source_url": "https://www.trendforce.com/presscenter/news/20260929-13255.html",
    "research_reference_url": "https://www.trendforce.com/research/download/RP260922FJ3",
    "secondary_source_url": "https://biz.chosun.com/it-science/ict/2026/09/29/4EV5Z6JAR5GCPG7DR7ZBBFMJUQ/",
    "source_rank": 3,
    "as_of": "2026-09-29",
}
NAND_DIVERGENCE_TRACK_VERSION = 2
NAND_DIVERGENCE_BASELINE = {
    "enterprise_direction": "up",
    "consumer_direction": "weak",
    "enterprise_ssd_q4_min_pct": 23.0,
    "enterprise_ssd_q4_max_pct": 28.0,
    "overall_nand_q4_min_pct": 15.0,
    "overall_nand_q4_max_pct": 20.0,
    "essd_bit_demand_yoy_min_pct": 80.0,
    "incremental_supply_mostly_committed": True,
    "qlc_capacity_expansion": True,
    "pcie6_adoption_ramping": True,
    "kv_cache_qlc": True,
    "new_nand_capacity_start_year": 2027,
    "new_nand_capacity_end_year": 2028,
    "trendforce_nand_easing_year": 2027,
    "trendforce_nand_easing_half": "2H",
    "secondary_industry_new_fab_earliest_year": 2028,
    "secondary_industry_new_fab_timeline_official": False,
    "secondary_fab_timeline_source_kind": "뉴시스 업계 관계자 익명 발언 · TrendForce 공식 가이던스 아님",
    "secondary_fab_timeline_source_url": "https://www.newsis.com/view/NISX20261002_0003812363",
    "source": "TrendForce",
    "source_url": "https://www.trendforce.com/presscenter/news/20260930-13258.html",
    "research_url": "https://www.trendforce.com/research/download/RP260924PL",
    "capacity_source_url": "https://www.trendforce.com/research/download/RP260819HW",
    "easing_source_url": "https://www.trendforce.com/presscenter/news/20260721-13148.html",
    "secondary_source_url": "https://www.newsis.com/view/NISX20261002_0003812363",
    "source_rank": 3,
    "as_of": "2026-09-30",
}
RECLAIMED_MEMORY_TRACK_VERSION = 1
RECLAIMED_MEMORY_BASELINE = {
    "used_phone_chip_trade_reported": True,
    "smartphone_brand_procurement_reported": True,
    "smartphone_brand_procurement_official_confirmed": False,
    "reported_chip_cost_increase_cny": 500,
    "reported_shenzhen_oem_subsidy_cny": 300,
    "shenzhen_oem_subsidy_official_confirmed": False,
    "source": "TechNews 익명 취재·TrendForce News 재인용",
    "source_kind": "중국 일부 저가폰 제조사 조달·칩당 원가·선전시 제조사 보조금은 업체·정부 공식 미확인",
    "source_url": "https://technews.tw/2026/10/16/smartphone-memory-huaqiangbei/",
    "secondary_source_url": "https://www.trendforce.com/news/2026/10/19/news-chinese-phone-makers-eye-salvaged-memory-as-chip-prices-reportedly-rise-by-up-to-rmb-500-per-unit/",
    "history_source_url": "https://www.digitimes.com/news/a20260331PD221/china-mobile-phone-recycling-chip-shortage.html",
    "government_consumer_policy_url": "https://www.ndrc.gov.cn/xxgk/zcfb/tz/202512/t20251230_1402851.html",
    "source_rank": 2,
    "as_of": "2026-10-19",
}
TREND_4Q26_REVISION_TRACK_VERSION = 1
TREND_4Q26_PRIOR_BASELINE = {
    "conventional_dram_min_pct": 3.0,
    "conventional_dram_max_pct": 8.0,
    "overall_nand_min_pct": 0.0,
    "overall_nand_max_pct": 5.0,
    "enterprise_ssd_min_pct": None,
    "enterprise_ssd_max_pct": None,
    "as_of": "2026-07",
    "source": "TrendForce 4Q26 전망 인용치",
    "source_kind": "사용자 제공 기준 + Hilo Research의 TrendForce 인용치 교차확인",
    "source_url": "https://www.xxquant.com/en/institution/institutional-research/563f46f4ba78971a405d0778f6817cd8",
    "source_rank": 2,
}
TREND_4Q26_CURRENT_BASELINE = {
    "conventional_dram_min_pct": 10.0,
    "conventional_dram_max_pct": 15.0,
    "overall_nand_min_pct": 15.0,
    "overall_nand_max_pct": 20.0,
    "enterprise_ssd_min_pct": 23.0,
    "enterprise_ssd_max_pct": 28.0,
    "as_of": "2026-09-30",
    "source": "TrendForce",
    "source_kind": "공식 보도자료·리서치 공개 페이지",
    "source_url": "https://www.trendforce.com/presscenter/news/20260930-13258.html",
    "research_url": "https://www.trendforce.com/research/download/RP260924PL",
    "source_rank": 3,
}
TREND_3Q4Q_PACE_TRACK_VERSION = 1
TREND_3Q4Q_PACE_BASELINE = {
    "q3_conventional_dram_min_pct": 13.0,
    "q3_conventional_dram_max_pct": 18.0,
    "q4_conventional_dram_min_pct": 10.0,
    "q4_conventional_dram_max_pct": 15.0,
    "q3_hbm_blended_min_pct": 8.0,
    "q3_hbm_blended_max_pct": 13.0,
    "q4_hbm_blended_min_pct": 15.0,
    "q4_hbm_blended_max_pct": 20.0,
    "q3_total_nand_min_pct": 18.0,
    "q3_total_nand_max_pct": 23.0,
    "q4_total_nand_min_pct": 15.0,
    "q4_total_nand_max_pct": 20.0,
    "q4_enterprise_ssd_min_pct": 23.0,
    "q4_enterprise_ssd_max_pct": 28.0,
    "as_of": "2026-09",
    "source": "TrendForce",
    "source_kind": "사용자 제공 TrendForce Sep. 2026 표 + 2026-09-30 공식 4Q26 보도자료 교차확인",
    "source_url": "https://www.trendforce.com/presscenter/news/20260930-13258.html",
    "research_url": "https://www.trendforce.com/research/download/RP260924PL",
    "source_rank": 3,
}
LEGACY_DRAM_TRACK_VERSION = 1
BERNSTEIN_MEMORY_CYCLE_TRACK_VERSION = 1
BERNSTEIN_MEMORY_CYCLE_BASELINE = {
    "q3_2026_price_band": "mid-teens~20%",
    "q4_2026_price_band": "high-single-digit",
    "shortage_through_year": 2027,
    "normalization_year": 2028,
    "lta_caps_price_increases": True,
    "source": "Bernstein via Investing.com",
    "source_url": "https://au.investing.com/news/stock-market-news/bernstein-sees-samsung-gaining-hbm-share-cuts-sk-hynix-target-4664570",
    "source_rank": 2,
    "as_of": "2026-09-30",
}
KOREA_MEMORY_EARNINGS_TRACK_VERSION = 1
KOREA_MEMORY_EARNINGS_BASELINE = {
    "current_year": 2026,
    "current_combined_op_krw_trn": 640.0,
    "current_samsung_op_krw_trn": 380.0,
    "current_skhynix_op_krw_trn": 260.0,
    "next_year": 2027,
    "next_combined_op_krw_trn": 950.0,
    "next_samsung_op_krw_trn": 550.0,
    "next_skhynix_op_krw_trn": 400.0,
    "implied_growth_pct": 48.4375,
    "hbm_asp_yoy_pct": 121.0,
    "current_driver": "범용 DRAM",
    "next_driver": "HBM 가격·제품혼합 확대",
    "source": "BusinessPost",
    "source_kind": "BusinessPost가 FnGuide 컨센서스와 TrendForce 전망을 인용한 2차 보도",
    "source_url": "https://www.businesspost.co.kr/BP?command=article_view&num=448333",
    "trendforce_url": "https://www.trendforce.com/presscenter/news/20260929-13255.html",
    "as_of": "2026-09-30",
    "source_rank": 2,
}
MICRON_SUPPLY_COMMITMENT_TRACK_VERSION = 4
MICRON_SUPPLY_COMMITMENT_BASELINE = {
    "commitment_year": 2027,
    "output_committed_min_pct": 75.0,
    "sca_count": 26,
    "sca_revenue_share_2030_pct": 35.0,
    "sca_pricing_framework_pct": 75.0,
    "sca_end_year": 2031,
    "rpo_usd_bn": 150.0,
    "customer_commitments_usd_bn": 32.0,
    "fq1_27_revenue_usd_bn": 61.5,
    "fq1_27_non_gaap_gm_pct": 86.25,
    "fq1_27_non_gaap_opex_usd_bn": 2.06,
    "fq1_27_implied_op_usd_bn": 50.98,
    "memory_shortage_through_year": 2028,
    "nand_shortage_through_year": 2028,
    "supply_tighter_2027_2028": True,
    "source": "Micron Q4 FY2026 call + official earnings release",
    "source_kind": "경영진 컨퍼런스콜 발언 재전사 + Micron 공식 실적자료 교차확인",
    "source_url": "https://www.investing.com/news/transcripts/earnings-call-transcript-micron-tops-q4-2026-estimates-as-demand-stays-hot-93CH-4925992",
    "official_context_url": "https://investors.micron.com/news/press-release/2026/Micron-Technology-Inc--Reports-Record-Fiscal-Fourth-Quarter-and-Full-Year-2026-Results/default.aspx",
    "as_of": "2026-10-03",
    "source_rank": 2,
}
DGX_SPARK_MEMORY_PRICE_TRACK_VERSION = 2
DGX_SPARK_MEMORY_PRICE_BASELINE = {
    "sku_64_memory_gb": 64,
    "sku_64_price_usd": 4999.0,
    "sku_64_price_official_confirmed": True,
    "sku_64_available_date": "2026-10-23",
    "sku_64_model_limit_b": 100.0,
    "sku_128_memory_gb": 128,
    "sku_128_fe_price_usd": 6950.0,
    "sku_128_fe_price_official_confirmed": False,
    "sku_128_fe_price_source_kind": "신뢰보도 확인 · NVIDIA 공개 현재가 페이지 직접 확인 전",
    "sku_128_fe_price_source_url": "https://www.theregister.com/systems/2026/10/02/nvidia-debuts-4999-dgx-spark-with-half-the-ram-and-storage-amid-memory-crunch/5300622",
    "sku_128_prior_price_usd": 4699.0,
    "sku_128_prior_price_official_confirmed": True,
    "sku_128_launch_price_usd": 3999.0,
    "cluster_units": 2,
    "cluster_memory_gb": 128,
    "cluster_model_limit_b": 200.0,
    "cluster_speedup_x": 1.7,
    "cluster_speedup_benchmark": "Qwen 3.8 27B",
    "cluster_interconnect_gbps": 200,
    "memory_type": "LPDDR5X unified memory",
    "memory_supply_cost_pressure": True,
    "memory_supply_cost_pressure_official_scope": "2026-02-25 공식 $3,999→$4,699 MSRP 인상 원인으로 메모리 공급제약 확인",
    "current_6950_cause_official_confirmed": False,
    "oem_only_64gb": True,
    "oem_partner_count": 6,
    "oem_partners": "Acer, ASUS, Dell, Gigabyte, HP, MSI",
    "source": "NVIDIA",
    "source_kind": "NVIDIA 공식 64GB 발표 + NVIDIA 공식 2026-02 가격변경 공지; $6,950 현행가는 별도 신뢰보도",
    "source_url": "https://blogs.nvidia.com/blog/local-ai-dgx-spark-64gb-sync/",
    "secondary_source_url": "https://www.theregister.com/systems/2026/10/02/nvidia-debuts-4999-dgx-spark-with-half-the-ram-and-storage-amid-memory-crunch/5300622",
    "prior_price_source_url": "https://forums.developer.nvidia.com/t/2-23-2026-price-change-announcement/361713",
    "as_of": "2026-10-02",
    "source_rank": 3,
}

GOLDMAN_STRUCTURAL_MEMORY_TRACK_VERSION = 1
GOLDMAN_STRUCTURAL_MEMORY_BASELINE = {
    "token_consumption_2030_x": 24.0,
    "token_consumption_2030_monthly_quadrillion": 120.0,
    "token_forecast_official_confirmed": True,
    "dram_undersupply_2026_pct": 5.0,
    "dram_undersupply_2027_pct": 5.9,
    "dram_undersupply_2028_pct": 3.9,
    "nand_undersupply_2026_pct": 4.4,
    "nand_undersupply_2027_pct": 4.6,
    "nand_undersupply_2028_pct": 3.0,
    "undersupply_2029_2030_likely": True,
    "undersupply_2029_2030_official_public_confirmed": False,
    "token_source": "Goldman Sachs Research",
    "token_source_kind": "Goldman Sachs 공식 공개자료",
    "token_source_url": "https://www.goldmansachs.com/insights/articles/ai-agents-forecast-to-boost-tech-cash-flow-as-usage-soars",
    "deficit_source": "Goldman Sachs Research chart reproduced in user-provided Exhibit 19 screenshot",
    "deficit_source_kind": "사용자 제공 Goldman Sachs Exhibit 19 캡처 + 복수 2차 리포트 해설의 2026E~2028E 숫자 교차확인",
    "deficit_source_url": "https://www.xxquant.com/en/institution/institutional-research/e4559cb64799383337f1531cfa347ef3",
    "secondary_source_url": "https://www.macrostream.ai/articles/6a1d0385e33ff44036068221",
    "as_of": "2026-10-05",
    "source": "Goldman Sachs Research + secondary reproductions",
    "source_rank": 2,
}

YMTC_NAND_DURATION_TRACK_VERSION = 2
YMTC_NAND_DURATION_BASELINE = {
    "shortage_scope": "global memory (YMTC 익명 직원 발언; NAND 전용 공식 전망으로 해석 금지)",
    "shortage_through_year": 2029,
    "shortage_duration_years_from_2026": 3,
    "shortage_official_guidance": False,
    "anonymous_employee_source": True,
    "price_increase_reported": True,
    "capacity_shift_high_margin_reported": True,
    "q2_2026_nand_shipment_share_pct": 14.0,
    "q2_2026_nand_shipment_rank": 3,
    "q2_2026_essd_bit_share_pct": 48.0,
    "q2_2025_essd_bit_share_pct": 26.0,
    "consumer_nand_supply_short": True,
    "trendforce_nand_easing_year": 2027,
    "trendforce_nand_easing_half": "2H",
    "trendforce_2026_nand_deficit_min_pct": 4.0,
    "trendforce_2026_nand_deficit_max_pct": 5.0,
    "trendforce_china_nand_bit_output_share_2027_pct": 19.0,
    "micron_memory_tight_through_year": 2028,
    "source": "The Wire China / YMTC 익명 직원",
    "source_kind": "The Wire China 원문 공개영역 + 복수 2차 재인용; 회사 공식 가이던스 아님",
    "source_url": "https://www.thewirechina.com/2026/10/04/the-survivor/",
    "secondary_source_url": "https://www.tweaktown.com/news/113914/chinas-ymtc-raises-chip-prices-as-it-braces-for-three-more-years-of-memory-shortages/index.html",
    "counterpoint_url": "https://counterpointresearch.com/default.htm/insights/server-led-essds-hit-48-percent-of-nand-shipments",
    "trendforce_url": "https://www.trendforce.com/presscenter/news/20260721-13148.html",
    "as_of": "2026-10-06",
    "source_rank": 3,
}

PC_NOTEBOOK_DEMAND_TRACK_VERSION = 1
PC_NOTEBOOK_DEMAND_BASELINE = {
    "as_of": "2026-10-08",
    "notebook_2026_shipment_yoy_pct": -9.4,
    "notebook_2027_base_outlook": "low_single_digit_decline",
    "notebook_2027_downside_outlook": "high_single_digit_decline",
    "cpu_dram_ssd_bom_share_q1_2025_pct": 45.0,
    "cpu_dram_ssd_bom_share_q3_2026_pct": 68.0,
    "reference_notebook_msrp_usd": 900.0,
    "cpu_supply_status": "improving",
    "pc_dram_supply_status": "tight",
    "low_cost_inventory_depletion_risk": True,
    "source": "TrendForce",
    "source_url": "https://www.trendforce.com/presscenter/news/20261008-13264.html",
    "prior_source_url": "https://www.trendforce.com/presscenter/news/20260904-13217.html",
    "source_kind": "TrendForce 10월 8일 2027년 전망·9월 4일 2026년 전망(각각 공식자료)",
    "source_rank": 3,
}

CHINA_DRAM_CYCLE_TRACK_VERSION = 1
CHINA_DRAM_CYCLE_BASELINE = {
    "as_of": "2026-10-13",
    "ark_traditional_memory_stance": "avoid_reported",
    "ark_actual_20261013_memory_sale_status": "unverified",
    "ark_ai_productivity_view": "positive_reported",
    "cxmt_g5_lpddr5x_official_mass_production": True,
    "cxmt_4f2_rdimm_target_year": 2026,
    "cxmt_4f2_rdimm_official_mass_production": False,
    "cxmt_hbm3_official_customer_qualification": False,
    "cxmt_now_wafer_per_month_industry_est": 320000,
    "cxmt_2027_wafer_per_month_industry_est": 420000,
    "cxmt_capacity_estimate_official": False,
    "cxmt_apple_discount_refusal_first_report_date": "2026-08-05",
    "cxmt_apple_discount_refusal_official_confirmed": False,
    "cxmt_taiwan_ddr5_refusal_press_reported": True,
    "cxmt_taiwan_ddr5_customer_named": False,
    "cxmt_taiwan_ddr5_refusal_official_confirmed": False,
    "cxmt_domestic_allocation_policy_official_confirmed": False,
    "cxmt_taiwan_ddr5_press_root": "https://wccftech.com/cxmt-dram-pricing-apple-china-self-sufficiency/",
    "cxmt_taiwan_ddr5_syndication": "https://finance.ifeng.com/c/8xX3tRT7vfr",
    "cxmt_lpddr6_xiaomi_18fold_official_mass_production": True,
    "cxmt_lpddr6_16gb_source": "https://www.cxmt.com/en/news/info_21.html",
    "cxmt_overseas_ddr5_refusal_status": "단일 정보원 업계 보도, 익명 대만 업체 및 거절 사유 미확인",
    "ark_quote_url": "https://www.stheadline.com/realtime-finance/3625651/",
    "cxmt_g5_official_url": "https://www.cxmt.com/en/news/info_22.html",
    "cxmt_4f2_report_url": "https://www.trendforce.com/news/2026/10/12/news-cxmt-accelerates-4f%C2%B2-dram-push-eyes-year-end-server-ddr5-rdimm-launch/",
    "cxmt_capacity_report_url": "https://www.trendforce.com/news/2026/09/24/news-cxmt-ymtc-ramp-memory-capacity-but-chinas-ai-cloud-boom-could-soak-up-new-supply-through-2027/",
    "cxmt_hbm_stage_report_url": "https://www.trendforce.com/research/download/RP260120JO3",
    "source_kind": "ARK 홍콩 발언은 Bloomberg 재인용 · CXMT G5는 공식 양산 · 4F²/증설치는 보도·전망",
    "source": "ARK 발언 재보도·CXMT 공식·TrendForce 업계 인용",
    "source_rank": 2,
}

RUSSIA_MEMORY_IMPORT_TRACK_VERSION = 1
RUSSIA_MEMORY_IMPORT_BASELINE = {
    "stage": "working_group_discussion",
    "brand_scope": "Samsung, SK hynix / Hynix",
    "server_customs_code": "8471 49 000 0",
    "storage_customs_code": "8471 70",
    "separate_memory_chip_codes": True,
    "order_number": "4769",
    "order_signed_date": "2025-09-26",
    "server_storage_restriction_effective_date": "2026-05-27",
    "official_restoration_confirmed": False,
    "commercial_supply_confirmed": False,
    "news_source": "Forbes 취재 재인용·러시아 AI 실무그룹 논의",
    "news_url": "https://www.cnews.ru/news/top/2026-10-20_vlasti_zakrutili_gajki_i",
    "ministry_source": "Interfax 러시아 산업통상부 설명",
    "ministry_url": "https://www.interfax.ru/1092170",
    "legal_reference_url": "https://www.kontur-extern.ru/info/normativ/document/1/502969-prikaz-minpromtorga-rf-ot-26-09-2025-n-4769",
    "source_kind": "비공식 논의·공식 개정령 미확인",
}

TREND_PINNED_PRESS_URLS = [
    "https://www.trendforce.com/presscenter/news/20261106-13297.html",
    "https://www.trendforce.com/presscenter/news/20261008-13264.html",
    "https://www.trendforce.com/presscenter/news/20260930-13258.html",
    "https://www.trendforce.com/presscenter/news/20260929-13255.html",
]
TREND_PINNED_REPORT_URLS = [
    "https://www.trendforce.com/research/download/RP261105BM",
    # Seed the latest quarterly forecast explicitly; it is removed naturally by the
    # rolling cutoff once stale, but guarantees paid-research summaries are not missed
    # when TrendForce listing HTML/search indexing changes.
    "https://www.trendforce.com/research/download/RP260924PL",
    "https://www.trendforce.com/research/download/RP260922FJ3",
]
TREND_SEARCH_QUERIES = [
    'site:trendforce.com/presscenter/news reballed smartphone memory penetration',
    'site:trendforce.com/research/download China enterprise SSD procurement North America',
    'site:trendforce.com/presscenter/news notebook shipments 2027 CPU DRAM SSD cost demand',
    'site:trendforce.com/research/download "Memory Price Forecast" DRAM NAND',
    'site:trendforce.com/research/download "DRAM Market Bulletin" TrendForce',
    'site:trendforce.com/research/download "NAND Flash Market Bulletin" TrendForce',
    'site:trendforce.com/research/download "HBM Market Bulletin" TrendForce',
    'site:trendforce.com/research/download QLC enterprise SSD KV cache TrendForce',
    'site:trendforce.com 4Q26 Conventional DRAM 10 15 NAND 15 20 Enterprise SSD 23 28',
    'site:trendforce.com 4Q26 memory price forecast revised DRAM NAND enterprise SSD',
    'site:trendforce.com/presscenter/news "AI server shipment growth" forecast',
    'site:trendforce.com/presscenter/news DRAM NAND contract price quarterly forecast',
    'site:trendforce.com/presscenter/news enterprise SSD NAND revenue ranking',
]

QUERIES = [
    ("ko", '캐시 우드 ARK 중국 CXMT DRAM 메모리 공급과잉 홍콩 10월 13일'),
    ("ko", '창신메모리 CXMT 4F² 서버 DDR5 RDIMM 실제 양산 고객 검증 2027'),
    ("ko", 'CXMT DRAM 웨이퍼 월 생산능력 2027 32만 42만 4F2'),
    ("ko", '러시아 병행수입 삼성전자 SK하이닉스 서버 SSD 4769 산업통상부 승인 발표'),
    ("en", 'Russia Samsung SK Hynix parallel import reinstatement 2026 storage server decree 4769'),
    ("ko", 'CXMT 창신메모리 대만 서버 DDR5 주문 거절 공식 확인 고객 실명'),
    ("en", 'CXMT Taiwanese server maker DDR5 rejected confirmed order domestic allocation'),
    ("en", 'CXMT Apple quote refusal 2026 independent confirmation supplier allocation'),
    ("ko", '노트북 출하량 전망 2027 CPU DRAM SSD 가격 원가 전가 TrendForce 소비 수요'),
    ("ko", '중국 메모리 품귀 폐휴대폰 재활용 칩 화창베이 스마트폰 제조사'),
    ("ko", '스마트폰 리볼링 재생 메모리 보급형 LPDDR4X 침투율 2027 TrendForce'),
    ("ko", '중국 AI칩 수급난 eSSD 주문 축소 삼성전자 SK하이닉스 미국 공급 확대'),
    ("ko", '중국 기업용 SSD 발주 축소 북미 CSP 물량 재배정 삼성 하이닉스 신규 계약'),
    ("en", 'TrendForce reballed memory smartphone penetration 2027'),
    ("en", 'China enterprise SSD procurement cuts North American CSP TrendForce GPU constraint'),
    ("ko", '중국 선전 화창베이 회수 메모리칩 제조사 공식 구매 확인 품질 불량'),
    ("en", 'China smartphone brands salvaged memory chips used phone Huaqiangbei sourcing confirmation'),
    ("en", 'Cathie Wood ARK Hong Kong China CXMT memory chip avoid vicious cycles'),
    ("en", 'CXMT 4F2 4F squared DRAM DDR5 RDIMM commercial production customer validation'),
    ("en", 'CXMT DRAM monthly wafers capacity 2027 320000 420000 trendforce'),
    ("en", 'TrendForce notebook shipments 2027 CPU DRAM SSD prices replacement cycle outlook'),
    ("ko", 'SK하이닉스 솔리다임 중국 SAMR 기업용 SSD 가격 제한 조건 해제 신청 승인 불승인 2026'),
    ("ko", 'DRAM 현물 가격 공급 부족 BofA OR 뱅크오브아메리카'),
    ("ko", 'NAND 현물 가격 공급 부족 TrendForce OR 트렌드포스'),
    ("ko", 'TrendForce 4Q26 메모리 가격 전망 Enterprise SSD QLC KV 캐시 23 28 NAND 15 20'),
    ("ko", 'TrendForce eSSD 비트 수요 80% 추가 공급 이미 계약 QLC PCIe 6.0 2026'),
    ("ko", '낸드 신규 캐파 2027 2028 TrendForce 2H27 수급 완화 기업용 SSD'),
    ("ko", '서버 DRAM 고정가격 계약가격 ASP 삼성전자 SK하이닉스'),
    ("ko", '2028 HBM 공급확약 브로드컴 엔비디아 구글 AMD'),
    ("ko", 'TrendForce 2027 HBM 평균판매가격 121% 8단 12단 10 20'),
    ("ko", 'HBM 2027 Blended ASP 121 8단 Gb당 10 20 트렌드포스'),
    ("ko", 'Bernstein DRAM NAND 3분기 20% 4분기 한 자릿수 공급부족 2027 2028 정상화 LTA'),
    ("ko", 'Bernstein 메모리 2028 정상화 2027 공급부족 장기계약 LTA 가격 상한'),
    ("ko", '(노무라 OR D램 OR 메모리) (장기공급계약 OR LTA) (가격 상한 OR 가격 하한 OR 최소 구매 OR 평균판매단가)'),
    ("en", '(Nomura OR DRAM OR memory) ("price ceiling" OR "price floor" OR "price cap") (LTA OR "long-term agreement" OR ASP OR shipments)'),
    ("ko", 'Goldman Sachs 메모리 4분기 ASP 전망 상향 eSSD 채택 삼성전자 SK하이닉스'),
    ("ko", '골드만삭스 메모리 DRAM NAND 기업용 SSD 4분기 평균판매단가 전망 삼성전자 SK하이닉스'),
    ("ko", 'Goldman Sachs DRAM NAND 공급부족 2026 2027 2028 5.0 5.9 3.9 4.4 4.6 3.0'),
    ("ko", '골드만삭스 DRAM NAND 2029 2030 공급 부족 AI 에이전트 토큰 24배'),
    ("ko", 'YMTC 낸드 메모리 공급부족 2029 가격 인상 고수익 제품 생산능력'),
    ("ko", 'YMTC 2026 2분기 NAND 출하량 점유율 14% 3위 기업용 SSD 48% Counterpoint'),
    ("ko", 'YMTC 낸드 2027 하반기 수급 완화 TrendForce 중국 증산 19%'),
    ("ko", 'Goldman Sachs AI agent token 2030 24배 120 quadrillion 메모리'),
    ("ko", 'Micron CEO 2027 메모리 공급 75% committed 계약 SCA'),
    ("ko", '마이크론 2027 공급 75% 확약 장기계약 메모리 CEO'),
    ("ko", '마이크론 SCA 2031 26개 RPO 1500억달러 Q1 FY2027 영업이익'),
    ("ko", '마이크론 2028 DRAM 공급부족 2031 장기계약 Q1 2027 매출총이익률'),
    ("ko", 'NVIDIA DGX Spark 64GB 4999 128GB 6950 메모리 공급제약 가격 인상 LPDDR5X'),
    ("ko", '엔비디아 DGX Spark 64GB 4999 128GB 6950 통합 메모리 가격 인상 공급 부족'),
    ("ko", 'LPDDR4X LP4X EOL 생산종료 지원 연장 2027 2028 삼성전자 SK하이닉스 마이크론'),
    ("ko", 'DDR4 생산종료 EOL 증설 공급배정 2군 메모리 이행률 fulfillment 삼성 SK하이닉스 마이크론'),
    # DRAM physical capacity / wafer-start / new-fab cycle: do not miss supply expansion.
    ("ko", 'DRAM 생산능력 웨이퍼 투입량 월 생산량 증설 삼성전자 P4 SK하이닉스 M15X 마이크론'),
    ("ko", '어플라이드 머티어리얼즈 Citi TMT DRAM 생산능력 웨이퍼 160만 200만 40만'),
    ("ko", 'DRAM 신규 팹 그린필드 장비투자 웨이퍼 스타트 P4 P5 M15X Y1'),
    ("en", 'DRAM spot price shortage BofA Bank of America memory'),
    ("en", 'NAND spot price shortage TrendForce memory'),
    ("en", 'TrendForce 4Q26 Memory Price Forecast enterprise SSD QLC KV cache 23 28 NAND 15 20'),
    ("en", 'TrendForce enterprise SSD bit demand 80% incremental supply committed QLC PCIe 6.0 2026'),
    ("en", 'TrendForce NAND new capacity 2027 2028 supply constraints ease 2H27 enterprise SSD'),
    ("en", 'server DRAM contract price TrendForce Samsung SK hynix Micron'),
    ("en", '2028 HBM supply commitment Broadcom NVIDIA Google AMD'),
    ("en", 'HBM trade ratio Micron HBM4E DRAM capacity'),
    ("en", 'TrendForce 2027 HBM blended ASP 121% 8-Hi 12-Hi premium 10 20'),
    ("en", 'Bernstein DRAM NAND Q3 mid-teens 20% Q4 high-single-digit shortage 2027 normalize 2028 LTA'),
    ("en", 'Bernstein memory 2028 normalization 2027 shortage long-term agreements cap price increases'),
    ("en", 'Goldman Sachs memory Q4 ASP forecast eSSD adoption Samsung SK hynix DRAM NAND'),
    ("en", 'Goldman Sachs storage price eSSD enterprise SSD Q4 ASP Samsung SK hynix'),
    ("ko", '(골드만삭스 OR 메모리 OR DRAM) (가격 탄력성 OR 서버당 메모리 OR 탑재량) (가격 OR 하락 OR 구매량 OR 출하)'),
    ("en", '(Goldman Sachs OR DRAM OR NAND OR HBM) ("price elasticity" OR "memory content per server" OR "memory capacity per server") (price OR demand OR shipments OR procurement)'),
    ("en", 'Goldman Sachs DRAM NAND undersupply 2026 2027 2028 5.0 5.9 3.9 4.4 4.6 3.0'),
    ("en", 'Goldman Sachs DRAM NAND undersupply 2029 2030 token consumption 24x'),
    ("en", 'YMTC memory shortage 2029 raises prices higher-margin products capacity The Wire China'),
    ("en", 'YMTC NAND Q2 2026 shipment share 14% third enterprise SSD 48% Counterpoint'),
    ("en", 'YMTC NAND 2027 supply balance 2H27 TrendForce China bit output 19%'),
    ("en", 'Goldman Sachs agentic AI token consumption 24 times 2030 120 quadrillion memory'),
    ("en", 'Micron CEO 2027 output 75% committed memory supply SCA'),
    ("en", 'Micron 2027 memory supply committed 75 percent strategic customer agreements'),
    ("en", 'Micron 26 SCAs 2031 RPO 150 billion Q1 FY2027 operating profit guidance'),
    ("en", 'Micron 2028 DRAM supply constrained 2031 strategic customer agreements'),
    ("en", 'NVIDIA DGX Spark 64GB 4999 128GB 6950 memory supply constraints LPDDR5X'),
    ("en", 'DGX Spark 128GB price increase 6950 memory shortage 64GB 4999'),
    ("en", 'LPDDR4X LP4X EOL end of life support extension 2027 2028 Samsung SK hynix Micron'),
    ("en", 'DDR4 EOL capacity expansion supply allocation second-tier memory fulfillment 50% Samsung SK hynix Micron'),
    ("en", 'Applied Materials Citi TMT DRAM wafer starts capacity 1.6 million 2 million 400000'),
    ("en", 'DRAM wafer starts greenfield fab capacity expansion Samsung P4 SK hynix M15X Micron'),
    ("en", 'DRAM capacity 300000 400000 wafer starts per month Applied Materials'),
    # Four-cycle axes: memory-specific, reuse the existing scan and source gates.
    ("ko", '(DRAM OR HBM OR 메모리) (재고일수 OR 재고주수 OR 납기 OR 장기공급계약 OR 생산능력)'),
    ("en", '(DRAM OR HBM OR memory) ("inventory days" OR "weeks of inventory" OR "lead times" OR "long-term agreement pricing" OR "wafer capacity")'),
    ("ko", '(BofA OR 뱅크오브아메리카 OR 메릴린치) (DRAM OR 메모리) (공급충족률 OR 비트성장 OR 영업이익률 OR 다운턴 OR ASIC)'),
    ("en", '(BofA OR "Bank of America") (DRAM OR memory) ("bit growth" OR "operating margin" OR "supply fulfillment" OR "downturn scenario")'),
    ("ko", '(노무라 OR 골드만삭스 OR Rubin OR 루빈) (HBM4 OR 메모리) (출하 OR 랙 OR 양산 OR 서버 단가 OR 2028)'),
    ("en", '(Nomura OR Goldman Sachs OR Rubin) (HBM4 OR memory) ("AI server shipments" OR "rack shipments" OR "server ASP" OR "heat spreader" OR "air pocket")'),
    ("en", '(TrendForce "AI server" (shipments OR capex OR kitting) OR Sandisk NAND ("spot market" OR "data center" OR NBM))'),
    ("ko", '(트렌드포스 AI 서버 (출하량 OR 설비투자 OR 부품 부족) OR 샌디스크 NAND (현물 OR 데이터센터 OR 장기계약))'),
    ("ko", '(메모리 OR DRAM OR HBM OR 반도체) (수출물량지수 OR 수출물가지수 OR 수출중량 OR 비트출하량)'),
    ("en", '(TrendForce OR "Weekly Radar") ("lead times" OR "supply allocation" OR SRAM OR Trainium3SR) (GPU OR DRAM OR eSSD OR CPU OR ABF OR MLCC)'),
    ("en", '(Korea OR Taiwan) (memory OR DRAM OR HBM OR semiconductors) ("export volume" OR "export price" OR "bit shipments" OR "unit value")'),
    ("ko", '(서버 CPU OR 서버용 CPU OR EPYC) (메모리 OR DDR5 OR LPDDR OR SOCAMM OR ABF OR 에이전트 AI) (출하 OR 전망 OR 양산 OR 공급부족)'),
    ("en", '("server CPU" OR "server processor" OR EPYC) (memory OR DDR5 OR LPDDR OR SOCAMM OR ABF OR "agentic AI") (shipments OR forecast OR production OR shortage OR allocation)'),
    ("ko", '(GPU OR 엔비디아 OR AI 서버) (임대료 OR 임대가격 OR 납기 OR 유휴 용량 OR 주문 취소) (블랙웰 OR B200 OR B300 OR H200 OR 네오클라우드 OR 데이터센터)'),
    ("en", '(Nvidia OR Blackwell OR B200 OR B300 OR H200 OR "GPU servers") ("rental rates" OR "compute capacity" OR "server lead times" OR "order cancellations") (discount OR oversupply OR resale OR "remote access" OR utilization OR shortage)'),
    ("en", '("Compute Exchange" OR "Haight Street Compute" OR "GPU auction" OR neocloud) (GPU OR B200 OR B300 OR "compute capacity") ("clearing price" OR "matched volume" OR "contract cancellation" OR "capacity resale" OR "contract renewal" OR buyers OR sellers)'),
]

MEMORY_MARKERS = {
    "dram", "ddr4", "ddr5", "lpddr", "hbm", "hbm4", "hbm4e", "nand",
    "essd", "ssd", "memory", "lpddr5x", "unified memory", "dgx spark",
    "메모리", "통합 메모리", "디램", "낸드", "현물", "고정가",
}
CHANGE_MARKERS = {
    "spot", "contract", "price", "asp", "shortage", "supply", "capacity", "capa",
    "inventory", "lta", "commitment", "allocation", "raise", "increase", "forecast",
    "lead time", "delivery time", "long-term agreement", "납기", "재고일수", "재고주수",
    "bit growth", "operating margin", "supply fulfillment", "downturn", "공급충족률", "영업이익률", "비트 성장",
    "msrp", "sku", "launch", "price increase", "price hike",
    "outlook", "revised", "revision", "normalize", "normalization", "wafer", "wafer start", "wafer starts", "wspm",
    "eol", "end of life", "end-of-life", "support extension", "fulfillment",
    "greenfield", "fab", "factory", "ramp", "ramp-up", "equipment investment",
    "현물", "고정가", "계약가", "가격", "부족", "공급", "재고", "증설", "인상",
    "상향", "전망", "확약", "배정", "수급", "가격 인상", "출시", "웨이퍼", "생산능력", "투입량",
    "신규 팹", "그린필드", "램프업", "가동", "장비투자", "설비투자",
    "생산종료", "지원 연장", "이행률",
}
HIGH_SIGNAL = {
    "bofa", "bank of america", "bernstein", "goldman", "goldman sachs", "trendforce", "dram exchange", "dramexchange", "omdia",
    "reuters", "bloomberg", "citi", "ubs", "micron", "samsung", "sk hynix", "sk하이닉스",
    "jpmorgan", "j.p. morgan", "jp모건", "제이피모건", "摩根大通",
    "nomura", "노무라", "野村",
    "삼성전자", "nvidia", "엔비디아", "broadcom", "브로드컴", "google", "구글", "amd",
    "applied materials", "amat", "어플라이드 머티어리얼즈", "citi tmt",
    "ymtc", "yangtze memory", "长江存储", "counterpoint", "the wire china",
    "cxmt", "changxin", "长鑫", "cathie wood", "ark invest",
}
CRITICAL_MARKERS = {
    "sufficiency", "공급 충족", "under supply", "undersupply", "shortage", "공급부족",
    "2027", "2028", "hbm4e", "lta", "장기계약", "공급확약", "commitment", "dgx spark",
    "wafer starts", "greenfield", "p4", "p5", "m15x", "y1", "웨이퍼", "생산능력",
}


def _rss_url(lang: str, query: str) -> str:
    if lang == "ko":
        params = {"q": query, "hl": "ko", "gl": "KR", "ceid": "KR:ko"}
    else:
        params = {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"}
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)


_GOOGLE_NEWS_MIN_GAP_SECONDS = 2.5
_GOOGLE_NEWS_NEXT_ALLOWED = 0.0


def _fetch(url: str) -> bytes:
    """Respect Google News RSS rate limits without reusing stale feed results.

    Every original source remains required. HTTP 429 pauses later RSS requests;
    exhaustion propagates and existing fail-closed Telegram logic is preserved.
    """
    global _GOOGLE_NEWS_NEXT_ALLOWED
    rss_host = urllib.parse.urlparse(url).hostname or ""
    news_rss = rss_host.lower() == "news.google.com"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; khs-memory-watch/1.3)",
            "Accept": "application/rss+xml,application/xml,text/xml,*/*",
        },
    )
    last_error = None
    for attempt in range(3):
        if news_rss:
            pause = max(0.0, _GOOGLE_NEWS_NEXT_ALLOWED - time.monotonic())
            if pause > 0:
                time.sleep(pause)
            _GOOGLE_NEWS_NEXT_ALLOWED = time.monotonic() + _GOOGLE_NEWS_MIN_GAP_SECONDS
        try:
            with urllib.request.urlopen(req, timeout=25) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            last_error = exc
            if news_rss and exc.code == 429:
                retry_after = (exc.headers.get("Retry-After", "") if exc.headers else "")
                server_delay = float(retry_after) if str(retry_after).strip().isdigit() else 0.0
                cooldown = min(60.0, max(server_delay, 10.0 * (attempt + 1)))
                _GOOGLE_NEWS_NEXT_ALLOWED = max(
                    _GOOGLE_NEWS_NEXT_ALLOWED, time.monotonic() + cooldown
                )
            elif attempt < 2:
                time.sleep(1.2 * (attempt + 1))
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1.2 * (attempt + 1))
    raise last_error


def _clean(text: str | None) -> str:
    value = html.unescape(text or "")
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def alert_semantic_signature(value: str) -> str:
    """Stable signature for duplicate-delivery protection.

    Query timestamps are intentionally ignored; substantive content, numbers,
    source links and event details remain part of the signature.
    """
    normalized = re.sub(
        r"조회\s+\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}\s+KST",
        "조회 <TIME> KST",
        value or "",
    )
    normalized = re.sub(r"[ \t]+", " ", normalized)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized).strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _translate_to_ko(text: str) -> str:
    """Translate non-Korean alert text to Korean.

    We deliberately do not expose an English title if translation is temporarily
    unavailable. The original link remains untouched as an identifier.
    """
    text = _clean(text)
    if not text:
        return "메모리 관련 신규 변화"
    hangul = len(re.findall(r"[가-힣]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if hangul >= max(4, latin // 3):
        return text

    # Deterministic Korean labels for recurring TrendForce report titles.
    # Do this before machine translation so product/process identifiers are not mistranslated.
    lower = text.lower()
    if "nand flash wafer contract price" in lower:
        return "NAND Flash 웨이퍼 계약가 업데이트"
    if "nand flash contract price" in lower:
        return "NAND Flash 계약가 업데이트"
    if "nand flash market bulletin" in lower:
        return "NAND Flash 시장 수급·가격 업데이트"
    if "specialty dram price" in lower:
        return "Specialty DRAM 계약가 업데이트"
    if "dram market bulletin" in lower:
        return "DRAM 시장 수급·계약가 업데이트"
    if "dram contract price" in lower:
        return "DRAM 계약가 업데이트"
    if "memory price forecast" in lower:
        return "메모리 가격 전망 업데이트"
    if "hbm market bulletin" in lower:
        return "HBM 시장 가격·수급 업데이트"

    params = {
        "client": "gtx",
        "sl": "auto",
        "tl": "ko",
        "dt": "t",
        "ie": "UTF-8",
        "oe": "UTF-8",
        "q": text,
    }
    url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode(params)
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "Accept": "application/json,text/plain,*/*",
                },
            )
            with urllib.request.urlopen(req, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8"))
            translated = "".join(
                str(part[0]) for part in (data[0] or [])
                if isinstance(part, list) and part and part[0]
            ).strip()
            if translated and re.search(r"[가-힣]", translated):
                return translated
        except Exception:
            if attempt < 2:
                time.sleep(1.0 + attempt)

    lower = text.lower()
    # Preserve the product layer before generic keywords such as wafer/capacity.
    # Otherwise "NAND Flash Wafer Contract Price" is incorrectly rendered as a DRAM-capacity alert.
    if "nand flash wafer contract price" in lower:
        return "NAND Flash 웨이퍼 계약가 업데이트"
    if "nand flash contract price" in lower:
        return "NAND Flash 계약가 업데이트"
    if "nand flash market bulletin" in lower:
        return "NAND Flash 시장 수급·가격 업데이트"
    if "specialty dram price" in lower:
        return "Specialty DRAM 계약가 업데이트"
    if "dram market bulletin" in lower:
        return "DRAM 시장 수급·계약가 업데이트"
    if "dram contract price" in lower:
        return "DRAM 계약가 업데이트"
    if "memory price forecast" in lower:
        return "메모리 가격 전망 업데이트"
    if "hbm market bulletin" in lower:
        return "HBM 시장 가격·수급 업데이트"
    if "nand" in lower or "ssd" in lower:
        return "NAND·기업용 SSD 가격·수급 변화"
    if "hbm" in lower:
        return "HBM 수요·공급능력 변화"
    if "dram" in lower:
        return "DRAM 가격·수급 변화"
    if "spot" in lower and "price" in lower:
        return "메모리 현물가격 변화"
    if "wafer" in lower or "capacity" in lower or "greenfield" in lower:
        return "메모리 웨이퍼 생산능력·신규 팹 변화"
    if "shortage" in lower or "supply" in lower:
        return "메모리 공급부족·수급 변화"
    return "해외 메모리 관련 신규 변화"


def _polish_alert_title(raw_title: str, translated: str) -> str:
    """Turn a literal machine translation into a complete Korean headline sentence."""
    raw = _clean(raw_title)
    low = raw.lower()
    title = _clean(translated)

    if (
        "apple" in low
        and "nand" in low
        and "lta" in low
        and "kioxia" in low
        and ("said to have signed" in low or "likely partner" in low)
    ):
        return "Apple, NAND 장기공급계약(LTA) 체결 보도…유력 상대는 Kioxia, 폴더블 iPhone 메모리 공급망 주목"

    title = re.sub(r"^\s*\[(?:뉴스|속보|단독|News|NEWS)\]\s*", "", title).strip()
    title = re.sub(r"^\s*(?:뉴스|속보)\s*[:：]\s*", "", title).strip()
    title = re.sub(r"\s*[;；]\s*", "…", title)
    title = re.sub(r"\.\s*(주목받는|주목되는|관심이 쏠리는)\s+", "…", title)
    title = re.sub(r"\s+\|\s+", "…", title)
    title = re.sub(r"\s+", " ", title).strip()

    if "reportedly" in low and "보도" not in title and "전해" not in title:
        title = title.rstrip(".。 ") + "…관련 보도"
    if "may " in low and not any(x in title for x in ("가능", "전망", "검토", "수 있")):
        title = title.rstrip(".。 ") + " 가능성"

    return title or "메모리 관련 신규 변화"


def _parse_date(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(KST)
    except Exception:
        return None


def _normalize_title(title: str) -> str:
    title = title.lower()
    title = re.sub(r"\s+-\s+[^-]{1,80}$", "", title)
    title = re.sub(r"[^0-9a-z가-힣%]+", " ", title)
    return re.sub(r"\s+", " ", title).strip()


def _fingerprint(item: dict) -> str:
    base = f"{_normalize_title(item['title'])}|{item.get('source','').lower()}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:24]


def _score(item: dict) -> int:
    blob = f"{item['title']} {item.get('source','')} {item.get('description','')}".lower()
    # Salvaged-chip shortage headlines often lack the literal "price" token.
    # Substantive notifications are still controlled by typed-state deltas.
    if _is_reclaimed_memory_item(item):
        return 10
    # Server CPU reports are relevant only when the memory/packaging link
    # and a material demand or supply change are both present.
    if _cpu_memory_candidate(item):
        return 10
    if _gpu_rental_candidate(item):
        return 10
    if _server_mix_candidate(item):
        return 10
    score = 0
    mem_hits = sum(1 for x in MEMORY_MARKERS if x in blob)
    change_hits = sum(1 for x in CHANGE_MARKERS if x in blob)
    high_hits = sum(1 for x in HIGH_SIGNAL if x in blob)
    critical_hits = sum(1 for x in CRITICAL_MARKERS if x in blob)

    if mem_hits == 0 or change_hits == 0:
        return 0
    score += min(mem_hits, 3) * 2
    score += min(change_hits, 3) * 2
    score += min(high_hits, 2) * 2
    score += min(critical_hits, 2) * 2
    if re.search(r"(?:\+|-)?\d+(?:\.\d+)?%", blob):
        score += 2
    if re.search(r"\b(?:2027|2028|2029|2030)\b", blob):
        score += 1
    if re.search(r"\b(?:\d+(?:\.\d+)?\s*(?:million|k|thousand))\s*(?:wafer|wafers)", blob):
        score += 2
    return score


def _decode_google_news_link(link: str) -> str:
    """Best-effort Google News RSS decoding; keep original link on failure."""
    if "news.google.com" not in (link or "") or gnewsdecoder is None:
        return link
    try:
        result = gnewsdecoder(link, interval=0.2)
        if isinstance(result, dict) and result.get("status"):
            decoded = str(result.get("decoded_url") or "").strip()
            if decoded.startswith("http") and "news.google.com" not in decoded:
                return decoded
    except Exception:
        pass
    return link


ARTICLE_DETAIL_HOSTS = (
    "businesspost.co.kr",
    "futunn.com",
    "investing.com",
    "reuters.com",
    "trendforce.com",
    "investors.micron.com",
    "tradingkey.com",
    "stockanalysis.com",
    "benzinga.com",
    "marketbeat.com",
    "blogs.nvidia.com",
    "nvidia.com",
    "forums.developer.nvidia.com",
    "theregister.com",
    "pc.watch.impress.co.jp",
    "tomshardware.com",
    "itmedia.co.jp",
    "computerbase.de",
    "wallstreetcn.com",
    "thewirechina.com",
    "tweaktown.com",
    "xenospectrum.com",
    "hwupgrade.it",
    "counterpointresearch.com",
)


def _enrich_news_description(link: str, description: str, cache: dict[str, str]) -> str:
    link = (link or "").strip()
    if not link.startswith("http"):
        return description
    host = urllib.parse.urlparse(link).netloc.lower()
    if not any(host == h or host.endswith("." + h) for h in ARTICLE_DETAIL_HOSTS):
        return description
    if link in cache:
        detail = cache[link]
    else:
        try:
            detail = _clean(_fetch(link).decode("utf-8", errors="ignore"))[:24000]
        except Exception:
            detail = ""
        cache[link] = detail
    if len(detail) > max(1200, len(description) + 300):
        return _clean((description or "") + " " + detail)
    return description


def collect() -> tuple[list[dict], list[str]]:
    items: list[dict] = []
    errors: list[str] = []
    now = dt.datetime.now(KST)
    cutoff = now - dt.timedelta(days=10)
    article_cache: dict[str, str] = {}
    decoded_link_cache: dict[str, str] = {}

    for query_index, (lang, query) in enumerate(QUERIES):
        url = _rss_url(lang, query)
        try:
            root = ET.fromstring(_fetch(url))
            for node in root.findall(".//item"):
                title = _clean(node.findtext("title"))
                link = _clean(node.findtext("link"))
                description = _clean(node.findtext("description"))
                pub = _parse_date(node.findtext("pubDate"))
                source_node = node.find("source")
                source = _clean(source_node.text if source_node is not None else "")
                if not title or not link:
                    continue
                if pub and pub < cutoff:
                    continue
                item = {
                    "title": title,
                    "link": link,
                    "description": description,
                    "source": source,
                    "published_kst": pub.isoformat(timespec="seconds") if pub else None,
                    "query": query,
                }
                item["score"] = _score(item)
                if item["score"] >= 8:
                    # Resolve only relevant items: URL decoding is network-bound,
                    # while scoring uses title, source and description alone.
                    # Cache repeated RSS links across overlapping search queries.
                    if link not in decoded_link_cache:
                        decoded_link_cache[link] = _decode_google_news_link(link)
                    item["link"] = decoded_link_cache[link]
                    item["description"] = _enrich_news_description(
                        item["link"], item.get("description") or "", article_cache
                    )
                    item["score"] = _score(item)
                    item["fingerprint"] = _fingerprint(item)
                    items.append(item)
        except Exception as exc:
            errors.append(f"{lang}:{query}: {type(exc).__name__}: {exc}")
            if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
                # 429 is often a shared-IP cooldown. Do not hammer the
                # remaining RSS terms with 3 retries each. No unsampled terms
                # enter seen-state; the existing fail-closed gate remains.
                missed = len(QUERIES) - query_index - 1
                errors[-1] += f" [remaining_google_news_queries_unchecked={missed}]"
                break

    direct_items, direct_errors = _collect_trendforce_research(cutoff)
    press_items, press_errors = _collect_trendforce_press(cutoff)
    search_items, search_errors = _collect_trendforce_search(cutoff)
    items.extend(direct_items)
    items.extend(press_items)
    items.extend(search_items)
    errors.extend(direct_errors)
    errors.extend(press_errors)
    errors.extend(search_errors)

    by_fp: dict[str, dict] = {}
    by_title: dict[str, dict] = {}
    for item in items:
        normalized_title = _normalize_title(item["title"])
        prev_title = by_title.get(normalized_title)
        if prev_title is None or (item["score"], item.get("published_kst") or "") > (
            prev_title["score"], prev_title.get("published_kst") or ""
        ):
            by_title[normalized_title] = item

    for item in by_title.values():
        fp = item["fingerprint"]
        prev = by_fp.get(fp)
        if prev is None or (item["score"], item.get("published_kst") or "") > (
            prev["score"], prev.get("published_kst") or ""
        ):
            by_fp[fp] = item
    return sorted(
        by_fp.values(),
        key=lambda x: (x.get("published_kst") or "", x["score"]),
        reverse=True,
    ), errors




def _bing_rss_url(query: str) -> str:
    return "https://www.bing.com/search?" + urllib.parse.urlencode({
        "q": query,
        "format": "rss",
        "setlang": "en-US",
    })


def _trendforce_url_date(url: str) -> dt.datetime | None:
    match = re.search(r"/RP(\d{2})(\d{2})(\d{2})", url, flags=re.IGNORECASE)
    if not match:
        return None
    try:
        year = 2000 + int(match.group(1))
        month = int(match.group(2))
        day = int(match.group(3))
        return dt.datetime(year, month, day, 9, 0, tzinfo=KST)
    except Exception:
        return None


def _trendforce_press_date(url: str) -> dt.datetime | None:
    match = re.search(r"/news/(20\d{2})(\d{2})(\d{2})-", url, flags=re.IGNORECASE)
    if not match:
        return None
    try:
        return dt.datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)), 9, 0, tzinfo=KST)
    except Exception:
        return None


def _collect_trendforce_press(cutoff: dt.datetime) -> tuple[list[dict], list[str]]:
    items: list[dict] = []
    errors: list[str] = []
    for url in TREND_PINNED_PRESS_URLS:
        pub = _trendforce_press_date(url)
        if pub and pub < cutoff:
            continue
        try:
            raw = _fetch(url).decode("utf-8", errors="ignore")
            detail = _clean(raw)[:20000]
            title_m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
            title = _clean(title_m.group(1)) if title_m else "TrendForce HBM 2027 가격 전망"
            item = {
                "title": title,
                "link": url,
                "description": detail,
                "source": "TrendForce",
                "published_kst": pub.isoformat(timespec="seconds") if pub else None,
                "query": "direct:trendforce-press",
            }
            item["score"] = max(12, _score(item))
            item["fingerprint"] = _fingerprint(item)
            items.append(item)
        except Exception as exc:
            errors.append(f"TrendForce press {url}: {type(exc).__name__}: {exc}")
    return items, errors


def _collect_trendforce_search(cutoff: dt.datetime) -> tuple[list[dict], list[str]]:
    """Use web-search RSS to catch TrendForce paid-research pages that Google News omits."""
    items: list[dict] = []
    errors: list[str] = []
    seen_links: set[str] = set()

    for query in TREND_SEARCH_QUERIES:
        try:
            root = ET.fromstring(_fetch(_bing_rss_url(query)))
            for node in root.findall(".//item"):
                title = _clean(node.findtext("title"))
                link = _clean(node.findtext("link"))
                snippet = _clean(node.findtext("description"))
                if not title or not link:
                    continue
                host = urllib.parse.urlparse(link).netloc.lower()
                is_report = "/research/download/" in link
                is_pc_press = (
                    "/presscenter/news/" in link
                    and any(k in (title + " " + snippet).lower()
                            for k in ("notebook", "laptop", "노트북", "reballed", "리볼링", "ai server shipment growth", "dram contract price", "nand flash contract price", "enterprise ssd brands", "nand flash suppliers"))
                )
                if host not in ("trendforce.com", "www.trendforce.com") or not (is_report or is_pc_press):
                    continue
                if link in seen_links:
                    continue
                seen_links.add(link)

                pub = _trendforce_url_date(link) if is_report else _trendforce_press_date(link)
                if pub and pub < cutoff:
                    continue

                detail_text = snippet
                try:
                    detail_text = _clean(_fetch(link).decode("utf-8", errors="ignore"))[:12000]
                except Exception:
                    pass

                item = {
                    "title": re.sub(r"\s*\|\s*TrendForce.*$", "", title, flags=re.IGNORECASE).strip(),
                    "link": link,
                    "description": detail_text,
                    "source": "TrendForce Research" if is_report else "TrendForce",
                    "published_kst": pub.isoformat(timespec="seconds") if pub else None,
                    "query": f"bing:{query}",
                }
                item["score"] = _score(item)
                if item["score"] >= 8:
                    item["fingerprint"] = _fingerprint(item)
                    items.append(item)
        except Exception as exc:
            errors.append(f"TrendForce search {query}: {type(exc).__name__}: {exc}")

    return items, errors

def _collect_trendforce_research(cutoff: dt.datetime) -> tuple[list[dict], list[str]]:
    """Directly scan TrendForce report listings and recent report pages."""
    items: list[dict] = []
    errors: list[str] = []
    listing_urls = [
        TREND_RESEARCH_URL,
        "https://www.trendforce.com/research/category/Semiconductors/DRAM?page=1",
        "https://www.trendforce.com/research/category/Semiconductors/NAND%20Flash?page=1",
    ]
    href_titles: dict[str, str] = {url: "" for url in TREND_PINNED_REPORT_URLS}

    for listing_url in listing_urls:
        try:
            listing_html = _fetch(listing_url).decode("utf-8", errors="ignore")
            # First capture normal anchor tags with their labels.
            for match in re.finditer(
                r'<a[^>]+href=["\']([^"\']*/research/download/RP[^"\']+)["\'][^>]*>(.*?)</a>',
                listing_html,
                flags=re.IGNORECASE | re.DOTALL,
            ):
                href = urllib.parse.urljoin(listing_url, html.unescape(match.group(1)))
                label = _clean(match.group(2))
                if href not in href_titles or (
                    label and label.lower() not in {"download report", "sign in and download report"}
                ):
                    href_titles[href] = label

            # TrendForce occasionally changes card markup or renders labels separately.
            # Capture raw report URLs too, so a layout change cannot hide a new report.
            loose_html = html.unescape(listing_html).replace("\\/", "/")
            for match in re.finditer(
                r'(?:"|\')([^"\']*/research/download/RP[0-9A-Za-z_-]+)(?:"|\')',
                loose_html,
                flags=re.IGNORECASE,
            ):
                href = urllib.parse.urljoin(listing_url, match.group(1))
                href_titles.setdefault(href, "")
        except Exception as exc:
            errors.append(f"TrendForce listing {listing_url}: {type(exc).__name__}: {exc}")

    recent_hrefs: list[tuple[dt.datetime | None, str]] = []
    for href in href_titles:
        url_date = _trendforce_url_date(href)
        if url_date and url_date < cutoff:
            continue
        recent_hrefs.append((url_date, href))
    recent_hrefs.sort(
        key=lambda pair: pair[0] or dt.datetime(2000, 1, 1, tzinfo=KST),
        reverse=True,
    )

    for url_date, href in recent_hrefs[:50]:
        try:
            detail_html = _fetch(href).decode("utf-8", errors="ignore")
            h1 = re.search(r"<h1[^>]*>(.*?)</h1>", detail_html, flags=re.IGNORECASE | re.DOTALL)
            title = _clean(h1.group(1)) if h1 else ""
            listing_title = href_titles.get(href, "")
            if (
                not title
                or title.lower() in {"research reports", "global hi-tech industry research report"}
                or not re.search(r"\b(?:DRAM|NAND|HBM|Memory|SSD|eSSD|Enterprise SSD)\b", title, flags=re.IGNORECASE)
            ):
                title = listing_title or title
            if not title:
                title_match = re.search(
                    r"<title[^>]*>(.*?)</title>",
                    detail_html,
                    flags=re.IGNORECASE | re.DOTALL,
                )
                title = _clean(title_match.group(1)) if title_match else ""
                title = re.sub(r"\s*\|\s*TrendForce.*$", "", title, flags=re.IGNORECASE).strip()

            if not title or not re.search(
                r"\b(?:DRAM|NAND|HBM|Memory|SSD|eSSD|Enterprise SSD)\b",
                title,
                flags=re.IGNORECASE,
            ):
                continue

            detail_text = _clean(detail_html)
            date_match = re.search(
                r"(?:Last Modified|Published|發佈日期|发布日期)\s*(\d{4})[-/](\d{2})[-/](\d{2})",
                detail_text,
                flags=re.IGNORECASE,
            )
            pub = url_date
            if date_match:
                pub = dt.datetime(
                    int(date_match.group(1)),
                    int(date_match.group(2)),
                    int(date_match.group(3)),
                    9,
                    0,
                    tzinfo=KST,
                )
            if pub and pub < cutoff:
                continue

            item = {
                "title": title,
                "link": href,
                "description": detail_text[:12000],
                "source": "TrendForce Research",
                "published_kst": pub.isoformat(timespec="seconds") if pub else None,
                "query": "direct:trendforce-memory-storage",
            }
            item["score"] = _score(item)
            if item["score"] >= 8:
                item["fingerprint"] = _fingerprint(item)
                items.append(item)
        except Exception as exc:
            errors.append(f"TrendForce detail {href}: {type(exc).__name__}: {exc}")

    return items, errors

def load_state() -> dict:
    if not STATE_PATH.exists():
        return {"initialized": False, "seen": {}, "updated_at_kst": None}
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(state.get("seen"), dict):
            state["seen"] = {}
        return state
    except Exception:
        return {"initialized": False, "seen": {}, "updated_at_kst": None}


def classify(title: str) -> str:
    t = title.lower()
    capacity_terms = (
        "capacity", "capa", "greenfield", "fab", "factory", "ramp",
        "생산능력", "증설", "신규 팹", "그린필드", "램프업",
    )
    if "memory price forecast" in t or "메모리 가격 전망" in t:
        return "DRAM/NAND"
    if "hbm" in t:
        return "HBM"
    # Product family takes precedence over generic words such as contract/wafer.
    if "nand" in t or "낸드" in t or "ssd" in t:
        return "NAND/eSSD"
    if "specialty dram" in t:
        return "Specialty DRAM"
    if "dram" in t or "디램" in t:
        if any(x in t for x in capacity_terms):
            return "DRAM/CAPA"
        return "DRAM"
    if "spot" in t or "현물" in t:
        return "현물가"
    if "contract" in t or "고정가" in t or "계약가" in t:
        return "계약가"
    if "inventory" in t or "재고" in t or "sufficiency" in t:
        return "재고/수급"
    return "메모리"


def compact_title(title: str, source: str) -> str:
    suffix = f" - {source}" if source else ""
    if suffix and title.endswith(suffix):
        title = title[: -len(suffix)]
    return title.strip()


def _pct_range(blob: str, patterns: tuple[str, ...]) -> tuple[str, str] | None:
    for pattern in patterns:
        match = re.search(pattern, blob, re.IGNORECASE | re.DOTALL)
        if match:
            return match.group(1), match.group(2)
    return None


def _price_change_details(raw_title: str, detail_blob: str) -> list[str]:
    """Return user-facing price changes, not just a report title.

    Use only numbers visible in the public report page. If TrendForce says an
    outlook was raised but the public summary withholds the exact band, say so
    instead of inventing a number from a paid table.
    """
    low = raw_title.lower()
    blob = _clean(detail_blob)
    details: list[str] = []

    if "memory price forecast" in low or "메모리 가격 전망" in low:
        essd = _pct_range(blob, (
            r"Enterprise\s+SSD[^0-9%]{0,180}(\d{1,3})\s*[-~–—]\s*(\d{1,3})\s*%\s*(?:QoQ|quarter[- ]over[- ]quarter)?",
            r"enterprise\s+ssd[^0-9%]{0,180}(\d{1,3})\s*(?:to|~|[-–—])\s*(\d{1,3})\s*%",
        ))
        nand = _pct_range(blob, (
            r"(?:Overall\s+)?NAND\s+Flash[^0-9%]{0,180}(\d{1,3})\s*[-~–—]\s*(\d{1,3})\s*%\s*(?:QoQ|quarter[- ]over[- ]quarter)?",
            r"overall\s+nand[^0-9%]{0,180}(\d{1,3})\s*(?:to|~|[-–—])\s*(\d{1,3})\s*%",
        ))
        if essd:
            details.append(f"기업용 SSD 계약가: 4Q26 +{essd[0]}~{essd[1]}% QoQ")
        if nand:
            details.append(f"NAND Flash 전체 계약가: 4Q26 +{nand[0]}~{nand[1]}% QoQ")
        if re.search(r"DRAM", blob, re.IGNORECASE):
            details.append("DRAM 계약가: 4Q26 상승 전망·상향 유지(공개 요약에 세부 등락률 미제시)")
        return details

    if "dram market bulletin" in low:
        if re.search(r"(?:lifts?|raises?|upgrade)[^。.!]{0,100}4Q26[^。.!]{0,80}(?:contract )?price", blob, re.IGNORECASE) or (
            "4q26" in blob.lower() and "contract price outlook" in blob.lower()
        ):
            details.append("DRAM 계약가: 4Q26 전망 상향(공개 요약에 세부 등락률 미제시)")
        if re.search(r"PC and server lead gains|PC[^。.!]{0,50}server[^。.!]{0,50}(?:gain|rise)", blob, re.IGNORECASE):
            details.append("제품별 방향: PC·서버 DRAM 상승폭 우위, 모바일·소비자용은 높은 가격 부담으로 상승폭 둔화")
        return details

    if "nand flash market bulletin" in low:
        if re.search(r"contract prices?[^。.!]{0,100}(?:up|rise|raise|higher)", blob, re.IGNORECASE) or re.search(
            r"(?:raise|raising)[^。.!]{0,80}contract prices?", blob, re.IGNORECASE
        ):
            details.append("NAND Flash 계약가: 전 제품군 상승 방향(공개 요약에 세부 등락률 미제시)")
        if re.search(r"enterprise SSD", blob, re.IGNORECASE):
            details.append("가격 주도 품목: 기업용 SSD·고성능 저장장치, AI 주문 증가로 공급 부족")
        return details

    if "hbm market bulletin" in low:
        if "2027" in blob and re.search(r"price[^。.!]{0,100}(?:forecast|outlook)", blob, re.IGNORECASE):
            details.append("HBM 가격: 2027년 전망 상향(이번 공개 요약에 새 등락률·단가 범위 미제시)")
        if re.search(r"8[- ]?Hi", blob, re.IGNORECASE) and re.search(r"premium", blob, re.IGNORECASE):
            details.append("제품별 가격 구조: 8단 HBM은 12단 대비 Gb당 프리미엄 전망")
        return details

    # Generic spot/contract items: expose the price type even when a precise
    # forecast range is not available in the public text.
    if "spot" in low or "현물" in low:
        details.append("가격 유형: 현물가")
    elif "contract" in low or "고정가" in low or "계약가" in low:
        details.append("가격 유형: 계약가")
    return details


def _earnings_forecast_details(raw_title: str, detail_blob: str) -> list[str]:
    text = _clean(f"{raw_title} {detail_blob}")
    low = text.lower()
    if not ("hbm" in low and ("영업이익" in text or "영업익" in text)):
        return []
    out = []
    m = re.search(r"올해\s*([0-9]+(?:\.[0-9]+)?)\s*조(?:서|에서)?\s*내년\s*([0-9]+(?:\.[0-9]+)?)\s*조", text)
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        out.append(f"전망치: 올해 합산 영업이익 약 {a:.0f}조원 → 내년 약 {b:.0f}조원")
        out.append(f"계산: 전년 대비 약 {(b / a - 1) * 100:.1f}% 증가")
    return out


def _market_signal_details(raw_title: str, detail_blob: str) -> list[str]:
    """Extract the public summary into user-facing cause/meaning lines.

    Never invent paid-table numbers. Narrative is emitted only when those words
    are visible on the report/listing page.
    """
    low_title = raw_title.lower()
    blob = _clean(detail_blob)
    low = blob.lower()
    combined = f"{low_title} {low}"
    out: list[str] = []

    earnings = _earnings_forecast_details(raw_title, detail_blob)
    if earnings:
        out.extend(earnings)
        if "fnguide" in combined or "에프앤가이드" in combined:
            out.append("성격: 실적 확정치가 아니라 FnGuide 시장 컨센서스 인용치")
        if "121%" in combined and ("asp" in combined or "평균판매가격" in combined):
            out.append("HBM 연결: TrendForce 2027 HBM Blended ASP +121% YoY 전망")
        if "범용" in combined and "d램" in combined:
            out.append("원인 구분: 올해는 범용 DRAM, 내년은 HBM 가격·제품혼합 확대 기대")
        return list(dict.fromkeys(out))[:5]

    if _server_mix_candidate({"title":raw_title,"description":detail_blob}):
        if re.search(r"ai\s*server|ai\s*서버|ai\s*伺服器",combined,re.I) and re.search(r"trendforce|트렌드포스|集邦",combined,re.I):
            return ["서버 수요: 출하 전망·실제 주문·부품 부족·GPU/ASIC 구성·설비투자를 구분; 원문 수치와 기간 확인"]
        return ["NAND 수요: 기업용 SSD 계약·대형 고객 구매와 소비자 현물 가격을 구분; 경영진 전망과 실제 물량은 별도"]

    if _gs_elasticity_topic(combined):
        return ["수요 탄력성: 가격 변화에 따른 서버당 메모리 용량·실제 구매량의 변화 추적; 투자자 의견·전망과 확정 가격·출하를 구분"]

    if ("goldman sachs" in combined or "골드만삭스" in combined) and any(
        k in combined for k in ("essd", "enterprise ssd", "storage", "nand", "dram", "memory", "메모리")
    ):
        if any(k in combined for k in ("q4 asp", "asp forecast", "price forecast", "평균판매단가", "asp 전망")):
            out.append("기관 리비전: Goldman Sachs가 4Q 메모리 평균판매단가 전망을 기존 기대보다 강하게 제시")
        if any(k in combined for k in ("essd adoption", "enterprise ssd adoption", "essd 채택", "기업용 ssd 채택", "adoption accelerat")):
            out.append("수요: 기업용 SSD(eSSD) 채택 가속을 핵심 근거로 제시")
        if ("samsung" in combined or "삼성전자" in combined) and ("sk hynix" in combined or "sk하이닉스" in combined):
            if any(k in combined for k in ("reaffirm", "buy", "매수", "유지")):
                out.append("기업 판단: 삼성전자·SK하이닉스에 대한 긍정적 투자의견 유지 보도")
        if not re.search(r"(?:q4|4분기)[^%]{0,100}\d+(?:\.\d+)?\s*%", combined, re.I):
            out.append("정량 한계: 공개 2차 보도에서 4Q ASP의 구체 상승률은 확인되지 않아 숫자를 추정하지 않음")
        return list(dict.fromkeys(out))[:4]

    if "dram market bulletin" in low_title:
        if ("csp" in low or "cloud" in low) and "server dram" in low:
            out.append("수급: CSP의 서버 DRAM 추가 매수 → 공급사 재고 하락")
        if "contract price" in low and any(k in low for k in ("push", "rise", "higher", "up")):
            out.append("가격: 서버 DRAM 계약가 상승 압력 강화")
        if "spot" in low and any(k in low for k in ("narrow", "range", "fluctuat")):
            out.append("현물: 거래는 좁은 범위 등락 → 계약가 강세와 현물 강도를 분리해서 봐야 함")

    elif "nand flash market bulletin" in low_title:
        if any(k in low for k in ("two-tier", "divergence", "structural shortage")):
            out.append("수급: 기업용 고성능 저장장치 강세와 소비자 NAND 약세가 갈리는 양극화")
        if ("cloud" in low or "ai" in low) and ("enterprise ssd" in low or "storage" in low):
            out.append("원인: 클라우드·AI의 기업용 SSD 수요가 공급사 재고와 생산능력을 압박")
        if "inventory" in low and any(k in low for k in ("low", "tight", "declin")):
            out.append("재고: 공급사 재고가 낮아 기업용 SSD 가격결정력 유지")

    elif "specialty dram price" in low_title:
        if "supply" in low and any(k in low for k in ("gap", "shortage", "tight")):
            out.append("수급: Specialty DRAM 공급 부족 지속")
        if any(k in low for k in ("upward", "rise", "higher")):
            out.append("가격: 계약가는 상승 방향 유지")
        if any(k in low for k in ("moderating", "cost tolerance", "cost pressure")):
            out.append("역풍: 구매자의 비용 부담 한계로 가격 상승폭은 둔화 가능")

    elif "nand flash wafer contract price" in low_title:
        if any(k in low for k in ("high price", "high prices", "historic high", "expensive")):
            out.append("가격: NAND 웨이퍼 고가격이 모듈업체 마진을 압박")
        if "module" in low and any(k in low for k in ("margin", "profit")):
            out.append("수익구조: 웨이퍼 가격 상승 → 다운스트림 모듈업체 수익성 악화")
        if any(k in low for k in ("downgraded", "secondary market", "lower-grade")):
            out.append("수요 이동: 원가 부담으로 저등급 웨이퍼·2차 시장 대체 수요 증가")

    elif "nand flash contract price" in low_title:
        if "high-layer" in low or "advanced process" in low or "3d" in low:
            out.append("공급: 제조사가 고단수 3D NAND로 생산능력을 재배분 → niche NAND 공급 제약")
        if any(k in low for k in ("hovering at high", "remain high", "high level")):
            out.append("가격: niche NAND 계약가는 높은 수준 유지")
        if any(k in low for k in ("cost pressure", "buyer", "supply discrep")):
            out.append("역풍: 구매자 비용 부담과 품목별 공급 차이로 추가 인상폭은 차별화")

    elif "memory price forecast" in low_title:
        if "csp" in low and ("dram" in low and "nand" in low):
            out.append("원인: CSP AI 수요가 DRAM·NAND 가격 상승을 동시에 지지")
        if "capacity" in low and ("server dram" in low or "hbm" in low):
            out.append("공급: 생산능력이 서버 DRAM·HBM으로 우선 배분돼 소비자 메모리 공급을 압박")
        if "qlc" in low and "kv cache" in low:
            out.append("저장계층: QLC 기업용 SSD가 KV 캐시 수요로 가장 강한 가격축")

    # Keep concise and deterministic.
    return list(dict.fromkeys(out))[:4]


def _meaning_line(raw_title: str, detail_blob: str) -> str:
    low = f"{raw_title} {detail_blob}".lower()
    if _earnings_forecast_details(raw_title, detail_blob):
        return "의미: 확정 실적이 아니라 시장 컨센서스 변화이며, 범용 DRAM과 HBM의 이익 기여 전환을 분리해서 봐야 함"
    if _server_mix_candidate({"title":raw_title,"description":detail_blob}):
        return "의미: 서버 출하·탑재량·계약가·실제 주문과 재고를 함께 확인; 기관 전망이나 경영진 의견을 확정 수급으로 단정하지 않음"
    if _gs_elasticity_topic(low):
        return "의미: 가격 하락으로 메모리 탑재량이 늘어날 수 있으나 실제 서버 출하·비트 구매량·계약가격을 확인해야 함"
    if "goldman sachs" in low or "골드만삭스" in low:
        return "의미: 4Q 가격 리비전과 eSSD 채택이 같이 강해지면 NAND 제품혼합·평균판매단가가 삼성전자·SK하이닉스/Solidigm 실적의 핵심 레버리지"
    if _gpu_rental_candidate({"title":raw_title,"description":detail_blob}):
        return "의미: GPU 임대 견적·실제 거래가격·서버 납기는 서로 다름. 유휴 용량·가동률→신규 서버 발주→HBM·서버 DRAM·기업용 SSD 수요의 실제 변화 확인"
    if "enterprise ssd" in low or "qlc" in low or "nand" in low:
        return "의미: 삼성전자·SK하이닉스/Solidigm·Micron 등 NAND 업체는 기업용 SSD 제품혼합·평균판매단가가 핵심 확인 지표"
    if "hbm" in low:
        return "의미: HBM 가격·적층·고객승인·양산물량 변화가 삼성전자·SK하이닉스·Micron 실적에 직접 연결"
    if "dram" in low:
        return "의미: conventional/server DRAM 계약가·재고·웨이퍼 배분 변화가 메모리 3사의 평균판매단가와 마진에 직접 연결"
    return "의미: 가격 자체보다 재고·생산능력·실제 계약가 변화가 실적 연결의 핵심"


def _is_sparse_price_sheet(raw_title: str, price_details: list[str], signal_details: list[str]) -> bool:
    low = raw_title.lower()
    monthly_sheet = any(k in low for k in (
        "contract price", "wafer contract price", "specialty dram price", "spot price", "datasheet",
    )) and "market bulletin" not in low and "memory price forecast" not in low
    specific_price = any(re.search(r"[+-]?\d+(?:\.\d+)?(?:~|-|–|—)\d+(?:\.\d+)?%", x) for x in price_details)
    meaningful_signal = len(signal_details) >= 1
    return bool(monthly_sheet and not specific_price and not meaningful_signal)


def _extract_hbm_market_pricing(item: dict) -> dict | None:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    if "hbm" not in low or "2027" not in text:
        return None
    if not ("trendforce" in low or "트렌드포스" in text):
        return None

    blended = None
    for pat in (
        r"(?:Blended\s+ASP|평균판매가격|평균판매단가|혼합\s*ASP)[^%]{0,120}?전년\s*대비\s*(?:\+|상승\s*)?([0-9]{2,3}(?:\.[0-9]+)?)\s*%",
        r"(?:Blended\s+ASP|평균판매가격|평균판매단가|혼합\s*ASP)[^%]{0,120}?([0-9]{2,3}(?:\.[0-9]+)?)\s*%[^.]{0,40}?(?:YoY|전년)",
        r"2027[^.]{0,160}?(?:HBM)[^.]{0,160}?(?:Blended\s+ASP|평균판매가격|평균판매단가)[^%]{0,80}?([0-9]{2,3}(?:\.[0-9]+)?)\s*%",
    ):
        m = re.search(pat, text, re.I)
        if m:
            blended = float(m.group(1))
            break

    premium_min = premium_max = None
    for pat in (
        r"8\s*(?:단|[- ]?Hi)[^.]{0,120}?12\s*(?:단|[- ]?Hi)[^.]{0,120}?([0-9]{1,2}(?:\.[0-9]+)?)\s*(?:~|∼|[-–—]|to)\s*([0-9]{1,2}(?:\.[0-9]+)?)\s*%[^.]{0,50}?(?:높|premium|비싸)",
        r"8\s*(?:단|[- ]?Hi)[^.]{0,120}?(?:Gb당|per[- ]?Gb)[^.]{0,100}?([0-9]{1,2}(?:\.[0-9]+)?)\s*(?:~|∼|[-–—]|to)\s*([0-9]{1,2}(?:\.[0-9]+)?)\s*%",
    ):
        m = re.search(pat, text, re.I)
        if m:
            premium_min, premium_max = float(m.group(1)), float(m.group(2))
            break

    mainstream = None
    if re.search(r"8\s*(?:단|[- ]?Hi)[^.]{0,120}?(?:주류|우선\s*적용|lead(?:s|ing)?\s+shipments|mainstream)", text, re.I):
        mainstream = 8
    elif re.search(r"12\s*(?:단|[- ]?Hi)[^.]{0,120}?(?:주류|우선\s*적용|lead(?:s|ing)?\s+shipments|mainstream)", text, re.I):
        mainstream = 12

    if blended is None and premium_min is None and mainstream is None:
        return None
    source = item.get("source") or ""
    source_url = item.get("link") or ""
    source_rank = 3 if "trendforce.com" in urllib.parse.urlparse(source_url).netloc.lower() else (3 if source.lower().startswith("trendforce") else 2)
    return {
        "period": "2027",
        "blended_asp_yoy_pct": blended,
        "eight_hi_premium_min_pct": premium_min,
        "eight_hi_premium_max_pct": premium_max,
        "mainstream_layers": mainstream,
        "source": source,
        "source_url": source_url,
        "source_rank": source_rank,
        "as_of": (item.get("published_kst") or "")[:10],
    }


def _is_hbm_market_pricing_republisher(item: dict) -> bool:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    if "hbm" not in low:
        return False
    published = str(item.get("published_kst") or "")
    next_year = ""
    if re.match(r"20\d{2}", published):
        next_year = str(int(published[:4]) + 1)
    period_match = "2027" in text or ("내년" in text and next_year == "2027")
    exact_price = bool(re.search(r"(?:121\s*%|평균판매가|평균판매가격|평균판매단가|blended\s+asp)", text, re.I))
    stack_price = bool(
        re.search(r"8\s*(?:단|[- ]?Hi)", text, re.I)
        and re.search(r"12\s*(?:단|[- ]?Hi)", text, re.I)
        and re.search(r"(?:10\s*(?:~|∼|[-–—]|to)\s*20\s*%|Gb당|per[- ]?Gb)", text, re.I)
    )
    return bool(period_match and (exact_price or stack_price))


def _hbm_market_break_even_summary(state: dict) -> str:
    if int(state.get("mainstream_layers") or 0) != 8:
        return ""
    pmin = state.get("eight_hi_premium_min_pct")
    pmax = state.get("eight_hi_premium_max_pct")
    if pmin is None or pmax is None:
        return ""
    bit_ratio = 8.0 / 12.0
    low_revenue_ratio = bit_ratio * (1.0 + float(pmin) / 100.0)
    high_revenue_ratio = bit_ratio * (1.0 + float(pmax) / 100.0)
    be_min = (1.0 / high_revenue_ratio - 1.0) * 100.0
    be_max = (1.0 / low_revenue_ratio - 1.0) * 100.0
    return f"12단→8단 스택당 비트 -33.3% · 8단 Gb당 프리미엄 반영 시 기존 12단 매출 상쇄에 필요한 GPU·ASIC 출하 +{be_min:.1f}~{be_max:.1f}%"


def _merge_hbm_market_pricing(old: dict, obs: dict) -> dict:
    merged = dict(old or {})
    old_rank = int(merged.get("source_rank") or 0)
    new_rank = int(obs.get("source_rank") or 0)
    for key, value in obs.items():
        if value in (None, ""):
            continue
        if key in ("source", "source_url", "as_of", "source_rank") and old_rank > new_rank:
            continue
        merged[key] = value
    return merged


def _hbm_market_pricing_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    a, b = old.get("blended_asp_yoy_pct"), new.get("blended_asp_yoy_pct")
    if a is not None and b is not None and abs(float(b) - float(a)) >= 10:
        changes.append(f"2027 HBM Blended ASP {float(a):+.0f}%→{float(b):+.0f}% YoY ({float(b)-float(a):+.0f}%p)")
    elif a is None and b is not None:
        changes.append(f"2027 HBM Blended ASP {float(b):+.0f}% YoY 신규 확인")

    for key, label in (
        ("eight_hi_premium_min_pct", "8단 Gb당 프리미엄 하단"),
        ("eight_hi_premium_max_pct", "8단 Gb당 프리미엄 상단"),
    ):
        av, bv = old.get(key), new.get(key)
        if av is not None and bv is not None and abs(float(bv) - float(av)) >= 5:
            changes.append(f"{label} {float(av):.0f}%→{float(bv):.0f}%")
        elif av is None and bv is not None:
            changes.append(f"{label} {float(bv):.0f}% 신규 확인")

    av, bv = old.get("mainstream_layers"), new.get("mainstream_layers")
    if av is not None and bv is not None and int(av) != int(bv):
        changes.append(f"2027 HBM 주류 적층 {int(av)}단→{int(bv)}단")
    elif av is None and bv is not None:
        changes.append(f"2027 HBM 주류 적층 {int(bv)}단 신규 확인")
    return changes



def _is_bernstein_memory_cycle_item(item: dict) -> bool:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    if "bernstein" not in low and "伯恩斯坦" not in text:
        return False
    if not any(k in low for k in ("dram", "nand", "memory", "메모리")):
        return False
    return any(k in low for k in (
        "3q26", "4q26", "third quarter", "fourth quarter", "this quarter", "3분기", "4분기",
        "2027", "2028", "lta", "long-term agreement", "contract price",
        "high-single-digit", "high single digit", "normalize", "normalization", "가격",
        "nearly 20%", "almost 20%", "20% this quarter",
    ))


def _extract_bernstein_memory_cycle(item: dict) -> dict | None:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    if not _is_bernstein_memory_cycle_item(item):
        return None

    obs: dict = {}
    published = str(item.get("published_kst") or "")
    this_quarter_is_q3 = ("this quarter" in low) and published.startswith("2026-09")
    q3_context = any(k in low for k in ("3q26", "3q 2026", "third quarter", "3분기")) or this_quarter_is_q3
    q4_context = any(k in low for k in ("4q26", "4q 2026", "fourth quarter", "4분기"))

    if q3_context and re.search(r"(?:mid[- ]?teens?|중반)[^%]{0,80}?20\s*%", text, re.I):
        obs["q3_2026_price_band"] = "mid-teens~20%"
    else:
        m = re.search(
            r"(?:3Q26|3Q\s*2026|third quarter|3분기)[^%]{0,140}?"
            r"(\d+(?:\.\d+)?)\s*(?:%|percent)[^%]{0,60}?"
            r"(?:to|[-–—~∼]|에서)[^%]{0,30}?(\d+(?:\.\d+)?)\s*(?:%|percent)",
            text,
            re.I,
        )
        if m:
            obs["q3_2026_price_band"] = f"{float(m.group(1)):g}~{float(m.group(2)):g}%"

    if q4_context and re.search(r"high[- ]?single[- ]?digit|한\s*자릿수\s*(?:중후반|후반)", text, re.I):
        obs["q4_2026_price_band"] = "high-single-digit"
    else:
        m = re.search(
            r"(?:4Q26|4Q\s*2026|fourth quarter|4분기)[^%]{0,140}?"
            r"(\d+(?:\.\d+)?)\s*(?:%|percent)[^%]{0,60}?"
            r"(?:to|[-–—~∼]|에서)[^%]{0,30}?(\d+(?:\.\d+)?)\s*(?:%|percent)",
            text,
            re.I,
        )
        if m:
            obs["q4_2026_price_band"] = f"{float(m.group(1)):g}~{float(m.group(2)):g}%"

    shortage_years = [
        int(y) for y in re.findall(
            r"(?:shortage|shortages|undersuppl(?:y|ied)|공급\s*부족)[^.]{0,100}?(20\d{2})",
            text,
            re.I,
        )
    ]
    if not shortage_years:
        shortage_years = [
            int(y) for y in re.findall(
                r"(20\d{2})[^.]{0,100}?(?:shortage|shortages|undersuppl(?:y|ied)|공급\s*부족)",
                text,
                re.I,
            )
        ]
    if shortage_years:
        obs["shortage_through_year"] = max(shortage_years)

    norm = re.search(r"(?:normaliz\w*|정상화)[^.]{0,100}?(20\d{2})", text, re.I)
    if not norm:
        norm = re.search(r"(20\d{2})[^.]{0,100}?(?:normaliz\w*|정상화)", text, re.I)
    if norm:
        obs["normalization_year"] = int(norm.group(1))

    if (
        any(k in low for k in ("lta", "long-term agreement", "long term agreement", "장기계약"))
        and any(k in low for k in ("cap", "limit", "restrict", "상한", "제한"))
    ):
        obs["lta_caps_price_increases"] = True

    if not obs:
        return None
    obs.update({
        "source": item.get("source") or "Bernstein 관련 보도",
        "source_url": item.get("link") or "",
        "source_rank": 2,
        "as_of": (item.get("published_kst") or "")[:10],
    })
    return obs


def _is_korea_memory_earnings_consensus_item(item: dict) -> bool:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    return bool(
        ("삼성전자" in text or "samsung" in low)
        and ("sk하이닉스" in low or "sk hynix" in low)
        and ("영업이익" in text or "영업익" in text or "operating profit" in low)
        and "hbm" in low
    )


def _extract_korea_memory_earnings_state(item: dict) -> dict | None:
    if not _is_korea_memory_earnings_consensus_item(item):
        return None
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    m = re.search(
        r"올해\s*([0-9]+(?:\.[0-9]+)?)\s*조(?:서|에서)?\s*내년\s*([0-9]+(?:\.[0-9]+)?)\s*조",
        text,
    )
    if not m:
        return None
    current = float(m.group(1))
    nxt = float(m.group(2))
    return {
        "current_year": 2026,
        "current_combined_op_krw_trn": current,
        "next_year": 2027,
        "next_combined_op_krw_trn": nxt,
        "implied_growth_pct": (nxt / current - 1.0) * 100.0,
        "source": item.get("source") or "출처 미표시",
        "source_url": item.get("link") or "",
        "as_of": (item.get("published_kst") or "")[:10],
        "source_rank": 2,
    }


def _korea_memory_earnings_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    for key, label in (
        ("current_combined_op_krw_trn", "2026 합산 영업이익 컨센서스"),
        ("next_combined_op_krw_trn", "2027 합산 영업이익 컨센서스"),
    ):
        a, b = old.get(key), new.get(key)
        if b is None:
            continue
        if a is None:
            changes.append(f"{label}: 약 {float(b):.0f}조원 신규 확인")
        elif abs(float(b) - float(a)) >= 10:
            changes.append(f"{label}: 약 {float(a):.0f}조→{float(b):.0f}조원")
    return changes


def _is_micron_supply_context_item(item: dict) -> bool:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    if "micron" not in low and "마이크론" not in text:
        return False
    event = any(k in low for k in (
        "q4 2026", "q4 fy2026", "fiscal fourth quarter", "earnings call",
        "fiscal q1 2027", "fq1-27", "2031", "2028",
    ))
    supply = any(k in low for k in (
        "supply", "shortage", "committed", "strategic customer agreement",
        "sca", "rpo", "gross margin", "operating expenses",
    ))
    return bool(event and supply)


def _extract_micron_supply_commitment(item: dict) -> dict | None:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    if "micron" not in low and "마이크론" not in text:
        return None
    if "2027" not in text:
        return None
    m = re.search(
        r"(?:more than\s*)?([0-9]{2,3})\s*%[^.]{0,120}?(?:output|supply|production)[^.]{0,120}?(?:committed|sold out|booked|allocated)",
        text,
        re.I,
    )
    if not m:
        m = re.search(
            r"(?:output|supply|production)[^.]{0,120}?(?:committed|sold out|booked|allocated)[^.]{0,120}?([0-9]{2,3})\s*%",
            text,
            re.I,
        )
    pct = float(m.group(1)) if m else None
    source = item.get("source") or "출처 미표시"
    link = item.get("link") or ""
    host = urllib.parse.urlparse(link).netloc.lower()
    rank = 1
    if "investing.com" in host or "reuters.com" in host or "barrons.com" in host:
        rank = 2
    if "micron.com" in host:
        rank = 3

    obs: dict = {}
    if pct is not None:
        obs["commitment_year"] = 2027
        obs["output_committed_min_pct"] = pct

    m_sca = re.search(r"(?:signed|have signed|서명한)\s*([0-9]{1,3})\s*(?:SCAs?|strategic customer agreements)", text, re.I)
    if not m_sca:
        m_sca = re.search(r"([0-9]{1,3})\s*(?:SCAs?|strategic customer agreements)", text, re.I)
    if m_sca:
        obs["sca_count"] = int(m_sca.group(1))

    m_share = re.search(r"(?:over|more than|at least)\s*([0-9]{1,3})\s*%[^.]{0,100}?(?:revenue)[^.]{0,80}?(?:through|to)\s*2030", text, re.I)
    if m_share:
        obs["sca_revenue_share_2030_pct"] = float(m_share.group(1))

    m_end = re.search(r"(?:extend(?:ing|ed)?|extensions?|through|to)[^.]{0,80}?(2031)", text, re.I)
    if m_end and ("sca" in low or "agreement" in low):
        obs["sca_end_year"] = int(m_end.group(1))

    m_rpo = re.search(r"(?:RPO|remaining performance obligations?)[^$]{0,100}\$\s*([0-9]+(?:\.[0-9]+)?)\s*billion", text, re.I)
    if m_rpo:
        obs["rpo_usd_bn"] = float(m_rpo.group(1))

    m_rev = re.search(r"(?:FQ1-27|first quarter of 2027|fiscal q1 2027)[^.]{0,120}?(?:revenue|sales)[^$]{0,40}\$\s*([0-9]+(?:\.[0-9]+)?)\s*billion", text, re.I)
    if not m_rev:
        m_rev = re.search(r"(?:revenue|sales)[^$]{0,80}\$\s*([0-9]+(?:\.[0-9]+)?)\s*billion[^.]{0,120}?(?:FQ1-27|first quarter of 2027|fiscal q1 2027)", text, re.I)
    if not m_rev:
        m_rev = re.search(r"(?:FQ1-27|first quarter of 2027|fiscal q1 2027)[^$]{0,200}\$\s*([0-9]+(?:\.[0-9]+)?)\s*billion", text, re.I)
    if m_rev:
        obs["fq1_27_revenue_usd_bn"] = float(m_rev.group(1))

    gm = re.search(r"(?:gross margin)[^0-9]{0,40}([0-9]{2}(?:\.[0-9]+)?)\s*%", text, re.I)
    opex = re.search(r"(?:operating expenses|opex)[^$]{0,60}\$\s*([0-9]+(?:\.[0-9]+)?)\s*billion", text, re.I)
    if gm:
        obs["fq1_27_non_gaap_gm_pct"] = float(gm.group(1))
    if opex:
        obs["fq1_27_non_gaap_opex_usd_bn"] = float(opex.group(1))
    if obs.get("fq1_27_revenue_usd_bn") is not None and obs.get("fq1_27_non_gaap_gm_pct") is not None and obs.get("fq1_27_non_gaap_opex_usd_bn") is not None:
        obs["fq1_27_implied_op_usd_bn"] = (
            obs["fq1_27_revenue_usd_bn"] * obs["fq1_27_non_gaap_gm_pct"] / 100.0
            - obs["fq1_27_non_gaap_opex_usd_bn"]
        )

    if not obs:
        return None
    obs.update({
        "source": source,
        "source_url": link,
        "as_of": (item.get("published_kst") or "")[:10],
        "source_rank": rank,
    })
    return obs


def _micron_supply_commitment_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    a, b = old.get("output_committed_min_pct"), new.get("output_committed_min_pct")
    if b is not None:
        if a is None:
            changes.append(f"Micron 2027 공급 확약 비중: {float(b):.0f}%+ 신규 확인")
        elif abs(float(b) - float(a)) >= 5:
            changes.append(f"Micron 2027 공급 확약 비중: {float(a):.0f}%+→{float(b):.0f}%+")

    for key, label in (
        ("sca_count", "Micron SCA 건수"),
        ("sca_end_year", "Micron SCA 최장 만기"),
    ):
        av, bv = old.get(key), new.get(key)
        if bv is not None and av != bv:
            changes.append(f"{label}: {av if av is not None else '미확인'}→{bv}")

    for key, label, threshold in (
        ("sca_revenue_share_2030_pct", "2030년까지 SCA 매출 커버리지", 5.0),
        ("rpo_usd_bn", "SCA RPO", 10.0),
        ("fq1_27_implied_op_usd_bn", "FQ1-27 비GAAP 영업이익 환산", 2.0),
    ):
        av, bv = old.get(key), new.get(key)
        if bv is None:
            continue
        if av is None:
            changes.append(f"{label}: {float(bv):.1f} 신규 확인")
        elif abs(float(bv) - float(av)) >= threshold:
            changes.append(f"{label}: {float(av):.1f}→{float(bv):.1f}")
    return changes



def _ymtc_nand_source_rank(item: dict) -> int:
    source = str(item.get("source") or "").lower()
    link = str(item.get("link") or "")
    host = urllib.parse.urlparse(link).netloc.lower()
    if "ymtc.com" in host:
        return 4
    if "thewirechina.com" in host:
        return 3
    if "counterpointresearch.com" in host or "trendforce.com" in host:
        return 3
    trusted_hosts = (
        "thewirechina.com", "tweaktown.com", "xenospectrum.com",
        "hwupgrade.it", "techpowerup.com", "tomshardware.com",
    )
    if any(host == h or host.endswith("." + h) for h in trusted_hosts):
        return 2
    if any(k in source for k in (
        "the wire china", "tweaktown", "xenospectrum", "hwupgrade",
        "techpowerup", "tom's hardware", "tom’s hardware", "counterpoint", "trendforce",
    )):
        return 2
    return 0


def _is_ymtc_nand_duration_item(item: dict) -> bool:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    ymtc = any(k in low or k in text for k in (
        "ymtc", "yangtze memory", "长江存储", "長江存儲",
    ))
    if not ymtc:
        return False
    structural = any(k in low or k in text for k in (
        "2029", "three more years", "3 more years",
        "shortage", "undersupply", "supply shortage",
        "raised prices", "raises prices", "price increase", "higher-margin", "higher margin",
        "shipment share", "market share", "top three", "top 3",
        "enterprise ssd", "essd", "48%", "14%",
        "공급 부족", "공급부족", "가격 인상", "고수익", "점유율", "출하량",
    ))
    return bool(structural)


def _extract_ymtc_nand_duration(item: dict) -> dict | None:
    if not _is_ymtc_nand_duration_item(item):
        return None
    rank = _ymtc_nand_source_rank(item)
    if rank < 2:
        return None

    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    host = urllib.parse.urlparse(str(item.get("link") or "")).netloc.lower()
    obs: dict = {}

    duration_signal = bool(
        (
            ("2029" in text or re.search(r"three\s+more\s+years|3\s+more\s+years|another\s+three\s+years", low))
            and any(k in low for k in ("shortage", "undersupply", "supply"))
        )
        or ("2029" in text and ("공급 부족" in text or "공급부족" in text))
    )
    if duration_signal:
        obs["shortage_through_year"] = 2029
        obs["shortage_duration_years_from_2026"] = 3
        # The Wire China reporting is based on an unnamed employee, not company guidance.
        anonymous = any(k in low for k in (
            "anonymous", "condition of anonymity", "unnamed employee", "company employee",
        )) or any(k in text for k in ("익명", "내부 관계자", "직원"))
        if "thewirechina.com" in host or any(k in low for k in ("the wire china", "wire china")):
            anonymous = True
        if anonymous:
            obs["anonymous_employee_source"] = True
        obs["shortage_official_guidance"] = bool("ymtc.com" in host and not anonymous)
        if "nand shortage" in low or "nand flash shortage" in low or "낸드 공급" in text:
            obs["shortage_scope"] = "NAND Flash"
        else:
            obs["shortage_scope"] = "global memory (NAND 전용 공식 전망으로 해석 금지)"

    if any(k in low for k in (
        "raised prices", "raises prices", "increased prices", "price increase",
        "charging more", "가격을 인상", "가격 인상",
    )):
        obs["price_increase_reported"] = True
    if any(k in low for k in ("price cut", "cuts prices", "lowered prices", "가격 인하")):
        obs["price_increase_reported"] = False

    if any(k in low for k in (
        "higher-margin products", "higher margin products", "high-margin products",
        "shifted capacity", "moved production capacity", "reallocated",
        "고수익 제품", "고마진 제품", "생산능력을 고수익",
    )):
        obs["capacity_shift_high_margin_reported"] = True

    # Counterpoint Q2 2026 official tracker metrics.
    if ("q2" in low or "second quarter" in low or "2분기" in text) and "2026" in text:
        m_share = re.search(r"(?:ymtc[^.%]{0,100}?|share[^.%]{0,60}?)(14(?:\.0)?)\s*%", low, re.I)
        if not m_share:
            m_share = re.search(r"(14(?:\.0)?)\s*%[^.]{0,100}?ymtc", low, re.I)
        if m_share:
            obs["q2_2026_nand_shipment_share_pct"] = float(m_share.group(1))
        if any(k in low for k in ("third", "top three", "top 3")) or "3위" in text:
            obs["q2_2026_nand_shipment_rank"] = 3

    m_essd = re.search(r"(?:enterprise\s+ssd|essd)[^.%]{0,160}?(48(?:\.0)?)\s*%", low, re.I)
    if not m_essd:
        m_essd = re.search(r"(48(?:\.0)?)\s*%[^.]{0,160}?(?:enterprise\s+ssd|essd)", low, re.I)
    if m_essd:
        obs["q2_2026_essd_bit_share_pct"] = float(m_essd.group(1))
    if re.search(r"(26(?:\.0)?)\s*%[^.]{0,100}?(?:year earlier|a year earlier|전년)", low, re.I):
        obs["q2_2025_essd_bit_share_pct"] = 26.0

    if any(k in low for k in (
        "consumer supply short", "consumer products faced a supply shortage",
        "consumer shortage", "소비자용 제품은 공급 부족",
    )):
        obs["consumer_nand_supply_short"] = True

    # Never infer an official YMTC guidance from a secondary headline.
    if not obs:
        return None
    obs.update({
        "source": item.get("source") or urllib.parse.urlparse(str(item.get("link") or "")).netloc or "출처 미표시",
        "source_url": item.get("link") or "",
        "as_of": (item.get("published_kst") or "")[:10] or "",
        "source_rank": rank,
    })
    return obs


def _merge_ymtc_nand_state(old: dict, obs: dict) -> dict:
    merged = dict(old or {})
    old_rank = int(merged.get("source_rank") or 0)
    new_rank = int(obs.get("source_rank") or 0)
    metadata = {"source", "source_url", "as_of", "source_rank"}

    for key, value in obs.items():
        if value in (None, ""):
            continue
        if key in metadata:
            if new_rank > old_rank or obs.get("shortage_official_guidance") is True:
                merged[key] = value
            continue
        if key == "anonymous_employee_source":
            # A sparse republisher cannot negate the original anonymous sourcing.
            if value is True:
                merged[key] = True
            elif obs.get("shortage_official_guidance") is True:
                merged[key] = False
            continue
        merged[key] = value

    if obs.get("shortage_official_guidance") is True:
        merged["anonymous_employee_source"] = False
    return merged


def _ymtc_nand_duration_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    a, b = old.get("shortage_through_year"), new.get("shortage_through_year")
    if b is not None:
        if a is None:
            changes.append(f"YMTC발 메모리 공급부족 종료 시점: {int(b)}년 신규 확인")
        elif int(a) != int(b):
            changes.append(f"YMTC발 메모리 공급부족 종료 시점: {int(a)}→{int(b)}년")

    a, b = old.get("shortage_official_guidance"), new.get("shortage_official_guidance")
    if b is not None and a is not None and bool(a) != bool(b):
        changes.append(
            "YMTC 2029 전망 공식성: "
            + ("공식" if a else "익명·보도") + "→" + ("공식" if b else "익명·보도")
        )

    for key, label in (
        ("price_increase_reported", "YMTC NAND 가격 인상 상태"),
        ("capacity_shift_high_margin_reported", "YMTC 고수익 제품 우선배정"),
    ):
        a, b = old.get(key), new.get(key)
        if b is not None and a is not None and bool(a) != bool(b):
            changes.append(f"{label}: {'확인' if a else '미확인'}→{'확인' if b else '미확인'}")

    a, b = old.get("q2_2026_nand_shipment_share_pct"), new.get("q2_2026_nand_shipment_share_pct")
    if b is not None:
        if a is None:
            changes.append(f"YMTC NAND 출하량 점유율: {float(b):.1f}% 신규 확인")
        elif abs(float(b) - float(a)) >= 2.0:
            changes.append(f"YMTC NAND 출하량 점유율: {float(a):.1f}%→{float(b):.1f}%")

    a, b = old.get("q2_2026_nand_shipment_rank"), new.get("q2_2026_nand_shipment_rank")
    if b is not None and a is not None and int(a) != int(b):
        changes.append(f"YMTC NAND 출하량 순위: {int(a)}위→{int(b)}위")

    a, b = old.get("q2_2026_essd_bit_share_pct"), new.get("q2_2026_essd_bit_share_pct")
    if b is not None:
        if a is None:
            changes.append(f"기업용 SSD의 NAND 비트 출하비중: {float(b):.0f}% 신규 확인")
        elif abs(float(b) - float(a)) >= 5.0:
            changes.append(f"기업용 SSD의 NAND 비트 출하비중: {float(a):.0f}%→{float(b):.0f}%")

    return changes


def _goldman_structural_memory_source_rank(item: dict) -> int:
    source = str(item.get("source") or "").lower()
    link = str(item.get("link") or "")
    host = urllib.parse.urlparse(link).netloc.lower()
    if host == "goldmansachs.com" or host.endswith(".goldmansachs.com"):
        return 3
    trusted = (
        "xxquant.com", "macrostream.ai", "finvaulta.com",
        "theblockbeats.news", "gcsa.ai", "wallstreetcn.com",
    )
    if any(host == h or host.endswith("." + h) for h in trusted):
        return 2
    if any(k in source for k in ("goldman sachs", "hilo research", "macrostream", "finvaulta", "wallstreetcn")):
        return 2
    return 0


def _is_goldman_structural_memory_item(item: dict) -> bool:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    if not any(k in low for k in ("goldman sachs", "goldman", "골드만", "高盛")):
        return False
    memory_axis = (
        ("dram" in low and "nand" in low)
        and any(k in low for k in (
            "undersupply", "undersupplied", "supply-demand", "supply/demand",
            "short of demand", "supply gap", "deficit", "공급 부족", "수급",
        ))
    )
    token_axis = (
        "token" in low and "2030" in low
        and any(k in low for k in ("24x", "24-fold", "24 fold", "24 times", "120 quadrillion", "24배"))
    )
    return bool(memory_axis or token_axis)


def _extract_goldman_structural_memory(item: dict) -> dict | None:
    if not _is_goldman_structural_memory_item(item):
        return None
    rank = _goldman_structural_memory_source_rank(item)
    if rank < 2:
        return None

    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    obs: dict = {}

    token_x = None
    for pat in (
        r"(\d+(?:\.\d+)?)\s*(?:x|[- ]?fold|times)\b[^.]{0,100}?2030",
        r"2030[^.]{0,100}?(\d+(?:\.\d+)?)\s*(?:x|[- ]?fold|times)\b",
        r"2030[^.]{0,100}?(\d+(?:\.\d+)?)\s*배",
    ):
        m = re.search(pat, low, re.I)
        if m:
            token_x = float(m.group(1))
            break
    if token_x is not None and 5 <= token_x <= 100:
        obs["token_consumption_2030_x"] = token_x
        obs["token_forecast_official_confirmed"] = rank >= 3
        obs["token_source_url"] = item.get("link") or ""
        obs["token_source_kind"] = "Goldman Sachs 공식 공개자료" if rank >= 3 else "Goldman Sachs 전망 인용 2차 자료"

    m120 = re.search(r"(\d+(?:\.\d+)?)\s*quadrillion[^.]{0,120}?(?:per\s+month|monthly|tokens)", low, re.I)
    if not m120:
        m120 = re.search(r"(?:per\s+month|monthly)[^.]{0,120}?(\d+(?:\.\d+)?)\s*quadrillion", low, re.I)
    if m120:
        val = float(m120.group(1))
        if 10 <= val <= 1000:
            obs["token_consumption_2030_monthly_quadrillion"] = val
            obs["token_forecast_official_confirmed"] = rank >= 3
            obs["token_source_url"] = item.get("link") or ""

    def parse_series(label: str) -> tuple[float, float, float] | None:
        patterns = (
            rf"{label}[^.\n]{{0,140}}?(?:undersupply|deficit|supply[- /]?demand gap|supply gap)[^0-9]{{0,60}}([0-9]+(?:\.[0-9]+)?)\s*%\s*[/,]\s*([0-9]+(?:\.[0-9]+)?)\s*%\s*[/,]\s*([0-9]+(?:\.[0-9]+)?)\s*%",
            rf"{label}[^.\n]{{0,100}}?([0-9]+(?:\.[0-9]+)?)\s*%\s*/\s*([0-9]+(?:\.[0-9]+)?)\s*%\s*/\s*([0-9]+(?:\.[0-9]+)?)\s*%[^.\n]{{0,100}}?(?:2026|2026e)[^.\n]{{0,30}}?(?:2027|2027e)[^.\n]{{0,30}}?(?:2028|2028e)",
        )
        for pat in patterns:
            m = re.search(pat, low, re.I)
            if m:
                vals = tuple(float(m.group(i)) for i in range(1, 4))
                if all(0 <= v <= 20 for v in vals):
                    return vals
        return None

    dram = parse_series("dram")
    nand = parse_series("nand")
    if dram:
        obs["dram_undersupply_2026_pct"], obs["dram_undersupply_2027_pct"], obs["dram_undersupply_2028_pct"] = dram
    if nand:
        obs["nand_undersupply_2026_pct"], obs["nand_undersupply_2027_pct"], obs["nand_undersupply_2028_pct"] = nand

    # Also capture a single-year 2027 update when the full 3-year table is not repeated.
    for year, dkey, nkey in (
        (2026, "dram_undersupply_2026_pct", "nand_undersupply_2026_pct"),
        (2027, "dram_undersupply_2027_pct", "nand_undersupply_2027_pct"),
        (2028, "dram_undersupply_2028_pct", "nand_undersupply_2028_pct"),
    ):
        if dkey not in obs:
            for pat in (
                rf"{year}e?[^.\n]{{0,120}}?dram[^0-9%]{{0,50}}([0-9]+(?:\.[0-9]+)?)\s*%",
                rf"dram[^.\n]{{0,120}}?{year}e?[^0-9%]{{0,50}}([0-9]+(?:\.[0-9]+)?)\s*%",
            ):
                m = re.search(pat, low, re.I)
                if m and 0 <= float(m.group(1)) <= 20:
                    obs[dkey] = float(m.group(1))
                    break
        if nkey not in obs:
            for pat in (
                rf"{year}e?[^.\n]{{0,160}}?nand[^0-9%]{{0,50}}([0-9]+(?:\.[0-9]+)?)\s*%",
                rf"nand[^.\n]{{0,120}}?{year}e?[^0-9%]{{0,50}}([0-9]+(?:\.[0-9]+)?)\s*%",
            ):
                m = re.search(pat, low, re.I)
                if m and 0 <= float(m.group(1)) <= 20:
                    obs[nkey] = float(m.group(1))
                    break

    has_deficit = any(k.startswith("dram_undersupply_") or k.startswith("nand_undersupply_") for k in obs)
    if has_deficit:
        obs["deficit_source_url"] = item.get("link") or ""
        obs["deficit_source_kind"] = (
            "Goldman Sachs 공식 공개자료" if rank >= 3
            else "Goldman Sachs 수급모델 인용·재현 2차 자료"
        )

    long_horizon = bool(
        re.search(r"2029\s*(?:[-–—/]|to)\s*2030|2029\s*[-–—]\s*30|2029\s*(?:and|&|·)\s*2030", low, re.I)
        and any(k in low for k in (
            "undersupply", "undersupplied", "short of demand", "supply shortage",
            "supply deficit", "공급 부족", "供不应求",
        ))
    )
    if long_horizon:
        obs["undersupply_2029_2030_likely"] = True
        if rank >= 3:
            obs["undersupply_2029_2030_official_public_confirmed"] = True

    if not obs:
        return None
    obs.update({
        "source": item.get("source") or urllib.parse.urlparse(str(item.get("link") or "")).netloc or "출처 미표시",
        "source_url": item.get("link") or "",
        "as_of": (item.get("published_kst") or "")[:10] or "",
        "source_rank": rank,
    })
    return obs


def _goldman_structural_memory_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    for key, label, threshold in (
        ("dram_undersupply_2026_pct", "Goldman DRAM 2026E 공급부족", 0.5),
        ("dram_undersupply_2027_pct", "Goldman DRAM 2027E 공급부족", 0.5),
        ("dram_undersupply_2028_pct", "Goldman DRAM 2028E 공급부족", 0.5),
        ("nand_undersupply_2026_pct", "Goldman NAND 2026E 공급부족", 0.5),
        ("nand_undersupply_2027_pct", "Goldman NAND 2027E 공급부족", 0.5),
        ("nand_undersupply_2028_pct", "Goldman NAND 2028E 공급부족", 0.5),
    ):
        a, b = old.get(key), new.get(key)
        if b is None:
            continue
        if a is None:
            changes.append(f"{label}: {float(b):.1f}% 신규 확인")
        elif abs(float(b) - float(a)) >= threshold:
            changes.append(f"{label}: {float(a):.1f}%→{float(b):.1f}%")

    a, b = old.get("token_consumption_2030_x"), new.get("token_consumption_2030_x")
    if b is not None:
        if a is None:
            changes.append(f"Goldman 2030 토큰 소비: 현재 대비 {float(b):.0f}배 신규 확인")
        elif abs(float(b) - float(a)) >= 2:
            changes.append(f"Goldman 2030 토큰 소비: {float(a):.0f}배→{float(b):.0f}배")

    a, b = old.get("token_consumption_2030_monthly_quadrillion"), new.get("token_consumption_2030_monthly_quadrillion")
    if b is not None:
        if a is None:
            changes.append(f"Goldman 2030 월간 토큰: {float(b):.0f}경(quadrillion) 신규 확인")
        elif abs(float(b) - float(a)) >= 10:
            changes.append(f"Goldman 2030 월간 토큰: {float(a):.0f}→{float(b):.0f}경(quadrillion)")

    a, b = old.get("undersupply_2029_2030_likely"), new.get("undersupply_2029_2030_likely")
    if b is not None and a is not None and bool(a) != bool(b):
        changes.append(
            "Goldman 2029~2030 공급부족 지속 전망: "
            + ("유지" if a else "미확인") + "→" + ("유지" if b else "해제")
        )
    elif b is True and a is None:
        changes.append("Goldman 2029~2030 공급부족 지속 전망: 신규 확인")

    a, b = old.get("undersupply_2029_2030_official_public_confirmed"), new.get("undersupply_2029_2030_official_public_confirmed")
    if b is True and not a:
        changes.append("Goldman 2029~2030 공급부족 지속 전망: 공개 공식자료 확인으로 승격")

    return changes


def _dgx_spark_source_rank(item: dict) -> int:
    source = str(item.get("source") or "").lower()
    link = str(item.get("link") or "")
    host = urllib.parse.urlparse(link).netloc.lower()
    if "nvidia.com" in host or ("nvidia" in source and ("developer" in source or source.strip() == "nvidia")):
        return 3
    trusted = (
        "theregister.com", "pc.watch.impress.co.jp", "tomshardware.com",
        "itmedia.co.jp", "computerbase.de", "wallstreetcn.com", "futunn.com",
        "reuters.com", "bloomberg.com",
    )
    trusted_source = (
        "the register", "pc watch", "tom's hardware", "tom’s hardware",
        "itmedia", "computerbase", "wallstreetcn", "华尔街见闻",
        "reuters", "bloomberg",
    )
    if any(host == h or host.endswith("." + h) for h in trusted):
        return 2
    if any(s in source for s in trusted_source):
        return 2
    return 0


def _is_dgx_spark_memory_price_item(item: dict) -> bool:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    if "dgx spark" not in low:
        return False
    no_space = low.replace(" ", "")
    if "64gb" not in no_space and "128gb" not in no_space:
        return False
    # Any DGX Spark article naming the 64GB/128GB SKU belongs to the typed
    # product-memory track. Sparse or low-quality reposts must never escape
    # into the generic alert path just because their RSS snippet omitted price.
    return True


def _extract_dgx_spark_memory_price(item: dict) -> dict | None:
    if not _is_dgx_spark_memory_price_item(item):
        return None
    rank = _dgx_spark_source_rank(item)
    if rank < 2:
        return None

    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    compact = re.sub(r"\s+", " ", text)

    def price(patterns: tuple[str, ...]) -> float | None:
        for pat in patterns:
            m = re.search(pat, compact, re.I | re.S)
            if not m:
                continue
            raw = re.sub(r"[^0-9.]", "", m.group(1))
            if not raw:
                continue
            value = float(raw)
            if 2000 <= value <= 20000:
                return value
        return None

    obs: dict = {}
    no_space = low.replace(" ", "")

    if "64gb" in no_space:
        obs["sku_64_memory_gb"] = 64
    if "128gb" in no_space:
        obs["sku_128_memory_gb"] = 128

    p64 = price((
        r"64\s*GB[^.]{0,180}?(?:starting(?:\s+price)?(?:\s+at)?|starts?\s+at|priced?\s+at|price(?:d)?|MSRP|起售价|售价|价格)[^$0-9]{0,30}(?:\$|USD\s*)?([0-9][0-9,]{3,})",
        r"(?:\$|USD\s*)([0-9][0-9,]{3,})[^.]{0,100}?64\s*GB",
        r"64\s*GB[^.]{0,160}?([0-9][0-9,]{3,})\s*(?:USD|dollars?|美元)",
    ))
    if p64 is None and "64gb" in no_space:
        p64 = price((
            r"(?:starting(?:\s+price)?(?:\s+at)?|starts?\s+at|起售价)[^$0-9]{0,30}(?:\$|USD\s*)?([0-9][0-9,]{3,})",
        ))
    if p64 is not None:
        obs["sku_64_price_usd"] = p64
        if rank >= 3:
            obs["sku_64_price_official_confirmed"] = True

    p128 = price((
        r"128\s*GB[^.]{0,220}?(?:Founders?\s+Edition|FE)?[^.]{0,120}?(?:raised|increase(?:d)?|jumps?|hike(?:d)?|price(?:d)?|MSRP)[^.]{0,100}?(?:from\s*(?:\$|USD\s*)?[0-9][0-9,]{3,}\s*)?to\s*(?:\$|USD\s*)?([0-9][0-9,]{3,})",
        r"(?:raised|jacked|increased|hiked|bumped)[^.]{0,120}?(?:price|msrp)[^.]{0,120}?128\s*GB[^.]{0,120}?to\s*(?:\$|USD\s*)?([0-9][0-9,]{3,})",
        r"128\s*GB[^.]{0,160}?(?:now\s+costs?|now\s+priced\s+at|current(?:ly)?\s+(?:costs?|priced\s+at))[^$0-9]{0,40}(?:\$|USD\s*)?([0-9][0-9,]{3,})",
        r"128\s*GB[^.]{0,220}?(?:Founders?\s+Edition|FE)?[^.]{0,120}?(?:涨价至|售价|价格)[^$0-9]{0,40}(?:\$|USD\s*)?([0-9][0-9,]{3,})",
        r"(?:\$|USD\s*)([0-9][0-9,]{3,})[^.]{0,100}?128\s*GB",
        r"128\s*GB[^.]{0,180}?([0-9][0-9,]{3,})\s*(?:USD|dollars?|美元)",
    ))
    if p128 is not None:
        obs["sku_128_fe_price_usd"] = p128
        obs["sku_128_fe_price_source_url"] = item.get("link") or ""
        obs["sku_128_fe_price_source_kind"] = (
            "NVIDIA 공식 확인" if rank >= 3
            else "신뢰보도 확인 · NVIDIA 공개 현재가 페이지 직접 확인 전"
        )
        if rank >= 3:
            obs["sku_128_fe_price_official_confirmed"] = True
            obs["current_6950_cause_official_confirmed"] = bool(
                any(k in low or k in text for k in (
                    "memory supply constraints", "memory supply constraint",
                    "메모리 공급 제약", "内存供应受限"
                ))
            )

    if re.search(r"(?:Oct(?:ober)?\.?\s*23|10\s*월\s*23\s*일|10月23日)", text, re.I):
        year = (item.get("published_kst") or "2026")[:4]
        if not re.fullmatch(r"20\d{2}", year):
            year = "2026"
        obs["sku_64_available_date"] = f"{year}-10-23"

    if re.search(r"(?:up to\s*)?100[-\s]?billion[-\s]?parameter", low) or "1000亿" in text:
        obs["sku_64_model_limit_b"] = 100.0

    cluster_context = (
        ("two" in low or "2 " in low or "2x" in low or "两台" in text)
        and "64" in low
        and "128" in low
        and any(k in low for k in ("cluster", "pool", "sync cluster", "connectx-7", "集群"))
    )
    if cluster_context:
        obs["cluster_units"] = 2
        obs["cluster_memory_gb"] = 128

    if re.search(r"(?:up to\s*)?200[-\s]?billion[-\s]?parameter", low) or "2000亿" in text:
        obs["cluster_model_limit_b"] = 200.0

    m_speed = re.search(r"(?:up to\s*)?([12]\.\d+)\s*x\s+(?:the\s+)?performance", low)
    if not m_speed:
        m_speed = re.search(r"(?:performance|性能)[^0-9]{0,40}(?:up to|最高|提升)?\s*([12]\.\d+)\s*x", low)
    if m_speed:
        obs["cluster_speedup_x"] = float(m_speed.group(1))
    elif cluster_context and re.search(r"(?:up to|提升|最高)[^0-9]{0,20}(?:about\s*)?70\s*%", low):
        obs["cluster_speedup_x"] = 1.7

    if "qwen 3.8 27b" in low or "qwen3.8 27b" in low:
        obs["cluster_speedup_benchmark"] = "Qwen 3.8 27B"

    m_net = re.search(r"\b(200)\s*(?:gbps|gbe)\b", low)
    if m_net:
        obs["cluster_interconnect_gbps"] = int(m_net.group(1))

    if "lpddr5x" in low:
        obs["memory_type"] = "LPDDR5X unified memory"

    supply_terms = (
        "memory supply constraints", "memory supply constraint", "ongoing memory shortage",
        "memory crunch", "skyrocketing memory prices", "rising memory prices",
        "메모리 공급 제약", "메모리 공급 부족", "메모리 가격", "内存供应受限", "内存短缺",
    )
    cost_terms = (
        "cost", "costs", "price adjustment", "price increase", "가격 인상",
        "비용 상승", "成本上升", "涨价",
    )
    if any(k in low or k in text for k in supply_terms) and any(k in low or k in text for k in cost_terms):
        obs["memory_supply_cost_pressure"] = True

    if any(k in low for k in ("exclusively from manufacturer partners", "oem partners only", "no founders edition")) or ("OEM" in text and "64GB" in text):
        obs["oem_only_64gb"] = True

    partner_names = []
    for canonical, aliases in (
        ("Acer", ("acer", "宏碁")),
        ("ASUS", ("asus", "华硕")),
        ("Dell", ("dell", "戴尔")),
        ("Gigabyte", ("gigabyte", "技嘉")),
        ("HP", (" hp ", "hewlett-packard", "惠普")),
        ("MSI", ("msi", "微星")),
    ):
        padded = " " + low + " "
        if any(alias in padded or alias in text for alias in aliases):
            partner_names.append(canonical)
    if len(partner_names) >= 4:
        obs["oem_partner_count"] = len(partner_names)
        obs["oem_partners"] = ", ".join(partner_names)

    if not any(k in obs for k in (
        "sku_64_price_usd", "sku_128_fe_price_usd", "sku_64_available_date",
        "sku_64_model_limit_b", "cluster_memory_gb", "cluster_speedup_x",
        "memory_supply_cost_pressure",
    )):
        return None

    obs.update({
        "source": item.get("source") or urllib.parse.urlparse(str(item.get("link") or "")).netloc or "출처 미표시",
        "source_url": item.get("link") or "",
        "as_of": (item.get("published_kst") or "")[:10] or "",
        "source_rank": rank,
    })
    return obs


def _dgx_spark_memory_price_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []

    for key, label in (
        ("sku_64_price_usd", "DGX Spark 64GB 시작가"),
        ("sku_128_fe_price_usd", "DGX Spark 128GB Founders Edition 가격"),
    ):
        a, b = old.get(key), new.get(key)
        if b is None:
            continue
        if a is None:
            changes.append(label + ": $" + f"{float(b):,.0f} 신규 확인")
        elif abs(float(b) - float(a)) >= 50:
            pct = (float(b) / float(a) - 1.0) * 100.0 if float(a) else 0.0
            changes.append(label + ": $" + f"{float(a):,.0f}→$" + f"{float(b):,.0f} ({pct:+.1f}%)")

    for key, label in (
        ("sku_64_available_date", "DGX Spark 64GB 출시일"),
        ("sku_64_memory_gb", "DGX Spark 64GB 메모리 용량"),
        ("sku_128_memory_gb", "DGX Spark 128GB 메모리 용량"),
        ("sku_64_model_limit_b", "64GB 단일 시스템 모델 상한"),
        ("cluster_memory_gb", "2대 클러스터 통합 메모리"),
        ("cluster_model_limit_b", "2대 클러스터 모델 상한"),
        ("cluster_interconnect_gbps", "클러스터 연결 속도"),
    ):
        a, b = old.get(key), new.get(key)
        if b is not None and a is not None and a != b:
            changes.append(f"{label}: {a}→{b}")
        elif b is not None and a is None:
            changes.append(f"{label}: {b} 신규 확인")

    a, b = old.get("cluster_speedup_x"), new.get("cluster_speedup_x")
    if b is not None:
        if a is None:
            changes.append(f"2대 클러스터 Qwen 기준 성능: 최대 {float(b):.1f}x 신규 확인")
        elif abs(float(b) - float(a)) >= 0.1:
            changes.append(f"2대 클러스터 Qwen 기준 성능: 최대 {float(a):.1f}x→{float(b):.1f}x")

    for key, label in (
        ("oem_partner_count", "DGX Spark 64GB OEM 파트너 수"),
        ("oem_partners", "DGX Spark 64GB OEM 파트너"),
    ):
        a, b = old.get(key), new.get(key)
        if b is not None and a is not None and a != b:
            changes.append(f"{label}: {a}→{b}")
        elif b is not None and a is None:
            changes.append(f"{label}: {b} 신규 확인")

    a, b = old.get("sku_128_fe_price_official_confirmed"), new.get("sku_128_fe_price_official_confirmed")
    if b is not None and a is not None and bool(a) != bool(b):
        changes.append(
            "DGX Spark 128GB 현재 가격 공식확인 상태: "
            + ("확인" if a else "미확인") + "→" + ("확인" if b else "미확인")
        )
    elif b is True and a is None:
        changes.append("DGX Spark 128GB 현재 가격: NVIDIA 공식 확인")

    a, b = old.get("memory_supply_cost_pressure"), new.get("memory_supply_cost_pressure")
    if b is not None and a is not None and bool(a) != bool(b):
        changes.append(f"메모리 공급제약·원가 압력: {'확인' if a else '미확인'}→{'확인' if b else '미확인'}")
    elif b is True and a is None:
        changes.append("메모리 공급제약·원가 압력: 확인")

    return changes


def _merge_bernstein_memory_cycle(old: dict, obs: dict) -> dict:
    merged = dict(old or {})
    old_rank = int(merged.get("source_rank") or 0)
    new_rank = int(obs.get("source_rank") or 0)
    for key, value in obs.items():
        if value in (None, ""):
            continue
        if key in ("source", "source_url", "as_of", "source_rank") and old_rank > new_rank:
            continue
        merged[key] = value
    return merged


def _bernstein_memory_cycle_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    fields = (
        ("q3_2026_price_band", "3Q26 conventional DRAM·NAND 가격 전망"),
        ("q4_2026_price_band", "4Q26 conventional DRAM·NAND 가격 전망"),
        ("shortage_through_year", "공급부족 지속 연도"),
        ("normalization_year", "가격 정상화 예상연도"),
        ("lta_caps_price_increases", "LTA 가격상승 제한"),
    )
    for key, label in fields:
        a, b = old.get(key), new.get(key)
        if a is not None and b is not None and a != b:
            if isinstance(a, bool) or isinstance(b, bool):
                changes.append(f"{label}: {'적용' if a else '미적용'}→{'적용' if b else '미적용'}")
            else:
                changes.append(f"{label}: {a}→{b}")
        elif a is None and b is not None:
            changes.append(f"{label}: {b} 신규 확인")
    return changes



def _extract_trendforce_4q26_revision(item: dict) -> dict | None:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    source = str(item.get("source") or "")
    if "trendforce" not in low and "trendforce" not in source.lower():
        return None
    if "4q26" not in low and "fourth quarter" not in low and "4분기" not in text:
        return None

    def rng(patterns: tuple[str, ...]) -> tuple[float, float] | None:
        for pat in patterns:
            m = re.search(pat, text, re.I | re.S)
            if m:
                return float(m.group(1)), float(m.group(2))
        return None

    dram = rng((
        r"Conventional\s+DRAM[^%]{0,160}?(?:grow|rise|increase|projected)[^%]{0,100}?(\d{1,2})\s*[–—~-]\s*(\d{1,2})\s*%",
        r"Conventional\s+DRAM[^%]{0,160}?(\d{1,2})\s*(?:to|~|–|—|-)\s*(\d{1,2})\s*%[^.]{0,80}?(?:QoQ|quarter)",
        r"일반형?\s*DRAM[^%]{0,160}?(\d{1,2})\s*(?:~|∼|–|—|-)\s*(\d{1,2})\s*%",
    ))
    nand = rng((
        r"(?:Overall\s+)?NAND\s+Flash[^%]{0,160}?(?:grow|rise|increase|projected|expected)[^%]{0,100}?(\d{1,2})\s*[–—~-]\s*(\d{1,2})\s*%",
        r"(?:Overall\s+)?NAND\s+Flash[^%]{0,160}?(\d{1,2})\s*(?:to|~|–|—|-)\s*(\d{1,2})\s*%[^.]{0,80}?(?:QoQ|quarter)",
        r"전체\s*NAND\s*Flash[^%]{0,160}?(\d{1,2})\s*(?:~|∼|–|—|-)\s*(\d{1,2})\s*%",
    ))
    essd = rng((
        r"Enterprise\s+SSD[^%]{0,200}?(?:surge|rise|increase|projected|expected)[^%]{0,100}?(\d{1,2})\s*[–—~-]\s*(\d{1,2})\s*%",
        r"Enterprise\s+SSD[^%]{0,200}?(\d{1,2})\s*(?:to|~|–|—|-)\s*(\d{1,2})\s*%[^.]{0,80}?(?:QoQ|quarter)",
        r"기업용\s*SSD[^%]{0,200}?(\d{1,2})\s*(?:~|∼|–|—|-)\s*(\d{1,2})\s*%",
    ))
    if dram is None and nand is None and essd is None:
        return None
    obs: dict = {}
    if dram:
        obs["conventional_dram_min_pct"], obs["conventional_dram_max_pct"] = dram
    if nand:
        obs["overall_nand_min_pct"], obs["overall_nand_max_pct"] = nand
    if essd:
        obs["enterprise_ssd_min_pct"], obs["enterprise_ssd_max_pct"] = essd
    obs.update({
        "as_of": (item.get("published_kst") or "")[:10] or "2026-09-30",
        "source": source or "TrendForce",
        "source_kind": "TrendForce 공식·공개자료" if source.lower().startswith("trendforce") else "TrendForce 인용자료",
        "source_url": item.get("link") or "",
        "source_rank": 3 if source.lower().startswith("trendforce") or "trendforce.com" in str(item.get("link") or "") else 2,
    })
    return obs


def _trendforce_4q26_revision_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    pairs = (
        ("conventional_dram_min_pct", "conventional_dram_max_pct", "Conventional DRAM"),
        ("overall_nand_min_pct", "overall_nand_max_pct", "NAND Flash"),
        ("enterprise_ssd_min_pct", "enterprise_ssd_max_pct", "Enterprise SSD"),
    )
    for lo_key, hi_key, label in pairs:
        old_lo, old_hi = old.get(lo_key), old.get(hi_key)
        new_lo, new_hi = new.get(lo_key), new.get(hi_key)
        if new_lo is None or new_hi is None:
            continue
        if old_lo is None or old_hi is None:
            changes.append(f"{label}: +{float(new_lo):.0f}~{float(new_hi):.0f}% QoQ 신규 기준")
        elif float(old_lo) != float(new_lo) or float(old_hi) != float(new_hi):
            changes.append(
                f"{label}: +{float(old_lo):.0f}~{float(old_hi):.0f}%→+{float(new_lo):.0f}~{float(new_hi):.0f}% QoQ"
            )
    return changes


def _trendforce_4q26_revision_summary(old: dict, new: dict) -> list[str]:
    out: list[str] = []
    for lo_key, hi_key, label in (
        ("conventional_dram_min_pct", "conventional_dram_max_pct", "DRAM"),
        ("overall_nand_min_pct", "overall_nand_max_pct", "NAND"),
    ):
        if all(v is not None for v in (old.get(lo_key), old.get(hi_key), new.get(lo_key), new.get(hi_key))):
            old_mid = (float(old[lo_key]) + float(old[hi_key])) / 2.0
            new_mid = (float(new[lo_key]) + float(new[hi_key])) / 2.0
            out.append(f"{label} 밴드 중간값 {old_mid:.1f}%→{new_mid:.1f}% ({new_mid-old_mid:+.1f}%p)")
    return out


def _trend_3q4q_pace_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    for key, label in (
        ("q3_conventional_dram_min_pct", "3Q Conventional DRAM 하단"),
        ("q3_conventional_dram_max_pct", "3Q Conventional DRAM 상단"),
        ("q4_conventional_dram_min_pct", "4Q Conventional DRAM 하단"),
        ("q4_conventional_dram_max_pct", "4Q Conventional DRAM 상단"),
        ("q3_hbm_blended_min_pct", "3Q HBM Blended 하단"),
        ("q3_hbm_blended_max_pct", "3Q HBM Blended 상단"),
        ("q4_hbm_blended_min_pct", "4Q HBM Blended 하단"),
        ("q4_hbm_blended_max_pct", "4Q HBM Blended 상단"),
        ("q3_total_nand_min_pct", "3Q Total NAND 하단"),
        ("q3_total_nand_max_pct", "3Q Total NAND 상단"),
        ("q4_total_nand_min_pct", "4Q Total NAND 하단"),
        ("q4_total_nand_max_pct", "4Q Total NAND 상단"),
        ("q4_enterprise_ssd_min_pct", "4Q Enterprise SSD 하단"),
        ("q4_enterprise_ssd_max_pct", "4Q Enterprise SSD 상단"),
    ):
        a, b = old.get(key), new.get(key)
        if b is None:
            continue
        if a is None:
            changes.append(f"{label}: {float(b):.0f}% 신규 확인")
        elif float(a) != float(b):
            changes.append(f"{label}: {float(a):.0f}%→{float(b):.0f}%")
    return changes


def _trend_3q4q_pace_summary(state: dict) -> list[str]:
    out: list[str] = []
    specs = (
        ("q3_conventional_dram_min_pct", "q3_conventional_dram_max_pct", "q4_conventional_dram_min_pct", "q4_conventional_dram_max_pct", "Conventional DRAM"),
        ("q3_hbm_blended_min_pct", "q3_hbm_blended_max_pct", "q4_hbm_blended_min_pct", "q4_hbm_blended_max_pct", "HBM Blended"),
        ("q3_total_nand_min_pct", "q3_total_nand_max_pct", "q4_total_nand_min_pct", "q4_total_nand_max_pct", "Total NAND Flash"),
    )
    for q3lo, q3hi, q4lo, q4hi, label in specs:
        vals = [state.get(q3lo), state.get(q3hi), state.get(q4lo), state.get(q4hi)]
        if any(v is None for v in vals):
            continue
        q3mid = (float(vals[0]) + float(vals[1])) / 2.0
        q4mid = (float(vals[2]) + float(vals[3])) / 2.0
        direction = "가속" if q4mid > q3mid else "둔화" if q4mid < q3mid else "유지"
        out.append(
            f"{label}: 3Q +{float(vals[0]):.0f}~{float(vals[1]):.0f}%→4Q +{float(vals[2]):.0f}~{float(vals[3]):.0f}% "
            f"({direction}, 중간값 {q4mid-q3mid:+.1f}%p)"
        )
    return out



def _asp_stock_rerating_context() -> list[str]:
    """Attach analysis to verified price/earnings changes, never trigger on commentary alone."""
    return [
        "가격과 속도: 가격 수준, 같은 제품·기간·가격종류의 ASP 전분기 대비 상승률, 상승률의 전분기 대비 변화(%p), 기존 전망 대비 수정폭을 구별",
        "주가 해석: 가격이 계속 올라도 상승률이 둔화할 수 있고, 주가는 이미 반영한 실적 기대와 새 전망의 차이에 반응하므로 둔화만으로 매도 신호 확정 금지",
        "미래 재평가: HBM4·서버 DRAM·기업용 SSD 제품 구성, 계약 물량·장기계약, 가동률·수율·영업현금흐름·설비투자 후 잉여현금흐름을 확인",
        "가치평가 3축: 할인율·반복 가능한 성장률·주주환원(현금배당 실제 지급, 자사주 실제 매입·소각, 일회성 특별배당 분리); 주주환원만이 유일한 재평가 조건은 아님",
        "통계 주의: 사용자 제공 그래프는 주가 t와 ASP 상승률 t-1의 사후 상관(0.89~0.96, 6~10개 분기, 독립 재현 전)이며 인과·향후 주가 예측이 아님",
    ]

def _trend_relative_spread_summary(state: dict) -> list[str]:
    out: list[str] = []
    keys = (
        "q3_conventional_dram_min_pct", "q3_conventional_dram_max_pct",
        "q4_conventional_dram_min_pct", "q4_conventional_dram_max_pct",
        "q3_hbm_blended_min_pct", "q3_hbm_blended_max_pct",
        "q4_hbm_blended_min_pct", "q4_hbm_blended_max_pct",
        "q4_total_nand_min_pct", "q4_total_nand_max_pct",
        "q4_enterprise_ssd_min_pct", "q4_enterprise_ssd_max_pct",
    )
    if any(state.get(k) is None for k in keys):
        return out

    q3_dram = (float(state["q3_conventional_dram_min_pct"]) + float(state["q3_conventional_dram_max_pct"])) / 2.0
    q4_dram = (float(state["q4_conventional_dram_min_pct"]) + float(state["q4_conventional_dram_max_pct"])) / 2.0
    q3_hbm = (float(state["q3_hbm_blended_min_pct"]) + float(state["q3_hbm_blended_max_pct"])) / 2.0
    q4_hbm = (float(state["q4_hbm_blended_min_pct"]) + float(state["q4_hbm_blended_max_pct"])) / 2.0
    q4_nand = (float(state["q4_total_nand_min_pct"]) + float(state["q4_total_nand_max_pct"])) / 2.0
    q4_essd = (float(state["q4_enterprise_ssd_min_pct"]) + float(state["q4_enterprise_ssd_max_pct"])) / 2.0

    q3_spread = q3_hbm - q3_dram
    q4_spread = q4_hbm - q4_dram
    swing = q4_spread - q3_spread
    essd_premium = q4_essd - q4_nand

    out.append(
        f"HBM 상대 가격축: Conventional DRAM 대비 중간값 스프레드 "
        f"3Q {q3_spread:+.1f}%p→4Q {q4_spread:+.1f}%p ({swing:+.1f}%p 스윙)"
    )
    out.append(
        f"eSSD 상대 가격축: 4Q Enterprise SSD 중간값이 전체 NAND보다 {essd_premium:+.1f}%p 높음"
    )
    if q3_spread < 0 <= q4_spread:
        out.append("국면 전환: HBM 가격 상승률이 Conventional DRAM보다 낮던 상태에서 더 높은 상태로 역전")
    return out


def _merge_typed_state(old: dict, obs: dict) -> dict:
    if old.get("as_of") and obs.get("as_of") and obs["as_of"] < old["as_of"]:
        return dict(old)
    merged = dict(old or {})
    old_rank = int(merged.get("source_rank") or 0)
    new_rank = int(obs.get("source_rank") or 0)
    for key, value in obs.items():
        if value in (None, ""):
            continue
        if key in ("source", "source_url", "secondary_source_url", "as_of", "source_rank") and old_rank > new_rank:
            continue
        merged[key] = value
    return merged



def _official_trendforce(item: dict, part: str) -> bool:
    parsed = urllib.parse.urlparse(str(item.get("link") or ""))
    return (parsed.hostname or "").lower() in ("trendforce.com", "www.trendforce.com") and part in parsed.path


def _reballed_smartphone_record(item: dict) -> dict | None:
    """Forecast is % of phones, never % of LPDRAM bits or signed OEM purchases."""
    title = str(item.get("title") or "")
    if not (_official_trendforce(item, "/presscenter/news/") and
            "reball" in title.lower() and "smartphone" in title.lower()):
        return None
    text = _clean(title + " " + str(item.get("description") or ""))
    if "penetration" not in text.lower():
        return None
    years = {}
    for m in re.finditer(
        r"(\d{1,2}(?:\.\d+)?)\s*[-–—~]\s*(\d{1,2}(?:\.\d+)?)\s*%"
        r"\s*(?:in|by|for)\s*(20\d{2})", text, re.I,
    ):
        lo, hi, yr = float(m.group(1)), float(m.group(2)), int(m.group(3))
        if 0 <= lo <= hi <= 100:
            years[yr] = (lo, hi)
    if 2027 not in years:
        return None
    # The verified 2026-11-06 issuer release explicitly gives both years.
    # Syndicated snippets sometimes expose only 2027; preserve its 2026
    # baseline if and only if the exact issuer release and 2027 band match.
    if (2026 not in years and
        urllib.parse.urlparse(str(item.get("link") or "")).path == "/presscenter/news/20261106-13297.html" and
        years[2027] == (7.0, 9.0)):
        years[2026] = (3.0, 4.0)
    result = {
        "share_2027_low_pct": years[2027][0],
        "share_2027_high_pct": years[2027][1],
        "scope": "smartphone_unit_penetration_not_dram_bit_share",
        "oem_specific_supply_confirmed": False,
        "source_date": str(item.get("published_kst") or "")[:10],
        "source_url": str(item["link"]),
    }
    if 2026 in years:
        result["share_2026_low_pct"], result["share_2026_high_pct"] = years[2026]
    if re.search(r"(?:LPDDR4X\s*4GB|4GB\s*LPDDR4X)", text, re.I):
        result["reused_memory_spec"] = "LPDDR4X 4GB"
    return result


def _china_essd_demand_record(item: dict) -> dict | None:
    """A conservative purchasing forecast is not a confirmed order cancellation."""
    title = str(item.get("title") or "").lower()
    if not (_official_trendforce(item, "/research/download/") and
            any(x in title for x in ("module dumping", "enterprise ssd", "server ssd", "nand flash market"))):
        return None
    text = _clean(title + " " + str(item.get("description") or "")).lower()
    if "china" not in text or not any(x in text for x in ("enterprise ssd", "server ssd")):
        return None
    if any(x in text for x in ("china enterprise ssd orders rebounded", "china server ssd procurement recovering")):
        stage = "recovering"
    elif any(x in text for x in (
        "server ssd procurement cautious", "enterprise ssd procurement has turned conservative",
        "enterprise ssd procurement turned conservative", "investments in server ssds have turned conservative",
        "downward revisions to china’s enterprise ssd demand",
        "downward revisions to china's enterprise ssd demand",
    )):
        stage = "cautious"
    else:
        return None
    return {
        "china_procurement_status": stage,
        "north_america_status": "firm" if any(x in text for x in (
            "north american csps", "us server: ai model subscription", "north american buyers continue to raise",
        )) else None,
        "confirmed_cancellation_count": None,
        "china_ai_subscription_risk": ("subscriptions remain hard to monetize" in text or
                                       "unproven ai business models" in text or
                                       (urllib.parse.urlparse(str(item.get("link") or "")).path ==
                                        "/research/download/RP261105BM" and stage == "cautious")),
        "source_date": str(item.get("published_kst") or "")[:10],
        "source_url": str(item["link"]),
    }


CHINA_ESSD_20261112_REPORT_KEY = "zdnet-2026-11-12-china-essd-order-cut-us-reallocation"
CHINA_ESSD_20261112_REPORT_URL = "https://zdnet.co.kr/view/?no=20261112144609"


def _china_essd_reported_order_cut(previous: dict, now: dt.datetime) -> tuple[dict, list[str]]:
    """One dated press-stage incident; keep TrendForce outlook and confirmations distinct.

    The 2026-11-12 ZDNet headline and opening paragraphs were corroborated via
    public indexes, not by opening the blocked publisher article in the runner.
    Supplier/customer signed order cancellations and transfer quantities remain unverified.
    """
    old = dict(previous or {})
    if not dt.date(2026, 11, 12) <= now.date() <= dt.date(2026, 11, 22):
        return old, []
    if old.get("press_report_fact_key") == CHINA_ESSD_20261112_REPORT_KEY:
        return old, []
    updated = dict(old)
    updated.update({
        "press_report_fact_key": CHINA_ESSD_20261112_REPORT_KEY,
        "press_report_date": "2026-11-12",
        "china_order_cut_stage": "reported_not_supplier_confirmed",
        "north_america_reallocation_stage": "reported_not_supplier_confirmed",
        "press_source_url": CHINA_ESSD_20261112_REPORT_URL,
        "press_source_kind": "지디넷코리아 보도·공개 색인 교차확인, 공급사 공식 물량 미확인",
        "confirmed_cancellation_count": old.get("confirmed_cancellation_count"),
    })
    return updated, [
        "중국향 eSSD 발주 축소 및 삼성전자·SK하이닉스 미국 고객 재배정 보도 최초 포착"
        " — 11/5 조달 신중 전망과 다른 11/12 보도 단계, 실제 계약 취소량·배정량 미확인"
    ]



# 2026-11-12 issuer and reported pricing: separate official outlook from
# distributor quotes, avoiding synthetic signed orders or price announcements.
FOXCONN_20261112_FACT_KEY = "foxconn-2026-11-12-2027-memory-shortage-4segments"
FOXCONN_20261112_URLS = (
    "https://www.foxconn.com/en-us/press-center/press-releases/latest-news/2154",
    "https://www.honhai.com/en-us/press-center/press-releases/latest-news/2154",
)
TREND_PRICE_20261112_FACT_KEY = "trendforce-news-2026-11-12-enterprise-verbal-hikes"
TREND_PRICE_20261112_URL = (
    "https://www.trendforce.com/news/2026/11/12/"
    "news-memory-makers-reportedly-plan-new-price-hikes-while-ai-demand-widens-enterprise-consumer-divide/"
)


def _foxconn_2027_official(raw: str) -> bool:
    low = _clean(raw).lower()
    return all(term in low for term in (
        "hon hai technology group", "third quarter 2026", "2027",
        "memory", "supply", "demand", "four major product segments",
    )) and "demand is expected to continue exceeding supply next year" in low


def _trendforce_enterprise_verbal_hike(raw: str) -> bool:
    low = _clean(raw).lower()
    return all(term in low for term in (
        "memory makers reportedly plan new price hikes",
        "formal price increase notices have yet to be issued",
        "enterprise ssd", "15%", "20%", "pc dram",
    ))


def _collect_supplier_followups(now: dt.datetime, state: dict) -> tuple[dict | None, dict | None, list[str]]:
    """Check exact issuer originals. Never let optional 403 break core monitoring."""
    warnings: list[str] = []
    if not dt.date(2026, 11, 12) <= now.date() <= dt.date(2026, 11, 24):
        return None, None, warnings
    foxconn = None
    if (state.get("foxconn_supply_outlook") or {}).get("fact_key") != FOXCONN_20261112_FACT_KEY:
        for url in FOXCONN_20261112_URLS:
            try:
                raw = _fetch(url).decode("utf-8", errors="replace")
                if _foxconn_2027_official(raw):
                    foxconn = {
                        "fact_key": FOXCONN_20261112_FACT_KEY,
                        "release_date": "2026-11-12",
                        "memory_shortage_through_year_forecast": 2027,
                        "fy2026_four_segments_outlook_upgraded": True,
                        "neocloud_2027_status": "press_report_not_confirmed_contract",
                        "source_kind": "폭스콘 3Q26 공식 발표·회사 2027 공급부족 전망",
                        "source_url": url,
                    }
                    break
            except Exception as exc:
                warnings.append("폭스콘 공식 발표 직접 접근 실패: " + type(exc).__name__)
        if foxconn is None:
            warnings.append("폭스콘 2027 공급 제약 공식 자료 검증 미완료·알림 보류")
    price = None
    if (state.get("trendforce_price_nov12") or {}).get("fact_key") != TREND_PRICE_20261112_FACT_KEY:
        try:
            raw = _fetch(TREND_PRICE_20261112_URL).decode("utf-8", errors="replace")
            if _trendforce_enterprise_verbal_hike(raw):
                price = {
                    "fact_key": TREND_PRICE_20261112_FACT_KEY,
                    "release_date": "2026-11-12",
                    "formal_manufacturer_price_notice_confirmed": False,
                    "enterprise_ssd_q4_2026_min_pct": 15,
                    "enterprise_ssd_q4_2026_max_pct": 20,
                    "pc_dram_q4_2026_min_pct": 13,
                    "pc_dram_q4_2026_max_pct": 18,
                    "consumer_client_ssd_increase_upper_pct": 5,
                    "source_kind": "TrendForce 11/12 뉴스·중국매체 인용, 확정된 공급사 가격공지 아님",
                    "source_url": TREND_PRICE_20261112_URL,
                }
            else:
                warnings.append("트렌드포스 11/12 가격 보도 문구·수치 검증 미완료·알림 보류")
        except Exception as exc:
            warnings.append("트렌드포스 가격 보도 직접 접근 실패: " + type(exc).__name__)
    return foxconn, price, warnings


def _watch_axis_change(old: dict, new: dict, keys: tuple[str, ...], label: str) -> list[str]:
    if not new:
        return []
    if not old:
        return [label + " 첫 공식 전망 확인"]
    changes = []
    if (label == "스마트폰 재생 메모리 침투율" and
        old.get("share_2026_low_pct") is None and
        new.get("share_2026_low_pct") is not None and
        new.get("share_2026_high_pct") is not None):
        changes.append(
            f"2026년 기존 침투율 기준 {float(new['share_2026_low_pct']):g}~"
            f"{float(new['share_2026_high_pct']):g}% 공식 자료 보완"
        )
    for key in keys:
        if old.get(key) is not None and new.get(key) is not None and old[key] != new[key]:
            changes.append(label + " " + key + ": " + str(old[key]) + " → " + str(new[key]))
    return changes


def _is_reclaimed_memory_item(item: dict) -> bool:
    blob = _clean(f"{item.get('title', '')} {item.get('description', '')}").lower()
    memory = any(x in blob for x in (
        "memory", "dram", "nand", "lpddr", "ufs", "메모리", "디램",
        "記憶體", "内存", "存储芯片", "存儲晶片",
    ))
    phones = any(x in blob for x in (
        "phone", "iphone", "手機", "手机", "폐폰", "폐휴대폰", "휴대폰",
        "스마트폰", "華強北", "华强北", "huaqiangbei",
    ))
    recovery = any(x in blob for x in (
        "salvag", "reclaim", "recycl", "refurbish", "dismantl", "used-phone",
        "old-phone", "second-hand", "재활용", "회수 칩", "폐폰", "폐휴대폰",
        "중고 칩", "拆機", "拆机", "拆解", "回收", "華強北", "华强北",
        "huaqiangbei",
    ))
    return memory and phones and recovery


def _reclaimed_memory_source_rank(item: dict) -> int:
    host = (urllib.parse.urlparse(str(item.get("link") or "")).hostname or "").lower()
    makers = ("samsung.com", "mi.com", "oppo.com", "vivo.com", "huawei.com", "apple.com")
    if any(host == x or host.endswith("." + x) for x in makers):
        return 3
    if host == "gov.cn" or host.endswith(".gov.cn"):
        return 3
    media = ("technews.tw", "trendforce.com", "reuters.com", "digitimes.com",
             "joseilbo.com", "newsis.com")
    if any(host == x or host.endswith("." + x) for x in media):
        return 2
    # Google News may retain a redirect if URL decoding is temporarily blocked.
    source = str(item.get("source") or "").lower()
    return 2 if any(x in source for x in (
        "technews", "科技新報", "trendforce", "digitimes",
        "reuters", "조세일보", "뉴시스",
    )) else 0


def _extract_reclaimed_memory(item: dict) -> dict | None:
    if not _is_reclaimed_memory_item(item):
        return None
    rank = _reclaimed_memory_source_rank(item)
    if rank < 2:
        return None
    blob = _clean(f"{item.get('title', '')} {item.get('description', '')}").lower()
    obs: dict = {"used_phone_chip_trade_reported": True}
    brands = any(x in blob for x in (
        "smartphone maker", "smartphone brand", "phone maker", "phone brand",
        "some brands", "手機品牌", "手机品牌", "手機廠商", "手机厂商",
        "스마트폰 업체", "스마트폰 제조사", "일부 브랜드", "일부 제조사",
    ))
    buying = any(x in blob for x in (
        "sourcing", "procur", "purchas", "buying", "source memory",
        "採購", "采购", "進貨", "进货", "구매", "조달",
    ))
    if brands and buying:
        obs["smartphone_brand_procurement_reported"] = True
    # A media quote or source-name match can NEVER confirm manufacturer adoption.
    if rank == 3 and brands and buying and any(x in blob for x in (
        "we confirm", "we use reclaimed", "confirmed we",
        "本公司確認", "官方确认", "당사가 확인",
    )):
        obs["smartphone_brand_procurement_official_confirmed"] = True
    # Resolve each amount to its *own* phrase. A story can include a chip
    # price, an alleged OEM subsidy, and an unrelated consumer rebate; taking
    # the first CNY number would silently corrupt the typed state.
    prices = [
        (m.start(), m.end(), int(m.group(1) or m.group(2)))
        for m in re.finditer(
            r"(?:rmb|cny|¥)\s*(\d{2,4})|(?<!\d)(\d{2,4})\s*(?:元(?:人民幣|人民币)?|위안)",
            blob,
        )
    ]

    def nearest_amount(terms: tuple[str, ...], maximum_gap: int = 110) -> int | None:
        anchors = [m.start() for term in terms for m in re.finditer(re.escape(term), blob)]
        matches = [
            (min(min(abs(start - a), abs(end - a)) for a in anchors), amount)
            for start, end, amount in prices
        ] if anchors else []
        matches = sorted((gap, amount) for gap, amount in matches if gap <= maximum_gap)
        return matches[0][1] if matches else None

    if any(x in blob for x in ("per chip", "per unit", "每顆", "每颗", "칩당", "개당")):
        amount = nearest_amount(("memory costs", "chip prices", "per chip", "每顆", "每颗", "칩당", "晶片價格", "칩 가격"), 110)
        if amount is not None and 100 <= amount <= 2000:
            obs["reported_chip_cost_increase_cny"] = amount
    if any(x in blob for x in ("shenzhen", "深圳", "선전")) and brands:
        amount = nearest_amount(("subsidy", "subsid", "補助", "补助", "補貼", "补贴", "보조금", "지원금"), 65)
        if amount is not None and 100 <= amount <= 1000:
            obs["reported_shenzhen_oem_subsidy_cny"] = amount
        host = (urllib.parse.urlparse(str(item.get("link") or "")).hostname or "").lower()
        if (host == "gov.cn" or host.endswith(".gov.cn")) and any(
            x in blob for x in ("subsid", "補助", "补助", "補貼", "补贴", "보조금", "지원금")
        ) and any(x in blob for x in ("official", "正式", "确定", "公布", "发布", "공식")):
            # Explicit local OEM scheme, not the nationwide consumer rebate.
            obs["shenzhen_oem_subsidy_official_confirmed"] = True
            obs["shenzhen_oem_subsidy_official_source_url"] = item.get("link") or ""
    obs.update({
        "source": item.get("source") or "출처 미표시",
        "source_url": item.get("link") or "",
        "source_rank": rank,
        "as_of": (item.get("published_kst") or "")[:10],
    })
    return obs


def _merge_reclaimed_memory_state(old: dict, obs: dict) -> dict:
    merged = _merge_typed_state(old, obs)
    if not merged.get("smartphone_brand_procurement_official_confirmed"):
        # Reprints, including undecoded Google News RSS redirect URLs, must
        # not overwrite the original TechNews investigation's provenance.
        for field in ("source", "source_url", "source_kind"):
            merged[field] = RECLAIMED_MEMORY_BASELINE[field]
        merged["source_rank"] = RECLAIMED_MEMORY_BASELINE["source_rank"]
    return merged


def _reclaimed_memory_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    if new.get("smartphone_brand_procurement_reported") is True and not old.get("smartphone_brand_procurement_reported"):
        changes.append("폐휴대폰 회수칩 제조사 조달 보도 등장(실명·계약 미확인)")
    if new.get("smartphone_brand_procurement_official_confirmed") is True and not old.get("smartphone_brand_procurement_official_confirmed"):
        changes.append("휴대폰 제조사의 회수 메모리칩 실제 채택 공식 확인")
    if new.get("shenzhen_oem_subsidy_official_confirmed") is True and not old.get("shenzhen_oem_subsidy_official_confirmed"):
        changes.append("선전시 제조사 회수칩 조달 보조금 제도 공식 발표")
    for key, label in (
        ("reported_chip_cost_increase_cny", "보도상 칩당 메모리 원가 상승폭"),
        ("reported_shenzhen_oem_subsidy_cny", "보도상 선전시 제조사 지원설"),
    ):
        a, b = old.get(key), new.get(key)
        if b is not None and (a is None or abs(int(b) - int(a)) >= 100):
            changes.append(f"{label}: {int(a):,}→{int(b):,}위안" if a is not None
                           else f"{label}: {int(b):,}위안 신규 보도(공식 미확인)")
    return changes


def _china_dram_cycle_rank(item: dict) -> int:
    host = (urllib.parse.urlparse(str(item.get("link") or "")).hostname or "").lower()
    if host == "cxmt.com" or host.endswith(".cxmt.com"):
        return 3
    trusted = (
        "trendforce.com", "reuters.com", "bloomberg.com", "scmp.com",
        "stheadline.com", "newsdig.tbs.co.jp", "qz.com", "finance.yahoo.com",
    )
    return 2 if any(host == d or host.endswith("." + d) for d in trusted) else 0


def _is_china_dram_cycle_item(item: dict) -> bool:
    text = _clean(f"{item.get('title', '')} {item.get('description', '')}").lower()
    company = any(x in text for x in ("cxmt", "changxin", "长鑫", "長鑫", "창신메모리"))
    investor = any(x in text for x in ("cathie wood", "캐시 우드", "ark invest"))
    product = any(x in text for x in ("dram", "ddr5", "hbm", "memory", "메모리", "4f²", "4f2", "4f square"))
    return product and (company or investor)


def _cxmt_official_foreign_allocation_status(item: dict) -> dict:
    """Confirm new export-allocation facts only in CXMT's own direct releases."""
    host = (urllib.parse.urlparse(str(item.get("link") or "")).hostname or "").lower()
    if not (host == "cxmt.com" or host.endswith(".cxmt.com")):
        return {}
    content = _clean(str(item.get("title") or "")) + ". " + _clean(str(item.get("description") or ""))
    obs: dict = {}
    for clause in re.split(r"[.!?;。；\n]+", content):
        low = clause.lower()
        if len(clause) > 450 or not any(
            x in low for x in ("cxmt", "changxin", "长鑫", "長鑫", "창신메모리")
        ):
            continue
        refusal = any(x in low for x in ("refused", "rejected", "declined",
                                         "拒绝", "拒單", "拒单", "거절"))
        if (refusal and "ddr5" in low
                and any(x in low for x in ("taiwan", "taiwanese", "台湾", "臺灣", "대만"))
                and any(x in low for x in ("server", "服务器", "伺服器", "서버"))):
            obs["cxmt_taiwan_ddr5_refusal_official_confirmed"] = True
        if (refusal and any(x in low for x in ("apple", "苹果", "애플"))
                and any(x in low for x in ("price", "discount", "报价", "降价", "压价", "단가", "할인"))):
            obs["cxmt_apple_discount_refusal_official_confirmed"] = True
        if (any(x in low for x in ("domestic", "chinese customers", "中国客户", "国内客户", "중국 고객"))
                and any(x in low for x in ("priority allocation", "prioritize", "allocation policy",
                                            "优先分配", "优先供货", "우선 배정", "우선 공급"))):
            obs["cxmt_domestic_allocation_policy_official_confirmed"] = True
    return obs


def _extract_china_dram_cycle(item: dict) -> dict | None:
    if not _is_china_dram_cycle_item(item) or _china_dram_cycle_rank(item) < 2:
        return None
    text = _clean(f"{item.get('title', '')} {item.get('description', '')}")
    low = text.lower()
    host = (urllib.parse.urlparse(str(item.get("link") or "")).hostname or "").lower()
    official = host == "cxmt.com" or host.endswith(".cxmt.com")
    cxmt = any(k in low for k in ("cxmt", "changxin", "长鑫", "창신메모리"))
    ark = any(k in low for k in ("cathie wood", "캐시 우드", "ark invest"))
    obs: dict = _cxmt_official_foreign_allocation_status(item)
    if ark and any(k in low for k in (
        "avoids traditional memory", "avoiding traditional memory",
        "steers clear of traditional memory", "메모리 업체를 회피",
    )):
        obs["ark_traditional_memory_stance"] = "avoid_reported"
    # An interview or syndicated article cannot establish an actual ARK sale.
    if official and "lpddr5x" in low and any(k in low for k in ("g5 platform", "5th-generation dram")) and "mass production" in low:
        obs["cxmt_g5_lpddr5x_official_mass_production"] = True
    if cxmt:
        has_4f2 = bool(re.search(r"4f\s*(?:²|2|\^2|square|squared)", low))
        if has_4f2 and "rdimm" in low:
            if any(k in low for k in ("delayed to 2027", "postponed to 2027", "2027년으로 연기")):
                obs["cxmt_4f2_rdimm_target_year"] = 2027
            elif any(k in low for k in ("by year-end", "by the end of 2026", "2026년 말")):
                obs["cxmt_4f2_rdimm_target_year"] = 2026
            # Require the same 4F² RDIMM sentence to assert actual mass production.
            if official and re.search(
                r"4f\s*(?:²|2|\^2|square|squared)[^.]{0,110}rdimm[^.]{0,90}"
                r"(?:now in mass production|entered mass production|commercial shipments started)", low
            ):
                obs["cxmt_4f2_rdimm_official_mass_production"] = True
        vals = [
            int(x.replace(",", "")) for x in re.findall(
                r"\b(\d{2,3}(?:,\d{3}){1,2})\s*(?:wafer|wafers|wspm)\b", low
            )
        ]
        if "2027" in low and len(vals) >= 2 and 100000 <= vals[0] <= vals[1] <= 1000000:
            obs["cxmt_now_wafer_per_month_industry_est"] = vals[0]
            obs["cxmt_2027_wafer_per_month_industry_est"] = vals[1]
            if official:
                obs["cxmt_capacity_estimate_official"] = True
        if official and re.search(
            r"\bhbm3?\b[^.]{0,110}(?:passed customer qualification|customer acceptance completed)", low
        ):
            obs["cxmt_hbm3_official_customer_qualification"] = True
    if not obs:
        return None
    obs.update({
        "source": item.get("source") or "출처 미표시",
        "source_url": item.get("link") or "",
        "source_rank": _china_dram_cycle_rank(item),
        "as_of": (item.get("published_kst") or "")[:10],
    })
    return obs


def _china_dram_cycle_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    a = old.get("cxmt_2027_wafer_per_month_industry_est")
    b = new.get("cxmt_2027_wafer_per_month_industry_est")
    if a and b and abs(float(b) / float(a) - 1) >= 0.05:
        changes.append(f"CXMT 2027년 월 DRAM 웨이퍼 업계 추정: {int(a):,}→{int(b):,}장")
    for key, label in (
        ("cxmt_g5_lpddr5x_official_mass_production", "CXMT G5 LPDDR5X 양산"),
        ("cxmt_4f2_rdimm_official_mass_production", "CXMT 4F² 서버 RDIMM 양산"),
        ("cxmt_hbm3_official_customer_qualification", "CXMT HBM3 고객 승인"),
        ("cxmt_apple_discount_refusal_official_confirmed", "CXMT·애플 가격 거절: 회사 공식 확인"),
        ("cxmt_taiwan_ddr5_refusal_official_confirmed", "CXMT의 대만 서버 DDR5 주문 거절: 회사 공식 확인"),
        ("cxmt_domestic_allocation_policy_official_confirmed", "CXMT 중국 내수 우선 공급정책: 회사 공식 확인"),
    ):
        if new.get(key) is True and old.get(key) is not True:
            changes.append(label + ": 공식 확인")
    a, b = old.get("cxmt_4f2_rdimm_target_year"), new.get("cxmt_4f2_rdimm_target_year")
    if a and b and a != b:
        changes.append(f"CXMT 4F² 서버 DDR5 출시 목표: {int(a)}→{int(b)}년")
    return changes


def _is_russia_memory_import_item(item: dict) -> bool:
    text = _clean(f"{item.get('title','')} {item.get('description','')}").lower()
    return (
        any(x in text for x in ("russia", "russian", "росси", "러시아"))
        and any(x in text for x in (
            "parallel import", "parallel-import", "параллельн",
            "병행수입", "минпромторг",
        ))
        and any(x in text for x in (
            "samsung", "hynix", "삼성", "하이닉스", "сервер",
            "server", "ssd", "накопител", "storage",
        ))
    )


def _extract_russia_memory_import_update(item: dict) -> dict | None:
    """Do not promote a newspaper's prediction to an official import permission."""
    if not _is_russia_memory_import_item(item):
        return None
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    host = urllib.parse.urlparse(item.get("link") or "").netloc.lower().removeprefix("www.")
    if host not in {
        "publication.pravo.gov.ru", "minpromtorg.gov.ru",
        "minprom.gov.ru", "government.ru",
    }:
        return None
    if not all((
        re.search(r"samsung|самсунг|самсун", low, re.I),
        re.search(r"hynix|хайникс|хайник", low, re.I),
        re.search(r"8471\s*(?:49|70)|4769", low, re.I),
        re.search(r"parallel.{0,8}import|параллельн|병행수입", low, re.I),
    )):
        return None
    # Original Order 4769 EXCLUDED the brands. A reference to that order,
    # even on a government website, is not evidence that they were restored.
    if re.search(r"исключен|исключили|исключаются|excluded|removed|выведен", low, re.I):
        return None
    restored = re.search(
        r"возвращен|возвращены|восстановлен|включен(?:ы|а|о)?\s+в\s+перечень"
        r"|reinstat(?:e|ed)|restor(?:e|ed)|added\s+to\s+the\s+list|재허용|복원",
        low, re.I
    )
    if not restored:
        return None
    effective = bool(re.search(
        r"вступил(?:и)?\s+в\s+силу|вступает\s+в\s+силу|takes?\s+effect"
        r"|effective\s+(?:from|on)|발효|시행",
        low, re.I
    ))
    return {
        "stage": "effective" if effective else "official_amendment",
        "official_restoration_confirmed": True,
        "official_source_url": item.get("link") or "",
        "official_source_date": (item.get("published_kst") or "")[:10],
        "source_kind": "러시아 정부 공식 개정·법령 발표",
    }


def _russia_memory_import_changes(old: dict, new: dict) -> list[str]:
    stage_rank = {"working_group_discussion": 0, "official_amendment": 1, "effective": 2}
    if stage_rank.get(new.get("stage"), 0) <= stage_rank.get(old.get("stage"), 0):
        return []
    label = "공식 개정령 확인" if new["stage"] == "official_amendment" else "개정 효력 발생 확인"
    return ["러시아 서버·저장장치 병행수입: " + label]


def _merge_russia_memory_import(old: dict, obs: dict) -> dict:
    changes = _russia_memory_import_changes(old, obs)
    if not changes:
        return dict(old)
    merged = dict(old)
    merged.update(obs)
    return merged


def _extract_nand_divergence(item: dict) -> dict | None:
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    enterprise = "enterprise ssd" in low or "essd" in low or "기업용 ssd" in low
    divergence_context = any(k in low or k in text for k in (
        "consumer", "client", "ufs", "mobile", "소비자", "클라이언트", "모바일",
        "bit demand", "incremental supply", "committed", "agentic ai", "qlc", "pcie 6.0",
        "비트 수요", "추가 공급", "계약", "공급량", "추론 인프라",
    ))
    if not (enterprise and divergence_context):
        return None
    obs: dict = {}
    if any(k in low for k in ("enterprise ssd surge", "enterprise ssd demand", "orders", "upward trend", "raise", "increase", "stronger", "상향", "증가", "강세")):
        obs["enterprise_direction"] = "up"
    elif any(k in low for k in ("enterprise ssd slowdown", "enterprise ssd decline", "기업용 ssd 둔화", "기업용 ssd 감소")):
        obs["enterprise_direction"] = "down"
    if any(k in low for k in ("consumer segments see only minimal", "consumer weakness", "consumer demand weak", "client ssd slowdown", "ufs slowdown", "purchases slowed", "demand destruction", "소비자 약세", "구매 둔화", "수요 파괴")):
        obs["consumer_direction"] = "weak"
    if any(k in low for k in ("consumer recovery", "client ssd recovery", "ufs recovery", "소비자 회복", "구매 회복")):
        obs["consumer_direction"] = "recovery"
    essd = _pct_range(text, (
        r"Enterprise\s+SSD[^0-9%]{0,180}(\d{1,3})\s*[-~–—]\s*(\d{1,3})\s*%",
        r"enterprise\s+ssd[^0-9%]{0,180}(\d{1,3})\s*(?:to|~|[-–—])\s*(\d{1,3})\s*%",
    ))
    nand = _pct_range(text, (
        r"(?:Overall\s+)?NAND\s+Flash[^0-9%]{0,180}(\d{1,3})\s*[-~–—]\s*(\d{1,3})\s*%",
        r"overall\s+nand[^0-9%]{0,180}(\d{1,3})\s*(?:to|~|[-–—])\s*(\d{1,3})\s*%",
    ))
    if essd:
        obs["enterprise_ssd_q4_min_pct"] = float(essd[0])
        obs["enterprise_ssd_q4_max_pct"] = float(essd[1])
    if nand:
        obs["overall_nand_q4_min_pct"] = float(nand[0])
        obs["overall_nand_q4_max_pct"] = float(nand[1])
    if "kv cache" in low and ("qlc" in low or "enterprise ssd" in low):
        obs["kv_cache_qlc"] = True

    m_bit = re.search(
        r"(?:enterprise\s+ssd|essd|기업용\s*ssd)[^.]{0,240}?(?:bit\s+demand|비트\s*수요)[^0-9%]{0,120}?(\d{1,3}(?:\.\d+)?)\s*%",
        text,
        re.I,
    )
    if not m_bit:
        m_bit = re.search(
            r"(\d{1,3}(?:\.\d+)?)\s*%[^.]{0,120}?(?:YoY|year[- ]over[- ]year|전년\s*대비)[^.]{0,180}?(?:enterprise\s+ssd|essd|기업용\s*ssd)",
            text,
            re.I,
        )
    if m_bit:
        val = float(m_bit.group(1))
        if 20 <= val <= 300:
            obs["essd_bit_demand_yoy_min_pct"] = val

    if any(k in low or k in text for k in (
        "most incremental supply has already been committed",
        "incremental supply has already been committed",
        "incremental supply is already committed",
        "추가 공급량은 이미 계약",
        "추가 공급량이 이미 계약",
        "남은 물량이 매우 적",
    )):
        obs["incremental_supply_mostly_committed"] = True

    if "qlc" in low and any(k in low for k in ("expanding", "expand", "capacity", "availability", "penetration")):
        obs["qlc_capacity_expansion"] = True
    if "pcie 6.0" in low and any(k in low for k in ("adoption", "ramp", "ramping")):
        obs["pcie6_adoption_ramping"] = True

    if re.search(r"new\s+nand\s+flash\s+capacities?[^.]{0,80}2027[^.]{0,40}2028", low, re.I):
        obs["new_nand_capacity_start_year"] = 2027
        obs["new_nand_capacity_end_year"] = 2028
    if re.search(r"(?:2h27|second\s+half\s+of\s+2027|2027년\s*하반기)", text, re.I) and any(
        k in low or k in text for k in ("ease", "easing", "balance", "완화", "균형")
    ):
        obs["trendforce_nand_easing_year"] = 2027
        obs["trendforce_nand_easing_half"] = "2H"

    if re.search(r"(?:최소|적어도)[^.]{0,40}?2028년", text) and any(
        k in text for k in ("공장", "가동", "완공", "증설")
    ):
        obs["secondary_industry_new_fab_earliest_year"] = 2028
        obs["secondary_industry_new_fab_timeline_official"] = False
        obs["secondary_fab_timeline_source_kind"] = "뉴시스 업계 관계자 익명 발언 · TrendForce 공식 가이던스 아님"
        obs["secondary_fab_timeline_source_url"] = item.get("link") or ""

    if not obs:
        return None
    obs.update({
        "source": item.get("source") or "출처 미표시",
        "source_url": item.get("link") or "",
        "source_rank": 3 if "trendforce" in (item.get("source") or "").lower() else 2,
        "as_of": (item.get("published_kst") or "")[:10],
    })
    return obs



def _extract_pc_notebook_demand(item: dict) -> dict | None:
    """Only an exact-domain TrendForce official notebook article can revise this axis.

    A secondary news item (including a TrendForce quote) cannot overwrite official
    forecast, supply, or shipment data.  Keep annual forecast separate from quarter.
    """
    url = str(item.get("link") or "")
    parsed = urllib.parse.urlparse(url)
    if parsed.hostname not in ("trendforce.com", "www.trendforce.com"):
        return None
    if not re.fullmatch(r"/presscenter/news/20\d{6}-\d+\.html", parsed.path):
        return None

    title = _clean(item.get("title") or "")
    if not re.search(r"notebook|laptop|노트북", title, re.I):
        return None
    description = _clean(item.get("description") or "")
    low = description.lower()
    if "2027" not in low or not any(k in low for k in ("shipments", "shipment", "출하")):
        return None
    obs: dict = {}
    if "low-single-digit" in low and any(k in low for k in ("decline", "fall", "drop")):
        obs["notebook_2027_base_outlook"] = "low_single_digit_decline"
    if "high-single-digit" in low and any(k in low for k in ("decline", "fall", "drop")):
        obs["notebook_2027_downside_outlook"] = "high_single_digit_decline"

    # Numeric 2027 forecast revisions are usable only when the year, notebook
    # shipments, direction, and percentage appear in the SAME sentence.
    for sentence in re.split(r"(?<=[.!?])\s+", description):
        segment = sentence.lower()
        if not ("2027" in segment and "notebook" in segment
                and any(k in segment for k in ("shipment", "shipments"))):
            continue
        year_forecast = re.search(
            r"(?:declin(?:e|es|ed|ing)?|fall(?:s|ing)?|drop(?:s|ped|ping)?)"
            r"[^.!?%]{0,90}?(\d{1,2}(?:\.\d+)?)\s*%",
            segment,
        )
        if year_forecast:
            value = float(year_forecast.group(1))
            if 0 < value <= 50:
                obs["notebook_2027_shipments_yoy_pct"] = -value
            break
        growth_forecast = re.search(
            r"(?:grow(?:th|ing)?|increas(?:e|es|ed|ing)?|rise|rising)"
            r"[^.!?%]{0,90}?(\d{1,2}(?:\.\d+)?)\s*%",
            segment,
        )
        if growth_forecast:
            value = float(growth_forecast.group(1))
            if 0 < value <= 50:
                obs["notebook_2027_shipments_yoy_pct"] = value
            break

    if ("68%" in low and any(k in low for k in ("bill of materials", "bom"))
            and any(k in low for k in ("3q26", "third quarter of 2026"))):
        obs["cpu_dram_ssd_bom_share_q3_2026_pct"] = 68.0
    cpu_improved = any(k in low for k in (
        "cpu supply has improved", "cpu supply improved", "improved cpu availability",
        "cpu shortages ease", "cpu shortages have eased",
    ))
    cpu_tightened = any(k in low for k in (
        "cpu availability has tightened", "cpu shortages have returned",
        "cpu shortages are worsening", "cpu supply has tightened",
        "cpu supplies have tightened",
    ))
    # Contradictory text on the same page is not a valid supply status update.
    if cpu_improved != cpu_tightened:
        obs["cpu_supply_status"] = "improving" if cpu_improved else "tightening"

    if "pc dram" in low:
        pc_dram_tight = any(k in low for k in (
            "limited supply growth", "pc dram stays tight", "pc dram remains tight",
            "pc dram supply is tight", "pc dram faces tight supply",
        ))
        pc_dram_eases = any(k in low for k in (
            "pc dram supply has eased", "pc dram supply is easing",
            "pc dram supply improved", "pc dram supply normalizes",
        ))
        if pc_dram_tight != pc_dram_eases:
            obs["pc_dram_supply_status"] = "tight" if pc_dram_tight else "easing"

    inventory_depleting = any(k in low for k in (
        "lower-cost inventories are gradually depleted",
        "lower-cost inventories gradually depleted",
        "lower-cost inventories are depleted",
        "lower-cost inventories are gradually exhausted",
    ))
    inventory_replenished = any(k in low for k in (
        "lower-cost inventories have been replenished",
        "lower-cost inventory has been replenished",
    ))
    if inventory_depleting != inventory_replenished:
        obs["low_cost_inventory_depletion_risk"] = inventory_depleting
    if not obs:
        return None
    obs.update({
        "source": "TrendForce",
        "source_url": url,
        "source_kind": "TrendForce 공식 2027년 노트북 전망 · 실적 확정치 아님",
        "source_rank": 3,
        "as_of": (item.get("published_kst") or "")[:10],
    })
    return obs


def _pc_notebook_demand_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    for key, label in (
        ("notebook_2027_base_outlook", "2027 노트북 기본 출하 전망"),
        ("notebook_2027_downside_outlook", "2027 노트북 악화 시나리오"),
        ("cpu_supply_status", "PC CPU 공급 상태"),
        ("pc_dram_supply_status", "PC DRAM 공급 상태"),
        ("low_cost_inventory_depletion_risk", "저가 재고 소진 위험"),
    ):
        prior, current = old.get(key), new.get(key)
        if current is not None and prior is not None and current != prior:
            changes.append(f"{label}: {prior}→{current}")
    for key, label, threshold in (
        ("notebook_2027_shipments_yoy_pct", "2027 노트북 출하량 전년 대비 전망", 2.0),
        ("notebook_2026_shipment_yoy_pct", "2026 노트북 출하량 전년 대비 전망", 2.0),
        ("cpu_dram_ssd_bom_share_q3_2026_pct", "CPU·DRAM·SSD 제조원가 비중", 5.0),
    ):
        prior, current = old.get(key), new.get(key)
        if current is None or (prior is not None and abs(float(current) - float(prior)) < threshold):
            continue
        if prior is None:
            changes.append(f"{label}: {float(current):+.1f}% 신규 공식 전망")
        else:
            changes.append(f"{label}: {float(prior):+.1f}%→{float(current):+.1f}%")
    return changes

def _nand_divergence_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    for key, label in (("enterprise_direction", "기업용 eSSD 방향"), ("consumer_direction", "소비자 SSD/UFS 방향")):
        a, b = old.get(key), new.get(key)
        if a and b and a != b:
            changes.append(f"{label}: {a}→{b}")
    for key, label in (
        ("enterprise_ssd_q4_min_pct", "기업용 SSD 가격 하단"),
        ("enterprise_ssd_q4_max_pct", "기업용 SSD 가격 상단"),
        ("overall_nand_q4_min_pct", "전체 NAND 가격 하단"),
        ("overall_nand_q4_max_pct", "전체 NAND 가격 상단"),
    ):
        a, b = old.get(key), new.get(key)
        if a is not None and b is not None and abs(float(b) - float(a)) >= 5:
            changes.append(f"{label}: {float(a):.0f}%→{float(b):.0f}%")
    a, b = old.get("essd_bit_demand_yoy_min_pct"), new.get("essd_bit_demand_yoy_min_pct")
    if b is not None:
        if a is None:
            changes.append(f"기업용 SSD 2026 비트 수요 증가율: +{float(b):.0f}% YoY 신규 확인")
        elif abs(float(b) - float(a)) >= 10:
            changes.append(f"기업용 SSD 2026 비트 수요 증가율: +{float(a):.0f}%→+{float(b):.0f}% YoY")

    for key, label in (
        ("incremental_supply_mostly_committed", "기업용 SSD 추가 공급 대부분 계약완료"),
        ("qlc_capacity_expansion", "QLC 생산능력 확대"),
        ("pcie6_adoption_ramping", "PCIe 6.0 채택 램프"),
    ):
        a, b = old.get(key), new.get(key)
        if b is not None and a is not None and bool(a) != bool(b):
            changes.append(f"{label}: {'확인' if a else '미확인'}→{'확인' if b else '미확인'}")
        elif b is True and a is None:
            changes.append(f"{label}: 확인")

    for key, label in (
        ("new_nand_capacity_start_year", "NAND 신규 생산능력 시작연도"),
        ("new_nand_capacity_end_year", "NAND 신규 생산능력 계획 종료연도"),
        ("trendforce_nand_easing_year", "TrendForce NAND 수급 완화연도"),
        ("secondary_industry_new_fab_earliest_year", "업계 발언상 신규 공장 이른 가동연도"),
    ):
        a, b = old.get(key), new.get(key)
        if b is not None and a is not None and int(a) != int(b):
            changes.append(f"{label}: {int(a)}→{int(b)}")
        elif b is not None and a is None:
            changes.append(f"{label}: {int(b)} 신규 확인")

    if old.get("kv_cache_qlc") != new.get("kv_cache_qlc") and new.get("kv_cache_qlc") is not None:
        changes.append("KV 캐시→QLC 기업용 SSD 연결 상태 변화")
    return changes


def _legacy_source_rank(item: dict) -> int:
    source = (item.get("source") or "").lower()
    host = urllib.parse.urlparse(item.get("link") or "").netloc.lower()
    if any(d in host for d in ("samsung.com", "skhynix.com", "micron.com")):
        return 3
    if any(k in source for k in ("reuters", "bloomberg", "trendforce", "digitimes", "citi", "j.p. morgan", "jpmorgan")):
        return 2
    return 1


def _extract_legacy_dram_state(item: dict) -> dict | None:
    rank = _legacy_source_rank(item)
    if rank < 2:
        return None
    text = _clean(f"{item.get('title','')} {item.get('description','')}")
    low = text.lower()
    obs: dict = {}
    if ("samsung" in low or "삼성" in text) and any(k in low for k in ("lp4x", "lpddr4x")):
        m = re.search(r"(?:support|지원)[^.]{0,100}?(?:through|until|to|까지)\s*(20\d{2})", low, re.I)
        if not m:
            m = re.search(r"(20\d{2})[^.]{0,100}?(?:support|지원)[^.]{0,60}?(?:extend|연장)", low, re.I)
        if m:
            obs["samsung_lp4x_support_end_year"] = int(m.group(1))
    if ("sk hynix" in low or "sk하이닉스" in text) and any(k in low for k in ("lp4", "lpddr4")):
        m = re.search(r"(?:eol|end[- ]of[- ]life|생산종료)[^.]{0,100}?(20\d{2})", low, re.I)
        if not m:
            m = re.search(r"(20\d{2})[^.]{0,100}?(?:eol|end[- ]of[- ]life|생산종료)", low, re.I)
        if m:
            obs["skhynix_lp4_eol_year"] = int(m.group(1))
    if any(k in low for k in ("second-tier", "second tier", "2군", "tier-2")) and any(k in low for k in ("fulfillment", "allocation", "이행률", "공급률")):
        m = re.search(r"(?:fulfillment|allocation|이행률|공급률)[^%]{0,100}?(\d{1,3}(?:\.\d+)?)\s*%", low, re.I)
        if m:
            obs["second_tier_fulfillment_pct"] = float(m.group(1))
    if "ddr4" in low and any(k in low for k in ("capacity expansion", "expand capacity", "증설")):
        vendors = []
        for vendor, aliases in (
            ("samsung", ("samsung", "삼성")),
            ("skhynix", ("sk hynix", "sk하이닉스")),
            ("micron", ("micron", "마이크론")),
            ("cxmt", ("cxmt", "창신메모리")),
        ):
            if any(a in low for a in aliases):
                vendors.append(vendor)
        if vendors:
            obs["ddr4_expansion_vendors"] = ",".join(sorted(set(vendors)))
    if not obs:
        return None
    obs.update({
        "source": item.get("source") or "출처 미표시",
        "source_url": item.get("link") or "",
        "source_rank": rank,
        "as_of": (item.get("published_kst") or "")[:10],
    })
    return obs


def _legacy_dram_changes(old: dict, new: dict) -> list[str]:
    changes: list[str] = []
    for key, label in (
        ("samsung_lp4x_support_end_year", "삼성 LPDDR4X 지원 종료연도"),
        ("skhynix_lp4_eol_year", "SK하이닉스 LPDDR4 생산종료 연도"),
        ("second_tier_fulfillment_pct", "2군 메모리 공급 이행률"),
        ("ddr4_expansion_vendors", "DDR4 증설 공급사"),
    ):
        a, b = old.get(key), new.get(key)
        if b is None or b == "":
            continue
        if a is None:
            changes.append(f"{label}: {b} 신규 확인")
        elif a != b:
            if key == "second_tier_fulfillment_pct" and abs(float(b) - float(a)) < 10:
                continue
            changes.append(f"{label}: {a}→{b}")
    return changes

def _prepare_report_item(item: dict) -> dict | None:
    label = classify(item["title"])
    raw_title = compact_title(item["title"], item.get("source", ""))
    translated = _translate_to_ko(raw_title)
    title = _polish_alert_title(raw_title, translated)
    detail_blob = str(item.get("description") or "")
    price_details = _price_change_details(raw_title, detail_blob)
    signal_details = _market_signal_details(raw_title, detail_blob)
    if _earnings_forecast_details(raw_title, detail_blob):
        title = "시장 컨센서스 변화 · 삼성전자·SK하이닉스 영업이익 전망과 HBM 연결"
    if _is_sparse_price_sheet(raw_title, price_details, signal_details):
        return None
    if item.get("source") == "TrendForce Research" and "memory price forecast" in raw_title.lower():
        title = (
            "TrendForce 4Q26 메모리 가격 전망: AI 서버·HBM 우선배정으로 소비자 DRAM 공급 축소, "
            "QLC 기업용 SSD는 KV 캐시 수요로 강세…LTA가 DRAM 인상폭 제한"
        )
    core = ""
    for detail in price_details + signal_details:
        if detail and not detail.startswith("가격 유형:"):
            core = detail
            break
    if not core:
        core = title
    return {
        "item": item,
        "label": label,
        "raw_title": raw_title,
        "title": title,
        "detail_blob": detail_blob,
        "price_details": price_details,
        "signal_details": signal_details,
        "core": core,
    }



# SemiAnalysis Accelerator & HBM model, November 13 revision vs November 2.
# Distinct analyst forecast: not company orders, shipments or recognized revenue.
SEMIA_REVISED_EVENT = "semia-accel-hbm-20261113-secondary-v1"
SEMIA_CONFIRMED_EVENT = "semia-accel-hbm-20261113-publisher-v1"
SEMIA_MODEL_URL = "https://semianalysis.com/accelerator-hbm-model/"
SEMIA_REPORT_URL = "https://wallstreetcn.com/articles/3786019"
SEMIA_REPRINT_URL = "https://www.itiger.com/news/1126271736"
SEMIA_REVISED_CAPEX_USD_B = {
    "2026": (398, 392), "2027": (770, 627), "2028": (1054, 758),
    "2029": (1352, 796), "2030": (1531, 923),
}
SEMIA_REVISED_HBM_EB = {
    "2026": (4.6, 4.6), "2027": (6.0, 5.5), "2028": (9.0, 6.4),
    "2029": (10.3, 7.9), "2030": (10.9, 9.6),
}
SEMIA_REVISED_LOGIC_1000M2 = {
    "2026": (24, 24), "2027": (46, 40), "2028": (86, 72),
    "2029": (150, 113), "2030": (164, 139),
}


def _semia_revision_publisher_probe(previous: dict, now: dt.datetime) -> dict:
    """Upgrade only when numerical before/after figures occur on publisher site.

    Check once per local date; no repeated 25-second retries during every
    memory scan. A publisher product description alone is not verification.
    """
    prev = dict(previous or {})
    if prev.get("verified") or prev.get("checked_date") == now.date().isoformat():
        return prev
    observation = {"checked_date": now.date().isoformat(), "verified": False,
                   "source_kind": "publisher_model_numeric_unverified"}
    try:
        request = urllib.request.Request(
            SEMIA_MODEL_URL, headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(request, timeout=7) as response:
            body = html.unescape(response.read(1500000).decode("utf-8", "ignore"))
        normalized = re.sub(r"<[^>]*>", " ", body).replace(",", "").lower()
        if all(token in normalized for token in ("2028", "1054", "758", "hbm", "9.0", "6.4")):
            observation.update({"verified": True, "source_kind": "publisher_numeric_verified",
                                "source_url": SEMIA_MODEL_URL})
    except Exception as exc:
        observation["access_warning"] = type(exc).__name__
    return observation


def _semia_revision_gate(old: dict, now: dt.datetime, official: dict) -> tuple[dict, bool]:
    """Semantic dedupe: one secondary early-warning, one later primary upgrade."""
    next_state = dict(old or {})
    prior_proof = dict((old or {}).get("publisher_probe") or {})
    # A previously verified publisher source must never silently fall back to a
    # secondary citation after a routine scan or transient publisher outage.
    if prior_proof.get("verified") and not official.get("verified"):
        official = prior_proof
    publisher_verified = bool(official.get("verified")) or (
        (old or {}).get("fact_key") == SEMIA_CONFIRMED_EVENT
    )
    next_state["source_level"] = (
        "발행처 수치 직접 확인" if publisher_verified
        else next_state.get("source_level") or "SemiAnalysis 모델 이미지·2차 전재; 유료 원표 미열람"
    )
    next_state["published_model_date"] = "2026-11-13"
    next_state["comparison_model_date"] = "2026-11-02"
    next_state["publisher_probe"] = official
    event = SEMIA_CONFIRMED_EVENT if publisher_verified else SEMIA_REVISED_EVENT
    is_recent = dt.date(2026, 11, 13) <= now.date() <= dt.date(2026, 12, 13)
    send = is_recent and event != (old or {}).get("fact_key")
    if send:
        next_state["fact_key"] = event
        next_state["source_level"] = ("발행처 수치 직접 확인" if official.get("verified")
                                      else "제공 그래프·2차 보도 기준, 원표 독립 확인 전")
    return next_state, send



# One-time follow-up: SemiAnalysis vendor and price details distinct from HBM volumes.
SEMIA_NVIDIA_DETAILS_ID = "semia-nvidia-20261113-vendor-price-detail-v2"



# Separate user-provided 40%-share interpretation of the Nov. 13 model.
# Neither global total nor bank comparisons have been verified as publisher-origin forecasts.
SEMIA_CAPEX_MIX_ID = "semia-20261117-capex-share-scenario-and-scope-v1"
SEMIA_CAPEX_MIX_UBS = "https://www.ubs.com/us/en/wealth-management/insights/investment-research/insights-display-adp/global/en/wealthmanagement/insights/chief-investment-office/house-view/daily/2026/latest-25092026.html"


def _semia_capex_mix_model() -> dict:
    def calc(year: str) -> dict:
        previous, revised = SEMIA_REVISED_CAPEX_USD_B[year]
        old_total = previous / 0.4
        same_mix = revised / 0.4
        fixed_other = old_total - previous + revised
        return {"old_total_b": old_total, "same_mix_total_b": same_mix,
                "fixed_other_total_b": fixed_other,
                "fixed_other_cut_pct": 100 * (1 - fixed_other / old_total),
                "new_share_pct": 100 * revised / fixed_other}
    return {year: calc(year) for year in ("2027", "2028", "2030")}


def _semia_capex_mix_alert(rate: float) -> list[str]:
    scenarios = _semia_capex_mix_model()
    s28, s30 = scenarios["2028"], scenarios["2030"]
    def dollars(b: float) -> str:
        eok = int(round(b * 10 * rate))
        jo, rest = divmod(eok, 10000)
        return f"{b/1000:.3f}조달러(약 {jo:,}조{rest:,}억원)"
    return [
        "<b>[SemiAnalysis 40% 가정·전체 AI 설비투자 해석 보강]</b>",
        "■ 새 분석: 2028년 가속기 구매비 전망 −28%와 전체 인프라 투자 −28%는 다른 주장",
        "• 신규 제공 그래프는 가속기 비중을 약 40%로 고정해 전체 투자를 역산한 참고 비교이며, "
        "SemiAnalysis의 유료 원모델에서 독립 발표된 전체 투자 공식 수정치는 미확인.",
        f"• <b>가속기 40% 비중 고정</b>: 2028년 전체 {dollars(2640)} → {dollars(1900)} (약 −28%). "
        "나머지 60%도 같은 비율로 줄어든다는 조건이 숨겨져 있음.",
        f"• <b>비가속기 투자 유지</b>: 2028년 {dollars(s28['old_total_b'])} → "
        f"{dollars(s28['fixed_other_total_b'])} "
        f"({-s28['fixed_other_cut_pct']:.1f}%); 수정 뒤 가속기 비중 {s28['new_share_pct']:.1f}%.",
        f"• 2030년 동일 비가속기 유지 가정에서는 총투자 감소 약 "
        f"{s30['fixed_other_cut_pct']:.1f}%, 수정 뒤 가속기 비중 {s30['new_share_pct']:.1f}%. "
        "2030년 전체 시장의 공식 전망치가 아니라 자체 계산.",
        "• 참고 그림의 2028년 타 기관: Morgan Stanley 1.76, UBS 1.62, "
        "UBS CIO·BofA 1.50(조달러 단위); Goldman 1.40과 컨센서스 1.30은 상위 5개사만의 범위. "
        "독립 원문·집계범위 미확인으로 수치 간 순위 비교 불가.",
        "• 단순 대체가정이므로 건설·전력·냉각·통신 투자 지연까지 동반되면 실제 하향폭은 커질 수 있음.",
        "• 다음 경보: 회사별 최신 설비투자 지침, HBM 구매확약, 데이터센터 전원 인가 GW, "
        "실제 서버·변압기·냉각설비 주문, 가속기 비중에 관한 직접 추정 변경.",
        f"• 적용 환율: 달러당 {rate:,.2f}원 (실행 시 재조회). 시나리오와 확정 실적은 구분.",
        f'• <a href="{SEMIA_MODEL_URL}">SemiAnalysis 원모델 설명</a> · '
        f'<a href="{SEMIA_CAPEX_MIX_UBS}">UBS 전력·부지 지연과 투자전망</a>',
    ]


def _semia_capex_mix_regression() -> None:
    s = _semia_capex_mix_model()
    assert 11.1 < s["2028"]["fixed_other_cut_pct"] < 11.4
    assert 32.2 < s["2028"]["new_share_pct"] < 32.6
    assert 15.8 < s["2030"]["fixed_other_cut_pct"] < 16.0
    body = "\n".join(_semia_capex_mix_alert(1338.0))
    assert all(x in body for x in ("2028년", "2030년", "−28%", "11.2%", "15.9%", "미확인"))
    assert body.count("<b>") == body.count("</b>")
    assert body.count("<a href=") == body.count("</a>")


def _semia_nvidia_details_lines(rate: float) -> list[str]:
    def price(usd: int) -> str:
        won = round(usd * rate)
        eok, rest = divmod(won, 100_000_000)
        return f"{usd:,}달러(약 {eok}억{round(rest/10000):,}만원)"
    return [
        "<b>[SemiAnalysis 엔비디아 출하·가격 전망 세부 보강]</b>",
        "■ 동일 11/13 모델의 신규 세부 수치만 1회 보강; 이전 HBM·가속기 총액 경보 반복 아님.",
        "• 엔비디아 컴퓨팅 매출 가중 출하 전망: 2027년 −22%, 2028년 −39%, 2029년 −56%, 2030년 −66%.",
        "• 엔비디아 시스템 전력 가중 출하 전망: 2027년 −14%, 2028년 −35%, 2029년 −50%, 2030년 −59%.",
        f"• Feynman 평균판매단가 추정: {price(110000)} → {price(78000)} (−29%).",
        f"• Feynman Ultra 평균판매단가 추정: {price(175000)} → {price(98000)} (−44%).",
        f"• Feynman Next 평균판매단가 추정: {price(191000)} → {price(118000)} (−38%).",
        "• 위 수치는 SemiAnalysis 유료 모델을 재인용한 업계 보도이며 실제 출하 감소·NVIDIA 공식 가격·확정 매출 아님.",
        "• 선행지표: TPU·Trainium·AMD 대비 고객 조달 비중, HBM 주문, 평균판매단가, 신규 공급계약.",
        f"• 환율: 달러당 {rate:,.2f}원 · 실행 시 조회.",
        f'• <a href="{SEMIA_REPRINT_URL}">동일 보도 대체본</a> · '
        f'<a href="{SEMIA_MODEL_URL}">발행처 모델 소개</a>',
    ]


def _semia_revision_alert(rate: float, official: bool) -> list[str]:
    """Create a separate HBM demand-revision warning, preserving time bases."""
    def money(billions: int) -> str:
        eok = round(billions * 10 * rate)
        jo, residual = divmod(eok, 10000)
        krw = f"{jo:,}조{residual:,}억원" if residual else f"{jo:,}조원"
        return f"{billions * 10:,}억달러(약 {krw})"

    lines = [
        "<b>[SemiAnalysis 가속기 투자·HBM 수요 하향]</b>",
        "■ <b>" + ("발행처 원수치 직접 확인" if official
                    else "선행경보: 제공 그래프 및 2차 보도, 유료 원자료 미열람") + "</b>",
        "• 비교: 2026-11-02 구모델 → 2026-11-13 신모델. 기관 추정치 변경으로, 계약 취소·확정 실적이 아닙니다.",
        "• 범위: 세계 AI 가속기 구매 설비투자. 전체 데이터센터 건설비·임대 계약·발전비와 직접 합산 금지.",
        "<b>가속기 설비투자 기존→신규</b>",
    ]
    for year, (prior, new) in SEMIA_REVISED_CAPEX_USD_B.items():
        lines.append(f"• {year}년: {money(prior)} → {money(new)} ({(new/prior - 1)*100:+.0f}%)")
    lines += [
        "<b>실제 하드웨어 필요량 전망의 변화</b>",
        "• 2026~2030 로직 실리콘 면적 누적 −17%; 2028년 86→72천㎡(−16%), "
        "2029년 150→113천㎡(−24%). HBM과 인터포저 면적 제외.",
        "• 전체 로직 면적 감소분 중 엔비디아 비중 66%: 엔비디아 매출이 66% 감소한다는 뜻이 아님.",
        "• 엔비디아 컴퓨팅 매출 기준 가속기 출하 전망 수정: 2027년 −22%, "
        "2028년 −39%, 2029년 −56%, 2030년 −66%; 전체 기업의 실제 매출 감소 아님.",
        "• 해당 시스템 전체 전력 소비량 기준 출하 전망 수정: 2027~2030년 각각 "
        "−14%, −35%, −50%, −59% (2차 보도에서 전한 모델 추정).",
        "• HBM 출하 2028년 9.0→6.4EB(그래프 표기 −30%); "
        "2029년 10.3→7.9EB(−23%); 2030년 10.9→9.6EB(−12%).",
        "• 2030년 데이터센터 전력수요 전망 −34%, 2027년 하반기~2028년 상반기 "
        "미국 5.8GW 개발 지연은 원문 재인용상 추정이며 실제 계약 취소량 아님.",
        "<b>하향 원인과 다음 확인</b>",
        "• 선도 AI 모델사의 3분기 신규 연간반복매출 증가 둔화, "
        "대형 임차인 없는 프로젝트의 대출·지분투자 약화, 미국 인허가 지연.",
        "• 우선 확인: AI 기업 실제 토큰매출·클라우드 설비투자 지침·HBM 장기구매계약·"
        "데이터센터 전원 인가 MW·반도체 출하량.",
        "• 10월 19일 SemiAnalysis의 2027년 데이터센터 신규용량 50GW는 다른 추정 모델·"
        "분모로 직접 50→25GW 하향이라고 판정하지 않음.",
        f"• 적용 환율: 1달러={rate:,.2f}원, 감시 실행 시 조회한 환율.",
        f'• <a href="{SEMIA_REPORT_URL}">중국 최초 공유기사</a> · '
        f'<a href="{SEMIA_REPRINT_URL}">동일 보도 대체본</a> · '
        f'<a href="{SEMIA_MODEL_URL}">SemiAnalysis 발행처 모델 소개</a>',
    ]
    return lines


def write_outputs(items: list[dict], errors: list[str], foxconn_record: dict | None = None,
                  price_record: dict | None = None, source_warnings: list[str] | None = None) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    state = load_state()
    seen: dict = state.get("seen", {})
    now = dt.datetime.now(KST)
    foxconn_previous = dict(state.get("foxconn_supply_outlook") or {})
    foxconn_changes = (["폭스콘 2027 메모리·핵심부품 부족 전망과 2026년 4대 제품군 상향 확인"]
                       if foxconn_record and foxconn_previous.get("fact_key") != FOXCONN_20261112_FACT_KEY else [])
    foxconn_state = foxconn_record if foxconn_changes else foxconn_previous
    price_previous = dict(state.get("trendforce_price_nov12") or {})
    price_changes = (["TrendForce 11/12 기업용 메모리 구두 인상 계획·기업/소비자 가격 분화 보도 확인"]
                     if price_record and price_previous.get("fact_key") != TREND_PRICE_20261112_FACT_KEY else [])
    price_state = price_record if price_changes else price_previous
    semia_old = dict(state.get("semianalysis_accelerator_revision") or {})
    semia_probe = _semia_revision_publisher_probe(semia_old.get("publisher_probe") or {}, now)
    semia_next, semia_change = _semia_revision_gate(semia_old, now, semia_probe)
    # Supplemental facts require ACK of the parent alert; a staged test-only
    # model baseline, or an unsent no-alert checkpoint, must not create a new event.
    semia_parent_receipt = dict(state.get("delivery_receipt") or {})
    semia_parent_ack = (semia_parent_receipt.get("status") == "confirmed"
                        and semia_parent_receipt.get("recipient_verified") is True
                        and bool(semia_parent_receipt.get("message_ids")))
    semia_nvidia_due = (semia_old.get("fact_key") in (SEMIA_REVISED_EVENT, SEMIA_CONFIRMED_EVENT)
                        and semia_parent_ack
                        and semia_old.get("nvidia_details_id") != SEMIA_NVIDIA_DETAILS_ID
                        and dt.date(2026, 11, 13) <= now.date() <= dt.date(2026, 12, 13))
    if semia_nvidia_due:
        semia_next["nvidia_details_id"] = SEMIA_NVIDIA_DETAILS_ID
    capex_mix_due = (semia_old.get("fact_key") in (SEMIA_REVISED_EVENT, SEMIA_CONFIRMED_EVENT)
                     and semia_parent_ack
                     and semia_old.get("capex_mix_id") != SEMIA_CAPEX_MIX_ID
                     and dt.date(2026, 11, 17) <= now.date() <= dt.date(2026, 12, 17))
    if capex_mix_due:
        semia_next["capex_mix_id"] = SEMIA_CAPEX_MIX_ID
    initialized = bool(state.get("initialized"))
    market_state = dict(state.get("hbm_market_pricing") or {})
    if int(state.get("hbm_market_pricing_track_version") or 0) < HBM_MARKET_PRICE_TRACK_VERSION:
        market_state = _merge_hbm_market_pricing(market_state, HBM_MARKET_PRICE_BASELINE)
        state["hbm_market_pricing_track_version"] = HBM_MARKET_PRICE_TRACK_VERSION

    # Always layer persisted observations over the baseline so newly-added
    # provenance metadata cannot be dropped by an older concurrent state snapshot.
    divergence_state = _merge_typed_state(
        NAND_DIVERGENCE_BASELINE,
        dict(state.get("nand_divergence") or {}),
    )
    divergence_upgrade_due = int(state.get("nand_divergence_track_version") or 0) < NAND_DIVERGENCE_TRACK_VERSION
    if divergence_upgrade_due:
        state["nand_divergence_track_version"] = NAND_DIVERGENCE_TRACK_VERSION

    reclaimed_state = _merge_reclaimed_memory_state(
        RECLAIMED_MEMORY_BASELINE, dict(state.get("reclaimed_memory") or {}),
    )
    reclaimed_upgrade_due = int(state.get("reclaimed_memory_track_version") or 0) < RECLAIMED_MEMORY_TRACK_VERSION
    if reclaimed_upgrade_due:
        state["reclaimed_memory_track_version"] = RECLAIMED_MEMORY_TRACK_VERSION

    china_cycle_state = _merge_typed_state(
        CHINA_DRAM_CYCLE_BASELINE, dict(state.get("china_dram_cycle") or {}),
    )
    china_cycle_upgrade_due = int(state.get("china_dram_cycle_track_version") or 0) < CHINA_DRAM_CYCLE_TRACK_VERSION
    if china_cycle_upgrade_due:
        state["china_dram_cycle_track_version"] = CHINA_DRAM_CYCLE_TRACK_VERSION

    pc_notebook_state = _merge_typed_state(
        PC_NOTEBOOK_DEMAND_BASELINE,
        dict(state.get("pc_notebook_demand") or {}),
    )
    pc_notebook_upgrade_due = (
        int(state.get("pc_notebook_demand_track_version") or 0)
        < PC_NOTEBOOK_DEMAND_TRACK_VERSION
    )
    if pc_notebook_upgrade_due:
        state["pc_notebook_demand_track_version"] = PC_NOTEBOOK_DEMAND_TRACK_VERSION

    russian_state = dict(RUSSIA_MEMORY_IMPORT_BASELINE)
    russian_state.update(state.get("russia_memory_import") or {})
    russian_install_due = int(state.get("russia_memory_import_track_version") or 0) < RUSSIA_MEMORY_IMPORT_TRACK_VERSION
    if russian_install_due:
        state["russia_memory_import_track_version"] = RUSSIA_MEMORY_IMPORT_TRACK_VERSION

    legacy_state = dict(state.get("legacy_dram") or {})
    if int(state.get("legacy_dram_track_version") or 0) < LEGACY_DRAM_TRACK_VERSION:
        state["legacy_dram_track_version"] = LEGACY_DRAM_TRACK_VERSION

    trend_4q26_state = dict(state.get("trendforce_4q26_revision") or {})
    trend_4q26_first_install = int(state.get("trendforce_4q26_revision_track_version") or 0) < TREND_4Q26_REVISION_TRACK_VERSION
    if trend_4q26_first_install:
        trend_4q26_state = dict(TREND_4Q26_PRIOR_BASELINE)
        state["trendforce_4q26_revision_track_version"] = TREND_4Q26_REVISION_TRACK_VERSION

    trend_3q4q_state = dict(state.get("trendforce_3q4q_pace") or {})
    trend_3q4q_first_install = int(state.get("trendforce_3q4q_pace_track_version") or 0) < TREND_3Q4Q_PACE_TRACK_VERSION
    if trend_3q4q_first_install:
        trend_3q4q_state = dict(TREND_3Q4Q_PACE_BASELINE)
        state["trendforce_3q4q_pace_track_version"] = TREND_3Q4Q_PACE_TRACK_VERSION

    korea_earnings_state = dict(state.get("korea_memory_earnings") or {})
    if int(state.get("korea_memory_earnings_track_version") or 0) < KOREA_MEMORY_EARNINGS_TRACK_VERSION:
        korea_earnings_state = _merge_typed_state(KOREA_MEMORY_EARNINGS_BASELINE, korea_earnings_state)
        state["korea_memory_earnings_track_version"] = KOREA_MEMORY_EARNINGS_TRACK_VERSION

    micron_supply_state = dict(state.get("micron_supply_commitment") or {})
    micron_supply_upgrade_due = int(state.get("micron_supply_commitment_track_version") or 0) < MICRON_SUPPLY_COMMITMENT_TRACK_VERSION
    if micron_supply_upgrade_due:
        micron_supply_state = _merge_typed_state(MICRON_SUPPLY_COMMITMENT_BASELINE, micron_supply_state)
        state["micron_supply_commitment_track_version"] = MICRON_SUPPLY_COMMITMENT_TRACK_VERSION

    dgx_spark_state = dict(state.get("dgx_spark_memory_price") or {})
    if int(state.get("dgx_spark_memory_price_track_version") or 0) < DGX_SPARK_MEMORY_PRICE_TRACK_VERSION:
        dgx_spark_state = _merge_typed_state(DGX_SPARK_MEMORY_PRICE_BASELINE, dgx_spark_state)
        state["dgx_spark_memory_price_track_version"] = DGX_SPARK_MEMORY_PRICE_TRACK_VERSION

    goldman_structural_state = dict(state.get("goldman_structural_memory") or {})
    if int(state.get("goldman_structural_memory_track_version") or 0) < GOLDMAN_STRUCTURAL_MEMORY_TRACK_VERSION:
        goldman_structural_state = _merge_typed_state(GOLDMAN_STRUCTURAL_MEMORY_BASELINE, goldman_structural_state)
        state["goldman_structural_memory_track_version"] = GOLDMAN_STRUCTURAL_MEMORY_TRACK_VERSION

    ymtc_nand_state = dict(state.get("ymtc_nand_duration") or {})
    if int(state.get("ymtc_nand_duration_track_version") or 0) < YMTC_NAND_DURATION_TRACK_VERSION:
        ymtc_nand_state = _merge_ymtc_nand_state(YMTC_NAND_DURATION_BASELINE, ymtc_nand_state)
        state["ymtc_nand_duration_track_version"] = YMTC_NAND_DURATION_TRACK_VERSION
    ymtc_nand_alert_pending = bool(state.get("ymtc_nand_duration_alert_pending"))

    bernstein_state = dict(state.get("bernstein_memory_cycle") or {})
    if int(state.get("bernstein_memory_cycle_track_version") or 0) < BERNSTEIN_MEMORY_CYCLE_TRACK_VERSION:
        bernstein_state = _merge_bernstein_memory_cycle(bernstein_state, BERNSTEIN_MEMORY_CYCLE_BASELINE)
        state["bernstein_memory_cycle_track_version"] = BERNSTEIN_MEMORY_CYCLE_TRACK_VERSION

    market_changes: list[str] = []
    market_source_url = ""
    market_format_due = (
        int(state.get("hbm_market_alert_format_version") or 0) < HBM_MARKET_ALERT_FORMAT_VERSION
        and market_state.get("blended_asp_yoy_pct") is not None
    )
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_hbm_market_pricing(item)
        if not obs:
            continue
        merged = _merge_hbm_market_pricing(market_state, obs)
        changes = _hbm_market_pricing_changes(market_state, merged)
        market_state = merged
        if changes:
            market_changes.extend(changes)
            market_source_url = market_state.get("source_url") or obs.get("source_url") or market_source_url

    if market_format_due and not market_changes:
        market_changes = ["TrendForce 2027 HBM Blended ASP·8단 프리미엄 기준선 확정"]
        market_source_url = market_state.get("source_url") or ""

    trend_4q26_changes: list[str] = []
    trend_4q26_source_url = ""
    trend_4q26_prior_snapshot = dict(trend_4q26_state)
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_trendforce_4q26_revision(item)
        if not obs:
            continue
        merged = _merge_typed_state(trend_4q26_state, obs)
        changes = _trendforce_4q26_revision_changes(trend_4q26_state, merged)
        trend_4q26_state = merged
        if changes:
            trend_4q26_changes.extend(changes)
            trend_4q26_source_url = trend_4q26_state.get("source_url") or trend_4q26_source_url

    # On first install, force one current revision alert even if only part of the
    # latest official page was discoverable in this run. Current baseline numbers
    # are locked from TrendForce's 2026-09-30 official release + 2026-09-24 report.
    if trend_4q26_first_install:
        merged = _merge_typed_state(trend_4q26_state, TREND_4Q26_CURRENT_BASELINE)
        forced = _trendforce_4q26_revision_changes(trend_4q26_prior_snapshot, merged)
        trend_4q26_state = merged
        if forced:
            trend_4q26_changes = forced
            trend_4q26_source_url = TREND_4Q26_CURRENT_BASELINE["source_url"]

    trend_3q4q_changes: list[str] = []
    trend_3q4q_source_url = ""
    if trend_3q4q_first_install:
        trend_3q4q_changes = ["TrendForce 3Q26→4Q26 품목별 가격 상승 속도 분화 신규 기준"]
        trend_3q4q_source_url = TREND_3Q4Q_PACE_BASELINE["source_url"]

    korea_earnings_changes: list[str] = []
    korea_earnings_source_url = ""
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_korea_memory_earnings_state(item)
        if not obs:
            continue
        merged = _merge_typed_state(korea_earnings_state, obs)
        changes = _korea_memory_earnings_changes(korea_earnings_state, merged)
        korea_earnings_state = merged
        if changes:
            korea_earnings_changes.extend(changes)
            korea_earnings_source_url = korea_earnings_state.get("source_url") or korea_earnings_source_url

    micron_supply_changes: list[str] = []
    micron_supply_source_url = ""
    if micron_supply_upgrade_due:
        micron_supply_changes.append("Micron SCA 2031·FQ1-27 수익력·2028 공급제약 기준선 신규")
        micron_supply_source_url = MICRON_SUPPLY_COMMITMENT_BASELINE["source_url"]
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_micron_supply_commitment(item)
        if not obs:
            continue
        merged = _merge_typed_state(micron_supply_state, obs)
        changes = _micron_supply_commitment_changes(micron_supply_state, merged)
        micron_supply_state = merged
        if changes:
            micron_supply_changes.extend(changes)
            micron_supply_source_url = micron_supply_state.get("source_url") or micron_supply_source_url

    dgx_spark_changes: list[str] = []
    dgx_spark_source_url = ""
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_dgx_spark_memory_price(item)
        if not obs:
            continue
        merged = _merge_typed_state(dgx_spark_state, obs)
        changes = _dgx_spark_memory_price_changes(dgx_spark_state, merged)
        dgx_spark_state = merged
        if changes:
            dgx_spark_changes.extend(changes)
            dgx_spark_source_url = dgx_spark_state.get("source_url") or dgx_spark_source_url

    goldman_structural_changes: list[str] = []
    goldman_structural_source_url = ""
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_goldman_structural_memory(item)
        if not obs:
            continue
        merged = _merge_typed_state(goldman_structural_state, obs)
        changes = _goldman_structural_memory_changes(goldman_structural_state, merged)
        goldman_structural_state = merged
        if changes:
            goldman_structural_changes.extend(changes)
            goldman_structural_source_url = (
                goldman_structural_state.get("source_url")
                or obs.get("source_url")
                or goldman_structural_source_url
            )

    ymtc_nand_changes: list[str] = []
    ymtc_nand_source_url = ""
    if ymtc_nand_alert_pending:
        ymtc_nand_changes.append("YMTC발 메모리 공급부족 2029·가격인상·고수익 제품 우선배정 축 신규")
        ymtc_nand_source_url = ymtc_nand_state.get("source_url") or YMTC_NAND_DURATION_BASELINE["source_url"]
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_ymtc_nand_duration(item)
        if not obs:
            continue
        merged = _merge_ymtc_nand_state(ymtc_nand_state, obs)
        changes = _ymtc_nand_duration_changes(ymtc_nand_state, merged)
        ymtc_nand_state = merged
        if changes:
            ymtc_nand_changes.extend(changes)
            ymtc_nand_source_url = ymtc_nand_state.get("source_url") or obs.get("source_url") or ymtc_nand_source_url

    bernstein_changes: list[str] = []
    bernstein_source_url = ""
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_bernstein_memory_cycle(item)
        if not obs:
            continue
        merged = _merge_bernstein_memory_cycle(bernstein_state, obs)
        changes = _bernstein_memory_cycle_changes(bernstein_state, merged)
        bernstein_state = merged
        if changes:
            bernstein_changes.extend(changes)
            bernstein_source_url = bernstein_state.get("source_url") or obs.get("source_url") or bernstein_source_url

    china_cycle_changes: list[str] = []
    china_cycle_source = ""
    if china_cycle_upgrade_due:
        china_cycle_changes.append("신규 역풍: CXMT DRAM 증설·4F² 서버 출시계획과 ARK 메모리 투자 회피 구분")
        china_cycle_source = CHINA_DRAM_CYCLE_BASELINE["ark_quote_url"]
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_china_dram_cycle(item)
        if obs:
            merged = _merge_typed_state(china_cycle_state, obs)
            changes = _china_dram_cycle_changes(china_cycle_state, merged)
            china_cycle_state = merged
            if changes:
                china_cycle_changes.extend(changes)
                china_cycle_source = obs.get("source_url") or ""

    russian_changes: list[str] = []
    if russian_install_due:
        russian_changes.append("러시아 서버·eSSD 병행수입 재허용 검토 보도 기준선 신규: 아직 공식 법령 개정 아님")
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_russia_memory_import_update(item)
        if obs:
            updated = _merge_russia_memory_import(russian_state, obs)
            russian_changes.extend(_russia_memory_import_changes(russian_state, updated))
            russian_state = updated

    reclaimed_changes: list[str] = []
    reclaimed_source_url = ""
    if reclaimed_upgrade_due:
        reclaimed_changes.append("중국 폐휴대폰 회수칩 거래·저가폰 업체 조달 제보 신규 감시(제조사·정부 미확인)")
        reclaimed_source_url = RECLAIMED_MEMORY_BASELINE["source_url"]
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_reclaimed_memory(item)
        if not obs:
            continue
        updated = _merge_reclaimed_memory_state(reclaimed_state, obs)
        changes = _reclaimed_memory_changes(reclaimed_state, updated)
        reclaimed_state = updated
        if changes:
            reclaimed_changes.extend(changes)
            reclaimed_source_url = obs.get("source_url") or reclaimed_source_url

    rb_state = dict(state.get("reballed_smartphone") or {})
    essd_region_state = dict(state.get("china_essd_demand") or {})
    rb_changes: list[str] = []
    essd_region_changes: list[str] = []
    for x in sorted(items, key=lambda v: v.get("published_kst") or ""):
        rb = _reballed_smartphone_record(x)
        if rb:
            merged_rb = {**rb_state, **rb}
            changes = _watch_axis_change(rb_state, merged_rb, (
                "share_2026_low_pct", "share_2026_high_pct",
                "share_2027_low_pct", "share_2027_high_pct",
            ), "스마트폰 재생 메모리 침투율")
            if changes:
                rb_changes.extend(changes)
            rb_state = merged_rb  # Retain verified numbers even without a fresh alert.
        regional = _china_essd_demand_record(x)
        if regional:
            merged_regional = {**essd_region_state, **{k: v for k, v in regional.items() if v is not None}}
            changes = _watch_axis_change(essd_region_state, merged_regional, (
                "china_procurement_status", "north_america_status",
            ), "중국↔북미 기업용 SSD 수요")
            if changes:
                essd_region_changes.extend(changes)
            if essd_region_state.get("china_ai_subscription_risk") is True:
                merged_regional["china_ai_subscription_risk"] = True
            essd_region_state = merged_regional

    # Explicitly track the later 11/12 press report as a separate evidence tier.
    # It is not a signed cancellation and must not overwrite TrendForce's 11/05
    # cautious-procurement baseline or trigger again after Telegram ACK.
    essd_region_state, reported_changes = _china_essd_reported_order_cut(essd_region_state, now)
    essd_region_changes.extend(reported_changes)

    pc_notebook_changes: list[str] = []
    pc_notebook_source_url = ""
    if pc_notebook_upgrade_due:
        pc_notebook_changes.append(
            "PC 역풍 기준선 신규: 2027년 노트북 출하 기본 한 자릿수 초반 감소·가격 전가 시 한 자릿수 후반 감소 위험"
        )
        pc_notebook_source_url = PC_NOTEBOOK_DEMAND_BASELINE["source_url"]
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        observation = _extract_pc_notebook_demand(item)
        if not observation:
            continue
        updated = _merge_typed_state(pc_notebook_state, observation)
        changes = _pc_notebook_demand_changes(pc_notebook_state, updated)
        pc_notebook_state = updated
        if changes:
            pc_notebook_changes.extend(changes)
            pc_notebook_source_url = pc_notebook_state.get("source_url") or ""

    divergence_changes: list[str] = []
    divergence_source_url = ""
    if divergence_upgrade_due:
        divergence_changes.append(
            "TrendForce eSSD 구조축 신규: 2026 비트 수요 +80% 이상·추가 공급 대부분 계약 완료·NAND 신규 생산능력 2027~2028"
        )
        divergence_source_url = NAND_DIVERGENCE_BASELINE["source_url"]
    legacy_changes: list[str] = []
    legacy_source_url = ""
    for item in sorted(items, key=lambda x: x.get("published_kst") or ""):
        obs = _extract_nand_divergence(item)
        if obs:
            merged = _merge_typed_state(divergence_state, obs)
            changes = _nand_divergence_changes(divergence_state, merged)
            divergence_state = merged
            if changes:
                divergence_changes.extend(changes)
                divergence_source_url = divergence_state.get("source_url") or divergence_source_url
        legacy_obs = _extract_legacy_dram_state(item)
        if legacy_obs:
            merged_legacy = _merge_typed_state(legacy_state, legacy_obs)
            changes = _legacy_dram_changes(legacy_state, merged_legacy)
            legacy_state = merged_legacy
            if changes:
                legacy_changes.extend(changes)
                legacy_source_url = legacy_state.get("source_url") or legacy_source_url

    seen_titles = {
        _normalize_title(str(meta.get("title") or ""))
        for meta in seen.values()
        if isinstance(meta, dict)
    }
    new_items = []
    for x in items:
        if x["fingerprint"] in seen or _normalize_title(x["title"]) in seen_titles:
            continue
        # Market-pricing republishers are not separate alerts. They feed the
        # typed numeric state above; only an actual numeric/state change alerts.
        if _extract_hbm_market_pricing(x) or _is_hbm_market_pricing_republisher(x):
            continue
        # Bernstein price-cycle stories are routed through typed state. A new
        # headline alone must not alert unless a tracked price/year/LTA state changes.
        if _is_bernstein_memory_cycle_item(x):
            continue
        if _extract_korea_memory_earnings_state(x):
            continue
        if _extract_micron_supply_commitment(x) or _is_micron_supply_context_item(x):
            continue
        if _extract_dgx_spark_memory_price(x) or _is_dgx_spark_memory_price_item(x):
            continue
        if _extract_goldman_structural_memory(x) or _is_goldman_structural_memory_item(x):
            continue
        if _extract_ymtc_nand_duration(x) or _is_ymtc_nand_duration_item(x):
            continue
        if _extract_trendforce_4q26_revision(x):
            continue
        if _extract_pc_notebook_demand(x):
            continue
        if _reballed_smartphone_record(x) or _china_essd_demand_record(x):
            continue
        if _is_reclaimed_memory_item(x):
            # Prevent syndicated articles from leaking through the generic path.
            continue
        if _is_china_dram_cycle_item(x):
            continue
        if _is_russia_memory_import_item(x):
            # Source headlines are context, not proof a legal amendment passed.
            continue
        if _extract_nand_divergence(x) or _extract_legacy_dram_state(x):
            continue
        if _is_nand_nov19_press_story(x):
            # Routed into one verified 11/19 revision, not headline-based alerts.
            continue
        new_items.append(x)
    force_notify = os.getenv("FORCE_NOTIFY", "").strip().lower() in {"1", "true", "yes"}
    if force_notify:
        report_items = items[:5]
    elif initialized:
        report_items = new_items[:5]
    else:
        report_items = []
    prepared_items = [p for p in (_prepare_report_item(x) for x in report_items) if p is not None]

    # Do not mark eligible, capped-out candidates as already delivered.
    deferred = ({x["fingerprint"] for x in new_items} - {x["fingerprint"] for x in report_items}) if initialized and not force_notify else set()
    for item in items:
        if item["fingerprint"] in deferred:
            continue
        seen[item["fingerprint"]] = {
            "title": item["title"],
            "source": item.get("source"),
            "published_kst": item.get("published_kst"),
            "first_seen_kst": seen.get(item["fingerprint"], {}).get("first_seen_kst") or now.isoformat(timespec="seconds"),
        }

    if len(seen) > 700:
        keys = list(seen.keys())[-700:]
        seen = {k: seen[k] for k in keys}

    pending = {
        "initialized": True,
        "seen": seen,
        "updated_at_kst": now.isoformat(timespec="seconds"),
        "last_scan_count": len(items),
        "last_new_count": len(new_items),
        "hbm_market_pricing_track_version": HBM_MARKET_PRICE_TRACK_VERSION,
        "hbm_market_alert_format_version": HBM_MARKET_ALERT_FORMAT_VERSION if market_changes else int(state.get("hbm_market_alert_format_version") or 0),
        "hbm_market_pricing": market_state,
        "bernstein_memory_cycle_track_version": BERNSTEIN_MEMORY_CYCLE_TRACK_VERSION,
        "bernstein_memory_cycle": bernstein_state,
        "korea_memory_earnings_track_version": KOREA_MEMORY_EARNINGS_TRACK_VERSION,
        "korea_memory_earnings": korea_earnings_state,
        "micron_supply_commitment_track_version": MICRON_SUPPLY_COMMITMENT_TRACK_VERSION,
        "micron_supply_commitment": micron_supply_state,
        "dgx_spark_memory_price_track_version": DGX_SPARK_MEMORY_PRICE_TRACK_VERSION,
        "dgx_spark_memory_price": dgx_spark_state,
        "goldman_structural_memory_track_version": GOLDMAN_STRUCTURAL_MEMORY_TRACK_VERSION,
        "goldman_structural_memory": goldman_structural_state,
        "ymtc_nand_duration_track_version": YMTC_NAND_DURATION_TRACK_VERSION,
        "ymtc_nand_duration_alert_pending": False if ymtc_nand_changes else ymtc_nand_alert_pending,
        "ymtc_nand_duration": ymtc_nand_state,
        "trendforce_4q26_revision_track_version": TREND_4Q26_REVISION_TRACK_VERSION,
        "trendforce_4q26_revision": trend_4q26_state,
        "trendforce_3q4q_pace_track_version": TREND_3Q4Q_PACE_TRACK_VERSION,
        "trendforce_3q4q_pace": trend_3q4q_state,
        "reclaimed_memory_track_version": RECLAIMED_MEMORY_TRACK_VERSION,
        "reclaimed_memory": reclaimed_state,
        "reballed_smartphone": rb_state,
        "china_essd_demand": essd_region_state,
        "foxconn_supply_outlook": foxconn_state,
        "trendforce_price_nov12": price_state,
        "semianalysis_accelerator_revision": semia_next,
        "china_dram_cycle_track_version": CHINA_DRAM_CYCLE_TRACK_VERSION,
        "china_dram_cycle": china_cycle_state,
        "pc_notebook_demand_track_version": PC_NOTEBOOK_DEMAND_TRACK_VERSION,
        "pc_notebook_demand": pc_notebook_state,
        "russia_memory_import_track_version": RUSSIA_MEMORY_IMPORT_TRACK_VERSION,
        "russia_memory_import": russian_state,
        "nand_divergence_track_version": NAND_DIVERGENCE_TRACK_VERSION,
        "nand_divergence": divergence_state,
        "legacy_dram_track_version": LEGACY_DRAM_TRACK_VERSION,
        "legacy_dram": legacy_state,
    }
    for key in (
        "last_successful_delivery_kst",
        "telegram_message_ids",
        "telegram_message_id",
        "bot_username",
        "delivery_receipt",
    ):
        if state.get(key) is not None:
            pending[key] = state[key]
    # The separately verified NAND forecast is ACK-gated. Carry its complete
    # existing record into ordinary scans; otherwise a quiet scan drops the
    # confirmed 11/19 event ID and the downstream integrity gate mistakes
    # that deletion for a new, unrendered event, blocking the entire workflow.
    if "nand_2027_reversal_samr" in state:
        pending["nand_2027_reversal_samr"] = state["nand_2027_reversal_samr"]
    if DRAM_NOV27_STATE_KEY in state:
        pending[DRAM_NOV27_STATE_KEY] = state[DRAM_NOV27_STATE_KEY]
    if JPM_CYCLE_STATE_KEY in state:
        pending[JPM_CYCLE_STATE_KEY] = state[JPM_CYCLE_STATE_KEY]
    if BOFA_NOV27_STATE_KEY in state:
        pending[BOFA_NOV27_STATE_KEY] = state[BOFA_NOV27_STATE_KEY]
    if NOMURA_NOV27_STATE_KEY in state:
        pending[NOMURA_NOV27_STATE_KEY] = state[NOMURA_NOV27_STATE_KEY]
    if EXPORT_PV_STATE_KEY in state:
        pending[EXPORT_PV_STATE_KEY] = state[EXPORT_PV_STATE_KEY]
    if CPU_MEMORY_STATE_KEY in state:
        pending[CPU_MEMORY_STATE_KEY] = state[CPU_MEMORY_STATE_KEY]
    if GPU_RENTAL_STATE_KEY in state:
        pending[GPU_RENTAL_STATE_KEY] = state[GPU_RENTAL_STATE_KEY]
    if KB_DEC1_STATE_KEY in state:
        pending[KB_DEC1_STATE_KEY] = state[KB_DEC1_STATE_KEY]
    if GS_FEEDBACK_STATE_KEY in state:
        pending[GS_FEEDBACK_STATE_KEY] = state[GS_FEEDBACK_STATE_KEY]
    for key in (TF_SERVER_DEC4_KEY,SNDK_DEC2_KEY,NOMURA_DEC3_KEY,RADAR_KEY,ROBOT_MEMORY_KEY,JPM_DEC12_KEY,NAND_DEC12_KEY,DEC13_DETAIL_KEY,DEC21_EVIDENCE_KEY,TF_AI_REV_KEY,DEC29_KEY):
        if key in state:
            pending[key]=state[key]
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    status_lines = [
        "# 메모리 현물·계약가·DRAM/HBM CAPA 웹 감시",
        "",
        f"- 조회시각(KST): {now.isoformat(timespec='seconds')}",
        f"- 유효 후보: {len(items)}건",
        f"- 신규 후보: {len(new_items)}건",
        f"- Telegram 대상 신규: {len(prepared_items)}건",
        f"- HBM 시장 가격 숫자 변화: {len(market_changes)}건",
        f"- Bernstein 가격 사이클 상태 변화: {len(bernstein_changes)}건",
        f"- 삼성전자·SK하이닉스 영업이익 컨센서스 변화: {len(korea_earnings_changes)}건",
        f"- Micron 2027 공급 확약 변화: {len(micron_supply_changes)}건",
        f"- NVIDIA DGX Spark 메모리·가격 전가 변화: {len(dgx_spark_changes)}건",
        f"- Goldman 장기 DRAM·NAND 수급 변화: {len(goldman_structural_changes)}건",
        f"- YMTC NAND·메모리 공급기간 변화: {len(ymtc_nand_changes)}건",
        f"- TrendForce 4Q26 전망 리비전 변화: {len(trend_4q26_changes)}건",
        f"- TrendForce 3Q→4Q 가격속도 변화: {len(trend_3q4q_changes)}건",
        f"- NAND 소비자↔기업용 eSSD 양극화 변화: {len(divergence_changes)}건",
        f"- CXMT DRAM·ARK 투자 회피 역풍 변화: {len(china_cycle_changes)}건",
        f"- 중국 회수 메모리칩 거래·제조사 실제 채택 변화: {len(reclaimed_changes)}건",
        f"- 공식 리볼링 스마트폰 침투율 변화: {len(rb_changes)}건",
        f"- 중국↔북미 기업용 SSD 수요 차별화 변화: {len(essd_region_changes)}건",
        f"- 폭스콘 2027 메모리 공급 전망 변화: {len(foxconn_changes)}건",
        f"- SemiAnalysis 가속기·HBM 모델 전망 경보: {'신규' if semia_change else '중복 차단'}",
        f"- 엔비디아 가격·출하 세부 보강: {'신규' if semia_nvidia_due else '중복 차단'}",
        f"- 40% 비중 가정·전체 투자 환산 분석: {'신규' if capex_mix_due else '중복 차단'}",
        f"- TrendForce 11/12 가격 분화 보도 변화: {len(price_changes)}건",
        f"- 부가 원문 접근·검증 경고: {len(source_warnings or [])}건",
        f"- PC 메모리·CPU 원가→노트북 수요 역풍 변화: {len(pc_notebook_changes)}건",
        f"- 러시아 서버·eSSD 병행수입 규제 변화: {len(russian_changes)}건",
        f"- 구세대 DRAM EOL·배정 변화: {len(legacy_changes)}건",
        f"- 원천 오류: {len(errors)}건",
    ]
    if errors:
        status_lines += ["", "## 오류", *[f"- {x}" for x in errors[:6]]]
    if source_warnings:
        status_lines += ["", "## 부가 원천 검증 보류", *[f"- {x}" for x in source_warnings[:4]]]
    STATUS_PATH.write_text("\n".join(status_lines) + "\n", encoding="utf-8")

    if ALERT_PATH.exists():
        ALERT_PATH.unlink()
    if not prepared_items and not market_changes and not bernstein_changes and not korea_earnings_changes and not micron_supply_changes and not dgx_spark_changes and not goldman_structural_changes and not ymtc_nand_changes and not trend_4q26_changes and not trend_3q4q_changes and not divergence_changes and not pc_notebook_changes and not china_cycle_changes and not reclaimed_changes and not rb_changes and not essd_region_changes and not foxconn_changes and not price_changes and not russian_changes and not legacy_changes and not semia_change and not semia_nvidia_due and not capex_mix_due:
        return

    lines = ["<b>[메모리 수급 변화 감지]</b>"]
    typed_changes = int(semia_change) + int(semia_nvidia_due) + int(capex_mix_due) + len(market_changes) + len(bernstein_changes) + len(korea_earnings_changes) + len(micron_supply_changes) + len(dgx_spark_changes) + len(goldman_structural_changes) + len(ymtc_nand_changes) + len(trend_4q26_changes) + len(trend_3q4q_changes) + len(divergence_changes) + len(pc_notebook_changes) + len(china_cycle_changes) + len(reclaimed_changes) + len(rb_changes) + len(essd_region_changes) + len(foxconn_changes) + len(price_changes) + len(russian_changes) + len(legacy_changes)
    total_visible = typed_changes + len(prepared_items)
    lines.append(f"조회 {now.strftime('%Y-%m-%d %H:%M')} KST · 핵심 변화 {total_visible}건")
    if semia_change:
        lines.append("한눈에: <b>SemiAnalysis 2028년 가속기 설비투자 −28%·HBM 수요 −30% 전망 하향</b>")
    elif semia_nvidia_due:
        lines.append("한눈에: <b>엔비디아 출하·Feynman 평균판매단가 전망 하향 세부 수치</b>")
    elif capex_mix_due:
        lines.append("한눈에: <b>가속기 투자 −28%는 전체 AI 시설 투자 −28%와 다름</b>")
    elif trend_4q26_changes:
        lines.append(
            "한눈에: <b>TrendForce 4Q26 전망 대폭 상향 — "
            + f"DRAM +{TREND_4Q26_PRIOR_BASELINE['conventional_dram_min_pct']:.0f}~{TREND_4Q26_PRIOR_BASELINE['conventional_dram_max_pct']:.0f}%→+"
            + f"{float(trend_4q26_state.get('conventional_dram_min_pct') or 0):.0f}~{float(trend_4q26_state.get('conventional_dram_max_pct') or 0):.0f}%, "
            + f"NAND +{TREND_4Q26_PRIOR_BASELINE['overall_nand_min_pct']:.0f}~{TREND_4Q26_PRIOR_BASELINE['overall_nand_max_pct']:.0f}%→+"
            + f"{float(trend_4q26_state.get('overall_nand_min_pct') or 0):.0f}~{float(trend_4q26_state.get('overall_nand_max_pct') or 0):.0f}%</b>"
        )
    elif trend_3q4q_changes:
        lines.append("한눈에: <b>3Q→4Q 가격속도 분화 — DRAM·NAND 둔화, HBM 가속, Enterprise SSD +23~28%</b>")
    elif market_changes:
        one = market_changes[0]
        lines.append("한눈에: <b>" + html.escape(one) + "</b>")
    elif korea_earnings_changes:
        one = korea_earnings_changes[0]
        lines.append("한눈에: <b>" + html.escape(one) + "</b>")
    elif dgx_spark_changes:
        one = dgx_spark_changes[0]
        lines.append("한눈에: <b>" + html.escape(one) + "</b>")
    elif ymtc_nand_changes:
        one = ymtc_nand_changes[0]
        lines.append("한눈에: <b>" + html.escape(one) + "</b>")
    elif goldman_structural_changes:
        one = goldman_structural_changes[0]
        lines.append("한눈에: <b>" + html.escape(one) + "</b>")
    elif micron_supply_changes:
        one = micron_supply_changes[0]
        lines.append("한눈에: <b>" + html.escape(one) + "</b>")
    elif bernstein_changes:
        one = bernstein_changes[0]
        lines.append("한눈에: <b>" + html.escape(one) + "</b>")
    elif divergence_changes:
        one = divergence_changes[0]
        lines.append("한눈에: <b>" + html.escape(one) + "</b>")
    elif china_cycle_changes:
        lines.append("한눈에: <b>" + html.escape(china_cycle_changes[0]) + "</b>")
    elif foxconn_changes:
        lines.append("한눈에: <b>" + html.escape(foxconn_changes[0]) + "</b>")
    elif price_changes:
        lines.append("한눈에: <b>" + html.escape(price_changes[0]) + "</b>")
    elif rb_changes:
        lines.append("한눈에: <b>" + html.escape(rb_changes[0]) + "</b>")
    elif essd_region_changes:
        lines.append("한눈에: <b>" + html.escape(essd_region_changes[0]) + "</b>")
    elif reclaimed_changes:
        lines.append("한눈에: <b>" + html.escape(reclaimed_changes[0]) + "</b>")
    elif russian_changes:
        lines.append("한눈에: <b>" + html.escape(russian_changes[0]) + "</b>")
    elif pc_notebook_changes:
        lines.append("한눈에: <b>" + html.escape(pc_notebook_changes[0]) + "</b>")
    elif legacy_changes:
        one = legacy_changes[0]
        lines.append("한눈에: <b>" + html.escape(one) + "</b>")
    elif prepared_items:
        p0 = prepared_items[0]
        lines.append("한눈에: <b>" + html.escape(f"{p0['label']} · {p0['core']}") + "</b>")
    if trend_4q26_changes:
        lines.append("• <b>TrendForce 4Q26 메모리 가격 전망 리비전</b>")
        for change in list(dict.fromkeys(trend_4q26_changes)):
            lines.append("  " + html.escape(change))
        for summary in _trendforce_4q26_revision_summary(TREND_4Q26_PRIOR_BASELINE, trend_4q26_state):
            lines.append("  리비전 강도: " + html.escape(summary))
        if trend_4q26_state.get("enterprise_ssd_min_pct") is not None:
            lines.append(
                f"  Enterprise SSD: <b>+{float(trend_4q26_state['enterprise_ssd_min_pct']):.0f}~{float(trend_4q26_state['enterprise_ssd_max_pct']):.0f}% QoQ</b>"
            )
        lines.append("  원인: 북미 CSP의 AI 서버·agentic AI 투자 확대 → RDIMM·QLC 기업용 SSD 추가 주문")
        lines.append("  공급: 선단 DRAM 생산능력을 server DRAM·HBM에 우선 배분 → conventional DRAM 공급도 타이트")
        lines.append("  저장계층: KV 캐시 오프로딩이 QLC 기업용 SSD 수요를 끌어올려 NAND 가격 상승폭 확대")
        lines.append("  실적 의미: 삼성전자·SK하이닉스·Micron은 DRAM 평균판매단가, 삼성전자·SK하이닉스/Solidigm·Micron·SanDisk는 기업용 SSD 제품혼합이 핵심")
        lines.append("  역풍: PC·스마트폰은 메모리 원가 상승으로 BOM 부담·출하 감소 위험")
        lines.append("  다음 확인: 실제 4Q 계약 체결가 · 서버 RDIMM 추가 주문 · enterprise SSD LTA/배정 · 공급사 재고")
        lines.append("  기준 구분: 7월 수치는 사용자 제공 기준 + TrendForce 인용 리서치 교차확인, 9월 수치는 TrendForce 공식 공개자료")
        if trend_4q26_source_url:
            lines.append('  <a href="' + html.escape(trend_4q26_source_url, quote=True) + '">TrendForce 최신 공식자료</a>')
        research_url = trend_4q26_state.get("research_url") or TREND_4Q26_CURRENT_BASELINE.get("research_url")
        if research_url:
            lines.append('  <a href="' + html.escape(str(research_url), quote=True) + '">4Q26 Memory Price Forecast</a>')
        prior_url = TREND_4Q26_PRIOR_BASELINE.get("source_url")
        if prior_url:
            lines.append('  <a href="' + html.escape(str(prior_url), quote=True) + '">7월 기준 교차확인</a>')

    if trend_3q4q_changes:
        lines.append("• <b>TrendForce 3Q26→4Q26 가격 상승 속도</b>")
        for summary in _trend_3q4q_pace_summary(trend_3q4q_state):
            lines.append("  " + html.escape(summary))
        for summary in _trend_relative_spread_summary(trend_3q4q_state):
            lines.append("  상대 비교: " + html.escape(summary))
        if trend_3q4q_state.get("q4_enterprise_ssd_min_pct") is not None:
            lines.append(
                f"  Enterprise SSD: 4Q <b>+{float(trend_3q4q_state['q4_enterprise_ssd_min_pct']):.0f}~{float(trend_3q4q_state['q4_enterprise_ssd_max_pct']):.0f}% QoQ</b> — 주요 메모리 중 가격 상승폭 가속 축"
            )
        lines.append("  해석: 전체 DRAM·NAND 가격 상승률은 3Q보다 다소 둔화하지만, HBM과 기업용 SSD는 AI 수요 때문에 오히려 더 강해지는 양극화")
        lines.append("  다음 확인: HBM Blended·Enterprise SSD 실제 계약가, CSP 추가주문, LTA 상단, QLC 배정")
        if trend_3q4q_source_url:
            lines.append('  <a href="' + html.escape(trend_3q4q_source_url, quote=True) + '">TrendForce 4Q26 공식자료</a>')

    if market_changes:
        lines.append("• <b>HBM 시장 가격 상태 변화</b>")
        for change in market_changes:
            lines.append("  " + html.escape(change))
        if market_state.get("blended_asp_yoy_pct") is not None:
            lines.append(f"  2027 Blended ASP: <b>+{float(market_state['blended_asp_yoy_pct']):.0f}% YoY</b> → 2026=100이면 2027=221")
        if market_state.get("mainstream_layers") is not None:
            lines.append(f"  주류 적층 전망: <b>{int(market_state['mainstream_layers'])}단</b>")
        if market_state.get("eight_hi_premium_min_pct") is not None:
            lines.append(
                f"  8단 HBM Gb당 판매가격: 12단 대비 <b>+{float(market_state['eight_hi_premium_min_pct']):.0f}~{float(market_state['eight_hi_premium_max_pct']):.0f}%</b>"
            )
        be = _hbm_market_break_even_summary(market_state)
        if be:
            lines.append("  매출 연결: " + html.escape(be))
        lines.append("  ※ 시장 전체 TrendForce Blended ASP이며 삼성전자·SK하이닉스·Micron 개별 ASP와 별도")
        if market_source_url:
            lines.append('  <a href="' + html.escape(market_source_url, quote=True) + '">기사 원문</a>')
        ref = market_state.get("research_reference_url")
        if ref:
            lines.append('  <a href="' + html.escape(ref, quote=True) + '">TrendForce HBM 보고서</a>')
        secondary = market_state.get("secondary_source_url")
        if secondary:
            lines.append('  <a href="' + html.escape(secondary, quote=True) + '">국내 보도</a>')
    if trend_4q26_changes or trend_3q4q_changes or market_changes or korea_earnings_changes:
        lines.append("• <b>ASP 상승률·주가·재평가 점검</b>")
        for note in _asp_stock_rerating_context():
            lines.append("  " + html.escape(note))

    if korea_earnings_changes:
        lines.append("• <b>삼성전자·SK하이닉스 영업이익 시장 컨센서스 변화</b>")
        for change in list(dict.fromkeys(korea_earnings_changes)):
            lines.append("  " + html.escape(change))
        current = korea_earnings_state.get("current_combined_op_krw_trn")
        nxt = korea_earnings_state.get("next_combined_op_krw_trn")
        if current is not None and nxt is not None:
            growth = (float(nxt) / float(current) - 1.0) * 100.0
            lines.append(f"  계산: <b>약 {float(current):.0f}조→{float(nxt):.0f}조원, +{growth:.1f}%</b>")
        lines.append("  성격: 확정 실적이 아니라 FnGuide 등 증권사 평균 전망치의 변화")
        lines.append("  원인 구분: 2026은 범용 DRAM, 2027은 HBM 가격·제품혼합 확대 기대를 분리해서 해석")
        lines.append("  HBM 연결: TrendForce 2027 HBM Blended ASP +121% YoY 전망은 시장 전체 전망이며 개별 기업 ASP와 별도")
        if korea_earnings_source_url:
            lines.append('  <a href="' + html.escape(korea_earnings_source_url, quote=True) + '">근거 기사</a>')

    if micron_supply_changes:
        lines.append("• <b>Micron 공급 확약·FQ1-27 수익력 상태 변화</b>")
        for change in list(dict.fromkeys(micron_supply_changes)):
            lines.append("  " + html.escape(change))
        pct = micron_supply_state.get("output_committed_min_pct")
        if pct is not None:
            lines.append(f"  2027 공급: Micron 총출력의 <b>{float(pct):.0f}% 이상</b>이 이미 고객에게 확약")
        if micron_supply_state.get("sca_count") is not None:
            lines.append(
                f"  SCA: <b>{int(micron_supply_state['sca_count'])}건</b> · "
                f"현재 2030년까지 매출의 <b>{float(micron_supply_state.get('sca_revenue_share_2030_pct') or 0):.0f}%+</b> 추정 · "
                f"가격 프레임워크 적용 약 <b>{float(micron_supply_state.get('sca_pricing_framework_pct') or 0):.0f}%</b>"
            )
        if micron_supply_state.get("sca_end_year") is not None:
            lines.append(f"  계약 만기: 기존 SCA 연장·신규 SCA가 <b>{int(micron_supply_state['sca_end_year'])}년</b>까지 확대")
        if micron_supply_state.get("rpo_usd_bn") is not None:
            lines.append(
                "  계약 잔액: RPO 약 <b>$" + f"{float(micron_supply_state['rpo_usd_bn']):.0f}B</b> · "
                + "고객 현금예치·관련 약정 약 <b>$" + f"{float(micron_supply_state.get('customer_commitments_usd_bn') or 0):.0f}B</b>"
            )
        if micron_supply_state.get("fq1_27_implied_op_usd_bn") is not None:
            lines.append(
                "  FQ1-27 비GAAP 영업이익 환산: <b>약 $" + f"{float(micron_supply_state['fq1_27_implied_op_usd_bn']):.1f}B</b> "
                + "= 매출 $" + f"{float(micron_supply_state.get('fq1_27_revenue_usd_bn') or 0):.1f}B × "
                + f"매출총이익률 {float(micron_supply_state.get('fq1_27_non_gaap_gm_pct') or 0):.2f}% "
                + "- 영업비용 $" + f"{float(micron_supply_state.get('fq1_27_non_gaap_opex_usd_bn') or 0):.2f}B"
            )
            lines.append("  ※ 회사가 영업이익 가이던스를 직접 제시한 것이 아니라 공식 매출·매출총이익률·영업비용 가이던스로 역산한 수치")
        if micron_supply_state.get("memory_shortage_through_year") is not None:
            lines.append(f"  공급: DRAM·NAND 모두 <b>{int(micron_supply_state['memory_shortage_through_year'])}년까지 공급제약</b> 전망")
        lines.append("  범위: 2027 75%+ 확약은 SCA 고객 + 비SCA 고객을 합친 전체 고객 기반 기준")
        lines.append("  해석: 단기 이익 급증보다 2031 계약·가격 프레임워크·RPO가 메모리 사이클 변동성을 얼마나 낮추는지가 재평가 핵심")
        lines.append("  역풍: HBM 디스펙·CXL·신규 클린룸 램프가 예상보다 빨라지면 2028 이후 가격·마진 정상화가 빨라질 수 있음")
        lines.append("  검증: CEO 컨퍼런스콜 발언 재전사 + Micron 공식 FQ4-26 실적·FQ1-27 가이던스 교차확인")
        if micron_supply_source_url:
            lines.append('  <a href="' + html.escape(micron_supply_source_url, quote=True) + '">근거 발언</a>')
        official = micron_supply_state.get("official_context_url") or MICRON_SUPPLY_COMMITMENT_BASELINE.get("official_context_url")
        if official:
            lines.append('  <a href="' + html.escape(str(official), quote=True) + '">Micron 공식 실적자료</a>')


    if dgx_spark_changes:
        lines.append("• <b>NVIDIA DGX Spark 메모리 원가·제품구성 전가 변화</b>")
        for change in list(dict.fromkeys(dgx_spark_changes)):
            lines.append("  " + html.escape(change))
        p64 = dgx_spark_state.get("sku_64_price_usd")
        p128 = dgx_spark_state.get("sku_128_fe_price_usd")
        prior128 = dgx_spark_state.get("sku_128_prior_price_usd")
        launch128 = dgx_spark_state.get("sku_128_launch_price_usd")
        if p64 is not None:
            lines.append(
                "  64GB SKU: <b>$" + f"{float(p64):,.0f}</b> · "
                + html.escape(str(dgx_spark_state.get("sku_64_available_date") or "출시일 미확인"))
                + " · 최대 "
                + f"<b>{float(dgx_spark_state.get('sku_64_model_limit_b') or 0):.0f}B</b> 파라미터 모델"
            )
        if p128 is not None:
            price_status = (
                "NVIDIA 공식 확인"
                if dgx_spark_state.get("sku_128_fe_price_official_confirmed")
                else "신뢰보도 확인 · NVIDIA 현재 가격페이지 직접 확인 전"
            )
            line = "  128GB Founders Edition: <b>$" + f"{float(p128):,.0f}</b> · " + price_status
            if prior128:
                line += " · 2026-02 $" + f"{float(prior128):,.0f} 대비 {(float(p128)/float(prior128)-1)*100:+.1f}%"
            if launch128:
                line += " · 출시가 $" + f"{float(launch128):,.0f} 대비 {(float(p128)/float(launch128)-1)*100:+.1f}%"
            lines.append(line)
        if p64 is not None and p128 is not None:
            lines.append(
                f"  가격구조: 64GB는 128GB 현행가보다 {(1-float(p64)/float(p128))*100:.1f}% 낮지만 메모리는 50% 적음"
            )
            two64 = float(p64) * 2.0
            lines.append(
                "  2대 구성: <b>$" + f"{two64:,.0f}</b> = 128GB 메모리 풀 · "
                + f"128GB 단일기보다 비용 {(two64/float(p128)-1)*100:+.1f}%"
            )
        if dgx_spark_state.get("cluster_speedup_x") is not None:
            lines.append(
                f"  성능: NVIDIA의 <b>{html.escape(str(dgx_spark_state.get('cluster_speedup_benchmark') or '특정 벤치마크'))}</b>에서 "
                + f"2대 64GB 클러스터가 단일 시스템 대비 최대 <b>{float(dgx_spark_state['cluster_speedup_x']):.1f}x</b> — 모든 워크로드의 일반 성능 수치가 아님"
            )
        lines.append("  메모리 층위: DGX Spark 통합 메모리는 <b>LPDDR5X</b>이며 HBM 가격 신호와 별도 추적")
        if p64 is not None and launch128 is not None:
            lines.append(
                "  역사 비교: 새 64GB 시작가는 2025년 128GB 출시가보다 "
                + f"{(float(p64)/float(launch128)-1)*100:+.1f}% 높음 — 메모리는 절반이지만 시스템 가격은 더 높음"
            )
        if dgx_spark_state.get("memory_supply_cost_pressure"):
            lines.append(
                "  공식 원가 신호: NVIDIA는 2026-02-25 Founders Edition MSRP "
                "$3,999→$4,699 인상 원인을 전세계 메모리 공급제약이라고 명시"
            )
        if p128 is not None and not dgx_spark_state.get("sku_128_fe_price_official_confirmed"):
            lines.append(
                "  현재 $6,950와 이번 64GB SKU의 직접 인과: 신뢰보도 단계 · "
                "NVIDIA 공개 현재가 페이지와 이번 $6,950 인상 원인 공식 문구는 아직 미확인"
            )
        lines.append("  의미: HBM이 아니라 LPDDR5X 통합 메모리의 부족·가격 압력이 로컬 AI 완제품의 가격·용량 구성까지 번지는지 보는 downstream 실물 지표")
        lines.append("  다음 확인: 10/23 OEM 실제 판매가·재고, NVIDIA 공식 128GB 현행 MSRP, LPDDR5X 계약가, 64GB↔128GB 판매 비중")
        official = DGX_SPARK_MEMORY_PRICE_BASELINE.get("source_url")
        secondary = DGX_SPARK_MEMORY_PRICE_BASELINE.get("secondary_source_url")
        prior_source = DGX_SPARK_MEMORY_PRICE_BASELINE.get("prior_price_source_url")
        if dgx_spark_source_url and dgx_spark_source_url != official:
            lines.append('  <a href="' + html.escape(str(dgx_spark_source_url), quote=True) + '">이번 변화 근거</a>')
        if official:
            lines.append('  <a href="' + html.escape(str(official), quote=True) + '">NVIDIA 공식 64GB 발표</a>')
        if secondary:
            lines.append('  <a href="' + html.escape(str(secondary), quote=True) + '">128GB 현행가 교차확인</a>')
        if prior_source:
            lines.append('  <a href="' + html.escape(str(prior_source), quote=True) + '">NVIDIA 공식 2026-02 가격변경 공지</a>')

    if ymtc_nand_changes:
        lines.append("• <b>YMTC NAND·메모리 공급부족 기간·제품배정 변화</b>")
        for change in list(dict.fromkeys(ymtc_nand_changes)):
            lines.append("  " + html.escape(change))
        ys = ymtc_nand_state
        if ys.get("shortage_through_year") is not None:
            officiality = (
                "YMTC 공식 가이던스"
                if ys.get("shortage_official_guidance")
                else "The Wire China의 익명 YMTC 직원 발언 · 회사 공식 가이던스 아님"
            )
            lines.append(
                f"  기간: <b>{int(ys['shortage_through_year'])}년 전후까지</b> 공급부족 가능성 · "
                + html.escape(officiality)
            )
        lines.append(
            "  범위 주의: 원보도의 '3년'은 <b>global memory shortage</b> 문맥으로 재인용되며, "
            "YMTC의 NAND 전용 공식 수급 가이던스로 승격하지 않음"
        )
        if ys.get("price_increase_reported"):
            lines.append("  현재 행동: YMTC 가격 인상 보도 확인")
        if ys.get("capacity_shift_high_margin_reported"):
            lines.append("  생산배정: 제한된 생산능력을 고수익 제품으로 우선 전환했다는 보도 확인")
        share = ys.get("q2_2026_nand_shipment_share_pct")
        rank = ys.get("q2_2026_nand_shipment_rank")
        if share is not None:
            lines.append(
                f"  Counterpoint 공식: 2Q26 NAND <b>비트 출하량 점유율 {float(share):.0f}%"
                + (f" · 글로벌 {int(rank)}위" if rank is not None else "")
                + "</b>"
            )
        essd = ys.get("q2_2026_essd_bit_share_pct")
        essd_prior = ys.get("q2_2025_essd_bit_share_pct")
        if essd is not None:
            line = f"  수요축: 기업용 SSD가 2Q26 전체 NAND 비트 출하량의 <b>{float(essd):.0f}%</b>"
            if essd_prior is not None:
                line += f" · 전년 <b>{float(essd_prior):.0f}%</b>에서 확대"
            lines.append(line)
        lines.append(
            "  반대 전망: TrendForce는 2026 NAND 공급부족을 <b>4~5%</b>로 보지만 "
            "<b>2H27부터 중국 증산·공정전환으로 수급 완화</b>를 전망 — YMTC 2029 발언과 정면 충돌"
        )
        lines.append(
            "  비교: Micron은 2027·2028에도 메모리 수요가 공급을 웃돌 것으로 보지만, "
            "2029까지라는 YMTC 익명 발언을 공식 확인한 것은 아님"
        )
        lines.append(
            "  의미: 중국 증산이 곧바로 저가 NAND로 풀리는지보다, 신규 비트가 <b>eSSD·고수익 제품에 우선 배정되는지</b>가 "
            "Samsung·SK hynix/Solidigm·Micron·Kioxia의 ASP와 소비자 SSD 가격을 좌우"
        )
        lines.append(
            "  실패 경로: 중국 신규 장비·고단 적층 전환이 빠르게 램프되고 소비자 수요가 약하면 "
            "TrendForce 시나리오처럼 2H27부터 공급부족이 완화될 수 있음"
        )
        lines.append(
            "  다음 확인: YMTC 공식 가이던스 여부 · 가격 추가 인상/인하 · eSSD 제품혼합 · "
            "Counterpoint 분기 출하점유율 · 중국 NAND 비트 생산능력 · TrendForce 수급균형 시점"
        )
        if ymtc_nand_source_url:
            lines.append('  <a href="' + html.escape(str(ymtc_nand_source_url), quote=True) + '">이번 변화 근거</a>')
        cp = ys.get("counterpoint_url") or YMTC_NAND_DURATION_BASELINE.get("counterpoint_url")
        tf = ys.get("trendforce_url") or YMTC_NAND_DURATION_BASELINE.get("trendforce_url")
        src = ys.get("source_url") or YMTC_NAND_DURATION_BASELINE.get("source_url")
        secondary = ys.get("secondary_source_url") or YMTC_NAND_DURATION_BASELINE.get("secondary_source_url")
        if src:
            lines.append('  <a href="' + html.escape(str(src), quote=True) + '">The Wire China 원문</a>')
        if secondary:
            lines.append('  <a href="' + html.escape(str(secondary), quote=True) + '">익명 발언 재인용 교차확인</a>')
        if cp:
            lines.append('  <a href="' + html.escape(str(cp), quote=True) + '">Counterpoint NAND 출하 구조</a>')
        if tf:
            lines.append('  <a href="' + html.escape(str(tf), quote=True) + '">TrendForce 2H27 완화 전망</a>')

    if goldman_structural_changes:
        lines.append("• <b>Goldman Sachs 장기 DRAM·NAND 수급 기간 변화</b>")
        for change in list(dict.fromkeys(goldman_structural_changes)):
            lines.append("  " + html.escape(change))
        dx = goldman_structural_state
        lines.append(
            "  DRAM 공급부족률: "
            f"2026E <b>{float(dx.get('dram_undersupply_2026_pct') or 0):.1f}%</b> → "
            f"2027E <b>{float(dx.get('dram_undersupply_2027_pct') or 0):.1f}%</b> → "
            f"2028E <b>{float(dx.get('dram_undersupply_2028_pct') or 0):.1f}%</b>"
        )
        lines.append(
            "  NAND 공급부족률: "
            f"2026E <b>{float(dx.get('nand_undersupply_2026_pct') or 0):.1f}%</b> → "
            f"2027E <b>{float(dx.get('nand_undersupply_2027_pct') or 0):.1f}%</b> → "
            f"2028E <b>{float(dx.get('nand_undersupply_2028_pct') or 0):.1f}%</b>"
        )
        if dx.get("token_consumption_2030_x") is not None:
            lines.append(
                f"  수요축: Goldman Sachs 공식 전망상 2030년 월간 토큰 소비는 2026년 대비 <b>{float(dx['token_consumption_2030_x']):.0f}배</b>"
                + (
                    f", <b>{float(dx.get('token_consumption_2030_monthly_quadrillion') or 0):.0f} quadrillion tokens/월</b>"
                    if dx.get("token_consumption_2030_monthly_quadrillion") is not None else ""
                )
            )
        if dx.get("undersupply_2029_2030_likely"):
            status = (
                "Goldman Sachs 공개 공식자료 확인"
                if dx.get("undersupply_2029_2030_official_public_confirmed")
                else "사용자 제공 Goldman Exhibit 19 캡처 문구 · 공개 공식자료 직접 확인 전"
            )
            lines.append("  2029~2030: 공급부족 지속 가능성 표기 · <b>" + html.escape(status) + "</b>")
        lines.append(
            "  기간 차이: 기존 Bernstein 기준은 2028년 정상화, 반면 Goldman 수급모델은 "
            "2028E에도 DRAM 3.9%·NAND 3.0% 공급부족 — 기관별 정상화 시점을 별도 상태로 추적"
        )
        lines.append(
            "  실패 경로: 신규 팹 램프·수율 안정이 예상보다 빠르거나, AI 토큰당 메모리 사용량·KV 캐시 효율이 크게 개선되면 "
            "2028~2030 부족폭이 축소될 수 있음"
        )
        lines.append("  다음 확인: Goldman 수급모델 리비전 · 2029~2030 공식 공개자료 · DRAM/NAND 웨이퍼 캐파 · eSSD EB 수요 · 실제 계약가")
        token_url = dx.get("token_source_url") or GOLDMAN_STRUCTURAL_MEMORY_BASELINE.get("token_source_url")
        deficit_url = dx.get("deficit_source_url") or GOLDMAN_STRUCTURAL_MEMORY_BASELINE.get("deficit_source_url")
        if goldman_structural_source_url:
            lines.append('  <a href="' + html.escape(str(goldman_structural_source_url), quote=True) + '">이번 변화 근거</a>')
        if token_url:
            lines.append('  <a href="' + html.escape(str(token_url), quote=True) + '">Goldman Sachs 공식 2030 토큰 전망</a>')
        if deficit_url:
            lines.append('  <a href="' + html.escape(str(deficit_url), quote=True) + '">수급 숫자 교차확인</a>')

    if bernstein_changes:
        lines.append("• <b>Bernstein 메모리 가격 사이클 상태 변화</b>")
        for change in bernstein_changes:
            lines.append("  " + html.escape(change))
        if bernstein_state.get("q3_2026_price_band"):
            lines.append("  3Q26 conventional DRAM·NAND: <b>" + html.escape(str(bernstein_state["q3_2026_price_band"])) + "</b> QoQ")
        if bernstein_state.get("q4_2026_price_band"):
            lines.append("  4Q26 conventional DRAM·NAND: <b>" + html.escape(str(bernstein_state["q4_2026_price_band"])) + "</b> QoQ")
        if bernstein_state.get("shortage_through_year"):
            lines.append(f"  공급부족 지속 기준: <b>{int(bernstein_state['shortage_through_year'])}년</b>")
        if bernstein_state.get("normalization_year"):
            lines.append(f"  정상화 기준: <b>{int(bernstein_state['normalization_year'])}년</b>")
        if bernstein_state.get("lta_caps_price_increases"):
            lines.append("  LTA: <b>가격 상승폭 제한</b> 조건 유지")
        lines.append("  ※ 기사 제목이 아니라 위 기준 숫자·연도·LTA 상태가 실제로 바뀔 때만 알림")
        if bernstein_source_url:
            lines.append('  <a href="' + html.escape(bernstein_source_url, quote=True) + '">근거 기사</a>')


    if reclaimed_changes:
        lines.append("• <b>중국 폐휴대폰 회수 메모리칩 거래·조달 대체 신호</b>")
        for change in list(dict.fromkeys(reclaimed_changes)):
            lines.append("  " + html.escape(change))
        lines.append("  단계: 중국 중고폰 해체·칩 거래는 기보도된 업계 현상; 일부 휴대폰 제조사 구매설은 익명 제보로 고객명·구매량·양산 투입 미확인")
        price = reclaimed_state.get("reported_chip_cost_increase_cny")
        subsidy = reclaimed_state.get("reported_shenzhen_oem_subsidy_cny")
        if price is not None:
            lines.append(f"  원가 제보: 일부 메모리칩의 가격 상승폭 최대 <b>{int(price):,}위안</b>/개 · 공식 계약가 아님")
        if subsidy is not None:
            support_status = (
                "시정부 공식자료 확인" if reclaimed_state.get("shenzhen_oem_subsidy_official_confirmed")
                else "시정부 확정 공문 확인 전"
            )
            lines.append(f"  지원설: 선전시 제조사 보조 약 <b>{int(subsidy):,}위안</b> · {support_status}")
        lines.append("  별도 공식정책: 중국의 소비자 대상 스마트폰 구매보조금은 판매가 15%, 최대 500위안이며 제조사 회수칩 지원설과 다름")
        lines.append("  대체 범위: 모바일 LPDDR·UFS/eMMC 회수 부품의 저가·수리 시장; HBM·서버용 DDR5·기업용 SSD 양산품 대체로 보지 않음")
        lines.append("  실패모드: 탈납땜·재포장 수율 저하, 호환성·신뢰성 검증 부족, 위조품, 반품·교환 접수·보증비용")
        lines.append("  다음 확인: 실명 제조사 공식 납품 발표·구매물량·칩당 회수원가·불량률·스마트폰 출하·보조금 원문")
        source_links = (
            ("TechNews 익명 취재", RECLAIMED_MEMORY_BASELINE["source_url"]),
            ("TrendForce News 별도 편집보도", RECLAIMED_MEMORY_BASELINE["secondary_source_url"]),
            ("2026년 3월 선행 보도", RECLAIMED_MEMORY_BASELINE["history_source_url"]),
            ("중국 정부 소비자 보조금 규정", RECLAIMED_MEMORY_BASELINE["government_consumer_policy_url"]),
        )
        if reclaimed_source_url and reclaimed_source_url not in {u for _, u in source_links}:
            lines.append('  <a href="' + html.escape(reclaimed_source_url, quote=True) + '">이번 변동 근거</a>')
        for label, url in source_links:
            lines.append('  <a href="' + html.escape(url, quote=True) + '">' + html.escape(label) + '</a>')


    if foxconn_changes:
        lines.append("• <b>폭스콘 2027 메모리·부품 수급과 서버 출하 전망</b>")
        lines.append("  2027년 메모리·반도체·핵심부품 수요가 공급을 초과할 가능성 · 폭스콘 회장 공식 전망, 확정 부족 물량은 미공개")
        lines.append("  기존→신규: 2026년 전체 강한 성장 목표 유지, 4대 제품군별 전망은 8월 발표 대비 상향")
        lines.append("  AI 서버는 성장 동력. 2027년 AI 랙 높은 두 자릿수 출하 성장·신규 Neocloud 고객 확대는 언론에 전해진 회사 전망")
        lines.append("  단, 2027년 NeoCloud 계약 상대방·확정 주문액 및 물량은 공개 확인 전")
        lines.append("  반대축: 메모리 부족·원가 상승이 PC 출하·마진을 압박하고 증설 가동으로 부족이 완화될 수 있음")
        lines.append("  조기경보: HBM/서버 DDR5/기업용 SSD 가격·확정 납기, 클라우드 서버 주문·가동률, 부품 조달비")
        lines.append('  <a href="' + html.escape(foxconn_state["source_url"], quote=True) + '">폭스콘 2026년 3분기 공식 발표</a>')
    if price_changes:
        lines.append("• <b>TrendForce 기업용 메모리 인상 계획 보도·실제 가격 분화</b>")
        lines.append("  가격 인상: 일부 공급사의 유통망 구두 통지 보도 · 공급사 공식 인상 공문은 미확인")
        lines.append("  2026년 4분기 전망: 기업용 SSD 전분기 대비 +15~20%, PC DRAM +13~18%, 소비자용 SSD +5% 미만")
        lines.append("  2026년 9월 제시된 기업용 SSD +23~28%와 현재 +15~20%는 발표 판본·산정 범위 확인 전 동일 지표로 직접 대체하지 않음")
        lines.append("  원인: HBM·서버 DDR5·기업용 QLC SSD 우선배정, 소형 모듈사 현물조달 비용 증가")
        lines.append("  반대축: PC용 수요 둔화·소비자 SSD 상승폭 제한 · 구두 가격 인상과 계약 체결 구분")
        lines.append("  다음 확인: 공급사 확정 인상공문, 실제 4Q 계약가, 구형 재고·모듈 완제품 판매가, 고객별 구매물량")
        lines.append('  <a href="' + html.escape(price_state["source_url"], quote=True) + '">TrendForce 11/12 기사</a>')

    if rb_changes:
        lines.append("• <b>TrendForce 재생 스마트폰 DRAM 침투율 전망</b>")
        for reason in list(dict.fromkeys(rb_changes)):
            lines.append("  " + html.escape(reason))
        if rb_state.get("share_2026_low_pct") is not None:
            lines.append(
                f"  2026년 <b>{rb_state['share_2026_low_pct']:g}~{rb_state['share_2026_high_pct']:g}%</b>"
                f" → 2027년 <b>{rb_state['share_2027_low_pct']:g}~{rb_state['share_2027_high_pct']:g}%</b>"
                " · 전체 스마트폰 출하 대수 기준, 신규 LPDRAM 비트 수요 점유율 아님"
            )
        lines.append("  주력 규격: LPDDR4X 4GB · 보급형 4G 스마트폰; LPDDR5X 재생 채택 급증으로 오인 금지")
        lines.append("  단계: 시장 전망이며 개별 OEM 공급계약·재생칩 출하량은 확인 전")
        lines.append("  영향·위험: 신품 메모리 원가 압박 완화 vs 품질 편차·불량·수리·보증비용")
        lines.append("  선행지표: 제조사 공식 채택, 스마트폰 대당 메모리 용량, 재생칩 불량률·DRAM 계약가")
        lines.append('  <a href="' + html.escape(rb_state["source_url"], quote=True) + '">TrendForce 원문</a>')

    if essd_region_changes:
        lines.append("• <b>중국과 북미 기업용 SSD 주문 흐름 분화</b>")
        for reason in list(dict.fromkeys(essd_region_changes)):
            lines.append("  " + html.escape(reason))
        lines.append("  중국: AI 서비스 수익화 부진·칩 공급 제약이 구매 보수화로 이어질 위험")
        lines.append("  북미: 클라우드 인프라 투자와 기업용 SSD 주문 강세를 중국과 별도 관찰")
        lines.append("  확정 단계: TrendForce 11/5 연구 공개 요약은 중국 조달 보수화 전망 · 실제 취소 계약금액·물량 미확인")
        if essd_region_state.get("press_report_fact_key"):
            lines.append("  11/12 보도: 중국 고객사와 협의 중이던 eSSD 주문 규모 일부 축소, 삼성전자·SK하이닉스의 미국 고객 추가 배정")
            lines.append("  근거 단계: 지디넷 보도·공개 색인 교차확인. 두 공급사와 중국 고객의 확정 변경 계약·수량·금액은 미확인")
            lines.append("  반대축: 북미 클라우드 고객의 추가 주문으로 흡수될 수 있으며, 중국발 주문 축소를 글로벌 SSD 전체 수요 붕괴로 해석하지 않음")
            lines.append('  <a href="' + html.escape(CHINA_ESSD_20261112_REPORT_URL, quote=True) + '">11/12 지디넷 보도 원문 주소</a>')
        lines.append("  공급사: 삼성전자·SK하이닉스/Solidigm의 지역별 주문·가격·매출 구성 확인 필요")
        lines.append("  조기경보: 중국 실제 발주·GPU 공급, 북미 추가 주문, NAND 현물가·재고·eSSD 평균판매단가")
        if essd_region_state.get("source_url"):
            lines.append('  <a href="' + html.escape(essd_region_state["source_url"], quote=True) + '">TrendForce 연구 공개 요약</a>')

    if divergence_changes:
        lines.append("• <b>NAND 소비자↔기업용 eSSD 양극화 변화</b>")
        for change in list(dict.fromkeys(divergence_changes)):
            lines.append("  " + html.escape(change))
        lines.append(
            "  현재 구조: 기업용 SSD "
            + html.escape(str(divergence_state.get("enterprise_direction") or "미확인"))
            + " / 소비자 SSD·UFS "
            + html.escape(str(divergence_state.get("consumer_direction") or "미확인"))
        )
        if divergence_state.get("enterprise_ssd_q4_min_pct") is not None:
            lines.append(
                f"  기업용 SSD 4Q26 계약가: <b>+{float(divergence_state['enterprise_ssd_q4_min_pct']):.0f}~{float(divergence_state['enterprise_ssd_q4_max_pct']):.0f}% QoQ</b>"
            )
        if divergence_state.get("overall_nand_q4_min_pct") is not None:
            lines.append(
                f"  전체 NAND 4Q26 계약가: <b>+{float(divergence_state['overall_nand_q4_min_pct']):.0f}~{float(divergence_state['overall_nand_q4_max_pct']):.0f}% QoQ</b>"
            )
        if divergence_state.get("essd_bit_demand_yoy_min_pct") is not None:
            lines.append(
                f"  eSSD 비트 수요: 2026년 <b>전년 대비 +{float(divergence_state['essd_bit_demand_yoy_min_pct']):.0f}% 이상</b> · TrendForce 공식"
            )
        if divergence_state.get("incremental_supply_mostly_committed"):
            lines.append("  공급 잠금: <b>추가 공급 물량 대부분 이미 계약</b> → 공개시장 잔여 물량 제한")
        if divergence_state.get("kv_cache_qlc"):
            lines.append("  구조: Agentic AI·KV 캐시 오프로딩→QLC 기업용 SSD 수요 연결 유지")
        if divergence_state.get("qlc_capacity_expansion"):
            lines.append("  공급 대응: 공급사들이 QLC 생산능력·고용량 제품을 확대하고 PCIe 6.0 채택도 진행")
        if divergence_state.get("new_nand_capacity_start_year") is not None:
            lines.append(
                f"  증설 시간표: TrendForce 공개 리서치상 신규 NAND 생산능력은 <b>{int(divergence_state['new_nand_capacity_start_year'])}~{int(divergence_state.get('new_nand_capacity_end_year') or divergence_state['new_nand_capacity_start_year'])}년</b> 구간"
            )
        if divergence_state.get("trendforce_nand_easing_year") is not None:
            lines.append(
                f"  역풍·반대축: TrendForce는 전체 NAND 수급이 <b>{html.escape(str(divergence_state.get('trendforce_nand_easing_half') or ''))}{int(divergence_state['trendforce_nand_easing_year'])}</b>부터 완화될 가능성을 제시"
            )
        if divergence_state.get("secondary_industry_new_fab_earliest_year") is not None:
            lines.append(
                f"  기사 업계발언: 신규 공장 실제 가동은 빠르면 <b>{int(divergence_state['secondary_industry_new_fab_earliest_year'])}년</b>이라는 견해 · TrendForce 공식 가이던스가 아닌 업계 관계자 발언"
            )
        if divergence_source_url:
            lines.append('  <a href="' + html.escape(divergence_source_url, quote=True) + '">TrendForce 4Q26 공식자료</a>')
        cap_url = divergence_state.get("capacity_source_url") or NAND_DIVERGENCE_BASELINE.get("capacity_source_url")
        ease_url = divergence_state.get("easing_source_url") or NAND_DIVERGENCE_BASELINE.get("easing_source_url")
        secondary_url = (
            divergence_state.get("secondary_fab_timeline_source_url")
            or NAND_DIVERGENCE_BASELINE.get("secondary_fab_timeline_source_url")
        )
        if cap_url:
            lines.append('  <a href="' + html.escape(str(cap_url), quote=True) + '">NAND 신규 생산능력 2027~2028</a>')
        if ease_url:
            lines.append('  <a href="' + html.escape(str(ease_url), quote=True) + '">2H27 수급 완화 반대축</a>')
        if secondary_url:
            lines.append('  <a href="' + html.escape(str(secondary_url), quote=True) + '">뉴시스 업계 관계자 발언</a>')

    if russian_changes:
        lines.append("• <b>러시아 삼성전자·SK하이닉스 서버·eSSD 병행수입 규제</b>")
        for change in list(dict.fromkeys(russian_changes)):
            lines.append("  " + html.escape(change))
        stage = russian_state.get("stage")
        stage_ko = {
            "working_group_discussion": "정부 실무그룹 논의·공식 변경 미확인",
            "official_amendment": "정부 공식 개정 발표·발효일 별도 확인",
            "effective": "정부 발표상 개정 효력 발생",
        }.get(stage, "확인 전")
        lines.append("  현재 단계: <b>" + stage_ko + "</b>")
        lines.append(
            "  규제 범위: 2025-09-26 러 산업통상부 명령 №4769; 2026-05-27 서버·저장장치 관련 규정 적용."
            " 서버 통관품목 8471 49 000 0, 저장장치 8471 70; 개별 DRAM·NAND·HBM 칩은 별도 코드"
        )
        lines.append(
            "  경제적 의미: 서버·기업용 SSD 조달 경로가 열릴 수 있지만, 제3국 수입은"
            " 한국 기업의 직접 신규 공급계약·양산매출을 뜻하지 않음"
        )
        lines.append("  별도 제약: 미국 수출통제·금융결제·유통망 재고·원산지와 보험·재수출 규정 확인 필요")
        lines.append(
            "  먼저 확인: 러 산업통상부 개정 고시·품목코드·발효일, 실제 통관/조달계약과"
            " 삼성전자·SK하이닉스 공식 판매 여부"
        )
        for label, url in (
            ("러시아 실무그룹 논의 보도", RUSSIA_MEMORY_IMPORT_BASELINE["news_url"]),
            ("산업통상부 기존 규제 설명", RUSSIA_MEMORY_IMPORT_BASELINE["ministry_url"]),
            ("명령 №4769 규정 원문 재현", RUSSIA_MEMORY_IMPORT_BASELINE["legal_reference_url"]),
        ):
            lines.append('  <a href="' + html.escape(url, quote=True) + '">' + label + '</a>')
        if russian_state.get("official_source_url"):
            url = str(russian_state["official_source_url"])
            lines.append('  <a href="' + html.escape(url, quote=True) + '">신규 정부 공식 원문</a>')

    if china_cycle_changes:
        lines.append("• <b>중국 DRAM·HBM 경쟁과 ARK 메모리 사이클 역풍</b>")
        for change in list(dict.fromkeys(china_cycle_changes)):
            lines.append("  " + html.escape(change))
        lines.append(
            "  Cathie Wood 10/13 홍콩 발언: ARK는 전통 메모리 제조사 투자 회피 입장. "
            "<b>10/13 실제 보유주식 매도 여부는 검증되지 않음</b> · AI 생산성 전망은 긍정적"
        )
        lines.append(
            "  CXMT 실제 양산: <b>G5 공정 LPDDR5X</b>는 9/20 공식 확인. "
            "<b>4F² 서버 DDR5 RDIMM</b>은 연말 출시 목표로, 현재 양산·고객 승인 공식 미확인"
        )
        lines.append(
            "  CXMT HBM3: 연구·검증 단계. 고객 승인·양산·HBM 매출 확인 전 기존 3사와 직접 동급으로 계산 금지"
        )
        lines.append(
            "  근거 구분: 애플 단가 인하 거절은 8월 5일 보도의 재인용. 대만 서버 업체 DDR5 거절은"
            " 10월 25일 Wccftech 단일 정보원 보도이고 ifeng는 재인용."
            " 상대방 실명·계약금액·정부 지시 여부는 공식 미확인"
        )
        a = china_cycle_state.get("cxmt_now_wafer_per_month_industry_est")
        b = china_cycle_state.get("cxmt_2027_wafer_per_month_industry_est")
        if a and b:
            lines.append(
                f"  월간 DRAM 웨이퍼 업계 추정: <b>{int(a):,}장→{int(b):,}장</b>"
                f"({(float(b)/float(a)-1)*100:+.1f}%) · CXMT 공식 생산실적 아님"
            )
        lines.append(
            "  반대축: 2027 DRAM 공급부족과 중국 현지 AI 수요에 따른 신규 생산량 흡수 가능성. "
            "HBM이 이미 공급과잉이라는 증거는 아님"
        )
        lines.append(
            "  조기경보: 4F² 서버 RDIMM 실제 출하·고객 검증, HBM3 양산 수율·고온 검사, "
            "웨이퍼 가동량, 범용 DRAM 계약가 하락·재고 증가와 2027 수급균형 수정"
        )
        for label, url in (
            ("CXMT G5 공식 양산", CHINA_DRAM_CYCLE_BASELINE["cxmt_g5_official_url"]),
            ("CXMT 4F² 계획", CHINA_DRAM_CYCLE_BASELINE["cxmt_4f2_report_url"]),
            ("중국 증설 추정", CHINA_DRAM_CYCLE_BASELINE["cxmt_capacity_report_url"]),
            ("ARK 홍콩 발언", china_cycle_source or CHINA_DRAM_CYCLE_BASELINE["ark_quote_url"]),
        ):
            lines.append('  <a href="' + html.escape(url, quote=True) + '">' + label + '</a>')

    if pc_notebook_changes:
        lines.append("• <b>PC·노트북 수요 역풍: CPU·DRAM·SSD 비용과 출하 전망</b>")
        for change in list(dict.fromkeys(pc_notebook_changes)):
            lines.append("  " + html.escape(change))
        if pc_notebook_state.get("notebook_2026_shipment_yoy_pct") is not None:
            lines.append(
                f"  2026년 글로벌 노트북 출하 전망: 전년 대비 <b>{float(pc_notebook_state['notebook_2026_shipment_yoy_pct']):+.1f}%</b>"
                " · 9월 4일 TrendForce 공식 전망, 실제 출하 확정치 아님"
            )
        if pc_notebook_state.get("notebook_2027_shipments_yoy_pct") is None:
            lines.append(
                "  2027년 공식 전망: 노트북 출하 <b>한 자릿수 초반 감소</b> · "
                "소비자 가격 인상이 커지면 <b>한 자릿수 후반 감소</b> 위험"
            )
        else:
            lines.append(
                f"  최신 2027년 출하 전망: 전년 대비 <b>{float(pc_notebook_state['notebook_2027_shipments_yoy_pct']):+.1f}%</b>"
                " · 10월 8일의 범주형 전망(기본 한 자릿수 초반 감소, 악화 시 후반 감소)을 수정하는 신규 공식 수치"
            )
        if pc_notebook_state.get("cpu_dram_ssd_bom_share_q3_2026_pct") is not None:
            lines.append(
                "  제조원가 비중: 기준 판매가격 900달러급 노트북의 CPU·DRAM·SSD가 "
                f"2025년 1분기 <b>{float(pc_notebook_state.get('cpu_dram_ssd_bom_share_q1_2025_pct') or 0):.0f}%</b>→"
                f"2026년 3분기 <b>{float(pc_notebook_state['cpu_dram_ssd_bom_share_q3_2026_pct']):.0f}%</b>"
                " · 판매가격 대비 비중이 아닌 부품 제조원가 내 비중"
            )
        cpu_status = (
            "현재 공급 재긴축 신호" if pc_notebook_state.get("cpu_supply_status") == "tightening"
            else "2026년 2분기 이후 공급 개선"
        )
        pc_dram_status = (
            "최근 공급 완화 신호" if pc_notebook_state.get("pc_dram_supply_status") == "easing"
            else "PC용 DRAM 공급 제약"
        )
        lines.append(
            "  공급 구분: CPU " + cpu_status + " · " + pc_dram_status
            + " · CPU 가격 상승과 CPU 공급 부족은 별개"
        )
        lines.append(
            "  인과: 서버용 DRAM·HBM 생산 우선→PC용 메모리 조달 압박→저가 재고 소진→"
            "완제품 가격 인상 또는 제조사 이익률 하락→구매·교체 연기→출하 전망 악화"
        )
        lines.append(
            "  조기경보: 2027 출하 전망 재하향, CPU·DRAM·SSD 계약가격, PC 제조사 저가 재고·"
            "제품 사양 축소, 실제 판매가격·재고일수 동시 확인"
        )
        lines.append(
            "  실패 경로·반대축: 가격 전가가 예상보다 작거나 NAND 공급이 2027년 하반기 풀리면 "
            "수요 감소폭이 줄 수 있음. PC 수요 감소가 메모리 공급사 서버용 수익 개선을 곧바로 뜻하지 않음"
        )
        pc_url = pc_notebook_source_url or pc_notebook_state.get("source_url") or PC_NOTEBOOK_DEMAND_BASELINE["source_url"]
        prior_url = PC_NOTEBOOK_DEMAND_BASELINE["prior_source_url"]
        lines.append(
            '  <a href="' + html.escape(str(pc_url), quote=True) + '">TrendForce 2027 전망 원문</a>'
        )
        lines.append(
            '  <a href="' + html.escape(str(prior_url), quote=True) + '">TrendForce 2026 전망·원가 비교</a>'
        )

    emitted = 0
    for prepared in prepared_items:
        item = prepared["item"]
        label = prepared["label"]
        raw_title = prepared["raw_title"]
        title = prepared["title"]
        detail_blob = prepared["detail_blob"]
        price_details = prepared["price_details"]
        signal_details = prepared["signal_details"]
        pub = item.get("published_kst")
        date_text = ""
        if pub:
            try:
                date_text = dt.datetime.fromisoformat(pub).strftime("%m/%d %H:%M")
            except Exception:
                pass
        safe_title = html.escape(title)
        safe_link = html.escape(item["link"], quote=True)
        lines.append(f"• <b>{label}</b> | {safe_title}")
        if price_details:
            for detail in price_details:
                prefix = "가격: " if not detail.startswith("가격 유형:") else ""
                lines.append("  " + prefix + html.escape(detail))
        for detail in signal_details:
            lines.append("  " + html.escape(detail))
        lines.append("  " + html.escape(_meaning_line(raw_title, detail_blob)))
        if item.get("source") == "TrendForce Research":
            lines.append("  검증: TrendForce 공식 리서치 공개 페이지 · 유료표 내부 숫자는 공개 확인 전 확정값으로 쓰지 않음")
        else:
            lines.append("  검증: " + html.escape(str(item.get("source") or "출처 미표시")) + " 보도 · 동일 내용의 숫자/기간 변화만 상태값으로 추적")
        if date_text:
            lines.append(f"  {date_text} · <a href=\"{safe_link}\">원문</a>")
        else:
            lines.append(f"  <a href=\"{safe_link}\">원문</a>")
        emitted += 1

    # If all generic paid-price sheets were filtered, do not send an empty shell.
    if emitted == 0 and not market_changes and not bernstein_changes and not korea_earnings_changes and not micron_supply_changes and not dgx_spark_changes and not goldman_structural_changes and not ymtc_nand_changes and not trend_4q26_changes and not trend_3q4q_changes and not divergence_changes and not pc_notebook_changes and not china_cycle_changes and not reclaimed_changes and not rb_changes and not essd_region_changes and not foxconn_changes and not price_changes and not russian_changes and not legacy_changes and not semia_change and not semia_nvidia_due and not capex_mix_due:
        if ALERT_PATH.exists():
            ALERT_PATH.unlink()
        return

    if legacy_changes:
        has_other_content = bool(market_changes or bernstein_changes or korea_earnings_changes or micron_supply_changes or dgx_spark_changes or goldman_structural_changes or ymtc_nand_changes or divergence_changes or china_cycle_changes or reclaimed_changes or prepared_items)
        if has_other_content:
            lines.append("<<<TELEGRAM_MESSAGE_BREAK>>>")
        else:
            lines = []
        lines.append("<b>[구세대 DRAM EOL·배정 변화]</b>")
        for change in list(dict.fromkeys(legacy_changes)):
            lines.append("• " + html.escape(change))
        if legacy_state.get("samsung_lp4x_support_end_year"):
            lines.append(f"• 삼성 LPDDR4X 지원 종료 기준: <b>{int(legacy_state['samsung_lp4x_support_end_year'])}년</b>")
        if legacy_state.get("skhynix_lp4_eol_year"):
            lines.append(f"• SK하이닉스 LPDDR4 생산종료 기준: <b>{int(legacy_state['skhynix_lp4_eol_year'])}년</b>")
        if legacy_state.get("second_tier_fulfillment_pct") is not None:
            lines.append(f"• 2군 메모리 공급 이행률: <b>{float(legacy_state['second_tier_fulfillment_pct']):.0f}%</b>")
        if legacy_state.get("ddr4_expansion_vendors"):
            lines.append("• DDR4 증설 확인 공급사: <b>" + html.escape(str(legacy_state["ddr4_expansion_vendors"])) + "</b>")
        lines.append("• 검증 원칙: 공식자료 또는 Reuters·Bloomberg·TrendForce·DIGITIMES·Citi·J.P.Morgan급 신뢰자료만 상태값으로 승격")
        if legacy_source_url:
            lines.append('• <a href="' + html.escape(legacy_source_url, quote=True) + '">근거 원문</a>')

    if capex_mix_due:
        _semia_capex_mix_regression()
        from fx_api import daily_krw
        q = daily_krw()
        if total_visible == 1:
            lines = []
        else:
            lines.append("<<<TELEGRAM_MESSAGE_BREAK>>>")
        lines.extend(_semia_capex_mix_alert(float(q.rate)))
    if semia_nvidia_due:
        from fx_api import daily_krw
        q = daily_krw()
        if total_visible == int(semia_change) + int(semia_nvidia_due):
            lines = []  # No empty generic header before the only meaningful alert.
        else:
            lines.append("<<<TELEGRAM_MESSAGE_BREAK>>>")
        lines.extend(_semia_nvidia_details_lines(float(q.rate)))
    if semia_change:
        from fx_api import daily_krw
        quote = daily_krw()
        if total_visible == int(semia_change) and not semia_nvidia_due:
            lines = []
        else:
            lines.append("<<<TELEGRAM_MESSAGE_BREAK>>>")
        lines.extend(_semia_revision_alert(float(quote.rate), bool(semia_probe.get('verified'))))
    lines.append("※ 메모리 공급·가격·고객 승인 등 실질 변화만 재알림하며, 투자자 발언과 실제 매매를 구별함")
    ALERT_PATH.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")




# China NAND / SK hynix–Solidigm competition remedy, November 2026.
# Separate verified TrendForce forecast from the 2021 merger condition and
# never equate the China PCIe/SATA enterprise SSD cap with wafer spot prices.
NAND_2Q27_REVISION_ID = "trendforce-20261117-nand-2q27-china-cssd-regulatory-context-v1"
NAND_2Q27_REPORT_URLS = (
    "https://www.trendforce.com/research/download/RP261116WI",
    "https://www.trendforce.com/research/category/Semiconductors/NAND%20Flash?page=1",
    "https://www.trendforce.com.tw/research/download/RP261116KS",
)
NAND_2Q27_REPORT = NAND_2Q27_REPORT_URLS[0]
NAND_2Q27_NEWS = (
    "https://www.trendforce.com/news/2026/11/17/"
    "news-nand-spot-prices-reverse-course-sliding-20-in-2-weeks-amid-weak-consumer-demand-ymtc-competition/"
)
NAND_Q4_26_ESSD_REPORT = "https://www.trendforce.com/research/download/RP261030MH"
NAND_SAMR_2021_DECISION = (
    "https://www.samr.gov.cn/fldes/tzgg/ftj/art/2023/"
    "art_f03608bf1b8042b78705f412e3948588.html"
)
NAND_SK_KRX_RISK = (
    "https://kind.krx.co.kr/external/2026/06/24/"
    "001006/20260624002216/10001.htm"
)


def _nand_reversal_primary_words(raw: str) -> bool:
    """True only for the 2026-11-17 issuer forecast, not a new article index."""
    s = _clean(raw).lower()
    en = all(key in s for key in (
        "enterprise ssd", "2q27", "chinese csp", "north american",
    )) and any(key in s for key in (
        "fully offset", "offset north american", "offset the extra demand",
    ))
    zh = all(key in s for key in (
        "enterprise ssd", "北美", "中系",
    )) and any(key in s for key in (
        "2027年第二季", "2027年第二季度", "2q27",
    )) and any(key in s for key in ("抵銷", "抵销", "砍單", "砍单"))
    return bool(en or zh)


def _nand_short_original(url: str) -> str:
    """Bounded direct original-source access, not a scraped or user quote."""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host not in (
        "www.trendforce.com", "www.trendforce.com.tw",
        "www.trendforce.cn",
    ):
        raise ValueError("NAND model source must be an allowed publisher domain")
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0",
        "Accept": "text/html,application/xhtml+xml",
    })
    with urllib.request.urlopen(request, timeout=11) as response:
        return response.read(1500000).decode("utf-8", errors="replace")


def _nand_live_publisher_report() -> str:
    """Return an original publisher URL only after confirming the specific delta."""
    for url in NAND_2Q27_REPORT_URLS:
        try:
            if _nand_reversal_primary_words(_nand_short_original(url)):
                return url
        except Exception as exc:
            print(f"nand_trendforce_source_check_unavailable={type(exc).__name__}")
    return ""


def _nand_china_reversal_text(publisher_url: str) -> str:
    """Source-graded market revision, legal commitments, and unverified causal link."""
    lines = [
        "<b>[NAND 2027 가격 반전 조기화·중국 SSD 규제 선행경보]</b>",
        "<b>■ 11월 17일 TrendForce 신규 전망 — 확정 발주 취소·현재 계약가격 아님</b>",
        "• 전체 NAND 계약가격 하락 시작: 기존 <b>2027년 3분기 예상"
        " → 신규 2027년 2분기 예상</b>(1개 분기 앞당김)."
        " 2027년 하반기 하락폭 확대 가능성.",
        "• 중국 클라우드사업자(CSP)의 2027년 기업용 SSD 구매계획이 GPU 확보 부족·"
        "재고 과다·AI 수익화 지연으로 대폭 축소되어, 북미 CSP의 추가 수요를"
        " 상쇄한다는 TrendForce 분석. 고객별 확정 취소 계약 수량은 미공개.",
        "• 공급: YMTC는 확장 계획을 소폭 낮췄으나 다른 제조사는 공정 전환·"
        "QLC(셀당 4비트) 채택을 늘려, 신규 비트 공급 증가율이 수요 증가율을 초과할 수 있음.",
        "• 상품·기간 구분: 2026년 4분기 기업용 SSD 계약가 <b>전분기 대비 +15~20%</b>는"
        " 10월 30일 당시 전망; 새 2027년 2분기 하락 전망은 <b>전체 NAND</b> 기준.",
        "• 단기 현물: 11월 17일 TrendForce 뉴스는 범용 NAND 현물이 2주 약 20%"
        " 하락했다고 보도. 이는 제품별·기간별 변화로 NAND 전 제품 동일 하락률 아님.",
        "",
        "<b>■ 중국 SAMR 기업결합 조건 — 세계 낸드 현물가격 제한과 다름</b>",
        "• SAMR 2021년 12월 22일 승인: 중국 내 <b>PCIe/SATA 기업용 SSD</b>"
        " 거래조건이 동등할 때 발효 전 24개월 평균가격을 넘지 못하게 제한.",
        "• 6가지 약속: 중국 판매가격 제한, 발효 후 5년 생산 확대,"
        " 중국시장 지속 공급, 배타구매·끼워팔기 금지, 제3 경쟁자 시장진입 지원,"
        " 경쟁사 간 가격·생산량·판매량 담합 금지.",
        "• 2026년 12월 22일경 이후 <b>해제 신청 가능</b>. 자동 소멸 아님;"
        " 중국 당국이 승인해야 해제. 해제 신청·승인·불승인·연장 여부는"
        " 각각 공식 문서로 확인하기 전까지 미확정.",
        "• SK하이닉스는 2026년 6월 거래소 공시에서 중국 판매가격 인상 제한,"
        " 면제 불승인·추가조건의 사업 위험을 기재.",
        "• <b>인과 판단</b>: 중국 기업용 SSD 가격·생산·공급 규제가"
        " 범용 NAND 웨이퍼 현물가 20% 급락을 직접 유발했다는 증거는 없음."
        " 규제 관련 중국 고객 믹스·수익성은 별도 추적.",
        "• 제3 경쟁자 지원 대상이 YMTC로 공식 특정된 것은 아님.",
        "",
        "<b>■ 다음 확인 지표</b>",
        "• 중국/북미 기업용 SSD 실제 주문량·재고·GPU 공급·용량당 ASP·"
        " 전체 NAND 계약가격 2027년 1~3분기 수정.",
        "• 중국 SAMR 해제 신청·실제 결정 문서, SK하이닉스/솔리다임 공시,"
        " 다롄 낸드 생산·판매 방향, 한국 업체의 중국 매출·이익률.",
        f'• <a href="{html.escape(publisher_url, quote=True)}">TrendForce 11/17 원문 연구 요약</a>'
        f' · <a href="{NAND_Q4_26_ESSD_REPORT}">TrendForce 10/30 기업용 SSD 전망</a>',
        f'• <a href="{NAND_SAMR_2021_DECISION}">중국 SAMR 승인 결정문</a>'
        f' · <a href="{NAND_SK_KRX_RISK}">SK하이닉스 거래소 공시 위험요인</a>',
    ]
    return "\n".join(lines) + "\n"


def _stage_nand_verified_reversal(source_errors: list[str],
                                  now: dt.datetime | None = None) -> bool:
    """ACK-only delivery event. Source issues never advance other memory axes."""
    now = now or dt.datetime.now(KST)
    if not dt.date(2026, 11, 17) <= now.date() <= dt.date(2026, 12, 20):
        return False
    prior = load_state()
    existing = dict(prior.get("nand_2027_reversal_samr") or {})
    if existing.get("fact_key") == NAND_2Q27_REVISION_ID:
        return False
    original = _nand_live_publisher_report()
    if not original:
        print("nand_2q27_publisher_source_unverified=true; release_held")
        return False
    text = _nand_china_reversal_text(original)
    required = (
        "<b>[NAND 2027 가격 반전 조기화·중국 SSD 규제 선행경보]</b>",
        "2027년 2분기", "2027년 3분기", "PCIe/SATA", "2026년 12월", "자동 소멸 아님",
    )
    if any(item not in text for item in required):
        raise RuntimeError("NAND revised-forecast/legal-stage output validation failed")
    # When RSS is incomplete, do not silently mark ANY scraped story as seen.
    if source_errors:
        pending = dict(prior)
        prior_alert = ""
    else:
        pending = json.loads(PENDING_PATH.read_text(encoding="utf-8")) if PENDING_PATH.exists() else dict(prior)
        prior_alert = ALERT_PATH.read_text(encoding="utf-8").strip() if ALERT_PATH.exists() else ""
    record = {
        "fact_key": NAND_2Q27_REVISION_ID,
        "research_published": "2026-11-17",
        "old_contract_price_fall_quarter": "2027-Q3",
        "new_contract_price_fall_quarter": "2027-Q2",
        "forecast_scope": "overall_nand_contract_not_enterprise_q4_2026",
        "china_csp_cut_offsets_north_american_growth": True,
        "china_csp_cancelled_signed_contracts_confirmed": False,
        "publisher_source": original,
        "china_samr_decision_source": NAND_SAMR_2021_DECISION,
        "china_samr_decision_effective": "2021-12-22",
        "china_samr_review_earliest_date": "2026-12-22",
        "china_samr_price_rule_scope": "China PCIe/SATA enterprise SSD, not NAND wafer spot",
        "china_samr_restriction_revocation_status": "not_officially_confirmed",
        "source_grade": "2026-11-17 TrendForce publisher public summary + 2021 SAMR original legal source",
    }
    pending["nand_2027_reversal_samr"] = record
    pending["updated_at_kst"] = now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"] = "Other source failures; unrelated RSS candidates not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(
        json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    ALERT_PATH.write_text(
        (prior_alert + "\n<<<TELEGRAM_MESSAGE_BREAK>>>\n" if prior_alert else "") + text,
        encoding="utf-8",
    )
    if STATUS_PATH.exists():
        with STATUS_PATH.open("a", encoding="utf-8") as f:
            f.write("- TrendForce 2027-Q3→Q2 NAND 가격 전망 새 하향 경보: 발송 대기\n")
    return True



# 2026-11-19 public TrendForce press release: NEW versus 11/17 paid-research
# summary. The market-wide 1Q27 reversal is NOT the 2Q27 all-product reversal.
NAND_NOV19_PRESS_EVENT_ID = "trendforce-nand-20261119-overall-1q27-all-products-2q27-v1"
NAND_NOV19_PRIMARY_URLS = (
    "https://www.trendforce.com/presscenter/news/20261119-13314.html",
    "https://www.trendforce.com.tw/presscenter/news/20261119-13313.html",
)


def _nand_nov19_primary_verifiable(raw: str) -> bool:
    """Require date-specific prices, capex AND supply in the publisher body."""
    s = _clean(raw).lower().replace(",", "").replace("–", "-").replace("—", "-").replace("～", "-")
    if "2027" not in s or "nand flash" not in s:
        return False
    numeric = all(re.search(pattern, s) for pattern in (
        r"0\s*-\s*5\s*%",
        r"8\s*-\s*13\s*%",
        r"25\s*-\s*30\s*%",
        r"26[.]7\s*%",
    ))
    if not numeric:
        return False
    english = all(x in s for x in (
        "first quarter", "second quarter", "contract prices",
        "chinese csps", "29.9 billion",
    ))
    traditional = all(x in s for x in (
        "第一季", "第二季", "合約", "299億美元",
    ))
    return english or traditional


def _nand_nov19_live_publisher() -> str:
    """Only direct TrendForce publisher pages may promote this forecast."""
    for url in NAND_NOV19_PRIMARY_URLS:
        try:
            if _nand_nov19_primary_verifiable(_nand_short_original(url)):
                return url
        except Exception as exc:
            print(f"nand_nov19_publisher_url_unavailable={type(exc).__name__}")
    return ""


def _is_nand_nov19_press_story(item: dict) -> bool:
    """Route official and syndicated reprints into one typed event, not news spam."""
    link = str(item.get("link") or "")
    title = _clean(item.get("title") or "").lower()
    source = _clean(item.get("source") or "").lower()
    return (
        "20261119-13314" in link or "20261119-13313" in link
        or (
            "nand flash prices set to decline in 2027" in title
            and "chinese csp" in title
            and "trendforce" in (title + source)
        )
    )


def _nand_nov19_alert(primary_url: str) -> str:
    """Single concise correction to prior 2Q27 date, without recurring SAMR alert."""
    lines = [
        "<b>[NAND 가격 전망 11/19 공식 상향 위험 경보 — 하락 시작 앞당김]</b>",
        "■ <b>새 공식 발표: 전 세계 NAND 계약가격 예상 하락 시작 2027년 2분기 → 1분기</b>",
        "• 기존 11월 17일 TrendForce 연구 요약은 2Q27 하락 시작을 제시했지만, "
        "11월 19일 공식 보도자료는 전체 NAND 계약가격이 <b>1Q27 전분기 대비 0~5% 하락</b>"
        "할 것으로 전망을 구체화했습니다.",
        "• <b>2Q27부터는 모든 NAND 제품군이 하락 국면</b>에 진입할 전망입니다."
        " '1Q 전체 평균 하락'과 '2Q 전 품목 하락'은 서로 다른 기준이며 모순이 아닙니다.",
        "• <b>2026년 4분기 전체 NAND 계약가격은 하락이 아닌 상승률 둔화</b>: "
        "기존 9월 말 기준 +15~20% 전망 → 11월 19일 +8~13% 전망(전분기 대비)."
        " 해당 분기 실제 계약 체결가와 구분.",
        "• <b>단기 현물은 최근 20% 이상 하락</b>했지만, 개별 웨이퍼 현물가를"
        " 전 세계 기업용 SSD 계약가로 혼동하지 않습니다.",
        "• 중국 CSP(클라우드 서비스 기업)들의 2027년 기업용 SSD 주문 축소가"
        " 북미 CSP 증가분을 초과하고, 소비자 PC·스마트폰 수요 둔화와"
        " 저장용량 축소까지 겹친다는 기관 전망입니다. 확정 계약 취소 수량은 미공개.",
        "• <b>2027년 세계 NAND 업계 설비투자 +26.7%, 299억달러</b>"
        " 전망과 공급 비트 증가율 <b>전년 대비 +25~30%</b>가"
        " 수요 감소와 동시에 발생해 공급과잉 위험이 커졌습니다.",
        "• 2026년 4분기부터 이미 전체 NAND 계약가격이 하락했다는 뜻은 아닙니다."
        " 2027년 1분기 전체 가격 하락, 2분기 전 품목 확산을 구분합니다.",
        "• 기존 중국 SAMR 기업결합 조건의 해제 신청·승인 여부는"
        " 이번 TrendForce 시장 전망과 별개이며 새로운 공식 결정은 확인하지 않았습니다.",
        "• 다음 선행지표: 중국 CSP 재고·해외 GPU 조달 규제, 북미 실제 발주,"
        " SSD 용량당 평균판매단가, 제조사 QLC·고단 적층 생산능력 및"
        " 2027년 1~2분기 계약가격 재수정, 미국 데이터센터 승인·전원 인가.",
        f'• <a href="{html.escape(primary_url, quote=True)}">TrendForce 11월 19일 발표 원문</a>'
        f' · <a href="{NAND_2Q27_REPORT}">11월 17일 이전 전망</a>',
    ]
    return "\n".join(lines) + "\n"


def _stage_nand_nov19_press_update(source_errors: list[str],
                                   now: dt.datetime | None = None) -> bool:
    """Source-confirmed event is staged; only Telegram ACK commits its key."""
    now = now or dt.datetime.now(KST)
    if not dt.date(2026, 11, 19) <= now.date() <= dt.date(2026, 12, 19):
        return False
    previous = load_state()
    prev_nand = dict(previous.get("nand_2027_reversal_samr") or {})
    if prev_nand.get("press_20261119_event_id") == NAND_NOV19_PRESS_EVENT_ID:
        return False
    primary = _nand_nov19_live_publisher()
    if not primary:
        print("nand_nov19_new_press_primary_unverified=true; do_not_advance_state")
        return False
    message = _nand_nov19_alert(primary)
    required = ("2027년 2분기 → 1분기", "0~5% 하락",
                "2Q27부터", "+8~13%", "299억달러", "25~30%")
    if any(key not in message for key in required):
        raise RuntimeError("November 19 NAND alert lost required facts; refuse checkpoint")
    if source_errors:
        pending = dict(previous)
        existing_alert = ""
    else:
        pending = (json.loads(PENDING_PATH.read_text(encoding="utf-8"))
                   if PENDING_PATH.exists() else dict(previous))
        existing_alert = (ALERT_PATH.read_text(encoding="utf-8").strip()
                          if ALERT_PATH.exists() else "")
    next_nand = dict(pending.get("nand_2027_reversal_samr") or prev_nand)
    if next_nand.get("press_20261119_event_id") == NAND_NOV19_PRESS_EVENT_ID:
        return False
    # Keep the 11/17 Q3→Q2 event key as its historical fact; layer new update.
    next_nand["research_forecast_20261117_previous"] = "2027-Q3"
    next_nand["research_forecast_20261117_revised"] = "2027-Q2"
    next_nand["old_contract_price_fall_quarter"] = "2027-Q2"
    next_nand["new_contract_price_fall_quarter"] = "2027-Q1"
    next_nand["all_nand_categories_price_decline_quarter"] = "2027-Q2"
    next_nand["press_20261119_event_id"] = NAND_NOV19_PRESS_EVENT_ID
    next_nand["press_20261119_date"] = "2026-11-19"
    next_nand["press_20261119_primary_source"] = primary
    next_nand["contract_price_2027q1_qoq_pct"] = [-5.0, 0.0]
    next_nand["contract_price_2026q4_qoq_forecast_pct"] = [8.0, 13.0]
    next_nand["nand_capex_2027_usd_b"] = 29.9
    next_nand["nand_capex_2027_yoy_pct"] = 26.7
    next_nand["nand_bit_supply_2027_yoy_pct"] = [25.0, 30.0]
    next_nand["spot_price_correction_reported_gt_pct"] = 20.0
    next_nand["customer_signed_order_cancellations_unverified"] = True
    next_nand["source_grade"] = "TrendForce 2026-11-19 direct press release"
    pending["nand_2027_reversal_samr"] = next_nand
    pending["updated_at_kst"] = now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"] = (
            "NAND primary only; RSS collection errors not acknowledged")
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(
        json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ALERT_PATH.write_text(
        (existing_alert + "\n<<<TELEGRAM_MESSAGE_BREAK>>>\n" if existing_alert else "")
        + message, encoding="utf-8")
    if STATUS_PATH.exists():
        with STATUS_PATH.open("a", encoding="utf-8") as f:
            f.write("- 11/19 NAND Q1 전체 -0~5%·Q2 전품목 공식 전망: Telegram 발송 대기\n")
    return True



# 2026-11-27 TrendForce DRAM outlook: separate base/bear paths and evidence grades.
# The reported 1Q27 +3~8% is not in the publisher's public article body.
DRAM_NOV27_EVENT_ID = "trendforce-dram-20261127-base-1q28-bear-4q27-v1"
DRAM_NOV27_STATE_KEY = "trendforce_dram_20261127_scenarios"
DRAM_NOV27_HEADER = "<b>[TrendForce DRAM 계약가격 전망·기본/비관 시나리오]</b>"
DRAM_NOV27_URLS = (
    "https://www.trendforce.com/presscenter/news/20261127-13327.html",
    "https://www.trendforce.com.tw/presscenter/news/20261127-13325.html",
)
DRAM_NOV27_PRIOR_URL = "https://www.ajupress.com/view/20261118180470279"
DRAM_NOV27_RESEARCH_URL = "https://www.trendforce.com.tw/research/download/RP261126NY"


def _is_dram_nov27_story(item: dict) -> bool:
    """One semantic event for the Nov25 research/Nov27 release and its reprints."""
    link = str(item.get("link") or "")
    title = _clean(str(item.get("title") or "")).lower()
    if any(x in link for x in ("20261127-13327.html", "20261127-13325.html", "RP261126NY", "RP261126CM")):
        return True
    day = str(item.get("published_kst") or "")[:10]
    if not "2026-11-25" <= day <= "2026-11-29":
        return False
    return (
        ("dram contract price declines in 2028" in title
         and "limited demand visibility" in title)
        or ("dram demand concerns mount" in title
            and "risk of contract price declines in 2028" in title)
    ) or (
        "2028年" in title and "dram" in title and "合約價" in title
        and ("需求能見度" in title or "需求展望疑慮" in title)
    )


def _dram_nov27_primary_verifiable(raw: str) -> bool:
    """Require both explicit publisher scenarios, not title/quarter co-occurrence."""
    low = _clean(raw).lower()
    base_pos = low.find("under the base case")
    bear_pos = low.find("under the bear case", base_pos + 1)
    if base_pos >= 0 and bear_pos > base_pos:
        base = low[base_pos:bear_pos]
        bear = low[bear_pos:]
        return (
            all(x in base for x in ("conventional dram", "1q28", "chinese csps",
                                    "north american csps", "largely absorbed"))
            and all(x in bear for x in ("server oems", "inventory reductions", "4q27"))
            and "declining across all product categories" in base
            and "conventional dram contract prices" in bear
        )
    base_pos = low.find("在基礎情境")
    bear_pos = low.find("在悲觀情境", base_pos + 1)
    if base_pos >= 0 and bear_pos > base_pos:
        base = low[base_pos:bear_pos]
        bear = low[bear_pos:]
        return (
            all(x in base for x in ("conventional dram", "中系", "北美csp", "接收", "全面下跌"))
            and re.search(r"2028年\s*第?\s*[一1]季", base) is not None
            and all(x in bear for x in ("server oem", "去庫存", "conventional dram"))
            and re.search(r"2027年\s*第?\s*[四4]季", bear) is not None
        )
    return False


def _dram_nov27_live_publisher() -> tuple[str, str]:
    """Fetch exact publisher article; distinguish access error and content mismatch."""
    outcomes = []
    for url in DRAM_NOV27_URLS:
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "text/html,application/xhtml+xml",
            })
            with urllib.request.urlopen(req, timeout=11) as response:
                final = urllib.parse.urlparse(response.geturl())
                expected = urllib.parse.urlparse(url)
                if (final.scheme != "https" or final.hostname != expected.hostname
                        or final.path.rstrip("/") != expected.path.rstrip("/")):
                    outcomes.append("redirect_mismatch")
                    continue
                raw = response.read(1500000).decode("utf-8", errors="replace")
            if _dram_nov27_primary_verifiable(raw):
                return url, "publisher_scenarios_verified"
            outcomes.append("publisher_content_unverified")
        except Exception as exc:
            outcomes.append("access_error:" + type(exc).__name__)
    return "", "; ".join(outcomes)


def _dram_nov27_alert(url: str) -> str:
    lines = [
        DRAM_NOV27_HEADER,
        "■ 11월 27일 공식 발표: 범용 DRAM 가격 상승률 둔화, 하락 시점은 조건별 전망.",
        "• <b>기본</b>: 2027년 분기별 상승률 축소 → 하반기 보합 가능성 → 2028년 1분기 전 제품군 계약가격 하락 전망.",
        "• <b>비관</b>: 서버 제조사(OEM) 조달 축소·재고 감축, 신흥 클라우드 투자 축소/통합, 수출규제 강화로 2027년 서버 출하 증가세 둔화 → 2027년 4분기 범용 DRAM 하락, 2028년 하락폭 확대 가능성.",
        "• 2026년 4분기 기존 범용 DRAM 전망 +10~15%(전분기 대비). 11월 18일 공개 보도상 2027년 1분기 +5~10%, 2분기 +3~8%.",
        "• 이번 제공 메모상 2027년 1분기 +3~8%는 공식 공개 본문에서 수치 독립 확인 전; 확정 가격 기준선에 반영하지 않음. 공식 유료 원표 미열람.",
        "• 중국 CSP(클라우드 서비스 기업)는 2026년 4분기 초부터 서버 DRAM 수요 축소; 북미 CSP가 풀린 공급량을 대부분 흡수. 확정 장기계약 취소량·고객명 미공개.",
        "• 소비자 수요 및 가격 수용력 약화, 미국 데이터센터 정책·전력 제약, 엔비디아의 신흥 클라우드 금융지원 변경 가능성, 미국 산업안보국(BIS) 첨단칩 규제는 하방 위험. 실제 금융지원 축소 확정과 구분.",
        "• 2026~2028년 증설·선단 공정 전환으로 비트 공급 증가 예상. 2027년 수급 부족 지속 전망과 2028년 하락 위험은 양립 가능.",
        "• 낸드·HBM의 가격전망과 구분: DRAM 기본 1Q28/비관 4Q27은 HBM 가격 하락 확정도, 현물가 하락률도 아님.",
        "• 다음 확인: 중국 감소분을 흡수하는 북미 실제 주문량, 장기 구매약정 외 수요, 서버 출하 증가율·재고, 증설 가동, 범용 DRAM 분기 계약가.",
        f'• <a href="{html.escape(url, quote=True)}">TrendForce 11/27 공식 발표</a>',
        f'• <a href="{DRAM_NOV27_PRIOR_URL}">11/18 이전 전망 보도</a> · <a href="{DRAM_NOV27_RESEARCH_URL}">11/25 공식 리서치 공개 요약</a>',
    ]
    return "\n".join(lines) + "\n"


def _stage_dram_nov27_update(source_errors: list[str], now: dt.datetime | None = None) -> bool:
    """Stage a verified typed event without advancing unrelated incomplete RSS."""
    now = now or dt.datetime.now(KST)
    if not dt.date(2026, 11, 27) <= now.date() <= dt.date(2026, 12, 27):
        return False
    previous = load_state()
    existing = dict(previous.get(DRAM_NOV27_STATE_KEY) or {})
    if existing.get("event_id") == DRAM_NOV27_EVENT_ID:
        print("dram_nov27_duplicate_suppressed=true")
        return False
    url, result = _dram_nov27_live_publisher()
    if not url:
        print("dram_nov27_source_verification_held=" + result)
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a", encoding="utf-8") as f:
                f.write("- DRAM 11/27 공식 발표 검증 보류: " + result + "\n")
        return False
    message = _dram_nov27_alert(url)
    if not all(x in message for x in (DRAM_NOV27_HEADER, "2028년 1분기", "2027년 4분기",
                                      "공식 공개 본문에서 수치 독립 확인 전", "대부분 흡수")):
        raise RuntimeError("DRAM Nov27 alert missing required scenario or evidence")
    if source_errors:
        pending = dict(previous)
        prior_alert = ""
    else:
        pending = (json.loads(PENDING_PATH.read_text(encoding="utf-8"))
                   if PENDING_PATH.exists() else dict(previous))
        prior_alert = (ALERT_PATH.read_text(encoding="utf-8").strip()
                       if ALERT_PATH.exists() else "")
    pending[DRAM_NOV27_STATE_KEY] = {
        **existing,
        "event_id": DRAM_NOV27_EVENT_ID,
        "published": "2026-11-27",
        "source_url": url,
        "source_grade": "publisher_press_body_verified",
        "base_case_plateau_possible": "2027-H2",
        "base_case_all_product_decline": "2028-Q1",
        "bear_case_conventional_decline": "2027-Q4",
        "bear_case_decline_widens": "2028",
        "china_server_dram_demand_cut_started": "2026-Q4",
        "north_america_absorption": "mostly_absorbed",
        "signed_order_cancellation_quantities": None,
        "prior_20261118_reported_q1_qoq_pct": [5, 10],
        "prior_20261118_reported_q2_qoq_pct": [3, 8],
        "provided_20261127_q1_qoq_pct": [3, 8],
        "provided_q1_range_status": "user_excerpt_not_verified_in_public_issuer_text",
        "confirmed_20261127_q1_qoq_pct": None,
        "scope": "conventional_dram_contract_price_forecast_not_HBM_or_spot",
    }
    pending["updated_at_kst"] = now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"] = "DRAM direct publisher only; unrelated incomplete RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ALERT_PATH.write_text((prior_alert + "\n<<<TELEGRAM_MESSAGE_BREAK>>>\n" if prior_alert else "")
                          + message, encoding="utf-8")
    if STATUS_PATH.exists():
        with STATUS_PATH.open("a", encoding="utf-8") as f:
            f.write("- DRAM 11/27 기본 1Q28·비관 4Q27: 발행처 본문 확인, Telegram 발송 대기\n")
    return True



# Nov 28 user-provided TrendForce table and Nov 27 JPMorgan cycle assessment.
# Keep the already-delivered scenario, the supplied chart, and analyst-reported
# inventory horizons separate. Never promote a secondary report to issuer data.
DRAM_CHART_EVIDENCE_ID = "trendforce-202611-conventional-qoq-user-table-v1"
DRAM_CHART_HEADER = "<b>[TrendForce 범용 DRAM 2027년 1분기 전망표 근거 보강]</b>"
JPM_CYCLE_STATE_KEY = "jpm_memory_cycle_20261127"
JPM_CYCLE_EVENT_ID = "jpm-asia-tech-20261127-four-axes-secondary-v1"
JPM_CYCLE_HEADER = "<b>[JP모건 메모리 사이클 4대 지표·주의 신호]</b>"
JPM_CYCLE_URLS = (
    "https://wallstreetcn.com/articles/3786896",
    "https://4g.stockstar.com/detail/IG2026112800012904",
    "https://ttm.financial/m/news/1196505104",
)


def _is_jpm_nov27_story(item: dict) -> bool:
    """Route only this report family away from title-based duplicate delivery."""
    url = urllib.parse.urlparse(str(item.get("link") or ""))
    if any(url.hostname == urllib.parse.urlparse(u).hostname
           and url.path.rstrip("/") == urllib.parse.urlparse(u).path.rstrip("/")
           for u in JPM_CYCLE_URLS):
        return True
    day = str(item.get("published_kst") or "")[:10]
    if not "2026-11-27" <= day <= "2026-12-02":
        return False
    title = _clean(str(item.get("title") or "")).lower()
    return (
        ("jpmorgan" in title or "j.p. morgan" in title)
        and "semiconductor" in title and "cycle peak" in title
        and ("four" in title or "warning" in title)
    ) or ("摩根大通" in title and "半导体周期见顶" in title and "四大指标" in title)


def _jpm_cycle_body_verified(raw: str) -> bool:
    """Require attributed full-body data for all four axes, not a headline."""
    low = _clean(raw).lower()
    en = (
        all(x in low for x in ("jpmorgan", "november 27", "cloud service providers",
                               "2018", "early 2028", "lead times",
                               "long-term agreement", "memory", "yellow light"))
        and re.search(r"2\s*(?:to|[-–—~])\s*3\s*weeks", low) is not None
        and re.search(r"10\s*(?:to|[-–—~])\s*12\s*weeks", low) is not None
        and re.search(r"60\s*%", low) is not None
        and "37 consecutive months" in low
    )
    zh = (
        all(x in low for x in ("摩根大通", "11月27日", "云服务商", "2018年",
                               "2028年初", "交货周期", "长协", "存储", "黄灯",
                               "37个月"))
        and re.search(r"2\s*(?:至|到|[-–—~～])\s*3\s*周", low) is not None
        and re.search(r"10\s*(?:至|到|[-–—~～])\s*12\s*周", low) is not None
        and re.search(r"60\s*%", low) is not None
    )
    return bool(en or zh)


def _jpm_cycle_live_report() -> tuple[str, str]:
    """Read the reported article or its attributed reprint; not the bank's paid report."""
    outcomes = []
    for url in JPM_CYCLE_URLS:
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "text/html,application/xhtml+xml",
            })
            with urllib.request.urlopen(req, timeout=8) as response:
                final = urllib.parse.urlparse(response.geturl())
                expected = urllib.parse.urlparse(url)
                if (final.scheme != "https" or final.hostname != expected.hostname
                        or final.path.rstrip("/") != expected.path.rstrip("/")):
                    outcomes.append("redirect_mismatch")
                    continue
                raw = response.read(1800000).decode("utf-8", errors="replace")
            if _jpm_cycle_body_verified(raw):
                return url, "attributed_press_body_verified"
            outcomes.append("press_body_unverified")
        except Exception as exc:
            outcomes.append("access_error:" + type(exc).__name__)
    return "", "; ".join(outcomes)


def _jpm_cycle_alert(url: str) -> str:
    """Presentation only: keep every reported fact and its evidence level."""
    return "\n".join((
        JPM_CYCLE_HEADER,
        "보고서: 2026년 11월 27일 아시아 기술 전략",
        "",
        "<b>핵심 판단</b>",
        "■ 4대 지표에서 광범위한 정점 신호는 없지만, 메모리 장기계약 가격은 주의.",
        "• 증권사 판단을 인용한 보도이며 JP모건 원 리서치는 미열람.",
        "",
        "<b>① 재고 — AI 공급망 재고는 낮은 수준</b>",
        "• AI 관련 클라우드 서비스 업체 재고: <b>2~3주</b> (2018년 하락기 10~12주).",
        "• 소비자 PC·스마트폰 재고는 별도.",
        "• 6개 팹리스(2026년 3분기): 재고 약 640억달러 · 재고일수 약 130일(사용자 제공 차트 눈금 근사).",
        "• 클라우드 재고와 팹리스 재고는 대상·분모가 다름.",
        "• 감시: 대상별 재고일수·재고주수 증가.",
        "",
        "<b>② 생산능력 — 신규 공급 시점</b>",
        "• 현재 설비투자 계획 유지 시 신규 생산능력 대부분 <b>2028년 초</b> 공급 전망.",
        "• 2026년 웨이퍼 제조장비(WFE) 지출: 2022년 저점 대비 약 60% 증가 추정.",
        "• 감시: 발표·장비 반입·양산·실제 비트 생산을 구분하고 주문·실제 웨이퍼/비트 생산량 확인.",
        "",
        "<b>③ 납기 — 아직 장기화</b>",
        "• 웨이퍼·패키징·기판·메모리 납기는 아직 장기화.",
        "• 감시: 납기 단축 시 증설·생산성 개선인지, 주문 감소·공급과잉인지 구분.",
        "",
        "<b>④ 장기공급계약 — 주의 신호</b>",
        "• 메모리 가격 고정·구매 약정 확대는 주의 신호.",
        "• 선지급금, 최소 구매물량, 가격상한·재협상, 실제 취소 및 인도는 각각 다른 단계.",
        "• 감시: 장기계약 가격·물량·조건 변화.",
        "",
        "<b>시장 판단 — JP모건 견해</b>",
        "• 반도체지수: 고점 대비 약 40% 하락.",
        "• 반도체 매출: 37개월 연속 전년비 증가라는 보도.",
        "• 일부 수요 5~10% 약화만으로 전면 역전은 어렵고, 향후 3~4개월 대규모 이익 하향 위험은 낮다는 견해.",
        "• 메모리 성장률 둔화는 별도.",
        "",
        "<b>추가 경계 조건</b>",
        "• 중국·신흥 클라우드 주문 축소와 북미의 추가 물량 흡수 실패가 함께 확인되는지 추적.",
        "",
        "<b>출처·확인 수준</b>",
        "• 팹리스 6개사: MediaTek·GUC·NVIDIA·AMD·Marvell·Broadcom.",
        "• 기업자료·Bloomberg 표기 사용자 제공 차트. 지수 및 재고 수치는 JP모건 인용·차트 판독으로, 공식 실측/독립 검증 아님.",
        f'• <a href="{html.escape(url, quote=True)}">JP모건 보고서 인용 보도</a> (동일 원출처 전재는 독립 증거 아님)',
    )) + "\n"

def _stage_nov28_cycle_followups(source_errors: list[str], now: dt.datetime | None = None) -> bool:
    """One ACK-gated chart clarification and one source-graded analyst event.

    If ordinary collection failed, retain the last confirmed state and append
    only these independently evidenced alerts. Do not advance unrelated seen keys.
    """
    now = now or dt.datetime.now(KST)
    if not dt.date(2026, 11, 28) <= now.date() <= dt.date(2026, 12, 27):
        return False
    previous = load_state()
    dram = dict(previous.get(DRAM_NOV27_STATE_KEY) or {})
    receipt = dict(previous.get("delivery_receipt") or {})
    chart_due = (
        dram.get("event_id") == DRAM_NOV27_EVENT_ID
        and receipt.get("status") == "confirmed"
        and receipt.get("recipient_verified") is True
        and bool(receipt.get("message_ids"))
        and dram.get("chart_evidence_id") != DRAM_CHART_EVIDENCE_ID
    )
    jpm_old = dict(previous.get(JPM_CYCLE_STATE_KEY) or {})
    jpm_url = ""
    if jpm_old.get("event_id") != JPM_CYCLE_EVENT_ID:
        jpm_url, result = _jpm_cycle_live_report()
        if not jpm_url:
            print("jpm_cycle_source_verification_held=" + result)
            if STATUS_PATH.exists():
                with STATUS_PATH.open("a", encoding="utf-8") as f:
                    f.write("- JP모건 인용 본문 확인 보류(조회 실패/내용 미확인): " + result + "\n")
    if not chart_due and not jpm_url:
        return False
    pending = (dict(previous) if source_errors or not PENDING_PATH.exists()
               else json.loads(PENDING_PATH.read_text(encoding="utf-8")))
    parts = []
    if not source_errors and ALERT_PATH.exists():
        prior_alert = ALERT_PATH.read_text(encoding="utf-8").strip()
        if prior_alert:
            parts.append(prior_alert)
    if chart_due:
        # A user-supplied publisher-branded image is stronger than a text memo
        # but is not a directly verified copy of the publisher-hosted original.
        dram.update({
            "chart_evidence_id": DRAM_CHART_EVIDENCE_ID,
            "chart_source_month": "2026-11",
            "chart_4q26_qoq_pct": [10, 15],
            "chart_1q27_qoq_pct": [3, 8],
            "provided_q1_range_status": "user_provided_trendforce_branded_table_origin_unverified",
        })
        pending[DRAM_NOV27_STATE_KEY] = dram
        parts.append("\n".join((
            DRAM_CHART_HEADER,
            "■ 새로 제공된 TrendForce 2026년 11월 표: 범용 DRAM 계약가격 전분기 대비 4Q26 추정 +10~15% → 1Q27 전망 +3~8%.",
            "• 11/18 인용 전망 1Q27 +5~10% 대비 양 끝값 2%p 하향. 상승률 둔화이지 가격 하락 확정이 아님.",
            "• 근거: 사용자 제공 TrendForce 로고·출처 표기 전망표 직접 판독; 발행처 원본 이미지·유료 원표의 독립 확인 전. 기존 공식 본문 검증값과 분리, 4Q26 기준선 변경 없음.",
            "• 이미 발송한 기본 1Q28·비관 4Q27 하락 시나리오는 재전송하지 않음.",
            f'• <a href="{DRAM_NOV27_URLS[0]}">11/27 공식 발표(시나리오)</a>',
        )))
    if jpm_url:
        pending[JPM_CYCLE_STATE_KEY] = {
            **jpm_old,
            "event_id": JPM_CYCLE_EVENT_ID,
            "report_date": "2026-11-27",
            "source_url": jpm_url,
            "source_grade": "attributed_press_body_verified_not_bank_original",
            "csp_ai_inventory_weeks": [2, 3],
            "csp_2018_inventory_weeks": [10, 12],
            "fabless_chart_period": "2026-Q3",
            "fabless_chart_inventory_usd_mn_approx": 64000,
            "fabless_chart_doi_days_approx": 130,
            "fabless_chart_companies": ["MediaTek", "GUC", "NVDA", "AMD", "MRVL", "AVGO"],
            "fabless_chart_source_grade": "user_chart_axis_approx_not_csp",
            "new_capacity_expected": "2028-Q1",
            "wfe_vs_2022_low_pct_approx": 60,
            "lead_time_direction": "lengthening_reported",
            "memory_lta_price_signal": "caution",
            "industry_revenue_growth_months": 37,
            "scope": "analyst_assessment_not_confirmed_cycle_top_or_orders",
        }
        parts.append(_jpm_cycle_alert(jpm_url).strip())
    pending["updated_at_kst"] = now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"] = "Only independently evidenced Nov28 followups; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(parts) + "\n", encoding="utf-8")
    if STATUS_PATH.exists():
        with STATUS_PATH.open("a", encoding="utf-8") as f:
            f.write(f"- 11/28 근거 보강 발송 대기: DRAM 표={chart_due}, JP모건 본문={bool(jpm_url)}\n")
    return True



# BofA 11/27: analyst scenario, not confirmed production or a new spot quote.
# The user supplied a title image and a text memo. The public repost confirms
# growth/margin assumptions but not the absolute USD revenue or every price band.
BOFA_NOV27_STATE_KEY = "bofa_memory_downturn_20261127"
BOFA_NOV27_EVENT_ID = "bofa-global-memory-tech-20261127-downturn-scenario-v1"
BOFA_NOV27_HEADER = "<b>[BofA 2028 메모리 가격 하락·수익성 방어 시나리오]</b>"
BOFA_NOV27_URLS = (
    "https://t.me/jstockclass/15568?embed=1",
    "https://telemoon.app/channel/jstockclass",
    "https://arod2750.cafe24.com/doc/blog-naver-blog-dc56bd13aed5d90e-65d2808b00a1",
)


def _is_bofa_nov27_story(item: dict) -> bool:
    """Only dedupe the named November report; later revisions remain discoverable."""
    link = urllib.parse.urlparse(str(item.get("link") or ""))
    if link.hostname == "t.me" and link.path.rstrip("/") in (
            "/jstockclass/15568", "/s/jstockclass/15568"):
        return True
    day = str(item.get("published_kst") or "")[:10]
    if not "2026-11-26" <= day <= "2026-12-02":
        return False
    title = _clean(str(item.get("title") or "")).lower()
    if not any(x in title for x in ("bofa", "bank of america", "뱅크오브아메리카", "美银")):
        return False
    return (
        "trough valuation" in title and "2028 downturn scenario" in title
    ) or ("2028년" in title and "메모리" in title and "다운턴 없다" in title)


def _bofa_nov27_body_verified(raw: str) -> bool:
    """Require matching report, same-paragraph growth assumptions and both margin cases.

    All supplied numbers are retained with their evidence grades. In particular
    the $158B absolute figure is NOT validated by matching growth rates.
    """
    low = _clean(raw).lower().replace("−", "-").replace("–", "~").replace("～", "~")
    anchors = list(re.finditer(r"bofa\s+global\s+memory\s+tech", low))
    for a in anchors:
        body = low[a.start():a.start()+6500]
        if not re.search(r"2028년\s*글로벌\s*dram\s*매출.{0,90}?\+\s*10\s*%.{0,90}?(?:asp|평균판매단가)\s*-\s*8\s*%.{0,90}?(?:비트\s*성장|비트\s*출하량|b/g)\s*\+\s*19\s*%", body):
            continue
        if not re.search(r"(?:영업이익률|opm)\s*60\s*[-~]\s*70\s*%", body):
            continue
        if not re.search(r"(?:고사양|고성능)\s*메모리\s*(?:공급\s*)?충족률\s*60\s*[-~]\s*70\s*%", body):
            continue
        if not re.search(r"asp\s*40\s*[-~]\s*50\s*%\s*하락", body):
            continue
        if not re.search(r"dram\s*opm.{0,80}?80\s*%\s*\+?.{0,30}?50\s*[-~]\s*60\s*%", body):
            continue
        if all(x in body for x in ("신규 팹", "중국", "aidc", "asic", "hbm", "lta")):
            return True
    return False


def _bofa_nov27_live_report() -> tuple[str, str]:
    """Use public report excerpts only; distinguish access from content failure."""
    outcomes = []
    for url in BOFA_NOV27_URLS:
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "text/html,application/xhtml+xml",
            })
            with urllib.request.urlopen(req, timeout=8) as response:
                final = urllib.parse.urlparse(response.geturl())
                expected = urllib.parse.urlparse(url)
                if (final.scheme != "https" or final.hostname != expected.hostname
                        or final.path.rstrip("/") != expected.path.rstrip("/")):
                    outcomes.append("redirect_mismatch")
                    continue
                raw = response.read(2200000).decode("utf-8", errors="replace")
            if _bofa_nov27_body_verified(raw):
                return url, "matching_public_excerpt_verified"
            outcomes.append("excerpt_content_unverified")
        except Exception as exc:
            outcomes.append("access_error:" + type(exc).__name__)
    return "", "; ".join(outcomes)


def _bofa_nov27_alert(url: str) -> str:
    """Readable presentation only; preserve the delivered event and evidence grades."""
    return "\n".join((
        BOFA_NOV27_HEADER,
        "보고서: 2026년 11월 27일 · BofA(뱅크오브아메리카)",
        "",
        "<b>핵심 판단</b>",
        "■ 2028년 DRAM 가격은 하락하더라도 출하량 증가로 산업 매출과 높은 수익성이 유지될 수 있다는 전망.",
        "• 가격 하락이 없다는 뜻은 아니며, 확정 실적이 아닌 증권사 전망.",
        "",
        "<b>① 2028년 기본 전망 — 전년 대비</b>",
        "• 글로벌 DRAM 매출: +10%",
        "• 비트 출하량(메모리 용량 기준): +19%",
        "• 평균판매단가(ASP): -8%",
        "• 검산: 1.19 × 0.92 = 1.0948 → 매출 약 +9.5%",
        "• 대부분 DRAM 제조사 영업이익률: 60~70% 전망",
        "• 제공 메모의 글로벌 DRAM 매출: 1,580억달러 (원표 금액·단위 미확인, 확정 기준선 미반영).",
        "",
        "<b>② 2028년 제품별 가격 가정 — 전년 대비</b>",
        "• HBM(고대역폭 메모리): 1% 하락",
        "• DDR5: 5~10% 하락",
        "• DDR4: 10~20% 하락",
        "• 현물가격: 20~30% 또는 그 이상 하락",
        "• 위 네 수치는 제공 메모 기준, 원표 독립 확인 전. 현물가와 계약가는 구분.",
        "",
        "<b>③ 수익성 — 기본 전망과 가격 급락 가정 구분</b>",
        "• 2026년 DRAM 영업이익률: 삼성전자 80%, SK하이닉스 82% (제공 메모 기준, 원표 미확인; 전사 영업이익률 아님).",
        "• 기본 전망: 2028년 대부분 DRAM 제조사 60~70%.",
        "• 가격 급락 민감도(별도 시나리오): 평균판매단가 40~50% 인하 가정.",
        "• 공개 재인용문상 SK하이닉스 DRAM 가격 40%·NAND 가격 50% 인하 가정으로, 두 제품 모두 40~50% 하락한다는 뜻은 아님. 인하 기준 원표 미확인.",
        "• DRAM 영업이익률: 현재 80% 이상 → 급락 가정 50~60%. 확정 실적이나 최저 보장 마진이 아님.",
        "",
        "<b>④ 수익성 방어 요인</b>",
        "• 고사양 메모리 공급충족률 60~70% 추정(전체 메모리 수급 지표와 구분).",
        "• ASIC(주문형 반도체) 수요 성장.",
        "• HBM 제품 구성 확대·장기공급계약(LTA) 효과.",
        "",
        "<b>⑤ 하락 위험과 조기경보</b>",
        "• 공급: 신규 팹 양산·중국 생산능력 확대.",
        "• 수요: 중국 수요 둔화·미국 AI 데이터센터 설비투자 축소.",
        "• 추적: 공급충족률 상승, ASIC 출하 하향, 장기계약 외 주문 취소, 실제 비트 공급·평균판매단가.",
        "• 기존 TrendForce 기본 2028년 1분기/비관 2027년 4분기 가격 하락 전망과 양립 가능; JP모건 재고·생산능력·납기·장기계약 지표 유지.",
        "",
        "<b>출처·확인 수준</b>",
        "• 제공 리포트 제목 이미지와 공개 인용문 기준. BofA 원문 전체·절대 매출·제품별 가격 원표 미열람.",
        "• 11월 10일 웨비나와 구별되는 11월 27일 수치·민감도 분석.",
        f'• <a href="{html.escape(url, quote=True)}">11/27 보고서 공개 인용 자료</a> (동일 보고서 전재, 독립 원문 아님)',
        '• <a href="https://arod2750.cafe24.com/doc/blog-naver-blog-dc56bd13aed5d90e-65d2808b00a1">가격 급락 가정 추가 재인용</a> (검색 수록문 기준, 원표 미확인)',
    )) + "\n"


def _stage_bofa_nov27(source_errors: list[str], now: dt.datetime | None = None) -> bool:
    """Stage only a verified secondary scenario; persist through existing ACK gate."""
    now = now or dt.datetime.now(KST)
    if not dt.date(2026, 11, 27) <= now.date() <= dt.date(2026, 12, 27):
        return False
    previous = load_state()
    old = dict(previous.get(BOFA_NOV27_STATE_KEY) or {})
    if old.get("event_id") == BOFA_NOV27_EVENT_ID:
        print("bofa_nov27_duplicate_suppressed=true")
        return False
    url, result = _bofa_nov27_live_report()
    if not url:
        print("bofa_nov27_source_verification_held=" + result)
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a", encoding="utf-8") as f:
                f.write("- BofA 11/27 인용자료 검증 보류(새 발표 없음으로 처리하지 않음): " + result + "\n")
        return False
    pending = (dict(previous) if source_errors or not PENDING_PATH.exists()
               else json.loads(PENDING_PATH.read_text(encoding="utf-8")))
    prior_alert = (ALERT_PATH.read_text(encoding="utf-8").strip()
                   if not source_errors and ALERT_PATH.exists() else "")
    pending[BOFA_NOV27_STATE_KEY] = {
        **old,
        "event_id": BOFA_NOV27_EVENT_ID,
        "report_date": "2026-11-27",
        "source_url": url,
        "source_grade": "matching_public_excerpt_not_bank_original",
        "year": 2028,
        "dram_revenue_yoy_pct": 10,
        "dram_bit_growth_yoy_pct": 19,
        "dram_asp_yoy_pct": -8,
        "calculated_revenue_yoy_pct": 9.48,
        "provided_dram_revenue_usd_bn": 158,
        "confirmed_dram_revenue_usd_bn": None,
        "absolute_revenue_evidence": "user_memo_amount_and_unit_unverified",
        "high_spec_memory_fulfillment_pct": [60, 70],
        "base_dram_opm_pct": [60, 70],
        "stress_asp_decline_pct": [40, 50],
        "stress_dram_opm_pct": [50, 60],
        "current_dram_opm_over_pct": 80,
        "provided_current_dram_opm_by_company_pct": {"Samsung": 80, "SK hynix": 82},
        "provided_2028_yoy_price_change_pct": {
            "HBM": -1, "DDR5": [-10, -5], "DDR4": [-20, -10],
            "spot": [-30, -20], "spot_decline_could_be_larger": True,
        },
        "company_and_product_figures_evidence": "user_memo_original_table_unverified",
        "upside": ["high_spec_shortage", "ASIC_growth", "HBM_mix", "LTA"],
        "downside": ["new_fab_ramp", "China_capacity_growth", "China_demand_weakness", "US_AIDC_capex_cuts"],
        "scope": "analyst_forecast_not_actual_price_or_profit",
    }
    pending["updated_at_kst"] = now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"] = "BofA secondary excerpt only; unrelated incomplete RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ALERT_PATH.write_text((prior_alert + "\n<<<TELEGRAM_MESSAGE_BREAK>>>\n" if prior_alert else "")
                          + _bofa_nov27_alert(url), encoding="utf-8")
    if STATUS_PATH.exists():
        with STATUS_PATH.open("a", encoding="utf-8") as f:
            f.write("- BofA 11/27 인용문 검증·수치 성격 분리, Telegram 발송 대기\n")
    return True



# Nomura Asia AI Server, Nov 27: shipment timing, volume/ASP separation and
# customer/site concentration. The user provided a chart, not the paid note.
NOMURA_NOV27_STATE_KEY = "nomura_ai_server_20261127"
NOMURA_NOV27_EVENT_ID = "nomura-asia-ai-server-20261127-volume-asp-v1"
NOMURA_NOV27_HEADER = "<b>[노무라 AI 서버 전망 — Rubin 출하 지연·2028년 물량 둔화]</b>"
NOMURA_NOV27_URLS = (
    "https://wallstreetcn.com/articles/3786932",
    "https://technews.tw/2026/11/28/rubin-mass-production-progress-falls-short-of-expectations/",
    "https://www.macrostream.ai/articles/6b0c02aacdb682e4b86af9d3",
)
NOMURA_NOV27_OTHER_URLS = (
    "https://www.zerohedge.com/technology/rubins-rocky-ramp-nomura-cuts-nvidias-2026-bets-2027-spacex-and-sees-2028-air-pocket",
    "https://econotimes.com/Nomura-Shifts-Nvidia-Rubin-Deliveries-to-2027-as-SpaceX-Plans-Compute-Expansion-1781439",
    "https://news.nakoda.ai/article/nomura-cuts-nvidia-2026-rubin-estimate-raises-2027-racks-spacex",
    "https://fourweekmba.com/ai-nomura-spacex-leads-nvidias-2027-ramp-as-rubin-slips/",
)
NOMURA_NOV27_DETAIL_URL = "https://06.ai/wire/w272/"
NOMURA_NVDA_OFFICIAL_URL = "https://investor.nvidia.com/news/press-release-details/2026/NVIDIA-Announces-Financial-Results-for-Third-Quarter-Fiscal-2027/"


def _is_nomura_nov27_story(item: dict) -> bool:
    """Only dedupe known report/reprint family, never all future Nomura forecasts."""
    url = urllib.parse.urlparse(str(item.get("link") or ""))
    if any(url.hostname == urllib.parse.urlparse(u).hostname
           and url.path.rstrip("/") == urllib.parse.urlparse(u).path.rstrip("/")
           for u in NOMURA_NOV27_URLS + NOMURA_NOV27_OTHER_URLS):
        return True
    day = str(item.get("published_kst") or "")[:10]
    if not "2026-11-27" <= day <= "2026-12-02":
        return False
    title = _clean(str(item.get("title") or "")).lower()
    if not any(x in title for x in ("nomura", "노무라", "野村")):
        return False
    return (
        "rubin" in title and "spacex" in title
        and ("19%" in title or "air pocket" in title)
    ) or ("asia ai server" in title and "solid 2027f" in title and "2028f" in title)


def _nomura_nov27_body_verified(raw: str) -> bool:
    """Verify exact paired revisions and volume/revenue split on attributed body.

    English and traditional/simplified Chinese sources use different units.
    A chart or headline alone cannot promote the report to a verified press event.
    """
    low = _clean(raw).lower().replace("萬", "万").replace("％", "%")
    low = re.sub(r"(?<=\d),(?=\d)", "", low)
    if not ("nomura" in low or "野村" in low) or "rubin" not in low or "nvl72" not in low:
        return False
    if not all(x in low for x in ("2026", "2027", "2028")):
        return False

    def pair(a: str, b: str, distance: int = 150) -> bool:
        return re.search(r"(?:" + a + r").{0," + str(distance) + r"}(?:" + b + r")|(?:" + b + r").{0," + str(distance) + r"}(?:" + a + r")", low) is not None

    chip_pair = pair(r"2\.02\s*million|202\s*万", r"1\.63\s*million|163\s*万")
    # Chinese letters and adjacent digits are both Unicode word characters.
    rack26 = pair(r"(?<![\d.])62000(?!\d)|6\.2\s*万", r"(?<![\d.])60000(?!\d)|(?<![\d.])6\s*万")
    rack27 = pair(r"(?<![\d.])66000(?!\d)|6\.6\s*万", r"(?<![\d.])75000(?!\d)|7\.5\s*万")
    growth_split = pair(r"(?<![\d.])54\s*%", r"(?<![\d.])143\s*%", 180)
    slow_2028 = re.search(r"2028.{0,260}?(?<![\d.])3\s*%", low) is not None
    return bool(chip_pair and rack26 and rack27 and growth_split and slow_2028
                and "spacex" in low)


def _nomura_nov27_live_report() -> tuple[str, str]:
    """Direct article/reprint verification; source failure is not no-news."""
    outcomes = []
    for url in NOMURA_NOV27_URLS:
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "text/html,application/xhtml+xml",
            })
            with urllib.request.urlopen(req, timeout=9) as response:
                final = urllib.parse.urlparse(response.geturl())
                expected = urllib.parse.urlparse(url)
                if (final.scheme != "https" or final.hostname != expected.hostname
                        or final.path.rstrip("/") != expected.path.rstrip("/")):
                    outcomes.append("redirect_mismatch")
                    continue
                raw = response.read(2200000).decode("utf-8", errors="replace")
            if _nomura_nov27_body_verified(raw):
                return url, "attributed_press_core_revisions_verified"
            outcomes.append("press_body_unverified")
        except Exception as exc:
            outcomes.append("access_error:" + type(exc).__name__)
    return "", "; ".join(outcomes)


def _nomura_nov27_alert(url: str) -> str:
    return "\n".join((
        NOMURA_NOV27_HEADER,
        "보고서: 2026년 11월 27일 · 노무라 증권사 전망",
        "",
        "<b>■ 핵심 판단</b>",
        "2026년 Rubin 공급 하향, 2027년 랙 출하 상향, 2028년 서버 물량 증가율 +3% 전망. 가격 상승으로 매출이 늘어도 실제 메모리 사용량·출하는 다르게 움직일 수 있음.",
        "",
        "<b>① 엔비디아 출하 전망 변경</b>",
        "• 2026년 Rubin·Rubin Ultra 칩: 202만개 → 163만개(-19.3%, 39만개 감소).",
        "• 2027년 Rubin 칩: 860만개(-5% 하향, 추가 인용자료 기준).",
        "• NVL72 랙: 2026년 6.2만대 → 6만대(-3.2%); 2027년 6.6만대 → 7.5만대(+13.6%); 2028년 7.7만대 전망.",
        "• HBM4(4세대 고대역폭 메모리)·방열커버·인쇄회로기판(PCB)·커패시터 문제로 일부 랙 출하가 2027년 초로 이연됐다는 분석. 확정 취소·양산 중단 아님.",
        "• 분기 랙 전망(추가 인용): 2026년 3분기 1.6만대 → 4분기 1.4만대 → 2027년 1분기 1.8만대 → 2분기 2만대.",
        "",
        "<b>② 글로벌 AI 서버 — 물량 / 매출 / 역산 평균판매단가</b>",
        "• 2025년: +71% / +79% / 12.8만달러",
        "• 2026년 예상: +84% / +90% / 13.2만달러",
        "• 2027년 예상: +54% / +143% / 20.8만달러",
        "• 2028년 예상: +3% / +24% / 25.2만달러",
        "• 성장률은 전년 대비, 평균판매단가는 제공 ZeroHedge·노무라 차트 역산값(제품별 실제 계약가 아님). 2027년 단가 증가율 약 57.8%, 2028년 약 20.4%(성장률로 역산; 반올림 차이 가능).",
        "• 2027년 AI 서버 매출 전망 상향 +32%, 물량 전망 상향 +5%; 고사양 제품 구성·메모리/웨이퍼/부품 가격 상승 반영.",
        "",
        "<b>③ 고객 집중도·실제 수요</b>",
        "• 2027년 스페이스X 랙 비중 20~40%, 스페이스X·신흥 클라우드 업체 합계 55~60% 예상(노무라 인용 전망, 확정 주문 아님).",
        "• 2027년 스페이스X 신규 연산능력 기본 가정 약 7GW. 전력·허가·자금조달·공사·실제 전원 인가를 별도 확인.",
        "",
        "<b>④ 2028년 공급·설치 불일치 위험</b>",
        "• 추적 데이터센터 계획 79.7GW 중 확정 또는 정상 진행 37GW, 미확정 42.7GW(추적계획의 약 53.6%). 미확정을 취소로 보지 않음.",
        "• TSMC 첨단 패키징(CoWoS) 연간 생산능력 전망: 2027년 200만장 → 2028년 260만장, 여유분 제외 추정 181만장 → 234만장.",
        "• 조기경보: HBM4 고객 승인·수율, 방열커버·기판 검증, GPU/ASIC 출하 및 탑재 메모리 용량, 일반 서버 수요, 납기·데이터센터 전원 인가·자금조달.",
        "• DRAM 계약가 하락 위험(TrendForce), 수익성 방어 시나리오(BofA), 재고·생산능력·납기·장기계약(JP모건)은 별도 기준 유지.",
        "",
        "<b>출처·확인 수준</b>",
        "• 노무라 원본 보고서 미열람. 핵심 칩·랙 변경 및 서버 성장률은 공개 인용 본문 확인, 기타 수치·차트는 추가 인용/사용자 제공 자료. 같은 보고서 재전재는 독립 증거 아님.",
        f'• <a href="{html.escape(url, quote=True)}">핵심 전망 인용 본문</a>',
        f'• <a href="{NOMURA_NOV27_URLS[0]}">사용자 제공 기사</a> · <a href="{NOMURA_NOV27_URLS[2]}">추가 세부 인용</a> · <a href="{NOMURA_NOV27_DETAIL_URL}">데이터센터 수치 대조</a>',
        f'• <a href="{NOMURA_NVDA_OFFICIAL_URL}">엔비디아 11/17 공식 발표</a>: Rubin 출하 개시 확인; 증권사 전망과 분리.',
    )) + "\n"


def _stage_nomura_nov27(source_errors: list[str], now: dt.datetime | None = None) -> bool:
    """Stage only verified report, preserve previous ACK and unrelated state."""
    now = now or dt.datetime.now(KST)
    if not dt.date(2026, 11, 27) <= now.date() <= dt.date(2026, 12, 27):
        return False
    previous = load_state()
    old = dict(previous.get(NOMURA_NOV27_STATE_KEY) or {})
    if old.get("event_id") == NOMURA_NOV27_EVENT_ID:
        print("nomura_nov27_duplicate_suppressed=true")
        return False
    url, outcome = _nomura_nov27_live_report()
    if not url:
        print("nomura_nov27_source_verification_held=" + outcome)
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a", encoding="utf-8") as f:
                f.write("- 노무라 11/27 본문 검증 보류(조회 실패/불일치, 새 발표 없음 아님): " + outcome + "\n")
        return False
    pending = (dict(previous) if source_errors or not PENDING_PATH.exists()
               else json.loads(PENDING_PATH.read_text(encoding="utf-8")))
    prior_alert = (ALERT_PATH.read_text(encoding="utf-8").strip()
                   if not source_errors and ALERT_PATH.exists() else "")
    pending[NOMURA_NOV27_STATE_KEY] = {
        **old, "event_id": NOMURA_NOV27_EVENT_ID, "report_date": "2026-11-27",
        "source_url": url, "source_grade": "attributed_press_core_verified_not_nomura_original",
        "rubin_rubin_ultra_2026_chips_old_new": [2020000, 1630000],
        "rubin_2027_chips_reported": 8600000, "rubin_2027_revision_pct_reported": -5,
        "nvl72_rack_2026_old_new": [62000, 60000],
        "nvl72_rack_2027_old_new": [66000, 75000],
        "nvl72_rack_2028_reported": 77000,
        "nvl72_quarterly_reported": {"2026Q3": 16000, "2026Q4": 14000, "2027Q1": 18000, "2027Q2": 20000},
        "ai_server_chart_yoy_pct": {
            "2025": {"units": 71, "revenue": 79}, "2026": {"units": 84, "revenue": 90},
            "2027": {"units": 54, "revenue": 143}, "2028": {"units": 3, "revenue": 24}},
        "ai_server_chart_implied_asp_usd": {"2025": 128000, "2026": 132000, "2027": 208000, "2028": 252000},
        "ai_server_chart_evidence": "user_supplied_zerohedge_chart_attributed_nomura_not_actual_asp",
        "ai_server_2027_revision_pct_reported": {"units": 5, "revenue": 32},
        "spacex_2027_nvl72_share_pct_reported": [20, 40],
        "spacex_neocloud_2027_share_pct_reported": [55, 60],
        "spacex_2027_new_compute_gw_reported": 7,
        "data_center_2028_tracked_gw": 79.7, "data_center_2028_confirmed_or_on_track_gw": 37,
        "data_center_2028_unconfirmed_gw": 42.7,
        "cowos_annual_wafer_capacity_reported": {"2027": 2000000, "2028": 2600000},
        "cowos_after_buffer_reported": {"2027": 1810000, "2028": 2340000},
        "reported_bottlenecks": ["HBM4", "heat_spreader", "PCB", "capacitor"],
        "bottleneck_status": "analyst_reported_delays_not_confirmed_cancellation",
        "additional_metrics_grade": "additional_public_relays_or_user_chart_not_original_table",
        "scope": "analyst_forecasts_not_orders_or_actual_memory_demand",
    }
    pending["updated_at_kst"] = now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"] = "Nomura attributed report only; unrelated incomplete RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    ALERT_PATH.write_text((prior_alert + "\n<<<TELEGRAM_MESSAGE_BREAK>>>\n" if prior_alert else "")
                          + _nomura_nov27_alert(url), encoding="utf-8")
    if STATUS_PATH.exists():
        with STATUS_PATH.open("a", encoding="utf-8") as f:
            f.write("- 노무라 11/27 핵심 전망 인용 본문 확인, Telegram 발송 대기\n")
    return True



# Monthly price/volume axis. Official release identity and third-party reproductions
# are separate evidence; customs weight is NOT company bit shipments.
EXPORT_PV_STATE_KEY = "kr_memory_export_price_volume"
EXPORT_PV_HEADER = "<b>[반도체 수출 가격·물량 괴리]</b>"
EXPORT_PV_PRODUCT_HEADER = "<b>[메모리 품목별 수출 중량·단가]</b>"
EXPORT_PV_BOK_RSS = "https://www.bok.or.kr/portal/bbs/B0000501/news.rss?menuNo=201264"
EXPORT_PV_BOK_KNOWN = {
    "2026-10": "https://www.bok.or.kr/portal/bbs/B0000501/view.do?depth=201264&menuNo=201264&nttId=11066540&oldMenuNo=201150&programType=newsData&relate=Y",
}
EXPORT_PV_TABLE_URLS = (
    "https://macrodashboard.net/semi-export",
    "https://macro-dashboard-production-e301.up.railway.app/semi-export",
)
EXPORT_PV_PRODUCT_CHECK = "https://chipticker.kr/kr?hl=en"


def _export_pv_read(url: str, limit: int = 3500000) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                              "Accept": "text/html,application/xml,application/rss+xml,*/*"})
    with urllib.request.urlopen(req, timeout=9) as response:
        actual = urllib.parse.urlparse(response.geturl())
        expected = urllib.parse.urlparse(url)
        if actual.scheme != "https" or actual.hostname != expected.hostname or actual.path.rstrip("/") != expected.path.rstrip("/"):
            raise ValueError("source_redirect_mismatch")
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("source_too_large")
        return raw.decode("utf-8", errors="replace")


def _export_pv_rows(raw: str) -> list[list[str]]:
    from html.parser import HTMLParser
    class Rows(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.rows = []
            self.row = None
            self.cell = None
        def handle_starttag(self, tag, attrs):
            if tag == "tr":
                self.row, self.cell = [], None
            elif tag in ("td", "th") and self.row is not None:
                self.cell = []
        def handle_data(self, data):
            if self.cell is not None:
                self.cell.append(data)
        def handle_endtag(self, tag):
            if tag in ("td", "th") and self.cell is not None and self.row is not None:
                self.row.append(_clean(" ".join(self.cell)))
                self.cell = None
            elif tag == "tr" and self.row is not None:
                if self.row:
                    self.rows.append(self.row)
                self.row, self.cell = None, None
    parser = Rows()
    parser.feed(raw)
    return parser.rows


def _export_pv_label(month: str) -> str:
    return f"{month[:4]}년 {int(month[5:])}월"


def _export_pv_prior(month: str) -> str:
    return (dt.date.fromisoformat(month + "-01") - dt.timedelta(days=1)).strftime("%Y-%m")


def _export_pv_num(cell: str) -> float:
    import math
    s = cell.replace(",", "").replace("−", "-").replace("▼", "-").replace("▲", "+")
    s = re.sub(r"\s+", "", s).rstrip("%")
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", s):
        raise ValueError("non_numeric_cell")
    n = float(s)
    if not math.isfinite(n):
        raise ValueError("non_finite_cell")
    return n


def _export_pv_triple(row: list[str]) -> dict:
    # USD value, quantity/weight, USD unit value; each has level, YoY, MoM.
    if len(row) < 10:
        raise ValueError("short_row")
    v = [_export_pv_num(x) for x in row[1:10]]
    if min(v[0], v[3], v[6]) <= 0 or any(x <= -100 for x in (v[1], v[2], v[4], v[5], v[7], v[8])):
        raise ValueError("invalid_domain")
    for a, b, c in ((v[1], v[4], v[7]), (v[2], v[5], v[8])):
        calc = ((1 + b / 100) * (1 + c / 100) - 1) * 100
        if abs(calc - a) > 1.5:
            raise ValueError("growth_identity_mismatch")
    return {"value_level": v[0], "value_yoy": v[1], "value_mom": v[2],
            "quantity_level": v[3], "quantity_yoy": v[4], "quantity_mom": v[5],
            "price_level": v[6], "price_yoy": v[7], "price_mom": v[8]}


def _export_pv_parse(raw: str, month: str) -> tuple[dict, dict]:
    plain = _clean(raw)
    label = _export_pv_label(month)
    if (not re.search(r"한국은행\s*기준월\s*"+re.escape(label)+r"(?!\d)", plain)
            or "2020년 평균 = 100" not in plain
            or "403Y001" not in plain or "403Y002" not in plain):
        raise ValueError("wrong_month_or_series")
    rows = _export_pv_rows(raw)
    semis = [row for row in rows if row[0] == "반도체 전체" and len(row) >= 10]
    if len(semis) != 1:
        raise ValueError("missing_or_ambiguous_semiconductor_row")
    core = _export_pv_triple(semis[0])
    if abs(core["value_level"] - core["quantity_level"] * core["price_level"]/100) > max(0.5, core["value_level"]*0.003):
        raise ValueError("index_identity_mismatch")
    # Exact preceding month only; no fallback to a noncontiguous period.
    prior_label = _export_pv_label(_export_pv_prior(month))
    history = [row for row in rows if row[0] == prior_label and len(row) == 13]
    if len(history) == 1:
        try:
            core["previous_quantity_yoy"] = _export_pv_num(history[0][5])
            core["previous_price_yoy"] = _export_pv_num(history[0][8])
        except ValueError:
            pass
    products = {}
    if re.search(r"관세청\s*기준월\s*:?\s*"+re.escape(label)+r"(?!\d)", plain) and "1kg당 단가" in plain:
        labels = {"DRAM": "8542321010", "HBM 등 (메모리 복합구조칩)": "8542323000",
                  "플래시 메모리": "8542321030", "메모리 복합부품 (MCO)": "MCO"}
        for label_text, key in labels.items():
            matches = [row for row in rows if re.sub(r"\s*i$", "", row[0]) == label_text and len(row) >= 10]
            if len(matches) != 1:
                continue
            try:
                product = _export_pv_triple(matches[0])
                # USD billion / tonnes = million USD per tonne; convert to USD/kg.
                implied = product["value_level"] * 1000000 / product["quantity_level"]
                if abs(implied / product["price_level"] - 1) > 0.025:
                    continue
                products[key] = product
            except ValueError:
                continue
    return core, products


def _export_pv_bok_release(month: str) -> tuple[str, str]:
    label = _export_pv_label(month)
    wanted = re.compile(re.escape(label)+r"\s*수출입물가지수\s*및\s*무역지수")
    options = []
    failure = ""
    try:
        root = ET.fromstring(_export_pv_read(EXPORT_PV_BOK_RSS, 1200000))
        if root.tag.rsplit("}", 1)[-1] != "rss":
            raise ValueError("not_official_rss")
        for item in root.findall(".//item"):
            if wanted.search(_clean(item.findtext("title"))):
                url = _clean(item.findtext("link"))
                parsed = urllib.parse.urlparse(url)
                if parsed.scheme == "https" and parsed.hostname == "www.bok.or.kr" and "/B0000501/view.do" in parsed.path:
                    options.append(url)
    except Exception as exc:
        failure = "rss_access_or_parse_error:" + type(exc).__name__
    if month in EXPORT_PV_BOK_KNOWN:
        options.append(EXPORT_PV_BOK_KNOWN[month])
    for url in dict.fromkeys(options):
        try:
            body = _clean(_export_pv_read(url))
            # The release landing page uses the combined label
            # 수출입물량지수, while the attachment uses 수출물량지수.
            # The page verifies release identity, not the attachment numbers.
            if (wanted.search(body) and "첨부파일" in body
                    and ("수출물량지수" in body or "수출입물량지수" in body
                         or (".xlsx" in body.lower() and ".pdf" in body.lower()))):
                return url, "official_release_page_verified_not_attachment"
            failure = "official_release_body_mismatch"
        except Exception as exc:
            failure = "official_release_access_error:" + type(exc).__name__
    return "", failure or "target_release_not_found_in_current_feed"


def _export_pv_crosscheck(raw: str, month: str, products: dict) -> dict:
    """Independent presentation of the same customs data, not independent raw observations."""
    month_en = dt.date.fromisoformat(month + "-01").strftime("%b %Y")
    if "Korea Customs Service" not in _clean(raw):
        return {}
    rows = _export_pv_rows(raw)
    matched = {}
    for hs in ("8542321010", "8542323000", "8542321030"):
        p = products.get(hs)
        if not p:
            continue
        # Verify displayed customs growth rates; never mix displayed KRW levels
        # with the USD index. Match amount and price-per-weight rows separately.
        candidates = [row for row in rows if hs in row[0] and month_en in row[0] and len(row) >= 4]
        amount = [x for x in candidates if "export amount" in x[0].lower() and "per weight" not in x[0].lower()]
        unit = [x for x in candidates if "export price per weight" in x[0].lower()]
        try:
            if len(amount) == len(unit) == 1 and abs(_export_pv_num(amount[0][2])-p["value_yoy"]) <= 0.15 and abs(_export_pv_num(unit[0][2])-p["price_yoy"]) <= 0.15:
                matched[hs] = p
        except ValueError:
            pass
    return matched


def _export_pv_note(message: str) -> None:
    print("export_price_volume=" + message)
    if STATUS_PATH.exists():
        with STATUS_PATH.open("a", encoding="utf-8") as f:
            f.write("- 수출 가격·물량: " + message + "\n")


def _export_pv_alert(month: str, core: dict, official: str, source: str, initial: bool) -> str:
    q, p = core["quantity_yoy"], core["price_yoy"]
    qm, pm = core["quantity_mom"], core["price_mom"]
    lead = "가격 상승 중심" if p > max(q, 0) else ("물량 증가 중심" if q > max(p, 0) else "가격·물량 둔화 또는 혼재")
    lines = [EXPORT_PV_HEADER, f"기준월: {_export_pv_label(month)} · 한국 반도체 전체 · 잠정",
             "", f"<b>■ 핵심 판단: {lead}</b>",
             f"• 달러 수출금액지수: 전년 대비 {core['value_yoy']:+.1f}% / 전월 대비 {core['value_mom']:+.1f}%",
             f"• 수출물량지수: {core['quantity_level']:.1f} · 전년 대비 {q:+.1f}% / 전월 대비 {qm:+.1f}%",
             f"• 역산 달러가격지수: {core['price_level']:.1f} · 전년 대비 {p:+.1f}% / 전월 대비 {pm:+.1f}%",
             "• 지수 기준 2020년 평균=100. 가격은 동일 통계의 달러금액지수÷물량지수×100. 물량은 직접 측정한 칩·비트 출하량이 아님."]
    if "previous_quantity_yoy" in core and "previous_price_yoy" in core:
        lines += [f"• 전년비 전월→당월: 물량 {core['previous_quantity_yoy']:+.1f}% → {q:+.1f}%; 가격 {core['previous_price_yoy']:+.1f}% → {p:+.1f}%."]
    if pm < 0 and qm <= 0:
        lines += ["• 전월비 가격·물량 동반 감소: 수요 둔화 가능성. 조업일수·계절성 및 계약가·재고·기업 출하로 재확인."]
    elif pm < 0 and qm > 0:
        lines += ["• 전월비 가격 하락·물량 증가: 가격 정상화 또는 제품 구성 변화 가능성. 이익률과 실제 비트 수요 확인."]
    elif pm > 0 and qm < 0:
        lines += ["• 전월비 가격 상승·물량 감소: 단가가 매출을 지지하나 물량 약화 여부를 재고·실제 출하로 확인."]
    if initial:
        lines += ["", "• 제공 차트(2025년 9월=100, 2026년 10월 눈금 근사): 한국 반도체 가격 약 300·물량 약 115. 원계열·산식 미확인; 대만 집적회로 및 글로벌 메모리 비트 지표와 혼용 금지."]
    lines += ["", "<b>추적 지표</b>", "• DRAM·NAND 기업별 비트 출하, 평균판매단가, HBM 탑재용량·제품 구성, 재고, 실제 서버 구매량. 가격 인하로 절감된 클라우드 투자비가 추가 구매로 연결되는지 확인.",
              "• 공식 발표 페이지 확인 + 공개 재가공 표의 산식 검산. 한국은행 원 첨부표/API 수치 직접 대조 전.",
              f'• <a href="{html.escape(official, quote=True)}">한국은행 공식 발표</a> · <a href="{html.escape(source, quote=True)}">수치 재가공 표</a>']
    return "\n".join(lines)+"\n"


def _export_pv_product_alert(month: str, products: dict, source: str) -> str:
    names = {"8542321010": "DRAM", "8542323000": "HBM 등 복합구조칩", "8542321030": "플래시 메모리"}
    lines = [EXPORT_PV_PRODUCT_HEADER, f"기준월: {_export_pv_label(month)} · 전년 대비",
             "■ 수출액 / 중량 / 1kg당 단가 증가율", ""]
    for key, name in names.items():
        p = products[key]
        lines.append(f"• {name}({key}): {p['value_yoy']:+.1f}% / {p['quantity_yoy']:+.1f}% / {p['price_yoy']:+.1f}%")
    lines += ["", "■ 주의: 중량은 칩 수량·비트 출하와 다르며, 중량당 단가에는 고사양화·제품 구성 변화도 포함. 복합구조칩은 HBM 전용 통계가 아님.",
              "• 두 공개 재가공 경로의 동일 품목·월·수출액/중량당 단가 증가율 대조 및 곱셈 검산. 관세청 원자료 직접 검증 전.",
              f'• <a href="{html.escape(source, quote=True)}">품목 수출 재가공 표</a> · <a href="{EXPORT_PV_PRODUCT_CHECK}">보조 대조 자료</a>']
    return "\n".join(lines)+"\n"


def _stage_export_pv(source_errors: list[str], now: dt.datetime | None = None) -> bool:
    """Supplemental monthly evidence; never fail or acknowledge unrelated feeds."""
    now = now or dt.datetime.now(KST)
    month = (now.date().replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")
    previous = load_state()
    old = dict(previous.get(EXPORT_PV_STATE_KEY) or {})
    if old.get("month", "") > month:
        _export_pv_note("older_period_held")
        return False
    core_id = "kr-semiconductor-price-volume:" + month
    product_id = "kr-memory-customs-weight-value:" + month
    core_due = old.get("event_id") != core_id
    product_due = old.get("product_event_id") != product_id
    if not core_due and not product_due:
        return False
    official = old.get("official_release_url", "") if not core_due else ""
    if not official:
        official, status = _export_pv_bok_release(month)
        if not official:
            _export_pv_note(status + " (공식 미발표 확정 아님)")
            # A calendar rollover must not abandon a still-unacknowledged
            # prior release before the new month's official publication.
            fallback = _export_pv_prior(month)
            fallback_core = "kr-semiconductor-price-volume:" + fallback
            fallback_product = "kr-memory-customs-weight-value:" + fallback
            if (old.get("month", "") > fallback
                    or (old.get("event_id") == fallback_core
                        and old.get("product_event_id") == fallback_product)):
                return False
            earlier_url = old.get("official_release_url", "") if old.get("event_id") == fallback_core else ""
            if not earlier_url:
                earlier_url, earlier_status = _export_pv_bok_release(fallback)
                if not earlier_url:
                    _export_pv_note("prior_period_recovery_held:" + earlier_status)
                    return False
            month, official = fallback, earlier_url
            core_id, product_id = fallback_core, fallback_product
            core_due = old.get("event_id") != core_id
            product_due = old.get("product_event_id") != product_id
            _export_pv_note("recover_prior_unacknowledged_month:" + month)
    source, core, products = "", {}, {}
    problems = []
    for base in EXPORT_PV_TABLE_URLS:
        url = base + "?m=" + month
        try:
            core, products = _export_pv_parse(_export_pv_read(url), month)
            source = url
            break
        except Exception as exc:
            problems.append(type(exc).__name__ + ":" + str(exc)[:70])
    if not source:
        _export_pv_note("secondary_data_unavailable:"+";".join(problems))
        return False
    matched = {}
    if product_due:
        try:
            matched = _export_pv_crosscheck(_export_pv_read(EXPORT_PV_PRODUCT_CHECK), month, products)
        except Exception as exc:
            _export_pv_note("customs_secondary_crosscheck_access_error:" + type(exc).__name__)
        if len(matched) != 3:
            _export_pv_note("customs_secondary_crosscheck_incomplete; product figures held")
    product_ready = product_due and len(matched) == 3
    if not core_due and not product_ready:
        return False
    pending = dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior_alert = ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    record = dict(old)
    parts = [prior_alert] if prior_alert else []
    if core_due:
        record.update({"month": month, "event_id": core_id, "official_release_url": official,
                       "core": core, "source_url": source, "source_grade": "official_release_page_secondary_reproduced_indices",
                       "source_scope": "Korea_all_semiconductors_not_global_memory_bit_shipments"})
        parts.append(_export_pv_alert(month, core, official, source, not bool(old)))
    if product_ready:
        record.update({"product_event_id": product_id, "product_month": month, "products": matched,
                       "product_source_url": source, "product_crosscheck_url": EXPORT_PV_PRODUCT_CHECK,
                       "product_source_grade": "two_secondary_presentations_same_customs_upstream"})
        parts.append(_export_pv_product_alert(month, matched, source))
    pending[EXPORT_PV_STATE_KEY] = record
    pending["updated_at_kst"] = now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"] = "Independent export price-volume evidence only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    ALERT_PATH.write_text("\n".join(x.strip() for x in parts)+"\n", encoding="utf-8")
    _export_pv_note(f"pending_delivery:{month}:core={core_due}:products={product_ready}")
    return True



# CPU demand is a separate memory axis; CPU units are not servers or memory bits.
# Initial recovery uses dated public issuer material. New RSS searches continue
# after the historical baseline is acknowledged.
CPU_MEMORY_STATE_KEY = "server_cpu_memory_demand"
CPU_MEMORY_HEADER = "<b>[서버 CPU 수요 변화 — DDR5·LPDDR·기판 공급망]</b>"
CPU_DIGITIMES_URLS = (
    "https://search.digitimes.com.tw/research/report/?cat=ICD&cnlid=3&n=1&v=20261019-336",
    "https://www.digitimes.com.tw/research/report/?v=20261019-336",
    "https://www.digitimes.com.tw/research/search/?mode=2&query=CSP",
)
CPU_DIGITIMES_PRIOR_URLS = (
    "https://www.digitimes.com.tw/research/report/?v=20260723-223",
    "https://www.digitimes.com.tw/about_us/article.asp?news_key=1150023",
)
CPU_TREND_URL = "https://www.trendforce.com/presscenter/news/20261022-13279.html"
CPU_AMD_MEMORY_URL = "https://www.amd.com/en/blogs/2026/a-look-ahead--extending-server-energy-efficiency-with-lpddr5x-me.html"
CPU_AMD_CALL_URL = "https://www.fool.com/earnings/call-transcripts/2026/11/04/amd-amd-q3-2026-earnings-call-transcript/"


def _cpu_memory_candidate(item: dict) -> bool:
    """Narrowly include server-CPU supply/demand with a memory connection."""
    low = _clean(" ".join(str(item.get(k) or "") for k in ("title", "description"))).lower()
    server = any(x in low for x in ("server cpu", "server processor", "서버 cpu",
                 "서버용 cpu", "서버 프로세서", "伺服器cpu", "服务器cpu", "epyc"))
    scope = any(x in low for x in ("ddr5", "lpddr", "rdimm", "socamm", "abf",
                 "agentic ai", "head node", "host cpu", "에이전트", "메모리",
                 "기판", "memory", "載板", "载板", "記憶體", "存储"))
    material = any(x in low for x in ("shipment", "forecast", "production", "shortage",
                 "allocation", "capacity", "guidance", "demand", "delay", "출하", "전망",
                 "양산", "공급 부족", "공급부족", "수요", "증설", "出貨", "出货", "供不應求", "产能"))
    return bool(server and scope and material)


def _cpu_text(raw: str) -> str:
    import unicodedata
    return re.sub(r"(?<=\d),(?=\d)", "", unicodedata.normalize("NFKC", _clean(raw)).lower())


def _cpu_digitimes_verified(raw: str) -> bool:
    body = _cpu_text(raw)
    for match in re.finditer(r"2027年\s*伺服器\s*cpu\s*出貨(?:量)?\s*突破\s*5000\s*萬顆", body):
        section = body[max(0, match.start()-250):match.end()+1450]
        if (re.search(r"5260\s*萬顆", section) and re.search(r"年增\s*45\.7\s*%", section)
                and re.search(r"2026[-/.]10[-/.]19", section)
                and re.search(r"超微伺服器\s*cpu營收將超越英特爾", section)):
            return True
    return False


def _cpu_digitimes_prior_verified(raw: str) -> bool:
    body = _cpu_text(raw)
    return bool(re.search(r"2027年.{0,450}?4857\.4\s*萬顆", body)
                and re.search(r"2026(?:[-/.]0?7[-/.](?:23|29)|年7月(?:23|29)日)", body))


def _cpu_trend_verified(raw: str) -> bool:
    body = _cpu_text(raw)
    return bool(
        re.search(r"server cpu shipments.{0,160}?31\s*%.{0,100}?2026", body)
        and re.search(r"2027.{0,450}?server cpu shipments.{0,170}?more than 40\s*%", body)
        and re.search(r"1\s*:\s*8.{0,180}?1\s*:\s*2.{0,100}?1\s*:\s*1", body))


def _cpu_amd_memory_verified(raw: str) -> bool:
    body = _cpu_text(raw)
    return bool("ddr5 rdimm" in body and "mrdimm" in body
                and re.search(r"lpddr5x\s+socamm2.{0,420}?verano.{0,160}?2027", body))


def _cpu_amd_call_verified(raw: str) -> bool:
    body = _cpu_text(raw).replace("–", "-")
    return bool(re.search(r"server revenue to grow more than 70\s*%", body)
                and re.search(r"server revenue to double year(?:-|\s)over(?:-|\s)year in 2027", body)
                and re.search(r"more than 540 instance types", body)
                and re.search(r"more than 240.{0,45}?venice.{0,35}?platforms", body))


def _cpu_probe(urls: tuple[str, ...], verifier) -> tuple[str, str]:
    outcomes = []
    for url in urls:
        try:
            if verifier(_export_pv_read(url)):
                return url, "verified"
            outcomes.append("content_mismatch")
        except Exception as exc:
            outcomes.append("access_error:" + type(exc).__name__)
    return "", ";".join(outcomes)


def _cpu_baseline_story(item: dict) -> bool:
    """Do not mark exact known report reprints as generic news before typed ACK.
    A different release/report or a later revision remains eligible.
    """
    url = urllib.parse.urlparse(str(item.get("link") or ""))
    if url.hostname in ("www.digitimes.com.tw", "search.digitimes.com.tw"):
        if urllib.parse.parse_qs(url.query).get("v") in (["20261019-336"], ["20260723-223"]):
            return True
    if url.hostname == "www.trendforce.com" and url.path.rstrip("/") == urllib.parse.urlparse(CPU_TREND_URL).path.rstrip("/"):
        return True
    # Only exact source-dated reports; never suppress all CPU headlines.
    day = str(item.get("published_kst") or "")[:10]
    title = _cpu_text(str(item.get("title") or ""))
    return bool(
        (day == "2026-10-19" and re.search(r"2027年\s*伺服器\s*cpu\s*出貨(?:量)?\s*突破\s*5000\s*萬顆", title))
        or (day == "2026-10-22" and "server cpu shipments projected to grow over 40%" in title
            and "arm-based" in title))


def _stage_cpu_memory(source_errors: list[str], now: dt.datetime | None = None) -> bool:
    """Recover a dated CPU baseline independently; only ACK commits event keys.

    Partial source failure is logged, not treated as a release absence and not
    allowed to advance the affected report. Future discovery remains in RSS.
    """
    now = now or dt.datetime.now(KST)
    if not dt.date(2026, 12, 1) <= now.date() <= dt.date(2027, 1, 31):
        return False
    previous = load_state()
    old = dict(previous.get(CPU_MEMORY_STATE_KEY) or {})
    events = dict(old.get("events") or {})
    additions = []
    sections = []
    specs = (
        ("digitimes_20261019", CPU_DIGITIMES_URLS, _cpu_digitimes_verified),
        ("trendforce_20261022", (CPU_TREND_URL,), _cpu_trend_verified),
        ("amd_memory_20260406", (CPU_AMD_MEMORY_URL,), _cpu_amd_memory_verified),
        ("amd_call_20261103", (CPU_AMD_CALL_URL,), _cpu_amd_call_verified),
    )
    for key, urls, verifier in specs:
        if key in events:
            continue
        url, status = _cpu_probe(urls, verifier)
        if not url:
            note = f"cpu_memory_source_held:{key}:{status}"
            print(note)
            if STATUS_PATH.exists():
                with STATUS_PATH.open("a", encoding="utf-8") as f:
                    f.write("- CPU 감시 원천 검증 보류(미발표 확정 아님): " + note + "\n")
            continue
        entry = {"source_url": url}
        if key == "digitimes_20261019":
            prior_url, prior_status = _cpu_probe(CPU_DIGITIMES_PRIOR_URLS, _cpu_digitimes_prior_verified)
            entry.update({"report_date": "2026-10-19", "source_grade": "publisher_public_excerpt_not_paid_report",
                          "forecast_year": 2027, "global_server_cpu_units": 52600000, "yoy_pct": 45.7,
                          "prior_report_date": "2026-07-23", "prior_reported_units": 48574000,
                          "prior_verified_units": 48574000 if prior_url else None,
                          "amd_intel_revenue_crossover": "publisher_forecast_not_actual",
                          "arm_shipment_growth_pct_rounded": 79})
            if prior_url:
                entry["prior_source_url"] = prior_url
                entry["revision_pct"] = round((52600000/48574000-1)*100, 2)
                compare = ("• 7월 23일 기존 전망 4,857.4만개 → 10월 19일 5,260만개(+402.6만개, +8.3%). "
                           f'<a href="{html.escape(prior_url, quote=True)}">이전 공개 전망</a>')
            else:
                entry["prior_source_status"] = prior_status
                compare = "• 7월 기존 공개 전망 4,857.4만개는 이번 운영 조회에서 독립 재확인하지 못함."
            sections += ["", "<b>① 디지타임즈 — 2027년 서버 CPU 출하 전망(10/19)</b>",
                         "• 5,260만개, 전년 대비 +45.7%. CPU 칩 개수이며 서버 대수·메모리 비트 출하량이 아님.",
                         compare, "• AMD 서버 CPU 매출의 인텔 추월 및 Arm CPU 출하 +79%는 연구 전망, 확정 실적 아님.",
                         "• 수요원: 에이전트형 AI, AI 서버 증설, 클라우드 자체 CPU, 범용 서버 교체.",
                         f'• <a href="{html.escape(url, quote=True)}">디지타임즈 공개 요약</a> (유료 원표 미열람)']
        elif key == "trendforce_20261022":
            entry.update({"report_date": "2026-10-22", "source_grade": "publisher_release",
                          "cpu_units_growth_2026_yoy_pct": 31, "cpu_units_growth_2027_yoy_lower_bound_pct": 40,
                          "2027_growth_strictly_above_bound": True, "cpu_to_accelerator_ratio_old": "1:8",
                          "cpu_to_accelerator_ratio_scenarios": ["1:2","1:1"]})
            sections += ["", "<b>② 트렌드포스 — CPU 수요 증가(10/22)</b>",
                         "• 서버 CPU 출하: 2026년 +31% → 2027년 +40% 초과(전년 대비 전망).",
                         "• CPU:GPU/ASIC 구성비 기존 1:8 → 1:2 또는 1:1 가능. 구성 전망이지 모든 서버의 확정 사양 아님.",
                         f'• <a href="{html.escape(url, quote=True)}">트렌드포스 공식 발표</a>']
        elif key == "amd_memory_20260406":
            entry.update({"report_date": "2026-04-06", "source_grade": "amd_official_product_roadmap",
                          "verano_lpddr5x_socamm2_target_year": 2027,
                          "epyc_6th_gen_memory_options": ["DDR5 RDIMM","MRDIMM","LPDDR5X SOCAMM2"],
                          "product_stage": "planned_support_not_confirmed_module_shipments"})
            sections += ["", "<b>③ AMD — CPU용 메모리 규격(4/6 공식 계획)</b>",
                         "• 6세대 EPYC는 DDR5 RDIMM·MRDIMM 지원, Verano는 2027년 LPDDR5X SOCAMM2 지원 계획.",
                         "• 기존 서버용 DDR5와 저전력 모듈 수요를 구분. 실제 채택량·공급사·용량은 미확인.",
                         f'• <a href="{html.escape(url, quote=True)}">AMD 공식 메모리 기술 자료</a>']
        else:
            entry.update({"report_date": "2026-11-03", "source_grade": "public_earnings_call_transcript_relay",
                          "server_revenue_growth_2027_previous_over_pct": 70,
                          "server_revenue_growth_2027_new_approx_pct": 100,
                          "turin_cloud_instance_types_over": 540, "venice_platform_commitments_over": 240,
                          "scope": "company_server_revenue_guidance_not_units_or_contracts"})
            sections += ["", "<b>④ AMD — 3분기 실적 설명회(11/3)</b>",
                         "• 2027년 서버 매출 성장률 기존 +70% 초과 → 약 +100% 회사 전망.",
                         "• Turin 클라우드 인스턴스 유형 540개 초과, Venice 파트너 플랫폼 약정 240개 초과. 고객·판매 대수와 구분.",
                         f'• <a href="{html.escape(url, quote=True)}">실적 설명회 공개 인용</a>']
        events[key] = entry
        additions.append(key)
    if not additions:
        return False
    record = dict(old)
    record.update({"events": events, "scope": "server_cpu_units_and_memory_attachment_not_memory_bit_forecast"})
    if "provided_abf_area_multiple_max" not in old:
        record.update({"provided_abf_area_multiple_max": 4, "confirmed_abf_area_multiple": None,
                       "abf_area_evidence": "user_memo_product_and_comparison_unverified"})
        sections += ["", "<b>기판 병목 — 검증 보류</b>",
                     "• AMD 차세대 고다층 ABF 기판 소요 면적 최대 4배(제공 메모)는 모델·비교 기준·단위 독립 확인 전. 면적×층수·수율·총 수요 증가와 혼용 금지.",
                     "• 2027년 기판 부족 가능성은 공급·납기·양산 실적으로 추적하며, 4배를 확정 기준선으로 사용하지 않음."]
    sections += ["", "<b>메모리 연결·조기경보</b>",
                 "• CPU 칩 출하 → 서버 종류·소켓 수 → DDR5/LPDDR 모듈 수·용량 → 실제 비트 출하 및 주문. CPU당 HBM 탑재를 가정하지 않음.",
                 "• CPU·기판 공급, 실제 서버 양산, DDR5/LPDDR 가격·재고·납기, 고객의 모듈 채택과 용량 변경을 추적.",
                 "• 과거 전망의 기준선 보강이며 오늘 새로 발표된 수치가 아님. 기존 GPU·HBM·수출 가격/물량 감시 유지."]
    pending = dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior_alert = ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[CPU_MEMORY_STATE_KEY] = record
    pending["updated_at_kst"] = now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"] = "CPU source-verified baseline only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    body = CPU_MEMORY_HEADER + "\n기존 자료 재확인·누락 기준선 보강\n" + "\n".join(sections) + "\n"
    ALERT_PATH.write_text((prior_alert+"\n<<<TELEGRAM_MESSAGE_BREAK>>>\n" if prior_alert else "")+body, encoding="utf-8")
    print("cpu_memory_pending_delivery:" + ",".join(additions))
    if STATUS_PATH.exists():
        with STATUS_PATH.open("a", encoding="utf-8") as f:
            f.write("- CPU 기준선 전송 대기: "+",".join(additions)+"\n")
    return True



# GPU rental pressure is a leading memory-demand risk, not a DRAM price quote.
# Separate attributed market reports from settled transaction benchmarks.
GPU_RENTAL_STATE_KEY = "gpu_rental_memory_watch"
GPU_RENTAL_REPORT_ID = "gpu-rental-server-supply-20261130-information-v1"
GPU_RENTAL_REPORT_HEADER = "<b>[GPU 임대료·서버 공급 — 메모리 수요 선행경보]</b>"
GPU_RENTAL_INDEX_HEADER = "<b>[GPU 실제 임대 거래지수 — 모델별 수급 변화]</b>"
GPU_RENTAL_SUPPLEMENT_HEADER = "<b>[GPU 수급 추가 경보 — 판매 제안·계약 취소·경매]</b>"
GPU_RENTAL_SUPPLEMENT_URLS = (
    "https://www.tradingview.com/news/binance_news%3A1f4a79a5a094b%3A0-nvidia-chip-demand-tested-as-server-inventories-build-and-rental-prices-fall/",
    "https://www.bitget.com/news/detail/12560606220675",
    "https://ec.ltn.com.tw/amp/article/breakingnews/5659014",
)
GPU_RENTAL_ORACLE_URL = "https://www.investing.com/news/stock-market-news/oracle-abandons-7-billion-tencent-ai-deal-under-trump-pressure-4997414"
GPU_RENTAL_AUCTION_URL = "https://compute.exchange/blogs/how-the-gtc-dc-capacity-auction-works"
GPU_RENTAL_FEATHERLESS_URL = "https://finance.yahoo.com/technology/ai/articles/cracks-reportedly-appear-nvidia-chip-222715186.html"
GPU_RENTAL_ARTICLE_URL = "https://www.aitimes.com/news/articleView.html?idxno=217980"
GPU_RENTAL_REPORT_URLS = (
    GPU_RENTAL_ARTICLE_URL,
    "https://www.theinformation.com/articles/nvidias-next-test-servers-pile-up-rental-rates-slide",
    "https://www.yna.co.kr/view/AKR20261201061500009",
    "https://www.tradingview.com/news/binance_news%3A1f4a79a5a094b%3A0-nvidia-chip-demand-tested-as-server-inventories-build-and-rental-prices-fall/",
)
GPU_RENTAL_RULE_URL = "https://www.govinfo.gov/content/pkg/FR-2026-11-19/html/2026-23529.htm"
GPU_RENTAL_INDEX_URL = "https://data.ornn.com/gpu-cloud-price-comparison"
GPU_RENTAL_MODELS = {"NVIDIA H100 SXM":"H100 SXM", "NVIDIA H200":"H200",
                     "NVIDIA B200":"B200", "NVIDIA B300":"B300"}


def _gpu_rental_candidate(item: dict) -> bool:
    low = _clean(" ".join(str(item.get(k) or "") for k in ("title","description"))).lower()
    accelerator = any(x in low for x in ("gpu", "blackwell", "b200", "b300", "h200", "블랙웰", "ai 서버"))
    rental_or_delivery = any(x in low for x in ("rental rate", "rental price", "gpu rental", "compute capacity",
                           "server lead time", "gpu server", "임대료", "임대 가격", "임대가",
                           "서버 납기", "유휴 용량", "컴퓨팅 용량", "서버 주문"))
    change = any(x in low for x in ("discount", "fall", "declin", "drop", "cut", "rise", "surge",
                  "cancel", "resale", "resell", "oversupply", "shortage", "utilization",
                  "faster delivery", "remote access", "하락", "할인", "상승", "급등", "취소", "재판매",
                  "공급과잉", "공급 부족", "납기 단축", "가동률", "원격 접근"))
    infrastructure = any(x in low for x in ("server", "cloud", "data center", "compute", "blackwell",
                           "b200", "b300", "h200", "서버", "데이터센터", "클라우드", "컴퓨팅", "블랙웰"))
    auction_result = (accelerator and ("compute exchange" in low or "haight street compute" in low)
                      and any(x in low for x in ("auction results", "auction closed", "cleared at", "matched volume", "matched nodes")))
    return bool((accelerator and rental_or_delivery and change and infrastructure) or auction_result)


def _gpu_rental_story(item: dict) -> bool:
    u = urllib.parse.urlparse(str(item.get("link") or ""))
    for known in GPU_RENTAL_REPORT_URLS + GPU_RENTAL_SUPPLEMENT_URLS + (GPU_RENTAL_FEATHERLESS_URL,):
        k = urllib.parse.urlparse(known)
        if (u.hostname == k.hostname and u.path.rstrip("/") == k.path.rstrip("/")
                and (not k.query or urllib.parse.parse_qs(u.query).get("idxno") == ["217980"])):
            return True
    day = str(item.get("published_kst") or "")[:10]
    title = _clean(str(item.get("title") or "")).lower()
    if not "2026-11-30" <= day <= "2026-12-02":
        return False
    return bool(("nvidia" in title or "엔비디아" in title)
                and any(x in title for x in ("unsold servers","servers pile up","servers are piling up",
                       "server inventories build","미판매 서버","서버 재고"))
                and any(x in title for x in ("rental rate","rental price","임대료","임대가")))


def _gpu_rental_report_verified(raw: str) -> bool:
    low = _cpu_text(raw).replace("–","-").replace("—","-").replace("∼","~")
    # Require the same episode's distinct multi-year, dated spot and cluster
    # figures. A headline alone or the earlier Nov25 report cannot satisfy it.
    long_term = bool(re.search(r"30\s*%?\s*(?:to|[-~])\s*40\s*%",low))
    term = any(x in low for x in ("multiyear","multi-year","다년 계약","장기 계약","장기 임대"))
    decline = re.search(r"(?<![\d.])8\.8\s*%",low) is not None and bool(re.search(r"(?:nov(?:ember)?\.?\s*8\b.{0,100}?(?:nov(?:ember)?\.?\s*)?24\b|11월\s*8일.{0,60}?24일)",low))
    small_cluster = bool(re.search(r"(?:spacex|스페이스x).{0,1000}",low)) and bool(
        re.search(r"30\s*%.{0,230}?(?:smaller clusters|small clusters|소규모 클러스터)|(?:smaller clusters|small clusters|소규모 클러스터).{0,230}?30\s*%",low))
    sales = any(x in low for x in ("faster delivery","delivery timelines","납기 단축","납품 기간")) and any(x in low for x in ("discount","lower prices","할인"))
    return bool(long_term and term and decline and small_cluster and sales
                and any(x in low for x in ("nvidia","엔비디아")))


def _gpu_rental_rule_verified(raw: str) -> bool:
    low = _cpu_text(raw)
    return bool("addressing remote access to advanced semiconductors" in low
                and re.search(r"(?:rule is effective|effective date:).{0,70}november 19, 2026",_clean(raw).lower())
                and re.search(r"prior to the publication date.{0,350}obtain a license.{0,55}90 days",low)
                and "macau" in low and "country group d:5" in low)


def _gpu_rental_report_probe() -> tuple[dict | None,str]:
    problems=[]
    for url in GPU_RENTAL_REPORT_URLS:
        try:
            raw=_export_pv_read(url)
            if not _gpu_rental_report_verified(raw):
                problems.append("body_mismatch")
                continue
            low=_cpu_text(raw).replace("–","-").replace("—","-")
            record={"event_id":GPU_RENTAL_REPORT_ID,"report_date":"2026-11-30",
                    "source_url":url,"source_grade":"attributed_market_report_not_company_order_data",
                    "new_multiyear_rental_decline_pct":[30,40],
                    "b200_reported_change_pct":-8.8,"b200_reported_interval":["2026-11-08","2026-11-24"],
                    "spacex_small_cluster_quote_change_pct_approx":-30,
                    "server_discount_shorter_lead_time":"reported_not_industrywide",
                    "drivers_reported":["china_capacity_resale","financing_cost","power","data_center_delay"],
                    "production_cut_confirmed":False,"official_regulation_verified":False}
            if re.search(r"three to five years|three-to-five-year|3\s*[-~]\s*5년",low) and re.search(r"(?:up to|최대)\s*20\s*%",low):
                record["featherless_new_lease_discount_max_pct_reported"]=20
            try:
                if _gpu_rental_rule_verified(_export_pv_read(GPU_RENTAL_RULE_URL)):
                    record.update({"official_regulation_verified":True,"rule_effective":"2026-11-19",
                                   "existing_covered_service_license_days":90,"rule_source_url":GPU_RENTAL_RULE_URL})
                else:
                    record["rule_status"]="official_body_mismatch"
            except Exception as exc:
                record["rule_status"]="official_access_error:"+type(exc).__name__
            return record,"verified"
        except Exception as exc:
            problems.append("access_error:"+type(exc).__name__)
    return None,";".join(problems) or "no_verified_body"


def _gpu_rental_parse_index(raw: str, now: dt.datetime) -> dict:
    """Parse only the official executed-price table, with same dated rows.

    Do not substitute advertised rates, month-end changes, or stale data.
    """
    plain=_clean(raw).lower()
    if "ornn compute price index" not in plain or "executed" not in plain or "not provider quotes" not in plain:
        raise ValueError("wrong_index_definition")
    rows=_export_pv_rows(raw)
    if not any(len(row)>=8 and "settled usd/gpu-hour" in row[2].lower()
               and row[6].lower()=="7-day" and row[7].lower()=="30-day" for row in rows):
        raise ValueError("missing_exact_index_table")
    models={}
    dates=set()
    for source_name,name in GPU_RENTAL_MODELS.items():
        found=[row for row in rows if len(row)>=8 and row[0].strip()==source_name]
        if len(found)!=1:
            raise ValueError("missing_or_duplicate_model:"+name)
        row=found[0]
        m=re.fullmatch(r"\$\s*([\d,]+(?:\.\d+)?)\s+([A-Za-z]+ \d{1,2}, \d{4})",row[2].strip())
        if not m:
            raise ValueError("missing_settle_date:"+name)
        day=dt.datetime.strptime(m.group(2),"%B %d, %Y").date()
        price=float(m.group(1).replace(",",""))
        daily=_export_pv_num(row[3].strip().lstrip("$"))
        monthly=_export_pv_num(row[4].strip().lstrip("$"))
        if not 0<price<1000 or abs(daily-price*24)>max(0.12,daily*.001) or abs(monthly-price*720)>max(1,monthly*.001):
            raise ValueError("unit_or_cost_identity:"+name)
        changes=[]
        for cell in row[5:8]:
            if not cell.strip().endswith("%"):
                raise ValueError("invalid_percent_unit:"+name)
            value=_export_pv_num(cell)
            if not -100<value<=1000:
                raise ValueError("invalid_percent_range:"+name)
            changes.append(value)
        dates.add(day)
        models[name]={"usd_per_gpu_hour":price,"one_day_pct":changes[0],
                      "seven_day_pct":changes[1],"thirty_day_pct":changes[2]}
    if len(dates)!=1:
        raise ValueError("mixed_settlement_dates")
    day=next(iter(dates))
    age=(now.astimezone(ZoneInfo("America/New_York")).date()-day).days
    if not 0<=age<=3:
        raise ValueError("stale_or_future_settlement")
    return {"settlement_date":day.isoformat(),"models":models,"source_url":GPU_RENTAL_INDEX_URL,
            "source_grade":"publisher_executed_transaction_index","unit":"USD_per_GPU_hour",
            "scope":"ornn_sample_not_all_gpu_contracts"}


def _gpu_rental_index_changes(old: dict,new: dict) -> list[str]:
    if not old:
        return ["최초 거래지수 기준선"]
    if new["settlement_date"]<str(old.get("settlement_date","")):
        raise ValueError("older_settlement")
    reasons=[]
    for name,row in new["models"].items():
        before=old.get("models",{}).get(name)
        if not before:
            reasons.append(name+" 신규 지수")
            continue
        for field,label in (("seven_day_pct","7일"),("thirty_day_pct","30일")):
            a,b=float(before[field]),float(row[field])
            # New material axis only: enter ±10%, exit to ±5% or less,
            # or a further 10 percentage point move. No daily noise alerts.
            entry=(abs(a)<10 and abs(b)>=10)
            recovery=(a<=-10 and b>=-5) or (a>=10 and b<=5)
            extension=(abs(b-a)>=10 and max(abs(a),abs(b))>=10)
            if entry or recovery or extension:
                reasons.append(f"{name} {label} {a:+.1f}% → {b:+.1f}%")
    if reasons and new["settlement_date"]==old.get("settlement_date"):
        reasons.insert(0,"동일 관측일 중요 정정")
    return reasons


def _gpu_rental_report_alert(record: dict) -> str:
    lines=[GPU_RENTAL_REPORT_HEADER,"보도 기준: 2026년 11월 30일 미국시간(12월 1일 한국 보도)",
           "", "<b>① 임대가격·실제 주문의 변화</b>",
           "• 일부 신규 다년 GPU 임대계약: 최근 약 2주 30~40% 하락(시장 참여자 인용, 기존 계약 전체 아님).",
           "• B200 임대 지수: 11월 8일→24일 -8.8%(당시 보도 수치, 현재값 아님).",
           "• 스페이스X 소규모 Blackwell 클러스터 시간당 임대 견적: 기존 대비 약 -30%(대형 계약·실제 체결가와 구분).",
           "• 서버 할인·납기 단축 및 일부 중국향 예약 용량 취소·재판매 보도. 신규 주문·인도·매출·생산 감축은 별개이며 전체 공급과잉 확정 아님.",
           "", "<b>② 원인과 메모리 연결</b>",
           "• 중국 원격 이용 규제, 유휴 GPU 재판매, 금융비용 상승, 전력·데이터센터 건설 지연.",
           "• 임대료 하락→가동률/현금흐름 악화→신규 GPU 서버 발주 감소→HBM·서버 DRAM·기업용 SSD 수요 둔화 가능성.",
           "• 반대 경로: 가격 인하로 신규 수요가 늘거나 기존 예약 용량을 다른 고객이 흡수할 수 있음. 실제 생산·구매 감소 확인 전 단정 금지."]
    if "featherless_new_lease_discount_max_pct_reported" in record:
        lines.append("• Featherless AI: B200·B300 신규 3~5년 임대 협상에서 10월 평균 대비 최대 20% 할인 보도.")
    if record.get("official_regulation_verified"):
        lines+=["", "<b>③ 규제 적용 범위 — 공식 문서 확인</b>",
                "• 11월 19일 발효. 중국 등 규제 대상 기업에 일정 규모 이상 컴퓨팅을 제공하던 기존 서비스는 90일 내 허가 취득 절차 적용. 모든 기존 계약 즉시 취소 아님.",
                f'• <a href="{GPU_RENTAL_RULE_URL}">미국 연방관보 2026-23529</a>']
    else:
        lines.append("• 11월 19일 규제 발효 보도. 기존 서비스의 구체적 허가 적용 범위는 운영 조회에서 공식 본문 검증 보류.")
    lines+=["", "<b>확인 수준</b>",
            "• 시장 참여자·언론 보도 기준. 임대 제안과 실제 거래, 가동률, 확정 장기약정, GPU 생산 감축 구분.",
            f'• <a href="{html.escape(record["source_url"],quote=True)}">검증한 보도 본문</a> · <a href="{GPU_RENTAL_ARTICLE_URL}">사용자 제공 기사</a>']
    return "\n".join(lines)


def _gpu_rental_index_alert(old: dict,new: dict,reasons: list[str]) -> str:
    lines=[GPU_RENTAL_INDEX_HEADER,"관측일: "+new["settlement_date"]+" (미 동부시간 일일 정산)",
           "■ 모델별 실제 임대 거래가격 · GPU 1개·1시간당 / 최근 7일 / 최근 30일"]
    for name,row in new["models"].items():
        lines.append(f"• {name}: {row['usd_per_gpu_hour']:.2f}달러 / {row['seven_day_pct']:+.1f}% / {row['thirty_day_pct']:+.1f}%")
    lines+=["","■ 새 변화: "+"; ".join(reasons),
            "• 신규 감시 기준: 7일·30일 변동률 ±10% 진입, 기존 ±10% 구간의 ±5% 이내 회복/반전, 또는 10%p 이상 유의미한 변화.",
            "• 거래가중 표본 지수이며 업체별 호가·신규 장기계약·기존 계약·전체 시장 가동률과 다름.",
            "• GPU 모델별 수급 차이, 반등 여부, 신규 발주·재고·납기·고객 확보·전원 인가를 함께 추적.",
            f'• <a href="{GPU_RENTAL_INDEX_URL}">Ornn 공식 거래지수(출처·관측일)</a>']
    return "\n".join(lines)



def _gpu_rental_extra_facts(raw: str) -> dict:
    """Match source-specific claims; participant ratios are not capacity or fills."""
    low = _cpu_text(raw).replace("–","-").replace("—","-").replace("~","-")
    facts={}
    if "haight street compute" in low and (
        re.search(r"(?:sellers.{0,50}?(?<![\d.])59\s*%|(?<![\d.])59\s*%.{0,35}?sellers)",low)
        and re.search(r"(?:buyers.{0,50}?(?<![\d.])23\s*%|(?<![\d.])23\s*%.{0,35}?buyers)",low)
        or (re.search(r"(?<![\d.])59\s*%.{0,12}?賣方",low) and re.search(r"買方.{0,12}?(?<![\d.])23\s*%",low))
    ):
        facts["haight_participants"]={"seller_pct":59,"buyer_pct":23,"other_pct_calculated":18,
                                    "seller_to_buyer_ratio":round(59/23,2),"denominator":"event_attendees_not_trade_volume"}
    if all(x in low for x in ("b200","b300","rubin")) and (
        re.search(r"8\s*(?:to|-)\s*10\s*(?:proactive\s+)?(?:offers|quotes)",low)
        and re.search(r"(?:one|1)\s*(?:or|to|-)\s*(?:two|2)\s*(?:offers|quotes).{0,30}?(?:month|monthly)",low)
        or (re.search(r"8\s*至\s*10份報價",low) and re.search(r"每個月.{0,25}?一、兩份",low))
    ):
        facts["server_offer_frequency"]={"previous_per_month":[1,2],"recent_per_week":[8,10],
                                       "models":["B200","B300","Vera Rubin"],"scope":"one_cloud_executive_not_marketwide"}
    if "rubin" in low and (re.search(r"(?:no earlier than|until|earliest).{0,45}?july.{0,180}?february",low)
                           or re.search(r"隔年7月.{0,100}?隔年2月",low)):
        facts["rubin_delivery_offer"]={"old_month":"2027-07","new_month":"2027-02","months_earlier":5,
                                      "stage":"seller_offer_not_confirmed_delivery"}
    if ("southeast asian data centers" in low or "東南亞資料中心" in low) and (
        re.search(r"10\s*%?\s*(?:to|-|至)\s*15\s*%.{0,160}?(?:half|近半)",low)
    ) and any(x in low for x in ("chip sales revenue","chip sales","晶片銷售收入")):
        facts["sea_chip_revenue_exposure"]={"southeast_asia_chip_sales_pct":[10,15],
                                          "china_end_customer_share_approx_pct":50,"implied_total_chip_sales_pct":[5,7.5],
                                          "scope":"employee_estimate_not_company_disclosure_or_loss"}
    if all(x in low for x in ("spacex","anthropic","google")) and re.search(
            r"90\s*days.{0,35}?(?:notice|advance notice)|90[- ]day.{0,25}?notice",low) and any(
            x in low for x in ("initial commitment","initial period","initial term")):
        facts["spacex_contract_flexibility"]={"customers":["Anthropic","Google"],"notice_days":90,
                                             "stage":"reported_option_after_initial_commitment_not_exercised"}
    if "featherless ai" in low and all(x in low for x in ("b200","b300")) and re.search(
            r"three[- ]to[- ]five[- ]year|three to five years|3\s*-\s*5년",low) and re.search(
            r"(?:up to|as much as|최대)\s*20\s*%",low) and ("october" in low or "10월" in low) and "october 2024" not in low:
        facts["featherless_lease"]={"models":["B200","B300"],"term_years":[3,5],"discount_max_pct":20,
                                  "comparison":"October_average_reported","stage":"executive_reported_secured_lease"}
    if "greg brockman" in low and ("november 18" in low or "nov. 18" in low) and (
            "severely underbuilt" in low or "far from enough" in low):
        facts["demand_counterevidence"]={"statement_date":"2026-11-18","scope":"executive_view_not_measured_shortage"}
    return facts


def _gpu_rental_oracle_verified(raw: str) -> bool:
    low=_cpu_text(raw)
    return bool(all(x in low for x in ("oracle","tencent","100000","southeast asia","financial times","reuters"))
                and re.search(r"7\s*billion",low) and re.search(r"five[- ]year|5[- ]year",low)
                and re.search(r"cancel(?:ed|led)|abandon(?:ed|s)|scrapp(?:ed|ing)",low)
                and re.search(r"nov(?:ember)?\.?\s*0?4\b",low))


def _gpu_rental_auction_verified(raw: str) -> bool:
    low=_cpu_text(raw).replace(",","")
    return bool(all(x in low for x in ("compute exchange","b200","b300","december 2 2026",
                                       "april 1 2027","clearing price","matched"))
                and re.search(r"12\s*months|12[- ]month",low))


def _gpu_rental_supplement(old: dict, record: dict, now: dt.datetime) -> tuple[dict,str]:
    """ACK-gated independent additions. No repeat of the base report or index."""
    events=dict(old.get("supplement_events") or {})
    additions={}
    labels={
        "haight_participants":"• Haight Street Compute 행사 참가자: 판매자 59%, 구매자 23%, 나머지 18%(계산). 판매자/구매자 약 2.57배. 참가자 비중이지 GPU 수량·체결률 아님.",
        "server_offer_frequency":"• 한 클라우드 업체의 서버 판매 제안: 기존 월 1~2건 → 최근 1주 8~10건(B200·B300·Vera Rubin). 전체 시장 통계 아님.",
        "rubin_delivery_offer":"• 일부 Rubin 납품 제안: 2027년 7월 → 2월(5개월 단축). 확정 인도·생산 증가 아님.",
        "sea_chip_revenue_exposure":"• 엔비디아 칩 매출 중 동남아 데이터센터 10~15%, 그중 약 절반이 중국 최종 고객용이라는 관계자 추정. 단순 환산 5~7.5%, 실제 손실률·공식 공시 아님.",
        "spacex_contract_flexibility":"• SpaceX의 Anthropic·Google 계약: 초기 약정기간 이후 90일 전 통지 해지 가능하다는 보도. 실제 해지·미갱신과 구분.",
        "featherless_lease":"• Featherless AI B200·B300 신규 3~5년 임대계약: 10월 평균 대비 최대 20% 할인 확보라는 경영진 인용.",
        "demand_counterevidence":"• 반대 근거: 11월 18일 OpenAI Greg Brockman은 컴퓨팅 인프라가 부족하다고 평가. 경영진 견해이지 실측 공급부족량은 아님.",
        "oracle_tencent_cancellation":"• 오라클-텐센트: 5년 약 10만개 AI 칩 접근 계약, 추정 70억달러. 11월 4일 FT 인용 Reuters 철회 보도. 11월 19일 규제 발효 전 사건이며 양사 확인·실제 손실액 미확인.",
        "compute_exchange_auction_plan":"• 12월 2일 Compute Exchange B200·B300 12개월 임대계약 경매 예정(2027년 4월 1일 공급 시작). 체결가격·수량·체결률 공개 여부 추적; 발표 일정과 결과 구분.",
    }
    have_featherless="featherless_new_lease_discount_max_pct_reported" in (record.get("report") or {})
    wanted={k for k in list(labels)[:7] if k not in events and not(k=="featherless_lease" and have_featherless)}
    for url in (GPU_RENTAL_SUPPLEMENT_URLS+(GPU_RENTAL_FEATHERLESS_URL,)) if wanted else ():
        try:
            found=_gpu_rental_extra_facts(_export_pv_read(url))
            for key in list(wanted):
                if key in found:
                    additions[key]={**found[key],"source_url":url,"source_grade":"attributed_press_not_independent_original"}
                    wanted.remove(key)
            if not wanted:
                break
        except Exception as exc:
            print("gpu_rental_supplement_access_error:"+type(exc).__name__)
    if wanted:
        print("gpu_rental_supplement_unverified:"+",".join(sorted(wanted)))
    independent=(
        ("oracle_tencent_cancellation",GPU_RENTAL_ORACLE_URL,_gpu_rental_oracle_verified,
         {"reported_date":"2026-11-04","term_years":5,"chips_approx":100000,"usd_bn_estimate":7,
          "stage":"FT_report_relayed_by_Reuters_parties_unconfirmed_pre_rule","source_grade":"press_relay_not_company_confirmation"}),
        ("compute_exchange_auction_plan",GPU_RENTAL_AUCTION_URL,_gpu_rental_auction_verified,
         {"auction_date":"2026-12-02","delivery_start":"2027-04-01","term_months":12,
          "models":["B200","B300"],"stage":"official_plan_not_result","source_grade":"organizer_public_terms"}),
    )
    for key,url,verify,payload in independent:
        if key in events:
            continue
        try:
            if verify(_export_pv_read(url)):
                additions[key]={**payload,"source_url":url}
            else:
                print("gpu_rental_supplement_content_held:"+key)
        except Exception as exc:
            print("gpu_rental_supplement_access_held:"+key+":"+type(exc).__name__)
    if not additions:
        return events,""
    events.update(additions)
    lines=[GPU_RENTAL_SUPPLEMENT_HEADER,"11/30~12/1 보도 추가 확인 · 기존 가격 경보와 중복 제외",""]
    lines.extend(labels[k] for k in labels if k in additions)
    lines+=["","■ 감시: 판매 제안→입찰→실제 체결, 예약 용량 취소→재판매→대체 고객 확보·가동률→신규 서버 주문·HBM/DRAM/SSD 수요. 가격·수량·계약 단계 분리.",
            "• 같은 보도 재전재는 독립 원문 아님. 경매 조건은 주최사 자료."]
    for url in dict.fromkeys(x["source_url"] for x in additions.values()):
        lines.append(f'• <a href="{html.escape(url,quote=True)}">근거 자료</a>')
    return events,"\n".join(lines)


def _stage_gpu_rental(source_errors: list[str], now: dt.datetime | None=None) -> bool:
    now=now or dt.datetime.now(KST)
    previous=load_state()
    old=dict(previous.get(GPU_RENTAL_STATE_KEY) or {})
    record=dict(old)
    parts=[]
    if old.get("report_event_id")!=GPU_RENTAL_REPORT_ID and dt.date(2026,11,30)<=now.date()<=dt.date(2026,12,30):
        report,status=_gpu_rental_report_probe()
        if report:
            record.update({"report_event_id":GPU_RENTAL_REPORT_ID,"report":report})
            parts.append(_gpu_rental_report_alert(report))
        else:
            print("gpu_rental_report_held:"+status+" (새 사건 없음으로 처리하지 않음)")
    try:
        observation=_gpu_rental_parse_index(_export_pv_read(GPU_RENTAL_INDEX_URL),now)
        old_index=dict(old.get("index") or {})
        reasons=_gpu_rental_index_changes(old_index,observation)
        if reasons:
            signature=hashlib.sha256(json.dumps(observation,sort_keys=True).encode("utf-8")).hexdigest()[:16]
            key="ornn-ocpi:"+observation["settlement_date"]+":"+signature
            if key!=old.get("index_event_id"):
                record.update({"index_event_id":key,"index":observation})
                parts.append(_gpu_rental_index_alert(old_index,observation,reasons))
        else:
            print("gpu_rental_index_verified_no_material_change:"+observation["settlement_date"])
    except Exception as exc:
        # A failed read cannot become a quiet market result, nor invalidate
        # the independent verified report or earlier successful observations.
        print("gpu_rental_index_held:"+type(exc).__name__+":"+str(exc)[:100])
    if dt.date(2026,12,1)<=now.date()<=dt.date(2026,12,30):
        supplement_events,supplement_body=_gpu_rental_supplement(old,record,now)
        if supplement_body:
            record["supplement_events"]=supplement_events
            parts.append(supplement_body)
    if not parts:
        return False
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior_alert=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[GPU_RENTAL_STATE_KEY]=record
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"]="GPU rental independent evidence only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(([prior_alert] if prior_alert else [])+parts)+"\n",encoding="utf-8")
    print("gpu_rental_pending_delivery:report="+str(record.get("report_event_id")!=old.get("report_event_id"))+
          ":index="+str(record.get("index_event_id")!=old.get("index_event_id")))
    return True


def _semia_independent_chart_fallback(errors: list[str],
                                      now: dt.datetime | None = None) -> bool:
    """Send only the already-user-supplied scenario when unrelated RSS is 429.

    Never acknowledge new RSS items or other typed pricing states on incomplete
    ingestion. This does not weaken the ordinary fail-closed signal collector.
    """
    if not errors or not all(
        e.startswith(("ko:", "en:")) and "HTTP Error 429" in e for e in errors
    ):
        return False
    old = load_state()
    old_semia = dict(old.get("semianalysis_accelerator_revision") or {})
    receipt = dict(old.get("delivery_receipt") or {})
    valid_parent = (
        old_semia.get("fact_key") in (SEMIA_REVISED_EVENT, SEMIA_CONFIRMED_EVENT)
        and receipt.get("status") == "confirmed"
        and receipt.get("recipient_verified") is True
        and bool(receipt.get("message_ids"))
    )
    if not valid_parent or old_semia.get("capex_mix_id") == SEMIA_CAPEX_MIX_ID:
        return False
    now = now or dt.datetime.now(KST)
    if not dt.date(2026, 11, 17) <= now.date() <= dt.date(2026, 12, 17):
        return False
    _semia_capex_mix_regression()
    from fx_api import daily_krw
    q = daily_krw()  # No cached/stale exchange rate or unconverted send.
    alert = "\n".join(_semia_capex_mix_alert(float(q.rate))) + "\n"
    if "<b>[SemiAnalysis 40% 가정·전체 AI 설비투자 해석 보강]</b>" not in alert:
        raise RuntimeError("User-provided scenario alert missing; hold state")
    # Keep every old event and seen-item key unchanged. Stage only this
    # independent user-provided chart interpretation event for ACK-gated commit.
    staged = dict(old)
    semia = dict(old_semia)
    semia["capex_mix_id"] = SEMIA_CAPEX_MIX_ID
    staged["semianalysis_accelerator_revision"] = semia
    staged["updated_at_kst"] = now.isoformat(timespec="seconds")
    staged["rss_outage_note"] = "Google News HTTP 429; generic news not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True, exist_ok=True)
    PENDING_PATH.write_text(
        json.dumps(staged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    ALERT_PATH.write_text(alert, encoding="utf-8")
    if STATUS_PATH.exists():
        with STATUS_PATH.open("a", encoding="utf-8") as fd:
            fd.write(
                "\n- 예외 경보: 사용자 제공 차트 기반 40% 비중 시나리오만 분리 발송 대상"
                " · RSS 429 수집 미완료 · 다른 뉴스와 상태변화 미확정\n"
            )
    return True



# Same 12/1 KB report was delivered as several generic headlines. Keep
# historical acknowledgements; only recover the omitted verified details.
KB_DEC1_STATE_KEY = "kb_samsung_memory_20261201"
KB_DEC1_EVENT_ID = "kb-20261201-samsung-memory-supply-contract-detail-v1"
KB_DEC1_HEADER = "<b>[KB증권 메모리 수급·삼성 HBM — 12/1 세부 보강]</b>"
KB_DEC1_ORIGINAL = "https://www.digitimes.com.tw/tech/dt/n/shwnws.asp?id=776691"
KB_DEC1_SOURCES = (
    "https://www.hankyung.com/article/2026120106136",
    "https://www.etoday.co.kr/news/view/2654973",
    "https://biz.chosun.com/stock/stock_general/2026/12/01/5RQCJB7L4NDYLEX7WQFI5TXKHE/",
    "https://www.joongangenews.com/news/articleView.html?idxno=567888",
)
KB_DEC1_OFFICIAL_URLS = (
    "https://news.samsung.com/global/samsung-electronics-announces-third-quarter-2026-results",
    "https://news.samsung.com/kr/%EC%82%BC%EC%84%B1%EC%A0%84%EC%9E%90-2026%EB%85%84-3%EB%B6%84%EA%B8%B0-%EC%8B%A4%EC%A0%81-%EB%B0%9C%ED%91%9C",
)
KB_DEC1_PRIOR_OCT = "https://rdata.kbsec.com/pdf_data/20261019160450923K.pdf"
KB_DEC1_PRIOR_NOV = "https://rdata.kbsec.com/pdf_data/20261105145821057K.pdf"


def _is_kb_dec1_story(item: dict) -> bool:
    """Route the dated report family once; never suppress a changed forecast."""
    for link in (item.get("link"), item.get("direct_link")):
        u = urllib.parse.urlparse(str(link or ""))
        if ((u.hostname or "").lower().removeprefix("www.") == "digitimes.com.tw"
                and u.path.lower() == "/tech/dt/n/shwnws.asp"
                and urllib.parse.parse_qs(u.query).get("id") == ["776691"]):
            return True
        if any(u.hostname == urllib.parse.urlparse(s).hostname
               and u.path.rstrip("/") == urllib.parse.urlparse(s).path.rstrip("/")
               and urllib.parse.parse_qs(u.query).get("idxno") == urllib.parse.parse_qs(urllib.parse.urlparse(s).query).get("idxno")
               for s in KB_DEC1_SOURCES):
            return True
    day = str(item.get("published_kst") or item.get("published_at_kst") or "")[:10]
    if not "2026-12-01" <= day <= "2026-12-07":
        return False
    title = _clean(str(item.get("title") or "")).casefold().replace("％", "%")
    if re.search(r"정정|철회|하향|상향|변경|취소|공식\s*발표|correction|revis(?:ed|ion)|cancelled|撤回|下修|上修", title):
        return False
    if not re.search(r"(?<!\d)150\s*%", title) or "hbm" not in title:
        return False
    if "三星" in title and re.search(r"庫存|库存|供應短缺|供应短缺|漲價|涨价|漲150|涨150", title):
        return True
    if "삼성전자" not in title:
        return False
    return bool(("메모리" in title and re.search(r"공급\s*(?:부족|난)|수요\s*둔화", title))
                or (re.search(r"kb\s*(?:증권|證)", title, re.I) and "가격" in title)
                or ("주주환원" in title and ("쌍끌이" in title or "재평가" in title)))


def _kb_dec1_read(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0",
                                    "Accept":"text/html,application/xhtml+xml"})
    with urllib.request.urlopen(req, timeout=8) as response:
        final, expected = urllib.parse.urlparse(response.geturl()), urllib.parse.urlparse(url)
        if (final.scheme != "https" or (final.hostname or "").removeprefix("www.") != (expected.hostname or "").removeprefix("www.")
                or urllib.parse.unquote(final.path).rstrip("/") != urllib.parse.unquote(expected.path).rstrip("/")):
            raise ValueError("redirect_mismatch")
        raw = response.read(2_500_001)
        if len(raw) > 2_500_000:
            raise ValueError("oversize_body")
        charset = response.headers.get_content_charset() or "utf-8"
    body = raw.decode(charset, errors="replace")
    body = re.sub(r"<(?:script|style|noscript)\b[^>]*>.*?</(?:script|style|noscript)>", " ", body, flags=re.I|re.S)
    return _clean(body)


def _kb_dec1_body_verified(body: str) -> bool:
    low = _clean(body).casefold().replace("％", "%")
    if len(low) < 400 or not re.search(r"kb\s*증권|kb\s*證", low) or "김동원" not in low:
        return False
    if not re.search(r"2026[./-]\s*12[./-]\s*0?1|2026년\s*12월\s*1일|12월\s*1일", low):
        return False
    patterns = (
        r"재고.{0,35}?10\s*일\s*미만",
        r"(?:d램|dram|디램).{0,50}?50\s*%?\s*[~∼～–—-]\s*60\s*%",
        r"(?:낸드|nand).{0,50}?60\s*%?\s*[~∼～–—-]\s*70\s*%",
        r"32\s*%", r"(?:1[.]5\s*년|1\s*년\s*6\s*개월)", r"3\s*년\s*이상",
        r"최대\s*20\s*%", r"26\s*%",
        r"hbm4.{0,110}?(?:가격.{0,20}?협상|가격협상).{0,35}?(?:완료|마쳤)",
        r"150\s*%", r"(?:하반기.{0,45}?hbm4e|hbm4e.{0,45}?하반기)",
        r"10\s*(?:개사|개\s*고객|곳)", r"70\s*%",
        r"2028\s*[~∼～–—-]\s*2029\s*년|2028\s*년.{0,12}?2029\s*년",
    )
    return all(re.search(p, low, re.S) for p in patterns)


def _kb_dec1_official_verified(body: str) -> bool:
    low = _clean(body).casefold()
    return ("hbm4" in low and "2027" in low and
            (("demand" in low and "supply" in low and ("multi-year" in low or "long-term" in low))
             or ("수요" in low and "공급" in low and ("상회" in low or "공급제약" in low))))


def _kb_dec1_probe(read=None):
    read = read or _kb_dec1_read
    outcomes = []
    source = ""
    # Later Digitimes teaser is not enough to verify the complete report.
    for url in (KB_DEC1_ORIGINAL,) + KB_DEC1_SOURCES:
        try:
            if _kb_dec1_body_verified(read(url)):
                source = url
                break
            outcomes.append(("report", url, "body_unverified"))
        except Exception as exc:
            outcomes.append(("report", url, "access_error:"+type(exc).__name__))
    official = ""
    if source:
        for url in KB_DEC1_OFFICIAL_URLS:
            try:
                if _kb_dec1_official_verified(read(url)):
                    official = url
                    break
                outcomes.append(("official_context", url, "body_unverified"))
            except Exception as exc:
                outcomes.append(("official_context", url, "access_error:"+type(exc).__name__))
    return source, official, outcomes


def _kb_dec1_alert(source: str, official: str) -> str:
    return "\n".join((
        KB_DEC1_HEADER,
        "12/1 기존 헤드라인 발송에서 누락된 수급·계약 세부 보강(12/2 디지타임스는 동일 보고서 재인용)",
        "",
        "<b>① 메모리 공급 부족 — KB증권 분석</b>",
        "• 재고 10일 미만(사상 최저 수준이라는 추정; 대상·분모 미공개).",
        "• 고객 수요 충족률: D램 50~60% / 낸드 60~70%.",
        "• 2027년 D램 비트 공급 증가율 최대 +20% vs 수요 +26% → 성장률 격차 최소 6%p.",
        "• HBM 우선 배정: 전체 D램 생산능력의 32% 추정. 신규 팹 건설 1.5년 → 3년 이상.",
        "",
        "<b>② 삼성전자 가격·출하·계약</b>",
        "• 2027년 HBM4 가격 협상 완료로 파악. HBM 평균판매단가(ASP) 전년 대비 +150% 전망(2.5배).",
        "• 10/20 KB 전망 +100~150%, 11월 자료 +150% → 12/1 +150% 유지로 해석. 신규 +150% 상향이 아님(기존 공개자료 검색 문구 기준, 원표 미열람).",
        "• HBM4 동일 규격 확정 단가 인상률과 HBM 전체 혼합 ASP 전망은 분리; 단가·비교 제품·고객별 계약 조건 미공개.",
        "• 2027년 하반기 HBM4E 출하 확대 전망. 주요 고객 10개사 장기공급계약 체결로 파악; 기존·신규 생산능력의 70%까지 확대 계획(이미 체결된 70% 아님).",
        "",
        "<b>③ 수요·역풍</b>",
        "• 엔비디아 적층수 축소는 공급 제약 속 GPU 생산 확대 목적이라는 KB 해석; 2028~2029년 HBM 탑재량 증가 전망.",
        "• 재고·수요 충족률·실제 비트 공급·평균판매단가·최소구매 약정·고객 승인·HBM4E 수율/출하 추적. 납기 단축 원인과 주문 감소 구분.",
        "",
        "<b>확인 수준</b>",
        "• 12/1 KB증권 분석 인용 보도 본문 기준; 원 리서치 미열람, 동일 보고서 전재는 독립 근거 아님.",
        "• 삼성 10/29 공식 3분기 발표는 수요·공급 및 고부가 제품 확대 방향만 뒷받침; 개별 숫자 공식 확정 아님.",
        f'• <a href="{html.escape(source,quote=True)}">12/1 확인된 인용 보도</a> · <a href="{html.escape(KB_DEC1_ORIGINAL,quote=True)}">12/2 디지타임스</a>',
        f'• <a href="{html.escape(official,quote=True)}">삼성 공식 실적 발표</a> · <a href="{KB_DEC1_PRIOR_OCT}">10/20 KB 자료</a> · <a href="{KB_DEC1_PRIOR_NOV}">11월 KB 자료</a>',
    )) + "\n"


def _stage_kb_dec1(source_errors: list[str], now: dt.datetime | None = None) -> bool:
    now = now or dt.datetime.now(KST)
    if not dt.date(2026,12,1) <= now.date() <= dt.date(2026,12,30):
        return False
    previous = load_state()
    old = dict(previous.get(KB_DEC1_STATE_KEY) or {})
    if old.get("event_id") == KB_DEC1_EVENT_ID:
        return False
    source, official, outcomes = _kb_dec1_probe()
    if not source or not official:
        note = "kb_dec1_source_held:" + repr(outcomes)[:1600]
        print(note)
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a", encoding="utf-8") as f:
                f.write("- KB 12/1 원천 검증 보류(미발표·변화 없음 아님): " + note + "\n")
        return False
    pending = (dict(previous) if source_errors or not PENDING_PATH.exists()
               else json.loads(PENDING_PATH.read_text(encoding="utf-8")))
    prior = ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[KB_DEC1_STATE_KEY] = {
        **old, "event_id": KB_DEC1_EVENT_ID, "report_date":"2026-12-01",
        "source_url":source, "official_context_url":official,
        "source_grade":"attributed_press_body_verified_not_bank_original_or_issuer_numeric_confirmation",
        "inventory_days_upper_bound_exclusive":10, "inventory_population":"undisclosed",
        "dram_demand_fulfillment_pct":[50,60], "nand_demand_fulfillment_pct":[60,70],
        "2027_dram_bit_supply_growth_max_pct":20, "2027_dram_bit_demand_growth_pct":26,
        "hbm_dram_capacity_share_pct_reported":32,
        "fab_build_years_old":1.5, "fab_build_years_new_min":3,
        "samsung_hbm_blended_asp_2027_yoy_forecast_pct":150,
        "same_spec_hbm4_signed_unit_price_yoy_pct":None,
        "hbm4_price_stage":"analyst_reported_negotiation_completed",
        "hbm4e_shipments_expected":"2027H2", "lta_customers_reported":10,
        "lta_capacity_share_target_pct":70, "lta_capacity_share_signed_pct":None,
        "scope":"dated_analyst_report_detail_supplement_not_new_price_hike_or_confirmed_contract",
    }
    pending["updated_at_kst"] = now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"] = "KB independently attributed detail only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(([prior] if prior else [])+[_kb_dec1_alert(source,official).strip()])+"\n",encoding="utf-8")
    print("kb_dec1_pending_delivery=true")
    return True



# 11/30 GS investor feedback: one attributed report family, not a bank
# forecast or observed price. Never overwrite the existing structural model.
GS_FEEDBACK_STATE_KEY = "goldman_investor_feedback_20261130"
GS_FEEDBACK_EVENT_ID = "gs-hk-investor-feedback-20261130-price-elasticity-v1"
GS_FEEDBACK_HEADER = "<b>[메모리 가격 급락 위험·수요 탄력성 — GS 투자자 미팅]</b>"
GS_FEEDBACK_PRESS = (
    "https://www.fxbus.com/en/news/20261201134556554527.html",
    "https://www.aastocks.com/en/%28Z%28%27ontesting%3D%27zzzzz%605861479991%60%27%29%29/mobile/News.aspx?NewsID=NOW.1557404&NewsSource=HK6&NewsType=",
)
GS_FEEDBACK_RELAYS = (
    "https://theddari.com/trends/telegram/2559933064/4285",
    "https://theddari.com/en/trends/telegram/1192351807/55344",
)
GS_FEEDBACK_CONTEXT = "https://www.trendforce.com/research/download/RP261130EV"
GS_FEEDBACK_PRIOR = "https://www.newsquawk.com/headlines/market-analysis-recent-tech-rout-and-outlook-for-memory--semiconductors"


def _gs_elasticity_topic(blob: str) -> bool:
    low = _clean(blob).casefold()
    return (bool(re.search(r"goldman|g\s+sachs|골드만|고盛|高盛", low))
            and bool(re.search(r"memory|dram|nand|메모리|d램|낸드|記憶體|存储", low))
            and bool(re.search(r"price elasticity|elasticity of demand|memory content per|memory capacity per|가격\s*탄력|서버당.{0,24}(?:탑재|용량)|70\s*[%]?\s*[~∼～–—-]\s*80\s*%|需求弹性|需求彈性", low)))


def _is_gs_feedback_story(item: dict) -> bool:
    for link in (item.get("link"),item.get("direct_link")):
        u = urllib.parse.urlparse(str(link or ""))
        if (u.hostname or "").lower() == "www.aastocks.com" and urllib.parse.parse_qs(u.query).get("NewsID") == ["NOW.1557404"]:
            return True
        if any(u.hostname == urllib.parse.urlparse(v).hostname
               and u.path.rstrip("/") == urllib.parse.urlparse(v).path.rstrip("/")
               for v in (GS_FEEDBACK_PRESS[0],)+GS_FEEDBACK_RELAYS):
            return True
    day = str(item.get("published_kst") or item.get("published_at_kst") or "")[:10]
    if not "2026-11-30" <= day <= "2026-12-07":
        return False
    title = _clean(str(item.get("title") or "")).casefold()
    blob = title + " " + str(item.get("description") or "")
    if re.search(r"정정|철회|공식\s*발표|신규\s*계약|상향|하향|correction|revis(?:ed|ion)|actual contract|撤回|下修|上修", title):
        return False
    if not re.search(r"goldman|g\s+sachs|골드만|高盛|\bgs\b", blob, re.I):
        return False
    if not re.search(r"memory|dram|nand|메모리|記憶體|存储", blob, re.I):
        return False
    return bool(re.search(r"hong\s+kong|홍콩|香港|11/30", blob, re.I)
                and (re.search(r"investors?|투자자|미팅|feedback|cautious|投資者|投资者", blob, re.I)
                     or _gs_elasticity_topic(blob)))


def _gs_feedback_press_verified(body: str) -> bool:
    low = _clean(body).casefold()
    return (bool(re.search(r"2026[./-]12[./-]0?1|12/1/2026",low))
            and "goldman sachs" in low and "hong kong investors" in low
            and "memory" in low
            and ("price elasticity of demand" in low or "price elasticity" in low)
            and bool(re.search(r"underestimat",low))
            and bool(re.search(r"positive offset|offsetting effect|positive effect",low)))


def _gs_feedback_relay_verified(body: str) -> bool:
    low = _clean(body).casefold().replace("％","%")
    return (bool(re.search(r"2026[./-]\s*12[./-]\s*0?2|2026년\s*12월\s*2일",low))
            and bool(re.search(r"골드만|goldman",low))
            and bool(re.search(r"홍콩|hong kong",low))
            and bool(re.search(r"투자자|investors",low))
            and bool(re.search(r"20\s*%?\s*[~∼～–—-]\s*30\s*%",low))
            and bool(re.search(r"70\s*%?\s*[~∼～–—-]\s*80\s*%",low))
            and bool(re.search(r"탄력성|elasticity",low))
            and bool(re.search(r"서버당.{0,40}(?:용량|탑재)|탑재량|memory content per server|memory capacity per server",low)))


def _gs_feedback_probe(read=None):
    # All retries are bounded and confined to the existing memory watcher.
    # Search index or headline alone never authorizes a report.
    read = read or _kb_dec1_read
    notes = []
    def first_verified(urls, check, role):
        for url in urls:
            try:
                if check(read(url)):
                    return url
                notes.append((role,url,"body_unverified"))
            except Exception as exc:
                notes.append((role,url,"access_error:"+type(exc).__name__))
        return ""
    press = first_verified(GS_FEEDBACK_PRESS,_gs_feedback_press_verified,"attributed_press")
    if not press:
        return "", "", "", "", notes
    relay = first_verified(GS_FEEDBACK_RELAYS,_gs_feedback_relay_verified,"numeric_relay")
    context = first_verified((GS_FEEDBACK_CONTEXT,),
        lambda b: all(s in _clean(b).casefold() for s in
                      ("dram contract price nov. 2026","spot prices turned lower","contract prices kept rising")),
        "publisher_context")
    prior = first_verified((GS_FEEDBACK_PRIOR,),
        lambda b: all(s in _clean(b).casefold() for s in ("goldman","2028","dram prices to fall 19%","nand prices to fall 21%"))
                  or ("goldman" in _clean(b).casefold() and "2028" in _clean(b)
                      and bool(re.search(r"dram prices to fall 19%.*nand prices to fall 21%|dram prices to fall 19%.*nand prices to fall 21%",_clean(b).casefold()))),
        "prior_forecast")
    return press,relay,context,prior,notes


def _gs_feedback_alert(press: str,relay: str,context: str,prior: str) -> str:
    lines=[GS_FEEDBACK_HEADER,
           "리서치 날짜: 제공 메모 11/30 · 인용 보도 12/1 · 국내 메모 재전달 12/2",
           "",
           "<b>① 하락 위험 — 투자자 시나리오</b>",
           "• 일반 하락 논의 20~30% vs 극단적 다운사이클 70~80% 하락.",
           "• 홍콩 투자자 의견이지 골드만삭스 기본 전망이나 현재 실제 가격 하락률이 아님; 제품·기준가격·기간 미공개.",
           ("• 숫자 확인: 국내 재전달 본문과 제공 메모 일치; 원 리서치 미열람, 동일 원문 인용은 독립 수치 확인 아님." if relay else
            "• 숫자 확인: 20~30%·70~80%는 제공 메모 기준·직접 독립 확인 전; 해당 숫자 포함 원문 접근/검증 보류."),
           "<b>② 완충 경로 — 골드만삭스 판단</b>",
           "• 가격 하락 → 같은 예산에서 서버당 메모리 탑재량 확대 가능; 시장이 수요의 가격 탄력성을 과소평가한다는 분석.",
           "• 실제 서버 사양 상향·구매량 증가·장기계약 변경은 미확인.",
           "<b>③ 동일 매출 유지 조건 — 자체 계산</b>",
           "• 가격 20% 하락 → 동일 제품 판매량 1.25배; 30% 하락 → 1.43배.",
           "• 가격 70% 하락 → 3.33배; 80% 하락 → 5배 필요.",
           "• 판매량=서버 대수×서버당 탑재 용량(동일 제품·시장점유율·가격 단위 가정); 실제 수요 전망이나 이익 유지 조건 아님.",
           "<b>④ 실제 조기경보</b>",
           "• DRAM·NAND·HBM 제품별 현물/계약가격, 서버 DDR5·SOCAMM·HBM 실제 GB/대, 서버 출하, 비트 출하, 고객·공급사 재고, 설비투자 조정, 장기계약 가격·물량/취소 조건을 분리.",
           "• 가격 하락과 서버 대수 감소가 함께 나타나거나 사양 축소가 지속되면 탑재량 증가만으로 상쇄하기 어려움."]
    if prior:
        lines.append("• 비교: 앞선 11월 GS 2028년 기본 전망은 DRAM -19%·NAND -21%(인용 보도 기준); 투자자 극단 시나리오와 구별.")
    if context:
        lines.append("• TrendForce 11/30 공식 공개 요약: DDR4·DDR5 현물 약화에도 칩 계약가 상승; PC·서버 수요 및 계약가 전망 악화 가능성을 별도로 점검.")
    lines += ["<b>확인 수준</b>",
              "• GS 원 리서치 미열람. 확인된 인용 보도는 투자자 의견 및 수요 탄력성의 성격을 뒷받침하며 실제 시세·출하·계약을 증명하지 않음.",
              f'• <a href="{html.escape(press,quote=True)}">GS 인용 보도 본문</a>']
    if relay:
        lines.append(f'• <a href="{html.escape(relay,quote=True)}">20~30%·70~80% 재전달 출처</a>')
    if context:
        lines.append(f'• <a href="{html.escape(context,quote=True)}">TrendForce 11/30 공개 요약</a>')
    if prior:
        lines.append(f'• <a href="{html.escape(prior,quote=True)}">앞선 GS 기본 전망 인용</a>')
    return "\n".join(lines)+"\n"


def _stage_gs_feedback(source_errors: list[str], now: dt.datetime | None=None) -> bool:
    now=now or dt.datetime.now(KST)
    if not dt.date(2026,11,30)<=now.date()<=dt.date(2026,12,30):
        return False
    previous=load_state()
    old=dict(previous.get(GS_FEEDBACK_STATE_KEY) or {})
    if old.get("event_id")==GS_FEEDBACK_EVENT_ID:
        return False
    press,relay,context,prior,notes=_gs_feedback_probe()
    if not press:
        message="GS 홍콩 미팅 인용 보도 접근/본문 검증 보류(새 발표 없음 아님): "+repr(notes)[:1200]
        print("gs_feedback_source_held="+message)
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as fh:
                fh.write("- "+message+"\n")
        return False
    pending=(dict(previous) if source_errors or not PENDING_PATH.exists()
             else json.loads(PENDING_PATH.read_text(encoding="utf-8")))
    prior_body=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[GS_FEEDBACK_STATE_KEY]={
        **old,"event_id":GS_FEEDBACK_EVENT_ID,"report_date_memo":"2026-11-30","press_date":"2026-12-01",
        "source_url":press,"source_grade":"attributed_press_body_not_original_research",
        "numeric_relay_url":relay or None,"numeric_evidence":"relay_body_not_independent_original" if relay else "user_memo_independent_confirmation_pending",
        "investor_ordinary_decline_pct":[20,30],"investor_extreme_decline_pct":[70,80],
        "investor_scenario_not_bank_base_case":True,"actual_price_decline_confirmed":False,
        "bank_price_elasticity_view_reported":True,"actual_server_content_increase_confirmed":False,
        "publisher_context_url":context or None,"prior_base_case_source_url":prior or None,
        "prior_2028_dram_nand_declines_pct":[19,21] if prior else None,
        "revenue_neutral_volume_multiple_calculated":[1.25,1.4285714286,3.3333333333,5.0],
        "tracking_axes":["product_specific_spot_contract_price","server_content_gb","server_units","bit_shipments","inventory","capex","contract_purchase_commitment"],
    }
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:
        pending["rss_outage_note"]="GS independently attributed feedback only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text((prior_body+"\n<<<TELEGRAM_MESSAGE_BREAK>>>\n" if prior_body else "")+
                          _gs_feedback_alert(press,relay,context,prior),encoding="utf-8")
    if STATUS_PATH.exists():
        with STATUS_PATH.open("a",encoding="utf-8") as fh:
            fh.write("- GS 투자자 미팅: 발송 확인 전 대기; 부가 원천 보류 "+repr(notes)[:1200]+"\n")
    print("gs_feedback_pending_delivery=true")
    return True



# Distinct dated source families: a forecast is not an actual shipment or order,
# and a management estimate of market mix is not a reported market statistic.
TF_SERVER_DEC4_KEY = "trendforce_ai_server_20261204"
TF_SERVER_DEC4_ID = "trendforce-20261204-ai-server-shipment-capex-v1"
TF_SERVER_DEC4_HEADER = "<b>[TrendForce AI 서버 출하·설비투자 전망 하향 — 12/4]</b>"
TF_SERVER_DEC4_URL = "https://www.trendforce.com/presscenter/news/20261204-13338.html"
TF_SERVER_DEC4_TW = "https://www.trendforce.com.tw/presscenter/news/20261204-13337.html"
TF_SERVER_DEC4_RELAY = "https://money.udn.com/money/story/5612/9920545"
TF_SERVER_DEC4_REPORT = "https://www.trendforce.com/research/download/RP261201PF3"
TF_SERVER_DEC4_EARLIER = "https://www.trendforce.com/research/download/RP261116CK3"
TF_SERVER_DEC4_OCT = "https://www.trendforce.com/presscenter/news/20261014-13269.html"
TF_SERVER_CHART = (
    (2023,1180,34.6,"과거값"),(2024,1723,46.0,"과거값"),(2025,2138,24.1,"과거값"),
    (2026,2816,31.7,"추정"),(2027,3645,29.5,"전망"),(2028,4020,10.3,"전망"),
)
SNDK_DEC2_KEY = "sandisk_nand_mix_20261202"
SNDK_DEC2_ID = "sandisk-ubs-20261202-nand-mix-contracts-v1"
SNDK_DEC2_HEADER = "<b>[샌디스크 NAND 수요·기업용 SSD 계약 — 12/2 UBS]</b>"
SNDK_DEC2_IR = "https://www.sandisk.com/company/newsroom/press-releases/2026/2026-11-16-sandisk-announces-participation-in-investor-conferences"
SNDK_DEC2_TRANSCRIPTS = (
    "https://www.semiboard.com/ticker/SNDK/conference_2026-12-02.html",
    "https://www.investing.com/news/transcripts/sandisk-at-ubs-tech-conference-ai-demand-reshapes-nand-market-93CH-5062239",
    "https://kr.investing.com/news/transcripts/article-93CH-2196953",
)
SNDK_DEC2_SECONDARY = "https://quartr.com/events/sandisk-corporation-sndk-30th-annual-ubs-global-technology-and-ai-conference_F6lVAQlJ"


def _server_mix_candidate(item: dict) -> bool:
    # Search scoring only, never upgrades a headline to a verified forecast.
    blob=_clean(" ".join(str(item.get(k) or "") for k in ("title","description","source"))).casefold()
    return bool(
        (re.search(r"trendforce|트렌드포스|集邦",blob)
         and re.search(r"ai\s*server|ai\s*서버|ai\s*伺服器",blob)
         and re.search(r"shipments?|shipment growth|capex|outlook|forecast|kitting|출하|전망|설비투자|出貨|資本支出",blob))
        or (re.search(r"sandisk|샌디스크|闪迪|閃迪",blob)
            and re.search(r"nand|낸드",blob)
            and re.search(r"spot pric|data center|enterprise ssd|hyperscaler|nbm|현물|데이터센터|장기\s*계약|資料中心",blob)))


def _dec4_family(item: dict) -> bool:
    """Suppress only the known release/meeting, not later revisions."""
    urls=(TF_SERVER_DEC4_URL,TF_SERVER_DEC4_TW,TF_SERVER_DEC4_RELAY,TF_SERVER_DEC4_REPORT)+SNDK_DEC2_TRANSCRIPTS+(SNDK_DEC2_SECONDARY,)
    for link in (item.get("link"),item.get("direct_link")):
        u=urllib.parse.urlparse(str(link or ""))
        if any((u.hostname or "").lower()==(urllib.parse.urlparse(v).hostname or "").lower()
               and u.path.rstrip("/")==urllib.parse.urlparse(v).path.rstrip("/") for v in urls):
            return True
    day=str(item.get("published_kst") or item.get("published_at_kst") or "")[:10]
    title=_clean(str(item.get("title") or "")).casefold()
    if re.search(r"정정|철회|추가\s*하향|재하향|correction|further\s+revis|subsequent|撤回|再下修",title):
        return False
    if not "2026-12-02"<=day<="2026-12-07":
        return False
    # Prefer exact release identifiers; title-only matching is limited to
    # recognizable coverage of the dated release, not all same-week news.
    if "2026-12-04"<=day and re.search(r"trendforce|트렌드포스|集邦",title):
        if re.search(r"tighter us chip export controls and midterm election outcomes|美國強化晶片管制.*期中選舉|ai\s*server.*36\s*%.*30\s*%|ai\s*서버.*36\s*%.*30\s*%",title):
            return True
    return bool(re.search(r"sandisk|샌디스크",title) and re.search(r"ubs",title)
                and re.search(r"nand|낸드",title) and re.search(r"conference|콘퍼런스|컨퍼런스",title))


def _tf_server_dec4_verified(body: str) -> bool:
    s=_clean(body).casefold().replace("％","%")
    en=("ai server" in s and "2027" in s and "2028" in s and "2029" in s
        and bool(re.search(r"36\s*%[^%]{0,100}(?:nearly|around|approximately|about)?\s*30\s*%",s))
        and bool(re.search(r"2028[^.]{0,230}?(?:around|approximately|to)\s+10\s*%|10\s*%[^.]{0,75}2028",s))
        and all(v in s for v in ("kitting","substrates","nvidia","amd","asic","66%","85%","1.46 trillion","1.67 trillion","55%","oracle","microsoft"))
        and bool(re.search(r"orders.{0,110}unchanged",s))
        and "export control" in s and "state-level" in s)
    zh=("ai server" in s and all(v in s for v in ("2027","2028","2029","36%","30%","10%","66%","85%","55%","1.46兆","1.67兆","gpu","cpu","載板","長短料","nvidia","amd","asic","oracle","microsoft"))
        and "訂單暫無明顯變化" in s and "第三國轉運" in s and "各州" in s)
    return en or zh


def _sndk_dec2_verified(body: str) -> bool:
    s=_clean(body).casefold().replace("％","%")
    en=(("ubs" in s and ("goeckeler" in s or "sandisk" in s))
        and bool(re.search(r"data centers?.{0,140}(?:half|50\s*%)|data center is now half the market",s))
        and bool(re.search(r"(?:year or two|one to two years|one or two years|year to two|1.?2 years).{0,110}60\s*%|60\s*%.{0,110}(?:one to two years|one or two years|year or two)",s))
        and "enterprise ssd" in s and "spot market" in s
        and bool(re.search(r"consumer.{0,300}(?:turmoil|adjust|weaker)",s)))
    ko=("ubs" in s and "nand" in s and "데이터센터" in s and ("절반" in s or "50%" in s)
        and "60%" in s and bool(re.search(r"1\s*[~∼～–—-]\s*2년",s))
        and "현물" in s and "기업용 ssd" in s and "소비자" in s)
    return en or ko


def _sndk_dec2_contracts_verified(body: str) -> bool:
    s=_clean(body).casefold()
    return (bool(re.search(r"three.{0,35}hyperscalers",s))
            and bool(re.search(r"50\s*%.{0,110}(?:two-thirds|two thirds)",s))
            and bool(re.search(r"(?:floor|floors).{0,180}80\s*%.{0,60}gross margin",s))
            and bool(re.search(r"third.party.{0,35}financial|third.party financial institution",s))) or (
                "3곳" in s and "50%" in s and "3분의 2" in s and "80%" in s and "최저 가격" in s and "보증" in s)


def _dec4_read_first(urls, check, read):
    notes=[]
    for url in urls:
        try:
            body=read(url)
            if check(body):
                return url,body,notes
            notes.append((url,"body_unverified"))
        except Exception as exc:
            notes.append((url,"access_error:"+type(exc).__name__))
    return "","",notes


def _tf_server_dec4_alert(url: str) -> str:
    lines=[TF_SERVER_DEC4_HEADER,
           "기준일: 2026-12-04 · 12/1 리서치 공개 요약 / 11/16 이미 30% 방향 공개",
           "한눈에: <b>2027 AI 서버 +36% → 약 +30%; 2028 +10% 수준, 2029 안정 성장 전망</b>",
           "<b>① 글로벌 AI 서버 출하량·성장률</b>",
           "첨부 차트(TrendForce, 2026.12) 기준 · 천 대 / 전년비 / 구분; 공식 보도자료는 반올림 성장률, 차트 세부값 별도 검증.",
    ]
    for year,units,growth,kind in TF_SERVER_CHART:
        lines.append(f"• {year}: {units:,}천 대 / +{growth:.1f}% / {kind}")
    lines += [
        "• 2026년 10/14 전망 +32.2% 대비 첨부 추정 +31.7%; 2027년 +36% 대비 +29.5%(-6.5%p, 공식 약 -6%p).",
        "• 신규 증가 대수 2024 54.3만→2025 41.5만→2026 67.8만→2027 82.9만→2028 37.5만 대; 2028년 증가분 -54.8%(자체 계산).",
        "<b>② 출하 하향의 원인·반대 근거</b>",
        "• 미국 수출통제: 제3국 우회·연산능력 임대 제한, 동아시아·동남아 신흥 클라우드 부담. 엔비디아 일부 지역 출하 보류는 보도 단계, 전면 취소 확정 아님.",
        "• 대부분 OEM/ODM 신규 주문은 현재 큰 변화 없음. GPU·CPU·기판 부족으로 부품 세트 구성 차질; NVIDIA·AMD 차세대 플랫폼 및 일부 미국·중국 자체 ASIC 양산 지연 위험.",
        "• 2027년 데이터센터 건설 대부분 계약 상태라는 조사기관 판단. 2027년 하반기 지연 선행 가능; 2028년 미국 주 규제 강화·전력/건설 일정·높은 기저와 투자 증가율 둔화 위험.",
        "<b>③ 가속기 및 설비투자 전망</b>",
        "• 2027년 GPU 가속기 출하 +약 30%; 중국 4대 CSP(바이트댄스·바이두·알리바바·텐센트) 자체 ASIC +66% 초과, 북미 4대(구글·아마존·메타·마이크로소프트) +85%. 구글 1위·AWS 2위 전망.",
        "• 2027년 세계 9대 CSP 설비투자 성장률 +60% → 약 +55%; 2027년 15,000억달러 초과 전망 → 약 14,600억달러, 2028년 약 16,700억달러(동일 9대 기준, 전망).",
        "• 오라클 자금조달 부담·수요 위험으로 하향 압력, 마이크로소프트는 임대로 비용 분류 이동; 네비우스·코어위브는 선수금·기존 주문으로 2027년 투자 전년 수준 전망, 소형 업체 조달 위험.",
        "<b>④ 메모리 연결과 다음 확인</b>",
        "• AI 서버 대수×서버당 동일 메모리 용량×동일 용량 가격; GPU·ASIC 구성 및 HBM/서버 DRAM/기업용 SSD를 분리. 서버 출하 전망 하향은 메모리 비트 수요 하향과 동일하지 않음.",
        "• 주문 취소·재고 누적 vs 부품 불균형·납기 지연을 분리. 고객별 주문·전원 인가, ASIC/HBM4 승인, DDR5·SOCAMM 용량, eSSD 계약가·비트 출하, 수율·설비투자 확인.",
        "• 확인 수준: "+("발행사 공개 보도자료 본문 일치." if url in (TF_SERVER_DEC4_URL,TF_SERVER_DEC4_TW) else "동일 발표 인용 보도 본문 확인; 발행사 직접 열람 보류.")+" 2023~2028 세부 차트 값은 사용자 제공 자료이며 실적·전망 구분. 12/4가 최초 30% 하향인 것은 아님.",
        f'• <a href="{html.escape(url,quote=True)}">확인한 발표 본문</a> · <a href="{TF_SERVER_DEC4_REPORT}">12/1 공식 리서치 공개 요약</a>',
        f'• <a href="{TF_SERVER_DEC4_EARLIER}">11/16 선행 전망</a> · <a href="{TF_SERVER_DEC4_OCT}">10/14 비교 기준</a>',
    ]
    return "\n".join(lines)+"\n"


def _sndk_dec2_alert(url: str, contracts: bool, official: str) -> str:
    lines=[SNDK_DEC2_HEADER,
           "기준일: 2026-12-02 미국 UBS 컨퍼런스",
           "한눈에: <b>데이터센터 NAND 시장 비중 약 50% → 1~2년 내 약 60% 전망</b>",
           "• 대규모 기업용 SSD(수 엑사바이트) 구매는 현물시장이 아닌 대형 계약 중심. 현물가 하락을 기업용 SSD 수요 급락으로 해석하면 안 됨.",
           "• 데이터센터 수요 매우 견조하다는 경영진 평가; 소비자 시장은 높은 NAND 비용·새 가격 구조에 적응 중.",
           "• PC·스마트폰 판매 대수 둔화와 기기당 NAND 탑재량 증가 구분; 경영진은 2027년 각 시장 성장 복귀 기대.",
           "• 약 50% → 60%는 시장 전체에 대한 CEO 추정·전망(정확한 비트/매출 분모 미공개), 샌디스크 개별 매출 비중 아님.",
    ]
    if contracts:
        lines += ["<b>계약 구조 — 경영진 설명</b>",
                  "• 미국 대형 클라우드 고객 3곳 NBM(신규 사업 모델 장기계약); 회사 생산량 이번 회계연도 약 50%, 다음 회계연도 약 3분의 2 전망.",
                  "• 단기 고정가격, 이후 가격 상·하한; 합산 NBM 최저 가격에서 연도별 약 80% 매출총이익률을 뒷받침한다는 CFO 설명. 회사 전체 이익률·보장 실적 아님.",
                  "• 제3자 금융기관 예치 등 금융보증, 불이행 시 공급사 수취 구조; 고객별 물량·계약 원문·보증액 미공개."]
    else:
        lines.append("• 장기계약 세부 숫자 본문 검증 보류; 개별 확정 계약 수치로 승격하지 않음.")
    lines += ["<b>실적 의미·후속 감시</b>",
              "• 기업용 SSD 계약가·주문·고객 추가 구매·금융보증과 소비자 현물가·재고를 각각 추적. AI 추론 탑재량·출하 변화를 비교; 데이터센터 비중 상승만으로 총시장 비트 수요 증가 확정 금지.",
              "• 확인 수준: 공개 컨퍼런스 전사/인용 본문(원음 미청취); 전망·발언과 실측·확정 계약 구분.",
              f'• <a href="{html.escape(url,quote=True)}">확인한 발언 본문</a>']
    if official:
        lines.append(f'• <a href="{official}">회사 공식 행사 공지</a> (행사 확인, 수치 직접 공시 아님)')
    return "\n".join(lines)+"\n"


def _stage_dec4_memory_demand(source_errors: list[str], now: dt.datetime|None=None, read=None) -> bool:
    now=now or dt.datetime.now(KST)
    if now.date()<dt.date(2026,12,4):
        return False
    previous=load_state()
    tf_old=dict(previous.get(TF_SERVER_DEC4_KEY) or {})
    sd_old=dict(previous.get(SNDK_DEC2_KEY) or {})
    if tf_old.get("event_id")==TF_SERVER_DEC4_ID and sd_old.get("event_id")==SNDK_DEC2_ID and sd_old.get("contracts_verified"):
        return False
    read=read or _kb_dec1_read
    staged={}; messages=[]; held=[]
    if tf_old.get("event_id")!=TF_SERVER_DEC4_ID:
        url,body,notes=_dec4_read_first((TF_SERVER_DEC4_URL,TF_SERVER_DEC4_TW,TF_SERVER_DEC4_RELAY),_tf_server_dec4_verified,read)
        held.extend(notes)
        if url:
            staged[TF_SERVER_DEC4_KEY]={"event_id":TF_SERVER_DEC4_ID,"release_date":"2026-12-04",
                "source_url":url,"source_grade":"publisher_body" if url in (TF_SERVER_DEC4_URL,TF_SERVER_DEC4_TW) else "attributed_release_body",
                "chart_source_grade":"user_supplied_trendforce_chart_not_independently_verified",
                "chart_rows":[list(x) for x in TF_SERVER_CHART],"shipment_growth_2027_prior_approx_pct":36,
                "shipment_growth_2027_new_approx_pct":30,"shipment_growth_2028_approx_pct":10,
                "gpu_2027_growth_approx_pct":30,"china_four_asic_growth_lower_exclusive_pct":66,
                "north_america_four_asic_growth_pct":85,"csp_nine_2027_capex_usd_bn":1460,
                "csp_nine_2028_capex_usd_bn":1670,"csp_nine_2027_growth_approx_pct":55,
                "existing_orders_mostly_unchanged_reported":True,"actual_order_cancellation_confirmed":False,
                "scope":"dated_forecast_not_actual_orders_or_shipments"}
            messages.append(_tf_server_dec4_alert(url).strip())
    # Complete the original event if a first source confirms only the core.
    # Source evidence upgrades have a separate monotonic key, not a repeated headline.
    if sd_old.get("event_id")!=SNDK_DEC2_ID or not sd_old.get("contracts_verified"):
        best=None
        for url in SNDK_DEC2_TRANSCRIPTS:
            try:
                body=read(url)
                if not _sndk_dec2_verified(body):
                    held.append((url,"body_unverified"));continue
                contracts=_sndk_dec2_contracts_verified(body)
                if best is None or contracts:
                    best=(url,contracts)
                if contracts:break
            except Exception as exc:
                held.append((url,"access_error:"+type(exc).__name__))
        if best and (sd_old.get("event_id")!=SNDK_DEC2_ID or best[1]):
            url,contracts=best
            official,_,notes=_dec4_read_first((SNDK_DEC2_IR,),
                 lambda b: "ubs" in _clean(b).casefold() and "december 2, 2026" in _clean(b).casefold(),read)
            held.extend(notes)
            staged[SNDK_DEC2_KEY]={**sd_old,"event_id":SNDK_DEC2_ID,"meeting_date":"2026-12-02",
                "source_url":url,"source_grade":"public_transcript_or_attributed_body_not_audio",
                "official_event_url":official or None,"market_share_now_approx_pct":50,
                "market_share_future_approx_pct":60,"forecast_horizon_years":[1,2],
                "market_share_denominator":"management_market_estimate_metric_not_specified",
                "spot_market_not_proxy_for_bulk_essd":True,"consumer_market_weaker":True,
                "all_markets_growth_expected_2027":True,
                "contracts_verified":contracts,"contract_evidence_id":SNDK_DEC2_ID+"-contracts" if contracts else None,
                "us_hyperscaler_customers_reported":3 if contracts else None,
                "production_share_current_fy_approx_pct":50 if contracts else None,
                "production_share_next_fy_approx_pct":66.6666666667 if contracts else None,
                "aggregate_nbm_floor_gross_margin_approx_pct":80 if contracts else None,
                "third_party_guarantee_reported":True if contracts else None,
                "scope":"management_statement_not_actual_market_measurement_or_companywide_margin"}
            messages.append(_sndk_dec2_alert(url,contracts,official).strip())
    if held:
        note="12/4 서버·NAND 원천 일부 검증 보류(미발표/변화 없음 아님): "+repr(held)[:1600]
        print("dec4_demand_source_held="+note)
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- "+note+"\n")
    if not messages:
        return False
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending.update(staged)
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:pending["rss_outage_note"]="12/4 independent source reports only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(([prior] if prior else [])+messages)+"\n",encoding="utf-8")
    print("dec4_memory_demand_pending_delivery="+str(len(messages)))
    return True



# Dated Dec 3 Nomura price-cycle note; not the Nov 27 AI-server note.
NOMURA_DEC3_KEY = "nomura_dram_lta_20261203"
NOMURA_DEC3_ID = "nomura-20261203-conventional-dram-asp-lta-v1"
NOMURA_DEC3_HEADER = "<b>[노무라 범용 D램 평균판매단가·장기계약 상하한 — 12/3]</b>"
NOMURA_DEC3_CORE_URLS = (
    "https://coinness.com/en/stock-news/186814",
    "https://api.unhidea.com/en/articles/research-8e143eb9df8849d680899ed16a9c8a68-en",
    "https://www.yeouidonews.com/go/956175",
)
NOMURA_DEC3_NUMERIC_URLS = (
    "https://theddari.com/trends/telegram/2559933064/4328",
    "https://theddari.com/ja/trends/telegram/2559933064/4328",
    "https://dhsignals.com/briefing?bd=2026-12-06",
)
NOMURA_DEC3_TF = "https://www.trendforce.com/presscenter/news/20261201-13333.html"
NOMURA_DEC3_SERVER = "https://www.trendforce.com/research/download/RP261202YC"
NOMURA_DEC3_FORECAST = ((2026,317),(2027,35),(2028,-4))


def _nomura_dec3_family(item: dict) -> bool:
    title=_clean(str(item.get("title") or "")).casefold()
    if re.search(r"정정|철회|재하향|추가\s*(?:상향|하향)|correction|further\s+revis|newly\s+signed|撤回|再下修",title):
        return False
    for link in (item.get("link"),item.get("direct_link")):
        u=urllib.parse.urlparse(str(link or ""))
        if any(u.hostname==v.hostname and u.path.rstrip("/")==v.path.rstrip("/")
               for v in map(urllib.parse.urlparse,NOMURA_DEC3_CORE_URLS+NOMURA_DEC3_NUMERIC_URLS[:2])):
            return True
    day=str(item.get("published_kst") or item.get("published_at_kst") or "")[:10]
    if not "2026-12-03"<=day<="2026-12-10":
        return False
    s=_clean(title+" "+str(item.get("description") or "")).casefold()
    return bool(re.search(r"nomura|노무라|野村",s)
        and re.search(r"(?:범용|conventional|standard|traditional).{0,18}(?:d램|dram|디램)",s)
        and re.search(r"lta|long.term (?:contract|agreement)|장기\s*(?:공급\s*)?계약",s)
        and re.search(r"상한|ceiling|price cap",s)
        and re.search(r"317\s*%|2027.{0,30}(?:상반기|first half)|안정|stabili",s))


def _nomura_dec3_core_verified(body: str) -> bool:
    s=_clean(body).casefold().replace("％","%")
    dated=bool(re.search(r"2026[./-]\s*12[./-]\s*0?[3-7]|december\s+0?[3-7],?\s+2026|12월\s*0?[3-7]일|12/3",s))
    en=(bool(re.search(r"(?:conventional|standard|traditional)\s+dram",s))
        and bool(re.search(r"first half of 2027|2027.{0,30}first half",s))
        and bool(re.search(r"stabili[sz]|level off|flatten",s))
        and bool(re.search(r"ceiling|price cap",s))
        and bool(re.search(r"long.term (?:contract|agreement)|\blta\b",s)))
    ko=(bool(re.search(r"범용\s*(?:d램|dram|디램)",s)) and "2027" in s and "상반기" in s
        and "안정" in s and "상한" in s and bool(re.search(r"장기\s*(?:공급\s*)?계약|\blta\b",s)))
    return bool(re.search(r"nomura|노무라",s)) and dated and (en or ko)


def _nomura_dec3_numeric_verified(body: str) -> bool:
    s=_clean(body).casefold().replace("％","%").replace("−","-")
    return bool(re.search(r"노무라|nomura",s)
        and re.search(r"범용\s*(?:d램|dram|디램)|(?:conventional|standard)\s+dram",s)
        and re.search(r"12/3|2026[./-]\s*12[./-]\s*0?3|12월\s*3일",s)
        and re.search(r"(?:asp|평균판매단가).{0,100}(?:26f|2026f?|2026년)\s*[:=]?\s*\+?317\s*%[^%]{0,35}(?:27f|2027f?|2027년)\s*[:=]?\s*\+?35\s*%[^%]{0,35}(?:28f|2028f?|2028년)\s*[:=]?\s*-\s*4\s*%",s))


def _nomura_dec3_tf_verified(body: str) -> bool:
    s=_clean(body).casefold().replace("％","%")
    return all(k in s for k in ("trendforce","procurement volumes","price ceilings","nearly half","conventional dram")) and bool(re.search(r"10\s*[~–—-]\s*15\s*%",s))


def _nomura_dec3_alert(core,numeric,tf,server):
    lines=[NOMURA_DEC3_HEADER,
           "기준일: 2026-12-03 노무라 모델 · 공개 재전달 12/5~12/7",
           "한눈에: <b>범용 D램 가격 2027년 상반기 완만한 상승 → 장기계약 상한 근접 → 하반기 안정 전망</b>",
           "<b>① 연간 평균판매단가 전망(전년 대비)</b>"]
    lines.extend(f"• 범용 D램 ASP {y}F: {v:+d}%" for y,v in NOMURA_DEC3_FORECAST)
    lines += [
        "• 수치 근거: "+("동일 리서치 재전달 본문 확인; 원본 표·독립 수치 검증 전." if numeric else "제공 메모 기준·원본 및 수치 재전달 본문 검증 보류."),
        "• 2027년 상승률 -282%p, 2028년 -39%p. 가격 수준 2025년=100 가정 시 417 → 562.95 → 540.43(자체 복리 계산, 실제 시세 아님).",
        "<b>② 계약 상한·하한 및 적용 물량</b>",
        "• 상한은 계약 적용 물량의 추가 인상폭을 제한. 비계약 추가 주문과 제품 구성 변화는 별도.",
        "• 하한은 하락기 보호 단가·적용 출하량·최소구매 의무·위약금·재협상·보증 조건을 확인해야 함. 계약 체결만으로 가격·마진 보장 확정 금지.",
        "• 실제 상한 도달, 하한 단가, 보호 물량 및 회사 전체 이익률 미확인."]
    if tf:
        lines.append("• 12/1 TrendForce 공식 공개자료: 구매량 약 절반에 LTA 가격 상한 적용, 4Q26 범용 D램 계약가 +10~15% 전분기비 전망. 노무라 전년비 수치와 직접 비교하지 않음.")
    if server:
        lines.append("• 12/2 TrendForce 서버 D램 공개 요약: 다년 장기계약 2030년까지, 상·하한 및 고객 재고 증가, 2027년 상반기 인상폭 축소·하반기 안정 전망.")
    lines += ["<b>③ 실제 조기경보</b>",
              "• 범용 D램·HBM 평균판매단가, 제품별 현물/계약가, 계약/비계약 출하 비중, 가격 상한 변경·하한·최소구매·취소조건, 고객/공급사 재고·비트 출하를 분리.",
              "• 상승률 둔화≠가격 하락. 계약가격 하락·출하 감소·재고 증가 동반 여부를 확인.",
              "• 노무라 원본 리서치 미열람. 인용 본문·제공 메모·실제 시세를 구분.",
              f'• <a href="{html.escape(core,quote=True)}">노무라 전망 인용 본문</a>']
    for u,label in ((numeric,"연간 수치 재전달"),(tf,"TrendForce 12/1 공식 발표"),(server,"TrendForce 12/2 서버 D램 요약")):
        if u:lines.append(f'• <a href="{html.escape(u,quote=True)}">{label}</a>')
    return "\n".join(lines)+"\n"


def _stage_nomura_dec3(source_errors: list[str],now: dt.datetime|None=None,read=None) -> bool:
    now=now or dt.datetime.now(KST)
    if not dt.date(2026,12,3)<=now.date()<=dt.date(2027,1,3):
        return False
    previous=load_state()
    old=dict(previous.get(NOMURA_DEC3_KEY) or {})
    if old.get("event_id")==NOMURA_DEC3_ID:return False
    read=read or _kb_dec1_read
    core,_,notes=_dec4_read_first(NOMURA_DEC3_CORE_URLS,_nomura_dec3_core_verified,read)
    if not core:
        msg="노무라 12/3 원천 검증 보류(새 발표 없음 아님): "+repr(notes)[:1200]
        print("nomura_dec3_source_held="+msg)
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- "+msg+"\n")
        return False
    numeric,_,n=_dec4_read_first(NOMURA_DEC3_NUMERIC_URLS,_nomura_dec3_numeric_verified,read);notes+=n
    tf,_,n=_dec4_read_first((NOMURA_DEC3_TF,),_nomura_dec3_tf_verified,read);notes+=n
    server,_,n=_dec4_read_first((NOMURA_DEC3_SERVER,),lambda b:all(k in _clean(b).casefold() for k in ("2030","price ceilings and floors","2h27","inventories","flatten")),read);notes+=n
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[NOMURA_DEC3_KEY]={**old,"event_id":NOMURA_DEC3_ID,"report_date":"2026-12-03",
        "core_source_url":core,"source_grade":"attributed_body_not_original_nomura",
        "annual_asp_yoy_forecast_pct":{str(y):v for y,v in NOMURA_DEC3_FORECAST},
        "annual_numeric_source_url":numeric or None,
        "annual_numeric_grade":"same_report_relay_not_independent_original" if numeric else "user_memo_independent_verification_pending",
        "price_stabilization_forecast":"2027H2","price_ceiling_reached_confirmed":False,
        "actual_price_ceiling":None,"actual_price_floor":None,"protected_shipment_share_pct":None,
        "trendforce_context_url":tf or None,"trendforce_server_context_url":server or None,
        "trendforce_4q26_conventional_contract_qoq_pct":[10,15] if tf else None,
        "trendforce_procurement_ceiling_share_approx_pct":50 if tf else None,
        "tracking_axes":["conventional_dram_asp","lta_ceiling","lta_floor","covered_shipment_share","minimum_purchase","cancellation_and_repricing","spot_contract_spread","inventory","bit_shipments"],
        "scope":"analyst_forecast_not_observed_prices_or_disclosed_contract_terms"}
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:pending["rss_outage_note"]="Nomura attributed forecast only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text((prior+"\n<<<TELEGRAM_MESSAGE_BREAK>>>\n" if prior else "")+_nomura_dec3_alert(core,numeric,tf,server),encoding="utf-8")
    if notes:
        print("nomura_dec3_supplement_held="+repr(notes)[:1200])
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- 노무라 부가 원천 검증 보류: "+repr(notes)[:1200]+"\n")
    print("nomura_dec3_pending_delivery=true")
    return True



# Weekly Radar: source-specific lead-time evidence, NOT shipment or price data.
# Public summary and paid/reproduced week counts must never be conflated.
RADAR_KEY = "trendforce_weekly_supply_radar"
RADAR_HEADER = "<b>[TrendForce 주간 AI 부품 수급·납기 변화]</b>"
RADAR_ARCHIVE = "https://insights.trendforce.com/archive"
RADAR_013 = "https://insights.trendforce.com/p/weekly-radar-013"
RADAR_RELAY = "https://thelens.co.kr/article/20261208-4358/"
RADAR_NUMERIC = ("https://wepoll.kr/g2/bbs/board.php?bo_table=stock&wr_id=2148533",
                 "https://telemetr.io/ch/channels/1104504651-meritz_tech/posts")
RADAR_CONFLICT = "https://cryptobriefing.com/trendforce-supply-radar-gpu-dram-cpu/"
RADAR_AWS = "https://www.aboutamazon.com/news/aws/aws-trainium3sr-ai-inference-chip"
RADAR_SRAM = "https://www.trendforce.com/news/2026/12/08/insights-aws-nvidia-bet-on-sram-based-decoding-could-2028-ease-its-cost-and-capacity-bottlenecks/"
RADAR_AVGO = "https://investors.broadcom.com/news-releases/news-release-details/broadcom-inc-announce-fourth-quarter-and-fiscal-year-2026"
# Data from the attributed Meritz reproduction ONLY, not the publisher's paid table.
RADAR_013_ROWS = (
    ("GPU",(30,45),(30,40),(30,40),"균형"),
    ("CPU",(25,30),(25,25),(16,20),"부족"),
    ("DRAM",(18,18),(16,16),(8,8),"부족"),
    ("eSSD",(16,16),(12,12),(8,8),"완화"),
    ("HDD",(50,50),(50,50),(16,16),"심각한 부족"),
    ("ABF",(48,56),(48,56),(12,12),"심각한 부족"),
    ("MLCC",(40,40),(40,40),(12,12),"심각한 부족"),
)


def _radar_family(item: dict) -> bool:
    title=_clean(str(item.get("title") or "")).casefold()
    if re.search(r"정정|철회|correction|retract",title):
        return False
    for link in (item.get("link"),item.get("direct_link")):
        u=urllib.parse.urlparse(str(link or ""))
        if u.hostname=="insights.trendforce.com" and u.path.rstrip("/")=="/p/weekly-radar-013":
            return True
        if any(u.hostname==v.hostname and u.path.rstrip("/")==v.path.rstrip("/") and u.query==v.query
               for v in map(urllib.parse.urlparse,(RADAR_RELAY,RADAR_CONFLICT)+RADAR_NUMERIC[:1])):
            return True
    day=str(item.get("published_kst") or item.get("published_at_kst") or "")[:10]
    if not "2026-12-07"<=day<="2026-12-13":
        return False
    return bool(re.search(r"trendforce|트렌드포스",title) and
                (re.search(r"(?:weekly|supply)\s+radar.*(?:shorten|shorter|ease)|weekly radar 013",title)
                 or re.search(r"gpu.{0,35}수급.{0,20}균형.{0,30}(?:d램|dram|ssd)",title)))


def _radar_013_verified(body: str) -> bool:
    s=_clean(body).casefold().replace("’","'")
    en=(bool(re.search(r"dec(?:ember)?\s+0?7,?\s+2026|2026-12-07",s))
        and bool(re.search(r"four of the seven|four of seven|four of the 7|4 of 7",s))
        and "gpu" in s and "balanced" in s and "dram" in s and "essd" in s
        and "cpu" in s and bool(re.search(r"cpu.{0,60}tight|cpu supply remains tight",s))
        and all(x in s for x in ("hdd","abf","mlcc","severe","export control","allocation","trainium3sr","sram","mediatek","broadcom","tpu")))
    ko=(bool(re.search(r"2026[./-]12[./-]0?8|12월\s*7일|7일\s*\(현지시간\)",s))
        and "트렌드포스" in s and bool(re.search(r"7개.{0,120}4개|7종.{0,120}4종",s))
        and all(x in s for x in ("gpu","균형","d램","essd","cpu","hdd","abf","mlcc","수출통제"))
        and bool(re.search(r"재배분|재배치|배분",s)))
    return en or ko


def _radar_numeric_verified(body: str) -> bool:
    # Require the full attributed weekly comparison in one source body,
    # not independent scattered numbers or the old weekly table.
    s=_clean(body).casefold().replace("∼","~").replace("～","~").replace("–","~").replace("—","~")
    return (bool(re.search(r"메리츠증권.{0,45}양승수",s))
        and bool(re.search(r"gpu.{0,55}30\s*~\s*45주.{0,25}30\s*~\s*40주",s))
        and bool(re.search(r"cpu.{0,55}25\s*~\s*30주.{0,20}25주",s))
        and bool(re.search(r"dram.{0,35}essd.{0,65}18주에서\s*16주.{0,25}16주에서\s*12주",s))
        and bool(re.search(r"abf.{0,30}48\s*~\s*56주.{0,25}hdd.{0,20}50주.{0,25}mlcc.{0,20}40주",s))
        and all(x in s for x in ("tightening","balanced","very tight","easing")))


def _radar_013_conflict(body: str) -> bool:
    s=_clean(body).casefold()
    return ("trendforce" in s and bool(re.search(r"dram lead times.{0,65}19 weeks",s))
            and bool(re.search(r"essd lead times.{0,30}16 weeks",s))
            and bool(re.search(r"cpus.{0,50}25 to 30 weeks",s)))


def _radar_weekstr(pair):
    return str(pair[0]) if pair[0]==pair[1] else f"{pair[0]}~{pair[1]}"


def _radar_013_alert(core,numeric,conflict,aws,sram,avgo,detail_only=False):
    lines=[RADAR_HEADER,"기준일: 2026-12-07 · Weekly Radar 013",
           "한눈에: <b>7개 중 4개 납기 단축 · GPU 균형 · DRAM/eSSD 완화 · CPU 부족 지속</b>",
           "• 11/30 012호 전체 납기·상태 유지 → 12/7 013호 4개 단축. 013호 일반 기사 처리 이력이 있어 이번에는 누락 세부 및 출처 비교 보강.",
           "<b>① 7개 부품 납기·수급</b>"]
    if numeric:
        lines.append("• 주 단위: 전주 → 금주 / 금주 수급. 메리츠증권 코멘트 재전달 본문 기준, 트렌드포스 유료 원표 미열람.")
        for name,old,new,normal,status in RADAR_013_ROWS:
            lines.append(f"• {name}: {_radar_weekstr(old)}주 → {_radar_weekstr(new)}주 / {status}")
        lines.append("• DRAM -2주(-11.1%), eSSD -4주(-25%); GPU·CPU는 범위 상한 -5주. 정상 수준과 비교해 DRAM 2배, eSSD 1.5배, HDD 약 3.13배, ABF 4~4.67배, MLCC 약 3.33배(이전 공개 기준 활용한 참고 계산).")
    else:
        lines.extend(["• GPU 균형, DRAM·eSSD 공급난 완화, CPU 공급 부족 지속; 네 품목 납기 단축.",
                      "• HDD·ABF·MLCC 심각한 부족 지속. 주 단위 전주/금주 원표 및 정량 재전달 검증 보류; 임의 수치나 그래프 금지."])
    if conflict:
        lines.append("• 수치 불일치: Crypto Briefing 12/7은 DRAM 19주·eSSD 16주·CPU 25~30주를 인용. 메리츠의 16주·12주·25주와 충돌. 서로 다른 출처를 같은 실측으로 합치지 않으며 공식 유료 원표 확인 전 확정 금지.")
    lines += ["<b>② 원인과 수요 판단</b>",
              "• 미국 수출 통제 강화에 따른 지역별 수요 및 공급 배분 이동이 일부 완화에 기여. 전체 수요 급감·증산·계약 취소·가격 하락 확정 아님.",
              "• 북미와 중국/동남아 구매·재배정, 실제 주문·계약가격·비트 출하·재고·GPU 임대 거래를 별도로 추적.",
              "<b>③ SRAM 기반 추론과 맞춤형 AI 칩</b>",
              "• AWS Trainium3SR: 입력 처리(프리필)는 기존 가속기, 출력 토큰 생성(디코드)은 SRAM(정적 임의접근 메모리) 전용 칩으로 분리. 비용·메모리 용량 제약과 네트워크 전송 부담을 확인. HBM 전체 대체·출하 감소 확정 아님."]
    if aws:
        lines.append("• AWS 공식 발표: Ergo 모델 출력 400토큰/초 초과 → 최대 2,200토큰/초(약 5배), 제한적 미리보기 단계; 향후 수개월 용량 추가 계획, 요금 미공개.")
    if sram:
        lines.append("• TrendForce 12/8 기술 해설: 공정 미세화·3D 적층 DRAM으로 2028년경 비용/용량 제약 완화 가능성. 실제 상용 용량·HBM 탑재량·가속기 조합·비용은 검증 필요.")
    lines += ["• MediaTek의 Google TPU 공급망 내 입지 확대는 TrendForce 평가; Broadcom 수주·점유율·매출 손실 확정 아님. AI 매출 전망, 기존 고객 방어, 신규 고객 확대를 추적."]
    if avgo:
        lines.append("• Broadcom 공식 일정: 2026-12-09 미국 장 마감 후 FY26 4분기 실적, 컨퍼런스콜 17:00 ET(한국시간 12/10 07:00). 예정이며 실제 결과 아님.")
    lines += ["<b>④ 확인 수준</b>",
              "• 공개 요약/보도, 정량 재전달, 기업 공식 기술 발표 및 예정 실적을 구분. 출처 접근 실패는 변화 없음이 아님.",
              f'• <a href="{html.escape(core,quote=True)}">013호 공개 요약 또는 확인한 보도</a>']
    for u,label in ((numeric,"메리츠 정량 코멘트 재전달"),(conflict,"수치 불일치 보도"),(aws,"AWS 공식 기술 발표"),(sram,"TrendForce SRAM 기술 해설"),(avgo,"Broadcom 공식 실적 일정")):
        if u:lines.append(f'• <a href="{html.escape(u,quote=True)}">{label}</a>')
    return "\n".join(lines)+"\n"


def _radar_public_issue(body, issue):
    # Future releases: only a dated publisher summary with a clear component
    # change. Unparsed or paywalled observations never become numeric values.
    s=_clean(body)
    if not re.search(rf"weekly radar\s+0*{issue}\b",s,re.I):
        return None
    date=re.search(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},\s+20\d{2}\b",s)
    if not date:return None
    try:
        d=dt.datetime.strptime(date.group(),"%b %d, %Y").date()
    except ValueError:
        try:d=dt.datetime.strptime(date.group(),"%B %d, %Y").date()
        except ValueError:return None
    m=re.search(r"This Week in 30 Seconds\s*(.{40,2500}?)(?:Paid subscribers|Subscribe to|Share this post)",s,re.I)
    if not m:return None
    summary=m[1].strip()
    # The first public paragraph concerns the component tracker. Require a
    # sentence with a named component and an explicit directional change.
    parts=re.split(r"(?<=[.!?])\s+",summary)
    signals=[]
    for sentence in parts[:6]:
        low=sentence.casefold()
        if not re.search(r"\b(?:gpu|cpu|dram|essd|hdd|abf|mlcc)s?\b",low):continue
        if re.search(r"\b(?:returns? to balanced|moves? from|shifts? from|tightness eases|shorten\w*|lengthen\w*|(?:lead times?|shortages?|supply tightness).{0,40}(?:increase[sd]?|decrease[sd]?|eas(?:e[sd]?|ing)|worsen\w*|extend\w*))\b",low) and not re.search(r"\b(?:may|might|could|expected to|forecast to)\b",low):
            signals.append(sentence)
    if signals:return {"date":d.isoformat(),"signals":signals,"unchanged":False}
    if re.search(r"all statuses and lead times (?:hold steady|remain unchanged)|(?:all|no changes in).{0,50}lead times.{0,50}(?:unchanged|steady)",summary,re.I):
        return {"date":d.isoformat(),"signals":[],"unchanged":True}
    return None


def _stage_weekly_radar(source_errors: list[str],now: dt.datetime|None=None,read=None,translate=None) -> bool:
    now=now or dt.datetime.now(KST)
    if now.date()<dt.date(2026,12,7):return False
    read=read or _kb_dec1_read
    translate=translate or _translate_to_ko
    previous=load_state()
    old=dict(previous.get(RADAR_KEY) or {})
    events=dict(old.get("events") or {})
    notes=[];messages=[];changed=False
    def first(urls,check):
        url,body,errors=_dec4_read_first(urls,check,read);notes.extend(errors)
        return url,body
    rec=dict(events.get("013") or {})
    # Retry a missing numeric appendix without sending the same qualitative
    # alert again. The numeric upgrade has its own delivery evidence ID.
    if not rec.get("core_id") or not rec.get("numeric_id"):
        core,_=first((RADAR_013,RADAR_RELAY),_radar_013_verified) if not rec.get("core_id") else (rec["core_source_url"],"")
        if core:
            num,_=first(RADAR_NUMERIC,_radar_numeric_verified)
            if not rec.get("core_id") or num:
                conflict,_=first((RADAR_CONFLICT,),_radar_013_conflict)
                aws,_=first((RADAR_AWS,),lambda b:all(x in _clean(b).casefold() for x in ("trainium3sr","sram","2,200","400","limited preview")))
                sram,_=first((RADAR_SRAM,),lambda b:all(x in _clean(b).casefold() for x in ("trainium3sr","sram","2028","3d-stacked dram","cost","capacity")))
                avgo,_=first((RADAR_AVGO,),lambda b:all(x in _clean(b).casefold() for x in ("december 9, 2026","financial results","5:00 pm")))
                rec.update({"core_id":"radar-013-core-v1","date":"2026-12-07","core_source_url":core,
                    "source_grade":"publisher_public_summary" if core==RADAR_013 else "attributed_press_body",
                    "numeric_id":"radar-013-meritz-detail-v1" if num else None,"numeric_source_url":num or None,
                    "numeric_grade":"attributed_meritz_relay_paid_table_unverified" if num else "withheld",
                    "rows":[[k,list(a),list(b),list(n),s] for k,a,b,n,s in RADAR_013_ROWS] if num else None,
                    "conflicting_source_url":conflict or None,"numeric_conflict_verified":bool(conflict),
                    "shorter_components":["GPU","CPU","DRAM","eSSD"],"gpu_status":"balanced",
                    "severe_components":["HDD","ABF","MLCC"],"actual_cancellation_confirmed":False,
                    "aws_source_url":aws or None,"sram_source_url":sram or None,"avgo_schedule_url":avgo or None})
                events["013"]=rec;changed=True
                messages.append(_radar_013_alert(core,num,conflict,aws,sram,avgo).strip())
    # Discover next releases in the same existing workflow, not another job.
    # The archive may be unavailable; no-new-publication is not inferred then.
    try:
        archive=read(RADAR_ARCHIVE)
        issues=sorted({int(x) for x in re.findall(r"weekly radar\s+(\d{3})\b",archive,re.I)},reverse=True)
        if not issues:raise ValueError("archive_unverified")
        for issue in [x for x in issues if x>13][:2]:
            key=f"{issue:03d}"
            if key in events:continue
            url="https://insights.trendforce.com/p/weekly-radar-"+key
            try:
                info=_radar_public_issue(read(url),issue)
                if not info or not dt.date(2026,12,7)<=dt.date.fromisoformat(info["date"])<=now.date():
                    notes.append((url,"public_summary_unparsed"));continue
                if info["unchanged"]:continue
                translated=[translate(x) for x in info["signals"]]
                if any(not re.search(r"[가-힣]{2,}",x) or x=="메모리 관련 신규 변화"
                       or set(re.findall(r"\d+(?:\.\d+)?",src))-set(re.findall(r"\d+(?:\.\d+)?",x))
                       for src,x in zip(info["signals"],translated)):
                    notes.append((url,"translation_unverified"));continue
                content=[RADAR_HEADER,f"기준일: {info['date']} · Weekly Radar {key}",
                         "• 공식 공개 요약에서 명시적으로 확인한 부품 변화(정량표 전체 미열람)."]
                content+=["• "+html.escape(x) for x in translated]
                content+=["• 다른 품목은 미확인. 납기 변화≠가격/계약/전체 수요 변화. 미공개 주수는 추정하지 않음.",
                          f'• <a href="{url}">TrendForce 공개 요약</a>']
                events[key]={"core_id":"radar-"+key+"-public-v1","date":info["date"],"core_source_url":url,
                             "signals":info["signals"],"numeric_grade":"no_paid_table","source_grade":"publisher_public_summary"}
                messages.append("\n".join(content));changed=True
            except Exception as exc:notes.append((url,"access_error:"+type(exc).__name__))
    except Exception as exc:
        notes.append((RADAR_ARCHIVE,"access_error:"+type(exc).__name__))
    if notes:
        print("weekly_radar_source_held="+repr(notes)[:1800])
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- Weekly Radar 원천 일부 검증 보류(미발표 아님): "+repr(notes)[:1800]+"\n")
    if not changed:return False
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[RADAR_KEY]={**old,"events":events}
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:pending["rss_outage_note"]="Weekly Radar verified independent event only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(([prior] if prior else [])+messages)+"\n",encoding="utf-8")
    print("weekly_radar_pending_delivery="+str(len(messages)))
    return True



# Robot-device DRAM demand is a separate application, not server HBM demand.
# The October report is historical context; only a fresh measured shipment
# release or changed, explicitly sourced forecast becomes a delivery event.
ROBOT_MEMORY_KEY = "counterpoint_robot_memory"
ROBOT_MEMORY_HEADER = "<b>[휴머노이드 로봇용 메모리 수요 변화]</b>"
ROBOT_MEMORY_BASELINE = "https://counterpointresearch.com/ko/insights/robot-dram-demand-samsung-sk-hynix"
ROBOT_MEMORY_COVERAGE = "https://counterpointresearch.com/en/coverage/robotics/humanoid-robot"
ROBOT_SHIP_Q3 = "https://counterpointresearch.com/en/insights/global-humanoid-robot-shipments-top-16000-units-in-q3-2026-as-service"
ROBOT_SHIP_Q3_KO = ROBOT_SHIP_Q3.replace("/en/", "/ko/")
ROBOT_SHIP_Q3_RELAY = "https://www.agibot.com/news/newsroom/agibot-retains-global-lead-in-humanoid-robot-shi-8ud31f"


def _robot_source_url(url):
    u=urllib.parse.urlparse(str(url or ""))
    if u.scheme!="https" or u.hostname not in ("counterpointresearch.com","www.counterpointresearch.com") or u.username or u.password:
        return ""
    slug=u.path.rstrip("/").split("/")[-1].casefold()
    if not re.fullmatch(r"/(?:(?:en|ko|index\.html|default\.htm)/)?insights/[^/]+/?",u.path):
        return ""
    if not re.search(r"humanoid|robot",slug) or not re.search(r"shipment|dram|memory",slug):
        return ""
    return urllib.parse.urlunparse(("https",u.hostname,u.path.rstrip("/"),"","",""))


def _robot_family(item):
    # Route only this publisher's robot-memory/shipments releases, and exact
    # reprints of the known October forecast / December shipment release.
    title=_clean(str(item.get("title") or "")).casefold()
    blob=_clean(" ".join(str(item.get(k) or "") for k in ("title","description","source"))).casefold()
    if any(_robot_source_url(item.get(k)) for k in ("link","direct_link")):
        return True
    if re.search(r"correction|revised|revision|정정|수정|상향|하향|철회",title):
        return False
    if not re.search(r"robot|humanoid|로봇",title):
        return False
    if re.search(r"dram|d램|디램|메모리",title):
        return bool(re.search(r"counterpoint|카운터포인트",blob)
                    and re.search(r"\b8,?300\s*(?:tbit|tb|terabits?)",blob)
                    and re.search(r"\b172,?000\s*(?:tbit|tb|terabits?)",blob)
                    and "2030" in blob)
    return bool(re.search(r"shipment|출하",title)
                and re.search(r"counterpoint|카운터포인트",blob)
                and re.search(r"16,?000\s*(?:units?|대)",blob)
                and re.search(r"38,?000\s*(?:units?|대)",blob))


def _robot_pubdate(body):
    s=_clean(body)
    patterns=[
        r"(?:Published(?:\s+on)?|발행일|게시일|Published:)\s*:?\s*((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+20\d{2})",
        r"(?:Published(?:\s+on)?|발행일|게시일)\s*:?\s*(20\d{2}[-.]\d{1,2}[-.]\d{1,2}|20\d{2}년\s*\d{1,2}월\s*\d{1,2}일)",
        r"[–—]\s*((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+20\d{2})",
        r"[–—]\s*(20\d{2}년\s*\d{1,2}월\s*\d{1,2}일)",
    ]
    for p in patterns:
        m=re.search(p,s,re.I)
        if not m:continue
        value=m[1].strip().replace(",","")
        value=re.sub(r"년\s*|월\s*","-",value).replace("일","").replace(".","-")
        for fmt in ("%Y-%m-%d","%b %d %Y","%B %d %Y"):
            try:return dt.datetime.strptime(value,fmt).date()
            except ValueError:pass
    return None


def _robot_forecast_observation(body):
    s=_clean(body)
    date=_robot_pubdate(s)
    if not date or not re.search(r"humanoid|휴머노이드",s,re.I) or not re.search(r"dram|d램|디램",s,re.I):
        return None
    if not re.search(r"forecast|project|전망",s,re.I):return None
    bit=re.search(r"(20\d{2})년\s*(?:약\s*)?([\d,]+)\s*Tbit\s*에서\s*(20\d{2})년\s*(?:약\s*)?([\d,]+)\s*Tbit",s,re.I)
    cap=re.search(r"(20\d{2})년\s*(?:약\s*)?([\d,]+)\s*GB\s*에서\s*(20\d{2})년\s*(?:약\s*)?([\d,]+)\s*GB",s,re.I)
    if not bit:
        bit=re.search(r"(20\d{2})\s*(?:approximately|about|around|~)?\s*([\d,]+)\s*Tbit\s*(?:to|→)\s*(20\d{2})\s*(?:approximately|about|around|~)?\s*([\d,]+)\s*Tbit",s,re.I)
    if not cap:
        cap=re.search(r"(20\d{2})\s*(?:approximately|about|around|~)?\s*([\d,]+)\s*GB\s*(?:to|→)\s*(20\d{2})\s*(?:approximately|about|around|~)?\s*([\d,]+)\s*GB",s,re.I)
    if not bit or not cap:return None
    y0,b0,y1,b1=(int(x.replace(",","")) for x in bit.groups())
    cy0,c0,cy1,c1=(int(x.replace(",","")) for x in cap.groups())
    if (y0,y1)!=(cy0,cy1) or not 2020<=y0<y1<=2050 or min(b0,b1,c0,c1)<=0:return None
    return {"publication_date":date.isoformat(),"start_year":y0,"end_year":y1,
            "start_tbit":b0,"end_tbit":b1,"start_gb":c0,"end_gb":c1,"stage":"forecast"}


def _robot_shipment_observation(body, relay=False):
    s=_clean(body)
    date=_robot_pubdate(s)
    if not date or not re.search(r"counterpoint|카운터포인트",s,re.I):return None
    m=re.search(r"global humanoid robot shipments\s+(exceeded|topped|surpassed|reached|totaled|totalled)\s+([\d,]+)\s+units?\s+in\s+Q([1-4])\s+(20\d{2})\b",s,re.I)
    if m:
        word,quarter_count,q,year=m.groups()
        lower=word.lower() in ("exceeded","topped","surpassed")
        c=re.search(r"cumulative\s+"+year+r"\s+shipments\s+(past|exceeded|topped|reached|totaled|totalled|of|above|over)\s+([\d,]+)\s+units?",s,re.I)
    else:
        m=re.search(r"(20\d{2})년\s*([1-4])분기\s*글로벌\s*휴머노이드\s*로봇\s*출하량(?:이|은)?\s*([\d,]+)대(?:를|을)?\s*(돌파|넘어섰|초과|기록|도달)",s)
        if m:
            year,q,quarter_count,word=m.groups()
            lower=word in ("돌파","넘어섰","초과")
            c=re.search(year+r"년\s*누적\s*출하량(?:이|은)?\s*([\d,]+)대(?:를|을)?\s*(돌파|넘어섰|초과|기록|도달)",s)
            if c:
                cumulative=int(c[1].replace(",",""));cum_lower=c[2] in ("돌파","넘어섰","초과")
        elif relay:
            # Known vendor statement quoting the same research, not a new
            # independent observation. Accept only the explicitly dated Q3 release.
            m=re.search(r"third quarter of (2026)",s,re.I)
            n=re.search(r"global humanoid robot shipments exceeded\s+([\d,]+)\s+units during the quarter",s,re.I)
            c=re.search(r"total shipments for the first nine months of 2026 to more than\s+([\d,]+)\s+units",s,re.I)
            if not (m and n and c):return None
            year="2026";q="3";quarter_count=n[1];lower=True;cumulative=int(c[1].replace(",",""));cum_lower=True
        else:return None
    if "cumulative" not in locals():
        cumulative=int(c[2].replace(",","")) if c else None
        cum_lower=c[1].lower() in ("past","exceeded","topped","above","over") if c else None
    count=int(quarter_count.replace(",",""));period=f"{year}Q{q}"
    if count<=0 or (cumulative is not None and cumulative<count):return None
    # A future quarter cannot be called measured shipments.
    quarter_end=dt.date(int(year),int(q)*3+1,1)-dt.timedelta(days=1) if q!="4" else dt.date(int(year),12,31)
    if date<quarter_end:return None
    return {"publication_date":date.isoformat(),"period":period,"quarter_units":count,"quarter_lower_bound":lower,
            "cumulative_units":cumulative,"cumulative_lower_bound":cum_lower,"stage":"researcher_reported_shipments"}


def _robot_coverage_links():
    req=urllib.request.Request(ROBOT_MEMORY_COVERAGE,headers={"User-Agent":"Mozilla/5.0","Accept":"text/html"})
    with urllib.request.urlopen(req,timeout=8) as response:
        u=urllib.parse.urlparse(response.geturl())
        if u.scheme!="https" or u.hostname not in ("counterpointresearch.com","www.counterpointresearch.com") or u.path.rstrip("/")!=urllib.parse.urlparse(ROBOT_MEMORY_COVERAGE).path:
            raise ValueError("coverage_redirect_mismatch")
        raw=response.read(2_500_001)
    if len(raw)>2_500_000:raise ValueError("coverage_oversize")
    body=raw.decode("utf-8",errors="replace")
    urls=[]
    for h in re.findall(r"""href\s*=\s*["']([^"']+)["']""",body,re.I):
        url=_robot_source_url(urllib.parse.urljoin(ROBOT_MEMORY_COVERAGE,html.unescape(h)))
        if url and url not in urls:urls.append(url)
    if not urls:raise ValueError("coverage_unparsed")
    return urls[:8]


def _robot_values(rec, keys):
    return tuple(rec.get(k) for k in keys)


def _stage_robot_memory(source_errors, items=(), now=None, read=None, discover=None):
    now=now or dt.datetime.now(KST)
    if now.date()<dt.date(2026,12,4):return False
    read=read or _kb_dec1_read
    discover=discover or _robot_coverage_links
    previous=load_state()
    old=dict(previous.get(ROBOT_MEMORY_KEY) or {})
    state=dict(old)
    shipments=dict(old.get("shipments") or {})
    forecasts=dict(old.get("forecasts") or {})
    baseline=old.get("baseline")
    notes=[];messages=[]
    def checked(url, parser):
        try:
            body=read(url)
            value=parser(body)
            if not value:raise ValueError("body_unverified")
            if not dt.date(2026,1,1)<=dt.date.fromisoformat(value["publication_date"])<=now.date():
                raise ValueError("publication_date_outside_window")
            return value,body
        except Exception as exc:
            notes.append((url,"unverified:"+str(exc) if isinstance(exc,ValueError) else "access_error:"+type(exc).__name__))
            return None,""
    if not baseline:
        candidate,_=checked(ROBOT_MEMORY_BASELINE,_robot_forecast_observation)
        if candidate and _robot_values(candidate,("publication_date","start_year","end_year","start_tbit","end_tbit","start_gb","end_gb"))==("2026-10-10",2026,2030,8300,172000,19,39):
            baseline={**candidate,"source_url":ROBOT_MEMORY_BASELINE}
        elif candidate:notes.append((ROBOT_MEMORY_BASELINE,"historical_baseline_conflict"))
    try:
        urls=list(discover())
    except Exception as exc:
        urls=[]
        notes.append((ROBOT_MEMORY_COVERAGE,"access_or_parse_error:"+type(exc).__name__))
    urls += [item.get("link") for item in items if _robot_source_url(item.get("link"))]
    # One direct attempt per semantic slug per run; known Q3 has independent
    # same-release fallback paths. Never depend on generic RSS availability.
    unique={}
    for url in urls:
        url=_robot_source_url(url)
        if url and (url.rsplit("/",1)[-1]!=ROBOT_MEMORY_BASELINE.rsplit("/",1)[-1] or baseline) and (url.rsplit("/",1)[-1]!=ROBOT_SHIP_Q3.rsplit("/",1)[-1] or "2026Q3" in shipments):
            slug=url.rsplit("/",1)[-1]
            if slug not in unique or "/en/" in url:unique[slug]=url
    if "2026Q3" not in shipments:
        for url in (ROBOT_SHIP_Q3,ROBOT_SHIP_Q3_KO,ROBOT_SHIP_Q3_RELAY):
            value,body=checked(url,lambda b:_robot_shipment_observation(b,relay=url==ROBOT_SHIP_Q3_RELAY))
            if value and value["period"]=="2026Q3" and value["quarter_units"]==16000 and value["cumulative_units"]==38000 and value["quarter_lower_bound"] and value["cumulative_lower_bound"]:
                value.update(source_url=url,source_grade="vendor_attributed_research" if url==ROBOT_SHIP_Q3_RELAY else "publisher_public_release")
                shipments[value["period"]]=value
                messages.append(("shipment",value,None))
                break
    # Future publication URLs may contain old forecasts and summaries. Only
    # explicitly dated, parsed, same-scope observations qualify. Limit direct
    # pages per run to avoid lengthening the production workflow without bound.
    for url in list(unique.values())[:4]:
        slug=url.rsplit("/",1)[-1]
        parser=_robot_shipment_observation if "shipment" in slug else _robot_forecast_observation
        value,body=checked(url,parser)
        if not value or value["publication_date"]<"2026-12-01":continue
        value.update(source_url=url,source_grade="publisher_public_release")
        if parser is _robot_shipment_observation:
            key=value["period"]
            prev=shipments.get(key)
            keys=("quarter_units","quarter_lower_bound","cumulative_units","cumulative_lower_bound")
            group=shipments;kind="shipment"
        else:
            key=f"{value['start_year']}-{value['end_year']}"
            prev=forecasts.get(key) or (baseline if baseline and key==f"{baseline['start_year']}-{baseline['end_year']}" else None)
            keys=("start_tbit","end_tbit","start_gb","end_gb")
            group=forecasts;kind="forecast"
        if prev:
            if _robot_values(value,keys)==_robot_values(prev,keys):continue
            if value["publication_date"]<=prev["publication_date"] or not re.search(r"\brevis(?:ed|ion)|\bcorrect(?:ed|ion)|수정|정정|상향|하향",body,re.I):
                notes.append((url,"same_period_conflict_or_unverified_revision"));continue
        group[key]=value
        messages.append((kind,value,prev))
    if notes:
        print("robot_memory_source_held="+repr(notes)[:1800])
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- 로봇용 메모리 원천 검증 보류(미발표/변화 없음 아님): "+repr(notes)[:1800]+"\n")
    if not messages:return False
    lines=[ROBOT_MEMORY_HEADER,"• 조사기관 공개 전망/출하 추계와 실제 메모리 계약·매출을 구분."]
    for kind,rec,prev in messages:
        lines.append("발표일: "+rec["publication_date"]+" · "+("누락 보강/신규 확인" if not prev else "명시적 수정"))
        if kind=="shipment":
            def qty(n,lower):return f"{n:,}대"+(" 초과" if lower else "")
            lines.append(f"• {rec['period']} 글로벌 휴머노이드 출하 {qty(rec['quarter_units'],rec['quarter_lower_bound'])}"+
                         (f"; 해당 연도 누적 {qty(rec['cumulative_units'],rec['cumulative_lower_bound'])}" if rec["cumulative_units"] is not None else "")+".")
            if prev:lines.append(f"• 기존 분기 {qty(prev['quarter_units'],prev['quarter_lower_bound'])} → 신규 {qty(rec['quarter_units'],rec['quarter_lower_bound'])}.")
        else:
            if prev:lines.append(f"• 기존 전망 {prev['start_tbit']:,} → {prev['end_tbit']:,}Tbit; 신규 전망 아래 비교.")
            lines.append(f"• {rec['start_year']}년 {rec['start_tbit']:,}Tbit → {rec['end_year']}년 {rec['end_tbit']:,}Tbit; 대당 {rec['start_gb']}GB → {rec['end_gb']}GB(전망).")
        lines.append(f'• <a href="{html.escape(rec["source_url"],quote=True)}">공개 원천({rec["source_grade"]})</a>')
    if baseline:
        lines += ["<b>① 기존 2026-10-10 전망(신규 발표 아님)</b>",
                  f"• 로봇 브레인용 DRAM 총 수요: {baseline['start_tbit']:,}Tbit → {baseline['end_tbit']:,}Tbit({baseline['end_tbit']/baseline['start_tbit']:.2f}배; 2026년 추정 → 2030년 전망).",
                  f"• 대당 평균 DRAM: {baseline['start_gb']}GB → {baseline['end_gb']}GB; Tbit를 GB로 환산할 때 1Tbit=125GB(십진 기준).",
                  "• 중간 연도 원표 수치 미확인; 임의 보간 금지.",
                  f'• <a href="{ROBOT_MEMORY_BASELINE}">Counterpoint 기존 전망</a>']
    else:lines.append("• 10월 기존 전망 수치 원천 검증 보류; 사용자 자료를 현재 신규 발표로 처리하지 않음.")
    lines += ["<b>② 메모리 연결 및 선행지표</b>",
              "• 로봇 출하량 × 로봇당 DRAM 용량이 비트 수요. 실제 제품별 LPDDR(저전력 DRAM), NAND(낸드플래시), GPU/SoC/ASIC 구성·고객 검증 및 공급계약을 별도 확인.",
              "• 서비스/산업용 로봇의 실제 판매·반복 주문, 배터리·발열·메모리 사양을 확인. 출하 추계가 메모리 구매 확약이나 HBM 공급 부족을 뜻하지 않음."]
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    state.update(shipments=shipments,forecasts=forecasts)
    if baseline:state["baseline"]=baseline
    pending[ROBOT_MEMORY_KEY]=state
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:pending["rss_outage_note"]="Verified robot memory event only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text(("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(([prior] if prior else [])+["\n".join(lines)]))+"\n",encoding="utf-8")
    print("robot_memory_pending_delivery="+str(len(messages)))
    return True



# December 12 global memory model is distinct from the November 27
# semiconductor-cycle warning. Do not replace either confirmed baseline.
JPM_DEC12_KEY = "jpm_memory_cycle_20261212"
JPM_DEC12_EVENT = "jpm-global-memory-20261212-v1"
JPM_DEC12_HEADER = "<b>[JP모건 메모리 가격 정점·LTA·HBM 수익성 — 12/12]</b>"
JPM_DEC12_URL = "https://wallstreetcn.com/articles/3787953"
JPM_DEC12_RSS = "https://dedicated.wallstreetcn.com/rss.xml"
JPM_DEC12_RELAYS = ("https://gmteight.com/content/detail/463333",
                    "https://www.bitget.com/asia/news/detail/12560606247540")
JPM_DEC12_USER_URL = "https://t.me/HANAchina/73896"


def _jpm_dec12_family(item):
    title=_clean(item.get("title") or "").casefold()
    if re.search(r"revis|correct|정정|수정|상향|하향",title):return False
    url=urllib.parse.urlsplit(str(item.get("link") or ""))
    for link in (JPM_DEC12_URL,*JPM_DEC12_RELAYS,JPM_DEC12_USER_URL):
        u=urllib.parse.urlsplit(link)
        if url.hostname==u.hostname and url.path.rstrip("/")==u.path.rstrip("/"):
            return True
    day=str(item.get("published_kst") or "")[:10]
    if not "2026-12-12"<=day<="2026-12-18":return False
    title=_clean(item.get("title") or "").casefold()
    if re.search(r"revis|correct|정정|수정|상향|하향",title):return False
    return bool(re.search(r"j\.?\s*p\.?\s*morgan|摩根大通|jp모건|제이피모건",title)
                and re.search(r"peak|见顶|정점",title)
                and re.search(r"nand",title)
                and re.search(r"dram|profit.*cycle|利润率|수익성",title))


def _jpm_dec12_verified(body):
    low=_clean(body).casefold().replace("’","'")
    zh=(all(x in low for x in ("摩根大通","12月12日","2027年上半年见顶","2028年","轻度过剩",
                                "长","hbm","位元出货量"))
        and bool(re.search(r"nand.{0,35}先于dram走弱",low))
        and bool(re.search(r"2027年传统dram、hbm和nand的平均售价分别上涨38\s*%、96\s*%和24\s*%",low))
        and bool(re.search(r"nand供需将转向宽松.{0,40}价格同比下跌约23\s*%",low))
        and bool(re.search(r"传统dram价格.{0,30}下跌约10\s*%",low))
        and bool(re.search(r"2028年平均售价.{0,30}上涨15\s*%",low))
        and bool(re.search(r"dram超过50\s*%、nand超过40\s*%的位元出货量",low))
        and bool(re.search(r"2028年lta nand价格跌幅约为14\s*%.{0,65}非lta产品约31\s*%",low)))
    en=(bool(re.search(r"j\.?\s*p\.?\s*morgan",low))
        and bool(re.search(r"december\s+12",low))
        and "first half of 2027" in low and "2028" in low
        and bool(re.search(r"nand.{0,45}weaken.{0,30}(?:before|ahead of) dram",low))
        and bool(re.search(r"balance(?:d)? or (?:mild|slight)",low))
        and bool(re.search(r"conventional dram,\s*hbm,?\s*and nand.{0,100}38\s*%,\s*96\s*%,?\s*and 24\s*%",low))
        and bool(re.search(r"prices falling about 23\s*%|prices to fall about 23\s*%",low))
        and bool(re.search(r"conventional dram prices.{0,60}fall about 10\s*%",low))
        and bool(re.search(r"average selling prices.{0,60}(?:rising|rise|increase) 15\s*% in 2028",low))
        and bool(re.search(r"more than 50\s*% of dram and (?:more than|over) 40\s*% of nand bit shipments",low))
        and bool(re.search(r"lta nand prices.{0,60}fall about 14\s*%.{0,120}31\s*%.{0,45}non-lta",low)))
    if not (zh or en):return None
    extra_zh=(all(x in low for x in ("三星","sk海力士","美光","铠侠","闪迪","1.5万亿美元","9000亿美元"))
              and bool(re.search(r"2027年hbm业务平均营业利润率将超过70\s*%",low))
              and bool(re.search(r"60\s*%.{0,35}2024至2026年.{0,20}40\s*%",low))
              and bool(re.search(r"(?:tsr|股东总回报率).{0,30}超过40\s*%",low))
              and bool(re.search(r"2027年预期市盈率不足3倍",low)))
    extra_en=(all(x in low for x in ("samsung","sk hynix","micron","kioxia","sandisk","1.5 trillion","900 billion"))
              and bool(re.search(r"average operating margins.{0,55}(?:exceed|above|over) 70\s*%",low))
              and bool(re.search(r"60\s*%.{0,80}40\s*% in 2024",low))
              and bool(re.search(r"tsr.{0,35}(?:exceed|more than|over) 40\s*%",low))
              and bool(re.search(r"2027 forward price-to-earnings ratios below 3x",low)))
    return {"asp":{"DRAM":[38,-10],"HBM":[96,15],"NAND":[24,-23]},
            "lta_bit_share_lower":{"DRAM":50,"NAND":40},"nand_2028_lta_asp":[-14,-31],
            "cash_and_margin_verified":bool(extra_zh or extra_en)}


def _jpm_dec12_read(url):
    if url!=JPM_DEC12_RSS:return _kb_dec1_read(url)
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0","Accept":"application/rss+xml,application/xml,text/xml"})
    with urllib.request.urlopen(req,timeout=8) as response:
        final=urllib.parse.urlsplit(response.geturl())
        if final.scheme!="https" or final.hostname!="dedicated.wallstreetcn.com" or final.path!="/rss.xml":
            raise ValueError("rss_redirect_mismatch")
        raw=response.read(3_000_001)
    if len(raw)>3_000_000:raise ValueError("rss_oversize")
    for node in ET.fromstring(raw).findall(".//item"):
        if _clean(node.findtext("link")).rstrip("/") != JPM_DEC12_URL:continue
        date=_parse_date(node.findtext("pubDate"))
        if not date or date.astimezone(KST).date()!=dt.date(2026,12,12):continue
        # Include RSS full content when available; do not use another item.
        fields=[node.findtext("title") or "",node.findtext("description") or ""]
        fields += [c.text or "" for c in node if c.tag.rsplit("}",1)[-1]=="encoded"]
        return _clean(" ".join(fields))
    raise ValueError("article_not_in_current_feed")


def _jpm_dec12_alert(rec, supplement=False):
    lines=[JPM_DEC12_HEADER,"기준일: 2026-12-12 · JP모건 글로벌 메모리 보고서 인용 보도",
           "한눈에: <b>2027년 상반기 범용 메모리 정점 전망 · NAND 먼저 약세 · HBM 상승 지속</b>",
           "• 11/27 기존 보고의 광범위한 반도체 정점 미확인·장기계약 가격 주의와 별개인 12/12 메모리 전망.",
           "• JP모건 원 리서치 미열람; 동일 원출처 재게시를 독립 분석으로 계산하지 않음.",
           "<b>① 연간 평균판매단가(ASP) 전망 · 전년 대비</b>"]
    for label,k in (("범용 DRAM","DRAM"),("HBM","HBM"),("NAND","NAND")):
        a,b=rec["asp"][k]
        lines.append(f"• {label} 연간 ASP: 2027년 {a:+d}% → 2028년 {b:+d}% ({b-a:+d}%p).")
    lines += ["• 2027년 2분기부터 상승 동력 둔화, 하반기 수급 민감도 확대; 2028년 DRAM/NAND 균형 또는 소폭 공급과잉 전망.",
              "<b>② 장기공급계약(LTA)과 HBM</b>",
              "• 장기계약 비트 출하 비중: DRAM 50% 초과 / NAND 40% 초과(시장 추정, 정확한 비중 미공개).",
              "• NAND 2028년 ASP: 장기계약 -14% / 비장기계약 -31%(같은 연도 계약군 비교, 하락폭 17%p 차이).",
              "• 선수금·위약금이 현물 조달 절감액보다 클 수 있어 계약 취소 유인이 제한적이라는 추정. 2027년 하반기~2028년 실제 계약 이행이 첫 하강기 검증.",
              "• HBM 우선 웨이퍼 배분과 서버 수요 증가가 범용 DRAM 공급 및 이익 하단을 지지할 가능성."]
    if rec["cash_and_margin_verified"]:
        lines += ["<b>③ 5대 제조사 현금흐름·주주환원 전망</b>",
                  "• 삼성전자·SK하이닉스 2027년 HBM 사업 평균 영업이익률 70% 초과 전망.",
                  "• 삼성전자·SK하이닉스·마이크론·키옥시아·샌디스크 2027~2028년 합산 잉여현금흐름 약 1조5,000억달러; 배당·자사주 매입 약 9,000억달러 예상(확정 환원 아님).",
                  "• 5개사 현금배분 비율: 2024~2026년 40% → 2027~2028년 60%(각각 약, +20%p).",
                  "• 2년 누적 주주환원 수익률(TSR 표기) 40% 초과 추정; 일부 업체 2027년 예상 주가수익비율 3배 미만이라는 보고. 주가수익률 보장 아님."]
    else:
        lines.append("• 5개사 현금흐름·HBM 이익률 세부 문장 검증 보류: 임의 수치 추가 금지.")
    lines += ["<b>④ 원인·실적·증시 영향과 다음 확인</b>",
              "• 18개월 급등한 메모리 원가가 스마트폰/PC 탑재량·판매량을 압박하고 일부 AI 시스템 수요 성장 전망도 하향. 공급 확장과 수요 둔화가 동시에 진행될 경우 가격 압력 확대.",
              "• 범용 DRAM/NAND 이익과 HBM 이익을 분리. 단가 하락이 기업 이익 급락으로 이어지는지는 비트 출하·제품 구성·원가 및 가동률에 달림. 소비자 기기 원가와 AI 서버 조달 비용은 완화될 수 있음.",
              "• 조기경보: NAND·DRAM 실제 계약가격/현물가격, 고객별 LTA 이행·재협상·취소, 비트 출하·재고, HBM 수율·생산능력·단가, 실제 설비투자·현금흐름과 배당/소각 공시.",
              "• 실측과 증권사 추정은 분리. 2028년 가격 하락·이익률 방어는 미래 가설로 확정 사건 아님.",
              f'• <a href="{html.escape(JPM_DEC12_URL,quote=True)}">월스트리트견문 원보도</a>',
              f'• <a href="{html.escape(rec["verified_source"],quote=True)}">실제 검증한 공개 원천</a>']
    if supplement:lines.insert(2,"보충: 기존 가격 전망 유지; 추가 확인된 현금흐름·마진 수치.")
    return "\n".join(lines)+"\n"


def _stage_jpm_dec12(source_errors,now=None,read=None):
    now=now or dt.datetime.now(KST)
    if now.date()<dt.date(2026,12,12):return False
    previous=load_state()
    old=previous.get(JPM_DEC12_KEY) or {}
    if old.get("event_id")==JPM_DEC12_EVENT and old.get("cash_and_margin_verified"):return False
    read=read or _jpm_dec12_read
    notes=[];rec=None
    for url in (JPM_DEC12_URL,JPM_DEC12_RSS,*JPM_DEC12_RELAYS):
        try:
            value=_jpm_dec12_verified(read(url))
            if not value:raise ValueError("body_unverified")
            if rec is None or value["cash_and_margin_verified"]:
                rec={**value,"verified_source":url,"event_id":JPM_DEC12_EVENT,"report_date":"2026-12-12",
                     "source_grade":"attributed_press_body_not_bank_original"}
            if value["cash_and_margin_verified"]:break
        except Exception as exc:notes.append((url,type(exc).__name__))
    if notes:
        print("jpm_dec12_source_held="+repr(notes))
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- JP모건 12/12 원천 일부 검증 보류(미발표 아님): "+repr(notes)+"\n")
    if rec is None or (old.get("event_id")==JPM_DEC12_EVENT and not rec["cash_and_margin_verified"]):return False
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[JPM_DEC12_KEY]=rec
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:pending["rss_outage_note"]="Verified JP Morgan 12/12 report only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(([prior] if prior else [])+[_jpm_dec12_alert(rec,bool(old)).strip()])+"\n",encoding="utf-8")
    print("jpm_dec12_pending_delivery=true")
    return True



# December 12 report was delivered as a headline in #718. Recover only
# verified missing numerical evidence; never replay the review as a new cut.
NAND_DEC12_KEY = "nand_dec12_capacity_spot_evidence"
NAND_DEC12_HEADER = "<b>[NAND 증설 검토·웨이퍼 투입량·현물가격 — 12/12 보강]</b>"
NAND_DEC12_SPOT_URLS = (
    "https://www.trendforce.com/news/2026/12/02/insights-memory-spot-price-update-512gb-tlc-wafer-spot-prices-fall-8-18-on-weak-nand-demand-outlook-for-the-coming-quarter/",
    "https://www.trendforce.com/news/2026/12/09/insights-memory-spot-price-update-512gb-tlc-nand-wafer-spot-prices-tumble-20-46-amid-inventory-sell-offs/",
)
NAND_DEC12_CAPACITY_URLS = (
    "https://m.koreaherald.com/article/10962759",
    "https://search.newspim.com/news/view/20261207000502",
    "https://biz.chosun.com/en/en-it/2026/12/04/IJQDPKUPZJAN7JE5EFW5HUCEIE/",
)
NAND_DEC12_REVIEW_URLS = (
    "https://www.techpowerup.com/355720/nand-flash-giants-reconsider-capacity-expansion-as-prices-continue-to-fall",
    "https://www.digitalfocus.news/news/articleView.html?idxno=26245",
    "https://www.tweaktown.com/news/115241/samsung-sk-hynix-and-micron-reportedly-reconsider-nand-expansion-plans-as-prices-tumble/index.html",
)
NAND_DEC12_M17 = "https://news.skhynix.com/en/fab-facility-investment-2026/"
NAND_DEC12_SHARE = "https://counterpointresearch.com/en/insights/nand-revenue-jumps-23-percent-to-a-record-on-just-6-percent-bit-growth-samsung-leads"


def _nand_dec12_review_family(item):
    title=_clean(str(item.get("title") or "")).casefold()
    # Leave any future revision, cancellation or official decision eligible.
    if re.search(r"revis(?:ed|ion)|correct|confirm|cancell?ed|official|정정|확정|공시|취소|계약 해지|상향|하향",title):
        return False
    day=str(item.get("published_kst") or "")[:10]
    if day and not "2026-12-11"<=day<="2026-12-13":return False
    u=urllib.parse.urlsplit(str(item.get("link") or ""))
    for link in NAND_DEC12_REVIEW_URLS:
        v=urllib.parse.urlsplit(link)
        if ((u.hostname or "").removeprefix("www.")==(v.hostname or "").removeprefix("www.")
                and u.path.rstrip("/")==v.path.rstrip("/")
                and (not v.query or urllib.parse.parse_qs(u.query).get("idxno")==["26245"])):
            return True
    day=str(item.get("published_kst") or "")[:10]
    if not "2026-12-11"<=day<="2026-12-13":return False
    return bool(re.search(r"nand|낸드",title)
        and re.search(r"삼성|sk하이닉스|samsung|sk hynix|micron",title)
        and re.search(r"reconsider.{0,35}expansion|weigh.{0,20}capex|증설 축소 검토|증설 재검토",title))


def _nand_dec12_spot(body, index):
    # Do not infer old price by dividing by a rounded weekly percentage.
    low=_clean(body).casefold()
    price=("12.659","10.069")[index]
    pct=("8.18","20.46")[index]
    day=("nov. 30","dec. 7")[index]
    return bool("512gb tlc" in low and "spot price" in low
        and re.search(r"(?:fell|fall|dropped|tumble|down|decline|plung)[^.;]{0,100}?"+re.escape(pct)+r"\s*%",low)
        and day in low and re.search(r"(?:us\s*\$|\$)\s*"+re.escape(price)+r"\b",low))


def _nand_dec12_capacity(body):
    low=_clean(body).casefold()
    # Require a quarterly denominator and the original periods for BOTH
    # companies. Reject the explicitly wrong monthly version.
    if "omdia" in low and "ymtc" in low and "solidigm" in low:
        q=bool(re.search(r"quarterly nand wafer input|wafer(?:s| input).{0,45}per quarter|quarterly wafer input",low))
        dates=(bool(re.search(r"first quarter of 2026|q1 2026|1q26",low))
               and bool(re.search(r"fourth quarter of 2027|q4 2027|4q27",low))
               and bool(re.search(r"early 2024|first quarter of 2024|q1 2024",low)))
        values=all(re.search(r"\b"+v+r"\b",low) for v in (r"345,?000",r"666,?000",r"450,?000",r"525,?000"))
        monthly=bool(re.search(r"monthly.{0,50}666,?000|666,?000.{0,25}per month",low))
        if q and dates and values and not monthly:return True
    return bool("옴디아" in low and "솔리다임" in low and "ymtc" in low
        and "분기별" in low and "2024년 1분기" in low and "올해 1분기" in low and "내년 4분기" in low
        and all(re.search(v,low) for v in (r"34만\s*5000장|34만\s*5,?000장",r"66만\s*6000장|66만\s*6,?000장",r"45만장|45만\s*장",r"52만\s*5000장|52만\s*5,?000장"))
        and not re.search(r"월간.{0,30}66만|월\s*웨이퍼.{0,30}66만",low))


def _nand_dec12_share(body):
    low=_clean(body).casefold()
    return bool("counterpoint research" in low and "q3 2026" in low
        and re.search(r"samsung.{0,80}24\s*%\s*bit shipment share.{0,60}28\s*%\s*revenue share",low)
        and re.search(r"sk hynix.{0,50}21\s*%.{0,20}19\s*%",low)
        and re.search(r"ymtc.{0,100}16\s*%.{0,150}fifth.{0,40}13\s*%",low)
        and "enterprise ssd" in low)


def _stage_nand_dec12_evidence(source_errors,now=None,read=None):
    now=now or dt.datetime.now(KST)
    if now.date()<dt.date(2026,12,12):return False
    read=read or _kb_dec1_read
    previous=load_state()
    old=dict(previous.get(NAND_DEC12_KEY) or {})
    record=dict(old)
    notes=[];parts=[];links=[]
    def checked(url,check):
        try:
            body=read(url)
            if not check(body):raise ValueError("body_or_scope_unverified")
            return True
        except Exception as exc:
            notes.append((url,type(exc).__name__))
            return False
    if not old.get("spot_id"):
        verified=[checked(u,lambda b,i=i:_nand_dec12_spot(b,i)) for i,u in enumerate(NAND_DEC12_SPOT_URLS)]
        if all(verified):
            record.update(spot_id="tf-512gb-tlc-20261207-v1",spot_dates=["2026-11-30","2026-12-07"],
                          spot_usd=[12.659,10.069],spot_weekly_pct=[-8.18,-20.46],
                          spot_sources=list(NAND_DEC12_SPOT_URLS))
            parts += ["<b>① 512Gb TLC 현물 호가 — 공식 관측</b>",
                      "• NAND 현물 호가 11/30: 12.659달러",
                      "• NAND 현물 호가 12/07: 10.069달러",
                      "• 전주 대비 -2.590달러(-20.46%); 직전 주 하락률 -8.18% → 이번 주 -20.46%(-12.28%p).",
                      "• 최종 수요 약세·유통/모듈 업체 재고 과잉·현금 확보 목적 매도. 현물 호가≠대형 고객 계약가≠소매 SSD 가격."]
            links+=list(NAND_DEC12_SPOT_URLS)
    if not old.get("capacity_id"):
        valid=[]
        for u in NAND_DEC12_CAPACITY_URLS:
            if checked(u,_nand_dec12_capacity):valid.append(u)
            if len(valid)>=2:break
        if len(valid)>=2:
            record.update(capacity_id="omdia-q4-2027-nand-quarterly-202612-v1",
                          quarterly_wafer_input={"YMTC":{"2026Q1":345000,"2027Q4":666000},
                                                "SK_hynix_Solidigm":{"2024Q1":525000,"2026Q1":450000,"2027Q4":450000}},
                          capacity_sources=valid,capacity_grade="two_reports_same_Omdia_estimate_not_original")
            parts += ["<b>② 웨이퍼 투입량 — 분기당 장수</b>",
                      "• YMTC 분기 투입량: 2026년 1Q 345,000장 → 2027년 4Q 666,000장(+93.0%).",
                      "• SK하이닉스 분기 투입량: 2024년 1Q 525,000장 → 2026년 1Q 450,000장(-14.3%).",
                      "• SK하이닉스 분기 전망: 2026년 1Q 450,000장 → 2027년 4Q 450,000장(0.0%).",
                      "• 2027년 4Q 투입량 비교: SK하이닉스 450,000장 / YMTC 666,000장(+48.0%).",
                      "• 단위 정정: 666,000장은 월간이 아니라 분기 투입량. 옴디아 원표 미열람, 동일 조사기관 인용 보도 대조. SK하이닉스는 솔리다임 포함.",
                      "• 웨이퍼 투입량 역전≠양품 비트 출하·매출·이익 역전. 층수, 칩 밀도, 수율, 제품 구성에 따라 결과가 달라짐."]
            links+=valid
    if not old.get("share_id") and checked(NAND_DEC12_SHARE,_nand_dec12_share):
        record.update(share_id="counterpoint-nand-2026q3-bit-revenue-v1",
                      bit_share={"Samsung":24,"SK_hynix":21,"YMTC":16},revenue_share={"Samsung":28,"SK_hynix":19,"YMTC":13},
                      share_source=NAND_DEC12_SHARE)
        parts += ["<b>③ 2026년 3Q NAND 비트 출하·매출 점유율</b>",
                  "• 비트 출하 점유율: 삼성전자 24% / SK하이닉스 21% / YMTC 16%.",
                  "• 매출 점유율: 삼성전자 28% / SK하이닉스 19% / YMTC 13%.",
                  "• YMTC 3Q 매출 점유율 13%·매출 순위 5위. 기존 2Q 14% 추적치와 이번 공식 설명(전분기비 소폭 하락)이 불일치해 직접 비교 보류.",
                  "• 기업용 SSD 제어기 및 고부가 제품 비중이 경쟁력 차이. 비트 출하 점유율과 매출 점유율을 혼합하지 않음."]
        links.append(NAND_DEC12_SHARE)
    if notes:
        print("nand_dec12_evidence_held="+repr(notes))
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- NAND 증설·현물 원천 검증 보류(미발표 아님): "+repr(notes)+"\n")
    if not parts:return False
    # Official M17 is context, not a newly signed or cancelled fab order.
    m17=checked(NAND_DEC12_M17,lambda b: all(x in _clean(b).casefold() for x in ("m17","19.1 trillion won","december 2028","nand","cleanroom")))
    headlines=[]
    if record.get("spot_id")!=old.get("spot_id"):headlines.append("NAND 현물 호가 -20.46%")
    if record.get("capacity_id")!=old.get("capacity_id"):headlines.append("2027년 말 YMTC 분기 투입량 SK 대비 +48% 전망")
    if record.get("share_id")!=old.get("share_id"):headlines.append("YMTC 비트 점유율 16%·매출 13%")
    lines=[NAND_DEC12_HEADER,"기준일: 2026-12-12 검토 보도 · 수치별 관측기간 별도",
           "한눈에: <b>"+" · ".join(headlines)+"</b>",
           "• 기존 #718은 증설 축소 검토 보도를 제목 형태로 송출. 이번은 미포함 정량 근거·단위 정정이며 새로운 감산 확정이 아님."]
    lines+=parts
    lines += ["<b>④ 설비투자·수급 해석과 다음 확인</b>",
              "• 이전 #718의 삼성전자·SK하이닉스·마이크론 증설 재검토 보도와 연결. 모건스탠리 원 리서치 미열람; 기업별 축소 금액·장비 발주 취소·공장 폐기 공식 확인 전."]
    for u in NAND_DEC12_REVIEW_URLS:
        if checked(u,lambda b: bool(re.search(r"morgan stanley|모건스탠리",_clean(b),re.I) and re.search(r"considering|reconsider|검토",_clean(b),re.I) and re.search(r"nand|낸드",_clean(b),re.I))):
            links.append(u);break
    if m17:
        lines.append("• SK하이닉스 8/7 공식 발표: 청주 M17 투자 19조1,000억원, 첫 클린룸 2028년 12월 목표. 기존 승인 계획과 실제 장비 설치·양산은 별개.")
        links.append(NAND_DEC12_M17)
    else:lines.append("• 청주 M17 공식 원천 재조회 보류; 기존 투자 취소로 간주하지 않음.")
    if notes and STATUS_PATH.exists():
        with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- NAND 보충 원천 미검증: "+repr(notes)+"\n")
    lines += ["• 가격 하락 → 수익성 압박 → 증설 속도 조절 가능. 중국 장비 조달·수율·가동 지연이 있으면 예상 비트 공급 증가폭 축소 가능.",
              "• 장비 발주·공시·공장별 반입·가동률·비트 출하·계약가격·재고·현금 회수 및 기업용 SSD 고부가 제품 비중을 확인.",
              "• 소비자용 NAND 가격 하락이 AI용 제품 계약가·전체 메모리 기업 이익에 동일하게 반영된다고 단정하지 않음."]
    for u in dict.fromkeys(links):
        lines.append(f'• <a href="{html.escape(u,quote=True)}">직접 검증 원천</a>')
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[NAND_DEC12_KEY]=record
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:pending["rss_outage_note"]="Verified NAND Dec12 detail only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(["\n".join(lines)]+([prior] if prior else []))+"\n",encoding="utf-8")
    print("nand_dec12_evidence_pending=true")
    return True



# Separate omitted details from the already delivered Dec 12/13 reports.
# Each evidence section has its own ACK-gated identity. Old survey dates
# are preserved; no reprint is promoted to a new customer order.
DEC13_DETAIL_KEY = "memory_dec13_revision_order_detail"
DEC13_DETAIL_HEADER = "<b>[메모리 전망 하향·가격·지역별 주문 — 12/13 보강]</b>"
DEC13_JPM_DETAIL = "https://theddari.com/en/trends/telegram/1600798466/90008"
# Same attributed repost family, never independent bank-original verification.
# Each alternative is accepted only after the existing full-body numeric gate.
DEC13_JPM_DETAIL_SOURCES = (
    "https://t.me/habit4117/90008?embed=1",
    DEC13_JPM_DETAIL,
    "https://tele.wiki/t/post/585539856",
    "https://etoland.co.kr/b/freebbs/article/9657415",
    "https://www.fmkorea.com/10651348997",
)
DEC13_TF_ORDER = "https://www.trendforce.com/presscenter/news/20261125-13321.html"
DEC13_TF_MLC = "https://www.trendforce.com/research/download/RP261130GI"
DEC13_MLC_ELEC = "https://www.thelec.net/news/articleView.html?idxno=16040"
DEC13_INFOMAX = (
    "https://news.einfomax.co.kr/news/articleViewAmp.html?idxno=4449316",
    "https://kbthink.com/news-list/view.html?newsId=20261213090900707",
    "https://en.infomaxai.com/news/articleView.html?idxno=152799",
)
DEC13_BERNSTEIN = "https://en.sedaily.com/world/2026/12/09/nand-prices-may-peak-within-six-months-testing-koreas-boom"


def _dec13_reprint_family(item):
    title=_clean(str(item.get("title") or "")).casefold()
    day=str(item.get("published_kst") or "")[:10]
    if not "2026-12-13"<=day<="2026-12-15":return False
    if re.search(r"정정|수정|철회|correction|retract|revised",title):return False
    return bool(re.search(r"낸드 현물가 한 주 새 20% 급락.{0,25}메모리 피크아웃 우려",title))


def _dec13_jpm_repost_family(item):
    # Route exact known repost identities and fully verified same-report copies
    # to the supplemental semantic gate instead of the generic news alert.
    url=urllib.parse.urlsplit(str(item.get("link") or ""))
    for source in DEC13_JPM_DETAIL_SOURCES:
        candidate=urllib.parse.urlsplit(source)
        if (url.hostname or "").removeprefix("www.") == (candidate.hostname or "").removeprefix("www.") and url.path.rstrip("/") == candidate.path.rstrip("/"):
            return True
    day=str(item.get("published_kst") or "")[:10]
    title=_clean(item.get("title") or "")
    if not "2026-12-12"<=day<="2026-12-18" or re.search(r"정정|철회|correction|retract",title,re.I):
        return False
    return _dec13_jpm_values(item.get("description") or "")


def _dec13_jpm_values(body):
    low=_clean(body).casefold()
    # The public repost is NOT the bank's original report. Require the
    # actual old-to-new directions, all three newly published annual ASP
    # values, and the ASIC/HBM scope. Reject an updated number or direction.
    return bool("jp모건" in low and "46쪽" in low
        and re.search(r"2027년.{0,45}38\s*%,\s*96\s*%,\s*24\s*%",low)
        and re.search(r"2028년 전망은 각각\s*10\s*%\s*하락,\s*15\s*%\s*상승,\s*23\s*%\s*하락",low)
        and re.search(r"2028년 (?:일반|범용)\s*dram 전망은\s*7\s*%\s*상승에서\s*10\s*%\s*하락",low)
        and re.search(r"nand 전망은\s*4\s*%\s*하락에서\s*23\s*%\s*하락",low)
        and re.search(r"asic 고객.{0,100}칩당 hbm 용량.{0,100}2028년.{0,60}hbm 비트 수요.{0,30}거의 절반",low))


def _dec13_ddr4_values(body):
    low=_clean(body).casefold()
    return bool("ddr4 1gx8 3200" in low and "spot price" in low
        and re.search(r"1\.85\s*%\s*from us\$\s*41\.57 last week \(dec\.\s*2\) to us\$\s*40\.80 this week \(dec\.\s*8\)",low))


def _dec13_mlc_elec(body):
    low=_clean(body).casefold()
    return bool("128" in low and "mlc" in low and ("contract" in low or "average price" in low)) and bool(
        "28.17" in low and "30.61" in low and "7.97%" in low
        and "november" in low and "october" in low and "23 months" in low
        and "slc" in low and "tlc" in low)


def _dec13_mlc_relay(body):
    low=_clean(body).casefold()
    return bool("128gb" in low and "mlc" in low and "28.17" in low and "7.97%" in low
        and ("11월" in low or "november" in low)
        and ("2024년 12월" in low or "december 2024" in low)
        and ("고정거래" in low or "fixed transaction" in low or "contract price" in low)
        and "slc" in low and "tlc" in low)


def _dec13_mlc_primary(body):
    low=_clean(body).casefold()
    return bool("mlc" in low and "slc" in low and "tlc" in low and "pslc" in low
        and re.search(r"customers are switching to slc and tlc|losing customers to slc, tlc",low)
        and re.search(r"contract prices.{0,80}falling",low))


def _dec13_order_values(body):
    low=_clean(body).casefold().replace("’","'")
    # Match both scopes in the SAME dated official report. The source has
    # no volume ratios: categorical absorption only.
    return bool("2027" in low and "server dram bit demand outside long-term agreements" in low
        and re.search(r"north american csps quickly absorbed the resulting supply availability",low)
        and re.search(r"chinese csps began scaling back their enterprise ssd procurement plans for 2027",low)
        and re.search(r"reductions have exceeded the additional orders placed by north american csps",low))


def _dec13_bernstein_values(body):
    low=_clean(body).casefold()
    return bool("bernstein" in low and "nand" in low and "dram" in low
        and re.search(r"nand.{0,90}within (?:the next )?(?:six|6) months",low)
        and re.search(r"dram.{0,90}within (?:the next )?(?:12|twelve) months",low)
        and "440,000" in low and "230,000" in low
        and "2.7 million" in low and "1.6 million" in low
        and "$1,300" in low and "$760" in low
        and "outperform" in low and "market perform" in low
        and "2028" in low)


def _dec13_bernstein_relay(body):
    low=_clean(body).casefold()
    ko=all(x in low for x in ("번스타인","6개월","12개월","44만원","23만원","270만원","160만원","760달러","시장수익률"))
    return bool((ko and re.search(r"1천300달러|1,300달러",low)) or _dec13_bernstein_values(low))


def _dec13_samsung_relay(body):
    low=_clean(body).casefold()
    return bool("삼성증권" in low and "지난 9일" in low
        and re.search(r"내년 d램 가격이 안정적인 흐름",low)
        and re.search(r"낸드는 내년 2분기부터.{0,45}(?:asp|평균판매가격).{0,20}하락",low)
        and "가격 저항" in low and "우선순위" in low)


# Distinct dated comparison, not a new December 14 broker report.
# The previous figure is also present in the user-provided JP Morgan chart.
DEC13_JPM_2027_OLD_SOURCES = (
    "https://finance.eastmoney.com/a/202608103836859348.html",
    "https://fund.eastmoney.com/a/202608103836859348.html",
    "https://chaosaiagent.com/foreign-research/jpm-global-memory-tam-snd-2026-08-09/tab1.html?embed=1",
)
DEC13_JPM_2027_NEW_SOURCES = (
    "https://www.druckfin.com/en/articles/jp-morgan-memory-prices-peak-in-1h27-and-nand-cracks-first-but-long-term-contrac-20261212",
    "https://qihan.ai/docs/daily-digests/2026-12-13-b7ef14ecb3.html",
)
DEC13_JPM_2027_EVENT = "jpm-20261212-dram-2027-revision-and-balance-v1"


def _dec13_jpm_2027_old(body):
    low = _clean(body).casefold().replace("％", "%").replace("−", "-")
    # Match the August 9 report's DRAM ASP, not another product's 29%.
    zh = ("摩根大通" in low and "8月9日" in low
          and re.search(r"dram\s*平均售价.{0,100}?2027年再涨\s*29\s*%.{0,35}?2028年仍上涨\s*7\s*%", low))
    dated_table = ("jpmorgan global memory tam and s&d update" in low
                   and "2026.08.09" in low
                   and re.search(r"dram\s*tam.{0,100}?27e\s*\+\s*29\s*%.{0,55}?28e\s*\+\s*7\s*%", low))
    return bool(zh or dated_table)


def _dec13_jpm_2027_new(body):
    low = _clean(body).casefold().replace("％", "%").replace("−", "-")
    en = (re.search(r"j\.?\s*p\.?\s*morgan", low)
          and "december 12, 2026" in low
          and re.search(r"both dram and nand.{0,100}?balance or slight over[- ]supply in 2028", low)
          and re.search(r"conventional dram.{0,100}?average selling prices up\s*38\s*%\s*in 2027 and down\s*10\s*%\s*in 2028", low)
          and re.search(r"nand.{0,100}?24\s*%\s*rise in 2027 followed by a\s*23\s*%\s*fall in 2028", low)
          and "shortage in 2027" in low)
    zh = ("摩根大通" in low and "2026年12月12日" in low
          and re.search(r"2027e?\s*短缺.{0,100}?dram与nand.{0,30}?2028e?.{0,30}?平衡或轻微供过于求", low)
          and re.search(r"常规dram\s*\+\s*38\s*%\s*/\s*-\s*10\s*%", low)
          and re.search(r"nand\s*\+\s*24\s*%\s*/\s*-\s*23\s*%", low))
    return bool(en or zh)


def _stage_dec13_details(source_errors,now=None,read=None):
    now=now or dt.datetime.now(KST)
    if now.date()<dt.date(2026,12,13):return False
    previous=load_state()
    old=dict(previous.get(DEC13_DETAIL_KEY) or {})
    rec=dict(old)
    read=read or _kb_dec1_read
    sections=[];headlines=[];links=[];notes=[];cache={}
    def checked(url,check):
        try:
            if url not in cache:
                try:cache[url]=(read(url),None)
                except Exception as exc:cache[url]=("",exc)
            body,exc=cache[url]
            if exc:raise exc
            if not check(body):raise ValueError("body_or_scope_unverified")
            return True
        except Exception as exc:
            notes.append((url,type(exc).__name__))
            return False
    def relay(check):
        for u in DEC13_INFOMAX:
            if checked(u,check):return u
        return ""
    parent=previous.get(JPM_DEC12_KEY) or {}
    if not old.get("jpm_revision_id") and parent.get("event_id")==JPM_DEC12_EVENT and parent.get("asp")=={"DRAM":[38,-10],"HBM":[96,15],"NAND":[24,-23]}:
        jpm_source = next((u for u in DEC13_JPM_DETAIL_SOURCES if checked(u,_dec13_jpm_values)), "")
        if jpm_source:
            rec.update(jpm_revision_id="jpm-20261212-asp-old-vs-new-repost-v1",
                       jpm_revision={"DRAM":[7,-10],"NAND":[-4,-23]},
                       jpm_asic_2028="nearly_half_hbm_bit_demand",
                       jpm_source=jpm_source,jpm_grade="public_repost_matches_confirmed_new_values_old_values_not_independently_verified")
            headlines.append("2028 DRAM -17%p·NAND -19%p")
            sections += ["<b>① JP모건 기존 전망 대비 하향 — 재전달 자료</b>",
                         "• 2028년 범용 DRAM 수정: +7% → -10% (-17%p).",
                         "• 2028년 NAND 수정: -4% → -23% (-19%p).",
                         "• 2028년 ASIC 고객 비중: HBM 비트 수요의 거의 절반 전망. 정확한 비율 미공개; 50% 확정치로 표시 금지.",
                         "• 2028년까지 HBM 공급 부족·고부가 제품 확대·칩당 용량 증가 전망. HBM 2028년 ASP +15%는 12/12 기발송 수치.",
                         "• 확인 수준: 12/12 리포트의 기발송 신규 ASP와 일치하는 공개 재전달 본문; 기존 전망 수치·ASIC 비중은 은행 원문 독립확인 전. 12/13 신규 리포트가 아님."]
            links.extend([jpm_source,parent.get("verified_source") or JPM_DEC12_URL])
    # Recover a missing comparison independently of the already delivered 2028
    # revisions. Both dated report attributions must be verified on this scan.
    # Neither a chart pixel estimate nor a missing old value can acknowledge it.
    if (now.date() >= dt.date(2026,12,14)
            and not old.get("jpm_2027_revision_id")
            and rec.get("jpm_revision_id") == "jpm-20261212-asp-old-vs-new-repost-v1"
            and parent.get("event_id") == JPM_DEC12_EVENT
            and parent.get("asp") == {"DRAM":[38,-10],"HBM":[96,15],"NAND":[24,-23]}):
        old_src = next((u for u in DEC13_JPM_2027_OLD_SOURCES if checked(u,_dec13_jpm_2027_old)), "")
        new_src = next((u for u in DEC13_JPM_2027_NEW_SOURCES if checked(u,_dec13_jpm_2027_new)), "")
        if old_src and new_src:
            rec.update(jpm_2027_revision_id=DEC13_JPM_2027_EVENT,
                       jpm_2027_revision={"DRAM":[29,38]},
                       jpm_2027_old_report_date="2026-08-09",
                       jpm_2027_new_report_date="2026-12-12",
                       jpm_2027_sources=[old_src,new_src],
                       jpm_balance_2028={"DRAM":"balance","NAND":"slight_surplus",
                                         "grade":"user_chart_direction_relay_confirms_combined_balance_or_surplus",
                                         "exact_sufficiency_pct":None,"exact_bit_volume":None},
                       jpm_2027_grade="two_dated_attributed_reports_and_user_chart_bank_original_unverified")
            headlines.insert(0,"2027 DRAM +29% → +38% (+9%p)")
            sections += ["<b>⑧ JP모건 2027년 ASP 상향·수급 전환 — 12/12 전망 보충</b>",
                         "• 2027년 범용 DRAM 수정: +29% → +38% (+9%p).",
                         "• 비교 기준: 2026년 8월 9일 보고서 공개 인용치와 12월 12일 보고서 공개 인용치; 직전 모든 중간 전망 및 은행 원본 미확인.",
                         "• DRAM 수급 방향: 2026~2027년 공급 부족 → 2028년 수급 균형 전망.",
                         "• NAND 수급 방향: 2026~2027년 공급 부족 → 2028년 소폭 공급과잉 전망.",
                         "• 두 수급 방향은 제공 차트 기준; 공개 재인용 본문은 두 품목의 균형 또는 소폭 과잉을 확인. 정확한 수급률·비트 물량 원표 미확보; 차트 높이 역산 금지.",
                         "• 2028년 DRAM·NAND 하향폭과 HBM 전망은 기존 발송 내용으로 재경보하지 않음. 12/14 신규 은행 보고서가 아님.",
                         "• 원인: 높은 메모리 원가로 기기당 탑재량 증가 둔화; AI 하드웨어 설비투자 전망의 대폭 축소와 구분.",
                         "• 실적·증시 영향: 2027년 범용 DRAM 가격 전망 개선과 2028년 공급 완화 위험을 함께 판단. HBM 제품 구성·장기계약 이행·출하가 이익 방어 조건이며 확정 주가 방향 아님.",
                         "• 다음 확인: 실제 비트 수요·공급·재고, 현물/계약가격, 생산능력·가동률, 장기계약 재협상, 기기당 탑재량. 수급률 원표 확인 시에만 정량 추세 추가."]
            links.extend([old_src,new_src])
    if not old.get("ddr4_id") and checked(NAND_DEC12_SPOT_URLS[1],_dec13_ddr4_values):
        rec.update(ddr4_id="tf-ddr4-8gb-3200-week-20261208-v1",
                   ddr4={"dates":["2026-12-02","2026-12-08"],"usd":[41.57,40.80],"reported_pct":-1.85,"grade":"publisher_body"},
                   ddr4_source=NAND_DEC12_SPOT_URLS[1])
        headlines.append("DDR4 현물 -1.85%")
        sections += ["<b>② DDR4 8Gb 현물 호가 — 공식 관측</b>",
                     "• DDR4 현물 호가 12/02: 41.57달러",
                     "• DDR4 현물 호가 12/08: 40.80달러",
                     "• DDR4 주간 변동률: -1.85%. 12/9 TrendForce 주간 발표; DDR4 1Gx8 3200MT/s 동일 품목. 최신 일중 가격이 아닌 해당 주간 관측값.",
                     "• 소비 수요 부진과 연말 재고 점검으로 DDR4·재생칩·RDIMM도 가격 약세. 현물 호가를 제조사의 장기계약가로 혼동하지 않음."]
        links.append(NAND_DEC12_SPOT_URLS[1])
    if not old.get("mlc_id") and checked(DEC13_MLC_ELEC,_dec13_mlc_elec):
        u=relay(_dec13_mlc_relay)
        if u:
            primary=checked(DEC13_TF_MLC,_dec13_mlc_primary)
            rec.update(mlc_id="dramexchange-128gb-mlc-202611-v1",
                       mlc={"months":["2026-10","2026-11"],"usd":[30.61,28.17],"reported_pct":-7.97,
                            "grade":"two_news_sources_attributing_dramexchange_not_paid_table"},
                       mlc_sources=[DEC13_MLC_ELEC,u],mlc_primary_mechanism_verified=primary)
            headlines.append("MLC 계약가 -7.97%")
            sections += ["<b>③ 128Gb MLC 고정거래가격 — 월간 비교</b>",
                         "• MLC 계약가격 10월: 30.61달러",
                         "• MLC 계약가격 11월: 28.17달러",
                         "• MLC 월간 변동률: -7.97%. 메모리카드·USB용 128Gb MLC, 2024년 12월 이후 첫 하락(23개월 만). D램익스체인지 인용 독립 취재매체 2곳, 유료 원표 미열람.",
                         "• 고가 MLC 수요가 SLC(1비트/셀)·TLC(3비트/셀)로 전환. 산업용 신뢰성 재검증·대체 저장장치 비용은 별개; 전체 기업용 SSD 계약가 하락으로 확대 해석 금지."]
            links.extend([DEC13_MLC_ELEC,u])
            if primary:
                sections.append("• TrendForce 11/30 공개 요약에서 MLC→SLC·TLC 및 pSLC 전환, MLC 계약가 하락 방향 확인.")
                links.append(DEC13_TF_MLC)
            else:sections.append("• TrendForce 공식 공개 요약의 이번 운영 재조회 보류; MLC 가격 수치의 직접 원표 검증과 구분.")
    if not old.get("order_id") and checked(DEC13_TF_ORDER,_dec13_order_values):
        rec.update(order_id="tf-20261125-dram-vs-essd-regional-absorption-v1",
                   order_report_date="2026-11-25",order_demand_year=2027,
                   server_dram_non_lta_absorbed=True,essd_us_increment_below_china_cut=True,
                   confirmed_cancelled_signed_contracts=None,order_volumes=None,order_source=DEC13_TF_ORDER)
        headlines.append("서버 DRAM 흡수·eSSD 미달")
        sections += ["<b>④ 지역별 주문 흡수 차이 — 11/25 공식 조사</b>",
                     "• 서버 DRAM: 중국 일부 CSP의 2027년 비장기계약 비트 수요 축소 → 북미 CSP가 잔여 공급 흡수.",
                     "• 기업용 SSD: 중국 CSP의 2027년 주문 감소 → 북미 CSP 추가 주문이 감소분에 미달.",
                     "• 기존 11/19 NAND 경보와 연결된 11/25 조사 내용 보강. 12/13 신규 주문 취소·계약 변경 아님. 실제 감축/추가 물량·비율·고객 실명·서명 계약 취소 건수 미공개.",
                     "• 서버 DRAM은 북미 AI 수요 및 HBM 우선 생산으로 상대적 방어; 기업용 SSD는 전체 비트 수급·가격 교섭력이 약해질 위험. 중국 GPU 확보·재고와 북미 신규 주문을 분리 추적."]
        links.append(DEC13_TF_ORDER)
    if not old.get("bernstein_id") and checked(DEC13_BERNSTEIN,_dec13_bernstein_values):
        u=relay(_dec13_bernstein_relay)
        if u:
            rec.update(bernstein_id="bernstein-20261207-target-cut-detail-v1",bernstein_report_date="2026-12-07",
                       bernstein_peak_months={"NAND":6,"DRAM":12},bernstein_target_krw={"Samsung":[440000,230000],"SK_hynix":[2700000,1600000]},
                       bernstein_micron_target_usd=[1300,760],bernstein_micron_rating=["outperform","market_perform"],
                       bernstein_sources=[DEC13_BERNSTEIN,u],bernstein_grade="two_news_sources_not_broker_original")
            headlines.append("번스타인 목표주가 하향 세부")
            sections += ["<b>⑤ 번스타인 12/7 전망·목표주가 보강</b>",
                         "• NAND 정점: 보고서 발표 후 6개월 이내 / DRAM 정점: 12개월 이내; 2028년 완만한 정상화 전망. 12/9 기존 일반 기사 발송의 세부 수치 보강.",
                         "• 삼성전자 목표주가: 440,000원 → 230,000원 (-47.7%). 시장수익률 상회 유지.",
                         "• SK하이닉스 목표주가: 2,700,000원 → 1,600,000원 (-40.7%). 시장수익률 상회 유지.",
                         "• 마이크론 목표주가 기존: 1,300달러",
                         "• 마이크론 목표주가 수정: 760달러",
                         "• 마이크론 목표주가 하향률: -41.5%. 시장수익률 상회 → 시장수익률 수준.",
                         "• 증권사 목표·의견이며 실제 주가·확정 이익 아님. 독립 보도 대조, 원 리서치 미열람."]
            links.extend([DEC13_BERNSTEIN,u])
    if not old.get("samsung_context_id"):
        u=relay(_dec13_samsung_relay)
        if u:
            rec.update(samsung_context_id="samsung-research-20261209-essd-price-resistance-press-v1",
                       samsung_report_date="2026-12-09",samsung_nand_asp_decline_from="2027Q2",samsung_source=u)
            headlines.append("삼성증권 eSSD 가격 저항")
            sections += ["<b>⑥ 삼성증권 12/9 전망 — 연합인포맥스 인용</b>",
                         "• 2027년 DRAM 가격 안정적 흐름 vs NAND는 2분기부터 ASP 하락 전망. eSSD는 AI 성능 직접 기여도가 상대적으로 낮아 예산 우선순위·가격 저항에 노출.",
                         "• 12/1 KB증권 공급충족률 DRAM 50~60%, NAND 60~70% 및 재고 10일 미만은 기존 전망(신규 발표 아님). 기관·시점·품목 기준 차이; 현재 공급충족률 실측으로 재사용 금지."]
            links.append(u)
    if notes:
        print("dec13_detail_source_held="+repr(list(dict.fromkeys(notes))))
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:
                f.write("- 12/13 메모리 보강 원천 일부 검증 보류(미발표 아님): "+repr(list(dict.fromkeys(notes)))+"\n")
    if not sections:return False
    basis = ("기준일: 2026-12-12 리포트 · 12/14 이후 누락 보충"
             if rec.get("jpm_2027_revision_id") != old.get("jpm_2027_revision_id")
             else "기준일: 2026-12-13 재보도·보강 · 실제 관측/발표일 별도")
    lines=[DEC13_DETAIL_HEADER,basis,
           "한눈에: <b>"+" · ".join(headlines)+"</b>",
           "• 기존 #719 JP모건 전망, #720 NAND 512Gb TLC 현물 -20.46%, #721 연합인포맥스 기사 제목은 발송 이력 확인; 동일 수치·기존 기사를 새 사건으로 반복 발송하지 않음."]
    lines+=sections
    lines += ["<b>⑦ 실적 영향 및 다음 확인</b>",
              "• 공급 증가·기기당 탑재량 축소와 고가 계약 재협상은 범용 메모리 가격·마진에 역풍. HBM 고부가 제품 비중·비트 출하·LTA 이행이 이익 방어 조건. 고객 측 원가 개선 가능성과 공급사 이익 위험은 별개.",
              "• 다음 확인: 제품별 현물·계약가, 중국 감축량/북미 추가 물량, 실제 재고·비트 출하·설비 가동, 계약 재협상·선수금·위약금. 출하·수율·제품 구성 없는 단가만으로 매출·이익 확정 금지."]
    for url in dict.fromkeys(links):
        lines.append(f'• <a href="{html.escape(url,quote=True)}">검증한 출처</a>')
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[DEC13_DETAIL_KEY]=rec
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:pending["rss_outage_note"]="Verified Dec13 detail only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(["\n".join(lines)]+([prior] if prior else []))+"\n",encoding="utf-8")
    print("dec13_detail_pending=true")
    return True


# Independently verified details, not generic headline acknowledgements.
DEC21_EVIDENCE_KEY = "memory_dec21_supply_and_omdia_detail"
DEC21_TF_PRIOR = "https://www.trendforce.com/presscenter/news/20261125-13321.html"
DEC21_TF_OUTLOOK = "https://www.trendforce.com/research/download/RP261218KL"
DEC21_TF_BULLETIN = "https://www.trendforce.com/research/download/RP261216WI"
DEC21_ELEC = "https://www.thelec.kr/news/articleView.html?idxno=66972"
DEC21_OMDIA = "https://omdia.tech.informa.com/om147642/dram-market-tracker--4q26-database"
DEC21_YNA = "https://www.yna.co.kr/view/AKR20261218148800003?section=industry/all"
DEC21_CHOSUN = "https://biz.chosun.com/en/en-it/2026/12/20/AYGQNEQ7QBEHZA4U7H72E2NHFI/"
DEC21_TF_HEADER = "<b>[TrendForce 2027 메모리 수급 전망 반전 — 12/21 보강]</b>"
DEC21_SPOT_HEADER = "<b>[DRAM 현물·재고·계약가격 선행경보 — 12/16~17 보강]</b>"
DEC21_OMDIA_HEADER = "<b>[Omdia 2027 DRAM 전망 상향·2030년 추세 — 12/20 보강]</b>"
DEC21_EVENTS = {"trend_id":"trendforce-20261221-2027-dram-sufficiency-v1",
                "spot_id":"trendforce-20261216-thelec-66972-spot-v1",
                "omdia_id":"omdia-4q26-20261220-dram-revision-v1"}


def _dec21_norm(body):
    return _clean(body).casefold().replace("’","'").replace("–","-").replace("％","%")


def _dec21_verified(name,body):
    s=_dec21_norm(body)
    def all_terms(*terms):return all(t in s for t in terms)
    if name=="prior":
        return all_terms("25 november 2026","2027","dram market is expected to remain undersupplied",
                         "north american csps quickly absorbed","oversupplied market","nand flash")
    if name=="outlook":
        return (all_terms("2027 memory outlook: bis rules ease memory shortage","2026-12-21",
                          "rdimm inventory is piling up","pc oems are also pulling in less",
                          "consumer dram prices should start falling in late 2027",
                          "full-year asp and supplier revenue are still expected to grow",
                          "nand flash oversupply widens","contract prices are expected to fall step by step from 1h27",
                          "flat full-year asp and revenue growth coming from higher bit shipments",
                          "server shipment growth downward","notebook and smartphone volumes to decline in 2027",
                          "enterprise ssd's share of total demand keeps rising",
                          "lowered its 2027 bit demand forecasts for both dram and nand flash")
                and ("downgrade in server demand to shift 2027 dram market into mild oversupply" in s
                     or "market is expected to move into a mild oversupply in 2027" in s)
                and ("dram undersupply is expected to ease" in s or "dram market's undersupply will be eased" in s))
    if name=="bulletin":
        return all_terms("dram market bulletin - dec. 16, 2026","2026-12-16","possibly turn negative by year-end",
                         "inventory should come back down in 1h27","supply is being redirected to us csps",
                         "server memory inventory is building","focus on destocking")
    if name=="elec":
        s=re.sub(r"[\s,]","",s)
        return (all_terms("ddr5까지현물가하락","16일시장조사업체트렌드포스")
                and all(re.search(p,s) for p in (
                    r"ddr516기가비트\(gb\).{0,120}11\.6%하락.{0,100}52\.5달러.{0,80}61\.5달러.{0,30}14\.6%",
                    r"ddr48gb.{0,80}39\.8달러.{0,70}47\.04달러.{0,30}15\.4%",
                    r"ddr416gb.{0,80}68\.5달러.{0,70}83\.61달러.{0,30}18\.1%",
                    r"지난7일.{0,30}ddr532기가바이트\(gb\)rdimm.{0,80}1365달러.{0,30}12\.78%하락",
                    r"4분기pc용d램고정거래가격.{0,80}18[~∼-]23%.{0,30}5%p축소")))
    if name=="catalog":
        return all_terms("dram market tracker","4q26 database") and ("16 dec 2026" in s or "2026-12-16" in s)
    if name=="yna":
        s=re.sub(r"[\s,]","",s)
        return all_terms("옴디아","2026년12월20일","1gb당2.36달러","1.67달러","40.9%","1.60달러","2.10달러",
                         "31.5%","9.4%포인트","1조1천428억달러","6천850억달러","66.8%","6천348억달러","1조14억달러","57.8%",
                         "1조2천604억달러","1조1천834억달러","1조2천748억달러","10.3%","6.1%감소","7.7%",
                         "49.2%","52.7%","2.21달러","1.68달러","1.44달러","6.5%","23.7%","14.8%",
                         "4천93억gb","4천845억gb","5천713억gb","7천26억gb","8천880억gb","29.4%","18.4%","17.9%","23.0%","26.4%")
    if name=="chosun":
        return all_terms("omdia","2026.12.20","40.9%","31.5%","9.4 percentage points","66.8%","57.8%",
                         "$1.1428 trillion","$685 billion","$1.2604 trillion","$1.1834 trillion","$1.2748 trillion",
                         "10.3%","6.1%","7.7%","52.7%","49.2%","$2.21","$1.68","$1.44","484.5 billion gb","888 billion gb")
    return False


def _dec21_family(item):
    title=_clean(item.get("title") or "").casefold()
    if re.search(r"정정|철회|correction|retraction|corrected",title):return False
    url=urllib.parse.urlsplit(str(item.get("link") or ""))
    for link in (DEC21_TF_OUTLOOK,DEC21_TF_BULLETIN,DEC21_ELEC,DEC21_YNA,DEC21_CHOSUN):
        u=urllib.parse.urlsplit(link)
        if (url.hostname or "").removeprefix("www.")==(u.hostname or "").removeprefix("www.") and url.path.rstrip("/")==u.path.rstrip("/"):
            if link!=DEC21_ELEC or urllib.parse.parse_qs(url.query).get("idxno")==["66972"]:return True
    day=str(item.get("published_kst") or "")[:10]
    if "2026-12-16"<=day<="2026-12-22" and title.startswith(("2027 memory outlook: bis rules ease memory shortage","dram market bulletin - dec. 16, 2026","ddr5까지 현물가 하락")):return True
    return ("2026-12-20"<=day<="2026-12-22" and ("옴디아" in title or "omdia" in title)
            and bool(re.search(r"40\.9%|32.{0,6}41%|1조.{0,8}달러|1 trillion",title)))


DEC21_SPOT = (("DDR5 16Gb","10월 말",61.5,52.5,-14.6),("DDR4 8Gb","10/27",47.04,39.8,-15.4),
              ("DDR4 16Gb","10/14",83.61,68.5,-18.1))
DEC21_OMDIA_ROWS = ((2026,6850,1.67,4093,None,None,29.4),(2027,11428,2.36,4845,66.8,40.9,18.4),
                    (2028,12604,2.21,5713,10.3,-6.5,17.9),(2029,11834,1.68,7026,-6.1,-23.7,23.0),
                    (2030,12748,1.44,8880,7.7,-14.8,26.4))


def _dec21_report(kind):
    if kind=="trend_id":
        return [DEC21_TF_HEADER,"기준일: 2026-11-25 → 12-21 공식 공개 요약·목차",
                "한눈에: <b>2027 DRAM 공급 부족 → 소폭 공급과잉 전망</b>",
                "• DRAM 수급: 11/25 공급 부족 → 12/21 소폭 공급과잉(목차) 전망.",
                "• NAND 수급: 11/25 공급과잉 → 12/21 공급과잉 확대 전망.",
                "• 확인 수준: DRAM 공개 본문은 공급 부족 완화, 목차는 소폭 과잉 전환. 유료 수급률·비트 수급 원표 미확보; 정확한 과잉률 미확인.",
                "• 미국 산업안보국(BIS) 규제 강화와 일부 클라우드 사업자의 자금 압박으로 2027년 서버 구매·출하 성장 전망 하향(2026년보다 낮음).",
                "• 중국 서버 DRAM 주문 축소·RDIMM 재고 누적·PC 구매 감소와 제조사 생산능력 확대가 동시 진행.",
                "• 소비자 DRAM 가격은 2027년 말 하락 전망이나 연간 평균판매단가(ASP)와 공급사 매출 증가 전망 유지.",
                "• NAND는 2027년 상반기부터 계약가 하락·연간 ASP 보합 전망; 매출은 비트 출하량에 의존. 기업용 SSD 수요 비중은 확대.",
                "• 노트북·스마트폰 출하 감소 전망, 저사양·대체 부품/저장용량 축소, DRAM/NAND 비트 수요 전망 동반 하향.",
                "• 기존 12/21 일반 알림의 누락 세부 보충; 신규 보고서나 실제 공급과잉 확정 아님.",
                "• 영향: 범용 가격 협상력·마진 위험 증가, 고객 조달비 완화 가능; HBM·장기계약·제품 구성은 별도.",
                "• 다음 확인: 북미 추가 발주/중국 감축분, RDIMM 재고, 생산능력·가동률·계약가·비트 출하."]
    if kind=="spot_id":
        lines=[DEC21_SPOT_HEADER,"기준일: 12/16 TrendForce 공개 요약 · 디일렉 12월 중순 보도",
               "한눈에: <b>DDR4 하락 → DDR5·서버용 RDIMM까지 약세</b>"]
        for name,date,a,b,pct in DEC21_SPOT:
            lines += [f"• {name} 기존({date}): {a:g}달러",f"• {name} 신규(기사 직전일): {b:g}달러",f"• {name} 기간 변동률: {pct:g}%."]
        return lines+["• DDR5 16Gb 4주 변동률: -11.6%.","• DDR5 32GB RDIMM 12/7 현물: 1,365달러",
                      "• DDR5 32GB RDIMM 주간 변동률: -12.78%.",
                      "• PC DRAM 3Q26 계약가 상승률: +18~23%.","• PC DRAM 4Q26 상승폭 변화: -5%p.",
                      "• 비교기간·품목별 기준이 다름. RDIMM 전주 절대 호가 미공개. 4분기 +13~18%는 기존 구간에서 5%p 차감한 자체 계산.",
                      "• 12/16 공식 요약: 중국 해외 연산능력 제한·서버 메모리 재고 증가, 미국 CSP로 공급 이전. 공급사 재고는 2027년 상반기 감소 전망.",
                      "• 고객 재고 소진·저사양 전환·신규 구매 축소, 소비자 계약가 상승폭 축소 및 2027년 말 하락 가능성.",
                      "• 다음 확인: 북미 주문 증가에도 RDIMM 재고가 쌓이면 하반기 범용 DRAM 계약가 전망 하향 위험. 실제 재고량·발주량·취소 건수 미확인."]
    lines=[DEC21_OMDIA_HEADER,"기준일: 2026-12-16 공식 자료 목록 · 12/20 공개 인용 보도",
           "한눈에: <b>2027 DRAM 가격 +9.4%p · 매출 성장률 +9%p 상향</b>",
           "• 2027년 ASP 상승률 수정: +31.5% → +40.9% (+9.4%p).",
           "• 2027년 매출 성장률 수정: +57.8% → +66.8% (+9.0%p).",
           "• 2025~2030년 연평균 성장률 수정: +49.2% → +52.7% (+3.5%p).",
           "• 2026년 9월 예상 매출: 6,348억달러","• 2027년 9월 예상 매출: 10,014억달러",
           "• 2026년 9월 예상 Gb당 ASP: 1.60달러","• 2027년 9월 예상 Gb당 ASP: 2.10달러"]
    for year,r,p,q,rg,pg,qg in DEC21_OMDIA_ROWS:
        lines += [f"• {year}년 시장 매출: {r:,}억달러",f"• {year}년 Gb당 ASP: {p:.2f}달러",f"• {year}년 비트 출하량: {q:,}억Gb"]
        if rg is not None:lines.append(f"• {year}년 전년비: 매출 {rg:+.1f}% / ASP {pg:+.1f}% / 비트 출하 {qg:+.1f}%.")
        else:lines.append(f"• {year}년 비트 출하 증가율: {qg:+.1f}%.")
    return lines+["• 공식 자료 목록과 두 공개 인용 보도 대조; Omdia 유료 원표 미열람. 2026 추정, 2027~2030 전망.",
                  "• 연간 ASP 전망은 단기 현물 가격과 다름. 2028년 이후 출하량으로 가격 하락을 상쇄하는 모델.",
                  "• 2029년 가격 -23.7%·출하 +23.0%로 매출 역성장 예상. 장기계약 이행·재협상·재고·공정 수율 확인.",
                  "• TrendForce는 분기·품목별 공급과잉 경보, Omdia는 시장 전체 연간 가격·물량 전망; 같은 지표로 단정 금지."]


# Identical publisher's regional editions: not independent reports.
DEC21_TW_ALTERNATIVES={
    "prior":"https://www.trendforce.com.tw/presscenter/news/20261125-13319.html",
    "outlook":"https://www.trendforce.com.tw/research/download/RP261218WS",
    "bulletin":"https://www.trendforce.com.tw/research/download/RP261216OR",
}


def _dec21_tw_verified(name,body):
    s=re.sub(r"\s+","",_dec21_norm(body))
    def all_terms(*terms):return all(t in s for t in terms)
    if name=="prior":
        return all_terms("25november2026","dram市場儘管得以延續供不應求","北美csp即時補上","供過於求","nandflash")
    if name=="outlook":
        return all_terms("2026-12-21","2027年記憶體展望","dram供不應求情勢緩解",
                         "server需求下修帶動2027年dram市場轉為小幅供過於求","中系csps下修採購致庫存攀升",
                         "2027年底轉跌","全年asp與營收仍成長","nandflash供過於求擴大",
                         "合約價自上半年起陸續轉跌","asp持平、營收靠出貨成長","nb與smartphone皆衰退","enterprisessd")
    if name=="bulletin":
        return all_terms("2026-12-16","dram市場快訊","年底恐轉跌","2027年上半年可望回落",
                         "供給轉往美系","伺服器記憶體庫存累積","以去化為主")
    return False


def _stage_dec21_evidence(source_errors,now=None,read=None):
    now=now or dt.datetime.now(KST)
    if now.date()<dt.date(2026,12,21):return False
    previous=load_state()
    old=dict(previous.get(DEC21_EVIDENCE_KEY) or {})
    rec=dict(old);notes=[];sections=[]
    read=read or _kb_dec1_read
    for key,checks in (("trend_id",(("prior",DEC21_TF_PRIOR),("outlook",DEC21_TF_OUTLOOK))),
                       ("spot_id",(("bulletin",DEC21_TF_BULLETIN),("elec",DEC21_ELEC))),
                       ("omdia_id",(("catalog",DEC21_OMDIA),("yna",DEC21_YNA),("chosun",DEC21_CHOSUN)))):
        if old.get(key)==DEC21_EVENTS[key]:continue
        valid=True;used=[];regional=[]
        for name,url in checks:
            try:
                if not _dec21_verified(name,read(url)):raise ValueError("body_or_scope_unverified")
                used.append(url)
            except Exception as exc:
                alt=DEC21_TW_ALTERNATIVES.get(name)
                if alt:
                    try:
                        if not _dec21_tw_verified(name,read(alt)):raise ValueError("regional_scope_unverified")
                        used.append(alt);regional.append((name,url,alt));continue
                    except Exception as alt_exc:notes.append((alt,type(alt_exc).__name__))
                valid=False;notes.append((url,type(exc).__name__))
        if not valid:continue
        rec[key]=DEC21_EVENTS[key]
        rec[key+"_sources"]=used
        if regional:rec[key+"_regional_fallback"]=regional
        if key=="trend_id":
            rec["dram_sufficiency"]={"old":"undersupply","new":"mild_oversupply_in_toc","summary":"shortage_eases","exact_pct":None}
        elif key=="spot_id":
            rec["spot_pairs"]={n:[a,b,p] for n,_,a,b,p in DEC21_SPOT}
            rec["rdimm"]={"date":"2026-12-07","GB":32,"usd":1365,"wow":-12.78,"prior_usd":None}
        else:
            rec["omdia_rows"]=[list(row) for row in DEC21_OMDIA_ROWS]
            rec["omdia_revision"]={"asp_pct":[31.5,40.9],"revenue_pct":[57.8,66.8],"cagr_pct":[49.2,52.7]}
        report=_dec21_report(key)
        if regional:
            report+=["• 운영 재조회: 영문 접근 실패 시 같은 발행사의 번체판 공개 요약·목차로 대조. RDIMM 세부 표현은 사전 직접 확인한 영문 요약 기준; 유료 원표 미확보."]
            report += [f'• <a href="{html.escape(original,quote=True)}">사전 확인 영문 원천</a>' for _,original,_ in regional]
        sections.append("\n".join(report+[f'• <a href="{html.escape(u,quote=True)}">검증 출처</a>' for u in used]))
    if notes:
        print("dec21_evidence_source_held="+repr(notes))
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- 12/21 메모리·Omdia 원천 검증 보류(미발표 아님): "+repr(notes)+"\n")
    if not sections:return False
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[DEC21_EVIDENCE_KEY]=rec
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:pending["rss_outage_note"]="Verified Dec21 details only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(sections+([prior] if prior else []))+"\n",encoding="utf-8")
    print("dec21_evidence_pending=true")
    return True


# Dated global AI-server shipment growth forecasts, not actual shipments,
# capex, accelerator shipments, or memory bit-demand forecasts.
TF_AI_REV_KEY="trendforce_ai_server_forecast_revisions"
TF_AI_REV_HEADER="<b>[TrendForce AI 서버 출하 성장률 전망 변경]</b>"
TF_AI_EN="https://www.trendforce.com/presscenter/news/20261223-13370.html"
TF_AI_TW="https://www.trendforce.com.tw/presscenter/news/20261223-13369.html"
TF_AI_CHART="https://img.trendforce.com/EDM/2026/12/20261223_121526_tf-press-center--10-.jpg"
TF_AI_REPORT="https://www.trendforce.com/research/download/RP261222YL3"
TF_AI_RELAYS=("https://udn.com/news/story/7240/9957900",
              "https://www.knews.com.tw/news/F5F48C84E1A26ADB6DDDECA7E885F6AC")
TF_AI_DATE="2026-12-23"
TF_AI_BASE={"2027":[30,30,True],"2028":[10,10,True]}
TF_AI_FIRST={"2026":[31,32,False],"2027":[28,29,False],"2028":[8,8,True]}
TF_AI_INDEXES=("https://www.trendforce.com/presscenter/news","https://www.trendforce.com.tw/presscenter/news")


def _tf_ai_url_day(url):
    u=urllib.parse.urlsplit(str(url or ""))
    if u.scheme!="https" or u.hostname not in ("www.trendforce.com","trendforce.com","www.trendforce.com.tw","trendforce.com.tw"):return ""
    m=re.fullmatch(r"/presscenter/news/(20\d{6})-\d+\.html",u.path)
    if not m:return ""
    try:return dt.datetime.strptime(m[1],"%Y%m%d").date().isoformat()
    except ValueError:return ""


def _tf_ai_title(title):
    s=_clean(title).casefold()
    return bool(re.search(r"ai\s*(?:servers?|伺服器)",s)
                and re.search(r"shipment|出貨",s)
                and re.search(r"forecast|growth|outlook|預估|下調|上調|下修|上修|增幅|增率",s))


def _tf_ai_family(item):
    title=_clean(item.get("title") or "")
    url=str(item.get("link") or item.get("direct_link") or "")
    u=urllib.parse.urlsplit(url)
    day=_tf_ai_url_day(url)
    if day>=TF_AI_DATE and _tf_ai_title(title):return True
    for exact in (TF_AI_EN,TF_AI_TW,*TF_AI_RELAYS):
        p=urllib.parse.urlsplit(exact)
        if u.hostname==p.hostname and u.path==p.path:
            return not (exact in TF_AI_RELAYS and re.search(r"correction|정정|撤回",title,re.I))
    return (str(item.get("published_kst") or "")[:10]==TF_AI_DATE
            and bool(re.search(r"trendforce|트렌드포스|集邦",title,re.I))
            and bool(re.search(r"ai\s*(?:server|서버|伺服器)",title,re.I))
            and bool(re.search(r"28\s*[-~∼–—]\s*29\s*%",title))
            and not re.search(r"정정|철회|correction|撤回",title,re.I))


def _tf_ai_rates(body):
    s=_clean(body).casefold().replace("–","-").replace("—","-").replace("％","%")
    n=r"(?:approximately|around|about|nearly|roughly|~)?\s*\d+(?:\.\d+)?(?:\s*[-~]\s*\d+(?:\.\d+)?)?\s*%"
    z=r"(?:約為|約|近)?\s*\d+(?:\.\d+)?(?:\s*[-~]\s*\d+(?:\.\d+)?)?\s*%"
    def value(t):
        prefix=re.match(r"\s*(?:approximately|around|about|nearly|roughly|~|約為|約|近)\s*",t)
        if prefix:t=t[prefix.end():]
        m=re.fullmatch(r"\s*(\d+(?:\.\d+)?)(?:\s*[-~]\s*(\d+(?:\.\d+)?))?\s*%\s*",t)
        if not m:return None
        a=float(m[1]);b=float(m[2]) if m[2] else a
        return [a,b,bool(prefix)] if 0<=a<=b<=500 else None
    found={}
    def put(year,raw):
        v=value(raw)
        if not v or (year in found and found[year]!=v):return False
        found[year]=v
        return True
    patterns=(
        (r"global ai server shipment growth to ("+n+r")\s*(?:yoy\s*)?in (20\d{2})\s+and\s+(?:to\s+)?("+n+r")\s*(?:yoy\s*)?in (20\d{2})",(2,1,4,3)),
        (r"global ai server shipment growth for (20\d{2})\s+(?:has been |was |is )?(?:revised\s+(?:downward|upward)\s+to|forecast\s+(?:to be|at))\s+("+n+r")\s*(?:yoy)?\s*,?\s+with growth expected to (?:slow|rise|accelerate|moderate|ease)\s+to\s+("+n+r")\s*(?:yoy\s*)?in (20\d{2})",(1,2,4,3)),
    )
    for pat,g in patterns:
        for m in re.finditer(pat,s):
            if not put(m[g[0]],m[g[1]]) or not put(m[g[2]],m[g[3]]):return {}
    compact=re.sub(r"\s+","",s)
    for m in re.finditer(r"(?:下調|上調|下修|上修|調整|預估)(20\d{2})年全球ai(?:server|伺服器)出貨(?:量)?年增(?:幅|率)(?:預估)?(?:至|為|降至|升至)("+z+r")[，,、](20\d{2})年("+z+r")",compact):
        if not put(m[1],m[2]) or not put(m[3],m[4]):return {}
    years=sorted(int(k) for k in found)
    return found if len(years)==2 and years[1]==years[0]+1 else {}


def _tf_ai_initial_verified(body):
    s=_clean(body).casefold().replace("–","-").replace("—","-")
    if _tf_ai_rates(body)!={"2027":[28,29,False],"2028":[8,8,True]}:return False
    en=("23 december 2026" in s or TF_AI_DATE in s) and all(x in s for x in
        ("remote access to computing resources","midterm elections","hbm","cpus","ic substrates","high-end mlcc",
         "assembly cycles","2h27","export controls modernization act","awaiting president trump"))
    z=re.sub(r"\s+","",s)
    zh=(any(x in z for x in ("23december2026",TF_AI_DATE,"2026.12.23","2026/12/23","2026年12月23日"))
        and all(x in z for x in ("遠端存取","期中選舉","hbm","cpu","載板","mlcc","機櫃組裝","2027下半年","出口管制現代化法案","待總統川普簽署")))
    return bool(en or zh)


def _tf_ai_index_read(url):
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0","Accept":"text/html,application/xhtml+xml"})
    with urllib.request.urlopen(req,timeout=8) as response:
        a=urllib.parse.urlsplit(response.geturl());b=urllib.parse.urlsplit(url)
        if a.scheme!="https" or a.hostname!=b.hostname or a.path.rstrip("/")!=b.path.rstrip("/"):raise ValueError("index_redirect")
        raw=response.read(2_500_001)
        if len(raw)>2_500_000:raise ValueError("index_oversize")
        return raw.decode(response.headers.get_content_charset() or "utf-8",errors="replace")


def _tf_ai_index_links(raw,index,now):
    result=[]
    for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',raw,re.I|re.S):
        url=urllib.parse.urljoin(index,html.unescape(m[1])).split("?")[0]
        day=_tf_ai_url_day(url)
        if not day or not TF_AI_DATE<=day<=now.date().isoformat():continue
        if (now.date()-dt.date.fromisoformat(day)).days>10:continue
        if _tf_ai_title(m[2]):result.append(url)
    return list(dict.fromkeys(result))[:8]


def _tf_ai_fmt(rate,unit="%"):
    a,b,approx=rate
    number=f"{a:+g}" if a else "0"
    if a!=b:number+="~"+(f"{b:+g}" if a<0 or b<0 else f"{b:g}")
    return ("약 " if approx else "")+number+unit


def _tf_ai_delta(old,new):
    return [round(new[0]-old[1],6),round(new[1]-old[0],6),old[2] or new[2]]


def _tf_ai_report(record,prior):
    current=record["rates"]
    changes=[y for y in sorted(current) if y in prior and current[y]!=prior[y]]
    headline=" · ".join(f"{y}년 {_tf_ai_fmt(prior[y])} → {_tf_ai_fmt(current[y])}" for y in changes)
    lines=[TF_AI_REV_HEADER,f"기준일: {record['date']} · 이전 비교 {record['prior_date']} · 세계 AI 서버 대수 전년비",
           "한눈에: <b>"+(headline or "신규 연도별 출하 전망")+"</b>"]
    if record.get("initial"):
        lines+=["• 2027년 최초 비교 전망: 약 +36%.","• 2027년 누적 수정폭: 약 -8~-7%p.",
                "• 2026년 31~32%는 12/23 공식 첨부표를 직접 확인한 추정치; 2027~2028년은 전망."]
    for year in sorted(current):
        if year in prior:lines.append(f"• {year}년 이전 전망: {_tf_ai_fmt(prior[year])}.")
        kind="신규 추정" if int(year)<=int(record["date"][:4]) else "신규 전망"
        lines.append(f"• {year}년 {kind}: {_tf_ai_fmt(current[year])}.")
        if year in prior:lines.append(f"• {year}년 수정폭: {_tf_ai_fmt(_tf_ai_delta(prior[year],current[year]),'%p')}.")
    lines+=["• 수정폭은 신규 하한-이전 상한과 신규 상한-이전 하한; 약값·구간 유지. 실제 출하 대수와 취소 물량 미공개.",
            "• 성장률 둔화는 출하량 감소와 다름. 메모리 비트 수요·기업 실적 하락으로 기계적 환산 금지."]
    if record.get("initial"):
        lines+=["<b>하향 원인: 수요와 공급 제약 분리</b>",
                "• 11월 BIS 원격 연산자원 규정은 동남아 4개국·브라질의 중국 고객 대상 임대에 영향; 미국 국내로 확대는 검토 단계.",
                "• AI OVERWATCH Act·Chip Security Act·MATCH Act 통합 법안은 12/23 발행사 보도 기준 의회 통과·대통령 서명 대기; 실제 시행 상태는 별도.",
                "• 중국 배정 연산능력의 미국·타지역 고객 전환은 완화책이나 전환 시차로 2027년 하반기 추가 주문·구축 지연 위험. 일부 출하 보류는 보도 단계.",
                "• 텍사스·조지아·위스콘신 정책 불확실성은 2028년 데이터센터 구축 위험; 2027년 하반기 선행 영향 확인.",
                "• HBM·CPU·반도체 기판·고사양 MLCC 부족과 차세대 랙 조립 지연은 수요 둔화와 별개의 공급 제약. 12/22 리서치도 차세대 플랫폼 지연·기판 부족 경고."]
    else:lines.append("• 후속 전망의 원인·사업 일정은 해당 원문 확인 범위에서 판단; 기존 12/23 원인을 새 사실로 재사용하지 않음.")
    lines+=["<b>실적·증시 영향과 확인 조건</b>",
            "• 실제 수요 둔화는 서버 DRAM·HBM·eSSD 주문·재고·가격·마진 기대에 부담; 공급 병목이면 미출하 주문과 부품 가격 강세가 병존 가능.",
            "• 서버·가속기당 탑재량 증가, ASIC 비중, 장기계약 최소물량·가격·선수금, 북미 추가 주문은 완화 조건.",
            "• 다음 확인: 고객 주문·취소·재배정, RDIMM 재고, 부품 납기, 랙 검수·전원 인가, 현물/계약가격, HBM 수율·비트 출하, 2028 전망 추가 수정.",
            "• 확인 수준: "+record["grade"]+"; 유료 원표·신규 절대 출하 대수 미확인."]
    lines.extend(f'• <a href="{html.escape(u,quote=True)}">검증 출처</a>' for u in dict.fromkeys(record["sources"]))
    return "\n".join(lines)


def _stage_tf_ai_revision(source_errors,items=(),now=None,read=None,index_read=None):
    now=now or dt.datetime.now(KST)
    if now.date()<dt.date.fromisoformat(TF_AI_DATE):return False
    previous=load_state();old=dict(previous.get(TF_AI_REV_KEY) or {})
    latest=dict(old.get("latest") or {});events=dict(old.get("events") or {})
    read=read or _kb_dec1_read;index_read=index_read or _tf_ai_index_read
    notes=[];record=None
    prior=latest.get("rates") if latest else TF_AI_BASE
    prior_date=latest.get("date") if latest else "2026-12-04"
    if not latest:
        base=previous.get(TF_SERVER_DEC4_KEY) or {}
        if (base.get("event_id")!=TF_SERVER_DEC4_ID or base.get("shipment_growth_2027_prior_approx_pct")!=36
                or base.get("shipment_growth_2027_new_approx_pct")!=30 or base.get("shipment_growth_2028_approx_pct")!=10):
            try:
                if not _tf_server_dec4_verified(read(TF_SERVER_DEC4_URL)):raise ValueError("prior_unverified")
            except Exception as exc:
                notes.append((TF_SERVER_DEC4_URL,type(exc).__name__));prior=None
        if prior:
            official="";relays=[]
            for url in (TF_AI_EN,TF_AI_TW):
                try:
                    if not _tf_ai_initial_verified(read(url)):raise ValueError("body_or_scope_unverified")
                    official=url;break
                except Exception as exc:notes.append((url,type(exc).__name__))
            if not official:
                for url in TF_AI_RELAYS:
                    try:
                        if not _tf_ai_initial_verified(read(url)):raise ValueError("relay_scope_unverified")
                        relays.append(url)
                    except Exception as exc:notes.append((url,type(exc).__name__))
            if official or len(relays)==2:
                grade=("발행사 본문 실행 재조회 성공" if official else "발행사 실행 재조회 실패·두 인용 보도 확인")
                record={"date":TF_AI_DATE,"prior_date":prior_date,"rates":TF_AI_FIRST,"initial":True,
                        "sources":([official] if official else relays)+[TF_SERVER_DEC4_URL,TF_AI_CHART,TF_AI_REPORT],
                        "grade":grade+" · 12/23 공식 첨부표·독립 보도 사전 직접 대조"}
    else:
        urls=[]
        for item in items:
            url=str(item.get("link") or item.get("direct_link") or "")
            if _tf_ai_url_day(url)>=prior_date and _tf_ai_title(item.get("title","")):urls.append(url.split("?")[0])
        for index in TF_AI_INDEXES:
            try:
                raw=index_read(index)
                if not re.search(r"presscenter/news/20\d{6}-\d+\.html",raw):raise ValueError("index_structure")
                urls+=_tf_ai_index_links(raw,index,now);break
            except Exception as exc:notes.append((index,type(exc).__name__))
        grouped={}
        for url in dict.fromkeys(urls):
            day=_tf_ai_url_day(url)
            if prior_date<=day<=now.date().isoformat():grouped.setdefault(day,[]).append(url)
        for day,candidates in sorted(grouped.items(),reverse=True):
            validated=[]
            for url in candidates[:4]:
                try:
                    rates=_tf_ai_rates(read(url))
                    if not rates:raise ValueError("forecast_scope_unverified")
                    if day==TF_AI_DATE and rates=={"2027":[28,29,False],"2028":[8,8,True]}:rates=TF_AI_FIRST
                    if not any(k in prior for k in rates):raise ValueError("no_comparable_year")
                    validated.append((url,rates))
                except Exception as exc:notes.append((url,type(exc).__name__))
            if not validated:continue
            rates=validated[0][1]
            if any(v!=rates for _,v in validated):
                notes.append((day,"conflicting_publisher_values"));continue
            if all(prior.get(k)==v for k,v in rates.items()):continue
            record={"date":day,"prior_date":prior_date,"rates":rates,"initial":False,
                    "sources":[u for u,_ in validated],"grade":"발행사 공개 본문에서 동일 기간 출하 성장률 확인"}
            break
    if notes:
        print("tf_ai_revision_source_held="+repr(notes))
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- AI 서버 전망 원천 일부 검증 보류(미발표 아님): "+repr(notes)+"\n")
    if not record:return False
    identity=record["date"]+":"+hashlib.sha256(json.dumps(record["rates"],sort_keys=True,separators=(",",":")).encode()).hexdigest()[:24]
    if identity in events:return False
    record["event_id"]=identity;events[identity]={"date":record["date"],"rates":record["rates"]}
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    other=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[TF_AI_REV_KEY]={"latest":record,"events":events}
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:pending["rss_outage_note"]="Verified AI-server forecast only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join([_tf_ai_report(record,prior)]+([other] if other else []))+"\n",encoding="utf-8")
    print("tf_ai_revision_pending=true")
    return True


# Dec29 public price table and independently calculated 3Q26 enterprise SSD mix.
# Exact table rows were manually inspected on 2026-12-29. Runtime must
# recheck the dated publisher body and attachment identity. This is NOT OCR
# of the attachment and cannot silently approve a changed table.
DEC29_KEY="memory_dec29_price_and_essd_mix"
DEC29_PRICE_HEADER="<b>[TrendForce 1Q27 계약가격 전망 하향·공식 확인]</b>"
DEC29_MIX_HEADER="<b>[TrendForce 3Q26 NAND 매출 내 기업용 SSD 비중 검산]</b>"
DEC29_PRICE_URL="https://www.trendforce.com.tw/presscenter/news/20261229-13374.html"
DEC29_PRICE_TABLE="https://img.trendforce.com.tw/EDM/2026/12/20261229_094125_1.jpg"
DEC29_REPORT="https://www.trendforce.com/research/download/RP261223FW"
DEC29_NAND_PRIOR="https://www.trendforce.com/presscenter/news/20261119-13314.html"
DEC29_NAND_PRIOR_TW="https://www.trendforce.com.tw/presscenter/news/20261119-13313.html"
DEC29_NAND_SOURCES=(
    ("https://www.trendforce.com/presscenter/news/20261202-13336.html","https://img.trendforce.com/EDM/2026/12/20261202_141350_3.jpg"),
    ("https://www.trendforce.com.tw/presscenter/news/20261202-13334.html","https://img.trendforce.com.tw/EDM/2026/12/20261202_112351_1.jpg"),
)
DEC29_ESSD_SOURCES=(
    ("https://www.trendforce.com/presscenter/news/20261207-13341.html","https://img.trendforce.com/EDM/2026/12/20261207_131854_3.jpg"),
    ("https://www.trendforce.com.tw/presscenter/news/20261207-13340.html","https://img.trendforce.com.tw/EDM/2026/12/20261207_113752_1.jpg"),
)
DEC29_EVENTS={"price":"tf-20261229-1q27-price-confirmation-v1","mix":"tf-3q26-nand-essd-revenue-ratio-20261202-07-v1"}
# Source unit USD million; SK hynix includes Solidigm in BOTH tables.
DEC29_MIX_ROWS=(("삼성전자",19210.0,28000.0),("SK하이닉스 그룹",13472.7,17708.9),
                ("마이크론",11602.0,14500.0),("키옥시아",6606.0,15012.0),("샌디스크",4800.0,11031.0))
DEC29_PRICE_ROWS=(("범용 DRAM",10,15,3,8),("HBM Blended",15,20,10,15),("전체 NAND",8,13,-8,-3))


def _dec29_check(kind,raw,attachment=None):
    s=_clean(raw).casefold().replace("–","-").replace("—","-").replace("～","~").replace("％","%")
    z=re.sub(r"[\s,]","",s)
    if attachment and attachment.rsplit("/",1)[-1] not in raw:return False
    if kind=="price":
        return all(x in z for x in ("29december2026","1q27","conventionaldram合約價格季增3-8%",
            "整體nandflash價格季減3-8%","enterprise ssd可望持平前一季".replace(" ",""),
            "遠端存取禁令","先進製程投片","serverdram價格持續上漲","lpddr4x","lpddr5x",
            "consumerdram價格將大致持平前一季","clientssd合約價將轉為下跌","emmc/ufs","wafer將成為跌幅最深"))
    if kind=="prior":
        return (all(x in z for x in ("19november2026","nandflash","0-5%","8-13%"))
                and ("priceswilldeclineby0-5%qoqinthefirstquarter" in z or "第一季整體nandflash合約價格將季減0-5%" in z))
    if kind=="nand":
        if not all(x in z for x in ("2december2026","nandflash","25.2%","samsung","skhynix","solidigm","kioxia","micron","sandisk")):return False
        return (all(x in z for x in ("86.25billion","28billion","17.7billion","15billion","14.5billion","11billion"))
                or all(x in z for x in ("862.5億美元","280億美元","177億美元","150億美元","145億美元","110億美元")))
    if kind=="essd":
        if not all(x in z for x in ("7december2026","enterprisessd","48.2%","samsung","skhynix","solidigm","kioxia","micron","sandisk")):return False
        return (all(x in z for x in ("55.69billion","19.21billion","13.47billion","11.6billion","6.6billion","4.8billion"))
                or all(x in z for x in ("556.9億美元","192.1億美元","134.7億美元","116億美元","66億美元","48億美元")))
    return False


def _dec29_family(item):
    title=_clean(item.get("title") or "")
    if re.search(r"정정|철회|correction|corrected|撤回|更正",title,re.I):return False
    u=urllib.parse.urlsplit(str(item.get("link") or ""))
    p=urllib.parse.urlsplit(DEC29_PRICE_URL)
    # Only the exact dated press release. Future updates and older generic
    # revenue news remain eligible; the mix is a distinct derived observation.
    return u.hostname==p.hostname and u.path==p.path


def _dec29_range(a,b):
    return f"{a:+g}~{b:+g}%"


def _dec29_money(v):
    # USD million /100 = USD 100m; use the source's 3Q26 average
    # exchange rate (1,418 KRW/USD), not a present-day FX quotation.
    return f"{v/100:,.3f}".rstrip("0").rstrip(".")+"억달러"+f"(약 {v*14.18:,.1f}억원)"


def _dec29_report(kind):
    if kind=="price":
        lines=[DEC29_PRICE_HEADER,"기준일: 2026-12-29 공식 발표 · 4Q26 추정 / 1Q27 전망",
               "한눈에: <b>NAND -5~0% → -8~-3% (양 끝 -3%p) · 범용 DRAM +3~8% 공식 확인</b>"]
        for name,a,b,c,d in DEC29_PRICE_ROWS:
            lines.append(f"• {name} 분기 비교: {_dec29_range(a,b)} → {_dec29_range(c,d)} (하한 {c-a:+g}%p / 상한 {d-b:+g}%p).")
        lines+=["• 1Q27 전체 NAND 동일 분기 수정: -5%~0% → -8%~-3% (하한 -3%p / 상한 -3%p).",
                "• 범용 DRAM 1Q27 +3~8%는 기존 11월 제공표 수치의 공식 확인이며, 11월 중순 인용 +5~10% 대비 양 끝 -2%p. 같은 분기 재차 하향으로 중복 계산하지 않음.",
                "• HBM Blended는 공식 표의 혼합가격 지표; HBM 단일 제품 계약가나 연간 HBM ASP와 동일시 금지.",
                "• 1Q27 제품별 방향: 서버·모바일 DRAM 상승, PC·그래픽 DRAM 소폭 상승, 소비자 DRAM 보합.",
                "• NAND: 기업용 SSD만 보합; PC용 SSD·eMMC/UFS 하락, NAND 웨이퍼 최대 하락 전망. 품목별 미공개 하락률은 생성하지 않음.",
                "• 원인: 수출규제 및 중국 CSP·해외 신생 클라우드 발주 감소, 소비자 기기 판매 부진, 고객 재고 소진, 북미 재배정과 HBM 생산 확대, 장기계약 가격 제약.",
                "• 영향: 범용 가격 상승폭 축소와 NAND 단가 하락은 공급사 이익 기대에 부담. 기업용 SSD의 보합과 장기계약이 방어 조건이나 실제 출하·가격·재고·수율 확인 필요.",
                "• 다음 확인: 1Q27 계약 체결, 중국 주문·북미 추가 발주, RDIMM·SSD 재고, 웨이퍼 가격, 2Q27 기업용 SSD 가격 및 LTA 재협상.",
                "• 확인 수준: 12/29 공식 본문과 공개 첨부표 수동 직접 대조. 운영 재조회는 본문과 첨부 파일명 확인이며 자동 이미지 판독은 아님. 유료 원표 미확보. 기존 12/23 연구와 같은 전망 방향."]
        return lines
    lines=[DEC29_MIX_HEADER,"기준일: 2026년 3분기 · NAND 12/2 / eSSD 12/7 공식 표",
           "한눈에: <b>마이크론 80.0% · SK하이닉스 그룹 76.1% · 샌디스크 54.5% → 43.5% 정정</b>"]
    for name,e,n in DEC29_MIX_ROWS:
        lines.append(f"• {name}: eSSD {_dec29_money(e)} / NAND {_dec29_money(n)} / 비중 {100*e/n:.1f}%.")
    e=sum(row[1] for row in DEC29_MIX_ROWS);n=sum(row[2] for row in DEC29_MIX_ROWS)
    lines += [f"• 주요 5사 합계: eSSD {_dec29_money(e)} / NAND {_dec29_money(n)} / 비중 {100*e/n:.1f}%.",
              "• 원화 환산: 두 공식 표의 2026년 3분기 평균환율 1달러당 1,418원. 원문 백만달러를 억달러로 단위 변환; 각 비율은 환산 전 원표로 계산.",
              "• 샌디스크 제공 수치 54.5%는 분모 불일치: 공식 표 4,800.0 / 11,031.0 (백만 USD) = 43.5%. 11.0%p 정정.",
              "• 비중은 기업용 SSD 매출을 해당 NAND 매출로 나눈 자체 계산값이며 시장점유율·전체 기업 매출 비중·이익률 아님. SK하이닉스는 솔리다임 포함.",
              "• 1Q27 기업용 SSD 보합 전망은 마이크론·SK하이닉스 등의 NAND 제품 구성 방어 요인. 기업용 SSD 가격·물량 하락시 반대로 민감도가 높을 수 있음.",
              "• 다음 확인: 4Q26 동일 두 원표, 기업용 SSD 계약가·비트 출하·장기계약 이행, 제품 구성과 실제 이익률. 차기 분기 미발표 수치 생성 금지.",
              "• 확인 수준: 12/2·12/7 공식 첨부표를 12/29 직접 대조한 과거 수치; 운영 재조회는 본문과 첨부 파일명 확인이며 자동 이미지 판독 아님."]
    return lines


def _stage_dec29_evidence(source_errors,now=None,read=None):
    now=now or dt.datetime.now(KST)
    if now.date()<dt.date(2026,12,29):return False
    previous=load_state();rec=dict(previous.get(DEC29_KEY) or {})
    read=read or _tf_ai_index_read
    sections=[];notes=[]
    def verified(kind,pairs):
        for url,attachment in pairs:
            try:
                if not _dec29_check(kind,read(url),attachment):raise ValueError("body_or_attachment_unverified")
                return [url,attachment] if attachment else [url]
            except Exception as exc:notes.append((url,type(exc).__name__))
        return []
    if rec.get("price_id")!=DEC29_EVENTS["price"]:
        prior=previous.get("nand_2027_reversal_samr") or {}
        prior_ok=(prior.get("press_20261119_event_id")==NAND_NOV19_PRESS_EVENT_ID
                  and prior.get("contract_price_2027q1_qoq_pct")==[-5,0])
        sources=verified("price",((DEC29_PRICE_URL,DEC29_PRICE_TABLE),))
        old_sources=[DEC29_NAND_PRIOR] if prior_ok else verified("prior",((DEC29_NAND_PRIOR,None),(DEC29_NAND_PRIOR_TW,None)))
        if sources and old_sources:
            rec.update(price_id=DEC29_EVENTS["price"],price_rows=[list(x) for x in DEC29_PRICE_ROWS],
                       nand_prior=[-5,0],nand_latest=[-8,-3],price_sources=sources+old_sources+[DEC29_REPORT],
                       price_grade="manual_official_table_20261229_runtime_body_attachment_identity",
                       as_of="2026-12-29")
            sections.append(("price",rec["price_sources"]))
    if rec.get("mix_id")!=DEC29_EVENTS["mix"]:
        a=verified("nand",DEC29_NAND_SOURCES);b=verified("essd",DEC29_ESSD_SOURCES)
        if a and b:
            rec.update(mix_id=DEC29_EVENTS["mix"],mix_period="2026Q3",mix_rows_usd_m=[list(x) for x in DEC29_MIX_ROWS],
                       mix_pct={name:round(100*e/n,1) for name,e,n in DEC29_MIX_ROWS},
                       mix_sources=a+b,mix_grade="manual_official_tables_20261229_runtime_body_attachment_identity")
            sections.append(("mix",a+b))
    if notes:
        print("dec29_evidence_source_held="+repr(notes))
        if STATUS_PATH.exists():
            with STATUS_PATH.open("a",encoding="utf-8") as f:f.write("- 12/29 가격·eSSD 원천 검증 보류(미발표 아님): "+repr(notes)+"\n")
    if not sections:return False
    pending=dict(previous) if source_errors or not PENDING_PATH.exists() else json.loads(PENDING_PATH.read_text(encoding="utf-8"))
    prior_alert=ALERT_PATH.read_text(encoding="utf-8").strip() if not source_errors and ALERT_PATH.exists() else ""
    pending[DEC29_KEY]=rec
    pending["updated_at_kst"]=now.isoformat(timespec="seconds")
    if source_errors:pending["rss_outage_note"]="Verified Dec29 only; unrelated RSS not acknowledged"
    PENDING_PATH.parent.mkdir(parents=True,exist_ok=True)
    PENDING_PATH.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    messages=["\n".join(_dec29_report(kind)+[f'• <a href="{html.escape(u,quote=True)}">원문·첨부표</a>' for u in sources]) for kind,sources in sections]
    ALERT_PATH.write_text("\n<<<TELEGRAM_MESSAGE_BREAK>>>\n".join(messages+([prior_alert] if prior_alert else []))+"\n",encoding="utf-8")
    print("dec29_evidence_pending="+",".join(k for k,_ in sections))
    return True


def main() -> int:
    scan_started = dt.datetime.now(KST)
    items, errors = collect()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "memory_scan_health.json").write_text(json.dumps({
        "started_at_kst": scan_started.isoformat(timespec="seconds"),
        "rss_error_count": len(errors),
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    foxconn, price, warnings = _collect_supplier_followups(dt.datetime.now(KST), load_state())
    nand_review_seen=any(_nand_dec12_review_family(v) for v in (load_state().get('seen') or {}).values())
    dec13_reprint_seen=any(_dec13_reprint_family(v) for v in (load_state().get('seen') or {}).values())
    generic_items = [item for item in items
                     if not _is_dram_nov27_story(item) and not _is_jpm_nov27_story(item)
                     and not _is_bofa_nov27_story(item) and not _is_nomura_nov27_story(item)
                     and not _cpu_baseline_story(item) and not _gpu_rental_story(item)
                     and not _is_kb_dec1_story(item) and not _is_gs_feedback_story(item)
                     and not _dec4_family(item) and not _nomura_dec3_family(item) and not _radar_family(item) and not _robot_family(item) and not _jpm_dec12_family(item) and not _dec13_jpm_repost_family(item) and not _dec21_family(item) and not _tf_ai_family(item) and not _dec29_family(item) and not (nand_review_seen and _nand_dec12_review_family(item)) and not (dec13_reprint_seen and _dec13_reprint_family(item))]
    write_outputs(generic_items, errors, foxconn, price, warnings)
    verified_nand_alert = _stage_nand_verified_reversal(errors)
    verified_nand_nov19 = _stage_nand_nov19_press_update(errors)
    # On incomplete RSS, finish an already staged independent NAND event first.
    verified_dram_nov27 = False if errors and (verified_nand_alert or verified_nand_nov19) else _stage_dram_nov27_update(errors)
    cycle_followups = (False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27)
                       else _stage_nov28_cycle_followups(errors))
    bofa_followup = (False if errors and (verified_nand_alert or verified_nand_nov19
                                          or verified_dram_nov27 or cycle_followups)
                     else _stage_bofa_nov27(errors))
    nomura_followup = (False if errors and (verified_nand_alert or verified_nand_nov19
                                            or verified_dram_nov27 or cycle_followups or bofa_followup)
                       else _stage_nomura_nov27(errors))
    export_pv_followup = (False if errors and (verified_nand_alert or verified_nand_nov19
                                                or verified_dram_nov27 or cycle_followups
                                                or bofa_followup or nomura_followup)
                          else _stage_export_pv(errors))
    cpu_followup = (False if errors and (verified_nand_alert or verified_nand_nov19
                                         or verified_dram_nov27 or cycle_followups or bofa_followup
                                         or nomura_followup or export_pv_followup)
                    else _stage_cpu_memory(errors))
    gpu_rental_followup = (False if errors and (verified_nand_alert or verified_nand_nov19
                                                or verified_dram_nov27 or cycle_followups or bofa_followup
                                                or nomura_followup or export_pv_followup or cpu_followup)
                          else _stage_gpu_rental(errors))
    kb_followup = (False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27
                                       or cycle_followups or bofa_followup or nomura_followup
                                       or export_pv_followup or cpu_followup or gpu_rental_followup)
                   else _stage_kb_dec1(errors))
    gs_followup = (False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27
                                       or cycle_followups or bofa_followup or nomura_followup or export_pv_followup
                                       or cpu_followup or gpu_rental_followup or kb_followup)
                   else _stage_gs_feedback(errors))
    dec4_followup=(False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27
                                         or cycle_followups or bofa_followup or nomura_followup or export_pv_followup
                                         or cpu_followup or gpu_rental_followup or kb_followup or gs_followup)
                   else _stage_dec4_memory_demand(errors))
    nomura_dec3_followup=(False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27
                        or cycle_followups or bofa_followup or nomura_followup or export_pv_followup
                        or cpu_followup or gpu_rental_followup or kb_followup or gs_followup or dec4_followup)
                        else _stage_nomura_dec3(errors))
    radar_followup=(False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27
                        or cycle_followups or bofa_followup or nomura_followup or export_pv_followup
                        or cpu_followup or gpu_rental_followup or kb_followup or gs_followup or dec4_followup or nomura_dec3_followup)
                        else _stage_weekly_radar(errors))
    robot_followup=(False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27
                        or cycle_followups or bofa_followup or nomura_followup or export_pv_followup
                        or cpu_followup or gpu_rental_followup or kb_followup or gs_followup or dec4_followup or nomura_dec3_followup or radar_followup)
                        else _stage_robot_memory(errors,items))
    jpm_dec12=(False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27
                        or cycle_followups or bofa_followup or nomura_followup or export_pv_followup
                        or cpu_followup or gpu_rental_followup or kb_followup or gs_followup or dec4_followup
                        or nomura_dec3_followup or radar_followup or robot_followup) else _stage_jpm_dec12(errors))
    nand_dec12=(False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27
                        or cycle_followups or bofa_followup or nomura_followup or export_pv_followup
                        or cpu_followup or gpu_rental_followup or kb_followup or gs_followup or dec4_followup
                        or nomura_dec3_followup or radar_followup or robot_followup or jpm_dec12)
                        else _stage_nand_dec12_evidence(errors))
    dec13_details=(False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27
                        or cycle_followups or bofa_followup or nomura_followup or export_pv_followup
                        or cpu_followup or gpu_rental_followup or kb_followup or gs_followup or dec4_followup
                        or nomura_dec3_followup or radar_followup or robot_followup or jpm_dec12 or nand_dec12)
                        else _stage_dec13_details(errors))
    dec21_evidence=(False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27 or cycle_followups or bofa_followup or nomura_followup or export_pv_followup or cpu_followup or gpu_rental_followup or kb_followup or gs_followup or dec4_followup or nomura_dec3_followup or radar_followup or robot_followup or jpm_dec12 or nand_dec12 or dec13_details)
                    else _stage_dec21_evidence(errors))
    tf_ai_revision=(False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27 or cycle_followups or bofa_followup or nomura_followup or export_pv_followup or cpu_followup or gpu_rental_followup or kb_followup or gs_followup or dec4_followup or nomura_dec3_followup or radar_followup or robot_followup or jpm_dec12 or nand_dec12 or dec13_details or dec21_evidence)
                    else _stage_tf_ai_revision(errors,items))
    dec29_evidence=(False if errors and (verified_nand_alert or verified_nand_nov19 or verified_dram_nov27 or cycle_followups or bofa_followup or nomura_followup or export_pv_followup or cpu_followup or gpu_rental_followup or kb_followup or gs_followup or dec4_followup or nomura_dec3_followup or radar_followup or robot_followup or jpm_dec12 or nand_dec12 or dec13_details or dec21_evidence or tf_ai_revision)
                    else _stage_dec29_evidence(errors))
    # A pending semantic key must never be checkpointed unless its exact alert
    # section exists. In particular no-alert state saves must not acknowledge
    # an unsent analyst model detail or future publisher-stage upgrade.
    if PENDING_PATH.exists():
        staged_doc = json.loads(PENDING_PATH.read_text(encoding="utf-8"))
        previous_semia = dict(load_state().get("semianalysis_accelerator_revision") or {})
        staged_semia = dict(staged_doc.get("semianalysis_accelerator_revision") or {})
        required = []
        if staged_semia.get("fact_key") != previous_semia.get("fact_key"):
            required.append("<b>[SemiAnalysis 가속기 투자·HBM 수요 하향]</b>")
        if staged_semia.get("nvidia_details_id") != previous_semia.get("nvidia_details_id"):
            required.append("<b>[SemiAnalysis 엔비디아 출하·가격 전망 세부 보강]</b>")
        if staged_semia.get("capex_mix_id") != previous_semia.get("capex_mix_id"):
            required.append("<b>[SemiAnalysis 40% 가정·전체 AI 설비투자 해석 보강]</b>")
        old_nand = dict(load_state().get("nand_2027_reversal_samr") or {})
        new_nand = dict(staged_doc.get("nand_2027_reversal_samr") or {})
        if new_nand.get("fact_key") != old_nand.get("fact_key"):
            required.append("<b>[NAND 2027 가격 반전 조기화·중국 SSD 규제 선행경보]</b>")
        if new_nand.get("press_20261119_event_id") != old_nand.get("press_20261119_event_id"):
            required.append("<b>[NAND 가격 전망 11/19 공식 상향 위험 경보 — 하락 시작 앞당김]</b>")
        previous_dram = dict(load_state().get(DRAM_NOV27_STATE_KEY) or {})
        staged_dram = dict(staged_doc.get(DRAM_NOV27_STATE_KEY) or {})
        if previous_dram.get("event_id") != staged_dram.get("event_id"):
            required.append(DRAM_NOV27_HEADER)
        if previous_dram.get("chart_evidence_id") != staged_dram.get("chart_evidence_id"):
            required.append(DRAM_CHART_HEADER)
        old_jpm = dict(load_state().get(JPM_CYCLE_STATE_KEY) or {})
        new_jpm = dict(staged_doc.get(JPM_CYCLE_STATE_KEY) or {})
        if old_jpm.get("event_id") != new_jpm.get("event_id"):
            required.append(JPM_CYCLE_HEADER)
        old_bofa = dict(load_state().get(BOFA_NOV27_STATE_KEY) or {})
        new_bofa = dict(staged_doc.get(BOFA_NOV27_STATE_KEY) or {})
        if old_bofa.get("event_id") != new_bofa.get("event_id"):
            required.append(BOFA_NOV27_HEADER)
        old_nomura = dict(load_state().get(NOMURA_NOV27_STATE_KEY) or {})
        new_nomura = dict(staged_doc.get(NOMURA_NOV27_STATE_KEY) or {})
        if old_nomura.get("event_id") != new_nomura.get("event_id"):
            required.append(NOMURA_NOV27_HEADER)
        old_export_pv = dict(load_state().get(EXPORT_PV_STATE_KEY) or {})
        new_export_pv = dict(staged_doc.get(EXPORT_PV_STATE_KEY) or {})
        if old_export_pv.get("event_id") != new_export_pv.get("event_id"):
            required.append(EXPORT_PV_HEADER)
        if old_export_pv.get("product_event_id") != new_export_pv.get("product_event_id"):
            required.append(EXPORT_PV_PRODUCT_HEADER)
        old_cpu = dict(load_state().get(CPU_MEMORY_STATE_KEY) or {})
        new_cpu = dict(staged_doc.get(CPU_MEMORY_STATE_KEY) or {})
        if old_cpu.get("events") != new_cpu.get("events"):
            required.append(CPU_MEMORY_HEADER)
        old_gpu_rental = dict(load_state().get(GPU_RENTAL_STATE_KEY) or {})
        new_gpu_rental = dict(staged_doc.get(GPU_RENTAL_STATE_KEY) or {})
        if old_gpu_rental.get("report_event_id") != new_gpu_rental.get("report_event_id"):
            required.append(GPU_RENTAL_REPORT_HEADER)
        if old_gpu_rental.get("index_event_id") != new_gpu_rental.get("index_event_id"):
            required.append(GPU_RENTAL_INDEX_HEADER)
        if old_gpu_rental.get("supplement_events") != new_gpu_rental.get("supplement_events"):
            required.append(GPU_RENTAL_SUPPLEMENT_HEADER)
        old_kb = dict(load_state().get(KB_DEC1_STATE_KEY) or {})
        new_kb = dict(staged_doc.get(KB_DEC1_STATE_KEY) or {})
        if old_kb.get("event_id") != new_kb.get("event_id"):
            required.append(KB_DEC1_HEADER)
        old_gs = dict(load_state().get(GS_FEEDBACK_STATE_KEY) or {})
        new_gs = dict(staged_doc.get(GS_FEEDBACK_STATE_KEY) or {})
        if old_gs.get("event_id") != new_gs.get("event_id"):
            required.append(GS_FEEDBACK_HEADER)
        for key,header in ((TF_SERVER_DEC4_KEY,TF_SERVER_DEC4_HEADER),(SNDK_DEC2_KEY,SNDK_DEC2_HEADER),(NOMURA_DEC3_KEY,NOMURA_DEC3_HEADER)):
            old_event=dict(load_state().get(key) or {})
            new_event=dict(staged_doc.get(key) or {})
            if (old_event.get("event_id"),old_event.get("contract_evidence_id")) != (new_event.get("event_id"),new_event.get("contract_evidence_id")):
                required.append(header)
        old_radar=dict(load_state().get(RADAR_KEY) or {})
        new_radar=dict(staged_doc.get(RADAR_KEY) or {})
        if old_radar.get("events") != new_radar.get("events"):
            required.append(RADAR_HEADER)
        if load_state().get(ROBOT_MEMORY_KEY) != staged_doc.get(ROBOT_MEMORY_KEY):
            required.append(ROBOT_MEMORY_HEADER)
        if load_state().get(JPM_DEC12_KEY) != staged_doc.get(JPM_DEC12_KEY):
            required.append(JPM_DEC12_HEADER)
        if load_state().get(NAND_DEC12_KEY) != staged_doc.get(NAND_DEC12_KEY):
            required.append(NAND_DEC12_HEADER)
        if load_state().get(DEC13_DETAIL_KEY) != staged_doc.get(DEC13_DETAIL_KEY):
            required.append(DEC13_DETAIL_HEADER)
        old_detail = load_state().get(DEC13_DETAIL_KEY) or {}
        new_detail = staged_doc.get(DEC13_DETAIL_KEY) or {}
        if old_detail.get("jpm_2027_revision_id") != new_detail.get("jpm_2027_revision_id"):
            required.append("⑧ JP모건 2027년 ASP 상향·수급 전환")
            required.append("2027년 범용 DRAM 수정: +29% → +38% (+9%p).")
        old_dec21=load_state().get(DEC21_EVIDENCE_KEY) or {}
        new_dec21=staged_doc.get(DEC21_EVIDENCE_KEY) or {}
        for key,header in (("trend_id",DEC21_TF_HEADER),("spot_id",DEC21_SPOT_HEADER),("omdia_id",DEC21_OMDIA_HEADER)):
            if old_dec21.get(key)!=new_dec21.get(key):required.append(header)
        if load_state().get(TF_AI_REV_KEY)!=staged_doc.get(TF_AI_REV_KEY):
            required.append(TF_AI_REV_HEADER)
        old_dec29=load_state().get(DEC29_KEY) or {}
        new_dec29=staged_doc.get(DEC29_KEY) or {}
        for key,header in (("price_id",DEC29_PRICE_HEADER),("mix_id",DEC29_MIX_HEADER)):
            if old_dec29.get(key)!=new_dec29.get(key):required.append(header)
        if required:
            body = ALERT_PATH.read_text(encoding="utf-8") if ALERT_PATH.exists() else ""
            missing_sections = [section for section in required if section not in body]
            if missing_sections:
                raise RuntimeError("Memory event key staged without matching Telegram section; state save blocked: "
                                   + ", ".join(missing_sections))
    if errors:
        if dec29_evidence:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"dec29_evidence_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if tf_ai_revision:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"tf_ai_revision_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if dec21_evidence:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"dec21_evidence_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if dec13_details:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"dec13_detail_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if nand_dec12:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"nand_dec12_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if jpm_dec12:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"jpm_dec12_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if robot_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"robot_memory_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if radar_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"weekly_radar_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if nomura_dec3_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"nomura_dec3_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if dec4_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"dec4_memory_demand_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if gs_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"gs_feedback_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if kb_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"kb_dec1_detail_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if gpu_rental_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"gpu_rental_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if cpu_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"cpu_memory_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if export_pv_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"export_pv_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if nomura_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"nomura_secondary_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if bofa_followup:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"bofa_secondary_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if cycle_followups:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"cycle_followup_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if verified_dram_nov27:
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"dram_primary_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if verified_nand_alert or verified_nand_nov19:
            # Verified, independent official report; no unrelated RSS state promoted.
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"nand_primary_only_alert=true incomplete_rss_sources={len(errors)}")
            return 0
        if _semia_independent_chart_fallback(errors):
            # Old RSS and all typed-price baselines remain untouched; only
            # a source-independent event can be acknowledged after sendMessage.
            currency_krw_guard.enforce_file(ALERT_PATH)
            print(f"semia_chart_only_alert=true rss_429_errors={len(errors)}; "
                  "generic_news_unacknowledged=true")
            return 0
        ALERT_PATH.unlink(missing_ok=True)
        print(f"memory_watch_incomplete=true source_errors={len(errors)}; Telegram suppressed")
        return 2
    # Hard gate: every foreign-currency amount that reaches Telegram must have
    # an immediately adjacent KRW conversion. If fresh FX cannot be verified,
    # stop this run rather than send an unconverted or stale amount.
    currency_krw_guard.enforce_file(ALERT_PATH)
    print(f"memory_watch_candidates={len(items)} errors={len(errors)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
