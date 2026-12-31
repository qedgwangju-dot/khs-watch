#!/usr/bin/env python3
from __future__ import annotations
import csv, datetime as dt, hashlib, html, io, json, math, re
from pathlib import Path
import requests
from bs4 import BeautifulSoup

OUT=Path("out")
STATE=Path("data/us_ai_data_center_buildout_state.json")
PENDING=OUT/"us_ai_data_center_buildout_pending_state.json"
ALERT=OUT/"us_ai_data_center_buildout_alert.txt"
STATUS=OUT/"us_ai_data_center_buildout_status.md"
COMPANY_ISSUE_PENDING=OUT/"us_hyperscaler_company_risk_pending_state.json"
COMPANY_ISSUE_STATE=Path("data/us_hyperscaler_company_risk_state.json")
DC_URL="https://epoch.ai/data/data_centers/data_centers.csv"
TL_URL="https://epoch.ai/data/data_centers/data_center_timelines.csv"
DOWNLOADS="https://epoch.ai/data/data-centers-documentation/downloads"
HEADERS={"User-Agent":"khs-watch/1.0 (+https://github.com/qedgwangju-dot/khs-watch)"}
TOP_N=15
POWER_DELTA=50.0
PROGRESS_DELTA=5.0
DATE_DELTA=60
FORMAT_VERSION=5

TRACKED_NAMES=(
"Microsoft Fairwater Wisconsin",
"Anthropic-Amazon New Carlisle",
"OpenAI Stargate New Mexico",
"Meta Hyperion",
"Colossus 2",
"OpenAI Stargate Shackelford",
"QTS Cedar Rapids",
"Meta Prometheus",
"Goodnight",
"OpenAI Stargate Michigan",
"OpenAI Stargate Wisconsin",
"Google Fort Wayne",
"OpenAI Stargate Milam",
"OpenAI Stargate Abilene",
"Microsoft Fairwater Atlanta",
)

PROJECT_COMPANIES={
"Microsoft Fairwater Wisconsin":("Microsoft",),
"Anthropic-Amazon New Carlisle":("Amazon/AWS",),
"OpenAI Stargate New Mexico":("Oracle","OpenAI/Stargate"),
"Meta Hyperion":("Meta",),
"Colossus 2":("xAI",),
"OpenAI Stargate Shackelford":("Oracle","OpenAI/Stargate"),
"QTS Cedar Rapids":("QTS",),
"Meta Prometheus":("Meta",),
"Goodnight":("Google",),
"OpenAI Stargate Michigan":("Oracle","OpenAI/Stargate"),
"OpenAI Stargate Wisconsin":("Oracle","OpenAI/Stargate"),
"Google Fort Wayne":("Google",),
"OpenAI Stargate Milam":("OpenAI/Stargate",),
"OpenAI Stargate Abilene":("Oracle","OpenAI/Stargate"),
"Microsoft Fairwater Atlanta":("Microsoft",),
}

