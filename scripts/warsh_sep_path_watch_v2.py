#!/usr/bin/env python3
import html
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

STATE = Path('data/warsh_sep_path_watch_state.json')
PATH_STATE = Path('data/warsh_policy_path_watch_state.json')
FED_CAL = 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'
TOKEN = (os.getenv('TELEGRAM_BOT_TOKEN') or '').strip()
CHAT = (os.getenv('TELEGRAM_CHAT_ID') or '').strip()
BOT = (os.getenv('EXPECTED_BOT_USERNAME') or 'hshs8879_bot').strip().lstrip('@')
FORCE = os.getenv('FORCE_NOTIFY','0') == '1'
UA = 'Mozilla/5.0 (compatible; khs-watch/3.0)'
SCHEMA_VERSION = 3

class TableParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.tables=[]; self.table=None; self.row=None; self.cell=None
    def handle_starttag(self, tag, attrs):
        if tag == 'table': self.table=[]
        elif tag == 'tr' and self.table is not None: self.row=[]
        elif tag in ('td','th') and self.row is not None: self.cell=[]
    def handle_data(self, data):
        if self.cell is not None: self.cell.append(data)
    def handle_endtag(self, tag):
        if tag in ('td','th') and self.cell is not None:
            self.row.append(' '.join(''.join(self.cell).split())); self.cell=None
        elif tag == 'tr' and self.row is not None:
            if any(self.row): self.table.append(self.row)
            self.row=None
        elif tag == 'table' and self.table is not None:
            self.tables.append(self.table); self.table=None

def fetch(url):
    q=urllib.request.Request(url,headers={'User-Agent':UA,'Accept-Language':'en-US,en;q=0.9'})
    with urllib.request.urlopen(q,timeout=30) as r:return r.read().decode('utf-8','replace'),r.geturl()

def num(s):
    s=html.unescape(str(s)).replace('\xa0',' ').strip()
    return float(s.replace('−','-')) if re.fullmatch(r'[+\-−]?\d+(?:\.\d+)?',s) else None

def find_latest_sep_url():
    raw,_=fetch(FED_CAL); found={}
    for href,ds in re.findall(r'href=["\']([^"\']*fomcprojtabl(20\d{6})\.htm)["\']',raw,re.I):
        found[ds]=urllib.parse.urljoin(FED_CAL,href)
    if not found: raise RuntimeError('연준 경제전망·점도표 링크를 찾지 못함')
    ds,url=sorted(found.items())[-1]
    return ds,url

def forecast_years(table,ds):
    # Table 1 repeats the years for median, central tendency, range.
    # Read only the first (median) group, allowing March/June's shorter horizon.
    for row in table:
        for i,cell in enumerate(row):
            if cell.strip()==ds[:4]:
                yrs=[]
                for col in row[i:]:
                    col=col.strip()
                    if re.fullmatch(r"20\d{2}",col):
                        if yrs and int(col)!=int(yrs[-1])+1:break
                        yrs.append(col)
                    elif re.fullmatch(r"longer\s+run",col,re.I):
                        if 3<=len(yrs)<=4:return yrs+["장기"]
                        break
                    else:break
    raise RuntimeError("SEP median year header unverified")


def row_values(table,label,n=5):
    for i,row in enumerate(table):
        if row and re.sub(r'\s+',' ',row[0]).strip().lower().startswith(label.lower()):
            current=[num(x) for x in row[1:n+1]]
            if len(current)!=n:raise RuntimeError("SEP current median width mismatch")
            if i+1>=len(table) or not table[i+1]:raise RuntimeError("SEP prior row absent")
            prior_row=table[i+1]
            m=re.fullmatch(r'(January|February|March|April|May|June|July|August|September|October|November|December)\s+projection(?:\s*\d+)?',prior_row[0].strip(),re.I)
            if not m:raise RuntimeError("SEP prior projection label unverified")
            prior=[num(x) for x in prior_row[1:n+1]]
            if len(prior)!=n:raise RuntimeError("SEP prior median width mismatch")
            return current,prior,m.group(1).lower()
    raise RuntimeError("SEP median row missing: "+label)


