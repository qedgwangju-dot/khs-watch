"""Samsung HBM route only: publisher-table audit and immutable PNG delivery pages.
Collection never acknowledges delivery. Only the durable delivery adapter may promote state.
"""
from __future__ import annotations
import copy
import hashlib
import html
import io
import json
import re
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import urlparse

TABLE_PATH = '/insights/global-dram-and-hbm-market-share'
URLS = tuple('https://counterpointresearch.com/' + lang + TABLE_PATH for lang in ('ko', 'en'))
VENDORS = ('skhynix', 'samsung', 'micron')
NAMES = ('SK하이닉스', '삼성전자', '마이크론')
COLORS = ('#C34F3F', '#225DA8', '#268777')
FONT = '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
FONT_BOLD = '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'


def quarter(s):
    s = re.sub(r'\s+', ' ', s.strip())
    for pattern, reverse in ((r'Q([1-4])\s*(20\d{2})', True),
                             (r'(20\d{2})\s*년?\s*(?:Q)?([1-4])(?:\s*분기)?', False),
                             (r'([1-4])Q\s*(20\d{2})', True)):
        m = re.fullmatch(pattern, s, re.I)
        if m:
            return f'{m[2]}Q{m[1]}' if reverse else f'{m[1]}Q{m[2]}'
    raise ValueError('quarter_missing')


def validate_series(series):
    periods = list(series)
    if not 2 <= len(periods) <= 12 or periods != sorted(set(periods)) or any(not re.fullmatch(r"20\d{2}Q[1-4]",q) for q in periods):
        raise ValueError('invalid_period_order')
    indices = [int(q[:4])*4+int(q[-1]) for q in periods]
    if any(b-a != 1 for a,b in zip(indices, indices[1:])):
        raise ValueError('nonconsecutive_quarters')
    for row in series.values():
        if set(row) != set(VENDORS) or any(type(v) not in (float,int) or not 0 <= v <= 100 for v in row.values()):
            raise ValueError('invalid_vendor_values')
        if not 98 <= sum(row.values()) <= 102:
            raise ValueError('invalid_share_total')
    return series


def parse_table(raw):
    """Select the newest HBM revenue table, not a historical panel or DRAM."""
    from bs4 import BeautifulSoup
    def tables(document):
        soup = BeautifulSoup(document, 'html.parser')
        results = []
        for table in soup.find_all('table'):
            rows = [[re.sub(r'\s+', ' ', c.get_text(' ', strip=True)).strip()
                     for c in tr.find_all(['td','th'], recursive=False)]
                    for tr in table.find_all('tr')]
            rows = [r for r in rows if any(r)]
            if not rows:
                continue
            header = rows[0][0]
            explicit = bool(re.fullmatch(r'HBM\s*\(\s*(?:total|전체)\s*\)', header, re.I))
            heading = table.find_previous(['h1','h2','h3','h4','h5','h6'])
            caption = table.find('caption')
            scope = ' '.join(x.get_text(' ',strip=True) for x in (heading,caption) if x)
            if not re.search(r'HBM',scope,re.I) or not re.search(r'revenue|매출\s*(?:액\s*)?기준',scope,re.I):
                # Some publisher pages wrap the section title in a paragraph.
                nearby = table.find_previous(['p','strong'])
                if nearby:
                    t = nearby.get_text(' ',strip=True)
                    if len(t) < 150 and re.search(r'HBM',t,re.I) and re.search(r'revenue|매출\s*(?:액\s*)?기준',t,re.I):
                        scope = t
            scoped = bool(re.search(r'HBM',scope,re.I) and re.search(r'revenue|매출\s*(?:액\s*)?기준',scope,re.I))
            generic = bool(re.fullmatch(r'(?:market|revenue)\s*share|(?:매출\s*)?(?:시장\s*)?점유율',header,re.I))
            if not explicit and not (generic and scoped):
                continue
            if not scoped:
                raise ValueError('revenue_basis_missing')
            periods = [quarter(x) for x in rows[0][1:]]
            if len(set(periods)) != len(periods):
                raise ValueError('duplicate_quarter')
            aliases = {'sk hynix':'skhynix','sk하이닉스':'skhynix','samsung':'samsung',
                       'samsung electronics':'samsung','삼성전자':'samsung','micron':'micron','마이크론':'micron'}
            series = {q:{} for q in periods}
            for row in rows[1:]:
                vendor = aliases.get(row[0].casefold())
                if not vendor or len(row) != len(periods)+1:
                    raise ValueError('unexpected_vendor_or_column')
                for q, cell in zip(periods,row[1:]):
                    if vendor in series[q] or not re.fullmatch(r'\d{1,3}(?:\.\d+)?\s*%',cell):
                        raise ValueError('duplicate_or_missing_share')
                    series[q][vendor] = float(cell.rstrip('%').strip())
            results.append(validate_series(series))
        return results
    results = tables(raw)
    if not results:
        # Public page hydration can store the same HTML in escaped JSON.
        # Decode only embedded text; never execute scripts or invent a table.
        decoded = html.unescape(raw.replace(r'\u003c','<').replace(r'\u003e','>').replace(r'\u0026','&'))
        if decoded != raw and '<table' in decoded.lower():
            results = tables(decoded)
    if not results:
        raise ValueError('table_missing_or_conflicting')
    latest = max(list(x)[-1] for x in results)
    newest = [x for x in results if list(x)[-1] == latest]
    if any(x != newest[0] for x in newest[1:]):
        raise ValueError('table_missing_or_conflicting')
    return newest[0]


