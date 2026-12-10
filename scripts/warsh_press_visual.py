#!/usr/bin/env python3
"""Isolated press-conference visual report. No upstream delivery-state writes."""
import concurrent.futures
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, date
from pathlib import Path
from zoneinfo import ZoneInfo
import warsh_visual_reports as visual

ROOT="https://www.federalreserve.gov"
CAL=ROOT+"/monetarypolicy/fomccalendars.htm"
SCOPE="press_conference"
START="2026-12-09"
STMT_RE=re.compile(r"^https://www\.federalreserve\.gov/newsevents/pressreleases/monetary(20\d{6})a\.htm$")
STATE=Path("data/warsh_press_conference_watch_state.json")
# Meeting-specific independent transcripts, not a fabricated general RSS source.
DEC_QA=(
 ("Singju Post","https://singjupost.com/transcript-fed-chairman-warsh-speaks-after-fed-raised-interest-rates/"),
 ("WSJ","https://www.wsj.com/pro/central-banking/fed-chairman-kevin-warshs-postmeeting-press-conference-a06cfb90"),
 ("Tommy X Toph","https://tommyxtopher.substack.com/p/federal-reserve-rate-hike-press-conference"),
)
MONTHS="January February March April May June July August September October November December".split()
UA="Mozilla/5.0 (compatible; KHS macro watcher/3.2)"
def normalized(s):
    return " ".join(str(s).replace("’","'").replace("–","-").replace("—","-").replace("\u00ad","").split())

