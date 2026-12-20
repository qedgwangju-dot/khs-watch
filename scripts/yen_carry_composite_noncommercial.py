#!/usr/bin/env python3
"""Composite-only CFTC Legacy yen futures sign-crossing alert.

A non-commercial net position is long minus short. Alert ONLY when the
official consecutive observation crosses from >=0 to <0. No proximity,
zero-touch, or negative-continuation alert. This wrapper leaves the existing
TFF leveraged-fund signal, risk scores and delivery journal unchanged.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from khs_source_fetch import fetch_text

SOURCE = "https://www.cftc.gov/dea/futures/deacmesf.htm"
HISTORY_SOURCE = "https://publicreporting.cftc.gov/api/v3/views/6dca-aqww/query.json"
HISTORY_FALLBACK = "https://publicreporting.cftc.gov/resource/6dca-aqww.json"
ACTIVATION_DATE = "2026-12-16"
ACTIVATION_NET = 4824
OUT = Path("out")
CONTEXT = OUT / "yen_carry_noncommercial_context.json"
BODY = OUT / "yen_carry_composite_alert.md"
PAYLOAD = OUT / "yen_carry_composite_alert.json"
PNG = OUT / "yen_carry_composite_report.png"
MODEL = OUT / "yen_carry_composite_chart_data.json"
KST = ZoneInfo("Asia/Seoul")
USER_AGENT = "KHSYenCompositeLegacy/1.0"


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def parse_date(value):
    return dt.datetime.strptime(value, "%m/%d/%y").date().isoformat()


def row_values(line):
    values = line.split()
    if len(values) != 9 or any(not re.fullmatch(r"[+-]?\d[\d,]*", s) for s in values):
        raise ValueError("legacy futures row does not contain nine integers")
    return [int(s.replace(",", "")) for s in values]


def parse_report(raw):
    plain = html.unescape(re.sub(r"<[^>]+>", "", raw)).replace("\r", "")
    header = re.search(r"(?im)^\s*JAPANESE YEN\s*-\s*CHICAGO MERCANTILE EXCHANGE\s+Code\s*-\s*097741\s*$", plain)
    if not header:
        raise ValueError("CME Japanese Yen Legacy market 097741 missing")
    section = plain[header.end():]
    section = re.split(r"(?im)^\s*[A-Z][^\n]*Code\s*-\s*\d{6}\s*$", section, maxsplit=1)[0]
    date = re.search(r"FUTURES ONLY POSITIONS AS OF\s+(\d{1,2}/\d{1,2}/\d{2})", section, re.I)
    oi = re.search(r"OPEN INTEREST:\s*([\d,]+)", section, re.I)
    current = re.search(r"(?im)^\s*COMMITMENTS\s*\n\s*([^\n]+)", section)
    change = re.search(r"(?im)^\s*CHANGES FROM\s+(\d{1,2}/\d{1,2}/\d{2})[^\n]*\n\s*([^\n]+)", section)
    if not all((date, oi, current, change)) or "NON-COMMERCIAL" not in section:
        raise ValueError("legacy futures-only observation or changes row missing")
    values, changes = row_values(current[1]), row_values(change[2])
    long, short = values[:2]
    previous_long, previous_short = long - changes[0], short - changes[1]
    open_interest = int(oi[1].replace(",", ""))
    cur, prev = parse_date(date[1]), parse_date(change[1])
    if not prev < cur or min(long, short, previous_long, previous_short) < 0 or max(long, short) > open_interest or open_interest <= 0:
        raise ValueError("invalid legacy date/positions")
    if any(v < 0 for v in values) or values[5] + values[7] != open_interest or values[6] + values[8] != open_interest:
        raise ValueError("legacy open-interest totals inconsistent")
    return {"date": cur, "net": long-short, "long": long, "short": short,
            "open_interest": open_interest, "previous_date": prev, "previous_net": previous_long-previous_short,
            "previous_long": previous_long, "previous_short": previous_short}


def fetch_report():
    raw, error = fetch_text(SOURCE, USER_AGENT, timeout=15, attempts=2,
                            response_validator=lambda s: _parse_error(s))
    if raw is None or error:
        raise RuntimeError(error or "empty CFTC Legacy report")
    return parse_report(raw)


def _parse_error(raw):
    try:
        parse_report(raw)
        return None
    except (ValueError, TypeError) as exc:
        return str(exc)


def parse_history(raw, start, end):
    rows = json.loads(raw)
    if not isinstance(rows, list):
        raise ValueError("history response is not a list")
    data = {}
    for row in rows:
        if str(row.get("cftc_contract_market_code")) != "097741":
            raise ValueError("incorrect history market")
        date = str(row["report_date_as_yyyy_mm_dd"])[:10]
        dt.date.fromisoformat(date)
        long, short = int(row["noncomm_positions_long_all"]), int(row["noncomm_positions_short_all"])
        if not start <= date <= end or min(long, short) < 0:
            raise ValueError("invalid historical observation")
        net = long - short
        if date in data and data[date] != net:
            raise ValueError("conflicting historical observation")
        data[date] = net
    return sorted(data.items())


def fetch_history(start, end):
    # Called only when more than one official observation was missed.
    # Both routes are the same CFTC Legacy Futures Only filtered dataset.
    fields = "cftc_contract_market_code,report_date_as_yyyy_mm_dd,noncomm_positions_long_all,noncomm_positions_short_all"
    where = f"cftc_contract_market_code='097741' AND report_date_as_yyyy_mm_dd >= '{start}T00:00:00' AND report_date_as_yyyy_mm_dd <= '{end}T23:59:59'"
    query = f"SELECT {fields} WHERE {where} ORDER BY report_date_as_yyyy_mm_dd ASC LIMIT 1000"
    urls = [HISTORY_SOURCE+"?"+urlencode({"query":query}),
            HISTORY_FALLBACK+"?"+urlencode({"$select":fields,"$where":where,"$order":"report_date_as_yyyy_mm_dd ASC","$limit":1000})]
    errors = []
    for url in urls:
        raw, err = fetch_text(url, USER_AGENT, timeout=12, attempts=1, accept="application/json")
        try:
            if raw is None or err:
                raise ValueError(err or "empty history")
            rows = parse_history(raw, start, end)
            if not rows:
                raise ValueError("no historical rows")
            return rows
        except (ValueError, KeyError, TypeError) as exc:
            errors.append(str(exc))
    raise RuntimeError("CFTC Legacy history unavailable: " + " | ".join(errors))


def crossing_events(report, previous=None, history=None):
    """Return candidate events/state/status, without any delivery side effect.

    The activation baseline is the directly verified positive Dec 16 report.
    Pending event dates become durable only through existing confirmed delivery.
    A failed gap recovery never advances the continuous-history cursor; a
    directly verified latest crossing can nevertheless be delivered once.
    """
    previous = previous or {}
    cursor_date = previous.get("cursor_date", ACTIVATION_DATE)
    cursor_net = previous.get("cursor_net", ACTIVATION_NET)
    if not isinstance(cursor_net, int) or not isinstance(cursor_date, str):
        raise ValueError("invalid saved Legacy baseline")
    date, net, pd, pn = report["date"], report["net"], report["previous_date"], report["previous_net"]
    if date < cursor_date:
        raise ValueError("stale official CFTC Legacy report")
    if date == cursor_date and net != cursor_net:
        raise ValueError("same-date Legacy value conflicts with verified baseline")
    delivered = set(previous.get("event_dates") or [])
    chain = [(pd,pn),(date,net)]
    gap = pd > cursor_date
    if pd == cursor_date and pn != cursor_net:
        raise ValueError("CFTC previous observation conflicts with saved baseline")
    if gap and history is not None:
        rows = dict(history)
        if rows.get(cursor_date) != cursor_net or rows.get(pd) != pn or rows.get(date) != net:
            raise ValueError("history does not reconcile with saved and latest official report")
        ordered = sorted((d,n) for d,n in rows.items() if cursor_date <= d <= date)
        if any((dt.date.fromisoformat(b[0])-dt.date.fromisoformat(a[0])).days > 10 for a,b in zip(ordered,ordered[1:])):
            raise ValueError("unresolved large historical gap")
        if len(ordered) >= 2 and ordered[-2] != (pd,pn):
            raise ValueError("latest historical preceding observation mismatch")
        chain, gap = ordered, False
    events = []
    for (old_date, old_net),(new_date, new_net) in zip(chain,chain[1:]):
        if new_date > max(cursor_date, ACTIVATION_DATE) and old_net >= 0 and new_net < 0 and new_date not in delivered:
            events.append({"previous_date":old_date,"previous_net":old_net,"date":new_date,"net":new_net,"change":new_net-old_net})
            delivered.add(new_date)
    state = {"cursor_date":cursor_date if gap else date,"cursor_net":cursor_net if gap else net,
             "latest_date":date,"latest_net":net,"event_dates":sorted(delivered)}
    status = "history_gap_unverified" if gap else ("new_negative_crossing" if events else ("unchanged" if date == cursor_date else "no_negative_crossing"))
    return events,state,status


def run_monitor():
    # Reuse the existing composite runner and its normal delivery/commit gates.
    import yen_carry_composite_runner as runner
    base = runner.base
    original_should = base.should_alert
    original_build = base.build_message
    context = {}
    def should_alert(previous,pending,verdict):
        alert,reasons = original_should(previous,pending,verdict)
        saved = previous.get("noncommercial_yen") or {}
        if saved:
            pending["noncommercial_yen"] = saved
        try:
            report = fetch_report()
            if report["date"] > dt.datetime.now(KST).date().isoformat():
                raise ValueError("future CFTC observation date")
            # Legacy report should not trail the same-day TFF release when TFF was verified.
            tff_date = (pending.get("source_dates") or {}).get("cftc")
            if tff_date and re.fullmatch(r"\d{4}-\d{2}-\d{2}",str(tff_date)) and report["date"] < str(tff_date):
                raise ValueError("Legacy observation older than verified TFF observation")
            history = None
            history_error = None
            cursor = saved.get("cursor_date",ACTIVATION_DATE)
            if report["previous_date"] > cursor:
                try:
                    history = fetch_history(cursor,report["date"])
                except Exception as exc:
                    history_error = str(exc)
            try:
                events,state,status = crossing_events(report,saved,history)
            except ValueError as exc:
                if history is None:
                    raise
                history_error = str(exc)
                events,state,status = crossing_events(report,saved,None)
            pending["noncommercial_yen"] = state
            context.update(status=status,report=report,events=events,history_error=history_error)
            if events:
                reasons=list(reasons)
                reasons.extend(f"CFTC 비상업 엔화 순포지션 음수 전환 ({e['date']}): {e['previous_net']:+,} → {e['net']:+,}계약" for e in events)
                alert=True
        except Exception as exc:
            context.update(status="source_unavailable",events=[],error=str(exc))
        write(CONTEXT,context)
        base.write_json(base.PENDING_PATH,pending)
        print(json.dumps({"lane":"cftc_noncommercial_yen","status":context["status"],"report":context.get("report"),"events":context.get("events"),"error":context.get("error")},ensure_ascii=False))
        return alert,reasons
    def build_message(*args,**kwargs):
        title,body,payload=original_build(*args,**kwargs)
        if context.get("events"):
            payload["noncommercial_yen_events"]=context["events"]
        return title,body,payload
    base.should_alert=should_alert
    base.build_message=build_message
    try:
        return runner.main()
    finally:
        base.should_alert=original_should
        base.build_message=original_build


def event_line(e, rate):
    s = f"• {e['previous_date']} {e['previous_net']:+,}계약 → {e['date']} {e['net']:+,}계약 (증감 {e['change']:+,}계약)"
    if rate is not None and rate > 0:
        won = abs(e["net"]) * 12_500_000 * rate
        s += f"\n• 현재 순숏 명목액 {abs(e['net'])*12_500_000/1e8:,.2f}억엔 (약 {won/1e8:,.2f}억원; 실제 차입액 아님)"
    return s


def append_body():
    if not CONTEXT.exists() or not BODY.exists():
        return
    c=read(CONTEXT)
    events=c.get("events") or []
    if not events:
        return
    payload=read(PAYLOAD)
    payload["noncommercial_yen_events"]=events
    quote=payload.get("krw_conversion") or {}
    try:
        rate=float(quote["krw_per_yen"])
    except (ValueError,TypeError,KeyError):
        rate=None
    if not rate or rate <= 0:
        try:
            from krw_fx import latest_jpy_krw
            q=latest_jpy_krw()
            rate=q.krw_per_yen
            payload["krw_conversion"]={"date":q.date,"usdkrw":q.usdkrw,"usdjpy":q.usdjpy,"krw_per_yen":rate,
                                       "method":"FRED H.10 same-date DEXKOUS / DEXJPUS"}
        except Exception:
            rate=None
    block=["CFTC 비상업 투자자 엔화 순포지션 · 음수 전환",*(event_line(e,rate) for e in events),
           "• 0선 아래 진입 = 비상업 투자자 순매도 전환. 엔캐리 재구축 가능성의 선행 신호이나 실제 자금 이동·급격한 청산을 확정하지 않음.",
           "• 레버리지 펀드(TFF) 순포지션과 별개인 Legacy 선물 전용 통계."]
    if rate is not None:
        block.append(f"• 환산 1엔={rate:.4f}원 ({payload['krw_conversion']['date']})")
    else:
        block.append("• 원화 환산 확인 불가")
    if c.get("status")=="history_gap_unverified":
        block.append("• 일부 중간 관측 복원 미확인; 최신 공식 연속 관측으로만 이번 전환 확인.")
    block.append("• 공식 원문: "+SOURCE)
    original=BODY.read_text(encoding="utf-8").strip()
    marker=block[0]
    if marker not in original:
        BODY.write_text("\n".join(block)+"\n\n"+original+"\n",encoding="utf-8")
    write(PAYLOAD,payload)


def augment_png():
    if not CONTEXT.exists():
        return
    events=read(CONTEXT).get("events") or []
    if not events:
        return
    # Prepend a real signed zero-line chart, preserving all existing panels.
    # If any chart step fails, remove the PNG so the existing delivery gate
    # cannot send a report that omits this newly triggered event.
    tmp=PNG.with_name("yen_carry_noncommercial_panel.png")
    merged=PNG.with_name("yen_carry_noncommercial_merged.png")
    try:
        import io
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.font_manager as fm
        from PIL import Image
        import subprocess
        original=Image.open(PNG).convert("RGB")
        width=original.width
        fonts=[p for p in fm.findSystemFonts() if "NotoSansCJK" in p or "NotoSansKR" in p]
        if not fonts:
            raise RuntimeError("Korean chart font missing")
        # Matplotlib can use the TTC file; this is the same installed CJK family.
        fm.fontManager.addfont(fonts[0])
        plt.rcParams["font.family"]=fm.FontProperties(fname=fonts[0]).get_name()
        plt.rcParams["axes.unicode_minus"]=False
        fig, axes=plt.subplots(len(events),1,figsize=(width/145,2.75*len(events)+1.0),dpi=145,squeeze=False)
        fig.patch.set_facecolor("#f4f7fb")
        fig.suptitle("CFTC 비상업 엔화 순포지션 · 0선 하향 돌파",x=.06,ha="left",fontsize=19,fontweight="bold",color="#172b4d")
        for ax,e in zip(axes[:,0],events):
            vals=[e["previous_net"],e["net"]]
            bars=ax.bar([0,1],vals,color=["#2878a7","#c75437"],width=.42)
            ax.axhline(0,color="#333333",lw=1.2)
            ax.set_xticks([0,1],[e["previous_date"],e["date"]])
            ax.set_ylabel("계약")
            lim=max(abs(v) for v in vals) or 1
            ax.set_ylim(min(0,min(vals))-.28*lim,max(0,max(vals))+.32*lim)
            for b,v in zip(bars,vals):
                ax.annotate(f"{v:+,}",(b.get_x()+b.get_width()/2,v),ha="center",va="bottom" if v>=0 else "top",fontweight="bold",fontsize=13)
            ax.set_title(f"증감 {e['change']:+,}계약 | 순매수·중립 → 순매도",loc="left",fontsize=12)
            ax.grid(axis="y",alpha=.18)
        quote=(read(PAYLOAD).get("krw_conversion") or {})
        latest=events[-1]
        try:
            rate=float(quote["krw_per_yen"])
            notional=f"명목액 {abs(latest['net'])*12_500_000/1e8:,.2f}억엔 (약 {abs(latest['net'])*12_500_000*rate/1e8:,.2f}억원) | 환산 {quote['date']}"
        except (ValueError,TypeError,KeyError):
            notional="원화 환산 확인 불가"
        fig.text(.06,.018,"CFTC Legacy 선물 전용 · "+notional+" · 실제 엔화 차입액 아님",fontsize=9,color="#46556a")
        fig.tight_layout(rect=(.04,.055,.96,.88))
        fig.savefig(tmp,dpi=145,facecolor=fig.get_facecolor())
        plt.close(fig)
        panel=Image.open(tmp).convert("RGB")
        if panel.width!=width:
            raise RuntimeError("Legacy panel width mismatch")
        result=Image.new("RGB",(width,panel.height+original.height),"white")
        result.paste(panel,(0,0))
        result.paste(original,(0,panel.height))
        result.save(merged,format="PNG")
        data=read(MODEL)
        data["noncommercial_yen_events"]=events
        write(MODEL,data)
        merged.replace(PNG)
    except Exception:
        PNG.unlink(missing_ok=True)
        raise
    finally:
        tmp.unlink(missing_ok=True)
        merged.unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--append-body",action="store_true")
    parser.add_argument("--augment-png",action="store_true")
    args=parser.parse_args()
    if args.append_body:
        append_body()
    elif args.augment_png:
        augment_png()
    else:
        return run_monitor()
    return 0


if __name__=="__main__":
    raise SystemExit(main())