def fetch_table(url):
    # Both public host forms resolve to the publisher; no proxy or paid API.
    try:
        return _fetch_table_once(url)
    except (urllib.error.URLError, TimeoutError):
        if urlparse(url).hostname != 'counterpointresearch.com':
            raise
        return _fetch_table_once(url.replace('https://counterpointresearch.com/','https://www.counterpointresearch.com/',1))


def _fetch_table_once(url):
    req = urllib.request.Request(url,headers={
        'User-Agent':'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        'Accept':'text/html,application/xhtml+xml',
        'Accept-Language':'ko-KR,ko;q=0.9,en;q=0.8',
        'Accept-Encoding':'identity'})
    with urllib.request.urlopen(req,timeout=15) as response:
        final = urlparse(response.geturl())
        if final.scheme != 'https' or final.hostname not in ('counterpointresearch.com','www.counterpointresearch.com') or final.path.rstrip('/') not in (TABLE_PATH, '/ko'+TABLE_PATH, '/en'+TABLE_PATH):
            raise ValueError('publisher_path_mismatch')
        raw=response.read(6_000_001)
        if len(raw)>6_000_000: raise ValueError('oversize_table')
        return raw.decode(response.headers.get_content_charset() or 'utf-8','strict')


def differences(series, actuals):
    validate_series(series)
    old = {k.split('|')[-1]:v.get('values',{}) for k,v in actuals.items() if k.startswith('counterpoint|sales|')}
    latest = list(series)[-1]
    if latest < max(['2026Q3',*old]):
        raise ValueError('stale_publisher_table')
    revisions = {q:{'before':old[q],'after':row} for q,row in series.items() if q in old and all(v in old[q] for v in VENDORS) and any(old[q][v]!=row[v] for v in VENDORS)}
    new = latest not in old
    if latest in old and set(old[latest]) != set(VENDORS):
        raise ValueError('incomplete_durable_latest')
    return {'latest':latest,'new_latest':new,'revisions':revisions}


