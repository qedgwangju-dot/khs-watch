#!/usr/bin/env python3
"""Send the verified fund-flow pages as one Telegram album."""
import hashlib
import io
import json
import os
from pathlib import Path
import requests
from PIL import Image

from us_fund_flow_chart import SPECS, _source_notice, page_paths, render, validate

OUT = Path("out")
STATE = Path("data/us_fund_flow_state.json")
DAILY_STATE = Path("data/us_fund_flow_daily_status_state.json")
CHART_STATE = Path("data/us_fund_flow_chart_delivery_state.json")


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


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def chart_state_path():
    # Keep tests and alternate output directories isolated from the live ledger.
    return CHART_STATE if OUT == Path("out") else OUT / CHART_STATE.name


def chart_signature(data, status_bytes, saved, run_id):
    rate, fx_date, _, verified, context_verified = validate(data, status_bytes, saved, run_id)
    sources = {}
    for kind, (source, _, _, _) in SPECS.items():
        item = (data.get("sources") or {}).get(kind) or {}
        if kind not in verified:
            continue
        sources[kind] = {
            "source": source,
            "period": item.get("period"),
            "fingerprint": item.get("fingerprint"),
            "observations": [
                {"date": observed.isoformat(), "value_bn": value}
                for observed, value in verified[kind]["observations"]
            ],
            "horizons": verified[kind]["horizons"],
        }
    context_sources = {
        kind: {
            "source": item["source"], "period": item["period"],
            "fingerprint": item["fingerprint"], "metrics": item["metrics"],
        }
        for kind, item in context_verified.items()
    }
    identity = {
        "fx": {"usdkrw": rate, "date": fx_date},
        "sources": sources,
        "context_sources": context_sources,
        # The rendered image lists every failed source by name. Include that list
        # in the signature so a changed availability state is not silently deduped.
        "source_notice": _source_notice(status_bytes),
    }
    encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest(), sources, context_sources


def delivery_decision(parent, natural_trigger, signature, sources, previous):
    # An ambiguous prior attempt for the same image is never retried.
    if (previous and previous.get("status") == "attempted_unconfirmed"
            and previous.get("signature_sha256") == signature):
        return None, "previous_photo_attempt_unconfirmed"
    if parent:
        if (previous and previous.get("status") == "acknowledged"
                and previous.get("parent") == parent
                and previous.get("signature_sha256") == signature):
            return None, "parent_already_acknowledged"
        return "acknowledged_report", None
    if not natural_trigger:
        return None, "no_parent_outside_natural_schedule"
    if "mmf" not in sources:
        return None, "current_mmf_not_verified"
    if not previous:
        # One recovery image is sent after deployment because the user received
        # a prior chart with MMF marked unavailable.
        return "source_recovery", None
    previous_sources = previous.get("sources") or {}
    if not set(previous_sources).issubset(sources):
        return None, "validated_source_set_shrank"
    if previous.get("signature_sha256") != signature:
        return "verified_source_update", None
    return None, "chart_content_unchanged"


def _positive(value):
    return type(value) is int and value > 0


def _album_files(output_dir):
    """Read once, validate and hash the exact bytes bound to each attachment."""
    paths = page_paths(output_dir)
    if len(paths) != 3:
        raise RuntimeError("Expected three fund-flow chart pages")
    pages, files = [], {}
    for number, path in enumerate(paths, 1):
        data = path.read_bytes()
        if not data or len(data) > 10_000_000:
            raise RuntimeError("Invalid Telegram photo size")
        with Image.open(io.BytesIO(data)) as image:
            w, h = image.size
            if image.format != "PNG" or w + h > 10000 or max(w, h) > 20 * min(w, h):
                raise RuntimeError("Invalid Telegram photo format or dimensions")
            image.verify()
        pages.append({"page": number, "filename": path.name, "sha256": hashlib.sha256(data).hexdigest()})
        files[f"page{number}"] = (path.name, data, "image/png")
    if len({page["sha256"] for page in pages}) != len(pages):
        raise RuntimeError("Duplicate fund-flow chart page")
    return pages, files