ALIASES={
"Microsoft Fairwater Wisconsin":"MS Fairwater (WI)",
"Anthropic-Amazon New Carlisle":"Amazon New Carlisle (IN)",
"OpenAI Stargate New Mexico":"Stargate Jupiter (NM)",
"Meta Hyperion":"Meta Hyperion (LA)",
"Colossus 2":"xAI Colossus 2 (TN)",
"OpenAI Stargate Shackelford":"Stargate Shackelford (TX)",
"QTS Cedar Rapids":"QTS Cedar Rapids (IA)",
"Meta Prometheus":"Meta Prometheus (OH)",
"Google Goodnight":"Google Goodnight (TX)",
"Goodnight":"Google Goodnight (TX)",
"OpenAI Stargate Michigan":"Stargate Michigan",
"OpenAI Stargate Wisconsin":"Stargate Wisconsin",
"Google Fort Wayne":"Google Fort Wayne (IN)",
"OpenAI Stargate Milam":"Stargate Milam (TX)",
"OpenAI Stargate Abilene":"Stargate Abilene (TX)",
"Microsoft Fairwater Atlanta":"MS Fairwater Atlanta (GA)",
}
ENERGY_PROFILES={
"Microsoft Fairwater Wisconsin":{
  "site":"위스콘신 계통전력 + 250MW Portage Solar PPA로 사용전력 상쇄 · 백업은 재생 바이오연료 설계",
  "future":"Microsoft 기업 장기전원: Crane 원전 835MW PPA + Helion 핵융합 50MW+ PPA(부지 직접 아님)",
  "quality":"부지·기업 공식, 직접공급과 장기계약 분리",
},
"Anthropic-Amazon New Carlisle":{
  "site":"Indiana Michigan Power(I&M/AEP) 계통전력 · 전용 발전원 구성 미공개 · 디젤은 백업",
  "future":"Amazon 기업 장기전원: Talen 원전 1.92GW + X-energy SMR 5GW+ 목표(부지 직접 아님)",
  "quality":"부지 유틸리티 공식·규제자료 + 기업전략",
},
"OpenAI Stargate New Mexico":{
  "site":"Bloom 연료전지 마이크로그리드 최대 2.45GW로 캠퍼스 전체 전력 공급 · 입력연료는 파이프라인 천연가스",
  "future":"가스터빈·디젤 기존안은 철회되고 연료전지 설계로 대체",
  "quality":"Oracle 공식 부지확정",
},
"Meta Hyperion":{
  "site":"Entergy 공급: 신규 천연가스 발전 7기 + 계통배터리 3개 + 원전 증출력 + 기타 구매전력",
  "future":"Meta는 사용전력 100% 청정·재생에너지 매칭 및 최대 2.5GW 청정·재생에너지 추가 지원",
  "quality":"Meta 공식 부지확정",
},
"Colossus 2":{
  "site":"Memphis TN 부지에 전력 공급: Mississippi Southaven의 이동식 천연가스 터빈 + 1.2GW 영구 천연가스 발전소(41기) 건설 · 배터리 설비 병행",
  "future":"임시 이동식 터빈은 2027년 7월까지 철거 계획 · 영구 1.2GW 발전소로 전환",
  "quality":"Epoch 부지연결 + xAI 공식 발전설비",
},
"OpenAI Stargate Shackelford":{
  "site":"Vantage Frontier 다중·다양한 전력 피드 + VoltaGrid 뒤계량기 전력 파트너 · 연료원 구성은 공식 미공개",
  "future":"Stargate 전용 발전·저장 확대 가능하나 구체 발전원은 미확정",
  "quality":"Vantage 공식 + 파트너 공개, 연료원 미공개",
},
"QTS Cedar Rapids":{
  "site":"Alliant Energy 계통전력 · 전용 발전원·원별 구성은 공개 확인 불가",
  "future":"QTS는 청정전력 확대를 목표로 하지만 Cedar Rapids 전용 원별 계약은 미확인",
  "quality":"Alliant·QTS 공식, 원별 미공개",
},
"Meta Prometheus":{
  "site":"AEP Ohio/PJM 계통전력 · Meta의 Vistra 원전 계약이 Prometheus를 포함한 지역 운영을 지원하나 전용 직결선은 아님",
  "future":"Vistra 기존원전 2.1GW+·433MW 증출력 + Oklo 최대 1.2GW 등 Meta 차세대 원전",
  "quality":"Meta 공식 지역전원 + 부지 직접성 분리",
},
"Goodnight":{
  "site":"계통전력 + Google 확인 265MW 풍력 협약 · 933MW 현장 천연가스 발전안은 허가 제안 단계이며 Google 전력구매 계약 미체결",
  "future":"Google 기업 장기전원: Kairos 원전 최대 500MW + Fervo 지열 최대 3GW(부지 직접 아님)",
  "quality":"풍력 계약 확인·가스 제안 미확정",
},
"OpenAI Stargate Michigan":{
  "site":"DTE 기존 리소스·기존 잉여 송전용량 + 프로젝트 전액부담 신규 배터리 저장",
  "future":"필요한 추가 인프라는 프로젝트가 부담하며 지역 고객 요금·공급 영향 최소화",
  "quality":"OpenAI 공식 부지확정",
},
"OpenAI Stargate Wisconsin":{
  "site":"WEC 신규 무배출 전원: 태양광 + 풍력 + 배터리 저장 · 신규 전원용량 70%를 캠퍼스에 배정, 나머지 사용전력은 재생에너지로 연간 매칭",
  "future":"전용 대형부하 요금으로 전력 인프라 비용 100% 프로젝트 부담",
  "quality":"OpenAI·Vantage 공식 부지확정",
},
"Google Fort Wayne":{
  "site":"Indiana Michigan Power(I&M) 계통전력 · 현장 디젤 발전기는 비상 백업 전용",
  "future":"Google 기업 장기전원: Kairos 원전 최대 500MW + Fervo 지열 최대 3GW(부지 직접 아님)",
  "quality":"Fort Wayne 공식 FAQ + 기업전략",
},
"OpenAI Stargate Milam":{
  "site":"SB Energy가 신규 발전 + 저장설비를 건설해 캠퍼스 전력의 대부분 공급 · 구체 발전원 구성은 미공개",
  "future":"1.2GW 초기 임대와 함께 에너지 인프라를 SB Energy가 개발·운영",
  "quality":"OpenAI 공식 부지확정, 원별 미공개",
},
"OpenAI Stargate Abilene":{
  "site":"1.2GW 계통연계 + 뒤계량기 배터리·태양광 + 풍력자원 활용 · 천연가스 터빈은 백업전원",
  "future":"추가 재생에너지 개발과 배터리 확대로 계통 안정성 보강",
  "quality":"Crusoe 공식 부지확정",
},
"Microsoft Fairwater Atlanta":{
  "site":"고가용성 유틸리티 계통전력 · GPU 전력은 현장 발전·UPS 없이 계통 자체를 복원력 계층으로 사용",
  "future":"Microsoft 기업 장기전원: Crane 원전 835MW PPA + Helion 핵융합 50MW+ PPA(부지 직접 아님)",
  "quality":"Microsoft 공식 부지확정+기업전략",
},
}

SHORT={"Microsoft":"MS","Amazon":"Amazon","Oracle":"Oracle","Meta":"Meta","Google":"Google","SpaceXAI":"xAI","Softbank":"SoftBank","SoftBank":"SoftBank","OpenAI":"OpenAI","Anthropic":"Anthropic","Google DeepMind":"Google DeepMind"}

def fetch(url,timeout=45):
    r=requests.get(url,headers=HEADERS,timeout=timeout); r.raise_for_status(); return r
def load_company_issues() -> dict:
    for path in (COMPANY_ISSUE_PENDING, COMPANY_ISSUE_STATE):
        try:
            data=json.loads(path.read_text(encoding="utf-8"))
            if data:
                return data.get("active_issues_by_company",{}) or {}
        except Exception:
            pass
    return {}

def load_state():
    try:return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:return {}
