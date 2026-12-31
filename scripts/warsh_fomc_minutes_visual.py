"""FOMC minutes only: section-bound facts and numeric-first PNG. No shared edits."""
import calendar
import hashlib
import html
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta

VIEWS = "Policymakers' Discussion of Current Conditions, the Economic Outlook, and Monetary Policy Considerations"
LEGACY_VIEWS = "Participants' Views on Current Conditions and the Economic Outlook"
KIND = "fomc_minutes"
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value="
MONTH = "|".join(calendar.month_name[1:])
N = r"(\d+-\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)"

def norm(s):
    return " ".join(s.replace("’","'").replace("–","-").replace("—","-").split())

def number(s):
    if "-" in s:
        a,b=s.split("-",1)
        return float(a)+number(b)
    if "/" in s:
        a,b=s.split("/")
        return float(a)/float(b)
    return float(s)

def part(text,a,b):
    i=text.find(a);j=text.find(b,i+len(a)) if i>=0 else -1
    if i<0 or j<0:raise ValueError("minutes section missing: "+a)
    return text[i+len(a):j]

def prices(staff):
    # This is the data vintage available at the meeting, not current BEA data.
    pattern=r"(?:rose|moved up|edged up|increased|stepped up|declined|fell|eased|moved down|was|stood|remained)(?:\s+to|\s+at)?\s+(\d+(?:\.\d+)?) percent in ("+MONTH+r")"
    i=staff.lower().find("core pce")
    if i<0:return None
    a=re.search(pattern,staff[:i],re.I)
    b=re.search(pattern,staff[i:i+650],re.I)
    # The preceding passage must actually discuss PCE, not another rate.
    if not a or not b or a[2]!=b[2] or "personal consumption expenditures" not in staff[:i].lower():
        return None
    return {"month":a[2],"headline":float(a[1]),"core":float(b[1])}

