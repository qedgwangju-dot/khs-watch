"""Deliver independent crypto alerts with the same durable no-resend journal."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import urllib.parse
import urllib.request

if __package__:
    from . import telegram_delivery_evidence as tg
    from .crypto_delivery_parts import split_message
else:
    import telegram_delivery_evidence as tg
    from crypto_delivery_parts import split_message


LANES = {
    "samsung_wallet": "samsung_wallet_stablecoin",
    "coinbase": "coinbase_stablecoin_catalyst",
}


def deliver(lane, *, out=Path("out"), opener=None, journal=None):
    if lane not in LANES:
        raise ValueError("Unknown independent crypto lane")
    stem = LANES[lane]
    receipt_path = out / (stem + "_telegram_confirmed.json")
    if receipt_path.exists():
        raise RuntimeError("Independent delivery already recorded. Do not resend.")
    members = json.loads((out / (stem + "_delivery_plan.json")).read_text(encoding="utf-8"))["members"]
    if not isinstance(members, list) or not members or any(
        not isinstance(x, str) or not x.strip() for x in members
    ):
        raise ValueError("Missing independent event identifiers")
    members = sorted(set(members))
    parts = split_message((out / (stem + "_telegram.txt")).read_text(encoding="utf-8"))
    opener = opener or urllib.request.urlopen
    journal = journal or tg.Journal("crypto")
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    bot = tg.identity(token, os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"], opener)
    chat = tg.resolve_chat(
        token, os.getenv("TELEGRAM_CHAT_ID_PRIMARY") or os.getenv("TELEGRAM_CHAT_ID_FALLBACK"), opener
    )
    event = tg.key(["independent", lane, members])
    ids = []
    for index, part in enumerate(parts):
        payload = urllib.parse.urlencode({
            "chat_id": chat, "text": part, "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }).encode()
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage", data=payload, method="POST"
        )
        proof = tg.send_once(
            request, recipient=chat, bot=bot, event=event, kind="text", text=part,
            journal=journal, opener=opener, index=index, total=len(parts), html=True,
            members=[f"{lane}:{member}" for member in members] if index == 0 else (),
            recover=len(parts) == 1,
        )
        ids.append(proof["message_id"])
    receipt_path.write_text(json.dumps({
        "status": "confirmed", "bot_username": bot, "message_ids": ids, "event_id": event,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"independent_crypto_delivery_confirmed=true lane={lane} message_ids={ids}")


if __name__ == "__main__":
    deliver(sys.argv[1])
