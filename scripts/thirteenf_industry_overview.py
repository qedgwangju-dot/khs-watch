#!/usr/bin/env python3
"""Full 13F industry direction: all verified public security rows, not trade cash."""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
from collections import defaultdict
from decimal import Decimal as D
import thirteenf_sector_watch as w
import thirteenf_sector_rank as rank
import thirteenf_history_watch as history

STATE="13f_industry_overview_v1"
PENDING="pending_13f_industry_overview"
RECOVERY=("Duquesne Family Office","2026-09-30")
REPORT_REVISION="20261230-industry-v2"
# Correct only the previously delivered Duquesne overview known to contain
# these specific defects. Do not replay any other legacy filings.
UNKNOWN="업종 미분류"
FUND="ETF·집합투자상품"
OTHER="기타 비주식성 증권"
SIC_URL="https://www.sec.gov/search-filings/standard-industrial-classification-sic-code-list"
# Curated operating-business aliases; never infer industry from ticker fragments.
# SEC issuer names are often abbreviated. Use explicit aliases, or an exact
# corporate-name match to the official SEC company directory + SIC description.
ALIASES={
"메모리·저장장치":"SEAGATE TECHNOLOGY|SEAGATE TECHNOLOGY HLDNGS PL|SEAGATE TECHNOLOGY HLDNGS|SEAGATE TECHNOLOGY HOLDINGS|SANDISK|WESTERN DIGITAL|MICRON TECHNOLOGY|PURE STORAGE|EVERPURE",
"반도체·장비":"ADVANCED MICRO DEVICES|NVIDIA|BROADCOM|INTEL|TAIWAN SEMICONDUCTOR MANUFACTURING|TAIWAN SEMICONDUCTOR MFG|TAIWAN SEMICONDUCTOR MANUFAC|TAIWAN SEMICONDUCTOR|STMICROELECTRONICS|STMICROELECTRONICS N V|STMICROELECTRONICS NV|ARM HOLDINGS|ARM HOLDINGS PLC|LAM RESEARCH|KLA|ENTEGRIS|RAMBUS|NAVITAS SEMICONDUCTOR|MKS|MKS INSTRUMENTS|ASML HOLDING|LATTICE SEMICONDUCTOR|APPLIED MATERIALS|MARVELL TECHNOLOGY|QUALCOMM|TERADYNE|TEXAS INSTRUMENTS|ANALOG DEVICES|MICROCHIP TECHNOLOGY|MONOLITHIC POWER SYSTEMS",
"기판·전자부품":"TTM TECHNOLOGIES|JABIL|CELESTICA|DAKTRONICS|FLEX|SANMINA",
"광통신·네트워크":"COHERENT|LUMENTUM HOLDINGS|F5|ARISTA NETWORKS|CISCO SYSTEMS|CIENA",
"AI 데이터센터·전력":"COREWEAVE|NEBIUS GROUP|NEBIUS|SHARONAI HOLDINGS|FERMI|BLOOM ENERGY|APPLIED DIGITAL|DIGITAL REALTY TRUST|EQUINIX",
"기업용 소프트웨어·AI":"PALANTIR TECHNOLOGIES|BENDING SPOONS|VERISIGN|MICROSOFT|SALESFORCE|SERVICENOW|ORACLE|SNOWFLAKE|SAP|CCC INTELLIGENT SOLUTIONS HOLDINGS|CCC INTELLIGENT SOLUTIONS HLD|CCC INTELLIGENT SOLUTIONS HL|TWILIO|ADOBE|WORKDAY|DATADOG|AUTODESK",
"게임·3D 소프트웨어":"UNITY SOFTWARE|ROBLOX|TAKE TWO INTERACTIVE SOFTWARE",
"사이버보안":"PALO ALTO NETWORKS|CROWDSTRIKE HOLDINGS|ZSCALER|CLOUDFLARE|FORTINET",
"디지털 광고·인터넷":"APPLOVIN|ALPHABET|META PLATFORMS|BAIDU|REDDIT|THE TRADE DESK",
"전자상거래·클라우드":"AMAZON COM|AMAZONCOM|AMAZON|SHOPIFY|SEA|SEA LTD|MERCADOLIBRE|ALIBABA GROUP HOLDING|COUPANG|PDD HOLDINGS|JD COM",
"IT 장비 유통·서비스":"CDW|TD SYNNEX|INSIGHT ENTERPRISES|ACCENTURE",
"금·귀금속":"NEWMONT|BARRICK MNG|BARRICK MINING|BARRICK GOLD|AGNICO EAGLE MINES|SKEENA RES|SKEENA RESOURCES|SKEENA RES LTD NEW|GOLD FIELDS|PAN AMERN SILVER|PAN AMERICAN SILVER",
"금속·소재":"ALCOA|CLEVELAND CLIFFS|CLEVELAND CLIFFS INC NEW|SOUTHERN COPPER|FREEPORT MCMORAN|NUCOR|ALMONTY INDUSTRIES|LYONDELLBASELL INDUSTRIES|WESTLAKE|PURECYCLE TECHNOLOGIES",
"바이오·제약":"BELITE BIO INC SPONSORED|BELITE BIO|DBV TECHNOLOGIES S A|NEWAMSTERDAM PHARMA|NUVATION BIO|OLEMA PHARMACEUTICALS|WAVE LIFE SCIENCES|XENON PHARMACEUTICALS|INSMED|INSMED INCORPORATED|REVOLUTION MEDICINES|RELAY THERAPEUTICS|BEAM THERAPEUTICS|COGENT BIOSCIENCES|MOONLAKE IMMUNOTHERAPEUTICS|KORSANA BIOSCIENCES|CYCLERION THERAPEUTICS|RHYTHM PHARMACEUTICALS|DEFINIUM THERAPEUTICS|MONTE ROSA THERAPEUTICS|PROTAGONIST THERAPEUTICS|ADMA BIOLOGICS|ELI LILLY|ELI LILLY & CO|TEVA PHARMACEUTICAL INDS|TEVA PHARMACEUTICAL INDUSTRIES|MERCK|ABBVIE",
"의료·진단·생명과학장비":"CARIS LIFE SCIENCES|NATERA|10X GENOMICS|REPLIGEN|THERMO FISHER SCIENTIFIC|DANAHER|TWIST BIOSCIENCE|ALCON|ISRG|INTUITIVE SURGICAL",
"의료보험·의료서비스":"HUMANA|UNITEDHEALTH GROUP|DAVITA|OPTION CARE HEALTH",
"에너지·석유가스":"VISTA ENERGY S A B DE C V|YPF SOCIEDAD ANONIMA|OCCIDENTAL PETROLEUM|CHEVRON|EXXON MOBIL|CONOCOPHILLIPS|EOG RESOURCES",
"주택·건설":"CHAMPION HOMES|CAVCO INDS|CAVCO INDUSTRIES|D R HORTON|DR HORTON|HORTON D R|LENNAR|PULTEGROUP|NVR|HOWARD HUGHES HOLDINGS|CRH|FLUOR",
"소비재·가구":"SOMNIGROUP INTERNATIONAL|SOMNIGROUP INTL|TEMPUR SEALY INTERNATIONAL|RH|MACYS|MACEYS|NIKE",
"식품·유통":"BBB FOODS|JBS|WALMART|COSTCO WHOLESALE|KROGER|RESTAURANT BRANDS INTERNATIONAL|MCDONALDS|CONSTELLATION BRANDS",
"우주·방산":"SPACE EXPLORATION TECHN|SPACE EXPLORATION TECHNOLOGIES|SPACEX|ROCKET LAB|LOCKHEED MARTIN|RTX|NORTHROP GRUMMAN|L3HARRIS TECHNOLOGIES",
"항공·운송":"DELTA AIR LINES|DELTA AIR|UNITED AIRLINES HOLDINGS|UNITED AIRLS HLDGS|UNITED AIRLS HOLDINGS|UNITED AIRLINES|AMERICAN AIRLINES GROUP|SOUTHWEST AIRLINES|SOUTHWEST AIRLS|FTAI AVIATION|WOODWARD|WABTEC|WESTINGHOUSE AIR BRAKE TECHNOLOGIES|BOEING|GE AEROSPACE",
"자동차·자율주행":"TESLA|AURORA INNOVATION|AEVA TECHNOLOGIES|CARVANA|GENERAL MOTORS|FORD MOTOR|BYD",
"미디어·콘텐츠":"FOX|FOX CORPORATION|ROKU|NETFLIX|WARNER BROS DISCOVERY|PARAMOUNT SKYDANCE|SPOTIFY TECHNOLOGY|LIVE NATION ENTERTAINMENT|NEW YORK TIMES",
"금융·은행·보험":"JPMORGAN CHASE|BANK OF AMERICA|GOLDMAN SACHS GROUP|MORGAN STANLEY|CITIGROUP|CAPITAL ONE FINANCIAL|ALLY FINANCIAL|ROCKET COMPANIES|ROCKET COS|UWM HOLDINGS|GRUPO FINANCIERO GALICIA|GRUPO FINANCIERO GALICIA S A|BLACKROCK|BLACKSTONE|BERKSHIRE HATHAWAY|INTERCONTINENTAL EXCHANGE|CME GROUP|S&P GLOBAL|MOODYS",
"결제·금융기술":"VISA|MASTERCARD|BLOCK|FIGURE TECHNOLOGY SOLUTIONS|SOFI TECHNOLOGIES|ROBINHOOD MARKETS",
"디지털자산·채굴":"HYPERLIQUID STRATEGIES|BITDEER TECHNOLOGIES GROUP|BITDEER|HUT 8|RIOT PLATFORMS|IREN|CLEANSPARK|STRATEGY|COINBASE GLOBAL|CIRCLE INTERNET GROUP",
"산업재·자동화":"CATERPILLAR|DEERE|GENERAL ELECTRIC|HONEYWELL INTERNATIONAL|EATON|ROCKWELL AUTOMATION",
"반도체·전자재료":"QNITY ELECTRONICS",
"화학·소재":"SOLSTICE ADVANCED MATLS|SOLSTICE ADVANCED MATERIALS",
"산업용 가스":"LINDE",
}
def normalized(name):
    return re.sub(r"[^A-Z0-9]+"," ",str(name or "").upper()).strip()
