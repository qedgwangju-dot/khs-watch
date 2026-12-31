"""AI Safety Standards Policy Watch only: verified recovery + quantitative PNG.
No independent schedule, no direct state checkpoint, no alternate Telegram route.
Dated recovery documents are bounded and require re-reading the publisher body.
"""
from __future__ import annotations
import datetime as dt
import html
import hashlib
import json
import math
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/"out"
PREFIX="ai_safety_policy_watch"
UTC=dt.timezone.utc
KST=dt.timezone(dt.timedelta(hours=9))
RECOVERY_END=dt.date(2027,1,10)

def plain(raw):
    class Parser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts=[]
            self.hidden=0
        def handle_starttag(self,tag,attrs):
            if tag in ("style","script"): self.hidden+=1
        def handle_endtag(self,tag):
            if tag in ("style","script") and self.hidden: self.hidden-=1
        def handle_data(self,s):
            if not self.hidden: self.parts.append(s)
    p=Parser()
    p.feed(raw)
    return " ".join(" ".join(p.parts).split())

def norm(s):
    return re.sub(r"[^a-z0-9가-힣%]","",s.casefold())

def canonical(url):
    u=urllib.parse.urlsplit(url or "")
    return ((u.hostname or "").lower().removeprefix("www."),u.path.rstrip("/"))

def fetch_text(url):
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0 AI policy evidence monitor"})
    with urllib.request.urlopen(req,timeout=10) as r:
        if canonical(r.geturl())[0]!=canonical(url)[0]:
            raise ValueError("publisher redirect")
        raw=r.read(7_000_001)
    if len(raw)>7_000_000: raise ValueError("document too large")
    if raw.startswith(b"%PDF"):
        with tempfile.TemporaryDirectory() as td:
            p=pathlib.Path(td)/"document.pdf"
            p.write_bytes(raw)
            try:
                return subprocess.check_output(["pdftotext","-layout",str(p),"-"],timeout=10).decode("utf-8","replace")
            except FileNotFoundError:
                from pypdf import PdfReader
                return "\n".join(page.extract_text() or "" for page in PdfReader(str(p)).pages)
    return plain(raw.decode("utf-8","replace"))

def panel(title, rows, unit, note, mode="compare"):
    return dict(title=title,rows=rows,unit=unit,note=note,mode=mode)

def document(key,day,source,title,urls,markers,facts,panels=(),issuer=True):
    return dict(key="stage:policy_evidence:"+key,day=day,source=source,title=title,
                urls=urls,markers=markers,facts=facts,panels=panels,issuer=issuer)

