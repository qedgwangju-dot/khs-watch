#!/usr/bin/env python3
"""Attach one chart only to this run's acknowledged fund-flow delivery."""
import hashlib
import json
import os
from pathlib import Path
import requests

from us_fund_flow_chart import render

OUT = Path("out")
STATE = Path("data/us_fund_flow_state.json")
DAILY_STATE = Path("data/us_fund_flow_daily_status_state.json")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def acknowledged_parent(run_id, factual_step, status_commit, factual_commit):
    """Require the parent's acknowledged receipt to already be durably saved."""
    saved = read_json(STATE) or {}
    if factual_step == "success" and factual_commit == "success" and (OUT / "us_fund_flow_alert.html").exists():
        candidate = read_json(OUT / "us_fund_flow_pending_state.json") or {}
        receipt = candidate.get("factual_delivery_receipt") or {}
        persisted = saved.get("factual_delivery_receipt") or {}
        ids = receipt.get("message_ids")
        if (isinstance(ids, list) and ids and all(type(i) is int and i > 0 for i in ids)
                and receipt == persisted):
            return {"type": "factual", "message_ids": ids}, saved
    if status_commit == "success":
        receipt = read_json(OUT / "us_fund_flow_daily_status_receipt.json") or {}
        persisted = read_json(DAILY_STATE) or {}
        if (receipt.get("topic") == "us" and receipt.get("run_id") == run_id
                and type(receipt.get("message_id")) is int and receipt["message_id"] > 0
                and receipt == persisted):
            return {"type": "daily_status", "message_ids": [receipt["message_id"]]}, saved
    return None, saved


def verify_destination(chat_id, chat):
    if chat_id.lstrip("-").isdigit():
        if type(chat.get("id")) is not int or chat["id"] != int(chat_id):
            raise RuntimeError("Telegram acknowledgement has wrong destination")
    elif chat_id.startswith("@"):
        if str(chat.get("username") or "").lower() != chat_id[1:].lower():
            raise RuntimeError("Telegram acknowledgement has wrong destination")
    else:
        raise RuntimeError("Unsupported Telegram destination")


def send_photo(token, chat_id, expected, path, parent, *, session=requests):
    identity = session.get(f"https://api.telegram.org/bot{token}/getMe", timeout=25).json()
    actual = str((identity.get("result") or {}).get("username") or "")
    if identity.get("ok") is not True or actual.lower() != expected.lstrip("@").lower():
        raise RuntimeError("Telegram bot identity mismatch")
    caption = "🇺🇸 미국 증시 자금흐름 | 원천별 추세\n이미지의 기준일과 원화 환산 기준을 확인하세요."
    # Persist attempt metadata before the request.  A timeout or ambiguous
    # response remains unconfirmed; this program never retries a send.
    attempt = {
        "parent": parent,
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "status": "attempted_unconfirmed",
    }
    (OUT / "us_fund_flow_chart_attempt.json").write_text(json.dumps(attempt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with path.open("rb") as image:
        response = session.post(f"https://api.telegram.org/bot{token}/sendPhoto", data={
            "chat_id": chat_id, "caption": caption,
        }, files={"photo": (path.name, image, "image/png")}, timeout=(10, 45)).json()
    item = response.get("result") or {}
    message_id = item.get("message_id")
    if response.get("ok") is not True or type(message_id) is not int or message_id <= 0:
        raise RuntimeError("Telegram image acknowledgement missing or ambiguous")
    if str((item.get("from") or {}).get("username") or "").lower() != actual.lower():
        raise RuntimeError("Telegram image sender mismatch")
    verify_destination(chat_id, item.get("chat") or {})
    if item.get("caption") != caption or not isinstance(item.get("photo"), list) or not item["photo"]:
        raise RuntimeError("Telegram image acknowledgement lacks matching caption/photo")
    if type(item.get("date")) is not int or item["date"] <= 0:
        raise RuntimeError("Telegram image acknowledgement timestamp missing")
    receipt = dict(attempt, status="acknowledged", message_id=message_id,
                   telegram_date=item["date"], bot_username=actual)
    (OUT / "us_fund_flow_chart_receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return receipt


def main():
    for name in ("us_fund_flow_chart_attempt.json", "us_fund_flow_chart_receipt.json"):
        (OUT / name).unlink(missing_ok=True)
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    parent, saved = acknowledged_parent(run_id, os.getenv("FUND_FLOW_SEND_OUTCOME"),
                                         os.getenv("PREOPEN_COMMIT_OUTCOME"), os.getenv("FUND_FLOW_COMMIT_OUTCOME"))
    if not parent:
        print("us_fund_flow_chart_suppressed=true reason=no_acknowledged_parent_this_run")
        return
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    expected = (os.environ.get("EXPECTED_TELEGRAM_BOT_USERNAME") or "").strip()
    if not token or not chat_id or not expected:
        raise RuntimeError("Telegram route unavailable")
    data = read_json(OUT / "us_fund_flow_chart_data.json")
    if not isinstance(data, dict):
        raise RuntimeError("Current chart inputs missing")
    path = render(data, (OUT / "us_fund_flow_status.md").read_bytes(), saved, run_id, OUT)
    receipt = send_photo(token, chat_id, expected, path, parent)
    print(f"us_fund_flow_chart_acknowledged=true message_id={receipt['message_id']}")


if __name__ == "__main__":
    main()
