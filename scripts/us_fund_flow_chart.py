#!/usr/bin/env python3
"""Render validated US fund-flow observations; never infer missing data."""
import argparse
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont

SPECS = {
    "combined": ("ICI", "미국 국내주식형 순유입", "주간 순유입 · 추정 ETF + 장기펀드", "value_bn"),
    "mmf": ("ICI", "미국 MMF 잔액", "잔액 (단기 국채 등에 투자하는 현금성 펀드)", "change_bn"),
    "margin": ("FINRA", "FINRA 마진부채", "월간 잔액 (증권사에서 빌린 투자자금)", "change_bn"),
}

DIRECTION_NOTES = {
    "mmf": (
        "(늘면 현금 선호로 주식 매수세에 부담이 될 수 있어요.\n"
        " 줄면 그 돈이 주식으로 옮겨갈 경우 매수세에 힘이 돼요.)"
    ),
    "margin": (
        "(늘면 주식 매수가 늘 수 있고, 주가 급락 때 강제 매도 위험도 커져요.\n"
        " 줄면 빚을 갚기 위한 주식 매도가 단기 부담일 수 있어요.)"
    ),
}

CONTEXT_SPECS = {
    "household_withdrawals": (
        "JPMorganChase Institute", "Chase 고객 투자자산 인출",
        ("withdrawers_all_pct", "withdrawers_top10_pct",
         "withdrawers_below_median_pct", "spending_funded_pct"),
    ),
    "household_balance_sheet": (
        "Federal Reserve Z.1", "미국 가계·비영리 주식 노출",
        ("equities_trillion", "financial_assets_trillion", "total_assets_trillion",
         "net_worth_trillion", "equities_share_total_assets_pct",
         "equities_share_financial_assets_pct"),
    ),
}

CONTEXT_NOTES = {
    "household_withdrawals": (
        "인출 비율 상승은 투자자산을 꺼내 쓰는 가구가 늘었다는 신호일 수 있어 주식 매도 압력이 될 수 있음.\n"
        "하락은 인출 의존이 줄었을 가능성이지 주식 순유입을 뜻하지 않음. 실제 매매는 이 지표로 확인 불가."
    ),
    "household_balance_sheet": (
        "주식 비중 상승은 가계 자산이 주가 변화에 더 민감해졌다는 뜻일 수 있음.\n"
        "하락은 주가 하락·매매 등 여러 원인일 수 있어, 이 잔액만으로 매매 방향을 판정하지 않음."
    ),
}