def render(series, changes, source_label, notes=(), *, delivery=False):
    from PIL import Image,ImageDraw,ImageFont
    validate_series(series)
    periods=list(series)[-6:]
    q,prev=periods[-1],periods[-2]
    yoy=f'{int(q[:4])-1}Q{q[-1]}'
    current,previous=series[q],series[prev]
    gap=lambda x:x['skhynix']-x['samsung']
    img=Image.new('RGB',(1080,6000),'#F2F5FA'); d=ImageDraw.Draw(img)
    fonts={n:ImageFont.truetype(FONT_BOLD if bold else FONT,size,index=1) for n,size,bold in [('title',47,True),('head',35,True),('big',68,True),('body',32,False),('small',27,False),('chart',27,True)]}
    ink='#182C42'; muted='#516578'; green='#137448'; red='#B52B3A'
    def put(x,y,s,f='body',c=ink,anchor='lt'):
        s=str(s); box=d.textbbox((x,y),s,font=fonts[f],anchor=anchor)
        if box[0]<0 or box[2]>1080 or box[1]<0 or box[3]>6000: raise ValueError('text_clipped')
        d.text((x,y),s,font=fonts[f],fill=c,anchor=anchor)
    def wrap(x,y,s,width=984,f='body',c=ink):
        row=''; step={'body':47,'small':39,'head':50,'title':64}[f]
        for ch in str(s):
            if ch=='\n' or (row and d.textlength(row+ch,font=fonts[f])>width):
                put(x,y,row,f,c); y+=step; row='' if ch=='\n' else ch
            else: row+=ch
        if row: put(x,y,row,f,c); y+=step
        return y
    def card(x,y,w,h): d.rounded_rectangle((x,y,x+w,y+h),radius=20,fill='white')
    def delta(n): return f'{n:+g}%p' if n else '0%p'
    put(40,30,'글로벌 HBM 시장점유율','title');put(42,100,q+' · 매출액 기준 · 조사기관 추정치','body',muted)
    y=160
    for i,(v,name,col) in enumerate(zip(VENDORS,NAMES,COLORS)):
        x=40+i*338; card(x,y,324,270)
        put(x+17,y+18,name,'head',col);put(x+17,y+71,f'{current[v]:g}%','big')
        diff=current[v]-previous[v]; arrow='↑' if diff>0 else '↓' if diff<0 else '→'
        put(x+17,y+159,f'{previous[v]:g}% {arrow} {current[v]:g}%','small')
        put(x+17,y+194,'전분기 '+delta(diff),'small',green if diff>0 else red if diff<0 else muted)
        if yoy in series:
            dy=current[v]-series[yoy][v]
            put(x+17,y+230,'전년 '+delta(dy),'small',green if dy>0 else red if dy<0 else muted)
    y=455
    card(40,y,1000,169)
    put(60,y+15,'SK하이닉스 − 삼성전자 격차','head')
    put(60,y+70,f'전분기 {gap(previous):g}%p → {gap(current):g}%p  ({delta(gap(current)-gap(previous))})','body')
    if yoy in series:
        put(60,y+113,f'전년 동기 {gap(series[yoy]):g}%p → {gap(current):g}%p  ({delta(gap(current)-gap(series[yoy]))})','body')
    y=650
    card(40,y,1000,609)
    put(60,y+20,'최근 '+str(len(periods))+'분기 추세 · 동일 축(0~100%)','head')
    left,right,top,bottom=128,980,y+105,y+365
    for tick in (0,25,50,75,100):
        yy=bottom-(bottom-top)*tick/100
        d.line((left,yy,right,yy),fill='#DCE4ED',width=2);put(left-12,int(yy)-12,f'{tick:g}','small',muted,'rt')
    xs=[left+(right-left)*i/(len(periods)-1) for i in range(len(periods))]
    for v,col in zip(VENDORS,COLORS):
        pts=[(x,bottom-(bottom-top)*series[k][v]/100) for x,k in zip(xs,periods)]
        d.line(pts,fill=col,width=7)
        for x,yy in pts: d.ellipse((x-7,yy-7,x+7,yy+7),fill=col,outline='white',width=2)
    for x,k in zip(xs,periods): put(int(x),bottom+16,k[2:],'small',muted,'mt')
    # Separate table headers align with their numbers, not with the chart axis.
    d.line((60,y+416,1018,y+416),fill='#DCE4ED',width=2)
    put(65,y+432,'매출 비중','small',muted)
    tx=[280+690*i/(len(periods)-1) for i in range(len(periods))]
    for xx,k in zip(tx,periods): put(int(xx),y+432,k[2:],'small',muted,'mt')
    for i,(v,name,col) in enumerate(zip(VENDORS,NAMES,COLORS)):
        yy=y+477+i*37;put(65,yy,name,'small',col)
        for xx,k in zip(tx,periods): put(int(xx),yy,f'{series[k][v]:g}%','small',col,'mt')
    y=1284
    card(40,y,1000,260);put(60,y+20,'최근 두 분기 구성비','head')
    for i,k in enumerate((prev,q)):
        yy=y+86+i*75;put(60,yy,k,'small',muted)
        x=225; total=sum(series[k].values())
        for v,col in zip(VENDORS,COLORS):
            w=775*series[k][v]/total
            if w>0:
                d.rectangle((x,yy,x+w,yy+50),fill=col)
            label=f'{series[k][v]:g}%'
            if w>=d.textlength(label,font=fonts['chart'])+12:
                put(int(x+w/2),yy+12,label,'chart','white','mt')
            x+=w
    if any(sum(series[k].values())!=100 for k in (prev,q)):
        put(60,y+235,'막대 폭만 합계 100%로 환산 · 숫자는 원표 그대로','small',muted)
    y+=285
    if changes['revisions']:
        y=wrap(42,y,'과거 발표치 정정',f='head');
        for k,rev in sorted(changes['revisions'].items()):
            y=wrap(42,y,k+' 최초/저장치 → 최신 원표',f='small',c=muted)
            for v,name,col in zip(VENDORS,NAMES,COLORS):
                a,b=rev['before'][v],rev['after'][v]
                y=wrap(42,y,f'{name}  {a:g}% → {b:g}%  ({delta(b-a)})',f='body',c=col)
    y+=14; y=wrap(42,y,'해석과 다음 확인 조건',f='head')
    y=wrap(42,y,'점유율은 시장 전체 매출 대비 비율이며, 하락만으로 회사의 절대 매출·출하 감소를 단정할 수 없습니다.')
    for note in notes: y=wrap(42,y,note)
    if any(sum(x['before'].values()) != 100 for x in changes['revisions'].values()):
        y=wrap(42,y,'과거 발표치 합계의 반올림 차이는 원래 수치 그대로 보존.',f='small',c=muted)
    y=wrap(42,y,'확인: HBM4 고객 승인·실제 출하량·평균판매단가·수율 및 다음 분기 동일 기준 점유율.')
    y+=14; y=wrap(42,y,source_label,f='small',c=muted)
    y=wrap(42,y,'공식 조사기관 매출 기준 추정치 · 출하량 점유율과 구분' if delivery else '발송 전 검증용 · 실제 Telegram 전송 완료 아님',f='small',c=muted)
    if y+30>6000: raise ValueError('page_clipped')
    out=io.BytesIO();img.crop((0,0,1080,y+30)).save(out,format='PNG',optimize=True)
    blob=out.getvalue()
    if len(blob)>9_500_000: raise ValueError('oversize_png')
    return blob


