"""Target-only visual reports and receipt-checked photo delivery.

No scheduler, thresholds, credentials, shared sender, or other watcher changes.
Data come from the actual alert snapshot or verified recovery records. The
original complete HTML message is still sent with all links and detail.
"""
from __future__ import annotations
import copy, datetime as dt, hashlib, hmac, json, math, os, re, time
from pathlib import Path
import requests
import korea_market_stress_delivery as delivery

REGULAR="/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
BOLD="/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
INK="#17324a"; MUTED="#496175"; UP="#b32c32"; DOWN="#176d98"; GRAY="#657381"

def num(x):
    try:
        n=float(x)
        return n if math.isfinite(n) else None
    except (TypeError,ValueError):return None

def chart(title,unit,labels,values,source,kind="bars",dec=1):
    vals=[num(x) for x in values]
    if len(labels)!=len(vals) or not vals or any(x is None for x in vals):raise ValueError("chart data")
    if kind=="pair" and len(vals)!=2:raise ValueError("pair data")
    if kind=="trend" and len(vals)<2:raise ValueError("trend data")
    return dict(title=title,unit=unit,labels=list(labels),values=vals,source=source,kind=kind,dec=dec)

def event_date(key):
    m=re.search(r":(\d{4}-\d\d-\d\d)(?::|$)",key)
    return m[1] if m else None

