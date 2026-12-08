#!/usr/bin/env python3
"""History-based position changes on the existing 13F Telegram route.

All eligible reported securities are inspected, not a name/sector whitelist.
History is public quarter-end evidence, never a claim about executed trades.
No replays of legacy portfolio digests; only new historical facts are sent.
"""
import calendar
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict
from decimal import Decimal
import xml.etree.ElementTree as ET
import thirteenf_sector_watch as w
import thirteenf_sector_rank as rank

LOOKBACK = 12
STATE_KEY = "13f_history_v1"
PENDING = "pending_13f_history"
RECOVER_LABEL = "Duquesne Family Office"
RECOVER_PERIOD = "2026-09-30"
MAX_PAGES_PER_RUN = 3
MAX_MANAGERS_PER_RUN = 2


def periods(period, count=LOOKBACK+1):
    day=dt.date.fromisoformat(period)
    if day.month not in (3,6,9,12) or day.day!=calendar.monthrange(day.year,day.month)[1]:
        raise ValueError("Not a quarter-end report")
    n=day.year*4+(day.month-1)//3
    result=[]
    for offset in range(count):
        year,quarter=divmod(n-offset,4)
        month=(quarter+1)*3
        result.append(dt.date(year,month,calendar.monthrange(year,month)[1]).isoformat())
    return result


def norm(s):
    return re.sub(r"[^A-Z0-9]+","",str(s or "").upper())


def read_cover(row):
    # Existing SEC path, exact accession. Verify the report and complete table.
    time.sleep(.13)
    raw=w.http_text(w.filing_dir(row["cik"],row["accession"])+"/primary_doc.xml")
    root=ET.fromstring(raw)
    cover=[x for x in root.iter() if w.local_name(x.tag)=="coverPage"]
    summary=[x for x in root.iter() if w.local_name(x.tag)=="summaryPage"]
    if len(cover)!=1 or len(summary)!=1:
        raise ValueError("SEC cover or summary unavailable")
    reported=w.child_text(cover[0],["reportCalendarOrQuarter"])
    try:
        date=dt.datetime.strptime(reported,"%m-%d-%Y").date().isoformat()
    except ValueError:
        date=dt.date.fromisoformat(reported).isoformat()
    if date!=row["report_date"]:
        raise ValueError("SEC cover period differs from submission index")
    count=int(w.child_text(summary[0],["tableEntryTotal"]))
    if count<=0:
        raise ValueError("SEC table count unavailable")
    kind="FULL"
    if row["form"]=="13F-HR/A":
        kind=w.child_text(cover[0],["amendmentInfo","amendmentType"]).upper()
        if kind not in ("RESTATEMENT","NEW HOLDINGS","NEW HOLDINGS ENTRIES"):
            raise ValueError("Unknown SEC amendment type")
    report_type=w.child_text(cover[0],["reportType"]).upper()
    if report_type and report_type not in ("13F HOLDINGS REPORT","13F COMBINATION REPORT"):
        raise ValueError("Not a holdings report")
    return kind,count


def read_table(row,expected):
    time.sleep(.13)
    url,raw=w.info_xml_url(row["cik"],row["accession"])
    root=ET.fromstring(raw)
    items=[]
    for node in root.iter():
        if w.local_name(node.tag).lower()!="infotable":
            continue
        issuer=w.child_text(node,["nameOfIssuer"])
        cusip=w.child_text(node,["cusip"]).upper()
        title=w.child_text(node,["titleOfClass"])
        option=w.child_text(node,["putCall"]).upper()
        typ=w.child_text(node,["shrsOrPrnAmt","sshPrnamtType"]).upper()
        qty=Decimal(w.child_text(node,["shrsOrPrnAmt","sshPrnamt"]).replace(",",""))
        val=Decimal(w.child_text(node,["value"]).replace(",",""))
        if (not re.fullmatch(r"[A-Z0-9*@#]{9}",cusip) or not issuer or not title
            or option not in ("","PUT","CALL") or typ not in ("SH","PRN")
            or not qty.is_finite() or qty<=0 or not val.is_finite() or val<0):
            raise ValueError("Invalid SEC holdings row")
        items.append({"issuer":issuer,"cusip":cusip,"title":title,"putcall":option,
                      "type":typ,"shares":qty,"value":val})
    if len(items)!=expected:
        raise ValueError(f"SEC row count mismatch {len(items)}/{expected}")
    return items,url


