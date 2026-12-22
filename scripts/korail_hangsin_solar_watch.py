#!/usr/bin/env python3
"""한국철도공사 행신역 20.1MW 태양광 컨소시엄 단계 변화 전용 감시.

기존 전기본·전력망 감시와 분리해 입찰/선정/출자/착공/운영 등 실질 변화만 보고한다.
기사 발견 시각·제목/언론사 재인용은 이벤트가 아니다.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote_plus, urljoin, urlsplit, urlunsplit, parse_qsl, urlencode, parse_qs

import requests
from bs4 import BeautifulSoup

try:
    from alert_timeline_dates import extract_original_dates, parse_timestamp
except ModuleNotFoundError:
    from scripts.alert_timeline_dates import extract_original_dates, parse_timestamp

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "data" / "korail_hangsin_solar_state.json"
PENDING = ROOT / "out" / "korail_hangsin_solar_pending.json"
REPORT = ROOT / "out" / "korail_hangsin_solar_alert.html"
PROJECT = "korail_goyang_hangsin_solar_20_1mw_2026"
BASELINE = datetime(2026, 11, 3, 18, 9, tzinfo=KST)
USER_AGENT = "Mozilla/5.0 (compatible; KHS-Korail-Solar-Event-Watch/1.0)"
KORAIL_PRESS = (
    "https://info.korail.com/info/selectBbsNttView.do"
    "?bbsNo=199&key=911&nttNo=27195"
)
ARTICLE = "https://www.asiatoday.co.kr/kn/view.php?key=20261103010001199"
RSS_QUERIES = (
    '"수도권철도차량정비단" "태양광" when:30d',
    '("행신역" "태양광" "한수원" OR "그린레일에너지" OR "지투파워" "코레일") when:30d',
    'site:info.korail.com ("태양광" "행신" OR "철도차량정비단" "태양광") when:30d',
)
BING_QUERY = '수도권철도차량정비단 태양광 한수원 지투파워'
OFFICIAL_HOSTS = ("info.korail.com", "korail.com", "khnp.co.kr", "kind.krx.co.kr", "dart.fss.or.kr")
LABELS = {
    "proposal_submitted": "한수원 컨소시엄 사업제안서 실제 제출",
    "preferred_selected": "한수원 컨소시엄 우선협상대상자 선정",
    "preferred_details_verified": "우선협상대상자 선정 보완 · 참여사·사업비·발전량",
    "preferred_official_confirmed": "철도공사 우선협상대상자 선정 공식 확인",
    "preferred_result_published": "우선협상자 선정 결과 공고(낙찰자 식별 필요)",
    "agreement_signed": "한국철도공사 사업협약·계약 체결",
    "spc_established": "특수목적법인 실제 설립",
    "equity_approved": "참여사 출자·이사회 승인 확정",
    "permit_approved": "발전사업·계통접속·건축 인허가 승인",
    "construction_started": "행신역 태양광 실제 착공",
    "power_connected": "계통연계·전원 인가 완료",
    "operation_started": "상업운전·전력 공급 개시",
    "deadline_changed": "한국철도공사 공모 마감일 변경",
    "size_changed": "설비용량·사업범위 정정 확정",
    "other_selected": "경쟁 컨소시엄 선정·한수원 미선정",
    "withdrawn": "참여 철회·공모 취소·사업 중단",
}
BASE_SEEN = ["site_announced", "consortium_discussion", "tender_open"]
DEFERRED = (
    "예정", "계획", "추진", "검토", "협의", "방안", "가능", "가정",
    "경우", "하면", "할 경우", "한다면", "방침", "목표", "구상", "향후",
    "앞두고", "될 경우", "선정되면", "마치면", "돌입하면", "수 있다", "준비",
)


# Direct publisher originals of the already detected 2026-12-22 selection.
# Always fetch and verify their current bodies and publication dates; never
# substitute these seed URLs for live evidence or silently mark them sent.
DIRECT_SELECTION_SOURCES = (
    "https://web3.newspim.com/news/view/20261222000495",
    "https://www3.edaily.co.kr/News/Read?mediaCodeNo=257&newsId=02935606645681144",
    "https://www.wowtv.co.kr/NewsCenter/News/Read?articleId=A202612220068",
    "https://www.todayenergy.kr/news/articleView.html?idxno=307381",
)
MEDIA = {
    "newspim.com":"뉴스핌", "edaily.co.kr":"이데일리", "wowtv.co.kr":"한국경제TV",
    "todayenergy.kr":"투데이에너지", "asiatoday.co.kr":"아시아투데이", "e2news.com":"이투뉴스",
    "knpnews.com":"전기신문", "yna.co.kr":"연합뉴스", "news1.kr":"뉴스1", "newsis.com":"뉴시스",
    "mt.co.kr":"머니투데이", "hankyung.com":"한국경제", "mk.co.kr":"매일경제", "sedaily.com":"서울경제",
    "etnews.com":"전자신문", "fnnews.com":"파이낸셜뉴스", "heraldcorp.com":"헤럴드경제",
    "g2p.co.kr":"지투파워", "khnp.co.kr":"한국수력원자력", "korail.com":"한국철도공사",
    "kind.krx.co.kr":"한국거래소", "dart.fss.or.kr":"금융감독원",
}

def source_domain(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return next((d for d in MEDIA if host == d or host.endswith("." + d)), "")

def canonical_url(value: str) -> str:
    """Unwrap Bing's public article URL, remove tracking, never render a search redirect."""
    try:
        p = urlsplit(html.unescape(str(value or "").strip()))
        host = (p.hostname or "").lower()
        if (host == "bing.com" or host.endswith(".bing.com")) and p.path.lower() == "/news/apiclick.aspx":
            p = urlsplit(parse_qs(p.query).get("url", [""])[0])
            host = (p.hostname or "").lower()
        if p.scheme not in ("http", "https") or not host or p.username or p.password or p.port not in (None, 80, 443):
            return ""
        if not source_domain(p.geturl()):
            return ""
        q = [(k,v) for k,v in parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in ("fbclid","gclid","ref","mkt")]
        path = re.sub(r";jsessionid=[^/?;]+", "", p.path, flags=re.I)
        return urlunsplit(("https", host, path, urlencode(q), ""))
    except (ValueError, TypeError):
        return ""

