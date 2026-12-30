"""Read-only industry context for existing KOSPI/KOSDAQ five-minute buy alerts.

Dated t1621 minute history provides cumulative industry net-buy amounts. Its
currency multiplier is unverified, so it is used for ranking only. Legacy UBM
observations are accepted only when both receipt and source clocks precede the
boundary within 30s. Dated history may be queried after a boundary; its actual
observation date/time must precede it within 30s. No interpolation, future
observations, investor mixing, or standalone industry alerts are used.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import io
import json
import math
import os
import re
import time
from collections import defaultdict
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from kospi_shock_enrichment import _display_name, _is_real_industry
from market_investors import actor_label

KST = ZoneInfo("Asia/Seoul")
INVESTORS = {"개인": "0008", "외국인": "0017", "기관": "0018", "투신": "0003",
             "금융투자": "0001"}
KOSPI_HISTORY_INVESTORS = {**INVESTORS, "연기금": "0006"}
MAX_GAP_SEC = 30.0
SOURCE = "LS UBM 통합 업종별투자자별매매현황"
GUIDE_URL = "https://openapi.ls-sec.co.kr/apiservice?api_id=9a2800c3-9bf2-4d67-8d83-905074f06646"


def _number(value: Any) -> float | None:
    try:
        if isinstance(value, bool) or value is None or str(value).strip() == "":
            return None
        result = float(str(value).replace(",", "").strip())
        return result if math.isfinite(result) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _industry(code: str, name: str, market: str = "KOSDAQ") -> bool:
    # 2026-10-14 t8424: 306 is the manufacturing aggregate; 340..346
    # are size/company/index classifications, not separate industry sectors.
    aggregates = {"301", "306", "340", "341", "342", "343", "344", "345", "346"}
    if market == "KOSPI":
        # Market/size indices and the manufacturing aggregate are not sectors.
        aggregates = {"001", "002", "003", "004"}
    pattern = {"KOSPI": r"0\d{2}", "KOSDAQ": r"3\d{2}"}.get(market)
    return bool(pattern and re.fullmatch(pattern, code) and code not in aggregates and 0 < len(name) <= 60
                and name != code and name.replace(" ", "") not in {"제조", "제조업"}
                and "코스닥" not in name and "KOSDAQ" not in name.upper()
                and _is_real_industry(name, code))


def _clock(value: Any, received_ts: float) -> float | None:
    """Never substitute receipt time for a missing/invalid upstream clock."""
    digits = str(value or "").strip()
    if not re.fullmatch(r"\d{6}(?:\d{2})?", digits):
        return None
    try:
        day = dt.datetime.fromtimestamp(received_ts, KST)
        return day.replace(hour=int(digits[:2]), minute=int(digits[2:4]),
                           second=int(digits[4:6]), microsecond=0).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _time(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, KST).strftime("%H:%M:%S")


_NATIVE_HEADER = re.compile(
    rb'^\{"record_type": "industry_history_snapshot", "source_tr": "t1621", '
    rb'"market": "(KOSPI|KOSDAQ)", "upcode": "(\d{3})", ')
_NATIVE_RECEIPT = re.compile(rb', "received_ts": (\d+(?:\.\d+)?)\}\r?\n\Z')


def _journal_lines(payload: bytes, market: str, day: dt.date, now: float):
    """Index the collector's standard lines before decoding large rolling histories.

    Keep ties for conflict checks. The complete selected JSON (including failed
    reads) still goes through the normal provider and date checks. Nonstandard
    lines, incomplete tails and coverage records use the full parser.
    """
    latest = {}
    for line in io.BytesIO(payload):
        if latest and line.startswith(b'{"ts": ') and b'"source_tr": "UBM"' in line:
            # A dated history for this market takes precedence over UBM.
            continue
        head = _NATIVE_HEADER.match(line)
        if head is None:
            yield line
            continue
        if head[1] != market.encode("ascii"):
            continue
        tail = _NATIVE_RECEIPT.search(line, max(0, len(line) - 60))
        received = _number(tail[1].decode("ascii")) if tail else None
        if (received is None or not 0 < received <= now
                or dt.datetime.fromtimestamp(received, KST).date() != day):
            yield line
            continue
        previous = latest.get(head[2])
        if previous is None or received > previous[0]:
            latest[head[2]] = (received, [line])
        elif received == previous[0] and line not in previous[1]:
            previous[1].append(line)
    for _, records in latest.values():
        yield from records


def _retain_latest_history(latest: dict, row: dict, market: str, day: dt.date, now: float) -> bool:
    code = str(row.get("upcode") or "")
    stamp = _number(row.get("received_ts"))
    if (row.get("market") != market or not _industry(code, _display_name(row.get("industry")), market)
            or stamp is None or not 0 < stamp <= now or dt.datetime.fromtimestamp(stamp, KST).date() != day):
        return False
    old = latest.get(code)
    if old is None or stamp > float(old["received_ts"]):
        latest[code] = row
    elif stamp == float(old["received_ts"]) and old != row:
        latest[code] = {**row, "status": "conflicting_same_receipt"}
    return True


def _native_history_context(block: dict[str, Any], records: list[dict[str, Any]],
                            expected: set[str] | None, start: float, end: float,
                            session_open: float) -> dict[str, Any]:
    """Use explicit dated t1621 history, retrieved after a source boundary.

    UBM and t1621 amounts are never mixed: their monetary multipliers have not
    been verified. A latest failed/invalid history response does not fall back
    to an older response for that industry.
    """
    block.update(source="LS t1621 통합 업종별분별투자자매매동향", source_tr="t1621",
                 source_guide="https://openapi.ls-sec.co.kr/apiservice?api_id=c148a42f-51a7-4446-b6df-10d6056dd75b",
                 unit_reason="공식 t1621 순매수거래대금 필드의 금액 단위 미확인",
                 timestamp_basis="native dated minute history", rows=[], top=[])
    day = dt.datetime.fromtimestamp(start, KST).date()
    latest: dict[str, dict[str, Any]] = {}
    now = time.time()
    for record in records:
        _retain_latest_history(latest, record, block["market"], day, now)
    block["observed_industries"] = len(latest)
    block["expected_industries"] = len(expected) if expected is not None else None
    codes = KOSPI_HISTORY_INVESTORS if block["market"] == "KOSPI" else INVESTORS
    field, actor_code = {"개인": ("indmsamt", "indcode"), "외국인": ("formsamt", "forcode"),
                         "기관": ("sysmsamt", "syscode"), "투신": ("invmsamt", "invcode"),
                         "금융투자": ("stomsamt", "stocode"),
                         "연기금": ("monmsamt", "moncode")}[block["investor"]]
    block["source_amount_field"] = field
    block["ranking_basis"] = "positive end_" + field + " - start_" + field
    exclusions: dict[str, int] = defaultdict(int)
    for code, snapshot in latest.items():
        if expected is not None and code not in expected:
            exclusions["outside_master"] += 1
            continue
        body = snapshot.get("response") or {}
        if not isinstance(body, dict):
            exclusions["invalid_history_response"] += 1
            continue
        header = body.get("t1621OutBlock") or {}
        request = snapshot.get("request") or {}
        query = request.get("t1621InBlock") or {} if isinstance(request, dict) else {}
        if not isinstance(query, dict):
            query = {}
        if (snapshot.get("status") != "success" or snapshot.get("source_unit") not in (None, "UNVERIFIED")
                or body.get("rsp_cd") not in (None, "00000", "0000")
                or not isinstance(header, dict)
                or str(header.get(actor_code) or "").zfill(4) != codes[block["investor"]]
                or header.get("ex_upcode") != "U" + code
                or query.get("upcode") != code or query.get("exchgubun") != "U"
                or query.get("bgubun") != "0"):
            exclusions["invalid_history_response"] += 1
            continue
        rows = body.get("t1621OutBlock1") or []
        if isinstance(rows, dict):
            rows = [rows]
        points: dict[float, dict[str, Any]] = {}
        conflicts: set[float] = set()
        malformed = False
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                malformed = True
                continue
            stamp = str(row.get("datetime") or "").strip()
            date, clock = str(row.get("date") or "").strip(), str(row.get("time") or "").strip()
            # Actual LS responses return datetime as a repeated YYYYMMDD,
            # despite its 14-character guide declaration. Use the explicit
            # response date+time; accept the alias only when its date agrees.
            if date and clock:
                explicit = date + clock.zfill(6)
                if stamp and stamp not in {date, explicit}:
                    malformed = True
                    continue
                stamp = explicit
            if not re.fullmatch(r"\d{14}", stamp):
                malformed = True
                continue
            if date and date != stamp[:8] or clock and clock.zfill(6) != stamp[8:]:
                malformed = True
                continue
            try:
                ts = dt.datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=KST).timestamp()
            except ValueError:
                malformed = True
                continue
            if not (session_open <= ts <= end) or dt.datetime.fromtimestamp(ts, KST).date() != day:
                continue
            if ts > float(snapshot["received_ts"]):
                malformed = True
                continue
            value = _number(row.get(field))
            if ts in points and points[ts]["msval"] != value:
                conflicts.add(ts)
            points[ts] = {"source_ts": ts, "received_ts": snapshot["received_ts"],
                          "source_time": stamp, "msval": value, "ex_upcode": header["ex_upcode"],
                          "investor_code": str(header[actor_code]).zfill(4),
                          "timestamp_basis": "t1621 dated minute history"}
        if malformed:
            exclusions["invalid_dated_history"] += 1
            continue
        selected = []
        for boundary in (start, end):
            eligible = [ts for ts in points if ts <= boundary]
            if not eligible:
                break
            ts = max(eligible)
            point = points[ts]
            if boundary - ts > MAX_GAP_SEC or ts in conflicts or point["msval"] is None:
                break
            selected.append(point)
        if len(selected) != 2 or selected[0]["source_ts"] >= selected[1]["source_ts"]:
            exclusions["unaligned_history"] += 1
            continue
        a, b = selected
        delta = b["msval"] - a["msval"]
        if not math.isfinite(delta):
            exclusions["nonfinite_delta"] += 1
            continue
        block["rows"].append({"code": code, "name": _display_name(snapshot["industry"]),
                              "investor": block["investor"], "delta_raw": delta,
                              "start_value_raw": a["msval"], "end_value_raw": b["msval"],
                              "start": a, "end": b, "start_gap_sec": start - a["source_ts"],
                              "end_gap_sec": end - b["source_ts"],
                              "history_received_ts": snapshot["received_ts"]})
    block["rows"].sort(key=lambda x: (-x["delta_raw"], x["code"]))
    block["covered_industries"] = len(block["rows"])
    block["coverage_complete"] = bool(expected and {x["code"] for x in block["rows"]} == expected)
    block["excluded"] = dict(exclusions)
    block["top"] = [x for x in block["rows"] if x["delta_raw"] > 0][:3]
    block["available"] = bool(block["top"])
    block["reason"] = None if block["top"] else (
        "확인된 업종에 순매수 증가 없음" if block["rows"] else "같은 구간의 분별 업종 원자료 확인 부족")
    return block


def industry_buy_context(start_ts: float, end_ts: float, investor: str,
                         *, path: Path | None = None,
                         session_open_ts: float | None = None,
                         market: str = "KOSDAQ") -> dict[str, Any]:
    """Rank positive cumulative changes among independently aligned industries.

    The current journal can be appended while we read it. An unfinished final
    JSON line is excluded; malformed complete records are reported in coverage.
    Same-clock UBM updates are valid, but only payloads actually received before
    the selected boundary can contribute to that boundary.
    """
    block: dict[str, Any] = {
        "version": "market-surge-industries-v4", "market": market,
        "investor": investor, "requested_window": [start_ts, end_ts],
        "available": False, "rows": [], "top": [], "source": SOURCE,
        "source_guide": GUIDE_URL, "source_unit": "UNVERIFIED",
        "display_unit": None, "unit_verified": False,
        "unit_reason": "공식 UBM msval 필드 설명에 금액 단위 없음",
        "ranking_basis": "positive end_msval - start_msval",
        "max_gap_sec": MAX_GAP_SEC, "covered_industries": 0,
        "observed_industries": 0, "expected_industries": None,
        "coverage_complete": False, "excluded": {},
    }

    def hold(reason: str) -> dict[str, Any]:
        block["reason"] = reason
        return block

    if market not in {"KOSPI", "KOSDAQ"}:
        return hold("업종 시장 구분 확인 불가")
    start, end = _number(start_ts), _number(end_ts)
    codes = KOSPI_HISTORY_INVESTORS if market == "KOSPI" else INVESTORS
    if investor not in codes or start is None or end is None or not 300 <= end - start <= 330:
        return hold("같은 투자자의 유효한 5분 구간 없음")
    try:
        start_day = dt.datetime.fromtimestamp(start, KST).date()
        end_day = dt.datetime.fromtimestamp(end, KST).date()
    except (ValueError, OverflowError, OSError):
        return hold("업종 기준점의 시각 확인 불가")
    if start_day != end_day:
        return hold("업종 기준점의 거래일 불일치")
    if session_open_ts is None or start < session_open_ts:
        return hold("정규장 시작 이후의 기준점 확인 불가")
    p = path or Path(os.getenv("KOSPI_INDUSTRY_FLOW_PATH", "out/kospi_industry_flow.jsonl"))
    try:
        payload = p.read_bytes()
    except OSError:
        return hold("업종 수급 자료 없음 또는 읽기 실패")
    block["journal_sha256"] = hashlib.sha256(payload).hexdigest()
    block["journal_bytes"] = len(payload)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    saw_history = False
    tainted: dict[str, list[float]] = defaultdict(list)
    expected: set[str] | None = None
    history_expected: set[str] | None = None
    invalid: dict[str, int] = defaultdict(int)

    def taint(code: str, row: dict[str, Any]) -> None:
        received = _number(row.get("received_ts"))
        if received is not None and start - MAX_GAP_SEC <= received <= end:
            tainted[code].append(received)

    # One intraday journal can exceed 200 MB. Keep only the newest dated
    # response per sector, including failures, without copying every line.
    newest: dict[str, dict[str, Any]] = {}
    observed_at = time.time()
    for line in _journal_lines(payload, market, start_day, observed_at):
        try:
            row = json.loads(line)
        except (ValueError, UnicodeError):
            # A concurrently written trailing fragment is not a source record.
            key = "incomplete_tail" if not line.endswith(b"\n") else "malformed_json"
            invalid[key] += 1
            continue
        if not isinstance(row, dict):
            invalid["invalid_record"] += 1
            continue
        if row.get("record_type") == "industry_history_snapshot" and row.get("source_tr") == "t1621":
            if row.get("market") == market:
                saw_history = True
                if not _retain_latest_history(newest, row, market, start_day, observed_at):
                    invalid["invalid_history_header"] += 1
            continue
        if row.get("record_type") == "subscription_coverage":
            stamp = _number(row.get("ts"))
            items = row.get("expected")
            if (row.get("market") == market and row.get("source_tr") == "UBM"
                    and stamp is not None and session_open_ts - 3600 <= stamp <= time.time()
                    and dt.datetime.fromtimestamp(stamp, KST).date() == start_day and isinstance(items, list)):
                history_expected = {str(x.get("code")) for x in items if isinstance(x, dict)
                                    and _industry(str(x.get("code")), _display_name(x.get("name")), market)}
            if (row.get("market") == market and row.get("source_tr") == "UBM"
                    and stamp is not None and session_open_ts - 3600 <= stamp <= end
                    and dt.datetime.fromtimestamp(stamp, KST).date() == start_day):
                if isinstance(items, list):
                    expected = {str(x.get("code")) for x in items if isinstance(x, dict)
                                and _industry(str(x.get("code")), _display_name(x.get("name")), market)}
            continue
        # The KOSPI pension series is only sourced from dated t1621 rows.
        if investor not in INVESTORS or row.get("investor") != investor:
            continue
        code = str(row.get("upcode") or "").strip()
        name = _display_name(row.get("industry"))
        if not _industry(code, name, market):
            if re.fullmatch(r"0\d{2}" if market == "KOSPI" else r"3\d{2}", code) and (not name or len(name) > 60 or name == code):
                taint(code, row)
                invalid["invalid_industry_name"] += 1
            continue
        # The preserved exchange code proves an integrated subscription; K/N
        # observations and actor-name/code contradictions cannot be accepted.
        if (row.get("ex_upcode") != "U" + code
                or row.get("source_tr", "UBM") != "UBM"):
            invalid["exchange_or_source_mismatch"] += 1
            continue
        if row.get("investor_code") != INVESTORS[investor]:
            taint(code, row)
            invalid["actor_mismatch"] += 1
            continue
        if row.get("source_unit") not in (None, "UNVERIFIED"):
            taint(code, row)
            invalid["incompatible_unit"] += 1
            continue
        received = _number(row.get("received_ts"))
        source = _clock(row.get("source_time"), received) if received is not None else None
        stored_source = _number(row.get("source_ts"))
        value = _number(row.get("msval"))
        if (received is None or source is None or stored_source is None or value is None
                or abs(source - stored_source) > 0.01 or source > received
                or dt.datetime.fromtimestamp(source, KST).date() != start_day):
            invalid["invalid_value_or_clock"] += 1
            taint(code, row)
            continue
        if source < session_open_ts or received > end or received < start - MAX_GAP_SEC:
            continue
        grouped[code].append({
            "code": code, "name": name, "msval": value,
            "received_ts": received, "source_ts": source,
            "source_time": row["source_time"], "ex_upcode": row["ex_upcode"],
            "investor_code": row["investor_code"],
        })
    if saw_history:
        result = _native_history_context(block, list(newest.values()), history_expected, start, end, session_open_ts)
        if invalid.get("malformed_json") or invalid.get("invalid_record") or invalid.get("invalid_history_header"):
            result["coverage_complete"] = False
        return result
    if investor not in INVESTORS:
        return hold("연기금 업종별 5분 원자료 확인 불가")
    block["source_tr"] = "UBM"
    block["observed_industries"] = len(grouped)
    block["expected_industries"] = len(expected) if expected is not None else None
    for code, rows in grouped.items():
        if expected is not None and code not in expected:
            invalid["outside_master"] += 1
            continue
        points = []
        for target in (start, end):
            prior = [x for x in rows if x["received_ts"] <= target and x["source_ts"] <= target]
            if not prior:
                break
            latest = max(x["received_ts"] for x in prior)
            if any(latest <= ts <= target for ts in tainted[code]):
                invalid["invalid_latest_boundary"] += 1
                break
            choices = [x for x in prior if x["received_ts"] == latest]
            if len({(x["msval"], x["source_ts"], x["name"]) for x in choices}) != 1:
                invalid["conflicting_boundary"] += 1
                break
            point = choices[-1]
            if max(target - point["received_ts"], target - point["source_ts"]) > MAX_GAP_SEC:
                break
            points.append(point)
        if len(points) != 2:
            invalid["unaligned_industry"] += 1
            continue
        a, b = points
        if a["source_ts"] >= b["source_ts"] or a["name"] != b["name"]:
            invalid["incompatible_boundaries"] += 1
            continue
        delta = b["msval"] - a["msval"]
        if not math.isfinite(delta):
            invalid["nonfinite_delta"] += 1
            continue
        block["rows"].append({
            "code": code, "name": b["name"], "investor": investor,
            "delta_raw": delta, "start_value_raw": a["msval"], "end_value_raw": b["msval"],
            "start": a, "end": b,
            "start_gap_sec": start - a["source_ts"], "end_gap_sec": end - b["source_ts"],
            "start_received_gap_sec": start - a["received_ts"],
            "end_received_gap_sec": end - b["received_ts"],
        })
    block["rows"].sort(key=lambda x: (-x["delta_raw"], x["code"]))
    block["covered_industries"] = len(block["rows"])
    block["coverage_complete"] = bool(expected and {x["code"] for x in block["rows"]} == expected
                                      and not invalid.get("malformed_json") and not invalid.get("invalid_record"))
    block["excluded"] = dict(invalid)
    block["top"] = [x for x in block["rows"] if x["delta_raw"] > 0][:3]
    block["available"] = bool(block["top"])
    block["reason"] = None if block["top"] else (
        "확인된 업종에 순매수 증가 없음" if block["rows"] else "같은 구간의 업종 기준점·원자료 시각 확인 부족")
    return block


def industry_context_lines(block: dict[str, Any] | None, investor: str,
                           start_ts: float, end_ts: float, *, market: str = "KOSDAQ") -> list[str]:
    if (not block or block.get("market") != market or block.get("investor") != investor
            or block.get("requested_window") != [start_ts, end_ts]):
        return ["• 업종 순매수 증가 확인 보류 — 같은 투자자·구간의 자료 없음"]
    top = block.get("top") or []
    coverage = f"확인 {block['covered_industries']}개"
    expected = block.get("expected_industries")
    if expected is not None:
        coverage += f" / 수집 대상 {expected}개"
    coverage += " · 전체 업종 순위 확정 보류" if not block.get("coverage_complete") else " · 수집 대상 모두 정렬 확인"
    if expected is not None and expected > block["covered_industries"]:
        missing = expected - block["covered_industries"]
        excluded = block.get("excluded") or {}
        timing = min(missing, excluded.get("unaligned_history", 0))
        reasons = []
        if timing:
            reasons.append(f"시각 정렬 불가 {timing}개")
        if missing > timing:
            reasons.append(f"자료 미확인 {missing - timing}개")
        coverage += " (" + " · ".join(reasons) + ")"
    if not top:
        return [f"• 업종 순매수 증가 확인 보류 — {html.escape(str(block.get('reason') or '자료 부족'))}",
                "• 업종 확인 범위: " + coverage]
    lines = [f"• <b>{html.escape(actor_label(investor))} 업종 순매수 증가 상위 {len(top)}개</b> (확인된 업종 기준)"]
    for rank, row in enumerate(top, 1):
        lines.append(f"  {rank}. <b>{html.escape(row['name'])}</b> · 표본 {_time(row['start']['source_ts'])}~{_time(row['end']['source_ts'])}")
    lines += ["• 업종 확인 범위: " + coverage,
              "• 전체 수급과 같은 구간 조회 · 업종 기준점 시차 최대 30초",
              "• 업종 금액: 원자료 단위 미확인으로 표시 보류"]
    return lines