def index_snapshot(period,items,docs,url):
    grouped=defaultdict(list)
    names=set()
    for item in items:
        if item["putcall"]:
            continue
        names.add(norm(item["issuer"]))
        grouped[item["cusip"]].append(item)
    positions={}
    for cusip,rows in grouped.items():
        ids={(norm(r["issuer"]),norm(r["title"]),r["type"]) for r in rows}
        if len(ids)!=1 or rows[0]["type"]!="SH":
            positions[cusip]=None # ambiguous class/amount unit is not zero
            continue
        item=dict(rows[0])
        item["shares"]=sum(r["shares"] for r in rows)
        item["value"]=sum(r["value"] for r in rows)
        if item["shares"]!=item["shares"].to_integral_value():
            positions[cusip]=None
        else:
            positions[cusip]=item
    return {"period":period,"positions":positions,"names":names,"docs":docs,"url":url}


def quarter_snapshot(rows,cik,period):
    candidates=sorted((r for r in rows if r["cik"]==cik and r["report_date"]==period),
                      key=w.filing_order,reverse=True)
    if not candidates:
        return None
    selected=[]
    base=False
    for row in candidates:
        kind,count=read_cover(row)
        selected.append((row,kind,count))
        if kind in ("FULL","RESTATEMENT"):
            base=True
            break
    if not base:
        return None
    items=[]
    docs=[]
    url=None
    for row,kind,count in reversed(selected):
        data,source=read_table(row,count)
        items.extend(data)
        docs.append(dict(row))
        if url is None:
            url=source
    return index_snapshot(period,items,docs,url)


def collect_history(rows,filing):
    # Same legal filer only. No merger of different CIKs, or fill of gaps.
    return [quarter_snapshot(rows,filing["cik"],period) for period in periods(filing["report_date"])]


def holding(snapshot,item):
    if snapshot is None:
        return None
    code=item["cusip"]
    if code in snapshot["positions"]:
        record=snapshot["positions"][code]
        if not record or norm(record["issuer"])!=norm(item["issuer"]):
            return None
        return int(record["shares"])
    # A different security identifier of the same issuer can mean a
    # corporate action/share-class switch rather than a genuine exit.
    if norm(item["issuer"]) in snapshot["names"]:
        return None
    return 0 # absent from a verified public information table, not actual zero ownership


def movement(new,old):
    if new is None or old is None or min(new,old)<=0:
        return 0
    if abs(new-old)<=max(1,abs(old)*1e-6):
        return 0
    return 1 if new>old else -1


def detect(series):
    if not series or not series[0] or len(series)<2 or not series[1]:
        return []
    result=[]
    current=series[0]
    for cusip,item in current["positions"].items():
        if not item:
            continue
        qty=[holding(snapshot,item) for snapshot in series]
        if qty[0] is None or qty[1] is None:
            continue
        fact={"cusip":cusip,"issuer":item["issuer"],"title":item["title"],
              "period":current["period"],"shares":qty[0],"raw_value":str(item["value"])}
        if qty[1]==0:
            gap=0
            for i in range(1,len(qty)):
                if qty[i] is None:
                    break
                if qty[i]==0:
                    gap+=1
                    continue
                result.append(dict(fact,kind="reentry",gap=gap,old_shares=qty[i],
                    old_period=series[i]["period"],absent_since=series[i-1]["period"],
                    evidence=[series[i]["period"],series[i-1]["period"],series[1]["period"]]))
                break
            continue
        # Raw reported shares only. Consecutive verified quarterly changes.
        signs=[movement(qty[i],qty[i+1]) for i in range(len(qty)-1)]
        if not signs or signs[0]==0:
            continue
        if len(signs)>=3 and signs[1]==signs[2]==-signs[0]:
            run=2
            while run+1<len(signs) and signs[run+1]==signs[1]:
                run+=1
            result.append(dict(fact,kind="reverse_up" if signs[0]>0 else "reverse_down",
                old_shares=qty[1],old_period=series[1]["period"],
                before_shares=qty[run+1],before_period=series[run+1]["period"],run=run,
                evidence=[series[1]["period"],series[run+1]["period"]]))
            continue
        run=1
        while run<len(signs) and signs[run]==signs[0]:
            run+=1
        if run>=2:
            pct=100*(qty[0]-qty[run])/qty[run]
            # Existing 40% substantial-position threshold for ordinary streaks.
            # Reentries and two-quarter reversals have no monetary or % filter.
            if abs(pct)>=40:
                result.append(dict(fact,kind="streak_up" if signs[0]>0 else "streak_down",
                    old_shares=qty[run],old_period=series[run]["period"],run=run,
                    pct=round(pct,2),evidence=[series[run]["period"],series[1]["period"]]))
    return sorted(result,key=lambda f:(f["kind"]!="reentry",f["kind"],-Decimal(f["raw_value"]),f["cusip"]))


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()[:24]


