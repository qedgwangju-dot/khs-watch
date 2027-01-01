"""Concise first-screen layout without deleting the verified policy evidence."""
from __future__ import annotations

import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

FIELD = re.compile(r"^-\s*([^:]+):\s*(.*)$")
SOURCE = re.compile(r"^-\s*(?:출처|원문/출처|근거·교차검증):")
LIMITATION = re.compile(r"않|아니|제외|예외|미정|미확정|제안|검토|초안|발의|이상|이하|초과|미만|모두|동시에")


@lru_cache(maxsize=1)
def reviewed_briefs() -> list[dict]:
    path = Path(__file__).resolve().parents[1] / "data/khs_policy_display_briefs.json"
    return json.loads(path.read_text(encoding="utf-8"))


def reviewed_rows(article: str) -> list[str] | None:
    try:
        from khs_policy_document_facts import ALL_SPECS, normalize, spec_digest
    except ImportError:
        from scripts.khs_policy_document_facts import ALL_SPECS, normalize, spec_digest
    body = normalize(article)
    for brief in reviewed_briefs():
        spec = next((s for s in ALL_SPECS if s["key"] == brief["key"]), None)
        if not spec or spec["url"] not in article or spec_digest(spec) != brief["source_spec_digest"]:
            continue
        required = [spec["headline"], spec["core"], spec["scope"], spec["limit"], spec["next"],
                    *spec["conditions"], *spec["timeline"]]
        if all(normalize(value) in body for value in required):
            return [f"- {label}: {value}" for label, value in brief["rows"]]
    return None


def _fields(lines: list[str]) -> dict[str, list[str]]:
    fields, current = {}, ""
    for line in lines:
        match = FIELD.match(line)
        if match:
            current = match[1]
            fields.setdefault(current, [])
            if match[2]:
                fields[current].append(match[2])
        elif current and line.strip():
            fields[current].append(re.sub(r"^\s*[•·]\s*", "", line).strip())
    return fields


def extractive_rows(lines: list[str]) -> list[str]:
    """Use complete source sentences; keep limiting language with the core claim."""
    fields = _fields(lines)
    cores = fields.get("핵심") or fields.get("핵심 변화") or fields.get("핵심 내용") or []
    if not cores:
        return []
    core = cores[0]
    sentences = re.split(r"(?<=[다요][.!?])\s+", core)
    if len(core) > 260 and len(sentences) > 2:
        core = " ".join(s for i, s in enumerate(sentences) if i < 2 or LIMITATION.search(s))
    rows = ["- 핵심: " + core]
    for labels in (("적용 대상", "대상", "적용 범위"), ("조건·예외", "예외", "범위 주의")):
        label = next((name for name in labels if fields.get(name)), None)
        if label and len(fields[label][0]) <= 180:
            rows.append(f"- {label}: {fields[label][0]}")
    for value in fields.get("타임라인", [])[-2:]:
        rows.append("- 일정: " + value)
    for value in fields.get("확인 상태", []):
        if re.search(r"확인 전|미확인|분석|언론", value):
            rows.append("- 확인 상태: " + value)
    return rows


def article_plan(article: str) -> dict | None:
    if len(article) < 900 or not re.match(r"^\d+\.\s", article):
        return None
    heading, *lines = article.splitlines()
    footer = [line for line in lines if SOURCE.match(line) or line.startswith("정책 워치 · ")]
    details = [line for line in lines if line not in footer]
    rows = reviewed_rows(article) or extractive_rows(details)
    if not rows:
        return None
    front = "\n".join([heading, *rows])
    if len(front) >= len(article) * .8:
        return None
    # Verbatim facts already visible in the preview must not repeat in the quote.
    promoted = Counter(rows)
    remaining = []
    for line in details:
        if promoted[line]:
            promoted[line] -= 1
        else:
            remaining.append(line)
    return {"front": front, "details": "\n".join(remaining).strip(), "footer": "\n".join(footer)}


def render_article_parts(plan: dict, render, limit: int) -> list[str]:
    """Balance each expandable blockquote, including multi-message policies."""
    front, footer = render(plan["front"]), render(plan["footer"])
    label = "세부 조건·예외·이전 경과"
    opening, closing = "<blockquote expandable>", "</blockquote>"

    def page(content: str, first: bool) -> str:
        quote = opening + label + "\n" + render(content) + closing
        return "\n\n".join(x for x in ((front if first else "세부 내용 계속"), quote, (footer if first else "")) if x)

    complete = page(plan["details"], True)
    if len(complete) <= limit:
        return [complete]
    units = []
    for paragraph in re.split(r"\n\s*\n", plan["details"]):
        if len(page(paragraph, False)) <= limit:
            units.append(paragraph)
        else:
            units.extend(paragraph.splitlines())
    output, current, first = [], "", True
    for unit in units:
        candidate = (current + "\n\n" + unit).strip() if current else unit
        if len(page(candidate, first)) <= limit:
            current = candidate
            continue
        if current:
            output.append(page(current, first))
            current, first = "", False
        elif first:
            intro = "\n\n".join(x for x in (front, footer) if x)
            if len(intro) > limit:
                raise ValueError("policy_brief_exceeds_telegram_limit")
            output.append(intro)
            first = False
        if len(page(unit, first)) > limit:
            raise ValueError("policy_field_exceeds_telegram_limit: preserve source text for review")
        current = unit
    if current:
        output.append(page(current, first))
    return output
