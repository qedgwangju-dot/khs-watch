from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
DATA = ROOT / "data"
HEARTBEAT = DATA / "bio_watch_heartbeat.json"
ROUTE_FILE = DATA / "bio_telegram_chat_id.enc"


def run(cmd: list[str], timeout: int = 240) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=timeout,
            env=os.environ.copy(),
        )
    except subprocess.TimeoutExpired:
        rendered = " ".join(str(part) for part in cmd)
        return 124, f"TimeoutExpired after {timeout}s: {rendered}"
    text = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return proc.returncode, text[-6000:]


def concise_delivery_error(log: str) -> str:
    """Normalize stack traces to the final durable cause, avoiding signature churn."""
    for line in reversed(str(log).splitlines()):
        text = line.strip()
        if re.match(r'^(?:RuntimeError|ValueError|TypeError|NameError|HTTPError|URLError|TimeoutError|AssertionError|KeyError|UnicodeError|PermissionError):', text):
            return text[:450]
    return (str(log).strip().splitlines() or ['원인 확인 불가'])[-1][:450]


def confirmed_telegram_ids(log: str) -> list[int]:
    if 'telegram_delivery_confirmed=true' not in str(log):
        return []
    m = re.search(r'message_ids=\[([^\]]+)\]', str(log))
    if not m:
        return []
    parts = [part.strip() for part in m.group(1).split(',')]
    if not parts or any(not part.isdecimal() for part in parts):
        return []
    ids = [int(part) for part in parts]
    return ids if all(value > 0 for value in ids) else []


