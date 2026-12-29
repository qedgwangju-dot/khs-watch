#!/usr/bin/env python3
from pathlib import Path

PATH = Path("scripts/pjm_data_center_policy_watch.py")

# Keep the existing PJM watcher, but make sure its live run also covers the
# FERC/PJM large-load consumer-protection track and actual capacity-market
# stress signals agreed for this alert family.
POLICY_PATCHES = (
    (
        'FERC_DECISIONS = "https://www.ferc.gov/news-events/news/decisions-notices"\n',
        'FERC_DECISIONS = "https://www.ferc.gov/news-events/news/decisions-notices"\n'
        'PJM_RBP_FERC_RESULT = "https://insidelines.pjm.com/ferc-accepts-pjm-reliability-backstop-proposal/"\n'
        'PJM_CAPACITY_RESULT = "https://insidelines.pjm.com/pjm-capacity-auction-procures-138318-mw-of-generation-resources-as-work-continues-to-address-growing-electricity-demand/"\n'
        'HOUSE_RATEPAYER = "https://energycommerce.house.gov/posts/ratepayer-protection-act-passes-house-with-strong-bipartisan-support"\n'
        'GOVINFO_HR9340 = "https://www.govinfo.gov/app/details/BILLS-119hr9340eh"\n'
        'GOVINFO_S5028 = "https://www.govinfo.gov/app/details/BILLS-119s5028is"\n'
        'GOVINFO_S5199 = "https://www.govinfo.gov/app/details/BILLS-119s5199is"\n'
        'HUSTED_RATEPAYER = "https://www.husted.senate.gov/media/press-releases/husted-bill-to-protect-americans-from-footing-the-bill-for-new-data-centers-blocked-from-passage/"\n'
        'HEINRICH_GRID = "https://www.energy.senate.gov/press/dem/heinrich-offers-his-grid-savings-act-to-force-ai-data-centers-to-pay-for-grid-upgrades-highlights-how-husted-backed-bill-falls-short/"\n'
        'FERC_RM26_4 = "https://www.ferc.gov/rm26-4"\n'
        'HR9340_SENATE_RECORD = "https://www.govinfo.gov/content/pkg/CREC-2026-09-30/html/CREC-2026-09-30-pt1-PgD954.htm"\n'
        'PJM_RBP_REFILE_20261109 = "https://www.pjm.com/pjmfiles/directory/etariff/FercDockets/9977/20261109%20er27-454-000.pdf"\n',
    ),
    (
        'DOCKETS = ("ER26-3380", "ER26-3515")',
        'DOCKETS = ("ER26-3380", "ER26-3515", "EL26-67", "EL26-108", "RM26-4", "ER27-330", "ER27-454", "ER27-520", "ER27-522", "ER27-531", "EL27-21", "EL27-27")',
    ),
    (
        '    "capacity shortfall", "backstop procurement",\n)',
        '    "capacity shortfall", "backstop procurement",\n'
        '    "cost recovery agreement", "transmission security agreement",\n'
        '    "construction service agreement", "readiness requirement",\n'
        '    "site control", "financial security", "speculative load",\n'
        '    "base residual auction", "clearing price", "reliability requirement",\n'
        '    "new generation", "generation uprates", "reserve margin",\n'
        '    "ratepayer protection act", "grid savings act", "h.r. 9340", "hr 9340",\n'
        '    "s. 5028", "s 5028", "s. 5199", "s 5199", "large-load customer",\n'
        '    "incremental costs", "financial assurance", "grid upgrades",\n'
        ')',
    ),
    (
        '    \'PJM data center large load FERC\',\n)',
        '    \'PJM data center large load FERC\',\n'
        '    \'PJM "EL26-67" large load\',\n'
        '    \'PJM "Cost Recovery Agreement" data center\',\n'
        '    \'PJM large load readiness "site control"\',\n'
        '    \'PJM 2028 2029 Base Residual Auction capacity price shortfall new generation\',\n'
        '    \'PJM 2029 2030 Base Residual Auction capacity price shortfall new generation\',\n'
        '    \'"H.R. 9340" Ratepayer Protection Act data center\',\n'
        '    \'"S. 5028" Ratepayer Protection Act data center\',\n'
        '    \'"S. 5199" GRID Savings Act data center\',\n'
        '    \'FERC RM26-4 large load grid upgrade cost data center\',\n'
        '    \'PJM "ER27-454" revised reliability backstop FERC\',\n'
        '    \'PJM "ER27-522" ride through computational load FERC\',\n'
        '    \'PJM "ER27-531" fast energization large load FERC\',\n'
        '    \'PJM 2029 2030 capacity auction postponement complaint board decision\',\n'
        ')',
    ),
    (
        '    (PJM_RBP, "PJM RBP 공식 페이지"),\n):',
        '    (PJM_RBP, "PJM RBP 공식 페이지"),\n'
        '    (FERC_DECISIONS, "FERC 결정·명령"),\n'
        '):',
    ),
)

