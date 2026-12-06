#!/usr/bin/env python3
"""Compatibility entrypoint for the semantic Deep Fission v3 watcher.

Additional live guards:
- suppress recycled semantic facts repeated in unrelated press releases;
- keep alert content in Korean except identifiers/official acronyms;
- preserve the same information while grouping it for fast Telegram reading.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil

import deep_fission_watch_v3 as v3

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "out"
OLD_STATE = DATA / "deep_fission_watch_state.json"
OLD_PENDING = OUT / "deep_fission_watch_state_pending.json"
OLD_ALERT = OUT / "deep_fission_alert.md"
OLD_STATUS = OUT / "deep_fission_status.md"
OLD_ERRORS = OUT / "deep_fission_errors.log"
FALSE_EVENT_IDS = {"customer-pipeline:2026-08-25"}


def load_old_state() -> dict:
    if not OLD_STATE.exists():
        return {}
    try:
        return json.loads(OLD_STATE.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError("기존 Deep Fission 상태파일 손상: 초기화하지 않고 실행 보류") from exc


def prepare_state() -> None:
    """Carry the semantic v3 state through filenames used by the existing workflow."""
    state = load_old_state()
    if OLD_STATE.exists() and state.get("version") != 3:
        raise RuntimeError("운영 상태 버전 불일치: 초기화 금지")
    v3.STATE.unlink(missing_ok=True)
    if state.get("version") == 3:
        sent = state.get("sent_event_ids") or []
        state["sent_event_ids"] = [eid for eid in sent if eid not in FALSE_EVENT_IDS]
        v3.STATE.parent.mkdir(parents=True, exist_ok=True)
        v3.STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def install_parsons_guard() -> None:
    """Do not mark the full non-nuclear demo complete before deployment prerequisites."""
    original = v3.extract_parsons_state

    def guarded(text: str) -> dict[str, bool]:
        state = original(text)
        if not state.get("poc_depth_reached") or not state.get("prototype_underground_deployed"):
            state["non_nuclear_demo_complete"] = False
        return state

    v3.extract_parsons_state = guarded


def install_press_guard() -> None:
    """Suppress old milestones repeated as boilerplate in unrelated new releases."""
    original = v3.classify_press
    baseline = load_old_state()
    prior_press = baseline.get("press_urls") or {}
    had_185_pipeline = any(
        "18.5" in v3.norm(str(title)) and "customer pipeline" in v3.norm(str(title))
        for title in prior_press.values()
    )

    def guarded(title: str, text: str, url: str):
        events = original(title, text, url)
        title_low = v3.norm(title)
        body_low = v3.norm(text)

        # A new HR/IR/other release may repeat the old 18.5 GW company boilerplate.
        # Customer-pipeline alerts require the release title itself to signal a customer/power-site update.
        pipeline_title_signal = any(
            token in title_low
            for token in ["customer pipeline", "customer", "power site", "letter of intent", "loi", "gigawatt"]
        )
        if not pipeline_title_signal:
            events = [item for item in events if not item[0].startswith("customer-pipeline:")]

        # 18.5 GW was already officially announced on June 24, 2026.
        # Do not create a fresh event merely because a later release repeats the same number/LOI status.
        if had_185_pipeline and "18.5" in body_low:
            events = [item for item in events if not item[0].startswith("customer-pipeline:")]

        return events

    v3.classify_press = guarded


REPLACEMENTS = [
    ("고객 pipeline", "잠재 고객 프로젝트 규모"),
    ("pipeline", "잠재 고객 프로젝트 규모"),
    ("non-binding LOI", "구속력 없는 의향서(LOI)"),
    ("non-binding", "구속력 없음"),
    ("named customer", "실명 고객"),
    ("binding PPA/offtake", "구속력 있는 전력구매계약(PPA)·오프테이크 계약"),
    ("definitive agreement", "본계약"),
    ("counterparty", "계약 상대방"),
    ("Nuclear Safety Design Agreement(NSDA)", "원자력 안전설계협약(NSDA)"),
    ("Nuclear Safety Design Agreement", "원자력 안전설계협약"),
    ("DOE authorization", "DOE 승인"),
    ("authorization", "승인"),
    ("prototype reactor canister", "시제품 원자로 용기"),
    ("prototype canister", "시제품 원자로 용기"),
    ("prototype", "시제품"),
    ("commercial-scale", "상업 규모"),
    ("borehole integrity", "시추공 건전성"),
    ("borehole", "시추공"),
    ("Parsons PoC", "파슨스 개념검증(PoC)"),

    ("Combined License", "통합허가"),
    ("combined license", "통합허가"),
    ("pre-application", "사전 신청 단계"),
    ("docketing", "정식 접수"),
    ("review schedule", "심사 일정"),
    ("review", "심사"),
    ("RAI", "추가정보요청(RAI)"),
    ("hearing/EIS", "청문·환경영향평가(EIS)"),
    ("fuel loading", "연료 장전"),
    ("commercial licensing", "상업 허가"),
    ("full-power", "전출력"),
    ("full power", "전출력"),
    ("public offering", "주식 공모"),
    ("financing", "자금조달"),
    ("power purchase", "전력구매"),
    ("final investment decision", "최종투자결정(FID)"),
    ("cash flow", "현금흐름"),
    ("MW·가격·착공시점", "계약 용량(MW)·가격·착공 시점"),
    ("MW·가격·착공 시점", "계약 용량(MW)·가격·착공 시점"),
]


def koreanize(value: str) -> str:
    text = value
    for src, dst in REPLACEMENTS:
        text = text.replace(src, dst)
    text = re.sub(r"(?<!개념검증\()\bPoC\b", "개념검증(PoC)", text)
    text = re.sub(r"(?<!의향서\()\bLOI\b", "의향서(LOI)", text)
    text = re.sub(r"(?<!전력구매계약\()\bPPA\b", "전력구매계약(PPA)", text)
    text = re.sub(r"\bofftake\b", "오프테이크 계약", text, flags=re.I)
    text = re.sub(r"\bcontract\b", "계약", text, flags=re.I)
    text = re.sub(r"\border\b", "수주", text, flags=re.I)
    text = re.sub(r"\bcustomer\b", "고객", text, flags=re.I)
    text = re.sub(r"\bdrilling\b", "시추", text, flags=re.I)
    text = re.sub(r"\bdeployment\b", "배치", text, flags=re.I)
    text = re.sub(r"\btesting\b", "시험", text, flags=re.I)
    text = re.sub(r"\btest\b", "시험", text, flags=re.I)
    text = re.sub(r"\bcommercial\b", "상업", text, flags=re.I)
    return text


def translate_generic_release_fact(value: str) -> str:
    prefix = "신규 공식 보도자료 발표:"
    if not value.startswith(prefix):
        return value
    title = value[len(prefix):].strip().lower()
    if "public offering" in title:
        return "주식 공모 관련 신규 공식 보도자료 발표"
    if "financing" in title:
        return "자금조달 관련 신규 공식 보도자료 발표"
    if "power purchase" in title or "ppa" in title:
        return "전력구매계약(PPA) 관련 신규 공식 보도자료 발표"
    if "final investment decision" in title:
        return "최종투자결정(FID) 관련 신규 공식 보도자료 발표"
    if "combined license" in title:
        return "NRC 통합허가 관련 신규 공식 보도자료 발표"
    if "contract" in title or "order" in title:
        return "계약·수주 관련 신규 공식 보도자료 발표"
    return "Deep Fission의 중요 사업 관련 신규 공식 보도자료 발표"


def format_one_alert(block: str) -> str:
    fields: dict[str, str] = {}
    header = ""
    for raw in block.splitlines():
        line = raw.strip()
        if line.startswith("[Deep Fission 중요 변화"):
            header = line
            continue
        m = re.match(r"^- ([^:]+):\s*(.*)$", line)
        if m:
            fields[m.group(1).strip()] = m.group(2).strip()

    def scalar(key, fallback=""):
        raw = fields.get(key, "")
        if not raw:
            return fallback
        try:
            val = json.loads(raw)
            return koreanize(val) if isinstance(val, str) else fallback
        except (ValueError, TypeError):
            return koreanize(raw)

    def points(key):
        try:
            val = json.loads(fields.get(key, "[]"))
            return [koreanize(x.strip()) for x in val if isinstance(x, str) and x.strip()] if isinstance(val, list) else []
        except (ValueError, TypeError):
            return []

    def plain(key):
        return koreanize(fields.get(key, "").strip())

    fact = koreanize(translate_generic_release_fact(fields.get("새 사실", "")))
    title = scalar("제목", fact or "중요 변화")
    # Generic headline must retain identifiable title rather than erase the event.
    if title.startswith("신규 공식 보도자료 발표:"):
        title = fact
    direction = plain("방향") or "세부 조건 확인 전 판단 보류"
    verdict = plain("판정") or "확인 상태 미표시"
    stage = plain("단계") or "단계 미확인"
    transition = plain("이전 → 현재")
    explanation = plain("쉬운 해석")
    market = plain("시장 영향")
    details = plain("세부 내용")
    facts = points("확인 사실 목록") or ([fact] if fact else [])
    # Avoid reprinting the same summary as a separate fact.
    facts = list(dict.fromkeys(facts))
    stage_items = points("현재 단계 목록")
    impact_items = points("영향 목록")
    commercial = points("사업 연결 목록")
    korea = points("한국 기업 목록") or ([plain("한국 기업 연결")] if plain("한국 기업 연결") else [])
    risks = points("위험 목록") or ([plain("실패 경로")] if plain("실패 경로") else [])
    follow = points("후속 확인 목록") or ([plain("다음 확인")] if plain("다음 확인") else [])
    original_title = scalar("원문 제목")

    def section(label, lines, bullet=True):
        rows = [x for x in lines if x]
        if rows:
            return [label, *[("• " + x) if bullet else x for x in rows]]
        return []

    blocks = [
        [
            f"[Deep Fission(FISN) | {title}]",
            f"판정: {direction}",
            f"확인: {verdict} · {stage}",
            f"조회: {header.removeprefix('[Deep Fission 중요 변화 | ').removesuffix(']') if header else v3.kst_now()}",
        ],
        section("■ 한눈에 보기", [
            ("핵심: " + explanation) if explanation else ("핵심: " + fact if fact else ""),
            ("기존 → 신규: " + transition) if transition else "",
        ]),
        section("■ 새로 확인된 사실", [
            *facts,
            details if details and details not in facts else "",
            ("원문 제목(식별용): " + original_title) if original_title else "",
        ]),
        section("■ 현재 사업·인허가 단계", stage_items or [stage]),
        section("■ 시장·실적 영향", [
            *impact_items,
            market,
            ("바뀐 축: " + plain("바뀐 축")) if plain("바뀐 축") else "",
        ]),
        section("■ 실제 매출 연결·기존 사업", commercial),
        section("■ 한국 기업 연결", korea),
        section("■ 위험·아직 확정되지 않은 것", risks),
        section("■ 다음 확인·시간표", follow),
    ]
    sources = [
        ("발표·공시일: " + fields["공식일"]) if fields.get("공식일") else "",
        ("출처: " + plain("출처")) if plain("출처") else "",
        ("원문: " + fields["링크"]) if fields.get("링크") else "",
        ("공시 원문: " + fields["보조 링크"]) if fields.get("보조 링크") else "",
    ]
    try:
        refs = json.loads(fields.get("추가 근거", "[]"))
        if isinstance(refs, list):
            for pair in refs:
                if isinstance(pair, list) and len(pair) == 2 and all(isinstance(x,str) for x in pair):
                    if re.fullmatch(r"https?://\S+", pair[1]):
                        sources.append(f"근거({pair[0]}): {pair[1]}")
    except (ValueError, TypeError):
        pass
    blocks.append(section("■ 날짜·원문 근거",sources,bullet=False))
    return "\n\n".join("\n".join(x for x in group if x) for group in blocks if group)


def self_test_readability():
    sample = v3.message(
        "규제 심사 지원 약정", "사전 협의", "심사 지원", "2026-12-04", "인허가",
        "실제 신청", "공식 발표", "https://example.org/release",
        direction="조건부 긍정", explanation="정식 접수 결정과 최종 허가는 다름.",
        headline="심사 지원 약정", facts=["첫 번째 핵심", "두 번째 핵심"],
        stage_points=["현재 사전신청", "최종 허가 미확정"],
        impact_points=["실제 수주 없음"], commercial_points=["기존 사업은 조건부"],
        next_points=["NRC 신청", "DOE 실증 병행"], extra_sources=[("공식 근거","https://example.org/source")],
    )
    formatted = format_alert_korean(sample)
    assert formatted.startswith("[Deep Fission(FISN) | 심사 지원 약정]\n판정: 조건부 긍정")
    assert "\n\n■ 새로 확인된 사실\n• 첫 번째 핵심\n• 두 번째 핵심" in formatted
    assert "■ 현재 사업·인허가 단계" in formatted and "■ 실제 매출 연결·기존 사업" in formatted
    assert "근거(공식 근거): https://example.org/source" in formatted
    assert "개념검증(개념검증(PoC))" not in koreanize("개념검증(PoC)")
    legacy = format_alert_korean(v3.message("실제 임계 도달", "전", "후", "", "실증", "출력시험", "공식", "https://example.org"))
    assert "실제 임계 도달" in legacy and "출력시험" in legacy and "■ 시장·실적 영향" in legacy
    print("deep_fission_readable_alert_regression=passed")


def format_alert_korean(text: str) -> str:
    blocks = re.split(r"(?=\[Deep Fission 중요 변화 \|)", text)
    rendered = [format_one_alert(x.strip()) for x in blocks if x.strip()]
    return "\n\n".join(rendered).strip() + ("\n" if rendered else "")


def publish_compat_artifacts() -> None:
    if v3.PENDING.exists():
        shutil.copyfile(v3.PENDING, OLD_PENDING)

    if v3.ALERT.exists() and v3.ALERT.read_text(encoding="utf-8").strip():
        text = v3.ALERT.read_text(encoding="utf-8")
        OLD_ALERT.write_text(format_alert_korean(text), encoding="utf-8")
    else:
        OLD_ALERT.unlink(missing_ok=True)

    if v3.STATUS.exists():
        shutil.copyfile(v3.STATUS, OLD_STATUS)
    if v3.ERRORS.exists():
        shutil.copyfile(v3.ERRORS, OLD_ERRORS)
    else:
        OLD_ERRORS.unlink(missing_ok=True)


def main() -> int:
    prepare_state()
    install_parsons_guard()
    install_press_guard()
    rc = v3.main()
    if "--mode" in __import__("sys").argv and "self-test" in __import__("sys").argv:
        self_test_readability()
        return rc
    publish_compat_artifacts()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