RULES = [
 ("hikes","policy",r"almost all participants judged that further increases in the target range for the federal funds rate would likely be appropriate under their baseline outlooks","거의 모든 참가자: 기본 전망에서 추가 인상 필요"),
 ("larger","policy",r"a couple of participants judged that increases in the target range larger than 25 basis points could become appropriate if inflation failed to show convincing progress toward 2 percent","두어 명: 물가 둔화 미흡 시 25bp 초과 인상 가능"),
 ("fifty","policy",r"a couple of participants indicated that they saw some merit in an increase of 50 basis points.{0,180}?25 basis points.{0,60}?appropriate","두어 명: 이번 50bp 인상도 검토했으나 25bp가 적절하다고 판단"),
 ("stalled","policy",r"most participants assessed that progress on lowering inflation toward the Committee's 2 percent goal had stalled","대부분: 물가 2% 복귀 진전 정체"),
 ("not_restrictive","policy",r"many participants observed that financial conditions had tightened.{0,150}?were not restraining aggregate demand","많은 참가자: 금융여건은 긴축됐으나 총수요 억제에는 부족"),
 ("neutral","policy",r"several participants noted that they had raised their estimates of the neutral rate.{0,150}?higher policy rate","여러 명: 투자·생산성 증가를 반영해 중립금리 추정 상향"),
 ("dc_inputs","views",r"participants generally observed that the demand for inputs used in the data center buildout was driving up prices for related goods and services","대체로: 데이터센터 투입재 수요가 관련 재화·서비스 가격을 높임"),
 ("near_term","views",r"with global energy markets still not normalized, AI investment demand still strong, and new tariffs announced.{0,180}?participants generally assessed that the inflationary pressures would likely continue in the near term","대체로: 에너지·AI 투자·새 관세로 단기 물가 압력 지속"),
 ("upside","views",r"almost all participants viewed inflation risks as elevated and tilted to the upside","거의 모두: 물가 상방 위험이 큼"),
 ("broad","views",r"a majority of participants emphasized that inflation was broad based","과반: 물가 압력 광범위"),
 ("pricing","views",r"many participants noted that firms' pricing power was currently high","많은 참가자: 기업 가격결정력이 높음"),
 ("labor","views",r"participants generally assessed that labor market conditions were stable and close to maximum employment","대체로: 노동시장 안정·최대고용 근접"),
 ("labor_firm","views",r"many participants judged that the labor market may have firmed modestly","많은 참가자: 노동시장이 소폭 강화됐을 가능성"),
 ("labor_low","views",r"several participants noted that labor market dynamism remained unusually low","여러 명: 낮은 채용·해고 등 노동이동성 약세"),
 ("investment","views",r"participants emphasized the exceptional strength of investment in data centers, power generation, and related equipment and construction","참가자들: 데이터센터·발전·장비·건설 투자 강세"),
 ("reconsider","views",r"a couple of participants observed that higher financing costs and investor scrutiny had led firms to reconsider some marginal or speculative AI-related projects","두어 명: 고금리·투자 검증 강화로 일부 AI 사업 재검토"),
 ("pipeline","views",r"several participants remarked that projects already under construction or already permitted would continue to sustain investment demand","여러 명: 착공·허가 완료 사업이 투자 수요를 지탱"),
 ("ai_risk","views",r"reassessment of AI-related investments.{0,240}?slower AI-related investments, lower equity prices, and less household spending","하방 위험: AI 투자 재평가 → 투자·주가·소비 감소"),
 ("cyber","policy",r"cybersecurity incidents could exacerbate other downside risks","사이버 사고가 다른 경기 하방 위험을 확대할 수 있음"),
 ("forecast_up","forecast",r"the staff's inflation forecast was higher than the one prepared for the October meeting","실무진: 10월 대비 물가 전망 상향"),
 ("fade","forecast",r"boost to inflation from tariff increases and the data center buildout was expected to mostly fade over the next couple of years","실무진: 관세·데이터센터발 물가 압력은 향후 수년간 대부분 약화 전망"),
 ("energy_down","forecast",r"total inflation was expected to step down sharply in (\d{4}) as consumer energy prices decelerated","실무진: 에너지 가격 둔화로 다음 해 종합 물가 하락 전망"),
 ("tech_down","financial",r"equity prices for firms in the hyperscaler, semiconductor, and data center sectors fell notably","당시 시장: 대형 클라우드·반도체·데이터센터 관련주 하락"),
 ("real_yield","financial",r"rise in nominal yields was more than accounted for by an increase in real yields","당시 시장: 실질금리 상승이 명목금리 상승을 주도"),
 ("credit","financial",r"spreads for the lowest-rated firms widened notably","당시 시장: 최저 신용등급 기업 금리차 확대"),
 ("ample","actions",r"maintaining ample reserves in the banking system","확정 지침: 충분한 은행 준비금 유지"),
 ("rmp","manager",r"reserve management purchases \(RMPs\) had been held at zero over the preceding four monthly purchasing periods","시장운영 보고: 직전 4개 월간 RMP 계획 0"),
]