def canon(name):
    v=normalized(name)
    # Exact SEC issuer-name variants; no fuzzy/ticker-prefix matching.
    v={"DBV TECHNOLOGIES S A SPONSORED":"DBV TECHNOLOGIES S A",
       "ARM HOLDINGS PLC":"ARM HOLDINGS"}.get(v,v)
    return re.sub(r"(?: (?:INCORPORATED|INC|CORPORATION|CORP|COMPANY|CO|LIMITED|LTD|PLC|SA|AG|NV|N V|DEL|LLC|LP|HOLDINGS PLC))+$","",v).strip()
CURATED={}
for sector,names in ALIASES.items():
    for name in names.split("|"):
        key=canon(name)
        if key in CURATED and CURATED[key]!=sector:
            raise RuntimeError("Conflicting sector aliases")
        CURATED[key]=sector
def basic_sector(item):
    issuer=normalized(item["issuer"])
    title=normalized(item["title"])
    if re.search(r"\b(?:ETF|ETN|EXCHANGE TRADED FUND)\b",title) or re.match(r"^(?:ISHARES(?: |$)|INVESCO EXCHANGE TRADED|INVESCO QQQ TR|SPDR |SELECT SECTOR SPDR|GLOBAL X FUNDS|VANGUARD (?:INDEX|INTL|WORLD|SECTOR|SPECIALIZED|TAX MANAGED|MALVERN|WHITEHALL)|PROSHARES TRUST|DIREXION SHS|ARK ETF TR|GRAYSCALE (?:BITCOIN|ETHEREUM)|FIDELITY WISE ORIGIN BITCOIN)",issuer):
        return FUND
    return CURATED.get(canon(issuer),UNKNOWN)