def nh(s): return re.sub(r"[^a-z0-9]+"," ",(s or "").lower()).strip()
def val(row,*names):
    d={nh(k):(v or "").strip() for k,v in row.items()}
    for n in names:
        if nh(n) in d:return d[nh(n)]
    return ""
def number(v):
    try:
        result=float(str(v).replace(",","").strip())
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None
def pdate(v):
    try:return dt.date.fromisoformat((v or "")[:10])
    except Exception:return None
def clean(v):
    v=re.sub(r"#(?:confident|likely|speculative)\b","",v or "",flags=re.I)
    return re.sub(r"\s+"," ",v).strip(" ,;")
def short(v):
    v=clean(v)
    if not v:return "미기재"
    parts=[x.strip() for x in re.split(r"[,;|]",v) if x.strip()]
    return "·".join(dict.fromkeys(SHORT.get(x,x) for x in parts))

# Epoch's Owner column identifies AI hardware ownership, not real estate ownership.
# Keep the old plain names for state compatibility, and retain source confidence separately.
AFFILIATION_FIELDS={"owner":"AI 장비 소유주","users":"이용 기업","investors":"투자자"}
CONFIDENCE_KO={"confident":"Epoch 근거 강함","likely":"Epoch 가능성 높음","speculative":"Epoch 추정","untagged":"Epoch 등급 미기재"}

def affiliation_evidence(value):
    out={}
    for raw in re.split(r"[,;|\n]",str(value or "")):
        name=clean(raw)
        if not name:continue
        name=SHORT.get(name,name)
        tags=re.findall(r"#(confident|likely|speculative)\b",raw,flags=re.I)
        level=tags[-1].lower() if tags else "untagged"
        # Conflicting source tags must not be upgraded to certainty.
        if name in out and out[name]!=level:level="speculative"
        out[name]=level
    return out

def affiliation_display(project,field):
    names=project.get(field) or "미기재"
    evidence=(project.get("affiliation_evidence") or {}).get(field)
    if not isinstance(evidence,dict):return names
    return "·".join(
        name+(f" ({CONFIDENCE_KO[evidence[name]]})" if evidence.get(name) in CONFIDENCE_KO and evidence[name]!="confident" else "")
        for name in names.split("·")
    )

def affiliation_changes(before,after):
    rows=[]
    for field,label in AFFILIATION_FIELDS.items():
        old_names={x for x in (before.get(field) or "").split("·") if x and x!="미기재"}
        new_names={x for x in (after.get(field) or "").split("·") if x and x!="미기재"}
        old_evidence=(before.get("affiliation_evidence") or {}).get(field)
        new_evidence=(after.get("affiliation_evidence") or {}).get(field)
        if old_names!=new_names:
            added=", ".join(sorted(new_names-old_names)) or "없음"
            removed=", ".join(sorted(old_names-new_names)) or "없음"
            rows.append(f"{label} 목록 변경: 추가 {added} / 제외 {removed} · {affiliation_display(before,field)} → {affiliation_display(after,field)} (Epoch 자료 변경일 기준; 신규 계약·해지·전력 증감 확정 아님)")
        elif isinstance(old_evidence,dict) and isinstance(new_evidence,dict) and old_evidence!=new_evidence:
            for name in sorted(old_names & new_names):
                a,b=old_evidence.get(name),new_evidence.get(name)
                if a!=b:
                    rows.append(f"{label} {name} 원천 신뢰도 변경: {CONFIDENCE_KO.get(a,'기존 등급 미기재')} → {CONFIDENCE_KO.get(b,'등급 미기재')} (신규 계약 아님)")
    return rows

def report_reference(old):
    """Keep the last successfully reported comparison anchor on silent checks."""
    ref=old.get("alert_reference_projects")
    if not isinstance(ref,list) or not ref:ref=old.get("projects") or []
    return {**old,"projects":ref}

def enrich_reference_confidence(ref,latest):
    """Seed missing confidence during migration only; never create an upgrade-only alert."""
    latest_by_name={x["name"]:x for x in latest}
    result=[]
    for row in ref:
        copy=dict(row)
        new=latest_by_name.get(row.get("name"),{})
        evidence=dict(copy.get("affiliation_evidence") or {})
        for field in AFFILIATION_FIELDS:
            if field not in evidence and set((row.get(field) or "").split("·"))==set((new.get(field) or "").split("·")):
                candidate=(new.get("affiliation_evidence") or {}).get(field)
                if isinstance(candidate,dict):evidence[field]=dict(candidate)
        if evidence:copy["affiliation_evidence"]=evidence
        result.append(copy)
    return result

def qlabel(d,progress):
    if progress>=99.5:
        return "Epoch 추정 IT전력 계획치 도달"
    if not d:return "일정 미기재"
    return f"{d.year}.{(d.month-1)//3+1}Q"
def stage(status,current,planned,progress):
    low=(status or "").lower()
    if progress>=99.5:
        if "operational" in low:
            return "Epoch 상태상 가동·IT전력 계획치 도달"
        return "Epoch 추정 IT전력 계획치 도달"
    prefix="부분 가동·" if current>0 and current<planned else ""
    for keys,label in (
        (("commission","fit-out","fit out"),"시운전·내부설비"),
        (("cooling","chiller","cooling tower"),"냉각설비 설치"),
        (("roof","exterior","shell","enclosed"),"지붕·외피 공사"),
        (("steel","framing"),"철골 공사"),
        (("foundation","groundwork","ground work","footing"),"기초·토공"),
        (("land clearing","clearing"),"부지 정리"),
        (("substation",),"변전소·전력설비 공사"),
        (("operational",),"가동 확대"),
        (("construction","underway"),"건설 진행"),
    ):
        if any(k in low for k in keys): return prefix+label
    return "부분 가동·확장 공사" if current>0 else "건설 중"
