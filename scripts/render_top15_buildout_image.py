#!/usr/bin/env python3
"""Render the fixed US 15-site Epoch report from structured snapshots, not text screenshots."""
from __future__ import annotations
import math
import os
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

W=1600
M=64
BG='#F4F7FB'; WHITE='#FFFFFF'; INK='#102843'; MUTED='#53677C'; LINE='#DDE5EE'
BLUE='#2866C7'; PALE='#DBE5F2'; TEAL='#087F76'; GREEN='#087956'; RED='#B13D46'; AMBER='#9A661A'
SOURCE='https://epoch.ai/data/ai-data-centers'

@lru_cache(maxsize=32)
def font(size,bold=False):
    name='Bold' if bold else 'Regular'
    path=os.getenv('EPOCH_IMAGE_BOLD_FONT' if bold else 'EPOCH_IMAGE_FONT') or f'/usr/share/fonts/opentype/noto/NotoSansCJK-{name}.ttc'
    return ImageFont.truetype(path,size,index=1)

def text(d,xy,s,size=28,color=INK,bold=False,anchor=None):
    d.text(xy,str(s),font=font(size,bold),fill=color,anchor=anchor)

def width(d,s,size=28,bold=False):
    return d.textlength(str(s),font=font(size,bold))

def fitted(d,xy,s,maxw,size=28,color=INK,bold=False,anchor=None):
    while size>18 and width(d,s,size,bold)>maxw:size-=1
    if width(d,s,size,bold)>maxw:raise ValueError('label too wide')
    text(d,xy,s,size,color,bold,anchor)

def wrap(d,s,maxw,size=26,bold=False):
    out=[]
    for paragraph in str(s).splitlines() or ['']:
        line=''
        for ch in paragraph:
            if line and width(d,line+ch,size,bold)>maxw:
                cut=line.rfind(' ')
                if cut>len(line)*.6:
                    out.append(line[:cut]);line=line[cut+1:]+ch
                else:out.append(line);line=ch
            else:line+=ch
        out.append(line)
    return out

def block(d,x,y,s,maxw,size=26,color=INK,bold=False,leading=None):
    step=leading or size+11
    for line in wrap(d,s,maxw,size,bold):
        text(d,(x,y),line,size,color,bold);y+=step
    return y

def card(d,box,fill=WHITE):d.rounded_rectangle(box,radius=22,fill=fill,outline=LINE,width=2)

def sheet(title,subtitle,height=2000):
    im=Image.new('RGB',(W,height),BG);d=ImageDraw.Draw(im)
    d.rectangle((0,0,W,12),fill=BLUE)
    text(d,(M,38),'EPOCH AI  /  미국 고정 15개 프로젝트',25,BLUE,True)
    fitted(d,(M,78),title,W-2*M,54,INK,True)
    fitted(d,(M,151),subtitle,W-2*M,26,MUTED)
    return im,d

def fmt(n):return f'{n:,.0f}' if float(n).is_integer() else f'{n:,.1f}'
def signed(n):return ('+' if n>0 else '')+fmt(n)
def col(n):return GREEN if n>0 else RED if n<0 else MUTED

def validated(projects,previous):
    if len(projects)!=15 or len({p['name'] for p in projects})!=15:raise ValueError('expected 15 unique projects')
    prev={p['name']:p for p in previous}
    if previous and (len(prev)!=15 or set(prev)!={p['name'] for p in projects}):raise ValueError('comparison coverage mismatch')
    rows=[]
    for p in projects:
        c=float(p['current_mw']);v=float(p['planned_mw'])
        if not all(math.isfinite(x) and x>=0 for x in (c,v)) or v<=0:raise ValueError('invalid IT MW')
        old=prev.get(p['name']);dc=dp=None
        if old:
            oc=float(old['current_mw']);op=float(old['planned_mw'])
            if not all(math.isfinite(x) and x>=0 for x in (oc,op)):raise ValueError('invalid prior MW')
            dc=c-oc;dp=v-op
        rows.append((p,c,v,c/v*100,dc,dp))
    return rows

