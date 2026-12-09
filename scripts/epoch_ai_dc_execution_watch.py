#!/usr/bin/env python3
from __future__ import annotations

import csv
import io
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

DATA_URL = "https://epoch.ai/data/data_centers/data_centers.csv"
TIMELINE_URL = "https://epoch.ai/data/data_centers/data_center_timelines.csv"
SOURCE_URL = "https://epoch.ai/data/ai-data-centers"

STATE = Path("data/epoch_ai_dc_execution_state.json")
OUT = Path("out")
ALERT = OUT / "epoch_ai_dc_execution_alert.txt"
PENDING = OUT / "epoch_ai_dc_execution_pending_state.json"
STATUS = OUT / "epoch_ai_dc_execution_status.md"

KST = ZoneInfo("Asia/Seoul")
HEADERS = {"User-Agent": "khs-watch/1.0 (+https://github.com/qedgwangju-dot/khs-watch)"}
FORMAT_VERSION = 4
CENSUS_STATE = Path("data/data_center_growth_state.json")


def fetch_text(url: str, timeout: int = 40) -> str:
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    return r.text


def rows_from_csv(url: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(fetch_text(url))))


def key(row: dict, *names: str) -> str:
    for name in names:
        if name in row and str(row.get(name) or "").strip():
            return str(row.get(name) or "").strip()
    return ""


def number(value) -> float | None:
    try:
        s = str(value or "").strip().replace(",", "")
        if not s:
            return None
        return float(s)
    except Exception:
        return None


