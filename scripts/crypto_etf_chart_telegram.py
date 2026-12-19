#!/usr/bin/env python3
"""Send one independently verified chart before the ordinary text message.

The sender never retries a POST, including when Telegram's response is unclear.
It records only non-secret receipt fields and never sends a synthetic message.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import urllib.request
import uuid

from PIL import Image

if __package__:
    from . import telegram_delivery_evidence as tg, crypto_delivery_parts as bundle
else:
    import telegram_delivery_evidence as tg
    import crypto_delivery_parts as bundle

CAPTION = "미국 비트코인 현물 ETF 자금흐름 차트"


ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
PHOTO = OUT / "crypto_etf_flow_chart.png"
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
            + CAPTION.encode("utf-8") + b"\r\n--" + b
            + b"\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"crypto-etf-flow.png\"\r\n"
              b"Content-Type: image/png\r\n\r\n" + image + b"\r\n--" + b + b"--\r\n")
    return body, f"multipart/form-data; boundary={boundary}"


def send_chart(token: str, chat_id: str, expected: str, *, urlopen=None, journal=None,
               event=None, total=1) -> dict:
    urlopen = urlopen or urllib.request.urlopen
    if not token or not chat_id or not expected:
        raise RuntimeError("Telegram route is incomplete")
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
    username = tg.identity(token, expected, urlopen)
    recipient = tg.resolve_chat(token, chat_id, urlopen)
    data, content_type = multipart(recipient, image)
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=data,
                                 headers={"Content-Type": content_type}, method="POST")

    def record(proof):
        atomic_json(CHART_RECEIPT, {**proof, "chart_sha256": tg.digest(image)})

    return tg.send_once(req, recipient=recipient, bot=username, event=event or tg.digest(image),
                        kind="photo", text=CAPTION, image=image, journal=journal or tg.Journal("crypto"),
                        opener=urlopen, record=record, total=total)


def main() -> None:
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID_PRIMARY") or os.getenv("TELEGRAM_CHAT_ID_FALLBACK") or "").strip()
    expected = (os.getenv("EXPECTED_TELEGRAM_BOT_USERNAME") or "").strip()
    try:
        event, parts = bundle.plan()
        receipt = send_chart(token, chat_id, expected, event=event, total=len(parts) + 1)
    except Exception as exc:
        if not CHART_RECEIPT.exists():
            atomic_json(CHART_RECEIPT, {"status": "not_sent", "stage": "before_single_post",
                                        "error_type": type(exc).__name__})
        raise SystemExit("chart not sent or unconfirmed; see the non-secret receipt") from None
    print(f"crypto_chart_delivery_confirmed=true message_id={receipt['message_id']}")


if __name__ == "__main__":
    main()
