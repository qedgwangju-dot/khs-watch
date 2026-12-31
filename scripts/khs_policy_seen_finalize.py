#!/usr/bin/env python3
"""Commit main policy-watch seen state only after a confirmed Telegram delivery."""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
DATA = ROOT / "data"
PENDING_PATH = OUT / "khs_policy_watch_pending_seen.json"
DELIVERY_PATH = OUT / "khs_telegram_delivery_confirmed.json"
SEEN_PATH = DATA / "khs_policy_watch_seen.json"
DOMESTIC_PENDING_PATH = OUT / "khs_domestic_stablecoin_pending_seen.json"
DOMESTIC_STATE_PATH = DATA / "khs_domestic_stablecoin_policy_seen.json"
POLICY_ALERTS_PATH = OUT / "khs_policy_watch_alerts.json"
POLICY_TITLE_PATH = OUT / "khs_policy_watch_alert_title.txt"
TRUSTED_ALERTS_PATH = OUT / "khs_trusted_policy_news_alerts.json"
TRUSTED_TITLE_PATH = OUT / "khs_trusted_policy_news_title.txt"
TRUSTED_STATE_PATH = DATA / "khs_trusted_policy_news_seen.json"
OISP_RULE_KEY = "us_treasury_outbound_ai_robotics_enforcement"
DELIVERY_GATED_RULE_KEYS = {
    OISP_RULE_KEY,
    "us_dhs_deepseek_federal_civilian_exclusion",
    "us_treasury_coins_biotechnology_outbound_nprm",
    "us_fcc_chinese_optical_transceiver_ban",
    "uk_china_ev_tariff_review",
    # One owner and one delivery-gated receipt for the three 2026-10-19 MOFCOM notices.
    "china_mofcom_2026_drone_controls",
    "china_mofcom_2026_tunnel_machine_controls",
    "china_mofcom_2026_dredging_controls",
}
# Every trusted-policy event actually included in the policy Telegram bundle
# must be acknowledged only after a matching Telegram message_id, not at
# collection time. Synthetic/unknown rule keys remain excluded.
try:
    from scripts.khs_trusted_policy_news_watch import STORY_RULES, semantic_fingerprint, supply_signals
except ImportError:  # pragma: no cover - direct script invocation
    from khs_trusted_policy_news_watch import STORY_RULES, semantic_fingerprint, supply_signals
DELIVERY_GATED_RULE_KEYS.update(rule.key for rule in STORY_RULES)

SURVIVING_ALERT_PATHS = (
    OUT / "khs_policy_watch_alerts.json",
    OUT / "khs_korea_presidential_personnel_alerts.json",
)


def load_object(path: Path, fallback: dict) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else fallback
    except Exception:
        return fallback


def surviving_fingerprints() -> set[str]:
    fingerprints: set[str] = set()
    for path in SURVIVING_ALERT_PATHS:
        if not path.exists():
            continue
        try:
            alerts = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        for alert in alerts if isinstance(alerts, list) else []:
            fingerprint = str(alert.get("fingerprint") or "").strip()
            if fingerprint:
                fingerprints.add(fingerprint)
    return fingerprints