def validate(data, status_bytes, state, expected_run):
    if data.get("schema") != "us-fund-flow-chart-v1" or not expected_run or data.get("run_id") != expected_run:
        raise ValueError("chart execution identity mismatch")
    if data.get("status_sha256") != hashlib.sha256(status_bytes).hexdigest():
        raise ValueError("chart does not match current source status")
    status = status_bytes.decode("utf-8")
    fx = data.get("fx")
    if not isinstance(fx, dict) or not isinstance(fx.get("usdkrw"), (int, float)):
        raise ValueError("verified ECOS exchange rate missing")
    rate = float(fx["usdkrw"])
    if not math.isfinite(rate) or not 500 <= rate <= 3000 or not re.fullmatch(r"\d{8}", str(fx.get("date", ""))):
        raise ValueError("invalid ECOS exchange rate")
    match = re.search(r"^- USD/KRW:\s*([\d.]+)\s*\((\d{8})\)\s*$", status, re.M)
    if not match or float(match.group(1)) != rate or match.group(2) != fx["date"]:
        raise ValueError("chart and source status exchange rate mismatch")
    checked = datetime.fromisoformat(data["checked_at_kst"])
    if checked.utcoffset() is None or checked.utcoffset().total_seconds() != 9 * 3600:
        raise ValueError("missing Korea collection timestamp")

    verified = {}
    for kind, (source, _, _, _) in SPECS.items():
        item = (data.get("sources") or {}).get(kind)
        if not item:
            continue
        entry = (state.get("values") or {}).get(f"{source}|{kind}") or {}
        fingerprint = item.get("fingerprint") or ""
        # Unchanged status reports and factual reports alike may display only
        # the same period and fingerprint as the acknowledged, saved report.
        if (item.get("source") != source or item.get("period") != entry.get("period")
                or fingerprint != entry.get("fingerprint") or not re.fullmatch(r"[0-9a-f]{64}", fingerprint)):
            continue
        status_line = f"- {source} {kind} | {item['period']} | {fingerprint[:12]}"
        if status_line not in status.splitlines():
            raise ValueError("chart source does not match current status")
        raw = item.get("observations") or []
        if not isinstance(raw, list) or len(raw) > 8:
            raise ValueError("invalid chart history")
        observations = []
        for point in raw:
            if not isinstance(point, dict) or not isinstance(point.get("value_bn"), (int, float)):
                raise ValueError("missing chart value")
            value = float(point["value_bn"])
            observed = datetime.strptime(point["date"], "%Y-%m-%d").date()
            if not math.isfinite(value) or (kind != "combined" and value <= 0):
                raise ValueError("invalid chart value")
            if observations and observed <= observations[-1][0]:
                raise ValueError("duplicate or unordered chart dates")
            observations.append((observed, value))
        period = item["period"]
        fmt = "%b-%y" if kind == "margin" and re.fullmatch(r"[A-Za-z]{3}-\d{2}", period) else "%B %d, %Y"
        try:
            period_date = datetime.strptime(period, fmt).date()
        except ValueError:
            # Other FINRA month spellings can be parsed, but never guessed.
            parsed = None
            if kind == "margin":
                for form in ("%b %Y", "%B %Y", "%m/%Y", "%Y-%m"):
                    try:
                        parsed = datetime.strptime(period, form).date()
                        break
                    except ValueError:
                        pass
            if parsed is None:
                raise ValueError("unknown source period")
            period_date = parsed
        if observations and observations[-1][0] != period_date:
            raise ValueError("chart series does not end at source period")
        metrics = entry.get("metrics") or {}
        metric_key, horizon_field = {
            "combined": ("domestic", "domestic_flow_horizons"),
            "mmf": ("assets_bn", "asset_balance_horizons"),
            "margin": ("margin_debt_bn", "margin_debt_horizons"),
        }[kind]
        last = metrics.get(metric_key)
        if observations and (not isinstance(last, (int, float)) or abs(observations[-1][1] - last) > (0.01 if kind == "mmf" else 0.0001)):
            raise ValueError("chart latest value differs from acknowledged data")
        if (item.get("horizons") or {}) != (metrics.get(horizon_field) or {}):
            raise ValueError("chart horizon differs from acknowledged data")
        verified[kind] = {"period": period, "observations": observations,
                          "horizons": item.get("horizons") or {}}
    verified_context = {}
    for kind, (source, _, metric_keys) in CONTEXT_SPECS.items():
        item = (data.get("context_sources") or {}).get(kind)
        if not item:
            continue
        entry = (state.get("values") or {}).get(f"{source}|{kind}") or {}
        fingerprint = item.get("fingerprint") or ""
        if (item.get("source") != source or item.get("kind") != kind
                or item.get("period") != entry.get("period")
                or fingerprint != entry.get("fingerprint")
                or not re.fullmatch(r"[0-9a-f]{64}", fingerprint)):
            continue
        status_line = f"- {source} {kind} | {item['period']} | {fingerprint[:12]}"
        if status_line not in status.splitlines():
            raise ValueError("chart context source does not match current status")
        metrics = item.get("metrics")
        saved_metrics = entry.get("metrics")
        if not isinstance(metrics, dict) or not isinstance(saved_metrics, dict):
            continue
        if any(key not in metrics or key not in saved_metrics for key in metric_keys):
            continue
        if any(metrics[key] != saved_metrics[key] for key in metric_keys):
            continue
        if any(not isinstance(metrics[key], (int, float))
               or not math.isfinite(float(metrics[key])) or metrics[key] < 0
               for key in metric_keys):
            raise ValueError("invalid verified household context metric")
        if kind == "household_withdrawals":
            if any(metrics[key] > 100 for key in metric_keys):
                raise ValueError("JPM household withdrawal percentage outside 0-100")
        else:
            if not re.fullmatch(r"\d{4}:Q[1-4]", str(item.get("period", ""))):
                raise ValueError("unknown Federal Reserve Z.1 quarter")
            if any(metrics[key] > 100 for key in metric_keys[-2:]):
                raise ValueError("Federal Reserve Z.1 equity ratio outside 0-100")
        verified_context[kind] = {
            "source": source, "period": item["period"], "url": item.get("url"),
            "fingerprint": fingerprint,
            "metrics": {key: metrics[key] for key in metric_keys},
        }
    return rate, fx["date"], checked, verified, verified_context