LEGISLATION_FUNC = r'''
LEGISLATION_DEFAULTS = {
    "hr9340_stage": "하원 통과·9월30일 상원 절차표결 57대43 부결·심의동의 철회",
    "hr9340_vote_yes": 417.0,
    "hr9340_vote_no": 3.0,
    "hr9340_threshold_mw": 100.0,
    "hr9340_force": "주 공익사업위원회가 연방 비용회수 기준을 검토하는 PURPA식 구조",
    "s5028_stage": "상원 에너지·천연자원위원회 회부·9월17일 만장일치 동의 통과 시도 이의로 불발",
    "s5028_threshold_mw": 100.0,
    "s5028_force": "주 규제기관의 비용회수 기준 검토 구조",
    "s5199_stage": "상원 에너지·천연자원위원회 회부·9월17일 만장일치 동의 통과 시도 이의로 불발",
    "s5199_threshold_mw": 150.0,
    "s5199_force": "FERC 대형부하 접속규칙·직접 비용부담을 법률로 요구",
    "rm26_4_stage": "ANOPR·대형부하 우선 규칙제정 절차",
    "rm26_4_threshold_mw": 20.0,
}


def _policy_page_text(url: str) -> str:
    return normalize(BeautifulSoup(fetch(url, 30).text, "html.parser").get_text(" "))


def parse_legislation_status(previous=None):
    previous = previous or {}
    out = dict(LEGISLATION_DEFAULTS)
    for key in LEGISLATION_DEFAULTS:
        if previous.get(key) is not None:
            out[key] = previous[key]

    try:
        text = _policy_page_text(HOUSE_RATEPAYER)
        m = re.search(r"vote of\s+([0-9,]+)\s+to\s+([0-9,]+)", text, re.I)
        if m:
            out["hr9340_vote_yes"] = float(m.group(1).replace(",", ""))
            out["hr9340_vote_no"] = float(m.group(2).replace(",", ""))
        # The old House release must not overwrite the later Senate disposition.
        if not previous.get("hr9340_stage"):
            out["hr9340_stage"] = LEGISLATION_DEFAULTS["hr9340_stage"]
    except Exception as exc:
        PJM_SOURCE_ERRORS.append(f"H.R.9340 하원: {type(exc).__name__}")

    try:
        text = _policy_page_text(HR9340_SENATE_RECORD).lower()
        if ("h.r. 9340" in text and "57 yeas to 43 nays" in text and
                "motion to proceed" in text and "withdrawn" in text):
            if previous.get("hr9340_stage") in (None, "하원 통과·상원 절차 대기", LEGISLATION_DEFAULTS["hr9340_stage"]):
                out["hr9340_stage"] = LEGISLATION_DEFAULTS["hr9340_stage"]
        else:
            PJM_SOURCE_ERRORS.append("H.R.9340 상원 기록: 핵심 문구 확인 실패")
    except Exception as exc:
        PJM_SOURCE_ERRORS.append(f"H.R.9340 상원 기록: {type(exc).__name__}")
    # This is a verified historical correction, not a live legislative event.
    if out.get("hr9340_stage") == "하원 통과·상원 절차 대기":
        out["hr9340_stage"] = LEGISLATION_DEFAULTS["hr9340_stage"]

    try:
        text = _policy_page_text(GOVINFO_S5028)
        if "referred to the Committee on Energy and Natural Resources" in text and not previous.get("s5028_stage"):
            out["s5028_stage"] = LEGISLATION_DEFAULTS["s5028_stage"]
    except Exception as exc:
        PJM_SOURCE_ERRORS.append(f"S.5028 GovInfo: {type(exc).__name__}")
    try:
        text = _policy_page_text(HUSTED_RATEPAYER)
        if re.search(r"blocked.*passage|objected", text, re.I | re.S):
            if previous.get("s5028_stage") in (None, "상원 에너지·천연자원위원회 회부", LEGISLATION_DEFAULTS["s5028_stage"]):
                out["s5028_stage"] = LEGISLATION_DEFAULTS["s5028_stage"]
    except Exception as exc:
        # Official Congressional Record supports historical status only.
        # It does not establish that no newer Senate action occurred.
        try:
            text = _policy_page_text("https://www.govinfo.gov/content/pkg/CREC-2026-09-29/html/CREC-2026-09-29-pt1-PgS5132.htm").lower()
            if not ("husted" in text and "ratepayer protection act" in text and "blocked a bill" in text):
                raise ValueError("Senate historical record mismatch")
            PJM_SOURCE_ERRORS.append("S.5028 상원 발언: 원주소 조회 실패·9월29일 의회 발언으로 과거 경과 참고(최신 여부 미확인)")
        except Exception as fallback:
            PJM_SOURCE_ERRORS.append(f"S.5028 상원 발언: {type(exc).__name__}/{type(fallback).__name__}")

    try:
        text = _policy_page_text(GOVINFO_S5199)
        if "referred to the Committee on Energy and Natural Resources" in text and not previous.get("s5199_stage"):
            out["s5199_stage"] = LEGISLATION_DEFAULTS["s5199_stage"]
    except Exception as exc:
        PJM_SOURCE_ERRORS.append(f"S.5199 GovInfo: {type(exc).__name__}")
    try:
        text = _policy_page_text(HEINRICH_GRID)
        if re.search(r"Moreno.*?objected|objected to Heinrich", text, re.I | re.S):
            if previous.get("s5199_stage") in (None, "상원 에너지·천연자원위원회 회부", LEGISLATION_DEFAULTS["s5199_stage"]):
                out["s5199_stage"] = LEGISLATION_DEFAULTS["s5199_stage"]
    except Exception as exc:
        PJM_SOURCE_ERRORS.append(f"S.5199 상원 발언: {type(exc).__name__}")

    try:
        text = _policy_page_text(FERC_RM26_4)
        if "Advance Notice of Proposed Rulemaking" in text or "ANOPR" in text:
            out["rm26_4_stage"] = "ANOPR·대형부하 우선 규칙제정 절차"
        m = re.search(r"greater than\s+([0-9.]+)\s+megawatts", text, re.I)
        if m:
            out["rm26_4_threshold_mw"] = float(m.group(1))
    except Exception as exc:
        _status = getattr(getattr(exc, "response", None), "status_code", None)
        try:
            alt = _policy_page_text("https://www.govinfo.gov/content/pkg/FR-2026-08-14/html/2026-16616.htm")
            alt = alt.lower()
            if not ("rm26-4-000" in alt and "interconnection of large loads" in alt and "next action undetermined" in alt):
                raise ValueError("FERC historical guidance mismatch")
            detail = " · 8월14일 공식 연방관보 과거 단계 확인·최신 의결 여부 미확인"
        except Exception:
            detail = " · 기존 단계 유지·최신 확인 실패"
        PJM_SOURCE_ERRORS.append(f"FERC RM26-4: {type(exc).__name__}" + (f" HTTP {_status}" if _status else "") + detail)
    return out
'''