def _verify_album(items, pages, chat_id, bot, caption):
    if not isinstance(items, list) or len(items) != len(pages):
        raise RuntimeError("Telegram album acknowledgement incomplete")
    group_id = destination = None
    ids, dates, photo_ids = [], [], set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise RuntimeError("Invalid Telegram album item")
        group = item.get("media_group_id")
        if not isinstance(group, str) or not group.strip() or (index and group != group_id):
            raise RuntimeError("Telegram album group mismatch")
        group_id = group
        message_id = item.get("message_id")
        if not _positive(message_id) or (ids and message_id <= ids[-1]):
            raise RuntimeError("Invalid, duplicate or unordered Telegram album message ID")
        if not _positive(item.get("date")):
            raise RuntimeError("Telegram album timestamp missing")
        sender, chat = item.get("from"), item.get("chat")
        if (not isinstance(sender, dict) or sender.get("is_bot") is not True
                or not _positive(sender.get("id")) or sender["id"] != bot["id"]
                or str(sender.get("username") or "").casefold() != bot["username"].casefold()):
            raise RuntimeError("Telegram album sender mismatch")
        if (not isinstance(chat, dict) or type(chat.get("id")) is not int or not chat["id"]
                or (index and chat["id"] != destination)):
            raise RuntimeError("Telegram album destination mismatch")
        verify_destination(chat_id, chat)
        destination = chat["id"]
        if item.get("caption", "") != (caption if index == 0 else ""):
            raise RuntimeError("Telegram album caption mismatch")
        photo = item.get("photo")
        if (not isinstance(photo, list) or not photo
                or not all(isinstance(size, dict) and _positive(size.get("width"))
                           and _positive(size.get("height"))
                           and all(isinstance(size.get(key), str) and size[key].strip()
                                   for key in ("file_id", "file_unique_id")) for size in photo)):
            raise RuntimeError("Telegram album photo missing or invalid")
        unique = {size["file_unique_id"] for size in photo}
        if unique & photo_ids:
            raise RuntimeError("Telegram returned a duplicate photo")
        photo_ids.update(unique)
        ids.append(message_id)
        dates.append(item["date"])
    return group_id, ids, dates