DOCS=(
document("jpm_target_20261218","2026-12-18","Reuters","JP모건 PQC 2027년 7월 1일 일부 적용 목표",
 ("https://www.reuters.com/world/dimon-told-bank-ceos-jpmorgan-is-targeting-july-post-quantum-encryption-2026-12-18/","https://www.investing.com/news/economy-news/exclusivedimon-told-bank-ceos-jpmorgan-is-targeting-july-for-postquantum-encryption-5094228","https://uk.marketscreener.com/news/dimon-told-bank-ceos-jpmorgan-is-targeting-july-for-post-quantum-encryption-ce7850ddde89f021","https://m.g-enews.com/article/World/2026/12/202612190016103088fda4f5ab74_1"),
 ("Dimon","July 1","does not expect all work","certain areas","vendors","2030 or beyond","Jeremy Barnum","Reuters"),
 ("로이터 12/18 소식통 2명 인용: 이달 초 비공개 은행 CEO 회의에서 2027-07-01까지 일부 영역 적용 목표. 전면 전환 완료·확정 발주 아님.",
  "BofA: 글로벌 은행권의 대체로 2030년 이후 계획을 재검토. JP모건의 기존 목표일이 2030년이었다는 뜻은 아님.",
  "은행 내부 저장 데이터, 은행 간·고객·외부 공급업체 전송, 서버·데이터센터·고객기기·직원 노트북의 소프트웨어와 하드웨어를 점검.",
  "암호자산 식별 → 공급업체 준비 확인 → 호환성과 성능 시험 → 단계적 전환. 공급업체 실명·계약금·최소 구매·전환 예산 미공개.",
  "12/9 CFO: 수년간 준비, 신제품 개발 자원 일부 전환, 보안비용 타협 없음. 현 비용 전망 내 처리 가능하다고 판단했으며 추가 지출은 배제하지 않음.",
  "의미: 보안·인증·키관리·암호 가속·네트워크 장비의 발주 시점이 앞당겨질 수 있으나 은행 비용·서비스 중단 위험도 증가. 다음 확인: 공식 목표 범위, 공급업체 사양, 예산, 발주, 검수."),
 (panel("금융권 일정 비교(서로 다른 대상)",[("기존 은행권 일반 목표","2030년 이후"),("JP모건 보도상 일부 적용","2027.07.01")],"","기존 JP모건 목표 대비 단축폭은 미공개. 목표일은 실제 완료일이 아님.","timeline"),),False),
document("jpm_market_context_20261219","2026-12-19","연합뉴스","은행권 PQC 전환 비용·12월 18일 증시 반응 보충",
 ("https://www.yna.co.kr/view/AKR20261219014800009","https://www.wowtv.co.kr/NewsCenter/News/Read?articleId=AKR20261219014800009"),
 ("JP모건","250억달러","120억달러","33조6천억원","4.6%","487.45달러","5.8%","17.4%","11.8%","11.1%"),
 ("12/19 연합뉴스 보충: 기존 FT 인용 BCG 글로벌 은행권 전환 비용 추정 120억달러(기사 환산기준 약 16.13조원) 대비 가속 250억달러(기사 약 33.6조원). 약 130억달러(약 17.47조원), +108.3%. 기사 내 환산기준 1,344원/달러를 역산 적용한 역사적 비교; 확정 예산·연간 지출·신규 수주 아님.",
  "12/18 미국 종가 상승률: 팔로알토 +4.6%(487.45달러, 기사 환산기준 약 65.5만원; 장중 +8.0% 사상 최고), 크라우드스트라이크·포티넷·지스케일러 각각 +5.8%, 리게티 +17.4%, 디웨이브 +11.8%, 아이온큐 +11.1%. 현재가 아님.",
  "PQC 기대, AI 보안위협 및 하드웨어주 자금이동이 함께 거론됨. 주가 반응만으로 개별 기업 공급계약·실적 증가 또는 인과관계를 확정하지 않음."),
 (panel("BCG 글로벌 은행권 비용 시나리오",[("질서 있는 전환",120),("가속 전환",250)],"억달러","기존 BCG 추정 재인용. 시나리오 차이 +130억달러, +108.3%; 실제 확정 예산 아님.","scenario"),
  panel("미국 증시 12/18 종가 등락률",[("팔로알토",4.6),("크라우드스트라이크",5.8),("포티넷",5.8),("지스케일러",5.8),("리게티",17.4),("디웨이브",11.8),("아이온큐",11.1)],"%","연합뉴스 12/19 보도. 단일 거래일 변화율, 수주·실적 확정과 별개.","cross_section")),False),
document("trendforce_hardware_20261211","2026-12-11","TrendForce","PQC 전환에 따른 통신장비·반도체 사양 상향 전망",
 ("https://www.trendforce.com/presscenter/news/20261211-13353.html",),
 ("11 December 2026","post-quantum cryptography","DRAM","NOR Flash","hardware roots of trust","January 1, 2027","December 31, 2030","December 31, 2031","Cisco","Nokia","HPE"),
 ("12/11 원발행 전망(12/19 디일렉 후속 보도와 동일 연구). RSA·ECC 공개키, 전자서명, 기기 인증, 하드웨어 신뢰 기반 재설계 수요.",
  "기존 ECC 대비 키·서명 크기가 10배~수십 배 이상이라는 연구. 장비 전체 메모리 수요의 배수는 아님.",
  "초기 교체 후보: 기업용 라우터·방화벽·VPN 게이트웨이·고성능 스위치. 이후 무선 접속장치·5G 고객구내장치·광대역 게이트웨이.",
  "하이브리드 암호의 동시 접속 처리용 D램 버퍼, 큰 인증서·펌웨어용 NOR 플래시, SoC 암호 가속기·보안 칩·부채널 방어·암호 민첩성.",
  "소프트웨어·펌웨어 업데이트 가능 장비와 신뢰 기반·연산·저장 용량 부족으로 교체가 필요한 장비 구분.",
  "시스코·노키아·HPE 제품 아키텍처 도입, 대만 위탁개발생산(ODM)·네트워크 공급망의 평균판매단가·마진 상승 가능성. 실제 물량·계약·매출 미공개.",
  "미국 국가안보시스템(NSS) 신규 조달 2027-01-01, 비지원 장비 퇴출 2030-12-31, 전체 전환 2031-12-31(예외 존재). EU 고위험 2030년 목표, 대만 금융·정부 전환 준비.",
  "TrendForce 12/11 원본 이미지 별도 열람(12/20 수동 검증): Accton AI 데이터센터 스위치·보안 부팅; WNC 기업 무선 AP·5G CPE; Sercomm 가정·기업 광대역 게이트웨이; Zyxel 고속 PQC 암호장비·UTS1000 단방향 게이트웨이·SMS 보안관리; Lanner PQC 가속 범용 CPE·엣지 보안 서버(개념 검증 중); PLANET 산업용 보안 게이트웨이·FIDO2 키·군용 프로젝트 개발. 연구사 조사이며 확정 계약 아님.",
  "다음 확인: 신규 장비 사양표, 암호 가속기·HSM 인증, 실제 교체 비율·동시 접속 성능·메모리 용량·발주. 인증 및 호환성·비용 부담으로 지연 가능."),
 (panel("키 교환용 공개키 크기 예시",[("X25519",32),("ML-KEM-768",1184)],"바이트","RFC 7748·FIPS 203 / RFC 9936. 서로 다른 알고리즘의 규격 크기 예시; 보안 강도·연산 등가 비교 아님."),
  panel("전자서명 크기 예시",[("ECDSA P-256 (고정길이)",64),("ML-DSA-44",2420)],"바이트","RFC 7518·FIPS 204 / RFC 9964. 원시 서명 크기이며 인증서 전체·장비 메모리 크기 아님."),
  panel("미국 국가안보시스템 조달·교체 일정",[("신규 조달 요건","2027.01.01"),("비지원 장비 퇴출","2030.12.31"),("전체 전환 목표","2031.12.31")],"","NSA 규정 적용 대상에 한정; 예외 여부 확인.","timeline"),
  panel("하드웨어 수요 경로",[("기존·PQC 병행","버퍼·연산 증가"),("장비 사양 재검토","D램 / NOR / SoC"),("검증 및 발주","매출은 이후 확인")],"","연구 전망. 제품·공정·고객별 실제 발주 확인 필요.","timeline"))),
document("fsc_meeting_20261220","2026-12-20","연합뉴스","금융위 12월 23일 양자보안 간담회 개최 계획 보도",
 ("https://www.yna.co.kr/view/AKR20261219054300002","https://www.fnnews.com/news/202612200655346832"),
 ("양자내성암호","금융위원회","23일","양자보안 간담회","5대 은행"),
 ("12/20 보도: 이억원 금융위원장 주재 12/23 간담회 개최 계획, 유관기관 및 업권별 협회 참석 예정. 금융위 공식 회의 결과는 아직 미확인.",
  "5대 은행 기술 검증 착수(완료·전면 양산 아님). 은행별 전자서명·전송·인증 등 기술 검증과 실제 고객 서비스 적용을 분리.",
  "KISA 민간 전환 가이드에서 금융거래·결제를 높은 우선순위로 분류. 선수집 후해독 위험 대응, 암호자산 목록·우선순위·공동 일정 필요.",
  "국가 전체 2035년 목표, 중요 시스템 2031년 목표. 금융권 공동 기준·의무 시행·개별 예산·계약은 별도 확인.",
  "다음: 12/23 실제 회의 개최·공식 보도자료 → 공동 표준 및 전환 일정 → 예산·실증 → 발주·검수. 일정 보도와 시행 확정 중복 금지."),
 (panel("금융권 다음 관문",[("기술 검증","5대 은행"),("공동 대응 회의","12/23 예정"),("공동 표준·발주","미확정")],"","12/20 언론 보도. 회의 개최 결과·금융위 원문 미확인.","timeline"),
  panel("국가 암호체계 목표(범위 다름)",[("국가 전체","2035년"),("중요 시스템","2031년")],"","정부의 적용 범위가 다른 목표, 금융권 전체 확정 기한 아님.","timeline")),False),
document("crowd_intrusion_20261209","2026-12-09","CrowdStrike","AI 지원 사이버 침입 91배 관측",
 ("https://www.crowdstrike.com/en-us/blog/rise-of-artex-how-security-leaders-must-respond/",),
 ("December 09, 2026","AI-assisted intrusions increased 91-fold from July to November 2026","ARTEX"),
 ("12/9 회사 관측: 7월→11월 AI 지원 침입 91배. 절대 건수·중간 월 미공개, 전체 세계 침입 건수 아님.",
  "AI로 공격 규모 확대. 자산·취약점 관리, 인증, 통합 관제, 자동화된 방어와 신속한 패치 수요 확대 가능. 실제 공급계약·매출은 별도."),
 (panel("AI 지원 침입 관측 상대지수",[("2026년 7월",1),("2026년 11월",91)],"배","7월=1로 지수화. CrowdStrike 관측 범위; 절대 건수 미공개."),)),
document("crowd_reach_20261210","2026-12-10","CrowdStrike","ARTEX 관련 공격 대상 범위 확대",
 ("https://www.crowdstrike.com/en-us/blog/new-details-vapor-panda-global-artex-campaign/",),
 ("December 10, 2026","approximately 290 organizations","60 countries and territories"),
 ("12/10 약 290개 조직, 약 60개 국가·지역 대상 관측. 성공한 침해 건수 아님. 국내 금융기관·일본 등 과거 공격과 별개로 집계 범위 확인.",
  "다음: 피해 복구, 주요 인프라 대응 정책, 보안업체 신규 계약·고객 확장."),
 (panel("관측 대상 범위",[("약 290개 조직","조직"),("약 60개 국가·지역","지역")],"","서로 다른 단위이며 합산·증감 비교 금지.","timeline"),)),
document("msrc_20261209","2026-12-09","Microsoft MSRC","잠재 취약점 신고 및 수정 급증",
 ("https://www.microsoft.com/en-us/msrc/blog/2026/12/protecting-our-customers-as-we-respond-to-a-new-scale-of-vulnerability-discovery",),
 ("December 9, 2026","roughly 1,300 in November 2025","more than 22,300 in November 2026","12% in August-November 2025","31% in the same period of 2026","more than 5,500 CVEs","4.5 times as many as in all of 2025"),
 ("2025년 11월 약 1,300건 → 2026년 11월 22,300건 초과, 공식 증가율 1,600% 초과. 잠재 취약점 신고와 확인된 취약점 구분.",
  "외부 연구자 중요·긴급 비중 12% → 31%(동일 8~11월, +19%p). 2026년 1~11월 중요·긴급 수정 5,500건 초과, 2025년 연간 대비 4.5배. 패치 파일 수 아님.",
  "검증·우선순위·패치 시험·배포·검수 비용 증가 가능. 실제 악용·서비스 장애·수정 완료와 유료계약 확인."),
 (panel("잠재 취약점 신고",[("2025년 11월 약",1300),("2026년 11월 초과",22300)],"건","공식 증가율 1,600% 초과. 근삿값·하한 비교.","approx"),
  panel("외부 중요·긴급 신고 비중",[("2025년 8~11월",12),("2026년 8~11월",31)],"%","동일 기간 비교. 신고 건수와 비중은 별개."),
  panel("중요·긴급 취약점 수정 상대지수",[("2025년 연간",1),("2026년 1~11월",4.5)],"배","2026년 5,500건 초과; 연간과 11개월 기간 차이 유의."))),
document("woolworths_20261214","2026-12-14","Woolworths ASX","울워스 사이버 사고 매출 피해 업데이트",
 ("https://announcements.asx.com.au/asxpdf/20261214/pdf/077t1md67r9rgq.pdf",),
 ("14 December 2026","Group sales to 13 December","180 million","140 million in Australian Food"),
 ("12/8~13 그룹 매출 감소 추정 약 1억8천만 호주달러(12/15 당시 855.46원 환산 약 1,540억원), 호주 식품부문 약 1억4천만 호주달러(약 1,198억원) 포함.",
  "12/14 공시 당시 온라인 영업 중단·물류 차질, 복구 시한 미공개, 보험사 통보. AI 사용·순이익 손실·보험 수령 확정 아님. 이후 복구·추가 손실 확인."),
 (panel("매출 감소 추정(12/8~13)",[("그룹 전체 약",180),("호주 식품부문 약",140)],"백만 AUD","포함 관계. 그룹 매출 감소 추정이며 신규 순이익 손실 아님.","subset"),)),

document("google_cryptanalysis_rollout_20261227","2026-12-27","Google DeepMind","Gemini Carbon·Neon 암호 해독 안전장치 적용 개시",
 ("https://deepmind.google/blog/dedicated-cryptanalysis-safeguards-for-gemini/",),
 ("December 27, 2026","Dedicated cryptanalysis safeguards for Gemini","started rolling out safeguards","Carbon and Neon","widely used cryptographic schemes","hardness assumptions","computational complexity classes","will be updating","post-quantum cryptography","defensive security operations","mathematical proofs","false positives"),
 ("12/27 공식 발표: Carbon·Neon 두 모델 암호 해독 전용 안전장치 적용 개시. 전체 적용 완료·실제 암호체계 무력화 아님.",
  "미 정부·보안 관계자 협의 후 생성형 AI 이용금지 정책 개정 예정. 널리 쓰이는 암호체계 해독 및 암호 안전성을 약화하는 수학·계산복잡도 연구 제한.",
  "PQC 전환, 정상 암호 구현, 보안 검토·방어 활동, 교육 및 일반 수학 증명은 지속 지원. 정상 연구 오차단 가능성 인정, 실제 차단율 미공개.",
  "금융·통신·클라우드 암호자산 식별과 전환 압력 증가 가능. 확정 예산·장비 계약·매출 아님. 다음: 약관 명문화, 적용 모델·범위, 오차단 개선, PQC 실증·발주."),
 (panel("구글 암호보안 정책 단계",[("2026.12.27","Carbon·Neon 2종 적용 개시"),("공식 이용정책","개정 예정"),("후속","명문화·실제 시행 확인")],"","기술적 제한과 약관 개정은 별개 단계.","timeline"),)),
dict(document("google_policy_preview_20261228","2026-12-28","Google","생성형 AI 이용금지 정책 2027년 1월 5일 개정 예고",
 ("https://policies.google.com/terms/generative-ai/use-policy/update",),
 ("preview of the updated Generative AI Prohibited Use Policy","takes effect on January 5, 2027","existing Generative AI Prohibited Use Policy","Last Modified: January 5, 2027"),
 ("12/28 확인한 공식 예고문: 개정판 적용 예정일 2027-01-05, 그 전에는 기존 약관 적용. 예고 게시일 미공개.",
  "12/27 모델 안전장치와 약관 실제 시행은 별개. 날짜 경과만으로 암호 해독 금지 명문화·발효 확인 금지."),
 (panel("약관 개정 일정",[("2026.12.28 확인","개정판 미리보기"),("2027.01.05","시행 예정")],"","공식 예고 일정; 실제 시행 확인 전.","timeline"),)),observed_only=True),
document("anthropic_crypto_models_20261221","2026-12-21","Anthropic","Claude Opus·Sonnet 5.6 암호학 연구 안전장치 강화",
 ("https://www.anthropic.com/claude-opus-5-6-and-sonnet-5-6",),
 ("Dec 21, 2026","Cryptography and advanced mathematics","implemented classifiers on Opus 5.6 and Sonnet 5.6","number theory","complexity theory","quantum algorithms","false positives"),
 ("12/21 Opus 5.6·Sonnet 5.6에 암호학·고급 수학 안전장치 적용. 12/5 공동성명, 12/8 이용정책 개정과 별개의 신모델 적용 단계.",
  "정상 연구 오차단 가능성 인정, 단계적 책임 공개 체계 마련 및 오차단 축소 계획. 실제 암호체계 피해·금융권 전환 완료 아님.",
  "다음: 공식 공개 체계, 연구 허용 범위, PQC 전환 실제 계약·검수."),
 (panel("앤트로픽 신모델 단계",[("2026.12.21","Opus·Sonnet 5.6 적용"),("후속","오차단 축소·책임 공개 체계")],"","신모델 적용과 후속 계획을 분리.","timeline"),)),
document("openai_crypto_policy_20261217","2026-12-17","OpenAI","OpenAI 암호 공격 관련 이용정책 개정 발효",
 ("https://openai.com/policies/usage-policies/",),
 ("Effective: December 17, 2026","developing or improving attacks on cryptography widely used to protect real-world systems","mathematical work that directly and materially advances","designing new cryptographic schemes"),
 ("12/17 이용정책 발효: 실사용 암호체계 공격 개발·개선 및 직접 관련 수학 연구 금지 명문화. 12/5 공동성명 재보도 아님.",
  "공개 연구 설명·정상 암호 사용·새 암호 설계·무관한 수학 연구 허용. 모델별 차단률·금융권 발주 미공개."),
 (panel("OpenAI 정책 단계",[("2026.12.05","공동성명"),("2026.12.17","이용정책 개정 발효")],"","공식 발표·정책 효력일과 실제 침해를 분리.","timeline"),)),
dict(document("anthropic_crypto_policy_20261208","2026-12-08","Anthropic","Anthropic 암호 공격 관련 이용정책 개정 발효",
 ("https://www.anthropic.com/legal/aup",),
 ("Dec 8, 2026","Do Not Develop Cryptographic Attacks","widely used cryptography deployed in real-world systems","unrelated mathematical research"),
 ("12/8 적용 이용정책: 실사용 암호체계 공격 개발 및 관련 수학적 공격 연구 금지. 공개 연구 학습·교육, 암호 구현, 신규 암호 설계·관련 없는 수학 연구와 구분.",
  "12/5 공동성명 및 12/21 모델 안전장치 강화와 별개 정책 발효 단계. 실제 피해·보안 수주 아님."),
 (panel("앤트로픽 정책 단계",[("2026.12.05","공동성명"),("2026.12.08","이용정책 개정 발효")],"","공식 적용일; 실제 피해와 구분.","timeline"),)),
 alternate_markers=(("Dec 8, 2026","암호 공격 개발 금지","실제 시스템에 널리 사용되는 암호","관련 없는 수학 연구"),("December 8, 2026","Do Not Develop Cryptographic Attacks","widely used cryptography deployed in real-world systems","unrelated mathematical research"))),
dict(document("google_crypto_policy_live","2027-01-05","Google","구글 현행 이용정책 암호 해독 제한 명문화 확인",
 ("https://policies.google.com/terms/generative-ai/use-policy",),
 ("Generative AI Prohibited Use Policy","Last Modified","Do not compromise the security"),
 ("현행 공식 약관에서 암호 해독 관련 금지 문구 확인. 12/27 모델 적용과 개정 예고의 후속 단계.",
  "실제 금융·통신·클라우드 PQC 발주와 전환 완료는 별도 추적."),()),followup=True,match_url=False),

document("fsc_financial_roadmap_20261228","2026-12-28","비즈워치","금융권 PQC 간담회 개최·공동망·인증서·디지털자산 단계별 전환 방안",
 ("https://news.bizwatch.co.kr/article/finance/2026/12/28/0018","https://n.news.naver.com/article/648/0000053843","https://www.yna.co.kr/view/AKR20261228107600002","https://ytn.co.kr/_ln/0102_202612281500158349","https://www.fnnews.com/news/202612281502110154"),
 ("금융권 PQC 전환 간담회","28일","신진창","내년 1월","전자금융공동망","인증서","통신 구간","통신규약","카드결제","금감원","테스트베드","금결원","하이브리드","디지털자산","2분기","하반기","4분기","2028~2030년"),
 ("12/20 보도상 12/23 위원장 주재 예정 → 12/28 신진창 부위원장 주재 간담회 개최 보도. 2027년 1월 민관 협의체 출범·로드맵·가이드라인 마련 계획; 로드맵 최종 확정·전환 완료 아님.",
  "참석: 금융감독원·금융결제원·금융보안원, 업권별 협회, 디지털자산거래소 공동협의체(DAXA). 기존 암호화 데이터의 장기 보호와 기관 간 호환성 문제에 공동 대응.",
  "5단계: 준비 → 현황 파악 → 핵심 시스템 우선 전환 → 전면 확대 → 완료. 회사 규모·시스템 중요도에 맞춰 일정 설정. 국가 중요 시스템 목표 2031년과 금융권 전체 일정은 구분.",
  "우선 전환: 전자금융공동망 인증서와 기관 간 통신 동시 전환, 전자서명·암호키 크기 증가에 맞춘 전문·통신규약 통일, 대형 금융사의 인터넷뱅킹·카드결제. 대형사 전환계획 금감원 제출.",
  "금융결제원 공동 테스트베드: 모의 서버·시험 인증기관에서 인증서 발급·폐기, 기관 간 암호통신, 거래 집중 시 처리속도·응답 지연·상호운용성 검증. 중소 금융사·핀테크에도 개방, PQC 프로그램 제공 계획.",
  "금융보안원 암호자산 목록화 기준 및 기술 검토; 금융결제원과 공동 비상계획, 기존 암호와 PQC 병행 적용. 테스트·검수·장애 복구 조건은 실제 시행 자료로 추적.",
  "디지털자산: 2027년 2분기 지갑 공개키 노출 최소화 자율규제, 하반기 코인 상장 양자보안 심사, 4분기 이용자 통신·본인인증 우선 전환, 2028~2030년 나머지 전산시스템 확대. 핫월렛 필요 최소자산 유지, 콜드월렛 공개키 노출 주소 보관 제한 방향. 향후 법령 반영 계획.",
  "투자 연결: 인증서·전자서명·키관리·암호모듈·HSM·VPN·금융 전산·테스트 및 전환 서비스. 구체적인 예산·공급업체·발주·매출은 미공개; 가동 중단·인증 호환성·처리 지연 위험. 다음: 협의체 실제 출범, 가이드라인 확정, 공동망 시험환경 조달, 은행별 제출·실증·검수."),
 (panel("간담회 진행 단계",[("12/20 보도","12/23 개최 예정"),("12/28","간담회 실제 개최 보도"),("2027년 1월","협의체 출범 예정"),("후속","로드맵·가이드라인 확정 확인")],"","기존 예정 보도와 이번 개최 보도 비교; 예산·수주·전환 완료 아님.","timeline"),
  panel("금융권 전환 5단계",[("1","전환 준비"),("2","현황 파악"),("3","핵심 시스템 우선 전환"),("4","전면 확대"),("5","전환 완료")],"","계획 절차이며 실제 진척률은 미공개.","timeline"),
  panel("디지털자산 전환 계획",[("2027년 2분기","지갑 보안 자율규제"),("2027년 하반기","상장 심사에 보안 반영"),("2027년 4분기","통신·본인인증 우선 전환"),("2028~2030년","나머지 전산시스템 확대")],"","발표된 목표 단계; 규제 발효·실제 완료와 구분.","timeline")),False),

document("anthropic_security_priority_20261230","2026-12-30","Business Today(아모데이 발언 인용)","앤트로픽 2027년 보안 최우선·AI 연구용 컴퓨팅 보안기준 연계 입법 지지",
 ("https://www.businesstoday.in/technology/story/having-a-lead-is-pointless-if-models-can-be-stolen-anthropic-ceo-calls-for-ai-security-overhaul-576517-2026-12-31",
  "https://www.reuters.com/business/media-telecom/anthropic-saw-unsuccessful-hacking-attempts-around-same-time-google-ai-breach-2026-12-30/",
  "https://new.streetinsider.com/Reuters/Exclusive-Anthropic%2Bsaw%2Bunsuccessful%2Bhacking%2Battempts%2Baround%2Bsame%2Btime%2Bas%2BGoogle%2BAI%2Bbreach%2C%2Bperson%2Bsays/27526946.html",
  "https://x.com/darioamodei/status/2138418069097906601",
  "https://www.channelnewsasia.com/business/exclusive-anthropic-saw-unsuccessful-hacking-attempts-around-same-time-google-ai-breach-person-says-6743631",
  "https://www.thestatesman.com/technology/anthropic-ceo-dario-amodei-prioritises-ai-security-over-model-development-amid-cyberattack-concerns-1503680609.html",
  "https://aa.com.tr/en/world/anthropic-to-ramp-up-cybersecurity-investments-even-at-cost-of-slower-ai-development/4176488"),
 ("December 30, 2026","security its top priority in the new year","reallocating some of our best capabilities staff","even further in January","avoided being compromised","a lot of luck","democracies must stay ahead of autocracies","IP and models can simply be stolen","even if it slows down model development","Race to the Top on security","amount of available AI R&D compute","security milestones or standards"),
 ("핵심 변화: 12/30 미국 현지 CEO 발언(한국 12/31). 2027년 보안 최우선, 최근 수개월간 핵심 AI 성능 개발 인력 재배치, 1월부터 우선순위 추가 확대.",
  "공격 대응: 앤트로픽은 이번 공격에서 침해를 피했다고 설명했으나 운에 좌우될 수 있음을 인정. 로이터 소식통은 코드·고객/직원 데이터·모델·가중치 피해 징후 없음으로 설명. 구글 공격과 동일 공격자 여부 미확인.",
  "정책 입장: 민주주의 국가의 기술 우위가 모델·지식재산권 탈취로 무의미해질 수 있다고 지적. 모델 개발이 느려져도 보안 투자 확대와 업계 공동 대응을 지지.",
  "입법: AI 연구개발용 컴퓨팅 규모를 명확한 보안 목표·기준 충족과 연계하는 입법을 지지. 구체적 법안·상한·의무·시행일 미확정.",
  "투자 영향: 인증·접근 통제·모델 보호·보안관제·공급망 검증·데이터센터 물리 보안 수요 가능성. 학습 일정 지연과 개발 비용 상승 위험. 추가 예산·계약·GPU 구매 감액 미공개."),
 (panel("새로운 보안 우선순위",[("최근 수개월","개발 인력 일부 재배치"),("12/30 CEO 발언","2027년 보안 최우선"),("2027년 1월","보안 우선순위 추가 강화 계획")],"","CEO 발표 기준; 구체 인원·예산·구매 변화는 이번 발언에서 미공개.","timeline"),),False),
)