def parse_date(value: str):
    value = str(value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(value[:10], fmt).date()
        except Exception:
            continue
    return None


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise RuntimeError("Epoch existing comparison state unreadable") from exc


def pct_change(new: float, old: float) -> float:
    return (new / old - 1) * 100 if old else 0.0



def census_context() -> dict | None:
    """Read the existing Census state, not an estimated monthly cash outlay."""
    try:
        d = json.loads(CENSUS_STATE.read_text(encoding="utf-8"))
        year, month = map(int, str(d["last_period"]).split("-"))
        now = datetime.now(KST)
        months_old = (now.year - year) * 12 + now.month - month
        yoy, mom = float(d["last_yoy_pct"]), float(d["last_mom_pct"])
        if not (0 <= months_old <= 3 and -100 <= yoy <= 2000 and -100 <= mom <= 2000):
            return None
        return {"period": d["last_period"], "yoy": yoy, "mom": mom}
    except (OSError, ValueError, TypeError, KeyError):
        return None


def pipeline_flow(old: dict, new: dict) -> dict:
    """Never equate falling not-yet-online capacity with falling new project plans."""
    if not old:
        return {"kind": "기준선", "plan": 0.0, "live": 0.0, "gap": 0.0,
                "added": None, "removed": None, "matched": None}
    plan = float(new["planned_it_mw_2030"]) - float(old.get("planned_it_mw_2030") or 0)
    live = float(new["current_it_mw"]) - float(old.get("current_it_mw") or 0)
    gap = float(new["remaining_it_mw"]) - float(old.get("remaining_it_mw") or 0)
    past_sites = old.get("site_capacity_snapshot_mw") or {}
    next_sites = new.get("site_capacity_snapshot_mw") or {}
    added = removed = matched = None
    if past_sites and next_sites:
        new_names = next_sites.keys() - past_sites.keys()
        lost_names = past_sites.keys() - next_sites.keys()
        both_names = past_sites.keys() & next_sites.keys()
        added = sum(float(next_sites[k]["planned"]) for k in new_names)
        removed = sum(float(past_sites[k]["planned"]) for k in lost_names)
        matched = sum(float(next_sites[k]["planned"]) - float(past_sites[k]["planned"]) for k in both_names)
        if abs((added - removed + matched) - plan) > 2:
            raise ValueError("Epoch aggregate and site-level plan revision mismatch")
    if plan <= -1000:
        kind = "계획 축소·자료 재분류 가능성 추가 검증 필요"
    elif plan >= 1000:
        kind = "추정 계획 용량 확대"
    elif abs(plan) < 200 and live >= 500 and gap <= -500:
        kind = "기존 계획의 가동 전환(사업 취소 신호 아님)"
    elif live <= -500:
        kind = "가동 추정치 감소·자료 재확인 필요"
    elif plan > 0.05:
        kind = "추정 계획 용량 확대(신규 포착·기존 계획 수정 포함)"
    elif plan < -0.05:
        kind = "추정 계획 용량 감소(추적 제외·수정 가능, 취소 미확정)"
    elif live > 0.05:
        kind = "추정 IT전력 증가(예정일 경과·모델 수정 포함)"
    elif live < -0.05:
        kind = "추정 IT전력 감소(원인 확인 필요)"
    else:
        kind = "추정 용량 변화 없음"
    return {"kind": kind, "plan": round(plan, 1), "live": round(live, 1),
            "gap": round(gap, 1), "added": added, "removed": removed, "matched": matched}


def power_delta_label(before, after, unit="MW"):
    """Same-metric prior-period comparison; never actual grid supply by inference."""
    if before is None or after is None:
        return "이전 비교 기준 없음"
    before=float(before); after=float(after); delta=round(after-before,1)
    if abs(delta)<0.05:
        return f"→ 변화 없음 · {after:,.0f}{unit}"
    sign="↑ 증가" if delta>0 else "↓ 감소"
    pct=f" ({delta/before*100:+.1f}%)" if before>0 else " (기존 0·비율 계산 불가)"
    return f"{sign} {delta:+,.0f}{unit}{pct} · {before:,.0f}→{after:,.0f}{unit}"


def regression_checks() -> None:
    """Test unit- and cohort-safe pipeline classification on each run."""
    assert power_delta_label(618,824).startswith("↑ 증가 +206MW (+33.3%)")
    assert power_delta_label(824,618).startswith("↓ 감소 -206MW (-25.0%)")
    assert power_delta_label(824,824).startswith("→ 변화 없음")
    assert power_delta_label(None,824)=="이전 비교 기준 없음"
    old = {"planned_it_mw_2030": 10000, "current_it_mw": 2000, "remaining_it_mw": 8000}
    online = {"planned_it_mw_2030": 10000, "current_it_mw": 3000, "remaining_it_mw": 7000}
    cut = {"planned_it_mw_2030": 8500, "current_it_mw": 2000, "remaining_it_mw": 6500}
    assert pipeline_flow(old, online)["kind"].startswith("기존 계획의 가동 전환")
    assert pipeline_flow(old, cut)["kind"].startswith("계획 축소")
    assert pipeline_flow(old, online)["plan"] == 0
    modest = {"planned_it_mw_2030": 10845, "current_it_mw": 2000, "remaining_it_mw": 8845}
    assert pipeline_flow(old, modest)["kind"].startswith("추정 계획 용량 확대")
    assert project_label("Goodnight") == "굿나이트(Goodnight)"
    assert project_label("New Unknown Proper Name") == "New Unknown Proper Name"
    assert "미확정" in owner_label("Google #speculative")
    assert evaluation_day(datetime(2026, 11, 30, 4, 22, tzinfo=KST)).isoformat() == "2026-11-29"
    anchor = {**old, "site_count": 79, "execution_ratio_pct": 20}
    quiet = {**anchor, "current_it_mw": 2200, "remaining_it_mw": 7800, "alert_reference": anchor}
    # 3% is below the existing 5% / 500MW gate for a 10GW anchor.
    cumulative_anchor = {**anchor, "current_it_mw": 10000, "planned_it_mw_2030": 30000, "remaining_it_mw": 20000, "execution_ratio_pct": 33.33}
    silent = {**cumulative_anchor, "current_it_mw": 10300, "alert_reference": cumulative_anchor}
    next_value = {**silent, "current_it_mw": 10600}
    assert not material_changes(cumulative_anchor, silent)
    assert material_changes(report_reference(silent), next_value)
    assert report_reference(quiet)["current_it_mw"] == 2000
    covered = {"site_capacity_snapshot_mw": {"A": {"current": 5, "planned": 10}, "B": {"current": 0, "planned": 5}}}
    partial = {"site_capacity_snapshot_mw": {"A": {"current": 5, "planned": 10}, "C": {"current": 0, "planned": 5}}}
    assert missing_coverage(covered, partial) == ["B"], "Same site count must not hide a missing project"
    assert not missing_coverage(covered, covered)
    complete = {**covered, "site_count": 2, "current_it_mw": 5,
                "planned_it_mw_2030": 15, "remaining_it_mw": 10, "execution_ratio_pct": 33.33}
    validate_snapshot(complete)
    try:
        validate_snapshot({**complete, "current_it_mw": 500})
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid aggregate slipped through")

    try:
        pipeline_flow(
            {**old, "site_capacity_snapshot_mw": {"A": {"planned": 10000}}},
            {**online, "site_capacity_snapshot_mw": {"A": {"planned": 8500}}})
    except ValueError:
        pass
    else:
        raise AssertionError("Unreconciled site/aggregate IT capacities slipped through")


def project_label(value: str) -> str:
    """Never translate an unfamiliar proper name as an ordinary sentence."""
    name = str(value or "").strip()
    return "굿나이트(Goodnight)" if name.casefold() == "goodnight" else (name or "프로젝트명 미확인")


def owner_label(value: str) -> str:
    """Epoch's Owner refers to chip ownership; preserve evidence tags."""
    text = str(value or "").strip()
    labels = {"confident": "높은 신뢰도 추정", "likely": "가능성 높음", "speculative": "추측·미확정"}
    return re.sub(r"\s*#(confident|likely|speculative)\b",
                  lambda m: f" ({labels[m.group(1).lower()]})", text, flags=re.I)


def reference_snapshot(data: dict) -> dict:
    """Small non-recursive snapshot of the last reported comparison point."""
    return {key: data[key] for key in (
        "format_version", "as_of_kst", "evaluation_date_utc", "source_hash",
        "site_count", "current_it_mw", "planned_it_mw_2030",
        "remaining_it_mw", "execution_ratio_pct", "site_capacity_snapshot_mw",
    ) if key in data}


def report_reference(old: dict) -> dict:
    reference = old.get("alert_reference")
    return reference if isinstance(reference, dict) and reference.get("site_count") else reference_snapshot(old)


def evaluation_day(now: datetime | None = None):
    # Align with the existing per-project Epoch watch (UTC calendar date).
    # A forecast date becoming current is NOT new evidence of commissioning.
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()



def build_snapshot() -> dict:
    center_text = fetch_text(DATA_URL)
    timeline_text = fetch_text(TIMELINE_URL)
    centers = list(csv.DictReader(io.StringIO(center_text)))
    timelines = list(csv.DictReader(io.StringIO(timeline_text)))
    if not centers or not timelines:
        raise ValueError("Epoch CSV empty or invalid")
    source_hash = hashlib.sha256((center_text + "\n" + timeline_text).encode("utf-8")).hexdigest()
    today = evaluation_day()
    cutoff = datetime(2030, 12, 31).date()

    us_names = set()
    owner = {}
    for row in centers:
        country = key(row, "Country", "country")
        if "united states" not in country.lower() and country.lower() not in {"usa", "us"}:
            continue
        name = key(row, "Name", "Data center", "Data Center", "name")
        if not name:
            continue
        us_names.add(name)
        owner[name] = key(row, "Owner", "owner")

    per_site = {}
    for row in timelines:
        name = key(row, "Data center", "Data Center", "Name", "name")
        if name not in us_names:
            continue
        d = parse_date(key(row, "Date", "date"))
        it = number(row.get("IT power (MW)") if "IT power (MW)" in row else row.get("IT Power (MW)"))
        if d is None or it is None or it < 0:
            continue
        item = per_site.setdefault(name, {"current": 0.0, "planned": 0.0, "current_date": None, "planned_date": None, "by_date": {}})
        earlier = item["by_date"].setdefault(d, it)
        if earlier != it:
            raise ValueError(f"Epoch conflicting same-date power value: {name} {d}")
        if d <= today and (item["current_date"] is None or d >= item["current_date"]):
            item["current"] = it
            item["current_date"] = d
        if d <= cutoff and (it > item["planned"] or (it == item["planned"] and (item["planned_date"] is None or d > item["planned_date"]))):
            item["planned"] = it
            item["planned_date"] = d

    eligible = {name: v for name, v in per_site.items() if v["planned"] > 0}
    current_mw = sum(v["current"] for v in eligible.values())
    planned_mw = sum(v["planned"] for v in eligible.values())
    ratio = current_mw / planned_mw * 100 if planned_mw else 0.0
    gap_mw = max(planned_mw - current_mw, 0.0)

    top_gap = []
    for name, v in eligible.items():
        gap = max(v["planned"] - v["current"], 0.0)
        if gap <= 0:
            continue
        top_gap.append({
            "name": name,
            "owner": owner.get(name, ""),
            "current_mw": round(v["current"], 1),
            "planned_mw": round(v["planned"], 1),
            "gap_mw": round(gap, 1),
            "planned_date": v["planned_date"].isoformat() if v["planned_date"] else None,
        })
    top_gap.sort(key=lambda x: x["gap_mw"], reverse=True)

    return {
        "format_version": FORMAT_VERSION,
        "source": "Epoch AI",
        "source_url": SOURCE_URL,
        "data_url": DATA_URL,
        "timeline_url": TIMELINE_URL,
        "as_of_kst": datetime.now(KST).isoformat(timespec="seconds"),
        "evaluation_date_utc": today.isoformat(),
        "source_hash": source_hash,
        "site_count": len(eligible),
        "current_it_mw": round(current_mw, 1),
        "planned_it_mw_2030": round(planned_mw, 1),
        "remaining_it_mw": round(gap_mw, 1),
        "execution_ratio_pct": round(ratio, 2),
        "top_remaining_sites": top_gap[:12],
        "site_capacity_snapshot_mw": {
            name: {"planned": round(v["planned"], 1), "current": round(v["current"], 1)}
            for name, v in sorted(eligible.items())
        },
    }


def material_changes(old: dict, new: dict) -> list[str]:
    if not old:
        return ["기준선 설정"]
    changes = []
    # A display-only change is not an investment or capacity event.
    old_current = float(old.get("current_it_mw") or 0)
    new_current = float(new.get("current_it_mw") or 0)
    old_plan = float(old.get("planned_it_mw_2030") or 0)
    new_plan = float(new.get("planned_it_mw_2030") or 0)
    old_ratio = float(old.get("execution_ratio_pct") or 0)
    new_ratio = float(new.get("execution_ratio_pct") or 0)
    old_sites = int(old.get("site_count") or 0)
    new_sites = int(new.get("site_count") or 0)

    if abs(new_current - old_current) >= 500 or (old_current and abs(pct_change(new_current, old_current)) >= 5):
        changes.append(f"Epoch 현재 추정 IT전력 {power_delta_label(old_current,new_current)} · 실제 전원 인가와 구분")
    if abs(new_plan - old_plan) >= 1000 or (old_plan and abs(pct_change(new_plan, old_plan)) >= 5):
        changes.append(f"2030 최종 계획 IT전력 {power_delta_label(old_plan,new_plan)} · 실제 발전/전원 인가 아님")
    if abs(new_ratio - old_ratio) >= 2.0:
        changes.append(f"추정 IT전력 비율 {old_ratio:.1f}%→{new_ratio:.1f}% ({new_ratio-old_ratio:+.1f}%p) · 건설 공정률 아님")
    if abs(new_sites - old_sites) >= 2:
        changes.append(f"미국 추적 사이트 {old_sites}곳 → {new_sites}곳")
    return changes


def build_alert(new: dict, changes: list[str], first: bool, flow: dict, census: dict | None, old: dict | None = None) -> str:
    title = "미국 AI 데이터센터 추정 IT전력 기준선" if first else "미국 AI 데이터센터 계획·가동 추정치 변화"
    current = float(new["current_it_mw"])
    planned = float(new["planned_it_mw_2030"])
    remaining = float(new["remaining_it_mw"])
    ratio = float(new["execution_ratio_pct"])

    prior = old or {}
    lines = [
        title,
        "",
        f"• 조회 {new.get('as_of_kst', '미확인')} · 시계열 기준일(UTC) {new.get('evaluation_date_utc', '미확인')}",
        f"• 비교 기준: 직전 중요 변화 보고 {prior.get('as_of_kst', '미확인')}",
        "▶ 전력 증가·감소 방향 (직전 보고 기준과 같은 지표 비교)",
        f"• Epoch 현재 추정 IT전력: {power_delta_label(prior.get('current_it_mw'),current)}",
        f"• 2030 최종 계획 IT전력: {power_delta_label(prior.get('planned_it_mw_2030'),planned)}",
        "• 실제 전력회사 공급·공식 전원 인가 MW 증가/감소: 이 자료만으로는 확인 불가",
        "• 추적대상 부지 추가·제외가 있는 경우 합계 증감에 포함될 수 있음",
        "• 예정일이 도래하면 모델상 현재 추정치가 자동 증가할 수 있으며 새 현장 가동 확인은 아님.",
        ("• 원천 CSV 동일: 기존 시계열의 기준일 경과에 따른 계산 변화"
         if prior.get("source_hash") and prior.get("source_hash") == new.get("source_hash")
         else "• 원천 갱신·예정일 경과의 기여도는 별도 확인 필요"),
        "",
        "▶ 한눈에 보기",
        f"• 현재 추정 IT전력: {current:,.0f}MW",
        f"• 2030년까지 계획 IT 전력: {planned:,.0f}MW",
        f"• 추정 가동/2030 계획 IT전력 비율: {ratio:.1f}% (건설 공정률 아님)",
        f"• 미가동 계획량: {remaining:,.0f}MW ({100-ratio:.1f}%) · 착공 전/건설 중 미분리",
        f"• 추적 미국 AI 데이터센터: {int(new['site_count'])}곳",
        "",
        "■ 이번 변화",
    ]
    for ch in changes[:6]:
        lines.append(f"• {ch}")

    lines += [
        "",
        "■ 신규 투자와 기존 사업 가동 전환 구분",
        f"• Epoch 현재 추정 IT전력: {power_delta_label(prior.get('current_it_mw'),current)}",
        f"• Epoch 2030 계획 IT전력: {power_delta_label(prior.get('planned_it_mw_2030'),planned)}",
        f"• 아직 미가동 계획량 증감: {flow['gap']:+,.0f}MW · 이 값 감소는 취소 확정이 아님",
        f"• 단계 판정: {flow['kind']}",
    ]
    if flow["matched"] is not None:
        lines.append(
            f"• 신규 포착 프로젝트 +{flow['added']:,.0f}MW"
            f" / 추적 제외 프로젝트 -{flow['removed']:,.0f}MW"
            f" / 기존 프로젝트 계획 수정 {flow['matched']:+,.0f}MW"
        )
    previous_sites = prior.get("site_capacity_snapshot_mw") or {}
    current_sites = new.get("site_capacity_snapshot_mw") or {}
    if previous_sites and current_sites:
        changed_sites = []
        for name in previous_sites.keys() & current_sites.keys():
            before = previous_sites[name]
            after = current_sites[name]
            for metric, label in (("current", "현재 추정"), ("planned", "계획")):
                delta = float(after[metric]) - float(before[metric])
                if abs(delta) >= 100:
                    changed_sites.append((abs(delta), f"• {project_label(name)} {label}: {power_delta_label(before[metric], after[metric])}"))
        if changed_sites:
            lines += ["", "■ 개별 프로젝트 변동(100MW 이상)"]
            lines.extend(line for _, line in sorted(changed_sites, reverse=True))
    if census:
        lines.append(
            f"• Census 민간 데이터센터 건설지출({census['period']}, 계절조정 연율):"
            f" 전월 {census['mom']:+.1f}%, 전년 {census['yoy']:+.1f}%"
        )
    lines += [
        "• BNEF의 미국 전체 착공 전/건설 중/가동 GW와 Epoch의"
        " 일부 AI 프로젝트 IT전력 MW는 표본·범위가 달라 합산하지 않습니다.",
        "• 미가동 계획 감소만으로 착공 전 계획 감소·취소를 확정하지 않습니다.",
        "",
        "■ 해석",
        "• Epoch 추정 가동 IT전력 ÷ 2030 추정 계획 IT전력의 비율을 봅니다.",
        "• 비율은 추정 가동 증가 또는 계획량 감소로 상승할 수 있으며 공식 전원 인가·계통 접속·고객 검수의 증거는 아닙니다.",
        "• 계획만 커지고 추정 가동이 정체되면 전원 인가·건설·냉각 병목을 별도 확인합니다.",
        "",
        "■ 미가동 전력 상위 프로젝트",
    ]
    for row in new.get("top_remaining_sites", [])[:6]:
        project_name = project_label(row.get("name", ""))
        owner_name = owner_label(row.get("owner", ""))
        own = f" · 칩 소유 추정 {owner_name}" if owner_name else " · 칩 소유 미기재"
        lines.append(
            f"• {project_name}{own}: 현재 {row['current_mw']:,.0f}MW / 계획 {row['planned_mw']:,.0f}MW "
            f"→ 잔여 {row['gap_mw']:,.0f}MW"
        )

    lines += [
        "",
        "■ 주의",
        "• 에포크AI는 고해상도 위성영상·허가·공시·공개자료와 자체 모델을 결합한 독립 추정치입니다.",
        "• 전력회사 공식 전원 인가 MW나 기업 공시 확정치와 동일한 통계가 아니므로 방향·실행 속도 확인용으로 사용합니다.",
        f"원문: {SOURCE_URL}",
    ]
    return "\n".join(lines) + "\n"



def missing_coverage(old: dict, new: dict) -> list[str]:
    """Never convert a vanished previously covered project to zero MW."""
    expected = set((old.get("site_capacity_snapshot_mw") or {}).keys())
    expected.update((report_reference(old).get("site_capacity_snapshot_mw") or {}).keys())
    incident = old.get("coverage_incident") or {}
    if incident.get("correction_pending"):
        expected.update(incident.get("missing_sites") or [])
    seen = set((new.get("site_capacity_snapshot_mw") or {}).keys())
    return sorted(expected - seen)


def validate_snapshot(new: dict) -> None:
    import math
    sites = new.get("site_capacity_snapshot_mw") or {}
    if not sites or new.get("site_count") != len(sites):
        raise ValueError("Epoch invalid site coverage")
    current = planned = 0.0
    for name, row in sites.items():
        c, p = float(row["current"]), float(row["planned"])
        if not name or not math.isfinite(c) or not math.isfinite(p) or c < 0 or p <= 0 or c > p + 0.1:
            raise ValueError(f"Epoch invalid IT power: {name}")
        current += c
        planned += p
    for field, expected in (("current_it_mw", current), ("planned_it_mw_2030", planned),
                            ("remaining_it_mw", planned-current)):
        value = float(new[field])
        # Each site and aggregate are rounded separately to 0.1 MW.
        if not math.isfinite(value) or abs(value-expected) > max(0.2, 0.05*(len(sites)+1)):
            raise ValueError(f"Epoch aggregate mismatch: {field}")
    ratio = float(new["execution_ratio_pct"])
    if not math.isfinite(ratio) or abs(ratio - current/planned*100) > 0.1:
        raise ValueError("Epoch invalid execution ratio")


def recover_coverage(old: dict) -> dict:
    """Re-fetch both CSVs once if a previously covered name disappears."""
    new = build_snapshot()
    validate_snapshot(new)
    missing = missing_coverage(old, new)
    if missing:
        new = build_snapshot()
        validate_snapshot(new)
        missing = missing_coverage(old, new)
    if missing:
        raise ValueError("Epoch incomplete coverage after retry; missing=" + ", ".join(missing))
    return new


def main() -> int:
    OUT.mkdir(exist_ok=True)
    for p in (ALERT, PENDING, STATUS):
        p.unlink(missing_ok=True)

    regression_checks()
    old = load_state()
    # Recover an API-confirmed image delivery even if the later bulk state
    # commit failed. The journal is fetched by the existing main sync step.
    delivery_journal = Path("data/epoch_ai_dc_execution_delivery.json")
    if delivery_journal.exists():
        from send_epoch_ai_dc_execution_images import restore_confirmed
        old = restore_confirmed(old, json.loads(delivery_journal.read_text(encoding="utf-8")))
    reference = report_reference(old)
    try:
        new = recover_coverage(old)
        flow = pipeline_flow(reference, new)
    except Exception as exc:
        # Preserve the baseline and allow the other live monitors to run.
        if not old or not all(k in old for k in ("site_count", "current_it_mw", "planned_it_mw_2030")):
            raise
        held = {**old, "last_check_status": "source_error",
                "last_checked_at_kst": datetime.now(KST).isoformat(timespec="seconds"),
                "source_errors": [f"{type(exc).__name__}: {exc}"]}
        PENDING.write_text(json.dumps(held, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        STATUS.write_text(
            "# Epoch AI 투자 사이클 감시\n\n"
            f"- 원천 오류: {type(exc).__name__}: {exc}\n"
            "- 기준선 유지·신규 알림 미발송·다른 감시는 계속 진행\n",
            encoding="utf-8",
        )
        print(f"epoch_ai_dc_execution source_error={type(exc).__name__} baseline_held=True alert=False")
        return 0
    census = census_context()
    changes = material_changes(reference, new)
    incident = old.get("coverage_incident") or {}
    correction = bool(incident.get("correction_pending"))
    if correction:
        changes.insert(0, "정정: 12월 9일 16:21 보고의 누락 프로젝트를 재조회해 비교 가능 표본을 복구했습니다. 앞선 감소 수치는 실제 투자 취소로 해석하지 않습니다.")
    first = not bool(reference)
    should_alert = bool(changes)

    if should_alert:
        report = build_alert(new, changes, first, flow, census, reference)
        if correction:
            report = "미국 AI 데이터센터 집계 누락 정정\n\n" + report
        ALERT.write_text(report, encoding="utf-8")
    # Existing workflow saves this candidate only after Telegram send succeeds.
    # On a quiet run, retain the report anchor so increments accumulate.
    new["alert_reference"] = reference_snapshot(new) if should_alert else reference
    new["last_check_status"] = "new_change" if should_alert else "no_meaningful_change"
    new["last_checked_at_kst"] = new["as_of_kst"]
    new["source_errors"] = []
    if old.get("reference_reconciliation"):
        new["reference_reconciliation"] = old["reference_reconciliation"]
    if old.get("image_delivery_receipt"):
        new["image_delivery_receipt"] = old["image_delivery_receipt"]
    if incident:
        new["coverage_incident"] = dict(incident)
        if correction:
            new["coverage_incident"].update(
                correction_pending=False, corrected_at_kst=new["as_of_kst"])
    PENDING.write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    STATUS.write_text(
        "# 미국 AI 데이터센터 실제 가동률 감시\n\n"
        f"- 추적 사이트: **{new['site_count']}곳**\n"
        f"- 현재 IT 전력: **{new['current_it_mw']:,.1f}MW**\n"
        f"- 2030 계획 IT 전력: **{new['planned_it_mw_2030']:,.1f}MW**\n"
        f"- 실행률: **{new['execution_ratio_pct']:.2f}%**\n"
        f"- 미가동 계획량(착공 전/건설 중 구분 불가): **{new['remaining_it_mw']:,.1f}MW**\n"
        f"- 계획 증감: **{flow['plan']:+,.1f}MW**, 추정 IT전력 증감: **{flow['live']:+,.1f}MW** (실제 공급 증감 아님)\n"
        f"- 투자 사이클 판정: **{flow['kind']}**\n"
        f"- 중요 변화: **{len(changes)}건**\n"
        f"- 알림: **{'예' if should_alert else '아니오'}**\n",
        encoding="utf-8",
    )
    print(
        f"epoch_ai_dc_execution sites={new['site_count']} current={new['current_it_mw']:.1f} "
        f"planned={new['planned_it_mw_2030']:.1f} ratio={new['execution_ratio_pct']:.2f} "
        f"changes={len(changes)} alert={should_alert}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