RBP_STATUS_FUNC = r'''
RBP_STATUS_DEFAULTS = {
    "planned_start": "2027-02-28",
    "rbp_original_start": "2026-09-30",
    "rbp_ferc_status": "FERC 수리·5개월 정지 · 2027-02-28 효력 예정 · 추가 절차 결과에 따름",
    "rbp_proposed_commencement": "2027-03-01",
    "rbp_revised_filing": "2026-11-09 ER27-454 (10월29일 ER27-330과 실질 동일)",
    "rbp_order_requested_by": "2027-01-29",
}


def parse_rbp_ferc_status(previous=None):
    previous = previous or {}
    out = dict(RBP_STATUS_DEFAULTS)
    out.update({key: previous[key] for key in RBP_STATUS_DEFAULTS if previous.get(key) is not None})
    try:
        text = normalize(BeautifulSoup(fetch(PJM_RBP_FERC_RESULT, 30).text, "html.parser").get_text(" "))
        low = text.lower()
        if ("suspends it for five months" in low and "2027" in low and "28" in low
                and previous.get("rbp_ferc_status") in (None, RBP_STATUS_DEFAULTS["rbp_ferc_status"])):
            out["planned_start"] = "2027-02-28"
            out["rbp_ferc_status"] = RBP_STATUS_DEFAULTS["rbp_ferc_status"]
        if "will not proceed" in low and "sept. 30" in low:
            out["rbp_original_start"] = "2026-09-30"
    except Exception as exc:
        PJM_SOURCE_ERRORS.append(f"PJM RBP 9월30일 기준: {type(exc).__name__}")
    return out
'''


