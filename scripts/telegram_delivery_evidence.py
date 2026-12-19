"""Verify Telegram's response for each part. A send is never retried here."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from html.parser import HTMLParser


def digest(value):
    if not isinstance(value, bytes):
        value = value.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def key(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def positive(value):
    return type(value) is int and value > 0


def identity(token, expected, opener):
    try:
        with opener(f"https://api.telegram.org/bot{token}/getMe", timeout=20) as response:
            body = json.load(response)
        name = body["result"]["username"]
        if (body["ok"] is True and name and expected
                and name.casefold() == expected.strip().lstrip("@").casefold()):
            return name
    except Exception:
        pass
    raise RuntimeError("Telegram bot identity not verified")


def resolve_chat(token, configured, opener):
    chat = str(configured or "").strip()
    if re.fullmatch(r"-?[1-9][0-9]*", chat):
        return chat
    if re.fullmatch(r"@[a-zA-Z0-9_]+", chat):
        try:
            query = urllib.parse.urlencode({"chat_id": chat})
            with opener(f"https://api.telegram.org/bot{token}/getChat?{query}", timeout=20) as r:
                result = json.load(r)
            info = result["result"]
            if (result["ok"] is True and type(info["id"]) is int and info["id"]
                    and info["username"].casefold() == chat[1:].casefold()):
                return str(info["id"])
        except Exception:
            pass
    raise RuntimeError("Telegram recipient not verified")


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def rendered(text, html):
    if html:
        parser = VisibleText()
        parser.feed(text)
        parser.close()
        text = "".join(parser.parts)
    return " ".join(text.split())


def validate(body, recipient, kind, text, *, html=False):
    if not isinstance(body, dict) or body.get("ok") is not True:
        raise ValueError("Telegram response not OK")
    msg = body.get("result")
    if not isinstance(msg, dict) or not positive(msg.get("message_id")):
        raise ValueError("Telegram message ID missing or invalid")
    chat = msg.get("chat")
    if (not isinstance(chat, dict) or type(chat.get("id")) is not int
            or not chat["id"] or str(chat["id"]) != recipient):
        raise ValueError("Telegram destination mismatch")
    if not positive(msg.get("date")):
        raise ValueError("Telegram message date missing")
    if kind == "photo":
        sizes = msg.get("photo")
        if not isinstance(sizes, list) or not any(
                isinstance(s, dict) and isinstance(s.get("file_id"), str) and s["file_id"]
                for s in sizes):
            raise ValueError("Telegram photo missing")
        actual = msg.get("caption")
    elif kind == "text" and not msg.get("photo"):
        actual = msg.get("text")
    else:
        raise ValueError("Telegram message kind mismatch")
    if not isinstance(actual, str) or not actual.strip() or rendered(actual, False) != rendered(text, html):
        raise ValueError("Telegram returned different content")
    return msg


def blob_sha(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


class Journal:
    """One small GitHub file per monitor. CAS before POST, then save the result.

    Never send if the reservation cannot be made. No message, token, URL or
    raw chat ID is written. Only completed entries can age out of this index.
    """
    def __init__(self, lane, *, opener=None):
        if lane not in {"crypto", "svic", "trump_portfolio"}:
            raise ValueError("Unknown monitor")
        self.token = os.environ.get("DELIVERY_STATE_TOKEN")
        repo = os.environ.get("GITHUB_REPOSITORY")
        if not self.token or not repo or os.environ.get("GITHUB_REF") != "refs/heads/main":
            raise RuntimeError("Missing main-branch delivery journal credentials")
        self.url = f"https://api.github.com/repos/{repo}/contents/data/{lane}_delivery_receipts.json"
        self.opener = opener or urllib.request.urlopen

    def api(self, data=None):
        req = urllib.request.Request(
            self.url + ("?ref=main" if data is None else ""),
            data=None if data is None else json.dumps(data).encode(),
            headers={"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json", "User-Agent": "khs-watch-receipts"},
            method="GET" if data is None else "PUT")
        try:
            with self.opener(req, timeout=20) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if data is None and exc.code == 404:
                return None
            raise RuntimeError(f"Receipt journal HTTP {exc.code}") from None
        except Exception:
            raise RuntimeError("Receipt journal unavailable") from None

    def load(self):
        obj = self.api()
        if obj is None:
            return {}, None
        raw = base64.b64decode(obj["content"])
        data = json.loads(raw)
        if not isinstance(data, dict) or blob_sha(raw) != obj.get("sha"):
            raise ValueError("Invalid receipt journal")
        return data, obj["sha"]

    def save(self, rows, revision):
        done = sorted((v["updated"], k) for k, v in rows.items() if v["status"] == "confirmed")
        for _, k in done[:-200]:
            del rows[k]
        data = json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()
        if len(data) > 950000:
            raise RuntimeError("Unresolved receipt journal needs review")
        payload = dict(message="Record alert delivery evidence", branch="main",
                       content=base64.b64encode(data).decode("ascii"))
        if revision:
            payload["sha"] = revision
        expected = blob_sha(data)
        # Retry only a journal write, never the Telegram request. Other
        # scheduled jobs can move main without changing this monitor's file.
        for _ in range(2):
            try:
                reply = self.api(payload)
                if reply["content"]["sha"] == expected:
                    return expected
            except (RuntimeError, KeyError, TypeError):
                pass
            _, observed = self.load()
            if observed == expected:
                return expected
            if observed != revision:
                break
        raise RuntimeError("Receipt journal write unconfirmed")


def membership_id(bot, recipient, name):
    return key([bot.casefold(), digest(recipient), name])


def single_receipt(entry, event_id, recipient, bot):
    p = entry["parts"].get("0", {})
    if (entry["status"] == "confirmed" and entry["count"] == 1 and len(entry["parts"]) == 1
            and p.get("index") == 0 and p.get("count") == 1 and p.get("kind") == "text"
            and p.get("status") == "confirmed" and positive(p.get("message_id"))
            and positive(p.get("telegram_server_date")) and p.get("event_id") == event_id
            and p.get("bot_username", "").casefold() == bot.casefold()
            and p.get("recipient_sha256") == digest(recipient)):
        return p
    return None


def send_once(request, *, recipient, bot, event, kind, text, journal, opener,
              index=0, total=1, html=False, image=None, record=None, recover=False, members=()):
    """Use logical event and resolved route as the key, not run time or a temporary URL."""
    if not (type(index) is int and type(total) is int and 0 <= index < total):
        raise ValueError("Bad part index")
    if kind not in ("text", "photo") or (kind == "photo") != bool(image):
        raise ValueError("Bad part type")
    route = digest(recipient)
    event_id = key([bot.casefold(), route, event])
    part = str(index)
    saved, rev = journal.load()
    if recover and event_id in saved and total == 1 and kind == "text":
        old = single_receipt(saved[event_id], event_id, recipient, bot)
        if old and old["payload_sha256"] == digest(text):
            print("telegram_previous_receipt_recovered=true no_new_post=true")
            return old
    aliases = [membership_id(bot, recipient, m) for m in members]
    if aliases and any(set(aliases).intersection(e.get("members", [])) for e in saved.values()):
        raise RuntimeError("Already attempted a member of this digest")
    entry = saved.setdefault(event_id, {"parts": {}, "count": total, "status": "partial"})
    if entry["count"] != total or part in entry["parts"]:
        raise RuntimeError("Previous delivery evidence present. Do not resend.")
    if any(entry["parts"].get(str(i), {}).get("status") != "confirmed"
           or entry["parts"][str(i)]["run_id"] != os.environ.get("GITHUB_RUN_ID")
           or entry["parts"][str(i)]["attempt"] != os.environ.get("GITHUB_RUN_ATTEMPT")
           for i in range(index)):
        raise RuntimeError("Prior part not confirmed")
    proof = dict(status="unconfirmed", kind=kind, event_id=event_id, index=index, count=total,
                 reservation=uuid.uuid4().hex,
                 recipient_sha256=route, bot_username=bot, payload_sha256=digest(image or text),
                 run_id=os.environ.get("GITHUB_RUN_ID"), attempt=os.environ.get("GITHUB_RUN_ATTEMPT"),
                 attempted_at=datetime.now(timezone.utc).isoformat())
    if aliases:
        entry["members"] = aliases
    entry["parts"][part] = proof
    entry.update(updated=proof["attempted_at"], status="unconfirmed")
    rev = journal.save(saved, rev)
    if record:
        record(dict(proof))
    try:
        with opener(request, timeout=25) as response:
            if not 200 <= response.status < 300:
                raise RuntimeError("HTTP delivery not confirmed")
            body = json.load(response)
        if isinstance(body, dict) and body.get("ok") is False:
            proof["status"] = "rejected"
            raise RuntimeError("Telegram rejected this part")
        msg = validate(body, recipient, kind, text, html=html)
        if any(p.get("message_id") == msg["message_id"] for p in entry["parts"].values()):
            raise RuntimeError("Duplicate Telegram message ID")
    except Exception as exc:
        if isinstance(exc, urllib.error.HTTPError) and 400 <= exc.code < 500:
            try:
                if json.load(exc).get("ok") is False:
                    proof["status"] = "rejected"
            except Exception:
                pass
        proof["error_type"] = type(exc).__name__
        entry["status"] = proof["status"]
        if record:
            record(dict(proof))
        journal.save(saved, rev)
        raise RuntimeError("Telegram part " + proof["status"] + ". No resend.") from None
    proof.update(status="confirmed", message_id=msg["message_id"], telegram_server_date=msg["date"],
                 rendered_sha256=digest(msg["caption" if kind == "photo" else "text"]))
    entry["status"] = "confirmed" if index + 1 == total else "partial"
    if record:
        record(dict(proof))
    journal.save(saved, rev)
    print(f"telegram_part_confirmed kind={kind} part={index+1}/{total} message_id={msg['message_id']}")
    return proof
