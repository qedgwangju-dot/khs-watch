#!/usr/bin/env python3
from __future__ import annotations

import contextlib
import datetime as dt
import html
import io
import json
import math
import os
import re
import time
from typing import Any

import requests

import korea_market_stress_watch_v15 as v15
import korea_market_stress_delivery as delivery
import korea_market_stress_png as visual

watch = v15.watch
core = v15.core
v10 = core.v10

DUAL_SOURCE_TOLERANCE_EOK = 1.0
FALLBACK_STABILITY_TOLERANCE_EOK = 1.0
FALLBACK_MIN_OBSERVATIONS = 2
FALLBACK_MIN_MINUTES = 10.0
HISTORY_KEEP = 30
RECOVERY_SESSIONS = 10
# Two prior trading dates are context for the earliest three-session sum.
RECOVERY_CONTEXT_SESSIONS = 2
# KRX current public page says same-day final investor trading data are provided after 20:00.
# Use 20:10 KST as a conservative confirmation gate.
FINAL_START = dt.time(20, 10)

# USD/KRW re-alerts: first at the existing +1% / +20 won threshold, then
# re-alert whenever severity worsens by another +0.5%p or +10 won.
FX_STAGE_KRW_BASE = 20.0
FX_STAGE_KRW_STEP = 10.0
FX_STAGE_PCT_BASE = 1.0
FX_STAGE_PCT_STEP = 0.5

_ORIGINAL_ADD_EVENT = watch.add_event
_ORIGINAL_KOSDAQ_HIT_KEYS = v10._kosdaq_hit_keys
_ORIGINAL_MARKET_FLOW_LINES = v10._market_flow_lines
_ORIGINAL_FINAL_PERSIST = v15._persist_final_history
_ORIGINAL_SAFE_LS_PERSIST = v15._safe_persist_ls_history
_ORIGINAL_LS_TOL_EOK = core.LS_DAILY_TOLERANCE_EOK
_ORIGINAL_LS_TOL_PCT = core.LS_DAILY_TOLERANCE_PCT
_ORIGINAL_FETCH_KOSPI_FLOW = watch.fetch_kospi_foreign_flow
_ORIGINAL_FETCH_KOSDAQ_FLOW = v10._fetch_kosdaq_foreign_flow
_ORIGINAL_V15_LOAD_FINAL = v15._load_final_history

_INDEX_HISTORY_URLS = {
    "KOSPI": "https://m.stock.naver.com/api/index/KOSPI/price?pageSize=30&page=1",
    "KOSDAQ": "https://m.stock.naver.com/api/index/KOSDAQ/price?pageSize=30&page=1",
}

_candidate_cache: dict[str, dict[str, Any]] = {}
_recent_trade_dates_cache: dict[str, set[str]] = {}


def _state() -> dict[str, Any]:
    try:
        return watch.load_state() or {}
    except Exception:
        return {}


def _recent_trade_dates(market: str) -> set[str]:
    if market in _recent_trade_dates_cache:
        return set(_recent_trade_dates_cache[market])
    url = _INDEX_HISTORY_URLS[market]
    r = requests.get(url, headers=watch.HEADERS, timeout=20)
    r.raise_for_status()
    rows = r.json()
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"{market} 최근 거래일 목록 조회 실패")
    dates = {
        str(row.get("localTradedAt") or "")[:10]
        for row in rows
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row.get("localTradedAt") or "")[:10])
    }
    if not dates:
        raise RuntimeError(f"{market} 최근 거래일 날짜 없음")
    _recent_trade_dates_cache[market] = set(dates)
    return set(dates)


def _canonical_trade_date(market: str) -> str | None:
    try:
        dates = _recent_trade_dates(market)
        if dates:
            return max(dates)
    except Exception:
        pass
    # A cached close is context, not proof of the current trading date.
    return None


def _sanitized_final_history(market: str) -> list[dict[str, Any]]:
    rows = list(_ORIGINAL_V15_LOAD_FINAL(market)) + list(((_state().get("final_flow_history") or {}).get(market) or []))
    try:
        valid_dates = _recent_trade_dates(market)
    except Exception:
        valid_dates = set()
    latest = _canonical_trade_date(market)
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            d = str(row.get("date") or "")
            value = float(row.get("daily_eok"))
            day = dt.date.fromisoformat(d)
        except Exception:
            continue
        if valid_dates:
            if d not in valid_dates:
                continue
        else:
            if day.weekday() >= 5:
                continue
            if latest and d > latest:
                continue
        if math.isfinite(value):
            out.append({"date": d, "daily_eok": value})
    by_date = {row["date"]: float(row["daily_eok"]) for row in out}
    return [{"date": d, "daily_eok": v} for d, v in sorted(by_date.items())][-HISTORY_KEEP:]


def _three_day_from_confirmed_dates(market: str, trade_date: str, by_date: dict[str, float]) -> float | None:
    """Reject stale 3-day sums when a real KRX trading date is missing.

    A missing date is not a zero-flow day. Index history is used ONLY to
    establish the last three actual trading dates, never to invent a flow.
    """
    try:
        expected = sorted(d for d in _recent_trade_dates(market) if d <= trade_date)[-3:]
    except Exception:
        return None
    if len(expected) != 3 or expected[-1] != trade_date:
        return None
    if any(day not in by_date for day in expected):
        return None
    return sum(float(by_date[day]) for day in expected)


def _recompute_three_day(market: str, trade_date: str, daily_eok: float) -> tuple[float | None, list[dict[str, Any]]]:
    by_date = {row["date"]: float(row["daily_eok"]) for row in _sanitized_final_history(market)}
    by_date[trade_date] = float(daily_eok)
    rows = [{"date": d, "daily_eok": v} for d, v in sorted(by_date.items()) if d <= trade_date][-HISTORY_KEEP:]
    return _three_day_from_confirmed_dates(market, trade_date, by_date), rows


def _canonicalize_flow(original, market: str, now: dt.datetime) -> dict[str, Any]:
    trade_date = _canonical_trade_date(market)
    if not trade_date:
        raise RuntimeError(f"{market} 실제 거래일 원천 조회 실패")
    if trade_date != now.date().isoformat():
        # t1601 has no observation date. At the next session's pre-open it
        # can reset to zero; never relabel that quote as yesterday's flow.
        return {
            "date": trade_date, "daily_eok": 0.0, "daily_krw": 0,
            "three_day_eok": 0.0, "three_day_krw": 0,
            "three_day_available": False, "source": core.LS_GUIDE,
            "source_label": "일자 지정 과거 수급 확인 필요",
            "unavailable": True, "unavailable_reason": "최근 거래일과 조회일이 달라 t1601 장전 초기값 사용 금지",
        }
    flow = original(now)
    validation = flow.get("ls_validation") if isinstance(flow, dict) else None
    status = str((validation or {}).get("status") or "")
    if status == "matched" and str(flow.get("date") or "") != trade_date:
        core._validation.pop(market, None)
        raise RuntimeError(f"{market} 네이버와 실제 거래일 불일치")
    if status == "ls_fallback" and trade_date:
        daily_eok = float(flow.get("daily_eok"))
        if not math.isfinite(daily_eok):
            core._validation.pop(market, None)
            raise RuntimeError(f"{market} LS 수급 숫자 오류")
        if daily_eok == 0 and not any(core.ls.fnum((validation or {}).get(k)) not in (None, 0) for k in ("foreign_buy_eok", "foreign_sell_eok")):
            core._validation.pop(market, None)
            flow["unavailable"] = True
            flow["unavailable_reason"] = "LS 매수·매도·순매수 모두 0 또는 누락 — 실거래 확인 불가"
            flow["three_day_available"] = False
            return flow
        three_eok, rows = _recompute_three_day(market, trade_date, daily_eok)
        flow["date"] = trade_date
        flow["three_day_eok"] = three_eok if three_eok is not None else 0.0
        flow["three_day_krw"] = int(round(three_eok * 100_000_000)) if three_eok is not None else 0
        flow["three_day_available"] = three_eok is not None
        flow["phase"] = f"LS증권 t1601 대체값 · 실제 거래일 {trade_date} 기준"
        if isinstance(validation, dict):
            validation["canonical_trade_date"] = trade_date
            validation["history_count"] = len(rows)
    return flow


def _fetch_kospi_canonical(now: dt.datetime) -> dict[str, Any]:
    return _canonicalize_flow(_ORIGINAL_FETCH_KOSPI_FLOW, "KOSPI", now)


def _fetch_kosdaq_canonical(now: dt.datetime) -> dict[str, Any]:
    return _canonicalize_flow(_ORIGINAL_FETCH_KOSDAQ_FLOW, "KOSDAQ", now)


def _parse_ts(value: Any) -> dt.datetime | None:
    try:
        x = dt.datetime.fromisoformat(str(value))
        if x.tzinfo is None:
            x = x.replace(tzinfo=watch.KST)
        return x.astimezone(watch.KST)
    except Exception:
        return None


def _seed_old_candidate(state: dict[str, Any], market: str) -> dict[str, Any]:
    old = ((state.get("flow_fallback_candidate") or {}).get(market) or {})
    if old:
        return dict(old)
    snap = state.get("snapshot") or {}
    key = "foreign_flow" if market == "KOSPI" else "kosdaq_foreign_flow"
    flow = snap.get(key) or {}
    val = flow.get("ls_validation") if isinstance(flow, dict) else None
    if not isinstance(val, dict) or val.get("status") != "ls_fallback":
        return {}
    try:
        value = float(val.get("ls_daily_eok"))
    except Exception:
        return {}
    return {
        "market": market,
        "date": str(flow.get("date") or ""),
        "checked_at": str(snap.get("checked_at_kst") or state.get("updated_at_kst") or ""),
        "status": "ls_fallback",
        "value_eok": value,
        "observations": 1,
        "stable": False,
        "reason": "직전 정상 실행의 LS 단독 대체값",
    }


def _history_value(state: dict[str, Any], market: str, trade_date: str) -> float | None:
    for row in (state.get("final_flow_history") or {}).get(market) or []:
        if not isinstance(row, dict) or str(row.get("date") or "") != trade_date:
            continue
        try:
            return float(row.get("daily_eok"))
        except Exception:
            return None
    return None


def _ls_fallback_confirmation_count(old: dict[str, Any], current_eok: float, trade_date: str, now: dt.datetime) -> int:
    """Keep an already confirmed same-day LS quote confirmed across restarts."""
    if now.time() < FINAL_START:
        return 0
    prev_ts = _parse_ts(old.get("checked_at"))
    if not prev_ts or prev_ts.time() < FINAL_START or str(old.get("date") or "") != trade_date:
        return 1
    try:
        previous = float(old["value_eok"])
    except (KeyError, TypeError, ValueError):
        return 1
    if abs(float(current_eok) - previous) > FALLBACK_STABILITY_TOLERANCE_EOK:
        return 1
    elapsed = (now - prev_ts).total_seconds() / 60.0
    if elapsed < 0:
        return 1
    if old.get("stable") is True and int(old.get("observations") or 0) >= FALLBACK_MIN_OBSERVATIONS:
        return max(FALLBACK_MIN_OBSERVATIONS, int(old["observations"]))
    if elapsed >= FALLBACK_MIN_MINUTES:
        return max(1, int(old.get("observations") or 1)) + 1
    return 1


def _candidate_for(market: str) -> dict[str, Any]:
    if market in _candidate_cache:
        return _candidate_cache[market]

    now = dt.datetime.now(watch.KST)
    row = dict(core._validation.get(market) or {})
    status = str(row.get("status") or "")
    state = _state()
    old = _seed_old_candidate(state, market)
    trade_date = _canonical_trade_date(market)
    result: dict[str, Any] = {
        "market": market,
        "date": trade_date or "",
        "checked_at": now.isoformat(timespec="seconds"),
        "status": status,
        "stable": False,
        "observations": 0,
        "reason": "교차검증 미완료",
    }

    if not trade_date:
        result["reason"] = "실제 거래일 확인 실패 · 수급 임계치 판정 보류"
        _candidate_cache[market] = result
        return result

    try:
        trade_day = dt.date.fromisoformat(trade_date)
    except Exception:
        result["reason"] = "실제 거래일 형식 오류 · 수급 임계치 판정 보류"
        _candidate_cache[market] = result
        return result

    try:
        current_value = float(row.get("ls_daily_eok"))
    except Exception:
        current_value = None

    historical = _history_value(state, market, trade_date)
    if trade_day < now.date():
        if (
            status in {"matched", "ls_fallback"}
            and current_value is not None
            and historical is not None
            and abs(current_value - historical) <= FALLBACK_STABILITY_TOLERANCE_EOK
        ):
            result.update({
                "value_eok": current_value,
                "stable": True,
                "observations": 2,
                "reason": f"최근 실제 거래일 {trade_date} 확정값 재조회 · 휴장일 신규 일별값 생성 금지",
            })
        else:
            if current_value is not None:
                result["value_eok"] = current_value
            result["reason"] = f"휴장·비거래일 · 최신 실제 거래일 {trade_date} 재조회값은 신규 수급 판정에 사용하지 않음"
        _candidate_cache[market] = result
        return result

    if trade_day > now.date():
        result["reason"] = "거래일 날짜가 현재일보다 미래 · 판정 보류"
        _candidate_cache[market] = result
        return result

    if status == "matched":
        result.update({
            "value_eok": float(row.get("ls_daily_eok") or 0.0),
            "stable": now.time() >= FINAL_START,
            "observations": 2 if now.time() >= FINAL_START else 0,
            "reason": (
                "네이버 장마감값과 LS t1601이 엄격 허용오차 내 일치"
                if now.time() >= FINAL_START
                else "20:10 이전 · KRX 최종 수급 확인 전"
            ),
        })
    elif status == "ls_fallback":
        value = float(row.get("ls_daily_eok") or 0.0)
        observations = _ls_fallback_confirmation_count(old, value, trade_date, now)
        stable = now.time() >= FINAL_START and observations >= FALLBACK_MIN_OBSERVATIONS
        result.update({
            "value_eok": value,
            "observations": observations,
            "stable": stable,
            "reason": (
                "네이버 조회 실패 · 20:10 이후 LS t1601 단독값 2회 연속 안정성 확인 완료"
                if stable
                else (
                    "20:10 이전 · KRX 최종 수급 확인 전"
                    if now.time() < FINAL_START
                    else "네이버 조회 실패 · 20:10 이후 LS t1601 2회 연속 확인 대기"
                )
            ),
        })
    elif status == "mismatch":
        result["reason"] = "네이버와 LS 불일치 · 판정 보류"
    elif status == "ls_unavailable":
        result["reason"] = "LS 교차검증 실패 · 판정 보류"

    if now.time() < FINAL_START:
        result["stable"] = False
        result["observations"] = 0
        result["reason"] = "20:10 이전 · KRX 최종 수급 확인 전"

    _candidate_cache[market] = result
    return result