def bar(d,x,y,w,h,c,p,scale):
    d.rounded_rectangle((x,y,x+w,y+h),radius=h//2,fill='#EDF2F8')
    pw=round(w*p/scale);cw=round(w*c/scale)
    if pw>0:d.rounded_rectangle((x,y,x+pw,y+h),radius=min(h//2,pw//2),fill=PALE)
    if cw>0:d.rounded_rectangle((x,y,x+cw,y+h),radius=min(h//2,cw//2),fill=BLUE)
    if c>p:d.line((x+pw,y-3,x+pw,y+h+3),fill=RED,width=3)

def completion(p):
    c=str(p.get('completion','미확인'))
    return '추정치 도달' if '계획치 도달' in c else c

def affiliation(p,field):
    raw=str(p.get(field) or '미기재');e=p.get('affiliation_evidence',{}).get(field,{})
    labels={'likely':'가능성 높음','speculative':'추정','untagged':'등급 미기재'}
    return ' · '.join(n+(f' ({labels[e[n]]})' if e.get(n) in labels else '') for n in raw.split('·'))

def save(im,path):
    im.save(path,format='PNG',optimize=True)
    if im.width+im.height>10000 or im.height>20*im.width or im.width>20*im.height or not 0<path.stat().st_size<=9_500_000:raise ValueError('PNG outside Telegram limits')
    return path

def render(projects,previous,dates,changes,output_dir):
    rows=validated(projects,previous);output_dir=Path(output_dir);output_dir.mkdir(parents=True,exist_ok=True)
    old_ok=bool(previous);c=sum(r[1] for r in rows);p=sum(r[2] for r in rows);rem=p-c
    dc=sum(r[4] for r in rows) if old_ok else None;dp=sum(r[5] for r in rows) if old_ok else None
    subtitle=f"기본정보 {dates.get('metadata') or '미확인'}  |  전력·공정 시계열 {dates.get('timeline') or '미확인'}"
    paths=[]
    # 1. Capacity dashboard: all projects use an identical MW scale.
    im,d=sheet('미국 주요 AI 데이터센터 건설 현황',subtitle,2010)
    cards=[('현재 추정 IT전력',f'{c/1000:.3f} GW',f'직전 대비 {signed(dc)} MW' if old_ok else '직전 비교값 없음',BLUE),('최종 계획 IT전력',f'{p/1000:.3f} GW',f'직전 대비 {signed(dp)} MW' if old_ok else '직전 비교값 없음',INK),('계획 대비 추정 비율',f'{c/p*100:.1f}%',f'계획−추정 {rem/1000:.3f} GW',TEAL)]
    cw=(W-2*M-32)//3
    for i,(label,value,sub,accent) in enumerate(cards):
        x=M+i*(cw+16);card(d,(x,210,x+cw,392));text(d,(x+24,232),label,25,MUTED,True);fitted(d,(x+24,278),value,cw-48,56,accent,True);fitted(d,(x+24,353),sub,cw-48,25,col(dc) if i==0 and old_ok else MUTED)
    x=M+24;bw=W-2*M-48;bar(d,x,424,bw,22,c,p,max(p,c));text(d,(x,455),f'현재 {fmt(c)} MW',24,BLUE,True);text(d,(x+bw,455),f'계획 {fmt(p)} MW  /  '+(f'잔여 {fmt(rem)} MW' if rem>=0 else f'계획 초과 {fmt(-rem)} MW'),24,MUTED,anchor='ra')
    card(d,(M,512,W-M,1840))
    text(d,(M+24,538),'15개 프로젝트 | 계획 대비 현재 추정 용량',33,INK,True)
    d.rounded_rectangle((M+26,599,M+48,621),radius=5,fill=BLUE);text(d,(M+59,594),'현재 추정',24,MUTED)
    d.rounded_rectangle((M+238,599,M+260,621),radius=5,fill=PALE);text(d,(M+271,594),'계획 잔여',24,MUTED)
    text(d,(M+510,594),'동일 축 · MW',24,MUTED)
    text(d,(1070,594),'현재 / 계획',23,MUTED,anchor='ra');text(d,(1190,594),'비율',23,MUTED,anchor='ra');text(d,(1330,594),'현재 증감',23,MUTED,anchor='ra');text(d,(1510,594),'완료 예상',23,MUTED,anchor='ra')
    scale=math.ceil(max(max(r[1],r[2]) for r in rows)/500)*500
    bx=460;bw=390
    tick=max(500,math.ceil(scale/2500)*500)
    for t in range(0,int(scale)+1,tick):
        xx=bx+round(bw*t/scale);d.line((xx,660,xx,1805),fill='#E4EBF3',width=1);text(d,(xx,634),fmt(t),19,MUTED,anchor='ma')
    for i,(q,cur,plan,pct,dcur,dplan) in enumerate(rows):
        y=670+i*75
        if (dcur is not None and dcur!=0) or (dplan is not None and dplan!=0):d.rounded_rectangle((M+10,y-6,W-M-10,y+61),radius=9,fill='#FBECEE' if (dcur or 0)<0 or (dplan or 0)<0 else '#EAF5EF')
        fitted(d,(M+24,y+12),q.get('display',q['name']),368,27,INK,True)
        bar(d,bx,y+17,bw,24,cur,plan,scale)
        text(d,(1070,y+11),f'{fmt(cur)} / {fmt(plan)}',26,INK,True,anchor='ra');text(d,(1190,y+11),f'{pct:.1f}%',25,BLUE if cur else MUTED,anchor='ra')
        text(d,(1330,y+11),signed(dcur) if dcur is not None else '—',26,col(dcur) if dcur is not None else MUTED,True,anchor='ra')
        fitted(d,(1510,y+11),completion(q),162,25,MUTED,False,'ra')
        if i<14:d.line((M+20,y+63,W-M-20,y+63),fill='#E8EEF5',width=1)
    text(d,(M,1872),'※ 현재 추정 IT전력은 실제 전원 인가·전기사용량·상업가동률이 아닙니다.',26,AMBER,True)
    text(d,(M,1923),'출처: Epoch AI  |  고정 15개, 직전 의미변화 보고 대비  |  1',23,MUTED)
    paths.append(save(im,output_dir/'01_capacity.png'))
    # 2. True signed change and remaining capacity grouped by completion year.
    groups=defaultdict(lambda:[0.,0.,0])
    for q,cur,plan,pct,_,_ in rows:
        match=re.match(r'^(20\d\d)',str(q.get('completion','')))
        key='추정치 도달' if '계획치 도달' in str(q.get('completion','')) else match.group(1) if match else '시점 미확인'
        groups[key][0]+=cur;groups[key][1]+=plan;groups[key][2]+=1
    keys=sorted(groups,key=lambda k:('0' if k=='추정치 도달' else '1'+k if k.isdigit() else '2'+k))
    change_lines=[str(x) for x in changes] or ['비교 가능한 신규 변화 없음 / 최초 기준선']
    nonzero=[r for r in rows if r[4] not in (None,0) or r[5] not in (None,0)]
    # Bound each chart page and paginate long change lists separately.
    delta_h=235+max(1,len(nonzero))*76;year_h=160+len(keys)*80
    height=235+delta_h+year_h+124
    im,d=sheet('전력 변화와 완료 예상 일정',subtitle,height)
    y=210;card(d,(M,y,W-M,y+delta_h));text(d,(M+25,y+20),'직전 의미변화 보고 대비 용량 증감',34,INK,True)
    fitted(d,(M+25,y+78),(f'현재 추정 {fmt(c-dc)} → {fmt(c)} MW ({signed(dc)} MW'+(f', {dc/(c-dc)*100:+.1f}%)' if c-dc>0 else ', 증감률 미산출)')) if old_ok else f'현재 추정 {fmt(c)} MW · 최초 비교 기준 없음',W-2*M-55,31,GREEN if old_ok and dc>0 else INK,True)
    fitted(d,(M+25,y+125),f'최종 계획 {fmt(p-dp)} → {fmt(p)} MW ({signed(dp)} MW)' if old_ok else f'최종 계획 {fmt(p)} MW',W-2*M-55,28,MUTED)
    y0=y+194;mid=875;half=300;maxd=max([abs(r[j]) for r in nonzero for j in (4,5) if r[j] is not None]+[1]);d.line((mid,y0-5,mid,y+delta_h-14),fill=LINE,width=2)
    if not nonzero:text(d,(M+26,y0+4),'변경된 MW 없음 / 용량 외 정보 변화는 아래 상세 기록 참조' if old_ok else '최초 기준선 / 이전 동일 프로젝트 수치 없음',26,MUTED)
    for i,(q,_,_,_,a,b) in enumerate(nonzero):
        yy=y0+76*i;fitted(d,(M+25,yy),q.get('display',q['name']),485,28,INK,True)
        for v,dy,label,color in [(a,0,'현재',BLUE),(b,31,'계획',TEAL)]:
            if v is None:continue
            xx=mid+round(half*v/maxd);d.rectangle((min(mid,xx),yy+5+dy,max(mid,xx),yy+24+dy),fill=color if v>=0 else RED)
            text(d,(1510,yy+dy),f'{label} {signed(v)} MW',23,col(v),True,anchor='ra')
    y+=delta_h+22;card(d,(M,y,W-M,y+year_h));text(d,(M+25,y+20),'완료 예상 연도별 계획·현재 추정 용량',34,INK,True)
    text(d,(M+25,y+78),'연도별 실제 전력 인가 전망이 아니라 해당 완료 예상 그룹의 현재 스냅샷입니다.',25,MUTED)
    scale=max(max(v[0],v[1]) for v in groups.values()) or 1
    for i,k in enumerate(keys):
        cur,plan,n=groups[k];yy=y+129+i*80
        text(d,(M+25,yy+6),f'{k} · {n}개',28,INK,True)
        bar(d,400,yy+12,650,27,cur,plan,scale)
        text(d,(1510,yy+5),f'현재 {fmt(cur)} / 계획 {fmt(plan)} MW',25,INK,anchor='ra')
        text(d,(1510,yy+39),f'잔여 {fmt(plan-cur)} MW' if plan>=cur else f'계획 초과 {fmt(cur-plan)} MW',22,MUTED,anchor='ra')
    text(d,(M,height-60),'출처: Epoch AI  |  비교: 직전 의미변화 보고  |  2',23,MUTED)
    paths.append(save(im,output_dir/'02_changes_schedule.png'))
    # 3+. Preserve all change lines and all owner/user/investor, stage and power-source facts.
    entries=[]
    for line in change_lines:entries.append(('change',line))
    for r in rows:entries.append(('project',r))
    page=3;im,d=sheet('변경 내역 · 프로젝트별 상세',subtitle,2800);y=205;count=0
    def finish():
        nonlocal page,im,d,y,count
        height=max(800,y+92);text(d,(M,height-58),f'출처: Epoch AI  |  부지 전원과 기업 장기전원을 구분  |  {page}',23,MUTED)
        paths.append(save(im.crop((0,0,W,height)),output_dir/f'{page:02d}_details.png'));page+=1;im,d=sheet('프로젝트별 상세',subtitle,2800);y=205;count=0
    for kind,value in entries:
        if kind=='change':
            lines=wrap(d,value,W-2*M-62,26);need=40+len(lines)*37
            if y+need>2630:finish()
            card(d,(M,y,W-M,y+need), '#EAF5EF');block(d,M+30,y+12,value,W-2*M-62,26,INK,False,37);y+=need+12
            continue
        q,cur,plan,pct,a,b=value
        fields=[f"장비 소유주: {affiliation(q,'owner')}  |  이용: {affiliation(q,'users')}  |  투자: {affiliation(q,'investors')}",f"공정: {q.get('stage','미확인')}  |  {q.get('mw_quality','공식 전원 인가 별도 검증')}" ,f"부지 전력원 [{q.get('energy_quality','미확인')}] {q.get('energy_site','미확인')}",f"장기 전원 / 기업 전략: {q.get('energy_future','미확인')}"]
        for issue in q.get('company_issues',[])[:2]:fields.append(f"위험: [{issue.get('relationship','기업 연관')}] {issue.get('label','규제·운영')} · {issue.get('summary','')}")
        n=sum(len(wrap(d,f,W-2*M-60,25)) for f in fields);need=134+n*34
        if y+need>2630 or count>=5:finish()
        if need>2400:raise ValueError('project details exceed page size')
        card(d,(M,y,W-M,y+need));fitted(d,(M+26,y+15),q.get('display',q['name'])+(' · 위험' if q.get('risk') else ''),W-2*M-52,33,INK,True)
        bar(d,M+26,y+67,500,23,cur,plan,max(cur,plan));fitted(d,(W-M-26,y+60),f'{fmt(cur)} / {fmt(plan)} MW · {pct:.1f}% · {completion(q)}',875,25,BLUE,True,'ra')
        yy=y+107
        for i,f in enumerate(fields):yy=block(d,M+26,yy,f,W-2*M-60,25,INK if i<2 else MUTED,False,34)
        y+=need+14;count+=1
    finish()
    if len(paths)>10:raise ValueError('album exceeds 10-page limit')
    return paths
