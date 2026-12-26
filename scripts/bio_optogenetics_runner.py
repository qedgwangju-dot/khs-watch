"""Independent optogenetics execution; shared scheduling and existing sender.

An incomplete source is not a successful scan. A verified report may still be
delivered and its checkpoint saved. No blind retry of an ambiguous POST.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import sys

import bio_single_runner as base

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "out"
STATE = DATA / "optogenetics_translation_watch_state.json"
HEALTH = DATA / "bio_optogenetics_run_health.json"
PENDING = OUT / "optogenetics_translation_watch_pending_state.json"
ALERT = OUT / "optogenetics_translation_alert.md"
PROOF = OUT / "optogenetics_translation_send_confirmed.json"


def read_object(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("optogenetics checkpoint must be an object")
    return value


def write_object(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def validate_pending(pending, old, started):
    stamp = dt.datetime.fromisoformat(pending["last_checked_kst"])
    if stamp.tzinfo is None or stamp < started.replace(microsecond=0):
        raise ValueError("optogenetics checkpoint is stale")
    if pending.get("initialized") is not True or type(pending.get("maplight_health_ok")) is not bool:
        raise ValueError("optogenetics checkpoint identity/coverage invalid")
    for key in ("seen_event_keys", "source_errors", "maplight_source_errors"):
        vals = pending.get(key)
        if not isinstance(vals, list) or any(not isinstance(x, str) for x in vals):
            raise ValueError("optogenetics checkpoint field invalid: " + key)
    if not set(old.get("seen_event_keys") or []).issubset(pending["seen_event_keys"]):
        raise ValueError("optogenetics previous event keys would be lost")
    if not pending["maplight_health_ok"]:
        for key in ("maplight_trial_snapshots", "maplight_seen_milestone_keys", "maplight_last_successful_check_kst"):
            if key in old and pending.get(key) != old[key]:
                raise ValueError("incomplete MapLight scan cannot advance its checkpoint")
    return pending


def main():
    started = dt.datetime.now(base.KST)
    prior = read_object(HEALTH) if HEALTH.exists() else {}
    health = {"run_id": os.getenv("GITHUB_RUN_ID", ""), "started_at_kst": started.isoformat(timespec="seconds"),
              "execution_status": "failed", "source_status": "unverified", "delivery_status": "not_attempted",
              "collector_rc": None, "checkpoint_written": False,
              "last_complete_check_kst": prior.get("last_complete_check_kst", ""),
              "general_source_errors": None, "maplight_source_errors": None}
    rc = 1
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        for path in (PENDING, ALERT, PROOF):
            path.unlink(missing_ok=True)
        old = read_object(STATE) if STATE.exists() else {}
        code, log = base.run([sys.executable, "scripts/optogenetics_translation_watch.py"], timeout=420)
        health["collector_rc"] = code
        if code != 0:
            raise RuntimeError("optogenetics collector failed rc=" + str(code) + ": " + base.concise_delivery_error(log))
        pending = validate_pending(read_object(PENDING), old, started)
        health["general_source_errors"] = len(pending["source_errors"])
        health["maplight_source_errors"] = len(pending["maplight_source_errors"])
        health["source_status"] = "complete" if not pending["source_errors"] and pending["maplight_health_ok"] and not pending["maplight_source_errors"] else "partial"
        if ALERT.exists():
            report = ALERT.read_text(encoding="utf-8")
            reservation = read_object(STATE).get("optogenetics_delivery_pending") or {}
            digest = hashlib.sha256(report.encode("utf-8")).hexdigest()[:24]
            if (not report.strip() or reservation.get("status") != "delivery_unconfirmed"
                    or reservation.get("report_digest") != digest
                    or reservation.get("run_id") != os.getenv("GITHUB_RUN_ID", "")):
                raise ValueError("optogenetics delivery reservation mismatch")
            # Collection is independent of Telegram. Authenticate only when
            # there is a real report to send, using the existing route.
            base.verify_route()
            health["delivery_status"] = "unconfirmed"
            code, log = base.run([sys.executable, "scripts/qlex_telegram_send_v2.py", "out/optogenetics_translation_alert.md"], timeout=100)
            ids = base.confirmed_telegram_ids(log) if code == 0 else []
            if not ids or len(ids) != len(set(ids)) or "chat_verified=true" not in log:
                raise RuntimeError("optogenetics Telegram receipt unconfirmed; no blind resend")
            if read_object(PENDING) != pending or ALERT.read_text(encoding="utf-8") != report:
                raise ValueError("optogenetics report/checkpoint changed during delivery")
            stamp = dt.datetime.now(base.KST).isoformat(timespec="seconds")
            proof = {"status": "confirmed", "confirmed_at_kst": stamp, "message_ids": ids,
                     "recipient_verified": True, "report_digest": digest, "run_id": os.getenv("GITHUB_RUN_ID", "")}
            write_object(PROOF, proof)
            pending.update(last_successful_delivery_kst=stamp, telegram_message_ids=ids,
                           bot_username=os.environ.get("EXPECTED_TELEGRAM_BOT_USERNAME", "").strip().lstrip("@"),
                           recipient_verified=True)
            health["delivery_status"] = "confirmed"
        else:
            if read_object(STATE).get("optogenetics_delivery_pending") if STATE.exists() else False:
                raise ValueError("optogenetics unresolved delivery reservation")
            health["delivery_status"] = "not_needed"
        write_object(STATE, pending)
        health["checkpoint_written"] = True
        health["execution_status"] = "completed"
        if health["source_status"] == "complete":
            health["last_complete_check_kst"] = pending["last_checked_kst"]
            rc = 0
        else:
            rc = 2
    except Exception as exc:
        # Don't echo token-bearing URLs or raw Telegram payloads.
        health["error"] = type(exc).__name__
        if isinstance(exc, (RuntimeError, ValueError)):
            msg = str(exc)
            if msg.startswith("optogenetics ") and "http" not in msg.lower():
                health["error_detail"] = msg[:300]
    finally:
        health["last_attempt_kst"] = dt.datetime.now(base.KST).isoformat(timespec="seconds")
        write_object(HEALTH, health)
        print("optogenetics_lane=" + json.dumps(health, ensure_ascii=False))
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with pathlib.Path(summary).open("a", encoding="utf-8") as out:
                out.write("\n## 광유전학 독립 실행 상태\n\n")
                out.write("실행: " + health["execution_status"] + " · 원천: " + health["source_status"]
                          + " · 발송: " + health["delivery_status"] + "\n")
                status = OUT / "optogenetics_translation_status.md"
                if status.exists():
                    out.write(status.read_text(encoding="utf-8"))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
