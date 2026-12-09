#!/usr/bin/env python3
"""Deterministic Korean image reports for the four specifically approved Warsh paths.
Existing alert predicates remain in the caller. Durable per-topic send receipts.
"""
import hashlib
import html
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

class NotSent(RuntimeError):
    """No Telegram POST was accepted; safe for the existing retry policy."""

TOPICS={"treasury2y","employment","money_credit","oil_rates"}

def identity(*parts):
    return hashlib.sha256(json.dumps(parts,sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()

def plain(s):
    s=html.unescape(re.sub(r"<[^>]+>","",str(s)))
    return (s.replace("NFP","비농업 고용").replace("10Y","10년물").replace("2Y","2년물")
             .replace("Brent","브렌트").replace("WTI","WTI").replace("Federal Reserve","연준"))

def fonts():
    from PIL import Image, ImageDraw, ImageFont
    def select():
        try:
            paths=subprocess.check_output(["fc-list",":lang=ko","-f","%{file}\n"],text=True,timeout=5).splitlines()
            paths=[x for x in paths if Path(x).is_file()]
            if not paths:return None
            n=next((x for x in paths if "nanumgothic.ttf" in x.lower()),paths[0])
            b=next((x for x in paths if "nanumgothicbold.ttf" in x.lower()),n)
            ImageFont.truetype(n,26)
            return n,b
        except (OSError,subprocess.SubprocessError):return None
    selected=select()
    if not selected:
        subprocess.run(["sudo","-n","apt-get","-qq","update"],check=True,timeout=22)
        subprocess.run(["sudo","-n","apt-get","-qq","install","-y","--no-install-recommends","fonts-nanum"],check=True,timeout=22)
        selected=select()
    if not selected:raise NotSent("Korean font unavailable")
    return Image,ImageDraw,ImageFont,selected

def dependencies():
    try:import PIL
    except ImportError:
        subprocess.run([sys.executable,"-m","pip","install","--quiet","Pillow==11.3.0"],check=True,timeout=30)
    return fonts()

def chart(title, points, unit, color="#087ca1",style="line"):
    if len(points)<2:return None
    p=[]
    for k,v in points:
        if not isinstance(v,(float,int)) or isinstance(v,bool) or not math.isfinite(v):
            return None
        p.append((str(k),float(v)))
    return {"title":title,"points":p,"unit":unit,"color":color,"style":style}

def employment_charts(text):
    t=plain(text);out=[]
    for line in t.splitlines():
        if "실업률 3개월" in line:
            points=[(m+"월",float(v)) for m,v in re.findall(r"(\d{1,2})월\s+([\d.]+)%",line)]
            c=chart("실업률 3개월 추세",points,"%")
            if c:out.append(c)
        if "비농업 고용" in line and "당월" in line:
            a=re.search(r"당월\s+([+-]?\d+(?:\.\d+)?)천명",line)
            b=re.search(r"최근 3개월 평균\s+([+-]?\d+(?:\.\d+)?)천명",line)
            if a and b:
                c=chart("비농업 고용 증가폭 비교",[("3개월 평균",float(b[1])),("당월",float(a[1]))],"천명","#177c6e","bar")
                if c:out.append(c)
    return out

def corrected_employment(text):
    # Preserve policy predicates; prevent an unemployment decline from being described as deterioration.
    charts=employment_charts(text)
    t=text
    ur=next((c for c in charts if c["title"].startswith("실업률")),None)
    if ur and ur["points"][-1][1]<=ur["points"][0][1]:
        t=t.replace("고용·실업률의 여러 달 흐름이 함께 나빠졌습니다.",
                    "비농업 고용과 최근 3개월 평균이 약한 기준에 해당합니다. 실업률은 상승하지 않아 고용 신호가 엇갈립니다.")
    elif not ur:
        t=t.replace("고용·실업률의 여러 달 흐름이 함께 나빠졌습니다.",
                    "비농업 고용·최근 평균 또는 실업률의 기존 약화 기준에 해당합니다. 개별 지표 방향은 위 수치로 확인합니다.")
    return t,charts

def money_charts(old,h6,h8):
    # Prior monitoring snapshot and latest observation are different from the 3m/4wk change.
    out=[]
    for key,old_group,new_group,label,unit in (
        ("m2",old.get("h6") or {},h6,"M2 통화량","조달러"),
        ("ci_latest",old.get("h8") or {},h8,"기업대출","조달러"),
        ("bank_credit_latest",old.get("h8") or {},h8,"은행 전체 신용","조달러")):
        a,b=old_group.get(key),new_group.get(key)
        if isinstance(a,(int,float)) and isinstance(b,(int,float)):
            before=old_group.get("period") if key=="m2" else old_group.get("release")
            after=new_group.get("period") if key=="m2" else new_group.get("release")
            if before and after and before!=after:
                c=chart(label+" | 직전 조회와 현재",[(before,a/1000),(after,b/1000)],unit)
                if c:out.append(c)
    if not out:
        # These are different horizons, explicitly labeled, never joined into a time series.
        c=chart("은행 신용 변화율 비교 | 약 4주",[("기업대출",h8.get("ci_4wk_pct")),("은행 전체",h8.get("bank_credit_4wk_pct"))],"%","#177c6e","bar")
        if c:out.append(c)
    return out

def fx_text(text):
    # Existing independent FX lookup helper; retain original USD, no fixed-rate fallback.
    try:
        from fx_api import daily_krw
        q=daily_krw("USD")
        rate=q.rate
        def add(m):
            n=float(m[1].replace(",",""))
            return m[0]+f" (약 {n*rate:,.1f}조원)"
        t=re.sub(r"(\d[\d,]*\.\d+)조달러",add,text)
        t=re.sub(r"(\d[\d,]*\.\d+)달러(?!\s*\()",lambda m:m[0]+f" (약 {float(m[1].replace(',',''))*rate:,.0f}원)",t)
        return t+f"\n환산: 1달러={rate:,.2f}원 · {q.basis}"
    except Exception:
        return text+"\n원화 환산: 공식 환율 조회 미확인 — 임의 환율 사용 안 함"

def split_report(text):
    sections=[];name="핵심 수치";lines=[]
    for raw in text.splitlines():
        s=plain(raw).strip()
        if not s:continue
        if not s.startswith("•") and re.fullmatch(r"<b>[^<]+</b>",raw.strip()) and not s.startswith("[") and not s.startswith("판정:"):
            if lines:sections.append((name,lines));lines=[]
            name=s
        else:lines.append(s)
    if lines:sections.append((name,lines))
    return sections

def render(text,charts=(),source_note=None):
    Image,ImageDraw,ImageFont,(normal,bold)=dependencies()
    W=1200; bg="#edf3f8"; navy="#132e4a"; muted="#52667a"; blue="#087ca1"; teal="#177c6e"; red="#b3323c"
    im=Image.new("RGB",(W,8500),bg);d=ImageDraw.Draw(im)
    def font(n,strong=False):return ImageFont.truetype(bold if strong else normal,n)
    def t(x,y,s,n=29,color=navy,strong=False,anchor=None):
        d.text((x,y),s,font=font(n,strong),fill=color,anchor=anchor)
    def wrap(s,w,n,strong=False):
        f=font(n,strong);out=[];line=""
        # Character fallback for Korean or long unbroken URLs.
        for token in re.findall(r"\S+\s*",s):
            if line and d.textlength((line+token).rstrip(),font=f)>w:
                out.append(line.rstrip());line=""
            for ch in token:
                if line and d.textlength((line+ch).rstrip(),font=f)>w:
                    out.append(line.rstrip());line=""
                line+=ch
        if line.strip():out.append(line.rstrip())
        return out or [""]
    def rounded(y,height,fill="white"):
        d.rounded_rectangle((35,y,W-35,y+height),radius=22,fill=fill,outline="#d9e4ee",width=2)
    def compact(s,n=29,w=1060,strong=False):return wrap(s,w,n,strong)
    lines=[plain(x).strip() for x in text.splitlines() if plain(x).strip()]
    if not lines:raise NotSent("empty visual report")
    title=lines[0].strip("[]")
    title_lines=wrap(title,1100,43,True)
    y=20;h=95+len(title_lines)*54
    d.rectangle((0,0,W,h),fill=navy)
    t(40,y,"경제 · 정책 방향 감시",25,"#a8cee8",True);y+=39
    for q in title_lines:t(40,y,q,43,"white",True);y+=54
    t(40,y+4,"공식 발표·확인 수치 기반",23,"#d8e9f6");y=h+22
    secs=split_report("\n".join(text.splitlines()[1:]))
    # Put the actual policy verdict immediately below the header.
    verdicts=[s for _,rows in secs for s in rows if s.startswith("판정:")]
    if verdicts:
        vs=compact(verdicts[0],35,strong=True); hh=34+len(vs)*45
        rounded(y,hh,"#e2eff7")
        for j,q in enumerate(vs):t(60,y+15+j*45,q,35,navy,True)
        y+=hh+18
    # Cards preserve the original measurements and comparison horizons.
    top=[];rest=[]
    for name,rows in secs:
        (top if name in ("핵심 수치","한눈에 보기","핵심 판정","현재 숫자","왜 이렇게 봤나","핵심 숫자") else rest).append((name,rows))
    def draw_section(name,rows,y):
        rows=[r for r in rows if r not in verdicts]
        if not rows:return y
        key=name in ("핵심 수치","한눈에 보기","핵심 판정","현재 숫자","왜 이렇게 봤나","핵심 숫자")
        n=31 if key else 27; step=n+12
        wrapped=[wrap(r,1060,n,key) for r in rows]
        height=67+sum(len(a)*step+13 for a in wrapped)
        rounded(y,height)
        t(60,y+14,name,32,blue,True); yy=y+64
        for i,ws in enumerate(wrapped):
            for q in ws:
                t(62,yy,q,n,navy,key);yy+=step
            if key and i<len(wrapped)-1:d.line((60,yy+3,1140,yy+3),fill="#e5ebf1",width=1)
            yy+=13
        return y+height+18
    for name,rows in top:y=draw_section(name,rows,y)
    for c in charts:
        if c is None:continue
        points=c["points"];vals=[v for _,v in points]
        if len(points)<2:continue
        height=320;rounded(y,height)
        t(60,y+12,c["title"],30,navy,True)
        x0,x1,yt,yb=110,1110,y+85,y+250
        lo,hi=min(vals),max(vals)
        if c.get("style")=="bar":lo=min(lo,0);hi=max(hi,0)
        span=max(hi-lo,.001)
        if hi==lo:lo-=max(abs(lo)*.01,.01);hi+=max(abs(hi)*.01,.01)
        else:lo-=span*.16;hi+=span*.16
        def py(v):return yb-(v-lo)/(hi-lo)*(yb-yt)
        coords=[]
        for i,(label,v) in enumerate(points):
            x=x0+(x1-x0)*(i+.5)/len(points) if c.get("style")=="bar" else x0+(x1-x0)*i/(len(points)-1)
            coords.append((x,py(v)))
        for z in (lo,(lo+hi)/2,hi):
            yy=py(z);d.line((x0,yy,x1,yy),fill="#e0e8ef",width=2)
        if c.get("style")=="bar":
            zero=py(0)
            d.line((x0,zero,x1,zero),fill=muted,width=2)
            for (x,z),(_,v) in zip(coords,points):
                d.rounded_rectangle((x-58,min(z,zero),x+58,max(z,zero)+1),radius=4,fill=red if v<0 else c["color"])
        else:
            d.line(coords,fill=c["color"],width=6)
            for x,z in coords:d.ellipse((x-6,z-6,x+6,z+6),fill=c["color"])
        selected=set(range(len(points))) if len(points)<=3 else {0,len(points)//2,len(points)-1}
        for i in selected:
            x,z=coords[i];label,v=points[i];s=f"{v:,.3f}".rstrip("0").rstrip(".")+c["unit"]
            ax=max(140,min(1060,x))
            t(ax,max(y+59,z-35),s,24,navy,True,"ma")
            t(ax,yb+20,label[:22],21,muted,False,"ma")
        y+=height+18
    for name,rows in rest:y=draw_section(name,rows,y)
    if source_note:y=draw_section("자료 기준",[source_note],y)
    if y+10>8500:raise NotSent("report too tall; no truncated delivery")
    im=im.crop((0,0,W,y+10));out=io.BytesIO();im.save(out,"PNG",optimize=True);data=out.getvalue()
    if len(data)>9_500_000 or not data.startswith(b"\x89PNG\r\n\x1a\n"):raise NotSent("invalid photo")
    return data

def git(*args,input_text=None,env=None,timeout=12):
    p=subprocess.run(["git",*args],input=input_text,text=True,capture_output=True,env=env,timeout=timeout)
    if p.returncode:raise RuntimeError("visual journal git "+args[0]+" failed")
    return p.stdout

def state_path(kind):
    if kind not in TOPICS:raise ValueError("unknown visual scope")
    return "data/warsh_visual_delivery_"+kind+".json"

def remote(kind):
    path=state_path(kind);git("fetch","--quiet","origin","main")
    head=git("rev-parse","origin/main").strip()
    if not git("ls-tree",head,"--",path).strip():return head,{"version":1,"sent":{},"pending":{}}
    j=json.loads(git("show",head+":"+path))
    if j.get("version")!=1 or not all(isinstance(j.get(k),dict) for k in ("sent","pending")):
        raise RuntimeError("visual journal invalid")
    return head,j

def tx(kind,change):
    path=state_path(kind)
    for _ in range(3):
        head,s=remote(kind);changed,result=change(s)
        if not changed:return result
        raw=json.dumps(s,ensure_ascii=False,sort_keys=True,indent=2)+"\n"
        with tempfile.TemporaryDirectory() as p:
            env=dict(os.environ,GIT_INDEX_FILE=str(Path(p)/"index"))
            git("read-tree",head,env=env)
            blob=git("hash-object","-w","--stdin",input_text=raw,env=env).strip()
            git("update-index","--add","--cacheinfo","100644,"+blob+","+path,env=env)
            tree=git("write-tree",env=env).strip()
            co=git("-c","user.name=github-actions[bot]","-c","user.email=41898282+github-actions[bot]@users.noreply.github.com",
                   "commit-tree",tree,"-p",head,"-m","Update isolated Warsh visual delivery journal "+kind,env=env).strip()
            try:git("push","--quiet","origin",co+":refs/heads/main",timeout=15)
            except (RuntimeError,subprocess.TimeoutExpired):continue
        _,verified=remote(kind)
        if verified==s:return result
        raise RuntimeError("visual journal readback mismatch")
    raise RuntimeError("visual journal push not confirmed")

def tg(route,method,fields=None,png=None):
    if png is None:
        req=urllib.request.Request("https://api.telegram.org/bot"+route.TOKEN+"/"+method,
              data=urllib.parse.urlencode(fields or {}).encode(),method="POST")
    else:
        boundary="visual"+uuid.uuid4().hex
        chunks=[f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k,v in fields.items()]
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="warsh-report.png"\r\nContent-Type: image/png\r\n\r\n'.encode(),png,b"\r\n",f"--{boundary}--\r\n".encode()])
        req=urllib.request.Request("https://api.telegram.org/bot"+route.TOKEN+"/"+method,
              data=b"".join(chunks),method="POST",headers={"Content-Type":"multipart/form-data; boundary="+boundary})
    with urllib.request.urlopen(req,timeout=18) as r:return json.loads(r.read())

def recipient(route):
    if not route.TOKEN or not route.CHAT_ID or not route.EXPECTED_BOT:raise NotSent("existing route missing")
    try:
        m=tg(route,"getMe")
        if m.get("ok") is not True or str(m.get("result",{}).get("username","")).lower()!=route.EXPECTED_BOT.lower().lstrip("@"):
            raise ValueError("bot mismatch")
        r=tg(route,"getChat",{"chat_id":route.CHAT_ID});c=r.get("result") or {};cid=c.get("id")
        valid=(cid==int(route.CHAT_ID) if re.fullmatch(r"-?\d+",route.CHAT_ID) else
               route.CHAT_ID.startswith("@") and str(c.get("username","")).lower()==route.CHAT_ID[1:].lower())
        if r.get("ok") is not True or type(cid) is not int or not valid:raise ValueError("recipient mismatch")
        return cid
    except Exception:raise NotSent("visual recipient preflight failed") from None

def caption(text):
    lines=[plain(x).strip() for x in text.splitlines() if plain(x).strip()]
    head=html.escape(lines[0][:180]);sources=[]
    for u,label in re.findall(r'<a\s+href="([^"]+)">([^<]+)</a>',text):
        u=html.unescape(u);p=urllib.parse.urlsplit(u)
        if p.scheme!="https" or not p.hostname:continue
        link='<a href="'+html.escape(u,quote=True)+'">'+html.escape(plain(label)[:48])+'</a>'
        if link not in sources:sources.append(link)
    return head+"\n공식 수치·변화 방향: 이미지 참조"+("\n원문: "+" · ".join(sources[:12]) if sources else "")

def receipt(r,cid):
    x=r.get("result") or {};mid=x.get("message_id")
    if r.get("ok") is not True or type(mid) is not int or mid<=0 or x.get("chat",{}).get("id")!=cid or not x.get("photo"):
        raise RuntimeError("visual photo receipt unverified")
    return {"status":"confirmed","message_id":mid,"recipient_verified":True,"photo_verified":True,
            "recipient_id_hash":hashlib.sha256(str(cid).encode()).hexdigest()}

def post(route,text,png,cid):
    try:r=tg(route,"sendPhoto",{"chat_id":cid,"caption":caption(text),"parse_mode":"HTML"},png)
    except urllib.error.HTTPError as e:
        try:err=json.loads(e.read())
        except Exception:err={}
        if 400<=e.code<500 and err.get("ok") is False:raise NotSent("visual image explicitly rejected") from None
        raise RuntimeError("visual image delivery uncertain") from None
    except Exception:raise RuntimeError("visual image delivery uncertain") from None
    return receipt(r,cid)

def deliver(kind,key,text,token,chat,expected,charts=(),source_note=None):
    # The same event may return its previously confirmed receipt without a second send.
    try: _,j=remote(kind)
    except Exception:raise NotSent("visual journal lookup failed before send") from None
    if key in j["sent"]:
        r=j["sent"][key]
        if r.get("recipient_verified") is not True or r.get("photo_verified") is not True or type(r.get("message_id")) is not int or r["message_id"]<=0:
            raise RuntimeError("existing visual receipt unverified")
        return r
    if key in j["pending"]:raise RuntimeError("visual delivery unresolved; automatic resend held")
    route=SimpleNamespace(TOKEN=token,CHAT_ID=chat,EXPECTED_BOT=expected)
    try:
        png=render(text,charts,source_note);cid=recipient(route)
    except Exception as exc:raise NotSent("visual render or preflight failed: "+type(exc).__name__) from None
    owner=uuid.uuid4().hex
    def lock(s):
        if key in s["sent"]:return False,s["sent"][key]
        p=s["pending"].get(key)
        if p:
            if p.get("owner")==owner and p.get("status")=="inflight":return False,True
            raise RuntimeError("visual duplicate in-flight")
        s["pending"][key]={"owner":owner,"status":"inflight","at":datetime.now(timezone.utc).isoformat()}
        return True,True
    result=tx(kind,lock)
    if isinstance(result,dict):return result
    def finish(s,status,rec=None):
        p=s["pending"].get(key)
        if not p:
            saved=s["sent"].get(key) or {}
            if status=="confirmed" and saved.get("owner")==owner and saved.get("message_id")==rec["message_id"]:return False,None
            if status=="not_sent" and key not in s["sent"]:return False,None
            raise RuntimeError("visual journal ownership mismatch")
        if p.get("owner")!=owner:raise RuntimeError("visual journal owner mismatch")
        if status=="confirmed":
            s["sent"][key]={**p,**rec,"status":status,"confirmed_at":datetime.now(timezone.utc).isoformat()}
            s["pending"].pop(key)
        elif status=="not_sent":s["pending"].pop(key)
        else:p["status"]="delivery_uncertain"
        return True,None
    try:r=post(route,text,png,cid)
    except NotSent:
        tx(kind,lambda s:finish(s,"not_sent"));raise
    except Exception:
        tx(kind,lambda s:finish(s,"delivery_uncertain"));raise
    tx(kind,lambda s:finish(s,"confirmed",r))
    print(json.dumps({"warsh_visual_delivery":kind,"status":"confirmed","message_id":r["message_id"],
                      "recipient_verified":True,"photo_verified":True,"state_saved":True,"png_bytes":len(png)}),flush=True)
    return r

def self_test():
    import copy
    from unittest.mock import patch
    from contextlib import redirect_stdout
    mod=sys.modules[__name__]
    t="BLS 고용\n<b>왜 이렇게 봤나</b>\n• <b>실업률 3개월</b> | 9월 4.2% → 10월 4.1% → 11월 4.0%\n• 비농업 고용 | 당월 -6천명 · 최근 3개월 평균 +47천명\n고용·실업률의 여러 달 흐름이 함께 나빠졌습니다."
    clean,ch=corrected_employment(t)
    assert len(ch)==2 and ch[0]["points"][-1][1]==4.0 and ch[1]["points"][-1][1]==-6
    assert "신호가 엇갈립니다" in clean
    s={"version":1,"sent":{},"pending":{}}
    def tx_mock(k,change):return change(s)[1]
    r=receipt({"ok":True,"result":{"chat":{"id":5},"message_id":17,"photo":[{}]}},5)
    def accepted(*a):
        assert "event" in s["pending"] and not s["sent"]
        return r
    with redirect_stdout(io.StringIO()),patch.object(mod,"remote",side_effect=lambda k:("head",copy.deepcopy(s))),patch.object(mod,"tx",side_effect=tx_mock),patch.object(mod,"render",return_value=b"png"),patch.object(mod,"recipient",return_value=5),patch.object(mod,"post",side_effect=accepted) as send:
        assert deliver("employment","event",t,"t","5","b")["photo_verified"]
        assert deliver("employment","event",t,"t","5","b")["message_id"]==17 and send.call_count==1
        send.side_effect=TimeoutError()
        try:deliver("employment","uncertain",t,"t","5","b")
        except TimeoutError:pass
        else:raise AssertionError("uncertain accepted")
        assert s["pending"]["uncertain"]["status"]=="delivery_uncertain"
        try:deliver("employment","uncertain",t,"t","5","b")
        except RuntimeError:pass
        else:raise AssertionError("uncertain resent")
        assert send.call_count==2
        send.side_effect=NotSent("explicit reject")
        try:deliver("employment","rejected",t,"t","5","b")
        except NotSent:pass
        else:raise AssertionError("rejection accepted")
        assert "rejected" not in s["pending"] and "rejected" not in s["sent"]
    try:receipt({"ok":True,"result":{"chat":{"id":9},"message_id":1,"photo":[{}]}},5)
    except RuntimeError:pass
    else:raise AssertionError("wrong recipient accepted")
    print('{"warsh_visual_regression":"passed","checks":"trend-data,direction,receipt,duplicate,uncertain,rejection"}',flush=True)
    # No network send. Actual PNG construction check on code-triggered runs.
    if os.getenv("GITHUB_EVENT_NAME")=="push":
        image=render(t,ch,"회귀검사 전용 수치 · 발송하지 않음")
        assert image.startswith(b"\x89PNG\r\n\x1a\n")
        print(json.dumps({"warsh_visual_png_regression":"passed","bytes":len(image),"sent":False}),flush=True)