def finalize_confirmed_outbound_alert(delivery: dict) -> None:
    # Do not acknowledge an event merely because some *other* policy lane sent.
    # The delivery receipt must match the trusted-policy bundle title exactly.
    if delivery.get("status") != "confirmed":
        return
    try:
        expected_title = TRUSTED_TITLE_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        return
    sent_titles = delivery.get("sent_titles") or []
    confirmed_title = any(
        isinstance(item, dict)
        and item.get("route") == "policy"
        and item.get("title") == expected_title
        for item in sent_titles
    )
    confirmed_id = any(
        isinstance(item, dict)
        and item.get("route") == "policy"
        and isinstance(item.get("message_id"), int)
        and not isinstance(item.get("message_id"), bool)
        and item.get("message_id") > 0
        for item in (delivery.get("message_ids") or [])
    )
    if not (confirmed_title and confirmed_id):
        print("trusted_oisp_seen_finalize=deferred no_matching_telegram_title")
        return
    try:
        events = json.loads(TRUSTED_ALERTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(events, list):
        return
    # The displayed policy bundle includes at most the first three general events.
    selected = [
        event for event in events[:3]
        if isinstance(event, dict) and event.get("key") in DELIVERY_GATED_RULE_KEYS
        and str(event.get("fingerprint") or "").strip()
    ]
    if not selected:
        return
    state = load_object(TRUSTED_STATE_PATH, {"seen": {}, "updated_at_kst": ""})
    seen = state.setdefault("seen", {})
    timestamp = str(delivery.get("confirmed_at_kst") or "")
    for event in selected:
        seen[str(event["fingerprint"])] = {
            "key": str(event.get("key") or ""),
            "title": str(event.get("title") or ""),
            "first_seen_kst": timestamp,
            "status": str(event.get("status") or "공식 확인 전"),
            "sources": [
                str(item.get("source") or "")
                for item in (event.get("items") or [])[:3]
                if isinstance(item, dict)
            ],
        }
        if event.get("key") == supply_signals.RULE_KEY:
            supported = {row[0] for row in supply_signals.IMPACT_FACTS}
            for item in (event.get("items") or [])[:3]:
                if not (item.get("body_verified") is True and item.get("supply_analysis") is True):
                    continue
                facts = set(item.get("supply_impact_facts") or [])
                research_facts = {
                    key for key in facts if item.get("robot_research")
                    and key.startswith(supply_signals.research.PREFIX)
                    and key in (item.get("supply_impact_evidence_sha256") or {})
                }
                transformer_facts = {
                    key for key in facts if item.get("transformer_supply_analysis")
                    and supply_signals.transformer.supported_fact(key)
                    and key in (item.get("supply_impact_evidence_sha256") or {})
                    and key in (item.get("transformer_fact_details") or {})
                }
                for fact in (facts & supported) | research_facts | transformer_facts:
                    marker = semantic_fingerprint(supply_signals.impact_fact_key(fact))
                    seen[marker] = {**seen[event["fingerprint"]], "assertion": fact}
    state["updated_at_kst"] = timestamp
    TRUSTED_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    TRUSTED_STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"trusted_oisp_seen_finalize=committed confirmed={len(selected)}")



def finalize_confirmed_domestic_stablecoin(delivery: dict) -> None:
    """Acknowledge only domestic events present in the actually sent policy bundle."""
    if not DOMESTIC_PENDING_PATH.exists():
        return
    if delivery.get("status") != "confirmed" or int(delivery.get("sent") or 0) <= 0:
        print("domestic_stablecoin_seen_finalize=deferred no_confirmed_send")
        return
    try:
        raw_title = POLICY_TITLE_PATH.read_text(encoding="utf-8").strip()
        surviving = json.loads(POLICY_ALERTS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("domestic_stablecoin_seen_finalize=deferred no_policy_bundle")
        return
    if not isinstance(surviving, list):
        return
    # The live Telegram formatter removes the leading KHS prefix.
    expected_title = raw_title.removeprefix("KHS ").strip()
    title_acked = any(
        isinstance(item, dict)
        and item.get("route") == "policy"
        and item.get("title") == expected_title
        for item in (delivery.get("sent_titles") or [])
    )
    message_acked = any(
        isinstance(item, dict)
        and item.get("route") == "policy"
        and isinstance(item.get("message_id"), int)
        and not isinstance(item.get("message_id"), bool)
        and item["message_id"] > 0
        for item in (delivery.get("message_ids") or [])
    )
    if not (title_acked and message_acked):
        print("domestic_stablecoin_seen_finalize=deferred other_lane_or_bundle")
        return
    included: set[str] = set()
    for alert in surviving:
        if not isinstance(alert, dict) or not alert.get("domestic_stablecoin_policy_watch"):
            continue
        fingerprint = str(alert.get("fingerprint") or "").strip()
        if fingerprint:
            included.add(fingerprint)
        included.update(str(fp) for fp in (alert.get("source_fingerprints") or []) if fp)
    pending = load_object(DOMESTIC_PENDING_PATH, {"seen": {}})
    entries = pending.get("seen") if isinstance(pending.get("seen"), dict) else {}
    confirmed = {key: value for key, value in entries.items() if key in included}
    if not confirmed:
        print(f"domestic_stablecoin_seen_finalize=deferred not_in_sent_bundle pending={len(entries)}")
        return
    state = load_object(DOMESTIC_STATE_PATH, {"seen": {}, "updated_at_kst": ""})
    state.setdefault("seen", {}).update(confirmed)
    state["updated_at_kst"] = str(delivery.get("confirmed_at_kst") or pending.get("created_at_kst") or "")
    DOMESTIC_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOMESTIC_STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"domestic_stablecoin_seen_finalize=committed keys={len(confirmed)}")


