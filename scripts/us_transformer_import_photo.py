"""Dedicated US Census monthly transformer image and durable delivery gate.

No other alert is converted to an image. A request with uncertain delivery is
held for reconciliation, never automatically resent.
"""
from __future__ import annotations
import base64
import hashlib
import hmac
import html
import io
import json
import math
import os
import pathlib
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from us_ai_grid_bottleneck_watch import (
    month_shift, month_key, usd_text, transformer_policy_effect_status,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
SPEC = OUT / "us_transformer_import_report.json"
PHOTO = OUT / "us_transformer_import_report.png"
PROBLEM = OUT / "us_transformer_import_photo_problem.json"
RECEIPT = OUT / "us_transformer_import_photo_receipt.json"
ALERT = OUT / "us_ai_grid_bottleneck_alert.txt"
PENDING = OUT / "us_ai_grid_bottleneck_pending_state.json"
STATE = ROOT / "data/us_ai_grid_bottleneck_state.json"
JOURNAL_PATH = "data/us_transformer_import_delivery.json"
SCOPES = (
    ("primary_850423", "대형 액체절연 변압기", "HS 850423 · 10,000kVA 초과"),
    ("liquid_850421_23", "액체절연 변압기 전체", "HS 850421~850423"),
)
BLUE, RED, DARK, MUTED, BG = "#2563a6", "#b93c40", "#193247", "#53697d", "#f1f5f9"


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def now_kst():
    return datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")


def checked_scope(row):
    total = row.get("world_usd")
    if type(total) is not int or total <= 0:
        raise ValueError("invalid scope denominator")
    for name in ("china", "korea"):
        amount, share = row.get(name + "_usd"), row.get(name + "_share_pct")
        if type(amount) is not int or not 0 <= amount <= total or not isinstance(share, (int, float)) or not math.isfinite(share):
            raise ValueError("invalid amount/share")
        if not math.isclose(share, amount / total * 100, abs_tol=0.00001):
            raise ValueError("share/amount mismatch")
    if row["china_usd"] + row["korea_usd"] > total:
        raise ValueError("origin total exceeds denominator")
    top = row.get("top_origins")
    if not isinstance(top, list) or not top or len(top) > 6:
        raise ValueError("missing top origins")
    codes = set()
    prev = total
    for r in top:
        a, s, c = r.get("usd"), r.get("share_pct"), r.get("cty_code")
        if not isinstance(c, str) or c in codes or not r.get("name"):
            raise ValueError("invalid or repeated origin")
        if type(a) is not int or not 0 <= a <= prev or not isinstance(s, (float, int)) or not math.isfinite(s):
            raise ValueError("invalid origin rank")
        if not math.isclose(s, a / total * 100, abs_tol=0.00001):
            raise ValueError("invalid origin share")
        if c in ("5700", "5800") and a != row["china_usd" if c == "5700" else "korea_usd"]:
            raise ValueError("origin/summary mismatch")
        codes.add(c)
        prev = a
    if sum(r["usd"] for r in top) > total:
        raise ValueError("origin sum exceeds denominator")
    return row


def snapshot(spec):
    month = spec["month"]
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise ValueError("invalid statistical month")
    cur = spec["trade_state"]["history"][month]
    if cur["month"] != month or not cur["source_url"].startswith("https://www.census.gov/trade/downloads/"):
        raise ValueError("incorrect month/source")
    for key, _, _ in SCOPES:
        checked_scope(cur[key])
    return cur


def render(spec):
    from PIL import Image, ImageDraw, ImageFont
    cur = snapshot(spec)
    month, state = spec["month"], spec["trade_state"]
    history = state["history"]
    rate, rate_date = spec.get("rate"), spec.get("rate_date") or ""
    if rate is not None and (not isinstance(rate, (int, float)) or not math.isfinite(rate) or not 500 <= rate <= 3000 or not rate_date):
        raise ValueError("invalid exchange rate")
    y, m = map(int, month.split("-"))
    months = [month_key(*month_shift(y,m,i)) for i in range(-5,1)]
    fontpath = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    boldpath = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
    fonts = {}
    def f(size, bold=False):
        k = (size, bold)
        if k not in fonts:
            fonts[k] = ImageFont.truetype(boldpath if bold else fontpath, size, index=1)
        return fonts[k]
    im = Image.new("RGB", (1200, 2460), BG)
    d = ImageDraw.Draw(im)
    def txt(x,y,s,size=26,color=DARK,bold=False,anchor=None):
        d.text((x,y),str(s),font=f(size,bold),fill=color,anchor=anchor)
    def wrap(x,y,s,width=1065,size=25,color=MUTED,bold=False):
        for para in str(s).splitlines():
            line = ""
            for ch in para:
                if line and d.textlength(line+ch,font=f(size,bold)) > width:
                    txt(x,y,line,size,color,bold)
                    y += size + 11
                    line = ""
                line += ch
            if line:
                txt(x,y,line,size,color,bold)
                y += size + 11
        return y
    def panel(y,h):
        d.rounded_rectangle((35,y,1165,y+h),radius=22,fill="white",outline="#d4dfeb",width=2)
    d.rectangle((0,0,1200,150),fill=DARK)
    txt(48,24,"미국 변압기 수입구조",49,"white",True)
    txt(48,91,month+" | 월간 일반수입 · 원산지 기준",29,"white")
    txt(50,165,"U.S. Census Port HS6 · 금액 비중 · 한국/중국 비교",25,MUTED)
    def plot_scope(y,key,title,subtitle):
        row = cur[key]
        panel(y,530)
        txt(62,y+19,title,34,DARK,True)
        txt(62,y+66,subtitle,24,MUTED)
        txt(1138,y+66,"전체 "+usd_text(row["world_usd"],rate),23,MUTED,anchor="ra")
        prior = history.get(months[-2],{}).get(key)
        for i,(name,ko,color) in enumerate((("korea","한국",BLUE),("china","중국",RED))):
            yy=y+119+67*i
            current=row[name+"_share_pct"]
            prev=prior.get(name+"_share_pct") if isinstance(prior,dict) else None
            label=f"{current:.1f}%" if prev is None else f"{prev:.1f}% → {current:.1f}% ({current-prev:+.1f}%p)"
            txt(65,yy,ko,32,color,True)
            txt(171,yy,label,30,DARK,True)
            txt(1137,yy,usd_text(row[name+"_usd"],rate),25,MUTED,anchor="ra")
        xs=[132+i*186 for i in range(6)]
        values={n:[history.get(m,{}).get(key,{}).get(n+"_share_pct") for m in months] for n in ("korea","china")}
        observed=[v for seq in values.values() for v in seq if isinstance(v,(float,int)) and math.isfinite(v) and 0<=v<=100]
        ymax=max(30,int(math.ceil(max(observed+[0])/10))*10)
        top,bottom=y+298,y+466
        def yy(v):
            return bottom-(bottom-top)*v/ymax
        for tick in range(0,ymax+1,10 if ymax<=50 else 20):
            Y=yy(tick)
            d.line((132,Y,1062,Y),fill="#e0e8f0",width=2)
            txt(111,Y,f"{tick}%",20,MUTED,anchor="rm")
        for n,color in (("korea",BLUE),("china",RED)):
            old=None
            for x,v in zip(xs,values[n]):
                if not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<=v<=100:
                    old=None
                    continue
                Y=yy(v)
                if old is not None:
                    d.line((old[0],old[1],x,Y),fill=color,width=5)
                d.ellipse((x-5,Y-5,x+5,Y+5),fill=color)
                offset=-13 if n=="korea" else 12
                txt(x,Y+offset,f"{v:.1f}",21,color,True,anchor="ms" if n=="korea" else "mt")
                old=(x,Y)
        for x,m in zip(xs,months):
            txt(x,y+491,m[2:],20,MUTED,anchor="mt")
    plot_scope(210,*SCOPES[0])
    plot_scope(760,*SCOPES[1])
    panel(1310,427)
    txt(62,1331,"액체절연 전체 · 주요 원산지",33,DARK,True)
    txt(1135,1337,"금액 비중 / 원화 환산",23,MUTED,anchor="ra")
    for i,r in enumerate(cur["liquid_850421_23"]["top_origins"]):
        y=1396+i*50
        color=BLUE if r["cty_code"]=="5800" else RED if r["cty_code"]=="5700" else "#91a5b8"
        txt(65,y,r["name"],25,DARK,True)
        d.rounded_rectangle((260,y+7,690,y+28),radius=10,fill="#e9eef4")
        end=260+430*r["share_pct"]/100
        if end>260:
            d.rounded_rectangle((260,y+7,end,y+28),radius=9,fill=color)
        txt(795,y,f'{r["share_pct"]:.1f}%',26,color,True,anchor="ra")
        amount=(f'약 {r["usd"]*rate/100_000_000:,.0f}억원' if rate is not None else usd_text(r["usd"],rate))
        txt(1135,y,amount,25,MUTED,anchor="ra")
    panel(1757,604)
    txt(62,1777,"정책 판정 · 한국 기업 실적 연결",32,DARK,True)
    y=wrap(65,1833,transformer_policy_effect_status(month,history),bold=True,color=DARK)
    # Preserve optional conclusions and year-on-year comparison from the
    # existing monthly report rather than silently dropping its conditions.
    for line in spec["notice"].splitlines():
        if "<b>현재 판정:</b>" in line or "<b>전년동월 대비 점유율:</b>" in line:
            y=wrap(65,y+7,html.unescape(re.sub(r"<[^>]+>","",line)),size=24)
    y=wrap(65,y+7,"EO 14421은 중국산 변압기 전면 금지가 아닙니다. HTS만으로 전압·외국기업 지정·DOE 위험판정을 확인할 수 없습니다.")
    y=wrap(65,y+7,"효성중공업 · HD현대일렉트릭 · LS ELECTRIC",size=27,bold=True,color=DARK)
    y=wrap(65,y+4,"북미 신규수주·수주잔고·가격·가동률과 함께 확인해야 실적 연결 신뢰도가 높아집니다.",size=24)
    if y>2350:
        raise ValueError("policy panel overflow")
    foot=f"자료: Census Port HS6 | 환율 1달러={rate:,.2f}원 ({rate_date})" if rate is not None else "자료: Census Port HS6 | 환율 조회 실패 · 원화 환산 미확인"
    txt(50,2380,foot,23,MUTED)
    txt(50,2414,"누락 월은 연결하지 않음 · 수입금액은 기업 확정 수주/매출이 아님",22,MUTED)
    buf=io.BytesIO()
    im.save(buf,format="PNG",optimize=True)
    blob=buf.getvalue()
    if len(blob)>9_500_000 or not blob.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid photo output")
    with Image.open(io.BytesIO(blob)) as check:
        check.verify()
    return blob


def caption(spec):
    cur=snapshot(spec)
    policy=spec["trade_state"]["policy"]["whitehouse"]
    if not policy.startswith("https://www.whitehouse.gov/"):
        raise ValueError("invalid policy link")
    return (f'<b>미국 변압기 수입구조 월간 추적 — {spec["month"]}</b>\n'
            f'<a href="{html.escape(cur["source_url"],quote=True)}">Census 원자료</a> · '
            f'<a href="{html.escape(policy,quote=True)}">EO 14421 원문</a>\n'
            "일반수입·원산지·금액 기준. 정책 판정은 이미지 참조.")


def request_json(url,data=None,headers=None,method=None,timeout=30):
    req=urllib.request.Request(url,data=data,headers=headers or {},method=method)
    with urllib.request.urlopen(req,timeout=timeout) as res:
        return json.loads(res.read().decode("utf-8"))


class Journal:
    def __init__(self):
        repo=os.environ["GITHUB_REPOSITORY"]
        token=os.environ["GITHUB_TOKEN"].strip()
        if not token or not re.fullmatch(r"[\w.-]+/[\w.-]+",repo):
            raise ValueError("journal configuration missing")
        self.url=f"https://api.github.com/repos/{repo}/contents/{JOURNAL_PATH}"
        self.headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","Content-Type":"application/json"}
    def read(self):
        try:
            r=request_json(self.url+"?ref=main",headers=self.headers)
        except urllib.error.HTTPError as e:
            if e.code==404:
                return {"version":1,"months":{}},None
            raise
        j=json.loads(base64.b64decode(r["content"]))
        if j.get("version")!=1 or not isinstance(j.get("months"),dict):
            raise ValueError("invalid journal")
        return j,r["sha"]
    def put(self,month,record,prior):
        data,sha=self.read()
        if data["months"].get(month)!=prior:
            raise ValueError("journal changed concurrently")
        data["months"][month]=record
        args={"message":"chore: checkpoint US transformer monthly photo delivery","branch":"main","content":base64.b64encode(canonical(data)+b"\n").decode()}
        if sha:
            args["sha"]=sha
        try:
            request_json(self.url,canonical(args),self.headers,"PUT")
        except Exception:
            # A lost response is not proof that the write failed.
            pass
        actual,_=self.read()
        if actual["months"].get(month)!=record:
            raise ValueError("journal checkpoint not confirmed")


def resolve_chat(token,destination):
    query=urllib.parse.urlencode({"chat_id":destination})
    r=request_json(f"https://api.telegram.org/bot{token}/getChat?{query}")
    chat=r.get("result") or {}
    cid=chat.get("id")
    match=(str(chat.get("username","")).casefold()==destination[1:].casefold() if destination.startswith("@") else str(cid)==destination)
    if not r.get("ok") or type(cid) is not int or not match:
        raise ValueError("destination not verified")
    return cid


class ExplicitRejection(Exception):
    pass


def send_photo(token,cid,blob,message):
    boundary="----us-transformer-"+uuid.uuid4().hex
    parts=[]
    for key,value in (("chat_id",str(cid)),("caption",message),("parse_mode","HTML")):
        parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n").encode())
    parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"transformer.png\"\r\nContent-Type: image/png\r\n\r\n").encode()+blob+b"\r\n")
    body=b"".join(parts)+f"--{boundary}--\r\n".encode()
    try:
        r=request_json(f"https://api.telegram.org/bot{token}/sendPhoto",body,{"Content-Type":f"multipart/form-data; boundary={boundary}"},"POST",45)
    except urllib.error.HTTPError as e:
        if 400<=e.code<500:
            try:
                err=json.loads(e.read().decode())
                rejected=err.get("ok") is False and err.get("error_code")==e.code
            except Exception:
                rejected=False
            if rejected:
                raise ExplicitRejection("Telegram explicitly rejected photo") from None
        raise
    sent=r.get("result") or {}
    mid=sent.get("message_id")
    if r.get("ok") is not True or (sent.get("chat") or {}).get("id")!=cid or type(mid) is not int or mid<=0 or not sent.get("photo"):
        raise ValueError("photo acknowledgement not verified")
    return mid


