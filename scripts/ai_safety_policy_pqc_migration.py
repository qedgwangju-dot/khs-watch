"""Official PQC migration evidence, isolated to the AI safety policy watcher."""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import re
import unicodedata
from urllib.parse import urlsplit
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
src("https://solana.com/ko/news/solana-is-going-post-quantum","Solana Foundation","march 31, 2027|test cluster since october 2026|end of 2027|post-quantum consensus")),
doc("bnb:bep713_roadmap_20261203","2026-12-03","BNB Chain Next Steps in Post-Quantum Security","BNB Chain","BEP-713 제안·테스트넷 목표","12/3 BEP-713 4단계 제안. 스마트 계정 서명 검증 우선, 4~8주 내 테스트넷 목표(2027년 1월 전후); 메인넷 활성화일 미확정. 성능·비용·지갑 호환성 확인.",
src("https://www.bnbchain.org/en/blog/bnb-chains-next-steps-in-post-quantum-security","BNB Chain","bep-713|four-phase|4 to 8 weeks|testnet|mainnet activation date")),
doc("polygon:devnet_live_20261203","2026-12-03","How Polygon is preparing for post-quantum cryptography","Polygon","개발용 네트워크 실제 기능","12/3 개발용 네트워크 양자내성 서명 검증 기능 적용 공개. Amoy 테스트넷→메인넷 후속 단계, ML-DSA 및 SLH-DSA 지원 계획. 전체 자산 전환 완료 아님.",
src("https://www.polygon.technology/blog/polygon-post-quantum-readiness","Polygon","december 3, 2026|live on polygon devnet|amoy|mainnet|ml-dsa")),
)
BY_KEY={d[0]:d for d in DOCS}
def clean(s):
    s=html.unescape(re.sub(r"<[^>]+>"," ",str(s or "")))
    return " ".join(unicodedata.normalize("NFKC",s).lower().translate(str.maketrans({"’":"'","–":"-","—":"-","‑":"-","−":"-"})).split())
def loc(url):
    try:
        p=urlsplit(str(url or ""))
        if p.scheme!="https" or not p.hostname or p.username or p.password:return ("","")
        return (p.hostname.lower().removeprefix("www."),p.path.lower().rstrip("/"))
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
("hyperliquid","hyperliquid is transitioning to post-quantum cryptography",HYPER_KEY))
def stage(item):
    match=BY_URL.get(loc(item.get("url")))
    if match:return tuple(match[0][0].split(":",1))
    actor=actor_for(item)
    if not actor:return None
    title=clean(item.get("title"));name=clean(item.get("source"))
    if name and title.endswith(" - "+name):title=title[:-len(name)-3]
    date=str(item.get("published_at") or "")[:10]
    for a,phrase,key in ALIASES:
        if actor[0]==a and phrase in title and (date<=BY_KEY[key][1] or not any(t in title for t in ("revised","version 1.1","version 2.","updated deadline","activation","now live","generally available","completed"))):return tuple(key.split(":",1))
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}",date) or date<"2026-12-05":return None
    if not any(t in title for t in ("post-quantum","quantum-safe","quantum-resistant","cryptographic agility","pqc","merkle tree certificate","p-256 ca","crypto agility","cryptoanalyze","양자내성암호")):return None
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
    ("contract",("contract awarded","signed contract","contract signed","awards contract","procurement award")),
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
    if key in BY_KEY:
        match=BY_URL.get(loc(item.get("url")))
        if not match or match[0][0]!=key or not item.get("pqc_migration_body_verified"):return False,False
        s=match[1]
        if loc(item.get("publisher_url"))!=loc(s[0]) or clean(item.get("source"))!=clean(s[1]):return False,False
        return True,s[2]
    return bool(key.startswith(PREFIX) and actor_for(item)),False
def label(key):return BY_KEY[key][4] if key in BY_KEY else "공식 발행처 신규 단계 후보·본문 확인 필요"
def entity(key,item):return BY_KEY[key][3] if key in BY_KEY else (actor_for(item) or ("",item.get("source","양자내성암호")))[1]
def details(key):return ["• <b>내용·단계</b>: "+BY_KEY[key][5]] if key in BY_KEY else ["• <b>근거</b>: 공식 발행처 제목·게시정보. 원문·시행·실제 배포·계약·매출 별도 확인."]
def verify_body(d,s,raw):
    if not isinstance(raw,bytes) or len(raw)>3_000_000:raise ValueError("invalid document size/type")
    body=clean(raw.decode("utf-8","replace"))
    if not all(clean(t) in body for t in s[3]):raise ValueError("document identity/content missing")
    if d[0]==CSA_KEY and not (all(clean(t) in body for t in SIGNERS) or re.search(r"\b46\s+(?:organizations|companies|signatories|organisations|members)\b",body)):raise ValueError("46 signatories not established")
def collect(now,tracked,fetch,errors,max_age_hours=168):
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
    return out,health