ANTHROPIC_ESSAY="https://darioamodei.com/post/we-must-pace-the-frontier-part-2"
ANTHROPIC_ROADMAP="https://www.anthropic.com/responsible-scaling-policy/roadmap"
ANTHROPIC_ROADMAP_BASE_DATE=dt.date(2026,12,30)
ANTHROPIC_ESSAY_MARKERS=("November 2026","at least six weeks","from November to January","dozens of technical employees","over 100 more","over 18,000 security issues","first 14 days","not due to any safety or security incidents")
ANTHROPIC_ROADMAP_MARKERS=("December 18th, 2026","Security Target: July 1, 2027","Leveling up across the board","at least 60% of invariants","at least 80% of invariants","Policy Target: January 15, 2027","Fully automated attack investigations","December 15, 2026","completed the security subgoal")

def collect_anthropic_priority(doc,get):
    # Two independent publishers, or the CEO's original plus independent reporting.
    # A syndicated Reuters copy is an access fallback, not another independent source.
    urls=doc["urls"]
    def checked(url):
        try:return url,get(url),None
        except Exception as exc:return url,"",canonical(url)[0]+":"+type(exc).__name__
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows=list(pool.map(checked,(*urls,ANTHROPIC_ESSAY,ANTHROPIC_ROADMAP)))
    bodies={url:body for url,body,_ in rows}
    def has(url,markers):
        t=norm(bodies.get(url,""))
        return len(t)>100 and all(norm(x) in t for x in markers)
    direct=has(urls[3],doc["markers"]) or has(urls[3],("Dec 30, 2026",)+tuple(doc["markers"][1:]))
    # Both the dated, full quoted statement and a separately reported account
    # of the attempted intrusion are required. A Reuters republication is
    # the same editorial source, never an additional independent report.
    quote_url=next((u for u in (urls[0],urls[5]) if has(u,doc["markers"])),None)
    aa_markers=("31 December 2026","Dario Amodei","Wednesday","security its top priority in the new year","reassigned","starting in January","avoided being compromised","luck","democracies","intellectual property","even if it slows down model development","coordinated increases","legislation","computing resources","specific security milestones")
    paraphrase_url=urls[6] if has(urls[6],aa_markers) else None
    reuters_markers=("Dec 30","Anthropic","source code","employee data","model weights","reallocating","January","security milestones or standards","could not establish whether the same actor")
    independent=next((u for u in (urls[1],urls[2],urls[4]) if has(u,reuters_markers)),None)
    if not (direct or quote_url or paraphrase_url) or not independent:
        return doc,None,[err for _,_,err in rows if err]+["CEO 발언 본문 또는 독립 로이터 본문 교차 확인 부족"]
    url=urls[3] if direct else (quote_url or paraphrase_url)
    source_labels={urls[3]:"다리오 아모데이(X)",urls[0]:"Business Today(발언 전문)",urls[5]:"The Statesman(발언 전문)",urls[6]:"Anadolu Agency(발언 보도)"}
    source_label=source_labels[url]
    refs=[(url,source_label),(independent,"로이터 본문"+(" (CNA 동일 기사 재게시)" if independent==urls[4] else " (동일 기사 재게시)" if independent!=urls[1] else ""))]
    errors=[]
    if not direct:
        errors.append("CEO X 직접 원문 검증 제한; "+source_label+" 및 독립 로이터 본문 확인")
    if not direct and not quote_url:
        errors.append("발언 전문 미확인; Anadolu의 상세 보도와 로이터 대조")
    if independent!=urls[1]:
        errors.append("로이터 원주소 검증 제한; 동일 로이터 기사 재게시 본문 확인")
    facts=list(doc["facts"])
    panels=list(doc["panels"])
    essay=has(ANTHROPIC_ESSAY,ANTHROPIC_ESSAY_MARKERS)
    road=has(ANTHROPIC_ROADMAP,ANTHROPIC_ROADMAP_MARKERS)
    # These dated background facts were directly verified in the Dec 31 manual review.
    # A failed repeat fetch is reported as limited, not represented as a live confirmation.
    essay_note="11월 CEO 기고문 본문 확인" if essay else "11월 CEO 기고문 12/31 수동 확인값·이번 자동조회 제한"
    road_note="12/18 기준 회사 로드맵 본문 확인" if road else "12/18 기준 회사 로드맵 12/31 수동 확인값·이번 자동조회 제한"
    if not essay:errors.append("11월 기고문 재조회/본문 확인 제한")
    if not road:errors.append("12/18 보안 로드맵 재조회/본문 확인 제한")
    refs.extend(((ANTHROPIC_ESSAY,essay_note),(ANTHROPIC_ROADMAP,road_note)))
    facts.extend((
        "기존 실행("+essay_note+"): 차세대 모델 사전학습 2026년 11월 → 2027년 1월, 최소 6주 연기. 보안·정렬 강화 목적의 선제 조치로 이번 공격 시도가 원인이 아님. 1월 목표 미달 시 추가 연기 가능, 소규모 연구는 지속.",
        "인력·보안("+essay_note+"): 성능팀 등 수십 명 이동, 추가 100명 초과 이동 추진(보안·정렬·모니터링·안전장치 포함). 내부 보안 문제 18,000건 초과 발견·수정(회사 설명), 신규 모델의 최초 14일간 차세대 성능 연구 활용 제한 시험.",
        "보안 목표("+road_note+"): 2027년 7월 1일, 보안 요구항목 60% 이상 완전/거의 완전 충족 및 80% 이상 대체로 충족이 달성 기준. 동일 항목의 서로 다른 충족 수준, 합산 금지. 실제 달성률·외부 감사 미공개.",
        "보안 범위: 인증·접근권한, 비밀정보 관리, 인프라·공급망·애플리케이션·사내 시스템, 탐지·대응, 물리적 시설·데이터센터 및 하드웨어/플랫폼 보호. 모델 가중치 암호화 등 목표이며 전체 적용 완료 아님.",
        "다음 관문("+road_note+"): 12/15 내부 모니터링 보안 하위 목표 달성 발표(정렬은 부분 달성). 2027년 1/1 자동화된 공격 조사 목표, 1/15 AI 개발 속도 정책 제안 또는 미발표 설명, 7/1 보안 강화 목표. 목표일 경과만으로 완료 판정 금지."
    ))
    panels.extend((
        panel("차세대 모델 사전학습 일정",[("2026년 11월","기존 시작 계획"),("2027년 1월","최소 6주 연기"),("추가 조건","보안·정렬 미달 시 추가 연기 가능")],"",essay_note+"; 전체 연구 중단 아님.","timeline"),
        panel("내부 실행·기존 발표",[("수십 명","이미 인력 재배치"),("100명 초과","추가 이동 추진"),("18,000건 초과","내부 보안 문제 발견·수정"),("14일","신규 모델 성능 연구 활용 제한 시험")],"",essay_note+"; 서로 다른 단위 및 실행/계획 구분.","timeline"),
        panel("2027년 7월 1일 보안 달성 기준",[("완전·거의 완전 충족",60),("대체로 충족",80)],"%",road_note+"; 최소 충족 기준 두 가지, 실제 달성률 아님. 합산 금지.","subset"),
        panel("2027년 후속 확인 일정",[("1월 1일","자동화된 공격 조사 목표"),("1월 15일","AI 개발 속도 정책안/설명 목표"),("7월 1일","보안 강화 목표")],"",road_note+"; 각각 회사 목표, 시행·달성 확인 전.","timeline")
    ))
    if not direct:refs.append((urls[3],"CEO X 원문 링크(직접 조회 제한)"))
    return dict(doc,source=source_label,issuer=direct,facts=tuple(facts),panels=tuple(panels),verified_links=tuple(refs)),url,errors