def risky(status):
    low=(status or "").lower()
    return any(k in low for k in ("delay","delayed","denied","rejected","blocked","halt","paused","financing uncertain","funding uncertain"))
def capacity_bucket(current,planned,progress):
    if progress>=99.5 and current>0:
        return "현재 추정 IT전력=계획치"
    if current>0:
        return "현재 추정 IT전력·부분 가동/건설 병행"
    return "미래 계획 IT전력·현재 추정 0MW"

def stage_rank(label):
    base=(label or "").replace("부분 가동·","")
    order={
        "건설 중":0,
        "부지 정리":1,
        "기초·토공":2,
        "철골 공사":3,
        "지붕·외피 공사":4,
        "냉각설비 설치":5,
        "변전소·전력설비 공사":5,
        "시운전·내부설비":6,
        "확장 공사":6,
        "가동 확대":7,
        "Epoch 상태상 가동·IT전력 계획치 도달":8,
        "Epoch 추정 IT전력 계획치 도달":8,
    }
    return order.get(base,0)

def project_issue_applies(project_name, issue):
    # 회사 차원의 별도 사이트 이슈를 무관한 Epoch 프로젝트 줄에 복제하지 않는다.
    # 프로젝트별 표시는 동일 부지/프로젝트가 구조화되어 확인될 때만 허용한다.
    explicit=set(issue.get("project_names") or [])
    if explicit:
        return project_name in explicit
    return False

def parse_download_dates(txt):
    # Metadata CSV and power timeline CSV can have different publication dates.
    date_re=r"([A-Za-z]{3,9}\.?\s+\d{1,2},\s*\d{4})"
    def extract(label):
        m=re.search(r"\b"+label+r"\s+CSV\s*,?\s+Updated\s+"+date_re,txt,re.I)
        if not m:return None
        val=m.group(1).replace(".","")
        for fmt in ("%b %d, %Y","%B %d, %Y"):
            try:return dt.datetime.strptime(val,fmt).strftime("%b %d, %Y")
            except ValueError:pass
        return None
    return {"metadata":extract("AI Data Centers"),"timeline":extract("AI Data Center Timelines")}

def dataset_dates():
    try:
        txt=" ".join(BeautifulSoup(fetch(DOWNLOADS,25).text,"html.parser").stripped_strings)
        return parse_download_dates(txt)
    except Exception:
        return {"metadata":None,"timeline":None}

def updated_label():
    return dataset_dates().get("metadata") or "업데이트일 확인 불가"

