"""Fresh-source, lossless policy briefs and delivery-gated cross-lane deduplication.

This is an extractive contract, not a legal interpretation engine. Unknown or
oversized documents remain pending; they never fall back to category templates.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import html
import json
import ipaddress
import re
import time
import uuid
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    from khs_policy_document_facts import fetch_evidence, normalize, verified_spec, render_lines, verify_live, generic_reason, matching_spec
except ImportError:
    from scripts.khs_policy_document_facts import fetch_evidence, normalize, verified_spec, render_lines, verify_live, generic_reason, matching_spec

ROOT = Path(__file__).resolve().parents[1]
STATE = "data/khs_policy_source_contract_state.json"
MANIFEST = "out/khs_policy_source_contract.json"
VERSION = 1
REVIEWED_EXCLUSIONS = json.loads((ROOT / "data/khs_policy_source_exclusions.json").read_text(encoding="utf-8"))
LANES = (
    ("khs_policy_watch", "khs_policy_watch_alert_title", "policy"),
    ("khs_korea_presidential_personnel", "khs_korea_presidential_personnel_title", "policy"),
    ("khs_nuclear_policy", "khs_nuclear_policy_title", "westinghouse"),
    ("khs_trusted_policy_news", "khs_trusted_policy_news_title", "policy"),
    ("khs_fcc_satellite_agenda", "khs_fcc_satellite_agenda_title", "policy"),
    ("khs_fcc_acam_correction", "khs_fcc_acam_correction_title", "policy"),
    ("khs_ai_force_policy", "khs_ai_force_policy_title", "ai_force"),
)


def merge_persisted_state(base: dict, pending: dict) -> dict:
    """Merge record keys, never concatenate independent delivery snapshots."""
    result = copy.deepcopy(base)
    for section, records in pending.items():
        if not isinstance(records, dict):
            result[section] = copy.deepcopy(records)
            continue
        existing = result.setdefault(section, {})
        if not isinstance(existing, dict):
            raise ValueError("invalid_policy_source_state_section:" + section)
        for key, record in records.items():
            prior = existing.get(key)
            if section == "sent" and prior:
                # The first acknowledged delivery remains the original receipt.
                continue
            if section == "partial" and prior:
                same_bundle = prior.get("receipt", {}).get("digest") == record.get("receipt", {}).get("digest")
                if same_bundle and prior.get("status") == "complete" and record.get("status") != "complete":
                    continue
                if same_bundle and record.get("status") == "complete" and prior.get("status") != "complete":
                    existing[key] = copy.deepcopy(record)
                    continue
                if prior.get("recorded_at_utc", "") > record.get("recorded_at_utc", ""):
                    continue
            existing[key] = copy.deepcopy(record)
    return result


ACTION = re.compile(
    r"\b(?:shall|must|prohibit\w*|restrict\w*|permit\w*|exempt\w*|suspend\w*|"
    r"extend\w*|adopt\w*|approv\w*|requir\w*|propos\w*|amend\w*|rescind\w*|"
    r"determin\w*|tariff\w*|dut(?:y|ies)|sanction\w*|licens\w*|authoriz\w*)\b|"
    r"금지|제한|허가|면제|예외|승인|의결|공포|시행|유예|관세|규정|발의|대상|"
    r"통제|적용|의무|조달|준수|수출|수입|금리|계획|禁止|限制|许可|关税|实施|出口|进口|规定",
    re.I,
)
OPERATIVE = re.compile(
    r"\b(?:shall|must|impos\w*|levy|levies|ban\w*|prohibit\w*|restrict\w*|suspend\w*|extend\w*|adopt\w*|"
    r"approv\w*|requir\w*|propos\w*|amend\w*|rescind\w*|determin\w*|announce\w*|sign\w*)\b|"
    r"금지하|제한하|허가하|승인|의결|공표|공포|시행하|유예하|발의|결정|발표|"
    r"发布|宣布|调整|暂停|禁止|规定|延长|实施",
    re.I,
)
DIRECT_ACTION = re.compile(
    r"\b(?:imposes?|levies|bans?|prohibits?|restricts?|exempts?|suspends?|extends?|"
    r"requires?|shall|must|amends?|rescinds?)\b|부과합니다|금지합니다|제한합니다|"
    r"면제합니다|시행합니다|추가관세|暂停加征|不征收|禁止|规定", re.I,
)
BACKGROUND = re.compile(
    r"\bover decades\b|\bin his first term\b|\bhas long recognized\b|"
    r"\bsince returning to office\b|\blevel playing field\b|"
    r"\bthis industrial buildout\b|\bhas secured trillions\b|"
    r"\bnotwithstanding the benefits\b|\bexisting duties\b", re.I,
)
SCOPE = re.compile(
    r"scope|coverage|appl(?:y|ies|icable)|covered|means|imports? of|exports? of|"
    r"대상|범위|수입품|수출품|适用|原产于|进口商品", re.I,
)
CONDITION = re.compile(
    r"\b(?:if|unless|except\w*|exempt\w*|provided|subject to|only|threshold|"
    r"at least|at most|more than|less than|not|shall|must|percent|margin|deposit|"
    r"including|excluding|means|defined)\b|%|조건|경우|이상|이하|초과|미만|예외|"
    r"제외|아니|아닙|한정|한해|모두|하나|조건|정의|税率|除外|例外|但是|超过|不超过|任一|同时|不征|暂停|加征",
    re.I,
)
TIME = re.compile(
    r"\b(?:effective|deadline|compliance|published|publication|enactment|"
    r"signed|adopted|comments? (?:due|by)|within \d+|no later|days? after|"
    r"January|February|March|April|May|June|July|August|September|October|November|December)\b|"
    r"\b20\d\d[-/.]\d{1,2}|\d{1,4}\s*(?:년|월|일|개월|年|月|日)|시행|발효|공개일|게재일|마감|유예|기한",
    re.I,
)
MARKET = re.compile(
    r"\b(?:trade|tariff|duties|duty|import|export|procurement|energy|power|grid|"
    r"semiconductor|chip|robot|spectrum|broadband|telecom|satellite|bank|interest|"
    r"investment|tax|funding|budget|market|supply|manufactur|vehicle|steel|"
    r"healthcare|medicare|insurance|retirement|technology|defense|sanction|remittance|payment|financial)\w*\b|"
    r"\bmoney transfers?\b|"
    r"관세|수출|수입|조달|전력|에너지|반도체|로봇|통신|위성|금리|투자|세금|예산|"
    r"시장|공급|제조|자동차|철강|의료|보험|연금|기술|방산|제재|出口|进口|关税|机器人|投资|电力|汽车|技术|钢铁",
    re.I,
)
BOILERPLATE = re.compile(
    r"privacy policy|cookie|subscribe|sign up|all rights reserved|skip to|"
    r"for further information contact|billing code|filed \d|재배포 금지|무단 전재|개인정보처리|구독",
    re.I,
)
OFFICIAL_HOSTS = (".gov", ".gov.cn", ".go.kr", ".gc.ca", ".europa.eu", ".gov.uk")


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def read_json(path: Path, default):
    if not path.exists():
        return default
    # Corrupt delivery state must never silently become an empty history.
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def queue_candidate(value):
    if isinstance(value, dict):
        return {key: queue_candidate(item) for key, item in value.items()
                if key not in {"source_body", "body", "html", "document_fact_supplements", "document_fact_evidence"}}
    if isinstance(value, list):
        return [queue_candidate(item) for item in value]
    return value


def current_record(record: dict) -> bool:
    try:
        stamp = dt.datetime.fromisoformat(record["retrieved_at"].replace("Z", "+00:00"))
        age = dt.datetime.now(dt.timezone.utc) - stamp
        return (dt.timedelta(0) <= age <= dt.timedelta(minutes=30)
                and record.get("status") == 200
                and hashlib.sha256(Path(record["raw_path"]).read_bytes()).hexdigest() == record["sha256"])
    except (KeyError, OSError, ValueError, TypeError):
        return False


def canonical_url(url: str) -> str:
    parsed = urlsplit(html.unescape(url).replace("\\&", "&"))
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("invalid_source_url")
    host = parsed.hostname.lower()
    try:
        private = not ipaddress.ip_address(host).is_global
    except ValueError:
        private = host == "localhost" or host.endswith((".local", ".internal"))
    if private:
        raise ValueError("non_public_source_url")
    query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in {"oc", "guccounter"}]
    return urlunsplit((parsed.scheme, parsed.netloc.lower(), parsed.path.rstrip("/"), urlencode(sorted(query)), ""))


class ExcludedPolicy(ValueError):
    def __init__(self, decision: dict):
        super().__init__(decision["reason"])
        self.decision = decision


def reviewed_exclusion(document: dict) -> dict | None:
    signature = digest([normalize(document["title"]), *[normalize(value) for _, value in document["blocks"]]])
    address = canonical_url(document.get("canonical_url") or document["url"])
    for decision in REVIEWED_EXCLUSIONS:
        if canonical_url(decision["url"]) == address and decision["content_digest"] == signature:
            return decision
    return None


class PolicyHTML(HTMLParser):
    """Keep article block boundaries and complete table rows, excluding page chrome."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.parts = []
        self.blocks = []
        self.title = ""
        self.meta = {}
        self.heading = ""
        self.links = []
        self.current_link = None
        self.article_count = 0

    def flush(self):
        raw = " ".join(self.parts)
        self.parts = []
        values = re.split(r"\n\s*\n", raw) if any(row[0] == "pre" for row in self.stack) else [raw]
        for value in values:
            value = re.sub(r"\s+", " ", value).strip()
            if value:
                score = max((entry[2] for entry in self.stack), default=0)
                self.blocks.append((score, self.heading, value))

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        hidden = any(row[1] for row in self.stack) or tag in {"script", "style", "nav", "header", "footer", "aside", "form"}
        identity = (attrs.get("id", "") + " " + attrs.get("class", "")).lower()
        if re.search(r"related|recommend|sidebar|comment|advert|cookie|breadcrumb", identity):
            hidden = True
        score = 3 if tag == "article" else 2 if tag == "main" else 0
        if tag == "article" and not hidden:
            self.article_count += 1
        if re.search(r"article[-_]?body|article[-_]?content|entry-content|story-body|policy[-_]?content|trs_editor|view_cont", identity):
            score = 4
        if tag in {"p", "li", "tr", "h1", "h2", "h3", "h4", "pre", "section", "div"}:
            self.flush()
        if tag == "meta":
            self.meta[attrs.get("property") or attrs.get("name") or ""] = attrs.get("content", "")
        if tag == "a" and not hidden:
            self.current_link = (attrs.get("href", ""), [])
        if tag not in {"meta", "br", "hr", "img", "link", "input", "source", "wbr"}:
            self.stack.append((tag, hidden, score))

    def handle_endtag(self, tag):
        text = re.sub(r"\s+", " ", " ".join(self.parts)).strip()
        if tag in {"title", "h1"} and text and not any(row[1] for row in self.stack) and (not self.title or tag == "h1"):
            self.title = text
        if tag in {"h2", "h3", "h4"} and text:
            self.heading = text
        if tag == "a" and self.current_link:
            self.links.append((self.current_link[0], " ".join(self.current_link[1])))
            self.current_link = None
        if tag in {"p", "li", "tr", "h1", "h2", "h3", "h4", "pre", "section", "div", "title"}:
            self.flush()
        matches = [i for i, row in enumerate(self.stack) if row[0] == tag]
        if matches:
            self.stack = self.stack[:matches[-1]]

    def handle_data(self, value):
        if not any(row[1] for row in self.stack):
            self.parts.append(value)
            if self.current_link:
                self.current_link[1].append(value)


