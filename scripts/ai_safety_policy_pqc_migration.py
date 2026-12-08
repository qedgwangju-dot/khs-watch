"""Official PQC migration evidence, isolated to the AI safety policy watcher."""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import re
import unicodedata
from urllib.parse import urlsplit, parse_qs
from concurrent.futures import ThreadPoolExecutor

PREFIX="qsec_migration_"
CSA_KEY=PREFIX+"alliance:joint_action_20261204"
CHROME_KEY=PREFIX+"chrome:p256_ca_cutoff_20261203"
HYPER_KEY=PREFIX+"hyperliquid:roadmap_20261204"
QUERIES=(
'("Cloud Security Alliance" OR NIST OR "Cyber Security Agency of Singapore") ("post-quantum" OR "cryptographic security") (statement OR guidance OR deprecation OR migration)',
'(Chrome OR Firefox OR Mozilla OR "Let’s Encrypt" OR CCADB) ("P-256" OR "Merkle Tree Certificates" OR "post-quantum") (certificate OR policy OR rollout OR deadline)',
'(Hyperliquid OR Solana OR Ethereum OR "BNB Chain" OR Polygon OR Starknet OR Avalanche OR Bitcoin OR Zcash) ("post-quantum" OR "quantum-resistant") (proposal OR roadmap OR testnet OR mainnet OR activation)',
'("post-quantum" OR "quantum-safe" OR PQC) (wallet OR custody OR validator OR exchange) (migration OR testnet OR mainnet OR certification OR deployment)',
'("Palo Alto Networks" OR Okta OR Zscaler OR Thales OR DigiCert OR F5 OR Keyfactor OR Entrust OR "Check Point") ("post-quantum" OR "crypto agility" OR "cryptographic inventory") (release OR launch OR contract OR certification OR migration)',
'("post-quantum" OR "quantum-resistant") ("certificate authority" OR HSM OR PKI OR "key management" OR "digital trust") (available OR deployment OR contract OR deadline OR validation)',
'site:nist.gov ("deprecation" OR "8547" OR "cryptographic security") ("post-quantum" OR "quantum-vulnerable")',
'("post-quantum" OR PQC OR "quantum-safe") ("optical transport" OR "layer 1" OR "optical encryption" OR "core router" OR "network equipment") (replacement OR migration OR deployment OR contract OR orderable OR procurement)',
'(Cisco OR Ciena OR Nokia OR Adtran OR Colt OR Lumen OR MetTel OR HPE OR Juniper OR Fujitsu OR NEC) ("post-quantum" OR "quantum-safe") (hardware OR firmware OR "root of trust" OR "line card" OR optical OR routing OR contract)',
'("양자내성암호" OR "양자내성 암호" OR PQC) (광전송 OR 전송카드 OR 통신장비 OR 전용회선 OR 백본망 OR 암호모듈) (우리넷 OR 코위버 OR 유비쿼스 OR 다산네트웍스 OR KT OR SK브로드밴드 OR LG유플러스 OR 납품 OR 수주 OR 검증 OR 조달)',
'(KISA OR 한국인터넷진흥원 OR 과기정통부) (양자내성암호 OR PQC) (성과공유회 OR 전환가이드 OR "전환 가이드" OR 시범전환 OR 검수 OR 암호자산)',
'(Snyk OR DigiCert OR "post-quantum") ("cryptographic inventory" OR "crypto-agility" OR "cryptography migration") (available OR launched OR "contract awarded" OR "21 languages")',
'("ATIS" OR "ETSI" OR "IETF" OR "GSMA") ("post-quantum" OR "quantum-safe") (telecom OR network OR optical OR migration) (standard OR specification OR publishes OR final)',
'("공동인증서" OR "공동전자서명인증체계" OR "전자서명인증체계" OR "금융인증서") ("RSA 3072" OR "3,072bit" OR "보안강도 상향" OR "암호체계 고도화" OR 양자내성암호 OR PQC) (금융결제원 OR KISA OR 인증기관 OR 발급 OR 갱신 OR 적용 OR 공지)',
'(한국정보인증 OR 한국전자인증 OR 금융결제원 OR 코스콤 OR 한국무역정보통신 OR 이니텍 OR 크립토랩 OR ETRI) (PQC OR 양자내성암호 OR "RSA 3072" OR "암호키 고도화") (상용화 OR 공급 OR 계약 OR 검증 OR 인증서 OR 전자서명)',
'(site:rootca.kisa.or.kr OR site:kisa.or.kr OR site:kisa.kr OR site:g2b.go.kr) (공동인증서 OR PKI OR 인증체계 OR 암호모듈) (PQC OR 양자내성암호 OR 암호체계 OR RSA) (공고 OR 낙찰 OR 고도화 OR 규격 OR 검증 OR 발급)',
'("양자내성암호" OR PQC) (민간기업 OR 시범전환 OR 전자서명 OR 암호모듈 OR KCMVP) (가이드 OR 개정본 OR 실증 OR 검수 OR 예산 OR 계약 OR 선정)',
'(site:openai.com OR site:anthropic.com) (cryptography OR cryptographic OR "post-quantum") ("joint statement" OR "first half of 2027" OR migration OR completed)',
'("삼성SDS" OR 삼성에스디에스 OR "LG CNS" OR LG씨엔에스 OR 시큐아이 OR 네이버클라우드) (PQC OR 양자내성암호 OR "암호 민첩성" OR 암호자산 OR "S-CAPE" OR AIMer) (수주 OR 계약 OR 납품 OR 검증 OR 실증 OR 출시 OR 전환 OR 준비 OR 도입)',
'(site:samsungsds.com OR site:lgcns.com OR site:secui.com OR site:navercorp.com OR site:ncloud.com) (양자내성암호 OR PQC OR "crypto agility" OR "S-CAPE" OR "cryptographic inventory") (공급 OR 선정 OR 구축 OR 서비스 OR 실증 OR 검증 OR 상용화 OR 계약 OR 적용)',
'( "Samsung SDS" OR "LG CNS" OR SECUi OR "NAVER Cloud" ) ("post-quantum" OR "crypto agility" OR "cryptographic inventory" OR "S-CAPE") (contract OR procurement OR deployment OR pilot OR launch OR validation OR migration)',
'("양자내성암호" OR PQC OR 암호자산) (시스템통합 OR IT서비스 OR 클라우드 OR 방화벽 OR 컨설팅) (사업자선정 OR "사업자 선정" OR 입찰 OR 낙찰 OR 수주 OR 검수 OR "고객 도입")',
'("Verizon" OR "AT&T" OR "T-Mobile" OR Vodafone OR "BT Group" OR "Deutsche Telekom" OR Orange OR NTT OR KDDI) ("quantum readiness" OR "quantum-ready" OR "quantum computing" OR "post-quantum" OR PQC) (readiness OR target OR migration OR procurement OR deployment OR trial)',
'("Verizon" OR "AT&T" OR "T-Mobile" OR Vodafone OR "Deutsche Telekom") (conference OR transcript OR earnings OR "investor day") (quantum OR PQC OR "crypto agility")',
'("버라이즌" OR "AT&T" OR "T모바일" OR 보다폰 OR "도이치텔레콤" OR NTT OR KDDI) (양자컴퓨팅 OR 양자내성암호 OR PQC OR 양자보안) (전환 OR 준비 OR 실증 OR 계약 OR 발주 OR 구축)',
)
SIGNERS="AIBound|Airbus Helicopters|Airia|Artificial Intelligence Underwriting Company|A-LIGN|ANKATech|Anjuna|Advanced Technology Academic Research Center|BDO USA|Check Point Software Technologies|CodeWall|Commvault|Cyera|Cyversity|Daylight Security|Enterprise Management Associates|F5|HighLevel LLC|JFrog|Knostic|Magnite|MongoDB|NCU-ISAO|Numberline Security|Okta|Orca Security|Palo Alto Networks|praedictio.ai|Qryptonite|Qualys|Reco|Rubrik|SANS Institute|Schellman|SOCRadar|SQ1 Security|Straiker|Sweet Security|Sysdig|Tenet Security|Terra Security|Thales|TIAA|Token Security|Zendesk|Zscaler".split("|")

