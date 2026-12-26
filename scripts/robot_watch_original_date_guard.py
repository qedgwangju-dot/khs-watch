"""ROBOTIS-only original-publication gate. No external paid services.
RSS is discovery, not article publication or event time. Existing specialized
event/primary-source lanes retain their established evidence and keys.
"""
from __future__ import annotations
import datetime as dt
import difflib
import hashlib
import html
import ipaddress
import json
import re
import socket
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urlparse, urljoin
import robot_watch_dec05_integrity as legacy
import robot_watch_receipt_history as receipts

KST=dt.timezone(dt.timedelta(hours=9))
MAX_FETCH=12
MAX_PENDING=120
MAX_HTML=1_500_000
ARTICLE_TYPES={"article","newsarticle","blogposting","reportagenewsarticle","analysisnewsarticle"}
def day(value):
    try:
        return dt.datetime.fromisoformat(str(value).strip().replace("Z","+00:00")).date()
    except (ValueError,TypeError,AttributeError):
        return None

def norm(s):
    return legacy._compact(s)

def headline_match(expected,actual):
    a,b=norm(expected),norm(actual)
    return bool(a and b and (a==b or (min(len(a),len(b))>=14 and
        (a in b or b in a or difflib.SequenceMatcher(None,a,b).ratio()>=0.82))))

class ArticleMetadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.titles=[];self.published=[];self.modified=[];self.nodes=[]
        self.capture=None;self.buf=[];self.canonical=""
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);k=(a.get("property") or a.get("itemprop") or a.get("name") or "").lower()
        v=a.get("content") or a.get("datetime") or ""
        if tag in {"meta","time"}:
            if k in {"og:title","headline"} and v:self.titles.append(v)
            if k in {"article:published_time","datepublished"} and v:self.published.append(v)
            if k in {"article:modified_time","datemodified"} and v:self.modified.append(v)
        if tag=="link" and "canonical" in (a.get("rel") or "").lower().split():self.canonical=a.get("href") or ""
        if tag in {"h1","title"} or (tag=="script" and (a.get("type") or "").lower()=="application/ld+json"):
            self.capture=tag;self.buf=[]
    def handle_data(self,data):
        if self.capture:self.buf.append(data)
    def handle_endtag(self,tag):
        if self.capture!=tag:return
        content=" ".join(self.buf)
        if tag=="script":
            try:self.nodes.append(json.loads(content))
            except (ValueError,TypeError):pass
        else:self.titles.append(content)
        self.capture=None;self.buf=[]

def articles(node):
    if isinstance(node,list):
        for x in node:yield from articles(x)
    elif isinstance(node,dict):
        t=node.get("@type",[])
        if isinstance(t,str):t=[t]
        if any(str(x).lower().split("/")[-1] in ARTICLE_TYPES for x in t):yield node
        for k in ("@graph","mainEntity","mainEntityOfPage"):
            if k in node:yield from articles(node[k])

def parse_metadata(raw,title):
    p=ArticleMetadata();p.feed(raw)
    valid=[n for x in p.nodes for n in articles(x) if headline_match(title,n.get("headline") or n.get("name") or "")]
    # Ignore related-story dates, unrelated JSON-LD and page-level dates
    # without an independently matching article heading.
    pub=[day(n.get("datePublished")) for n in valid]
    mod=[day(n.get("dateModified")) for n in valid]
    if any(headline_match(title,t) for t in p.titles):
        pub.extend(day(x) for x in p.published)
        mod.extend(day(x) for x in p.modified)
    pub={x for x in pub if x};mod={x for x in mod if x}
    if len(pub)!=1 or len(mod)>1:return None
    published=next(iter(pub));modified=next(iter(mod),None)
    if modified and modified<published:return None
    return {"original_date":published.isoformat(),
            "modified_date":modified.isoformat() if modified else "",
            "canonical":p.canonical}

def hostname(url):
    try:return (urlparse(url).hostname or "").lower().rstrip(".")
    except ValueError:return ""
def publisher_root(host):
    for prefix in ("www.","m.","mobile.","amp."):
        if host.startswith(prefix):return host[len(prefix):]
    return host