def _fonts():
    candidates = [
        ("/usr/share/fonts/truetype/nanum/NanumGothic.ttf", "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
        ("C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/malgunbd.ttf"),
    ]
    for regular, bold in candidates:
        if Path(regular).exists() and Path(bold).exists():
            return regular, bold
    raise RuntimeError("Korean font not installed; image withheld")


def _source_error_labels(status_bytes):
    errors = []
    for line in status_bytes.decode("utf-8").splitlines():
        if line.startswith("- error:"):
            label = line[len("- error:"):].split(":", 1)[0].strip()
            if label and label not in errors:
                errors.append(label)
    return errors


def _source_notice(status_bytes):
    errors = _source_error_labels(status_bytes)
    if not errors:
        if re.search(rb"^- parsed sources:\s*[1-9]\d*\s*$", status_bytes, re.M):
            return "이번 조회 오류 없음 · 확인된 기준일별 수치는 카드에 표시"
        return "원천 확인 대기 · 검증된 시계열 없음"
    return "원천 확인 대기: " + " · ".join(errors)


def _wrap_text_by_width(draw, text, font, max_width):
    lines, current = [], ""
    for word in text.split():
        candidate = word if not current else f"{current} {word}"
        if current and draw.textlength(candidate, font=font) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return "\n".join(lines)


def _won_label(value_bn, rate, *, signed=False):
    """Format a USD-billion observation as a reference KRW-trillion amount."""
    value = value_bn * rate / 1000
    if abs(value) < 0.05 and value != 0:
        return ("+" if value > 0 else "-") + "0.1조 미만" if signed else "0.1조 미만"
    if value == 0:
        return "0.0조"
    return f"{value:+,.1f}조" if signed else f"{value:,.1f}조"


def recent_comparison(kind, item, state):
    """Compare adjacent verified observations, retaining their actual dates.

    For combined flows the difference is between two weekly flow estimates.
    For MMF and margin it is a change in the outstanding balance.
    """
    if not item or len(item.get("observations") or []) < 2:
        return None
    (prior_date, prior), (last_date, last) = item["observations"][-2:]
    if kind == "margin":
        months = (last_date.year - prior_date.year) * 12 + last_date.month - prior_date.month
        if months != 1:
            return None
    elif not 5 <= (last_date - prior_date).days <= 9:
        return None
    source = SPECS[kind][0]
    metrics = ((state.get("values") or {}).get(f"{source}|{kind}") or {}).get("metrics") or {}
    expected_key = {"mmf": "weekly_change_bn", "margin": "margin_debt_mom_bn"}.get(kind)
    delta = last - prior
    if expected_key:
        expected = metrics.get(expected_key)
        tolerance = 0.06 if kind == "mmf" else 0.001
        if (type(expected) not in (int, float) or not math.isfinite(expected)
                or abs(delta - expected) > tolerance):
            return None
    direction = 1 if delta > 0 else -1 if delta < 0 else 0
    if kind == "combined":
        if last < 0 and prior >= 0:
            label = "↓ 순유출 전환"
        elif last > 0 and prior <= 0:
            label = "↑ 순유입 전환"
        elif direction == 0:
            label = "→ 주간값 동일"
        elif last < 0:
            label = "↑ 순유출 축소" if direction > 0 else "↓ 순유출 확대"
        elif last > 0:
            label = "↑ 순유입 확대" if direction > 0 else "↓ 순유입 축소"
        else:
            label = "↑ 순유입 0" if direction > 0 else "↓ 순유입 0"
        impact = ("주식형 수급에 부담 가능" if last < 0 else
                  "주식형 수급에 우호적일 수 있음" if last > 0 else "주식형 순유입 중립")
    else:
        label = {1: "↑ 잔액 증가", -1: "↓ 잔액 감소", 0: "→ 잔액 동일"}[direction]
        if kind == "mmf":
            impact = {1: "현금성 선호 가능 · 이동 미확인", -1: "주식으로 이동했는지 미확인", 0: "잔액 변화 없음"}[direction]
        else:
            impact = {1: "차입 확대 · 강제매도 위험 주의", -1: "차입 축소 · 강제매도 위험 완화 가능", 0: "차입 잔액 변화 없음"}[direction]
    return {"prior_date": prior_date, "last_date": last_date, "prior": prior, "last": last,
            "delta": delta, "direction": direction, "label": label, "impact": impact}


def _fit_font(draw, text, make_font, size, width, *, strong=False, minimum=16):
    while size >= minimum:
        candidate = make_font(size, strong)
        if draw.textlength(text, font=candidate) <= width:
            return candidate
        size -= 1
    raise ValueError("Chart label exceeds allocated width")


PAGE_SIZE = (1024, 1280)
INK, MUTED, NAVY = "#102840", "#384f66", "#102841"
BLUE, DOWN, GREEN = "#125ca5", "#a14311", "#00745f"
PALE, GRID = "#edf3f9", "#cedbe7"


def page_paths(output_dir):
    return tuple(output_dir / f"us_fund_flow_chart_{i}.png" for i in range(1, 4))


def _adjacent(kind, a, b):
    if kind == "margin":
        return (b.year - a.year) * 12 + b.month - a.month == 1
    return 5 <= (b - a).days <= 9


def _money(value, rate, signed=False, digits=2):
    usd = format(value * 10, ("+" if signed else "") + f",.{digits}f")
    return f"{usd}억달러 (약 {_won_label(value, rate, signed=signed)}원)"


def _short_date(kind, date):
    return date.strftime("%y.%m" if kind == "margin" else "%m/%d")


class _Page:
    def __init__(self, number, title, checked, rate, fx_date):
        self.image = Image.new("RGB", PAGE_SIZE, PALE)
        self.d = ImageDraw.Draw(self.image)
        self.rate = rate
        regular, bold = _fonts()
        self.font = lambda size, strong=False: ImageFont.truetype(bold if strong else regular, size)
        self.d.rectangle((0, 0, 1024, 131), fill=NAVY)
        self.label(37, 43, title, 45, 820, "white")
        self.label(985, 43, f"{number} / 3", 30, 110, "#b4e5fe", "rm")
        day = datetime.strptime(fx_date, "%Y%m%d")
        self.label(38, 99, f"조회 {checked:%Y.%m.%d %H:%M} KST   ·   ECOS {day:%Y.%m.%d}   1달러 = {rate:,.2f}원",
                   27, 948, "#e0ecfa")

    def label(self, x, y, text, size, width, color=INK, anchor="lm", strong=True):
        f = _fit_font(self.d, text, self.font, size, width, strong=strong, minimum=22)
        left, top, right, bottom = self.d.textbbox((x, y), text, font=f, anchor=anchor)
        if left < 0 or right > self.image.width or top < 0 or bottom > self.image.height:
            raise ValueError("Chart text outside page")
        self.d.text((x, y), text, font=f, fill=color, anchor=anchor)

    def card(self, top, height):
        self.d.rounded_rectangle((21, top, 1003, top + height), 22, fill="white")

    def series(self, kind, points, top, height):
        """Plot confirmed observations only. Bars start at zero. Balance axes are zoomed."""
        signed = kind == "combined"
        points = points[-6:]
        amounts = [v * self.rate / 1000 for _, v in points]
        low, high = min(amounts), max(amounts)
        if signed:
            low, high = min(0, low), max(0, high)
        if high == low:
            low, high = low - 1, high + 1
        scale = lambda v: round(top + (high - v) * height / (high - low))
        pitch = 956 / len(points)
        for y in [top, top + height // 2, top + height]:
            self.d.line((51, y, 973, y), GRID, 2)
        if signed:
            self.d.line((51, scale(0), 973, scale(0)), "#688098", 3)
        coords = [(round(34 + (i + 0.5) * pitch), scale(v)) for i, v in enumerate(amounts)]
        if not signed:
            for i in range(1, len(points)):
                if _adjacent(kind, points[i-1][0], points[i][0]):
                    self.d.line((coords[i-1], coords[i]), BLUE, 6)
        for i, ((day, v), (x, y)) in enumerate(zip(points, coords)):
            color = (GREEN if v > 0 else "#b43d49" if v < 0 else MUTED) if signed else BLUE
            if signed:
                baseline = scale(0)
                if y != baseline:
                    self.d.rectangle((x-32, min(y, baseline), x+32, max(y, baseline)), color)
            else:
                self.d.ellipse((x-9, y-9, x+9, y+9), fill=BLUE)
            # A fixed row keeps balance labels clear of steep neighbouring segments.
            label_y = (y + (25 if v < 0 else -29)) if signed else top - 34
            self.label(x, label_y, _won_label(v, self.rate, signed=signed),
                       29, pitch-12, color, "mm")
            self.label(x, top + height + (70 if signed else 33), _short_date(kind, day),
                       27, pitch-5, MUTED, "mm")

    def horizons(self, kind, item, y):
        for i, key in enumerate(("m1", "m3")):
            h = item["horizons"].get(key) or {}
            value = h.get(SPECS[kind][-1])
            start = h.get("start_week_ended") or h.get("anchor_date") or h.get("anchor_period")
            end = h.get("end_week_ended") or h.get("end_date") or h.get("end_period")
            heading = ("1개월" if i == 0 else "3개월") + (" 합계" if kind == "combined" else " 차이")
            valid = type(value) in (float, int) and math.isfinite(value)
            if valid and start and end:
                heading += f"   {start} → {end}"
            amount = _money(value, self.rate, True, 1) if valid else "확인 불가"
            if not valid and h.get("reason") == "weekly_history_does_not_cover_target_window":
                amount += " (주간 자료 부족)"
            self.label(51, y + 45*i, heading, 26, 454, MUTED)
            self.label(972, y + 45*i, amount, 29, 455, INK if valid else DOWN, "rm")

    def overview(self, values, state, errors):
        for i, (kind, name) in enumerate(zip(SPECS, ("주식형 순유입", "MMF 잔액", "마진부채"))):
            y = 149 + i*176
            self.card(y, 162)
            self.label(51, y+34, name, 32, 260)
            comp = recent_comparison(kind, values.get(kind), state)
            if not comp:
                self.label(51, y+98, "최근 변화 확인 불가 · 연속 자료 또는 검산값 부족", 30, 920, MUTED)
                continue
            color = {1: BLUE, 0: MUTED, -1: DOWN}[comp["direction"]]
            self.label(347, y+34, comp["label"], 32, 310, color)
            frequency = "월간" if kind == "margin" else "주간"
            period = " → ".join(_short_date(kind, comp[k]) for k in ("prior_date", "last_date"))
            self.label(972, y+34, f"{frequency}   {period}", 27, 300, MUTED, "rm")
            pair = " → ".join(_won_label(comp[k], self.rate, signed=kind == "combined")
                              for k in ("prior", "last"))
            self.label(51, y+86, pair, 42, 618)
            delta = _won_label(comp["delta"], self.rate, signed=True)
            self.label(972, y+86, f"차이 {delta}", 35, 284, color, "rm")
            self.label(52, y+133, comp["impact"], 27, 916, MUTED)
        self.card(679, 519)
        self.label(51, 719, "미국 국내주식형 순유입", 34, 450)
        item = values.get("combined")
        if item and item["observations"]:
            points = item["observations"]
            date, last = points[-1]
            self.label(972, 719, _money(last, self.rate, True), 30, 457, INK, "rm")
            self.label(51, 770, f"ICI  {date}   ·   ETF + 장기펀드 추정   ·   주간 순유입 (조원)   ·   0 기준", 26, 921, MUTED)
            self.series("combined", points, 845, 149)
            self.horizons("combined", item, 1113)
        else:
            self.label(51, 843, "이번 조회에서 확인 불가", 32, 919, MUTED)
        text = f"원천 {len(errors)}건 확인 대기 · 3장 참고" if errors else "각 지표의 기준일 확인"
        self.label(41, 1236, text, 27, 449, DOWN if errors else MUTED)
        self.label(980, 1236, "원화는 같은 환율로 환산한 참고액", 26, 472, MUTED, "rm")

    def balances(self, values):
        for kind, y in (("mmf", 149), ("margin", 696)):
            self.card(y, 533)
            item = values.get(kind)
            source, title, subtitle, _ = SPECS[kind]
            self.label(51, y+40, title, 35, 361)
            self.label(51, y+90, subtitle, 27, 570, MUTED)
            if not item or not item["observations"]:
                self.label(51, y+203, "이번 조회에서 잔액 확인 불가", 33, 915, MUTED)
                continue
            points = item["observations"]
            date, last = points[-1]
            label = date.strftime("%Y.%m" if kind == "margin" else "%Y.%m.%d")
            self.label(972, y+40, _money(last, self.rate), 31, 542, INK, "rm")
            self.label(972, y+90, f"{source}   {label}", 27, 326, MUTED, "rm")
            self.series(kind, points, y+163, 96)
            self.horizons(kind, item, y+343)
            self.d.rounded_rectangle((40, y+420, 984, y+517), 12, fill=PALE)
            for i, line in enumerate(DIRECTION_NOTES[kind].splitlines()):
                self.label(54, y+447+i*41, line, 27, 916, INK)
        self.label(512, 1252, "단위 조원 · 잔액 축 확대 · 잔액 변화만으로 주식 매매를 알 수 없습니다.", 25, 963, MUTED, "mm")

    def context(self, items, status_bytes):
        for kind, top, height in (("household_withdrawals", 149, 433),
                                  ("household_balance_sheet", 598, 461)):
            self.card(top, height)
            source, title, keys = CONTEXT_SPECS[kind]
            self.label(51, top+40, title, 35, 630)
            item = items.get(kind)
            if not item:
                self.label(51, top+180, "이번 조회에서 확인 불가", 32, 900, MUTED)
                continue
            self.label(972, top+40, item["period"], 26, 337, MUTED, "rm")
            withdrawal = kind == "household_withdrawals"
            units = "순인출 고객 비율" if withdrawal else "자산 잔액"
            ceiling = 25 if withdrawal else 250
            vals = [item["metrics"][k] for k in keys]
            count = 3 if withdrawal else 4
            ceiling *= max(1, math.ceil(max(vals[:count])/ceiling))
            unit = "%" if withdrawal else "조달러"
            self.label(51, top+91, f"{source}   ·   {units}   ·   막대 기준 0~{ceiling}{unit}", 26, 918, MUTED)
            labels = (("전체 고객", "소득 상위 10%", "중위소득 미만") if withdrawal else
                      ("직접·간접 주식", "금융자산", "총자산", "순자산"))
            for i, name in enumerate(labels):
                y = top + 151 + i*(58 if withdrawal else 53)
                self.label(51, y, name, 28, 219)
                val = vals[i]
                span = 549 if withdrawal else 257
                self.d.rounded_rectangle((287, y-14, 287+span, y+14), 7, fill="#e2eaf4")
                length = round(span * val/ceiling)
                if length:
                    self.d.rounded_rectangle((287, y-14, 287+length, y+14), 7,
                                             fill=GREEN if not withdrawal and not i else BLUE)
                value = f"{val:.1f}%" if withdrawal else f"{val:,.4f}조달러 (약 {val*self.rate:,.1f}조원)"
                self.label(972, y, value, 30 if withdrawal else 26, 660-span, INK, "rm")
            if withdrawal:
                self.label(51, top+337, f"소비액 중 투자자산 인출로 충당한 비율   {vals[3]:.1f}%", 30, 914, BLUE)
                self.label(51, top+393, "Chase 활성 고객 표본입니다. 인출이 주식 매도를 뜻하지는 않습니다.", 26, 918, MUTED)
            else:
                self.label(51, top+370, f"주식 비중    총자산의 {vals[4]:.1f}%   ·   금융자산의 {vals[5]:.1f}%", 30, 911, GREEN)
                self.label(51, top+421, "주식 비중이 클수록 주가 변동이 가계 자산에 미치는 영향이 큽니다.", 26, 920, MUTED)
        self.label(42, 1098, "가계 자료는 시점별 현황입니다. 전기 대비 증감은 확인하지 못했습니다.", 26, 940)
        text = _source_notice(status_bytes)
        for size in range(27, 21, -1):
            lines = _wrap_text_by_width(self.d, text, self.font(size, True), 935).splitlines()
            if len(lines) <= 4:
                break
        if len(lines) > 4:
            raise ValueError("Source warnings exceed page space")
        for i, line in enumerate(lines):
            self.label(43, 1143+i*37, line, size, 936, DOWN if _source_error_labels(status_bytes) else MUTED)


def render(data, status_bytes, state, expected_run, output_dir):
    rate, fx_date, checked, values, context = validate(data, status_bytes, state, expected_run)
    titles = ("미국 증시 자금흐름", "MMF와 마진부채 추세", "가계 자산과 인출 현황")
    pages = [_Page(i, t, checked, rate, fx_date) for i, t in enumerate(titles, 1)]
    pages[0].overview(values, state, _source_error_labels(status_bytes))
    pages[1].balances(values)
    pages[2].context(context, status_bytes)
    # The existing workflow archives this lossless contact sheet. Only individual
    # pages are uploaded to Telegram, in a single album after parent validation.
    output_dir.mkdir(parents=True, exist_ok=True)
    archive = Image.new("RGB", (PAGE_SIZE[0], len(pages)*PAGE_SIZE[1]))
    for i, (page, path) in enumerate(zip(pages, page_paths(output_dir))):
        page.image.save(path, format="PNG")
        archive.paste(page.image, (0, i*PAGE_SIZE[1]))
    path = output_dir / "us_fund_flow_chart.png"
    archive.save(path, format="PNG")
    return path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path("out/us_fund_flow_chart_data.json"))
    parser.add_argument("--status", type=Path, default=Path("out/us_fund_flow_status.md"))
    parser.add_argument("--state", type=Path, default=Path("data/us_fund_flow_state.json"))
    parser.add_argument("--output", type=Path, default=Path("out"))
    args = parser.parse_args()
    path = render(json.loads(args.data.read_text(encoding="utf-8")), args.status.read_bytes(),
                  json.loads(args.state.read_text(encoding="utf-8")), os.getenv("GITHUB_RUN_ID"), args.output)
    print(f"us_fund_flow_chart_rendered=true path={path}")


if __name__ == "__main__":
    main()