# key, date, title, entity, phase, factual Korean detail, sources.
# Sources: exact URL, attribution, issuer boolean, required body markers.
def doc(key,date,title,entity,phase,detail,*sources):
    return (PREFIX+key,date,title,entity,phase,detail,sources)
def src(url,name,markers,official=True):
    return (url,name,official,tuple(markers.split("|")))
DOCS=(
doc("alliance:joint_action_20261204","2026-12-04","Cybersecurity Community Calls for Faster Transition to Post-Quantum Cryptography","클라우드보안연합(CSA)","46개사 공동성명·자율 실행 권고","46개 기업·기관(팔로알토·옥타·지스케일러·탈레스 등): 30일 내 핵심 서비스 1개 선정, 키·인증서·공급망 의존성 조사, 책임자·시험·복구계획. 공급사 제품군 1개부터 지원 버전·기본설정·검증·배포 일정 공개 권고. 12/2 빅테크 8사 성명과 별개이며 법정 시한·수주 아님.",
src("https://cloudsecurityalliance.org/accelerating-pqc","Cloud Security Alliance","december 4, 2026|30 days|one relevant product line|signatories|palo alto networks|okta|zscaler"),
src("https://cloudsecurityalliance.org/press-releases/2026/12/04/cybersecurity-community-calls-for-faster-transition-to-post-quantum-cryptography","Cloud Security Alliance","december 4, 2026|30 days|one product line|post-quantum cryptography|palo alto networks|okta|zscaler")),
doc("chrome:p256_ca_cutoff_20261203","2026-12-03","Keeping HTTPS Connections Safe in Chrome","Google Chrome","인증기관 키 제한·교체 시한 계획","2027/3/15부터 ECDSA P-256(secp256r1) 인증기관(CA) 키를 포함한 인증서 체인 기본 신뢰 중단 계획. 미교체 웹사이트 전체 화면 보안 경고. 모든 타원곡선·서버 키·블록체인 서명 금지 아님. 하이브리드 ML-KEM 권고, MTC 인증서 상호운용성 시험 진행. 실제 시행·일정 변경 별도 추적.",
src("https://blog.google/security/keeping-https-connections-safe-in-chrome/","Google","march 15, 2027|ecdsa p-256|secp256r1|stop trusting|full-page interstitial")),
doc("chrome:mtc_policy_1_0_0_20261204","2026-12-04","Chrome Quantum-resistant Root Program Policy Version 1.0.0","Google Chrome","양자내성 인증기관 정책 최종본","12/4 MTC 인증기관 신뢰 정책 1.0.0 공개. 초기 일부 요건 단계 적용 가능. 전통 X.509 양자내성 인증서를 Chrome Root Store에 추가하지 않는 기존 방침 유지. 정책 공개와 실제 배포 구분.",
src("https://googlechrome.github.io/chromerootprogram/cqrp/policy/","Google Chrome","version 1.0.0|2026-12-04|merkle tree certificates|x.509")),
doc("hyperliquid:roadmap_20261204","2026-12-04","Hyperliquid post-quantum signature migration roadmap Q1 2027 proposal","Hyperliquid","전환계획·기술 제안 예정","사용자·검증자 secp256k1 ECDSA 서명 교체 추진, HyperBFT는 BLS 서명 집계에 의존하지 않음. EVM 지갑 호환 목표. 2027년 1분기 기술 제안→테스트넷→메인넷 예정; 대체 알고리즘·메인넷 날짜 미확정. 현재 별도 사용자 조치 불필요라는 회사 설명. 자금 이동·개인키 공유 요구 사칭 주의.",
src("https://t.me/hyperliquid_announcements/606?embed=1","Hyperliquid","hyperliquid is transitioning to post-quantum cryptography|secp256k1|hyperbft|q1 2027|testnet and mainnet|no action is required from users"),
src("https://t.me/s/hyperliquid_announcements/606","Hyperliquid","hyperliquid is transitioning to post-quantum cryptography|secp256k1|hyperbft|q1 2027|testnet and mainnet|no action is required from users"),
src("https://www.coindesk.com/business/2026/12/04/hyperliquid-says-its-main-blockchain-is-well-positioned-to-move-to-post-quantum","CoinDesk","hyperliquid|hyperbft consensus does not rely on bls|q1 2027|testnet and mainnet|no action is required from users",False)),
doc("nist:deprecation_announced_20261203","2026-12-03","NIST Statement on Implications of Recent Research on Cryptographic Security","미국 NIST","기존 암호 폐기 일정 개정 예고","12/3 NIST는 현행 PQC 표준 안전성 신뢰 유지, 기존 양자취약 암호 폐기 일정 단축 개정안 조만간 발표 예정. 새 폐기일·최종 개정안 미공개. NISTIR 8547 개정 초안·최종본·시행 별도.",
src("https://www.nist.gov/pqc/nist-statement-implications-recent-research-cryptographic-security","NIST","december 3, 2026|remains confident|revised and more aggressive deprecation timeline")),
doc("singapore:ad_2026_020_20261204","2026-12-04","Recent Post-Quantum Cryptography Research Findings Emphasise Need to Accelerate Quantum-Safe Migration","싱가포르 사이버보안청","기존 목표 유지·조기 전환 권고","12/4 AD-2026-020: 핵심 기반시설 2031년 말 의무, 기타 디지털 의존 조직 2035년 권고 유지. 가능한 조기 전환·암호 민첩성 권고. 현행 ML-KEM·ML-DSA 실전 위협 미확인.",
src("https://www.csa.gov.sg/alerts-and-advisories/advisories/ad-2026-020/","Cyber Security Agency of Singapore","4 december 2026|end-2031|2035|remain unchanged|crypto-agility")),
doc("paloalto:cryptoanalyze_plan_20261201","2026-12-01","Palo Alto Networks planned CryptoAnalyze service","팔로알토네트웍스","서비스 추가 계획·회사 전망","12/1 NGTS 갱신 및 CFAID에 CryptoAnalyze 서비스 추가 계획. 6개월 이내 암호학 발전 가능성은 회사 전망이지 무력화 시한 아님. 실제 출시·가격·유료계약·매출 미확인.",
src("https://www.paloaltonetworks.com/blog/2026/12/mythos-moment-coming-for-cryptography/","Palo Alto Networks","dec 01, 2026|within the next six months|will add cryptoanalyze as a service|next-generation trust security")),
doc("okta:taskforce_accelerated_20261203","2026-12-03","Okta Response to the 2 December Joint Statement on Post-Quantum Cryptography","Okta","기존 전환 작업반 가속","12/3 기존 암호화 작업반·기반시설 보강 활용 로드맵 가속. 완료·제품 출시일·구매계약 미공개.",
src("https://sec.okta.com/articles/2026/12/Oktas-response-to-the-2-December-joint-statement-on-post-quantum-cryptography/","Okta","december 3, 2026|cryptography taskforce|accelerating work already underway|post-quantum standards")),
doc("letsencrypt:mtc_target_20261203","2026-12-03","Cryptographic Algorithm Plans and Recommendations","Let's Encrypt","인증서 상용 목표 구체화","12/3 ML-DSA 머클트리 인증서(MTC) 일반 제공 2027년 2월 초 목표, 자동관리(ACME) 도구 지원 요청. ECDSA 384비트·RSA 3072비트 권고. 확정 출시일·매출 아님.",
src("https://letsencrypt.org/2026/12/03/crypto-algorithms","Let's Encrypt","december 3, 2026|early february 2027|merkle tree certificates|384 bit|3072 bit")),
doc("mozilla:tls_52pct_20261203","2026-12-03","Accelerating our post-quantum transition","Mozilla Firefox","실제 적용률·후속 전환 계획","12/3 파이어폭스가 시작하는 TLS 연결의 52%가 PQ 암호화 보호. 하이브리드 방식 우선 유지, 미지원 시 P-384 우선순위 상향 예정. 공개 웹 인증기관 전환 검토; 크롬과 동일한 시한 발표 아님.",
src("https://blog.mozilla.org/en/mozilla/post-quantum-transition/","Mozilla","december 3, 2026|52%|firefox-initiated tls handshakes|p-384|merkle tree certificates")),
doc("solana:asset_consensus_targets_20261203","2026-12-03","Solana Is Going Post-Quantum Lands on Mainnet by March 2027","Solana","시험 진행·자산/합의 전환 목표","12/3 재단: 2026년 10월부터 시험 클러스터 서명 시험 성공. 2027/3/31 메인넷 자산 보호, 2027년 말 합의 방식 전환 목표. 실제 활성화와 목표 구분.",
src("https://solana.com/news/solana-is-going-post-quantum","Solana Foundation","march 31, 2027|test cluster since october 2026|end of 2027|post-quantum consensus"),
src("https://solana.com/ko/news/solana-is-going-post-quantum","Solana Foundation","march 31, 2027|test cluster since october 2026|end of 2027|post-quantum consensus")),
doc("bnb:bep713_roadmap_20261203","2026-12-03","BNB Chain Next Steps in Post-Quantum Security","BNB Chain","BEP-713 제안·테스트넷 목표","12/3 BEP-713 4단계 제안. 스마트 계정 서명 검증 우선, 4~8주 내 테스트넷 목표(2027년 1월 전후); 메인넷 활성화일 미확정. 성능·비용·지갑 호환성 확인.",
src("https://www.bnbchain.org/en/blog/bnb-chains-next-steps-in-post-quantum-security","BNB Chain","bep-713|four-phase|4 to 8 weeks|testnet|mainnet activation date")),
doc("polygon:devnet_live_20261203","2026-12-03","How Polygon is preparing for post-quantum cryptography","Polygon","개발용 네트워크 실제 기능","12/3 개발용 네트워크 양자내성 서명 검증 기능 적용 공개. Amoy 테스트넷→메인넷 후속 단계, ML-DSA 및 SLH-DSA 지원 계획. 전체 자산 전환 완료 아님.",
src("https://www.polygon.technology/blog/polygon-post-quantum-readiness","Polygon","december 3, 2026|live on polygon devnet|amoy|mainnet|ml-dsa")),
doc("colt:optical_service_orderable_20261201","2026-12-01","Colt turns innovation into new solutions to help businesses protect their data from quantum threats","Colt","상용 주문 접수·2027년 1분기 공급 예정","12/1 10~400Gbps 광전송 암호화 서비스 출시. 현재 주문 가능, 2027년 1분기부터 공급. 유럽 PQC 표준 상품, 북미·아시아 초기 맞춤형 및 2027년 중 확대 계획. 사업자 또는 고객 현장 암호화 장비 선택. AES-256 데이터 암호화와 키 설정 방식(PSK/PQC/QKD) 구별. 장비 발주량·가격·공급사 미공개.",
src("https://www.colt.net/resources/insights/colt-turns-innovation-into-new-solutions-to-help-businesses-protect-their-data-from-quantum-threats","Colt","december 1st 2026|10g to 400g|order now|delivery from q1 2027|pqc will initially be available across europe|encryption hardware")),
doc("cisco:core_portfolio_target_reaffirmed_20261203","2026-12-03","AI Just Stress-Tested Post-Quantum Cryptography. Don't Pause. Accelerate.","Cisco","제품군 적용 목표 재확인·실제 출시 별도","12/3 시스코는 핵심 제품군 대부분의 양자안전 통신 적용 목표를 2027년 중반으로 재확인하고 신규 플랫폼의 설계 단계 보안을 강조. 8/11 기존 제품별 로드맵 대비 목표 단축이나 신규 계약 확인 아님. 펌웨어·신뢰기점·암호가속·호환성·실제 출시 및 계약을 확인.",
src("https://blogs.cisco.com/security/ai-just-stress-tested-post-quantum-cryptography-dont-pause-accelerate","Cisco","december 3, 2026|quantum-safe communications across the majority of our core portfolio by mid-2027|launching new platforms quantum-safe by design")),
doc("carrier:hardware_replacement_interview_20261204","2026-12-04","After NSA warning, post-quantum crypto is no longer a drill: carrier hardware interview","MetTel·Lumen","통신사업자 경영진 발언·교체 수요 선행 신호","12/4 Fierce Network 보도(기존 조사 인터뷰 인용): MetTel CTO는 현장 지점망/WAN 장비 90% 이상이 연방 시한 내 PQC 지원에 어려움 있다고 발언. Lumen은 일부 1계층·광전송망 교체 가능성 언급. Lumen은 기존 접근과 일정은 변하지 않았다고 설명. 전 세계 장비 90% 또는 확정 신규 설비투자·교체 발주량 아님.",
src("https://www.fierce-network.com/special-report/microcells-odas-and-picocells-small-cell-architecture-to-stem-wireless-data-deluge","Fierce Network","after nsa warning|dec 4, 2026|over 90% of branch and wan equipment|parts of the layer 1 and optical network|don't change our approach or timeline",False)),
doc("snyk:crypto_discovery_21_languages_20261204","2026-12-04","Snyk Code now reports cryptography that needs a post-quantum migration plan","Snyk","암호자산 탐지 기능 실제 출시","12/4 Snyk Code가 21개 프로그래밍 언어에서 NSA 전환 대상 공개키 암호 사용을 탐지하는 기능 제공. 낮은 심각도 분류의 전환 준비 신호로, 실제 악용·전체 암호자산 식별·인증서나 TLS 전환 완료·유료 신규 매출 아님.",
src("https://updates.snyk.io/snyk-code-now-reports-cryptography-that-needs-a-post-quantum-migration-plan/","Snyk","available from december 4, 2026 for 21 languages|low severity|does not assess a full cryptographic inventory")),
doc("kisa:results_event_notice_20261201","2026-12-01","2026년 양자내성암호 전환 성과공유회 개최 공지","한국인터넷진흥원(KISA)","공식 성과공유 일정 공지·실제 결과 전","12/1 공식 공지: 12/9 10:00~17:00 산업별 PQC 시범전환 성과·적용사례·암호자산·정책 공유 예정. 기존 5개 과제 45억원(각 최대 9억원), 사업기간 12/15까지. 12/7 보도는 민간기업 전환 가이드 초안 공개 예정이라고 설명. 실제 가이드 게시·검수·본사업 예산·발주·계약은 별도 확인.",
src("https://www.kisa.or.kr/401/form?postSeq=3813","한국인터넷진흥원","2026-12-01|양자내성암호 전환 성과공유회 개최|12. 9.|10:00~17:00|산업별 pqc 시범전환 성과")),

doc("kica:pqc_cert_6_launch_20261204","2026-12-04","한국정보인증 공동인증서용 양자내성암호 인증서 6종 상용화","한국정보인증","회사 발표 인용 보도·솔루션 상용화","12/4 회사 발표 보도: 순수 PQC 인증서 3종, 기존 암호 결합 하이브리드 3종 총 6종 상용화. NIST 표준 기반, 금융·공공 공동인증서 우선 지원 후 FIDO 생체인증·SSL/TLS 확대 계획. 제품 출시와 실제 고객 계약·인증기관 전면 전환·KCMVP 검증·매출은 별개. 공식 SecuKit PQC 기술문서(https://developers.kica.co.kr/pqc/secukit-for-pqc)는 기술 지원 확인 근거, 6종 출시일 직접 공지와는 구분.",
src("https://www.financialpost.co.kr/news/articleView.html?idxno=305287","파이낸셜포스트","지난 4일 공동인증서|순수 양자내성암호 인증서 3종|하이브리드 인증서 3종|총 6종|상용화",False),
src("https://www.market-ink.co.kr/news/articleView.html?idxno=16419","마켓잉크","한국정보인증|순수 양자내성암호 인증서가 3종|하이브리드 인증서가 3종|공동인증서|상용화",False)),
doc("kisa:private_guide_and_pilot_briefing_20261207","2026-12-07","KISA 민간 PQC 가이드 및 2027년 시범전환 계획 브리핑 보도","한국인터넷진흥원(KISA)","간담회 발언 보도·가이드 공개 예정","12/7 보도: 12/9 민간 PQC 전환 가이드 초안과 암호 알고리즘 및 키 길이 이용 안내서 개정본 공개 예정. 2027년 시범전환 약 5개 분야 검토, 구체 예산·대상·일정 미공개. 12/1 성과공유회 공지와 달리 구체 공개자료·내년도 사업 계획 발언. 실제 12/9 게시·2027년 공고·예산·계약 별도 추적.",
src("https://www.boannews.com/news/articleView.html?idxno=147802","보안뉴스","민간 양자내성암호 전환 가이드|암호 알고리즘 및 키 길이 이용 안내서|내년에도 5개 분야 안팎",False)),
doc("ai_labs:joint_own_migration_20261205","2026-12-05","Joint statement from OpenAI and Anthropic on recent advances in cryptography","OpenAI·Anthropic","양사 공식 신규 공동성명·전환 목표 단축","12/5 양사: 미공개 모델 시험 중 각각 기존 인터넷 암호의 수학적 약점을 발견, 미국 정부에 보고. 12/2 정부 공동성명의 발견과 연결되지만 11/30 앤트로픽 격자암호 논문과 별개. 현행 NIST PQC 표준 영향·즉각적 대중 위협 없음. 자체 시스템 전환 목표 수년 뒤→2027년 상반기, 핵심 시스템은 더 일찍 완료 목표. 실제 완료·기존 알고리즘 전면 무력화·신규 계약 아님.",
src("https://openai.com/index/joint-statement-recent-advances-cryptography/","OpenAI","december 5, 2026|separately found weaknesses|unrelated to anthropic's recent papers on lattice cryptography|first half of 2027|critical systems finishing migration earlier|not affect nist"),
src("https://www.anthropic.com/news/joint-statement-cryptography","Anthropic","dec 5, 2026|separately found weaknesses|unrelated to anthropic's recent papers on lattice cryptography|first half of 2027|critical systems finishing migration earlier|not affect nist")),

doc("lgcns:pqc_solution_preparation_20261203","2026-12-04","LG CNS 양자내성암호 솔루션 사업 준비 경영진 발언","LG CNS","경영진 발언 인용 보도·솔루션 준비 단계","12/3 미국 현지 AWS 리인벤트 2026 행사 후 LG CNS AI클라우드사업부장이 양자내성암호 관련 사업을 준비 중이라고 답변(12/4 이데일리 보도). 제품명·출시일·고객·계약·매출 미공개. 양자 어닐링 최적화 연구 및 LG 계열사 침해사고와 별개. 삼성SDS의 기존 AIMer 선정, S-CAPE 암호자산 식별 기술, 시큐아이 방화벽 적용은 과거 실적이며 새 수주가 아님. 실제 출시·고객 실증·입찰·계약·운영 개시를 후속 확인.",
src("https://www.newspub.kr/content?aid=6863d4e8ce080a6be2a8b0e9&category=9&dark=0&mid=6863d50be0fc5b5c40aaee65&nid=6b1212e8d2d4c30221aa591c","이데일리(뉴스펍 재게시)","이데일리|윤정훈|김태훈|양자내성암호 관련 사업 계획|현재 준비하고 있다|3일(현지시간)|리인벤트 2026|december 04",False),
src("https://newspub.kr/content?aid=&category=9&dark=0&mid=&nid=6b1212e8d2d4c30221aa591c","이데일리(뉴스펍 재게시)","이데일리|윤정훈|김태훈|양자내성암호 관련 사업 계획|현재 준비하고 있다|3일(현지시간)|리인벤트 2026|december 04",False)),

doc("verizon:quantum_readiness_20261207","2026-12-07","Verizon UBS December 7 conference quantum readiness target end of 2028","버라이즌(VZ)","경영진 목표·추가 단축 가능성(콘퍼런스 전사)","12/7 UBS 글로벌 미디어·통신 콘퍼런스에서 CEO 댄 슐먼은 양자컴퓨팅 등장 시점을 일반적 2030년 말 전망보다 이른 2028년 말~2029년 초로 보고, 회사 준비 완료 목표는 2028년 말이라고 설명. 추가 단축 가능성을 언급했으나 새 확정일은 미공개. AI 기반 네트워크 자율운영·미 정부 협력·핵심 인프라 보안을 강조. 양자컴퓨팅 도래 전망과 준비 목표, 실제 PQC 장비 교체 완료는 별개. 2021년 양자안전 VPN 실증은 과거 이력. 신규 설비투자 금액·교체량·공급사·계약은 미공개. 후속 암호자산 목록, 광전송/코어망/라우터·펌웨어·키관리·인증서 전환, 실증·발주·검수 확인.",
src("https://stockanalysis.com/stocks/vz/transcripts/804636-ubs-global-media-and-communications-conference/","Stock Analysis","ubs global media and communications conference|dec 7, 2026|dan schulman|end of 2028, beginning of 2029|all-out push to be done by the end of 2028|move that up faster|network is running quite a bit autonomously now with ai",False),
src("https://www.investing.com/news/transcripts/verizon-at-ubs-global-media-and-communications-conference-growth-deals-93ch-5071290","Investing.com","07 december 2026|ubs global media and communications conference|dan schulman|all-out push to be done by the end of 2028|move that up faster|network is running quite a bit autonomously now with ai",False),
src("https://equibles.com/stocks/vz/documents/294cf111-1ef9-49bb-b8f8-6cc016c0ed13","Equibles","dec 7, 2026|daniel h. schulman|end of 28, beginning of 29|be done by the end of 28|move that up faster|network is running quite a bit autonomously now with ai",False)),

)
BY_KEY={d[0]:d for d in DOCS}
def clean(s):
    s=html.unescape(re.sub(r"<[^>]+>"," ",str(s or "")))
    return " ".join(unicodedata.normalize("NFKC",s).lower().translate(str.maketrans({"’":"'","–":"-","—":"-","‑":"-","−":"-"})).split())