def publisher_notes(raw, series):
    from bs4 import BeautifulSoup
    soup=BeautifulSoup(raw,'html.parser')
    notes=[]
    latest=list(series)[-1]
    # Restrict narrative to the first (latest) HBM panel, not archived commentary.
    heading=next((h for h in soup.find_all(['h1','h2','h3','h4','h5','h6'])
                  if re.search(r'HBM',h.get_text(' ',strip=True),re.I)
                  and re.search(r'revenue|매출\s*(?:액\s*)?기준',h.get_text(' ',strip=True),re.I)),None)
    paragraphs=[]
    if heading:
        for el in heading.find_all_next(['p','li','h1','h2','h3','h4','h5','h6']):
            t=el.get_text(' ',strip=True)
            if el.name.startswith('h') and (re.search(r'Q[1-4]\s*20\d{2}|\d{4}년\s*[1-4]분기',t,re.I) or re.search(r'DRAM.*(?:revenue|매출)',t,re.I)):
                break
            if el.name in ('p','li') and t:
                paragraphs.append(t)
    else:
        paragraphs=[p.get_text(' ',strip=True) for p in soup.find_all(['p','li'])]
    for t in paragraphs:
        if re.search(r'HBM4',t,re.I):
            if re.search(r'3사\s*모두|3개\s*공급업체\s*모두|all\s*three\s*(?:suppliers|vendors|players)',t,re.I) and re.search(r'매출|revenue',t,re.I):
                notes.append('발행사: 세 공급사 모두 HBM4 매출 발생. 제품별 금액은 별도 확인 필요.')
            if re.search(r'2027',t) and re.search(r'두\s*자릿수|double.digit',t,re.I) and re.search(r'전망|예상|expect|forecast|project',t,re.I):
                notes.append('발행사: 2027년 HBM4 매출 비중 두 자릿수 전망. 세부 매출 분모와 실현 여부 확인 필요.')
            if re.search(r'삼성전자|Samsung',t,re.I) and re.search(r'점유율|share',t,re.I) and re.search(r'전망|예상|expect|forecast',t,re.I):
                notes.append('발행사: 삼성 HBM4 출하 확대에 따른 점유율 상승 가능성. 계약·수율·물량 확인 필요.')
        if latest == '2026Q3' and series[latest]['samsung']==35 and re.search(r'Samsung.{0,80}?34\s*%',t,re.I):
            notes.append('영문 최신 분기 설명 34%와 원표 35% 불일치: 원표 수치 사용, 별도 확인 필요.')
    return list(dict.fromkeys(notes))