def extract(raw,day):
    text=norm(raw);head=VIEWS if VIEWS in text else LEGACY_VIEWS
    staff=part(text,"Staff Review of the Economic Situation","Staff Review of the Financial Situation")
    financial=part(text,"Staff Review of the Financial Situation","Staff Economic Outlook")
    forecast=part(text,"Staff Economic Outlook",head)
    views=part(text,head,"Committee Policy Actions")
    policy=views.split("In their consideration of monetary policy at this meeting",1)
    if len(policy)!=2:raise ValueError("minutes policy section missing")
    actions=text.split("Committee Policy Actions",1)[1]
    manager=part(text,"Developments in Financial Markets and Open Market Operations","Staff Review of the Economic Situation")
    sections={"views":policy[0],"policy":policy[1],"forecast":forecast,"financial":financial,"actions":actions,"manager":manager}
    a=re.search(r"decided to (raise|lower|maintain) the target range for the federal funds rate (?:by "+N+r" percentage points? to|at|to) "+N+r" to "+N+r" percent",actions,re.I)
    v=re.search(r"approved the following statement for release by a (\d+)\s*-\s*(\d+) vote",actions,re.I)
    if not a or not v:raise ValueError("minutes official policy decision/vote unverified")
    lo,hi=number(a[3]),number(a[4])
    move=0.0 if a[1].lower()=="maintain" else number(a[2])*(1 if a[1].lower()=="raise" else -1)
    if not 0<=lo<=hi<=30 or not 0<sum(map(int,v.groups()))<=20:raise ValueError("minutes numeric decision invalid")
    result={"date":day,"lo":lo,"hi":hi,"move":move,"vote":[int(v[1]),int(v[2])],"prices":prices(staff),"flags":{}}
    for key,where,p,label in RULES:
        result["flags"][key]=bool(re.search(p,sections[where],re.I))
    r=re.search(r"inflation was expected to be about (\d+(?:\.\d+)?) percent in (20\d{2})",forecast,re.I)
    result["forecast"]={"value":float(r[1]),"year":int(r[2])} if r else None
    u=re.search(r"unemployment rate (?:moved down|moved up|edged up|edged down|rose|fell|was|stood|remained)(?: to| at)? (\d+(?:\.\d+)?) percent in ("+MONTH+r")",staff,re.I)
    result["unemployment"]=[float(u[1]),u[2]] if u else None
    if day=="2026-12-09":
        required=("hikes","larger","stalled","dc_inputs","near_term","upside","forecast_up","fade","investment","reconsider","pipeline")
        missing=[k for k in required if not result["flags"][k]]
        if missing or not result["prices"] or not result["forecast"] or result["vote"]!=[12,0]:
            raise ValueError("December minutes required evidence missing: "+",".join(missing))
    return result

def treasury_values(raw,start,end):
    rows={}
    for el in ET.fromstring(raw).iter():
        if el.tag.rsplit("}",1)[-1]!="properties":continue
        d={x.tag.rsplit("}",1)[-1]:x.text for x in el}
        if not d.get("NEW_DATE") or not d.get("BC_10YEAR"):continue
        ds=d["NEW_DATE"][:10]
        if start<=ds<=end:
            val=float(d["BC_10YEAR"])
            if not math.isfinite(val) or not 0<val<30 or (ds in rows and rows[ds]!=val):raise ValueError("Treasury data invalid")
            rows[ds]=val
    return rows

def market(watch,day,release):
    values={}
    for year in sorted({day[:4],release[:4]}):
        try:
            url=TREASURY+year
            raw,final=watch.fetch(url,timeout=8)
            if not final.startswith("https://home.treasury.gov/"):raise ValueError("Treasury redirect")
            values.update(treasury_values(raw,day,release))
        except Exception as exc:
            print(json.dumps({"minutes_treasury_source":"unverified","error_type":type(exc).__name__}),flush=True)
    # Exact official dates only; never reuse an earlier value as a release-day quote.
    return {"meeting":values.get(day),"release":values.get(release)}

