"""Read full State Department business advisories from the official release feed."""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit


FEED = "https://www.state.gov/rss-feed/press-releases/feed/"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
KNOWN_SLUG = "united-states-warns-of-heightened-risks-for-american-businesses-operating-in-china"
KST = dt.timezone(dt.timedelta(hours=9))


class Blocks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.tag = ""
        self.buffer = []
        self.classes = set()

    def handle_starttag(self, tag, attrs):
        if tag in {"h1", "p", "li"}:
            self.tag, self.buffer = tag, []
            self.classes = set((dict(attrs).get("class") or "").split())

    def handle_data(self, data):
        if self.tag:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if self.tag == tag:
            txt = " ".join("".join(self.buffer).split())
            if txt:
                self.rows.append((tag, self.classes, txt))
            self.tag = ""


DECREES = (
    ("835", ("U.S. sanctions", "asset seizures"), "835호: 미국 제재·수출통제를 따르는 기업에 불이익·자산 압류·소송 위험"),
    ("834", ("Chinese suppliers", "due diligence"), "834호: 중국 공급처 의존을 줄이거나 공급망 실사를 수행할 때의 제재 위험"),
    ("837", ("outbound investment", "commercial data", "capital"), "837호: 해외투자와 기술·상업 데이터·자본 이전 제한"),
    ("839", ("critical mineral", "diversify"), "839호: 핵심광물 조달처 다변화에 대한 경제적 압박"),
    ("841", ("visa restrictions", "exit bans for Chinese citizens", "export control"), "841호: 대응제재 대상자 비자·입국 제한 위험. 수출통제·기술이전 규정을 위반한 중국 국민은 출국도 제한될 수 있음"),
    ("842", ("semiconductor designs", "non-voluntary licensing"), "842호: 반도체 설계 지식재산권 보호 약화와 비자발적 라이선스 위험"),
)
RISKS = (
    (r"asset seizures?|asset freezes?", "자산 압류·동결 위험"),
    (r"supply.chain (?:security|due diligence)|diversif\w* (?:their )?supply chains", "공급망 및 실사 위험"),
    (r"export controls?", "수출통제 관련 위험"),
    (r"forced labo[u]?r", "강제노동 관련 공급망 위험"),
    (r"intellectual property", "지식재산권 위험"),
    (r"investment restrictions?|restrictions on investment", "투자 제한 위험"),
    (r"sanctions?", "제재 관련 위험"),
)


def read_feed(fetch):
    raw, error = fetch(FEED)
    if raw and not error and "<rss" in raw[:2400]:
        return raw, None
    # The public RSS supports the stock PowerShell HTTP client on GitHub runners.
    pwsh = shutil.which("pwsh")
    if pwsh:
        try:
            result = subprocess.run([pwsh, "-NoProfile", "-NonInteractive", "-Command",
                "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
                f"[Console]::Write((Invoke-WebRequest -UseBasicParsing -TimeoutSec 9 -Uri '{FEED}').Content)"],
                capture_output=True, timeout=14, check=False)
            if result.returncode == 0 and b"<rss" in result.stdout[:2400]:
                return result.stdout, None
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None, error or "공식 RSS 확인 불가"