def resolve_original(url: str) -> str:
    direct = canonical_url(url)
    if direct:
        return direct
    try:
        p = urlsplit(str(url))
        if p.scheme == "https" and p.hostname == "news.google.com":
            from googlenewsdecoder import gnewsdecoder
            result = gnewsdecoder(url, interval=0.1)
            if isinstance(result, dict) and (result.get("status") or result.get("success")):
                return canonical_url(result.get("decoded_url",""))
    except Exception:
        pass
    return ""

def project_anchor(body: str) -> bool:
    value = re.sub(r"\s+", "", clean(body).lower())
    return any(k in value for k in ("수도권철도차량정비단","행신역","고양ktx차량기지","그린레일에너지")) and "태양광" in value

def original_stamp(markup: str) -> datetime | None:
    # Publisher-visible article date takes precedence over search/RSS dates.
    plain = " ".join(BeautifulSoup(markup,"html.parser").get_text(" ",strip=True).split())
    m = re.search(r"(?:기사\s*입력|기사\s*등록|입력|등록)\s*[:：]?\s*(20\d{2})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})\s*일?\.?\s*(오전|오후)?\s*(\d{1,2}):(\d{2})(?::(\d{2}))?",plain)
    if m:
        try:
            y,mo,d = map(int,m.group(1,2,3))
            hour,minute,second = int(m[5]),int(m[6]),int(m[7] or 0)
            if m[4]:
                hour = hour % 12 + (12 if m[4]=="오후" else 0)
            return datetime(y,mo,d,hour,minute,second,tzinfo=KST)
        except ValueError:
            pass
    return parse_timestamp(extract_original_dates(markup).get("published"))

