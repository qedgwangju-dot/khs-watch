from __future__ import annotations

import json
import os
import urllib.request


def _telegram_text(payload: dict) -> str:
    if payload.get("type") == "collector_error":
        return (
            "⚠️ [SVIC 82·83 수집 오류]\n"
            f"출처: {payload.get('source', '확인 불가')}\n"
            f"연속 실패: {payload.get('consecutive_failures', 3)}회\n"
            f"오류: {payload.get('error', '확인 불가')}"
        )
    sources = payload.get("sources") or []
    source_lines = "\n".join(str(url) for url in sources)
    return (
        "🔎 [SVIC 82·83 신규 공식자료]\n"
        f"기업: {payload.get('company', '확인 필요')}\n"
        f"구분: {payload.get('event', '확인 필요')}\n"
        f"내용: {payload.get('summary', '확인 필요')}\n"
        f"공식 근거:\n{source_lines or '확인 필요'}"
    )


def notify(payload: dict, *, event_id=None):
    telegram_token = os.getenv("TELEGRAM_BOT_TOKEN")
    telegram_chat_id = os.getenv("SVIC_TELEGRAM_CHAT_ID")
    if telegram_token or telegram_chat_id:
        if not telegram_token or not telegram_chat_id:
            raise RuntimeError("Incomplete SVIC Telegram route")
        # The workflow adds the shared scripts directory to PYTHONPATH.
        import telegram_delivery_evidence as tg

        expected = os.getenv("SVIC_EXPECTED_TELEGRAM_BOT_USERNAME") or "khs8879_bot"
        opener = urllib.request.urlopen
        actual = tg.identity(telegram_token, expected, opener)
        recipient = tg.resolve_chat(telegram_token, telegram_chat_id, opener)
        text = _telegram_text(payload)
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{telegram_token}/sendMessage",
            data=json.dumps({"chat_id": recipient, "text": text, "disable_web_page_preview": True},
                            ensure_ascii=False).encode(),
            headers={"Content-Type": "application/json"},
        )
        return tg.send_once(request, recipient=recipient, bot=actual,
                            event=event_id or tg.key(payload), kind="text", text=text,
                            journal=tg.Journal("svic"), opener=opener, recover=True)
    url = os.getenv("ALERT_WEBHOOK_URL")
    if not url:
        raise RuntimeError("No SVIC delivery route configured")
    request = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=20) as response:
        if response.status >= 300:
            raise RuntimeError(f"webhook returned HTTP {response.status}")
    return {"status": "webhook_accepted"}
