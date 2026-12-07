"""One-time verified recovery of important Nov 2026 HBM-adjacent events.
This is an extension of the existing Rubin HBM Actions -> Python -> Telegram path.
It never sends directly. hbm_delivery.py exclusively acknowledges and commits state.
"""
from __future__ import annotations

import copy
import html
import json
import pathlib
import re
import subprocess
import urllib.request
from datetime import datetime, date, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parents[1]
PENDING = ROOT / "out/rubin_hbm_pending_state.json"
BASELINE = ROOT / "out/hbm_before_rubin.json"
ALERT = ROOT / "out/rubin_hbm_alert.md"
AUDIT = ROOT / "out/hbm_material_event_coverage.json"
BREAK = "<<<TELEGRAM_MESSAGE_BREAK>>>"
VERSION = 1
MAX_AGE_DAYS = 14

STARMIND_PLATFORM_KEY = "20261201_nvidia_spacex_kyber_galaxy_72gpu_36cpu"
STARMIND_DEMAND_KEY = "20261203_starmind_memory_demand_conditional_scenario"
STARMIND_BOARD_KEY = "20261202_kyber_galaxy_reported_socamm16_ssd4_per_board"
STARMIND_CHOSUN_PRINT_URL = "https://www.chosun.com/economy/tech_it/2026/12/04/HFNNB4GU4NEJLGZPNOYMCLITQ4/"
STARMIND_BOARD_UDN_URL = "https://udn.com/news/story/7251/9916409"
STARMIND_BOARD_IEK_URL = "https://ieknet.iek.org.tw/ieknews/news_open.aspx?nsl_id=575cec42edd54e0eaac14d81b7310571"
STARMIND_BOARD_KR_URL = "https://www.economytribune.co.kr/news/articleView.html?idxno=3904583"
STARMIND_FCC_URL = "https://docs.fcc.gov/public/attachments/DA-26-1273A1.pdf"
STARMIND_NVIDIA_URL = "https://nvidianews.nvidia.com/news/nvidia-launches-vera-rubin-nvl72-space-computing-platform-in-partnership-with-spacex"
STARMIND_NVIDIA_IR_URL = "https://investor.nvidia.com/news/press-release-details/2026/NVIDIA-Launches-Vera-Rubin-NVL72-Space-Computing-Platform-in-Partnership-With-SpaceX/default.aspx"
STARMIND_NVIDIA_BLOG_URL = "https://developer.nvidia.com/blog/nvidia-space-computing-platform-expands-computing-in-orbit-and-accelerates-geospatial-agents"
STARMIND_CHOSUN_URL = "https://www.chosun.com/economy/tech_it/2026/12/03/3LOYNJR3WVHOLEXH2IUABK3FLA/"
STARMIND_CHOSUN_EN_URL = "https://www.chosun.com/english/industry-en/2026/12/03/OK3PSXPDX5AFRMA7AWVN4WE45A/"
STARMIND_IM_URL = "https://www.openreport.kr/openReportDisk/issue/2026/11/05/d44a50ea74744258ea9a671e1cf315734ceb7574.pdf#page=46"
STARMIND_GROUND_URL = "https://docs.nvidia.com/reference-architectures/vera-rubin-nvl72-ai-factory/system-hardware"
STARMIND_PLATFORM_TERMS = (
    ("kyber galaxy",), ("spacex",), ("starmind",), ("vera rubin nvl72",),
    ("72 nvidia rubin gpus", "72 rubin gpus"),
    ("36 nvidia vera cpus", "36 vera cpus"),
    ("radiation",), ("radiative", "radiator"), ("space-qualified", "space qualified"),
)

HUAWEI_PROGRAM_URL = "https://submissions.mirasmart.com/ISSCC2027/PDF/ISSCC2027AdvanceProgram.pdf"
HUAWEI_CHBM_KEY = "20261126_isscc2027_huawei_custom_hbm_4096dq"
HUAWEI_PROGRAM_TERMS = (
    ("64-channel", "64 channel"), ("4096-dq", "4096 dq", "4,096 dq"),
    ("custom hbm",), ("memory controllers", "memory controller"),
    ("5-layer", "five-layer"), ("wafer-on-wafer", "wafer-to-wafer"),
    ("hybrid bonding",), ("huawei technologies",), ("22.6",),
)

