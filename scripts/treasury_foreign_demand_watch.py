#!/usr/bin/env python3
"""Track foreign demand for U.S. Treasuries from official TIC and Fed H.4.1.

Monthly TIC alerts always fire for a new month. Weekly Fed custody alerts fire only
when the weekly/4-week move is material. The output explicitly separates changes
in holdings from transaction flows and valuation effects so falling market value
is not mislabeled as outright selling.
"""

from __future__ import annotations

import csv
import html as htmllib
import json
import math
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
DATA = ROOT / "data"
STATE = DATA / "treasury_foreign_demand_state.json"
NEXT_STATE = DATA / "treasury_foreign_demand_state_next.json"
ALERT = OUT / "treasury_foreign_demand_alert.md"
TITLE = OUT / "treasury_foreign_demand_title.txt"
DETAIL = OUT / "treasury_foreign_demand_detail.json"
STATUS = OUT / "treasury_foreign_demand_status.md"

TABLE5 = "https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/slt_table5.txt"
TABLE3 = "https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/slt_table3.txt"
H41 = "https://www.federalreserve.gov/releases/h41/current/"

TRACKED = [
    "Japan",
    "United Kingdom",
    "China, Mainland",
    "Belgium",
    "Luxembourg",
    "Cayman Islands",
    "Korea, South",
]
DISPLAY = {
    "Japan": "일본",
    "United Kingdom": "영국",
    "China, Mainland": "중국",
    "Belgium": "벨기에",
    "Luxembourg": "룩셈부르크",
    "Cayman Islands": "케이맨제도",
    "Korea, South": "한국",
}
CORE3 = ["Japan", "United Kingdom", "China, Mainland"]