CAPACITY_FUNC_ANCHOR = '\ndef collect_pjm_page(url: str, label: str):\n'
CAPACITY_FUNC = r'''
def parse_capacity_stress(previous=None):
    from pjm_policy_capacity_results import latest_capacity, regression_checks
    regression_checks()
    return latest_capacity(previous or {}, fetch, PJM_SOURCE_ERRORS)

'''

BASELINE_OLD = "baseline = parse_baseline()\nitems = []"
BASELINE_NEW = '''_saved_baseline = old.get("baseline", {})
_required_baseline_keys = (
    "target_mw",
    "max_price_usd_mw_day",
    "max_years",
    "planned_start",
)
try:
    baseline = parse_baseline()
except requests.RequestException as _exc:
    if not all(_saved_baseline.get(_k) is not None for _k in _required_baseline_keys):
        raise
    baseline = dict(_saved_baseline)
    PJM_SOURCE_ERRORS.append(f"PJM RBP 기준 원천: {type(_exc).__name__}")
    print(
        "PJM baseline source temporarily unavailable; "
        f"keeping last verified official baseline ({type(_exc).__name__})"
    )
for _k in _required_baseline_keys:
    if baseline.get(_k) is None and _saved_baseline.get(_k) is not None:
        PJM_SOURCE_ERRORS.append(f"PJM RBP 기준 {_k}: 원문 추출 실패·기존값 유지")
        baseline[_k] = _saved_baseline[_k]
baseline.update(parse_capacity_stress(_saved_baseline))
baseline.update(parse_legislation_status(_saved_baseline))
baseline.update(parse_rbp_ferc_status(_saved_baseline))
items = []
_bra_year = baseline.get("capacity_delivery_year")
if (_bra_year and _bra_year != _saved_baseline.get("capacity_delivery_year")
        and baseline.get("capacity_source_url")):
    items.append({"id":sig("PJM_BRA_official",_bra_year,baseline["capacity_release_date"]),
        "source":"PJM 공식 경매 결과","title":f"PJM {_bra_year} BRA 공식 발표: 신뢰도 부족 {baseline['capacity_shortfall_mw']:,.1f}MW",
        "url":baseline["capacity_source_url"],"official":True,
        "published_utc":baseline["capacity_release_date"]})'''