def clean(raw):
    raw=re.sub(r"<(?:script|style|nav|footer|header)\b[^>]*>.*?</(?:script|style|nav|footer|header)>"," ",raw,flags=re.I|re.S)
    raw=re.sub(r"</(?:p|div|h[1-6]|li|article|section)>|<br\s*/?>","\n",raw,flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>"," ",raw))

def fetch(url,hosts,limit=8_000_000,timeout=12):
    q=urllib.request.Request(url,headers={"User-Agent":UA,"Accept-Language":"en-US,en;q=0.9"})
    with urllib.request.urlopen(q,timeout=timeout) as r:
        p=urllib.parse.urlsplit(r.geturl())
        if p.scheme!="https" or p.hostname not in hosts:raise ValueError("unexpected source redirect")
        raw=r.read(limit+1)
        if not raw or len(raw)>limit:raise ValueError("invalid source size")
        return raw,r.geturl()

def iso(ds):
    return datetime.strptime(ds,"%Y%m%d").date().isoformat()

def date_matches(text,day):
    y,m,d=map(int,day.split("-"))
    pat=rf"(?:{MONTHS[m-1]}\s+0?{d},?\s+{y}|{MONTHS[m-1][:3]}\.?\s+0?{d},?\s+{y}|{y}-{m:02d}-{d:02d})"
    return bool(re.search(pat,text,re.I))

def statement_date(u):
    m=STMT_RE.fullmatch(u)
    if not m:raise ValueError("unverified official decision URL")
    return iso(m[1])

def latest_meeting():
    today=datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    found={};official_lists=0;diagnostics=[]
    for page in (CAL,ROOT+"/recentpostings.htm"):
        try:
            raw,final=fetch(page,{"www.federalreserve.gov"})
            if final!=page:raise ValueError("official list redirect")
            local={}
            for href in re.findall(r'href=["\']([^"\']*monetary20\d{6}a\.htm)["\']',raw.decode("utf-8","replace"),re.I):
                u=urllib.parse.urljoin(page,href)
                try:day=statement_date(u)
                except ValueError:continue
                if day<=today:local[day]=u
            if local:official_lists+=1;found.update(local)
            elif page==CAL:diagnostics.append("calendar:missing_decision_links")
        except Exception as e:diagnostics.append(page.rsplit("/",1)[-1]+":"+type(e).__name__)
    # The independent monthly decision watcher is an additional candidate only;
    # never advance based on the local value without direct official validation.
    try:
        s=json.loads(Path("data/warsh_reaction_watch_state.json").read_text(encoding="utf-8"))
        u=s.get("sources",{}).get("fomc",{}).get("url")
        day=statement_date(u)
        if day<=today:found[day]=u
    except Exception:pass
    if not found:raise RuntimeError("official decision discovery failed")
    day=max(found); u=found[day]
    doc,final=fetch(u,{"www.federalreserve.gov"})
    if final!=u:raise ValueError("decision URL mismatch")
    text=normalized(clean(doc.decode("utf-8","replace")))
    if not date_matches(text[:12000],day):raise ValueError("official decision publication date missing")
    rate=rate_info(text)
    if not official_lists:raise RuntimeError("decision list lookup failed; latest publication not verified")
    print(json.dumps({"press_meeting_discovery":"verified","date":day,"source_errors":diagnostics}),flush=True)
    return day,u,text,rate

def rate_info(text):
    t=normalized(text).replace("¼","1/4").replace("½","1/2").replace("¾","3/4")
    t=re.sub(r"(?<=\d)\s+(?=\d/\d)", "-", t)
    n=r"(\d+-\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)"
    m=re.search(r"decided to (raise|lower|maintain) the target range for the federal funds rate (?:by\s+"+n+r"\s+percentage points?\s+to|at|to)\s+"+n+r"\s+to\s+"+n+r"\s+percent",t,re.I)
    if not m:raise ValueError("official target range missing")
    def number(s):
        if "-" in s:
            a,b=s.split("-");q,r=b.split("/");return float(a)+float(q)/float(r)
        if "/" in s:
            q,r=s.split("/");return float(q)/float(r)
        return float(s)
    verb=m[1].lower();a,b=number(m[3]),number(m[4])
    move=0.0 if verb=="maintain" else number(m[2])*(1 if verb=="raise" else -1)
    if not 0<=a<=b<=30 or b-a>1:raise ValueError("invalid target range")
    v=re.search(r"(\d+)\s*-\s*(\d+)\s+vote",t,re.I)
    return {"lo":a,"hi":b,"move":move,"vote":(int(v[1]),int(v[2])) if v else None}

def pdf_text(data):
    if not data.startswith(b"%PDF-"):raise ValueError("not a PDF")
    from shutil import which
    if not which("pdftotext"):
        subprocess.run(["sudo","-n","apt-get","-qq","update"],check=True,timeout=45)
        subprocess.run(["sudo","-n","apt-get","-qq","install","-y","--no-install-recommends","poppler-utils"],check=True,timeout=45)
    r=subprocess.run(["pdftotext","-layout","-","-"],input=data,capture_output=True,check=True,timeout=25)
    return r.stdout.decode("utf-8","replace")

def read_official(day):
    # The opening statement and later complete transcript may share this URL.
    url=ROOT+"/mediacenter/files/FOMCpresconf"+day.replace("-","")+".pdf"
    try:
        raw,final=fetch(url,{"www.federalreserve.gov"},20_000_000)
        if final!=url:raise ValueError("transcript redirect")
        text=pdf_text(raw)
        t=normalized(text)
        if not date_matches(t[:4000],day) or not re.search(r"press conference",t[:4000],re.I) or not re.search(r"(?:chairman|chair)\s+warsh",t,re.I):
            raise ValueError("transcript identity/date mismatch")
        if len(t)<1000:raise ValueError("transcript body incomplete")
        # A PDF with a valid signature alone is not a verified full transcript.
        answers=answer_blocks(text,official=True)
        status="full" if len(answers)>=5 and not re.search(r"transcript of .{0,90}opening statement",t[:1200],re.I) else "opening"
        return {"status":status,"url":url,"text":text,"answers":answers}
    except urllib.error.HTTPError as e:
        if e.code in (404,410):return {"status":"not_published","url":url,"text":"","answers":[]}
        return {"status":"lookup_failed","error":"HTTP "+str(e.code),"url":url,"text":"","answers":[]}
    except Exception as e:
        return {"status":"lookup_failed","error":type(e).__name__,"url":url,"text":"","answers":[]}

SPEAKER=re.compile(r"(?m)^[ \t]*((?:CHAIR(?:MAN)?\s+WARSH|KEVIN\s+WARSH|MR\.\s*WARSH)|(?:REPORTER|QUESTION|Q)|(?:[A-Z][A-Z .'-]{2,60}))\s*[:.][ \t]*(?:\(\d{2}:\d{2}:\d{2}[^)]*\)[ \t]*)?")
def answer_blocks(text,official=False):
    text=re.sub(r"(?im)^\s*(?:Page \d+ of \d+|PRELIMINARY|Chairman Warsh.s Press Conference)\s*$","",text)
    matches=list(SPEAKER.finditer(text));out=[];had_question=False;current=[]
    for i,m in enumerate(matches):
        name=normalized(m[1]).upper()
        body=normalized(text[m.end():matches[i+1].start() if i+1<len(matches) else len(text)])
        is_warsh=name in ("CHAIRMAN WARSH","CHAIR WARSH","KEVIN WARSH","MR. WARSH")
        if not is_warsh:
            if "?" in body or name in ("Q","QUESTION","REPORTER"):
                if current and len(" ".join(current))>70:out.append(" ".join(current).lower())
                current=[];had_question=True
        elif had_question:
            current.append(body)
    if current and len(" ".join(current))>70:out.append(" ".join(current).lower())
    return out

def independent_answers(name,url,day):
    p=urllib.parse.urlsplit(url)
    raw,final=fetch(url,{p.hostname},6_000_000,10)
    if urllib.parse.urlsplit(final).path.rstrip("/")!=p.path.rstrip("/"):raise ValueError("article redirect")
    text=clean(raw.decode("utf-8","replace"));norm=normalized(text)
    # These are dated independent transcriptions of the press conference.
    # A paywall, title-only landing page or search result is not evidence.
    if not date_matches(norm[:18000],day) and not re.search(r"dec\s+9,\s+2026",norm[:18000],re.I):raise ValueError("article date unverified")
    if not re.search(r"press conference|press[- ]conference|postmeeting",norm[:18000],re.I):raise ValueError("article identity unverified")
    blocks=answer_blocks(text)
    if len(blocks)<8:raise ValueError("complete independent Q&A body unavailable")
    return {"name":name,"url":final,"answers":blocks}

# Conservative clause-level gates. No claim derived from the reporter's question.
# Q labels preserve the supplied Dec 9 memo order only for that meeting.
RULES=(
 ("policy_curve","정책 대응 지연 지적",("behind the curve",r"wrong",r"too high"),"정책 대응이 뒤처졌다는 지적을 부인하고 높은 물가에 대응할 준비가 됐다고 설명."),
 ("email","대통령 이메일",("email",r"(?:did not|didn't|never|not)\s+(?:receive|get)|(?:wasn't|was not)\s+(?:a recipient|on)"),"대통령 이메일을 자신은 받지 않았다고 설명."),
 ("independent","통화정책 독립",("independent does not mean isolated",r"conduct of monetary policy"),"정책 독립을 재확인하면서 정부와의 의견 교환은 배제하지 않음."),
 ("wealth","자산효과와 시장",("top half",r"(?:bond market|bond markets)",r"(?:foreign exchange|commodity markets)"),"상위 절반 가계의 자산 증가가 소비에 영향을 주지만 채권·외환·상품을 함께 판단."),
 ("next","다음 회의 정책 기준",("jackson hole",r"(?:seven|7)\s*(?:and a half|and-a-half|½|1/2|\s*weeks)",r"(?:forecast|standard|criteria)"),"다음 회의에서도 잭슨홀 물가 기준을 적용한다는 설명; 추가 인상 확약은 아님."),
 ("cyber","AI·사이버 위험",("cyber",r"(?:government|agencies|counterparts|institutions)",r"(?:risk|resilien|vulnerab)"),"인공지능 관련 금융시스템 위험에 대응하고 관계기관과 취약점·복원력을 점검."),
 ("purchasing","구매력과 생활비",("cheap money","stable money","purchasing power"),"저렴한 자금보다 물가 안정과 실질 구매력 보전을 강조."),
 ("transmission","물가와 긴축 전달",("inflation",r"(?:not getting worse|not gotten worse|not worsening|not get worse)",r"(?:real economy|transmission|financial conditions)"),"물가가 높지만 악화되고 있지는 않으며 긴축의 실물경제 효과를 확인할 필요가 있다고 설명."),
 ("productivity","AI와 장기 생산성",("productivity",r"potential (?:growth|gdp)",r"(?:inflation|next few quarters|policy conjuncture)"),"장기 잠재성장 개선을 인정하되 단기 정책 판단은 물가를 중시."),
 ("housing","주택·저신용 기업",("data centers",r"(?:10-year|10 year|ten-year)",r"(?:housing|mortgage)",r"(?:credits are lower|lower credit|credit.*lower)"),"9월 이후 장기금리는 큰 변화가 없고 데이터센터 등 일부 저신용 부문에 긴축 부담이 집중된다고 설명."),
 ("calendar","대통령 통화 일정",("schedule",r"phone calls",r"(?:events transpire|gets interrupted|come in|go out)"),"공개 일정은 예정된 일정이며 별도 전화가 오갈 수 있다고 설명."),
 ("debate","연준 내부 토론",("family fight",r"(?:notes down|putting their notes|real time|real-time)"),"위원들 간 활발한 실시간 토론이 있었다고 설명."),
 ("jobs","손익분기 고용",("zero",r"(?:labor force|labour force)",r"(?:claims|unemployment)",r"(?:not sure|don't know|uncertain|higher than|more than|above)"),"고용 손익분기 증가폭은 0보다 높지만 불확실하며 노동력 증가가 크지 않다고 설명."),
 ("stance","긴축 시차·소통",("long and variable lags",r"(?:hard-pressed|hard pressed|not.*tight)",r"(?:communications|communication).*2027|2027.*(?:communications|communication)"),"긴축 효과는 시차를 두고 나타나며 전반적 금융여건은 충분히 긴축적이지 않다는 평가; 2027년 소통 방식 변경 예정."),
)

def qa_facts(sources):
    # Require each claim in one chair answer; questions and unrelated answers cannot supply evidence.
    verified=[]; unique=[]; fingerprints=set()
    for src in sources:
        fingerprint=hashlib.sha256(" ".join(src["answers"]).encode()).hexdigest()
        # A copied full transcription is not a second independent evidence body.
        if fingerprint in fingerprints and src["name"]!="연준 공식 전문":continue
        fingerprints.add(fingerprint);unique.append(src)
    for i,(key,title,pats,ko) in enumerate(RULES,1):
        supporting=[]
        for src in unique:
            b=src["answers"]
            if any(all(re.search(p,w,re.I) for p in pats) for w in b):supporting.append(src["name"])
        if "연준 공식 전문" in supporting or len(set(supporting))>=2:
            verified.append({"key":key,"index":i,"title":title,"summary":ko,"sources":supporting})
    return verified

def opening_facts(text,day):
    t=normalized(text).lower()
    # Numeric extraction is conditional on the actual same-date official body.
    def number(p):
        m=re.search(p,t,re.I)
        return float(m[1]) if m else None
    head=number(r"12-month change in pce prices (?:rose at|was|of)\s*([\d.]+)\s*percent")
    core=number(r"core prices\s*(?:rose at|were|was|of)?\s*([\d.]+)\s*percent")
    breadth=None
    count=re.search(r"(\d+)\s+individual components of pce",t)
    # The Dec. opening reads the percentages in words.
    m=re.search(r"(fifty-two|[\d.]+)\s+percent of those goods and services showed price increases above 3 percent.{0,180}?(?:the\s+)(thirty-two|[\d.]+)\s+percent level",t)
    if count and m:
        conv=lambda s:52.0 if s=="fifty-two" else 32.0 if s=="thirty-two" else float(s)
        breadth={"count":int(count[1]),"now":conv(m[1]),"prior":conv(m[2])}
    facts=[]
    if re.search(r"labor market.{0,45}close to full employment",t):facts.append("고용: 완전고용에 가까운 노동시장이라는 의장 평가.")
    if re.search(r"inflation.{0,45}(?:remained too high|too high)",t):facts.append("물가: 높은 물가가 여전히 정책의 핵심 제약.")
    if re.search(r"10-year yields are basically flat",t):facts.append("9월 이후 10년물 수익률은 대체로 보합이라는 의장 평가.")
    if re.search(r"spreads on the lowest-rated corporate bonds have increased",t):facts.append("최저등급 회사채 신용스프레드 확대 → 저신용 기업 차입 부담 증가.")
    if re.search(r"dollar has appreciated by nearly 5 percent on a trade-weighted basis",t):facts.append("9월 이후 무역가중 달러 약 5% 상승 → 수입물가 하방 압력이라는 평가.")
    if re.search(r"hard-pressed to characterize overall financial conditions as tight",t):facts.append("금융여건은 일부 부문에서 크게 긴축됐으나 전체적으로 충분히 긴축적이지 않다는 평가.")
    if re.search(r"decline in inflation compensation",t):facts.append("시장 기대물가 하락은 긍정적이나 실물경제의 가격·행동 변화가 최종 검증 대상.")
    if re.search(r"real gdp advanced in the third quarter at an annual rate over 4 percent",t):facts.append("3분기 실질 GDP 연율 4% 초과, 4분기도 강하다는 의장 설명.")
    if re.search(r"did not submit a dot of my own",t):facts.append("의장 개인의 점도표는 미제출. 위원 전망과 워시 개인 전망 구분.")
    if re.search(r"underlying inflation is moving to our objective, clearly and at sufficient speed",t):facts.append("잭슨홀 기준: 기조 물가가 2% 목표로 명확하고 충분히 빠르게 하락하는지 확인.")
    if re.search(r"task forces.{0,250}(?:changes|conduct of monetary policy)",t):facts.append("태스크포스 결과와 통화정책 운영 개선 검토 예정; 확정 제도 변경은 아님.")
    forecast={}
    for k,p in (
        ("gdp",r"real gdp rises at ([\d.]+) percent this year and ([\d.]+) percent next year"),
        ("pce",r"total pce inflation runs at ([\d.]+) percent this year,? falling to ([\d.]+) percent next year"),
        ("unemp",r"unemployment rate ends this year at ([\d.]+) percent and next year,?.{0,35}?at ([\d.]+)(?: percent|\.)")):
        m=re.search(p,t,re.I)
        if m:forecast[k]=[float(m[1]),float(m[2])]
    rate_next=number(r"appropriate federal funds rate to rise to ([\d.]+) percent at the end of next year")
    if rate_next is not None:forecast["next_rate"]=rate_next
    return {"headline":head,"core":core,"breadth":breadth,"facts":facts,"forecast":forecast}

def source_links(sources):
    return " · ".join(f'<a href="{html.escape(s["url"],quote=True)}">{html.escape(s["name"])}</a>' for s in sources)

def make_report(day,stmt_url,rate,official,qa,sources,stage):
    a,b,move=rate["lo"],rate["hi"],rate["move"]
    direction="긴축 강화" if move>0 else "완화 방향" if move<0 else "금리 동결"
    status={"statement":"성명 기준 예비판","opening":"공식 개회사","combined":"개회사·질의응답","qa":"질의응답 추가 확인"}[stage]
    lines=["[Warsh 기자회견 · 반응함수 변화]",f"기준: {day} (미국 현지일) | {status}","<b>핵심 판정</b>",
           f"• 정책금리 {a-move:.2f}~{b-move:.2f}% → {a:.2f}~{b:.2f}% ({move*100:+.0f}bp) | {direction}"]
    if rate["vote"]:lines.append(f"• 표결: 찬성 {rate['vote'][0]}명 · 반대 {rate['vote'][1]}명")
    lines+=["• 금리 결정은 확정, 다음 회의 인상·인하 여부는 확정되지 않음."]
    charts=[]
    if stage!="qa":
        c=visual.chart("정책금리 목표범위 중간값",[("직전",round((a+b)/2-move,3)),("이번",round((a+b)/2,3))],"%")
        if c:charts.append(c)
    if official["text"] and stage!="qa":
        op=opening_facts(official["text"],day)
        lines.append("<b>현재 숫자·변화</b>")
        if op["headline"] is not None and op["core"] is not None:
            lines.append(f"• PCE(개인소비지출 물가) 전년비 종합 {op['headline']:.1f}% · 근원 {op['core']:.1f}%")
        if op["breadth"]:
            x=op["breadth"]
            lines.append(f"• PCE {x['count']}개 항목 중 3% 초과 상승 비중: 팬데믹 전 20년 {x['prior']:.0f}% → 최근 12개월 {x['now']:.0f}% ({x['now']-x['prior']:+.0f}%p)")
            c=visual.chart("물가 3% 초과 항목 비중", [("팬데믹 전 20년",x["prior"]),("최근 12개월",x["now"])],"%","#087ca1","bar")
            if c:charts.append(c)
        if op["headline"] is not None and op["core"] is not None:
            c=visual.chart("현재 PCE 전년비와 물가 목표 비교",[("목표",2.0),("종합",op["headline"]),("근원",op["core"])],"%","#087ca1","bar")
            if c:charts.append(c)
        forecast=op["forecast"];yr=int(day[:4])
        for k,label in (("gdp","실질 GDP"),("pce","종합 PCE"),("unemp","실업률")):
            if k in forecast:
                p,q=forecast[k]
                lines.append(f"• 의장이 인용한 SEP 중앙값 전망: {label} {yr}년 {p:.1f}% → {yr+1}년 {q:.1f}% ({q-p:+.1f}%p).")
        if "next_rate" in forecast:lines.append(f"• {yr+1}년 말 위원 정책금리 전망 중앙값 {forecast['next_rate']:.1f}% — 워시 개인 전망·확정 일정 아님.")
        lines.extend("• "+x for x in op["facts"])
    if qa:
        lines.append("<b>질의응답 핵심 변화</b>")
        for q in qa:
            n=f"Q{q['index']} " if day==START else ""
            lines.append("• "+n+q["title"]+": "+q["summary"])
        lines.append(f"• 규칙상 확인된 정책 주제 {len(qa)}개. 미확인 질의·세부 표현은 자동 확정하지 않음.")
    if official["status"]!="full":
        lines.append("<b>원문 확인 상태</b>")
        if official["status"]=="opening":
            lines.append("• 연준 PDF 개회사만 확인; 공식 질의응답 전문은 아직 확인되지 않음.")
        elif official["status"]=="not_published":
            lines.append("• 공식 PDF 주소에 아직 문서가 없음. 기자회견 실제 발언 미확인.")
        else:lines.append("• 공식 PDF 조회 또는 검증 실패. 미공개로 단정하지 않음.")
        if qa:lines.append("• 질의응답은 두 독립 전사 원문에서 일치한 내용만 표시.")
        else:lines.append("• 질의응답 추가 검증 중. 확인되지 않은 메모를 확정 발언으로 발송하지 않음.")
    lines+=["<b>쉽게 보면</b>",
      ("• 높은 금리는 기업 차입비용·증시 할인율에 부담. 실제 영향은 신용등급·자금조달·이익 전망에 따라 다름." if move>0 else "• 현재 금리 결정과 향후 정책경로는 별개. 물가·고용의 지속성을 확인."),
      "• 2년물·실질금리·저등급 회사채 신용스프레드·근원 PCE 3/6개월 연율을 함께 확인.",
      "• 향후 회의 판단은 발표 당시 공식 조건과 실제 데이터로 구분.",
      "<b>원천</b>",source_links([{"name":"연준 성명","url":stmt_url}]+([{"name":"연준 기자회견 PDF","url":official["url"]}] if official["text"] else [])+sources)]
    return "\n".join(lines),charts

def dashboard_data(day,rate,official,qa,stage):
    op=opening_facts(official.get("text") or "",day)
    # Q&A supplement is not a reason to drop the same-meeting verified data.
    return {"day":day,"rate":rate,"opening":op,"qa":qa,"stage":stage,
            "official_status":official["status"]}


def render_dashboard(data):
    """Numeric-first mobile dashboard; no chart-free Q&A branch."""
    import io
    import math
    from functools import lru_cache
    Image,ImageDraw,ImageFont,(normal,bold)=visual.dependencies()
    W=1200
    bg="#edf2f7"; ink="#163047"; muted="#5b7083"; red="#ae3343"; teal="#13796b"; blue="#246da4"; gray="#8799aa"
    im=Image.new("RGB",(W,4600),bg); d=ImageDraw.Draw(im)
    @lru_cache(maxsize=64)
    def font(n,b=False):return ImageFont.truetype(bold if b else normal,n)
    def t(x,y,s,n=28,color=ink,b=False,anchor=None):
        d.text((x,y),str(s),font=font(n,b),fill=color,anchor=anchor)
    def wrap(s,width,n=26,b=False):
        out=[];line=""
        for ch in str(s):
            if line and d.textlength(line+ch,font=font(n,b))>width:
                out.append(line.rstrip());line=""
            line+=ch
        if line:out.append(line.rstrip())
        return out
    def lines(x,y,ss,n=25,color=ink,b=False,step=None):
        step=step or n+10
        for q in ss:t(x,y,q,n,color,b);y+=step
        return y
    def panel(x,y,w,h):
        d.rounded_rectangle((x,y,x+w,y+h),radius=20,fill="white",outline="#dce5ed",width=2)
    def bar(x,y,w,v,maximum,color):
        d.rounded_rectangle((x,y,x+w,y+22),radius=10,fill="#e8eef4")
        if v>0:
            end=x+w*min(v/maximum,1)
            d.rounded_rectangle((x,y,max(x+4,end),y+22),radius=10,fill=color)
    rate=data["rate"]; a,b,move=rate["lo"],rate["hi"],rate["move"]; op=data["opening"]; qa=data["qa"]
    day=data["day"]; stage=data["stage"]; status=data["official_status"]
    direction="긴축 강화" if move>0 else "완화 방향" if move<0 else "금리 동결"
    accent=red if move>0 else teal if move<0 else blue
    def fmt(v):return f"{v:.2f}"
    stage_text={"statement":"성명 기준","opening":"개회사","combined":"개회사·질의응답","qa":"질의응답 추가 확인"}[stage]
    d.rectangle((0,0,W,145),fill=ink)
    t(38,18,"Warsh 반응함수  /  미국 연준",25,"#b9d3e7",True)
    t(38,53,"FOMC 기자회견",48,"white",True)
    t(1162,101,f"{day}  |  {stage_text}  ·  미국 현지일",25,"#d6e5f1",False,"ra")
    y=163; panel(32,y,1136,220)
    t(56,y+15,"실제 정책금리 결정",27,muted,True)
    t(60,y+53,"직전",24,muted)
    t(60,y+84,f"{fmt(a-move)}~{fmt(b-move)}%",43,ink,True)
    t(437,y+86,"→",45,gray,True)
    t(510,y+53,"이번",24,muted)
    t(510,y+84,f"{fmt(a)}~{fmt(b)}%",43,ink,True)
    t(1136,y+65,f"{move*100:+.0f}bp",54,accent,True,"ra")
    t(1136,y+132,direction,29,accent,True,"ra")
    vote=rate.get("vote")
    if vote and sum(vote)>0:
        yes,no=vote;total=yes+no
        t(60,y+168,f"표결  {yes} : {no}",25,ink,True)
        x0,x1=330,790; w=x1-x0; z=x0+w*yes/total
        d.rounded_rectangle((x0,y+173,x1,y+193),radius=9,fill=gray)
        if yes:d.rounded_rectangle((x0,y+173,z,y+193),radius=9,fill=blue)
        if no:d.rectangle((z,y+173,x1,y+193),fill=red)
        t(810,y+168,"찬성 / 반대",22,muted)
    else:t(60,y+168,"표결 수치 미확인",25,muted)
    y+=238
    # The two bar panels use independent zero-based scales and actual values.
    # Historical 32% is not the previous month's rate.
    h=310;panel(32,y,559,h);panel(609,y,559,h)
    t(54,y+15,"PCE 물가와 2% 목표",30,ink,True)
    t(54,y+54,"전년비 · 2%는 종합 물가 목표",23,muted)
    pce=[("연준 목표",2.0,gray),("종합",op.get("headline"),blue),("근원",op.get("core"),red)]
    valid=[v for _,v,_ in pce if isinstance(v,(int,float)) and math.isfinite(v)]
    maximum=max(5.0,max(valid,default=2.0)*1.08)
    for i,(label,v,color) in enumerate(pce):
        yy=y+97+i*65
        t(54,yy,label+(f"  (목표 대비 {v-2:+.1f}%p)" if i and isinstance(v,(int,float)) and math.isfinite(v) else ""),24,ink,True)
        if isinstance(v,(int,float)) and math.isfinite(v):
            t(564,yy,f"{v:.1f}%",30,color,True,"ra")
            bar(54,yy+34,510,v,maximum,color)
            if v<0:t(54,yy+34,"음수 · 값으로 표시",20,muted)
        else:t(564,yy,"미확인",25,muted,False,"ra")
    t(631,y+15,"3% 초과 물가 확산",30,ink,True)
    breadth=op.get("breadth")
    if breadth and 0<=breadth["prior"]<=100 and 0<=breadth["now"]<=100:
        t(631,y+54,f"PCE 구성 {breadth['count']}개 항목 중 비중",23,muted)
        for i,(label,v,color) in enumerate([("팬데믹 전 20년",breadth["prior"],gray),("최근 12개월",breadth["now"],red)]):
            yy=y+99+i*70;t(631,yy,label,24,ink);t(1140,yy,f"{v:.0f}%",31,color,True,"ra");bar(631,yy+33,509,v,100,color)
        dv=breadth["now"]-breadth["prior"]
        t(631,y+253,f"{dv:+.0f}%p  |  장기 과거 대비",28,red if dv>0 else teal if dv<0 else muted,True)
    else:
        lines(631,y+95,wrap("공식 원문에서 비교 수치 미확인. 임의 숫자를 표시하지 않습니다.",505,27),27,muted)
    y+=h+18
    # Current assessment is qualitative, not a fabricated hawkishness score.
    facts=op.get("facts") or []
    axes=[]
    def has(s):return any(s in x for x in facts)
    if has("완전고용"):axes.append(("고용","완전고용 근접","의장 평가",blue))
    if has("높은 물가"):axes.append(("물가","2% 목표 상회","긴축 판단의 제약",red))
    if has("충분히 긴축적이지"):axes.append(("금융여건","긴축 수준 불충분","의장 평가",red))
    if has("신용스프레드 확대"):axes.append(("저등급 회사채","금리차 확대","자금조달 부담",red))
    if has("무역가중 달러"):axes.append(("달러","약 +5%","9월 결정 이후",blue))
    if has("10년물"):axes.append(("10년물","대체로 보합","9월 결정 이후",muted))
    if axes:
        for offset in range(0,len(axes),3):
            for i,(label,val,detail,color) in enumerate(axes[offset:offset+3]):
                x=32+i*384;panel(x,y,368,128)
                t(x+17,y+11,label,23,muted,True)
                lines(x+17,y+43,wrap(val,334,29,True),29,color,True,33)
                t(x+17,y+99,detail,21,muted)
            y+=144
    # Forecasts by calendar year: not changes between SEP publication vintages.
    forecast=op.get("forecast") or {}
    pairs=[(label,forecast[k]) for k,label in (("gdp","실질 GDP"),("unemp","실업률"),("pce","종합 PCE")) if k in forecast]
    if pairs or "next_rate" in forecast:
        hh=78+len(pairs)*49+(47 if "next_rate" in forecast else 0)+16
        panel(32,y,1136,hh);t(56,y+14,"의장이 인용한 경제전망 중앙값",29,ink,True)
        yr=int(day[:4]);t(1135,y+20,f"{yr}년 → {yr+1}년 전망",23,muted,False,"ra")
        yy=y+67
        for label,(v1,v2) in pairs:
            t(58,yy,label,26,muted,True);t(400,yy,f"{v1:.1f}% → {v2:.1f}%",30,ink,True)
            t(1135,yy,f"{v2-v1:+.1f}%p",29,blue,True,"ra")
            yy+=49
        if "next_rate" in forecast:
            t(58,yy,f"{yr+1}년 말 정책금리 전망",25,muted,True)
            t(1135,yy,f"{forecast['next_rate']:.1f}%  |  확정 일정 아님",27,ink,True,"ra")
        y+=hh+18
    # Put a short decision interpretation before details.
    panel(32,y,1136,128)
    t(56,y+15,"다음 정책 방향",28,ink,True)
    t(1138,y+15,"다음 회의 미확정",28,accent,True,"ra")
    message=("물가 안정이 충분히 확인되는지가 관건. 금리·신용 부담은 지속 여부를 확인." if move>0 else
             "향후 물가·고용과 금융여건을 함께 확인. 현재 결정만으로 다음 회의를 확정할 수 없음.")
    lines(56,y+60,wrap(message,1090,26),26,muted)
    y+=146
    # Supplement contains only newly verified Q&A. Keep details visible but
    # below the numerical dashboard, with short two-column topic cards.
    if qa:
        t(35,y,"질의응답  |  "+("이번 추가 확인" if stage=="qa" else "확인된 내용")+f" {len(qa)}개",31,ink,True);y+=48
        for i in range(0,len(qa),2):
            batch=qa[i:i+2];cards=[]
            for q in batch:
                title=(f"Q{q['index']} " if day==START else "")+q["title"]
                cards.append((wrap(title,510,27,True),wrap(q["summary"],510,25)))
            hh=max(112,max(18+len(a1)*34+10+len(a2)*34+15 for a1,a2 in cards))
            for j,(head,body) in enumerate(cards):
                x=32+j*577;panel(x,y,559,hh)
                yy=lines(x+20,y+12,head,27,blue,True,34)+8
                lines(x+20,yy,body,25,ink,False,34)
            y+=hh+12
    note={"full":"연준 공식 전문 확인","opening":"공식 개회사 확인 · 질의응답 전문 확인 전","not_published":"공식 PDF 미확인","lookup_failed":"공식 PDF 조회 실패"}[status]
    t(36,y+8,"자료: "+note,22,muted,True)
    y=lines(36,y+43,wrap("의장의 평가·위원 전망과 확정된 정책 결정을 구분. 미확인 숫자 및 질의는 보간·추정하지 않음. 원문 링크는 메시지 캡션.",1125,22),22,muted)+20
    if y>4600:raise ValueError("dashboard exceeds image limit")
    im=im.crop((0,0,W,y))
    if im.width+im.height>10000 or im.height>im.width*20:raise ValueError("Telegram photo dimensions invalid")
    buf=io.BytesIO();im.save(buf,"PNG",optimize=True);png=buf.getvalue()
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png)>9_500_000:raise ValueError("dashboard PNG invalid")
    return png