def body_from_html(markup: str) -> tuple[str,str]:
    soup = BeautifulSoup(markup, "html.parser")
    og = soup.select_one("meta[property='og:title']")
    title = clean(og.get("content","")) if og else clean(soup.title.get_text() if soup.title else "")
    for node in soup.select("script,style,nav,header,footer,aside"):
        node.decompose()
    candidates = []
    for selector in ("#articleBody","#article_body","#article-view-content-div","#news_body","#newsBody","#articleView",".article_body",".article-body",".article_view",".article-view",".view_text",".news_body",".news-content",".bbs_view",".bbs-view","article","main","#contents"):
        for node in soup.select(selector):
            body = clean(node.get_text(" ",strip=True))
            if len(body)>=120 and project_anchor(body):
                candidates.append(body)
    paragraphs = " ".join(clean(p.get_text(" ",strip=True)) for p in soup.find_all("p") if len(p.get_text(strip=True))>=25)
    if len(paragraphs)>=120 and project_anchor(paragraphs):
        candidates.append(paragraphs)
    # Prefer an article container, not a whole navigation page. Preserve
    # complete paragraphs when site has no standard article wrapper.
    full = [x for x in candidates if len(x)>=300 and len(x)<=35000]
    return title, max(full or candidates,key=len,default="")

def selection_facts(body: str, published: datetime | None) -> dict:
    if not project_anchor(body) or "preferred_selected" not in detect_events("",body):
        return {}
    q = re.sub(r"\s+", "",body.lower()).replace("㎿","mw").replace("㎾","kw")
    if not all(k in q for k in ("지투파워","에스에너지","컨소시엄")) or not any(k in q for k in ("한국수력원자력","한수원")):
        return {}
    def val(pattern):
        m = re.search(pattern,q)
        return float(m[1]) if m else None
    cap = val(r"(?:설치용량(?:은|이)?|최대출력)(\d+(?:\.\d+)?)(?:mwp|메가와트\(mwp\))")
    if cap is None:
        cap = val(r"(\d+(?:\.\d+)?)mwp(?:급)?자가소비형")
    gen = val(r"연간(?:예상)?발전량(?:은|이)?(?:약)?(\d+(?:\.\d+)?)gwh")
    cost = val(r"(?:총투자비|총사업비|사업규모)(?:는|은|가)?(?:총)?(?:약)?(\d+(?:\.\d+)?)억원")
    equity = val(r"지분투자(?:비율)?(?:는|가)?(\d+(?:\.\d+)?)%")
    if equity is None:
        equity = val(r"(?:가운데|재원의)(\d+(?:\.\d+)?)%인약\d+(?:\.\d+)?억원을출자")
    debt = val(r"(?:타인자본|나머지)(\d+(?:\.\d+)?)%")
    months = val(r"사업협약(?:체결)?(?:이후|후)(\d+)개월(?:이내|안에)")
    years = val(r"(?:spc가|spc는|특수목적법인\(spc\)이|특수목적법인\(spc\)은)(?:이후)?(\d+)년간")
    start = ""
    if published and re.search(r"(?:내년1월|2027년1월).{0,65}(?:착수|착공)",q):
        start = str(published.year+1)+"년 1월" if "내년1월" in q else "2027년 1월"
    epc = "epc" in q and "지투파워" in q and ("수행" in q or "맡" in q)
    spc = "spc" in q and "출자" in q
    if any(x is None for x in (cap,gen,cost,equity,debt)) or abs(equity+debt-100)>0.001:
        return {}
    return {"partners":["한수원","지투파워","에스에너지"],"capacity_mwp":cap,
            "annual_gwh":gen,"investment_eok":cost,"equity_pct":equity,"debt_pct":debt,
            "completion_months":months,"operation_years":years,"start_plan":start,"epc":epc,"spc":spc}

def enrich_original(session, row: dict) -> dict | None:
    resolved = resolve_original(row.get("url",""))
    if not resolved:
        return None
    try:
        response = session.get(resolved, timeout=12, allow_redirects=True)
        response.raise_for_status()
        link = canonical_url(response.url or resolved)
        if not link:
            return None
        title,body = body_from_html(response.text)
        stamp = original_stamp(response.text)
        if not body or not project_anchor(body) or not stamp:
            return None
        now = datetime.now(KST)
        if stamp<BASELINE or stamp>now+timedelta(minutes=30) or now-stamp>timedelta(days=45):
            return None
        domain = source_domain(link)
        official = domain in ("korail.com","khnp.co.kr","g2p.co.kr","kind.krx.co.kr","dart.fss.or.kr")
        events = detect_events("",body,official)
        # An original article must itself establish a stage, not just its RSS headline.
        if not events:
            return None
        # Do not promote a stage from unrelated activities in a multi-project article.
        result = dict(row,title=title or row["title"],summary=body,url=link,
                      published=stamp,official=official,original_verified=True,
                      publisher=MEDIA[domain],source_domain=domain,body_events=sorted(events),
                      rss_published=row.get("published"))
        if "preferred_selected" in events:
            result["selection_facts"] = selection_facts(body,stamp)
        return result
    except Exception:
        return None

