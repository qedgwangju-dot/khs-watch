#!/usr/bin/env python3
"""Build a scan-first Telegram body for the yen-carry composite alert.

The detailed alert remains archived separately. The Telegram body must answer, in
this order:
1) Which way is the carry regime moving right now?
2) Is that good or bad for risk assets?
3) What changed?
4) Which 4-6 numbers prove the direction?
5) What would reverse the call?

It never changes trigger logic or risk scores.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
OUT = pathlib.Path("out")
BODY = OUT / "yen_carry_composite_alert.md"
DETAIL = OUT / "yen_carry_composite_alert_detail.md"
PAYLOAD = OUT / "yen_carry_composite_alert.json"
PENDING = OUT / "yen_carry_composite_pending_state.json"
TITLE = OUT / "yen_carry_composite_alert_title.txt"

HEADINGS = {
    "판정",
    "이번 변화",
    "시장·금리",
    "포지션·자금",
    "정책",
    "정확한 의미",
    "구조적 경계·자금환류",
    "JGB 입찰 수요",
    "실질금리·정책 정상화",
    "긴축 경로·레버리지",
    "출처",
    "미·일 정책공조·시장 영향",
    "주식시장 영향",
    "자료 확인 상태",
}

SOURCE_LINES = (
    ("Japan MOF JGB", "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv"),
    ("Japan MOF 해외증권투자", "https://www.mof.go.jp/policy/international_policy/reference/itn_transactions_in_securities/week.csv"),
    ("CFTC TFF Futures Only", "https://www.cftc.gov/dea/futures/financial_lf.htm"),
    ("Bank of Japan policy guideline", "https://www.boj.or.jp/en/"),
)


def load_json(path: pathlib.Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def split_sections(text: str) -> tuple[list[str], dict[str, list[str]]]:
    preamble: list[str] = []
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if line in HEADINGS:
            current = line
            sections.setdefault(current, [])
            continue
        if current is None:
            preamble.append(raw.rstrip())
        else:
            sections[current].append(raw.rstrip())
    return preamble, sections


def bullets(lines: list[str]) -> list[str]:
    out: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("※"):
            continue
        if line.startswith(("-", "•")):
            item = line[1:].strip()
            if item:
                out.append(item)
    return out


def first_matching(lines: list[str], *needles: str) -> str | None:
    for item in bullets(lines):
        if any(needle in item for needle in needles):
            return item
    return None


def levels(payload: dict) -> tuple[int, int]:
    verdict = payload.get("verdict") or {}
    refined = payload.get("refined_risk") or {}
    unwind = int(refined.get("level", verdict.get("unwind_level", 0)) or 0)
    rebuild = int(refined.get("rebuild_level", verdict.get("rebuild_level", 0)) or 0)
    return unwind, rebuild


def _live_fx_bias(pending: dict | None) -> str:
    if (pending or {}).get("fx_signal_eligible") is not True:
        return "unknown"
    values = (pending or {}).get("values") or {}
    try:
        m30 = float(values.get("usdjpy_30m_pct"))
        m60 = float(values.get("usdjpy_60m_pct"))
    except (TypeError, ValueError):
        return "unknown"
    if max(m30, m60) >= 0.10 and min(m30, m60) <= -0.10:
        return "mixed"
    if max(m30, m60) >= 0.10:
        return "carry"
    if min(m30, m60) <= -0.10:
        return "unwind"
    return "flat"


def _active_direction_scores(payload: dict, pending: dict | None = None) -> tuple[int, int]:
    """Score only *current directional* evidence.

    Structural vulnerability (JGB10 >=3%, CFTC shorts, MOF repatriation,
    elevated volatility) can raise the risk colour, but it must not by itself
    point the arrow toward unwind. The arrow is reserved for funding/FX
    direction: yen moves, Japan front-end repricing and the U.S.-Japan 2Y spread.
    """
    verdict = payload.get("verdict") or {}
    evidence = verdict.get("evidence") or {}
    refined = payload.get("refined_risk") or {}
    signals = refined.get("signals") or {}

    unwind_score = 0
    carry_score = 0

    fx_bias = _live_fx_bias(pending)
    yen_shock = bool(evidence.get("unwind::USD/JPY 급락·엔화 급등"))
    if yen_shock:
        unwind_score += 4
    elif fx_bias == "unwind":
        unwind_score += 2

    if evidence.get("unwind::미·일 2년 금리차 축소"):
        unwind_score += 3
    if evidence.get("unwind::일본 단기금리 상승"):
        unwind_score += 2
    if signals.get("target_currency_spread_confirmation"):
        unwind_score += 3

    yen_weak_fast = bool(evidence.get("rebuild::USD/JPY 상승·엔화 재약세"))
    yen_weak_direction = bool(evidence.get("rebuild::USD/JPY 완만한 상승 방향"))
    if yen_weak_fast:
        carry_score += 4
    elif fx_bias == "carry":
        carry_score += 2
    elif fx_bias == "unknown" and yen_weak_direction:
        carry_score += 2

    if evidence.get("rebuild::미·일 2년 금리차 재확대"):
        carry_score += 3
    elif evidence.get("rebuild::미·일 2년 금리차 여전히 넓음") and carry_score > 0:
        # A wide spread is a carry cushion, not a direction by itself.
        carry_score += 1

    return unwind_score, carry_score


def direction_call(payload: dict, pending: dict | None = None) -> tuple[str, str, str]:
    """Return risk-colour title, current direction and risk-asset implication.

    Risk colour and direction are deliberately separate:
    - risk colour may be lifted by structural vulnerability;
    - direction uses only current FX/funding-direction evidence.
    """
    verdict = payload.get("verdict") or {}
    refined = payload.get("refined_risk") or {}
    risk_level = int(refined.get("level", verdict.get("unwind_level", 0)) or 0)
    structural_floor = bool(refined.get("structural_floor"))
    unwind_score, carry_score = _active_direction_scores(payload, pending)
    values = (pending or {}).get("values") or {}
    policy = (pending or {}).get("policy_path") or {}
    spread_move = policy.get("spread_change_bp")
    try:
        spread_move = float(spread_move) if spread_move is not None else None
    except (ValueError, TypeError):
        spread_move = None
    # A verified widening of the U.S.-Japan spread opposes unwind. Do not
    # show an unwind arrow from structural vulnerability or old position levels.
    spread_opposes_unwind = spread_move is not None and spread_move >= 1.0
    spread_opposes_carry = spread_move is not None and spread_move <= -1.0
    fresh_fx = (pending or {}).get("fx_signal_eligible") is True
    fx_bias = _live_fx_bias(pending)
    # Small, opposing daily rate moves must not manufacture a live "signal
    # conflict" when both 30m and 60m yen moves are below the 0.10% gate.
    # Keep these as context; genuine rate repricing >=10bp still counts.
    jgb2_move = (pending or {}).get("policy_path", {}).get("jgb2_change_bp")
    try:
        jgb2_move = float(jgb2_move) if jgb2_move is not None else None
    except (ValueError, TypeError):
        jgb2_move = None
    material_rate_move = bool(
        (spread_move is not None and abs(spread_move) >= 10.0)
        or (jgb2_move is not None and jgb2_move >= 10.0)
    )
    confirmed_shock = bool((verdict.get("evidence") or {}).get("unwind::USD/JPY 급락·엔화 급등")
                           or (refined.get("signals") or {}).get("target_currency_spread_confirmation"))
    if fx_bias == "flat" and not material_rate_move and not confirmed_shock:
        unwind_score = carry_score = 0
    if not fresh_fx or fx_bias == "unknown":
        unwind_score = carry_score = 0
    risk_emoji = {0: "🟢", 1: "🟡", 2: "🟠", 3: "🔴"}.get(min(risk_level, 3), "🟡")

    if not fresh_fx or fx_bias == "unknown":
        # A weekend/market closure or failed live request must not be called
        # live neutral (or a live carry/unwind direction). Retain structural
        # risk, but explicitly withhold the current directional assessment.
        return (
            f"{risk_emoji} 엔캐리 | 현재 방향 보류",
            "현재 환율 확인 불가·휴장 가능 — 실시간 방향 판정 보류",
            "⚪ 주식시장 실시간 영향 판정 보류 / 구조적 위험은 별도",
        )

    if fx_bias == "mixed":
        direction = "↔ 신호 충돌 — 30·60분 엔화 방향 상반"
        title_dir = "↔ 신호 충돌"
        direction_kind = "conflict"
    elif spread_opposes_unwind and unwind_score > carry_score and unwind_score < 4:
        direction = "↔ 신호 충돌 — 금리차 확대·청산 취약성 병존"
        title_dir = "↔ 신호 충돌"
        direction_kind = "conflict"
    elif spread_opposes_carry and carry_score > unwind_score and carry_score < 4:
        direction = "↔ 신호 충돌 — 금리차 축소·캐리 유지 신호 병존"
        title_dir = "↔ 신호 충돌"
        direction_kind = "conflict"
    elif unwind_score >= 4 and carry_score >= 4:
        direction = "↔ 청산·유지 신호 충돌"
        title_dir = "↔ 방향 충돌"
        direction_kind = "conflict"
    elif unwind_score >= 4 and unwind_score >= carry_score + 2:
        direction = "↘ 엔화 강세·캐리 청산 압력 우세"
        title_dir = "↘ 청산 압력"
        direction_kind = "unwind"
    elif carry_score >= 4 and carry_score >= unwind_score + 2:
        direction = "↗ 엔화 약세·캐리 유지·재구축 우세"
        title_dir = "↗ 유지·재구축"
        direction_kind = "carry"
    elif unwind_score > carry_score:
        direction = "↘ 캐리 청산 쪽으로 기울기"
        title_dir = "↘ 청산 기울기"
        direction_kind = "unwind"
    elif carry_score > unwind_score:
        direction = "↗ 캐리 유지·재구축 쪽으로 기울기"
        title_dir = "↗ 유지 쪽"
        direction_kind = "carry"
    else:
        direction = "↔ 중립·방향 확인 대기"
        title_dir = "↔ 중립"
        direction_kind = "neutral"

    if structural_floor and direction_kind == "carry":
        title_dir = "↗ 유지 우세·구조 경계"
    elif structural_floor and direction_kind == "neutral":
        title_dir = "↔ 중립·구조 경계"

    if risk_level >= 3:
        impact = "🔴 위험자산 수급 부담"
    elif risk_level >= 2:
        impact = "🟠 위험자산 변동성·수급 주의"
    elif risk_level == 1 and direction_kind == "unwind":
        impact = "🟠 위험자산 수급 주의"
    elif risk_level == 1 and direction_kind == "carry":
        impact = "🟡 중립~소폭 우호 / 구조 변동성 주의"
    elif risk_level == 1:
        impact = "🟡 중립 / 구조 변동성 주의"
    elif direction_kind == "carry":
        impact = "🟢 위험자산 수급 단기 우호"
    elif direction_kind == "unwind":
        impact = "🟡 위험자산 수급 주의"
    elif direction_kind == "conflict":
        impact = "🟡 위험자산 변동성 주의"
    else:
        impact = "⚪ 위험자산 영향 중립"

    return f"{risk_emoji} 엔캐리 현재방향 | {title_dir}", direction, impact


def plain_direction_summary(direction: str) -> str:
    """Translate the directional label into one plain-language current-state sentence."""
    if "방향 판정 보류" in direction:
        return "현재 방향은 보류 — 실시간 USD/JPY 최신값이 확보될 때까지 구조 위험만 유지"
    if "청산·유지 신호 충돌" in direction or "신호 충돌" in direction:
        return "현재 방향은 혼조 — 엔화·금리차 신호가 서로 충돌해 한쪽으로 확정하지 않음"
    if "청산" in direction:
        return "지금은 캐리 유지보다 청산 방향이 우세"
    if "유지·재구축" in direction:
        return "지금은 청산보다 캐리 유지·재구축 방향이 우세"
    if "중립" in direction:
        return "현재는 중립 — 청산·재구축 어느 쪽도 우세하지 않음"
    return "현재 방향은 추가 확인 필요"


def unwind_risk_line(payload: dict, sections: dict[str, list[str]]) -> str:
    items = bullets(sections.get("판정", []))
    raw = next((x for x in items if x.startswith("캐리 청산 위험:")), "")
    if raw:
        return raw.replace("캐리 청산 위험:", "").strip()
    unwind, _ = levels(payload)
    return {
        0: "🟢 강제청산 증거 낮음",
        1: "🟡 구조적 취약성·경계",
        2: "🟠 청산 압력 강화",
        3: "🔴 실제 청산·전염 위험",
    }.get(min(unwind, 3), "🟡 확인 필요")


def compact_jgb10(item: str | None) -> str | None:
    if not item:
        return None
    m = re.search(r"JGB[^0-9]*10년[^0-9]*([0-9.]+)%", item)
    if not m:
        m = re.search(r"10년[^0-9]*([0-9.]+)%", item)
    if m:
        level = float(m.group(1))
        if level >= 3.0:
            return f"JGB 10년 {level:.3f}% → 🟡 구조적 경계, 자동 청산선 아님"
        return f"JGB 10년 {level:.3f}%"
    return item


def _krw_yen(value: float, payload: dict | None = None) -> str:
    info = (payload or {}).get("krw_conversion") or {}
    try:
        per_yen = float(info["krw_per_yen"])
        if not (0 < per_yen < 100):
            raise ValueError("KRW/JPY outside plausible range")
        return f"{value:+.2f}조엔(약 {value * per_yen:+.2f}조원)"
    except (TypeError, ValueError, KeyError):
        return f"{value:+.2f}조엔(원화 환산 확인 불가)"


def compact_flow(item: str | None, payload: dict | None = None) -> str | None:
    """Outward bond sales do not prove total repatriation or actual yen purchases."""
    if not item:
        return None
    structural = (payload or {}).get("structural_context") or {}
    mof = structural.get("mof_split") or {}
    try:
        bonds = float(mof["latest_2w_lt_debt_trillion_yen"])
        equities = float(mof["latest_2w_equity_trillion_yen"])
    except (ValueError, TypeError, KeyError):
        # Never relabel long-term debt alone as equities+debt subtotal.
        match = re.search(r"최근 2주\s*([+\-]?[0-9.]+)조엔", item)
        if not match:
            return item
        bonds = float(match.group(1))
        return (
            f"해외중장기채 2주 {_krw_yen(bonds, payload)}"
            " → 채권 순매도" + ("; 실제 엔화 환류는 별도 확인" if bonds < 0 else "; 엔화 방향 별도 확인")
        ) if bonds < 0 else (
            f"해외중장기채 2주 {_krw_yen(bonds, payload)} → 채권 순매수; 엔화 방향 별도 확인"
        )

    combined = bonds + equities
    summary = "해외증권 합계 순매수" if combined > 0 else "해외증권 합계 순매도" if combined < 0 else "해외증권 합계 보합"
    previous_week = str(mof.get("previous_week") or "")
    latest_week = str(mof.get("latest_week") or "")
    period = f" / {previous_week}·{latest_week}" if previous_week and latest_week else ""
    return (
        f"일본 거주자 해외투자 2주│채권 {_krw_yen(bonds, payload)} · "
        f"주식 {_krw_yen(equities, payload)} → 합계 {_krw_yen(combined, payload)}"
        f"({summary}); 실제 엔화 환류 미확인{period}"
    )


def live_fx_line(pending: dict) -> str | None:
    if pending.get("fx_signal_eligible") is not True:
        return "USD/JPY 현재값 최신성 미확인 → 방향 판정 보류"
    values = pending.get("values") or {}
    try:
        px = float(values.get("usdjpy"))
        m15 = float(values.get("usdjpy_15m_pct"))
        m30 = float(values.get("usdjpy_30m_pct"))
        m60 = float(values.get("usdjpy_60m_pct"))
    except (TypeError, ValueError):
        return "USD/JPY 변화율 확인 불가 → 방향 판정 보류"
    if max(m30, m60) >= 0.10 and min(m30, m60) <= -0.10:
        direction = "30·60분 방향 충돌"
    elif max(abs(m30), abs(m60)) < 0.10:
        direction = "사실상 보합"
    elif max(m30, m60) >= 0.10:
        direction = "엔화 약세"
    elif min(m30, m60) <= -0.10:
        direction = "엔화 강세"
    else:
        direction = "보합"
    return f"USD/JPY {px:.3f} · 15분 {m15:+.2f}% · 30분 {m30:+.2f}% · 60분 {m60:+.2f}% → {direction}"


def compact_rate(item: str | None) -> str | None:
    if not item:
        return None
    jgb = re.search(r"일본 2년 JGB 재가격:\s*([+\-]?[0-9.]+)bp", item)
    spread = re.search(r"미·일 2년 금리차 변화:\s*([+\-]?[0-9.]+)bp", item)
    if not spread:
        return item
    spread_bp = float(spread.group(1))
    jgb_bp = float(jgb.group(1)) if jgb else None
    if spread_bp <= -10.0:
        meaning = "뚜렷한 축소 → 청산 쪽(엔화·위험자산 동시 확인 필요)"
    elif spread_bp >= 10.0:
        meaning = "뚜렷한 확대 → 캐리 유지 쪽"
    elif spread_bp <= -1.0:
        meaning = "소폭 축소 → 청산 확인 아님"
    elif spread_bp >= 1.0:
        meaning = "소폭 확대 → 재구축 확인 아님"
    else:
        meaning = "사실상 보합"
    tail = f" / JGB2 {jgb_bp:+.1f}bp" if jgb_bp is not None else ""
    return f"미·일 2년 금리차 {spread_bp:+.1f}bp {meaning}{tail}"


def compact_vol(item: str | None) -> str | None:
    if not item:
        return None
    match = re.search(r"이전 구간 대비\s*(\d+(?:\.\d+)?)배", item)
    if match:
        ratio = float(match.group(1))
        if ratio >= 1.50:
            return f"FX 실현변동성 {ratio:.2f}배 → 상승 경보(엔화·주가 동시 확인 필요)"
        if ratio >= 1.00:
            return f"FX 실현변동성 {ratio:.2f}배 → 급등 기준 1.50배 미달"
        return f"FX 실현변동성 {ratio:.2f}배 → 전 구간보다 낮음"
    return "FX 실현변동성 현재 수치 확인 불가"
 
 
def auction_line(payload: dict) -> str | None:
    context = (payload.get("structural_context") or {})
    current = context.get("auction30") or {}
    previous = context.get("auction30_previous") or {}
    try:
        btc = float(current["bid_to_cover"])
        tail = float(current["tail_bp"])
    except (KeyError, TypeError, ValueError):
        return None
    day = str(current.get("auction_date") or "날짜 확인 불가")
    try:
        previous_btc = float(previous["bid_to_cover"])
        comparison = f"직전 {previous_btc:.2f}배 대비 " + ("개선" if btc > previous_btc else "악화" if btc < previous_btc else "동일")
    except (KeyError, TypeError, ValueError):
        comparison = "직전 비교 불가"
    return f"30년 JGB 입찰({day})│응찰 {btc:.2f}배·꼬리 {tail:.1f}bp / {comparison} → 국채수요와 10년금리 상승을 분리 판단"


def cftc_line(payload: dict) -> str | None:
    cftc = payload.get("cftc") or {}
    try:
        long_pos = int(cftc.get("leveraged_long"))
        short_pos = int(cftc.get("leveraged_short"))
    except (TypeError, ValueError):
        return None
    net = long_pos - short_pos
    date = str(cftc.get("report_date") or "")
    suffix = f" ({date})" if date else ""
    if net > 0:
        return f"CFTC 레버리지: 엔화 순롱 +{net:,}계약 → 혼잡한 엔숏 아님{suffix}"
    if net < 0:
        prior = cftc.get("previous_net_short")
        change = ""
        if isinstance(prior, (int, float)) and prior > 0:
            change = f" / 직전 {int(prior):,} → {abs(net):,}계약 ({(abs(net)/prior-1)*100:+.2f}%)"
        quote = (payload.get("krw_conversion") or {}).get("krw_per_yen")
        notional = ""
        if isinstance(quote,(int,float)) and 0 < quote < 100:
            from yen_carry_composite_png import krw_label, short_notional_trillion
            now_amount = krw_label(short_notional_trillion(abs(net)),quote)
            notional = " / 선물 명목금액 " + now_amount
            if isinstance(prior,(int,float)) and prior >= 0:
                notional = " / 선물 명목금액 " + krw_label(short_notional_trillion(prior),quote) + " → " + now_amount
            notional += " (실제 차입액 아님)"
        return f"CFTC 레버리지: 엔화 순숏 {abs(net):,}계약 → 숏청산 취약성{suffix}{change}{notional}"
    return f"CFTC 레버리지: 엔화 순포지션 0계약{suffix}"


def usd_line(sections: dict[str, list[str]]) -> str | None:
    usd = first_matching(sections.get("주식시장 영향", []), "현재 USD/JPY")
    if not usd:
        usd = first_matching(sections.get("시장·금리", []), "USD/JPY")
    if not usd:
        return None
    return usd.replace("현재 USD/JPY:", "USD/JPY").replace("현재 USD/JPY", "USD/JPY")


def reverse_conditions(payload: dict) -> list[str]:
    unwind, rebuild = levels(payload)
    if rebuild >= 2 and unwind <= 1:
        return [
            "USD/JPY 급락 + FX 변동성 급등 → 재구축 종료·청산 경계",
            "미·일 2년 금리차 급축소 + JGB 2년 급등 → 청산 압력 강화",
            "해외중장기채 4주·12주 순매도 + Nasdaq·Nikkei 동반 급락 → 실제 전염",
        ]
    if unwind >= 2:
        return [
            "USD/JPY 반등 + FX 변동성 안정 → 청산 압력 완화",
            "미·일 2년 금리차 재확대 → 캐리 유지 여지 회복",
            "Nasdaq·Nikkei 안정 + 해외중장기채 순매수 → 전염 약화",
        ]
    return [
        "USD/JPY 급변과 FX 변동성 확대",
        "미·일 2년 금리차의 10bp 이상 급격한 축소·확대",
        "해외중장기채 4주·12주 방향 전환 + 위험자산 동반 반응",
    ]


def main() -> int:
    if not BODY.exists():
        return 0

    original = BODY.read_text(encoding="utf-8")
    if not original.strip():
        return 0

    DETAIL.write_text(original.rstrip() + "\n", encoding="utf-8")
    payload = load_json(PAYLOAD)
    pending = load_json(PENDING)
    if not (payload.get("krw_conversion") or {}).get("krw_per_yen") and (payload.get("cftc") or (payload.get("structural_context") or {}).get("mof_split")):
        try:
            from krw_fx import latest_jpy_krw
            quote = latest_jpy_krw()
            payload["krw_conversion"] = {"date": quote.date, "krw_per_yen": quote.krw_per_yen,
                "usdkrw": quote.usdkrw, "usdjpy": quote.usdjpy, "method": "FRED H.10 same-date"}
            PAYLOAD.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)+"\n", encoding="utf-8")
        except Exception:
            # Missing rate is never invented or silently replaced by an unrelated date.
            pass
    preamble, sections = split_sections(original)

    title, direction, risk_asset = direction_call(payload, pending)
    TITLE.write_text(title + "\n", encoding="utf-8")
    unwind_text = unwind_risk_line(payload, sections)

    policy_items = bullets(sections.get("미·일 정책공조·시장 영향", []))
    verdict_evidence = (payload.get("verdict") or {}).get("evidence") or {}
    policy_reasons = [str(x) for x in (payload.get("reasons") or [])]
    policy_active = bool(
        verdict_evidence.get("unwind::최근 공식 공동개입·추가개입 경고")
        or any(("정책" in x or "개입" in x or "Bessent" in x) for x in policy_reasons)
    )
    policy_focus = []
    if policy_active:
        for needle in ("정책 단계:", "주식시장:", "정책 경계선:"):
            item = next((x for x in policy_items if needle in x), None)
            if item:
                policy_focus.append(re.sub(r"</?b>", "", item, flags=re.IGNORECASE))
    policy_focus = policy_focus[:3]
    policy_block = (
        ["정책·주식 해석", *[f"• {x}" for x in policy_focus], ""]
        if policy_focus else []
    )

    change_items = bullets(sections.get("이번 변화", []))[:2]

    key_reasons: list[str] = []
    live_fx = live_fx_line(pending)
    if live_fx:
        key_reasons.append(live_fx)
    else:
        usd = usd_line(sections)
        if usd:
            key_reasons.append(usd)

    rate = compact_rate(first_matching(
        sections.get("긴축 경로·레버리지", []),
        "일본 2년 JGB 재가격",
        "미·일 2년 금리차 변화",
    ))
    if rate:
        key_reasons.append(rate)
    elif (pending.get("policy_path") or {}).get("spread_change_bp") is not None:
        change = float(pending["policy_path"]["spread_change_bp"])
        key_reasons.append(f"미·일 2년 금리차 {change:+.1f}bp → " + ("캐리 유지 방향" if change >= 1 else "청산 방향" if change <= -1 else "보합"))

    flow = compact_flow(first_matching(
        sections.get("구조적 경계·자금환류", []),
        "해외중장기채",
    ), payload)
    if flow:
        key_reasons.append(flow)

    auction = auction_line(payload)
    if auction:
        key_reasons.append(auction)

    vol = compact_vol(first_matching(
        sections.get("긴축 경로·레버리지", []),
        "FX 실현변동성",
    ))
    if vol:
        key_reasons.append(vol)

    cftc = cftc_line(payload)
    if cftc:
        key_reasons.append(cftc)

    jgb = compact_jgb10(first_matching(
        sections.get("구조적 경계·자금환류", []),
        "JGB",
        "10년",
    ))
    if jgb:
        key_reasons.append(jgb)

    key_reasons = key_reasons[:7]
    next_alert = reverse_conditions(payload)
    source_lines = [f"- {label}: {url}" for label, url in SOURCE_LINES]
    new_auction_url = ((payload.get("structural_context") or {}).get("auction30") or {}).get("url")
    if new_auction_url and auction:
        source_lines.append(f"- Japan MOF JGB 30Y auction: {new_auction_url}")

    # A successful workflow with incomplete market inputs is not full coverage.
    # Expose source limitations without turning them into an extra market alert.
    verification_limits: list[str] = []
    targets = pending.get("target_currency") or {}
    if targets.get("initialized") and targets.get("available_count") is not None:
        try:
            count = int(targets["available_count"])
            if count < 3:
                verification_limits.append(
                    f"투자통화 교차확인 {count}/3개 — 확산 확정 판정 제외"
                )
                ctx = payload.get("target_currency_confirmation") or {}
                present = {str(x.get("code")) for x in ctx.get("moves", []) if isinstance(x, dict)}
                if present:
                    missing = [x for x in ("MXN", "BRL", "ZAR") if x not in present]
                    if missing:
                        verification_limits.append("미확인 투자통화: " + ", ".join(missing))
                for error in ctx.get("errors", []):
                    if "fallback stale" in str(error) or "stale" in str(error):
                        gap = re.search(r"reference gap=(\d+)s", str(error))
                        age = re.search(r"1m[^;]*?age=(\d+)s", str(error))
                        age5 = re.search(r"5m aligned cross stale: age=(\d+)s", str(error))
                        code = str(error).split(":", 1)[0]
                        parts = []
                        if gap:
                            parts.append(f"5분 기준점 간격 {int(gap.group(1))/60:.1f}분")
                        if age5:
                            parts.append(f"5분 자료 지연 {int(age5.group(1))/60:.1f}분")
                        if age:
                            parts.append(f"1분 자료 지연 {int(age.group(1))/60:.1f}분")
                        verification_limits.append(f"{code}: 최신 기준점 부족" + (" (" + "·".join(parts) + ")" if parts else "") + " — 임의 대체 안 함")
                        break
        except (ValueError, TypeError):
            verification_limits.append("투자통화 교차확인 수량 오류 — 확산 판정 보류")
    real = pending.get("real_rate_overlay") or {}
    if real.get("initialized"):
        if real.get("available") is False:
            verification_limits.append("공식 CPI·실질금리 보조자료 확인 불가 — 보조 판단 제외")
        else:
            us_inputs = real.get("inputs") or {}
            latest_cpi = us_inputs.get("us_cpi_latest_period")
            comparable_cpi = us_inputs.get("us_cpi_period")
            if latest_cpi and comparable_cpi and latest_cpi != comparable_cpi:
                verification_limits.append(
                    f"미국 CPI 최신 {latest_cpi} 전년동월 기준지수 미공개"
                    f" — {comparable_cpi} 비교 가능치만 사용"
                )
                source_lines.append(
                    "- U.S. CPI missing-data notice (BLS): https://www.bls.gov/cpi/factsheets/approximating-missing-data.htm"
                )

    checked = next((x.strip() for x in preamble if x.strip().startswith("조회 시각:")), "")
    if not checked:
        checked = f"조회 시각: {dt.datetime.now(KST).strftime('%Y-%m-%d %H:%M KST')}"

    plain = plain_direction_summary(direction)

    direction_core = key_reasons[:4]
    structural_core: list[str] = []
    if jgb:
        structural_core.append(jgb)
    if cftc:
        structural_core.append(cftc)
    if auction and len(structural_core) < 2:
        structural_core.append(auction)

    lines: list[str] = [
        "현재 판정",
        f"▶ 결론 │ {plain}",
        f"▶ 방향 │ {direction}",
        f"▶ 청산 위험 │ {unwind_text}",
        f"▶ 위험자산 │ {risk_asset}",
        f"▶ 구조적 재구축 │ {pending.get('rebuild_label') or (payload.get('verdict') or {}).get('rebuild_label') or '미확인'}",
        "",
        "방향을 만든 핵심",
        *[f"• {x}" for x in direction_core],
    ]

    if structural_core:
        lines += [
            "",
            "구조적 위험",
            *[f"• {x}" for x in structural_core],
        ]

    if change_items:
        lines += [
            "",
            "이번 변화",
            *[f"• {x}" for x in change_items],
        ]

    if policy_block:
        lines += ["", *policy_block[:-1]]

    if verification_limits:
        lines += ["", "자료 확인 제한", *[f"• {item}" for item in verification_limits]]

    lines += [
        "",
        "방향이 바뀌는 조건",
        *[f"• {x}" for x in next_alert],
        "",
        "출처",
        *source_lines,
        "",
        checked,
    ]

    BODY.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    print("yen_carry_telegram_compact=direction_first")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
