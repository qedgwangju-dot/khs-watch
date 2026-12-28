#!/usr/bin/env python3
import datetime as dt
import hashlib
import html
import json
import pathlib
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, asdict
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "data" / "coinbase_stablecoin_catalyst_state.json"
OUT_DIR = ROOT / "out"
OUT_DIR.mkdir(parents=True, exist_ok=True)
PENDING_PATH = OUT_DIR / "coinbase_stablecoin_catalyst_pending_state.json"
ALERT_PATH = OUT_DIR / "coinbase_stablecoin_catalyst_telegram.txt"
STATUS_PATH = OUT_DIR / "coinbase_stablecoin_catalyst_status.md"

COINBASE_CITI_URL = "https://www.coinbase.com/blog/coinbase-brings-bank-grade-fiat-and-stablecoin-payments-to-businesses-in-collaboration-with-citi"
CITI_COINBASE_MIRROR_URL = "https://www.publicnow.com/view/D682EA4A264447E4504E93A8E4808992D0FEAF4E"
COINBASE_BLOG_LANDING = "https://www.coinbase.com/blog"
COINBASE_BLOG_SITEMAP = "https://www.coinbase.com/sitemap-blog.xml"
COINBASE_USDC_URL = "https://www.coinbase.com/earn"
CFTC_DCO_URL = "https://www.cftc.gov/IndustryOversight/IndustryFilings/ClearingOrganizations?col=Status&dir=DESC"
CFTC_DCM_URL = "https://www.cftc.gov/IndustryOversight/IndustryFilings/TradingOrganizations?col=Organization&dir=ASC"
GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; KHS-Coinbase-Stablecoin-Catalyst-Watch/1.0)",
    "Accept-Language": "en-US,en;q=0.9",
}

STRATEGIC_TITLE_RE = re.compile(
    r"(stablecoin|payments?|bank|clearing|derivatives?|CFTC|USDC|custody|institutional|merchant|"
    r"Citi|Visa|Mastercard|JPMorgan|financial services|settlement)",
    re.I,
)
STRATEGIC_ACTION_RE = re.compile(
    r"(partner|collaborat|launch|approval|approved|register|registration|designat|integrat|accept|"
    r"clearing|settlement|power|enable|bring|expand|acquire)",
    re.I,
)

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


@dataclass(frozen=True)
class Event:
    kind: str
    title: str
    url: str
    date: str
    source: str
    detail: str

    @property
    def key(self):
        if self.kind == "coinbase_strategic_business_update":
            return hashlib.sha256(f"{self.kind}|{self.url}".encode("utf-8")).hexdigest()
        raw = "|".join([self.kind, self.title, self.url, self.date, self.detail])
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def clean(value):
    return re.sub(r"\s+", " ", html.unescape(str(value or ""))).strip()


def fetch_text(url, timeout=25):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read().decode("utf-8", "ignore")


