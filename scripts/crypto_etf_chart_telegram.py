#!/usr/bin/env python3
"""Send one independently verified chart after the ordinary text receipt.

The sender never retries a POST, including when Telegram's response is unclear.
It records only non-secret receipt fields and never sends a synthetic message.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import urllib.error
import urllib.parse
import urllib.request
import uuid
from zoneinfo import ZoneInfo

from PIL import Image


ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
PHOTO = OUT / "crypto_etf_flow_chart.png"
TEXT_RECEIPT = OUT / "crypto_liquidity_watch_telegram_confirmed.json"
PREPARATION_STATUS = OUT / "crypto_etf_chart_preparation_status.json"
CHART_RECEIPT = OUT / "crypto_etf_flow_chart_receipt.json"


def atomic_json(path: pathlib.Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def multipart(chat_id: str, image: bytes) -> tuple[bytes, str]:
    boundary = "crypto-chart-" + uuid.uuid4().hex
    b = boundary.encode("ascii")
    body = (b"--" + b + b"\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n"
            + chat_id.encode("utf-8") + b"\r\n--" + b
            + b"\r\nContent-Disposition: form-data; name=\"caption\"\r\n\r\n"
            + "미국 비트코인 현물 ETF 자금흐름 차트".encode("utf-8") + b"\r\n--" + b
            + b"\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"crypto-etf-flow.png\"\r\n"
              b"Content-Type: image/png\r\n\r\n" + image + b"\r\n--" + b + b"--\r\n")
    return body, f"multipart/form-data; boundary={boundary}"


def send_chart(token: str, chat_id: str, expected: str, *, urlopen=None) -> dict:
    urlopen = urlopen or urllib.request.urlopen
    if not token or not chat_id or not expected:
        raise RuntimeError("Telegram route is incomplete")
    text_receipt = json.loads(TEXT_RECEIPT.read_text(encoding="utf-8"))
    text_ids = text_receipt.get("message_ids")
    if (text_receipt.get("status") != "confirmed" or not isinstance(text_ids, list) or not text_ids
            or any(not isinstance(x, int) or isinstance(x, bool) or x <= 0 for x in text_ids)):
        raise RuntimeError("ordinary text delivery is not confirmed")
    if CHART_RECEIPT.exists():
        raise RuntimeError("chart attempt already recorded; do not automatically retry")
    image = PHOTO.read_bytes()
    preparation = json.loads(PREPARATION_STATUS.read_text(encoding="utf-8"))
    if preparation.get("status") != "generated" or preparation.get("photo_sha256") != hashlib.sha256(image).hexdigest():
        raise RuntimeError("chart does not match the generated artifact")
    with Image.open(PHOTO) as picture:
        width, height = picture.size
        if picture.format != "PNG" or max(width, height) / min(width, height) > 20 or width + height > 10000:
            raise ValueError("chart format or dimensions are unsuitable for Telegram")
        picture.verify()
    if len(image) > 10_000_000:
        raise ValueError("chart exceeds Telegram photo size limit")
    with urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=25) as response:
        identity = json.loads(response.read().decode("utf-8"))
    username = str((identity.get("result") or {}).get("username") or "")
    if not identity.get("ok") or username.lower() != expected.strip().lstrip("@").lower():
        raise RuntimeError("Telegram bot identity did not match the existing route")
    digest = hashlib.sha256(image).hexdigest()
    record = {"status": "unconfirmed", "stage": "before_single_post", "chart_sha256": digest,
              "bot_username": username, "text_message_ids": text_receipt["message_ids"],
              "attempted_at_kst": dt.datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")}
    atomic_json(CHART_RECEIPT, record)
    data, content_type = multipart(chat_id, image)
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=data,
                                 headers={"Content-Type": content_type}, method="POST")
    try:
        with urlopen(req, timeout=25) as response:
            result = json.loads(response.read().decode("utf-8"))
        message = result.get("result") or {}
        message_id = message.get("message_id")
        if (not result.get("ok") or not isinstance(message_id, int)
                or isinstance(message_id, bool) or message_id <= 0):
            raise RuntimeError("Telegram photo response lacked confirmation")
        recipient = str((message.get("chat") or {}).get("id") or "")
        record.update({"status": "confirmed", "stage": "telegram_response", "message_id": message["message_id"],
                       "telegram_server_date": message.get("date"),
                       "recipient_sha256": hashlib.sha256(recipient.encode()).hexdigest() if recipient else None,
                       "confirmed_at_kst": dt.datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")})
        atomic_json(CHART_RECEIPT, record)
        return record
    except Exception as exc:
        record.update({"status": "unconfirmed", "stage": "single_post_or_response",
                       "error_type": type(exc).__name__})
        atomic_json(CHART_RECEIPT, record)
        raise RuntimeError("chart delivery unconfirmed; no automatic retry") from None


def main() -> None:
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID_PRIMARY") or os.getenv("TELEGRAM_CHAT_ID_FALLBACK") or "").strip()
    expected = (os.getenv("EXPECTED_TELEGRAM_BOT_USERNAME") or "").strip()
    try:
        receipt = send_chart(token, chat_id, expected)
    except Exception as exc:
        if not CHART_RECEIPT.exists():
            atomic_json(CHART_RECEIPT, {"status": "not_sent", "stage": "before_single_post",
                                        "error_type": type(exc).__name__})
        raise SystemExit("chart not sent or unconfirmed; see the non-secret receipt") from None
    print(f"crypto_chart_delivery_confirmed=true message_id={receipt['message_id']}")


if __name__ == "__main__":
    main()