def render(d,prior,rel,treasury,assets=None,preview=False):
    if assets is None:
        from warsh_visual_reports import dependencies
        assets=dependencies()
    Image,Draw,Font,(regular,bold)=assets
    W,H=1200,3900;im=Image.new("RGB",(W,H),"#edf3f7");g=Draw.Draw(im)
    ink="#142e47";muted="#526579";red="#ac3746";teal="#177b70";blue="#236e9e";gray="#a1aebd"
    def font(n,b=False):return Font.truetype(bold if b else regular,n)
    def t(x,y,s,n=30,c=ink,b=False,anchor=None):
        f=font(n,b);bounds=g.textbbox((x,y),str(s),font=f,anchor=anchor)
        if bounds[0]<20 or bounds[2]>1180 or bounds[1]<0 or bounds[3]>H:raise ValueError("minutes PNG text overflow")
        g.text((x,y),str(s),font=f,fill=c,anchor=anchor)
    def panel(y,h):
        g.rounded_rectangle((30,y,1170,y+h),radius=20,fill="white",outline="#dce5ed",width=2)
    def wrap(s,n=29):
        f=font(n);out=[];line=""
        for ch in s:
            if line and g.textlength(line+ch,font=f)>1070:out.append(line.rstrip());line=""
            line+=ch
        if line:out.append(line.rstrip())
        return out
    def notes(y,title,items):
        ls=[line for s in items for line in wrap(s)]
        if not ls:return y
        h=72+len(ls)*40;panel(y,h);t(55,y+13,title,34,blue,True)
        for i,line in enumerate(ls):t(55,y+62+i*40,line,29)
        return y+h+16
    def bar(x,y,w,value,maximum,color):
        g.rounded_rectangle((x,y,x+w,y+22),radius=8,fill="#e4ebf1")
        if value>0:g.rounded_rectangle((x,y,x+min(w,max(2,w*value/maximum)),y+22),radius=8,fill=color)
    g.rectangle((0,0,W,142),fill=ink)
    t(38,16,"Warsh | FOMC 의사록",27,"#c4deed",True)
    t(38,54,"금리·AI 투자·물가 압력",45,"white",True)
    t(1160,111,d["date"]+" 회의 / "+rel+" 공개 (미국)"+(" · 검증용" if preview else ""),23,"white",False,"ra")
    y=158;panel(y,207)
    move=d["move"];color=red if move>0 else teal if move<0 else blue
    label="인상" if move>0 else "인하" if move<0 else "동결"
    t(55,y+16,"정책금리 결정 | "+label,32,ink,True)
    t(55,y+67,f'{d["lo"]-move:.2f}~{d["hi"]-move:.2f}% → {d["lo"]:.2f}~{d["hi"]:.2f}%',43,ink,True)
    t(1135,y+65,f'{move*100:+.0f}bp',45,color,True,"ra")
    t(55,y+145,f'찬성 {d["vote"][0]}명 · 반대 {d["vote"][1]}명 | 확정 결정',28,muted,True)
    y+=223
    p=d.get("prices");prev=prior
    if p:
        panel(y,330);t(55,y+13,"물가 | 회의 당시 PCE 전년비 (%)",34,ink,True)
        pm=calendar.month_name[:].index(p["month"])
        om=calendar.month_name[:].index(prev["month"]) if prev else None
        legend=(f"{om}월 당시 추정(회색) → {pm}월 기록(파랑) · 녹색선: 2% 목표" if om else f"{pm}월 기록(파랑) · 녹색선: 2% 목표")
        t(55,y+57,legend,25,muted)
        maximum=max(5.0,p["headline"],p["core"])
        if prev:maximum=max(maximum,prev["headline"],prev["core"])
        for j,(k,title) in enumerate((("headline","종합 PCE"),("core","근원 PCE"))):
            yy=y+101+j*108;a=p[k];b=prev.get(k) if prev else None
            t(55,yy,title,28,ink,True)
            t(1135,yy,f'{b:.1f} → {a:.1f}% ({a-b:+.1f}%p)' if b is not None else f'{a:.1f}% (직전 미확인)',29,red,True,"ra")
            if b is not None:bar(55,yy+35,1060,b,maximum,gray)
            bar(55,yy+65,1060,a,maximum,blue)
            target=55+1060*2/maximum
            g.line((target,yy+31,target,yy+91),fill=teal,width=3)
        y+=346
    else:y=notes(y,"물가","회의 당시 수치 미확인".splitlines())
    y=notes(y,"향후 금리 방향",[s for k,_,_,s in RULES if k in ("hikes","larger","fifty","stalled","not_restrictive","neutral","upside") and d["flags"].get(k)] or ["추가 인상·인하 방향의 세부 문구 미확인"])
    if treasury.get("meeting") is not None or treasury.get("release") is not None:
        panel(y,177);t(55,y+13,"미 국채 10년물 | 공식 일별 수익률",33,ink,True)
        a,b=treasury.get("meeting"),treasury.get("release")
        t(55,y+64,("미확인" if a is None else f"{a:.2f}%")+" → "+("미확인" if b is None else f"{b:.2f}%"),46,ink,True)
        if a is not None and b is not None:t(1135,y+66,f'{(b-a)*100:+.0f}bp',37,red if b>a else teal,True,"ra")
        t(55,y+130,"회의일 → 공개일 · 장중 고점과 구분",26,muted);y+=193
    else:y=notes(y,"미 국채 10년물",["회의일·공개일 공식 수익률 미확인"])
    if d["flags"].get("dc_inputs"):
        panel(y,208);t(55,y+13,"AI 투자가 금리·증시에 전달되는 경로",33,ink,True)
        for i,(s,q) in enumerate((("AI 투자 수요","투입재·전력"),("가격 상승","물가 둔화 지연"),("금리 부담","조달비·할인율"))):
            x=55+i*375;g.rounded_rectangle((x,y+66,x+330,y+166),radius=12,fill="#e3ecf4")
            t(x+14,y+78,s,29,ink,True);t(x+14,y+119,q,25,muted)
            if i<2:t(x+337,y+94,"→",30,red,True)
        y+=224
    groups=[
      ("AI·물가 | 참가자 평가",("dc_inputs","near_term","broad","pricing")),
      ("경기·고용과 투자 위험",("labor","labor_firm","labor_low","investment","reconsider","pipeline","ai_risk","cyber")),
      ("실무진 전망 | 확정 정책 아님",("forecast_up","fade","energy_down")),
      ("회의 당시 시장·대차대조표",("tech_down","real_yield","credit","ample","rmp")),
    ]
    for title,ks in groups:
        items=[s for k,_,_,s in RULES if k in ks and d["flags"].get(k)]
        if title.startswith("실무진") and d["forecast"]:items.append(f'{d["forecast"]["year"]}년 물가 약 {d["forecast"]["value"]:.1f}% 전망 (실무진)')
        if title.startswith("경기") and d["unemployment"]:
            m=calendar.month_name[:].index(d["unemployment"][1])
            items.insert(0,f'회의 당시 실업률 {d["unemployment"][0]:.1f}% ({m}월)')
        y=notes(y,title,items or ["해당 세부 문구 자동 검증 미확인"])
    interpretation=("AI 설비투자는 공급업체 매출을 지탱할 수 있지만 투입재 가격 상승과 고금리는 투자비·차입비용·기술주 할인율에 부담입니다. " if d["flags"].get("dc_inputs") else "")
    y=notes(y,"쉽게 보면 · 다음 확인",[interpretation+"물가·고용, 실질금리·회사채 금리차, 실제 설비투자와 착공·전원 인가를 확인합니다.","의사록은 과거 회의 기록입니다. 다음 회의 결정이나 증시 하락을 확정하지 않습니다."])
    y=notes(y,"출처·비교 기준",["연준 공식 의사록·공개문, 직전 의사록의 당시 PCE 자료, 미 재무부 공식 수익률. "+("검증용 원문 발췌 / 실제 자동 수집·발송 아님." if preview else "확인되지 않은 값은 추정하지 않음.")])
    if y>H:raise ValueError("minutes PNG height")
    im=im.crop((0,0,W,y));out=io.BytesIO();im.save(out,"PNG",optimize=True);png=out.getvalue()
    with Image.open(io.BytesIO(png)) as chk:
        chk.load()
        if chk.format!="PNG" or chk.width+chk.height>10000 or len(png)>9500000:raise ValueError("minutes PNG invalid")
    return png