def deliver(spec,blob,token,destination,journal,resolve=resolve_chat,send=send_photo):
    cur=snapshot(spec)
    message=caption(spec)
    month=spec["month"]
    cid=resolve(token,destination)
    # Never persist the raw recipient ID, username or token.
    route=hmac.new(token.encode(),str(cid).encode(),hashlib.sha256).hexdigest()
    h=digest(cur)
    data,_=journal.read()
    old=data["months"].get(month)
    if old:
        if old.get("route")!=route or old.get("snapshot_sha256")!=h:
            raise ValueError("month or destination differs from durable delivery record")
        if old.get("status")=="confirmed" and old.get("recipient_verified") is True and type(old.get("message_id")) is int and old["message_id"]>0:
            return old
        if old.get("status")!="rejected":
            raise ValueError("previous attempt unresolved; no automatic resend")
    record={"status":"attempting","snapshot_sha256":h,"route":route,"attempt":uuid.uuid4().hex,"at_kst":now_kst()}
    journal.put(month,record,old)
    try:
        mid=send(token,cid,blob,message)
        if type(mid) is not int or mid<=0:
            raise ValueError("invalid acknowledgement")
    except ExplicitRejection:
        journal.put(month,{**record,"status":"rejected"},record)
        raise
    except Exception:
        try:
            journal.put(month,{**record,"status":"unconfirmed"},record)
        except Exception:
            pass
        raise
    confirmed={**record,"status":"confirmed","recipient_verified":True,"message_id":mid,"confirmed_at_kst":now_kst()}
    journal.put(month,confirmed,record)
    return confirmed