def snapshot(dc_text,tl_text):
    dc=list(csv.DictReader(io.StringIO(dc_text)))
    tl=list(csv.DictReader(io.StringIO(tl_text)))
    meta={}
    for r in dc:
        name=val(r,"Name","Data center"); country=val(r,"Country")
        if name and "united states" in country.lower():
            meta[name]={"owner":val(r,"Owner"),"users":val(r,"Users","User"),"investors":val(r,"Investors")}
    groups={}
    for r in tl:
        name=val(r,"Data center","Data Center")
        raw_date=val(r,"Date"); raw_mw=val(r,"IT power (MW)","IT Power (MW)")
        d=pdate(raw_date); mw=number(raw_mw)
        if name in TRACKED_NAMES and ((raw_date and d is None) or (raw_mw and mw is None) or (mw is not None and mw<0)):
            raise ValueError(f"Epoch tracked timeline invalid date/IT MW: {name}")
        if name in meta and d and mw is not None:
            groups.setdefault(name,[]).append({"date":d,"mw":mw,"status":val(r,"Construction status","Construction Status")})
    today=dt.datetime.now(dt.timezone.utc).date(); out=[]
    for name,rows in groups.items():
        rows.sort(key=lambda x:x["date"])
        if name in TRACKED_NAMES:
            by_date={}
            for row in rows:
                prior=by_date.setdefault(row["date"],row["mw"])
                if prior!=row["mw"]:raise ValueError(f"Epoch conflicting same-date IT MW: {name}")
        planned=max(x["mw"] for x in rows)
        if planned<=0:continue
        past=[x for x in rows if x["date"]<=today]
        cur=past[-1] if past else {"mw":0.0,"status":"","date":None}
        current=max(0.0,float(cur["mw"])); progress=min(100.0,current/planned*100.0)
        full=[x for x in rows if x["mw"]>=planned*0.995]
        finish=(full[0]["date"] if full else rows[-1]["date"])
        m=meta[name]
        energy=ENERGY_PROFILES.get(name,{"site":"미확인","future":"미확인","quality":"미확인"})
        issue_map=load_company_issues()
        company_issues=[]
        for company in PROJECT_COMPANIES.get(name,()):
            for issue in issue_map.get(company,[])[:4]:
                if project_issue_applies(name,issue):
                    company_issues.append(issue)
        stg=stage(cur.get("status",""),current,planned,progress)
        out.append({
            "name":name,"display":ALIASES.get(name,name),
            "owner":short(m["owner"]),"users":short(m["users"]),"investors":short(m["investors"]),
            "affiliation_evidence":{field:affiliation_evidence(m[field]) for field in AFFILIATION_FIELDS},
            "current_mw":round(current,1),"planned_mw":round(planned,1),"progress":round(progress,1),
            "completion_date":finish.isoformat(),"completion":qlabel(finish,progress),
            "stage":stg,"risk":risky(cur.get("status","")),
            "source_status":clean(cur.get("status","")),
            "mw_quality":capacity_bucket(current,planned,progress),
            "energy_site":energy["site"],"energy_future":energy["future"],"energy_quality":energy["quality"],
            "company_issues":company_issues,
        })
    by_name={x["name"]:x for x in out}
    top=[by_name[name] for name in TRACKED_NAMES if name in by_name]
    digest=hashlib.sha256(json.dumps(top,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return top,digest

def _mw_label(v):
    val=float(v)
    return f"{val:,.0f}" if val.is_integer() else f"{val:,.1f}"

def _mw_direction(previous,current,unit="MW"):
    """Changes use the SAME metric, SAME project and previous saved snapshot."""
    if previous is None or current is None:return "이전 비교값 없음"
    old_val=float(previous); new_val=float(current)
    delta=round(new_val-old_val,1)
    if abs(delta)<0.05:return "→ 변화 없음 (0"+unit+")"
    sign="+" if delta>0 else "-"
    label="↑ 증가" if delta>0 else "↓ 감소"
    pct=f" ({delta/old_val*100:+.1f}%)" if old_val>0 else " (기존 0MW·증감률 미산출)"
    return f"{label} {sign}{_mw_label(abs(delta))}{unit}{pct} · {_mw_label(old_val)}→{_mw_label(new_val)}{unit}"

def _pp_direction(previous,current):
    if previous is None or current is None:return "이전 비교값 없음"
    delta=round(float(current)-float(previous),1)
    if abs(delta)<0.05:return "→ 변화 없음 (0%p)"
    word="↑ 증가" if delta>0 else "↓ 감소"
    return f"{word} {delta:+.1f}%p · {float(previous):.1f}%→{float(current):.1f}%"

def _aggregate_directions(previous, projects):
    """Do not call sample additions/deletions an increase or decrease in power."""
    past={x.get("name"):x for x in (previous or {}).get("projects",[]) if x.get("name")}
    current={x.get("name"):x for x in projects if x.get("name")}
    if not past:return ["• 최초 기준선: 이전 동일 프로젝트 수치 없음 · 증감 판단 불가"]
    if len(past)!=len(current) or set(past)!=set(current):
        return [
            "• 비교 불가: 추적 프로젝트 구성 변경 · 새 부지 편입·제외와 실제 전력 증감을 구분",
            f"• 공통 추적 부지: {len(set(past)&set(current))}개 / 현재 {len(current)}개"
        ]
    prev_live=sum(float(x.get("current_mw",0)) for x in past.values())
    next_live=sum(float(x.get("current_mw",0)) for x in current.values())
    prev_plan=sum(float(x.get("planned_mw",0)) for x in past.values())
    next_plan=sum(float(x.get("planned_mw",0)) for x in current.values())
    return [
        f"• 현재 <b>추정 IT전력</b> │ {_mw_direction(prev_live,next_live)}",
        f"• <b>최종 계획 IT전력</b> │ {_mw_direction(prev_plan,next_plan)}"
    ]

def _self_test_power_direction():
    assert _mw_direction(618,824).startswith("↑ 증가 +206MW (+33.3%) · 618→824MW")
    assert _mw_direction(824,618).startswith("↓ 감소 -206MW (-25.0%)")
    assert _mw_direction(824,824)=="→ 변화 없음 (0MW)"
    assert _mw_direction(None,824)=="이전 비교값 없음"
    assert _mw_direction(0,206).startswith("↑ 증가 +206MW") and "증감률 미산출" in _mw_direction(0,206)
    assert _pp_direction(75,100).startswith("↑ 증가 +25.0%p")
    old={"projects":[{"name":"Abilene","current_mw":618,"planned_mw":824}]}
    now=[{"name":"Abilene","current_mw":824,"planned_mw":824}]
    assert "↑ 증가 +206MW" in " ".join(_aggregate_directions(old,now))
    assert "→ 변화 없음" in " ".join(_aggregate_directions(old,now))
    assert "비교 불가" in " ".join(_aggregate_directions(old,now+[{"name":"Other","current_mw":0,"planned_mw":100}]))
    assert "최초 기준선" in " ".join(_aggregate_directions({},now))
    _audit_regression()

def changes(old,new):
    prev={x.get("name"):x for x in old.get("projects",[])}
    if not prev:return ["Epoch AI 미국 핵심 15개 프로젝트 기준선 신규 연결"]
    out=[]; now={x["name"]:x for x in new}
    for n in sorted(set(now)-set(prev)):out.append(f"추적 목록 신규 진입: {now[n]['display']} {now[n]['planned_mw']:,.0f}MW")
    for n in sorted(set(prev)-set(now)):out.append(f"추적 목록 제외: {prev[n].get('display',n)}")
    for n,p in now.items():
        o=prev.get(n)
        if not o:continue
        old_mw=float(o.get("current_mw",0))
        mw_delta=p["current_mw"]-old_mw
        if abs(mw_delta)>=POWER_DELTA:
            out.append(f"{p['display']} 현재 추정 IT전력 {_mw_direction(old_mw,p['current_mw'])} (Epoch 추정·실제 공급 증가 아님)")
        if abs(p["planned_mw"]-float(o.get("planned_mw",0)))>=POWER_DELTA:out.append(f"{p['display']} 최종 계획 IT전력 {_mw_direction(float(o.get('planned_mw',0)),p['planned_mw'])} (실제 증설 완료 아님)")
        if abs(p["progress"]-float(o.get("progress",0)))>=PROGRESS_DELTA:out.append(f"{p['display']} Epoch 추정 IT전력 비율 {_pp_direction(float(o.get('progress',0)),p['progress'])}")
        od=pdate(o.get("completion_date","")); nd=pdate(p["completion_date"])
        if od and nd and abs((nd-od).days)>=DATE_DELTA:out.append(f"{p['display']} 완료시점 {o.get('completion','')}→{p['completion']} ({'지연' if nd>od else '앞당김'})")
        if p.get("risk") and not o.get("risk"):
            out.append(f"{p['display']} 신규 공정 위험 신호 (Epoch 원문상 지연·정지 등, 실제 사건 별도 확인)")
        if p["stage"]!=o.get("stage") and p["progress"]<99.5:
            old_rank=stage_rank(o.get("stage",""))
            new_rank=stage_rank(p["stage"])
            # Epoch의 상태 문구/추정치 수정이 공사 역행처럼 보이는 오탐을 차단한다.
            # 전진 단계만 공정 변화로 알리고, 실제 지연 키워드는 risk 플래그로 별도 감지한다.
            if new_rank>old_rank:
                out.append(f"{p['display']} 공정 진전 {o.get('stage','')}→{p['stage']}")
            # New risk is detected separately even when the displayed stage is unchanged.
        if p.get("mw_quality")!=o.get("mw_quality"):out.append(f"{p['display']} MW 품질 {o.get('mw_quality','기존 미분류')}→{p.get('mw_quality')}")
        out.extend(f"{p['display']} {row}" for row in affiliation_changes(o,p))
        if (p.get("energy_site"),p.get("energy_future"),p.get("energy_quality"))!=(o.get("energy_site"),o.get("energy_future"),o.get("energy_quality")):out.append(f"{p['display']} 전력원 정보 변경 (실제 공급 MW 증가·감소는 별도 미확인)")
        old_issue_fps={x.get("fingerprint") for x in o.get("company_issues",[]) if x.get("fingerprint")}
        new_issue_fps={x.get("fingerprint") for x in p.get("company_issues",[]) if x.get("fingerprint")}
        if new_issue_fps-old_issue_fps:
            out.append(f"{p['display']} 동일 프로젝트 직접 규제·법적 이슈 신규")
    return list(dict.fromkeys(out))
def badge(n):
    m={"0":"0️⃣","1":"1️⃣","2":"2️⃣","3":"3️⃣","4":"4️⃣","5":"5️⃣","6":"6️⃣","7":"7️⃣","8":"8️⃣","9":"9️⃣"}
    return "🔟" if n==10 else "".join(m[c] for c in str(n))
def h(v):return html.escape(str(v),quote=True)

def render(ps,chg,upd,old=None,source_dates=None):
    planned=sum(x["planned_mw"] for x in ps); current=sum(x["current_mw"] for x in ps); pct=current/planned*100 if planned else 0
    previous={x.get("name"):x for x in (old or {}).get("projects",[]) if x.get("name")}
    lines=["<b>📊 미국 주요 AI 데이터센터 건설 현황</b>",
           f"출처: Epoch AI · 기본정보 {h(upd)} / 전력·공정 시계열 {(h((source_dates or {}).get('timeline') or '갱신일 확인 불가'))}",
           "<b>⚡ 전력 증가·감소 방향 (직전 의미변화 보고 기준과 동일 지표 비교)</b>",
           *_aggregate_directions(old or {},ps),
           "• 실제 발전·계통 공급·공식 전원 인가 MW 증감: <b>이번 Epoch 자료만으로는 확인 불가</b>",
           "• 추정 IT전력 증가는 전력을 더 쓸 수 있는 추정 용량 증가이며, 실제 전기사용량 또는 발전량 증가 확정이 아님",
           "","용량 = 계획 최종 IT전력 / 비율 = Epoch 현재 추정 IT전력 ÷ 계획 최종 IT전력",
           "","<b>🔄 이번 핵심 변화</b>"]
    lines += [f"• {h(x)}" for x in chg]
    if chg and all(any(k in x for k in ("목록 변경:","원천 신뢰도 변경:")) for x in chg):
        lines.append("• 이번 발송 이유: Epoch 이용기업·장비 소유주·투자자 정보 갱신. 전력 및 계약 신규 발생은 별도 확인.")
    lines.append("• 비교 기준: 직전 발송 보고서의 수치(소규모 변화가 누적되면 포함).")
    lines += ["",f"• 고정 추적 {len(ps)}개 계획 최종 IT전력 합계 <b>{_mw_label(planned)}MW ({planned/1000:.3f}GW)</b>",f"• Epoch 현재 추정 IT전력 합계 <b>{_mw_label(current)}MW ({current/1000:.3f}GW)</b> · 계획 대비 <b>{pct:.1f}%</b> · 추정 잔여 {_mw_label(max(planned-current,0))}MW",f"• GW 품질 │ 계획 {planned/1000:.1f}GW를 실제 전원 인가·상업가동으로 간주하지 않고 Epoch 현재 추정치 {current/1000:.1f}GW와 분리",""]
    for i,p in enumerate(ps,1):
        inv=affiliation_display(p,"investors") if p["investors"]!="미기재" else "Epoch 투자자 미기재"
        before=previous.get(p["name"])
        direction_now=_mw_direction(before.get("current_mw") if before else None,p["current_mw"])
        direction_plan=_mw_direction(before.get("planned_mw") if before else None,p["planned_mw"])
        lines += [f"<b>{badge(i)} {h(p['display'])}{' ⚠️' if p['risk'] else ''}</b>",
                  f"AI 장비 소유주 {h(affiliation_display(p,'owner'))} | 이용 기업 {h(affiliation_display(p,'users'))} | 투자자 {h(inv)}",
                  f"<b>최종 계획 {p['planned_mw']:,.0f}MW</b> | {h(p['completion'])} | 현재 추정 비율 <b>{p['progress']:.0f}%</b> (추정 {p['current_mw']:,.0f}MW/계획 {p['planned_mw']:,.0f}MW) | {h(p['stage'])}",
                  f"↕ 전력 방향 │ <b>현재 추정</b> {h(direction_now)} | <b>최종 계획</b> {h(direction_plan)}",
                  f"🧭 MW 품질 │ <b>{h(p.get('mw_quality','미분류'))}</b> · 현재 추정 {p['current_mw']:,.0f}MW / 최종 계획 {p['planned_mw']:,.0f}MW (서로 다른 지표·증감 비교 아님) · 공식 전원 인가 별도 검증",
                  f"⚡ 전력원 │ [{h(p['energy_quality'])}] {h(p['energy_site'])} | 장기전원: {h(p['energy_future'])}"]
        for issue in p.get("company_issues",[])[:2]:
            lines.append(
                f"🚨 기업 이슈 │ [{h(issue.get('relationship','기업 연관'))}] "
                f"{h(issue.get('label','규제·운영'))} · {h(issue.get('summary',''))}"
            )
    lines += ["","<b>📌 판정 기준</b>","• IT전력 비율은 Epoch timeline의 현재 추정 IT전력 ÷ 계획 최종 IT전력으로 직접 계산한 보조지표이며 건설 공정률·상업가동률이 아님","• Epoch의 IT power는 GPU 서버·네트워크·스토리지를 포함한 총 IT전력 용량 추정치이며, 공식 전원 인가 MW나 계통 접속계약 MW와 같은 값으로 취급하지 않음","• Epoch 추적대상은 원칙적으로 착공한 프로젝트지만 접속계약·공식 전원 인가·상업가동 문서를 대신하지 않음","• 발표·계획 MW → 착공 → Epoch 현재 추정 IT전력 → 공식 전원 인가·상업가동을 서로 다른 단계로 관리하고 미확인 단계는 임의 승격하지 않음","• 계획용량·완료시점·공정은 위성영상·허가·회사자료 기반 Epoch 추정치; 예상 날짜 경과만으로도 현재 추정치가 바뀔 수 있음. 장비 소유주는 부동산 소유주나 운영사와 다를 수 있음","• Epoch 방법론: 개별 IT전력 추정치 약 80%가 실제값의 1/1.4~1.4배 범위, 일정 약 80%가 ±6개월 범위(확정치 아님)","• 고정 15개 프로젝트: 누적 50MW 이상 용량 변화, IT전력 비율 ±5%p, MW 품질·공정·위험·이용기업/장비 소유주/투자자·전력원 등 의미 있는 변화, 완료 추정시점 ±60일에 보고; 단순 순서 변경은 제외","• 자금조달·전력·인허가 위험은 기존 실행병목 감시와 별도 교차검증","• 전력원은 부지 실제·계획 전원과 기업 차원의 장기전원(원전·핵융합·지열 등)을 반드시 분리하고, 미확정은 미확정으로 표시","• 천연가스와 LNG는 구분하며 LNG 공급계약·터미널·연료근거가 확인될 때만 LNG로 표기","• 프로젝트별 기업 이슈는 동일 부지·동일 프로젝트 직접 연계가 구조화되어 확인될 때만 해당 프로젝트 줄에 표시","• 다른 지역의 기업 공통 규제·환경·소송 이슈는 프로젝트 줄에 복제하지 않고 별도 하이퍼스케일러 기업 리스크 알림에서 처리"]
    return "\n".join(lines)+"\n"

def _audit_regression():
    # Previously lost confidence signifiers and generic metadata changes.
    assert affiliation_evidence("Meta #speculative, OpenAI #likely")=={"Meta":"speculative","OpenAI":"likely"}
    assert affiliation_evidence("Microsoft #confident")=={"MS":"confident"}
    before={"name":"Colossus 2","owner":"xAI","users":"Anthropic·Cursor·xAI","investors":"미기재"}
    after={**before,"users":"Anthropic·Cursor·xAI·Reflection","affiliation_evidence":{"users":{"Reflection":"confident"}}}
    diff=affiliation_changes(before,after)
    assert len(diff)==1 and "추가 Reflection" in diff[0] and "신규 계약" in diff[0]
    assert affiliation_changes(before,{**before,"users":"Cursor·xAI·Anthropic"})==[]
    assert affiliation_changes(before,{**before,"affiliation_evidence":{"owner":{"xAI":"confident"}}})==[]
    assert "Epoch 추정" in affiliation_display({"owner":"Meta","affiliation_evidence":{"owner":{"Meta":"speculative"}}},"owner")
    d=parse_download_dates("AI data centers: All datasets ZIP, Updated Nov. 23, 2026 AI data centers CSV, Updated Nov. 23, 2026 AI data center timelines CSV, Updated Nov. 19, 2026")
    assert d=={"metadata":"Nov 23, 2026","timeline":"Nov 19, 2026"},d
    assert number("NaN") is None and number("inf") is None
    # Three changes below the per-check threshold should not disappear forever.
    base={"name":"A","display":"A","owner":"MS","users":"MS","investors":"미기재","current_mw":100,"planned_mw":1000,"progress":10,"completion_date":"2028-01-01","completion":"2028.1Q","stage":"건설 중","risk":False,"mw_quality":"현재 추정 IT전력·부분 가동/건설 병행"}
    p1={**base,"current_mw":125,"progress":12.5}
    p2={**base,"current_mw":150,"progress":15}
    assert not changes({"projects":[base]},[p1])
    assert any("↑ 증가 +50MW" in x for x in changes(report_reference({"projects":[p1],"alert_reference_projects":[base]}),[p2]))
    assert not changes({"projects":[base]},[dict(base)])
    risk={**base,"risk":True}
    assert any("신규 공정 위험 신호" in x for x in changes({"projects":[base]},[risk]))
    migrated=enrich_reference_confidence([before],[{**before,"affiliation_evidence":{"owner":{"xAI":"confident"}}}])
    assert migrated[0]["affiliation_evidence"]["owner"]["xAI"]=="confident"
    print("epoch_top15_audit_regression=passed")

def main():
    _self_test_power_direction()
    OUT.mkdir(exist_ok=True)
    for p in (PENDING,ALERT,STATUS):
        if p.exists():p.unlink()
    old=load_state()
    checked=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    # Reconcile only this report’s confirmed image delivery before comparison.
    try:
        from send_top15_buildout_images import restore_local_reference
        old=restore_local_reference(old)
    except Exception as exc:
        if not old.get("projects"):raise
        reason=f"PNG 전송 이력 확인 실패 ({type(exc).__name__})"
        pending={**old,"last_check_status":"image_delivery_unconfirmed","image_delivery_error":reason,"last_checked_at_utc":checked}
        PENDING.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        STATUS.write_text("# 미국 주요 AI 데이터센터 건설 현황 감시\n\n- "+reason+" · 기존 비교 기준 보존\n",encoding="utf-8")
        print("::warning::epoch_top15_delivery_reference_unconfirmed=true")
        return 0
    try:
        a=fetch(DC_URL); b=fetch(TL_URL); ps,digest=snapshot(a.text,b.text)
        if len(ps)!=len(TRACKED_NAMES):raise RuntimeError(f"Epoch tracked projects missing: {len(ps)}/{len(TRACKED_NAMES)}")
        src_hash=hashlib.sha256(a.content+b"\n"+b.content).hexdigest()
    except Exception as exc:
        if not old.get("projects"):raise
        # Keep the last verified snapshot, alert reference and delivery history intact.
        error=f"Epoch source: {type(exc).__name__}"
        pending={**old,"last_check_status":"source_error","last_checked_at_utc":checked,"source_errors":[error]}
        PENDING.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        STATUS.write_text("# 미국 주요 AI 데이터센터 건설 현황 감시\n\n"+f"- 원천 조회/검증 실패: {error}\n- 기존 검증값 및 비교 기준 유지 · 신규 알림 없음(변화 없음으로 판정하지 않음)\n",encoding="utf-8")
        print(f"epoch_ai_buildout source_error={type(exc).__name__} baseline_held=True alert=False")
        return 0

    dates=dataset_dates()
    upd=dates.get("metadata") or "업데이트일 확인 불가"
    errs=[f"Epoch {key} 갱신일 미확인" for key in ("metadata","timeline") if not dates.get(key)]
    reference=report_reference(old)
    chg=changes(reference,ps)
    baseline=not old.get("initialized")
    # No format-only replay for the confidence/wording migration.
    alert=baseline or bool(chg)
    if alert:
        report=render(ps,chg,upd,reference,dates)
        ALERT.write_text(report,encoding="utf-8")
    ref_projects=ps if alert else enrich_reference_confidence(reference["projects"],ps)
    # The existing workflow commits pending state only after Telegram send
    # succeeds. A silent check updates observed data but not the report anchor.
    pending={**old,"initialized":True,"version":FORMAT_VERSION,"dataset_updated":upd,
             "dataset_dates":dates,"source_hash":src_hash,"snapshot_hash":digest,
             "projects":ps,"alert_reference_projects":ref_projects,
             "last_changes":chg if alert else [],
             "last_reported_changes":chg if alert else old.get("last_reported_changes",old.get("last_changes",[])),
             "last_check_status":"valid_with_date_warning" if errs else ("new_change" if alert else "no_meaningful_change"),
             "last_checked_at_utc":checked,"source_errors":errs,"updated_at_utc":checked}
    PENDING.write_text(json.dumps(pending,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    STATUS.write_text("# 미국 주요 AI 데이터센터 건설 현황 감시\n\n"+f"- 기본정보 갱신일: **{upd}**\n- 전력·공정 시계열 갱신일: **{dates.get('timeline') or '미확인'}**\n- 고정 추적 프로젝트: **{len(ps)}개**\n- 의미 변화: **{len(chg)}건**\n- 알림: **{'예' if alert else '아니오'}**\n- 조회 상태: **{pending['last_check_status']}**\n- 비교 기준: 직전 의미변화 보고(누적 기준)\n- 원천 오류: **{', '.join(errs) if errs else '없음'}**\n",encoding="utf-8")
    print(f"epoch_ai_buildout top={len(ps)} changes={len(chg)} baseline={baseline} alert={alert} errors={len(errs)}")
    return 0

if __name__=="__main__":raise SystemExit(main())
