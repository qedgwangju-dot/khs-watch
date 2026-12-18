#!/usr/bin/env python3
"""국내 CP–CD 및 AA- 회사채 신용스프레드: ECOS 공식자료 검증 후 단계별 텔레그램 경보."""
import datetime as dt
import hashlib
import html
from html.parser import HTMLParser
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

TABLE="817Y002"
SOURCE="https://ecos.bok.or.kr/#/SearchStat"
BOT="khs8879887988798879_bot"
STATE=pathlib.Path("data/korea_credit_spread_watch_state.json")
ALERT=pathlib.Path("out/korea_credit_spread_watch_alert.html")
CHART=pathlib.Path("out/korea_credit_spread_watch_chart.png")
PENDING=pathlib.Path("out/korea_credit_spread_watch_pending.json")
ACK=pathlib.Path("out/korea_credit_spread_watch_confirmed.json")
RESOLUTION=pathlib.Path("out/korea_credit_spread_watch_delivery_resolution.json")
STATUS=pathlib.Path("out/korea_credit_spread_watch_status.md")
HEALTH=pathlib.Path("data/korea_credit_spread_watch_health.json")
HEALTH_PENDING=pathlib.Path("out/korea_credit_spread_watch_health_pending.json")
LEVELS=("안정","관찰","주의","악화","심각")
UP=((0,0),(30,70),(50,80),(70,90),(100,120))
DOWN={0:(30,70,5),1:(40,75,3),2:(60,85,3),3:(90,110,3)}
KINDS=("cp","cd","corp","gov")
EXPECTED_ITEM_CODES={"cp":"010503000","cd":"010502000","corp":"010300000","gov":"010200000"}
ECOS_RETRY_ATTEMPTS=3
ECOS_TIMEOUT_SECONDS=18
LABELS={"cp":"기업어음(CP·91일)","cd":"양도성예금증서(CD·91일)","corp":"회사채(AA-·3년)","gov":"국고채(3년)"}
# 표시용 방향은 5영업일 신용스프레드 변화가 ±2bp를 넘어야 실질 변화로 표시한다.
# 이는 모니터링 자체 판정선이며 한국은행·금융당국의 공식 위험 기준이 아니다.
FLAT_BP=2.0
MAX_MESSAGE_CHARS=1600

def normal(s):
    return re.sub(r"\s+","",str(s).upper().replace("−","-").replace("–","-"))

def name_kind(name):
    s=normal(name)
    if re.search(r"CP\(?91일",s): return "cp"
    if re.search(r"CD\(?91일",s): return "cd"
    if s=="회사채(3년,AA-)": return "corp"  # 민평(010310000)은 별도 계열이므로 섞지 않음
    if "국고채" in s and "3년" in s: return "gov"
    return None

def codes_for(rows):
    names={k:set() for k in KINDS}
    for row in rows:
        k=name_kind(row.get("ITEM_NAME1",""))
        if k:
            code=str(row.get("ITEM_CODE1") or "").strip()
            if not re.fullmatch(r"[A-Z0-9]+",code):
                raise ValueError("공식 통계 항목코드 이상")
            names[k].add(code)
    if any(len(names[k])!=1 for k in KINDS):
        raise ValueError("CP·CD·회사채·국고채 공식 항목의 고유 식별 실패: "+str({k:len(v) for k,v in names.items()})+" / 이름·코드: "+str([(row.get("ITEM_NAME1"),row.get("ITEM_CODE1")) for row in rows if name_kind(row.get("ITEM_NAME1",""))=="corp"]))
    return {k:next(iter(names[k])) for k in KINDS}

def ecos(key,start,end,code=""):
    """공식 API만 사용. 일시적 통신 오류는 제한적으로 재시도하고 인증정보는 출력하지 않는다."""
    u=f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/1000/{TABLE}/D/{start:%Y%m%d}/{end:%Y%m%d}"
    if code: u+="/"+code
    for attempt in range(1,ECOS_RETRY_ATTEMPTS+1):
        failure=None
        try:
            req=urllib.request.Request(u,headers={"User-Agent":"khs-watch/1.0"})
            with urllib.request.urlopen(req,timeout=ECOS_TIMEOUT_SECONDS) as resp:
                data=json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            failure=f"ECOS HTTP {exc.code}"
            if exc.code not in (408,429,500,502,503,504):
                raise RuntimeError(f"{failure}; 인증키 주소 비공개") from None
        except (urllib.error.URLError,TimeoutError,ConnectionError,ValueError) as exc:
            failure="ECOS 응답 수신 실패: "+type(exc).__name__
        if failure is None:
            break
        if attempt>=ECOS_RETRY_ATTEMPTS:
            raise RuntimeError(f"{failure}; {attempt}회 조회 실패") from None
        print(f"credit_source_retry=true item={code or 'discovery'} attempt={attempt} reason={failure}")
        time.sleep(2*attempt)
    body=data.get("StatisticSearch") if isinstance(data,dict) else None
    if not isinstance(body,dict) or not isinstance(body.get("row"),list):
        raise RuntimeError("공식 ECOS 응답에서 검증된 값 없음")
    try: count=int(body.get("list_total_count",-1))
    except (TypeError,ValueError):
        raise RuntimeError("ECOS 응답 전체 건수 검증 실패") from None
    if count<1 or count!=len(body["row"]):
        raise RuntimeError("ECOS 페이지 잘림/통계 누락")
    return body["row"]

def fetch_rates(key,now):
    today=now.date()
    codes=codes_for(ecos(key,today-dt.timedelta(days=9),today))
    if codes!=EXPECTED_ITEM_CODES:
        raise ValueError("ECOS 기존 공식 금리 항목코드 불일치: 다른 계열로 자동 변경 금지")
    # 연초 이후 전 공표일을 유지하되, 연초 5영업일 비교와 연도 전환을
    # 위해 전년도 12월을 포함한다. 1월에는 전년도 전체를 잠시 함께 조회.
    first_year=today.year-1 if today.month==1 else today.year
    ytd_start=dt.date(first_year,1,1)-dt.timedelta(days=21)
    series={}
    for kind,code in codes.items():
        rows=ecos(key,ytd_start,today,code)
        vals={}
        for row in rows:
            if str(row.get("ITEM_CODE1","")).strip()!=code or name_kind(row.get("ITEM_NAME1",""))!=kind:
                raise ValueError("ECOS 출처 항목 불일치")
            day=str(row.get("TIME",""))
            if not re.fullmatch(r"\d{8}",day): raise ValueError("ECOS 날짜 오류")
            try: observed=dt.datetime.strptime(day,"%Y%m%d").date()
            except ValueError: raise ValueError("ECOS 실제 달력 날짜 오류") from None
            if not ytd_start<=observed<=today:
                raise ValueError("ECOS 요청 기간 밖의 날짜: 잘못된 기준일 사용 금지")
            if row.get("STAT_CODE") and str(row["STAT_CODE"])!=TABLE:
                raise ValueError("ECOS 원천 통계표 코드 불일치")
            if normal(row.get("UNIT_NAME","")) not in ("연%","%"):
                raise ValueError("ECOS 금리 단위 검증 실패")
            rate=float(row["DATA_VALUE"])
            if not math.isfinite(rate) or not 0<=rate<=30: raise ValueError("ECOS 금리 이상값")
            if day in vals and vals[day]!=rate: raise ValueError("ECOS 중복 통계 충돌")
            vals[day]=rate
        series[kind]=vals
    return series,codes

def level(cp_cd,credit):
    for k in (4,3,2,1):
        x,y=UP[k]
        if cp_cd>=x or credit>=y: return k
    return 0

def aligned(series,now):
    # 네 금리 중 어느 하나만 신규 공표되었을 때 오래된 공통 날짜로 후퇴하지 않는다.
    latest_by_kind={k:max(series[k]) if series.get(k) else None for k in KINDS}
    if None in latest_by_kind.values() or len(set(latest_by_kind.values()))!=1:
        raise ValueError("네 계열의 최신 공식 기준일 불일치: "+str(latest_by_kind))
    day_sets={k:set(series[k]) for k in KINDS}
    union_days=sorted(set.union(*day_sets.values()))
    days=sorted(set.intersection(*day_sets.values()))
    if len(days)<7: raise ValueError("동일 날짜 4종 금리 7회 미만")
    # 최근 5영업일 및 직전 비교의 기준일 누락은 단순 교집합으로 숨기지 않는다.
    recent_days=set(union_days[-7:])
    incomplete={k:sorted(recent_days-v) for k,v in day_sets.items() if recent_days-v}
    if incomplete:
        raise ValueError("최근 공식 공표일 금리 4종 누락: "+str(incomplete))
    result=[]
    for day in days:
        rates={k:series[k][day] for k in KINDS}
        cp_cd=round(100*(rates["cp"]-rates["cd"]),3)
        credit=round(100*(rates["corp"]-rates["gov"]),3)
        if not -150<cp_cd<1000 or not -150<credit<1000: raise ValueError("스프레드 상식범위 이탈")
        result.append({"date":day,"rates":rates,"cp_cd":cp_cd,"credit":credit,"rank":level(cp_cd,credit)})
    latest=dt.datetime.strptime(days[-1],"%Y%m%d").date()
    if latest>now.date() or (now.date()-latest).days>7: raise ValueError("공식자료 시점이 오래됨")
    # 장 종료 후 평일에는 당일 공표가 늦어지는 경우 과거 거래일의 경보를
    # 최신 경보로 재발송하지 않는다. 한국 휴장일에는 일시적인 조회 실패가
    # 될 수 있으나 잘못된 시장경보 발송보다 안전한 실패방식이다.
    if now.weekday()<5 and now.hour>=18 and latest!=now.date():
        raise ValueError("장 종료 후 공식 금리 기준일 지연 또는 휴장: 당일 미공표 데이터를 경보에 사용하지 않음")
    for a,b in zip(days[-7:],days[-6:]):
        d1=dt.datetime.strptime(a,"%Y%m%d").date()
        d2=dt.datetime.strptime(b,"%Y%m%d").date()
        if (d2-d1).days>5: raise ValueError("중간 공표일 누락 가능성")
    return result

def recovery(old,rows):
    for target in range(old):
        a,b,count=DOWN[target]
        if len(rows)>=count and all(r["cp_cd"]<a and r["credit"]<b for r in rows[-count:]):
            return target
    return old

def early(rows):
    now,prev,ago=rows[-1],rows[-2],rows[-6]
    events=[]
    if len(rows)>=7:
        prev_ago=rows[-7]
        if now["cp_cd"]-ago["cp_cd"]>=10 and prev["cp_cd"]-prev_ago["cp_cd"]<10:
            events.append("CP–CD 금리 차이 5영업일 10bp 이상 급확대")
        if (now["rates"]["cp"]-ago["rates"]["cp"])*100>=15 and (prev["rates"]["cp"]-prev_ago["rates"]["cp"])*100<15:
            events.append("CP 금리 5영업일 15bp 이상 상승")
    for boundary in (3.80,4.00):
        if now["rates"]["cp"]>=boundary>prev["rates"]["cp"]:
            events.append(f"CP {boundary:.2f}% 신규 상향 돌파(보조 경보)")
    # 종합 등급이 다른 지표 때문에 유지되어도 개별 신용위험 상승은 알린다.
    # 단순 가격 변경이나 회복은 이 선행경보에 포함하지 않는다.
    for metric,label in (("cp_cd","CP–CD"),("credit","AA- 회사채–국고채")):
        previous,_=spread_bucket(metric,prev[metric])
        current,_=spread_bucket(metric,now[metric])
        if LEVELS.index(current)>LEVELS.index(previous):
            events.append(f"{label} 개별 구간 {previous}→{current} 상향(선행경보)")
    return events