def decode_html(raw: bytes) -> str:
    charset = re.search(rb"charset\s*=\s*[\"']?([\w-]+)", raw[:8192], re.I)
    encoding = charset.group(1).decode() if charset else "utf-8"
    if encoding.lower() in {"gb2312", "gbk"}:
        encoding = "gb18030"
    return raw.decode(encoding, errors="strict")


def parse_document(raw: bytes, text: str, url: str) -> dict:
    if raw.startswith(b"%PDF"):
        blocks = [("", x.strip()) for x in re.split(r"\n\s*\n", text) if len(x.strip()) > 20]
        title = blocks[0][1] if blocks else ""
        links = []
        published = ""
    else:
        parser = PolicyHTML()
        parser.feed(decode_html(raw))
        parser.flush()
        if parser.article_count > 1:
            raise ValueError("multiple_article_page_not_single_original")
        top = max((row[0] for row in parser.blocks), default=0)
        blocks = [(heading, value) for score, heading, value in parser.blocks
                  if score == top and len(value) >= 2 and not BOILERPLATE.search(value[:130])]
        title = parser.meta.get("og:title") or parser.title
        links = parser.links
        published = parser.meta.get("article:published_time") or parser.meta.get("date") or ""
        if urlsplit(url).hostname == "www.govinfo.gov" and re.search(r"/FR-\d{4}-\d{2}-\d{2}/html/", url):
            for index, (_, value) in enumerate(blocks):
                if value.startswith("AGENCY:") and index and len(blocks[index-1][1]) > 25:
                    title = blocks[index-1][1]
                    break
    if (re.search(r"just a moment|access denied|captcha|robot check|enable javascript|^untitled|^无标题|^제목 없|^request access$", title, re.I)
            or urlsplit(url).hostname == "unblock.federalregister.gov"):
        raise ValueError("blocked_source_page")
    if not title or len(" ".join(value for _, value in blocks)) < 120:
        raise ValueError("source_body_or_title_missing")
    unique = {}
    for heading, value in blocks:
        value = re.sub(r"\s+", " ", value).strip()
        if normalize(value) == normalize(title):
            continue
        unique.setdefault(normalize(value), (heading, value))
    body = " ".join(value for _, value in unique.values())
    if re.search(r"[가-힣一-鿿]", title):
        left = re.sub(r"\s+", "", normalize(title))
        right = re.sub(r"\s+", "", normalize(body))
        pieces = {left[i:i+2] for i in range(len(left)-1) if left[i:i+2].isalnum()}
        aligned = sum(piece in right for piece in pieces) / max(1, len(pieces)) >= .5
    else:
        try:
            from khs_article_detail import titles_align
        except ImportError:
            from scripts.khs_article_detail import titles_align
        aligned = titles_align(title, body)
    if not aligned:
        raise ValueError("source_title_body_mismatch")
    return {"title": title, "url": url, "blocks": list(unique.values()), "links": links, "published": published}


