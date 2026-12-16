#!/usr/bin/env python3
"""Attach one chart only to this run's acknowledged fund-flow delivery."""
import hashlib
import json
import os
from pathlib import Path
import requests

from us_fund_flow_chart import SPECS, _source_notice, render, validate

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
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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


def send_photo(token, chat_id, expected, path, parent, reason="acknowledged_report",
               signature=None, sources=None, context_sources=None, *, session=requests):
    if signature is None:
        signature = hashlib.sha256(path.read_bytes()).hexdigest()
    if sources is None:
        sources = {}
    if context_sources is None:
        context_sources = {}
    identity = session.get(f"https://api.telegram.org/bot{token}/getMe", timeout=25).json()
    actual = str((identity.get("result") or {}).get("username") or "")
    if identity.get("ok") is not True or actual.lower() != expected.lstrip("@").lower():
        raise RuntimeError("Telegram bot identity mismatch")
    if parent:
        caption = "🇺🇸 미국 증시 자금흐름 | 원천별 추세\n이미지의 기준일과 원화 환산 기준을 확인하세요."
    elif reason == "source_recovery":
        caption = "🇺🇸 미국 증시 자금흐름 | 원천 복구 후 이미지 갱신\n검증된 MMF 잔액과 최신 추세를 반영했습니다."
    else:
        caption = "🇺🇸 미국 증시 자금흐름 | 원천별 추세 갱신\n새 공식 원자료 기준을 반영했습니다."
    # Save the attempt locally before calling Telegram. The workflow persists
    # this state afterward, including ambiguous responses, so the same image
    # is never blindly retried on a later run.
    attempt = {
        "schema": "us-fund-flow-chart-delivery-v1",
        "parent": parent,
        "reason": reason,
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "signature_sha256": signature,
        "sources": sources,
        "context_sources": context_sources,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "status": "attempted_unconfirmed",
    }
    _write_json(OUT / "us_fund_flow_chart_attempt.json", attempt)
    _write_json(chart_state_path(), attempt)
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
                   telegram_date=item["date"], bot_username=actual, caption=caption)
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
    path = render(data, status_bytes, saved, run_id, OUT)
    receipt = send_photo(token, chat_id, expected, path, parent, reason, signature, sources, context_sources)
    print(f"us_fund_flow_chart_acknowledged=true message_id={receipt['message_id']} reason={reason}")

if __name__ == "__main__":
    main()
