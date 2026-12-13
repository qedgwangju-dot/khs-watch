#!/usr/bin/env python3
"""Durable, watcher-local Telegram outbox. Never blindly retry an ambiguous send."""
import datetime as dt
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

try:
    from . import rebellions_partner_currency as currency
except ImportError:
    import rebellions_partner_currency as currency

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE = ROOT / "data/rebellions_partner_watch_state.json"
OUT = ROOT / "out"
PENDING = OUT / "rebellions_partner_watch_pending_state.json"
RECEIPTS = OUT / "rebellions_partner_watch_telegram_confirmed.json"
KST = ZoneInfo("Asia/Seoul")

def now():
    return dt.datetime.now(KST)

def state_digest(state):
    return hashlib.sha256(json.dumps(state, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()

def load():
    if not STATE.exists():
        return {"seen": {}, "initialized": False}
    state = json.loads(STATE.read_text(encoding="utf-8"))
    if not isinstance(state, dict) or not isinstance(state.get("seen"), dict):
        raise RuntimeError("Invalid state; do not reset history")
    return state

def git(*args, check=True):
    return subprocess.run(["git", *args], cwd=ROOT, check=check, timeout=60,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def persist(mutator):
    """Compare-and-retry against latest main. Only write this watcher's state path."""
    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    for attempt in range(5):
        git("fetch", "--no-tags", "--depth=1", "origin", "+refs/heads/main:refs/remotes/origin/main")
        git("reset", "--hard", "origin/main")
        state = load()
        before = state_digest(state)
        result = mutator(state)
        if state_digest(result) == before:
            return result
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        git("add", str(STATE.relative_to(ROOT)))
        git("commit", "-m", "Update Rebellions partner watch state [skip ci]")
        if git("push", "origin", "HEAD:main", check=False).returncode == 0:
            return result
        print(f"rebellions_state_push_conflict attempt={attempt + 1}")
        time.sleep(attempt + 1)
    raise RuntimeError("Rebellions state push not confirmed; do not send an unjournaled batch")

def prepare_state(remote, pending):
    new = dict(pending)
    expected = new.pop("_scan_base_hash")
    if remote.get("last_scan_transaction") == new.get("last_scan_transaction"):
        return remote
    if state_digest(remote) != expected:
        raise RuntimeError("Rebellions state changed during scan; refusing stale overwrite")
    return new

def batch_status(state, batch_id, status, **metadata):
    batch = state["delivery_batches"][batch_id]
    batch.update(status=status, **metadata)
    for key in batch["keys"]:
        entry = state["seen"][key]
        entry["delivery_status"] = status
        if status == "confirmed":
            entry.pop("pending_alert", None)
            entry["alerted"] = True
            entry["delivery_receipt"] = metadata["receipt"]
        else:
            entry.pop("alerted", None)
            entry["pending_alert"] = True
    return state

def recover_interrupted(state, owner):
    for bid, batch in (state.get("delivery_batches") or {}).items():
        if batch.get("status") == "attempting" and batch.get("attempt_owner") != owner:
            batch_status(state, bid, "uncertain", reason="interrupted_before_durable_ack")
    return state

def due(batch, stamp):
    if batch.get("status") != "queued":
        return False
    retry = batch.get("retry_not_before_kst")
    return not retry or dt.datetime.fromisoformat(retry) <= stamp

def claim(state, bid, owner):
    batch = state["delivery_batches"][bid]
    if batch.get("status") == "attempting" and batch.get("attempt_owner") == owner:
        # A git push acknowledgement may have been lost; no API request made yet.
        return state
    if not due(batch, now()):
        return state
    return batch_status(state, bid, "attempting", attempt_owner=owner,
                        attempted_at_kst=now().isoformat(timespec="seconds"),
                        retry_not_before_kst=None)

def api(method, token, fields=None):
    body = urllib.parse.urlencode(fields).encode() if fields is not None else None
    req = urllib.request.Request("https://api.telegram.org/bot" + token + "/" + method,
                                 data=body, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # Only an explicit Telegram rejection is safe to retry as unsent.
        try:
            result = json.loads(exc.read().decode("utf-8"))
        except Exception:
            raise RuntimeError("unverified_http_response") from None
        if isinstance(result, dict) and result.get("ok") is False and result.get("error_code") == exc.code:
            return result
        raise RuntimeError("unverified_http_response") from None
    except Exception:
        raise RuntimeError("unverified_transport_response") from None

def outcome(response, expected_chat):
    if not isinstance(response, dict):
        return "uncertain", {}
    if response.get("ok") is True:
        result = response.get("result")
        if not isinstance(result, dict):
            return "uncertain", {}
        mid = result.get("message_id")
        chat = (result.get("chat") or {}).get("id")
        if type(mid) is int and mid > 0 and str(chat) == str(expected_chat):
            return "confirmed", {"message_id": mid}
        return "uncertain", {}
    if response.get("ok") is False:
        code = response.get("error_code")
        if code == 429:
            retry = (response.get("parameters") or {}).get("retry_after")
            # Respect Telegram's explicit retry interval, never retry immediately.
            if type(retry) is not int or retry <= 0:
                retry = 300
            return "queued", {"error_code": code, "retry_after": retry}
        if type(code) is int and 400 <= code < 500:
            return "rejected", {"error_code": code}
    return "uncertain", {}

def send_once(batch, token, chat, expected_chat, request=api):
    try:
        response = request("sendMessage", token, {
            "chat_id": chat, "text": batch["body"], "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        })
        return outcome(response, expected_chat)
    except Exception:
        # Timeout, disconnect and malformed responses are ambiguous, not evidence of rejection.
        return "uncertain", {}

def record_receipt(bid, receipt):
    OUT.mkdir(exist_ok=True)
    receipts = json.loads(RECEIPTS.read_text()) if RECEIPTS.exists() else {"status": "confirmed", "receipts": []}
    receipts["receipts"].append({"batch_id": bid, **receipt})
    RECEIPTS.write_text(json.dumps(receipts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def deliver():
    owner = os.getenv("GITHUB_RUN_ID", "local") + ":" + os.getenv("GITHUB_RUN_ATTEMPT", "1")
    state = load()
    if any(b.get("status") == "attempting" and b.get("attempt_owner") != owner
           for b in (state.get("delivery_batches") or {}).values()):
        state = persist(lambda s: recover_interrupted(s, owner))
    pending = [bid for bid, batch in (state.get("delivery_batches") or {}).items() if due(batch, now())]
    unknown = sum(b.get("status") == "uncertain" for b in (state.get("delivery_batches") or {}).values())
    rejected = sum(b.get("status") == "rejected" for b in (state.get("delivery_batches") or {}).values())
    print(f"rebellions_delivery_queue={len(pending)} uncertain={unknown} rejected={rejected}")
    if not pending:
        return
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    expected = (os.getenv("EXPECTED_TELEGRAM_BOT_USERNAME") or "").strip().lstrip("@").lower()
    if not token or not chat or not expected:
        raise RuntimeError("Missing Telegram route; no batch attempted")
    me = api("getMe", token)
    target = api("getChat", token, {"chat_id": chat})
    actual = str((me.get("result") or {}).get("username") or "").lower()
    target_id = (target.get("result") or {}).get("id")
    if not me.get("ok") or actual != expected or not target.get("ok") or target_id is None:
        raise RuntimeError("Telegram route not verified; no batch attempted")
    if chat.lstrip("-").isdigit() and str(target_id) != chat:
        raise RuntimeError("Telegram chat mismatch; no batch attempted")
    for bid in pending:
        # Validate before claim: an FX-format error is a known unsent event,
        # not an ambiguous send. Existing confirmed/uncertain batches are immutable.
        batch = state["delivery_batches"][bid]
        try:
            currency.validate_alert(batch["body"])
        except RuntimeError:
            try:
                original_body = batch["body"]
                converted = currency.convert_visible(original_body)
                currency.validate_alert(converted)
                if len(converted) > 3900:
                    raise RuntimeError("Converted legacy batch exceeds Telegram limit")
                def repair(s):
                    target = s["delivery_batches"][bid]
                    if target.get("status") == "queued" and target["body"] == original_body:
                        target["body"] = converted
                        target["currency_reformatted_before_send"] = True
                    return s
                state = persist(repair)
                currency.validate_alert(state["delivery_batches"][bid]["body"])
            except (RuntimeError, ValueError, ArithmeticError):
                print(f"rebellions_fx_delivery_held=true batch_id={bid}")
                continue
        state = persist(lambda s: claim(s, bid, owner))
        batch = state["delivery_batches"][bid]
        if batch.get("status") != "attempting" or batch.get("attempt_owner") != owner:
            continue
        status, metadata = send_once(batch, token, chat, target_id)
        if status == "confirmed":
            receipt = {**metadata, "run_id": os.getenv("GITHUB_RUN_ID", ""),
                       "confirmed_at_kst": now().isoformat(timespec="seconds")}
            # Log and artifact provide reconciliation evidence even if final git persistence fails.
            print(f"telegram_delivery_confirmed=true batch_id={bid} message_ids=[{receipt['message_id']}]", flush=True)
            record_receipt(bid, receipt)
            persist(lambda s: batch_status(s, bid, "confirmed", receipt=receipt))
        elif status == "queued":
            retry_at = now() + dt.timedelta(seconds=metadata["retry_after"])
            persist(lambda s: batch_status(s, bid, "queued", error_code=429,
                         retry_not_before_kst=retry_at.isoformat(timespec="seconds")))
            raise RuntimeError("Telegram explicitly rejected with 429; queued for safe retry")
        elif status == "rejected":
            persist(lambda s: batch_status(s, bid, "rejected", **metadata))
            raise RuntimeError("Telegram explicitly rejected; held for review")
        else:
            persist(lambda s: batch_status(s, bid, "uncertain", reason="unverified_response"))
            raise RuntimeError("Telegram delivery uncertain; no automatic resend")

def main():
    if len(sys.argv) != 2:
        raise RuntimeError("prepare or deliver required")
    if sys.argv[1] == "prepare":
        pending = json.loads(PENDING.read_text(encoding="utf-8"))
        result = persist(lambda remote: prepare_state(remote, pending))
        print(f"rebellions_state_prepared=true seen={len(result.get('seen', {}))} batches={len(result.get('delivery_batches', {}))}")
    elif sys.argv[1] == "deliver":
        deliver()
    else:
        raise RuntimeError("Unknown action")

if __name__ == "__main__":
    main()