PAGE_KIND = 'samsung_counterpoint_revenue_share'
PREVIEW_FILE = 'leadtime_report_samsung_hbm_share_preview.png'
DELIVERY_FILE = 'leadtime_report_samsung_hbm_share_delivery.png'


def preview(state, out, fetcher=fetch_table):
    """Read both publisher editions; preserve historical panels and held sends."""
    errors=[]; out=Path(out); out.mkdir(parents=True,exist_ok=True)
    png=out/PREVIEW_FILE
    png.unlink(missing_ok=True)
    valid=[]
    for url in URLS:
        try:
            raw=fetcher(url)
            series=parse_table(raw)
            changes=differences(series,state.get('hbm_share_actuals') or {})
            valid.append((url,series,changes,publisher_notes(raw,series)))
        except Exception as exc:
            detail=('HTTP '+str(exc.code) if isinstance(exc,urllib.error.HTTPError)
                    else str(exc)[:120] if isinstance(exc,ValueError) else '')
            errors.append({'source':url,'reason':type(exc).__name__,'detail':detail})
    if not valid:
        return {'status':'source_or_render_held','errors':errors}
    latest=max(x[2]['latest'] for x in valid)
    current=[x for x in valid if x[2]['latest']==latest]
    url,series,changes,_=current[0]
    if any(x[1]!=series for x in current[1:]):
        return {'status':'source_or_render_held','errors':errors+[{'reason':'publisher_edition_conflict'}]}
    checked=datetime.now(ZoneInfo('Asia/Seoul')).isoformat(timespec='seconds')
    report={'source':url,'sources':[x[0] for x in current],'latest':latest,'errors':errors,'checked_at_kst':checked}
    if not changes['new_latest'] and not changes['revisions']:
        return dict(report,status='verified_no_new_change')
    notes=list(dict.fromkeys(n for x in current for n in x[3]))
    if not notes:
        notes=['발행사 정성 해설은 이번 조회에서 별도 확인되지 않았습니다.']
    notes.append('시장점유율 변화는 매출 구성 변화입니다. 실제 절대 매출·단가·출하량·이익률은 별도로 확인합니다.')
    try:
        blob=render(series,changes,'출처: Counterpoint Research 분기별 HBM 매출 점유율 원표',notes)
        validate_png(blob)
        png.write_bytes(blob)
    except Exception as exc:
        return dict(report,status='source_or_render_held',errors=errors+[{'reason':type(exc).__name__,'detail':str(exc)[:100] if isinstance(exc,ValueError) else ''}])
    return dict(report,status='verified_preview_not_delivered',series=series,changes=changes,notes=notes,png_sha256=hashlib.sha256(blob).hexdigest())


def validate_png(blob):
    from PIL import Image
    if not isinstance(blob,bytes) or len(blob)>9_500_000:
        raise ValueError('invalid_png_size')
    with Image.open(io.BytesIO(blob)) as im:
        w,h=im.size
        if im.format!='PNG' or w!=1080 or not 1400<=h<=6000 or w+h>10000 or max(w,h)>20*min(w,h):
            raise ValueError('invalid_png_dimensions')
        im.verify()