def history_signature(rows,filing):
    window=set(periods(filing["report_date"]))
    return fingerprint(sorted((r["report_date"],r["accession"],r["form"]) for r in rows
                              if r["cik"]==filing["cik"] and r["report_date"] in window))


def fact_key(label,cik,fact):
    return "|".join((label,cik,fact["period"],fact["cusip"],fact["kind"]))


def display_fact(fact,scale,rate,updated=False):
    name=w.security_name_kr({"issuer":fact["issuer"],"cusip":fact["cusip"],"title":fact["title"],"putcall":""})
    name=str(name).replace("\n"," ")[:90]
    qty=f"{fact['shares']:,}주"
    if fact["kind"]=="reentry":
        change=(f"재편입: {fact['old_period']} {fact['old_shares']:,}주 → "
                f"{fact['absent_since']} 신고 없음 → {qty} "
                f"(연속 {fact['gap']}분기 미신고)")
    elif fact["kind"].startswith("reverse"):
        prev="축소" if fact["kind"]=="reverse_up" else "확대"
        curr="확대" if fact["kind"]=="reverse_up" else "축소"
        change=(f"{fact['run']}분기 연속 {prev} 뒤 {curr}: "
                f"{fact['before_period']} {fact['before_shares']:,}주 → "
                f"직전 {fact['old_shares']:,}주 → {qty}")
    else:
        direction="확대" if fact["kind"]=="streak_up" else "축소"
        change=(f"{fact['run']}분기 연속 {direction}: {fact['old_period']} "
                f"{fact['old_shares']:,}주 → {qty} ({fact['pct']:+.1f}%)")
    if scale is None:
        amount="분기말 금액 단위 미검증"
    else:
        value=Decimal(fact["raw_value"])*Decimal(scale)
        won=value*Decimal(str(rate))
        amount=f"분기말 {value:,.0f}달러 ({rank.compact_krw(won)})"
    return "• "+name+" · "+("이력 정정/갱신 · " if updated else "")+change+" · "+amount


def build_pages(label,filing,series,selected,rate,basis,owner,recovery=False):
    docs=series[0]["docs"]
    factors={rank.verified_scale(label,row) for row in docs}
    scale=next(iter(factors)) if len(factors)==1 and None not in factors else None
    coverage=sum(s is not None for s in series)
    snapshots={s["period"]:s for s in series if s is not None}
    title=f"[13F 보유이력 변화] {owner}"
    head=[title,f"보유 기준 {filing['report_date']} · 제출 {filing['filing_date']}",
          f"공식 분기 정보표 확인 {coverage}/{len(series)}개 · 이전 최대 {LOOKBACK}분기"]
    if recovery:
        head.append("※ 기존 13F 알림의 과거 이력 보완입니다. 오늘 신규 매매가 아닙니다.")
    tail=["※ 공개 신고상 주식 수 변화입니다. 실제 거래일·단가·판단 동기 및 비공개 보유는 확인 불가.",
          "※ 주식분할 등 기업행동에 의한 수량 변화 가능성; 옵션·원금표시 증권은 별도.",
          f"환율 1달러={rate:,.2f}원 ({basis})",
          "SEC 공식 원문: "+series[0]["url"]]
    def render(group):
        evidence=sorted({date for _,_,f,_ in group for date in f["evidence"]})
        links=[]
        for date in evidence:
            snap=snapshots[date]
            for row in snap["docs"]:
                links.append("SEC 이력 "+date+": "+w.filing_dir(row["cik"],row["accession"])+"/"+row["accession"]+"-index.htm")
        return "\n".join(head+["■ 과거 보유 이력으로 자동 추출한 변화"]+
                         [display_fact(f,scale,rate,old) for _,_,f,old in group]+tail+links)
    pages=[]
    group=[]
    for event in selected:
        new=group+[event]
        if group and (len(render(new))>3400 or len(group)>=8):
            pages.append((group,render(group)))
            group=[event]
        else:
            group=new
    if group:
        pages.append((group,render(group)))
    if any(len(body)>3700 for _,body in pages):
        raise RuntimeError("History digest too long; no silent omission")
    return pages