def specs(keys,pending,entries=None,context=None,groups=(),preview=False,previous=None):
    snap=pending.get("snapshot") or {};ctx=context or {};out=[];missing=[];required=[]
    previous=previous or {}
    fx=snap.get("usdkrw") or {};pairs=entries or []
    fxkeys=[k for k in keys if k.startswith("fx_")]
    seen=set()
    def add(c):
        key=(c["title"],tuple(c["labels"]),tuple(c["values"]))
        if key not in seen:out.append(c);seen.add(key)
    def fxpair(p,c,d0,d1,src):
        if num(p) is None or num(c) is None or not (900<=float(p)<=2500 and 900<=float(c)<=2500) or not d0 or not d1:return False
        add(chart("원·달러 환율","원/달러",[str(d0),str(d1)],[p,c],src,"pair",1))
        return True
    for e in pairs:
        if str(e.get("event","")).startswith("fx_"):
            if not fxpair(e.get("previous"),e.get("value"),e.get("previous_date"),e.get("date"),"서울외환시장 15:30 확정 종가 · 누락 복구"):required.append("복구 환율 비교값")
        elif "value_eok" in e and "threshold_eok" in e:
            val=num(e["value_eok"]);th=num(e["threshold_eok"])
            if val is not None and th is not None and th>0:
                signed=math.copysign(th,val)
                add(chart(str(e.get("market",""))+" "+("3거래일" if e.get("kind")=="3d" else "1일")+" 외국인 순수급","억원",
                    ["발송 기준","확정 "+str(e.get("date"))],[signed,val],"기존 LS·KRX 검증 복구 · 기준값은 과거 실적 아님","bars",0))
            else:required.append("복구 외국인 수급 금액")
    if (fxkeys or preview) and not any(str(e.get("event","")).startswith("fx_") for e in pairs):
        if fx.get("comparison_valid") is True and (preview or any(event_date(k)==fx.get("date") for k in fxkeys)):
            stamp=str(snap.get("checked_at_kst") or "")
            label=str(fx.get("date"))+" 조회 "+(stamp[11:16] if len(stamp)>=16 else "시각 미확인")
            if not fxpair(fx.get("prev_value"),fx.get("value"),str(fx.get("prev_date"))+" 15:30",label,
                          "직전 서울 15:30 종가 / 이번 민간 시세 조회값 · 원천 관측시각과 구분"):required.append("환율 비교값")
        else:required.append("동일 사건 환율 비교값")
    # Verified closes only; do not join a live quote into a historical close line.
    if fxkeys or preview:
        hist=pending.get("fx_close_recovery_history") or {}
        limit=max([event_date(k) or "" for k in fxkeys]+([str(fx.get("date") or "")] if preview else [""]))
        rows=[]
        for day,row in sorted(hist.items()):
            value=num(row.get("value"))
            if (day<=limit and day==row.get("date") and value is not None and 900<=value<=2500
                and "15:30" in str(row.get("basis")) and re.fullmatch(r"https://ksureapi\.einfomax\.co\.kr/v2/datafeed/ksure/fxview\?id="+day.replace("-","")+r"\d{4,}",str(row.get("source")))):
                rows.append((day,value))
        rows=rows[-5:]
        if len(rows)>=2:add(chart("서울 15:30 확정 종가 추이","원/달러",[x[0] for x in rows],[x[1] for x in rows],"날짜가 확인된 기존 확정 종가만 · 조회 표본과 분리","trend",1))
    for k in keys:
        day=event_date(k)
        if re.match(r"(?:kosdaq_)?foreign[13]d_",k) and not pairs:
            market="KOSDAQ" if k.startswith("kosdaq_") else "KOSPI"
            row=snap.get("kosdaq_foreign_flow" if market=="KOSDAQ" else "foreign_flow") or {}
            cumulative="foreign3d_" in k
            val=num(row.get("three_day_eok" if cumulative else "daily_eok"))
            if row.get("date")!=day or row.get("finality")!="확정" or row.get("unavailable") or val is None or (cumulative and row.get("three_day_available") is not True):
                required.append(market+" 동일일 확정 수급");continue
            th=(5000 if cumulative else 2000) if market=="KOSDAQ" else (30000 if cumulative else 10000)
            add(chart(market+" "+("3거래일" if cumulative else "1일")+" 외국인 순수급","억원",
                ["발송 기준",str(day)+" 확정"],[math.copysign(th,val),val],"기존 확정 수급 · 임계치는 과거 실적 아님","bars",0))
            if not cumulative:
                rows=[(x.get("date"),num(x.get("daily_eok"))) for x in (pending.get("final_flow_history") or {}).get(market,[]) if str(x.get("date"))<=str(day)]
                rows=[(d,z) for d,z in sorted(rows) if d and z is not None][-5:]
                if len(rows)>=2:add(chart(market+" 확인된 일별 순수급","억원",[d for d,z in rows],[z for d,z in rows],"확정된 관측일만 표시 · 누락일 보간 없음","bars",0))
        elif k.startswith("ust10_"):
            row=snap.get("ust10") or {};cur=num(row.get("value"));bp=num(row.get("change_bp"))
            prev=num(row.get("prev_value"));derived=prev is None
            if cur is not None and bp is not None and prev is None:prev=cur-bp/100
            if row.get("date")==day and prev is not None and cur is not None and row.get("prev_date"):
                add(chart("미국 국채 10년물 금리","%",[row["prev_date"],day],[prev,cur],"FRED · 미국 관측일"+(" · 직전값은 금리 변화로 역산" if derived else ""),"pair",2))
            else:required.append("미국 10년물 비교값")
        elif k.startswith("policy_spread:"):
            row=snap.get("policy_spread") or {};u=num(row.get("fed_upper"));b=num(row.get("bok_base"))
            if row.get("date")==day and u is not None and b is not None:
                add(chart("한미 정책금리 수준","%",["미국 상단","한국 기준"],[u,b],"공식 금리 "+str(day)+" · 국가 간 비교, 시계열 아님","bars",2))
                old=previous.get("policy_spread") or {};oldgap=num(old.get("spread_pp"));gap=num(row.get("spread_pp"))
                if oldgap is not None and gap is not None and old.get("date"):
                    add(chart("한미 정책금리차","%p",[str(old["date"]),str(day)],[oldgap,gap],"직전 감시값과 현재값 · 미국 상단−한국 기준금리","pair",2))
                else:missing.append("정책금리차 직전값")
            else:required.append("동일일 정책금리")
    # Quantitative capex evidence must match the exact existing event key.
    # Do not reuse a headline share-price change as capex growth.
    for k in keys:
        if not k.startswith("capex:"):continue
        row=next((x for x in snap.get("hyperscaler_capex_news",[]) if "capex:"+hashlib.sha256(str(x.get("title","")).encode()).hexdigest()[:16]==k),None)
        if not row:
            missing.append("해당 AI 설비투자 원문 수치");continue
        title=str(row.get("title",""))
        verb=r"(up|down|rise[sn]?|rose|fell|fall[sn]?|increase[sd]?|decrease[sd]?|raised|raise[sd]?|cut[s]?|reduced|revised|grow[sn]?|grew|climb[sd]?)"
        sub=r"(?:capex|capital expenditures?|capital spending)"
        mod=r"(?:(?:guidance|forecast|outlook|budget|estimate|spending|plan)\s+)?"
        patterns=[rf"\b{sub}\s+{mod}(?:is\s+|was\s+|will\s+|to\s+)?{verb}\s+(?:by\s+)?([+-]?\d+(?:\.\d+)?)\s*%",rf"\b{verb}\s+(?:(?:its|their|2026|2027|FY\d+|AI|annual)\s+){{0,3}}{sub}\s+{mod}(?:by\s+)?([+-]?\d+(?:\.\d+)?)\s*%"]
        vals=[]
        for pat in patterns:
            for m in re.finditer(pat,title,re.I):
                direction,raw=m.groups();n=float(raw)
                if direction.lower()=="revised" and not raw.startswith(("+","-")):continue
                sign=-1 if re.match(r"down|fell|fall|decreas|cut|reduc",direction,re.I) else 1
                if raw.startswith(("+","-")) and direction.lower()!="revised" and n*sign<0:continue
                n=n if direction.lower()=="revised" else sign*abs(n)
                if abs(n)>=10:vals.append(n)
        if len(set(vals))==1:
            n=vals[0]
            add(chart("AI 설비투자 변화율(보도 수치)","%",["기존 판정 기준","해당 보도 변화율"],[math.copysign(10,n),n],"기존 사건키 일치 · 보도 수치, 확정 집행액 아님 · "+str(row.get("published","")),"bars",1))
        else:missing.append("설비투자 비교 기준·방향 수치")
    # Representative stock samples only. Require same date, phase and <=5
    # minute observation gap to benchmark. Not a full industry index.
    q=ctx.get("quotes") or {};idx=q.get("KOSPI")
    if (fxkeys or preview) and idx and not pairs:
        try:ix=dt.datetime.fromisoformat(idx["observed"]);ip=num(idx["pct"])
        except (ValueError,TypeError,KeyError):ix=None;ip=None
        rows=[]
        if ix and ip is not None and (preview or ix.date().isoformat() in [event_date(k) for k in fxkeys]):
            for g in groups:
                label,companies=g
                rr=[]
                for name,code in companies:
                    a=q.get(code)
                    if not a:continue
                    try:stamp=dt.datetime.fromisoformat(a["observed"]);p=num(a["pct"])
                    except (KeyError,TypeError,ValueError):continue
                    if p is not None and a.get("basis")==idx.get("basis") and stamp.date()==ix.date() and abs((stamp-ix).total_seconds())<=300:rr.append(p)
                if rr:rows.append((label+" ("+str(len(rr))+"종목)",sum(rr)/len(rr)-ip))
            for i in range(0,len(rows),6):
                x=rows[i:i+6]
                add(chart("대표 종목 평균 상대수익률 "+str(i//6+1),"%p",[a for a,b in x],[b for a,b in x],
                    "코스피 "+f"{ip:+.2f}% · "+ix.strftime("%Y-%m-%d %H:%M")+" "+str(idx.get("basis"))+" · 민간 시세, 업종 지수 아님","bars",2))
        if not rows:missing.append("비교 가능한 대표 종목 표본")
    # Summarize actual accompanying facts, never infer an FX cause from
    # a stock-price coincidence. Historic recoveries use no current snapshot.
    facts=[]
    if not pairs and (fxkeys or preview):
        for label,k in (("코스피","foreign_flow"),("코스닥","kosdaq_foreign_flow")):
            row=snap.get(k) or {};n=num(row.get("daily_eok"))
            if n is not None and row.get("date")==fx.get("date") and row.get("finality") in ("잠정","확정") and not row.get("unavailable"):
                facts.append(f"{label} 외국인 {row['finality']} {n:+,.0f}억원 ({row['date']}) · 환전액 아님")
        row=snap.get("ust10") or {};n=num(row.get("value"))
        if n is not None and row.get("date"):facts.append(f"미 10년물 {n:.2f}% ({row['date']}) · 한국 장중과 시점 다름")
    return {"charts":out,"missing":list(dict.fromkeys(missing)),"required_missing":list(dict.fromkeys(required)),
            "keys":list(keys),"preview":preview,"facts":facts,
            "preview_direction":("up" if num(fx.get("change_krw")) is not None and float(fx["change_krw"])>0 else "down" if num(fx.get("change_krw")) is not None and float(fx["change_krw"])<0 else None) if preview else None}

def font(size,bold=False):
    from PIL import ImageFont
    return ImageFont.truetype(BOLD if bold else REGULAR,size,index=1)

def wrap(s,f,draw,width=984):
    out=[]
    for p in str(s).splitlines():
        line=""
        for c in p:
            if line and draw.textlength(line+c,font=f)>width:out.append(line);line=c
            else:line+=c
        out.append(line)
    return out

def render(body,data,folder,prefix):
    from PIL import Image,ImageDraw
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    charts=data["charts"];pages=[];manifest=[]
    if data.get("required_missing"):raise ValueError("mandatory numerical evidence missing")
    if data.get("preview") and not charts:raise ValueError("actual numeric preview missing")
    # Every numeric chart gets its own mobile-width panel. One chart per
    # page keeps large values/axis labels readable on a phone.
    visible=delivery.visible(body)
    title=next((l.strip() for l in visible.splitlines() if l.strip()),"한국 시장 스트레스")
    title=re.sub(r"[^\u0000-\uFFFF]","",title).strip()
    if len(title)>100:title=title[:100]+"…"
    context="차트는 실제 확인값만 표시 · 원문 전체와 링크는 함께 발송"
    if data.get("preview"):context="미전송 실제 데이터 검증 · 신규 발송 조건 아님"
    directions=set("up" if ("_up:" in k or "_up_stage" in k) else "down" for k in data["keys"] if k.startswith("fx_"))
    if data.get("preview_direction"):directions={data["preview_direction"]}
    if directions=={"up"}:
        meaning="원화 약세 → 달러 순유입 수출기업에 유리 가능 / 수입비·외화부채 부담"
        checks="수혜 후보: 반도체·자동차·수출 식품·화장품. 부담 후보: 항공·전기/가스·내수 제분. 조선·방산은 헤지/계약별."
    elif directions=={"down"}:
        meaning="원화 강세 → 달러 순지출 비용 완화 / 수출 환산액 감소 가능"
        checks="수혜 후보: 항공·전기/가스·내수 식품·해외여행. 부담 후보: 반도체·자동차·수출 식품·화장품. 실제 원가·헤지 확인."
    elif directions:
        meaning="복수 방향의 과거 사건 → 각 관측일·기업 순외화노출 분리"
        checks="수출 환산/달러 원가/평가손익과 실제 현금지출을 분리."
    else:
        meaning="관측 사실 → 기존 경보 조건 → 경제·증시 영향 및 반대 위험 별도 확인"
        checks="다음 확인: 확정 수급·금리·환율·기업 실적. 비교 기준 및 원문은 상세 본문."
    if directions:checks+=" 다음: 서울 종가·금리차·외국인 확정 수급·기업 계약/환헤지. 실제 원인 미확인 시 단정 금지."
    total=max(1,len(charts))
    for i in range(total):
        c=charts[i] if charts else None
        dummy=ImageDraw.Draw(Image.new("RGB",(1080,2)))
        hlines=wrap(title,font(38,True),dummy)
        ml=wrap(meaning,font(27),dummy)
        extra=wrap(checks,font(24),dummy) if i==0 else []
        facts=[line for fact in data.get("facts",[]) for line in wrap(fact,font(23),dummy)] if i==0 else []
        src=wrap(c["source"] if c else "비교 가능한 수치가 확인되지 않은 사건 · 숫자 임의 생성 금지",font(24),dummy)
        miss=wrap("미확인: "+" / ".join(data["missing"]),font(23),dummy) if data["missing"] and i==0 else []
        cl=wrap(c["title"]+" ("+c["unit"]+")" if c else "사건 확인 흐름",font(33,True),dummy)
        labels=c["labels"] if c else []
        # Reserve a separate caption line for each long bar label.
        barlines=[wrap(x,font(27),dummy,390) for x in labels] if c and c["kind"]=="bars" else []
        if c and c["kind"] in ("pair","trend"):
            chartheight=415
        elif c:chartheight=110+sum(max(64,36*len(z)+18) for z in barlines)
        else:chartheight=300
        height=185+50*len(hlines)+44*len(cl)+chartheight+37*len(src)+38*len(ml)+32*len(miss)+34*len(extra)+32*len(facts)+90
        if height>2400:raise ValueError("mobile page height")
        im=Image.new("RGB",(1080,height),"#f2f5f8");d=ImageDraw.Draw(im);y=30
        d.rectangle((0,0,1080,12),fill=INK)
        def text_at(x,yy,s,fs=28,b=False,color=INK,anchor=None,maxw=984):
            ff=font(fs,b)
            if d.textlength(str(s),font=ff)>maxw:raise ValueError("text width")
            box=d.textbbox((x,yy),str(s),font=ff,anchor=anchor)
            if box[0]<0 or box[2]>1080 or box[1]<0 or box[3]>height:raise ValueError("text clipping")
            d.text((x,yy),str(s),font=ff,fill=color,anchor=anchor)
        text_at(48,y,"한국 시장 스트레스  |  검증 데이터",28,color=MUTED);y+=48
        for s in hlines:text_at(48,y,s,38,True);y+=50
        text_at(48,y,context,24,color=MUTED);y+=43
        for s in cl:text_at(48,y,s,33,True);y+=44
        start=y
        d.rounded_rectangle((40,y,1040,y+chartheight-12),radius=16,fill="white")
        if c:
            v=c["values"];dec=c["dec"];fmt=lambda x:f"{x:,.{dec}f}"
            color=UP if v[-1]>v[0] else DOWN if v[-1]<v[0] else GRAY
            if c["kind"] in ("pair","trend"):
                delta=v[-1]-v[-2]
                dc=UP if delta>0 else DOWN if delta<0 else GRAY
                text_at(64,y+16,fmt(v[-2])+" → "+fmt(v[-1]),46,True,maxw=950)
                suffix=" %p" if c["unit"] in ("%","%p") else " "+c["unit"]
                ds=("▲ " if delta>0 else "▼ " if delta<0 else "— ")+f"{delta:+,.{dec}f}"+suffix
                if c["unit"]=="원/달러" and v[-2]:ds+=f"  ({(v[-1]/v[-2]-1)*100:+.2f}%)"
                text_at(64,y+83,ds,35,True,dc)
                low=min(v);span=max(max(v)-low,abs(max(v))*.0002,.001)
                xs=[100+880*j/(len(v)-1) for j in range(len(v))]
                ys=[y+300-110*(x-low)/span for x in v]
                d.line((80,y+318,1000,y+318),fill="#d5dfe7",width=2)
                d.line(list(zip(xs,ys)),fill=color,width=7)
                for j,(x,z) in enumerate(zip(xs,ys)):
                    d.ellipse((x-7,z-7,x+7,z+7),fill=color)
                    text_at(x,z-22,fmt(v[j]),26,True,INK,"mb",180)
                    a=c["labels"][j]
                    if len(v)>2:a=a[5:] if re.fullmatch(r"\d{4}-\d\d-\d\d",a) else a
                    for lineidx,line in enumerate(wrap(a,font(24),d,175 if len(v)>2 else 270)):
                        text_at(x if len(v)>2 else (70 if j==0 else 1010),y+330+29*lineidx,line,24,color=MUTED,anchor="ma" if len(v)>2 else ("la" if j==0 else "ra"),maxw=270)
                text_at(1000,y+395,"관측값만 · 세로축 확대",20,color=MUTED,anchor="rs",maxw=300)
            else:
                scale=max(max(abs(z) for z in v),1e-9)
                zero=690;maxspan=195
                d.line((zero,y+50,zero,y+chartheight-36),fill="#b4c3d0",width=2)
                text_at(zero,y+18,"0",25,color=MUTED,anchor="ma",maxw=60)
                yy=y+61
                for label,ls,value in zip(c["labels"],barlines,v):
                    bh=max(64,36*len(ls)+18)
                    for j,s in enumerate(ls):text_at(58,yy+34*j,s,27,maxw=390)
                    x=zero+maxspan*value/scale
                    if value!=0:d.rectangle((min(zero,x),yy+7,max(zero,x),yy+37),fill=UP if value>0 else DOWN)
                    else:d.ellipse((zero-4,yy+18,zero+4,yy+26),fill=GRAY)
                    text_at(1020,yy+1,f"{value:+,.{dec}f}",27,True,INK,"ra",180)
                    yy+=bh
        else:
            # No numeric observations: show actual decision/evidence sequence
            # instead of inventing a chart or making a fake numerical axis.
            for j,label in enumerate(("공개 자료·사건 확인","기존 판정 조건 충족","확정 수치 미확인 → 추가 확인")):
                yy=y+20+j*82
                d.rounded_rectangle((62,yy,1018,yy+60),10,fill="#e0eaf3")
                text_at(540,yy+28,label,30,True,INK,"mm")
                if j<2:text_at(540,yy+66,"↓",23,True,INK,"mm")
        y=start+chartheight+8
        for s in src:text_at(48,y,s,24,color=MUTED);y+=37
        y+=10
        for s in ml:text_at(48,y,s,27);y+=38
        for s in facts:text_at(48,y,s,23,color=MUTED);y+=32
        for s in extra:text_at(48,y,s,24,color=INK);y+=34
        for s in miss:text_at(48,y,s,23,color=MUTED);y+=32
        if y+50>height:raise ValueError("layout clipping")
        text_at(1032,height-22,f"{i+1}/{total} · 원자료/상세 근거는 본문",22,color=MUTED,anchor="rs")
        p=folder/f"{prefix}_{i+1:02d}.png";im.save(p,optimize=True)
        with Image.open(p) as verify:verify.verify()
        with Image.open(p) as verify:
            if verify.format!="PNG" or verify.width!=1080 or verify.height>2400 or p.stat().st_size>9_000_000:raise ValueError("PNG quality")
        sha=hashlib.sha256(p.read_bytes()).hexdigest()
        cap=f"<b>한국 시장 스트레스 데이터 차트 {i+1}/{total}</b>\n"+("미전송 검증" if data.get("preview") else "기존 경보 · 확인값만 표시")
        pages.append({"path":p,"caption":cap,"sha256":sha})
        manifest.append({"file":p.name,"sha256":sha,"width":1080,"height":height,"chart":c})
    if charts and sum(x["chart"] is not None for x in manifest)!=len(charts):raise ValueError("missing chart")
    (folder/f"{prefix}_manifest.json").write_text(json.dumps({"pages":manifest,**data},ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(f"market_stress_png_verified=true pages={len(pages)} charts={len(charts)} preview={data.get('preview',False)}",flush=True)
    return pages

def photo_response(http,data,token,cid,caption,sha,started,ended):
    if not isinstance(data,dict):return {"status":"uncertain","reason":"응답 형식 오류"}
    if data.get("ok") is False and data.get("error_code")==http and http in (400,401,403,429):
        return {"status":"rejected","reason":f"Telegram 이미지 명시적 거절 HTTP {http}"}
    m=data.get("result")
    if http!=200 or data.get("ok") is not True or not isinstance(m,dict):return {"status":"uncertain","reason":"PNG 응답 미확인"}
    mid=m.get("message_id");stamp=m.get("date");photos=m.get("photo")
    if (type((m.get("chat") or {}).get("id")) is not int or m["chat"]["id"]!=cid or type(mid) is not int or mid<=0 or type(stamp) is not int
        or not started-120<=stamp<=ended+120 or m.get("caption")!=delivery.visible(caption) or m.get("message_thread_id") not in (None,1)
        or not isinstance(photos,list) or not any(isinstance(z,dict) and z.get("file_id") and z.get("width") and z.get("height") for z in photos)):
        return {"status":"uncertain","reason":"PNG 목적지·메시지·주제·캡션·이미지 응답 불일치"}
    proof=hmac.new(token.encode(),f"{cid}:{mid}:{stamp}:{sha}:{delivery.digest(caption)}".encode(),hashlib.sha256).hexdigest()
    return {"status":"confirmed","receipt_proof":proof,"chat_match":True,"message_id_valid":True,"text_match":True,"photo_match":True,
            "png_sha256":sha,"telegram_date_utc":dt.datetime.fromtimestamp(stamp,dt.timezone.utc).isoformat()}

def send_photo(dest,page):
    token,cid=dest;start=time.time()
    try:
        if hashlib.sha256(page["path"].read_bytes()).hexdigest()!=page["sha256"]:
            return {"status":"rejected","reason":"검증 후 PNG 변경 · 전송 안 함"}
        with page["path"].open("rb") as fp:
            res=requests.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                data={"chat_id":str(cid),"caption":page["caption"],"parse_mode":"HTML"},
                files={"photo":(page["path"].name,fp,"image/png")},timeout=(5,35),allow_redirects=False)
        return photo_response(res.status_code,res.json(),token,cid,page["caption"],page["sha256"],start,time.time())
    except Exception as exc:return {"status":"uncertain","reason":"PNG 전송 응답 미확인 "+type(exc).__name__}

def batch(book,keys,body,kind,save,data,folder,verify=None,photo=None,send=None):
    keys=delivery.unique([delivery.canonical(k) for k in keys])
    if not keys:return "normal_skip_no_keys"
    if any((book["events"].get(k) or {}).get("status") in delivery.HOLD for k in keys):return "held_no_resend"
    verify=verify or delivery.route;photo=photo or send_photo;send=send or delivery.transmit
    try:
        chunks=delivery.split_body(body)
        prefix="market_stress_"+kind+"_"+delivery.digest("|".join(keys)+"\n"+body)[:16]
        pages=render(body,data,folder,prefix)
    except Exception as exc:
        print("market_stress_png_quality_failed="+type(exc).__name__,flush=True)
        return "visual_failed"
    try:dest=verify()
    except Exception as exc:
        print("market_stress_png_preflight_failed="+type(exc).__name__,flush=True);return "preflight_failed"
    record={"status":"in_flight","kind":kind,"body_sha256":delivery.digest(body),"run_id":os.getenv("GITHUB_RUN_ID","offline"),
        "recorded_at":dt.datetime.now(dt.timezone.utc).isoformat(),"chunks":len(chunks)+len(pages),"png_pages":len(pages),
        "png_sha256":[x["sha256"] for x in pages],"receipts":[]}
    def put(status,receipts,reason=None):
        candidate=copy.deepcopy(book)
        for key in keys:
            candidate["events"][key]={**record,"event":key,"status":status,"receipts":list(receipts)}
            if reason:candidate["events"][key]["reason"]=reason
        save(candidate);book.clear();book.update(candidate)
    put("in_flight",[])
    receipts=[]
    for kind2,payload in [("photo",p) for p in pages]+[("text",c) for c in chunks]:
        result=photo(dest,payload) if kind2=="photo" else send(dest,payload)
        ok=(result.get("status")=="confirmed" and result.get("chat_match") is True and result.get("message_id_valid") is True
            and result.get("text_match") is True and re.fullmatch(r"[0-9a-f]{64}",str(result.get("receipt_proof") or "")))
        if kind2=="photo":ok=ok and result.get("photo_match") is True and result.get("png_sha256")==payload["sha256"]
        if not ok:
            status="rejected" if result.get("status")=="rejected" and not receipts else "uncertain"
            put(status,receipts,str(result.get("reason") or "응답 검증 실패")[:120]);return status
        receipts.append({**result,"media_kind":kind2})
        put("in_flight",receipts)
    put("confirmed",receipts)
    print(f"market_stress_png_delivery_confirmed=true kind={kind} photos={len(pages)} text={len(chunks)} chat_id_match=true message_id_valid=true",flush=True)
    return "confirmed"