def loc(url):
    try:
        p=urlsplit(str(url or ""))
        if p.scheme!="https" or not p.hostname or p.username or p.password:return ("","")
        host=p.hostname.lower().removeprefix("www.")
        path=p.path.lower().rstrip("/")
        # Different KISA announcements share a path; keep the exact numeric post ID.
        if host=="kisa.or.kr" and re.fullmatch(r"/(?:401|402|403)/form",path):
            ids=[v for k,vs in parse_qs(p.query).items() if k.lower()=="postseq" for v in vs]
            if len(ids)==1 and ids[0].isdigit():path+="?postseq="+ids[0]
        # NewsPup and Infomax share paths across articles. Never use the
        # generic path alone as a verified document identity.
        if (host,path) in {("newspub.kr","/content"),("news.einfomax.co.kr","/news/articleview.html")}:
            field="nid" if host=="newspub.kr" else "idxno"
            ids=[v for k,vs in parse_qs(p.query).items() if k.lower()==field for v in vs]
            if len(ids)!=1 or not re.fullmatch(r"[a-fA-F0-9]{24}" if field=="nid" else r"\d+",ids[0]):return ("","")
            path+="?"+field+"="+ids[0].lower()
        return host,path
    except ValueError:return ("","")
BY_URL={loc(s[0]):(d,s) for d in DOCS for s in d[6]}
ACTORS=(
("alliance","클라우드보안연합",("cloudsecurityalliance.org",)),("chrome","Google Chrome",("blog.google","googlechrome.github.io","chromium.org")),
("nist","미국 NIST",("nist.gov",)),("singapore","싱가포르 CSA",("csa.gov.sg",)),("paloalto","팔로알토네트웍스",("paloaltonetworks.com",)),("okta","Okta",("okta.com",)),
("letsencrypt","Let's Encrypt",("letsencrypt.org",)),("mozilla","Mozilla",("mozilla.org",)),("hyperliquid","Hyperliquid",("hyperliquid.xyz","hyperliquid.gitbook.io")),
("solana","Solana",("solana.com","anza.xyz","firedancer.io")),("bnb","BNB Chain",("bnbchain.org",)),("polygon","Polygon",("polygon.technology",)),("ethereum","Ethereum",("ethereum.org",)),
("starknet","Starknet",("starknet.io","starkware.co")),("avalanche","Avalanche",("avax.network","avalabs.org")),("bitcoin","Bitcoin",("bitcoin.org","bitcoincore.org")),("zcash","Zcash",("z.cash","electriccoin.co")),
("cardano","Cardano",("cardano.org","iohk.io")),("near","NEAR",("near.org",)),("sui","Sui",("sui.io",)),("xrp","XRPL",("xrpl.org","ripple.com")),
("zscaler","Zscaler",("zscaler.com",)),("thales","Thales",("thalesgroup.com",)),("digicert","DigiCert",("digicert.com",)),("keyfactor","Keyfactor",("keyfactor.com",)),("entrust","Entrust",("entrust.com",)),("f5","F5",("f5.com",)),("checkpoint","Check Point",("checkpoint.com",)),("commvault","Commvault",("commvault.com",)),("rubrik","Rubrik",("rubrik.com",)),("sysdig","Sysdig",("sysdig.com",)),
("colt","Colt",("colt.net",)),("cisco","Cisco",("cisco.com",)),("ciena","Ciena",("ciena.com",)),("nokia","Nokia",("nokia.com",)),("adtran","Adtran",("adtran.com",)),("lumen","Lumen",("lumen.com",)),("mettel","MetTel",("mettel.net",)),("hpe","HPE",("hpe.com","juniper.net",)),("nec","NEC",("nec.com",)),("fujitsu","Fujitsu",("fujitsu.com",)),("snyk","Snyk",("snyk.io",)),("atis","ATIS",("atis.org",)),("etsi","ETSI",("etsi.org",)),("ietf","IETF",("ietf.org",)),("gsma","GSMA",("gsma.com",)),("skb","SK브로드밴드",("skbroadband.com",)),("lgu","LG유플러스",("lg.co.kr","lguplus.com","uplus.co.kr",)),("kt","KT",("kt.com",)),("kisa","KISA",("kisa.or.kr",)),
("kica","한국정보인증",("kica.co.kr","signgate.com")),("kftc","금융결제원",("kftc.or.kr","yeskey.or.kr","yessign.or.kr")),("koscom","코스콤",("koscom.co.kr","signkorea.com")),("ktnet","한국무역정보통신",("ktnet.com","tradesign.net")),("crosscert","한국전자인증",("crosscert.com",)),("initech","이니텍",("initech.com",)),("etri","ETRI",("etri.re.kr",)),("cryptolab","크립토랩",("cryptolab.co.kr",)),("dreamsecurity","드림시큐리티",("dreamsecurity.com",)),("raonsecure","라온시큐어",("raonsecure.com","raoncorp.com")),("g2b","나라장터",("g2b.go.kr",)),("ai_openai","OpenAI",("openai.com",)),("ai_anthropic","Anthropic",("anthropic.com",)),
("samsungsds","삼성SDS",("samsungsds.com",)),("lgcns","LG CNS",("lgcns.com",)),("secui","시큐아이",("secui.com",)),("navercloud","네이버클라우드",("navercorp.com","ncloud.com")),
("verizon","버라이즌",("verizon.com",)),("att","AT&T",("att.com",)),("tmobile","T-Mobile",("t-mobile.com",)),("vodafone","Vodafone",("vodafone.com",)),("bt","BT Group",("bt.com",)),("dt","Deutsche Telekom",("telekom.com",)),("orange","Orange",("orange.com",)),("ntt","NTT",("ntt.com","ntt.co.jp")),("kddi","KDDI",("kddi.com",)),
("coinbase","Coinbase",("coinbase.com",)),("bitgo","BitGo",("bitgo.com",)),("fireblocks","Fireblocks",("fireblocks.com",)),("ledger","Ledger",("ledger.com",)),("trezor","Trezor",("trezor.io",)))
def actor_for(item):
    d=loc(item.get("url"));p=loc(item.get("publisher_url") or item.get("url"))
    for name,entity,domains in ACTORS:
        ok=lambda h:any(h==x or h.endswith("."+x) for x in domains)
        if ok(p[0]) and (ok(d[0]) or d[0]=="news.google.com"):return name,entity
    if d[0]==p[0]=="t.me" and re.fullmatch(r"/(?:s/)?hyperliquid_announcements/\d+",d[1]) and p[1].startswith(("/hyperliquid_announcements/","/s/hyperliquid_announcements/")):return "hyperliquid","Hyperliquid"
    return None