def verified_selection_details(rows: list[dict]) -> tuple[dict, list[dict]] | None:
    groups = {}
    for row in rows:
        f = row.get("selection_facts") or {}
        if not row.get("original_verified") or not f or not row.get("source_domain"):
            continue
        sig = json.dumps({k:f[k] for k in ("partners","capacity_mwp","annual_gwh","investment_eok","equity_pct","debt_pct")},ensure_ascii=False,sort_keys=True)
        groups.setdefault(sig,{})[row["source_domain"]] = row
    # Different publisher originals quoting the same participant release
    # are corroborating reports, NOT two independent official confirmations.
    for sources in groups.values():
        if len(sources)>=2 or any(x["source_domain"] in ("korail.com","g2p.co.kr","khnp.co.kr") for x in sources.values()):
            members = list(sources.values())
            best = max(members,key=lambda r:sum(bool(x) for x in r["selection_facts"].values()))
            return best["selection_facts"],members
    return None

def clean(value: str) -> str:
    return re.sub(r"\s+", " ", BeautifulSoup(str(value or ""), "html.parser").get_text(" ", strip=True)).strip()


def is_project(text: str) -> bool:
    s = clean(text).lower().replace(" ", "")
    direct = any(k in s for k in (
        "수도권철도차량정비단", "행신역", "고양ktx차량기지", "그린레일에너지"
    ))
    if direct and any(k in s for k in ("태양광", "발전", "그린레일")):
        return True
    return "한수원" in s and "지투파워" in s and any(k in s for k in ("철도", "코레일", "태양광"))


def is_final_statement(sentence: str, positive: tuple[str, ...]) -> bool:
    """실제 완료 문장만 통과. '선정되면/제출 예정' 형태는 제외."""
    s = clean(sentence)
    if not any(x in s for x in positive):
        return False
    if any(x in s for x in DEFERRED):
        return False
    return True


def sentences(text: str) -> list[str]:
    # 제목과 뉴스 RSS 설명을 각각 짧은 문장으로 평가해 다른 문장의 '계획'과 혼동하지 않는다.
    return [s.strip() for s in re.split(r"(?<=[.!?。])\s+|\n+", clean(text)) if s.strip()]