def _flow_event_allowed(market: str) -> bool:
    return bool(_candidate_for(market).get("stable"))


def _fx_escalation_event(key: str, text: str) -> tuple[str, str]:
    if not (key.startswith("fx_daily_up:") or key.startswith("fx_daily_down:")):
        return key, text

    m = re.search(r"\(([+-]?[0-9,.]+)원,\s*([+-]?[0-9.]+)%\)", text)
    if not m:
        return key, text
    try:
        change_krw = abs(float(m.group(1).replace(",", "")))
        change_pct = abs(float(m.group(2)))
    except Exception:
        return key, text

    stage_krw = 0
    if change_krw >= FX_STAGE_KRW_BASE:
        stage_krw = int((change_krw - FX_STAGE_KRW_BASE) // FX_STAGE_KRW_STEP) + 1
    stage_pct = 0
    if change_pct >= FX_STAGE_PCT_BASE:
        stage_pct = int((change_pct - FX_STAGE_PCT_BASE) // FX_STAGE_PCT_STEP) + 1
    stage = max(stage_krw, stage_pct)
    if stage <= 0:
        return key, text

    prefix, date = key.split(":", 1)
    staged_key = f"{prefix}_stage{stage}:{date}"
    staged_text = text + f" · <b>환율 변화 {stage}단계</b>"
    return staged_key, staged_text


# FX close backfill uses the existing 15:30 Seoul basis and the same
# staged daily / boundary keys as the live watcher. It is not a new trigger.
FX_CLOSE_BACKFILL_DAYS = 7
FX_CLOSE_BACKFILL_SESSIONS = 4
FX_CLOSE_READY_AFTER = dt.time(16, 10)

def _fx_stage_covered(key, keys):
    """A higher or held daily stage already covers a later lower stage."""
    m = re.fullmatch(r"(fx_daily_(?:up|down))_stage(\d+):(\d{4}-\d{2}-\d{2})", key)
    known = set(keys)
    if key in known:
        return True
    if not m:
        return False
    prefix, stage, day = m[1], int(m[2]), m[3]
    if stage == 1 and f"{prefix}:{day}" in known:
        return True
    for x in known:
        n = re.fullmatch(re.escape(prefix)+r"_stage(\d+):"+re.escape(day), str(x))
        if n and int(n[1]) >= stage:
            return True
    return False

def _fx_close_row(row, cutoff):
    day = dt.date.fromisoformat(str(row["date"]))
    value = float(row["value"])
    url = str(row["source"])
    m = re.fullmatch(r"https://ksureapi\.einfomax\.co\.kr/v2/datafeed/ksure/fxview\?id=(\d{12,})", url)
    if (day >= cutoff or day.weekday() >= 5 or not math.isfinite(value)
            or not 900 <= value <= 2500 or not m
            or m[1][:8] != day.strftime("%Y%m%d")
            or not 1500 <= int(m[1][8:12]) <= 1605
            or "15:30" not in str(row.get("basis", ""))):
        raise ValueError("서울 15:30 종가 일자/시장/단위 검증 실패")
    return {"date": day.isoformat(), "value": value, "source": url,
            "basis": "서울외환시장 15:30 USD/KRW 종가"}

def _fx_close_events(prior, current):
    day = current["date"]
    if not prior["date"] < day:
        raise ValueError("종가 비교일 역전")
    p, c = prior["value"], current["value"]
    change = c-p
    pct = (c/p-1)*100
    events = []
    if abs(change) >= 20 or abs(pct) >= 1.0:
        direction = "up" if change > 0 else "down"
        label = "급등" if direction == "up" else "급락"
        key, _ = _fx_escalation_event(
            f"fx_daily_{direction}:{day}",
            f"원/달러 일간 {label}: {p:,.1f}원 → {c:,.1f}원 ({change:+,.1f}원, {pct:+.2f}%)")
        events.append((key, f"일간 {label}"))
    if p < 1400 <= c:
        events.append((f"fx_1400_up:{day}", "1,400원 상향 돌파"))
    if p > 1350 >= c:
        events.append((f"fx_1350_down:{day}", "1,350원 하향 돌파"))
    return [{"event": key, "date": day, "previous_date": prior["date"],
             "previous": p, "value": c, "change_krw": round(change, 4),
             "change_pct": round(pct, 6), "label": label,
             "source": current["source"], "previous_source": prior["source"],
             "status": "ready"} for key, label in events]

def _fetch_fx_recovery_close(cutoff):
    """Bounded read-only recovery, same K-SURE/Infomax 15:30 close source.
    Inspect at most 4 recent pages; never substitute a bank fixing or NDF."""
    from bs4 import BeautifulSoup
    v14 = v15.v14
    newest = None
    for page in range(1, 5):
        resp = requests.get(v14.KSURE_FX_LIST.format(page=page), headers=watch.HEADERS, timeout=5)
        resp.raise_for_status()
        rows = []
        for anchor in BeautifulSoup(resp.text, "html.parser").find_all("a", href=True):
            m = re.search(r"fxview\?id=(\d{12,})", str(anchor["href"]))
            if not m:
                continue
            ident = m[1]
            try:
                day = dt.datetime.strptime(ident[:8], "%Y%m%d").date()
                tm = int(ident[8:12])
            except ValueError:
                continue
            title = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True))
            if (day >= cutoff or not 1500 <= tm <= 1605
                    or not any(x in title for x in ("외국환시세", "달러-원", "원/달러"))
                    or not any(x in title for x in ("15:30", "15.30", "서울장 마감", "마감", "기준가"))):
                continue
            rows.append((day, tm, ident, title))
        if not rows:
            continue
        newest = max([x[0] for x in rows] + ([newest] if newest else []))
        candidates = sorted((x for x in rows if x[0] == newest),
                            key=lambda x: (v14._extract_krw_rate(x[3]) is not None, x[1]), reverse=True)
        for day, _, ident, title in candidates[:3]:
            rate = v14._extract_krw_rate(title)
            url = v14.KSURE_FX_VIEW.format(id=ident)
            if rate is None:
                try:
                    rr = requests.get(url, headers=watch.HEADERS, timeout=5)
                    rr.raise_for_status()
                    rate = v14._extract_krw_rate(BeautifulSoup(rr.text, "html.parser").get_text(" ", strip=True))
                except requests.RequestException:
                    continue
            if rate is not None:
                return _fx_close_row({"date": day.isoformat(), "value": rate, "source": url,
                                      "basis": "서울외환시장 15:30 USD/KRW 종가"}, cutoff)
        # A failed newer close must not be replaced by a convenient older one.
    raise RuntimeError("최근 서울 15:30 종가 조회/검증 실패")


# Recovery bootstrap only: actual dated 15:30 references preserved in the
# previously successful production snapshots, not current rates or fixtures.
# Both snapshot commits predate this patch; their exact source links and
# comparison_valid=true were independently checked during the incident audit.
FX_CLOSE_RECOVERY_BOOTSTRAP = {
    "2026-12-11": {"date": "2026-12-11", "value": 1327.7,
        "source": "https://ksureapi.einfomax.co.kr/v2/datafeed/ksure/fxview?id=20261211153330228",
        "basis": "서울외환시장 15:30 USD/KRW 종가",
        "verified_at_kst": "2026-12-14T22:53:25+09:00",
        "state_commit": "700c6f4802f637e7f16d9befeba8c2f1298cb40d"},
    "2026-12-14": {"date": "2026-12-14", "value": 1322.3,
        "source": "https://ksureapi.einfomax.co.kr/v2/datafeed/ksure/fxview?id=20261214153051254",
        "basis": "서울외환시장 15:30 USD/KRW 종가",
        "verified_at_kst": "2026-12-15T12:36:30+09:00",
        "state_commit": "d1fed5635fb60e580a2ae423f2ccb5b17db4d4b7"},
}

def _fx_snapshot_previous(snapshot, cutoff):
    fx = (snapshot or {}).get("usdkrw") or {}
    if fx.get("comparison_valid") is not True:
        return None
    day = dt.date.fromisoformat(str(fx["date"]))
    if day > cutoff:
        return None
    return _fx_close_row({"date": fx["prev_date"], "value": fx["prev_value"],
                          "source": fx["seoul_close_source"], "basis": fx["comparison_basis"]}, day)

def _previous_weekday(cutoff):
    day = cutoff-dt.timedelta(days=1)
    while day.weekday() >= 5:
        day -= dt.timedelta(days=1)
    return day

def _fx_cached_exact_previous(history, cutoff):
    # If official discovery fails, only an exact previously verified weekday
    # reference is allowed. Never use a more convenient older row.
    row = history.get(_previous_weekday(cutoff).isoformat())
    if not row:
        return None
    return _fx_close_row(row, cutoff)