def fetch(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; khs-treasury-demand-watch/1.0)",
            "Accept": "text/plain,text/html,application/xhtml+xml,*/*",
            "Cache-Control": "no-cache",
        },
    )
    for attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read().decode(r.headers.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            if attempt:
                raise
            time.sleep(1)


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        raise RuntimeError("기존 해외수요 상태 파일 확인 실패 — 기준선 초기화 금지") from exc


def fnum(value: str | None) -> float | None:
    if value is None:
        return None
    value = value.strip().replace(",", "")
    if not value or value.lower() in {"n.a.", "na", "nan", "-"}:
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except ValueError:
        return None


def fmt_bn(v: float | None, *, signed: bool = False) -> str:
    """Format a value expressed in billions of U.S. dollars.

    1 billion dollars = 10 억달러. Values >= $1tn are shown in 조달러.
    """
    if v is None:
        return "확인 불가"
    sign = "+" if signed and v > 0 else ""
    if abs(v) >= 1000:
        return f"{sign}{v/1000:,.3f}조달러"
    return f"{sign}{v*10:,.0f}억달러"


def parse_table5(text: str) -> tuple[list[str], dict[str, list[float | None]]]:
    rows = list(csv.reader(StringIO(text), delimiter="\t"))
    header_i = next(i for i, row in enumerate(rows) if row and row[0].strip() == "Country")
    months = [x.strip() for x in rows[header_i][1:] if x.strip()]
    values: dict[str, list[float | None]] = {}
    for row in rows[header_i + 1 :]:
        if not row or not row[0].strip() or row[0].strip() == "Notes:":
            continue
        name = row[0].strip()
        values[name] = [fnum(x) for x in row[1 : 1 + len(months)]]
    return months, values


def parse_table3(text: str, latest_month: str) -> dict[str, dict[str, float | None]]:
    rows = list(csv.reader(StringIO(text), delimiter="\t"))
    header_i = next(i for i, row in enumerate(rows) if row and row[0].strip() == "country")
    keys = [x.strip() for x in rows[header_i]]
    result: dict[str, dict[str, float | None]] = {}
    for row in rows[header_i + 1 :]:
        if len(row) < len(keys):
            continue
        item = dict(zip(keys, row))
        name = item.get("country", "").strip()
        if name in TRACKED + ["Grand Total"] and item.get("date", "").strip() == latest_month:
            result[name] = {
                "holding_mn": fnum(item.get("for_treas_pos")),
                "net_mn": fnum(item.get("for_treas_net")),
                "lt_net_mn": fnum(item.get("for_lt_treas_net")),
                "lt_val_mn": fnum(item.get("for_lt_treas_valchg")),
                "st_net_mn": fnum(item.get("for_st_treas_net")),
            }
    return result


def strip_html(text: str) -> str:
    text = re.sub(r"<script\b[^>]*>.*?</script>|<style\b[^>]*>.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", htmllib.unescape(text)).strip()


def parse_h41(text: str) -> dict[str, float | str] | None:
    plain = strip_html(text).replace("−", "-").replace("–", "-")
    pat = re.compile(
        r"Marketable U\.S\. Treasury securities\s+1\s+([\d,]+)\s+([+-])?\s*([\d,]+)\s+([+-])?\s*([\d,]+)\s+([\d,]+)",
        re.I,
    )
    m = pat.search(plain)
    if not m:
        return None
    value = float(m.group(1).replace(",", "")) / 1000.0
    weekly = float(m.group(3).replace(",", "")) / 1000.0
    if m.group(2) == "-":
        weekly = -weekly
    yoy = float(m.group(5).replace(",", "")) / 1000.0
    if m.group(4) == "-":
        yoy = -yoy
    date_match = re.search(r"Wednesday\s+([A-Z][a-z]{2}\s+\d{1,2},\s+20\d{2})", plain)
    if not date_match:
        return None  # Never fabricate an observation date from the run date.
    date = date_match.group(1)
    if date_key(date) > datetime.now(KST).date().isoformat():
        return None
    return {"date": date, "value_bn": value, "weekly_bn": weekly, "yoy_bn": yoy}


def classify(holding_change_bn: float, net_flow_bn: float | None, val_bn: float | None) -> str:
    if holding_change_bn < 0 and net_flow_bn is not None and net_flow_bn >= 0:
        return "보유액은 감소했지만 순매도는 아님 → 평가손실·기타 조정 영향 우세"
    if holding_change_bn < 0 and net_flow_bn is not None and net_flow_bn < 0:
        if val_bn is not None and val_bn < 0:
            return "실제 순매도와 평가손실이 동시에 작용"
        return "실제 순매도 확인"
    if holding_change_bn > 0 and net_flow_bn is not None and net_flow_bn > 0:
        return "순매수와 보유액 증가가 함께 확인"
    return "보유액·거래·평가효과 혼합 — 단일 원인 단정 금지"


def build_tic_alert(months: list[str], t5: dict[str, list[float | None]], t3: dict[str, dict[str, float | None]]) -> tuple[str, str, dict]:
    latest = months[0]
    total_now = t5.get("Grand Total", [None])[0]
    total_prev = t5.get("Grand Total", [None, None])[1]
    total_change = total_now - total_prev if total_now is not None and total_prev is not None else None

    core_change = 0.0
    core_net = 0.0
    core_val = 0.0
    core_net_known = True
    core_val_known = True
    country_lines: list[str] = []
    details: dict[str, dict] = {}

    for name in TRACKED:
        vals = t5.get(name, [])
        if len(vals) < 2 or vals[0] is None or vals[1] is None:
            continue
        change = vals[0] - vals[1]
        tx = t3.get(name, {})
        net_mn = tx.get("net_mn")
        val_mn = tx.get("lt_val_mn")
        net_bn = net_mn / 1000.0 if net_mn is not None else None
        val_bn = val_mn / 1000.0 if val_mn is not None else None
        if name in CORE3:
            core_change += change
            if net_bn is None:
                core_net_known = False
            else:
                core_net += net_bn
            if val_bn is None:
                core_val_known = False
            else:
                core_val += val_bn
        line = f"• {DISPLAY[name]}: {fmt_bn(vals[0])} / 전월 {fmt_bn(change, signed=True)}"
        if net_bn is not None:
            line += f" / 순거래 {fmt_bn(net_bn, signed=True)}"
        if val_bn is not None:
            line += f" / 장기채 평가효과 {fmt_bn(val_bn, signed=True)}"
        country_lines.append(line)
        other = change - net_bn - val_bn if net_bn is not None and val_bn is not None else None
        details[name] = {"holding_bn": vals[0], "previous_bn": vals[1], "change_bn": change,
                         "net_bn": net_bn, "lt_val_bn": val_bn, "other_bn": other}

    core_net_v = core_net if core_net_known else None
    core_val_v = core_val if core_val_known else None
    core_signal = classify(core_change, core_net_v, core_val_v)
    core_other = core_change - core_net_v - core_val_v if core_net_v is not None and core_val_v is not None else None
    total_tx = t3.get("Grand Total", {})
    total_net = total_tx.get("net_mn")
    total_lt_net = total_tx.get("lt_net_mn")
    total_st_net = total_tx.get("st_net_mn")
    total_val = total_tx.get("lt_val_mn")

    lines = [
        f"🇺🇸 미 국채 해외수요 점검 — TIC {latest}",
        "",
        "핵심 판단",
        f"일본+영국+중국 보유액 변화: {fmt_bn(core_change, signed=True)}.",
        f"판정: {core_signal}.",
        "※ ‘보유액 감소’와 ‘실제 매도’는 같은 말이 아닙니다. TIC 거래·평가변동을 같이 봅니다.",
        "",
        "확정 숫자",
        f"• 전체 외국인 미 국채 보유액: {fmt_bn(total_prev)} → {fmt_bn(total_now)} / 전월 {fmt_bn(total_change, signed=True)}",
        f"• 전체 순거래(장·단기 합계): {fmt_bn(total_net / 1000 if total_net is not None else None, signed=True)}",
        f"• 일본·영국·중국 미설명 차액(보유액 변화−순거래−장기채 평가효과): {fmt_bn(core_other, signed=True)}",
        "• 미설명 차액은 기타 조정·분류·시차 및 반올림 등이 포함될 수 있으며 특정 원인이나 실제 매도로 확정하지 않습니다.",
        *country_lines,
        "",
        "시장 의미",
        "• 실제 해외 순매도가 확대되면 국채를 받아줄 민간 수요가 더 필요 → 기간 프리미엄·10년/30년 금리 상승 압력.",
        "• 보유액 감소가 주로 평가손실이면 ‘외국이 대규모로 던졌다’는 해석은 과장입니다.",
        "• 장기 실질금리가 같이 오르면 AI·성장주는 할인율 부담이 커집니다.",
        "",
        "주의",
        "• 영국·벨기에·룩셈부르크·케이맨은 보관기관 위치 효과가 커 최종 실소유자로 단정하면 안 됩니다.",
        "• ‘중국이 판 물량을 영국이 그대로 샀다’는 1:1 연결도 TIC만으로는 확인할 수 없습니다.",
        "",
        "다음 확인",
        "• 다음 월간 TIC: 국가별 보유액 + 순거래 + 장기채 평가변동",
        "• 주간 Fed H.4.1 해외 공식계정 국채 보관잔액",
        "• 10년·30년 입찰 응찰률·꼬리·간접낙찰 비중으로 실제 수요 재검증",
        "",
        f"원문: {TABLE5}",
        f"거래·평가 분해: {TABLE3}",
    ]
    detail = {
        "type": "tic",
        "month": latest,
        "total_bn": total_now,
        "total_previous_bn": total_prev,
        "total_change_bn": total_change,
        "total_net_bn": total_net / 1000 if total_net is not None else None,
        "total_lt_net_bn": total_lt_net / 1000 if total_lt_net is not None else None,
        "total_st_net_bn": total_st_net / 1000 if total_st_net is not None else None,
        "total_lt_val_bn": total_val / 1000 if total_val is not None else None,
        "core3_previous_bn": sum(t5[n][1] for n in CORE3 if n in details),
        "core3_holding_bn": sum(t5[n][0] for n in CORE3 if n in details),
        "core3_other_bn": core_other,
        "months": months[:13],
        "series": {n: t5[n][:13] for n in ["Grand Total"] + TRACKED if n in t5},
        "core3_change_bn": core_change,
        "core3_net_bn": core_net_v,
        "core3_lt_val_bn": core_val_v,
        "countries": details,
    }
    return f"🇺🇸 TIC {latest} 미 국채 해외수요", "\n".join(lines), detail


def date_key(value):
    for pattern in ("%Y-%m-%d", "%b %d, %Y"):
        try:
            return datetime.strptime(str(value), pattern).date().isoformat()
        except ValueError:
            pass
    raise ValueError("H.4.1 공식 관측일 파싱 실패")


def month_index(value):
    if not re.fullmatch(r"20\d{2}-(0[1-9]|1[0-2])", str(value)):
        raise ValueError("TIC 공식 기준월 파싱 실패")
    return int(value[:4]) * 12 + int(value[5:])


def validate_tic(months, t5, t3):
    if len(months) < 2 or month_index(months[0])-month_index(months[1]) != 1:
        raise ValueError("TIC 전월 비교 불가")
    for name in ["Grand Total"] + TRACKED:
        values = t5.get(name, [])
        row = t3.get(name, {})
        if len(values) < 2 or any(v is None or not math.isfinite(v) for v in values[:2]):
            raise ValueError("TIC 보유액 행 누락: " + name)
        if any(row.get(k) is None for k in ("holding_mn","net_mn","lt_val_mn","lt_net_mn","st_net_mn")):
            raise ValueError("TIC 동일월 거래·평가 행 미게시/누락: " + name)
        if abs(row["holding_mn"]/1000-values[0]) > .051:
            raise ValueError("TIC 두 공식표 보유액 불일치: " + name)
        if abs(row["net_mn"]-row["lt_net_mn"]-row["st_net_mn"]) > 2:
            raise ValueError("TIC 장·단기 순거래 검산 실패: " + name)


def report_id(detail):
    if detail["type"] == "tic":
        return "tic:" + detail["month"]
    return "h41:" + date_key(detail["date"])


def enqueue(state, title, body, detail):
    key = report_id(detail)
    queue = state.setdefault("pending_reports", [])
    if any(p["id"] == key for p in queue):
        return False
    if key in state.get("delivery_history", {}):
        return False
    if detail["type"] == "tic" and state.get("last_tic_month","") >= detail["month"]:
        return False
    detail["event_id"] = key
    queue.append({"id":key, "status":"queued", "title":title, "body":body, "detail":detail})
    return True


def h41_report(row, history):
    day = date_key(row["date"])
    current = float(row["value_bn"])
    weekly = float(row["weekly_bn"])
    target = (datetime.fromisoformat(day)-timedelta(days=28)).date().isoformat()
    anchor = next((v for v in history if date_key(v["date"]) == target), None)
    four = current-float(anchor["value_bn"]) if anchor else None
    if abs(weekly) < 20 and (four is None or abs(four) < 50):
        return None
    direction = "감소" if weekly < 0 else "증가" if weekly > 0 else "보합"
    title = "미 국채 해외 공식계정 보관잔액 급변"
    lines = [
        "핵심 판단",
        "해외 공식·국제계정 시장성 미 국채의 주간 일평균 보관잔액: "
        + fmt_bn(current-weekly) + " → " + fmt_bn(current),
        f"• 관측 주 종료일: {day} / 주간 {fmt_bn(weekly, signed=True)} ({direction})",
        f"• 4주 변화: {fmt_bn(four, signed=True)}",
        f"• 전년 대비: {fmt_bn(float(row['yoy_bn']), signed=True)}",
        "시장 의미",
        "• 보관잔액 감소가 지속되면 민간의 국채 흡수 부담과 기간 프리미엄 상승 압력이 커질 수 있습니다.",
        "• 주간 일평균 보관잔액은 전체 해외 보유액이나 실제 순매매와 다릅니다.",
        "• 다음 월간 TIC, 실질금리와 10·30년 입찰을 함께 확인합니다.",
        f"원문: {H41}",
    ]
    return title, "\n".join(lines), {"type":"h41", **row, "four_week_bn":four,
                                      "history":list(history), "previous_bn":current-weekly}


def scan_h41(state, current):
    history = list(state.get("h41_history", []))
    by_date = {date_key(row["date"]):row for row in history}
    day = date_key(current["date"])
    if by_date and day < max(by_date):
        raise ValueError("H.4.1 원천 관측일 역행")
    if day in by_date:
        return "동일 관측주 — 신규 없음"
    incoming = []
    if by_date:
        last = datetime.fromisoformat(max(by_date)).date()
        final = datetime.fromisoformat(day).date()
        gap = (final-last).days
        if gap % 7 or gap > 56:
            raise ValueError("H.4.1 주간 관측일 연속성 확인 필요")
        for n in range(7,gap,7):
            missing = last+timedelta(days=n)
            found = None
            for release_lag in (1,2,3):
                release = missing+timedelta(days=release_lag)
                try:
                    candidate = parse_h41(fetch("https://www.federalreserve.gov/releases/h41/"+release.strftime("%Y%m%d")+"/"))
                    if candidate and date_key(candidate["date"]) == missing.isoformat():
                        found = candidate
                        break
                except Exception:
                    continue
            if not found:
                raise ValueError("H.4.1 누락 주 공식 보관자료 복원 실패: "+missing.isoformat())
            incoming.append(found)
    incoming.append(current)
    for row in incoming:
        by_date[date_key(row["date"])] = row
        history = [by_date[k] for k in sorted(by_date)][-8:]
        report = h41_report(row,history)
        if report:
            enqueue(state,*report)
    state["h41_history"] = history
    return "신규 관측주 확인; 누락 주 복원 "+str(len(incoming)-1)


def choose_queued(state):
    # Uncertain/blocked attempts remain recorded; another independent event
    # can still be delivered. A 429 is a verified rejection, not a success.
    now = datetime.now(KST).timestamp()
    return next((p for p in state.get("pending_reports",[])
                 if p.get("status") == "queued" and p.get("retry_after",0) <= now),None)


def write_report(item):
    TITLE.write_text(item["title"]+"\n",encoding="utf-8")
    ALERT.write_text(item["body"]+"\n",encoding="utf-8")
    DETAIL.write_text(json.dumps(item["detail"],ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def main() -> int:
    preview = "--preview" in sys.argv
    OUT.mkdir(parents=True,exist_ok=True)
    DATA.mkdir(parents=True,exist_ok=True)
    for p in (ALERT,TITLE,DETAIL,NEXT_STATE):
        p.unlink(missing_ok=True)
    state=load_state()
    status={}
    failures=[]
    latest=None
    try:
        months,t5=parse_table5(fetch(TABLE5))
        if not months or any(month_index(a)-month_index(b)!=1 for a,b in zip(months,months[1:])):
            raise ValueError("TIC 기준월 순서/연속성 오류")
        latest=months[0]
        last=state.get("last_tic_month")
        if last and latest<last:
            raise ValueError("TIC 원천 최신월 역행")
        if last and month_index(latest)-month_index(last)>=len(months):
            raise ValueError("TIC 누락월이 공식 13개월 표 범위를 벗어남")
        t3_text=fetch(TABLE3)
        candidates=([latest] if preview or not last else
                    [m for m in reversed(months[:-1]) if m>last])
        # Validate newest month even when already sent; never treat mismatched
        # publication vintages as a successful no-change check.
        validate_tic(months,t5,parse_table3(t3_text,latest))
        count=0
        for month in candidates:
            idx=months.index(month)
            view=months[idx:]
            holdings={k:v[idx:] for k,v in t5.items()}
            trades=parse_table3(t3_text,month)
            validate_tic(view,holdings,trades)
            title,body,detail=build_tic_alert(view,holdings,trades)
            if preview:
                detail["event_id"]=report_id(detail)
                write_report({"title":title,"body":body,"detail":detail})
            elif enqueue(state,title,body,detail):
                count+=1
        status["tic"]="공식 두 표 검증 완료 · 최신 "+latest+" · "+("미발송 신규/복구 "+str(count)+"건" if count else "신규 없음 또는 이미 대기")
    except Exception as exc:
        failures.append("tic")
        status["tic"]="조회·검증 실패: "+type(exc).__name__+" "+str(exc)[:200]
    try:
        current=parse_h41(fetch(H41))
        if current is None:
            raise ValueError("H.4.1 관측일 또는 보관잔액 행 미확인")
        status["h41"]=scan_h41(state,current)
    except Exception as exc:
        failures.append("h41")
        status["h41"]="조회·검증 실패: "+type(exc).__name__+" "+str(exc)[:200]
    state["last_checked_kst"]=datetime.now(KST).isoformat(timespec="seconds")
    if not preview:
        item=choose_queued(state)
        if item:
            write_report(item)
        NEXT_STATE.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    pending=[{"id":p["id"],"status":p.get("status")} for p in state.get("pending_reports",[])]
    status.update(failures=failures,latest_tic_month=latest,pending=pending,preview=preview)
    (OUT/"treasury_foreign_demand_source_status.json").write_text(json.dumps(status,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    STATUS.write_text("# 미 국채 해외수요 점검\n\n"+"\n".join(f"- {k}: {v}" for k,v in status.items())+"\n",encoding="utf-8")
    print("foreign_demand_source_status="+json.dumps(status,ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
