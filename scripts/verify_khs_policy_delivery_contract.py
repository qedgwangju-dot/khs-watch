#!/usr/bin/env python3
"""Contract tests for KHS policy Telegram delivery quality.

These checks encode regressions that already reached Telegram once:
raw English titles, low-impact FCC administrative notices, and wrong sector
explanations. The workflow runs this before sending Telegram alerts.
"""

from __future__ import annotations

import datetime as dt
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote
from zoneinfo import ZoneInfo

import khs_article_detail
import khs_china_supply_impact
import khs_policy_alert_explainer
from khs_compact_text import compact_prose_lines, concise_text
import khs_policy_alert_guardrails
import khs_policy_alert_router
import khs_domestic_stablecoin_policy_watch
import khs_domestic_telecom_policy_watch
import khs_nuclear_policy_watch
import khs_policy_runtime_patch
import khs_policy_seen_finalize
import khs_policy_telegram_formatter
import khs_policy_telegram_delivery
import khs_policy_watch
import khs_telegram_delivery_guard
import khs_trusted_policy_news_watch
import korea_presidential_postprocess


OUT_DIR = Path("out")
POLICY_FILES = [
    OUT_DIR / "khs_policy_watch_alerts.json",
    OUT_DIR / "khs_policy_watch_alert.md",
    OUT_DIR / "khs_policy_watch_alert_title.txt",
    OUT_DIR / "khs_policy_watch.md",
]
ROOT = Path(__file__).resolve().parents[1]
POLICY_WORKFLOW = ROOT / ".github" / "workflows" / "khs-policy-watch.yml"
COMPACT_PROSE_PREFIXES = (
    "- 핵심:",
    "- 핵심 내용:",
    "- 핵심 근거:",
    "- 확인 근거:",
    "- 투자 관점:",
    "- 투자 영향:",
    "- 투자 포인트:",
    "- 한국장:",
    "- 한국장 영향:",
    "- 실패 신호:",
)


def assert_compact_prose_limit(body: str, context: str, limit: int = 240) -> None:
    errors: list[str] = []
    for line in body.splitlines():
        stripped = line.strip()
        for prefix in COMPACT_PROSE_PREFIXES:
            if stripped.startswith(prefix):
                value = stripped.removeprefix(prefix).strip()
                if len(value) > limit:
                    errors.append(f"{prefix} {len(value)}자")
        if stripped.startswith("- 반영/반대:"):
            value = stripped.removeprefix("- 반영/반대:").strip()
            for part in value.split(" / ", 1):
                if len(part.strip()) > limit:
                    errors.append(f"- 반영/반대: {len(part.strip())}자")
    if errors:
        raise AssertionError(f"{context} readable prose exceeded {limit} chars: {errors}")


def assert_fcc_space_nepa_and_satellite_spectrum_are_monitored() -> None:
    rules = {rule.key: rule for rule in khs_trusted_policy_news_watch.STORY_RULES}
    required_keys = {
        "us_fcc_space_nepa_reform",
        "us_fcc_satellite_spectrum_abundance",
        "us_fcc_satellite_spectrum_followon_fnprm",
    }
    missing = required_keys.difference(rules)
    if missing:
        raise AssertionError(f"FCC space-policy rules missing: {sorted(missing)}")

    official_text = khs_trusted_policy_news_watch.OFFICIAL_TEXT_STORIES
    expected_official_docs = {
        "us_fcc_space_nepa_reform": "FCC 26-64",
        "us_fcc_satellite_spectrum_abundance": "FCC 26-65",
        "us_fcc_satellite_spectrum_followon_fnprm": "FCC 26-65",
    }
    for key, document_number in expected_official_docs.items():
        rows = official_text.get(key, ())
        if not any(document_number == row[2] and "docs.fcc.gov/public/attachments/" in row[0] for row in rows):
            raise AssertionError(f"FCC official text source missing: {key} {document_number}")
        if khs_trusted_policy_news_watch.RULE_MAX_AGE_HOURS.get(key, 0) < 24 * 7:
            raise AssertionError(f"FCC recovery window missing: {key}")

    nepa = rules["us_fcc_space_nepa_reform"]
    if "FAA" not in nepa.counter or "모든 환경규제" not in nepa.counter:
        raise AssertionError("FCC NEPA rule must preserve the FAA/limited-scope caveat")
    for marker in ("발사", "배치", "우주국", "NEPA", "안테나 구조물 등록", "주요 연방행위"):
        if marker not in (nepa.core + nepa.point + nepa.counter):
            raise AssertionError(f"FCC NEPA monitoring context missing: {marker}")

    spectrum = rules["us_fcc_satellite_spectrum_abundance"]
    for marker in ("1,050MHz", "12.7", "42", "550MHz", "500MHz", "게이트웨이"):
        if marker not in (spectrum.title + spectrum.core + spectrum.point + spectrum.follow_up):
            raise AssertionError(f"FCC satellite-spectrum monitoring context missing: {marker}")

    followon = rules["us_fcc_satellite_spectrum_followon_fnprm"]
    for marker in ("1,450MHz", "138.25GHz", "FNPRM", "최종"):
        if marker not in (followon.title + followon.core + followon.point + followon.counter + followon.follow_up):
            raise AssertionError(f"FCC follow-on spectrum monitoring context missing: {marker}")

    all_queries = " ".join(nepa.google_queries + spectrum.google_queries + followon.google_queries)
    if "FCC 26-55" in all_queries or "FCC 26-65" in all_queries:
        raise AssertionError("Unverified FCC order numbers must not be hard-coded into space-policy search queries")

    nepa_item = {
        "title": "FCC adopts NEPA reform for space-based operations and satellite deployment",
        "description": "Space-based operations are not major Federal actions under NEPA.",
        "source": "Federal Communications Commission",
        "link": "https://www.fcc.gov/document/example-nepa",
    }
    nepa_proposal = {
        "title": "FCC proposes NEPA reform for space-based operations and satellite deployment",
        "description": "Notice of proposed rulemaking on major Federal actions under NEPA.",
        "source": "Federal Communications Commission",
        "link": "https://www.fcc.gov/document/example-nepa-proposal",
    }
    spectrum_item = {
        "title": "FCC adopts Satellite Spectrum Abundance order opening 1,050 megahertz",
        "description": "The order opens 12.7-13.25 GHz and 42-42.5 GHz for satellite broadband.",
        "source": "Federal Communications Commission",
        "link": "https://www.fcc.gov/document/example-spectrum",
    }
    followon_item = {
        "title": "FCC seeks comment on 1,450 megahertz and 138.25 gigahertz for satellite communications",
        "description": "Further Notice of Proposed Rulemaking for Ku, Ka and D-band satellite use.",
        "source": "Federal Communications Commission",
        "link": "https://www.fcc.gov/document/example-spectrum-fnprm",
    }
    followon_final = dict(followon_item)
    followon_final["title"] = "FCC adopts final rule opening 1,450 megahertz and 138.25 gigahertz for satellite communications"

    if khs_trusted_policy_news_watch.semantic_policy_event_key(nepa_item) != "us-fcc-space-nepa-adopted":
        raise AssertionError("FCC space NEPA adopted semantic event key is not stable")
    if khs_trusted_policy_news_watch.semantic_policy_event_key(nepa_proposal) != "us-fcc-space-nepa-proposal":
        raise AssertionError("FCC space NEPA proposal must remain distinct from adoption")
    if khs_trusted_policy_news_watch.semantic_policy_event_key(spectrum_item) != "us-fcc-satellite-spectrum-abundance-adopted":
        raise AssertionError("FCC satellite spectrum semantic event key is not stable")
    if khs_trusted_policy_news_watch.semantic_policy_event_key(followon_item) != "us-fcc-satellite-spectrum-followon-proposal":
        raise AssertionError("FCC follow-on spectrum proposal semantic event key is not stable")
    if khs_trusted_policy_news_watch.semantic_policy_event_key(followon_final) != "us-fcc-satellite-spectrum-followon-final":
        raise AssertionError("FCC follow-on final rule must become a new semantic stage")

    status, detail = khs_trusted_policy_news_watch.alert_confirmation_status(nepa, [nepa_item])
    if status != "공식 확인" or "FCC" not in detail:
        raise AssertionError("First-party FCC NEPA item did not upgrade to official-source confirmation")
    status, detail = khs_trusted_policy_news_watch.alert_confirmation_status(spectrum, [spectrum_item])
    if status != "공식 확인" or "FCC" not in detail:
        raise AssertionError("First-party FCC spectrum item did not upgrade to official-source confirmation")
    status, detail = khs_trusted_policy_news_watch.alert_confirmation_status(followon, [followon_item])
    if status != "공식 확인" or "FCC" not in detail:
        raise AssertionError("First-party FCC follow-on spectrum item did not upgrade to official-source confirmation")


def assert_dpa_grid_delivery_semantic_dedupe() -> None:
    """Lock the DOE/Office-of-Electricity DPA story to one Telegram event."""
    now = dt.datetime(2026, 10, 6, 0, 0, tzinfo=dt.timezone.utc)
    sent_state: dict = {}
    sent_payloads: list[str] = []
    checkpoints: list[dict] = []

    def send(text: str) -> int:
        sent_payloads.append(text)
        return 900 + len(sent_payloads)

    def checkpoint(receipt: dict) -> None:
        checkpoints.append(dict(receipt))

    base_title = "미국 전력망·전력기기 정책 중요 변화"
    base_a = [
        "미국, DPA 제303조로 변압기·송전선·도체·변전소·고압차단기 공급망의 미국 내 생산능력 확대"
    ]
    base_b = [
        "미 에너지부 전력국: Defense Production Act Section 303 grid equipment support for transformer, transmission line, substation and capacitor bank production"
    ]
    first = khs_policy_telegram_delivery.deliver_policy_parts(
        base_a,
        digest="raw-doe-news",
        route="policy",
        title=base_title,
        sent_state=sent_state,
        now_utc=now,
        dedupe_hours=48,
        send=send,
        checkpoint=checkpoint,
    )
    second = khs_policy_telegram_delivery.deliver_policy_parts(
        base_b,
        digest="raw-office-of-electricity-news",
        route="policy",
        title=base_title,
        sent_state=sent_state,
        now_utc=now + dt.timedelta(minutes=1),
        dedupe_hours=48,
        send=send,
        checkpoint=checkpoint,
    )
    if first["new_message_ids"] != [901]:
        raise AssertionError(f"DPA Section 303 first delivery was not confirmed once: {first}")
    if second["new_message_ids"]:
        raise AssertionError(f"DPA Section 303 cross-lane duplicate was re-sent: {second}")
    if len(sent_payloads) != 1:
        raise AssertionError(f"DPA Section 303 duplicate guard sent {len(sent_payloads)} messages")

    alaska_a = [
        "DOE Defense Production Act funding for the Beluga-Healy Transmission Project in the Alaska Railbelt"
    ]
    alaska_b = [
        "미 에너지부 전력국: DPA Beluga Healy Alaska Railbelt 송전 프로젝트 후속"
    ]
    third = khs_policy_telegram_delivery.deliver_policy_parts(
        alaska_a,
        digest="raw-doe-alaska",
        route="policy",
        title=base_title,
        sent_state=sent_state,
        now_utc=now + dt.timedelta(minutes=2),
        dedupe_hours=48,
        send=send,
        checkpoint=checkpoint,
    )
    fourth = khs_policy_telegram_delivery.deliver_policy_parts(
        alaska_b,
        digest="raw-oe-alaska",
        route="policy",
        title=base_title,
        sent_state=sent_state,
        now_utc=now + dt.timedelta(minutes=3),
        dedupe_hours=48,
        send=send,
        checkpoint=checkpoint,
    )
    if third["new_message_ids"] != [902]:
        raise AssertionError(f"Beluga-Healy execution stage was not delivered once: {third}")
    if fourth["new_message_ids"]:
        raise AssertionError(f"Beluga-Healy cross-lane duplicate was re-sent: {fourth}")
    if len(sent_payloads) != 2:
        raise AssertionError(f"DPA base and execution stages should total two distinct sends, got {len(sent_payloads)}")

    base_digest = khs_policy_telegram_delivery._semantic_delivery_digest(
        base_a, digest="a", route="policy", title=base_title
    )
    alaska_digest = khs_policy_telegram_delivery._semantic_delivery_digest(
        alaska_a, digest="b", route="policy", title=base_title
    )
    if base_digest == alaska_digest:
        raise AssertionError("April Section 303 legal baseline collapsed into the Oct. 5 Alaska funding execution stage")
    if not any(row.get("status") == "deduped" for row in checkpoints):
        raise AssertionError("DPA semantic duplicate path never emitted a deduped checkpoint")



def assert_robotics_232_isolated_from_unrelated_policy_bundle() -> None:
    """Keep an unrelated bad policy article from suppressing a confirmed event."""
    from unittest import mock
    event = {
        "source": "White House proclamations",
        "title": "Section 232 Robotics Proclamation",
        "importance": "상",
        "fingerprint": "verified-robotics-fingerprint",
        "policy_event_key": "us-section232-robotics-machinery-proclamation-2026-10-28",
        "age_hours": 2,
    }
    another = {
        "source": "Federal Register presidential documents",
        "title": "Unrelated raw-English petroleum determination",
        "importance": "상",
        "fingerprint": "unrelated-pending-fingerprint",
        "age_hours": 1,
    }
    energy = khs_policy_watch.hashlib.sha256(
        b"policy-event-v1|us-energy-dominance-month-proclamation-2026-10-07"
    ).hexdigest()[:16]
    now = dt.datetime(2026, 10, 29, 16, 0, tzinfo=ZoneInfo("Asia/Seoul"))
    old_seen = {"seen": {energy: {"source": "White House proclamations"}}}
    with (
        mock.patch.object(khs_policy_watch, "now_kst", return_value=now),
        mock.patch.object(khs_policy_watch, "load_seen", return_value=old_seen),
        mock.patch.object(khs_policy_watch, "collect_candidates", return_value=([another, event], [])),
        mock.patch.object(khs_policy_watch, "write_outputs") as write,
        mock.patch.object(khs_policy_watch, "write_pending_seen") as checkpoint,
    ):
        assert khs_policy_watch.main() == 0
    selected = write.call_args.args[0]
    assert len(selected) == 1 and selected[0]["fingerprint"] == "verified-robotics-fingerprint", selected
    checkpoint.assert_called_once()
    assert checkpoint.call_args.args[0] == selected
    assert "unrelated-pending-fingerprint" not in old_seen["seen"], (
        "An unsent unrelated event was checkpointed as delivered"
    )


def assert_robotics_232_presidential_alert_reaches_delivery_guard() -> None:
    """Reproduce the 2026-10-29 miss: detected proclamation wrongly became FCC,
    then a legitimate numbered Executive Order caused full-bundle deletion."""
    original = {
        "source": "White House proclamations",
        "title": "ADJUSTING IMPORTS OF ROBOTICS, INDUSTRIAL MACHINERY, AND THEIR PARTS AND COMPONENTS INTO THE UNITED STATES",
        "source_title": "ADJUSTING IMPORTS OF ROBOTICS, INDUSTRIAL MACHINERY, AND THEIR PARTS AND COMPONENTS INTO THE UNITED STATES",
        "link": khs_policy_watch.ROBOTICS_232_PROCLAMATION_URL,
        "document_type": "Proclamation",
        "presidential_document_type": "Proclamation",
        "published_kst": "2026-10-29T00:00:00+09:00",
        "body_verified": True,
        "source_abstract": "National Adoption Month 2025 unrelated prior White House teaser",
        "source_body": (
            "Section 232 investigation of imports of robotics, industrial machinery and components. "
            "The Secretary of Commerce and USTR shall negotiate with countries and report within 180 days. "
            "Future tariffs quotas and fees may be recommended, but no immediate rate is imposed."
        ),
    }
    factsheet = dict(original)
    factsheet.update({
        "source": "White House fact sheets",
        "title": "Fact Sheet: President Donald J. Trump Adjusts Imports of Robotics, Industrial Machinery, and their Parts and Components into the United States",
        "source_title": "Fact Sheet: President Donald J. Trump Adjusts Imports of Robotics, Industrial Machinery, and their Parts and Components into the United States",
        "link": "https://www.whitehouse.gov/fact-sheets/2026/10/fact-sheet-president-donald-j-trump-adjusts-imports-of-robotics-industrial-machinery-and-their-parts-and-components-into-the-united-states/",
        "document_type": "Fact Sheet",
        "presidential_document_type": "Fact Sheet",
    })
    entries = []
    for source in (original, factsheet):
        alert = khs_policy_watch.classify_item(source)
        assert alert is not None, "Verified Section 232 primary source must classify"
        khs_policy_alert_explainer.ensure_explained(alert)
        alert["sectors"] = khs_policy_alert_guardrails.direct_sectors(alert)
        khs_policy_alert_guardrails.normalize_title(alert)
        assert "로봇" in alert["title"], f"Wrong official event title: {alert['title']}"
        assert "FCC" not in alert["title"] and "SMR" not in alert["title"]
        assert "즉시 확정하지" in alert["policy_plain_summary"]
        assert "National Adoption Month" not in str(alert.get("summary") or "")
        assert not alert.get("source_abstract"), "Mismatched official teaser was retained"
        entries.append(alert)

    assert entries[0]["fingerprint"] == entries[1]["fingerprint"]
    assert khs_policy_alert_guardrails.dedup_key(entries[0]) == khs_policy_alert_guardrails.dedup_key(entries[1])
    unique = khs_policy_alert_router.dedupe_alerts(entries)
    assert len(unique) == 1, "Original proclamation and fact sheet double-alerted"
    assert unique[0]["source"].lower().startswith("white house proclamations"), "Use original proclamation as lead"
    rendered = khs_policy_alert_router.render_policy_report(
        unique, dt.datetime(2026, 10, 29, 16, 0, tzinfo=ZoneInfo("Asia/Seoul"))
    )
    for marker in ("Section 232", "2025년 9월 2일", "2026년 10월 28일", "2027년 4월 26일", "- 타임라인:"):
        assert marker in rendered, f"Missing correct robotics Section 232 chronology: {marker}"
    assert "FCC, 통신" not in rendered and "SMR 배치 협력" not in rendered
    cleanup()
    title_path = OUT_DIR / "khs_policy_watch_alert_title.txt"
    body_path = OUT_DIR / "khs_policy_watch_alert.md"
    try:
        title_path.write_text("로봇·산업기계 Section 232 협상 지시\n", encoding="utf-8")
        body_path.write_text(rendered, encoding="utf-8")
        lane = next(lane for lane in khs_telegram_delivery_guard.LANES if lane.name == "policy")
        khs_telegram_delivery_guard.guard_lane(lane)
        assert title_path.exists() and body_path.exists(), (
            "Validated Section 232 source was still blocked before Telegram"
        )
        prepared = body_path.read_text(encoding="utf-8")
        assert "2027년 4월 26일" in prepared, "Report deadline lost in final Telegram"
        assert "로봇" in prepared and "FCC, 통신" not in prepared
        for fact in ("- 실제 내용:", "신규 관세", "수입할당량", "휴머노이드", "국가별 협상"):
            assert fact in prepared, f"Verified source fact lost before Telegram: {fact}"
        assert not khs_policy_telegram_formatter.validate_final_policy_message(
            title_path.read_text(encoding="utf-8"), prepared
        ), "Official robotics proclamation failed final Telegram validation"
    finally:
        cleanup()

    # The exact pre-fix blind spot: allow identifiers only on dated timeline
    # bullets; raw standalone English policy titles must still be quarantined.
    english = "  • 2025년 1월 20일: 기반 · Executive Order 14156 국가비상사태"
    scrubbed = english
    import re
    if re.match(r"^\s*[•·]\s*20\d{2}년\s*\d{1,2}월\s*\d{1,2}일\s*:", scrubbed):
        scrubbed = re.sub(r"(?i)\bExecutive Order\s+\d{4,6}\b", "행정명령 번호", scrubbed)
    assert not khs_telegram_delivery_guard.has_blocker(
        scrubbed, khs_telegram_delivery_guard.VISIBLE_ENGLISH_BLOCKERS, include_urls=False
    )
    assert khs_telegram_delivery_guard.has_blocker(
        "Executive Order announced without source number",
        khs_telegram_delivery_guard.VISIBLE_ENGLISH_BLOCKERS, include_urls=False
    ) == "executive order"


def assert_presidential_policy_timeline_contract() -> None:
    alert = {
        "source": "DOE news",
        "title": "Energy Department Announces Alaska Railbelt Transmission Project to Receive Defense Production Act Funding",
        "source_title": "Energy Department Announces Alaska Railbelt Transmission Project to Receive Defense Production Act Funding",
        "link": "https://www.energy.gov/articles/energy-department-announces-alaska-railbelt-transmission-project-receive-defense",
        "published_kst": "2026-10-05T00:00:00+09:00",
        "body_verified": True,
        "source_body": (
            "The Beluga-Healy Transmission Project follows the April 20, 2026 Section 303 "
            "grid infrastructure determination under the Defense Production Act."
        ),
        "importance": "상",
        "status": "확정",
        "policy_plain_summary": "DOE가 Beluga-Healy 송전사업에 DPA 자금을 투입할 의향을 발표했습니다.",
        "investment_view": "기반 정책에서 특정 프로젝트 집행 단계로 이동했습니다.",
        "korea_market_impact": "직접 공급계약이 확인된 기업만 실적 연결로 봅니다.",
        "counter": "최종 자금협약과 조달은 아직 별도 확인이 필요합니다.",
        "failure_signal": "최종 자금협약·RFP·계약이 뒤따르지 않으면 집행 단계가 지연됩니다.",
        "impacts": ["돈 버는 능력", "시간표"],
        "paths": ["전력망 투자", "정책 타임라인"],
        "sectors": ["전력망/전력기기"],
        "policy_timeline": [
            {"date": "2025-01-20", "stage": "기반", "detail": "Executive Order 14156 국가 에너지 비상사태 선언"},
            {"date": "2026-04-20", "stage": "법적 근거", "detail": "DPA 제303조 전력망·전력기기·공급망 대통령 결정"},
            {"date": "2026-10-05", "stage": "이번 집행", "detail": "DOE, Beluga-Healy 송전사업 DPA 자금 투입 의향 발표"},
        ],
    }
    now = dt.datetime(2026, 10, 6, 18, 0, tzinfo=ZoneInfo("Asia/Seoul"))
    report = khs_policy_alert_router.render_policy_report([alert], now)
    for marker in (
        "- 타임라인:",
        "2025년 1월 20일",
        "Executive Order 14156",
        "2026년 3월 13일",
        "Executive Order 14391",
        "2026년 4월 20일",
        "DPA 제303조",
        "2026년 10월 5일",
        "Beluga-Healy",
    ):
        if marker not in report:
            raise AssertionError(f"presidential policy timeline missing marker: {marker}")

    title, body = khs_policy_telegram_formatter.format_policy_message(
        "미국 전력망 정책 중요 변화",
        report,
        rates={},
        now=now,
    )
    errors = khs_policy_telegram_formatter.validate_final_policy_message(title, body)
    timeline_errors = [
        value for value in errors
        if value.startswith("presidential_action_timeline")
    ]
    if timeline_errors:
        raise AssertionError(f"verified presidential timeline failed final validation: {timeline_errors}")

    missing_body = (
        "미국 행정명령 정책 변화\n"
        "- 핵심: 대통령 행정명령이 공식 발표됐습니다.\n"
        "- 출처: <a href=\"https://www.whitehouse.gov/presidential-actions/example/\">원문</a>\n"
    )
    missing_errors = khs_policy_telegram_formatter.validate_final_policy_message(
        "행정명령 정책 변화",
        missing_body,
    )
    if "presidential_action_timeline_missing" not in missing_errors:
        raise AssertionError("executive-order alert without timeline was not blocked")


    whitehouse = {
        "source": "White House executive orders",
        "title": "Example Energy Infrastructure Action",
        "source_title": "Example Energy Infrastructure Action",
        "link": "https://www.whitehouse.gov/presidential-actions/2026/10/example-energy-infrastructure-action/",
        "document_type": "Executive Order",
        "presidential_document_type": "Executive Order",
        "published_kst": "2026-10-06T00:00:00+09:00",
        "importance": "상",
        "status": "확정",
        "impacts": ["시간표"],
        "paths": ["정책 타임라인"],
        "sectors": ["전력망/전력기기"],
    }
    federal_register = {
        **whitehouse,
        "source": "Federal Register presidential documents",
        "link": "https://www.federalregister.gov/documents/2026/10/07/example-energy-infrastructure-action",
        "document_type": "Presidential Document",
        "presidential_document_type": "Executive Order",
        "publication_date": "2026-10-07",
        "signing_date": "2026-10-06",
    }
    merged = khs_policy_alert_router.dedupe_alerts([whitehouse, federal_register])
    if len(merged) != 1:
        raise AssertionError("same executive order from White House and Federal Register was not deduplicated")