# Fixed independently traceable facts, not automatic promotions to issuer contracts.
# Fall-back copies/reprints carry their original lineage rather than pretending to
# be independent corroboration.
REPORTS = (
    {
        "key": "20261206_skhynix_24gb_lpddr5x_2027_production_plan",
        "date": "2026-12-06",
        "group": "cycle",
        "label": "SK하이닉스 24GB 모바일 D램 2027년 생산계획 제외 — 가격 상승에 따른 수요 훼손",
        "short_title": "SK하이닉스 24GB 모바일 D램 생산계획 제외",
        "evidence_groups": (
            ("최초 보도", (
                ("전자신문 12/6 최초 보도", "https://www.etnews.com/20261206000097",
                 (("24GB",), ("LPDDR5X",), ("내년",), ("생산",), ("12~16GB", "12∼16GB", "12-16GB")), "업계 취재"),
                ("매일경제 12/6 영문 보도", "https://www.mk.co.kr/en/business/12227327",
                 (("24GB",), ("LPDDR5X",), ("next year",), ("12GB to 16GB", "12GB–16GB")), "업계 취재"),
            )),
            ("별도 보도", (
                ("연합인포맥스 12/7", "https://news.einfomax.co.kr/news/articleView.html?idxno=4448303",
                 (("24",), ("LPDDR5X",), ("내년",), ("생산",), ("12~16GB", "12∼16GB", "12-16GB")), "별도 업계 보도"),
            )),
            ("모바일 수급", (
                ("TrendForce 12/3", "https://www.trendforce.com/research/download/RP261203JA",
                 (("LPDDR4X",), ("CXMT",), ("SK hynix",), ("inventory",), ("2027",)), "시장조사업체 전망"),
            )),
            ("서버 제품 공식 양산", (
                ("SK하이닉스 공식 4/20", "https://news.skhynix.co.kr/mass-production-socamm2-192gb/",
                 (("192GB",), ("SOCAMM2",), ("LPDDR5X",), ("양산",)), "회사 공식 제품 발표"),
            )),
        ),
        "verified_kind": "reported_production_plan_and_independent_market_research_with_official_server_product_baseline",
        "verified_source_caption": "생산계획 보도·모바일 수급·공식 서버 양산 근거",
        "facts": (
            "12/6 최초 보도·12/7 후속: SK하이닉스가 2027년 24GB LPDDR5X 모바일 패키지를 생산계획에서 제외; 고객 요청 시 대응 가능, 영구 단종 아님.",
            "고객사가 12~16GB를 선호: 24GB→16GB는 대당 용량 -33.3%, 24GB→12GB는 -50.0%(동일 기기 대수의 산술 비교, 시장 전체 평균 아님).",
            "TrendForce 12/3: SK하이닉스·CXMT의 구형 LPDDR4X 재고 증가, 2027년 LPDDR4X·NAND 가격 하락 조기화 가능성; 재고 실제 금액 미공개.",
            "반대 근거: TrendForce 12/4는 북미 CSP의 서버용 DDR5 추가 주문과 낮은 전반적 공급사 재고를 확인. SK하이닉스는 4/20 192GB SOCAMM2 양산 공식 발표; 모바일 생산능력의 실제 전환량은 미공개.",
            "투자 영향: 가격 급등→고객 탑재량·생산량 조절→수요 감소라는 부정적 피드백의 신규 경고. 단기 전사 이익 급감이나 HBM 수요 붕괴로 단정 금지.",
        ),
        "caution": "24GB 생산계획은 복수 업계 보도 단계(회사 공식 중단 공시 미확인). Rubin Ultra HBM4E 적층·SOCAMM 사양 하향 및 SRAM 추론 구조는 기존 검토·발표의 재인용으로 별도 신규 알림하지 않음. 최종 사양·계약가격·서버 주문·LTA 재협상·실제 출하 및 재고 변화 확인 시 후속 판단.",
        "context_links": (
            ("TrendForce 12/4 서버 D램 수급", "https://www.trendforce.com/research/download/RP261204YG"),
            ("SK하이닉스 2023년 24GB 양산 공식 발표", "https://news.skhynix.com/en/sk-hynix-starts-mass-production-of-24gb-lpddr5x-dram/"),
        ),
    },
    {
        "key": "20261112_samsungsem_glass_onepass_loi",
        "date": "2026-11-12",
        "group": "glass",
        "label": "삼성전기 평택 유리기판 원패스 라인 구매의향서",
        "sources": (
            ("전자신문 원보도", "https://www.etnews.com/20261112000021?m=1", "원보도"),
            ("전자신문 원보도", "https://www.etnews.com/20261112000021", "동일 원보도"),
        ),
        "need": (("삼성전기",), ("유리기판",), ("LOI", "구매의향서"),
                 ("LPKF",), ("태성",), ("싸이맥스",), ("에스디옵틱스",),
                 ("이노메트리",), ("테크밸리",), ("HB테크놀러지",)),
        "facts": (
            "2026년 10월 장비사 선정·구매의향서 전달을 보도, 2027년 하반기 장비 반입·평택 설치 목표.",
            "7곳: LPKF(유리관통전극 레이저), 태성(식각), 싸이맥스(이송), 에스디옵틱스(광학), 이노메트리·테크밸리(엑스레이·3차원 검사), HB테크놀러지(검사).",
            "2028년 양산 목표와 글로벌 고객 평가 단계는 별개; 브로드컴은 보도상 후보.",
        ),
        "caution": "LOI는 확정 구매계약·발주금액·장비 반입·양산매출이 아니며 장비사 공식 확인은 비공개.",
    },
    {
        "key": "20261112_skhynix_hbm4_reported_yield_over70",
        "date": "2026-11-12",
        "group": "hbm",
        "label": "SK하이닉스 HBM4 수율 70% 초과",
        "sources": (
            ("조선비즈 원보도", "https://biz.chosun.com/it-science/ict/2026/11/12/E5T4MINR45CA7LR5ID7H7VRQBA/?outputType=amp", "원보도"),
            ("DIGITIMES의 조선비즈 재인용", "https://www.digitimes.com/topic/semiconductors/memory_chips/", "재인용"),
        ),
        "need": (("SK하이닉스", "SK Hynix"), ("HBM4",), ("수율", "yield"), ("70%", "70 percent")),
        "facts": ("수율이 70%를 넘었다는 11월 12일 업계 소식통 보도.",),
        "caution": "SK하이닉스 공식 수율 공개 없음; 전공정·적층·패키징·최종 양품 수율의 분모 미확인, 2개 독립 출처로 과대평가 금지.",
    },
    {
        "key": "20261112_samsung_onyang_hbm_202806_acceleration",
        "date": "2026-11-12",
        "group": "hbm",
        "label": "삼성 온양 HBM 5라인 2028년 6월 조기 가동 목표",
        "sources": (
            ("머니투데이 원보도", "https://www.mt.co.kr/index.php/industry/2026/11/12/2026111211085487358", "원보도"),
            ("아이뉴스24 별도 보도", "https://inews24.com/view/2025485", "별도 보도"),
        ),
        "need": (("온양",), ("HBM",), ("2028",), ("6월",), ("46조",)),
        "facts": (
            "온양 HBM 패키징 5라인 가동 목표: 기존 2029년 → 2028년 6월로 조기화 보도.",
            "온양 관련 46조원 순차 투자 보도(건설 6조원·장비 40조원); 삼성 충청권 전체 투자계획과 중복 합산 금지.",
        ),
        "caution": "착공·설비투자와 고객 검증·최초 가동·양품 출하·매출 인식은 서로 다른 단계.",
    },
    {
        "key": "20261113_samsung_8inch_reported_2029_umc",
        "date": "2026-11-13",
        "group": "hbm",
        "label": "삼성 8인치 파운드리 철수 목표 2029년·UMC 일부 외주화",
        "sources": (
            ("DIGITIMES 원보도(DealSite 인용)", "https://www.digitimes.com/news/a20261112VL214.html", "DealSite→DIGITIMES 재인용"),
            ("한국신용신문 재인용", "https://www.creditnews.kr/news/articleView.html?idxno=32565", "재인용"),
        ),
        "need": (("삼성", "Samsung"), ("8인치", "8-inch"), ("2029",), ("UMC", "United Microelectronics")),
        "facts": ("2029년 말 철수 목표 보도는 기존 2030년 전망보다 1년 앞섰으며 일부 물량 UMC 외주화 보도.",),
        "caution": "업계·재인용 보도 단계. 삼성·UMC 공식 최종 철수 결정·외주 계약 물량·금액 미확인; HBM4와 별개의 8인치 성숙공정.",
    },
    {
        "key": "20261112_intel_kai_23_company_alliance",
        "date": "2026-11-12",
        "group": "intel",
        "label": "인텔 K-AI 풀스택 연합 초기 23개 참여사",
        "sources": (
            ("전자신문 원보도", "https://www.etnews.com/20261112000262", "원보도"),
            ("연합뉴스 별도 보도", "https://www.yna.co.kr/view/AKR20261112076500017", "별도 보도"),
        ),
        "need": (("인텔", "Intel"), ("K-AI",), ("23",), ("얼라이언스", "Alliance")),
        "facts": (
            "2026년 11월 12일 발표; 인텔 포함 초기 참여사 23곳 보도, 리벨리온·딥엑스·업스테이지·메가존클라우드 등 참여.",
            "목적: 국산 서버 기반 AI 칩·모델·소프트웨어·클라우드 연계와 소버린·피지컬 AI 협력.",
        ),
        "caution": "연합 참여는 인텔 GPU 구매계약·국산 NPU 대량 발주나 양산매출 확정이 아님.",
    },
    {
        "key": "20261112_intel_hbmfree_lpddr_inference_proposal",
        "date": "2026-11-12",
        "group": "intel",
        "label": "인텔 HBM 대신 저전력 D램 활용하는 추론 GPU 전략",
        "sources": (
            ("뉴스핌 원보도", "https://ir.newspim.com/news/view/20261112000679", "원보도"),
            ("DIGITIMES 보도", "https://www.digitimes.com/topic/semiconductors/memory_chips/", "별도 보도"),
        ),
        "need": (("인텔", "Intel"), ("HBM",), ("LPDDR", "저전력"), ("추론", "inference")),
        "facts": ("HBM을 탑재하지 않고 저전력 D램을 쓰는 일부 추론용 GPU 전략·국내 맞춤형 설계 및 파운드리 협력 제안.",),
        "caution": "제품군·워크로드별 대안. 모든 AI GPU에서 HBM이 사라지거나 전체 HBM 비트 수요가 줄었다는 확정 신호 아님.",
    },
    {
        "key": "20261112_intel_skhynix_shared_memory_collaboration",
        "date": "2026-11-12",
        "group": "intel",
        "label": "인텔·SK하이닉스 AI 공유 메모리 구조 협력",
        "sources": (
            ("조선비즈 현장 보도", "https://biz.chosun.com/en/en-it/2026/11/12/R2O5YIDCWNESZNXXKMOITVFQIU/", "원보도"),
            ("DIGITIMES 보도", "https://www.digitimes.com/topic/semiconductors/memory_chips/", "별도 보도"),
        ),
        "need": (("Intel", "인텔"), ("SK hynix", "SK하이닉스"), ("memory", "메모리"), ("shared", "share", "공유", "rack", "pool")),
        "facts": ("여러 AI 서버가 대용량 메모리를 공유하는 '메모리 랙' 등 메모리 중심 구조 협력 방향 보도.",),
        "caution": "CXL 실증·호환성·실제 고객 채택·정식 제품 공급계약·매출액은 개별 확인 필요.",
    },
    {
        "key": "20261112_semianalysis_post_jensen_supply_non_nvidia_2028_gt70",
        "date": "2026-11-12",
        "group": "allocation",
        "label": "SemiAnalysis: 젠슨 사임 이후 HBM4 공급 우선순위·2028년 비엔비디아 비중 전망",
        "sources": (
            ("SemiAnalysis 11월 12일 원문",
             "https://newsletter.semianalysis.com/p/nvidia-and-the-world-without-jensen", "원문·리서치 추정"),
            ("원문 인용 해설: P Equity Research",
             "https://pequityresearch.substack.com/p/nvidias-future-my-question-marks", "원문 재인용·독립 전망 아님"),
        ),
        "need": (("Nvidia", "엔비디아"), ("SK Hynix", "SK하이닉스"),
                 ("2028",), ("70%", "70 percent"), ("HBM4",)),
        "facts": (
            "확정 사실: NVIDIA는 11월 12일 젠슨 황 사임·콜레트 크레스 임시 CEO 선임 발표(기존 NVIDIA 임원변화 감시에서 별도 관리).",
            "SemiAnalysis 전망: 젠슨 퇴임 뒤 메모리 공급사의 NVIDIA 우선 배정 약화, 2028년 비엔비디아 AI 칩 고객이 전체 공급능력의 70% 초과를 확보할 가능성.",
            "중요한 분모: 원문은 'total capacity'라고 표현하며 이를 전 세계 HBM4 생산능력 중 70% 확정 배정으로 볼 근거는 없습니다.",
            "2027년 SK하이닉스 HBM4 1Gb당 계약가격 추정: NVIDIA 3.0달러/Gb~3.3달러/Gb, AMD·Broadcom·Amazon·Google 3.7달러/Gb~4.1달러/Gb.",
        ),
        "caution": "모두 SemiAnalysis 추정·전망으로 계약확정·고객별 구매물량·SK하이닉스 공시 평균판매단가 아님; 공급사 확정 주문·고객별 생산능력·양산 출하 변화는 공식 자료로 별도 판정.",
    },
    {
        "key": "20261116_skhynix_2026q3_geo_customer_concentration",
        "date": "2026-11-16",
        "group": "financial",
        "label": "SK하이닉스 2026년 1~9월 미국·중국 매출과 익명 고객 집중도",
        "sources": (
            ("한국경제 분기보고서 인용 분석", "https://www.hankyung.com/article/2026111603647", "공시 인용 언론 보도"),
            ("이투데이 지역·고객 매출 보도", "https://www.etoday.co.kr/news/view/2648918", "별도 보도"),
            ("연합뉴스 원보도", "https://www.yna.co.kr/view/AKR20261116152900003", "별도 보도"),
        ),
        "need": (
            ("SK하이닉스", "SK hynix"),
            ("236조5105", "236조5천105", "236조 5,105", "236조5,105"),
            ("147조7392", "147조7천392", "147조7,392", "147조 7,392"),
            ("62.5%",),
            ("34조9778", "34조9천778", "34조9,778", "34조 9,778"),
            ("23조8509", "23조8천509", "23조8,509", "23조 8,509"),
            ("56조1378", "56조1천378", "56조1,378", "56조 1,378"),
        ),
        "facts": (
            "2026년 1~9월 연결 매출 236조5,105억원(전년 같은 기간 64조3,200억원 대비 +267.7%).",
            "미국 매출 45조1,802억원→147조7,392억원(+102조5,590억원, +227.0%).",
            "미국 매출 비중은 전년 약 70.2%→62.5%(-7.8%p). 미국 매출액 급증과 비중 하락을 구분.",
            "중국 매출 11조7,489억원→56조1,378억원(+377.8%), 올해 1~9월 전체의 23.7%.",
            "공시상 익명 최대 고객 '가': 17조3,551억원→34조9,778억원(+101.5%), 전체의 14.8%; 엔비디아는 언론·업계 추정으로만 표기.",
            "공시상 익명 주요 고객 '나': 23조8,509억원(10.1%), 고객 실명 미공개. 두 고객 합계 58조8,287억원(24.9%).",
            "제품 구성 해석: 미국은 HBM·서버 D램, 중국은 LPDDR·낸드 수요 중심이라는 언론 보도이며 지역별 제품별 확정 매출은 미공개.",
        ),
        "caution": "지역별 외부매출을 엔비디아향 확정 매출로 환산 금지. 2029년까지 '완판' 컨퍼런스콜 발언과 14개 고객이 체결한 2027~2028 전체 생산능력 50% 초과 장기공급계약은 별도 단계. 공시 접수 20261116001715 원본 웹뷰어 직접 열람 제한으로 언론 인용 수치를 대조.",
    },
    {
        # SEC filed 6-K 2026-11-16: https://www.sec.gov/Archives/edgar/data/2120882/000119312526461909/d166755d6k.htm
        "key": "20261116_skhynix_2026q3_capex_rnd_cumulative",
        "date": "2026-11-16",
        "group": "financial",
        "label": "SK하이닉스 누적 설비투자 31조·연구개발비 10조 돌파",
        "sources": (
            ("이투데이 분기보고서 자산취득·연구개발비", "https://www.etoday.co.kr/news/view/2648882", "공시 인용 언론 보도"),
            ("연합뉴스 설비투자·연구개발비", "https://www.yna.co.kr/amp/view/AKR20261116160500003", "별도 보도"),
            ("전자신문 설비투자·연구개발비", "https://www.etnews.com/20261116000525", "별도 보도"),
        ),
        "need": (
            ("SK하이닉스", "SK hynix"),
            ("10조948", "10조 948", "10조9백48"),
            ("31조2163", "31조2160", "31조2천160", "31조 2163", "31조2,160"),
            ("설비투자", "시설투자"),
        ),
        "facts": (
            "2026년 1~9월 유형자산 취득 31조2,163억200만원(미국 SEC 제출 6-K 재무제표 주석: 31,216,302백만원), 전년 연간 30조1,728억원을 초과. 같은 보고서 투자현황표는 31,216십억원(31조2,160억원)으로 표시해 금액 차이는 단위·정밀도 차이.",
            "1~9월 연구개발비 10조948억원, 전년 같은 기간 4조6,473억원 대비 +117.2%, 2025년 연간 6조7,325억원 대비 +49.9%.",
            "2026년 3분기에만 설비투자 약 13조6,213억원, 연구개발비 4조520억원; 1~9월 매출 대비 연구개발비 비중 4.3%.",
            "청주 M15X HBM4 생산능력 확대, 용인 신규 공장 투자 진행 중. 장비 반입·시험생산·고객 승인·양산 출하·매출 인식은 별도 확인.",
        ),
        "caution": "설비투자 집행은 HBM4 신규수주·가동률·잉여현금흐름 증가의 확정 증거가 아닙니다. 미 SEC 제출 6-K의 투자현황표(십억원 단위)와 유형자산 주석(백만원 단위) 표시 차이 약 3억원으로 확인; DART 국문 원문 직접 열람은 제한됨.",
    },
    {
        "key": "20261116_kiwoom_2028_conventional_memory_hbm_divergence",
        "date": "2026-11-16",
        "group": "cycle",
        "label": "키움증권: 2027년 범용 DRAM·NAND 공급과잉과 2028년 HBM 성장의 반대 방향",
        "sources": (
            ("키움증권 전망 11월 16일 재정리", "https://theddari.com/trends/telegram/3692986659/13638", "키움 자료 인용 2차 요약·원본 PDF 직접 검증 아님"),
            ("키움 보고서 해설", "https://arod2750.cafe24.com/doc/blog-naver-blog-dc56bd13aed5d90e-aae184a1dc2e", "리서치 내용 별도 정리·원본 직접 검증 아님"),
        ),
        "need": (
            ("키움증권",), ("2028",), ("DRAM", "D램", "디램"),
            ("NAND", "낸드"), ("-54%", "−54%"), ("-47%", "−47%"),
            ("HBM",), ("81조",), ("450조",),
        ),
        "facts": (
            "2026년 11월 16일 키움증권 박유악 반도체 산업 전망: NAND는 2027년 상반기, 범용 DRAM은 2027년 하반기 공급과잉 진입을 예상. 발표된 실제 수급 전환이나 확정 계약가격이 아닌 증권사 모델.",
            "DRAM 공급과잉률 모델: 2026년 -2.8%→2027년 -0.5%→2028년 +4.9%; 가격 연간 전망 +250%→+17%→-54%(2028년 전년 대비).",
            "NAND 공급과잉률 모델: 2026년 -5.8%→2027년 -4.1%→2028년 +8.4%; 가격 연간 전망 +289%→-3%→-47%(2028년 전년 대비).",
            "HBM 전체 시장 규모는 2026년 81조원(+55%)→2027년 234조원(+188%)→2028년 450조원(+92%)으로 확대 예상. 삼성전자·SK하이닉스·Micron 합산 확정 매출과는 다른 시장 추정치.",
            "원문 캡처상 CXMT의 2028년 HBM 매출은 10조~20조원 수준 예상으로, 시장점유율 10~20% 또는 확정 수주라는 뜻이 아님.",
            "반대 전망: SK하이닉스 2026년 10월 28일 공식 발표는 2027~2028년 총 생산능력 50% 초과의 14개 고객 장기계약과 2030년까지 공급 부족 전망을 제시. 기존 Goldman Sachs 2028년 공급부족 전망과도 방향이 상충.",
            "선행 확인: 스마트폰·PC 고객 메모리 재고와 탑재량, DRAM/NAND 계약가·현물가, CXMT·YMTC 웨이퍼 실제 가동량·수율, HBM4 고객 승인·실제 출하·장기계약 가격·빅테크 설비투자. 가격 전망 자체로 확정 공급과잉 경보 발송 금지.",
        ),
        "caution": "키움 공식 보고서 게시 https://bbn.kiwoom.com/rfCI5748 는 확인했으나 원본 PDF 전문 직접 확인은 제한됨. 수치는 사용자 캡처·2차 정리 근거의 증권사 예상으로만 발송. 첨부글의 HBM 출하비트 15%→가격 -2%, 20%→가격 -10%는 글쓴이의 별도 민감도 가정이며 키움 확정 전망 아님. 동일 기사 재게시·과거 전망을 실제 공급과잉 발생으로 재알림하지 않음.",
    },
    {
        "key": "20261118_trendforce_roadshow_hbm4_per_gb_price",
        "date": "2026-11-18",
        "group": "roadshow",
        "label": "TrendForce 로드쇼: HBM4 제품별 Gb당 가격과 HBM4E 초기 제시가",
        "short_title": "HBM4·HBM4E 가격 전망",
        "brief_facts": (
            "HBM4 가격: 2026년 2.05달러/Gb 이상 → 2027년 3~5.5달러/Gb 전망. HBM4E는 5달러/Gb 초과 초기 제시·논의 단계.",
            "2026년 2.05달러 최소치 대비 HBM4 상승폭 +46~168%; 실제 기준가격이 더 높으면 상승률 축소. 전체 가격대가 100% 이상 상승한다는 뜻 아님.",
            "전체 HBM 혼합 평균판매단가: 2026년 1.67달러/Gb → 2027년 3.70달러/Gb(+121.6%, 현장 기사 +122%). 9/29 TrendForce 공식 +121% 전망과 동일한 방향이며 HBM4 개별 가격과 분모가 다름.",
            "확인 지표: 고객별 계약 갱신·가격·용량, 8단/12단 비중, 고객 검증·실제 양산 출하. 보도 당일 참고 환율은 11/18 서울외국환중개 15:30 기준 1달러=1,333.00원.",
        ),
        "brief_caution": "가격은 전망·초기 제시가로 확정 납품가격, HBM4E 고객 승인, 2027년 실현 매출이 아님. 행사 유료 발표자료 전문 미확보.",
        "sources": (
            ("조선비즈 로드쇼 현장 취재", "https://biz.chosun.com/it-science/ict/2026/11/18/62CPYNPGWNG4BIG5N2WUWKGKJE/", "현장 취재 원보도·TrendForce 발표 인용"),
            ("ZDNet Korea 로드쇼 취재", "https://zdnet.co.kr/view/?no=20261118120439", "별도 현장 취재·TrendForce 발표 인용"),
            ("IT之家 ZDNet 재인용", "https://www.ithome.com/1/028/814.htm", "ZDNet 재인용·독립 2차 근거 아님"),
        ),
        "need": (
            ("HBM4",), ("HBM4E",), ("2.05",),
            ("3~5.5", "3∼5.5", "3-5.5", "3–5.5", "3至5.5", "3 to 5.5"),
            ("5달러", "5달러", "5 美元", "5 dollars", "5달러"),
        ),
        "facts": (
            "2026년 11월 18일 TrendForce 서울 로드쇼 전망: HBM4 Gb당 2026년 2.05달러(약 2,733원) 이상→2027년 3~5.5달러(약 3,999~7,332원), HBM4E는 5달러(약 6,665원) 초과의 초기 제시·논의 단계; 회사별 확정 납품가격 아님.",
            "동일 2.05달러(약 2,733원) 기준 단순 계산으로 2027년 HBM4 3~5.5달러(약 3,999~7,332원)는 +46~168%이고, 2026년 2.05달러(약 2,733원) '이상'인 실제 기준가격에서는 상승률이 더 낮을 수 있음. 따라서 전체 가격대가 100% 이상 상승한다고 단정 금지.",
            "TrendForce 9월 29일 별도 공식 전망: 2027년 전체 HBM 혼합 평균판매단가 +121%; 11월 로드쇼 현장에서는 기가비트당 2026년 1.67달러(약 2,226원)→2027년 3.70달러(약 4,932원), 계산상 +121.6%(기사 반올림 +122%) 제시. HBM4 개별 제품가격과 전체 HBM 혼합 평균판매단가는 분모가 다름.",
            "가격 설정의 선행지표: HBM4 계약 갱신·고객별 가격/용량·8단과 12단 비중·고객 검증·실제 양산 출하를 확인; 기존 TrendForce +121% 전망의 소수점 반올림을 독립 신규 상향으로 중복 송출 금지.",
            "원화는 2026년 11월 18일 서울외국환중개 15:30 기준 1달러=1,333.00원으로 환산한 발표 당일 참고액이며 실행 시점 환율이나 공식 계약가격이 아님.",
        ),
        "caution": "회사 확정 가격·HBM4E 정식 고객 인증·실제 2027년 매출 아님. TrendForce 공식 행사 소개(https://seminar.trendforce.com/Roadshow/Korea2026-11/US/index/)와 9/29 공식 보고서(https://www.trendforce.com/presscenter/news/20260929-13255.html)에서 방향은 확인되지만, 11/18 행사 유료 발표자료 전체 표는 직접 확보하지 못함.",
    },
    {
        "key": "20261118_trendforce_roadshow_dram_quarter_price_path",
        "date": "2026-11-18",
        "group": "roadshow",
        "label": "TrendForce: 2027년 범용 DRAM 분기별 가격 증가율·NAND 2분기 하락 시나리오",
        "short_title": "DRAM 분기별 가격·NAND 하락 전환",
        "brief_facts": (
            "범용 DRAM 평균판매단가 전분기비: 2026년 4분기 +10~15% → 2027년 1분기 +5~10% → 2분기 +3~8% → 3·4분기 각각 +0~5%. 상승률 둔화이지 가격 하락 확정이 아님.",
            "전체 NAND 계약가 하락 시작 예상은 기존 2027년 하반기(3분기) → 2027년 2분기. 11월 17일 TrendForce 선행 자료로 이미 감지한 전망이며 실현 가격 하락·계약 취소·새로운 독립 상향/하향이 아님.",
            "배경: AI 서버·HBM 증산으로 범용 DRAM 웨이퍼가 부족한 반면, NAND는 YMTC 공정 전환·중국 증설·소비자 수요 약세 가능성.",
            "확인 지표: 분기별 DRAM/NAND 계약가, DDR4/DDR5 현물가, YMTC 실제 비트 생산, 중국·북미 기업용 SSD 주문·재고. 현물가·계약가·고객별 SSD 가격은 별개.",
        ),
        "brief_caution": "2027년 예상 경로이지 확정 거래·매출 아님; 11월 17일 선행 NAND 신호는 중복 전송 금지.",
        "sources": (
            ("ZDNet Korea 서울 로드쇼 취재", "https://zdnet.co.kr/view/?no=20261118120439", "현장 취재 원보도"),
            ("IT之家 ZDNet 인용 비교", "https://www.ithome.com/1/028/814.htm", "원기사 재인용·독립 출처 아님"),
            ("동일 기사 원문 인용 메모", "https://theddari.com/trends/telegram/3692986659/13726", "ZDNet 원기사 요약·독립 출처 아님"),
        ),
        "need": (
            ("DRAM", "D램", "디램", "通用 DRAM"), ("NAND", "낸드", "闪存"),
            ("10~15", "10-15", "10～15", "10–15"),
            ("5~10", "5-10", "5～10", "5–10"),
            ("3~8", "3-8", "3～8", "3–8"),
            ("0~5", "0-5", "0～5", "0–5"),
            ("2분기", "第二季", "2027Q2", "Q2 2027", "Q2"),
        ),
        "facts": (
            "TrendForce 11월 18일 로드쇼 전망: 범용 DRAM 평균판매단가 전분기 대비 2026년 4분기 +10~15%, 2027년 1분기 +5~10%, 2분기 +3~8%, 3분기 +0~5%, 4분기 +0~5%; 전분기 대비 상승률 둔화이지 연간 가격 하락으로 확정한 것이 아님.",
            "전체 NAND 계약가격 하락 개시 2027년 2분기 전망은 기존 2027년 하반기 완화 전망보다 앞섰지만, 11월 17일 TrendForce 연구 요약에서 기존 감시가 이미 동일 분기 변경을 확인. 11월 18일 발언은 독립 신규 계약 취소·실제 가격 하락으로 중복 송출하지 않음.",
            "원인: AI 서버·HBM 생산을 위한 DRAM 웨이퍼 전환으로 범용 DRAM 공급 제약; NAND는 YMTC 공정 전환·중국 생산능력 확대와 소비자 수요 약세로 2027년 2분기 이후 압박 가능. 계약가·현물가·고객별 SSD 가격의 시점과 분모는 분리.",
            "선행 확인: TrendForce 분기별 계약가 수정·월별 DDR5/DDR4 현물가·YMTC 실제 비트 생산량·중국/북미 기업용 SSD 고객 주문과 재고. 전망과 실제 계약·검수·매출 인식을 혼동하지 않음.",
        ),
        "caution": "11월 17일 선행 NAND 2Q27 예고는 data/memory_spot_cycle_watch_state.json의 기존 확정 전송 사건과 중복되지 않도록 재발송 키를 만들지 않음. 이 항목의 신규 가치는 11/18 현장 DRAM 분기별 수치·발언 확인에 있음.",
    },
    {
        "key": "20261118_trendforce_roadshow_hbm_mix_customer_tsv",
        "date": "2026-11-18",
        "group": "roadshow",
        "label": "TrendForce: HBM4 비중·구글/NVIDIA 수요·삼성/SK TSV 생산능력 전망",
        "short_title": "HBM4 비중·고객·TSV 공급능력",
        "brief_facts": (
            "전체 HBM 출하 중 HBM4 비중 2026년 31%→2027년 51%(+20%p). 2027년 하반기 8단이 12단보다 주력이 될 가능성; 제품 구성에 따른 평균단가 상승과 개별 가격 인상은 구분.",
            "HBM 최종 수요처: 구글 TPU 등 2026년 22%→2027년 31%(+9%p), NVIDIA는 2027년 42%로 최대. 메모리 공급사의 고객별 확정 계약비중이 아님.",
            "HBM용 TSV 웨이퍼 처리능력(2026년 말→2027년 말): 삼성전자 월 18만→28만장(+10만, +55.6%), SK하이닉스 월 20만→26만장(+6만, +30%). 실제 양품 HBM 출하량 또는 전체 DRAM 웨이퍼 능력과 다름.",
            "HBM의 웨이퍼 자원 소모는 범용 DRAM의 약 3~4배, 메모리 3사의 HBM 웨이퍼 배분율 2026년 23%→2027년 약 30% 전망.",
            "2027년 전망: 추론 반도체 출하 +78%, 전체 AI 반도체 +54%, 클라우드 설비투자 +60%, 첨단 패키징 매출 +118%. 서로 다른 분모로 미확정 발주·양산·매출과 구분.",
        ),
        "brief_caution": "고객 비중·생산능력·수요 증가는 TrendForce 전망이며 회사의 실제 계약·완성품 출하·매출 확정이 아님.",
        "sources": (
            ("조선비즈 HBM 제품구성·고객·TSV 현장 보도", "https://biz.chosun.com/it-science/ict/2026/11/18/62CPYNPGWNG4BIG5N2WUWKGKJE/", "현장 취재 원보도"),
            ("조선비즈 동일 취재 영문판", "https://biz.chosun.com/en/en-it/2026/11/18/YCDJTCE5CVFFND7AW5NJRISJDA/", "같은 취재 영문 전재·독립 근거 아님"),
        ),
        "need": (
            ("HBM4",), ("31%",), ("51%",), ("22%",), ("42%",),
            ("18만", "180,000", "180000"), ("28만", "280,000", "280000"),
            ("20만", "200,000", "200000"), ("26만", "260,000", "260000"),
        ),
        "facts": (
            "TrendForce의 2026→2027년 전체 HBM 출하 구성 전망: 고가 HBM4 비중 31%→51%(+20%p); 2027년 하반기에는 8단 제품이 12단 제품보다 널리 사용될 가능성. 제품구성 변화로 HBM 혼합 평균판매단가가 높아지는 효과와 동일 제품의 가격 인상을 분리.",
            "HBM 최종 수요처 비중 전망: 구글 TPU용 등 2026년 22%→2027년 31%(+9%p), NVIDIA는 2027년 42%로 최대 수요처 유지. 제품별 단가·메모리 물량·반도체 공급사별 확정 계약비중과 다름.",
            "삼성전자 HBM용 TSV 웨이퍼 공정 생산능력 업계 전망: 2026년 말 월 18만장→2027년 말 월 28만장(+10만장, +55.6%); SK하이닉스 월 20만장→26만장(+6만장, +30.0%). 총 DRAM 웨이퍼 투입량·실제 양품 HBM 출하량과 구별.",
            "HBM 웨이퍼 자원 사용은 범용 DRAM의 약 3~4배라는 TrendForce 설명이며, 2026년 메모리 3사의 HBM 웨이퍼 배분율 약 23%→2027년 약 30%로 확대 예상. 웨이퍼 자원 소모 배수와 제품 완성품 출하량 배수를 혼동하지 않음.",
            "추론 반도체 출하 +78%, 전체 AI 반도체 출하 +54%, 클라우드 사업자 설비투자 +60%는 2027년 기관 전망이지 확정 주문·전력 접속·실제 매출이 아님. 첨단 패키징 매출 +118% 전망도 반도체 제조사 전체 매출과 별도.",
        ),
        "caution": "11월 18일 로드쇼 현장 인용으로 발표자료 수치·대상·전망이며 회사 2027년 계약·설비가동 확정 실적이 아님. 구글·NVIDIA는 HBM 최종 수요처 비중이고 메모리 제조사의 명시된 매출처별 비중이 아님.",
    },
    {
        "key": "20261118_trendforce_roadshow_2028_dram_supply_risk",
        "date": "2026-11-18",
        "group": "roadshow",
        "label": "TrendForce: 2028년 P5·용인·CXMT 증설과 데이터센터 지연 위험",
        "short_title": "2028년 증설·공급과잉 위험",
        "brief_facts": (
            "설비투자 시나리오: 삼성 P5 1·2단계 각각 월 웨이퍼 20만장 목표, SK하이닉스 용인 월 30만장 목표, CXMT 2028년 이후 월 10만~20만장 추가 증설 검토. 가동·출하 확정 아님.",
            "CXMT 2026년 월 3만장→2027년 월 3만6,000장 현장 수치는 과거 회사 전체 월 20만장 중반~30만장 이상 추정과 불일치. 공장·제품·분모 확인 전 전체 생산능력으로 단정 금지.",
            "미국 데이터센터의 허가·전력 접속·공사 지연은 2028년 이후 잠재 수요 위험이며 이미 취소된 주문·매출 감소 확정이 아님.",
            "확인 순서: P5·용인·중국 장비 반입→전원 인가→웨이퍼 투입→HBM/범용 DRAM 수율·출하, 서버 실수요·기업용 SSD 주문·재고, 2028년 분기 계약가 변화.",
        ),
        "brief_caution": "11/16 키움증권 공급과잉 전망과 별개 시나리오. P5 물량 중복 합산 금지, 장비 반입·고객 승인 이전 매출 확정 금지.",
        "sources": (
            ("ZDNet Korea 2028년 증설 시나리오 현장 보도", "https://zdnet.co.kr/view/?no=20261118120439", "현장 취재 원보도"),
            ("ZDNet 기사 동일 원문 정리", "https://theddari.com/trends/telegram/3692986659/13726", "원보도 요약·독립 증거 아님"),
        ),
        "need": (
            ("P5",), ("용인", "Yongin"), ("CXMT",), ("2028",),
            ("20만", "200,000", "200000"), ("30만", "300,000", "300000"),
            ("10만", "100,000", "100000"),
        ),
        "facts": (
            "2028년 이후 공급 위험은 투자·준비 단계의 시나리오: TrendForce 발표 인용 보도상 삼성전자 P5 1·2단계는 각각 월 웨이퍼 20만장 규모 목표, SK하이닉스 용인은 월 30만장 확보 목표, CXMT는 2028년 이후 월 10만~20만장 추가 증설을 검토. 모두 이번에 확정된 가동률·양품 출하가 아님.",
            "CXMT 2026년 월 3만장→2027년 3만6,000장이라는 현장 보도 숫자는, 2026년 9월 ZDNet 보도의 CXMT 회사 전체 웨이퍼 월 20만장 중반~연말 30만장 이상 업계 추정과 큰 차이가 남. 사업장·대상 제품·비율 분모가 확인되기 전 회사 전체 생산능력으로 확정 사용 금지.",
            "2028년 이후 미국 데이터센터 허가·전력 접속·공사 지연 가능성은 수요 리스크 가정으로, 이미 취소된 발주물량이나 매출 감소 확정 자료가 아님.",
            "실제 역전 확인 조건: P5/용인/중국 신공장 장비 반입·전원 인가·월 웨이퍼 투입·HBM/범용 DRAM 수율, 서버 실수요·기업용 SSD 주문과 재고, 2028년 분기별 DRAM/NAND 계약가 수정 추적.",
        ),
        "caution": "이전 키움증권 11월 16일 2028년 공급과잉 모델과는 근거·시나리오가 다른 TrendForce의 증설 일정 설명. P5 단계별 웨이퍼 목표가 중복·과대 합산되지 않도록 향후 설비 공시와 대조해야 하며 실제 가동·고객 승인 이전에는 확정 매출로 계산하지 않음.",
    },
    {
        "key": "20261119_munhwa_skhynix_20high_hybrid_bonder_report",
        "date": "2026-11-19",
        "max_age_days": 30,
        "group": "hybrid_equipment",
        "label": "문화일보 단독: SK하이닉스 20단 HBM 하이브리드 본더 투입 보도",
        "short_title": "20단 HBM 하이브리드 본더 투입 보도",
        "brief_facts": (
            "2026년 11월 19일 문화일보 단독 보도: SK하이닉스 20단 HBM용 하이브리드 본더 '투입'. 확인 단계는 언론 보도이며, SK하이닉스 공식 구매계약·설치·양산 확정과 구분.",
            "기존 대비: 2026년 2월 Applied Materials·Besi 키넥스 파일럿 평가 보도가 존재. 이번 건이 장비 신규 반입·증설인지, 기존 평가의 후속인지 원문·발주처로 확인 필요.",
            "다음 확인: 장비 제조사·대수·공급금액·실제 반입→설치·파일럿 가동→수율·신뢰성 검증→고객 승인→20단 HBM 양산·출하·매출.",
        ),
        "brief_caution": (
            "기사 제목만으로 공급사·대수·계약·양산을 확정하지 않음. "
            "원문 확보 실패 시 발송하지 않고 확인 대기. 20단 기술 개발과 양품 양산은 다른 단계."
        ),
        "sources": (
            ("문화일보 11월 19일 단독 기사", "https://munhwa.com/article/11632525",
             "단일 언론 원보도·독립 회사 확인 전"),
        ),
        "context_links": (
            ("SK하이닉스 공식 기술 설명", "https://news.skhynix.com/en/tech-note-series-ep2/"),
            ("2026년 2월 파일럿 보도", "https://www.greened.kr/news/articleViewAmp.html?idxno=337399"),
        ),
        "need": (
            ("SK하이닉스", "SK hynix"), ("20단", "20-layer", "20-high"),
            ("HBM",), ("하이브리드 본더", "하이브리드본더", "hybrid bonder"),
            ("투입", "도입", "반입", "평가", "설치"),
        ),
        "facts": (
            "2026년 11월 19일 문화일보 단독 제목상 SK하이닉스가 20단 HBM용 하이브리드 본더를 투입한다는 보도. 장비 투입·구매·설치의 정확한 단계는 기사 본문과 발주처 공식 근거로 추가 확인.",
            "기존 대비 2026년 2월 Applied Materials·Besi 장비 파일럿 평가 보도가 선행하므로 이번 건이 처음 도입된 장비인지, 추가 도입·평가 확대인지 확인 전 단정 금지.",
            "향후 독립 확인할 항목: 제조사·발주 상대방·설비 대수·계약금액·설치·성능검증·양품 수율·고객 승인·20단 HBM 양산 및 매출 시점.",
        ),
        "caution": (
            "단독 언론 보도이며 SK하이닉스의 장비 계약·납품·20단 HBM 양산 공식 확인 전. "
            "기존 MR-MUF 16단 생산과 20단 하이브리드 본딩 기술 검증을 혼동하지 않음."
        ),
    },
    {
        "key": "20261119_hbm_hybrid_bonder_supplier_names_correction",
        "date": "2026-11-19",
        "max_age_days": 30,
        "requires_prior_keys": ("20261119_munhwa_skhynix_20high_hybrid_bonder_report",),
        "group": "hybrid_equipment",
        "label": "정정·업체 실명: SK하이닉스 평가용 하이브리드 본더 제조사·모델",
        "short_title": "하이브리드 본더 평가 업체 실명·모델 보완",
        "brief_facts": (
            "① 한화세미텍: SHB2 Nano(2세대 하이브리드 본더) — 2026년 4월 SK하이닉스 라인 반입·품질 평가 보도. 회사는 2월 개발 완료·상반기 고객사 시험 계획 발표. 평가용 장비 공급과 양산 장비 확정 수주를 구분.",
            "② 어플라이드 머티어리얼즈(AMAT)·베시(Besi): Kinex(키넥스) 통합 공정 시스템 — AMAT 표면처리·계측 + 베시의 Datacon 8800 CHAMEO ultra plus AC 하이브리드 본더; 2026년 초 SK하이닉스 파일럿 평가 보도.",
            "③ 한미반도체(042700): 2026년 6월 SK하이닉스 대상 442억원 수주품은 TC Bonder 4.5 Griffin(열압착 본더)이며, 이번 20단 하이브리드 본더 공급계약이 아님. 세메스는 삼성전자 중심 개발 업체로 SK 납품 확정과 구분.",
            "11월 19일 문화일보의 이번 추가 투입 장비 제조사는 해당 기사 원문·발주처 계약으로 별도 확인 전. 위 업체명은 기존 평가 공급 관계를 교차확인한 것.",
        ),
        "brief_caution": "2026년 2~6월 보도·공식 제품자료에 근거한 공급망 보완 알림. 11월 19일 신규 계약 상대방·대수·금액, 고객 승인·20단 HBM 양산 확정 아님. 원천 조회 실패나 독립 출처 부족 시 발송 보류.",
        "sources": (
            ("아이뉴스24 기존 SK하이닉스 장비 평가 보도", "https://www.inews24.com/v/1959204", "독립 언론 보도"),
            ("녹색경제신문 SK하이닉스 Kinex·Besi 보도", "https://www.greened.kr/news/articleView.html?idxno=337399", "별도 언론 보도"),
            ("한화세미텍 공식 SHB2 Nano 자료", "https://www.hanwhasemitech.com/ko-mo/media/news/detail.asp?board_id=3470", "장비업체 공식자료"),
        ),
        "need": (("SK하이닉스",), ("하이브리드",), ("한화세미텍",), ("베시",)),
        "facts": (
            "한화세미텍 2세대 SHB2 Nano 2026년 4월 SK하이닉스 반입·평가 관련 디일렉·아이뉴스24·딜사이트 보도와 한화세미텍 2월 개발 공식자료를 구분.",
            "어플라이드 머티어리얼즈와 베시의 Kinex 통합시스템 및 베시 Datacon 8800 CHAMEO ultra plus AC는 SK하이닉스 2026년 초 파일럿 평가 보도 단계.",
            "한미반도체 TC Bonder 4.5 Griffin 442억원 계약은 하이브리드 본더 계약이 아니며 이번 문화일보 추가 투입 공급사 단정 금지.",
            "11월 19일 문화일보 본문 내 특정 신규 계약 상대방은 독립 확인 전이며 20단 제품 양산·고객 검증 통과는 확인되지 않음.",
        ),
        "caution": "기존 평가 공급업체의 실명 보완으로, 신규 공급계약 확정 공시나 20단 HBM 양산을 의미하지 않음.",
        "evidence_groups": (
            ("한화 SHB2 회사 공식 장비",
             (
                ("한화세미텍 공식 신제품", "https://www.hanwhasemitech.com/ko-mo/media/news/detail.asp?board_id=3470",
                 (("SHB2 Nano",), ("0.1",), ("고객사",)), "공식 제품 발표"),
                ("한화세미텍 공식 대체본", "https://eco.hanwhatechwin.co.kr/ko/media/news/detail.asp?board_id=3470",
                 (("SHB2 Nano",), ("고객사",), ("하이브리드",)), "동일 회사 공식 재게시"),
             )),
            ("한화→SK하이닉스 평가용 반입",
             (
                ("아이뉴스24 한화 평가 보도", "https://www.inews24.com/v/1959204",
                 (("한화세미텍",), ("SK하이닉스",), ("2세대",), ("하이브리드",)), "독립 언론 보도"),
                ("딜사이트 한화 평가 보도", "https://dealsite.co.kr/articles/172804",
                 (("한화세미텍",), ("SK하이닉스",), ("SHB2",), ("4월",)), "별도 언론 보도"),
                ("디일렉 한화 통합 시스템 보도", "https://www.thelec.kr/news/articleView.html?idxno=57884",
                 (("한화세미텍",), ("SK하이닉스",), ("SHB2",), ("4월",)), "별도 언론 보도"),
             )),
            ("AMAT·Besi→SK하이닉스 파일럿 평가",
             (
                ("녹색경제신문 Kinex·Besi 원보도", "https://www.greened.kr/news/articleView.html?idxno=337399",
                 (("SK하이닉스",), ("베시",), ("키넥스",), ("Datacon",)), "별도 언론 보도"),
                ("녹색경제신문 원보도 AMP", "https://www.greened.kr/news/articleViewAmp.html?idxno=337399",
                 (("SK하이닉스",), ("베시",), ("키넥스",), ("Datacon",)), "동일 언론 AMP"),
                ("Bits&Chips 하이브리드 로드맵 취재", "https://bits-chips.com/article/besi-faces-longer-wait-as-sk-hynix-pushes-hybrid-bonding-to-hbm5/",
                 (("SK Hynix",), ("Besi",), ("Applied Materials",), ("pilot",)), "독립 전문매체"),
                ("아이뉴스24 AMAT·Besi 이전 평가", "https://www.inews24.com/v/1959204",
                 (("SK하이닉스",), ("어플라이드",), ("BESI",), ("하이브리드",)), "아이뉴스24 동일 기사 재활용"),
             )),
        ),
    },
    {
        "key": "20261118_nvidia_fy27q3_memory_supply_capacity_390bn",
        # Backfill starts on Nov 19 KST; the original announcement is Nov 17 US
        # (Nov 18 in Korea). This is not a newly published Nov 19 filing.
        "date": "2026-11-19",
        "max_age_days": 45,
        "group": "nvidia_commitments",
        "label": "엔비디아 2027 회계연도 3분기 공급·생산능력 약정 증가 — 메모리 다년 조달",
        "short_title": "엔비디아 메모리 장기조달 · 공급약정 +39.8%",
        "brief_facts": (
            "약정(11월17일 발표·10월25일 기준): 2,790억달러 → 3,900억달러(+1,110억달러·+39.8%). 증가분 대부분은 다년 메모리 확보 관련.",
            "기간별(엔비디아 회계연도): 2027 잔여 690억달러 / 2028 2,030억달러(전체의 52.1%) / 2029 920억달러 / 2030 100억달러 / 2031 80억달러 / 2032 이후 80억달러.",
            "전체 미래약정 5,180억달러 = 위 공급·생산능력 약정 + 클라우드 280억달러 + 미개시 데이터센터 임차 740억달러 + 지분투자 200억달러 + 설비투자 60억달러. 별개 항목을 HBM 계약에 합산하지 않음.",
            "실적(FY27 3분기): 매출 1,158억달러(전년 +103%·전분기 +20%), 데이터센터 1,076억달러(전년 +110%). FY27 4분기 매출 전망 1,300억달러(±3%).",
            "수요 연결: Vera Rubin NVL72 출하 개시; GPU는 HBM4, Vera CPU는 저전력 D램·SOCAMM. 공급약정의 HBM4 비중·삼성전자/하이닉스별 금액·물량은 미공개.",
            "국내 업체: SK하이닉스 M15X 연말 최대 가동 목표·4분기 HBM4 출하·매출이 HBM3E 추월 예상. 삼성전자 HBM4 확대·HBM4E 추진; 3분기 HBM4 매출 3배 이상·HBM 내 60%와 FY28 성장전망 70→75%는 뉴스1 보도(공식 개별 수치 미확인).",
        ),
        "brief_caution": (
            "위 공급·생산능력 약정은 엔비디아의 미래 지출 약정으로, 전액 HBM4 "
            "또는 삼성·SK의 확정 매출이 아님. 발주 전 조정·취소 가능. "
            "원화는 조회시점 환율로 환산하며 기사 당시 환산액과 구별."
        ),
        "sources": (
            ("엔비디아 공식 SEC 제출 CFO 설명", "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000088/q3fy27cfocommentary.htm", "공식 원천"),
        ),
        "need": (("supply commitments",), ("390",), ("279",), ("memory supply",)),
        "facts": (
            "엔비디아 2026년 11월 17일 공식 CFO Commentary 3분기 약정 279→390십억달러(+111십억달러, +39.8%). 주로 메모리 다년 조달.",
            "2028 회계연도 203십억달러와 2029 회계연도 92십억달러는 전체 공급·생산능력 약정 배분이지 해당 연도 HBM4 확정 구매액이 아님.",
            "Vera Rubin 출하와 SK하이닉스·삼성전자 HBM4 공급 확대 전망을 연결하되 고객별 공급계약·단가·물량·매출 확정으로 승격하지 않음.",
        ),
        "caution": "SEC 공식 자료 및 독립 언론 보도 교차확인 전 발송 보류; 불확실한 전송은 상태 확정 금지.",
        "verified_kind": "official_nvidia_supply_commitment_with_independent_press_not_hbm_contract",
        "verified_source_caption": "공식 제출·독립 보도",
        "context_links": (
            ("SEC 공시", "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000088/q3fy27cfocommentary.htm"),
            ("엔비디아 실적", "https://investor.nvidia.com/news/press-release-details/2026/NVIDIA-Announces-Financial-Results-for-Third-Quarter-Fiscal-2027/"),
            ("SK하이닉스 실적", "https://news.skhynix.com/en/q3-2026-business-results/"),
            ("삼성전자 실적", "https://news.samsung.com/kr/%EC%82%BC%EC%84%B1%EC%A0%84%EC%9E%90-2026%EB%85%84-3%EB%B6%84%EA%B8%B0-%EC%8B%A4%EC%A0%81-%EB%B0%9C%ED%91%9C"),
        ),
        "evidence_groups": (
            ("엔비디아 SEC 공식 발표·정확한 금액 및 기간",
             (
                ("미 SEC 8-K 첨부 CFO 설명",
                 "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000088/q3fy27cfocommentary.htm",
                 (("supply commitments",), ("$390 billion",), ("$279 billion",),
                  ("multi-year",), ("memory supply",), ("2028",), ("2029",),
                  ("203",), ("92",)),
                 "NVIDIA SEC 8-K 공식 별첨 99.2"),
                # Reprints of the exact issuer-authored SEC CFO commentary.
                # Do not count reprints as a second independent publisher;
                # the separate news outlet evidence lane remains mandatory.
                ("MarketScreener CFO 설명 동일 재게시",
                 "https://www.marketscreener.com/news/nvidia-third-quarter-2027-cfo-commentary-ce785edcdc81f420",
                 (("supply commitments",), ("$390 billion",), ("$279 billion",),
                  ("multi-year",), ("memory supply",), ("2028",), ("2029",),
                  ("203",), ("92",)),
                 "SEC 공시의 CFO 설명 동일 재게시·SEC 원문 직접 열람 아님"),
                ("Fintel SEC 8-K 동일 재게시",
                 "https://fintel.io/doc/sec-nvidia-corporation-1045810-8k-2026-november-17-20774-6201",
                 (("supply commitments",), ("$390 billion",), ("$279 billion",),
                  ("multi-year",), ("memory supply",), ("2028",), ("2029",),
                  ("203",), ("92",)),
                 "SEC 공시 동일 재게시·SEC 원문 직접 열람 아님"),
                ("StockTitan SEC 8-K 동일 재게시",
                 "https://www.stocktitan.net/sec-filings/NVDA/8-k-nvidia-corp-reports-material-event-1b8846aa7232.html",
                 (("supply commitments",), ("$390 billion",), ("$279 billion",),
                  ("multi-year",), ("memory supply",), ("2028",), ("2029",),
                  ("203",), ("92",)),
                 "SEC 공시 동일 재게시·SEC 원문 직접 열람 아님"),
             )),
            ("독립 언론의 동일 공식 숫자 보도",
             (
                ("뉴스1 11월 18일 원보도",
                 "https://www.news1.kr/industry/general-industry/6357997",
                 (("엔비디아",), ("3900", "3천900"), ("2790", "2천790"),
                  ("메모리",), ("2028",), ("2029",)),
                 "뉴스1 독립 보도"),
                ("연합뉴스 11월 18일 보도",
                 "https://www.yna.co.kr/view/AKR20261118027500009",
                 (("엔비디아",), ("3900", "3천900"), ("2790", "2천790"),
                  ("메모리",), ("2028",)),
                 "연합뉴스 독립 보도"),
                ("머니투데이 11월 18일 보도",
                 "https://www.mt.co.kr/index.php/tech/2026/11/18/2026111807254685008",
                 (("엔비디아",), ("3900", "3천900"), ("2790", "2천790"),
                  ("메모리",), ("2028",)),
                 "머니투데이 독립 보도"),
             )),
        ),
    },
    {
        "key": "20261121_samsung_memory_2029_booking_2031_lta_report",
        "date": "2026-11-21",
        "max_age_days": 45,
        "group": "samsung_memory_lta",
        "label": "삼성전자 2027~2029 메모리 계약 확보 보도·2031 장기공급 요청",
        "short_title": "삼성 메모리 2029년까지 대부분 계약 확보 보도·2031년 협의",
        "brief_facts": (
            "신규(11/21 단독 기사): 2027~2029년 메모리 생산능력 대부분 계약 확보 주장; 일부 고객은 2031년까지 추가 공급·계약 연장 요청. 삼성 공식 계약률 미공개.",
            "회사 발표(10/29): 주요 고객 10곳 다년 계약 완료, 추가 10곳 협상(일부 최종 단계). 2030년까지 생산능력의 60~70% 장기계약 확보 목표.",
            "가격·선수금: 기존 계약의 최저가격 보장선 적용(회사 발언 인용). 선수금·가격 상한은 업계 협의 보도; 실제 약정 물량·금액·납입 미공개.",
            "2027년 제품: HBM 공급 목표물량 판매 완료(회사 발표) / 범용 D램 웨이퍼 사실상 완판(업계 보도). HBM 증산으로 범용 D램 생산 여력 감소 가능.",
            "수급(업계 추정): 주요사 공급 충족률 60~70%(요청량 대비), D램 비트 공급 증가율 최대 연 20~25%. 장기계약 목표 60~70%(생산능력 대비)와 분모가 다름.",
            "낸드(업계 보도): 소비자용 공급 충족률 70%, 기업용 SSD 50% 초과(정확한 수요 분모 미공개). 키옥시아 2027년 낸드 수요 전망 상향 언급.",
        ),
        "brief_caution": (
            "2029년 완판·2031년 계약은 취재·협의 단계(삼성 공식 확인 전). "
            "Wccftech 재인용은 별도 독립 입증이 아님. "
            "2027~2029년 계약률·2031년 신규 체결 건수·고객·단가·물량·매출 미공개. "
            "수요 둔화·설비투자 증설·가격 재협상 위험 유의."
        ),
        "sources": (
            ("이코노미트리뷴 11월21일 원보도",
             "https://www.economytribune.co.kr/news/articleView.html?idxno=3904497",
             "단일 업계 관계자 보도·삼성 계약 공시 아님"),
        ),
        "facts": (
            "원보도 기준 2027~2029년 생산능력 대부분 계약 확보 주장 및 일부 고객 2031년 장기공급 요청은 취재·협의 단계.",
            "10월29일 실적발표의 이미 체결된 10곳·별도 협상 중 10곳·2030년 생산능력 60~70% 장기계약 목표는 독립 기준.",
            "2027년 범용 D램 웨이퍼 완판, 업계 공급 충족률 60~70%, 비트 공급 연간 최대 20~25%, 소비자 낸드 70%·기업용 SSD 50% 초과는 취재 수치·공식 통계 확인 전.",
        ),
        "caution": "단독 업계 보도·재인용은 별도 독립 확인이 아니며 구매계약·양산·매출 인식을 구별.",
        "verified_kind": "reported_2029_capacity_booking_with_company_official_2026q3_context_not_firm_contract",
        "verified_source_caption": "삼성 공식 실적·컨퍼런스콜 검증·원보도(또는 명시적 재인용)",
        "context_links": (
            ("이코노미트리뷴 원문",
             "https://www.economytribune.co.kr/news/articleView.html?idxno=3904497"),
            ("삼성전자 3분기 공식 실적",
             "https://news.samsung.com/kr/%EC%82%BC%EC%84%B1%EC%A0%84%EC%9E%90-2026%EB%85%84-3%EB%B6%84%EA%B8%B0-%EC%8B%A4%EC%A0%81-%EB%B0%9C%ED%91%9C"),
        ),
        "evidence_groups": (
            ("삼성 공식 사업 실적·HBM 제품 기준",
             (
                ("삼성전자 공식 3분기 발표",
                 "https://news.samsung.com/kr/%EC%82%BC%EC%84%B1%EC%A0%84%EC%9E%90-2026%EB%85%84-3%EB%B6%84%EA%B8%B0-%EC%8B%A4%EC%A0%81-%EB%B0%9C%ED%91%9C",
                 (("삼성전자",), ("2026",), ("HBM4",), ("SSD",), ("시설투자",)),
                 "삼성 공식 실적·2029년 완판 공식 확정자료 아님"),
                ("삼성 글로벌 공식 3분기 발표",
                 "https://news.samsung.com/global/samsung-electronics-announces-third-quarter-2026-results",
                 (("Samsung Electronics",), ("2026",), ("HBM4",), ("SSD",), ("investment", "capital")),
                 "삼성 공식 동일 실적 영문본·2029년 완판 공식 확정자료 아님"),
             )),
            ("10개 체결·10개 협상 원래 발표 확인",
             (
                ("연합뉴스 10월29일 삼성 컨퍼런스콜 취재",
                 "https://www.yna.co.kr/view/AKR20261029089951003",
                 (("삼성전자",), ("10곳", "10개"), ("협상",), ("60",), ("HBM",)),
                 "독립 언론의 10월29일 공식 발언 취재"),
                ("머니투데이 10월29일 컨퍼런스콜 취재",
                 "https://www.mt.co.kr/en/industry/2026/10/29/2026102910584736816",
                 (("Samsung",), ("10",), ("negotiat",), ("60",), ("memory",)),
                 "별도 언론의 10월29일 공식 발언 취재"),
                ("StockAnalysis 컨퍼런스콜 전사",
                 "https://stockanalysis.com/quote/krx/005930/transcripts/718820-q3-2026/",
                 (("Samsung",), ("10 major",), ("10 other",), ("60%",), ("memory",)),
                 "제삼자 공개 컨퍼런스콜 전사"),
             )),
            ("11월21일 원보도 신규 기간·공급 부족 주장",
             (
                ("이코노미트리뷴 11월21일 단독 원보도",
                 "https://www.economytribune.co.kr/news/articleView.html?idxno=3904497",
                 (("삼성전자",), ("2029",), ("2031",), ("2027",),
                  ("10곳", "10개"), ("60",), ("HBM",), ("50%",),
                  ("20~25", "20∼25", "20-25")),
                 "업계 단독 보도·계약 상대방 공개 확인 전"),
                ("Wccftech 원보도 명시 재인용",
                 "https://wccftech.com/samsungs-memory-production-reportedly-almost-fully-booked-through-2029-as-customers-seek-supply-deals-until-2031/",
                 (("Samsung",), ("2029",), ("2031",), ("2027",),
                  ("Economy Tribune",), ("60%",), ("HBM",)),
                 "이코노미트리뷴 의존 재인용·독립 취재 아님·세부 낸드 수치 원문 제공 기준"),
             )),
        ),
    },
    {
        "key": "20261122_citi_dram_nand_2027_asp_revision_repost",
        "date": "2026-11-22",
        "max_age_days": 35,
        "group": "citi_price_revision",
        "label": "씨티 2027 DRAM·NAND ASP·서버 RDIMM 가격 전망 변경: 전달 메모",
        "short_title": "씨티 2027년 DRAM 상향·NAND 하향(전달본)",
        "brief_facts": (
            "DRAM 평균판매단가(2027년 전년비): +23%→+35%(+12%p). 분기 전분기비 기존 +3%/+2%/+4%/+2%→+5%/+1%/+7%/+11%.",
            "NAND 평균판매단가(2027년 전년비): +45%→+25%(-20%p). 분기 기존 +5%/+3%/+2%/+1%→-3%/-1%/0%/+3%.",
            "서버 DDR5 64GB RDIMM 현물 전망: 2026년 9~10월 약 3,300달러→2027년 상반기 약 2,000달러(-39.4%); 현재 실제 시세 미확인.",
            "씨티 기존 11/3 수급 전망(2027년): DRAM 공급 +24%·수요 +28%·부족률 -3.8%, NAND 공급 +22%·수요 +26%·부족률 -3.3%.",
            "트렌드포스 11/19 공식 반대 전망: 2027년 NAND 계약가격 1분기 0~5% 하락·2분기부터 전 품목 약세, 비트 공급 +25~30%(기존 별도 알림 발송).",
        ),
        "brief_caution": (
            "11/22 KK Kontemporaries 전달본 기준(씨티 원본 미확인·독립 확인 전). "
            "HBM 약 +100% 가격 인상 가정의 비교기준 미확인. "
            "계약 평균판매단가≠현물가격, 연간 전년비≠분기 전분기비; "
            "두 기관 전망은 실제 거래·확정 실적이 아님."
        ),
        "sources": (
            ("KK Kontemporaries 씨티 메모 재게시",
             "https://theddari.com/ja/trends/telegram/2098793993/2855",
             "2026-11-22 사회관계망 전달문·씨티 원본 아님"),
            ("동일 게시물 다른 언어 경로",
             "https://theddari.com/trends/telegram/2098793993/2855",
             "동일 전달문 대체 경로·독립 출처 아님"),
            ("KK Kontemporaries 원 게시물 직접 보기",
             "https://t.me/kkkontemp/2855?embed=1",
             "2026-11-22 동일 Telegram 게시물·씨티 보고서 원본 아님"),
        ),
        "need": (
            ("씨티", "Citi"), ("2027",), ("DRAM",), ("NAND",),
            ("+35%",), ("+23%",), ("+25%",), ("+45%",),
            ("DDR5",), ("64GB",), ("RDIMM", "RRIMM"),
            ("3,300", "3300"), ("2,000", "2000"),
        ),
        "context_links": (
            ("씨티 11월3일 과거 수급 전망",
             "https://www.investing.com/news/stock-market-news/citi-expects-continued-memory-undersupply-in-2027-4995860"),
            ("트렌드포스 11월19일 공식 NAND 전망",
             "https://www.trendforce.com/presscenter/news/20261119-13314.html"),
        ),
        "facts": (
            "11월22일 공개 전달 메모의 씨티 2027년 DRAM ASP 기존 +23%→+35%, NAND ASP 기존 +45%→+25%는 씨티 원본 미확인·전언 단계.",
            "2027년 분기별 DRAM 전분기 대비 +5/+1/+7/+11%, NAND -3/-1/0/+3%; 64GB DDR5 RDIMM 현물 3,300→2,000달러 전망과 계약가 전망을 구별.",
            "11월3일 씨티 과거 수급 부족 DRAM -3.8%, NAND -3.3%는 11월19일 트렌드포스 NAND 공급과잉 전망과 시점·기관·분모가 다른 별도 추정.",
        ),
        "caution": "11월19일 트렌드포스 공식 뉴스는 이미 별도 메모리 감시에서 발송되어 재발송하지 않음; 씨티 원본 미확보.",
    },
    {
        "key": "20261123_fnnews_samsung_skhynix_supplier_direct_ma_possible",
        "date": "2026-11-23",
        "not_before_kst": "2026-11-23T11:14:32+09:00",
        "max_age_days": 30,
        "group": "supplier_ownership",
        "label": "삼성·SK하이닉스 소부장 직접 인수 가능성 제기 — 인수 확정 전",
        "short_title": "삼성·SK 핵심 소부장 직접 인수 가능성 보도",
        "brief_facts": (
            "11/23 파이낸셜뉴스: AI·로봇 공급망 확보를 위한 삼성·SK 소부장 지분투자·경영권 인수 가능성 제기(투자은행 업계 관측). 아직 계약 아님.",
            "기사에 언급된 기존 협력사(인수 대상 확정 아님): 엘티씨·자회사 엘에스이(SK 세정), 브이엠(SK 식각), 엑시콘(삼성 메모리 검사), 예스티(HBM 가압·냉각).",
            "투자 배경(기사 제시): 2040년까지 삼성 2,100조원·SK 1,100조원 장기 반도체 투자 청사진. 기업 인수가격 또는 신규 확정 인수예산이 아님.",
            "기존 공식 확인: SK 10/29 일본 파트너스데이 20개 이상 협력사 참여. 기존 공급·공동개발≠지분취득.",
            "다음 확인: 인수 주체·대상·지분율·인수가격·계약 → 실제 납입·완료 → 공급 물량·매출. 기사에는 개별 거래조건 미공개.",
        ),
        "brief_caution": (
            "‘나서나’는 질문형 보도이며 특정 업체 인수 확정·주가 수혜 아님. "
            "기존 장비 납품·협력 관계와 신규 인수계약을 구분."
        ),
        "sources": (
            ("파이낸셜뉴스 Daum 11월23일 기사",
             "https://v.daum.net/v/20261123111432176",
             "단일 언론 보도·삼성/SK 공식 M&A 확인 아님"),
        ),
        "context_links": (
            ("SK하이닉스 일본 공급망 공식 발표",
             "https://news.skhynix.com/en/2026-partners-day-japan/"),
            ("SK하이닉스 공식 3분기 실적",
             "https://news.skhynix.com/en/q3-2026-business-results/"),
        ),
        "requires_source_text_chars": 550,
        "need": (
            ("삼성", "삼전", "Samsung"),
            ("하이닉스", "닉스", "SK hynix"),
            ("소부장", "소재·부품·장비", "semiconductor equipment"),
            ("인수", "M&A", "acquisition"),
            ("공급망", "supply chain"),
            ("AI", "인공지능"),
            ("로봇", "robot"),
        ),
        "facts": (
            "언론 제목은 인수 가능성을 질문하는 표현이며 특정 기업 지분취득 확정 사실이 아님.",
            "인수 대상 실명·금액·지분율·계약 당사자·당국 승인·실제 납입은 공식 증빙 대조 필요.",
            "SK하이닉스 공식 협력사 지원 및 공급망 협력과 직접 인수는 다른 단계.",
        ),
        "caution": "인수 가능성을 확정 M&A로 승격하지 않으며 공식 지분취득 결정·계약·납입을 후속 확인.",
    },
    {
        "key": "20261123_sedaily_samsung_xian_x2_v9_10k_to_over50k",
        "date": "2026-11-23",
        "max_age_days": 35,
        "group": "xian_nand_v9",
        "label": "삼성 시안 X2 V9 300㎜ 웨이퍼 월 1만→5만장 이상 증설 보도",
        "short_title": "삼성 시안 X2 V9 생산능력 1만→5만장 이상(보도)",
        "brief_facts": (
            "11/23 서울경제 단독: 삼성 중국 시안 2공장(X2) 300㎜ V9 낸드 웨이퍼 월 약 1만→5만장 이상(+4만장 이상·5배 이상)으로 확대한다는 보도. 삼성 공식 월별 물량 공시는 미확인.",
            "기존 10/21 로이터: V9(286단) 생산 목표 2026년 12월 월 5,000장→2027년 12월 월 4만장. 이번 보도 5만장 이상은 기존 2027년 4만장 목표보다 최소 +1만장(+25%); 기준시점·생산 범위 차이는 확인 전.",
            "AI 데이터센터용 낸드 공급 확대 기대와 실제 고객 계약·출하·매출은 별도. V9 제품군 월 생산능력 5배를 시안 공장 전체 웨이퍼 생산능력 5배 증가로 해석하지 않음.",
            "삼성의 10/21 로이터 공식 입장: 중국 기존 공정 고도화는 진행 중이나 시안 전체 생산능력 확대·신공장 건설은 아니라는 설명. 11/23 보도와의 차이는 V9 전환 물량 vs 전체 팹 총량을 구분해 재확인.",
            "병목·역풍: 미국산 반도체 장비의 중국 수출·반입 허가 범위, 고적층 채널 식각·증착·검사 장비 공급 및 수율·가동률 확인 전. 11/19 트렌드포스는 2027년 낸드 비트 공급 +25~30%, 1분기 계약가 0~5% 하락 전망.",
        ),
        "brief_caution": (
            "신규 5만장 이상은 서울경제 언론 취재로 삼성 공식 확정 계획·장비 발주·양산 실적 아님. "
            "장비 제조사·계약금액·도입·전원 인가·수율·매출 시점 미공개. "
            "10/21 로이터·삼성 발언은 독립 과거 기준이고 11/23 목표 자체를 독립 확증하지 않음."
        ),
        "sources": (
            ("서울경제 11월23일 원문", "https://m.sedaily.com/article/20117864",
             "서울경제 단독·독립 회사 확인 전"),
        ),
        "context_links": (
            ("삼성 3분기 공식 실적",
             "https://news.samsung.com/global/samsung-electronics-announces-third-quarter-2026-results"),
            ("트렌드포스 11/19 NAND 수급",
             "https://www.trendforce.com/presscenter/news/20261119-13314.html"),
        ),
        "facts": (
            "서울경제 2026년 11월 23일 보도 X2 V9 전용 300㎜ 웨이퍼 월 1만→5만장 이상; 공식 완성·출하 시점과는 구분.",
            "2026년 10월 21일 로이터 Xian V9 월 5천장(2026.12)→4만장(2027.12)은 다른 기준·시점의 계획.",
            "삼성 10월 기존 공장 고도화 설명 및 미국 장비 수출 규제 불확실성, 트렌드포스 낸드 공급과잉 전망을 함께 추적.",
        ),
        "caution": "V9 전용 생산 규모를 시안 전체 공장 신규 증설·확정 매출로 오인 금지.",
        "verified_kind": "news_reported_xian_v9_50k_with_separate_older_reuters_context_not_company_confirmed",
        "verified_source_caption": "11/23 서울경제 신규 보도·10/21 로이터 기반 회사 발언",
        "evidence_groups": (
            ("서울경제 11월23일 X2 V9 월 1만→5만장 신규 보도",
             (
                ("서울경제 모바일 원문",
                 "https://m.sedaily.com/article/20117864",
                 (("삼성",), ("시안",), ("X2", "2공장", "제2공장"),
                  ("V9", "9세대"), ("1만", "10,000"),
                  ("5만", "50,000"), ("낸드", "NAND")),
                 "11월23일 서울경제 직접 기사"),
                ("서울경제 PC 동일 기사",
                 "https://www.sedaily.com/article/20117864",
                 (("삼성",), ("시안",), ("X2", "2공장", "제2공장"),
                  ("V9", "9세대"), ("1만", "10,000"),
                  ("5만", "50,000"), ("낸드", "NAND")),
                 "11월23일 서울경제 동일 원문"),
                ("서울경제 네이버 동일 기사",
                 "https://n.news.naver.com/mnews/article/011/0004685235",
                 (("삼성",), ("시안",), ("X2", "2공장", "제2공장"),
                  ("V9", "9세대"), ("1만", "10,000"),
                  ("5만", "50,000"), ("낸드", "NAND")),
                 "서울경제 기사 제휴 재게시·독립 보도 아님"),
             )),
            ("10월21일 기존 V9 4만장 및 삼성 총량 비증설 입장",
             (
                ("연합뉴스 10월21일 로이터·삼성 발언",
                 "https://www.yna.co.kr/view/AKR20261021112400009",
                 (("삼성",), ("시안",), ("286단", "V9"),
                  ("4만", "40,000"), ("생산능력",),
                  ("확대",), ("미국", "허가")),
                 "로이터의 10월21일 보도에 대한 연합뉴스 재보도·11월23일 독립확증 아님"),
                ("SBS 10월21일 로이터·삼성 입장 영문",
                 "https://news.sbs.co.kr/english/article.do?news_id=N1008808616",
                 (("Samsung",), ("Xi'an", "Xian"),
                  ("V9", "286-layer"), ("40,000",),
                  ("production capacity", "capacity"),
                  ("not", "neither")),
                 "로이터 취재를 재보도한 과거 회사 입장·11월23일 독립확증 아님"),
             )),
        ),
    },
    {
        "key": HUAWEI_CHBM_KEY,
        "date": "2026-11-26",
        "max_age_days": 110,
        "group": "huawei_custom_hbm",
        "label": "화웨이 맞춤형 HBM 64채널·4096-DQ 연구 발표 예정",
        "short_title": "화웨이 64채널·4,096 DQ 맞춤형 HBM — ISSCC 2027",
        "brief_facts": (
            "11/23 공개된 ISSCC 2027 공식 일정표 초안, 논문 22.6: 2027년 2월 16일 16:00 미국 서부시간(한국 2월 17일 09:00) 발표 예정.",
            "HBM4 기준 32채널·2,048개 데이터 입출력 단자 → 화웨이 64채널·4,096개(각 2배); 동일 핀당 속도 가정에서만 이론 대역폭 2배.",
            "메모리 컨트롤러 통합 및 5층 웨이퍼 간(WoW) 하이브리드 본딩. 5층을 DRAM 5단 적층으로 단정하지 않음.",
            "중국의 독자 맞춤형 HBM 구조·접합 기술 연구 선행신호. 삼성전자·SK하이닉스의 상용 제품 성능을 추월했다는 의미는 아님.",
            "후속 감시: 실제 논문·실측 대역폭·핀 속도·용량·전력·접합 수율·공급사·고객 승인·양산·출하 및 지연.",
        ),
        "brief_caution": "일정표 등재·연구 결과와 상용제품·확정 수주·양산은 별개; 논문 전문·측정 결과·제조사 및 양산 일정 미공개. 정렬·접합 수율·발열·신뢰성 병목 확인.",
        "sources": (("ISSCC 2027 공식 일정표", HUAWEI_PROGRAM_URL, "학회 일정표 초안"),),
        "facts": ("ISSCC 2027 화웨이 22.6 논문 발표 예정; 64채널·4096-DQ·메모리 컨트롤러·5층 WoW 하이브리드 본딩.",),
        "caution": "연구 발표 예정이며 양산·공급계약·실측 수치 미확인.",
        "verified_kind": "official_conference_agenda_or_corroborated_agenda_reporting_not_commercial",
        "verified_source_caption": "학회 일정표 또는 일정표 인용 보도 + 별도 학회 취재",
        "evidence_groups": (
            ("공식 발표 프로그램 및 접근 실패 시 프로그램 인용 보도", (
                ("ISSCC 공식 일정표 PDF 본문", HUAWEI_PROGRAM_URL, HUAWEI_PROGRAM_TERMS, "공식 학회 초안"),
                ("Pandaily 일정표 인용(직접 PDF 조회 대체)", "https://pandaily.com/huawei-isscc-2027-logicfolding-stacked-ivr-custom-hbm",
                 (("huawei",), ("isscc",), ("2027",), ("64 channels", "64-channel"), ("4,096", "4096"),
                  ("memory controller",), ("five-layer", "5-layer"), ("hybrid bonding",), ("22.6",)),
                 "공식 프로그램 인용, 독립 실측 결과 아님"),
            )),
            ("별도 학회 기자간담회 취재 및 교차 대조", (
                ("시사저널e 11/25 학회 취재", "https://www.sisajournal-e.com/news/articleView.html?idxno=425302",
                 (("화웨이",), ("ISSCC",), ("2027",), ("64개", "64채널"), ("4096", "4,096"),
                  ("컨트롤러",), ("5단", "5층"), ("하이브리드 본딩",), ("컨퍼런스",)),
                 "별도 국내 기자간담회 취재, 양산 확인 아님"),
                ("디일렉 11/26 학회 기자간담회", "https://www.thelec.net/news/articleView.html?idxno=15909",
                 (("huawei",), ("isscc",), ("2027",), ("customized hbm", "custom hbm", "chbm"),
                  ("memory controller",), ("five-layer", "5-layer"), ("hybrid bonding",), ("press conference",)),
                 "별도 학회 기자간담회 취재, 실측 수치 독립검증 아님"),
            )),
        ),
        "context_links": (
            ("ISSCC 공식 프로그램", HUAWEI_PROGRAM_URL),
            ("HBM4 기준 32채널·2048비트", "https://www.synopsys.com/content/dam/synopsys/resources/dw/hbm4-phy-datasheet.pdf"),
        ),
    },
    {
        "key": STARMIND_PLATFORM_KEY,
        "date": "2026-12-01",
        "max_age_days": 30,
        "group": "starmind_memory",
        "label": "엔비디아·스페이스X 우주용 연산 플랫폼 공식 발표",
        "short_title": "12/1 Kyber Galaxy 공식 공개 — 72 GPU·36 CPU",
        "brief_facts": (
            "엔비디아와 스페이스X가 12월 1일 우주용 베라 루빈 NVL72 기반 Kyber Galaxy를 공동 설계·공개. 8월의 우주용 공동 설계 계획이 제품 구조 공개 단계로 진전.",
            "공식 시스템당 루빈 GPU 72개·베라 CPU 36개. 지상용 대비 질량·부피 3분의 1 설계 목표; 방사선 내성·단일사건 오류 복구·저가스 방출 소재·액체 냉각·복사 방열.",
            "스타마인드 AI 위성 적용 계획; 공식 플랫폼의 칩 수와 실제 위성별 탑재 사양·HBM 용량·구매 물량은 별개.",
            "최초 위성 배치·우주 신뢰성 검증·실제 발주와 공급사 선정·출하를 별도 확인. 한국 메모리 공급계약·매출 확정 아님.",
        ),
        "brief_caution": "공식 플랫폼 설계 공개이며 확정 위성 발주·양산·궤도 운용·상용 HBM 공급 실적이 아님.",
        "sources": (("엔비디아 공식 발표", STARMIND_NVIDIA_URL, "발행사 발표"),),
        "facts": ("엔비디아·스페이스X Kyber Galaxy 플랫폼 발표; 72 GPU·36 CPU.",),
        "caution": "공동 설계 및 공개 단계.",
        "verified_kind": "issuer_platform_announcement_corroborated_not_delivery",
        "verified_source_caption": "엔비디아 공식 플랫폼 자료·별도 취재",
        "evidence_groups": (
            ("엔비디아 12/1 공식 플랫폼 공개", (
                ("엔비디아 뉴스룸", STARMIND_NVIDIA_URL, STARMIND_PLATFORM_TERMS, "회사 공식 발표"),
                ("엔비디아 투자자관계 동일 발표", STARMIND_NVIDIA_IR_URL, STARMIND_PLATFORM_TERMS, "동일 공식 발표"),
                ("엔비디아 기술 블로그", STARMIND_NVIDIA_BLOG_URL,
                 (("kyber galaxy",), ("vera rubin nvl72",), ("72 nvidia rubin gpus", "72 rubin gpus"), ("36 vera cpus", "36 nvidia vera cpus"), ("radiation",), ("radiator", "radiative"), ("space-qualified",)),
                 "회사 기술 자료"),
            )),
            ("별도 플랫폼 취재", (
                ("머니투데이 12/2", "https://www.mt.co.kr/tech/2026/12/02/2026120207141642325",
                 (("엔비디아",), ("스페이스x",), ("카이버 갤럭시",), ("루빈",), ("72개",), ("36개",), ("방사선",), ("방열판",), ("스타마인드",)),
                 "별도 취재; 공급량 미확정"),
                ("조선일보 12/2", "https://www.chosun.com/economy/tech_it/2026/12/02/EN7ZHWF36ZBNHJ4A3FNPFYBC7I/",
                 (("엔비디아",), ("스페이스x",), ("카이버 갤럭시",), ("72개",), ("36개",), ("방사선",), ("방열판",), ("스타마인드",)),
                 "별도 취재; 공급량 미확정"),
                ("조선비즈 12/2", "https://biz.chosun.com/it-science/ict/2026/12/02/QKBOK2BHQFEJXKTF3LXS7N2Q2A/",
                 (("엔비디아",), ("스페이스x",), ("카이버 갤럭시",), ("72개",), ("36개",), ("방사선",), ("방열판",), ("스타마인드",)),
                 "별도 취재"),
            )),
        ),
        "context_links": (("질량·부피 설계 목표(엔비디아 기술 자료)", STARMIND_NVIDIA_BLOG_URL),
                          ("8/24 엔비디아 공동 설계 계획",
                           "https://nvidianews.nvidia.com/news/spacexai-adopts-nvidia-vera-cpu-to-accelerate-agentic-ai-at-massive-scale"),),
    },
    {
        "key": STARMIND_DEMAND_KEY,
        "date": "2026-12-03",
        "max_age_days": 30,
        "group": "starmind_memory",
        "label": "스타마인드 위성 100만 기와 HBM 4.8억 스택 수요 가정",
        "short_title": "12/3 스타마인드 메모리 수요 시나리오 — 허가·가정·실주문 분리",
        "brief_facts": (
            "FCC 11/25 최대 100만 기 조건부 허가(DA 26-1273). 허가 유지 기한: 2033년 11/25 첫 1기 가동 → 2035년 10만 기 → 2038년 50만 기 → 2040년 100만 기. 배치 기한은 구매확약이 아님.",
            "iM증권 11/5 AI1 추정: 위성당 루빈 GPU 55~65개·베라 CPU 25~30개; 12/3 기사 가정 GPU 60개·CPU 28개, 지상용 루빈 288GB HBM4 및 36GB 스택 적용.",
            "100만 기 가정: GPU 6,000만개·CPU 2,800만개; HBM 60×8×100만=4억8,000만 스택(36GB 기준)·총 172.8억GB. LPDDR5X 최대 420억GB(24Gb=3GB 칩 140억개), 낸드 수천억GB는 기사 추산.",
            "동일 기사 가정 누적 배치 10만/50만/100만 기별 HBM 4,800만/2억4,000만/4억8,000만 스택; 실제 연간 수요·교체 물량·판매단가는 미공개.",
            "12/1 공개 Kyber Galaxy는 시스템당 72 GPU·36 CPU. 위성당 1시스템 및 동일 288GB·36GB 스택을 가정하면 100만 기에서 5억7,600만 스택(기사 가정 대비 +20%); 우주용 HBM 사양·위성당 시스템 수 미확정, 자체 비교 계산.",
            "실패 경로: 방사선 신뢰성·진공 복사 방열·발사비·발사빈도·광통신·자금조달·지상 AI 수요 대체·규제 및 공급사 경쟁. 100만 기를 단기 HBM 매출로 합산하지 않음.",
        ),
        "brief_caution": "허가는 실제 발사·가동·반도체 발주가 아니며 4.8억/5.76억은 가정별 스택 수. 삼성전자·SK하이닉스·마이크론 개별 공급량과 공급계약은 확인 전.",
        "sources": (("조선일보 12/3", STARMIND_CHOSUN_URL, "기사의 추정 계산"),),
        "facts": ("위성 최대 100만 기 조건부 허가; 60 GPU·28 CPU 가정의 HBM 및 LPDDR5X 수요 추정.",),
        "caution": "기사상 가정; 확정 물량 아님.",
        "verified_kind": "reported_demand_scenario_with_issuer_reference_not_purchase",
        "verified_source_caption": "기사 계산·규제 취재·엔비디아 지상용 사양",
        "evidence_groups": (
            ("12/3 기사 전체 수요 추정", (
                ("조선일보 한국어", STARMIND_CHOSUN_URL,
                 (("스타마인드",), ("100만",), ("2033",), ("2035",), ("2038",), ("2040",),
                  ("55~65", "55∼65", "55~ 65"), ("25~30", "25∼30"), ("60개",), ("28개",),
                  ("288gb",), ("36gb",), ("4억8000만", "4억 8000만", "4억8,000만"),
                  ("420억gb", "420억 gb"), ("24gb",), ("140억",), ("낸드",)),
                 "12/3 기사 가정"),
                ("조선일보 동일 영어판", STARMIND_CHOSUN_EN_URL,
                 (("starmind",), ("1 million",), ("2033",), ("2035",), ("2038",), ("2040",),
                  ("55 to 65",), ("25 to 30",), ("60 gpus",), ("28 cpus",),
                  ("288gb", "288 gb"), ("36gb", "36 gb"), ("480 million",),
                  ("42 billion gb",), ("24gb", "24 gb"), ("14 billion",), ("nand",)),
                 "동일 기사 번역; 독립 추정 아님"),
                ("조선일보 12/4 후속 지면 기사", STARMIND_CHOSUN_PRINT_URL,
                 (("스타마인드",), ("100만",), ("2033",), ("2035",), ("2038",), ("2040",),
                  ("55~65", "55∼65", "55~ 65"), ("25~30", "25∼30"), ("60개", "60 개"), ("28개", "28 개"),
                  ("288gb",), ("36gb",), ("4억8000만", "4억 8000만", "4억8,000만"),
                  ("420억gb", "420억 gb"), ("24gb",), ("140억",), ("낸드",)),
                 "동일 발행사 후속 지면 기사; 독립 추정으로 중복 계산하지 않음"),
            )),
            ("FCC 허가 기한 별도 취재", (
                ("연합뉴스 11/26 FCC 인용", "https://www.yna.co.kr/view/AKR20261126004600091",
                 (("fcc",), ("스타마인드",), ("100만",), ("2033",), ("2035",), ("2038",), ("2040",), ("10만",), ("50만",)),
                 "FCC 공식 발표에 대한 별도 취재; 실제 조달 아님"),
                ("한국경제 11/27 NH증권 인용", "https://www.hankyung.com/article/2026112738096",
                 (("fcc",), ("스타마인드",), ("100만",), ("2033",), ("2035",), ("2038",), ("2040",), ("10만",), ("50만",)),
                 "FCC 일정에 대한 별도 보도"),
            )),
            ("공식 플랫폼·지상용 메모리 비교 기준", (
                ("엔비디아 NVL72 시스템 공식 사양", STARMIND_GROUND_URL,
                 (("vera rubin",), ("288 gb", "288gb"), ("hbm4",), ("54 tb", "54tb"), ("lpddr5x",)),
                 "지상용 공식 사양; 우주용 실제 탑재 사양 아님"),
                ("엔비디아 루빈 구조 공식 설명", "https://developer.nvidia.com/blog/inside-nvidia-rubin-gpu-architecture-powering-the-era-of-agentic-ai/",
                 (("rubin",), ("288 gb", "288gb"), ("hbm4",)),
                 "지상용 GPU 사양; LPDDR5X 숫자는 기사 추정"),
            )),
        ),
        "context_links": (
            ("FCC 결정 원문 DA 26-1273", STARMIND_FCC_URL),
            ("iM증권 11/5 연구자료 그림51", STARMIND_IM_URL),
            ("12/1 공식 Kyber Galaxy 플랫폼", STARMIND_NVIDIA_IR_URL),
        ),
    },
    {
        "key": STARMIND_BOARD_KEY,
        "date": "2026-12-02",
        "max_age_days": 30,
        "requires_prior_keys": (STARMIND_PLATFORM_KEY,),
        "group": "starmind_memory",
        "label": "Kyber Galaxy 보드당 SOCAMM·SSD 세부 사양 보도",
        "short_title": "카이버 갤럭시: SOCAMM 16개·SSD 4개/연산 보드",
        "brief_facts": (
            "핵심 변화: 이미 발송된 12/1 공동설계 발표와 별개로 연산 보드의 메모리·저장장치 수량 보도를 추가 확인.",
            "공식 구조: 시스템당 루빈 GPU 72개·베라 CPU 36개, 연산 블레이드 18개·NVLink 스위치 블레이드 9개.",
            "공급망 보도(공식 확정 전): 연산 보드당 GPU 4개·CPU 2개·SOCAMM 16개·SSD 4개.",
            "자체 계산: 연산 보드 18개 기준 SOCAMM 18×16=288개, SSD 18×4=72개/시스템. GPU 18×4=72개·CPU 18×2=36개로 공식 시스템 칩 수와 일치.",
            "투자 영향: 저전력 작업 메모리·모듈 및 저장장치 신규 응용처. 실제 고객 승인·발주·출하가 있어야 매출에 연결.",
            "일정·위험: 2027년 첫 발사 추진은 별도 보도된 계획; 방사선·복사 방열·발사 진동·신뢰성 검증과 발사 일정이 관건.",
            "미확정: SOCAMM 세대·용량·SSD 종류/용량·우주용 GPU당 HBM 용량·위성당 시스템 수·공급사 선정·계약·단가·매출.",
        ),
        "brief_caution": "공식 자료는 시스템 구조를 확인하며 SOCAMM·SSD 수량은 공급망 보도 단계; 100만 기 허가를 실제 구매량으로 환산하지 않음.",
        "sources": (("대만 경제일보 공급망 보도", STARMIND_BOARD_UDN_URL, "증권사 조사 인용 보도"),),
        "facts": ("보드당 SOCAMM 16개·SSD 4개 보도; 18개 보드 기준 288개·72개 자체 산술.",),
        "caution": "설계 보도·계산과 실제 구매·납품을 구분.",
        "verified_kind": "reported_board_memory_configuration_with_official_system_reference_not_contract",
        "verified_source_caption": "엔비디아 공식 구조·별도 공급망 보도(부품 수량 공식 확인 아님)",
        "evidence_groups": (
            ("공식 연산 블레이드 구조", (
                ("엔비디아 기술 블로그", STARMIND_NVIDIA_BLOG_URL,
                 (("kyber galaxy",), ("72 rubin gpus", "72 nvidia rubin gpus"), ("36 vera cpus", "36 nvidia vera cpus"),
                  ("18 compute blades",), ("nine nvlink switch blades", "9 nvlink switch blades")),
                 "공식 시스템 구조"),
            )),
            ("보드당 메모리·SSD 수량 보도", (
                ("대만 경제일보 12/2 모건스탠리 인용", STARMIND_BOARD_UDN_URL,
                 (("kyber galaxy",), ("四顆繪圖處理器", "4顆gpu", "四顆gpu"), ("兩顆cpu", "2顆cpu"),
                  ("16組socamm", "16組 socamm", "16個socamm"), ("四顆固態硬碟", "四個固態硬碟", "4顆ssd"),
                  ("18個運算托盤",), ("大摩", "摩根士丹利")),
                 "모건스탠리 공급망 조사 인용; 공식 부품 사양 아님"),
                ("경제일보 동일 기사 산업기술정보망 재게시", STARMIND_BOARD_IEK_URL,
                 (("kyber galaxy",), ("四顆繪圖處理器", "4顆gpu", "四顆gpu"), ("兩顆cpu", "2顆cpu"),
                  ("16組socamm", "16組 socamm", "16個socamm"), ("四顆固態硬碟", "四個固態硬碟", "4顆ssd"),
                  ("18個運算托盤",), ("大摩", "摩根士丹利")),
                 "동일 보도 대체 원문; 독립 조사 아님"),
                ("이코노미트리뷴 12/2", STARMIND_BOARD_KR_URL,
                 (("카이버 갤럭시",), ("컴퓨팅 보드",), ("gpu 4개",), ("cpu 2개",),
                  ("socamm 16개", "socamm) 16개"), ("ssd 4개", "ssd) 4개"), ("18개",), ("socamm 288개",), ("ssd 72개",)),
                 "업계 공급망 보도; 독립 계약 증거 아님"),
            )),
        ),
        "context_links": (
            ("12/1 엔비디아 공동설계 공식 발표", STARMIND_NVIDIA_URL),
            ("12/1 로이터 첫 발사 계획 보도", "https://www.reuters.com/business/media-telecom/nvidia-debuts-supercomputer-space-data-centers-amid-lawmakers-scrutiny-ceo-2026-12-01/"),
        ),
    },
)