def detect_events(title: str, summary: str, official: bool = False) -> set[str]:
    """고유 사업의 실제 단계 전환만 감지. 공식 지위는 수집된 출처에 따라 따로 표시."""
    combined = f"{title} {summary}"
    if not is_project(combined):
        return set()
    found: set[str] = set()
    for s in [title, *sentences(summary)]:
        if not is_project(combined):
            continue
        t = clean(s).lower()
        if is_final_statement(t, ("공모 마감일 변경", "접수 마감일 변경", "접수기간 연장", "마감일 연기", "접수기한 연장", "공모 기한 연장")):
            found.add("deadline_changed")
        if is_final_statement(t, ("규모 확대 확정", "규모 축소 확정", "설비용량 변경 확정", "사업범위 변경 확정")):
            found.add("size_changed")
        if is_final_statement(t, ("한수원 컨소시엄 제안서 제출", "그린레일에너지 제안서 제출", "사업제안서를 제출했다", "사업제안서 제출 완료", "공모 신청 완료", "신청서를 제출했다")):
            found.add("proposal_submitted")
        if is_final_statement(t, ("우선협상대상자로 선정됐다", "우선협상대상자로 선정되었다", "우선협상대상자로 확정", "우선협상자에 선정", "우선협상대상자 선정 완료", "우선협상대상자 선정")):
            failed = any(x in combined for x in ("한수원 탈락", "한수원 미선정", "다른 사업자", "경쟁 컨소시엄 선정"))
            named = any(x in combined for x in ("한수원", "지투파워", "그린레일에너지", "한국수력원자력"))
            if named and not failed:
                found.add("preferred_selected")
            elif official and not failed:
                found.add("preferred_result_published")
        if is_final_statement(t, ("사업협약 체결 완료", "사업협약을 체결했다", "사업협약 체결", "부지사용계약 체결", "전력구매계약 체결")):
            found.add("agreement_signed")
        if is_final_statement(t, ("그린레일에너지 설립 완료", "그린레일에너지 설립됐다", "특수목적법인 설립 완료", "spc 설립 완료", "spc를 설립했다")):
            found.add("spc_established")
        if is_final_statement(t, ("출자 확정", "출자 의결 완료", "출자를 의결했다", "이사회 출자 승인", "이사회 의결 완료")):
            found.add("equity_approved")
        if is_final_statement(t, ("발전사업 허가 완료", "계통접속 승인", "건축허가 승인", "인허가 완료", "발전사업 허가 취득")):
            found.add("permit_approved")
        if is_final_statement(t, ("착공했다", "착공 완료", "공사에 착수했다", "착공식 개최", "본공사 착수")):
            found.add("construction_started")
        if is_final_statement(t, ("전원 인가 완료", "계통연계 완료", "계통접속 완료")):
            found.add("power_connected")
        if is_final_statement(t, ("상업운전 개시", "상업운전 시작", "상업운전 돌입", "전력공급 개시", "전력 판매 시작", "발전소 가동 개시")):
            found.add("operation_started")
        if is_final_statement(t, ("한수원 탈락 확정", "한수원 컨소시엄 탈락", "한수원 미선정 확정", "다른 사업자가 우선협상대상자로 선정")):
            found.add("other_selected")
        if is_final_statement(t, ("사업 참여 철회", "컨소시엄 참여 철회", "공모 취소 확정", "사업 중단 확정", "사업 취소 확정", "공모 유찰 확정")):
            found.add("withdrawn")
    return found


def rss_rows(xml_body: str, source: str) -> list[dict]:
    root = ET.fromstring(xml_body)
    if root.tag.split("}")[-1].lower() not in ("rss","rdf"):
        raise ET.ParseError("not an RSS feed")
    rows = []
    for item in root.iter():
        if item.tag.split("}")[-1].lower() != "item":
            continue
        obj = {c.tag.split("}")[-1].lower(): (c.text or "") for c in item}
        title, summary = clean(obj.get("title", "")), clean(obj.get("description", ""))
        url = obj.get("link", "").strip()
        if not is_project(title + " " + summary):
            continue
        raw = obj.get("pubdate", "")
        try:
            published = parsedate_to_datetime(raw)
            if published.tzinfo is None:
                published = published.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            published = None
        rows.append({"title": title, "summary": summary, "url": url, "source": source,
                     "published": published.astimezone(KST) if published else None, "official": False})
    return rows


def fetch_url(session: requests.Session, url: str, timeout: int = 15) -> requests.Response:
    last = None
    for attempt in range(2):
        try:
            r = session.get(url, timeout=timeout)
            r.raise_for_status()
            return r
        except requests.RequestException as ex:
            last = ex
            if attempt == 0:
                time.sleep(2)
    raise RuntimeError(str(last))


def official_rows(html_body: str, page_url: str) -> list[dict]:
    soup = BeautifulSoup(html_body, "html.parser")
    items = []
    for a in soup.select("a[href]"):
        title = clean(a.get_text(" ", strip=True))
        if not any(k in title for k in ("태양광", "그린레일", "행신", "철도차량정비단")):
            continue
        href = urljoin(page_url, a.get("href", ""))
        if not href.startswith("https://info.korail.com/"):
            continue
        items.append({"title": title, "summary": "", "url": href, "source": "한국철도공사 게시판",
                      "published": None, "official": True})
    return items[:40]