def main() -> int:
    delivery = load_object(DELIVERY_PATH, {})
    finalize_confirmed_domestic_stablecoin(delivery)
    finalize_confirmed_outbound_alert(delivery)
    if not PENDING_PATH.exists():
        print("policy_seen_finalize=no_pending")
        return 0
    if delivery.get("status") != "confirmed":
        print("policy_seen_finalize=deferred delivery_not_confirmed")
        return 0

    # Current delivery records always include an explicit sent count. Keep
    # legacy confirmed records (created before that field existed) compatible,
    # while still refusing current duplicate-only/no-send outcomes (sent=0).
    sent_raw = delivery.get("sent")
    if sent_raw is None:
        sent_count = 1
    else:
        try:
            sent_count = int(sent_raw or 0)
        except (TypeError, ValueError):
            sent_count = 0
    if sent_count <= 0:
        print("policy_seen_finalize=deferred no_telegram_send")
        return 0

    pending = load_object(PENDING_PATH, {"seen": {}})
    pending_seen = pending.get("seen") if isinstance(pending.get("seen"), dict) else {}
    surviving = surviving_fingerprints()
    confirmed = {key: value for key, value in pending_seen.items() if key in surviving}
    try:
        from khs_policy_document_facts import SPECS, fingerprint
    except ImportError:
        from scripts.khs_policy_document_facts import SPECS, fingerprint
    correction_keys = {fingerprint(spec) for spec in SPECS} & set(confirmed)
    if correction_keys:
        try:
            expected_title = POLICY_TITLE_PATH.read_text(encoding="utf-8").strip().removeprefix("KHS ")
        except OSError:
            expected_title = ""
        title_acked = expected_title and any(
            isinstance(item, dict) and item.get("route") == "policy" and item.get("title") == expected_title
            for item in delivery.get("sent_titles", [])
        )
        message_acked = any(
            isinstance(item, dict) and item.get("route") == "policy"
            and type(item.get("message_id")) is int and item["message_id"] > 0
            for item in delivery.get("message_ids", [])
        )
        if not (title_acked and message_acked):
            confirmed = {key: value for key, value in confirmed.items() if key not in correction_keys}
            print("policy_document_seen=deferred no_matching_telegram_receipt")
    dropped = sorted(set(pending_seen) - set(confirmed))
    if not confirmed:
        print(
            f"policy_seen_finalize=no_surviving pending={len(pending_seen)} "
            f"dropped={len(dropped)}"
        )
        return 0

    state = load_object(SEEN_PATH, {"seen": {}, "updated_at_kst": ""})
    seen = state.setdefault("seen", {})
    seen.update(confirmed)
    state["updated_at_kst"] = str(delivery.get("confirmed_at_kst") or pending.get("created_at_kst") or "")
    DATA.mkdir(exist_ok=True)
    SEEN_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(
        f"policy_seen_finalize=committed confirmed={len(confirmed)} "
        f"dropped={len(dropped)} sent={sent_count}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
