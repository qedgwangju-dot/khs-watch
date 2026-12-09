#!/usr/bin/env python3
"""Epoch aggregate image-only delivery in the existing data-center monitor.

The remote attempt journal is deliberately independent of the shared bulk
state commit. A timeout/crash cannot erase an in-flight Telegram attempt.
No Telegram POST is retried automatically if its result is ambiguous.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import time
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path

import requests

STATE = Path("data/epoch_ai_dc_execution_state.json")
PENDING = Path("out/epoch_ai_dc_execution_pending_state.json")
STATUS = Path("out/epoch_ai_dc_execution_status.md")
JOURNAL = "data/epoch_ai_dc_execution_delivery.json"
SOURCE = "https://epoch.ai/data/ai-data-centers"
BOT = "khs88790088790000887900_bot"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def event_key(candidate):
    ref = candidate.get("alert_reference") or {}
    if not ref.get("site_capacity_snapshot_mw"):
        raise ValueError("missing Epoch comparison snapshot")
    stable = {k: ref[k] for k in (
        "site_count", "current_it_mw", "planned_it_mw_2030",
        "remaining_it_mw", "execution_ratio_pct", "site_capacity_snapshot_mw")}
    incident = candidate.get("coverage_incident") or {}
    if incident.get("corrected_at_kst"):
        stable["correction_id"] = incident.get("incident_id")
    return hashlib.sha256(json.dumps(stable, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False).encode()).hexdigest()


class Journal:
    def __init__(self):
        repo = os.environ["GITHUB_REPOSITORY"]
        token = os.environ["EPOCH_JOURNAL_TOKEN"]
        if not token or repo != "qedgwangju-dot/khs-watch":
            raise RuntimeError("Epoch journal repository or credential invalid")
        self.url = f"https://api.github.com/repos/{repo}/contents/{JOURNAL}"
        self.headers = {"Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28"}

    def read(self):
        r = requests.get(self.url, headers=self.headers, params={"ref":"main"}, timeout=15)
        if r.status_code == 404:
            return None, None
        r.raise_for_status()
        data = r.json()
        return json.loads(base64.b64decode(data["content"])), data["sha"]

    def write(self, value, expected_sha):
        body = {
            "message": f"Record Epoch image delivery {value['status']} [skip ci]",
            "branch": "main",
            "content": base64.b64encode((json.dumps(value, ensure_ascii=False, indent=2)+"\n").encode()).decode(),
        }
        if expected_sha:
            body["sha"] = expected_sha
        r = requests.put(self.url, headers=self.headers, json=body, timeout=20)
        if r.status_code not in (200, 201):
            # Never overwrite a changed journal; an uncertain PUT is reconciled by a later read.
            raise RuntimeError(f"Epoch journal write HTTP {r.status_code}")
        saved = r.json()["content"]["sha"]
        actual, actual_sha = self.read()
        if actual_sha != saved or actual != value:
            raise RuntimeError("Epoch journal read-back mismatch")
        return saved


def restore_confirmed(base, journal):
    """A confirmed journal is proof even when the shared bulk state push failed."""
    if not journal or journal.get("status") != "confirmed":
        return base
    accepted = journal.get("candidate") or {}
    receipt = accepted.get("image_delivery_receipt") or {}
    ref = accepted.get("alert_reference") or {}
    if (receipt.get("event_id") != journal.get("event_id")
            or not receipt.get("all_pages_accepted")
            or not receipt.get("message_ids")
            or not ref.get("as_of_kst")):
        raise RuntimeError("Invalid confirmed Epoch delivery journal")
    if ref["as_of_kst"] > (base.get("alert_reference") or {}).get("as_of_kst", ""):
        return copy.deepcopy(accepted)
    if ref["as_of_kst"] == (base.get("alert_reference") or {}).get("as_of_kst", ""):
        base = copy.deepcopy(base)
        base["image_delivery_receipt"] = copy.deepcopy(receipt)
    return base


def hold(base, reason):
    held = copy.deepcopy(base)
    held["last_check_status"] = "image_delivery_unconfirmed"
    held["image_delivery_error"] = reason
    # Retain the original coverage correction gate and alert reference.
    write_json(PENDING, held)
    with STATUS.open("a", encoding="utf-8") as f:
        f.write(f"\n- Epoch 이미지 송출 보류: {reason}\n")
    print(f"::warning::Epoch image delivery held: {reason}")
    return 0


def verify_response(data, count, chat_id):
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise ValueError("Telegram API success not proven")
    messages = data.get("result")
    if count == 1:
        messages = [messages]
    if not isinstance(messages, list) or len(messages) != count:
        raise ValueError("Telegram page count mismatch")
    ids = []
    for message in messages:
        if not isinstance(message, dict):
            raise ValueError("Telegram receipt invalid")
        mid = message.get("message_id")
        if (type(mid) is not int or mid <= 0
                or str((message.get("chat") or {}).get("id")) != str(chat_id)
                or not message.get("photo")):
            raise ValueError("Telegram photo/chat/message receipt mismatch")
        ids.append(mid)
    if len(set(ids)) != count:
        raise ValueError("Telegram duplicate receipt IDs")
    if count > 1:
        groups = {message.get("media_group_id") for message in messages}
        if len(groups) != 1 or not next(iter(groups)):
            raise ValueError("Telegram album group receipt mismatch")
    return ids


def telegram_upload(token, chat_id, pages, event_id, correction=False):
    # One HTTP request: a whole album, or a single photo. No sequential
    # batches and no automatic fallback to text after an uncertain response.
    caption = ("미국 AI 데이터센터 집계 누락 정정" if correction
               else "미국 AI 데이터센터 계획·가동 추정치 변화")
    caption += f" | {len(pages)}장 | 보고 ID {event_id[:12]}\n원문: {SOURCE}"
    data = {"chat_id": str(chat_id)}
    with ExitStack() as stack:
        files = {}
        if len(pages) == 1:
            method = "sendPhoto"
            data["caption"] = caption
            files["photo"] = (pages[0].name, stack.enter_context(pages[0].open("rb")), "image/png")
        elif 2 <= len(pages) <= 10:
            method = "sendMediaGroup"
            media = []
            for i, page in enumerate(pages):
                name = f"page{i}"
                files[name] = (page.name, stack.enter_context(page.open("rb")), "image/png")
                item = {"type":"photo", "media":f"attach://{name}"}
                if i == 0:
                    item["caption"] = caption
                media.append(item)
            data["media"] = json.dumps(media, ensure_ascii=False)
        else:
            raise ValueError("Epoch report exceeds 10-page album limit")
        try:
            response = requests.post(f"https://api.telegram.org/bot{token}/{method}",
                                     data=data, files=files, timeout=(10, 60),
                                     allow_redirects=False)
            body = response.json()
        except Exception:
            return "unknown", [], "Telegram response unavailable"
        if response.ok and isinstance(body, dict) and body.get("ok") is True:
            try:
                return "confirmed", verify_response(body, len(pages), chat_id), ""
            except ValueError:
                return "unknown", [], "Telegram success response incomplete"
        # Only a clear, documented rejection permits a future normal retry.
        if (response.status_code in (400, 401, 403, 404, 413, 429)
                and isinstance(body, dict) and body.get("ok") is False
                and body.get("error_code") == response.status_code):
            return "rejected", [], f"Telegram rejected HTTP {response.status_code}"
        return "unknown", [], f"Telegram ambiguous HTTP {response.status_code}"


def send_epoch(report_path, token, chat):
    """Called only by the Epoch file branch of the existing shared sender."""
    base = read_json(STATE)
    candidate = read_json(PENDING)
    try:
        journal = Journal()
        last, sha = journal.read()
        base = restore_confirmed(base, last)
        if last and last.get("status") in ("sending", "unknown"):
            return hold(base, "이전 이미지 전송 결과 미확인·중복 위험으로 자동 재전송 금지")
        if last and last.get("status") not in ("confirmed", "rejected"):
            return hold(base, "이미지 전송 기록 상태 미확인")
        eid = event_key(candidate)
        if last and last.get("status") == "confirmed" and last.get("event_id") == eid:
            write_json(PENDING, base)
            print("epoch_image_duplicate_suppressed=true")
            return 0
        # Resolve actual numeric destination before any photo request.
        r = requests.get(f"https://api.telegram.org/bot{token}/getChat",
                         params={"chat_id":chat}, timeout=15)
        info = r.json()
        if not r.ok or info.get("ok") is not True:
            return hold(base, "Telegram 이미지 대상 사전 검증 실패")
        chat_id = info.get("result", {}).get("id")
        if type(chat_id) is not int or (str(chat).lstrip("-").isdigit() and str(chat_id) != str(chat)):
            return hold(base, "Telegram 대상 ID 불일치")
        from render_epoch_ai_dc_execution_image import render
        report = report_path.read_text(encoding="utf-8")
        pages = render(report, Path("out/epoch_images"))
        if not 1 <= len(pages) <= 10:
            return hold(base, "이미지 페이지 제한 초과·일부만 발송 금지")
        for page in pages:
            if not page.is_file() or not 0 < page.stat().st_size <= 9_500_000:
                return hold(base, "이미지 파일 사전 검증 실패")
        attempt = {"version":1, "event_id":eid, "status":"sending",
                   "started_at_utc":now(), "run_id":os.getenv("GITHUB_RUN_ID",""),
                   "page_count":len(pages), "report_sha256":hashlib.sha256(report.encode()).hexdigest(),
                   "image_sha256":[hashlib.sha256(p.read_bytes()).hexdigest() for p in pages]}
        # Persist before the POST. A crash leaves 'sending' rather than an
        # apparent unsent event. No secrets or chat IDs are written.
        sha = journal.write(attempt, sha)
        correction = bool((base.get("coverage_incident") or {}).get("correction_pending"))
        status, ids, reason = telegram_upload(token, chat_id, pages, eid, correction)
        terminal = dict(attempt, status=status, finished_at_utc=now(), reason=reason)
        if status == "confirmed":
            receipt = {"event_id":eid, "status":"confirmed", "method":"photo_or_album",
                       "message_ids":ids, "page_count":len(pages),
                       "destination_verified":True, "all_pages_accepted":True,
                       "confirmed_at_utc":now(), "run_id":os.getenv("GITHUB_RUN_ID","")}
            candidate["image_delivery_receipt"] = receipt
            candidate.pop("image_delivery_error", None)
            terminal["candidate"] = candidate
            terminal["message_ids"] = ids
        journal.write(terminal, sha)
        if status != "confirmed":
            return hold(base, reason)
        write_json(PENDING, candidate)
        print(f"epoch_image_telegram_confirmed=true pages={len(pages)} message_ids={ids} chat_id_matches_config=true")
        return len(pages)
    except Exception as exc:
        # Exception strings from HTTP clients may contain credentials.
        return hold(base, f"이미지 준비·송출 기록 확인 실패 ({type(exc).__name__})")


def regression_checks():
    from unittest.mock import patch
    import tempfile
    from render_epoch_ai_dc_execution_image import render
    sample = {"alert_reference":{"as_of_kst":"2026-12-09T16:21:24+09:00",
              "site_count":1,"current_it_mw":5,"planned_it_mw_2030":10,
              "remaining_it_mw":5,"execution_ratio_pct":50,
              "site_capacity_snapshot_mw":{"A":{"current":5,"planned":10}}}}
    eid = event_key(sample)
    assert event_key(copy.deepcopy(sample)) == eid
    changed = copy.deepcopy(sample)
    changed["alert_reference"]["as_of_kst"] = "2026-12-09T17:21:24+09:00"
    assert event_key(changed) == eid
    changed["alert_reference"]["current_it_mw"] = 6
    assert event_key(changed) != eid
    msg = {"message_id":338,"chat":{"id":123},"photo":[{"file_id":"fixture"}]}
    assert verify_response({"ok":True,"result":msg},1,123) == [338]
    for body,count,chat in [
        ({"ok":False},1,123),
        ({"ok":True,"result":msg},1,456),
        ({"ok":True,"result":[msg]},2,123),
        ({"ok":True,"result":[msg,msg]},2,123),
        ({"ok":True,"result":{"message_id":338,"chat":{"id":123}}},1,123),
    ]:
        try:
            verify_response(body,count,chat)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid Telegram receipt accepted")
    with tempfile.TemporaryDirectory() as directory:
        pages = render("미국 AI 데이터센터 정정\n\n■ 검산\n" +
                       ("• 계획 34,539.3MW / 현재 13,395.3MW · 굿나이트(Goodnight)\n"*42) +
                       "원문: "+SOURCE+"\n",Path(directory))
        assert 2 <= len(pages) <= 10
        class Response:
            ok = True
            status_code = 200
            def json(self):
                return {"ok":True,"result":[dict(msg,message_id=338+i,media_group_id="fixture-album") for i in range(len(pages))]}
        with patch("requests.post",return_value=Response()) as post:
            status,ids,_ = telegram_upload("test-token",123,pages,eid,True)
            assert status == "confirmed" and len(ids) == len(pages) and post.call_count == 1
            assert post.call_args.args[0].endswith("/sendMediaGroup")
        with patch("requests.post",side_effect=requests.Timeout) as post:
            assert telegram_upload("test-token",123,pages,eid)[0] == "unknown"
            assert post.call_count == 1
        class Rejected(Response):
            ok = False
            status_code = 403
            def json(self):
                return {"ok":False,"error_code":403}
        with patch("requests.post",return_value=Rejected()):
            assert telegram_upload("test-token",123,pages,eid)[0] == "rejected"
    confirmed = copy.deepcopy(sample)
    confirmed["image_delivery_receipt"] = {"event_id":eid,"all_pages_accepted":True,"message_ids":[338]}
    assert restore_confirmed({},{"status":"confirmed","event_id":eid,"candidate":confirmed}) == confirmed
    assert restore_confirmed(sample,{"status":"unknown"}) == sample
    # Exercise the actual send branch against an in-memory journal and
    # mock HTTP. Never use live tokens, paths, or Telegram.
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        state, pending, status = (root / x for x in ("state.json","pending.json","status.md"))
        report = root / "report.txt"
        report.write_text("Epoch AI 보고서\n원문: "+SOURCE+"\n",encoding="utf-8")
        photo = render(report.read_text(encoding="utf-8"),root / "images")[0]
        before = copy.deepcopy(sample)
        before["alert_reference"]["as_of_kst"] = "2026-11-28T08:51:16+09:00"
        before["alert_reference"]["current_it_mw"] = 4
        before["coverage_incident"] = {"correction_pending":True,"incident_id":"fixture"}
        target = copy.deepcopy(sample)
        target["coverage_incident"] = {"correction_pending":False,"incident_id":"fixture",
                                       "corrected_at_kst":"2026-12-09T16:21:24+09:00"}
        class MockJournal:
            def __init__(self):
                self.value = None
                self.sha = None
                self.writes = 0
                self.fail_terminal = False
                self.fail_prepare = False
            def read(self):
                return copy.deepcopy(self.value), self.sha
            def write(self, value, expected_sha):
                assert expected_sha == self.sha
                if self.fail_prepare and value["status"] == "sending":
                    raise RuntimeError("fixture journal rejected")
                if self.fail_terminal and value["status"] != "sending":
                    raise RuntimeError("fixture journal unavailable after POST")
                self.writes += 1
                self.value = copy.deepcopy(value)
                self.sha = str(self.writes)
                return self.sha
        class Chat:
            ok = True
            def json(self):
                return {"ok":True,"result":{"id":123}}
        def reset_pending():
            write_json(state,before)
            write_json(pending,target)
            status.write_text("",encoding="utf-8")
        j = MockJournal()
        reset_pending()
        with patch.dict(globals(), {"STATE":state,"PENDING":pending,"STATUS":status,
                                     "Journal":lambda:j}), \
             patch("requests.get",return_value=Chat()), \
             patch("render_epoch_ai_dc_execution_image.render",return_value=[photo]), \
             patch.dict(globals(),{"telegram_upload":lambda *args:("confirmed",[501],"")}):
            assert send_epoch(report,"fixture-token","123") == 1
            receipt = read_json(pending)["image_delivery_receipt"]
            assert receipt["message_ids"] == [501] and receipt["all_pages_accepted"]
            assert j.value["status"] == "confirmed" and j.writes == 2
            assert restore_confirmed(before,j.value)["image_delivery_receipt"] == receipt
            reset_pending()
            with patch.dict(globals(),{"telegram_upload":lambda *args:(_ for _ in ()).throw(AssertionError("duplicate POST"))}):
                assert send_epoch(report,"fixture-token","123") == 0
            assert j.writes == 2 and read_json(pending)["image_delivery_receipt"]["message_ids"] == [501]
            j.value,j.sha,j.writes = None,None,0
            reset_pending()
            with patch.dict(globals(),{"telegram_upload":lambda *args:("unknown",[],"fixture timeout")}):
                assert send_epoch(report,"fixture-token","123") == 0
            assert j.value["status"] == "unknown" and read_json(pending)["coverage_incident"]["correction_pending"]
            reset_pending()
            with patch.dict(globals(),{"telegram_upload":lambda *args:(_ for _ in ()).throw(AssertionError("unknown POST"))}):
                assert send_epoch(report,"fixture-token","123") == 0
            assert j.writes == 2
            j.value,j.sha,j.writes = None,None,0
            j.fail_terminal = True
            reset_pending()
            assert send_epoch(report,"fixture-token","123") == 0
            assert j.value["status"] == "sending" and read_json(pending)["coverage_incident"]["correction_pending"]
            j.value,j.sha,j.writes = None,None,0
            j.fail_terminal,j.fail_prepare = False,True
            reset_pending()
            with patch.dict(globals(),{"telegram_upload":lambda *args:(_ for _ in ()).throw(AssertionError("POST without journal"))}):
                assert send_epoch(report,"fixture-token","123") == 0
            assert j.value is None and read_json(pending)["coverage_incident"]["correction_pending"]
    print("epoch_image_render_receipt_retry_regression=passed telegram_send=false")


if __name__ == "__main__":
    regression_checks()