def sic_sector(code):
    try:n=int(code)
    except (ValueError,TypeError):return UNKNOWN
    if n==1040:return "금·귀금속"
    if 1000<=n<1500:return "에너지·석유가스" if n>=1200 and n<1400 else "금속·소재"
    if 1500<=n<1800:return "주택·건설"
    if 2000<=n<2200:return "식품·유통"
    if n in (2833,2834,2835,2836):return "바이오·제약"
    if n in (3841,3842,3843,3844,3845,3826,3827,3829,8071):return "의료·진단·생명과학장비"
    if n in (3571,3572,3575,3576,3577,3578,3579):return "컴퓨터·저장장치"
    if n in (3674,3559):return "반도체·장비"
    if n in (3672,3675,3676,3677,3678,3679):return "기판·전자부품"
    if n in (7370,7371,7372,7373,7374,7375,7377):return "소프트웨어·IT 서비스"
    if n in (4812,4813,4822,4899,3661,3663,3669):return "통신·네트워크"
    if n in (3720,3721,3724,3728,3760,3761,3764,3769):return "항공우주·방산"
    if n in (3711,3713,3714,3715,3716):return "자동차·부품"
    if 4000<=n<4800:return "운송·물류"
    if 4900<=n<5000:return "전력·가스·유틸리티"
    if 5200<=n<6000:return "소비·유통"
    if n in (6722,6726,6770):return FUND
    if n==6798 or 6500<=n<6600:return "부동산"
    if 6000<=n<6800:return "금융·은행·보험"
    if 8000<=n<8100:return "의료보험·의료서비스"
    if 7800<=n<8000 or 2710<=n<2800:return "미디어·콘텐츠"
    if 2800<=n<3000 or 3200<=n<3400:return "화학·소재"
    if 3400<=n<3900:return "산업재·전자장비"
    return UNKNOWN

class Resolver:
    def __init__(self,enabled=True):
        self.enabled=enabled
        self.directory=None
        self.cache={}
        self.remaining=36
        self.official=0
        self.errors=0
    def resolve(self,item):
        sec=basic_sector(item)
        if sec!=UNKNOWN or not self.enabled:return sec
        name=canon(item["issuer"])
        if name in self.cache:return self.cache[name]
        if self.directory is None:
            self.directory=defaultdict(set)
            try:
                payload=w.http_json("https://www.sec.gov/files/company_tickers.json")
                for row in payload.values():
                    k=canon(row.get("title"))
                    if k:self.directory[k].add(str(row["cik_str"]).zfill(10))
            except Exception:
                self.errors+=1
        ids=self.directory.get(name,set())
        if len(ids)!=1 or self.remaining<=0:return UNKNOWN
        self.remaining-=1
        try:
            time.sleep(.15)
            cik=next(iter(ids))
            meta=w.http_json(w.SEC_DATA+"/submissions/CIK"+cik+".json")
            if str(meta.get("cik","")).zfill(10)!=cik or canon(meta.get("name"))!=name:
                raise ValueError("SIC issuer identity mismatch")
            sec=sic_sector(meta.get("sic"))
            if sec!=UNKNOWN:self.official+=1
        except Exception:
            self.errors+=1
            sec=UNKNOWN
        self.cache[name]=sec
        return sec

