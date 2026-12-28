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
    if not _adjacent(kind, prior_date, last_date):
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


WIDTH = 1080
INK, MUTED, NAVY = "#102840", "#39526b", "#0e2843"
BLUE, DOWN, GREEN = "#135fa9", "#a14311", "#00745f"
PALE, GRID = "#edf3f9", "#d5e0eb"


def _adjacent(kind, a, b):
    if kind == "margin":
        return (b.year - a.year) * 12 + b.month - a.month == 1
    return 5 <= (b - a).days <= 9


def _money(value, rate, signed=False, digits=2):
    usd = format(value * 10, ("+" if signed else "") + f",.{digits}f")
    return f"{usd}억달러 (약 {_won_label(value, rate, signed=signed)}원)"


def _short_date(kind, date):
    return date.strftime("%y.%m" if kind == "margin" else "%m/%d")


class _Report:
    """One full-width chart per series, with the comparison inside its own panel."""
    def __init__(self, checked, rate, fx_date):
        self.image = Image.new("RGB", (WIDTH, 3000), PALE)
        self.d = ImageDraw.Draw(self.image)
        self.rate = rate
        regular, bold = _fonts()
        self.font = lambda size, strong=False: ImageFont.truetype(bold if strong else regular, size)
        self.d.rectangle((0, 0, WIDTH, 123), fill=NAVY)
        self.label(40, 41, "미국 증시 자금흐름", 46, 528, "white")
        self.label(1038, 43, f"조회 {checked:%Y.%m.%d %H:%M} KST", 29, 453, "#dbebfd", "rm")
        day = datetime.strptime(fx_date, "%Y%m%d")
        self.label(40, 92, f"한국은행 ECOS  {day:%Y.%m.%d}   ·   1달러 = {rate:,.2f}원", 29, 764, "#e3edf8")
        self.label(1038, 92, "차트 단위  조원", 28, 222, "#9fe4d4", "rm")
        self.next_y = 140

    def label(self, x, y, text, size, width, color=INK, anchor="lm"):
        f = _fit_font(self.d, text, self.font, size, width, strong=True, minimum=24)
        left, top, right, bottom = self.d.textbbox((x, y), text, font=f, anchor=anchor)
        if left < 0 or right > WIDTH or top < 0 or bottom > self.image.height:
            raise ValueError("Chart text outside report")
        self.d.text((x, y), text, font=f, fill=color, anchor=anchor)

    def card(self, height):
        top = self.next_y
        self.d.rounded_rectangle((20, top, WIDTH-20, top+height), 22, fill="white")
        self.next_y += height + 14
        return top

    def series(self, kind, points, y):
        # Keep values and dates in fixed rows so no line crosses a label.
        points = points[-6:]
        signed = kind == "combined"
        amounts = [v*self.rate/1000 for _, v in points]
        low, high = min(amounts), max(amounts)
        if signed:
            low, high = min(0, low), max(0, high)
        if high == low:
            low, high = low - 1, high + 1
        top, height = y+30, 78
        scale = lambda v: round(top + (high-v)*height/(high-low))
        pitch = 1000 / len(points)
        coords = [(round(40+(i+0.5)*pitch), scale(v)) for i, v in enumerate(amounts)]
        for grid_y in (top, top+height//2, top+height):
            self.d.line((48, grid_y, 1032, grid_y), GRID, 2)
        if signed:
            self.d.line((48, scale(0), 1032, scale(0)), "#7791a8", 3)
        else:
            for i in range(1, len(points)):
                if _adjacent(kind, points[i-1][0], points[i][0]):
                    self.d.line((coords[i-1], coords[i]), BLUE, 6)
        for (day, v), (x, z) in zip(points, coords):
            color = (GREEN if v > 0 else "#b43d49" if v < 0 else MUTED) if signed else BLUE
            if signed:
                baseline = scale(0)
                if z != baseline:
                    self.d.rectangle((x-35, min(z, baseline), x+35, max(z, baseline)), color)
            else:
                self.d.ellipse((x-8, z-8, x+8, z+8), fill=BLUE)
            value = _won_label(v, self.rate, signed=signed).removesuffix("조")
            self.label(x, y, value, 30, pitch-12, color, "mm")
            self.label(x, top+height+30, _short_date(kind, day), 28, pitch-5, MUTED, "mm")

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
            self.label(47, y+39*i, heading, 28, 500, MUTED)
            self.label(1032, y+39*i, amount, 29, 474, INK if valid else DOWN, "rm")

    def indicator(self, kind, item, state):
        source, title, definition, _ = SPECS[kind]
        points = (item or {}).get("observations", [])
        flow = kind == "combined"
        y = self.card((428 if flow else 558) if points else 110)
        self.label(47, y+35, title, 36, 450)
        if not points:
            self.label(1032, y+35, "이번 조회 확인 불가", 30, 488, DOWN, "rm")
            self.label(47, y+78, f"{source}   ·   {definition}", 28, 983, MUTED)
            return
        date, last = points[-1]
        self.label(1032, y+35, _money(last, self.rate, flow), 32, 522, INK, "rm")
        period = date.strftime("%Y.%m" if kind == "margin" else "%Y.%m.%d")
        comp = recent_comparison(kind, item, state)
        if flow:
            definition = "ETF + 장기펀드 추정" + (f"  ·  {comp['impact']}" if comp else "")
        self.label(47, y+78, definition, 28, 654, MUTED)
        freq = "월간" if kind == "margin" else "주간"
        self.label(1032, y+78, f"{source}  {freq}  {period}", 27, 321, MUTED, "rm")
        if comp:
            color = {1: BLUE, 0: MUTED, -1: DOWN}[comp["direction"]]
            pair = " → ".join(_won_label(comp[k], self.rate, signed=flow) for k in ("prior", "last"))
            delta = _won_label(comp["delta"], self.rate, signed=True)
            self.label(47, y+130, pair, 43, 556)
            self.label(1032, y+130, f"{comp['label']}   차이 {delta}", 38, 419, color, "rm")
        else:
            self.label(47, y+130, "최근 변화 확인 불가 · 연속 자료 또는 검산값 부족", 31, 980, MUTED)
        self.series(kind, points, y+185)
        self.horizons(kind, item, y+359)
        if not flow:
            if comp:
                self.label(47, y+444, comp["impact"], 29, 982, color)
            self.d.rounded_rectangle((36, y+464, 1044, y+542), 14, fill="#eff5fb")
            for i, line in enumerate(DIRECTION_NOTES[kind].splitlines()):
                self.label(49, y+485+i*35, line.strip(), 28, 981)

    def household(self, kind, item):
        withdrawal = kind == "household_withdrawals"
        source, title, keys = CONTEXT_SPECS[kind]
        y = self.card((225 if withdrawal else 330) if item else 83)
        self.label(47, y+36, title, 34, 495)
        if not item:
            self.label(1032, y+36, "이번 조회 확인 불가", 30, 460, DOWN, "rm")
            return
        vals = [item["metrics"][k] for k in keys]
        period = item["period"]
        if withdrawal:
            self.label(1032, y+36, period, 29, 470, MUTED, "rm")
            limit = 25 * max(1, math.ceil(max(vals[:3])/25))
            self.label(47, y+79, f"{source}  ·  활성 고객 중 순인출 비율  ·  막대 0~{limit}%", 28, 982, MUTED)
            for i, label in enumerate(("전체", "소득 상위 10%", "중위소득 미만")):
                x = 47 + 338*i
                self.label(x, y+124, label, 28, 201)
                self.label(x+306, y+124, f"{vals[i]:.1f}%", 32, 102, BLUE, "rm")
                self.bar(x, y+158, 306, vals[i]/limit, BLUE)
            self.label(47, y+197, f"소비액 중 투자자산 인출로 충당한 비율  {vals[3]:.1f}%   ·   주식 매도 여부는 미확인",
                       28, 986, MUTED)
        else:
            self.label(1032, y+36, f"{source}   ·   {period}", 28, 477, MUTED, "rm")
            limit = max(vals[:4]) or 1
            for i, label in enumerate(("직접·간접 주식", "금융자산", "총자산", "순자산")):
                row = y+83+40*i
                self.label(47, row, label, 28, 202)
                self.bar(264, row, 293, vals[i]/limit, GREEN if i == 0 else BLUE)
                self.label(1032, row, f"{vals[i]:,.4f}조달러 (약 {vals[i]*self.rate:,.1f}조원)",
                           28, 459, INK, "rm")
            self.label(47, y+254, f"주식 비중   총자산의 {vals[4]:.1f}%  ·  금융자산의 {vals[5]:.1f}%",
                       31, 684, GREEN)
            self.label(1032, y+254, "막대는 최댓값 기준", 26, 274, MUTED, "rm")
            self.label(47, y+297, "주식 비중이 클수록 가계 자산이 주가 변동에 민감해집니다.", 28, 983, MUTED)

    def bar(self, x, y, width, fraction, color):
        self.d.rounded_rectangle((x, y-9, x+width, y+9), 7, fill="#e2eaf4")
        length = round(width*fraction)
        if length:
            self.d.rounded_rectangle((x, y-9, x+length, y+9), min(7, length//2), fill=color)

    def finish(self, status_bytes):
        self.label(40, self.next_y+19, "원화는 같은 환율을 적용한 참고액입니다. 잔액 그래프는 세로축을 확대했습니다.", 27, 996, MUTED)
        self.label(40, self.next_y+56, "잔액 변화만으로 주식 매매를 알 수 없습니다. 가계 자료는 전기 비교가 없습니다.", 27, 996, MUTED)
        notice = _source_notice(status_bytes)
        color = DOWN if _source_error_labels(status_bytes) else MUTED
        lines = _wrap_text_by_width(self.d, notice, self.font(27, True), 994).splitlines()
        for i, line in enumerate(lines):
            self.label(40, self.next_y+94+i*36, line, 27, 996, color)
        return self.image.crop((0, 0, WIDTH, self.next_y+97+len(lines)*36))


def render(data, status_bytes, state, expected_run, output_dir):
    rate, fx_date, checked, values, context = validate(data, status_bytes, state, expected_run)
    report = _Report(checked, rate, fx_date)
    for kind in SPECS:
        report.indicator(kind, values.get(kind), state)
    for kind in CONTEXT_SPECS:
        report.household(kind, context.get(kind))
    image = report.finish(status_bytes)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "us_fund_flow_chart.png"
    image.save(path, format="PNG")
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