text = PATH.read_text(encoding="utf-8")
for old, new in POLICY_PATCHES:
    if old not in text:
        raise SystemExit(f"PJM policy guard insertion point not found: {old[:80]}")
    text = text.replace(old, new, 1)

if CAPACITY_FUNC_ANCHOR not in text:
    raise SystemExit("PJM capacity function insertion point not found")
text = text.replace(CAPACITY_FUNC_ANCHOR, "\n" + LEGISLATION_FUNC + "\n" + RBP_STATUS_FUNC + "\n" + CAPACITY_FUNC + CAPACITY_FUNC_ANCHOR, 1)

if BASELINE_OLD not in text:
    raise SystemExit("PJM baseline guard insertion point not found")
text = text.replace(BASELINE_OLD, BASELINE_NEW, 1)

# Workflow first upgrades the legacy source from v2 to v5. Bump one more time
# so this new numeric market-stress block is delivered once and becomes state.
text = text.replace("FORMAT_VERSION = 5", "FORMAT_VERSION = 7", 1)

changes_old = '''    ("planned_start", "RBP 개시 목표일"),\n):'''
changes_new = '''    ("planned_start", "RBP 효력 예정일"),\n    ("rbp_ferc_status", "RBP FERC 상태"),\n    ("capacity_delivery_year", "용량시장 대상연도"),\n    ("capacity_cleared_mw", "경매 확보용량"),\n    ("capacity_total_mw", "FRR 포함 총 확보용량"),\n    ("capacity_price_usd_mw_day", "용량시장 낙찰가격"),\n    ("capacity_shortfall_mw", "용량시장 신뢰도 부족분"),\n    ("capacity_new_generation_uprates_mw", "신규발전·증설 낙찰량"),\n    ("capacity_reserve_margin_pct", "용량시장 예비율"),\n    ("capacity_peak_load_increase_mw", "용량시장 피크부하 전망 증가"),\n    ("hr9340_stage", "H.R.9340 법안 단계"),\n    ("s5028_stage", "S.5028 법안 단계"),\n    ("s5199_stage", "S.5199 법안 단계"),\n    ("rm26_4_stage", "FERC RM26-4 규칙 단계"),\n):'''
if changes_old not in text:
    raise SystemExit("PJM changes-loop insertion point not found")
text = text.replace(changes_old, changes_new, 1)
_precision_anchor = '    if old_v is not None and new_v is not None and old_v != new_v:\n'
if text.count(_precision_anchor)!=1:
    raise SystemExit("PJM precision comparison anchor missing")
text = text.replace(_precision_anchor,
    '    from pjm_policy_capacity_results import precision_only\n'
    '    if precision_only(old.get("baseline", {}), baseline, key):\n'
    '        continue\n'+_precision_anchor,1)

