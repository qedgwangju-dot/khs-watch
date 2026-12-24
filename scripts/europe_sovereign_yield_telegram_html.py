#!/usr/bin/env python3
"""Safe Telegram HTML formatter for European sovereign-yield alerts.

Always converts official AND secondary source links into clickable, short
descriptive labels. Builds message chunks BEFORE rendering individual lines
so Telegram HTML tags can never be split in the middle.
"""
from __future__ import annotations

import html
from urllib.parse import urlsplit

LINKS = (
    ("• Banque de France TEC10: ", "프랑스 중앙은행 TEC10 공식 원문", "www.banque-france.fr"),
    ("• Banque de France Webstat TEC10: ", "프랑스 중앙은행 Webstat TEC10 공식 시계열", "webstat.banque-france.fr"),
    ("• S&P France issuer decision: ", "S&P 프랑스 신용등급 공식 결정문", "spratings.spglobal.com"),
    ("• Deutsche Bundesbank 10Y: ", "독일 Bundesbank 10년물 공식 원문", "www.bundesbank.de"),
    ("• Bank of England IUDMNPY: ", "영국 중앙은행 10년물 공식 자료", "www.bankofengland.co.uk"),
    ("• Italy 10Y Trading Economics 보조 시장자료: ", "이탈리아 10년물 시장자료", "tradingeconomics.com"),
    ("• France 10Y Trading Economics 보조 시장자료: ", "프랑스 10년물 시장자료", "tradingeconomics.com"),
    ("• Germany 10Y Trading Economics 보조 시장자료: ", "독일 10년물 시장자료", "tradingeconomics.com"),
    ("• UK 10Y Trading Economics 보조 시장자료: ", "영국 10년물 시장자료", "tradingeconomics.com"),
    ("• AFT France Moody\'s rating calendar: ", "프랑스 국채관리청 Moody’s 공식 신용등급 일정", "www.aft.gouv.fr"),
    ("• AFT France S&P rating calendar: ", "프랑스 국채관리청 S&P 공식 신용등급 일정", "www.aft.gouv.fr"),
    ("• Briefs France carry story: ", "프랑스 헤지펀드 캐리 청산 보도", "www.briefs.co"),
    ("• ECB Financial Stability Review: ", "ECB 11월 금융안정보고서·헤지펀드 레버리지", "www.ecb.europa.eu"),
    ("• France government Moody press: ", "프랑스 재무부 Moody’s 공식 입장", "presse.economie.gouv.fr"),
    ("• France government S&P press: ", "프랑스 재무부 S&P 공식 입장", "presse.economie.gouv.fr"),
)


def render_line(line: str) -> str:
    for prefix, label, expected_host in LINKS:
        if not line.startswith(prefix):
            continue
        url = line[len(prefix):].strip()
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname != expected_host or parsed.username or parsed.password:
            raise ValueError(f"Source link is not an expected HTTPS URL: {label}")
        if any(x in url for x in ("\n", "\r", "<", ">")):
            raise ValueError(f"Invalid characters in source URL: {label}")
        return f'• <a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
    # Untrusted text is never interpreted as HTML. Section headings are bold.
    if line.startswith("■ ") or line.startswith("🔴 [유럽") or line.startswith("🟠 [유럽") or line.startswith("🟡 [유럽"):
        return f"<b>{html.escape(line)}</b>"
    return html.escape(line)


def render_chunks(body: str, *, limit: int = 3900) -> list[str]:
    """Return HTML-parseable Telegram messages below the safe limit.

    Paragraphs are preferred; overly large paragraphs may split at whole lines,
    but never at HTML tags or URLs. Empty or overly long individual lines fail.
    """
    if not body.strip():
        raise ValueError("No alert body to send")
    chunks: list[str] = []
    current: list[str] = []

    def flush() -> None:
        if current:
            chunks.append("\n".join(current).strip())
            current.clear()

    for para in body.strip().split("\n\n"):
        lines = [render_line(line) for line in para.splitlines()]
        for index, line in enumerate(lines):
            if len(line) > limit:
                raise ValueError("Source line is too long for a safe Telegram message")
            sep = "\n\n" if current and index == 0 else ("\n" if current else "")
            projected = len("\n".join(current)) + len(sep) + len(line)
            if projected > limit:
                flush()
                sep = ""
            if sep == "\n\n":
                current.append("")
            current.append(line)
    flush()
    if not chunks or any(not x or len(x) > limit for x in chunks):
        raise ValueError("Telegram message chunk size validation failed")
    return chunks


def verified_telegram_message_id(reply: dict, intended_chat_id: str) -> int:
    """Verify actual Telegram recipient and positive message ID before checkpointing."""
    if not isinstance(reply, dict) or reply.get("ok") is not True:
        raise ValueError("Telegram did not confirm successful send")
    message = reply.get("result")
    if not isinstance(message, dict):
        raise ValueError("Telegram response has no message result")
    mid = message.get("message_id")
    if type(mid) is not int or mid <= 0:
        raise ValueError("Telegram response lacks valid message_id")
    chat = message.get("chat")
    if not isinstance(chat, dict) or type(chat.get("id")) is not int:
        raise ValueError("Telegram response lacks numeric chat.id")
    target = str(intended_chat_id).strip()
    if target and (target.isdigit() or (target[0] == "-" and target[1:].isdigit())):
        matching = chat["id"] == int(target)
    elif target.startswith("@") and len(target) > 1:
        matching = str(chat.get("username") or "").lower() == target[1:].lower()
    else:
        raise ValueError("Unsupported Telegram destination format")
    if not matching:
        raise ValueError("Telegram acknowledged a different destination chat")
    return mid