GROUPS = {
    "glass": "삼성전기 유리기판 LOI·공정별 공급망",
    "hbm": "SK하이닉스 HBM4·삼성 온양 증설·8인치 공정 재편",
    "intel": "인텔 추론 GPU·국내 23개사·공유 메모리",
    "allocation": "엔비디아·비엔비디아 HBM4 공급 배분·고객별 가격",
    "financial": "SK하이닉스 지역별 매출·고객 집중도·설비투자·연구개발비",
    "cycle": "2027~2028 DRAM·NAND 공급과잉 전망 vs HBM 수요·고객 계약",
    "roadshow": "TrendForce 2026.11.18 로드쇼 — HBM4 가격·2027 수급·2028 증설 위험",
    "hybrid_equipment": "SK하이닉스 20단 HBM · 하이브리드 본더 검증·도입 단계",
    "nvidia_commitments": "엔비디아 공급·생산능력 약정 및 HBM4 수요 검증",
    "samsung_memory_lta": "삼성전자 메모리 장기계약·2029~2031 확인 단계",
    "citi_price_revision": "씨티 2027년 메모리 가격 전망·트렌드포스 반대 근거",
    "supplier_ownership": "삼성·SK 핵심 소부장 직접 인수 가능성·공식 계약 구분",
    "xian_nand_v9": "삼성 시안 X2 V9 낸드 생산능력·미국 장비 허가",
    "huawei_custom_hbm": "화웨이 맞춤형 HBM·중국 독자 메모리 기술 선행신호",
    "starmind_memory": "스타마인드 우주 데이터센터·HBM/LPDDR5X 수요",
}