msg_anchor = '''    if baseline.get("planned_start"):\n        msg.append(f"• 개시 목표  <b>{h(baseline['planned_start'])}</b> · FERC 승인 전제")\n\n    if annual_usd or total_usd:\n'''
msg_new = '''    if baseline.get("planned_start"):\n        msg.append(\n            f"• 현재 일정  <b>{h(baseline['planned_start'])}</b> · {h(baseline.get('rbp_ferc_status') or 'FERC 추가 절차 확인 중')}"\n        )\n\n    msg += ["", "<b>🏛 연방법안·FERC 비용배분 상태</b>"]\n    msg.append(\n        f"• <b>H.R.9340</b> │ <b>{h(baseline.get('hr9340_stage'))}</b> │ {baseline.get('hr9340_threshold_mw'):g}MW+ │ 하원 {baseline.get('hr9340_vote_yes'):,.0f}대{baseline.get('hr9340_vote_no'):,.0f}"\n    )\n    msg.append(f"  ↳ {h(baseline.get('hr9340_force'))}")\n    msg.append(\n        f"• <b>S.5028</b> │ <b>{h(baseline.get('s5028_stage'))}</b> │ {baseline.get('s5028_threshold_mw'):g}MW+"\n    )\n    msg.append(f"  ↳ {h(baseline.get('s5028_force'))}")\n    msg.append(\n        f"• <b>S.5199 GRID Savings Act</b> │ <b>{h(baseline.get('s5199_stage'))}</b> │ {baseline.get('s5199_threshold_mw'):g}MW+"\n    )\n    msg.append(f"  ↳ {h(baseline.get('s5199_force'))}")\n    msg.append(\n        f"• <b>FERC RM26-4</b> │ <b>{h(baseline.get('rm26_4_stage'))}</b> │ 대형부하 일반 기준 {baseline.get('rm26_4_threshold_mw'):g}MW+"\n    )\n    msg.append("• <b>판정:</b> 하원 통과·상원 계류·FERC 규칙제정·최종 법률을 서로 다른 단계로 표시하고, 단순 발의나 정치 발언을 확정 의무로 보지 않습니다.")\n\n    msg += ["", "<b>⚡ 용량시장 실제 스트레스</b>"]\n    _mwfmt = ",.1f" if baseline.get("capacity_precision") == "official_pdf" else ",.0f"\n    msg.append(\n        f"• <b>{h(baseline.get('capacity_delivery_year'))} BRA</b> │ 낙찰 <b>${baseline.get('capacity_price_usd_mw_day'):,.2f}/MW-day ({h(krw_unit(baseline['capacity_price_usd_mw_day'],fx,'MW-day'))})</b> │ 신뢰도 부족 <b>{baseline.get('capacity_shortfall_mw'):{_mwfmt}}MW</b>"\n    )\n    msg.append(\n        f"• <b>확보용량</b> │ 경매 {baseline.get('capacity_cleared_mw'):{_mwfmt}}MW + FRR {baseline.get('capacity_frr_mw'):{_mwfmt}}MW = 총 {baseline.get('capacity_total_mw'):{_mwfmt}}MW"\n    )\n    msg.append(\n        f"• <b>신규발전·증설</b> │ <b>{baseline.get('capacity_new_generation_uprates_mw'):{_mwfmt}}MW</b> │ 피크부하 전망은 전년 경매 대비 약 +{baseline.get('capacity_peak_load_increase_mw'):,.0f}MW"\n    )\n    msg.append(\n        f"• <b>전체 지역(RTO) 예비율</b> │ {baseline.get('capacity_reserve_margin_pct'):g}% │ 가격이 상한에 걸려도 신규 공급이 수요 증가를 못 따라가는지 판정"\n    )\n    if baseline.get("capacity_rpm_reserve_margin_pct") is not None:\n        msg.append(f"• 경매(RPM) 예비율 {baseline['capacity_rpm_reserve_margin_pct']:g}% / 목표 {baseline.get('capacity_target_reserve_margin_pct','미확인')}% · 전체 지역 예비율과 구분")\n    msg.append("• RBP 기존 조달 목표와 최신 BRA 부족량은 별개이며 자동 합산·대체하지 않습니다.")\n\n    if annual_usd or total_usd:\n'''
if msg_anchor not in text:
    raise SystemExit("PJM message capacity insertion point not found")
text = text.replace(msg_anchor, msg_new, 1)

scope_old = '''            "• 실제 목표MW → 낙찰MW → 낙찰가격 → 계약기간",\n            "• BESS·가스·원전·청정에너지 낙찰 기술과 사업자",\n'''
scope_new = '''            "• 실제 목표MW → 낙찰MW → 낙찰가격 → 계약기간",\n            "• 용량시장 부족MW → 낙찰가격 → 신규발전·증설MW → 예비율",\n            "• H.R.9340·S.5028·S.5199 → 위원회·본회의·법률화·적용MW·비용부담 강제력",\n            "• BESS·가스·원전·청정에너지 낙찰 기술과 사업자",\n'''
if scope_old not in text:
    raise SystemExit("PJM scope insertion point not found")
