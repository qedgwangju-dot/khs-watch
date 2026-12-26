"""Receipt-backed dedup for this ROBOTIS watcher only.
A historical delivery receipt is not proof that its content was correct.
Use exact article identity and narrowly reviewed event aliases; do not collapse
a new contract, new quantity, completed deployment, or revised schedule merely
because the companies are the same. No new seen keys are created here.
"""
from __future__ import annotations
import datetime as dt
import json
import re
from pathlib import Path
from urllib.parse import urlparse,parse_qs
import robot_watch_dec05_integrity as legacy

SEED=Path(__file__).resolve().parents[1]/"data"/"robotis_physical_ai_confirmed_article_seed.json"
KST=dt.timezone(dt.timedelta(hours=9))
FAMILIES={
    "sdi_2025_lfp_contract":("2025-12-10","https://www.samsungsdi.co.kr/sdi-now/sdi-news/4641.html"),
    "lg_2025_ces_preview":("2025-12-26","https://www.lge.co.kr/story/newsroom/234876"),
    "sk_glovis_mou":("2026-12-21","https://www.hyundaimotorgroup.co.kr/ko/news/hyundai-glovis-sk-on-north-america-battery-supply-chain"),
    "figure_loop_release":("2026-12-22","https://www.figure.ai/news/introducing-the-loop-real-world-reinforcement-learning-at-fleet-scale"),
    "lg_datafactory_target":("2026-12-23","https://view.asiae.co.kr/article/2026122318454821054"),
    "sk_neovolta_pack":("2026-12-18","https://neovolta.com/blog/neovolta-signs-9-gwh-battery-pack-supply-agreement-with-sk-on"),
    "lg_stock_recap":("2026-07-05","https://kind.krx.co.kr/external/2026/07/07/000689/20260706001849/91370.htm"),
}
# These predicates intentionally require a reviewed event's product/quantity/
# phase. Similar parties alone are insufficient.
CHANGE=re.compile(
    r"재협상|협상\s*재개|추가\s*(?:수주|발주|계약|공급\s*요청|투입)|신규\s*(?:계약|수주|고객|발주)|"
    r"본계약|유상\s*(?:계약|공급)|물량\s*(?:증액|감액|확대|변경)|(?:물류|운송|공급|구매|납품)\s*계약\s*(?:체결|확정|서명)|"
    r"(?:일정|금액|단가|목표|물량|계약기간|납기).{0,16}(?:상향|하향|증액|감액|변경|지연|취소|해지)|"
    r"첫\s*(?:출하|납품|운송)|초도\s*(?:출하|납품|운송)|(?:양산|가동|출하|납품|배치|투입|운송|물류\s*운영|서비스)\s*(?:개시|완료|시작|실현)|"
    r"additional\s+(?:order|contract|shipment|robots)|new\s+customer|first\s+shipment|"
    r"revised\s+(?:schedule|target)|deployment\s+completed|production\s+started|cancelled",
    re.I)
def seed_rows():
    obj=json.loads(SEED.read_text(encoding="utf-8"))
    rows=obj.get("rows")
    if not isinstance(rows,list):raise ValueError("ROBOTIS receipt seed invalid")
    out={}
    for x in rows:
        if not isinstance(x,dict) or not re.fullmatch(r"[0-9a-f]{64}",str(x.get("key") or "")) or not isinstance(x.get("receipt_run_id"),int) or not re.fullmatch(r"[0-9a-f]{40}",str(x.get("state_commit") or "")) or not x.get("title") or not x.get("link"):
            raise ValueError("ROBOTIS receipt seed row invalid")
        out[x["key"]]=x
    return list(out.values())

def merge_history(state):
    history={x["key"]:dict(x) for x in seed_rows()}
    for x in state.get("verified_article_history") or []:
        if isinstance(x,dict) and x.get("key"):
            history[x["key"]]=dict(history.get(x["key"],{}),**x)
    d=state.get("last_delivery") or {}
    if d.get("recipient_verified") is True:
        keys=set(d.get("confirmed_event_keys") or [])
        for x in state.get("last_selected_events") or []:
            if x.get("key") in keys:history[x["key"]]={**history.get(x["key"],{}),**x,"receipt_run_id":d.get("run_id")}
    return list(history.values())

def canonical_url(url):
    try:
        u=urlparse(str(url or ""));h=(u.hostname or "").lower()
        if not h:return ""
        if h=="news.google.com" and re.match(r"/(?:rss/)?articles/",u.path):
            return "google-news:"+u.path.rsplit("/",1)[-1]
        if h in {"x.com","twitter.com","www.x.com","www.twitter.com"}:
            m=re.search(r"/status/(\d+)(?:/|$)",u.path)
            if m:return "x-status:"+m.group(1)
        if h in {"auto.danawa.com","mauto.danawa.com","www.auto.danawa.com"}:
            n=parse_qs(u.query).get("no",[])
            if n and n[0].isdigit():return "danawa-article:"+n[0]
        # Preserve query parameters identifying articles. Only remove known
        # tracking parameters, not arbitrary numeric parameters.
        q=[(k,v) for k,vals in parse_qs(u.query,keep_blank_values=True).items() if not (k.lower().startswith("utm_") or k.lower() in {"fbclid","gclid"}) for v in vals]
        from urllib.parse import urlencode
        return h.removeprefix("www.")+u.path.rstrip("/")+(("?"+urlencode(sorted(q))) if q else "")
    except (ValueError,TypeError):return ""
def urls(row):
    return {v for k in ("link","original_url","canonical_url") if (v:=canonical_url(row.get(k)))}