def parse_sep(page,ds,url):
    p=TableParser();p.feed(page)
    target=next((t for t in p.tables if any(r and r[0].lower().startswith('change in real gdp') for r in t)),None)
    if target is None:raise RuntimeError("SEP Table 1 missing")
    years=forecast_years(target,ds); n=len(years)
    result={"date":f"{ds[:4]}-{ds[4:6]}-{ds[6:]}","url":url,"years":years}
    prior_labels=set()
    for key,label in (("gdp","Change in real GDP"),("unemp","Unemployment rate"),("pce","PCE inflation"),("core","Core PCE inflation"),("funds","Federal funds rate")):
        cur,old,prior_label=row_values(target,label,n)
        prior_labels.add(prior_label)
        if any(x is None for x in cur[:-1]) or (cur[-1] is None and key!="core"):
            raise RuntimeError("SEP current median incomplete: "+key)
        # The new fourth forecast year is normally added in September; only
        # its missing prior value (and the absent long-run core PCE) is valid.
        for i,v in enumerate(old):
            new_horizon=(ds[4:6]=="09" and i==n-2 and n==5)
            if v is None and not new_horizon and not (key=="core" and i==n-1):
                raise RuntimeError("SEP comparison median incomplete: "+key)
        result[key]=cur;result[key+"_prev"]=old
    if len(prior_labels)!=1:raise RuntimeError("SEP inconsistent previous projection labels")
    mon=next(iter(prior_labels));months={"march":"3월","june":"6월","september":"9월","december":"12월"}
    expected={"03":"december","06":"march","09":"june","12":"september"}.get(ds[4:6])
    if expected and mon!=expected:raise RuntimeError("SEP previous quarter mismatch")
    result["prior_label"]=months.get(mon,mon)
    return result


def latest_sep():
    ds,url=find_latest_sep_url()
    page,final=fetch(url)
    if final!=url or not re.fullmatch(r"https://www\.federalreserve\.gov/monetarypolicy/fomcprojtabl"+ds+r"\.htm",final):
        raise RuntimeError("SEP official source redirect mismatch")
    return parse_sep(page,ds,final)


def load(path,default=None):
    try:return json.loads(path.read_text(encoding='utf-8')) if path.exists() else (default or {})
    except:return default or {}