ALIASES=(
("alliance","cybersecurity community calls for faster transition",CSA_KEY),
("alliance","joint statement from the cybersecurity community",CSA_KEY),
("chrome","keeping https connections safe in chrome",CHROME_KEY),
("chrome","block certificate chains that include p-256 ca keys",CHROME_KEY),
("chrome","chrome quantum-resistant root program policy",PREFIX+"chrome:mtc_policy_1_0_0_20261204"),
("nist","nist statement on implications of recent research",PREFIX+"nist:deprecation_announced_20261203"),
("singapore","recent post-quantum cryptography research findings",PREFIX+"singapore:ad_2026_020_20261204"),
("paloalto","mythos moment is coming for cryptography",PREFIX+"paloalto:cryptoanalyze_plan_20261201"),
("okta","response to the 2 december joint statement",PREFIX+"okta:taskforce_accelerated_20261203"),
("letsencrypt","cryptographic algorithm plans and recommendations",PREFIX+"letsencrypt:mtc_target_20261203"),
("mozilla","accelerating our post-quantum transition",PREFIX+"mozilla:tls_52pct_20261203"),
("solana","solana is going post-quantum",PREFIX+"solana:asset_consensus_targets_20261203"),
("bnb","next steps in post-quantum security",PREFIX+"bnb:bep713_roadmap_20261203"),
("polygon","how polygon is preparing for post-quantum cryptography",PREFIX+"polygon:devnet_live_20261203"),
("hyperliquid","hyperliquid is transitioning to post-quantum cryptography",HYPER_KEY),
("colt","colt turns innovation into new solutions",PREFIX+"colt:optical_service_orderable_20261201"),
("cisco","ai just stress-tested post-quantum cryptography",PREFIX+"cisco:core_portfolio_target_reaffirmed_20261203"),
("snyk","snyk code now reports cryptography",PREFIX+"snyk:crypto_discovery_21_languages_20261204"),
("kisa","2026년 양자내성암호 전환 성과공유회 개최",PREFIX+"kisa:results_event_notice_20261201"))
PKI_ACTORS={"kica","kftc","koscom","ktnet","crosscert","initech","etri","cryptolab","dreamsecurity","raonsecure","g2b","kisa"}
PKI_BASELINE_URLS={
("rootca.kisa.or.kr","/support/notice/689"),
("kisa.or.kr","/403/form?postseq=10615"),
("kisa.or.kr","/403/form?postseq=10630"),
("kisa.or.kr","/403/form?postseq=10673"),
("kisa.kr","/403/form?postseq=10630"),
("etri.re.kr","/preview/1782091053685/index.html"),
}
def pki_topic(title):
    return (any(t in title for t in ("공동인증서","공동 인증서","공동전자서명인증체계","전자서명인증","금융인증서","pki","인증서","암호모듈","kcmvp","certificate","signature"))
            and any(t in title for t in ("pqc","양자내성","post-quantum","quantum-safe","rsa 3072","rsa-3072","rsa 3,072","3,072bit","3072bit","보안강도 상향","암호체계 고도화","암호키 고도화")))
