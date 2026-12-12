#!/usr/bin/env python3
"""Durable delivery for the market-stress watcher only.

No shared workflow changes. Persist a target-specific journal before POST;
verify the existing Telegram bot, numeric destination, message and content.
Never retry an ambiguous or partially delivered batch. Store no raw chat
IDs, message IDs, secrets or message text in this public repository.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import hmac
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
LEDGER = "data/korea_market_stress_delivery.json"
STATE = "data/korea_market_stress_watch_state.json"
HOLD = {"in_flight", "uncertain", "confirmed"}
VALID = HOLD | {"rejected"}


class DeliveryError(RuntimeError):
    pass


def canonical(key):
    key = str(key)
    m = re.fullmatch(r"((?:kosdaq_)?foreign[13]d_(?:pos|neg):\d{4}-\d{2}-\d{2})(?::(?:final|postclose))?", key)
    return m.group(1)+":final" if m else key


def unique(keys):
    return list(dict.fromkeys(str(k) for k in keys if isinstance(k, str) and k))


def digest(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def empty_book():
    return {"schema": 1, "events": {}}


def validate_book(book):
    if not isinstance(book, dict) or book.get("schema") != 1 or not isinstance(book.get("events"), dict):
        raise DeliveryError("스트레스 발송 원장 형식 오류")
    for key, value in book["events"].items():
        if (not isinstance(value, dict) or value.get("event") != key
                or value.get("status") not in VALID or canonical(key) != key):
            raise DeliveryError("스트레스 발송 원장 불일치")
    return copy.deepcopy(book)


def read_bytes(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def read_book(root=ROOT):
    raw = read_bytes(root / LEDGER)
    if raw is None:
        return empty_book()
    try:
        return validate_book(json.loads(raw))
    except (ValueError, TypeError):
        raise DeliveryError("스트레스 발송 원장 해석 오류") from None


def effective_keys(old, book):
    raw = unique(old.get("seen_event_keys") or [])
    return unique(raw + [canonical(k) for k in raw]
                  + [k for k, v in book["events"].items() if v["status"] in HOLD])


def confirmed_keys(old, book):
    return unique(list(old.get("seen_event_keys") or [])
                  + [k for k, v in book["events"].items() if v["status"] == "confirmed"])


class Publisher:
    """Compare both target state and journal; publish only the journal via isolated index."""
    def __init__(self, root=ROOT):
        self.root = Path(root)
        self.expected = read_bytes(self.root / LEDGER)
        self.expected_state = read_bytes(self.root / STATE)
        if self.expected_state is None:
            raise DeliveryError("기존 스트레스 상태 파일 누락")

    def git(self, *args, data=None, env=None, check=True):
        try:
            r = subprocess.run(["git", *args], cwd=self.root, input=data,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               timeout=30, env=env)
        except (OSError, subprocess.TimeoutExpired):
            raise DeliveryError("Git 상태 저장 실행 실패") from None
        if check and r.returncode:
            raise DeliveryError("Git 상태 저장 실패: "+args[0])
        return r

    def head(self):
        self.git("fetch", "--no-tags", "origin", "refs/heads/main")
        return self.git("rev-parse", "FETCH_HEAD").stdout.decode().strip()

    def at(self, head, path):
        if not self.git("ls-tree", "-z", head, "--", path).stdout:
            return None
        return self.git("show", head+":"+path).stdout

    def save(self, book):
        raw = (json.dumps(validate_book(book), ensure_ascii=False, indent=2,
                          sort_keys=True, allow_nan=False)+"\n").encode("utf-8")
        for attempt in range(3):
            head = self.head()
            if self.at(head, STATE) != self.expected_state:
                raise DeliveryError("원격 스트레스 상태 변경 — 발송 중단")
            current = self.at(head, LEDGER)
            if current == raw:
                self.expected = raw
                return
            if current != self.expected:
                raise DeliveryError("원격 스트레스 발송 원장 변경 — 발송 중단")
            with tempfile.TemporaryDirectory(prefix="market-stress-index-") as tmp:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp)/"index"),
                           GIT_AUTHOR_NAME="market-stress-delivery[bot]",
                           GIT_AUTHOR_EMAIL="market-stress-delivery[bot]@users.noreply.github.com",
                           GIT_COMMITTER_NAME="market-stress-delivery[bot]",
                           GIT_COMMITTER_EMAIL="market-stress-delivery[bot]@users.noreply.github.com")
                self.git("read-tree", head, env=env)
                blob = self.git("hash-object", "-w", "--stdin", data=raw, env=env).stdout.decode().strip()
                self.git("update-index", "--add", "--cacheinfo", "100644,"+blob+","+LEDGER, env=env)
                tree = self.git("write-tree", env=env).stdout.decode().strip()
                commit = self.git("commit-tree", tree, "-p", head, "-m",
                                  "Persist market stress delivery journal", env=env).stdout.decode().strip()
                pushed = self.git("push", "origin", commit+":refs/heads/main", check=False)
            if pushed.returncode == 0:
                verified = self.head()
                if self.at(verified, LEDGER) != raw or self.at(verified, STATE) != self.expected_state:
                    raise DeliveryError("스트레스 원장 원격 저장 재확인 실패")
                self.expected = raw
                return
            time.sleep(attempt+1)
        raise DeliveryError("스트레스 원장 원격 저장 실패")


class Visible(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.stack, self.valid = [], [], True

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag != "br":
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.valid = False
        else:
            self.stack.pop()


def visible(body):
    p = Visible()
    p.feed(body)
    p.close()
    if not p.valid or p.stack:
        raise DeliveryError("스트레스 알림 HTML 태그 불일치")
    return "".join(p.parts)


def split_body(body):
    # Keep HTML tags whole. Do not split a source link or a formatting tag.
    body = body.strip()
    if not body:
        raise DeliveryError("스트레스 알림 본문 없음")
    chunks, part = [], ""
    for line in body.splitlines():
        candidate = part+"\n"+line if part else line
        if len(candidate) > 3800 and part.strip():
            visible(part)
            chunks.append(part.strip())
            part = line
        else:
            part = candidate
    if part.strip():
        chunks.append(part.strip())
    for chunk in chunks:
        if not visible(chunk).strip() or len(visible(chunk).encode("utf-16-le"))//2 > 4000:
            raise DeliveryError("스트레스 알림 본문 길이/형식 오류")
    return chunks


def route():
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    configured = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    expected = (os.getenv("EXPECTED_TELEGRAM_BOT_USERNAME") or "").strip().lstrip("@")
    if not token or not configured or not expected:
        raise DeliveryError("기존 Telegram 수신 경로 설정 누락")

    def read(method, payload):
        try:
            r = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=payload,
                              timeout=(5, 15), allow_redirects=False)
            data = r.json()
            if r.status_code != 200 or data.get("ok") is not True or not isinstance(data.get("result"), dict):
                raise ValueError()
            return data["result"]
        except Exception:
            raise DeliveryError("Telegram "+method+" 검증 실패") from None

    identity = read("getMe", {})
    if str(identity.get("username") or "").casefold() != expected.casefold():
        raise DeliveryError("기존 Telegram 봇 불일치")
    chat = read("getChat", {"chat_id": configured})
    cid = chat.get("id")
    if type(cid) is not int or not cid:
        raise DeliveryError("Telegram chat.id 미확인")
    if re.fullmatch(r"-?[0-9]+", configured):
        matched = cid == int(configured)
    else:
        matched = configured.startswith("@") and str(chat.get("username") or "").casefold() == configured[1:].casefold()
    if not matched:
        raise DeliveryError("Telegram 지정 수신처 불일치")
    return token, cid


def response_result(http, data, token, cid, body, started, ended):
    if not isinstance(data, dict):
        return {"status": "uncertain", "reason": "응답 형식 오류"}
    if data.get("ok") is False and data.get("error_code") in (400, 401, 403, 429) and data["error_code"] == http:
        return {"status": "rejected", "reason": f"Telegram 명시적 거절 HTTP {http}"}
    msg = data.get("result")
    if http != 200 or data.get("ok") is not True or not isinstance(msg, dict):
        return {"status": "uncertain", "reason": "Telegram 성공 응답 미확인"}
    chat = msg.get("chat") or {}
    mid, stamp = msg.get("message_id"), msg.get("date")
    if (not isinstance(chat, dict) or type(chat.get("id")) is not int or chat.get("id") != cid
            or type(mid) is not int or mid <= 0 or type(stamp) is not int
            or not started-120 <= stamp <= ended+120
            or msg.get("text") != visible(body)
            or msg.get("message_thread_id") not in (None, 1)):
        return {"status": "uncertain", "reason": "Telegram 목적지·메시지·시각·본문·주제 응답 불일치"}
    proof = hmac.new(token.encode(), f"{cid}:{mid}:{stamp}:{digest(body)}".encode(), hashlib.sha256).hexdigest()
    return {"status": "confirmed", "receipt_proof": proof, "chat_match": True,
            "message_id_valid": True, "text_match": True,
            "telegram_date_utc": dt.datetime.fromtimestamp(stamp, dt.timezone.utc).isoformat()}


def transmit(dest, body):
    token, cid = dest
    start = time.time()
    try:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": cid, "text": body, "parse_mode": "HTML",
                                "disable_web_page_preview": True},
                          timeout=(5, 30), allow_redirects=False)
        return response_result(r.status_code, r.json(), token, cid, body, start, time.time())
    except Exception as exc:
        return {"status": "uncertain", "reason": "Telegram 응답 불명확: "+type(exc).__name__}


def batch(book, keys, body, kind, save, verify=route, send=transmit):
    keys = unique([canonical(k) for k in keys])
    if not keys:
        return "normal_skip_no_keys"
    # A whole batch is held if any constituent is already delivered or ambiguous.
    if any((book["events"].get(k) or {}).get("status") in HOLD for k in keys):
        return "held_no_resend"
    chunks = split_body(body)
    dest = verify()
    record = {"status": "in_flight", "kind": kind, "body_sha256": digest(body),
              "run_id": os.getenv("GITHUB_RUN_ID", "offline"),
              "recorded_at": dt.datetime.now(dt.timezone.utc).isoformat(),
              "chunks": len(chunks), "receipts": []}

    def put(status, receipts, reason=None):
        candidate = copy.deepcopy(book)
        for key in keys:
            candidate["events"][key] = {**record, "event": key, "status": status,
                                        "receipts": list(receipts)}
            if reason:
                candidate["events"][key]["reason"] = reason
        save(candidate)
        # Never promote a delivery to success in memory or in the ordinary
        # state file before the remote receipt journal has been verified.
        book.clear()
        book.update(candidate)

    put("in_flight", [])  # remote journal must exist before the first POST
    receipts = []
    for chunk in chunks:
        result = send(dest, chunk)
        if (result.get("status") == "confirmed" and result.get("chat_match") is True
                and result.get("message_id_valid") is True and result.get("text_match") is True
                and re.fullmatch(r"[0-9a-f]{64}", str(result.get("receipt_proof") or ""))):
            receipts.append(result)
            put("in_flight", receipts)
            continue
        status = "rejected" if result.get("status") == "rejected" and not receipts else "uncertain"
        put(status, receipts, str(result.get("reason") or "전송 성공 증거 부족")[:120])
        return status
    put("confirmed", receipts)
    print(f"market_stress_telegram_response_verified=true kind={kind} events={len(keys)} messages={len(receipts)} chat_id_match=true message_id_valid=true", flush=True)
    return "confirmed"