def main(grouped,fx,owner_names):
    if not grouped:
        return
    state=w.load_state()
    if state.get(PENDING):
        print("13F_HISTORY_DELIVERY_UNCERTAIN reservation preserved; no replay",file=sys.stderr)
        return
    lane=state.setdefault(STATE_KEY,{"marks":{},"receipts":{},"attempts":{}})
    marks,receipts,attempts=lane["marks"],lane["receipts"],lane["attempts"]
    jobs=[]
    for label,rows in grouped.items():
        checkpoint=state["managers"].get(label)
        if not checkpoint:
            continue
        latest=max(rows,key=lambda r:(r["report_date"],w.filing_order(r)))
        if (latest["accession"]!=checkpoint.get("accession") or latest["cik"]!=checkpoint.get("cik")):
            print(f"13F_HISTORY_CHECKPOINT_WAIT {label}")
            continue
        sig=history_signature(rows,latest)
        if marks.get(label,{}).get("signature")==sig:
            continue
        recovery=label==RECOVER_LABEL and latest["report_date"]==RECOVER_PERIOD
        if label not in marks and not recovery:
            cutoff=state.get("13f_legacy_cutoffs",{}).get(label,checkpoint)
            if not any(w.after_legacy_cutoff(r,cutoff) for r in rows):
                marks[label]={"signature":sig,"period":latest["report_date"],"status":"legacy_no_replay"}
                continue
        jobs.append((label,rows,latest,sig,recovery))
    # New historical lane: one authorized Duquesne recovery, then every new
    # quarterly filing/correction from all existing managers. Rotate retry order.
    jobs.sort(key=lambda x:(not x[4],attempts.get(x[0],""),x[0]))
    remaining=MAX_PAGES_PER_RUN
    scanned=0
    token=(os.getenv("THIRTEENF_TELEGRAM_BOT_TOKEN") or os.getenv("KHS_POLICY_TELEGRAM_BOT_TOKEN") or "").strip()
    chat=(os.getenv("THIRTEENF_TELEGRAM_CHAT_ID") or os.getenv("KHS_POLICY_TELEGRAM_CHAT_ID") or "").strip()
    target=None
    for label,rows,filing,sig,recovery in jobs[:MAX_MANAGERS_PER_RUN]:
        if remaining<=0:
            break
        attempts[label]=dt.datetime.now(dt.timezone.utc).isoformat()
        scanned+=1
        try:
            series=collect_history(rows,filing)
            if not series[0] or not series[1]:
                raise RuntimeError("Current or immediately preceding complete quarter unavailable")
            facts=detect(series)
            if recovery:
                facts=[f for f in facts if f["kind"]=="reentry"]
            selected=[]
            for f in facts:
                key=fact_key(label,filing["cik"],f)
                sig_fact=fingerprint(f)
                old=receipts.get(key)
                if old and old.get("signature")==sig_fact:
                    continue
                selected.append((key,sig_fact,f,bool(old)))
            print(f"13F_HISTORY_SCAN {label} coverage={sum(s is not None for s in series)}/{len(series)} facts={len(facts)} unsent={len(selected)} recovery={recovery}")
            if not selected:
                marks[label]={"signature":sig,"period":filing["report_date"],"status":"scanned",
                              "coverage":sum(s is not None for s in series),"facts":len(facts)}
                continue
            rate,basis=fx()
            pages=build_pages(label,filing,series,selected,rate,basis,owner_names.get(label,label),recovery)
        except Exception as exc:
            print(f"13F_HISTORY_SOURCE_UNCONFIRMED {label} {type(exc).__name__}: {str(exc)[:160]}",file=sys.stderr)
            continue
        for group,body in pages[:remaining]:
            if not token or not chat:
                raise RuntimeError("Existing 13F Telegram route unavailable")
            if target is None:
                w.verify_bot(token)
                target=w.telegram_api(token,"getChat",{"chat_id":chat}).get("id")
                if type(target) is not int or not target or (chat.lstrip("-").isdigit() and int(chat)!=target):
                    raise RuntimeError("Existing 13F recipient not verified")
            state[PENDING]={"keys":[key for key,_,_,_ in group],"reserved_at":dt.datetime.now(dt.timezone.utc).isoformat()}
            w.persist_delivery_state(state,"Reserve 13F verified historical position changes")
            receipt=w.send_message(token,str(target),body)
            mid=(receipt or {}).get("message_id")
            actual=((receipt or {}).get("chat") or {}).get("id")
            if type(mid) is not int or mid<=0 or actual!=target:
                raise RuntimeError("13F history Telegram delivery uncertain; reservation preserved")
            for key,fsig,f,_ in group:
                receipts[key]={"signature":fsig,"message_id":mid,
                    "recipient_fingerprint":hashlib.sha256(str(actual).encode()).hexdigest()[:16],
                    "confirmed_at":dt.datetime.now(dt.timezone.utc).isoformat(),
                    "facts":f}
            state.pop(PENDING,None)
            w.persist_delivery_state(state,"Confirm 13F verified historical position changes")
            remaining-=1
            print(f"13F_HISTORY_DELIVERY_CONFIRMED {label} facts={len(group)} recipient_verified=true")
        if all(receipts.get(key,{}).get("signature")==fsig for key,fsig,_,_ in selected):
            marks[label]={"signature":sig,"period":filing["report_date"],"status":"scanned",
                          "coverage":sum(s is not None for s in series),"facts":len(facts)}
    # Existing workflow persists state. No reset of legacy filings or receipts.
    w.save_state(state)
    print(f"13F_HISTORY_WATCH tracked={len(grouped)} queued={len(jobs)} scanned={scanned} pages_sent={MAX_PAGES_PER_RUN-remaining}")