def write_json(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def restore_monthly():
    prior=json.loads(STATE.read_text(encoding="utf-8"))
    candidate=json.loads(PENDING.read_text(encoding="utf-8"))
    if "transformer_imports" in prior:
        candidate["transformer_imports"]=prior["transformer_imports"]
    else:
        candidate.pop("transformer_imports",None)
    write_json(PENDING,candidate)


def strip_monthly(text,notice):
    if not notice or text.count(notice)!=1:
        raise ValueError("monthly text partition mismatch")
    return text.replace(notice,"",1).strip()


def main():
    if not SPEC.exists():
        return
    spec=json.loads(SPEC.read_text(encoding="utf-8"))
    if os.environ.get("GRID_MANUAL_TEST")=="true":
        restore_monthly()
        return
    original=ALERT.read_text(encoding="utf-8").strip()
    rest=strip_monthly(original,spec["notice"])
    ALERT.write_text(rest+"\n" if rest else "",encoding="utf-8")
    try:
        blob=render(spec)
        PHOTO.write_bytes(blob)
        rec=deliver(spec,blob,os.environ["DATA_CENTER_TELEGRAM_BOT_TOKEN"].strip(),os.environ["DATA_CENTER_TELEGRAM_CHAT_ID"].strip(),Journal())
        write_json(RECEIPT,{"message_ids":[rec["message_id"]],"recipient_verified":True,"month":spec["month"],"confirmed_at_kst":rec["confirmed_at_kst"]})
        print("transformer_monthly_photo_confirmed=true month="+spec["month"])
    except Exception as exc:
        restore_monthly()
        write_json(PROBLEM,{"month":spec["month"],"status":"unconfirmed","category":type(exc).__name__})
        print("transformer_monthly_photo_confirmed=false; monthly state preserved; category="+type(exc).__name__)


if __name__=="__main__":
    main()