def _recover_fx_closes(pending, old, book, now, fetcher=None):
    fetcher = fetcher or _fetch_fx_recovery_close
    confirmed = set(delivery.confirmed_keys(old, book))
    effective = set(delivery.effective_keys(old, book))
    queue = {k: dict(x) for k, x in (old.get("fx_close_recovery_queue") or {}).items()}
    history = {k: dict(x) for k, x in (old.get("fx_close_recovery_history") or {}).items()}
    # The archive dates are historical evidence only. Do not let the test
    # fetcher access production history or overwrite a verified correction.
    if fetcher is _fetch_fx_recovery_close:
        for key,row in FX_CLOSE_RECOVERY_BOOTSTRAP.items():
            history.setdefault(key,dict(row))
    for snapshot in (old.get("snapshot"),pending.get("snapshot")):
        try:
            row = _fx_snapshot_previous(snapshot,now.date())
            if row and row["date"] not in history:
                history[row["date"]] = row
        except (ValueError, KeyError, TypeError):
            pass
    for key in list(queue):
        if _fx_stage_covered(key, confirmed):
            queue.pop(key)
    lower = max(dt.date.fromisoformat(JOURNAL_CUTOVER),
                now.date()-dt.timedelta(days=FX_CLOSE_BACKFILL_DAYS))
    cutoff = now.date() + (dt.timedelta(days=1) if now.time() >= FX_CLOSE_READY_AFTER and now.weekday() < 5 else dt.timedelta())
    health = {"status": "checked", "checked_at_kst": now.isoformat(timespec="seconds"),
              "verified_pairs": [], "errors": []}
    def load(cut):
        # Historical, not a live quote: validate persisted exact observation
        # before use. The most recent close is always checked anew.
        try:
            row = _fx_close_row(fetcher(cut), cut)
        except (RuntimeError, requests.RequestException, ValueError) as exc:
            row = _fx_cached_exact_previous(history, cut)
            if row is None:
                raise
            health.setdefault("verified_archive_fallback", []).append({"date":row["date"],"lookup_error":type(exc).__name__})
        day = row["date"]
        prior = history.get(day)
        if prior and abs(float(prior["value"])-row["value"]) > 0.0001:
            for item in queue.values():
                if day in (item.get("date"), item.get("previous_date")):
                    item["status"] = "value_conflict_hold"
            raise ValueError("확정 종가 변경 감지 — 자동 정정 발송 보류")
        history[day] = {**(history.get(day) or {}),**row}
        return row
    try:
        # The same-run validated prior Seoul close avoids repeating the live
        # provider query before 16:10. After close re-query the dated source.
        fx = (pending.get("snapshot") or {}).get("usdkrw") or {}
        current = None
        if cutoff == now.date() and fx.get("comparison_valid") is True and fx.get("date") == now.date().isoformat():
            try:
                current = _fx_close_row({"date": fx["prev_date"], "value": fx["prev_value"],
                    "source": fx["seoul_close_source"], "basis": fx["comparison_basis"]}, cutoff)
                previous = history.get(current["date"])
                if previous and abs(float(previous["value"])-current["value"]) > .0001:
                    current = None
                elif current:
                    history[current["date"]] = current
            except (KeyError, ValueError, TypeError):
                current = None
        current = current or load(cutoff)
        # Do not label a stale observation as today's close.
        health["latest_close_date"] = current["date"]
        if now.date()-dt.date.fromisoformat(current["date"]) > dt.timedelta(days=5):
            raise RuntimeError("최근 종가 신선도 검증 실패")
        for _ in range(FX_CLOSE_BACKFILL_SESSIONS):
            day = dt.date.fromisoformat(current["date"])
            if day < lower:
                break
            # Use a previously verified exact adjacent pair only, not merely
            # an arbitrary older observation in the cache.
            old_pair = (old.get("fx_close_recovery_pairs") or {}).get(current["date"])
            prior = None
            if old_pair and old_pair.get("current_value") == current["value"]:
                prev_row = history.get(old_pair.get("previous_date"))
                if prev_row and prev_row.get("value") == old_pair.get("previous_value"):
                    prior = _fx_close_row(prev_row, day)
            prior = prior or load(day)
            if (day-dt.date.fromisoformat(prior["date"])).days > 7:
                raise ValueError("전 거래일 종가 간격 검증 실패")
            pairs = pending.setdefault("fx_close_recovery_pairs", dict(old.get("fx_close_recovery_pairs") or {}))
            pairs[current["date"]] = {"current_value": current["value"], "previous_date": prior["date"], "previous_value": prior["value"]}
            health["verified_pairs"].append([prior["date"], current["date"]])
            for item in _fx_close_events(prior, current):
                key = item["event"]
                if _fx_stage_covered(key, confirmed):
                    continue
                if _fx_stage_covered(key, effective):
                    # A higher ambiguous stage must not cause another send.
                    item["status"] = "delivery_hold"
                if key in queue:
                    prev = queue[key]
                    if any(prev.get(k) != item.get(k) for k in ("previous", "value", "previous_date")):
                        prev["status"] = "value_conflict_hold"
                else:
                    queue[key] = item
            current = prior
    except Exception as exc:
        health["status"] = "partial_or_unavailable"
        health["errors"].append(type(exc).__name__)
    # Keep pending evidence even on retrieval failure. Never age out a held
    # receipt or mistake a missing quote for a verified lack of signal.
    pending["fx_close_recovery_history"] = {k:v for k,v in sorted(history.items())[-12:]}
    pairs = pending.get("fx_close_recovery_pairs") or old.get("fx_close_recovery_pairs") or {}
    pending["fx_close_recovery_pairs"] = {k:v for k,v in sorted(pairs.items())[-12:]}
    pending["fx_close_recovery_queue"] = queue
    pending["fx_close_recovery_health"] = health
    print("market_stress_fx_recovery "+json.dumps({**health,"pending_keys":sorted(queue)},ensure_ascii=False), flush=True)
    return queue

# The economic exposure map is deliberately independent of alert eligibility
# and observed share prices. These are screening candidates, not verified
# current company-specific net FX positions or buy/sell recommendations.
# Each direction has an explicit verdict; mixed/demand effects are not flipped.
FX_IMPACT_GROUPS = [
    ("반도체·메모리", "benefit", "burden", [("삼성전자","005930"),("SK하이닉스","000660")], "달러 판가·국내 원화 비용; 수입 장비/소재·해외 공장·재고 시차"),
    ("전자부품·반도체 소부장", "benefit", "burden", [("삼성전기","009150"),("LG이노텍","011070"),("한미반도체","042700")], "외화 판매 기업만; 국내 계약·달러 소재·장비비·자연헤지 차이"),
    ("자동차·부품", "benefit", "burden", [("현대차","005380"),("기아","000270"),("현대모비스","012330"),("HL만도","204320")], "국내 생산 수출; 해외 현지생산/원가·관세·판매보증충당부채·원/엔"),
    ("전력기기·수출기계", "benefit", "burden", [("HD현대일렉트릭","267260"),("효성중공업","298040"),("LS ELECTRIC","010120")], "달러 수주·원화 제조비; 수주 환율·구리/전기강판·현지공장·헤지"),
    ("조선·기자재", "conditional", "conditional", [("HD현대중공업","329180"),("삼성중공업","010140"),("HD한국조선해양","009540"),("한화오션","042660")], "미헤지 달러 수주분만 상승 유리/하락 불리; 헤지한 수주잔고·계약자산과 신규 수주 구분"),
    ("방산", "conditional", "conditional", [("한화에어로스페이스","012450"),("현대로템","064350"),("LIG넥스원","079550"),("한국항공우주","047810")], "수출 계약통화·원가·헤지에 따라 양방향; 계약/인도/매출 시차와 현지조달"),
    ("화장품 수출·제조", "benefit", "burden", [("실리콘투","257720"),("에이피알","278470"),("한국콜마","161890"),("코스맥스","192820"),("코스메카코리아","241710")], "해외 판매/원화 제조비; 현지통화·해외 법인 비용·유통수수료·수입 원료"),
    ("수출 식품·담배", "benefit", "burden", [("삼양식품","003230"),("KT&G","033780")], "외화 순매출이 양수인 경우; 곡물/잎담배 수입·해외공장·현지통화"),
    ("의약품·위탁생산 수출", "conditional", "conditional", [("삼성바이오로직스","207940"),("셀트리온","068270"),("에스티팜","237690"),("SK바이오팜","326030")], "달러 계약·국내 생산은 상승 유리; 해외 생산/판매 비용·계약 환율·기술료·승인 변수가 우선"),
    ("게임·콘텐츠", "conditional", "conditional", [("크래프톤","259960"),("엔씨소프트","036570"),("하이브","352820")], "외화 순매출/로열티 양수 여부; 플랫폼 수수료·해외 제작비·현지 법인"),
    ("이차전지·소재", "conditional", "conditional", [("LG에너지솔루션","373220"),("삼성SDI","006400"),("에코프로비엠","247540")], "달러 매출과 리튬/니켈 수입·현지 생산/보조금 상쇄; 물량·가동률·메탈 연동이 우선"),
    ("항공", "burden", "benefit", [("대한항공","003490"),("제주항공","089590"),("진에어","272450"),("아시아나항공","020560")], "달러 유류/리스/정비·순외화부채; 외화 여객/화물수입·유류할증·헤지 상쇄"),
    ("해외여행", "burden", "benefit", [("하나투어","039130"),("모두투어","080160"),("노랑풍선","104620")], "원화 구매력과 해외상품 비용; 출국 예약·항공 운임·목적지 통화·수요"),
    ("전기·가스", "burden", "benefit", [("한국전력","015760"),("한국가스공사","036460")], "연료/LNG 수입·외화부채; 요금 조정·미수금·해외 자원개발·1~수개월 시차"),
    ("내수 식품·제분", "burden", "benefit", [("CJ제일제당","097950"),("대상","001680"),("롯데웰푸드","280360"),("농심","004370"),("대한제분","001130")], "곡물·유지·수입 원재료/외화부채; 해외 사업과 재고·가격 전가 구분"),
    ("사료·축산", "burden", "benefit", [("팜스코","036580"),("선진","136490"),("한일사료","005860")], "옥수수/대두박 수입비; 곡물 선물·운임·판매가와 축산 시황"),
    ("제지·펄프·포장", "burden", "benefit", [("한솔제지","213500"),("무림P&P","009580"),("태림포장","011280")], "달러 펄프·에너지비; 자체 펄프 생산/수출 및 원지·판가 상쇄"),
    ("수입 유통·소비재", "conditional", "conditional", [("이마트","139480"),("신세계","004170"),("현대백화점","069960")], "수입상품 원가 및 구매력은 하락 유리; 해외 매출·직매입/수수료 구조·소비량"),
    ("일관제철·내수 철강", "conditional", "conditional", [("POSCO홀딩스","005490"),("현대제철","004020")], "철광석/원료탄 순수입 사업은 하락 유리; 달러 수출·제품가격·그룹 다른 사업"),
    ("수출 강관·가공철강", "conditional", "conditional", [("세아제강","306200"),("휴스틸","005010")], "국내 조달 외화 수출은 상승 유리; 수입소재·미국 생산·관세·판매가"),
    ("정유·석유화학·비철", "conditional", "conditional", [("S-OIL","010950"),("롯데케미칼","011170"),("대한유화","006650"),("고려아연","010130")], "원유/나프타/광석과 제품 모두 외화 가능; 제품-원료 가격차·재고손익·순외화부채"),
    ("해운", "conditional", "conditional", [("HMM","011200"),("팬오션","028670"),("대한해운","005880")], "달러 운임과 달러 선박유·용선료 동시 노출; 선박 소유/용선·운임/할증료 계약과 순외화부채"),
    ("육운·택배·항만하역", "conditional", "conditional", [("CJ대한통운","000120"),("한진","002320"),("KCTC","009070"),("세방","004360")], "내수 운임과 수입 연료비는 하락 유리; 국제물류 외화매출·외주 부담·유류 연동 계약은 별도"),
    ("원양어업", "conditional", "conditional", [("신라교역","004970"),("동원수산","030720"),("사조산업","007160"),("동원산업","006040")], "참치 판매 결제통화와 해외급유·선박부품 비용 동시 노출; 어획량·판매가·순외화노출"),
    ("인터넷·클라우드", "conditional", "conditional", [("NAVER","035420"),("카카오","035720")], "국내 원화 서비스 매출 대비 달러 서버/가속기·클라우드 비용은 하락 유리; 해외사업·엔화와 장기 사용계약 별도"),
    ("외국인 관광·카지노", "indirect", "indirect", [("호텔신라","008770"),("파라다이스","034230"),("GKL","114090")], "원화 약세는 방한 가격경쟁력에 우호적, 강세는 반대 가능; 실제 입국객/객단가·면세 매입비"),
    ("은행·증권·내수", "indirect", "indirect", [("KB금융","105560"),("신한지주","055550"),("키움증권","039490")], "원화 약세 위험회피/수입물가/자금 이탈, 강세 구매력·수급 개선 가능; 금리/신용·자본규제 우선"),
]
FX_COSMETIC_ETFS = [("SOL 화장품TOP3플러스","0008T0"),("TIGER 화장품","228790"),("HANARO K-뷰티","479850")]

# Dated evidence, not a live earnings estimate. Each source is rechecked for
# expected content on a new alert/preview. A changed or unavailable page does
# not promote the old value to a new observation.
FX_IMPACT_SOURCES = [
    ("kita","한국무역협회 2026 연구","https://www.kita.net/researchTrade/report/tradeFocus/tradeFocusDetail.do?ContentsID=KI_cmercReport_01_2939&no=2939",("61.8","19.9","수익성")),
    ("bok","한국은행 환율·수출입물가 설명","https://www.bok.or.kr/portal/bbs/B0000218/view.do?menuNo=200&nttId=10017507",("환율","수입물가")),
    ("auto","현대차 2026-10-29 공식 3분기 실적","https://www.hyundaimotorgroup.co.kr/ko/news/hyundai-motor-company-2026-q3-earnings",("1,423","2조 6,772","환율")),
    ("kal","대한항공 2026-08-14 반기보고서(KIND)","https://kind.krx.co.kr/external/2026/08/14/002342/20260814008128/11012.htm",("순외화부채","560억원","160억원")),
    ("kal_ind","대한항공 민감도 독립 보도 2026-09-06","https://www.fnnews.com/news/202609061828488872",("560억원","160억원","대한항공")),
    ("food","삼양식품 2026-11-06 공식 3분기 실적","https://www.samyangfoods.com/kor/publicity/press/view.do?seq=1379",("7,918","6,608","해외매출")),
    ("ship","조선 환헤지 2026-10-29 독립 보도","https://news.bizwatch.co.kr/article/industry/2026/10/29/0047",("삼성중공업","환헤지","선물환")),
    ("beauty","화장품 환율 민감도 2026-09-09 보도","https://view.asiae.co.kr/article/2026090914313128553",("21.8","0.7","0.8","환율")),
    ("auto_old","완성차 충당부채·환율 2026-09-07 증권사 추정 보도","https://www.yna.co.kr/view/AKR20260907020500008",("충당","1,350","유안타")),
    ("sectors","업종별 원화강세 사례 2026-09-06 보도","https://www.yna.co.kr/view/AKR20260904167300008",("철강","항공","환율")),
]

def _fx_impact_directions(keys):
    out=[]
    for k in keys:
        m=re.fullmatch(r"fx_(?:daily_(up|down)(?:_stage\d+)?|1400_(up)|1350_(down)):\d{4}-\d{2}-\d{2}",str(k))
        if m:
            d=next(x for x in m.groups() if x)
            if d not in out:out.append(d)
    return out

