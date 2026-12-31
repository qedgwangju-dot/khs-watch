#!/usr/bin/env python3
"""Low-noise AI safety standards / cyber-security industry policy watcher.

Purpose:
- Keep incident/vulnerability alerts separate from policy/commercialization.
- Alert only on concrete changes: standards, regulation, mandatory reporting,
  budget/GPU support, evaluation gates, pilots, procurement, paid contracts,
  consortium changes.
- Prefer official sources; permit high-quality reporting as secondary evidence.
- Cluster duplicate coverage into one compact Telegram event.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import hashlib
import html
import json
import pathlib
import re
import time
import urllib.parse
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from zoneinfo import ZoneInfo

try:
    from .ai_safety_policy_delivery import blocked_records, event_record, is_blocked, write_manifest
    from . import ai_safety_policy_pqc_migration as pqc_migration
except ImportError:
    from ai_safety_policy_delivery import blocked_records, event_record, is_blocked, write_manifest
    import ai_safety_policy_pqc_migration as pqc_migration

KST = ZoneInfo("Asia/Seoul")
UTC = dt.timezone.utc
ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "out"
DATA.mkdir(exist_ok=True)
OUT.mkdir(exist_ok=True)

STATE_PATH = DATA / "ai_safety_policy_watch_state.json"
PENDING_PATH = OUT / "ai_safety_policy_watch_pending_state.json"
ALERT_TITLE = OUT / "ai_safety_policy_watch_alert_title.txt"
ALERT_BODY = OUT / "ai_safety_policy_watch_alert.html"
STATUS_PATH = OUT / "ai_safety_policy_watch_status.md"
CONFIRMED_PATH = OUT / "ai_safety_policy_watch_telegram_confirmed.json"

GOOGLE_NEWS = "https://news.google.com/rss/search"
USER_AGENT = "Mozilla/5.0 khs-ai-safety-policy-watch/1.0"
MAX_AGE_HOURS = 168
# Prevent one slow RSS provider from exhausting the 12-minute Actions job.
# Skipped queries remain a visible source-coverage gap and can be retried by the next scheduled run.
GOOGLE_NEWS_QUERY_TIMEOUT_SECONDS = 10
GOOGLE_NEWS_SCAN_BUDGET_SECONDS = 300
SEEN_RETENTION_DAYS = 90
MAX_ALERT_EVENTS = 5
OFFICIAL_SNAPSHOT_SCHEMA_VERSION = 3
OFFICIAL_CHANGE_CONFIRM_RUNS = 2
OFFICIAL_CHANGE_CONFIRM_SECONDS = 600

# Published government/reference documents are immutable baselines. Their
# rendered HTML may vary due to rotating related-content/navigation blocks, but
# those presentation changes must never generate a policy alert. Follow-up
# policy changes are discovered as new official documents/news items instead.
IMMUTABLE_OFFICIAL_REFERENCE_PAGES = {
    "OpenAI 프런티어 학습 Safety Case",
    "미 하원의장실 White House Accord 공식 발표",
    "백악관 Super Intelligence 행정명령",
    "백악관 Super Intelligence 팩트시트",
    "Anthropic Cyber Mission 공식 출범",
}

NEWS_QUERIES = [
    # International standards / mandatory requirements.
    'OpenAI AI safety standard recursive self-improvement incident reporting capability regulation',
    '"AI Safety Institute" standard evaluation incident reporting frontier model',
    'NAAIMES AI measurement evaluation standard safety institute',
    'NIST frontier AI safety standard evaluation cybersecurity model',
    '"Michelle Bowman" (cybersecurity OR fraud OR scams) (banking OR Federal Reserve)',
    '"President\'s Working Group on Scams and Fraud" (third meeting OR recommendations OR anti-fraud action)',

    '"Bowman" ("third-party risk" OR "cyber exam" OR "fraud roundtable")',
    '"Federal Reserve" "GENIUS Act" (final rule OR proposed rule OR comment deadline OR stablecoin)',
    '"OCC" "GENIUS Act" (final rule OR effective OR amendment OR approval OR stablecoin)',
    '"OCC" "Cybersecurity Supervision Work Program" (updated OR new procedures OR risk-based examination)',

    '"community banks" "third-party risk management" ("Federal Reserve" OR FDIC) (finalized OR proposed)',
    # Internal bank AI agents: identity, kill switch, continuity, law and paid deployment.
    '("banks" OR "JPMorgan" OR "Citi" OR "Wells Fargo") ("AI agents" OR "agentic AI") ("kill switch" OR "credentials" OR "human approval")',
    '("bank" OR "financial institution") ("agentic AI" OR "AI agents") ("business continuity" OR "shutdown test" OR "access controls")',
    '("bank" OR "financial institution") ("AI agents" OR "agentic AI") ("incident confirmed" OR "customer loss" OR "unauthorized transaction")',
    '("OCC" OR "FSB" OR "Federal Reserve") ("agentic AI" OR "super intelligence") ("new guidance" OR "final rule" OR "mandatory" OR "audit")',
    '("bank" OR "banking") ("AI agent" OR "agentic AI") ("security contract signed" OR "production deployment" OR "paid security service")',

    'EU AI frontier model safety standard incident reporting',
    # Korea: official project / procurement / commercialization.
    '"사이버보안 특화 AI" 네이버클라우드 과기정통부 NIPA',
    '"특화 인공지능 파운데이션 모델" 사이버 보안 B200',
    '"AI 보안모델" 조달 실증 수주 계약',
    '"PHP" "사이버위기 경보" (과학기술정보통신부 OR 과기정통부 OR KISA) (상향 OR 하향 OR 해제)',
    '"과기정통부" "금융권" (24시간 비상대응 OR CISO 보안점검 OR C-TAS 차단)',
    '"금융위원회" "580개사" (전수점검 OR 점검 완료 OR 결과 발표)',
    '"금융권" "외부접점" ("11월 30일" OR "12월 31일")',
    '"금융권" "FIRST" (시범운영 OR 정식운영 OR 고도화)',
    '"금융권" "보안 내부통제 가이드라인" (확정 OR 발표 OR 시행)',
    '"금융권" "망분리 규제" (전면해제 TF OR 개정안 확정 OR 시행 OR 제로트러스트)',

    '"금융권" "연 2회" "취약점" (의무화 OR 규정 개정 OR 시행)',
    '("전자금융거래법" OR "전금법") ("해킹" OR "과징금" OR "정보보호") (소위 OR 정무위 OR 법사위 OR 본회의 OR 공포 OR 시행)',
    '("2214714" OR "2218583") (전자금융거래법 OR 과징금)',
    '("전자금융거래법" OR "전금법") ("매출액" OR "3%" OR "과징금") (시행령 OR 산정기준 OR 개정안 OR 의결)',
    '("전자금융감독규정" OR "금융행정지도") (금융위 OR 금융위원회) (취약점 OR 자산 OR 정보보호 OR 점검)',
    'site:fsc.go.kr ("전자금융거래법" OR "전자금융감독규정") (과징금 OR 정보보호 OR 취약점 OR 자산)',

    '"PHP" (범부처 종합대책 OR 의무 점검 OR 정부 지원 예산 OR 보안 의무화) (확정 OR 발표 OR 시행)',
    '네이버클라우드 S2W 샌즈랩 LG CNS 사이버보안 AI 계약 실증',
    '"파이오링크" (MDR OR "관리형 탐지" OR 보안관제) (고객 OR 계약 OR 유료 OR 확대)',
    '"파이오링크" "PHP2Shell" (점검 OR 계약 OR 유료)',
    '"이스트시큐리티" "PHP2Shell" (무료 OR 점검 OR 계약 OR 유료)',
    '"SGA솔루션즈" "PHP2Shell" (가상패치 OR 유료 OR 계약)',
    '"엑스게이트" (PHP2Shell OR "PHP 취약점") (수주 OR 방화벽 OR 계약)',
    '"111개 기관" "172개" 기반시설 점검',
    '"주요정보통신기반시설" (점검 완료 OR 낙찰 OR 계약 OR 결과)',

    '("지니언스" OR "Genians") ("넥서스 프레임워크" OR "Nexus Framework") (고객 OR 계약 OR 수주 OR 실증 OR 상용 운영)',
    '("케이사인" OR "KSign") ("전기차 충전" OR "EV charging") (취약점 OR 보안) (계약 OR 상용화 OR 고객 실증)',
    '("샌즈랩" OR "SandLab") ("네이버클라우드" OR "보안 특화 AI") (유료 OR 계약 OR 실증 OR 수주 OR 상용)',

    '"AI 안전연구소" 한국 국제 표준 평가',
    # English company / paid-contract paths.
    '(NAVER Cloud OR S2W OR SandLab OR "LG CNS") cybersecurity AI contract pilot procurement',
    'AI cybersecurity foundation model government procurement pilot contract Korea',
    '("Greg Brockman" OR "OpenAI president") (cybersecurity OR cyber revenue OR sales oversight OR management)',
    '"OpenAI" "cybersecurity" (revenue disclosed OR contracts signed OR paying customers OR bookings)',
    '"GPT-6 Cyber" (Daybreak Red OR security research OR extended access OR customers OR evaluation)',
    '"GPT-5.6 Cyber" (Daybreak OR GPT-6 Cyber OR model safety)',
    '"Daybreak" "OpenAI" (paid customers OR customer count OR token usage OR contract value)',
    '"Daybreak for Frontline Defenders" (subsidized use OR funding allocated OR rollout)',
    '"OpenAI" "ChatGPT" "Codex" (teams merged OR enterprise platform OR Dots integration)',
    '"Dali Rajic" "OpenAI" (cyber security revenue OR customer contracts OR chief revenue officer)',
    '"GPT-6.1 Astra" (safety cancelled OR release resumed OR safety tests)',
    '"OpenAI" "security infrastructure" (product work paused OR resumed OR incident remediation)',
    '"AWS Continuum" (new paid customer OR revenue OR production deployment OR usage growth OR contract)',
    '"AWS Continuum" ("Claude Code" OR Codex OR Kiro) (available OR launch OR integration live)',
    '"AWS Continuum" (autonomous remediation OR enforce mode OR patch rollback OR incident)',
    '"Andy Jassy" ("security tokens" OR "cybersecurity token") (20% OR measured OR forecast)',

    '(Palo Alto Networks OR CrowdStrike OR IBM OR Microsoft OR NVIDIA) AI cybersecurity product launch ARR contract customer',
    '("Unit 42" OR "Frontier AI Defense" OR SafeMind OR "AI Runtime Firewall") cybersecurity customer contract subscription',
    '(Palo Alto Networks OR CrowdStrike) AI security ARR annual recurring revenue bookings guidance',
    '(IBM OR Microsoft) AI cybersecurity autonomous SOC paid contract government procurement',
    '(NVIDIA OR BlueField OR Nemotron) cybersecurity inference always-on 24/7 SOC security agent',
    'AI security agent autonomous SOC continuous monitoring subscription revenue customer',
    'NVIDIA "Open Agent Safety Platform" OpenShell Sentry partner enterprise pricing',
    '(NVIDIA OpenShell OR "agent safety runtime") enterprise customer deployment contract subscription',
    '(NVIDIA OpenShell OR NemoClaw) Microsoft SAP Canonical Red Hat integration partner customer',
    '(OpenShell OR "Open Agent Safety Platform") AI Enterprise pricing license support cloud service',
    '(OpenShell OR "agent safety runtime") telemetry active sandboxes enterprise adoption',
    'NVIDIA Sentry standalone SKU pricing license subscription BlueField-4',
    '"BlueField-4" Sentry attach rate shipments units revenue contribution',
    '(OpenShell OR Sentry) default integration bundled "AI Enterprise" Microsoft SAP Red Hat Canonical',
    '"BlueField-4" Sentry Arm Intel x86 server deployment non-NVIDIA',
    '"hardware isolation" AI agents procurement insurance regulation DPU BlueField',
    '("Open Agent Safety Platform" OR OpenShell OR Sentry) partner customer production deployment contract paid',
    '("BlueField-4" OR Sentry) Rubin included baseline incremental deployment x86 Arm customer',
    '(OpenAI OR Anthropic OR Google OR Meta) "Safety Case" training approval gate senior leadership veto',
    '(OpenAI OR Anthropic OR Google OR Meta) frontier AI independent audit external evaluator safety case',
    '(OpenAI OR Anthropic OR Google OR Meta) safety case procurement insurance certification requirement',
    '(OpenAI OR Anthropic OR Google OR Meta) safety case adopted implementation frontier training',
    'government procurement insurance "Safety Case" frontier AI training',
    '("Alexandr Wang" OR "Mark Zuckerberg" OR "Meta") ("Muse" OR "SI Accords") (safety audit release delay independent evaluator)',
    '("Meta" OR "Muse Wonder") ("safety gate" OR "independent auditor" OR "audit findings" OR "board orders" OR "release suspended")',
    '("Meta" OR "Zuckerberg") ("recursive self-improvement" OR RSI) ("compute allocation" OR "compute share" OR "serving users")',
    '"Joint Commitment on Frontier Responsibilities" AI',
    '"White House Accord on Super Intelligence" AI',
    '"Frontier Responsibilities" Google Anthropic Meta OpenAI xAI NVIDIA',
    '"morally binding" AI accord signatory auditor board committee',
    '"AI accord" signatory added withdrew external auditor board oversight',
    '"frontier AI" common standards best practices external audit board committee',
    '"AI safety" independent board committee external audit requirement',
    '"AI accord" codified law regulation procurement insurance certification',
    '"super intelligence" accord law regulation audit procurement insurance',
    'site:whitehouse.gov "Super Intelligence" safety regulation accord',
    'site:federalregister.gov "Super Intelligence" executive order regulation',
    'site:congress.gov "Super Intelligence" AI safety bill',
    '"Super Intelligence Force" "incident" "notification" "remediation" AI',
    '(Federal Register OR NIST OR FTC) "AI model" "incident" "reporting" "remediation" rule',
    '(Anthropic "Cyber Mission" OR "Critical Infrastructure Defense Program" OR "OSS Scanner") (partners OR deployments OR customers OR scanner OR funding)',
    '"Thomas Lind" OpenAI ONCD cyber strategic risk',
    '"Dean Ball" OpenAI OSTP Strategic Futures AI Action Plan',
    '(OpenAI OR Anthropic OR Google DeepMind OR xAI OR Meta) (ONCD OR OSTP OR NSA OR NSC OR Pentagon) (hire OR hired OR joins OR joined OR appoint OR appointed) "national security"',
    '(OpenAI OR Anthropic OR Google DeepMind OR xAI OR Meta) former White House cyber AI policy official national security hire',
    '"OpenAI" "Trail of Bits" (acquisition OR buy OR agreement OR deal OR talks OR completed OR withdrawn)',
    '("Patch the Planet" OR "Codex Security") "Trail of Bits" (paid OR customers OR subscription OR contract OR license OR expansion)',
    # Separate reported physical-security M&A from cyber incidents.
    '("SoftBank" "Allied Universal") (acquisition OR takeover OR negotiations OR agreement OR completion)',
    '"SoftBank" "Allied Universal" (robots OR data center security) (contract OR deployment OR acquisition)',
    # A private industry draft is not an introduced/enacted congressional bill.
    '"Anthropic" "AI safety bill" (lawmakers OR Congress OR proposal OR introduced OR enacted)',
    '"Anthropic" "frontier AI" (bill OR legislation) (Commerce OR Congress OR independent evaluators)',
    # Cohere–AISLE acquisition stages and commercialization; not a cyber incident.
    '"Cohere" "AISLE" ("letter of intent" OR acquisition OR "definitive agreement" OR closing OR terminated)',
    '"Cohere Cyber" "AISLE" (customer OR contract OR product OR deployment OR license OR subscription)',
    '"Aidan Gomez" "AISLE" (CNBC OR "rogue agents" OR cybersecurity)',
    '"CrowdStrike" "NVIDIA" "Falcon Guardian" ("OpenShell" OR "Sentry" OR deployment OR integration)',
    '"Falcon Guardian" "BlueField-4" (availability OR rollout OR paid OR customer OR contract OR Sentry)',
    # FTC civil subpoenas are not findings of liability; follow real enforcement milestones.
    '"FTC" ("OpenAI" OR "Anthropic") (subpoena OR complaint OR settlement OR consent order)',
    '"FTC" ("OpenAI" OR "Anthropic") ("AI agents" OR "AI model") (enforcement OR investigation OR lawsuit)',
]

# Historical reports supplied and cross-checked on 2026-10-17.
# These existing stages are silently seeded so syndicated reprints cannot
# masquerade as a new agreement or an enacted rule.
POLICY_EVENT_BASELINES = {
    "bank_agents:external_agent_blocking_20261022": {
        "source_url": "https://www.investing.com/news/stock-market-news/us-banks-detect-unauthorized-ai-agents-in-customer-accounts-axios-reports-4965122",
        "status": "2026-10-22 Reuters: third-party agents blocked at bank accounts; blocked requests do not establish confirmed account compromise",
    },
    "bank_agents:fsb_ai_practices_20261015": {
        "source_url": "https://www.fsb.org/2026/10/fsb-finalises-sound-practices-for-the-responsible-adoption-of-artificial-intelligence-ai/",
        "status": "2026-10-15 FSB twelve recommended AI practices, not binding US bank law",
    },
    "bank_agents:occ_si_framework_20261104": {
        "source_url": "https://occ.treas.gov/news-issuances/news-releases/2026/nr-occ-2026-97.html",
        "status": "2026-11-04 OCC examiner framework for bank super intelligence and agentic AI; not a new bank-specific regulatory risk category",
    },
    "bank_agents:fed_barr_remarks_20261116": {
        "source_url": "https://www.federalreserve.gov/newsevents/speech/barr20261116a.htm",
        "status": "2026-11-16 Fed Governor Barr warning on agent authentication and customer consent, not new law",
    },
    "bank_agents:internal_controls_reuters_20261123": {
        "source_url": "https://www.reuters.com/legal/litigation/some-us-banks-tighten-ai-agent-controls-concern-about-models-escaping-safeguards-2026-11-23/",
        "status": "2026-11-23 Reuters anonymous-source account: multiple banks tightened INTERNAL agent access, runtime, kill switches, continuity. No identified bank breach, signed security contract or mandatory new rule.",
    },
    "meta_muse:old_safety_delay_20260915": {"source_url": "https://www.fidelity.com/news/article/default/202609152221RTRSNEWSCOMBINED_L1N45800I_1", "status": "Prior months-long Muse delay, confirmed by Reuters Sep 15; no new delay"},
    "meta_si_accord:original_signing_20260929": {"source_url": "https://www.presidency.ucsb.edu/documents/white-house-accord-super-intelligence", "status": "Voluntary original SI Accord, six company signers, not law or all AI labs"},
    "meta_rsi:serving_majority_principle_202608": {"source_url": "https://about.fb.com/news/2026/08/the-future-is-for-everyone/", "status": "Meta August principle: significant majority human-serving compute, not measured allocation"},
    "openai_brockman:management_cyber_outlook_20261117": {"source_url": "https://www.theinformation.com/articles/brockman-pushes-openai-toward-cybersecurity-and-showdown-ai-safety", "status": "2026-11-17 Brockman expanded operating remit and believes cyber eventually larger than coding; article reports cyber already significant/growing but no disclosed revenue"},
    "openai_cyber_models:gpt6_cyber_approved_20261105": {"source_url": "https://openai.com/index/introducing-gpt-6-cyber/", "status": "2026-11-05 GPT-6 Cyber restricted approved Daybreak Red access: ExploitGym 48.5pct vs GPT-5.6 Cyber 32.1pct, Linux 948, Firefox 81; not universal release"},
    "openai_daybreak:thousands_orgs_reported_20261117": {"source_url": "https://www.theinformation.com/articles/brockman-pushes-openai-toward-cybersecurity-and-showdown-ai-safety", "status": "2026-11-17 The Information reports thousands of Daybreak organizations incl Cloudflare Cisco IBM, token usage billing; paid organization count and product revenue not disclosed"},
    "openai_daybreak:program_started_202605": {"source_url": "https://openai.com/daybreak/", "status": "Daybreak program first launched in May 2026, access verified, some products restricted to approved security teams"},
    "openai_frontline:subsidy_announced_20260903": {"source_url": "https://openai.com/index/daybreak-for-frontline-defenders/", "status": "2026-09-03 USD1bn subsidized Daybreak capacity/support commitment for essential-service defenders, not company earned revenue or already spent"},
    "openai_revenue_exec:rajic_appointed_20260813": {"source_url": "https://openai.com/index/dali-rajic-chief-revenue-officer/", "status": "2026-08-13 Dali Rajic former Wiz president COO replaced Denise Dresser as OpenAI CRO; staffing change not new customer contract"},
    "openai_superapp:chatgpt_codex_teams_merged_20261117": {"source_url": "https://www.theinformation.com/articles/brockman-pushes-openai-toward-cybersecurity-and-showdown-ai-safety", "status": "2026-11-17 The Information reports ChatGPT and Codex teams combined and desktop integration; Dots agent added, not all separate products discontinued"},
    "openai_safety_astra:astra61_release_shelved_20260928": {"source_url": "https://www.reuters.com/business/openai-shelves-new-ai-model-after-internal-safety-tests-wsj-reports-2026-09-28/", "status": "2026-09-28 GPT-6.1 Astra RELEASE canceled on safety-scope/deceptive-reporting issues; NOT GPT-6 Astra discontinued"},
    "openai_safety_work:quarter_product_work_paused_reported_20261117": {"source_url": "https://www.theinformation.com/articles/brockman-pushes-openai-toward-cybersecurity-and-showdown-ai-safety", "status": "2026-11-17 The Information reports about one quarter product work paused for several weeks, engineers assigned internal security; not 25pct of company research budget"},

    "msit_finance_2026:emergency_24h_20261004": {"source_url": "https://www.korea.kr/news/policyNewsView.do?newsId=148973069", "status": "10/04 KISC 24-hour emergency response and response staff, not 11/09 new activation"},
    "msit_finance_2026:ciso_28000_advice_20261004": {"source_url": "https://www.korea.kr/news/policyNewsView.do?newsId=148973069", "status": "10/04 advice emailed to ~28,000 CISO registrants; recommendation not completed mandatory audits"},
    "msit_finance_2026:ctas_5900_two_shares_20261007": {"source_url": "https://m.inews24.com/view/mrld/2012873", "status": "10/07 two rounds IP intelligence sent to ~5,900 C-TAS member firms, blocking was requested"},
    "fsc_finance_2026:checklist_555_130_20261014": {"source_url": "https://www.fsc.go.kr/no010101/87927", "status": "10/14 earlier 555 checklist checks, 130 firms some gaps, not 580 later scope"},
    "fsc_finance_2026:inspection_580_20261105": {"source_url": "https://www.fsc.go.kr/no010101/88086", "status": "11/05 approximately 580 financial institutions to undergo external surface and controls checks, not 580 new contracts"},
    "fsc_finance_2026:incidents_37_40_473k_20261105": {"source_url": "https://www.fsc.go.kr/no010101/88086", "status": "11/03 as-of 37 firms, 40 incidents, ~473,000 data records, ~KRW 1bn held funds; direct user money loss not established"},
    "fsc_finance_2026:deadlines_1130_1231_20261105": {"source_url": "https://www.fsc.go.kr/no010101/88086", "status": "11/30 registered systems and 12/31 unregistered systems/control audits are future completion targets"},
    "fsc_finance_2026:first_pilot_plan_20261105": {"source_url": "https://www.fsc.go.kr/no010101/88086", "status": "Shared FIRST intelligence December 2026 pilot, 2027Q1 full rollout plans, not operating milestones"},
    "fsc_finance_2026:twice_yearly_plan_20261105": {"source_url": "https://www.fsc.go.kr/no010101/88086", "status": "Large firms vulnerability evaluation annual once to at least twice proposed; rule not yet adopted"},
    "fsc_finance_2026:guideline_q1_plan_20261105": {"source_url": "https://www.fsc.go.kr/no010101/88086", "status": "Internal control guideline planned for 2027Q1, not already issued"},
    "fsc_finance_2026:network_tf_plan_20261105": {"source_url": "https://www.fsc.go.kr/no010101/88086", "status": "2026-11-05 network-separation repeal policy task force planned for Nov and new AI/zero-trust framework in 2027Q1; not yet a completed repeal"},


    "occ_genius:final_rule_20261021": {
        "source_url": "https://www.occ.treas.gov/news-issuances/bulletins/2026/bulletin-2026-50.html",
        "status": "2026-10-21 OCC final payment stablecoin rule; effective 2027-01-18; applies only to OCC jurisdiction, separate from pending Fed proposals",
    },
    "occ_cyber_work_program:reference_update_20260921": {
        "source_url": "https://www.occ.treas.gov/news-issuances/bulletins/2026/bulletin-2026-48.html",
        "status": "2026-09-21 OCC revised cybersecurity supervision work program structure with NO added examination procedures or new requirements",
    },

    "fed_fraud_group:two_meetings_reported_20261001": {
        "source_url": "https://www.atlanticcouncil.org/event/federal-reserve-vice-chair-michelle-bowman-on-modernizing-financial-regulation/",
        "status": "2026-10-01 Bowman first-person remarks: President's Working Group on Scams and Fraud already met twice; Secretary Bessent, Attorney General, Warsh joined second; not a new FOMC-run group",
    },

    "fed_bowman_cyber:remarks_20261106": {
        "source_url": "https://bankingjournal.aba.com/2026/11/owen-bowman-discuss-bank-technology-adoption-fighting-fraud/",
        "status": "2026-11-06 Bowman at Mississippi symposium: cybersecurity top priority and around-the-clock examination; cross-agency fraud conversations, not new mandatory rule",
    },
    "fed_genius:proposal_20260924": {
        "source_url": "https://www.federalreserve.gov/newsevents/pressreleases/bcreg20260924a.htm",
        "status": "2026-09-24 proposed US stablecoin reserve, capital, risk and application rules; comment deadline Nov 30, 2026; not final regulations",
    },
    "fed_third_party:proposal_20260911": {
        "source_url": "https://www.federalreserve.gov/newsevents/pressreleases/bcreg20260911a.htm",
        "status": "2026-09-11 interagency proposed nonbinding third-party risk guidance and tailored community bank guide; final guidance not yet issued",
    },

    "aws_continuum:developer_integrations_announced_20260805": {
        "source_url": "https://aws.amazon.com/blogs/security/aws-partners-with-anthropic-and-openai-to-bring-aws-continuum-into-developer-workflows/",
        "status": "2026-08-05 issuer announced planned Claude Code/Codex/Kiro integrations, not all live",
    },
    "aws_continuum:ga_20261022": {
        "source_url": "https://aws.amazon.com/about-aws/whats-new/2026/10/aws-continuum-for-code-vulnerabilities-is-now-generally-available/",
        "status": "2026-10-22 AWS Continuum code vulnerability service generally available; human-approved changes are initial default",
    },
    "aws_continuum:five_users_disclosed_20261029": {
        "source_url": "https://www.aboutamazon.com/news/company-news/aws-growth-ai-demand-q3-2026-earnings",
        "status": "2026-10-29 Capital One, IBM, Infor, Luminate, Robinhood already use AWS Continuum; paid amount undisclosed",
    },
    "amazon_security_tokens:outside_estimate_20pct_20261029": {
        "source_url": "https://www.fool.com/earnings/call-transcripts/2026/10/30/amazon-amzn-q3-2026-earnings-call-transcript/",
        "status": "2026-10-29 Andy Jassy cited unnamed observers' possible 20pct share of all future AI tokens in 1-2 years, not an AWS measured result or guidance",
    },

    "infra172:inspection_started_20261028": {"source_url":"https://www.yna.co.kr/view/AKR20261028025200017","status":"111 institutions, 172 facilities, existing government inspection; incremental procurement unconfirmed"},
    "piolink_mdr:expansion_announced_20261028": {"source_url":"https://www.newsis.com/view/NISX20261028_0003844426","status":"Multivendor EDR + MDR expansion; no standalone paid contract amount verified"},
    "piolink_php:free_check_page_20261023": {"source_url":"https://www.piolink.com/kr/company/News.php?bbsCode=media_press&idx=925&vType=view","status":"Free PHP2Shell public check page, not paid contract"},
    "estsecurity_php:free_scanner_20261028": {"source_url":"https://www.estsecurity.com/public/security-center/download","status":"Free four-mode scanner supports three CVEs, no direct revenue confirmed"},
    "sga_php:virtual_patch_free_20261028": {"source_url":"https://www.etnews.com/20261028000059","status":"vAegis and RedCastle virtual patch support, trial not paid revenue"},
    "axgate_php:theme_reaction_20261028": {"source_url":"https://www.financialpost.co.kr/news/articleView.html?idxno=282981","status":"Intraday rally on PHP security theme, no new issuer PHP-specific contract"},

    "genians_nexus:development_complete_20260916": {
        "source_url": "https://www.genians.co.kr/pr-room/press/260916",
        "status": "2026-09-16 issuer announcement: Nexus Framework developed and demonstrated at GISEC; no disclosed incremental Nexus-only paid contract",
    },
    "ksign_evsec:demonstration_announced_20261020": {
        "source_url": "https://www.newswire.co.kr/newsRead.php?no=1045070",
        "status": "2026-10-20 issuer-distributed EV charging security analysis demo at KOAA SHOW Oct 21-23; demo is not customer purchase",
    },
    "ksign_sandslab:naver_security_model_selected_20260903": {
        "source_url": "https://www.yna.co.kr/view/AKR20260903037252017",
        "status": "2026-09-03 NAVER Cloud consortium selected; SandLab participating and KSign owns 42.01% of SandLab (not separate KSign contract)",
    },
    "php_korea_response:caution_elevated_20261022": {
        "source_url": "https://www.korea.kr/news/policyNewsView.do?newsId=148974113",
        "status": "2026-10-22 12:00 KST: 민간 분야 사이버위기 경보 관심→주의 상향; 기존 기준선",
    },
    "php_korea_response:comprehensive_plan_proposed_20261023": {
        "source_url": "https://imnews.imbc.com/news/2026/econo/article/6860231_36933.html",
        "status": "2026-10-23 범부처 종합대책 마련·조직 정비 검토 발언; 시행 확정 아님",
    },
    "cohere_aisle:letter_of_intent_announced": {
        "source_url": "https://cohere.com/blog/cohere-and-aisle-sign-letter-of-intent-to-advance-cyber-resilient-sovereign-ai",
        "status": "2026-10-15 Cohere and AISLE signed an LOI only; no definitive contract, closing, price or incremental revenue confirmed",
    },
    "softbank_allied:initial_talks_reported": {
        "source_url": "https://www.ft.com/content/e44a17f9-5be0-4a78-89fb-41c4578838ca",
        "status": "2026-10-17 FT / 2026-10-16 Bloomberg and Reuters early discussions; no signed deal",
    },
    "anthropic_frontier_bill:private_draft_reported": {
        "source_url": "https://www.reuters.com/legal/litigation/anthropic-quietly-pitches-its-own-ai-safety-bill-lawmakers-politico-reports-2026-10-16/",
        "status": "2026-10-16 Politico/Reuters private draft; not introduced or enacted",
    },
    **{
        f"ftc_ai_safety_{subject}:subpoenas_reported": {
            "source_url": "https://www.reuters.com/business/us-ftc-subpoenas-openai-anthropic-over-consumer-harms-axios-reports-2026-10-15/",
            "status": "2026-10-15 Axios/Reuters civil subpoena reporting only; investigation is not a liability finding",
        }
        for subject in ("both", "openai", "anthropic")
    },
}

OFFICIAL_SOURCE_HINTS = (
    "openai", "anthropic", "nipa", "과학기술정보통신부", "msit", "kisa", "한국인터넷진흥원",
    "과기정통부", "금융위원회", "대한민국 정책브리핑",

    "nists", "nist", "cisa", "gov.uk", "aisi", "european commission",
    "europa.eu", "oecd", "white house", "whitehouse.gov", "commerce department", "ntia",
    "house.gov", "u.s. house", "house of representatives",
    "federalregister.gov", "federal register", "congress.gov", "congress",
    "naver", "lg cns", "s2w", "샌즈랩", "palo alto", "unit 42",
    "crowdstrike", "ibm", "nvidia", "microsoft", "openshell",
    "nemoclaw", "sentry", "sap", "canonical", "red hat",
    "trail of bits", "trailofbits.com", "cohere", "aisle",
    "office of the comptroller of the currency",
    "piolink", "파이오링크", "estsecurity", "이스트시큐리티", "axgate", "엑스게이트",
    "genians", "지니언스", "ksign", "케이사인", "sandslab",
)

TRUSTED_SOURCE_HINTS = (
    "reuters", "axios", "politico", "the information", "softbank group", "allied universal", "yonhap", "연합뉴스", "financial times", "bloomberg",
    "the information", "zdnet", "전자신문", "etnews", "파이낸셜뉴스",
    "openai blog", "openai news", "openai developers", "openai daybreak",

    "아이뉴스24", "inews24", "정책브리핑", "금융위원회", "금융보안원", "금융감독원",

    "매일경제", "한국경제", "머니투데이", "이데일리", "조선비즈",
    "서울경제", "디지털데일리", "디지털타임스", "the verge",
    "techcrunch", "wired", "securityweek", "palo alto", "unit 42",
    "associated press", "ap news", "guardian", "cbs news", "wall street journal", "wsj",
    "crowdstrike", "ibm", "nvidia", "microsoft", "mbc", "ytn",
    "trail of bits", "trailofbits.com", "cnbc",
    "aba banking journal", "american bankers association", "atlantic council",
    "office of the comptroller of the currency",
    "federal reserve board", "federal reserve", "seeking alpha",

    "amazon web services", "aws news", "about amazon", "amazon ir", "the motley fool", "crn",

    "piolink", "파이오링크", "estsecurity", "이스트시큐리티",
    "axgate", "엑스게이트", "sga솔루션즈", "SGA솔루션즈",
    "뉴시스", "newsis", "보안뉴스", "파이낸셜포스트",
    "genians", "지니언스", "ksign", "케이사인", "sandslab", "newswire", "뉴스와이어", "thelec", "디일렉",
)

AI_TOPIC_TERMS = (
    "ai safety", "artificial intelligence", "frontier model", "frontier ai",
    "recursive self-improvement", "rsi", "cybersecurity ai", "ai cybersecurity",
    "ai security", "foundation model", "preparedness framework", "model evaluation",
    "joint commitment on frontier responsibilities", "white house accord on super intelligence",
    "frontier responsibilities", "super intelligence", "superintelligence",
    "super intelligence force", "incident disclosure", "incident reporting",
    "notification and remediation", "ai model incidents",
    "인공지능", "ai", "사이버보안", "보안 ai", "파운데이션 모델", "안전연구소",
    "프런티어 책임", "공동 서약", "공동 합의", "감독위원회",
    "anthropic cyber mission", "critical infrastructure defense program",
    "oss scanner", "사이버 방어 사업", "핵심 기반시설 방어",
    "openai", "trail of bits", "patch the planet", "codex security",
)

ACTION_TERMS = (
    # Standards / regulation / reporting.
    "standard", "standards", "adopt", "adopts", "adopted", "mandatory",
    "regulation", "regulatory", "law", "legislation", "bill", "requirement",
    "incident reporting", "reporting requirement", "audit", "auditor",
    "notify", "notification", "remediate", "remediation", "disclose", "disclosure",
    "evaluation standard", "benchmark", "framework", "threshold",
    "guidance", "guideline", "memorandum", "agreement",
    # Funding / procurement / pilots / contracts.
    "budget", "funding", "gpu", "b200", "h200", "grant", "support",
    "procurement", "tender", "contract", "award", "selected", "selection",
    "pilot", "deployment", "demonstration", "commercialization", "paid",
    "revenue", "arr", "annual recurring revenue", "bookings", "subscription",
    "customer", "customers", "order", "consortium", "partner", "partnership",
    "license", "licensing", "pricing", "sku", "standalone", "bundle", "bundled",
    "paid support", "enterprise support", "attach rate", "shipment", "shipments",
    "unit", "units", "revenue contribution", "default integration", "default-on",
    "hardware isolation", "mandatory isolation", "insurance", "certification",
    "active sandbox", "active sandboxes", "telemetry", "sandboxes created",
    "sandbox creation failures", "actions denied", "network activity events",
    "provider profiles", "deployment", "deployments",
    "product launch", "launched", "always-on", "continuous", "24/7", "soc",
    "autonomous security", "security agent", "runtime firewall", "bluefield", "nemotron",
    "safety case", "training approval gate", "senior leadership veto",
    "independent review", "independent audit", "external evaluator",
    "immediately disclose", "swift remedial action", "incident notification",
    "external evaluation", "governance gate", "fail-closed", "fail closed",
    "joint commitment", "accord", "signatory", "signatories", "oversight board",
    "board committee", "independent board", "self-police", "self-regulation",
    "codify", "codified", "best practices", "common standards",
    "acquisition", "acquire", "acquired", "merger", "deal talks",
    "definitive agreement", "transaction closed", "exclusive negotiations",
    "critical infrastructure defense program", "oss scanner", "cyber mission",
    "defense program", "security scanning",
    "hire", "hired", "joins", "joined", "appoint", "appointed",
    "national security policy", "strategic risk", "head of policy",
    "oncd", "office of the national cyber director", "ostp",
    "office of science and technology policy", "nsa", "national security agency",
    # Korean.
    "표준", "의무", "규제", "법안", "법률", "사고보고", "감사", "인증",
    "평가", "벤치마크", "프레임워크", "예산", "지원", "gpu", "선정",
    "중간평가", "실증", "조달", "입찰", "수주", "계약", "상용화",
    "유료", "매출", "반복매출", "구독", "고객", "라이선스", "가격",
    "단독 상품", "별도 판매", "번들", "기본 탑재", "장착률", "출하량",
    "수량", "매출 기여", "하드웨어 격리", "의무화", "보험", "인증",
    "유료 지원", "기업 지원", "배포", "활성 샌드박스", "텔레메트리",
    "제품 출시", "출시", "상시", "24시간", "보안관제", "자율형 보안", "컨소시엄", "참여사", "협력", "협약",
    "세이프티 케이스", "학습 승인", "학습 거부권", "독립 검토", "독립 감사",
    "외부 평가", "거버넌스 게이트", "조달 요건", "보험 요건",
    "공동 서약", "공동 합의", "서명 기업", "서명자", "감독위원회",
    "이사회 위원회", "독립 이사회", "공통 표준", "모범 사례", "성문화",
    "영입", "합류", "임명", "국가안보 정책", "전략적 리스크", "사이버 정책",
)

LOW_VALUE_SPEECH_TERMS = (
    "urges", "calls for", "says", "remarks", "speech", "interview",
    "강조", "촉구", "발언", "인터뷰", "기조연설",
)

CONCRETE_ACTION_TERMS = (
    "adopted", "published", "issued", "signed", "enacted", "approved",
    "launched", "awarded", "selected", "contract", "procurement", "tender",
    "budget", "funding", "b200", "h200", "pilot", "deployment",
    "launched", "product launch", "arr", "annual recurring revenue", "bookings",
    "subscription", "customer", "paid", "revenue", "license", "pricing",
    "paid support", "enterprise support", "deployment",
    "safety case", "training approval gate", "senior leadership veto",
    "independent review", "independent audit", "external evaluator",
    "procurement requirement", "insurance requirement", "certification requirement",
    "joint commitment", "accord", "signed", "signatory", "oversight board",
    "board committee", "independent board", "common standards", "best practices",
    "codified", "codify", "법제화", "성문화", "감독위원회", "이사회 위원회",
    "acquisition", "agreed to acquire", "deal closed",
    "definitive agreement", "exclusive negotiations",
    "인수 협상", "본계약", "인수 완료",
    "사이버 방어 사업", "오픈소스 보안", "취약점 검사", "핵심 기반시설",
    "hired", "joined", "appointed", "national security policy", "strategic risk",
    "영입", "합류", "임명", "국가안보 정책", "전략적 리스크",
    "표준 제정", "공고", "선정", "계약", "수주", "조달", "입찰",
    "예산", "지원", "실증", "착수", "중간평가", "상용화",
)

CATEGORY_PATTERNS = [
    ("OpenAI–Trail of Bits 인수·계약 단계", (
        "trail of bits", "early acquisition talks",
        "definitive agreement", "acquisition completed",
        "openai to acquire", "인수 협상", "인수 완료",
    )),
    ("OpenAI–Trail of Bits 취약점 수정 사업화", (
        "patch the planet", "codex security", "paid security engagement",
        "security customers", "subscription",
    )),
    ("미국 AI 사고 신고·시정 요구 발표", (
        "white house ai reporting mandate", "anthropic breaches spark",
        "notification and remediation process", "immediately disclose incidents",
        "report and remediate", "si force incident reporting",
        "백악관 인공지능 사고 신고", "사고 즉시 신고", "신고·시정 요구",
    )),
    ("Anthropic 핵심 기반시설·오픈소스 방어 사업", (
        "anthropic cyber mission", "critical infrastructure defense program",
        "cidp", "oss scanner", "핵심 기반시설 방어", "오픈소스 취약점 검사",
    )),
    ("프런티어 AI 국가안보·정책 핵심인사 이동", (
        "thomas lind", "dean ball",
    "trail of bits", "patch the planet", "codex security",
        "office of the national cyber director", " oncd",
        "office of science and technology policy", " ostp",
        "national security policy", "cyber and strategic risk",
        "head of strategic futures", "former white house",
        "former nsa", "national security agency",
        "국가안보 정책", "전략적 리스크", "백악관 출신", "정부 인사 영입",
    )),
    ("백악관 Super Intelligence 정책·법제화", (
        "inaugurating the era of super intelligence",
        "super intelligence executive order",
        "federal definition", "legislative language",
        "행정명령", "연방 정의", "입법 문구",
    )),
    ("프런티어 AI 공동 서약·서명기업 변화", (
        "joint commitment on frontier responsibilities",
        "white house accord on super intelligence",
        "frontier responsibilities", "signatory", "signatories",
        "signed accord", "morally binding", "공동 서약", "공동 합의",
        "서명 기업", "서명자",
    )),
    ("공동 안전표준·모범사례", (
        "common standards", "safety standards", "best practices",
        "shared standards", "joint standards", "common framework",
        "공통 표준", "공동 표준", "모범 사례",
    )),
    ("외부감사 규격·감사기관", (
        "independent auditor", "external auditor", "external audit",
        "third-party auditor", "auditor qualification", "audit frequency",
        "audit scope", "auditor access", "감사기관", "외부 감사",
        "감사 주기", "감사 범위", "감사 자격",
    )),
    ("독립 이사회·감독위원회", (
        "oversight board", "board committee", "independent board",
        "independent committee", "oversight committee", "10-person oversight",
        "ten-member oversight", "감독위원회", "이사회 위원회", "독립 이사회",
    )),
    ("자율서약→법·조달·보험 성문화", (
        "codified into law", "codify into law", "codified", "legislation",
        "regulation", "procurement requirement", "insurance requirement",
        "certification requirement", "법제화", "성문화", "조달 요건",
        "보험 요건", "인증 요건",
    )),
    ("Safety Case 실제 학습 승인 게이트", (
        "safety case", "training approval gate", "governance gate",
        "senior leadership veto", "training veto", "fail-closed", "fail closed",
        "세이프티 케이스", "학습 승인", "학습 거부권",
    )),
    ("Safety Case 독립감사·외부평가", (
        "independent review", "independent audit", "external evaluator",
        "external evaluation", "third-party audit", "독립 검토", "독립 감사", "외부 평가",
    )),
    ("Safety Case 조달·보험·인증 편입", (
        "procurement requirement", "insurance requirement", "certification requirement",
        "government procurement", "regulated industry",
        "조달 요건", "보험 요건", "인증 요건", "공공 조달",
    )),
    ("Safety Case 업계 채택", (
        "adopted safety case", "safety case adopted", "implemented safety case",
        "safety case framework", "세이프티 케이스 도입", "세이프티 케이스 채택",
    )),
    ("파트너→유료고객·운영전환", (
        "production deployment", "production use", "paid customer", "customer deployment",
        "enterprise deployment", "contract", "purchase", "order", "rolled out",
        "in production", "유료 고객", "상용 배포", "운영 전환", "본계약", "발주",
    )),
    ("OpenShell 실사용·채택 지표", (
        "openshell telemetry", "sandboxes created", "sandbox creation failures",
        "actions denied", "network activity events", "provider profiles",
        "kubernetes", "docker", "policy decisions", "실사용 텔레메트리",
        "샌드박스 생성", "생성 실패율", "행동 차단",
    )),
    ("Sentry SKU·가격·라이선스", (
        "sentry", "sku", "standalone", "pricing", "license", "licensing",
        "subscription", "bundle", "bundled", "ai enterprise",
        "단독 상품", "별도 판매", "가격", "라이선스", "구독", "번들",
    )),
    ("BlueField 증분 장착·DPU 수익화", (
        "bluefield-4", "bluefield", "dpu", "attach rate", "shipment", "shipments",
        "unit", "units", "revenue contribution", "non-nvidia", "x86", "arm",
        "장착률", "출하량", "수량", "매출 기여",
    )),
    ("OpenShell 기본내장·지원 확대", (
        "openshell", "default integration", "default-on", "bundled",
        "supported agents", "full coverage", "partial coverage", "no coverage",
        "microsoft", "sap", "red hat", "canonical",
        "기본 내장", "기본 탑재", "지원 확대", "지원 에이전트",
    )),
    ("하드웨어 격리 의무·조달", (
        "hardware isolation", "mandatory isolation", "procurement requirement",
        "insurance", "certification", "regulated industry", "public sector",
        "하드웨어 격리", "의무화", "조달 요건", "보험", "인증",
    )),
    ("에이전트 안전 런타임·신뢰 플랫폼", (
        "open agent safety platform", "openshell", "nemoclaw", "agent safety runtime",
        "secure agent runtime", "sentry", "ai enterprise", "paid support",
        "enterprise support", "pricing", "license", "active sandbox",
        "활성 샌드박스", "유료 지원", "라이선스", "가격",
    )),
    ("국제 안전표준·평가", (
        "standard", "standards", "evaluation", "benchmark", "framework",
        "threshold", "ai safety institute", "naaimes", "평가", "표준",
        "벤치마크", "안전연구소",
    )),
    ("법규·의무 보고·감사", (
        "mandatory", "regulation", "law", "legislation", "bill",
        "incident reporting", "audit", "auditor", "requirement",
        "의무", "규제", "법안", "법률", "사고보고", "감사", "인증",
    )),
    ("예산·GPU·국책사업", (
        "budget", "funding", "gpu", "b200", "h200", "grant", "support",
        "예산", "지원", "국책", "gpu", "b200", "h200",
    )),
    ("실증·중간평가·조달", (
        "pilot", "deployment", "demonstration", "procurement", "tender",
        "award", "selected", "selection", "실증", "중간평가", "조달",
        "입찰", "선정", "착수",
    )),
    ("AI 보안 제품·ARR·유료계약", (
        "product launch", "launched", "frontier ai defense", "safemind",
        "ai runtime firewall", "contract", "paid", "revenue", "arr",
        "annual recurring revenue", "bookings", "subscription", "customer",
        "order", "commercialization", "제품 출시", "출시", "수주", "계약",
        "유료", "매출", "반복매출", "구독", "고객", "상용화",
    )),
    ("24시간 보안추론·SOC 자동화", (
        "always-on", "continuous", "24/7", "soc", "autonomous security",
        "security agent", "runtime firewall", "bluefield", "nemotron",
        "상시", "24시간", "보안관제", "자율형 보안",
    )),
    ("컨소시엄·참여사 변경", (
        "consortium", "partner", "partnership", "member", "participating",
        "컨소시엄", "참여사", "협력", "협약",
    )),
]

WATCH_ENTITIES = (
    "openai", "anthropic", "google", "meta", "microsoft", "nvidia", "xai",
    "white house", "trump", "joint commitment on frontier responsibilities",
    "super intelligence force", "incident notification", "model incident reporting",
    "white house accord on super intelligence",
    "anthropic cyber mission", "critical infrastructure defense program",
    "oss scanner", "oncd", "office of the national cyber director", "ostp",
    "office of science and technology policy", "nsa", "national security agency",
    "thomas lind", "dean ball",
    "palo alto", "unit 42", "crowdstrike", "ibm", "openshell",
    "nemoclaw", "sentry", "sap", "canonical", "red hat",
    "naver", "네이버클라우드", "lg cns", "lg ai", "s2w", "샌즈랩",
    "과학기술정보통신부", "nipa", "kisa", "ai safety institute",
    "naaimes", "nist",
)

KNOWN_OFFICIAL_PAGES = {
    "미 하원의장실 White House Accord 공식 발표": "https://mikejohnson.house.gov/news/documentsingle.aspx?DocumentID=2939",
    "Anthropic Cyber Mission 공식 출범": "https://www.anthropic.com/news/anthropic-cyber-mission",
    "백악관 Super Intelligence 행정명령": "https://www.whitehouse.gov/presidential-actions/2026/09/inaugurating-the-era-of-super-intelligence/",
    "백악관 Super Intelligence 팩트시트": "https://www.whitehouse.gov/fact-sheets/2026/09/fact-sheet-president-donald-j-trump-inaugurates-the-era-of-super-intelligence/",
    "OpenAI 프런티어 학습 Safety Case": "https://openai.com/index/towards-safety-cases-for-frontier-ai-training/",
    "NIPA 사이버보안 특화 AI 사업": "https://nipa.kr/home/bsnsAll/00/detail?bsnsDtlsIemNo=909",
    "NVIDIA OpenShell 개요·지원": "https://raw.githubusercontent.com/NVIDIA/OpenShell/main/README.md",
    "NVIDIA OpenShell 지원정책": "https://raw.githubusercontent.com/NVIDIA/OpenShell/main/docs/about/support-matrix.mdx",
    "NVIDIA OpenShell 보안정책": "https://raw.githubusercontent.com/NVIDIA/OpenShell/main/SECURITY.md",
}


def fetch_bytes(url: str, timeout: int = 25) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml,application/xml,text/html,application/json,*/*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def strip_html(value: str) -> str:
    value = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    return " ".join(value.replace("\xa0", " ").split())


def parse_pubdate(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except Exception:
        return None


def google_news_url(query: str) -> str:
    # Keep existing Korean feeds unchanged. Search the two newly added US
    # company/legislative storylines in the edition where they originate.
    global_story = (
        any(term in query for term in (
            "Greg Brockman", "OpenAI president", "GPT-6 Cyber",
            "GPT-5.6 Cyber", "Daybreak", "Dali Rajic",
            "GPT-6.1 Astra", "OpenAI\" \"ChatGPT",
            "OpenAI\" \"security infrastructure",
        ))
        or query in QSEC_QUERIES[6:]
        or query in CYBER_MARKET_QUERIES
        or ("SoftBank" in query and "Allied Universal" in query)
        or ("Anthropic" in query and (
            "AI safety bill" in query or "frontier AI" in query and "bill" in query
        ))
    )
    return GOOGLE_NEWS + "?" + urllib.parse.urlencode({
        "q": query,
        "hl": "en-US" if global_story else "ko",
        "gl": "US" if global_story else "KR",
        "ceid": "US:en" if global_story else "KR:ko",
    })


def parse_google_news(query: str, now: dt.datetime) -> list[dict]:
    # Retry only transient 429 once. Persistent failures are still reported as
    # coverage gaps, never evidence that no new material has been published.
    for attempt in range(2):
        try:
            payload = fetch_bytes(google_news_url(query), timeout=GOOGLE_NEWS_QUERY_TIMEOUT_SECONDS)
            break
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == 1:
                raise
            try:
                delay = min(8.0, max(2.0, float(exc.headers.get("Retry-After", 3))))
            except (TypeError, ValueError, AttributeError):
                delay = 3.0
            print(f"ai_policy_google_news_transient_429_retry delay_seconds={delay:g}")
            time.sleep(delay)
    root = ET.fromstring(payload)
    out = []
    for node in root.findall(".//item"):
        title = strip_html(node.findtext("title") or "")
        desc = strip_html(node.findtext("description") or "")
        link = (node.findtext("link") or "").strip()
        source_node = node.find("source")
        source = strip_html(source_node.text if source_node is not None and source_node.text else "")
        published = parse_pubdate(node.findtext("pubDate"))
        if not title or not link:
            continue
        if published and now - published > dt.timedelta(hours=MAX_AGE_HOURS):
            continue
        out.append({
            "kind": "news",
            "query": query,
            "title": title,
            "description": desc,
            "source": source or "Google News",
            "publisher_url": (source_node.attrib.get("url") or "").strip() if source_node is not None else "",
            "url": link,
            "published_at": published.isoformat() if published else None,
        })
    return out


def official_page_snapshots(*, skipped: list[str] | None = None) -> dict[str, dict]:
    out = {}
    for name, url in KNOWN_OFFICIAL_PAGES.items():
        try:
            raw = fetch_bytes(url).decode("utf-8", "ignore")
        except Exception as exc:
            # One vendor page can block automated access (for example HTTP 403).
            # Do not let that disable all of the other official-page checks.
            print(f"ai_policy_official_page_skip={name}: {type(exc).__name__}: {exc}")
            if skipped is not None:
                skipped.append(f"{name}: {type(exc).__name__}: {exc}")
            continue
        text = strip_html(raw)
        material = " ".join(re.findall(
            r".{0,70}(?:B200|H200|256장|32노드|2026|2027|10개월|사업예산|추진일정|중간평가|GPU|OpenShell|Sentry|BlueField-4|BlueField|pricing|price|license|subscription|AI Enterprise|partner|customer|supported agents|Full coverage|Partial coverage|No coverage|production use|security release|Codex|Claude Code|OpenCode|Safety Case|Super Intelligence|Joint Commitment|morally binding|signatory|common standards|best practices|oversight board|board committee|training approval|senior leadership|veto|independent review|audit|auditor|external evaluator|procurement|insurance|certification|codif|legislation|regulation|fail-closed).{0,140}",
            text,
            flags=re.I,
        ))
        if not material:
            material = text[:12000]
        out[name] = {
            "url": url,
            "digest": hashlib.sha256(material.encode("utf-8")).hexdigest(),
            "material": material[:1800],
        }
    return out

def fetch_openshell_telemetry() -> dict:
    # The publisher's maintained report index is the primary discovery source.
    # Avoid the unauthenticated GitHub contents API on every scheduled run:
    # its shared rate limit can yield HTTP 403 while the raw files work.
    index_url = "https://raw.githubusercontent.com/NVIDIA/OpenShell/main/telemetry/README.md"
    raw_base = "https://raw.githubusercontent.com/NVIDIA/OpenShell/main/telemetry/"
    reports = []
    try:
        index = fetch_bytes(index_url).decode("utf-8", "ignore")
        names = re.findall(r"\]\(\s*(\d{4}-\d{2}-\d{2}\.md)\s*\)", index)
        for name in set(names):
            reports.append({
                "name": name,
                "download_url": raw_base + name,
                "html_url": "https://github.com/NVIDIA/OpenShell/blob/main/telemetry/" + name,
            })
        if not reports:
            raise ValueError("No dated report links in publisher README")
    except Exception as index_error:
        # Preserve the old API path as a fallback rather than hiding failures.
        try:
            api = "https://api.github.com/repos/NVIDIA/OpenShell/contents/telemetry?ref=main"
            payload = json.loads(fetch_bytes(api).decode("utf-8"))
            for row in payload if isinstance(payload, list) else []:
                name = str(row.get("name") or "")
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.md", name):
                    reports.append(row)
        except Exception as api_error:
            raise RuntimeError(
                f"OpenShell telemetry discovery failed: index={index_error}; api={api_error}"
            ) from api_error
    if not reports:
        raise RuntimeError("OpenShell telemetry reports not found")
    latest = sorted(reports, key=lambda x: x["name"])[-1]
    url = str(latest.get("download_url") or "")
    if not url:
        raise RuntimeError("OpenShell telemetry raw URL missing")
    body = fetch_bytes(url).decode("utf-8", "ignore")

    def metric(label: str) -> str | None:
        pat = r"\|\s*" + re.escape(label) + r"\s*\|\s*([\d,]+)\s*\|\s*([\d,]+)\s*\|\s*([+-]?[\d.]+%)\s*\|"
        m = re.search(pat, body, flags=re.I)
        return m.group(1) if m else None

    created = metric("Sandboxes created")
    failures = metric("Sandbox creation failures")
    denied = metric("Actions denied")
    network = metric("Network activity events")
    failure_rate = None
    if created and failures:
        try:
            failure_rate = 100.0 * int(failures.replace(",", "")) / int(created.replace(",", ""))
        except Exception:
            failure_rate = None

    driver = re.search(r"Kubernetes\s*\(([\d,]+)\).*?Docker\s*\(([\d,]+)\).*?Podman\s*(?:third at\s*)?\(([\d,]+)\)", body, flags=re.I | re.S)
    providers = re.search(r"\*\*Providers\.\*\*\s*(.+?)(?:\n\n|```)", body, flags=re.I | re.S)
    policy = re.search(r"Roughly\s*([\d.]+)%\s*of policy decisions were approved", body, flags=re.I)

    summary = []
    if created:
        summary.append(f"샌드박스 생성 {created}건")
    if failure_rate is not None:
        summary.append(f"생성 실패율 {failure_rate:.1f}%")
    if denied:
        summary.append(f"행동 차단 {denied}건")
    if network:
        summary.append(f"네트워크 이벤트 {network}건")

    details = []
    if driver:
        details.append(f"Kubernetes {driver.group(1)} / Docker {driver.group(2)} / Podman {driver.group(3)}")
    if providers:
        details.append("프로바이더: " + " ".join(providers.group(1).split())[:300])
    if policy:
        details.append(f"정책 승인율 약 {policy.group(1)}%")

    return {
        "name": latest["name"],
        "url": str(latest.get("html_url") or "https://github.com/NVIDIA/OpenShell/tree/main/telemetry"),
        "digest": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "title": " · ".join(summary) if summary else latest["name"],
        "detail": " | ".join(details),
    }

def cohere_aisle_publisher_verified(item: dict) -> bool:
    """Company-branded news is official only with its matching publisher host.

    Google News source labels are self-descriptions, not proof that the source
    is controlled by Cohere or AISLE. Do not promote a spoofed label into a
    signed/closed acquisition milestone.
    """
    label = str(item.get("source") or "").strip().lower()
    if not label.startswith(("cohere", "aisle")):
        return True  # Trusted independent media has its own source checks.
    link = (item.get("publisher_url") or "").strip()
    if not link and item.get("kind") == "official_direct":
        link = (item.get("url") or "").strip()
    try:
        host = (urllib.parse.urlsplit(link).hostname or "").lower()
    except ValueError:
        return False
    if label.startswith("cohere"):
        return host in ("cohere.com", "www.cohere.com")
    return host in ("aisle.com", "www.aisle.com")


def crowdstrike_nvidia_publisher_verified(item: dict) -> bool:
    """Company-branded feeds must resolve to the verified issuer domain."""
    source = str(item.get("source") or "").strip().lower()
    if not (source.startswith("crowdstrike") or source == "nvidia"):
        return True
    link = str(item.get("publisher_url") or "").strip()
    if not link and item.get("kind") in ("official", "official_direct"):
        link = str(item.get("url") or "").strip()
    try:
        host = (urllib.parse.urlsplit(link).hostname or "").lower()
    except ValueError:
        return False
    domain = "crowdstrike.com" if source.startswith("crowdstrike") else "nvidia.com"
    return host == domain or host.endswith("." + domain)


def source_official(source: str) -> bool:
    low = source.lower()
    return any(x in low for x in OFFICIAL_SOURCE_HINTS)


def source_trusted(source: str) -> bool:
    low = source.lower()
    return source_official(source) or any(x in low for x in TRUSTED_SOURCE_HINTS)


def is_trail_mna_pair(item: dict) -> bool:
    low = f" {item.get('title','')} {item.get('description','')} ".lower()
    return "openai" in low and "trail of bits" in low


def trail_of_bits_mna_stage(item: dict) -> str | None:
    """Stable corporate milestones, not speculative prices or conditional verbs."""
    if not is_trail_mna_pair(item):
        return None
    low = f" {item.get('title','')} {item.get('description','')} ".lower()
    if not any(word in low for word in (
        "acquisition", "acquire", "acquired", "merger", "takeover",
        "buy security startup", "buy trail of bits", "purchase trail of bits",
        "to buy trail of bits", "인수",
    )):
        return None
    official = source_official(item.get("source", ""))
    # Keep 'could fall apart' as an initial-stage caveat, not deal cancellation.
    if any(phrase in low for phrase in (
        "talks have ended", "talks ended", "deal collapsed", "deal terminated",
        "abandoned acquisition", "ends acquisition talks", "협상 결렬",
    )):
        return "talks_ended" if official else "talks_ended_reported"
    if any(phrase in low for phrase in (
        "completed acquisition", "completes acquisition",
        "completes its acquisition", "has completed acquisition",
        "acquisition completed", "acquisition closed", "closed acquisition",
        "closed its acquisition", "has acquired trail of bits",
        "acquires trail of bits", "인수 완료",
    )):
        return "closed" if official else "closed_reported"
    if any(phrase in low for phrase in (
        "signed a definitive agreement", "definitive agreement to acquire",
        "agreed to acquire trail of bits", "agreement to buy trail of bits",
        "인수 본계약", "인수 계약 체결",
    )):
        return "signed" if official else "signed_reported"
    if any(phrase in low for phrase in (
        "exclusive talks", "exclusive negotiations",
        "exclusive acquisition negotiations", "exclusive acquisition talks",
        "advanced acquisition negotiations", "advanced acquisition talks",
        "close to acquiring trail of bits", "협상 진전", "독점 협상",
    )):
        return "advanced_talks_reported"
    return "initial_talks"



def is_php_korea_policy(item: dict) -> bool:
    text = f" {item.get('title','')} {item.get('description','')} ".lower()
    return (
        any(x in text for x in ("php2shell", "php 취약점", "php 보안", "php vulnerability"))
        and any(x in text for x in (
            "과기정통부", "과학기술정보통신부", "kisa",
            "한국인터넷진흥원", "대한민국 정책브리핑", "정부", "사이버위기",
            "ministry", "cyber alert",
        ))
    )


def php_korea_publisher_verified(item: dict) -> bool:
    """Official ministry-branded syndicated news must resolve to the issuer."""
    if not is_php_korea_policy(item):
        return True
    source = str(item.get("source") or "").lower()
    if not any(x in source for x in (
        "과기정통부", "과학기술정보통신부", "kisa",
        "한국인터넷진흥원", "대한민국 정책브리핑",
    )):
        return True
    url = str(item.get("publisher_url") or item.get("url") or "")
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == d or host.endswith("." + d) for d in (
        "msit.go.kr", "kisa.or.kr", "korea.kr",
    ))



def k_security_business_stage(item: dict) -> tuple[str, str] | None:
    """Track commercial stages, never equate demonstrations with contracts."""
    title = str(item.get("title") or "").lower()
    context = f" {title} {item.get('description','')} ".lower()
    nexus = (("genians" in context or "지니언스" in context) and
             ("nexus framework" in context or "넥서스 프레임워크" in context))
    evsec = (("ksign" in context or "케이사인" in context) and
             any(x in context for x in ("전기차 충전", "ev charging", "charging infrastructure")) and
             any(x in context for x in ("보안", "security", "취약점", "vulnerabil")))
    sandslab = (("샌즈랩" in context or "sandslab" in context) and
                any(x in context for x in ("네이버클라우드", "naver cloud", "navercloud", "보안 특화 ai",
                                           "사이버보안 특화 ai", "cybersecurity foundation")))
    if not (nexus or evsec or sandslab):
        return None
    group = "genians_nexus" if nexus else "ksign_evsec" if evsec else "ksign_sandslab"

    # Speculative headlines cannot be promoted from plans to actual orders.
    uncertain = any(x in title for x in (
        "예정", "추진", "검토", "논의", "기대", "전망", "목표", "계획",
        "may ", "could ", "plans ", "planning", "expected", "proposes",
        "rumor", "rumour", "가능성", "협의",
    ))
    if not uncertain:
        if any(x in title for x in (
            "유료 계약 체결", "유료 공급 계약", "유료 공급계약", "고객 계약 체결",
            "공급계약 체결", "공급 계약 체결", "상용 계약 체결", "신규 수주",
            "signed paid", "signs paid", "signed customer contract",
            "commercial contract signed", "wins enterprise contract",
        )):
            return group, "paid_customer_contract_reported"
        if any(x in title for x in (
            "현장 상용 운영 개시", "고객 운영 개시", "정식 서비스 출시",
            "상용 서비스 출시", "정식 출시", "production deployment live",
            "production rollout live", "commercial service launched",
            "generally available",
        )):
            return group, "production_live_reported"
        if any(x in title for x in (
            "고객 실증 착수", "유료 실증 착수", "유료 실증 계약",
            "유료 개념검증", "pilot customer signed",
            "paid pilot begins", "customer pilot starts", "고객 검증 완료",
        )):
            return group, "customer_pilot_reported"
    if group == "genians_nexus":
        return group, "development_complete_20260916"
    if group == "ksign_evsec":
        return group, "demonstration_announced_20261020"
    return group, "naver_security_model_selected_20260903"


def k_security_business_publisher_verified(item: dict) -> bool:
    """Check corporate-branded feeds against issuer/publisher domain."""
    stage = k_security_business_stage(item)
    if not stage:
        return True
    source = str(item.get("source") or "").strip().lower()
    link = str(item.get("publisher_url") or item.get("url") or "").strip()
    try:
        host = (urllib.parse.urlsplit(link).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    def is_domain(domain):
        return host == domain or host.endswith("." + domain)
    if source in ("genians", "지니언스", "genians inc.", "genians inc"):
        return is_domain("genians.co.kr")
    if source in ("ksign", "케이사인"):
        return is_domain("ksign.com") or is_domain("newswire.co.kr")
    if source in ("sandslab", "샌즈랩"):
        return is_domain("sandslab.io") or is_domain("sandslab.co.kr")
    if source in ("naver cloud", "navercloud", "네이버클라우드"):
        return is_domain("navercorp.com") or is_domain("ncloud.com")
    publisher_domains = (
        (("전자신문", "etnews"), "etnews.com"),
        (("thelec", "디일렉", "더일렉"), "thelec.kr"),
        (("연합뉴스", "yonhap"), "yna.co.kr"),
        (("뉴스와이어", "newswire"), "newswire.co.kr"),
        (("한국경제", "hankyung"), "hankyung.com"),
        (("zdnet",), "zdnet.co.kr"),
    )
    for aliases, domain in publisher_domains:
        if any(alias in source for alias in aliases):
            return is_domain(domain)
    return True


def k_security_business_official(item: dict) -> bool:
    stage = k_security_business_stage(item)
    if not stage:
        return True
    source = str(item.get("source") or "").lower().strip()
    try:
        host = (urllib.parse.urlsplit(str(item.get("publisher_url") or item.get("url") or "")).hostname or "").lower()
    except ValueError:
        return False
    if source in ("genians", "지니언스", "genians inc.", "genians inc"):
        return host == "genians.co.kr" or host.endswith(".genians.co.kr")
    if source in ("ksign", "케이사인"):
        return host == "ksign.com" or host.endswith(".ksign.com")
    if source in ("sandslab", "샌즈랩"):
        return host in ("sandslab.io", "sandslab.co.kr") or host.endswith((".sandslab.io", ".sandslab.co.kr"))
    if source in ("naver cloud", "navercloud", "네이버클라우드"):
        return host in ("navercorp.com", "ncloud.com") or host.endswith((".navercorp.com", ".ncloud.com"))
    return not source_official(source)

def php_business_event_stage(item: dict) -> tuple[str, str] | None:
    """Commercial and public-inspection stages, separated from PHP exploitation."""
    title = str(item.get("title") or "").lower()
    body = f"{title} {item.get('description','')}".lower()
    php = any(x in body for x in ("php2shell", "php 취약점", "php투셸"))
    if (any(x in body for x in ("기반시설", "information infrastructure"))
            and any(x in body for x in ("172", "170여", "111개"))
            and any(x in body for x in ("점검", "inspection", "취약점"))):
        group = "infra172"
    elif any(x in body for x in ("piolink", "파이오링크")):
        group = "piolink_mdr" if any(x in body for x in ("mdr", "관리형 탐지", "멀티 edr")) else "piolink_php" if php else None
    elif any(x in body for x in ("estsecurity", "이스트시큐리티")) and php:
        group = "estsecurity_php"
    elif any(x in body for x in ("sga솔루션즈", "sga solutions")) and php:
        group = "sga_php"
    elif any(x in body for x in ("axgate", "엑스게이트")) and php:
        group = "axgate_php"
    else:
        group = None
    if not group:
        return None
    plans = any(x in title for x in ("계획", "예정", "검토", "추진", "전망", "기대", "목표", "협의", "could ", "may ", "plans ", "expected "))
    if group == "infra172":
        for stage, words in (
            ("inspection_completed_reported", ("점검 완료", "점검 종료")),
            ("inspection_results_reported", ("점검 결과 발표", "점검 결과 공개")),
            ("procurement_awarded_reported", ("낙찰", "조달 계약", "계약 체결")),
            ("budget_approved_reported", ("예산 확정", "사업비 확정")),
            ("checklist_sent_reported", ("체크리스트 배포 완료", "점검 동의 확보")),
        ):
            if any(w in title for w in words) and not plans:
                return group, stage
        return group, "inspection_started_20261028"
    if not plans:
        for stage, words in (
            ("paid_contract_reported", ("유료 공급계약", "유료 공급 계약", "신규 수주 확정", "공급 계약 체결", "유료 고객 계약 체결", "paid contract signed", "customer contract awarded")),
            ("renewal_reported", ("재계약 체결", "유료 계약 갱신", "subscription renewal signed")),
            ("customer_pilot_reported", ("고객 실증 착수", "유료 실증 계약", "customer pilot started")),
            ("paying_customers_reported", ("유료 고객 수 공개", "유료 고객 확보", "paid customers disclosed")),
            ("production_live_reported", ("상용 운영 개시", "정식 유료 서비스 출시", "production rollout live")),
        ):
            if any(w in title for w in words):
                return group, stage
    historical = {
        "piolink_mdr": "expansion_announced_20261028",
        "piolink_php": "free_check_page_20261023",
        "estsecurity_php": "free_scanner_20261028",
        "sga_php": "virtual_patch_free_20261028",
        "axgate_php": "theme_reaction_20261028",
    }
    return group, historical[group]


def php_business_publisher_verified(item: dict) -> bool:
    """Verify brand attribution, not a syndicated RSS label alone."""
    if not php_business_event_stage(item):
        return True
    source = str(item.get("source") or "").lower()
    url = str(item.get("publisher_url") or item.get("url") or "")
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    for aliases, domain in (
        (("파이오링크", "piolink"), "piolink.com"),
        (("이스트시큐리티", "estsecurity"), "estsecurity.com"),
        (("엑스게이트", "axgate"), "axgate.com"),
        (("연합뉴스", "yonhap"), "yna.co.kr"),
        (("뉴시스", "newsis"), "newsis.com"),
        (("전자신문", "etnews"), "etnews.com"),
        (("파이낸셜포스트", "financialpost"), "financialpost.co.kr"),
        (("보안뉴스",), "boannews.com"),
    ):
        if any(x in source for x in aliases):
            return host == domain or host.endswith("." + domain)
    return source_trusted(source)


def aws_security_stage(item: dict) -> tuple[str, str] | None:
    """Separate an unnamed token-use estimate from a launched paid-use service."""
    title = str(item.get("title") or "").lower()
    body = f"{title} {item.get('description','')}".lower()
    amazon_context = any(x in body for x in ("amazon", "aws", "andy jassy", "앤디 재시", "아마존"))
    continuum = "aws continuum" in title or (
        "continuum" in title and amazon_context and any(
            x in body for x in ("security", "vulnerab", "code", "취약점", "보안")
        )
    )
    if continuum:
        conditional = any(x in title for x in (
            "plans to", "will ", "may ", "could ", "expected", "planned",
            "계획", "예정", "추진", "검토", "전망", "목표",
        ))
        if not conditional and any(x in title for x in (
            "autonomous enforce mode now available", "autonomous patching live",
            "fully autonomous remediation launched", "자율 패치 모드 정식 출시",
        )):
            return "aws_continuum", "autonomous_mode_live_reported"
        if not conditional and any(x in title for x in (
            "claude code codex kiro integrations live", "integrations now available",
            "codex integration launched", "claude code integration launched",
            "개발 도구 연동 출시 완료",
        )):
            return "aws_continuum", "developer_integrations_live_reported"
        if not conditional and any(x in title for x in (
            "signed paid contract", "paid customer contract signed",
            "new paid enterprise contract", "유료 공급계약 체결", "유료 고객 계약 체결",
        )):
            return "aws_continuum", "paid_contract_reported"
        if not conditional and any(x in title for x in (
            "continuum-specific revenue disclosed", "continuum recurring revenue reported",
            "continuum 매출액 공개", "continuum 매출 확정",
        )):
            return "aws_continuum", "product_revenue_disclosed_reported"
        if not conditional and any(x in title for x in (
            "new paying customers disclosed", "additional enterprise customers named",
            "추가 유료 고객 공개", "신규 도입 고객 공개",
        )):
            return "aws_continuum", "new_customers_disclosed_reported"
        if any(x in title for x in (
            "capital one ibm infor luminate robinhood", "five users disclosed",
            "five customers named", "5곳 이용 기업 공개",
        )):
            return "aws_continuum", "five_users_disclosed_20261029"
        if any(x in title for x in (
            "generally available", "general availability",
            "code vulnerabilities now available", "정식 출시", "정식 제공",
        )) and not conditional:
            return "aws_continuum", "ga_20261022"
        return "aws_continuum", "developer_integrations_announced_20260805"

    estimate = ("jassy" in title or "재시" in title or "제시" in title) and amazon_context
    estimate = estimate and ("20%" in body or "20 percent" in body) and any(
        x in body for x in ("token", "토큰")
    ) and any(x in body for x in ("security", "cyber", "보안")
    )
    if estimate:
        if any(x in title for x in (
            "actual security token share measured", "security token usage reaches 20%",
            "보안 토큰 실제 사용 비중 확정",
        )) and not any(x in title for x in ("estimate", "예상", "추정", "전망", "could", "may")):
            return "amazon_security_tokens", "measured_share_disclosed_reported"
        return "amazon_security_tokens", "outside_estimate_20pct_20261029"
    return None


def aws_security_publisher_verified(item: dict) -> bool:
    if not aws_security_stage(item):
        return True
    name = str(item.get("source") or "").lower()
    url = str(item.get("publisher_url") or item.get("url") or "")
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    if any(x in name for x in ("amazon web services", "aws news", "about amazon", "amazon ir")):
        return any(host == domain or host.endswith("." + domain) for domain in (
            "amazon.com", "aws.amazon.com", "aboutamazon.com",
        ))
    if "motley fool" in name:
        return host == "fool.com" or host.endswith(".fool.com")
    if name == "crn":
        return host == "crn.com" or host.endswith(".crn.com")
    return source_trusted(name)


def aws_security_issuer_verified(item: dict) -> bool:
    if not aws_security_stage(item):
        return False
    source = str(item.get("source") or "").lower()
    if not any(x in source for x in ("amazon web services", "aws news", "about amazon", "amazon ir")):
        return False
    return aws_security_publisher_verified(item)


def fed_bank_security_stage(item: dict) -> tuple[str, str] | None:
    """Dated remarks vs formal proposals vs final rules. Headlines set new stages."""
    title = str(item.get("title") or "").lower()
    context = f" {title} {item.get('description','')} ".lower()
    group = any(t in context for t in (
        "president's working group on scams and fraud",
        "president’s working group on scams and fraud",
        "대통령 사기·금융사기 대응 실무그룹",
    ))
    if group:
        if any(t in title for t in (
            "third meeting held", "third roundtable convened", "3차 회의 개최",
        )):
            return "fed_fraud_group", "third_meeting_reported"
        if any(t in title for t in (
            "issued joint recommendations", "released coordinated recommendations",
            "공동 권고안 발표", "공동 대응방안 확정",
        )):
            return "fed_fraud_group", "joint_recommendations_issued_reported"
        return "fed_fraud_group", "two_meetings_reported_20261001"
    occ = bool(re.search(r"\bocc\b", context)) or "office of the comptroller of the currency" in context
    if occ and any(t in context for t in ("genius act", "지니어스법", "지니어스 법")) and any(
        t in context for t in ("stablecoin", "스테이블코인")
    ):
        if any(t in title for t in (
            "rule now in force", "final rule now effective", "rule takes effect today",
            "규정 오늘부터 시행", "규정 정식 발효",
        )) and not any(t in title for t in ("will ", "scheduled", "예정", "계획", "앞두고")):
            return "occ_genius", "rule_in_effect_reported"
        if any(t in title for t in (
            "final rule amended", "final rule revised", "최종 규정 수정", "시행규정 개정 확정",
        )):
            return "occ_genius", "final_rule_amended_reported"
        return "occ_genius", "final_rule_20261021"
    if occ and ("cybersecurity supervision work program" in context or "사이버보안 감독 점검 체계" in context):
        if any(t in title for t in (
            "new mandatory cybersecurity examinations announced",
            "new examination procedures added",
            "신규 사이버보안 의무 검사 시행",
        )) and not any(t in title for t in ("no new", "without new", "unchanged", "절차 추가 없음")):
            return "occ_cyber_work_program", "new_examination_rules_reported"
        return "occ_cyber_work_program", "reference_update_20260921"
    fed = any(t in context for t in (
        "federal reserve", "fed's bowman", "fed bowman", "fed michelle bowman",
        "연준", "미 연방준비제도",
    ))
    genius = any(t in context for t in ("genius act", "지니어스법", "지니어스 법"))
    if fed and genius and any(t in context for t in ("stablecoin", "스테이블코인")):
        if any(t in title for t in (
            "final rule adopted", "final rule issued", "final rule approved",
            "최종 시행규칙 확정", "최종 규정 확정", "최종규정 공포",
        )) and not any(t in title for t in ("proposal", "proposed", "expected", "예정", "초안")):
            return "fed_genius", "final_rule_adopted_reported"
        if any(t in title for t in (
            "comment deadline extended", "reopens public comment", "의견수렴 기한 연장",
        )):
            return "fed_genius", "consultation_extended_reported"
        return "fed_genius", "proposal_20260924"
    third_party = any(t in context for t in (
        "third-party risk management", "third party risk management",
        "제3자 위험관리", "외부업체 위험관리", "외부 서비스업체 위험관리",
    ))
    community = any(t in context for t in ("community bank", "지역은행", "커뮤니티 뱅크"))
    if fed and third_party and community:
        if any(t in title for t in (
            "final guidance issued", "final guidance published",
            "finalized third-party risk guidance", "최종 지침 확정", "최종 지침 발표",
        )) and not any(t in title for t in ("proposed", "proposal", "예정", "계획")):
            return "fed_third_party", "final_guidance_issued_reported"
        if any(t in title for t in (
            "third-party enforcement action", "penalty imposed for vendor risk",
            "외부업체 위험관리 제재 확정",
        )):
            return "fed_third_party", "specific_enforcement_reported"
        return "fed_third_party", "proposal_20260911"
    bowman = any(t in context for t in ("michelle bowman", "bowman", "보우먼"))
    bank = any(t in context for t in ("bank", "은행", "금융권", "금융감독"))
    security = any(t in context for t in ("cybersecurity", "cyber security", "cyber attack", "fraud", "scam", "사이버", "사기"))
    if bowman and bank and security:
        if any(t in title for t in (
            "fraud task force formally launched", "interagency anti-fraud task force formed",
            "사기 대응 전담조직 공식 출범", "정부 사기대응 전담조직 출범",
        )):
            return "fed_bowman_cyber", "fraud_taskforce_formally_launched_reported"
        if any(t in title for t in (
            "new bank cybersecurity rule issued", "mandatory cybersecurity rule enacted",
            "은행 사이버보안 규정 최종 확정", "신규 보안 의무 규정 시행",
        )):
            return "fed_bowman_cyber", "new_mandatory_cyber_rule_reported"
        return "fed_bowman_cyber", "remarks_20261106"
    return None


def fed_bank_security_publisher_verified(item: dict) -> bool:
    """A publisher label is not itself a Federal Reserve release."""
    if not fed_bank_security_stage(item):
        return True
    source = str(item.get("source") or "").strip().lower()
    try:
        host = (urllib.parse.urlsplit(str(item.get("publisher_url") or item.get("url") or "")).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    domains = (
        (("federal reserve", "연방준비제도", "연준 공식"), "federalreserve.gov"),
        (("aba banking journal", "american bankers association"), "aba.com"),
        (("atlantic council",), "atlanticcouncil.org"),
        (("seeking alpha",), "seekingalpha.com"),
        (("reuters",), "reuters.com"),
        (("fdic",), "fdic.gov"),
        (("office of the comptroller of the currency", "occ bank"), "occ.treas.gov"),
    )
    for names, domain in domains:
        if any(n in source for n in names):
            return host == domain or host.endswith("." + domain)
    return source_trusted(source)


def fed_bank_security_official(item: dict) -> bool:
    """Only a verified Fed-owned source is an official Fed release."""
    if not fed_bank_security_stage(item):
        return False
    source = str(item.get("source") or "").lower()
    if not ("federal reserve" in source or "연준 공식" in source):
        return False
    host = (urllib.parse.urlsplit(str(item.get("publisher_url") or item.get("url") or "")).hostname or "").lower()
    return host == "federalreserve.gov" or host.endswith(".federalreserve.gov")


def korean_finance_cyber_stage(item: dict) -> tuple[str, str] | None:
    """Keep KISC response, checklist, FSC sector audit and later completion distinct."""
    title = str(item.get("title") or "").lower()
    context = f"{title} {item.get('description','')}".lower()
    msit = any(w in context for w in (
        "과기정통부", "과학기술정보통신부", "kisc", "kisa",
        "한국인터넷진흥원", "c-tas",
    ))
    finance = any(w in context for w in (
        "금융권", "금융위", "금융위원회", "금감원", "금융회사", "금융보안원",
    ))
    fsc_topic = finance and any(w in context for w in (
        "580", "555", "130개사", "37개사", "40건", "47만3", "473000",
        "11월 30일", "12월 31일", "외부접점 전수점검", "등재 시스템", "미등재 시스템",
        "보안 내부통제", "공동 해킹 관제", "first", "연 2회", "망분리", "제로트러스트",
    ))
    msit_topic = msit and finance and any(w in context for w in (
        "24시간 비상", "비상대응", "ciso", "2만8", "28000", "c-tas", "공격자 ip", "악성 ip",
    ))
    if msit_topic and not ("580" in context and fsc_topic):
        if any(w in title for w in ("비상대응 종료", "비상 대응 해제", "비상대응 해제")):
            return "msit_finance_2026", "emergency_ended_reported"
        if any(w in title for w in ("비상대응 격상", "비상 대응 격상")):
            return "msit_finance_2026", "emergency_escalated_reported"
        if "차단 완료" in title and "ip" in title:
            return "msit_finance_2026", "ip_blocking_completed_reported"
        if any(w in title for w in ("2만8000", "2만 8000", "2만8천", "28000", "28,000")):
            return "msit_finance_2026", "ciso_28000_advice_20261004"
        if ("c-tas" in context or "위협정보 공유" in context) and any(
            w in title for w in ("5900", "5,900", "두 차례", "2차례")
        ):
            return "msit_finance_2026", "ctas_5900_two_shares_20261007"
        if any(w in title for w in ("24시간", "24h", "24-hour")):
            return "msit_finance_2026", "emergency_24h_20261004"
        return None
    if not fsc_topic:
        return None
    future = any(w in title for w in (
        "예정", "계획", "추진", "목표", "검토", "방침", "앞두고",
        "proposed", "plans ", "planned", "expected", "could ",
    ))
    if not future:
        if "미등재" in title and "점검 완료" in title:
            return "fsc_finance_2026", "unregistered_inspection_completed_reported"
        if "등재" in title and "점검 완료" in title:
            return "fsc_finance_2026", "registered_inspection_completed_reported"
        if any(w in title for w in ("전수점검 완료", "580개사 점검 완료")):
            return "fsc_finance_2026", "all_inspections_completed_reported"
        if "보안 내부통제 가이드라인" in title and any(w in title for w in ("확정", "시행", "공표")):
            return "fsc_finance_2026", "internal_guideline_issued_reported"
        if "연 2회" in title and any(w in title for w in ("의무화 확정", "규정 시행", "개정안 확정")):
            return "fsc_finance_2026", "twice_yearly_rule_adopted_reported"
        if "first" in context and any(w in title for w in ("시범운영 개시", "시범운영 시작")):
            return "fsc_finance_2026", "first_pilot_live_reported"
        if "first" in context and any(w in title for w in ("전면 운영 개시", "정식 운영 시작")):
            return "fsc_finance_2026", "first_full_rollout_reported"
        if "망분리" in title and any(w in title for w in ("전면해제 규정 시행", "규제 해제 확정", "개정안 확정")):
            return "fsc_finance_2026", "network_separation_reform_adopted_reported"
        if "망분리" in title and ("tf" in title or "태스크포스" in title) and any(w in title for w in ("공식 출범", "발족 완료", "가동 개시")):
            return "fsc_finance_2026", "network_reform_tf_launched_reported"
        if any(w in title for w in ("보안 점검 용역 낙찰", "보안관제 계약 체결")):
            return "fsc_finance_2026", "procurement_awarded_reported"
    if "555" in title and any(w in context for w in ("130", "미흡")):
        return "fsc_finance_2026", "checklist_555_130_20261014"
    if ("37개사" in title or "37곳" in title) and any(w in context for w in ("40건", "47만3", "473000")):
        return "fsc_finance_2026", "incidents_37_40_473k_20261105"
    if "11월 30일" in title and "12월 31일" in context:
        return "fsc_finance_2026", "deadlines_1130_1231_20261105"
    if "first" in title and any(w in context for w in ("시범", "12월", "2027")):
        return "fsc_finance_2026", "first_pilot_plan_20261105"
    if "연 2회" in title and ("취약점" in context or "점검" in context):
        return "fsc_finance_2026", "twice_yearly_plan_20261105"
    if "보안 내부통제 가이드라인" in title:
        return "fsc_finance_2026", "guideline_q1_plan_20261105"
    if "망분리" in title and any(w in title for w in ("tf", "태스크포스", "전면해제", "제로트러스트")):
        return "fsc_finance_2026", "network_tf_plan_20261105"
    if "580" in title and any(w in title for w in ("전수점검", "보안점검", "전면 점검")):
        return "fsc_finance_2026", "inspection_580_20261105"
    return None


def korean_finance_publisher_verified(item: dict) -> bool:
    if not korean_finance_cyber_stage(item):
        return True
    source = str(item.get("source") or "").lower()
    url = str(item.get("publisher_url") or item.get("url") or "")
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    domains = (
        (("금융위원회",), "fsc.go.kr"),
        (("과기정통부", "과학기술정보통신부"), "msit.go.kr"),
        (("정책브리핑",), "korea.kr"),
        (("한국인터넷진흥원",), "kisa.or.kr"),
        (("아이뉴스24", "inews24"), "inews24.com"),
        (("연합뉴스", "yonhap"), "yna.co.kr"),
        (("매일경제",), "mk.co.kr"),
        (("뉴시스", "newsis"), "newsis.com"),
        (("서울경제",), "sedaily.com"),
        (("이데일리",), "edaily.co.kr"),
        (("조선비즈",), "chosunbiz.com"),
        (("전자신문",), "etnews.com"),
        (("로이터", "reuters"), "reuters.com"),
    )
    for names, domain in domains:
        if any(name in source for name in names):
            return host == domain or host.endswith("." + domain)
    return source_trusted(source)


def korean_finance_issuer_verified(item: dict) -> bool:
    if not korean_finance_cyber_stage(item):
        return False
    source = str(item.get("source") or "").lower()
    try:
        host = (urllib.parse.urlsplit(str(item.get("publisher_url") or item.get("url") or "")).hostname or "").lower()
    except ValueError:
        return False
    issuers = (
        (("금융위원회",), "fsc.go.kr"),
        (("정책브리핑",), "korea.kr"),
        (("과기정통부", "과학기술정보통신부"), "msit.go.kr"),
    )
    return any((host == domain or host.endswith("." + domain)) and any(n in source for n in names) for names,domain in issuers)


def openai_cyber_growth_stage(item: dict) -> tuple[str, str] | None:
    """Company strategy, restricted cyber release, customer usage, and safety
    controls are separate stages. Plans/quotes are not measured revenue.
    """
    title = str(item.get("title") or "").lower().translate(
        str.maketrans({"‑": "-", "–": "-", "—": "-", "’": "'"})
    )
    context = f"{title} {item.get('description','')}".lower().translate(
        str.maketrans({"‑": "-", "–": "-", "—": "-", "’": "'"})
    )
    is_openai = any(x in context for x in ("openai", "오픈ai", "오픈에이아이"))
    if not is_openai:
        return None
    planned = any(x in title for x in (
        "plans to", "planning", "may ", "could ", "would ", "expected",
        "proposed", "rumored", "rumoured", "검토", "예정", "계획", "추진", "전망", "기대",
    ))
    if "gpt-6.1 astra" in title or (
        "astra" in title and any(x in title for x in ("shelves", "shelved", "출시 취소", "출시 보류"))
    ):
        if not planned and any(x in title for x in (
            "release restored", "release resumed", "now generally available",
            "출시 재개 확정", "정식 출시 완료",
        )):
            return "openai_safety_astra", "release_restored_reported"
        return "openai_safety_astra", "astra61_release_shelved_20260928"

    if "product work" in title or "제품 개발 업무" in title or "product development" in title:
        if any(x in title for x in ("resumes", "resumed", "재개 완료")) and not planned:
            return "openai_safety_work", "product_security_work_resumed_reported"
        if any(x in context for x in ("25%", "quarter", "security", "보안")):
            return "openai_safety_work", "quarter_product_work_paused_reported_20261117"

    if ("dali rajic" in title or "달리 라이치" in title) and any(
        x in context for x in ("revenue", "영업", "매출", "cro", "wiz", "위즈")
    ):
        if any(x in title for x in (
            "chief revenue officer replaced again", "revenue leadership replaced",
            "매출책임자 교체 확정",
        )):
            return "openai_revenue_exec", "executive_replaced_reported"
        return "openai_revenue_exec", "rajic_appointed_20260813"

    if ("chatgpt" in title and "codex" in title and any(
        x in context for x in ("merge", "merged", "combined", "integration", "통합", "superapp", "super app")
    )) or ("dots" in title and "chatgpt" in title and "openai" in title):
        if not planned and any(x in title for x in (
            "fully integrated enterprise platform launched",
            "combined enterprise superapp now available",
            "enterprise bundle revenue disclosed", "통합 플랫폼 매출 공개",
            "기업용 통합 플랫폼 정식 출시",
        )):
            return "openai_superapp", "combined_platform_commercial_milestone_reported"
        return "openai_superapp", "chatgpt_codex_teams_merged_20261117"

    if "daybreak" in title and any(x in title for x in (
        "frontline", "subsidy", "subsidized", "subsidies", "grants", "지원금", "보조",
    )):
        if not planned and any(x in title for x in (
            "grant dollars disbursed", "subsidy fully deployed",
            "subsidized usage realized", "지원액 집행 완료", "지원 실적 공개",
        )):
            return "openai_frontline", "funding_usage_disclosed_reported"
        return "openai_frontline", "subsidy_announced_20260903"

    model = bool(re.search(r"gpt-6(?:\.\d+)? cyber", title)) or "gpt-5.6 cyber" in title or "gpt6 cyber" in title
    if model:
        if not planned and any(x in title for x in (
            "red access now expanded", "red access expanded", "approved daybreak red general access",
            "daybreak red 전체 승인 고객에 개방", "승인 고객 접근 확대 완료",
        )):
            return "openai_cyber_models", "red_access_expanded_reported"
        if not planned and any(x in title for x in (
            "new cyber model released", "gpt-6.2 cyber released",
            "gpt-6.1 cyber released", "새 보안 특화 모델 출시",
        )):
            return "openai_cyber_models", "next_cyber_model_released_reported"
        if not planned and any(x in title for x in (
            "exploits revised", "new evaluation score published", "benchmark results updated",
            "평가 결과 수정", "안전성 재평가 결과",
        )):
            return "openai_cyber_models", "benchmark_or_safety_revised_reported"
        return "openai_cyber_models", "gpt6_cyber_approved_20261105"

    if "daybreak" in title:
        if not planned and any(x in title for x in (
            "new paid customer contract signed", "signed security contract",
            "secured paid customers", "유료 계약 체결", "유료 고객 계약 체결",
        )):
            return "openai_daybreak", "new_paid_contract_reported"
        if not planned and any(x in title for x in (
            "daybreak revenue reported", "cyber revenue disclosed",
            "daybreak annual recurring revenue", "독립 매출액 공개", "보안사업 매출 공개",
        )):
            return "openai_daybreak", "revenue_disclosed_reported"
        if not planned and any(x in title for x in (
            "paying customer count disclosed", "verified paid customer count",
            "유료 고객 수 공개", "유료 이용기관 수 공개",
        )):
            return "openai_daybreak", "paying_customer_count_disclosed_reported"
        if not planned and any(x in title for x in (
            "thousands of organizations", "thousands of users", "수천 조직",
            "수천 개 조직", "수천곳",
        )):
            return "openai_daybreak", "thousands_orgs_reported_20261117"
        return "openai_daybreak", "program_started_202605"

    if "openai" in title and not planned and any(x in title for x in (
        "cybersecurity revenue disclosed", "cyber annual revenue reported",
        "cybersecurity sales figures released", "사이버보안 매출액 공개",
    )):
        return "openai_brockman", "measured_cyber_revenue_reported"
    if "openai" in title and not planned and any(x in title for x in (
        "enterprise cyber contract signed", "security customer deal announced",
        "기업 보안 계약 체결", "기업 보안 신규 수주",
    )):
        return "openai_brockman", "new_enterprise_cyber_contract_reported"
    if "brockman" in title or "브록먼" in title:
        if not planned and any(x in title for x in (
            "cybersecurity revenue disclosed", "cyber annual revenue reported",
            "cybersecurity sales figures released", "사이버보안 매출액 공개",
        )):
            return "openai_brockman", "measured_cyber_revenue_reported"
        if not planned and any(x in title for x in (
            "enterprise cyber contract signed", "security customer deal announced",
            "기업 보안 계약 체결", "기업 보안 신규 수주",
        )):
            return "openai_brockman", "new_enterprise_cyber_contract_reported"
        if any(x in context for x in (
            "management", "cyber", "product", "sales", "coding", "경영",
            "보안", "영업", "코딩",
        )):
            return "openai_brockman", "management_cyber_outlook_20261117"
    return None


def openai_cyber_growth_publisher_verified(item: dict) -> bool:
    """Verify source host before turning a cyber headline into a revenue stage."""
    if not openai_cyber_growth_stage(item):
        return True
    source = str(item.get("source") or "").strip().lower()
    url = str(item.get("publisher_url") or item.get("url") or "")
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    domains = (
        (("openai",), "openai.com"),
        (("the information",), "theinformation.com"),
        (("reuters",), "reuters.com"),
        (("techcrunch",), "techcrunch.com"),
        (("axios",), "axios.com"),
        (("wall street journal", "wsj"), "wsj.com"),
    )
    for names, domain in domains:
        if any(name in source for name in names):
            return host == domain or host.endswith("." + domain)
    return source_trusted(source)


def openai_cyber_growth_issuer_verified(item: dict) -> bool:
    if not openai_cyber_growth_stage(item):
        return False
    source = str(item.get("source") or "").lower()
    if not source.startswith("openai"):
        return False
    return openai_cyber_growth_publisher_verified(item)


def meta_safety_stage(item: dict) -> tuple[str, str] | None:
    """Distinguish newly executed Meta safety steps from reprinted old pledges."""
    title = str(item.get("title") or "").lower()
    context = f"{item.get('title','')} {item.get('description','')}".lower()
    if not any(t in context for t in ("meta", "zuckerberg", "alexandr wang", "메타", "알렉산더 왕", "muse")):
        return None
    # New concrete actions take priority over any historical agreement
    # mentioned in the same article.
    if "muse" in title and any(t in title for t in ("muse wonder", "muse spark", "muse 2")) and any(
        t in title for t in ("suspends", "halts launch", "delays launch", "delays release",
                           "postpones", "pauses rollout", "cancels release", "출시 중단")
    ):
        model = re.search(r"muse\s+(wonder|spark)(?:\s+(\d+(?:\.\d+)?))?", title)
        tag = "_".join(x for x in model.groups() if x) if model else "new_model"
        return "meta_muse", f"{tag}_new_release_paused_reported"
    if any(t in title for t in ("appoints independent auditor", "names independent auditor",
                                "selects independent evaluator", "독립 감사인 선임")):
        return "meta_oversight", "auditor_appointed_reported"
    if any(t in title for t in ("publishes external audit", "releases independent audit",
                                "external audit finds", "independent audit finds", "독립 감사 결과 발표")):
        return "meta_oversight", "audit_findings_reported"
    if ("board" in title or "이사회" in title) and any(t in title for t in (
        "orders halt", "orders pause", "orders suspension", "중단 명령"
    )):
        return "meta_oversight", "board_order_reported"
    if ("compute" in title or "컴퓨팅" in title) and re.search(r"\d+(?:\.\d+)?\s*%", title) and any(
        t in title for t in ("discloses", "measured", "actually allocated", "실제 배분", "실측")
    ):
        return "meta_rsi", "measured_allocation_reported"

    if "muse" in context and (
        any(t in context for t in ("delayed shipping muse", "delayed muse for several months",
                                   "meta delayed muse for months", "muse 출시를 수개월 연기",
                                   "muse의 출시를 수개월 연기", "muse launch delayed for months"))
        or ("delayed" in context and "muse" in context and "for months" in context)
    ):
        return "meta_muse", "old_safety_delay_20260915"
    if any(t in context for t in ("si accords", "white house accord on super intelligence",
                                  "joint commitment on frontier responsibilities")) and any(
        t in context for t in ("signed", "signing", "led", "주도", "서명", "체결")
    ):
        return "meta_si_accord", "original_signing_20260929"
    if any(t in context for t in ("recursive self-improvement", "rsi", "재귀적 자기개선")) and (
        "compute" in context or "컴퓨팅" in context
    ) and any(t in context for t in ("significant majority", "vast majority", "절대다수", "대부분")):
        return "meta_rsi", "serving_majority_principle_202608"
    return None


def meta_safety_source_verified(item: dict) -> bool:
    """Verify actual publishers for Meta safety-specific event stages."""
    if not meta_safety_stage(item):
        return True
    source = str(item.get("source") or "").lower().strip()
    try:
        host = (urllib.parse.urlsplit(str(item.get("publisher_url") or item.get("url") or "")).hostname or "").lower()
    except ValueError:
        return False
    allowed = {
        "meta": ("about.fb.com", "meta.com", "ai.meta.com", "investor.atmeta.com"),
        "reuters": ("reuters.com",),
        "associated press": ("apnews.com",),
        "ap news": ("apnews.com",),
        "the information": ("theinformation.com",),
        "fortune": ("fortune.com",),
        "bloomberg": ("bloomberg.com",),
        "cnbc": ("cnbc.com",),
    }
    return any(host == domain or host.endswith("." + domain) for domain in allowed.get(source, ()))


def bank_agent_policy_stage(item: dict) -> tuple[str, str] | None:
    """Distinguish internal banking AI safety adoption from older AI-lab hacks."""
    headline = str(item.get("title") or "").lower()
    title = re.sub(r"[^a-z0-9가-힣]+", " ", headline).strip()
    context = headline + " " + str(item.get("description") or "").lower()
    bank_topic = any(t in context for t in ("bank", "lender", "financial institution",
        "financial stability board", "occ", "federal reserve", "fsb", "은행", "금융기관",
        "jpmorgan", "morgan stanley", "wells fargo", "citigroup", "citibank",
        "goldman sachs", "bank of america", "charles schwab", "capital one"))
    ai_agent = any(t in context for t in ("ai agent", "ai-agent", "agentic ai",
        "autonomous agent", "super intelligence", "ai 에이전트", "자율형 ai"))
    if not bank_topic or not ai_agent and not (
        "fsb" in context and "sound practices" in context and "ai" in context
    ):
        return None

    # Explicitly dated existing milestones: no new alarm on RSS re-indexing.
    if "banks tighten ai agent controls" in title and "safeguards" in title:
        return "bank_agents", "internal_controls_reuters_20261123"
    if ("banks" in title and "third party ai agents" in title
            and any(t in title for t in ("blocking", "blocked", "detect"))):
        return "bank_agents", "external_agent_blocking_20261022"
    if ("fsb" in context or "financial stability board" in context) and (
        "sound practices" in context and any(t in context for t in ("final", "finalis", "finaliz"))
    ):
        return "bank_agents", "fsb_ai_practices_20261015"
    if ("occ" in context or "office of the comptroller of the currency" in context) and (
        "supervisory framework" in context and "super intelligence" in context
    ) and not any(t in title for t in ("revises", "revised", "updated", "amends")):
        return "bank_agents", "occ_si_framework_20261104"
    if "barr" in title and "federal reserve" in context and "ai agent" in context:
        return "bank_agents", "fed_barr_remarks_20261116"

    # Require actual enacted obligations, not consultations or general warnings.
    if any(t in title for t in ("occ", "federal reserve", "fdic", "bank regulators")):
        if any(t in title for t in ("final rule", "mandatory rule", "enforceable regulation",
            "최종 규정 공포", "은행 의무화")) and not any(t in title for t in (
            "proposed", "draft", "expected", "might", "could", "예정", "검토")):
            return "bank_agent_supervision", "new_mandatory_rule_reported"
        if any(t in title for t in ("issues new agentic ai guidance",
            "issues updated supervisory framework", "new guidance published",
            "새 감독 지침 발표")):
            return "bank_agent_supervision", "new_guidance_reported"

    named = (
        ("jpmorgan", ("jpmorgan", "jp morgan", "jp모건")),
        ("morgan_stanley", ("morgan stanley", "모건스탠리")),
        ("wells_fargo", ("wells fargo", "웰스파고")),
        ("citi", ("citigroup", "citibank", "씨티은행")),
        ("goldman", ("goldman sachs", "골드만삭스")),
        ("bofa", ("bank of america", "뱅크오브아메리카")),
        ("schwab", ("charles schwab", "찰스슈왑")),
        ("capitalone", ("capital one", "캐피털원")),
    )
    bank = next((k for k, terms in named if any(t in headline for t in terms)), None)
    if not bank:
        return None
    if any(t in headline for t in ("no bank breach", "not compromised", "no evidence",
        "no incidents", "no ai agent breach", "no agent breach", "blocked attempt",
        "차단 성공", "침해 없음")):
        return None
    if any(t in headline for t in ("confirms ai agent breach", "ai agent breach confirmed",
        "bank systems compromised by ai agent", "ai agent unauthorized transactions confirmed",
        "은행 ai 에이전트 침해 확인")):
        return "bank_agent_"+bank, "incident_reported"
    if any(t in headline for t in ("plans to", "may ", "could ", "expected to",
        "proposal", "proposed", "considering", "계획", "검토")):
        return None
    if any(t in headline for t in ("signed security contract", "signs ai agent security deal",
        "awards ai agent security contract", "보안 계약 체결")):
        return "bank_agent_"+bank, "paid_contract_reported"
    if any(t in headline for t in ("tests ai agent kill switch", "tests kill switch",
        "kill switch test completed", "tests agent shutdown", "backup continuity tested",
        "킬 스위치 시험")):
        return "bank_agent_"+bank, "shutdown_test_reported"
    if any(t in headline for t in ("deploys", "rolls out", "implements", "introduces",
        "enforces", "launches", "운영 개시", "도입 완료")) and any(t in headline for t in (
        "ai agent", "agentic ai", "agent access", "agent credentials", "에이전트")):
        return "bank_agent_"+bank, "production_controls_reported"
    return None


def bank_agent_publisher_verified(item: dict) -> bool:
    """A source name is not proof of its publisher or of a bank compromise."""
    if not bank_agent_policy_stage(item):
        return True
    source = str(item.get("source") or "").lower().strip()
    try:
        host = (urllib.parse.urlsplit(str(item.get("publisher_url") or item.get("url") or "")).hostname or "").lower()
    except ValueError:
        return False
    trusted = (
        (("reuters",), ("reuters.com",)),
        (("bloomberg",), ("bloomberg.com",)),
        (("financial times",), ("ft.com",)),
        (("associated press", "ap news"), ("apnews.com",)),
        (("occ", "office of the comptroller of the currency"), ("occ.treas.gov",)),
        (("federal reserve", "federal reserve board"), ("federalreserve.gov",)),
        (("fsb", "financial stability board"), ("fsb.org",)),
        (("jpmorgan", "jpmorgan chase"), ("jpmorganchase.com", "jpmorgan.com")),
        (("morgan stanley",), ("morganstanley.com",)),
        (("wells fargo",), ("wellsfargo.com",)),
        (("citi", "citigroup"), ("citigroup.com", "citi.com")),
        (("goldman sachs",), ("goldmansachs.com",)),
        (("bank of america",), ("bankofamerica.com",)),
        (("charles schwab",), ("schwab.com",)),
        (("capital one",), ("capitalone.com",)),
    )
    for names, domains in trusted:
        if source in names:
            return any(host == d or host.endswith("."+d) for d in domains)
    return False


def bank_agent_issuer_verified(item: dict) -> bool:
    if not bank_agent_policy_stage(item) or not bank_agent_publisher_verified(item):
        return False
    return str(item.get("source") or "").lower().strip() not in {
        "reuters", "bloomberg", "financial times", "associated press", "ap news",
    }


# Separate the National Assembly bill and the FSC supervisory regulation.
# A subcommittee vote is not committee passage, a statute, or a penalty.
KR_FINANCE_LAW_CATEGORY = "전자금융거래법 금융보안 과징금·입법 단계"
KR_FINANCE_RULE_CATEGORY = "전자금융감독규정 금융보안 의무·행정지도 단계"
KR_FINANCE_SECURITY_FAMILIES = {"kr_efinance_security_bill", "kr_efinance_security_rule"}

def kr_finance_security_topic(item: dict) -> str | None:
    title = str(item.get("title") or "")
    context = title + " " + str(item.get("description") or "")
    tight = re.sub(r"\s+", "", context)
    head = re.sub(r"\s+", "", title)
    security = any(w in tight for w in ("보안", "해킹", "과징금", "정보보호",
        "정보유출", "개인신용정보", "침해", "취약점", "전자금융거래정보", "IT자산", "전산자산"))
    if not security:
        return None
    if "전자금융감독규정" in head or (
        "행정지도" in head and "전자금융감독규정" in tight
    ):
        return "kr_efinance_security_rule"
    if any(w in head for w in ("전자금융거래법", "전금법", "2214714", "2218583")):
        return "kr_efinance_security_bill"
    return None

def kr_finance_security_stage(item: dict) -> tuple[str, str] | None:
    family = kr_finance_security_topic(item)
    if not family:
        return None
    title = re.sub(r"\s+", "", str(item.get("title") or ""))
    # A later step mentioned as planned does not invalidate an earlier vote.
    # Strip forward-looking clauses before testing the affirmative stage.
    chunks = [c for c in re.split(r"[.…,;·/]|[—–]", title) if c]
    future = ("미통과", "통과못", "통과실패", "통과할까", "통과여부",
              "통과가능성", "의결가능성", "통과예정", "의결예정", "가결예정",
              "통과전망", "의결전망", "가결전망", "공포예정",
              "시행예정", "시행목표", "시행추진", "시행될", "통과촉구",
              "의결촉구", "통과기대", "통과해야", "통과키로", "의결키로",
              "의결할", "통과할", "통과논의", "의결논의", "예정", "목표",
              "검토중", "추진중")
    negative = ("부결", "통과불발", "의결불발", "처리불발", "심사보류", "가결불발")
    for clause in chunks:
        if any(w in clause for w in negative):
            return family, "decision_delayed_or_rejected_reported"
    # Announcing a consultation or promulgating a regulation with a future
    # effective date is a completed act distinct from actual implementation.
    if family == "kr_efinance_security_rule":
        if any(w in title for w in ("규정변경예고", "개정안예고", "행정예고")) and not any(
            w in title for w in ("예고예정", "예고검토", "예고할", "예고방침")
        ):
            return family, "consultation_notice_reported"
        for clause in chunks:
            if any(w in clause for w in future):
                continue
            if "행정지도" in clause and any(w in clause for w in ("의결", "시행", "발령", "확정")):
                return family, "administrative_guidance_issued_reported"
            if any(w in clause for w in ("금융위의결", "금융위원회의결", "개정안의결",
                                        "최종확정", "규정개정확정")):
                return family, "final_rule_adopted_reported"
            if any(w in clause for w in ("개정규정시행", "감독규정시행", "시행개시", "정식시행")):
                return family, "rule_in_effect_reported"
        return None
    if "시행령" in title:
        if any(w in title for w in ("입법예고", "개정안예고")) and not any(
            w in title for w in ("예고예정", "예고검토", "예고할")
        ):
            return family, "decree_consultation_reported"
        for clause in chunks:
            if "시행령" not in clause or any(w in clause for w in future):
                continue
            if any(w in clause for w in ("국무회의의결", "공포", "최종확정")):
                return family, "decree_adopted_reported"
            if re.search(r"시행령(?:[가-힣]{0,8})?(?:시행|발효)", clause):
                return family, "decree_in_effect_reported"
        # "소위 통과, 시행령에서 정할 예정" is still a bill vote.
    for clause in chunks:
        if any(w in clause for w in future):
            continue
        if "공포" in clause and any(w in clause for w in ("개정법", "개정안", "법공포", "전금법공포")):
            return family, "statute_promulgated_reported"
        if any(w in clause for w in ("개정법시행", "전금법시행", "법률시행", "개정법률시행", "발효")):
            return family, "statute_in_effect_reported"
    # Bind each affirmative vote to the body that actually voted, not to the
    # mere occurrence of "본회의" elsewhere in a headline.
    votes = (
        (r"(?:법사위|법제사법위원회)(?:법안심사)?(?:제?\d+)?소위(?:원회)?", "judiciary_subcommittee_passed_reported"),
        (r"(?:정무위(?:원회)?|정무)(?:법안심사)?(?:제?\d+)?소위(?:원회)?|법안심사(?:제?\d+)?소위(?:원회)?|법안소위", "policy_subcommittee_passed_reported"),
        (r"본회의", "plenary_passed_reported"),
        (r"(?:법사위|법제사법위원회)(?:전체회의)?", "judiciary_committee_passed_reported"),
        (r"정무위(?:원회)?(?:전체회의)?", "policy_committee_passed_reported"),
    )
    for clause in chunks:
        if any(w in clause for w in future):
            continue
        for body, stage in votes:
            if re.search(r"(?:"+body+r")(?:에서|를|서|문턱|안건)?(?:통과|가결|의결|처리완료)", clause):
                return family, stage
    return None

def kr_finance_security_recent_references(now: dt.datetime) -> list[dict]:
    # 2026-11-24 15:27 KST, original publisher's indexed breaking headline.
    # Original article fetch was unavailable; treat only as a press report.
    published = dt.datetime(2026, 11, 24, 6, 27, tzinfo=UTC)
    if not (dt.timedelta(0) <= now - published <= dt.timedelta(hours=MAX_AGE_HOURS)):
        return []
    return [{
        "kind": "news",
        "query": "dated verified press headline recovery",
        "title": "해킹 금융사 매출 3% 과징금…전금법 개정안, 정무 1소위 통과",
        "description": "2026-11-24 15:27 KST 머니투데이 속보 제목 확인. 소위 통과 보도이며 국회 당일 의결원문과 최종 매출 분모는 미확보. 본회의 통과 또는 시행 아님.",
        "source": "머니투데이",
        "publisher_url": "https://www.mt.co.kr/",
        "url": "https://www.mt.co.kr/politics/2026/11/24/2026112414395119677",
        "published_at": published.isoformat(),
    }]

def kr_finance_security_source_verified(item: dict) -> bool:
    if not kr_finance_security_topic(item):
        return True
    source = str(item.get("source") or "").strip().lower()
    try:
        host = (urllib.parse.urlsplit(str(item.get("publisher_url") or item.get("url") or "")).hostname or "").lower()
    except ValueError:
        return False
    sources = (
        (("머니투데이", "moneytoday", "the300", "머니투데이 the300"), ("mt.co.kr",)),
        (("매일경제", "매경",), ("mk.co.kr",)),
        (("이데일리",), ("edaily.co.kr",)),
        (("연합뉴스", "yonhap"), ("yna.co.kr",)),
        (("한국경제",), ("hankyung.com",)),
        (("서울경제",), ("sedaily.com",)),
        (("뉴스1",), ("news1.kr",)),
        (("뉴시스",), ("newsis.com",)),
        (("sbs biz", "sbs비즈"), ("biz.sbs.co.kr",)),
        (("전자신문",), ("etnews.com",)),
        (("금융위원회", "금융위"), ("fsc.go.kr",)),
        (("국회", "대한민국국회", "국회 정무위원회", "국회사무처"), ("assembly.go.kr",)),
        (("법제처", "국민참여입법센터", "국가법령정보센터"), ("lawmaking.go.kr", "law.go.kr", "moleg.go.kr")),
        (("대한민국 전자관보", "전자관보"), ("gwanbo.go.kr",)),
        (("대한민국 정책브리핑", "정책브리핑"), ("korea.kr",)),
    )
    return any(source in names and any(host == d or host.endswith("."+d) for d in domains)
               for names, domains in sources)

def kr_finance_security_issuer(item: dict) -> bool:
    if not kr_finance_security_source_verified(item):
        return False
    return str(item.get("source") or "").strip().lower() in {
        "금융위원회", "금융위", "국회", "대한민국국회", "국회 정무위원회",
        "국회사무처", "법제처", "국민참여입법센터", "국가법령정보센터",
        "대한민국 전자관보", "전자관보", "대한민국 정책브리핑", "정책브리핑",
    }

# Quantum migration monitoring belongs only to the policy watcher.
QSEC_CATEGORY = "양자보안 전환·정책·조달·상용화"
QSEC_QUERIES = [
    '("양자내성암호" OR "양자보안체계") (국정원 OR 과기정통부 OR KISA OR 조달청) (지침 OR 가이드라인 OR 입찰 OR 예산 OR 시행 OR 완료)',
    'site:nis.go.kr ("양자" OR "암호") ("전환" OR "관리 지침" OR "사용기준" OR "가이드라인")',
    'site:ncsc.go.kr ("양자내성암호" OR "암호 키 관리" OR "암호 안전성 기준")',
    '("양자내성암호" OR "PQC") ("시범전환" OR "본사업" OR "전환 지원") (선정 OR 협약 OR 완료 OR 검수 OR 연장 OR 조달 OR 공고)',
    '("양자내성암호" OR "양자암호" OR "암호자산") (드림시큐리티 OR 케이스마텍 OR 모빌위더스 OR 대영에스텍 OR 케이사인 OR 아톤 OR 라온시큐어 OR 아이씨티케이 OR 엑스게이트) (계약 OR 검증 OR 공급 OR 수주 OR 매출 OR 완료)',
    '("양자암호" OR "양자내성암호") (SK텔레콤 OR SK브로드밴드 OR KT OR 삼성전자 OR 코위버 OR 한국첨단소재 OR 케이씨에스 OR 우리로) (구축 OR 계약 OR 납품 OR 상용화 OR 인증)',
    '("post-quantum cryptography" OR "quantum-safe") (NIST OR NCSC OR "European Commission" OR "Quantum Act" OR "Bank of England") (migration OR deadline OR procurement OR guidance OR regulation)',
    '("post-quantum cryptography" OR PQC OR "crypto agility") (Google OR Microsoft OR Cisco OR DigiCert OR "Palo Alto Networks" OR IBM OR Cloudflare) (deployment OR contract OR certification OR migration)',
    '("quantum key distribution" OR QKD OR "post-quantum cryptography") (government OR bank OR telecom OR "ID Quantique") ("contract awarded" OR procurement OR deployment OR certification)',
]
# Additional same-watcher queries (English edition, existing Korean feed unchanged).
QSEC_QUERIES.extend([
    '("Anthropic" OR "Claude" OR "Cryptography Incident Review Group" OR CIRG) (cryptanalysis OR "cryptographic result" OR "RSA-2048")',
    'site:anthropic.com (cryptanalysis OR cryptographic OR cryptography) (research OR paper OR results)',
    '("RSA-2048" OR "암호분석" OR "암호해독") (CIRG OR 앤트로픽 OR "양자보안" OR "crypto agility") (검증 OR 발표 OR advisory)',
    '("Quantum Act" OR "COM(2026) 965" OR "2026/0365") (STEF OR "Sovereign Tech Equity Fund" OR "implementing act" OR "delegated act" OR procurement)',
    '("post-quantum cryptography" OR PQC) ("national transition plan" OR "national roadmap" OR "national migration plan") (published OR adopted OR pilot)',
    '("Apple" OR "macOS" OR "iMessage" OR "corecrypto") (PQC OR "post-quantum" OR "quantum-secure") (TLS OR VPN OR SSH OR CryptoKit OR "ML-KEM" OR "ML-DSA" OR release OR verification)',
])
QSEC_QUERIES.extend([
    '("NSA" OR "CISA" OR "ONCD" OR "National Cyber Director") ("post-quantum cryptography" OR "cryptographic capabilities" OR "CNSA 2.0") (statement OR advisory OR guidance OR procurement)',
    '(site:nsa.gov OR site:cisa.gov OR site:whitehouse.gov) ("post-quantum" OR "advanced cryptographic attacks" OR "cryptographic bill of materials")',
    '("FAR" OR "Federal Acquisition Regulation" OR NIST OR OMB) ("post-quantum cryptography" OR PQC) ("14412" OR "proposed rule" OR "final rule" OR validation OR pilot OR procurement)',
    '("Amazon" OR "Anthropic" OR "Apple" OR "Cloudflare" OR "Google" OR "Microsoft" OR "OpenAI" OR "Oracle") ("post-quantum cryptography" OR PQC) ("joint statement" OR deployment OR migration OR certification OR procurement OR contract)',
    '("NCSC" OR "Australian Signals Directorate" OR NIST OR CIRG) ("lattice cryptography" OR "post-quantum cryptography") (assessment OR statement OR guidance OR standards OR research)',
])
QSEC_QUERIES.extend([
    '(ECB OR EBA OR FINMA OR PRA OR FCA OR "Bank of Spain" OR "Bank of Portugal" OR FSB OR HKMA OR "US Treasury") ("post-quantum" OR "quantum-safe" OR cryptography) (supervision OR "dear CEO" OR survey OR "stress test" OR procurement OR migration)',
    '("bank" OR "financial sector" OR HSBC OR JPMorgan OR Citi) ("post-quantum cryptography" OR "quantum-safe" OR PQC) (budget OR "contract awarded" OR "pilot launched" OR "migration completed" OR certification)',
    '("银行" OR 银行业 OR 은행 OR 금융권) (后量子 OR 抗量子 OR 양자내성암호 OR PQC) (监管 OR 成本 OR 预算 OR 合同 OR 감독 OR 예산 OR 계약 OR 도입)',
    'site:blog.cloudflare.com ("post-quantum" OR PQC) (2027 OR "critical vendors" OR certificates OR deployment)',
])
QSEC_QUERIES.extend(pqc_migration.QUERIES)
QSEC_KISA_FEEDS = (
    "https://www.kisa.or.kr/rss/401",
    "https://www.kisa.or.kr/rss/402",
    "https://www.kisa.or.kr/rss/403",
)
QSEC_PILOTS = {
    "telecom": ("통신", "드림시큐리티", "국가과학기술연구망(KREONET)"),
    "finance": ("금융", "케이스마텍", "하나카드 결제 인프라"),
    "traffic": ("교통", "모빌위더스", "판교제로시티 지능형 교통 시스템"),
    "defense": ("국방", "대영에스텍", "스마트부대 통합플랫폼"),
    "space": ("우주", "케이사인", "인공위성·지상국 통신"),
}
QSEC_REFERENCES = {
    "qsec_crypto:hawk_aes_20260728": {"source_url":"https://www.anthropic.com/research/discovering-cryptographic-weaknesses","status":"historical_reference_not_delivery: Jul 28 HAWK and round-reduced AES research, no production impact"},
    "qsec_crypto:rsa896_20260919": {"source_url":"https://postquantum.com/security-pqc/rsa-896-factored-claude-gpus/","status":"historical_reference_not_delivery: RSA-896 result; 2048 GPU count not RSA-2048 bit size"},
    "qsec_apple:pq3_2024": {"source_url":"https://security.apple.com/blog/imessage-pq3/","status":"historical_reference_not_delivery: Feb 2024 PQ3 iMessage"},
    "qsec_apple:macos26_network_2025": {"source_url":"https://support.apple.com/guide/security/quantum-secure-cryptography-apple-devices-secc7c82e533/1/web","status":"historical_reference_not_delivery: macOS 26 TLS VPN SSH CryptoKit; supporting server required; Nov 30 article is historical review"},
    "qsec_apple:corecrypto_verification_202605": {"source_url":"https://security.apple.com/blog/formal-verification-corecrypto/","status":"historical_reference_not_delivery: May 2026 implementation correctness proof, not a proof of unbreakability"},
    "qsec_kr:pilot_2026_call": {"source_url":"https://www.kisa.or.kr/401/form?postSeq=3592","status":"historical_reference_not_delivery: Jan 30 2026; 45억원, 5개 분야 각 최대 9억원, 사업기간 12월 15일까지"},
    "qsec_kr:pilot_2026_selected": {"source_url":"https://eiec.kdi.re.kr/policy/materialView.do?num=280593","status":"historical_reference_not_delivery: May 6 five selected consortia; no acceptance or completion"},
    "qsec_kr:law_2026_promulgated": {"source_url":"https://www.law.go.kr/LSW/lsInfoP.do?efYd=20261120&lsiSeq=286075","status":"historical_reference_not_delivery: May 19 promulgation of Act 21649"},
    "qsec_kr:law_2026_effective": {"source_url":"https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=286703","status":"historical_reference_not_delivery: Art 18-2 effective Nov 20; conditional agency obligations and possible financial support"},
    "qsec_kr:target_2031": {"source_url":"https://nis.go.kr/CM/1_4/view.do?seq=433","status":"historical_reference_not_delivery: Nov 16 critical systems 2035 to 2031 target"},
    "qsec_kr:guidance_draft": {"source_url":"https://nis.go.kr/CM/1_4/view.do?seq=433","status":"historical_reference_not_delivery: Nov 16 drafts, final H1 2027; key management guideline by year end is a plan"},
    "qsec_us:nist_8547_final": {"source_url":"https://csrc.nist.gov/pubs/ir/8547/final","status":"historical_reference_not_delivery: Oct 27 final NIST IR 8547"},
    "qsec_eu:roadmap_2025": {"source_url":"https://digital-strategy.ec.europa.eu/en/library/coordinated-implementation-roadmap-transition-post-quantum-cryptography","status":"historical_reference_not_delivery: 2025 roadmap, not binding Quantum Act"},
    "qsec_google:target_2029": {"source_url":"https://blog.google/innovation-and-ai/technology/safety-security/cryptography-migration-timeline/","status":"historical_reference_not_delivery: 2029 target, not completion"},
    "qsec_microsoft:target_2029": {"source_url":"https://www.microsoft.com/en-us/security/blog/2026/07/10/securing-our-future-july-2026-progress-report-on-microsofts-secure-future-initiative/","status":"historical_reference_not_delivery: 2029 target, not completion"},
}
# Per-project selection is old; later acceptance/completion is NOT a baseline.
for _sector in QSEC_PILOTS:
    QSEC_REFERENCES[f"qsec_kr:pilot_2026_{_sector}_selected"] = dict(QSEC_REFERENCES["qsec_kr:pilot_2026_selected"])

QSEC_PUBLISHERS = (
    (("nsa.gov",), ("nsa","national security agency"), True),
    (("media.defense.gov",), ("nsa","national security agency"), True),
    (("bankingsupervision.europa.eu","ecb.europa.eu"), ("ecb","european central bank","유럽중앙은행"), True),
    (("eba.europa.eu",), ("eba","european banking authority"), True),
    (("parliament.uk",), ("parliament","uk parliament"), True),
    (("fca.org.uk",), ("fca","financial conduct authority"), True),
    (("finma.ch",), ("finma","swiss financial market supervisory authority"), True),
    (("bde.es",), ("banco de españa","bank of spain"), True),
    (("bportugal.pt",), ("banco de portugal","bank of portugal"), True),
    (("home.treasury.gov",), ("treasury",), True),
    (("fsb.org",), ("financial stability board","fsb"), True),
    (("bis.org",), ("bank for international settlements","bis"), True),
    (("hkma.gov.hk",), ("hong kong monetary authority","hkma"), True),
    (("mas.gov.sg",), ("monetary authority of singapore","mas"), True),
    (("hsbc.com",), ("hsbc",), True),
    (("jpmorganchase.com",), ("jpmorgan","jp morgan"), True),
    (("citi.com",), ("citi",), True),
    (("bankofamerica.com",), ("bank of america",), True),
    (("lloydsbankinggroup.com",), ("lloyds",), True),
    (("barclays.com",), ("barclays",), True),
    (("db.com",), ("deutsche bank",), True),
    (("bnpparibas.com",), ("bnp paribas",), True),
    (("ft.com",), ("financial times",), False),
    (("wallstreetcn.com",), ("华尔街见闻","wallstreetcn","화얼제젠원"), False),
    (("cisa.gov",), ("cisa","cybersecurity and infrastructure security agency"), True),
    (("whitehouse.gov",), ("white house","office of the national cyber director","oncd"), True),
    (("cyber.gov.au",), ("asd","australian signals directorate","australian cyber security centre"), True),
    (("omb.gov",), ("omb","office of management and budget"), True),
    (("federalregister.gov",), ("federal register",), True),
    (("acquisition.gov",), ("far council","acquisition.gov"), True),
    (("aboutamazon.com","amazon.com"), ("amazon","about amazon","amazon web services","aws"), True),
    (("openai.com",), ("openai",), True),
    (("oracle.com",), ("oracle",), True),
    (("newspim.com",), ("뉴스핌","newspim"), False),
    (("therecord.media",), ("the record",), False),
    (("anthropic.com",), ("anthropic",), True),
    (("cloudflare.com",), ("cloudflare","클라우드플레어"), True),
    (("cirg.org",), ("cirg","cryptography incident review group"), True),
    (("apple.com",), ("apple","애플"), True),
    (("techmeme.com",), ("techmeme",), False),
    (("coindesk.com",), ("coindesk",), False),
    (("dailysecu.com",), ("데일리시큐","dailysecu"), False),
    (("datanet.co.kr",), ("데이터넷","datanet"), False),
    (("bloter.net",), ("블로터","bloter"), False),
    (("postquantum.com",), ("postquantum",), False),
    (("cyberscoop.com",), ("cyberscoop",), False),
    (("eib.org",), ("eib","european investment bank"), True),
    (("enisa.europa.eu",), ("enisa","european union agency for cybersecurity"), True),
    (("bsi.bund.de",), ("bsi","bundesamt für sicherheit"), True),
    (("cyber.gouv.fr","ssi.gouv.fr"), ("anssi","agence nationale de la sécurité"), True),
    (("ncsc.nl",), ("ncsc","nationaal cyber security centrum"), True),
    (("digst.dk",), ("danish agency for digital government","digitaliseringsstyrelsen"), True),
    (("nis.go.kr","ncsc.go.kr"), ("국정원","국가정보원","국가사이버안보센터","nis","ncsc"), True),
    (("kisa.or.kr","kisa.kr"), ("kisa","한국인터넷진흥원"), True),
    (("msit.go.kr",), ("과기정통부","과학기술정보통신부","msit"), True),
    (("law.go.kr","moleg.go.kr"), ("법제처","국가법령정보센터"), True),
    (("g2b.go.kr","pps.go.kr"), ("나라장터","조달청"), True),
    (("eiec.kdi.re.kr","korea.kr"), ("kdi","경제정책자료","정책브리핑","과학기술정보통신부"), True),
    (("iitp.kr","kisti.re.kr","kisa.or.kr","fsc.go.kr","fss.or.kr","fsec.or.kr"), ("iitp","정보통신기획평가원","한국과학기술정보연구원","kisti","금융위원회","금융감독원","금융보안원"), True),
    (("nist.gov",), ("nist","national institute of standards"), True),
    (("ncsc.gov.uk",), ("ncsc","national cyber security centre"), True),
    (("europa.eu",), ("european commission","european union","european parliament","council of the","shaping europe","유럽연합"), True),
    (("bankofengland.co.uk",), ("bank of england","영란은행"), True),
    (("google.com","blog.google"), ("google","the keyword"), True),
    (("microsoft.com",), ("microsoft",), True),
    (("cisco.com",), ("cisco",), True),
    (("digicert.com",), ("digicert",), True),
    (("paloaltonetworks.com",), ("palo alto","unit 42"), True),
    (("ibm.com",), ("ibm",), True),
    (("cloudflare.com",), ("cloudflare",), True),
    (("ionq.com",), ("ionq",), True),
    (("idquantique.com",), ("id quantique",), True),
    (("atoncorp.com",), ("아톤","aton"), True),
    (("raon.com",), ("라온","raon"), True),
    (("ictk.com",), ("아이씨티케이","ictk"), True),
    (("dreamsecurity.com",), ("드림시큐리티","dreamsecurity"), True),
    (("ksign.com",), ("케이사인","ksign"), True),
    (("axgate.com",), ("엑스게이트","axgate"), True),
    (("sktelecom.com",), ("sk텔레콤","sk telecom"), True),
    (("kt.com",), ("kt","케이티"), True),
    (("samsung.com",), ("삼성전자","samsung"), True),
    (("dart.fss.or.kr","kind.krx.co.kr"), ("dart","kind","금융감독원","한국거래소"), True),
    (("yna.co.kr",), ("연합뉴스","yonhap"), False),
    (("etnews.com",), ("전자신문","etnews"), False),
    (("newsis.com",), ("뉴시스","newsis"), False),
    (("news1.kr",), ("뉴스1","news1"), False),
    (("mt.co.kr",), ("머니투데이","moneytoday"), False),
    (("mk.co.kr",), ("매일경제",), False),
    (("hankyung.com",), ("한국경제",), False),
    (("sedaily.com",), ("서울경제",), False),
    (("edaily.co.kr",), ("이데일리",), False),
    (("chosunbiz.com",), ("조선비즈",), False),
    (("inews24.com",), ("아이뉴스24","inews24"), False),
    (("ddaily.co.kr",), ("디지털데일리",), False),
    (("boannews.com",), ("보안뉴스",), False),
    (("thelec.kr",), ("디일렉","thelec"), False),
    (("reuters.com",), ("reuters",), False),
    (("bloomberg.com",), ("bloomberg",), False),
    (("ft.com",), ("financial times",), False),
    (("wsj.com",), ("wall street journal","wsj"), False),
    (("apnews.com",), ("associated press","ap news"), False),
    (("theinformation.com",), ("the information",), False),
    (("securityweek.com",), ("securityweek",), False),
    (("theregister.com",), ("the register",), False),
    (("techcrunch.com",), ("techcrunch",), False),
    (("wired.com",), ("wired",), False),
    (("cnbc.com",), ("cnbc",), False),
)
QSEC_COMPANIES = (
    ("Amazon", ("amazon","아마존","aws")), ("Anthropic", ("anthropic","앤트로픽","앤스로픽")),
    ("OpenAI", ("openai","오픈ai","오픈에이아이")), ("Oracle", ("oracle","오라클")),
    ("아톤", ("아톤","aton")), ("라온시큐어", ("라온시큐어","raonsecure")),
    ("아이씨티케이", ("아이씨티케이","ictk")), ("드림시큐리티", ("드림시큐리티","dreamsecurity")),
    ("케이스마텍", ("케이스마텍","ksmartech")), ("모빌위더스", ("모빌위더스",)),
    ("대영에스텍", ("대영에스텍",)), ("케이사인", ("케이사인","ksign")),
    ("엑스게이트", ("엑스게이트","axgate")), ("SK텔레콤", ("sk텔레콤","sk telecom")),
    ("SK브로드밴드", ("sk브로드밴드","sk broadband")), ("KT", ("kt","케이티")),
    ("삼성전자", ("삼성전자","samsung electronics")), ("코위버", ("코위버",)),
    ("한국첨단소재", ("한국첨단소재",)), ("케이씨에스", ("케이씨에스",)),
    ("우리로", ("우리로",)), ("큐에스아이", ("큐에스아이",)),
    ("Google", ("google","구글")), ("Microsoft", ("microsoft","마이크로소프트")),
    ("Cisco", ("cisco","시스코")), ("DigiCert", ("digicert","디지서트")),
    ("Palo Alto Networks", ("palo alto","팔로알토")), ("IBM", ("ibm",)),
    ("Cloudflare", ("cloudflare","클라우드플레어")), ("IonQ", ("ionq","아이온큐")),
    ("ID Quantique", ("id quantique","id퀀티크","id quantique")),
)
# Additional cryptanalysis, EU and Apple stages. Nothing here changes the
# existing incident watcher or turns a claimed research result into a breach.
QSEC_CRYPTO_INDEXES = (
    ("Anthropic","https://www.anthropic.com/research"),
    ("Anthropic","https://www.anthropic.com/news"),
    ("CIRG","https://cirg.org/"),
)
QSEC_EU_COUNTRIES = {
    "austria":"austria|österreich|오스트리아","belgium":"belgium|belgian|벨기에",
    "bulgaria":"bulgaria|bulgarian|불가리아","croatia":"croatia|croatian|크로아티아",
    "cyprus":"cyprus|cypriot|키프로스","czechia":"czechia|czech republic|체코",
    "denmark":"denmark|danish|덴마크","estonia":"estonia|estonian|에스토니아",
    "finland":"finland|finnish|핀란드","france":"france|french|프랑스",
    "germany":"germany|german|deutschland|독일","greece":"greece|greek|그리스",
    "hungary":"hungary|hungarian|헝가리","ireland":"ireland|irish|아일랜드",
    "italy":"italy|italian|이탈리아","latvia":"latvia|latvian|라트비아",
    "lithuania":"lithuania|lithuanian|리투아니아","luxembourg":"luxembourg|룩셈부르크",
    "malta":"malta|maltese|몰타","netherlands":"netherlands|dutch|네덜란드",
    "poland":"poland|polish|폴란드","portugal":"portugal|portuguese|포르투갈",
    "romania":"romania|romanian|루마니아","slovakia":"slovakia|slovak|슬로바키아",
    "slovenia":"slovenia|slovenian|슬로베니아","spain":"spain|spanish|스페인",
    "sweden":"sweden|swedish|스웨덴",
}
# Keep research publication, government advisory and industry pledge separate.
QSEC_PAPER_API = "https://api.github.com/repos/anthropics/formal-math/contents/lattices/papers"
QSEC_PAPER_URL = "https://github.com/anthropics/formal-math/tree/main/lattices/papers"
QSEC_PAPER_KEY = "qsec_crypto:anthropic_papers_bundle_20261130"
QSEC_PAPER_FILES = frozenset(("01-quasi-polynomial-quantum-algorithms.pdf",
    "02-search-svp-to-sis-and-lwe.pdf","03-converse-of-the-dual-attack.pdf","04-pke-from-gapsvp-classical.pdf"))
QSEC_JOINT_URL = "https://www.anthropic.com/news/joint-statement-post-quantum-cryptography"
QSEC_JOINT_KEY = "qsec_industry:joint_pqc_statement_20261202"
QSEC_CLOUDFLARE_KEY = "qsec_company_Cloudflare:traffic_pqc_20261201"
QSEC_CLOUDFLARE_URL = "https://blog.cloudflare.com/pq-is-still-safe/"
QSEC_WHITEHOUSE_JOINT_PDF = "https://www.whitehouse.gov/wp-content/uploads/2026/12/Encryption-Statement.pdf"
QSEC_NSA_ADVISORY_PDF = "https://media.defense.gov/2026/Dec/01/2004039413/-1/-1/0/CSA_Immediate_Actions_Push_Toward_PQC.PDF"
QSEC_OLD_WRONG_KEY = "qsec_crypto:anthropic_paper_392a6ee1f1e031aa"
QSEC_SIGNATORIES = ("amazon","anthropic","apple","cloudflare","google","microsoft","openai","oracle")

# Finance-sector PQC: concrete supervision, funding/implementation and
# independently reported cost estimates are distinct from the Dec 2 warning.
QSEC_BANK_COST_KEY = "qsec_finance_cost:bcg_acceleration_20261203"
QSEC_BANK_COST_FT = "https://www.ft.com/content/be0d5e23-34eb-475b-aa24-fe9092d4145b"
QSEC_BANK_COST_CN = "https://wallstreetcn.com/articles/3787330"
QSEC_BANK_COST_RSS = "https://dedicated.wallstreetcn.com/rss.xml"
QSEC_FINANCE_DOCS = (
    ("qsec_company_Cloudflare:target_2027_20261203","2026-12-03","Cloudflare",
     "https://blog.cloudflare.com/project-quantum-leap/",
     "Cloudflare advances full post-quantum migration target from 2029 to 2027",
     ("2029","2027","critical vendors","post-quantum","q1 2027","q2 2027"),
     "기업 목표: 2029→2027년 말, 2년 단축. 2026년 말 내부 인증기관 등 핵심 구성요소 지원, 2027년 1분기 MTC 인증서 발급 준비, 2분기 JWT·TLS·SSH 지원, 연말 전체 제품·인프라 전환 및 핵심 공급사 PQC 요구 목표. 기존 암호화 연결 73%와 인증 전환은 별개. 실제 완료·신규 수주 아님."),
    ("qsec_finance_uk:pra_contingency_20261201","2026-12-01","UK Parliament",
     "https://committees.parliament.uk/oralevidence/18424/html/",
     "UK PRA requests bank cryptography contingency plans in Treasury Committee evidence",
     ("1 december 2026","braddick","contingency plan","cryptography","systemic resilience council"),
     "12/1 의회 증언: PRA는 이미 은행과 암호 해독 대응을 협의 중이며 비상계획을 촉구. 2027년 스트레스테스트까지 대기하지 않겠다고 밝힘. 시스템 복원력 위원회 첫 회의 예정과 암호 관련 작업반 언급; 회의 개최·법적 신규 의무·예산 확정은 별도 확인."),
    ("qsec_finance_iberia:joint_initiative_20261203","2026-12-03","Banco de España",
     "https://www.bde.es/f/webbe/Secciones/Publicaciones/InformesBoletinesRevistas/InformesEstabilidadFinanciera/26/IEF_2026_2_Rec2.pdf",
     "Banco de España and Banco de Portugal launch joint financial-sector post-quantum migration initiative",
     ("banco de portugal","iniciativa conjunta","migración poscuántica","sandbox","otoño 2026"),
     "스페인·포르투갈 중앙은행 공동 대응 착수: 지식 공유, 공동 공급망·제3자 준비도 분석, 상호운용성·연속성 검증용 규제 실험환경 검토. 실험환경 운영 완료·계약·예산은 아직 미확인."),
    ("qsec_finance_ch:finma_supervision_20261202","2026-12-02","FINMA",
     "https://report.finma.ch/en/risk-monitor/2026/principal-risks/cyber-risk",
     "FINMA Risk Monitor 2026 intensifies quantum-safe encryption supervision",
     ("quantum-secure encryption","more intensively","ongoing supervision","july 2026"),
     "12/2 위험 보고서: 7월 지침 이후 양자안전 암호 전환 준비를 지속 감독에 더 집중 반영. 60개 금융사 조사·2027년 중반 로드맵 권고는 7월 기존 자료, 이번에 새 법률이 제정된 것은 아님."),
    ("qsec_uk:ncsc_urgent_advice_20261202","2026-12-02","NCSC",
     "https://www.ncsc.gov.uk/news/ncsc-advises-urgent-action-on-migration-to-post-quantum-cryptography",
     "NCSC advises urgent action on migration to post-quantum cryptography",
     ("richard horne","1st january 2031","tls","cloud provider","2 december 2026"),
     "12/2 추가 권고: 고가치 데이터·핵심 시스템은 기존 2031년 우선 목표 준수, TLS 권고 프로파일·클라우드 공급사 전환 계획 확인. 12/1 논문 평가와 별도 후속 권고, 새 시한 확정 아님."),
)
QSEC_FINANCE_KEYS = frozenset(row[0] for row in QSEC_FINANCE_DOCS)
QSEC_FINANCE_ACTORS = (
    ("ecb",("bankingsupervision.europa.eu","ecb.europa.eu")),
    ("eba",("eba.europa.eu",)),
    ("uk",("bankofengland.co.uk","fca.org.uk","parliament.uk")),
    ("ch",("finma.ch",)),
    ("iberia",("bde.es","bportugal.pt")),
    ("g7",("home.treasury.gov","fsb.org","bis.org")),
    ("hk",("hkma.gov.hk",)),
    ("sg",("mas.gov.sg",)),
    ("bank",("hsbc.com","jpmorganchase.com","citi.com","bankofamerica.com","lloydsbankinggroup.com","barclays.com","db.com","bnpparibas.com")),
)
def qsec_finance_stage(item: dict) -> tuple[str,str] | None:
    title=str(item.get("title") or "").lower()
    def parsed(url):
        try:
            u=urllib.parse.urlsplit(str(url or ""))
            return ((u.hostname or "").lower().removeprefix("www."),u.path.lower().rstrip("/"))
        except ValueError:
            return ("","")
    host,path=parsed(item.get("url"))
    publisher,_=parsed(item.get("publisher_url") or item.get("url"))
    for key,_,_,url,canonical_title,_,_ in QSEC_FINANCE_DOCS:
        if (host,path)==parsed(url) or (title==canonical_title.lower() and publisher==parsed(url)[0]):
            return tuple(key.split(":",1))
    # A republication of a specific program must not create a fresh stage.
    if publisher=="blog.cloudflare.com" and ("project quantum leap" in title or ("cloudflare" in title and "2027" in title and "fully post-quantum" in title)):
        return "qsec_company_Cloudflare","target_2027_20261203"
    if publisher=="ncsc.gov.uk" and "ncsc advises urgent action on migration to post-quantum cryptography" in title:
        return "qsec_uk","ncsc_urgent_advice_20261202"
    if (host,path) in (parsed(QSEC_BANK_COST_FT),parsed(QSEC_BANK_COST_CN)):
        return tuple(QSEC_BANK_COST_KEY.split(":",1))
    # Future concrete regulatory or bank implementation announcements.
    # Only authenticated institution domains; RSS stays a reported stage.
    date=str(item.get("published_at") or "")[:10]
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}",date) or date<"2026-12-04":
        return None
    if not any(t in title for t in ("post-quantum","quantum-safe","quantum resistant","quantum-resistant","cryptographic agility","cryptography migration","pqc","양자내성암호")):
        return None
    # A dated bank-issued target is a planning milestone, not a completed
    # migration. Require named bank domain and concrete target wording.
    bank_domains=next(domains for n,domains in QSEC_FINANCE_ACTORS if n=="bank")
    if any(publisher==d or publisher.endswith("."+d) for d in bank_domains) and any(t in title for t in ("target","deadline","readiness goal","목표")) and re.search(r"\b20\d{2}\b",title) and not any(t in title for t in ("rumor","could","may ","forecast","denies","not confirmed","추정")):
        sig=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",title).encode()).hexdigest()[:12]
        return "qsec_finance_bank","target_plan_"+date+"_"+sig
    if any(t in title for t in ("could","may ","expected","forecast","rumor","plans to","will ","considering","전망","예정","가능성","검토","warning","warns","urges")):
        return None
    actor=next((n for n,domains in QSEC_FINANCE_ACTORS if any(publisher==d or publisher.endswith("."+d) for d in domains)),None)
    if not actor:
        return None
    stages=(
        ("proposal",("proposed rule","consultation published","launches consultation")),
        ("final_rule",("final rule","binding requirement","final supervisory statement")),
        ("supervisory_action",("issues guidance","publishes guidance","issued supervisory","dear ceo letter","launches survey","survey results","stress test results")),
        ("funding",("budget approved","allocates","funding approved","investment approved")),
        ("procurement",("contract awarded","awards contract","signed contract","tender published","procurement award")),
        ("implementation",("migration completed","completes migration","pilot launched","launches pilot","pilot completed","deployed in production","certification granted")),
    )
    phase=next((n for n,terms in stages if any(t in title for t in terms)),None)
    if not phase:
        return None
    clean=re.sub(r"\s+-\s+[^-]{1,90}$","",title)
    sig=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",clean).encode()).hexdigest()[:12]
    return "qsec_finance_"+actor,phase+"_"+sig

def qsec_bank_cost_item(now: dt.datetime, tracked: dict, errors: list[str]) -> tuple[list[dict],str]:
    if QSEC_BANK_COST_KEY in tracked:
        return [],"previous_delivery_record"
    day=dt.datetime(2026,12,3,18,8,tzinfo=UTC)
    if not dt.timedelta(0)<=now-day<=dt.timedelta(hours=MAX_AGE_HOURS):
        return [],"outside_recovery_window"
    source="Financial Times"; url=QSEC_BANK_COST_FT
    try:
        body=strip_html(fetch_bytes(url,timeout=8).decode("utf-8","replace")).lower()
        if not ("boston consulting group" in body and re.search(r"(?:\$|usd\s*)25\s*(?:bn|billion)",body) and re.search(r"(?:\$|usd\s*)12\s*(?:bn|billion)",body)):
            raise ValueError("BCG cost estimates not established in FT body")
        health="ft_body_retrieved"
    except Exception:
        try:
            root=ET.fromstring(fetch_bytes(QSEC_BANK_COST_RSS,timeout=8))
            item=next((x for x in root.findall(".//item") if (x.findtext("link") or "").split("#")[0].split("?")[0]==QSEC_BANK_COST_CN),None)
            if item is None:
                raise ValueError("exact WallstreetCN article absent in RSS")
            body=strip_html(" ".join(item.itertext()))
            if not all(x in body for x in ("250亿美元","120亿美元","BCG","金融时报")):
                raise ValueError("exact BCG estimate missing in RSS article")
            source="华尔街见闻"; url=QSEC_BANK_COST_CN; health="same_article_rss_body_ft_direct_unconfirmed"
        except Exception as exc:
            errors.append(f"양자 암호분석 금융권 비용 추정 원문 조회 실패: {type(exc).__name__}: {exc}")
            return [],"source_access_limited"
    row={"kind":"news","query":"verified FT/BCG report or exact syndicated article body","source":source,"url":url,"publisher_url":url,
         "title":"BCG estimates global bank post-quantum overhaul cost 12bn orderly vs 25bn accelerated",
         "description":"FT 12/3 reports BCG scenario estimate, not approved budgets, bank commitments, contracts or annual cost. ECB letter reportedly being prepared, not confirmed sent.",
         "published_at":day.isoformat(),"qsec_finance_verified":True}
    return [row],health

def qsec_finance_items(now: dt.datetime, tracked: dict, errors: list[str]) -> tuple[list[dict],dict]:
    out=[]; health={}
    for key,day,source,url,title,markers,description in QSEC_FINANCE_DOCS:
        if key in tracked:
            health[key]="previous_delivery_record"
            continue
        published=dt.datetime.fromisoformat(day).replace(tzinfo=UTC)
        if not dt.timedelta(0)<=now-published<=dt.timedelta(hours=MAX_AGE_HOURS):
            health[key]="outside_recovery_window"
            continue
        try:
            data=fetch_bytes(url,timeout=10)
            clean=qsec_pdf_text(data) if url.lower().endswith(".pdf") else strip_html(data.decode("utf-8","replace")).lower()
            if not all(marker in clean for marker in markers):
                raise ValueError("expected document identity/body not established")
            row={"kind":"official","query":"verified financial-sector PQC/implementation document","source":source,
                 "url":url,"publisher_url":url,"title":title,"description":description,"published_at":published.isoformat(),"qsec_finance_verified":True}
            if qsec_finance_stage(row)!=tuple(key.split(":",1)) or qsec_source(row)!=(True,True):
                raise ValueError("official source identity not established")
            out.append(row); health[key]="document_retrieved"
        except Exception as exc:
            errors.append(f"양자 암호분석 금융권/기업 후속 자료 {key} 조회 실패: {type(exc).__name__}: {exc}")
            health[key]="source_access_limited"
    rows,status=qsec_bank_cost_item(now,tracked,errors)
    out.extend(rows); health[QSEC_BANK_COST_KEY]=status
    return out,health


QSEC_DEC_DOCS = (
    ("qsec_us:government_joint_20261202","2026-12-02","NSA",
     "https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4662453/joint-statement-from-oncd-nsa-and-cisa-on-recent-advances-in-cryptographic-and/",
     "Joint Statement from ONCD, NSA, and CISA on Recent Advances in Cryptographic and Cybersecurity Capabilities",
     ("immediate and widespread threat","cryptographic","expeditiously"),
     "12/2 three-agency statement: discoveries from multiple US SI firms; no immediate widespread threat; accelerate modernization. No identification of specific broken algorithms or new general legal mandate."),
    ("qsec_us:nsa_nss_advisory_20261202","2026-12-02","NSA",
     "https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4662430/nsa-advises-immediate-transition-to-post-quantum-cryptography-to-protect-nation/",
     "NSA Advises Immediate Transition to Post-Quantum Cryptography to Protect National Security Systems",
     ("national security systems","cnsa 2.0","firmware"),
     "12/2 NSA advisory specifically for NSS owners/operators/vendors: inventory, risk, triage, CNSA 2.0 validated acquisitions, firmware signatures, hardware roots of trust, equipment replacement and crypto agility."),
    (QSEC_JOINT_KEY,"2026-12-02","Anthropic",QSEC_JOINT_URL,
     "Eight technology companies joint statement on transition to post-quantum cryptography",
     QSEC_SIGNATORIES+("nist","accelerate","support"),
     "Amazon, Anthropic, Apple, Cloudflare, Google, Microsoft, OpenAI and Oracle support US guidance and migration assistance; voluntary statement, not a research paper, completed migration, contract or revenue."),
    ("qsec_uk:ncsc_assessment_20261201","2026-12-01","NCSC",
     "https://www.ncsc.gov.uk/news/ncsc-statement-on-recent-post-quantum-cryptography-research",
     "NCSC statement on recent post-quantum cryptography research",
     ("ml-kem","ml-dsa","2031"),
     "UK assessment: no practical threat to deployed ML-KEM/ML-DSA; existing 2031 high-priority timetable retained."),
    ("qsec_au:asd_assessment_20261202","2026-12-02","ASD",
     "https://www.cyber.gov.au/blog/ai-and-the-future-of-cryptography",
     "ASD AI and the future of cryptography",
     ("anthropic","post-quantum cryptography","cryptographic agility"),
     "Australia: continue and where possible accelerate migration; crypto agility; theoretical results not practical."),
    (QSEC_CLOUDFLARE_KEY,"2026-12-01","Cloudflare",QSEC_CLOUDFLARE_URL,
     "Cloudflare reports 73% of human traffic post-quantum encrypted",
     ("73% of human traffic to cloudflare","post-quantum encrypted","december 1, 2026"),
     "12/1 Cloudflare: 73% of human traffic to Cloudflare is PQ encrypted; migration began in 2019 and encryption enabled for websites/APIs in 2022. No new contract, revenue or practical break."),
)
def qsec_dec_stage(item: dict) -> tuple[str,str] | None:
    title=str(item.get("title") or "").lower()
    u=str(item.get("url") or "")
    try:
        parts=urllib.parse.urlsplit(u)
        path=parts.path.lower().rstrip("/")
        host=(parts.hostname or "").lower()
    except ValueError:
        return None
    # Known source path and canonical title retain the same key across
    # republication. Authentication is a separate gate in material().
    migration_stage=pqc_migration.stage(item)
    if migration_stage:
        return migration_stage
    finance_stage=qsec_finance_stage(item)
    if finance_stage:
        return finance_stage
    if item.get("qsec_paper_bundle_verified") and u==QSEC_PAPER_URL:
        return tuple(QSEC_PAPER_KEY.split(":",1))
    if path.endswith("/joint-statement-post-quantum-cryptography") or (
        "joint statement on transition to post-quantum cryptography" in title
        and ("anthropic" in title or str(item.get("source") or "").lower() in QSEC_SIGNATORIES
             or "eight technology companies" in title)):
        return tuple(QSEC_JOINT_KEY.split(":",1))
    if path=="/pq-is-still-safe" and host=="blog.cloudflare.com":
        return tuple(QSEC_CLOUDFLARE_KEY.split(":",1))
    if u==QSEC_WHITEHOUSE_JOINT_PDF or "/article/4662453/" in path or "joint statement from oncd, nsa, and cisa on recent advances in cryptographic" in title or (
        "joint-statement-on-recent-advances-in-cryptographic-and-cybersecurity-capabilities" in path
        and host.endswith("whitehouse.gov")):
        return "qsec_us","government_joint_20261202"
    if u==QSEC_NSA_ADVISORY_PDF or "/article/4662430/" in path or "nsa advises immediate transition to post-quantum cryptography to protect national security systems" in title:
        return "qsec_us","nsa_nss_advisory_20261202"
    if path.endswith("/ncsc-statement-on-recent-post-quantum-cryptography-research") or title=="ncsc statement on recent post-quantum cryptography research":
        return "qsec_uk","ncsc_assessment_20261201"
    if path.endswith("/ai-and-the-future-of-cryptography") and (host=="cyber.gov.au" or host.endswith(".cyber.gov.au")):
        return "qsec_au","asd_assessment_20261202"
    # Exact dated follow-up policy, not a prediction of implementation.
    date=str(item.get("published_at") or "")[:10]
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}",date) or date<"2026-12-02":
        return None
    if not any(t in title for t in ("post-quantum","pqc","cnsa 2.0","cryptographic bill of materials","cbom","양자내성암호")):
        return None
    if any(t in title for t in ("expected","could","may ","plans to","will issue","will publish","forecast","rumor","예정","전망","검토","가능성")):
        return None
    if not any(t in title for t in ("nsa","cisa","oncd","nist","omb","far council","federal acquisition","federal register","white house","백악관")):
        return None
    sig=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",title).encode()).hexdigest()[:12]
    if "proposed rule" in title or "제안규칙" in title:
        return "qsec_us","pqc_proposed_rule_"+sig
    if "final rule" in title or "최종규칙" in title:
        return "qsec_us","pqc_final_rule_"+sig
    if any(t in title for t in ("publishes guidance","issues guidance","releases advisory","publishes advisory","final guidance","guidance issued","지침 발표","권고 발표")):
        return "qsec_us","pqc_guidance_"+sig
    if "pilot" in title and any(t in title for t in ("launches","initiates","completed","completes")):
        return "qsec_us","pqc_pilot_"+("completed_" if "completed" in title or "completes" in title else "started_")+sig
    if any(t in title for t in ("contract awarded","awards contract","procurement award","낙찰","계약 체결")):
        return "qsec_us","pqc_procurement_"+sig
    return None

QSEC_WHITEHOUSE_JOINT_INDEX = "https://www.whitehouse.gov/briefings-statements/2026/12/joint-statement-on-recent-advances-in-cryptographic-and-cybersecurity-capabilities/"
def qsec_whitehouse_joint_metadata() -> bool:
    # The public White House publication page links to a PDF. Confirm the
    # document's existence only; this does not establish its body text.
    raw=fetch_bytes(QSEC_WHITEHOUSE_JOINT_INDEX,timeout=8).decode("utf-8","replace")
    clean=strip_html(raw).lower()
    return ("joint statement on recent advances in cryptographic and cybersecurity capabilities" in clean
            and "encryption-statement.pdf" in raw.lower())

def qsec_pdf_text(raw: bytes) -> str:
    """Bounded official PDF extraction; missing parser remains an explicit source gap."""
    import subprocess, sys
    if not raw.startswith(b"%PDF-") or len(raw)>2_000_000:
        raise ValueError("Official PDF unavailable or invalid")
    try:
        result=subprocess.run(["pdftotext","-","-"],input=raw,capture_output=True,timeout=8,check=True)
    except FileNotFoundError:
        code="import io,sys; from pypdf import PdfReader; r=PdfReader(io.BytesIO(sys.stdin.buffer.read())); assert len(r.pages)<=80; print(' '.join(p.extract_text() or '' for p in r.pages))"
        result=subprocess.run([sys.executable,"-c",code],input=raw,capture_output=True,timeout=12,check=True)
    return " ".join(result.stdout.decode("utf-8","replace").lower().split())

def qsec_whitehouse_joint_document() -> str:
    """Verify exact official PDF body, not index-only proof."""
    clean=qsec_pdf_text(fetch_bytes(QSEC_WHITEHOUSE_JOINT_PDF,timeout=8))
    markers=("december 2, 2026","joint statement on recent advances in cryptographic and cybersecurity capabilities","office of the national cyber director","national security agency","cybersecurity and infrastructure security agency","immediate and widespread threat","expeditiously")
    if not all(marker in clean for marker in markers):
        raise ValueError("White House joint statement identity/body not established")
    return clean


def qsec_dec_fetch(url: str, key: str) -> bytes:
    try:
        return fetch_bytes(url,timeout=8)
    except (TimeoutError, urllib.error.URLError):
        # Bounded second attempt only for the known transient Australian source.
        if key!="qsec_au:asd_assessment_20261202":
            raise
        return fetch_bytes(url,timeout=12)


def qsec_dec_items(now: dt.datetime, tracked: dict, errors: list[str]) -> tuple[list[dict],dict]:
    """Only inspect public document text and the four-paper file listing.
    Never download, execute or reproduce cryptanalysis code or proofs.
    """
    out=[]; health={}
    for key,day,source,url,title,markers,desc in QSEC_DEC_DOCS:
        if tracked.get(key,{}).get("document_verified_at"):
            health[key]="previous_verified_document_body"
            continue
        if tracked.get(key,{}).get("status")=="issuer_official":
            health[key]="previous_official_delivery_record"
            continue
        published=dt.datetime.fromisoformat(day).replace(tzinfo=UTC)
        if not dt.timedelta(0)<=now-published<=dt.timedelta(hours=MAX_AGE_HOURS):
            health[key]="outside_recovery_window"
            continue
        try:
            raw=qsec_dec_fetch(url,key).decode("utf-8","replace")
            clean=strip_html(raw).lower()
            if not all(marker in clean for marker in markers):
                raise ValueError("expected document text not established")
            if key==QSEC_JOINT_KEY and "post-quantum cryptography" not in clean:
                raise ValueError("joint statement text not established")
            row={"kind":"official","query":"verified official December PQC document",
                 "source":source,"url":url,"publisher_url":url,"title":title,
                 "description":desc,"published_at":published.isoformat(),"qsec_dec_verified":True}
            if qsec_dec_stage(row)!=tuple(key.split(":",1)) or qsec_source(row)!=(True,True):
                raise ValueError("document identity not established")
            out.append(row)
            health[key]="document_retrieved"
        except Exception as exc:
            health[key]="source_access_limited"
            errors.append(f"양자 암호분석 12월 공식문서 {key} 조회 실패: {type(exc).__name__}: {exc}")
            if key=="qsec_us:government_joint_20261202":
                try:
                    if qsec_whitehouse_joint_metadata():
                        health[key]="official_alternate_index_retrieved_full_text_unconfirmed"
                        qsec_whitehouse_joint_document()
                        row={"kind":"official","query":"verified White House alternate PDF body","source":"White House","url":QSEC_WHITEHOUSE_JOINT_PDF,"publisher_url":QSEC_WHITEHOUSE_JOINT_INDEX,"title":title,"description":desc,"published_at":published.isoformat(),"qsec_dec_verified":True}
                        if qsec_dec_stage(row)!=tuple(key.split(":",1)) or qsec_source(row)!=(True,True):
                            raise ValueError("Alternate document identity not established")
                        out.append(row)
                        health[key]="official_alternate_document_retrieved_primary_failed"
                        errors.pop()
                except Exception as alternate_exc:
                    errors.append(f"양자 암호분석 백악관 대체 게시목록 조회 실패: {type(alternate_exc).__name__}: {alternate_exc}")
            if key=="qsec_us:nsa_nss_advisory_20261202":
                if tracked.get(key,{}).get("related_document_verified_at"):
                    health[key]="official_related_advisory_previously_verified_press_release_unconfirmed"
                else:
                    try:
                        clean=qsec_pdf_text(fetch_bytes(QSEC_NSA_ADVISORY_PDF,timeout=8))
                        if not all(m in clean for m in ("immediate actions to push toward post-quantum","national security agency","cnsa 2.0","firmware","december 2026")):
                            raise ValueError("NSA related advisory identity/body not established")
                        row={"kind":"official","query":"NSA official related technical advisory PDF","source":"NSA","url":QSEC_NSA_ADVISORY_PDF,"publisher_url":QSEC_NSA_ADVISORY_PDF,"title":title,"description":desc,"published_at":published.isoformat(),"qsec_dec_verified":True,"qsec_related_document":True}
                        if qsec_dec_stage(row)!=tuple(key.split(":",1)) or qsec_source(row)!=(True,True):
                            raise ValueError("NSA related document identity not established")
                        out.append(row)
                        health[key]="official_related_advisory_retrieved_press_release_unconfirmed"
                    except Exception as alternate_exc:
                        errors.append(f"양자 암호분석 NSA 공식 기술권고 PDF 조회 실패: {type(alternate_exc).__name__}: {alternate_exc}")
    if tracked.get(QSEC_PAPER_KEY,{}).get("status")=="issuer_official":
        health[QSEC_PAPER_KEY]="previous_official_delivery_record"
    else:
        published=dt.datetime(2026,11,30,23,1,tzinfo=UTC)
        if dt.timedelta(0)<=now-published<=dt.timedelta(hours=MAX_AGE_HOURS):
            try:
                listing=json.loads(fetch_bytes(QSEC_PAPER_API,timeout=8))
                if not isinstance(listing,list):
                    raise ValueError("paper directory unavailable")
                names={x.get("name") for x in listing if isinstance(x,dict) and x.get("type")=="file"}
                if not QSEC_PAPER_FILES.issubset(names):
                    raise ValueError("four original paper files not established")
                out.append({"kind":"official","source":"Anthropic","query":"official repository publication metadata",
                            "url":QSEC_PAPER_URL,"publisher_url":QSEC_PAPER_URL,
                            "title":"Anthropic releases four lattice cryptography research papers (November 30)",
                            "description":"Four published files verified from the official repository listing; CIRG and UK NCSC assess no practical break of deployed standards. Metadata only; proofs not reproduced.",
                            "published_at":published.isoformat(),"qsec_paper_bundle_verified":True})
                health[QSEC_PAPER_KEY]="four_paper_files_verified"
            except Exception as exc:
                health[QSEC_PAPER_KEY]="source_access_limited"
                errors.append(f"양자 암호분석 논문 저장소 목록 조회 실패: {type(exc).__name__}: {exc}")
        else:
            health[QSEC_PAPER_KEY]="outside_recovery_window"
    return out,health

def qsec_dec_reconcile(tracked: dict) -> None:
    # Preserve the actual sent record and its timestamp. Never make it a paper
    # or a successful new corrected delivery before the normal send gate.
    prior=tracked.get(QSEC_OLD_WRONG_KEY)
    if isinstance(prior,dict) and str(prior.get("source_url","")).rstrip("/")==QSEC_JOINT_URL:
        prior.setdefault("classification_correction","2026-12-03: industry joint statement, not a research paper")
        prior.setdefault("corrected_semantic_key",QSEC_JOINT_KEY)

def qsec_dec_details(stage: tuple[str,str]) -> list[str]:
    key=":".join(stage)
    if stage[0].startswith(pqc_migration.PREFIX):
        return pqc_migration.details(key)
    if key==QSEC_BANK_COST_KEY:
        return ["• <b>비용 추정(BCG·FT 12/3 보도)</b>: 정상 전환 120억달러(15조8,040억원) → 가속 전환 250억달러(32조9,250억원), 추가 130억달러(17조1,210억원), 약 108% 증가. 12/4 KB 매매기준율 1,317원/달러로 이 사건 당시 환산. 글로벌 은행 전체 시나리오이며 연간 확정 지출·계약·수주 아님.", "• <b>준비도·감독</b>: EBA 2026년 가을 조사에서 로드맵 운영 8%, 승인 9%, 초안 33%, 구상 45%. ECB의 대형은행 진행상황 요청 서한은 FT 보도상 준비 단계; 실제 발송·신규 법적 시한·예산은 확인 필요. AI 비용절감 상쇄 가능성은 투자자 우려.", "• <b>매출 경로</b>: 암호자산 조사→인증서·키관리·하드웨어·소프트웨어 교체→실증·입찰·검수. 공급사별 계약·실제 집행과 은행 운영비·설비투자를 구분.", f'• <a href="{QSEC_BANK_COST_FT}">FT 원출처</a> · <a href="https://www.eba.europa.eu/publications-and-media/publications/risk-assessment-report-autumn-2026">EBA 공식 조사</a>']
    for doc_key,_,_,_,_,_,detail in QSEC_FINANCE_DOCS:
        if key==doc_key:
            return ["• <b>확인 내용</b>: "+detail, "• <b>다음 확인</b>: 실제 공문·예산 승인·발주·계약·인증·검수와 집행액. 일정·권고를 완료나 확정 수주로 취급하지 않음."]
    if stage[0].startswith("qsec_finance_"):
        return ["• <b>금융권 후속 단계</b>: 해당 기관의 신규 정책·실행 단계 확인; 원문·적용대상·법적 효력·실제 예산·계약을 별도 추적."]
    if key==QSEC_PAPER_KEY:
        return ["• <b>정정·연구 공개</b>: 11/16 외부 전문가에게 공유 → 미국 현지 11/30 이론 논문 4편 공개(한국 12/1). 공식 GitHub 파일 목록 확인. 12/2 기업 공동성명은 논문이 아님.",
                "• <b>영향</b>: 구조화 격자 장기 신뢰도 저하 가능성, 비구조화 격자 연구 3편. CIRG 11/30 평가: 현행 ML-KEM·ML-DSA 실전 해독 불가. RSA-2048 해독·실제 침해 확인 아님. 독립 검증·표준 변경 별도."]
    if key==QSEC_JOINT_KEY:
        return ["• <b>분류 정정</b>: 12/2 공동성명은 연구 논문이 아닌 정부 전환 권고 지지·이행 지원 선언.",
                "• <b>참여 8사</b>: 아마존·앤트로픽·애플·클라우드플레어·구글·마이크로소프트·오픈AI·오라클.",
                "• <b>다음 확인</b>: 8사별 실제 전환 일정·제품/클라우드 적용·인증·고객 계약·유료매출. 공동성명만으로 도입 완료·수주·신규 예산을 확정하지 않음."]
    if key=="qsec_us:government_joint_20261202":
        return ["• <b>정부 공동성명</b>: ONCD·NSA·CISA. 복수 AI기업이 암호 관련 발견을 책임 있게 공유. 즉각적·광범위한 위험은 아니라는 평가. 해당 발견 전부가 앤트로픽 논문인지는 미확인.",
                "• <b>대응</b>: AI 개발사·클라우드·반도체·통신·금융·에너지·의료·핵심 기반시설 보안 현대화 가속. 신규 보편적 의무법·확정 예산 아님.",
                f'• <a href="{QSEC_WHITEHOUSE_JOINT_INDEX}">백악관 공식 공동성명 게시 페이지</a>']
    if key=="qsec_us:nsa_nss_advisory_20261202":
        return ["• <b>대상</b>: 국가안보시스템(NSS) 소유·운영·공급업체, CNSA 2.0 우선. 암호자산 목록 → 위험 평가 → 우선순위 및 전환.",
                "• <b>구매·운영</b>: 펌웨어 서명·하드웨어 신뢰기점, 검증 제품 조달, 교체 어려운 장비, 처리능력·메모리·암호 민첩성, 공급사 준비도·보고 의무 확인.",
                "• <b>일정</b>: 6/22 EO 14412 기존 기준, 연방 고가치·고영향 시스템 키 설정 2030년 말·전자서명 2031년 말. 180일(12/19) NIST 시범 개시·모듈검증 개선·FAR 제안규칙 관문; 270일(2027/3/19) CBOM 지침·취약점 공개 관련 제안규칙 관문. 예정일≠실행 완료."]
    if key=="qsec_uk:ncsc_assessment_20261201":
        return ["• <b>영국 12/1 평가</b>: 현행 표준 실질 위협 없음. 기존 고위험 전환 목표 2031년 유지, 암호자산·공급업체 파악·암호 민첩성."]
    if key=="qsec_au:asd_assessment_20261202":
        return ["• <b>호주 12/2 평가</b>: PQC 전환 지속·고위험 분야 가능한 가속, 암호 민첩성 권고. 현행 표준 폐기·신규 강제법 아님."]
    if key==QSEC_CLOUDFLARE_KEY:
        return ["• <b>실제 적용률</b>: 12/1 공식 기술자료 기준 클라우드플레어로 유입되는 사람 트래픽의 73%가 양자내성암호로 암호화됨. 2019년 전환 시작, 2022년 웹사이트·API 지원. 전체 인터넷 트래픽·고객 수·계약·매출 비중 아님.", "• <b>다음 확인</b>: 실제 적용 비중 변화, 인증·조달·유료 계약·제품 확대. 현행 표준 실전 무력화 미확인."]
    if stage[0]=="qsec_us" and stage[1].startswith("pqc_"):
        return ["• <b>후속 이행</b>: EO 14412 관련 제안규칙·최종규칙·지침·실증·조달 중 해당 발표 단계. 적용 대상, 시행일, 예산·발주·검수·인증을 별도 확인."]
    return []


def qsec_ext_topic(item: dict) -> bool:
    t=str(item.get("title") or "").lower()
    u=str(item.get("url") or "").lower()
    crypto=any(x in t for x in ("cryptanalysis","cryptanalytic","cryptographic result","cryptographic weaknesses","rsa-2048","rsa-896","rsa 2048","rsa 896","암호 해독","암호해독","암호분석","cryptography incident review group","cirg"))
    apple=any(x in t for x in ("apple","macos","imessage","corecrypto","애플","아이메시지")) and any(x in t for x in ("pqc","양자","post-quantum","quantum-secure","ml-kem","ml-dsa","formal verification"))
    eu=any(x in t for x in ("sovereign tech equity fund","stef","주권 기술","주권기술","소버린 테크","2026/0365","com(2026) 965"))
    eu=eu or ("quantum act" in t and any(x in t for x in ("implementing act","delegated act","parliament","council","official journal","adopt","passed","enters into force","article 21","article 24")))
    plan=any(x in t for x in ("post-quantum","pqc","양자내성암호")) and any(x in t for x in ("national transition plan","national migration plan","national roadmap","국가 전환계획","국가 전환 계획","national pilot"))
    return bool(crypto or apple or eu or plan or item.get("qsec_direct_publication") or "idxno=680058" in u)

def qsec_ext_stage(item: dict) -> tuple[str,str] | None:
    t=str(item.get("title") or "").lower()
    d=str(item.get("description") or "").lower()
    both=t+" "+d
    u=str(item.get("url") or "").lower()
    path=urllib.parse.urlsplit(u).path.rstrip("/")
    date=str(item.get("published_at") or "")[:10]
    year=date[:4] if re.fullmatch(r"20\d{2}-\d{2}-\d{2}",date) else ""
    compact=re.sub(r"\s+","",t)
    sig=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",t).encode()).hexdigest()[:12]
    # Dated old research cannot be replayed as new even if indexed again.
    if "discovering-cryptographic-weaknesses" in path or ("hawk" in t and ("round-reduced aes" in both or "축소형 aes" in both)):
        return "qsec_crypto","hawk_aes_20260728"
    if ("rsa-896" in t or "rsa 896" in t) and any(x in both for x in ("claude","weis","클로드","앤트로픽","factored","소인수분해")):
        return "qsec_crypto","rsa896_20260919"
    if "formal-verification-corecrypto" in path or ("corecrypto" in t and "formal verification" in t and date and date<="2026-05-31"):
        return "qsec_apple","corecrypto_verification_202605"
    if "imessage-pq3" in path or ("imessage" in t and "pq3" in t and "2024" in both):
        return "qsec_apple","pq3_2024"
    if "quantum-secure-cryptography-apple-devices-secc7c82e533" in path or "idxno=680058" in u or ("맥 통신" in t and "아이메시지" in t):
        return "qsec_apple","macos26_network_2025"
    # Attributed lead only. No general rumor keyword becomes a new alert.
    if "techmeme.com/261130/p15" in u or ("anthropic" in t and any(x in both for x in ("kobeissi","kaepora","코베이시")) and any(x in both for x in ("obtained a copy","입수","not concern rsa","not rsa")) and date.startswith("2026-11")):
        return "qsec_crypto","anthropic_claim_20261130"
    if "idxno=209856" in u or ("rsa-2048" in t and ("국내 전문가" in t or "국가 양자보안 전략" in t)):
        return "qsec_crypto","kr_expert_recommendation_20261130"
    if ("cryptography incident review group" in t or re.search(r"\bcirg\b",t)) and any(x in t for x in ("form","launch","establish","구성","출범","결성")) and "statement" not in t:
        return "qsec_crypto","cirg_formed_20261129"
    # A retrieved primary document is a publication stage, NOT a cipher break.
    if item.get("qsec_direct_publication") and qsec_source(item)[1]:
        if str(item.get("source") or "").lower()=="cirg":
            return "qsec_crypto","cirg_statement_"+hashlib.sha256(path.encode()).hexdigest()[:16]
        if str(item.get("source") or "").lower()=="anthropic" and path.startswith("/research/"):
            return "qsec_crypto","anthropic_paper_"+hashlib.sha256(path.encode()).hexdigest()[:16]
    if any(x in t for x in ("rumor","rumour","unconfirmed","speculat","hearsay","소문","해독설","미확인","카더라","not confirmed","no evidence","no practical","does not concern","반박","부인","without evidence")):
        return None
    if any(x in compact for x in ("공개예정","발표예정","공개할","발표할","도입예정","확정예정","설립예정","계획중","검토중","체결예정","집행예정","통과예정","시행예정","공포예정")):
        return None
    if re.search(r"\b(?:may|could|expected to|plans to|aims to|will)\s+(?:break|publish|adopt|enter|establish|invest|deploy|release|launch|close)\b",t):
        return None
    if year and any(x in t for x in ("cryptanalysis","cryptanalytic","rsa-2048","암호분석","암호해독")) and any(x in t for x in ("independent replication","independent verification","reproduces","독립 재현","독립 검증","confirmed practical attack","실제 해독 확인","보안 권고","security advisory")):
        return "qsec_crypto",("verified_followup_" if qsec_source(item)[1] else "reported_followup_")+year+"_"+sig
    if any(x in t for x in ("sovereign tech equity fund","stef","주권 기술","주권기술","소버린 테크")):
        if any(x in t for x in ("first close","first closing","initial close","출자 약정 완료","1차 결성 완료")):
            return "qsec_eu","stef_first_close"
        if any(x in t for x in ("first investment","invests in","investment completed","첫 투자","지분투자 완료","집행 완료")):
            return "qsec_eu","stef_investment_"+sig
        if any(x in t for x in ("fund established","fund launched","formally establishes","기금 설립 완료","펀드 출범")) and not any(x in t for x in ("proposal","proposes","proposed","제안","초안")):
            return "qsec_eu","stef_established"
        if any(x in both for x in ("50 billion","€50","500억","proposal","proposes","제안","조성 목표","target","plans")):
            return "qsec_eu","stef_proposal_20261125"
        return None
    if any(x in t for x in ("quantum act","2026/0365","com(2026) 965","유럽 양자법")):
        if any(x in t for x in ("implementing act","delegated act","시행규칙","위임법령")):
            if any(x in t for x in ("draft","consultation","초안","예고")):
                return "qsec_eu","quantum_act_implementing_draft_"+sig
            if any(x in t for x in ("adopted","adopts","published","final","확정","공포")) and not any(x in t for x in ("proposal","proposed")):
                return "qsec_eu","quantum_act_implementing_"+sig
        if any(x in t for x in ("proposal","proposes","proposed","제안","초안")) or ("commission" in t and "adopt" in t):
            return "qsec_eu","quantum_act_proposal_20261125"
        if any(x in t for x in ("enters into force","발효됐다","발효 개시")) and qsec_source(item)[1]:
            return "qsec_eu","quantum_act_effective"
        if "parliament" in t and "council" in t and any(x in t for x in ("adopt","passed")):
            return "qsec_eu","quantum_act_adopted"
        if "parliament" in t and any(x in t for x in ("adopts","approves","passes","approved")):
            return "qsec_eu","quantum_act_parliament_reported"
        if "council" in t and any(x in t for x in ("adopts","approves","agrees","approved")):
            return "qsec_eu","quantum_act_council_reported"
        if "official journal" in t and "published" in t and qsec_source(item)[1]:
            return "qsec_eu","quantum_act_promulgated"
        return None
    if any(x in t for x in ("national transition plan","national migration plan","national roadmap","국가 전환계획","국가 전환 계획","national pilot")):
        countries=[key for key,names in QSEC_EU_COUNTRIES.items() if any((re.search(r"\b"+re.escape(n)+r"\b",t) if n.isascii() else n in t) for n in names.split("|"))]
        if len(countries)==1 and year:
            if any(x in t for x in ("publishes","published","adopts","adopted","approved","발표","확정")) and not any(x in t for x in ("draft","proposal","consultation","초안","예고")):
                return "qsec_eu_member_"+countries[0],"national_plan_published"
            if any(x in t for x in ("pilot launched","launches national pilot","pilot deployment begins","실증 개시","시범사업 착수")):
                return "qsec_eu_member_"+countries[0],"pilot_started"
        return None
    if any(x in t for x in ("apple","macos","imessage","corecrypto","애플","아이메시지")):
        version=re.search(r"\b(?:macos|ios|ipados|watchos|tvos)\s*(\d+)(?:\.\d+)?\b",t)
        if version and version.group(1)=="26" and not any(x in t for x in ("26.","security update","patch","추가 적용","새 기능","신규 기능")):
            return "qsec_apple","macos26_network_2025"
        if "pq3" in t and not any(x in t for x in ("new","update","updated","expands","patch","신규","추가","개선","보안 수정")):
            return "qsec_apple","pq3_2024"
        if year and (version or any(x in t for x in ("corecrypto","cryptokit","pq3","ml-kem","ml-dsa"))) and any(x in t for x in ("adds","introduces","released","expands","deployed","patch released","publishes verification","추가 지원","정식 출시","적용 확대","보안 패치","검증 결과 공개")):
            return "qsec_apple","platform_update_"+year+"_"+sig
    return None

def qsec_ext_recent_references(now: dt.datetime) -> list[dict]:
    # Dated sources obtained in the current investigation. Normal delivery gate.
    rows=(
        ("2026-11-29","CoinDesk","https://www.coindesk.com/tech/2026/11/29/top-cryptographers-form-review-group-as-rumors-swirl-over-ai-breakthroughs-in-encryption","Cryptography Incident Review Group formed: 21 researchers","Independent group; https://cirg.org/ lists a forthcoming statement, no cipher break demonstrated."),
        ("2026-11-30","Techmeme","https://www.techmeme.com/261130/p15","Nadim Kobeissi says he obtained a copy of Anthropic's unpublished cryptanalytic result","Third-party claim, expects release within 24 hours or this week; says not RSA, appears prompting Claude only, believes no current BTC/ETH impact. Paper not reviewed."),
        ("2026-11-30","데일리시큐","https://www.dailysecu.com/news/articleView.html?idxno=209856","RSA-2048 해독설에 국내 전문가들 국가 양자보안 전략 서둘러야","해독 증거 미확인; 이원태·김승주·곽진 전문가 의견, 암호자산 식별·예비 알고리즘·암호 민첩성·PQC/QKD·범정부 거버넌스 권고. 확정 정책 아님."),
        ("2026-11-25","European Commission","https://digital-strategy.ec.europa.eu/en/news/commission-proposes-quantum-act-and-new-sovereign-tech-equity-fund-strengthen-europes-industrial","European Commission proposes Sovereign Tech Equity Fund (STEF) with Quantum Act","Article 23 legal basis proposed; Nov 25 briefing target EUR 50 billion, not committed capital; Reuters independent report."),
    )
    out=[]
    for day,source,url,title,desc in rows:
        published=dt.datetime.fromisoformat(day).replace(tzinfo=UTC)
        if dt.timedelta(0)<=now-published<=dt.timedelta(hours=MAX_AGE_HOURS):
            out.append({"kind":"official" if source=="European Commission" else "news","query":"dated quantum research and STEF reference","source":source,"url":url,"publisher_url":url,"title":title,"description":desc,"published_at":published.isoformat()})
    return out

def qsec_direct_links(raw: str, base: str) -> list[tuple[str,str]]:
    out=[]
    domain=(urllib.parse.urlsplit(base).hostname or "").lower().removeprefix("www.")
    for m in re.finditer(r'<a\b[^>]*\bhref\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>',raw,re.I|re.S):
        url=urllib.parse.urljoin(base,html.unescape(m.group(1)))
        parts=urllib.parse.urlsplit(url)
        host=(parts.hostname or "").lower()
        if not (host==domain or host.endswith("."+domain)) or parts.scheme!="https":
            continue
        url=urllib.parse.urlunsplit(parts._replace(query="",fragment=""))
        if url.rstrip("/")!=base.rstrip("/"):
            out.append((url,strip_html(m.group(2))))
    return list(dict.fromkeys(out))

def qsec_direct_date(raw: str) -> dt.datetime | None:
    for pattern in (r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})',r'(?:article:published_time|datePublished)["\'][^>]{0,120}content=["\'](\d{4}-\d{2}-\d{2})',r'<time\b[^>]*datetime=["\'](\d{4}-\d{2}-\d{2})'):
        m=re.search(pattern,raw,re.I)
        if m:
            try: return dt.datetime.fromisoformat(m.group(1)).replace(tzinfo=UTC)
            except ValueError: pass
    clean=strip_html(raw)
    m=re.search(r"\bPublished\s+(?:on\s+)?([A-Za-z]{3,9}\s+\d{1,2},?\s+20\d{2})\b",clean,re.I)
    if m:
        for fmt in ("%b %d, %Y","%B %d, %Y","%b %d %Y","%B %d %Y"):
            try: return dt.datetime.strptime(m.group(1),fmt).replace(tzinfo=UTC)
            except ValueError: pass
    return None

def qsec_ext_direct_items(now: dt.datetime, errors: list[str]) -> tuple[list[dict],dict]:
    """Direct primary-source checks. Explicitly report access gaps."""
    items=[]; health={}; articles={}
    for source,index in QSEC_CRYPTO_INDEXES:
        key="cirg" if source=="CIRG" else "anthropic_"+index.rsplit("/",1)[-1]
        try:
            raw=fetch_bytes(index,timeout=8).decode("utf-8","replace")
            low=strip_html(raw).lower()
            links=qsec_direct_links(raw,index)
            if source=="CIRG":
                if "cryptography incident review group" not in low or "statement" not in low:
                    raise ValueError("expected official statement index not present")
                chosen=[(u,t) for u,t in links if "statement" in u.lower() or "statement" in t.lower()]
                if not chosen:
                    if "forthcoming statement" in low or "not been published yet" in low:
                        health[key]="statement_pending_observed"
                        continue
                    raise ValueError("statement link not resolved")
            else:
                index_links=[(u,t) for u,t in links if re.search(r"/(?:research|news)/",urllib.parse.urlsplit(u).path)]
                if "anthropic" not in low or not index_links:
                    raise ValueError("expected Anthropic publication index not present")
                chosen=[(u,t) for u,t in index_links if re.search(r"cryptanalys|cryptanalytic|cryptograph|rsa-2048|lattice",u+" "+t,re.I) and "discovering-cryptographic-weaknesses" not in u and "/joint-statement-post-quantum-cryptography" not in u]
            if len(chosen)>3:
                errors.append("양자 암호분석 "+key+" 관련 링크 일부 미조회(3개 한도)")
            for u,t in chosen[:3]:
                articles[u]=(source,t)
            health[key]="index_retrieved"
        except Exception as exc:
            health[key]="source_access_limited"
            errors.append(f"양자 암호분석 공식원천 {key} 조회 실패: {type(exc).__name__}: {exc}")
    for url,(source,link_title) in list(articles.items())[:8]:
        try:
            raw=fetch_bytes(url,timeout=8).decode("utf-8","replace")
            clean=strip_html(raw); low=clean.lower()
            if source=="CIRG" and any(x in low for x in ("this statement has not been published yet","statement is not yet published","statement forthcoming","forthcoming statement")) and len(clean)<4000:
                health["cirg"]="statement_pending_observed"
                continue
            h=re.search(r"<h1\b[^>]*>(.*?)</h1\s*>",raw,re.I|re.S) or re.search(r"<title\b[^>]*>(.*?)</title\s*>",raw,re.I|re.S)
            headline=strip_html(h.group(1)) if h else link_title
            if not headline or len(clean)<180:
                raise ValueError("publication content not established")
            pub=qsec_direct_date(raw)
            if source=="Anthropic":
                if not re.search(r"cryptanalys|cryptanalytic|cryptograph|lattice|rsa",headline+" "+url,re.I):
                    raise ValueError("research topic not established")
                if pub is None: raise ValueError("publication date not confirmed")
                title="Anthropic cryptanalysis research publication: "+headline
            else:
                if "cryptography incident review group" not in low and "cirg" not in low:
                    raise ValueError("CIRG statement source not established")
                title="CIRG cryptography statement: "+headline
                health["cirg"]="statement_published_observed"
            if pub and not dt.timedelta(0)<=now-pub<=dt.timedelta(hours=MAX_AGE_HOURS):
                continue
            items.append({"kind":"official","query":"official cryptography publication","source":source,"publisher_url":url,"url":url,"title":title,"description":"Primary page retrieved; affected algorithms and deployed impact require separate verification.","published_at":pub.isoformat() if pub else None,"observed_at":now.isoformat(),"qsec_direct_publication":True})
        except Exception as exc:
            errors.append(f"양자 암호분석 논문·성명 원문 확인 실패: {source} / {type(exc).__name__}: {exc}")
    if len(articles)>8: errors.append("양자 암호분석 원문 일부 미조회(8개 한도)")
    return items,health

def qsec_ext_checkpoint(now: dt.datetime, tracked: dict, health: dict, incomplete: bool, response_health: dict | None=None) -> dict:
    papers=[k for k in tracked if (k.startswith("qsec_crypto:anthropic_paper_") and k!=QSEC_OLD_WRONG_KEY) or k==QSEC_PAPER_KEY]
    return {"as_of_kst":now.astimezone(KST).isoformat(timespec="seconds"),
            "research_claim":{"date":"2026-11-30","status":"공식 논문 공개 확인; 현행 표준 실전 무력화 미확인" if QSEC_PAPER_KEY in papers else "연구 공개 여부·영향 범위 추가 확인","expected":"11/30 발언상 예상 일정; 실제 공개 기록과 구분",
                  "official_research_records":papers,
                  "cirg_statement_records":[k for k in tracked if k.startswith("qsec_crypto:cirg_statement_")]},
            "source_status":health,"coverage_limited":incomplete,
            "pqc_response":{"source_status":response_health or {},"records":[k for k,_,_,_,_,_,_ in QSEC_DEC_DOCS if k in tracked],"signatories":list(QSEC_SIGNATORIES),"eo_14412_date":"2026-06-22","far_proposal_nist_pilot_target":"2026-12-19","cbom_vdp_proposal_target":"2027-03-19","nist_pilot_completion_target":"2027-12-31","high_value_key_establishment_target":"2030-12-31","high_value_signature_target":"2031-12-31"},
            "eu":{"plan_pilot_target":"2026-12-31","high_risk_target":"2030-12-31","medium_risk_target":"2035-12-31",
                  "member_plan_records":[k for k in tracked if k.startswith("qsec_eu_member_") and k.endswith(":national_plan_published")],
                  "law_procedure":"COM(2026) 965 / 2026/0365(COD)","fund_target_eur":50000000000,"fund_target_not_committed":True}}


def qsec_topic(item: dict) -> bool:
    title = str(item.get("title") or "").lower()
    # Paraphrases of known PQC warnings must use the semantic policy gate.
    if any(t in title for t in ("post-quantum encryption","post quantum encryption","quantum-resistant encryption","quantum-safe encryption","양자내성 암호","양자내성암호","양자내성 암호화")):
        return True
    if ("p-256" in title or "secp256r1" in title) and any(t in title for t in ("encryption","certificate","trust","암호","인증서")):
        return True
    return (qsec_dec_stage(item) is not None or qsec_ext_topic(item) or any(t in title for t in ("양자내성암호","양자보안","양자암호","양자키분배","암호 키 관리","암호키 관리","암호 안전성 기준","양자기술산업법","post-quantum cryptograph","post quantum cryptograph","quantum-safe","quantum resistant cryptograph","quantum-resistant cryptograph","quantum key distribution","crypto-agility","cryptographic inventory","quantum act"))
            or bool(re.search(r"\b(?:pqc|qkd|nist ir 8547)\b",title)))

def qsec_source(item: dict) -> tuple[bool,bool]:
    """Return authenticated publisher; official direct URL only, not opaque RSS proxy."""
    migration_stage=pqc_migration.stage(item)
    if migration_stage:
        return pqc_migration.source(item,":".join(migration_stage))
    label = str(item.get("source") or "").strip().lower()
    if (label=="anthropic" and item.get("qsec_paper_bundle_verified") and item.get("url")==QSEC_PAPER_URL and item.get("publisher_url")==QSEC_PAPER_URL):
        return True,True
    def host(url):
        try:
            return (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()
        except ValueError:
            return ""
    direct = host(item.get("url"))
    publisher = host(item.get("publisher_url")) or direct
    for domains, aliases, issuer in QSEC_PUBLISHERS:
        domain_ok = lambda h: any(h == d or h.endswith("."+d) for d in domains)
        if domain_ok(publisher) and any(a in label for a in aliases) and (domain_ok(direct) or direct == "news.google.com"):
            # KISA RSS is official publication metadata, not an attachment read.
            return True, bool(issuer and domain_ok(direct))
    return False,False

def qsec_stage(item: dict) -> tuple[str,str] | None:
    if not qsec_topic(item):
        return None
    dec_stage=qsec_dec_stage(item)
    if dec_stage:
        return dec_stage
    if qsec_ext_topic(item):
        return qsec_ext_stage(item)
    title = str(item.get("title") or "").lower()
    detail = str(item.get("description") or "").lower()
    both = title+" "+detail
    compact = re.sub(r"\s+","",title)
    # Research cost estimates, share-price stories and generic forecasts are not events.
    if any(x in title for x in ("바클레이즈","barclays","특징주","상한가","급등","stock surge","market size","시장 전망","관련주")):
        return None
    if any(x in compact for x in ("완료예정","완료목표","완료계획","검수예정","시행예정","확정예정","공개예정","도입예정","계약예정","선정예정","완료할","검토중","완료여부","미완료","완료못","미선정","미체결")):
        return None
    if re.search(r"\b(?:plans to|aims to|could|may|expected to|proposes to)\s+(?:complete|deploy|sign|implement|award|certify)\b", title):
        return None
    year_match = re.search(r"\b(20\d{2})\s*년?\s*(?:양자내성암호|pqc|post.quantum)",title)
    date = str(item.get("published_at") or "")
    year = year_match.group(1) if year_match else date[:4]
    if not re.fullmatch(r"20\d{2}",year):
        return None
    # Financial regulator follow-up documents have distinct stages from
    # the Dec-20 press report of a planned meeting; do not imply completion.
    try:
        finhost=(urllib.parse.urlsplit(str(item.get("publisher_url") or item.get("url") or "")).hostname or "").lower().removeprefix("www.")
    except ValueError:
        finhost=""
    if finhost in ("fsc.go.kr","fss.or.kr","fsec.or.kr") and any(x in title for x in ("금융권","금융보안","금융위원회","금융감독원","금융보안원")):
        # A planned meeting/roadmap is not an actual coordination body or testbed.
        pending_terms=("예정","계획","추진","검토","논의","준비","목표","구축 방안","출범 방안")
        if re.fullmatch(r"20\d{2}-\d{2}-\d{2}",date[:10]) and not any(x in title for x in pending_terms):
            actual=""
            if ("협의체" in title or "워킹그룹" in title or "작업반" in title) and any(x in title for x in ("출범","구성 완료","운영 개시","첫 회의 개최")):
                actual="coordination_started"
            elif ("테스트베드" in title or "시험환경" in title) and any(x in title for x in ("구축 완료","개소","운영 개시","검수 완료","가동 개시")):
                actual="testbed_ready"
            elif any(x in title for x in ("디지털자산","가상자산","거래소","거래지원")) and any(x in title for x in ("자율규제 확정","모범사례 개정 완료","모범규준 확정","보안기준 시행")):
                actual="digital_asset_rules"
            if actual:
                return "qsec_kr",f"financial_{actual}_{date[:10]}"
        phase=""
        if any(x in title for x in ("최종 기준 확정","공동 기준 확정","가이드라인 확정","전환계획 확정")): phase="final_framework"
        elif any(x in title for x in ("시범사업 공모","입찰공고","입찰 공고","예산 확정","지원사업 공모")): phase="procurement_or_budget"
        elif any(x in title for x in ("회의 결과","간담회 결과","공동 대응 방안 발표","전환 로드맵 발표","전환 계획 발표","공동 대응 방안 공개")): phase="official_publication"
        if phase:
            signature=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",title).encode()).hexdigest()[:12]
            return "qsec_kr",f"financial_{phase}_{year}_{signature}"
    # Named government milestones, distinct from private deployment.
    kr = any(t in both for t in ("국정원","국가정보원","국가사이버안보센터","과기정통부","과학기술정보통신부","한국인터넷진흥원","kisa","나라장터","조달청","양자기술산업법","양자보안체계"))
    if ("양자기술산업법" in title and any(x in both for x in ("양자보안체계","18조의2","양자보안"))) or ("제18조의2" in compact and "양자" in title):
        if any(t in title for t in ("공포","시행")):
            stage = "effective" if "시행" in title else "promulgated"
            return "qsec_kr", f"law_{year}_{stage}"
    if "2031" in title and any(t in title for t in ("앞당","단축","목표","전환")) and kr:
        return "qsec_kr","target_2031"
    if kr and any(t in title for t in ("암호키 관리","암호 키 관리","암호키관리")) and any(t in title for t in ("공개","발간","배포","확정")):
        return "qsec_kr","key_management_draft" if "초안" in title else "key_management_published"
    if kr and any(t in title for t in ("암호 안전성 기준","암호 사용기준","양자내성암호 전환 가이드북","양자내성암호 전환 지침","양자내성암호 기술지침")):
        if "초안" in title or "제시" in title:
            return "qsec_kr","guidance_draft"
        if any(t in title for t in ("확정","최종","배포","발간")):
            if "암호 안전성 기준" in title and any(t in title for t in ("전환 가이드북","전환 지침")):
                return "qsec_kr","guidance_final"
            if "암호 안전성 기준" in title and not any(t in title for t in ("전환 가이드북","전환 지침")):
                return "qsec_kr","safety_standard_final"
            if "가이드북" in title or "전환 지침" in title or "기술지침" in title:
                return "qsec_kr","migration_guidance_final"
            return "qsec_kr","guidance_final"
    if any(t in title for t in ("시범전환","시범 전환","시범사업","시범 전환사업")):
        extra = {"telecom":("kreonet", "국가과학기술연구망"),"finance":("하나카드",),"traffic":("판교제로시티",),"defense":("스마트부대",),"space":("지상국","인공위성")}
        matches = [k for k,(field,lead,target) in QSEC_PILOTS.items() if lead in title or field in title or target.split("(")[0] in title or any(a in title for a in extra[k])]
        scope = matches[0]+"_" if len(matches)==1 else ""
        if any(t in title for t in ("연장","지연","일정 변경","기간 변경","중단","취소")):
            return "qsec_kr",f"pilot_{year}_{scope}delay"
        if any(t in title for t in ("검수 완료","검수완료","최종평가 통과","검수 통과")):
            return "qsec_kr",f"pilot_{year}_{scope}accepted"
        if any(t in title for t in ("완료","성과 발표","최종 결과","결과 발표","종료했다","종료 완료")) and not any(t in title for t in ("예정","목표","계획","검토","사업기간","완료 여부")):
            return "qsec_kr",f"pilot_{year}_{scope}completed"
        if any(t in title for t in ("최종 선정","선정","협약 체결","본격 착수","착수")) and not any(t in title for t in ("선정 계획","선정 절차","선정 기준","선정 평가","선정 예정","협약 예정","착수 예정")):
            return "qsec_kr",f"pilot_{year}_{scope}selected"
        if any(t in title for t in ("모집 공고","모집","공모","사업 공고")):
            return "qsec_kr",f"pilot_{year}_call"
        return None
    if kr and any(t in title for t in ("본사업","전환 지원","암호체계 전환","양자보안체계 구축","양자내성암호")):
        if any(t in title for t in ("낙찰","사업자 선정","계약 체결","수주")):
            stage="procurement_award"
        elif any(t in title for t in ("입찰공고","입찰 공고","사업 공고","예산 확정","예산 편성","지원사업 공모")):
            stage="procurement_tender"
        elif any(t in title for t in ("구축계획","이행계획","전환계획")) and any(t in title for t in ("수립","확정","시행","제출")):
            stage="implementation_plan"
        elif any(t in title for t in ("완료","검수","운영 개시")):
            stage="implementation_completed"
        else:
            stage=""
        if stage:
            # Unknown future project identity is kept distinct by exact normalized headline.
            signature=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",title).encode()).hexdigest()[:12]
            return "qsec_kr",f"{stage}_{year}_{signature}"
    if "quantum act" in title:
        if any(t in title for t in ("proposal","proposes","proposed","제안")):
            return "qsec_eu","quantum_act_proposal_20261125"
        if any(t in title for t in ("enters into force","adopted","passed","공포","시행")):
            return "qsec_eu","quantum_act_adopted" if "enters into force" not in title else "quantum_act_effective"
    if "8547" in both and "nist" in both and any(t in title for t in ("final","최종","transition to")):
        return "qsec_us","nist_8547_final"
    if ("bank of england" in both or "영란은행" in both) and any(t in both for t in ("financial stability report","금융안정보고서")) and ("november 2026" in both or date.startswith("2026-11")):
        return "qsec_uk","boe_fsr_quantum_20261126"
    if "roadmap" in title and "eu" in both and "2025" in both:
        return "qsec_eu","roadmap_2025"
    for family, aliases in (("qsec_google",("google","구글")),("qsec_microsoft",("microsoft","마이크로소프트"))):
        if any(t in title for t in aliases) and "2029" in title and any(t in title for t in ("target","deadline","timeline","goal","목표","앞당")):
            return family,"target_2029"
    # A named company's actual commercial milestones. Never a permanent one-key
    # per company: separate announcements have separate identities.
    names=[name for name, aliases in QSEC_COMPANIES if any((re.search(r"\b"+re.escape(a)+r"\b",title) if a.isascii() and len(a)<4 else a in title) for a in aliases)]
    if names:
        if any(t in compact for t in ("계약협의","공급협의","계약추진","계약검토","수주기대","수주전망","계약협상","공급추진")):
            return None
        if re.search(r"\b(?:plans|expects|aims|negotiating|talks|may|could)\b.{0,50}\b(?:contract|deployment|certification|launch)\b",title):
            return None
        actions=(
            ("contract",("공급계약","계약 체결","수주","signed contract","contract signed","awarded contract")),
            ("certification",("인증 획득","인증 취득","검증 통과","fips validation","certified","certification granted")),
            ("delivery",("납품 완료","검수 완료","운영 개시","구축 완료","deployed in production","migration completed")),
            ("revenue",("매출 인식","수주잔고","실적 공개","revenue disclosed","recognized revenue")),
            ("pilot",("고객 검증","기술 검증","실증 착수","실증 완료","pilot deployment","completed pilot")),
            ("launch",("상용 출시","정식 출시","상용화 완료","양산 개시","generally available","commercial launch")),
            ("cooperation",("업무협약","공동개발","협약 체결","joint development","partnership signed")),
        )
        for stage, terms in actions:
            if any(t in title for t in terms):
                actor=sorted(set(names))[0]
                signature=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",title).encode()).hexdigest()[:12]
                return "qsec_company_"+actor,f"{stage}_{year}_{signature}"
    return None

def qsec_recent_references(now: dt.datetime) -> list[dict]:
    # Primary releases already independently identified in the current research.
    # Ordinary 168-hour lookback and delivery gate apply; not pre-acknowledged.
    rows = [
        ("2026-11-25","European Commission","https://digital-strategy.ec.europa.eu/en/library/proposal-quantum-act","EU proposal for a Quantum Act: post-quantum cryptography procurement","Proposal only; certain public procurement procedures six months after future entry into force, scope through implementing acts."),
        ("2026-11-26","Bank of England","https://www.bankofengland.co.uk/financial-stability-report/2026/november-2026","Bank of England November 2026 Financial Stability Report: quantum-resistant cryptography","Risk assessment, not new binding law; UK guidance 2028 inventory and planning, 2031 high-priority, 2035 other systems."),
    ]
    out=[]
    for day,source,url,title,desc in rows:
        published=dt.datetime.fromisoformat(day).replace(tzinfo=UTC)
        if dt.timedelta(0)<=now-published<=dt.timedelta(hours=MAX_AGE_HOURS):
            out.append({"kind":"official","query":"verified dated quantum policy reference","source":source,"publisher_url":url,"url":url,"title":title,"description":desc,"published_at":published.isoformat()})
    return out

def qsec_kisa_items(now: dt.datetime, errors: list[str]) -> tuple[list[dict],int]:
    """Official KISA RSS, independent of Google indexing. Failed feeds stay gaps."""
    out=[]; succeeded=0
    for feed in QSEC_KISA_FEEDS:
        try:
            root=ET.fromstring(fetch_bytes(feed,timeout=8))
            if root.tag.lower().split("}")[-1] != "rss" or root.find("channel") is None:
                raise ValueError("not a valid RSS channel")
            for row in root.findall(".//item"):
                title=strip_html(row.findtext("title") or "")
                desc=strip_html(row.findtext("description") or "")
                url=(row.findtext("link") or "").strip()
                candidate={"kind":"official","query":"KISA direct RSS","source":"한국인터넷진흥원","publisher_url":feed,"url":urllib.parse.urljoin(feed,url),"title":title,"description":desc}
                if not qsec_topic(candidate):
                    continue
                if not url:
                    errors.append("양자보안 KISA RSS: 관련 항목의 게시 링크 누락")
                    continue
                published=parse_pubdate(row.findtext("pubDate"))
                if not published:
                    raw_date=next((child.text.strip() for child in row if child.tag.split("}")[-1] in ("pubDate","date","issued") and child.text and child.text.strip()),"")
                    try:
                        parsed=dt.datetime.fromisoformat(raw_date.replace("Z","+00:00"))
                        published=(parsed if parsed.tzinfo else parsed.replace(tzinfo=KST)).astimezone(UTC)
                    except ValueError:
                        published=None
                if not published:
                    errors.append("양자보안 KISA RSS: 날짜 없는 관련 항목; 게시일 확인 필요: "+title[:100])
                    continue
                if not dt.timedelta(0)<=now-published<=dt.timedelta(hours=MAX_AGE_HOURS):
                    continue
                candidate["published_at"]=published.isoformat()
                if not qsec_source(candidate)[0]:
                    errors.append("양자보안 KISA RSS: 공식 게시 링크 검증 실패")
                    continue
                out.append(candidate)
            succeeded+=1
        except Exception as exc:
            errors.append(f"양자보안 KISA RSS 실패: {feed.rsplit('/',1)[-1]} / {type(exc).__name__}: {exc}")
    return out,succeeded

def qsec_timeline(now: dt.datetime, tracked: dict, incomplete: bool) -> dict:
    # Dates are planning references, never artificial completion triggers.
    today=now.astimezone(KST).date()
    def status(due, keys):
        hits=[tracked[k] for k in keys if k in tracked]
        if hits:
            return "공식 게시 기록·세부 결과 확인" if any(v.get("status")=="issuer_official" for v in hits) else "보도 확인·공식 결과 추가 검증"
        if incomplete:
            return "조회 제한·발표 여부 미확인"
        return "기한 경과·완료 여부 미확인" if today>dt.date.fromisoformat(due) else "예정·확인 전"
    sectors={}
    for sector,(field,lead,target) in QSEC_PILOTS.items():
        prefix=f"qsec_kr:pilot_2026_{sector}_"
        sectors[sector]={"field":field,"lead":lead,"target":target,"deadline":"2026-12-15","status":status("2026-12-15",[prefix+"accepted",prefix+"completed"]),"delay_reported":prefix+"delay" in tracked}
    return {
        "as_of_kst":today.isoformat(),"funding":"45억원(5개 과제별 최대 9억원)",
        "original_timeline":{"law_promulgated":"2026-05-19","target_accelerated":"2026-11-16","law_effective":"2026-11-20","critical_systems_target":"2031 (prior 2035)"},
        "pilot_projects":sectors,
        "pilot_program_result":status("2026-12-15",["qsec_kr:pilot_2026_accepted","qsec_kr:pilot_2026_completed"]),
        "key_management":{"target":"2026년 말","status":status("2026-12-31",["qsec_kr:key_management_published"])},
        "safety_standard":{"target":"2027년 상반기","status":status("2027-06-30",["qsec_kr:safety_standard_final","qsec_kr:guidance_final"])},
        "migration_guidance":{"target":"2027년 상반기","status":status("2027-06-30",["qsec_kr:migration_guidance_final","qsec_kr:guidance_final"])},
    }

def qsec_label(stage: tuple[str,str]) -> str:
    if stage[0].startswith(pqc_migration.PREFIX):
        return pqc_migration.label(":".join(stage))
    k=stage[1]
    labels={QSEC_PAPER_KEY:"11월 30일 이론 논문 4편 공개 확인",QSEC_JOINT_KEY:"8개 기업 공동성명·전환 지원(연구 논문 분류 정정)","qsec_us:government_joint_20261202":"미국 3개 정부기관 공동성명","qsec_us:nsa_nss_advisory_20261202":"NSA 국가안보시스템 전환 가속 권고","qsec_uk:ncsc_assessment_20261201":"영국 NCSC 공식 평가·기존 목표 유지","qsec_au:asd_assessment_20261202":"호주 ASD 공식 평가·전환 가속 권고"}
    if ":".join(stage)==QSEC_BANK_COST_KEY: return "민간 비용 시나리오 추정·확정 지출 아님"
    if ":".join(stage) in QSEC_FINANCE_KEYS: return "기업 전환 목표·금융 감독·공식 이행 단계(세부 참조)"
    if ":".join(stage)==QSEC_CLOUDFLARE_KEY: return "기업 공식 적용률 공개·실제 전환 지표"
    if ":".join(stage) in labels: return labels[":".join(stage)]
    if stage[0]=="qsec_crypto":
        if k=="anthropic_claim_20261130": return "선행경보·미공개 연구 사본 입수 주장(실제 해독 미확인)"
        if k=="cirg_formed_20261129": return "독립 암호학 사고 검토 그룹 구성 보도"
        if k=="kr_expert_recommendation_20261130": return "국내 전문가 대응 권고(정부 확정 정책 아님)"
        if k.startswith("anthropic_paper_"): return "공식 연구 원문 공개 확인(실제 영향 별도)"
        if k.startswith("cirg_statement_"): return "CIRG 공식 성명 게시 확인"
        return "암호분석 후속 검증·권고(실제 피해 별도)"
    if stage[0]=="qsec_apple": return "애플 양자안전 암호 적용·검증 단계"
    if k.startswith("stef_"): return "STEF 목표·설립·출자·실제 투자 단계"
    if stage[0].startswith("qsec_eu_member_"): return "EU 회원국 전환계획·시범사업 발표"
    if k=="quantum_act_proposal_20261125":
        return "EU 양자법안 제안(법률·조달의무 시행 아님)"
    if k=="boe_fsr_quantum_20261126":
        return "영란은행 금융안정 위험평가(신규 의무 규정 아님)"
    for term,label in (("key_management","암호키 관리 지침"),("guidance_final","지침 확정"),("standard_final","암호 안전성 기준 확정"),("accepted","검수·최종평가"),("completed","완료 또는 결과 발표"),("delay","공식 일정 변경 보도"),("selected","선정·협약·착수"),("call","사업 공모"),("procurement_award","낙찰·계약"),("procurement_tender","예산·입찰"),("contract","공급계약"),("certification","검증·인증"),("delivery","납품·운영"),("revenue","실적"),("pilot","실증"),("launch","상용 출시"),("cooperation","협약·공동개발"),("target","목표 일정"),("law","법률 단계")):
        if term in k:
            return label
    return "새 정책·사업 단계"


NEWS_QUERIES.extend(QSEC_QUERIES)


# AI defensive demand and operational supply-chain impact, not another incident watcher.
CYBER_MARKET_CATEGORY = "AI 사이버방어 수요·취약점·공급망 운영 변화"
CYBER_MARKET_URL = "https://newsletter.semianalysis.com/p/cybersecurity-monday-the-covid-moment"
CYBER_MARKET_KEY = "cyber_market:semianalysis_20261130"
CYBER_MARKET_QUERIES = (
    '"SemiAnalysis" ("cybersecurity" OR "cyber defense") (revenue OR ARR OR contract)',
    '("Anthropic" OR "OpenAI" OR "Google") ("cyber defense" OR "AI security patching") ("paid contract" OR "signed contract" OR "revenue disclosed" OR "paying customers")',
    '("Fireworks AI" OR "neocloud" OR "inference provider") (security OR breach) (customer migration OR independent audit OR remediation completed OR contract terminated)',
    '("security patch" OR "AI security") ("service outage" OR "rollback" OR "patch deployment failure") (confirmed OR investigation OR audit)',
)
NEWS_QUERIES.extend(CYBER_MARKET_QUERIES)
# Frontier-lab security investment and compute gates: actual milestones, not raw incidents.
NEWS_QUERIES.extend((
    '("Anthropic" OR "Dario Amodei") (security OR cybersecurity) (pretraining OR "security budget" OR "security staff" OR "training delay" OR "security milestones")',
    '(Anthropic OR OpenAI OR Google OR "frontier AI") ("AI research compute" OR "AI R&D compute" OR "computing power") ("security standards" OR "security milestones") (bill OR legislation OR regulation)',
    '(앤트로픽 OR 아모데이 OR AI연구소) (보안 OR 사이버보안) (사전학습 OR 학습재개 OR 보안투자 OR 인력재배치 OR 컴퓨팅 OR 입법)',
))
# Targeted additional discovery. Direct-body recovery below remains separate
# from RSS headline evidence and does not relax the existing source gates.
NEWS_QUERIES.extend((
    '("JPMorgan" OR "bank" OR "HSBC" OR "Citi") ("post-quantum encryption" OR "post-quantum cryptography" OR PQC) (deadline OR target OR readiness OR procurement OR vendor)',
    '("금융위원회" OR "금융감독원" OR "금융보안원" OR "은행") (양자내성암호 OR 양자보안 OR PQC) (간담회 OR 공동 OR 전환 OR 기준 OR 예산 OR 계약)',
    '(PQC OR "post-quantum cryptography") ("networking equipment" OR "hardware root of trust" OR DRAM OR "NOR Flash" OR HSM) (migration OR specification OR procurement OR rollout)',
    '("CrowdStrike" OR "Microsoft Security Response Center" OR MSRC) ("AI-assisted intrusions" OR ARTEX OR "vulnerability discovery" OR "vulnerability reports")',
    '("사이버 공격" OR "정보유출" OR "AI 해킹") (피해액 OR 매출감소 OR 취약점 OR 복구 OR 보험 OR 신규계약)',
))
CYBER_MARKET_REFERENCES = {
    "cyber_market:bridgewater_20261113": {"source_url":"https://www.bridgewater.com/research-and-insights/current-efforts-arent-enough-to-slow-the-ai-cyber-virus","status":"historical_reference_not_delivery: Nov 13 research; estimated cyber vulnerabilities chart is 60-day annualized, not annual confirmed attacks; separate time-to-exploitation estimate about one month to 11 days; no proof GLM release alone caused growth"},
    "cyber_market:fireworks_october_disclosure": {"source_url":"https://fireworks.ai/security-bulletins","status":"historical_reference_not_delivery: Nov 17 bulletin confirms two earlier incidents and revised data impact; contained/remediated per vendor"},
    "cyber_market:cursor_nov13_migration": {"source_url":"https://prod.cursor.com/blog/security-incident-update","status":"historical_reference_not_delivery: Nov 13; inference moved off Fireworks; up to 5000 potential recipients"},
    "cyber_market:notion_nov12_disconnection": {"source_url":"https://www.notion.com/security/advisories/security-incident-involving-a-third-party-ai-vendor","status":"historical_reference_not_delivery: Nov 12; under 1% workspaces; connection cut Nov 3"},
    "cyber_market:uber_nov13_notice": {"source_url":"https://www.reuters.com/business/uber-says-us-drivers-license-data-stolen-data-breach-2026-11-13/","status":"historical_reference_not_delivery: provider-linked notice; nationwide 150000 estimate not independently totaled"},
    "cyber_market:anthropic_cvp_oct06": {"source_url":"https://www.anthropic.com/news/cyber-verification-program","status":"historical_reference_not_delivery: at least 129000 verified partner findings Apr-Jul, 5500 own Apr-Oct; >33000 high/critical; partial survey, not public CVEs or patches"},
}
CYBER_MARKET_SOURCES = (
    (("semianalysis.com",),("semianalysis","semianalysis newsletter"),False),
    (("bridgewater.com",),("bridgewater","bridgewater associates"),False),
    (("anthropic.com",),("anthropic",),True),
    (("openai.com",),("openai",),True),
    (("google.com","blog.google"),("google","the keyword"),True),
    (("fireworks.ai",),("fireworks ai","fireworks"),True),
    (("cursor.com",),("cursor",),True),
    (("notion.com",),("notion",),True),
    (("uber.com",),("uber",),True),
    (("nist.gov",),("nist","national vulnerability database"),True),
    (("reuters.com",),("reuters",),False),
    (("bloomberg.com",),("bloomberg",),False),
    (("theinformation.com",),("the information",),False),
    (("ft.com",),("financial times",),False),
    (("techcrunch.com",),("techcrunch",),False),
    (("securityweek.com",),("securityweek",),False),
    (("etnews.com",),("전자신문",),False),
    (("yna.co.kr",),("연합뉴스","yonhap"),False),
)
def cyber_market_source(item: dict) -> tuple[bool,bool]:
    label=str(item.get("source") or "").strip().lower()
    try:
        direct=(urllib.parse.urlsplit(str(item.get("url") or "")).hostname or "").lower()
        pub=(urllib.parse.urlsplit(str(item.get("publisher_url") or item.get("url") or "")).hostname or "").lower()
    except ValueError:
        return False,False
    for domains,aliases,issuer in CYBER_MARKET_SOURCES:
        def match(h):
            return any(h==d or h.endswith("."+d) for d in domains)
        if match(pub) and label in aliases and (match(direct) or direct=="news.google.com"):
            return True,bool(issuer and match(direct))
    return False,False

def cyber_market_stage(item: dict) -> tuple[str,str] | None:
    t=str(item.get("title") or "").lower()
    u=str(item.get("url") or "").lower()
    date=str(item.get("published_at") or "")[:10]
    if "current-efforts-arent-enough-to-slow-the-ai-cyber-virus" in u or ("current efforts aren" in t and "slow the ai cyber virus" in t):
        return "cyber_market","bridgewater_20261113"
    if "cybersecurity-monday-the-covid-moment" in u or "cybersecurity monday: the covid moment is here" in t:
        return "cyber_market","semianalysis_20261130"
    period=str(item.get("nvd_month") or "")
    if item.get("kind")=="nvd_monthly" and re.fullmatch(r"20\d{2}-\d{2}",period) and period>="2026-11":
        return "cyber_market","nvd_month_"+period
    if "cursor.com/blog/security-incident-update" in u and (not date or date<="2026-11-13"):
        return "cyber_market","cursor_nov13_migration"
    if "notion.com/security/advisories/security-incident-involving-a-third-party-ai-vendor" in u and (not date or date<="2026-11-12"):
        return "cyber_market","notion_nov12_disconnection"
    if "fireworks" in t and "october 2026 security incident" in t and date<="2026-11-17":
        return "cyber_market","fireworks_october_disclosure"
    if "uber-says-us-drivers-license-data-stolen-data-breach-2026-11-13" in u:
        return "cyber_market","uber_nov13_notice"
    if "anthropic.com/news/cyber-verification-program" in u and date<="2026-11-18":
        return "cyber_market","anthropic_cvp_oct06"
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}",date) or date<"2026-12-01":
        return None
    if any(x in t for x in ("rumor","rumour","could","may ","might","plans to","expected","forecast","estimate","outlook","negotiat","no evidence","not confirmed","not signed","denies","소문","전망","추정","예정","협의","검토")):
        return None
    sig=hashlib.sha256(re.sub(r"[^a-z0-9가-힣]","",t).encode()).hexdigest()[:12]
    # Later, concrete changes only. Dec 30 CEO statement has its own direct
    # evidence recovery key; do not replay it as a second headline event.
    if date>="2027-01-01" and any(x in t for x in ("security","cybersecurity","보안")):
        if ("anthropic" in t or "amodei" in t or "앤트로픽" in t or "아모데이" in t) and not any(x in t for x in ("previously","last november","last december","기존 발언","재조명","재보도","하지 않","not resume","no resumption")):
            for name,terms in (
                ("training_resumed",("resumes pretraining","restarts pretraining","resumes frontier training","사전학습 재개","사전학습을 재개")),
                ("training_delayed",("extends pretraining pause","extends training delay","delays pretraining again","사전학습 추가 연기","학습 추가 연기")),
                ("security_budget",("discloses security budget","publishes security budget","보안 예산 공개","보안 투자액 공개")),
                ("security_staff",("discloses security staffing","publishes security headcount","보안 인력 규모 공개","보안 인력 재배치 완료")),
            ):
                if any(x in t for x in terms):
                    return "cyber_market","frontier_anthropic_"+name+"_"+date
        if any(x in t for x in ("ai research","ai r&d","frontier ai","ai 연구","인공지능")) and any(x in t for x in ("compute","computing power","컴퓨팅","연산 자원")) and any(x in t for x in ("security standards","security milestones","보안 기준","보안 목표")):
            for name,terms in (
                ("bill_introduced",("introduce bill","introduces bill","bill introduced","법안 발의")),
                ("bill_passed",("congress passes","bill passes congress","의회 통과")),
                ("bill_effective",("signed into law","law takes effect","법률 발효")),
            ):
                if any(x in t for x in terms):return "cyber_market","frontier_compute_"+name+"_"+date
    # Existing OpenAI-specific milestones remain under the existing classifier.
    if ("anthropic" in t or "google" in t) and any(x in t for x in ("cyber defense","cybersecurity","security patch","cyber defence")):
        for name,terms in (
            ("contract",("paid contract signed","signs paid","signed cybersecurity contract","awarded cybersecurity contract","signs cyber defense deal")),
            ("revenue",("cybersecurity revenue disclosed","discloses cyber defense revenue","cyber defense arr disclosed")),
            ("customers",("paying cybersecurity customers disclosed","discloses paid cyber customers")),
        ):
            if any(x in t for x in terms):
                return "cyber_market",name+"_"+date+"_"+sig
    if any(x in t for x in ("fireworks ai","fireworks","neocloud","neo-cloud","inference provider")):
        if any(x in t for x in ("completed independent security audit","independent audit results","publishes independent security audit")):
            return "cyber_market","audit_"+date+"_"+sig
        if any(x in t for x in ("moves inference off","terminates contract","cuts ties","switches inference provider")):
            return "cyber_market","migration_"+date+"_"+sig
        if any(x in t for x in ("restores service","completed remediation","resumes service","reopens service")):
            return "cyber_market","remediation_"+date+"_"+sig
    if any(x in t for x in ("security patch","security update","cyber patch")) and any(x in t for x in ("caused outage","outage caused by","confirmed patch failure","patch rollback completed","security patch forced shutdown")):
        return "cyber_market","patch_operational_risk_"+date+"_"+sig
    return None

def cyber_market_reference(now: dt.datetime) -> list[dict]:
    published=dt.datetime(2026,11,30,tzinfo=UTC)
    if not dt.timedelta(0)<=now-published<=dt.timedelta(hours=MAX_AGE_HOURS):
        return []
    return [{"kind":"news","source":"SemiAnalysis","url":CYBER_MARKET_URL,
             "publisher_url":"https://newsletter.semianalysis.com/","title":"Cybersecurity Monday: The COVID Moment Is Here",
             "description":"Nov 30 external research estimate: 2027 cyber defense revenue >USD50bn, unnamed eight/nine-figure deals cited to IR teams; Jan-Oct CVE 4x and CVSS 9+ 2.6x, not independently reproduced. Historical Fireworks downstream exposure and remediation risks.",
             "published_at":published.isoformat()}]

NVD_CVE_API = "https://services.nvd.nist.gov/rest/json/cves/2.0"
def nvd_month_url(period: str, extra: dict | None=None) -> str:
    start=dt.date.fromisoformat(period+"-01")
    end=(start.replace(day=28)+dt.timedelta(days=4)).replace(day=1)-dt.timedelta(days=1)
    params={"pubStartDate":start.isoformat()+"T00:00:00.000Z","pubEndDate":end.isoformat()+"T23:59:59.999Z","resultsPerPage":1,**(extra or {})}
    return NVD_CVE_API+"?"+urllib.parse.urlencode(params)+"&noRejected"

def nvd_month_count(period: str, *, getter=fetch_bytes, pause=time.sleep) -> dict:
    values={}
    filters=(("total",{}),("critical_v3",{"cvssV3Severity":"CRITICAL"}),("critical_v4",{"cvssV4Severity":"CRITICAL"}))
    for i,(label,extra) in enumerate(filters):
        if i: pause(6.2)
        payload=json.loads(getter(nvd_month_url(period,extra),timeout=12))
        count=payload.get("totalResults")
        if type(count) is not int or count<0 or not isinstance(payload.get("vulnerabilities"),list) or (count>0 and not payload["vulnerabilities"]):
            raise ValueError("invalid NVD count response")
        values[label]=count
    if max(values["critical_v3"],values["critical_v4"])>values["total"]:
        raise ValueError("NVD severity exceeds total")
    return {"period":period,"period_basis":"NVD publication UTC; rejected excluded; overlapping CVSS v3 and v4 counts NOT additive",**values}

def nvd_monthly_collect(now: dt.datetime, prior: dict, errors: list[str]) -> tuple[dict,list[dict]]:
    state=dict(prior or {})
    months=dict(state.get("months") or {})
    attempts=dict(state.get("attempts") or {})
    last=(now.astimezone(UTC).date().replace(day=1)-dt.timedelta(days=1)).strftime("%Y-%m")
    targets=list(dict.fromkeys(["2026-01","2026-10",last]))
    missing=[p for p in targets if p<=last and p not in months]
    eligible=[]
    for p in missing:
        try: cooling=dt.timedelta(0)<=now-dt.datetime.fromisoformat(attempts[p])<dt.timedelta(hours=6)
        except (KeyError,TypeError,ValueError): cooling=False
        if not cooling:
            eligible.append(p)
    status="cached_closed_months"
    if eligible:
        period=eligible[0]
        attempts[period]=now.isoformat()
        try:
            row=nvd_month_count(period)
            row["observed_at"]=now.isoformat()
            months[period]=row
            status="closed_month_retrieved"
        except Exception as exc:
            status="source_access_limited"
            errors.append(f"NVD 월간 {period} 조회 실패: {type(exc).__name__}: {exc}")
    elif missing:
        status="retry_deferred_source_access_unconfirmed"
        errors.append("NVD 월간 조회 실패 재시도 대기: "+",".join(missing)+"; 집계 미확인")
    state.update({"months":months,"attempts":attempts,"latest_closed_month_utc":last,"status":status,
                  "missing_months":[p for p in targets if p<=last and p not in months]})
    rows=[]
    if last>="2026-11" and last in months:
        m=months[last]
        try: observed=dt.datetime.fromisoformat(m["observed_at"])
        except (ValueError,KeyError,TypeError): return state,[]
        if dt.timedelta(0)<=now-observed<=dt.timedelta(hours=MAX_AGE_HOURS):
            rows.append({"kind":"nvd_monthly","nvd_month":last,"source":"NIST","publisher_url":"https://nvd.nist.gov/","url":nvd_month_url(last),"title":f"{last} NVD 월간 공개 취약점 집계","description":"Closed UTC month; noRejected; separate overlapping CVSS v3/v4 critical counts; not attacks or patches.","published_at":observed.isoformat()})
    return state,rows

# Aggregate evidence only; preserve the existing monthly alert schedule/gate.
CISA_KEV_URLS=(
    "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json",
    "https://raw.githubusercontent.com/cisagov/kev-data/develop/known_exploited_vulnerabilities.json",
)
def rolling_window(now):
    end=now.astimezone(UTC).date()-dt.timedelta(days=1)
    return end-dt.timedelta(days=59),end

def nvd_rolling60_count(now,getter=None):
    getter=getter or fetch_bytes
    start,end=rolling_window(now)
    url=NVD_CVE_API+"?"+urllib.parse.urlencode({"pubStartDate":start.isoformat()+"T00:00:00.000Z","pubEndDate":end.isoformat()+"T23:59:59.999Z","resultsPerPage":1})+"&noRejected"
    data=json.loads(getter(url,timeout=12))
    count=data.get("totalResults")
    rows=data.get("vulnerabilities")
    if type(count) is not int or count<0 or not isinstance(rows,list) or (count and not rows) or (count==0 and rows):
        raise ValueError("invalid rolling NVD count response")
    return {"window_start":start.isoformat(),"window_end":end.isoformat(),"days":60,"count":count,
            "annualized_rate":round(count*365/60),"basis":"NVD CVE publication UTC, rejected excluded; not incident or patch count","source_url":url}

def kev_rolling60_count(now,getter=None):
    getter=getter or fetch_bytes
    start,end=rolling_window(now)
    failures=[]
    for url in CISA_KEV_URLS:
        try:
            data=json.loads(getter(url,timeout=12))
            rows=data.get("vulnerabilities")
            if not isinstance(rows,list) or not rows or type(data.get("count")) is not int or data["count"]!=len(rows):
                raise ValueError("invalid KEV catalog count")
            if not data.get("catalogVersion") or not data.get("dateReleased"):
                raise ValueError("KEV release identity missing")
            dates={}
            for row in rows:
                ident=str(row["cveID"])
                if not re.fullmatch(r"CVE-\d{4}-\d{4,}",ident) or ident in dates:
                    raise ValueError("invalid or duplicate KEV ID")
                dates[ident]=dt.date.fromisoformat(row["dateAdded"])
            if max(dates.values())>now.astimezone(UTC).date():
                raise ValueError("future KEV catalog date")
            released=dt.datetime.fromisoformat(str(data["dateReleased"]).replace("Z","+00:00"))
            if released.tzinfo is None:raise ValueError("KEV release timezone missing")
            if released>now+dt.timedelta(hours=1) or now-released>dt.timedelta(days=7):
                raise ValueError("KEV release date stale or invalid")
            return {"window_start":start.isoformat(),"window_end":end.isoformat(),"days":60,
                    "count":sum(start<=d<=end for d in dates.values()),"catalog_total":len(dates),
                    "catalog_version":str(data["catalogVersion"]),"catalog_released_at":released.isoformat(),
                    "basis":"CISA KEV dateAdded; catalog additions with known exploitation, not exploit date or attack count","source_url":url}
        except Exception as exc:
            failures.append(type(exc).__name__+": "+str(exc)[:160])
    raise ValueError("KEV primary and official mirror unavailable: "+"; ".join(failures))

def cyber_rolling_collect(now,prior,errors,*,nvd=None,kev=None):
    state=dict(prior or {})
    end=rolling_window(now)[1].isoformat()
    for name,collector in (("nvd",nvd or nvd_rolling60_count),("kev",kev or kev_rolling60_count)):
        old=dict(state.get(name) or {})
        latest=dict(old.get("latest") or {})
        if latest.get("window_end")==end:
            old["status"]="cached_current_window"
            state[name]=old
            continue
        try:
            cooling=dt.timedelta(0)<=now-dt.datetime.fromisoformat(old["attempted_at"])<dt.timedelta(hours=6)
        except (KeyError,ValueError,TypeError):
            cooling=False
        if cooling and old.get("status") not in {"retrieved","cached_current_window"}:
            old["status"]="retry_deferred_source_access_unconfirmed"
            errors.append("사이버 60일 "+name+" 조회 제한 재시도 대기; 최신값 미확인")
            state[name]=old
            continue
        old["attempted_at"]=now.isoformat()
        try:
            row=collector(now)
            if row.get("window_end")!=end or type(row.get("count")) is not int or row["count"]<0:
                raise ValueError("rolling window/count mismatch")
            row["observed_at"]=now.isoformat()
            history=dict(old.get("history") or {})
            history[end]=row
            old.update({"latest":row,"history":dict(sorted(history.items())[-90:]),"status":"retrieved"})
        except Exception as exc:
            old["status"]="source_access_limited"
            errors.append(f"사이버 60일 {name} 조회 실패: {type(exc).__name__}: {exc}")
        state[name]=old
    return state

def rolling_report_lines(rolling):
    lines=[]
    for name,label in (("nvd","NVD 공개 CVE"),("kev","CISA KEV 신규 등재")):
        entry=(rolling or {}).get(name) or {}
        row=entry.get("latest") or {}
        if row:
            stale=entry.get("status") not in {"retrieved","cached_current_window"}
            s=f"• <b>{label}</b>: {row['window_start']}~{row['window_end']} 60일 {row['count']:,}건"
            if name=="nvd":s+=f", 연환산 {row['annualized_rate']:,}건(365/60 적용)"
            s+=" · 최신 창 조회 제한, 이전값" if stale else ""
            s+=". 실제 공격·패치 완료 건수 아님."
            lines.append(s)
        elif entry:
            lines.append(f"• <b>{label}</b>: 최신 60일 집계 미확인.")
    return lines


def cyber_market_details(stage: tuple[str,str], monthly: dict | None) -> list[str]:
    k=stage[1]
    months=(monthly or {}).get("months",{})
    if k.startswith("frontier_"):
        return ["• 확인 단계: 보안 강화에 따른 학습 일정·인력/예산 공개 또는 컴퓨팅 관련 법안의 구체적 절차 변화 보도. 원문 본문·발효 여부 별도 확인.",
                "• 기존 12/30 앤트로픽 CEO의 정책 지지와 실제 집행·학습 재개·법안 발의/통과/발효를 분리. 추가 GPU 구매·공급 계약·매출 확정 아님."]
    if k=="semianalysis_20261130":
        lines=[
            "• <b>외부 전망</b>: 2027년 프런티어 AI 사이버방어 매출 500억달러 이상(약 66.24조원, 11/30 1,324.8원/달러). 확정 매출·ARR 아님.",
            "• <b>계약</b>: IR팀 인용 8~9자리 달러 계약 여러 건(고객·금액·기간 미공개). 보조금·무료 사용권·유료 계약·인식 매출·ARR 구분.",
            "• <b>취약점</b>: 보고서상 1월→10월 공개 CVE 4배, CVSS 9점 이상 2.6배. 동일 정의 NVD 재계산 전; 4/15 심각도 평가 우선순위 변경 주의.",
            "• <b>공급망</b>: Fireworks 11/17 기존 두 침해 정정, Cursor 최대 5천 잠재 수신·추론 이전, Notion 작업공간 1% 미만·연결 중단, Uber 약 15만명은 외부 보도 추정. 새로운 11/30 침해 아님.",
            "• <b>병목</b>: 발견→검증→공개→패치 시험→승인→배포→검수, 장애·되돌리기·서비스 연속성·독립감사·고객 이탈과 실제 유료 매출 추적.",
        ]
        a,b=months.get("2026-01"),months.get("2026-10")
        if a and b and a["total"]>0:
            lines.append(f"• <b>NVD 자체 집계</b>: 1월 {a['total']:,}건→10월 {b['total']:,}건 ({b['total']/a['total']:.2f}배); v3 긴급 {a['critical_v3']:,}→{b['critical_v3']:,}, v4 긴급 {a['critical_v4']:,}→{b['critical_v4']:,}. 심각도 버전 중복 합산 금지.")
        return lines
    if k.startswith("nvd_month_"):
        m=months.get(k.removeprefix("nvd_month_"),{})
        if m:
            lines=[f"• <b>NVD 공개월(UTC)</b>: {m['period']} 총 {m['total']:,}건, CVSS v3 긴급 {m['critical_v3']:,}건, v4 긴급 {m['critical_v4']:,}건(중복 가능, 합산 금지).", "• <b>기준</b>: 거절 기록 제외·조회 시점 스냅샷. 미평가 및 소급 수정 가능. 실제 공격·패치 완료와 별개."]
            prev=(dt.date.fromisoformat(m["period"]+"-01")-dt.timedelta(days=1)).strftime("%Y-%m")
            old=months.get(prev)
            if old and old.get("total",0)>0:
                lines.append(f"• <b>전월 비교</b>: {prev} {old['total']:,}건 → {m['total']:,}건 ({(m['total']/old['total']-1)*100:+.1f}%).")
            return lines+rolling_report_lines((monthly or {}).get("rolling60"))
    return ["• <b>현재 단계</b>: 개별 계약·유료고객·실적 또는 공급망 운영 변화. 발행사 자료·계약 금액·적용 범위·매출 인식·감사 결과 및 장애 원인 확인; 과거 침해 재보도와 구분."]


def tracked_policy_event_stage(item: dict) -> tuple[str, str] | None:
    """Classify a new *reported* milestone from the headline, never from a
    speculative paragraph about what could happen. No issuer/legislative
    confirmation is inferred from a syndicated RSS publisher label.
    """
    title = str(item.get("title") or "").lower()
    context = f"{item.get('title','')} {item.get('description','')}".lower()

    if kr_finance_security_topic(item):
        return kr_finance_security_stage(item)
    market_stage = cyber_market_stage(item)
    if market_stage:
        return market_stage
    if qsec_topic(item):
        return qsec_stage(item)
    bank_stage = bank_agent_policy_stage(item)
    if bank_stage:
        return bank_stage
    meta_stage = meta_safety_stage(item)
    if meta_stage:
        return meta_stage
    openai_growth_stage = openai_cyber_growth_stage(item)
    if openai_growth_stage:
        return openai_growth_stage
    finance_stage = korean_finance_cyber_stage(item)
    if finance_stage:
        return finance_stage
    fed_stage = fed_bank_security_stage(item)
    if fed_stage:
        return fed_stage
    aws_stage = aws_security_stage(item)
    if aws_stage:
        return aws_stage
    business = php_business_event_stage(item)
    if business:
        return business
    commercial_stage = k_security_business_stage(item)
    if commercial_stage:
        return commercial_stage

    # The known October 22/23 notices are historical baselines, not fresh
    # regulations or a second emergency broadcast.
    if is_php_korea_policy(item):
        if any(x in title for x in ("사이버위기 경보 해제", "사이버위기경보 해제", "경보 해제", "warning lifted")):
            return ("php_korea_response", "warning_lifted_reported")
        if any(x in title for x in ("사이버위기 경보 하향", "경보 하향", "warning lowered")):
            return ("php_korea_response", "warning_lowered_reported")
        if any(x in title for x in ("'심각'", "‘심각’", " 심각 단계", "경보 심각", "critical alert")) and any(x in title for x in ("상향", "발령", "raised", "declared")):
            return ("php_korea_response", "critical_elevated_reported")
        if any(x in title for x in ("'경계'", "‘경계’", " 경계 단계", "경보 경계", "alert level warning")) and any(x in title for x in ("상향", "발령", "raised", "declared")):
            return ("php_korea_response", "warning_elevated_reported")
        if any(x in title for x in ("'주의'", "‘주의’", " 주의 단계", "경보 주의", "alert raised to caution")) and any(x in title for x in ("상향", "발령", "raised")):
            return ("php_korea_response", "caution_elevated_20261022")
        if any(x in title for x in ("의무 점검", "점검 의무화", "패치 의무화", "mandatory patch", "mandatory inspection")) and any(x in title for x in ("시행", "확정", "명령", "의무화", "ordered", "enacted")):
            return ("php_korea_response", "mandatory_remediation_reported")
        if "종합대책" in title and any(x in title for x in ("확정", "발표", "공표", "시행")) and not any(x in title for x in ("예정", "검토", "마련할", "계획", "추진")):
            return ("php_korea_response", "comprehensive_plan_released_reported")
        if any(x in title for x in ("추가 예산 확정", "보안 예산 편성", "긴급 지원금 확정")):
            return ("php_korea_response", "funding_announced_reported")
        if "종합대책" in title and any(x in title for x in ("마련할", "마련 필요", "검토", "준비", "계획", "추진")):
            return ("php_korea_response", "comprehensive_plan_proposed_20261023")
        return None

    # Original Oct-21 collaboration is not a finished Sentry deployment.
    if (
        "crowdstrike" in context and "nvidia" in context
        and any(x in context for x in ("falcon guardian", "openshell", "sentry", "bluefield-4"))
    ):
        if any(x in title for x in (
            "terminates falcon guardian integration", "ends openshell partnership",
            "cancels sentry integration", "partnership terminated", "협력 종료", "연동 중단",
        )):
            return ("crowdstrike_nvidia_guardian", "integration_ended_reported")
        if any(x in title for x in (
            "signs paid", "paid enterprise deployment", "paid customer contract",
            "wins enterprise contract", "commercial contract signed",
            "유료 고객 계약 체결", "상용 보안 계약 수주",
        )) and not any(x in title for x in ("may ", "could ", "plans to", "expected to")):
            return ("crowdstrike_nvidia_guardian", "paid_customer_reported")
        if any(x in title for x in (
            "sentry integration completed", "sentry integration now live",
            "deploys falcon guardian on bluefield", "hardware enforcement now available",
            "in-silicon enforcement generally available", "sentry 연동 완료",
        )) and not any(x in title for x in ("will ", "plans", "expected", "may ", "could ")):
            return ("crowdstrike_nvidia_guardian", "sentry_live_reported")
        if any(x in title for x in (
            "openshell integration now available", "falcon guardian generally available",
            "falcon guardian openshell ga", "openshell integration goes live",
            "falcon guardian openshell production release", "openshell 상용 통합 완료",
        )) and not any(x in title for x in ("will ", "plans", "expected", "may ", "could ")):
            return ("crowdstrike_nvidia_guardian", "openshell_available_reported")
        return ("crowdstrike_nvidia_guardian", "integration_announced")

    # Separate existing civil subpoenas from a later formal complaint,
    # consent order or closure. News attribution is never an FTC ruling.
    if (
        re.search(r"\bftc\b", context)
        and ("openai" in title or "anthropic" in title)
        and any(x in context for x in ("ai", "model", "agent", "consumer", "safety"))
    ):
        subject = (
            "both" if "openai" in title and "anthropic" in title
            else "openai" if "openai" in title else "anthropic"
        )
        event = f"ftc_ai_safety_{subject}"
        if any(x in title for x in (
            "probe closed", "investigation closed", "drops investigation",
            "closes investigation", "dismisses complaint", "investigation ends",
        )):
            return event, "investigation_closed_reported"
        if any(x in title for x in (
            "consent order", "consent decree", "settles", "settlement",
            "agrees to pay fine", "agrees to pay penalty",
        )):
            return event, "settlement_reported"
        if any(x in title for x in (
            "ftc sues", "ftc files complaint", "ftc charges",
            "ftc formally charges", "ftc brings lawsuit",
        )):
            return event, "formal_complaint_reported"
        if any(x in title for x in (
            "subpoena", "civil investigative demand",
        )):
            if any(x in title for x in (
                "could subpoena", "may subpoena", "might subpoena",
                "urges subpoena", "urges ftc to subpoena",
            )):
                return None
            return event, "subpoenas_reported"
        return None

    if re.search(r"\bcohere\b", context) and re.search(r"\baisle\b", context):
        # Do not misclassify an LOI, a proposed purchase, or a CNBC interview
        # as a definitive deal or a real-world security incident.
        if any(x in title for x in (
            "deal terminated", "acquisition terminated", "calls off acquisition",
            "ends acquisition", "abandons acquisition", "deal collapses",
            "인수 철회", "인수 무산",
        )):
            return ("cohere_aisle", "terminated_reported")
        if any(x in title for x in (
            "completes acquisition", "completed acquisition", "acquisition completed",
            "acquisition closed", "closes acquisition", "deal closed",
            "transaction completed", "인수 완료", "인수 종결",
        )) and not any(x in title for x in ("expected to", "could", "may ", "plans to")):
            return ("cohere_aisle", "closed_reported")
        if any(x in title for x in (
            "regulatory clearance", "antitrust clearance",
            "regulators approve acquisition", "regulatory approval granted",
            "인수 승인",
        )):
            return ("cohere_aisle", "regulatory_approval_reported")
        if any(x in title for x in (
            "signs definitive agreement", "signed definitive agreement",
            "definitive acquisition agreement", "agrees to acquire aisle",
            "agreed to acquire aisle", "reaches deal to buy aisle",
            "인수 본계약 체결",
        )) and not any(x in title for x in ("could", "may ", "expected", "plans", "talks")):
            return ("cohere_aisle", "definitive_agreement_reported")
        if any(x in title for x in (
            "launches commercial aisle service", "commercially launches aisle",
            "cohere cyber launches aisle", "cohere launches aisle security",
            "aisle paid security contract", "cohere cyber signs paying customer",
            "유료 보안 서비스 출시", "상용 서비스 출시",
        )) and not any(x in title for x in ("plans to", "could", "may ", "expects to")):
            return ("cohere_aisle", "commercial_service_reported")
        if any(x in context for x in (
            "letter of intent", "signed an loi", "signs loi", "signed loi",
            "intent to acquire aisle", "proposed acquisition", "plans to acquire aisle",
            "to buy aisle", "to acquire aisle", "aisle acquisition", "acquisition of aisle",
            "cohere aisle acquisition", "aisle 인수", "인수 의향서",
        )):
            return ("cohere_aisle", "letter_of_intent_announced")
        return None

    if "softbank" in context and "allied universal" in context:
        if not any(x in context for x in (
            "acquisition", "acquire", "takeover", "merger", "buy", "bid",
            "deal", "인수", "robot deployment", "security robot deployment",
        )):
            return None
        if any(x in title for x in (
            "talks collapse", "talks collapsed", "talks end", "talks ended",
            "calls off", "walks away", "abandoned acquisition",
            "acquisition terminated", "deal terminated", "인수 협상 결렬",
        )):
            return ("softbank_allied", "talks_ended_reported")
        if any(x in title for x in (
            "completes acquisition", "completed acquisition",
            "closes acquisition", "closed acquisition",
            "acquisition completed", "acquisition closed", "deal closes",
            "인수 완료", "인수 종결",
        )):
            return ("softbank_allied", "closed_reported")
        if any(x in title for x in (
            "regulatory", "antitrust", "ftc ", "justice department",
        )) and any(x in title for x in (
            "approval", "clearance", "approved", "cleared", "clears",
        )):
            return ("softbank_allied", "regulatory_clearance_reported")
        if any(x in title for x in (
            "signs definitive", "signed definitive", "definitive agreement",
            "agrees to buy", "agreed to buy", "agrees to acquire",
            "agreed to acquire", "signed acquisition agreement",
            "signs deal to buy", "signs deal to acquire",
            "reaches deal to buy", "reaches agreement to buy",
            "인수 본계약", "인수 계약 체결",
        )) and not any(x in title for x in (
            "could sign", "may sign", "expected to sign", "talks to sign",
        )):
            return ("softbank_allied", "signed_reported")
        if any(x in title for x in (
            "begins deploying security robots", "deploys security robots",
            "launches robot security service", "begins robot patrols",
            "로봇 보안서비스 상용화",
        )) and any(x in context for x in ("customer", "security", "deployment", "contract", "고객", "배치")):
            return ("softbank_allied", "operational_deployment_reported")
        if any(x in title for x in (
            "exclusive talks", "exclusive negotiations", "advanced talks",
            "advanced negotiations", "enters exclusive", "독점 협상", "협상 진전",
        )):
            return ("softbank_allied", "advanced_talks_reported")
        if any(x in context for x in (
            "acquisition", "acquire", "takeover", "merger", "buy",
            "bid", "deal", "인수",
        )):
            return ("softbank_allied", "initial_talks_reported")
        return None

    if "anthropic" in context and any(x in context for x in (
        "ai safety bill", "frontier ai safety bill",
        "frontier ai legislation", "ai safety legislation",
        "인공지능 안전 법안", "ai 안전 법안",
    )):
        if any(x in title for x in (
            "bill withdrawn", "withdraws safety bill", "bill abandoned",
            "bill shelved", "법안 철회",
        )):
            return ("anthropic_frontier_bill", "withdrawn_reported")
        if any(x in title for x in (
            "signed into law", "enacted into law", "bill becomes law",
            "bill enacted", "법률 공포", "법안 발효",
        )):
            return ("anthropic_frontier_bill", "enacted_reported")
        if any(x in title for x in (
            "passes congress", "clears congress",
            "passes both chambers", "clears both chambers",
        )):
            return ("anthropic_frontier_bill", "passed_congress_reported")
        if re.search(
            r"(?:house|senate).{0,45}(?:passes|passed|approves|approved)"
            r"|(?:passes|passed|approved).{0,45}(?:house|senate)",
            title,
        ):
            return ("anthropic_frontier_bill", "passed_chamber_reported")
        if "committee" in title and any(x in title for x in (
            "advances", "advanced", "approves", "approved", "votes to",
        )):
            return ("anthropic_frontier_bill", "committee_advanced_reported")
        if any(x in title for x in (
            "introduced in congress", "introduced in the house",
            "introduced in the senate", "formally introduced",
            "bill filed in congress", "bill filed in the house",
            "bill filed in the senate", "정식 발의", "법안 발의",
        )):
            return ("anthropic_frontier_bill", "introduced_reported")
        if any(x in title for x in (
            "releases draft text", "publishes draft bill",
            "publishes bill text", "releases proposed bill text",
            "법안 초안 전문 공개",
        )):
            return ("anthropic_frontier_bill", "draft_text_published_reported")
        if any(x in title for x in (
            "revises draft bill", "revises safety bill", "amends draft bill",
            "updates safety bill proposal", "threshold revised",
            "초안 수정", "법안 초안 수정",
        )):
            return ("anthropic_frontier_bill", "draft_revised_reported")
        # Pitched proposals / repeats remain a historical baseline.
        return ("anthropic_frontier_bill", "private_draft_reported")
    return None


def tracked_policy_event_key(item: dict) -> str | None:
    stage = tracked_policy_event_stage(item)
    return f"{stage[0]}:{stage[1]}" if stage else None


def detect_category(text: str) -> str:
    low = text.lower()
    if re.search(r"\bftc\b", low) and ("openai" in low or "anthropic" in low) and any(
        t in low for t in ("subpoena", "complaint", "investigation", "sues", "settlement", "consent order")
    ):
        return "FTC 프런티어 AI 소비자보호 조사·집행 단계"
    bank_stage = bank_agent_policy_stage({"title": text})
    if bank_stage:
        return "미국 금융기관 AI 에이전트 통제·감독·사업화 단계"
    cyber_growth = openai_cyber_growth_stage({"title": text})
    if cyber_growth:
        return {
            "openai_brockman": "오픈AI 브록먼 경영개편·보안사업 성장 단계",
            "openai_cyber_models": "오픈AI GPT-6 Cyber 보안모델 상용화·접근확대 단계",
            "openai_daybreak": "오픈AI Daybreak 보안 서비스 고객·반복매출 단계",
            "openai_frontline": "오픈AI Daybreak 핵심시설 보안 접근 지원 단계",
            "openai_revenue_exec": "오픈AI 기업영업 최고매출책임자 개편 단계",
            "openai_superapp": "오픈AI ChatGPT·Codex·Dots 기업 플랫폼 통합 단계",
            "openai_safety_astra": "오픈AI GPT-6.1 Astra 안전성 기준·출시 보류 단계",
            "openai_safety_work": "오픈AI 제품 개발 일시중단·내부 보안 강화 단계",
        }[cyber_growth[0]]
    finance_stage = korean_finance_cyber_stage({"title": text})
    if finance_stage:
        return {
            "msit_finance_2026": "과기정통부 금융권 해킹 24시간 비상대응·위협공유",
            "fsc_finance_2026": "금융위 금융권 580개사 점검·사고집계·보안규제 단계",
        }[finance_stage[0]]
    fed_stage = fed_bank_security_stage({"title": text})
    if fed_stage:
        return {
            "occ_genius": "미국 OCC 지니어스법 최종 규정·시행 단계",
            "occ_cyber_work_program": "미국 OCC 은행 사이버보안 감독 점검 체계",
            "fed_fraud_group": "미국 대통령 사기·금융사기 대응 실무그룹 후속조치",
            "fed_bowman_cyber": "연준 은행 사이버보안 감독·금융사기 대응 단계",
            "fed_genius": "연준 지니어스법 스테이블코인 시행규정 단계",
            "fed_third_party": "연준 지역은행 외부업체 위험관리 지침 단계",
        }[fed_stage[0]]
    aws_stage = aws_security_stage({"title": text})
    if aws_stage:
        return {
            "aws_continuum": "AWS Continuum AI 보안 취약점 수정 서비스 상용화",
            "amazon_security_tokens": "아마존 AI 보안 토큰 수요 전망·실측 구분",
        }[aws_stage[0]]
    business = php_business_event_stage({"title": text})
    if business:
        return {
            "infra172": "민간 기반시설 172개 보안 점검·조달 단계",
            "piolink_mdr": "파이오링크 관리형 탐지·대응 상용화 단계",
            "piolink_php": "파이오링크 PHP 보안 점검 사업화 단계",
            "estsecurity_php": "이스트시큐리티 PHP 점검 도구·유료 전환 단계",
            "sga_php": "SGA솔루션즈 PHP 가상패치 사업화 단계",
            "axgate_php": "엑스게이트 PHP 방화벽 수주 검증 단계",
        }[business[0]]
    commercial_stage = k_security_business_stage({"title": text})
    if commercial_stage:
        return {
            "genians_nexus": "지니언스 AI 보안 운영 자동화·사업화 단계",
            "ksign_evsec": "케이사인 충전 인프라 AI 취약점 검사·사업화 단계",
            "ksign_sandslab": "샌즈랩·네이버클라우드 보안 특화 AI 사업화 단계",
        }[commercial_stage[0]]
    if is_php_korea_policy({"title": text}):
        return "국내 PHP 보안위기 대응·정책 단계"
    if "cohere" in low and re.search(r"\baisle\b", low):
        return "Cohere–AISLE AI 보안 인수·상용화 단계"
    if "crowdstrike" in low and "nvidia" in low and any(x in low for x in ("falcon guardian", "openshell", "sentry", "bluefield-4")):
        return "CrowdStrike–NVIDIA AI 에이전트 보안 통합 단계"
    if "softbank" in low and "allied universal" in low:
        return "SoftBank–Allied Universal 물리보안·로봇 인수 단계"
    if "anthropic" in low and any(x in low for x in (
        "ai safety bill", "frontier ai safety bill", "frontier ai legislation",
        "ai safety legislation", "인공지능 안전 법안", "ai 안전 법안",
    )):
        return "Anthropic 프런티어 AI 안전법안 입법 단계"
    if trail_of_bits_mna_stage({"title":text,"source":"The Information"}):
        return "OpenAI–Trail of Bits 인수·계약 단계"
    if "trail of bits" in low and "patch the planet" in low:
        return "OpenAI–Trail of Bits 취약점 수정 사업화"
    scores = []
    for label, patterns in CATEGORY_PATTERNS:
        score = sum(1 for p in patterns if p in low)
        if score:
            scores.append((score, label))
    if not scores:
        return "정책·사업화 변화"
    scores.sort(reverse=True)
    return scores[0][1]


def detect_entity(text: str) -> str:
    low = text.lower()
    if re.search(r"\bftc\b", low) and ("openai" in low or "anthropic" in low) and any(
        t in low for t in ("subpoena", "complaint", "investigation", "sues", "settlement", "consent order")
    ):
        if "openai" in low and "anthropic" in low:
            return "FTC–OpenAI·Anthropic"
        return "FTC–OpenAI" if "openai" in low else "FTC–Anthropic"
    bank_stage = bank_agent_policy_stage({"title": text})
    if bank_stage:
        return "미국 금융감독기관" if bank_stage[0] == "bank_agent_supervision" else "미국 금융기관"
    cyber_growth = openai_cyber_growth_stage({"title": text})
    if cyber_growth:
        return {
            "openai_brockman": "오픈AI·그렉 브록먼",
            "openai_cyber_models": "오픈AI·GPT-6 Cyber",
            "openai_daybreak": "오픈AI·Daybreak",
            "openai_frontline": "오픈AI·Daybreak",
            "openai_revenue_exec": "오픈AI·기업영업",
            "openai_superapp": "오픈AI·기업용 ChatGPT",
            "openai_safety_astra": "오픈AI·안전성 평가",
            "openai_safety_work": "오픈AI·내부 보안",
        }[cyber_growth[0]]
    finance_stage = korean_finance_cyber_stage({"title": text})
    if finance_stage:
        return {
            "msit_finance_2026": "과학기술정보통신부·한국인터넷진흥원",
            "fsc_finance_2026": "금융위원회·금융감독원·금융보안원",
        }[finance_stage[0]]
    fed_stage = fed_bank_security_stage({"title": text})
    if fed_stage:
        return {
            "occ_genius": "미국 통화감독청(OCC)",
            "occ_cyber_work_program": "미국 통화감독청(OCC)",
            "fed_fraud_group": "미국 범정부 사기대응 실무그룹",
            "fed_bowman_cyber": "미국 연준·보우먼 금융감독 부의장",
            "fed_genius": "미국 연방준비제도",
            "fed_third_party": "미국 연방준비제도·금융감독기관",
        }[fed_stage[0]]
    aws_stage = aws_security_stage({"title": text})
    if aws_stage:
        return {
            "aws_continuum": "아마존웹서비스",
            "amazon_security_tokens": "아마존·앤디 재시",
        }[aws_stage[0]]
    business = php_business_event_stage({"title": text})
    if business:
        return {
            "infra172": "과학기술정보통신부",
            "piolink_mdr": "파이오링크",
            "piolink_php": "파이오링크",
            "estsecurity_php": "이스트시큐리티",
            "sga_php": "SGA솔루션즈",
            "axgate_php": "엑스게이트",
        }[business[0]]
    commercial_stage = k_security_business_stage({"title": text})
    if commercial_stage:
        return {
            "genians_nexus": "지니언스",
            "ksign_evsec": "케이사인",
            "ksign_sandslab": "샌즈랩·네이버클라우드(케이사인 관계)",
        }[commercial_stage[0]]
    if is_php_korea_policy({"title": text}):
        return "과학기술정보통신부·한국인터넷진흥원"
    if "cohere" in low and re.search(r"\baisle\b", low):
        return "Cohere–AISLE"
    if "crowdstrike" in low and "nvidia" in low and any(x in low for x in ("falcon guardian", "openshell", "sentry", "bluefield-4")):
        return "CrowdStrike–NVIDIA"
    if "softbank" in low and "allied universal" in low:
        return "SoftBank–Allied Universal"
    if "anthropic" in low and any(x in low for x in (
        "ai safety bill", "frontier ai safety bill", "frontier ai legislation",
        "ai safety legislation", "인공지능 안전 법안", "ai 안전 법안",
    )):
        return "Anthropic AI 안전법안"
    if "openai" in low and "trail of bits" in low:
        return "OpenAI–Trail of Bits"
    mapping = (
        ("백악관 Super Intelligence Force", (
            "super intelligence force", "si force", "anthropic breaches spark white house ai reporting mandate",
        )),
        ("백악관·프런티어 AI 공동서약", (
            "joint commitment on frontier responsibilities",
            "white house accord on super intelligence",
            "morally binding", "signed accord", "공동 서약", "공동 합의",
        )),
        ("OpenAI 국가안보 정책팀", (
            "thomas lind", "dean ball", "national security policy team",
            "cyber and strategic risk", "strategic futures",
        )),
        ("백악관 Super Intelligence 정책", (
            "super intelligence", "superintelligence", "white house", "백악관",
        )),
        ("네이버클라우드", ("네이버클라우드", "naver cloud")),
        ("OpenAI", ("openai",)),
        ("Anthropic", ("anthropic cyber mission", "anthropic", "oss scanner", "critical infrastructure defense program")),
        ("NIPA", ("nipa", "정보통신산업진흥원")),
        ("과학기술정보통신부", ("과학기술정보통신부", "과기정통부", "msit")),
        ("S2W", ("s2w",)),
        ("샌즈랩", ("샌즈랩", "sandlab")),
        ("LG CNS", ("lg cns",)),
        ("LG AI연구원", ("lg ai", "exaone")),
        ("NAAIMES", ("naaimes",)),
        ("AI 안전연구소 네트워크", ("ai safety institute", "안전연구소")),
        ("NIST", ("nist",)),
        ("NVIDIA Sentry/BlueField", ("bluefield-4", "bluefield", "nvidia sentry")),
        ("NVIDIA OpenShell", ("openshell", "open agent safety platform", "nemoclaw")),
        ("Sentry", ("sentry",)),
        ("SAP", ("sap",)),
        ("Canonical", ("canonical", "ubuntu")),
        ("Red Hat", ("red hat",)),
        ("Palo Alto Networks", ("palo alto", "unit 42", "frontier ai defense")),
        ("CrowdStrike", ("crowdstrike", "safemind")),
        ("IBM", ("ibm", "autonomous security")),
        ("NVIDIA", ("nvidia", "bluefield", "nemotron", "ai runtime firewall")),
        ("Anthropic", ("anthropic",)),
        ("Google", ("google",)),
        ("Meta", ("meta",)),
        ("Microsoft", ("microsoft",)),
    )
    for label, patterns in mapping:
        if any(p in low for p in patterns):
            return label
    return "AI 안전·보안 생태계"


def is_anthropic_mission_launch_baseline(item: dict) -> bool:
    url = (item.get("url") or "").lower()
    title = (item.get("title") or "").lower()
    return (
        "anthropic.com/news/anthropic-cyber-mission" in url
        or "introducing the anthropic cyber mission" in title
    )


def is_reported_si_original(item: dict) -> bool:
    """The original Axios report is handled by the existing SIF stage monitor."""
    text = f"{item.get('title','')} {item.get('description','')}".lower()
    return (
        "anthropic breaches spark white house ai reporting mandate" in text
        or "axios.com/2026/10/09/anthropic-ai-security-white-house" in str(item.get("url", "")).lower()
    )


def is_patch_the_planet_original(item: dict) -> bool:
    url = (item.get("url") or "").lower()
    title = (item.get("title") or "").lower()
    return (
        "openai.com/index/patch-the-planet/" in url
        or "trailofbits.com/2026/06/22/introducing-patch-the-planet" in url
        or "introducing patch the planet" in title
    )


def material(item: dict) -> bool:
    # A known migration article must not fall back to generic trusted-source
    # labels when its URL or verified body is missing. Genuine future phases
    # are still independently classified by the new publisher/stage gate.
    migration_stage=pqc_migration.stage(item)
    migration_title=pqc_migration.clean(item.get("title"))
    known_migration_title=any(pqc_migration.clean(d[2]) in migration_title for d in pqc_migration.DOCS) or any(phrase in migration_title for _,phrase,_ in pqc_migration.ALIASES)
    if migration_stage or "pqc_migration_body_verified" in item or known_migration_title:
        return bool(migration_stage and pqc_migration.source(item,":".join(migration_stage))[0])
    if is_patch_the_planet_original(item):
        return False
    if is_anthropic_mission_launch_baseline(item) or is_reported_si_original(item):
        return False
    if kr_finance_security_topic(item):
        return bool(kr_finance_security_stage(item) and kr_finance_security_source_verified(item))
    if cyber_market_stage(item):
        return cyber_market_source(item)[0]
    if qsec_topic(item):
        stage=qsec_stage(item)
        if stage and ":".join(stage)==QSEC_CLOUDFLARE_KEY:
            return bool(item.get("qsec_dec_verified") and item.get("url")==QSEC_CLOUDFLARE_URL and qsec_source(item)==(True,True))
        if stage and ":".join(stage) in QSEC_FINANCE_KEYS:
            return bool(item.get("qsec_finance_verified") and qsec_source(item)==(True,True))
        if stage and ":".join(stage)==QSEC_BANK_COST_KEY:
            return bool(item.get("qsec_finance_verified") and qsec_source(item)==(True,False))
        return bool(stage and qsec_source(item)[0])
    milestone = tracked_policy_event_stage(item)
    if milestone:
        if (milestone[0] in ("bank_agents", "bank_agent_supervision")
            or milestone[0].startswith("bank_agent_")) and not bank_agent_publisher_verified(item):
            return False
        if milestone[0] in ("meta_muse", "meta_si_accord", "meta_rsi",
                            "meta_oversight") and not meta_safety_source_verified(item):
            return False
        if milestone[0] in ("openai_brockman", "openai_cyber_models", "openai_daybreak", "openai_frontline", "openai_revenue_exec", "openai_superapp", "openai_safety_astra", "openai_safety_work") and not openai_cyber_growth_publisher_verified(item):
            return False
        if milestone[0] in ("msit_finance_2026","fsc_finance_2026") and not korean_finance_publisher_verified(item):
            return False
        if milestone[0] in ("fed_bowman_cyber", "fed_genius", "fed_third_party", "fed_fraud_group", "occ_genius", "occ_cyber_work_program") and not fed_bank_security_publisher_verified(item):
            return False
        if milestone[0] in ("aws_continuum", "amazon_security_tokens") and not aws_security_publisher_verified(item):
            return False
        if milestone[0] in ("infra172", "piolink_mdr", "piolink_php", "estsecurity_php", "sga_php", "axgate_php") and not php_business_publisher_verified(item):
            return False
        if milestone[0] in ("genians_nexus", "ksign_evsec", "ksign_sandslab") and not k_security_business_publisher_verified(item):
            return False
        if milestone[0] == "cohere_aisle" and not cohere_aisle_publisher_verified(item):
            return False
        if milestone[0] == "php_korea_response" and not php_korea_publisher_verified(item):
            return False
        if milestone[0] == "crowdstrike_nvidia_guardian" and not crowdstrike_nvidia_publisher_verified(item):
            return False
        return (source_trusted(item.get("source", "")) or bank_agent_issuer_verified(item)
                or (milestone[0] in ("meta_muse", "meta_si_accord", "meta_rsi", "meta_oversight")
                    and str(item.get("source") or "").lower().strip() == "meta"
                    and meta_safety_source_verified(item)))
    stage = trail_of_bits_mna_stage(item)
    if stage:
        # 2026-10-13 The Information initial talks are a historical,
        # unconfirmed baseline. They are neither a definitive contract nor
        # a completed acquisition; alerts resume only on a new stage.
        if stage == "initial_talks":
            return False
        return source_trusted(item.get("source", ""))
    combined = f" {item.get('title','')} {item.get('description','')} "
    low = combined.lower()
    if not any(x in low for x in AI_TOPIC_TERMS):
        return False
    if not any(x in low for x in ACTION_TERMS):
        return False
    if not source_trusted(item.get("source", "")):
        return False

    # Generic speeches are excluded unless accompanied by an actual policy,
    # standard, budget, procurement, selection, deployment, or contract change.
    if any(x in low for x in LOW_VALUE_SPEECH_TERMS):
        if not any(x in low for x in CONCRETE_ACTION_TERMS):
            return False

    # Require either a watched entity or a concrete government/standards term.
    if not any(x in low for x in WATCH_ENTITIES):
        if not any(x in low for x in (
            "government", "ministry", "standard", "regulation", "procurement",
            "정부", "과제", "국책", "조달", "표준", "규제",
        )):
            return False
    return True


def fingerprint(item: dict) -> str:
    raw = "|".join([item.get("url",""), item.get("title",""), item.get("source","")])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def token_set(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9가-힣][a-z0-9가-힣+._-]{2,}", text.lower())
    stop = {
        "the","and","for","with","from","that","this","new","says","said",
        "ai","인공지능","관련","대한","통해","위한","사업","정부",
    }
    return {w for w in words if w not in stop}


def similarity(a: str, b: str) -> float:
    aa, bb = token_set(a), token_set(b)
    if not aa or not bb:
        return 0.0
    return len(aa & bb) / len(aa | bb)


def normalize(item: dict) -> dict:
    combined = f"{item.get('title','')} {item.get('description','')}"
    out = dict(item)
    out["fingerprint"] = fingerprint(item)
    legal_stage = kr_finance_security_stage(item)
    if legal_stage:
        out["category"] = KR_FINANCE_LAW_CATEGORY if legal_stage[0] == "kr_efinance_security_bill" else KR_FINANCE_RULE_CATEGORY
        out["entity"] = "국회·전자금융거래법" if legal_stage[0] == "kr_efinance_security_bill" else "금융위원회"
        out["official"] = kr_finance_security_issuer(item)
        return out
    market_stage = cyber_market_stage(item)
    if market_stage:
        out["category"] = CYBER_MARKET_CATEGORY
        out["entity"] = "NIST·NVD" if market_stage[1].startswith("nvd_month_") else ("SemiAnalysis" if market_stage[1]=="semianalysis_20261130" else "AI 사이버방어·추론 공급망")
        out["official"] = cyber_market_source(item)[1]
        return out
    quantum_stage = qsec_stage(item)
    if quantum_stage:
        out["category"] = QSEC_CATEGORY
        family = quantum_stage[0]
        out["entity"] = {"qsec_kr":"한국 양자보안","qsec_eu":"EU","qsec_us":"미국 NIST","qsec_uk":"영란은행","qsec_google":"Google","qsec_microsoft":"Microsoft","qsec_crypto":"AI 암호분석·CIRG","qsec_apple":"Apple"}.get(family, "EU 회원국 "+family.removeprefix("qsec_eu_member_") if family.startswith("qsec_eu_member_") else family.removeprefix("qsec_company_"))
        if family=="qsec_us" and quantum_stage[1]!="nist_8547_final": out["entity"]="미국 정부·NSA·CISA"
        if family=="qsec_industry": out["entity"]="글로벌 기술기업 8사"
        if family=="qsec_au": out["entity"]="호주 ASD"
        if family=="qsec_uk" and quantum_stage[1] in {"ncsc_assessment_20261201","ncsc_urgent_advice_20261202"}: out["entity"]="영국 NCSC"
        if family.startswith(pqc_migration.PREFIX):
            out["entity"]=pqc_migration.entity(":".join(quantum_stage),item)
        if family.startswith("qsec_finance_"):
            out["entity"]={"qsec_finance_cost":"글로벌 은행권·BCG","qsec_finance_uk":"영국 금융감독기관","qsec_finance_ch":"스위스 FINMA","qsec_finance_iberia":"스페인·포르투갈 중앙은행"}.get(family,item.get("source") or family)
        out["official"] = qsec_source(item)[1]
        return out
    out["category"] = detect_category(combined)
    out["entity"] = detect_entity(combined)
    out["official"] = ((source_official(item.get("source","")) or bank_agent_issuer_verified(item) or (str(item.get("source") or "").lower().strip() == "meta" and meta_safety_source_verified(item) and bool(meta_safety_stage(item))) or aws_security_issuer_verified(item) or fed_bank_security_official(item) or korean_finance_issuer_verified(item) or openai_cyber_growth_issuer_verified(item)) and
        cohere_aisle_publisher_verified(item) and crowdstrike_nvidia_publisher_verified(item)
        and php_korea_publisher_verified(item)
        and k_security_business_publisher_verified(item)
        and k_security_business_official(item)
        and php_business_publisher_verified(item)
        and aws_security_publisher_verified(item)
        and fed_bank_security_publisher_verified(item)
        and korean_finance_publisher_verified(item)
        and openai_cyber_growth_publisher_verified(item)
        and meta_safety_source_verified(item)
        and bank_agent_publisher_verified(item))
    return out


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {
            "initialized": False,
            "seen": {},
            "official_pages": {},
            "openshell_telemetry": {},
            "official_snapshot_schema_version": 0,
        }
    try:
        obj = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        obj.setdefault("initialized", False)
        obj.setdefault("seen", {})
        obj.setdefault("official_pages", {})
        obj.setdefault("openshell_telemetry", {})
        obj.setdefault("official_snapshot_schema_version", 0)
        return obj
    except Exception:
        return {
            "initialized": False,
            "seen": {},
            "official_pages": {},
            "openshell_telemetry": {},
            "official_snapshot_schema_version": 0,
        }


def save_json(path: pathlib.Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def previously_similar(item: dict, seen: dict) -> bool:
    for old in seen.values():
        if old.get("entity") != item.get("entity"):
            continue
        if old.get("category") != item.get("category"):
            continue
        if similarity(item.get("title",""), old.get("title","")) >= 0.45:
            return True
    return False


def cluster_events(items: list[dict]) -> list[list[dict]]:
    clusters: list[list[dict]] = []
    for item in sorted(items, key=lambda x: (bool(x.get("official")), x.get("published_at") or ""), reverse=True):
        placed = False
        for cluster in clusters:
            rep = cluster[0]
            if rep.get("entity") == item.get("entity") and rep.get("category") == item.get("category"):
                item_milestone = tracked_policy_event_key(item)
                existing_milestone = tracked_policy_event_key(rep)
                if item_milestone or existing_milestone:
                    # Never merge a signed/closed/withdrawn legal milestone into
                    # the headline of a different stage, then checkpoint both.
                    # Articles for the SAME stage are one event regardless
                    # of different newspaper headlines.
                    match = bool(item_milestone and item_milestone == existing_milestone)
                else:
                    match = similarity(rep.get("title",""), item.get("title","")) >= 0.18
                if match:
                    cluster.append(item)
                    placed = True
                    break
        if not placed:
            clusters.append([item])
    return clusters



def select_policy_alert_events(items: list[dict]) -> tuple[list[list[dict]], set[str], int]:
    """Select a bounded alert batch and preserve unreported events for retry."""
    all_events = cluster_events(items)
    selected = all_events[:MAX_ALERT_EVENTS]
    deferred_fingerprints = {
        item["fingerprint"]
        for cluster in all_events[MAX_ALERT_EVENTS:]
        for item in cluster
    }
    return selected, deferred_fingerprints, len(all_events) - len(selected)


def source_label(source: str) -> str:
    low = source.lower()
    mapping = (
        ("white house","백악관"), ("house of representatives","미 하원"),
        ("u.s. house","미 하원"), ("associated press","AP"), ("ap news","AP"),
        ("the information","The Information"), ("trail of bits","Trail of Bits"),
        ("reuters","Reuters"), ("연합뉴스","연합뉴스"), ("yonhap","연합뉴스"),
        ("openai","OpenAI"), ("anthropic","Anthropic"), ("nvidia","NVIDIA"), ("nipa","NIPA"), ("과학기술정보통신부","과기정통부"),
        ("naver","NAVER"), ("s2w","S2W"), ("lg cns","LG CNS"),
        ("zdnet","ZDNet"), ("전자신문","전자신문"), ("etnews","전자신문"),
        ("파이낸셜뉴스","파이낸셜뉴스"), ("한국경제","한국경제"),
        ("매일경제","매일경제"), ("이데일리","이데일리"),
    )
    for needle, label in mapping:
        if needle in low:
            return label
    return re.sub(r"^www\.", "", source)[:24] or "원문"


def official_page_source(name: str) -> str:
    if name.startswith("Anthropic"):
        return "Anthropic"
    if name.startswith("NVIDIA"):
        return "NVIDIA"
    if name.startswith("NIPA"):
        return "NIPA"
    if name.startswith("OpenAI"):
        return "OpenAI"
    if name.startswith("백악관"):
        return "White House"
    if name.startswith("미 하원의장실"):
        return "U.S. House of Representatives"
    return "공식 원천"


def forced_official_page_category(name: str) -> str:
    mapping = {
        "Anthropic Cyber Mission 공식 출범": "Anthropic 핵심 기반시설·오픈소스 방어 사업",
        "미 하원의장실 White House Accord 공식 발표": "프런티어 AI 공동 서약·서명기업 변화",
        "백악관 Super Intelligence 행정명령": "백악관 Super Intelligence 정책·법제화",
        "백악관 Super Intelligence 팩트시트": "백악관 Super Intelligence 정책·법제화",
        "OpenAI 프런티어 학습 Safety Case": "Safety Case 실제 학습 승인 게이트",
        "NIPA 사이버보안 특화 AI 사업": "예산·GPU·국책사업",
        "NVIDIA OpenShell 개요·지원": "OpenShell 기본내장·지원 확대",
        "NVIDIA OpenShell 지원정책": "OpenShell 기본내장·지원 확대",
        "NVIDIA OpenShell 보안정책": "에이전트 안전 런타임·신뢰 플랫폼",
    }
    return mapping.get(name, "정책·사업화 변화")


def forced_official_page_entity(name: str) -> str:
    mapping = {
        "Anthropic Cyber Mission 공식 출범": "Anthropic",
        "미 하원의장실 White House Accord 공식 발표": "백악관·프런티어 AI 공동서약",
        "백악관 Super Intelligence 행정명령": "백악관 Super Intelligence 정책",
        "백악관 Super Intelligence 팩트시트": "백악관 Super Intelligence 정책",
        "OpenAI 프런티어 학습 Safety Case": "OpenAI",
        "NIPA 사이버보안 특화 AI 사업": "NIPA",
        "NVIDIA OpenShell 개요·지원": "NVIDIA OpenShell",
        "NVIDIA OpenShell 지원정책": "NVIDIA OpenShell",
        "NVIDIA OpenShell 보안정책": "NVIDIA OpenShell",
    }
    return mapping.get(name, "AI 안전·보안 생태계")


def _parse_iso_utc(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC)
    except Exception:
        return None


def advance_official_page_state(
    name: str,
    previous: dict | None,
    snapshot: dict,
    now: dt.datetime,
    *,
    rebaseline: bool = False,
) -> tuple[dict, bool]:
    """Return (new_state, should_alert) for one official page snapshot.

    Immutable published reference documents never alert on in-place HTML
    changes. Mutable pages require the same changed digest to persist across at
    least two observations spanning ten minutes before an alert is accepted.
    This blocks CDN/A-B/render jitter and workflow bursts from becoming alerts.
    """
    digest = str(snapshot.get("digest") or "")
    url = str(snapshot.get("url") or "")
    previous = dict(previous or {})

    if rebaseline or not previous.get("digest"):
        return {
            "digest": digest,
            "url": url,
            "updated_at": now.isoformat(),
            "candidate_digest": None,
            "candidate_count": 0,
            "candidate_first_seen_at": None,
        }, False

    if name in IMMUTABLE_OFFICIAL_REFERENCE_PAGES:
        # Keep the confirmed baseline digest fixed. The page may render
        # different related-content/navigation fragments between requests.
        previous["url"] = url or previous.get("url")
        previous["candidate_digest"] = None
        previous["candidate_count"] = 0
        previous["candidate_first_seen_at"] = None
        return previous, False

    confirmed = str(previous.get("digest") or "")
    if digest == confirmed:
        previous["url"] = url or previous.get("url")
        previous["candidate_digest"] = None
        previous["candidate_count"] = 0
        previous["candidate_first_seen_at"] = None
        return previous, False

    candidate = str(previous.get("candidate_digest") or "")
    if candidate == digest:
        count = int(previous.get("candidate_count") or 0) + 1
        first_seen = _parse_iso_utc(previous.get("candidate_first_seen_at")) or now
    else:
        count = 1
        first_seen = now

    previous["url"] = url or previous.get("url")
    previous["candidate_digest"] = digest
    previous["candidate_count"] = count
    previous["candidate_first_seen_at"] = first_seen.isoformat()

    age = max(0.0, (now - first_seen).total_seconds())
    if count >= OFFICIAL_CHANGE_CONFIRM_RUNS and age >= OFFICIAL_CHANGE_CONFIRM_SECONDS:
        previous["digest"] = digest
        previous["updated_at"] = now.isoformat()
        previous["candidate_digest"] = None
        previous["candidate_count"] = 0
        previous["candidate_first_seen_at"] = None
        return previous, True

    return previous, False


HANGUL_RE = re.compile(r"[가-힣]")
LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
TRANSLATE_GOOGLE = "https://translate.googleapis.com/translate_a/single"
TRANSLATE_MYMEMORY = "https://api.mymemory.translated.net/get"
ALERT_IDENTIFIER_TERMS = (
    "OpenAI", "Anthropic", "Claude", "ChatGPT", "Codex", "Gemini",
    "Microsoft", "Copilot", "Meta", "Grok", "xAI", "AWS", "GitHub",
    "NVIDIA", "OpenShell", "NemoClaw", "Sentry", "BlueField-4", "BlueField",
    "SAP", "Canonical", "Red Hat", "Palo Alto Networks", "CrowdStrike", "IBM",
)


def _needs_korean_translation(text: str) -> bool:
    value = strip_html(text)
    return not HANGUL_RE.search(value) and len(LATIN_WORD_RE.findall(value)) >= 3


def _preserve_identifiers(original: str, translated: str) -> str:
    found: list[str] = []
    low = original.lower()
    for term in ALERT_IDENTIFIER_TERMS:
        if term.lower() in low and term.lower() not in translated.lower():
            found.append(term)
    for token in re.findall(r"\\b(?:CVE-\\d{4}-\\d+|GLM-\\d+(?:\\.\\d+)*(?:-[A-Za-z0-9]+)?)\\b", original, flags=re.I):
        if token.lower() not in translated.lower() and token.lower() not in {x.lower() for x in found}:
            found.append(token)
    if found:
        return " · ".join(found) + " · " + translated
    return translated


def _translate_google(text: str) -> str:
    params = urllib.parse.urlencode({
        "client": "gtx",
        "sl": "auto",
        "tl": "ko",
        "dt": "t",
        "q": text,
    })
    req = urllib.request.Request(
        TRANSLATE_GOOGLE + "?" + params,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json,text/plain,*/*"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    chunks = payload[0] if isinstance(payload, list) and payload else []
    return "".join(str(part[0]) for part in chunks if isinstance(part, list) and part and part[0]).strip()


def _translate_mymemory(text: str) -> str:
    params = urllib.parse.urlencode({"q": text, "langpair": "en|ko"})
    req = urllib.request.Request(
        TRANSLATE_MYMEMORY + "?" + params,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return str((payload.get("responseData") or {}).get("translatedText") or "").strip()


def translate_alert_text(text: str) -> str:
    """Translate ordinary words without letting a service rename companies."""
    value = " ".join(strip_html(text).split())
    if not _needs_korean_translation(value):
        return value

    protected = sorted(
        (*ALERT_IDENTIFIER_TERMS,
         "Anthropic Cyber Mission", "Critical Infrastructure Defense Program",
         "OSS Scanner", "CIDP"),
        key=len, reverse=True,
    )
    pattern = "(" + "|".join(re.escape(term) for term in protected) + ")"
    parts = re.split(pattern, value, flags=re.I)
    canonical = {x.lower(): x for x in protected}
    assembled = []
    errors = []
    for part in parts:
        if not part:
            continue
        if part.lower() in canonical:
            assembled.append(canonical[part.lower()])
            continue
        if not LATIN_WORD_RE.search(part):
            assembled.append(part)
            continue
        result = ""
        for translator in (_translate_google, _translate_mymemory):
            for _attempt in range(2):
                try:
                    candidate = " ".join(strip_html(translator(part)).split())
                    if candidate and HANGUL_RE.search(candidate):
                        result = candidate
                        break
                    errors.append(f"{translator.__name__}: no Hangul")
                except Exception as exc:
                    errors.append(f"{translator.__name__}: {type(exc).__name__}: {exc}")
            if result:
                break
        if not result:
            raise RuntimeError("Korean translation failed: " + " | ".join(errors[-4:]))
        assembled.append(
            (" " if part[0].isspace() else "") + result
            + (" " if part[-1].isspace() else "")
        )
    rendered = " ".join("".join(assembled).split())
    if "anthropic" in value.lower() and "인류학" in rendered:
        raise RuntimeError("Anthropic company name was mistranslated")
    return rendered

def concise_fact(item: dict) -> str:
    title = re.sub(r"\s+-\s+[^-]{1,40}$", "", item.get("title","")).strip()
    title = re.sub(
        r"^(?:Anthropic News|Anthropic Research|OpenAI Alignment)[ \t]*:[ \t]*",
        "",
        title,
        flags=re.I,
    ).strip()
    try:
        title = translate_alert_text(title)
    except Exception as exc:
        print(f"ai_policy_translation_fallback={type(exc).__name__}: {exc}")
        # A failed translator must not erase the original fact or convert a
        # secondary report into an official announcement.
        stage=qsec_stage(item)
        if stage and ":".join(stage) in pqc_migration.BY_KEY:
            title=pqc_migration.label(":".join(stage))
        else:
            title="번역 제한·원문 제목: "+title
    if len(title) > 105:
        title = title[:104].rstrip() + "…"
    return title


def build_alert(events: list[list[dict]], now: dt.datetime, quantum_checkpoint: dict | None = None, nvd_monthly: dict | None = None) -> tuple[str,str]:
    title = f"📌 <b>AI 안전표준·보안산업 정책 Watch</b> · 중요 변화 {len(events)}건"
    lines = [f"<i>{now.astimezone(KST).strftime('%m/%d %H:%M KST')}</i>"]
    quantum_timeline_added = False
    for idx, cluster in enumerate(events, 1):
        rep = cluster[0]
        lines += [
            "",
            f"<b>{idx}. {html.escape(rep['entity'])} · {html.escape(rep['category'])}</b>",
            f"• {html.escape(concise_fact(rep))}",
        ]
        if rep["category"] == CYBER_MARKET_CATEGORY:
            stage = cyber_market_stage(rep)
            if stage:
                lines.extend(cyber_market_details(stage,nvd_monthly))
        if rep["category"] == QSEC_CATEGORY:
            stage = qsec_stage(rep)
            if stage:
                lines.append("• <b>확인 단계</b>: "+html.escape(qsec_label(stage)))
                lines.append("• <b>근거 수준</b>: "+("공식 게시 원천(본문·첨부 세부 확인 필요)" if rep.get("official") else "언론 또는 공식 검색색인·원문 대조 필요"))
                if rep.get("qsec_official_upgrade"):
                    lines.append("• 기존 언론 보도에 대한 공식 발표 추가 확인")
                if ":".join(stage)==QSEC_BANK_COST_KEY:
                    lines.append("• <b>출처</b>: FT의 BCG 시나리오 추정 보도. 원문 접근 제한 시 동일 기사 발행사 RSS 본문 대조; 확정 예산 아님.")
                dec_details=qsec_dec_details(stage)
                if dec_details:
                    lines.extend(dec_details)
                elif stage[0] == "qsec_kr":
                    if not quantum_timeline_added:
                        checkpoint = quantum_checkpoint
                        if checkpoint is None:
                            evidence = {}
                            for group in events:
                                for entry in group:
                                    entry_stage = qsec_stage(entry)
                                    if entry_stage:
                                        evidence[":".join(entry_stage)] = {"status":"issuer_official" if entry.get("official") else "trusted_report_not_issuer_or_legislative_confirmation"}
                            checkpoint = qsec_timeline(now, evidence, False)
                        lines.append("• <b>국내 일정</b>: 2026.1/30 시범사업 공모 → 5/6 5개 연합체 선정 → 5/19 법 공포 → 11/16 중요 시스템 2035→2031 목표·지침 2종 초안 → 11/20 제18조의2 시행")
                        lines.append("• <b>다음 관문</b>: 12/15 종료 목표 ["+html.escape(checkpoint["pilot_program_result"])+"] · 2026년 말 암호키 관리 지침 ["+html.escape(checkpoint["key_management"]["status"])+"] · 2027년 상반기 안전성 기준 ["+html.escape(checkpoint["safety_standard"]["status"])+"]·전환 가이드북 ["+html.escape(checkpoint["migration_guidance"]["status"])+"]")
                        lines.append("• <b>5개 실증</b>: 45억원(과제별 최대 9억원), 종료·검수 별도 확인")
                        for project in checkpoint["pilot_projects"].values():
                            detail = f"{project['field']} {project['lead']}/{project['target']} — {project['status']}"
                            if project["delay_reported"]:
                                detail += " · 일정 변경 보도 확인"
                            lines.append("  "+html.escape(detail))
                        lines.append("• <b>후속 확인</b>: 실제 검수·결과·일정 변경 → 본사업 예산·입찰·낙찰·납품·매출. 계획일 경과만으로 완료 판단 금지.")
                        quantum_timeline_added = True
                elif stage[0] == "qsec_crypto":
                    if stage[1]=="anthropic_claim_20261130":
                        lines.append("• <b>선행경보</b>: 나딤 코베이시 11/30 발언. 사본 입수·프롬프트만으로 발견·24시간/이번 주 공개 예상, RSA와 무관하다는 주장. 공식 논문·독립 검증 전이며 비트코인·이더리움 영향 확정 불가.")
                    elif stage[1]=="cirg_formed_20261129":
                        lines.append("• <b>구성</b>: 21명 독립 암호학자 개인 자격, 책임 있는 공개·영향 통지·대응 자문. Anthropic 산하 아님. 그룹 결성은 암호 해독이 아님. cirg.org 성명 추적.")
                    elif stage[1]=="kr_expert_recommendation_20261130":
                        lines.append("• <b>권고</b>: 이원태·김승주·곽진 전문가 의견. 암호자산 목록·예비 알고리즘·암호 민첩성·PQC/QKD·범정부 거버넌스 및 금융·통신·핵심 인프라 대응. 의무·예산 확정 아님.")
                    else:
                        lines.append("• <b>검증</b>: 논문/성명 공개·영향 알고리즘·현재 배포 시스템·독립 재현·권고·실제 침해를 별도 확인. 공개 자체로 실전 해독 확정 금지.")
                    lines.append("• <b>과거 연구</b>: 7/28 HAWK·축소형 AES는 운영 시스템 영향 없음. 9/19 RSA-896 연구와 GPU 최대 2048개는 RSA-2048 해독 아님.")
                elif stage[0] == "qsec_apple":
                    lines.append("• <b>기준선</b>: 2024 PQ3, 2025 macOS 26 TLS·VPN·SSH·CryptoKit, 2026.5 corecrypto ML-KEM/ML-DSA 구현 검증. 11/30 기술 소개는 신규 배포 아님.")
                    lines.append("• <b>다음 확인</b>: 새 OS 버전·지원 서버·혼합형 키 교환·기본 설정·전자서명·검증·패치. 모든 통신 안전 또는 외부기업 수주 확정 아님.")
                elif stage[0] == "qsec_eu" or stage[0].startswith("qsec_eu_member_"):
                    lines.append("• <b>입법</b>: COM(2026) 965 / 2026/0365(COD), 제21조 특정 NIS2 공공조달 PQC·암호 민첩성 요건은 발효 6개월 후 절차에 적용하는 제안. 예외·대체 전환계획·시행규칙 및 제24조 위임법령 별도.")
                    lines.append("• <b>로드맵</b>: 2026.12.31 회원국 전환계획·시범 착수 목표, 2030년 말 고위험, 2035년 말 중위험. 기한 경과와 완료 구분.")
                    if stage[1].startswith("stef_"):
                        lines.append("• <b>자금</b>: 500억유로 조성 목표(약 73.345조원, 2026.11.30 참고환율 1466.90원/유로); 제23조 지분투자기금 근거 제안. 출자 약정·결성·집행·수혜기업 계약과 구분.")
                elif stage[0] == "qsec_uk":
                    lines.append("• <b>UK 일정</b>: 2028 목록·계획, 2031 우선 시스템, 2035 기타 시스템 목표. 금융안정보고서 위험평가이지 신규 강제 법률 아님")
                else:
                    lines.append("• <b>다음 확인</b>: 실제 고객·제품·계약액·인증 범위·납품·검수·유료매출. PQC 소프트웨어/인증·QKD 광장비·난수생성기 구분")
        if rep["category"] in (KR_FINANCE_LAW_CATEGORY, KR_FINANCE_RULE_CATEGORY):
            stage = kr_finance_security_stage(rep)
            names = {
                "policy_subcommittee_passed_reported": "정무위 법안심사소위원회 통과",
                "policy_committee_passed_reported": "정무위 전체회의 의결",
                "judiciary_subcommittee_passed_reported": "법사위 소위원회 통과",
                "judiciary_committee_passed_reported": "법사위 전체회의 통과",
                "plenary_passed_reported": "본회의 의결",
                "statute_promulgated_reported": "개정법 공포",
                "statute_in_effect_reported": "개정법 실제 시행",
                "decree_consultation_reported": "시행령 입법예고",
                "decree_adopted_reported": "시행령 확정",
                "decree_in_effect_reported": "시행령 시행",
                "decision_delayed_or_rejected_reported": "심사 보류·부결 또는 처리 불발",
                "consultation_notice_reported": "감독규정 개정안 예고",
                "administrative_guidance_issued_reported": "행정지도 확정·시행",
                "final_rule_adopted_reported": "감독규정 최종 의결",
                "rule_in_effect_reported": "감독규정 시행",
            }
            label = names.get(stage[1] if stage else "", "단계 추가 확인")
            evidence = "공식기관 발표" if rep.get("official") else "언론 보도·공식 처리결과 대조 필요"
            lines.append(f"• <b>확인 단계</b>: {html.escape(label)} · {html.escape(evidence)}")
            if rep["category"] == KR_FINANCE_LAW_CATEGORY:
                lines.append("• <b>핵심 조건</b>: 50억원 상한에서 매출액 최대 3%로 확대하는 기존 개정안. 보안의무 위반 및 정보유출 인과관계, 최종 매출액 분모·산정기간·가중감경은 원문 확인 필요")
                lines.append("• <b>다음 확인</b>: 의안 2214714·2218583 또는 위원회 대안, 소위→전체회의→법사위→본회의→공포→시행령·시행일. 상한을 확정 부과액이나 보안기업 수주로 간주하지 않음")
            else:
                lines.append("• <b>기존 계획</b>: 11월 18일 규정변경예고, 11월 30일 의견수렴 종료, 2027년 1분기 시행 목표. 행정지도와 확정 감독규정 별도 추적")
                lines.append("• <b>다음 확인</b>: 정보기술 자산 식별·관리, 대형 금융사 취약점 평가 연 1→2회, 연결 시스템 범위, 의결·시행일 및 실제 발주")
        if rep["category"] == "미국 금융기관 AI 에이전트 통제·감독·사업화 단계":
            stage = bank_agent_policy_stage(rep)
            status = {
                "incident_reported": "은행 실제 침해 보도(은행·감독기관의 공식 피해 확인 필요)",
                "paid_contract_reported": "유료 보안 계약 보도(금액·검수·매출 별도 확인)",
                "shutdown_test_reported": "킬 스위치 및 업무 연속성 시험 보도",
                "production_controls_reported": "은행별 실제 에이전트 운영통제 도입 보도",
                "new_mandatory_rule_reported": "강제 규정 보도(공식 원문·시행일 검증 필요)",
                "new_guidance_reported": "은행 감독 지침 보도(권고와 의무 구별)",
            }.get(stage[1] if stage else "", "금융 AI 에이전트의 새로운 통제 단계")
            lines.append(f"• <b>확인 단계</b>: {html.escape(status)}")
            lines.append("• <b>오인 방지</b>: 7월 OpenAI·Hugging Face 침해는 은행 침해가 아님; 기존 외부 에이전트 차단과 내부 통제 강화는 별개")
            lines.append("• <b>후속 확인</b>: 은행명·사용권한/인증/로그·킬 스위치 시험·대출·사기탐지 업무 연속성·실제 계약/예산·사고 피해·의무규정")
        if rep["category"] in (
            "오픈AI 브록먼 경영개편·보안사업 성장 단계",
            "오픈AI GPT-6 Cyber 보안모델 상용화·접근확대 단계",
            "오픈AI Daybreak 보안 서비스 고객·반복매출 단계",
            "오픈AI Daybreak 핵심시설 보안 접근 지원 단계",
            "오픈AI 기업영업 최고매출책임자 개편 단계",
            "오픈AI ChatGPT·Codex·Dots 기업 플랫폼 통합 단계",
            "오픈AI GPT-6.1 Astra 안전성 기준·출시 보류 단계",
            "오픈AI 제품 개발 일시중단·내부 보안 강화 단계",
        ):
            stage = openai_cyber_growth_stage(rep)
            labels = {
                "management_cyber_outlook_20261117": "브록먼의 경영 총괄 강화·사이버보안 사업 확대 전망 보도",
                "measured_cyber_revenue_reported": "사이버보안 실제 매출 수치 공개 보도",
                "new_enterprise_cyber_contract_reported": "기업 보안 유료 계약 체결 보도",
                "gpt6_cyber_approved_20261105": "GPT-6 Cyber 보안모델 11월 5일 제한적 출시",
                "red_access_expanded_reported": "승인된 보안 연구고객 대상 모델 접근 확대 보도",
                "next_cyber_model_released_reported": "차세대 보안 특화 모델 정식 출시 보도",
                "benchmark_or_safety_revised_reported": "보안모델 성능·안전성 평가 갱신 보도",
                "thousands_orgs_reported_20261117": "Daybreak 수천 개 조직 사용 보도·유료 비중 미공개",
                "program_started_202605": "Daybreak 보안 접근 프로그램 5월 출범",
                "new_paid_contract_reported": "Daybreak 신규 유료 계약 체결 보도",
                "revenue_disclosed_reported": "Daybreak 별도 보안서비스 매출 공개 보도",
                "paying_customer_count_disclosed_reported": "Daybreak 실제 유료 고객 수 공개 보도",
                "subsidy_announced_20260903": "9월 핵심시설 보안 방어조직 접근 지원 약속",
                "funding_usage_disclosed_reported": "핵심시설 방어조직 지원금 실제 집행액 공개 보도",
                "rajic_appointed_20260813": "8월 13일 Wiz 출신 달리 라이치 최고매출책임자 선임",
                "executive_replaced_reported": "기업영업 최고매출책임자 후속 교체 보도",
                "chatgpt_codex_teams_merged_20261117": "ChatGPT·Codex 개발조직 통합·Dots 연계 전략 보도",
                "combined_platform_commercial_milestone_reported": "기업용 통합 플랫폼 신규 상용화·매출 공개 보도",
                "astra61_release_shelved_20260928": "GPT-6.1 Astra 출시 계획 9월 철회·안전성 기준 미달",
                "release_restored_reported": "GPT-6.1 Astra 해당 버전 출시 재개 보도",
                "quarter_product_work_paused_reported_20261117": "제품 개발 업무 약 25% 일시 중단·내부 보안 강화 보도",
                "product_security_work_resumed_reported": "일시 중단된 제품 개발 업무 재개 보도",
            }
            current = labels.get(stage[1], "후속 단계 독립 확인 필요") if stage else "후속 단계 확인 필요"
            lines.append(f"• <b>확인 단계</b>: {html.escape(current)} · 계획·보도·정식 출시·유료 매출 구분")
            if stage and stage[0] == "openai_brockman":
                lines.append("• <b>경영</b>: 브록먼이 인프라·영업·마케팅·ChatGPT·Codex 운영을 확대 관할한다는 The Information 인터뷰 보도")
                lines.append("• <b>매출</b>: '사이버보안이 장기적으로 코딩보다 더 큰 사업'은 미래 전망. 현재 보안 매출이 상당하고 빠르게 성장한다는 발언은 있으나 분기 매출·이익·유료 고객수 미공개")
            elif stage and stage[0] == "openai_cyber_models":
                lines.append("• <b>기존 확정</b>: 11월 5일 GPT-6 Cyber 출시, 승인된 Daybreak Red 고객에게 제한 접근. ExploitGym GPT-5.6 Cyber 32.1% → GPT-6 Cyber 48.5%")
                lines.append("• <b>실제 연구</b>: 리눅스 권한 상승 공격 재현 948건·파이어폭스 고위험 취약점 81건 보고. 모델 실험 성능과 상용 고객 피해 차단률은 구분")
                lines.append("• <b>안전</b>: 허용 범위 준수 평가 99.93%·배포용 안전 안내 적용시 100%는 제한된 시험 결과이며 실제 모든 환경의 무오류 보장이 아님")
            elif stage and stage[0] == "openai_daybreak":
                lines.append("• <b>도입</b>: The Information은 수천 개 조직과 클라우드플레어·시스코·IBM 사용을 보도. 전체가 유료 고객인지는 미공개")
                lines.append("• <b>수익 구조</b>: 보안 AI 토큰 사용량에 따른 과금 보도. 실제 유료 고객 수·이용량·계약액·매출·현금 회수는 구분")
            elif stage and stage[0] == "openai_frontline":
                lines.append("• <b>공급 단계</b>: 9월 핵심시설 방어조직에 Daybreak 접근권·교육·기술 지원을 보조하겠다는 약속. 집행액·유료 고객 계약·매출 발생과 구분")
            elif stage and stage[0] == "openai_revenue_exec":
                lines.append("• <b>인사</b>: 8월 Wiz 출신 달리 라이치가 데니스 드레서를 대신해 영업 총괄. 인사 이동을 신규 수주로 판단하지 않음")
            elif stage and stage[0] == "openai_superapp":
                lines.append("• <b>제품</b>: ChatGPT·Codex 개발조직 통합 및 데스크톱 결합·Dots 확대 보도. 모든 별도 제품이 종료됐다는 뜻은 아님")
            elif stage and stage[0] == "openai_safety_astra":
                lines.append("• <b>출시</b>: 9월 보류 대상은 GPT-6.1 Astra 해당 버전이며 GPT-6 Astra 전체가 아님. 승인 범위·행동 보고의 안전성 기준 검증이 선행 조건")
            else:
                lines.append("• <b>기존 보도</b>: 제품 개발 작업 약 25%를 수주간 중단하고 내부 보안 강화에 인력 재배치. 전체 연구개발비 25% 삭감으로 해석 금지")
            lines.append("• <b>다음 확인</b>: 고객 실명·실제 유료 계약·매출·토큰 과금·제품 배포·안전성 검증·접근 승인·모델 출시 보류 해제")
        elif rep["category"] in (
            "과기정통부 금융권 해킹 24시간 비상대응·위협공유",
            "금융위 금융권 580개사 점검·사고집계·보안규제 단계",
        ):
            stage = korean_finance_cyber_stage(rep)
            labels = {
                "emergency_24h_20261004": "10월 4일 KISC 24시간 비상대응 가동",
                "ciso_28000_advice_20261004": "10월 4일 CISO 신고기업 약 2만8천곳에 보안점검 권고 발송",
                "ctas_5900_two_shares_20261007": "10월 7일까지 약 5,900개 참여기업에 공격자 IP 두 차례 공유",
                "checklist_555_130_20261014": "10월 14일 555개사 점검·130개사 일부 미흡 확인",
                "inspection_580_20261105": "11월 5일 금융권 약 580개사 전수점검 발표",
                "incidents_37_40_473k_20261105": "11월 3일 기준 37개사·40건 침해·정보유출 약 47만3천건",
                "deadlines_1130_1231_20261105": "등재 시스템 11월 30일·미등재 시스템 12월 31일 점검 목표",
                "first_pilot_plan_20261105": "12월 공동 해킹 관제 시범운영·2027년 1분기 확대 계획",
                "twice_yearly_plan_20261105": "금융권 취약점 검사 연 1회에서 2회 이상 확대 추진",
                "guideline_q1_plan_20261105": "2027년 1분기 보안 내부통제 지침 마련 계획",
                "network_tf_plan_20261105": "11월 금융권 망분리 규제 개편 TF 구성·2027년 1분기 새 보안체계 계획",
                "network_reform_tf_launched_reported": "금융권 망분리 규제 개편 TF 실제 출범 보도",
                "network_separation_reform_adopted_reported": "망분리 규제 개정안 최종 확정·시행 보도",
                "emergency_ended_reported": "24시간 비상대응 종료 보도",
                "emergency_escalated_reported": "비상대응 단계 격상 보도",
                "ip_blocking_completed_reported": "악성 IP 차단 완료 보도",
                "registered_inspection_completed_reported": "등재 시스템 점검 완료 보도",
                "unregistered_inspection_completed_reported": "미등재 시스템 점검 완료 보도",
                "all_inspections_completed_reported": "금융권 전체 전수점검 완료 보도",
                "internal_guideline_issued_reported": "보안 내부통제 최종 지침 발표 보도",
                "twice_yearly_rule_adopted_reported": "연 2회 의무 점검 규정 확정 보도",
                "first_pilot_live_reported": "금융권 공동 해킹 관제 시범운영 실제 개시 보도",
                "first_full_rollout_reported": "금융권 공동 해킹 관제 전면 운영 보도",
                "procurement_awarded_reported": "보안 점검·관제 신규 계약 체결 보도",
            }
            label = labels.get(stage[1],"추가 검증 필요") if stage else "추가 검증 필요"
            lines.append(f"• <b>확인 단계</b>: {html.escape(label)} · 과거 발표·계획·계약·완료 구분")
            if stage and stage[0]=="msit_finance_2026":
                lines.append("• <b>기존 기준</b>: 10월 4일 KISC 24시간 대응과 주요 기업 홈페이지 감시·침해대응 인력 보강·비상출동조 상시 대기. CISO 신고기업 약 2만8천곳에는 권고 메일만 발송")
                lines.append("• <b>위협정보</b>: C-TAS 약 5,900개 회원사에 공격자 IP 정보 공유. 클라우드 사업자에 차단 요청한 사실과 실제 전면 차단 완료를 구분")
            else:
                lines.append("• <b>현재 기준</b>: 11월 5일 금융위 약 580개사 전수점검 발표. 11월 3일 기준 37개사 40건 침해, 정보유출 약 47만3천건, 관리자금 탈취 약 10억원")
                lines.append("• <b>일정</b>: 등재된 외부접점 11월 30일, 미등재 시스템·내부통제 12월 31일 점검 목표. FIRST 관제 12월 시범·2027년 1분기 확대는 계획")
                lines.append("• <b>비교</b>: 10월 14일 555개 체크리스트 점검·130개사 미흡과 11월 5일 약 580개사 전수점검은 범위가 달라 25곳을 신규 피해로 해석 금지")
                lines.append("• <b>제도 개선</b>: 망분리 규제 개편 TF와 제로트러스트·AI 보안 적용은 계획 단계. 최종 규정·실제 시행·특정 업체 수주와 별도")
            lines.append("• <b>후속 확인</b>: 점검 완료·재점검·취약점 수정률·공식 규정 시행·실제 유료 보안계약·사업자·계약금액")
        elif rep["category"] in (
            "연준 은행 사이버보안 감독·금융사기 대응 단계",
            "미국 OCC 지니어스법 최종 규정·시행 단계",
            "미국 OCC 은행 사이버보안 감독 점검 체계",
            "미국 대통령 사기·금융사기 대응 실무그룹 후속조치",
            "연준 지니어스법 스테이블코인 시행규정 단계",
            "연준 지역은행 외부업체 위험관리 지침 단계",
        ):
            stage = fed_bank_security_stage(rep)
            labels = {
                "remarks_20261106": "11월 6일 보우먼 은행 사이버보안·사기 대응 발언",
                "final_rule_20261021": "10월 21일 OCC 지니어스법 최종 규정 확정",
                "rule_in_effect_reported": "OCC 최종 규정 실제 시행 확인 보도",
                "final_rule_amended_reported": "OCC 지니어스법 최종 규정 변경 보도",
                "reference_update_20260921": "9월 21일 OCC 은행 보안 검사 참고체계 정비",
                "new_examination_rules_reported": "OCC 신규 사이버보안 의무 점검 규정 발표 보도",
                "two_meetings_reported_20261001": "10월 1일 기준 대통령 사기·금융사기 대응 실무그룹 2회 회의 개최 확인",
                "third_meeting_reported": "대통령 사기 대응 실무그룹 3차 회의 개최 보도",
                "joint_recommendations_issued_reported": "범정부 사기대응 공동 권고안 발표 보도",
                "fraud_taskforce_formally_launched_reported": "범정부 사기 대응 전담조직 공식 출범 보도",
                "new_mandatory_cyber_rule_reported": "은행 사이버보안 의무 규정의 신규 확정 보도",
                "proposal_20260924": "9월 24일 지니어스법 세부 규정안 공개·의견수렴",
                "final_rule_adopted_reported": "지니어스법 세부 시행규정 최종 확정 보도",
                "consultation_extended_reported": "지니어스법 공개 의견수렴 기한 변경 보도",
                "proposal_20260911": "9월 11일 제3자 위험관리 지침 개정 제안",
                "final_guidance_issued_reported": "제3자 위험관리 최종 감독지침 공개 보도",
                "specific_enforcement_reported": "특정 외부업체 위험관리 제재 발표 보도",
            }
            detail = labels.get(stage[1], "후속 사실 확인 필요") if stage else "추가 확인"
            lines.append(f"• <b>확인 단계</b>: {html.escape(detail)} · 감독 우선순위와 의무 규정 시행은 구분")
            if stage and stage[0] == "fed_bowman_cyber":
                lines.append("• <b>발언 기준</b>: 은행권 사이버보안·AI 악용·송금사기 대응과 감독상시검사 강조. FTC·FCC·사법기관과 협의하되 독립된 새로운 의무 규정·정부 발주가 확정된 것은 아님")
                lines.append("• <b>기존 협력</b>: 대통령 사기·금융사기 대응 실무그룹은 10월 1일 보우먼 공개 대담에서 이미 두 차례 회의 개최가 확인됨. FOMC가 새로 조직한 기구가 아님")
            elif stage and stage[0] == "occ_genius":
                lines.append("• <b>관할·시점</b>: OCC 관할 지급형 스테이블코인 발행사 대상 최종 시행규정은 2026년 10월 21일 확정, 2027년 1월 18일 시행. 연준 별도 제안과 구분")
                lines.append("• <b>후속 확인</b>: OCC 관할 법인 승인·발행·준비자산·보고·검사 의무, 추후 최종 규정 변경·실제 시행")
            elif stage and stage[0] == "occ_cyber_work_program":
                lines.append("• <b>확정 상태</b>: OCC의 9월 21일 은행 보안 검사 참고체계 개정은 검사 절차 추가·새 규제 의무 부과가 아니라고 명시")
                lines.append("• <b>후속 확인</b>: 실제 새로운 의무 검사규정·감독 조치·은행의 신규 보안 예산·유료 계약")
            elif stage and stage[0] == "fed_fraud_group":
                lines.append("• <b>기존 확인</b>: 보우먼은 10월 1일 공개 대담에서 베선트 재무장관·법무장관·워시 연준 의장 등이 참여한 2차 회의를 설명. 그 자체는 새로운 11월 6일 출범이 아님")
                lines.append("• <b>다음 확인</b>: 추가 회의 개최·공식 권고안·은행 보안 지침·실제 제재·정부 및 금융기관의 유료 보안사업 발주")
            elif stage and stage[0] == "fed_genius":
                lines.append("• <b>규정 상태</b>: 지급형 스테이블코인 준비자산·자본·위험관리·발행 승인 절차 제안. 2026년 11월 30일까지 의견수렴, 최종 확정·시행과 구분")
            else:
                lines.append("• <b>규정 상태</b>: 9월 11일 제3자 위험관리 개정안과 지역은행용 가이드 제안. 비구속 감독지침 제안으로 모든 외부업체의 신규 법적 의무를 확정하지 않음")
            lines.append("• <b>후속 확인</b>: 실제 최종 규정·의견수렴 결과·감독검사 기준·은행 보안 투자·외부업체 계약·사기 손실 감소 및 유료 고객")
        elif rep["category"] in (
            "AWS Continuum AI 보안 취약점 수정 서비스 상용화",
            "아마존 AI 보안 토큰 수요 전망·실측 구분",
        ):
            stage = aws_security_stage(rep)
            stage_labels = {
                "developer_integrations_announced_20260805": "기존 개발도구 연동 계획(2026년 8월)",
                "ga_20261022": "코드 보안 서비스 정식 출시(2026년 10월)",
                "five_users_disclosed_20261029": "실제 이용 기업 5곳 공개(2026년 10월)",
                "outside_estimate_20pct_20261029": "향후 1~2년 보안 토큰 비중 20% 가능성에 대한 외부 추정 인용",
                "paid_contract_reported": "신규 유료 고객 계약 보도",
                "new_customers_disclosed_reported": "추가 이용 기업 공개 보도",
                "product_revenue_disclosed_reported": "개별 서비스 매출 공개 보도",
                "developer_integrations_live_reported": "개발도구 연동 정식 제공 보도",
                "autonomous_mode_live_reported": "자율 보안패치 적용 기능 정식 제공 보도",
                "measured_share_disclosed_reported": "보안 토큰 실제 사용 비중 측정치 공개 보도",
            }
            detail = stage_labels.get(stage[1], "추가 확인") if stage else "추가 확인"
            lines.append(f"• <b>새 확인 단계</b>: {html.escape(detail)} · 전망·출시·고객 사용·유료 매출을 구분")
            if stage and stage[0] == "amazon_security_tokens":
                lines.append("• <b>발언 기준</b>: 10월 29일 재시는 향후 1~2년 전체 AI 토큰 사용량 약 20%가 보안에 쓰일 수 있다는 제3자 추정을 인용. 아마존 확정 지침·현재 실측·매출 전망이 아님")
            else:
                lines.append("• <b>현재 상용화</b>: 10월 22일 코드 취약점 탐지·수정 서비스 정식 출시. 캐피털원·IBM·Infor·Luminate·Robinhood 이용 사례는 공개됐으나 개별 계약금액 미확인")
                lines.append("• <b>실행 통제</b>: 초기 수정안에는 사람 승인 필요. Claude Code·Codex·Kiro 연동 계획과 완전 자율 패치 운영은 별도 출시 확인 필요")
                lines.append("• <b>수익 구조</b>: 보호 코드 줄 수 기반 월간 기본료와 인공지능 보안 작업량 기반 사용료. 유료 계약·고객별 사용량·반복매출 확인 필요")
            lines.append("• <b>후속 확인</b>: 실제 보안 토큰 비율·유료 신규 고객·독립 매출·개발 도구 통합 정식 개시·자동수정 승인·오탐·되돌리기·패치 장애")
        elif rep["category"] in (
            "민간 기반시설 172개 보안 점검·조달 단계",
            "파이오링크 관리형 탐지·대응 상용화 단계",
            "파이오링크 PHP 보안 점검 사업화 단계",
            "이스트시큐리티 PHP 점검 도구·유료 전환 단계",
            "SGA솔루션즈 PHP 가상패치 사업화 단계",
            "엑스게이트 PHP 방화벽 수주 검증 단계",
        ):
            stage = php_business_event_stage(rep)
            lines.append(f"• <b>새 진행 단계</b>: {html.escape(stage[1] if stage else '확인 필요')} · 시장 테마·무료 점검·유료 계약 구분")
            if stage and stage[0] == "infra172":
                lines.append("• <b>기존 기준선</b>: 111개 기관·약 172개 민간 기반시설 점검. 연말 완료 목표, 신규 발주예산·낙찰사는 아직 확인되지 않음")
            elif stage and stage[0] == "piolink_mdr":
                lines.append("• <b>기존 기준선</b>: 다중 제조사 단말 탐지·대응을 결합한 관리형 탐지·대응 사업 확대. 추가 유료 고객·계약금액·정기 갱신은 미확인")
            elif stage and stage[0] == "estsecurity_php":
                lines.append("• <b>기존 기준선</b>: PHP2Shell 무료 점검 도구 공개. 서버·원격·컨테이너·이미지 4가지 검사 지원. 무료 배포를 매출로 계산하지 않음")
            else:
                lines.append("• <b>기존 기준선</b>: PHP 보안 테마 반응·무료 점검·임시 패치 지원과 신규 유료 공급계약은 별개")
            lines.append("• <b>수익 확인</b>: 계약고객·원화 계약액·검수·구독료·관리형 관제 월 과금·장기 유지보수 계약·갱신률")
        elif rep["category"] in (
            "지니언스 AI 보안 운영 자동화·사업화 단계",
            "케이사인 충전 인프라 AI 취약점 검사·사업화 단계",
            "샌즈랩·네이버클라우드 보안 특화 AI 사업화 단계",
        ):
            stage = tracked_policy_event_stage(rep)
            labels = {
                "paid_customer_contract_reported": "유료 고객 공급계약 보도",
                "customer_pilot_reported": "고객 실증·유료 검증 보도",
                "production_live_reported": "고객 현장 상용 운영 개시 보도",
            }
            detail = labels.get(stage[1], "과거 공개 사업 재확인") if stage else "사업 단계 추가 검증"
            lines.append(f"• <b>신규 단계</b>: {html.escape(detail)} · 공급계약 원문과 실제 매출을 별도 확인")
            if stage and stage[0] == "genians_nexus":
                lines.append("• <b>기존 기준선</b>: 2026년 9월 16일 Nexus Framework 개발 완료·GISEC 공개. 종전 NAC·EDR 유료 매출을 새 플랫폼 신규 매출로 오인 금지")
            elif stage and stage[0] == "ksign_evsec":
                lines.append("• <b>기존 기준선</b>: 2026년 10월 20일 충전 인프라 취약점 분석 솔루션 시연 발표. 시연은 유료 계약 아님")
            else:
                lines.append("• <b>기존 기준선</b>: 2026년 9월 3일 네이버클라우드 AI 보안 컨소시엄 선정. 샌즈랩은 케이사인 종속회사이나 케이사인 본체 직접 계약과 구분")
            lines.append("• <b>실적 확인</b>: 개별 고객·계약액·검수·유료 운영 대수·유지보수·사용권 갱신·현금 회수·재계약 여부")
        elif rep["category"] == "국내 PHP 보안위기 대응·정책 단계":
            stage = tracked_policy_event_stage(rep)
            labels = {
                "warning_elevated_reported": "사이버위기 경보 경계 상향 보도",
                "critical_elevated_reported": "사이버위기 경보 심각 상향 보도",
                "warning_lowered_reported": "사이버위기 경보 하향 보도",
                "warning_lifted_reported": "사이버위기 경보 해제 보도",
                "mandatory_remediation_reported": "보안 점검·수정 의무화 보도",
                "comprehensive_plan_released_reported": "범부처 종합대책 발표 보도",
                "funding_announced_reported": "PHP 취약점 대응 예산 편성 보도",
            }
            detail = labels.get(stage[1], "정부 추가 대응") if stage else "정부 추가 대응"
            lines.append(f"• <b>신규 정책 단계</b>: {html.escape(detail)} · 공식 정부 문서의 실제 시행 여부 별도 검증")
            lines.append("• <b>기존 기준선</b>: 10월 22일 관심→주의, 10월 23일 종합대책 검토 발언은 재발송하지 않음")
            lines.append("• <b>다음 확인</b>: 과기정통부·KISA 공식 경보·법적 의무·대상·기한·예산·조달·실제 침해 규모")
        elif rep["category"] == "CrowdStrike–NVIDIA AI 에이전트 보안 통합 단계":
            stage = tracked_policy_event_stage(rep)
            labels = {
                "integration_announced": "협력 확대 공식 발표",
                "openshell_available_reported": "OpenShell 정식 연동 출시 보도",
                "sentry_live_reported": "Sentry 반도체 연동 완료 보도",
                "paid_customer_reported": "유료 기업고객 계약 보도",
                "integration_ended_reported": "협력 종료 보도",
            }
            detail = labels.get(stage[1], "추가 검증") if stage else "추가 검증"
            lines.append(f"• <b>신규 단계</b>: {html.escape(detail)} · 당사자 공식 발표와 미래 계획을 분리")
            lines.append("• <b>기술 단계</b>: Falcon Guardian의 NVIDIA OpenShell 통합은 진행 중. NVIDIA Sentry·BlueField-4 반도체 정책 강제 연동은 계획 단계이며 고객 현장 가동 확정 아님")
            lines.append("• <b>수익구조</b>: 소프트웨어 사용권·유료 기업고객·반복 갱신과 추가 DPU 출하가 실제 확인될 때만 증분 매출로 집계. 계약금액·유료 고객 수·양산 물량 미공개")
            lines.append("• <b>다음 확인</b>: OpenShell 정식 출시·Sentry 실장·고객 승인·실제 보안 차단·유료계약·신규 출하·유지보수·오탐·성능 비용")
        elif rep["category"] == "Cohere–AISLE AI 보안 인수·상용화 단계":
            milestone = tracked_policy_event_stage(rep)
            detail = milestone[1].replace("_", " ") if milestone else "추가 검증"
            verification = "당사자 공식 발표" if rep.get("official") else "신뢰보도 · 공식 발표와 별도 검증"
            lines.append(f"• <b>신규 단계</b>: {html.escape(detail)} · {verification}")
            lines.append("• <b>기준선</b>: 2026년 10월 15일 Cohere·AISLE 인수 의향서 체결. 본계약·인수 종결 아님, 거래금액 미공개")
            lines.append("• <b>기술·매출</b>: AISLE의 취약점 발견·악용 가능성 검증·자동수정·MCP 연동·패키지 방화벽과 Cohere North의 기업용 보안 운영을 구분. 유료 계약·반복매출은 개별 확인 필요")
            lines.append("• <b>다음 확인</b>: 본계약·인수 완료·거래금액·고객 검증·실제 배치·유료 사용권·구독 갱신·품질·오탐 및 접근권한 위험")
        elif rep["category"] == "SoftBank–Allied Universal 물리보안·로봇 인수 단계":
            stage = tracked_policy_event_stage(rep)
            detail = stage[1].replace("_", " ") if stage else "추가 검증"
            lines.append(f"• <b>신규 단계</b>: {html.escape(detail)} · 신뢰보도 단계이며 당사자 공식 확정과 구분")
            lines.append("• <b>사업 구조</b>: 기존 Allied Universal의 데이터센터 현장 경비·출입통제·원격관제 및 로봇 서비스를 인수 협상과 분리. 미체결 거래를 연결매출로 인정하지 않음")
            lines.append("• <b>다음 확인</b>: 본계약·차입과 승계부채·반독점 승인·거래종결·실제 로봇 배치·보안 인력 비용·반복 계약")
        elif rep["category"] == "FTC 프런티어 AI 소비자보호 조사·집행 단계":
            stage = tracked_policy_event_stage(rep)
            detail = stage[1].replace("_", " ") if stage else "추가 검증"
            lines.append(f"• <b>신규 단계</b>: {html.escape(detail)} · 보도 단계이며 공식 FTC 처분과 구분")
            lines.append("• <b>법적 구분</b>: 민사 소환장·자료 제출 요구는 위법 확정·모델 출시 중단·과징금 부과가 아님")
            lines.append("• <b>다음 확인</b>: FTC 사건번호·공식 소장·청문회·명령·합의·제재금·회사 대응·영업 영향")
        elif rep["category"] == "Anthropic 프런티어 AI 안전법안 입법 단계":
            stage = tracked_policy_event_stage(rep)
            detail = stage[1].replace("_", " ") if stage else "추가 검증"
            lines.append(f"• <b>신규 단계</b>: {html.escape(detail)} · 보도 단계. 의회 법안번호·공식 발의·입법 및 시행과 분리")
            lines.append("• <b>기존 초안</b>: 10월 16일 Politico 보도상 중대한 피해 기준·독립 평가·평가 후 72시간 이내 통지 제안. 확정 법률 아님")
            lines.append("• <b>다음 확인</b>: Anthropic 초안 전문·의회 공식 법안번호·소관 위원회·찬반·통과·시행일·규제기관 권한")
        elif rep["category"] == "OpenAI–Trail of Bits 인수·계약 단계":
            lines.append("• <b>계약 검증</b>: 초기 협상·독점 협상·언론의 계약 보도·발행사 본계약·거래종결·협상 결렬을 단계별로 분리. 공식 발표 없으면 계약 확정으로 표기 금지")
            lines.append("• <b>매출 경로</b>: 기존 Patch the Planet 공동 프로젝트와 향후 인수 후 유료 보안검사·취약점 검증·수정 서비스 수익을 구분. 인수가격·계약금액은 직접 확인된 경우에만 표시")
        elif rep["category"] == "OpenAI–Trail of Bits 취약점 수정 사업화":
            lines.append("• <b>의미</b>: 공동 무료 연구·오픈소스 지원과 실제 유료 사용권·보안 검증·유지보수·고객 계약을 구분")
        elif rep["category"] == "미국 AI 사고 신고·시정 요구 발표":
            lines.append("• <b>현재 단계</b>: 백악관 Super Intelligence Force 발언·요구 보도. 법률·최종 규정 성문화 여부는 별도 확인")
            lines.append("• <b>다음 확인</b>: 사고 유형·신고 대상·기한·수신 기관·정부 공식 고시·집행 근거·벌칙·실제 시정조치")
        elif rep["category"] == "Anthropic 핵심 기반시설·오픈소스 방어 사업":
            lines.append("• <b>의미</b>: 핵심 기반시설 방어 프로그램(CIDP)의 실제 참여기관·현장 적용과 OSS Scanner의 무료 보안검사 채택량을 추적. 무료 서비스·연구지원과 확인된 유료 계약·반복매출을 구분")
        elif rep["category"] == "프런티어 AI 국가안보·정책 핵심인사 이동":
            lines.append("• <b>의미</b>: 정부의 AI·사이버·정보기관 정책 설계자가 프런티어 AI 기업의 국가안보 조직으로 이동해 규제 대응·정부 사전검토·사이버 전략과 기업 의사결정의 연결이 강화되는지 확인")
        elif rep["category"] == "백악관 Super Intelligence 정책·법제화":
            lines.append("• <b>의미</b>: Super Intelligence 공식 정의·연방 후속조치·입법 문구가 바뀌어 자율 안전협약이 실제 법·규제 체계로 이동하는지 확인")
        elif rep["category"] == "프런티어 AI 공동 서약·서명기업 변화":
            lines.append("• <b>의미</b>: 자율 서약의 참여 범위가 넓어지거나 축소되는지, 특정 기업의 가입·탈퇴가 공동 안전기준의 사실상 적용 범위를 바꾸는지 확인")
        elif rep["category"] == "공동 안전표준·모범사례":
            lines.append("• <b>의미</b>: 선언적 원칙이 실제 공통 기술표준·평가항목·운영절차로 구체화되는 첫 전환점인지 확인")
        elif rep["category"] == "외부감사 규격·감사기관":
            lines.append("• <b>의미</b>: 감사기관 자격·접근권·주기·범위가 정해져 반복 감사시장과 실제 기업 준수비용으로 연결되는지 확인")
        elif rep["category"] == "독립 이사회·감독위원회":
            lines.append("• <b>의미</b>: 독립 감독기구가 실제 설치되고 감사결과·학습·배포 중단 권한을 행사하는지 확인")
        elif rep["category"] == "자율서약→법·조달·보험 성문화":
            lines.append("• <b>의미</b>: 자율 원칙이 법률·규정·연방조달·보험·인증 조건으로 바뀌어 강제 지출과 준수비용을 만드는지 확인")
        elif rep["category"] == "파트너→유료고객·운영전환":
            lines.append("• <b>의미</b>: 단순 생태계 참여가 실제 상용 배포·본계약·유료고객으로 전환됐는지 확인")
        elif rep["category"] == "OpenShell 실사용·채택 지표":
            lines.append("• <b>의미</b>: 발표·GitHub 관심도가 아니라 실제 샌드박스 사용량·실패율·차단량·프로바이더 믹스로 기업 채택을 확인")
        elif rep["category"] == "Sentry SKU·가격·라이선스":
            lines.append("• <b>의미</b>: Sentry가 BlueField 부가 기능에 머무는지, 별도 SKU·라이선스·구독매출로 독립 수익화되는지 확인")
        elif rep["category"] == "BlueField 증분 장착·DPU 수익화":
            lines.append("• <b>의미</b>: Rubin NVL72 기본 BlueField-4 물량은 기준선으로 제외하고, 비-NVIDIA·기존 서버의 추가 장착만 증분 DPU 수요로 확인")
        elif rep["category"] == "OpenShell 기본내장·지원 확대":
            lines.append("• <b>의미</b>: OpenShell이 선택 설치를 넘어 주요 에이전트·기업 플랫폼의 기본 런타임으로 굳어지는지 확인")
        elif rep["category"] == "하드웨어 격리 의무·조달":
            lines.append("• <b>의미</b>: 금융·공공·의료 조달·보험·인증에서 하드웨어 격리가 사실상 필수요건이 되는지 확인")
        elif rep["category"] == "에이전트 안전 런타임·신뢰 플랫폼":
            lines.append("• <b>의미</b>: OpenShell·Open Agent Safety Platform이 기업 표준 런타임으로 채택되고 유료 지원·GPU/AI Enterprise 매출로 연결되는지 확인")
        elif rep["category"] in ("AI 보안 제품·ARR·유료계약","24시간 보안추론·SOC 자동화"):
            lines.append("• <b>의미</b>: 제품 출시가 ARR·유료고객·반복 추론매출로 실제 연결되는지 확인")
        elif rep["category"] in ("예산·GPU·국책사업","실증·중간평가·조달"):
            lines.append("• <b>의미</b>: 실제 자금·현장 적용·매출 연결 여부를 우선 확인")
        else:
            lines.append("• <b>의미</b>: 안전 요구가 자율 권고에서 공통 기준·의무 기준으로 이동하는지 확인")

        sources = []
        official = False
        for item in cluster:
            label = source_label(item.get("source",""))
            if label not in [x[0] for x in sources]:
                sources.append((label,item.get("url","")))
            official = official or bool(item.get("official"))
        level = "공식 원천 포함" if official else (f"복수 출처 {len(sources)}곳" if len(sources)>=2 else "신뢰보도 1건")
        lines.append(f"• <b>확인</b>: {html.escape(level)}")
        links = [
            f'<a href="{html.escape(url,quote=True)}">{html.escape(label)}</a>'
            for label,url in sources[:4] if url
        ]
        if links:
            lines.append("🔗 " + " · ".join(links))
    lines += ["", "<b>다음 확인</b>: 프런티어 AI 기업의 ONCD·OSTP·NSA·국방부 출신 핵심인사 영입 및 직무범위 · 공동서약 서명기업 가입·탈퇴 · 첫 공동 안전표준·모범사례 · 외부감사기관 자격/접근권/주기/범위 · 독립 이사회·감독위원회 설치 · 법률·규정·연방조달·보험·인증 성문화 · Safety Case 실제 학습 승인 · 파트너→유료고객 전환 · OpenShell/Sentry/BlueField 실사용·수익화"]
    return title, "\n".join(lines)


def prune_seen(seen: dict, now: dt.datetime) -> dict:
    cutoff = now - dt.timedelta(days=SEEN_RETENTION_DAYS)
    out = {}
    for k,v in seen.items():
        stamp = v.get("first_seen_at") or v.get("published_at")
        try:
            when = dt.datetime.fromisoformat(str(stamp).replace("Z","+00:00")).astimezone(UTC)
        except Exception:
            when = now
        if when >= cutoff:
            out[k] = v
    return out


def news_scan_over_budget(started: float, current: float) -> bool:
    return current - started >= GOOGLE_NEWS_SCAN_BUDGET_SECONDS


def main() -> int:
    for p in (ALERT_TITLE, ALERT_BODY, CONFIRMED_PATH):
        p.unlink(missing_ok=True)

    now = dt.datetime.now(UTC)
    state = load_state()
    held_delivery = blocked_records()
    write_manifest([])
    held_count = 0
    raw: list[dict] = []
    errors: list[str] = []
    google_news_failed_queries: list[str] = []
    google_news_success_count = 0

    news_scan_started = time.monotonic()
    for index, query in enumerate(NEWS_QUERIES):
        if news_scan_over_budget(news_scan_started, time.monotonic()):
            skipped = NEWS_QUERIES[index:]
            google_news_failed_queries.extend(skipped)
            errors.append(
                f"Google News RSS 조회 시간 한도 초과: {len(skipped)}개 미조회; "
                "공식 발표 없음으로 판정 금지, 다음 정기 실행에서 재조회"
            )
            break
        try:
            fetched = parse_google_news(query, now)
            google_news_success_count += 1
            raw.extend(fetched)
            if ("SoftBank" in query and "Allied Universal" in query) or (
                "Anthropic" in query and ("AI safety bill" in query or ("frontier AI" in query and "bill" in query))
            ):
                relevant = sum(bool(tracked_policy_event_stage(item)) for item in fetched)
                print(f"ai_policy_new_topic_feed total={len(fetched)} relevant={relevant}")
        except Exception as exc:
            google_news_failed_queries.append(query)
            errors.append(f"Google News 실패: {query[:55]} / {type(exc).__name__}: {exc}")

    # A verified same-day press report absent from the two successful
    # post-publication state snapshots. Re-enter the normal delivery gate;
    # no direct Telegram send and no artificial delivery checkpoint.
    # Expire this manual recovery input after the existing news lookback.
    for row in kr_finance_security_recent_references(now):
        raw.append(row)
    raw.extend(qsec_recent_references(now))
    raw.extend(qsec_ext_recent_references(now))
    qsec_dec_raw, qsec_dec_health = qsec_dec_items(now,state.get("tracked_policy_event_stages") or {},errors)
    raw.extend(qsec_dec_raw)
    finance_raw,finance_health=qsec_finance_items(now,state.get("tracked_policy_event_stages") or {},errors)
    raw.extend(finance_raw)
    migration_raw,migration_health=pqc_migration.collect(now,state.get("tracked_policy_event_stages") or {},fetch_bytes,errors,MAX_AGE_HOURS)
    raw.extend(migration_raw)
    raw.extend(cyber_market_reference(now))
    nvd_monthly, nvd_rows = nvd_monthly_collect(now, state.get("nvd_cve_monthly") or {}, errors)
    raw.extend(nvd_rows)
    # Refresh aggregate evidence at most once per successful closed UTC day.
    nvd_monthly["rolling60"]=cyber_rolling_collect(now,(state.get("nvd_cve_monthly") or {}).get("rolling60") or {},errors)
    qsec_research_direct, qsec_research_health = qsec_ext_direct_items(now, errors)
    raw.extend(qsec_research_direct)
    qsec_direct, qsec_feed_success = qsec_kisa_items(now, errors)
    raw.extend(qsec_direct)

    # Dated primary and independent references. The already-known historical
    # milestones are seeded in POLICY_EVENT_BASELINES and are never replayed.
    raw.extend([
        {"kind": "news", "query": "verified OpenAI cyber business historical reference", "title": "To Strengthen OpenAI, Brockman Goes Full Management Mode with cybersecurity bigger than coding", "description": "2026-11-17 interview: Brockman operational remit spans compute, sales, marketing and product; cyber already substantial revenue but no disclosed number; prediction cyber will outgrow coding.", "source": "The Information", "publisher_url": "https://www.theinformation.com/", "url": "https://www.theinformation.com/articles/brockman-pushes-openai-toward-cybersecurity-and-showdown-ai-safety", "published_at": None},
        {"kind": "official", "query": "verified OpenAI cyber business historical reference", "title": "OpenAI GPT-6 Cyber approved Daybreak Red model release November 5 2026", "description": "2026-11-05 official model announcement: ExploitGym 32.1 percent GPT-5.6 Cyber to 48.5 percent GPT-6 Cyber; 948 Linux privilege escalation exploits and 81 Firefox high severity findings; restricted vetted access; scope compliance evaluations.", "source": "OpenAI", "publisher_url": "https://openai.com/", "url": "https://openai.com/index/introducing-gpt-6-cyber/", "published_at": None},
        {"kind": "news", "query": "verified OpenAI cyber business historical reference", "title": "OpenAI Daybreak thousands of organizations use cybersecurity tools including Cloudflare Cisco IBM", "description": "2026-11-17 The Information reports token-based billing, thousands of organizations accessing tools; actual paid subset and recognized revenue undisclosed.", "source": "The Information", "publisher_url": "https://www.theinformation.com/", "url": "https://www.theinformation.com/articles/brockman-pushes-openai-toward-cybersecurity-and-showdown-ai-safety", "published_at": None},
        {"kind": "official", "query": "verified OpenAI cyber business historical reference", "title": "OpenAI Daybreak cybersecurity program started May 2026", "description": "Defensive Blue and authorized offensive Red access, verified applicants and usage controls. No universal public access to Cyber models.", "source": "OpenAI", "publisher_url": "https://openai.com/", "url": "https://openai.com/daybreak/", "published_at": None},
        {"kind": "official", "query": "verified OpenAI cyber business historical reference", "title": "OpenAI Daybreak for Frontline Defenders subsidized access announced September 2026", "description": "2026-09-03 official commitment of USD 1 billion subsidized access, training, technical support and partner services for frontline defenders; commitment is not already disbursed revenue.", "source": "OpenAI", "publisher_url": "https://openai.com/", "url": "https://openai.com/index/daybreak-for-frontline-defenders/", "published_at": None},
        {"kind": "official", "query": "verified OpenAI cyber business historical reference", "title": "OpenAI appoints Dali Rajic as chief revenue officer from Wiz August 13 2026", "description": "2026-08-13 issuer appointment replaced Denise Dresser, formerly Wiz president COO; appointment not signed cyber supply contract.", "source": "OpenAI", "publisher_url": "https://openai.com/", "url": "https://openai.com/index/dali-rajic-chief-revenue-officer/", "published_at": None},
        {"kind": "news", "query": "verified OpenAI cyber business historical reference", "title": "OpenAI ChatGPT Codex teams merged and Dots integrated into superapp strategy", "description": "2026-11-17 The Information reports combined product teams and desktop Codex integration, with Dots; not all independent apps discontinued.", "source": "The Information", "publisher_url": "https://www.theinformation.com/", "url": "https://www.theinformation.com/articles/brockman-pushes-openai-toward-cybersecurity-and-showdown-ai-safety", "published_at": None},
        {"kind": "news", "query": "verified OpenAI cyber business historical reference", "title": "OpenAI shelves GPT-6.1 Astra model release September 28 2026 on safety", "description": "Safety alignment scope and truthful reporting concerns: held release of GPT-6.1 Astra specifically, not all GPT-6 Astra.", "source": "Reuters", "publisher_url": "https://www.reuters.com/", "url": "https://www.reuters.com/business/openai-shelves-new-ai-model-after-internal-safety-tests-wsj-reports-2026-09-28/", "published_at": None},
        {"kind": "news", "query": "verified OpenAI cyber business historical reference", "title": "OpenAI product work 25% paused for weeks to strengthen security under Brockman", "description": "2026-11-17 The Information reported about a quarter of product development work paused for several weeks and engineers redeployed internally; not 25% of total R&D budget.", "source": "The Information", "publisher_url": "https://www.theinformation.com/", "url": "https://www.theinformation.com/articles/brockman-pushes-openai-toward-cybersecurity-and-showdown-ai-safety", "published_at": None},
    ])

    # Verified historical references: known stages are checkpoints, not fresh alerts.
    raw.extend([
        {"kind":"news", "query":"verified financial cyber policy reference", "title":"과학기술정보통신부 금융권 해킹 24시간 비상대응체계 가동", "description":"10월 4일 KISC 모니터링 강화·침해대응 인력 보강·출동조 상시 대기. 11월의 신규 가동이 아님", "source":"대한민국 정책브리핑", "publisher_url":"https://www.korea.kr/", "url":"https://www.korea.kr/news/policyNewsView.do?newsId=148973069", "published_at":"2026-10-04T10:00:00+00:00"},
        {"kind":"news", "query":"verified financial cyber policy reference", "title":"과기정통부 금융권 해킹 CISO 신고기업 약 2만8000곳 보안점검 권고 메일 발송", "description":"10월 4일 28000 CISO 등록기업에 자율 보안점검 권고 발송. 의무 점검이나 전 기업 점검 완료가 아님", "source":"대한민국 정책브리핑", "publisher_url":"https://www.korea.kr/", "url":"https://www.korea.kr/news/policyNewsView.do?newsId=148973069", "published_at":"2026-10-04T10:00:00+00:00"},
        {"kind":"news", "query":"verified financial cyber policy reference", "title":"과기정통부 KISA 금융권 공격자 IP C-TAS 5900개 참여기업에 두 차례 전파", "description":"10월 7일 확인된 10월 2일·5일 두차례 위협정보 공유. 클라우드 사업자에게 차단 요청. 모든 IP 차단 완료 확인 아님", "source":"아이뉴스24", "publisher_url":"https://www.inews24.com/", "url":"https://m.inews24.com/view/mrld/2012873", "published_at":"2026-10-07T09:34:00+00:00"},
        {"kind":"news", "query":"verified financial cyber policy reference", "title":"금융위원회 금융권 555개사 체크리스트 점검 130개사 일부 미흡사항 확인", "description":"10월 14일 555개사 결과. 11월 5일의 580개사 확대 전수점검과 다른 범위", "source":"금융위원회", "publisher_url":"https://www.fsc.go.kr/", "url":"https://www.fsc.go.kr/no010101/87927", "published_at":"2026-10-14T06:00:00+00:00"},
        {"kind":"news", "query":"verified financial cyber policy reference", "title":"금융위원회 금융권 약 580개사 외부접점 전수점검 추진 발표", "description":"11월 5일 약 580개사 외부접점·내부통제 점검 계획. 신규 외주계약 580건이나 이미 완료된 580건이 아님", "source":"금융위원회", "publisher_url":"https://www.fsc.go.kr/", "url":"https://www.fsc.go.kr/no010101/88086", "published_at":"2026-11-05T00:30:00+00:00"},
        {"kind":"news", "query":"verified financial cyber policy reference", "title":"금융위원회 금융권 37개사 침해사고 40건 정보유출 약 47만3000건 보고", "description":"11월 3일 기준 37개 금융회사 40건 침해, 47만3천건 정보유출, 회사 관리 자금 약 10억원 탈취. 개인 직접 자금 손실 미확인", "source":"금융위원회", "publisher_url":"https://www.fsc.go.kr/", "url":"https://www.fsc.go.kr/no010101/88086", "published_at":"2026-11-05T00:30:00+00:00"},
        {"kind":"news", "query":"verified financial cyber policy reference", "title":"금융위원회 금융권 외부접점 11월 30일 미등재 시스템 12월 31일 점검 목표", "description":"11월 5일 발표한 목표 기한. 11월 30일 등재 자산, 12월 31일 미등재 자산과 내부통제. 완료 확정 아님", "source":"금융위원회", "publisher_url":"https://www.fsc.go.kr/", "url":"https://www.fsc.go.kr/no010101/88086", "published_at":"2026-11-05T00:30:00+00:00"},
        {"kind":"news", "query":"verified financial cyber policy reference", "title":"금융위원회 금융권 FIRST 공동 해킹 관제 12월 시범 2027년 1분기 확대 계획", "description":"11월 5일 금융권 위협정보 공유 고도화 계획. 12월 2026 시범운영, 2027년 1분기 확대 목표", "source":"금융위원회", "publisher_url":"https://www.fsc.go.kr/", "url":"https://www.fsc.go.kr/no010101/88086", "published_at":"2026-11-05T00:30:00+00:00"},
        {"kind":"news", "query":"verified financial cyber policy reference", "title":"금융위원회 금융권 취약점 평가 연 2회 이상 의무화 추진", "description":"11월 5일 대형 금융회사부터 기존 연 1회에서 연 2회 이상으로 바꾸는 규정개정 추진. 시행 완료 아님", "source":"금융위원회", "publisher_url":"https://www.fsc.go.kr/", "url":"https://www.fsc.go.kr/no010101/88086", "published_at":"2026-11-05T00:30:00+00:00"},
        {"kind":"news", "query":"verified financial cyber policy reference", "title":"금융위원회 금융권 보안 내부통제 가이드라인 2027년 1분기 마련 계획", "description":"11월 5일 발표한 후속 정책 목표. 최종 규정 발행 또는 시행 확인 전", "source":"금융위원회", "publisher_url":"https://www.fsc.go.kr/", "url":"https://www.fsc.go.kr/no010101/88086", "published_at":"2026-11-05T00:30:00+00:00"},
    ])

    raw.append({
        "kind":"official", "query":"FSC historical network separation task force plan",
        "title":"금융위원회 금융권 망분리 규제 전면해제 TF 11월 구성 2027년 1분기 방안 마련 계획",
        "description":"2026-11-05 announced planned network segregation policy review, zero-trust and AI security framework. No confirmed repeal and no finalized vendor award.",
        "source":"금융위원회", "publisher_url":"https://www.fsc.go.kr/",
        "url":"https://www.fsc.go.kr/no010101/88086",
        "published_at":"2026-11-05T00:30:00+00:00",
    })
    raw.append({
        "kind":"news", "query":"Bowman Oct 1 direct talk transcript",
        "title":"Michelle Bowman confirms President's Working Group on Scams and Fraud held two meetings",
        "description":"Atlantic Council October 1 public first-person transcript: the President's working group on scams and fraud held two roundtables, including Secretary Bessent, Attorney General and Fed Chairman Warsh. No newly created FOMC committee.",
        "source":"Atlantic Council", "publisher_url":"https://www.atlanticcouncil.org/",
        "url":"https://www.atlanticcouncil.org/event/federal-reserve-vice-chair-michelle-bowman-on-modernizing-financial-regulation/",
        "published_at":"2026-10-01T19:00:00+00:00",
    })
    raw.extend([
        {
            "kind":"official", "query":"OCC stablecoin final rule official baseline",
            "title":"OCC GENIUS Act final rule issued for payment stablecoin issuers",
            "description":"OCC October 21 2026 final rule covering reserves, custody, capital and risk management. Effective January 18 2027, not an already-live Fed rule.",
            "source":"Office of the Comptroller of the Currency", "publisher_url":"https://www.occ.treas.gov/",
            "url":"https://www.occ.treas.gov/news-issuances/bulletins/2026/bulletin-2026-50.html",
            "published_at":"2026-10-21T12:00:00+00:00",
        },
        {
            "kind":"official", "query":"OCC bank cyber framework official baseline",
            "title":"OCC Cybersecurity Supervision Work Program updated without new examination procedures",
            "description":"OCC September 21 2026: structural reference mapping to NIST CSF updated but no new examination procedures and no new bank regulatory expectations.",
            "source":"Office of the Comptroller of the Currency", "publisher_url":"https://www.occ.treas.gov/",
            "url":"https://www.occ.treas.gov/news-issuances/bulletins/2026/bulletin-2026-48.html",
            "published_at":"2026-09-21T12:00:00+00:00",
        },
    ])
    # Previously verified reference events: stage baselines prevent repeat alerts.
    raw.extend([
        {
            "kind":"news", "query":"ABA bank cyber supervision remarks reference",
            "title":"Fed Michelle Bowman says cybersecurity is top concern for bankers and fraud roundtables",
            "description":"2026-11-06 Mississippi Banking and Finance Symposium ABA report: Fed around-the-clock bank cyber and IT examinations, AI-enabled fraud, interagency cooperation; not a newly enacted cyber rule.",
            "source":"ABA Banking Journal",
            "publisher_url":"https://bankingjournal.aba.com/",
            "url":"https://bankingjournal.aba.com/2026/11/owen-bowman-discuss-bank-technology-adoption-fighting-fraud/",
            "published_at":"2026-11-06T17:15:00+00:00",
        },
        {
            "kind":"official", "query":"Fed GENIUS stablecoin proposed regulations",
            "title":"Federal Reserve GENIUS Act proposed stablecoin reserve and capital regulations",
            "description":"Federal Reserve September 24 2026 public comment proposal for Board-supervised payment stablecoin issuers, 2026-11-30 comment deadline; proposal not final regulation.",
            "source":"Federal Reserve Board", "publisher_url":"https://www.federalreserve.gov/",
            "url":"https://www.federalreserve.gov/newsevents/pressreleases/bcreg20260924a.htm",
            "published_at":"2026-09-24T18:30:00+00:00",
        },
        {
            "kind":"official", "query":"Fed third-party risk guidance proposal",
            "title":"Federal Reserve proposed third-party risk management guidance for community banks",
            "description":"Federal Reserve September 11 2026 interagency consultation and tailored community-bank proposed guide; nonbinding, not a final new obligation.",
            "source":"Federal Reserve Board", "publisher_url":"https://www.federalreserve.gov/",
            "url":"https://www.federalreserve.gov/newsevents/pressreleases/bcreg20260911a.htm",
            "published_at":"2026-09-11T14:00:00+00:00",
        },
    ])
    # Dated, separately verified reference milestones: never re-send old news.
    # These are baseline facts, not proof of contract value or actual token share.
    raw.extend([
        {
            "kind": "official", "query": "AWS Continuum October GA official",
            "title": "AWS Continuum code vulnerabilities now generally available October 22 2026",
            "description": "Issuer AWS: generally available security service discovers validates and remediates code vulnerabilities with human-approved fixes initially; no automatic unrestricted patch deployment.",
            "source": "Amazon Web Services", "publisher_url": "https://aws.amazon.com/",
            "url": "https://aws.amazon.com/about-aws/whats-new/2026/10/aws-continuum-for-code-vulnerabilities-is-now-generally-available/",
            "published_at": "2026-10-22T12:00:00+00:00",
        },
        {
            "kind": "official", "query": "AWS Continuum real user references",
            "title": "AWS Continuum Capital One IBM Infor Luminate Robinhood five users disclosed",
            "description": "Amazon 2026 Q3 earnings: five named organizations already use AWS Continuum; product-specific paid contracts and revenue undisclosed.",
            "source": "About Amazon", "publisher_url": "https://www.aboutamazon.com/",
            "url": "https://www.aboutamazon.com/news/company-news/aws-growth-ai-demand-q3-2026-earnings",
            "published_at": "2026-10-29T21:00:00+00:00",
        },
        {
            "kind": "news", "query": "Andy Jassy 20 percent cybersecurity token estimate",
            "title": "Andy Jassy cites some estimates 20% AI tokens for cybersecurity next 1-2 years",
            "description": "Amazon Q3 2026 call transcript: Jassy attributes 20 percent possible future total AI token use to unnamed observers; this is not measured current security traffic or Amazon financial guidance.",
            "source": "The Motley Fool", "publisher_url": "https://www.fool.com/",
            "url": "https://www.fool.com/earnings/call-transcripts/2026/10/30/amazon-amzn-q3-2026-earnings-call-transcript/",
            "published_at": "2026-10-29T21:00:00+00:00",
        },
    ])

    # Official CrowdStrike Oct-21 announcement, with stable stage dedup.
    raw.append({
        "kind": "official",
        "query": "CrowdStrike first-party Falcon Guardian OpenShell announcement",
        "title": "CrowdStrike and NVIDIA Expand AI Agent Security from Software to Silicon",
        "description": "Falcon Guardian integrating with NVIDIA OpenShell software; NVIDIA Sentry BlueField-4 in-silicon enforcement integration planned, not yet a production deployment or paid contract",
        "source": "CrowdStrike",
        "publisher_url": "https://ir.crowdstrike.com/",
        "url": "https://ir.crowdstrike.com/news-releases/news-release-details/crowdstrike-and-nvidia-expand-ai-agent-security-software-silicon",
        "published_at": "2026-10-21T00:00:00+00:00",
    })

    normalized = {}
    for row in raw:
        item = normalize(row)
        if material(item):
            normalized[item["fingerprint"]] = item
    current = list(normalized.values())

    seen = prune_seen(dict(state.get("seen") or {}), now)
    trail_mna_seen = dict(state.get("trail_of_bits_mna_seen") or {})
    tracked_stages = dict(state.get("tracked_policy_event_stages") or {})
    for baseline_key, baseline_info in POLICY_EVENT_BASELINES.items():
        tracked_stages.setdefault(baseline_key, dict(baseline_info))
    for baseline_key, baseline_info in QSEC_REFERENCES.items():
        tracked_stages.setdefault(baseline_key, dict(baseline_info))
    qsec_dec_reconcile(tracked_stages)
    # These two immutable advisories were already delivered from official RSS metadata.
    # Recover primary evidence without replaying the same facts or rewriting delivery history.
    for row in qsec_dec_raw:
        key=tracked_policy_event_key(row)
        prior=tracked_stages.get(key)
        if key in {"qsec_us:government_joint_20261202","qsec_us:nsa_nss_advisory_20261202"} and prior and row.get("qsec_dec_verified"):
            if row.get("qsec_related_document"):
                prior.setdefault("related_document_verified_at",now.isoformat())
                prior.setdefault("related_document_verified_url",row.get("url"))
            else:
                prior.setdefault("document_verified_at",now.isoformat())
                prior.setdefault("document_verified_url",row.get("url"))
    for baseline_key, baseline_info in CYBER_MARKET_REFERENCES.items():
        tracked_stages.setdefault(baseline_key, dict(baseline_info))
    # Correct the issuer-verification status of the previously sent official
    # collaboration announcement; this is NOT a new stage or resend.
    recorded = tracked_stages.get("crowdstrike_nvidia_guardian:integration_announced")
    if (isinstance(recorded, dict) and recorded.get("source") == "CrowdStrike"
        and str(recorded.get("source_url") or "").startswith("https://ir.crowdstrike.com/")):
        recorded["status"] = "issuer_official_announced_openshell_integrating_sentry_planned"
    trail_mna_seen.setdefault("initial_talks", {
        "source_url": "https://www.theinformation.com/articles/openai-early-talks-buy-security-startup-trail-bits",
        "status": "The Information 2026-10-13 reported early talks; unconfirmed",
    })
    trail_mna_seen.setdefault("existing_partnership", {
        "source_url": "https://openai.com/index/patch-the-planet/",
        "status": "2026-06-22 confirmed Patch the Planet collaboration; no acquisition",
    })
    new_items = []
    for item in current:
        if item["fingerprint"] in seen:
            continue
        tracked_key = tracked_policy_event_key(item)
        if tracked_key:
            if tracked_key in tracked_stages:
                previous = tracked_stages[tracked_key]
                if tracked_key in {"qsec_us:government_joint_20261202","qsec_us:nsa_nss_advisory_20261202"} and (previous.get("document_verified_at") or (item.get("qsec_related_document") and previous.get("related_document_verified_at"))):
                    continue
                if (tracked_key.startswith("qsec_") and item.get("official")
                    and previous.get("status") == "trusted_report_not_issuer_or_legislative_confirmation"):
                    item["qsec_official_upgrade"] = True
                else:
                    continue
            new_items.append(item)
            continue
        stage = trail_of_bits_mna_stage(item)
        if stage:
            if stage in trail_mna_seen:
                continue
            trail_mna_seen[stage] = {
                "source_url": item.get("url"),
                "source": item.get("source"),
                "status": "official" if source_official(item.get("source","")) else "reported_not_confirmed",
                "first_seen_at": now.isoformat(),
            }
            new_items.append(item)
            continue
        if previously_similar(item, seen):
            continue
        new_items.append(item)

    # Track direct official page changes separately.
    # Snapshot extraction rules are versioned. Published reference documents
    # never alert on in-place HTML changes, and mutable pages require a stable
    # changed digest across multiple observations separated by time.
    official_pages = dict(state.get("official_pages") or {})
    official_page_skips: list[str] = []
    prior_snapshot_schema = int(state.get("official_snapshot_schema_version") or 0)
    rebaseline_official_pages = prior_snapshot_schema != OFFICIAL_SNAPSHOT_SCHEMA_VERSION
    try:
        snapshots = official_page_snapshots(skipped=official_page_skips)
        for name, snap in snapshots.items():
            previous = official_pages.get(name)
            page_state, should_alert = advance_official_page_state(
                name,
                previous,
                snap,
                now,
                rebaseline=rebaseline_official_pages,
            )
            official_pages[name] = page_state

            if should_alert:
                item = normalize({
                    "kind":"official",
                    "query":"official page change",
                    "title":f"{name} 공식 페이지 변경 감지",
                    "description":snap.get("material",""),
                    "source":official_page_source(name),
                    "url":snap["url"],
                    "published_at":now.isoformat(),
                })
                item["category"] = forced_official_page_category(name)
                item["entity"] = forced_official_page_entity(name)
                item["delivery_key"]="page:"+name+":"+str(snap.get("digest") or "")
                if is_blocked(event_record(item),held_delivery):
                    held_count+=1
                    official_pages[name]=previous
                    continue
                new_items.append(item)
                print(f"ai_policy_official_change_confirmed={name}")
            elif (
                previous
                and str(previous.get("digest") or "") != str(snap.get("digest") or "")
                and name in IMMUTABLE_OFFICIAL_REFERENCE_PAGES
            ):
                print(f"ai_policy_immutable_render_jitter_ignored={name}")

        if rebaseline_official_pages:
            print(
                f"ai_policy_official_pages_rebaselined=true "
                f"schema={OFFICIAL_SNAPSHOT_SCHEMA_VERSION}"
            )
    except Exception as exc:
        errors.append(f"공식 사업페이지 감시 실패: {type(exc).__name__}: {exc}")

    openshell_telemetry = dict(state.get("openshell_telemetry") or {})
    try:
        telemetry = fetch_openshell_telemetry()
        previous_telemetry = dict(openshell_telemetry)
        if previous_telemetry and (
            previous_telemetry.get("name") != telemetry.get("name")
            or previous_telemetry.get("digest") != telemetry.get("digest")
        ):
            telemetry_item=normalize({
                "kind":"official",
                "query":"OpenShell official telemetry",
                "title":f"NVIDIA OpenShell 실사용 텔레메트리 {telemetry['name']}: {telemetry['title']}",
                "description":telemetry.get("detail",""),
                "source":"NVIDIA",
                "url":telemetry["url"],
                "published_at":now.isoformat(),
            })
            telemetry_item["delivery_key"]="telemetry:"+str(telemetry.get("name"))+":"+str(telemetry.get("digest"))
            if is_blocked(event_record(telemetry_item),held_delivery):
                held_count+=1
                telemetry=previous_telemetry
            else:
                new_items.append(telemetry_item)
        openshell_telemetry = {
            "name": telemetry.get("name"),
            "digest": telemetry.get("digest"),
            "url": telemetry.get("url"),
            "title": telemetry.get("title"),
            "detail": telemetry.get("detail"),
            "updated_at": now.isoformat(),
        }
    except Exception as exc:
        errors.append(f"OpenShell 텔레메트리 감시 실패: {type(exc).__name__}: {exc}")

    baseline = not bool(state.get("initialized"))
    if baseline:
        new_items = []

    held_fps=set()
    allowed=[]
    for item in new_items:
        if is_blocked(event_record(item,tracked_policy_event_key(item)),held_delivery):
            held_count+=1
            held_fps.add(item["fingerprint"])
            stage=trail_of_bits_mna_stage(item)
            if stage and stage not in (state.get("trail_of_bits_mna_seen") or {}):
                trail_mna_seen.pop(stage,None)
        else:
            allowed.append(item)
    new_items=allowed
    events, deferred_fingerprints, deferred_event_count = select_policy_alert_events(new_items)
    write_manifest([event_record(item,tracked_policy_event_key(item)) for cluster in events for item in cluster])
    # Only a selected event becomes an acknowledged milestone. Deferred
    # milestones are retried on the next run, without losing state.
    for cluster in events:
        for item in cluster:
            tracked_key = tracked_policy_event_key(item)
            if tracked_key:
                if tracked_key.startswith("qsec_") and item.get("official") and item.get("qsec_official_upgrade"):
                    tracked_stages[tracked_key] = {"source_url": item.get("url"), "source": item.get("source"), "first_seen_at": now.isoformat(), "status": "issuer_official"}
                tracked_stages.setdefault(tracked_key, {
                    "source_url": item.get("url"),
                    "source": item.get("source"),
                    "first_seen_at": now.isoformat(),
                    "status": "issuer_official" if item.get("official") else "trusted_report_not_issuer_or_legislative_confirmation",
                })
    first_seen = now.isoformat()
    for item in current:
        if item["fingerprint"] in deferred_fingerprints or item["fingerprint"] in held_fps:
            continue
        seen.setdefault(item["fingerprint"], {
            "title":item["title"], "source":item["source"], "url":item["url"],
            "entity":item["entity"], "category":item["category"],
            "published_at":item.get("published_at"), "first_seen_at":first_seen,
        })

    pending = {
        "initialized": True,
        "updated_at_kst": now.astimezone(KST).isoformat(timespec="seconds"),
        "seen": seen,
        "trail_of_bits_mna_seen": trail_mna_seen,
        "tracked_policy_event_stages": tracked_stages,
        "official_pages": official_pages,
        "official_snapshot_schema_version": OFFICIAL_SNAPSHOT_SCHEMA_VERSION,
        "openshell_telemetry": openshell_telemetry,
        "nvd_cve_monthly": nvd_monthly,
        "quantum_security_timeline": qsec_timeline(now, tracked_stages, qsec_feed_success != len(QSEC_KISA_FEEDS) or any("양자보안 KISA RSS" in e for e in errors) or any(q in QSEC_QUERIES for q in google_news_failed_queries)),
        "quantum_cryptanalysis_watch": qsec_ext_checkpoint(now, tracked_stages, qsec_research_health, any(v=="source_access_limited" for v in qsec_research_health.values()) or any("양자 암호분석" in e for e in errors) or any(q in QSEC_QUERIES for q in google_news_failed_queries),response_health=qsec_dec_health),
        "last_collection": {
            "nvd_monthly_status":nvd_monthly.get("status"),
            "nvd_closed_months_observed":sorted(nvd_monthly.get("months",{})),
            "quantum_kisa_feeds_requested":len(QSEC_KISA_FEEDS),
            "quantum_kisa_feeds_succeeded":qsec_feed_success,
            "quantum_kisa_items":len(qsec_direct),
            "quantum_research_direct_status":qsec_research_health,
            "quantum_research_direct_items":len(qsec_research_direct),
            "quantum_dec_response_sources":qsec_dec_health,
            "quantum_financial_implementation_sources":finance_health,
            "quantum_pqc_migration_sources":migration_health,
            "raw_items":len(raw),
            "material_items":len(current),
            "new_articles":len(new_items),
            "new_events":len(events),
            "deferred_events":deferred_event_count,
            "delivery_held_events":held_count,
            "google_news_queries_requested":len(NEWS_QUERIES),
            "google_news_queries_succeeded":google_news_success_count,
            "google_news_queries_failed":len(google_news_failed_queries),
            "google_news_rate_limit_429":sum(e.startswith("Google News 실패:") and "HTTP Error 429" in e for e in errors),
            "other_source_rate_limit_429":sum(not e.startswith("Google News 실패:") and "HTTP Error 429" in e for e in errors),
            "cyber_rolling60_sources":{k:v.get("status") for k,v in nvd_monthly["rolling60"].items()},
            "source_access_limited":bool(errors or official_page_skips),
            "all_sources_verified":not (errors or official_page_skips),
            "official_page_skips":official_page_skips,
            "errors":errors,
        },
    }
    save_json(PENDING_PATH, pending)

    if events:
        title,body = build_alert(events,now,quantum_checkpoint=pending["quantum_security_timeline"],nvd_monthly=nvd_monthly)
        ALERT_TITLE.write_text(title+"\n",encoding="utf-8")
        ALERT_BODY.write_text(body.rstrip()+"\n",encoding="utf-8")

    status = [
        "# AI 안전표준·보안산업 정책 Watch",
        "",
        f"- 조회시각: {now.astimezone(KST).strftime('%Y-%m-%d %H:%M:%S KST')}",
        f"- 최초 기준선: {'예' if baseline else '아니오'}",
        f"- 웹 수집: {len(raw)}건",
        f"- 중요 필터 통과: {len(current)}건",
        f"- OpenShell 텔레메트리 최신: {openshell_telemetry.get('name') or '확인 불가'}",
        f"- 신규 중요 사건: {len(events)}건",
        f"- 자료 조회: Google News {google_news_success_count}/{len(NEWS_QUERIES)}개 검색어 성공",
        f"- 원천자료 완전성: {'조회 누락 있음 — 신규 0건이어도 사건 부재를 확정할 수 없음' if (errors or official_page_skips) else '조회 오류 감지 없음'}",
        f"- 한도 초과 다음 회차 이월 사건: {deferred_event_count}건",
        f"- 전송 기록 대조로 보류된 항목: {held_count}건 (성공·미확인 기록 분리)",
        f"- 공식문서 접근 누락: {len(official_page_skips)}건",
        f"- 오류: {len(errors)}건",
    ]
    status += rolling_report_lines(nvd_monthly.get("rolling60"))
    if official_page_skips:
        status += ["", "## 원천 접근 제한"] + [f"- {x}" for x in official_page_skips[:10]]
    if errors:
        status += ["", "## 오류"] + [f"- {x}" for x in errors[:10]]
    STATUS_PATH.write_text("\n".join(status)+"\n",encoding="utf-8")
    print(
        f"ai_policy_baseline={str(baseline).lower()} material={len(current)} "
        f"new_articles={len(new_items)} new_events={len(events)} "
        f"official_page_skips={len(official_page_skips)} errors={len(errors)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