def pki_stage(item,actor,title,date):
    if actor[0] not in PKI_ACTORS or not pki_topic(title):return None
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}",date) or date<"2026-12-07":return None
    if any(t in title for t in ("특징주","상한가","급등","전망","수혜","가능성","could","may ","rumor","forecast","not confirmed","미완료","미체결","미선정","완료 여부","검토","협의","협상")):return None
    # Proposals/tenders can be genuine published milestones, but future
    # completion must not masquerade as execution.
    phases=(
      ("draft",("초안 공개","초안 발표","제안요청서","사전규격공개","consultation published")),
      ("final_rule",("최종 확정","최종본 공개","개정본 공개","규격 개정","최종 지침")),
      ("tender",("재공고","입찰공고","입찰 공고","발주 공고","사업 공고","tender published")),
      ("contract",("계약 체결","공급계약","낙찰","수주 확정","contract awarded")),
      ("module_validation",("검증필","검증 통과","인증 획득","인증 취득","검증 완료","validation granted")),
      ("customer_deployment",("실제 적용","도입 완료","운영 개시","전환 완료","검수 완료","납품 완료","production deployment")),
      ("issuance",("발급 개시","발급 시작","발급 완료","갱신 완료","issuance started")),
      ("launch",("상용화","상용 출시","정식 출시","신규 배포","generally available")),
      ("deadline",("일정 변경","일정 확정","기한 변경","일정 공개","시행일 발표")),
    )
    phase=next((k for k,terms in phases if any(t in title for t in terms)),None)
    planned=any(t in title for t in ("예정","목표","계획","추진","will ","planned","plans to"))
    if planned and phase not in {"draft","tender","deadline"}:
        # Actual published plan is not a completion; no headline-only alert
        # for an unspecified plan.
        return None
    if not phase:return None
    sig=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",title).encode()).hexdigest()[:16]
    scheme="rsa_strength" if any(t in title for t in ("rsa","3,072","3072","보안강도 상향")) and not any(t in title for t in ("pqc","양자내성","post-quantum")) else "pqc_or_mixed"
    return PREFIX+actor[0],"pki_"+scheme+"_"+phase+"_"+sig