def collect() -> tuple[list[dict], dict]:
    sess = requests.Session()
    sess.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "ko-KR,ko;q=0.9"})
    rows = []
    errors = []
    successes = 0
    for q in RSS_QUERIES:
        url = "https://news.google.com/rss/search?q=" + quote_plus(q) + "&hl=ko&gl=KR&ceid=KR:ko"
        try:
            rows.extend(rss_rows(fetch_url(sess, url).text, "Google 뉴스 RSS"))
            successes += 1
        except (RuntimeError, ET.ParseError) as ex:
            errors.append("Google 뉴스 수집: " + str(ex)[:130])
    try:
        url = "https://www.bing.com/news/search?q=" + quote_plus(BING_QUERY) + "&format=RSS"
        rows.extend(rss_rows(fetch_url(sess, url).text, "Bing 뉴스 RSS"))
        successes += 1
    except (RuntimeError, ET.ParseError) as ex:
        errors.append("Bing 뉴스 수집: " + str(ex)[:130])
    for page in (
        "https://info.korail.com/info/selectBbsNttList.do?bbsNo=199&key=911",
        "https://info.korail.com/info/selectBbsNttList.do?bbsNo=200&key=910",
    ):
        try:
            rows.extend(official_rows(fetch_url(sess, page).text, page))
            successes += 1
        except RuntimeError as ex:
            errors.append("철도공사 게시판: " + str(ex)[:130])
    # 고정 보도자료는 기존 8월 '사업 계획' 증거로만 확인한다. 이 문서가 성공해도
    # 현재 조달시장 감시의 성공으로 오인하지 않도록 successes에는 넣지 않는다.
    try:
        fetch_url(sess, KORAIL_PRESS)
    except RuntimeError as ex:
        errors.append("철도공사 기존 공식자료: " + str(ex)[:130])
    # Date-bounded direct recovery of today's actual published documents.
    # After the original 45-day window these are not polled forever.
    if datetime(2026,12,22,tzinfo=KST) <= datetime.now(KST) <= datetime(2026,12,22,tzinfo=KST)+timedelta(days=45):
        rows = [{"title":"수도권철도차량정비단 태양광 우선협상대상자 선정","summary":"",
                 "url":u,"source":"직접 원문 후보","published":None,"official":False}
                for u in DIRECT_SELECTION_SOURCES] + rows
    verified = []
    seen_urls = set()
    candidates = 0
    for row in rows:
        if row.get("published") and datetime.now(KST)-row["published"]>timedelta(days=45):
            continue
        if not detect_events(row.get("title",""),row.get("summary",""),bool(row.get("official"))) and not (row.get("official") and project_anchor(row.get("title",""))):
            continue
        identity = canonical_url(row.get("url","")) or row.get("url","")
        if not identity or identity in seen_urls:
            continue
        seen_urls.add(identity)
        candidates += 1
        if candidates>18:
            errors.append("원문 후보 상한 도달: 일부 미검증")
            break
        verified_row = enrich_original(sess,row)
        if verified_row:
            verified.append(verified_row)
        else:
            errors.append("후보 원문·게시일·실제 단계 검증 실패: "+str(row.get("title",""))[:90])
    unique = {r["url"]:r for r in verified}
    print("rail_solar_originals_verified=",len(unique),"candidate_count=",candidates)
    return list(unique.values()), {"live_sources_ok": successes, "errors": errors}


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def initial_state() -> dict:
    return {"project": PROJECT, "initialized": True, "seen_event_types": BASE_SEEN.copy(),
            "baseline_at_kst": BASELINE.isoformat(), "last_checked_at_kst": None, "last_message_ids": []}


def load_state() -> dict:
    if not STATE.exists():
        return initial_state()
    obj = json.loads(STATE.read_text(encoding="utf-8"))
    if obj.get("project") != PROJECT:
        raise RuntimeError("다른 사업 상태파일과 혼동되어 중단")
    obj.setdefault("seen_event_types", BASE_SEEN.copy())
    return obj


