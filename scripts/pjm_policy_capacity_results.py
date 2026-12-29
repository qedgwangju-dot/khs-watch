#!/usr/bin/env python3
"""PJM policy alert only. Official BRA discovery, complete-cohort validation.
Never write state or send Telegram here."""
from __future__ import annotations
import datetime as dt
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from bs4 import BeautifulSoup

INDEX = "https://www.pjm.com/markets-and-operations/rpm.aspx"
SEARCH = "https://insidelines.pjm.com/?s=capacity+auction"
RECOVERY_PDF = "https://www.pjm.com/-/media/DotCom/markets-ops/rpm/rpm-auction-info/2029-2030/2029-2030-bra-results-report.pdf"
RECOVERY_PRESS = "https://insidelines.pjm.com/pjm-capacity-auction-underscores-urgent-need-for-new-electricity-supply/"
N = r"([0-9][0-9,]*(?:\.[0-9]+)?)"
CORE = ("capacity_cleared_mw", "capacity_frr_mw", "capacity_total_mw", "capacity_price_usd_mw_day",
        "capacity_shortfall_mw", "capacity_reserve_margin_pct", "capacity_peak_load_increase_mw",
        "capacity_new_generation_uprates_mw")

def norm(s):
    s=s.replace("\u2019","'").replace("\u2013","-").replace("\u00ad","")
    s=re.sub(r"[\u200b\u200c\u200d\ufeff]","",s)
    return " ".join(s.split())

def val(s, *patterns):
    for p in patterns:
        m=re.search(p,s,re.I)
        if m:
            return float(m.group(1).replace(",",""))
    raise ValueError("required BRA metric missing")

def date(s):
    m=re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s+(20\d{2})\b",s,re.I)
    if not m: raise ValueError("BRA release date missing")
    return dt.datetime.strptime(" ".join(m.groups()),"%B %d %Y").date().isoformat()

def official(url):
    u=urlsplit(url)
    return u.scheme=="https" and (u.hostname=="pjm.com" or (u.hostname or "").endswith(".pjm.com"))

def report_year(url):
    m=re.search(r"/(20\d{2})-(20\d{2})/\1-\2-bra-results-report\.pdf$",urlsplit(url).path,re.I)
    return "/".join(m.groups()) if m and int(m.group(2))==int(m.group(1))+1 else None

def reports_from_index(raw):
    out={}
    for a in BeautifulSoup(raw,"html.parser").find_all("a",href=True):
        u=urljoin(INDEX,a["href"]); y=report_year(u)
        if official(u) and y: out[y]=u
    if not out: raise ValueError("no published BRA report links")
    return out

def validate(row):
    a,b=map(int,row["capacity_delivery_year"].split("/"))
    if b!=a+1 or dt.date.fromisoformat(row["capacity_release_date"])>dt.datetime.now(dt.timezone.utc).date():
        raise ValueError("invalid BRA date/year")
    if any(k not in row or row[k]<0 for k in CORE): raise ValueError("incomplete BRA cohort")
    if abs(row["capacity_cleared_mw"]+row["capacity_frr_mw"]-row["capacity_total_mw"])>2:
        raise ValueError("BRA + FRR reconciliation failed")
    if row["capacity_price_usd_mw_day"]<=0 or row["capacity_cleared_mw"]<=0 or not official(row["capacity_source_url"]):
        raise ValueError("invalid BRA source/price/capacity")
    return row

