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
        "(늘면 현금성 자산을 선호하는 신호일 수 있어 주식 매수세에 부담이 될 수 있음.\n"
        " 줄면 그 돈이 주식으로 옮겨갈 경우 매수세에 힘이 될 수 있음.)"
    ),
    "margin": (
        "(늘면 빌린 돈으로 주식 매수가 늘 수 있고, 주가 급락 때 강제 매도 위험도 커질 수 있음.\n"
        " 줄면 빚을 갚기 위한 주식 매도가 단기 부담일 수 있고, 이후 강제 매도 위험은 낮아질 수 있음.)"
    ),
}

CONTEXT_SPECS = {
    "household_withdrawals": (
        "JPMorganChase Institute", "미국 가계 투자자산 인출",
        ("withdrawers_all_pct", "withdrawers_top10_pct",
         "withdrawers_below_median_pct", "spending_funded_pct"),
    ),
    "household_balance_sheet": (
        "Federal Reserve Z.1", "미국 가계 주식 노출",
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


def render(data, status_bytes, state, expected_run, output_dir):
    rate, fx_date, checked, values, context_values = validate(data, status_bytes, state, expected_run)
    regular, bold = _fonts()
    font = lambda size, strong=False: ImageFont.truetype(bold if strong else regular, size=size)
    ink, muted, navy = "#152840", "#52667b", "#112641"
    blue, green, red, pale = "#2c6cae", "#168267", "#c85156", "#eef3f8"
    note_height = 84
    card_bottom = 210 + sum(
        380 + (note_height if kind in DIRECTION_NOTES else 0)
        for kind in SPECS
    )
    source_notice = _wrap_text_by_width(
        ImageDraw.Draw(Image.new("RGB", (1440, 1))), _source_notice(status_bytes), font(19, True), 1340
    )
    footer_lines = source_notice.count("\n") + 1
    footer_height = footer_lines * 27
    context_layout = []
    context_top = card_bottom + 12
    for kind in CONTEXT_SPECS:
        height = 420 if kind == "household_withdrawals" else 455
        context_layout.append((kind, context_top, height))
        context_top += height + 18
    footer_top = context_top + 2
    size = (1440, footer_top + footer_height + 110)
    canvas = Image.new("RGB", size, "#f1f5f9")
    d = ImageDraw.Draw(canvas)
    d.rectangle((0, 0, 1440, 190), fill=navy)
    d.text((48, 24), "미국 증시 자금흐름", fill="white", font=font(50, True))
    d.text((50, 96), f"원천 조회 {checked:%Y-%m-%d %H:%M KST} · 각 지표의 기준일은 별도", fill="#c2d4e7", font=font(26))
    d.text((50, 140), f"환율 1달러 = {rate:,.2f}원 · 한국은행 ECOS {fx_date[:4]}-{fx_date[4:6]}-{fx_date[6:]}", fill="#c2d4e7", font=font(24))

    def card(kind, top):
        note = DIRECTION_NOTES.get(kind)
        contents_top = top + (note_height if note else 0)
        d.rounded_rectangle((34, top, 1406, contents_top + 360), radius=20, fill="white")
        source, title, subtitle, horizon_key = SPECS[kind]
        d.text((60, top + 20), title, fill=ink, font=font(35, True))
        subtitle_font = font(20)
        while d.textlength(subtitle, font=subtitle_font) > 1315 and subtitle_font.size > 17:
            subtitle_font = font(subtitle_font.size - 1)
        if d.textlength(subtitle, font=subtitle_font) > 1315:
            raise ValueError("Chart explanation exceeds allocated width")
        d.text((62, top + 70), subtitle, fill=muted, font=subtitle_font)
        if note:
            d.rounded_rectangle((57, top + 103, 1382, top + 178), radius=11, fill=pale)
            d.multiline_text((72, top + 110), note, fill=ink, font=font(23), spacing=5)
        item = values.get(kind)
        if not item or not item["observations"]:
            d.rounded_rectangle((62, contents_top + 115, 1377, contents_top + 275), radius=14, fill=pale)
            d.text((85, contents_top + 155), "이번 조회 확인 불가", fill=muted, font=font(32, True))
            d.text((85, contents_top + 205), "원천 조회 또는 기준일·지문 대조가 완료되지 않았습니다.", fill=muted, font=font(23))
            return
        points = item["observations"][-6:]
        latest_bn = points[-1][1]
        latest_won_tr = latest_bn * rate / 1000
        sign = "+" if kind == "combined" else ""
        headline = f"{latest_bn * 10:{sign},.2f}억달러 (약 {latest_won_tr:{sign},.1f}조원)"
        if d.textlength(headline, font=font(24, True)) > 1315:
            raise ValueError("Latest source value exceeds allocated chart width")
        d.text((1374, top + 34),
               headline,
               anchor="ra", fill=ink, font=font(24, True))
        top = contents_top
        d.text((62, top + 107), f"기준: {item['period']} · {source} · 원화 환산", fill=muted, font=font(21))
        x0, x1, y0, y1 = 115, 1320, top + 158, top + 258
        krw = [value * rate / 1000 for _, value in points]  # $bn -> KRW trillion
        low, high = min(krw), max(krw)
        if kind == "combined":
            low, high = min(low, 0), max(high, 0)
        span = max(high - low, max(abs(high), 1.0) * .0001, .1)
        low, high = low - span * .25, high + span * .25
        yy = lambda v: y1 - (v - low) / (high - low) * (y1 - y0)
        duration = (points[-1][0] - points[0][0]).days
        xx = lambda i: ((x0 + x1) / 2 if not duration else
                        x0 + (x1 - x0) * (points[i][0] - points[0][0]).days / duration)
        d.line((x0, y1, x1, y1), fill="#d7e0ea", width=2)
        if kind == "combined" and low <= 0 <= high:
            d.line((x0, yy(0), x1, yy(0)), fill="#9aaec0", width=2)
        for i in range(len(points)):
            x, y = xx(i), yy(krw[i])
            if kind == "combined":
                origin = yy(0)
                d.rounded_rectangle((x - 15, min(y, origin), x + 15, max(y, origin) + 1), radius=4, fill=green if krw[i] >= 0 else red)
            else:
                # Break lines across missing observations instead of inventing continuity.
                if i and (points[i][0] - points[i-1][0]).days <= (45 if kind == "margin" else 10):
                    d.line((xx(i-1), yy(krw[i-1]), x, y), fill=blue, width=4)
                d.ellipse((x-5, y-5, x+5, y+5), fill=blue)
            label = f"{krw[i]:+,.1f}조" if kind == "combined" else f"{krw[i]:,.1f}조"
            d.text((x, y-28), label, anchor="mm", fill=ink, font=font(20, True))
            d.text((x, top + 281), points[i][0].strftime("%y.%m" if kind == "margin" else "%m.%d"),
                   anchor="mm", fill=muted, font=font(20))
        horizons = item["horizons"]
        pieces = []
        for key, label in (("m1", "1개월"), ("m3", "3개월")):
            value = (horizons.get(key) or {}).get(horizon_key)
            if value is None or not isinstance(value, (int, float)) or not math.isfinite(value):
                pieces.append(f"{label} 확인 불가")
            else:
                pieces.append(f"{label} {value * 10:+,.1f}억달러 (약 {value * rate / 1000:+,.1f}조원)")
        d.text((65, top + 319), " · ".join(pieces), fill=ink, font=font(22, True))

    top = 210
    for kind in SPECS:
        card(kind, top)
        top += 380 + (note_height if kind in DIRECTION_NOTES else 0)

    # Verified low-frequency context sources are shown as their own charts.
    # These are snapshots, not monthly flow series; missing current inputs stay blank.
    for kind, panel_top, panel_height in context_layout:
        source, title, metric_keys = CONTEXT_SPECS[kind]
        panel_bottom = panel_top + panel_height
        d.rounded_rectangle((34, panel_top, 1406, panel_bottom), radius=20, fill="white")
        d.text((60, panel_top + 18), title, fill=ink, font=font(32, True))
        item = context_values.get(kind)
        if not item:
            d.rounded_rectangle((58, panel_top + 82, 1382, panel_bottom - 24), radius=14, fill=pale)
            d.text((80, panel_top + 112), "이번 조회 확인 불가", fill=muted, font=font(30, True))
            d.text((80, panel_top + 160), "공식 원천 조회 또는 기준일·지문 대조가 끝나지 않았습니다. 이전 값을 현재값으로 채우지 않았습니다.",
                   fill=muted, font=font(20))
            continue
        metrics = item["metrics"]
        d.text((62, panel_top + 63), f"기준 {item['period']} · {source} · 원천 지표의 단위와 범위는 별도", fill=muted, font=font(20))
        if kind == "household_withdrawals":
            rows = [
                ("투자자산 인출 가구", metrics["withdrawers_all_pct"]),
                ("소득 상위 10%", metrics["withdrawers_top10_pct"]),
                ("중위소득 미만", metrics["withdrawers_below_median_pct"]),
                ("인출로 소비를 충당", metrics["spending_funded_pct"]),
            ]
            x_label, x0, x1 = 72, 390, 1100
            y0, row_h, max_value = panel_top + 120, 48, 25.0
            d.text((x0, panel_top + 96), "비율(%) · 막대 길이 기준 0–25%", fill=muted, font=font(18))
            for i, (label, value) in enumerate(rows):
                y = y0 + i * row_h
                d.text((x_label, y + 5), label, fill=ink, font=font(20, True))
                d.rounded_rectangle((x0, y + 7, x1, y + 31), radius=8, fill="#e7edf3")
                end = x0 + (x1 - x0) * min(value, max_value) / max_value
                d.rounded_rectangle((x0, y + 7, end, y + 31), radius=8, fill=blue)
                d.text((x1 + 16, y + 2), f"{value:.1f}%", fill=ink, font=font(21, True))
            note = (
                "인출 비중이 커지면 투자자산을 꺼내 쓰는 가구가 늘었다는 신호일 수 있어 주식 매수 여력이 약해질 수 있습니다.\n"
                "낮아지면 인출 부담이 줄었을 가능성이 있지만, 이 단일 조사값만으로 주식 순매수·시장 방향을 확인할 수 없습니다."
            )
            d.rounded_rectangle((62, panel_bottom - 78, 1382, panel_bottom - 18), radius=12, fill=pale)
            d.multiline_text((77, panel_bottom - 70), note, fill=ink, font=font(18), spacing=3)
        else:
            rows = [
                ("기업주식 보유", metrics["equities_trillion"]),
                ("총 금융자산", metrics["financial_assets_trillion"]),
                ("총자산", metrics["total_assets_trillion"]),
                ("순자산", metrics["net_worth_trillion"]),
            ]
            x_label, x0, x1 = 72, 310, 780
            y0, row_h, max_value = panel_top + 115, 48, 250.0
            d.text((x0, panel_top + 91), "잔액(조달러) · 막대 길이 기준 0–250조달러", fill=muted, font=font(18))
            for i, (label, value) in enumerate(rows):
                y = y0 + i * row_h
                d.text((x_label, y + 5), label, fill=ink, font=font(20, True))
                d.rounded_rectangle((x0, y + 7, x1, y + 31), radius=8, fill="#e7edf3")
                end = x0 + (x1 - x0) * min(value, max_value) / max_value
                d.rounded_rectangle((x0, y + 7, end, y + 31), radius=8, fill=green if i == 0 else blue)
                krw_trillion = value * rate
                label = f"{value:,.4f}조달러 (약 {krw_trillion:,.1f}조원)"
                if d.textlength(label, font=font(18, True)) > 1382 - (x1 + 14):
                    raise ValueError("Z.1 value label exceeds allocated chart width")
                d.text((x1 + 14, y + 2), label, fill=ink, font=font(18, True))
            d.text((62, panel_top + 318),
                   f"주식 비중: 총자산의 {metrics['equities_share_total_assets_pct']:.1f}% · 금융자산의 {metrics['equities_share_financial_assets_pct']:.1f}%",
                   fill=ink, font=font(21, True))
            note = (
                "주식 비중이 높으면 가계 자산이 주가 변화에 더 민감할 수 있습니다. 비중 하락은 주가 하락·매매 등 여러 원인이 가능합니다.\n"
                "분기 잔액·구성 통계이며 실제 매수·매도나 월간 자금 유입을 뜻하지 않습니다."
            )
            d.rounded_rectangle((62, panel_bottom - 72, 1382, panel_bottom - 16), radius=12, fill=pale)
            d.multiline_text((77, panel_bottom - 65), note, fill=ink, font=font(18), spacing=3)

    d.multiline_text((46, footer_top), source_notice, fill="#a06118", font=font(19, True), spacing=4)
    y = footer_top + footer_height + 5
    d.text((46, y), "ICI 주간 순유입 / MMF·마진부채는 잔액 · 가계 자료는 조사·분기 지표이며 모집단과 주기가 다릅니다.", fill=ink, font=font(19, True))
    d.text((46, y + 30), "원화는 같은 환율의 참고 환산액입니다. 잔액 변화로 직접적인 자금 이동을 확정하지 않습니다.", fill=muted, font=font(19))
    d.text((46, y + 60), "출처: ICI · FINRA · JPMorganChase Institute · Federal Reserve Z.1 · ECOS. 확인 불가 항목은 과거 수치로 채우지 않음", fill=muted, font=font(17))
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "us_fund_flow_chart.png"
    canvas.save(path, format="PNG", optimize=True)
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