def fetch_single_document(url: str, folder: Path) -> dict:
    url = canonical_url(url)
    if urlsplit(url).hostname == "news.google.com":
        from googlenewsdecoder import gnewsdecoder
        resolved = gnewsdecoder(url, interval=.15)
        if not resolved.get("status") or not resolved.get("decoded_url"):
            raise ValueError("publisher_url_unresolved")
        url = canonical_url(resolved["decoded_url"])
        if urlsplit(url).hostname == "news.google.com":
            raise ValueError("publisher_url_unresolved")
    urls = [url]
    fr = re.search(r"federalregister.gov/documents/(\d{4})/(\d{2})/(\d{2})/(\d{4}-\d+)", url)
    if fr:
        y, m, d, number = fr.groups()
        urls.append(f"https://www.govinfo.gov/content/pkg/FR-{y}-{m}-{d}/html/{number}.htm")
    records = []
    for address in urls:
        text, record = fetch_evidence(address, folder, len(list(folder.glob("source-*.raw"))))
        records.append(record)
        if not text or not record.get("raw_path"):
            continue
        try:
            final_url = canonical_url(record.get("final_url") or address)
            if urlsplit(final_url).hostname == "news.google.com":
                continue
            document = parse_document(Path(record["raw_path"]).read_bytes(), text, final_url)
            document.update(evidence=records, canonical_url=url)
            return document
        except (ValueError, UnicodeError) as exc:
            record["parse_error"] = str(exc)
    write_json(folder / ("failure-" + digest(url)[:10] + ".json"), records)
    raise ValueError("fresh_source_unavailable")


def fetch_document(url: str, folder: Path) -> dict:
    document = fetch_single_document(url, folder)
    annexes = {urljoin(document["url"], href) for href, label in document.get("links", [])
               if re.search(r"annex|attachment|附件|별표|붙임|첨부", label + " " + href, re.I)
               and re.search(r"\.(?:pdf|docx?|hwp|xlsx?)(?:\?|$)", href, re.I)}
    if len(annexes) > 3:
        raise ValueError("multiple_annexes_require_detailed_review")
    for url in sorted(annexes):
        if not re.search(r"\.pdf(?:\?|$)", url, re.I):
            raise ValueError("unsupported_annex_format")
        annex = fetch_single_document(url, folder)
        document["blocks"].extend(("Annex " + heading, value) for heading, value in annex["blocks"])
        document["evidence"].extend(annex["evidence"])
    document["annexes_verified"] = sorted(annexes)
    return document


def material_blocks(document: dict) -> dict[str, list[str]]:
    sections = {"core": [], "scope": [], "conditions": [], "timeline": [], "details": []}
    blocks = document["blocks"]
    if not MARKET.search(document["title"] + " " + " ".join(x[1] for x in blocks[:6])):
        raise ValueError("no_concrete_market_policy")
    # Preserve the complete containing paragraph/list/table row. Never cut a
    # condition after OR, AND, except, or a percentage/company pair.
    direct = [value for _, value in blocks if DIRECT_ACTION.search(value) and not BACKGROUND.search(value)]
    primary = set(direct[:2])
    required = []
    for index, (heading, value) in enumerate(blocks):
        if BACKGROUND.search(value) and not DIRECT_ACTION.search(value):
            continue
        if re.search(r"win.win|互利共赢|有利于进一步|더욱.*협력.*도움", value, re.I) and not numbers(value):
            continue
        is_core = value in primary or (not primary and bool(OPERATIVE.search(value)) and not sections["core"])
        context = heading + " " + value
        if is_core:
            key = "core"
        elif TIME.search(context):
            key = "timeline"
        elif CONDITION.search(context) or re.search(r"exception|eligib|condition|예외|조건|资格", heading, re.I):
            key = "conditions"
        elif SCOPE.search(context):
            key = "scope"
        elif ACTION.search(context) or re.search(r"\d", value):
            key = "details"
        elif index and re.search(r"scope|condition|exception|dates|대상|조건|예외|일정|附件", heading, re.I):
            key = "details"
        else:
            continue
        sections[key].append(value)
        if TIME.search(context) and key != "timeline":
            sections["timeline"].append(value)
        if CONDITION.search(context) and key != "conditions":
            sections["conditions"].append(value)
        if SCOPE.search(context) and key != "scope":
            sections["scope"].append(value)
        required.append(value)
    if not sections["core"]:
        raise ValueError("operative_action_missing")
    if sum(len(value) for value in required) > 18000 or len(required) > 45:
        raise ValueError("document_requires_detailed_review_no_truncation")
    if any(len(value) > 2400 for value in required):
        raise ValueError("oversized_source_block_no_truncation")
    # Mandatory annexes cannot silently disappear from an HTML-only summary.
    for href, label in document.get("links", []):
        if re.search(r"annex|attachment|附件|별표|붙임|첨부", label + " " + href, re.I):
            if re.search(r"\.(?:pdf|docx?|hwp|xlsx?)(?:\?|$)", href, re.I):
                if urljoin(document["url"], href) not in document.get("annexes_verified", []):
                    raise ValueError("linked_annex_requires_verification")
    if document.get("published"):
        sections["timeline"].insert(0, "원문 공개시각(원문 메타데이터 표기): " + document["published"])
    return sections