ROADMAP_ENTRY=re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s+(20\d{2})\s*:\s*",re.I)
def anthropic_roadmap_updates(today,get=fetch_text):
    """Read dated official update history, not the mutable goals or calendar alone.
    Stable keys are independent of render/URL jitter. No state acknowledgement here.
    """
    try:
        body=get(ANTHROPIC_ROADMAP)
        if not all(norm(x) in norm(body) for x in ("Frontier Safety Roadmap","Updates","Our goals as of")):
            raise ValueError("roadmap anchors missing")
        # Restrict to the historical section before any later "updates page" links.
        section=re.split(r"\bOur goals as of\b",body,maxsplit=1,flags=re.I)[0]
        section=re.split(r"\bUpdates\b",section,maxsplit=1,flags=re.I)[-1]
        matches=list(ROADMAP_ENTRY.finditer(section))
        if len(matches)<3:raise ValueError("dated update history not established")
        docs=[]
        for i,m in enumerate(matches):
            day=dt.datetime.strptime(" ".join(m.groups()),"%B %d %Y").date()
            if not ANTHROPIC_ROADMAP_BASE_DATE<day<=today:continue
            line=section[m.end():matches[i+1].start() if i+1<len(matches) else len(section)].strip()
            line=re.sub(r"\s+\d+[.)]?\s*$","",line)
            heading=line.split(". ",1)[0][:180]
            h=heading.casefold()
            topics=(("leveling up across the board","보안 강화 목표"),("fully automated attack investigations","자동 공격 조사"),("eyes on everything","내부 모니터링"),("policy framework for targeting the pace","AI 개발 속도 정책"),("embedded third-party evaluators","독립 평가자"),("moonshot r&d","보안 연구개발"))
            topic=next((label for phrase,label in topics if phrase in h),None)
            if not topic:continue
            low=line.casefold()
            if not any(t in low for t in ("completed","achieved","published","released","target date","extended","delayed","revised","removed","retired","not met","did not meet","partially","new goal","will not")):continue
            # No invented achievement rate, completed status or legal obligations.
            # Keep the dated original change text in the report; use a neutral Korean stage label.
            key="anthropic_roadmap_"+day.isoformat().replace("-","")+"_"+hashlib.sha256(norm(heading).encode()).hexdigest()[:12]
            facts=("회사 공식 업데이트: "+day.isoformat()+" · "+topic+" 관련 변경 공지. 목표·일정·실제 달성 범위는 발표 문구로 판정.",
                   "원문 변경 내용: "+line,
                   "일정이 지났다는 사실만으로 목표 달성·법률 시행·외부 공급계약을 확정하지 않음.")
            docs.append(dict(document(key,day.isoformat(),"Anthropic","앤트로픽 "+topic+" 공식 후속 업데이트",(ANTHROPIC_ROADMAP,),("Frontier Safety Roadmap",),facts,(panel("공식 업데이트 시점",[(day.isoformat(),topic+" 변경 공지")],"","원문 기준; 실제 완료 범위는 상세 내용 확인.","timeline"),)),match_url=False))
        return docs,"retrieved_dated_update_history",[]
    except Exception as exc:
        return [],"source_access_or_parse_failed",["앤트로픽 공식 보안 로드맵 조회 제한: "+type(exc).__name__]

def collect_fsc_roadmap(doc,get):
    """One meeting, not one event per article. Check two distinct publishers.
    Detailed-source facts are not promoted from a headline or a shorter recap.
    """
    urls=doc["urls"]
    def fetch_checked(url):
        try:
            body=get(url)
            return url,body,None
        except Exception as exc:
            return url,"",canonical(url)[0]+":"+type(exc).__name__
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=list(pool.map(fetch_checked,(urls[0],urls[2],urls[3],urls[4])))
    bodies={u:b for u,b,_ in rows}
    failures=[err for _,_,err in rows if err]
    def has(url,markers):
        t=norm(bodies.get(url,""))
        return len(t)>100 and all(norm(x) in t for x in markers)
    detail=urls[0] if valid_body(doc,bodies.get(urls[0],""),urls[0]) else None
    if not detail:
        failures.append("bizwatch:detail_body_unverified")
        u,b,err=fetch_checked(urls[1]);bodies[u]=b
        if err:failures.append(err)
        if valid_body(doc,b,u):detail=u
    yna=has(urls[2],("28일","신진창","양자내성암호","1월","협의체","전자금융공동망","인증서","테스트베드","전환계획"))
    ytn=has(urls[3],("28일","신진창","양자내성암호","1월","협의체","인터넷뱅킹시스템","카드결제시스템"))
    news1=has(urls[4],("28일","신진창","2027년 2분기","2027년 4분기","2028~2030년","거래지원 모범사례","스테이블코인","법령"))
    if not detail or not (yna or ytn or news1):
        return doc,None,failures+["금융권 PQC 상세 본문 또는 독립 교차 확인 부족"]
    facts=list(doc["facts"])
    refs=[(detail,"비즈워치 상세 원문" if detail==urls[0] else "비즈워치 네이버 동일 기사")]
    if yna:
        refs.append((urls[2],"연합뉴스 독립 보도"))
        if has(urls[2],("신용정보원","코스콤","주기적으로 보고","전담조직","워킹그룹","외부업체","합동 사전 모의훈련")):
            facts.append("연합뉴스 추가: 신용정보원·코스콤도 참석. 대형사 책임자·전담조직·예산·전문인력 포함 계획과 주기적 보고, 핵심 시스템별 작업반, 외부 보안제품 암호기술 정보 공유, 공동 모의훈련 추진.")
    if ytn:refs.append((urls[3],"YTN 독립 보도"))
    if news1:
        refs.append((urls[4],"뉴스1 독립 보도(파이낸셜뉴스 게재)"))
        facts.append("뉴스1 추가: 거래지원 심사 및 보안 정보 공개, 백서 신고수리·수시공시·안전성 확보 의무와 스테이블코인 발행 심사에도 차세대 보안 요건 반영 검토. 자율규제 우선, 법제화·시행 미확정.")
    facts.append("근거 범위: 상세 기사 및 독립 보도 본문 교차 확인. 금융위 보도자료와 첨부 원문은 별도 확인 대상; 기사만으로 최종 의무·예산 확정 처리하지 않음.")
    return dict(doc,facts=tuple(facts),verified_links=tuple(refs)),detail,failures