def parse_feed(xml, now):
    events = {}
    for item in ET.fromstring(xml).findall("./channel/item"):
        title = " ".join((item.findtext("title") or "").split())
        if not re.search(r"business (?:risk )?advisory|risks? (?:for|to) (?:American|U\.S\.) businesses", title, re.I):
            continue
        link = (item.findtext("link") or "").strip()
        url = urlsplit(link)
        if url.scheme != "https" or url.netloc != "www.state.gov" or not url.path.startswith("/releases/"):
            continue
        try:
            stamp = parsedate_to_datetime(item.findtext("pubDate") or "")
            age = (now - stamp).total_seconds() / 3600
        except (ValueError, TypeError, OverflowError):
            continue
        if not 0 <= age <= 168:
            continue
        doc = Blocks()
        doc.feed(item.findtext(CONTENT) or "")
        if not any(tag == "h1" and text.casefold() == title.casefold() for tag, _, text in doc.rows):
            continue
        try:
            local_date = next(dt.datetime.strptime(text, "%B %d, %Y").date()
                              for _, classes, text in doc.rows if "article-meta__publish-date" in classes)
        except (ValueError, StopIteration):
            continue
        if abs((local_date - stamp.date()).days) > 1:
            continue
        paragraphs = [s for tag, cls, s in doc.rows if tag in {"p", "li"} and not cls]
        body = " ".join(paragraphs)
        if not re.search(r"business advisory", body, re.I) or not re.search(r"risk", body, re.I):
            continue
        known = url.path.rstrip("/").endswith("/" + KNOWN_SLUG)
        if not known and local_date == dt.date(2026, 11, 30) and "china" in title.casefold() and all(
                re.search(rf"\b{n}\b", body) for n, _, _ in DECREES):
            # The full advisory and its companion fact sheet are the same issuance.
            continue
        if known:
            if (local_date != dt.date(2026, 11, 30) or not all(x in body for x in (
                "Departments of State and Homeland Security", "Office of the United States Trade Representative",
                "joint China Business Advisory", "financial institutions, and individuals",
            )) or not all(any(f"(Decree {n})" in s and all(t.lower() in s.lower() for t in terms)
                               for s in paragraphs) for n, terms, _ in DECREES)):
                continue
            subject = "미 국무부·국토안보부·무역대표부, 중국 사업 위험 공동주의보"
            core = "미국 정부는 중국에서 영업하거나 중국과 거래하는 미국 기업·금융기관·개인에게 중국 국무원령 6건에 따른 위험을 경고했습니다. 미국이 새 거래금지를 시행하거나 철수를 명령한 것이 아닙니다."
            details = [x[2] for x in DECREES]
            if "In May and August 2026" in body and "prohibit cooperation with European Union investigations" in body:
                details.append("집행 전례: 국무부에 따르면 중국은 2026년 5월과 8월에 835호를 적용해 유럽연합의 조사 협조를 금지했습니다.")
            if "Strengthen compliance and due diligence procedures" in body:
                details.append("미국 정부 권고: 임직원·투자·지식재산·공급망 위험과 현지 공급처 의존도를 점검하고 실사를 강화할 것.")
            event_id = "china-six-state-council-decrees-20261130"
        else:
            if not re.search(r"(?:issu(?:ed|es)|releas(?:ed|es)|updat(?:ed|es)|publish(?:ed|es)).{0,100}business advisory", body[:1800], re.I):
                continue
            details = [ko for pattern, ko in RISKS if re.search(pattern, body, re.I)]
            country = next((ko for en, ko in (("China", "중국"), ("Hong Kong", "홍콩"), ("Russia", "러시아"),
                ("Myanmar", "미얀마"), ("Burma", "미얀마"), ("Cambodia", "캄보디아"), ("Sudan", "수단"),
                ("Nicaragua", "니카라과"), ("Iran", "이란")) if re.search(r"\b"+en+r"\b", title, re.I)), "")
            if not details or not country:
                continue
            subject = f"미 국무부, {country} 관련 사업주의보 공개"
            core = f"미 국무부가 {country} 관련 사업주의보에서 " + ", ".join(details) + "을 안내했습니다."
            event_id = f"{country}:{local_date}:" + "|".join(sorted(details))
            details = []
        key = "state-business-advisory:" + event_id
        fp = hashlib.sha256(f"policy-event-v1|{key}".encode()).hexdigest()[:16]
        events[fp] = dict(source="State Department press releases", title=title, title_ko=subject, link=link,
            published_kst=stamp.astimezone(KST).isoformat(timespec="seconds"), age_hours=age,
            policy_event_key=key, fingerprint=fp, importance="상", status="확정", body_verified=True,
            document_type="Business Advisory", state_business_details=details, source_body=body,
            policy_plain_summary=core, matched={"business_advisory": ["공식 사업주의보"]}, summary=core,
            impacts=["시간표", "돈 버는 능력"], paths=["규제 준수", "공급망"],
            sectors=["반도체 설계", "핵심광물 공급망"] if known else ["해외사업·공급망"],
            policy_timeline=[{"date": local_date.isoformat(), "stage": "미국 현지 공동주의보 공개" if known else "미국 현지 주의보 공개"}],
            policy_timeline_note="주의보 공개일이며, 다른 법령의 발효일·기업 준수기한을 뜻하지 않습니다.")
    return list(events.values())
