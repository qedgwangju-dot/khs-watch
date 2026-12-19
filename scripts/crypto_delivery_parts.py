"""Crypto report parts, with one photo first and ordered HTML supplements."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import urllib.parse
import urllib.request

if __package__:
    from . import telegram_delivery_evidence as tg
else:
    import telegram_delivery_evidence as tg


OUT = Path("out")
TEXT = OUT / "crypto_liquidity_watch_telegram.txt"
IMAGE = OUT / "crypto_etf_flow_chart.png"
PHOTO_RECEIPT = OUT / "crypto_etf_flow_chart_receipt.json"
TEXT_RECEIPT = OUT / "crypto_liquidity_watch_telegram_confirmed.json"
PROGRESS = OUT / "crypto_delivery_progress.json"
PENDING = OUT / "crypto_liquidity_watch_pending_state.json"
STATE = Path("data/crypto_liquidity_watch_state.json")


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def split_message(text, limit=3900):
    """Prefer line breaks or reopen formatting, never cut inside a tag."""
    chunks, stack, part = [], [], ""
    text = text.strip()
    if not text:
        raise ValueError("Empty alert")
    for token in re.findall(r"<[^>]+>|&(?:#\d+|#x[0-9a-fA-F]+|\w+);|.", text, re.S):
        tag = re.fullmatch(r"<(/?)([a-zA-Z0-9]+)(?:\s[^>]*)?>", token)
        closing = "".join(f"</{name}>" for name, _ in reversed(stack))
        reserve = len(f"</{tag[2]}>") if tag and not tag[1] else 0
        if len(part) + len(token) + len(closing) + reserve > limit:
            if not tg.rendered(part, True):
                raise ValueError("Oversized HTML tag")
            chunks.append(part + closing)
            part = "".join(raw for _, raw in stack)
        if tag:
            if tag[1]:
                if not stack or stack.pop()[0] != tag[2]:
                    raise ValueError("Unbalanced Telegram HTML")
            else:
                stack.append((tag[2], token))
        part += token
        if len(text) > limit and token == "\n" and not stack and len(part) >= limit * 0.8:
            chunks.append(part.rstrip())
            part = ""
    if stack:
        raise ValueError("Unbalanced Telegram HTML")
    if tg.rendered(part, True):
        chunks.append(part)
    if not chunks or any(len(p) > limit or not tg.rendered(p, True) for p in chunks):
        raise ValueError("Invalid text parts")
    return chunks


def plan():
    # Collection timestamps, elapsed minutes, FX presentation and transient error
    # wording may change on the next run without there being a new source event.
    old = read(STATE) if STATE.exists() else {}
    new = read(PENDING)
    etf = dict(new.get("btc_etf") or {})
    for name in ("provisional_history", "history_error", "history_row_count"):
        etf.pop(name, None)
    errors = sorted({str(e).split(":", 1)[0] for e in new.get("errors", [])})
    event = tg.key([old.get("updated_at_kst"), etf, new.get("rates"), new.get("buyback"), errors])
    return event, split_message(TEXT.read_text(encoding="utf-8"))


def check_part(proof, kind, index, parts, event_id, recipient_hash, bot, payload):
    if not (proof.get("status") == "confirmed" and proof.get("kind") == kind
            and tg.positive(proof.get("message_id")) and tg.positive(proof.get("telegram_server_date"))
            and proof.get("bot_username") == bot and proof.get("recipient_sha256") == recipient_hash
            and proof.get("event_id") == event_id and proof.get("payload_sha256") == tg.digest(payload)
            and proof.get("run_id") == os.environ.get("GITHUB_RUN_ID")
            and proof.get("attempt") == os.environ.get("GITHUB_RUN_ATTEMPT")
            and type(proof.get("index")) is int and proof["index"] == index
            and type(proof.get("count")) is int and proof["count"] == len(parts) + 1):
        raise ValueError("Mismatched or unconfirmed Telegram part")


def verify_photo(photo, event, parts, recipient_hash, bot):
    if not re.fullmatch("[a-f0-9]{64}", recipient_hash) or not bot:
        raise ValueError("Missing route")
    event_id = tg.key([bot.casefold(), recipient_hash, event])
    check_part(photo, "photo", 0, parts, event_id, recipient_hash, bot, IMAGE.read_bytes())
    if photo.get("chart_sha256") != photo["payload_sha256"]:
        raise ValueError("Photo digest mismatch")
    return event_id


def send_text(*, opener=None, journal=None):
    opener = opener or urllib.request.urlopen
    journal = journal or tg.Journal("crypto")
    if TEXT_RECEIPT.exists() or PROGRESS.exists():
        raise RuntimeError("Text supplement already attempted")
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    configured = os.getenv("TELEGRAM_CHAT_ID_PRIMARY") or os.getenv("TELEGRAM_CHAT_ID_FALLBACK")
    bot = tg.identity(token, os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"], opener)
    chat = tg.resolve_chat(token, configured, opener)
    event, parts = plan()
    photo = read(PHOTO_RECEIPT)
    event_id = verify_photo(photo, event, parts, tg.digest(chat), bot)
    progress = dict(status="partial", event_id=event_id, bot_username=bot,
                    recipient_sha256=tg.digest(chat), expected_text_parts=len(parts),
                    message_ids=[], parts={})
    save(PROGRESS, progress)
    for i, part in enumerate(parts, 1):
        def log(proof):
            progress["parts"][str(i)] = proof
            progress["message_ids"] = [p["message_id"] for p in progress["parts"].values()
                                       if p["status"] == "confirmed"]
            save(PROGRESS, progress)
        data = urllib.parse.urlencode(dict(chat_id=chat, text=part, parse_mode="HTML",
                                           disable_web_page_preview="true")).encode("utf-8")
        request = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                                         data=data, method="POST")
        tg.send_once(request, recipient=chat, bot=bot, event=event, kind="text", text=part,
                     journal=journal, opener=opener, html=True, index=i, total=len(parts)+1, record=log)
    progress["status"] = "confirmed"
    save(PROGRESS, progress)
    save(TEXT_RECEIPT, progress)
    print(f"telegram_delivery_confirmed=true message_ids={progress['message_ids']}")


def verify_bundle(*, journal=None):
    photo, text = read(PHOTO_RECEIPT), read(TEXT_RECEIPT)
    event, parts = plan()
    bot = photo["bot_username"]
    if bot.casefold() != os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"].strip().lstrip("@").casefold():
        raise ValueError("Unexpected bot")
    route = photo["recipient_sha256"]
    event_id = verify_photo(photo, event, parts, route, bot)
    if (text["status"] != "confirmed" or text["expected_text_parts"] != len(parts)
            or len(text["parts"]) != len(parts) or text["event_id"] != event_id
            or text["bot_username"] != bot or text["recipient_sha256"] != route):
        raise ValueError("Incomplete text supplement")
    rows, _ = (journal or tg.Journal("crypto")).load()
    remote = rows[event_id]
    if (remote["status"] != "confirmed" or remote["count"] != len(parts)+1
            or len(remote["parts"]) != len(parts)+1
            or remote["parts"]["0"] != {k:v for k,v in photo.items() if k != "chart_sha256"}):
        raise ValueError("Photo journal mismatch")
    ids = []
    for i, part in enumerate(parts, 1):
        proof = text["parts"][str(i)]
        check_part(proof, "text", i, parts, event_id, route, bot, part)
        if proof != remote["parts"][str(i)]:
            raise ValueError("Text journal mismatch")
        ids.append(proof["message_id"])
    if (text["message_ids"] != ids or any(not tg.positive(x) for x in text["message_ids"])
            or len(set(ids + [photo["message_id"]])) != len(ids) + 1):
        raise ValueError("Missing or duplicate message ID")
    print("crypto_image_and_text_delivery_confirmed=true")


def persist():
    if not PENDING.exists():
        if TEXT.exists():
            raise RuntimeError("Missing crypto state")
        return
    if os.getenv("COLLECTION_OUTCOME", "success") != "success":
        raise RuntimeError("Crypto collection incomplete. Keep the previous state.")
    data = read(PENDING)
    if TEXT.exists():
        photo = read(PHOTO_RECEIPT)
        event, parts = plan()
        bot = photo["bot_username"]
        if bot.casefold() != os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"].strip().lstrip("@").casefold():
            raise ValueError("Unexpected bot")
        event_id = verify_photo(photo, event, parts, photo["recipient_sha256"], bot)
        whole = os.environ.get("BUNDLE_OUTCOME") == "success"
        data["last_delivery"] = {"event_id": event_id, "photo_message_id": photo["message_id"],
                                 "run_id": photo["run_id"], "expected_text_parts": len(parts),
                                 "status": "confirmed" if whole else "partial"}
        if whole:
            data["last_delivery"]["text_message_ids"] = read(TEXT_RECEIPT)["message_ids"]
        else:
            print("::error::Photo confirmed. Supplement incomplete or unverified. Review part journal.")
    elif STATE.exists() and "last_delivery" in (prior := read(STATE)):
        data["last_delivery"] = prior["last_delivery"]
    save(STATE, data)


if __name__ == "__main__":
    import sys
    {"send": send_text, "verify": verify_bundle, "persist": persist}[sys.argv[1]]()
