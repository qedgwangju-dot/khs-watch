#!/usr/bin/env python3
"""AI networking / optics structural-change web watcher.

Sources are Google News RSS queries, including a FUNDA publication-specific search.
The watcher is deliberately event-driven: first run establishes a baseline and later
runs emit Telegram-ready HTML only for new, high-signal items.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
from html.parser import HTMLParser
import json
import pathlib
import re
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

try:
    from scripts.ai_networking_optics_translation import offline_title, translate_to_korean
except ModuleNotFoundError:
    from ai_networking_optics_translation import offline_title, translate_to_korean

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "data" / "ai_networking_optics_watch_state.json"
PENDING_PATH = ROOT / "out" / "ai_networking_optics_watch_pending_state.json"
ALERT_PATH = ROOT / "out" / "ai_networking_optics_watch_telegram.html"
STATUS_PATH = ROOT / "out" / "ai_networking_optics_watch_status.md"

KST = ZoneInfo("Asia/Seoul")
NOW = dt.datetime.now(dt.timezone.utc)
# Apple data-center optical-I/O developments are monitored in this existing
# AI-optics watch, not in the unrelated iPhone Duo or Apple memory workflows.
APPLE_SIPH_COMPANY = "Apple Data Center Silicon Photonics"
APPLE_SIPH_HIRING_KEY = "apple|datacenter-siph|2026-11-official-hiring"
APPLE_SIPH_ROLE_SOURCES = (
    ("200684866", "2026-11-03", "https://jobs.apple.com/en-us/details/200684866-0836/silicon-photonics-epm-data-center-soc?team=APPST"),
    ("200695336", "2026-11-16", "https://jobs.apple.com/en-in/details/200695336-3401/silicon-photonics-optical-packaging-eng?team=HRDWR"),
)
APPLE_SIPH_MARKET_REFERENCE = (
    "https://www.trendforce.com/presscenter/news/20260615-13098.html"
)

# Official employer hiring is a leading supply-chain signal, not an order.
SPACEX_OPTICS_COMPANY = "SpaceX Optical Supply Chain Hiring"
SPACEX_JOBS_API = "https://boards-api.greenhouse.io/v1/boards/spacex/jobs"
SPACEX_JOB_BOARD = "https://job-boards.greenhouse.io/spacex/jobs/"
SPACEX_JOB_REFERENCES = {
    8827682002: ("2026-09-23", "https://www.themuse.com/jobs/spacex/manufacturing-engineer-supplier-development-optics-optomechanical-systems-starlink-3c6778"),
    8563613002: ("2026-07-16", "https://spacejobs.astrotalent.com/jobs/spacex-sourcing-specialist-space-lasers-starlink-3719"),
    8949272002: ("2026-11-22", "https://careers.investedinthemission.org/companies/starlink/jobs/100514381-sourcing-manager-network-infrastructure"),
}
SPACEX_REVIEW_IDS = (8827682002, 8563613002, 8949272002, 8826314002)

# Avicena / parallel microLED optical I/O is distinct from laser CPO and VCSEL.
AVICENA_COMPANY = "Avicena"
AVICENA_SERIES_C_KEY = "avicena|funding|series-c|2026-11-24"
AVICENA_PRIOR_KEYS = {
    "avicena|funding|series-a|2022",
    "avicena|funding|series-b|2025",
    "avicena|evaluation-kit|initial-2026-03",
    "avicena|evaluation-kit|1tbps-2026-08",
    "avicena|connectorized-demo|2026-09",
    "avicena|tsmc|pd-development-2025",
    "avicena|ams-osram|joint-development-2023",
    "avicena|roadmap|first-commercial-product-2027",
}
AVICENA_RELEASE_URL = "https://avicena.tech/avicena-raises-100-million-series-c-to-accelerate-commercialization-of-microled-optical-interconnects-for-ai-infrastructure/"
AVICENA_WIRE_MIRROR = "https://www.streetinsider.com/Business%2BWire/Avicena%2BRaises%2B%24100%2BMillion%2BSeries%2BC%2Bto%2BAccelerate%2BCommercialization%2Bof%2BmicroLED%2BOptical%2BInterconnects%2Bfor%2BAI%2BInfrastructure/27390064.html"
AVICENA_INVESTOR_URL = "https://www.mcgc.com/news_release/02799.html"
AVICENA_MEDIA_URL = "https://ventureburn.com/avicena-raises-100-million-fix-datacenters-microled-optical-links/?amp=1"
AVICENA_SERIES_C_TITLE = "Avicena Raises $100 Million Series C to Accelerate Commercialization of microLED Optical Interconnects for AI Infrastructure"
AVICENA_PRIMARY_HOSTS = {"avicena.tech", "mcgc.com", "tsmc.com", "ams-osram.com", "businesswire.com"}
AVICENA_NEWS_HOSTS = {"ventureburn.com", "axios.com", "biztechjournals.com", "pulse2.com", "newsverse.kr", "photonics.com", "digitimes.com", "reuters.com", "bloomberg.com", "lightreading.com"}

# Distinct R&D-only channel inside the existing optics workflow; no new runner,
# state file, schedule, credential or Telegram destination is introduced.
NVIDIA_HUANG_CPO_OUTLOOK_KEY = "nvidia|huang-resignation|cpo-outlook|2026-11-16"
# Preserve the earlier confirmed CEO resignation while not presenting Nov-16
# third-party CPO speculation as a new investment or manufacturing decision.

COUPE_FUNDA_PRIOR_KEYS = {"cpo-coupe|funda|2026-11-13|bonding-test-ramp-delay"}
COUPE_SIGNAL_CATEGORIES = {
    "COUPE W2W 진공본딩 장비·수율",
    "COUPE 2차 검사 장비 선정",
    "COUPE 스위치 양산 일정·출하 위험",
}
SC26_NVIDIA = "SC26 NVIDIA Rubin & CPO"
SC26_AMD = "SC26 AMD HPC"
SC26_TOP500 = "SC26 TOP500 HANGANG"
SC26_COMPANIES = {SC26_NVIDIA, SC26_AMD, SC26_TOP500}
SC26_END_DATE = dt.date(2026, 11, 25)
SC26_KNOWN_KEYS = {
    "sc26|nvidia|rubin-hpc|announced-2026-11-16",
    "sc26|lambda|cpo|first-deployment-2026-11-16",
    "sc26|amd|mi430x|roadmap-2026-11-12",
    "sc26|amd|lux|open-2026-11-16",
    "sc26|amd|venice-x|roadmap-2026-11-16",
    "sc26|top500|hangang|2026-11|rank-12",
    "sc26|top500|lineshine|2026-11|rank-1",
}
SC26_OFFICIAL_DOMAINS = {
    "nvidia.com", "amd.com", "lambda.com", "hpe.com",
    "top500.org", "kisti.re.kr", "ornl.gov", "energy.gov",
}

OOI_COMPANY = "NVIDIA OOI & DWDM"
OOI_WATCH_VERSION = 1
OOI_REFERENCE_BASELINE_KEYS = {
    "nvidia|ooi|jlt-concept-2023",
    "nvidia|ooi|semicon-west-prototype-2026-10-13",
    "nvidia|dwdm|256gbps-8x32-2026-ofc",
}
OOI_VERIFIED_REFERENCE = {
    "semicon_west_talk_date": "2026-10-13",
    "wccftech_publication_date": "2026-10-19",
    "old_jlt_research_date": "2023-02-15",
    "dwdm_paper_year": 2026,
    "dwdm_wavelength_count": 8,
    "dwdm_gbps_per_wavelength": 32,
    "dwdm_aggregate_gbps": 256,
    "ooi_status": "prototype_only",
    "feynman_2028_ooi_confirmed": False,
    "confirmed_ooi_customer_order": False,
    "confirmed_ooi_volume_shipments": False,
    "official_sources": [
        "https://www.nvidia.com/en-us/events/semicon-west/",
        "https://research.nvidia.com/publication/2023-02_beyond-cpo-motivation-and-approach-bringing-optics-silicon-interposer",
        "https://research.nvidia.com/research-area/circuits-and-vlsi-design",
        "https://doi.org/10.1364/OFC.2026.M4B.2",
    ],
}
CREDO_COMPANY = "Credo"
# Additional commercial optical-infrastructure watchers share the active
# AI optics workflow, Telegram route, state and schedule.
AMAZON_EBO_COMPANY = "3M Amazon Optical EBO"
FIBER_SPOT_COMPANY = "Optical Fiber Spot & Preform"
TAIHAN_CABLE_COMPANY = "Taihan Fiberoptic America Deliveries"
NEW_OPTICAL_INFRA_SCOPES = {AMAZON_EBO_COMPANY, FIBER_SPOT_COMPANY, TAIHAN_CABLE_COMPANY}
NEW_OPTICAL_INFRA_VERSION = 2
TAIHAN_DIRECT_REPORT_URL = "https://m.datatooza.com/article/202610211156265998661c44de84_80"
NEW_OPTICAL_INFRA_BASELINES = {
    "3m|amazon|2026-10-19-warrant-v1",
    "3m|microsoft|2026-07-15-ebo",
    "fiber|trendforce|2026-10-19-spot-shortage",
    "taihan|2026-02-first-order",
    "taihan|2026-06-second-contract",
}

# Additional JPMorgan-specified suppliers. Past coverage is NOT a new material event.
NETWORKING_ADDED_SUPPLIERS = {"Amphenol", "Ciena", "Celestica"}
NETWORKING_ADDED_FROM_UTC = dt.datetime(2026, 10, 18, 9, 17, tzinfo=dt.timezone.utc)
CREDO_MONITOR_VERSION = 1
# Pre-existing public releases are a silent baseline, never new deliveries.
CREDO_PRIOR_EVENT_KEYS = {
    "credo|srmo|workstream-launch-2026-10",
    "credo|alc|2027-shipping-announcement",
    "credo|npo|fy28-plan",
    "credo|optics|fy27-600m-guidance",
    "credo|amd|weaver-demo-2026-10",
}
CREDO_VERIFIED_BASELINE = {
    "fy2027_optical_revenue_guidance_usd_m_min_exclusive": 600,
    "fy2027_q1_total_revenue_usd_m": 479,
    "fy2027_q1_gaap_gross_margin_pct": 64.5,
    "fy2027_q1_gaap_net_income_usd_m": 129.4,
    "fy2028_npo_revenue_expected_not_confirmed": True,
    "npo_6_4t_2028_volume_production_confirmed": False,
    "srmo_ocp_spec_approval_target_year": 2027,
    "alc_1_6t_shipping_target_year": 2027,
    "credo_customer_unnamed_not_verified": True,
    "baseline_evidence": [
        "2026-09-01 Credo FY2027 Q1 official results",
        "2026-10-09 Credo OCP products",
        "2026-10-12 Credo SRMO workstream and ALC announcements",
        "2026-10-13 Credo technology roadmap",
    ],
}

# Historical reference, not a delivered-alert acknowledgement.
SPIL_CPO_COMPANY = "NVIDIA SPIL CPO"
SPIL_CPO_SCOPES = {SPIL_CPO_COMPANY, "NVIDIA", "CPO Packaging & Test", "CPO Equipment Supply Chain"}
SPIL_CPO_BASELINE_KEY = "spil|cpo|capacity-plan|2026-10-21"
SPIL_CPO_SHIPMENT_PLAN_KEY = "spil|cpo|shipment-plan|2027"
SPIL_CPO_HISTORICAL_KEYS = {SPIL_CPO_BASELINE_KEY, SPIL_CPO_SHIPMENT_PLAN_KEY}
SPIL_CPO_REFERENCE = {
    "announcement_date": "2026-10-21", "supplier": "SPIL", "scope": "Taiwan CPO optical-engine assembly capacity",
    "low_volume_start": "2026-Q3", "target_2027_mid_multiple": 15, "target_2028_end_additional_multiple": 2,
    "absolute_capacity": None, "actual_target_achievement": None,
    "original_delivery_status": "not_proven; related shipment-plan message confirmed 2026-11-10",
    "nvidia_url": "https://nvidianews.nvidia.com/news/nvidia-and-supply-chain-partners-expand-capacity-to-accelerate-ai-infrastructure-buildout",
    "spil_url": "https://www.spilglobal.com/NewsDetail/d968ea095a2d08fe",
}
SPIL_CPO_ARCHIVES = (
    "https://nvidianews.nvidia.com/news",
    "https://www.spilglobal.com/News/38bffb66bc6ad759",
)
SPIL_CPO_QUERIES = (
    ('("SPIL" OR "Siliconware Precision") ("optical engine" OR "optical-engine" OR CPO OR "co-packaged optics") (capacity OR assembly OR yield OR testing OR order OR production OR shipment OR delay OR qualification) when:14d', "en-US", "US", "US:en"),
    ('(矽品 OR SPIL) (CPO OR 共同封裝光學 OR 光引擎 OR 光學引擎) (產能 OR 擴產 OR 設備 OR 良率 OR 測試 OR 量產 OR 出貨 OR 訂單 OR 延後) when:14d', "zh-TW", "TW", "TW:zh-Hant"),
)
SPIL_CPO_OFFICIAL_HOSTS = {"nvidianews.nvidia.com", "investor.nvidia.com", "spilglobal.com", "www.spilglobal.com"}
SPIL_CPO_TRADE_HOSTS = {"sdxcentral.com", "digitimes.com", "trendforce.com", "reuters.com", "bloomberg.com", "lightreading.com", "photonics.com", "technews.tw", "moneydj.com", "ctee.com.tw", "udn.com"}

COMPANIES = {
    SPIL_CPO_COMPANY: {"ticker": "NVDA / ASX", "direct_only": True},
    SPACEX_OPTICS_COMPANY: {"ticker": "SpaceX", "direct_only": True},
    "Avicena": {
        "ticker": "비상장",
        "aliases": ["Avicena", "AvicenaTech", "LightBundle", "아비세나", "아비센나"],
        "queries": [
            '("Avicena" OR "LightBundle" OR 아비세나 OR 아비센나) (microLED OR "optical interconnect" OR 광연결 OR 투자 OR funding OR "Series C" OR customer OR shipment OR qualification OR production OR foundry OR contract OR commercialization) when:21d',
            'site:avicena.tech (Avicena OR LightBundle) (funding OR evaluation OR customer OR qualification OR shipment OR product OR manufacturing OR partnership) when:21d',
        ],
        "locales": [
            {"hl": "en-US", "gl": "US", "ceid": "US:en"},
            {"hl": "ko", "gl": "KR", "ceid": "KR:ko"},
        ],
    },
    "SC26 NVIDIA Rubin & CPO": {
        "ticker": "NVDA / CPO",
        "aliases": ["NVIDIA", "Lambda", "Rubin HPC", "NVIDIA Photonics"],
        "queries": [
            '("Rubin HPC" OR "NVIDIA Rubin HPC") (SC26 OR NVIDIA OR performance OR customer OR shipping OR production) when:14d',
            '(NVIDIA Lambda) ("CPO" OR "co-packaged optics" OR photonics) (GPU OR cluster OR deployed OR latency OR customer OR shipment) when:14d',
        ],
    },
    "SC26 AMD HPC": {
        "ticker": "AMD / HPE",
        "aliases": ["AMD", "MI430X", "Venice-X", "Lux", "Oak Ridge"],
        "queries": [
            '(AMD) ("MI430X" OR "Venice-X") (SC26 OR HPC OR production OR customer OR performance OR order) when:14d',
            '(AMD) ("Lux" OR "ORNL" OR "Oak Ridge") (SC26 OR supercomputer OR "AI factory" OR deployment OR operational) when:14d',
        ],
    },
    "SC26 TOP500 HANGANG": {
        "ticker": "TOP500 / KISTI",
        "aliases": ["KISTI", "HANGANG", "한강", "TOP500"],
        "queries": [
            '("HANGANG" OR "한강" OR "KISTI") ("TOP500" OR supercomputer OR "슈퍼컴퓨터") ("November" OR 2026 OR SC26 OR 12위) when:14d',
            '("TOP500" OR "68th TOP500") ("HANGANG" OR "LineShine" OR "new entrant" OR "신규 진입") when:14d',
        ],
    },
    "NVIDIA": {
        "ticker": "NVDA",
        "aliases": ["NVIDIA", "Nvidia"],
        "query": 'NVIDIA (Spectrum-X OR NVLink OR BlueField OR networking OR Ethernet OR CPO OR "co-packaged optics" OR "silicon photonics" OR 1.6T OR 3.2T)',
    },
    "NVIDIA OOI & DWDM": {
        "ticker": "NVDA",
        "aliases": ["NVIDIA", "Nikola Nedovic", "Optics-on-Interposer", "OOI", "DWDM"],
        "queries": [
            '"NVIDIA" ("optics-on-interposer" OR "optics on interposer" OR "OOI") (qualification OR reliability OR "thermal cycling" OR "insertion loss" OR customer OR integration OR packaging OR production OR shipping OR prototype OR SEMICON)',
            '"NVIDIA" (DWDM OR "wavelength division multiplexing") ("256 Gb/s" OR "512 Gb/s" OR "8 wavelengths" OR "optical I/O" OR prototype OR reliability OR customer OR production OR demonstrated)',
        ],
    },
    "Broadcom": {
        "ticker": "AVGO",
        "aliases": ["Broadcom"],
        "query": 'Broadcom (AI Ethernet OR Tomahawk OR Thor OR networking OR optical OR CPO OR "co-packaged optics" OR 1.6T OR 3.2T)',
    },
    "Arista Networks": {
        "ticker": "ANET",
        "aliases": ["Arista Networks", "Arista"],
        "query": '"Arista Networks" (AI networking OR Ethernet OR 800G OR 1.6T OR 3.2T OR optics OR optical OR cluster OR hyperscaler)',
    },
    "Amphenol": {
        "ticker": "APH",
        "aliases": ["Amphenol", "Amphenol Corporation"],
        "query": '"Amphenol" ("AI data center" OR datacom OR "high-speed interconnect" OR "high speed connectors" OR "high-speed cable" OR "optical interconnect") (order OR contract OR supply OR shipped OR shipments OR revenue OR capacity OR manufacturing OR customer OR qualification OR results)',
    },
    "Ciena": {
        "ticker": "CIEN",
        "aliases": ["Ciena", "WaveLogic", "Waveserver"],
        "query": '"Ciena" (WaveLogic OR Waveserver OR "data center interconnect" OR "optical pluggable" OR 800G OR 1.6T OR "AI networking" OR "coherent optical") (customer OR contract OR order OR deployment OR shipped OR production OR results OR revenue OR guidance OR capacity)',
    },
    "Celestica": {
        "ticker": "CLS",
        "aliases": ["Celestica"],
        "query": '"Celestica" (hyperscaler OR "networking switch" OR "data center networking" OR HPS OR "800G switch" OR "AI networking") (program OR orders OR contract OR manufacturing OR shipped OR production OR ramp OR revenue OR guidance OR capacity OR results)',
    },
    "Marvell": {
        "ticker": "MRVL",
        "aliases": ["Marvell"],
        "query": 'Marvell (optical DSP OR SerDes OR interconnect OR networking OR 800G OR 1.6T OR 3.2T OR CPO OR "co-packaged optics" OR "Celestial AI" OR "photonic fabric" OR "200G/lane" OR DAC OR ACC OR "active copper cable" OR "co-packaged copper")',
    },
    "3M Amazon Optical EBO": {
        "ticker": "MMM/AMZN",
        "aliases": ["3M", "3M Company", "Amazon", "Microsoft", "Expanded Beam Optical"],
        "queries": [
            '("3M" OR "3M Company") (Amazon OR AWS) ("optical connectivity" OR "expanded beam optical" OR warrant OR "data center products") (vest OR agreement OR contract OR purchases OR payments OR sales OR 2026)',
            '("3M" OR "Expanded Beam Optical") (Amazon OR Microsoft OR EBO) (purchase order OR commercial deployment OR signed OR shipped OR production OR optical ferrule OR 2027)',
        ],
    },
    "Optical Fiber Spot & Preform": {
        "ticker": "광섬유 수급",
        "aliases": ["TrendForce", "Optical Fiber", "Fiber Preform"],
        "queries": [
            '("TrendForce" OR 集邦) ("optical fiber" OR 光纤 OR 光纖) (spot price OR shortage OR 2028 OR preform OR 92%)',
            '("optical fiber" OR "fiber preform") (spot price OR shortage OR capacity OR inventory OR lead time) (data center OR AI OR TrendForce)',
        ],
    },
    "Taihan Fiberoptic America Deliveries": {
        "ticker": "010170.KQ",
        "aliases": ["대한광통신", "TAIHAN FIBEROPTICS", "TFO America"],
        "queries": [
            '"대한광통신" ("864심" OR "초고심수" OR "광케이블" OR "하이퍼스케일") ("공급" OR "출하" OR "선적" OR "2차" OR "계약")',
            '("TAIHAN FIBEROPTICS" OR "TFO America" OR "대한광통신") (AI OR hyperscale OR 864 OR optical fiber) (delivery OR shipment OR order OR supply)',
        ],
        "locales": [
            {"hl": "ko", "gl": "KR", "ceid": "KR:ko"},
            {"hl": "en-US", "gl": "US", "ceid": "US:en"},
        ],
    },
    "Lumentum": {
        "ticker": "LITE",
        "aliases": ["Lumentum"],
        "query": 'Lumentum (AI datacenter OR data center OR optical OR laser OR CPO OR 800G OR 1.6T OR 3.2T OR transceiver OR ELS OR ELSFP OR "external laser source" OR "external light source" OR "CW laser" OR UHP OR 350mW OR 400mW)',
    },
    "Lumentum Supply & Capacity": {
        "ticker": "LITE",
        "aliases": ["Lumentum", "Michael Hurlston", "ルメンタム"],
        "queries": [
            '"Lumentum" ("sold out" OR "sold-out" OR "fully booked" OR "capacity sold" OR "fully allocated") (2029 OR 2028 OR AI)',
            '("Lumentum" OR "Michael Hurlston") ("70%" OR "30%" OR "unmet demand" OR "demand shortfall" OR "supply shortage") (laser OR photonic OR optics OR AI)',
            '"Lumentum" (Japan OR Tokyo OR Sagamihara OR Takao) ("12-fold" OR "12 times" OR "$350 million" OR "350 million" OR "factory" OR capacity expansion)',
            '"Lumentum" (hyperscaler OR customers) ("share capex" OR "share capital expenditures" OR "fund capacity" OR "co-invest" OR "prepayment" OR "long-term agreement")',
            '"Lumentum" ("2030" OR "booked through" OR "order reservations") (laser OR photonics OR optics OR capacity)',
            '"Lumentum" (Japan OR Tokyo OR "Michael Hurlston") (acquisition OR M&A OR "definitive agreement" OR "customer deposits" OR "factory commissioning")',
        ],
    },
    "Coherent": {
        "ticker": "COHR",
        "aliases": ["Coherent"],
        "query": 'Coherent (PhotonLink OR "integrated optics" OR "complete optical solution" OR "end-to-end" OR "vertical integration" OR CPO OR NPO OR "chip-to-chip" OR "silicon photonics" OR SiPh OR InP OR ELS OR ELSFP OR "external laser source" OR "external light source" OR "CW laser" OR 400mW OR "specialty fiber" OR "polarization-maintaining fiber" OR "mode-matching fiber" OR "multicore fiber" OR "customer engagement" OR "long-term agreement" OR "content opportunity" OR 800G OR 1.6T OR 3.2T)',
    },
    "Credo": {
        "ticker": "CRDO",
        "aliases": ["Credo", "Credo Technology", "ZeroFlap", "DustPhotonics"],
        "queries": [
            '"Credo" ("ZeroFlap" OR "SRMO" OR "NPO" OR "near-package optics" OR "6.4T" OR "DustPhotonics") ("customer" OR "order" OR "guidance" OR "revenue" OR "approval" OR "production" OR "shipment" OR "qualification" OR "standard" OR "2027" OR "2028")',
            '"Credo Technology" ("optical" OR "ALC" OR "NPO" OR "OmniConnect" OR "micro-emitter" OR "SENKO" OR "PILOT") ("scale-up" OR "design win" OR "OCP" OR "supply" OR "customer" OR "shipment" OR "revenue" OR "launch")',
        ],
    },
    "US Optical Policy": {
        "ticker": "FCC/의회",
        "aliases": ["FCC", "Federal Communications Commission", "U.S. Senate", "Congress"],
        "queries": [
            '"optical transceiver" (FCC OR "Federal Communications Commission") (China OR Chinese OR restriction OR rule OR "Covered List" OR 3.2T OR "domestic content" OR 65% OR 75%)',
            '"optical transceiver" (Senate OR Congress OR "national security systems") (China OR Chinese OR Innolight OR Eoptolink)',
            '"optical transceiver" ("Buy American" OR "domestic end product" OR HBOM OR SBOM)',
            '("Morgan Stanley" OR "Marc Lehman") (FCC OR optical OR transceiver) (3.2T OR 65% OR 75% OR Lumentum OR Coherent OR AAOI)',
        ],
    },
    "AXT": {
        "ticker": "AXTI",
        "aliases": ["AXT", "AXT Inc.", "AXT-Tongmei", "Tongmei"],
        "queries": [
            'AXT (InP OR "indium phosphide") (substrate OR shortage OR "export license" OR capacity OR "data center" OR optical)',
            'AXT ("6-inch InP" OR "6 inch InP") (Coherent OR Lumentum OR Casela OR "capacity reservation" OR prepayment OR "long-term supply")',
            'AXT InP (capacity reservation OR deposit OR prepayment OR "crystal growth" OR pilot OR yield OR "mass production")',
        ],
    },
    "InP Supply Chain": {
        "ticker": "InP 공급망",
        "aliases": ["InP", "indium phosphide", "Sumitomo Electric", "IQE", "Casela"],
        "queries": [
            '"indium phosphide" substrate ("data center" OR optical OR transceiver OR CPO OR 1.6T OR 3.2T) (shortage OR "lead time" OR capacity OR price OR export)',
            '"InP substrate" (shortage OR capacity OR "export license" OR "lead time" OR "capacity reservation" OR prepayment) (laser OR transceiver OR AI OR CPO)',
            '("6-inch InP" OR "6 inch InP") (Coherent OR Lumentum OR Casela OR capacity OR agreement OR prepayment)',
        ],
    },
    "GaAs Optical Supply Chain": {
        "ticker": "GaAs 광통신",
        "aliases": ["GaAs", "gallium arsenide", "WIN Semiconductors", "WIN Semi", "VPEC", "Visual Photonics Epitaxy"],
        "queries": [
            '("GaAs" OR "gallium arsenide" OR "WIN Semiconductors" OR "WIN Semi" OR VPEC) ("1.6T" OR "3.2T" OR CPO OR optical OR transceiver OR photodiode OR laser) (capacity OR shipment OR demand OR order OR shortage OR pricing OR qualification)',
            '("砷化鎵" OR "穩懋" OR "全新") ("光通訊" OR "1.6T" OR CPO) (出貨 OR 產能 OR 訂單 OR 需求 OR 漲價 OR 驗證)',
        ],
        "locales": [
            {"hl": "en-US", "gl": "US", "ceid": "US:en"},
            {"hl": "zh-TW", "gl": "TW", "ceid": "TW:zh-Hant"},
        ],
    },
    "Applied Optoelectronics": {
        "ticker": "AAOI",
        "aliases": ["Applied Optoelectronics", "AOI", "AAOI"],
        "query": '"Applied Optoelectronics" (800G OR 1.6T OR 3.2T OR transceiver OR optical OR hyperscaler OR customer OR capacity OR shipment OR FCC OR China OR ECOC)',
    },
    "AAOI Taiwan Power-to-Production": {
        "ticker": "AAOI/BE",
        "aliases": ["Applied Optoelectronics", "AAOI", "祥茂光電", "Bloom Energy", "賀喜能源"],
        "queries": [
            '("祥茂光電" OR "Applied Optoelectronics" OR "AAOI") ("Bloom Energy" OR "賀喜能源" OR "Leadray") (SOFC OR 燃料電池 OR 發電 OR 供電 OR power OR expansion)',
            '("祥茂光電" OR "AAOI Taiwan" OR "AOI Taiwan") (Bloom OR SOFC OR "fuel cell" OR "on-site power" OR power OR 供電 OR 電力 OR 擴廠) (installation OR construction OR permit OR supply OR operation OR 2027 OR MW)',
            '("祥茂光電" OR "賀喜能源") ("驗收" OR "補助" OR "供氣" OR "運轉" OR "併網" OR "發電" OR "量產" OR "出貨" OR "電力" OR Bloom)',
        ],
        "locales": [
            {"hl": "zh-TW", "gl": "TW", "ceid": "TW:zh-Hant"},
            {"hl": "en-US", "gl": "US", "ceid": "US:en"},
        ],
    },
    "Fabrinet": {
        "ticker": "FN",
        "aliases": ["Fabrinet"],
        "query": '"Fabrinet" ("data center" OR datacom OR optical OR 800G OR 1.6T OR CPO OR "optical packaging") (customer OR agreement OR order OR capacity OR production OR shipment OR revenue OR guidance OR ramp)',
    },
    "CPO Packaging & Test": {
        "ticker": "CPO 패키징·검사",
        "aliases": ["TSMC", "COUPE", "CPO testing", "optical engine", "electro-optical testing"],
        "queries": [
            'CPO (COUPE OR "advanced packaging" OR "optical engine") (yield OR capacity OR ramp OR production OR bottleneck OR order OR qualification OR shipment)',
            'CPO (testing OR "electro-optical test" OR "electro optical test" OR burn-in OR "high-power module socket" OR "testing throughput") (production OR volume OR capacity OR bottleneck OR standard OR qualification)',
            '("silicon photonics" OR SiPh) (packaging OR "fiber attach" OR FAU OR coupling) (yield OR production OR capacity OR qualification OR reliability OR shipment)',
            'Yole ("silicon photonics" OR CPO) (capacity OR forecast OR bottleneck OR "fiber attach" OR InP)',
            '("CPO" OR "COUPE") ("FAU" OR "fiber array" OR "grating coupling" OR "edge coupling") ("test time" OR "insertion loss" OR "coupling loss" OR "alignment" OR "yield" OR "volume production")',
            '("CPO" OR "co-packaged optics" OR "silicon photonics" OR SiPh OR COUPE) ("package substrate" OR "packaging substrate" OR "packaged substrate" OR "substrate-level multi-chip" OR interposer OR "glass substrate" OR "glass interposer" OR "ABF substrate" OR "organic substrate") (customer OR "design win" OR qualification OR production OR shipment OR order OR capacity OR yield OR warpage OR thermal OR "insertion loss" OR "low loss" OR CTE OR bottleneck)',
            '("TSMC" OR COUPE OR "Spectrum-X") ("W2W" OR "wafer-to-wafer" OR "vacuum bonding" OR "hybrid bonding") (yield OR sampling OR selection OR tool OR delivery OR production OR 2027 OR 2028)',
            '("CPO" OR COUPE) ("Insertion 2" OR "second test insertion" OR "test vendor") (selection OR undecided OR award OR certification OR qualification OR delay OR 2028)',
            '("FUNDA" OR "FUNDAAI") ("CPO" OR COUPE OR "co-packaged optics") (bonding OR testing OR delay OR shipment OR yield)',
            'site:fundaai.substack.com ("COUPE" OR "CPO" OR "co-packaged optics" OR "W2W" OR "Insertion 2")',
        ],
    },
    "Opticore": {
        "ticker": "380540.KQ",
        "aliases": ["옵티코어", "Opticore"],
        "queries": [
            '"옵티코어" ("광트랜시버" OR "400G" OR "800G" OR "1.6T") (수주 OR 공급계약 OR 발주 OR 검수 OR 납품 OR 계약기간 OR 정정 OR "AI 데이터센터")',
            '"Opticore" ("optical transceiver" OR 400G OR 800G OR 1.6T) (order OR contract OR shipment OR qualification OR "data center")',
        ],
        "locales": [
            {"hl": "ko", "gl": "KR", "ceid": "KR:ko"},
            {"hl": "en-US", "gl": "US", "ceid": "US:en"},
        ],
    },
    "OE Solutions": {
        "ticker": "138080.KQ",
        "aliases": ["오이솔루션", "OE Solutions"],
        "queries": [
            '"오이솔루션" (800G OR 1.6T OR ELSFP OR EML OR 광트랜시버) (샘플 OR 검증 OR 인증 OR 양산 OR 수주 OR 공급 OR 출하 OR 고객)',
            '"OE Solutions" (800G OR 1.6T OR ELSFP OR EML OR transceiver) (sample OR qualification OR certification OR shipment OR production OR customer OR order)',
        ],
        "locales": [
            {"hl": "ko", "gl": "KR", "ceid": "KR:ko"},
            {"hl": "en-US", "gl": "US", "ceid": "US:en"},
        ],
    },
    "Sungho Electronics / ADST": {
        "ticker": "043260.KQ",
        "aliases": ["성호전자", "Sungho Electronics", "ADST", "에이디에스테크"],
        "queries": [
            '("성호전자" OR "에이디에스테크" OR ADST) (CPO OR 광트랜시버 OR 광정렬 OR "렌즈 얼라인먼트" OR "Fiber Array Alignment" OR 검사장비 OR 외부광원) (수주 OR 발주 OR PO OR 공급 OR 납품 OR 검수 OR 양산 OR 증설 OR 고객)',
            '("Sungho Electronics" OR ADST) (CPO OR "co-packaged optics" OR "active alignment" OR "lens alignment" OR "fiber array alignment" OR inspection OR ELS) (order OR PO OR contract OR shipment OR qualification OR production OR customer)',
        ],
        "locales": [
            {"hl": "ko", "gl": "KR", "ceid": "KR:ko"},
            {"hl": "en-US", "gl": "US", "ceid": "US:en"},
        ],
    },
    "POET Technologies": {
        "ticker": "POET",
        "aliases": ["POET Technologies", "POET", "Optical Interposer", "Sivers Semiconductors"],
        "query": '"POET Technologies" (CPO OR "co-packaged optics" OR ELS OR "external light source" OR "external laser source" OR "Optical Interposer" OR Sivers) (customer OR sampling OR qualification OR production OR shipment OR order OR contract OR design win OR manufacturing)',
    },
    "TFLN Supply Chain": {
        "ticker": "TFLN 공급망",
        "aliases": ["TFLN", "thin-film lithium niobate", "thin film lithium niobate", "HyperLight", "AFR Milan", "Advanced Fiber Resources"],
        "queries": [
            '("thin-film lithium niobate" OR "thin film lithium niobate" OR TFLN) (CPO OR NPO OR LPO OR "200G/lane" OR "400G/lane") (customer OR sampling OR qualification OR production OR shipment OR foundry OR capacity OR order OR "design win")',
            '(HyperLight OR "AFR Milan" OR "Advanced Fiber Resources") (TFLN OR modulator) ("AI infrastructure" OR datacenter OR "data center" OR CPO OR NPO) (production OR customer OR shipment OR qualification OR sampling OR capacity OR order)',
        ],
    },
    "ELS Connector Supply Chain": {
        "ticker": "ELSFP 연결부품",
        "aliases": ["ELSFP", "SENKO", "TE Connectivity", "Molex", "Furukawa Electric", "blind-mate"],
        "queries": [
            '(ELSFP OR "external laser source") ("blind-mate" OR "blind mate" OR connector OR ferrule OR "insertion loss") (CPO OR NPO) (qualification OR production OR shipment OR customer OR order OR standard OR reliability)',
            '("SENKO" OR "TE Connectivity" OR Molex OR "Furukawa Electric") ELSFP (CPO OR "external laser") (production OR shipment OR qualification OR customer OR order OR "OIF-ELSFP")',
        ],
    },
    "Volantis": {
        "ticker": "비상장",
        "aliases": ["Volantis", "Volantis Semiconductor"],
        "queries": [
            'Volantis',
            '"Volantis" ("Series A" OR funding OR financing OR raises OR A-1 OR photonic OR VCSEL)',
            '"Volantis" (A-1 OR "photonic memory" OR "optical memory" OR "memory wall" OR "optical fabric" OR VCSEL OR inference) (customer OR sampling OR silicon OR tapeout OR benchmark OR commercialization OR delivery OR production OR partnership OR funding OR raises)',
            '"Volantis" ("10,000 tokens" OR "20 trillion" OR "240 TB/s" OR "10 TB" OR "1 pJ/bit" OR "220 memory chips")',
        ],
    },
    "Lightmatter": {
        "ticker": "비상장",
        "aliases": ["Lightmatter", "Passage"],
        "query": 'Lightmatter (Passage OR Guide OR photonic OR optical OR CPO OR NPO OR CPX OR "NVLink Fusion") (sampling OR customer OR deployment OR production OR shipment OR validation OR benchmark OR partnership OR funding OR financing OR manufacturing)',
    },
    "Ayar Labs": {
        "ticker": "비상장",
        "aliases": ["Ayar Labs", "TeraPHY", "SuperNova"],
        "query": '"Ayar Labs" (TeraPHY OR SuperNova OR optical OR CPO OR "NVLink Fusion" OR "extended memory") (customer OR deployment OR production OR shipment OR validation OR qualification OR sampling OR partnership OR funding OR financing OR "high-volume manufacturing" OR Wiwynn)',
    },
    "Xscape Photonics": {
        "ticker": "비상장",
        "aliases": ["Xscape Photonics", "FalconX", "ChromX", "CombX"],
        "query": '"Xscape Photonics" (FalconX OR ChromX OR CombX OR photonic OR optical OR laser) (production OR shipment OR customer OR sampling OR qualification OR partnership OR capacity OR funding)',
    },
    "Astera Labs": {
        "ticker": "ALAB",
        "aliases": ["Astera Labs", "Astera"],
        "query": '"Astera Labs" (PCIe OR CXL OR Scorpio OR fabric OR interconnect OR retimer OR AI rack OR networking)',
    },
    "Meta Optical Demand": {
        "ticker": "META",
        "aliases": ["Meta Platforms", "Meta Engineering"],
        "queries": [
            '("Meta" OR "Facebook") ("800G" OR "1.6T" OR "optical transceiver") ("supplier" OR "contract" OR "purchase order" OR "qualification" OR "shipments")',
            '("Meta" OR "Facebook") ("NPO" OR "CPO" OR "near-packaged optics" OR "co-packaged optics") (deployment OR customer OR production OR qualification)',
            '("Meta" OR "Facebook") (Corning OR Lumentum OR Coherent OR Eoptolink OR Zhongji OR Dongshan) (optical OR fiber OR transceiver OR agreement)',
            'site:engineering.fb.com/2026/ (Meta OR IceCube OR Tahan) (800G OR 1.6T OR optical OR switch)',
        ],
    },
    "Corning": {
        "ticker": "GLW",
        "aliases": ["Corning"],
        "query": 'Corning (AI data center OR datacenter OR optical communications OR fiber OR fibre OR cable OR connector OR CPO OR "co-packaged optics" OR photonics OR "glass substrate" OR advanced packaging)',
    },
    "Apple Data Center Silicon Photonics": {
        "ticker": "AAPL",
        "aliases": ["Apple", "Apple Data Center SoC", "SiPh"],
        "queries": [
            '("Apple" OR "애플") ("silicon photonics" OR "optical I/O" OR "optical packaging" OR "optical chip") (hiring OR recruit OR "data center" OR contract OR production) when:14d',
            '("Apple" OR "애플") ("Samsung" OR "SK hynix" OR "삼성전자" OR "SK하이닉스") (CPO OR NPO OR photonics OR "optical chip" OR "광학 칩") when:14d',
        ],
    },
    "Samsung Electronics": {
        "ticker": "005930.KS",
        "aliases": ["Samsung Electronics", "Samsung Foundry"],
        "query": '"Samsung Foundry" ("silicon photonics" OR SiPh OR PIC OR "optical module" OR "optical engine" OR CPO OR NPO OR "photonics foundry" OR "design win" OR "mass production")',
    },
    "OCS Optical Circuit Switching": {
        "ticker": "OCS 광회로",
        "aliases": ["Optical Circuit Switching", "OCS", "Lumentum", "iPronics", "Lumotive", "nEye", "POLATIS", "HUBER+SUHNER"],
        "queries": [
            '("optical circuit switch" OR "optical circuit switching") (NVIDIA OR GPU OR hyperscaler) (deployed OR deployment OR purchase OR order OR contract OR customer OR shipment OR "production")',
            '("optical circuit switching" OR "OCS switch") (Lumentum OR "iPronics" OR "Lumotive" OR "nEye" OR "Polatis" OR "Google") (order OR qualification OR shipped OR deployment OR interop OR standard OR production)',
            '("OCP" OR "Open Compute Project") ("optical circuit switching" OR "OCS") ("specification" OR "interoperability" OR "standard" OR "approved" OR "adopted" OR "NVIDIA")',
        ],
    },
    "Huawei OPEN NPO": {
        "ticker": "NPO 표준",
        "aliases": ["Huawei", "OPEN NPO", "华为", "近封装光学"],
        "queries": [
            '("Huawei" OR "OPEN NPO") ("near-packaged optics" OR "NPO") (MSA OR standard OR interop OR specification OR customer OR order OR production OR shipment OR adoption)',
            '("华为" OR "OPEN NPO") ("近封装光学" OR "NPO") ("协议" OR "标准" OR "互操作" OR "认证" OR "量产" OR "订单" OR "交付" OR "客户")',
        ],
        "locales": [
            {"hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"},
            {"hl": "en-US", "gl": "US", "ceid": "US:en"},
        ],
    },
    "CPO Equipment Supply Chain": {
        "ticker": "장비 공급망",
        "aliases": [
            "Chieftek", "Chieftek Precision", "直得",
            "GMT Global", "GMT GLOBAL", "高明鐵",
            "TOYO Automation", "TOYO", "東佑達",
            "ficonTEC", "Suruga Seiki", "Allring Tech", "FitTech", "萬潤",
        ],
        "queries": [
            'CPO 設備 直得 高明鐵 東佑達',
            'CPO 設備 出貨 擴產',
            'CPO 光耦合 對位 設備 訂單 能見度',
            '矽光子 設備 直得 高明鐵 東佑達',
            '高明鐵 CPO 訂單 產能',
            '東佑達 CPO 訂單 驗證',
            '直得 CPO 對位 線性馬達',
            '萬潤 CPO 光耦合 設備',
            '"Chieftek" CPO alignment equipment',
            '"GMT Global" CPO optical coupling',
            '"TOYO Automation" CPO optical coupling',
            'ficonTEC CPO optical coupling alignment',
            '"Suruga Seiki" CPO optical coupling',
            '("FAU" OR "fiber array unit") ("ficonTEC" OR "Suruga" OR "TOYO" OR "GMT Global" OR "Allring" OR "FitTech") (order OR shipment OR production OR equipment OR "test time" OR throughput)',
        ],
        "locales": [
            {"hl": "zh-TW", "gl": "TW", "ceid": "TW:zh-Hant"},
            {"hl": "en-US", "gl": "US", "ceid": "US:en"},
        ],
    },
}

DISPLAY_NAMES_KO = {
    SPIL_CPO_COMPANY: "엔비디아·SPIL",
    SPACEX_OPTICS_COMPANY: "스페이스X",
    "Avicena": "아비세나",
    "SC26 NVIDIA Rubin & CPO": "SC26 엔비디아·Lambda",
    "SC26 AMD HPC": "SC26 AMD·HPE",
    "SC26 TOP500 HANGANG": "SC26 TOP500·한강",
    "NVIDIA": "엔비디아",
    "NVIDIA OOI & DWDM": "엔비디아 인터포저 광학·DWDM",
    "Broadcom": "브로드컴",
    "Arista Networks": "아리스타 네트웍스",
    "Marvell": "마벨",
    "Amphenol": "암페놀",
    "Ciena": "시에나",
    "Celestica": "셀레스티카",
    "3M Amazon Optical EBO": "3M·아마존 EBO 광연결",
    "Optical Fiber Spot & Preform": "광섬유·모재 공급·가격",
    "Taihan Fiberoptic America Deliveries": "대한광통신 미국향 864심 공급",
    "Lumentum": "루멘텀",
    "Lumentum Supply & Capacity": "루멘텀 AI 광부품 공급·증설",
    "Coherent": "코히런트",
    "US Optical Policy": "미국 광트랜시버 정책",
    "Credo": "크레도",
    "AXT": "AXT",
    "InP Supply Chain": "InP 기판 공급망",
    "GaAs Optical Supply Chain": "GaAs 광통신 기판 공급망",
    "Applied Optoelectronics": "어플라이드 옵토일렉트로닉스",
    "AAOI Taiwan Power-to-Production": "AAOI 대만 전력·증설",
    "Fabrinet": "파브리넷",
    "CPO Packaging & Test": "CPO 패키징·검사",
    "Opticore": "옵티코어",
    "OE Solutions": "오이솔루션",
    "Sungho Electronics / ADST": "성호전자·ADST",
    "POET Technologies": "POET Technologies",
    "TFLN Supply Chain": "TFLN 광변조기 공급망",
    "ELS Connector Supply Chain": "ELSFP 블라인드메이트 연결부품",
    "Volantis": "볼란티스",
    "Lightmatter": "라이트매터",
    "Ayar Labs": "아야르 랩스",
    "Xscape Photonics": "엑스케이프 포토닉스",
    "Astera Labs": "아스테라 랩스",
    "Corning": "코닝",
    "Meta Optical Demand": "메타 광모듈·공급망",
    "Apple Data Center Silicon Photonics": "애플 데이터센터 실리콘 포토닉스",
    "Samsung Electronics": "삼성전자",
    "CPO Equipment Supply Chain": "CPO 장비 공급망",
    "OCS Optical Circuit Switching": "광회로 스위칭(OCS)",
    "Huawei OPEN NPO": "화웨이 OPEN NPO",
}

TRUSTED_SOURCES = {
    "Reuters", "Bloomberg", "Financial Times", "The Wall Street Journal", "CNBC",
    "3M", "3M News Center", "3M Investor Relations", "Amazon", "Amazon News",
    "Microsoft", "Microsoft Source", "대한광통신", "TAIHAN FIBEROPTICS",
    "TFO America", "데이터투자", "데이터투자(DataToozA)", "뉴시스", "Newsis",
    "DigiTimes", "DIGITIMES", "Investing.com", "Barron's", "MarketWatch",
    "NVIDIA Blog", "NVIDIA Newsroom", "NVIDIA Research", "Optica Publishing Group",
    "Optica", "IEEE Photonics Society", "Broadcom", "Arista Networks", "Marvell",
    "Amphenol", "Amphenol Corporation", "Ciena", "Ciena Corporation", "Celestica",
    "Lumentum", "Coherent", "Credo", "Credo Technology Group Holding Ltd",
    "Business Wire", "AXT", "WIN Semiconductors", "VPEC", "Applied Optoelectronics",
    "Fabrinet", "TSMC", "TrendForce", "FUNDA", "FundaAI",
    "Opticore", "옵티코어", "OE Solutions", "오이솔루션",
    "Sungho Electronics", "성호전자", "ADST", "에이디에스테크",
    "POET Technologies", "POET", "Sivers Semiconductors",
    "HyperLight", "AFR Milan", "Advanced Fiber Resources",
    "SENKO", "TE Connectivity", "Molex", "Furukawa Electric",
    "Volantis", "Lightmatter", "Ayar Labs", "Xscape Photonics",
    "KIND", "KRX", "한국거래소",
    "연합뉴스", "전자신문", "ETNews", "Federal Communications Commission", "FCC",
    "U.S. Senate", "Congress.gov", "Astera Labs", "Corning",
    "TrendForce", "MoneyDJ", "Economic Daily News", "UDN", "經濟日報",
    "GMT GLOBAL INC.", "TOYO Automation", "Chieftek Precision",
    "Open Compute Project", "OCP", "iPronics", "Lumotive", "nEye",
    "HUBER+SUHNER", "POLATIS", "Huawei", "华为", "Huawei Cloud", "华为云",
    "Open AI Infra", "Open AI Infra Community",
    "Engineering at Meta", "Meta Platforms", "Meta Data Centers",
    "Leadray Energy", "賀喜能源", "Bloom Energy", "TechNews", "科技新報",
    "The Japan Times", "財聯社", "财联社", "格隆汇",
    "時報資訊", "時報", "工商時報", "Reccessary", "富聯網",
}

HIGH_SIGNAL_PATTERNS = [
    r"\b3\.2\s*[Tt]\b", r"\b1\.6\s*[Tt]\b", r"\b800\s*[Gg]\b",
    r"co[- ]?packaged optics?", r"\bCPO\b", r"silicon photonics?",
    r"mass production", r"volume production", r"volume shipment", r"shipments?",
    r"customer qualification", r"customer certification", r"qualified", r"certified",
    r"adopt(?:ed|ion)?", r"deploy(?:ed|ment)?", r"production ramp", r"ramp(?:ing)?",
    r"backlog", r"bookings?", r"orders?", r"guidance", r"revenue",
    r"capacity expansion", r"expand(?:ing|s|ed)? capacity", r"new factory", r"new plant",
    r"shortage", r"constraint", r"bottleneck", r"supply tight", r"pricing", r"price increase",
    r"copper", r"optical", r"fiber", r"fibre", r"transceiver", r"laser",
    r"\bELS\b", r"\bELSFP\b", r"external laser source", r"external light source",
    r"high[- ]power CW", r"ultra[- ]high[- ]power", r"\bUHP\b",
    r"TFLN", r"thin[- ]film lithium niobate", r"thin film lithium niobate",
    r"blind[- ]mate", r"insertion loss", r"hot[- ]swap", r"field[- ]replaceable",
    r"200G/lane", r"400G/lane", r"direct attach copper", r"\bDAC\b", r"\bACC\b", r"co[- ]packaged copper",
    r"reliability", r"lifetime", r"thermal", r"laser failure",
    r"data movement", r"interconnect", r"fabric", r"retimer", r"PCIe", r"CXL",
    r"photonic memory", r"optical memory", r"memory wall", r"memory pooling",
    r"photonic AI", r"photonic inference", r"AI inference system",
    r"compute[- ]to[- ]memory", r"optical fabric", r"micro[- ]?VCSEL", r"VCSEL",
    r"tokens? per second", r"tok/s", r"20\s*trillion", r"10\s*trillion",
    r"240\s*TB/s", r"10\s*TB", r"1\s*pJ/bit", r"220\s*memory chips",
    r"integrated inference engines?", r"customer sampling", r"silicon validation", r"tape[- ]?out", r"benchmark",
    r"PhotonLink", r"integrated optics?", r"complete optical solutions?", r"end[- ]to[- ]end",
    r"vertical integration", r"one[- ]stop", r"\bNPO\b", r"chip[- ]to[- ]chip",
    r"customer engagements?", r"long[- ]term agreements?", r"anchor customers?",
    r"content opportunity", r"content per", r"100\s*Tbps", r"specialty fibers?",
    r"polarization[- ]maintaining", r"mode[- ]matching", r"multicore fibers?",
    r"\bInP\b", r"indium phosphide", r"InP substrate", r"export licen[cs]e",
    r"\bGaAs\b", r"gallium arsenide", r"砷化鎵",
    r"6[- ]inch InP", r"capacity reservation", r"prepayment", r"deposit",
    r"long[- ]term supply", r"crystal growth", r"pilot production",
    r"yield", r"test throughput", r"burn[- ]?in", r"standardization", r"reliability framework", r"wafer substrate",
    r"\bSiPh\b", r"photonics foundry", r"design win",
    r"\bFCC\b", r"Federal Communications Commission", r"Covered List",
    r"equipment authorization", r"Chinese[- ]made", r"China[- ]based",
    r"domestic content", r"domestic end product", r"Buy American",
    r"\b65\s*%\b", r"\b75\s*%\b", r"exempt(?:ion|ions)?", r"restrictions?",
    r"national security systems?", r"Inn[o]?light", r"Eoptolink",
    r"광트랜시버", r"광통신", r"AI 데이터센터", r"ELSFP", r"EML",
    r"공급계약", r"수주", r"검수", r"납품", r"계약기간", r"샘플", r"samples?", r"sampling", r"양산", r"출하",
    r"optical coupling", r"active alignment", r"alignment modules?", r"aligners?",
    r"COUPE", r"advanced packaging", r"optical engine yield", r"electro[- ]optical test",
    r"testing throughput", r"burn[- ]?in", r"high[- ]power module sockets?", r"fiber attach",
    r"package substrate", r"packaging substrate", r"packaged substrate", r"substrate[- ]level multi[- ]chip",
    r"glass substrate", r"glass interposer", r"ABF substrate", r"organic substrate", r"interposer",
    r"warpage", r"coefficient of thermal expansion", r"\bCTE\b", r"low[- ]loss", r"low\s*D[fk]",
    r"motion platforms?", r"linear motors?", r"6[- ]axis", r"nanometer", r"50\s*nm",
    r"\bFAU\b", r"\bOSAT\b", r"order visibility", r"delivery visibility",
    r"production capacity", r"\bCAPA\b", r"new lines?", r"assembly lines?",
    r"factory expansion", r"capacity doubles?", r"utilization", r"qualification",
    r"optical circuit switch(?:ing)?", r"\bOCS\b",
    r"\bOPEN NPO\b", r"near[- ]packaged optics", r"近封装光学", r"光电路交换",
    r"validation", r"verification", r"ahead[- ]of[- ]time orders?",
]

ACTION_PATTERNS = [
    r"mass production", r"volume production", r"shipment", r"customer", r"qualified",
    r"certified", r"adopt", r"deploy", r"ramp", r"backlog", r"booking", r"order",
    r"guidance", r"revenue", r"capacity", r"factory", r"plant", r"shortage",
    r"constraint", r"bottleneck", r"price", r"pricing", r"launch", r"introduc",
    r"engagement", r"agreement", r"anchor customer", r"content opportunity",
    r"integrated optics", r"vertical integration", r"one[- ]stop", r"chip[- ]to[- ]chip",
    r"specialty fiber", r"silicon photonics", r"photonics foundry", r"design win",
    r"optical coupling", r"alignment", r"aligner", r"motion platform", r"linear motor",
    r"FAU", r"OSAT", r"order visibility", r"delivery visibility", r"new line",
    r"assembly line", r"factory expansion", r"capacity", r"CAPA", r"utilization",
    r"qualification", r"validation", r"verification", r"sampling", r"sample",
    r"silicon", r"tape[- ]?out", r"benchmark", r"commercialization", r"delivery",
    r"\bfunding\b|\bfinancing\b|\bseries\s+[abc]\b|\bstrategic investment\b|\braises?\s+(?:(?:US)?\$|[€£]|\d|funding\b|capital\b|series\s+[abc]\b|(?:an?\s+)?(?:new\s+)?funding\s+round\b)",
    r"reliability", r"lifetime", r"MTBF", r"failure rate", r"thermal",
    r"blind[- ]mate", r"insertion loss", r"hot[- ]swap", r"field[- ]replaceable",
    r"OIF[- ]ELSFP", r"reach", r"meter", r"metre",
    r"final rule", r"proposed rule", r"rulemaking", r"adopt(?:s|ed)?", r"effective",
    r"restrict(?:s|ed|ion|ions)?", r"ban(?:s|ned)?", r"prohibit(?:s|ed|ion)?",
    r"introduc(?:es|ed)? bill", r"legislation", r"covered list", r"equipment authorization",
    r"domestic content", r"domestic end product", r"buy american", r"exempt(?:ion|ions)?",
    r"export licen[cs]e", r"capacity reservation", r"prepayment", r"deposit",
    r"long[- ]term supply", r"crystal growth", r"pilot production",
    r"공급계약", r"단일판매", r"수주", r"발주서", r"검수", r"납품", r"계약기간",
    r"정정", r"샘플", r"samples?", r"sampling", r"고객.{0,12}(검증|평가|인증)", r"양산", r"출하", r"생산능력", r"증설",
    r"訂單", r"能見度", r"出貨", r"量產", r"擴產", r"產能", r"產能利用率",
    r"驗證", r"認證", r"導入", r"光耦合", r"對位", r"線性馬達", r"六軸",
    r"interoperability", r"ratif(?:ied|ication)", r"specification",
    r"互操作", r"协议", r"标准", r"量产", r"交付", r"客户",
]

NOISE_PATTERNS = [
    # Multi-topic weekly newsletters are not verified new CPO milestones.
    r"^weekly\s*[|:]\s*.*?,.*?,",
    r"stock price", r"price target", r"analyst rating", r"upgrade[s]? .* stock",
    r"downgrade[s]? .* stock", r"options activity", r"insider sells?", r"dividend",
    r"investment story", r"investment case", r"why .* stock", r"simply wall st",
    r"futu niu niu", r"stockstory", r"seeking alpha quant",
    # Market-price/reaction stories are not structural AI-optics events.
    r"\bshares?\b.{0,60}\b(?:rise|rises|jump|jumps|gain|gains|surge|surges|rally|rallies|fall|falls|down|up)\b", r"\bstock\b.{0,40}\b(rise|rises|jump|jumps|gain|gains|surge|surges|rally|rallies)",
    r"\b(boost|boosts|lift|lifts|send|sends|drive|drives)\b.{0,60}\bshares?\b",
    r"kucoin", r"marsbit", r"huoxing", r"hyperliquid", r"altcoins?",
    r"관련주", r"테마주", r"주가.{0,30}(급등|상승|강세)", r"(급등|상한가).{0,30}주가",
]

SOURCE_PRIORITY = {
    "Coherent": 100, "Credo": 100, "Credo Technology": 100,
    "Business Wire": 88, "NVIDIA Blog": 100, "NVIDIA Newsroom": 100,
    "SPIL": 100, "Siliconware Precision Industries": 100,
    "NVIDIA Research": 100, "Optica Publishing Group": 100, "Optica": 100,
    "IEEE Photonics Society": 100,
    "Broadcom": 100, "Arista Networks": 100, "Marvell": 100,
    "Amphenol": 100, "Ciena": 100, "Celestica": 100,
    "Lumentum": 100, "AXT": 100, "Applied Optoelectronics": 100,
    "Fabrinet": 100, "TSMC": 100, "AMD": 100, "AMD Newsroom": 100,
    "Lambda": 100, "Lambda AI": 100, "TOP500": 100, "KISTI": 100,
    "HPE": 100, "Oak Ridge National Laboratory": 100, "ORNL": 100,
    "Volantis": 100, "Lightmatter": 100, "Ayar Labs": 100, "Xscape Photonics": 100,
    "Avicena": 100, "SpaceX Careers": 100,
    "Sungho Electronics": 100, "성호전자": 100, "ADST": 100, "에이디에스테크": 100,
    "POET Technologies": 100, "POET": 100, "Sivers Semiconductors": 100,
    "HyperLight": 100, "AFR Milan": 100, "Advanced Fiber Resources": 100,
    "SENKO": 100, "TE Connectivity": 100, "Molex": 100, "Furukawa Electric": 100,
    "Opticore": 100, "옵티코어": 100, "OE Solutions": 100, "오이솔루션": 100,
    "KIND": 100, "KRX": 100, "한국거래소": 100, "연합뉴스": 90, "전자신문": 85, "ETNews": 85,
    "Federal Communications Commission": 100, "FCC": 100,
    "Engineering at Meta": 100, "Meta Platforms": 100, "Meta Data Centers": 100,
    "U.S. Senate": 100, "Congress.gov": 100, "Astera Labs": 100, "Corning": 100,
    "Apple Jobs": 100, "Apple Careers": 100, "Apple Newsroom": 100,
    "Samsung Electronics": 100, "Samsung Global Newsroom": 100,
    "Reuters": 95, "Bloomberg": 94, "Financial Times": 93,
    "The Wall Street Journal": 93, "CNBC": 88, "DigiTimes": 85, "DIGITIMES": 85,
    "GlobeNewswire": 84, "PR Newswire": 82,
    "3M": 100, "3M News Center": 100, "3M Investor Relations": 100,
    "Amazon": 100, "Microsoft Source": 100, "대한광통신": 100,
    "TAIHAN FIBEROPTICS": 100, "TFO America": 100,
    "데이터투자": 80, "뉴시스": 85, "Newsis": 85,
    "TrendForce": 92, "FUNDA": 74, "FundaAI": 74, "GMT GLOBAL INC.": 100, "TOYO Automation": 100,
    "Open Compute Project": 100, "OCP": 100, "iPronics": 100,
    "Lumotive": 100, "nEye": 100, "POLATIS": 100, "HUBER+SUHNER": 100,
    "Huawei": 100, "华为": 100, "Huawei Cloud": 100, "华为云": 100,
    "Huawei Computing": 100, "Open AI Infra": 100,
    "Bloom Energy": 100, "Applied Optoelectronics": 100,
    "Leadray Energy": 100, "賀喜能源": 100, "TechNews": 82,
    "科技新報": 82, "時報資訊": 80, "時報": 80,
    "工商時報": 80, "富聯網": 78, "Reccessary": 74,
    "The Japan Times": 84, "財聯社": 82, "财联社": 82, "格隆汇": 76,
    "Chieftek Precision": 100, "Economic Daily News": 82, "UDN": 82,
    "經濟日報": 82, "MoneyDJ": 78,
    "HPCwire": 70, "Compound Semiconductor": 70, "Investing.com": 65,
}

STORY_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "how", "in", "into", "is", "it", "its", "of", "on", "or", "the", "to",
    "with", "will", "new", "next", "generation", "corp", "corporation",
    "launch", "launches", "launched", "unveil", "unveils", "unveiled",
    "platform", "supports", "support", "enable", "enables", "enabling",
}


def fetch(url: str, timeout: int = 20) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 khs-watch/1.0",
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
        except urllib.error.URLError as exc:
            last_error = exc
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
    assert last_error is not None
    raise last_error


def parse_date(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except Exception:
        return None


def normalize_text(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"\s+", " ", value).strip()
    return value


def event_key(company: str, title: str, source: str) -> str:
    normalized = f"{company}|{title.lower()}|{source.lower()}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def story_tokens(title: str) -> set[str]:
    value = html.unescape(title or "").lower()
    value = re.sub(r"\s+-\s+[^-]{2,80}$", " ", value)
    value = re.sub(r"[^a-z0-9.\uac00-\ud7a3\u4e00-\u9fff]+", " ", value)
    tokens = {
        token for token in value.split()
        if len(token) >= 3 and token not in STORY_STOPWORDS
    }
    return tokens


def _money_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for amount, unit in re.findall(
        r"\$?\s*(\d+(?:\.\d+)?)\s*(million|billion|mn|bn|m|b)\b",
        text or "",
        flags=re.I,
    ):
        normalized = amount.rstrip("0").rstrip(".") if "." in amount else amount
        suffix = "b" if unit.lower() in {"billion", "bn", "b"} else "m"
        token = f"{normalized}{suffix}"
        if token not in tokens:
            tokens.append(token)
    return tokens


VOLANTIS_VERIFIED_BASELINE = {
    "as_of": "2026-10-04",
    "series_a_usd_m": 88.0,
    "total_raised_usd_m": 97.0,
    "first_customer_delivery_year": 2027,
    "optical_reach_mm_min": 200.0,
    "memory_chiplets_min": 220,
    "bandwidth_tb_s_company": 240.0,
    "memory_tb_company": 10.0,
    "energy_pj_per_bit_lt": 1.0,
    "latency_ns_lt": 5.0,
    "ber_lt": 1e-12,
    "external_laser_required": False,
    "laser_architecture": "integrated micro-VCSEL",
    "silicon_photonics_current_architecture_confirmed": False,
    "company_site_model_target_gt_trillion": 10.0,
    "press_release_model_target_gt_trillion": 20.0,
    "model_target_public_material_discrepancy": True,
    "sources": [
        "https://volantissemi.ai/news-insights/our-88m-series-a-demolishing-the-memory-wall-with-photonics-post",
        "https://volantissemi.ai/technology",
        "https://volantissemi.ai/",
        "https://www.prnewswire.com/news-releases/volantis-raises-88m-series-a-to-demolish-the-ai-memory-wall-with-photonics-302895940.html",
    ],
}

KNOWN_PHOTONIC_BASELINE_KEYS = {
    "volantis|funding|series-a",
    "lightmatter|passage|sampling|1.6tbps-per-fiber",
    "lightmatter|nvlink-fusion|ecosystem",
    "ayar|funding|2026-primary-650m",
    "ayar|wiwynn|strategic-investment",
    "ayar|nvlink-fusion|ecosystem",
    "marvell|celestial|acquisition-complete",
    "marvell|celestial|revenue-guidance|v1",
}



def credo_milestone(title: str) -> tuple[str, str, str] | None:
    """Distinguish Credo sales, guidance, standards, demos and actual shipments.
    Return only a traceable commercial/technical stage, not stock commentary.
    """
    text = html.unescape(title or "")
    low = text.lower()
    if not re.search(r"\bcredo\b|zeroflap|dustphotonics|omniconnect", text, re.I):
        return None
    if re.search(r"stock price|price target|analyst|ratings?|shares (?:jump|fall|rise)|"
                 r"share price|stock surge|upgrade[s]? (?:shares|stock)|downgrade[s]? (?:shares|stock)",
                 text, re.I):
        return None
    if not re.search(r"optics?|npo|cpo|srmo|zero.?flap|alc|light cable|"
                     r"photonic|interconnect|weaver|omniconnect", text, re.I):
        return None

    real_ship = bool(re.search(
        r"begins? (?:volume |mass )?(?:production|shipment|shipping)|"
        r"started? (?:volume |mass )?(?:production|shipment|shipping)|"
        r"has (?:begun|started) (?:mass |volume )?(?:production|shipments?)|"
        r"enters? (?:volume |mass )?production|"
        r"first (?:commercial )?customer delivery|"
        r"now shipping|volume shipments? (?:begin|start)",
        text, re.I,
    )) and not bool(re.search(
        r"plans? to|expects? to|targets? to|aims? to|will begin|"
        r"to begin|to start|expected in|scheduled for|2027 launch planned|2028 launch planned",
        text, re.I,
    ))
    orders = bool(re.search(
        r"signed (?:a )?(?:binding )?(?:supply |purchase )?(?:contract|agreement)|"
        r"confirmed (?:customer )?(?:purchase|order)|purchase orders?|"
        r"customer (?:orders?|qualification|certification)|"
        r"production design win|selected by (?:a )?(?:major )?customer",
        text, re.I,
    )) and not bool(re.search(
        r"plans? to|expects? to|targets? to|aims? to|will qualify|"
        r"scheduled to|expected to|proposed customer qualification",
        text, re.I,
    ))
    if re.search(r"\bSRMO\b|short[- ]reach micro[- ]emitter", text, re.I):
        if re.search(r"(?:OCP|open compute).{0,90}(?:approved|ratified|adopted)"
                     r"|(?:approved|ratified|adopted).{0,90}(?:OCP|specification)", text, re.I) \
                and not re.search(r"target|aim|expected|planned|2027 approval goal", text, re.I):
            return ("크레도 SRMO 표준 최종 승인", "공식 규격 승인·상호운용성 검증", "credo|srmo|approved")
        if re.search(r"launch|forms?|establish|workstream|standardization", text, re.I):
            return ("크레도 SRMO 표준화 협력", "OCP 실무협의체·2027 승인 목표(계약 아님)",
                    "credo|srmo|workstream-launch-2026-10")
        return None

    if re.search(r"\bNPO\b|near[- ]packag(?:e|ed) optics?|6\.4\s*T", text, re.I):
        if real_ship:
            return ("크레도 6.4T NPO 실제 양산·출하", "제품 실제 양산·상업 출하 확인",
                    "credo|npo|shipment|" + ("6.4t" if re.search(r"6\.4\s*t", low) else "general"))
        if orders:
            return ("크레도 NPO 고객 인증·수주", "고객 주문·양산설계 승인 별도 검증",
                    "credo|npo|customer|" + ("6.4t" if re.search(r"6\.4\s*t", low) else "general"))
        if re.search(r"FY28|fiscal (?:year )?2028|2028|roadmap|target|planned|"
                     r"expected|concept|showcase|demonstrat", text, re.I):
            return ("크레도 6.4T NPO 상용화 전망", "2028 회계연도 전망·실제 양산 미확정",
                    "credo|npo|fy28-plan")
        return None

    if re.search(r"optical (?:business )?revenue|optics? (?:revenue|guidance)", text, re.I) \
            and re.search(r"FY27|fiscal (?:year )?2027|2027", text, re.I):
        amount = re.search(
            r"(?:\$|USD\s*)(\d+(?:\.\d+)?)\s*(million|billion|m|bn)\b|"
            r"(\d+(?:\.\d+)?)\s*억\s*달러",
            text, re.I,
        )
        target_m = None
        if amount:
            if amount.group(3):
                target_m = round(float(amount.group(3)) * 100)
            else:
                multiplier = 1000 if amount.group(2).lower() in {"billion", "bn"} else 1
                target_m = round(float(amount.group(1)) * multiplier)
        is_revision = bool(re.search(
            r"raises?|upgrades?|lowers?|cuts?|revises?|increases?|decreases?",
            text, re.I,
        ))
        if is_revision and target_m is not None:
            direction = "up" if re.search(r"raises?|upgrades?|increases?", text, re.I) else "down"
            return ("크레도 광학사업 가이던스 변경", "목표 변경·실제 매출은 실적공시 확인",
                    f"credo|optics|fy27-guidance-revised|{direction}|{target_m}m")
        if target_m == 600:
            return ("크레도 2027 광학매출 목표", "6억 달러 초과 목표·실현 미확정",
                    "credo|optics|fy27-600m-guidance")
        return None

    if re.search(r"\bALC\b|active light cable|zero.?flap active light", text, re.I):
        if real_ship:
            return ("크레도 1.6T 광케이블 실제 출하", "고객별 양산 출하 확인",
                    "credo|alc|commercial-shipment")
        if orders:
            return ("크레도 광케이블 고객 주문·인증", "계약·고객평가·실제 매출 분리",
                    "credo|alc|customer-qualification")
        if re.search(r"2027|2026|launch|unveil|introduc|showcase", text, re.I):
            return ("크레도 1.6T 광케이블 출시계획", "2027 출하 목표·현시점 양산 미확정",
                    "credo|alc|2027-shipping-announcement")
        return None

    if re.search(r"OmniConnect|Weaver", text, re.I):
        if real_ship or orders:
            return ("크레도 메모리 연결 상용화", "AMD 시연에서 고객 주문·양산으로 전환",
                    "credo|amd|weaver-commercial")
        if re.search(r"AMD|Versal|demonstrat|showcase", text, re.I):
            return ("크레도-AMD 메모리 연결 시연", "프로토타입·실제 매출 없음",
                    "credo|amd|weaver-demo-2026-10")

    if re.search(r"zero.?flap|optical transceiver|optical DSP", text, re.I):
        if real_ship:
            return ("크레도 광트랜시버 양산·출하", "제품별 양산·고객 검수·매출 확인",
                    "credo|zeroflap|shipment")
        if orders:
            return ("크레도 광트랜시버 고객 채택", "고객 계약·샘플·시제품 구분",
                    "credo|zeroflap|orders")
    return None

def preserve_delivery_metadata(previous: dict, pending: dict) -> dict:
    # Silent checks must not erase proof of the most recent confirmed Telegram send.
    for key in ("last_successful_delivery_kst", "telegram_message_ids", "bot_username",
                "telegram_chat_identity_verified"):
        if previous.get(key) is not None:
            pending[key] = previous[key]
    return pending


def is_nvidia_ooi_dwdm_topic(title: str) -> bool:
    """Identify optical R&D without conflating all CPO/NVLink products with OOI."""
    text = html.unescape(title or "")
    subject = bool(re.search(r"\bNVIDIA\b|\bNedovic\b|\b輝達\b|\b英偉達\b", text, re.I))
    ooi = bool(re.search(
        r"\bOOI\b|optics[- ]on[- ](?:the[- ])?interposer|"
        r"(?:optical engines?|optics).{0,45}(?:silicon )?interposer|"
        r"(?:silicon )?interposer.{0,45}(?:optical engines?|optics)",
        text, re.I,
    ))
    dwdm = bool(re.search(
        r"\bDWDM\b|dense wavelength[- ]division multiplexing|"
        r"256\s*Gb/?s.{0,25}(?:optical|fiber|fibre)",
        text, re.I,
    ))
    return subject and (ooi or dwdm)


def ooi_dwdm_milestone(title: str) -> tuple[str, str, str] | None:
    """Return a step, label and *semantic* key, never infer OOI revenue from CPO."""
    text = html.unescape(title or "")
    if not is_nvidia_ooi_dwdm_topic(text) or is_noise(text):
        return None
    actual = bool(re.search(
        r"has (?:started|integrated|qualified|shipped|begun)|"
        r"(?:begins|started|achieved|demonstrated|demonstrates|validated|"
        r"passed|shipped|entered|delivered|secured|confirmed|signed|qualified|"
        r"announces successful|reports measured|commercial production|"
        r"量产|出货|驗證通過|认证通过)",
        text, re.I,
    ))
    prospective = bool(re.search(
        r"\b(?:could|might|may|potential|proposal|proposed|envisioned|"
        r"planned|plans?|planning|expects?|expected|aims?|targets?|"
        r"explores?|evaluates?|reportedly|rumou?r|future products?)\b|"
        r"\b2028 roadmap\b|將於|计划|预计|有望|規劃",
        text, re.I,
    ))
    if prospective and not actual:
        # Includes potential Feynman adoption; product designation ≠ volume win.
        return None

    ooi = bool(re.search(
        r"\bOOI\b|optics[- ]on[- ](?:the[- ])?interposer|"
        r"(?:optical engines?|optics).{0,45}interposer|"
        r"interposer.{0,45}(?:optical engines?|optics)",
        text, re.I,
    ))
    if ooi and not prospective:
        if re.search(
            r"(?:begins|starts|has begun|entered|has started).{0,45}"
            r"(?:mass|volume|commercial) production|"
            r"(?:has shipped|ships|shipped|delivered).{0,40}(?:OOI|interposer optical|optical interposer)",
            text, re.I,
        ):
            return ("OOI 실제 양산·출하", "검증된 제품 출하·생산", "nvidia|ooi|commercial-production")
        if re.search(
            r"(?:customer|hyperscaler|foundry|packaging partner).{0,60}"
            r"(?:qualified|certified|approved|accepted|validated|signed|contract|purchase order)|"
            r"(?:qualified|certified|approved|accepted|validated|signed).{0,45}"
            r"(?:customer|hyperscaler|foundry|packaging partner)",
            text, re.I,
        ):
            return ("OOI 고객·파운드리 검증", "고객·공정 승인 확인", "nvidia|ooi|customer-qualification")
        if re.search(
            r"(?:has integrated|successfully integrated|completes integration|"
            r"integrates OOI).{0,80}(?:GPU|HBM|Feynman|compute package|NVLink)|"
            r"(?:GPU|HBM|Feynman|NVLink).{0,80}"
            r"(?:successfully integrates|integrates OOI|integration completed)",
            text, re.I,
        ):
            return ("OOI 연산칩 패키지 실제 통합", "시제품 설계 검증", "nvidia|ooi|compute-package-integration")
        measured = bool(re.search(
            r"(?:yield|warpage|thermal cycling|burn[- ]?in|reliability|"
            r"insertion loss|coupling loss).{0,50}"
            r"\d+(?:\.\d+)?\s*(?:%|nm|dB|hours?|°C|degrees?)|"
            r"(?:passed|completed).{0,35}(?:reliability|thermal cycling|burn[- ]?in)",
            text, re.I,
        ))
        if measured and actual:
            # Preserve measured milestone identity; a new numerical metric is not
            # the same event as the prior 2023 feasibility simulation.
            return (
                "OOI 광패키징 수율·고온 신뢰성",
                "정량 검증·신뢰성 성과",
                "nvidia|ooi|reliability|" + key_for(normalize_text(text.lower())),
            )

    speed = re.search(r"(?<!\d)(\d{3,4})(?:\s*)(?:Gb/s|Gbps|Gbit/s)\b", text, re.I)
    speed_gbps = int(speed.group(1)) if speed else None
    if speed_gbps and speed_gbps > 256 and re.search(r"\bDWDM\b|wavelength[- ]division", text, re.I):
        if actual and re.search(r"demonstrat|achiev|measur|test(?:ed|s)?|validat|verified", text, re.I):
            return (
                "DWDM 측정 성능 향상",
                "256Gb/s 초과 실측·연구 단계",
                f"nvidia|dwdm|measured|{speed_gbps}gbps",
            )

    # Historical 2023 motivation and pre-existing 2026 OFC/ISSCC 8×32 demonstration
    # are reference context, not a newly qualified NVLink-CPO part.
    if re.search(r"\bDWDM\b|wavelength[- ]division", text, re.I):
        if re.search(r"256\s*(?:Gb/s|Gbps)|32\s*(?:Gb/s|Gbps)|8[- ]?wavelength", text, re.I):
            return ("DWDM 256Gb/s 기존 연구", "시연·양산 미확인",
                    "nvidia|dwdm|256gbps-8x32-2026-ofc")
    if ooi and re.search(r"prototype|research|present|demo|showcase|reveal|unveil|"
                         r"interposer|concept|SEMICON|development", text, re.I):
        return ("OOI 2026년 시제품 기존 발표", "연구·양산 미확인",
                "nvidia|ooi|semicon-west-prototype-2026-10-13")
    return None


def official_ooi_source(item: dict) -> bool:
    """A trusted media name or Google News label alone is not technical proof."""
    if item.get("company") != OOI_COMPANY:
        return True
    name = normalize_text(item.get("source") or "").lower()
    host = (urllib.parse.urlparse(item.get("source_url") or "").hostname or "").lower()
    qualified = {
        "nvidia.com", "research.nvidia.com", "blogs.nvidia.com",
        "nvidianews.nvidia.com", "investor.nvidia.com",
        "opg.optica.org", "optica.org", "ieee.org", "semiconwest2026.eventscribe.net",
        "tsmc.com",
    }
    official = any(host == x or host.endswith("." + x) for x in qualified)
    named = bool(re.search(
        r"nvidia|optica|ieee|optical fiber communication|semicon west|tsmc",
        name, re.I,
    ))
    return official and named




def sc26_milestone(company: str, title: str) -> tuple[str, str, str] | None:
    """SC26 conference lanes: distinguish roadmap, operating deployment and TOP500 rank."""
    if company not in SC26_COMPANIES:
        return None
    raw = html.unescape(title or "")
    t = raw.lower()
    if is_noise(t):
        return None
    if company == SC26_NVIDIA:
        if "lambda" in t and re.search(r"\bnvidia\b|\bblackwell\b", t, re.I) and re.search(r"\bcpo\b|co[- ]packaged optics?|photonics", t, re.I):
            if re.search(r"second (?:site|deployment|cluster)|additional (?:site|deployment|cluster)|"
                         r"expands? (?:its |the )?(?:deployment|cluster)|new site|new order|new contract", t, re.I):
                amount = re.search(r"\d[\d,]*(?:\+)?\s*(?:gpus?|mw|sites?|clusters?)", t, re.I)
                suffix = re.sub(r"[^a-z0-9]+", "-", amount.group(0).lower()).strip("-") if amount else hashlib.sha256(t.encode()).hexdigest()[:12]
                return ("Lambda CPO 후속 확장·계약", "추가 현장·물량 보도(첫 도입과 별도 확인)", f"sc26|lambda|cpo|expansion|{suffix}")
            return ("Lambda CPO 실제 가동", "2026-11-16 발표: Blackwell Ultra 1만 개 이상 연결·운영(차세대 COUPE 양산과 별개)",
                    "sc26|lambda|cpo|first-deployment-2026-11-16")
        if re.search(r"rubin[\s-]*hpc|50,?000\s+(?:cuda\s+)?cores?", t, re.I) and "nvidia" in t:
            if re.search(r"begins? shipping|first commercial shipment|mass production begins|"
                         r"customer order|purchase order|first deployed|actually deployed|delivered to", t, re.I):
                stage = "실제 고객 출하·발주 주장(공식 계약·검수 확인 필요)"
                key = "sc26|nvidia|rubin-hpc|customer-or-shipment|" + hashlib.sha256(t.encode()).hexdigest()[:12]
                return ("Rubin HPC 고객·양산", stage, key)
            return ("Rubin HPC 신제품 발표", "CUDA 코어 5만 개 이상 제품 공개·고객 양산 및 매출 미확정",
                    "sc26|nvidia|rubin-hpc|announced-2026-11-16")
        return None
    if company == SC26_AMD:
        if "amd" not in t and "oak ridge" not in t:
            return None
        # Lux currently runs MI355X; a headline casually attaching MI430X
        # to Lux is not evidence of a real customer installation or upgrade.
        if re.search(r"\blux\b", t, re.I) and re.search(r"\bmi430x\b", t, re.I) and not re.search(r"upgrad|replac|retrofit|new procurement", t, re.I):
            return None
        if re.search(r"\blux\b", t, re.I) and re.search(r"supercomputer|ai factory|ornl|oak ridge|hpe|top500", t, re.I):
            if re.search(r"new contract|additional (?:cluster|capacity|gpus?)|capacity expanded|"
                         r"new procurement|upgraded to", t, re.I):
                return ("Lux 슈퍼컴 추가 발주", "기존 실사용 발표와 별도의 신규 조달 주장",
                        "sc26|amd|lux|new-contract|" + hashlib.sha256(t.encode()).hexdigest()[:12])
            return ("Lux 실제 연구자 가동", "미 에너지부 연구자용 실제 운용·MI355X 적용(MI430X가 아님)",
                    "sc26|amd|lux|open-2026-11-16")
        if re.search(r"\bmi430x\b", t, re.I):
            if re.search(r"begins? (?:commercial )?shipments?|actually shipped|volume production|"
                         r"first customer delivery|new supply agreement|purchase order", t, re.I):
                return ("MI430X 고객·양산", "고객 인도·실제 생산 주장(회사의 목표 사양과 구분)",
                        "sc26|amd|mi430x|commercial|" + hashlib.sha256(t.encode()).hexdigest()[:12])
            return ("MI430X 로드맵·성능", "차세대 FP64 과학연산 제품·공개된 성능 전망은 실측 양산과 구분",
                    "sc26|amd|mi430x|roadmap-2026-11-12")
        if re.search(r"venice[- ]?x", t, re.I):
            if re.search(r"now available|begins? shipping|first customer delivery|commercial launch", t, re.I):
                return ("Venice-X 상용 출시", "출시·실제 고객 인도 주장(원문 검증 필요)",
                        "sc26|amd|venice-x|commercial|" + hashlib.sha256(t.encode()).hexdigest()[:12])
            return ("Venice-X CPU 로드맵", "L3 캐시 확대 로드맵·출하 확정과 별개",
                    "sc26|amd|venice-x|roadmap-2026-11-16")
        return None
    if company == SC26_TOP500:
        if re.search(r"hangang|kisti|한강", t, re.I) and re.search(r"top\s*500|supercomputer|슈퍼컴퓨터|rank|순위", t, re.I):
            rank_match = re.search(r"(?:rank(?:ed)?|no\.?|위|#)\s*(\d{1,3})|(\d{1,3})\s*(?:st|nd|rd|th|위)\b", t, re.I)
            rank = next((v for v in rank_match.groups() if v), "unknown") if rank_match else "unknown"
            if (rank == "12" or re.search(r"(?:12th|12위|no\.?\s*12|ranked?\s*12)\b", t, re.I)) and not re.search(r"\b2027\b", t):
                return ("한강 TOP500 세계 12위", "제68회 신규 진입 최고 순위·전체 12위, 전체 세계 1위 아님",
                        "sc26|top500|hangang|2026-11|rank-12")
            if re.search(r"\b2027\b", t) or (rank not in ("unknown", "12")):
                return ("한강 TOP500 순위 변화", "신규 발표판·순위의 실제 변경 확인 필요",
                        f"sc26|top500|hangang|rank-{rank}|" + ("2027" if "2027" in t else "2026-11"))
            return ("한강 TOP500 세계 12위", "제68회 신규 진입 최고 순위·전체 12위, 전체 세계 1위 아님",
                    "sc26|top500|hangang|2026-11|rank-12")
        if "lineshine" in t and re.search(r"top\s*500|supercomput", t, re.I):
            return ("TOP500 전체 1위", "LineShine가 전체 세계 1위·한강은 12위",
                    "sc26|top500|lineshine|2026-11|rank-1")
    return None


def sc26_source_verified(item: dict, candidates: list[dict]) -> bool:
    if item.get("company") not in SC26_COMPANIES:
        return True
    host = (urllib.parse.urlparse(item.get("source_url") or "").hostname or "").lower()
    source = normalize_text(item.get("source") or "").lower()
    primary = any(host == name or host.endswith("." + name) for name in SC26_OFFICIAL_DOMAINS)
    if primary and any(word in source for word in ("nvidia", "amd", "lambda", "hpe", "top500", "kisti", "oak ridge")):
        return True
    # Media attribution alone is not a first-party contract or actual deployment.
    # Allow multiple independent publications reporting the same milestone only.
    matching = {
        (urllib.parse.urlparse(other.get("source_url") or "").hostname or other.get("source") or "").lower()
        for other in candidates
        if other is not item and other.get("company") == item.get("company")
        and sc26_milestone(item.get("company"), other.get("title") or "")
        and sc26_milestone(item.get("company"), other.get("title") or "")[2] ==
            sc26_milestone(item.get("company"), item.get("title") or "")[2]
        and source_priority(other.get("source") or "") >= 75
    }
    matching.discard(host)
    return source_priority(item.get("source") or "") >= 75 and bool(matching)


def cpo_coupe_milestone(title: str) -> tuple[str, str, str] | None:
    """Distinguish an expert delay forecast from confirmed tool orders and shipments."""
    t = html.unescape(title or "").strip()
    if re.search(r"what.s holding back co[- ]packaged optics mass production", t, re.I):
        return (
            "COUPE 스위치 양산 일정·출하 위험",
            "FUNDA 전문가 조사·대규모 출하 지연 전망(기업 공식 확정 전)",
            "cpo-coupe|funda|2026-11-13|bonding-test-ramp-delay",
        )
    if not re.search(r"\bCOUPE\b|\bCPO\b|co[- ]packaged optics?|Spectrum[- ]?X", t, re.I):
        return None
    pending = bool(re.search(r"undecided|unselected|not yet selected|still pending|awaits? (?:vendor )?selection|unresolved|미정|미선정", t, re.I))
    forecast = bool(re.search(r"expected|forecast|may |could |might |target|plan|estimated|projected|analysis|report says|likely|전망|예상|추정|목표", t, re.I))
    verified = bool(re.search(r"has selected|selected as|awards? (?:the )?(?:tool|test|vendor)|wins? (?:the )?(?:tool|test|vendor)|"
                              r"selection completed|qualification completed|begins? shipments?|has shipped|mass production begins|"
                              r"실제 출하|선정 완료|공급 계약 체결", t, re.I))
    stage = "당사자 실행·검증 주장(공식 원문 확인 필요)" if verified and not pending and not forecast else "업계 조사·일정 전망(공식 확정 전)"
    year = "2029" if "2029" in t else "2028" if "2028" in t else "2027" if "2027" in t else "undated"
    if re.search(r"insertion\s*[- ]?2|second test insertion|test(?:ing)? vendor|2차 검사|두 번째 검사", t, re.I):
        phase = "selected" if verified and not pending and not forecast else "pending" if pending else "watch"
        return ("COUPE 2차 검사 장비 선정", stage, f"cpo-coupe|insertion-2|{phase}|{year}")
    if re.search(r"\bW2W\b|wafer[- ]to[- ]wafer|웨이퍼.{0,3}웨이퍼", t, re.I):
        if re.search(r"vacuum|진공", t, re.I):
            phase = "vendor-selected" if verified and re.search(r"select|award|wins?|선정", t, re.I) else (
                "production" if verified and re.search(r"production|shipment|양산|출하", t, re.I) else
                "sample" if re.search(r"sample|demo|prototype|시제품", t, re.I) else "development")
            return ("COUPE W2W 진공본딩 장비·수율", stage, f"cpo-coupe|w2w-vacuum|{phase}|{year}|" + ("actual" if verified and not forecast else "forecast"))
        if re.search(r"yield|수율", t, re.I):
            values = re.findall(r"(?<!\d)(?:[1-9]\d?|100)\s*%", t)
            suffix = "-".join(v.replace(" ", "") for v in values[:3]) or "unknown"
            return ("COUPE W2W 진공본딩 장비·수율", stage, f"cpo-coupe|w2w-yield|{suffix}|" + ("actual" if verified and not forecast else "reported"))
    if re.search(r"delay|delayed|pushed?|postpon|defer|slip|fall(?:s|ing)? short|shortfall|miss(?:es|ed)? target|below.{0,25}target|양산 지연|일정 지연|출하 지연", t, re.I) and re.search(r"mass production|volume production|volume shipment|delivery|deliveries|shipment|switch|양산|출하|납품|ramp", t, re.I):
        return ("COUPE 스위치 양산 일정·출하 위험", stage, f"cpo-coupe|ramp-delay|{year}|" + ("actual" if verified and not forecast else "forecast"))
    if re.search(r"\bNPO\b", t, re.I) and re.search(r"scale[- ]?up|NVLink", t, re.I) and re.search(r"decision|selected|adoption|delayed|timeline|decide|미정|결정|채택|지연", t, re.I):
        return ("COUPE 스위치 양산 일정·출하 위험", "대안 NPO 채택 가능성·고객 확정 전", f"cpo-coupe|scale-up-alternative|{year}")
    return None


def apple_siph_milestone(title: str) -> tuple[str, str, str | None] | None:
    """Keep the November 2026 hiring event separate from later commercial steps."""
    text = html.unescape(title or "")
    if not re.search(r"\bapple(?:'s)?\b|애플", text, re.I):
        return None
    if not re.search(
        r"silicon.?photonics?|\bSiPh\b|optical (?:chip|I/O|packag|interconnect)|"
        r"co[- ]packaged optics|\bCPO\b|\bNPO\b|실리콘.?포토닉스|"
        r"광학.?칩|광반도체|광인터커넥트|광패키징|빛의 반도체",
        text, re.I,
    ):
        return None
    recruitment = bool(re.search(
        r"\bhir(?:es?|ing|ed)\b|\brecruit(?:s|ing|ment|ed)?\b|"
        r"\bjob (?:opening|posting)\b|\bengineer(?:s)?\b.{0,25}\b(?:hire|wanted|seek)|"
        r"채용|인력 확보|엔지니어 모집",
        text, re.I,
    ))
    # The Nov-19/20 market-entrance headline reports the verified Nov-03/16
    # Apple hiring; it is not a new $39B Apple order or mass-production event.
    known_report = bool(re.search(
        r"(?:joins?|enters?|합류|참전).{0,85}(?:samsung|삼성).{0,85}(?:sk(?:\s|-)?hynix|하이닉스)",
        text, re.I,
    ))
    if recruitment or known_report:
        # Do not permanently collapse future optical engineer hirings into the
        # 2026 event. This key covers only the reviewed November job/reference.
        reviewed = bool(re.search(
            r"200684866|200695336|2026.{0,12}(?:nov|11월|11[-./])|"
            r"(?:nov|11월).{0,12}2026|390억|39\s*(?:bn|billion)|"
            r"(?:samsung|삼성).{0,60}(?:sk(?:\s|-)?hynix|하이닉스)",
            text, re.I,
        ))
        return (
            "애플 데이터센터 광연결 연구개발·채용",
            "공식 채용 확인·고객 계약 및 양산 전",
            APPLE_SIPH_HIRING_KEY if reviewed else None,
        )
    if re.search(
        r"purchase order|supply agreement|sign(?:s|ed)? contract|"
        r"confirmed customer order|design win|공급계약|수주|발주서",
        text, re.I,
    ):
        return ("애플 광연결 고객·공급계약", "계약 원문·상대방·금액 확인 필요", None)
    if re.search(
        r"mass production|volume production|volume shipment|"
        r"commercial deployment|first shipment|양산 개시|대량 출하|상용 공급",
        text, re.I,
    ):
        return ("애플 광연결 실제 양산·출하", "양산·검수·매출 공식 확인 필요", None)
    if re.search(
        r"customer validation|qualification|certif|prototype|tape[- ]?out|"
        r"실리콘 검증|신뢰성 검증|시험생산|시제품|고객 승인",
        text, re.I,
    ):
        return ("애플 광연결 고객 검증·시험", "시험·인증 단계, 상용화 전", None)
    return None


def apple_siph_hiring_item(fetcher=None, on_date: dt.date | None = None) -> tuple[dict | None, list[str]]:
    """Direct official career checks; never declare a job from a blocked page."""
    today = on_date or NOW.date()
    if today > dt.date(2026, 11, 30):
        return None, []
    if fetcher is None:
        fetcher = fetch
    verified: list[tuple[str, str, str]] = []
    errors: list[str] = []
    for role_id, posted, url in APPLE_SIPH_ROLE_SOURCES:
        try:
            body = fetcher(url, timeout=12).decode("utf-8", "replace")
        except Exception as exc:
            errors.append(f"Apple official career {role_id}: {type(exc).__name__}")
            continue
        if role_id not in body or not re.search(r"silicon.?photonics?", body, re.I):
            errors.append(f"Apple official career {role_id}: content_identity_unverified")
            continue
        if not re.search(r"data.?cent(?:er|re)|SoC|optical packag|optical I/O", body, re.I):
            errors.append(f"Apple official career {role_id}: application_scope_unverified")
            continue
        verified.append((role_id, posted, url))
    if not verified:
        return None, errors
    newest = max(verified, key=lambda r: r[1])
    title = (
        "Apple recruits silicon photonics engineers for data center SoC / "
        "optical packaging in Nov 2026 (official roles "
        + ", ".join(role[0] for role in verified) + ")"
    )
    return {
        "company": APPLE_SIPH_COMPANY,
        "ticker": "AAPL",
        "title": title,
        "source": "Apple Jobs",
        "source_url": "https://jobs.apple.com",
        "link": newest[2],
        "published": newest[1] + "T00:00:00+00:00",
        "official_posted_date": newest[1],
        "official_apple_job_verified": True,
        "verified_role_ids": [r[0] for r in verified],
        "score": 24,
        "key": event_key(APPLE_SIPH_COMPANY, title, "Apple Jobs"),
        "category": "애플 데이터센터 광연결 연구개발·채용",
        "stage": "공식 채용 확인·고객 계약 및 양산 전",
    }, errors


def apple_siph_source_verified(item: dict, candidates: list[dict]) -> bool:
    if item.get("company") != APPLE_SIPH_COMPANY:
        return True
    signal = apple_siph_milestone(str(item.get("title") or ""))
    if not signal:
        return False
    host = (urllib.parse.urlparse(str(item.get("source_url") or "")).hostname or "").lower()
    source = normalize_text(str(item.get("source") or "")).lower()
    if host == "jobs.apple.com" and source in {"apple jobs", "apple careers"}:
        linked = urllib.parse.urlparse(str(item.get("link") or "")).hostname or ""
        if item.get("official_apple_job_verified") is True and linked.lower() == "jobs.apple.com":
            return bool(set(item.get("verified_role_ids") or []) & {r[0] for r in APPLE_SIPH_ROLE_SOURCES})
        return False  # Never allow a forged job through the generic apple.com rule.
    if host == "apple.com" or host.endswith(".apple.com"):
        return source in {"apple", "apple newsroom", "apple careers", "apple jobs"}
    if signal[2] == APPLE_SIPH_HIRING_KEY:
        # One original media report is allowed only for this particular
        # independently verified Apple posting; repeated portals stay one key.
        # Other publisher domains or future commercial claims do NOT inherit it.
        if host in {"www.mk.co.kr", "mk.co.kr", "pulse.mk.co.kr"}:
            return source in {
                "매일경제", "매일경제 영문뉴스 펄스(pulse)",
                "maeil business newspaper", "pulse", "mk",
            }
    # Future contracts/production must have a primary announcement, or two
    # independently published, credible reports of that same specific stage.
    if source_priority(item.get("source") or "") < 80 or not host:
        return False
    return any(
        other is not item
        and other.get("company") == APPLE_SIPH_COMPANY
        and (urllib.parse.urlparse(str(other.get("source_url") or "")).hostname or "").lower() not in {"", host}
        and source_priority(other.get("source") or "") >= 80
        and not same_article_identity(other, item)
        and same_underlying_story(other, item)
        for other in candidates
    )


def avicena_milestone(title: str) -> tuple[str, str, str | None] | None:
    """A named optical-I/O startup event, not a display/laser CPO keyword match."""
    raw = normalize_text(html.unescape(title or ""))
    if not re.search(r"\bAvicena(?:Tech)?\b|\bLightBundle\b|아비세나|아비센나|라이트번들", raw, re.I) or is_noise(raw):
        return None
    if re.search(r"stock (?:rally|price)|관련주|특징주|주가 급등|what is|how .* works", raw, re.I):
        return None
    funding = bool(re.search(r"\bseries\s+[a-d]\b|\brais(?:es|ed|ing)\b.{0,55}(?:\$|\bmillion\b|\bfunding\b|\bcapital\b)|"
                             r"\b(?:secures?|secured|closes?|closed)\b.{0,65}(?:funding|investment|million)|"
                             r"투자\s*유치|자금\s*조달|시리즈\s*[A-D]", raw, re.I))
    pending = bool(re.search(r"\b(?:plans?|planning|aims?|targets?|expects?|expected|could|might|may|seeks?|seeking|potential|proposed|in talks)\b|"
                             r"will (?:launch|ship|start|begin)|to (?:launch|ship|start|begin)|예정|전망|목표|검토|협의|가능성|추진", raw, re.I))
    money = re.search(r"(?:US)?\$\s*100\s*(?:million|mn|m)\b|(?:over|more than)\s+100\s+million|1\s*억\s*(?:미국\s*)?달러", raw, re.I)
    actual_raise = bool(re.search(r"\brais(?:es|ed)\b|\bsecures?\b|\bsecured\b|\bcloses?\b|\bclosed\b|"
                                  r"announc(?:es|ed).{0,40}funding|투자\s*유치(?:에\s*성공|성공|완료)?|투자\s*받", raw, re.I))
    round_match = re.search(r"(?:series|시리즈)\s*([a-z])\b", raw, re.I)
    if funding and actual_raise and not re.search(r"seeking|aims? to raise|plans? to raise|in talks to raise|유치\s*목표|유치\s*추진", raw, re.I):
        series = round_match.group(1).lower() if round_match else ""
        if series == "a":
            return ("아비세나 투자유치", "2022년 기존 투자", "avicena|funding|series-a|2022")
        if series == "b" or re.search(r"\$\s*65\s*(?:million|m)\b", raw, re.I):
            return ("아비세나 투자유치", "2025년 기존 투자", "avicena|funding|series-b|2025")
        if (series == "c" or money) and not re.search(r"extension|additional (?:round|tranche)|second close|시리즈\s*[d-z]|추가\s*클로징", raw, re.I):
            # Exact known C round or the same amount without round name.
            if money or (series == "c" and not re.search(r"\$\s*\d+(?:\.\d+)?\s*(?:million|m|billion|b)\b", raw, re.I)):
                return ("아비세나 시리즈 C 투자유치", "투자 유치·상용화 자금 확보(고객 수주 아님)", AVICENA_SERIES_C_KEY)
        amount = _money_tokens(raw)
        key = "avicena|funding|" + (series or "undisclosed") + "|" + "-".join(amount) if amount else None
        return ("아비세나 투자유치", "투자 유치 발표·계약/양산 매출과 별개", key)
    if re.search(r"\b(?:evaluation|e)kits?\b|evaluation kits?|평가\s*(?:키트|제품)", raw, re.I):
        if re.search(r"connectori[sz]ed|detachable|reconnect|분리|커넥터", raw, re.I) and not re.search(r"new customer|additional order|qualification completed|검증 완료", raw, re.I):
            return ("아비세나 평가제품·커넥터 검증", "기존 평가·시연 단계", "avicena|connectorized-demo|2026-09")
        if re.search(r"\b(?:ships?|shipped|shipping|delivers?|delivered|출하|공급)\b|출하|공급", raw, re.I) and not pending:
            key = "avicena|evaluation-kit|1tbps-2026-08" if re.search(r"(?<![\d.])1\s*Tbps|1\s*테라비트", raw, re.I) and not re.search(r"new customer|additional|추가|신규 고객", raw, re.I) else None
            return ("아비세나 평가제품·커넥터 검증", "평가제품 출하(상용 제품 양산 아님)", key)
        if re.search(r"\blaunch(?:es|ed)?\b|\bintroduc(?:es|ed)\b|평가.*공개", raw, re.I):
            return ("아비세나 평가제품·커넥터 검증", "평가제품 공개(상용화 전)", "avicena|evaluation-kit|initial-2026-03")
        return None
    # Roadmap and sample/qualification must never consume a future sales event.
    optical = bool(re.search(r"LightBundle|micro[- ]?LED|optical (?:interconnect|I/O|link)|chip[- ]to[- ]chip|광연결|광통신|광인터커넥트|라이트번들", raw, re.I))
    if not optical:
        return None
    if re.search(r"\b(?:first commercial|first product|commercial product)\b|상용\s*제품|첫\s*제품", raw, re.I) and pending:
        year = re.search(r"\b20[2-4]\d\b", raw)
        if year:
            return ("아비세나 상용화 일정", "회사 목표·실제 출하 미확정", "avicena|roadmap|first-commercial-product-" + year.group(0))
        return None
    if pending:
        return None
    if re.search(r"\b(?:purchase order|signed supply agreement|signs? (?:a )?(?:new )?(?:supply agreement|contract)|design win|customer order|supply contract)\b|공급계약\s*체결|수주\s*확정|발주서", raw, re.I):
        return ("아비세나 고객·공급계약", "계약 발표·상대방/수량/금액/검수 원문 확인", None)
    if re.search(r"\b(?:starts?|begins?|commences?)\s+(?:volume |mass |commercial )?(?:production|shipments?)\b|"
                 r"\b(?:now shipping|first commercial shipment|commercial product (?:launches|ships)|mass production begins|volume shipments)\b|양산\s*개시|상용\s*출하|첫\s*상용\s*공급", raw, re.I):
        return ("아비세나 실제 양산·상용화", "상용제품 출하·양산 주장, 검수/매출 별도 확인", None)
    if re.search(r"\b(?:qualified by|passes? qualification|customer qualification completed|validation completed|customer sampling|samples? to customers)\b|고객\s*검증\s*완료|고객\s*승인|고객\s*샘플\s*출하", raw, re.I):
        return ("아비세나 고객 검증·샘플", "고객 평가/인증 단계(양산계약과 별개)", None)
    if re.search(r"\bTSMC\b", raw, re.I) and re.search(r"photodetector|\bPD arrays\b|광검출기", raw, re.I) and re.search(r"works? with|optim(?:ize|ization)|협력", raw, re.I):
        return ("아비세나 제조공정 협력", "2025년 기존 공동개발(확정 생산계약 아님)", "avicena|tsmc|pd-development-2025")
    if re.search(r"\bams\s*[- ]?OSRAM\b", raw, re.I) and re.search(r"partners? with|joint development|공동개발", raw, re.I):
        return ("아비세나 제조공정 협력", "2023년 기존 제조공정 공동개발", "avicena|ams-osram|joint-development-2023")
    if re.search(r"\b(?:signs?|signed|announces?)\b.{0,60}\b(?:manufacturing partnership|joint development agreement|foundry agreement)\b|공동개발\s*협약\s*체결|파운드리\s*계약\s*체결", raw, re.I):
        return ("아비세나 제조공정 협력", "새 제조공정 협약 발표(양산·발주 전)", None)
    return None


def avicena_host(value: str) -> str:
    return (urllib.parse.urlparse(value or "").hostname or "").lower().removeprefix("www.")


def avicena_series_c_backfill(fetcher=None, on_date: dt.date | None = None) -> tuple[dict | None, list[str]]:
    """Read the specific new issuer release (or authorized press-wire mirror)
    and independent investor/press evidence; never manufacture a successful read.
    """
    today = on_date or NOW.date()
    if not dt.date(2026, 11, 24) <= today <= dt.date(2026, 12, 8):
        return None, []
    fetcher = fetcher or fetch
    problems = []

    def read(url: str, required: tuple[str, ...]) -> str | None:
        try:
            data = fetcher(url, timeout=12).decode("utf-8", "replace")
            body = normalize_text(html.unescape(re.sub(r"<[^>]+>", " ", data)))
            if all(re.search(pattern, body, re.I) for pattern in required):
                return body
            problems.append(f"Avicena {avicena_host(url)}: content_identity_unverified")
        except Exception as exc:
            problems.append(f"Avicena {avicena_host(url)}: {type(exc).__name__}")
        return None

    common = (r"\bAvicena\b", r"\bSeries C\b", r"\bLightBundle\b",
              r"(?:\$|USD\s*)100\s*million", r"\bInterVest\b",
              r"SK\s*hynix\s*Ventures", r"Samsung Catalyst Fund", r"AMD Ventures")
    release = read(AVICENA_RELEASE_URL, common + (r"November\s+24,\s*2026",))
    chosen = AVICENA_RELEASE_URL
    source = "Avicena"
    if not release:
        release = read(AVICENA_WIRE_MIRROR, common + (r"BUSINESS\s*WIRE",))
        chosen, source = AVICENA_WIRE_MIRROR, "Business Wire"
    independent = read(AVICENA_INVESTOR_URL, (r"Avicena", r"InterVest", r"SK\s*hynix\s*Ventures",
                        r"Samsung Catalyst Fund", r"(?:シリーズ\s*C|Series C)", r"2026[/.-]11[/.-]25"))
    independent_url = AVICENA_INVESTOR_URL
    if not independent:
        independent = read(AVICENA_MEDIA_URL, (r"Avicena", r"Series C", r"100\s*(?:\+)?\s*million",
                                r"InterVest", r"24\s+November\s+2026|November\s+24,\s*2026"))
        independent_url = AVICENA_MEDIA_URL
    if not release or not independent:
        return None, problems
    category, stage, _ = avicena_milestone(AVICENA_SERIES_C_TITLE)
    item = {
        "company": AVICENA_COMPANY, "ticker": "비상장", "title": AVICENA_SERIES_C_TITLE,
        "source": source, "source_url": chosen, "link": chosen,
        "published": "2026-11-24T00:00:00+00:00",  # publication date only; do not imply exact time
        "key": event_key(AVICENA_COMPANY, AVICENA_SERIES_C_TITLE, source),
        "category": category, "stage": stage, "score": 28,
        "avicena_direct_verified": True, "avicena_independent_url": independent_url,
    }
    return item, problems


def avicena_source_verified(item: dict, candidates: list[dict]) -> bool:
    if item.get("company") != AVICENA_COMPANY:
        return True
    event = avicena_milestone(item.get("title") or "")
    if not event:
        return False
    host = avicena_host(item.get("source_url") or "")
    if item.get("avicena_direct_verified") is True:
        return (event[2] == AVICENA_SERIES_C_KEY
                and item.get("link") in {AVICENA_RELEASE_URL, AVICENA_WIRE_MIRROR}
                and item.get("avicena_independent_url") in {AVICENA_INVESTOR_URL, AVICENA_MEDIA_URL})
    # Official domain RSS is a discovery signal, not a directly read contract.
    # For known C financing require independent evidence before alerts. News
    # reprints of one issuer/wire release do not count as two independent origins.
    if event[2] != AVICENA_SERIES_C_KEY and host in AVICENA_PRIMARY_HOSTS:
        return host != "businesswire.com" or "business wire" in (item.get("source") or "").lower()
    if host not in AVICENA_PRIMARY_HOSTS | AVICENA_NEWS_HOSTS or not event[2]:
        return False
    peers = {
        avicena_host(other.get("source_url") or "")
        for other in candidates if other is not item
        and other.get("company") == AVICENA_COMPANY
        and (other_event := avicena_milestone(other.get("title") or "")) and other_event[2] == event[2]
    }
    peers.discard(host)
    return bool((host in AVICENA_PRIMARY_HOSTS and peers & AVICENA_NEWS_HOSTS)
                or (host in AVICENA_NEWS_HOSTS and peers & AVICENA_PRIMARY_HOSTS))


def spacex_job_url_matches(url: str, job_id: int) -> bool:
    try:
        u = urllib.parse.urlsplit(url)
        host = (u.hostname or "").lower()
        return u.scheme == "https" and (
            (host in {"job-boards.greenhouse.io", "boards.greenhouse.io"} and u.path.rstrip("/") == f"/spacex/jobs/{job_id}")
            or (host in {"spacex.com", "www.spacex.com"} and u.path.rstrip("/") == f"/careers/jobs/{job_id}"))
    except (TypeError, ValueError):
        return False


def spacex_role_classification(title: str, body: str) -> tuple[str, str] | None:
    """Require matching duties in the employer body, not title or ticker alone."""
    title, body = normalize_text(title), normalize_text(body)
    if not re.search(r"optics?|optical|optomechanical|photonics?|transceivers?|space lasers", body, re.I):
        return None
    supply = bool(re.search(r"supplier development|sourcing|procurement|commodity management|supplier quality|supply chain", title, re.I))
    satellite = bool(re.search(r"starlink", title + " " + body, re.I) and re.search(r"satellites?|space lasers|free[- ]space optical", body, re.I))
    data_center = bool(re.search(r"data[- ]?cent(?:er|re)s?", body, re.I) and re.search(r"optical transceivers?|optical interconnect|optical components|co[- ]packaged optics|CPO", body, re.I))
    execution = bool(re.search(r"suppliers?|supply base|supply continuity|qualification|production readiness|manufacturing|capacity|purchase orders?", body, re.I))
    if not execution:
        return None
    if supply and data_center and re.search(r"network|optical|photonics|transceiver|interconnect", title, re.I):
        return ("SpaceX AI 데이터센터 네트워크 조달", "AI 데이터센터 네트워크 장비·광부품 조달 인력")
    if supply and satellite and re.search(r"optics?|optical|optomechanical|photonics|space lasers", title, re.I):
        if re.search(r"supplier development|supplier quality", title, re.I):
            return ("스타링크 위성 광학 공급업체 개발", "스타링크 위성 광학·광기계 공급업체 개발 인력")
        return ("스타링크 위성 광학 부품 조달", "스타링크 위성 기계·광학 부품 조달 인력")
    if satellite and re.search(r"optical transceiver", title, re.I) and re.search(r"design|validation|verification|reliability", body, re.I):
        return ("스타링크 위성 광트랜시버 개발", "스타링크 위성 고속 광트랜시버 설계·검증 인력")
    return None


def spacex_job_features(body: str) -> list[str]:
    patterns = (
        (r"production part approval process|\bPPAP\b", "생산부품 승인 절차(PPAP)"),
        (r"long[- ]term agreements?|\bLTAs?\b", "장기 공급계약 협상"),
        (r"capacity planning|capacity investments?|capacity reservations?|scaling|scalable production", "생산능력 확보·확장"),
        (r"multi[- ]source|second sources?|new suppliers|multiple suppliers", "신규·복수 공급처 발굴"),
        (r"qualification|verification testing|validation", "품질·신뢰성 검증"),
        (r"free[- ]space optical|space lasers|laser communication", "위성 자유공간 레이저 통신"),
        (r"800\s*G\b", "800G"), (r"1\.6\s*T\b", "1.6T"), (r"3\.2\s*T\b", "3.2T"),
        (r"co[- ]packaged optics|\bCPO\b", "CPO(광학 공동 패키징)"),
        (r"\bInP\b", "InP(인화인듐)"), (r"\bGaAs\b", "GaAs(갈륨비소)"),
        (r"photodetectors?|photodiodes?", "광검출기"), (r"\bDSPs?\b", "DSP(디지털 신호처리기)"),
        (r"224\s*G\b", "224G 고속 신호전송"), (r"\bAEC\b|\bDAC\b", "능동·수동 구리 연결 케이블"),
        (r"fiber assemblies|structured cabling|fiber optics", "광섬유·광케이블"),
    )
    return [label for pattern, label in patterns if re.search(pattern, body, re.I)]


def spacex_job_item(row: dict, *, observed: dt.datetime, source_kind: str = "official_board_api") -> dict | None:
    job_id = row.get("id")
    if not isinstance(job_id, int) or isinstance(job_id, bool) or job_id <= 0:
        return None
    if not spacex_job_url_matches(row.get("absolute_url", ""), job_id):
        return None
    title = normalize_text(html.unescape(str(row.get("title") or "")))
    body = normalize_text(re.sub(r"<[^>]+>", " ", html.unescape(str(row.get("content") or ""))))
    role = spacex_role_classification(title, body)
    if not role:
        return None
    category, korean_role = role
    ref = SPACEX_JOB_REFERENCES.get(job_id)
    # Observation time is NOT the original publication or Greenhouse updated_at.
    title_with_id = f"SpaceX {title} [공고 ID: {job_id}]"
    return {
        "company": SPACEX_OPTICS_COMPANY, "ticker": "SpaceX", "title": title_with_id,
        "source": "SpaceX Careers", "source_url": "https://job-boards.greenhouse.io/spacex",
        "link": SPACEX_JOB_BOARD + str(job_id), "published": observed.isoformat(),
        "key": event_key(SPACEX_OPTICS_COMPANY, title_with_id, "SpaceX Careers"),
        "category": category, "stage": "공식 채용·공급망 선행신호(계약·수주 미확정)",
        "score": 30 if job_id in SPACEX_REVIEW_IDS else 16,
        "spacex_job_id": job_id, "spacex_source_kind": source_kind, "spacex_official_verified": True,
        "spacex_role_ko": korean_role, "spacex_features": spacex_job_features(body),
        "spacex_observed_at": observed.astimezone(KST).isoformat(timespec="seconds"),
        "spacex_date_reference": ref[0] if ref else None, "spacex_date_reference_url": ref[1] if ref else None,
    }


def spacex_optical_jobs(fetcher=None, *, seen_ids=(), observed: dt.datetime | None = None) -> tuple[list[dict], list[str], str]:
    """Scan official employer board; an unavailable/partial source is not no change."""
    fetcher, observed = fetcher or fetch, observed or NOW
    seen = {str(x) for x in seen_ids}
    errors, items = [], {}
    try:
        root = json.loads(fetcher(SPACEX_JOBS_API + "?content=true", timeout=12))
        rows, total = root.get("jobs"), (root.get("meta") or {}).get("total")
        if not isinstance(rows, list) or not isinstance(total, int) or total != len(rows) or not rows:
            raise ValueError("incomplete SpaceX official jobs response")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("malformed SpaceX job entry")
            if re.search(r"sourcing|procurement|supplier development|supplier quality|optical transceiver", str(row.get("title") or ""), re.I) and not row.get("content"):
                errors.append(f"SpaceX job {row.get('id')}: body unavailable")
                continue
            item = spacex_job_item(row, observed=observed)
            if item:
                items[item["spacex_job_id"]] = item
        return list(items.values()), errors, "official_board_verified" if not errors else "official_board_partial"
    except Exception as exc:
        errors.append(f"SpaceX official job list: {type(exc).__name__}")
    # If the complete board is unavailable, retrieve exact reviewed IDs only.
    for job_id in SPACEX_REVIEW_IDS:
        if str(job_id) in seen:
            continue
        url = SPACEX_JOB_BOARD + str(job_id)
        try:
            row = json.loads(fetcher(SPACEX_JOBS_API + "/" + str(job_id), timeout=8))
            if row.get("id") != job_id:
                raise ValueError("job identity mismatch")
            item = spacex_job_item(row, observed=observed, source_kind="official_job_api")
            if not item:
                raise ValueError("job scope not verified")
            items[job_id] = item
            continue
        except Exception as exc:
            errors.append(f"SpaceX job API {job_id}: {type(exc).__name__}")
        try:
            page = fetcher(url, timeout=8).decode("utf-8", "replace")
            match = re.search(r"<h1\b[^>]*>(.*?)</h1>", page, re.I | re.S) or re.search(r"<title\b[^>]*>(.*?)</title>", page, re.I | re.S)
            title = normalize_text(re.sub(r"<[^>]+>", " ", html.unescape(match.group(1)))) if match else ""
            title = re.sub(r"^Job Application for\s+|\s+at SpaceX\s*$", "", title, flags=re.I)
            page = re.sub(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>", " ", page, flags=re.I | re.S)
            item = spacex_job_item({"id": job_id, "absolute_url": url, "title": title, "content": page},
                                    observed=observed, source_kind="official_job_page")
            if not item:
                raise ValueError("official job page identity or responsibilities unverified")
            items[job_id] = item
        except Exception as exc:
            errors.append(f"SpaceX official job page {job_id}: {type(exc).__name__}")
    return list(items.values()), errors, "official_jobs_partial_fallback" if items else "official_source_unavailable"


def spacex_job_story_key(title: str) -> str | None:
    match = re.search(r"\[공고 ID:\s*(\d+)\]\s*$", title or "")
    return "spacex|optical-job|" + match.group(1) if match else None


def spacex_job_source_verified(item: dict) -> bool:
    job_id = item.get("spacex_job_id")
    return bool(item.get("spacex_official_verified") is True and isinstance(job_id, int) and not isinstance(job_id, bool)
                and item.get("source") == "SpaceX Careers" and spacex_job_url_matches(item.get("link", ""), job_id)
                and spacex_job_story_key(item.get("title", "")) == f"spacex|optical-job|{job_id}")


def render_spacex_job_sections(items: list[dict]) -> list[str]:
    """Presentation only: preserve each verified job, its evidence and feature set."""
    if not items:
        return []
    grouped = {}
    for item in items:
        if not spacex_job_source_verified(item):
            raise ValueError("unverified SpaceX job in alert")
        grouped.setdefault((item["category"], item["spacex_role_ko"]), []).append(item)

    lines = [
        f"<b>스페이스X(SpaceX) 공식 채용 {len(items)}건 · 직무군 {len(grouped)}개</b>",
        "• 단계·확인: 공식 채용공고 본문 확인 · 공급망 선행신호",
        "• 계약·수주·개별 공급사·수량·수주금액 미확정",
        "• 공개 흔적은 외부 채용정보 기록이며 최초 포착일과 다릅니다. 공개 흔적이 없는 공고의 원래 게시일은 미확인입니다.",
    ]
    observed = {str(item.get("spacex_observed_at") or "") for item in items}
    shared_observed = next(iter(observed)) if len(observed) == 1 else ""
    if shared_observed:
        lines.append("• 최초 포착: " + html.escape(shared_observed))
    lines.append("")

    for idx, ((category, role), records) in enumerate(grouped.items(), 1):
        lines.append(f"<b>{idx}. {html.escape(category)} · {len(records)}건</b>")
        lines.append("• 직무: " + html.escape(role) + " 모집")
        feature_lists = [list(dict.fromkeys(item.get("spacex_features") or [])) for item in records]
        common = [feature for feature in feature_lists[0]
                  if all(feature in features for features in feature_lists)]
        if common:
            lines.append("• 공통 직무·기술: " + html.escape(" · ".join(common)))
        variants = {}
        for item, features in zip(records, feature_lists):
            extra = tuple(sorted(set(features) - set(common)))
            variants.setdefault(extra, []).append(item)
        for extra, members in variants.items():
            if extra:
                ordered = [x for x in dict.fromkeys(members[0]["spacex_features"]) if x in extra]
                lines.append("• 추가 직무·기술(아래 공고만): " + html.escape(" · ".join(ordered)))
            elif len(variants) > 1:
                lines.append("• 추가 확인 기술 없음(공통 직무 적용)")
            links = []
            for item in members:
                job_id = item["spacex_job_id"]
                link = f'<a href="{html.escape(item["link"], quote=True)}">{job_id}</a>'
                ref_date = item.get("spacex_date_reference")
                if ref_date:
                    ref_url = html.escape(item["spacex_date_reference_url"], quote=True)
                    link += f' (<a href="{ref_url}">공개 흔적 {html.escape(ref_date)}</a>)'
                if not shared_observed:
                    link += " (최초 포착 " + html.escape(str(item.get("spacex_observed_at") or "미확인")) + ")"
                related = list(dict.fromkeys(str(x.get("category")) for x in item.get("related_scopes") or []
                                             if x.get("category") and x.get("category") != category))
                if related:
                    link += " (연관 감시축: " + html.escape(" + ".join(related)) + ")"
                links.append(link)
            lines.append("• 원문 공고 ID: " + " / ".join(links))
        lines.extend([
            "• 투자 의미: " + html.escape(meaning_for(category)),
            "• 역풍 확인: " + html.escape(risk_for(category)),
            "",
        ])
    return lines


def spil_cpo_milestone(title: str):
    """Keep optical-engine assembly targets, actual output and changes separate."""
    value = normalize_text(title).casefold().replace("fifteen-fold", "15x")
    optical = re.search(r"\bcpo\b|co[- ]?packaged optics?|optical[- ]engines?|optical assembly|光引擎|光學引擎|共同封裝光學|광엔진|광학 공동 패키징", value)
    supplier = re.search(r"\bspil\b|siliconware precision|矽品|硅品", value)
    baseline_media = re.search(r"\bnvidia\b.*\b15\s*(?:x\b|[- ]?times\b|[- ]?fold\b).*optics capacity expansion.*\b2027\b.*\bcpo\b", value)
    if not optical or not (supplier or baseline_media):
        return None
    if is_noise(value) or re.search(r"raises? questions?|uncertainty|opinion|stock (?:price|rally)|shares (?:rise|fall)|股價|股市|주가", value):
        return None
    changed = bool(re.search(r"\b(?:revis(?:e|es|ed|ion)|cuts?|raises?|lowers?|reduces?|postpon(?:e|es|ed)|delay(?:s|ed)?|cancel(?:s|led|ed)?|accelerat(?:e|es|ed)|push(?:es|ed)? back|miss(?:es|ed)?)\b|延後|推遲|下修|上修|取消|지연|연기|상향|하향|축소|취소", value))
    planned = bool(re.search(r"\b(?:target(?:s|ing|ed)?|aims?|plans?|expects?|forecast|scheduled|to begin|to start|will)\b|預計|目標|規劃|예정|목표|계획", value))
    actual = bool(re.search(r"\b(?:begins?|starts?|started|commences?|completed|achiev(?:e|es|ed)|reaches?|reached|ships?|shipped|entered|now in|in operation)\b|已量產|正式量產|開始出貨|已出貨|達成|正式投產|개시|달성|완료|실제 출하", value)) and not planned
    multiples = sorted(set(re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:x\b|[- ]?times\b|[- ]?fold\b|倍)", value)))
    years = sorted(set(re.findall(r"\b20[2-3]\d\b", value)))
    timing = sorted(set(re.findall(r"\b(?:q[1-4]|[1-4]q|h[12]|[12]h|mid|early|late|year[- ]end|end of|first half|second half)\b|年中|年底|上半年|下半年|[1-4]季|중반|상반기|하반기|연말", value)))
    # The known October agreement and November 10 shipment-plan alert are not
    # new deliveries when republished. A real revision/achievement never shares their keys.
    if not changed and not actual:
        if re.search(r"spil and nvidia expand optical engine assembly capacity for co[- ]packaged optics", value) or baseline_media or (
            "15" in multiples and set(multiples).issubset({"15", "2"}) and "2027" in years and
            set(years).issubset({"2027", "2028"}) and
            not re.search(r"(?:late|early|h2|2h|q4|4q|end of|年底|下半年|하반기|연말)[ -]*(?:of[ -]+)?2027|2027[ -]*(?:late|early|h2|2h|q4|4q|年底|下半年|하반기|연말)", value) and
            re.search(r"capacity|產能|생산능력", value)
        ):
            return ("SPIL CPO 광엔진 생산능력", "기존 증설 목표", SPIL_CPO_BASELINE_KEY)
        if re.search(r"nvidia,?\s+spil target cpo volume shipments in 2027", value) and not timing and not multiples:
            return ("SPIL CPO 양산·출하", "기존 출하 목표", SPIL_CPO_SHIPMENT_PLAN_KEY)
    if changed:
        group, category, stage = "revision", "SPIL CPO 증설·양산 일정 변경", "목표 변경·지연 보도(실제 달성 별도)"
    elif actual and re.search(r"low[- ]volume|pilot|small[- ]volume|小量|試產|소량|시험생산", value):
        group, category, stage = "pilot", "SPIL CPO 소량·시험생산", "소량·시험생산 단계"
    elif actual and re.search(r"shipments?|ships?\b|shipped|出貨|출하", value):
        group, category, stage = "shipment", "SPIL CPO 양산·출하", "실제 출하 보도·발표"
    elif actual and re.search(r"mass production|volume production|high[- ]volume|量產|양산", value):
        group, category, stage = "volume-production", "SPIL CPO 양산·출하", "양산 개시·실현 보도"
    elif actual and re.search(r"capacity|assembly lines?|equipment|產能|設備|생산능력|장비", value):
        group, category, stage = "capacity-realization", "SPIL CPO 광엔진 생산능력", "증설·장비 반입·가동 실현 단계"
    elif re.search(r"yield|qualification|reliability|module test|testing|良率|測試|驗證|수율|검사|검증", value) and re.search(r"\d+(?:\.\d+)?\s*%|improv|pass|qualif|complet|達成|提升|완료|개선", value):
        group, category, stage = "yield-test", "SPIL CPO 수율·검사", "공정·고객 검증 단계"
    elif re.search(r"order|purchase agreement|capacity reservation|equipment award|contract|訂單|設備|合約|발주|수주|계약", value):
        group, category, stage = "order", "SPIL CPO 장비·공급계약", "발주·협의·계약 조건 확인 필요"
    elif re.search(r"capacity|assembly lines?|expand|expansion|產能|擴產|생산능력|증설", value) and (multiples or years or re.search(r"expand|expansion|new line|擴產|증설", value)):
        group, category, stage = "capacity-plan", "SPIL CPO 광엔진 생산능력", "증설 계획·목표(실제 생산량 미확정)"
    elif planned and re.search(r"production|shipments?|量產|出貨|양산|출하", value):
        group, category, stage = "shipment-plan", "SPIL CPO 양산·출하", "예정·목표(실제 출하 미확정)"
    else:
        return None
    if group == "shipment-plan" and years == ["2027"] and not multiples and not timing:
        return (category, stage, SPIL_CPO_SHIPMENT_PLAN_KEY)
    # Preserve distinct quantitative targets and delivery stages; omit publisher
    # and headline paraphrase from the milestone identity.
    metric = sorted(set(re.findall(r"\b\d+(?:\.\d+)?\s*(?:%|million\b|billion\b|units?\b|wafers?\b|engines?\b)", value)))
    signature = "|".join(multiples + years + timing + metric)
    if not signature:
        # Without an explicit metric/time anchor, independent titles must match
        # the same substantive headline rather than merging all future orders.
        signature = " ".join(sorted(story_tokens(title)))
    key = "spil|cpo|" + group + "|" + hashlib.sha256(signature.encode("utf-8")).hexdigest()[:20]
    return (category, stage, key)


def spil_cpo_host(url: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(url or "")
        return (parsed.hostname or "").lower() if parsed.scheme == "https" else ""
    except ValueError:
        return ""


def spil_cpo_official_url(url: str) -> bool:
    if spil_cpo_host(url) not in SPIL_CPO_OFFICIAL_HOSTS:
        return False
    path = urllib.parse.urlsplit(url).path
    return path.startswith(("/news/", "/NewsDetail/", "/news/press-release-details/"))


class _SpilArchiveLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links, self.href, self.parts = [], None, []
    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href, self.parts = dict(attrs).get("href"), []
    def handle_data(self, data):
        if self.href:
            self.parts.append(data)
    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            self.links.append((self.href, normalize_text(" ".join(self.parts))))
            self.href, self.parts = None, []


def spil_cpo_read(url: str) -> str:
    if spil_cpo_host(url) not in SPIL_CPO_OFFICIAL_HOSTS:
        raise ValueError("unapproved_official_host")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=7) as response:
        if spil_cpo_host(response.geturl()).removeprefix("www.") != spil_cpo_host(url).removeprefix("www."):
            raise ValueError("official_redirect_mismatch")
        raw = response.read(2000001)
        if len(raw) > 2000000:
            raise ValueError("oversize_official_body")
        return raw.decode(response.headers.get_content_charset() or "utf-8", errors="replace")


def spil_cpo_article_item(raw: str, url: str, title: str, now: dt.datetime):
    if not spil_cpo_official_url(url):
        raise ValueError("unapproved_official_article")
    body = normalize_text(re.sub(r"<[^>]+>", " ", re.sub(r"<(?:script|style|noscript)\b[^>]*>.*?</(?:script|style|noscript)>", " ", raw, flags=re.I | re.S)))
    # Require a date on the article itself, not RSS retrieval or observation time.
    found = re.search(r'<meta[^>]+(?:property|name)=["\'](?:article:published_time|datePublished)["\'][^>]+content=["\'](\d{4}-\d{2}-\d{2})', raw, re.I)
    if found:
        date = dt.date.fromisoformat(found.group(1))
    else:
        found = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),?\s+(20\d{2})\b", body, re.I)
        if not found:
            raise ValueError("official_publication_date_unverified")
        date = dt.datetime.strptime(" ".join(found.groups()).title(), "%B %d %Y").date()
    if not 0 <= (now.date() - date).days <= 7:
        return None
    # Title alone cannot prove the optical-engine scope. Select a body
    # sentence with the actual SPIL/CPO milestone (not other packaging deals).
    excerpts = []
    for sentence in re.split(r"(?<=[.!?])\s+|(?<=[。！？])", body):
        if len(sentence) > 650:
            continue
        event = spil_cpo_milestone(sentence)
        if event and event[2] not in SPIL_CPO_HISTORICAL_KEYS:
            excerpts.append((sentence, event))
    if not excerpts:
        return None
    # A qualified, dated official article may contain multiple milestones.
    # Only use a sentence actually supported by its body and preserve the exact figures.
    sentence, event = next(((s, e) for s, e in excerpts if e[0] == "SPIL CPO 증설·양산 일정 변경"), excerpts[0])
    source = "SPIL" if "spilglobal.com" in spil_cpo_host(url) else "NVIDIA Newsroom"
    return {"title": sentence, "link": url, "published": dt.datetime.combine(date, dt.time(), tzinfo=dt.timezone.utc).isoformat(),
            "source": source, "source_url": url, "spil_evidence": "official_body", "spil_evidence_links": [url],
            "spil_official_date": date.isoformat()}


def spil_cpo_pick_candidates(rows, now):
    eligible = {}
    for row in rows:
        title = row.get("title") or ""
        event = spil_cpo_milestone(title)
        if not event or event[2] in SPIL_CPO_HISTORICAL_KEYS or not row.get("link"):
            continue
        try:
            stamp = dt.datetime.fromisoformat(row.get("published") or "")
            if stamp.tzinfo is None or not now - dt.timedelta(days=7) <= stamp <= now + dt.timedelta(minutes=5):
                continue
        except (ValueError, TypeError):
            continue
        official = row.get("spil_evidence") == "official_body" and spil_cpo_official_url(row.get("link") or "")
        host = spil_cpo_host(row.get("source_url") or "").removeprefix("www.")
        recognized = host in SPIL_CPO_TRADE_HOSTS
        if not official and not recognized:
            continue
        eligible.setdefault(event[2], []).append((row, event, official, host))
    result = []
    for key, candidates in eligible.items():
        official = [x for x in candidates if x[2]]
        # Do not treat identical syndicated headlines as two independent sources.
        trade = {x[3]: x for x in candidates if not x[2]}
        distinct_titles = {_article_title_identity(x[0]["title"]) for x in trade.values()}
        if not official and (len(trade) < 2 or len(distinct_titles) < 2):
            continue
        chosen, event, _, _ = max(official or list(trade.values()), key=lambda x: source_priority(x[0].get("source") or ""))
        evidence = [x[0]["link"] for x in official + list(trade.values())]
        item = dict(chosen, company=SPIL_CPO_COMPANY, ticker=COMPANIES[SPIL_CPO_COMPANY]["ticker"], score=24,
                    key=event_key(SPIL_CPO_COMPANY, chosen["title"], chosen["source"]),
                    category=event[0], stage=event[1], spil_evidence="official_body" if official else "trade_crosscheck",
                    spil_evidence_links=list(dict.fromkeys(evidence)))
        result.append(item)
    return result


def spil_cpo_collect(discovered, now, reader=None, searcher=None):
    """Independent source health; this lane must not interrupt other optics scans."""
    reader, searcher = reader or spil_cpo_read, searcher or query_google_news
    rows, errors, health = list(discovered), [], {"official_ok": 0, "official_attempted": len(SPIL_CPO_ARCHIVES), "rss_ok": 0, "rss_attempted": len(SPIL_CPO_QUERIES)}
    for query, hl, gl, ceid in SPIL_CPO_QUERIES:
        try:
            rows.extend(searcher(query, hl=hl, gl=gl, ceid=ceid))
            health["rss_ok"] += 1
        except Exception as exc:
            errors.append("SPIL CPO search " + gl + ": " + type(exc).__name__)
    for archive in SPIL_CPO_ARCHIVES:
        try:
            parser = _SpilArchiveLinks()
            parser.feed(reader(archive))
            links = {}
            for href, label in parser.links:
                url = urllib.parse.urljoin(archive, href)
                if not spil_cpo_official_url(url) or not label:
                    continue
                if re.search(r"optical[- ]engine|co[- ]packaged optics|\bcpo\b|SPIL|Siliconware|supply chain partners.*capacity|supply chain partners.*commitments", label, re.I):
                    links.setdefault(url, label)
            if not parser.links or not links:
                raise ValueError("official_listing_unverified")
            failed = False
            for url, label in list(links.items())[:4]:
                if url in (SPIL_CPO_REFERENCE["nvidia_url"], SPIL_CPO_REFERENCE["spil_url"]):
                    continue  # separately verified, old historical reference
                try:
                    item = spil_cpo_article_item(reader(url), url, label, now)
                    if item:
                        rows.append(item)
                except Exception as exc:
                    failed = True
                    errors.append("SPIL CPO article " + url + ": " + type(exc).__name__)
            if not failed:
                health["official_ok"] += 1
        except Exception as exc:
            errors.append("SPIL CPO official archive " + archive + ": " + type(exc).__name__)
    health["candidate_count"] = len(rows)
    items = spil_cpo_pick_candidates(rows, now)
    health["verified_count"] = len(items)
    health["status"] = ("complete" if health["official_ok"] == health["official_attempted"] and health["rss_ok"] == health["rss_attempted"]
                        else "partial" if health["official_ok"] or health["rss_ok"] else "unavailable")
    return items, errors, health


def canonical_story_key(company: str, title: str) -> str | None:
    if company in SPIL_CPO_SCOPES:
        event = spil_cpo_milestone(title)
        if event:
            return event[2]
    if company == SPACEX_OPTICS_COMPANY:
        return spacex_job_story_key(title)
    avicena = avicena_milestone(title)
    if avicena and (company == AVICENA_COMPANY or avicena[2] == AVICENA_SERIES_C_KEY):
        return avicena[2]
    if company == AVICENA_COMPANY:
        return None
    if company in {"NVIDIA", "CPO Packaging & Test", "CPO Equipment Supply Chain"} and nvidia_cpo_leadership_outlook_only(title):
        return NVIDIA_HUANG_CPO_OUTLOOK_KEY
    # The same named event may arrive through a broad company query and its
    # dedicated conference lane. Normalize its explicit identity before scope
    # separation; e.g. the HPCwire Lambda/Blackwell reprint of the Nov-16 release.
    if company == APPLE_SIPH_COMPANY:
        event = apple_siph_milestone(title)
        return event[2] if event else None
    if company == "NVIDIA":
        event = sc26_milestone(SC26_NVIDIA, title)
        if event:
            return event[2]
    if company in SC26_COMPANIES:
        event = sc26_milestone(company, title)
        return event[2] if event else None
    if company == "CPO Packaging & Test":
        event = cpo_coupe_milestone(title)
        if event:
            return event[2]
    if company in NEW_OPTICAL_INFRA_SCOPES:
        event = new_infra_milestone(company, title)
        return event[2] if event else None
    if company == OOI_COMPANY:
        event = ooi_dwdm_milestone(title)
        return event[2] if event else None
    if company == CREDO_COMPANY:
        signal = credo_milestone(title)
        return signal[2] if signal else None
    text = html.unescape(title or "").lower()
    money = _money_tokens(text)

    if company == POWER_COMPANY:
        result = power_milestone(title)
        return result[2] if result else None

    if company in {"Lumentum", LITE_CAPACITY_COMPANY}:
        lite = lite_supply_event(title)
        if lite:
            return lite[2]

    if company == META_COMPANY:
        signal=meta_milestone(title)
        return signal[2] if signal else None
    if company == "Corning" and re.search(r"meta",text,re.I):
        signal=meta_milestone(title)
        if signal and signal[2]=="meta|corning|jan2026-6b-fiber":
            return signal[2]
    if company == "Volantis":
        # Preserve the already-seen $88M Series A key, but do not collapse every
        # future financing round into that old event.
        if re.search(r"series\s*a", text, re.I) or re.search(r"\b88\s*(?:m|million)\b", text, re.I):
            return "volantis|funding|series-a"
        series = re.search(r"series\s*([b-z])", text, re.I)
        if series and re.search(r"funding|financing|raises?|capital", text, re.I):
            suffix = "-" + "-".join(money) if money else ""
            return f"volantis|funding|series-{series.group(1).lower()}{suffix}"
        if re.search(r"funding|financing|raises?|capital", text, re.I):
            suffix = "-".join(money) if money else "generic"
            return f"volantis|funding|other|{suffix}"
        if re.search(r"customer sampling|customer delivery|customer deployment|integrated inference engines?", text, re.I):
            return "volantis|a1|customer"
        if re.search(
            r"silicon|tape[- ]?out|benchmark|measured|prototype|240\s*tb/s|>200\s*tb/s|10\s*tb|"
            r"1\s*pj/bit|sub[- ]?5\s*ns|ber\s*<?\s*1e-12|200\s*mm|220\s*memory\s*chiplets?|"
            r"tokens? per second|tok/s",
            text,
            re.I,
        ):
            return "volantis|a1|silicon-performance"
        if re.search(r"vcsel|micro[- ]?vcsel|foundry|wafer|laser|supply chain", text, re.I):
            return "volantis|a1|vcsel-supply"
        if re.search(r"a-1|photonic memory|optical memory|memory wall|optical fabric|memory pooling", text, re.I):
            return "volantis|a1|architecture"

    if company == "Lightmatter":
        if re.search(r"nvlink fusion", text, re.I):
            return "lightmatter|nvlink-fusion|ecosystem"
        if re.search(r"passage", text, re.I) and re.search(r"sampl|customer qualification|customer validation", text, re.I):
            if re.search(r"1\.?6\s*tbps|1\.?6\s*t", text, re.I):
                return "lightmatter|passage|sampling|1.6tbps-per-fiber"
            return "lightmatter|passage|customer-sampling"
        if re.search(r"passage", text, re.I) and re.search(r"production|shipment|deployment|mass production|volume production", text, re.I):
            return "lightmatter|passage|production-deployment"
        if re.search(r"funding|financing|raises?|strategic investment", text, re.I):
            suffix = "-".join(money) if money else "generic"
            return f"lightmatter|funding|{suffix}"

    if company == "Ayar Labs":
        if re.search(r"funding|financing|raises?|capital", text, re.I):
            # Sep-2026 additional $150M brought 2026 primary capital to $650M.
            # Reprints that quote either number are one event, not new alerts.
            if re.search(r"2026", text) and (
                re.search(r"\b150\s*(?:m|million)\b", text, re.I)
                or re.search(r"\b650\s*(?:m|million)\b", text, re.I)
            ):
                return "ayar|funding|2026-primary-650m"
            suffix = "-".join(money) if money else "generic"
            return f"ayar|funding|{suffix}"
        if re.search(r"wiwynn", text, re.I) and re.search(r"invest|strategic", text, re.I):
            return "ayar|wiwynn|strategic-investment"
        if re.search(r"nvlink fusion", text, re.I):
            return "ayar|nvlink-fusion|ecosystem"
        if re.search(r"high[- ]volume manufacturing|volume production|mass production|customer deployment|shipments?", text, re.I):
            return "ayar|hvm|production-deployment"
        if re.search(r"customer sampling|qualification|validation", text, re.I):
            return "ayar|customer-validation"

    if company == "Marvell" and re.search(r"celestial ai|photonic fabric", text, re.I):
        if re.search(r"completed? (?:the )?acquisition|acquisition (?:is )?complete|closes? (?:the )?acquisition|acquires? celestial", text, re.I):
            return "marvell|celestial|acquisition-complete"
        if re.search(r"revenue|run[- ]?rate|guidance|fiscal 2028|fy28|fiscal 2029|fy29", text, re.I):
            # Marvell's original acquisition guidance: H2 FY28 revenue start,
            # $500M annualized run-rate in Q4 FY28 and $1B in Q4 FY29.
            old_v1 = (
                (re.search(r"(?:fiscal\s*)?2028|fy28", text, re.I) and re.search(r"\b500\s*(?:m|million)\b", text, re.I))
                or (re.search(r"(?:fiscal\s*)?2029|fy29", text, re.I) and re.search(r"\b1\s*(?:b|billion)\b", text, re.I))
            )
            if old_v1:
                return "marvell|celestial|revenue-guidance|v1"
            suffix = "-".join(money) if money else re.sub(r"[^a-z0-9]+", "-", text)[:80].strip("-")
            return f"marvell|celestial|revenue-guidance|{suffix or 'generic'}"
        if re.search(r"production|shipment|mass production|volume production", text, re.I):
            return "marvell|celestial|production-shipment"
        if re.search(r"customer|design win|qualification|validation|milestone", text, re.I):
            return "marvell|celestial|customer-validation"

    structure_key = structural_story_key(company, title)
    if structure_key:
        return structure_key

    if company == "US Optical Policy":
        if optical_policy_is_pending(title):
            return "us-optical-policy|fcc|proposal"
        if re.search(r"senate|congress|bill|legislation|national security systems?", text, re.I):
            if re.search(r"signed|enacted|becomes? law", text, re.I):
                return "us-optical-policy|congress|enacted"
            if re.search(r"pass(?:es|ed)?", text, re.I):
                return "us-optical-policy|congress|passed"
            return "us-optical-policy|congress|bill"
        if re.search(r"effective|takes? effect|implementation date", text, re.I):
            return "us-optical-policy|fcc|effective"
        if re.search(r"final rule|finaliz(?:e|es|ed|ing)|adopt(?:s|ed)?", text, re.I):
            return "us-optical-policy|fcc|final"
        if re.search(r"proposed rule|rulemaking|notice|comment|draft|consider", text, re.I):
            return "us-optical-policy|fcc|proposal"
        if re.search(r"3\.2\s*t|65\s*%|75\s*%|domestic content|buy american|exempt", text, re.I):
            parts = []
            if re.search(r"3\.2\s*t", text, re.I):
                parts.append("3.2t")
            if re.search(r"65\s*%", text, re.I):
                parts.append("65")
            if re.search(r"75\s*%", text, re.I):
                parts.append("75")
            if re.search(r"domestic content|domestic end product|buy american", text, re.I):
                parts.append("domestic")
            if re.search(r"exempt", text, re.I):
                parts.append("exemption")
            return "us-optical-policy|fcc|content-scenario|" + "-".join(parts or ["generic"])
        return None

    if company in {"AXT", "InP Supply Chain"} and re.search(r"\binp\b|indium phosphide", text, re.I):
        if re.search(r"export licen[cs]e|restriction|china", text, re.I):
            return "axt|inp|export-policy"
        if re.search(r"shortage|tight|capacity|expand|substrate", text, re.I):
            return "axt|inp|capacity-shortage"

    if company == "Coherent" and "photonlink" in text:
        if re.search(r"customer engagements?|long[- ]term(?:\s+\w+){0,6}\s+agreements?|anchor customers?|design win|secures?.{0,60}agreements?", text, re.I):
            return "coherent|photonlink|customer-contract"
        if re.search(r"content opportunity|content per|100\s*tbps|15,?000", text, re.I):
            return "coherent|photonlink|content-value"
        if re.search(r"chip[- ]to[- ]chip", text, re.I):
            return "coherent|photonlink|chip-to-chip"
        if re.search(r"specialty fibers?|polarization[- ]maintaining|mode[- ]matching|multicore fibers?", text, re.I):
            return "coherent|photonlink|specialty-fiber"
        if re.search(r"\binp\b.*(?:capacity|expand)|(?:capacity|expand).*\binp\b", text, re.I):
            return "coherent|photonlink|inp-capacity"
        if re.search(r"revenue|guidance|mass production|volume production|shipments?|production ramp|ramp(?:ing)?", text, re.I):
            return "coherent|photonlink|commercial-ramp"
        return "coherent|photonlink|launch"
    return None


# CPO packaging / OCS switching / NPO connector placement are three different
# architectures. A common optical keyword is not proof of the same customer or PO.
NEW_STRUCTURE_AXES = {"OCS Optical Circuit Switching", "Huawei OPEN NPO"}
OCS_PRIMARY_SOURCES = {
    "Open Compute Project", "OCP", "NVIDIA Newsroom", "NVIDIA Blog",
    "NVIDIA", "Lumentum", "iPronics", "Lumotive", "nEye", "HUBER+SUHNER",
    "POLATIS", "Google", "Google Cloud", "Microsoft",
    "OCP Foundation", "Open Compute Project Foundation",
}
NPO_PRIMARY_SOURCES = {
    "Huawei", "华为", "Huawei Cloud", "华为云", "Huawei Computing",
    "Open AI Infra", "Open AI Infra Community", "Global Computing Consortium",
}
STRUCTURAL_PRIMARY_DOMAINS = {
    "opencompute.org", "nvidia.com", "lumentum.com", "ipronics.com",
    "lumotive.com", "neye.com", "huber-suhner.com", "google.com",
    "microsoft.com", "huawei.com", "huaweicloud.com",
    "openaiinfra.org",
}
STRUCTURAL_OPTICS_VERSION = 2

# Only true new milestones may alert. Historical 2025 OCS OCP membership and
# July-2026 NPO MSA launch become baseline. Roadmap numbers are not shipments.
KNOWN_NEW_STRUCTURE_KEYS = {
    "ocs|ocp|founding-2025",
    "huawei|open-npo|msa-initial-2026-07",
}


def meaningful_fau_milestone(title: str) -> bool:
    text = html.unescape(title or "")
    if not re.search(r"\bFAU\b|fiber[- ]array|光纖陣列|光纤阵列", text, re.I):
        return True
    # A repeated general note about coupling being a "bottleneck" is not a
    # new production event. Measured yield/accuracy, real order and acceptance are.
    return bool(re.search(
        r"orders?|bookings?|contract|purchase|shipments?|deliver(?:y|ies)|"
        r"mass production|volume production|yield (?:rises?|improves?|reaches?|hits?|falls?)|"
        r"(?:coupling|insertion) loss.{0,20}\d+(?:\.\d+)?\s*dB|"
        r"test(?:ing)? time.{0,20}\d+(?:\.\d+)?\s*(?:s|seconds?|ms)|"
        r"\d+(?:\.\d+)?\s*%\s*(?:yield|pass)|\d+\s*nm|"
        r"(?:passes?|completes?|wins?) (?:customer )?(?:qualification|validation)|qualified|"
        r"產能|量產|出貨|訂單|驗證完成|认证完成|订单|量产|出货",
        text, re.I
    ))


def _explicit_completion_verb(text: str) -> bool:
    return bool(re.search(
        r"sign(?:s|ed)?|secur(?:es|ed)|awarded|receiv(?:es|ed)|beg(?:ins|an)|"
        r"start(?:s|ed)?|complet(?:es|ed)|shipp(?:ed|ing)|deliver(?:s|ed)|"
        r"deploy(?:s|ed)|installs?|validated|qualif(?:ied|ies)|"
        r"发布|签署|获批|量产开始|正式交付|订单落地|完成",
        text, re.I,
    ))


def _headline_plan_only(text: str) -> bool:
    planned = bool(re.search(
        r"plans? to|expected to|expects? to|aims? to|could|may |will deploy|to deploy|"
        r"targets? |eyes? |prepar(?:es?|ing) to|wants? to|"
        r"seeks? to|mulls?|reportedly|considers?|"
        r"拟|计划|预计|有望|考虑|目标是",
        text, re.I,
    ))
    return planned and not _explicit_completion_verb(text)


def classify_structural_axis(company: str, title: str) -> str | None:
    text = html.unescape(title or "").strip()
    if company in NEW_STRUCTURE_AXES and _headline_plan_only(text):
        return None
    if company == "OCS Optical Circuit Switching":
        # "NVIDIA's CPO Ethernet Photonics" is NOT an optical circuit switch.
        if not re.search(
            r"optical circuit switch(?:ing)?|\bOCS\b.{0,30}\bswitch|\bOCS\b.{0,30}光",
            text, re.I
        ):
            return None
        commercial = bool(re.search(
            r"purchase(?:d|s)?|procure(?:d|ment)?|contracts?|orders?|"
            r"ship(?:ped|ment|ments)|deploy(?:ed|ment|s)?|"
            r"pilot(?:s)?|trial(?:s)?|qualif(?:ied|ication)|"
            r"first customer|customer win|design win|installed|production|"
            r"采购|订单|部署|交付|量产|客户",
            text, re.I,
        ))
        standard = bool(re.search(
            r"ratif(?:y|ied)|published? spec(?:ification)?|"
            r"interoperab|standards? release|approved? spec|"
            r"protocol revision|specification v\d|"
            r"互操作|标准发布|规格发布",
            text, re.I,
        ))
        if commercial:
            return "OCS 고객·주문·배치"
        if standard:
            return "OCS 표준·상호운용성"
        return None

    if company == "Huawei OPEN NPO":
        if not re.search(r"\bNPO\b|near[- ]packag(?:e|ed) optics|近封装光学", text, re.I):
            return None
        if not re.search(r"Huawei|华为|OPEN NPO", text, re.I):
            return None
        if re.search(
            r"customer (?:order|contract|acceptance)|"
            r"purchase order|commercial deploy|mass production|volume production|"
            r"production shipments?|manufacturing ramp|"
            r"订单|采购合同|客户导入|客户验证|规模部署|量产|出货|交付",
            text, re.I
        ):
            return "NPO 고객·양산·계약"
        if re.search(
            r"(?:final|updated?|revis(?:ed|ion)|approved?|ratif(?:ied|y)|published?|released?)"
            r".{0,60}(?:MSA|spec(?:ification)?|standard|interop)|"
            r"(?:MSA|spec(?:ification)?|standard|interop).{0,60}"
            r"(?:final|updated?|revis(?:ed|ion)|approved?|ratif(?:ied|y)|published?|released?)|"
            r"标准发布|标准修订|互操作测试|多源协议升级|标准升级|"
            r"(?:MSA|多源协议).{0,30}(?:2\.0|v2|第二版|修订版).{0,20}(?:发布|获批|发布通过)|"
            r"(?:发布|批准).{0,20}(?:MSA|多源协议).{0,20}(?:2\.0|v2|第二版)",
            text, re.I
        ):
            return "NPO 표준 제·개정"
        if re.search(r"new (?:member|partner|signator)|新增成员|新成员加入", text, re.I):
            return "NPO 공급사·생태계 확대"
        return None
    return None


def structural_stage(company: str, category: str, title: str) -> str:
    if category in {"OCS 고객·주문·배치", "NPO 고객·양산·계약"}:
        if re.search(r"mass production|volume production|shipments?|deployed|deployment|量产|出货|部署", title, re.I):
            return "상용 공급·배치 주장"
        return "고객검증·수주 주장"
    if category in {"OCS 표준·상호운용성", "NPO 표준 제·개정"}:
        return "표준화·상호운용성"
    if category == "NPO 공급사·생태계 확대":
        return "표준 생태계 참여"
    return stage_for(title)


def _is_official_structural_source(item: dict) -> bool:
    company = item.get("company") or ""
    name = normalize_text(item.get("source") or "").lower()
    primary = OCS_PRIMARY_SOURCES if company == "OCS Optical Circuit Switching" else NPO_PRIMARY_SOURCES
    if not any(name == a.lower() for a in primary):
        return False
    address = normalize_text(item.get("source_url") or "")
    host = urllib.parse.urlparse(address).hostname or ""
    # A claimed source name alone is not sufficient for a confirmed official
    # story; validate the publisher's actual source domain.
    return any(host == domain or host.endswith("." + domain) for domain in STRUCTURAL_PRIMARY_DOMAINS)


def credible_structural_source(item: dict, all_items: list[dict]) -> bool:
    company = item.get("company") or ""
    if company not in NEW_STRUCTURE_AXES:
        return True
    name = normalize_text(item.get("source") or "").lower()
    if _is_official_structural_source(item):
        return True
    # A third-party headline about NVIDIA OCS deployment / Huawei mass
    # production is not automatically a verified shipment. Require a second
    # independent recognized source describing the *same* event.
    return any(
        other is not item
        and other.get("company") == company
        and normalize_text(other.get("source") or "").lower() != name
        and source_priority(other.get("source") or "") >= 65
        and (
            same_underlying_story(other, item)
            and not same_article_identity(other, item)
        )
        for other in all_items
    )


def evidence_label(item: dict) -> str:
    company = item.get("company")
    if company not in NEW_STRUCTURE_AXES:
        return "공식 확인 수준은 원문별 재검증 필요"
    if _is_official_structural_source(item):
        return "당사자·표준단체 발표 — 계약·양산은 문구별 구분"
    return "독립된 신뢰매체 교차확인 — 공식 계약·양산 여부 별도 확인"


def structural_story_key(company: str, title: str) -> str | None:
    text = html.unescape(title or "").lower()
    if company == "OCS Optical Circuit Switching":
        if re.search(r"ocp|open compute project", text, re.I) and re.search(r"launch|establish|form", text, re.I) and re.search(r"2025|initial|founding", text, re.I):
            return "ocs|ocp|founding-2025"
    if company == "Huawei OPEN NPO":
        if re.search(r"msa|multi[- ]source agreement|多源协议", text, re.I) and not re.search(
            r"2\.0|revision|升级|修订|update|revised|ratif(?:ied|y)|新版|new version",
            text, re.I
        ) and re.search(r"launch|first|inaugural|发起|启动|首个|initial|initially|publish|releas", text, re.I):
            return "huawei|open-npo|msa-initial-2026-07"
    return None



# An SEC warrant vesting threshold is not an unconditional purchase order.
# The Oct-19 3M/Amazon 8-K and TrendForce Oct-19 fiber report, plus Taihan's
# Feb/June purchase orders, are pre-existing reference events, not fresh alerts.
NEW_INFRA_PRIMARY_HOSTS = {
    AMAZON_EBO_COMPANY: {
        "sec.gov", "investors.3m.com", "3m.com", "news.3m.com",
        "amazon.com", "aboutamazon.com", "microsoft.com",
    },
    FIBER_SPOT_COMPANY: {"trendforce.com", "trendforce.com.tw", "trendforce.cn"},
    TAIHAN_CABLE_COMPANY: {
        "taihanfiber.com", "dart.fss.or.kr", "kind.krx.co.kr",
    },
}
NEW_INFRA_TRUSTED_DOMAINS = {
    "reuters.com", "bloomberg.com", "wsj.com", "barrons.com",
    "newsis.com", "yonhapnews.co.kr", "yna.co.kr", "etnews.com",
    "digitimes.com", "datatooza.com", "trendforce.com",
    "investors.3m.com", "3m.com", "kind.krx.co.kr", "sec.gov",
}


def new_infra_milestone(company: str, title: str) -> tuple[str, str, str] | None:
    t = html.unescape(title or "").strip()
    low = t.lower()
    if company == AMAZON_EBO_COMPANY:
        if not re.search(r"(?:\b3m\b|3m company|쓰리엠)", t, re.I):
            return None
        if re.search(r"\bamazon\b|\baws\b|아마존", t, re.I):
            if not re.search(r"optical|data ?cent(?:er|re)|connect|warrant|vesting|sales|purchase|"
                             r"광연결|광통신|주식매수권|데이터센터", t, re.I):
                return None
            # A specific 3M/Amazon announcement dated Oct 19, 2026:
            # 3,162,015 shares at $164.89, 85% contingent on $6bn actual spend.
            # Use this as history, not a $6bn confirmed backlog.
            if re.search(r"vest(?:ed|ing)?|warrant|주식매수권", t, re.I):
                if re.search(r"(?:has|have|fully|now|already).{0,35}vest(?:ed)?|"
                             r"vest(?:ed)? after (?:actual )?payments?|"
                             r"(?:paid|spent|achieved|reached).{0,40}"
                             r"(?:\$|us\$)?\s*\d+(?:\.\d+)?\s*(?:bn|billion)|"
                             r"권리확정 완료|누적 구매액.{0,10}달성", t, re.I) \
                   and not re.search(r"would|if |subject to|once |until |"
                                     r"up to|could|may |conditional|기준|조건", t, re.I):
                    amount = re.search(r"(?:\$|us\$)\s*\d+(?:\.\d+)?\s*(?:bn|billion|million|m)\b", t, re.I)
                    suffix = re.sub(r"\s+", "", amount.group(0)).lower() if amount else "undisclosed"
                    return ("3M·Amazon 구매 실적·권리확정", "실제 누적 구매액·권리확정 공시", "3m|amazon|warrant-vested|" + suffix)
                return ("3M·Amazon 주식매수권 계약", "2026년 10월 공시, 구매액 기준이지 확정 수주가 아님", "3m|amazon|2026-10-19-warrant-v1")
            if re.search(r"(?:new|additional|incremental|follow[- ]on|신규|추가).{0,55}"
                         r"(?:purchase order|contract|delivery|supply agreement|공급계약|발주|납품)|"
                         r"(?:purchase order|contract|delivery|공급계약|발주).{0,55}"
                         r"(?:new|additional|incremental|추가)", t, re.I) and not re.search(
                         r"would|plans?|expected|forecast|proposal|예정|전망|검토",t,re.I):
                return ("3M·Amazon 광연결 추가 계약·출하", "기존 주식매수권과 분리한 후속 실물 구매·인도", 
                        "3m|amazon|incremental|" + hashlib.sha256(low.encode()).hexdigest()[:16])
            return ("3M·Amazon 주식매수권 계약", "기존 2026년 상업관계·행사조건 발표", "3m|amazon|2026-10-19-warrant-v1")
        if re.search(r"microsoft|azure|마이크로소프트",t,re.I) and re.search(
            r"expanded beam|EBO|optical ferrule|광연결",t,re.I):
            if re.search(r"new order|new shipment|additional contract|추가 수주|추가 공급",t,re.I):
                return ("3M·Microsoft EBO 추가 납품", "확정 후속 구매·실제 출하 변화", 
                        "3m|microsoft|additional|" + hashlib.sha256(low.encode()).hexdigest()[:16])
            return ("3M·Microsoft 기존 EBO 협력", "2026년 7월 최초 공식 협력", "3m|microsoft|2026-07-15-ebo")
        return None

    if company == FIBER_SPOT_COMPANY:
        if not re.search(r"optical fiber|optic fiber|fibre|fiber preform|光纖|光纤|"
                         r"광섬유|광케이블|모재", t,re.I):
            return None
        if not re.search(r"spot|price|shortage|deficit|supply|capacity|inventory|preform|"
                         r"현물|가격|공급|재고|수요|短缺|缺口|報價|报价|產能", t,re.I):
            return None
        if re.search(r"trendforce|集邦",t,re.I) and (
            (re.search(r"2028",t) and re.search(r"spot|shortag|缺口|短缺|공급|가격|報價",t,re.I))
            or re.search(r"(?:180\s*million|1[,.]?8\s*億|1억8천|5(?:\.\d+)?[- ]?fold)",t,re.I)
        ) and not re.search(r"revis(?:e|ed|ion)|update(?:d)? forecast|raises? (?:its )?forecast|"
                            r"new (?:report|estimate)|상향|하향|수정 전망",t,re.I):
            return ("TrendForce 광섬유 현물·공급 부족", "2026년 10월 19일 기존 보고서, 전망과 계약판매단가 구분",
                    "fiber|trendforce|2026-10-19-spot-shortage")
        # Do not mislabel a price quote as a confirmed contract ASP.
        if re.search(r"revis(?:e|ed|ion)|new price|updated? quote|actual spot|"
                     r"raises? (?:its )?forecast|가격.{0,15}수정|새 현물가격|가격 상승",t,re.I):
            return ("광섬유 현물가격·공급 전망 변경", "신규 가격·부족량·재고·생산능력 전망 변경",
                    "fiber|spot-change|" + hashlib.sha256(low.encode()).hexdigest()[:16])
        if re.search(r"new (?:capacity|preform plant|factory)|new supply agreement|"
                     r"long[- ]term (?:supply|agreement)|capacity expansion|"
                     r"신규 설비|증설 확정|장기 공급계약",t,re.I):
            return ("광섬유·모재 증설·장기계약", "실제 계약·공장·납기·생산능력 변화",
                    "fiber|capacity-order|" + hashlib.sha256(low.encode()).hexdigest()[:16])
        return None

    if company == TAIHAN_CABLE_COMPANY:
        if not re.search(r"대한광통신|TAIHAN FIBEROPTICS|TFO AMERICA",t,re.I):
            return None
        if not re.search(r"광케이블|광섬유|optical fiber|fiber[- ]optic|"
                         r"864\s*심|864[- ]?fiber|초고심수|UHC|AI 데이터센터",t,re.I):
            return None
        if re.search(r"2026.{0,15}(?:2월|02월)|1차.{0,40}(?:계약|수주|확보)",t,re.I):
            return ("대한광통신 미국향 1차 수주", "2026년 2월 기존 공급계약", "taihan|2026-02-first-order")
        if re.search(r"2차|second|2nd",t,re.I):
            if re.search(r"실제.{0,10}(?:납품|출하|선적)|공급\s*개시|납품\s*시작|출하\s*개시|"
                         r"선적\s*개시|began shipment|begins delivering|commenced deliveries",t,re.I) \
               and not re.search(r"예정|계획|will |expected|목표|전망",t,re.I):
                return ("대한광통신 미국향 2차 실제 출하", "2차 공급계약과 별도인 실제 제품 인도 개시",
                        "taihan|2026-09-second-shipment")
            return ("대한광통신 미국향 2차 계약", "2026년 6월 약 355억원 기존 계약·미인도분 분리",
                    "taihan|2026-06-second-contract")
        if re.search(r"3차|third|3rd",t,re.I) and re.search(r"공급계약|수주|purchase order|contract",t,re.I):
            return ("대한광통신 미국향 3차 수주", "기존 1·2차 공급과 독립된 신규 계약",
                    "taihan|third-order|" + hashlib.sha256(low.encode()).hexdigest()[:16])
        if re.search(r"인수검사|검수완료|재주문|추가 수주|매출 인식|acceptance|invoice",t,re.I):
            return ("대한광통신 미국향 검수·매출", "고객 인수·정산·반복계약 관련 변화",
                    "taihan|acceptance|" + hashlib.sha256(low.encode()).hexdigest()[:16])
        return None
    return None



def verify_taihan_original_report() -> tuple[bool, str]:
    # Directly check the original report quoting Taihan's company spokesperson.
    # This is firsthand press reporting, not an audited revenue filing.
    try:
        req=urllib.request.Request(
            TAIHAN_DIRECT_REPORT_URL,
            headers={"User-Agent":"Mozilla/5.0 (compatible; optics-watch/1.0)",
                     "Accept-Language":"ko-KR,ko;q=0.9"},
        )
        with urllib.request.urlopen(req,timeout=12) as response:
            page=response.read(1_200_000).decode("utf-8",errors="replace")
        body=normalize_text(html.unescape(re.sub(r"<[^>]+>"," ",page)))
        required=("대한광통신","864심","355억원","9월","출하","10월","매출","TFO")
        if not all(token in body for token in required):
            return False, "기사 내용 검증 실패 — 납품 확정 알림 보류"
        return True, "원문 직접 열람·회사 관계자 9월 출하 취재 확인(분기 실적 공시는 별도)"
    except Exception as exc:
        return False, f"원문 직접 열람 실패: {type(exc).__name__}"


def new_infra_official_source(item: dict) -> bool:
    company=item.get("company")
    host=urllib.parse.urlparse(normalize_text(item.get("source_url") or "")).hostname or ""
    src=normalize_text(item.get("source") or "").lower()
    return bool(
        company in NEW_INFRA_PRIMARY_HOSTS
        and any(host==d or host.endswith("."+d) for d in NEW_INFRA_PRIMARY_HOSTS[company])
        and (
            (company==AMAZON_EBO_COMPANY and re.search(r"\b3m\b|amazon|microsoft|sec",src,re.I))
            or (company==FIBER_SPOT_COMPANY and re.search(r"trendforce|集邦",src,re.I))
            or (company==TAIHAN_CABLE_COMPANY and re.search(r"대한광통신|taihan|전자공시|금융감독원|kind|krx",src,re.I))
        )
    )


def new_infra_evidence_verified(item: dict, candidates: list[dict]) -> bool:
    company=item.get("company")
    if company not in NEW_OPTICAL_INFRA_SCOPES:
        return True
    if company == TAIHAN_CABLE_COMPANY and item.get("firsthand_report_verified") is True:
        event=new_infra_milestone(company,item.get("title") or "")
        return bool(event and event[2] == "taihan|2026-09-second-shipment")
    if new_infra_official_source(item):
        return True
    key=new_infra_milestone(company,item.get("title") or "")
    if not key:
        return False
    # Require 2 independent, credible publishers; multiple Google translations
    # of the same domain do NOT create fake corroboration.
    domains=set()
    for other in candidates:
        if other.get("company")!=company:
            continue
        other_event=new_infra_milestone(company,other.get("title") or "")
        if not other_event or other_event[2]!=key[2]:
            continue
        if source_priority(other.get("source") or "")<75:
            continue
        host=urllib.parse.urlparse(other.get("source_url") or "").hostname or ""
        if not any(host==d or host.endswith("."+d) for d in NEW_INFRA_TRUSTED_DOMAINS):
            continue
        domains.add(host.removeprefix("www."))
    return len(domains)>=2

def source_priority(source: str) -> int:
    source = normalize_text(source)
    source_lower = source.lower()
    for name, priority in SOURCE_PRIORITY.items():
        name_lower = name.lower()
        if source_lower == name_lower or name_lower in source_lower:
            return priority
    if re.search(r"simply wall|futu|stockstory|kucoin|marsbit|huoxing|tradingbeats", source, re.I):
        return 5
    return 50





META_COMPANY = "Meta Optical Demand"
META_WATCH_VERSION = 1
META_KNOWN_KEYS = {
    "meta|corning|jan2026-6b-fiber",
    "meta|icecube|oct2026-1024t",
    "meta|tahan|oct2026-shipping",
}
META_PRIMARY_DOMAINS = {
    "engineering.fb.com", "about.fb.com", "datacenters.atmeta.com",
    "meta.com", "corning.com", "coherent.com", "lumentum.com",
    "sec.gov", "opencompute.org", "nvidia.com", "broadcom.com",
}
META_VENDORS = r"Corning|Lumentum|Coherent|Eoptolink|Zhongji|Innolight|Dongshan|Cambridge (?:Industries|Photonics|Technology)"


def meta_milestone(title: str) -> tuple[str, str, str] | None:
    text = html.unescape(title or "")
    if not re.search(r"\bmeta\b|\bfacebook\b", text, re.I):
        return None
    if not re.search(r"optical|fiber|fibre|photonics|transceiver|"
                     r"\b800\s*G\b|\b1[.,]?6\s*T\b|\bNPO\b|\bCPO\b|"
                     r"\bIceCube\b|\bTahan\b|102[.,]?4\s*T\b",text,re.I):
        return None
    if re.search(r"expert discussion|rumou?r|anonymous|unverified|"
                 r"850\s*W\b|1[,.]?810\s*W\b|"
                 r"62\s*:\s*32|57\s*:\s*41",text,re.I):
        return None
    low=text.lower()
    if "corning" in low and re.search(r"\$?\s*6\s*(?:billion|bn|b)\b",low,re.I):
        return ("메타·코닝 광섬유 계약","2026년 1월 최대 60억 달러 계약, 신규 MPO 주문 아님",
                "meta|corning|jan2026-6b-fiber")
    if "icecube" in low and re.search(r"102[.,]?4\s*t|128\s*[x×]\s*800\s*g",low,re.I):
        return ("메타 IceCube 스위치 사양","2026년 10월 102.4Tbps·128×800G, 광모듈 구매량과 별개",
                "meta|icecube|oct2026-1024t")
    if "tahan" in low and re.search(r"shipp|ship[s]?|51[.,]?2\s*t",low,re.I):
        return ("메타 Tahan 스위치","2026년 10월 스위치 출하, 광모듈 PO와 구분",
                "meta|tahan|oct2026-shipping")
    # Published targets and conditional FCC hedges are not actual placements.
    if re.search(r"would |may |might |could |plans? (?:to|NPO|CPO|deploy|deployment)|expects? to|"
                 r"expected |reportedly|forecast|2029[- –]2030|"
                 r"if (?:a |the )?ban",text,re.I) and not re.search(
                 r"has (?:signed|awarded|deployed|shipped|qualified)|"
                 r"signed (?:a |the )?(?:contract|agreement)|"
                 r"began commercial deployment",text,re.I):
        # Alert on an actual FIRST-PARTY date change as a roadmap, not
        # a deployment. Anonymous FCC-ban scenarios remain excluded.
        roadmap = re.search(r"\b(202[7-9]|203\d)(?:[-–](202[7-9]|203\d))?\b", text)
        technology = re.search(r"\bNPO\b|\bCPO\b", text, re.I)
        contingency = re.search(r"\bif\b|contingency|scenario|rumou?r|reportedly|speculat", text, re.I)
        if roadmap and technology and not contingency:
            years = roadmap.group(1) + ("-" + roadmap.group(2) if roadmap.group(2) else "")
            return ("메타 NPO·CPO 공식 도입 일정", "공식 로드맵 변경·아직 실제 양산/배치 아님",
                    f"meta|roadmap|{technology.group(0).lower()}|{years}")
        return None
    vendor=re.search(META_VENDORS,text,re.I)
    gen=re.search(r"\b800\s*G\b|\b1[.,]?6\s*T\b",text,re.I)
    if vendor and re.search(r"sign(?:s|ed) (?:a |the )?(?:supply )?(?:agreement|contract)|"
                            r"awards? (?:a |the )?(?:contract|order)|"
                            r"select(?:s|ed)|design win|"
                            r"qualif(?:ied|ies|ication)|certif(?:ied|ies|ication)|"
                            r"has (?:shipped|delivered)|commercial shipment",text,re.I):
        name=re.sub(r"[^a-z0-9]+","-",vendor.group(0).lower()).strip("-")
        stage="qualified" if re.search(r"qualif|certif",text,re.I) else (
            "shipping" if re.search(r"shipp|deliver",text,re.I) else "contract"
        )
        speed=gen.group(0).lower().replace(" ","") if gen else "unspecified"
        return ("메타 광모듈 공급계약·인증","실제 계약·검증·출하 단계 구분",
                f"meta|vendor|{name}|{speed}|{stage}")
    if re.search(r"\bCPO\b|\bNPO\b",text,re.I) and re.search(
            r"has (?:deployed|installed|qualified)|"
            r"begins? (?:commercial )?deployment|starts? volume production",
            text,re.I):
        tech="npo" if re.search(r"\bNPO\b",text,re.I) else "cpo"
        return ("메타 NPO·CPO 실제 도입","확정 배치·고객 인증·양산 단계",
                f"meta|{tech}|deploy")
    if re.search(r"has (?:stockpiled|secured|increased).{0,45}"
                 r"(?:optical |transceiver )?(?:modules?|inventory)|"
                 r"inventory.{0,25}(?:exceeds|reaches)\s*(?:six|6)\s*months",text,re.I):
        return ("메타 광모듈 재고 확보","실제 재고 확보·비상계획과 구분",
                "meta|inventory|confirmed")
    return None


def meta_official_source(item: dict) -> bool:
    name=(item.get("source") or "").lower()
    host=(urllib.parse.urlparse(item.get("source_url") or "").hostname or "").lower()
    return bool(
        re.search(r"\bmeta\b|facebook|corning|coherent|lumentum|"
                  r"open compute project|nvidia|broadcom",name,re.I)
        and any(host==d or host.endswith("."+d) for d in META_PRIMARY_DOMAINS)
    )


def meta_verified(item: dict) -> bool:
    if item.get("company") != META_COMPANY:
        return True
    # One anonymous thread or syndicated estimates are insufficient to
    # establish Meta customer shares, supplier awards or NPO/CPO rollouts.
    return bool(meta_milestone(item.get("title") or "") and meta_official_source(item))


def meta_anonymous_rumor(title: str) -> bool:
    t=html.unescape(title or "")
    return bool(re.search(r"\bmeta\b",t,re.I) and re.search(
        r"expert discussion|850\s*W\b|1[,.]?810\s*W\b|"
        r"62\s*:\s*32|57\s*:\s*41",t,re.I
    ))


LITE_CAPACITY_COMPANY = "Lumentum Supply & Capacity"
LITE_SUPPLY_VERSION = 3
# Context, not new triggers: NVIDIA's March-2026 investment and April
# Bloomberg horizon (on track to sell out 2028 capacity) are historical.
LITE_PRIOR_KEYS = {
    "lumentum|booking-horizon|2028",
    "lumentum|booking-horizon|2027",
    "lumentum|nvidia|equity-2b-march-2026",
    # First interview's 2029 booking statement was already transmitted and
    # stored, so a query expansion cannot re-announce it as new capacity.
    "lumentum|booking-horizon|2029",
}
LITE_VERIFIED_ORIGIN_DOMAINS = {
    "bloomberg.com", "bloomberglaw.com", "lumentum.com",
    "sec.gov", "reuters.com", "japantimes.co.jp",
}
LITE_REPRINT_ORIGINS = {"japantimes.co.jp", "finance.yahoo.com"}


def is_lumentum_subject(title: str) -> bool:
    text = html.unescape(title or "")
    # Lumen Technologies/LUMN is NOT Lumentum Holdings/LITE.
    return bool(re.search(
        r"\blumentum\b|\bHurlston\b|ルメンタム|鲁门特姆|卢门特姆|"
        r"光迅科技.{0,20}LITE", text, re.I
    ))


def lite_supply_event(title: str) -> tuple[str, str, str] | None:
    text = html.unescape(title or "")
    low = text.lower()
    if not is_lumentum_subject(text):
        return None
    if is_noise(text):
        return None
    optical = bool(re.search(
        r"optics?|optoelectronics?|photonics?|laser|ai server|"
        r"datacenter|data center|indium phosphide|InP|"
        r"光器件|光电|光通信|光學|光学|光部品|"
        r"\bCPO\b|\bEML\b|Hurlston", text, re.I
    ))
    if not optical:
        return None

    # Customers starting to reserve 2030 supply are not proof 2030 output
    # is sold out, shipped or recognized as revenue.
    reservation_2030 = re.search(
        r"(?:customers?|hyperscalers?).{0,90}(?:lock(?:ing|ed)?\s+in|reser(?:ve|ving|ved)|book(?:ing|ed)?).{0,70}(?:orders?|capacity|slots?).{0,35}\b2030\b|"
        r"(?:orders?|capacity|slots?).{0,50}\b2030\b.{0,60}(?:reser(?:ve|ving|ved)|lock(?:ing|ed)?\s+in)",
        text, re.I,
    )
    # Booking horizon is a capacity / demand statement; it is not recognized
    # product sales or guaranteed contracted revenue.
    horizon = re.search(r"(?<!\d)(202[7-9]|203\d)(?!\d)", text)
    booked = bool(re.search(
        r"sold[- ]?out|sell[- ]?out|fully (?:sold|booked|allocated)|capacity (?:sold|booked)|"
        r"orders? (?:booked|through)|booked (?:until|through|into)|"
        r"售罄|全部卖光|售完|ほぼ完売|完売|完판|완판", text, re.I
    ))
    commentary_only = bool(re.search(
        r"on track|may |might |could |expects? to|plans? to|"
        r"project(?:s|ed)?|will be|forecast|预计|予想|예상|전망", text, re.I
    ))
    if booked and horizon:
        year = horizon.group(1)
        if year == "2028" and commentary_only:
            return ("루멘텀 과거 2028년 예약 전망", "기존 2028년 전망·미확정", "lumentum|booking-horizon|2028")
        return (
            "루멘텀 AI 광부품 생산능력 예약",
            "CEO 인터뷰·생산능력 판매예약 주장(매출 인식 전)",
            f"lumentum|booking-horizon|{year}",
        )

    if reservation_2030:
        return (
            "루멘텀 2030년 고객 생산능력 선점",
            "고객의 미래 물량 예약 시작(2030년 전량 완판·확정매출 아님)",
            "lumentum|customer-reservation|2030",
        )

    unmet = bool(re.search(
        r"cannot meet|unable to meet|can't meet|won't (?:be able|meet)|"
        r"demand (?:gap|shortfall|unmet)|unmet demand|supply shortfall|"
        r"无法满足|不能满足|未能满足|수요 미충족|공급 부족", text, re.I
    ))
    pct = re.search(r"(?<!\d)(\d{1,3})(?:\.\d+)?\s*(?:%|percent|％)(?!\d)", text, re.I)
    if unmet and pct:
        yr = horizon.group(1) if horizon else "year-not-specified"
        # Percentages apply to distinct products, never company-wide output.
        return (
            "루멘텀 제품별 수요 미충족률",
            f"일부 제품군 수요 부족 {pct.group(1)}% · 기준 {yr} · 회사 전체 비율 아님",
            f"lumentum|demand-gap|{yr}|{pct.group(1)}",
        )

    japan = bool(re.search(
        r"Japan|Tokyo|Sagamihara|Takao|日本|東京|相模原|高尾|일본|도쿄", text, re.I
    ))
    expansion = bool(re.search(
        r"expan|capacity|factory|fab|plant|manufactur|invest|capex|"
        r"생산능력|설비투자|공장|増産|工場|扩产|擴產", text, re.I
    ))
    if japan and expansion:
        size = re.search(r"\b(?:12[- ]fold|12\s*times|twelvefold|12倍|12배)\b", text, re.I)
        amount = re.search(
            r"(?:US\$|\$|USD\s*)\s*350\s*(?:million|mn|m)\b|"
            r"\b350\s*million\b|3\.5\s*億ドル|3억\s*5[,\s]*000만\s*달러",
            text, re.I
        )
        paid = bool(re.search(
            r"spent|completed investment|capital expenditures (?:made|paid)|"
            r"already invested|投資完了|집행 완료", text, re.I
        ))
        if amount:
            return (
                "루멘텀 일본 증설 투자 규모",
                "집행 완료" if paid else "일본 증설투자 계획·금액 보도(집행 미확인)",
                "lumentum|japan-capex|350m|" + ("spent" if paid else "planned"),
            )
        if size:
            return (
                "루멘텀 일본 공장 생산능력",
                "공장 생산능력 12배 관련 발언·설비별 확인 필요",
                "lumentum|japan-fab-capacity|12x",
            )
        if re.search(r"commissioned|opened|ramped|production began|output starts|正式投產|正式量產",text,re.I):
            return (
                "루멘텀 일본 실제 생산능력 증설",
                "공장 양산 개시·실제 생산량 확인",
                "lumentum|japan-fab|operational|" + (horizon.group(1) if horizon else "undated"),
            )

    costsharing = bool(re.search(
        r"hyperscalers?.{0,100}(?:shar(?:e|ing)|co[- ]?financ|fund|"
        r"prepay|offset|underwrit).{0,100}(?:capex|capital expenditure|"
        r"investment|factory|expansion)|"
        r"(?:capex|capital expenditure).{0,100}(?:cost[- ]?sharing|customer[- ]fund|"
        r"hyperscaler|prepay)|"
        r"客户.{0,25}(?:分担|出资).{0,25}(?:资本支出|扩产)|"
        r"고객.{0,30}(?:설비투자|투자비).{0,20}(?:분담|선급)", text,re.I
    ))
    if costsharing:
        achieved = bool(re.search(
            r"received (?:customer )?(?:funds|prepayments?)|"
            r"customer (?:paid|deposited)|payment received|"
            r"capital contributed|입금|지급 완료", text,re.I
        ))
        return (
            "루멘텀 고객 증설비용 분담",
            "고객 선급금 현금 수취 확인" if achieved else "고객 자금 분담 약정/논의·입금 미확인",
            "lumentum|customer-capex-sharing|" + ("cash-received" if achieved else "agreement-or-talks"),
        )

    # M&A intentions / old NVIDIA $2B investment do not become alerts until
    # a new signed binding agreement, acquisition close, or fresh money arrives.
    if re.search(r"acquisition|acquires?|merger|\bM&A\b",text,re.I):
        if re.search(r"agreement signed|definitive agreement|completed acquisition|acquisition closes",text,re.I):
            return ("루멘텀 신사업 인수·확장", "신규 확정 인수계약·종결", "lumentum|new-acquisition|" + key_for(low)[:18])
    return None


def lite_high_quality_source(item: dict, candidates: list[dict]) -> bool:
    if item.get("company") != LITE_CAPACITY_COMPANY:
        return True
    source = normalize_text(item.get("source") or "").lower()
    host = (urllib.parse.urlparse(item.get("source_url") or "").hostname or "").lower()
    firsthand = (
        any(host == d or host.endswith("." + d) for d in LITE_VERIFIED_ORIGIN_DOMAINS)
        and (
            "bloomberg" in source or "lumentum" in source or
            source in {"reuters", "the japan times"}
        )
    )
    if firsthand:
        return True
    # Reprints of one Bloomberg interview are not separate independent sources.
    independent = set()
    milestone = lite_supply_event(item.get("title") or "")
    if not milestone:
        return False
    for other in candidates:
        if other is item or other.get("company") != LITE_CAPACITY_COMPANY:
            continue
        o = lite_supply_event(other.get("title") or "")
        if not o or o[2] != milestone[2]:
            continue
        h = (urllib.parse.urlparse(other.get("source_url") or "").hostname or "").lower().removeprefix("www.")
        if any(h == domain or h.endswith("." + domain) for domain in LITE_VERIFIED_ORIGIN_DOMAINS):
            independent.add(h)
    return len(independent) >= 2


POWER_COMPANY = "AAOI Taiwan Power-to-Production"
POWER_MONITOR_VERSION = 1
POWER_INITIAL_KEY = "aaoi-taiwan|bloom-leadray|epc-announcement-2026-10-07"
POWER_BASELINE_KEYS = {POWER_INITIAL_KEY}
POWER_SOURCES_OFFICIAL = ("bloomenergy.com", "ao-inc.com", "gcs-web.com")
POWER_TRUSTED_MEDIA = (
    "digitimes.com", "technews.tw", "money-link.com.tw",
    "reccessary.com", "udn.com", "ctee.com.tw",
)


def has_actual_aaoi_identity(title: str) -> bool:
    # A Google News query matching the article body does not prove the
    # headline's company is AAOI. Require an actual corporate identifier.
    return bool(re.search(
        r"Applied Optoelectronics|\bAAOI\b|\bAOI\b|"
        r"祥茂光[電电]|Prime World International",
        html.unescape(title or ""), re.I
    ))


def is_aaoi_power_topic(title: str) -> bool:
    text = html.unescape(title or "")
    aaoi = has_actual_aaoi_identity(text)
    taiwan = bool(re.search(r"Taiwan|台灣|台湾|祥茂光[電电]", text, re.I))
    power = bool(re.search(
        r"Bloom Energy|賀喜能源|贺喜能源|Leadray|\bSOFC\b|"
        r"fuel cell|燃料[電电]池|on[- ]site power|現地發電|现场发电|"
        r"electricity supply|power supply|power outage|grid connection|"
        r"(?:電力|电力|供電|供电|發電|发电).{0,25}"
        r"(?:擴廠|扩厂|工廠|工厂|產能|产能)", text, re.I
    ))
    return aaoi and taiwan and power


def power_is_plan(title: str) -> bool:
    text = html.unescape(title or "")
    planned = bool(re.search(
        r"expects? to|expected to|plans? to|scheduled to|aims? to|"
        r"set to|on track to|to be (?:installed|completed|commissioned|energized|operational)|"
        r"will (?:install|deploy|start|complete|begin|commission)|"
        r"anticipated|target(?:s|ing)?|預計|预计|計畫|计划|將於|"
        r"将于|擬|拟|規劃|规划|가동 예정|설치 예정|시운전 예정", text, re.I
    ))
    achieved = bool(re.search(
        r"(?:has|have|was|were) (?:now |already )?(?:been )?"
        r"(?:completed|commissioned|energized|installed)|"
        r"has started commercial operation|has entered operation|"
        r"正式運轉|正式运行|已完成|已投運|"
        r"已投入運轉|驗收完成|验收完成", text, re.I
    ))
    # Do not elevate a future-dated 2027 commissioning headline written in
    # October 2026 to completed generation, even when phrased ambiguously.
    future_year = re.search(r"\b(20\d{2})\b", text)
    future_target = bool(
        future_year and int(future_year.group(1)) > NOW.astimezone(KST).year
        and re.search(r"2027|2028|2029", text)
        and not re.search(r"has commissioned|has entered operation|已投入運轉|正式運轉", text, re.I)
    )
    return (planned or future_target) and not achieved


def power_amount_fingerprint(title: str) -> str:
    text = html.unescape(title or "")
    power = re.search(r"(?<!\d)(\d+(?:\.\d+)?)\s*(MW|kW|兆瓦|千瓦)\b", text, re.I)
    money = re.search(
        r"(?:US\$|NT\$|\$)\s*(\d+(?:[.,]\d+)?)\s*(million|billion|m|bn)?|"
        r"\d+(?:\.\d+)?\s*(?:億元|亿元|萬元|万元)", text, re.I
    )
    suffix = []
    if power:
        suffix.append((power.group(1) + power.group(2)).lower())
    if money:
        suffix.append(re.sub(r"\s+", "", money.group(0)).lower())
    return "-".join(suffix)


def power_milestone(title: str) -> tuple[str, str, str] | None:
    if not is_aaoi_power_topic(title):
        return None
    text = html.unescape(title or "")
    future = power_is_plan(text)
    fingerprint = power_amount_fingerprint(text)
    if re.search(r"delay|postpon|suspend|cancel|延期|延後|推遲|推迟|停電|停电|燃氣不足|天然氣短缺", text, re.I):
        return ("AAOI 현장발전 일정·공급 위험", "지연·취소·연료 공급 역풍", "aaoi-taiwan|power|delay|" + (fingerprint or "event"))
    if re.search(r"subsidy|grant|補助|补助", text, re.I) and re.search(
        r"approved|granted|awarded|核准|核定|獲准|批准", text, re.I
    ) and not re.search(r"applied|application|申請|申请|待審|待审", text, re.I):
        return ("AAOI 현장발전 보조금", "보조금 실제 승인", "aaoi-taiwan|power|grant|" + (fingerprint or "approved"))
    if not future and re.search(
        r"commissioned|commercial operation|energized|power[- ]on|"
        r"正式運轉|正式运行|投入運轉|投入运行|正式發電|正式发电", text, re.I
    ):
        return ("AAOI 현장발전 전원 인가", "실제 전원 인가·가동", "aaoi-taiwan|power|operating|" + (fingerprint or "start"))
    if not future and re.search(
        r"installed|site acceptance|construction completed|"
        r"安裝完成|安装完成|完工驗收|完工验收|驗收完成|验收完成", text, re.I
    ):
        return ("AAOI SOFC 설치·검수", "실제 설치·검수", "aaoi-taiwan|power|inspection|" + (fingerprint or "completed"))
    if not future and re.search(
        r"construction begins|construction starts|breaks ground|"
        r"delivery of fuel cell|設備到貨|设备到货|正式開工|正式开工", text, re.I
    ):
        return ("AAOI SOFC 착공·장비반입", "실제 착공·반입", "aaoi-taiwan|power|construction|" + (fingerprint or "start"))
    if not future and re.search(
        r"gas supply secured|gas connection completed|grid permit granted|"
        r"gas contract signed|供氣完成|供气完成|併網核准|并网核准", text, re.I
    ):
        return ("AAOI 연료·전력 접속", "가스 공급·접속·허가", "aaoi-taiwan|power|gas-grid|" + (fingerprint or "secured"))
    if not future and re.search(
        r"maintenance agreement|service contract|long[- ]term service|"
        r"remote monitoring contract|O&M agreement|stack replacement|"
        r"維運合約|维运合同|長期維護|长期维护|維修合約|维修合同",
        text, re.I
    ):
        return ("AAOI SOFC 유지보수 계약", "장기 유지보수·교체부품·원격관제 계약", "aaoi-taiwan|power|service|" + (fingerprint or "agreement"))
    if future and fingerprint and re.search(
        r"Bloom Energy|賀喜能源|Leadray|\bSOFC\b|fuel cell|燃料[電电]池", text, re.I
    ):
        return ("AAOI SOFC 계획 용량·금액", "계획 수치 공개·실제 계약 검증 전", "aaoi-taiwan|power|planned-terms|" + fingerprint)
    if not future and fingerprint and re.search(
        r"Bloom Energy|賀喜能源|Leadray|\bSOFC\b|fuel cell|燃料[電电]池", text, re.I
    ):
        return ("AAOI 현장발전 용량·계약금액", "실제 규모 또는 금액 공개", "aaoi-taiwan|power|terms|" + fingerprint)
    if not future and re.search(
        r"800G|1\.6T", text, re.I
    ) and re.search(
        r"customer (?:qualification|approved|certification)|"
        r"volume shipments?|production ramp|volume production|"
        r"客戶認證|客户认证|量產|量产|出貨|出货", text, re.I
    ):
        return ("AAOI 전력 확보→출하 검증", "고객 승인·양산·출하", "aaoi-taiwan|power|optics|" + (fingerprint or "production"))
    if re.search(r"Bloom Energy|Leadray|賀喜能源|贺喜能源|SOFC|fuel cell|燃料[電电]池", text, re.I):
        # The October 2026 EPC announcement is planned for Q1 2027, not energized.
        return ("AAOI 현장발전 EPC 추진", "사업 발표·가동 전", POWER_INITIAL_KEY)
    return None


def retain_historical_optics_record(record: dict) -> bool:
    # A short-lived intermediate deploy incorrectly labeled an unrelated
    # Chunghwa Telecom article as AAOI Taiwan power news. Purge it from both
    # seen hashes and story records; never treat it as verified AAOI evidence.
    return not (
        record.get("company") == POWER_COMPANY
        and power_milestone(str(record.get("title") or "")) is None
    )


def same_power_event(a: dict, b: dict) -> bool:
    if a.get("company") != POWER_COMPANY or b.get("company") != POWER_COMPANY:
        return False
    left = power_milestone(a.get("title") or "")
    right = power_milestone(b.get("title") or "")
    return bool(left and right and left[2] == right[2])


def official_power_source(item: dict) -> bool:
    name = normalize_text(item.get("source") or "").lower()
    addr = normalize_text(item.get("source_url") or "")
    host = urllib.parse.urlparse(addr).hostname or ""
    return bool(
        any(n in name for n in ("bloom energy", "applied optoelectronics", "leadray", "賀喜能源"))
        and any(host == d or host.endswith("." + d) for d in POWER_SOURCES_OFFICIAL)
    )


def verified_power_event(item: dict, all_items: list[dict]) -> bool:
    if item.get("company") != POWER_COMPANY:
        return True
    if official_power_source(item):
        return True
    matching = set()
    for row in all_items:
        if not same_power_event(item, row):
            continue
        if source_priority(row.get("source") or "") < 70:
            continue
        host = urllib.parse.urlparse(row.get("source_url") or "").hostname or ""
        if any(host == d or host.endswith("." + d) for d in POWER_TRUSTED_MEDIA):
            matching.add(host.removeprefix("www."))
    return len(matching) >= 2

def _article_title_identity(title: str) -> str:
    value = html.unescape(title or "").lower()
    # Google News commonly appends " - Source" to the headline.
    value = re.sub(r"\s+-\s+[^-]{2,100}$", " ", value)
    value = re.sub(r"[^a-z0-9.\uac00-\ud7a3\u4e00-\u9fff]+", " ", value)
    return " ".join(value.split())


def same_article_identity(a: dict, b: dict) -> bool:
    # One underlying article can be returned by several thematic queries
    # (e.g. FAU coupling under both packaging/test and equipment). It is one
    # new event, not two. Collapse across synthetic company buckets.
    a_link = normalize_text(a.get("link") or "")
    b_link = normalize_text(b.get("link") or "")
    if a_link and b_link and a_link == b_link:
        return True
    a_title = _article_title_identity(a.get("title") or "")
    b_title = _article_title_identity(b.get("title") or "")
    if not a_title or a_title != b_title:
        return False
    a_source = normalize_text(a.get("source") or "").lower()
    b_source = normalize_text(b.get("source") or "").lower()
    return bool(a_source and a_source == b_source)


def _scope_descriptor(item: dict) -> dict:
    return {
        "company": item.get("company"),
        "ticker": item.get("ticker"),
        "category": item.get("category"),
    }


def merge_article_scopes(current: dict, candidate: dict) -> dict:
    # Keep one alert item while preserving every legitimate interpretation axis.
    chosen = dict(candidate if prefer_story_item(candidate, current) else current)
    scopes: list[dict] = []
    seen_scopes: set[tuple[str, str]] = set()
    for source_item in (current, candidate):
        rows = list(source_item.get("related_scopes") or []) + [_scope_descriptor(source_item)]
        for row in rows:
            company = str(row.get("company") or "")
            category = str(row.get("category") or "")
            key = (company, category)
            if not company or not category or key in seen_scopes:
                continue
            seen_scopes.add(key)
            scopes.append({
                "company": company,
                "ticker": row.get("ticker"),
                "category": category,
            })
    chosen["related_scopes"] = scopes
    return chosen


def same_underlying_story(a: dict, b: dict) -> bool:
    if a.get("company") != b.get("company"):
        # Equal, namespaced event identities are valid across thematic scopes.
        # Keep each same-scope specialist's checks below unchanged.
        a_key = canonical_story_key(a.get("company", ""), a.get("title", ""))
        b_key = canonical_story_key(b.get("company", ""), b.get("title", ""))
        return bool(a_key and b_key and a_key == b_key)
    if a.get("company") in NEW_OPTICAL_INFRA_SCOPES:
        ea = new_infra_milestone(a.get("company"), a.get("title") or "")
        eb = new_infra_milestone(b.get("company"), b.get("title") or "")
        return bool(ea and eb and ea[2] == eb[2])
    if a.get("company") == POWER_COMPANY:
        return same_power_event(a, b)

    if a.get("company") == "CPO Equipment Supply Chain":
        # Sector articles are often rewritten with different supplier names/headlines.
        # Treat near-same-date stories with the same commercial stage as one event,
        # while keeping orders, capacity, qualification and shipment as separate events.
        if a.get("category") != b.get("category"):
            return False
        try:
            ap = dt.datetime.fromisoformat(a.get("published") or "")
            bp = dt.datetime.fromisoformat(b.get("published") or "")
            if abs((ap - bp).total_seconds()) > 72 * 3600:
                return False
        except Exception:
            pass
        ta = story_tokens(a.get("title", ""))
        tb = story_tokens(b.get("title", ""))
        overlap = len(ta & tb)
        union = len(ta | tb)
        smaller = min(len(ta), len(tb)) if ta and tb else 0
        jaccard = overlap / union if union else 0.0
        containment = overlap / smaller if smaller else 0.0
        shared_anchor = bool(re.search(
            r"chieftek|gmt|toyo|suruga|ficontec|allring|fittech|2027|q2|1\.6t|800g",
            " ".join(sorted(ta & tb)),
            re.I,
        ))
        return (shared_anchor and (jaccard >= 0.20 or containment >= 0.38)) or jaccard >= 0.42

    a_key = canonical_story_key(a.get("company", ""), a.get("title", ""))
    b_key = canonical_story_key(b.get("company", ""), b.get("title", ""))
    if a_key and b_key:
        return a_key == b_key
    if a.get("category") != b.get("category"):
        return False
    ta = story_tokens(a.get("title", ""))
    tb = story_tokens(b.get("title", ""))
    if not ta or not tb:
        return False
    overlap = len(ta & tb)
    union = len(ta | tb)
    smaller = min(len(ta), len(tb))
    jaccard = overlap / union if union else 0.0
    containment = overlap / smaller if smaller else 0.0
    return jaccard >= 0.48 or containment >= 0.72


def prefer_story_item(candidate: dict, current: dict) -> bool:
    if candidate.get("spil_evidence") == "official_body" and current.get("spil_evidence") != "official_body":
        return True
    if current.get("spil_evidence") == "official_body" and candidate.get("spil_evidence") != "official_body":
        return False
    if candidate.get("avicena_direct_verified") is True and current.get("avicena_direct_verified") is not True:
        return True
    if current.get("avicena_direct_verified") is True and candidate.get("avicena_direct_verified") is not True:
        return False
    c_rank = source_priority(candidate.get("source") or "")
    o_rank = source_priority(current.get("source") or "")
    if c_rank != o_rank:
        return c_rank > o_rank
    # On one identical article discovered by both broad optics and the dedicated
    # SC26 lane, keep the event-specific interpretation and its historical key.
    # Otherwise generic "CPO" classifications can replay Nov-16 releases.
    if candidate.get("company") in SC26_COMPANIES and current.get("company") not in SC26_COMPANIES:
        return True
    if current.get("company") in SC26_COMPANIES and candidate.get("company") not in SC26_COMPANIES:
        return False
    if candidate.get("category") in COUPE_SIGNAL_CATEGORIES and current.get("category") not in COUPE_SIGNAL_CATEGORIES:
        return True
    if candidate.get("score", 0) != current.get("score", 0):
        return candidate.get("score", 0) > current.get("score", 0)
    return (candidate.get("published") or "") > (current.get("published") or "")


def query_google_news(
    query: str,
    hl: str = "en-US",
    gl: str = "US",
    ceid: str = "US:en",
) -> list[dict]:
    params = urllib.parse.urlencode({
        "q": query,
        "hl": hl,
        "gl": gl,
        "ceid": ceid,
    })
    url = f"https://news.google.com/rss/search?{params}"
    # Gentle pacing reduces bursts of HTTP 429 across many topic queries.
    time.sleep(0.45)
    root = ET.fromstring(fetch(url))
    items: list[dict] = []
    for item in root.findall("./channel/item")[:20]:
        title = normalize_text(item.findtext("title") or "")
        link = normalize_text(item.findtext("link") or "")
        pub = parse_date(item.findtext("pubDate"))
        source_node = item.find("source")
        source = normalize_text(source_node.text if source_node is not None and source_node.text else "")
        source_url = normalize_text(source_node.attrib.get("url", "") if source_node is not None else "")
        if title and link:
            items.append({
                "title": title,
                "link": link,
                "published": pub.isoformat() if pub else None,
                "source": source,
                "source_url": source_url,
            })
    return items




def is_noise(text: str) -> bool:
    return any(re.search(pattern, text, flags=re.I) for pattern in NOISE_PATTERNS)


def signal_score(title: str, source: str) -> int:
    text = f"{title} {source}"
    if is_noise(text):
        return -10
    score = 0
    if re.search(r"\b3\.2\s*[Tt]\b", text, re.I):
        score += 6
    if re.search(r"\b1\.6\s*[Tt]\b", text, re.I):
        score += 5
    if re.search(r"co[- ]?packaged optics?|\bCPO\b|silicon photonics?", text, re.I):
        score += 5
    if re.search(r"PhotonLink|integrated optics?|complete optical solutions?|end[- ]to[- ]end|vertical integration|one[- ]stop", text, re.I):
        score += 7
    if re.search(r"\bNPO\b|chip[- ]to[- ]chip", text, re.I):
        score += 5
    if re.search(r"optical circuit switch(?:ing)?|\bOCS\b|近封装光学|光电路交换|\bOPEN NPO\b", text, re.I):
        score += 7
    if re.search(r"customer engagements?|long[- ]term agreements?|anchor customers?", text, re.I):
        score += 5
    if re.search(r"content opportunity|content per|100\s*Tbps", text, re.I):
        score += 5
    if re.search(r"specialty fibers?|polarization[- ]maintaining|mode[- ]matching|multicore fibers?", text, re.I):
        score += 4
    if re.search(r"\bInP\b|indium phosphide|InP substrate|\bGaAs\b|gallium arsenide|砷化鎵|\bSiPh\b|photonics foundry|design win", text, re.I):
        score += 4
    if re.search(r"photonic memory|optical memory|memory wall|memory pooling|compute[- ]to[- ]memory|optical fabric|micro[- ]?VCSEL|VCSEL|photonic AI|photonic inference|AI inference system", text, re.I):
        score += 6
    if re.search(r"\bELS\b|\bELSFP\b|external laser source|external light source|high[- ]power CW|ultra[- ]high[- ]power|\bUHP\b", text, re.I):
        score += 5
    if re.search(r"TFLN|thin[- ]film lithium niobate|thin film lithium niobate", text, re.I):
        score += 5
    if re.search(r"blind[- ]mate|insertion loss|hot[- ]swap|field[- ]replaceable", text, re.I):
        score += 4
    if re.search(r"200G/lane|400G/lane|direct attach copper|\bDAC\b|\bACC\b|co[- ]packaged copper", text, re.I):
        score += 4
    if re.search(r"reliability|lifetime|MTBF|failure rate|thermal|laser failure", text, re.I):
        score += 3
    if re.search(r"\bfunding\b|\bfinancing\b|\bseries\s+[abc]\b|\bstrategic investment\b|\braises?\s+(?:(?:US)?\$|[€£]|\d|funding\b|capital\b|series\s+[abc]\b|(?:an?\s+)?(?:new\s+)?funding\s+round\b)", text, re.I):
        score += 3
    if re.search(
        r"tokens? per second|tok/s|20\s*trillion|10\s*trillion|240\s*TB/s|>200\s*TB/s|10\s*TB|"
        r"1\s*pJ/bit|sub[- ]?5\s*ns|BER\s*<?\s*1e-12|200\s*mm|220\s*memory\s*(?:chips|chiplets)",
        text,
        re.I,
    ):
        score += 4
    if re.search(r"customer sampling|integrated inference engines?|silicon validation|tape[- ]?out|benchmark|commercialization", text, re.I):
        score += 5
    if re.search(r"6[- ]inch InP|capacity reservation|prepayment|deposit|long[- ]term supply|crystal growth|pilot production|wafer substrate", text, re.I):
        score += 5
    if re.search(r"\bFCC\b|Federal Communications Commission|Covered List|equipment authorization", text, re.I):
        score += 7
    if re.search(r"Chinese[- ]made|China[- ]based|domestic content|domestic end product|Buy American|\b65\s*%\b|\b75\s*%\b|Inn[o]?light|Eoptolink", text, re.I):
        score += 4
    if re.search(r"final rule|proposed rule|rulemaking|restrict(?:ion|ions)?|ban|prohibit|legislation|national security systems?", text, re.I):
        score += 5
    if re.search(r"export licen[cs]e", text, re.I):
        score += 5
    if re.search(r"optical coupling|active alignment|alignment modules?|aligners?|motion platforms?|linear motors?|6[- ]axis|nanometer|50\s*nm|\bFAU\b", text, re.I):
        score += 5
    if re.search(r"\bOSAT\b|qualification|validation|verification", text, re.I):
        score += 4
    if re.search(r"order visibility|delivery visibility|backlog|ahead[- ]of[- ]time orders?", text, re.I):
        score += 5
    if re.search(r"production capacity|\bCAPA\b|new lines?|assembly lines?|factory expansion|capacity doubles?|utilization", text, re.I):
        score += 4
    if re.search(r"訂單|能見度|出貨|量產|擴產|產能|產能利用率", text):
        score += 5
    if re.search(r"光耦合|對位|線性馬達|六軸|驗證|認證|導入", text):
        score += 4
    if re.search(r"mass production|volume production|customer qualification|customer certification|qualified|certified", text, re.I):
        score += 5
    if re.search(r"adopt|deploy|ramp|shipment", text, re.I):
        score += 4
    if re.search(r"backlog|bookings?|orders?|guidance|revenue", text, re.I):
        score += 4
    if re.search(r"shortage|constraint|bottleneck|supply tight|price increase|pricing", text, re.I):
        score += 4
    if re.search(r"capacity expansion|factory|plant|capex", text, re.I):
        score += 3
    if re.search(r"copper|optical|fiber|fibre|transceiver|laser|data movement|interconnect|fabric|retimer|PCIe|CXL", text, re.I):
        score += 2
    if re.search(r"광트랜시버|광통신|AI 데이터센터", text, re.I):
        score += 3
    if re.search(r"공급계약|단일판매|수주|발주서|\bPO\b", text, re.I):
        score += 5
    if re.search(r"검수|납품|계약기간|정정", text, re.I):
        score += 4
    if re.search(r"샘플|samples?|sampling|고객.{0,20}(검증|평가|인증)|검증|인증|양산|출하|증설|생산능력", text, re.I):
        score += 4
    if re.search(r"AI|data ?center|datacenter|hyperscaler|GPU|XPU", text, re.I):
        score += 2
    if any(source.lower() == trusted.lower() for trusted in TRUSTED_SOURCES):
        score += 2
    return score


def optical_policy_is_pending(title: str) -> bool:
    """Prevent reports about a possible/forthcoming rule from consuming its adoption."""
    text = html.unescape(title or "")
    policy = re.search(r"\bFCC\b|Federal Communications Commission|Covered List", text, re.I)
    if not policy:
        return False
    return bool(re.search(
        r"\bfinalizing\b|\b(?:could|may|might|would|will)\s+(?:\w+\s+){0,3}"
        r"(?:take\s+effect|become\s+effective|adopt|finalize|impose|ban|restrict)|"
        r"\b(?:plans?|prepares?|preparing|seeks?|proposes?)\s+(?:\w+\s+){0,4}"
        r"(?:final|ban|restrict|adopt)|\b(?:proposed|draft)\s+final\s+rule|"
        r"\bif\b.{0,60}\b(?:adopted|finalized|takes? effect)\b|"
        r"(?:검토|추진|준비|가능성|시행 예정)",
        text, re.I,
    ))



def nvidia_cpo_leadership_outlook_only(title: str) -> bool:
    """An opinion about the already-announced CEO exit is not a new CPO deal."""
    value = html.unescape(title or "")
    if not re.search(r"\bnvidia\b", value, re.I):
        return False
    if not re.search(r"\bhuang\b", value, re.I):
        return False
    if not re.search(r"\bcpo\b|co[- ]packaged optics?|\btsmc\b", value, re.I):
        return False
    if not re.search(r"\bexit\b|\bdeparture\b|\bresignation\b|\bresigned\b|steps? down", value, re.I):
        return False
    # An actual changed agreement/order or confirmed change to product production
    # remains eligible for the ordinary commercial-event filters below.
    if re.search(
        r"(?:\b(?:signs?|signed|wins?|awards?|cancels?|halts?|suspends?|"
        r"confirms?|announces?|revises?)\b.{0,70}\b(?:cpo|tsmc|optical|roadmap|"
        r"supply agreement|contract)\b)|"
        r"(?:\b(?:cpo|tsmc)\b.{0,65}\b(?:contract signed|orders? confirmed|"
        r"production halted|shipments? suspended)\b)",
        value, re.I,
    ):
        return False
    return bool(re.search(
        r"raises?\s+questions?|questions?\s+over|uncertainty|uncertain|"
        r"concerns?|may\s+|could\s+|might\s+|expected to hold|"
        r"potential impact|supply chain questions?",
        value, re.I,
    ))


def stale_nvidia_cpo_commentary(
    company: str, title: str, published: dt.datetime | None, now: dt.datetime | None = None
) -> bool:
    """Do not turn a days-old, non-contract risk article into a fresh change.

    This narrow check does not suppress verified customer/production milestones.
    A failed source fetch is handled separately by existing health/receipt gates.
    """
    if company not in {"NVIDIA", "CPO Packaging & Test", "CPO Equipment Supply Chain"}:
        return False
    if published is None:
        return False
    ref = now if now is not None else NOW
    if published.tzinfo is None:
        published = published.replace(tzinfo=dt.timezone.utc)
    if ref - published <= dt.timedelta(hours=48):
        return False
    value = html.unescape(title or "")
    if not re.search(r"\bnvidia\b", value, re.I):
        return False
    if not re.search(r"\bcpo\b|co[- ]packaged optics?|silicon photonics?", value, re.I):
        return False
    if not re.search(r"raises?\s+questions?|questions?\s+over|uncertainty|"
                     r"concerns?|expected to hold|potential impact|may\s+|could\s+", value, re.I):
        return False
    if re.search(r"\b(?:signed|signs|contract awarded|new purchase order|"
                 r"first commercial shipment|begins mass production|"
                 r"volume shipments|officially confirms|confirmed new customer)\b", value, re.I):
        return False
    return True


def stage_for(title: str) -> str:
    if nvidia_cpo_leadership_outlook_only(title):
        return "경영진 교체의 CPO 영향 전망(계약·양산 변경 미확정)"
    if optical_policy_is_pending(title):
        return "규제 검토·추진(최종 확정 전)"
    if re.search(r"reliability|lifetime|MTBF|failure rate|thermal|laser failure", title, re.I):
        return "신뢰성·열검증"
    if re.search(r"blind[- ]mate|insertion loss|hot[- ]swap|field[- ]replaceable|OIF[- ]ELSFP", title, re.I):
        return "광결합·커넥터 검증"
    if re.search(r"\bfunding\b|\bfinancing\b|\bseries\s+[abc]\b|\bstrategic investment\b|\braises?\s+(?:(?:US)?\$|[€£]|\d|funding\b|capital\b|series\s+[abc]\b|(?:an?\s+)?(?:new\s+)?funding\s+round\b)", title, re.I):
        return "투자·개발자금"
    if re.search(r"customer delivery|customer deployment|integrated inference engines?", title, re.I):
        return "고객 샘플·배치"
    if re.search(r"silicon validation|silicon demonstrates?|tape[- ]?out|benchmark|measured|prototype", title, re.I):
        return "실리콘·성능 검증"
    if re.search(r"commercialization|mass production|volume production|production ramp", title, re.I):
        return "상용화·양산"
    if re.search(r"final rule|finaliz(?:e|es|ed|ing)|adopt(?:s|ed)?|effective|takes? effect|signed|enacted", title, re.I):
        return "최종 규칙·시행"
    if re.search(r"proposed rule|rulemaking|notice|comment period|draft rule|considering", title, re.I):
        return "규칙 제안·검토"
    if re.search(r"senate|congress|introduc(?:es|ed)? bill|legislation", title, re.I):
        return "법안 발의·입법"
    if re.search(r"export licen[cs]e|export restriction", title, re.I):
        return "수출허가·공급망 규제"
    if re.search(r"계약기간.{0,20}(변경|연장)|검수.{0,20}(지연|조정|변경)|납품.{0,20}(지연|조정|변경)|정정", title, re.I):
        return "납기·검수 변경"
    if re.search(r"공급계약|단일판매|수주|발주서|\bPO\b", title, re.I):
        return "수주·가시성"
    if re.search(r"샘플|samples?|sampling|고객.{0,20}(검증|평가|인증)|검증|인증", title, re.I):
        return "고객 검증·양산 도입"
    if re.search(r"양산|출하", title, re.I):
        return "양산·출하"
    if re.search(r"증설|생산능력", title, re.I):
        return "설비투자"
    if re.search(r"驗證|認證|導入|\bOSAT\b|qualification|validation|verification|passes?.{0,40}certification", title, re.I):
        return "고객 검증·양산 도입"
    if re.search(r"訂單|能見度|order visibility|delivery visibility|backlog|orders?|bookings?", title, re.I):
        return "수주·가시성"
    if re.search(r"擴產|產能|產能利用率|new line|factory|capacity|CAPA|utilization", title, re.I):
        return "설비투자"
    if re.search(r"出貨|量產|mass production|volume production|shipment|ramp", title, re.I):
        return "양산·출하"
    if re.search(r"\bOSAT\b|qualification|validation|verification|passes?.{0,40}certification", title, re.I):
        return "고객 검증·양산 도입"
    if re.search(r"order visibility|delivery visibility|backlog|orders?|bookings?", title, re.I):
        return "수주·가시성"
    if re.search(r"long[- ]term(?:\s+\w+){0,6}\s+agreement|anchor customer|secures?.{0,60}agreement", title, re.I):
        return "장기계약·고객 확정"
    if re.search(r"customer engagements?|design win|qualified|certified|adopt|deploy", title, re.I):
        return "고객 검증·채택"
    if re.search(r"revenue|guidance|backlog|bookings?|orders?", title, re.I):
        return "실적·수주 확인"
    if re.search(r"mass production|volume production|shipment|ramp", title, re.I):
        return "양산·출하"
    if re.search(r"qualified|certified|customer qualification|customer certification|adopt|deploy", title, re.I):
        return "고객 검증·채택"
    if re.search(r"shortage|constraint|bottleneck|supply tight|pricing|price increase", title, re.I):
        return "공급 병목·가격"
    if re.search(r"capacity expansion|factory|plant|capex", title, re.I):
        return "설비투자"
    return "기술·제품 준비"


def category_for(title: str, company: str) -> str:
    if company == AVICENA_COMPANY:
        event = avicena_milestone(title)
        return event[0] if event else "아비세나 검증 대기"
    if company == "NVIDIA" and nvidia_cpo_leadership_outlook_only(title):
        return "CPO 경영진 교체·공급망 영향 전망"
    if company in SC26_COMPANIES:
        event = sc26_milestone(company, title)
        return event[0] if event else "SC26 관련성 확인 대기"
    if company == "CPO Packaging & Test":
        event = cpo_coupe_milestone(title)
        if event:
            return event[0]
    if company in NEW_OPTICAL_INFRA_SCOPES:
        event = new_infra_milestone(company, title)
        return event[0] if event else "근거 검증 대기"
    if company == OOI_COMPANY:
        event = ooi_dwdm_milestone(title)
        return event[0] if event else "OOI·DWDM 단계 검증 필요"
    if company == CREDO_COMPANY:
        event = credo_milestone(title)
        return event[0] if event else "크레도 광학 신호 검증대기"
    if company == META_COMPANY:
        event = meta_milestone(title)
        return event[0] if event else "메타 광통신 검증대기"
    if company in {"Lumentum", LITE_CAPACITY_COMPANY}:
        milestone = lite_supply_event(title)
        if milestone:
            return milestone[0]
    if company == POWER_COMPANY:
        milestone = power_milestone(title)
        return milestone[0] if milestone else "AAOI 현장발전 EPC 추진"
    structural = classify_structural_axis(company, title)
    if structural is not None:
        return structural
    if company == "Volantis":
        if re.search(r"funding|financing|raises?|series\s+[abc]", title, re.I):
            return "광메모리 투자·개발자금"
        if re.search(r"customer sampling|customer delivery|customer deployment|integrated inference engines?", title, re.I):
            return "광메모리 고객검증·상용화"
        if re.search(
            r"silicon|tape[- ]?out|benchmark|measured|prototype|240\s*TB/s|>200\s*TB/s|10\s*TB|"
            r"1\s*pJ/bit|sub[- ]?5\s*ns|BER\s*<?\s*1e-12|200\s*mm|220\s*memory\s*chiplets?|"
            r"tokens? per second|tok/s",
            title,
            re.I,
        ):
            return "광메모리 성능·검증"
        if re.search(r"VCSEL|micro[- ]?VCSEL|supply chain|foundry|wafer|laser", title, re.I):
            return "VCSEL 광메모리 공급망"
        return "광메모리·추론 아키텍처"
    if company in {"Lightmatter", "Ayar Labs", "Xscape Photonics"}:
        if re.search(r"funding|financing|raises?|series\s+[abc]|strategic investment", title, re.I) and re.search(r"production|manufacturing|capacity|deployment|commercial", title, re.I):
            return "광컴퓨팅 투자·양산확대"
        if re.search(r"customer|deployment|production|shipment|sampling|qualification|validation", title, re.I):
            return "광컴퓨팅 상용화·고객검증"
        return "광컴퓨팅·스케일업 인터커넥트"
    if company == "Marvell" and re.search(r"Celestial AI|Photonic Fabric", title, re.I):
        if re.search(r"completed? (?:the )?acquisition|acquisition (?:is )?complete|closes? (?:the )?acquisition|acquires? Celestial", title, re.I):
            return "Photonic Fabric 인수·통합"
        if re.search(r"revenue|run[- ]rate|guidance|fiscal 2028|FY28|fiscal 2029|FY29", title, re.I):
            return "Photonic Fabric 매출 램프"
        if re.search(r"production|shipment|mass production|volume production", title, re.I):
            return "Photonic Fabric 양산·출하"
        if re.search(r"customer|design win|qualification|validation|milestone", title, re.I):
            return "Photonic Fabric 고객검증·수주"
        return "Photonic Fabric 광스케일업"
    if company == "US Optical Policy":
        if re.search(r"senate|congress|bill|legislation|national security systems?", title, re.I):
            return "미국 광트랜시버 규제·법안"
        return "FCC 광트랜시버 규제"
    if company in {"AXT", "InP Supply Chain"} and re.search(r"capacity reservation|prepayment|deposit|long[- ]term supply|agreement", title, re.I):
        return "InP 기판 장기계약·생산능력"
    if company in {"AXT", "InP Supply Chain"} and re.search(r"export licen[cs]e|export restriction", title, re.I):
        return "InP 수출허가·공급망"
    if company in {"AXT", "InP Supply Chain"} and re.search(r"\bInP\b|indium phosphide|substrate|6[- ]inch", title, re.I):
        return "InP 기판 병목"
    if company == "GaAs Optical Supply Chain":
        return "GaAs 광통신 기판·파운드리"
    if company == "Fabrinet":
        if re.search(r"1\.6\s*T|1\.6T", title, re.I) and re.search(r"production|shipment|ramp|customer|order|revenue|guidance", title, re.I):
            return "1.6T 광모듈 제조·패키징 램프"
        if re.search(r"optical packaging|advanced optical|packaging|data center|datacom", title, re.I):
            return "광모듈 제조·패키징"
        return "광통신 제조"
    if company == "CPO Packaging & Test":
        package_substrate = bool(re.search(
            r"package substrate|packaging substrate|packaged substrate|substrate[- ]level multi[- ]chip|"
            r"glass substrate|glass interposer|ABF substrate|organic substrate|interposer",
            title,
            re.I,
        ))
        if package_substrate and re.search(
            r"customer|design win|qualification|qualified|production|mass production|volume production|"
            r"shipment|order|capacity|ramp|commercial",
            title,
            re.I,
        ):
            return "CPO 광패키징 기판·양산"
        if package_substrate and re.search(
            r"yield|warpage|thermal|heat|insertion loss|low[- ]loss|low\s*D[fk]|"
            r"coefficient of thermal expansion|\bCTE\b|reliability|bottleneck|constraint",
            title,
            re.I,
        ):
            return "CPO 광패키징 기판·수율·열검증"
        if package_substrate:
            return "CPO 광패키징 기판·인터포저"
        if re.search(r"COUPE|advanced packaging|2\.5D|3D packaging", title, re.I):
            return "CPO 첨단패키징·COUPE"
        if re.search(r"testing throughput|electro[- ]optical test|burn[- ]?in|high[- ]power module socket|test standard|testing standard", title, re.I):
            return "CPO 검사·신뢰성 병목"
        if re.search(r"optical engine|fiber attach|\bFAU\b|coupling|yield", title, re.I):
            return "CPO 광엔진 수율·광결합"
        return "CPO 패키징·검사"
    if company == "Opticore":
        if re.search(r"계약기간|검수|납품.{0,20}(지연|조정)|정정", title, re.I):
            return "국내 AI 광트랜시버 납기·검수"
        if re.search(r"공급계약|단일판매|수주|발주서|\bPO\b|400G|800G", title, re.I):
            return "국내 AI 광트랜시버 수주"
        return "국내 AI 광트랜시버"
    if company == "OE Solutions":
        if re.search(r"1\.6\s*T|ELSFP|EML", title, re.I) and re.search(r"샘플|samples?|sampling|검증|qualification|certification|고객", title, re.I):
            return "국내 1.6T 고객검증·샘플"
        if re.search(r"수주|공급|order|shipment|양산|출하", title, re.I):
            return "국내 광통신 수주·양산"
        return "국내 광통신"
    if company == "Sungho Electronics / ADST":
        if re.search(r"수주|발주|\bPO\b|공급계약|order|contract", title, re.I):
            return "ADST CPO 정렬·검사 수주"
        if re.search(r"검수|납품|shipment|양산|production|ramp", title, re.I):
            return "ADST CPO 정렬·검사 양산"
        if re.search(r"active alignment|lens alignment|fiber array alignment|광정렬|얼라인먼트|검사", title, re.I):
            return "ADST CPO 정밀정렬·검사"
        return "ADST CPO 장비"
    if company == "POET Technologies":
        if re.search(r"ELS|external (?:laser|light) source|Sivers", title, re.I):
            if re.search(r"customer|sampling|qualification|production|shipment|order|contract|design win", title, re.I):
                return "POET ELS 상용화·고객검증"
            return "POET ELS·하이브리드집적"
        if re.search(r"production|shipment|order|customer|qualification|sampling", title, re.I):
            return "POET 광엔진 상용화"
        return "POET 광엔진·하이브리드집적"
    if company == "TFLN Supply Chain":
        if re.search(r"400G/lane|400G per lane", title, re.I):
            return "TFLN 400G/lane"
        if re.search(r"customer|sampling|qualification|production|shipment|foundry|order|design win", title, re.I):
            return "TFLN 고객검증·양산"
        return "TFLN 광변조기"
    if company == "ELS Connector Supply Chain":
        if re.search(r"blind[- ]mate|blind mate|connector|ferrule|insertion loss", title, re.I):
            return "ELSFP 블라인드메이트·광결합"
        if re.search(r"reliability|lifetime|thermal|failure|hot[- ]swap|field[- ]replaceable", title, re.I):
            return "ELSFP 신뢰성·서비스성"
        return "ELSFP 연결부품"
    if company in {"Lumentum", "Coherent"} and re.search(r"\bELS\b|\bELSFP\b|external (?:laser|light) source|high[- ]power CW|ultra[- ]high[- ]power|\bUHP\b|350mW|400mW", title, re.I):
        if re.search(r"customer|sampling|qualification|production|shipment|order|agreement|anchor", title, re.I):
            return "ELS 외장광원·양산"
        if re.search(r"reliability|lifetime|thermal|failure|hot[- ]swap|field[- ]replaceable", title, re.I):
            return "ELS 외장광원 신뢰성"
        return "ELS 외장광원"
    if company == "Marvell" and re.search(r"200G/lane|200G per lane|direct attach copper|\bDAC\b|\bACC\b|active copper cable|co[- ]packaged copper", title, re.I):
        if re.search(r"2(?:\.0|\.5)?[- ]?meter|2(?:\.0|\.5)?[- ]?metre|reach|extend|redriver|co[- ]packaged copper|\bACC\b", title, re.I):
            return "200G/lane 구리 연장기술"
        return "200G/lane 구리 도달거리"
    if company == "Marvell" and re.search(r"400G/lane|400G per lane", title, re.I) and re.search(r"copper|DAC|ACC|optical|CPO|NPO", title, re.I):
        return "400G/lane 구리 한계"
    if company == "CPO Equipment Supply Chain":
        if re.search(r"驗證|認證|導入|\bOSAT\b|qualification|validation|verification|certif", title, re.I):
            return "CPO 장비 고객검증·도입"
        if re.search(r"擴產|產能|產能利用率|production capacity|\bCAPA\b|factory|new lines?|assembly lines?|expand|acquisition|utilization|capacity doubles?", title, re.I):
            return "CPO 장비 증설·가동률"
        if re.search(r"出貨|量產|shipments?|mass production|volume production|ramp", title, re.I):
            return "CPO 장비 출하·양산"
        if re.search(r"訂單|能見度|order visibility|delivery visibility|backlog|orders?|bookings?|ahead[- ]of[- ]time orders?", title, re.I):
            return "CPO 장비 수주·가시성"
        return "CPO 정밀정렬·광결합 장비"
    if company == "Coherent" and re.search(r"PhotonLink|integrated optics?|complete optical solutions?|end[- ]to[- ]end|vertical integration|one[- ]stop", title, re.I):
        return "광 링크 통합·수직계열화"
    if re.search(r"customer engagements?|long[- ]term(?:\s+\w+){0,6}\s+agreements?|anchor customers?|secures?.{0,60}agreements?", title, re.I):
        return "고객·장기계약"
    if re.search(r"content opportunity|content per|100\s*Tbps", title, re.I):
        return "광학 콘텐츠 가치"
    if re.search(r"chip[- ]to[- ]chip", title, re.I):
        return "칩 간 광연결"
    if re.search(r"specialty fibers?|polarization[- ]maintaining|mode[- ]matching|multicore fibers?", title, re.I):
        return "특수광섬유"
    if company == "Samsung Electronics" and re.search(r"silicon photonics|\bSiPh\b|PIC|photonics foundry|optical module|optical engine|design win", title, re.I):
        return "SiPh 파운드리"
    if re.search(r"\b3\.2\s*[Tt]\b", title, re.I):
        return "3.2T 전환"
    if re.search(r"co[- ]?packaged optics?|\bCPO\b|silicon photonics?", title, re.I):
        return "CPO·실리콘 포토닉스"
    if re.search(r"\b1\.6\s*[Tt]\b", title, re.I):
        return "1.6T 전환"
    if re.search(r"shortage|constraint|bottleneck|supply tight|pricing|price increase", title, re.I):
        return "공급 병목·가격"
    if re.search(r"backlog|bookings?|orders?|guidance|revenue", title, re.I):
        return "수주·실적"
    if company == "Corning" and re.search(r"glass substrate|advanced packaging", title, re.I):
        return "유리기판·첨단 패키징"
    if re.search(r"fiber|fibre|optical|transceiver|laser", title, re.I):
        return "광통신"
    if re.search(r"PCIe|CXL|retimer|fabric|interconnect", title, re.I):
        return "랙 내부 인터커넥트"
    return "AI 네트워킹"


def meaning_for(category: str) -> str:
    mapping = {
        "SPIL CPO 광엔진 생산능력": "CPO 광엔진 조립의 증설 목표와 실제 장비 반입·가동·양품 생산능력을 비교합니다.",
        "SPIL CPO 증설·양산 일정 변경": "2027년 중반 15배·2028년 말 추가 2배 기존 목표 대비 변경 내용과 실제 실행 시점을 분리합니다.",
        "SPIL CPO 양산·출하": "목표·소량 생산·양산·고객 검수·실제 출하와 매출 인식을 구분합니다.",
        "SPIL CPO 소량·시험생산": "시험 생산과 대량 양산 수율을 구분합니다.",
        "SPIL CPO 수율·검사": "광섬유 정렬·광결합 손실·고온 동작 검사와 검사 처리량이 양품 생산능력을 결정합니다.",
        "SPIL CPO 장비·공급계약": "장비·광원·광섬유 배열·검사 공급사의 실제 계약 당사자와 물량·금액·검수 조건을 확인합니다.",
        "스타링크 위성 광학 공급업체 개발": "위성 간 레이저 통신 부품의 제조·측정·품질·납기·생산능력 개선 인력 확보입니다. 특정 업체 발주 확정은 아닙니다.",
        "스타링크 위성 광학 부품 조달": "정밀 기계·광학 부품의 공급 지속성과 복수 조달망을 확보하려는 채용입니다. 실제 장기 공급계약과는 별개입니다.",
        "SpaceX AI 데이터센터 네트워크 조달": "지상 AI 데이터센터의 네트워크 장비와 광부품 조달·생산능력 확보 준비입니다. 위성 광학 부품과 별도 용도입니다.",
        "스타링크 위성 광트랜시버 개발": "위성 고속 광전송 링크 설계·검증 인력을 확보하는 선행신호입니다.",
        "아비세나 시리즈 C 투자유치": "마이크로LED 배열과 실리콘 광검출기·다중코어 광섬유를 이용한 근거리 칩 간 광연결의 상용화 자금입니다. 삼성·SK하이닉스·AMD의 투자와 실제 고객 공급계약은 별개입니다.",
        "아비세나 투자유치": "새로운 투자 라운드와 설비투자·실제 제품 매출을 구분합니다.",
        "아비세나 평가제품·커넥터 검증": "평가용 제품 출하·탈착형 광연결 검증은 고객 채택의 선행지표이며 상용제품 매출과 다릅니다.",
        "아비세나 상용화 일정": "예상 출시 연도와 실제 고객 승인·출하 일정을 대조합니다.",
        "아비세나 고객·공급계약": "계약 법인·수량·가격·고객 검수 및 실제 매출시점을 확인합니다.",
        "아비세나 고객 검증·샘플": "GPU·메모리 사이 광연결 고객 시험과 신뢰성 검증에서 실제 주문으로 넘어가는지 추적합니다.",
        "아비세나 실제 양산·상용화": "상용제품 출하·실제 생산량·판매단가·검수·매출을 구분합니다.",
        "아비세나 제조공정 협력": "TSMC 광검출기 배열, ams OSRAM 질화갈륨 마이크로LED 제조 등 공동개발과 양산 발주를 구분합니다.",
        "애플 데이터센터 광연결 연구개발·채용": "애플 공식 채용은 데이터센터용 실리콘 포토닉스 설계·광패키징 인력 확보 증거이며, 제품 출시·고객 수주·양산매출 증거가 아닙니다. 390억달러(2026년 기사 환산 약 51조원)는 트렌드포스의 2030년 CPO·NPO 산업 전망입니다.",
        "애플 광연결 고객·공급계약": "실제 광엔진·광패키징 공급계약의 상대방·물량·금액·승인 일정을 원문으로 확인해야 미래 매출 경로가 만들어집니다.",
        "애플 광연결 실제 양산·출하": "광엔진 생산과 검사 통과·고객 인도·매출 인식은 서로 다른 단계입니다.",
        "애플 광연결 고객 검증·시험": "실리콘 포토닉스 시험·고객 승인 여부를 확인해야 하며, 시제품은 양산매출이 아닙니다.",
        "3M·Amazon 주식매수권 계약": "SEC 8-K: 최대 316만2,015주·주당 164.89달러·7년. 85%는 광연결·데이터센터 제품 누적 구매 60억달러 권리확정 기준이며 실제 확정 수주잔고가 아닙니다. 나머지 15%는 별도 사건 조건입니다.",
        "3M·Amazon 구매 실적·권리확정": "실제 누적 구매 실적 및 주식매수권 권리확정 단계와 3M 매출 인식·주식 발행 대금은 구분합니다.",
        "3M·Amazon 광연결 추가 계약·출하": "기존 계약 이외에 새롭게 확정된 광연결 제품 발주·고객 인도·매출 인식 변화를 추적합니다.",
        "3M·Microsoft 기존 EBO 협력": "2026년 7월 Microsoft의 3M 확장빔 광연결 기술 도입 발표와 실제 제품 출하는 구분합니다.",
        "3M·Microsoft EBO 추가 납품": "3M 확장빔 광연결 커넥터의 후속 주문·실제 대량 납품을 확인합니다.",
        "TrendForce 광섬유 현물·공급 부족": "2026년 수요 5억7,700만 심킬로미터, 부족 1억8,000만, 가동률 92%·재고 1개월, 모재 증설 18~24개월은 TrendForce 추정입니다. 광섬유 현물가격 전망과 계약 평균판매단가는 다릅니다.",
        "광섬유 현물가격·공급 전망 변경": "저굽힘손실·백본·일반 광섬유의 현물가격과 계약 단가·수요·모재 생산능력 변화를 분리합니다.",
        "광섬유·모재 증설·장기계약": "실제 모재 생산능력 확장, 고객 장기약정, 공급물량과 인도일을 확인해야 반복매출로 연결됩니다.",
        "대한광통신 미국향 1차 수주": "2026년 2월 기존 공급계약이며 재탕 기사를 신규 출하로 분류하지 않습니다.",
        "대한광통신 미국향 2차 계약": "2026년 6월 약 355억원 규모 864심 광케이블 2차 계약입니다. TFO America 계약·물류와 실제 납품·검수·매출은 구분합니다.",
        "대한광통신 미국향 2차 실제 출하": "데이터투자의 2026년 10월 21일 회사 관계자 취재에 따르면 기존 355억원 계약분을 9월부터 출하했고 10월부터 매출 반영을 예상했습니다. 이는 신규 계약이 아니며 실제 인식액은 추후 공시 확인이 필요합니다.",
        "대한광통신 미국향 3차 수주": "기존 1·2차와 별도의 신규 계약 원화금액·물량·납기·고객을 검증합니다.",
        "대한광통신 미국향 검수·매출": "864심 광케이블의 실제 인수검사, 수출 매출 인식, 환율·원가·미수금 변화를 점검합니다.",
        "OOI 실제 양산·출하": "연구 시제품에서 실제 패키지 광엔진 생산·인도로 넘어간 물량만 매출 후보입니다. GPU·NVLink CPO 전체 출하와 OOI 공급량은 별개입니다.",
        "OOI 고객·파운드리 검증": "고객·파운드리가 고온 신뢰성·양품률·인터포저 연결성 검증을 통과하면 상용화 가능성이 높아지지만 발주량·매출은 별도 확인해야 합니다.",
        "OOI 연산칩 패키지 실제 통합": "광엔진의 동일 인터포저 실장·칩 간 거리 단축을 실제 GPU/HBM 패키지로 검증한 경우에만 제품화 단계 변화입니다.",
        "OOI 광패키징 수율·고온 신뢰성": "인터포저 휨·광결합 손실·고온 동작 검사·열·수율·반품·교환 접수로 넘어가는 양산 병목을 정량화해야 합니다.",
        "DWDM 측정 성능 향상": "8파장×32Gb/s=256Gb/s는 2026년 기존 연구 기준입니다. 이보다 높은 독립 측정치도 연구 성과와 고객 양산을 구분합니다.",
        "DWDM 256Gb/s 기존 연구": "2026년 OFC에 발표된 파장당 32Gb/s·8파장 시연 결과이며, 상용 NVLink 시스템의 OOI 양산 근거는 아닙니다.",
        "OOI 2026년 시제품 기존 발표": "NVIDIA의 10월 13일 SEMICON West 연구발표입니다. 10월 19일 기사 게재와 새 고객·양산 사건은 구분합니다.",
        "크레도 SRMO 표준 최종 승인": "광 연결 규격 상호운용성이 확보되면 고객 검증이 빨라질 수 있지만 실제 장비·광모듈 수주는 별도 확인해야 합니다.",
        "크레도 SRMO 표준화 협력": "2027년 OCP 규격 승인 목표는 개발 단계이고 실제 고객 양산 수주는 아닙니다.",
        "크레도 6.4T NPO 실제 양산·출하": "6.4T NPO 첫 양산과 반복 출하를 확인해야 2028 회계연도 기술 기대가 실제 광부품 매출로 전환됩니다.",
        "크레도 NPO 고객 인증·수주": "고객명·기판 광엔진 정렬 수율·인수검사·실제 PO를 구분합니다.",
        "크레도 6.4T NPO 상용화 전망": "2028 회계연도는 전망이며 현재 6.4T NPO 양산을 뜻하지 않습니다.",
        "크레도 광학사업 가이던스 변경": "전체 광학사업 목표를 DSP·실리콘 포토닉스·완제품으로 나눠 실제 매출과 비교합니다.",
        "크레도 2027 광학매출 목표": "6억 달러 초과는 광학 제품군 전체 연간 목표이지 NPO 단독 매출이나 2026년 실현 매출이 아닙니다.",
        "크레도 1.6T 광케이블 실제 출하": "기존 AEC 구리선 대비 제품 혼합·고객별 단가·반복 수주를 추적합니다.",
        "크레도 광케이블 고객 주문·인증": "시제품 실증과 양산발주·검수를 구분합니다.",
        "크레도 1.6T 광케이블 출시계획": "2027년 공급 목표는 실제 매출 인식과 다릅니다.",
        "크레도 메모리 연결 상용화": "OmniConnect 실제 고객 발주와 AMD Versal 평가보드 시연을 구분합니다.",
        "크레도-AMD 메모리 연결 시연": "현재 확인 단계는 시연·공동 검증이며 고객 구매계약 또는 양산을 뜻하지 않습니다.",
        "크레도 광트랜시버 양산·출하": "DSP·광집적회로·광트랜시버별 실제 수량과 매출총이익률을 추적합니다.",
        "크레도 광트랜시버 고객 채택": "검증 통과와 반복 발주를 확인해야 실제 수익전환입니다.",
        "메타·코닝 광섬유 계약": "2026년 1월 광섬유·케이블·연결부품 최대 60억 달러 계약으로, 신규 MPO 장비 2천~3천 대 주문과 다릅니다.",
        "메타 IceCube 스위치 사양": "128×800G 포트는 이더넷 스위치 용량이며 실제 광트랜시버 구매량과 CPO 채택률은 확인되지 않았습니다.",
        "메타 Tahan 스위치": "이미 출하 중인 이더넷 스케일업 스위치와 1.6T 광모듈 공급사의 확정 구매계약은 다른 단계입니다.",
        "메타 광모듈 공급계약·인증": "메타 또는 실명 공급사의 공식 계약·인증·실제 출하 증거를 800G·1.6T별로 분리 검증합니다.",
        "메타 NPO·CPO 실제 도입": "메타의 실제 도입·양산 시점이 광엔진·레이저·FAU 정렬·DSP 투자 수요를 좌우합니다.",
        "메타 NPO·CPO 공식 도입 일정": "메타가 직접 발표한 목표 연도 변경입니다. 실제 NPO·CPO 설치·검증·양산 여부는 별도 감시합니다.",
        "메타 광모듈 재고 확보": "메타의 공식 재고 확충 확인 시 실제 주문 앞당김과 공급사 향후 출하 변동을 추적합니다.",
        "루멘텀 AI 광부품 생산능력 예약": "CEO가 AI 광부품 생산능력의 예약 시계를 2029년 초로 확장한 직접 인터뷰입니다. 생산능력·예약 물량·고객 선급금·출하·매출을 구분하며 2029년 매출 확정으로 계산하지 않습니다.",
        "루멘텀 2030년 고객 생산능력 선점": "고객이 2030년 물량을 예약하기 시작했다는 선행 신호입니다. 주문의 구속력·선수금·취소 조건을 확인하기 전에는 완판·확정 매출로 계산하지 않습니다.",
        "루멘텀 과거 2028년 예약 전망": "과거 2028년 생산능력 예약 전망은 2029년 신규 발언과 별도 기존 기준선입니다.",
        "루멘텀 제품별 수요 미충족률": "일부 제품군의 미충족 수요 비율입니다. 제품별 2027년 70%·2028년 30% 발언은 전체 광부품 부족률이나 회사 매출 감소율이 아닙니다.",
        "루멘텀 일본 공장 생산능력": "일본 공장 생산능력 12배 증설 관련 보도는 가동률·장비 설치·웨이퍼 투입·수율·검사·양품 출하의 실적 연결을 별도 확인해야 합니다.",
        "루멘텀 일본 증설 투자 규모": "일본 추가 설비투자 3억5,000만 달러는 실제 집행·계약·공정·연도별 현금지출을 검증할 때만 확정 설비투자로 계산합니다. 미국 신규 공장과 엔비디아 지분투자 20억 달러를 합쳐 매출로 계산하지 않습니다.",
        "루멘텀 일본 실제 생산능력 증설": "일본 광레이저 공장의 실제 설비 가동과 출하가 확인되면 생산능력 예약이 현금창출로 이어지는지를 검증할 수 있습니다.",
        "루멘텀 고객 증설비용 분담": "대형 고객의 증설투자 위험 분담은 선급금·실제 현금입금·매출채권·장기 생산능력 사용권과 별개입니다. 자금 부담 감소와 미래 레이저 공급 약정을 함께 봅니다.",
        "루멘텀 신사업 인수·확장": "새 인수 검토가 아니라 구속력 있는 인수계약·인수 종결이 확정될 때 제품 포트폴리오 및 장기 매출 영향이 발생합니다.",

        "AAOI 현장발전 EPC 추진": "Leadray Energy가 설계·조달·시공을 맡고 Bloom Energy의 SOFC로 대만 광통신 공장 전력을 보강할 예정입니다. 2027년 1분기는 운전 목표이며 현재 전원 인가·발전용량·계약금액은 공개되지 않았습니다.",
        "AAOI 현장발전 용량·계약금액": "실제 발전용량(MW)과 공급계약 금액이 공개되면 설치비·단위 출력 및 증설 대응 정도를 검산할 수 있습니다. 미공개 수치를 다른 프로젝트에서 차용하지 않습니다.",
        "AAOI SOFC 계획 용량·금액": "새로 공개된 용량·금액 목표는 확정 납품·설비투자가 아닙니다. 공급계약·허가·실제 설치규모와 분리해 추적합니다.",
        "AAOI SOFC 착공·장비반입": "연료전지 설비반입과 실제 착공은 발표 단계보다 진전됐지만 시운전·계통접속·안전 승인·전원 인가가 남아 있습니다.",
        "AAOI SOFC 설치·검수": "설비 설치·검수는 전원 인가 전 마지막 주요 관문입니다. 검사와 안전 승인이 끝났는지 별도로 확인합니다.",
        "AAOI 현장발전 전원 인가": "실제 상업운전이 확인되면 전력 공급 위험은 줄지만 AAOI 대만 공장의 고객인증·수율·800G/1.6T 출하는 별도 확인해야 합니다.",
        "AAOI 연료·전력 접속": "대만 현장 가스 공급·전력 접속과 현지 허가가 확보되면 발전설비 가동 지연 위험이 낮아집니다.",
        "AAOI 현장발전 보조금": "보조금 신청과 실제 승인·금액 지급은 구분해야 합니다. 확정 금액과 수혜 당사자만 사업비 계산에 반영합니다.",
        "AAOI SOFC 유지보수 계약": "전력설비 인도 이후 장기 유지보수 계약·스택 교체·원격관제는 Bloom 및 서비스 당사자의 반복매출 경로입니다. 최초 장비 공급계약과 분리합니다.",
        "AAOI 전력 확보→출하 검증": "전력 설비 가동 이후 고객별 800G·1.6T 생산 인증, 양품 수율, 실제 출하량과 매출 증가가 연결돼야 설비투자 효과가 입증됩니다.",
        "AAOI 현장발전 일정·공급 위험": "가스 계약·허가·설치·검수·2027년 1분기 전원 인가 일정의 지연은 대만 광통신 생산능력 증설의 선행 위험입니다.",
        "OCS 고객·주문·배치": "OCS는 광경로 자체를 바꾸는 별도 스위치입니다. NVIDIA의 OCP 참여·CPO 제품 판매를 OCS 구매로 오인하지 않고 실제 OCS 장비 계약·고객·배치 대수를 확인합니다.",
        "OCS 표준·상호운용성": "OCP의 광회로 스위칭 개방형 제어 인터페이스·상호운용성이 개선되면 신규 고객군의 장비 검증 비용을 낮출 수 있습니다. 표준 참여는 양산수주와 다릅니다.",
        "NPO 표준 제·개정": "화웨이 OPEN NPO의 다중공급자 규격 개정·호환성 인증은 NPO 공급망 진입조건을 바꿀 수 있습니다. MSA 발표만으로 고객 양산 물량이 생기지는 않습니다.",
        "NPO 공급사·생태계 확대": "OPEN NPO에 새 실공급사가 공식 편입되면 NPO 광엔진·모듈·연결부품의 후보군이 확대되지만 직접 납품은 별도 검증해야 합니다.",
        "NPO 고객·양산·계약": "화웨이 NPO 광연결이 확정 고객 주문·출하·양산으로 전환되는 경우에만 실제 장비·부품 매출 실현 신호입니다.",
        "광메모리 투자·개발자금": "대규모 자금조달은 광메모리 아키텍처의 개발·인력·테이프아웃·고객 샘플 비용을 감당할 수 있게 하지만, 그 자체가 성능 검증이나 양산 수주를 의미하지는 않습니다.",
        "광메모리·추론 아키텍처": "광학을 랙 간 네트워크가 아니라 가속기와 메모리 사이까지 끌어오면 HBM 용량·대역폭의 물리적 한계를 우회할 수 있어 추론 시스템 구조 자체를 바꾸는 신호입니다.",
        "광메모리 고객검증·상용화": "설계 목표를 넘어 실제 고객 샘플·통합 추론엔진·배치 일정이 확인되면 광메모리 아키텍처가 연구단계에서 매출 가능 단계로 넘어가는 핵심 검증 신호입니다.",
        "광메모리 성능·검증": "토큰 처리량·메모리 대역폭·용량·비트당 에너지가 실제 실리콘 또는 독립 벤치마크로 확인되면 광메모리의 경제성이 검증되는 신호입니다.",
        "VCSEL 광메모리 공급망": "볼란티스처럼 InP 외부레이저 대신 GaAs 기반 micro-VCSEL을 쓰는 구조가 양산되면 VCSEL 에피·레이저·패키징 공급망에 새로운 AI 매출 경로가 열릴 수 있습니다.",
        "광컴퓨팅 투자·양산확대": "자금조달이 고용 확대가 아니라 실제 고용량 생산·테스트·패키징·고객 배치 능력 확장에 쓰이면 광인터커넥트가 연구개발에서 양산 인프라 단계로 이동하는 신호입니다.",
        "광컴퓨팅 상용화·고객검증": "라이트매터·아야르 랩스·엑스케이프 등에서 샘플링·고객검증·생산·배치가 확인되면 광인터커넥트가 기술 시연에서 실제 AI 시스템 매출로 이동하는 신호입니다.",
        "Photonic Fabric 매출 램프": "마벨이 Celestial AI의 Photonic Fabric에서 실제 매출 개시·연환산 매출 가이던스를 확인하거나 상향하면 비상장 광인터커넥트 기술이 상장사 데이터센터 매출로 전환되는 직접 검증 신호입니다.",
        "Photonic Fabric 고객검증·수주": "고객 실명·설계 채택·검증 통과가 확인되면 기존 인수 발표와 매출 가이던스 사이의 실질적인 고객 관문을 통과했다는 신호입니다.",
        "Photonic Fabric 양산·출하": "Photonic Fabric의 생산·출하가 실제로 시작되면 인수 당시의 기술·매출 목표가 물량으로 전환되는 단계 변화입니다.",
        "Photonic Fabric 인수·통합": "Celestial AI 인수 완료 자체는 매출 발생이 아니라 Marvell 데이터센터 사업 안으로 기술·인력·개발비가 편입된 사건으로 분리해 봅니다.",
        "Photonic Fabric 광스케일업": "Celestial AI의 광 I/O를 패키지·시스템·랙까지 확장하는 구조는 전기식 스케일업 인터커넥트의 전력·거리 한계를 낮추는 마벨의 중장기 광연결 축입니다.",
        "광컴퓨팅·스케일업 인터커넥트": "GPU·XPU·메모리 사이 데이터 이동 병목을 광링크로 줄이는 구조가 확산되면 AI 인프라 가치가 연산칩에서 광엔진·레이저·패키징까지 넓어지는 신호입니다.",
        "FCC 광트랜시버 규제": "완제품 국적보다 부품 원산지·가치비중까지 규제가 내려오면 3.2T 세대의 공급사 선정과 레이저·InP·DSP 가치배분이 직접 바뀌는 정책 신호입니다.",
        "미국 광트랜시버 규제·법안": "FCC 상업시장 규제와 연방 국가안보시스템 조달 제한은 범위가 다르므로, 법안 통과·적용대상 확대 여부가 중국 광모듈의 실제 미국 매출 접근성을 바꾸는 신호입니다.",
        "InP 기판 병목": "InP 기판 수급·수출허가·증설은 EML·CW 레이저와 1.6T·3.2T 광모듈 출하량의 상류 한계를 결정해 LITE·COHR·AXTI의 물량·가격·가동률에 직접 연결됩니다.",
        "InP 기판 장기계약·생산능력": "Coherent·Lumentum 같은 광부품사가 6인치 InP 생산능력을 선지급·예약하면 1.6T·3.2T·CPO용 레이저 기판 수요가 단순 전망에서 실제 장기 발주로 넘어갔다는 강한 검증 신호입니다.",
        "InP 수출허가·공급망": "InP 수출허가·원산지·납기 변화는 광레이저와 1.6T·3.2T 광모듈의 실제 출하량을 좌우하는 상류 공급망 신호입니다.",
        "GaAs 광통신 기판·파운드리": "1.6T·CPO 전환으로 GaAs 기반 광소자·포토다이오드·레이저·파운드리 수요가 늘면 InP 병목을 보완하는 단거리 광링크와 광통신 소재 공급망의 별도 매출축이 커지는 신호입니다.",
        "1.6T 광모듈 제조·패키징 램프": "1.6T 광모듈의 고객 주문·출하·생산 램프가 파브리넷 같은 고정밀 광학 제조·패키징 업체의 데이터센터 매출로 실제 전환되는 신호입니다.",
        "광모듈 제조·패키징": "고속 광모듈 수요가 부품 단계에서 조립·정렬·검사·패키징 물량으로 내려오는지를 확인하는 제조 실행 신호입니다.",
        "광통신 제조": "광통신 수요가 실제 제조 물량·가동률·매출로 이어지는지를 확인합니다.",
        "CPO 광패키징 기판·양산": "CPO·SiPh의 광엔진과 전기 칩이 동일 패키지 안에서 양산 단계로 내려오면 패키지 기판·인터포저·광결합 구조가 실제 생산물량과 매출로 연결되는 직접 신호입니다.",
        "CPO 광패키징 기판·수율·열검증": "고집적 CPO 패키지의 휨·열팽창계수·삽입손실·저손실 특성·수율 검증은 광엔진과 ASIC을 같은 패키지에서 대량생산할 수 있는지를 좌우하는 핵심 병목입니다.",
        "CPO 광패키징 기판·인터포저": "CPO는 광학과 실리콘을 하나의 패키지 기판·인터포저 계층에서 통합하므로, 고밀도 배선·저손실·열안정성이 확보될수록 광연결의 전력·거리 병목을 줄일 수 있습니다.",
        "CPO 첨단패키징·COUPE": "CPO는 광엔진과 SiPh 칩을 정밀 패키징해야 하며, COUPE 같은 첨단패키징 생산능력·수율이 CPO 양산 속도를 직접 제한할 수 있습니다.",
        "CPO 경영진 교체·공급망 영향 전망": "황 CEO 사임은 공식 확인되었지만 CPO 투자·고객 계약·공급수량·양산 일정 변경은 보도된 우려와 구별합니다.",
        "Rubin HPC 신제품 발표": "엔비디아의 5만 CUDA 코어 이상 HPC GPU 발표는 신제품 공개이며 출하·고객 매출 확정은 아닙니다. 7세대 NVLink와 실제 고객 적용을 따로 감시합니다.",
        "Rubin HPC 고객·양산": "Rubin HPC의 실제 주문·출하, GPU 당 수량과 계약금액, 제조·패키징 수율, 고객 검수를 분리합니다.",
        "Lambda CPO 실제 가동": "Lambda 퀘벡 클러스터에 Blackwell Ultra GPU 1만 개 이상과 NVIDIA Photonics CPO 스위치가 실제 도입됐다는 고객사 발표입니다. TSMC COUPE 기반 미래 Spectrum-X 대량 양산과 동일한 사건이 아닙니다.",
        "Lambda CPO 후속 확장·계약": "새 CPO 클러스터의 고객·GPU 수·스위치 포트 수·광원 교체 및 재발주와 현금 회수 시점을 확인합니다.",
        "MI430X 로드맵·성능": "AMD MI430X는 과학계산용 FP64 로드맵이며 일부 비교 성능은 설계 추정입니다. 실제 양산품의 검증·고객 납품을 별도로 확인합니다.",
        "MI430X 고객·양산": "MI430X 실제 생산·판매가 확인되면 시스템별 GPU 수·계약·출하·검수·대금 회수로 연결합니다.",
        "Venice-X CPU 로드맵": "6세대 EPYC Venice-X의 캐시 확대 계획은 당장 납품·매출이 아닙니다.",
        "Venice-X 상용 출시": "고객 실사용·재주문·가격 및 고성능 컴퓨팅 서버 채택을 확인합니다.",
        "Lux 실제 연구자 가동": "미 에너지부 오크리지 Lux는 AMD MI355X를 사용하는 실가동 연구자용 슈퍼컴퓨터로 TOP500 세계 14위입니다. MI430X 미래 고객 계획과 혼동하지 않습니다.",
        "Lux 슈퍼컴 추가 발주": "이미 열린 Lux와 별개의 신규 발주·고객·GPU 수·계약금액을 확인합니다.",
        "한강 TOP500 세계 12위": "KISTI 한강은 342.6페타플롭스 실측·제68회 신규 진입 최고 순위지만 전체 순위는 12위입니다. 해당 순위 자체는 신규 GPU 주문이 아닙니다.",
        "한강 TOP500 순위 변화": "TOP500 공식 원본의 발표회차·성능·전력·등수 변경을 검증하고 국내 인프라 관련 신규 발주와 분리합니다.",
        "TOP500 전체 1위": "중국 LineShine가 2026년 11월 TOP500 전체 1위로, 국내 한강 신규 진입 1위와 다릅니다.",

        "COUPE W2W 진공본딩 장비·수율": "FUNDA 2026-11-13 전문가 추정 D2W 수율 80%·W2W 50%, 각각 안정적 양산 목표 90% 이상입니다. 진공 장비 시제품 2027년 하반기·성숙 2028년 전망과 실제 고객 검증을 분리합니다.",
        "COUPE 2차 검사 장비 선정": "FUNDA 조사상 Insertion 2 장비 공급사는 미정입니다. 향후 공급사 선정, 계약, 장비 성능·검사 처리량 검증, 고객 인증을 별개의 사건으로 추적합니다.",
        "COUPE 스위치 양산 일정·출하 위험": "FUNDA는 2027년 약 10만 대 전망 미달과 대규모 출하 2027년 말~2028년 지연 가능성을 제시했습니다. 엔비디아 기존 소량 출하와 SPIL의 2027년 15배·2028년 말 추가 2배 생산능력 계획은 실제 대량 출하와 다릅니다.",
        "CPO 검사·신뢰성 병목": "CPO 양산에서는 단순 광정렬보다 검사 처리량·번인·고출력 모듈 소켓·신뢰성 표준이 원가와 출하 속도를 좌우하는 병목으로 이동하고 있습니다.",
        "CPO 광엔진 수율·광결합": "광엔진 수율과 FAU·광섬유 결합 손실은 양품률과 테스트 시간을 동시에 좌우하므로 고객 양산 물량의 핵심 선행지표입니다.",
        "CPO 패키징·검사": "CPO가 시제품에서 양산으로 넘어갈수록 패키징·검사·광결합의 처리량과 수율이 실제 출하량을 결정합니다.",
        "국내 AI 광트랜시버 수주": "옵티코어의 400G·800G AI 데이터센터 광트랜시버가 실제 PO·공급계약으로 확인되면 국내 광통신 테마가 아니라 현재 매출로 연결되는 직접 신호입니다.",
        "국내 AI 광트랜시버 납기·검수": "납품·검수 일정 변경은 수주금액 자체보다 매출 인식 시점을 바꾸므로 계약기간 연장·검수 완료 여부를 별도 추적해야 합니다.",
        "국내 AI 광트랜시버": "국내 AI 데이터센터용 400G·800G 광트랜시버의 고객·수주·양산 연결을 확인하는 신호입니다.",
        "국내 1.6T 고객검증·샘플": "오이솔루션의 ELSFP·EML 샘플이 고객 검증을 거쳐 양산 채택되면 1.6T AI 네트워킹 매출이 개발 단계에서 실제 주문 단계로 넘어가는 신호입니다.",
        "국내 광통신 수주·양산": "국내 광통신 신제품이 실제 수주·출하·양산으로 전환되는지 확인하는 매출 검증 신호입니다.",
        "국내 광통신": "국내 광통신 업체의 800G·1.6T 제품 개발이 고객 검증·주문으로 연결되는지 확인하는 신호입니다.",
        "ADST CPO 정렬·검사 수주": "성호전자의 CPO 연결은 필름 기판이 아니라 자회사 ADST의 광섬유·렌즈 정렬, 검사·조립 장비 수주입니다. 신규 PO·계약금액·고객·납기가 실제 매출로 연결되는지를 확인하는 직접 신호입니다.",
        "ADST CPO 정렬·검사 양산": "ADST 장비가 검수·납품을 넘어 고객 양산라인에서 반복 투입되면 CPO 기대가 실제 장비 매출과 서비스 수요로 전환되는 신호입니다.",
        "ADST CPO 정밀정렬·검사": "CPO는 광엔진·FAU·렌즈·광섬유의 결합 손실과 정렬 오차가 수율을 좌우하므로 나노미터급 정렬·검사 장비의 채택이 핵심 양산 관문입니다.",
        "ADST CPO 장비": "성호전자 자회사 ADST의 CPO 장비 사업이 신규 고객·수주·검수·양산으로 확장되는지를 추적합니다.",
        "POET ELS 상용화·고객검증": "POET Optical Interposer와 외장광원 조합이 샘플·검증·주문·양산으로 넘어가면 하이브리드 집적 기술이 실제 CPO 매출로 전환되는 신호입니다.",
        "POET ELS·하이브리드집적": "POET의 Optical Interposer와 외장광원 결합은 레이저·광소자·전자소자를 칩 스케일에서 통합하는 CPO 경로이지만 고객·양산 확인 전에는 기술·협력 단계입니다.",
        "POET 광엔진 상용화": "POET 광엔진의 고객 샘플·주문·출하가 확인되면 하이브리드 집적 플랫폼이 개발 단계에서 반복 가능한 제품 매출로 이동하는 신호입니다.",
        "POET 광엔진·하이브리드집적": "POET의 수동 정렬 기반 Optical Interposer는 CPO·플러거블 광엔진의 조립 복잡도와 비용을 낮출 수 있는 제조 경로입니다.",
        "TFLN 400G/lane": "400G/lane TFLN 변조기가 실험실 성능을 넘어 고객 검증·생산으로 이동하면 3.2T 이상 광링크의 전력·대역폭 병목을 완화하는 차세대 경로가 됩니다.",
        "TFLN 고객검증·양산": "TFLN은 CPO의 필수 단일 해법이 아니라 SiPh·InP와 경쟁·보완하는 변조기 경로입니다. 고객 검증·파운드리·대량생산이 확인돼야 실제 매출 단계로 봅니다.",
        "TFLN 광변조기": "박막 리튬니오베이트는 높은 변조 대역폭과 낮은 구동전압을 노리는 차세대 광변조기 경로지만 현재 CPO 전체를 대체하는 확정 표준은 아닙니다.",
        "ELSFP 블라인드메이트·광결합": "ELSFP의 블라인드메이트 커넥터는 외장 레이저를 현장 교체 가능하게 하면서 낮은 삽입손실과 정밀 정렬을 확보해야 하므로 CPO 서비스성·광결합 수율의 핵심 연결부품입니다.",
        "ELSFP 신뢰성·서비스성": "외장 레이저를 고열 ASIC 패키지 밖으로 이동하고 현장 교체 가능하게 만드는 것이 ELSFP의 핵심 목적이므로 수명·열·교체성 검증은 CPO 가동률과 유지보수 비용을 좌우합니다.",
        "ELSFP 연결부품": "ELSFP 표준 연결부품의 고객 채택·양산은 외장광원이 개별 데모에서 멀티벤더 생태계로 넘어가는 신호입니다.",
        "ELS 외장광원·양산": "Coherent·Lumentum 등의 고출력 InP CW 외장광원이 고객 샘플·장기계약·양산으로 넘어가면 CPO의 열·서비스성 병목을 해결하는 직접 매출 신호입니다.",
        "ELS 외장광원 신뢰성": "외장광원의 핵심은 레이저를 고열 패키지에서 분리해 열부하와 고장 교체 위험을 낮추는 것입니다. 수명·온도별 출력·현장교체 검증이 실제 채택을 좌우합니다.",
        "ELS 외장광원": "CPO 외장광원은 SiPh 광엔진에 고출력 CW 빛을 공급하며 레이저를 ASIC 패키지 밖으로 분리해 열관리와 서비스성을 개선하는 구조입니다.",
        "200G/lane 구리 연장기술": "200G/lane에서 수동 DAC 도달거리가 약 1m 수준으로 짧아지는 반면 ACC·리드라이버·co-packaged copper가 2m 이상 구간을 연장하면 CPO 전환 시점을 일부 늦출 수 있습니다.",
        "200G/lane 구리 도달거리": "200G/lane 수동 구리는 약 1m 수준의 도달거리 제약이 생겨 단일 랙을 넘는 scale-up에서 광연결 필요성이 커지는 구조적 병목입니다.",
        "400G/lane 구리 한계": "400G/lane으로 올라가면 구리 도달거리·손실·전력 한계가 더 악화돼 NPO/CPO 같은 광연결 전환 압력이 커지는 장기 촉발 요인입니다.",
        "3.2T 전환": "차세대 광링크가 시제품에서 고객 검증·양산으로 넘어가면 광 DSP·레이저·모듈의 다음 매출 사이클 선행신호입니다.",
        "CPO·실리콘 포토닉스": "스위치와 광학을 더 가깝게 결합해 전력·대역폭 병목을 줄이는 구조 변화로, 기존 플러거블 광모듈의 가치 배분까지 바꿀 수 있습니다.",
        "1.6T 전환": "800G에서 1.6T로 실제 출하가 이동하는 신호로, 광 DSP·레이저·고밀도 연결부품의 현재 매출 증가와 직접 연결됩니다.",
        "공급 병목·가격": "수요가 공급능력을 앞서는지 확인하는 신호입니다. 평균판매단가에는 긍정적일 수 있지만 고객 데이터센터 가동 지연은 역풍입니다.",
        "수주·실적": "기술 기대가 실제 고객 주문·백로그·매출로 전환되는지 확인하는 가장 강한 검증 신호입니다.",
        "유리기판·첨단 패키징": "고밀도 AI 패키징의 휨·배선·열 문제를 줄이는 방향으로 채택이 늘면 Corning의 신규 AI 매출 경로가 열릴 수 있습니다.",
        "광통신": "GPU 수 증가로 랙·데이터센터 사이 데이터 이동량이 커지면서 구리 대신 광 연결 비중이 상승하는 구조적 수혜 신호입니다.",
        "랙 내부 인터커넥트": "GPU·CPU·메모리 사이 데이터 이동 지연을 줄여 비싼 가속기의 실제 이용률을 높이는 부품 수요와 연결됩니다.",
        "AI 네트워킹": "AI 성능 병목이 단일 GPU 연산력에서 데이터 이동·네트워크 전체로 넓어지는 흐름을 확인하는 신호입니다.",
        "광 링크 통합·수직계열화": "레이저·정밀광학·실리콘포토닉스·특수광섬유·수신부를 한 회사가 통합 공급하면 AI 광학의 가치가 개별 부품에서 전체 링크 설계·조립·테스트로 이동하는 신호입니다.",
        "고객·장기계약": "고객 협업이 장기계약과 앵커 고객으로 전환되면 기술 기대가 반복 가능한 양산 매출로 넘어가는 강한 검증 신호입니다.",
        "광학 콘텐츠 가치": "스위치·xPU당 광학 콘텐츠 금액이 높아지면 같은 AI 설비투자 안에서도 광학 부품·어셈블리의 매출 몫이 커지는 신호입니다.",
        "칩 간 광연결": "광 연결이 랙·패키지 경계를 넘어 칩 간 연결로 들어가면 2029~2030년 이후 메모리·가속기 패키징 구조까지 바꿀 수 있는 장기 재평가 신호입니다.",
        "특수광섬유": "범용 광섬유가 아니라 편광유지·모드매칭·멀티코어 같은 고부가 특수광섬유의 증설·양산이 확인되면 CPO·NPO 내부 콘텐츠 확대와 직접 연결됩니다.",
        "SiPh 파운드리": "대형 광모듈사의 실리콘포토닉스 설계가 외부 파운드리 양산으로 연결되면 삼성전자 등 파운드리의 신규 AI 매출 경로가 열리는 신호입니다.",
        "CPO 장비 수주·가시성": "CPO·SiPh 양산 전에 정밀 정렬·광 결합 장비 주문이 먼저 차는 선행신호입니다. 주문 가시성이 늘면 고객이 실제 양산 설비투자 예산을 집행하고 있다는 뜻에 가깝습니다.",
        "CPO 장비 증설·가동률": "장비업체가 신규 라인·공장·조립능력을 늘리는 것은 수주가 단기 샘플을 넘어 반복 양산 수요로 전환될 가능성을 보여주는 설비투자 신호입니다.",
        "CPO 장비 출하·양산": "정밀 모션·광 결합 장비가 실제 출하·양산으로 넘어가면 CPO 기술 발표가 제조현장 CAPEX와 매출로 연결됐다는 직접 증거입니다.",
        "CPO 장비 고객검증·도입": "글로벌 광통신 고객이나 OSAT 인증·검증 통과는 장비가 시험평가를 넘어 실제 생산라인에 채택될 가능성을 높이는 핵심 관문입니다.",
        "CPO 정밀정렬·광결합 장비": "CPO 제조의 나노미터급 정렬·광 결합·FAU 공정 장비 수요가 늘면 광학 부품뿐 아니라 생산장비까지 AI 인프라 설비투자 수혜가 확산되는 신호입니다.",
    }
    return mapping[category]


def risk_for(category: str) -> str:
    mapping = {
        "SPIL CPO 광엔진 생산능력": "광엔진 조립 수율·광학 정렬·고온 신뢰성·검사시간·레이저 공급·고객 승인이 실제 출하의 관문입니다. 목표 수치만으로 수주·실적을 확정하지 않습니다.",
        "SPIL CPO 증설·양산 일정 변경": "광엔진 조립 수율·광학 정렬·고온 신뢰성·검사시간·레이저 공급·고객 승인이 실제 출하의 관문입니다. 목표 수치만으로 수주·실적을 확정하지 않습니다.",
        "SPIL CPO 양산·출하": "광엔진 조립 수율·광학 정렬·고온 신뢰성·검사시간·레이저 공급·고객 승인이 실제 출하의 관문입니다. 목표 수치만으로 수주·실적을 확정하지 않습니다.",
        "SPIL CPO 소량·시험생산": "광엔진 조립 수율·광학 정렬·고온 신뢰성·검사시간·레이저 공급·고객 승인이 실제 출하의 관문입니다. 목표 수치만으로 수주·실적을 확정하지 않습니다.",
        "SPIL CPO 수율·검사": "광엔진 조립 수율·광학 정렬·고온 신뢰성·검사시간·레이저 공급·고객 승인이 실제 출하의 관문입니다. 목표 수치만으로 수주·실적을 확정하지 않습니다.",
        "SPIL CPO 장비·공급계약": "광엔진 조립 수율·광학 정렬·고온 신뢰성·검사시간·레이저 공급·고객 승인이 실제 출하의 관문입니다. 목표 수치만으로 수주·실적을 확정하지 않습니다.",
        "스타링크 위성 광학 공급업체 개발": "광학 정렬·정밀 가공·환경 신뢰성, 공급사 승인·실제 발주를 구분합니다.",
        "스타링크 위성 광학 부품 조달": "복수 공급사 경쟁·내재화·품질 승인·납품 일정에 따라 외부 공급망 매출이 달라집니다.",
        "SpaceX AI 데이터센터 네트워크 조달": "채용은 채택·수주가 아닙니다. 공급사 승인·생산능력 예약·실제 발주와 납품을 별도 확인합니다.",
        "스타링크 위성 광트랜시버 개발": "환경·성능·신뢰성 검증, 수량과 상용 출하 여부가 별도 관문입니다.",
        "아비세나 시리즈 C 투자유치": "광원 배열 결합 수율·다중코어 광섬유 정렬, 고온 신뢰성·검사시간, 고객 승인과 상용 생산능력이 매출의 관문입니다. 투자자별 금액·확정 구매계약은 미공개입니다.",
        "아비세나 투자유치": "자금 조달만으로 고객 승인·매출·양산이 보장되지 않습니다.",
        "아비세나 평가제품·커넥터 검증": "평가제품 성능을 대량생산 수율·실사용 장기 신뢰성과 혼동하지 않습니다.",
        "아비세나 상용화 일정": "출시 목표가 미뤄지거나 고객 승인·광결합 수율이 낮을 위험입니다.",
        "아비세나 고객·공급계약": "검증·설치·납기·대금 회수 지연 및 주문 취소를 확인합니다.",
        "아비세나 고객 검증·샘플": "고온 동작 검사·다중 채널 결합 손실·불량률이 검증과 출하를 지연할 수 있습니다.",
        "아비세나 실제 양산·상용화": "초기 생산수율·패키징 비용·반품·교환 비용과 반복구매를 확인합니다.",
        "아비세나 제조공정 협력": "공동 연구와 양산능력·실제 계약의 차이, 광원·검출기·광섬유 공급망을 확인합니다.",
        "애플 데이터센터 광연결 연구개발·채용": "구형 채용 공고를 신규 진입·계약으로 오인할 위험이 있습니다. 광결합 손실·레이저 발열·패키징 수율·검사시간과 고객 인증·양산 비용이 아직 미확정입니다.",
        "애플 광연결 고객·공급계약": "루머·협의와 계약·발주를 구분하고, 공급사 실명·최소 구매약정·검수 및 대금회수 조건을 확인해야 합니다.",
        "애플 광연결 실제 양산·출하": "광학 정렬·고온 신뢰성·수율·광원 안정성과 고객 검수 지연이 실제 매출을 낮출 수 있습니다.",
        "애플 광연결 고객 검증·시험": "시제품 성공 이후 광학 결합 수율과 고온동작 검사·현장 교체 신뢰성 확보가 지연될 수 있습니다.",
        "3M·Amazon 주식매수권 계약": "60억달러는 구매 의무가 아니므로 실제 구매 미달, 주식 희석, 계약변경·취소를 점검합니다.",
        "3M·Amazon 구매 실적·권리확정": "권리확정과 매출 인식·현금 유입은 다른 사건이며 고객 구매 지연 위험이 있습니다.",
        "3M·Amazon 광연결 추가 계약·출하": "커넥터 광결합 손실·오염·검수 지연·보증 비용에 따라 실제 실적이 달라집니다.",
        "3M·Microsoft 기존 EBO 협력": "공동개발·도입 결정이 실제 수주·반복납품으로 이어지지 않을 수 있습니다.",
        "3M·Microsoft EBO 추가 납품": "장기 광학 신뢰성, 설치·검수 시간, 현장 세척·교체비가 매출총이익률을 훼손할 수 있습니다.",
        "TrendForce 광섬유 현물·공급 부족": "현물가격 2.8~5배 이상 전망이 장기 판매 평균단가 상승으로 그대로 전가되지는 않습니다.",
        "광섬유 현물가격·공급 전망 변경": "모재 수율·재고·증설 18~24개월 지연, 수요 둔화 이후 공급과잉이 역풍입니다.",
        "광섬유·모재 증설·장기계약": "모재 증착·인발 장비 병목과 케이블 고객 인수검사·납기 차질에 주의해야 합니다.",
        "대한광통신 미국향 1차 수주": "기존 계약 재보도와 실제 출하를 혼동하면 수주를 중복 계산하게 됩니다.",
        "대한광통신 미국향 2차 계약": "과거 355억원 계약은 신규 10월 수주가 아니며 매출 인식은 납품·검수 이후입니다.",
        "대한광통신 미국향 2차 실제 출하": "선적이 시작돼도 운송비·검수지연·품질보증·환율 때문에 분기 이익 반영이 늦을 수 있습니다.",
        "대한광통신 미국향 3차 수주": "기존 2차 증액정정과 진정한 3차 신규수주를 분리해야 합니다.",
        "대한광통신 미국향 검수·매출": "광섬유 품질·수율·원자재 원가·고객 채권 회수 위험이 있습니다.",
        "OOI 실제 양산·출하": "GPU/HBM 발열과 광엔진의 고온 수명·휨·광결합 수율이 불량 비용·검사 처리량·반품 및 보증충당금을 키울 수 있습니다.",
        "OOI 고객·파운드리 검증": "고온 동작 검사, 열응력, FAU 정렬·삽입손실, 보험·인증 문제로 채택과 검수·매출 인식이 늦어질 수 있습니다.",
        "OOI 연산칩 패키지 실제 통합": "광엔진이 연산칩과 동일 인터포저를 공유하면 열·휨·수율·교체성 제약이 커져 양산 원가가 높아질 수 있습니다.",
        "OOI 광패키징 수율·고온 신뢰성": "광결합 수율·신뢰성 시험 기간·고온 검사 시간·정렬 오차가 목표에 못 미치면 차세대 OOI 양산 채택이 지연될 수 있습니다.",
        "DWDM 측정 성능 향상": "파장간 간섭·레이저 열안정성·손실·파장 제어와 검사시간이 실제 고객 신뢰성 인증 병목입니다.",
        "DWDM 256Gb/s 기존 연구": "실험실 성능을 실제 장기 신뢰성·다중공급사 고객 검증으로 연결하기 전에는 생산계획이나 매출로 환산할 수 없습니다.",
        "OOI 2026년 시제품 기존 발표": "연구 발표를 상용화로 오인하지 않아야 하며 고온 수명·2.5D 패키징 수율·Feynman 채택 지연 가능성이 남습니다.",
        "크레도 SRMO 표준 최종 승인": "표준 승인만으로 고객주문이 확정되지는 않으며 광출력·고온수명·광결합 오차와 보험·현장 교체성 검증이 남습니다.",
        "크레도 SRMO 표준화 협력": "규격 초안·검증·OCP 승인 목표인 2027년이 밀리면 고객 채택과 공급망 수율 램프가 늦어집니다.",
        "크레도 6.4T NPO 실제 양산·출하": "광엔진 결합 정밀도, 레이저 발열, 수율, 고온동작 검사시간, 고객 인증·반품률이 최우선 위험입니다.",
        "크레도 NPO 고객 인증·수주": "NPO 광결합 수율 저하와 현장 교체·열관리 제약이 양산 마진·고객 승인일을 압박할 수 있습니다.",
        "크레도 6.4T NPO 상용화 전망": "구리 AEC 연장기술과 CPO 경쟁, 광엔진 수율, 표준 지연으로 2028 회계연도 양산이 미뤄질 수 있습니다.",
        "크레도 광학사업 가이던스 변경": "기존 AEC 매출의 잠식·광모듈 외주 조립비·수율로 전체 영업이익률이 기대보다 낮을 수 있습니다.",
        "크레도 2027 광학매출 목표": "2027 회계연도 6억달러 이상 목표가 광학 제품별 고객주문·양산수율·현금회수로 이어지는지 확인해야 합니다.",
        "크레도 1.6T 광케이블 실제 출하": "광출력·연결 안정성·고객별 반품·교환 접수가 수익성과 재주문에 영향을 미칩니다.",
        "크레도 광케이블 고객 주문·인증": "성능은 충족해도 고객 도입 전력·검증기간·광섬유 단가로 채택이 지연될 수 있습니다.",
        "크레도 1.6T 광케이블 출시계획": "기존 AEC 대비 상대 전력·현장 신뢰성 이점이 낮으면 2027 출하 목표를 실현하기 어렵습니다.",
        "크레도 메모리 연결 상용화": "메모리 채널·핀·고온신뢰성·고객 소프트웨어 호환성 병목이 실제 계약을 늦출 수 있습니다.",
        "크레도-AMD 메모리 연결 시연": "시연과 고객 구매는 별개이며 원가·지연시간·메모리 통합의 신뢰성 검증이 남습니다.",
        "크레도 광트랜시버 양산·출하": "CPO/NPO 고온신뢰성·광결합 손실·검사시간·제품 불량이 반복매출과 영업이익률을 훼손할 수 있습니다.",
        "크레도 광트랜시버 고객 채택": "고객 평가 통과가 실제 대량 출하를 보장하지 않습니다.",
        "메타·코닝 광섬유 계약": "최대 약정 금액과 실제 집행·매출 인식은 다르며 케이블 공장 증설·검수 지연 가능성이 있습니다.",
        "메타 IceCube 스위치 사양": "포트 수는 실제 광모듈 설치 대수가 아니며 정격 전력·냉각·시험 시간·가동률이 병목입니다.",
        "메타 Tahan 스위치": "스위치 출하 이후에도 광모듈과 구리 전송의 혼합 구성으로 교체 시점이 지연될 수 있습니다.",
        "메타 광모듈 공급계약·인증": "수율·고온 동작 검사·제품 신뢰성·가격·미국 규제 범위가 고객 채택과 매출 시기를 바꿉니다.",
        "메타 NPO·CPO 실제 도입": "FAU 정렬 오차·광결합 손실·열·보험·인증 기간 때문에 6~24개월 전환이 늦어질 수 있습니다.",
        "메타 NPO·CPO 공식 도입 일정": "전력·광원·FAU 수율·재고 및 FCC 최종규칙 미확정 시 공식 계획도 지연될 수 있습니다.",
        "메타 광모듈 재고 확보": "재고 선확보가 제품 전환·주문 앞당김이라면 향후 주문 소진과 평균판매단가 하락을 유발할 수 있습니다.",
        "루멘텀 AI 광부품 생산능력 예약": "예약된 생산능력과 취소 불가 발주·가격확정·매출인식은 다릅니다. 고객 선주문·다중 공급망 전환·광 패키징 수율·인증기간이 실현 물량을 낮출 수 있습니다.",
        "루멘텀 2030년 고객 생산능력 선점": "구속력 없는 물량 예약, 고객 이중공급 전략, 가격 재협상, 신공장 수율 위험 때문에 실제 매출은 예약 규모와 다를 수 있습니다.",
        "루멘텀 과거 2028년 예약 전망": "과거 전망을 최신 신규계약으로 다시 발송하면 장기 수주잔고를 중복 계산하게 됩니다.",
        "루멘텀 제품별 수요 미충족률": "70%·30%가 서로 다른 제품군인데 전사 부족률로 확대하면 생산량·평균판매단가와 매출 예상치가 과장됩니다.",
        "루멘텀 일본 공장 생산능력": "장비 12배 증설 주장과 12배 양품 출하·매출 증가는 다릅니다. InP 결정 성장·수율·포토다이오드 검사·열·신뢰성·고객 인증이 병목입니다.",
        "루멘텀 일본 증설 투자 규모": "공장 인허가·설비 납기 3~5년·현금 소진·고정비·수요 변동으로 3억5,000만 달러 투자 회수가 지연될 수 있습니다.",
        "루멘텀 일본 실제 생산능력 증설": "신규 라인 초기 수율과 고온 동작 검사·레이저 수명 검증 지연이 고객 납품과 매출 인식을 늦출 수 있습니다.",
        "루멘텀 고객 증설비용 분담": "고객의 설비투자 분담 약정이 취소·감액되거나 현금 입금 전에 설비 투자부터 실행되면 자금조달 부담이 남습니다.",
        "루멘텀 신사업 인수·확장": "인수대금·통합비용·특허·고객인증 중복으로 단기 영업현금흐름과 총자산이익률이 악화될 수 있습니다.",

        "AAOI 현장발전 EPC 추진": "전력망·가스 공급·허가·부지 설치·보험과 SOFC 초기 고장으로 2027년 1분기 가동 목표가 지연될 수 있습니다.",
        "AAOI 현장발전 용량·계약금액": "정격출력과 실제 연속 가동률이 다르며 보조금·설치비·천연가스 가격·정비비를 반영해야 실질 단위 원가를 판단할 수 있습니다.",
        "AAOI SOFC 계획 용량·금액": "계획 용량과 계약 물량·실제 설치 용량이 다를 수 있으며, 가스·인허가·설치비·후속 유지보수 비용이 달라집니다.",
        "AAOI SOFC 착공·장비반입": "현장 배관·방재·계통 보호·고온 설비 인허가와 시운전의 지연 위험이 남습니다.",
        "AAOI SOFC 설치·검수": "설비 설치를 마쳐도 신뢰성 검사·안전 인수·가스 연결과 전력 계통 검증 실패 시 전원 인가가 지연될 수 있습니다.",
        "AAOI 현장발전 전원 인가": "연료전지 가동률·정비 정지·가스 공급·백업전원이 부족하면 실제 광모듈 라인 가동률 증가는 제한됩니다.",
        "AAOI 연료·전력 접속": "현지 연료 공급·계통 보호설비·가스 안전 승인·보험 조건에 문제가 있으면 전원 공급이 늦어집니다.",
        "AAOI 현장발전 보조금": "정부 심사·지급 지연이나 승인액 축소가 프로젝트 순설비투자와 투자회수기간을 바꿀 수 있습니다.",
        "AAOI SOFC 유지보수 계약": "SOFC 연료비·유지보수·스택 교체 주기와 가동률·보증충당금이 실제 반복매출 마진을 바꿀 수 있습니다.",
        "AAOI 전력 확보→출하 검증": "전력을 확보해도 고객별 제품 인증·광엔진 수율·1.6T 검사 시간·핵심 광부품 병목으로 출하가 자동 증가하지 않을 수 있습니다.",
        "AAOI 현장발전 일정·공급 위험": "2027년 1분기를 넘겨 전원 인가가 밀리면 신규 공장 고정비 부담과 광트랜시버 납기 위험이 먼저 나타납니다.",
        "OCS 고객·주문·배치": "OCS 제어 소프트웨어와 스위치 재구성 지연·광경로 차단·고장복구가 GPU 가동률을 떨어뜨리면 채택과 재주문이 지연될 수 있습니다.",
        "OCS 표준·상호운용성": "규격 합의 뒤에도 실제 다중업체 상호운용성·제어 인터페이스·운영 자동화 검증에 실패하면 설치가 지연됩니다.",
        "NPO 표준 제·개정": "CPO와 경쟁하는 NPO의 광결합·삽입손실·외장광원·서비스성·온도별 신뢰성 조건이 규격을 충족하지 못하면 인증이 지연됩니다.",
        "NPO 공급사·생태계 확대": "협약 참여와 실제 품질인증·PO가 다르며 공급사 추가가 가격 하락 또는 초기 품질관리 부담을 키울 수 있습니다.",
        "NPO 고객·양산·계약": "고객 인증·초기 수율·광결합 정렬·패키징 검사에서 병목이 생기면 계약 물량의 출하·검수·매출 인식이 지연됩니다.",
        "광메모리 투자·개발자금": "투자금 유치는 기술 검증이 아닙니다. 목표 토큰속도·메모리 용량·비트당 에너지가 실제 실리콘·독립 벤치마크·고객 샘플로 확인되지 않으면 밸류체인 기대만 앞설 수 있습니다.",
        "광메모리·추론 아키텍처": "현재 공개 수치는 대부분 회사의 설계목표이므로 실리콘 존재 여부·메모리 종류·패키징 수율·실제 토큰당 비용이 검증되지 않으면 기대가 매출로 이어지지 않을 수 있습니다.",
        "광메모리 고객검증·상용화": "2027 고객 인도 일정이 지연되거나 고객 실명이 공개되지 않은 채 샘플 단계에 머물면 상용화 시점이 뒤로 밀릴 수 있습니다.",
        "광메모리 성능·검증": "시뮬레이션·설계목표와 실측치를 혼동하면 안 되며, 대형 모델에서의 지연시간·전력·오류율·메모리 일관성 검증이 실패할 수 있습니다.",
        "VCSEL 광메모리 공급망": "micro-VCSEL 수율·열안정성·수명·웨이퍼 공급과 고밀도 패키징 정렬 난도가 병목이 되면 InP 회피 효과가 줄어들 수 있습니다.",
        "광컴퓨팅 투자·양산확대": "대규모 자금이 있어도 고용량 생산수율·패키징·레이저 수명·테스트 시간이 해결되지 않으면 설비 확장이 매출보다 먼저 비용 부담으로 나타날 수 있습니다.",
        "광컴퓨팅 상용화·고객검증": "고객검증·패키징 수율·레이저 신뢰성·표준화 일정이 늦어지면 대량배치가 지연될 수 있습니다.",
        "Photonic Fabric 매출 램프": "인수 당시 제시된 매출 시점·연환산 매출 목표가 고객 일정 또는 양산수율 때문에 늦어지면 마벨의 광스케일업 재평가 시점도 함께 밀릴 수 있습니다.",
        "Photonic Fabric 고객검증·수주": "고객 발표가 설계 검토나 평가 단계에 머물고 실제 주문·검증 통과로 이어지지 않으면 매출 시점이 늦어질 수 있습니다.",
        "Photonic Fabric 양산·출하": "초기 출하가 고객 인증·수율·패키징 문제로 반복 양산에 이어지지 않으면 출하 뉴스가 일회성 검증에 그칠 수 있습니다.",
        "Photonic Fabric 인수·통합": "인수 완료 이후 통합 비용은 발생하지만 고객·제품 통합과 매출 개시가 늦어지면 단기 비용이 먼저 나타날 수 있습니다.",
        "Photonic Fabric 광스케일업": "스케일업 표준 경쟁, 패키징 수율, 외부 레이저·광엔진 비용이 기대보다 높으면 대량 채택 속도가 늦어질 수 있습니다.",
        "광컴퓨팅·스케일업 인터커넥트": "광링크가 구리 대비 비용·전력·유지보수 우위를 충분히 입증하지 못하거나 표준 경쟁이 길어지면 채택 속도가 늦어질 수 있습니다.",
        "FCC 광트랜시버 규제": "3.2T·65% 같은 시장 시나리오가 최종 규정에서 바뀌거나, 미국 제조요건이 더 엄격해지면 예상 수혜기업과 공급망 구조가 달라질 수 있습니다.",
        "미국 광트랜시버 규제·법안": "연방 국가안보시스템 조달 제한을 전체 상업용 데이터센터 금지로 확대해석하면 실적 민감도를 과대평가할 수 있습니다.",
        "InP 기판 병목": "중국 수출허가·원산지 규제가 강화되면 InP 가격 상승의 수혜보다 공급중단·고객 이원화가 먼저 나타날 수 있습니다.",
        "InP 기판 장기계약·생산능력": "선지급·예약 계약이 있어도 6인치 결정성장 수율·파일럿→양산 전환·수출허가가 지연되면 고객의 예약 물량을 실제 출하하지 못할 수 있습니다.",
        "InP 수출허가·공급망": "허가 완화가 공급 정상화로 이어지면 가격·리드타임 프리미엄이 빠르게 축소될 수 있고, 반대로 규제 강화 시 출하 자체가 막힐 수 있습니다.",
        "GaAs 광통신 기판·파운드리": "GaAs 수요가 1.6T 광통신이 아니라 스마트폰·위성 등 다른 응용에 더 크게 좌우되면 AI 데이터센터 수혜 민감도를 과대평가할 수 있습니다.",
        "1.6T 광모듈 제조·패키징 램프": "고객 집중도와 모듈 세대 전환 속도가 높아 1.6T 주문이 특정 고객의 일정 변경에 민감할 수 있고, 수율이 낮으면 외형 성장보다 원가 부담이 먼저 나타날 수 있습니다.",
        "광모듈 제조·패키징": "광통신 수요 증가가 곧바로 파브리넷의 고마진 매출 증가를 뜻하지 않으며 제품 혼합·고객 집중·가동률을 함께 봐야 합니다.",
        "광통신 제조": "수요 기대만 있고 실제 고객 주문·생산·출하가 없으면 제조 매출로 연결되지 않습니다.",
        "CPO 광패키징 기판·양산": "양산 발표 뒤에도 고객 인증·가동률·반복 주문이 따라오지 않으면 초기 출하가 일회성에 그칠 수 있고, 패키지 기판 수율 저하는 매출총이익률을 먼저 압박할 수 있습니다.",
        "CPO 광패키징 기판·수율·열검증": "대형 패키지의 휨·열팽창 불일치·광결합 오차·삽입손실이 높으면 재작업과 검사시간이 늘고 양품률이 떨어져 고객 승인과 양산 일정이 지연될 수 있습니다.",
        "CPO 광패키징 기판·인터포저": "유리기판·유리인터포저는 TGV 성숙도와 대량생산 수율이 아직 핵심 변수이고, 기존 ABF·실리콘 인터포저가 예상보다 오래 유지되면 신소재 기판 전환 시점이 늦어질 수 있습니다.",
        "CPO 첨단패키징·COUPE": "CPO가 AI 칩과 동일한 2.5D·3D 패키징 자원을 놓고 경쟁하면 생산능력 확보가 늦어지고, 패키징 수율 저하는 광엔진보다 더 큰 출하 병목이 될 수 있습니다.",
        "CPO 경영진 교체·공급망 영향 전망": "업계 분석과 실질적인 CPO 로드맵 변경을 혼동하면 채택 시점·매출 영향이 과장됩니다.",
        "Rubin HPC 신제품 발표": "발표사양·양산수율·HBM 공급·NVLink 신뢰성·전력 및 냉각과 제품 출시 시점을 분리해야 합니다.",
        "Rubin HPC 고객·양산": "고온 동작 검사, 칩 수율·열·패키징 및 주문 취소·검수 지연이 매출 인식에 영향을 줄 수 있습니다.",
        "Lambda CPO 실제 가동": "첫 대규모 설치와 공급 생태계 전체 양산 성숙도는 다릅니다. 광원 수명·열·결합 손실·재작업 비용과 검수 규모를 확인해야 합니다.",
        "Lambda CPO 후속 확장·계약": "초기 실측 성과가 다른 고객의 양산 수율·가격·인증으로 동일하게 재현된다는 보장은 없습니다.",
        "MI430X 로드맵·성능": "AMD 설계 성능 추정은 실제 고객 벤치마크가 아니며 FP64 소프트웨어·HBM 수율·전력 효율이 제약입니다.",
        "MI430X 고객·양산": "광대역 메모리 공급, FP64 실제 성능, OEM 시스템 검증 및 현장 전원 인가 지연이 출하 위험입니다.",
        "Venice-X CPU 로드맵": "L3 캐시 확대 목표와 실제 양산 수율·메모리 대역폭·소프트웨어 적합성이 달라질 수 있습니다.",
        "Venice-X 상용 출시": "가속기 대비 CPU 활용도, 고객별 설계 검증, 출시 단가·공급능력에 주의합니다.",
        "Lux 실제 연구자 가동": "연구자 개방과 전체 가동률·유료 운영매출은 별개이며 전력·냉각·장기 유지보수 비용이 있습니다.",
        "Lux 슈퍼컴 추가 발주": "추가 계약은 기존 시스템 구축비와 구분해 납품·검수·지급 조건을 확인해야 합니다.",
        "한강 TOP500 세계 12위": "TOP500 순위는 HPL 성능이며 실제 이용률·전력 비용·연구과제 활용·추가 설비투자와 다릅니다.",
        "한강 TOP500 순위 변화": "성능 실측 및 명단 변경과 새로운 계약·매출을 혼동하지 않아야 합니다.",
        "TOP500 전체 1위": "순위 변화가 국내 기업의 직접 납품 증가를 보장하지 않습니다.",

        "COUPE W2W 진공본딩 장비·수율": "진공챔버 성숙도, 기포·휨·정렬 오차와 양산 수율 미달 위험. TEL·EVG는 후보이며 확정 단독 공급사가 아닙니다.",
        "COUPE 2차 검사 장비 선정": "검사장비 공급사 미정 및 검사 처리량·고객 승인 지연은 실제 광엔진 출하와 현금 회수 시점을 늦출 수 있습니다.",
        "COUPE 스위치 양산 일정·출하 위험": "초기 선택 고객 출하는 대량 양산이 아닙니다. 광엔진 수율·검사·고객 승인·스위치 실제 인도·매출을 구분해야 합니다.",
        "CPO 검사·신뢰성 병목": "검사 표준이 통일되지 않고 검사시간이 길면 장비 증설만으로 처리량을 늘리기 어렵고 고객 인증·매출 인식이 지연될 수 있습니다.",
        "CPO 광엔진 수율·광결합": "광결합 오차·열·패키징 불량이 누적되면 광엔진 양품률이 떨어지고 검사·재작업 비용이 급증할 수 있습니다.",
        "CPO 패키징·검사": "기술 시연이 성공해도 패키징 수율·검사 처리량·고객 신뢰성 인증이 확보되지 않으면 대량생산은 지연될 수 있습니다.",
        "국내 AI 광트랜시버 수주": "반복 PO가 이어지지 않거나 고객 집중도가 높으면 단일 계약의 매출 기여가 일회성에 그칠 수 있습니다.",
        "국내 AI 광트랜시버 납기·검수": "검수 지연이 반복되면 매출 인식이 뒤로 밀리고 재고·운전자본 부담이 먼저 커질 수 있습니다.",
        "국내 AI 광트랜시버": "고객 실명·반복수주·검수 완료가 확인되지 않으면 실제 AI 데이터센터 매출 민감도를 과대평가할 수 있습니다.",
        "국내 1.6T 고객검증·샘플": "샘플 출하가 고객 인증·양산 PO로 이어지지 않거나 ELSFP 열·신뢰성 검증이 늦어지면 매출 시점이 지연될 수 있습니다.",
        "국내 광통신 수주·양산": "초기 수주가 반복계약으로 이어지지 않거나 가격 하락이 빠르면 외형 증가 대비 마진 개선이 제한될 수 있습니다.",
        "국내 광통신": "제품 발표만 있고 고객 검증·수주가 없으면 투자 기대가 실제 매출보다 앞설 수 있습니다.",
        "ADST CPO 정렬·검사 수주": "PO가 반복 발주로 이어지지 않거나 고객이 CPO 양산 일정을 늦추면 장비 매출이 일회성에 그칠 수 있습니다. 검수·수주잔고·고객 다변화를 함께 봐야 합니다.",
        "ADST CPO 정렬·검사 양산": "고객 라인 수율이 낮거나 CPO 일정이 연기되면 장비 설치와 매출 인식도 함께 밀리고 재고·운전자본 부담이 먼저 나타날 수 있습니다.",
        "ADST CPO 정밀정렬·검사": "정렬 정밀도·UPH·검사시간이 고객 요구를 못 맞추거나 경쟁 장비가 인증되면 독점 기대가 약해질 수 있습니다.",
        "ADST CPO 장비": "성호전자 본업 필름콘덴서와 ADST CPO 장비를 혼동하면 실적 민감도를 과대평가할 수 있습니다.",
        "POET ELS 상용화·고객검증": "협력 발표가 고객 인증·양산 주문으로 이어지지 않거나 외장광원 수율·열·패키징 비용이 높으면 매출 시점이 지연될 수 있습니다.",
        "POET ELS·하이브리드집적": "기술 집적 성공만으로 양산 경제성이 보장되지 않으며 레이저 공급, 패키징 수율, 고객 인증이 별도 병목입니다.",
        "POET 광엔진 상용화": "초기 샘플이 반복 주문으로 이어지지 않거나 고객 집중도가 높으면 매출 가시성이 낮을 수 있습니다.",
        "POET 광엔진·하이브리드집적": "플랫폼 장점이 있어도 대량생산 수율과 원가가 기존 SiPh·EML 방식보다 불리하면 채택이 제한될 수 있습니다.",
        "TFLN 400G/lane": "400G/lane 실험 성능이 실제 패키징·온도·수명·대량생산 수율에서 재현되지 않으면 상용화가 늦어질 수 있습니다.",
        "TFLN 고객검증·양산": "TFLN은 아직 멀티벤더 대량생산·패키징 표준과 비용곡선이 확정되지 않았고 SiPh·InP 대안이 있어 채택이 분산될 수 있습니다.",
        "TFLN 광변조기": "연구 성능과 고객 양산은 별개입니다. 파운드리 수율·결합손실·패키징·드라이버 통합 비용이 먼저 확인돼야 합니다.",
        "ELSFP 블라인드메이트·광결합": "삽입손실·편광 정렬·반복 착탈 신뢰성이 나쁘면 외장광원 출력 여유를 잡아먹고 현장 교체성 이점이 줄어듭니다.",
        "ELSFP 신뢰성·서비스성": "레이저를 외부로 빼도 커넥터·PMF·TEC·전원·오염 문제가 새로운 고장점이 될 수 있어 전체 링크 신뢰성을 확인해야 합니다.",
        "ELSFP 연결부품": "OIF 규격 준수 자체가 고객 채택을 보장하지 않으며 실제 스위치·가속기 설계 채택과 양산 수량이 필요합니다.",
        "ELS 외장광원·양산": "Coherent와 Lumentum 등 복수 공급자가 있어 특정 업체 독점 가정은 위험합니다. 출력·효율·수명·가격·고객 이원화가 마진을 좌우합니다.",
        "ELS 외장광원 신뢰성": "고온 출력과 수명 검증이 충분하지 않거나 레이저 고장률이 예상보다 높으면 CPO 시스템 가동률과 유지보수 비용이 악화될 수 있습니다.",
        "ELS 외장광원": "외장화가 열 문제를 완화해도 광결합 손실·PMF 정렬·커넥터 비용이 커지면 시스템 총비용 우위가 줄어들 수 있습니다.",
        "200G/lane 구리 연장기술": "ACC·co-packaged copper가 2~4m 구간을 낮은 전력·지연으로 커버하면 일부 scale-up 구간의 광 전환이 뒤로 밀릴 수 있습니다.",
        "200G/lane 구리 도달거리": "1m는 대표적인 수동 DAC 한계이지 모든 구리 링크의 절대 한계가 아닙니다. ACC·AEC·co-packaged copper를 섞으면 더 긴 거리가 가능하므로 CPO 수요를 과대추정하면 안 됩니다.",
        "400G/lane 구리 한계": "400G/lane 상용화 시점이 늦거나 랙 구조가 더 짧은 구리 배선을 허용하면 광 전환 시점도 늦어질 수 있습니다.",
        "3.2T 전환": "고객 인증·대량생산 수율이 지연되면 매출 시점이 뒤로 밀릴 수 있습니다.",
        "CPO·실리콘 포토닉스": "레이저 신뢰성·수율·현장 교체 난도와 플러거블 대비 경제성이 핵심 실패 경로입니다.",
        "1.6T 전환": "물량 증가보다 평균판매단가 하락이 빠르면 매출 성장 폭이 제한될 수 있습니다.",
        "공급 병목·가격": "가격 상승이 고객의 AI 랙 배치를 늦추면 단기 출하량에는 오히려 역풍이 될 수 있습니다.",
        "수주·실적": "한두 고객 집중이나 선주문이 실제 반복매출로 이어지지 않는지 확인해야 합니다.",
        "유리기판·첨단 패키징": "고객 인증·수율·기존 유기기판 대비 원가 우위가 확보되지 않으면 채택이 늦어질 수 있습니다.",
        "광통신": "전력·열·레이저 공급 및 고객 설계 전환 일정이 광부품 출하 시점을 늦출 수 있습니다.",
        "랙 내부 인터커넥트": "PCIe/CXL 세대 전환 지연이나 고객 자체 설계가 범용 부품 시장을 축소할 수 있습니다.",
        "AI 네트워킹": "GPU 설비투자가 둔화하거나 하이퍼스케일러가 네트워크 투자를 뒤로 미루면 수혜 시점이 지연될 수 있습니다.",
        "광 링크 통합·수직계열화": "통합 공급사가 부품을 내재화할수록 독립 레이저·렌즈·아이솔레이터·특수광섬유 업체의 외부 공급 기회가 줄어들 수 있습니다.",
        "고객·장기계약": "협업 고객 수가 늘어도 실제 양산 발주와 반복매출로 전환되지 않으면 매출 가시성이 과대평가될 수 있습니다.",
        "광학 콘텐츠 가치": "최대 콘텐츠 기회와 실제 평균판매단가는 다르므로 고객 믹스·수율·가격 인하로 실현 금액이 낮아질 수 있습니다.",
        "칩 간 광연결": "패키지 내 광연결은 수율·열·정렬 정밀도·신뢰성 검증이 어려워 2029~2030년 일정이 지연될 수 있습니다.",
        "특수광섬유": "특수광섬유 증설이 실제 CPO·NPO 채택보다 빠르면 가동률과 가격이 먼저 압박받을 수 있습니다.",
        "SiPh 파운드리": "고객 실명이 공개되지 않거나 시험생산 물량에 그치면 대형 양산 수주로 보기 어렵고 기존 선발 파운드리와의 경쟁도 남습니다.",
        "CPO 장비 수주·가시성": "6~12개월 선발주나 중복 발주가 실제 최종 CPO 수요보다 앞서면 수주잔고가 향후 취소·납기 연기로 바뀔 수 있습니다.",
        "CPO 장비 증설·가동률": "증설 속도가 실제 CPO 양산보다 빠르면 신규 공장 가동률과 고정비 부담이 먼저 악화될 수 있습니다.",
        "CPO 장비 출하·양산": "장비 출하 후 고객 검수·설치·수율 확보가 늦어지면 매출 인식과 후속 주문이 지연될 수 있습니다.",
        "CPO 장비 고객검증·도입": "OSAT·광모듈 고객의 검증을 통과해도 양산 라인 적용이나 반복 발주까지 이어지지 않으면 매출 규모는 제한될 수 있습니다.",
        "CPO 정밀정렬·광결합 장비": "정렬 정밀도·검사시간·수율이 목표에 못 미치거나 CPO 채택 일정이 늦어지면 장비 투자가 뒤로 밀릴 수 있습니다.",
    }
    return mapping[category]


def _self_test_korean_optics_alerts() -> None:
    # Known OCP press releases and forward guidance are not actual NPO shipments.
    assert credo_milestone("Credo launches SRMO OCP workstream for 2027 approval")[2] == "credo|srmo|workstream-launch-2026-10"
    assert credo_milestone("Credo unveils 1.6T ZeroFlap Active Light Cable for shipping in 2027")[2] == "credo|alc|2027-shipping-announcement"
    assert credo_milestone("Credo expects 6.4T NPO mass production in fiscal 2028")[2] == "credo|npo|fy28-plan"
    assert credo_milestone("Credo now shipping 6.4T NPO to major AI customer")[2] == "credo|npo|shipment|6.4t"
    assert credo_milestone("Credo 2027 optical revenue guidance over $600 million")[2] == "credo|optics|fy27-600m-guidance"
    assert credo_milestone("Credo stock surges as analyst boosts price target") is None
    assert credo_milestone("Credo raises FY2027 optical revenue guidance to $700 million")[2] == "credo|optics|fy27-guidance-revised|up|700m"
    assert credo_milestone("Credo raises FY2027 optical revenue guidance to $800 million")[2] == "credo|optics|fy27-guidance-revised|up|800m"
    assert credo_milestone("Credo plans to qualify customer for 6.4T NPO in FY28")[2] == "credo|npo|fy28-plan"
    for headline in (
        "Credo expects 6.4T NPO mass production in fiscal 2028",
        "Credo now shipping 6.4T NPO to major AI customer",
        "Credo 2027 optical revenue guidance over $600 million",
        "Credo launches SRMO OCP workstream for 2027 approval",
    ):
        milestone = credo_milestone(headline)
        assert milestone is not None, headline
        assert meaning_for(milestone[0]) and risk_for(milestone[0]), headline
        assert meaning_for(milestone[0]) != risk_for(milestone[0]), headline
    assert canonical_story_key("Credo", "Credo launches SRMO OCP workstream for 2027 approval") in CREDO_PRIOR_EVENT_KEYS
    assert canonical_story_key("Credo", "Credo now shipping 6.4T NPO to major AI customer") not in CREDO_PRIOR_EVENT_KEYS
    opticore_order = "옵티코어 AI 데이터센터용 400G 800G 광트랜시버 공급계약 체결"
    assert signal_score(opticore_order, "전자신문") >= 7
    assert category_for(opticore_order, "Opticore") == "국내 AI 광트랜시버 수주"
    assert stage_for(opticore_order) == "수주·가시성"

    opticore_delay = "옵티코어 400G 800G 광트랜시버 고객사 검수 일정 조정으로 계약기간 변경"
    assert signal_score(opticore_delay, "한국거래소") >= 7
    assert category_for(opticore_delay, "Opticore") == "국내 AI 광트랜시버 납기·검수"
    assert stage_for(opticore_delay) == "납기·검수 변경"

    oe_sample = "OE Solutions begins Q3 2026 customer sampling of ELSFP for 1.6T AI networking"
    assert signal_score(oe_sample, "OE Solutions") >= 7
    assert category_for(oe_sample, "OE Solutions") == "국내 1.6T 고객검증·샘플"
    assert stage_for(oe_sample) == "고객 검증·양산 도입"

    assert len(story_tokens("옵티코어 AI 데이터센터 광트랜시버 공급계약")) >= 3
    # OOI and a separate DWDM 8x32 lab link are historical, not products.
    ooi_proto = "NVIDIA next-gen CPO Optics-on-Interposer OOI prototype unveiled at SEMICON West 2026"
    ooi_old = "NVIDIA demonstrates eight-wavelength 256 Gb/s DWDM optical link"
    ooi_plan = "NVIDIA plans to deploy OOI optics on interposer in Feynman 2028"
    ooi_prod = "NVIDIA begins mass production of Optics-on-Interposer OOI optical engines"
    ooi_qualified = "NVIDIA customer has qualified OOI optics-on-interposer optical engine packaging"
    ooi_new_measure = "NVIDIA demonstrates measured 512Gb/s DWDM optical I/O link"
    ooi_no_link = "NVIDIA's current Spectrum-X Ethernet CPO switches ship to AI customers"
    assert ooi_dwdm_milestone(ooi_proto)[2] == "nvidia|ooi|semicon-west-prototype-2026-10-13"
    assert ooi_dwdm_milestone(ooi_old)[2] == "nvidia|dwdm|256gbps-8x32-2026-ofc"
    assert ooi_dwdm_milestone(ooi_plan) is None
    assert ooi_dwdm_milestone(ooi_prod)[0] == "OOI 실제 양산·출하"
    assert ooi_dwdm_milestone(ooi_qualified)[0] == "OOI 고객·파운드리 검증"
    assert ooi_dwdm_milestone(ooi_new_measure)[2] == "nvidia|dwdm|measured|512gbps"
    assert ooi_dwdm_milestone(ooi_no_link) is None
    assert not official_ooi_source({
        "company": OOI_COMPANY, "source": "NVIDIA", "source_url": "https://fake.example.net"
    })
    assert official_ooi_source({
        "company": OOI_COMPANY, "source": "NVIDIA Research",
        "source_url": "https://research.nvidia.com"
    })
    assert not official_ooi_source({
        "company": OOI_COMPANY, "source": "Wccftech",
        "source_url": "https://wccftech.com"
    })
    assert source_priority("전자신문") >= 65
    assert source_priority("OE Solutions") >= 65

    cpo_pkg_prod = (
        "Broadcom CPO volume production uses advanced substrate-level multi-chip packaging "
        "for silicon photonics optical engines"
    )
    assert signal_score(cpo_pkg_prod, "Broadcom") >= 7
    assert category_for(cpo_pkg_prod, "CPO Packaging & Test") == "CPO 광패키징 기판·양산"

    cpo_pkg_yield = (
        "CPO glass interposer warpage and thermal CTE mismatch constrain silicon photonics "
        "package substrate yield"
    )
    assert signal_score(cpo_pkg_yield, "TrendForce") >= 7
    assert category_for(cpo_pkg_yield, "CPO Packaging & Test") == "CPO 광패키징 기판·수율·열검증"

    # One TrendForce FAU article may match both packaging/test and equipment queries.
    # It must be one Telegram event with two interpretation axes, never two "new changes".
    same_article_a = {
        "company": "CPO Packaging & Test",
        "ticker": "CPO 패키징·검사",
        "category": "CPO 광엔진 수율·광결합",
        "title": "Passive Part, Active Battle: Inside CPO's FAU Coupling Bottleneck - TrendForce",
        "source": "TrendForce",
        "link": "https://news.google.com/rss/articles/example?oc=5",
        "published": "2026-10-07T05:31:28+00:00",
        "score": 10,
    }
    same_article_b = {
        "company": "CPO Equipment Supply Chain",
        "ticker": "장비 공급망",
        "category": "CPO 정밀정렬·광결합 장비",
        "title": "Passive Part, Active Battle: Inside CPO's FAU Coupling Bottleneck - TrendForce",
        "source": "TrendForce",
        "link": "https://news.google.com/rss/articles/example?oc=5",
        "published": "2026-10-07T05:31:28+00:00",
        "score": 10,
    }
    assert same_article_identity(same_article_a, same_article_b)
    merged = merge_article_scopes(same_article_a, same_article_b)
    assert len(merged.get("related_scopes") or []) == 2

    # Harden three separate optical architectures against headline confusion.
    ocs_member = "NVIDIA joins OCP optical circuit switching project"
    ocs_contract = "NVIDIA signs contract to purchase optical circuit switching OCS switches for GPU clusters"
    cpo_not_ocs = "NVIDIA Spectrum-X Ethernet Photonics CPO volume production shipments"
    npo_old = "Huawei launches China's first OPEN NPO MSA with industry partners"
    npo_real = "Huawei OPEN NPO begins mass production and customer delivery of near-packaged optics"
    fau_old = "Passive Part, Active Battle: Inside CPO's FAU Coupling Bottleneck - TrendForce"
    fau_new = "ficonTEC receives new order for FAU optical coupling production equipment for CPO"
    assert classify_structural_axis("OCS Optical Circuit Switching", ocs_member) is None
    assert classify_structural_axis("OCS Optical Circuit Switching", ocs_contract) == "OCS 고객·주문·배치"
    assert classify_structural_axis("OCS Optical Circuit Switching", cpo_not_ocs) is None
    assert classify_structural_axis("Huawei OPEN NPO", npo_old) is None
    assert classify_structural_axis("Huawei OPEN NPO", npo_real) == "NPO 고객·양산·계약"
    assert meaningful_fau_milestone(fau_old) is False
    assert meaningful_fau_milestone(fau_new) is True
    assert canonical_story_key("Huawei OPEN NPO", npo_old) == "huawei|open-npo|msa-initial-2026-07"
    assert "OCS" not in category_for(cpo_not_ocs, "NVIDIA")
    # Bloomberg Tokyo interview: reserve horizon, product-level unmet demand,
    # Japan capex, and customer cost sharing must stay separate facts.
    lite_2029 = "Lumentum CEO Michael Hurlston says AI optical components sold out through early 2029"
    lite_70 = "Lumentum Hurlston says unable to meet 70% of optical products demand through 2027"
    lite_30 = "Lumentum Hurlston says unable to meet 30% of optical products demand through 2028"
    lite_japan = "Lumentum Japan factory expanding $350 million to increase laser capacity"
    lite_sharing = "Lumentum hyperscaler customers agree to share capital expenditure for optical expansion"
    lite_old = "Lumentum on track to sell out 2028 optical capacity"
    assert lite_supply_event(lite_2029)[2] == "lumentum|booking-horizon|2029"
    assert lite_supply_event(lite_70)[2] == "lumentum|demand-gap|2027|70"
    assert lite_supply_event(lite_30)[2] == "lumentum|demand-gap|2028|30"
    assert lite_supply_event(lite_japan)[2] == "lumentum|japan-capex|350m|planned"
    assert lite_supply_event(lite_sharing)[2] == "lumentum|customer-capex-sharing|agreement-or-talks"
    assert lite_supply_event(lite_old)[2] == "lumentum|booking-horizon|2028"
    lite_2030 = "Lumentum hyperscaler customers start locking in orders for 2030 AI optical lasers"
    assert lite_supply_event(lite_2030)[2] == "lumentum|customer-reservation|2030"
    assert lite_supply_event(lite_2030)[2] != "lumentum|booking-horizon|2030"
    assert lite_supply_event("Lumen Technologies LUMN fiber capacity 2029") is None
    assert lite_supply_event("Lumentum shares rise after 2029 optics forecast") is None

    assert source_priority("Open Compute Project") == 100
    assert evidence_label({"company": "Huawei OPEN NPO", "source": "TrendForce"}).startswith("독립된")
    assert classify_structural_axis("Huawei OPEN NPO", "Huawei plans to begin OPEN NPO mass production in 2027") is None
    assert classify_structural_axis("OCS Optical Circuit Switching", "NVIDIA reportedly considers deploying OCS optical circuit switches") is None
    assert classify_structural_axis("OCS Optical Circuit Switching", "NVIDIA to deploy optical circuit switching OCS switches in 2027") is None
    assert classify_structural_axis("Huawei OPEN NPO", "华为OPEN NPO MSA 2.0发布") == "NPO 표준 제·개정"
    assert _is_official_structural_source({
        "company": "Huawei OPEN NPO", "source": "Huawei Cloud", "source_url": "https://www.huaweicloud.com"
    })
    assert not _is_official_structural_source({
        "company": "Huawei OPEN NPO", "source": "Huawei", "source_url": "https://example.com"
    })

    # Regression: the 2026-10-08 Bloom/Leadray story was missing because
    # the old query required optical/800G/CPO terms in the news headline.
    initial = "Bloom Energy SOFC system to support AOI's Taiwan expansion"
    taiwan_press = "賀喜能源擔任祥茂光電EPC 導入Bloom Energy現地發電系統"
    forecast = "AOI Taiwan Bloom Energy SOFC to begin operation in first quarter 2027"
    realized = "AAOI Taiwan Bloom Energy SOFC plant commissioned and entered commercial operation"
    another_site = "Bloom Energy installs 3MW at Unimicron Taiwan facility"
    old_customer = "AAOI Taiwan facility was qualified to produce some 800G products during 2025"
    award_application = "祥茂光電Bloom Energy SOFC台灣已申請補助 awaiting government approval"
    award_granted = "祥茂光電Bloom Energy SOFC台灣燃料電池補助核准"
    assert power_milestone(initial)[2] == POWER_INITIAL_KEY
    assert power_milestone(taiwan_press)[2] == POWER_INITIAL_KEY
    assert power_milestone(forecast)[2] == POWER_INITIAL_KEY
    assert power_milestone(realized)[2] != POWER_INITIAL_KEY
    assert power_milestone(another_site) is None
    assert power_milestone(old_customer) is None
    assert not has_actual_aaoi_identity(
        "Chunghwa Telecom's modular data center turnkey deployment"
    )
    assert has_actual_aaoi_identity("AOI doubles 800G transceiver shipments")
    assert has_actual_aaoi_identity("祥茂光電 expands 800G production")

    # Direct 2026-10-09 Bloomberg CEO interview is a new structural event
    # rather than another product-launch/stock-price headline.
    booked2029 = "Nvidia-Backed Lumentum Sold Out of AI Server Parts Till 2029"
    booked2030 = "Lumentum optical AI server parts fully booked through 2030"
    old2028 = "Lumentum optical laser parts on track to be sold out through 2028"
    shortfall70 = "Lumentum optical laser demand shortfall: unable to meet 70% through 2027"
    shortfall30 = "Lumentum optical devices unable to meet 30 percent of demand through 2028"
    japan350 = "Lumentum to invest $350 million in Japan optical laser factory capacity"
    japan12 = "Lumentum Japan optical laser fab capacity 12-fold expansion"
    sharing = "Lumentum optical laser hyperscalers agree to share capital expenditure risks"
    ng = "Lumen Technologies sold out network server parts through 2029"
    merger = "Lumentum optical laser CEO considers M&A next year"
    assert lite_supply_event(booked2029)[2] == "lumentum|booking-horizon|2029"
    assert lite_supply_event(booked2030)[2] == "lumentum|booking-horizon|2030"
    assert lite_supply_event(
        "Lumentum AI optical components sold out through early 2029"
    )[2] == "lumentum|booking-horizon|2029"
    assert lite_supply_event(old2028)[2] == "lumentum|booking-horizon|2028"
    assert lite_supply_event(shortfall70)[2] == "lumentum|demand-gap|2027|70"
    assert lite_supply_event(shortfall30)[2] == "lumentum|demand-gap|2028|30"
    assert lite_supply_event(japan350)[2] == "lumentum|japan-capex|350m|planned"
    assert lite_supply_event(japan12)[2] == "lumentum|japan-fab-capacity|12x"
    assert lite_supply_event(sharing)[2] == "lumentum|customer-capex-sharing|agreement-or-talks"
    assert lite_supply_event(ng) is None
    assert lite_supply_event(merger) is None
    assert canonical_story_key(LITE_CAPACITY_COMPANY, booked2029) != canonical_story_key(LITE_CAPACITY_COMPANY, booked2030)
    assert canonical_story_key("Lumentum", booked2029) == canonical_story_key(LITE_CAPACITY_COMPANY, booked2029)
    assert lite_high_quality_source({
        "company": LITE_CAPACITY_COMPANY, "source": "Bloomberg",
        "source_url": "https://www.bloomberg.com", "title": booked2029,
    }, [])
    assert not lite_high_quality_source({
        "company": LITE_CAPACITY_COMPANY, "source": "Bloomberg",
        "source_url": "https://example.com", "title": booked2029,
    }, [])
    assert signal_score(booked2029, "Bloomberg") < 7 or not any(
        re.search(p, booked2029, re.I) for p in ACTION_PATTERNS
    ), "This regression must exercise the previously-missed booked-capacity headline"

    assert power_milestone(award_application)[2] == POWER_INITIAL_KEY
    assert power_milestone(award_granted)[0] == "AAOI 현장발전 보조금"
    assert power_milestone("AAOI Taiwan Bloom Energy SOFC plant 5MW officially confirmed")[2] != power_milestone(
        "AAOI Taiwan Bloom Energy SOFC plant 8MW officially confirmed"
    )[2]
    assert power_milestone(
        "AAOI Taiwan Bloom Energy 5MW SOFC to be commissioned in 2027"
    )[0] == "AAOI SOFC 계획 용량·금액"
    assert power_milestone(
        "AAOI Taiwan Bloom Energy SOFC to be commissioned in Q1 2027"
    )[2] == POWER_INITIAL_KEY
    p1 = {"company": POWER_COMPANY, "title": initial}
    p2 = {"company": POWER_COMPANY, "title": taiwan_press}
    assert same_power_event(p1, p2)
    assert official_power_source({
        "source": "Bloom Energy", "source_url": "https://www.bloomenergy.com/news/test"
    })
    assert not official_power_source({
        "source": "Bloom Energy", "source_url": "https://example.org/blog"
    })
    # Anonymous ratios and an FCC contingency are NOT Meta-certified orders.
    rumor = "Meta Expert Discussion optical 850W 1810W EML 62:32 57:41"
    conditional = "Meta would accelerate CPO if FCC bans Chinese optical modules"
    old = "Meta and Corning announce up to $6 billion fiber optic cable agreement"
    contract = "Meta signs supply agreement with Lumentum for 1.6T optical transceivers"
    deployed = "Meta has deployed CPO optical modules in production"
    assert meta_milestone(rumor) is None
    assert meta_milestone(conditional) is None
    assert meta_milestone(old)[2] == "meta|corning|jan2026-6b-fiber"
    assert meta_milestone(contract)[0] == "메타 광모듈 공급계약·인증"
    assert meta_milestone(deployed)[0] == "메타 NPO·CPO 실제 도입"
    assert meta_milestone("Meta plans NPO deployment in 2028")[0] == "메타 NPO·CPO 공식 도입 일정"
    assert meta_milestone("Meta would advance CPO to 2027 if FCC ban takes effect") is None
    assert meta_milestone("Meta selects Lumentum as a second optical supplier")[0] == "메타 광모듈 공급계약·인증"
    assert meta_milestone("Corning fiber supply agreement without Meta") is None
    assert meta_official_source({"source":"Engineering at Meta","source_url":"https://engineering.fb.com/2026/10/12/report"})
    assert not meta_official_source({"source":"Meta Platforms","source_url":"https://analyst-rumor.example.org"})
    assert not meta_verified({"company":META_COMPANY,"source":"Unknown","title":contract})
    assert not retain_historical_optics_record({
        "company": POWER_COMPANY,
        "title": "Chunghwa Telecom's Simplified Modular Data Center delivers turnkey deployment",
    })
    assert retain_historical_optics_record({
        "company": POWER_COMPANY,
        "title": initial,
    })
    assert power_milestone("AAOI Taiwan Bloom Energy SOFC long-term service contract signed")[0] == "AAOI SOFC 유지보수 계약"



def new_optical_infra_regression_checks() -> None:
    # 3M warrant vesting is not a binding $6bn purchase order.
    initial_3m = "3M expands Amazon $6 billion data center optical warrant agreement"
    paid_3m = "3M Amazon fully vested optical warrant after actual $6 billion cumulative payments"
    other_6b = "Meta signs Corning $6 billion optical fiber agreement"
    assert new_infra_milestone(AMAZON_EBO_COMPANY, initial_3m)[2] in NEW_OPTICAL_INFRA_BASELINES
    assert new_infra_milestone(AMAZON_EBO_COMPANY, paid_3m)[2] not in NEW_OPTICAL_INFRA_BASELINES
    assert new_infra_milestone(AMAZON_EBO_COMPANY, other_6b) is None
    assert new_infra_milestone(
        AMAZON_EBO_COMPANY,"3M Microsoft expands EBO optical connector relationship"
    )[2] == "3m|microsoft|2026-07-15-ebo"

    # Fiber-kilometer shortage is a forecast; spot multiples are NOT
    # every supplier's signed contract ASP. Later revisions may be notified.
    original = "TrendForce Optical Fiber Spot Prices Surge 5-fold in 2026, Shortages Persist Through 2028"
    revision = "TrendForce revises optical fiber spot price forecast upwards to six times 2025 levels"
    assert new_infra_milestone(FIBER_SPOT_COMPANY, original)[2] in NEW_OPTICAL_INFRA_BASELINES
    assert new_infra_milestone(FIBER_SPOT_COMPANY, revision)[2] not in NEW_OPTICAL_INFRA_BASELINES

    # Old June second contract != actual second shipment != fresh third PO.
    june = "대한광통신 미국 AI 데이터센터 864심 광케이블 2차 계약 355억원 체결"
    october = "대한광통신, 美 하이퍼스케일 AI 데이터센터향 광케이블 2차 물량 공급 개시"
    future = "대한광통신 AI 데이터센터 광케이블 2차 물량 공급 예정"
    third = "대한광통신 미국향 864심 광케이블 3차 공급계약 수주"
    unrelated = "가온전선 미국 AI 데이터센터 864심 광케이블 2차 공급 개시"
    assert new_infra_milestone(TAIHAN_CABLE_COMPANY, june)[2] == "taihan|2026-06-second-contract"
    assert new_infra_milestone(TAIHAN_CABLE_COMPANY, october)[2] == "taihan|2026-09-second-shipment"
    assert new_infra_milestone(TAIHAN_CABLE_COMPANY, future)[2] == "taihan|2026-06-second-contract"
    assert new_infra_milestone(TAIHAN_CABLE_COMPANY, third)[0] == "대한광통신 미국향 3차 수주"
    assert new_infra_milestone(TAIHAN_CABLE_COMPANY, unrelated) is None
    assert not same_underlying_story(
        {"company":TAIHAN_CABLE_COMPANY,"title":june},
        {"company":TAIHAN_CABLE_COMPANY,"title":october},
    )
    assert same_underlying_story(
        {"company":TAIHAN_CABLE_COMPANY,"title":october},
        {"company":TAIHAN_CABLE_COMPANY,"title":"대한광통신 미국 AI 광케이블 2차 출하 개시"},
    )

    # Two independent publishers or a truly first-party publisher are needed,
    # not two reposts of a single untrusted blog or fake source label.
    unofficial={"company":TAIHAN_CABLE_COMPANY,"title":october,"source":"데이터투자",
                "source_url":"https://datatooza.com"}
    credible={"company":TAIHAN_CABLE_COMPANY,"title":october,"source":"뉴시스",
              "source_url":"https://newsis.com"}
    spoofed={"company":TAIHAN_CABLE_COMPANY,"title":october,"source":"대한광통신",
             "source_url":"https://random-blog.example"}
    assert not new_infra_official_source(spoofed)
    assert not new_infra_evidence_verified(unofficial,[unofficial])
    assert new_infra_evidence_verified(unofficial,[unofficial,credible])
    official={"company":AMAZON_EBO_COMPANY,"title":initial_3m,
              "source":"3M Company","source_url":"https://investors.3m.com"}
    assert new_infra_official_source(official)
    for comp in NEW_OPTICAL_INFRA_SCOPES:
        assert comp in COMPANIES and comp in DISPLAY_NAMES_KO
    for headline,comp in (
        (initial_3m,AMAZON_EBO_COMPANY),
        (original,FIBER_SPOT_COMPANY),
        (october,TAIHAN_CABLE_COMPANY),
    ):
        event=new_infra_milestone(comp,headline)
        assert event and meaning_for(event[0]) and risk_for(event[0])


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {"initialized": False, "seen_keys": []}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"initialized": False, "seen_keys": []}



def networking_supplier_milestone(company: str, title: str, source: str,
                                  published: str | None) -> tuple[str, str] | None:
    """Only new product/customer/sales milestones, never JPM stock picks or old articles."""
    if company not in NETWORKING_ADDED_SUPPLIERS:
        return None
    try:
        event_dt = dt.datetime.fromisoformat(published or "")
        if event_dt.tzinfo is None:
            return None
        event_dt = event_dt.astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return None
    if event_dt < NETWORKING_ADDED_FROM_UTC:
        return None
    title_lower = html.unescape(title or "").lower()
    source_lower = (source or "").lower()
    if not any(alias in title_lower or alias in source_lower for alias in {
        "Amphenol": ("amphenol",),
        "Ciena": ("ciena",),
        "Celestica": ("celestica",),
    }[company]):
        return None
    if is_noise(title) or re.search(
        r"\bjpmorgan\b|\bjp morgan\b|\banalyst\b|\bbullish\b|"
        r"\b(stock|shares|share price|recommendation|target price|price target)\b",
        title_lower, re.I,
    ):
        return None
    if source_priority(source) < 65:
        return None
    products = {
        "Amphenol": r"datacom|data.?cent(?:er|re)|hyperscaler|AI (?:rack|network)|"
                    r"high.?speed (?:connector|cable|interconnect)|optical interconnect|"
                    r"communications solutions|backplane|signal integrity",
        "Ciena": r"wavelogic|waveserver|coherent optical|data.?cent(?:er|re)|"
                 r"800g|1[.]6t|1600zr|pluggable|optical interconnect|ai networking|"
                 r"optical transport",
        "Celestica": r"hyperscaler|data.?cent(?:er|re) network|networking switch|"
                     r"ethernet switch|800g switch|hps|cloud networking|switch program",
    }
    if not re.search(products[company], title_lower, re.I):
        return None
    milestones = (
        (r"purchase order|contract|long.?term agreement|supply agreement|"
         r"design win|order(?:s|ed)?|backlog|bookings?", "수주·계약"),
        (r"shipments?|shipped|deliver(?:ed|y)|manufactur|volume production|"
         r"mass production|production ramp|ramping|new production", "양산·출하"),
        (r"revenue|financial results|earnings|guidance|sales growth|segment sales",
         "실적·매출"),
        (r"qualif|certif|customer test|customer validation|customer approval",
         "고객 검증"),
        (r"capacity expansion|factory expansion|new factory|new plant|"
         r"capacity ramp|new line", "생산능력·설비투자"),
    )
    for terms, step in milestones:
        if re.search(terms, title_lower, re.I):
            label = {
                "Amphenol": "AI 고속 연결부품·데이터센터 공급",
                "Ciena": "AI 데이터센터 광전송·연결",
                "Celestica": "하이퍼스케일러 스위치 제조",
            }[company]
            return (label, step)
    return None


def networking_supplier_regression_checks() -> None:
    base_time = NETWORKING_ADDED_FROM_UTC + dt.timedelta(hours=1)
    date_new = base_time.isoformat()
    date_old = (NETWORKING_ADDED_FROM_UTC - dt.timedelta(days=1)).isoformat()
    good = {
        "Amphenol": "Amphenol signs new AI data center high-speed connector supply contract",
        "Ciena": "Ciena delivers WaveLogic optical transport order for new data center",
        "Celestica": "Celestica hyperscaler networking switch production ramps on customer orders",
    }
    for company, headline in good.items():
        assert networking_supplier_milestone(company, headline, company, date_new)
        assert networking_supplier_milestone(company, headline, company, date_old) is None
        assert networking_supplier_milestone(company, headline, company, None) is None
    assert networking_supplier_milestone(
        "Celestica", "JPMorgan bullish on Celestica AI networking stocks",
        "Reuters", date_new) is None
    assert networking_supplier_milestone(
        "Amphenol", "Amphenol expands aerospace connector production",
        "Amphenol", date_new) is None
    assert networking_supplier_milestone(
        "Ciena", "Ciena stock rallies after analyst rating upgrade",
        "Reuters", date_new) is None
    assert networking_supplier_milestone(
        "Celestica", "Celestica announces enterprise healthcare contract",
        "Celestica", date_new) is None
    assert all(x in COMPANIES for x in NETWORKING_ADDED_SUPPLIERS)
    assert all(x in DISPLAY_NAMES_KO for x in NETWORKING_ADDED_SUPPLIERS)



# Independently verify this explicitly requested, previously unsent research
# release; no official forecast is inferred from an RSS headline.
YOLE_CAPACITY_KEY = "yole|silicon-photonics-2026|capacity-20261201"
YOLE_PRIMARY = "https://www.yolegroup.com/press-release/silicon-photonics-moves-closer-to-the-chip/"
YOLE_RELAYS = (
    "https://www.photonics.com/Articles/Yole-Report-Tracks-the-Future-of-Silicon-Photonics/a72816",
    "https://www.dqindia.com/semiconductors/silicon-photonics-moves-closer-to-the-chip-12865365",
)


def yole_known_release_title(title):
    value = normalize_text(title).casefold()
    if re.search(r"revis|correct|updat|상향|하향|정정|수정", value):
        return False
    return any(x in value for x in (
        "silicon photonics moves closer to the chip",
        "yole report tracks the future of silicon photonics",
        "yole group forecasts more than $17 billion silicon photonics die market by 2031",
        "실리콘 포토닉스 수요 급증",
    ))


def yole_capacity_verified(raw):
    value = normalize_text(re.sub(r"<[^>]+>", " ", str(raw or ""))).casefold()
    value = value.replace("’", "'")
    return bool(
        ("yole" in value or "욜그룹" in value)
        and "silicon photonics" in value
        and re.search(r"18\s*%\s*of\s+silicon photonics foundry capacity\s+in\s+2026", value)
        and re.search(r"51\s*%\s+in\s+2027", value)
        and re.search(r"2031.{0,100}?124\s*%\s*of\s+today'?s\s+(?:silicon photonics foundry\s+)?capacity", value)
        and re.search(r"(?:1\.5\s*x|1\.5\s*times)", value)
        and "inp lasers" in value
        and re.search(r"3d bonding|hybrid bonding", value)
        and re.search(r"fiber.array assembly|fiber attach|fibre attach", value)
    )


def yole_read(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=7) as response:
        requested, final = urllib.parse.urlsplit(url), urllib.parse.urlsplit(response.geturl())
        if (final.scheme != "https" or (requested.hostname or "").removeprefix("www.") != (final.hostname or "").removeprefix("www.")
                or requested.path.rstrip("/") != final.path.rstrip("/")):
            raise ValueError("redirect_mismatch")
        data = response.read(2500001)
        if len(data) > 2500000:
            raise ValueError("oversize_body")
        encoding = response.headers.get_content_charset() or "utf-8"
    text = data.decode(encoding, errors="replace")
    return normalize_text(re.sub(r"<[^>]+>", " ", re.sub(r"<(?:script|style|noscript)\b[^>]*>.*?</(?:script|style|noscript)>", " ", text, flags=re.I | re.S)))


def yole_capacity_report(state, reader=None):
    if YOLE_CAPACITY_KEY in set(state.get("seen_story_keys") or []):
        return None, [], "already_confirmed"
    reader = reader or yole_read
    verified, errors = {}, []
    for url in (YOLE_PRIMARY, *YOLE_RELAYS):
        try:
            body = reader(url)
            if not yole_capacity_verified(body):
                raise ValueError("body_or_denominator_unverified")
            verified[url] = body
        except Exception as exc:
            errors.append(url + ": " + type(exc).__name__)
    if not ((YOLE_PRIMARY in verified and any(x in verified for x in YOLE_RELAYS))
            or all(x in verified for x in YOLE_RELAYS)):
        return None, errors, "source_unverified"
    grade = ("발행사 공개 원문과 보도 대조" if YOLE_PRIMARY in verified
             else "두 전문매체의 동일 욜그룹 보고서 인용 대조(발행사 원문 미확인; 독립 전망 아님)")
    def bar(value):
        return "█" * round(value / 5) + "░" * max(0, 20 - round(value / 5))
    lines = [
        "<b>실리콘 포토닉스 수요·생산능력 전망 — 누락 보강</b>",
        "자료: 욜그룹 Silicon Photonics 2026 · 12/3~12/9 공개 보도 · 12/8 국내 보도",
        "확인 수준: " + grade,
        "<b>① 파운드리 생산능력 대비 수요</b>",
        "2026년 " + bar(18) + " 18%",
        "2027년 " + bar(51) + " 51%",
        "2031년 " + bar(124) + " 124%",
        "• 2026·2027년은 해당 연도 생산능력 대비 수요 전망; 2031년은 현재 생산능력 대비 미래 수요. 1칸 약 5%p.",
        "• 2031년 현재 생산능력 기준 +24%; 미래 실제 공급 부족률 확정 아님. 욜그룹은 생산능력 약 1.5배 필요 판단.",
        "<b>② 먼저 막히는 공정</b>",
        "• InP(인듐인화물) 레이저 → 3D 접합·하이브리드 본딩 → 광섬유 배열·접합. 광집적회로(PIC) 생산능력에 여유가 있어도 완성 광엔진 출하 제약 가능.",
        "• 루멘텀·코히런트의 레이저 증설 및 실제 양품 출하, TSMC·타워·글로벌파운드리스의 PIC/패키징 공정 및 고객 인증·수율·발열·증설 시점을 각각 추적.",
        "• CPO(공동패키징광학) 확산은 2028~2029년 가속기 플랫폼 2~3개의 일정 준수가 전제. AI 가속기 패키징과의 자원 경쟁·광섬유 접합 수율을 확인.",
    ]
    combined = " ".join(verified.values()).casefold()
    if re.search(r"\$1\.13\s*billion", combined) and re.search(r"\$17\s*billion", combined) and re.search(r"480\s*million\s*units", combined):
        lines += ["<b>③ 광집적회로와 광모듈 시장 전망</b>",
                  "• PIC 다이 시장: 2025년 11.3억달러 → 2031년 170억달러 초과, 2031년 4억8,000만 개 전망(조사기관 추정)."]
    if re.search(r"\$210\s*billion", combined) and re.search(r"\$113\s*billion", combined):
        lines.append("• SiPh 기반 모듈: 2031년 약 2,100억달러; CPO 모듈 약 1,130억달러(포함 관계; 중복 합산 금지).")
    if re.search(r"57\s*%", combined) and re.search(r"94\s*%", combined):
        lines.append("• 데이터통신 광모듈 매출 중 SiPh 비중: 2025년 57% → 2031년 94% 전망(+37%p).")
    lines += ["<b>출처</b>"]
    for url in verified:
        label = "욜그룹 공개 발표" if url == YOLE_PRIMARY else ("Photonics Spectra 12/3" if url == YOLE_RELAYS[0] else "Dataquest 12/9")
        lines.append(f'<a href="{html.escape(url,quote=True)}">{label}</a>')
    pending = dict(state)
    # Only this report's exact key is staged. The full generic scan, success
    # time and existing delivered records are untouched; delivery.py owns ACK.
    pending["seen_story_keys"] = list(dict.fromkeys([YOLE_CAPACITY_KEY] + list(state.get("seen_story_keys") or [])))
    pending["yole_capacity_forecast"] = {"event_key": YOLE_CAPACITY_KEY, "year_percent": {"2026":18,"2027":51,"2031":124},
        "basis":{"2026":"same_year_capacity","2027":"same_year_capacity","2031":"current_capacity"},
        "source_grade":grade,"source_urls":list(verified)}
    return ("\n".join(lines) + "\n", pending), errors, "verified_report_pending"


def stage_yole_recovery(state):
    if ("CPO Packaging & Test" not in COMPANIES or not state.get("initialized")
            or NOW.date() < dt.date(2026,12,1)):
        return False, []
    report, errors, result = yole_capacity_report(state)
    print("yole_capacity_source_status=" + result)
    if report is None:
        return False, errors
    payload, pending = report
    ALERT_PATH.write_text(payload, encoding="utf-8")
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    STATUS_PATH.write_text("# AI 광통신 감시\n- 욜그룹 구조적 수급 전망 누락 보강: 원천 검증 완료, 실제 발송 대기\n- 일반 뉴스 기준선 미갱신; 다음 기존 실행에서 일반 조회 유지\n" +
                           "\n".join("- 원천 검증 보류: " + e for e in errors) + "\n", encoding="utf-8")
    return True, errors


def alert_public_title(item):
    title = item["title"]
    if item.get("company") == AVICENA_COMPANY and item.get("story_key") == AVICENA_SERIES_C_KEY:
        return "아비세나, AI 인프라용 마이크로LED 광연결 상용화 위해 1억달러 이상 시리즈 C 투자 유치"
    if item.get("company") == LITE_CAPACITY_COMPANY:
        detail = lite_supply_event(title)
        if detail and detail[2] == "lumentum|booking-horizon|2029":
            prefix = "엔비디아가 투자한 " if re.search(r"nvidia", title, re.I) else ""
            return prefix + "루멘텀, AI 광부품 생산능력 2029년 초까지 사실상 판매예약"
        if detail:
            return detail[0] + " — " + detail[1]
    return title


def prepare_alert_items(items, limit=8):
    # Translate before selecting a delivery bundle. A failed title remains
    # unacknowledged; already verified Korean/reviewed titles can still send.
    ready, held = [], []
    provider_limited = False
    for item in items:
        if len(ready) >= limit:
            break
        if item.get("company") == SPACEX_OPTICS_COMPANY:
            ready.append(item)
            continue
        title = alert_public_title(item)
        translated = offline_title(title)
        if translated is None:
            if provider_limited:
                held.append((item["key"], "provider_rate_limited"))
                continue
            try:
                translated = translate_to_korean(title)
            except Exception as exc:
                reason = str(exc)
                provider_limited = "HTTP Error 429" in reason
                held.append((item["key"], "provider_rate_limited" if provider_limited else type(exc).__name__))
                continue
        # Never use a vague substitute; the existing translator's subject and
        # script integrity gates remain in force.
        ready.append({**item, "verified_public_title": translated})
    return ready, held


def main() -> None:
    (ROOT / "out").mkdir(parents=True, exist_ok=True)
    (ROOT / "data").mkdir(parents=True, exist_ok=True)
    if PENDING_PATH.exists():
        PENDING_PATH.unlink()  # Never reuse state prepared by an earlier failed attempt.
    _self_test_korean_optics_alerts()
    networking_supplier_regression_checks()
    new_optical_infra_regression_checks()

    state = load_state()

    # workflow_run is only a redundant backup trigger. If a successful check was
    # already performed recently, skip the duplicate query burst to avoid
    # throttling Google News and other sources.
    if os.getenv("GITHUB_EVENT_NAME", "").strip() == "workflow_run":
        last_checked = state.get("last_checked_kst")
        if last_checked:
            try:
                last_dt = dt.datetime.fromisoformat(last_checked).astimezone(KST)
                age = dt.datetime.now(KST) - last_dt
                if age < dt.timedelta(minutes=15):
                    STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
                    STATUS_PATH.write_text(
                        "# AI 네트워킹·광통신 감시 상태\n\n"
                        f"- 조회 생략: 최근 정상 조회 후 {int(age.total_seconds() // 60)}분 경과\n"
                        "- 사유: workflow_run 백업 트리거 중복 방지\n",
                        encoding="utf-8",
                    )
                    print("backup_trigger_skipped_recent_check=true")
                    return
            except Exception:
                pass

    recovered_yole, yole_errors = stage_yole_recovery(state)
    if recovered_yole:
        return
    seen = set(state.get("seen_keys") or [])
    for invalid in state.get("seen_story_records") or []:
        if not retain_historical_optics_record(invalid):
            seen.discard(event_key(
                str(invalid.get("company") or ""),
                str(invalid.get("title") or ""),
                str(invalid.get("source") or ""),
            ))
    all_relevant: list[dict] = []
    spil_discovered: list[dict] = []
    errors: list[str] = list(yole_errors)
    successful_company_queries = 0
    attempted_company_queries = 0
    consecutive_service_failures = 0
    power_source_healthy = False
    power_source_errors: list[str] = []
    meta_source_healthy = False
    credo_source_healthy = False
    ooi_source_healthy = False
    new_infra_source_ok = {k: False for k in NEW_OPTICAL_INFRA_SCOPES}
    new_infra_source_errors = {k: [] for k in NEW_OPTICAL_INFRA_SCOPES}
    new_infra_event_candidates = {k: 0 for k in NEW_OPTICAL_INFRA_SCOPES}
    funda_index_ok = False
    taihan_direct_verified = False
    taihan_direct_status = "기존 기사 기준선"
    # Query-level evidence: a successful RSS HTTP response can legitimately
    # contain zero articles. Record that separately from a failed query.
    query_health: dict[str, dict] = {}

    cutoff = NOW - dt.timedelta(days=7)
    for company, meta in COMPANIES.items():
        if meta.get("direct_only"):
            continue
        if company in SC26_COMPANIES and NOW.date() > SC26_END_DATE:
            continue  # Event-only coverage after SC26 closes; existing watches continue.
        attempted_company_queries += 1
        query_health[company] = {"attempted": 0, "successful": 0, "failed": 0, "raw_articles": 0}
        try:
            feed_items = []
            locales = meta.get("locales") or [{"hl": "en-US", "gl": "US", "ceid": "US:en"}]
            queries = meta.get("queries") or [meta.get("query")]
            power_locales_ok: set[str] = set()
            power_query_failed = False
            infra_locales_ok: set[str] = set()
            infra_query_failed = False
            for query in [q for q in queries if q]:
                for locale in locales:
                    query_health[company]["attempted"] += 1
                    try:
                        rows = query_google_news(
                            query,
                            hl=locale.get("hl", "en-US"),
                            gl=locale.get("gl", "US"),
                            ceid=locale.get("ceid", "US:en"),
                        )
                        feed_items.extend(rows)
                        query_health[company]["successful"] += 1
                        query_health[company]["raw_articles"] += len(rows)
                        if company == "CPO Packaging & Test" and "site:fundaai.substack.com" in query:
                            # A successful search is not original article retrieval.
                            funda_index_ok = True
                        if company == POWER_COMPANY:
                            power_locales_ok.add(locale.get("gl", "US"))
                        if company in NEW_OPTICAL_INFRA_SCOPES:
                            infra_locales_ok.add(locale.get("gl", "US"))
                    except Exception as exc:
                        query_health[company]["failed"] += 1
                        if company not in (NEW_OPTICAL_INFRA_SCOPES | {POWER_COMPANY}):
                            raise
                        info = f"{locale.get('gl', 'US')} query: {type(exc).__name__}: {exc}"
                        if company == POWER_COMPANY:
                            power_query_failed = True
                            power_source_errors.append(info)
                        else:
                            infra_query_failed = True
                            new_infra_source_errors[company].append(info)
            if company in NEW_OPTICAL_INFRA_SCOPES:
                # An RSS outage of a specialist lane may not silently advance
                # that lane's semantic baseline; other healthy lanes still run.
                required_locales = {"KR", "US"} if company == TAIHAN_CABLE_COMPANY else {"US"}
                new_infra_source_ok[company] = (
                    not infra_query_failed and required_locales.issubset(infra_locales_ok)
                )
                if not new_infra_source_ok[company]:
                    errors.append(f"{company} source degraded — lane frozen")
                    continue
            if company == POWER_COMPANY:
                # Unlike a generic news category, the power-to-production gate
                # must not advance when one language lane is unavailable.
                power_source_healthy = (
                    not power_query_failed
                    and {"TW", "US"}.issubset(power_locales_ok)
                )
                if not power_source_healthy:
                    errors.append(
                        "AAOI Taiwan power source degraded: hold only power lane; "
                        + " | ".join(power_source_errors[:4])
                    )
                    continue
        except Exception as exc:
            errors.append(f"{company}: {type(exc).__name__}: {exc}")
            is_service_failure = isinstance(exc, urllib.error.HTTPError) and getattr(exc, "code", None) in {429, 500, 502, 503, 504}
            consecutive_service_failures = consecutive_service_failures + 1 if is_service_failure else 0
            if consecutive_service_failures >= 3:
                errors.append("Google News circuit breaker: repeated service failures; remaining queries aborted")
                break
            continue
        successful_company_queries += 1
        consecutive_service_failures = 0
        if company == META_COMPANY:
            meta_source_healthy = True
        if company == CREDO_COMPANY:
            credo_source_healthy = True
        if company == OOI_COMPANY:
            ooi_source_healthy = True
        for item in feed_items:
            published = dt.datetime.fromisoformat(item["published"]) if item.get("published") else None
            if published and published < cutoff:
                continue
            title = item["title"]
            source = item.get("source") or ""
            if YOLE_CAPACITY_KEY in (state.get("seen_story_keys") or []) and yole_known_release_title(title):
                continue
            if re.search(r"SpaceX|Starlink|스페이스.?X|스타링크", title, re.I) and re.search(r"job application for|job posting|careers|is hiring|채용|모집", title, re.I):
                continue  # Only official employer job IDs are eligible for hiring alerts.
            # Route only explicit SPIL optical-engine milestones; keep unrelated
            # packaging, equipment, and NVIDIA product stories unchanged.
            if SPIL_CPO_COMPANY in COMPANIES and company in SPIL_CPO_SCOPES:
                spil_event = spil_cpo_milestone(title)
                if spil_event:
                    if spil_event[2] not in SPIL_CPO_HISTORICAL_KEYS:
                        spil_discovered.append(dict(item))
                    continue
            # Route the same Series C report to one company-specific event even if found in another optics query.
            avicena = avicena_milestone(title) if AVICENA_COMPANY in COMPANIES else None
            if company == AVICENA_COMPANY or (avicena and avicena[2] == AVICENA_SERIES_C_KEY):
                if avicena and published:
                    item.update({"company": AVICENA_COMPANY, "ticker": "비상장", "score": 18,
                                 "key": event_key(AVICENA_COMPANY, title, source),
                                 "category": avicena[0], "stage": avicena[1]})
                    all_relevant.append(item)
                continue
            # The Nov-16 Huang/TSMC CPO analysis is historical commentary.
            # A late index appearance is not a newly signed order or roadmap revision.
            if company in {"NVIDIA", "CPO Packaging & Test", "CPO Equipment Supply Chain"}:
                if nvidia_cpo_leadership_outlook_only(title) or stale_nvidia_cpo_commentary(company, title, published):
                    continue
            apple_event = apple_siph_milestone(title) if company == APPLE_SIPH_COMPANY else None
            if company == APPLE_SIPH_COMPANY and apple_event is None:
                continue
            sc26_event = sc26_milestone(company, title) if company in SC26_COMPANIES else None
            if company in SC26_COMPANIES and sc26_event is None:
                continue
            infra_event = new_infra_milestone(company, title) if company in NEW_OPTICAL_INFRA_SCOPES else None
            if company in NEW_OPTICAL_INFRA_SCOPES:
                if infra_event is None:
                    continue
                new_infra_event_candidates[company] += 1
            # Do not route the same contract/shortage item into generic supplier
            # buckets, which formerly produced separate alert counts.
            if company == "Corning" and re.search(r"TrendForce.*(?:fiber|fibre).*shortage", title, re.I):
                continue
            networking_event = networking_supplier_milestone(
                company, title, source, item.get("published"))
            if company in NETWORKING_ADDED_SUPPLIERS and networking_event is None:
                continue
            # Even a trusted outlet's paraphrase of anonymous allocation
            # percentages does not establish a signed Meta customer award.
            if meta_anonymous_rumor(title) and not meta_official_source(item):
                continue
            meta_event = meta_milestone(title) if company == META_COMPANY else None
            if company == META_COMPANY and meta_event is None:
                continue
            # In 2026 an Oct-13 NVIDIA SEMICON research talk and the earlier
            # OFC 8×32=256Gb/s demonstration were widely syndicated as
            # "breakthrough CPO". Do not re-label that old academic prototype as
            # an NVIDIA product/customer milestone via the generic CPO buckets.
            if company in {"NVIDIA", "CPO Packaging & Test", "CPO Equipment Supply Chain"}:
                if is_nvidia_ooi_dwdm_topic(title):
                    continue
            ooi_event = ooi_dwdm_milestone(title) if company == OOI_COMPANY else None
            if company == OOI_COMPANY and ooi_event is None:
                continue

            # A power/fuel-cell article is not a generic 800G customer award.
            # Route it exclusively through the AAOI factory-power evidence gate.
            if company == "Applied Optoelectronics":
                if not has_actual_aaoi_identity(title):
                    continue
                if is_aaoi_power_topic(title):
                    continue
            power_event = power_milestone(title) if company == POWER_COMPANY else None
            if company == POWER_COMPANY and power_event is None:
                continue
            credo_event = credo_milestone(title) if company == CREDO_COMPANY else None
            if company == CREDO_COMPANY and credo_event is None:
                continue
            lite_event = lite_supply_event(title) if company == LITE_CAPACITY_COMPANY else None
            cpo_event = cpo_coupe_milestone(title) if company == "CPO Packaging & Test" else None
            if company == LITE_CAPACITY_COMPANY and lite_event is None:
                continue

            # Keep 800V-DC / SiC / GaN power architecture separate from optics.
            # Higher rack density can drive both power and optical changes, but one does
            # not prove the other. Power-only stories stay in the existing data-center
            # power watcher unless the headline contains a direct optical/CPO link.
            power_only = bool(re.search(
                r"\bSiC\b|silicon carbide|\bGaN\b|gallium nitride|800\s*V(?:DC)?|HVDC|power semiconductor",
                title,
                re.I,
            ))
            optical_link = bool(re.search(
                r"\bInP\b|indium phosphide|\bGaAs\b|gallium arsenide|砷化鎵|optical|transceiver|"
                r"\bCPO\b|\bNPO\b|1\.6T|3\.2T|laser|photodiode|silicon photonics|\bSiPh\b|COUPE|optical engine",
                title,
                re.I,
            ))
            if power_only and not optical_link:
                continue

            # Conference demonstrations are discovery signals, not commercial milestones.
            # ECOC/OFC showcase-only headlines are baselined unless they also include
            # customer/order/production/capacity/revenue/qualification evidence.
            conference_only = bool(re.search(r"\b(?:ECOC|OFC)\b|demonstrat(?:e|es|ed|ing|ion)|showcase|exhibit|booth", title, re.I))
            commercial_proof = bool(re.search(
                r"customer|order|bookings?|backlog|shipment|production|capacity|revenue|guidance|"
                r"qualification|qualified|certif|agreement|contract|supply|design win|ramp|mass production",
                title,
                re.I,
            ))
            if conference_only and not commercial_proof:
                continue

            structural_category = classify_structural_axis(company, title)
            if company in NEW_STRUCTURE_AXES and structural_category is None:
                continue
            if company in {"CPO Packaging & Test", "CPO Equipment Supply Chain"}:
                if not meaningful_fau_milestone(title):
                    continue

            score = signal_score(title, source)
            if apple_event:
                score = max(score, 16)
            if infra_event:
                # Stage-checked fiber preform, warrant or 864-core delivery titles
                # can be meaningful without "CPO" or 1.6T in the headline.
                score = max(score, 16)
            if ooi_event:
                # Abstract/3D optical-I/O titles need not contain today's
                # generic CPO speed/guidance terms; milestone is stage-verified.
                score = max(score, 12)
            if meta_event:
                score = max(score, 10)
            if credo_event:
                score = max(score, 10)
            if lite_event:
                # Supply booked until 2029 has no conventional product-speed or
                # "order" token. Never exclude a first-hand CEO quote on that basis.
                score = max(score, 18)
            if cpo_event:
                score = max(score, 12)
            if sc26_event:
                score = max(score, 16)
            if networking_event:
                # Only strictly verified commercial stages; network switches
                # may have no optical/CPO keyword in the headline.
                score = max(score, 11)
            if power_event:
                # Factory fuel cell / grid news often lacks 800G or "optical"
                # in the title, so the original optics score must not drop it.
                score = max(score, 10)
            # Require both a technology/data-movement term and a concrete commercial/action term.
            # CPO mentions alone are not enough: this prevents stock-reaction/commentary articles
            # from becoming alerts. Only a 3.2T milestone may bypass the action requirement.
            has_high = any(re.search(p, title, re.I) for p in HIGH_SIGNAL_PATTERNS)
            has_action = any(re.search(p, title, re.I) for p in ACTION_PATTERNS)
            very_strong = bool(re.search(r"\b3\.2\s*[Tt]\b", title, re.I))
            if not apple_event and not infra_event and not ooi_event and not power_event and not lite_event and not meta_event and not credo_event and not networking_event and not cpo_event and not sc26_event and (
                score < 7 or not has_high or (not has_action and not very_strong)
            ):
                continue
            key = event_key(company, title, source)
            item.update({
                "company": company,
                "ticker": meta["ticker"],
                "score": score,
                "key": key,
                "stage": apple_event[1] if apple_event else infra_event[1] if infra_event else ooi_event[1] if ooi_event else networking_event[1] if networking_event else credo_event[1] if credo_event else meta_event[1] if meta_event else lite_event[1] if lite_event else power_event[1] if power_event else sc26_event[1] if sc26_event else cpo_event[1] if cpo_event else structural_stage(company, structural_category, title) if structural_category else stage_for(title),
                "category": apple_event[0] if apple_event else infra_event[0] if infra_event else ooi_event[0] if ooi_event else networking_event[0] if networking_event else credo_event[0] if credo_event else meta_event[0] if meta_event else lite_event[0] if lite_event else power_event[0] if power_event else sc26_event[0] if sc26_event else cpo_event[0] if cpo_event else category_for(title, company),
            })
            all_relevant.append(item)

    # Recover this recent unsent funding event via issuer plus independent source.
    # Do not add the current round to a silent baseline or mutate successful receipts.
    avicena_direct_status = "existing_history_or_outside_backfill_window"
    if (AVICENA_COMPANY in COMPANIES and AVICENA_SERIES_C_KEY not in (state.get("seen_story_keys") or [])
            and dt.date(2026, 11, 24) <= NOW.date() <= dt.date(2026, 12, 8)):
        avicena_item, avicena_errors = avicena_series_c_backfill()
        errors.extend(avicena_errors)
        if avicena_item:
            all_relevant.append(avicena_item)
            avicena_direct_status = "issuer_and_independent_source_verified"
        else:
            avicena_direct_status = "direct_source_unverified; RSS provenance gate remains active"

    # Complement Google News RSS with a first-party Apple job check. A failed
    # official lookup is a source error, never evidence of "no announcement".
    # Only the reviewed November hiring can be backfilled; no stale replay.
    apple_job_status = "existing_history_or_outside_backfill_window"
    if (APPLE_SIPH_COMPANY in COMPANIES
            and APPLE_SIPH_HIRING_KEY not in (state.get("seen_story_keys") or [])
            and NOW.date() <= dt.date(2026, 11, 30)):
        apple_item, apple_errors = apple_siph_hiring_item()
        if apple_item:
            all_relevant.append(apple_item)
            apple_job_status = "official_role_identity_verified"
        else:
            apple_job_status = "official_source_unavailable_or_unverified"
        errors.extend(apple_errors)

    # Check the direct reported September shipment if not already sent.
    # It must not be relabeled as a new 355억원 contract or as booked revenue.
    if "taihan|2026-09-second-shipment" not in (state.get("seen_story_keys") or []):
        taihan_direct_verified, taihan_direct_status = verify_taihan_original_report()
        if taihan_direct_verified:
            company = TAIHAN_CABLE_COMPANY
            title = "대한광통신, 미국 하이퍼스케일 AI 데이터센터향 광케이블 2차 물량 공급 개시"
            event = new_infra_milestone(company, title)
            assert event and event[2] == "taihan|2026-09-second-shipment"
            all_relevant.append({
                "company":company, "ticker":COMPANIES[company]["ticker"],
                "title":title, "source":"데이터투자",
                "source_url":"https://m.datatooza.com",
                "link":TAIHAN_DIRECT_REPORT_URL,
                "published":"2026-10-21T02:59:00+00:00",
                "score":25, "key":event_key(company,title,"데이터투자"),
                "stage":event[1], "category":event[0],
                "firsthand_report_verified":True,
            })
            new_infra_event_candidates[company] += 1
            new_infra_source_ok[company] = True
        else:
            errors.append("대한광통신 10/21 원문 직접 검증 보류")
    spacex_jobs_status = "not_enabled"
    spacex_jobs_count = 0
    if SPACEX_OPTICS_COMPANY in COMPANIES:
        spacex_items, spacex_errors, spacex_jobs_status = spacex_optical_jobs(
            seen_ids=state.get("spacex_optics_reported_job_ids") or [], observed=NOW)
        all_relevant.extend(spacex_items)
        errors.extend(spacex_errors)
        spacex_jobs_count = len(spacex_items)

    spil_health = {"status": "not_enabled", "official_ok": 0, "official_attempted": 0,
                   "rss_ok": 0, "rss_attempted": 0, "verified_count": 0}
    if SPIL_CPO_COMPANY in COMPANIES:
        spil_items, spil_errors, spil_health = spil_cpo_collect(spil_discovered, NOW)
        all_relevant.extend(spil_items)
        errors.extend(spil_errors)

    # Fail closed when the discovery layer is unhealthy. Never advance baselines
    # or silently report "no change" after a broad upstream outage.
    required_successes = max(3, (sum(not m.get("direct_only") for m in COMPANIES.values()) + 1) // 2)
    if successful_company_queries < required_successes:
        if PENDING_PATH.exists():
            PENDING_PATH.unlink()
        if ALERT_PATH.exists():
            ALERT_PATH.unlink()
        STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
        status_lines = [
            "# AI 네트워킹·광통신 감시 상태",
            "",
            f"- 소스 상태: 실패 — 정상 조회 {successful_company_queries}/{attempted_company_queries}",
            f"- 최소 정상 소스 기준: {required_successes}",
            "- 상태 기준선: 갱신하지 않음",
            "- Telegram: 송출하지 않음",
        ]
        if errors:
            status_lines.extend(["", "## 소스 오류"] + [f"- {e}" for e in errors])
        STATUS_PATH.write_text("\n".join(status_lines).strip() + "\n", encoding="utf-8")
        print(f"source_health_failed=true successful={successful_company_queries} attempted={attempted_company_queries} errors={len(errors)}")
        raise RuntimeError("Discovery sources unhealthy; state intentionally not advanced")

    # Source-quality gate: unknown/low-quality sources cannot trigger by themselves.
    # They are admitted only when a higher-quality source independently reports the same event.
    def source_is_corroborated(item: dict) -> bool:
        if item.get("company") == SPIL_CPO_COMPANY:
            return item.get("spil_evidence") in {"official_body", "trade_crosscheck"}
        if item.get("company") == SPACEX_OPTICS_COMPANY:
            return spacex_job_source_verified(item)
        if item.get("company") == AVICENA_COMPANY:
            return avicena_source_verified(item, all_relevant)
        if item.get("company") == APPLE_SIPH_COMPANY:
            return apple_siph_source_verified(item, all_relevant)
        if item.get("company") in SC26_COMPANIES:
            return sc26_source_verified(item, all_relevant)
        if item.get("company") == "CPO Packaging & Test" and str(item.get("source") or "").lower() in {"funda", "fundaai"}:
            origin = urllib.parse.urlparse(item.get("source_url") or "").hostname or ""
            return origin.lower() == "fundaai.substack.com"
        if item.get("company") == CREDO_COMPANY and source_priority(item.get("source") or "") < 80:
            return False
        if item.get("company") == META_COMPANY and meta_official_source(item):
            return True
        if source_priority(item.get("source") or "") >= 65:
            return True

        # Private photonics startups are often first covered by specialist media.
        # Allow a low-priority source only when a second independent outlet reports
        # the same underlying event. One low-quality article can never trigger alone.
        if item.get("company") in {"Volantis", "Lightmatter", "Ayar Labs", "Xscape Photonics"}:
            corroborating_sources = {
                normalize_text(other.get("source") or "").lower()
                for other in all_relevant
                if other is not item
                and normalize_text(other.get("source") or "").lower() != normalize_text(item.get("source") or "").lower()
                and same_underlying_story(item, other)
            }
            if corroborating_sources:
                return True

        return any(
            other is not item
            and source_priority(other.get("source") or "") >= 65
            and same_underlying_story(item, other)
            for other in all_relevant
        )

    quality_candidates = list(all_relevant)
    all_relevant = [
        item for item in quality_candidates
        if (
            source_is_corroborated(item)
            and credible_structural_source(item, quality_candidates)
            and verified_power_event(item, quality_candidates)
            and lite_high_quality_source(item, quality_candidates)
            and meta_verified(item)
            and official_ooi_source(item)
            and new_infra_evidence_verified(item, quality_candidates)
        )
    ]

    # Deferred items passed this same source/quality gate in an earlier
    # scan. Preserve their original date and full payload even after the RSS
    # lookback expires; still pass existing semantic dedupe below.
    for queued in state.get("translation_deferred_items") or []:
        if (isinstance(queued, dict) and all(queued.get(k) for k in ("key","company","title","source","category","stage","ticker","link"))
                and queued["key"] == event_key(queued["company"],queued["title"],queued["source"])
                and not (YOLE_CAPACITY_KEY in (state.get("seen_story_keys") or []) and yole_known_release_title(queued["title"]))):
            all_relevant.append(queued)
    # Stable order: newest first, then score.
    def sort_key(item: dict):
        published = item.get("published") or "1970-01-01T00:00:00+00:00"
        return (published, item.get("score", 0))

    all_relevant.sort(key=sort_key, reverse=True)

    # Collapse syndicated/mirrored articles about the same underlying event.
    # Prefer the company release or higher-quality reporting instead of counting
    # each headline/source as a separate "new change".
    deduped: list[dict] = []
    for item in all_relevant:
        exact_index = next(
            (idx for idx, existing in enumerate(deduped) if same_article_identity(item, existing)),
            None,
        )
        if exact_index is not None:
            deduped[exact_index] = merge_article_scopes(deduped[exact_index], item)
            continue

        matched_index = next(
            (idx for idx, existing in enumerate(deduped) if same_underlying_story(item, existing)),
            None,
        )
        if matched_index is None:
            deduped.append(item)
            continue
        if prefer_story_item(item, deduped[matched_index]):
            replacement = dict(item)
            if deduped[matched_index].get("related_scopes"):
                replacement["related_scopes"] = list(deduped[matched_index]["related_scopes"])
            deduped[matched_index] = replacement

    initialized = bool(state.get("initialized"))
    dedupe_version = int(state.get("dedupe_version") or 0)
    seen_story_keys = (
        set(state.get("seen_story_keys") or [])
        | set(KNOWN_PHOTONIC_BASELINE_KEYS)
        | set(KNOWN_NEW_STRUCTURE_KEYS)
        | set(POWER_BASELINE_KEYS)
        | set(LITE_PRIOR_KEYS)
        | set(META_KNOWN_KEYS)
        | set(CREDO_PRIOR_EVENT_KEYS)
        | set(OOI_REFERENCE_BASELINE_KEYS)
        | set(NEW_OPTICAL_INFRA_BASELINES)
        | set(COUPE_FUNDA_PRIOR_KEYS)
        | {NVIDIA_HUANG_CPO_OUTLOOK_KEY}
        | set(AVICENA_PRIOR_KEYS)
        | set(SC26_KNOWN_KEYS)
    )
    seen_story_records = [
        record for record in (state.get("seen_story_records") or [])
        if retain_historical_optics_record(record)
    ]

    for item in deduped:
        item["story_key"] = canonical_story_key(item["company"], item["title"])

    reported_spacex_ids = {str(x) for x in (state.get("spacex_optics_reported_job_ids") or [])}

    def already_seen(item: dict) -> bool:
        if item.get("company") == SPACEX_OPTICS_COMPANY and str(item.get("spacex_job_id")) in reported_spacex_ids:
            return True
        if item["key"] in seen:
            return True
        story_key = item.get("story_key")
        if story_key and story_key in seen_story_keys:
            return True
        for previous in seen_story_records:
            if same_article_identity(item, previous):
                return True
            if previous.get("company") != item.get("company"):
                continue
            # Never let a previously-sent low-quality/market-reaction source suppress
            # a later official or high-quality structural event.
            if source_priority(previous.get("source") or "") < 65:
                continue
            try:
                prev_dt = dt.datetime.fromisoformat(previous.get("published") or "")
                item_dt = dt.datetime.fromisoformat(item.get("published") or "")
                if abs((item_dt - prev_dt).total_seconds()) > 7 * 24 * 3600:
                    continue
            except Exception:
                pass
            if same_underlying_story(item, previous):
                return True
        return False

    new_items = [item for item in deduped if not already_seen(item)]

    updated_seen = list(dict.fromkeys([item["key"] for item in deduped] + list(seen)))[:1500]
    updated_story_keys = list(dict.fromkeys(
        [item["story_key"] for item in deduped if item.get("story_key")] + list(seen_story_keys)
    ))[:500]
    new_story_records = [{
        "company": item.get("company"),
        "category": item.get("category"),
        "title": item.get("title"),
        "source": item.get("source"),
        "published": item.get("published"),
        "link": item.get("link"),
    } for item in deduped if source_priority(item.get("source") or "") >= 65]

    # Clean legacy state: remove low-quality reaction sources and collapse
    # syndicated/mirrored records by underlying event, not just exact text.
    merged_story_records = []
    for record in new_story_records + seen_story_records:
        if source_priority(record.get("source") or "") < 65:
            continue
        if any(
            same_article_identity(record, existing) or same_underlying_story(record, existing)
            for existing in merged_story_records
        ):
            continue
        merged_story_records.append(record)
        if len(merged_story_records) >= 500:
            break

    pending = {
        "initialized": True,
        "dedupe_version": 3,
        "quality_version": 3,
        "photonic_compute_version": 6,
        "optical_material_version": 1,
        "cpo_equipment_version": 2,
        "optical_policy_version": 2,
        "korea_optics_version": 1,
        "optical_bottleneck_version": 1,
        "optical_packaging_version": 2,
        "structural_optics_version": STRUCTURAL_OPTICS_VERSION,
        "aaoi_taiwan_power_watch_version": POWER_MONITOR_VERSION,
        "lumentum_supply_watch_version": LITE_SUPPLY_VERSION,
        "meta_optical_watch_version": META_WATCH_VERSION if meta_source_healthy else int(state.get("meta_optical_watch_version") or 0),
        "credo_optics_watch_version": CREDO_MONITOR_VERSION if credo_source_healthy else int(state.get("credo_optics_watch_version") or 0),
        "credo_optics_source_ok": credo_source_healthy,
        "nvidia_ooi_dwdm_watch_version": OOI_WATCH_VERSION if ooi_source_healthy else int(state.get("nvidia_ooi_dwdm_watch_version") or 0),
        "new_optical_infra_watch_version": NEW_OPTICAL_INFRA_VERSION if all(new_infra_source_ok.values()) else int(state.get("new_optical_infra_watch_version") or 0),
        "new_optical_infra_source_ok": new_infra_source_ok,
        "new_optical_infra_source_errors": new_infra_source_errors,
        "new_optical_infra_event_candidates": new_infra_event_candidates,
        "taihan_second_shipment_original_verified": taihan_direct_verified,
        "taihan_second_shipment_original_status": taihan_direct_status,
        "nvidia_ooi_dwdm_source_ok": ooi_source_healthy,
        "nvidia_ooi_dwdm_verified_reference": OOI_VERIFIED_REFERENCE,
        "credo_verified_baseline": CREDO_VERIFIED_BASELINE,
        "meta_optical_source_ok": meta_source_healthy,
        "meta_optical_last_healthy_kst": dt.datetime.now(KST).isoformat(timespec="seconds") if meta_source_healthy else state.get("meta_optical_last_healthy_kst"),
        "aaoi_taiwan_power_source_ok": power_source_healthy,
        "aaoi_taiwan_power_last_healthy_kst": (
            dt.datetime.now(KST).isoformat(timespec="seconds")
            if power_source_healthy else state.get("aaoi_taiwan_power_last_healthy_kst")
        ),
        "aaoi_taiwan_power_errors": power_source_errors,
        "volantis_verified_baseline": VOLANTIS_VERIFIED_BASELINE,
        "last_checked_kst": dt.datetime.now(KST).isoformat(timespec="seconds"),
        "seen_keys": updated_seen,
        "seen_story_keys": updated_story_keys,
        "seen_story_records": merged_story_records,
        "relevant_item_count": len(deduped),
        "source_errors": errors,
        "query_health": query_health,
        "spacex_optics_jobs_status": spacex_jobs_status,
        "spil_cpo_health": spil_health,
        "spil_cpo_reference": SPIL_CPO_REFERENCE,
        "spacex_optics_last_healthy_kst": dt.datetime.now(KST).isoformat(timespec="seconds") if spacex_jobs_status == "official_board_verified" else state.get("spacex_optics_last_healthy_kst"),
        "avicena_direct_status": avicena_direct_status,
        "avicena_last_healthy_search_kst": (
            dt.datetime.now(KST).isoformat(timespec="seconds")
            if query_health.get(AVICENA_COMPANY, {}).get("attempted", 0) > 0
            and query_health[AVICENA_COMPANY]["attempted"] == query_health[AVICENA_COMPANY]["successful"]
            else state.get("avicena_last_healthy_search_kst")
        ),
        "sc26_event_watch_version": 1,
        "sc26_last_checked_kst": dt.datetime.now(KST).isoformat(timespec="seconds") if all(
            query_health.get(k, {}).get("successful", 0) == query_health.get(k, {}).get("attempted", -1)
            and query_health.get(k, {}).get("attempted", 0) > 0 for k in SC26_COMPANIES
        ) else state.get("sc26_last_checked_kst"),
        "funda_cpo_search_ok": funda_index_ok,
        "funda_cpo_last_search_healthy_kst": dt.datetime.now(KST).isoformat(timespec="seconds") if funda_index_ok else state.get("funda_cpo_last_search_healthy_kst"),
        "query_diagnostics_version": 1,
        # The one-time correction is committed only after a Telegram API
        # delivery confirmation (push validation never persists any state).
        "aaoi_power_prior_alert_correction_done": True,
    }
    pending = preserve_delivery_metadata(state, pending)
    if "yole_capacity_forecast" in state:
        pending["yole_capacity_forecast"] = state["yole_capacity_forecast"]
    translation_holds = []

    # One-time migration: establish the semantic/event baseline silently so the
    # dedupe upgrade itself cannot resend already reported stories.
    if dedupe_version < 2:
        alert_items = []
    else:
        equipment_version = int(state.get("cpo_equipment_version") or 0)
        if equipment_version < 2:
            new_items = [item for item in new_items if item.get("company") != "CPO Equipment Supply Chain"]
        optical_policy_version = int(state.get("optical_policy_version") or 0)
        if optical_policy_version < 1:
            new_items = [item for item in new_items if item.get("company") not in {"US Optical Policy", "AXT"}]
        if optical_policy_version < 2:
            new_items = [item for item in new_items if item.get("company") != "InP Supply Chain"]
        korea_optics_version = int(state.get("korea_optics_version") or 0)
        if korea_optics_version < 1:
            new_items = [item for item in new_items if item.get("company") not in {"Opticore", "OE Solutions"}]
        optical_bottleneck_version = int(state.get("optical_bottleneck_version") or 0)
        if optical_bottleneck_version < 1:
            # Establish the newly added bottleneck branches silently. Only future
            # customer, order, reliability, production, reach or standard changes alert.
            new_items = [
                item for item in new_items
                if item.get("company") not in {
                    "Sungho Electronics / ADST",
                    "POET Technologies",
                    "TFLN Supply Chain",
                    "ELS Connector Supply Chain",
                }
            ]
        optical_packaging_version = int(state.get("optical_packaging_version") or 0)
        if optical_packaging_version < 1:
            # ECOC-era known packaging/test headlines become the baseline silently.
            # Future customer, capacity, yield, shipment, testing-throughput or guidance changes alert.
            new_items = [
                item for item in new_items
                if item.get("company") not in {"Fabrinet", "CPO Packaging & Test"}
            ]
        elif optical_packaging_version < 2:
            # Establish the new package-substrate/interposer branch silently.
            # Future customer, capacity, yield, shipment, thermal/warpage or qualification changes alert.
            new_items = [
                item for item in new_items
                if item.get("category") not in {
                    "CPO 광패키징 기판·양산",
                    "CPO 광패키징 기판·수율·열검증",
                    "CPO 광패키징 기판·인터포저",
                }
            ]
        # Baseline known 3M 8-K, TrendForce 10/19 study and the Taihan 2/6
        # contracts by semantic key. A separately verified actual shipment is
        # eligible even on first rollout (no global suppression of true events).
        new_items = [
            item for item in new_items
            if item.get("company") not in NEW_OPTICAL_INFRA_SCOPES
            or new_infra_source_ok.get(item.get("company"), False)
        ]
        ooi_version = int(state.get("nvidia_ooi_dwdm_watch_version") or 0)
        if ooi_version < OOI_WATCH_VERSION or not ooi_source_healthy:
            # First migration is silent. 2023 feasibility and the March/October
            # 2026 prototype reports are not new signed customer orders.
            # A failed research-news query also must not advance OOI milestones.
            new_items = [item for item in new_items if item.get("company") != OOI_COMPANY]
        credo_version = int(state.get("credo_optics_watch_version") or 0)
        if credo_version < CREDO_MONITOR_VERSION or not credo_source_healthy:
            # Baseline already-published FY27 optics guidance, SRMO launch,
            # 2027 ALC shipping plans and FY28 NPO roadmap silently.
            # Future binding customer wins, orders, production and shipment
            # milestones remain eligible with distinct semantic keys.
            new_items = [item for item in new_items if item.get("company") != CREDO_COMPANY]
        meta_version = int(state.get("meta_optical_watch_version") or 0)
        if meta_version < META_WATCH_VERSION or not meta_source_healthy:
            # Initial upgrade establishes an old-story baseline without
            # replaying the Jan contract or Oct OCP release.
            new_items = [item for item in new_items if item.get("company") != META_COMPANY]
        power_version = int(state.get("aaoi_taiwan_power_watch_version") or 0)
        if power_version < POWER_MONITOR_VERSION or not power_source_healthy:
            # Seed October-2026 EPC press as history; suppress power events
            # during a partial source outage without affecting other watchers.
            new_items = [item for item in new_items if item.get("company") != POWER_COMPANY]
        structural_version = int(state.get("structural_optics_version") or 0)
        if structural_version < STRUCTURAL_OPTICS_VERSION:
            # First upgrade run baselines historical OCP and OPEN NPO coverage.
            # Never send 2025/July-2026 membership or a 2026 COUPE roadmap as
            # a newly-confirmed customer purchase or initial NPO shipment.
            new_items = [
                item for item in new_items
                if item.get("company") not in NEW_STRUCTURE_AXES
            ]
        photonic_compute_version = int(state.get("photonic_compute_version") or 0)
        if photonic_compute_version < 5:
            new_items = [item for item in new_items if item.get("company") not in {"Volantis", "Lightmatter", "Ayar Labs", "Xscape Photonics"}]
        if photonic_compute_version < 6:
            # Baseline currently-known funding/architecture announcements silently.
            # Future customer, silicon, production, or revenue-ramp events remain eligible.
            new_items = [
                item for item in new_items
                if item.get("category") not in {
                    "광메모리 투자·개발자금",
                    "광컴퓨팅 투자·양산확대",
                    "Photonic Fabric 광스케일업",
                }
            ]
        alert_items, translation_holds = prepare_alert_items(new_items) if initialized else ([], [])
    # A full candidate scan is not a delivery receipt. In steady-state runs,
    # leave events beyond the eight-alert cap eligible for the following check.
    # Silent first-run/migration baselines remain unchanged.
    selected_keys = {item["key"] for item in alert_items}
    deferred_items = [item for item in new_items if item["key"] not in selected_keys] if initialized and dedupe_version >= 2 else []
    deferred_keys = {item["key"] for item in deferred_items}
    deferred_story_keys = {item["story_key"] for item in deferred_items if item.get("story_key")}
    if deferred_keys:
        pending["seen_keys"] = [key for key in pending["seen_keys"] if key not in deferred_keys]
        pending["seen_story_keys"] = [key for key in pending["seen_story_keys"] if key not in deferred_story_keys]
        pending["seen_story_records"] = [record for record in pending["seen_story_records"] if event_key(
            str(record.get("company") or ""), str(record.get("title") or ""),
            str(record.get("source") or "")) not in deferred_keys]
    pending["deferred_alert_count"] = len(deferred_items)
    pending["translation_deferred_items"] = deferred_items
    pending["translation_deferred_count"] = len(translation_holds)
    if translation_holds:
        print("optics_translation_deferred=" + str(len(translation_holds)))
    # Selected job IDs enter pending state, not the delivered baseline before a receipt.
    pending["spacex_optics_reported_job_ids"] = sorted(reported_spacex_ids | {
        str(item["spacex_job_id"]) for item in alert_items
        if item.get("company") == SPACEX_OPTICS_COMPANY and spacex_job_source_verified(item)
    })
    if ALERT_PATH.exists():
        ALERT_PATH.unlink()

    for i, first in enumerate(alert_items):
        for second in alert_items[i + 1:]:
            if same_article_identity(first, second):
                raise RuntimeError(
                    "Duplicate article identity reached Telegram alert stage; refusing to send"
                )

    if alert_items:
        policy_only = all(item.get("company") == "US Optical Policy" for item in alert_items)
        korea_optics_only = all(item.get("company") in {"Opticore", "OE Solutions"} for item in alert_items)
        photonic_compute_only = all(item.get("company") in {"Volantis", "Lightmatter", "Ayar Labs", "Xscape Photonics"} for item in alert_items)
        if all(item.get("company") == SPIL_CPO_COMPANY for item in alert_items):
            alert_header = "🚨 <b>엔비디아·SPIL CPO 광엔진 생산능력·양산 변화</b>"
        elif all(item.get("company") == SPACEX_OPTICS_COMPANY for item in alert_items):
            alert_header = "🚨 <b>스페이스X 광학 공급망·조달 선행신호</b>"
        elif all(item.get("company") == APPLE_SIPH_COMPANY for item in alert_items):
            alert_header = "🚨 <b>애플 데이터센터 실리콘 포토닉스·광연결 실제 변화</b>"
        elif policy_only:
            alert_header = "🚨 <b>미국 광트랜시버 규제 변화 감지</b>"
        elif korea_optics_only:
            alert_header = "🚨 <b>국내 AI 광통신 수주·검증 변화 감지</b>"
        elif photonic_compute_only:
            alert_header = "🚨 <b>AI 광컴퓨팅·광메모리 구조 변화 감지</b>"
        elif all(item.get("company") in SC26_COMPANIES for item in alert_items):
            alert_header = "🚨 <b>SC26 슈퍼컴퓨팅·CPO·TOP500 핵심 변화</b>"
        elif all(item.get("category") in COUPE_SIGNAL_CATEGORIES for item in alert_items):
            alert_header = "🚨 <b>TSMC COUPE·CPO 본딩·검사·양산 일정 변화</b>"
        elif all(item.get("company") == OOI_COMPANY for item in alert_items):
            alert_header = "🚨 <b>엔비디아 OOI·DWDM 기술검증·양산 단계 변화</b>"
        elif all(item.get("company") == CREDO_COMPANY for item in alert_items):
            alert_header = "🚨 <b>크레도 광학·NPO 실제 상용화 단계 변화</b>"
        elif all(item.get("company") == META_COMPANY for item in alert_items):
            alert_header = "🚨 <b>메타 광통신 공급사·NPO/CPO 실제 변화</b>"
        elif all(item.get("company") == AMAZON_EBO_COMPANY for item in alert_items):
            alert_header = "🚨 <b>3M·Amazon 데이터센터 광연결 계약·구매 변화</b>"
        elif all(item.get("company") == FIBER_SPOT_COMPANY for item in alert_items):
            alert_header = "🚨 <b>광섬유 공급 부족·현물가격·모재 증설 변화</b>"
        elif all(item.get("company") == TAIHAN_CABLE_COMPANY for item in alert_items):
            alert_header = "🚨 <b>대한광통신 미국 AI 데이터센터 광케이블 출하·계약 변화</b>"
        elif all(item.get("company") == POWER_COMPANY for item in alert_items):
            alert_header = "🚨 <b>AAOI 대만 전력확보·광모듈 증설 변화 감지</b>"
        elif all(item.get("company") in {"Lumentum", LITE_CAPACITY_COMPANY} for item in alert_items) and any(item.get("company") == LITE_CAPACITY_COMPANY for item in alert_items):
            alert_header = "🚨 <b>루멘텀 광부품 공급부족·증설 구조 변화</b>"
        else:
            alert_header = "🚨 <b>AI 네트워킹·광통신 구조 변화 감지</b>"
        lines = [
            alert_header,
            f"조회시각(KST): {html.escape(dt.datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S'))}",
            f"{'포착·누락 보완' if any(item.get('company') == SPACEX_OPTICS_COMPANY for item in alert_items) else '신규 변화'}: <b>{len(alert_items)}건</b>",
            "",
        ]
        spacex_items = [item for item in alert_items if item.get("company") == SPACEX_OPTICS_COMPANY]
        spacex_rendered = False
        for idx, item in enumerate(alert_items, 1):
            if item.get("company") == SPACEX_OPTICS_COMPANY:
                if not spacex_rendered:
                    lines.extend(render_spacex_job_sections(spacex_items))
                    spacex_rendered = True
                continue
            pub = ""
            if item.get("published"):
                try:
                    pub_dt = dt.datetime.fromisoformat(item["published"]).astimezone(KST)
                    pub = pub_dt.strftime("%Y-%m-%d %H:%M KST")
                except Exception:
                    pub = item["published"]
            if item.get("company") == APPLE_SIPH_COMPANY and item.get("official_apple_job_verified"):
                pub = (item.get("official_posted_date") or "공식") + " (공고일·시각 미공개)"
            category = item["category"]
            public_title = item.get("verified_public_title") or alert_public_title(item)
            lines.extend([
                f"<b>{idx}) {html.escape(DISPLAY_NAMES_KO.get(item['company'], item['company']))} ({html.escape(item['ticker'])}) — {html.escape(category)}</b>",
                f"• 단계: {html.escape(item['stage'])}" + (
                    " — 검색 기사 분류·공식 원문과 실제 발효 여부 확인 필요"
                    if item.get("company") == "US Optical Policy" else ""),
                ("• 확인 수준: 취재 원문 직접 열람·회사 관계자 발언(공식 분기 매출 공시 별도)"
                 if item.get("firsthand_report_verified") is True
                 else "• 확인 수준: 당사자·공식자료" if new_infra_official_source(item)
                 else "• 확인 수준: 복수 신뢰매체 교차확인 · 계약·출하 원문 확인 필요")
                if item['company'] in NEW_OPTICAL_INFRA_SCOPES else (
                "• 확인 수준: NVIDIA·학술 1차 자료(OOI 시제품·DWDM 256Gb/s 기존 시연과 신규 양산 구분)" if item['company'] == OOI_COMPANY else (
                "• 확인 수준: 회사 공식·신뢰자료의 단계별 확인(광학 목표/시제품/고객 계약/실제 출하 구분)" if item['company'] == CREDO_COMPANY else (
                "• 확인 수준: 메타·공급사·공식 규격 1차 자료(익명 점유율 제외)" if item['company'] == META_COMPANY else (
                f"• 확인 수준: {html.escape(evidence_label(item))}" if item['company'] in NEW_STRUCTURE_AXES else (
                    "• 확인 수준: Bloomberg 직접 인터뷰 등 신뢰 보도·회사 공시와 구분"
                ) if item['company'] == LITE_CAPACITY_COMPANY else (
                    "• 확인 수준: 공급사 공식발표" if official_power_source(item) else
                    "• 확인 수준: 독립 신뢰매체 교차확인·실제 계약조건 재검증 필요"
                ) if item['company'] == POWER_COMPANY else "")))),
                f"• 제목: {html.escape(public_title)}",
                f"• 출처·시각: {html.escape(item.get('source') or '미표기')} / {html.escape(pub or '시각 미표기')}",
            ])
            if item.get("company") == SPIL_CPO_COMPANY:
                lines.append("• 확인 수준: " + ("당사자 공식 원문·게시일 확인" if item.get("spil_evidence") == "official_body" else "서로 다른 전문매체 보도 대조 · 공식 확정 전"))
                if item.get("spil_official_date"):
                    lines.append("• 공식 발표일: " + html.escape(item["spil_official_date"]))
                lines.append("• 기존 기준(2026-10-21): SPIL 대만 CPO 광엔진 조립 생산능력, 2026년 3분기 소량 생산 → 2027년 중반 15배 목표 → 2028년 말 추가 2배 목표(누적 30배는 계산상 목표).")
                lines.append("• 실제 양품 생산량·가동률·출하량·매출, 투자금액 및 개별 장비 발주와는 구분합니다.")
                links = item.get("spil_evidence_links") or []
                if links:
                    lines.append("• 검증 출처: " + " / ".join(f'<a href="{html.escape(url, quote=True)}">근거 {i}</a>' for i, url in enumerate(links, 1)))
                lines.append(f'• <a href="{SPIL_CPO_REFERENCE["nvidia_url"]}">엔비디아 기존 발표</a> / <a href="{SPIL_CPO_REFERENCE["spil_url"]}">SPIL 기존 발표</a>')
            if item.get("company") == AVICENA_COMPANY:
                lines.append("• 확인 수준: " + ("발행사 발표 본문·별도 투자사/언론 원문 대조" if item.get("avicena_direct_verified") else "공식 도메인 검색 제목 또는 공식·독립보도 제목 대조(원문 검증 단계 별도)"))
                if item.get("story_key") == AVICENA_SERIES_C_KEY:
                    lines.append("• 공개일: 2026년 11월 24일(공식 페이지 게시일; 본문 9월 24일 표기 불일치). 투자금은 전체 라운드 금액이며 삼성·SK하이닉스 각각의 투자액이 아님.")
                    lines.append("• 기존 단계: 2026년 8월 평가제품 최대 1Tbps(335채널×3Gbps) 출하, 9월 탈착형 시연, 2027년 첫 상용제품 출시 목표. 실제 공급계약·대량생산 미확정.")
                    lines.append("• 투자 참여: 인터베스트 주도, 삼성 Catalyst Fund·SK하이닉스 Ventures·AMD Ventures 등. 이전 삼성 2022년, SK하이닉스 2025년 5월 투자와 별개.")
                    lines.append("• <a href=\"" + html.escape(AVICENA_RELEASE_URL, quote=True) + "\">회사 발표</a> / <a href=\"" + html.escape(AVICENA_INVESTOR_URL, quote=True) + "\">미쓰비시케미칼 투자 발표</a>")
            if item.get("company") == APPLE_SIPH_COMPANY:
                if canonical_story_key(item["company"], item["title"]) == APPLE_SIPH_HIRING_KEY:
                    lines.append("• 독립 공식 근거: 애플 채용공고 200684866(11/03)·200695336(11/16), 실제 확인된 역할만 공식 확인")
                    lines.append("• <a href=\"https://jobs.apple.com/en-us/details/200684866-0836/silicon-photonics-epm-data-center-soc?team=APPST\">Apple 데이터센터 SoC 채용</a> / <a href=\"https://jobs.apple.com/en-in/details/200695336-3401/silicon-photonics-optical-packaging-eng?team=HRDWR\">Apple 광학 패키징 채용</a>")
                    lines.append("• 390억달러(기존 기사 약 51조원)는 트렌드포스의 2030년 CPO·NPO 시장 전망이지 애플 투자·수주액이 아님")
                lines.append("• 계약·고객·생산량·실매출: 공식 확인 전에는 절대 확정 표현 금지")
            if item.get("company") in SC26_COMPANIES:
                lines.append("• 확인 수준: " + ("발표기관 공식 원천(계약·실가동 단계 구분)" if (
                    any((urllib.parse.urlparse(item.get("source_url") or "").hostname or "").endswith(d) for d in SC26_OFFICIAL_DOMAINS)
                ) else "복수 보도 대조·공식 발표 여부 별도 검증 필요"))
            if item.get("category") in COUPE_SIGNAL_CATEGORIES:
                lines.append("• 확인 수준: "  + ("FUNDA 전문가 조사·추정, 회사 공식 확인 전" if str(item.get("source") or "").lower() in {"funda", "fundaai"} else "보도·당사자 발표 구분 필요, 실제 수율·선정·출하 원문 재확인"))
            related_categories = []
            for scope in item.get("related_scopes") or []:
                related = str(scope.get("category") or "")
                if related and related != category and related not in related_categories:
                    related_categories.append(related)
            if related_categories:
                lines.append(f"• 연관 감시축: {html.escape(' + '.join(related_categories))}")
            lines.extend([
                f"• 투자 의미: {html.escape(meaning_for(category))}",
                f"• 역풍 확인: {html.escape(risk_for(category))}",
                f"• <a href=\"{html.escape(item['link'], quote=True)}\">원문 링크</a>",
                "",
            ])
        lines.extend([
            "<b>감시 기준</b>",
            "• 고객·수주·양산: 3M EBO 실제 구매·대한광통신 출하·1.6T·NPO/CPO 고객 검증",
            "• 병목·정책: 광섬유 현물가격·모재 증설·루멘텀 공급예약·FAU·전력·미국 규제",
            "• 제외: 전시·데모·단순 주가반응·기존 기사 재탕은 알림하지 않음",
        ])
        ALERT_PATH.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")

    # Repair two real misfires from code-push runs during the watcher upgrade:
    # 267 was not an AAOI event; 268 was a baseline EPC announcement, not a
    # verified energized plant or incremental optical production.
    # A correction is operational hygiene, not a newly detected market event.
    correction_due = not bool(state.get("aaoi_power_prior_alert_correction_done"))
    if correction_due:
        correction_lines = [
            "<b>[정정] AI 광통신·AAOI 대만 전력 알림</b>",
            "",
            "• 이전 메시지 267: 중화전신(Chunghwa Telecom) 데이터센터 기사가 AAOI 감시로 잘못 분류됐습니다. AAOI 신규 사업사건으로 취급하지 마십시오.",
            "• 이전 메시지 268: AAOI 대만 사업장·블룸에너지 SOFC의 EPC 추진 보도는 관련 사실이지만, 신규 전원 인가·발전 가동·1.6T 출하가 확인된 사건은 아닙니다.",
            "• 확인된 사실: Leadray Energy가 설계·조달·시공을 맡아 SOFC를 도입하는 사업이며, 2027년 1분기 운전 개시는 목표 일정입니다.",
            "• 아직 미공개: 이 사업장의 정격출력(MW), 계약금액, 보조금 승인액, 가스계통·전원 인가일, 추가 광트랜시버 생산량.",
            "• 개선: 이후 전력 계약→착공→검수→가동→고객별 인증·출하를 분리 검증하고, 코드 변경(push)은 전송 및 감시 기준선 갱신을 하지 않습니다.",
            "• <a href=\"https://technews.tw/2026/10/08/bloom-energy-ai-optical-supply-chain-sofc-gigalight-expands-production/\">대만 현지 보도</a>"
            " / <a href=\"https://appliedoptoelectronics.gcs-web.com/node/17511/html\">AAOI 2026년 2분기 공식 자료</a>",
        ]
        correction_html = "\n".join(correction_lines).strip() + "\n"
        if ALERT_PATH.exists():
            with ALERT_PATH.open("a", encoding="utf-8") as handle:
                handle.write("\n" + correction_html)
        else:
            ALERT_PATH.write_text(correction_html, encoding="utf-8")

    status_lines = [
        "# AI 네트워킹·광통신 감시 상태",
        "",
        f"- 조회시각(KST): {dt.datetime.now(KST).isoformat(timespec='seconds')}",
        f"- 기준선 초기화 여부: {'예' if initialized else '아니오 — 이번 실행은 기준선만 저장'}",
        f"- 관련 신규 사건 후보: {len(new_items)}건",
        f"- SpaceX 공식 광학 채용 원천: {spacex_jobs_status} · 검증된 공고 {spacex_jobs_count}건",
        f"- SPIL CPO 독립 조회: {spil_health['status']} · 공식 {spil_health['official_ok']}/{spil_health['official_attempted']} · 검색 {spil_health['rss_ok']}/{spil_health['rss_attempted']} · 검증 후보 {spil_health['verified_count']}건(부분 실패는 발표 없음으로 간주하지 않음)",
        f"- Avicena LightBundle 직접 원천 확인: {avicena_direct_status}",
        f"- Avicena 검색 성공/시도: {query_health.get(AVICENA_COMPANY, {}).get('successful', 0)}/{query_health.get(AVICENA_COMPANY, {}).get('attempted', 0)}",
        f"- Apple 데이터센터 실리콘 포토닉스 채용 공식 조회: {apple_job_status}",
        f"- Telegram 전송 대상 사건: {len(alert_items)}건(실제 전송 여부는 수신 확인 기록으로 판정)",
        f"- 발송 한도·번역 보류로 다음 조회에 남긴 사건: {len(deferred_items)}건",
        f"- 번역 검증 보류: {len(translation_holds)}건 (새 발표 없음 아님; 발송 성공키 미갱신)",
        f"- 중복 기사 통합 후 사건 기준선: {len(deduped)}건",
        f"- 중복 제거 방식: 동일 원문 URL·제목/출처 통합 + 동일 사건 의미 클러스터 + 사건키 v3",
        f"- FAU·OCS·OPEN NPO 감시 버전: {STRUCTURAL_OPTICS_VERSION} (2025 OCP·2026년 7월 OPEN NPO 기존사건 기준선)",
        f"- 루멘텀 생산능력·자금분담 감시 버전: {LITE_SUPPLY_VERSION}",
        f"- 3M·광섬유·대한광통신 감시 버전: {pending.get('new_optical_infra_watch_version')}",
        f"- 신규 3축 원천조회 정상 여부: {new_infra_source_ok}",
        f"- 신규 3축 기사 후보: {new_infra_event_candidates}",
        f"- 대한광통신 9월 실제 출하 기사 원문: {taihan_direct_status}",
        f"- SC26 (11/15~20 시카고) 감시: 엔비디아 Rubin HPC·Lambda CPO 실가동 / AMD MI430X·Venice-X·Lux / KISTI 한강·TOP500",
        f"- SC26 원천별 성공: { {name: f'{query_health.get(name,{}).get('successful',0)}/{query_health.get(name,{}).get('attempted',0)}' for name in SC26_COMPANIES} }",
        f"- FUNDA CPO 검색 색인: {'검색 연결 정상·원문 직접 열람 아님' if funda_index_ok else '검색 접근 실패·원문 미확인(타 원천 유지)'}",
        "- COUPE W2W 수율·진공 본딩 장비 샘플/선정·Insertion 2 검사 업체·2027~2028 출하 일정은 별도 선행경보",
        f"- 메타 광모듈·공급사 공식자료 감시: {'정상' if meta_source_healthy else '보류·해당 감시축 기준선 미갱신'}",
        f"- 메타 감시 버전: {pending.get('meta_optical_watch_version')}",
        f"- 크레도 광학·NPO 감시: {'정상' if credo_source_healthy else '보류·원천조회 실패 / 기준선 승격 금지'}",
        f"- 크레도 감시 버전: {pending.get('credo_optics_watch_version')}",
        "- 크레도 2027 광학 매출 목표 6억 달러 초과와 2028 NPO 상용화는 확정 매출이 아님",
        f"- AAOI 대만 전력 감시: {'정상' if power_source_healthy else '보류·해당 감시축 기준선 미갱신'}",
        f"- 이전 오탐 정정: {'전송 대기' if correction_due else '기존 송출 확인·중복 발송 금지'}",
        f"- AAOI 대만 전력 최근 정상조회: {pending.get('aaoi_taiwan_power_last_healthy_kst') or '확인되지 않음'}",
        f"- NVIDIA OOI·DWDM 전용 조회: {'정상' if ooi_source_healthy else '검색 실패·별도 기준선 유지'}",
        f"- OOI 시제품: 2026-10-13 SEMICON West · DWDM 8×32=256Gb/s: 기존 OFC 연구 · Feynman OOI 탑재: 미확정",
        f"- 소스 오류: {len(errors)}건",
        f"- 원천 조회: {sum(v['successful'] for v in query_health.values())}/"
        f"{sum(v['attempted'] for v in query_health.values())}건 성공 · "
        f"원시 기사 {sum(v['raw_articles'] for v in query_health.values())}건",
    ]
    if errors:
        status_lines.extend(["", "## 소스 오류"] + [f"- {e}" for e in errors])
    STATUS_PATH.write_text("\n".join(status_lines).strip() + "\n", encoding="utf-8")
    # Publish pending state only after report construction succeeds. A render
    # failure must not let the workflow's always() step consume unsent events.
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"initialized_before={initialized}")
    print(f"relevant={len(deduped)} new={len(new_items)} alert={len(alert_items)} errors={len(errors)}")


if __name__ == "__main__":
    main()
