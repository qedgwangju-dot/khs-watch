#!/usr/bin/env python3
"""Data-driven PNG and single-message delivery for existing +1/+3/+5 CMT alerts.

No additional source fetch, signal or dedup key is introduced. The original
HTML report remains the caption, or the complete text fallback if the image
cannot be generated before an API request. Never send a second request after
an ambiguous or rejected delivery.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import secrets
import urllib.parse
import urllib.request

try:
    from scripts.treasury_buyback_execution_watch import classify_yield_persistence
except ImportError:
    from treasury_buyback_execution_watch import classify_yield_persistence

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
DETAIL = OUT / "treasury_buyback_media_detail.json"
PHOTO = OUT / "treasury_buyback_rate_report.png"
MODE = "yield_persistence_followup"
TENORS = ("2y", "10y", "20y", "30y")
INK, MUTED, BG, WHITE = "#16263B", "#536579", "#F2F5F9", "#FFFFFF"
GREEN, RED, NEUTRAL, AMBER = "#087A65", "#BB3946", "#637589", "#94651B"
SERIES = ("#64748B", "#087A65", "#7556BA", "#1556B1")


def _font(size, bold=False):
    from PIL import ImageFont
    name = "NanumGothicBold.ttf" if bold else "NanumGothic.ttf"
    path = Path("/usr/share/fonts/truetype/nanum") / name
    if not path.is_file():
        raise RuntimeError("Korean chart font unavailable")
    return ImageFont.truetype(str(path), size)


def _bp(value):
    number = round(float(value), 1)
    return f"{number:+.1f}" if number else "0.0"


def _direction(value):
    if value <= -3:
        return GREEN
    if value >= 3:
        return RED
    return NEUTRAL


def _valid_reaction(detail):
    if detail.get("mode") != MODE:
        raise ValueError("Not a persistence follow-up")
    r = detail["reaction"]
    offset = int(detail["offset_business_days"])
    if offset not in (1, 3, 5):
        raise ValueError("Unexpected observation offset")
    rows = r["history"]
    dates = [row["date"] for row in rows]
    if len(rows) != offset + 2 or dates != sorted(set(dates)):
        raise ValueError("Incomplete or unordered official CMT observations")
    for index, key in ((0, "pre_operation"), (1, "operation"), (-1, "target")):
        if rows[index] != r[key]:
            raise ValueError("Chart and original alert reference rows differ")
    if rows[1]["date"] != detail["operation_date"] or rows[-1]["date"] != r["target_date"]:
        raise ValueError("Chart and alert dates differ")
    for row in rows:
        for key in TENORS:
            if not math.isfinite(float(row[key])):
                raise ValueError("Non-finite CMT")
    for key in TENORS:
        for base, delta in (("operation", "since_operation_bp"),
                            ("pre_operation", "since_pre_operation_bp")):
            expected = (rows[-1][key] - r[base][key]) * 100
            if abs(expected - r[delta][key]) > 0.05:
                raise ValueError("Chart and original alert delta differ")
    return r, rows, offset


def render(detail, destination):
    from PIL import Image, ImageDraw
    r, rows, offset = _valid_reaction(detail)
    img = Image.new("RGB", (1280, 1370), BG)
    d = ImageDraw.Draw(img)

    def text(x, y, value, size=28, color=INK, bold=False, width=None, anchor=None):
        value = str(value)
        f = _font(size, bold)
        while width and d.textlength(value, font=f) > width and size > 18:
            size -= 1
            f = _font(size, bold)
        if width and d.textlength(value, font=f) > width:
            raise ValueError("Chart text exceeds available width")
        d.text((x, y), value, font=f, fill=color, anchor=anchor)

    def card(rect, fill=WHITE, outline=None):
        d.rounded_rectangle(rect, radius=18, fill=fill, outline=outline, width=2)

    op, pre, target = r["operation"], r["pre_operation"], r["target"]
    delta, cumulative = r["since_operation_bp"], r["since_pre_operation_bp"]
    verdict = classify_yield_persistence(delta, cumulative)
    verdict_color = {"🟢": GREEN, "🔴": RED, "🟡": AMBER, "⚪": NEUTRAL}.get(verdict[0], NEUTRAL)
    verdict_text = verdict.lstrip("🟢🔴🟡⚪ ")
    text(48, 36, "미 재무부 장기물 바이백", 46, bold=True, width=1184)
    text(50, 96, f"+{offset}영업일 금리 추적  |  {op['date']} → {target['date']}", 30, MUTED, width=1180)
    card((46, 151, 1234, 235))
    d.rounded_rectangle((46, 151, 57, 235), radius=5, fill=verdict_color)
    text(76, 177, verdict_text, 32, verdict_color, True, width=1128)

    for i, key in enumerate(TENORS):
        x = 46 + i * 300
        card((x, 253, x+288, 392))
        text(x+22, 273, key[:-1]+"년물", 27, MUTED, True)
        text(x+22, 309, f"{target[key]:.2f}%", 44, INK, True)
        text(x+22, 360, _bp(delta[key])+"bp  운영일 대비", 22, _direction(delta[key]), True, width=245)

    card((46, 410, 1234, 740))
    text(72, 432, "기준일별 금리와 변화폭", 31, bold=True)
    text(72, 475, "금리 단위: %  |  변화 단위: bp (1bp = 0.01%p)", 23, MUTED)
    cols = (99, 283, 481, 679, 887, 1100)
    headers = ("만기", pre["date"][5:]+" 직전", op["date"][5:]+" 운영", target["date"][5:]+" 확인", "운영일 대비", "직전일 대비")
    for x, label in zip(cols, headers):
        text(x, 527, label, 22, MUTED, True, anchor="mm")
    d.line((68, 548, 1212, 548), fill="#DCE4EC", width=2)
    for i, key in enumerate(TENORS):
        y = 573 + i*43
        vals = (key[:-1]+"년", f"{pre[key]:.2f}", f"{op[key]:.2f}",
                f"{target[key]:.2f}", _bp(delta[key]), _bp(cumulative[key]))
        for j, (x, val) in enumerate(zip(cols, vals)):
            color = _direction(delta[key]) if j == 4 else (_direction(cumulative[key]) if j == 5 else INK)
            text(x, y, val, 26, color, j in (0,3,4,5), anchor="mm")
        if i < 3:
            d.line((68, y+21, 1212, y+21), fill="#E7EDF2", width=1)

    card((46, 758, 1234, 1168))
    text(72, 779, "운영일 기준 일별 금리 변화 (bp)", 31, bold=True)
    for i, key in enumerate(TENORS):
        x = 77 + i*220
        d.line((x, 843, x+36, 843), fill=SERIES[i], width=5)
        text(x+45, 843, key[:-1]+"년", 22, SERIES[i], True, anchor="lm")
    values = {key: [round((row[key]-op[key])*100, 1) for row in rows] for key in TENORS}
    extremes = [0.0] + [v for seq in values.values() for v in seq]
    lo, hi = min(extremes), max(extremes)
    step = max(5, int(math.ceil((hi-lo)/25.0))*5)
    lower, upper = math.floor(lo/step)*step, math.ceil(hi/step)*step
    if lower == upper:
        lower -= step
        upper += step
    x0, x1, y0, y1 = 145, 1175, 894, 1107
    def ycoord(v):
        return y1 - (v-lower)/(upper-lower)*(y1-y0)
    xs = [x0 + i*(x1-x0)/(len(rows)-1) for i in range(len(rows))]
    for tick in range(lower, upper+1, step):
        yy = ycoord(tick)
        d.line((x0, yy, x1, yy), fill="#94A3B8" if tick == 0 else "#E1E7EF", width=2 if tick == 0 else 1)
        text(x0-15, yy, f"{tick:+d}" if tick else "0", 20, MUTED, anchor="rm")
    d.line((xs[1], y0, xs[1], y1), fill="#CBD5E1", width=2)
    for i, (key, seq) in enumerate(values.items()):
        points = [(x, ycoord(v)) for x,v in zip(xs,seq)]
        d.line(points, fill=SERIES[i], width=4, joint="curve")
        for x,y in points:
            d.ellipse((x-4, y-4, x+4, y+4), fill=SERIES[i])
    for i,row in enumerate(rows):
        text(xs[i], 1132, row["date"][5:], 20, MUTED, i in (1,len(rows)-1), anchor="mm")

    text(52, 1190, "장단기 금리차 변화  |  운영일 대비", 24, MUTED, True)
    text(52, 1230, f"10년−2년  {_bp(delta['10y']-delta['2y'])}bp", 31, INK, True)
    text(666, 1230, f"30년−2년  {_bp(delta['30y']-delta['2y'])}bp", 31, INK, True)
    text(52, 1284, "판정: 장기 3개 만기 중 2개 이상 ±3bp. CMT는 공식 지표금리이며 거래소 종가가 아님.", 21, MUTED, width=1176)
    text(52, 1318, "출처: 미국 재무부 일별 수익률곡선  |  시장 금리 변화를 바이백 단독 인과효과로 보지 않음.", 21, MUTED, width=1176)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    img.save(destination, "PNG", optimize=True)
    return destination


def _chat_matches(configured, returned):
    if configured.lstrip("-").isdigit():
        return str(returned.get("id")) == configured
    return configured.startswith("@") and str(returned.get("username") or "").lower() == configured[1:].lower()


def _post(token, chat, text, photo):
    if photo is None:
        method = "sendMessage"
        data = urllib.parse.urlencode({"chat_id":chat, "text":text, "parse_mode":"HTML",
                                      "disable_web_page_preview":"true"}).encode()
        headers = {}
    else:
        method = "sendPhoto"
        boundary = "buyback" + secrets.token_hex(16)
        chunks = []
        for key, value in (("chat_id",chat), ("caption",text), ("parse_mode","HTML")):
            chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="buyback-rate-report.png"\r\nContent-Type: image/png\r\n\r\n'.encode())
        chunks.append(Path(photo).read_bytes())
        chunks.append(f'\r\n--{boundary}--\r\n'.encode())
        data = b"".join(chunks)
        headers = {"Content-Type":f"multipart/form-data; boundary={boundary}"}
    request = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}",
                                     data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode())
    except Exception as exc:
        # No token-bearing URLs in errors or logs; no text fallback after a request.
        raise RuntimeError("Telegram delivery unconfirmed: "+type(exc).__name__) from None


def deliver(token, chat, text, detail, photo_path, post=_post):
    requested = detail.get("mode") == MODE
    photo = Path(photo_path)
    can_send_photo = requested and photo.is_file() and photo.stat().st_size > 0
    # Conservative limit: preserve the entire existing HTML caption and source link.
    can_send_photo = can_send_photo and len(text.encode("utf-16-le"))//2 <= 1024
    if not can_send_photo:
        photo = None
    result = post(token, chat, text, photo)
    message = result.get("result") or {}
    mid = message.get("message_id")
    if (not result.get("ok") or not isinstance(mid,int) or mid <= 0
            or not _chat_matches(chat, message.get("chat") or {})
            or (photo is not None and not message.get("photo"))):
        raise RuntimeError("Telegram response missing message, image, or matching recipient")
    return {"message_id":mid, "chat_id_match":True,
            "delivery_format":"photo" if photo is not None else "text",
            "chart_fallback":bool(requested and photo is None)}


def main():
    PHOTO.unlink(missing_ok=True)
    if not DETAIL.is_file():
        return
    detail = json.loads(DETAIL.read_text(encoding="utf-8"))
    if detail.get("mode") != MODE:
        return
    render(detail, PHOTO)
    print("buyback_rate_chart=rendered "+PHOTO.name)


if __name__ == "__main__":
    main()