def text_matches(body: str, required: tuple) -> bool:
    low = body.casefold()
    return all(any(term.casefold() in low for term in terms) for terms in required)

def fetch_article(url: str) -> str:
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (compatible; HBM-monitor/1.0)", "Accept-Language": "ko-KR,ko;q=0.8,en;q=0.7"}
    )
    with urllib.request.urlopen(req, timeout=13) as response:
        actual = response.geturl()
        host = (urlparse(actual).hostname or "").lower()
        expected = (urlparse(url).hostname or "").lower()
        def root(h):
            h = h.removeprefix("www.").removeprefix("ir.").removeprefix("biz.")
            return h
        if root(host) != root(expected):
            raise ValueError("publisher_host_changed")
        # Only this known conference document uses PDF text extraction.
        # Keep the existing HTML publisher path and its size limit unchanged.
        limit = 16_000_000 if url == HUAWEI_PROGRAM_URL else 2_500_000
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("oversize_publisher_page")
        encoding = response.headers.get_content_charset() or "utf-8"
    if url == HUAWEI_PROGRAM_URL:
        if not raw.startswith(b"%PDF"):
            raise ValueError("official_program_not_pdf")
        proc = subprocess.run(["pdftotext", "-layout", "-", "-"], input=raw,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              check=True, timeout=15)
        return re.sub(r"\s+", " ", proc.stdout.decode("utf-8", "replace")).strip()
    soup = BeautifulSoup(raw.decode(encoding, errors="replace"), "html.parser")
    for tag in soup.select("script, style, noscript, svg, nav, footer, header"):
        tag.decompose()
    for selector in ("#articleBody", "#newsEndContents", ".article_body", ".article-view", "article"):
        area = soup.select_one(selector)
        if area and len(area.get_text(" ", strip=True)) >= 160:
            return html.unescape(area.get_text(" ", strip=True))
    return html.unescape(soup.get_text(" ", strip=True))