def save(s):
    STATE.parent.mkdir(parents=True,exist_ok=True); s['updated_at_utc']=datetime.now(timezone.utc).isoformat(); STATE.write_text(json.dumps(s,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def botname():
    with urllib.request.urlopen(f'https://api.telegram.org/bot{TOKEN}/getMe',timeout=20) as r:return json.loads(r.read().decode())['result']['username']

def link(label,url):return f'<a href="{html.escape(url,quote=True)}">{html.escape(label)}</a>'
def send(msg):
    if not TOKEN or not CHAT:raise RuntimeError('Telegram 비밀값 없음')
    if botname().lower()!=BOT.lower():raise RuntimeError(f'Telegram 봇 불일치: expected @{BOT}')
    d=urllib.parse.urlencode({'chat_id':CHAT,'text':msg[:4090],'parse_mode':'HTML','disable_web_page_preview':'true'}).encode(); q=urllib.request.Request(f'https://api.telegram.org/bot{TOKEN}/sendMessage',data=d,method='POST')
    with urllib.request.urlopen(q,timeout=20) as r:
        x=json.loads(r.read().decode())
        if not x.get('ok'):raise RuntimeError('Telegram 전송 실패')

def market_dec(year=None):
    """Return a year-end market rate only when the futures source is fresh.

    A stale/failing market-path state must never be compared with a new SEP,
    because that would manufacture a false market-vs-Fed gap.
    """
    p=load(PATH_STATE,{})
    status=str(p.get('source_status') or '')
    cls=p.get('classification') or {}
    from warsh_policy_source_guard import market_state_is_fresh
    if not market_state_is_fresh(p) or cls.get('market_source_stale'):
        return None
    snap=load(STATE,{}).get('snapshot') or {}
    date=str(snap.get('date') or '')
    year=str(year) if year is not None else (date[:4] if len(date)>=4 and date[:4].isdigit() else str(datetime.now(timezone.utc).year))
    ms=[m for m in p.get('meetings',[]) if str(m.get('date','')).startswith(year+'-')]
    if not ms:
        return None
    # Compare the SEP year-end median with the last scheduled meeting of the same year.
    return sorted(ms,key=lambda x:x['date'])[-1].get('post_rate')

def d(cur,prev,idx):
    if not cur or not prev or idx>=len(cur) or idx>=len(prev) or cur[idx] is None or prev[idx] is None:return None
    return cur[idx]-prev[idx]

def bp(x): return '' if x is None else f' ({x*100:+.0f}bp)'
def pp(x): return '' if x is None else f' ({x:+.1f}%p)'

def signed_delta(x, unit='%p'):
    if x is None:return '확인 불가'
    return f'{x:+.1f}{unit}'

def message(cur,market,correction=False):
    f,fp=cur['funds'],cur['funds_prev']; g,gp=cur['gdp'],cur['gdp_prev']; u,up=cur['unemp'],cur['unemp_prev']; p,pprev=cur['pce'],cur['pce_prev']; c,cp=cur['core'],cur['core_prev']
    diff=(f[0]-float(market))*100 if market is not None else None
    dg=d(g,gp,0); du=d(u,up,0); dp=d(p,pprev,0); dc=d(c,cp,0); df=d(f,fp,0)
    lines=['<b>[Warsh FOMC 점도표·경제전망·시장 경로]</b>',f"기준: {cur['date']}",'']
    if correction:
        lines += [
            '<b>과거 표기 정정</b>',
            f"• 2029년 말 정책금리 {f[3]:.1f}%와 장기 정책금리 {f[4]:.1f}%를 분리해 표시합니다.",
            '• 장기값은 경기·물가 충격이 사라졌을 때 참가자들이 적절하다고 보는 장기 정책금리 중앙값이며 특정 시점의 약속이 아닙니다.',
            '',
        ]

    lines += [
        '<b>한눈에 보기</b>',
        f"• 성장률 전망: {g[0]:.1f}% ({signed_delta(dg)})",
        f"• 실업률 전망: {u[0]:.1f}% ({signed_delta(du)})",
        f"• PCE 물가: {p[0]:.1f}% ({signed_delta(dp)}) · 근원 PCE {c[0]:.1f}% ({signed_delta(dc)})",
        f"• 2026년 말 정책금리 중앙값: {f[0]:.1f}% ({'' if df is None else f'{df*100:+.0f}bp'})",
    ]
    if df is not None and df>0 and (dp or 0)>=0 and (dc or 0)>=0:
        lines.append('• <b>판정</b>: 성장·고용은 버티는 가운데 물가와 정책금리 경로가 더 높아져 추가 긴축 여지가 커진 조합입니다.')
    elif df is not None and df<0:
        lines.append('• <b>판정</b>: 연준 참가자들의 적정 정책금리 경로가 이전보다 낮아진 조합입니다.')
    else:
        lines.append('• <b>판정</b>: 정책금리 중앙값 변화가 제한적이어서 세부 성장·물가 전망을 함께 봐야 합니다.')

    lines += [
        '',
        '<b>정책금리 점도표</b>',
        f"• 2026년 말 {f[0]:.1f}%{bp(d(f,fp,0))} · 2027년 말 {f[1]:.1f}%{bp(d(f,fp,1))}",
        f"• 2028년 말 {f[2]:.1f}%{bp(d(f,fp,2))} · 2029년 말 {f[3]:.1f}% · 장기 {f[4]:.1f}%{bp(d(f,fp,4))}",
        f"• 2027년 말 {f[1]:.1f}%는 2026년 말 {f[0]:.1f}%와 비교해 {((f[1]-f[0])*100):+.0f}bp입니다. 높은 금리가 얼마나 오래 남는지 확인하는 숫자입니다.",
        '',
        '<b>경제·고용·물가 전망</b>',
        f"• 실질 GDP: 2026년 {g[0]:.1f}%{pp(d(g,gp,0))} · 2027년 {g[1]:.1f}%{pp(d(g,gp,1))}",
        f"• 실업률: 2026년 {u[0]:.1f}%{pp(d(u,up,0))} · 2027년 {u[1]:.1f}%{pp(d(u,up,1))}",
        f"• PCE: 2026년 {p[0]:.1f}%{pp(d(p,pprev,0))} · 근원 PCE {c[0]:.1f}%{pp(d(c,cp,0))}",
    ]
    if market is not None:
        lines += [
            '',
            '<b>시장 선물경로와 비교</b>',
            f"• 시장의 2026년 말 유효 연방기금금리 기대: 약 {float(market):.3f}%",
            f"• 연준 점도표 중앙값 {f[0]:.3f}% - 시장 경로 {float(market):.3f}% = {diff:+.0f}bp",
            '• 시장이 점도표보다 높으면 시장이 더 매파적으로, 낮으면 더 비둘기적으로 가격에 반영한 것입니다.',
        ]

    lines += [
        '',
        '<b>정확히 읽는 법</b>',
        '• 점도표는 FOMC의 확정 계획이 아니라 각 참가자가 적절하다고 보는 연말 정책금리의 중앙값입니다.',
        f"• 장기 정책금리 {f[4]:.1f}%는 장기 균형에 대한 중앙값이지 실제 금리를 그 수준에 고정한다는 뜻이 아닙니다.",
        '',
        '<b>다음 확인</b>',
        '• 근원 PCE 3·6개월 연율이 실제로 내려오는지',
        '• 실업률과 비농업 고용 3개월 평균이 약해지는지',
        '• 2년물과 연방기금금리 선물이 연준 점도표보다 더 높은 경로를 계속 가격에 넣는지',
        '',
        '<b>원천</b>',
        f"{link('연준 경제전망·점도표',cur['url'])} · {link('연준 FOMC 일정',FED_CAL)}",
    ]
    return '\n'.join(lines)

def image_self_test():
    # Use the real table layout's prior label, not a month-specific shortcut.
    rows=[["Variable","2026","2027","2028","2029","Longer run"]]
    data=[
      ("Change in real GDP",[2.9,2.5,2.2,2.3,2.2],[2.3,2.4,2.2,2.1,2.0]),
      ("Unemployment rate",[4.1,4.2,4.2,4.2,4.2],[4.1,4.1,4.1,4.1,4.2]),
      ("PCE inflation",[3.7,2.4,2.2,2.0,2.0],[3.7,2.3,2.1,2.0,2.0]),
      ("Core PCE inflation",[3.3,2.7,2.3,2.0,""],[3.4,2.5,2.2,2.0,""]),
      ("Federal funds rate",[4.1,4.6,4.1,3.6,3.4],[4.1,4.1,3.9,3.6,3.2])]
    for label,cur,old in data:rows.extend([[label]+cur,["September projection"]+old])
    page="<table>"+"".join("<tr>"+"".join("<td>"+str(x)+"</td>" for x in r)+"</tr>" for r in rows)+"</table>"
    cur=parse_sep(page,"20261209","https://www.federalreserve.gov/monetarypolicy/fomcprojtabl20261209.htm")
    assert cur["funds_prev"]==[4.1,4.1,3.9,3.6,3.2] and cur["prior_label"]=="9월"
    assert cur["core_prev"]==[3.4,2.5,2.2,2.0,None]
    try:parse_sep(page.replace("September projection","June projection"),"20261209",cur["url"])
    except RuntimeError:pass
    else:raise AssertionError("wrong previous projection accepted")
    print('{"sep_prior_regression":"passed"}',flush=True)


def main():
    import warsh_fomc_visual as image
    image.self_test();image_self_test()
    cur=latest_sep(); old=load(STATE,{}); market=market_dec(cur["years"][0])
    old_schema=old.get("schema_version",1)
    old_url=(old.get("snapshot") or {}).get("url")
    new_release=bool(old_url and old_url!=cur["url"])
    legacy_correction=old_schema<2
    should_send=FORCE or legacy_correction or new_release
    if old.get("snapshot",{}).get("date","")>cur["date"]:
        raise RuntimeError("SEP source regressed; prior delivery state preserved")
    receipt=None
    if should_send:
        key=image.visual.identity("sep_path",cur["date"],cur["url"],bool(legacy_correction and not new_release))
        receipt=image.scope("sep_path",key,image.sep_text(cur,market,legacy_correction),TOKEN,CHAT,BOT,
                    renderer=lambda *_:image.render_sep(cur,market))
        if receipt.get("photo_verified") is not True or receipt.get("recipient_verified") is not True:
            raise RuntimeError("SEP image receipt unverified")
    elif os.getenv("GITHUB_EVENT_NAME")=="push":
        png=image.render_sep(cur,market)
        print(json.dumps({"sep_image_preview":"verified_png","bytes":len(png),"sent":False,"previous":cur["funds_prev"],"current":cur["funds"]}),flush=True)
    # Preserve all existing fields and sent history. No format-only re-send.
    saved={**old,"schema_version":SCHEMA_VERSION,"snapshot":cur,"market_2026_yearend":market,"sent_upgrade":should_send}
    if receipt:
        saved["image_delivery"]={"date":cur["date"],"message_id":receipt["message_id"],"photo_verified":True,"recipient_verified":True}
    save(saved)
    print(json.dumps({"sep_image_status":"confirmed" if receipt else "no_new_release","new_release":new_release,"sent":bool(receipt),"date":cur["date"],"funds":cur["funds"],"funds_prev":cur["funds_prev"]},ensure_ascii=False),flush=True)

if __name__=="__main__":main()
