"""Attach one chart to the text report acknowledged and saved by this run."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from treasury_credit_flow_delivery import EXPECTED_BOT_USERNAME, telegram_chat_matches

PNG_NAME = "treasury_credit_flow_chart.png"
DATA_NAME = "treasury_credit_flow_chart_data.json"
RECEIPT_NAME = "treasury_credit_flow_chart_delivery.json"


def _matches_file(path, expected_sha):
    return bool(expected_sha and path.is_file() and
                hashlib.sha256(path.read_bytes()).hexdigest() == expected_sha)


def deliver(state, out_dir, *, run_id, token, chat_id, post=requests.post):
    report = state.get("last_delivery") or {}
    chart = report.get("chart") or {}
    ids = report.get("message_ids") or []
    if (not run_id or chart.get("prepared_in_run") != run_id or
            report.get("bot_username") != EXPECTED_BOT_USERNAME or
            not ids or any(type(mid) is not int or mid <= 0 for mid in ids)):
        return {"status": "no_chart_bound_to_this_run"}
    receipt_path = out_dir / RECEIPT_NAME
    if receipt_path.exists():
        return {"status": "existing_attempt_preserved"}

    image_path = out_dir / PNG_NAME
    if not (_matches_file(image_path, chart.get("png_sha256")) and
            _matches_file(out_dir / DATA_NAME, chart.get("data_sha256"))):
        raise RuntimeError("Treasury chart bytes differ from the saved report")
    if not token or not chat_id:
        raise RuntimeError("Treasury Telegram route is unavailable")

    detail = {
        "status": "unconfirmed", "source_date": report["treasury_date"],
        "run_id": run_id, "parent_text_message_ids": ids, "png_sha256": chart["png_sha256"],
        "data_sha256": chart["data_sha256"], "bot_username": EXPECTED_BOT_USERNAME,
        "attempted_at_kst": dt.datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
    }

    def write_receipt():
        receipt_path.write_text(json.dumps(detail, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8")

    write_receipt()
    try:
        with image_path.open("rb") as handle:
            response = post(
                f"https://api.telegram.org/bot{token}/sendPhoto",
                data={
                    "chat_id": chat_id,
                    "caption": (
                        f"<b>미 국채·회사채 방향성 | 관측 추세 · {report['treasury_date']}</b>\n"
                        '<a href="https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_yield_curve">미 재무부</a> · '
                        '<a href="https://www.ishares.com/us/strategies/bond-etfs">iShares 채권 ETF</a> · '
                        '<a href="https://www.newyorkfed.org/markets/reference-rates">뉴욕 연은</a>'
                    ),
                    "parse_mode": "HTML",
                    "reply_parameters": json.dumps({"message_id": ids[0]}),
                },
                files={"photo": (PNG_NAME, handle, "image/png")},
                timeout=(8, 35),
            )
        payload = response.json()
    except (requests.RequestException, ValueError):
        detail["reason"] = "Telegram acknowledgement unavailable"
    else:
        detail["http_status"] = response.status_code
        if not isinstance(payload, dict):
            detail["reason"] = "Telegram returned an invalid response"
        elif 400 <= response.status_code < 500 and payload.get("ok") is False:
            detail["status"] = "rejected"
        else:
            result = payload.get("result")
            result = result if isinstance(result, dict) else {}
            mid = result.get("message_id")
            photo_sizes = result.get("photo") or []
            target = result.get("chat")
            chat_matches = isinstance(target, dict) and telegram_chat_matches(target, chat_id)
            if (response.status_code == 200 and payload.get("ok") is True and chat_matches and
                    type(mid) is int and mid > 0 and mid not in ids and
                    isinstance(photo_sizes, list) and
                    any(isinstance(size, dict) and isinstance(size.get("file_id"), str) and size["file_id"]
                        for size in photo_sizes)):
                detail.update(status="confirmed", message_id=mid, chat_id_match=True, photo_returned=True,
                              telegram_message_date=result.get("date"))
            else:
                detail["reason"] = "Telegram did not return a matching recipient and photo receipt"
    write_receipt()
    return detail


def main():
    event = os.getenv("GITHUB_EVENT_NAME")
    if event not in ("schedule", "workflow_run") or os.getenv("TREASURY_REPORT_VALIDATE_ONLY") == "1":
        print("treasury_credit_chart_delivery=not_a_production_alert")
        return
    state_path = Path("data/treasury_etf_flow_state.json")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    result = deliver(
        state, Path("out"), run_id=os.getenv("GITHUB_RUN_ID"),
        token=(os.getenv("TELEGRAM_BOT_TOKEN") or "").strip(),
        chat_id=(os.getenv("TELEGRAM_CHAT_ID") or "").strip(),
    )
    print("treasury_credit_chart_delivery=" + json.dumps(result, ensure_ascii=False))
    if result["status"] in ("unconfirmed", "rejected"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
