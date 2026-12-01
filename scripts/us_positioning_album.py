#!/usr/bin/env python3
"""Readable four-page US positioning album on the existing Telegram route."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import us_positioning_telegram as base

PAGE_COUNT = 4
MAX_PAGE_HEIGHT = 2400  # Leave room under the observed 2560px Telegram limit.


def page_paths(image: Path):
    return [image] + [
        image.with_name(f"{image.stem}-page-{i:02d}{image.suffix}")
        for i in range(2, PAGE_COUNT + 1)
    ]


def album_pages(image: Path):
    pages = []
    for path in page_paths(image):
        data = path.read_bytes()
        meta = base.validate_photo_bytes(data)
        if meta["height"] > MAX_PAGE_HEIGHT:
            raise ValueError("Positioning page exceeds the readable photo height")
        pages.append((path, data, meta))
    return pages


def render_album(alert: Path, image: Path):
    fragment = alert.read_text(encoding="utf-8").strip()
    parsed = base.parse_alert_fragment(fragment)
    document = base.render_alert_document(fragment)
    base._require_korean_font()
    from playwright.sync_api import sync_playwright

    # Each page keeps its date/header. The summary and each substantive
    # section remain visible; no report rows are omitted to shrink the image.
    groups = [[], [0], [1], [2, 3]]
    output = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=base._chrome_path(playwright.chromium),
            headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        try:
            page = browser.new_page(
                viewport={"width": base.VIEWPORT_WIDTH, "height": 900},
                device_scale_factor=1, locale="ko-KR", color_scheme="light",
            )
            page.set_content(document, wait_until="load")
            page.evaluate("() => document.fonts.ready")
            page.add_style_tag(content="""
              .summary-value { font-size: 24px; line-height: 1.4; }
              .summary-value, .summary-reference, .footer-note, .futures-detail,
              .futures-value, .report-row {
                word-break: keep-all; overflow-wrap: break-word;
              }
              .summary-extra, .chart-caption, .return-row, .period-dates {
                font-size: 17px; line-height: 1.45;
              }
              .report-row.note, .futures-detail, .period-amount, .footer-note {
                font-size: 18px; line-height: 1.5;
              }
              .data-label, .futures-title, .option-label, .period-title,
              .hero-label, .section-tag { font-size: 19px; }
              .report-row, .futures-value { font-size: 21px; line-height: 1.5; }
              .asset-title { font-size: 22px; }
              .asset-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
              .source-link { font-size: 19px; }
            """)
            for index, group in enumerate(groups):
                page.evaluate("""({index, group}) => {
                    const sections = [...document.querySelectorAll('.section-card')];
                    if (sections.length !== 4) throw new Error('Expected four report sections');
                    sections.forEach((section, i) => section.style.display = group.includes(i) ? '' : 'none');
                    document.querySelector('.summary-grid').style.display = index === 0 ? '' : 'none';
                    document.querySelector('.block-title').style.display = index === 0 ? '' : 'none';
                    document.querySelector('.summary-reference').style.display = index === 0 ? '' : 'none';
                    const title = document.querySelector('h1');
                    if (!title.dataset.original) title.dataset.original = title.textContent;
                    title.textContent = title.dataset.original + ' · ' + (index + 1) + '/4';
                }""", {"index": index, "group": group})
                page.wait_for_timeout(100)
                metrics = page.locator("body").evaluate(
                    "(el) => ({width: Math.ceil(el.scrollWidth), height: Math.ceil(el.scrollHeight)})"
                )
                if metrics["width"] != base.VIEWPORT_WIDTH or metrics["height"] > MAX_PAGE_HEIGHT:
                    raise ValueError(f"Positioning page layout is not readable: {metrics}")
                data = page.screenshot(full_page=True, type="png", animations="disabled")
                meta = base.validate_photo_bytes(data)
                if meta["width"] != metrics["width"] or meta["height"] < metrics["height"] or meta["height"] > MAX_PAGE_HEIGHT:
                    raise ValueError("Positioning page dimensions differ from checked layout")
                output.append((data, meta))
        finally:
            browser.close()
    image.parent.mkdir(parents=True, exist_ok=True)
    for path, (data, _) in zip(page_paths(image), output):
        path.write_bytes(data)
    return {
        "pages": [meta for _, meta in output],
        "alert_text_sha256": hashlib.sha256(parsed["visible_text"].encode("utf-8")).hexdigest(),
    }


def _album_identity(alert: Path, image: Path):
    fragment = alert.read_text(encoding="utf-8").strip()
    parsed = base.parse_alert_fragment(fragment)
    caption = base.build_caption(fragment).replace(
        "전체 보고는 이미지에서 확인하세요.",
        "이미지 4장을 각각 눌러 확대해 보세요.",
    )
    pages = album_pages(image)
    metadata = [meta for _, _, meta in pages]
    album_hash = hashlib.sha256(
        json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return fragment, caption, pages, {
        "alert_text_sha256": hashlib.sha256(parsed["visible_text"].encode("utf-8")).hexdigest(),
        "caption_sha256": hashlib.sha256(caption.encode("utf-8")).hexdigest(),
        "album_sha256": album_hash,
        "pages": metadata,
    }


def prepare_attempt(alert, image, guard_path, attempt_path, run_id, head_sha, bot, chat_id):
    prior = base.read_json(guard_path, {})
    if base.guard_blocks_send(prior):
        raise RuntimeError("Prior Telegram delivery is unconfirmed; automatic sending is blocked")
    _, _, _, identity = _album_identity(alert, image)
    recipient = hashlib.sha256(chat_id.encode("utf-8")).hexdigest()
    core = {"run_id": str(run_id), "head_sha": str(head_sha),
            "recipient_sha256": recipient, **identity}
    attempt_id = hashlib.sha256(json.dumps(core, sort_keys=True).encode("utf-8")).hexdigest()
    candidate = {
        "schema_version": 2, "status": "unconfirmed", "attempt_id": attempt_id,
        "attempt_count": int(prior.get("attempt_count") or 0) + 1,
        "attempted_at_utc": datetime.now(timezone.utc).isoformat(),
        "run_id": str(run_id), "head_sha": str(head_sha),
        "delivery_method": "sendMediaGroup", "bot_username": str(bot).strip().lstrip("@"),
        "recipient_sha256": recipient, **identity,
    }
    base.write_json_atomic(attempt_path, candidate)
    return candidate


def attempt_matches_files(guard, alert, image):
    try:
        _, _, _, identity = _album_identity(alert, image)
    except Exception:
        return False
    return (guard.get("status") == "unconfirmed"
            and guard.get("delivery_method") == "sendMediaGroup"
            and all(guard.get(k) == v for k, v in identity.items()))


def _multipart(chat_id, caption, pages):
    boundary = "----us-positioning-album-" + hashlib.sha256(os.urandom(24)).hexdigest()[:32]
    media = []
    for index in range(len(pages)):
        entry = {"type": "photo", "media": f"attach://page{index}"}
        if index == 0:
            entry.update(caption=caption, parse_mode="HTML", show_caption_above_media=True)
        media.append(entry)
    fields = {"chat_id": chat_id, "media": json.dumps(media, ensure_ascii=False)}
    pieces = []
    for key, value in fields.items():
        pieces.append((f"--{boundary}\r\n"
                       f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                       f"{value}\r\n").encode("utf-8"))
    for index, (_, data, _) in enumerate(pages):
        pieces.append((f"--{boundary}\r\n"
                       f'Content-Disposition: form-data; name="page{index}"; filename="positioning-{index + 1}.png"\r\n'
                       "Content-Type: image/png\r\n\r\n").encode("ascii") + data + b"\r\n")
    pieces.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(pieces), boundary


def build_receipt(payload, status, chat_id, guard, bot):
    messages = payload.get("result") if isinstance(payload, dict) else None
    if status != 200 or not isinstance(payload, dict) or payload.get("ok") is not True or not isinstance(messages, list) or len(messages) != PAGE_COUNT:
        raise ValueError("Telegram album response is incomplete")
    ids, groups, returned = [], set(), []
    for message in messages:
        if not isinstance(message, dict) or not base._matches_recipient(message.get("chat"), chat_id):
            raise ValueError("Telegram album recipient is unconfirmed")
        mid, photos, group = message.get("message_id"), message.get("photo"), message.get("media_group_id")
        if type(mid) is not int or mid <= 0 or not isinstance(photos, list) or not photos or not isinstance(group, str) or not group:
            raise ValueError("Telegram album message is incomplete")
        if any(not isinstance(p, dict) for p in photos):
            raise ValueError("Telegram album photo sizes are invalid")
        largest = max(photos, key=lambda p: int(p.get("width") or 0) * int(p.get("height") or 0))
        if type(largest.get("width")) is not int or type(largest.get("height")) is not int or min(largest["width"], largest["height"]) <= 0:
            raise ValueError("Telegram album photo dimensions are invalid")
        ids.append(mid); groups.add(group)
        returned.append({"width": largest["width"], "height": largest["height"], "sizes": len(photos)})
    if len(set(ids)) != PAGE_COUNT or len(groups) != 1:
        raise ValueError("Telegram album message identities do not match")
    return {"status": "confirmed", "delivery_method": "sendMediaGroup",
            "attempt_id": guard["attempt_id"], "bot_username": bot, "chat_id_match": True,
            "message_ids": ids, "message_count": len(ids), "media_group_id": next(iter(groups)),
            "telegram_photos": returned,
            "album_sha256": guard["album_sha256"], "pages": guard["pages"],
            "alert_text_sha256": guard["alert_text_sha256"], "caption_sha256": guard["caption_sha256"],
            "confirmed_at_utc": datetime.now(timezone.utc).isoformat()}


def send_album(alert, image, guard_path, receipt_path, rejection_path, unconfirmed_path,
               token, chat_id, expected_bot):
    token, chat_id, expected_bot = str(token).strip(), str(chat_id).strip(), str(expected_bot).strip().lstrip("@")
    if not token or not chat_id or not expected_bot:
        raise RuntimeError("Telegram route configuration is incomplete")
    guard = base.read_json(guard_path)
    if not guard or not attempt_matches_files(guard, alert, image):
        raise RuntimeError("Album does not match the persisted attempt")
    if guard.get("recipient_sha256") != hashlib.sha256(chat_id.encode("utf-8")).hexdigest() or guard.get("bot_username", "").lower() != expected_bot.lower():
        raise RuntimeError("Album recipient or bot does not match the persisted attempt")
    _, caption, pages, _ = _album_identity(alert, image)
    attempt_id = guard["attempt_id"]
    for path in (receipt_path, rejection_path, unconfirmed_path):
        path.unlink(missing_ok=True)
    try:
        with urlopen(f"https://api.telegram.org/bot{token}/getMe", timeout=25) as response:
            identity = json.loads(response.read().decode("utf-8"))
        bot = str((identity.get("result") or {}).get("username") or "")
        if not identity.get("ok") or bot.lower() != expected_bot.lower():
            raise ValueError("bot identity mismatch")
    except Exception:
        base._write_rejection(rejection_path, attempt_id, "preflight_failed_no_photo_request")
        raise RuntimeError("Telegram preflight failed before album upload") from None
    body, boundary = _multipart(chat_id, caption, pages)
    request = Request(f"https://api.telegram.org/bot{token}/sendMediaGroup", data=body,
                      headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST")
    try:
        with urlopen(request, timeout=60) as response:
            status = response.status
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            result = json.loads(exc.read().decode("utf-8"))
        except Exception:
            result = None
        if 400 <= exc.code < 500 and isinstance(result, dict) and result.get("ok") is False:
            base._write_rejection(rejection_path, attempt_id, "telegram_api_rejected", result.get("error_code"))
            raise RuntimeError("Telegram explicitly rejected the album") from None
        base.write_json_atomic(unconfirmed_path, {"status": "unconfirmed", "attempt_id": attempt_id,
            "reason": "HTTP response did not contain explicit Telegram rejection",
            "recorded_at_utc": datetime.now(timezone.utc).isoformat()})
        raise RuntimeError("Telegram album result is ambiguous; automatic resend is blocked") from None
    except Exception:
        base.write_json_atomic(unconfirmed_path, {"status": "unconfirmed", "attempt_id": attempt_id,
            "reason": "No authoritative Telegram album response received",
            "recorded_at_utc": datetime.now(timezone.utc).isoformat()})
        raise RuntimeError("Telegram album result is ambiguous; automatic resend is blocked") from None
    if isinstance(payload, dict) and payload.get("ok") is False and type(payload.get("error_code")) is int and 400 <= payload["error_code"] < 500:
        base._write_rejection(rejection_path, attempt_id, "telegram_api_rejected", payload.get("error_code"))
        raise RuntimeError("Telegram explicitly rejected the album")
    try:
        receipt = build_receipt(payload, status, chat_id, guard, bot)
    except Exception:
        base.write_json_atomic(unconfirmed_path, {"status": "unconfirmed", "attempt_id": attempt_id,
            "reason": "Telegram response did not confirm every album page",
            "recorded_at_utc": datetime.now(timezone.utc).isoformat()})
        raise RuntimeError("Telegram album receipt is incomplete; automatic resend is blocked") from None
    base.write_json_atomic(receipt_path, receipt)
    return receipt


def confirm_guard(guard_path, receipt_path):
    guard, receipt = base.read_json(guard_path), base.read_json(receipt_path)
    if not guard or not receipt or guard.get("status") != "unconfirmed":
        raise RuntimeError("Cannot confirm album without a pending guard")
    if guard.get("delivery_method") != "sendMediaGroup" or receipt.get("status") != "confirmed" or receipt.get("delivery_method") != "sendMediaGroup":
        raise RuntimeError("Only a confirmed Telegram album can complete the guard")
    for key in ("attempt_id", "album_sha256", "pages", "alert_text_sha256", "caption_sha256"):
        if receipt.get(key) != guard.get(key):
            raise RuntimeError(f"Album receipt {key} does not match the persisted attempt")
    ids = receipt.get("message_ids")
    if receipt.get("chat_id_match") is not True or receipt.get("message_count") != PAGE_COUNT or not isinstance(ids, list) or len(ids) != PAGE_COUNT or len(set(ids)) != PAGE_COUNT or any(type(i) is not int or i <= 0 for i in ids):
        raise RuntimeError("Album receipt does not confirm every message")
    photos = receipt.get("telegram_photos")
    if not isinstance(photos, list) or len(photos) != PAGE_COUNT or any(
        not isinstance(p, dict) or any(type(p.get(k)) is not int or p[k] <= 0 for k in ("width", "height", "sizes"))
        for p in photos
    ) or not isinstance(receipt.get("media_group_id"), str) or not receipt["media_group_id"]:
        raise RuntimeError("Album receipt is missing returned photo evidence")
    guard.update(status="confirmed", confirmed_at_utc=receipt["confirmed_at_utc"], telegram_message_ids=ids)
    base.write_json_atomic(guard_path, guard)
    return guard


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    render = sub.add_parser("render")
    render.add_argument("--alert", type=Path, required=True); render.add_argument("--image", type=Path, required=True)
    attempt = sub.add_parser("prepare-attempt")
    for name in ("alert", "image", "guard", "output"):
        attempt.add_argument("--" + name, type=Path, required=True)
    attempt.add_argument("--run-id", required=True); attempt.add_argument("--head-sha", required=True)
    send = sub.add_parser("send-photo-album")
    for name in ("alert", "image", "guard", "receipt", "rejection", "unconfirmed"):
        send.add_argument("--" + name, type=Path, required=True)
    confirm = sub.add_parser("confirm-guard")
    confirm.add_argument("--guard", type=Path, required=True); confirm.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "render":
        result = render_album(args.alert, args.image)
        print("telegram_album_ready=true " + json.dumps(result, ensure_ascii=False))
    elif args.command == "prepare-attempt":
        result = prepare_attempt(args.alert, args.image, args.guard, args.output, args.run_id, args.head_sha,
                                 os.environ.get("EXPECTED_TELEGRAM_BOT_USERNAME", ""), os.environ.get("TELEGRAM_CHAT_ID", ""))
        print("telegram_album_attempt_prepared=" + result["attempt_id"])
    elif args.command == "send-photo-album":
        result = send_album(args.alert, args.image, args.guard, args.receipt, args.rejection, args.unconfirmed,
                            os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", ""),
                            os.environ.get("EXPECTED_TELEGRAM_BOT_USERNAME", ""))
        print("telegram_album_confirmed=true messages=" + str(result["message_count"]))
    else:
        confirm_guard(args.guard, args.receipt)
        print("telegram_album_guard=confirmed")


if __name__ == "__main__":
    main()
