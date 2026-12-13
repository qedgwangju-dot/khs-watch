#!/usr/bin/env python3
"""Existing PJM/DOE emergency alert: independent fetch, durable per-event delivery.
Public repository state never contains Telegram credentials, raw chat IDs or raw message IDs.
An inflight intent is saved before sending; an ambiguous attempt is never blindly resent.
"""
from __future__ import annotations

import argparse
import base64
import copy
import datetime as dt
import hashlib
import hmac
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import requests

import us_grid_emergency_official as grid

UTC = dt.timezone.utc
PATH = "data/us_grid_emergency_delivery_state.json"
LEGACY = "data/pjm_data_center_policy_state.json"
MAX_SEND = 4
HOLD = {"inflight", "ambiguous", "rejected", "expired"}


def now_utc():
    return dt.datetime.now(UTC)


def stamp(now):
    return now.astimezone(UTC).isoformat(timespec="seconds")


def when(value):
    return dt.datetime.fromisoformat(value) if value else None


def packed(state):
    return (json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def validate(state):
    if (state.get("schema") != 1 or not state.get("cutover_utc")
            or not isinstance(state.get("legacy_seen_ids"), list)
            or not isinstance(state.get("records"), dict)):
        raise RuntimeError("grid delivery state invalid; never initialize a blank replacement")
    if len(state["legacy_seen_ids"]) != len(set(state["legacy_seen_ids"])):
        raise RuntimeError("duplicate legacy keys")
    for key, record in state["records"].items():
        if not key.startswith(("doe:", "pjm:")) or record.get("status") not in (
            "pending", "inflight", "ambiguous", "confirmed", "retryable", "rejected", "expired"
        ):
            raise RuntimeError("invalid event record")
        if record["status"] == "confirmed" and not (
            record.get("destination_verified") is True
            and record.get("message_id_verified") is True
            and record.get("receipt_fingerprint")
        ):
            raise RuntimeError("confirmed event without validated receipt")
    return state


class Store:
    """Read/compare/write exact file contents on main; other files are untouched."""
    def __init__(self):
        self.token = os.environ["GITHUB_TOKEN"]
        self.repo = os.environ["GITHUB_REPOSITORY"]
        self.url = f"https://api.github.com/repos/{self.repo}/contents/{PATH}"
        self.headers = {"Authorization": "Bearer " + self.token,
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28"}
        self.sha = None
        self.data = None

    def read(self):
        try:
            response = requests.get(self.url, headers=self.headers, params={"ref": "main"}, timeout=20)
            response.raise_for_status()
            obj = response.json()
            return obj["sha"], base64.b64decode(obj["content"])
        except Exception:
            raise RuntimeError("grid ledger read failed; sending disabled") from None

    def load(self):
        self.sha, self.data = self.read()
        return validate(json.loads(self.data))

    def save(self, state):
        desired = packed(validate(state))
        if desired == self.data:
            return
        for attempt in range(3):
            sha, existing = self.read()
            if existing == desired:
                self.sha, self.data = sha, existing
                return
            if sha != self.sha or existing != self.data:
                raise RuntimeError("grid ledger changed concurrently; no stale overwrite or send")
            payload = {"message": "Checkpoint US grid emergency delivery [skip ci]",
                       "content": base64.b64encode(desired).decode("ascii"),
                       "sha": sha, "branch": "main"}
            try:
                requests.put(self.url, headers=self.headers, json=payload, timeout=25)
            except requests.RequestException:
                pass  # Only a read-back can establish whether the write committed.
            time.sleep(attempt + 1)
            actual_sha, actual = self.read()
            if actual == desired:
                self.sha, self.data = actual_sha, actual
                return
            if actual_sha != self.sha or actual != self.data:
                raise RuntimeError("grid ledger changed after write; hold delivery")
        raise RuntimeError("grid ledger write not verified; hold delivery")


def collect(now):
    events, errors = [], []
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [(name, pool.submit(fn, now)) for name, fn in
                (("PJM", grid.collect_pjm), ("DOE", grid.collect_doe))]
        for name, future in jobs:
            try:
                rows, issues = future.result()
                events.extend(rows)
                errors.extend(issues)
            except Exception as exc:
                errors.append(f"{name}: {type(exc).__name__}")
    unique = {str(event["id"]): event for event in events}
    return list(unique.values()), errors


def expiry(event, now):
    if event["kind"] == "pjm":
        end = event.get("operational_end") or event.get("effective_end")
        start = event.get("effective_start")
        limits = [value for value in (
            end + dt.timedelta(minutes=30) if end else None,
            start + dt.timedelta(hours=36) if start else None
        ) if value is not None]
        return min(limits) if limits else now + dt.timedelta(hours=2)
    end = event.get("effective_end_date")
    issue = event.get("issue_date")
    # A newly issued short order may be reported as an issuance, never as live dispatch.
    fresh_limit = dt.datetime.combine(issue + dt.timedelta(days=3), dt.time.min, tzinfo=grid.KST)
    active_limit = dt.datetime.combine(end + dt.timedelta(days=1), dt.time.min, tzinfo=grid.EPT) if end else fresh_limit
    return max(fresh_limit, active_limit)


def candidates(state, events, now):
    new, prior = [], []
    legacy = set(state["legacy_seen_ids"])
    cutoff = when(state["cutover_utc"]).astimezone(grid.EPT).date()
    for event in events:
        key = str(event["id"])
        if key in legacy or key in state["records"]:
            continue
        regular = grid.event_is_alertable(event, now)
        if event["kind"] == "doe":
            issue, end = event.get("issue_date"), event.get("effective_end_date")
            active = bool(end and end >= now.astimezone(grid.EPT).date())
            identified = event.get("party") not in ("", None, "대상 기관 확인 필요")
            # Post-cutover active orders recover from prolonged missed schedules.
            # Pre-cutover historical unknowns are audited, not retransmitted.
            recovery = bool(issue and issue >= cutoff and issue <= now.astimezone(grid.KST).date()
                            and active and identified)
            if not regular and not recovery:
                if active and issue and issue < cutoff and identified:
                    prior.append(key)
                continue
        elif not regular:
            continue
        else:
            recovery = False
        text = grid.render_event(event, now)
        if recovery and not regular:
            text = "지연 확인 · 이전 실행 공백 중 발령된 유효 명령\n\n" + text
        if len(text) > 3800 or not text.strip():
            raise RuntimeError("grid report exceeds one-message safe limit")
        if expiry(event, now) <= now:
            continue
        new.append((key, {"status": "pending", "text": text,
                          "first_seen_utc": stamp(now), "expires_utc": stamp(expiry(event, now)),
                          "attempts": 0, "source": event["url"]}))
    return new, sorted(set(prior))


def bot_json(token, method, payload=None):
    # Never surface requests exceptions or URLs that include a bot token.
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=payload or {},
                          timeout=(8, 25), allow_redirects=False)
        data = r.json()
        return r.status_code, data
    except (requests.RequestException, ValueError):
        return 0, {}


def route(token, configured, expected):
    status, data = bot_json(token, "getMe")
    if status != 200 or data.get("ok") is not True:
        raise RuntimeError("grid bot authentication not verified")
    if str(data.get("result", {}).get("username", "")).lower() != expected.lower():
        raise RuntimeError("grid bot identity mismatch")
    if not (configured.lstrip("-").isdigit() or configured.startswith("@")):
        raise RuntimeError("grid chat target not verifiable")
    status, data = bot_json(token, "getChat", {"chat_id": configured})
    chat = data.get("result") or {}
    cid = chat.get("id")
    if status != 200 or data.get("ok") is not True or type(cid) is not int:
        raise RuntimeError("grid chat identity not verified")
    if configured.lstrip("-").isdigit():
        if str(cid) != configured:
            raise RuntimeError("grid numeric chat mismatch")
    elif str(chat.get("username", "")).lower() != configured[1:].lower():
        raise RuntimeError("grid username mismatch")
    print("grid_bot_identity_verified=true grid_chat_id_verified=true")
    return cid


def due(record, now):
    return (record["status"] in {"pending", "retryable"}
            and when(record["expires_utc"]) > now
            and (not record.get("retry_at") or when(record["retry_at"]) <= now))


def classify_response(status, data, cid, token, key, now):
    result = data.get("result") or {}
    mid = result.get("message_id")
    returned_chat = (result.get("chat") or {}).get("id")
    if (status == 200 and data.get("ok") is True and type(mid) is int and mid > 0
            and type(returned_chat) is int and returned_chat == cid):
        # HMAC permits stable evidence without publishing chat/message identifiers.
        fingerprint = hmac.new(token.encode(), f"{key}:{cid}:{mid}".encode(), hashlib.sha256).hexdigest()
        return {"status": "confirmed", "confirmed_utc": stamp(now),
                "receipt_fingerprint": fingerprint, "destination_verified": True,
                "message_id_verified": True}
    if status == 429 and data.get("ok") is False and data.get("error_code") == 429:
        seconds = data.get("parameters", {}).get("retry_after", 60)
        delay = max(60, min(3600, seconds)) if type(seconds) is int else 60
        return {"status": "retryable", "retry_at": stamp(now + dt.timedelta(seconds=delay)),
                "failure": "telegram_rate_limit_explicit"}
    if status in (400, 401, 403, 404) and data.get("ok") is False and data.get("error_code") == status:
        return {"status": "rejected", "failure": f"telegram_explicit_{status}"}
    # Timeout, non-JSON, server error, missing/mismatched receipt: might have sent.
    return {"status": "ambiguous", "failure": "delivery_not_verifiable"}


def deliver(store, state, token, cid, now):
    count = 0
    for key, record in sorted(state["records"].items(), key=lambda pair: pair[1]["first_seen_utc"]):
        if count >= MAX_SEND:
            break
        if not due(record, now):
            continue
        record.update(status="inflight", attempted_utc=stamp(now), attempts=record["attempts"] + 1)
        store.save(state)  # Must durably reserve BEFORE a Telegram request.
        status, data = bot_json(token, "sendMessage", {"chat_id": cid, "text": record["text"],
                                  "parse_mode": "HTML", "disable_web_page_preview": True})
        result = classify_response(status, data, cid, token, key, now_utc())
        record.update(result)
        if result["status"] == "confirmed":
            record.pop("text", None)
            record.pop("failure", None)
            record.pop("retry_at", None)
        store.save(state)  # If this fails, the persisted inflight record is held.
        print(f"grid_event={key} delivery={result['status']} "
              f"chat_verified={result.get('destination_verified', False)} "
              f"message_id_verified={result.get('message_id_verified', False)}")
        count += 1
    return count


def main(audit=False, fallback=False):
    now = now_utc()
    store = Store()
    state = store.load()
    if fallback and not audit and state.get("last_scan"):
        last = state["last_scan"]
        if (now - when(last["at_utc"]) < dt.timedelta(minutes=15)
                and last.get("status") == "complete"
                and not any(due(r, now) for r in state["records"].values())):
            print("grid_fallback_recent_complete_scan=true; no send")
            return
    events, errors = collect(now)
    new, prior = candidates(state, events, now)
    print(f"grid_live_sources events={len(events)} new={len(new)} errors={len(errors)} "
          f"prior_active_unverified={','.join(prior) or 'none'}")
    for error in errors:
        print("grid_source_error:", error)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    configured = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    expected = os.environ.get("EXPECTED_BOT_USERNAME", "").strip().lstrip("@")
    if audit:
        if token and configured and expected:
            route(token, configured, expected)
        else:
            raise RuntimeError("audit route credentials unavailable")
        print("grid_audit_readonly=true; no Telegram messages; no state writes")
        if errors:
            raise RuntimeError("grid audit source coverage incomplete")
        return
    for record in state["records"].values():
        if record["status"] == "inflight":
            record.update(status="ambiguous", failure="previous_attempt_without_durable_receipt")
        if record["status"] in {"pending", "retryable"} and when(record["expires_utc"]) <= now:
            record.update(status="expired", failure="window_ended_before_delivery")
            record.pop("text", None)
    for key, record in new:
        state["records"][key] = record
    state["prior_active_unverified"] = prior
    state["last_scan"] = {"at_utc": stamp(now), "status": "partial" if errors else "complete",
                          "event_count": len(events), "source_errors": errors}
    if not errors:
        state["last_complete_scan"] = stamp(now)
    store.save(state)
    waiting = any(due(r, now) for r in state["records"].values())
    if waiting:
        if not token or not configured or not expected:
            raise RuntimeError("grid route credentials missing; candidates retained pending")
        cid = route(token, configured, expected)
        deliver(store, state, token, cid, now)
    else:
        print("grid_no_send_due=true")
    held = [key for key, record in state["records"].items()
            if record["status"] in {"ambiguous", "rejected"}]
    if held:
        print("grid_delivery_unresolved:", ",".join(held))
    if errors or held:
        raise RuntimeError("grid source or delivery needs review; not a clean no-change run")


def self_test():
    from unittest.mock import patch
    grid.self_test()
    t = dt.datetime(2026, 12, 13, 5, tzinfo=UTC)
    s = {"schema": 1, "cutover_utc": stamp(t), "legacy_seen_ids": ["doe:202-26-54"], "records": {}}
    evt = {"kind":"doe","id":"doe:202-26-54","order_no":"202-26-54","party":"TransAlta",
           "issue_date":dt.date(2026,12,11),"effective_end_date":dt.date(2027,3,11),
           "effective_start_date":dt.date(2026,12,12),"url":"https://www.energy.gov/ceser/example","body":""}
    assert candidates(s, [evt], t) == ([], [])
    old = dict(evt, id="doe:202-26-53", order_no="202-26-53", issue_date=dt.date(2026,11,30), party="OUC")
    assert candidates(s, [old], t) == ([], ["doe:202-26-53"])
    new = dict(evt, id="doe:202-26-55", order_no="202-26-55", issue_date=t.date(), party="SPP")
    fresh, prior = candidates(s, [new], t)
    assert len(fresh) == 1 and not prior
    recovered = candidates(s, [new], t + dt.timedelta(days=4))[0]
    assert recovered and "지연 확인" in recovered[0][1]["text"]
    s["records"].update(fresh)
    store = Mock()
    snapshots = []
    store.save.side_effect = lambda obj: snapshots.append(copy.deepcopy(obj))
    with patch(__name__ + ".bot_json", return_value=(200, {"ok":True,"result":{"chat":{"id":123},"message_id":7}})):
        assert deliver(store, s, "test-token", 123, t) == 1
    assert snapshots[0]["records"][new["id"]]["status"] == "inflight"
    confirmed = s["records"][new["id"]]
    assert confirmed["status"] == "confirmed" and confirmed["message_id_verified"] and "text" not in confirmed
    assert "message_id" not in confirmed and "chat_id" not in confirmed
    assert candidates(s,[new],t) == ([],[])
    for status, data in [(0,{}),(500,{}),(200,{"ok":True,"result":{"chat":{"id":999},"message_id":7}})]:
        assert classify_response(status,data,123,"test-token","doe:1",t)["status"] == "ambiguous"
    assert classify_response(429,{"ok":False,"error_code":429},123,"t","k",t)["status"] == "retryable"
    assert classify_response(403,{"ok":False,"error_code":403},123,"t","k",t)["status"] == "rejected"
    for status in HOLD:
        assert not due(dict(fresh[0][1], status=status),t)
    with patch(__name__ + ".bot_json", side_effect=[
        (200,{"ok":True,"result":{"username":"expected"}}),
        (200,{"ok":True,"result":{"id":123,"username":"target"}})]):
        assert route("test-token","@target","expected") == 123
    # An unverified pre-send checkpoint must prevent the send API call.
    pending = copy.deepcopy(fresh[0][1])
    pending["status"] = "pending"
    s["records"][new["id"]] = pending
    broken = Mock()
    broken.save.side_effect = RuntimeError("state unavailable")
    with patch(__name__ + ".bot_json") as api:
        try:
            deliver(broken,s,"test-token",123,t)
        except RuntimeError:
            pass
        else:
            raise AssertionError("failed reservation must abort")
        api.assert_not_called()
    print("us_grid_emergency_delivery_regression=passed no_telegram=true")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--fallback", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
    else:
        main(audit=args.audit, fallback=args.fallback)