def decide(rows,state):
    actual=rows[-1]["rank"]
    old=state.get("notified_rank")
    events=early(rows)
    if old is None: transition,target="최초 기준선",actual
    else:
        old=int(old)
        if old not in range(5): raise ValueError("이전 경보 단계 잘못됨")
        if actual>old: transition,target="위험 상승",actual
        elif actual<old:
            target=recovery(old,rows)
            transition="회복 확인" if target<old else "유지"
        else: transition,target="유지",old
    raw=json.dumps({"date":rows[-1]["date"],"old":old,"new":target,
                    "transition":transition,"events":events},ensure_ascii=False,sort_keys=True)
    signature=hashlib.sha256(raw.encode()).hexdigest()
    send=(transition!="유지" or bool(events)) and signature!=state.get("last_alert_signature")
    return {"send":send,"rank":target,"previous_rank":old,"transition":transition,
            "events":events,"signature":signature}

def delivery_kst_date(now):
    """실제 실행시각을 한국시간 날짜로 정규화."""
    if now.tzinfo is None: raise ValueError("한국시간 날짜 판정에 시간대 정보 필요")
    return now.astimezone(ZoneInfo("Asia/Seoul")).date().isoformat()

def last_delivery_kst_date(state):
    """기존 수신 확인 기록까지 이용하여 마이그레이션 시에도 중복을 차단."""
    dates=[str(state.get("last_sent_kst_date") or "")]
    for key in ("last_delivery_receipt","last_daily_report_receipt","delivery_receipt"):
        record=state.get(key)
        if not isinstance(record,dict): continue
        value=record.get("delivered_at_kst")
        if not value: continue
        try: dates.append(delivery_kst_date(dt.datetime.fromisoformat(str(value))))
        except (ValueError,TypeError): continue
    return max(dates)

def delivery_plan(rows,state,decision,now):
    """한국시간 하루 최대 1개 메시지: 정기보고·상향경보 합산."""
    if last_delivery_kst_date(state)>=delivery_kst_date(now):
        return None,False
    latest_date=rows[-1]["date"]
    last_daily=str(state.get("last_daily_report_date") or "")
    daily_due=latest_date>last_daily
    if decision["send"]: return "alert",daily_due
    if daily_due: return "daily",True
    return None,False

def morning_delivery_window(now):
    """한국시간 월~금 07:00~11:59만 실발송 허용. 검증 실행은 시간 제한 없이 가능."""
    if now.tzinfo is None: raise ValueError("한국시간 판정에 시간대 필요")
    kst=now.astimezone(ZoneInfo("Asia/Seoul"))
    return kst.weekday()<5 and 7<=kst.hour<12

def report_delivery_window(now):
    """07:00 주 보고. 정오까지 미발송이면 17:59까지 당일 복구만 허용."""
    if now.tzinfo is None: raise ValueError("한국시간 판정에 시간대 필요")
    kst=now.astimezone(ZoneInfo("Asia/Seoul"))
    return kst.weekday()<5 and 7<=kst.hour<18