def doc_link(row):
    return w.filing_dir(row["cik"],row["accession"])+"/"+row["accession"]+"-index.htm"

def relevant(rows,filing,period):
    return sorted((r for r in rows if r["cik"]==filing["cik"] and r["report_date"]==period),
                  key=w.filing_order,reverse=True)

def equity_eligible(item):
    title=normalized(item["title"])
    if item["putcall"] or item["type"]!="SH":
        return False
    if re.search(r"\b(?:WARRANT|WARRANTS|WT|RIGHT|RIGHTS|PFD|PREF|PREFERRED|NOTE|NOTES|DEBENTURE|BOND)\b",title):
        return False
    if basic_sector(item)==FUND:
        return True
    # STMicroelectronics 2025 Form 20-F explicitly confirms that NY
    # registered shares are common shares. Restrict exceptional title to
    # the verified issuer and CUSIP, not every unfamiliar security class.
    if (title=="NY REGISTRY" and item["cusip"]=="861012102"
            and canon(item["issuer"])==canon("STMICROELECTRONICS N V")):
        return True
    return bool(re.search(r"\b(?:COM|COMMON|ORD|ORDINARY|ADR|ADS|CL|CLASS|SHS|SHARES|SHARE|SH)\b",title))

def snapshot(label,rows,filing,period):
    selected=[]
    for row in relevant(rows,filing,period):
        kind,count=history.read_cover(row)
        selected.append((row,count))
        if kind in ("FULL","RESTATEMENT"):break
    else:raise RuntimeError("Complete same-filer quarter unavailable "+period)
    result={}
    option_keys=set()
    other_keys=set()
    scales=[rank.verified_scale(label,r) for r,_ in selected]
    known=all(x is not None for x in scales)
    for row,count in reversed(selected):
        items,_=history.read_table(row,count)
        factor=rank.verified_scale(label,row)
        for item in items:
            k=(item["cusip"],item["putcall"],item["type"])
            title=normalized(item["title"])
            if item["putcall"]:
                option_keys.add(k)
                continue
            if not equity_eligible(item):
                other_keys.add(k)
                continue
            qty=D(item["shares"])
            if qty!=qty.to_integral_value():raise ValueError("Noninteger share quantity")
            val=D(item["value"])*D(factor) if known else None
            if k in result:
                old=result[k]
                if canon(old["issuer"])!=canon(item["issuer"]) or normalized(old["title"])!=title:
                    raise ValueError("Conflicting security rows for same CUSIP")
                old["shares"]+=qty
                if known:old["value"]+=val
            else:result[k]=dict(item,shares=qty,value=val)
    return {"rows":result,"options":option_keys,"other":other_keys,
            "known":known,"docs":[r for r,_ in reversed(selected)],"period":period}