def probe(report: dict, fetcher=fetch_article) -> tuple[dict | None, list[dict]]:
    if report.get("evidence_groups"):
        # A supplier-name correction needs an issuer product source AND distinct
        # independent customer-evaluation reporting for both equipment families.
        gaps, proven = [], []
        for lane, choices in report["evidence_groups"]:
            accepted = None
            for label, url, terms, lineage in choices:
                try:
                    body = fetcher(url)
                    if text_matches(body, terms):
                        accepted = (label, url, lineage)
                        break
                    gaps.append({"key": report["key"], "lane": lane, "origin": label,
                                 "status": "required_article_facts_not_verified"})
                except Exception as exc:
                    gaps.append({"key": report["key"], "lane": lane, "origin": label,
                                 "status": "source_unavailable", "error_type": type(exc).__name__})
            if accepted is None:
                gaps.append({"key": report["key"], "lane": lane, "status": "required_independent_evidence_missing"})
                return None, gaps
            proven.append(accepted)
        hosts = [(urlparse(item[1]).hostname or "").lower().removeprefix("www.") for item in proven]
        if len(set(hosts)) != len(proven):
            gaps.append({"key": report["key"], "status": "independent_publishers_insufficient"})
            return None, gaps
        label, url, lineage = proven[1]
        return {
            "key": report["key"], "group": report["group"], "label": report["label"],
            "date": report["date"], "facts": report["facts"], "caution": report["caution"],
            "source": url, "source_label": label, "lineage": lineage,
            "verified_kind": (
                "issuer_statement_verbatim_reprint_with_independent_press_not_contract"
                if report.get("group") == "nvidia_commitments"
                and "sec.gov" not in proven[0][1]
                else report.get("verified_kind", "multi_origin_reported_supplier_evaluation_not_new_contract")
            ),
            "verified_source_links": tuple((item[0], item[1]) for item in proven),
            "short_title": report.get("short_title"), "brief_facts": report.get("brief_facts"),
            "brief_caution": report.get("brief_caution"),
            "verified_source_caption": (
                "엔비디아 CFO 설명 동일 공시 재게시·독립 보도"
                if report.get("group") == "nvidia_commitments" and "sec.gov" not in proven[0][1]
                else report.get("verified_source_caption", "업체별 확인 근거")
            ),
            "context_links": report.get("context_links", ()),
        }, gaps
    gaps = []
    for label, url, lineage in report["sources"]:
        try:
            body = fetcher(url)
            if report.get("group") == "supplier_ownership" and len(body) < report.get("requires_source_text_chars", 0):
                gaps.append({"key": report["key"], "origin": label,
                             "status": "incomplete_publisher_body", "chars": len(body)})
                continue
            if not text_matches(body, report["need"]):
                gap = {"key": report["key"], "origin": label,
                       "status": "required_article_facts_not_verified"}
                if report.get("group") == "citi_price_revision":
                    # Record only expected missing tokens, never publisher body,
                    # credentials or user data. A partial page must not send.
                    low_body = body.casefold()
                    gap["missing_required"] = [
                        terms[0] for terms in report["need"]
                        if not any(term.casefold() in low_body for term in terms)
                    ]
                    gap["response_text_chars"] = len(body)
                gaps.append(gap)
                continue
            return {"key": report["key"], "group": report["group"], "label": report["label"],
                    "date": report["date"], "facts": report["facts"], "caution": report["caution"],
                    "source": url, "source_label": label, "lineage": lineage,
                    "verified_kind": "reported_not_issuer_confirmed",
                    "short_title": report.get("short_title"),
                    "brief_facts": report.get("brief_facts"),
                    "brief_caution": report.get("brief_caution"),
                    "context_links": report.get("context_links", ())}, gaps
        except Exception as exc:
            gaps.append({"key": report["key"], "origin": label,
                         "status": "source_unavailable", "error_type": type(exc).__name__})
    return None, gaps