def observe_google_policy(doc,body,today):
    # Keep the current applicable policy separate from preview / blog / navigation.
    t=plain(body)
    low=t.casefold()
    section=re.split(r"Archived versions",t,maxsplit=1,flags=re.I)[-1]
    section=re.split(r"Opens in a new tab|Privacy & Terms",section,maxsplit=1,flags=re.I)[0]
    clause=bool(re.search(r"(?:cryptanalysis|cryptograph\w*|encryption)[^.]{0,180}(?:prohibit|break|attack|weaken|compromise|reduce the security)|(?:prohibit|break|attack|weaken|compromise|reduce the security)[^.]{0,180}(?:cryptanalysis|cryptograph\w*|encryption)",section,re.I))
    if doc["key"].endswith("google_policy_preview_20261228"):
        detail=("공개 예고문에서 암호 관련 제한 문구 관측; 시행 전." if clause else "공개 예고문에 암호 해독 전용 금지 조항은 아직 확인되지 않음. 일반 보안·역공학 제한과 전용 조항을 구분.")
        return dict(doc,facts=tuple(doc["facts"])+(detail,)),True
    match=re.search(r"Last Modified\s*:\s*([A-Za-z]+\s+\d{1,2},\s+20\d{2})",t,re.I)
    if not match:raise ValueError("current policy version date missing")
    modified=dt.datetime.strptime(match.group(1),"%B %d, %Y").date()
    if "this page offers a preview" in low or "until then, the existing" in low or modified>today:
        return dict(doc,observed_status="preview_not_effective"),False
    if modified<dt.date(2027,1,5):
        return dict(doc,observed_status="current_version_not_yet_updated"),False
    if not clause:
        return dict(doc,observed_status="updated_current_policy_no_explicit_crypto_clause"),False
    return dict(doc,day=modified.isoformat(),panels=(panel("구글 약관 실제 시행 단계",[("2026.12.27","모델 안전장치 적용 개시"),(modified.isoformat(),"현행 약관 명문 확인")],"","현행 약관 본문 기준.","timeline"),)),True

def valid_body(doc,body,url=None):
    t=norm(body)
    markers=doc["markers"]
    if doc["key"].endswith("jpm_target_20261218") and canonical(url)[0]=="m.g-enews.com":
        markers=("JP모건","다이먼","7월 1일","일부 핵심 영역","전면 완료가 아니라","로이터통신","12월 18일","관계자 2명","2030년 이후","협력업체","제러미 바넘","신제품과 서비스 개발")
    return len(t)>100 and any(all(norm(s) in t for s in group) for group in (markers,)+tuple(doc.get("alternate_markers",())))

def collect_one(doc,get=fetch_text):
    if doc["key"].endswith("anthropic_security_priority_20261230"):
        return collect_anthropic_priority(doc,get)
    if doc["key"].endswith("fsc_financial_roadmap_20261228"):
        return collect_fsc_roadmap(doc,get)
    errors=[]
    for url in doc["urls"]:
        try:
            body=get(url)
            if not valid_body(doc,body,url): raise ValueError("document anchors missing")
            if doc["key"].endswith(("google_policy_preview_20261228","google_crypto_policy_live")):
                doc,ready=observe_google_policy(doc,body,dt.datetime.now(KST).date())
                if not ready:return doc,None,errors
            return doc,url,errors
        except Exception as e:
            errors.append(canonical(url)[0]+":"+type(e).__name__)
    
    return doc,None,errors

def already(doc,prior,records):
    urls={canonical(u) for u in doc["urls"]}
    known=[r for r in records if r.get("key")==doc["key"] or (doc.get("match_url",True) and canonical(r.get("url")) in urls)]
    if known:return True
    if doc["key"].removeprefix("stage:") in (prior.get("tracked_policy_event_stages") or {}): return True
    return doc.get("match_url",True) and any(canonical(v.get("url")) in urls for v in (prior.get("seen") or {}).values())

def enrich():
    from scripts.ai_safety_policy_delivery import read_manifest,write_manifest,blocked_records,is_blocked
    pending=OUT/(PREFIX+"_pending_state.json")
    old=ROOT/"data"/(PREFIX+"_state.json")
    state=json.loads(pending.read_text(encoding="utf-8"))
    prior=json.loads(old.read_text(encoding="utf-8"))
    records=read_manifest()
    held=blocked_records()
    today=dt.datetime.now(KST).date()
    health={}
    eligible=[]
    for doc in DOCS:
        if already(doc,{},held): health[doc["key"]]="journal_blocked_no_blind_replay"
        elif already(doc,prior,records): health[doc["key"]]="prior_or_current_batch_record_no_replay"
        elif today<dt.date.fromisoformat(doc["day"]): health[doc["key"]]="scheduled_followup_not_due" if doc.get("followup") else "not_yet_published"
        elif not doc.get("followup") and today>RECOVERY_END: health[doc["key"]]="outside_targeted_recovery_window"
        else: eligible.append(doc)
    # Preserve the base watcher event limit and defer excess recoveries without marking seen.
    remaining=max(0,5-int(state.get("last_collection",{}).get("new_events") or 0))
    for doc in eligible[remaining:]:health[doc["key"]]="deferred_no_checkpoint"
    with ThreadPoolExecutor(max_workers=5) as pool:
        observed=list(pool.map(collect_one,eligible[:remaining]))
    roadmap_docs,roadmap_health,roadmap_errors=anthropic_roadmap_updates(today)
    health["anthropic_frontier_security_roadmap"]=roadmap_health
    capacity=max(0,remaining-len(observed))
    for rd in roadmap_docs:
        if already(rd,{},held):health[rd["key"]]="journal_blocked_no_blind_replay"
        elif already(rd,prior,records):health[rd["key"]]="prior_or_current_batch_record_no_replay"
        elif capacity<=0:health[rd["key"]]="deferred_no_checkpoint"
        else:
            observed.append((rd,ANTHROPIC_ROADMAP,[]))
            capacity-=1
    lines=[];panels=[];added=[];errors=list(roadmap_errors)
    for doc,url,failures in observed:
        key=doc["key"]
        if failures:print("ai_policy_source_attempts="+key+" "+";".join(failures))
        if not url and doc.get("observed_status"):
            health[key]=doc["observed_status"]
            continue
        if not url:
            health[key]="source_access_or_parse_failed"
            errors.append("PQC·사이버 정량 원천 조회 제한: "+key)
            continue
        health[key]="publisher_body_verified" if not failures else "alternate_body_verified_primary_limited"
        korean_report=key.endswith("jpm_target_20261218") and canonical(url)[0]=="m.g-enews.com"
        source_label="글로벌이코노믹(로이터 인용)" if korean_report else doc["source"]
        if korean_report:health[key]="korean_attributed_body_verified_original_runner_limited"
        event=dict(key=key,title=doc["title"],entity=source_label,category="양자보안·사이버 정량 근거",url=url)
        if is_blocked(event,held+records+added): continue
        if failures: errors.append("원출처 조회 제한·대체 본문 확인: "+key)
        lines.extend(["","<b>"+html.escape("누락 복구 | "+doc["day"]+" · "+doc["title"])+"</b>",
                      "• 근거: "+("발행사 원자료" if doc["issuer"] else "언론 보도·목표/계획, 당사자 확정과 구분")])
        lines.extend("• "+html.escape(f) for f in doc["facts"])
        if key.endswith("jpm_target_20261218"):
            if korean_report:
                lines.append("• 로이터 원문 및 동일 기사 재게시본 12/20 수동 직접 열람 완료. 실행 환경 영문 원문 HTTP 접근 실패; 글로벌이코노믹 인용 보도의 날짜·일부 도입·공급업체·기존 은행권 일정·CFO 내용 대조 후 발송. 독립적인 별도 확인 아님.")
                lines.append('<a href="'+doc["urls"][0]+'">로이터 12/18 원문 (수동 검증)</a>')
            cfo="https://www.jpmorganchase.com/content/dam/jpmc/jpmorgan-chase-and-co/investor-relations/documents/events/2026/jpmorganchase-to-present-at-the-goldman-sachs-us-financial-services-conference/jpm-at-gs-fin-serv-conf-2026-transcript.pdf"
            try:
                ct=norm(fetch_text(cfo))
                if not all(norm(x) in ct for x in ("December 9, 2026","post-quantum cryptography","new products and services","current projections")):raise ValueError("CFO transcript anchors missing")
                lines.append('<a href="'+cfo+'">JP모건 12/9 CFO 공식 전사</a>')
            except Exception:
                errors.append("JP모건 CFO 전사 자동 조회 제한; 12/20 수동 검증 및 로이터 내용과 구분")
                lines.append('<a href="'+cfo+'">CFO 공식 전사 링크 (이번 자동조회 제한)</a>')
        if key.endswith("trendforce_hardware_20261211"):
            lines.append('<a href="https://img.trendforce.com/News/2026/12/20261211_181009_tf-press-center--10-.jpg">TrendForce 12/11 원본 기업 표(12/20 수동 열람)</a>')
        for p in doc["panels"]:
            if p["mode"]=="compare" and len(p["rows"])==2:
                a,b=p["rows"]; lines.append("• "+html.escape(p["title"]+": "+f"{a[0]} {a[1]:,g}{p['unit']} → {b[0]} {b[1]:,g}{p['unit']}"))
        lines.append('<a href="'+html.escape(url,quote=True)+'">확인 출처: '+html.escape(source_label)+"</a>")
        for link,label in doc.get("verified_links",()):
            if link!=url:lines.append('<a href="'+html.escape(link,quote=True)+'">'+html.escape(label)+"</a>")
        added.append(event);panels.extend(dict(p,note=p["note"]+" | "+source_label+" "+doc["day"]) for p in doc["panels"])
        state.setdefault("tracked_policy_event_stages",{})[key.removeprefix("stage:")]={"source_url":url,"source":source_label,"status":"issuer_body_verified" if doc["issuer"] else "reported_body_verified_not_issuer","published_date":None if doc.get("observed_only") else doc["day"],"observed_date":today.isoformat(),"first_seen_at":dt.datetime.now(UTC).isoformat()}
    c=state.setdefault("last_collection",{})
    c["policy_evidence_health"]=health
    c["errors"]=list(c.get("errors") or [])+errors
    if errors:c["source_access_limited"]=True;c["all_sources_verified"]=False
    if added:
        alert=OUT/(PREFIX+"_alert.html")
        body=alert.read_text(encoding="utf-8") if alert.exists() else ""
        alert.write_text(body+"\n"+"\n".join(lines)+"\n",encoding="utf-8")
        c["new_events"]=int(c.get("new_events") or 0)+len(added)
        title=OUT/(PREFIX+"_alert_title.txt")
        title.write_text("AI 안전표준·보안산업 정책 Watch · 중요 변화 "+str(c["new_events"])+"건\n",encoding="utf-8")
        write_manifest(records+added)
    pending.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (OUT/(PREFIX+"_panels.json")).write_text(json.dumps(panels,ensure_ascii=False),encoding="utf-8")
    status=OUT/(PREFIX+"_status.md")
    s=status.read_text(encoding="utf-8")
    s=re.sub(r"(- 신규 중요 사건: )\d+건",lambda m:m[1]+str(c.get("new_events",0))+"건",s,count=1)
    s=re.sub(r"(- 오류: )\d+건",lambda m:m[1]+str(len(c["errors"]))+"건",s,count=1)
    if errors:s=re.sub(r"(?m)^- 원천자료 완전성:.*$","- 원천자료 완전성: 조회 제한 있음 — 신규 없음 확정 불가",s,count=1)
    status.write_text(s+"\n- 정량·PQC 직접 출처: "+json.dumps(health,ensure_ascii=False)+"\n",encoding="utf-8")
    print("ai_policy_evidence_added="+str(len(added))+" source_errors="+str(len(errors)))