def dashboard_deliver(key,msg,charts,data,base):
    # Isolate the new renderer in this one process; never modify common files.
    original=visual.render
    try:
        visual.render=lambda *_args,**_kwargs:render_dashboard(data)
        return route_scope(lambda:visual.deliver(SCOPE,key,msg,base.TOKEN,base.CHAT,base.BOT,charts,
                           "공식 원문 기반 수치와 변화 방향"))
    finally:
        visual.render=original


def read_state():
    if not STATE.exists():return {}
    s=json.loads(STATE.read_text(encoding="utf-8"))
    if not isinstance(s,dict):raise RuntimeError("press conference state invalid")
    return s

def save_state(s):
    STATE.parent.mkdir(parents=True,exist_ok=True)
    tmp=STATE.with_suffix(".json.tmp")
    s["updated_at_utc"]=datetime.now(timezone.utc).isoformat()
    tmp.write_text(json.dumps(s,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    os.replace(tmp,STATE)

def route_scope(fn):
    old=visual.TOPICS
    try:
        visual.TOPICS=old|{SCOPE}
        return fn()
    finally:visual.TOPICS=old

def choose_stage(day,official_status,qa,journal,old):
    sent=journal["sent"];pending=journal["pending"]
    prefix=day+":"
    if any(k.startswith(prefix) for k in pending):
        raise RuntimeError("press conference delivery unresolved — no automatic resend")
    if old.get("generic_pending_key")==day+"|press-conference" and old.get("generic_delivery_status") in ("sending","delivery_uncertain"):
        raise RuntimeError("legacy press conference delivery unresolved")
    keys={k[len(prefix):] for k in sent if k.startswith(prefix)}
    # Durable event keys encode only the verified topics sent with that image.
    # A later official full transcript can add missing topics, but never replay
    # already-confirmed Q&A or the same opening.
    covered=set()
    for k in keys:
        if k.startswith(("combined:","qa:")):covered.update(k.split(":",1)[1].split("+"))
    fresh=[q for q in qa if q["key"] not in covered]
    opened="opening" in keys or any(k.startswith("combined:") for k in keys)
    already_generic=old.get("generic_sent_key")==day+"|press-conference" and old.get("generic_delivery_status")=="confirmed"
    if fresh and (opened or official_status in ("opening","full")):
        stage="qa" if opened else "combined"
        return stage,stage+":"+"+".join(sorted(q["key"] for q in fresh)),fresh
    if official_status in ("opening","full") and not opened:return "opening","opening",[]
    if official_status in ("not_published","lookup_failed") and not keys and not already_generic:return "statement","statement",[]
    return None,None,[]

def main(base):
    self_test()
    old=read_state()
    day,url,text,rate=latest_meeting()
    # Preserve all legacy October receipts and avoid replay of historical meetings.
    if day<START:
        raise RuntimeError("latest official calendar has not reached the verified December meeting")
    if old.get("meeting_date","")>day:raise RuntimeError("press conference source regressed")
    official=read_official(day)
    sources=[];errors=[]
    if official["status"]=="full":sources.append({"name":"연준 공식 전문","url":official["url"],"answers":official["answers"]})
    if day==START and official["status"]!="full":
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            futures={pool.submit(independent_answers,n,u,day):n for n,u in DEC_QA}
            for f in concurrent.futures.as_completed(futures):
                try:sources.append(f.result())
                except Exception as e:errors.append(futures[f]+":"+type(e).__name__)
    qa=qa_facts(sources)
    # A full official Q&A with unfamiliar wording is not fabricated; report the
    # verified opening and keep the Q&A parsing status explicit.
    ready=bool(qa and (official["status"]=="full" or len(sources)>=2))
    _,journal=route_scope(lambda:visual.remote(SCOPE))
    # Recover local receipt metadata from durable remote state after a runner
    # stopped between send completion and its final state-file commit.
    for k,r in journal["sent"].items():
        if isinstance(r,dict) and r.get("recipient_verified") is True and r.get("photo_verified") is True and type(r.get("message_id")) is int and r["message_id"]>0:
            old.setdefault("press_visual_receipts",{})[k]={"message_id":r["message_id"],"photo_verified":True,"recipient_verified":True}
    stage,event_key,selected=choose_stage(day,official["status"],qa if ready else [],journal,old)
    if stage:
        refs=[{"name":s["name"],"url":s["url"]} for s in sources if s["name"]!="연준 공식 전문" and any(s["name"] in q["sources"] for q in selected)]
        msg,charts=make_report(day,url,rate,official,selected,refs,stage)
        data=dashboard_data(day,rate,official,selected,stage)
        result=dashboard_deliver(day+":"+event_key,msg,charts,data,base)
        if not result.get("photo_verified") or not result.get("recipient_verified") or type(result.get("message_id")) is not int:
            raise RuntimeError("press conference photo receipt unverified")
        old.setdefault("press_visual_receipts",{})[day+":"+event_key]={"message_id":result["message_id"],"photo_verified":True,"recipient_verified":True}
    elif os.getenv("GITHUB_EVENT_NAME")=="push":
        # Real-source render only; no Telegram send and no format-only replay.
        data=dashboard_data(day,rate,official,qa,"qa" if qa else "opening" if official["text"] else "statement")
        png=render_dashboard(data)
        print(json.dumps({"press_dashboard_preview":"verified_png","sent":False,"bytes":len(png),
                          "rate":rate,"headline":data["opening"]["headline"],"core":data["opening"]["core"],
                          "breadth":data["opening"]["breadth"],"forecast":data["opening"]["forecast"],
                          "qa_count":len(qa)},ensure_ascii=False),flush=True)
    # A successful source check is not a new successful delivery. Retain the
    # previous generic receipt fields, and persist new content receipts separately.
    if old.get("meeting_date") and old["meeting_date"]!=day:
        old.setdefault("press_prior_source_history",{})[old["meeting_date"]]={"transcript":old.get("transcript"),"official_status":old.get("press_official_status")}
        old["transcript"]=None
    old.update({"meeting_date":day,"meeting_page":ROOT+"/monetarypolicy/fomcpresconf"+day.replace("-","")+".htm",
                "press_official_status":official["status"],"press_qa_verified_topics":[q["key"] for q in qa],
                "press_qa_source_errors":errors,"press_qa_status":"verified_topics" if ready else "unverified_or_incomplete"})
    if official["text"]:old["transcript"]=official["url"]
    old["sent"]=bool(stage)
    save_state(old)
    print(json.dumps({"press_visual_status":"confirmed" if stage else "no_new_stage",
        "meeting_date":day,"official_status":official["status"],"stage":stage,"qa_verified_count":len(qa),
        "qa_source_errors":errors,"official_error":official.get("error"),"sent":bool(stage)},ensure_ascii=False),flush=True)
    if official["status"]=="lookup_failed":raise RuntimeError("official PDF lookup failed; not a no-publication result")

def self_test():
    d=START; url=ROOT+"/newsevents/pressreleases/monetary20261209a.htm"
    r=rate_info("approved the following statement for release by a 12-0 vote: The Committee decided to raise the target range for the federal funds rate by 1/4 percentage point to 4 to 4-1/4 percent.")
    assert r=={"lo":4.0,"hi":4.25,"move":.25,"vote":(12,0)}
    assert statement_date(url)==d
    op=opening_facts("The most recent headline numbers show the 12-month change in PCE prices rose at 3.8 percent, and core prices 3.3 percent. If I were to look at the 199 individual components of PCE price measures over the past 12 months, what do we find? Fifty-two percent of those goods and services showed price increases above 3 percent. That is still well above the 32 percent level",d)
    assert op["headline"]==3.8 and op["core"]==3.3 and op["breadth"]=={"count":199,"now":52.0,"prior":32.0}
    txt="CHAIRMAN WARSH. Welcome everyone.\nREPORTER: Are you independent?\nCHAIRMAN WARSH. Independent does not mean isolated. The conduct of monetary policy is independent and always will be."
    blocks=answer_blocks(txt);assert len(blocks)==1
    assert not qa_facts([{"name":"one","answers":blocks}])
    assert not qa_facts([{"name":"one","answers":blocks},{"name":"two","answers":blocks}])
    assert qa_facts([{"name":"one","answers":blocks},{"name":"two","answers":[blocks[0]+" we remain committed."]}])[0]["key"]=="independent"
    assert not qa_facts([{"name":"연준 공식 전문","answers":["Reporter asks whether independence does not mean isolated."]}])
    assert not qa_facts([{"name":"연준 공식 전문","answers":["Independent does not mean isolated.","The conduct of monetary policy is independent."]}])
    assert date_matches("December 09, 2026",d) and not date_matches("December 10, 2026",d)
    j={"sent":{},"pending":{}}
    q=[{"key":"independent"}]
    assert choose_stage(d,"opening",[],j,{})[0]=="opening"
    assert choose_stage(d,"opening",q,j,{})[0]=="combined"
    j["sent"][d+":opening"]={}
    assert choose_stage(d,"opening",[],j,{})[0] is None
    assert choose_stage(d,"full",q,j,{})[0]=="qa"
    j["sent"][d+":qa:independent"]={}
    assert choose_stage(d,"full",q,j,{})[0] is None
    assert choose_stage(d,"full",q+[{"key":"jobs"}],j,{})[2]==[{"key":"jobs"}]
    j["pending"][d+":qa:jobs"]={}
    try:choose_stage(d,"full",q,j,{})
    except RuntimeError:pass
    else:raise AssertionError("ambiguous send replayed")
    fixture={"status":"opening","text":"The most recent headline numbers show the 12-month change in PCE prices rose at 3.8 percent, and core prices 3.3 percent. If I were to look at the 199 individual components of PCE price measures over the past 12 months, what do we find? Fifty-two percent of those goods and services showed price increases above 3 percent. That is still well above the 32 percent level"}
    for stage in ("opening","qa","combined"):
        data=dashboard_data(d,r,fixture,[],stage)
        assert data["opening"]["breadth"]["now"]==52 and data["opening"]["headline"]==3.8
        assert data["rate"]["move"]==.25
    missing=dashboard_data(d,r,{"status":"lookup_failed","text":""},[],"qa")
    assert missing["opening"]["headline"] is None and missing["opening"]["breadth"] is None
    print('{"press_visual_regression":"passed","checks":"official date,rate,breadth,answer attribution,two sources,stages,dedup,uncertain lock,all-stage dashboard data,missing-data guard"}',flush=True)