def render_samsung_memory_lta(items: list[dict], checked_at: str) -> str:
    """Compact one-event Samsung LTA display; never remove underlying evidence or change the dedupe key."""
    parts = []
    for item in items:
        lines = [
            "<b>[HBM | 삼성 메모리 장기계약]</b>",
            "확인 " + html.escape(checked_at[:16].replace("T", " ")) + " KST",
            "<b>■ " + html.escape(item.get("short_title") or item["label"]) + "</b>",
        ]
        lines.extend("• " + html.escape(value) for value in
                     (item.get("brief_facts") or item["facts"]))
        lines.append("• 주의: " + html.escape(item.get("brief_caution") or item["caution"]))
        evidence = item.get("verified_source_links") or (
            (item.get("source_label", "기사"), item["source"]),)
        links = []
        for label, url in evidence:
            host = (urlparse(url).hostname or "").lower()
            if "news.samsung.com" in host:
                short = "삼성 실적"
            elif "yna.co.kr" in host:
                short = "컨퍼런스콜"
            elif "economytribune.co.kr" in host:
                short = "단독 원문"
            elif "wccftech.com" in host:
                short = "Wccftech(재인용)"
            else:
                short = label
            links.append('<a href="' + html.escape(url, quote=True) +
                         '">' + html.escape(short) + '</a>')
        # A verified reprint is NOT an original publisher fetch. Preserve the
        # original link separately and label the actual read path as a reprint.
        if not any("economytribune.co.kr" in (urlparse(url).hostname or "").lower()
                   for _, url in evidence):
            for label, url in item.get("context_links", ()):
                if "economytribune.co.kr" in (urlparse(url).hostname or "").lower():
                    links.append('<a href="' + html.escape(url, quote=True) +
                                 '">원문(직접 확인 전)</a>')
                    break
        lines.append("근거: " + " · ".join(links))
        parts.append("\n".join(lines))
    return ("\n\n" + BREAK + "\n\n").join(parts).strip() + ("\n" if parts else "")


def render_citi_price_revision(items: list[dict], checked_at: str) -> str:
    """Compact the Citi price-revision view only; keep sources and delivery dedupe unchanged."""
    pages = []
    for item in items:
        lines = [
            "<b>[HBM | 씨티 메모리 가격 전망]</b>",
            "확인 " + html.escape(checked_at[:16].replace("T", " ")) + " KST",
            "<b>■ " + html.escape(item.get("short_title") or item["label"]) + "</b>",
        ]
        lines.extend("• " + html.escape(fact) for fact in
                     (item.get("brief_facts") or item["facts"]))
        lines.append("• 주의: " + html.escape(item.get("brief_caution") or item["caution"]))
        source = item.get("source") or ""
        links = []
        if source:
            links.append('<a href="' + html.escape(source, quote=True) +
                         '">씨티 전망 전달문</a>')
        for label, url in item.get("context_links", ()):
            if "investing.com" in (urlparse(url).hostname or ""):
                short = "씨티 11/3"
            elif "trendforce.com" in (urlparse(url).hostname or ""):
                short = "트렌드포스 11/19"
            else:
                short = label
            links.append('<a href="' + html.escape(url, quote=True) +
                         '">' + html.escape(short) + '</a>')
        if links:
            lines.append("근거: " + " · ".join(links))
        pages.append("\n".join(lines))
    return ("\n\n" + BREAK + "\n\n").join(pages).strip() + ("\n" if pages else "")


def render_supplier_ownership(items: list[dict], checked_at: str) -> str:
    """One compact, evidence-linked supplier M&A *possibility* notice; no changes to collection or dedupe."""
    sections = []
    for item in items:
        lines = [
            "<b>[HBM | 삼성·SK 소부장 인수 가능성]</b>",
            "확인 " + html.escape(checked_at[:16].replace("T", " ")) + " KST",
            "<b>■ " + html.escape(item.get("short_title") or item["label"]) + "</b>",
        ]
        lines.extend("• " + html.escape(fact) for fact in
                     (item.get("brief_facts") or item["facts"]))
        lines.append("• 주의: " + html.escape(item.get("brief_caution") or item["caution"]))
        url = item.get("source") or ""
        if url:
            lines.append('원문: <a href="' + html.escape(url, quote=True) +
                         '">파이낸셜뉴스(11/23)</a>')
        sections.append("\n".join(lines))
    return ("\n\n" + BREAK + "\n\n").join(sections).strip() + ("\n" if sections else "")


def render_xian_nand_v9(items: list[dict], checked_at: str) -> str:
    """Compact V9 report only; newly reported 5만 is not a Samsung confirmed plan."""
    pages = []
    for item in items:
        lines = [
            "<b>[HBM | 삼성 시안 V9 낸드 증설]</b>",
            "확인 " + html.escape(checked_at[:16].replace("T", " ")) + " KST",
            "<b>■ " + html.escape(item.get("short_title") or item["label"]) + "</b>",
        ]
        lines.extend("• " + html.escape(x) for x in (item.get("brief_facts") or item["facts"]))
        lines.append("• 주의: " + html.escape(item.get("brief_caution") or item["caution"]))
        refs = item.get("verified_source_links") or (
            (item.get("source_label", "서울경제 기사"), item.get("source") or ""),)
        links = []
        for i, (label, url) in enumerate(refs):
            if not url:
                continue
            short = ("서울경제 11/23" if i == 0 else "로이터 10/21·삼성 입장")
            links.append('<a href="' + html.escape(url, quote=True) + '">' + short + '</a>')
        # Preserve the original link when Naver is the only accessible identical repost.
        if refs and "sedaily.com" not in (urlparse(refs[0][1]).hostname or "").lower():
            links.append('<a href="https://m.sedaily.com/article/20117864">서울경제 원문(재게시 확인)</a>')
        for label, url in item.get("context_links", ()):
            if "trendforce.com" in (urlparse(url).hostname or "").lower():
                links.append('<a href="' + html.escape(url, quote=True) + '">트렌드포스 11/19</a>')
                break
        if links:
            lines.append("근거: " + " · ".join(links))
        pages.append("\n".join(lines))
    return ("\n\n" + BREAK + "\n\n").join(pages).strip() + ("\n" if pages else "")


def render(group: str, items: list[dict], checked_at: str) -> str:
    """Readable, source-linked Telegram digest; keep all material facts visible.

    Break only at entire-event boundaries; never chop an item mid-sentence or
    silently truncate because the 4096-unit Telegram HTML limit is near.
    """
    if group == "samsung_memory_lta":
        return render_samsung_memory_lta(items, checked_at)
    if group == "citi_price_revision":
        return render_citi_price_revision(items, checked_at)
    if group == "supplier_ownership":
        return render_supplier_ownership(items, checked_at)
    if group == "xian_nand_v9":
        return render_xian_nand_v9(items, checked_at)
    if group == "nvidia_commitments":
        # Only the NVIDIA supply-commitment notice uses the compact display.
        header = ("<b>[HBM 감시 | 엔비디아 공급약정 변화]</b>\n"
                  f"확인 {html.escape(checked_at[:16].replace('T', ' '))} KST")
    else:
        header = ("<b>[HBM 기존 감시 | 중요 신규 변화]</b>\n"
                  f"<b>{html.escape(GROUPS[group])}</b>\n"
                  f"확인 {html.escape(checked_at[:16].replace('T', ' '))} KST · 전망/실적 단계 구분")
    sections = []
    for item in items:
        name = item.get("short_title") or item["label"]
        lines = [f"<b>■ {html.escape(name)}</b>"]
        if not item.get("brief_facts"):
            lines.append(f"• 최초 보도 {html.escape(item['date'])} · {html.escape(item['lineage'])}")
        lines.extend("• " + html.escape(line) for line in
                     (item.get("brief_facts") or item["facts"]))
        caution = item.get("brief_caution") or item["caution"]
        lines.append("• 주의: " + html.escape(caution))
        if item.get("verified_source_links"):
            lines.append("• " + item.get("verified_source_caption", "업체별 확인 근거") + ": " + " · ".join(
                f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
                for label, url in item["verified_source_links"]))
        else:
            lines.append(f'• <a href="{html.escape(item["source"], quote=True)}">근거 기사</a>'
                         f' ({html.escape(item["source_label"])})')
        if item.get("context_links"):
            related = " · ".join(
                f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
                for label, url in item["context_links"]
            )
            lines.append("• 비교 근거: " + related)
        sections.append("\n".join(lines))
    # The downstream currency guard may expand each USD price with KRW;
    # reserve room before GitHub's 3600-unit safe Telegram chunk limit.
    pages = []
    page = header
    for section in sections:
        candidate = page + "\n\n" + section
        if len(candidate.encode("utf-16-le")) // 2 > (3100 if group == "roadshow" else 2600) and page != header:
            pages.append(page)
            page = header + " · 계속\n\n" + section
        else:
            page = candidate
    if page != header:
        pages.append(page)
    return ("\n\n" + BREAK + "\n\n").join(pages).strip() + "\n"

def apply(previous: dict, checked_at: str, fetcher=fetch_article) -> tuple[dict, list[str], dict]:
    result = copy.deepcopy(previous)
    sub = result.get("hbm_material_event_watch") or {}
    existing = set(sub.get("seen_keys") or [])
    new = []
    gaps = []
    for report in REPORTS:
        if report["key"] in existing:
            continue
        if not set(report.get("requires_prior_keys") or ()) <= existing:
            continue
        # A publication scheduled in the future must not be fetched or sent.
        if date.fromisoformat(checked_at[:10]) < date.fromisoformat(report["date"]):
            continue
        if report.get("not_before_kst") and datetime.fromisoformat(checked_at) < datetime.fromisoformat(report["not_before_kst"]):
            continue
        if (date.fromisoformat(checked_at[:10]) - date.fromisoformat(report["date"])).days > report.get("max_age_days", MAX_AGE_DAYS):
            gaps.append({"key": report["key"], "status": "older_than_backfill_window"})
            continue
        obs, err = probe(report, fetcher)
        gaps.extend(err)
        if obs:
            new.append(obs)
            existing.add(obs["key"])
    result["hbm_material_event_watch"] = {
        "version": VERSION, "checked_at_kst": checked_at,
        "seen_keys": sorted(existing), "last_new_fact_keys": [x["key"] for x in new],
        "unconfirmed_source_count": len({x["key"] for x in gaps}),
        "unconfirmed_sources": gaps[-20:],
        "evidence_rule": "verified_publisher_body_reported_only_not_contract_or_company_yield",
    }
    if "hbm_price_volume" in sub:
        result["hbm_material_event_watch"]["hbm_price_volume"] = copy.deepcopy(sub["hbm_price_volume"])
    rendered = [render(group, [x for x in new if x["group"] == group], checked_at)
                for group in ("glass", "hbm", "intel", "allocation", "financial", "cycle", "roadshow", "hybrid_equipment", "nvidia_commitments", "samsung_memory_lta", "citi_price_revision", "supplier_ownership", "xian_nand_v9", "huawei_custom_hbm", "starmind_memory")
                if any(x["group"] == group for x in new)]
    audit = {"checked_at_kst": checked_at, "verified_events": len(new),
             "verified_keys": [x["key"] for x in new], "gaps": gaps[-20:],
             "durable_state_only_after_existing_hbm_delivery_receipt": True}
    return result, rendered, audit

# This additional scan stays inside the existing Rubin delivery transaction.
# No separate schedule or sender. Original publisher bodies only; RSS snippets
# and repeated conference titles cannot establish new measured performance.
HUAWEI_FOLLOWUP_QUERIES = (
    ("en", '(Huawei OR "Huawei Technologies" OR CXMT) ("custom HBM" OR "4096-DQ" OR "64-channel HBM") (ISSCC OR "hybrid bonding" OR bandwidth OR yield OR qualification OR production)'),
    ("ko", '(화웨이 OR 화웨이테크놀로지스 OR 창신메모리) (맞춤형 HBM OR 커스텀 HBM OR 4096 OR 4,096) (논문 OR 실측 OR 수율 OR 검증 OR 공급계약 OR 양산 OR 출하 OR 지연)'),
)
HUAWEI_PRIMARY_HOSTS = ("huawei.com", "ieee.org", "isscc.org")
HUAWEI_NEWS_HOSTS = ("thelec.net", "thelec.kr", "sisajournal-e.com", "ajupress.com", "pandaily.com",
                     "trendforce.com", "reuters.com", "eet-china.com", "etnews.com", "zdnet.co.kr",
                     "ithome.com", "digitimes.com", "businesskorea.co.kr")
HUAWEI_SCOPE = r"(?:custom(?:ized)?\s+hbm|chbm|맞춤형\s*hbm|커스텀\s*hbm|定制\s*hbm|4096[\s-]*dq|4,096[\s-]*dq)"
HUAWEI_NAME = r"(?:huawei|화웨이|华为|華為)"
HUAWEI_EXCLUDE = r"\b(?:not|no|unconfirmed|undisclosed|unknown|could|would|may|might|planned|plans?|expected|target|forecast|theoretical(?:ly)?|hypothetical|if|upcoming|scheduled|aims?|previously)\b|미확정|미공개|않았|아니다|예정|목표|전망|추정|가능성|이론상|가정|계획|예상|검토|预计|尚未|计划|理论"
HUAWEI_COMPETITOR = r"\b(?:samsung|micron|sk\s*hynix|hbm4e)\b|삼성전자|마이크론|SK하이닉스|하이닉스"
HUAWEI_METRICS = (
    ("bandwidth", "실측 대역폭", r"(?:measured|achieved|demonstrated|actual)\s+(?:memory\s+)?bandwidth\s*(?:of|at|:|=|was)?\s*(\d+(?:\.\d+)?)\s*(tb/s|gb/s|tbps|gbps)\b|(?:실측|측정|실제)\s*대역폭\s*(?:은|이|:|=)?\s*(\d+(?:\.\d+)?)\s*(tb/s|gb/s|tbps|gbps)\b"),
    ("pin_speed", "실측 핀당 속도", r"(?:measured|achieved|demonstrated|operating at)\s+(?:a\s+)?(?:data rate of\s+)?(\d+(?:\.\d+)?)\s*(gb/s/pin|gbps/pin|gbps per pin|gb/s per pin)\b|(?:실측|측정|실제)\s*핀당\s*(?:속도|전송속도)?\s*(?:은|이|:|=)?\s*(\d+(?:\.\d+)?)\s*(gbps|gb/s)\b"),
    ("capacity", "실제 연구 칩 용량", r"(?:measured|implemented|prototype|actual)\s+(?:memory\s+)?capacity\s*(?:of|:|=)?\s*(\d+(?:\.\d+)?)\s*(gb|tb)\b|(?:시제품|실제|구현된)\s*(?:메모리\s*)?용량\s*(?:은|이|:|=)?\s*(\d+(?:\.\d+)?)\s*(gb|tb)\b"),
    ("power", "실측 소비전력", r"(?:measured|actual)\s+power(?:\s+consumption)?\s*(?:of|at|:|=|was)?\s*(\d+(?:\.\d+)?)\s*(mw|w)\b|(?:실측|측정|실제)\s*(?:소비)?전력\s*(?:은|이|:|=)?\s*(\d+(?:\.\d+)?)\s*(mw|w)\b"),
    ("yield", "실측 수율(분모 원문 별도 확인)", r"(?:measured|actual|achieved)\s+(?:bonding\s+|production\s+|manufacturing\s+)?yield\s*(?:of|at|:|=|was)?\s*(\d+(?:\.\d+)?)\s*(%)|(?:실측|측정|실제)\s*(?:접합\s*|양산\s*)?수율\s*(?:은|이|:|=)?\s*(\d+(?:\.\d+)?)\s*(%)"),
)
HUAWEI_STAGES = (
    ("paper", "논문 전문 공개", r"\b(?:full paper (?:was |has been )?published|published (?:its |the )?full paper)\b|논문\s*전문(?:을|이)?\s*(?:공개했다|공개됐다|게재됐다)"),
    ("qualification", "고객 검증 완료", r"\b(?:completed customer qualification|passed customer qualification|customer qualification (?:was |has been )?completed)\b|고객\s*(?:검증|인증)(?:을|이)?\s*(?:완료했다|완료됐다|통과했다)"),
    ("production", "양산 개시", r"\b(?:began mass production|started mass production|entered mass production|mass production (?:has )?(?:begun|started))\b|양산(?:을|에)?\s*(?:시작했다|개시했다|돌입했다)"),
    ("shipment", "실제 출하 개시", r"\b(?:began shipments|started shipping|shipments (?:have )?(?:begun|started))\b|출하(?:를|가)?\s*(?:시작했다|개시했다|시작됐다)"),
    ("delay", "확인된 양산·검증 지연", r"\b(?:mass production|customer qualification|shipments)\s+(?:was|has been|have been)\s+delayed\b|(?:양산|고객\s*검증|출하)(?:이|가)?\s*(?:지연됐다|연기됐다)"),
)
HUAWEI_SUPPLIERS = (
    ("CXMT", r"\bcxmt\b|changxin memory|창신메모리|长鑫存储"),
    ("Tongfu", r"tongfu microelectronics|tongfu|통푸|통푸마이크로|通富微电"),
    ("SMIC", r"\bsmic\b|중신궈지|中芯国际"),
)

def huawei_host_kind(url: str) -> str:
    host = (urlparse(url).hostname or "").casefold().removeprefix("www.")
    for roots, kind in ((HUAWEI_PRIMARY_HOSTS, "official"), (HUAWEI_NEWS_HOSTS, "news")):
        if any(host == root or host.endswith("." + root) for root in roots):
            return kind
    return ""

def huawei_followup_facts(event: dict) -> list[tuple[str, str, str]]:
    """Extract conservative new facts with exact scope; no forward claims or comparison chips."""
    if event.get("article_fetch_succeeded") is not True or not event.get("direct_link"):
        return []
    if not huawei_host_kind(event["direct_link"]):
        return []
    body = str(event.get("official_article_text") or "")
    title = str(event.get("official_article_title") or "")
    if len(body.strip()) < 80:
        return []
    text = html.unescape(title + " " + body).casefold()
    if not re.search(HUAWEI_NAME, text) or not re.search(HUAWEI_SCOPE, text):
        return []
    if not (re.search(r"4,?096", text) or ("isscc" in text and "22.6" in text)):
        return []
    result = set()
    for clause in re.split(r"(?<!\d)\.(?!\d)|[。；;\n!?]+", title + "\n" + body):
        clause = re.sub(r"\s+", " ", html.unescape(clause)).strip().casefold()
        if not re.search(HUAWEI_SCOPE, clause) or not re.search(HUAWEI_NAME, clause):
            continue
        if re.search(HUAWEI_EXCLUDE, clause, re.I) or re.search(HUAWEI_COMPETITOR, clause, re.I):
            continue
        for key, label, pattern in HUAWEI_METRICS:
            values = set()
            for match in re.finditer(pattern, clause, re.I):
                a,unit,b,unit2 = match.groups()
                value = float(a or b)
                u = (unit or unit2).casefold()
                if not 0 < value or (key == "yield" and value > 100):
                    continue
                if key == "pin_speed":
                    u = "Gbps/핀"
                elif key == "bandwidth":
                    u = {"tb/s":"TB/s","gb/s":"GB/s","tbps":"Tbps","gbps":"Gbps"}[u]
                elif key in ("capacity", "power"):
                    u = {"gb":"GB","tb":"TB","mw":"mW","w":"W"}[u]
                values.add(f"{value:g}{u}")
            if len(values) == 1:
                result.add((key, label, next(iter(values))))
        for key, label, pattern in HUAWEI_STAGES:
            if re.search(pattern, clause, re.I):
                result.add((key, label, ""))
        if re.search(r"\b(?:signed|concluded|entered into)\s+(?:a\s+)?(?:binding\s+)?supply\s+(?:agreement|contract)\b|공급계약(?:을)?\s*체결했다", clause, re.I):
            for name, pattern in HUAWEI_SUPPLIERS:
                if re.search(pattern, clause, re.I):
                    result.add(("supplier_contract", "공급계약 체결 보도·당사자", name))
    # A report with two inconsistent values for the same metric is ambiguous.
    return sorted(fact for fact in result if sum(other[0] == fact[0] for other in result) == 1)