PAIR=re.compile(r"(?P<a>-?\d[\d,]*(?:\.\d+)?)\s*(?P<u>%|억원|조원|억달러|건|개|명|바이트|일|시간|배)\s*→\s*(?:(?:20\d{2}년\s*)?(?:\d{1,2}월|[1-4]분기|전년|올해|기존|신규|현재)\s*)?(?P<b>-?\d[\d,]*(?:\.\d+)?)\s*(?P=u)(?![\w%])")
def explicit_pairs(body):
    rows=[]
    for line in body.splitlines():
        p=plain(line)
        for m in PAIR.finditer(p):
            a,b=(float(m[x].replace(",","")) for x in ("a","b"))
            if not all(math.isfinite(x) for x in (a,b)):continue
            # Do not convert estimates, ranges, dates, subsets or cross-scope values
            # into exact trend charts. Such data remain in the original report.
            if any(x in p for x in ("포함 관계","미확인","미공개","미만","초과","이상","추정","서로 다른","약 ","최대","최소")):continue
            label=p[:m.start()].strip(" •:") or "본문의 명시적 비교"
            if len(label)>120:label=label[-120:]
            rows.append(panel(label,[("기존",a),("신규",b)],m["u"],"본문의 동일 단위 화살표 비교: "+p[:260]))
    return rows

def render(body,structured,fonts,outdir=OUT):
    from PIL import Image,ImageDraw,ImageFont
    reg,bold,index=fonts
    W=1080; H=2240; pages=[]; im=None; draw=None; y=0
    from functools import lru_cache
    @lru_cache(maxsize=32)
    def font(n,b=False):
        f=ImageFont.truetype(bold if b else reg,n,index=index)
        if reg==bold:
            try:
                axes=f.get_variation_axes()
                values=[min(a["maximum"],max(a["minimum"],700 if b else 500)) if a["name"].lower() in (b"weight","weight") else a["default"] for a in axes]
                f.set_variation_by_axes(values)
            except (OSError,ValueError,AttributeError,TypeError):pass
        return f
    def wrap(text,size=29,b=False,width=960):
        f=font(size,b); lines=[]; line=""
        for ch in str(text):
            if line and draw.textlength(line+ch,font=f)>width:
                lines.append(line);line=ch
            else:line+=ch
        if line:lines.append(line)
        return lines or [""]
    def close():
        if im is None:return
        path=outdir/(PREFIX+"_report_"+str(len(pages)+1)+".png")
        im.crop((0,0,W,min(H,y+45))).save(path,optimize=True)
        if path.stat().st_size>9_000_000:raise ValueError("PNG exceeds safe photo size")
        pages.append(path)
    def start():
        nonlocal im,draw,y
        im=Image.new("RGB",(W,H),"#f3f6fa");draw=ImageDraw.Draw(im)
        draw.rectangle((0,0,W,140),fill="#142d48")
        draw.text((42,18),"AI 보안 감시 · 실제 근거",font=font(28,True),fill="#c3dcf5")
        draw.text((42,58),"양자보안·정책·산업 변화",font=font(40,True),fill="white")
        draw.text((42,111),dt.datetime.now(KST).strftime("%Y.%m.%d %H:%M KST")+"  |  "+str(len(pages)+1)+"쪽",font=font(20),fill="white")
        y=160
    def fmt(v):return f"{float(v):,.6f}".rstrip("0").rstrip(".")
    def ensure(h):
        if h>H-220:raise ValueError("panel too tall")
        if y+h>H-60:close();start()
    def write(text,size=29,b=False,color="#172e46",indent=45,width=960):
        nonlocal y
        wrapped=wrap(text,size,b,width)
        if len(wrapped)*(size+14)<=H-220:ensure(len(wrapped)*(size+14))
        for s in wrapped:
            ensure(size+14)
            box=draw.textbbox((indent,y),s,font=font(size,b))
            if box[2]>W-20 or box[3]>H-10:raise ValueError("text clipping")
            draw.text((indent,y),s,font=font(size,b),fill=color);y+=size+14
    start()
    pairs=explicit_pairs(body)
    panels=list(structured)
    for p in pairs:
        vs=[v for _,v in p["rows"]]
        if not any([v for _,v in q["rows"]]==vs and q["unit"]==p["unit"] for q in panels):
            panels.append(p)
    if not panels:
        write("핵심 판정 · 확인된 사건 및 단계",35,True)
        write("자동 추출된 비교 수치 없음 · 원문 수치는 본문 참조",27)
        for step in ("발표·보도 근거 확인","계약·검증·시행 단계 분리","후속 실적·발주 확인"):
            ensure(90);draw.rounded_rectangle((45,y,1030,y+65),radius=12,fill="#dce9f6")
            draw.text((65,y+9),step,font=font(32,True),fill="#183c64");y+=82
    chart_count=0
    for p in panels:
        # Keep title, values, chart and source together for typical panels.
        estimate=175+len(p["rows"])*126+len(wrap(p["note"],23))*37+len(wrap(p["title"],34,True))*48
        ensure(min(estimate,H-220))
        write(p["title"],34,True)
        if p["mode"]=="timeline":
            connect=not any(t in p["title"] for t in ("서로 다른 대상","범위","범위 다름"))
            for i,(label,value) in enumerate(p["rows"]):
                label_lines=wrap(label,25,width=925)
                value_lines=wrap(str(value),33,True,width=925)
                h=18+len(label_lines)*34+len(value_lines)*43
                ensure(h+22)
                draw.rounded_rectangle((45,y,1030,y+h),radius=12,fill="#e2edf8")
                ty=y+7
                for line in label_lines:
                    draw.text((65,ty),line,font=font(25),fill="#48647d");ty+=34
                for line in value_lines:
                    draw.text((65,ty),line,font=font(33,True),fill="#245f9c");ty+=43
                y+=h+16
                if connect and i<len(p["rows"])-1:
                    draw.polygon([(534,y-12),(546,y-12),(540,y)],fill="#779ab9")
        else:
            vals=[float(v) for _,v in p["rows"]]
            if not all(math.isfinite(v) for v in vals):raise ValueError("nonfinite data")
            mx=max([abs(v) for v in vals]+[1e-12])
            if p["mode"]=="compare" and len(vals)==2:
                a,b=vals
                delta=(f"{b-a:+.1f}%p" if p["unit"]=="%" else (f"{b/a:.2f}배" if a>0 and b>=0 else f"{b-a:+,.2f}"))
                write(f"{fmt(a)} → {fmt(b)}{p['unit']}  |  {delta}",38,True,"#b23f36" if b>a else "#245f9c")
                if p["unit"]=="배" and a>0:
                    write(f"기준 대비 {(b/a-1)*100:+,.1f}% · 상대지수 차이 {b-a:+,.1f}",25,True)
                elif p["unit"]!="%":write("증감 "+f"{b-a:+,.2f}".rstrip("0").rstrip(".")+" "+p["unit"],25,True)
            elif p["mode"]=="scenario" and len(vals)==2:
                a,b=vals;write(f"{fmt(a)} / {fmt(b)}{p['unit']}  |  +{(b/a-1)*100:.1f}%",36,True,"#b23f36")
            elif p["mode"]=="cross_section":write("종가 등락률 비교",32,True,"#245f9c")
            else:write(" / ".join(fmt(v) for v in vals)+" "+p["unit"],36,True,"#245f9c")
            for i,((label,_),v) in enumerate(zip(p["rows"],vals)):
                ensure(105);write(f"{label}: {fmt(v)}{p['unit']}",28,True)
                draw.line((50,y+14,1025,y+14),fill="#c7d4e1",width=2)
                if min(vals)<0:
                    z=535;end=z+int(465*v/mx)
                    draw.rectangle((min(z,end),y,max(z,end),y+31),fill="#be5147" if v<0 else "#2469aa")
                else:draw.rectangle((50,y,50+int(975*v/mx),y+31),fill="#2469aa" if p["mode"]=="cross_section" or i==len(vals)-1 else "#93b5d5")
                y+=50
            chart_count+=1
        write(p["note"],23,False,"#48647d")
        y+=18
    if pairs and chart_count==0:raise ValueError("numeric comparisons without charts")
    ensure(190)
    write("전체 알림 본문 · 근거와 다음 조건",35,True)
    for raw in body.splitlines():
        line=plain(raw).strip()
        if line:
            if "<b>" in raw:ensure(160)
            write(line,32,"<b>" in raw)
    close()
    if not pages:raise ValueError("no PNG")
    # Check generated images, dimensions, decoding and nonempty chart layout.
    for path in pages:
        with Image.open(path) as pic:
            pic.verify()
        with Image.open(path) as pic:
            if pic.width!=W or not 160<pic.height<=H:raise ValueError("invalid PNG dimensions")
    return pages,dict(status="rendered",pages=len(pages),numeric_charts=chart_count,explicit_pairs=len(pairs),structured_panels=len(structured),quality_scope="known verified panels and exact same-unit comparisons; unstructured data may need additional adapters")