SI_ACTORS={"samsungsds","lgcns","secui","navercloud"}
SI_NAMES={
"samsungsds":("삼성SDS",("삼성sds","삼성 sds","삼성에스디에스","samsung sds")),
"lgcns":("LG CNS",("lg cns","lgcns","lg씨엔에스","lg 씨엔에스")),
"secui":("시큐아이",("시큐아이","secui")),
"navercloud":("네이버클라우드",("네이버클라우드","네이버 클라우드","naver cloud")),
}
SI_MEDIA=("edaily.co.kr","yna.co.kr","einfomax.co.kr","etnews.com","ddaily.co.kr","datanet.co.kr","boannews.com","sedaily.com","biz.chosun.com","newsis.com","newspim.com","hankyung.com")
SI_PREP_KEY=PREFIX+"lgcns:pqc_solution_preparation_20261203"
SI_BLOCK_KEY=PREFIX+"si:historical_or_unconfirmed"
SI_HISTORY_URLS={
("samsungsds.com","/kr/news/220825-nist.html"),
("samsungsds.com","/kr/news/pqc-250311.html"),
("samsungsds.com","/kr/research-blog/pqc-migration-crypto-inventory.html"),
("samsungsds.com","/kr/research-blog/pqc-migration-strategy-crypto-agility.html"),
("samsungsds.com","/kr/research-blog/pqc-side-channel-attack-shuffling.html"),
("samsungsds.com","/kr/insights/the-great-transition-to-pqc.html"),
("lgcns.com","/kr/moa/insight/detail.103"),
("connect.lgcns.com","/kr/moa/insight/detail.103"),
("secui.com","/product/bluemax-ngf"),
("news.einfomax.co.kr","/news/articleview.html?idxno=4448491"),
}
def si_named(title):
    return [(k,entity) for k,(entity,aliases) in SI_NAMES.items() if any(a in title for a in aliases)]
def si_media_actor(item,title):
    d=loc(item.get("url"))[0];p=loc(item.get("publisher_url") or item.get("url"))[0]
    for domain in SI_MEDIA:
        ok=lambda h:h==domain or h.endswith("."+domain)
        if ok(p) and (ok(d) or d=="news.google.com"):
            matches=si_named(title)
            if len(matches)==1:return matches[0]
    return None
def si_stage(item,actor,title,date):
    # Historical product pages and the exact recap cannot become new awards.
    if loc(item.get("url")) in SI_HISTORY_URLS:return tuple(SI_BLOCK_KEY.split(":",1))
    named=si_named(title)
    issuer=actor if actor and actor[0] in SI_ACTORS else None
    topics=("pqc","양자내성암호","양자내성 암호","post-quantum","quantum-safe","crypto agility","암호 민첩성","암호민첩성","암호자산","암호 자산","cryptographic inventory","s-cape","aimer")
    if not (named or issuer):return None
    if not any(t in title for t in topics):
        # Quantum optimization itself is not a PQC milestone. Only block
        # market recaps explicitly coupling these companies to quantum business.
        if named and ("양자 사업 주목" in title or "양자사업 주목" in title or "양자 관련주" in title):
            return tuple(SI_BLOCK_KEY.split(":",1))
        return None
    # Do not interfere with other authenticated issuers (KISA procurement,
    # for example). Their pre-existing specialized classification remains.
    if actor and not issuer:return None
    candidate=issuer or si_media_actor(item,title)
    if not candidate:return tuple(SI_BLOCK_KEY.split(":",1))
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}",date) or date<"2026-12-08":
        return tuple(SI_BLOCK_KEY.split(":",1))
    reject=("특징주","상한가","급등","주가","관련주","수혜","주목","전망","가능성","목표주가","추정","기존 특허","보유 특허","특허 보유","expected","forecast","rumor","could","may ","plans to","not signed","not confirmed","미체결","미확정","미완료","협의","협상","검토","예정","목표","계획","준비 중","추진")
    if any(t in title for t in reject):return tuple(SI_BLOCK_KEY.split(":",1))
    phases=(
      ("tender",("입찰 공고","입찰공고","사업 공고","tender published")),
      ("contract",("계약 체결","공급계약 체결","수주 확정","수주했다","낙찰","contract awarded","signed contract","contract signed")),
      ("validation",("고객 검증 완료","실증 완료","검증 통과","인증 획득","검증필","validation completed","certification granted")),
      ("pilot",("공동 실증 착수","실증 착수","고객 검증 착수","pilot launched","starts pilot")),
      ("deployment",("도입 완료","구축 완료","운영 개시","전환 완료","납품 완료","고객 적용 완료","production deployment","migration completed")),
      ("launch",("상용 출시","정식 출시","상용화 완료","상용화","서비스 출시","출시했다","generally available","commercial launch","now available")),
      ("new_patent",("특허 등록","특허 취득","patent granted")),
      ("revenue",("매출 인식","유료 고객 공개","유료고객 공개","recognized revenue","paid customers disclosed")),
    )
    phase=next((k for k,terms in phases if any(t in title for t in terms)),None)
    if not phase:return tuple(SI_BLOCK_KEY.split(":",1))
    sig=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",title).encode()).hexdigest()[:16]
    return PREFIX+candidate[0],"si_"+phase+"_"+sig


