"""RMP-only compact dashboard; observed balances and future plans stay separate."""
import math
from datetime import date


def metrics(c):
    w=c.get('weekly');f=c.get('funding');r=c.get('rde');p=c.get('rmp');period=c.get('period')
    if not isinstance(p,(int,float)) or isinstance(p,bool) or not math.isfinite(p) or p<0:raise ValueError('RMP plan missing')
    start=date.fromisoformat(period)
    out={'plan':p,'period':period,'weekly':None,'funding':None,'rde':None}
    if w:
        a,b=date.fromisoformat(w['previous']),date.fromisoformat(w['date'])
        vals=w['res']+w['tga']
        if (b-a).days!=7 or len(vals)!=4 or any(not math.isfinite(x) or x<=0 for x in vals):raise ValueError('RMP weekly comparison invalid')
        out['weekly']={'date':b.isoformat(),'previous':a.isoformat(),'res':w['res'],'tga':w['tga'],
                       'dr':w['res'][1]-w['res'][0],'dt':w['tga'][1]-w['tga'][0],
                       'before':b<start,'ratio':100*p/w['res'][1]}
    if f:
        gaps=f['gaps'];days=f['days']
        if len(gaps)!=len(days) or len(gaps)<2 or days!=sorted(set(days)) or days[-1]!=f['date'] or any(not math.isfinite(v) for v in gaps):raise ValueError('RMP funding comparison invalid')
        out['funding']={'prior':gaps[-2],'latest':gaps[-1],'date':days[-1],'previous':days[-2]}
    if r and r.get('regime') in ('abundant','ample','scarce'):
        date.fromisoformat(r['month']+'-01');out['rde']=r
    return out


def panel(c,assets,fx=None):
    Image,Draw,Font,(regular,bold)=assets
    m=metrics(c);w=m['weekly'];f=m['funding'];r=m['rde']
    W,H=1200,500; im=Image.new('RGB',(W,H),'#edf3f7');d=Draw.Draw(im)
    ink='#142e47';muted='#526579';teal='#137c72';red='#a93d48';blue='#246d9e';grey='#a1aebd'
    def t(x,y,s,n=30,col=ink,strong=False,anchor=None):
        font=Font.truetype(bold if strong else regular,n);s=str(s)
        bounds=d.textbbox((x,y),s,font=font,anchor=anchor)
        if bounds[0]<25 or bounds[2]>1175 or bounds[1]<0 or bounds[3]>H:raise ValueError('RMP headline overflow')
        d.text((x,y),s,font=font,fill=col,anchor=anchor)
    def wrap(s,y,n=29):
        font=Font.truetype(regular,n);line=''
        for ch in s:
            if line and d.textlength(line+ch,font=font)>1060:t(56,y,line,n,muted);y+=n+10;line=''
            line+=ch
        if line:t(56,y,line,n,muted);y+=n+10
        return y
    def card(y,h):d.rounded_rectangle((30,y,1170,y+h),radius=20,fill='white',outline='#dce5ed',width=2)
    card(8,480);t(56,22,'현재 유동성 | 실제와 계획 구분',37,ink,True)
    t(56,79,'월간 RMP 계획',27,muted);t(1135,70,f"{m['plan']/100:,.1f}억달러"+(f" (약 {m['plan']*fx/1e6:,.2f}조원)" if fx else ''),35,teal,True,'ra')
    y=132
    if w:
        t(56,y,w['previous']+' → '+w['date']+' 주간 평균',26,muted);y+=42
        scale=max(1,abs(w['dr']),abs(w['dt']));zero=620
        for label,value in (('은행 준비금',w['dr']),('재무부 일반계정',w['dt'])):
            t(56,y,label,30,ink,True);x=zero+value/scale*230
            d.line((zero,y+6,zero,y+40),fill=grey,width=2)
            if value:d.rectangle((min(zero,x),y+9,max(zero,x),y+32),fill=teal if (value>0)==(label=='은행 준비금') else red)
            t(1135,y,f'{value/100:+,.2f}억달러',30,ink,True,'ra');y+=54
        t(56,y,f"월간 RMP 계획 / 현재 준비금 {w['ratio']:.2f}% (규모 비교)",26,muted);y+=44
    else:
        t(56,y,'준비금·재무부 계정: 실제 주간 자료 미확인',28,muted);y+=50
    if f:
        t(56,y,'SOFR - 준비금 이자 차이',27,ink,True)
        t(1135,y,f"{f['prior']:+.1f} → {f['latest']:+.1f}bp ({f['date'][5:]})",31,blue,True,'ra');y+=48
    else:t(56,y,'단기 조달금리 차이: 미확인',27,muted);y+=48
    if r:
        t(56,y,'뉴욕 연은 준비금 연구 '+r['month']+' : '+{'abundant':'풍부','ample':'충분','scarce':'부족'}[r['regime']],26,muted);y+=42
    msg='매입 시작 전 준비금 변화는 이번 RMP의 효과가 아닙니다.' if w and w['before'] else 'RMP 중단은 기존 준비금 회수와 다릅니다. 실제 순유동성은 별도 확인.'
    y=wrap(msg,y,25)
    if y>H-8:raise ValueError('RMP headline exceeds card')
    return im


def self_test():
    c={'period':'2026-12-14','rmp':10000,'weekly':{'previous':'2026-12-02','date':'2026-12-09','res':[2905422.,2992295.],'tga':[962700.,867519.]},'funding':{'gaps':[1.,0.],'days':['2026-12-09','2026-12-10'],'date':'2026-12-10'},'rde':{'month':'2026-11','regime':'abundant'}}
    m=metrics(c);assert m['weekly']['dr']==86873 and m['weekly']['dt']==-95181 and m['weekly']['before']
    assert round(m['weekly']['ratio'],2)==.33 and m['funding']['latest']==0
    assert metrics({'period':'2026-12-14','rmp':10000})['weekly'] is None
    try:metrics({**c,'weekly':{**c['weekly'],'previous':'2026-12-03'}})
    except ValueError:pass
    else:raise AssertionError('mismatched weekly dates accepted')
    return c