def _fx_quote_checked(row,code,name,now,bounds):
    if not isinstance(row,dict) or not bounds:return None
    opened,closed=bounds
    raw=str(row.get("localTradedAt") or "").strip()
    if not re.match(r"^\d{4}-\d\d-\d\d[T ]\d\d:\d\d",raw):return None
    try:
        stamp=dt.datetime.fromisoformat(raw.replace("Z","+00:00"))
        stamp=stamp.replace(tzinfo=watch.KST) if stamp.tzinfo is None else stamp.astimezone(watch.KST)
        p=row.get("closePrice") or row.get("currentPrice")
        rate=row.get("fluctuationsRatio")
        if rate in (None,""):rate=row.get("changeRate")
        price=float(str(p).replace(",",""));pct=float(str(rate).replace(",","").replace("%",""))
    except (ValueError,TypeError):return None
    returned=row.get("itemCode") or row.get("stockCode")
    if code!="KOSPI" and returned not in (None,"",code):return None
    if not(math.isfinite(price) and price>0 and math.isfinite(pct) and abs(pct)<=100):return None
    if stamp.date()!=now.date() or stamp<opened or stamp>now+dt.timedelta(seconds=5):return None
    if now>=closed:
        if str(row.get("marketStatus") or "").upper() not in ("CLOSE","CLOSED") or not closed-dt.timedelta(minutes=1)<=stamp<=closed+dt.timedelta(minutes=5):return None
        basis="정규장 종가"
    else:
        if stamp>closed or now-stamp>dt.timedelta(minutes=5):return None
        basis="장중"
    return {"code":code,"name":name,"price":price,"pct":pct,"observed":stamp.isoformat(timespec="seconds"),"basis":basis}

def _fx_impact_collect(now, include_market=True):
    from concurrent.futures import ThreadPoolExecutor
    from bs4 import BeautifulSoup
    from krx_session_calendar import session_bounds
    result={"checked_at":now.isoformat(timespec="seconds"),"sources":{},"quotes":{},"market_basis":"미확인"}
    def source(item):
        key,_,url,markers=item
        try:
            rr=requests.get(url,headers=watch.HEADERS,timeout=(3,5));rr.raise_for_status()
            raw=BeautifulSoup(rr.text,"html.parser").get_text(" ",strip=True)
            norm=lambda x:re.sub(r"\s+","",str(x))
            valid=all(norm(m) in norm(raw) for m in markers)
            return key,"이번 원문 문구 재확인" if valid else "이번 원문 수치/문구 재확인 불완전"
        except Exception as exc:return key,"이번 원문 조회 실패("+type(exc).__name__+")"
    def quote(item):
        name,code=item
        try:
            url="https://m.stock.naver.com/api/index/KOSPI/basic" if code=="KOSPI" else "https://m.stock.naver.com/api/stock/"+code+"/basic"
            rr=requests.get(url,headers=watch.HEADERS,timeout=(3,5));rr.raise_for_status()
            stamp=dt.datetime.now(watch.KST)
            q=_fx_quote_checked(rr.json(),code,name,stamp,session_bounds(stamp.date()))
            return code,q
        except Exception:return code,None
    # Market samples are deliberately limited: up to two representatives per
    # group plus the prior beauty ETF basket. The full company map is retained.
    items=[("코스피","KOSPI")]+[x for row in FX_IMPACT_GROUPS for x in row[3][:2] if x[1]]+FX_COSMETIC_ETFS
    items=list({code:(name,code) for name,code in items}.values())
    try:bounds=session_bounds(now.date())
    except Exception:bounds=None
    can_market=bool(include_market and bounds and now>=bounds[0])
    with ThreadPoolExecutor(max_workers=12) as pool:
        checks=[pool.submit(source,item) for item in FX_IMPACT_SOURCES]
        qs=[pool.submit(quote,item) for item in items] if can_market else []
        for f in checks:
            k,s=f.result();result["sources"][k]=s
        for f in qs:
            k,q=f.result()
            if q is not None:result["quotes"][k]=q
    result["market_requested"]=len(items) if can_market else 0
    result["market_verified"]=len(result["quotes"])
    result["market_basis"]="네이버 원천시각·동일 거래일·정규장 검증" if can_market else "과거 사건/정규장 전 또는 휴장: 당일 주가 비교 생략"
    print("market_stress_fx_impact_sources "+json.dumps({"sources":result["sources"],"requested":result["market_requested"],"verified":result["market_verified"]},ensure_ascii=False),flush=True)
    return result

def _fx_impact_sensitivity(net_usd,move_krw):
    """Example of linear signed exposure; not EPS/operating profit."""
    return float(net_usd)*float(move_krw)/100_000_000

def _fx_observed_context(snapshot,historical=False):
    if historical:return ["• 과거 관측일의 동시간대 거시·수급 자료 미확보 시 오늘 자료를 원인으로 붙이지 않습니다."]
    out=[]
    fx=snapshot.get("usdkrw") or {}
    date=str(fx.get("date") or "")
    if fx.get("comparison_valid") is True:
        try:
            out.append(f"• 환율 실제 판정: {fx['prev_date']} 서울 15:30 {float(fx['prev_value']):,.1f}원 → {date} 조회 {float(fx['value']):,.1f}원 ({float(fx['change_krw']):+,.1f}원 / {float(fx['change_pct']):+.2f}%). 조회 시각과 실제 원천 관측시각은 구별.")
        except (KeyError,ValueError,TypeError):pass
    for label,key in (("코스피","foreign_flow"),("코스닥","kosdaq_foreign_flow")):
        row=snapshot.get(key) or {}
        if row.get("date")==date and not row.get("unavailable") and row.get("finality") in ("잠정","확정"):
            try:
                val=float(row["daily_eok"])
                if math.isfinite(val):out.append(f"• {label} 외국인 {date} {row['finality']} 순수급 {val:+,.0f}억원. 환전·역송금 실행액과는 다릅니다.")
            except (KeyError,ValueError,TypeError):pass
    row=snapshot.get("ust10") or {}
    try:
        if row.get("date") and row.get("prev_date"):
            out.append(f"• 미 국채 10년물 관측 {row['prev_date']} → {row['date']}: {float(row['prev_value']):.2f}% → {float(row['value']):.2f}% ({float(row['change_bp']):+,.1f}bp). 한국 장중과 동시간대 아님.")
    except (KeyError,ValueError,TypeError):pass
    row=snapshot.get("policy_spread") or {}
    try:
        if row.get("date"):
            out.append(f"• 정책금리 {row['date']}: 미국 상단 {float(row['fed_upper']):.2f}% / 한국 {float(row['bok_base']):.2f}% / 차이 {float(row['spread_pp']):+.2f}%p. 정책 수준이지 당일 인과 증거 아님.")
    except (KeyError,ValueError,TypeError):pass
    if not out:out.append("• 이번 환율 원인 검증자료 미확인. 가설을 확인된 원인처럼 쓰지 않습니다.")
    return out

def _fx_impact_render(directions,fx=None,context=None,historical=False):
    directions=list(dict.fromkeys(d for d in directions if d in ("up","down")))
    if not directions:return ""
    ctx=context or {};fx=fx or {}
    actual=" / ".join("상승(원화 약세)" if d=="up" else "하락(원화 강세)" for d in directions)
    lines=["<b>원·달러 양방향 업종·기업 영향</b>",
           f"• 이번 경보 방향: <b>{actual}</b> · "+("과거 확정 종가 복구" if historical else "기존 환율 경보"),
           "• 실적 구조와 당일 주가 반응을 분리합니다. 아래 기업은 사업구조 조사 후보이며 현재 순외화노출·계약·헤지 전수 확인 또는 매수 추천이 아닙니다.",
           "• 직접 영업효과 ≈ (외화 영업수입−외화 영업지출)×환율 변화. 외화자산/부채 평가손익, 헤지 결제, 해외법인 환산은 별도. 평균환율·기말환율·계약환율 구분."]
    direction=directions[0] if len(directions)==1 else None
    if direction:
        idx=1 if direction=="up" else 2
        for category,title in (("benefit","수혜 가능(순외화유입·순외화지출 구조에 따라)"),("burden","피해·실적 부담 가능"),("conditional","조건부·기업별 상반"),("indirect","간접·수급/수요 경로")):
            lines+=["",f"<b>{title}</b>"]
            for name,up,down,companies,why in FX_IMPACT_GROUPS:
                if (up if idx==1 else down)!=category:continue
                names="·".join(n+("("+c+")" if c else "") for n,c in companies)
                lines.append("• "+html.escape(name+": "+names))
                lines.append("  ↳ "+html.escape(why))
    else:
        lines+=["","<b>상승 / 하락 방향별 분리</b>"]
        labels={"benefit":"수혜 가능","burden":"부담 가능","conditional":"조건부","indirect":"간접"}
        for name,up,down,companies,why in FX_IMPACT_GROUPS:
            lines.append("• "+html.escape(name+" | 상승 "+labels[up]+" / 하락 "+labels[down]+" | "+"·".join(n for n,_ in companies)))
            lines.append("  ↳ "+html.escape(why))
    lines += ["","<b>기업별 실제 근거·반대 사례</b>",
              "• 현대차 2026년 3분기 공식: 평균 환율 1,423원(+2.8% 전년 대비), 영업이익 2조6,772억원. 환율·원가·하이브리드 구성의 복합 효과. 환율 단독 기여 아님.",
              "• 완성차 2026-09-07 유안타증권 과거 시나리오: 기말환율 하락의 충당부채 감소가 수출마진 악화를 일시 상쇄; 상승 시 충당금 반대 효과. 당시에 추정한 2023Q1~2026Q2 영업이익 효과 현대차 3.7조원·기아 4.3조원은 현재 전망 아님.",
              "• 삼양식품 2026년 3분기 공식 해외매출 6,608억원 / 매출 7,918억원(약 83.5%, 반올림값 역산). 해외매출 비중은 달러 순노출 비중과 다름. 내수 곡물 수입 업체와 방향이 다를 수 있음.",
              "• 삼성중공업 2026-10-29 보도: 외화 노출 물량에 높은 환헤지 원칙. 조선사 전부를 동일 고환율 수혜로 분류 금지. 신규 수주 환율과 기존 헤지 환율·선물환 평가/결제 분리.",
              "• 화장품 2026-09-09 보도 인용 한국투자증권 추정: 원/달러 5% 하락 시 업종 영업이익률 -0.7~-0.8%p 가능; 7월 미국향 수출 비중 21.8%. 과거 가정이며 현재 확정 전망 아님.",
              "• 철강: 일관제철의 원료 수입과 수출 강관의 외화 판매를 분리. 정유·석화·해운·이차전지는 달러 매출과 원가 동시 노출로 순효과를 단정하지 않음.",
              "• 대한항공 2026년 6월말 반기 공시 기준: 환율 10원당 외화평가손익 약 560억원, 연간 예상 달러 부족에 따른 현금 변동 약 160억원. 영업이익과 합산 금지; 이후 포지션 변동 미확인."]
    if fx.get("comparison_valid") is True or historical:
        try:delta=float(fx["change_krw"])
        except (KeyError,ValueError,TypeError):delta=None
        if delta is not None and math.isfinite(delta):
            lines.append(f"  ↳ 이번 {delta:+.1f}원 변화만 단순 적용(6월말 포지션 고정): 평가손익 {_fx_impact_sensitivity(-5_600_000_000,delta):+,.0f}억원, 연간 예상 현금지출 {_fx_impact_sensitivity(1_600_000_000,delta):+,.0f}억원. 실제 당일 실적 아님.")
    lines.append("• 무역협회 2026 연구: 환율 상승 시 단기 이익률 개선 수출기업 61.8%, 장기 생산비 상승을 판매가에 미반영하면 19.9%. 고환율 장기화의 원가·수요 역풍 확인.")
    lines+=["","<b>실제 주가 반응·검증 상태</b>"]
    if historical:
        lines.append("• 과거 사건 시점의 확정 주가를 이번 실행에서 확보하지 않았습니다. 오늘 주가를 과거 반응으로 대체하지 않습니다.")
    else:
        q=ctx.get("quotes") or {};idx=q.get("KOSPI")
        lines.append("• 조회시각 "+html.escape(str(ctx.get("checked_at") or "미확인"))+" / "+html.escape(str(ctx.get("market_basis") or "시세 조회 미확인"))+f" / {ctx.get('market_verified',0)}/{ctx.get('market_requested',0)} 확인. 민간 시세(독립 거래소 검증 아님).")
        if idx:lines.append(f"• 코스피 {idx['price']:,.2f} ({idx['pct']:+.2f}%) · "+html.escape(idx["observed"])+" "+idx["basis"])
        if q:
            for name,_,_,companies,_ in FX_IMPACT_GROUPS+[("화장품 ETF","","",FX_COSMETIC_ETFS,"")]:
                found=[]
                # Codes not requested are not falsely described as failed.
                for n,c in (companies if name=="화장품 ETF" else companies[:2]):
                    if not c:continue
                    item=q.get(c)
                    if not item:
                        found.append(html.escape(n)+" 미확인");continue
                    stamp=dt.datetime.fromisoformat(item["observed"])
                    rel=""
                    if idx:
                        its=dt.datetime.fromisoformat(idx["observed"])
                        if item["basis"]==idx["basis"] and stamp.date()==its.date() and abs((stamp-its).total_seconds())<=300:
                            rel=f", 코스피 대비 {item['pct']-idx['pct']:+.2f}%p"
                    found.append(html.escape(n)+f" {item['price']:,.0f}원({item['pct']:+.2f}%"+rel+") "+stamp.strftime("%H:%M")+" "+item["basis"])
                if found:lines.append("• "+html.escape(name)+": "+" / ".join(found))
        else:lines.append("• 검증 가능한 당일 종목 표본 없음. 업종 주가 방향·상대강도를 미확인으로 유지.")
    lines += ["• 환율 원천시각이 미제공되거나 주식 관측시점과 다르면 동시 움직임 단정 금지. 대표 표본은 업종 전체 수익률이 아니며 주가 원인은 별도 검증.",
              "", "<b>원인·향후 체크</b>"]
    lines.extend(_fx_observed_context(ctx.get("snapshot") or {},historical))
    lines += [
              "• 상승: 미국 금리/달러 강세, 외국인 순매도·역송금, 수입 결제, 유가/위험회피를 각각 확인. 수출 환산에 유리해도 외국인 이탈·수요 위축이면 주가 하락 가능.",
              "• 하락: 수출대금 환전·외국인 유입·달러 약세·금리차 변화 여부 확인. 원가 절감은 구매·재고·판매가 전가 시차가 있고, 외화평가손익은 기말에 반영.",
              "• 다음 확인: 실제 15:30 종가/평균환율, 달러인덱스·미국/한국 금리, 원/엔·유로, 유가·곡물, 외국인 확정 수급, 기업 공시의 외화 매출/지출·외화부채·환헤지·계약통화. 근거 없는 기업별 이익률 수치 금지.",
              "", "<b>근거·이번 조회 상태</b>"]
    for key,label,url,_ in FX_IMPACT_SOURCES:
        status=(ctx.get("sources") or {}).get(key,"발표 당시 확인 자료 / 이번 재조회 미실시")
        lines.append('• <a href="'+html.escape(url,quote=True)+'">'+html.escape(label)+'</a> · '+html.escape(status))
    return "\n".join(lines)