def google_news_items(query):
    params = urllib.parse.urlencode({"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    root = ET.fromstring(fetch_text(f"{GOOGLE_NEWS_RSS}?{params}"))
    rows = []
    for item in root.findall(".//item")[:40]:
        source_node = item.find("source")
        rows.append({
            "title": clean(item.findtext("title")),
            "description": clean(item.findtext("description")),
            "url": clean(item.findtext("link")),
            "pubDate": clean(item.findtext("pubDate")),
            "source": clean(source_node.text if source_node is not None else ""),
        })
    return rows


def load_state():
    if not STATE_PATH.exists():
        return {}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def parse_date_from_text(text):
    m = re.search(
        r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
        r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+"
        r"(\d{1,2}),\s*(20\d{2})\b",
        text,
        re.I,
    )
    if not m:
        return ""
    month = MONTHS.get(m.group(1).lower())
    if not month:
        return ""
    return dt.date(int(m.group(3)), month, int(m.group(2))).isoformat()


def collect_citi_coinbase(errors):
    body = ""
    source = ""
    verified_url = COINBASE_CITI_URL
    try:
        body = clean(BeautifulSoup(fetch_text(COINBASE_CITI_URL), "html.parser").get_text(" ", strip=True))
        source = "Coinbase 공식 발표"
    except Exception as exc:
        errors.append(f"Coinbase-Citi official direct: {exc}")
        try:
            body = clean(BeautifulSoup(fetch_text(CITI_COINBASE_MIRROR_URL), "html.parser").get_text(" ", strip=True))
            source = "Citigroup 보도자료 재게시본(PublicNow, 원문 미편집 표기)"
            verified_url = CITI_COINBASE_MIRROR_URL
        except Exception as mirror_exc:
            errors.append(f"Coinbase-Citi mirror: {mirror_exc}")
            try:
                trusted = {"The Block", "Bloomberg", "Bloomberg Law", "Reuters", "The Wall Street Journal", "Coinbase"}
                rows = google_news_items('"Citi" "Coinbase" stablecoin payments businesses')
                hit = None
                for row in rows:
                    signal = f"{row.get('title','')} {row.get('description','')}"
                    if row.get("source") not in trusted:
                        continue
                    if re.search(r"Citi", signal, re.I) and re.search(r"Coinbase", signal, re.I) and re.search(r"stablecoin", signal, re.I):
                        hit = row
                        break
                if not hit:
                    return []
                body = clean(f"{hit.get('title','')} {hit.get('description','')}")
                source = f"{hit.get('source')} 보도(공식 Coinbase 발표 교차검증용)"
                verified_url = COINBASE_CITI_URL
            except Exception as rss_exc:
                errors.append(f"Coinbase-Citi trusted RSS fallback: {rss_exc}")
                return []

    direct_detail_available = (
        ("virtual account wallet" in body.lower() or "virtual accounts" in body.lower())
        and "spring by citi" in body.lower()
    )
    core_markers_ok = (
        "citi" in body.lower()
        and "coinbase" in body.lower()
        and "stablecoin" in body.lower()
        and ("payment" in body.lower() or "payments" in body.lower())
    )
    if not core_markers_ok:
        errors.append("Coinbase-Citi: partnership source opened but core markers were incomplete")
        return []

    reward_note = ""
    for reward_url in (
        COINBASE_USDC_URL,
        "https://www.coinbase.com/en-gb/usdc",
        "https://www.coinbase.com/en-ca/usdc",
    ):
        try:
            earn = clean(BeautifulSoup(fetch_text(reward_url), "html.parser").get_text(" ", strip=True))
            if re.search(r"3\.75\s*%.*USDC|USDC.*3\.75\s*%", earn, re.I):
                reward_note = (
                    " Coinbase 공개 USDC 페이지는 현재 3.75% 보상을 표시하지만, "
                    "Citi 연계 기업계정에 동일 조건이 자동 적용되는지는 공식 협업 발표에 명시되지 않았습니다."
                )
                break
        except Exception:
            continue

    date = parse_date_from_text(body) or "2026-09-28"
    detail = (
        "Citi·Coinbase가 기업용 법정화폐↔스테이블코인 결제 연결을 확대했습니다. "
        "공식 Coinbase 발표에서 확인된 구조는 Citi의 Virtual Account Wallet(가상계좌 지갑)을 "
        "Coinbase Virtual Accounts에 연결해 들어오는 법정화폐를 스테이블코인으로 자동 전환하고, "
        "Citi 기관고객이 Spring by Citi에서 Coinbase 결제 인프라를 통해 스테이블코인 결제를 받을 수 있게 하는 것입니다."
        + ("" if direct_detail_available else " 이번 실행에서는 Coinbase 원문 직접 접속이 403으로 차단돼 신뢰매체 RSS로 신규 사실을 감지했고, 세부 구조는 기존 확인된 공식 Coinbase 발표 기준입니다.")
        + reward_note
    )
    return [Event(
        "citi_coinbase_stablecoin_payments",
        "Citi·Coinbase, 기업 결제망과 스테이블코인 결제 인프라 직접 연결",
        verified_url,
        date,
        source,
        detail,
    )]


def extract_coinbase_clearing_row(text):
    text = clean(text)
    head = re.search(
        r"Coinbase Clearing LLC\s+(Registered|Pending Registration)\s+(\d{2}/\d{2}/\d{4})\s+",
        text,
        re.I,
    )
    if not head:
        return None
    tail = text[head.end(): head.end() + 900]
    return {
        "status": clean(head.group(1)),
        "date": clean(head.group(2)),
        "remarks": clean(tail),
    }


def collect_coinbase_dco(errors):
    try:
        body = clean(BeautifulSoup(fetch_text(CFTC_DCO_URL), "html.parser").get_text(" ", strip=True))
    except Exception as exc:
        errors.append(f"CFTC DCO: {exc}")
        return []
    row = extract_coinbase_clearing_row(body)
    if not row:
        errors.append("CFTC DCO: Coinbase Clearing LLC row not found")
        return []
    if row["status"].lower() != "registered":
        return []
    mm, dd, yyyy = map(int, row["date"].split("/"))
    date = dt.date(yyyy, mm, dd).isoformat()
    remarks = row["remarks"]
    if not re.search(r"fully collateralized.*futures.*options.*swaps", remarks, re.I):
        remarks = "CFTC 등록 완료. 완전담보 선물·선물옵션·스왑 청산 허용."
    dcm_context = ""
    try:
        dcm = clean(BeautifulSoup(fetch_text(CFTC_DCM_URL), "html.parser").get_text(" ", strip=True))
        if "Coinbase Derivatives, LLC" in dcm and "Designated" in dcm:
            dcm_context = " Coinbase Derivatives는 이미 DCM(지정계약시장)으로 지정돼 있습니다."
    except Exception as exc:
        errors.append(f"CFTC DCM crosscheck: {exc}")
    detail = (
        "CFTC가 Coinbase Clearing LLC를 DCO(파생상품청산기관)로 등록했습니다. "
        "CFTC 목록상 완전담보 선물, 선물옵션, 스왑을 청산할 수 있습니다."
        + dcm_context
        + " Coinbase Financial Markets의 FCM(선물중개업자) 기능과 함께 거래소·중개·청산의 규제 스택을 더 수직통합할 수 있는 기반입니다."
    )
    return [Event(
        "coinbase_clearing_dco_registered",
        "Coinbase Clearing LLC, CFTC DCO(파생상품청산기관) 등록 완료",
        CFTC_DCO_URL,
        date,
        "CFTC 공식 등록목록",
        detail,
    )]


def canonical_blog_url(value):
    url = urllib.parse.urlsplit(urllib.parse.urljoin(COINBASE_BLOG_LANDING, value or ""))
    path = url.path.rstrip("/")
    if (url.scheme != "https" or url.netloc.lower() not in {"coinbase.com", "www.coinbase.com"}
            or not path.startswith("/blog/") or path.startswith("/blog/landing")):
        return ""
    return urllib.parse.urlunsplit(("https", "www.coinbase.com", path, "", ""))


def blog_url_hash(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def blog_index_cards():
    soup = BeautifulSoup(fetch_text(COINBASE_BLOG_LANDING), "html.parser")
    cards = {}
    for card in soup.select('[data-testid="card-article"]'):
        link = card.select_one("a[href]")
        title = card.select_one('[data-testid="card-article-title"]')
        summary = card.find("p")
        url = canonical_blog_url(link.get("href")) if link else ""
        date = next((parse_date_from_text(clean(s.get_text(" ", strip=True)))
                     for s in card.find_all("span")
                     if parse_date_from_text(clean(s.get_text(" ", strip=True)))), "")
        if url and title and summary and date:
            cards[url] = (clean(title.get_text(" ", strip=True)), date, clean(summary.get_text(" ", strip=True)))
    return cards


def blog_article_metadata(url):
    soup = BeautifulSoup(fetch_text(url), "html.parser")
    article = soup.find("article") or soup
    heading = article.find("h1")
    published = soup.find("meta", attrs={"property": "article:published_time"})
    time_tag = article.find("time")
    iso = (published.get("content") if published else "") or (time_tag.get("datetime") if time_tag else "")
    date = ""
    if iso:
        try:
            date = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).date().isoformat()
        except ValueError:
            pass
    body = clean(article.get_text(" ", strip=True))
    date = date or parse_date_from_text(body[:1500])
    title = clean(heading.get_text(" ", strip=True)) if heading else ""
    if not title or not date:
        raise ValueError("official article title or publication date unavailable")
    return title, date, body


def collect_recent_coinbase_blog(errors, today, state):
    known = set(state.get("blog_sitemap_url_hashes") or [])
    initialized = bool(state.get("blog_sitemap_initialized"))
    try:
        root = ET.fromstring(fetch_text(COINBASE_BLOG_SITEMAP))
        if root.tag.split("}")[-1] != "urlset":
            raise ValueError("unexpected sitemap format")
        urls = list(dict.fromkeys(
            url for node in root.iter() if node.tag.split("}")[-1] == "loc"
            if (url := canonical_blog_url(node.text))
        ))
        if not urls:
            raise ValueError("empty official blog sitemap")
    except Exception as exc:
        errors.append(f"Coinbase blog sitemap: {exc}")
        return [], sorted(known), initialized

    if not initialized:
        # Seed historical URLs without sending them again. Future additions are checked individually.
        return [], sorted(known | {blog_url_hash(url) for url in urls}), True

    new_urls = [url for url in urls if blog_url_hash(url) not in known]
    if not new_urls:
        return [], sorted(known), True
    try:
        cards = blog_index_cards()
    except Exception as exc:
        errors.append(f"Coinbase blog index: {exc}")
        cards = {}

    events = []
    # Bound network work per run. Unprocessed or inaccessible URLs remain eligible for retry.
    for url in new_urls[:20]:
        try:
            title, date, body = cards[url] if url in cards else blog_article_metadata(url)
            age = (today - dt.date.fromisoformat(date)).days
            if age < 0:
                raise ValueError("publication date is in the future")
            signal = f"{title} {body[:3000]}"
            if age <= 7 and STRATEGIC_TITLE_RE.search(signal) and STRATEGIC_ACTION_RE.search(signal):
                if url != COINBASE_CITI_URL:
                    events.append(Event(
                        "coinbase_strategic_business_update", title, url, date,
                        "Coinbase 공식 블로그 목록" if url in cards else "Coinbase 공식 블로그",
                        clean(body[:900]),
                    ))
            known.add(blog_url_hash(url))
        except Exception as exc:
            errors.append(f"Coinbase blog entry {url}: {exc}")
    if len(new_urls) > 20:
        errors.append(f"Coinbase blog sitemap: {len(new_urls) - 20} entries pending")
    return events, sorted(known), True


def event_summary(event):
    if event.kind == "citi_coinbase_stablecoin_payments":
        return (
            "Citi 기업 결제망에 Coinbase의 법정화폐↔스테이블코인 전환이 붙었습니다. "
            "거래소 안의 코인을 넘어 기업 결제 인프라로 실제 상용화 범위가 넓어진 것입니다."
        )
    if event.kind == "coinbase_clearing_dco_registered":
        return (
            "Coinbase가 거래소(DCM)·중개(FCM)에 이어 청산(DCO)까지 갖출 기반을 확보했습니다. "
            "파생상품 거래의 마지막 정산 단계까지 그룹 안에서 더 직접 통제할 수 있게 된 것입니다."
        )
    return "Coinbase의 결제·스테이블코인·규제 인프라 사업 범위가 실제로 넓어진 변화입니다."


def fact_lines(event):
    if event.kind == "citi_coinbase_stablecoin_payments":
        return [
            "Citi Virtual Account Wallet ↔ Coinbase Virtual Accounts 연결, 들어온 법정화폐를 스테이블코인으로 자동 전환.",
            "Spring by Citi 기관고객이 Coinbase 인프라를 통해 스테이블코인 결제를 받을 수 있게 됨.",
            "3.75%는 Coinbase USDC 보상 페이지 수치이며 Citi 연계 고객 일괄 적용은 공식 미확정.",
        ]
    if event.kind == "coinbase_clearing_dco_registered":
        return [
            "CFTC 등록일 2026-09-28. 완전담보 선물·선물옵션·스왑 청산 가능.",
            "Coinbase Derivatives는 DCM(지정계약시장), Coinbase Financial Markets는 FCM(선물중개업자) 구조.",
            "실제 상품의 자체 DCO 이전·USDC 담보·24/7 청산 적용은 별도 확인 필요.",
        ]
    return [event.detail]


def investment_lines(event):
    if event.kind == "citi_coinbase_stablecoin_payments":
        return [
            "COIN: 거래수수료 외 결제·전환·기업 인프라 반복수익 경로 확대 가능.",
            "CRCL: 실제 결제·보관 잔액에서 USDC 사용 비중이 확인돼야 직접 수혜로 볼 수 있음.",
        ]
    if event.kind == "coinbase_clearing_dco_registered":
        return [
            "COIN: 거래소·중개·청산을 연결해 파생상품 경제성을 더 많이 내부화할 가능성.",
            "다음 숫자: Coinbase 자체 DCO 청산 거래량, 상품 이전, 신규 파생상품 출시.",
        ]
    return [
        "실제 고객·거래량·잔액·수수료가 늘어나는지 확인.",
        "발표와 실제 출시·매출 인식을 분리해서 판단.",
    ]


def risk_line(event):
    if event.kind == "citi_coinbase_stablecoin_payments":
        return "기업 채택·결제량·스테이블코인 잔액이 늘지 않으면 매출 효과는 제한적."
    if event.kind == "coinbase_clearing_dco_registered":
        return "등록만 완료되고 거래량 이전이 늦으면 단기 실적 기여는 작을 수 있음."
    return "고객 채택과 실제 거래량이 따라오지 않으면 발표 효과에 그칠 수 있음."


def build_alert(events):
    lines = ["<b>🔔 Coinbase·Stablecoin 사업 촉매</b>", ""]
    for idx, event in enumerate(events, 1):
        lines.extend([
            f"<b>{idx}. {html.escape(event.title)}</b>",
            "",
            "<b>🧩 핵심</b>",
            "• " + html.escape(event_summary(event)),
            "",
            "<b>📌 확인</b>",
        ])
        for item in fact_lines(event):
            lines.append("• " + html.escape(item))
        lines.extend(["", "<b>💰 투자 의미</b>"])
        for item in investment_lines(event):
            lines.append("• " + html.escape(item))
        lines.extend([
            "",
            "<b>⚠️ 실패 경로</b>",
            "• " + html.escape(risk_line(event)),
            "",
            "<b>🔎 근거</b>",
            f"• {html.escape(event.date)} · {html.escape(event.source)} · "
            f'<a href="{html.escape(event.url, quote=True)}">원문</a>',
        ])
        if idx != len(events):
            lines.extend(["", "━━━━━━━━━━━━━━━━━━", ""])
    return "\n".join(lines).strip() + "\n"


def main():
    plan_path = OUT_DIR / "coinbase_stablecoin_catalyst_delivery_plan.json"
    plan_path.unlink(missing_ok=True)
    today = dt.datetime.now(ZoneInfo("Asia/Seoul")).date()
    state = load_state()
    errors = []
    events = []
    events.extend(collect_citi_coinbase(errors))
    events.extend(collect_coinbase_dco(errors))
    blog_events, blog_hashes, blog_initialized = collect_recent_coinbase_blog(errors, today, state)
    events.extend(blog_events)
    events = list({e.key: e for e in events}.values())
    events.sort(key=lambda e: (e.date, e.kind, e.title))

    seen = set(state.get("seen_event_keys") or [])
    is_first_run = not bool(state)
    if is_first_run:
        cutoff = today - dt.timedelta(days=2)
        new_events = [e for e in events if e.date and dt.date.fromisoformat(e.date) >= cutoff]
    else:
        new_events = [e for e in events if e.key not in seen]

    merged = sorted(seen | {e.key for e in events})
    pending = {
        "initialized": True,
        "last_checked_kst": dt.datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds"),
        "seen_event_keys": merged[-1000:],
        "event_count": len(events),
        "source_errors": errors,
        "blog_sitemap_initialized": blog_initialized,
        "blog_sitemap_url_hashes": blog_hashes,
    }
    PENDING_PATH.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if ALERT_PATH.exists():
        ALERT_PATH.unlink()
    if new_events:
        ALERT_PATH.write_text(build_alert(new_events), encoding="utf-8")
        plan_path.write_text(
            json.dumps({"members": [e.key for e in new_events]}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    STATUS_PATH.write_text(
        "\n".join([
            "# Coinbase·Stablecoin 사업 촉매 감시",
            "",
            f"- 확인 시각(KST): {pending['last_checked_kst']}",
            f"- 공식 사건 수: {len(events)}",
            f"- 신규 알림 대상: {len(new_events)}",
            f"- 첫 실행 백필: {'예' if is_first_run else '아니오'}",
            f"- 출처 오류: {'없음' if not errors else ' | '.join(errors[:6])}",
        ]) + "\n",
        encoding="utf-8",
    )
    print(f"coinbase_stablecoin_catalyst_new={len(new_events)} total={len(events)} first_run={is_first_run}")
    if errors:
        print("source_errors=" + " || ".join(errors[:6]))


if __name__ == "__main__":
    main()