def select_events(rows: list[dict], state: dict, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(KST)
    seen = set(state.get("seen_event_types", []))
    latest: dict[str, dict] = {}
    for row in rows:
        published = row.get("published")
        if published is not None:
            if published < BASELINE or published > now + timedelta(hours=6):
                continue
            if now - published > timedelta(days=45):
                continue
        stages = row.get("body_events") if row.get("original_verified") else detect_events(row.get("title", ""), row.get("summary", ""), bool(row.get("official")))
        for stage in stages:
            if stage in seen:
                continue
            item = dict(row)
            item["event_type"] = stage
            prev = latest.get(stage)
            if prev is None or (item["official"], published or BASELINE) > (
                prev["official"], prev.get("published") or BASELINE
            ):
                latest[stage] = item
    # Preserve the delivered selection key. Recover the material omissions once,
    # and report a later award-authority confirmation without repeating the story.
    details = verified_selection_details(rows)
    if details:
        facts,members = details
        best = max(members,key=lambda r:(r["source_domain"]=="korail.com",sum(bool(x) for x in r["selection_facts"].values())))
        if "preferred_selected" in latest:
            latest["preferred_selected"].update(selection_facts=facts,verified_members=members)
        elif "preferred_selected" in seen and "preferred_details_verified" not in seen:
            latest["preferred_details_verified"] = dict(best,event_type="preferred_details_verified",selection_facts=facts,verified_members=members)
    if "preferred_selected" in seen and "preferred_official_confirmed" not in seen:
        authority = next((r for r in rows if r.get("original_verified") and r.get("source_domain")=="korail.com" and "preferred_selected" in r.get("body_events",[])),None)
        if authority:
            latest["preferred_official_confirmed"] = dict(authority,event_type="preferred_official_confirmed")
    return [latest[k] for k in LABELS if k in latest]


def source_link(row: dict) -> str:
    link=canonical_url(row.get("url",""))
    label=row.get("publisher") or MEDIA.get(source_domain(link),"원문")
    return f'<a href="{html.escape(link,quote=True)}">{html.escape(label)} 원문</a>' if link else "원문 링크 확인 불가"

def fact_lines(f: dict) -> list[str]:
    if not f:
        return []
    gen=f["annual_gwh"]; cost=f["investment_eok"]; eq=f["equity_pct"]; debt=f["debt_pct"]
    lines=[
        "■ 컨소시엄: 기존 한수원·지투파워·신한자산운용 협의안 → "+ "·".join(f["partners"])+" (현재 참여사 발표 보도; 최종 개별 지분 미확정)",
        f"■ 설치용량: 기존 계획 20.1MW → 발표 {f['capacity_mwp']:g}MWp (정격출력 표기 차이 유의)",
        f"■ 연간 예상 발전량: 25.6 → {gen:g}GWh ({gen-25.6:+.2f}GWh, {(gen/25.6-1)*100:+.2f}%)",
        f"■ 총투자비 약 {cost:g}억원: 지분투자 {eq:g}% (약 {cost*eq/100:g}억원), 타인자본 {debt:g}% (약 {cost*debt/100:g}억원) 조달 계획",
    ]
    if f.get("spc") and f.get("epc"):
        lines.append("■ 지투파워: 특수목적법인(SPC) 출자·설계조달시공(EPC) 수행 예정; 확정 공사계약액 미공개")
    if f.get("start_plan"):
        lines.append("■ "+f["start_plan"]+" SPC 발주·공사 착수 목표 (실제 착공 아님)")
    if f.get("completion_months"):
        lines.append(f"■ 사업협약 체결 후 {f['completion_months']:g}개월 이내 준공·상업운전 목표")
    if f.get("operation_years"):
        lines.append(f"■ 이후 SPC {f['operation_years']:g}년 운영 계획")
    return lines

def build_report(events: list[dict], health: dict) -> str:
    lines=["<b>[철도 태양광 · 행신역] 단계 변화</b>","공모·우선협상·계약·출자·착공·운영은 별개",""]
    for i,row in enumerate(events,1):
        kind=row["event_type"]
        domain=row.get("source_domain","")
        level=("철도공사 공식 원문" if domain=="korail.com" else
               "참여기업 공식자료·공시" if row.get("official") else
               "참여기업 발표 인용 보도 · 발주처 공식 결과 별도 확인")
        lines.extend([f"<b>{i}. {html.escape(LABELS[kind])}</b>",f"• 확인 상태: {level}"])
        if kind=="preferred_details_verified":
            lines.append("• 기존 우선협상 선정 발송의 누락된 사업 조건 보완 · 동일 선정 재발송 아님")
        lines.append("• 확인 근거: "+html.escape(row.get("title","")))
        stamp=row.get("published")
        if stamp:
            # Midnight may be a date-only source. Never fabricate an article time.
            fmt="%Y-%m-%d %H:%M KST" if stamp.hour or stamp.minute or stamp.second else "%Y-%m-%d (시각 미확인)"
            lines.append("• 원문 게시일: "+stamp.strftime(fmt))
        else:
            lines.append("• 원문 게시일: 미확인")
        members=row.get("verified_members") or [row]
        links=list(dict.fromkeys(source_link(m) for m in members))
        lines.append("• 출처: "+" · ".join(links))
        for line in fact_lines(row.get("selection_facts") or {}):
            lines.append(html.escape(line))
        lines.append("")
    lines.extend([
        "<b>기존 기준선과 다음 확인</b>",
        "• 2026-11-03 보도는 20.1MW·연 25.6GWh, 한수원 49%·지투파워 41%·신한자산운용 10%의 당시 협의안이며 현재 확정 지분이 아님.",
        "• 11월 24일 공모 마감은 당시 예정 보도; 기존 공식 발표에서 연간 25.6GWh 및 철도공사 직접 구매 방식 확인.",
        "• 우선협상 선정 ≠ 사업협약·300억원 EPC 수주·출자 확정. 사업협약, 이사회 승인, SPC 설립·납입, 실제 발주, 착공 및 전원 인가 순으로 확인.",
        "• 공고 변경·취소는 공식자료로 재확인.",
    ])
    if health.get("errors"):
        lines.append("• 원천 일부 조회·본문 검증 미완료: 이번에 확인한 자료 범위에서만 보고.")
    return "\n".join(lines)+"\n"


def set_output(key: str, value: str):
    file = os.getenv("GITHUB_OUTPUT")
    if file:
        with open(file, "a", encoding="utf-8") as out:
            out.write(f"{key}={value}\n")


def main() -> int:
    state = load_state()
    previous_check = parse_timestamp(state.get("last_checked_at_kst"))
    if previous_check:
        gap = (datetime.now(KST)-previous_check).total_seconds()/60
        print(f"rail_solar_check_gap_minutes={gap:.1f} delayed={gap>95}")
    rows, health = collect()
    print("rail_solar_sources_ok=", health["live_sources_ok"], "relevant_rows=", len(rows))
    if health["errors"]:
        print("rail_solar_source_errors=", " | ".join(health["errors"]))
    # 모든 동적 원천이 실패하면 '신규 변화 없음'으로 확정하지 않는다.
    if health["live_sources_ok"] < 1:
        print("rail_solar_verdict=UNKNOWN_ALL_SOURCES_FAILED")
        set_output("changed", "false")
        return 2
    events = select_events(rows, state)
    pending = dict(state)
    pending["last_checked_at_kst"] = now_iso()
    pending["source_health"] = "partial" if health["errors"] else "complete"
    pending["source_success_count"] = health["live_sources_ok"]
    pending["errors"] = health["errors"][:10]
    if events:
        event_types=[x["event_type"] for x in events]
        # If the complete facts were already included in the first selection
        # report, do not send a second supplement.
        if any(x["event_type"]=="preferred_selected" and x.get("verified_members") for x in events):
            event_types.append("preferred_details_verified")
        if any(x.get("source_domain")=="korail.com" and x["event_type"]=="preferred_selected" for x in events):
            event_types.append("preferred_official_confirmed")
        pending["seen_event_types"] = list(dict.fromkeys(state["seen_event_types"] + event_types))
        pending["last_event_types"] = list(dict.fromkeys(event_types))
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(build_report(events, health), encoding="utf-8")
        print("rail_solar_changes=", [x["event_type"] for x in events])
        set_output("changed", "true")
        set_output("report_path", str(REPORT.relative_to(ROOT)))
    else:
        print("rail_solar_verdict="+("UNKNOWN_PARTIAL_SOURCE_OR_BODY_FAILURE" if health["errors"] else "NO_NEW_VERIFIED_CHANGE"))
        set_output("changed", "false")
    PENDING.parent.mkdir(parents=True, exist_ok=True)
    PENDING.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