CARRIER_ACTORS={"verizon","att","tmobile","vodafone","bt","dt","orange","ntt","kddi"}
VERIZON_READY_KEY=PREFIX+"verizon:quantum_readiness_20261207"
CARRIER_BLOCK_KEY=PREFIX+"carrier:readiness_forecast_or_unverified"
def carrier_stage(item,actor,title,date):
    # Readiness targets can be genuine leading indicators even when the
    # conference headline says "quantum" rather than "PQC". They are not orders.
    if not any(t in title for t in ("quantum","pqc","양자")):return None
    ready=any(t in title for t in ("readiness","quantum-ready","quantum ready","preparation","prepared","prepare","be ready","준비","대비"))
    concrete=any(t in title for t in ("contract awarded","signed contract","contract signed","계약 체결","낙찰","deployment completed","migration completed","test completed","trial completed","pilot launched","실증 완료","실증 착수","구축 완료","전환 완료","납품 완료","발급 개시","commercial launch"))
    if not ready or concrete:return None
    named=any(t in title for t in ("verizon","버라이즌","at&t","t-mobile","t모바일","vodafone","보다폰","bt group","deutsche telekom","도이치텔레콤","ntt","kddi"))
    carrier=actor if actor and actor[0] in CARRIER_ACTORS else None
    if not (carrier or named):return None
    if actor and not carrier:return None
    years=set(re.findall(r"\b20\d{2}\b",title))
    if ("verizon" in title or "버라이즌" in title or (carrier and carrier[0]=="verizon")) and "2028" in years and years<={"2028","2029","2030"}:
        # Same previously reported corporate target, including syndicated titles.
        return tuple(VERIZON_READY_KEY.split(":",1))
    if not carrier:return tuple(CARRIER_BLOCK_KEY.split(":",1))
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}",date) or date<"2026-12-07":return tuple(CARRIER_BLOCK_KEY.split(":",1))
    if any(t in title for t in ("could","may ","might","expected","forecast","rumor","stock","price rally","전망","가능성","예상","급등","수혜")):return tuple(CARRIER_BLOCK_KEY.split(":",1))
    goal=any(t in title for t in ("sets target","sets a target","sets quantum","announces","readiness target","commits to","aims to","plans to complete","moves up","revises","목표","일정 확정","일정 공개","계획 발표","앞당"))
    if not years or not goal:return tuple(CARRIER_BLOCK_KEY.split(":",1))
    sig=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",title).encode()).hexdigest()[:16]
    return PREFIX+carrier[0],"carrier_readiness_target_"+sig

NETWORK_ACTORS={"colt","cisco","ciena","nokia","adtran","lumen","mettel","hpe","nec","fujitsu","atis","etsi","ietf","gsma","skb","lgu","kt"}|CARRIER_ACTORS
def stage(item):
    match=BY_URL.get(loc(item.get("url")))
    if match:return tuple(match[0][0].split(":",1))
    if loc(item.get("url")) in PKI_BASELINE_URLS:
        return PREFIX+"pki","historical_reference"
    title=clean(item.get("title"));name=clean(item.get("source"))
    # Stable keys for syndicated reports of the same dated announcement;
    # the exact known body or authenticated source is still required.
    if ("joint statement from openai and anthropic on recent advances in cryptography" in title or "joint statement from anthropic and openai on recent advances in cryptography" in title):
        return PREFIX+"ai_labs","joint_own_migration_20261205"
    if "한국정보인증" in title and any(t in title for t in ("양자내성암호","pqc")) and "상용화" in title and ("6종" in title or ("공동인증서" in title and "솔루션" in title)) and not any(t in title for t in ("계약 체결","납품","검수","도입 완료","새로운","추가 출시")):
        return PREFIX+"kica","pqc_cert_6_launch_20261204"
    if ("민간 pqc 전환 가이드 공개한다" in title or ("kisa" in title and "내년" in title and "시범전환 5개 분야" in title and "9일" in title)):
        return PREFIX+"kisa","private_guide_and_pilot_briefing_20261207"
    # Exact user link is an unresolved evidence probe, not an automatic event.
    if loc(item.get("url"))==("sedaily.com","/article/20123769") or ("공동인증서 pqc 전환 시동" in title and "2월" in title):
        return PREFIX+"pki","february_report_unverified"
    # Same management interview in reprints is not a second event.
    if "lg cns" in title and "양자내성암호 전환 속도" in title and "대응 준비" in title and "aws" in title:
        return tuple(SI_PREP_KEY.split(":",1))
    actor=actor_for(item)
    if name and title.endswith(" - "+name):title=title[:-len(name)-3]
    date=str(item.get("published_at") or "")[:10]
    si=si_stage(item,actor,title,date)
    if si:return si
    carrier=carrier_stage(item,actor,title,date)
    if carrier:return carrier
    if not actor:return None
    for a,phrase,key in ALIASES:
        if actor[0]==a and phrase in title and (date<=BY_KEY[key][1] or not any(t in title for t in ("revised","version 1.1","version 2.","updated deadline","activation","now live","generally available","completed"))):return tuple(key.split(":",1))
    pki=pki_stage(item,actor,title,date)
    if pki:return pki
    if actor[0] in {"kisa","g2b","ai_openai","ai_anthropic"}:return None
    if actor[0] in NETWORK_ACTORS and not any(t in title for t in ("optical","network","telecom","router","routing","switch","line card","firmware","hardware","root of trust","광전송","통신장비","전용회선","전송카드","백본","암호모듈","vpn","5g","roaming","signing","가상사설망","로밍","전자서명")):return None
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}",date) or date<"2026-12-05":return None
    if not any(t in title for t in ("post-quantum","quantum-safe","quantum-resistant","cryptographic agility","pqc","merkle tree certificate","p-256 ca","crypto agility","cryptoanalyze","양자내성암호","양자내성 암호")):return None
    if any(t in title for t in ("could","may ","might","expected","rumor","forecast","warns","risk of","stock","price rally","speculation","전망","가능성","예상","급등")):return None
    phases=(
    ("technical_proposal",("proposal published","publishes proposal","technical proposal","draft released","proposed standard","consultation published")),
    ("policy_final",("final policy","final rule","final standard","publishes revised","revised deprecation timeline","final requirements")),
    ("governance_approved",("vote passed","approved by governance","governance approves","ratified")),
    ("testnet_live",("testnet live","live on testnet","testnet launched","launches testnet","testnet activated")),
    ("devnet_live",("devnet live","live on devnet","devnet launched")),
    ("mainnet_live",("mainnet live","live on mainnet","mainnet activated","activates on mainnet","deployed on mainnet")),
    ("production_release",("generally available","now available","commercial launch","production deployment","support is live")),
    ("certification",("certification granted","fips validation","certification achieved","validated module")),
    ("network_service_orderable",("orders now open","now orderable","orderable now","orders accepted","주문 접수")),
    ("network_hardware_deployment",("hardware replacement completed","replacement completed","commercial network deployed","deployed on commercial network","장비 교체 완료","상용망 구축 완료","납품 완료")),
    ("network_procurement",("tender published","invitation to tender","입찰 공고","입찰공고","발주 공고")),
    ("contract",("contract awarded","signed contract","contract signed","awards contract","procurement award","계약 체결","공급계약 체결","낙찰","수주 확정")),
    ("migration_completed",("migration completed","completes migration","transition completed")),
    ("deadline_change",("accelerates migration","accelerates transition","moves deadline","new deadline","revised deadline","sets target","announces roadmap","migration roadmap","new migration plan")),
    ("signatory_change",("new signatories","additional signatories","joins joint statement")))
    phase=next((k for k,terms in phases if any(t in title for t in terms)),None)
    if any(t in title for t in ("proposed","proposal","draft","plans to","roadmap","target","aims to","will ","planned","preview","예정","계획","초안")):
        if phase not in ("technical_proposal","deadline_change"):
            if any(t in title for t in ("publishes","announces","released","introduces")):phase="roadmap_announced"
            else:return None
    if not phase:return None
    sig=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",title).encode()).hexdigest()[:16]
    return PREFIX+actor[0],phase+"_"+sig