def verified_intismeran_receipt(report: pathlib.Path, pending_path: pathlib.Path,
                                confirmed_path: pathlib.Path, state_path: pathlib.Path) -> dict:
    """Bind the current report, sender acknowledgment and candidate checkpoint.

    A file's mere existence or a zero sender exit code is not delivery proof.
    This function reads only local artifacts and never retries a Telegram POST.
    """
    import intismeran_program_guard as clinical_guard

    try:
        proof = json.loads(confirmed_path.read_text(encoding="utf-8"))
        pending = json.loads(pending_path.read_text(encoding="utf-8"))
        state = json.loads(state_path.read_text(encoding="utf-8"))
        report_text = report.read_text(encoding="utf-8").strip()
    except (OSError, ValueError, UnicodeError) as exc:
        raise ValueError("Intismeran delivery proof/checkpoint unavailable or invalid") from exc
    if not all(isinstance(value, dict) for value in (proof, pending, state)):
        raise ValueError("Intismeran delivery proof/checkpoint must be JSON objects")
    ids = proof.get("message_ids")
    if (proof.get("status") != "confirmed" or proof.get("recipient_verified") is not True
            or not isinstance(ids, list) or not ids
            or any(type(mid) is not int or mid <= 0 for mid in ids)
            or len(ids) != len(set(ids))):
        raise ValueError("Intismeran Telegram message_id/recipient acknowledgment invalid")
    pending_ids = pending.get("telegram_message_ids")
    if (pending.get("initialized") is not True or pending.get("recipient_verified") is not True
            or not isinstance(pending_ids, list) or any(type(mid) is not int for mid in pending_ids)
            or pending_ids != ids or pending.get("intismeran_delivery_pending")):
        raise ValueError("Intismeran delivered checkpoint does not match acknowledgment")
    report_hash = hashlib.sha256(report_text.encode("utf-8")).hexdigest()
    message_hash = proof.get("message_sha256")
    if (not report_text or proof.get("report_sha256") != report_hash
            or pending.get("report_sha256") != report_hash
            or not isinstance(message_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", message_hash)
            or pending.get("message_sha256") != message_hash
            or pending.get("last_successful_message_sha256") != message_hash):
        raise ValueError("Intismeran report/message digest does not match acknowledgment")
    reservation = state.get("intismeran_delivery_pending")
    reservation_ids = reservation.get("acknowledged_ids") if isinstance(reservation, dict) else None
    if (state.get("initialized") is not True or not isinstance(reservation, dict)
            or reservation.get("report_digest") != message_hash
            or not isinstance(reservation_ids, list) or any(type(mid) is not int for mid in reservation_ids)
            or reservation_ids != ids or type(reservation.get("chunk_count")) is not int
            or reservation["chunk_count"] != len(ids)):
        raise ValueError("Intismeran POST reservation does not match acknowledgment")
    expected_events = [clinical_guard.EVENT_005] if report_text.startswith(clinical_guard.REPORT_HEADER) else []
    if proof.get("verified_event_keys") != expected_events or pending.get("verified_event_keys") != expected_events:
        raise ValueError("Intismeran event identity does not match the current report")
    if expected_events:
        events = pending.get("verified_clinical_events")
        event = events.get(clinical_guard.EVENT_005) if isinstance(events, dict) else None
        if (pending.get("verified_report_sha256") != report_hash or not isinstance(event, dict)
                or event.get("trial") != clinical_guard.TRIAL_IDS["005"]
                or event.get("publication") != clinical_guard.RECOVERY_DAY.isoformat()
                or event.get("event") != "interim_dfs_threshold"):
            raise ValueError("Intismeran verified clinical event/checkpoint mismatch")
    return proof


def decrypt_chat_id(token: str) -> str:
    if not ROUTE_FILE.exists():
        return ""
    env = os.environ.copy()
    env["BIO_TELEGRAM_BOT_TOKEN"] = token
    proc = subprocess.run(
        [
            "openssl", "enc", "-d", "-aes-256-cbc", "-a", "-A", "-pbkdf2",
            "-pass", "env:BIO_TELEGRAM_BOT_TOKEN",
            "-in", str(ROUTE_FILE),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=30,
        env=env,
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def verify_route() -> tuple[str, str, str]:
    token = (os.getenv("BIO_TELEGRAM_BOT_TOKEN") or "").strip()
    expected = (os.getenv("EXPECTED_TELEGRAM_BOT_USERNAME") or "").strip().lstrip("@")
    chat_id = (os.getenv("BIO_TELEGRAM_CHAT_ID") or "").strip()
    source = "secret"
    if not token or not expected:
        raise RuntimeError("BIO Telegram token or expected username missing")
    if not chat_id:
        chat_id = decrypt_chat_id(token)
        source = "encrypted-route"
    if not chat_id:
        raise RuntimeError("BIO Telegram chat route missing")

    with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=25) as response:
        identity = json.loads(response.read().decode("utf-8"))
    actual = str((identity.get("result") or {}).get("username") or "")
    if not identity.get("ok") or actual.lower() != expected.lower():
        raise RuntimeError(f"Wrong Telegram bot: expected @{expected}, got @{actual or 'unknown'}")

    os.environ["BIO_TELEGRAM_CHAT_ID"] = chat_id
    return token, chat_id, source


def send_text(token: str, chat_id: str, text: str) -> int:
    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(f"Telegram rejected status message: {result}")
    return int((result.get("result") or {}).get("message_id") or 0)




def unresolved_wac_delivery() -> dict:
    """Do not resend an event after a Telegram POST lost its response."""
    marker_path = DATA / "qlex_wac_delivery_uncertain.json"
    if not marker_path.exists():
        return {}
    try:
        marker = json.loads(marker_path.read_text(encoding="utf-8"))
        if marker.get("status") != "unconfirmed" or int(marker.get("post_id") or 0) <= 0:
            raise ValueError("invalid uncertain WAC marker")
        baseline = json.loads((DATA / "qlex_wac_ir_watch_state.json").read_text(encoding="utf-8"))
        if int(baseline.get("last_post_id") or 0) >= int(marker["post_id"]):
            marker_path.unlink()
            return {}
        return marker
    except (ValueError, OSError, TypeError, KeyError) as exc:
        raise RuntimeError("WAC Telegram uncertain-delivery record requires reconciliation") from exc


def error_component(error: str) -> str:
    """Derive the failure label from the actual error, not a stale last step."""
    raw = str(error)
    prefixes = (
        ("QLEX WAC", "월간 WAC"),
        ("QLEX collector", "QLEX 전환율"),
        ("QLEX sender", "QLEX Telegram"),
        ("Intismeran", "Intismeran"),
        ("Jemperli", "Jemperli"),
        ("Enhertu", "Enhertu"),
        ("Halozyme", "Halozyme 특허분쟁"),
    )
    for prefix, label in prefixes:
        if raw.startswith(prefix):
            return label
    return "바이오 통합 감시"


def error_family(error: str) -> str:
    """Stable per-component error category for cross-run deduplication."""
    raw = str(error)
    lane = error_component(raw)
    if "한국어 송출 검증 실패" in raw or "고유명 보존" in raw:
        cause = "language_validation"
    elif "source" in raw.lower() or "검색 원천" in raw or "수집" in raw:
        cause = "source_access"
    elif any(term in raw for term in ("URLError", "Connection", "urlopen", "Timeout", "timed out", "reset by peer")):
        cause = "network_transport"
    elif "message_id" in raw or "delivery_unconfirmed" in raw:
        cause = "acknowledgment_unconfirmed"
    else:
        cause = "other"
    return f"{lane}|{cause}"


def previous_heartbeat() -> dict:
    try:
        return json.loads(HEARTBEAT.read_text(encoding="utf-8")) if HEARTBEAT.exists() else {}
    except Exception:
        return {}



def intismeran_scan_health(path, started):
    """Use only the current run's dated scan evidence, never an old receipt."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        stamp = dt.datetime.fromisoformat(state["last_registry_attempt_kst"])
        if stamp.tzinfo is None or stamp < started.replace(microsecond=0):
            return {"status": "unverified", "observation_written": False}
        health = state["last_attempt_health"]
        retry = health["candidate_retry"]
        ok, failed, deferred = health["news_succeeded"], health["news_failed"], retry["deferred"]
        if any(type(n) is not int or n < 0 for n in (ok, failed, deferred)) or not isinstance(health["trial_failed"], list):
            raise ValueError("invalid source health")
        registry_ok = not health["trial_failed"] and state.get("last_registry_check_kst") == state["last_registry_attempt_kst"]
        issuer_ok = health.get("issuer_list_verified") is True
        partial = (ok == 0 or failed > 0 or deferred > 0 or not registry_ok or not issuer_ok
                   or health.get("regulatory_priority") in ("source_incomplete", "partial")
                   or str(health.get("context_005", "")).startswith("source_or_format_incomplete")
                   or health.get("bladder_005") in ("source_or_event_verification_incomplete", "official_trial_verification_failed"))
        return {"status": "partial" if partial else "complete",
                "observation_written": True, "registry_verified": registry_ok, "issuer_verified": issuer_ok,
                "news_succeeded": ok, "news_failed": failed, "deferred": deferred,
                "checked_at_kst": state["last_registry_attempt_kst"]}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {"status": "unverified", "observation_written": False}


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    DATA.mkdir(parents=True, exist_ok=True)
    now_dt = dt.datetime.now(KST)
    now = now_dt.isoformat(timespec="seconds")
    prev = previous_heartbeat()

    hb: dict = {
        "status": "started",
        "checked_at_kst": now,
        "route_source": "",
        "telegram_route_ok": False,
        "qlex_collector_rc": None,
        "qlex_wac_collector_rc": None,
        "intismeran_collector_rc": None,
        "jemperli_collector_rc": None,
        "enhertu_collector_rc": None,
        "halozyme_collector_rc": None,
        "qlex_alert_present": False,
        "qlex_wac_alert_present": False,
        "intismeran_alert_present": False,
        "jemperli_alert_present": False,
        "enhertu_alert_present": False,
        "qlex_send_outcome": "skipped",
        "qlex_wac_send_outcome": "skipped",
        "intismeran_send_outcome": "skipped",
        "jemperli_send_outcome": "skipped",
        "enhertu_send_outcome": "skipped",
        "halozyme_run_outcome": "skipped",
        "qlex_state_persisted": False,
        "qlex_wac_state_persisted": False,
        "intismeran_state_persisted": False,
        "jemperli_state_persisted": False,
        "enhertu_state_persisted": False,
        "halozyme_state_persisted": False,
        "halozyme_source_health": "not_checked",
        "cms_policy_status": "not_checked",
        "maplight_source_health": "not_checked",
        "halozyme_search_failed_tasks": None,
        "halozyme_search_task_count": None,
        "intismeran_retry_pending": False,
        "intismeran_source_coverage": {"status": "not_checked", "observation_written": False},
        "execution_status": "started",
        "last_health_notice_date": prev.get("last_health_notice_date", ""),
        "failure_notice_message_id": prev.get("failure_notice_message_id", 0),
        "last_qlex_telegram_message_ids": prev.get("last_qlex_telegram_message_ids", []),
        "last_intismeran_telegram_message_ids": prev.get("last_intismeran_telegram_message_ids", []),
        "last_intismeran_telegram_sent_at_kst": prev.get("last_intismeran_telegram_sent_at_kst", ""),
        "last_jemperli_telegram_message_ids": prev.get("last_jemperli_telegram_message_ids", []),
        "last_jemperli_telegram_sent_at_kst": prev.get("last_jemperli_telegram_sent_at_kst", ""),
        "last_qlex_telegram_sent_at_kst": prev.get("last_qlex_telegram_sent_at_kst", ""),
        "errors": [],
        "failed_component": "",
        "failed_components": [],
        "last_wac_telegram_message_ids": prev.get("last_wac_telegram_message_ids", []),
        "last_wac_telegram_sent_at_kst": prev.get("last_wac_telegram_sent_at_kst", ""),
        "failure_notice_signatures": list(prev.get("failure_notice_signatures") or []) if prev.get("status") in {"degraded", "failed"} else [],
    }

    token = ""
    chat_id = ""
    try:
        token, chat_id, route_source = verify_route()
        hb["route_source"] = route_source
        hb["telegram_route_ok"] = True

        for name in (
            "qlex_sc_conversion_alert.md",
            "qlex_wac_ir_alert.md",
            "qlex_wac_delivery_uncertain.json",
            "intismeran_qlex_alert.md",
            "intismeran_structured_send_confirmed.json",
            "intismeran_qlex_watch_state_pending.json",
            "jemperli_altb4_alert.md",
            "enhertu_altb4_alert.md",
        ):
            (OUT / name).unlink(missing_ok=True)

        qlex_rc, qlex_log = run([sys.executable, "scripts/qlex_sc_conversion_watch.py", "--mode", "check"])
        hb["qlex_collector_rc"] = qlex_rc
        if qlex_rc != 0:
            hb["errors"].append(f"QLEX collector rc={qlex_rc}: {qlex_log}")
        else:
            try:
                cms_pending = json.loads((OUT / "qlex_sc_conversion_watch_state_pending.json").read_text(encoding="utf-8"))
                hb["cms_policy_status"] = str(cms_pending.get("cms_policy_status") or "unverified")
            except Exception:
                hb["cms_policy_status"] = "pending_unavailable"
        try:
            maplight_last = json.loads((DATA / "optogenetics_translation_watch_state.json").read_text(encoding="utf-8"))
            hb["maplight_source_health"] = "last_verified" if maplight_last.get("maplight_health_ok") is True else "last_incomplete"
        except Exception:
            hb["maplight_source_health"] = "unavailable"

        wac_rc, wac_log = run([sys.executable, "scripts/qlex_wac_ir_watch.py"])
        hb["qlex_wac_collector_rc"] = wac_rc
        if wac_rc != 0:
            hb["errors"].append(f"QLEX WAC collector rc={wac_rc}: {wac_log}")

        int_rc, int_log = run([sys.executable, "scripts/intismeran_qlex_watch.py"])
        hb["intismeran_collector_rc"] = int_rc
        if int_rc != 0:
            hb["errors"].append(f"Intismeran collector rc={int_rc}: {int_log}")

        jemp_rc, jemp_log = run([sys.executable, "scripts/jemperli_altb4_watch.py"])
        hb["jemperli_collector_rc"] = jemp_rc
        if jemp_rc != 0:
            hb["errors"].append(f"Jemperli collector rc={jemp_rc}: {jemp_log}")

        enh_rc, enh_log = run([sys.executable, "scripts/enhertu_altb4_watch.py"])
        hb["enhertu_collector_rc"] = enh_rc
        if enh_rc != 0:
            hb["errors"].append(f"Enhertu collector rc={enh_rc}: {enh_log}")

        hb["failed_component"] = "Halozyme 특허분쟁 감시"
        halo_rc, halo_log = run([sys.executable, "scripts/halozyme_legal_watch_v4.py"])
        hb["halozyme_collector_rc"] = halo_rc
        hb["halozyme_run_outcome"] = "success" if halo_rc == 0 else "failure"
        try:
            halo_state = json.loads((DATA / "halozyme_ptab_watch_state.json").read_text(encoding="utf-8"))
            hb["halozyme_source_health"] = str(halo_state.get("source_health") or "unknown")
            hb["halozyme_search_failed_tasks"] = halo_state.get("search_failed_tasks")
            hb["halozyme_search_task_count"] = halo_state.get("search_task_count")
        except Exception:
            hb["halozyme_source_health"] = "unavailable"
        if halo_rc != 0:
            if hb["halozyme_source_health"] == "degraded":
                hb["errors"].append("Halozyme 검색 원천 가용성 저하: 정상 응답 부족; 상세 실패 수는 heartbeat와 Halozyme 상태 파일 확인")
            else:
                hb["errors"].append(f"Halozyme collector rc={halo_rc}: {halo_log[-1500:]}")
        hb["halozyme_state_persisted"] = halo_rc == 0 and (DATA / "halozyme_ptab_watch_state.json").exists()
        hb["failed_component"] = ""

        qlex_alert = OUT / "qlex_sc_conversion_alert.md"
        wac_alert = OUT / "qlex_wac_ir_alert.md"
        int_alert = OUT / "intismeran_qlex_alert.md"
        jemp_alert = OUT / "jemperli_altb4_alert.md"
        enh_alert = OUT / "enhertu_altb4_alert.md"
        hb["qlex_alert_present"] = qlex_alert.exists()
        hb["qlex_wac_alert_present"] = wac_alert.exists()
        hb["intismeran_alert_present"] = int_alert.exists()
        hb["jemperli_alert_present"] = jemp_alert.exists()
        hb["enhertu_alert_present"] = enh_alert.exists()

        qlex_handled = qlex_rc == 0
        if qlex_rc == 0 and qlex_alert.exists():
            rc, log = run([sys.executable, "scripts/qlex_telegram_send.py", str(qlex_alert.relative_to(ROOT))])
            ids = confirmed_telegram_ids(log) if rc == 0 else []
            qlex_handled = rc == 0 and bool(ids)
            hb["qlex_send_outcome"] = "success" if qlex_handled else "failure"
            if qlex_handled:
                hb["last_qlex_telegram_message_ids"] = ids
                hb["last_qlex_telegram_sent_at_kst"] = dt.datetime.now(KST).isoformat(timespec="seconds")
            else:
                hb["failed_component"] = "QLEX Telegram 전송"
                reason = concise_delivery_error(log) if rc != 0 else "Telegram message_id 미확인"
                hb["errors"].append(f"QLEX sender rc={rc}: {reason}")

        qlex_pending = OUT / "qlex_sc_conversion_watch_state_pending.json"
        if qlex_handled and qlex_pending.exists():
            shutil.copy2(qlex_pending, DATA / "qlex_sc_conversion_watch_state.json")
            hb["qlex_state_persisted"] = True

        wac_handled = wac_rc == 0
        if wac_rc == 0 and wac_alert.exists():
            uncertain = unresolved_wac_delivery()
            if uncertain:
                wac_handled = False
                hb["qlex_wac_send_outcome"] = "unconfirmed"
                hb["failed_component"] = "월간 WAC Telegram 전송"
                hb["errors"].append(
                    f"QLEX WAC sender delivery_unconfirmed: 기존 게시물 {uncertain['post_id']}의 "
                    "Telegram POST 응답 미확인; 자동 재발송 중단, 수신 내역 대조 필요"
                )
            else:
                rc, log = run([sys.executable, "scripts/qlex_telegram_send.py", str(wac_alert.relative_to(ROOT))])
                ids = confirmed_telegram_ids(log) if rc == 0 else []
                wac_handled = rc == 0 and bool(ids) and "chat_verified=true" in str(log)
                hb["qlex_wac_send_outcome"] = "success" if wac_handled else "failure"
                uncertain_out = OUT / "qlex_wac_delivery_uncertain.json"
                if uncertain_out.exists():
                    shutil.copy2(uncertain_out, DATA / "qlex_wac_delivery_uncertain.json")
                    hb["qlex_wac_send_outcome"] = "unconfirmed"
                if wac_handled:
                    hb["last_wac_telegram_message_ids"] = ids
                    hb["last_wac_telegram_sent_at_kst"] = dt.datetime.now(KST).isoformat(timespec="seconds")
                else:
                    hb["failed_component"] = "월간 WAC Telegram 전송"
                    reason = concise_delivery_error(log) if rc != 0 else "Telegram message_id/chat.id 미확인"
                    hb["errors"].append(f"QLEX WAC sender rc={rc}: {reason}")

        wac_pending = OUT / "qlex_wac_ir_watch_state_pending.json"
        if wac_handled and wac_pending.exists():
            shutil.copy2(wac_pending, DATA / "qlex_wac_ir_watch_state.json")
            hb["qlex_wac_state_persisted"] = True

        int_handled = int_rc == 0
        int_pending = OUT / "intismeran_qlex_watch_state_pending.json"
        if int_rc == 0 and int_alert.exists():
            rc, log = run([sys.executable, "scripts/intismeran_structured_telegram_send.py", str(int_alert.relative_to(ROOT))])
            confirmed = OUT / "intismeran_structured_send_confirmed.json"
            int_handled = False
            reason = concise_delivery_error(log)
            if rc == 0:
                try:
                    proof = verified_intismeran_receipt(
                        int_alert, int_pending, confirmed, DATA / "intismeran_qlex_watch_state.json"
                    )
                    int_handled = True
                    hb["last_intismeran_telegram_message_ids"] = proof["message_ids"]
                    hb["last_intismeran_telegram_sent_at_kst"] = proof.get("confirmed_at_kst", "")
                except ValueError as exc:
                    reason = str(exc)
            hb["intismeran_send_outcome"] = "success" if int_handled else "failure"
            if not int_handled:
                hb["intismeran_retry_pending"] = True
                hb["failed_component"] = "Intismeran Telegram 전송"
                hb["errors"].append(f"Intismeran sender rc={rc}: {reason}")

        if int_handled and int_pending.exists():
            shutil.copy2(int_pending, DATA / "intismeran_qlex_watch_state.json")
            hb["intismeran_state_persisted"] = True

        # The delivered or observation-only checkpoint is fresh only if its
        # own scan timestamp proves it. A successful POST cannot clear a
        # partially verified source inventory.
        coverage = intismeran_scan_health(DATA / "intismeran_qlex_watch_state.json", now_dt)
        hb["intismeran_source_coverage"] = coverage
        int_observation_only = (int_rc == 2 and not int_alert.exists()
                                and coverage["observation_written"] is True
                                and coverage["status"] == "partial")
        if int_rc == 0 and int_handled and coverage["status"] != "complete":
            hb["errors"].append("Intismeran source coverage incomplete: "
                                + json.dumps(coverage, ensure_ascii=False))

        jemp_handled = jemp_rc == 0
        if jemp_rc == 0 and jemp_alert.exists():
            rc, log = run([sys.executable, "scripts/qlex_telegram_send.py", str(jemp_alert.relative_to(ROOT))])
            ids = confirmed_telegram_ids(log) if rc == 0 else []
            jemp_handled = rc == 0 and bool(ids)
            hb["jemperli_send_outcome"] = "success" if jemp_handled else "failure"
            if jemp_handled:
                hb["last_jemperli_telegram_message_ids"] = ids
                hb["last_jemperli_telegram_sent_at_kst"] = dt.datetime.now(KST).isoformat(timespec="seconds")
            if not jemp_handled:
                hb["failed_component"] = "Jemperli Telegram 전송"
                reason = concise_delivery_error(log) if rc != 0 else "Telegram message_id 미확인"
                hb["errors"].append(f"Jemperli sender rc={rc}: {reason}")

        jemp_pending = OUT / "jemperli_altb4_watch_state_pending.json"
        if jemp_handled and jemp_pending.exists():
            shutil.copy2(jemp_pending, DATA / "jemperli_altb4_watch_state.json")
            hb["jemperli_state_persisted"] = True

        enh_handled = enh_rc == 0
        if enh_rc == 0 and enh_alert.exists():
            rc, log = run([sys.executable, "scripts/qlex_telegram_send.py", str(enh_alert.relative_to(ROOT))])
            ids = confirmed_telegram_ids(log) if rc == 0 else []
            enh_handled = rc == 0 and bool(ids)
            hb["enhertu_send_outcome"] = "success" if enh_handled else "failure"
            if not enh_handled:
                hb["failed_component"] = "Enhertu Telegram 전송"
                reason = concise_delivery_error(log) if rc != 0 else "Telegram message_id 미확인"
                hb["errors"].append(f"Enhertu sender rc={rc}: {reason}")

        enh_pending = OUT / "enhertu_altb4_watch_state_pending.json"
        if enh_handled and enh_pending.exists():
            shutil.copy2(enh_pending, DATA / "enhertu_altb4_watch_state.json")
            hb["enhertu_state_persisted"] = True

        execution_ok = (
            hb["telegram_route_ok"]
            and qlex_rc == 0
            and wac_rc == 0
            and (int_rc == 0 or int_observation_only)
            and jemp_rc == 0
            and enh_rc == 0
            and halo_rc == 0
            and hb["qlex_state_persisted"]
            and hb["qlex_wac_state_persisted"]
            and (hb["intismeran_state_persisted"] or int_observation_only)
            and hb["jemperli_state_persisted"]
            and hb["enhertu_state_persisted"]
            and hb["halozyme_state_persisted"]
            and hb["qlex_send_outcome"] != "failure"
            and hb["qlex_wac_send_outcome"] != "failure"
            and hb["intismeran_send_outcome"] != "failure"
            and hb["jemperli_send_outcome"] != "failure"
            and hb["enhertu_send_outcome"] != "failure"
            and hb["halozyme_run_outcome"] != "failure"
        )
        hb["execution_status"] = "ok" if execution_ok else "failed"
        operational = execution_ok and coverage["status"] == "complete"
        hb["status"] = "ok" if operational else "degraded"

        today = now_dt.date().isoformat()
        previous_status = str(prev.get("status") or "")
        previous_errors = [str(x) for x in (prev.get("errors") or [])]
        current_errors = [str(x) for x in (hb.get("errors") or [])]
        current_families = sorted({error_family(err) for err in current_errors})
        current_signature = " | ".join(current_families)[:1000]
        hb["error_signature"] = current_signature

        if not operational:
            root = current_errors[0] if current_errors else "세부 오류 확인 필요"
            hb["failed_component"] = error_component(root)
            hb["failed_components"] = sorted({error_component(err) for err in current_errors})
            previously_notified = set(prev.get("failure_notice_signatures") or [])
            if previous_status == "ok":
                previously_notified = set()
            new_families = [family for family in current_families if family not in previously_notified]
            if token and chat_id and new_families:
                failure_dt = dt.datetime.now(KST)
                other = " · ".join(hb["failed_components"][1:])
                extra = f"\n- 추가 영향 구간: {other}" if other else ""
                mid = send_text(
                    token,
                    chat_id,
                    "[바이오 감시] 실행 오류\n\n"
                    f"- 실제 오류 시각: {failure_dt.strftime('%Y-%m-%d %H:%M KST')}\n"
                    f"- 실패 구간: {hb.get('failed_component')}\n"
                    f"- 확인 원인: {root[:500]}"
                    + extra + "\n"
                    "- 동일 원인이 반복되면 중복 오류 알림은 보내지 않고 계속 재확인합니다. (오류 유형별 관리)",
                )
                hb["failure_notice_message_id"] = mid
                previously_notified.update(current_families)
            hb["failure_notice_signatures"] = sorted(previously_notified)[-40:]
        elif previous_status in {"failed", "degraded"}:
            hb["failure_notice_signatures"] = []
            detail = previous_errors[0] if previous_errors else "직전 실행 오류"
            hb["recovery_notice_message_id"] = send_text(
                token,
                chat_id,
                "[바이오 감시] 오류 복구 확인\n\n"
                f"- 복구 확인: {now_dt.strftime('%Y-%m-%d %H:%M KST')}\n"
                f"- 직전 원인: {detail[:500]}\n"
                "- 현재: 기존 6개 바이오 실행·전송 경로 정상(별도 정책·MapLight 원천은 개별 확인)\n"
                f"- CMS 정책 원천 확인: {hb['cms_policy_status']}\n"
                f"- MapLight 이전 원천 상태: {hb['maplight_source_health']}\n"
                f"- Telegram 경로: {route_source}",
            )
        elif hb.get("last_health_notice_date") != today and now_dt.hour >= 9:
            message_id = send_text(
                token,
                chat_id,
                "[바이오 감시] 감시 범위별 작동 확인\n\n"
                f"- 마지막 확인: {now_dt.strftime('%Y-%m-%d %H:%M KST')}\n"
                "- 기존 QLEX 전환율·월간 WAC·Intismeran·Jemperli·Enhertu·Halozyme: 실행 정상\n"
                f"- CMS 약가협상 정책 확인: {hb['cms_policy_status']}\n"
                f"- MapLight 직전 확인 결과: {hb['maplight_source_health']}\n"
                f"- Telegram 경로: {route_source}\n"
                "- 실행 성공과 모든 공식 원천자료 정상 확인은 서로 다릅니다.",
            )
            hb["last_health_notice_date"] = today
            hb["health_notice_message_id"] = message_id

    except Exception as exc:
        hb["status"] = "failed"
        hb["execution_status"] = "failed"
        failure_dt = dt.datetime.now(KST)
        detail = f"{type(exc).__name__}: {exc}"
        if not hb.get("failed_component") and "halozyme_legal_watch_v4.py" in detail:
            hb["failed_component"] = "Halozyme 특허분쟁 감시"
        hb["failed_at_kst"] = failure_dt.isoformat(timespec="seconds")
        hb["errors"].append(detail)
        hb["error_signature"] = f"{type(exc).__name__}: {str(exc)[:250]}"
        previous_signature = str(prev.get("error_signature") or "")
        should_notify_failure = str(prev.get("status") or "") == "ok" or hb["error_signature"] != previous_signature
        if token and chat_id and should_notify_failure:
            try:
                hb["failure_notice_message_id"] = send_text(
                    token,
                    chat_id,
                    "[바이오 감시] 실행 오류\n\n"
                    f"- 실제 오류 시각: {failure_dt.strftime('%Y-%m-%d %H:%M KST')}\n"
                    f"- 실패 구간: {hb.get('failed_component') or '바이오 통합 감시'}\n"
                    f"- 확인 원인: {detail[:500]}\n"
                    "- 다음 실행에서 자동 재확인합니다.",
                )
            except Exception:
                pass
    finally:
        HEARTBEAT.write_text(json.dumps(hb, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(hb, ensure_ascii=False))

    return 0 if hb.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())