def self_test():
    dates=periods("2026-09-30",8)
    assert dates[-1]=="2024-12-31"
    def sample(q,qty,cusip="69608A108",issuer="PALANTIR TECHNOLOGIES INC"):
        items=[] if qty==0 else [{"issuer":issuer,"cusip":cusip,"title":"CL A","type":"SH",
                                   "putcall":"","shares":Decimal(qty),"value":Decimal(14983)}]
        return index_snapshot(q,items,[{"report_date":q,"cik":"0001536411","accession":"0001536411-26-000011","form":"13F-HR"}],"https://www.sec.gov/Archives/test.xml")
    series=[sample(q,qty) for q,qty in zip(dates,[80100,0,0,0,0,0,0,41710])]
    facts=detect(series)
    assert len(facts)==1 and facts[0]["kind"]=="reentry" and facts[0]["gap"]==6
    assert facts[0]["old_period"]=="2024-12-31" and facts[0]["absent_since"]=="2025-03-31"
    missing=list(series);missing[3]=None
    assert not detect(missing)
    renamed=list(series);renamed[3]=sample(dates[3],55,"000000001")
    assert not detect(renamed)
    reverse=[sample(q,qty) for q,qty in zip(dates,[150,100,200,300,300,300,300,300])]
    assert detect(reverse)[0]["kind"]=="reverse_up"
    streak=[sample(q,qty) for q,qty in zip(dates,[150,125,100,100,100,100,100,100])]
    assert detect(streak)[0]["kind"]=="streak_up"
    assert fact_key("A","1",facts[0])!=fact_key("B","1",facts[0])
    print("13F_HISTORY_REGRESSION_PASS no_network=true no_telegram_send=true")