def aggregate(current,previous,resolver):
    now,old=dict(current["rows"]),dict(previous["rows"])
    # Verified 1:1 corporate-action continuity, only across the actual
    # effective date and exact issuer/CUSIP pair. Never infer conversions
    # from similarity or the same number of shares alone.
    corporate=[]
    before=("Y95308105","","SH")
    after=("94352A104","","SH")
    effective="2026-08-10"
    if (previous.get("period","")<effective<=current.get("period","")
        and before in old and after in now and before not in now and after not in old
        and canon(old[before]["issuer"])==canon(now[after]["issuer"])=="WAVE LIFE SCIENCES"):
        prior=old.pop(before)
        old[after]=dict(prior,cusip=after)
        corporate.append({"issuer":"Wave Life Sciences","old_cusip":before[0],
            "new_cusip":after[0],"ratio":"1:1","effective":effective,
            "source":"https://www.nasdaqtrader.com/TraderNews.aspx?id=ECA2026-560"})
    keys=set(now)|set(old)
    all_known=current["known"] and previous["known"]
    def priority(k):
        return max((x.get("value") or D(0) for x in (now.get(k,{}),old.get(k,{}))))
    groups=defaultdict(lambda:{"up":[],"down":[],"old":D(0),"now":D(0),"new":0,"exit":0,"ambiguous":0,"rows":0})
    new_names={canon(now[k]["issuer"]) for k in set(now)-set(old)}
    old_names={canon(old[k]["issuer"]) for k in set(old)-set(now)}
    ambiguous=0
    unresolved=[]
    unknown_names=[]
    count=0
    for k in sorted(keys,key=lambda k:(-priority(k),k)):
        a,b=now.get(k),old.get(k)
        item=a or b
        sec=resolver.resolve(item)
        g=groups[sec]
        if sec==UNKNOWN:
            unknown_names.append({"issuer":item["issuer"],"cusip":item["cusip"]})
        g["rows"]+=1
        if all_known:
            g["now"]+=a["value"] if a else D(0)
            g["old"]+=b["value"] if b else D(0)
        if (a and b and canon(a["issuer"])!=canon(b["issuer"])) or (a and not b and canon(a["issuer"]) in old_names) or (b and not a and canon(b["issuer"]) in new_names):
            ambiguous+=1;g["ambiguous"]+=1
            unresolved.append({"issuer":item["issuer"],"cusip":item["cusip"],"reason":"증권 식별 변경 미확인"})
            continue
        qty=(a["shares"] if a else D(0))-(b["shares"] if b else D(0))
        if qty==0:continue
        # Suspicious split-like share/price changes are not counted as buying/selling.
        if all_known and a and b and a["value"]>0 and b["value"]>0:
            ratio=a["shares"]/b["shares"]
            inverse=(b["value"]/b["shares"])/(a["value"]/a["shares"])
            split=(ratio>=D("1.9") or ratio<=D(".53")) and min(abs(ratio-D(x))/D(x) for x in ("2","3","4","5","10","20",".5",".333333",".25",".2",".1",".05"))<D(".002") and abs(inverse-ratio)/ratio<D(".15")
            if split:
                ambiguous+=1;g["ambiguous"]+=1
                unresolved.append({"issuer":item["issuer"],"cusip":item["cusip"],"reason":"주식분할 의심·공식 비율 미확인"})
                continue
        src=a if qty>0 else b
        amount=abs(qty)*src["value"]/src["shares"] if src["value"] is not None else None
        g["up" if qty>0 else "down"].append({"issuer":src["issuer"],"cusip":src["cusip"],"title":src["title"],"qty":int(qty),"value":amount})
        g["new"]+=int(a is not None and b is None)
        g["exit"]+=int(b is not None and a is None)
        count+=1
    if sum(g["rows"] for g in groups.values())!=len(keys):raise RuntimeError("Industry row reconciliation failed")
    totals={x:sum((g[x] for g in groups.values()),D(0)) for x in ("old","now")}
    if all_known and (totals["old"]!=sum((x["value"] for x in old.values()),D(0)) or totals["now"]!=sum((x["value"] for x in now.values()),D(0))):
        raise RuntimeError("Industry valuation reconciliation failed")
    if count+ambiguous>len(keys):raise RuntimeError("Industry direction row count mismatch")
    return {"groups":dict(groups),"count":count,"all_known":all_known,"ambiguous":ambiguous,
            "corporate_actions":corporate,"unresolved":unresolved,"unknown_names":unknown_names,
            "total_rows":len(keys),"old_rows":len(old),"now_rows":len(now),"totals":totals,
            "option_old":len(previous["options"]),"option_now":len(current["options"]),
            "other_old":len(previous["other"]),"other_now":len(current["other"]),
            "sic_matches":resolver.official,"sic_errors":resolver.errors}

def collect(label,rows,filing,resolve=True):
    prev=history.periods(filing["report_date"],2)[1]
    current=snapshot(label,rows,filing,filing["report_date"])
    previous=snapshot(label,rows,filing,prev)
    data=aggregate(current,previous,Resolver(resolve))
    data.update({"old_period":prev,"current_docs":current["docs"],"old_docs":previous["docs"]})
    return data

def side_total(rows):
    return sum((r["value"] for r in rows),D(0)) if all(r["value"] is not None for r in rows) else None

def audit(report):
    gs=report["groups"]
    known=sum(g["rows"] for k,g in gs.items() if k!=UNKNOWN)
    return json.dumps({"rows":report["total_rows"],"classified":known,"unclassified":report["total_rows"]-known,
                       "changes":report["count"],"ambiguities":report["ambiguous"],"groups":len(gs),
                       "up":sum(len(g["up"]) for g in gs.values()),"down":sum(len(g["down"]) for g in gs.values()),
                       "options":[report["option_old"],report["option_now"]],"other":[report["other_old"],report["other_now"]],
                       "sic_matches":report["sic_matches"],"sic_errors":report["sic_errors"],
                       "corporate_actions":report.get("corporate_actions",[]),
                       "unresolved_sample":report.get("unresolved",[])[:20],
                       "unclassified_sample":report.get("unknown_names",[])[:20]},ensure_ascii=False)