text = text.replace(scope_old, scope_new, 1)

official_old = '''        f"• {a('PJM RBP 원문', PJM_RBP)}",\n        f"• {a('PJM 기준 설명', PJM_BASELINE)}",\n        f"• {a('FERC Decisions', FERC_DECISIONS)}",\n'''
official_new = '''        f"• {a('PJM RBP 원문', PJM_RBP)}",\n        f"• {a('PJM RBP FERC 결정 후속', PJM_RBP_FERC_RESULT)}",\n        f"• {a('PJM 용량시장 결과', baseline.get('capacity_source_url') or PJM_CAPACITY_RESULT)}",\n        f"• {a('PJM 용량시장 최신 공식목록', 'https://www.pjm.com/markets-and-operations/rpm.aspx')}",\n        f"• {a('PJM 기준 설명', PJM_BASELINE)}",\n        f"• {a('H.R.9340 하원 공식', HOUSE_RATEPAYER)}",\n        f"• {a('S.5028 GovInfo', GOVINFO_S5028)}",\n        f"• {a('S.5199 GovInfo', GOVINFO_S5199)}",\n        f"• {a('FERC RM26-4', FERC_RM26_4)}",\n        f"• {a('FERC Decisions', FERC_DECISIONS)}",\n'''
if official_old not in text:
    raise SystemExit("PJM official-links insertion point not found")
text = text.replace(official_old, official_new, 1)

status_old = '''    f"- 개시 목표: **{baseline.get('planned_start')}**\\n"\n    f"- 현재 신규 자료: **{len(new_items)}건**\\n"\n'''
status_new = '''    f"- RBP 효력 예정일: **{baseline.get('planned_start')}**\\n"\n    f"- RBP FERC 상태: **{baseline.get('rbp_ferc_status')}**\\n"\n    f"- 용량시장 대상연도: **{baseline.get('capacity_delivery_year')}**\\n"\n    f"- 용량시장 낙찰가격: **${baseline.get('capacity_price_usd_mw_day')}/MW-day**\\n"\n    f"- 용량시장 신뢰도 부족분: **{baseline.get('capacity_shortfall_mw')} MW**\\n"\n    f"- 신규발전·증설 낙찰량: **{baseline.get('capacity_new_generation_uprates_mw')} MW**\\n"\n    f"- 예비율: **{baseline.get('capacity_reserve_margin_pct')}%**\\n"\n    f"- H.R.9340: **{baseline.get('hr9340_stage')} / {baseline.get('hr9340_threshold_mw')}MW+**\\n"\n    f"- S.5028: **{baseline.get('s5028_stage')} / {baseline.get('s5028_threshold_mw')}MW+**\\n"\n    f"- S.5199: **{baseline.get('s5199_stage')} / {baseline.get('s5199_threshold_mw')}MW+**\\n"\n    f"- FERC RM26-4: **{baseline.get('rm26_4_stage')} / {baseline.get('rm26_4_threshold_mw')}MW+**\\n"\n    f"- 현재 신규 자료: **{len(new_items)}건**\\n"\n'''
if status_old not in text:
    raise SystemExit("PJM status capacity insertion point not found")
text = text.replace(status_old, status_new, 1)

text = text.replace(
    '            "• 9월 30일 RBP 개시 여부와 일정 변경",',
    '            "• FERC 5개월 정지 후 2027-02-28 효력 예정일·추가 절차 변경",',
    1,
)

compile(text, str(PATH), "exec")
PATH.write_text(text, encoding="utf-8")
print("PJM baseline + FERC large-load + capacity-market stress guard inserted")