def compact_financial_roadmap(block):
    """Approved factual layout for the verified Dec 28 meeting only.
    Never condense a changed/unrecognized body. Preserve additional lines and
    every verified source; the full original remains in the report and artifact.
    """
    doc=next(d for d in DOCS if d["key"].endswith("fsc_financial_roadmap_20261228"))
    header="<b>"+html.escape("누락 복구 | "+doc["day"]+" · "+doc["title"])+"</b>"
    lines=block.splitlines()
    required=["• "+html.escape(f) for f in doc["facts"]]
    if header not in lines or not all(line in lines for line in required):
        return block
    known=set(required+[header,"• 근거: 언론 보도·목표/계획, 당사자 확정과 구분"])
    detail_y="• 연합뉴스 추가: 신용정보원·코스콤도 참석. 대형사 책임자·전담조직·예산·전문인력 포함 계획과 주기적 보고, 핵심 시스템별 작업반, 외부 보안제품 암호기술 정보 공유, 공동 모의훈련 추진."
    detail_n="• 뉴스1 추가: 거래지원 심사 및 보안 정보 공개, 백서 신고수리·수시공시·안전성 확보 의무와 스테이블코인 발행 심사에도 차세대 보안 요건 반영 검토. 자율규제 우선, 법제화·시행 미확정."
    caveat="• 근거 범위: 상세 기사 및 독립 보도 본문 교차 확인. 금융위 보도자료와 첨부 원문은 별도 확인 대상; 기사만으로 최종 의무·예산 확정 처리하지 않음."
    has_y=detail_y in lines
    has_n=detail_n in lines
    known.update((detail_y,detail_n,caveat))
    # Each section carries the underlying facts, not invented progress/metrics.
    out=[
        "<b>12/28 | 금융권 양자내성암호(PQC) 전환</b>",
        "<b>핵심 변화</b>",
        "• 12/23 위원장 주재 예정 → 12/28 신진창 부위원장 주재 간담회 개최(보도).",
        "• 2027년 1월 민관 협의체 출범 예정. 로드맵·가이드라인 최종 확정 전.",
        "",
        "<b>1. 전환 대상·절차</b>",
        "• 공동망: 인증서·기관 간 통신 동시 교체, 커진 암호키·전자서명에 맞춰 거래 메시지·통신규약 통일.",
        "• 대형 금융사: 인터넷뱅킹·카드결제 우선, 금감원에 전환계획 제출.",
        "• 5단계: 준비 → 현황 파악 → 핵심 시스템 → 전면 확대 → 완료.",
        "• 회사 규모·시스템 중요도별 일정. 국가 중요 시스템 2031년 목표와 금융권 전체 기한은 별개.",
        "",
        "<b>2. 기관별 역할</b>",
        "• 참석: 금감원·금융결제원·금융보안원·업권별 협회·디지털자산거래소 공동협의체(DAXA)"+("·신용정보원·코스콤." if has_y else "."),
        "• 금융결제원: 모의 서버·시험 인증기관으로 인증서 발급·폐기, 암호통신, 피크 처리속도·지연·호환성 검증. 중소 금융사·핀테크 개방 및 PQC 프로그램 제공.",
        "• 금융보안원: 암호자산 목록 기준·기술 검토. 금융결제원과 비상계획, 기존 암호·PQC 병행.",
    ]
    if has_y:
        out += ["• 대형사 계획: 책임자·전담조직·예산·인력 포함 및 주기적 보고. 작업반·공급사 암호정보 공유·공동 모의훈련 추진."]
    out += [
        "",
        "<b>3. 디지털자산 일정(계획)</b>",
        "• 2027년 2분기: 지갑 공개키 노출 최소화 자율규제.",
        "• 2027년 하반기: 코인 상장 심사에 양자보안 반영.",
        "• 2027년 4분기: 이용자 인증·통신 우선 전환.",
        "• 2028~2030년: 나머지 전산시스템으로 확대.",
        "• 온라인 지갑 최소 필요자산, 오프라인 지갑 공개키 노출 주소 보관 제한 방향.",
    ]
    if has_n:
        out+=["• 법제화 검토: 거래지원·보안 공개, 백서 신고·수시공시·안전성 의무 및 스테이블코인 발행 심사."]
    else:
        out+=["• 향후 관련 법령 반영 계획."]
    out += [
        "",
        "<b>4. 투자 의미·다음 확인</b>",
        "• 장기 암호데이터 보호·기관 간 호환성 대응. 인증서·전자서명·키관리·암호모듈·하드웨어 보안 모듈(HSM)·가상사설망(VPN)·금융 전산·시험/전환 수요.",
        "• 예산·공급사·발주·매출 미공개. 서비스 중단·호환성·처리 지연 위험.",
        "• 다음: 협의체 실제 출범 → 기준 확정 → 공동 시험환경 발주 → 은행별 계획·실증·검수·장애 복구 검증.",
        "",
        "<b>확인 수준</b>: 언론 본문 교차 확인. 금융위 원문·첨부, 최종 의무·예산·법제화·시행은 미확정 또는 미확인. 전체 근거는 동봉 PNG."
    ]
    extra=[line for line in lines if line.strip() and line not in known]
    if extra:out.extend(["",*extra])
    return "\n".join(out)

def readable_alert(body):
    """Presentation only: known factual layout plus lossless formatting.
    Unknown alerts are never truncated, rewritten or reduced to a top-N list.
    HTML links, stage qualifiers and all figures remain intact.
    """
    blocks=re.split(r"(?m)(?=^<b>누락 복구 \| )",body)
    body="\n".join(compact_financial_roadmap(b) for b in blocks if b.strip())
    out=[];links=[]
    def flush_links():
        if links:
            out.append(" · ".join(links))
            links.clear()
    for raw in body.splitlines():
        line=raw.strip()
        if re.fullmatch(r'<a href="[^"]+">[^<]*</a>',line):
            links.append(line)
            continue
        flush_links()
        if not line:
            if out and out[-1]!="":out.append("")
            continue
        if re.fullmatch(r"<b>[^<]+</b>",line) and out and out[-1]!="":
            out.append("")
        # Separate long plain-text bullets at sentence/semicolon boundaries.
        # Do not break any HTML tags, entities, links, decimals or numbers.
        if line.startswith("• ") and len(line)>100 and not any(x in line for x in ("<",">","&")):
            parts=re.split(r"(?<=[가-힣][.])\s+|(?<=[가-힣0-9];)\s+",line[2:])
            line="• "+parts[0]
            more=["  - "+p for p in parts[1:] if p]
        else:
            more=[]
        m=re.match(r"^(• )([^<>:&]{2,24}): (.+)$",line)
        if m:line=m[1]+"<b>"+m[2]+"</b>: "+m[3]
        out.extend([line,*more])
    flush_links()
    return "\n".join(out).strip()+"\n"


def prepare():
    from scripts.ai_safety_policy_japan_statistics import dependencies
    alert=OUT/(PREFIX+"_alert.html")
    for p in OUT.glob(PREFIX+"_report_*.png"):p.unlink()
    quality=OUT/(PREFIX+"_report_quality.json")
    quality.unlink(missing_ok=True)
    if not alert.exists() or not alert.read_text(encoding="utf-8").strip():return
    pp=OUT/(PREFIX+"_panels.json")
    structured=json.loads(pp.read_text(encoding="utf-8")) if pp.exists() else []
    title=OUT/(PREFIX+"_alert_title.txt")
    body=(title.read_text(encoding="utf-8")+"\n" if title.exists() else "")+alert.read_text(encoding="utf-8")
    paths,result=render(body,structured,dependencies())
    quality.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print("ai_policy_report_pages="+str(len(paths))+" numeric_charts="+str(result["numeric_charts"]))

def report_paths():
    paths=sorted(OUT.glob(PREFIX+"_report_*.png"),key=lambda p:int(p.stem.rsplit("_",1)[-1]))
    q=json.loads((OUT/(PREFIX+"_report_quality.json")).read_text(encoding="utf-8"))
    if not paths or q.get("status")!="rendered" or len(paths)!=q["pages"]:raise ValueError("PNG quality gate failed")
    return paths

