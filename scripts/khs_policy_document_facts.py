"""Source-bound policy corrections and the shared no-boilerplate delivery gate."""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import io
import json
import os
import re
import unicodedata
import uuid
from html.parser import HTMLParser
from pathlib import Path
from runpy import run_path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SPECS = json.loads((ROOT / "data/khs_policy_document_facts.json").read_text(encoding="utf-8"))
RECOVERED_SPECS = json.loads((ROOT / "data/khs_policy_recovered_document_facts.json").read_text(encoding="utf-8"))
ALL_SPECS = [*SPECS, *RECOVERED_SPECS]
KST = ZoneInfo("Asia/Seoul")
REVISION = "source-facts-correction-v1"
_raw_saver = None
for root in (ROOT, ROOT.parent):
    if (root / "scripts/source_blob_store.py").exists():
        _raw_saver = run_path(str(root / "scripts/source_blob_store.py"))["save_raw"]
        break


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", html.unescape(value))
    return re.sub(r"\s+", " ", re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", value)).strip().casefold()


def fingerprint(spec: dict) -> str:
    return hashlib.sha256(f"{REVISION}|{spec['key']}".encode()).hexdigest()[:16]


def spec_digest(spec: dict) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def matching_spec(item: dict) -> dict | None:
    address = str(item.get("link") or "").split("?", 1)[0].rstrip("/")
    title = normalize(str(item.get("original_title") or item.get("title") or ""))
    day = str(item.get("published_kst") or item.get("publication_date") or "")[:10]
    for spec in ALL_SPECS:
        urls = [spec["url"], *spec.get("fetch_urls", []), *(x["url"] for x in spec.get("supplements", []))]
        if address in {url.rstrip("/") for url in urls}:
            return spec
        if spec.get("title_pattern") and day in {"2026-12-30", "2026-12-31", "2027-01-01"}:
            if normalize(spec["title_pattern"]) in title:
                return spec
    return None


GENERIC_TITLES = {
    "트럼프 대통령 발언, 시장 영향 정책 신호",
    "중국 상무부, 전략 품목 수출금지·관세 정책 변화",
    "FCC, 통신·주파수·위성 규제 문서 공표",
    "미국, 전력망·송전·계통연계 정책 변화 공표",
}
GENERIC_CORES = (
    "직접 발언이 관세, 수출통제, 금리·달러",
    "전략 품목의 수출 금지·일시 중단·허가제 또는 관세·반덤핑 조치를 발표하거나 준비",
    "회사별 마진·현금예치율·정산지시가 실제 미국향 수출 채산성을 바꿀 수 있는",
    "관세·통관 집행 변화는 수입 원가, 가격전가, 공급망 재배치",
    "FCC 통신·주파수·위성 규제 문서는 통신 인프라 정책 시간표",
    "원전 인허가, 핵연료, 신규 원전, AI 데이터센터 전력수요가 정책 시간표로 공식화되는지",
)


def generic_reason(title: str, core: str) -> str:
    if any(value in title for value in GENERIC_TITLES):
        return "generic_policy_title"
    if re.search(r"한국산 제품 반덤핑·상계관세 (?:예비결정|최종결정) 공표", title):
        return "generic_trade_remedy_title"
    if any(value in core for value in GENERIC_CORES):
        return "generic_policy_core"
    return ""


class SourceTextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = []
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "nav", "header", "footer", "aside"}:
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if tag in self.hidden:
            self.hidden = self.hidden[:len(self.hidden) - 1 - self.hidden[::-1].index(tag)]

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def extract_text(data: bytes, url: str) -> str:
    if data.startswith(b"%PDF"):
        from pypdf import PdfReader
        return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    charset = re.search(rb"charset\s*=\s*[\"']?([\w-]+)", data[:8192], re.I)
    encoding = charset.group(1).decode("ascii") if charset else "utf-8"
    if encoding.lower() in {"gb2312", "gbk"}:
        encoding = "gb18030"
    text = data.decode(encoding, errors="strict")
    parser = SourceTextParser()
    parser.feed(text)
    return " ".join(parser.parts)