def state_digest(state):
    return hashlib.sha256(json.dumps(state,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def load_delivery_state():
    if not STATE.is_file():
        raise RuntimeError("확정 발송 상태 파일 없음: 중복 방지 확인 불가")
    state=json.loads(STATE.read_text(encoding="utf-8"))
    if not isinstance(state,dict): raise ValueError("발송 상태 파일 형식 이상")
    return state

def delivery_attempts(state):
    attempts=state.get("delivery_attempts",{})
    if not isinstance(attempts,dict):
        raise ValueError("전송 시도 기록 형식 이상")
    for day,entry in attempts.items():
        if not isinstance(day,str) or not isinstance(entry,dict) or entry.get("status") not in ("unconfirmed","confirmed","rejected"):
            raise ValueError("전송 시도 기록 상태 이상")
    return attempts

def blocked_attempt(state,day,official_date):
    # 미확인은 실제 전송됐을 가능성이 있으므로 같은 보고일 또는 같은 원자료를 재전송하지 않음.
    return any(e["status"] in ("unconfirmed","confirmed") and
               (d==day or e.get("official_date")==official_date)
               for d,e in delivery_attempts(state).items())

def prior_report_rates(values,now):
    # 오후 복구 시 당일 일부/전체 금리가 먼저 공표되어도 전일 보고에 혼입 금지.
    if not report_delivery_window(now): return values
    cutoff=now.astimezone(ZoneInfo("Asia/Seoul")).date().strftime("%Y%m%d")
    return {k:{d:v for d,v in series.items() if d<cutoff} for k,series in values.items()}

def run_identity():
    return {"run_id":os.environ.get("GITHUB_RUN_ID","local"),
            "run_attempt":os.environ.get("GITHUB_RUN_ATTEMPT","1")}

def message_hashes():
    message=ALERT.read_text(encoding="utf-8").strip()
    photo=CHART.read_bytes()
    if not message or len(telegram_plaintext(message))>1024:
        raise ValueError("Telegram 사진 설명 형식 이상")
    if not photo.startswith(b"\x89PNG\r\n\x1a\n") or not 100<len(photo)<=9_000_000:
        raise ValueError("차트 PNG 포맷·크기 이상")
    return message,photo,{"message_sha256":hashlib.sha256(message.encode()).hexdigest(),
                          "chart_sha256":hashlib.sha256(photo).hexdigest()}

def reserve_delivery(now):
    """API 요청 전에 미확인 기록을 기존 상태에 원자적으로 저장할 준비.
    워크플로는 이 변경을 원격 main에 성공적으로 저장한 뒤에만 --send를 실행."""
    state=load_delivery_state()
    pending=json.loads(PENDING.read_text(encoding="utf-8"))
    day=delivery_kst_date(now)
    source=pending.get("_pending_official_date")
    if not report_delivery_window(now) or pending.get("last_sent_kst_date")!=day:
        raise RuntimeError("전송 예약 시간 또는 날짜 불일치")
    if not isinstance(source,str) or not re.fullmatch(r"\d{8}",source) or source>=day.replace("-",""):
        raise RuntimeError("전송 예약 원자료 기준일 오류")
    if last_delivery_kst_date(state)>=day:
        raise RuntimeError("이미 성공한 보고일: 예약 차단")
    if str(state.get("last_daily_report_date") or "")>=source:
        raise RuntimeError("이미 보고한 공식 기준일: 예약 차단")
    _,_,hashes=message_hashes()
    identity=run_identity()
    attempts=dict(delivery_attempts(state))
    existing=attempts.get(day)
    # 동일 실행의 git push 응답이 불명확한 경우에만 동일 예약의 저장을 재확인.
    # 새로운 run_attempt는 미확인 전송을 승계하지 않는다.
    if existing and existing.get("status")=="unconfirmed" and all(
            existing.get(k)==v for k,v in dict(identity,official_date=source,**hashes).items()):
        print("credit_delivery_reservation=already_reserved_for_this_run")
        return
    if blocked_attempt(state,day,source):
        raise RuntimeError("미확인 또는 확인된 전송 시도가 있음: 자동 재전송 금지")
    if pending.get("_pending_base_digest")!=state_digest(state):
        raise RuntimeError("보고 생성 이후 발송 상태 변경: 최신 자료로 다시 판정 필요")
    policy_ids=pending.get("_pending_policy_ids",[])
    if not isinstance(policy_ids,list) or any(not isinstance(x,str) for x in policy_ids):
        raise ValueError("정책 중복키 형식 오류")
    if any(x in state.get("policy_reported",{}) for x in policy_ids) or any(
            set(policy_ids).intersection(e.get("policy_ids",[])) for e in attempts.values()
            if e["status"]=="unconfirmed"):
        raise RuntimeError("이미 발송되었거나 미확인인 정책: 다시 생성 필요")
    attempts[day]=dict(identity,official_date=source,status="unconfirmed",
        reserved_at_kst=now.isoformat(timespec="seconds"),policy_ids=policy_ids,**hashes)
    state["delivery_attempts"]=attempts
    STATE.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("credit_delivery_reservation=unconfirmed source="+source+" report_date="+day)

def checked_reservation(now,pending,hashes):
    state=load_delivery_state()
    day=delivery_kst_date(now)
    entry=delivery_attempts(state).get(day)
    expect=dict(run_identity(),official_date=pending.get("_pending_official_date"),**hashes)
    if not entry or entry.get("status")!="unconfirmed" or any(entry.get(k)!=v for k,v in expect.items()):
        raise RuntimeError("원격 상태에 검증된 현재 실행의 전송 예약 없음")
    if last_delivery_kst_date(state)>=day:
        raise RuntimeError("이미 성공한 보고일: 전송 금지")
    return state,entry

def write_delivery_resolution(reserved,now,status,reason="",receipt=None,pending=None):
    day=delivery_kst_date(now)
    old=delivery_attempts(reserved).get(day)
    if not old or old["status"]!="unconfirmed": raise RuntimeError("전송 예약 상태 불일치")
    attempts=dict(delivery_attempts(reserved))
    entry=dict(old,status=status,resolved_at_kst=now.isoformat(timespec="seconds"))
    if status=="confirmed":
        if not receipt or not receipt.get("photo_verified") or not receipt.get("chat_match_verified"):
            raise RuntimeError("사진·수신처 확인 영수증 없음")
        entry["message_id"]=receipt["message_id"]
        target=dict(pending)
    elif status=="rejected":
        entry["reason"]=reason
        target=dict(reserved) # 이전 발송 성공 기록을 그대로 보존
    else: raise ValueError("확정 가능한 전송 결과 아님")
    attempts[day]=entry
    target["delivery_attempts"]=attempts
    RESOLUTION.write_text(json.dumps({"expected":state_digest(reserved),"state":target},
         ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return target

def apply_delivery_resolution(path):
    """상태 저장만 재시도한다. Telegram API 호출 없음."""
    current=load_delivery_state()
    result=json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    target=result["state"]
    if state_digest(current)==state_digest(target):
        print("credit_delivery_resolution=already_persisted")
        return
    if state_digest(current)!=result["expected"]:
        raise RuntimeError("전송 예약 이후 상태가 달라짐: 덮어쓰기 금지")
    STATE.write_text(json.dumps(target,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("credit_delivery_resolution=ready_to_persist")

class TelegramRejected(RuntimeError):
    """Telegram이 요청을 명시적으로 거절한 경우에만 사용."""
    pass

def morning_delivery_plan(rows,state,decision,now):
    """오전 보고 및 당일 미발송 복구. 항상 오늘 이전의 공식 기준일만 사용."""
    if not report_delivery_window(now):
        return None,False
    if rows[-1]["date"]>=now.astimezone(ZoneInfo("Asia/Seoul")).date().strftime("%Y%m%d"):
        return None,False
    if str(state.get("last_daily_report_date") or "")>=rows[-1]["date"]:
        return None,False
    if blocked_attempt(state,delivery_kst_date(now),rows[-1]["date"]):
        return None,False
    return delivery_plan(rows,state,decision,now)

def pending_delivery_state(state,decision,latest,now,kind,daily_due):
    """실제 전송 전에는 커밋하지 않으며 기존 경보 기록도 보존."""
    if kind not in ("alert","daily"): raise ValueError("잘못된 발송 종류")
    new=dict(state)
    if kind=="alert":
        new.update({"notified_rank":decision["rank"],"last_source_date":latest["date"],
                    "last_alert_signature":decision["signature"],"transition":decision["transition"],
                    "last_alert_at_kst":now.isoformat(timespec="seconds"),
                    "cp_cd_bp":latest["cp_cd"],"aa_spread_bp":latest["credit"],
                    "source":SOURCE,"stat_code":TABLE})
    if daily_due: new["last_daily_report_date"]=latest["date"]
    # 상태 파일은 실제 Telegram 응답 검증 후에만 커밋된다.
    new["last_sent_kst_date"]=delivery_kst_date(now)
    new["_pending_message_kind"]=kind
    new["_pending_daily_due"]=daily_due
    new["_pending_official_date"]=latest["date"]
    new["_pending_base_digest"]=state_digest(state)
    return new

def signed(v):
    # 반올림으로 생기는 -0.0bp 표시를 제거한다.
    z=round(float(v),1)
    return f"{0.0:+.1f}" if z==0 else f"{z:+.1f}"

def direction(delta):
    if delta>=FLAT_BP: return ("악화","↑","확대")
    if delta<=-FLAT_BP: return ("개선","↓","축소")
    return ("보합","→","보합")

def day_word(delta):
    # 계산 정밀도 아래의 소수 변화는 실무상 변화 없음으로 표시한다.
    d=round(float(delta),1)
    return "확대" if d>0 else ("축소" if d<0 else "불변")

def spread_bucket(metric,value):
    """한 곳의 UP 임계값에서 숫자 옆에 표시할 단계와 정확한 반개구간을 도출한다."""
    if metric not in ("cp_cd","credit"):
        raise ValueError("지원하지 않는 신용스프레드")
    if not math.isfinite(float(value)):
        raise ValueError("유효하지 않은 신용스프레드")
    col=0 if metric=="cp_cd" else 1
    rank=next((k for k in (4,3,2,1) if value>=UP[k][col]),0)
    if rank==0:
        span=f"{UP[1][col]:g} 미만"
    elif rank==4:
        span=f"{UP[4][col]:g} 이상"
    else:
        span=f"{UP[rank][col]:g} 이상·{UP[rank+1][col]:g} 미만"
    return LEVELS[rank],span

def spread_legend(metric):
    """부문별 전체 5단계 기준을 기존 UP 상수에서 자동 생성한다."""
    if metric not in ("cp_cd","credit"):
        raise ValueError("지원하지 않는 신용스프레드")
    col=0 if metric=="cp_cd" else 1
    parts=[]
    for k in range(5):
        lo,hi=(UP[k][col] if k else None),(UP[k+1][col] if k<4 else None)
        if lo is None: span=f"{hi:g}미만"
        elif hi is None: span=f"{lo:g}이상"
        else: span=f"{lo:g}~{hi:g}미만"
        parts.append(f"{LEVELS[k]}:{span}")
    return " · ".join(parts)

def direction_overview(rows):
    if len(rows)<6: raise ValueError("방향 분석을 위한 5영업일 기준 데이터 부족")
    latest,week=rows[-1],rows[-6]
    cp_delta=round(latest["cp_cd"]-week["cp_cd"],3)
    aa_delta=round(latest["credit"]-week["credit"],3)
    cp,aa=direction(cp_delta),direction(aa_delta)
    return {"cp":cp,"aa":aa,"cp_delta":cp_delta,"aa_delta":aa_delta,
            "summary":f"단기 {cp[0]}{cp[1]} · 회사채 {aa[0]}{aa[1]}"}

def recovery_streak(rows,target):
    cp_cap,aa_cap,n=DOWN[target]
    count=0
    for row in reversed(rows):
        if row["cp_cd"]<cp_cap and row["credit"]<aa_cap: count+=1
        else: break
    return min(count,n),n

def next_boundary(latest):
    k=latest["rank"]
    if k>=4: return "심각 단계 기준 충족(추가 악화는 절대 수준·상승 속도 추적)"
    cp_lim,aa_lim=UP[k+1]
    cp_gap=max(0,cp_lim-latest["cp_cd"])
    aa_gap=max(0,aa_lim-latest["credit"])
    return (f"{LEVELS[k+1]}: CP–CD {cp_lim:.0f}bp(+{cp_gap:.1f}bp) "
            f"또는 AA- {aa_lim:.0f}bp(+{aa_gap:.1f}bp)")

def verified_health_snapshot(rows,codes,now,decision):
    """경보가 없는 날도 공식자료 성공을 기록하되 같은 자료는 새 상태로 만들지 않는다."""
    latest=rows[-1]
    if len(rows)<7: raise ValueError("공식 금리 비교 자료 부족")
    values={"date":latest["date"],"cp":latest["rates"]["cp"],
            "cd":latest["rates"]["cd"],"corp":latest["rates"]["corp"],
            "gov":latest["rates"]["gov"],"cp_cd_bp":latest["cp_cd"],
            "aa_spread_bp":latest["credit"],"observed_rank":latest["rank"]}
    fingerprint=hashlib.sha256(json.dumps(values,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {"official_date":latest["date"],"rate_values":values,
            "fingerprint":fingerprint,"alert_rank":decision["rank"],
            "verified_at_kst":now.isoformat(timespec="seconds"),
            "source":SOURCE,"stat_code":TABLE,
            "codes":codes,"note":"원자료 검증 성공 기록. 텔레그램 발송 확인과는 별개"}


def overall_trend(rows):
    """종합 위험 절대수준과 최근 5영업일 추세는 별도로 표현한다."""
    d=direction_overview(rows)
    a,b=d["cp"][0],d["aa"][0]
    if a==b=="개선": return "동반 개선"
    if a==b=="악화": return "동반 악화"
    if a==b=="보합": return "보합"
    if "악화" in (a,b) and "개선" in (a,b): return "혼조"
    return "부분 악화" if "악화" in (a,b) else "부분 개선"

def photo_caption(rows,decision,now,daily=False,sample=False):
    """한 장의 사진과 함께 전송할 짧은 텔레그램 캡션."""
    latest,prev,week=rows[-1],rows[-2],rows[-6]
    risk=LEVELS[decision["rank"]]
    trend=direction_overview(rows)
    cp_band,_=spread_bucket("cp_cd",latest["cp_cd"])
    aa_band,_=spread_bucket("credit",latest["credit"])
    day=dt.datetime.strptime(latest["date"],"%Y%m%d").strftime("%Y-%m-%d")
    lines=[]
    if sample: lines.append("<b>[양식 검증 · 시장 경보 아님]</b>")
    elif report_delivery_window(now) and not morning_delivery_window(now):
        lines.append("<b>[오전 미발송 복구 보고]</b>")
    lines += [
        f"<b>국내 신용금리 {'일일 보고' if daily else '경보'} | 종합 위험: {risk}</b>",
        f"<b>최근 방향: {overall_trend(rows)} (단기 {trend['cp'][0]} / 회사채 {trend['aa'][0]})</b>",
        "위험 등급과 변화 방향은 별개 · 주의는 정상 회복을 뜻하지 않음",
        f"CP–CD {latest['cp_cd']:.1f}bp [{cp_band}] "
        f"전일 {signed(latest['cp_cd']-prev['cp_cd'])}bp / 5일 {signed(latest['cp_cd']-week['cp_cd'])}bp",
        f"AA- 회사채 차이 {latest['credit']:.1f}bp [{aa_band}] "
        f"전일 {signed(latest['credit']-prev['credit'])}bp / 5일 {signed(latest['credit']-week['credit'])}bp",
        f"실제 금리: CP {latest['rates']['cp']:.3f}% · CD {latest['rates']['cd']:.3f}% · "
        f"회사채 AA- {latest['rates']['corp']:.3f}% · 국고채 {latest['rates']['gov']:.3f}%",
    ]
    if LEVELS[latest["rank"]]!=risk:
        lines.append(f"실측 {LEVELS[latest['rank']]} / 경보 {risk}(회복 연속 확인 중)")
    if decision["transition"]!="유지": lines.append("단계 변경: "+html.escape(decision["transition"]))
    lines.append("다음 위험 경계: "+html.escape(next_boundary(latest)))
    if decision["rank"]>0:
        low_cp,low_aa,n=DOWN[decision["rank"]-1]
        count,_=recovery_streak(rows,decision["rank"]-1)
        lines.append(f"하향: CP–CD {low_cp:g}bp·AA- {low_aa:g}bp 미만 동시 {n}영업일({count}/{n})")
    if decision["events"]:
        lines.append("선행경보: "+"; ".join(html.escape(x) for x in decision["events"]))
    lines += [f"공식 기준일 {day} · 보고일 {delivery_kst_date(now)} (KST) · 한국은행 ECOS {TABLE} (자체 위험 기준)",SOURCE]
    caption="\n".join(lines)
    if len(telegram_plaintext(caption))>1024 or len(caption)>1150:
        raise ValueError("Telegram 사진 설명 길이 초과: 생략 없이 발송 차단")
    return caption

def _kr_font(size,bold=False):
    from PIL import ImageFont
    name="NanumGothicBold.ttf" if bold else "NanumGothic.ttf"
    alt="NanumBarunGothicBold.ttf" if bold else "NanumBarunGothic.ttf"
    for filename in (name,alt):
        candidate=pathlib.Path("/usr/share/fonts/truetype/nanum")/filename
        if candidate.is_file(): return ImageFont.truetype(str(candidate),size)
    raise RuntimeError("한글 이미지 차트 글꼴 없음: 발송 중단")

def ytd_history(rows):
    """최신 공식 기준일이 속한 연도의 1월 1일부터 모든 공표일을 사용."""
    if not rows: raise ValueError("연초 이후 시계열 원자료 없음")
    last_date=dt.datetime.strptime(rows[-1]["date"],"%Y%m%d").date()
    first_day=dt.date(last_date.year,1,1)
    result=[r for r in rows if first_day <=
            dt.datetime.strptime(r["date"],"%Y%m%d").date() <= last_date]
    if not result: raise ValueError("올해 공식 금리 자료 없음")
    if last_date >= dt.date(last_date.year,2,1):
        first=dt.datetime.strptime(result[0]["date"],"%Y%m%d").date()
        if first > dt.date(last_date.year,1,15):
            raise ValueError("연초 이후 1월 금리 자료 누락: 짧은 구간을 YTD로 표시하지 않음")
    return result

def ytd_month_ticks(history):
    """실제 달력 간격으로 월별 눈금을 생성하며 공표일이 없는 휴일도 보존."""
    last=dt.datetime.strptime(history[-1]["date"],"%Y%m%d").date()
    return [dt.date(last.year,month,1) for month in range(1,last.month+1)]

def render_chart(rows,decision,now,target):
    """두 개의 별도 시계열 차트·위험 단계·상승/개선 추세를 한 PNG에 표현."""
    from PIL import Image,ImageDraw
    if len(rows)<7: raise ValueError("차트 공표일 7개 미만")
    W,H=1440,1580
    pic=Image.new("RGB",(W,H),"#F4F7FB")
    draw=ImageDraw.Draw(pic)
    font=lambda n:_kr_font(n)
    bold=lambda n:_kr_font(n,True)
    navy="#12243D"; gray="#50647B"
    colors={"안정":("#DDF5E9","#166948"),"관찰":("#FFF2CA","#806208"),
            "주의":("#FFE4C6","#A45D08"),"악화":("#FBD7DA","#AC303E"),
            "심각":("#F4B9C1","#841525")}
    risk=LEVELS[decision["rank"]]
    d=direction_overview(rows)
    latest,prev=rows[-1],rows[-2]
    last_date=dt.datetime.strptime(latest["date"],"%Y%m%d").date()
    history=ytd_history(rows)
    jan_first=dt.date(last_date.year,1,1)
    draw.rectangle((0,0,W,261),fill=navy)
    draw.text((62,30),"국내 신용금리 · 위험 추세 차트",font=bold(50),fill="#FFFFFF")
    draw.text((63,99),f"{last_date.year}년 연초 이후(YTD) · 01/01~{last_date:%m/%d} · 한국은행 ECOS {TABLE}",
              font=font(29),fill="#CAD7E9")
    bg,fg=colors[risk]
    draw.rounded_rectangle((61,163,660,237),radius=15,fill=bg)
    draw.text((87,174),f"현재 종합 위험: {risk}",font=bold(45),fill=fg)
    draw.rounded_rectangle((683,163,1380,237),radius=15,fill="#E3EBF7")
    draw.text((709,179),f"최근 방향: {overall_trend(rows)}",font=bold(40),fill="#254D7C")
    def card(x0,label,value,bucket,change,trend):
        x1=x0+644
        draw.rounded_rectangle((x0,291,x1,497),radius=20,fill="#FFFFFF")
        draw.text((x0+28,316),label,font=bold(34),fill=navy)
        draw.text((x0+28,369),f"{value:.1f} bp",font=bold(62),fill=navy)
        bb,ff=colors[bucket]
        draw.rounded_rectangle((x1-177,387,x1-24,446),radius=14,fill=bb)
        draw.text((x1-147,399),bucket,font=bold(33),fill=ff)
        draw.text((x0+28,457),f"전일 {signed(change)}bp · 5일 {trend}",
                  font=font(27),fill=gray)
    cp,_=spread_bucket("cp_cd",latest["cp_cd"])
    aa,_=spread_bucket("credit",latest["credit"])
    card(60,"CP–CD · 기업 단기자금",latest["cp_cd"],cp,
         latest["cp_cd"]-prev["cp_cd"],d["cp"][0])
    card(737,"AA- 회사채 · 국고채",latest["credit"],aa,
         latest["credit"]-prev["credit"],d["aa"][0])
    def panel(top,metric,title,bucket,trend,color,bands):
        draw.rounded_rectangle((60,top,1380,top+438),radius=19,fill="#FFFFFF")
        draw.text((90,top+25),title,font=bold(35),fill=navy)
        fill,fg=colors[bucket]
        draw.rounded_rectangle((1020,top+28,1343,top+84),radius=12,fill=fill)
        draw.text((1040,top+40),f"{bucket} · {trend}",font=bold(27),fill=fg)
        hist=history
        vals=[float(z[metric]) for z in hist]
        lower,upper=min(vals),max(vals)
        pad=max(1.5,(upper-lower)*0.3)
        lower-=pad;upper+=pad
        xL,xR=153,1310; yT,yB=top+105,top+283
        def to_y(v): return round(yB-(v-lower)/(upper-lower)*(yB-yT))
        for k in range(3):
            v=lower+(upper-lower)*k/2
            y=to_y(v)
            draw.line((xL,y,xR,y),fill="#DDE6F0",width=2)
            draw.text((81,y-17),f"{v:.1f}",font=font(22),fill=gray)
        # 거래일별 점 간격이 아닌 실제 달력일 간격을 사용한다.
        total_days=max(1,(last_date-jan_first).days)
        def to_x(day): return round(xL+(day-jan_first).days*(xR-xL)/total_days)
        pts=[(to_x(dt.datetime.strptime(r["date"],"%Y%m%d").date()),to_y(v))
             for r,v in zip(hist,vals)]
        for month in ytd_month_ticks(hist):
            xpos=to_x(month)
            draw.line((xpos,yT,xpos,yB),fill="#EDF1F5",width=2)
            draw.text((min(xR-56,max(xL-27,xpos-27)),yB+14),
                      f"{month.month:02d}월",font=font(22),fill=gray)
        if len(pts)>1: draw.line(pts,fill=color,width=5)
        # 연초 이후 200여 개 공표일이 겹치므로 점 대신 선과 최신 값만 강조.
        x,y=pts[-1]
        draw.ellipse((x-12,y-12,x+12,y+12),outline=color,fill="#FFFFFF",width=6)
        seg=(xR-xL)/5
        for idx,(name,range_txt) in enumerate(zip(LEVELS,bands)):
            l=round(xL+idx*seg); r=round(xL+(idx+1)*seg)-5
            bb,ff=colors[name]
            draw.rounded_rectangle((l,top+345,r,top+396),radius=9,fill=bb,
                                   outline=ff if name==bucket else None,
                                   width=5 if name==bucket else 1)
            draw.text((l+9,top+356),name+" "+range_txt,font=bold(21),fill=ff)
        draw.text((89,top+407),f"{last_date.year}년 1월~최신 공식 공표일 {len(hist)}개 · 위험 구간은 별도 기준",
                  font=font(20),fill=gray)
    panel(523,"cp_cd","① CP–CD 금리차 (bp)",cp,d["cp"][0],"#C56A19",
          ["30미만","30~50","50~70","70~100","100이상"])
    panel(977,"credit","② AA- 회사채 금리차 (bp)",aa,d["aa"][0],"#226BB2",
          ["70미만","70~80","80~90","90~120","120이상"])
    draw.rounded_rectangle((61,1437,1380,1555),radius=18,fill="#E7EDF5")
    draw.text((90,1448),
              f"5영업일: 단기 {d['cp'][0]} ({signed(d['cp_delta'])}bp) · "
              f"회사채 {d['aa'][0]} ({signed(d['aa_delta'])}bp)",
              font=bold(28),fill=navy)
    rates=latest["rates"]
    draw.text((90,1487),f"실제 금리(연%): CP {rates['cp']:.3f} · CD {rates['cd']:.3f} · AA- {rates['corp']:.3f} · 국고채 {rates['gov']:.3f}",
              font=font(25),fill=navy)
    draw.text((90,1521),"위험 단계는 자체 감시 기준이며 금융당국 공식 위기등급이 아님",
              font=font(21),fill=gray)
    path=pathlib.Path(target)
    path.parent.mkdir(parents=True,exist_ok=True)
    pic.save(path,format="PNG",optimize=True)
    if not 100<path.stat().st_size<=9_000_000:
        raise ValueError("차트 이미지 크기 이상")
    return path

def render(rows,decision,now,sample=False,daily=False):
    if len(rows)<7: raise ValueError("원문 통계가 7공표일 미만이라 메시지 생성 불가")
    latest,prev,week=rows[-1],rows[-2],rows[-6]
    measured=LEVELS[latest["rank"]]
    applied=LEVELS[decision["rank"]]
    d=direction_overview(rows)
    cp_bucket,cp_band=spread_bucket("cp_cd",latest["cp_cd"])
    aa_bucket,aa_band=spread_bucket("credit",latest["credit"])
    date=dt.datetime.strptime(latest["date"],"%Y%m%d").strftime("%Y-%m-%d")
    diff1=lambda key:latest[key]-prev[key]
    diff5=lambda key:latest[key]-week[key]
    rate_delta=lambda key,past:(latest["rates"][key]-past["rates"][key])*100
    lines=[]
    if sample: lines.append("<b>[양식 검증 · 새 경보가 아닙니다]</b>")
    lines += [
        f"<b>국내 신용금리 {'일일 보고' if daily else '경보'} | {applied}</b>",
        f"<b>5영업일 방향: {d['summary']}</b>",
        f"전일: CP–CD {signed(diff1('cp_cd'))}bp {day_word(diff1('cp_cd'))} / "
        f"AA-금리차 {signed(diff1('credit'))}bp {day_word(diff1('credit'))}",
        f"공식 기준일 {date} · 확대=상대 조달부담 증가",
    ]
    if applied!=measured:
        lines.append(f"실측 {measured} / 경보 {applied}(회복 연속 확인 중)")
    if decision["transition"]!="유지":
        lines.append(f"단계 판정: {html.escape(decision['transition'])}")
    lines += [
        "",
        "<b>① 핵심 신용스프레드</b>",
        "CP(기업어음: 기업의 단기 자금조달)",
        "CD(양도성예금증서: 은행의 단기 자금조달)",
        f"CP–CD <b>{latest['cp_cd']:.1f}bp</b> [{cp_bucket}: {cp_band}] {d['cp'][1]} {d['cp'][2]}",
        f"  전일 {signed(diff1('cp_cd'))} / 5일 {signed(diff5('cp_cd'))}bp",
        f"AA- 회사채–국고채 <b>{latest['credit']:.1f}bp</b> [{aa_bucket}: {aa_band}] {d['aa'][1]} {d['aa'][2]}",
        f"  전일 {signed(diff1('credit'))} / 5일 {signed(diff5('credit'))}bp",
        "CP–CD 구간(bp): "+spread_legend("cp_cd"),
        "AA- 구간(bp): "+spread_legend("credit"),
        "<b>② 실제 금리 (연% · 전일/5일 변화)</b>",
    ]
    for kind,short in (("cp","CP 91일"),("cd","CD 91일"),
                       ("corp","회사채 AA- 3년"),("gov","국고채 3년")):
        lines.append(f"{short} {latest['rates'][kind]:.3f}% | "
                     f"{signed(rate_delta(kind,prev))}/{signed(rate_delta(kind,week))}bp")
    lines += [
        "<b>③ 다음 경계</b>",
        next_boundary(latest)
    ]
    if decision["rank"]>0:
        t=decision["rank"]-1
        cp_cap,aa_cap,n=DOWN[t]
        streak,_=recovery_streak(rows,t)
        lines.append(f"하향: CP–CD {cp_cap:.0f}bp 미만 + AA- {aa_cap:.0f}bp 미만")
        lines.append(f"  두 조건 동시 {n}영업일 연속 (현재 {streak}/{n})")
    if decision["events"]:
        lines.append("추가 신호: "+"; ".join(html.escape(x) for x in decision["events"]))
    if d["cp"][0]=="악화" and d["aa"][0]=="보합":
        reading="단기 기업자금 압력 상승, AA- 회사채 전반 확산은 아직 확인되지 않음"
    elif d["cp"][0]=="악화" and d["aa"][0]=="악화":
        reading="단기·회사채 신용위험 프리미엄 동반 확대"
    elif d["cp"][0]=="개선" and d["aa"][0]=="개선":
        reading="두 시장의 신용위험 프리미엄 동반 축소"
    elif d["cp"][0]=="보합" and d["aa"][0]=="보합":
        reading="두 스프레드 모두 최근 5영업일 거의 보합"
    else:
        reading=f"단기는 {d['cp'][0]}, 회사채는 {d['aa'][0]}: 부문별 방향이 다름"
    lines += [
        "<b>해석:</b> "+reading,
        "방향은 5일 변화 ±2bp 기준; 단계는 자체 감시 기준(공식 위기등급 아님)",
        f"한국은행 ECOS {TABLE} · 조회 {now:%m/%d %H:%M} KST",
        SOURCE,
    ]
    message="\n".join(lines)
    # 텔레그램 한 메시지에 원문 그대로 표시해야 하므로 초과 시 잘라 보내지 않는다.
    if len(message)>MAX_MESSAGE_CHARS or len(html.unescape(re.sub(r"</?b>","",message)))>MAX_MESSAGE_CHARS:
        raise ValueError("알림 최대 표시길이 초과: 임의 잘라내기 금지")
    return message

def telegram_plaintext(message):
    """허용된 <b> 태그만 사용하고 수신 확인 시 원문 전부를 대조한다."""
    if re.search(r"<(?!/?b>)[^>]*>",message):
        raise ValueError("텔레그램 미허용 HTML 태그")
    return html.unescape(re.sub(r"</?b>","",message))

def telegram(url,params=None,photo=None):
    """1개의 sendPhoto 응답으로 이미지와 한국어 설명을 동시에 확인."""
    if photo is None:
        req=urllib.request.Request(url,method="POST" if params else "GET",
             data=urllib.parse.urlencode(params).encode() if params else None)
    else:
        if not isinstance(photo,bytes) or not photo.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("PNG가 아닌 파일은 사진으로 전송할 수 없음")
        boundary="----CreditWatch"+os.urandom(12).hex()
        chunks=[]
        for key,value in (params or {}).items():
            chunks.append((f'--{boundary}\r\n'
                           f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                           f'{value}\r\n').encode("utf-8"))
        chunks.append((f'--{boundary}\r\n'
                       'Content-Disposition: form-data; name="photo"; filename="credit_spread.png"\r\n'
                       'Content-Type: image/png\r\n\r\n').encode("utf-8"))
        chunks.append(photo)
        chunks.append(("\r\n--"+boundary+"--\r\n").encode("utf-8"))
        req=urllib.request.Request(
            url,method="POST",data=b"".join(chunks),
            headers={"Content-Type":"multipart/form-data; boundary="+boundary})
    try:
        with urllib.request.urlopen(req,timeout=35) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        # 명시적인 Bot API 거절만 안전한 재시도 대상으로 분류. 5xx/시간초과는 미확인.
        if photo is not None and exc.code in (400,401,403,404,409,429):
            try: body=json.loads(exc.read().decode("utf-8"))
            except Exception: body={}
            if isinstance(body,dict) and body.get("ok") is False and body.get("error_code")==exc.code:
                raise TelegramRejected(f"Telegram 명시적 요청 거절 HTTP {exc.code}") from None
        raise RuntimeError(f"Telegram HTTP {exc.code} (응답 미확인·인증정보 비공개)") from None
    except (urllib.error.URLError,TimeoutError,ConnectionError,ValueError) as exc:
        raise RuntimeError("Telegram 연결/응답 미확인: "+type(exc).__name__) from None

def verify_telegram_route():
    """실제 메시지를 보내지 않고 현재 봇·수신대화방 권한을 재확인한다."""
    token=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
    chat=os.environ.get("TELEGRAM_CHAT_ID","").strip()
    if not token or not chat: raise RuntimeError("텔레그램 봇·수신 대화방 인증정보 누락")
    who=telegram(f"https://api.telegram.org/bot{token}/getMe")
    got=str((who.get("result") or {}).get("username") or "")
    if who.get("ok") is not True or got.lower()!=BOT.lower():
        raise RuntimeError("예상 텔레그램 봇과 현재 인증계정 불일치")
    response=telegram(f"https://api.telegram.org/bot{token}/getChat",{"chat_id":chat})
    target=response.get("result") or {}
    if response.get("ok") is not True or not target.get("id"):
        raise RuntimeError("Telegram getChat으로 수신 대화방 접근 확인 실패")
    if re.fullmatch(r"-?\d+",chat) and str(target.get("id"))!=chat:
        raise RuntimeError("Telegram 수신 대화방 ID 불일치")
    print(f"telegram_route_verified=true bot=@{got} destination_accessible=true no_message_sent=true")

def send(now,require_reservation=True):
    token=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
    chat=os.environ.get("TELEGRAM_CHAT_ID","").strip()
    sample=os.environ.get("FORMAT_SAMPLE_SEND","").strip().lower()=="true"
    if not ALERT.exists() or (not sample and not PENDING.exists()):
        raise RuntimeError("검증된 신규 경보 또는 정기 보고 없음")
    pending=None
    if not sample:
        pending=json.loads(PENDING.read_text(encoding="utf-8"))
        if pending.get("_pending_message_kind") not in ("alert","daily"):
            raise RuntimeError("검증된 보고 종류 없음: Telegram 전송 중단")
        if not isinstance(pending.get("_pending_daily_due"),bool):
            raise RuntimeError("정기 보고 중복 방지 상태 누락")
        if pending.get("last_sent_kst_date")!=delivery_kst_date(now):
            raise RuntimeError("자정 경과로 발송 예정일 변경: 재조회 후 재판정 필요")
        if not report_delivery_window(now):
            raise RuntimeError("한국시간 07:00~17:59 보고·당일 복구 시간대 아님: 전송 차단")
    message,photo,hashes=message_hashes()
    reserved=None
    if not sample and require_reservation:
        reserved,_=checked_reservation(now,pending,hashes)
    # 이 블록은 sendPhoto 요청 전임이 확실하므로 실패 시 재시도 가능.
    try:
        if not token or not chat: raise RuntimeError("기존 GLOBAL_RATES 텔레그램 보안 설정 누락")
        who=telegram(f"https://api.telegram.org/bot{token}/getMe")
        got=str((who.get("result") or {}).get("username") or "")
        if who.get("ok") is not True or got.lower()!=BOT.lower():
            raise RuntimeError("잘못된 텔레그램 봇")
        if re.fullmatch(r"-?\d+",chat):
            expected_chat_id=int(chat)
        elif chat.startswith("@"):
            response=telegram(f"https://api.telegram.org/bot{token}/getChat",{"chat_id":chat})
            target=response.get("result") or {}
            if response.get("ok") is not True or not isinstance(target.get("id"),int) or str(target.get("username","")).lower()!=chat[1:].lower():
                raise RuntimeError("Telegram 사용자명 수신처 검증 실패")
            expected_chat_id=target["id"]
        else:
            raise RuntimeError("Telegram 수신처 형식 미지원")
        expected_text=telegram_plaintext(message)
    except Exception as exc:
        if reserved is not None:
            write_delivery_resolution(reserved,now,"rejected","before_send_"+type(exc).__name__)
        raise RuntimeError("Telegram 실제 송신 전 검증 실패: "+type(exc).__name__) from None
    try:
        reply=telegram(f"https://api.telegram.org/bot{token}/sendPhoto",
                       {"chat_id":chat,"caption":message,"parse_mode":"HTML",
                        "show_caption_above_media":"true"},photo=photo)
        if isinstance(reply,dict) and reply.get("ok") is False and reply.get("error_code") in (400,401,403,404,409,429):
            raise TelegramRejected("Telegram 명시적 요청 거절")
    except TelegramRejected:
        if reserved is not None:
            write_delivery_resolution(reserved,now,"rejected","telegram_explicit_rejection")
        raise
    except Exception:
        # 요청이 서버에 도달했는지 모른다. 성공 상태를 갱신하지 않고 예약을 보존.
        raise RuntimeError("Telegram 전송 결과 미확인: 자동 재전송 차단") from None
    if not isinstance(reply,dict): raise RuntimeError("Telegram 전송 결과 미확인: 응답 형식 오류")
    obj=reply.get("result") or {}
    mid=obj.get("message_id")
    if reply.get("ok") is not True or not isinstance(mid,int) or mid<1:
        raise RuntimeError("Telegram 사진 메시지 수신 확인 실패")
    if obj.get("caption")!=expected_text:
        raise RuntimeError("Telegram 사진 설명 원문과 응답 불일치")
    if not isinstance(obj.get("photo"),list) or not any(
            isinstance(p,dict) and p.get("file_id") for p in obj["photo"]):
        raise RuntimeError("Telegram 사진 실제 첨부 확인 실패")
    if (obj.get("chat") or {}).get("id")!=expected_chat_id:
        raise RuntimeError("Telegram 사진 수신 대화방 불일치")
    receipt={"status":"confirmed","bot_username":got,"message_id":mid,
             "delivered_at_kst":now.isoformat(timespec="seconds"),
             **hashes,"photo_verified":True,"chat_match_verified":True,
             **run_identity()}
    # 서버 시각이 제공되면 별도로 기록한다. 식별값 원문은 보관하지 않음.
    if isinstance(obj.get("date"),int):
        receipt["telegram_server_date_kst"]=dt.datetime.fromtimestamp(obj["date"],ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    if not sample:
        kind=pending.pop("_pending_message_kind")
        daily_due=pending.pop("_pending_daily_due")
        pending.pop("_pending_official_date",None)
        pending.pop("_pending_base_digest",None)
        pending.pop("_pending_policy_ids",None)
        pending["last_delivery_receipt"]=receipt
        if kind=="alert": pending["delivery_receipt"]=receipt
        if daily_due: pending["last_daily_report_receipt"]=receipt
        if reserved is not None:
            pending=write_delivery_resolution(reserved,now,"confirmed",receipt=receipt,pending=pending)
        PENDING.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    ACK.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(f"telegram_delivery_confirmed=true full_text_verified=true chat_match_verified=true sample={sample} bot=@{got} message_id={mid}")

# 금융위 공식 정책 감시: 기존 금리 보고에 합치되 발송 성공 기록과 별도 식별.
# 정책브리핑 RSS는 2026-07-01 중단되어 공개 HTML 목록과 원문을 사용.
POLICY_PORTAL="https://www.korea.kr/briefing/pressReleaseList.do?pWiseMinistry=ministryNews&repCode=C00003&repCodeType=%EC%A0%95%EB%B6%80%EB%B6%80%EC%B2%98"
POLICY_FSC="https://www.fsc.go.kr/no010101"
POLICY_START=dt.date(2026,12,2)
POLICY_LOOKBACK=14
POLICY_MAX_REPORT=4
POLICY_HOSTS={"www.fsc.go.kr","fsc.go.kr","www.korea.kr","m.korea.kr","korea.kr"}
POLICY_CREDIT=re.compile(r"채권\s*[·ㆍ⋅∙/·]?\s*자금시장|채권시장|단기자금시장|단기금융시장|시장\s*안정\s*(?:프로그램|조치|펀드)|채안펀드|회사채|기업어음|전자단기사채|CP\s*(?:매입|시장|차환)|부동산\s*(?:프로젝트\s*금융|PF)|PF\s*(?:ABCP|대출|지원|부실)|신용\s*스프레드|신용경색|차환\s*(?:부담|위험)|유동성\s*(?:공급|지원|위험|경색)|금융시장\s*(?:상황\s*)?(?:안정|점검)|금융안정회의|거시경제\s*금융회의|P[- ]?CBO|ABCP|유동화증권|증권사\s*유동성")
POLICY_ACTION=re.compile(r"안정|지원|점검|매입|연장|확대|축소|종료|만기|차환|부실|연체|경색|유동성|대응|보증|공급|한도|집행|발행|조성|개선|위험|인상|인하|운영")
POLICY_AMOUNT=re.compile(r"\d[\d,.]*\s*(?:조\s*(?:원|\d[\d,.]*\s*억\s*원)|억\s*원|bp|%포인트|%|배)")
POLICY_DATE=re.compile(r"(?<!\d)(20\d{2})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})(?!\d)")
# 2026-12-02 누락분은 공식 보도자료 검색 본문과 별도 보도로 확인한
# 복구 스냅샷. 새로 수집한 자료와 혼동하지 않으며 원문을 다시 조회한다.
POLICY_BACKFILL={
 "date":"2026-12-02",
 "title":"채권·자금시장 안정프로그램 관련 관계기관 회의 개최",
 "url":"https://www.korea.kr/briefing/pressReleaseView.do?newsId=156791893",
 "facts":[
    "2027년 연장 결정: 기존 채권·자금시장 안정프로그램 37.6조원, 부동산 PF 관련 지원 67.1조원(합계 104.7조원; 신규 전액 투입 아님).",
    "실제 회사채·CP·전자단기사채 매입: 2023년 10.7조원, 2024년 9.1조원, 2025년 12.5조원, 2026년 1~11월 약 20.0조원.",
    "3월 이후 실제 매입 17.9조원(올해 1~11월 매입액의 89.5%); 금융위 발표 월평균 약 1.7조원, 2023~2025년 약 0.9조원.",
    "2025년 말→2026년 11월 말: 국고채 3년 2.953%→3.674%, AA- 회사채 3년 3.476%→4.334%, 신용스프레드 52.3→66.0bp.",
    "필요시 지원 규모·매입 대상 확대 준비 요청; 추가 확대액 미확정. 연말 유동성 축소·차환 부담을 경계."
 ],
 "verification":"공식 금융위 자료 검색 본문·연합인포맥스 대조(12/3 확인); 자동 원문 재조회 실패 시에만 복구 스냅샷 사용",
 "context":"정책 매입은 신용경색 완충 요인이나 시장금리 상승과 차환 위험은 남아 있음."
}

def policy_key(date,title):
    # 동일 정부 발표의 원본과 정책브리핑 전재본을 날짜+제목으로 통합.
    normalized=re.sub(r"[\W_]+","",title,flags=re.UNICODE)
    return hashlib.sha256((date+"|"+normalized).encode()).hexdigest()[:24]

def policy_date(text):
    found=[]
    for m in POLICY_DATE.finditer(text or ""):
        try: found.append(dt.date(*map(int,m.groups())))
        except ValueError: continue
    return found

def policy_link(base,href):
    url=urllib.parse.urljoin(base,href or "")
    p=urllib.parse.urlsplit(url)
    if p.scheme!="https" or p.hostname not in POLICY_HOSTS: return None
    if p.hostname in ("fsc.go.kr","www.fsc.go.kr"):
        m=re.fullmatch(r"/no01010[12]/(\d+)",p.path.rstrip("/"))
        if m: return "https://www.fsc.go.kr"+p.path.rstrip("/")
    else:
        ident=urllib.parse.parse_qs(p.query).get("newsId",[""])[0]
        if p.path.endswith("/pressReleaseView.do") and re.fullmatch(r"\d+",ident):
            return "https://www.korea.kr/briefing/pressReleaseView.do?newsId="+ident
    return None

class CreditPolicyHTML(HTMLParser):
    """공개 HTML 링크/문단을 읽으며 스크립트와 외부 지시문을 실행하지 않는다."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]; self.links=[]; self.anchor=None; self.skip=0
        self.headings=[]; self.heading=None; self.meta={}
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag in ("script","style","noscript"): self.skip+=1
        if self.skip: return
        if tag in ("p","div","li","tr","br","h1","h2","h3","h4","article","section"):
            self.parts.append("\n")
        if tag=="meta":
            k=a.get("property") or a.get("name")
            if k and a.get("content"): self.meta[k]=a["content"]
        if tag=="a":
            self.anchor={"href":a.get("href",""),"onclick":a.get("onclick",""),"parts":[],"start":len(self.parts)}
        if tag in ("h1","h2","h3","h4"):
            self.heading=[]
    def handle_endtag(self,tag):
        if tag in ("script","style","noscript"):
            self.skip=max(0,self.skip-1); return
        if self.skip: return
        if tag in ("h1","h2","h3","h4") and self.heading is not None:
            v=" ".join(" ".join(self.heading).split())
            if v: self.headings.append(v)
            self.heading=None
        if tag=="a" and self.anchor is not None:
            self.anchor["end"]=len(self.parts)
            self.anchor["text"]=" ".join(" ".join(self.anchor.pop("parts")).split())
            self.links.append(self.anchor);self.anchor=None
        if tag in ("p","div","li","tr","h1","h2","h3","h4","article","section"):
            self.parts.append("\n")
    def handle_data(self,data):
        if self.skip: return
        if data.strip():
            self.parts.append(data+" ")
            if self.anchor is not None:self.anchor["parts"].append(data)
            if self.heading is not None:self.heading.append(data)
    def body(self):
        return "\n".join(" ".join(x.split()) for x in "".join(self.parts).splitlines() if x.strip())

def policy_fetch(url):
    if urllib.parse.urlsplit(url).hostname not in POLICY_HOSTS: raise ValueError("허용되지 않은 정책 원천")
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0 (compatible; KoreaCreditWatch/1.0)","Accept":"text/html,application/xhtml+xml","Cache-Control":"no-cache"})
    with urllib.request.urlopen(req,timeout=12) as response:
        if urllib.parse.urlsplit(response.geturl()).hostname not in POLICY_HOSTS:
            raise ValueError("공식 원천 외 이동 차단")
        raw=response.read(3_000_001)
        if len(raw)>3_000_000: raise ValueError("정책 페이지 크기 제한 초과")
        charset=response.headers.get_content_charset() or "utf-8"
    result=CreditPolicyHTML();result.feed(raw.decode(charset,errors="replace"));return result

def policy_index(parser,base):
    result={}
    for i,a in enumerate(parser.links):
        url=policy_link(base,a["href"])
        if not url:
            # 외부 링크를 공식 링크로 바꾸지 않는다. 포털 자체의 JS/onclick만 복원.
            href=a["href"].strip()
            basehost=urllib.parse.urlsplit(base).hostname
            if basehost in ("www.korea.kr","m.korea.kr","korea.kr") and (not href or href.startswith("#") or href.lower().startswith("javascript:")):
                script=a.get("onclick","")+" "+href
                m=re.search(r"newsId\s*[=:]\s*['\"]?(\d+)",script)
                if m and "pressRelease" in script and not re.search(r"https?://",script,re.I):
                    url=policy_link(base,"/briefing/pressReleaseView.do?newsId="+m.group(1))
        if not url or not a["text"]:continue
        end=next((x["start"] for x in parser.links[i+1:] if policy_link(base,x["href"])),min(len(parser.parts),a["end"]+80))
        own=policy_date(a["text"])
        near=policy_date("".join(parser.parts[a["end"]:end]))
        day=(own[-1] if own else (near[-1] if near else None))
        title=a["text"]
        # 정책브리핑은 앵커에 제목+요약+일자가 함께 들어갈 수 있음.
        title=re.split(r"\s+(?:금융위원회\s*[\(（]|금융위원회는|금융위원회\s+는|금융위원회\s+와|20\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2})",title,maxsplit=1)[0]
        title=re.sub(r"^\s*[\d]+\s+","",title).strip()
        if len(title)>180:title=title[:180].strip()
        item={"url":url,"title":title,"hint":day.isoformat() if day else None,
              "candidate":bool(POLICY_CREDIT.search(a["text"]) and POLICY_ACTION.search(a["text"]))}
        prior=result.get(url)
        if not prior or (item["candidate"] and not prior["candidate"]) or (item["hint"] and not prior["hint"]):
            result[url]=item
    if not result: raise ValueError("공식 정책 목록 링크 없음/HTML 구조 변경")
    return list(result.values())

# 수치가 있는 독립 정책 항목을 제목·인용·반복 문장보다 먼저 보존.
POLICY_QUANT=re.compile(r"\d[\d,.]*\s*(?:조\s*(?:원|\d[\d,.]*\s*억\s*원)|억\s*원|만\s*원|원|%포인트|%|bp|개\s*(?:사|증권사|기관|업체)?|개월|건|배)")
POLICY_CORE=re.compile(r"유동성|증권사|종투사|파생결합증권|중소형사|유출률|우발채무|채무보증|대출|출자|담보|할인율|비율|규제|적용|시행|고시|의결|약정|차환|매입|금리|지원|한도|보증|발행|집행|만기|정정")

def policy_display_text(value):
    # 나눔 글꼴에서 깨지는 반각·장식 인용부호를 일반 문자로 변환.
    return " ".join(str(value).translate(str.maketrans({
        "｢":'"',"｣":'"',"「":'"',"」":'"',"『":'"',"』":'"',"“":'"',"”":'"',
        "‘":"'","’":"'","➀":"1)","➁":"2)","➂":"3)","➃":"4)",
        "\u00a0":" ","\u202f":" ","\u200b":None,"\ufeff":None
    })).split())

def policy_facts(text,title=""):
    numeric=[]; other=[]
    title_key=re.sub(r"[\W_]+","",title,flags=re.UNICODE)
    for line in text.splitlines():
        # 원문 문장·표 행 순서를 유지하며 개별 수치에 연결된 대상을 보존.
        for part in re.split(r"(?<=[다함됨임음])\.\s+|(?=\s*[\u25a0\u25c6\u25b8]\s)",line):
            raw=part.strip()
            if raw.startswith(("※","첨부파일","담당부서","문의:")):continue
            t=policy_display_text(raw)
            key=re.sub(r"[\W_]+","",t,flags=re.UNICODE)
            if len(t)<14 or not key or key==title_key:continue
            quant=bool(POLICY_QUANT.search(t))
            relevant=bool(POLICY_CREDIT.search(t) or POLICY_CORE.search(t))
            schedule=bool(re.search(r"(?:시행|적용|고시|상향|하향|연장|만기).{0,70}(?:\d{2,4}년|\d{1,2}월|\d{1,2}일)|(?:\d{2,4}년|\d{1,2}월|\d{1,2}일).{0,90}(?:시행|적용|고시|상향|하향|연장|만기)",t))
            # 숫자만 포함한 표 행(연도와 규제비율 등)도 수집.
            if quant and (relevant or re.search(r"\d{2,4}년|\d{2}\.\d{1,2}\.",t) or "→" in t) or schedule:
                bucket=numeric
            elif POLICY_CREDIT.search(t) and POLICY_ACTION.search(t):
                bucket=other
            else:continue
            if len(t)>1800:
                # 과도한 페이지 합침은 원문 확인이 필요한 것으로 표시; 수치를 조용히 잘라내지 않는다.
                bucket.append((key,"원문 수치 문단이 길어 자동 추출 일부 미확인: "+t[:900]))
                continue
            if any(key==k or (len(key)>24 and key in k) for k,_ in numeric+other):continue
            # 더 완전한 후속 문장은 짧은 중복보다 우선.
            numeric[:]=[(k,v) for k,v in numeric if not (len(k)>24 and k in key)]
            other[:]=[(k,v) for k,v in other if not (len(k)>24 and k in key)]
            bucket.append((key,t))
    # 숫자가 없는 설명은 결정·시행 문장을 우선하고 반복적 배경은 최대 3문장.
    priority=lambda item: (not bool(re.search(r"결정|의결|도입|시행|확대|연장|당부|요청",item[1])))
    chosen=[v for _,v in numeric]
    chosen += [v for _,v in sorted(other,key=priority)[:3]]
    # 비정상적으로 긴 자료가 메시지 한 장을 초과할 수 있으므로 누락을 명시.
    if len(chosen)>20:
        return chosen[:19]+[f"추가 정책 핵심 문장 {len(chosen)-19}건: 원문 확인 필요(자동 추출 분량 제한)."]
    return chosen

def policy_detail(entry,now,parser=None,allow_historical=False):
    parser=parser or policy_fetch(entry["url"])
    body=parser.body()
    if len(body)<350:raise ValueError("공식 원문 본문 부족")
    title=entry["title"]
    for candidate in parser.headings+[parser.meta.get("og:title","")]:
        if candidate and POLICY_CREDIT.search(candidate) and POLICY_ACTION.search(candidate) and 8<len(candidate)<190:
            title=re.split(r"\s+[-|]\s+(?:보도자료|브리핑룸|금융위원회|대한민국 정책브리핑)",candidate)[0].strip();break
    # 원문 제목 인근의 실제 공표일을 우선. 기사 내 과거/미래 날짜를 공표일로 오인하지 않는다.
    idx=body.find(title)
    if idx<0:
        idx=body.find(entry["title"])
    if idx<0:
        m=POLICY_CREDIT.search(body);idx=m.start() if m else -1
    if idx<0:raise ValueError("원문에서 신용시장 주제 확인 실패")
    content=body[idx:]
    content=re.split(r"이 자료는 금융위원회의 보도자료|콘텐츠 내용에 만족|정책 NOW|공공누리 제1유형",content,maxsplit=1)[0]
    meta_date=policy_date(parser.meta.get("article:published_time",""))
    prefix_date=policy_date(content[:350])
    hint=entry.get("hint")
    day=meta_date[0] if meta_date else (prefix_date[0] if prefix_date else (dt.date.fromisoformat(hint) if hint else None))
    if hint and day and day.isoformat()!=hint:
        raise ValueError("공식 목록과 원문 공표일 불일치")
    if day is None:raise ValueError("공식 자료 공표일 미확인")
    current=now.astimezone(ZoneInfo("Asia/Seoul")).date()
    if not ((allow_historical and POLICY_START<=day<=current) or max(POLICY_START,current-dt.timedelta(days=POLICY_LOOKBACK))<=day<=current):return None
    if not POLICY_CREDIT.search(content) or not POLICY_ACTION.search(content):return None
    # 포털의 경우 금융위 전재 자료인지 확인. 공식 FSC 호스트는 기관 자체.
    if "korea.kr" in urllib.parse.urlsplit(entry["url"]).hostname and "금융위원회" not in content[:1200]:
        raise ValueError("금융위 공식 전재 여부 미확인")
    facts=policy_facts(content,title)
    if not facts:raise ValueError("정책 핵심 문장 추출 실패")
    out={"date":day.isoformat(),"title":title,"url":entry["url"],"facts":facts,
         "verification":"공식 보도자료 본문 직접 조회",
         "context":"신용시장 정책 변화는 금리차·조달비용·차환 위험과 별도로 판단."}
    out["id"]=policy_key(out["date"],out["title"])
    return out

# 12/18 실제 발송본에서 빠진 12/16 정책 핵심 수치만 별도의 정정 ID로 1회 복구.
# 원래 발송·중복방지 기록은 보존하고, 공식 본문 재확인에 실패하면 정정 발송 금지.
LIQUIDITY_CORRECTION_DATE="2026-12-16"
LIQUIDITY_CORRECTION_TITLE="증권사 유동성 관리 강화를 위한 금융투자업규정 개정안 의결"
LIQUIDITY_CORRECTION_URLS=("https://www.fsc.go.kr/no010101/88378",
    "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156794092")

def liquidity_correction(now,reported,held):
    original=policy_key(LIQUIDITY_CORRECTION_DATE,LIQUIDITY_CORRECTION_TITLE)
    correction_id=policy_key(LIQUIDITY_CORRECTION_DATE,LIQUIDITY_CORRECTION_TITLE+"수치보완20261218")
    if original not in reported or correction_id in reported or correction_id in held:return None
    if reported[original].get("date")!=LIQUIDITY_CORRECTION_DATE:return None
    for url in LIQUIDITY_CORRECTION_URLS:
        try:
            parser=policy_fetch(url)
            event=policy_detail({"title":LIQUIDITY_CORRECTION_TITLE,"url":url,
                                 "hint":LIQUIDITY_CORRECTION_DATE},now,parser,allow_historical=True)
            if not event or event["id"]!=original:continue
            body=re.sub(r"\s+","",policy_display_text(parser.body()))
            # 핵심 수치가 공식 본문에서 다시 확인된 경우에만 보완 요약 사용.
            checks=(r"49개(?:사|증권사)",r"종투사.{0,180}?85%.{0,100}?95%.{0,100}?100%",
                    r"중소형사.{0,180}?75%.{0,100}?85%.{0,100}?90%.{0,100}?95%.{0,100}?100%",
                    r"100%.{0,180}?50%",r"15%.{0,120}?8%",
                    r"(?:2027|27)[.년]1[.월]1(?:[.일]|부터)")
            if not all(re.search(pattern,body) for pattern in checks):continue
            return {"id":correction_id,"date":LIQUIDITY_CORRECTION_DATE,
                    "title":LIQUIDITY_CORRECTION_TITLE+" [12/18 보고 수치 보완]","url":url,
                    "facts":[
                        "유동성 규제 적용 대상: 종투사 10개사 및 파생결합증권 발행사 13개사(총 23개사)에서 전체 49개사로 확대.",
                        "1개월·3개월 유동성비율 각각 100% 이상 유지. 신조정유동성비율은 자산 할인율 및 우발채무를 반영.",
                        "기존 규제 대상 신조정유동성비율: 2027년 85% → 2028년 95% → 2029년 100%.",
                        "신규 중소형사: 2027년 75% → 2028년 85% → 2029년 90% → 2030년 95% → 2031년 100%.",
                        "대출·출자약정 유동부채 가산 유출률: 예고안 100% → 최종 50%.",
                        "증권대차 담보제공증권 회사별 유출률 하한: 예고안 15% → 최종 8%.",
                        "2026년 12월 16일 의결, 고시를 거쳐 2027년 1월 1일부터 시행."
                    ],"verification":"공식 보도자료 본문 핵심 수치 재확인 · 기존 보고의 누락 보완(새 정책 발표 아님)",
                    "context":"유동성 대응력 강화가 목적이며, 증권사 채권 수요·자금조달 부담은 단계적 시행과 완화 조건에 따라 달라질 수 있음."}
        except Exception:
            continue
    raise ValueError("12/16 정책 정정 핵심 수치 원문 재확인 미완료")


def policy_scan_index(kind,now):
    current=now.astimezone(ZoneInfo("Asia/Seoul")).date()
    lower=max(POLICY_START,current-dt.timedelta(days=POLICY_LOOKBACK))
    found={}; observed=[]; failures=[]; reached_boundary=False
    # 날짜 필터가 있는 FSC 목록과 독립적으로 유지되는 정부 포털 목록을 병행.
    # 동일 페이지 반복·오래된 캐시·부분 수집을 신규 발표 없음으로 처리하지 않음.
    for page in range(1,5):
        if kind=="fsc":
            query=urllib.parse.urlencode({"curPage":page,"srchBeginDt":lower.isoformat(),"srchEndDt":current.isoformat(),"srchKey":"all","srchText":""})
            url=POLICY_FSC+"?"+query
        else:
            url=POLICY_PORTAL+"&pageIndex="+str(page)
        try: entries=policy_index(policy_fetch(url),url)
        except Exception as exc:
            failures.append(type(exc).__name__);break
        new=[e for e in entries if e["url"] not in found]
        if not new:failures.append("repeated_page");break
        for e in new:
            found[e["url"]]=e
            if e["hint"]:
                observed.append(dt.date.fromisoformat(e["hint"]))
        page_days=[dt.date.fromisoformat(e["hint"]) for e in entries if e["hint"]]
        if page_days and min(page_days)<lower:
            reached_boundary=True;break
        if len(entries)<8:
            reached_boundary=True;break
    if not reached_boundary:failures.append("listing_coverage_partial")
    if not observed or max(observed)<current-dt.timedelta(days=5):
        failures.append("listing_freshness_unverified")
    return list(found.values()),failures

def policy_events(now,state):
    current=now.astimezone(ZoneInfo("Asia/Seoul")).date()
    lower=max(POLICY_START,current-dt.timedelta(days=POLICY_LOOKBACK))
    reported=state.get("policy_reported",{})
    if not isinstance(reported,dict):raise ValueError("정책 발송 기록 형식 이상")
    held=set()
    for entry in delivery_attempts(state).values():
        if entry["status"]=="unconfirmed":held.update(entry.get("policy_ids",[]))
    errors=[]; candidates={}; scanned={}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures={k:pool.submit(policy_scan_index,k,now) for k in ("fsc","portal")}
        for k,future in futures.items():
            try: entries,issues=future.result()
            except Exception as exc: entries,issues=[],[type(exc).__name__]
            scanned[k]=len(entries)
            errors.extend(k+":"+issue for issue in issues)
            for e in entries:
                if e["candidate"] and (not e["hint"] or lower.isoformat()<=e["hint"]<=current.isoformat()):
                    known=policy_key(e["hint"],e["title"]) if e["hint"] else ""
                    if known not in reported and known not in held:
                        candidates[e["url"]]=e
    back=dict(POLICY_BACKFILL)
    back["id"]=policy_key(back["date"],back["title"])
    # 12/2 누락분은 실제 원문을 우선 재조회하며, 실패 시 확인된 기존 복구 스냅샷 사용.
    if lower.isoformat()<=back["date"]<=current.isoformat() and back["id"] not in reported and back["id"] not in held:
        candidates[back["url"]]={"url":back["url"],"title":back["title"],"hint":back["date"],"candidate":True}
    output={}
    # 1회 보고에는 최대 4개 새 정책. 오래된 미발송분을 먼저 처리하고 나머지는 후속 보고.
    order=sorted(candidates.values(),key=lambda e:(e.get("hint") or lower.isoformat(),e["url"]))
    # 목록이 많으면 명시적인 부분조회 상태를 남긴다.
    if len(order)>16:errors.append("candidate_limit")
    order=order[:16]
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures=[(e,pool.submit(policy_detail,e,now)) for e in order]
        for e,future in futures:
            try: event=future.result()
            except Exception as exc:
                errors.append("detail:"+type(exc).__name__)
                continue
            if event is None:continue
            ident=event["id"]
            if event["date"]==back["date"] and "채권자금시장안정프로그램" in re.sub(r"\W","",event["title"]):
                ident=back["id"];event["id"]=ident
                # 검증된 누락 사건의 중요한 실제 금액은 원문 자동 추출이 짧아도 보존.
                live_text=" ".join(event["facts"])
                if not all(n in live_text for n in ("37.6","67.1","20.0","17.9")):
                    event["facts"]=back["facts"]
                    event["verification"]="공식 원문 재조회 + 12/3 교차확인 복구 수치"
                event["context"]=back["context"]
            if ident not in reported and ident not in held:
                output.setdefault(ident,event)
    if back["id"] not in reported and back["id"] not in held and lower.isoformat()<=back["date"]<=current.isoformat():
        output.setdefault(back["id"],back)
    try:
        corrected=liquidity_correction(now,reported,held)
        if corrected:output.setdefault(corrected["id"],corrected)
    except Exception as exc:
        errors.append("correction:"+type(exc).__name__)
    all_events=sorted(output.values(),key=lambda x:(x["date"],x["id"]))
    status="partial_or_failed" if errors else ("new_policy" if all_events else "no_new_matching_policy")
    print("credit_policy_scan="+json.dumps({"status":status,"index_counts":scanned,"errors":errors,
          "candidates":len(candidates),"new":len(all_events),"selected":[{"date":e["date"],"title":e["title"],"url":e["url"],"verification":e["verification"]} for e in all_events[:POLICY_MAX_REPORT]]},ensure_ascii=False))
    return all_events[:POLICY_MAX_REPORT],status,len(all_events)

def add_policy_caption(caption,events,status,total):
    if events:
        label="신용시장 정책·정정" if any("수치 보완" in e["title"] for e in events) else "신규 신용시장 정책"
        line=f"{label} {len(events)}건 · 이미지 하단 핵심 수치·원문"
        if total>len(events):line+=f" (나머지 {total-len(events)}건 후속 보고)"
    else:line="신용시장 정책: 신규 해당 발표 없음" if status!="partial_or_failed" else "신용시장 정책: 수집 일부 실패·미확인"
    if status=="partial_or_failed" and events:line+=" · 일부 원천 미확인"
    # 원래 캡션을 잘라내거나 정상 금리 보고를 실패시키지 않는다.
    extra="\n"+html.escape(line)
    if len(telegram_plaintext(caption+extra))<=1024 and len(caption+extra)<=1150:
        caption+=extra
    if events:
        first=events[0]
        for value in (first["date"]+" "+policy_display_text(first["title"]),policy_display_text(first["facts"][0]),first["url"]):
            extra="\n"+html.escape(value)
            if len(telegram_plaintext(caption+extra))<=1024 and len(caption+extra)<=1150:
                caption+=extra
    return caption

def append_policy_chart(target,events,status,total):
    """기존 YTD 차트 위/아래 수치를 보존하고 정책 요약을 같은 PNG 아래에 추가."""
    from PIL import Image,ImageDraw
    with Image.open(target) as original: base=original.copy().convert("RGB")
    width,height=base.size
    normalfont=_kr_font(27); titlefont=_kr_font(31,True); small=_kr_font(24)
    measure=ImageDraw.Draw(base)
    def wrap(s,font,max_width=width-160):
        s=policy_display_text(s)
        out=[];line=""
        for ch in s:
            if line and measure.textlength(line+ch,font=font)>max_width:
                out.append(line);line=ch
            else:line+=ch
        if line:out.append(line)
        return out
    lines=[("신용시장 주요 정책 · 공식 발표",titlefont,"#13253E")]
    if not events:
        lines.append(("신규 해당 정책 없음" if status!="partial_or_failed" else "정책 원천 일부 실패 · 신규 발표 여부 미확인",normalfont,"#50647B"))
    for event in events:
        lines += [(x,titlefont,"#13253E") for x in wrap(event["date"]+" | "+event["title"],titlefont)]
        for fact in event["facts"]:
            lines += [(x,normalfont,"#22384F") for x in wrap("• "+fact,normalfont)]
        lines += [(x,small,"#50647B") for x in wrap("해석: "+event["context"],small)]
        lines += [(x,small,"#50647B") for x in wrap("확인: "+event["verification"],small)]
        lines += [(x,small,"#254D7C") for x in wrap("원문: "+event["url"],small)]
        lines.append(("",small,"#50647B"))
    if status=="partial_or_failed":lines.append(("일부 정책 원천 조회 실패: 신규 없음으로 단정하지 않으며 다음 회차 재조회.",small,"#A45D08"))
    if total>len(events):lines.append((f"미포함 신규 정책 {total-len(events)}건은 다음 정기 보고에서 재검토.",small,"#50647B"))
    line_h=39
    extra=100+line_h*len(lines)
    if width+height+extra>9700:raise ValueError("정책 이미지 길이 초과: 메시지 분할 금지")
    image=Image.new("RGB",(width,height+extra),"#F4F7FB")
    image.paste(base,(0,0))
    draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((60,height+18,width-60,height+extra-18),radius=20,fill="#FFFFFF")
    y=height+45
    for line,font,color in lines:
        draw.text((82,y),line,font=font,fill=color)
        y+=line_h
    image.save(target,format="PNG",optimize=True)
    if pathlib.Path(target).stat().st_size>9_000_000:raise ValueError("정책 포함 PNG 크기 이상")

def attach_policy_pending(pending,events,now):
    # 확정 발송 전에는 잠정 상태에만 기록. 같은 ID의 미확인 시도는 다시 싣지 않음.
    if not events:return pending
    records=dict(pending.get("policy_reported",{}))
    for e in events:records[e["id"]]={"date":e["date"],"title":e["title"],"url":e["url"],
        "report_date":delivery_kst_date(now),"verification":e["verification"]}
    pending["policy_reported"]=records
    pending["_pending_policy_ids"]=[e["id"] for e in events]
    return pending

def watch(now):
    ALERT.parent.mkdir(parents=True,exist_ok=True)
    for p in (ALERT,CHART,PENDING,ACK,RESOLUTION,HEALTH_PENDING): p.unlink(missing_ok=True)
    key=os.environ.get("ECOS_API_KEY","").strip()
    if not key: raise RuntimeError("기존 ECOS_API_KEY 보안 설정 누락")
    values,codes=fetch_rates(key,now)
    values=prior_report_rates(values,now)
    rows=aligned(values,now)
    state=load_delivery_state()
    action=decide(rows,state)
    kind,daily_due=morning_delivery_plan(rows,state,action,now)
    health=verified_health_snapshot(rows,codes,now,action)
    prior=json.loads(HEALTH.read_text(encoding="utf-8")) if HEALTH.exists() else {}
    if str(prior.get("official_date") or "")<=health["official_date"] and (prior.get("fingerprint")!=health["fingerprint"] or prior.get("alert_rank")!=health["alert_rank"]):
        HEALTH_PENDING.write_text(json.dumps(health,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    latest=rows[-1]
    d=direction_overview(rows)
    held=blocked_attempt(state,delivery_kst_date(now),latest["date"])
    source_status="new_official_date" if latest["date"]>str(state.get("last_daily_report_date") or "") else "no_new_official_date"
    print(f"credit_source_status={source_status} delivery_attempt_held={held}")
    # 실제 원천의 기간과 건수를 기록한다. 과거에 누락된 날짜의 숫자를 보간하지 않는다.
    ytd=ytd_history(rows)
    ytd_first=ytd[0]["date"]
    ytd_last=ytd[-1]["date"]
    coverage={k:sum(ytd_first<=day<=ytd_last for day in values[k]) for k in KINDS}
    print(f"credit_source_coverage=true first={ytd_first} last={ytd_last} common_ytd_days={len(ytd)} item_counts={json.dumps(coverage,sort_keys=True)}")
    sample=os.environ.get("FORMAT_SAMPLE_SEND","").strip().lower()=="true"
    preview=os.environ.get("PREVIEW_FORMAT","").strip().lower()=="true"
    STATUS.write_text("\n\n".join([
        "# 국내 CP·회사채 신용스프레드",
        f"공식 기준일: {latest['date']} / 실제 조회: {now.isoformat(timespec='seconds')}",
        f"원천 상태: {source_status} / 전송 시도 보류: {held}",
        f"YTD 공통 공표일: {ytd_first}~{ytd_last} ({len(ytd)}개) / 원천별 건수: {coverage}",
        f"데이터 지문: {health['fingerprint'][:12]} / 상태 저장 필요: {HEALTH_PENDING.exists()}",
        f"실측 단계: {LEVELS[latest['rank']]} / 경보 단계: {LEVELS[action['rank']]}",
        f"단기 방향: {d['cp'][0]} / 회사채 방향: {d['aa'][0]} (5영업일 기준)",
        f"추가 신호: {'; '.join(action['events']) or '없음'}",
        f"CP–CD {latest['cp_cd']:.1f}bp / 회사채 AA- {latest['credit']:.1f}bp",
        "공식 항목코드: "+", ".join(k+"="+v for k,v in codes.items()),
        "알림 상태: "+("형식 시험(실제 새 경보 아님)" if sample else ("신규 경보" if kind=="alert" else ("공식 기준일 신규 오전 일일 보고" if kind=="daily" else ("보고·복구 시간대 아님" if not report_delivery_window(now) else "중복 기준일·신규 경보 없음")))),
        "원천: "+SOURCE])+"\n",encoding="utf-8")
    print(f"credit_source_valid=true day={latest['date']} cp_cd={latest['cp_cd']} credit={latest['credit']} alert={action['send']} daily_due={daily_due} message_kind={kind} morning_window={morning_delivery_window(now)} report_window={report_delivery_window(now)}")
    policies=[]; policy_status="not_scanned"; policy_total=0
    if kind or sample or preview:
        try:
            policies,policy_status,policy_total=policy_events(now,state)
        except Exception as exc:
            print("credit_policy_scan=failed "+type(exc).__name__)
            policy_status="partial_or_failed"
        caption=photo_caption(rows,action,now,sample=sample,daily=(kind=="daily"))
        render_chart(rows,action,now,CHART)
        while True:
            try:
                append_policy_chart(CHART,policies,policy_status,policy_total)
                break
            except Exception as exc:
                # 길이/이미지 실패가 기존 금리 보고를 차단하지 않게 줄여 재생성.
                # 실제로 포함된 정책만 확정 발송 기록에 남긴다.
                print("credit_policy_render_failed="+type(exc).__name__)
                render_chart(rows,action,now,CHART)
                if len(policies)>1:
                    policies=policies[:-1]
                    continue
                policies=[];policy_status="partial_or_failed"
                break
        ALERT.write_text(add_policy_caption(caption,policies,policy_status,policy_total)+"\n",encoding="utf-8")
        with STATUS.open("a",encoding="utf-8") as status:
            status.write("\n정책 수집 상태: "+policy_status+" / 포함 "+str(len(policies))+"건\n")
            for e in policies:
                status.write(e["date"]+" "+e["title"]+" "+e["url"]+"\n")
    if kind and not sample and not preview:
        new=pending_delivery_state(state,action,latest,now,kind,daily_due)
        new=attach_policy_pending(new,policies,now)
        PENDING.write_text(json.dumps(new,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

if __name__=="__main__":
    try:
        now=dt.datetime.now(ZoneInfo("Asia/Seoul"))
        if sys.argv[1:]==["--probe"]:
            verify_telegram_route()
        elif sys.argv[1:]==["--reserve"]:
            reserve_delivery(now)
        elif sys.argv[1:]==["--send"]:
            send(now)
        elif len(sys.argv)==3 and sys.argv[1]=="--apply-resolution":
            apply_delivery_resolution(sys.argv[2])
        elif not sys.argv[1:]:
            watch(now)
        else:
            raise ValueError("알 수 없는 실행 인자; 경보 중단")
    except Exception as exc:
        print(f"credit_watch_failed={type(exc).__name__}: {exc}",file=sys.stderr)
        sys.exit(1)

# 검증 기록: 실제 발송 시험은 명시적 커밋 표시를 사용하며 신규 신용경보로 기록하지 않는다.
# 2026-10-27: 봇·대화방·본문 무손실 전송을 실측하는 1회 시험. 경보 상태 변경 금지.