def allowed(url,source):
    try:
        u=urlparse(url);h=hostname(url)
        if u.scheme!="https" or u.username or u.password or u.port not in {None,443}:return False
        if not h or "." not in h:return False
        if h!="news.google.com" and publisher_root(h)!=publisher_root(source):return False
        if h.endswith((".local",".internal",".localhost",".test")):return False
        try:ipaddress.ip_address(h);return False
        except ValueError:pass
        return True
    except ValueError:return False

def require_public_dns(url):
    h=hostname(url)
    infos=socket.getaddrinfo(h,443,type=socket.SOCK_STREAM)
    if not infos or any(not ipaddress.ip_address(x[4][0]).is_global for x in infos):
        raise ValueError("non-public DNS target")

class SafeRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections=3
    def __init__(self,source):self.source=source
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not allowed(newurl,self.source):raise ValueError("unverified publisher redirect")
        require_public_dns(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

class FeedLinks(HTMLParser):
    def __init__(self):super().__init__();self.links=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="link" and "alternate" in (a.get("rel") or "").lower().split() and (a.get("type") or "").lower() in {"application/rss+xml","application/atom+xml"}:
            if a.get("href"):self.links.append(a["href"])

def _public_read(url,source,accept):
    if not allowed(url,source):raise ValueError("publisher host mismatch")
    require_public_dns(url)
    opener=urllib.request.build_opener(SafeRedirect(source))
    req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0","Accept":accept})
    with opener.open(req,timeout=4) as r:
        final=r.geturl()
        if not allowed(final,source) or hostname(final)=="news.google.com":raise ValueError("original publisher not resolved")
        raw=r.read(MAX_HTML+1)
        if len(raw)>MAX_HTML:raise ValueError("public document too large")
        return final,raw,r.headers.get_content_charset() or "utf-8"

def discover_publisher_article(item,source):
    """One public, advertised RSS/Atom alternative; title must match."""
    import xml.etree.ElementTree as ET
    home=item.get("source_url")
    if not home:return None
    try:
        final,raw,charset=_public_read(home,source,"text/html")
        parser=FeedLinks();parser.feed(raw.decode(charset,errors="replace"))
        for feed in parser.links[:1]:
            url=urljoin(final,feed)
            if not allowed(url,source):continue
            _,raw,_=_public_read(url,source,"application/rss+xml,application/atom+xml,application/xml")
            root=ET.fromstring(raw)
            for node in root.findall("./channel/item")[:50]+root.findall("{http://www.w3.org/2005/Atom}entry")[:50]:
                t=node.findtext("title") or node.findtext("{http://www.w3.org/2005/Atom}title") or ""
                if not headline_match(legacy._title(item),t):continue
                link=node.findtext("link")
                if not link:
                    n=node.find("{http://www.w3.org/2005/Atom}link")
                    link=n.get("href") if n is not None else ""
                if link and allowed(link,source):return link
    except (OSError,ValueError,LookupError,TimeoutError,ET.ParseError):pass
    return None

def verify(item):
    source=hostname(item.get("source_url",""))
    if not source or source=="news.google.com":return None
    urls=[item.get(k) for k in ("original_url","canonical_url","link")]
    attempted=set()
    def read(url):
        if not url or url in attempted or not allowed(url,source):return None
        attempted.add(url)
        try:
            final,raw,charset=_public_read(url,source,"text/html,application/xhtml+xml")
            meta=parse_metadata(raw.decode(charset,errors="replace"),legacy._title(item))
            if not meta:return None
            canonical=urljoin(final,meta.pop("canonical") or final)
            if not allowed(canonical,source) or hostname(canonical)=="news.google.com":canonical=final
            return dict(meta,original_url=canonical)
        except (OSError,ValueError,LookupError,TimeoutError):return None
    for url in urls:
        meta=read(url)
        if meta:return meta
    return read(discover_publisher_article(item,source))

def digest(text):return hashlib.sha256(text.encode()).hexdigest()
def generic(item):
    # Recognize existing generic fallback keys, not semantic/verified lanes.
    title=re.sub(r"\s+-\s+[^-]+$","",str(item.get("title","")).lower()).strip()
    old=digest(title+"|"+str(item.get("source","")).lower())
    published=legacy._day(item)
    aliases={old}
    if published:
        aliases.add(digest("robot|dated-exact-headline-v1|"+str(item.get("group",""))+"|"+published.isoformat()+"|"+norm(legacy._title(item))))
    return item.get("key") in aliases and not any(item.get(k) for k in
        ("direct_primary","direct_recovery","cp_kind","x_status_id","published_precision","user_supplied_publication"))

def rss(item):return hostname(item.get("link",""))=="news.google.com" and bool(item.get("source_url"))
def fingerprint(item):
    return digest(norm(legacy._title(item))+"|"+norm(item.get("source")))
def original_identity(meta):
    u=urlparse(str(meta.get("original_url") or ""))
    # Retain meaningful query strings such as article IDs; ignore fragment only.
    return u._replace(fragment="").geturl()
def classify(item,meta,now,history):
    reviewed,family=receipts.reviewed_decision(item,history,meta)
    if family:return reviewed
    if not rss(item) or item.get("direct_recovery") or item.get("user_supplied_publication") or item.get("cp_kind")=="reviewed":return "pass_existing"
    cutoff=now.astimezone(KST).date()-dt.timedelta(days=4)
    if meta:
        pub=day(meta.get("original_date"));mod=day(meta.get("modified_date"))
        if not pub or pub>now.astimezone(KST).date():return "hold_invalid_date" if generic(item) else "pass_existing"
        if pub<cutoff:
            if mod and mod>=cutoff:return "hold_old_modified"
            return "block_verified_old"
        for h in history:
            if h.get("original_url") and original_identity(h)==original_identity(meta) and h.get("original_date")==meta["original_date"]:
                if mod and mod> (day(h.get("modified_date")) or pub):return "hold_updated_original"
                return "block_confirmed_original"
        if reviewed:return reviewed
        return "pass_verified_publication"
    if reviewed.startswith("hold_"):return reviewed
    if reviewed=="block_confirmed_article_identity":return reviewed
    if generic(item):
        return "hold_repeated_unverified" if any(fingerprint(h)==fingerprint(item) for h in history) else "hold_unverified_publication"
    return "pass_existing_specialized"

class Gate:
    def __init__(self,base,state,verify_fn=verify):
        self.base=base;self.previous=base.select_diverse;self.verify=verify_fn
        self.history=receipts.merge_history(state)
        self.accepted={}
        self.expired=list(state.get("freshness_expired") or [])
        self.pending={};self.audit={};self.meta={};self.count=0
        self.old=state.get("freshness_pending") or []
    def decide(self,x):
        k=x.get("key")
        if k in self.audit:return self.audit[k]["decision"]
        meta=None
        known,family=receipts.reviewed_decision(x,self.history)
        if not family and rss(x) and not (x.get("direct_recovery") or x.get("user_supplied_publication") or x.get("cp_kind")=="reviewed") and self.count<MAX_FETCH:
            self.count+=1;meta=self.verify(x)
        decision=classify(x,meta,self.base.NOW,self.history)
        if decision.startswith("pass_") and meta:
            identity=receipts.canonical_url(meta.get("original_url"))
            previous=self.accepted.get(identity)
            if identity and previous and previous!=k:
                decision="block_same_article_in_run"
            elif identity:self.accepted[identity]=k
        self.audit[k]={"key":k,"title":x.get("title"),"rss_published":x.get("published"),
                       "decision":decision,"metadata":meta}
        if meta:self.meta[k]=meta
        if decision.startswith("hold_"):
            self.pending[k]={"item":{k:v for k,v in x.items() if k in
                ("title","source","source_url","link","description","published","key","group","score","original_url","canonical_url")},
                "reason":decision}
        return decision
    def select(self,items,seen,force,limit):
        pool=list(items);present={x.get("key") for x in pool}
        cutoff=self.base.NOW-dt.timedelta(days=4)
        for row in self.old:
            x=dict(row.get("item") or {})
            try:
                pub=dt.datetime.fromisoformat(str(x.get("published")).replace("Z","+00:00"))
                if pub.tzinfo is None or pub<cutoff or pub>self.base.NOW+dt.timedelta(minutes=10):continue
                x["group"]=self.base.topic_group(" ".join(str(x.get(f) or "") for f in ("title","description","source")))
                x["key"]=self.base.key(x);x["score"]=self.base.score(x)
                if x.get("group") and x["score"]>=11 and x["key"] not in seen and x["key"] not in present:
                    pool.append(x);present.add(x["key"])
            except (ValueError,TypeError,KeyError):continue
        pool.sort(key=lambda x:(x.get("score",0),x.get("published") or ""),reverse=True)
        # Re-rank after filtering so a held candidate does not swallow another
        # existing lane's alert slot. Bound metadata HTTP requests.
        for _ in range(3):
            picked=self.previous(pool,seen,force,limit)
            rejected={x["key"] for x in picked if not self.decide(x).startswith("pass_")}
            if not rejected:return picked
            pool=[x for x in pool if x.get("key") not in rejected]
        picked=self.previous(pool,seen,force,limit)
        return [x for x in picked if self.decide(x).startswith("pass_")]
    def finalize(self):
        p=self.base.PENDING_PATH
        if not p.exists():return
        state=json.loads(p.read_text())
        selected=set(state.get("last_selected") or [])
        for x in state.get("last_selected_events",[]):
            if x.get("key") in selected and x.get("key") in self.meta:x.update(self.meta[x["key"]])
        # Retain previous pending rows that did not receive a new decision
        # (e.g. alert cap). Never mark them delivered.
        for row in self.old:
            x=row.get("item") or {};k=x.get("key")
            pub=day(x.get("published"))
            if k and k not in self.audit and k not in selected and pub and pub>=self.base.NOW.date()-dt.timedelta(days=4):
                self.pending.setdefault(k,row)
            elif k and k not in self.audit and k not in selected:
                self.expired.append({"item":x,"reason":row.get("reason"),"status":"expired_unverified_not_sent","checked_at":self.base.NOW.isoformat()})
        # Report metadata as publication evidence, never as an event date.
        # Preserve original mapped links and existing source grades.
        from robot_watch_delivery import _ARTICLE
        alert=self.base.ALERT_PATH
        if alert.exists():
            rendered=alert.read_text();matches=list(_ARTICLE.finditer(rendered))
            if matches:
                parts=[rendered[:matches[0].start()]]
                by_link={x.get("link"):x for x in state.get("last_selected_events",[])}
                for i,m in enumerate(matches):
                    end=matches[i+1].start() if i+1<len(matches) else len(rendered)
                    block=rendered[m.start():end]
                    links=[html.unescape(u) for u in re.findall(r'''href=["']([^"']+)["']''',block)]
                    row=next((by_link[u] for u in links if u in by_link),None)
                    if row and row.get("key") in self.meta:
                        md=self.meta[row["key"]]
                        note=" · 원문 최초 게시일 "+md["original_date"]+"(사건일 별도 확인)"
                        block=re.sub(r"(?m)^<b>확인</b>[^\n]*",lambda x:x.group(0)+html.escape(note),block,count=1)
                    parts.append(block)
                alert.write_text("".join(parts))
        state["freshness_pending"]=[v for k,v in self.pending.items() if k not in selected][:MAX_PENDING]
        state["freshness_expired"]=list({(r.get("item") or {}).get("key"):r for r in self.expired}.values())[-MAX_PENDING:]
        state["operational_coverage"]={"source_outcome":(state.get("source_health") or {}).get("outcome"),"verification_pending":len(state["freshness_pending"]),"expired_unverified":len(state["freshness_expired"])}
        p.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n")
        audit={"checked_at":self.base.NOW.isoformat(),"metadata_fetches":self.count,
               "decisions":list(self.audit.values()),"pending":len(state["freshness_pending"]),"receipt_history":len(self.history),"expired_unverified":len(state["freshness_expired"])}
        (self.base.OUT_DIR/"robotis_physical_ai_watch_freshness.json").write_text(json.dumps(audit,ensure_ascii=False,indent=2)+"\n")
        print("ROBOTIS original-date audit: checked="+str(len(self.audit))+" pending="+str(audit["pending"])+
              " blocked="+str(sum(x["decision"].startswith("block_") for x in self.audit.values()))+" receipt_history="+str(len(self.history))+" expired_unverified="+str(len(state["freshness_expired"])),flush=True)
def install(base,state):
    gate=Gate(base,state);base.select_diverse=gate.select
    previous_query=base.query_news
    def query(q):
        try:return previous_query(q)
        except Exception:
            # A public query identifier and its public text are enough to
            # trace an unresolved feed; never log request headers or tokens.
            print("ROBOTIS unresolved public query "+digest(str(q))[:12]+": "+str(q).replace("\n"," ")[:220],flush=True)
            raise
    base.query_news=query
    return gate