def _fx_context_for_alert(keys,pending,now,evidence=None):
    ds=_fx_impact_directions(keys)
    if not ds:return ""
    fx=(pending.get("snapshot") or {}).get("usdkrw") or {}
    days={str(k).rsplit(":",1)[-1] for k in keys if _fx_impact_directions([k])}
    historical=bool(days and any(day!=now.date().isoformat() for day in days))
    try:context=_fx_impact_collect(now,include_market=not historical)
    except Exception as exc:
        print("market_stress_fx_context_partial="+type(exc).__name__,flush=True);context={}
    if historical or fx.get("date") not in days:fx={}
    if not historical:context["snapshot"]=pending.get("snapshot") or {}
    if evidence is not None:evidence.update({k:val for k,val in context.items() if k!="snapshot"})
    return _fx_impact_render(ds,fx,context,historical)

def _fx_impact_preview(pending):
    # An ordinary code-push audit only; never writes an alert or new key,
    # never sends a hypothetical movement.
    if os.getenv("GITHUB_EVENT_NAME")!="push":return
    try:
        now=dt.datetime.now(watch.KST);fx=(pending.get("snapshot") or {}).get("usdkrw") or {}
        ctx=_fx_impact_collect(now)
        # In scenario previews omit the actual signed FX rate from the
        # hypothetical direction block, but preserve observed flow/rates.
        # The real snapshot is in its own verification artifact.
        out=watch.ALERT_PATH.parent/"market_source_evidence";out.mkdir(parents=True,exist_ok=True)
        for d in ("up","down"):
            # Both scenario previews omit a signed real change so that the
            # actual snapshot is not misrepresented as the opposite signal.
            body="<b>미전송 양방향 보고서 형식 검증 · 신규 경보 아님</b>\n"+_fx_impact_render([d],{},ctx)
            delivery.split_body(body)
            (out/f"korea_fx_impact_preview_{d}.html").write_text(body+"\n",encoding="utf-8")
        (out/"korea_fx_impact_source_context.json").write_text(json.dumps(ctx,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        # The actual observation is a read-only chart preview, not an alert.
        body="<b>실제 원·달러 데이터 미전송 검증</b>\n"+_fx_impact_render(["up" if float(fx.get("change_krw") or 0)>=0 else "down"],fx,ctx)
        data=visual.specs([],pending,context=ctx,groups=[(g[0],g[3][:2]) for g in FX_IMPACT_GROUPS],preview=True)
        visual.render(body,data,out,"market_stress_live_preview")
        hist=pending.get("fx_close_recovery_history") or {}
        days=sorted(hist)
        if len(days)>=2:
            a,b=hist[days[-2]],hist[days[-1]]
            events=_fx_close_events(a,b)
            if events:
                rr=events[-1:]
                historical_data=visual.specs([x["event"] for x in rr],pending,entries=rr,preview=False)
                historical_data["preview"]=True
                visual.render("<b>기존 확정 종가·누락 복구 형식 미전송 검증</b>\n"+_fx_recovery_body(rr),historical_data,out,"market_stress_recovery_preview")
        print("market_stress_fx_impact_preview_verified=true directions=2 groups="+str(len(FX_IMPACT_GROUPS)),flush=True)
    except Exception as exc:print("market_stress_fx_impact_preview_unavailable="+type(exc).__name__,flush=True)

def _fx_recovery_body(entries):
    lines = ["<b>원·달러 환율 기존 경보 누락 복구</b>",
             "• 서울외환시장 15:30 확정 종가 기준. 과거 관측일의 기존 조건 충족을 복구한 것으로 현재 장중 신규 시세가 아닙니다.", ""]
    for x in entries:
        m = re.search(r"_stage(\d+):", x["event"])
        stage = f" · {m[1]}단계" if m else ""
        lines.append(f"• {x['date']} {x['label']}{stage}: {x['previous']:,.1f} → {x['value']:,.1f}원 "
                     f"({x['change_krw']:+,.1f}원 / {x['change_pct']:+.2f}%)")
        lines.append(f"  ↳ 비교: {x['previous_date']} → {x['date']} 서울 15:30 종가")
        lines.append('  ↳ <a href="'+html.escape(x["previous_source"],quote=True)+'">직전 종가</a> · <a href="'+html.escape(x["source"],quote=True)+'">해당 종가</a>')
    lines += ["", "• 영업상 순외화노출, 외화평가손익과 실제 현금지출을 분리합니다.",
              "• 기존 급등/급락 ±20원 또는 ±1%, 추가 ±10원 또는 ±0.5%p 단계, 기존 1,400원 상향·1,350원 하향 기준은 변경하지 않았습니다.",
              "• 실제 장중 고점·저점이 확정 원자료로 확보되지 않으면 임의로 복원하지 않습니다."]
    ds=_fx_impact_directions([x["event"] for x in entries])
    context_fx=dict(entries[0]) if len(entries)==1 else {}
    lines.extend(["",_fx_impact_render(ds,context_fx,historical=True)])
    return "\n".join(lines)

def _send_fx_recovery(old, pending, book, publisher):
    queue = pending.get("fx_close_recovery_queue") or {}
    known = set(delivery.confirmed_keys(old, book))
    effective = set(delivery.effective_keys(old, book))
    ready = []
    for key, item in sorted(queue.items()):
        if _fx_stage_covered(key, known):
            continue
        if _fx_stage_covered(key, effective):
            item["status"] = "delivery_hold"
        elif item.get("status") in ("ready","rejected","visual_failed","preflight_failed"):
            ready.append(item)
    # Every group keeps the existing pre-send journal and exact receipt gate.
    result = "normal_skip_no_signal"
    for i in range(0,len(ready),5):
        group = ready[i:i+5]
        body = _fx_recovery_body(group)
        evidence = watch.ALERT_PATH.parent / "market_source_evidence"
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / f"korea_market_stress_fx_recovery_{i//5+1}.html").write_text(body+"\n",encoding="utf-8")
        keys=[x["event"] for x in group]
        data=visual.specs(keys,pending,entries=group)
        result = visual.batch(book,keys,body,"fx_close_recovery",publisher.save,data,evidence)
        for item in group: item["status"] = result
        if result != "confirmed": break
    known = set(delivery.confirmed_keys(old, book))
    pending["fx_close_recovery_queue"] = {k:v for k,v in queue.items() if not _fx_stage_covered(k,known)}
    return result

def _canonicalize_event_key(key: str, market: str) -> str:
    trade_date = str(_candidate_for(market).get("date") or "")
    if not trade_date:
        return key
    return re.sub(r"\d{4}-\d{2}-\d{2}", trade_date, key, count=1)


def _direct_capex_percentage(text: str) -> bool:
    """Never use an EPS/share-price percentage as the capex change."""
    s = html.unescape(text)
    subject = r"(?:capex|capital expenditures?|capital spending)"
    modifier = r"(?:(?:guidance|forecast|outlook|budget|estimate|spending|plan)\s+)?"
    verb = r"(?:up|down|rise[sn]?|rose|fell|fall[sn]?|increase[sd]?|decrease[sd]?|raised|raise[sd]?|cut[s]?|reduced|revised|grow[sn]?|grew|climb[sd]?)"
    pct = r"([+-]?\d+(?:\.\d+)?)\s*%"
    patterns = (
        rf"\b{subject}\s+{modifier}(?:is\s+|was\s+|will\s+|to\s+)?{verb}\s+(?:by\s+)?{pct}",
        rf"\b{verb}\s+(?:(?:its|their|2026|2027|FY\d+|AI|annual)\s+){{0,3}}{subject}\s+{modifier}(?:by\s+)?{pct}",
    )
    return any(abs(float(m.group(1))) >= 10 for p in patterns for m in re.finditer(p, s, re.I))


def add_event_strict(events, key: str, text: str, source: str) -> None:
    if key.startswith("capex:") and not _direct_capex_percentage(text):
        return
    if key.startswith("foreign1d_") or key.startswith("foreign3d_"):
        if not _flow_event_allowed("KOSPI"):
            return
        key = _canonicalize_event_key(key, "KOSPI")
    key, text = _fx_escalation_event(key, text)
    if key.startswith(("fx_daily_up_stage", "fx_daily_down_stage")) and _fx_stage_covered(key, (watch.load_state() or {}).get("seen_event_keys", [])):
        return
    _ORIGINAL_ADD_EVENT(events, key, text, source)


def kosdaq_hit_keys_strict(flow: dict[str, Any] | None) -> list[str]:
    if not _flow_event_allowed("KOSDAQ"):
        return []
    if not flow:
        return []
    fixed = dict(flow)
    trade_date = str(_candidate_for("KOSDAQ").get("date") or "")
    if trade_date:
        fixed["date"] = trade_date
    return _ORIGINAL_KOSDAQ_HIT_KEYS(fixed)


def _confirmed_foreign_trading_detail(market: str, flow: dict[str, Any] | None, cand: dict[str, Any]) -> str:
    """Append actual market buy/sell only after all confirmations and rounding check."""
    if not flow or cand.get("stable") is not True or flow.get("finality") == "잠정":
        return "• 외국인 매수·매도 실제 금액: 검증 대기"
    validation = flow.get("ls_validation") or {}
    try:
        buy = float(validation["foreign_buy_eok"])
        sell = float(validation["foreign_sell_eok"])
        net = float(validation["ls_daily_eok"])
        daily = float(flow["daily_eok"])
    except (KeyError, ValueError, TypeError):
        return "• 외국인 매수·매도 실제 금액: 확인 불가(매수·매도 원자료 누락)"
    if not 0 <= buy <= 300_000 or not 0 <= sell <= 300_000:
        return "• 외국인 매수·매도 실제 금액: 비정상 범위 · 판정 보류"
    if abs(buy - sell - net) > 2.0 or abs(daily - net) > 2.0:
        return "• 외국인 매수·매도 실제 금액: 매수·매도·순매수 검산 불일치"
    direction = "순매수" if net > 0 else ("순매도" if net < 0 else "순매수")
    return (
        f"• {market} 외국인 매수 <b>{buy:,.0f}억원</b> / 매도 <b>{sell:,.0f}억원</b> / "
        f"{direction} <b>{abs(net):,.0f}억원</b> "
        "— KRX시장 전체 외국인 거래대금(헤지펀드 전용 자금 흐름 아님)"
    )


def market_flow_lines_strict(
    market: str,
    idx: dict[str, Any] | None,
    flow: dict[str, Any] | None,
    daily_threshold: int,
    three_day_threshold: int,
) -> list[str]:
    if flow and flow.get("unavailable"):
        lines = _ORIGINAL_MARKET_FLOW_LINES(market, idx, None, daily_threshold, three_day_threshold)
        lines.append("• 확정 수급 확인 대기: " + html.escape(str(flow.get("unavailable_reason") or "원천값 미확인")))
        return lines
    lines = _ORIGINAL_MARKET_FLOW_LINES(market, idx, flow, daily_threshold, three_day_threshold)
    if not flow:
        return lines
    cand = _candidate_for(market)
    status = str((flow.get("ls_validation") or {}).get("status") or "")
    if flow.get("three_day_available") is False:
        for i, line in enumerate(lines):
            if line.startswith("• 외국인 3거래일 누적"):
                lines[i] = "• 외국인 3거래일 누적  <b>확정 일별 수급 부족 · 확인 불가</b>"
                if i + 1 < len(lines) and lines[i+1].startswith("  ↳"):
                    lines[i+1] = "  ↳ 누적 경보 판정 보류"
                break
    if not cand.get("stable"):
        out: list[str] = []
        replace_next = False
        for line in lines:
            if replace_next and line.startswith("  ↳"):
                out.append("  ↳ <b>잠정값 — 수급 임계치 판정 보류</b>")
                replace_next = False
                continue
            if line.startswith("• 외국인 1일") or line.startswith("• 외국인 3거래일 누적"):
                out.append(line)
                replace_next = True
                continue
            if line.startswith("• LS t1601 대체값 사용"):
                out.append(
                    f"• LS t1601 잠정 대체값  <b>{float((flow.get('ls_validation') or {}).get('ls_daily_eok') or 0):+,.0f}억원</b>"
                    f" — 최종 확인 전 · 20:10 이후 연속 확인 {int(cand.get('observations') or 0)}/{FALLBACK_MIN_OBSERVATIONS}"
                )
                continue
            out.append(line)
        out.append(_confirmed_foreign_trading_detail(market, flow, cand))
        out.append("• 확정 규칙: 20:10 이후에만 최종 수급 판정 · 네이버 실패 시 LS 단독값은 20:10 이후 최소 10분 간격 2회 연속 동일 확인 필요")
        return out
    if status == "ls_fallback" and cand.get("stable"):
        lines = [
            line.replace("• LS t1601 대체값 사용", "• LS t1601 대체값 2회 안정성 확인 완료")
            for line in lines
        ]
    return [*lines, _confirmed_foreign_trading_detail(market, flow, cand)]


def _persist_candidates_and_final_history() -> None:
    if not watch.PENDING_PATH.exists():
        return
    try:
        pending = json.loads(watch.PENDING_PATH.read_text(encoding="utf-8"))
        old = _state()
    except Exception:
        return

    candidate_root = dict(old.get("flow_fallback_candidate") or {})
    for market in ("KOSPI", "KOSDAQ"):
        candidate = _candidate_for(market)
        # A pre-open/no-data observation must not erase the last dated,
        # post-final LS candidate needed for safe recovery.
        old_candidate = candidate_root.get(market) or {}
        if candidate.get("status") in {"matched", "ls_fallback"} and candidate.get("observations", 0) >= 1:
            candidate_root[market] = candidate
        elif not old_candidate:
            candidate_root[market] = candidate
    pending["flow_fallback_candidate"] = candidate_root
    pending.pop("ls_flow_history", None)

    final_root: dict[str, list[dict[str, Any]]] = {}
    snap = pending.get("snapshot") or {}
    for market in ("KOSPI", "KOSDAQ"):
        cand = _candidate_for(market)
        trade_date = str(cand.get("date") or "")
        by_date = {row["date"]: float(row["daily_eok"]) for row in _sanitized_final_history(market)}

        key = "foreign_flow" if market == "KOSPI" else "kosdaq_foreign_flow"
        flow = snap.get(key) or {}
        if flow and trade_date:
            flow["date"] = trade_date

        if flow and trade_date and cand.get("stable") and not flow.get("unavailable"):
            try:
                by_date[trade_date] = float(flow.get("daily_eok"))
            except Exception:
                pass

        rows = [{"date": d, "daily_eok": v} for d, v in sorted(by_date.items())][-HISTORY_KEEP:]
        final_root[market] = rows

        if flow and flow.get("unavailable"):
            flow.update({"daily_eok": None, "daily_krw": None, "three_day_eok": None,
                         "three_day_krw": None, "three_day_available": False, "finality": "확인 불가"})
            snap[key] = flow
            continue
        if flow:
            status = str((flow.get("ls_validation") or {}).get("status") or "")
            if status == "ls_fallback":
                flow["source_label"] = (
                    "LS증권 t1601 확정 대체값" if cand.get("stable") else "LS증권 t1601 잠정 대체값"
                )

            three = _three_day_from_confirmed_dates(market, trade_date, by_date) if trade_date and trade_date in by_date else None
            if three is not None and cand.get("stable"):
                flow["three_day_eok"] = three
                flow["three_day_krw"] = int(round(three * 100_000_000))
                flow["three_day_available"] = True
                flow["finality"] = "확정"
            else:
                flow["three_day_eok"] = None
                flow["three_day_krw"] = None
                flow["three_day_available"] = False
                flow["finality"] = "확정" if cand.get("stable") else "잠정"
                flow["three_day_unavailable_reason"] = "실제 최근 3거래일의 확정 일별수급이 전부 있어야 누적 판정 가능"
            snap[key] = flow

    today = dt.datetime.now(watch.KST).date().isoformat()
    active = list(pending.get("active_keys") or [])
    for prefix in ("foreign1d_", "foreign3d_", "kosdaq_foreign1d_", "kosdaq_foreign3d_"):
        active = [x for x in active if not (str(x).startswith(prefix) and today in str(x))]
    pending["active_keys"] = active

    pending["final_flow_history"] = final_root
    snap["flow_finality_rule"] = (
        "KRX 투자자별 거래실적의 현재 공개 안내(당일 최종 매매내역 오후 8시 이후)에 맞춰 20:10 이후에만 당일 최종 판정. "
        "거래일 날짜는 KOSPI·KOSDAQ 지수의 실제 최근 종가 거래일과 일치시켜 주말·공휴일을 신규 일별 수급으로 저장하지 않음. "
        "네이버+LS t1601이 1억원 이내 일치하면 확정, 네이버 실패 시 실제 거래일 당일 20:10 이후 LS 단독값이 최소 10분 간격 2회 연속 동일해야 확정. "
        "3거래일 누적은 실제 거래일로 정제된 final_flow_history의 확정 일별값만 합산. 기준 시장은 KRX(KOSPI/KOSDAQ)이며 KRX+NXT 합산 수치와 혼용하지 않음."
    )
    pending["snapshot"] = snap
    watch.PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def _safe_no_ls_history() -> None:
    original = dict(core._ls_history_updates)
    try:
        core._ls_history_updates.clear()
        v15._ORIGINAL_PERSIST_LS()
    finally:
        core._ls_history_updates.clear()
        core._ls_history_updates.update(original)


def _postprocess_source_note() -> None:
    if not watch.ALERT_PATH.exists():
        return
    text = watch.ALERT_PATH.read_text(encoding="utf-8")
    text = text.replace(
        "• 판정 시점: 두 시장 모두 18:10 이후 장마감 수급 피드",
        "• 판정 시점: 두 시장 모두 <b>20:10 이후 최종 수급 확인</b> — 그 전 값은 잠정",
    )
    old = (
        "• 수급 숫자 검증: <b>18:10 이후 네이버 장마감값 + LS증권 OpenAPI t1601 투자자별종합 교차검증</b>"
        " / 네이버 실패 시 LS 대체 / 유의한 불일치 시 임계치 판정 보류"
    )
    new = (
        "• 수급 숫자 검증: <b>KRX 시장 기준 · 20:10 이후 네이버 + LS증권 t1601 엄격 교차검증</b>"
        " / 1억원 이내 일치 시 확정 / 네이버 실패 시 20:10 이후 LS 단독값을 10분 이상 간격으로 2회 연속 동일 확인 후 확정"
        " / 3거래일 누적은 확정 일별값만 합산 / KRX+NXT 합산 수치와 혼용하지 않음"
    )
    text = text.replace(old, new)
    watch.ALERT_PATH.write_text(text, encoding="utf-8")


def _postprocess_missing_three_day_status() -> None:
    """Never report a missing three-session sum as a real zero in the run summary."""
    if not watch.STATUS_PATH.exists() or not watch.PENDING_PATH.exists():
        return
    try:
        pending = json.loads(watch.PENDING_PATH.read_text(encoding="utf-8"))
        snap = pending.get("snapshot") or {}
        lines = watch.STATUS_PATH.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError, TypeError):
        return

    changed = False
    for market, key in (("KOSPI", "foreign_flow"), ("KOSDAQ", "kosdaq_foreign_flow")):
        flow = snap.get(key) or {}
        if flow.get("three_day_available") is not False:
            continue
        for i, line in enumerate(lines):
            if not line.startswith(f"- {market} 외국인:"):
                continue
            if ", 3거래일 " not in line or ", 기준일 " not in line:
                continue
            before, remainder = line.split(", 3거래일 ", 1)
            _, date_text = remainder.split(", 기준일 ", 1)
            lines[i] = (
                f"{before}, 3거래일 확인 불가(확정 일별 수급 공백), 기준일 {date_text}"
            )
            changed = True
    if changed:
        watch.STATUS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")