def fetch_evidence(url: str, folder: Path, index: int) -> tuple[str, dict]:
    record = {"url": url, "retrieved_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    try:
        with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0 (KHS policy verification)"}), timeout=18) as response:
            data = response.read(10_000_001)
            if len(data) > 10_000_000:
                raise ValueError("Source response exceeds bounded evidence limit")
            record.update(status=response.status, final_url=response.url)
        path = folder / f"source-{index}.raw"
        if _raw_saver:
            _raw_saver(path, data)
        else:
            # Remote runners have no desktop blob store. Never overwrite evidence.
            with path.open("xb") as stream:
                stream.write(data)
        record.update(raw_path=str(path), sha256=hashlib.sha256(data).hexdigest())
        return extract_text(data, url), record
    except Exception as exc:
        record.update(status=getattr(exc, "code", None), error=f"{type(exc).__name__}: {exc}")
        return "", record


def source_errors(spec: dict, texts: list[str]) -> list[str]:
    sources = [spec, *spec.get("supplements", [])]
    if len(texts) != len(sources):
        return ["missing_source"]
    errors = []
    for index, (source, text) in enumerate(zip(sources, texts)):
        body = normalize(text)
        if source.get("text_sha256") and hashlib.sha256(body.encode()).hexdigest() != source["text_sha256"]:
            errors.append(f"source_{index}:material_conditions_changed")
        for phrase in source["assertions"]:
            if normalize(phrase) not in body:
                errors.append(f"source_{index}:missing:{phrase}")
        for check in source.get("material_spans", []):
            start = body.find(normalize(check["start"]))
            stop = body.find(normalize(check["end"]), start + 1) if start >= 0 else -1
            if start < 0 or stop < 0:
                errors.append(f"source_{index}:material_span_missing")
            elif hashlib.sha256(body[start:stop].encode()).hexdigest() != check["sha256"]:
                errors.append(f"source_{index}:material_conditions_changed")
        for company, rate in source.get("company_rates", []):
            if not re.search(re.escape(normalize(company)) + r"[^0-9]{0,100}" + re.escape(rate) + r"(?!\d)", body):
                errors.append(f"source_{index}:company_rate_mismatch:{company}")
    if spec["key"].startswith("kr-welded"):
        body = normalize(texts[0])
        for company, rate in (("hyundai steel pipe co., ltd", "1.11"), ("seah steel corporation", "0.59"),
                              ("aju besteel", "0.81"), ("eew korea", "0.81"), ("husteel", "0.81"),
                              ("kumkang kind", "0.81"), ("nexteel", "0.81")):
            if not re.search(re.escape(company) + r"[^0-9]{0,100}" + re.escape(rate) + r"(?!\d)", body):
                errors.append(f"company_rate_mismatch:{company}")
    return errors


def build_profile(spec: dict, texts: list[str], evidence: list[dict]) -> dict:
    errors = source_errors(spec, texts)
    if errors:
        raise ValueError("; ".join(errors))
    return {
        "title": spec["original_title"], "title_ko": spec["headline"],
        "source": spec["source"], "link": spec["url"], "source_body": texts[0],
        "publication_date": spec["date"], "published_kst": "",
        "body_verified": True, "official_direct_verified": spec["official"],
        "status": "공식 확인" if spec["official"] else "공식 확인 전",
        "importance": "상", "matched": {"document_facts": [spec["key"]]},
        "policy_event_key": spec["key"], "fingerprint": fingerprint(spec),
        "policy_plain_summary": spec["core"], "impacts": ["돈 버는 능력", "시간표"],
        "sectors": ["무역·산업·금융 정책"], "paths": ["원문 조치", "법적 단계", "적용 시간표"],
        "document_fact_key": spec["key"], "document_fact_digest": spec_digest(spec),
        "document_fact_evidence": evidence,
        "document_fact_supplements": texts[1:],
    }


def verified_spec(item: dict) -> dict | None:
    for spec in ALL_SPECS:
        if (item.get("document_fact_key") == spec["key"] and item.get("body_verified") is True
                and item.get("document_fact_digest") == spec_digest(spec)
                and item.get("policy_plain_summary") == spec["core"]
                and item.get("title_ko") == spec["headline"]
                and item.get("link") == spec["url"]
                and not source_errors(spec, [str(item.get("source_body") or ""),
                                             *item.get("document_fact_supplements", [])])):
            return spec
    return None


def verify_live(spec: dict) -> dict | None:
    folder = ROOT / "out" / "policy_document_evidence" / (dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + "-" + uuid.uuid4().hex[:8])
    folder.mkdir(parents=True)
    records, texts = [], []
    for source in [spec, *spec.get("supplements", [])]:
        text = ""
        for url in source.get("fetch_urls", [source["url"]]):
            for attempt in range(min(2, max(1, int(source.get("fetch_attempts", 1))))):
                candidate, evidence = fetch_evidence(url, folder, len(records))
                evidence["attempt"] = attempt + 1
                records.append(evidence)
                if candidate:
                    break
            missing = [p for p in source["assertions"] if normalize(p) not in normalize(candidate)]
            if candidate and not missing:
                text = candidate
                break
            evidence["verification_error"] = "source_body_missing_or_changed"
        texts.append(text)
    errors = source_errors(spec, texts)
    manifest = {"event_key": spec["key"], "status": "withheld" if errors else "verified", "errors": errors, "sources": records}
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if errors:
        print(f"policy_document_facts=withheld key={spec['key']} errors={errors}")
        return None
    return build_profile(spec, texts, records)


def collect_unseen(seen: dict, now: dt.datetime, *, requested: bool = False) -> list[dict]:
    if not requested and not (dt.date(2026, 12, 31) <= now.date() <= dt.date(2027, 1, 3)):
        return []
    result = []
    for spec in SPECS:
        if fingerprint(spec) in seen:
            continue
        profile = verify_live(spec)
        if profile:
            result.append(profile)
    return result


def render_lines(item: dict) -> list[str]:
    spec = verified_spec(item)
    if not spec:
        raise ValueError("Policy fact profile lost its verified source binding")
    lines = [f"- 핵심: {spec['core']}", "", f"- 적용 대상: {spec['scope']}", "", "- 조건·예외:"]
    lines.extend(f"  • {line}" for line in spec["conditions"])
    lines.extend(["", "- 타임라인:", *(f"  • {line}" for line in spec["timeline"]), "", f"- 범위 주의: {spec['limit']}", f"- 다음 확인: {spec['next']}"])
    if not spec["official"]:
        lines.append("- 확인 상태: Reuters 보도 확인·최종 서명 법률 전문 직접 대조 전.")
    return lines


if __name__ == "__main__":
    profiles = collect_unseen({}, dt.datetime.now(KST), requested=True)
    path = ROOT / "out" / "policy_document_facts_verification.json"
    path.write_text(json.dumps(profiles, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"verified": len(profiles), "expected": len(SPECS), "output": str(path)}, ensure_ascii=True))
    raise SystemExit(0 if len(profiles) == len(SPECS) else 1)