def pdf_text(raw,url):
    """Validate the actual BRA, not Appendix no-cap simulation. Accept either
    row-oriented or line-wrapped extraction; every value retains its cohort."""
    year=report_year(url); s=norm(raw)
    if not year or not re.search(re.escape(year)+r"\s*Base\s+Residual\s+Auction\s+Report",s,re.I):
        raise ValueError("BRA PDF delivery-year/title mismatch")
    def required(field,*patterns):
        try: return val(s,*patterns)
        except ValueError as exc: raise ValueError("BRA PDF field missing: "+field) from exc
    cleared=required("summary cleared UCAP",re.escape(year)+r"\s+Reliability\s+Pricing\s+Model\s*\(RPM\)\s+Base\s+Residual\s+Auction\s*\(BRA\)\s+cleared\s+"+N+r"\s*MW of Unforced Capacity")
    frr=required("FRR obligation",r"Fixed\s+Resource\s+Requirement\s*\(FRR\)\s+committed\s+"+N+r"\s*MW\s+UCAP")
    total=required("total UCAP",r"total procured capacity in the RTO.{0,300}?\bis\s+"+N+r"\s*MW\s+UCAP\s+or")
    gap=required("shortfall UCAP",r"MW\s+UCAP\s+or\s+"+N+r"\s*MW\s+UCAP\s+below\s+the\s+RTO\s+Reliability\s+Requirement")
    new=required("new/uprate UCAP",r"new generation and generation uprates(?: relative to the\s+\d{4}/\d{4}\s+BRA)?\s+was\s+"+N+r"\s*MW\s+UCAP")
    peak=required("forecast peak change",r"RTO\s+Forecast\s+Peak\s+Load\s*\(MW\)\s+increased(?:\s+by)?\s+"+N)
    # A page-order change must not select the appendix's simulated auction.
    # Search all rows, validate current-year row against actual summary MW,
    # then cross-check the actual price and reserve margins if present.
    def table(y,actual_mw=None):
        pat=(r"(?<!\d)"+re.escape(y)+r"\s*\$\s*"+N+r"\s+"+N+
             r"\s+"+N+r"\s*%\s+"+N+r"\s*%\s+"+N+r"\s*%")
        found=[]
        for match in re.finditer(pat,s,re.I):
            p,cl,t,rpm,rto=map(lambda x:float(x.replace(",","")),match.groups())
            if actual_mw is not None and abs(cl-actual_mw)>.2: continue
            if not (p>0 and cl>0 and 0<t<100 and -100<rpm<100 and -100<rto<100): continue
            row=dict(capacity_price_usd_mw_day=p,capacity_cleared_mw=cl,
                     capacity_target_reserve_margin_pct=t,capacity_rpm_reserve_margin_pct=rpm,
                     capacity_reserve_margin_pct=rto)
            if row not in found: found.append(row)
        if len(found)!=1: raise ValueError("BRA actual Table 2 row missing/ambiguous: "+y)
        return found[0]
    yy=year[:4]+"/"+year[-2:]
    row=table(yy,cleared)
    try:
        actual_price=val(s,r"all prices cleared at the price cap of\s*\$\s*"+N)
    except ValueError: actual_price=None
    if actual_price is not None and abs(actual_price-row["capacity_price_usd_mw_day"])>.005:
        raise ValueError("BRA actual price/table mismatch")
    try:
        actual_rpm=val(s,r"RPM cleared at a\s+"+N+r"\s*%\s*Installed Reserve Margin")
    except ValueError: actual_rpm=None
    if actual_rpm is not None and abs(actual_rpm-row["capacity_rpm_reserve_margin_pct"])>.05:
        raise ValueError("BRA RPM reserve/table mismatch")
    try:
        actual_rto=val(s,r"reserve margin procured for the entire RTO.{0,240}?\bis\s+"+N+r"\s*%")
    except ValueError: actual_rto=None
    if actual_rto is not None and abs(actual_rto-row["capacity_reserve_margin_pct"])>.05:
        raise ValueError("BRA RTO reserve/table mismatch")
    row.update(capacity_delivery_year=year,capacity_release_date=date(s[:1500]),
               capacity_frr_mw=frr,capacity_total_mw=total,capacity_shortfall_mw=gap,
               capacity_new_generation_uprates_mw=new,capacity_peak_load_increase_mw=peak,
               capacity_source_url=url,capacity_precision="official_pdf")
    # Prior figures must use the same actual auction table and narrative.
    prior_y=str(int(year[:4])-1)+"/"+year[2:4]
    prior={}
    try:
        prev=val(s,r"cleared\s+(?:decreased|increased)\s+by\s+[\d,.]+\s*MW\s*\(UCAP\)\s+from\s+"+N+r"\s*MW\s*\(UCAP\)\s+in the\s+"+
                 re.escape(str(int(year[:4])-1)+"/"+year[:4])+r"\s+BRA\s+to\s+[\d,.]+\s*MW\s*\(UCAP\)\s+in the\s+"+re.escape(year)+r"\s+BRA")
        # Cross-check candidate actual prior cleared MW; offered MW may also
        # appear in the report. A nonmatching Table 2 row is never accepted.
        prior=table(prior_y,prev)
    except ValueError:
        try: prior=table(prior_y)
        except ValueError: pass
    for field,pattern in (
        ("capacity_shortfall_mw",r"prior BRA\s*\("+N+r"\s*MW\s+UCAP\)\s+to this BRA"),
        ("capacity_new_generation_uprates_mw",r"new, uprated and reactivated generation increased from\s+"+N+r"\s*MW"),
    ):
        try: prior[field]=val(s,pattern)
        except ValueError: pass
    if prior: row["capacity_prior_table"]=prior
    return validate(row)