# Date-addressable, read-only LS history recovery. The public t1665 schema
# supplies date, foreign amount sa_17 and exchange-specific index code.
# We require exact KRX identity and two independent already-confirmed dates
# to calibrate monetary units. A second >=10-minute observation is required
# before filling a missing date; no fallback can use a different market/unit.
def _validate_historical_ls(market, response, expected_dates, anchors):
    summary = response.get("t1665OutBlock") or {}
    market_name = str(summary.get("mname") or "").replace(" ", "").upper()
    expected_code = {"KOSPI": "K001", "KOSDAQ": "K301"}[market]
    names = {"KOSPI": ("KOSPI", "코스피", "거래소", "유가증권", "종합"),
             "KOSDAQ": ("KOSDAQ", "코스닥", "코스닥종합")}[market]
    response_code = str(summary.get("ex_upcode") or "").strip().upper()
    market_code = str(summary.get("mcode") or "").strip().upper()
    expected_market_code = {"KOSPI": "001KGG01", "KOSDAQ": "301QGG01"}[market]
    # Observed t1665 replies to exchgubun=K on 2026-12-12 use 001/301
    # rather than K001/K301. Accept only the exact paired market identity;
    # an unprefixed code alone cannot establish KRX-only scope.
    if response_code == expected_code:
        if market_code and market_code != expected_market_code:
            raise ValueError("시장코드 불일치")
    elif response_code == expected_code[1:] and market_code == expected_market_code:
        pass
    else:
        raise ValueError("KRX 거래소별 업종코드 미검증")
    if market_name not in names:
        raise ValueError("시장명 불일치")
    rows = {}
    for row in response.get("t1665OutBlock1") or []:
        d = str(row.get("date") or "")
        if re.fullmatch(r"\d{8}", d):
            d = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        if d not in expected_dates:
            continue
        value = core.ls.fnum(row.get("sa_17"))
        if value is None or not math.isfinite(value):
            continue
        if d in rows and rows[d] != value:
            raise ValueError("동일 거래일 금액 충돌")
        rows[d] = value
    if not rows:
        raise ValueError("일자별 금액 원천행 없음")
    matched = [(d, float(v)) for d, v in anchors.items() if d in rows and abs(float(v)) >= 100]
    if len(matched) < 2:
        raise ValueError("확정 비교일 2개 부족")
    # sa_17 is the amount field, never sv_17 (volume). The old API reference
    # does not state monetary scale. Calibrate a unique scale to known closes.
    scales = [f for f in (1.0, 0.01, 0.0001, 0.00000001)
              if all(abs(rows[d] * f - v) <= DUAL_SOURCE_TOLERANCE_EOK for d, v in matched)]
    if len(scales) != 1:
        raise ValueError("금액 단위 또는 확정 비교일 불일치")
    f = scales[0]
    return {d: round(v * f, 6) for d, v in rows.items() if abs(v * f) <= 200_000 and v != 0}, {
        "scale_to_eok": f, "anchor_dates": [d for d, _ in matched], "exchange_index": expected_code,
    }


