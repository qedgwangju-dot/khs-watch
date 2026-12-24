"""Actual-data chart renderer for the BOK policy-condition watcher only."""
from pathlib import Path
import hashlib
import math
import re
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont
from bs4 import BeautifulSoup
from html import escape
from urllib.parse import urlparse

def render_png(current, previous, report, path):
    W=1440; M=48; G=24; CW=(W-2*M-G)//2
    navy="#183247"; ink="#20374a"; gray="#627687"; bg="#eef2f5"; red="#bb493f"; green="#16816e"; blue="#427ba7"; white="#ffffff"; border="#dce5ec"
    regular="/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    bold="/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
    @lru_cache(maxsize=20)
    def font(n,strong=False):return ImageFont.truetype(bold if strong else regular,n,index=1)
    im=Image.new("RGB",(W,8500),bg); dr=ImageDraw.Draw(im)
    def txt(x,y,s,n=28,col=ink,strong=False):dr.text((x,y),str(s),font=font(n,strong),fill=col,anchor="lt")
    def width(s,n,strong=False):return dr.textlength(str(s),font=font(n,strong))
    def right(x,y,s,n=28,col=ink,strong=False):txt(x-width(s,n,strong),y,s,n,col,strong)
    def wrap(s,w,n):
        lines=[];cur=""
        for ch in str(s):
            if cur and width(cur+ch,n)>w:
                lines.append(cur.rstrip());cur=ch.lstrip()
            else:cur+=ch
        if cur:lines.append(cur)
        return lines or [""]
    def card(x,y,w,h):dr.rounded_rectangle((x,y,x+w,y+h),20,fill=white,outline=border,width=2)
    def num(x):return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)
    def valid(x):return x if isinstance(x,dict) and not x.get("stale") else {}
    s=current.get("rate_signal_upgrade") or {}; old=previous.get("rate_signal_upgrade") or {}
    c=s.get("components") or {}; oc=old.get("components") or {}
    inf=valid(c.get("inflation")); hh=valid(c.get("household")); oil=valid(c.get("oil")); hs=valid(c.get("housing")); oo=valid(oc.get("oil"))
    score=s.get("risk_score"); before=old.get("risk_score")
    dr.rectangle((0,0,W,260),fill=navy)
    txt(M,28,"한국은행 추가인상 조건",46,white,True)
    txt(M,92,str(s.get("updated_at_kst") or current.get("updated_at_kst") or "")[:19].replace("T"," ")+" KST",25,"#d0e0eb")
    txt(M,145,s.get("grade_label") or "판정 보류",50,"#ffce94",True)
    if num(score):right(W-M,145,(f"{before} → " if num(before) else "")+f"{score}점",58,white,True)
    txt(M,220,"위험점수는 정책 조건 합산값이며 인상 확률이 아님",24,"#d0e0eb")
    y=282;card(M,y,W-2*M,108)
    rate=s.get("current_policy_rate",(current.get("statement") or {}).get("rate_to"))
    txt(M+24,y+18,"기준금리",28,gray);txt(M+175,y+14,f"{rate:.2f}%" if num(rate) else "미확인",40,ink,True)
    txt(M+455,y+18,"다음 결정회의",28,gray);txt(M+685,y+13,s.get("next_mpc_date") or "미확인",38,ink,True)
    txt(M+685,y+65,"공식 일정 확인" if s.get("next_mpc_verified") else "공식 예정표 · 변경 미확인",21,gray)
    y+=132
    def paired(x,y,title,period,rows,unit):
        card(x,y,CW,368);txt(x+24,y+18,title,34,ink,True);txt(x+24,y+62,period,23,gray)
        vals=[a for _,p,q in rows for a in (p,q) if num(a)]
        lo=min([0]+vals);hi=max([0]+vals);scale=max(hi-lo,1e-6)*1.12
        L=x+24;R=x+CW-24;zero=L+(R-L)*(-lo)/scale
        for k,(label,p,q) in enumerate(rows):
            yy=y+108+k*116;txt(L,yy,label,26,gray,True)
            if not num(q):right(R,yy,"미확인",28,gray,True);continue
            f=lambda z:f"{z:+.1f}" if unit=="조원" else f"{z:.1f}"
            right(R,yy,(f(p)+" → " if num(p) else "직전 미확인 / ")+f(q)+unit,28,ink,True)
            delta=round(q-p,1) if num(p) else None
            col=red if delta is not None and delta>0 else green if delta is not None and delta<0 else gray
            for i,val in enumerate((p,q)):
                if not num(val):continue
                end=zero+(R-L)*val/scale
                dr.rounded_rectangle((min(zero,end),yy+36+19*i,max(zero,end)+1,yy+50+19*i),4,fill="#b7c6d1" if i==0 else col)
            dr.line((zero,yy+34,zero,yy+72),fill=gray,width=2)
            if delta is not None:right(R,yy+78,("↑ " if delta>0 else "↓ " if delta<0 else "→ ")+f"{delta:+.1f}"+("조원" if unit=="조원" else "%p"),23,col,True)
    paired(M,y,"물가 상승률",str(inf.get("period") or "미확인")+" · 전년 동월 대비",
           [("전체",inf.get("prev_headline_yoy"),inf.get("headline_yoy")),("근원",inf.get("prev_core_yoy"),inf.get("core_yoy"))],"%")
    paired(M+CW+G,y,"전 금융권 가계대출",str(hh.get("period") or "미확인")+" · 월간 순증감",
           [("전체",hh.get("prev_total_trn"),hh.get("total_trn")),("주택담보",hh.get("mortgage_prev_trn"),hh.get("mortgage_trn"))],"조원")
    y+=392
    card(M,y,CW,370);card(M+CW+G,y,CW,370)
    txt(M+24,y+18,"브렌트 선물 · 확정 일봉",32,ink,True)
    ch=oil.get("change_5d_pct")
    if num(oil.get("brent_usd")):
        txt(M+24,y+65,f"{oil['brent_usd']:.2f}달러/배럴",40,ink,True)
        if num(ch):txt(M+24,y+120,f"5거래일 {ch:+.1f}%",29,red if ch>=5 else green if ch<=-5 else gray,True)
        if num(oo.get("brent_usd")) and oo.get("date")!=oil.get("date"):
            txt(M+24,y+161,f"{oo['brent_usd']:.2f} → {oil['brent_usd']:.2f} ({oil['brent_usd']-oo['brent_usd']:+.2f})",24,gray)
        series=oil.get("series") or []
        if len(series)<2 and num(oo.get("brent_usd")) and oo.get("date","")<oil.get("date","") and oo.get("date"):
            series=[{"date":oo["date"],"close":oo["brent_usd"]},{"date":oil["date"],"close":oil["brent_usd"]}]
        series=[r for r in series if r.get("date") and num(r.get("close"))][-8:]
        if len(series)>=2:
            L=M+32;R=M+CW-32;top=y+218;bottom=y+305
            vals=[r["close"] for r in series];lo=min(vals);span=max(max(vals)-lo,1)
            pts=[(L+(R-L)*i/(len(vals)-1),bottom-(bottom-top)*(v-lo)/span) for i,v in enumerate(vals)]
            dr.line(pts,fill=blue,width=5,joint="curve")
            for px,py in pts:dr.ellipse((px-5,py-5,px+5,py+5),fill=blue)
            txt(L,y+321,series[0]["date"][5:],22,gray);right(R,y+321,series[-1]["date"][5:],22,gray)
        else:txt(M+24,y+247,"연속 종가 미확인 · 추세선 생략",25,gray)
    else:txt(M+24,y+90,"확정 일봉 미확인 · 점수 제외",27,gray)
    x=M+CW+G;txt(x+24,y+18,"위험점수 구성",34,ink,True);txt(x+24,y+63,"인상 압력 기여도 · 점",24,gray)
    parts=s.get("score_parts") or {}; health=s.get("source_health") or {}
    cx=x+CW-220
    for i,(label,key) in enumerate([("물가","inflation"),("가계대출","household"),("주택가격","housing"),("유가","oil"),("공식 정책","policy")]):
        yy=y+108+i*47;val=parts.get(label);txt(x+24,yy,label,27,gray)
        if health.get(key) in ("failed","partial") or not num(val):
            txt(cx-66,yy,"미확인",24,gray);continue
        length=min(abs(val)*65,185);col=red if val>0 else green if val<0 else gray
        dr.line((cx,yy+2,cx,yy+32),fill=border,width=2)
        if val:dr.rounded_rectangle((min(cx,cx+length*(1 if val>0 else -1)),yy+8,max(cx,cx+length*(1 if val>0 else -1)),yy+29),4,fill=col)
        right(x+CW-25,yy,f"{val:+g}",27,col,True)
    y+=394
    card(M,y,W-2*M,124)
    if num(hs.get("seoul_wow")):
        txt(M+24,y+18,"주택가격 · "+str(hs.get("period") or ""),31,ink,True)
        values=[f"{label} {hs[key]:+.2f}%" for label,key in [("서울","seoul_wow"),("강북","gangbuk_wow"),("강남","gangnam_wow"),("경기","gyeonggi_wow")] if num(hs.get(key))]
        txt(M+24,y+68," / ".join(values)+(" · 일부 미확인" if hs.get("partial") else ""),26,gray)
    else:
        txt(M+24,y+20,"주택가격: 공식 자동추출 미확인",32,gray,True);txt(M+24,y+69,"점수 제외 · 안정 또는 0% 상승으로 해석하지 않음",25,gray)
    y+=148
    plain=BeautifulSoup(report,"html.parser").get_text()
    plain=re.sub(r"[\U0001F300-\U0001FAFF\uFE0F\u26AA\u25AB]","",plain)
    details=[];section=""
    for a in (z.strip() for z in plain.splitlines() if z.strip()):
        if "① 핵심 지표" in a:section="metrics";continue
        if any(k in a for k in ("이번에 달라진 점","② 한은 발언","③ 최종 판정","원문·근거")):section="other"
        if section=="metrics" and not any(k in a for k in ("기타대출","주택 확산","개편","신기준","구기준")):continue
        if not section and any(k in a for k in ("추가인상 조건 업데이트","현재 판정:","위험점수","기준금리 ","다음 금리 결정회의","점수 구성:","추가 인상 압력 높음(결정 미확정)")):continue
        details.append(a)
    if inf.get("basis_note") and inf["basis_note"] not in " ".join(details):details.insert(0,inf["basis_note"])
    if num(ch):details.append("유가 해석: 상승률이 둔화해도 양수이면 수입물가 부담이 남을 수 있음. 환율·가격 전가 시차 확인.")
    if num(hh.get("mortgage_trn")):details.append("대출 해석: 주담대 확대는 금융안정 부담. 기존 승인·집단대출 실행과 신규 거래 수요를 구별.")
    details+=["경제·증시·산업: 추가 긴축 시 차입비용·할인율 상승 부담(부동산·건설·성장주). 은행은 예대마진과 연체 위험을 함께 확인. 실제 주가 방향은 미확정.",
              "다음 확인: 동일 기준 근원물가, 주담대·주택가격, 브렌트 확정 종가, 한국은행 공식 발언 및 결정."]
    rows=[row for a in details for row in wrap(a,W-2*M-48,28)]
    h=92+len(rows)*41+18
    if y+h+65>8500:raise RuntimeError("PNG layout budget exceeded; pending retained")
    card(M,y,W-2*M,h);txt(M+24,y+20,"변화 원인 · 해석 · 다음 확인 조건",34,ink,True)
    pos=y+78
    for row in rows:txt(M+24,pos,row,28,ink);pos+=41
    y+=h+24;txt(M,y,"자료: 국가데이터처 · 금융위원회 · 한국은행 · 한국부동산원 · Yahoo Finance",23,gray)
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    im.crop((0,0,W,y+50)).save(path,format="PNG",optimize=True)
    with Image.open(path) as check:check.verify()
    with Image.open(path) as check:
        w,h=check.size
        if check.format!="PNG" or w!=W or w+h>10000 or h/w>20:raise RuntimeError("invalid Telegram photo dimensions")
    if path.stat().st_size>9500000:raise RuntimeError("PNG exceeds Telegram photo size")
    print(f"bok_png_validated=true width={w} height={h} bytes={path.stat().st_size} sha256={hashlib.sha256(path.read_bytes()).hexdigest()}",flush=True)
    return path

def photo_caption(current,report):
    s=current.get("rate_signal_upgrade") or {}; title="한국은행 추가인상 조건 | "+str(s.get("grade_label") or "공식 정책 변화")
    if isinstance(s.get("risk_score"),int):title+=f" · {s['risk_score']}점"
    caption="<b>"+escape(title)+"</b>\n실제 지표 기반 PNG · 점수는 확률이 아님";seen=set()
    for a in BeautifulSoup(report,"html.parser").find_all("a",href=True):
        u=a["href"]
        if u in seen or urlparse(u).scheme not in ("https","http"):continue
        seen.add(u);caption+='\n<a href="'+escape(u,quote=True)+'">'+escape(a.get_text(" ",strip=True)[:70])+"</a>"
    if len(BeautifulSoup(caption,"html.parser").get_text())>950:raise RuntimeError("caption exceeds safe limit")
    return caption