def _title(row):return legacy._title(row)
def same_article(a,b):
    return bool(urls(a)&urls(b)) and legacy._compact(_title(a))==legacy._compact(_title(b))
def _same_known_title(row,title):
    return legacy._compact(_title(row))==legacy._compact(title)
def _body_change(row):
    if legacy._redundant(row):return False
    title=_title(row)
    for k in ("description","summary","article_text","body","content"):
        value=legacy._plain(row.get(k))
        if legacy._compact(value) in {"",legacy._compact(title),legacy._compact(title+" "+str(row.get("source") or ""))}:continue
        # The full baseline report can contain a generic change term. Treat
        # explicit new claims conservatively as eligible for further review.
        if CHANGE.search(value):return True
    return False

def family(row, historical=False):
    t=_title(row);c=legacy._compact(t)
    linkset=urls(row)
    if not historical and _body_change(row):return ""
    if _same_known_title(row,"삼성SDI, 2조 원대 미국 ESS 시장 진출... 전기차 배터리 라인 LFP 전환") or "danawa-article:5945369" in linkset or "samsungsdi.co.kr/sdi-now/sdi-news/4641.html" in linkset:
        return "sdi_2025_lfp_contract"
    if "danawa-article:5944310" in linkset or ("ces2026" in c and ("클로이드" in c or "cloid" in c) and re.search(r"공개|선보|preview|unveil",t,re.I) and not CHANGE.search(t)):
        return "lg_2025_ces_preview"
    # Exact stock article reviewed: it repeats July 2026 contract and adds
    # intraday share price; this does not include the Dec 21 PoC metrics.
    if _same_known_title(row,"LG전자 16만8100원 강보합…LG전자·엔비디아 로봇 학습 거점 추진") and row.get("source")=="잡포스트":
        return "lg_stock_recap"
    if "x-status:2135405574384984472" in linkset or canonical_url(FAMILIES["figure_loop_release"][1]) in linkset:
        return "figure_loop_release"
    if ("theloop" in c or "더루프" in c) and re.search(r"Figure|피겨|피규어",t,re.I) and re.search(r"400\s*(?:대|robots?)|400대",t,re.I) and re.search(r"공개|introduc|unveil|연구시설",t,re.I) and not CHANGE.search(t) and not re.search(r"\d+(?:\.\d+)?\s*%|성공률|success\s*rate|새로운\s*작업",t,re.I):
        return "figure_loop_release"
    if re.search(r"SK\s*온|SK\s*On",t,re.I) and re.search(r"현대\s*글로비스|Hyundai\s*Glovis",t,re.I) and re.search(r"북미|미국|美|North America|U\.?S\.?",t,re.I) and re.search(r"물류|공급망|운송|logistics|supply\s*chain",t,re.I) and not CHANGE.search(t):
        # A vague future collaboration article outside the known reporting
        # interval needs original-date evidence, not a permanent blanket alias.
        d=legacy._day(row)
        if d and dt.date(2026,12,21)<=d<=dt.date(2026,12,31) and not re.search(r"\d[\d,.]*\s*(?:억원|조원|GWh|MW|대\b|%)",t,re.I):return "sk_glovis_mou"
    if re.search(r"LG\s*전자",t,re.I) and re.search(r"데이터\s*팩토리|data\s*factory",t,re.I) and re.search(r"(?<!\d)1,?000\s*대|(?<!\d)천\s*대",t) and not CHANGE.search(t):
        d=legacy._day(row)
        if d and dt.date(2026,12,23)<=d<=dt.date(2026,12,31) and not re.search(r"\d[\d,.]*\s*(?:억원|조원|GWh|시간|%)|\d\s*만\s*시간|실제\s*(?:가동|투입|배치)",t,re.I) and (historical or re.search(r"늘린다|늘릴|늘려|계획|예정|목표|수용|배치한다|투입한다|예고",t)):
            return "lg_datafactory_target"
    if re.search(r"SK\s*온|SK\s*On|SK\s*Battery\s*America",t,re.I) and re.search(r"네오볼타|NeoVolta",t,re.I) and re.search(r"(?<!\d)9\s*GWh",t,re.I) and re.search(r"팩|pack",t,re.I) and re.search(r"본계약|구매계약|공급계약|agreement",t,re.I):
        d=legacy._day(row)
        if d and dt.date(2026,12,18)<=d<=dt.date(2026,12,31) and not re.search(r"추가|변경|증액|감액|취소|해지|첫\s*납품|첫\s*출하",t):
            return "sk_neovolta_pack"
    return ""

def reviewed_decision(row,history,meta=None):
    f=family(row)
    if f in {"sdi_2025_lfp_contract","lg_2025_ces_preview","lg_stock_recap"}:
        return "block_reviewed_old_or_recap",f
    if f and any(family(h,historical=True)==f for h in history):
        # The event family has at least one real confirmed delivery.
        return "block_confirmed_event_family",f
    for h in history:
        if not urls(row)&urls(h):continue
        if meta and h.get("original_url") and meta.get("original_url") and canonical_url(h["original_url"])!=canonical_url(meta["original_url"]):
            return "hold_conflicting_original_url",""
        if not same_article(row,h) or _body_change(row):
            return "hold_confirmed_article_changed",""
        if meta:
            modified=meta.get("modified_date") or ""
            previous=h.get("modified_date") or h.get("original_date") or str(h.get("published") or "")[:10]
            if modified and previous and modified>previous:return "hold_confirmed_article_changed",""
        return "block_confirmed_article_identity",""
    return "",""