def pages(label,filing,report,rate,basis,owner,reason):
    r=D(str(rate))
    if not r.is_finite() or r<=0:raise ValueError("Verified FX required")
    groups=report["groups"];known=report["all_known"]
    def amount(n):
        if n is None:return "금액 미검증"
        return rank.compact_usd(n)+"("+rank.compact_krw(n*r)+")"
    def representatives(rows):
        ordered=sorted(rows,key=lambda x:(x["value"] is not None,x["value"] or D(0),abs(x["qty"])),reverse=True)
        return "·".join(w.security_name_kr(x).replace("\n"," ")[:25] for x in ordered[:2])
    def order(side):
        candidates=[(k,g) for k,g in groups.items() if k not in (UNKNOWN,FUND) and g[side]]
        return sorted(candidates,key=lambda x:((side_total(x[1][side]) or D(0)) if known else D(len(x[1][side])),len(x[1][side]),x[0]),reverse=True)
    up,down=order("up"),order("down")
    def tops(xs,side):
        return " / ".join(k+" "+(amount(side_total(g[side])) if known else str(len(g[side]))+"건") for k,g in xs[:2]) or "없음"
    def total(side):
        return side_total([x for g in groups.values() for x in g[side]])
    c=report["total_rows"];missing=groups.get(UNKNOWN,{}).get("rows",0)
    common=[f"[13F 전체 업종 방향] {owner}",f"{report['old_period']} → {filing['report_date']} · 제출 {filing['filing_date']}",
            f"판정: {reason} · 분기말 신고 주식수 변화",
            "■ 집중 확대: "+tops(up,"up"),
            "■ 집중 축소: "+tops(down,"down"),
            f"■ 전체 비교 가능 변동: 확대 {sum(len(g['up']) for g in groups.values())}건 {amount(total('up'))} / 축소 {sum(len(g['down']) for g in groups.values())}건 {amount(total('down'))}",
            f"■ 분류·집계 {c-missing}/{c}증권(ETF 별도 포함) · 미분류 {missing} · 식별/분할 의심 {report['ambiguous']}건 방향 제외"]
    if known:
        common.append("■ 비중 분모(옵션·기타 비주식성 제외): "+amount(report["totals"]["old"])+" → "+amount(report["totals"]["now"]))
    else:common.append("■ 평가액 단위 미검증: 금액 순위 대신 변동 건수, 비중 비교 보류")
    body=[]
    # Preserve every industry, even unchanged positions; ETF and unresolved
    # groups are displayed explicitly at the end and excluded from top ranks.
    sorted_groups=sorted(groups.items(),key=lambda x:(x[0] in (UNKNOWN,FUND),-(x[1]["old"]+x[1]["now"]),x[0]))
    for sec,g in sorted_groups:
        u,d=g["up"],g["down"]
        if known and min(report["totals"].values())>0:
            a=g["old"]*100/report["totals"]["old"];b=g["now"]*100/report["totals"]["now"]
            weights=f" · 비중 {a:.2f}%→{b:.2f}% ({b-a:+.2f}%p)"
        else:weights=""
        body.append(f"■ {sec}"+(" · 양방향" if u and d else "")+weights)
        body.append(f"• 확대 {len(u)}건(신규 {g['new']}) {amount(side_total(u))}"+(" · "+representatives(u) if u else ""))
        body.append(f"• 축소 {len(d)}건(종료 {g['exit']}) {amount(side_total(d))}"+(" · "+representatives(d) if d else ""))
        if g["ambiguous"]:body.append(f"• 식별/분할 의심 {g['ambiguous']}건: 방향 합계 제외")
        body.append("")
    if report.get("corporate_actions"):
        common.append("■ 기업행동 확인: "+ " / ".join(x["issuer"]+" "+x["ratio"]+" 전환("+x["effective"]+")" for x in report["corporate_actions"])+" · 매수/매도 중복 계산 제외")
    if report.get("unresolved"):
        common.append("■ 방향 보류 증권: "+" · ".join(x["issuer"][:35] for x in report["unresolved"][:4])+(f" 외 {len(report['unresolved'])-4}건" if len(report["unresolved"])>4 else ""))
    tail=[f"※ 옵션 보유증권 {report['option_old']}→{report['option_now']}개, 기타 비주식성 {report['other_old']}→{report['other_now']}개: 별도·업종 주식합계 제외.",
          "※ 확대액=증가 주식수×이번 분기말 단가, 축소액=감소 주식수×직전 분기말 단가. 실제 체결대금·순매수 아님.",
          "※ 비중 변화에는 주가 효과 포함. ETF는 직접 산업 투자와 분리. 업종은 사업분류와 SEC SIC 보완, 미분류는 별도.",
          f"환율 1달러={r:,.2f}원 ({basis})",
          "SEC 공식 원문: "+doc_link(report["current_docs"][-1]),
          "SEC 이력 "+report["old_period"]+": "+doc_link(report["old_docs"][-1])]
    blocks=[];buf=[]
    for i in range(0,len(body)):
        buf.append(body[i])
        if body[i]=="":
            if len("\n".join(common+buf+tail))>3300:
                # Split only between whole sector blocks.
                last=len(buf)-1
                while last>0 and buf[last-1]!="":last-=1
                if not last:raise RuntimeError("Industry block exceeds message limit")
                blocks.append(buf[:last]);buf=buf[last:]
    if buf or not blocks:blocks.append(buf)
    out=["\n".join(common+[f"전체 업종 {i+1}/{len(blocks)}편",""]+block+tail) for i,block in enumerate(blocks)]
    if any(len(p)>3700 for p in out):raise RuntimeError("Industry message too long")
    return out