def send_album(token, chat_id, expected, path, parent, reason="acknowledged_report",
               signature=None, sources=None, context_sources=None, *, session=requests):
    pages, files = _album_files(path.parent)
    archive_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    if signature is None:
        signature = archive_sha
    if sources is None:
        sources = {}
    if context_sources is None:
        context_sources = {}
    try:
        identity = session.get(f"https://api.telegram.org/bot{token}/getMe", timeout=25,
                               allow_redirects=False)
        payload = identity.json()
    except (requests.RequestException, ValueError):
        raise RuntimeError("Telegram bot identity unavailable") from None
    bot = payload.get("result") if isinstance(payload, dict) else None
    if (identity.status_code != 200 or not isinstance(bot, dict) or payload.get("ok") is not True
            or bot.get("is_bot") is not True or not _positive(bot.get("id"))
            or not isinstance(bot.get("username"), str) or not bot["username"]
            or bot["username"].casefold() != expected.lstrip("@").casefold()):
        raise RuntimeError("Telegram bot identity mismatch")
    actual = bot["username"]
    if parent:
        caption = "🇺🇸 미국 증시 자금흐름 | 원천별 추세"
    elif reason == "source_recovery":
        caption = "🇺🇸 미국 증시 자금흐름 | 원천 복구 후 이미지 갱신\n검증된 MMF 잔액과 최신 추세를 반영했습니다."
    else:
        caption = "🇺🇸 미국 증시 자금흐름 | 원천별 추세 갱신\n새 공식 원자료 기준을 반영했습니다."
    caption += "\n① 주식형과 최근 변화  ② MMF·마진부채  ③ 가계 자산·확인 대기\n사진을 눌러 각 지표의 기준일과 환율을 확인하세요."
    media = [{"type": "photo", "media": f"attach://{key}"} for key in files]
    media[0]["caption"] = caption
    # Persist the intent before the single POST. An ambiguous album cannot be
    # safely retried as a whole or supplemented with individual photos.
    attempt = {
        "schema": "us-fund-flow-chart-delivery-v1",
        "parent": parent,
        "reason": reason,
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "signature_sha256": signature,
        "sources": sources,
        "context_sources": context_sources,
        "sha256": archive_sha,
        "method": "sendMediaGroup",
        "pages": pages,
        "status": "attempted_unconfirmed",
    }
    _write_json(OUT / "us_fund_flow_chart_attempt.json", attempt)
    _write_json(chart_state_path(), attempt)
    try:
        response = session.post(f"https://api.telegram.org/bot{token}/sendMediaGroup", data={
            "chat_id": chat_id, "media": json.dumps(media, ensure_ascii=False),
        }, files=files, timeout=(10, 45), allow_redirects=False)
        payload = response.json()
    except (requests.RequestException, ValueError):
        raise RuntimeError("Telegram album response unavailable, delivery unconfirmed") from None
    if response.status_code != 200 or not isinstance(payload, dict) or payload.get("ok") is not True:
        raise RuntimeError("Telegram album acknowledgement missing or ambiguous")
    group_id, ids, dates = _verify_album(payload.get("result"), pages, chat_id, bot, caption)
    # The original singular fields refer to the caption-bearing first message.
    receipt = dict(attempt, status="acknowledged", message_id=ids[0], message_ids=ids,
                   telegram_date=dates[0], telegram_dates=dates, media_group_id=group_id,
                   pages=[dict(page, message_id=mid, telegram_date=date)
                          for page, mid, date in zip(pages, ids, dates)],
                   bot_username=actual, caption=caption)
    _write_json(chart_state_path(), receipt)
    _write_json(OUT / "us_fund_flow_chart_receipt.json", receipt)
    return receipt


def main():
    for name in ("us_fund_flow_chart_attempt.json", "us_fund_flow_chart_receipt.json"):
        (OUT / name).unlink(missing_ok=True)
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    parent, saved = acknowledged_parent(run_id, os.getenv("FUND_FLOW_SEND_OUTCOME"),
                                         os.getenv("PREOPEN_COMMIT_OUTCOME"), os.getenv("FUND_FLOW_COMMIT_OUTCOME"))
    data = read_json(OUT / "us_fund_flow_chart_data.json")
    status_path = OUT / "us_fund_flow_status.md"
    if not isinstance(data, dict) or not status_path.exists():
        print("us_fund_flow_chart_suppressed=true reason=current_chart_inputs_missing")
        return
    status_bytes = status_path.read_bytes()
    signature, sources, context_sources = chart_signature(data, status_bytes, saved, run_id)
    previous = read_json(chart_state_path()) or {}
    natural_trigger = os.getenv("NATURAL_IMAGE_TRIGGER", "").strip().lower() == "true"
    reason, suppressed = delivery_decision(parent, natural_trigger,
                                           signature, sources, previous)
    if not reason:
        print(f"us_fund_flow_chart_suppressed=true reason={suppressed}")
        return
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    expected = (os.environ.get("EXPECTED_TELEGRAM_BOT_USERNAME") or "").strip()
    if not token or not chat_id or not expected:
        raise RuntimeError("Telegram route unavailable")
    for page in page_paths(OUT):
        page.unlink(missing_ok=True)
    path = render(data, status_bytes, saved, run_id, OUT)
    receipt = send_album(token, chat_id, expected, path, parent, reason, signature, sources, context_sources)
    print(f"us_fund_flow_chart_acknowledged=true message_id={receipt['message_id']} reason={reason} "
          f"message_ids={receipt['message_ids']}")

if __name__ == "__main__":
    main()