def press(raw,url):
    s=norm(BeautifulSoup(raw,"html.parser").get_text(" "))
    m=re.search(r"announced the results of its\s+(\d{4}/\d{4})\s+Base Residual Auction",s,re.I)
    if not m: raise ValueError("not BRA results body")
    dates=list(re.finditer(r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+20\d{2}\b",s[max(0,m.start()-1200):m.start()],re.I))
    if not dates: raise ValueError("publication date missing")
    body=s[m.start():]
    cleared=val(body,r"secured\s+"+N+r"\s*MW of unforced capacity")
    total=val(body,r"total procured capacity in the RTO.*?is\s+"+N+r"\s*MW UCAP",r"for a total of\s+"+N+r"\s*MW in UCAP available")
    row=dict(capacity_delivery_year=m.group(1),capacity_release_date=date(dates[-1].group()),
        capacity_cleared_mw=cleared,capacity_total_mw=total,capacity_frr_mw=total-cleared,
        capacity_shortfall_mw=val(body,r"is\s+"+N+r"\s*MW short of PJM.s Reliability Requirement",r"fell\s+"+N+r"\s*MW short of the amount needed",r"short of PJM.s reliability requirement by\s+"+N+r"\s*MW"),
        capacity_price_usd_mw_day=val(body,r"cleared at the federally approved price cap of \$"+N+r"/MW-day",r"price came in at.*?\$"+N+r"/MW-day"),
        capacity_reserve_margin_pct=val(body,r"or\s+"+N+r"% for the total RTO",r"reserve margin of\s+"+N+r"%"),
        capacity_new_generation_uprates_mw=val(body,r"cleared\s+"+N+r"\s*MW UCAP of new generation and generation uprates"),
        capacity_peak_load_increase_mw=val(body,r"forecasted peak load.*?approximately\s+"+N+r"\s*MW higher"),
        capacity_source_url=url,capacity_precision="official_press_rounded")
    for k,p in (("capacity_rpm_reserve_margin_pct",r"actual margin of\s+"+N+r"% for RPM"),("capacity_target_reserve_margin_pct",r"target Installed Reserve Margin was\s+"+N+r"%")):
        try: row[k]=val(body,p)
        except ValueError: pass
    return validate(row)

def checked(fetch,url,timeout):
    r=fetch(url,timeout)
    if not official(getattr(r,"url",url)): raise ValueError("non-PJM redirect")
    return r

def extract_pdf_bytes(data):
    """Bounded PJM-only extraction. Do not install into the shared runner.
    Use the system tool when available, otherwise a hash-pinned pure-Python
    wheel in a temporary directory, with no third-party dependencies."""
    if not isinstance(data,bytes) or b"%PDF-" not in data[:1024] or len(data)>25000000:
        raise ValueError("BRA PDF download invalid header/size")
    exe=shutil.which("pdftotext")
    if exe:
        try:
            result=subprocess.run([exe,"-layout","-","-"],input=data,stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,timeout=20,check=True)
            layout=result.stdout.decode("utf-8","replace")
            plain=subprocess.run([exe,"-","-"],input=data,stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,timeout=15,check=True).stdout.decode("utf-8","replace")
            return layout,plain
        except (OSError,subprocess.SubprocessError):
            pass
    with tempfile.TemporaryDirectory(prefix="pjm-pdf-") as tmp:
        root=Path(tmp)
        req=root/"requirements.txt"
        req.write_text("pypdf==7.4.2 --hash=sha256:50c057d2928b337757944aff50d9da4f72666381f9f94f3684f490f1380bd3f7\n",encoding="utf-8")
        # Download only the reviewed wheel, no global install or source build.
        subprocess.run([sys.executable,"-I","-m","pip","--isolated","--disable-pip-version-check",
            "download","--no-deps","--only-binary=:all:","--require-hashes","--retries","0",
            "--timeout","8","--index-url","https://pypi.org/simple","-r",str(req),"-d",tmp],
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=25,check=True)
        wheel=root/"pypdf-7.4.2-py3-none-any.whl"
        if not wheel.is_file(): raise RuntimeError("pinned PDF extractor unavailable")
        import hashlib
        if hashlib.sha256(wheel.read_bytes()).hexdigest()!="50c057d2928b337757944aff50d9da4f72666381f9f94f3684f490f1380bd3f7":
            raise RuntimeError("PDF extractor integrity failure")
        code="""import sys
from io import BytesIO
sys.path.insert(0,sys.argv[1])
from pypdf import PdfReader
doc=PdfReader(BytesIO(sys.stdin.buffer.read()))
if len(doc.pages)>100: raise ValueError("page limit")
import json
def extract(mode):
    chunks=[]
    for page in doc.pages:
        try: chunks.append(page.extract_text(extraction_mode=mode) or "")
        except Exception: chunks.append("")
    return "\\n".join(chunks)
print(json.dumps([extract("layout"),extract("plain")],ensure_ascii=True))
"""
        result=subprocess.run([sys.executable,"-I","-c",code,str(wheel)],input=data,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=25,check=True)
        import json
        variants=json.loads(result.stdout.decode("utf-8","replace"))
        if not isinstance(variants,list) or len(variants)!=2 or not all(isinstance(x,str) for x in variants):
            raise ValueError("BRA PDF extractor output invalid")
        return tuple(variants)

def precision_only(previous,current,key):
    """A more precise copy of the same release is not a new economic event."""
    if (previous.get("capacity_delivery_year")!=current.get("capacity_delivery_year") or
        previous.get("capacity_release_date")!=current.get("capacity_release_date") or
        previous.get("capacity_precision")!="official_press_rounded" or
        current.get("capacity_precision")!="official_pdf"):
        return False
    if key not in CORE: return False
    try:
        tol=50.0 if key=="capacity_peak_load_increase_mw" else 0.51 if key.endswith("_mw") else 0.005
        return abs(float(previous[key])-float(current[key]))<=tol
    except (KeyError,TypeError,ValueError):
        return False

def latest_capacity(previous,fetch,errors):
    saved={k:v for k,v in previous.items() if k.startswith("capacity_")}
    try: links=reports_from_index(checked(fetch,INDEX,25).text)
    except Exception as e:
        errors.append("PJM 최신 경매 공식목록: "+type(e).__name__); links={}
    wanted=max(links,default="")
    candidates={**links}
    candidates.setdefault(report_year(RECOVERY_PDF),RECOVERY_PDF)
    latest=max(candidates); chosen=None
    try:
        url=candidates[latest]
        r=checked(fetch,url,30)
        failures=[]
        for mode,raw in zip(("layout","plain"),extract_pdf_bytes(r.content)):
            try:
                chosen=pdf_text(raw,url)
                print("pjm_bra_pdf_verified=true mode="+mode)
                break
            except ValueError as exc:
                failures.append(mode+":"+str(exc))
        if chosen is None:
            raise ValueError("; ".join(failures))
    except Exception as e:
        # ValueError strings above describe only static fields, never URLs or secrets.
        detail=" · "+str(e)[:240] if isinstance(e,ValueError) else " · PDF 추출기 미설치" if isinstance(e,RuntimeError) and "미설치" in str(e) else ""
        status=getattr(getattr(e,"response",None),"status_code",None)
        errors.append("PJM 최신 경매 상세 PDF: "+type(e).__name__+detail+(f" HTTP {status}" if status else ""))
    if chosen is None:
        urls=[RECOVERY_PRESS]
        try:
            soup=BeautifulSoup(checked(fetch,SEARCH,25).text,"html.parser")
            for a in soup.find_all("a",href=True):
                u=urljoin(SEARCH,a["href"]); title=norm(a.get_text(" ")).lower()
                if official(u) and "capacity auction" in title and "capacity-auction" in urlsplit(u).path.lower() and u not in urls:
                    urls.append(u)
        except Exception as e: errors.append("PJM 공식 보도 검색: "+type(e).__name__)
        parsed=[]
        for u in urls[:6]:
            try: parsed.append(press(checked(fetch,u,25).text,u))
            except Exception: continue
        if parsed: chosen=max(parsed,key=lambda x:(x["capacity_delivery_year"],x["capacity_release_date"]))
    old=saved.get("capacity_delivery_year","")
    if chosen is None or chosen["capacity_delivery_year"]<max(wanted,old):
        errors.append("PJM 최신 경매 결과 미확인·기존 공식값 유지")
        if all(k in saved for k in CORE): return saved
        raise RuntimeError("no complete verified BRA snapshot")
    if not wanted: errors.append("PJM 공식목록 미확인·추가 발표 여부 불명")
    if chosen["capacity_delivery_year"]==old:
        if saved.get("capacity_precision")=="official_pdf" and chosen["capacity_precision"]!="official_pdf": return saved
        if all(k in saved and abs(chosen[k]-saved[k])<=.5 for k in CORE):
            if saved.get("capacity_precision")!="official_pdf" and chosen.get("capacity_precision")=="official_pdf":
                return {**saved,**chosen}
            return {**chosen,**saved}
    if old and old!=chosen["capacity_delivery_year"]:
        prior={k:v for k,v in saved.items() if k in CORE or k in ("capacity_delivery_year","capacity_rpm_reserve_margin_pct","capacity_target_reserve_margin_pct")}
        prior.update(chosen.get("capacity_prior_table",{}))
        chosen["capacity_previous"]=prior
    elif saved.get("capacity_previous"):
        chosen["capacity_previous"]={**saved["capacity_previous"],**chosen.get("capacity_prior_table",{})}
    return chosen

def regression_checks():
    pdf="""2029/2030 Base Residual Auction Report December 22, 2026
The 2029/2030 Reliability Pricing Model (RPM) Base Residual Auction (BRA) cleared 131,466.2 MW of Unforced Capacity.
The Fixed Resource Requirement (FRR) committed 10,932.9 MW UCAP to meet the FRR obligation.
The total procured capacity in the RTO, which includes RPM and the amount of FRR committed to meet the FRR obligation, is 142,399.1 MW UCAP or 16,313.3 MW UCAP below the RTO Reliability Requirement. Prior BRA (6,831.3 MW UCAP) to this BRA (16,313.3 MW UCAP).
The total amount of new generation and generation uprates relative to the 2028/2029 BRA was 1,343.7 MW UCAP.
RTO Forecast Peak Load (MW) increased 5,963.
2028/29 $325.00 138,317.8 20.0% 14.4% 14.7% $16.4
2029/30
$337.83 131,466.2 20.4% 7.1% 8.0% $16.2
Appendix: auction simulation
2029/30 $594.48 131,965.6 20.4% 7.8% 8.7% $32.4"""
    raw="""<article>December 22, 2026
PJM announced the results of its 2029/2030 Base Residual Auction, which secured 131,466 MW of unforced capacity.
The capacity procured in the auction is 16,313 MW short of PJM’s Reliability Requirement.
The forecasted peak load is 171,916 MW, approximately 6,000 MW higher.
Capacity prices cleared at the federally approved price cap of $337.83/MW-day.
The target Installed Reserve Margin was 20.4%, compared with the actual margin of 7.1% for RPM or 8.0% for the total RTO.
The total procured capacity in the RTO, including FRR, is 142,399 MW UCAP.
The auction cleared 1,344 MW UCAP of new generation and generation uprates.</article>"""
    a=pdf_text(pdf,RECOVERY_PDF); b=press(raw,RECOVERY_PRESS)
    assert a["capacity_shortfall_mw"]==16313.3 and a["capacity_reserve_margin_pct"]==8
    assert a["capacity_rpm_reserve_margin_pct"]==7.1 and a["capacity_prior_table"]["capacity_rpm_reserve_margin_pct"]==14.4
    assert a["capacity_prior_table"]["capacity_shortfall_mw"]==6831.3
    try: pdf_text(pdf.replace("131,466.2 20.4%","131,965.6 20.4%"),RECOVERY_PDF)
    except ValueError: pass
    else: raise AssertionError("simulated auction accepted")
    try: pdf_text(pdf.replace("RTO Forecast Peak Load","unrelated load"),RECOVERY_PDF)
    except ValueError as exc: assert "forecast peak change" in str(exc)
    else: raise AssertionError("missing PDF field accepted")
    assert b["capacity_shortfall_mw"]==16313 and b["capacity_frr_mw"]==10933
    assert all(precision_only(b,a,k) for k in CORE)
    assert not precision_only(b,dict(a,capacity_shortfall_mw=17000),"capacity_shortfall_mw")
    assert not precision_only(b,dict(a,capacity_delivery_year="2030/2031"),"capacity_shortfall_mw")
    assert reports_from_index('<a href="'+RECOVERY_PDF+'">Report</a>')["2029/2030"]==RECOVERY_PDF
    try: press(raw.replace("16,313 MW short","16,313 MW"),RECOVERY_PRESS)
    except ValueError: pass
    else: raise AssertionError("incomplete result accepted")
    def fail(url,timeout): raise OSError("fixture")
    errs=[]
    assert latest_capacity(a,fail,errs)==a and errs
    print("pjm_policy_capacity_discovery_precision_hold_regression=passed")

def live_probe():
    """Read-only official-source check on a PJM code-push, never send or save."""
    import json
    import requests
    state=Path("data/pjm_data_center_policy_state.json")
    saved={}
    if state.exists():
        saved=json.loads(state.read_text(encoding="utf-8")).get("baseline") or {}
    errors=[]
    def fetch(url,timeout):
        r=requests.get(url,headers={"User-Agent":"khs-watch/1.0 (+https://github.com/qedgwangju-dot/khs-watch)"},
                       timeout=(5,min(timeout,20)))
        r.raise_for_status()
        return r
    try:
        # Probe the same published report and the same extraction/parser as production,
        # rather than a hard-coded success or the rounded press fallback.
        response=checked(fetch,RECOVERY_PDF,25)
        issues=[]
        parsed=None
        for mode,raw in zip(("layout","plain"),extract_pdf_bytes(response.content)):
            try:
                parsed=pdf_text(raw,RECOVERY_PDF)
                print("pjm_live_pdf_probe=passed mode="+mode+" delivery_year="+parsed["capacity_delivery_year"]+
                      " shortage="+str(parsed["capacity_shortfall_mw"])+" cleared="+str(parsed["capacity_cleared_mw"])+
                      " peak_change="+str(parsed["capacity_peak_load_increase_mw"]))
                break
            except ValueError as exc:
                issues.append(mode+":"+str(exc))
        if parsed is None:
            print("pjm_live_pdf_probe=failed reason="+"; ".join(issues)[:400])
            return 2
        if saved:
            assert parsed["capacity_delivery_year"]>=saved.get("capacity_delivery_year","")
        return 0
    except Exception as exc:
        # Do not emit HTTP exception strings containing request details.
        print("pjm_live_pdf_probe=failed type="+type(exc).__name__+
              (" detail="+str(exc)[:250] if isinstance(exc,ValueError) else ""))
        return 2

if __name__=="__main__":
    if sys.argv[1:]==["--live-probe"]:
        raise SystemExit(live_probe())
    regression_checks()