def assert_energy_month_document_keeps_identity() -> None:
    """A confirmed White House proclamation must not become generic Trump remarks."""
    from khs_policy_alert_explainer import (
        ensure_explained, is_trump_direct_policy_statement, text_for,
    )

    proclamation = {
        "source": "White House proclamations",
        "document_type": "Proclamation",
        "title": "National Energy Dominance Month, 2026",
        "title_ko": "트럼프, 2026년 10월 국가 에너지 지배력의 달 포고",
        "link": "https://www.whitehouse.gov/presidential-actions/2026/10/national-energy-dominance-month-2026/",
        "source_body": (
            "President Donald J. Trump proclaimed October 2026 National Energy Dominance Month. "
            "Oil, gas, power grid and AI investment remain priorities."
        ),
        "body_verified": True,
        "published_kst": "2026-10-07T00:00:00+09:00",
        "policy_plain_summary": (
            "2026년 10월 7일 공식 포고문입니다. "
            "이 문서 자체에는 신규 세출 배정이나 수주가 없습니다."
        ),
        "investment_view": "기존 에너지 정책의 재확인입니다.",
        "korea_market_impact": "직접 계약 기업은 확인되지 않았습니다.",
        "policy_timeline": [
            {"date": "2025-10-17", "stage": "과거", "detail": "동일 명칭 2025년 포고"},
            {"date": "2026-10-07", "stage": "이번", "detail": "2026년 포고문"},
        ],
        "impacts": ["시간표"],
        "sectors": ["미국 전력·에너지"],
        "importance": "상",
        "status": "확정",
    }
    diesel = {
        "source": "White House executive orders",
        "document_type": "Executive Order",
        "title": "Emergency Tax Relief on Diesel Fuel",
        "link": "https://www.whitehouse.gov/presidential-actions/2026/10/emergency-tax-relief-on-diesel-fuel/",
        "source_body": (
            "President Trump ordered the Treasury Secretary to determine within "
            "5 days of the date of this order whether dyed diesel tax deferral is authorized."
        ),
        "body_verified": True,
        "published_kst": "2026-10-05T00:00:00+09:00",
        "impacts": ["시간표"],
        "sectors": ["에너지"],
        "importance": "상",
        "status": "확정",
    }
    fact = {
        "source": "White House fact sheets",
        "document_type": "Fact Sheet",
        "title": "Fact Sheet: President Donald J. Trump Promotes Diesel Affordability",
        "link": "https://www.whitehouse.gov/fact-sheets/2026/10/fact-sheet-president-donald-j-trump-promotes-diesel-affordability/",
        "source_body": (
            "President Donald J. Trump signed an Executive Order to temporarily "
            "allow off-road dyed diesel for highway use."
        ),
        "body_verified": True,
        "published_kst": "2026-10-05T00:00:00+09:00",
        "impacts": ["시간표"],
        "sectors": ["에너지"],
        "importance": "상",
        "status": "확정",
    }
    for alert in (proclamation, diesel, fact):
        if is_trump_direct_policy_statement(text_for(alert), alert):
            raise AssertionError("Verified signed policy instrument was misclassified as Trump remarks")
    detailed = dict(proclamation)
    ensure_explained(detailed)
    if detailed["title_ko"] != proclamation["title_ko"]:
        raise AssertionError("Proclamation title was overwritten by a generic remark")
    if detailed["policy_plain_summary"] != proclamation["policy_plain_summary"]:
        raise AssertionError("Proclamation official facts were overwritten")

    report = khs_policy_alert_router.render_policy_report(
        [proclamation, diesel, fact],
        dt.datetime(2026, 10, 8, 12, 0, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    required_titles = (
        "트럼프, 2026년 10월 국가 에너지 지배력의 달 포고",
        "미국, 경유 연방세 납부 유예·벌금 감면 행정명령",
        "백악관, 경유세 납부 유예·경유 비용 완화 팩트시트",
    )
    for value in required_titles:
        if value not in report:
            raise AssertionError(f"Missing distinct official policy title: {value}")
    if "트럼프 대통령 발언, 시장 영향 정책 신호" in report:
        raise AssertionError("Generic remark downgrade still corrupts mixed policy delivery")
    heading_duplicate = khs_telegram_delivery_guard.duplicate_policy_heading(report)
    if heading_duplicate:
        raise AssertionError(f"Telegram guard would suppress the whole bundle: {heading_duplicate}")
    body_duplicate = khs_telegram_delivery_guard.duplicate_policy_body_signature(report)
    if body_duplicate:
        raise AssertionError(f"Telegram guard would suppress distinct official acts: {body_duplicate}")
    if "- 타임라인:" not in report or "2026년 10월 7일" not in report:
        raise AssertionError("Presidential timeline was lost")


def assert_grid_scaled_fx_provenance_contract() -> None:
    """DOE Grid SCALED: keep all USD/KRW pairs, source date, and distinct amounts."""
    from khs_policy_telegram_formatter import (
        format_policy_message, validate_final_policy_message,
    )
    now = dt.datetime(2026, 10, 31, 16, 30, tzinfo=ZoneInfo("Asia/Seoul"))
    rates = {"USD": {
        "value": 1335.2667,
        "source": "ECB/Frankfurter",
        "reference_time_kst": "2026-10-30T00:00+09:00",
        "query_time_kst": now.isoformat(timespec="minutes"),
    }}
    source = "https://www.energy.gov/articles/energy-department-announces-over-230-million-funding-opportunity-strengthen-americas-grid"
    title = "미국 전력망·전력기기 정책 중요 변화"
    body = "\n".join((
        "미국 에너지부 Grid SCALED 신규 공고",
        "- 핵심: DOE는 총 2억3,700만달러를 신청 공고했으며 확정 지급액은 아닙니다.",
        "- 기존 장비 재생·재사용: 최대 5,000만달러.",
        "- 미국산 대체 부품: 최대 1억8,700만달러.",
        "- 연간 절감 추정: 1억2,500만달러.",
        "- 상위 프로그램 한도: 최대 3억7,500만달러(약 3,000억원); 이번 공고와 합산 금지.",
        "- 일정: 2026년 11월 20일 예비서류, 2027년 2월 8일 정식 신청.",
        "환산 기준: 1달러=1,335원 · ECB 2026-10-30",
        f"- 출처: [원문]({source})",
    ))
    got_title, got_body = format_policy_message(
        title, body, rates=rates, now=now,
    )
    expected = (
        "2억3,700만달러(약 3,164.6억원)",
        "5,000만달러(약 667.6억원)",
        "1억8,700만달러(약 2,496.9억원)",
        "1억2,500만달러(약 1,669.1억원)",
        "3억7,500만달러(약 5,007.3억원)",
    )
    for part in expected:
        if part not in got_body:
            raise AssertionError(f"DOE monetary amount or immediate KRW pair lost: {part} {got_body}")
    if "- 환율 기준: USD/KRW 1,335.27원 · ECB/Frankfurter · 기준 2026-10-30" not in got_body:
        raise AssertionError(f"DOE ECB exchange rate/date provenance missing: {got_body}")
    if got_body.count("- 환율 기준:") != 1:
        raise AssertionError("DOE FX provenance not exactly once")
    if "1달러=" in got_body or "환산 기준:" in got_body:
        raise AssertionError("Stale equation basis was re-converted or duplicated")
    if "(약 3,000억원)" in got_body or "(원화 약 " in got_body:
        raise AssertionError("Wrong or detached legacy KRW parentheses survived")
    errors = validate_final_policy_message(got_title, got_body)
    if errors:
        raise AssertionError(f"DOE policy message rejected after FX validation: {errors}")
    second_title, second_body = format_policy_message(
        got_title, got_body, rates=rates, now=now,
    )
    if (second_title, second_body) != (got_title, got_body):
        raise AssertionError("DOE FX formatter changed already converted message on second pass")
    invalid = {"USD": {"value": None, "source": "unavailable"}}
    try:
        format_policy_message(title, body, rates=invalid, now=now)
    except ValueError:
        pass
    else:
        raise AssertionError("DOE message sent with no verified USD/KRW rate")
    detached = (
        "DOE 공고는 2억3,700만달러(약 3,164.6억원)입니다. "
        "절감효과는 별도입니다. (원화 약 3,165억원)"
    )
    if "orphaned_krw_annotation" not in validate_final_policy_message(
        "DOE 정책 변화", "- 환율 기준: USD/KRW 1,335.27원\n" + detached
    ):
        raise AssertionError("Stray detached KRW annotation was not rejected")
    print("grid_scaled_fx_provenance_contract=passed")


def assert_grid_scaled_reaches_final_telegram_guard() -> None:
    """Full existing policy router -> quality guard, without API calls or state writes."""
    from unittest import mock
    now = dt.datetime(2026, 11, 1, 12, tzinfo=ZoneInfo("Asia/Seoul"))
    official = (
        "Grid Supply Chain Alternatives to Lead Energy Dominance (Grid SCALED). "
        "DOE announces a $237 million funding opportunity for electric grid components. "
        "Up to $50 million refurbishment, up to $187 million domestic alternatives. "
        "Concept paper due November 20, 2026; full application February 8, 2027."
    )
    with mock.patch.object(khs_policy_watch, "fetch_text", return_value=(official, None)):
        event, note = khs_policy_watch.collect_grid_scaled_official(now)
    assert event is not None, note
    report = khs_policy_alert_router.render_policy_report([event], now)
    checks = (
        "2억3,700만달러", "5,000만달러", "1억8,700만달러",
        "1억2,500만달러", "3억7,500만달러",
        "2026년 11월 20일", "2027년 2월 8일",
    )
    for fact in checks:
        assert fact in report, f"DOE original fact lost in policy router: {fact}"
    assert "확정 수주" in report and "신청" in report
    cleanup()
    title_path = OUT_DIR / "khs_policy_watch_alert_title.txt"
    body_path = OUT_DIR / "khs_policy_watch_alert.md"
    def deterministic_fx(title: str, body: str) -> tuple[str, str]:
        return khs_policy_telegram_formatter.format_policy_message(
            title, body,
            rates={"USD": {
                "value": 1335.2667,
                "source": "ECB/Frankfurter",
                "reference_time_kst": "2026-10-30T00:00+09:00",
                "query_time_kst": now.isoformat(timespec="minutes"),
            }},
            now=now,
        )
    try:
        title_path.write_text("미국 전력망·전력기기 정책 중요 변화\n", encoding="utf-8")
        body_path.write_text(report, encoding="utf-8")
        lane = next(lane for lane in khs_telegram_delivery_guard.LANES if lane.name == "policy")
        with mock.patch.object(khs_telegram_delivery_guard, "format_policy_message", side_effect=deterministic_fx):
            khs_telegram_delivery_guard.guard_lane(lane)
        assert title_path.exists() and body_path.exists(), "DOE official alert was blocked before Telegram"
        final_body = body_path.read_text(encoding="utf-8")
        assert all(fact in final_body for fact in checks), "DOE amounts or dates lost before Telegram"
        assert len(final_body) <= 4096, f"DOE final policy text too long: {len(final_body)}"
        assert not khs_policy_telegram_formatter.validate_final_policy_message(
            title_path.read_text(encoding="utf-8"), final_body
        ), "DOE final policy message failed validator"
    finally:
        cleanup()
    print("grid_scaled_final_telegram_guard_regression=passed")


def main() -> int:
    khs_policy_watch._self_test_grid_scaled_official_candidate()
    assert_grid_scaled_fx_provenance_contract()
    assert_grid_scaled_reaches_final_telegram_guard()
    OUT_DIR.mkdir(exist_ok=True)
    assert_robotics_232_presidential_alert_reaches_delivery_guard()
    assert_robotics_232_isolated_from_unrelated_policy_bundle()
    khs_policy_watch._self_test_doe_grid_dpa_event_model()
    assert_dpa_grid_delivery_semantic_dedupe()
    assert_energy_month_document_keeps_identity()
    assert_presidential_policy_timeline_contract()
    assert_workflow_delivery_dedupe()
    assert_final_policy_telegram_format_and_currency_conversion()
    assert_policy_source_links_are_html_safe()
    assert_policy_timeline_dates_are_bold_and_source_is_clickable()
    assert_ai_force_has_exclusive_telegram_route()
    assert_upper_c_band_has_dedicated_telegram_route()
    assert_westinghouse_equity_has_single_telegram_owner()
    assert_trusted_policy_bundle_dedupes_and_dates_are_source_faithful()
    assert_domestic_telecom_title_gate_and_semantic_dedupe()
    assert_router_explains_current_fcc_documents()
    assert_fcc_upper_c_band_coordinator_notice_is_source_faithful()
    assert_fcc_upper_c_band_auction115_procedures_notice_is_source_faithful()
    assert_runtime_patch_accepts_mofcom_watch_source()
    assert_foreign_first_policy_sources()
    assert_treasury_borrowing_estimate_is_source_faithful()
    assert_china_mofcom_export_control_reaches_policy_lane()
    assert_stablecoin_watch_rejects_bok_generic_page()
    assert_stablecoin_semantic_dedupe()
    assert_router_final_semantic_dedupe()
    assert_router_keeps_source_families_separate()
    assert_whitehouse_detail_body_is_verified()
    assert_whitehouse_current_policy_profiles_are_specific()
    assert_whitehouse_fact_sheet_is_preferred_for_duplicate_story()
    assert_policy_seen_waits_for_confirmed_delivery()
    assert_whitehouse_video_remarks_are_parsed_but_market_filtered()
    assert_whitehouse_executive_order_is_korean_and_not_fcc()
    assert_trump_statement_reaches_policy_lane()
    assert_nato_defense_fact_sheet_is_not_generic_trump_alert()
    assert_trump_iran_war_statement_reaches_geopolitical_lane()
    assert_trusted_iran_hormuz_escalation_reaches_policy_lane()
    assert_trusted_trump_iran_holdoff_summary_and_header()
    assert_trusted_policy_news_story_fingerprint_allows_intraday_updates()
    assert_trusted_policy_news_render_is_compact()
    assert_fcc_chinese_optical_transceiver_ban_is_monitored()
    assert_fcc_optics_followup_reaches_telegram_once()
    assert_fcc_sim_fraud_compliance_timeline_reaches_telegram()
    assert_korea_trade_remedy_final_rate_change_is_monitored()
    assert_congress_chinese_optical_transceiver_bill_is_monitored()
    assert_fcc_upper_c_band_auction115_is_monitored()
    assert_fcc_space_nepa_and_satellite_spectrum_are_monitored()
    assert_trusted_trump_rate_and_dollar_profiles_are_specific()
    assert_trusted_trump_current_iran_profiles_are_source_faithful()
    assert_trusted_trump_hormuz_open_is_source_faithful_and_deduped()
    assert_trusted_heat_mortality_is_source_faithful_and_deduped()
    assert_iran_hormuz_story_is_source_faithful_and_cooldown_deduped()
    assert_state_smr_moc_reaches_policy_lane()
    assert_whitehouse_trilateral_fact_sheet_is_not_smr_moc()
    assert_state_smr_moc_trusted_news_fallback_is_not_overfiltered()
    assert_boem_space_launch_is_excluded()
    assert_boem_arctic_drilling_is_source_faithful()
    assert_delivery_guard_blocks_duplicate_policy_alerts()
    assert_delivery_guard_blocks_source_body_mismatch()
    assert_delivery_guard_blocks_fcc_submarine_inverter_mismatch()
    assert_delivery_guard_blocks_bok_generic_stablecoin_mismatch()
    assert_delivery_guard_blocks_url_topic_missing()
    assert_delivery_guard_preserves_complete_long_prose()
    assert_auxiliary_policy_lanes_are_compact()
    assert_router_explains_fcc_submarine_cable_policy()
    cleanup()
    try:
        write_fcc_regression_fixture()
        khs_policy_alert_guardrails.main()
        khs_policy_alert_router.main()
        khs_telegram_delivery_guard.main()
        assert_policy_output()
    finally:
        cleanup()
    print("khs_policy_delivery_contract=passed")
    return 0



def assert_policy_source_links_are_html_safe() -> None:
    title, body = khs_policy_telegram_formatter.format_policy_message(
        "정책 워치: FCC, 무인기 수입 제한 의견수렴",
        "\n".join(
            [
                "🚨 정책·규제 고충격 워치 · 2026년 08월 22일 14:19 KST",
                "1. FCC, 외국산 무인기 수입·판매 제한안 의견수렴",
                "- 핵심: FCC가 외국산 무인기 핵심부품 제한 의견을 받습니다.",
                "- 출처: [원문 보기](https://www.federalregister.gov/documents/2026/08/24/2026-17193/comment-sought-on-prohibiting-the-importation-and-marketing-of-certain-covered-uas-and-uas-critical) · 미 연방관보 FCC · 조회 14:19 KST",
            ]
        ),
        now=dt.datetime(2026, 8, 22, 14, 19, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    expected_anchor = (
        '<a href="https://www.federalregister.gov/documents/2026/08/24/2026-17193/'
        'comment-sought-on-prohibiting-the-importation-and-marketing-of-certain-covered-uas-and-uas-critical">원문</a>'
    )
    if expected_anchor not in body:
        raise AssertionError("Policy source link was not normalized to one HTML 원문 anchor")
    if "[원문 보기]" in body or "https://" in body.replace(expected_anchor, ""):
        raise AssertionError("Policy source row still exposes Markdown or a raw URL")
    errors = khs_policy_telegram_formatter.validate_final_policy_message(title, body)
    if errors:
        raise AssertionError(f"Policy source link validation failed: {errors}")
    telegram_html = khs_policy_telegram_formatter.prepare_telegram_html(title, body)
    if expected_anchor not in telegram_html:
        raise AssertionError("Telegram HTML payload lost the clickable 원문 anchor")
    if "&lt;a href=" in telegram_html:
        raise AssertionError("Telegram source anchor was escaped and would not be clickable")
    if "정책·규제" not in telegram_html:
        raise AssertionError("Telegram HTML payload did not preserve policy text")



def assert_policy_timeline_dates_are_bold_and_source_is_clickable() -> None:
    title, body = khs_policy_telegram_formatter.format_policy_message(
        "미국 AI 정책지휘체계 중요 변화",
        "\n".join(
            [
                "트럼프, AI Force 창설·신임 AI 차르 임명 예고",
                "- 발표일: 2026년 9월 19일",
                "- 현재 단계: 대통령 발표 단계",
                "- 타임라인:",
                "  • 2026년 9월 19일: AI Force·신임 AI 차르 구상 발표",
                "  • 2026년 9월 20일: 미중 AI 안보·무역 협의",
                "  • 2026년 9월 24일: 정상회담",
                "- 출처: [Reuters](https://www.reuters.com/world/us/trump-says-he-will-create-ai-force-name-ai-czar-2026-09-19/) · 조회 10:00 KST",
            ]
        ),
        now=dt.datetime(2026, 9, 20, 10, 0, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    telegram_html = khs_policy_telegram_formatter.prepare_telegram_html(title, body)
    for date in ("2026년 9월 19일", "2026년 9월 20일", "2026년 9월 24일"):
        if f"<b>{date}</b>" not in telegram_html:
            raise AssertionError(f"Timeline date was not bolded in Telegram HTML: {date}")
    if "<b>2026년 9월 19일</b>" in telegram_html.split("- 발표일:", 1)[1].split("- 현재 단계:", 1)[0]:
        raise AssertionError("Announcement date was bolded even though only timeline dates should be bold")
    expected_anchor = (
        '<a href="https://www.reuters.com/world/us/'
        'trump-says-he-will-create-ai-force-name-ai-czar-2026-09-19/">원문</a>'
    )
    if expected_anchor not in telegram_html:
        raise AssertionError("AI policy source was not rendered as one clickable 원문 link")
    visible_without_anchor = telegram_html.replace(expected_anchor, "")
    if "https://www.reuters.com/" in visible_without_anchor:
        raise AssertionError("AI policy Telegram output still exposes the raw Reuters URL")


def assert_ai_force_has_exclusive_telegram_route() -> None:
    workflow = POLICY_WORKFLOW.read_text(encoding="utf-8")
    dedicated_lane = (
        'pathlib.Path("out/khs_ai_force_policy_title.txt"), '
        'pathlib.Path("out/khs_ai_force_policy_alert.md"), '
        '"미국 AI 정책지휘체계 중요 변화", "ai_force"'
    )
    if dedicated_lane not in workflow:
        raise AssertionError("AI Force dedicated Telegram lane is missing")
    if (
        'pathlib.Path("out/khs_trusted_policy_news_title.txt"), '
        'pathlib.Path("out/khs_trusted_policy_news_alert.md"), '
        '"KHS trusted policy news alert", "policy"'
    ) not in workflow:
        raise AssertionError("General trusted-policy lane is missing")
    if 'messages.append((title, body, "ai_force"))' in workflow:
        raise AssertionError("AI Force alert is still duplicated from the general policy message")
    if '"expected_username": "khs88798879_bot"' not in workflow:
        raise AssertionError("AI Force route no longer verifies @khs88798879_bot")

    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "trump_direct_policy_remarks_watch"
    )
    ai_alert = {
        "rule": rule,
        "items": [{
            "title": "Trump says he will create AI Force, name AI czar",
            "source": "Reuters",
            "published_kst": "2026-09-20T02:25:00+09:00",
            "link": "https://example.com/ai-force",
        }],
    }
    non_ai_alert = {
        "rule": rule,
        "items": [{
            "title": "Trump says Russia and Ukraine talks will continue",
            "source": "Reuters",
            "published_kst": "2026-09-19T07:20:53+09:00",
            "link": "https://example.com/ukraine",
        }],
    }
    if not khs_trusted_policy_news_watch.is_ai_force_alert(ai_alert):
        raise AssertionError("AI Force alert is not classified into the dedicated route")
    if khs_trusted_policy_news_watch.is_ai_force_alert(non_ai_alert):
        raise AssertionError("Non-AI Trump policy alert leaked into the AI Force route")


def assert_upper_c_band_has_dedicated_telegram_route() -> None:
    workflow = POLICY_WORKFLOW.read_text(encoding="utf-8")
    required = [
        '"spectrum": {',
        '"token": (os.environ.get("KHS_AI_POLICY_TELEGRAM_BOT_TOKEN") or "").strip()',
        '"expected_username": "khs88798879_bot"',
        'body_file.name == "khs_trusted_policy_news_alert.md"',
        '"auction 115"',
        '"upper c-band"',
        'route = "spectrum"',
        'topic=upper_c_band_auction115',
        'route in {"westinghouse", "ai_force", "spectrum"}',
    ]
    for marker in required:
        if marker not in workflow:
            raise AssertionError(f"Upper C-band Telegram route missing: {marker}")
    if '"KHS trusted policy news alert", "spectrum"' in workflow:
        raise AssertionError("All trusted policy news was incorrectly moved to the spectrum bot")
    if (
        'pathlib.Path("out/khs_trusted_policy_news_title.txt"), '
        'pathlib.Path("out/khs_trusted_policy_news_alert.md"), '
        '"KHS trusted policy news alert", "policy"'
    ) not in workflow:
        raise AssertionError("General trusted-policy route must remain on the policy bot")


def assert_westinghouse_equity_has_single_telegram_owner() -> None:
    workflow = POLICY_WORKFLOW.read_text(encoding="utf-8")
    required = [
        "westinghouse_equity_topic = any(",
        "westinghouse_governance_topic = any(",
        'if route == "westinghouse" and (',
        "westinghouse_equity_topic",
        "westinghouse_governance_topic",
        "delegated_to_us_investment_watch=true",
    ]
    for marker in required:
        if marker not in workflow:
            raise AssertionError(
                f"Westinghouse single-owner Telegram delegation missing: {marker}"
            )

    stale_gate = 'if route == "westinghouse" and us_investment_topic and ('
    if stale_gate in workflow:
        raise AssertionError(
            "Westinghouse delegation still incorrectly depends on the 대미투자 keyword"
        )

    if not khs_nuclear_policy_watch.WEC_EQUITY_ALERTS_DELEGATED_TO_US_INVESTMENT:
        raise AssertionError(
            "Nuclear policy watcher regained Westinghouse equity Telegram ownership"
        )

    false_positive = (
        "시공 넘어 경영 참여로… 韓 기업, 웨스팅하우스 이사회 진입 노린다"
    )
    if khs_nuclear_policy_watch._is_material_westinghouse(false_positive, "IT조선"):
        raise AssertionError(
            "Speculative Westinghouse board-entry headline became a material state change"
        )

    confirmed = "Westinghouse 공식 한국 측 이사회 지명권 확보 합의"
    if not khs_nuclear_policy_watch._is_material_westinghouse(
        confirmed, "Westinghouse"
    ):
        raise AssertionError(
            "Confirmed Westinghouse board-right event was overfiltered"
        )


def assert_trusted_policy_bundle_dedupes_and_dates_are_source_faithful() -> None:
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "trump_direct_policy_remarks_watch"
    )
    ai_item = {
        "title": "Trump says he will create AI Force, name AI czar",
        "source": "Reuters",
        "published_kst": "2026-09-20T02:25:00+09:00",
        "link": "https://example.com/ai-force",
    }
    ai_profile = khs_trusted_policy_news_watch.trump_story_profile(ai_item["title"])
    if (ai_profile or {}).get("event_date") != "2026년 9월 19일":
        raise AssertionError("AI Force event date should use the source event date, not KST RSS publication date")
    ai_rendered = khs_trusted_policy_news_watch.render_alert(
        rule, [ai_item], dt.datetime(2026, 9, 21, 18, 58, tzinfo=ZoneInfo("Asia/Seoul"))
    )
    if "- 발표일: 2026년 9월 19일" not in ai_rendered:
        raise AssertionError("AI Force alert rendered the wrong announcement date")
    if "원천시각 2026년 9월 20일 02:25 KST" not in ai_rendered:
        raise AssertionError("Trusted-policy source timestamp was not Koreanized")

    ukraine_1 = {
        "title": "Trump says Russia Ukraine talks remain difficult",
        "source": "Reuters",
        "published_kst": "2026-09-19T07:20:53+09:00",
        "link": "https://example.com/ukraine-1",
    }
    ukraine_2 = {
        "title": "Trump says Putin Zelenskiy meeting still possible",
        "source": "Reuters",
        "published_kst": "2026-09-19T05:57:00+09:00",
        "link": "https://example.com/ukraine-2",
    }
    alerts = [
        {"rule": rule, "items": [ukraine_1]},
        {"rule": rule, "items": [ukraine_2]},
    ]
    deduped = khs_trusted_policy_news_watch.dedupe_alerts_for_display(alerts)
    if len(deduped) != 1:
        raise AssertionError(f"Duplicate rendered Trump/Ukraine alerts were not collapsed: {len(deduped)}")
    profile = khs_trusted_policy_news_watch.trump_story_profile(ukraine_1["title"]) or {}
    core = str(profile.get("core") or "")
    if "의입니다" in core or len(core) > 50:
        raise AssertionError(f"Trump/Ukraine compact core is malformed or too long: {core!r}")


def assert_foreign_first_policy_sources() -> None:
    targets = [
        ROOT / "scripts" / "khs_trusted_policy_news_watch.py",
        ROOT / "scripts" / "khs_transformer_tariff_policy_watch.py",
    ]
    forbidden = [
        "Yonhap", "yonhap", "YNA", "yna", "연합뉴스",
        "Korea Economic", "korea economic", "한국경제", "한국경제신문",
        "매일경제", "서울경제", "서울경제신문", "서울신문",
        "Korea Herald", "korea herald", "Korea Joongang", "korea joongang",
        "Daum", "daum", "더구루", "the guru",
    ]
    for path in targets:
        text = path.read_text(encoding="utf-8")
        for token in forbidden:
            if token in text:
                raise AssertionError(f"foreign-first policy source contract violation: {path.name} contains {token}")
    # Explicit user-supplied articles are tightly scoped exceptions, not a
    # general allowlist for domestic publishers or an RSS discovery rule.
    expected = {
        khs_china_supply_impact.ROBOT_MARKET_EVENT: "https://www.yna.co.kr/view/AKR20261201041851009",
        khs_china_supply_impact.MINERAL_EVENT: "https://www.etnews.com/20261201000361",
        khs_china_supply_impact.ROBOT_COST_EVENT: (
            "https://markettimes.co.kr/2026/12/04/"
            "%ED%9D%AC%ED%86%A0%EB%A5%98-%EC%9D%B4%EC%96%B4-%EB%A1%9C%EB%B4%87%EA%B9%8C%EC%A7%80-%EB%B9%97%EC%9E%A5-%EA%B1%B4-"
            "%EB%B6%80%ED%92%88%EB%B9%84-28%EB%B0%B0-%ED%83%88%EC%A4%91%EA%B5%AD-%EB%94%9C%EB%A0%88/"
        ),
    }
    actual = {event: case["url"] for event, case in khs_china_supply_impact.CASES.items()}
    if actual != expected:
        raise AssertionError("user-requested domestic article exceptions must remain exact URLs")
    rules = [rule for rule in khs_trusted_policy_news_watch.STORY_RULES
             if rule.key == khs_china_supply_impact.RULE_KEY]
    if len(rules) != 1 or rules[0].google_queries:
        raise AssertionError("user-requested article exceptions must not enable broad domestic discovery")



def assert_treasury_borrowing_estimate_is_source_faithful() -> None:
    treasury_urls = [source.url for source in khs_policy_watch.SOURCES if source.kind == "treasury_html"]
    if "https://home.treasury.gov/news/press-releases/sb0584" not in treasury_urls:
        raise AssertionError("Current Treasury borrowing release direct fallback is missing")
    body = (
        "WASHINGTON -- The U.S. Department of the Treasury today announced its current estimates "
        "of privately-held net marketable borrowing. During the July–September 2026 quarter, "
        "Treasury expects to borrow $739 billion in privately-held net marketable debt, assuming "
        "an end-of-September cash balance of $950 billion. The borrowing estimate is $68 billion "
        "higher than announced in May 2026. During the October–December 2026 quarter, Treasury "
        "expects to borrow $628 billion in privately-held net marketable debt, assuming an "
        "end-of-December cash balance of $850 billion. Additional financing details relating to "
        "Treasury’s Quarterly Refunding will be released at 8:30 a.m. on Wednesday, August 5, 2026."
    )
    direct_html = (
        '<html><head><title>Treasury Announces Marketable Borrowing Estimates</title></head>'
        '<body><h1>Treasury Announces Marketable Borrowing Estimates</h1>'
        f'<article>{body}</article></body></html>'
    )
    direct_source = next(
        source for source in khs_policy_watch.SOURCES
        if source.url == "https://home.treasury.gov/news/press-releases/sb0584"
    )
    direct_items = khs_policy_watch.parse_treasury_html(direct_html, direct_source)
    if len(direct_items) != 1 or not direct_items[0].get("body_verified"):
        raise AssertionError("Direct Treasury release page must produce one verified item")
    item = {
        "source": "U.S. Treasury press releases",
        "title": "Treasury Announces Marketable Borrowing Estimates",
        "source_title": "Treasury Announces Marketable Borrowing Estimates",
        "link": "https://home.treasury.gov/news/press-releases/sb0584",
        "summary": body,
        "source_body": body,
        "published_kst": "2026-08-04T04:00:00+09:00",
        "body_verified": True,
    }
    result = khs_policy_watch.classify_item(item)
    if not result:
        raise AssertionError("Treasury borrowing estimate was not classified")
    khs_policy_watch.ensure_explained(result)
    expected = ["7,390억달러", "9,500억달러", "6,280억달러", "680억달러 증가", "2026년 8월 5일"]
    summary = result.get("policy_plain_summary") or ""
    for token in expected:
        if token not in summary:
            raise AssertionError(f"Treasury source fact missing from summary: {token}")
    if result.get("title_ko") != "미 재무부, 분기별 순시장성 차입 전망 발표":
        raise AssertionError("Treasury Korean title is not source-specific")
    if result.get("matched", {}).keys() != {"treasury_borrowing"}:
        raise AssertionError(f"Treasury navigation text leaked into classification: {result.get('matched')}")
    result["sectors"] = khs_policy_alert_guardrails.direct_sectors(result)
    if "미국 국채/금리/달러" not in result["sectors"]:
        raise AssertionError(f"Treasury sector was removed by guardrails: {result['sectors']}")
    if not khs_policy_alert_guardrails.has_actionable_decision_impact(result):
        raise AssertionError(f"Treasury alert was removed by decision guard: {result.get('guardrail_note')}")
    unverified = dict(item, body_verified=False)
    if khs_policy_watch.classify_item(unverified) is not None:
        raise AssertionError("Unverified Treasury listing must fail closed")
    wrong_document = dict(
        item,
        title="Economy Statement for the Treasury Borrowing Advisory Committee",
        source_title="Economy Statement for the Treasury Borrowing Advisory Committee",
    )
    if khs_policy_watch.classify_item(wrong_document) is not None:
        raise AssertionError("Treasury TBAC economy statement must not reuse borrowing estimate profile")


def assert_runtime_patch_accepts_mofcom_watch_source() -> None:
    source = (ROOT / "scripts" / "khs_policy_watch.py").read_text(encoding="utf-8")
    patched = khs_policy_runtime_patch.patch_watch_source(source)
    required = [
        "china_trade_controls",
        "mofcom_html",
        "korea_presidential_personnel",
        "korea_president_html",
    ]
    missing = [token for token in required if token not in patched]
    if missing:
        raise AssertionError(f"runtime patch dropped policy coverage: {missing}")


def assert_china_mofcom_export_control_reaches_policy_lane() -> None:
    source = khs_policy_watch.Source(
        "China MOFCOM announcements",
        "https://www.mofcom.gov.cn/zcfb/blgg/gg/2026/index.html",
        "mofcom_html",
    )
    fixture = """
    <html><body><ul><li>
      <a href="/zcfb/blgg/gg/2026/art/2026/art_helium_test.html">
        商务部公告2026年第99号 关于自今日起暂停氦出口的公告
      </a><span>2026-07-10</span>
    </li></ul></body></html>
    """
    items = khs_policy_watch.parse_mofcom_html(fixture, source)
    if len(items) != 1:
        raise AssertionError(f"MOFCOM official parser expected 1 item, got {len(items)}")
    alert = khs_policy_watch.classify_item(items[0])
    if not alert or "china_trade_controls" not in (alert.get("matched") or {}):
        raise AssertionError("MOFCOM helium export suspension did not reach the policy classifier")
    khs_policy_alert_router.apply_router_overrides(alert)
    title = khs_policy_alert_router.safe_title(alert)
    if "중국 상무부" not in title or "헬륨" not in title or "수출 일시 중단" not in title:
        raise AssertionError(f"MOFCOM alert title was not specifically translated: {title}")
    if "반도체/HBM 공정가스" not in (alert.get("sectors") or []):
        raise AssertionError("MOFCOM helium alert lost its Korean semiconductor gas value chain")
    if set(alert.get("impacts") or []) != {"매출·마진·현금흐름", "수급", "시간표"}:
        raise AssertionError(f"MOFCOM decision-impact matrix mismatch: {alert.get('impacts')}")
    rendered = khs_policy_alert_router.render_policy_report(
        [alert],
        dt.datetime(2026, 7, 10, 6, 30, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    if title not in rendered or "반도체·HBM 공정" not in rendered or "산업가스" not in rendered:
        raise AssertionError("MOFCOM compact Korean report dropped its title or Korean value chain")
    mismatch = khs_telegram_delivery_guard.has_source_body_mismatch(title, rendered)
    if mismatch:
        raise AssertionError(f"MOFCOM source/body guard rejected a matching alert: {mismatch}")
    if khs_telegram_delivery_guard.has_long_english_run(rendered):
        raise AssertionError("MOFCOM alert leaked a long untranslated English block")

    irrelevant_fixture = """
    <html><body><a href="/zcfb/blgg/gg/2026/art/2026/art_food_test.html">
      商务部公告2026年第98号 对原产于加拿大的豌豆淀粉反倾销调查初步裁定
    </a><span>2026-07-10</span></body></html>
    """
    if khs_policy_watch.parse_mofcom_html(irrelevant_fixture, source):
        raise AssertionError("unrelated MOFCOM food anti-dumping notice passed the Korea/strategic-product guard")


def assert_workflow_delivery_dedupe() -> None:
    workflow = POLICY_WORKFLOW.read_text(encoding="utf-8")
    required = [
        "KHS_TELEGRAM_DEDUPE_HOURS",
        "data/khs_telegram_delivery_seen.json",
        "hashlib.sha256(canonical_message(title, body).encode(\"utf-8\"))",
        "semantic_parts = [\"semantic\"]",
        "urllib.parse.urldefrag",
        "telegram_duplicate_skipped",
        "telegram_dry_run",
        "khs_telegram_delivery_confirmed.json",
        "Finalize policy seen state after confirmed Telegram outcome",
        "python scripts/khs_policy_seen_finalize.py",
        "Commit confirmed watch and Telegram state",
        "Upload policy watch verification artifacts",
        "out/khs_telegram_dry_run.md",
        "format_policy_message(title, body)",
        "validate_final_policy_message(title, body)",
        "prepare_telegram_messages(title, body)",
        '"parse_mode": "HTML"',
        '"spectrum": {',
        '"expected_username": "khs88798879_bot"',
        'topic=upper_c_band_auction115 route={route}',
        'if route in {"westinghouse", "ai_force", "spectrum"}',
    ]
    for marker in required:
        if marker not in workflow:
            raise AssertionError(f"KHS policy workflow missing Telegram delivery dedupe marker: {marker}")
    send_index = workflow.index("- name: Send Telegram alert")
    finalize_index = workflow.index("- name: Finalize policy seen state after confirmed Telegram outcome")
    if finalize_index <= send_index:
        raise AssertionError("KHS policy seen state is finalized before Telegram delivery")
    forbidden = [
        r'Actions: {run_url}',
        r'Issues: {issue_url}',
        r'body[:3300]',
    ]
    for marker in forbidden:
        if marker in workflow:
            raise AssertionError(f"KHS policy workflow still appends removed Telegram metadata: {marker}")


def assert_final_policy_telegram_format_and_currency_conversion() -> None:
    now = dt.datetime(2026, 7, 25, 21, 47, tzinfo=ZoneInfo("Asia/Seoul"))
    title = "KHS 신뢰외신 정책 워치: [상·공식 확인 전] 미국, $17.5 billion 원전 대출"
    body = "\n".join(
        [
            "🚨 KHS 신뢰외신 정책·규제 고충격 워치 · 2026년 07월 25일 21:47 KST",
            "",
            "## 1. [상·공식 확인 전] 미국, 원전 대출과 5억유로 협력기금 발표",
            "- 핵심: 미국이 원전 건설에 $17.5 billion 저리 대출을 제시했습니다.",
            "- 투자 관점: 실제 대출 조건과 기자재 발주 일정을 확인합니다.",
            "- 한국장 영향: 국내 원전 기자재의 미국 공급 노출을 확인합니다.",
            "- 의사결정 영향: 매출·마진·현금흐름, 시간표",
            "- 영향 섹터: 원전/전력기기",
            "- 반영/반대: 기대 일부 반영 / 최종 대출계약은 미정",
            "- 실패 신호: 최종 대출계약과 발주가 없으면 약화됩니다.",
            "- 출처: [Reuters](https://www.reuters.com/example-policy-story) · 조회 21:47 KST",
            "",
            "Actions: https://github.com/qedgwangju-dot/khs-watch/actions/runs/1",
            "Issues: https://github.com/qedgwangju-dot/khs-watch/issues",
            "투자 조언이 아닌 참고용 정책·규제 알림입니다.",
        ]
    )
    formatted_title, formatted_body = khs_policy_telegram_formatter.format_policy_message(
        title,
        body,
        rates={"USD": 1400.0, "EUR": 1600.0},
        now=now,
    )
    required = [
        "25조원",
        "8,000억원",
        "- 핵심:",
        "https://www.reuters.com/example-policy-story",
    ]
    for marker in required:
        if marker not in f"{formatted_title}\n{formatted_body}":
            raise AssertionError(f"final policy Telegram format missing: {marker}")
    forbidden = [
        "KHS ",
        "## 1.",
        "- 투자 관점:",
        "- 한국장 영향:",
        "- 영향 섹터:",
        "- 의사결정 영향:",
        "- 반영/반대:",
        "- 실패 신호:",
        "- 원화 환산 기준:",
        "Actions:",
        "Issues:",
        "투자 조언이 아닌 참고용 정책·규제 알림입니다.",
    ]
    for marker in forbidden:
        if marker in f"{formatted_title}\n{formatted_body}":
            raise AssertionError(f"final policy Telegram format leaked removed text: {marker}")
    errors = khs_policy_telegram_formatter.validate_final_policy_message(
        formatted_title,
        formatted_body,
    )
    if errors:
        raise AssertionError(f"final policy Telegram validation failed: {errors}")
    second_title, second_body = khs_policy_telegram_formatter.format_policy_message(
        formatted_title,
        formatted_body,
        rates={"USD": 1400.0, "EUR": 1600.0},
        now=now,
    )
    if (second_title, second_body) != (formatted_title, formatted_body):
        raise AssertionError("policy Telegram formatter is not idempotent")

    multi_amount_title, multi_amount_body = khs_policy_telegram_formatter.format_policy_message(
        "신뢰외신 정책 워치: 글로벌 투자계획",
        "\n".join([
            "1. [상·공식 확인 전] 글로벌 투자계획",
            "- 핵심: 투자액 9500억달러와 추가계획 1조7000억달러가 발표됐습니다.",
            "- 출처: [Reuters](https://www.reuters.com/example-investment-plan)",
        ]),
        rates={"USD": 1462.1},
        now=now,
    )
    multi_core = next(
        line.removeprefix("- 핵심:").strip()
        for line in multi_amount_body.splitlines()
        if line.startswith("- 핵심:")
    )
    for marker in (
        "9500억달러(약 1,389조원)",
        "1조7000억달러(약 2,486조원)",
    ):
        if marker not in multi_core:
            raise AssertionError(f"policy 50-char FX core missing {marker}: {multi_core}")
    if not all(marker in multi_core for marker in ("투자액", "추가계획", "발표됐습니다.")):
        raise AssertionError(f"policy FX conversion lost the amounts' roles or action: {multi_core}")
    multi_errors = khs_policy_telegram_formatter.validate_final_policy_message(
        multi_amount_title,
        multi_amount_body,
    )
    if multi_errors:
        raise AssertionError(f"policy multi-amount format failed: {multi_errors}")


def article_fixture(title: str, body: str, published: str = "2026-07-20T12:00:00-04:00") -> str:
    return f"""
    <html><head>
      <meta property="og:title" content="{title}">
      <meta property="article:published_time" content="{published}">
    </head><body><main><div class="entry-content">
      <h1>{title}</h1>
      <p>{body}</p>
      <p>{body}</p>
    </div></main></body></html>
    """


def assert_whitehouse_detail_body_is_verified() -> None:
    title = (
        "Fact Sheet: President Donald J. Trump Secures America’s Defense Supply "
        "Chains and Ensures Domestic Acquisition of Critical Materials"
    )
    body = (
        "The Executive Order limits waivers for critical materials from covered nations, "
        "requires comprehensive supply chain mapping, and directs qualification of new "
        "domestic and partner nation sources for national security procurement."
    )
    detail = khs_article_detail.extract_article_detail(article_fixture(title, body), title)
    if not detail.get("body_verified") or not detail.get("title_aligned"):
        raise AssertionError(f"White House detail page was not title/body verified: {detail}")
    mismatched = khs_article_detail.extract_article_detail(
        article_fixture("Unrelated ceremonial announcement", body),
        title,
    )
    if mismatched.get("body_verified"):
        raise AssertionError("White House title/body mismatch passed detail verification")


def verified_whitehouse_item(title: str, body: str, link: str) -> dict:
    return {
        "source": "White House fact sheets",
        "title": title,
        "source_title": title,
        "source_abstract": body,
        "source_body": body,
        "summary": body,
        "link": link,
        "published_kst": "2026-07-20T00:00:00+09:00",
        "body_verified": True,
    }


def assert_whitehouse_current_policy_profiles_are_specific() -> None:
    cases = [
        (
            "Fact Sheet: President Donald J. Trump Secures America’s Defense Supply Chains and Ensures Domestic Acquisition of Critical Materials",
            "The Executive Order limits waivers for critical materials from covered nations, requires supply chain mapping, and qualifies domestic sources and partner nation sources. Related: historic defense investment from NATO allies.",
            "https://www.whitehouse.gov/fact-sheets/2026/07/fact-sheet-president-donald-j-trump-secures-americas-defense-supply-chains-and-ensures-domestic-acquisition-of-critical-materials/",
            "백악관, 미 방산 핵심소재 공급망의 적성국 의존 축소 행정명령",
            "공급망 전수지도",
        ),
        (
            "Fact Sheet: President Donald J. Trump Takes Action Against Canada’s Discriminatory Trade Policies",
            "Under section 338 the President imposes additional tariffs on Canada. The 50 percent tariff covers cars, alcohol and dairy and takes effect in 30 days.",
            "https://www.whitehouse.gov/fact-sheets/2026/07/fact-sheet-canada-section-338-tariffs/",
            "백악관, 캐나다 자동차·주류·유제품 등에 추가 50% 관세",
            "서명 30일 뒤",
        ),
        (
            "Fact Sheet: President Donald J. Trump Secures a Historic Trade Deal with Jordan",
            "The agreement on reciprocal trade with Jordan preserves duty-free access. Royal Jordanian will purchase six Boeing 787-9 aircraft for 1.4 billion dollars and Hikma will invest 1 billion dollars.",
            "https://www.whitehouse.gov/fact-sheets/2026/07/fact-sheet-trade-deal-with-jordan/",
            "백악관, 요르단과 상호무역협정 발표",
            "14억달러",
        ),
        (
            "Fact Sheet: President Donald J. Trump Takes Further Action To Adjust Imports Of Aluminum Into The United States",
            "The section 232 program requests onshoring plans for primary aluminum. Approved companies building or expanding a smelter may import at half the otherwise applicable tariff rate.",
            "https://www.whitehouse.gov/fact-sheets/2026/07/fact-sheet-president-donald-j-trump-takes-further-action-to-adjust-imports-of-aluminum-into-the-united-states/",
            "백악관, 미국 알루미늄 제련 투자기업에 232조 관세 절반 적용 추진",
            "기존 232조 세율의 절반",
        ),
    ]
    rendered_alerts = []
    for title, body, link, expected_title, expected_core in cases:
        item = verified_whitehouse_item(title, body, link)
        classified = khs_policy_watch.classify_item(item)
        if not classified:
            raise AssertionError(f"verified White House policy was not classified: {title}")
        khs_policy_alert_router.apply_router_overrides(classified)
        khs_policy_alert_guardrails.ensure_explained(classified)
        if classified.get("title_ko") != expected_title:
            raise AssertionError(
                f"White House profile title mismatch: {classified.get('title_ko')} != {expected_title}"
            )
        if expected_core not in str(classified.get("policy_plain_summary") or ""):
            raise AssertionError(
                f"White House profile summary mismatch: {classified.get('policy_plain_summary')}"
            )
        rendered_alerts.append(classified)
    rendered = khs_policy_alert_router.render_policy_report(
        rendered_alerts,
        dt.datetime(2026, 7, 23, 18, 0, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    for _title, _body, _link, expected_title, _core in cases:
        if expected_title not in rendered:
            raise AssertionError(f"White House Korean title missing from compact render: {expected_title}")
    if "Fact Sheet: President" in rendered:
        raise AssertionError("White House raw English heading leaked into Telegram render")
    assert_compact_prose_limit(rendered, "White House policy")


def assert_whitehouse_fact_sheet_is_preferred_for_duplicate_story() -> None:
    fingerprint = "canada-story"
    proclamation = {
        "source": "White House proclamations",
        "title": "Imposing Additional Duties With Respect to Motor Vehicles",
        "link": "https://www.whitehouse.gov/presidential-actions/canada-motor-vehicles/",
        "fingerprint": fingerprint,
        "whitehouse_story_key": "canada-section-338-tariffs",
    }
    fact_sheet = {
        "source": "White House fact sheets",
        "title": "Fact Sheet: President Donald J. Trump Imposes Additional Tariffs on Canada",
        "link": "https://www.whitehouse.gov/fact-sheets/additional-tariffs-on-canada/",
        "fingerprint": fingerprint,
        "whitehouse_story_key": "canada-section-338-tariffs",
    }
    selected = khs_policy_watch.dedupe_candidate_fingerprints([proclamation, fact_sheet])
    if len(selected) != 1 or selected[0].get("source") != "White House fact sheets":
        raise AssertionError(f"White House duplicate story did not prefer its fact sheet: {selected}")


def assert_policy_seen_waits_for_confirmed_delivery() -> None:
    original = (
        khs_policy_seen_finalize.OUT,
        khs_policy_seen_finalize.DATA,
        khs_policy_seen_finalize.PENDING_PATH,
        khs_policy_seen_finalize.DELIVERY_PATH,
        khs_policy_seen_finalize.SEEN_PATH,
        khs_policy_seen_finalize.SURVIVING_ALERT_PATHS,
    )
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        out = root / "out"
        data = root / "data"
        out.mkdir()
        data.mkdir()
        khs_policy_seen_finalize.OUT = out
        khs_policy_seen_finalize.DATA = data
        khs_policy_seen_finalize.PENDING_PATH = out / "pending.json"
        khs_policy_seen_finalize.DELIVERY_PATH = out / "confirmed.json"
        khs_policy_seen_finalize.SEEN_PATH = data / "seen.json"
        khs_policy_seen_finalize.SURVIVING_ALERT_PATHS = (out / "alerts.json",)
        khs_policy_seen_finalize.PENDING_PATH.write_text(
            json.dumps({"created_at_kst": "2026-07-23T18:00:00+09:00", "seen": {"fp1": {"title": "verified"}}}),
            encoding="utf-8",
        )
        (out / "alerts.json").write_text(
            json.dumps([{"fingerprint": "fp1"}]),
            encoding="utf-8",
        )
        khs_policy_seen_finalize.main()
        if khs_policy_seen_finalize.SEEN_PATH.exists():
            raise AssertionError("policy seen state was committed without confirmed Telegram delivery")
        khs_policy_seen_finalize.DELIVERY_PATH.write_text(
            json.dumps({"status": "confirmed", "confirmed_at_kst": "2026-07-23T18:01:00+09:00"}),
            encoding="utf-8",
        )
        khs_policy_seen_finalize.main()
        state = json.loads(khs_policy_seen_finalize.SEEN_PATH.read_text(encoding="utf-8"))
        if "fp1" not in state.get("seen", {}):
            raise AssertionError("confirmed Telegram delivery did not finalize policy seen state")
    (
        khs_policy_seen_finalize.OUT,
        khs_policy_seen_finalize.DATA,
        khs_policy_seen_finalize.PENDING_PATH,
        khs_policy_seen_finalize.DELIVERY_PATH,
        khs_policy_seen_finalize.SEEN_PATH,
        khs_policy_seen_finalize.SURVIVING_ALERT_PATHS,
    ) = original


def assert_stablecoin_watch_rejects_bok_generic_page() -> None:
    generic = "금융안정업무 소개 한국은행 지급결제 디지털화폐 금융안정 정책 업무 결제 표준"
    if khs_domestic_stablecoin_policy_watch.is_policy_candidate(generic, "Bank of Korea digital currency policy"):
        raise AssertionError("BOK generic financial-stability page passed stablecoin candidate filter")

    direct = "한국은행 원화 스테이블코인 예금 대체 준비자산 상환청구권 발행 주체 규제 법안"
    if not khs_domestic_stablecoin_policy_watch.is_policy_candidate(direct, "Bank of Korea digital currency policy"):
        raise AssertionError("BOK direct stablecoin policy text was over-filtered")

    title = khs_domestic_stablecoin_policy_watch.stablecoin_title("한국은행 한은 금융안정업무 소개 지급결제 디지털화폐")
    if "예금 대체" in title or "준비자산" in title:
        raise AssertionError("BOK actor-only text still selects deposit/reserve stablecoin title")


def assert_stablecoin_semantic_dedupe() -> None:
    base = {
        "title": "국내 디지털자산 정책: 스테이블코인 예금 대체·준비자산 규제 체크",
        "importance": "상",
        "status": "확정",
        "published_kst": "2026-07-06T00:00:00+09:00",
        "matched": {"korea_stablecoin_policy": ["스테이블코인", "예금 대체"]},
        "domestic_stablecoin_policy_watch": True,
        "link": "https://www.bok.or.kr/portal/submain/submain/cbdc.do?menuNo=201136",
        "fingerprint": "source-a",
    }
    duplicate = {
        **base,
        "source": "Bank of Korea payment research",
        "link": "https://www.bok.or.kr/portal/bbs/B0000232/list.do?menuNo=200706",
        "fingerprint": "source-b",
    }
    base["source"] = "Bank of Korea digital currency policy"
    merged = khs_domestic_stablecoin_policy_watch.merge_policy_duplicates([base, duplicate])
    if len(merged) != 1:
        raise AssertionError(f"stablecoin policy semantic dedupe failed: expected 1, got {len(merged)}")
    item = merged[0]
    if "Bank of Korea digital currency policy" not in item.get("source", ""):
        raise AssertionError("stablecoin dedupe dropped first source")
    if "Bank of Korea payment research" not in item.get("source", ""):
        raise AssertionError("stablecoin dedupe dropped second source")
    if len(item.get("source_links") or []) != 2:
        raise AssertionError("stablecoin dedupe did not keep both source links")
    source_fps = set(item.get("source_fingerprints") or [])
    if source_fps != {"source-a", "source-b"}:
        raise AssertionError(f"stablecoin dedupe did not keep source fingerprints: {source_fps}")


def assert_router_final_semantic_dedupe() -> None:
    base = {
        "title": "국내 디지털자산 정책: 스테이블코인 예금 대체·준비자산 규제 체크",
        "importance": "상",
        "status": "확정",
        "published_kst": "2026-07-06T00:00:00+09:00",
        "matched": {"korea_stablecoin_policy": ["스테이블코인", "예금 대체"]},
        "domestic_stablecoin_policy_watch": True,
        "impacts": ["시간표", "수급", "밸류에이션/할인율"],
        "sectors": ["금융/자본시장/스테이블코인"],
        "link": "https://www.bok.or.kr/portal/submain/submain/cbdc.do?menuNo=201136",
        "source": "Bank of Korea digital currency policy",
    }
    duplicate = {
        **base,
        "source": "Bank of Korea payment research",
        "link": "https://www.bok.or.kr/portal/bbs/B0000232/list.do?menuNo=200706",
    }
    merged = khs_policy_alert_router.dedupe_alerts([base, duplicate])
    if len(merged) != 1:
        raise AssertionError(f"router final semantic dedupe failed: expected 1, got {len(merged)}")
    item = merged[0]
    if len(item.get("source_links") or []) != 2:
        raise AssertionError("router final dedupe did not keep both source links")
    rendered_sources = khs_policy_alert_router.source_markdown(item)
    if "Bank of Korea digital currency policy" not in rendered_sources:
        raise AssertionError("router source rendering dropped first source")
    if "Bank of Korea payment research" not in rendered_sources:
        raise AssertionError("router source rendering dropped second source")


def assert_router_keeps_source_families_separate() -> None:
    boem = {
        "source": "BOEM news",
        "title": "Generic policy document",
        "title_ko": "미국 정책 문서 공표",
        "link": "https://www.boem.gov/newsroom/press-releases/boem-initiates-first-step-explore-potential-outer-continental-shelf-space",
        "importance": "상",
        "status": "확정",
        "published_kst": "2026-07-07T23:00:00+09:00",
        "matched": {"agency_order": ["order"]},
        "impacts": ["시간표"],
        "paths": ["정책 타임라인"],
        "sectors": ["정책/규제 일반"],
    }
    fcc = {
        **boem,
        "source": "Federal Register FCC",
        "link": "https://www.federalregister.gov/documents/2026/07/06/2026-13518/prohibiting-importation-and-marketing-of-previously-authorized-covered-communications-equipment",
        "matched": {"agency_order": ["order"]},
    }
    merged = khs_policy_alert_router.dedupe_alerts([boem, fcc])
    if len(merged) != 2:
        raise AssertionError(f"router merged different source families: expected 2, got {len(merged)}")


def assert_whitehouse_video_remarks_are_parsed_but_market_filtered() -> None:
    html = """
    <a href="/videos/president-trump-delivers-remarks-on-semiconductor-tariffs-and-china/">
    President Trump Delivers Remarks on Semiconductor Tariffs and China
    </a>
    July 8, 2026
    <a href="/videos/president-trump-speaks-at-the-faith-freedom-coalition-conference/">
    President Trump Speaks at the Faith & Freedom Coalition Conference
    </a>
    July 8, 2026
    <a href="/videos/president-trump-participates-in-a-nato-leaders-working-session/">
    President Trump Participates in a NATO Leaders Working Session
    </a>
    July 8, 2026
    """
    source = khs_policy_watch.Source("White House remarks", "https://www.whitehouse.gov/remarks/", "whitehouse_html")
    items = khs_policy_watch.parse_whitehouse_html(html, source)
    if len(items) != 3:
        raise AssertionError(f"White House remarks parser did not retain video links: {len(items)}")
    market_item = next((item for item in items if "semiconductor" in item["title"].lower()), None)
    generic_item = next((item for item in items if "faith" in item["title"].lower()), None)
    generic_nato_item = next((item for item in items if "nato" in item["title"].lower()), None)
    if not market_item or "/videos/" not in market_item["link"]:
        raise AssertionError("White House market-moving video remark link was not parsed")
    market_item.update(
        {
            "body_verified": True,
            "source_body": "President Trump announced semiconductor tariffs and China export-control policy.",
        }
    )
    generic_item.update(
        {
            "body_verified": True,
            "source_body": "President Trump addressed a political conference.",
        }
    )
    generic_nato_item.update(
        {
            "body_verified": True,
            "source_body": "President Trump participated in a NATO leaders working session.",
        }
    )
    if not khs_policy_watch.classify_item(market_item):
        raise AssertionError("White House market-moving video remark was not classified")
    if khs_policy_watch.classify_item(generic_item):
        raise AssertionError("White House generic political video remark was classified as high-impact")
    if khs_policy_watch.classify_item(generic_nato_item):
        raise AssertionError("White House generic NATO video without market detail was classified as high-impact")


def assert_whitehouse_executive_order_is_korean_and_not_fcc() -> None:
    item = {
        "source": "White House executive orders",
        "title": "Ushering in the Next Frontier of Quantum Innovation",
        "summary": "White House Executive Order official page link: Ushering in the Next Frontier of Quantum Innovation",
        "source_body": "The Executive Order directs a national quantum innovation and national security program.",
        "link": "https://www.whitehouse.gov/presidential-actions/2026/06/ushering-in-the-next-frontier-of-quantum-innovation/",
        "published_kst": "2026-07-13T00:00:00+09:00",
        "body_verified": True,
    }
    classified = khs_policy_watch.classify_item(item)
    if not classified:
        raise AssertionError("White House quantum executive order was not classified")
    if "fcc_decision_notice" in (classified.get("matched") or {}):
        raise AssertionError("White House executive order was misclassified as an FCC notice")
    title = khs_policy_alert_router.safe_title(classified)
    if title != "백악관, 양자기술 혁신·국가안보 행정명령 발표":
        raise AssertionError(f"White House executive order title was not Korean and specific: {title}")
    if any(token in title for token in ("Quantum Innovation", "FCC", "통신·주파수")):
        raise AssertionError(f"White House executive order title leaked wrong topic: {title}")


def assert_trump_statement_reaches_policy_lane() -> None:
    item = {
        "source": "White House remarks",
        "title": "Remarks by President Donald J. Trump on Semiconductor Tariffs and China",
        "summary": "White House Trump Remarks official page link: Remarks by President Donald J. Trump on Semiconductor Tariffs and China",
        "source_body": "President Trump announced semiconductor tariffs and China export-control policy.",
        "link": "https://www.whitehouse.gov/remarks/2026/07/remarks-by-president-donald-j-trump-on-semiconductor-tariffs-and-china/",
        "published_kst": "2026-07-08T00:00:00+09:00",
        "body_verified": True,
    }
    classified = khs_policy_watch.classify_item(item)
    if not classified:
        raise AssertionError("Trump direct remarks were not classified as a policy alert")
    if "presidential_action" not in (classified.get("matched") or {}):
        raise AssertionError("Trump direct remarks did not carry presidential_action match")
    classified["sectors"] = khs_policy_alert_guardrails.direct_sectors(classified)
    khs_policy_alert_guardrails.ensure_explained(classified)
    if not khs_policy_alert_guardrails.has_actionable_decision_impact(classified):
        raise AssertionError("Trump direct remarks were dropped by policy decision-impact guardrail")
    rendered = khs_policy_alert_router.render_policy_report(
        [classified],
        dt.datetime(2026, 7, 8, 15, 40, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    required = [
        "트럼프 대통령 발언, 시장 영향 정책 신호",
        "- 핵심:",
        "- 의사결정 영향:",
        "백악관 트럼프 발언",
    ]
    for marker in required:
        if marker not in rendered:
            raise AssertionError(f"Trump direct remarks policy render missing: {marker}")
    if "Remarks by President Donald" in rendered:
        raise AssertionError("raw English Trump remarks title leaked into Telegram render")


def assert_nato_defense_fact_sheet_is_not_generic_trump_alert() -> None:
    item = {
        "source": "White House Fact Sheet",
        "title": "Fact Sheet: President Donald J. Trump Secures Historic Defense Investment from NATO Allies, Powering American Industry",
        "summary": (
            "At NATO's 2026 Ankara Summit, President Donald J. Trump announced a surge in defense investment "
            "from Allies, strengthening the U.S. defense industrial base. $3 billion in major deals and joint "
            "ventures were announced, including PAC-3 sustainment, MQ-4C Tritons, ATACMS, AMRAAM, Stinger, "
            "Small Diameter Bomb production, Anduril Barracuda-500 missiles, NATO 3.0, and PURL purchases."
        ),
        "source_body": (
            "At NATO's 2026 Ankara Summit, President Donald J. Trump announced a surge in defense investment "
            "from Allies, strengthening the U.S. defense industrial base. $3 billion in major deals and joint "
            "ventures were announced, including PAC-3, MQ-4C, ATACMS, AMRAAM, Stinger, SDB-I and Barracuda-500."
        ),
        "link": "https://www.whitehouse.gov/fact-sheets/2026/07/fact-sheet-president-donald-j-trump-secures-historic-defense-investment-from-nato-allies-powering-american-industry/",
        "published_kst": "2026-07-08T00:00:00+09:00",
        "body_verified": True,
    }
    classified = khs_policy_watch.classify_item(item)
    if not classified:
        raise AssertionError("NATO defense investment fact sheet was not classified")
    khs_policy_alert_guardrails.ensure_explained(classified)
    rendered = khs_policy_alert_router.render_policy_report(
        [classified],
        dt.datetime(2026, 7, 9, 9, 36, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    required = [
        "백악관, NATO 방위투자 확대·미국 방산 생산 강화 발표",
        "PAC-3",
        "AMRAAM",
        "K-방산",
        "확정 매출은 아닙니다",
    ]
    for marker in required:
        if marker not in rendered:
            raise AssertionError(f"NATO defense fact sheet render missing: {marker}")
    forbidden = [
        "트럼프 대통령 발언, 시장 영향 정책 신호",
        "이란·이스라엘·호르무즈",
    ]
    for marker in forbidden:
        if marker in rendered:
            raise AssertionError(f"NATO defense fact sheet used generic Trump template: {marker}")
    cleanup()
    try:
        (OUT_DIR / "khs_policy_watch_alert_title.txt").write_text(
            "KHS 정책 워치: [상] 백악관, NATO 방위투자 확대·미국 방산 생산 강화 발표\n",
            encoding="utf-8",
        )
        (OUT_DIR / "khs_policy_watch_alert.md").write_text(rendered, encoding="utf-8")
        khs_telegram_delivery_guard.main()
        if not (OUT_DIR / "khs_policy_watch_alert.md").exists():
            raise AssertionError("NATO defense fact sheet was blocked by Telegram delivery guard")
    finally:
        cleanup()


def assert_trump_iran_war_statement_reaches_geopolitical_lane() -> None:
    item = {
        "source": "White House remarks",
        "title": "Remarks by President Donald J. Trump on Iran, Israel, and the Strait of Hormuz",
        "summary": "White House Trump Remarks official page link: Remarks by President Donald J. Trump on Iran, Israel, and the Strait of Hormuz",
        "source_body": "President Trump discussed Iran, Israel, oil shipping, and the Strait of Hormuz.",
        "link": "https://www.whitehouse.gov/remarks/2026/07/remarks-by-president-donald-j-trump-on-iran-israel-and-the-strait-of-hormuz/",
        "published_kst": "2026-07-08T00:00:00+09:00",
        "body_verified": True,
    }
    classified = khs_policy_watch.classify_item(item)
    if not classified:
        raise AssertionError("Trump Iran/Hormuz remarks were not classified as a policy alert")
    classified["sectors"] = khs_policy_alert_guardrails.direct_sectors(classified)
    if "방산/지정학" not in classified.get("sectors", []):
        raise AssertionError(f"Trump Iran/Hormuz remarks missing geopolitics sector: {classified.get('sectors')}")
    if "정유/화학/해운" not in classified.get("sectors", []):
        raise AssertionError(f"Trump Iran/Hormuz remarks missing oil/shipping sector: {classified.get('sectors')}")
    khs_policy_alert_guardrails.ensure_explained(classified)
    if not khs_policy_alert_guardrails.has_actionable_decision_impact(classified):
        raise AssertionError("Trump Iran/Hormuz remarks were dropped by decision-impact guardrail")
    rendered = khs_policy_alert_router.render_policy_report(
        [classified],
        dt.datetime(2026, 7, 8, 15, 45, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    for marker in ("이란·이스라엘·중동 전쟁위험", "정유/화학/해운", "유가·환율·운임·방산"):
        if marker not in rendered:
            raise AssertionError(f"Trump Iran/Hormuz render missing market-impact marker: {marker}")


def assert_trusted_iran_hormuz_escalation_reaches_policy_lane() -> None:
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "iran_hormuz_military_escalation"
    )
    item = {
        "title": "US attacks Iran over ship being hit in Strait of Hormuz; Tehran lashes out again at Gulf Arab states - AP News",
        "source": "AP News",
        "published_kst": "2026-07-12T09:45:00+09:00",
        "link": "https://apnews.com/article/iran-hormuz-regression-fixture",
        "priority": 7,
    }
    if not khs_trusted_policy_news_watch.has_required_terms(item["title"], rule):
        raise AssertionError("trusted Iran/Hormuz escalation headline did not satisfy required terms")
    rendered = khs_trusted_policy_news_watch.render_alert(
        rule,
        [item],
        dt.datetime(2026, 7, 12, 12, 30, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    for marker in (
        "미국, 이란 추가 타격·호르무즈 긴장 고조 보도",
        "- 핵심:",
        "- 출처:",
        "AP News",
    ):
        if marker not in rendered:
            raise AssertionError(f"trusted Iran/Hormuz alert render missing: {marker}")
    for marker in (
        "- 투자 관점:",
        "- 한국장 영향:",
        "- 의사결정 영향:",
        "- 영향 섹터:",
        "- 반영/반대:",
        "- 실패 신호:",
    ):
        if marker in rendered:
            raise AssertionError(f"trusted Iran/Hormuz alert leaked removed field: {marker}")


def assert_trusted_trump_iran_holdoff_summary_and_header() -> None:
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "trump_direct_policy_remarks_watch"
    )
    item = {
        "title": "Trump says he will hold off on fresh Iran attack in hope of quick deal - Reuters",
        "source": "Reuters",
        "published_kst": "2026-08-02T07:33:00+09:00",
        "link": "https://news.google.com/rss/articles/reuters-trump-iran-holdoff-fixture",
        "priority": 8,
    }
    rendered = khs_trusted_policy_news_watch.render_alert(
        rule,
        [item],
        dt.datetime(2026, 8, 2, 12, 29, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    lines = rendered.splitlines()
    if not lines or lines[0] != "2026년 08월 02일 12:29 KST":
        raise AssertionError("trusted-policy body header is not date/time only")
    for marker in (
        "트럼프, 신속한 합의 기대하며 이란 추가 공격 보류",
        "트럼프는 신속한 합의를 기대해 이란 추가 공격을 보류했습니다. 조건부 유예입니다.",
        "Reuters",
    ):
        if marker not in rendered:
            raise AssertionError(f"Trump Iran holdoff alert missing source-specific marker: {marker}")
    if "신뢰외신 정책·규제 고충격 워치" in lines[0]:
        raise AssertionError("trusted-policy body header still contains the watch name")


def assert_trusted_policy_news_story_fingerprint_allows_intraday_updates() -> None:
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "trump_direct_policy_remarks_watch"
    )
    nato_item = {
        "title": "Trump says 'a lot of unity' at NATO summit after lashing out at allies - Reuters",
        "source": "Reuters",
        "published_kst": "2026-07-09T08:58:10+09:00",
        "link": "https://example.com/nato",
    }
    iran_item = {
        "title": "Trump says Iran reached out seeking a new agreement - Bloomberg",
        "source": "Reuters",
        "published_kst": "2026-07-09T14:05:00+09:00",
        "link": "https://example.com/iran-talks",
    }
    if khs_trusted_policy_news_watch.fingerprint(rule, [nato_item]) == khs_trusted_policy_news_watch.fingerprint(rule, [iran_item]):
        raise AssertionError("trusted policy fingerprint still dedupes different Trump stories on the same day")
    legacy_fp = khs_trusted_policy_news_watch.legacy_daily_fingerprint(rule, [nato_item])
    seen = {legacy_fp: {"first_seen_kst": "2026-07-09T13:35:56+09:00"}}
    fresh = khs_trusted_policy_news_watch.unseen_items_for_rule(rule, [iran_item, nato_item], seen)
    if fresh != [iran_item]:
        raise AssertionError(f"legacy daily seen did not allow only fresh intraday Trump item: {fresh}")
    rendered = khs_trusted_policy_news_watch.korean_trump_story_title(iran_item["title"])
    if "이란의 새 합의 요청" not in rendered:
        raise AssertionError(f"Iran new-agreement headline was not translated exactly: {rendered}")
    if not khs_trusted_policy_news_watch.has_required_terms(iran_item["title"], rule):
        raise AssertionError("Trump Iran reached-out/new-agreement headline did not satisfy trusted-news required terms")


def assert_trusted_policy_news_render_is_compact() -> None:
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "trump_direct_policy_remarks_watch"
    )
    item = {
        "title": "Trump says Iran reached out seeking a new agreement - CNBC",
        "source": "CNBC",
        "published_kst": "2026-07-09T19:00:18+09:00",
        "link": "https://news.google.com/example",
        "priority": 3,
    }
    rendered = khs_trusted_policy_news_watch.render_alert_bundle(
        [{"rule": rule, "items": [item], "fingerprint": "test"}],
        dt.datetime(2026, 7, 9, 22, 29, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    required = [
        "트럼프, 이란의 새 합의 요청 연락 공개",
        "이란이 새 합의를 원해 미국에 연락",
        "- 핵심:",
        "- 출처:",
    ]
    for marker in required:
        if marker not in rendered:
            raise AssertionError(f"trusted policy compact render missing: {marker}")
    forbidden = [
        "- 한국 밸류체인:",
        "- 투자 관점:",
        "- 한국장 영향:",
        "- 의사결정 영향:",
        "- 영향 섹터:",
        "- 반영/반대:",
        "- 실패 신호:",
        "외 12개",
        "주요 보도 1",
        "💡 판단:",
        "KHS ",
        "## 1.",
        "트럼프 대통령의 직접 발언이 관세, 수출통제",
        "관세/수출주, 반도체/AI",
    ]
    for marker in forbidden:
        if marker in rendered:
            raise AssertionError(f"trusted policy compact render leaked verbose text: {marker}")
    if len(rendered) > 1200:
        raise AssertionError(f"trusted policy Telegram render is too long: {len(rendered)} chars")
    long_lines = [line for line in rendered.splitlines() if len(line) > khs_telegram_delivery_guard.MAX_BODY_LINE_CHARS]
    if long_lines:
        raise AssertionError(f"trusted policy Telegram render has overlong line: {long_lines[0][:120]}")
    assert_compact_prose_limit(rendered, "trusted policy")


def assert_trusted_trump_rate_and_dollar_profiles_are_specific() -> None:
    cases = [
        (
            "Trump: strong dollar sounds good but 'you make a hell of a lot more' with a weaker one - Reuters",
            "트럼프, 강달러 선호에도 약달러 수익 효과 강조",
            "강달러를 선호하지만 약달러가 수익에 유리",
        ),
        (
            "Trump says US interest rate is at least 3 points too high - Reuters",
            "트럼프, 미국 금리 3%p 이상 과도하다고 주장",
            "미국 금리가 최소 3%p 높다며 인하를 요구",
        ),
        (
            "Trump calls for Fed to cut interest rates by one full point - Reuters",
            "트럼프, 연준 금리 인하 필요성 강조",
            "금리 인하에 나서야 한다고",
        ),
    ]
    for headline, expected_title, expected_core in cases:
        profile = khs_trusted_policy_news_watch.trump_story_profile(headline)
        if not profile:
            raise AssertionError(f"Trump rate/dollar headline lacked exact profile: {headline}")
        if profile.get("title") != expected_title:
            raise AssertionError(
                f"Trump rate/dollar title mismatch: {profile.get('title')} != {expected_title}"
            )
        if expected_core not in str(profile.get("core") or ""):
            raise AssertionError(f"Trump rate/dollar core mismatch: {profile.get('core')}")
    ambiguous = "Trump comments on US economy, interest rates and the dollar - Reuters"
    if khs_trusted_policy_news_watch.trump_story_profile(ambiguous):
        raise AssertionError("ambiguous Trump macro headline received a generic policy profile")


def assert_trusted_trump_current_iran_profiles_are_source_faithful() -> None:
    cases = [
        (
            "Trump says he trusts Russia and China's leaders not to enable Iran - Reuters",
            "트럼프, 러시아·중국이 이란 지원하지 않을 것으로 신뢰",
            "러·중 지도자가 이란 지원을 막을 것으로 믿는다고",
        ),
        (
            "Trump vows to punish Iran for Houthi attacks in Red Sea; oil surges over $100 - Reuters",
            "트럼프, 후티 홍해 공격 관련 이란 응징 경고",
            "후티 공격 배후 이란을 경고했고 유가는 100달러",
        ),
    ]
    for headline, expected_title, expected_core in cases:
        profile = khs_trusted_policy_news_watch.trump_story_profile(headline)
        if not profile:
            raise AssertionError(f"current Trump/Iran headline lacked exact profile: {headline}")
        if profile.get("title") != expected_title:
            raise AssertionError(
                f"current Trump/Iran title mismatch: {profile.get('title')} != {expected_title}"
            )
        if expected_core not in str(profile.get("core") or ""):
            raise AssertionError(f"current Trump/Iran core mismatch: {profile.get('core')}")
        if len(str(profile.get("core") or "")) > 50:
            raise AssertionError(f"current Trump/Iran core exceeds 50 chars: {profile.get('core')}")


def assert_trusted_trump_hormuz_open_is_source_faithful_and_deduped() -> None:
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "trump_direct_policy_remarks_watch"
    )
    item = {
        "title": "Trump says Strait of Hormuz open to commercial traffic - Reuters",
        "source": "Reuters",
        "published_kst": "2026-07-12T22:30:09+09:00",
        "link": "https://example.com/reuters-hormuz-open",
        "priority": 1,
    }
    profile = khs_trusted_policy_news_watch.trump_story_profile(item["title"])
    if not profile:
        raise AssertionError("Reuters Hormuz-open story was not given a concrete Korean profile")
    if profile.get("title") != "트럼프, 호르무즈 해협 상업 통항 가능 발언: 유가·운임 리스크 완화 신호":
        raise AssertionError(f"Hormuz-open title translation is not source-faithful: {profile.get('title')}")
    rendered = khs_trusted_policy_news_watch.render_alert_bundle(
        [{"rule": rule, "items": [item], "fingerprint": "test"}],
        dt.datetime(2026, 7, 13, 9, 0, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    required = [
        "호르무즈 해협 상업 통항 가능 발언",
        "호르무즈 해협이 상업 통항에 열려 있다고",
        "- 핵심:",
        "- 출처:",
    ]
    for marker in required:
        if marker not in rendered:
            raise AssertionError(f"Hormuz-open render missing: {marker}")
    forbidden = [
        "트럼프 에너지 발언",
        "관세/수출주",
        "반도체/AI",
        "전력망/원전",
        "- 투자 관점:",
        "- 한국장 영향:",
        "- 의사결정 영향:",
        "- 영향 섹터:",
        "- 반영/반대:",
        "- 실패 신호:",
    ]
    for marker in forbidden:
        if marker in rendered:
            raise AssertionError(f"Hormuz-open render leaked generic template text: {marker}")
    iran_talks = {
        **item,
        "title": "Trump says US agreed to Iran's request to continue talks, but ceasefire is over - Reuters",
        "published_kst": "2026-07-11T07:25:15+09:00",
        "link": "https://example.com/reuters-iran-talks",
    }
    groups = khs_trusted_policy_news_watch.alert_item_groups(rule, [item, iran_talks])
    if groups != [[item], [iran_talks]]:
        raise AssertionError("different Trump headlines were bundled into one Telegram source chain")
    revised_seen = {khs_trusted_policy_news_watch.fingerprint(rule, [item]): {"first_seen_kst": "2026-07-12T23:01:16+09:00"}}
    if khs_trusted_policy_news_watch.unseen_items_for_rule(rule, [item], revised_seen) != [item]:
        raise AssertionError("corrected Hormuz-open Korean rendering was blocked before one corrective send")
    event_seen = {khs_trusted_policy_news_watch.story_event_fingerprint(rule, [item]): {"first_seen_kst": "2026-07-13T09:00:00+09:00"}}
    updated_item = {**item, "published_kst": "2026-07-13T09:10:00+09:00"}
    if khs_trusted_policy_news_watch.unseen_items_for_rule(rule, [updated_item], event_seen):
        raise AssertionError("same Reuters Hormuz headline re-alerted when only its timestamp changed")
    false_positive = "Trump administration subpoenas New York Times journalists over Air Force One story, newspaper says - Reuters"
    if khs_trusted_policy_news_watch.is_direct_trump_statement_title(false_positive):
        raise AssertionError("third-party newspaper wording was treated as a direct Trump statement")
    if khs_trusted_policy_news_watch.trump_story_profile(false_positive):
        raise AssertionError("Air Force One wording was incorrectly classified as an AI policy story")
    if not khs_trusted_policy_news_watch.is_direct_trump_statement_title(item["title"]):
        raise AssertionError("actual Reuters Trump quote was rejected by the direct-statement gate")


def assert_trusted_heat_mortality_is_source_faithful_and_deduped() -> None:
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "global_extreme_heat_mortality_watch"
    )
    item = {
        "title": "India heatwave kills at least 120 as power demand hits record - Reuters",
        "source": "Reuters",
        "published_kst": "2026-07-14T09:15:00+09:00",
        "link": "https://example.com/reuters-india-heatwave",
        "priority": 1,
    }
    profile = khs_trusted_policy_news_watch.heat_mortality_story_profile(item["title"])
    if not profile:
        raise AssertionError("high-impact heat mortality headline was not given a source-specific Korean profile")
    if profile.get("title") != "인도, 폭염 사망 120명 보도: 전력수요·전력망 리스크 확인":
        raise AssertionError(f"heat mortality title is not source-faithful: {profile.get('title')}")
    rendered = khs_trusted_policy_news_watch.render_alert_bundle(
        [{"rule": rule, "items": [item], "fingerprint": "heat-test"}],
        dt.datetime(2026, 7, 14, 10, 0, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    required = [
        "인도, 폭염 사망 120명 보도",
        "인도 폭염과 사망 120명 발생",
        "- 핵심:",
        "- 출처:",
    ]
    for marker in required:
        if marker not in rendered:
            raise AssertionError(f"heat mortality render missing source-specific marker: {marker}")
    forbidden = [
        "트럼프",
        "반도체/AI",
        "관세/수출주",
        "- 투자 관점:",
        "- 한국장 영향:",
        "- 의사결정 영향:",
        "- 영향 섹터:",
        "- 반영/반대:",
        "- 실패 신호:",
    ]
    for marker in forbidden:
        if marker in rendered:
            raise AssertionError(f"heat mortality render leaked unrelated template text: {marker}")
    if khs_telegram_delivery_guard.has_source_body_mismatch(
        "KHS 신뢰외신 정책 워치: [상·공식 확인 전] " + str(profile["title"]),
        rendered,
    ):
        raise AssertionError("heat mortality rendering failed the final source/body guard")
    if khs_telegram_delivery_guard.has_long_english_run(rendered):
        raise AssertionError("heat mortality rendering leaked a long raw-English run")
    low_impact = "Local heatwave blamed for one death at a village festival - Reuters"
    if khs_trusted_policy_news_watch.is_heat_mortality_high_impact_title(low_impact):
        raise AssertionError("single local heat death was incorrectly made a high-impact market alert")
    if khs_trusted_policy_news_watch.heat_mortality_story_profile(low_impact):
        raise AssertionError("single local heat death received a high-impact Korean profile")
    if not khs_trusted_policy_news_watch.is_trusted_source("World Health Organization (WHO)"):
        raise AssertionError("WHO was not registered as an official heat-mortality source")
    if not khs_trusted_policy_news_watch.is_trusted_source("World Meteorological Organization (WMO)"):
        raise AssertionError("WMO was not registered as an official heat-mortality source")
    groups = khs_trusted_policy_news_watch.alert_item_groups(rule, [item])
    if groups != [[item]]:
        raise AssertionError("heat mortality headline was not isolated into one source chain")
    seen = {khs_trusted_policy_news_watch.story_event_fingerprint(rule, [item]): {"first_seen_kst": "2026-07-14T09:20:00+09:00"}}
    updated_item = {**item, "published_kst": "2026-07-14T10:20:00+09:00"}
    if khs_trusted_policy_news_watch.unseen_items_for_rule(rule, [updated_item], seen):
        raise AssertionError("same heat mortality headline re-alerted when only its timestamp changed")


def assert_iran_hormuz_story_is_source_faithful_and_cooldown_deduped() -> None:
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "iran_hormuz_military_escalation"
    )
    item = {
        "title": "US attacks Iran as Tehran retaliates against UAE tankers in Strait of Hormuz and Bahrain - AP News",
        "source": "AP News",
        "published_kst": "2026-07-14T11:38:00+09:00",
        "link": "https://example.com/ap-iran-hormuz-tankers",
        "priority": 7,
    }
    profile = khs_trusted_policy_news_watch.iran_hormuz_story_profile(item["title"])
    if not profile:
        raise AssertionError("Iran/Hormuz wire headline was not given a source-specific Korean profile")
    if profile.get("title") != "미국·이란 공방과 호르무즈 유조선 위협 보도: 유가·운임 리스크":
        raise AssertionError(f"Iran/Hormuz source title was rendered generically: {profile.get('title')}")
    rendered = khs_trusted_policy_news_watch.render_alert_bundle(
        [{"rule": rule, "items": [item], "fingerprint": "iran-hormuz-test"}],
        dt.datetime(2026, 7, 14, 14, 30, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    required = [
        "미국·이란 공방과 호르무즈 유조선 위협 보도",
        "UAE 유조선·바레인 관련 대응",
        "- 핵심:",
        "- 출처:",
    ]
    for marker in required:
        if marker not in rendered:
            raise AssertionError(f"Iran/Hormuz source-specific rendering missing: {marker}")
    forbidden = [
        "미국, 이란 재공격·호르무즈 상선 피격: 휴전·유가 리스크",
        "트럼프",
        "반도체/AI",
    ]
    for marker in forbidden:
        if marker in rendered:
            raise AssertionError(f"Iran/Hormuz rendering leaked generic or unrelated text: {marker}")
    groups = khs_trusted_policy_news_watch.alert_item_groups(rule, [item])
    if groups != [[item]]:
        raise AssertionError("Iran/Hormuz article was not isolated into its own source chain")
    recent_seen = {
        "prior-escalation": {
            "key": rule.key,
            "first_seen_kst": "2026-07-14T14:05:22+09:00",
        }
    }
    if khs_trusted_policy_news_watch.unseen_items_for_rule(rule, [item], recent_seen):
        raise AssertionError("same Iran/Hormuz escalation phase bypassed the six-hour cooldown")
    later_item = {
        **item,
        "title": "US military says it is striking Iran in response to attack on civilian vessel in Strait of Hormuz - AP News",
        "published_kst": "2026-07-14T21:00:00+09:00",
        "link": "https://example.com/ap-iran-civilian-vessel",
    }
    if khs_trusted_policy_news_watch.unseen_items_for_rule(rule, [later_item], recent_seen) != [later_item]:
        raise AssertionError("a materially later Iran/Hormuz escalation was incorrectly blocked after cooldown")
    if khs_trusted_policy_news_watch.iran_hormuz_story_profile("Iran official meets Gulf diplomats - AP News"):
        raise AssertionError("non-escalation Iran headline was incorrectly assigned a market profile")


def assert_state_smr_moc_reaches_policy_lane() -> None:
    source_body = (
        "On July 7, 2026, while visiting Türkiye for the NATO Summit and commencing at 6:40 p.m. local time "
        "(0:40 a.m. on July 8, Japan time), "
        "the Foreign Ministers of Japan, the United States, and the Republic of Korea signed the "
        "Memorandum of Cooperation on Small Modular Reactor (SMR) Cooperation. The MOC promotes "
        "coordination on deployment of SMRs in third-party countries and energy security in the Indo-Pacific. "
        "The overview says to identify interested host countries, support SMR deployment in industrial "
        "power facilities, encourage consortia among the three countries' nuclear industries, and mobilize financing and investment."
    )
    item = {
        "source": "Japan Ministry of Foreign Affairs",
        "title": "Japan-U.S.-ROK Foreign Ministers’ Meeting",
        "source_title": "Japan-U.S.-ROK Foreign Ministers’ Meeting",
        "source_body": source_body,
        "summary": source_body,
        "link": "https://www.mofa.go.jp/a_o/na2/pageite_000001_01712.html",
        "published_kst": "2026-07-07T00:00:00+09:00",
    }
    classified = khs_policy_watch.classify_item(item)
    if not classified:
        raise AssertionError("State Department SMR MOC was not classified as a policy alert")
    if "state_smr_moc_policy" not in (classified.get("matched") or {}):
        raise AssertionError(f"State Department SMR MOC missing state_smr_moc_policy match: {classified.get('matched')}")
    classified["sectors"] = khs_policy_alert_guardrails.direct_sectors(classified)
    khs_policy_alert_guardrails.ensure_explained(classified)
    if not khs_policy_alert_guardrails.has_actionable_decision_impact(classified):
        raise AssertionError("State Department SMR MOC was dropped by policy decision-impact guardrail")
    rendered = khs_policy_alert_router.render_policy_report(
        [classified],
        dt.datetime(2026, 7, 8, 22, 20, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    required = [
        "미·일·한, 제3국 SMR 배치 협력 MOC 체결",
        "후보국 발굴",
        "금융·투자 동원",
        "확정 매출 확인 불가",
        "SMR·원전 개발",
        "2026년 7월 7일",
        "튀르키예 현지 18:40",
        "2026년 7월 8일",
        "일본 시각 00:40",
        "발효·준수 일정은 원문에 별도 날짜로 명시되지 않음",
    ]
    for marker in required:
        if marker not in rendered:
            raise AssertionError(f"State Department SMR MOC render missing: {marker}")
    forbidden = [
        "The United States, Japan, and the Republic of Korea Sign",
        "- 원제:",
        "State Department office spokesperson",
    ]
    for marker in forbidden:
        if marker in rendered:
            raise AssertionError(f"State Department SMR MOC raw text leaked: {marker}")
    unsupported = ["FIRST", "Samsung C&T", "삼성물산", "GE Vernova", "BWRX-300"]
    for marker in unsupported:
        if marker in rendered:
            raise AssertionError(f"SMR MOC summary added a fact absent from its source: {marker}")


def assert_whitehouse_trilateral_fact_sheet_is_not_smr_moc() -> None:
    source_body = (
        "The White House November 20, 2026. President Donald J. Trump concluded a four-day visit to the "
        "Philippines and China. This week, in the Indo-Pacific, the President secured trade and energy wins. "
        "The page describes an Alaska LNG pipeline funded by South Korea and Taiwan and a first-ever trilateral "
        "meeting with the Presidents of Russia and China, where Trump called for reducing nuclear weapons."
    )
    item = {
        "source": "White House fact sheets",
        "title": "President Trump Brings Home Billions in Economic Growth and Strengthens America’s Security",
        "source_title": "President Trump Brings Home Billions in Economic Growth and Strengthens America’s Security",
        "source_abstract": "President Donald J. Trump concluded a four-day visit to the Philippines and China.",
        "source_body": source_body,
        "summary": source_body,
        "link": "https://www.whitehouse.gov/fact-sheets/2026/11/president-trump-brings-home-billions-in-economic-growth-and-strengthens-americas-security/",
        "published_kst": "2026-11-21T00:39:53+09:00",
        "body_verified": True,
        "document_type": "Fact Sheet",
    }
    classified = khs_policy_watch.classify_item(item)
    if classified and "state_smr_moc_policy" in (classified.get("matched") or {}):
        raise AssertionError(f"General Indo-Pacific/trilateral wording matched SMR MOC: {classified['matched']}")

    stale_marker_item = {
        **item,
        "matched": {"state_smr_moc_policy": ["trilateral", "indo-pacific"]},
    }
    khs_policy_alert_explainer.ensure_explained(stale_marker_item)
    title = khs_policy_alert_router.safe_title(stale_marker_item)
    fields = " ".join(
        str(stale_marker_item.get(key) or "")
        for key in ("title_ko", "policy_plain_summary", "investment_view", "korea_market_impact", "sectors")
    )
    if "제3국 SMR 배치 협력 MOC" in title or any(
        marker in fields for marker in ("제3국 SMR 배치 MOC", "FIRST 1,000만", "Samsung C&T", "BWRX-300")
    ):
        raise AssertionError(f"Unrelated White House fact sheet received an SMR MOC profile: {title} / {fields}")


def assert_state_smr_moc_trusted_news_fallback_is_not_overfiltered() -> None:
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "us_japan_korea_smr_moc_state_watch"
    )
    publisher = "Aju Press"
    query = '"United States" "Japan" "Republic of Korea" "Small Modular Reactor" "Memorandum of Cooperation" "Samsung C&T"'
    haystack = " ".join([
        "Seoul, Washington, Tokyo forge SMR export alliance - Aju Press",
        publisher,
        "Seoul, Washington, Tokyo forge SMR export alliance Aju Press",
        query,
    ])
    if not khs_trusted_policy_news_watch.is_rule_trusted_source(publisher, rule):
        raise AssertionError("State SMR MOC fallback source was not rule-trusted")
    if not khs_trusted_policy_news_watch.has_required_terms(haystack, rule):
        raise AssertionError("State SMR MOC fallback query terms were overfiltered")


def assert_boem_space_launch_is_excluded() -> None:
    item = {
        "source": "BOEM news",
        "title": "BOEM Initiates First Step to Explore Potential for Outer Continental Shelf Space Launch & Recovery",
        "summary": "BOEM initiates first step to explore potential Outer Continental Shelf space launch and recovery.",
        "link": "https://www.boem.gov/newsroom/press-releases/boem-initiates-first-step-explore-potential-outer-continental-shelf-space",
        "matched": {"agency_order": ["outer continental shelf", "space launch"]},
    }
    if not khs_policy_alert_guardrails.is_low_impact_false_positive(item):
        raise AssertionError("BOEM OCS space launch/recovery item was not excluded")


def assert_fcc_chinese_optical_transceiver_ban_is_monitored() -> None:
    direct_urls = khs_trusted_policy_news_watch.DIRECT_STORY_URLS.get(
        "us_fcc_chinese_optical_transceiver_ban", ()
    )
    if not any("devdiscourse.com/article/politics/3959328" in fetch_url for fetch_url, _ in direct_urls):
        raise AssertionError("Direct Reuters relay fallback for optical transceivers is missing")
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "us_fcc_chinese_optical_transceiver_ban"
    )
    headline = "EXCLUSIVE-Trump administration drafting ban on Chinese data center devices, sources say"
    text = (
        f"{headline} Reuters says the Federal Communications Commission is drafting an import ban "
        "on new Chinese optical transceivers used in data centers."
    )
    if not khs_trusted_policy_news_watch.has_required_terms(text, rule):
        raise AssertionError("Reuters Chinese optical-transceiver ban headline was not detected")
    if not khs_trusted_policy_news_watch.is_trusted_wire_relay("Devdiscourse", text):
        raise AssertionError("Reuters Devdiscourse relay was not accepted")
    if "광트랜시버" not in rule.core:
        raise AssertionError("Optical-transceiver source-specific core missing")
    profile = khs_trusted_policy_news_watch.item_story_profile(rule, [{
        "title": headline, "description": text, "source": "Reuters",
        "link": "https://www.reuters.com/world/trump-administration-drafting-ban-chinese-data-center-devices-sources-say-2026-08-04/",
    }])
    if not profile or "초안" not in str(profile.get("stage")):
        raise AssertionError("Optical-transceiver draft was promoted to a final policy stage")


def assert_fcc_optics_followup_reaches_telegram_once() -> None:
    watch = khs_trusted_policy_news_watch
    rule = next(rule for rule in watch.STORY_RULES if rule.key == watch.FCC_OPTICS_RULE)
    source, title = watch.FCC_OPTICS_RECOVERY_SOURCES[0]
    now = dt.datetime(2026, 11, 18, 10, tzinfo=watch.KST)
    lead = (
        "The Trump administration plans to press ahead with Chinese data center equipment restrictions "
        "despite opposition from Amazon and Google. The FCC has sought to ban US imports of new models "
        "of Chinese optical transceivers for data centers."
    )
    facts = (
        "Counterpoint Research puts the Chinese share of the optical transceiver market at around two-thirds. A report says that "
        "Coherent and Lumentum lack the scale to replace Chinese suppliers."
    )
    def page(body: str, author: str = "Reuters") -> str:
        return (
            f'<meta property="og:title" content="{title}">'
            f'<meta name="article:author" content="{author}">'
            '<meta property="article:published_time" content="2026-11-18T01:06:35+09:00">'
            f"<article><p>{body}</p></article>"
        )

    assert not watch.has_required_terms(title, rule)
    assert watch.verified_fcc_optics_followup(source, title, page(facts), now) is None
    assert watch.verified_fcc_optics_followup(source, title, page(lead + " " + facts, "Other News"), now) is None
    assert watch.verified_fcc_optics_followup(
        source, title, page(lead.replace("plans to press ahead", "was asked to drop") + " " + facts), now
    ) is None
    assert watch.verified_fcc_optics_followup(source, title, page(lead), now - dt.timedelta(days=1)) is None
    assert watch.verified_fcc_optics_followup(source, title, page(lead), now + dt.timedelta(days=4)) is None

    reprint_title = "FCC advances Chinese optical transceiver import ban despite Big Tech opposition"
    reprint_rss = (
        f"<rss><channel><item><title>{reprint_title}</title>"
        "<link>https://news.google.com/rss/articles/candidate</link>"
        "<source>Reuters</source><pubDate>Tue, 17 Nov 2026 11:02:00 GMT</pubDate>"
        "</item></channel></rss>"
    )
    assert watch.has_required_terms(reprint_title, rule)
    assert watch.fcc_optics_followup_rss_only(reprint_title)
    assert not watch.fcc_optics_followup_rss_only(reprint_title.replace("advances", "adopts"))

    def fetch(url: str, timeout: int = 8) -> str:
        return page(lead + " " + facts) if url == source else reprint_rss
    with patch.object(watch, "fetch_text", side_effect=fetch), patch.object(watch, "load_seen", return_value={"seen": {}}):
        items = watch.collect_rule_items(rule, now)
    assert len(items) == 1
    item = items[0]
    assert item["body_verified"] and item["link"] == source
    assert item["fcc_optics_followup"] == {"china_share": True, "us_scale_gap": True}
    assert watch.alert_confirmation_status(rule, items)[0] == "공식 확인 전"
    draft = {
        "title": "Trump administration drafting ban on new Chinese optical transceivers",
        "description": "The FCC is drafting a ban on new Chinese optical transceiver models.",
        "source": "Reuters",
    }
    final = {**draft, "title": "FCC Adds Chinese Optical Transceivers to the Covered List"}
    mirror = watch.verified_fcc_optics_followup(
        watch.FCC_OPTICS_RECOVERY_SOURCES[1][0], title, page("WASHINGTON, Nov 17 (Reuters) - " + lead + " " + facts), now
    )
    assert mirror and mirror["source"] == "Yahoo Finance (Reuters 기사 전문)"
    groups = watch.alert_item_groups(rule, [item, mirror, draft, final])
    assert [len(group) for group in groups] == [2, 1, 1]
    fp = watch.story_event_fingerprint(rule, items)
    assert fp == watch.story_event_fingerprint(rule, [mirror])
    assert not watch.unseen_items_for_rule(rule, [mirror], {fp: {}})
    assert len({watch.story_event_fingerprint(rule, group) for group in groups}) == 3
    with patch.object(watch, "load_seen", return_value={"seen": {fp: {}}}), patch.object(watch, "fetch_text") as network:
        assert not watch.collect_fcc_optics_followup(rule, now)
        network.assert_not_called()

    redirect = "http://www.bing.com/news/apiclick.aspx?url=" + quote(source, safe="")
    assert watch.fcc_optics_press_url(redirect, from_feed=True) == source
    assert not watch.fcc_optics_press_url("https://www.devdiscourse.com.invalid/article/test", from_feed=True)
    rss = f"<rss><channel><item><title>{title}</title><link>{redirect}</link></item></channel></rss>"

    def discover(url: str) -> str:
        if url.startswith("https://www.bing.com/"):
            return rss
        return fetch(url)
    with (
        patch.object(watch, "FCC_OPTICS_RECOVERY_SOURCES", ()),
        patch.object(watch, "fetch_text", side_effect=discover),
        patch.object(watch, "load_seen", return_value={"seen": {}}),
    ):
        assert watch.collect_fcc_optics_followup(rule, now) == items

    with tempfile.TemporaryDirectory() as tmp:
        lane = khs_telegram_delivery_guard.Lane(
            "trusted_policy_news", Path(tmp) / "title.txt", Path(tmp) / "body.md"
        )
        lane.title.write_text(f"신뢰외신 정책 워치: {watch.story_display_title(rule, items)}", encoding="utf-8")
        lane.body.write_text(watch.render_alert_bundle([{"rule": rule, "items": items}], now), encoding="utf-8")
        khs_telegram_delivery_guard.guard_lane(lane)
        message = khs_policy_telegram_formatter.prepare_telegram_messages(
            lane.title.read_text(encoding="utf-8"), lane.body.read_text(encoding="utf-8")
        )[0]
    for evidence in ("공식 확인 전", "반대에도", "신모델", "3분의 2", "코히런트·루멘텀", "발효일", f'href="{source}">원문</a>'):
        assert evidence in message, evidence
    core = watch.compact_core(rule, items)
    assert len(core) <= 50 and core.endswith("추진합니다.")
    assert "3.2T" not in message and "오이솔루션" not in message


def assert_fcc_sim_fraud_compliance_timeline_reaches_telegram() -> None:
    now = dt.datetime(2026, 11, 18, 16, 44, tzinfo=ZoneInfo("Asia/Seoul"))
    source = next(row for row in khs_policy_watch.SOURCES if row.name == "Federal Register FCC")
    title = "Protecting Consumers From SIM-Swap and Port-Out Fraud"
    slug = "protecting-consumers-from-sim-swap-and-port-out-fraud"
    alerts = []
    official_bodies = {}
    for number, day, section, scope in (
        ("2026-23522", 18, "52.37", "번호이동"),
        ("2026-23400", 17, "64.2010(h)", "SIM 교체"),
    ):
        path = f"2026/11/{day}"
        link = f"https://www.federalregister.gov/documents/{path}/{number}/{slug}"
        row = {
            "title": title,
            "document_number": number,
            "publication_date": f"2026-11-{day}",
            "effective_on": "2023-12-08",
            "type": "Rule",
            "html_url": link,
        }
        item, = khs_policy_watch.parse_federal_register_json(json.dumps({"results": [row]}), source)
        raw = f"""<pre>
        [FR Doc No: {number}]
        FEDERAL COMMUNICATIONS COMMISSION
        [WC Docket No. 21-341; FCC 23-95; FR ID 378222]
        {title}
        ACTION: Final rule; announcement of compliance date.
        DATES:
            Effective date: Amendatory instruction (47 CFR {section}), published
            at 88 FR 85794, December 8, 2023, is effective on November {day}, 2026.
            Compliance date: Compliance with the amendments to 47 CFR {section},
            published at 88 FR 85794, December 8, 2023, for commercial mobile radio
            service providers is required as of December {day}, 2026.
        ADDRESSES: Federal Communications Commission.
        OMB Approval Date: January 15, 2025.
        [FR Doc. {number} Filed 11-{day-1}-26; 8:45 am]
        </pre>"""
        official_bodies[number] = item, raw
        with patch.object(khs_policy_watch, "fetch_text", side_effect=[(None, "timeout"), (raw, None)]) as fetch:
            alert = khs_policy_watch.classify_item(item)
        assert fetch.call_args.args[0].endswith(f"/{path}/{number}.txt")
        assert alert and alert["fcc_sim_fraud_section"] == section, alert
        assert alert["title_ko"] == f"미 FCC, {scope} 사기 방지 규칙 준수일 공지"
        assert alert["policy_timeline"][-1]["date"] == f"2026-12-{day}"
        assert alert["fingerprint"] == khs_policy_watch.hashlib.sha256(
            f"{source.name}|{title}|{link}".encode("utf-8")
        ).hexdigest()[:16], "The original Telegram delivery fingerprint must remain stable"
        alerts.append(alert)

    port_out, raw = official_bodies["2026-23522"]
    wrong_body = official_bodies["2026-23400"][1]
    undated = raw.replace("is required as of December 18, 2026.", "is required [INSERT DATE].")
    for unverified in (wrong_body, undated, None):
        with patch.object(khs_policy_watch, "fetch_text", return_value=(unverified, None)):
            assert khs_policy_watch.classify_item(port_out) is None

    assert len(khs_policy_alert_router.dedupe_alerts([*alerts, dict(alerts[0])])) == 2
    cleanup()
    try:
        OUT_DIR.mkdir(exist_ok=True)
        khs_policy_watch.write_outputs(alerts, [], now)
        khs_policy_alert_guardrails.main()
        khs_policy_alert_router.main()
        khs_telegram_delivery_guard.main()
        title_path = OUT_DIR / "khs_policy_watch_alert_title.txt"
        body_path = OUT_DIR / "khs_policy_watch_alert.md"
        telegram = khs_policy_telegram_formatter.prepare_telegram_html(
            title_path.read_text(encoding="utf-8"), body_path.read_text(encoding="utf-8")
        )
        for alert, day in zip(alerts, (18, 17)):
            assert f'<a href="{alert["link"]}">원문</a>' in telegram, telegram
            assert f"<b>2026년 12월 {day}일</b>: 이동통신사 준수 의무 시작" in telegram, telegram
            assert f"<b>2026년 11월 {day}일</b>: 이번 공지 관보 게재·발효" in telegram, telegram
            assert f"47 CFR {alert['fcc_sim_fraud_section']}" in telegram, telegram
        assert "FCC, 통신·주파수·위성 규제 문서 공표" not in telegram, telegram
        assert "11/17 22:45 KST" in telegram, telegram
    finally:
        cleanup()
    print("fcc_sim_fraud_compliance_timeline=passed")


def assert_korea_trade_remedy_final_rate_change_is_monitored() -> None:
    source = next(
        source for source in khs_policy_watch.SOURCES
        if source.name == "Federal Register Korea trade remedies"
    )
    if "Republic+of+Korea" not in source.url or "antidumping" not in source.url:
        raise AssertionError("Korea AD/CVD Federal Register source query is incomplete")

    item = {
        "source": "Federal Register Korea trade remedies",
        "title": (
            "Heavy Walled Rectangular Welded Carbon Steel Pipes and Tubes From the Republic of Korea: "
            "Final Results of the Antidumping Duty Administrative Review; 2023-2024"
        ),
        "summary": (
            "Notice; 2026-19272. A-580-880. Commerce determines that heavy walled rectangular welded "
            "carbon steel pipes and tubes from the Republic of Korea were not sold at less than normal value."
        ),
        "document_number": "2026-19272",
        "published_kst": "2026-09-21T09:00:00+09:00",
        "link": "https://www.federalregister.gov/documents/2026/09/21/2026-19272/example",
    }
    classified = khs_policy_watch.classify_item(item)
    if not classified:
        raise AssertionError("Korea AD/CVD final result was not classified")
    khs_policy_alert_explainer.ensure_explained(classified)

    expected = {
        "title_ko": "미 상무부, 한국 후육 사각강관 반덤핑 최종마진 3개사 0.00% 확정",
        "importance": "상",
        "status": "확정",
    }
    for key, value in expected.items():
        if classified.get(key) != value:
            raise AssertionError(f"Korea trade-remedy {key} mismatch: {classified.get(key)!r}")
    if khs_policy_alert_guardrails.korean_title_for(classified) != expected["title_ko"]:
        raise AssertionError("Korea trade-remedy Korean title was not preserved")
    if khs_policy_alert_router.display_source("Federal Register Korea trade remedies") != "미 연방관보 한국 무역구제":
        raise AssertionError("Korea trade-remedy source label was not Koreanized")

    summary = str(classified.get("policy_plain_summary") or "")
    for marker in ("동아스틸", "하이스틸", "국제강재", "35.11%", "0.00%", "2026년 9월 21일"):
        if marker not in summary:
            raise AssertionError(f"Korea trade-remedy summary missing: {marker}")
    counter = str(classified.get("counter") or "")
    for marker in ("Section 232", "3.24%"):
        if marker not in (counter + " " + str(classified.get("korea_market_impact") or "")):
            raise AssertionError(f"Korea trade-remedy guard missing: {marker}")


def assert_congress_chinese_optical_transceiver_bill_is_monitored() -> None:
    official = khs_trusted_policy_news_watch.OFFICIAL_DIRECT_STORIES.get(
        "us_congress_chinese_optical_transceiver_restriction", ()
    )
    if not any("mccormick.senate.gov" in row[0] for row in official):
        raise AssertionError("Official Senate optical-transceiver source is missing")
    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "us_congress_chinese_optical_transceiver_restriction"
    )
    reuters_title = "US lawmakers aim to keep China's datacenter tech out of sensitive government systems"
    if not khs_trusted_policy_news_watch.has_required_terms(reuters_title, rule):
        raise AssertionError("Congressional Chinese optical-transceiver bill headline was not detected")
    senate_title = (
        "Senators McCormick, Gallego, Cornyn, Fetterman introduce bill to keep Chinese "
        "transceivers out of U.S. national security systems"
    )
    if not khs_trusted_policy_news_watch.has_required_terms(senate_title, rule):
        raise AssertionError("Official Senate optical-transceiver bill headline was not detected")

    combined_rule = " ".join([rule.core, rule.point, rule.counter, rule.follow_up])
    for marker in (
        "InnoLight", "Eoptolink", "펌웨어", "소프트웨어", "부품", "5년",
        "Section 1260H", "미국·동맹국 생산능력", "갱신 가능한 면제", "의회 보고",
    ):
        if marker not in combined_rule:
            raise AssertionError(f"Congress optical-transceiver alert detail missing: {marker}")

    official_item = {
        "title": "SENATORS MCCORMICK, GALLEGO, CORNYN, FETTERMAN INTRODUCE BILL TO KEEP CHINESE TRANSCEIVERS OUT OF U.S. NATIONAL SECURITY SYSTEMS",
        "description": (
            "Securing National Security Systems from Chinese Optical Transceivers Act covers InnoLight and Eoptolink "
            "and national security systems."
        ),
        "source": "U.S. Senate (Sen. Dave McCormick)",
        "link": "https://www.mccormick.senate.gov/news/press-releases/example/",
        "published_kst": "2026-09-25T09:00:00+09:00",
    }
    status, detail = khs_trusted_policy_news_watch.alert_confirmation_status(rule, [official_item])
    if status != "공식 확인" or "공식 보도자료" not in detail:
        raise AssertionError("Official Senate optical-transceiver source was not upgraded to 공식 확인")

    semantic = khs_trusted_policy_news_watch.semantic_policy_event_key(official_item)
    if semantic != "us-congress-chinese-optical-transceiver-introduced":
        raise AssertionError(f"Congress optical-transceiver semantic key mismatch: {semantic}")

    senate_passed = dict(official_item)
    senate_passed["title"] = "Senate passes Securing National Security Systems from Chinese Optical Transceivers Act"
    if khs_trusted_policy_news_watch.semantic_policy_event_key(senate_passed) != "us-congress-chinese-optical-transceiver-senate-passed":
        raise AssertionError("Senate passage did not become a new semantic event")

    commerce_report = dict(official_item)
    commerce_report["title"] = "Commerce releases allied optical transceiver production capacity assessment"
    if khs_trusted_policy_news_watch.semantic_policy_event_key(commerce_report) != "us-congress-chinese-optical-transceiver-commerce-assessment":
        raise AssertionError("Commerce capacity assessment did not become a new semantic event")

    profile = khs_trusted_policy_news_watch.item_story_profile(rule, [official_item]) or {}
    rendered = khs_trusted_policy_news_watch.render_alert(rule, [official_item], dt.datetime(2026, 9, 30, 9, 0, tzinfo=ZoneInfo("Asia/Seoul")))
    for marker in (
        "2026년 6월 InnoLight Section 1260H",
        "펌웨어·소프트웨어·부품",
        "Commerce가 미국·동맹국 생산능력",
        "갱신 가능한 면제",
        "의회에 보고",
        "전체 상업용 데이터센터",
        "오이솔루션",
        "빛과전자(구 라이트론)",
        "쏠리드",
        "LS전선",
        "대한전선",
        "Coherent·Lumentum",
        "면제 확대·AI 인프라 구축 지연",
        "미국 정부 지정·연방조달 수주 미확정",
        "5년 전환기간",
    ):
        if marker not in (rendered + " " + str(profile)):
            raise AssertionError(f"Rendered Congress optical-transceiver alert missing: {marker}")



def assert_fcc_upper_c_band_auction115_is_monitored() -> None:
    official = khs_trusted_policy_news_watch.OFFICIAL_API_STORIES.get(
        "us_fcc_upper_c_band_auction115", ()
    )
    if not any(row[1] == "2026-15725" and "federalregister.gov/api/v1/documents.json" in row[0] for row in official):
        raise AssertionError("Official Auction 115 Federal Register API source is missing")

    rule = next(
        rule for rule in khs_trusted_policy_news_watch.STORY_RULES
        if rule.key == "us_fcc_upper_c_band_auction115"
    )
    official_item = {
        "title": (
            "Auction of Flexible-Use Licenses in the Upper C-Band for Next-Generation Wireless Services "
            "Scheduled for April 27, 2027; Comment Sought on Competitive Bidding Procedures for Auction 115"
        ),
        "description": (
            "FCC Auction 115 will offer 3,248 licenses in 3.98-4.14 GHz, 160 megahertz in eight 20-megahertz blocks."
        ),
        "source": "미 연방관보 FCC",
        "link": "https://www.federalregister.gov/documents/2026/08/03/2026-15725/example",
        "published_kst": "2026-08-03T09:00:00+09:00",
    }
    if not khs_trusted_policy_news_watch.has_required_terms(
        " ".join([official_item["title"], official_item["description"], official_item["source"]]), rule
    ):
        raise AssertionError("Auction 115 official notice was not detected")

    status, detail = khs_trusted_policy_news_watch.alert_confirmation_status(rule, [official_item])
    if status != "공식 확인" or "Auction 115" not in detail:
        raise AssertionError("Auction 115 official source was not upgraded to 공식 확인")

    semantic = khs_trusted_policy_news_watch.semantic_policy_event_key(official_item)
    if semantic != "us-fcc-upper-c-band-auction115-scheduled":
        raise AssertionError(f"Auction 115 semantic stage mismatch: {semantic}")

    results_item = dict(official_item)
    results_item["title"] = "FCC announces Auction 115 results and winning bidders for Upper C-Band"
    if khs_trusted_policy_news_watch.semantic_policy_event_key(results_item) != "us-fcc-upper-c-band-auction115-results":
        raise AssertionError("Auction 115 results did not become a new semantic stage")

    profile = khs_trusted_policy_news_watch.item_story_profile(rule, [official_item]) or {}
    rendered = khs_trusted_policy_news_watch.render_alert(
        rule, [official_item], dt.datetime(2026, 10, 1, 12, 0, tzinfo=ZoneInfo("Asia/Seoul"))
    )
    combined = rendered + " " + str(profile)
    for marker in (
        "3,248개",
        "160MHz",
        "2027년 4월 27일",
        "1,000억달러",
        "여러 경매 누적",
        "2030년 12월 31일",
        "2031년 7월 1일",
        "KMW",
        "에이스테크",
        "쏠리드",
        "에치에프알",
        "확정 수주 아님",
        "FCC 원문",
        "Reuters",
    ):
        if marker not in combined:
            raise AssertionError(f"Auction 115 rendered alert missing: {marker}")

    title, formatted = khs_policy_telegram_formatter.format_policy_message(
        "신뢰외신 정책 워치: [상·공식 확인] 미 FCC, Upper C-band Auction 115 확정: 2027년 4월 27일 입찰 예정",
        rendered,
        rates={"USD": 1361.15},
        now=dt.datetime(2026, 10, 1, 12, 0, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    nonempty = [line for line in formatted.splitlines() if line.strip()]
    fx_basis = [line for line in nonempty if line.lstrip().startswith("- 환율 기준:")]
    content_lines = [line for line in nonempty if not line.lstrip().startswith("- 환율 기준:")]
    if len(content_lines) > 7:
        raise AssertionError(f"Auction 115 compact body is too long: {len(content_lines)} content lines")
    if len(fx_basis) != 1:
        raise AssertionError(f"Auction 115 exchange-rate source must appear once, got {len(fx_basis)}")
    telegram_html = khs_policy_telegram_formatter.prepare_telegram_html(title, formatted)
    expected_fcc = (
        '<a href="https://www.federalregister.gov/documents/2026/08/03/2026-15725/'
        'auction-of-flexible-use-licenses-in-the-upper-c-band-for-next-generation-wireless-services-scheduled">원문</a>'
    )
    expected_reuters = (
        '<a href="https://www.reuters.com/business/media-telecom/'
        'us-official-says-upcoming-spectrum-auctions-could-generate-more-than-100-billion-2026-09-17/">Reuters</a>'
    )
    for anchor in (expected_fcc, expected_reuters):
        if anchor not in telegram_html:
            raise AssertionError(f"Auction 115 clickable link missing: {anchor}")
    visible_without_links = telegram_html.replace(expected_fcc, "").replace(expected_reuters, "")
    if "https://www.federalregister.gov/" in visible_without_links or "https://www.reuters.com/" in visible_without_links:
        raise AssertionError("Auction 115 Telegram output exposes a raw URL")


def assert_boem_arctic_drilling_is_source_faithful() -> None:
    item = {
        "source": "BOEM news",
        "title": "Department of the Interior Proposes Targeted Updates to Arctic Exploratory Drilling Rule to Advance American Energy Dominance",
        "link": "https://www.boem.gov/newsroom/press-releases/department-interior-proposes-targeted-updates-arctic-exploratory-drilling",
        "summary": "The proposed rule revises the 2016 Arctic Exploratory Drilling Rule and starts a 90-day public comment period.",
        "source_body": (
            "The proposal updates blowout preventer monitoring, source control and containment equipment, "
            "relief rig capability and the Integrated Operations Plan. It does not approve any specific lease, "
            "exploration plan, permit or drilling activity. A 90-day public comment period will begin."
        ),
        "body_verified": True,
        "matched": {"final_rule": ["proposed rule"]},
    }
    explained = khs_policy_alert_explainer.ensure_explained(item)
    if explained.get("title_ko") != "미 내무부, 북극해 탐사시추 규제 완화안 발표":
        raise AssertionError(f"BOEM Arctic title mismatch: {explained.get('title_ko')}")
    core = str(explained.get("policy_plain_summary") or "")
    for marker in ("2016년", "90일", "승인한 것은 아닙니다"):
        if marker not in core:
            raise AssertionError(f"BOEM Arctic summary missing: {marker}")
    if "트럼프 대통령 발언" in core or "트럼프 대통령 발언" in str(explained.get("title_ko") or ""):
        raise AssertionError("BOEM Arctic release reused generic Trump profile")


def assert_delivery_guard_blocks_duplicate_policy_alerts() -> None:
    cleanup()
    title_path = OUT_DIR / "khs_policy_watch_alert_title.txt"
    body_path = OUT_DIR / "khs_policy_watch_alert.md"
    title_path.write_text("KHS 정책 워치: [상] 국내 디지털자산 정책 중복 테스트\n", encoding="utf-8")
    body_path.write_text(
        "\n".join([
            "🚨 KHS 정책·규제 고충격 워치 · 2026년 07월 06일 22:05 KST",
            "",
            "## 1. [상·확정] 국내 디지털자산 정책: 스테이블코인 예금 대체·준비자산 규제 체크",
            "- 핵심: 원화 스테이블코인·디지털자산 입법은 금융 인프라 재편 이슈입니다.",
            "- 의사결정 영향: 시간표, 수급, 밸류에이션/할인율",
            "- 투자 영향: 지금 붙는 자금은 실적보다 미래 결제 표준 베팅입니다.",
            "- 한국장: 은행, 핀테크, 결제, 가상자산거래소를 봅니다.",
            "- 반영 가능성: 중간.",
            "- 실패 신호: 발행 주체가 좁게 제한되면 테마 확산이 약해집니다.",
            "- 출처: [Bank of Korea digital currency policy](https://www.bok.or.kr/a) · 조회 22:05 KST",
            "",
            "## 2. [상·확정] 국내 디지털자산 정책: 스테이블코인 예금 대체·준비자산 규제 체크",
            "- 핵심: 원화 스테이블코인·디지털자산 입법은 금융 인프라 재편 이슈입니다.",
            "- 의사결정 영향: 시간표, 수급, 밸류에이션/할인율",
            "- 투자 영향: 지금 붙는 자금은 실적보다 미래 결제 표준 베팅입니다.",
            "- 한국장: 은행, 핀테크, 결제, 가상자산거래소를 봅니다.",
            "- 반영 가능성: 중간.",
            "- 실패 신호: 발행 주체가 좁게 제한되면 테마 확산이 약해집니다.",
            "- 출처: [Bank of Korea payment research](https://www.bok.or.kr/b) · 조회 22:05 KST",
            "",
        ]),
        encoding="utf-8",
    )
    khs_telegram_delivery_guard.main()
    if body_path.exists():
        raise AssertionError("delivery guard did not block duplicate policy alerts")


def assert_delivery_guard_preserves_complete_long_prose() -> None:
    exact_value = "가" * 50
    exact_body, exact_changes = compact_prose_lines(f"- 핵심: {exact_value}")
    if exact_body != f"- 핵심: {exact_value}" or exact_changes:
        raise AssertionError("exact 50-character summary was changed")

    over_value = "나" * 51
    over_body, over_changes = compact_prose_lines(f"- 핵심: {over_value}")
    over_summary = over_body.removeprefix("- 핵심: ").strip()
    if over_changes != 1 or len(over_summary) > 50:
        raise AssertionError("exact 51-character summary was not compacted")

    cleanup()
    lane = next(
        item
        for item in khs_telegram_delivery_guard.LANES
        if item.name == "trusted_policy_news"
    )
    lane.title.write_text(
        "KHS 신뢰외신 정책 워치: [상] 미국, 반도체 수출통제 확대 검토\n",
        encoding="utf-8",
    )
    lane.body.write_text(
        "\n".join([
            "2026년 07월 23일 20:00 KST",
            "",
            "1. [상·예비] 미국, 반도체 수출통제 확대 검토",
            (
                "- 핵심: 미국이 첨단 반도체 장비 수출통제를 확대해 한국 기업의 "
                "중국 공장 증설과 장비 반입 일정을 다시 점검하게 됐습니다."
            ),
            (
                "- 출처: [Reuters](https://www.reuters.com/world/us/"
                "semiconductor-export-controls-example/) · 조회 20:00 KST"
            ),
            "",
        ]),
        encoding="utf-8",
    )
    try:
        khs_telegram_delivery_guard.guard_lane(lane)
        if not lane.body.exists():
            raise AssertionError("51-character prose caused the alert to be deleted")
        compacted = lane.body.read_text(encoding="utf-8")
        assert_compact_prose_limit(compacted, "51-character delivery fixture")
        if "미국이 첨단 반도체 장비 수출통제를" not in compacted:
            raise AssertionError("51-character summary lost its source-specific subject")
        if "중국 공장 증설과 장비 반입 일정을 다시 점검하게 됐습니다." not in compacted:
            raise AssertionError("delivery cropped the policy scope or predicate")
        for forbidden in (
            "- 투자 관점:",
            "- 한국장 영향:",
            "- 의사결정 영향:",
            "- 영향 섹터:",
            "- 반영/반대:",
            "- 실패 신호:",
        ):
            if forbidden in compacted:
                raise AssertionError(f"compact trusted-policy alert leaked removed field: {forbidden}")
    finally:
        for path in (lane.title, lane.body, lane.json):
            if path and path.exists():
                path.unlink()
        cleanup()

    decimal_summary = concise_text(
        "HBM4 계약가는 4.5% 인상될 수 있습니다. 후속 협상 확인이 필요합니다.",
    )
    if "4.5%" not in decimal_summary or len(decimal_summary) > 50:
        raise AssertionError(f"compact summary damaged a decimal value: {decimal_summary}")


def assert_auxiliary_policy_lanes_are_compact() -> None:
    now = dt.datetime(2026, 7, 23, 20, 0, tzinfo=ZoneInfo("Asia/Seoul"))
    nuclear = khs_nuclear_policy_watch.render(
        [{
            "source": "DOE Nuclear Energy",
            "title": "9 Key Takeaways from President Trump's Executive Orders on Nuclear Energy",
            "link": "https://www.energy.gov/ne/example",
            "published_kst": "2026-07-23T00:00:00+09:00",
            "matched": [
                "westinghouse",
                "ap1000",
                "nuclear reactor",
                "data center",
                "department of energy",
            ],
        }],
        now,
    )
    assert_compact_prose_limit(nuclear, "nuclear policy")

    personnel = "\n".join(
        korea_presidential_postprocess.render_personnel(
            1,
            {
                "source": "대한민국 정책브리핑",
                "title": "금융위원장 인사 발표",
                "summary": "김정책 금융위원장 임명을 공식 발표했습니다.",
                "link": "",
                "published_kst": "2026-07-23T00:00:00+09:00",
            },
            now,
        )
    )
    assert_compact_prose_limit(personnel, "Korea presidential personnel")


def assert_delivery_guard_blocks_source_body_mismatch() -> None:
    cleanup()
    title_path = OUT_DIR / "khs_policy_watch_alert_title.txt"
    body_path = OUT_DIR / "khs_policy_watch_alert.md"
    title = "KHS 정책 워치: [상] FCC, 통신·주파수·위성 규제 문서 공표\n"
    required_lines = required_explanation_lines("FCC inverter policy regression check")
    body = "\n".join([
        "KHS policy watch source/body mismatch regression",
        "",
        "## 1. [상·확정] FCC, 통신·주파수·위성 규제 문서 공표",
        "- 핵심: 미국 FCC가 외국산 에너지 인버터 제한을 검토한다는 본문입니다.",
        *required_lines,
        "- 출처: [미 BOEM](https://www.boem.gov/newsroom/press-releases/boem-initiates-first-step-explore-potential-outer-continental-shelf-space) · 조회 23:05 KST",
        "",
    ])
    title_path.write_text(title, encoding="utf-8")
    body_path.write_text(body, encoding="utf-8")
    reason = khs_telegram_delivery_guard.has_source_body_mismatch(title, body)
    if reason != "boem_source_with_fcc_body":
        raise AssertionError(f"source/body mismatch was not detected: {reason}")
    khs_telegram_delivery_guard.main()
    if body_path.exists():
        raise AssertionError("delivery guard did not block BOEM source with FCC body")


def assert_delivery_guard_blocks_fcc_submarine_inverter_mismatch() -> None:
    cleanup()
    title_path = OUT_DIR / "khs_policy_watch_alert_title.txt"
    body_path = OUT_DIR / "khs_policy_watch_alert.md"
    title = "KHS 정책 워치: [상] FCC, 통신·주파수·위성 규제 문서 공표\n"
    required_lines = required_explanation_lines("FCC submarine cable/inverter mismatch regression check")
    body = "\n".join([
        "🚨 KHS 정책·규제 고충격 워치 · 2026년 07월 08일 15:18 KST",
        "",
        "## 1. [상·확정] FCC, 통신·주파수·위성 규제 문서 공표",
        "- 핵심: 미국 FCC가 국가안보 우려를 이유로 외국산 또는 중국산 에너지 인버터 신규 수입 제한·금지 조치를 검토 중이라는 내용입니다.",
        *required_lines,
        "- 출처: [미 연방관보 FCC](https://www.federalregister.gov/documents/2026/07/08/2026-13765/review-of-submarine-cable-landing-license-rules-and-procedures-to-assess-evolving-national-security) · 조회 15:18 KST",
        "",
    ])
    title_path.write_text(title, encoding="utf-8")
    body_path.write_text(body, encoding="utf-8")
    reason = khs_telegram_delivery_guard.has_source_body_mismatch(title, body)
    expected = "fcc_submarine_cable_source_with_inverter_or_equipment_ban_body"
    if reason != expected:
        raise AssertionError(f"FCC submarine/source body mismatch was not detected: {reason}")
    khs_telegram_delivery_guard.main()
    if body_path.exists():
        raise AssertionError("delivery guard did not block FCC submarine cable source with inverter body")


def assert_delivery_guard_blocks_bok_generic_stablecoin_mismatch() -> None:
    cleanup()
    title_path = OUT_DIR / "khs_policy_watch_alert_title.txt"
    body_path = OUT_DIR / "khs_policy_watch_alert.md"
    title = "KHS 정책 워치: [상] 국내 디지털자산 정책: 스테이블코인 예금 대체·준비자산 규제 체크\n"
    required_lines = required_explanation_lines("BOK generic page/stablecoin mismatch regression check")
    body = "\n".join([
        "🚨 KHS 정책·규제 고충격 워치 · 2026년 07월 09일 12:13 KST",
        "",
        "## 1. [상·확정] 국내 디지털자산 정책: 스테이블코인 예금 대체·준비자산 규제 체크",
        "- 핵심: 원화 스테이블코인·디지털자산 입법은 발행 주체, 준비자산, 지급결제 표준을 둘러싼 금융 인프라 재편 이슈입니다.",
        *required_lines,
        "- 출처: [Bank of Korea digital currency policy](https://www.bok.or.kr/portal/submain/submain/fnncSafety.do?menuNo=201652) · 조회 12:13 KST",
        "",
    ])
    title_path.write_text(title, encoding="utf-8")
    body_path.write_text(body, encoding="utf-8")
    reason = khs_telegram_delivery_guard.has_source_body_mismatch(title, body)
    expected = "bok_generic_page_with_stablecoin_policy_body"
    if reason != expected:
        raise AssertionError(f"BOK generic/source body mismatch was not detected: {reason}")
    khs_telegram_delivery_guard.main()
    if body_path.exists():
        raise AssertionError("delivery guard did not block BOK generic page with stablecoin policy body")


def assert_delivery_guard_blocks_url_topic_missing() -> None:
    cases = [
        (
            "KHS 정책 워치: [상] 트럼프 대통령 발언, 시장 영향 정책 신호\n",
            "트럼프 대통령의 직접 발언이 관세, 반도체, 이란 전쟁위험을 움직일 수 있다는 일반 템플릿입니다.",
            "https://www.whitehouse.gov/fact-sheets/2026/07/fact-sheet-president-donald-j-trump-secures-historic-defense-investment-from-nato-allies-powering-american-industry/",
            "source_topic_missing:nato_defense_investment",
        ),
        (
            "KHS 정책 워치: [상] FCC, 통신·주파수·위성 규제 문서 공표\n",
            "FCC 통신·주파수·위성 규제 문서는 통신 인프라 정책 시간표를 바꿀 수 있다는 일반 템플릿입니다.",
            "https://www.federalregister.gov/documents/2026/07/08/2026-13765/review-of-submarine-cable-landing-license-rules-and-procedures-to-assess-evolving-national-security",
            "source_topic_missing:submarine_cable",
        ),
    ]
    for title, core, link, expected in cases:
        cleanup()
        title_path = OUT_DIR / "khs_policy_watch_alert_title.txt"
        body_path = OUT_DIR / "khs_policy_watch_alert.md"
        required_lines = required_explanation_lines("URL topic missing regression check")
        body = "\n".join([
            "🚨 KHS 정책·규제 고충격 워치 · 2026년 07월 09일 12:30 KST",
            "",
            "## 1. [상·확정] 출처 주제 누락 회귀 테스트",
            f"- 핵심: {core}",
            *required_lines,
            f"- 출처: [공식 출처]({link}) · 조회 12:30 KST",
            "",
        ])
        title_path.write_text(title, encoding="utf-8")
        body_path.write_text(body, encoding="utf-8")
        reason = khs_telegram_delivery_guard.has_source_body_mismatch(title, body)
        if reason != expected:
            raise AssertionError(f"URL topic missing mismatch was not detected: {reason} != {expected}")
        khs_telegram_delivery_guard.main()
        if body_path.exists():
            raise AssertionError(f"delivery guard did not block URL topic missing case: {expected}")


def assert_router_explains_fcc_submarine_cable_policy() -> None:
    item = {
        "source": "Federal Register FCC",
        "title": "Review of Submarine Cable Landing License Rules and Procedures To Assess Evolving National Security",
        "original_title": "Review of Submarine Cable Landing License Rules and Procedures To Assess Evolving National Security",
        "link": "https://www.federalregister.gov/documents/2026/07/08/2026-13765/review-of-submarine-cable-landing-license-rules-and-procedures-to-assess-evolving-national-security",
        "importance": "상",
        "status": "확정",
        "published_kst": "2026-07-08T09:00:00+09:00",
        "matched": {"fcc_decision_notice": ["national security", "rulemaking"]},
        "impacts": ["시간표", "할인율"],
        "paths": ["정책 타임라인", "할인율"],
        "sectors": ["통신/FCC/위성"],
    }
    enriched = khs_policy_alert_router.enrich_missing_context(item)
    khs_policy_alert_router.apply_router_overrides(enriched)
    title = khs_policy_alert_router.safe_title(enriched)
    fields = " ".join(
        str(enriched.get(key) or "")
        for key in ("policy_plain_summary", "investment_view", "korea_market_impact", "sectors")
    ).lower()
    if "해저케이블" not in title and "해저 통신케이블" not in fields:
        raise AssertionError("FCC submarine cable policy was not routed to submarine cable explanation")
    forbidden = ["inverter", "energy inverter", "solar inverter", "인버터", "전력변환장치"]
    for token in forbidden:
        if token.lower() in fields:
            raise AssertionError(f"FCC submarine cable explanation leaked inverter body: {token}")



def assert_domestic_telecom_title_gate_and_semantic_dedupe() -> None:
    dirty_title = "알뜰폰도 '데이터 안심옵션' 도입…다 써도 계속 쓴다 단계하락 1"
    clean_title = khs_domestic_telecom_policy_watch.clean_link_title(dirty_title)
    if clean_title != "알뜰폰도 '데이터 안심옵션' 도입…다 써도 계속 쓴다":
        raise AssertionError(f"telecom accessibility label was not removed: {clean_title}")

    false_titles = [
        "한-아르헨, 핵심광물 협력 MOU 체결…중남미 공급망 협력 본격화 NEW",
        "보훈의료대상자, 인근 병·의원 등 치매 치료비 지원 받을 수 있어",
        "국내 첫 한국형 이지스구축함 건조 본격화",
    ]
    for title in false_titles:
        if khs_domestic_telecom_policy_watch.has_any(
            title,
            khs_domestic_telecom_policy_watch.TITLE_TELECOM_TERMS,
        ):
            raise AssertionError(f"unrelated title passed telecom title gate: {title}")

    true_titles = [
        "알뜰폰도 데이터 안심옵션 도입…다 써도 계속 쓴다",
        "정부, 가계통신비 부담 완화 위한 요금제 개편 발표",
    ]
    for title in true_titles:
        if not khs_domestic_telecom_policy_watch.has_any(
            title,
            khs_domestic_telecom_policy_watch.TITLE_TELECOM_TERMS,
        ):
            raise AssertionError(f"telecom title was blocked: {title}")

    first = khs_domestic_telecom_policy_watch.telecom_event_fingerprint(
        "정부, 통신비 인하 정책 압박 확인",
        "가계통신비 부담 완화 방안을 논의했습니다.",
    )
    second = khs_domestic_telecom_policy_watch.telecom_event_fingerprint(
        "가계통신비 부담 완화 논의",
        "통신요금 개편 가능성을 검토했습니다.",
    )
    if first != second:
        raise AssertionError("generic telecom pressure event did not keep one semantic key")

    concrete = khs_domestic_telecom_policy_watch.telecom_event_fingerprint(
        "알뜰폰 데이터 안심옵션 8월 시행",
        "알뜰폰 데이터 안심옵션을 8월부터 시행합니다.",
    )
    if concrete == first:
        raise AssertionError("concrete telecom implementation collapsed into generic pressure event")

    mvno_first = khs_domestic_telecom_policy_watch.telecom_event_fingerprint(
        dirty_title,
        "정부가 알뜰폰 데이터 안심옵션을 도입합니다.",
    )
    mvno_second = khs_domestic_telecom_policy_watch.telecom_event_fingerprint(
        "알뜰폰 데이터 안심옵션 시행",
        "데이터 소진 뒤에도 저속으로 계속 이용할 수 있습니다.",
    )
    if mvno_first != mvno_second:
        raise AssertionError("same MVNO data-safety policy produced duplicate semantic keys")

    evidence = khs_domestic_telecom_policy_watch.policy_evidence_summary(
        "알뜰폰도 데이터 안심옵션 도입",
        "관련기사 삼성전자 신제품 출시.\n정부는 알뜰폰 데이터 안심옵션을 8월부터 도입한다.",
    )
    if "8월부터 도입" not in evidence or "삼성전자 신제품" in evidence:
        raise AssertionError(f"telecom evidence extraction mismatch: {evidence}")

    alert = {
        "source": "Korea Policy Briefing telecom policy",
        "title": dirty_title,
        "original_title": dirty_title,
        "link": "https://www.korea.kr/news/policyNewsView.do?newsId=148969169",
        "importance": "상",
        "status": "확정",
        "summary": "정부가 알뜰폰 데이터 안심옵션을 도입합니다.",
        "policy_plain_summary": "정부가 알뜰폰 데이터 안심옵션을 도입합니다.",
        "matched": {"korea_telecom_policy": ["알뜰폰", "데이터 안심옵션"]},
        "impacts": ["매출·마진·현금흐름", "시간표"],
        "sectors": ["국내 통신정책/통신3사"],
    }
    khs_policy_alert_router.apply_router_overrides(alert)
    expected_title = "정부, 알뜰폰 데이터 안심옵션 도입"
    expected_core = "정부가 알뜰폰 데이터 소진 뒤에도 저속 이용 가능한 안심옵션을 도입했습니다."
    if khs_policy_alert_router.safe_title(alert) != expected_title:
        raise AssertionError(f"MVNO title mismatch: {khs_policy_alert_router.safe_title(alert)}")
    if alert.get("policy_plain_summary") != expected_core:
        raise AssertionError(f"MVNO core mismatch: {alert.get('policy_plain_summary')}")
    report = khs_policy_alert_router.render_policy_report(
        [alert],
        dt.datetime(2026, 8, 1, 18, 12, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    formatted_title, formatted_body = khs_policy_telegram_formatter.format_policy_message(
        "정책 워치: [상] 정부, 알뜰폰 데이터 안심옵션 도입",
        report,
    )
    errors = khs_policy_telegram_formatter.validate_final_policy_message(
        formatted_title,
        formatted_body,
    )
    if errors:
        raise AssertionError(f"MVNO final Telegram format failed: {errors}")
    if "단계하락" in formatted_body or expected_core not in formatted_body:
        raise AssertionError("MVNO final Telegram message lost the cleaned source-specific core")


def assert_router_explains_current_fcc_documents() -> None:
    cases = [
        (
            {
                "source": "Federal Register FCC",
                "title": "Auction of Flexible Use Licenses in the Upper C-Band for Next-Generation Wireless Services Scheduled",
                "original_title": "Auction of Flexible Use Licenses in the Upper C-Band for Next-Generation Wireless Services Scheduled",
                "link": "https://www.federalregister.gov/documents/2026/08/03/2026-15725/auction-of-flexible-use-licenses-in-the-upper-c-band-for-next-generation-wireless-services-scheduled",
                "importance": "상",
                "status": "확정",
                "published_kst": "2026-08-03T09:00:00+09:00",
                "matched": {"fcc_decision_notice": ["auction", "upper c-band"]},
                "impacts": ["시간표"],
                "paths": ["정책 타임라인"],
                "sectors": ["통신/FCC/위성"],
            },
            "FCC, 상단 C대역 차세대 무선통신 주파수 경매 일정 공표",
            "상단 C대역 100MHz 이상 면허",
        ),
        (
            {
                "source": "Federal Register FCC",
                "title": "Seeking Comment on Prohibiting the Importation and Marketing of Certain Foreign-Produced Communications Equipment",
                "original_title": "Seeking Comment on Prohibiting the Importation and Marketing of Certain Foreign-Produced Communications Equipment",
                "link": "https://www.federalregister.gov/documents/2026/08/03/2026-15659/seeking-comment-on-prohibiting-the-importation-and-marketing-of-certain-foreign-produced",
                "importance": "상",
                "status": "확정",
                "published_kst": "2026-08-03T09:00:00+09:00",
                "matched": {"fcc_decision_notice": ["covered list", "national security", "prohibit"]},
                "impacts": ["매출·마진·현금흐름", "수급", "시간표"],
                "paths": ["정책 타임라인", "공급망"],
                "sectors": ["통신/FCC/위성"],
            },
            "FCC, 외국산 군용급 무인기·핵심부품 수입·판매 금지안 의견수렴",
            "외국산 군용 무인기(UAS)·핵심부품",
        ),
    ]
    routed = []
    for alert, expected_title, expected_core in cases:
        khs_policy_alert_router.apply_router_overrides(alert)
        actual_title = khs_policy_alert_router.safe_title(alert)
        core = str(alert.get("policy_plain_summary") or "")
        if actual_title != expected_title:
            raise AssertionError(f"FCC title mismatch: {actual_title} != {expected_title}")
        if expected_core not in core:
            raise AssertionError(f"FCC core mismatch: {core}")
        routed.append(alert)

    semantic_keys = [
        khs_policy_alert_router.semantic_alert_key(alert)
        for alert in routed
    ]
    if len(set(semantic_keys)) != len(semantic_keys):
        raise AssertionError(f"distinct FCC documents collapsed to one semantic key: {semantic_keys}")

    for alert, expected_title, expected_core in cases:
        report = khs_policy_alert_router.render_policy_report(
            [alert],
            dt.datetime(2026, 8, 1, 15, 59, tzinfo=ZoneInfo("Asia/Seoul")),
        )
        if expected_title not in report or expected_core not in report:
            raise AssertionError(f"FCC rendered report lost source-specific content: {expected_title}")
        if "투자 조언이 아닌 참고용 정책·규제 알림입니다." in report:
            raise AssertionError("removed policy disclaimer leaked into router output")


def assert_fcc_upper_c_band_coordinator_notice_is_source_faithful() -> None:
    title = (
        "Wireless Telecommunications Bureau Seeks Comment on Whether Proposed Upper C-Band "
        "Relocation Coordinator Satisfies Selection Criteria"
    )
    link = (
        "https://www.federalregister.gov/documents/2026/11/24/2026-23905/"
        "wireless-telecommunications-bureau-seeks-comment-on-whether-proposed-upper-c-band-relocation"
    )
    body = "\n".join([
        "FEDERAL COMMUNICATIONS COMMISSION",
        "[GN Docket No. 25-59; DA 26-1248; FR ID 378982]",
        "SUMMARY: The Wireless Telecommunications Bureau invites interested parties to comment on whether the proposed Relocation Coordinator selected by the eligible space station operators in the Upper C-band satisfies the criteria established by the Commission.",
        "DATES: Comments are due on or before December 3, 2026; reply comments are due on or before December 14, 2026.",
        "On July 24, 2026, the Commission released the Upper C-band R&O, which adopted rules to make 160 megahertz of mid-band spectrum available for flexible use throughout the contiguous United States by transitioning incumbent Fixed Satellite Service operations out of 4.0-4.16 GHz.",
        "The R&O required eligible Fixed Satellite Service space station operators to select, no later than January 1, 2027, a Relocation Coordinator to manage the overall transition and coordinate relocation actions among satellite operators, incumbent earth station operators, and new Upper C-band flexible use licensees.",
        "The coordinator will coordinate clearance schedules, engineering analysis, migration obligations, coordination with new licensees, track completion, and mediate scheduling disputes.",
        "On November 17, 2026, all three eligible space station operators announced that they had selected RSM US LLP (RSM) to serve as the Relocation Coordinator.",
        "This Public Notice, GN Docket No. 25-59, DA 26-1248, was released on November 18, 2026.",
        "Following the comment period, the Bureau will issue a final order determining whether the selection criteria have been satisfied. If the criteria are not met, the selection committee will restart its evaluation process and identify a new proposed entity subject to the same public comment and review process.",
        "[FR Doc. 2026-23905 Filed 11-23-26; 8:45 am]",
    ])
    item = {
        "source": "Federal Register FCC",
        "title": title,
        "original_title": title,
        "link": link,
        "document_number": "2026-23905",
        "document_type": "Notice",
        "publication_date": "2026-11-24",
        "published_kst": "2026-11-24T00:00:00+09:00",
        "summary": (
            "Notice; solicitation of comments. The Bureau invites comments on whether the proposed "
            "Relocation Coordinator satisfies FCC selection criteria."
        ),
        "matched": {},
    }
    with patch.object(khs_policy_watch, "fetch_text", return_value=(body, None)):
        classified = khs_policy_watch.classify_item(item)
    if not classified:
        raise AssertionError("Verified FCC RSM coordinator notice was not classified")
    expected_title = "FCC, Upper C-band 160MHz 이전조정자 RSM 적격성 의견수렴"
    if classified.get("title_ko") != expected_title:
        raise AssertionError(f"FCC RSM notice title mismatch: {classified.get('title_ko')}")
    if classified.get("status") != "공식 의견수렴" or classified.get("importance") != "중":
        raise AssertionError("FCC RSM notice status/materiality overstated its current procedural stage")

    rendered = khs_policy_alert_router.render_policy_report(
        [classified], dt.datetime(2026, 11, 24, 20, 5, tzinfo=ZoneInfo("Asia/Seoul"))
    )
    for marker in (
        "위성사업자 3곳이 11월 17일 선정한 RSM US LLP",
        "4.0~4.16GHz",
        "미국 본토에서 160MHz",
        "12월 3일 의견",
        "12월 14일 답변의견",
        "FCC 최종명령",
        "RSM 부적격이면 조정자 재선정",
        "2026년 7월 24일",
        "2026년 11월 18일",
        "2026년 11월 24일",
        expected_title,
    ):
        if marker not in rendered:
            raise AssertionError(f"FCC RSM alert missing source fact or timeline stage: {marker}")
    if "FCC, 통신·주파수·위성 규제 문서 공표" in rendered:
        raise AssertionError("FCC RSM alert fell back to a generic heading/core")
    if "[중·공식 의견수렴]" not in rendered or "[중·확정]" in rendered:
        raise AssertionError("FCC coordinator selection was incorrectly described as confirmed")

    formatted_title, formatted_body = khs_policy_telegram_formatter.format_policy_message(
        "KHS 정책 워치: [중] " + expected_title,
        rendered,
        now=dt.datetime(2026, 11, 24, 20, 5, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    errors = khs_policy_telegram_formatter.validate_final_policy_message(formatted_title, formatted_body)
    if errors:
        raise AssertionError(f"FCC RSM final Telegram formatting failed: {errors}")
    expected_link = f'<a href="{link}">원문</a>'
    telegram_html = khs_policy_telegram_formatter.prepare_telegram_html(formatted_title, formatted_body)
    if expected_link not in telegram_html:
        raise AssertionError("FCC RSM source link was not preserved as a clickable original")

    import hashlib
    expected_fingerprint = hashlib.sha256(f"Federal Register FCC|{title}|{link}".encode()).hexdigest()[:16]
    if classified.get("fingerprint") != expected_fingerprint:
        raise AssertionError("FCC RSM source event changed its existing fingerprint and may resend as a duplicate")

    with patch.object(khs_policy_watch, "fetch_text", return_value=(None, "HTTP 502")):
        unverified = khs_policy_watch.classify_item({
            "source": "Federal Register FCC",
            "title": title,
            "link": link,
            "document_number": "2026-23905",
            "document_type": "Notice",
            "publication_date": "2026-11-24",
            "summary": "FCC public notice seeks comment on the coordinator.",
        })
    if unverified is not None:
        raise AssertionError("FCC RSM notice was allowed through after official body retrieval failed")
    print("fcc_upper_c_band_coordinator_source_fidelity=passed")


def assert_fcc_upper_c_band_auction115_procedures_notice_is_source_faithful() -> None:
    title = (
        "Auction of Flexible-Use Licenses in the Upper C-Band for Next-Generation Wireless Services; "
        "Notice and Filing Requirements, Minimum Opening Bids, Upfront Payments, and Other Procedures "
        "for Auction 115; Bidding Scheduled To Begin April 27, 2027"
    )
    link = (
        "https://www.federalregister.gov/documents/2026/11/25/2026-24013/"
        "auction-of-flexible-use-licenses-in-the-upper-c-band-for-next-generation-wireless-services-notice"
    )
    body = " ".join([
        "FEDERAL COMMUNICATIONS COMMISSION",
        "47 CFR Parts 1 and 27 [AU Docket No. 26-191; DA 26-1219; FR ID 378621]",
        "This document summarizes the procedures, deadlines, upfront payment, and minimum opening bid amounts adopted in the Auction 115 Procedures Public Notice.",
        "The complete text of the Auction 115 Procedures Public Notice was released on November 13, 2026.",
        "DATES: Applications to participate in Auction 115 must be submitted prior to 6:00 p.m. Eastern Time (ET) on January 20, 2027. Upfront payments must be received prior to 6:00 p.m. ET on March 18, 2027. Bidding is scheduled to start on April 27, 2027.",
        "Short-Form Application (FCC Form 175): Filing Window Opens January 6, 2027, 12:00 p.m. Eastern Time (ET). Filing Window Deadline January 20, 2027, 6:00 p.m. ET. Upfront Payments March 18, 2027, 6:00 p.m. ET.",
        "Auction 115 will offer licenses to fulfill a congressional directive that it grant licenses for at least 100 megahertz of spectrum in the 3.98-4.2 GHz band. Auction 115 will offer 3,248 new flexible-use licenses for spectrum in the 3.98-4.14 GHz portion of the Upper C-band throughout the contiguous United States.",
        "OEA and WTB will offer 160 megahertz of spectrum licensed on an unpaired basis in eight 20-megahertz blocks by partial economic area (PEA).",
        "The 20 megahertz in the 4.14-4.16 GHz portion of the Upper C-band will be a guard band and not available for auction.",
        "All licenses for the 3.98-4.14 GHz portion of the Upper C-band will be issued for 15-year, renewable license terms.",
        "Auction 115 will be conducted in two phases using an ascending clock auction format and then an assignment auction phase.",
        "PEAs 1-41 and 43-76, the incumbent FSS operations have a Primary Transition Deadline of December 30, 2030. In PEAs 77-211, 213-263, 265-297, 299-359, and 361-411, incumbent FSS operations have a Final Transition Deadline of June 30, 2031.",
        "[FR Doc No: 2026-24013]",
    ])
    item = {
        "source": "Federal Register FCC",
        "title": title,
        "original_title": title,
        "link": link,
        "document_number": "2026-24013",
        "document_type": "Rule",
        "publication_date": "2026-11-25",
        "published_kst": "2026-11-25T00:00:00+09:00",
        "summary": (
            "This document summarizes the procedures, deadlines, upfront payment, and minimum opening bids "
            "for Auction 115 of 3,248 flexible-use licenses."
        ),
        "matched": {},
    }
    with patch.object(khs_policy_watch, "fetch_text", return_value=(body, None)):
        classified = khs_policy_watch.classify_item(item)
    if not classified:
        raise AssertionError("Verified FCC Auction 115 procedures notice was not classified")
    if classified.get("title_ko") != "FCC, Auction 115 최종 절차 확정: 160MHz·3,248개 면허":
        raise AssertionError(f"FCC Auction 115 procedure title mismatch: {classified.get('title_ko')}")
    if classified.get("status") != "공식 절차 확정" or classified.get("importance") != "상":
        raise AssertionError("FCC Auction 115 procedure status or materiality mismatch")

    rendered = khs_policy_alert_router.render_policy_report(
        [classified], dt.datetime(2026, 11, 25, 16, 14, tzinfo=ZoneInfo("Asia/Seoul"))
    )
    for marker in (
        "2026년 11월 13일",
        "2026년 11월 25일",
        "2027년 1월 6일 12:00",
        "1월 20일 18:00",
        "3월 18일 18:00",
        "4월 27일",
        "2030년 12월 30일",
        "2031년 6월 30일",
        "3.98~4.14GHz 160MHz",
        "3,248개",
        "법정 최소 경매 요건은 100MHz이며, 이번 경매 대상은 실제 160MHz입니다",
        "20MHz 비페어드 8개 블록",
        "4.14~4.16GHz",
        "한국 기업 수주도 확정되지 않았습니다",
    ):
        if marker not in rendered:
            raise AssertionError(f"FCC Auction 115 alert missing verified milestone or fact: {marker}")
    if "상단 C대역 차세대 무선통신 주파수 경매 일정 공표" in rendered:
        raise AssertionError("FCC Auction 115 notice fell back to a generic FCC headline")
    if "100MHz 이상 면허" in rendered or "상단 C대역 100MHz 이상" in rendered:
        raise AssertionError("FCC Auction 115 confused the statutory minimum with the 160MHz auction lot")

    formatted_title, formatted_body = khs_policy_telegram_formatter.format_policy_message(
        "정책 워치: [상·공식 절차 확정] " + classified["title_ko"],
        rendered,
        now=dt.datetime(2026, 11, 25, 16, 14, tzinfo=ZoneInfo("Asia/Seoul")),
    )
    errors = khs_policy_telegram_formatter.validate_final_policy_message(formatted_title, formatted_body)
    if errors:
        raise AssertionError(f"FCC Auction 115 final Telegram formatting failed: {errors}")
    telegram_html = khs_policy_telegram_formatter.prepare_telegram_html(formatted_title, formatted_body)
    expected_link = f'<a href="{link}">원문</a>'
    if expected_link not in telegram_html:
        raise AssertionError("FCC Auction 115 official source link was not clickable")

    import hashlib
    expected_fingerprint = hashlib.sha256(f"Federal Register FCC|{title}|{link}".encode()).hexdigest()[:16]
    if classified.get("fingerprint") != expected_fingerprint:
        raise AssertionError("FCC Auction 115 detail profile changed the previous fingerprint and may resend")

    with patch.object(khs_policy_watch, "fetch_text", return_value=("unrelated FCC public notice", None)):
        mismatched = khs_policy_watch.classify_item({
            **item,
            "source_body": "",
            "verified_body_url": "",
        })
    if mismatched is not None:
        raise AssertionError("FCC Auction 115 generic fallback was allowed after body mismatch")
    with patch.object(khs_policy_watch, "fetch_text", return_value=(None, "HTTP 502")):
        unavailable = khs_policy_watch.classify_item({
            **item,
            "source_body": "",
            "verified_body_url": "",
        })
    if unavailable is not None:
        raise AssertionError("FCC Auction 115 generic alert was allowed after official body fetch failed")
    print("fcc_upper_c_band_auction115_source_fidelity=passed")


def cleanup() -> None:
    for path in POLICY_FILES:
        if path.exists():
            path.unlink()


def required_explanation_lines(note: str) -> list[str]:
    return [
        f"{markers[0]} {note}"
        for markers in khs_telegram_delivery_guard.REQUIRED_EXPLANATION_FIELD_GROUPS
    ]


def write_fcc_regression_fixture() -> None:
    alerts = [
        {
            "source": "Federal Register FCC",
            "title": "Petition for Reconsideration of Action in Rulemaking Proceeding",
            "original_title": "Petition for Reconsideration of Action in Rulemaking Proceeding",
            "link": "https://www.federalregister.gov/documents/2026/07/06/2026-13611/petition-for-reconsideration-of-action-in-rulemaking-proceeding",
            "importance": "상",
            "status": "확정",
            "published_kst": "2026-07-06T09:00:00+09:00",
            "matched": {"fcc_decision_notice": ["proposed rule", "rulemaking"]},
            "impacts": ["시간표", "수급"],
            "paths": ["정책 타임라인", "주파수/통신 규제", "수급"],
            "sectors": ["통신/FCC/위성", "통신장비", "위성통신"],
        },
        {
            "source": "Federal Register FCC",
            "title": "Prohibiting Importation and Marketing of Previously Authorized Covered Communications Equipment Added to the Covered List",
            "original_title": "Prohibiting Importation and Marketing of Previously Authorized Covered Communications Equipment Added to the Covered List",
            "link": "https://www.federalregister.gov/documents/2026/07/06/2026-13518/prohibiting-importation-and-marketing-of-previously-authorized-covered-communications-equipment",
            "importance": "상",
            "status": "확정",
            "published_kst": "2026-07-06T09:00:00+09:00",
            "matched": {"fcc_decision_notice": ["covered list", "national security", "prohibit", "public notice"]},
            "impacts": ["매출·마진·현금흐름", "수급", "시간표"],
            "paths": ["정책 타임라인", "공급망", "밸류체인", "수급"],
            "sectors": ["통신장비", "위성통신", "네트워크 장비"],
        },
    ]
    (OUT_DIR / "khs_policy_watch_alerts.json").write_text(
        json.dumps(alerts, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def assert_policy_output() -> None:
    body_path = OUT_DIR / "khs_policy_watch_alert.md"
    if not body_path.exists():
        raise AssertionError("policy alert body was removed unexpectedly")
    body = body_path.read_text(encoding="utf-8-sig")
    lines = body.splitlines()

    must_contain = [
        "FCC, 보안 위험 통신장비 수입·판매 제한 절차 공표",
        "- 핵심:",
        "- 출처:",
    ]
    for marker in must_contain:
        if marker not in body:
            raise AssertionError(f"missing compact Telegram marker: {marker}")

    forbidden = [
        "- 원제:",
        "- 상태 변화:",
        "- 즉시 체크:",
        "Petition for Reconsideration",
        "Prohibiting Importation and Marketing",
        "Previously Authorized Covered Communications Equipment",
        "인버터",
        "inverter",
        "신뢰외신",
        "fcc_decision_notice",
        "KHS ",
        "## 1.",
        "- 투자 관점:",
        "- 투자 영향:",
        "- 투자 포인트:",
        "- 한국장 영향:",
        "- 한국장:",
        "- 영향 섹터:",
        "- 의사결정 영향:",
        "- 반영/반대:",
        "- 실패 신호:",
        "Actions:",
        "Issues:",
    ]
    low = body.lower()
    for marker in forbidden:
        haystack = low if marker.islower() else body
        needle = marker if marker.islower() else marker
        if needle in haystack:
            raise AssertionError(f"forbidden Telegram text leaked: {marker}")

    long_lines = [line for line in lines if len(line) > khs_telegram_delivery_guard.MAX_BODY_LINE_CHARS]
    if long_lines:
        raise AssertionError(f"overlong Telegram line leaked: {long_lines[0][:120]}")

    alert_count = sum(1 for line in lines if line.startswith("1. ["))
    if alert_count != 1:
        raise AssertionError(f"expected only one delivered alert, got {alert_count}")
    title = (OUT_DIR / "khs_policy_watch_alert_title.txt").read_text(encoding="utf-8-sig")
    if title.startswith("KHS "):
        raise AssertionError("KHS branding remained in the final Telegram title")
    format_errors = khs_policy_telegram_formatter.validate_final_policy_message(title, body)
    if format_errors:
        raise AssertionError(f"general policy final format failed: {format_errors}")
    assert_compact_prose_limit(body, "general policy")


if __name__ == "__main__":
    raise SystemExit(main())