def huawei_followup_scan(state: dict, checked_at: str, read_feed, enrich_event) -> tuple[list[str], dict]:
    sub = state.get("hbm_material_event_watch") or {}
    seen = set(sub.get("seen_keys") or [])
    audit = {"checked_at_kst": checked_at, "feed_ok": 0, "feed_errors": 0,
             "body_errors": 0, "verified_keys": [], "held_candidates": 0}
    if HUAWEI_CHBM_KEY not in seen:
        return [], audit
    now = datetime.fromisoformat(checked_at)
    candidates = {}
    for lang, query in HUAWEI_FOLLOWUP_QUERIES:
        try:
            rows, errors = read_feed("huawei_custom_hbm_followup", query, lang)
            audit["feed_ok" if not errors else "feed_errors"] += 1
        except Exception:
            audit["feed_errors"] += 1
            continue
        for raw in rows:
            try:
                published = datetime.fromisoformat(raw["published_at_kst"])
                if not now - timedelta(days=14) <= published <= now or published.date() < date(2026,11,26):
                    continue
            except (ValueError, TypeError, KeyError):
                continue
            candidates.setdefault(raw.get("link") or raw["id"], raw)
    # Bounded follow-up work; the existing collector and other HBM routes
    # retain their runtime and delivery boundaries.
    proofs = {}
    for raw in sorted(candidates.values(), key=lambda v:v.get("published_at_kst",""), reverse=True)[:6]:
        try:
            enriched = enrich_event(raw)
            if not enriched.get("article_fetch_succeeded"):
                audit["body_errors"] += 1
                continue
            url = enriched.get("direct_link") or ""
            kind = huawei_host_kind(url)
            host = (urlparse(url).hostname or "").casefold().removeprefix("www.")
            if not kind:
                continue
            # Preserve common attributed wire/press origins, rather than
            # counting repeated republishers as independent confirmations.
            attribution = (str(enriched.get("origin_source") or "") + " " +
                           str(enriched.get("source") or "")).casefold()
            origin = "reuters" if "reuters" in attribution else host
            if "thelec" in attribution or "the elec" in attribution:
                origin = "thelec"
            for fact in huawei_followup_facts(enriched):
                proofs.setdefault(fact, {})[origin] = (url, kind, host)
        except Exception:
            audit["body_errors"] += 1
    observations = []
    for (axis, label, value), origins in sorted(proofs.items()):
        # Future state changes require an official source and separately
        # traceable corroboration. Keep press-only candidates retryable.
        if len(origins) < 2 or not any(p[1] == "official" for p in origins.values()) or len({p[2] for p in origins.values()}) < 2:
            audit["held_candidates"] += 1
            continue
        key = "huawei_chbm_followup|" + axis + "|" + value
        if key in seen:
            continue
        links = list(origins.values())
        observations.append({
            "key": key, "group": "huawei_custom_hbm", "label": label + (" " + value if value else ""),
            "date": checked_at[:10], "brief_facts": ("화웨이 4,096-DQ 맞춤형 HBM 후속 변화: " + label + (" " + value if value else "") + ".",
                       "연구 실측·고객 검증·양산·출하는 서로 다른 단계이며, HBM4와 동일 기준인지 원문 수치·분모 확인 필요."),
            "facts": (), "caution": "다른 제품 성능·비교치·이론 계산을 실제 화웨이 맞춤형 HBM 측정값으로 승격하지 않음.",
            "brief_caution": "단계별 확인; 수율·출하·매출·공급 규모는 별도 검증.",
            "verified_source_caption": "공식 원문·별도 확인 근거",
            "verified_source_links": tuple(("공식 원문" if kind == "official" else host, url) for url,kind,host in links),
        })
        seen.add(key)
        audit["verified_keys"].append(key)
    sub["seen_keys"] = sorted(seen)
    sub["last_new_fact_keys"] = list(sub.get("last_new_fact_keys") or []) + audit["verified_keys"]
    audit["status"] = ("lookup_failed" if not audit["feed_ok"] else
                       "partial" if audit["feed_errors"] or audit["body_errors"] or audit["held_candidates"] else "checked")
    sub["huawei_followup"] = audit
    state["hbm_material_event_watch"] = sub
    return ([render("huawei_custom_hbm", observations, checked_at)] if observations else []), audit

# Follow-up lane: only memory changes tied to Starmind/Kyber Galaxy.
# Keep the separate space-launch and optics watchers untouched.
STARMIND_FOLLOWUP_QUERIES = (
    ("en", '("Starmind" OR "Kyber Galaxy") (HBM OR HBM4 OR LPDDR5X OR NAND OR memory OR SOCAMM OR SOCAMM2 OR SSD) (capacity OR stack OR supplier OR qualification OR contract OR shipment OR production OR delay) when:14d'),
    ("ko", '(스타마인드 OR "카이버 갤럭시") (HBM OR 고대역폭메모리 OR LPDDR5X OR 낸드 OR 메모리 OR SOCAMM OR SOCAMM2 OR 소캠 OR SSD) (탑재 OR 용량 OR 공급계약 OR 검증 OR 양산 OR 출하 OR 지연) when:14d'),
    ("en", '("Kyber Galaxy" OR "Starmind") (SOCAMM OR SOCAMM2 OR SSD OR "compute board" OR "compute blade") (modules OR specification OR capacity OR supplier OR qualification OR delivery OR contract) when:14d'),
    ("ko", '(스타마인드 OR "카이버 갤럭시") (SOCAMM OR SOCAMM2 OR 소캠 OR SSD OR 솔리드스테이트드라이브) (연산보드 OR 컴퓨팅보드 OR 모듈 OR 사양 OR 공급 OR 납품 OR 승인) when:14d'),
)
STARMIND_PRIMARY_HOSTS = ("nvidia.com","spacex.com","samsung.com","skhynix.com","skhynix.co.kr","micron.com")
STARMIND_NEWS_HOSTS = ("chosun.com","mt.co.kr","yna.co.kr","reuters.com","thelec.kr","thelec.net","trendforce.com","etnews.com","hankyung.com","digitimes.com","digitimes.com.tw","zdnet.co.kr")
STARMIND_SCOPE = r"\bstarmind\b|\bkyber\s+galaxy\b|스타마인드|카이버\s*갤럭시"
STARMIND_MEMORY = r"\bhbm(?:[3456]e?)?\b|고대역폭\s*메모리|\blpddr5x\b|\bnand\b|낸드|\bsocamm2?\b|소캠|\b(?:e?ssd)s?\b|solid[- ]state\s+drive|솔리드\s*스테이트\s*드라이브"
STARMIND_UNCERTAIN = r"\b(?:not|no|may|might|could|would|expected|forecast|planned|plans?|target|theoretical|hypothetical|assuming|estimate[ds]?|up to|rumou?r|unconfirmed|undisclosed|if|previously|terrestrial|ground-based|ground-use)\b|미확정|미공개|않았|아니다|예정|목표|전망|추정|가정|이론|가능성|검토|지상용"
STARMIND_SUPPLIERS = (
    ("Samsung",r"\bsamsung(?: electronics)?\b|삼성전자"),
    ("SK hynix",r"\bsk[\s-]*hynix\b|sk하이닉스|SK하이닉스"),
    ("Micron",r"\bmicron\b|마이크론"),
)
STARMIND_MILESTONES = (
    ("signed_supply", "메모리 공급계약 체결", r"\b(?:signed|concluded|entered into)\s+(?:a\s+)?(?:binding\s+)?(?:hbm4?\s+|memory\s+)?supply\s+(?:agreement|contract)\b|공급\s*계약(?:을)?\s*체결했다"),
    ("qualification", "메모리 고객 검증 완료", r"\b(?:completed|passed)\s+(?:customer\s+|space\s+|radiation\s+)?qualification\b|(?:고객\s*검증|신뢰성\s*검증|인증)(?:을|이)?\s*(?:완료했다|완료됐다|통과했다)"),
    ("shipment", "메모리 실제 출하 개시", r"\b(?:began shipments|started shipping|shipments (?:have )?(?:begun|started))\b|출하(?:를|가)?\s*(?:시작했다|개시했다|시작됐다)"),
    ("delay", "메모리 검증·출하 지연", r"\b(?:qualification|shipments|mass production)\s+(?:was|has been|have been)\s+delayed\b|(?:검증|출하|양산)(?:이|가)?\s*(?:지연됐다|연기됐다)"),
)
def _starmind_source_kind(url: str) -> str:
    host = (urlparse(url).hostname or "").casefold().removeprefix("www.")
    if urlparse(url).scheme != "https":
        return ""
    for roots, kind in ((STARMIND_PRIMARY_HOSTS,"official"),(STARMIND_NEWS_HOSTS,"news")):
        if any(host == root or host.endswith("."+root) for root in roots):
            return kind
    return ""

def starmind_memory_facts(event: dict) -> list[tuple[str,str,str]]:
    """Extract exact, same-clause memory-specific changes, not scenario arithmetic."""
    url = str(event.get("direct_link") or "")
    if event.get("article_fetch_succeeded") is not True or not _starmind_source_kind(url):
        return []
    body = str(event.get("official_article_text") or "")
    if len(body.strip()) < 80:
        return []
    result = set()
    for clause in re.split(r"(?<!\d)\.(?!\d)|[。；;\n!?]+", html.unescape(body)):
        c = re.sub(r"\s+"," ",clause).strip().casefold()
        if not re.search(STARMIND_SCOPE,c,re.I) or not re.search(STARMIND_MEMORY,c,re.I):
            continue
        if re.search(STARMIND_UNCERTAIN,c,re.I):
            continue
        # Numbers must be explicitly per GPU, not a satellite fleet or stack count.
        for match in re.finditer(r"\b(\d{2,4})\s*gb\s+(?:of\s+)?hbm(?:[3456]e?)?\s+(?:memory\s+)?per\s+gpu\b|gpu\s*(?:당|한\s*개당)\s*hbm(?:[3456]e?)?\s*(\d{2,4})\s*gb",c,re.I):
            value = int(match.group(1) or match.group(2))
            if 16 <= value <= 4096:
                result.add(("hbm_capacity","우주 플랫폼 GPU당 HBM 명시 용량",f"{value}GB"))
        # Require explicit per-board quantity, not a fleet or system total.
        board = r"(?:compute|computing)\s+(?:board|blade)|(?:연산|컴퓨팅)\s*(?:보드|블레이드)"
        for axis,label,component in (
            ("socamm_per_board","연산 보드당 SOCAMM 명시 수량",r"socamm2?|소캠"),
            ("ssd_per_board","연산 보드당 SSD 명시 수량",r"e?ssds?|솔리드\s*스테이트\s*드라이브"),
        ):
            pattern=(
                rf"\b(\d{{1,3}})\s*(?:개의?\s*)?(?:{component})\s*(?:modules?|drives?|개|모듈)?\s+(?:per|on each)\s+(?:{board})"
                rf"|(?:{board})\s*(?:당|마다|each)?\s*(?:has|contains|integrates|includes|탑재|구성)?\s*(?:{component})\s*(\d{{1,3}})\s*(?:개|modules?|drives?)"
            )
            for match in re.finditer(pattern,c,re.I):
                value=int(match.group(1) or match.group(2))
                if 1<=value<=256:
                    result.add((axis,label,f"{value}개"))
        suppliers = [name for name,pattern in STARMIND_SUPPLIERS if re.search(pattern,c,re.I)]
        # A comparison or several suppliers in one clause cannot prove allocation.
        if len(suppliers) != 1:
            continue
        families=[]
        if re.search(r"\bhbm(?:[3456]e?)?\b|고대역폭\s*메모리",c,re.I):families.append(("",""))
        if re.search(r"\bsocamm2?\b|소캠",c,re.I):families.append(("socamm_","SOCAMM "))
        elif re.search(r"\blpddr5x\b",c,re.I):families.append(("lpddr5x_","LPDDR5X "))
        if re.search(r"\b(?:e?ssd)s?\b|solid[- ]state\s+drive|솔리드\s*스테이트\s*드라이브",c,re.I):families.append(("ssd_","SSD "))
        elif re.search(r"\bnand\b|낸드",c,re.I):families.append(("nand_","낸드 "))
        if len(families)!=1:
            continue
        prefix,product=families[0]
        for axis,label,pattern in STARMIND_MILESTONES:
            if re.search(pattern,c,re.I):
                result.add((prefix+axis,product+label,suppliers[0]))
    return sorted(fact for fact in result
                  if fact[0] not in {"hbm_capacity","socamm_per_board","ssd_per_board"} or sum(other[0] == fact[0] for other in result)==1)

def starmind_memory_followup(state: dict, checked_at: str, read_feed, enrich_event) -> tuple[list[str],dict]:
    sub = state.get("hbm_material_event_watch") or {}
    seen = set(sub.get("seen_keys") or [])
    audit = {"checked_at_kst":checked_at,"feed_ok":0,"feed_errors":0,"body_errors":0,
             "held_candidates":0,"verified_keys":[]}
    if not {STARMIND_PLATFORM_KEY,STARMIND_DEMAND_KEY} & seen:
        return [],audit
    now = datetime.fromisoformat(checked_at)
    rows = {}
    for lang,query in STARMIND_FOLLOWUP_QUERIES:
        try:
            candidates,errors = read_feed("starmind_memory_followup",query,lang)
            audit["feed_errors" if errors else "feed_ok"] += 1
        except Exception:
            audit["feed_errors"] += 1
            continue
        for raw in candidates:
            try:
                published = datetime.fromisoformat(raw["published_at_kst"])
                if not now-timedelta(days=14) <= published <= now or published.date() < date(2026,12,1):
                    continue
            except (KeyError,ValueError,TypeError):
                continue
            rows.setdefault(raw.get("link") or raw.get("id"),raw)
    proofs = {}
    # Bounded network work; publisher diversity prevents reprints crowding out evidence.
    ranked=sorted(rows.values(),key=lambda x:x.get("published_at_kst",""),reverse=True)
    first,rest=[],[]
    publishers=set()
    for raw in ranked:
        origin=str(raw.get("source") or urlparse(raw.get("link") or "").hostname or raw.get("id") or "").casefold()
        if origin in publishers:rest.append(raw)
        else:first.append(raw);publishers.add(origin)
    audit["unique_candidates"]=len(ranked)
    chosen=(first+rest)[:6]
    audit["attempted_bodies"]=len(chosen)
    for raw in chosen:
        try:
            e = enrich_event(raw)
            if e.get("article_fetch_succeeded") is not True:
                audit["body_errors"] += 1
                continue
            url = e.get("direct_link") or ""
            kind = _starmind_source_kind(url)
            if not kind:
                continue
            host = (urlparse(url).hostname or "").casefold().removeprefix("www.")
            origin = host
            attribution = (str(e.get("origin_source") or "")+" "+str(e.get("source") or "")).casefold()
            if kind == "news":
                if "reuters" in attribution:
                    origin = "reuters"
                elif "chosun" in host or "조선" in attribution:
                    origin = "chosun"
            else:
                origin = next((root for root in STARMIND_PRIMARY_HOSTS if host==root or host.endswith("."+root)),host)
            for fact in starmind_memory_facts(e):
                proofs.setdefault(fact,{})[origin]=(url,kind,host)
        except Exception:
            audit["body_errors"] += 1
    observations=[]
    for (axis,label,value),origins in sorted(proofs.items()):
        values=list(origins.values())
        # A secondary report or a duplicate press release cannot become a contract.
        if not any(v[1]=="official" for v in values) or not any(v[1]=="news" for v in values) or len(origins)<2:
            audit["held_candidates"] += 1
            continue
        key="starmind_memory_followup|"+axis+"|"+value
        if key in seen:
            continue
        observations.append({"key":key,"group":"starmind_memory","label":label+" "+value,
                             "date":checked_at[:10],"brief_facts":("스타마인드/Kyber Galaxy 후속: "+label+" "+value+".",
                                 "공식 원문과 별도 취재에서 같은 범위 확인. 제품 사양·검증·계약·출하를 별개로 관리."),
                             "facts":(),"caution":"위성 전체 배치 규모와 실제 메모리 공급 물량·단가·매출은 별도.",
                             "verified_source_caption":"공식 원문·별도 보도",
                             "verified_source_links":tuple(("공식 원문" if kind=="official" else host,url) for url,kind,host in values)})
        seen.add(key)
        audit["verified_keys"].append(key)
    sub["seen_keys"]=sorted(seen)
    sub["last_new_fact_keys"]=list(sub.get("last_new_fact_keys") or [])+audit["verified_keys"]
    audit["status"]=("lookup_failed" if not audit["feed_ok"] else
                     "partial" if audit["feed_errors"] or audit["body_errors"] or audit["held_candidates"] or len(rows)>6
                     else "checked")
    sub["starmind_memory_followup"]=audit
    state["hbm_material_event_watch"]=sub
    return ([render("starmind_memory",observations,checked_at)] if observations else []),audit


# HBM price versus actual purchasing and capacity-saving decisions.
# This is a narrow, evidence-graded lane of the existing Rubin transaction.
# No new schedule, bot, direct send, or change to the common delivery journal.
PV_STATE = "hbm_price_volume"
PV_START = date(2026, 12, 4)
PV_HEADER = "HBM 가격·실제 구매량"
PV_QUERIES = (
    ("en", 'HBM (orders OR "purchase volume" OR "contracted volume" OR "bit shipments" OR "capacity per GPU" OR "KV cache" OR "8-Hi") (Samsung OR "SK hynix" OR Micron OR NVIDIA OR AMD OR Google OR AWS OR Broadcom OR TrendForce) when:14d'),
    ("ko", 'HBM (주문 OR 구매물량 OR 공급계약 OR 비트출하 OR 탑재용량 OR 8단 OR 오프로드 OR 단가) (삼성전자 OR SK하이닉스 OR 마이크론 OR 엔비디아 OR AMD OR 구글 OR 아마존 OR 브로드컴 OR 트렌드포스) when:14d'),
)
PV_ACTORS = (
    ("삼성전자",r"\bsamsung(?: electronics)?\b|삼성전자","supplier"),
    ("SK하이닉스",r"\bsk[\s-]*hynix\b|sk하이닉스","supplier"),
    ("마이크론",r"\bmicron\b|마이크론","supplier"),
    ("엔비디아",r"\bnvidia\b|엔비디아","buyer"),
    ("AMD",r"\bamd\b","buyer"),
    ("구글",r"\bgoogle\b|구글","buyer"),
    ("아마존",r"\b(?:aws|amazon)\b|아마존","buyer"),
    ("브로드컴",r"\bbroadcom\b|브로드컴","buyer"),
    ("마이크로소프트",r"\bmicrosoft\b|마이크로소프트","buyer"),
    ("메타",r"\bmeta\b|메타","buyer"),
    ("트렌드포스 산업 전망",r"\btrendforce\b|트렌드포스","research"),
)
PV_OFFICIAL = ("samsung.com","skhynix.com","skhynix.co.kr","micron.com","micron.gcs-web.com","nvidia.com","amd.com","google.com","aboutamazon.com","amazon.com","broadcom.com","microsoft.com","meta.com")
PV_RESEARCH = ("trendforce.com",)
PV_PRESS = ("reuters.com","yna.co.kr","chosun.com","hankyung.com","mk.co.kr","mt.co.kr","thelec.net","thelec.kr","digitimes.com","digitimes.com.tw","etnews.com","newspim.com","edaily.co.kr","zdnet.co.kr","businesskorea.co.kr")
PV_FORECAST = r"\b(?:expected|expects?|forecast(?:s|ed)?|project(?:s|ed)?|estimat(?:e|es|ed)|plans?|planned|planning|targets?|considering|could|may|might|would)\b|전망|예상|추정|계획|목표|검토|가능성"
PV_NEGATIVE = r"\b(?:not|no|unconfirmed|rumou?r|hypothetical|assuming|theoretical|denied)\b|미확인|미공개|아니다|않았|부인|가정|이론"
PV_UP = r"\b(?:increased|raised|expanded|grew|rise|rising|increase|up|higher|boosted|more)\b|증가|확대|상향|인상"
PV_DOWN = r"\b(?:reduced|cut|declined|decreased|fell|fall|down|lower|reduction|decrease)\b|감소|축소|하향|인하"
PV_FLAT = r"\b(?:maintained|unchanged|kept|retained)\b|유지|동결"
PV_ORDER = r"\b(?:orders?|order volume|purchase volume|purchase commitments?|contracted volumes?|committed volumes?|minimum purchase)\b|주문|구매\s*물량|발주|계약\s*물량|최소\s*구매"
PV_ACTUAL = r"\b(?:increased|raised|expanded|grew|reduced|cut|declined|decreased|fell|maintained|kept|retained|unchanged|signed|contracted|committed|cancelled|canceled|began|shipped|completed|requested|adopted|deployed|implemented|enabled)\b|늘렸|증가했다|확대했다|줄였|감소했다|축소했다|유지했다|유지됐|체결했|확정했|취소했|출하했|요청했|도입했|적용했|완료했"
PV_PRICE_LABELS = {"asp_yoy":"혼합 평균판매단가 전년비", "unit_price_yoy":"동일 규격 단가 전년비"}
PV_AXIS_LABELS = {
    **PV_PRICE_LABELS, "orders":"구매·주문 물량", "minimum_volume":"최소 구매약정",
    "request":"추가 공급 요청", "bit_shipments":"HBM 비트 출하", "accelerators":"가속기 출하",
    "capacity":"가속기당 HBM 용량", "stack":"HBM 적층", "offload":"메모리 절약 기술 적용",
}
PV_STAGE_LABELS = {"forecast":"전망·검토/계획", "actual":"실제 발생에 관한 회사 발표",
                   "contract":"확정 구매약정에 관한 회사 발표", "request":"추가 요청(계약 아님)"}


def _pv_source(url):
    parsed=urlparse(url)
    host=(parsed.hostname or "").lower().removeprefix("www.")
    if parsed.scheme!="https":
        return "", ""
    for roots,kind in ((PV_OFFICIAL,"official"),(PV_RESEARCH,"research"),(PV_PRESS,"news")):
        for root in roots:
            if host==root or host.endswith("."+root):
                return ("chosun" if root=="chosun.com" else root),kind
    return "", ""