def signature(rows,filing):
    prior=history.periods(filing["report_date"],2)[1]
    selected=sorted((r["report_date"],r["accession"],r["form"]) for r in rows if r["cik"]==filing["cik"] and r["report_date"] in (filing["report_date"],prior))
    return hashlib.sha256(json.dumps(selected,separators=(",",":")).encode()).hexdigest()[:24]

def main(grouped,fx,owner_names):
    if not grouped:return
    state=w.load_state()
    if state.get(PENDING):
        print("13F_INDUSTRY_DELIVERY_UNCERTAIN reservation retained",file=sys.stderr);return
    lane=state.setdefault(STATE,{"marks":{},"receipts":{},"attempts":{}})
    marks,receipts,attempts=lane["marks"],lane["receipts"],lane["attempts"]
    plans=lane.setdefault("plans",{})
    jobs=[]
    for label,rows in grouped.items():
        checkpoint=state["managers"].get(label)
        if not checkpoint:continue
        latest=max(rows,key=lambda r:(r["report_date"],w.filing_order(r)))
        if latest["accession"]!=checkpoint.get("accession") or latest["cik"]!=checkpoint.get("cik"):continue
        sig=signature(rows,latest)
        mark=marks.get(label,{})
        correction=((label,latest["report_date"])==RECOVERY and mark.get("status")=="delivered"
                    and mark.get("report_revision")!=REPORT_REVISION)
        if mark.get("signature")==sig and not correction:continue
        recovery=(label,latest["report_date"])==RECOVERY and not mark
        if not mark and not recovery:
            cutoff=state.get("13f_legacy_cutoffs",{}).get(label,checkpoint)
            if not any(w.after_legacy_cutoff(row,cutoff) for row in rows):
                marks[label]={"signature":sig,"period":latest["report_date"],"status":"legacy_no_replay"}
                continue
        reason=("기존 업종 보고 오류 정정(2026-12-04 발송분·새 매매 아님)" if correction else
                "기존 보고 보완(과거 공시)" if recovery else ("정정 반영(새 매매 아님)" if mark.get("period")==latest["report_date"] or latest["form"]=="13F-HR/A" else "신규 분기 비교"))
        jobs.append((label,rows,latest,sig,reason,recovery or correction))
    jobs.sort(key=lambda x:(not x[-1],attempts.get(x[0],""),x[0]))
    token=(os.getenv("THIRTEENF_TELEGRAM_BOT_TOKEN") or os.getenv("KHS_POLICY_TELEGRAM_BOT_TOKEN") or "").strip()
    chat=(os.getenv("THIRTEENF_TELEGRAM_CHAT_ID") or os.getenv("KHS_POLICY_TELEGRAM_CHAT_ID") or "").strip()
    target=None
    for label,rows,filing,sig,reason,recovery in jobs[:2]:
        attempts[label]=dt.datetime.now(dt.timezone.utc).isoformat()
        batch="|".join((label,filing["cik"],filing["report_date"],sig,REPORT_REVISION))
        try:
            if batch in plans:
                plan=plans[batch]
                bodies=plan["bodies"]
                evidence=plan["audit"]
                if not bodies or not isinstance(evidence,dict):raise RuntimeError("Invalid saved industry report plan")
                print("13F_INDUSTRY_RESUME_FROZEN "+label)
            else:
                if any(k.startswith(batch+"|") for k in receipts):
                    raise RuntimeError("Partial delivery without saved report plan; manual reconciliation required")
                report=collect(label,rows,filing)
                rate,basis=fx()
                bodies=pages(label,filing,report,rate,basis,owner_names.get(label,label),reason)
                evidence=json.loads(audit(report))
                plans[batch]={"bodies":bodies,"audit":evidence}
                print("13F_INDUSTRY_SCAN "+label+" "+json.dumps(evidence,ensure_ascii=False))
        except Exception as exc:
            print(f"13F_INDUSTRY_UNVERIFIED {label} {type(exc).__name__}: {str(exc)[:150]}",file=sys.stderr)
            continue
        # Include all pages; reserve each separately, and never auto replay
        # after an uncertain response. Page keys use the source-doc signature.
        for i,body in enumerate(bodies):
            key=batch+"|"+str(i+1)
            if key in receipts:continue
            if not token or not chat:raise RuntimeError("Existing 13F route unavailable")
            if target is None:
                w.verify_bot(token);target=w.telegram_api(token,"getChat",{"chat_id":chat}).get("id")
                if type(target) is not int or not target or (chat.lstrip("-").isdigit() and int(chat)!=target):
                    raise RuntimeError("13F industry recipient mismatch")
            state[PENDING]={"key":key,"reserved_at":dt.datetime.now(dt.timezone.utc).isoformat()}
            w.persist_delivery_state(state,"Reserve verified full industry overview")
            receipt=w.send_message(token,str(target),body)
            mid=(receipt or {}).get("message_id")
            actual=((receipt or {}).get("chat") or {}).get("id")
            if type(mid) is not int or mid<=0 or actual!=target:raise RuntimeError("Industry delivery uncertain; reservation retained")
            receipts[key]={"message_id":mid,"recipient_fingerprint":hashlib.sha256(str(actual).encode()).hexdigest()[:16],
                           "confirmed_at":dt.datetime.now(dt.timezone.utc).isoformat(),"pages":len(bodies),"audit":evidence,
                           "body_sha256":hashlib.sha256(body.encode()).hexdigest()}
            state.pop(PENDING,None)
            w.persist_delivery_state(state,"Confirm verified full industry overview")
            print(f"13F_INDUSTRY_DELIVERY_CONFIRMED {label} page={i+1}/{len(bodies)} recipient_verified=true")
        if not all(batch+"|"+str(i+1) in receipts for i in range(len(bodies))):
            raise RuntimeError("Industry report incomplete; keep frozen plan")
        marks[label]={"signature":sig,"period":filing["report_date"],"status":"delivered","pages":len(bodies),"audit":evidence,"report_revision":REPORT_REVISION}
        plans.pop(batch,None)
    w.save_state(state)
    print(f"13F_INDUSTRY_WATCH tracked={len(grouped)} queued={len(jobs)}")