def delivery_material_digest(lane: dict, route: str, legacy_digest: str) -> str:
    if not lane:
        return legacy_digest
    return digest([route, sorted(c["version_key"] for c in lane["contracts"])])[:20]


def profile_source_units(spec: dict, display_units: list[str]) -> list[str]:
    sources = [spec, *spec.get("supplements", [])]
    if all(source.get("material_spans") or source.get("text_sha256") for source in sources):
        hashes = [span["sha256"] for source in sources for span in source.get("material_spans", [])]
        hashes.extend(source["text_sha256"] for source in sources if source.get("text_sha256"))
        return sorted(f"{spec['key']}:{value}" for value in hashes)
    return sorted(display_units)


def numbers(value: str) -> set[str]:
    for index, name in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1):
        # A modal 'may issue a license' is not the fifth month.
        value = re.sub(r"\b" + name + r"\b(?=\s+\d)", str(index), value, flags=re.I)
    return set(re.findall(r"(?<![A-Za-z\d])(?:\d{1,3}(?:,\d{3})+(?!\d)|\d+)(?:\.\d+)?", value))


def translate(value: str) -> str:
    if re.search(r"[가-힣]", value) and len(re.findall(r"[가-힣]", value)) > len(value) * .15:
        return value
    if len(value) > 2400:
        raise ValueError("translation_block_too_long")
    if len(value) > 220 and "，" in value:
        clauses = re.split(r"(?<=，)", value)
        return " ".join(translate(clause) for clause in clauses if clause.strip())
    protected = {}
    def keep(original, korean):
        marker = "ZXQ" + chr(65 + len(protected)) + "QXZ"
        protected[marker] = korean
        return marker
    prepared = re.sub(r"(20\d{2})[年년](\d{1,2})[月월](\d{1,2})[日일]",
                      lambda m: keep(m.group(), f"{m[1]}년 {int(m[2])}월 {int(m[3])}일"), value)
    try:
        from khs_policy_telegram_formatter import extract_foreign_amounts
    except ImportError:
        from scripts.khs_policy_telegram_formatter import extract_foreign_amounts
    for amount in reversed(extract_foreign_amounts(prepared)):
        prepared = prepared[:amount["start"]] + keep(amount["raw"], amount["raw"]) + prepared[amount["end"]:]
    # Ordinary-language translation must not change a controlled product or date.
    glossary = {"菜籽粕": "카놀라박(菜籽粕)", "油菜籽粕": "카놀라박(油菜籽粕)", "油渣饼": "유박(油渣饼)",
                "象拔蚌": "코끼리조개(象拔蚌)", "暂停加征": "추가관세 부과를 중단",
                "不征收": "부과하지 않음", "加征关税": "추가관세", "反补贴": "상계관세", "海关法": "해관법(海关法)",
                "反倾销": "반덤핑", "cash deposit": "현금예치", "preliminary results": "예비결과"}
    for original, korean in sorted(glossary.items(), key=lambda pair: -len(pair[0])):
        prepared = re.sub(re.escape(original), lambda m: keep(m.group(), korean), prepared, flags=re.I)
    params = urlencode({"client": "gtx", "sl": "auto", "tl": "ko", "dt": "t", "q": prepared})
    req = Request("https://translate.googleapis.com/translate_a/single?" + params,
                  headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(3):
        try:
            with urlopen(req, timeout=12) as response:
                payload = json.loads(response.read().decode("utf-8"))
            break
        except HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise ValueError(f"translation_http_{exc.code}") from exc
            time.sleep(1 + attempt * 2)
        except (URLError, TimeoutError) as exc:
            if attempt == 2:
                raise ValueError("translation_network_unavailable") from exc
            time.sleep(1 + attempt * 2)
    result = "".join(row[0] for row in payload[0] if row and row[0]).strip()
    for marker, preserved in protected.items():
        if result.count(marker) != 1:
            raise ValueError("translation_protected_fact_lost")
        result = result.replace(marker, preserved)
    return validate_translation(value, result)


def validate_translation(value: str, result: str) -> str:
    if not re.search(r"[가-힣]", result) or not result:
        raise ValueError("korean_translation_unavailable")
    if {v.replace(",", "") for v in numbers(value)} != {v.replace(",", "") for v in numbers(result)}:
        raise ValueError("translation_numeric_fidelity")
    rates = lambda text: Counter(re.findall(r"(\d+(?:\.\d+)?)\s*(?:%|percent|퍼센트)", text, re.I))
    if rates(value) != rates(result):
        raise ValueError("translation_rate_count_fidelity")
    qualifiers = (
        (r"\b(?:not|no longer|prohibit|unless|except|excluding)\b|不得|禁止|除外|不加征|不征收", r"않|아니|금지|제외|예외|없|외에는"),
        (r"\b(?:propos\w*|would|draft)\b|拟|草案", r"제안|초안|예정|검토|경우|것입|것이"),
        (r"\b(?:both|all of the following)\b|同时", r"모두|동시에|둘 다"),
        (r"\b(?:any one|either)\b|任一", r"하나|어느|또는"),
        (r"\b(?:more than|greater than)\b|(?<!不)超过(?!或)", r"초과|넘|보다 큰"),
        (r"\bat least\b|不少于", r"이상|최소"),
        (r"\bless than\b|低于", r"미만|보다 낮"),
        (r"\b(?:at most|no more than)\b|不超过", r"이하|최대"),
    )
    for original, korean in qualifiers:
        if re.search(original, value, re.I) and not re.search(korean, result):
            raise ValueError("translation_condition_fidelity")
    for rate in re.findall(r"加征的?\s*(\d+(?:\.\d+)?)%", value):
        result = re.sub(r"(?<![\d.])" + re.escape(rate) + r"%\s*(?:관세)", rate + "% 추가관세", result)
    return result.replace("발표를 발표했습니다", "발표했습니다").replace("조정한다는 발표했습니다", "조정한다고 발표했습니다")


def article_url(item: dict) -> str:
    for key in ("resolved_url", "canonical_url", "original_url", "link", "url"):
        value = str(item.get(key) or "")
        if value.startswith(("https://", "http://")):
            return canonical_url(value)
    raise ValueError("article_url_missing")


def is_publication_metadata(value: str) -> bool:
    if value.startswith("원문 공개시각(원문 메타데이터 표기):"):
        return True
    # A page's publication stamp is not a new policy action or effective date.
    return bool(re.match(r"^(?:20\d{2}[年년./-]\s*\d{1,2}[月월./-]\s*\d{1,2}[日일]?\s*)"
                         r"(?:来源|출처|Source)\s*[:：]", value, re.I))


def readable_sections(sections: dict, pairs: list[dict]) -> tuple[dict, list[dict]]:
    """Reflow complete Korean sentences; no shortening or added policy claims."""
    result = {key: [] for key in sections}
    evidence, used = [], set()
    for pair in pairs:
        for sentence in re.split(r"(?<=[다요][.!?])\s+", pair["korean"]):
            if sentence in used:
                if pair["section"] in {"scope", "conditions", "timeline"} and sentence not in result[pair["section"]]:
                    result[pair["section"]].append(sentence)
                continue
            used.add(sentence)
            if re.search(r"따라.*발표|법령과 국제법|다음과 같이 발표", sentence):
                key = "details"
            elif pair["section"] == "core" and not re.match(r"이는|다만|단,|그러나", sentence):
                key = "core"
            elif re.search(r"\d{4}년\s*\d{1,2}월|공개시각|게재 후|시행일|발효일|마감|기한|일 이내", sentence):
                key = "timeline"
            elif re.search(r"적용 대상|적용 범위|대상은|원산지|캐나다산|한국산|중국산", sentence):
                key = "scope"
            elif CONDITION.search(sentence):
                key = "conditions"
            elif OPERATIVE.search(sentence) and not result["core"]:
                key = "core"
            else:
                key = pair["section"] if pair["section"] != "core" else "details"
            result[key].append(sentence)
            evidence.append({**pair, "korean": sentence})
    if not result["core"]:
        for key in ("scope", "conditions", "details", "timeline"):
            if result[key]:
                result["core"].append(result[key].pop(0))
                break
    return result, evidence


def source_bound_headline(title: str, core: list[str], url: str) -> str:
    if not core or not re.search(r"\d+(?:\.\d+)?%", core[0]) or re.search(r"\d+(?:\.\d+)?%", title):
        return title
    headline = core[0]
    host = urlsplit(url).hostname or ""
    if host == "whitehouse.gov" or host.endswith(".whitehouse.gov"):
        headline = re.sub(r"^(?:이|해당|본)\s*(?:선언문|포고문|행정명령|규칙|공고)(?:은|는)\s*", "미국, ", headline)
    for full, short in (("부과합니다.", "부과"), ("제한합니다.", "제한"), ("시행합니다.", "시행")):
        if headline.endswith(full):
            headline = headline[:-len(full)] + short
    return headline if len(headline) <= 140 else title


def build_contract(item: dict, folder: Path, fetch=fetch_document, translator=translate) -> dict:
    document = fetch(article_url(item), folder)
    excluded = reviewed_exclusion(document)
    if excluded:
        raise ExcludedPolicy({**excluded, "evidence": document["evidence"]})
    try:
        from khs_policy_alert_guardrails import is_low_impact_false_positive
    except ImportError:
        from scripts.khs_policy_alert_guardrails import is_low_impact_false_positive
    probe = {**item, "title": document["title"], "original_title": document["title"],
             "source_body": " ".join(value for _, value in document["blocks"]), "link": document["url"]}
    if is_low_impact_false_positive(probe):
        raise ValueError("source_verified_low_impact_or_existing_single_owner")
    sections = material_blocks(document)
    translated, cache = {}, {}
    pairs = []
    for key, values in sections.items():
        translated[key] = []
        for value in values:
            if value not in cache:
                cache[value] = translator(value)
            result = cache[value]
            if not result or result.endswith(("...", "…")):
                raise ValueError("incomplete_source_translation")
            translated[key].append(result)
            pairs.append({"section": key, "original": value, "korean": result})
    translated, pairs = readable_sections(translated, pairs)
    title = source_bound_headline(translator(document["title"]), translated["core"], document["url"])
    if len(title) > 200:
        raise ValueError("headline_requires_editorial_review")
    if generic_reason(title, " ".join(translated["core"])):
        raise ValueError("generic_source_summary_not_deliverable")
    source_units = sorted({normalize(p["original"]) for p in pairs
                           if not is_publication_metadata(p["original"])})
    original = " ".join(source_units)
    host = urlsplit(document["url"]).hostname or ""
    official = any(host.endswith(suffix) for suffix in OFFICIAL_HOSTS)
    # A .gov press release verifies the announcement, not every underlying law.
    status = "공식 원문 확인·법적 단계는 아래 원문 조치 기준" if official else "언론 원문 확인·공식 결정문 직접 확인 전"
    result = {
        "headline": title, "source_title": document["title"], "url": document["canonical_url"],
        "status": status, "sections": translated, "pairs": pairs,
        "evidence": document["evidence"], "source_units": source_units,
        "material_numbers": sorted(numbers(original)),
        "document_ids": sorted(set(re.findall(r"\b(?:\d{4}-\d{4,6}|[A-Z]-\d{3}-\d{3}|FCC[- ]\d{2}-\d+|H\.?R\.?\s*\d{3,5})\b", original))),
    }
    result["version_key"] = digest(result["source_units"])
    result["event_key"] = digest(result["document_ids"] or result["url"])
    return result


def same_event(left: dict, right: dict) -> bool:
    if left["version_key"] == right.get("version_key"):
        return True
    if set(left.get("material_numbers", [])) != set(right.get("material_numbers", [])):
        return False
    # Publisher punctuation and quote style do not create a new policy event.
    unit = lambda value: re.sub(r"[^\w%+<>.=\-]", "", normalize(value))
    a = {unit(value) for value in left["source_units"]}
    b = {unit(value) for value in right.get("source_units", [])}
    if not a or not b:
        return False
    overlap = len(a & b) / max(len(a), len(b))
    # Do not suppress an added exception, a changed rate, or a new legal stage.
    return overlap == 1.0


def _primary_display_pair(pair: dict, contract: dict) -> bool:
    """Keep substantive source facts; omit redundant metadata only from the display."""
    original = str(pair.get("original") or "")
    if is_publication_metadata(original):
        other_date = any(
            p is not pair and not is_publication_metadata(str(p.get("original") or ""))
            and re.search(r"\b20\d{2}년\s*\d{1,2}월\s*\d{1,2}일", str(p.get("korean") or ""))
            for p in contract["pairs"]
        )
        return not other_date
    return True


def render_primary_compact_contract(contract: dict, index: int) -> str:
    """One facts list and schedule, no duplicated source-text section.

    Original pairs, source units, material digest and the historical state
    remain unchanged. Retain all independently material facts, even when long.
    """
    contract["primary_compact_display"] = True
    pairs = contract["pairs"]
    retained = {p["korean"] for p in pairs if _primary_display_pair(p, contract)}
    omitted = {p["korean"] for p in pairs if not _primary_display_pair(p, contract)} - retained
    fields = contract["sections"]
    rows, dates, shown = [], [], set()
    for key in ("core", "scope", "conditions", "details", "timeline"):
        for value in fields.get(key, []):
            if value in omitted or value in shown:
                continue
            shown.add(value)
            if key == "timeline" and re.fullmatch(r"\s*20\d{2}년\s*\d{1,2}월\s*\d{1,2}일[.\s]*", value):
                dates.append(value + ": 원문 표시 날짜")
            elif key == "timeline":
                dates.append(value)
            else:
                rows.append(value)
    for pair in pairs:
        value = pair["korean"]
        if value not in shown and value not in omitted:
            rows.append(value)
            shown.add(value)
    lines = [f"{index}. {contract['headline']}", "- 핵심:", *(f"  • {value}" for value in rows)]
    if dates:
        lines.extend(["", "- 타임라인:", *(f"  • {value}" for value in dates)])
    else:
        lines.extend(["", "- 타임라인: 후속 시행·준수 일정은 원문 확인 필요"])
    lines.extend(["", f"- 확인 상태: {contract['status']}", f"- 출처: [원문]({contract['url']})"])
    return "\n".join(lines)


def render_contract(contract: dict, index: int) -> str:
    fields = contract["sections"]
    lines = [f"{index}. {contract['headline']}", f"- 확인 상태: {contract['status']}", ""]
    labels = (("core", "핵심"), ("scope", "적용 대상"), ("conditions", "조건·예외"),
              ("timeline", "타임라인"), ("details", "세부 내용"))
    missing = {
        "scope": "별도 대상 정의는 원문에 명시되지 않았습니다. 위 핵심에 기재된 대상 밖으로 확대 해석하지 않습니다.",
        "conditions": "별도 조건·예외는 확인한 원문에 명시되지 않았습니다.",
        "timeline": "발의·의결·발효·준수일 미확인: 확인한 원문에 명시되지 않았습니다. 조회일을 시행일로 쓰지 않습니다.",
    }
    displayed = {}
    for key, label in labels:
        values = fields.get(key) or []
        if values:
            unseen = [value for value in values if value not in displayed]
            if not unseen:
                continue
            lines.append(f"- {label}:")
            for value in unseen:
                lines.append("  • " + value)
                displayed[value] = label
        elif key in missing:
            lines.append(f"- {label}: {missing[key]}")
        lines.append("")
    lines.append(f"- 출처: [원문]({contract['url']})")
    return "\n".join(lines)


def capture(root: Path, *, supplements_only=False) -> None:
    out = root / "out"
    snapshot = read_json(out / "khs_policy_source_candidates.json", {}) if supplements_only else {}
    for name, title_name, route in LANES:
        if supplements_only and name not in {"khs_fcc_satellite_agenda", "khs_fcc_acam_correction"}:
            continue
        alerts = read_json(out / (name + "_alerts.json"), [])
        body_file = out / (name + "_alert.md")
        body = body_file.read_text(encoding="utf-8") if body_file.exists() else ""
        if not alerts and body:
            blocks = re.split(r"(?m)^(?=\d+\.\s)", body)
            for block in blocks:
                urls = re.findall(r"\[원문(?: 보기)?\]\((https?://[^)]+)\)", block)
                if urls:
                    alerts.append({"link": urls[0], "title": block.splitlines()[0]})
        snapshot[name] = {"items": alerts, "title_name": title_name, "route": route}
    if not supplements_only:
        extra = read_json(out / "khs_trusted_source_candidates.json", [])
        snapshot["khs_trusted_policy_news"]["items"].extend(extra)
    write_json(out / "khs_policy_source_candidates.json", snapshot)


def run(root: Path = ROOT, *, fetch=fetch_document, translator=translate, budget=210) -> dict:
    out = root / "out"
    snapshot = read_json(out / "khs_policy_source_candidates.json", {})
    state = read_json(root / STATE, {"version": VERSION, "sent": {}, "pending": {}})
    if not isinstance(state.get("sent"), dict) or not isinstance(state.get("pending"), dict):
        raise ValueError("invalid_policy_source_state")
    result = {"version": VERSION, "lanes": {}, "withheld": [], "excluded": [], "duplicates": [], "source_checked": 0}
    folder = out / "policy_contract_evidence" / (dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    folder.mkdir(parents=True)
    started = time.monotonic()
    def bounded_translate(value):
        if time.monotonic() - started > budget:
            raise ValueError("deferred_run_budget")
        key = digest([4 if name == "khs_policy_watch" else 3, value])
        cached = state.setdefault("translations", {}).get(key)
        if cached:
            return validate_translation(value, cached["korean"])
        translated = translator(value)
        state["translations"][key] = {"korean": translated,
                                      "saved_at_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
        return translated
    chosen = list(state["sent"].values())
    for name, title_name, route in LANES:
        candidates = list(snapshot.get(name, {}).get("items", []))
        retry = [p["candidate"] for p in state["pending"].values()
                 if p.get("lane") == name and p.get("status") == "pending"]
        partial_first = state.get("partial", {}).get(name + "_alert.md", {}).get("status") == "partial"
        candidates = retry + candidates if partial_first else candidates + retry
        selected, contracts, blocks, seen_urls = [], [], [], set()
        for candidate in candidates:
            items = candidate.get("items") or [candidate]
            for item in items:
                try:
                    url = article_url(item)
                except ValueError:
                    continue
                queue_key = digest([name, url])
                if url in seen_urls:
                    continue
                seen_urls.add(url)
                state["pending"][queue_key] = {"lane": name, "candidate": queue_candidate(candidate), "status": "pending"}
                try:
                    if len(contracts) >= (3 if name == "khs_trusted_policy_news" else 5) or time.monotonic() - started > budget:
                        raise ValueError("deferred_run_budget")
                    spec = verified_spec(item) or matching_spec(item)
                    if spec:
                        # Existing verified profiles still carry per-run raw-source evidence.
                        records = item.get("document_fact_evidence") or []
                        successful_records = [r for r in records if r.get("sha256")]
                        if not verified_spec(item) or not successful_records or not all(current_record(r) for r in successful_records):
                            item = verify_live(spec)
                            if not item:
                                raise ValueError("verified_profile_evidence_missing")
                            records = item["document_fact_evidence"]
                        units = [spec["core"], spec["scope"], *spec["conditions"], *spec["timeline"], spec["limit"], spec["next"]]
                        source_units = profile_source_units(spec, units)
                        contract = {"headline": spec["headline"], "url": spec["url"], "source_units": source_units,
                                    "version_key": digest(source_units), "event_key": digest(spec["key"]),
                                    "material_numbers": sorted(numbers(" ".join(units))), "pairs": [{"korean": x} for x in units],
                                    "evidence": records, "verified_profile": True}
                        block = f"{len(contracts)+1}. {spec['headline']}\n" + "\n".join(render_lines(item)) + f"\n- 출처: [원문]({spec['url']})"
                    else:
                        if name == "khs_policy_watch":
                            try:
                                from khs_policy_telegram_formatter import primary_policy_display_scope
                            except ImportError:
                                from scripts.khs_policy_telegram_formatter import primary_policy_display_scope
                            with primary_policy_display_scope():
                                contract = build_contract(item, folder, fetch, bounded_translate)
                            block = render_primary_compact_contract(contract, len(contracts) + 1)
                        else:
                            contract = build_contract(item, folder, fetch, bounded_translate)
                            block = render_contract(contract, len(contracts) + 1)
                    result["source_checked"] += 1
                    if state.get("uncertain", {}).get(contract["version_key"], {}).get("status") == "unconfirmed":
                        raise ValueError("telegram_outcome_uncertain_no_automatic_resend")
                    if any(same_event(contract, prior) for prior in chosen):
                        confirmed_duplicate = any(same_event(contract, prior) for prior in state["sent"].values())
                        state["pending"][queue_key]["status"] = "duplicate" if confirmed_duplicate else "pending"
                        state["pending"][queue_key]["reason"] = "confirmed_duplicate" if confirmed_duplicate else "same_run_peer_pending"
                        result["duplicates"].append({"url": url, "event_key": contract["event_key"]})
                        continue
                    # Freeze the prepared wording across partial-send retries.
                    old = state.get("prepared", {}).get(contract["version_key"], {})
                    if partial_first and old.get("block"):
                        block = re.sub(r"^\d+\.", f"{len(contracts)+1}.", old["block"], count=1)
                    state.setdefault("prepared", {})[contract["version_key"]] = {"block": block}
                    contract["queue_key"] = queue_key
                    contracts.append(contract)
                    selected.append(candidate)
                    blocks.append(block)
                    chosen.append(contract)
                except ExcludedPolicy as exc:
                    state["pending"][queue_key].update(status="excluded", reason=str(exc))
                    result["excluded"].append(exc.decision)
                except Exception as exc:
                    reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
                    state["pending"][queue_key]["reason"] = reason
                    result["withheld"].append({"url": url, "reason": reason})
        body_path, title_path = out / (name + "_alert.md"), out / (title_name + ".txt")
        partial = state.get("partial", {}).get(body_path.name, {})
        if partial.get("status") == "partial":
            wanted = [v["version_key"] for v in partial["lane"]["contracts"]]
            available = {v["version_key"]: (v, original) for v, original in zip(contracts, selected)}
            if all(key in available for key in wanted):
                contracts = [{**prior, "evidence": available[prior["version_key"]][0]["evidence"],
                              "queue_key": available[prior["version_key"]][0]["queue_key"]}
                             for prior in partial["lane"]["contracts"]]
                selected = [available[key][1] for key in wanted]
                blocks = [partial["body"]]
            else:
                blocks = []
                result["withheld"].append({"lane": name, "reason": "partial_bundle_source_changed_or_unavailable"})
        if blocks:
            title = "정책 워치: " + contracts[0]["headline"] + (f" 외 {len(contracts)-1}건" if len(contracts) > 1 else "")
            body = "\n\n".join(blocks) + "\n"
            if partial.get("status") == "partial":
                title, body = partial["lane"]["title"], partial["body"]
            body_path.write_text(body, encoding="utf-8")
            title_path.write_text(title + "\n", encoding="utf-8")
            write_json(out / (name + "_alerts.json"), selected)
            result["lanes"][body_path.name] = {"title": title, "route": route, "body_name": body_path.name,
                                                   "body_sha256": digest(body), "contracts": contracts}
            if partial.get("status") == "partial":
                result["lanes"][body_path.name]["frozen_parts"] = partial["parts"]
        else:
            for path in (body_path, title_path, out / (name + "_alerts.json")):
                if path.exists():
                    path.unlink()
    if len(state.get("translations", {})) > 3000:
        recent = sorted(state["translations"].items(), key=lambda item: item[1]["saved_at_utc"])[-3000:]
        state["translations"] = dict(recent)
    write_json(root / STATE, state)
    write_json(root / MANIFEST, result)
    print(f"policy_source_contract checked={result['source_checked']} lanes={len(result['lanes'])} withheld={len(result['withheld'])} duplicates={len(result['duplicates'])}")
    return result


def assert_specialized_policy_clarity(message: str) -> None:
    """Shared presentation floor for collectors with their own official-source validators."""
    reason = generic_reason(message, message)
    if reason:
        raise ValueError(reason)
    tests = (
        (r"핵심|공식 조치|신규|변경", "action"),
        (r"대상|적용|메디케어|Medicare|의료기관|보험사", "scope"),
        (r"조건|예외|주의|확정|미확인|미시행|별개|아닙|단계", "conditions_or_limits"),
        (r"20\d{2}년|20\d{2}-\d{2}-\d{2}|발효|시행일|일정 미", "timeline"),
        (r"https://", "original_link"),
    )
    for pattern, field in tests:
        if not re.search(pattern, message, re.I):
            raise ValueError("specialized_policy_field_missing:" + field)


def require_contract(root: Path, body_name: str, title: str, body: str) -> dict:
    if body_name == "khs_policy_source_status_alert.md":
        return {}  # Operational source-health notice, never classified as a policy fact.
    manifest = read_json(root / MANIFEST, {})
    lane = manifest.get("lanes", {}).get(body_name)
    if not lane or title != lane["title"] or digest(body) != lane["body_sha256"]:
        raise RuntimeError("policy_source_contract_missing_or_modified:" + body_name)
    return lane


def require_final_fields(lane: dict, parts: list[str]) -> None:
    if not lane:
        return
    plain = html.unescape(re.sub(r"<[^>]+>", "", " ".join(parts)))
    plain = re.sub(r"\((?:약\s*)?[\d,.조억만원\s]+원\)", "", plain)
    plain = re.sub(r"\s+", "", plain)
    for contract in lane["contracts"]:
        for pair in contract["pairs"]:
            if (lane.get("body_name") == "khs_policy_watch_alert.md"
                    and contract.get("primary_compact_display") is True
                    and not _primary_display_pair(pair, contract)):
                continue
            if re.sub(r"\s+", "", pair["korean"]) not in plain:
                raise RuntimeError("policy_source_field_lost_in_final_message")
        if html.unescape(contract["url"]) not in html.unescape(" ".join(parts)):
            raise RuntimeError("policy_source_link_lost_in_final_message")


def checkpoint_contract(root: Path, lane: dict, receipt: dict, parts: list[str]) -> None:
    if not lane or receipt.get("status") not in {"partial", "complete"}:
        return
    state = read_json(root / STATE, {})
    for contract in lane["contracts"]:
        state.setdefault("uncertain", {})[contract["version_key"]] = {"status": "resolved"}
    state.setdefault("partial", {})[lane["body_name"]] = {
        "status": receipt["status"], "lane": lane, "parts": parts,
        "receipt": receipt, "recorded_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "body": (root / "out" / lane["body_name"]).read_text(encoding="utf-8"),
    }
    write_json(root / STATE, state)


def begin_send(root: Path, lane: dict, text: str) -> None:
    if not lane:
        return
    state = read_json(root / STATE, {})
    for contract in lane["contracts"]:
        state.setdefault("uncertain", {})[contract["version_key"]] = {
            "status": "unconfirmed", "part_sha256": digest(text),
            "started_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
    write_json(root / STATE, state)


def restore_partial_receipts(root: Path, lane: dict, parts: list[str], route: str, sent_state: dict) -> None:
    if not lane:
        return
    state = read_json(root / STATE, {})
    partial = state.get("partial", {}).get(lane["body_name"], {})
    if partial.get("status") != "partial" or partial.get("parts") != parts:
        return
    receipt = partial.get("receipt", {})
    if receipt.get("route") != route or not receipt.get("digest"):
        return
    for index, message_id in enumerate(receipt.get("confirmed_message_ids", []), 1):
        if type(message_id) is not int or message_id <= 0 or index > len(parts):
            raise RuntimeError("invalid_partial_contract_receipt")
        key = "part-" + hashlib.sha256(f"{route}|{receipt['digest']}|{index}|{parts[index-1]}".encode()).hexdigest()[:24]
        sent_state.setdefault(key, {"message_id": message_id, "route": route, "title": lane["title"],
                                   "sent_at_utc": partial["recorded_at_utc"], "parent_digest": receipt["digest"],
                                   "part_index": index, "part_count": len(parts)})


def confirm(root: Path, lane: dict, receipt: dict, parts: list[str], route: str) -> None:
    if not lane:
        return
    ids = receipt.get("confirmed_message_ids") or []
    if len(ids) != len(parts) or any(type(x) is not int or x <= 0 for x in ids):
        raise RuntimeError("policy_source_incomplete_delivery_receipt")
    require_final_fields(lane, parts)
    state = read_json(root / STATE, {"version": VERSION, "sent": {}, "pending": {}})
    if lane.get("body_name") in state.get("partial", {}):
        state["partial"][lane["body_name"]]["status"] = "complete"
    for contract in lane["contracts"]:
        key = contract["version_key"]
        state["sent"][key] = {**contract, "message_ids": ids, "route": route,
                              "confirmed_at_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
        state["pending"][contract["queue_key"]]["status"] = "delivered"
    write_json(root / STATE, state)
    print(f"policy_source_delivery_confirmed events={len(lane['contracts'])} message_ids={ids}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--capture-supplements", action="store_true")
    options = parser.parse_args()
    if options.capture:
        capture(ROOT)
    elif options.capture_supplements:
        capture(ROOT, supplements_only=True)
    else:
        run()