def _page_bytes(page):
    if page.get('kind')!=PAGE_KIND or page.get('source') not in URLS:
        raise ValueError('invalid_samsung_share_page')
    series=validate_series(page['series'])
    if page['changes']['latest']!=list(series)[-1]:
        raise ValueError('latest_period_mismatch')
    return render(series,page['changes'],'출처: Counterpoint Research 분기별 HBM 매출 점유율 원표',page['notes'],delivery=True)


def render_delivery_page(page):
    blob=_page_bytes(page)
    validate_png(blob)
    if hashlib.sha256(blob).hexdigest()!=page.get('png_sha256'):
        raise ValueError('immutable_samsung_png_hash_mismatch')
    return blob


def delivery_caption(page):
    q=page['changes']['latest']
    values=page['series'][q]
    kind='신규 분기' if page['changes']['new_latest'] else '과거 발표치 정정'
    if page['changes']['new_latest'] and page['changes']['revisions']:
        kind+=' 및 과거 정정'
    return (f'<b>삼성·SK하이닉스·마이크론 HBM 매출 점유율 | {kind}</b>\n'
            f'{q}: SK하이닉스 {values["skhynix"]:g}% · 삼성전자 {values["samsung"]:g}% · 마이크론 {values["micron"]:g}%\n'
            f'조사기관 추정치 / 출하량 기준과 구분\n'
            f'조회: {html.escape(page["checked_at_kst"])}\n'
            f'<a href="{html.escape(page["source"],quote=True)}">분기별 공식 원표</a>')


def _is_counterpoint_actual(key):
    return key.startswith('counterpoint|sales|')


def prepare_delivery(report, before, candidate, out):
    """Restore durable Counterpoint actuals before adding an immutable page.
    Candidate is only a proposal; the shared journal promotes it after ACK.
    """
    durable=before.get('hbm_share_actuals') or {}
    candidate_actuals=candidate.get('hbm_share_actuals') or {}
    candidate['hbm_share_actuals']={k:copy.deepcopy(v) for k,v in candidate_actuals.items() if not _is_counterpoint_actual(k)}
    candidate['hbm_share_actuals'].update({k:copy.deepcopy(v) for k,v in durable.items() if _is_counterpoint_actual(k)})
    output=Path(out)/DELIVERY_FILE
    output.unlink(missing_ok=True)
    if report.get('status')!='verified_preview_not_delivered':
        return []
    series=validate_series(report['series'])
    changes=differences(series,durable)
    if changes!=report['changes'] or not (changes['new_latest'] or changes['revisions']):
        raise ValueError('samsung_share_baseline_mismatch')
    page={'kind':PAGE_KIND,'series':series,'changes':changes,'source':report['source'],
          'sources':report.get('sources',[]),'notes':report['notes'],'checked_at_kst':report['checked_at_kst']}
    blob=_page_bytes(page)
    validate_png(blob)
    page['png_sha256']=hashlib.sha256(blob).hexdigest()
    output.write_bytes(blob)
    # Record the entire displayed comparison window as observed baseline,
    # retaining prior records and explicit revisions. No unseen older periods.
    for q,row in list(series.items())[-6:]:
        key='counterpoint|sales|'+q
        old=durable.get(key) or {}
        if old and old.get('values')==row:
            continue
        rec={'values':row,'source':'Counterpoint Research quarterly HBM revenue share',
             'observed_at':page['checked_at_kst'],'direct_link':page['source']}
        if old:
            rec['revision_history']=copy.deepcopy(old.get('revision_history') or [])+[{
                k:copy.deepcopy(old[k]) for k in ('values','source','observed_at','direct_link') if k in old}]
        candidate['hbm_share_actuals'][key]=rec
    for q,rev in changes['revisions'].items():
        if q not in list(series)[-6:]:
            key='counterpoint|sales|'+q
            old=durable[key]
            candidate['hbm_share_actuals'][key]={'values':rev['after'],'source':'Counterpoint Research quarterly HBM revenue share',
                'observed_at':page['checked_at_kst'],'direct_link':page['source'],
                'revision_history':copy.deepcopy(old.get('revision_history') or [])+[{
                    k:copy.deepcopy(old[k]) for k in ('values','source','observed_at','direct_link') if k in old}]}
    return [page]