def self_test():
    def item(name,code,qty,val):
        return {"issuer":name,"cusip":code,"title":"COM","shares":D(qty),"value":D(val)}
    a=("111111111","","SH");b=("222222222","","SH");c=("333333333","","SH");d=("444444444","","SH")
    now={"rows":{a:item("Seagate Technology Hldngs PLC",a[0],150,3000),c:item("Palantir Technologies Inc",c[0],30,300),d:item("Unmapped Inc",d[0],20,400)},"known":True,"options":set(),"other":set()}
    old={"rows":{a:item("Seagate Technology Holdings",a[0],100,1000),b:item("Sandisk Corp",b[0],50,1000)},"known":True,"options":set(),"other":set()}
    # Known SEC name variants; use same canonical name for continuity fixture.
    old["rows"][a]["issuer"]=now["rows"][a]["issuer"]
    r=aggregate(now,old,Resolver(False));g=r["groups"]["메모리·저장장치"]
    assert side_total(g["up"])==D(1000) and side_total(g["down"])==D(1000)
    assert r["groups"][UNKNOWN]["up"] and r["count"]==4 and r["total_rows"]==4
    assert r["totals"]=={"old":D(2000),"now":D(3700)}
    assert basic_sector({"issuer":"ISHARES INC","title":"MSCI BRAZIL ETF"})==FUND
    assert basic_sector({"issuer":"H&R Block Inc","title":"COM"})==UNKNOWN
    assert basic_sector({"issuer":"Humana Inc","title":"COM"})=="의료보험·의료서비스"
    assert sic_sector("2836")=="바이오·제약" and sic_sector("3674")=="반도체·장비"
    assert basic_sector({"issuer":"Seagate Technology Hldngs Pl","title":"ORD SHS"})=="메모리·저장장치"
    assert basic_sector({"issuer":"Arm Holdings Plc","title":"SPONSORED ADS"})=="반도체·장비"
    assert basic_sector({"issuer":"Qnity Electronics Inc","title":"COMMON STOCK"})=="반도체·전자재료"
    assert canon("Dbv Technologies S A Sponsored")==canon("Dbv Technologies S A")
    stm=dict(item("Stmicroelectronics N V","861012102",1615380,86197),title="NY REGISTRY",putcall="",type="SH")
    assert equity_eligible(stm)
    assert not equity_eligible(dict(stm,cusip="111111111"))
    prev={"rows":{("Y95308105","","SH"):item("Wave Life Sciences Ltd","Y95308105",173000,1005)},"known":True,"options":set(),"other":set(),"period":"2026-06-30"}
    curr={"rows":{("94352A104","","SH"):item("Wave Life Sciences Inc","94352A104",173000,640)},"known":True,"options":set(),"other":set(),"period":"2026-09-30"}
    converted=aggregate(curr,prev,Resolver(False))
    assert converted["count"]==0 and converted["ambiguous"]==0 and len(converted["corporate_actions"])==1
    assert converted["totals"]=={"old":D(1005),"now":D(640)}
    print("13F_INDUSTRY_REGRESSION_PASS no_network=true no_telegram_send=true")