def run(watch,old,body,day,rel,url,press,calendar_html):
    import warsh_visual_reports as visual
    key=day+"|"+rel
    if old.get("pending_key") or old.get("delivery_status") in ("sending","delivery_uncertain"):
        raise RuntimeError("minutes legacy delivery unresolved; no automatic replay")
    if str(old.get("last_sent_key") or "")>key:raise RuntimeError("minutes source regressed")
    if old.get("last_sent_key")==key and old.get("sent") and old.get("delivery_status")=="confirmed" and type(old.get("message_id")) is int:
        print(json.dumps({"minutes_visual":"already_confirmed","key":key,"sent":False}),flush=True);return
    age=(datetime.now(watch.ET).date()-date.fromisoformat(rel)).days
    if not 0<=age<=7 and not watch.FORCE:
        print(json.dumps({"minutes_visual":"historical_not_replayed","key":key}),flush=True);return
    d=extract(body,day)
    topics,renderer=visual.TOPICS,visual.render
    try:
        visual.TOPICS=topics|{KIND}
        _,j=visual.remote(KIND)
        if j["pending"]:raise RuntimeError("minutes image receipt unresolved")
        if any(k>key for k in j["sent"]):raise RuntimeError("minutes journal newer than source")
        if key in j["sent"]:
            rec=j["sent"][key]
        else:
            prior=None;prior_url=None
            candidates=sorted(set(re.findall(r"fomcminutes(20\d{6})\.htm",calendar_html,re.I)),reverse=True)
            for ds in candidates:
                pd=ds[:4]+"-"+ds[4:6]+"-"+ds[6:]
                if pd>=day:continue
                try:
                    u=watch.minutes_url(pd);r,final=watch.fetch(u,timeout=8)
                    if final.split("?")[0]!=u or not re.search(watch.meeting_date_pattern(pd),watch.clean(r),re.I):raise ValueError("prior minutes identity")
                    prior=prices(part(norm(watch.clean(r)),"Staff Review of the Economic Situation","Staff Review of the Financial Situation"))
                    if prior:prior_url=u
                except Exception as exc:print(json.dumps({"minutes_prior_source":"unverified","error_type":type(exc).__name__}),flush=True)
                break
            yields=market(watch,day,rel)
            png=render(d,prior,rel,yields)
            print(json.dumps({"minutes_png_verified":True,"key":key,"sha256":hashlib.sha256(png).hexdigest(),"bytes":len(png),"prices":d["prices"],"prior":prior,"treasury":yields,"flags":d["flags"]},ensure_ascii=False),flush=True)
            visual.render=lambda *args,**kwargs:png
            text="[Warsh FOMC 의사록] "+day+" | 금리·AI 투자·물가\n"+watch.link("연준 의사록",url)+" · "+watch.link("공개문",press)+" · "+watch.link("공식 일정",watch.FED_CAL)
            if prior_url:text+=" · "+watch.link("직전 의사록",prior_url)
            text+=" · "+watch.link("미 재무부",TREASURY+rel[:4])
            rec=visual.deliver(KIND,key,text,watch.TOKEN,watch.CHAT,watch.BOT)
        if rec.get("recipient_verified") is not True or rec.get("photo_verified") is not True or type(rec.get("message_id")) is not int or rec["message_id"]<=0:raise RuntimeError("minutes image receipt invalid")
        new={**old,"schema_version":watch.FORMAT_VERSION,"last_statement_date":day,"last_minutes_url":url,"last_release_date":rel,
             "last_sent_key":key,"last_sent_format_version":watch.FORMAT_VERSION,"previous_message_id":old.get("message_id"),
             "message_id":rec["message_id"],"classification":d["flags"],"sent":True,"delivery_status":"confirmed","pending_key":None,
             "source":{"minutes":url,"announcement":press,"calendar":watch.FED_CAL},"photo_verified":True,"recipient_verified":True,
             "sent_at_utc":rec.get("confirmed_at")}
        watch.save(new)
        print(json.dumps({"minutes_visual":"confirmed","key":key,"photo_verified":True,"recipient_verified":True,"remote_receipt":True}),flush=True)
    finally:
        visual.TOPICS=topics;visual.render=renderer