def selftest():
    for doc in DOCS:
        fixture=" ".join(doc["markers"])+(" context "*30)
        assert valid_body(doc,fixture)
        assert not valid_body(doc,"unrelated page")
        assert already(doc,{"seen":{"x":{"url":doc["urls"][0]}}},[])==doc.get("match_url",True)
        assert already(doc,{},[{"key":doc["key"],"url":"https://example.invalid"}])
        assert not already(doc,{},[])
    gd=next(d for d in DOCS if d["key"].endswith("google_cryptanalysis_rollout_20261227"))
    assert not valid_body(gd,"December 27, 2026 Dedicated cryptanalysis safeguards for Gemini")
    assert not valid_body(gd," ".join(x for x in gd["markers"] if x!="started rolling out safeguards"))
    live=next(d for d in DOCS if d["key"].endswith("google_crypto_policy_live"))
    old="Generative AI Prohibited Use Policy Last Modified: December 17, 2024 Do not compromise the security."
    today=dt.date(2027,1,5)
    assert observe_google_policy(live,old,today)[0]["observed_status"]=="current_version_not_yet_updated"
    new=old.replace("December 17, 2024","January 5, 2027")
    assert observe_google_policy(live,new,today)[0]["observed_status"]=="updated_current_policy_no_explicit_crypto_clause"
    assert observe_google_policy(live,new+" Do not develop attacks on widely used cryptography.",today)[1]
    assert not observe_google_policy(live,new+" This page offers a preview.",today)[1]
    assert not already(live,{"seen":{"x":{"url":live["urls"][0]}}},[])
    fsc=next(d for d in DOCS if d["key"].endswith("fsc_financial_roadmap_20261228"))
    detail=" ".join(fsc["markers"])+" 상세 본문 "*40
    cross="28일 신진창 양자내성암호 1월 협의체 인터넷뱅킹시스템 카드결제시스템 "+"독립 기사 "*40
    def fsc_fixture(u):
        if u==fsc["urls"][0]:return detail
        if u==fsc["urls"][3]:return cross
        raise OSError("synthetic unavailable")
    fd,fu,fe=collect_one(fsc,fsc_fixture)
    assert fu==fsc["urls"][0] and len(fd["verified_links"])==2
    assert collect_one(fsc,lambda u:detail if u==fsc["urls"][0] else "unrelated")[1] is None
    assert collect_one(fsc,lambda u:"제목만 금융권 PQC 전환 간담회")[1] is None
    def fsc_alternate(u):
        if u==fsc["urls"][1]:return detail
        if u==fsc["urls"][3]:return cross
        raise OSError("synthetic unavailable")
    assert collect_one(fsc,fsc_alternate)[1]==fsc["urls"][1]
    assert not already(fsc,{"tracked_policy_event_stages":{"policy_evidence:fsc_meeting_20261220":{}}},[])
    assert already(fsc,{},[{"key":fsc["key"],"url":fsc["urls"][1]}])
    from scripts.ai_safety_policy_watch import qsec_stage
    def official(title):
        return {"title":title,"published_at":"2027-01-15T00:00:00+00:00","url":"https://www.fsc.go.kr/example","publisher_url":"https://www.fsc.go.kr","source":"금융위원회"}
    assert qsec_stage(official("금융권 PQC 전환 협의체 출범"))==("qsec_kr","financial_coordination_started_2027-01-15")
    assert qsec_stage(official("금융권 PQC 공동 테스트베드 구축 완료"))==("qsec_kr","financial_testbed_ready_2027-01-15")
    assert qsec_stage(official("금융권 PQC 전환 협의체 출범 예정")) is None
    assert qsec_stage(official("금융권 PQC 공동 테스트베드 구축 추진")) is None
    am=next(d for d in DOCS if d["key"].endswith("anthropic_security_priority_20261230"))
    main_text=" ".join(am["markers"])+" body "*40
    rt="Dec 30 Anthropic source code employee data model weights reallocating January security milestones or standards could not establish whether the same actor "+" body "*40
    def am_fixture(u):
        if u==am["urls"][0]:return main_text
        if u==am["urls"][2]:return rt
        if u==ANTHROPIC_ESSAY:return " ".join(ANTHROPIC_ESSAY_MARKERS)
        if u==ANTHROPIC_ROADMAP:return " ".join(ANTHROPIC_ROADMAP_MARKERS)
        raise OSError("synthetic unavailable")
    av,au,ae=collect_one(am,am_fixture)
    assert au==am["urls"][0] and not av["issuer"] and len(av["facts"])>len(am["facts"]) and ae
    assert any(p["rows"]==[("완전·거의 완전 충족",60),("대체로 충족",80)] for p in av["panels"])
    assert collect_one(am,lambda u:main_text if u==am["urls"][0] else "unrelated")[1] is None
    # Real alternative paths inspected 12/31: Statesman full statement + CNA Reuters body.
    def am_cna_fixture(u):
        if u==am["urls"][5]:return main_text
        if u==am["urls"][4]:return rt
        if u==ANTHROPIC_ESSAY:return " ".join(ANTHROPIC_ESSAY_MARKERS)
        if u==ANTHROPIC_ROADMAP:return " ".join(ANTHROPIC_ROADMAP_MARKERS)
        raise OSError("synthetic primary unavailable")
    fallback,source_url,fallback_errors=collect_one(am,am_cna_fixture)
    assert source_url==am["urls"][5] and fallback["source"].startswith("The Statesman") and not fallback["issuer"]
    assert any(link==am["urls"][4] and "CNA" in label for link,label in fallback["verified_links"])
    assert fallback_errors and already(am,{},[{"key":am["key"],"url":am["urls"][4]}])
    assert collect_one(am,lambda u:main_text if u==am["urls"][5] else "unrelated")[1] is None
    assert collect_one(am,lambda u:rt if u==am["urls"][4] else "unrelated")[1] is None
    assert collect_one(am,lambda u:main_text if u==am["urls"][5] else "Dec 30 Anthropic headline")[1] is None
    # Secondary detailed reporting has its own markers rather than pretending to be a verbatim quote.
    aa_fixture="31 December 2026 Dario Amodei Wednesday security its top priority in the new year reassigned starting in January avoided being compromised luck democracies intellectual property even if it slows down model development coordinated increases legislation computing resources specific security milestones"
    av2,au2,ae2=collect_one(am,lambda u:aa_fixture if u==am["urls"][6] else rt if u==am["urls"][4] else "unrelated")
    assert au2==am["urls"][6] and av2["source"].startswith("Anadolu") and any("발언 전문 미확인" in x for x in ae2)
    assert already(am,{},[{"key":am["key"],"url":am["urls"][3]}])
    hist="Frontier Safety Roadmap Updates October 19, 2026: Moonshot R&D projects. Completed prototype. December 15, 2026: Moving toward eyes on everything. Completed security subgoal. December 18, 2026: Policy proposal on embedded third-party evaluators. Published principles. "
    old_goals=" Our goals as of December 18th, 2026 Security Target: July 1, 2027 See more on our updates page."
    future=" January 15, 2027: Policy framework for targeting the pace of AI development. We published a policy proposal. "
    rd,rh,re_err=anthropic_roadmap_updates(dt.date(2027,1,15),lambda _:hist+future+old_goals)
    assert len(rd)==1 and rd[0]["match_url"] is False and not re_err
    assert not anthropic_roadmap_updates(dt.date(2027,1,15),lambda _:hist+old_goals)[0]
    assert anthropic_roadmap_updates(dt.date(2027,1,15),lambda _:"blocked")[1]=="source_access_or_parse_failed"
    assert not anthropic_roadmap_updates(dt.date(2027,1,1),lambda _:hist+future+old_goals)[0]
    assert already(rd[0],{},[{"key":rd[0]["key"],"url":ANTHROPIC_ROADMAP}])
    from scripts.ai_safety_policy_watch import cyber_market_stage
    def future_news(t,date="2027-01-16"):
        return {"title":t,"published_at":date+"T00:00:00+00:00","source":"Reuters","publisher_url":"https://www.reuters.com","url":"https://news.google.com/rss/articles/example"}
    assert cyber_market_stage(future_news("Anthropic resumes pretraining after security review"))==("cyber_market","frontier_anthropic_training_resumed_2027-01-16")
    assert cyber_market_stage(future_news("Anthropic extends pretraining pause over security"))==("cyber_market","frontier_anthropic_training_delayed_2027-01-16")
    assert cyber_market_stage(future_news("Anthropic plans to resume pretraining after security review")) is None
    assert cyber_market_stage(future_news("Anthropic resumes pretraining after security review","2026-12-30")) is None
    assert cyber_market_stage(future_news("US lawmakers introduce bill tying AI research compute to security standards"))==("cyber_market","frontier_compute_bill_introduced_2027-01-16")
    assert len(explicit_pairs("신고 1,300건 → 22,300건"))==1
    assert not explicit_pairs("약 1,300건 → 22,300건 초과")
    assert not explicit_pairs("5개 → 30억원")
    assert not explicit_pairs("기존 2027년 → 2030년")
    assert 1184/32==37 and 2420/64==37.8125
    # Same Reuters story republication: full body anchors required, not a title-only fallback.
    jpm=DOCS[0]
    assert any("investing.com" in u for u in jpm["urls"])
    def fixture_get(u):
        if "investing.com" not in u:raise OSError("blocked")
        return " ".join(jpm["markers"])+(" Reuters full body fixture "*20)
    _,resolved,failures=collect_one(jpm,fixture_get)
    assert resolved and "investing.com" in resolved and failures
    assert not valid_body(jpm,"Reuters Dimon July 1 headline")
    ko=jpm["urls"][-1]
    ko_fixture="JP모건 다이먼 7월 1일 일부 핵심 영역 전면 완료가 아니라 로이터통신 12월 18일 관계자 2명 2030년 이후 협력업체 제러미 바넘 신제품과 서비스 개발 "+("확인 "*40)
    assert valid_body(jpm,ko_fixture,ko)
    assert not valid_body(jpm,ko_fixture.replace("전면 완료가 아니라",""),ko)
    # No Telegram network requests in the regression. Use runner's existing
    # image dependency helper; preview never enters the real send manifest.
    from scripts.ai_safety_policy_japan_statistics import dependencies
    with tempfile.TemporaryDirectory() as td:
        p=pathlib.Path(td)
        paths,q=render("검증된 표준 예시\n• 신고 12% → 31%\n• 계약 범위 미확정",
                      DOCS[2]["panels"],dependencies(),p)
        assert paths and q["numeric_charts"]>=2
        paths,q=render("정책 회의 개최 계획 보도\n• 시행 확정 아님",[],dependencies(),p)
        assert paths and q["numeric_charts"]==0
    # Verify actual previously delivered factual layout without replaying it.
    fsc=next(d for d in DOCS if d["key"].endswith("fsc_financial_roadmap_20261228"))
    original="\n".join(["<b>"+html.escape("누락 복구 | "+fsc["day"]+" · "+fsc["title"])+"</b>","• 근거: 언론 보도·목표/계획, 당사자 확정과 구분",*["• "+html.escape(f) for f in fsc["facts"]],
        "• 연합뉴스 추가: 신용정보원·코스콤도 참석. 대형사 책임자·전담조직·예산·전문인력 포함 계획과 주기적 보고, 핵심 시스템별 작업반, 외부 보안제품 암호기술 정보 공유, 공동 모의훈련 추진.",
        "• 뉴스1 추가: 거래지원 심사 및 보안 정보 공개, 백서 신고수리·수시공시·안전성 확보 의무와 스테이블코인 발행 심사에도 차세대 보안 요건 반영 검토. 자율규제 우선, 법제화·시행 미확정.",
        "• 근거 범위: 상세 기사 및 독립 보도 본문 교차 확인. 금융위 보도자료와 첨부 원문은 별도 확인 대상; 기사만으로 최종 의무·예산 확정 처리하지 않음.",
        *['<a href="'+u+'">원문</a>' for u in (fsc["urls"][0],*fsc["urls"][2:])]])
    short=readable_alert(original)
    for value in ("12/23","12/28","2027년 1월","2031년","5단계","2027년 2분기","2027년 하반기","2027년 4분기","2028~2030년","신용정보원","코스콤","스테이블코인","발주·매출 미공개","금융위 원문·첨부","PQC"):
        assert value in short,value
    for url in (fsc["urls"][0],*fsc["urls"][2:]):assert url in short
    assert len(plain(short))<len(plain(original))
    assert "신규 확인 78억원" in readable_alert(original+"\n• 신규 확인 78억원")
    assert "신용정보원" not in readable_alert("\n".join(x for x in original.splitlines() if not x.startswith("• 연합뉴스 추가:")))
    unknown="• 확인: 1,300건 → 22,300건 이상. 공급계약 미확정.\n<a href=\"https://example.invalid/a\">원문</a>"
    assert norm(plain(unknown))==norm(plain(readable_alert(unknown)))
    # Preview artifact is not an alert and is never used by the send step.
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/(PREFIX+"_readability_preview.html")).write_text(short,encoding="utf-8")
    print("ai_policy_readability_regression=PASS full_chars="+str(len(plain(original)))+" readable_chars="+str(len(plain(short))))
    print("ai_policy_evidence_regression=PASS")

if __name__=="__main__":
    if sys.argv[1:]==["--selftest"]:selftest()
    elif sys.argv[1:]==["--enrich"]:enrich()
    elif sys.argv[1:]==["--render"]:prepare()
    else:raise SystemExit("select --selftest, --enrich or --render")