def source(item,key=None):
    key=key or ":".join(stage(item) or ())
    if key in {PREFIX+"pki:historical_reference",PREFIX+"pki:february_report_unverified",SI_BLOCK_KEY,CARRIER_BLOCK_KEY}:return False,False
    if key in BY_KEY:
        match=BY_URL.get(loc(item.get("url")))
        if not match or match[0][0]!=key or not item.get("pqc_migration_body_verified"):return False,False
        s=match[1]
        if loc(item.get("publisher_url"))!=loc(s[0]) or clean(item.get("source"))!=clean(s[1]):return False,False
        return True,s[2]
    if ":si_" in key:
        # Headlines from issuer or authenticated reporting are candidates,
        # not direct body-verified contract/production confirmations.
        actor=actor_for(item)
        candidate=actor if actor and actor[0] in SI_ACTORS else si_media_actor(item,clean(item.get("title")))
        return bool(candidate and stage(item) and ":".join(stage(item))==key),False
    return bool(key.startswith(PREFIX) and actor_for(item)),False
def label(key):
    if key in BY_KEY:return BY_KEY[key][4]
    if ":carrier_readiness_target_" in key:return "통신사업자 준비 목표·계획 후보(본문 확인 필요)"
    return "공식 발행처 신규 단계 후보·본문 확인 필요"
def entity(key,item):
    if key in BY_KEY:return BY_KEY[key][3]
    if ":si_" in key:
        actor=actor_for(item) or si_media_actor(item,clean(item.get("title")))
        if actor:return actor[1]
    return (actor_for(item) or ("",item.get("source","양자내성암호")))[1]
def details(key):
    if key in BY_KEY:return ["• <b>내용·단계</b>: "+BY_KEY[key][5]]
    if ":carrier_readiness_target_" in key:
        return ["• <b>근거</b>: 통신사업자 게시정보 기준 목표·계획. 양자컴퓨팅 등장 전망, 회사 준비 목표, 실제 PQC 전환·발주·설비투자·검수는 서로 다른 단계. 원문에서 대상망·금액·시한·공급업체 확인 필요."]
    if ":si_" in key:
        return ["• <b>근거 수준</b>: 기업 공식 게시정보 또는 확인된 언론 제목 기준(원문 계약·공시 미검증). 고객·사업명·계약금액·기간·실제 검수·매출을 별도 확인. 연구·특허·실증·출시·유료계약을 구분."]
    if ":pki_" in key:
        return ["• <b>근거</b>: 발행처 게시정보 기준. RSA 2048→3072는 기존 암호 강도 상향, PQC 전환과 별개. 발급기관/이용기관, 고객 도입·검증·입찰·계약·매출 단계는 원문 확인."]
    return ["• <b>근거</b>: 공식 발행처 제목·게시정보. 원문·시행·실제 배포·계약·매출 별도 확인."]
def verify_body(d,s,raw):
    if not isinstance(raw,bytes) or len(raw)>3_000_000:raise ValueError("invalid document size/type")
    body=clean(raw.decode("utf-8","replace"))
    if d[0]==PREFIX+"okta:taskforce_accelerated_20261203":
        # Allow formatting variations only, not omission of factual anchors.
        compact=lambda t:re.sub(r"[^a-z0-9가-힣]","",clean(t))
        flat=compact(body)
        if not (("december32026" in flat or "20261203" in flat) and all(compact(t) in flat for t in s[3][1:])):raise ValueError("Okta document identity/content missing")
    elif not all(clean(t) in body for t in s[3]):raise ValueError("document identity/content missing")
    if d[0]==CSA_KEY and not (all(clean(t) in body for t in SIGNERS) or re.search(r"\b46\s+(?:organizations|companies|signatories|organisations|members)\b",body)):raise ValueError("46 signatories not established")
def collect(now,tracked,fetch,errors,max_age_hours=168,*,probe_report=True):
    health={};eligible=[]
    for d in DOCS:
        age=now-dt.datetime.fromisoformat(d[1]).replace(tzinfo=dt.timezone.utc)
        if d[0] in tracked:health[d[0]]="previous_delivery_record"
        elif not dt.timedelta(0)<=age<=dt.timedelta(hours=max_age_hours):health[d[0]]="outside_recovery_window"
        else:eligible.append(d)
    def one(d):
        fails=[]
        for s in d[6]:
            try:
                verify_body(d,s,fetch(s[0],timeout=8))
                row={"kind":"official" if s[2] else "news","query":"verified PQC implementation document","title":d[2],"source":s[1],"url":s[0],"publisher_url":s[0],"description":d[5],"published_at":d[1]+"T00:00:00+00:00","pqc_migration_body_verified":True}
                if stage(row)!=tuple(d[0].split(":",1)) or source(row,d[0])!=(True,s[2]):raise ValueError("source identity mismatch")
                if s[2]:return d[0],row,"official_alternate_retrieved" if fails else "document_retrieved",[]
                return d[0],row,"independent_body_retrieved_issuer_unconfirmed",fails
            except Exception as exc:fails.append(f"{type(exc).__name__}: {str(exc)[:140]}")
        return d[0],None,"source_access_limited",fails
    out=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for k,row,status,fails in pool.map(one,eligible):
            health[k]=status
            if row:out.append(row)
            if fails:errors.append("양자 암호분석 후속 전환 "+k+" 조회 제한: "+"; ".join(fails))
    # The user-supplied Seoul Economic Daily article remains an unresolved
    # evidence probe. Never infer a new legal deadline from a headline alone.
    # One bounded read within the existing recovery window, without a new alert.
    report_key=PREFIX+"pki:february_report_unverified"
    age=now-dt.datetime(2026,12,7,tzinfo=dt.timezone.utc)
    if probe_report and dt.timedelta(0)<=age<=dt.timedelta(hours=max_age_hours):
        try:
            page=clean(fetch("https://sedaily.com/article/20123769",timeout=6).decode("utf-8","replace"))
            if not all(t in page for t in ("공동인증서","암호체계","2월")) or len(page)<300:
                raise ValueError("서울경제 기사 본문 미확인")
            health[report_key]="article_retrieved_deadline_scope_requires_official_confirmation"
        except Exception as exc:
            health[report_key]="source_access_limited"
            errors.append("양자 암호분석 공동인증서 2월 보도 원문 조회 제한: "+type(exc).__name__+": "+str(exc)[:120])
    return out,health