def _pv_scope(clause):
    actors=[(label,role) for label,pattern,role in PV_ACTORS if re.search(pattern,clause,re.I)]
    if not actors:
        return None
    named=[(n,k) for n,k in actors if k!="research"]
    if named:
        actors=named
    if len(actors)>2 or (len(actors)==2 and {k for _,k in actors}!={"supplier","buyer"}):
        return None
    years=set(re.findall(r"(?<!\d)(20(?:2[6-9]|3[0-5]))(?:년|\b)",clause))
    if len(years)!=1:
        return None
    products=set(re.findall(r"(?<![a-z0-9])hbm(?:[3456]e?)?(?![a-z0-9])",clause,re.I))
    specific=products-{"hbm"}
    if len(specific)>1 or not products:
        return None
    product=next(iter(specific or products)).upper()
    models=[]
    for name,pat in (("Rubin Ultra",r"\brubin\s+ultra\b|루빈\s*울트라"),
                     ("Rubin",r"\brubin\b|루빈"),("MI450",r"\bmi450\b"),
                     ("TPU",r"\btpu\b"),("Trainium",r"\btrainium\b")):
        if re.search(pat,clause,re.I) and not (name=="Rubin" and "Rubin Ultra" in models):
            models.append(name)
    if len(models)>1:
        return None
    owner=" / ".join(n for n,k in sorted(actors,key=lambda x:x[1]!="supplier"))
    return owner,product,next(iter(years)),models[0] if models else ""


def _pv_direction(text):
    up=bool(re.search(PV_UP,text,re.I))
    down=bool(re.search(PV_DOWN,text,re.I))
    flat=bool(re.search(PV_FLAT,text,re.I))
    if sum((up,down,flat))!=1:
        return ""
    return "up" if up else "down" if down else "flat"


def price_volume_facts(event):
    """Return only same-clause named actor/product/year facts from a fetched body.

    Deliberately leave unclear units, mixed populations and unresolved stages
    unclassified. A forecast is never an actual contract, order or shipment.
    """
    if event.get("article_fetch_succeeded") is not True or not _pv_source(event.get("direct_link") or "")[0]:
        return []
    body=str(event.get("official_article_text") or "")
    if len(body.strip())<80:
        return []
    facts=set()
    for raw in re.split(r"(?<!\d)\.(?!\d)|[。；;\n!?]+",html.unescape(body)):
        c=re.sub(r"\s+"," ",raw).strip().casefold()
        scope=_pv_scope(c)
        if not scope or re.search(PV_NEGATIVE,c,re.I):
            continue
        forecast=bool(re.search(PV_FORECAST,c,re.I))
        stage="forecast" if forecast else "actual"
        actual=bool(re.search(PV_ACTUAL,c,re.I))
        direction=_pv_direction(c)
        pcts=re.findall(r"(?<![\d.])([+-]?\d+(?:\.\d+)?)\s*%",c)
        pct=""
        if len(pcts)==1 and direction in ("up","down"):
            v=abs(float(pcts[0]))
            if 0<v<=1000 and (direction!="down" or v<=100):
                pct=("+" if direction=="up" else "-")+f"{v:g}%"
        def add(axis,value,kind=stage):
            facts.add((*scope,axis,kind,value))
        # Price: an explicitly defined YOY basis; no price/volume percent mixing.
        is_price=bool(re.search(r"\b(?:asp|average selling price|unit price|contract price|prices?|pricing)\b|가격|단가",c,re.I))
        is_order=bool(re.search(PV_ORDER,c,re.I))
        if is_price and not is_order and pct and re.search(r"\byoy\b|year.over.year|전년\s*대비",c,re.I) and (forecast or actual):
            if re.search(r"\b(?:blended asp|blended average selling price)\b|혼합\s*평균\s*판매\s*단가|제품\s*구성.*평균\s*판매\s*단가",c,re.I):
                add("asp_yoy",pct)
            elif re.search(r"\b(?:same.spec|like.for.like|same specification)\b|동일\s*(?:규격|제품)",c,re.I):
                add("unit_price_yoy",pct)
        # Only a named purchaser/supplier statement; capacity speculation is separate.
        if is_order and not is_price and (actual or forecast):
            if re.search(r"\b(?:cancelled|canceled)\b|취소했|취소됐다",c,re.I):
                add("orders","취소"+(" "+pct if pct else ""))
            elif direction:
                add("orders",pct or {"up":"증가(증감률 미공개)","down":"감소(증감률 미공개)","flat":"유지(수치 미공개)"}[direction])
        if not forecast and re.search(r"\b(?:signed|contracted|committed)\b|체결했|확정했",c,re.I):
            if re.search(r"\bminimum purchase\b|최소\s*구매",c,re.I):
                q=re.search(r"(?<![\d.])(\d[\d,]*(?:\.\d+)?)\s*(million|billion|만|억)?\s*(?:hbm(?:[3456]e?)?\s*)?(stacks?|gb|tb|기가바이트|스택|개)\b",c,re.I)
                if q:
                    unit={"gb":"GB","tb":"TB","stack":"스택","stacks":"스택","기가바이트":"GB"}.get(q[3],q[3])
                    mag={"million":"백만","billion":"십억"}.get(q[2],q[2] or "")
                    add("minimum_volume",q[1]+mag+unit,"contract")
        if not forecast and re.search(r"\brequested additional (?:hbm(?:[3456]e?)?\s+)?(?:supply|volume|orders?)\b|추가\s*(?:공급|물량).{0,12}?요청했",c,re.I):
            add("request","추가 공급 요청","request")
        if not is_price and not is_order and pct and (forecast or actual):
            if re.search(r"\b(?:hbm(?:[3456]e?)?\s+)?bit shipments\b|비트\s*출하",c,re.I):
                add("bit_shipments",pct)
            elif re.search(r"\b(?:gpu|accelerator|asic)\s+shipments\b|(?:가속기|gpu|asic)\s*출하",c,re.I):
                add("accelerators",pct)
        # Explicit old→new per-chip capacity only. No inference from stacking.
        if re.search(r"\bper\s+(?:gpu|accelerator|asic|chip)\b|(?:gpu|가속기|칩|asic)\s*당",c,re.I) and (forecast or actual or "→" in c):
            q=re.search(r"(?:from\s+|기존\s*)?(\d{2,4})\s*gb\s*(?:to|→|에서)\s*(\d{2,4})\s*gb(?![a-z0-9])",c,re.I)
            if q and 16<=int(q[1])<=4096 and 16<=int(q[2])<=4096 and q[1]!=q[2]:
                add("capacity",f"{int(q[1])}GB→{int(q[2])}GB", "forecast" if forecast else "actual" if actual else "forecast")
        if (forecast or actual) and not is_price:
            q=re.search(r"(?<!\d)(8|12|16|20)\s*(?:-\s*hi|hi|단)\s*(?:to|→|에서)\s*(8|12|16|20)\s*(?:-\s*hi|hi|단)",c,re.I)
            if q and q[1]!=q[2]:
                add("stack",f"{q[1]}단→{q[2]}단")
        if re.search(r"kv\s*cache|kv\s*캐시",c,re.I) and re.search(r"offload|오프로드|압축",c,re.I) and re.search(r"\b(?:adopted|deployed|implemented|enabled)\b|도입했|적용했",c,re.I) and not forecast:
            tiers=[]
            if re.search(r"\b(?:ssd|nand)\b|낸드",c,re.I): tiers.append("SSD/낸드")
            if re.search(r"\b(?:dram|ddr5|lpddr5x)\b|d램|디램",c,re.I): tiers.append("D램")
            if len(tiers)==1:
                add("offload","KV 캐시 "+tiers[0]+" 이동·적용(절감량 미공개)")
    return sorted(f for f in facts if sum(x[:-1]==f[:-1] for x in facts)==1)


def _pv_report(scope, changed, observations, checked_at):
    who,product,year,model=scope
    keyprefix="|".join(scope)+"|"
    related=[v for k,v in observations.items() if k.startswith(keyprefix)]
    prices=[x for x in related if x["axis"] in PV_PRICE_LABELS]
    # A prior dated price context may be shown only for the identical scope.
    price=max(prices,key=lambda x:x["published_at_kst"],default=None)
    lines=[f"<b>[{PV_HEADER}] {html.escape(who)} · {product} · {year}년"+(" · "+html.escape(model) if model else "")+"</b>",
           "조회 "+html.escape(checked_at[:16].replace("T"," "))+" KST"]
    if price:
        lines.append("• 가격: "+html.escape(price["value"])+" | "+PV_AXIS_LABELS[price["axis"]]+" · "+PV_STAGE_LABELS[price["stage"]]+" · "+price["published_at_kst"][:10])
    else:
        lines.append("• 가격: 동일 고객·제품·기간 수치 미공개 | 업계 전망을 개별 계약가로 대입하지 않음")
    for old,new in changed:
        axis=new["axis"]
        label=PV_AXIS_LABELS[axis]
        card_label="주문·물량" if axis in ("orders","minimum_volume","request","bit_shipments","accelerators") else "메모리 절약"
        value=(old["value"]+" → " if old else "")+new["value"]
        lines.append("• "+card_label+": "+html.escape(value)+" | "+label+" · "+PV_STAGE_LABELS[new["stage"]]+" · "+new["published_at_kst"][:10])
        if axis=="capacity":
            a,b=(int(x) for x in re.findall(r"(\d+)GB",new["value"]))
            lines.append(f"• 보조 계산: 칩당 용량 {(b/a-1)*100:+.1f}% · 동일 HBM 총용량을 유지하려면 가속기 수 {(a/b-1)*100:+.1f}%. 실제 출하 전망 아님.")
    # Never infer demand from a lower capacity or a higher price alone.
    lines.extend(("• 해석: 가격 인상 수용 여부는 구매량·최소 구매약정·취소와 실제 출하를 함께 확인. 가속기당 용량 감소와 전체 비트 수요 감소는 다름.",
                  "• 손익: 같은 단위 기준 매출=실제 인식 물량×평균판매단가. 이익·수율·원가·제품 구성·현금 회수는 별도.",
                  "• 위험: 고객의 주문 축소·연기, 저용량 설계, 대체 저장 계층, 가격 재협상. 미공개 구매량은 0으로 기록하지 않음."))
    sources=[]
    for x in ([price] if price else [])+[n for _,n in changed]:
        for src in x["sources"]:
            if src not in sources:
                sources.append(src)
    for label,url in sources:
        lines.append(f'• <a href="{html.escape(url,quote=True)}">{html.escape(label)}</a>')
    return "\n".join(lines)


def price_volume_scan(state, checked_at, read_feed, enrich_event):
    """New meaningful volume/specification changes only; prices alone are context."""
    import hashlib
    import time
    sub=state.get("hbm_material_event_watch") or {}
    track=copy.deepcopy(sub.get(PV_STATE) or {})
    obs=track.get("observations") or {}
    seen=set(sub.get("seen_keys") or [])
    now=datetime.fromisoformat(checked_at)
    audit={"checked_at_kst":checked_at,"feed_ok":0,"feed_errors":0,"body_errors":0,"held_candidates":0,"verified_keys":[]}
    started=time.monotonic()
    rows={}
    for lang,query in PV_QUERIES:
        try:
            candidates,errors=read_feed("hbm_price_volume_followup",query,lang)
            audit["feed_errors" if errors else "feed_ok"]+=1
        except Exception:
            audit["feed_errors"]+=1
            continue
        for raw in candidates:
            try:
                published=datetime.fromisoformat(raw["published_at_kst"])
                if not now-timedelta(days=14)<=published<=now:
                    continue
            except (KeyError,TypeError,ValueError):
                continue
            rows.setdefault(raw.get("link") or raw.get("id"),raw)
    def rank(raw):
        s=str(raw.get("source") or "").casefold()
        direct=any(x in s for x in ("nvidia","samsung","sk hynix","micron","amd","google","amazon","trendforce","삼성전자","하이닉스","엔비디아"))
        return direct,raw.get("published_at_kst","")
    # Check both likely first-party and other publishers; bounded network budget.
    ordered=sorted(rows.values(),key=rank,reverse=True)
    first=ordered[:4]
    second=sorted((x for x in ordered if x not in first),key=lambda x:x.get("published_at_kst",""),reverse=True)[:4]
    proofs={}
    count=0
    for raw in first+second:
        if time.monotonic()-started>85:
            break
        count+=1
        try:
            event=enrich_event(raw)
            if event.get("article_fetch_succeeded") is not True:
                audit["body_errors"]+=1
                continue
            url=event.get("direct_link") or ""
            origin,kind=_pv_source(url)
            if not origin:
                continue
            attribution=(str(event.get("origin_source") or "")+" "+str(event.get("source") or "")).casefold()
            if kind=="news" and "reuters" in attribution:
                origin="reuters.com"
            for fact in price_volume_facts(event):
                proofs.setdefault(fact,{})[origin]=(url,kind,raw["published_at_kst"])
        except Exception:
            audit["body_errors"]+=1
    verified=[]
    for fact,origins in proofs.items():
        kind=fact[-2]
        values=list(origins.values())
        prim=[x for x in values if x[1]=="official" or (kind=="forecast" and x[1]=="research")]
        press=[x for x in values if x[1]=="news"]
        if not prim or not press or len(origins)<2:
            audit["held_candidates"]+=1
            continue
        source=max(prim,key=lambda x:x[2])
        # Require a reasonably contemporaneous corroboration, not an old relay.
        if not any(abs((datetime.fromisoformat(x[2])-datetime.fromisoformat(source[2])).total_seconds())<=7*86400 for x in press):
            audit["held_candidates"]+=1
            continue
        verified.append((fact,source[2],[["공식/발행사 원문",source[0]],["별도 보도",max(press,key=lambda x:x[2])[0]]]))
    latest={}
    for fact,published,links in verified:
        scope=fact[:4]
        axis,stage,value=fact[4:]
        k="|".join((*scope,axis,stage))
        old=latest.get(k)
        row={"scope":list(scope),"axis":axis,"stage":stage,"value":value,"published_at_kst":published,"sources":links}
        if not old or published>old["published_at_kst"]:
            latest[k]=row
        elif published==old["published_at_kst"] and value!=old["value"]:
            old["conflict"]=True
    changes={}
    for k,new in sorted(latest.items()):
        if new.get("conflict"):
            audit["held_candidates"]+=1
            continue
        old=obs.get(k)
        if old and new["published_at_kst"]<=old["published_at_kst"]:
            continue
        if old and new["value"]==old["value"]:
            # Reprints of the same value never create another event.
            continue
        if new["axis"] in PV_PRICE_LABELS or date.fromisoformat(new["published_at_kst"][:10])<PV_START:
            obs[k]=new
            continue
        # Pure order forecasts are context, not evidence of customer purchase.
        if new["stage"]=="forecast" and new["axis"] not in ("capacity","stack"):
            obs[k]=new
            continue
        token=json.dumps([k,old.get("value") if old else None,new["value"],old.get("published_at_kst") if old else ""],ensure_ascii=False)
        key="hbm_price_volume|"+hashlib.sha256(token.encode()).hexdigest()[:24]
        if key in seen:
            continue
        obs[k]=new
        seen.add(key)
        audit["verified_keys"].append(key)
        changes.setdefault(tuple(new["scope"]),[]).append((old,new))
    notices=[_pv_report(scope,items,obs,checked_at) for scope,items in changes.items()]
    audit["candidates"]=len(rows)
    audit["bodies_checked"]=count
    audit["status"]=("lookup_failed" if not audit["feed_ok"] else
                     "partial" if audit["feed_errors"] or audit["body_errors"] or audit["held_candidates"] or count<len(rows)
                     else "new_verified_change" if notices else "no_new_verified_change")
    sub["seen_keys"]=sorted(seen)
    sub["last_new_fact_keys"]=list(sub.get("last_new_fact_keys") or [])+audit["verified_keys"]
    sub[PV_STATE]={"observations":obs,"last_audit":audit}
    state["hbm_material_event_watch"]=sub
    return notices,audit


def stage_price_volume_image(prior,durable,result,notices):
    """Append only the new price-volume pages to the existing Rubin image spec."""
    from leadtime_photo import REPORT_FILE, make_spec, valid_spec, prepare_pages, render as render_png, caption
    after=result.get("ai_component_leadtime")
    if not isinstance(after,dict):
        raise RuntimeError("Rubin image snapshot unavailable")
    sidecar=PENDING.parent/REPORT_FILE
    new_notice=("\n\n"+BREAK+"\n\n").join(notices)
    if sidecar.exists():
        spec=json.loads(sidecar.read_text(encoding="utf-8"))
        if not valid_spec(spec,after):
            raise RuntimeError("existing image spec mismatch")
        spec["notice"]=spec["notice"].rstrip()+"\n\n"+BREAK+"\n\n"+new_notice
    else:
        spec=make_spec(durable.get("ai_component_leadtime") or after,after,new_notice)
        spec["include_leadtime_overview"]=False
    if not valid_spec(spec,after):
        raise RuntimeError("new HBM image spec mismatch")
    # Validate the actual new pages before adding their event keys to pending.
    pages=prepare_pages(spec,spec["notice"])
    own=[page for page in pages if PV_HEADER in page.get("title","")]
    if not own:
        raise RuntimeError("HBM price-volume image missing")
    for page in own:
        render_png(page)
        caption(page)
    temporary=sidecar.with_suffix(".tmp")
    temporary.write_text(json.dumps(spec,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    temporary.replace(sidecar)

def require_durable_seen_keys(durable: dict, candidate: dict) -> None:
    """Fail closed when a collector drops previously acknowledged event keys.

    Calling this both before event classification and before Telegram delivery
    protects against a lost ledger at any intermediate collector stage.
    """
    previous = (durable.get("hbm_material_event_watch") or {}).get("seen_keys") or []
    upcoming = (candidate.get("hbm_material_event_watch") or {}).get("seen_keys") or []
    if not isinstance(previous, list) or not isinstance(upcoming, list):
        raise RuntimeError("HBM material dedup journal malformed; notification held")
    if any(not isinstance(key, str) or not key for key in previous + upcoming):
        raise RuntimeError("HBM material dedup journal keys malformed; notification held")
    lost = set(previous) - set(upcoming)
    if lost:
        raise RuntimeError("HBM material acknowledged seen_keys missing in collector candidate; duplicate alert blocked")


def main() -> None:
    if not PENDING.exists():
        raise RuntimeError("Rubin HBM pending state is missing; no material-event update permitted")
    if not PENDING.parent.is_dir():
        raise RuntimeError("HBM output directory missing")
    prior = json.loads(PENDING.read_text(encoding="utf-8"))
    if not BASELINE.exists():
        raise RuntimeError("HBM durable transaction baseline unavailable; duplicate alert blocked")
    durable = json.loads(BASELINE.read_text(encoding="utf-8"))
    require_durable_seen_keys(durable, prior)
    checked_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    result, rendered, audit = apply(prior, checked_at)
    # Deliver the original agenda promptly. Begin the bounded follow-up search
    # only after the initial notice is durably acknowledged, not while seeding it.
    if HUAWEI_CHBM_KEY in (prior.get("hbm_material_event_watch") or {}).get("seen_keys", []):
        from rubin_hbm_watch import read_feed, enrich_event
        followup, followup_audit = huawei_followup_scan(result, checked_at, read_feed, enrich_event)
        rendered.extend(followup)
        audit["huawei_followup"] = followup_audit
        audit["verified_keys"].extend(followup_audit["verified_keys"])
        audit["verified_events"] += len(followup_audit["verified_keys"])
    if {STARMIND_PLATFORM_KEY, STARMIND_DEMAND_KEY} & set((prior.get("hbm_material_event_watch") or {}).get("seen_keys", [])):
        from rubin_hbm_watch import read_feed, enrich_event
        followup, followup_audit = starmind_memory_followup(result, checked_at, read_feed, enrich_event)
        rendered.extend(followup)
        audit["starmind_memory_followup"] = followup_audit
        audit["verified_keys"].extend(followup_audit["verified_keys"])
        audit["verified_events"] += len(followup_audit["verified_keys"])
    # Separate image-only lane; preserve all other pending messages.
    # A rendering failure must leave these new facts retryable without breaking
    # an unrelated lead-time or material-event alert.
    if isinstance(result.get("ai_component_leadtime"), dict):
        from rubin_hbm_watch import read_feed, enrich_event
        candidate = copy.deepcopy(result)
        try:
            image_notices, pv_audit = price_volume_scan(candidate, checked_at, read_feed, enrich_event)
            if image_notices:
                stage_price_volume_image(prior,durable,candidate,image_notices)
            result=candidate
            audit["hbm_price_volume"]=pv_audit
            audit["verified_keys"].extend(pv_audit["verified_keys"])
            audit["verified_events"]+=len(pv_audit["verified_keys"])
        except Exception as exc:
            audit["hbm_price_volume"]={"status":"image_or_collection_held","error_type":type(exc).__name__}
            print("hbm_price_volume_held="+type(exc).__name__)
    # Do not consume these keys outside the existing acknowledged delivery.
    if rendered:
        existing = ALERT.read_text(encoding="utf-8").strip() if ALERT.exists() else ""
        content = ("\n\n" + BREAK + "\n\n").join(
            ([existing] if existing else []) + rendered
        )
        ALERT.write_text(content.strip() + "\n", encoding="utf-8")
    PENDING.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    AUDIT.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("hbm_material_events_verified=" + str(audit["verified_events"])
          + " coverage_gaps=" + str(len(audit["gaps"]))
          + " telegram_send_delegated_to=hbm_delivery")

if __name__ == "__main__":
    main()
