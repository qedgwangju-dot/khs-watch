#!/usr/bin/env python3
"""Official U.S. Treasury 30-year EOD JPM scenario crossing watch.

Separate from the daily ETF report and the weekly TFF positioning report.
Only *new* official daily par-yield observations can create alerts.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import pathlib
import re
import subprocess
import uuid
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from decimal import Decimal
from zoneinfo import ZoneInfo

import requests
import treasury_etf_flow_watch as treasury

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE = ROOT / "data" / "treasury_30y_jpm_level_state.json"
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)
STATE.parent.mkdir(exist_ok=True)
KST = ZoneInfo("Asia/Seoul")
NY = ZoneInfo("America/New_York")
SOURCE = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
UP = (559, 578, 600)    # 5.59%, 5.78%, 6.00%
DOWN = (525, 515)       # 5.25%, 5.15%
REARM_BP = 5
ROUTE = "khs8879887988798879_bot"
CME_CTD_EXPLANATION = (
    "https://www.cmegroup.com/articles/2023/"
    "navigating-higher-yields-the-role-of-treasury-futures-in-todays-market.html"
)
CME_CTD_ANALYTICS = (
    "https://www.cmegroup.com/tools-information/quikstrike/"
    "quikstrike-treasury-analytics-user-guide.html"
)


def bp_from_percent(value):
    result = Decimal(str(value)) * 100
    if not result.is_finite() or result != result.to_integral_value() or not 0 <= result <= 1500:
        raise RuntimeError("Official Treasury 30Y yield precision/range invalid")
    return int(result)


def pct(bp):
    return f"{Decimal(bp) / 100:.2f}%"


def load_state():
    if not STATE.exists():
        return None
    payload = json.loads(STATE.read_text(encoding="utf-8"))
    if payload.get("version") != 1:
        raise RuntimeError("Unknown 30Y alert state version: manual review required")
    return payload


def save_state(payload):
    temp = STATE.with_suffix(".json.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(STATE)


def days_since_business_date(value, now_ny=None):
    today = now_ny or dt.datetime.now(NY).date()
    day = dt.date.fromisoformat(value)
    if day > today:
        raise RuntimeError("Official 30Y quote has a future observation date")
    count = 0
    while day < today:
        day += dt.timedelta(days=1)
        if day.weekday() < 5:
            count += 1
    return count


def fetch_official_observations():
    year = dt.datetime.now(NY).year
    url = f"{SOURCE}?data=daily_treasury_yield_curve&field_tdr_date_value={year}"
    ns_data = "{http://schemas.microsoft.com/ado/2007/08/dataservices}"
    ns_atom = "{http://www.w3.org/2005/Atom}"
    rows = {}

    def ingest_year(y):
        year_url = f"{SOURCE}?data=daily_treasury_yield_curve&field_tdr_date_value={y}"
        response = requests.get(year_url, headers=treasury.HEADERS, timeout=(8, 35))
        response.raise_for_status()
        root = ET.fromstring(response.content)
        for entry in root.findall(ns_atom + "entry"):
            field_date = entry.find(".//" + ns_data + "NEW_DATE")
            field_y = entry.find(".//" + ns_data + "BC_30YEAR")
            if field_date is None or field_date.text is None:
                continue
            if field_y is None or not field_y.text:
                continue
            d = field_date.text[:10]
            dt.date.fromisoformat(d)
            b = bp_from_percent(field_y.text)
            if d in rows and rows[d] != b:
                raise RuntimeError("Inconsistent Treasury 30Y data for same observation date")
            rows[d] = b

    ingest_year(year)
    if len(rows) < 10:
        ingest_year(year - 1)  # Avoid losing December→January crossings.

    if len(rows) < 2:
        raise RuntimeError("Official 30Y Treasury history too short")
    observations = sorted(rows.items())
    last_date, last_bp = observations[-1]
    if days_since_business_date(last_date) > 3:
        raise RuntimeError(f"Official Treasury 30Y observation is stale: {last_date}")

    # A second independently implemented parser must agree on the official day
    # and the quote. The year-boundary time-zone mismatch is handled above.
    if dt.datetime.now(KST).year == year:
        parsed = treasury.get_treasury_curve()
        if parsed.get("date") != last_date or bp_from_percent(parsed.get("30Y")) != last_bp:
            raise RuntimeError("Official Treasury 30Y independent-parser mismatch")
    return observations, f"{SOURCE}?data=daily_treasury_yield_curve&field_tdr_date_value={last_date[:4]}"


def initial_state(date, current_bp):
    return {
        "version": 1,
        "last_processed_date": date,
        "last_processed_bp": current_bp,
        "armed_up": {str(t): current_bp < t for t in UP},
        "armed_down": {str(t): current_bp > t for t in DOWN},
        "last_sent_event": None,
        "last_message_id": None,
        "last_send_confirmed_at_kst": None,
    }


def evaluate(state, date, current_bp, previous_date, previous_bp):
    """Pure transition. Never converts a level already held into a new crossing."""
    if date < state["last_processed_date"]:
        raise RuntimeError("Treasury observation date regressed; refusing alert")
    if date == state["last_processed_date"]:
        if current_bp != state["last_processed_bp"]:
            raise RuntimeError("Previously processed 30Y quote was revised; manual review required")
        return dict(state), []

    if previous_date != state["last_processed_date"] or previous_bp != state["last_processed_bp"]:
        raise RuntimeError(
            "Official data gap/revision since last accepted observation; "
            "do not manufacture crossing alerts from stale history"
        )

    result = json.loads(json.dumps(state))
    triggers = []
    for t in UP:
        key = str(t)
        if current_bp <= t - REARM_BP:
            result["armed_up"][key] = True
        elif previous_bp < t <= current_bp and result["armed_up"].get(key, False):
            triggers.append(("상향", t))
            result["armed_up"][key] = False
    for t in DOWN:
        key = str(t)
        if current_bp >= t + REARM_BP:
            result["armed_down"][key] = True
        elif previous_bp > t >= current_bp and result["armed_down"].get(key, False):
            triggers.append(("하향", t))
            result["armed_down"][key] = False

    result["last_processed_date"] = date
    result["last_processed_bp"] = current_bp
    return result, triggers


def crossing_message(date, current_bp, previous_date, previous_bp, triggers, url):
    parts = []
    for direction, t in triggers:
        if direction == "상향":
            why = {
                559: "채권 가격 약세·장기 할인율 압력 재확인",
                578: "JPM 장기 약세 목표 구간 진입",
                600: "장기금리 6%대 스트레스 진입",
            }[t]
        else:
            why = {
                525: "숏커버·CTA 매수전환 가능성 점검",
                515: "채권 가격 반전 가능성 강화",
            }[t]
        parts.append(f"• {pct(t)} {direction} 통과 → {why}")

    if all(x[0] == "상향" for x in triggers):
        status = "장기채 약세 위험 강화"
        market = "TLT·장기 국채 가격에는 부담, 고밸류 성장주의 할인율도 경계"
    else:
        status = "장기채 기술적 반등 후보"
        market = "금리 하락은 장기채 가격에 우호적이나 CTA 실제 전환은 미확인"

    text = "\n".join([
        "[미 국채 30년물 기술선 신규 돌파]",
        f"전체 판정: {status}",
        f"공식 종가: {previous_date} {pct(previous_bp)} → {date} {pct(current_bp)}",
        "관측 기준: 장중 실시간 돌파가 아닌 공식 일별 관측치입니다.",
        "새로 확인된 기준선:",
        *parts,
        f"시장 의미: {market}",
        # 6%는 선물 인도채권 환산계수 계산에 쓰는 가정수익률과 연관된
        # 관찰 구간일 뿐, 실제 CTD 자동 교체나 청산 확정을 의미하지 않는다.
        "CTD(최저비용 인도채권) 점검: CME의 국채선물 인도환산계수는 연 6% 수익률 가정을 사용합니다.",
        "현물 30년 금리가 6%에 도달해도 선물 CTD가 자동 교체되는 것은 아닙니다.",
        "검증 상태: 해당 선물종류(ZB/UB)·만기월별 CTD 채권과 DV01(금리 1bp당 손익)은 이 가격 경보만으로 확인 불가.",
        "위험 연결: 실제 CTD·DV01 변경 + 레포 조달 압박 + CFTC 포지션 축소가 함께 확인돼야 강제 청산 가능성을 높게 봅니다.",
        "예시(실제 변화 아님): 1계약 DV01이 25% 증가했다면 같은 위험을 유지하려는 100계약은 80계약으로 줄입니다.",
        "증거 주의: CFTC 순숏 감소만으로 헤지펀드 강제청산 또는 베이시스 트레이드 청산이 확정되지 않습니다.",
        f"CTD 구조(거래소): {CME_CTD_EXPLANATION}",
        f"CTD·DV01 실제 조회 안내: {CME_CTD_ANALYTICS}",
        f"원문: {url}",
    ])
    return text



REAL_SOURCE="https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_real_yield_curve"


def parse_context_xml(raw, fields, dates, real=False):
    ns="{http://schemas.microsoft.com/ado/2007/08/dataservices}"
    atom="{http://www.w3.org/2005/Atom}"
    result={}
    for entry in ET.fromstring(raw).findall(atom+"entry"):
        d=entry.findtext(".//"+ns+"NEW_DATE","")[:10]
        if d not in dates: continue
        values=[entry.findtext(".//"+ns+name) for name in fields]
        if not all(values): continue
        row=[]
        for value in values:
            if real:
                bp=Decimal(value)*100
                if not bp.is_finite() or bp!=bp.to_integral_value() or not -500<=bp<=1500:
                    raise ValueError("Invalid real-yield precision")
                row.append(int(bp))
            else:
                row.append(bp_from_percent(value))
        if d in result and result[d]!=row: raise ValueError("Conflicting curve context")
        result[d]=row
    return result


def collect_context(previous_date,date,previous_bp,current_bp):
    dates=(previous_date,date)
    context={}
    for mode,fields in (("daily_treasury_yield_curve",("BC_2YEAR","BC_10YEAR","BC_30YEAR")),
                        ("daily_treasury_real_yield_curve",("TC_30YEAR",))):
        try:
            data={}
            for year in sorted({d[:4] for d in dates}):
                response=requests.get(f"{SOURCE}?data={mode}&field_tdr_date_value={year}",
                                      headers=treasury.HEADERS,timeout=(5,15))
                response.raise_for_status()
                data.update(parse_context_xml(response.content,fields,dates,real=mode.endswith("real_yield_curve")))
            if not all(d in data for d in dates):
                print("treasury_30y_context_date_unavailable="+mode); continue
            if mode=="daily_treasury_yield_curve":
                rows=[data[d] for d in dates]
                if (rows[0][2],rows[1][2])!=(previous_bp,current_bp):
                    raise ValueError("Nominal context mismatch")
                context["nominal"]=rows
            else:
                pair=[data[d][0] for d in dates]
                if not all(-200<=n-r<=1000 for n,r in zip((previous_bp,current_bp),pair)):
                    raise ValueError("Inflation compensation outside check")
                context["real30"]=pair
        except Exception as exc:
            print("treasury_30y_context_withheld="+mode+":"+type(exc).__name__)
    return context


def photo_caption(date,current_bp,previous_date,previous_bp,triggers,url,context):
    from treasury_30y_jpm_chart import diagnosis
    delta=current_bp-previous_bp
    heading="장기채 약세 위험 강화" if triggers and delta>0 else "장기채 기술적 반등 후보" if triggers else "검증 미발송"
    lines=[f"<b>미 국채 30년물 | {date} | {heading}</b>",
           f"{pct(previous_bp)} → {pct(current_bp)} ({delta:+d}bp; 1bp=0.01%p)",
           "공식 일별 관측값(장중 돌파 아님).",
           "기준선: "+(" / ".join(pct(t)+" "+d for d,t in triggers) if triggers else "신규 돌파 없음")]
    if context and "nominal" in context:
        a,b=context["nominal"]
        lines.append(" / ".join(f"{n}년 {b[i]-a[i]:+d}bp" for i,n in enumerate((2,10,30))))
        lines.append(f"10년−2년 {a[1]-a[0]:+d}→{b[1]-b[0]:+d}bp / 30년−2년 {a[2]-a[0]:+d}→{b[2]-b[0]:+d}bp (장기−단기)")
    else:
        lines.append("만기별 비교: 동일 날짜 자료 미확인.")
    lines.append(diagnosis(context))
    if context and "real30" in context:
        old,new=context["real30"]; dr=new-old; db=delta-dr
        lines.append(f"30년 명목 {delta:+d}bp = 실질 {dr:+d}bp + 물가 보상 {db:+d}bp.")
        lines.append("물가 보상은 명목−실질(물가 위험·유동성 포함). 재정·공급 원인 확정 아님.")
    else:
        lines.append("실질·물가 보상: 동일 날짜 자료 미확인.")
    lines.append("시장: "+("TLT·장기채 가격 및 성장주 할인율 부담. 장기 조달비용 경계." if delta>0 else "장기채 부담 완화 가능. 숏커버·CTA 실제 전환 미확인."))
    lines.extend([
        "CTD(최저비용 인도채권): 6%는 CME 환산계수 가정; 자동 교체 기준 아님.",
        "다음 확인: ZB/UB 계약월별 CTD·DV01(금리 1bp당 손익) 실측, 레포 조달 압박, CFTC 포지션. 현재 실제 교체·강제청산 미확인.",
        "예시(가정): DV01 +25%면 같은 위험의 100계약→80계약. 순숏 감소만으로 청산 확정 불가.",
        f'<a href="{html.escape(url,quote=True)}">명목금리</a> · <a href="{REAL_SOURCE}">실질금리</a> · <a href="{CME_CTD_EXPLANATION}">CTD 구조</a> · <a href="{CME_CTD_ANALYTICS}">계약별 조회</a>'
    ])
    caption="\n".join(lines)
    if len(html.unescape(re.sub(r"<[^>]*>","",caption)))>1000:
        raise ValueError("Photo caption too long")
    return caption


def prepare_photo(observations,triggers,url):
    from treasury_30y_jpm_chart import render_png
    (previous_date,previous_bp),(date,current_bp)=observations[-2:]
    context=collect_context(previous_date,date,previous_bp,current_bp)
    png=render_png(observations,triggers,context)
    caption=photo_caption(date,current_bp,previous_date,previous_bp,triggers,url,context)
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/"treasury_30y_jpm_crossing.png").write_bytes(png)
    (OUT/"treasury_30y_jpm_photo_caption.html").write_text(caption+"\n",encoding="utf-8")
    (OUT/"treasury_30y_jpm_chart_data.json").write_text(json.dumps({
        "history":observations[-22:],"events":triggers,"context":context,
        "png_sha256":hashlib.sha256(png).hexdigest()
    },ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("treasury_30y_png_generated=true",flush=True)
    return png,caption


def persist_delivery_intent(state, event):
    """Commit an unresolved intent BEFORE the external send. Never force-push."""
    pending = json.loads(json.dumps(state))
    pending["pending_delivery"] = event
    save_state(pending)

    def git(*args, check=True):
        return subprocess.run(
            ["git", *args], cwd=ROOT, check=check,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ).returncode

    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    git("add", str(STATE.relative_to(ROOT)))
    git("commit", "-m", "Record Treasury 30Y pending delivery intent")
    for attempt in range(4):
        if git("pull", "--rebase", "origin", "main", check=False) == 0:
            if git("push", "origin", "HEAD:main", check=False) == 0:
                print("treasury_30y_delivery_intent_persisted=true", flush=True)
                return
        git("rebase", "--abort", check=False)
        time.sleep(attempt + 1)
    raise RuntimeError("Pending delivery intent could not be persisted; Telegram not attempted")


def telegram_json(request, timeout, failure):
    """Do not leak bot credentials through URL-containing exception strings."""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as f:
            result = json.loads(f.read().decode("utf-8"))
    except Exception:
        raise RuntimeError(failure) from None
    if not isinstance(result, dict):
        raise RuntimeError(failure)
    return result


def send_telegram(text, before_send=None, *, photo=None):
    if not isinstance(photo,bytes) or not photo.startswith(b'\x89PNG\r\n\x1a\n') or len(photo)>9500000:
        raise RuntimeError('Valid PNG required before Telegram attempt')
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not token or not chat:
        raise RuntimeError("Telegram route secrets missing")
    account = telegram_json(
        f"https://api.telegram.org/bot{token}/getMe", 25,
        "Telegram bot authentication unavailable; no send attempted",
    )
    username = str((account.get("result") or {}).get("username") or "")
    if not account.get("ok") or username.lower() != ROUTE.lower():
        raise RuntimeError("Telegram bot identity mismatch; refusing wrong route")
    chat_query = urllib.parse.urlencode({"chat_id": chat})
    target = telegram_json(
        f"https://api.telegram.org/bot{token}/getChat?{chat_query}", 25,
        "Telegram target lookup unavailable; no send attempted",
    )
    resolved = target.get("result") or {}
    resolved_id = resolved.get("id")
    identity_matches = (
        str(resolved.get("username") or "").casefold() == chat[1:].casefold()
        if chat.startswith("@") else str(resolved_id) == chat
    )
    if not target.get("ok") or type(resolved_id) is not int or not identity_matches:
        raise RuntimeError("Telegram target chat verification failed")

    boundary="treasury30y_"+uuid.uuid4().hex
    parts=[]
    for name,value in (("chat_id",str(resolved_id)),("caption",text),("parse_mode","HTML")):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="treasury30y.png"\r\nContent-Type: image/png\r\n\r\n'.encode()+photo+b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req=urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto",data=b"".join(parts),
                               headers={"Content-Type":"multipart/form-data; boundary="+boundary},method="POST")
    if before_send is not None:
        before_send()
    response = telegram_json(req, 30, "Telegram send outcome unknown; review pending intent before retry")
    result = response.get("result") or {}
    message_id = result.get("message_id")
    if (response.get("ok") is not True or type(message_id) is not int or message_id <= 0
            or (result.get("chat") or {}).get("id") != resolved_id
            or not isinstance(result.get("photo"),list) or not result["photo"]
            or not all(isinstance(x,dict) and x.get("file_id") for x in result["photo"])):
        raise RuntimeError("Telegram delivery or destination unconfirmed; review pending intent before retry")
    print("treasury_30y_response_chat_verified=true photo_verified=true", flush=True)
    return message_id


def main():
    observations, url = fetch_official_observations()
    latest_date, latest_bp = observations[-1]
    prior_date, prior_bp = observations[-2]

    validate_only = os.getenv("TREASURY_30Y_VALIDATE_ONLY") == "1"
    state = load_state()
    if state is not None and state.get("pending_delivery"):
        raise RuntimeError("Unresolved Telegram delivery intent; reconcile prior send log before retry")
    if state is None:
        state = initial_state(latest_date, latest_bp)
        if not validate_only:
            save_state(state)
        if validate_only:
            prepare_photo(observations,[],url)
        print(f"treasury_30y_bootstrap=true date={latest_date} yield={pct(latest_bp)} telegram_sent=false")
        return

    # Replay any missed official dates to repair state automatically after a
    # GitHub scheduling outage. Older events are retained for delivery-log
    # reconciliation; do not present an old crossing as a fresh market alert.
    history = dict(observations)
    saved_date = state["last_processed_date"]
    if saved_date not in history:
        raise RuntimeError("Accepted Treasury baseline is outside official history; manual review required")
    if history[saved_date] != state["last_processed_bp"]:
        raise RuntimeError("Official Treasury baseline revised; refusing an unverified crossing")
    updated = dict(state)
    events = []
    missed_events = 0
    recovery_review = list(state.get("recovery_review", []))
    prev_date, prev_bp = saved_date, history[saved_date]
    for day, new_bp in observations:
        if day <= saved_date:
            continue
        updated, candidates = evaluate(updated, day, new_bp, prev_date, prev_bp)
        if day == latest_date:
            events = candidates
        elif candidates:
            missed_events += len(candidates)
            recovery_review.append({
                "date": day, "bp": new_bp, "previous_date": prev_date,
                "previous_bp": prev_bp, "direction_and_levels": [list(c) for c in candidates],
                "status": "delivery_history_review_required",
            })
        prev_date, prev_bp = day, new_bp
    if missed_events:
        updated["recovery_review"] = recovery_review
        print(f"treasury_30y_recovery_review_required={missed_events}")
    if not events:
        if validate_only:
            # Re-render the last acknowledged crossing without sending or changing state.
            # If it is not today's accepted observation, preview only the current curve.
            previous=state.get("last_sent_event") or {}
            preview_events=previous.get("direction_and_levels",[]) if previous.get("date")==latest_date and state.get("last_message_id") else []
            prepare_photo(observations,preview_events,url)
            print("treasury_30y_preview_only=true telegram_sent=false state_write=false")
        if updated != state and not validate_only:
            save_state(updated)
        print(f"treasury_30y_no_new_crossing=true date={latest_date} yield={pct(latest_bp)}")
        return

    report = crossing_message(latest_date, latest_bp, prior_date, prior_bp, events, url)
    OUT.joinpath("treasury_30y_jpm_crossing_preview.txt").write_text(
        report + "\n", encoding="utf-8"
    )
    png,caption=prepare_photo(observations,events,url)
    if validate_only:
        print("treasury_30y_validation_only=true telegram_sent=false\n" + report)
        return

    event = {
        "date": latest_date,
        "direction_and_levels": [[a, t] for a, t in events],
        "fingerprint": hashlib.sha256(report.encode("utf-8")).hexdigest(),
        "png_sha256": hashlib.sha256(png).hexdigest(),
        "delivery_format": "photo",
    }
    if os.getenv("TREASURY_30Y_DURABLE_SEND") == "1":
        # The old accepted baseline stays unchanged until delivery is confirmed.
        mid = send_telegram(caption, before_send=lambda: persist_delivery_intent(state, event), photo=png)
    else:
        mid = send_telegram(caption, photo=png)
    updated.pop("pending_delivery", None)
    updated["last_sent_event"] = event
    updated["last_message_id"] = mid
    updated["last_delivery_format"] = "photo"
    updated["last_photo_verified"] = True
    updated["last_send_confirmed_at_kst"] = dt.datetime.now(KST).isoformat()
    save_state(updated)
    print(f"telegram_delivery_confirmed=true bot=@{ROUTE} message_id={mid} official_date={latest_date}")


if __name__ == "__main__":
    main()
