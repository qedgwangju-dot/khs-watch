"""Incident-window sector selling, read-only and independent of alert delivery.

The collector's dated t1621 histories and UBM snapshots are reused without
changing the separate five-minute buy alerts. Each actor's ranking uses one
source only. Both source times must precede the price boundaries by at most
30 seconds. An unverified monetary multiplier is never converted.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from kosdaq_surge_industries import (
    INVESTORS, KST, MAX_GAP_SEC, _clock, _industry, _native_history_context, _number,
)
from kospi_shock_enrichment import _display_name
from market_investors import actor_label

ACTORS = ("외국인", "기관", "개인", "투신", "금융투자")
_NUMBER_AFTER_COLON = re.compile(rb'\s*:\s*(-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*[,}]')


def _history_key(raw: bytes) -> tuple[dict[str, Any], float] | None:
    """Read the small collector header; fully validate selected JSON later.

    The collector emits the request after market/code and appends received_ts
    after the response. Nonstandard or malformed records use the full parser.
    """
    marker = raw.find(b'"request"')
    last_time = raw.rfind(b'"received_ts"')
    if marker < 0 or last_time < 0:
        return None
    try:
        header = json.loads(raw[:marker].rstrip().removesuffix(b',') + b'}')
        match = _NUMBER_AFTER_COLON.match(raw, last_time + len(b'"received_ts"'))
        received = _number(match.group(1).decode('ascii')) if match else None
        if not isinstance(header, dict) or received is None:
            return None
        return header, received
    except (UnicodeError, ValueError):
        return None


def _ubm_context(actor: str, market: str, grouped: dict, tainted: dict,
                 expected: set[str] | None, start: float, end: float) -> dict[str, Any]:
    data: dict[str, Any] = {"market": market, "investor": actor, "source_tr": "UBM", "rows": [],
                            "expected_industries": len(expected) if expected is not None else None}
    for code, rows in grouped[actor].items():
        if expected is not None and code not in expected:
            continue
        points = []
        for target in (start, end):
            prior = [r for r in rows if r["received_ts"] <= target and r["source_ts"] <= target]
            if not prior:
                break
            received = max(r["received_ts"] for r in prior)
            choices = [r for r in prior if r["received_ts"] == received]
            if (any(received <= t <= target for t in tainted[actor][code])
                    or len({(r["msval"], r["source_ts"], r["name"]) for r in choices}) != 1):
                break
            point = choices[-1]
            if max(target - received, target - point["source_ts"]) > MAX_GAP_SEC:
                break
            points.append(point)
        if (len(points) != 2 or points[0]["source_ts"] >= points[1]["source_ts"]
                or points[0]["name"] != points[1]["name"]):
            continue
        a, b = points
        if not math.isfinite(b["msval"] - a["msval"]):
            continue
        data["rows"].append({"code": code, "name": b["name"], "investor": actor,
                             "delta_raw": b["msval"] - a["msval"], "start": a, "end": b})
    data["covered_industries"] = len(data["rows"])
    data["coverage_complete"] = bool(expected and {x["code"] for x in data["rows"]} == expected)
    return data


def shock_sector_context(start_ts: float, end_ts: float, *, market: str,
                         session_open_ts: float | None,
                         path: Path | None = None) -> dict[str, Any]:
    block: dict[str, Any] = {"market": market, "requested_window": [start_ts, end_ts],
                             "actors": {}, "reason": None, "source_tr": "t1621"}

    def hold(reason: str) -> dict[str, Any]:
        block["reason"] = reason
        return block

    start, end, opening = _number(start_ts), _number(end_ts), _number(session_open_ts)
    if market not in {"KOSPI", "KOSDAQ"} or start is None or end is None or opening is None:
        return hold("시장 또는 장 시작 시각 확인 불가")
    try:
        day = dt.datetime.fromtimestamp(start, KST).date()
        if (dt.datetime.fromtimestamp(end, KST).date() != day
                or dt.datetime.fromtimestamp(opening, KST).date() != day
                or start < opening or end <= start or end > time.time()):
            return hold("정규장 사건 구간 확인 불가")
    except (OverflowError, OSError, ValueError):
        return hold("사건 시각 확인 불가")

    journal = path or Path(os.getenv("KOSPI_INDUSTRY_FLOW_PATH", "out/kospi_industry_flow.jsonl"))
    # Keep only raw latest snapshots per sector. Parsing every historical
    # t1621 response would repeatedly decode megabytes of superseded rows.
    latest_raw: dict[str, dict[str, Any]] = {}

    def remember(code: str, received: float, raw: bytes) -> None:
        old = latest_raw.get(code)
        if old is None or received > old["received"]:
            latest_raw[code] = {"received": received, "raw": raw, "conflict": False}
        elif received == old["received"] and raw != old["raw"]:
            old["conflict"] = True
    expected: set[str] | None = None
    expected_ts = -1.0
    expected_ubm: set[str] | None = None
    expected_ubm_ts = -1.0
    grouped: dict = defaultdict(lambda: defaultdict(list))
    tainted: dict = defaultdict(lambda: defaultdict(list))
    invalid = 0
    try:
        with journal.open("rb") as fp:
            for raw in fp:
                if not raw.endswith(b"\n"):  # The writer can still be appending.
                    invalid += 1
                    continue
                if b'"industry_history_snapshot"' in raw:
                    key = _history_key(raw)
                    if key is not None:
                        head, received = key
                        if (head.get("record_type") == "industry_history_snapshot"
                                and head.get("source_tr") == "t1621" and head.get("market") == market
                                and received <= end
                                and dt.datetime.fromtimestamp(received, KST).date() == day):
                            remember(str(head.get("upcode") or ""), received, raw)
                        continue
                try:
                    row = json.loads(raw)
                except (ValueError, UnicodeError):
                    invalid += 1
                    continue
                if not isinstance(row, dict):
                    continue
                if row.get("record_type") == "industry_history_snapshot" and row.get("source_tr") == "t1621":
                    if row.get("market") != market:
                        continue
                    code = str(row.get("upcode") or "")
                    received = _number(row.get("received_ts"))
                    if (received is None or received > end
                            or dt.datetime.fromtimestamp(received, KST).date() != day
                            or not _industry(code, _display_name(row.get("industry")), market)):
                        continue
                    remember(code, received, raw)
                elif row.get("record_type") == "subscription_coverage" and row.get("source_tr") == "UBM":
                    if row.get("market") != market:
                        continue
                    stamp, items = _number(row.get("ts")), row.get("expected")
                    if (stamp is not None and opening - 3600 <= stamp <= end
                            and stamp >= expected_ts and isinstance(items, list)
                            and dt.datetime.fromtimestamp(stamp, KST).date() == day):
                        expected = {str(x.get("code")) for x in items if isinstance(x, dict)
                                    and _industry(str(x.get("code")), _display_name(x.get("name")), market)}
                        expected_ts = stamp
                    if (stamp is not None and opening - 3600 <= stamp <= end
                            and stamp >= expected_ubm_ts and isinstance(items, list)
                            and dt.datetime.fromtimestamp(stamp, KST).date() == day):
                        expected_ubm = {str(x.get("code")) for x in items if isinstance(x, dict)
                                        and _industry(str(x.get("code")), _display_name(x.get("name")), market)}
                        expected_ubm_ts = stamp
                elif row.get("source_tr", "UBM") == "UBM" and row.get("investor") in INVESTORS:
                    actor, code = row["investor"], str(row.get("upcode") or "").strip()
                    received = _number(row.get("received_ts"))
                    if received is None or not any(target - MAX_GAP_SEC <= received <= target
                                                   for target in (start, end)):
                        continue
                    name, val = _display_name(row.get("industry")), _number(row.get("msval"))
                    source = _clock(row.get("source_time"), received)
                    saved_source = _number(row.get("source_ts"))
                    if (not _industry(code, name, market) or row.get("ex_upcode") != "U" + code
                            or row.get("investor_code") != INVESTORS[actor]
                            or row.get("source_unit") not in (None, "UNVERIFIED") or val is None
                            or source is None or saved_source is None or abs(source - saved_source) > 0.01
                            or source > received or source < opening
                            or dt.datetime.fromtimestamp(source, KST).date() != day):
                        tainted[actor][code].append(received)
                        continue
                    grouped[actor][code].append({"name": name, "msval": val, "source_ts": source,
                                                  "received_ts": received})
    except (OSError, ValueError, OverflowError):
        return hold("업종 원자료 파일 없음 또는 읽기 실패")

    latest: list[dict[str, Any]] = []
    for code, item in latest_raw.items():
        try:
            row = json.loads(item["raw"])
        except (ValueError, UnicodeError):
            invalid += 1
            continue
        if (not isinstance(row, dict) or row.get("record_type") != "industry_history_snapshot"
                or row.get("source_tr") != "t1621" or row.get("market") != market
                or str(row.get("upcode") or "") != code or _number(row.get("received_ts")) != item["received"]
                or not _industry(code, _display_name(row.get("industry")), market)):
            continue
        if item["conflict"]:
            row = {**row, "status": "conflicting_same_receipt"}
        latest.append(row)
    block["invalid_journal_lines"] = invalid
    for investor in ACTORS:
        data = _native_history_context({"market": market, "investor": investor}, latest,
                                       expected, start, end, opening)
        # A dated bar cannot have been observed before its own source clock.
        # Use the incident-time snapshot so later rolling histories cannot
        # erase the beginning of a long-completed event.
        data["rows"] = [row for row in data["rows"]
                        if row["start"]["source_ts"] <= (_number(row["start"]["received_ts"]) or 0)
                        and row["end"]["source_ts"] <= (_number(row["end"]["received_ts"]) or 0)]
        data["covered_industries"] = len(data["rows"])
        data["coverage_complete"] = bool(expected and {r["code"] for r in data["rows"]} == expected)
        ubm = _ubm_context(investor, market, grouped, tainted, expected_ubm, start, end)
        if ubm["covered_industries"] > data["covered_industries"]:
            data = ubm
        data["rows"].sort(key=lambda row: (row["delta_raw"], row["code"]))
        data["top"] = [row for row in data["rows"] if row["delta_raw"] < 0][:3]
        data["ranking_basis"] = "negative change in cumulative net purchases, most negative first"
        data["available"] = bool(data["top"])
        data["reason"] = (None if data["top"] else
                          "확인된 업종에 순매도 없음" if data["rows"] else
                          "같은 구간의 업종 기준점·원자료 시각 부족")
        block["actors"][investor] = data
    return block


def shock_sector_lines(block: dict[str, Any] | None, market: str,
                       start_ts: float, end_ts: float) -> list[str]:
    lines = ["", "<b>그 구간에서 어떤 업종을 순매도했나</b>"]
    if (not block or block.get("market") != market
            or block.get("requested_window") != [start_ts, end_ts]):
        return lines + ["• 업종별 수급 확인 보류 — 같은 시장·사건 구간의 원자료 부족"]
    if block.get("reason"):
        return lines + ["• 업종별 수급 확인 보류 — " + html.escape(str(block["reason"]))]
    for actor in ACTORS:
        info = (block.get("actors") or {}).get(actor) or {}
        count, expected = info.get("covered_industries", 0), info.get("expected_industries")
        coverage = f"{count}/{expected}개" if expected is not None else f"확인 {count}개 · 대상 미확인"
        top = info.get("top") or []
        if top:
            names = " · ".join(html.escape(str(row["name"])) for row in top)
            gap = max(max(start_ts - row["start"]["source_ts"], end_ts - row["end"]["source_ts"])
                      for row in top)
            detail = f"확인 업종 중 {names} (기준점 시차 최대 {gap:.0f}초)"
        elif count:
            detail = "확인 업종에 순매도 없음"
        else:
            detail = "확인 보류"
        source = info.get("source_tr", "t1621")
        lines.append(f"• {html.escape(actor_label(actor))} ({coverage} · {source}): {detail}")
    lines += ["• 순위는 각 주체의 당일 누적 순매수 변화 중 음수 순서 · 확인 업종 범위에 한정",
              f"• LS t1621 또는 UBM 통합 현물 · 각 업종 기준점은 사건 시각 이전 최대 {int(MAX_GAP_SEC)}초",
              "• 전체 업종 순위는 미확인 자료가 있으면 확정하지 않음 · 금액 단위 미확인으로 금액 표시 보류",
              "• 투신·금융투자는 기관계에 포함되며 기관계와 합산하지 않음"]
    return lines