def _recover_historical_ls(pending, old, now):
    root = pending.get("final_flow_history") or {}
    previous = old.get("ls_date_backfill_candidates") or {}
    previous_health = old.get("ls_date_backfill_health") or {}
    candidates, health = {}, {}
    called = False
    for market, upcode in (("KOSPI", "001"), ("KOSDAQ", "301")):
        prior = previous.get(market) or {}
        candidates[market] = dict(prior)
        info = health[market] = {"status": "미확인", "missing_dates": []}
        try:
            valid_dates = _recent_trade_dates(market)
            completed = sorted(d for d in valid_dates if d < now.date().isoformat())
            if not completed:
                raise ValueError("실제 완료 거래일 없음")
            known = {str(r["date"]): float(r["daily_eok"]) for r in root.get(market, [])}
            wanted = [d for d in completed[-(RECOVERY_SESSIONS + RECOVERY_CONTEXT_SESSIONS):] if d not in known]
            info["missing_dates"] = wanted
            if not wanted:
                info["status"] = "최근 완료 거래일 이력 충분"
                continue
            anchors = {d: v for d, v in known.items() if d in valid_dates and abs(v) >= 100}
            if len(anchors) < 2:
                raise ValueError("금액 검증용 확정 거래일 부족")
            last_health = previous_health.get(market) or {}
            last_attempt = _parse_ts(last_health.get("last_attempt_at"))
            # Retry the specifically repaired response-format failure once
            # after rollout; retain the existing cooldown for every other
            # failure and for subsequent attempts under this validator.
            legacy_format_failure = (
                last_health.get("validator_revision") != 2
                and last_health.get("reason") == "KRX 거래소별 업종코드 미검증"
                and (last_health.get("response_market") or {}).get("ex_upcode") == upcode
                and (last_health.get("response_market") or {}).get("mcode")
                    == {"KOSPI": "001KGG01", "KOSDAQ": "301QGG01"}[market]
            )
            if (not legacy_format_failure
                    and last_health.get("retry_after_failure") is True and last_attempt
                    and 0 <= (now - last_attempt).total_seconds() < 3 * 3600):
                info.update(last_health)
                info["status"] = "이전 원천 검증 실패 · 3시간 재조회 간격 대기"
                info["missing_dates"] = wanted
                continue
            if called:
                time.sleep(1.1)
            called = True
            req = {"t1665InBlock": {"market": "1", "upcode": upcode, "gubun2": "1", "gubun3": "1",
                   "from_date": min(wanted + list(anchors)).replace("-", ""),
                   "to_date": completed[-1].replace("-", ""), "exchgubun": "K"}}
            info["last_attempt_at"] = now.isoformat(timespec="seconds")
            info["validator_revision"] = 2
            result = core.ls.ls_rest(core._get_token(), "stock/chart", "t1665", req)
            summary = result.get("t1665OutBlock") or {}
            # Only public market identifiers; never retain tokens or account fields.
            info["response_market"] = {
                key: re.sub(r"[^\w .\-]", "", str(summary.get(key) or ""))[:40]
                for key in ("mname", "mcode", "ex_upcode")
            }
            info["raw_row_count"] = len(result.get("t1665OutBlock1") or [])
            data, proof = _validate_historical_ls(market, result, set(completed), anchors)
            info.update(proof)
            recovered = []
            for day in wanted:
                value = data.get(day)
                if value is None:
                    continue
                previous_row = prior.get(day) or {}
                ptime = _parse_ts(previous_row.get("first_checked_at"))
                same = (previous_row.get("exchange_index") == proof["exchange_index"]
                        and previous_row.get("scale_to_eok") == proof["scale_to_eok"]
                        and previous_row.get("value_eok") is not None
                        and abs(float(previous_row["value_eok"]) - value) <= DUAL_SOURCE_TOLERANCE_EOK)
                if same and ptime is not None and (now - ptime).total_seconds() >= FALLBACK_MIN_MINUTES * 60:
                    known[day] = value
                    recovered.append(day)
                    candidates[market].pop(day, None)
                elif not same or ptime is None:
                    candidates[market][day] = {"value_eok": value, "first_checked_at": now.isoformat(timespec="seconds"),
                                              "exchange_index": proof["exchange_index"], "scale_to_eok": proof["scale_to_eok"]}
            root[market] = [{"date": d, "daily_eok": v} for d, v in sorted(known.items())][-HISTORY_KEEP:]
            info.update({"status": "과거값 확인 완료" if recovered else "2회 검증 대기",
                         "recovered_dates": recovered, "rows": len(data), "remaining_dates": [d for d in wanted if d not in recovered]})
        except Exception as exc:
            # Do not log request credentials; never treat collection failure as a zero.
            info["status"] = "과거 수급 조회·검증 실패"
            info["error_type"] = type(exc).__name__
            if info.get("last_attempt_at"):
                info["retry_after_failure"] = True
            if isinstance(exc, ValueError):
                info["reason"] = str(exc)
        if info.get("missing_dates"):
            candidates[market] = {d: r for d, r in candidates[market].items() if d in info["missing_dates"]}
        elif info.get("status") == "최근 완료 거래일 이력 충분":
            candidates[market] = {}
    pending["final_flow_history"] = root
    pending["ls_date_backfill_candidates"] = candidates
    pending["ls_date_backfill_health"] = health
    return health


# Legacy send audit: complete repository Actions listing for these dates,
# created 19:30-24:00 KST. Runs started before 20:10 completed before the gate.
# All qualifying runs skipped Send Telegram messages; two dates had no run.
# Before this range, absence of an old seen key alone is not delivery proof.
LEGACY_NO_SEND_AUDIT = {
    "2026-11-30": [46440117010], "2026-12-01": [46643915764],
    "2026-12-02": [], "2026-12-03": [47113070702],
    "2026-12-04": [], "2026-12-07": [47814467231],
    "2026-12-08": [48054208834], "2026-12-09": [48315205919],
    "2026-12-10": [48565709545], "2026-12-11": [48807108502],
}
JOURNAL_CUTOVER = "2026-12-12"


def _recovery_queue(pending, old, health, now):
    queue = {k: dict(v) for k, v in (old.get("flow_recovery_queue") or {}).items()}
    sent = {delivery.canonical(k) for k in old.get("seen_event_keys", [])}
    for key in list(queue):
        if key in sent:
            queue.pop(key, None)
    for market in ("KOSPI", "KOSDAQ"):
        recovered = set((health.get(market) or {}).get("recovered_dates") or [])
        if not recovered:
            continue
        try:
            dates = sorted(d for d in _recent_trade_dates(market)
                           if d <= now.date().isoformat())
        except Exception:
            continue
        by_date = {}
        for root in (old.get("final_flow_history") or {}, pending.get("final_flow_history") or {}):
            for row in root.get(market, []):
                try:
                    day, value = str(row["date"]), float(row["daily_eok"])
                    if day in dates and math.isfinite(value):
                        by_date[day] = value
                except (ValueError, TypeError, KeyError):
                    continue
        completed = [d for d in dates if d < now.date().isoformat()
                     or (now.time() >= FINAL_START and d in by_date)]
        prefix = "" if market == "KOSPI" else "kosdaq_"
        thresholds = (v10.KOSPI_DAILY_THRESHOLD, v10.KOSPI_THREE_DAY_THRESHOLD) if market == "KOSPI" else (v10.KOSDAQ_DAILY_THRESHOLD, v10.KOSDAQ_THREE_DAY_THRESHOLD)
        for day in completed[-RECOVERY_SESSIONS:]:
            window = [d for d in completed if d <= day][-3:]
            checks = []
            if day in recovered and day in by_date:
                checks.append(("1d", by_date[day], [day], thresholds[0]/100_000_000))
            if len(window) == 3 and recovered.intersection(window) and all(d in by_date for d in window):
                checks.append(("3d", sum(by_date[d] for d in window), window, thresholds[1]/100_000_000))
            for kind, value, sessions, threshold in checks:
                if abs(value) < threshold:
                    continue
                key = f"{prefix}foreign{kind}_{'pos' if value > 0 else 'neg'}:{day}:final"
                if key in sent:
                    continue
                # Never manufacture a prior delivery confirmation. Unreviewed
                # legacy dates stay queued for audit, not silently discarded.
                audited = day in LEGACY_NO_SEND_AUDIT
                eligible = audited or day >= JOURNAL_CUTOVER
                entry = {"event": key, "market": market, "date": day, "kind": kind,
                         "value_eok": value, "threshold_eok": threshold,
                         "sessions": sessions, "confirmed_at_kst": now.isoformat(timespec="seconds"),
                         "source": "LS t1665 KRX 일자별 수급, 확정 비교일 및 2회 검증",
                         "prior_delivery_checked": eligible,
                         "legacy_no_send_runs": LEGACY_NO_SEND_AUDIT.get(day, []),
                         "status": "ready" if eligible else "prior_delivery_unverified"}
                # A second different value for the same recovered event is a
                # correction requiring review, not an automatic resend.
                previous = queue.get(key)
                if previous and previous.get("value_eok") != value:
                    previous["status"] = "value_conflict_hold"
                elif not previous:
                    queue[key] = entry
    pending["flow_recovery_queue"] = queue
    return queue


def _recovery_body(entries):
    lines = ["<b>한국 시장 스트레스·외국인 수급 누락 복구 보고</b>",
             "• 과거 관측일에 충족한 경보를 복원한 보고입니다. 현재 장중 신규 신호가 아닙니다.", ""]
    for item in entries:
        label = "1일" if item["kind"] == "1d" else "3거래일 누적"
        value = item["value_eok"]
        direction = "순매수" if value > 0 else "순매도"
        lines.append(f"• {item['date']} {item['market']} 외국인 {label} {direction} {abs(value):,.0f}억원 (기준 {item['threshold_eok']:,.0f}억원)")
        if item["kind"] == "3d":
            lines.append("  ↳ 거래일: "+", ".join(item["sessions"]))
    lines += ["", "• 확인 근거: LS증권 t1665 거래소 단독(KRX), 기존 확정 거래일 금액·단위 대조, 10분 이상 간격의 2회 확인.",
              "• 이전 발송 기록 및 전송 원장을 확인한 신규 복구 건만 발송합니다.",
              f'• <a href="{html.escape(core.LS_GUIDE, quote=True)}">LS증권 공식 API</a>']
    return "\n".join(lines)


def _execution_health(pending, old, now):
    previous = _parse_ts(old.get("updated_at_kst"))
    minutes = (now - previous).total_seconds()/60 if previous else None
    pending["execution_health"] = {
        "previous_check_kst": previous.isoformat() if previous else None,
        "checked_at_kst": now.isoformat(timespec="seconds"),
        "gap_minutes": round(minutes, 1) if minutes is not None else None,
        "status": "예약 공백 감지 · 일자별 확정자료 복원 재시도" if minutes is not None and minutes > 30 else
                  ("실행간격 확인" if minutes is not None else "이전 실행 미확인"),
    }


