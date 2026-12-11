#!/usr/bin/env python3
"""Wonyotti-only, deterministic mobile PNG reports with inline Telegram photos."""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import json
import math
import os
import pathlib
import re
import sys
import urllib.request
import uuid
from html.parser import HTMLParser
from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
PREFIX = "wonyotti_90d_report_"
MANIFEST = OUT / "wonyotti_90d_report_manifest.json"
RECEIPT = OUT / "wonyotti_90d_thesis_delivery_receipt.json"
W, H, M = 1080, 1900, 56
BG, INK, MUTED = "#F1F5F9", "#152B43", "#53687A"
NAVY, POS, NEG, NEUTRAL = "#193E63", "#087C69", "#C24142", "#B06B16"
FONTS = pathlib.Path("/usr/share/fonts/opentype/noto")
_FONT = {}


def font(size, bold=False):
    key = size, bold
    if key not in _FONT:
        path = FONTS / ("NotoSansCJK-Bold.ttc" if bold else "NotoSansCJK-Regular.ttc")
        if not path.exists():
            raise RuntimeError("Korean report font unavailable")
        _FONT[key] = ImageFont.truetype(str(path), size, index=1)
    return _FONT[key]


def finite(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def krw(value):
    if abs(value) >= 1e12:
        return f"{value / 1e12:+,.3f}조원"
    if abs(value) >= 1e8:
        return f"{value / 1e8:+,.1f}억원"
    if abs(value) >= 1e4:
        return f"{value / 1e4:+,.0f}만원"
    return f"{value:+,.0f}원"


def coin_krw(value):
    sign = "-" if value < 0 else ""
    won = abs(round(value))
    if won >= 10000:
        man = round(won / 10000)
        eok, man = divmod(man, 10000)
        return sign + (f"{eok:,}억 " if eok else "") + (f"{man:,}만원" if man or not eok else "원")
    return sign + f"{won:,}원"


def amount(value, unit, fx):
    if unit == "백만달러":
        return f"{value:+,.1f}백만달러" + (f" (약 {krw(value * 1e6 * fx)})" if fx else " (환율 미확인)")
    if unit == "달러":
        return f"{value:,.2f}달러" + (f" (약 {coin_krw(value * fx)})" if fx else " (환율 미확인)")
    if unit == "십억달러":
        return f"{value:,.1f}십억달러" + (f" (약 {krw(value * 1e9 * fx).lstrip('+')})" if fx else " (환율 미확인)")
    if unit == "%":
        return f"{value:+.2f}%"
    return f"{value:,.0f}{unit}"


class Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
    def handle_data(self, data):
        self.parts.append(data)


def plain(body):
    parser = Plain()
    parser.feed(body)
    return "".join(parser.parts)


def wrap(text, size, width, bold=False):
    f = font(size, bold)
    lines = []
    for line in str(text).splitlines():
        if not line.strip():
            continue
        rest = ""
        for word in line.split():
            trial = (rest + " " + word).strip()
            if f.getlength(trial) <= width:
                rest = trial
                continue
            if rest:
                lines.append(rest)
                rest = ""
            # Long identifiers still wrap without clipping.
            for ch in word:
                if rest and f.getlength(rest + ch) > width:
                    lines.append(rest)
                    rest = ch
                else:
                    rest += ch
        if rest:
            lines.append(rest)
    return lines or [""]


def verified_flow(flow, now):
    try:
        return bool(flow.get("five_day_complete") and flow.get("status") == "complete"
                    and 0 <= (now.date() - dt.date.fromisoformat(flow["date"])).days <= 4)
    except (KeyError, ValueError, TypeError):
        return False


def chart_specs(signals, old, new, now):
    axes = {s[0] for s in signals}
    crypto = new.get("crypto") or {}
    charts = []
    def add(title, unit, rows, note="", signed=True):
        values = [(str(label), float(value)) for label, value in rows if finite(value)]
        if values:
            charts.append({"title": title, "unit": unit, "rows": values, "note": note, "signed": signed})
    if "암호화폐" in axes:
        for coin in ("BTC", "ETH"):
            f = crypto.get(coin.lower() + "_etf") or {}
            if not verified_flow(f, now):
                continue
            correction = any(s[0]=="암호화폐" and s[1].startswith(coin+" ETF ") and "집계 정정" in s[1] for s in signals)
            before = ((old.get("crypto") or {}).get(coin.lower()+"_etf") or {})
            if correction and before.get("date")==f.get("date") and before.get("five_day_complete"):
                add(coin+" ETF 5거래일 순자금 · 정정", "백만달러",
                    [("정정 이전",before.get("five_day_usd_m")),("정정 이후",f.get("five_day_usd_m"))],
                    "동일 집계기간 / 신규 거래일 아님")
                add(coin+" ETF 일간 순자금 · 정정", "백만달러",
                    [("정정 이전",before.get("daily_usd_m")),("정정 이후",f.get("daily_usd_m"))],
                    "동일 거래일 확정 집계 수정")
            rows = []
            if f.get("previous_five_day_complete"):
                dates = f.get("previous_five_day_dates") or []
                if len(dates) == 5:
                    rows.append(("직전 " + dates[0][5:] + "~" + dates[-1][5:], f.get("previous_five_day_usd_m")))
            dates = f.get("five_day_dates") or []
            if len(dates) == 5:
                rows.append(("최근 " + dates[0][5:] + "~" + dates[-1][5:], f.get("five_day_usd_m")))
            if not correction:
                add(coin + " ETF 5거래일 순자금", "백만달러", rows, "같은 5거래일 단위 / Farside 집계")
            if any(s[0]=="암호화폐" and s[1].startswith(coin+" ETF ") and "전환" in s[1] for s in signals) and not correction:
                if __package__:
                    from .wonyotti_90d_thesis_watch import etf_window_change
                else:
                    from wonyotti_90d_thesis_watch import etf_window_change
                change=etf_window_change(f)
                if change:
                    add(coin+" ETF 합계 변화의 원인","백만달러",
                        [("구간에서 제외 "+change["removed_date"][5:],change["removed"]),("새로 반영 "+change["added_date"][5:],change["added"])],
                        "합계 증감 = 새로 반영 - 구간 제외 / "+change["basis"])
            history = f.get("daily_history") or []
            complete = [r for r in history if r.get("status") == "complete" and r.get("date") in dates]
            if len(complete) >= 2 and all(finite(r.get("total")) for r in complete):
                add(coin + " ETF 거래일별 순자금", "백만달러", [(r["date"][5:], r["total"]) for r in complete], "실제 집계행만 사용 / 누락·잠정 제외")
            elif finite(f.get("daily_usd_m")):
                add(coin + " ETF 최신 거래일", "백만달러", [(f["date"], f["daily_usd_m"])], "일간 금액 / 5거래일 합계와 별도")
        prices = crypto.get("prices") or {}
        add("현물 가격의 24시간 변화", "%", [(coin, row.get("change24")) for coin, row in prices.items() if row.get("verified")], "24시간 가격과 ETF 거래일 집계는 서로 다른 기간")
        btc = prices.get("BTC") or {}
        if btc.get("verified") and finite(btc.get("usd")):
            add("BTC 현물가격과 서한 추정 적정가", "달러", [("현재 가격", btc["usd"]), ("서한 적정가 (지지선 아님)", 85000.0)], "적정가 대비 차이일 뿐 미래가격 예측이 아님", False)
        if any("파생" in s[1] for s in signals):
            deriv = crypto.get("derivatives") or {}
            add("거래소 선물 미결제약정 금액", "십억달러", [(k, row["open_interest_value"] / 1e9) for k, row in deriv.items() if finite(row.get("open_interest_value")) and row["open_interest_value"] > 0], "Gate.io 선물 / 시장 전체가 아님", False)
    if "나스닥 할인율" in axes or any("미국 10년" in s[1] for s in signals):
        if (new.get("health") or {}).get("rates"):
            replays = [s for s in signals if s[0] == "나스닥 할인율" and "과거 누락 복구" in s[1]]
            replay_days = set()
            for signal in replays:
                replay_days.update(re.findall(r"\d{4}-\d{2}-\d{2}", signal[2]))
            for key, label in (("nominal10y", "명목"), ("real10y", "실질")):
                cur = (new.get("rates") or {}).get(key) or {}
                prev = (old.get("rates") or {}).get(key) or {}
                history = cur.get("history") or []
                if replay_days:
                    rows = [(r["date"], r["value"]) for r in history if r["date"] in replay_days]
                    title = "미국 10년 " + label + "금리 · 누락 복구"
                    note = "해당 과거 관측일 / 현재 전망과 구분 / " + str(cur.get("source") or "미국 재무부")
                else:
                    rows = [(r["date"], r["value"]) for r in history[-5:]]
                    if len(rows) < 2 and prev.get("date") and prev.get("date") != cur.get("date"):
                        rows.insert(0, (prev["date"], prev.get("value")))
                    if cur.get("date") and cur["date"] not in [r[0] for r in rows]:
                        rows.append((cur["date"],cur.get("value")))
                    title = "미국 10년 " + label + "금리"
                    note = "동일 만기·관측일 / " + str(cur.get("source") or "미국 재무부")
                add(title, "%", rows, note, False)
    if "NVIDIA 수요의 질" in axes:
        nv = new.get("nvidia_sec") or {}
        if nv.get("parsed_ok") and not nv.get("stale_due_to_error"):
            for label, key, prev, note in (("매출채권", "accounts_receivable_m", "accounts_receivable_prev_m", "직전 회계연도 말과 공시 기말 잔액"),
                                           ("분기 매출", "revenue_q_m", "revenue_q_prev_m", "동일 분기 전년 대비")):
                add("NVIDIA " + label, "백만달러", [("비교 공시치", nv.get(prev)), ("현재 공시치", nv.get(key))], note, False)
        e = new.get("nvidia_earnings") or {}
        if e.get("verified") and finite(e.get("revenue_b")):
            add("NVIDIA 최신 공식 실적발표", "십억달러", [(str(e.get("date")), e["revenue_b"])], "회사 실적발표 / 기존 10-Q와 별도", False)
    if axes & {"감시원천 이상", "감시원천 복구"}:
        a, b = old.get("health") or {}, new.get("health") or {}
        if a and b and set(a) == set(b) and all(isinstance(v, bool) for v in list(a.values()) + list(b.values())):
            add("원천 정상 수", "개", [("이전 실행", sum(a.values())), ("현재 실행", sum(b.values()))], f"총 {len(b)}개 원천 / 시장 상승·하락과 무관", False)
        elif b:
            add("현재 원천 상태", "개", [("정상", sum(v is True for v in b.values())), ("실패", sum(v is False for v in b.values()))], "실제 상태 수", False)
    return charts


class Report:
    def __init__(self, stamp, out, prefix):
        self.stamp, self.out, self.prefix = stamp, out, prefix
        self.pages, self.drawn_charts, self.drawn_lines = [], 0, 0
        self.start()
    def start(self):
        self.im = Image.new("RGB", (W, H), BG)
        self.d = ImageDraw.Draw(self.im)
        self.d.rectangle((0, 0, W, 144), fill=NAVY)
        self.text("워뇨띠 90일 서한 | 변곡 보고서", M, 24, 41, "#FFFFFF", True)
        self.text(self.stamp + " KST", M, 89, 29, "#DBE8F2")
        self.y = 168
    def text(self, value, x, y, size, fill=INK, bold=False):
        f = font(size, bold)
        box = self.d.textbbox((x, y), str(value), font=f, anchor="lt")
        if box[0] < 0 or box[2] > W - 22 or box[1] < 0 or box[3] > H - 18:
            raise RuntimeError("PNG layout overflow: " + str(value)[:50])
        self.d.text((x, y), str(value), font=f, fill=fill, anchor="lt")
    def finish(self):
        height = max(480, min(H, self.y + 104))
        self.d.line((M, height-82, W-M, height-82), fill="#B5C3D1", width=2)
        self.text(f"실제 확인자료 · 예측 보장 아님  |  {len(self.pages)+1}쪽", M, height-62, 28, MUTED)
        path = self.out / f"{self.prefix}{len(self.pages)+1:02d}.png"
        self.im.crop((0,0,W,height)).save(path, "PNG", optimize=True)
        with Image.open(path) as check:
            check.verify()
        if path.stat().st_size > 10_000_000:
            raise RuntimeError("PNG exceeds configured upload size")
        self.pages.append(path)
    def room(self, height):
        if height > H - 280:
            raise RuntimeError("PNG block cannot fit")
        if self.y + height > H - 108:
            self.finish()
            self.start()
    def paragraph(self, text, size=34, color=INK, bold=False):
        lines = wrap(text, size, W-2*M, bold)
        height = len(lines)*(size+14)+12
        if height <= H-280:
            self.room(height)
        for line in lines:
            self.room(size + 16)
            self.text(line, M, self.y, size, color, bold)
            self.y += size + 14
            self.drawn_lines += 1
        self.y += 12
    def line_card(self, spec):
        rows = spec["rows"]
        for first in range(0, len(rows), 5):
            part = rows[first:first+5]
            h = 388
            self.room(h)
            y = self.y
            self.d.rounded_rectangle((M-12,y,W-M+12,y+h-12),radius=20,fill="#FFFFFF",outline="#D6E0E8",width=2)
            self.text(spec["title"] + (" (계속)" if first else ""), M+12, y+17, 36, INK, True)
            self.text("단위: % | 실제 관측일 추세", M+12,y+66,27,MUTED)
            values = [v for _,v in rows]
            lo,hi = min(values),max(values)
            pad = max((hi-lo)*0.22,0.015)
            lo,hi = lo-pad,hi+pad
            left,right,top,bottom=M+115,W-M-65,y+125,y+260
            self.text(f"{hi:.2f}",M+9,top-12,25,MUTED)
            self.text(f"{lo:.2f}",M+9,bottom-12,25,MUTED)
            self.d.line((left,top,right,top),fill="#D6E0E8",width=2)
            self.d.line((left,bottom,right,bottom),fill="#D6E0E8",width=2)
            points=[]
            for i,(day,v) in enumerate(part):
                xx = left + int((right-left)*i/max(1,len(part)-1))
                yy = bottom - int((v-lo)/(hi-lo)*(bottom-top))
                points.append((xx,yy))
                label=f"{v:.2f}%"; fw=font(28,True).getlength(label)
                self.text(label,int(xx-fw/2),yy-40,28,NAVY,True)
                label=day[5:] if re.fullmatch(r"\d{4}-\d{2}-\d{2}",day) else day
                fw=font(27).getlength(label)
                self.text(label,int(xx-fw/2),bottom+19,27,MUTED)
            if len(points)>1:
                self.d.line(points,fill=NAVY,width=7,joint="curve")
            for x0,y0 in points:
                self.d.ellipse((x0-8,y0-8,x0+8,y0+8),fill=NAVY,outline="#FFFFFF",width=2)
            for i,line in enumerate(wrap(spec["note"],26,W-2*M-36)):
                if i>1: raise RuntimeError("Trend note exceeds block")
                self.text(line,M+14,y+318+i*30,26,MUTED)
            self.y += h+8
            self.drawn_charts += 1
    def card(self, spec, fx):
        title, unit, rows = spec["title"], spec["unit"], spec["rows"]
        if title.startswith("미국 10년") and len(rows)>=2:
            self.line_card(spec)
            return
        # Split long true series rather than compress text to unreadable sizes.
        for first in range(0, len(rows), 5):
            part = rows[first:first+5]
            h = 126 + 117*len(part) + 84
            self.room(h)
            y = self.y
            self.d.rounded_rectangle((M-12, y, W-M+12, y+h-12), radius=20, fill="#FFFFFF", outline="#D6E0E8", width=2)
            label = title + (" (계속)" if first else "")
            self.text(label, M+12, y+18, 37, INK, True)
            self.text("단위: " + unit + " | 0 기준 막대", M+12, y+71, 27, MUTED)
            top = y+118
            left, right = M+20, W-M-20
            signed = spec["signed"] or any(v < 0 for _, v in rows)
            zero = (left+right)//2 if signed else left
            scale = max([abs(v) for _,v in rows] + [1e-12])
            length = (right-left)/2 if signed else right-left
            for name, val in part:
                self.text(name, left, top, 30, MUTED, True)
                number = amount(val, unit, fx)
                for j,line in enumerate(wrap(number, 30, right-left)):
                    if j > 1:
                        raise RuntimeError("Value label too long")
                    self.text(line, left, top+35+j*34, 30, POS if signed and val > 0 else NEG if signed and val < 0 else NAVY, True)
                yy = top+101
                self.d.line((left, yy, right, yy), fill="#D6E0E8", width=4)
                self.d.line((zero, yy-14, zero, yy+11), fill="#60788C", width=3)
                endpoint = zero + int(val/scale * length)
                if val:
                    self.d.rounded_rectangle((min(zero, endpoint), yy-9, max(zero, endpoint), yy+9), radius=5, fill=POS if signed and val > 0 else NEG if signed and val < 0 else NAVY)
                top += 117
            for i,line in enumerate(wrap(spec["note"], 26, right-left)):
                if i > 1:
                    raise RuntimeError("Chart note exceeds block")
                self.text(line,left,top+6+i*32,26,MUTED)
            self.y += h+8
            self.drawn_charts += 1
    def flow(self, signal):
        labels = [("확인된 변화", signal[1]), ("자료·근거", signal[2]), ("영향 / 해석", signal[3]), ("다음 확인 조건", signal[4])]
        for i,(heading, value) in enumerate(labels):
            if i:
                self.paragraph("↓", 34, NAVY, True)
            self.paragraph(heading, 31, NAVY, True)
            self.paragraph(value, 34)
        self.drawn_charts += 1


def render(signals, old, new, now, fx, body, out=OUT, prefix=PREFIX):
    if not signals:
        raise ValueError("No event to render")
    out = pathlib.Path(out); out.mkdir(parents=True, exist_ok=True)
    for path in out.glob(prefix+"*.png"):
        path.unlink()
    rate = (fx or {}).get("rate")
    if not finite(rate) or not 800 <= rate <= 2500:
        rate = None
    report = Report(now.strftime("%Y-%m-%d %H:%M:%S"), out, prefix)
    lines = plain(body).splitlines()
    direction = next((x.strip("• ") for x in lines if "암호화폐 단기(" in x), None)
    report.paragraph(direction or signals[0][0] + " | " + signals[0][1], 47, NEUTRAL, True)
    charts = chart_specs(signals, old, new, now)
    if charts:
        first = charts[0]
        rows = first["rows"]
        if len(rows) >= 2 and ("5거래일 순자금" in first["title"] or "금리" in first["title"] or first["title"] in ("NVIDIA 매출채권", "NVIDIA 분기 매출", "원천 정상 수")):
            x, y = rows[0][1], rows[-1][1]
            report.paragraph(first["title"], 33, NAVY, True)
            report.paragraph(rows[0][0] + "  " + amount(x, first["unit"], rate) + " →", 38, INK, True)
            report.paragraph(rows[-1][0] + "  " + amount(y, first["unit"], rate), 43, POS if y>x else NEG if y<x else NAVY, True)
            report.paragraph("증감 " + (f"{y-x:+.2f}%p" if first["unit"] == "%" else amount(y-x, first["unit"], rate)), 34, POS if y>x else NEG if y<x else NAVY, True)
        for spec in charts:
            report.card(spec, rate)
    else:
        # No quantitative comparison exists. A real evidence/impact flow is
        # preferable to invented bars, rankings, probabilities or forecasts.
        report.flow(signals[0])
    if report.drawn_charts == 0:
        raise RuntimeError("PNG quality failure: missing data chart or evidence flow")
    report.paragraph("상세 근거 및 다음 확인", 42, NAVY, True)
    for line in lines:
        line = line.strip()
        if line and not line.startswith("워뇨띠 90일 서한") and not set(line) <= {"━"}:
            report.paragraph(line, 32, NAVY if line.startswith("[") else INK, line.startswith("["))
    # Keep signal-specific causal explanations even if the old HTML omitted them.
    for i,signal in enumerate(signals,1):
        report.paragraph(f"사건 {i} 영향: {signal[3]}", 32)
        report.paragraph(f"사건 {i} 다음 확인: {signal[4]}", 32)
    report.finish()
    if len(report.pages) > 10:
        raise RuntimeError("PNG page limit exceeded: do not acknowledge unsent event")
    pages = []
    for p in report.pages:
        with Image.open(p) as im:
            width,height=im.size
        pages.append({"name":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"width":width,"height":height})
    sources=list(dict.fromkeys(s[5] for s in signals if s[5] and str(s[5]).startswith(("https://","http://"))))
    if any(spec["title"].startswith("미국 10년") for spec in charts):
        sources=list(dict.fromkeys(sources+["https://fred.stlouisfed.org/series/DGS10","https://fred.stlouisfed.org/series/DFII10"]))
    manifest = {"pages": pages,
                "charts": charts, "chart_count":report.drawn_charts,"text_lines":report.drawn_lines,
                "sources":sources,
                "fx":fx, "observed_at":now.isoformat(), "quality":"pass"}
    (out / (prefix+"manifest.json")).write_text(json.dumps(manifest, ensure_ascii=False,indent=2),encoding="utf-8")
    return manifest


def send_report(manifest_path=MANIFEST):
    m = json.loads(pathlib.Path(manifest_path).read_text(encoding="utf-8"))
    if m.get("quality") != "pass" or not 1 <= len(m["pages"]) <= 10:
        raise RuntimeError("PNG quality gate failed")
    paths = []
    for page in m["pages"]:
        p = OUT / pathlib.Path(page["name"]).name
        data = p.read_bytes()
        if hashlib.sha256(data).hexdigest() != page["sha256"]:
            raise RuntimeError("PNG hash mismatch")
        with Image.open(p) as im:
            if im.format != "PNG" or im.size != (page["width"],page["height"]) or im.width != W or not 480 <= im.height <= H:
                raise RuntimeError("Invalid PNG size or format")
            if len(data) > 10_000_000 or im.width + im.height > 10_000 or max(im.size) > 20 * min(im.size):
                raise RuntimeError("PNG exceeds Telegram photo limits")
            im.verify()
        paths.append((p, data))
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    chat = os.environ["TELEGRAM_CHAT_ID"].strip()
    links = " ".join(f'<a href="{html.escape(url, quote=True)}">원문 {i}</a>' for i,url in enumerate(m["sources"],1))
    caption = "워뇨띠 90일 서한 · 데이터 시각화 보고서\n" + m["observed_at"] + ("\n"+links if links else "")
    boundary = "----Wonyotti"+uuid.uuid4().hex
    parts = []
    def field(name,value):
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    def file(name,p,data):
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{p.name}\"\r\nContent-Type: image/png\r\n\r\n".encode()+data+b"\r\n")
    field("chat_id",chat)
    if len(paths)==1:
        method = "sendPhoto"
        field("caption",caption); field("parse_mode","HTML")
        file("photo",*paths[0])
    else:
        method = "sendMediaGroup"
        media = []
        for i,(p,data) in enumerate(paths):
            name = "report"+str(i)
            row = {"type":"photo","media":"attach://"+name,"caption":caption if i==0 else f"워뇨띠 보고서 {i+1}/{len(paths)}"}
            if i==0: row["parse_mode"]="HTML"
            media.append(row); file(name,p,data)
        field("media",json.dumps(media,ensure_ascii=False))
    parts.append(f"--{boundary}--\r\n".encode())
    req=urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}",data=b"".join(parts),
                               headers={"Content-Type":"multipart/form-data; boundary="+boundary},method="POST")
    # One request, no automatic retry after ambiguous I/O.
    with urllib.request.urlopen(req,timeout=60) as response:
        result=json.loads(response.read().decode("utf-8"))
    messages=result.get("result")
    if isinstance(messages,dict): messages=[messages]
    if not result.get("ok") or not isinstance(messages,list) or len(messages)!=len(paths):
        raise RuntimeError("PNG delivery response incomplete; keep unconfirmed")
    ids=[]
    for item in messages:
        if not isinstance(item,dict):
            raise RuntimeError("Malformed photo response; keep unconfirmed")
        mid=item.get("message_id"); photos=item.get("photo"); target=item.get("chat") or {}
        correct_chat=(str(target.get("id"))==chat if chat.lstrip("-").isdigit() else str(target.get("username") or "").lower()==chat.lstrip("@").lower())
        # Telegram recompresses/resizes photos. Check returned photo objects,
        # not the original PNG filename or the server-side image hash.
        valid_photo=(isinstance(photos,list) and any(
            isinstance(size,dict) and isinstance(size.get("file_id"),str) and bool(size["file_id"])
            and type(size.get("width")) is int and size["width"]>0
            and type(size.get("height")) is int and size["height"]>0
            for size in photos))
        if type(mid) is not int or mid<=0 or mid in ids or not correct_chat or not valid_photo or item.get("document"):
            raise RuntimeError("Photo delivery receipt mismatch; keep unconfirmed")
        ids.append(mid)
    RECEIPT.write_text(json.dumps({"message_ids":ids,"png_sha256":[p["sha256"] for p in m["pages"]],"expected_count":len(paths),"media_type":"photo"},ensure_ascii=False),encoding="utf-8")
    print(f"telegram_png_delivery_confirmed=true media_type=photo messages={len(ids)} ids={ids}")


if __name__ == "__main__":
    if sys.argv[1:] == ["send"]:
        send_report()
    else:
        raise SystemExit("usage: wonyotti_90d_report.py send")