def _deliver_target(old, pending, book, book_error=None):
    """Only this watcher consumes its alert; other workflow senders remain unchanged."""
    generated = list(pending.get("seen_event_keys") or [])
    old_effective = {delivery.canonical(k) for k in delivery.effective_keys(old, book)}
    new_keys = delivery.unique([delivery.canonical(k) for k in generated
                                if delivery.canonical(k) not in old_effective])
    # Only actual confirmed receipts and old delivery records are durable success keys.
    pending["seen_event_keys"] = delivery.confirmed_keys(old, book)
    health = {"normal": "normal_skip_no_signal", "recovery": "normal_skip_no_signal", "fx_recovery": "normal_skip_no_signal"}
    body = watch.ALERT_PATH.read_text(encoding="utf-8").strip() if watch.ALERT_PATH.exists() else ""
    if not os.getenv("GITHUB_ACTIONS") == "true":
        pending["delivery_health"] = {"normal": "local_no_send", "recovery": "local_no_send"}
        return
    quote_evidence={}
    # Append the target-specific directional report only to a real new FX
    # event. It is supplementary, not an independent send condition.
    if body and _fx_impact_directions(new_keys):
        try:
            body += "\n\n"+_fx_context_for_alert(new_keys,pending,dt.datetime.now(watch.KST),quote_evidence)
            delivery.split_body(body)
        except Exception as exc:
            # Preserve the original alert even if supplementary sources fail.
            print("market_stress_fx_context_render_error="+type(exc).__name__,flush=True)
            body=watch.ALERT_PATH.read_text(encoding="utf-8").strip()+"\n\n"+_fx_impact_render(_fx_impact_directions(new_keys))
    # The legacy shared sender must not see an already-attempted/held target report.
    # Keep an evidence copy in the existing uploaded artifact directory.
    if body:
        evidence = watch.ALERT_PATH.parent / "market_source_evidence"
        evidence.mkdir(parents=True, exist_ok=True)
        (evidence / "korea_market_stress_delivery_body.html").write_text(body+"\n", encoding="utf-8")
    watch.ALERT_PATH.unlink(missing_ok=True)
    queue = pending.get("flow_recovery_queue") or {}
    # Store only the exact already-qualified report, chart data and existing
    # keys. A render/preflight failure must not silently lose a transient event.
    visual_queue={k:dict(x) for k,x in (old.get("normal_png_pending") or {}).items()}
    if body and new_keys:
        data=visual.specs(new_keys,pending,context=quote_evidence,groups=[(g[0],g[3][:2]) for g in FX_IMPACT_GROUPS],previous=old.get("snapshot") or {})
        qid=delivery.digest("|".join(sorted(new_keys)))
        visual_queue.setdefault(qid,{"keys":new_keys,"body":body,"data":data,"status":"ready"})
    pending["normal_png_pending"]=visual_queue
    # Preserve the FX recovery evidence even if normal/other delivery fails.
    for k in ("fx_close_recovery_queue", "fx_close_recovery_history", "fx_close_recovery_pairs", "fx_close_recovery_health"):
        if k in old and k not in pending: pending[k] = old[k]
    try:
        if book_error:
            raise delivery.DeliveryError("기존 발송 원장 읽기 실패")
        publisher = delivery.Publisher()
        # Retry only never-sent / explicitly rejected batches. A partial or
        # ambiguous receipt remains held; do not send another copy.
        for qid,item in list(visual_queue.items()):
            confirmed=set(delivery.canonical(k) for k in delivery.confirmed_keys(old,book))
            effective=set(delivery.canonical(k) for k in delivery.effective_keys(old,book))
            keys=item["keys"]
            if all(k in confirmed for k in keys):
                visual_queue.pop(qid);continue
            if any(k in effective or (k.startswith("fx_daily_") and _fx_stage_covered(k,effective)) for k in keys):
                item["status"]="delivery_hold";continue
            if item.get("status") in ("ready","visual_failed","preflight_failed","rejected"):
                item["status"]=visual.batch(book,keys,item["body"],"normal",publisher.save,item["data"],watch.ALERT_PATH.parent/"market_source_evidence")
                health["normal"]=item["status"]
                if item["status"]=="confirmed":visual_queue.pop(qid)
                elif item["status"]=="uncertain":break
        if (body or new_keys) and not (body and new_keys):
            health["normal"]="body_key_mismatch_hold"
        # A normal same-day alert can cover a recovered cumulative event.
        # Recompute the exclusions after actual normal delivery.
        known = {delivery.canonical(k) for k in delivery.confirmed_keys(old, book)}
        ready = []
        for key, item in sorted(queue.items(), key=lambda p: (p[1]["date"], p[0])):
            if key in known:
                continue
            entry = book["events"].get(key) or {}
            if entry.get("status") in delivery.HOLD:
                item["status"] = entry["status"]
            elif item.get("prior_delivery_checked") and item.get("status") not in ("value_conflict_hold", "prior_delivery_unverified"):
                ready.append(item)
        for i in range(0, len(ready), 10):
            group = ready[i:i+10]
            msg = _recovery_body(group)
            keys = [row["event"] for row in group]
            evidence = watch.ALERT_PATH.parent / "market_source_evidence"
            evidence.mkdir(parents=True, exist_ok=True)
            (evidence / f"korea_market_stress_recovery_{i//10+1}.html").write_text(msg+"\n", encoding="utf-8")
            data=visual.specs(keys,pending,entries=group)
            status = visual.batch(book,keys,msg,"recovery",publisher.save,data,evidence)
            health["recovery"] = status
            for row in group:
                row["status"] = status
            if status != "confirmed":
                break
        # Only after the existing delivery path has completed. Source failures
        # here cannot suppress the existing normal/foreign-flow report.
        _recover_fx_closes(pending, old, book, dt.datetime.now(watch.KST))
        health["fx_recovery"] = _send_fx_recovery(old, pending, book, publisher)
        if health["fx_recovery"] == "normal_skip_no_signal" and (pending.get("fx_close_recovery_health") or {}).get("status") == "partial_or_unavailable":
            health["fx_recovery"] = "source_partial_no_verified_signal"
        health["fx_recovery_remaining"] = len(pending.get("fx_close_recovery_queue") or {})
    except Exception as exc:
        # Never fall back to the unjournaled shared sender after an uncertain result.
        health["error"] = type(exc).__name__
        if health["normal"] == "normal_skip_no_signal" and body:
            health["normal"] = "not_sent_or_unconfirmed_hold"
        if queue and health["recovery"] == "normal_skip_no_signal":
            health["recovery"] = "not_sent_or_unconfirmed_hold"
    pending["seen_event_keys"] = delivery.confirmed_keys(old, book)
    confirmed = {delivery.canonical(k) for k in pending["seen_event_keys"]}
    pending["flow_recovery_queue"] = {k: v for k, v in queue.items() if k not in confirmed}
    health["normal_png_pending"]=len(pending.get("normal_png_pending") or {})
    health["recovery_remaining"] = len(pending["flow_recovery_queue"])
    health["fx_recovery_remaining"] = len(pending.get("fx_close_recovery_queue") or {})
    health["journal_confirmed"] = sum(v["status"] == "confirmed" for v in book["events"].values())
    health["journal_held"] = sum(v["status"] in ("in_flight", "uncertain") for v in book["events"].values())
    pending["delivery_health"] = health
    print("market_stress_delivery "+json.dumps(health, ensure_ascii=False), flush=True)


def _annotate_operating_evidence(book=None, book_error=None):
    """Use the final pending snapshot, not intermediate legacy status zeros."""
    if not watch.PENDING_PATH.exists():
        return
    pending = json.loads(watch.PENDING_PATH.read_text(encoding="utf-8"))
    now = dt.datetime.now(watch.KST)
    old = _state()
    health = _recover_historical_ls(pending, old, now)
    _recovery_queue(pending, old, health, now)
    _execution_health(pending, old, now)
    snap = pending.get("snapshot") or {}
    # Persist separately classified source health and observed dates.
    lines = []
    for market, key in (("KOSPI", "foreign_flow"), ("KOSDAQ", "kosdaq_foreign_flow")):
        flow = snap.get(key) or {}
        latest = str(flow.get("date") or _canonical_trade_date(market) or "")
        history = {str(r["date"]): float(r["daily_eok"]) for r in (pending.get("final_flow_history") or {}).get(market, [])}
        if latest and latest in history:
            three = _three_day_from_confirmed_dates(market, latest, history)
            daily = history[latest]
            # Recovered confirmed daily values must also update machine-readable fields.
            if flow.get("finality") != "확정" or flow.get("unavailable"):
                flow.update({"date": latest, "daily_eok": daily, "daily_krw": int(round(daily*100_000_000)),
                             "source": core.LS_GUIDE, "source_label": "LS t1665 일자별 확정 복원",
                             "unavailable": False, "finality": "확정"})
                flow.pop("unavailable_reason", None)
            flow.update({"three_day_eok": three, "three_day_krw": int(round(three*100_000_000)) if three is not None else None,
                         "three_day_available": three is not None})
            if three is not None:
                flow.pop("three_day_unavailable_reason", None)
            snap[key] = flow
            msg = f"{market} {latest} 확정 순수급 {daily:+,.0f}억원; "
            msg += f"3거래일 {three:+,.0f}억원" if three is not None else "3거래일 확인 불가(확정 일별값 부족)"
        elif flow and flow.get("finality") == "확정" and flow.get("daily_eok") is not None:
            msg = f"{market} {latest} 확정 순수급 {float(flow['daily_eok']):+,.0f}억원"
            msg += f"; 3거래일 {float(flow['three_day_eok']):+,.0f}억원" if flow.get("three_day_eok") is not None else "; 3거래일 확인 불가"
        else:
            msg = f"{market} {latest or '거래일 미확인'} 확정 수급 확인 불가; 3거래일 판정 보류"
        lines.append(msg)
        h = health.get(market) or {}
        print(f"market_stress_history {market} status={h.get('status')} rows={h.get('rows', 0)} missing={h.get('missing_dates', [])} recovered={h.get('recovered_dates', [])} reason={h.get('reason', h.get('error_type', ''))} response_market={h.get('response_market', {})} raw_rows={h.get('raw_row_count', 0)}")
    snap["foreign_flow_context"] = lines
    pending["snapshot"] = snap
    watch.PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if watch.STATUS_PATH.exists():
        raw = watch.STATUS_PATH.read_text(encoding="utf-8").splitlines()
        raw = [l for l in raw if not l.startswith(("- KOSPI 외국인:", "- KOSDAQ 외국인:"))]
        fx = snap.get("usdkrw") or {}
        if fx.get("comparison_valid") is False:
            raw = [
                (f"- 원/달러: {float(fx['value']):,.1f}원, 일간 변동 확인 불가, 기준일 {fx['date']}"
                 if l.startswith("- 원/달러:") else l)
                for l in raw
            ]
        raw += ["- " + l for l in lines]
        raw += [f"- {m} 과거 일별 원천: {health[m].get('status')} / 남은 공백 {len(health[m].get('remaining_dates', health[m].get('missing_dates', [])))}개" for m in health]
        raw.append(f"- 실행 상태: {pending['execution_health']['status']}")
        watch.STATUS_PATH.write_text("\n".join(raw) + "\n", encoding="utf-8")
    if watch.ALERT_PATH.exists():
        raw = watch.ALERT_PATH.read_text(encoding="utf-8")
        u10 = snap.get("ust10") or {}
        if u10.get("prev_date") and u10.get("date"):
            raw = re.sub(r"^(• 미국 10년물 일간 (?:상승|하락):[^\n]+)$",
                         lambda m: m[1] + f" (미국 관측일 {u10['prev_date']} → {u10['date']})", raw, flags=re.M)
        if "• KOSDAQ 외국인: 1일" not in raw:
            raw = raw.replace("• KOSPI 외국인: 1일 ±1조원, 최근 3거래일 누적 ±3조원",
                              "• KOSPI 외국인: 1일 ±1조원, 최근 3거래일 누적 ±3조원\n• KOSDAQ 외국인: 1일 ±2,000억원, 최근 3거래일 누적 ±5,000억원", 1)
        # The context is always shown (including morning rates alerts), but a
        # missing source is not a separate market signal or notification.
        block = "\n<b>한국 증시 확정 수급 확인 상태</b>\n" + "\n".join("• " + html.escape(l) for l in lines) + "\n"
        raw = raw.replace("\n<b>알림 기준</b>", block + "\n<b>알림 기준</b>", 1)
        watch.ALERT_PATH.write_text(raw, encoding="utf-8")
    if book is not None:
        _deliver_target(old, pending, book, book_error)
        _fx_impact_preview(pending)
        watch.PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if watch.STATUS_PATH.exists():
            with watch.STATUS_PATH.open("a", encoding="utf-8") as f:
                f.write("- 스트레스 발송 및 복구: " + json.dumps(pending.get("delivery_health"), ensure_ascii=False) + "\n")


def main() -> int:
    # Suppress confirmed and ambiguous previously attempted keys before
    # legacy rendering; only confirmed receipts are restored to durable seen.
    book_error = None
    try:
        book = delivery.read_book()
    except delivery.DeliveryError as exc:
        book, book_error = delivery.empty_book(), type(exc).__name__
    original_loader = watch.load_state
    def delivery_aware_state():
        state = dict(original_loader() or {})
        state["seen_event_keys"] = delivery.effective_keys(state, book)
        return state
    watch.load_state = delivery_aware_state
    # Preserve real delivery dedupe keys across every scheduled restart.
    core.LS_DAILY_TOLERANCE_EOK = DUAL_SOURCE_TOLERANCE_EOK
    core.LS_DAILY_TOLERANCE_PCT = 0.0
    watch.fetch_kospi_foreign_flow = _fetch_kospi_canonical
    v10._fetch_kosdaq_foreign_flow = _fetch_kosdaq_canonical
    watch.add_event = add_event_strict
    v10._kosdaq_hit_keys = kosdaq_hit_keys_strict
    v10._market_flow_lines = market_flow_lines_strict
    v15._load_final_history = _sanitized_final_history
    v15._persist_final_history = _persist_candidates_and_final_history
    v15._safe_persist_ls_history = _safe_no_ls_history
    # Only the v16 target execution replaces the old direction-inversion
    # and undated sequential quotes. Leave the shared legacy helpers and
    # separate rotation watcher untouched for their own callers.
    legacy12=core.v12
    legacy11=legacy12.v11
    old_impact=legacy11._append_fx_equity_context
    old_beauty=legacy12._append_cosmetics_fx_context
    old_auto=legacy12._append_auto_fx_timing
    legacy11._append_fx_equity_context=lambda: None
    legacy12._append_cosmetics_fx_context=lambda: None
    legacy12._append_auto_fx_timing=lambda: None
    captured = io.StringIO()
    try:
        with contextlib.redirect_stdout(captured):
            rc = v15.main()
    finally:
        legacy11._append_fx_equity_context=old_impact
        legacy12._append_cosmetics_fx_context=old_beauty
        legacy12._append_auto_fx_timing=old_auto
        watch.load_state = original_loader
        core.LS_DAILY_TOLERANCE_EOK = _ORIGINAL_LS_TOL_EOK
        core.LS_DAILY_TOLERANCE_PCT = _ORIGINAL_LS_TOL_PCT
        watch.fetch_kospi_foreign_flow = _ORIGINAL_FETCH_KOSPI_FLOW
        v10._fetch_kosdaq_foreign_flow = _ORIGINAL_FETCH_KOSDAQ_FLOW
        watch.add_event = _ORIGINAL_ADD_EVENT
        v10._kosdaq_hit_keys = _ORIGINAL_KOSDAQ_HIT_KEYS
        v10._market_flow_lines = _ORIGINAL_MARKET_FLOW_LINES
        v15._load_final_history = _ORIGINAL_V15_LOAD_FINAL
        v15._persist_final_history = _ORIGINAL_FINAL_PERSIST
        v15._safe_persist_ls_history = _ORIGINAL_SAFE_LS_PERSIST
    _postprocess_source_note()
    _postprocess_missing_three_day_status()
    _annotate_operating_evidence(book, book_error)
    for line in captured.getvalue().splitlines():
        if not line.startswith(('- KOSPI 외국인:', '- KOSDAQ 외국인:')):
            print(line)
    if watch.STATUS_PATH.exists():
        for line in watch.STATUS_PATH.read_text(encoding='utf-8').splitlines():
            if line.startswith(('- KOSPI ', '- KOSDAQ ')) and ('확정 순수급' in line or '확정 수급 확인 불가' in line):
                print(line)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())