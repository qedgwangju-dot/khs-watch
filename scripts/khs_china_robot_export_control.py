"""Identity and source checks for MOFCOM/GACC's legged-robot notice."""

from __future__ import annotations

import datetime as dt
import html
from html.parser import HTMLParser
import re


RULE_KEY = "china_mofcom_2026_legged_robot_export_controls"
EVENT_KEY = "china-mofcom-gacc-2026-63-legged-robot-export-control-announced"
OFFICIAL_URL = (
    "https://www.mofcom.gov.cn/zcfb/dwmygl/art/2026/"
    "art_4eb550b2111c437ba73954be696bd8f9.html"
)
ANNOUNCED = dt.date(2026, 11, 30)
EFFECTIVE = dt.date(2026, 12, 29)


class _MofcomArticleParser(HTMLParser):
    """Extract only MOFCOM's designated article, excluding navigation links."""

    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.depth and dict(attrs).get("ergodic") == "article":
            self.depth = 1
        elif self.depth and tag not in self.VOID_TAGS:
            self.depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self.depth and tag not in self.VOID_TAGS:
            self.depth -= 1

    def handle_data(self, data: str) -> None:
        if self.depth:
            self.parts.append(data)


def extract_mofcom_article(raw: str) -> str:
    parser = _MofcomArticleParser()
    parser.feed(raw or "")
    return "".join(parser.parts)


def is_notice_63_listing(title: str, link: str) -> bool:
    """The detailed trusted-policy lane owns this notice, including mirrors."""
    text = re.sub(r"\s+", "", html.unescape(title))
    return (
        "2026年第63号" in text
        and "腿式机器人" in text
        and "出口管制" in text
    ) or link.rstrip("/") == OFFICIAL_URL


def official_body_verified(raw: str) -> bool:
    """Verify identity and every material factual claim used in the alert."""
    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw or "", re.I | re.S)
    title = re.sub(r"\s+", "", html.unescape(title_match.group(1) if title_match else ""))
    text = re.sub(r"\s+", "", extract_mofcom_article(raw))
    markers = (
        "腿式机器人", "2B905.a", "2B905.b",
        "2D905", "2E905", "2026年11月30日", "2026年12月29日",
        "关节最大扭矩大于200N·m", "关节最大扭矩密度大于100N·m/kg",
        "专门设计用于所有类型的腿式机器人", "不能拼接成2B905.a项所管制物项的单足或双足机器人",
        "申请许可",
    )
    return "2026年第63号" in title and "腿式机器人" in title and all(marker in text for marker in markers)


def is_baseline_reprint(item: dict) -> bool:
    """Identify only contemporaneous reports of the announced base notice."""
    title = re.sub(r"\s+", " ", str(item.get("title") or "")).lower()
    day = str(item.get("published_kst") or "")[:10]
    if not "2026-11-30" <= day <= "2026-12-02":
        return False
    if any(term in title for term in ("amend", "amendment", "lift", "waiver", "suspend", "撤销", "暂停", "연기", "철회", "유예", "변경")):
        return False
    return (
        any(term in title for term in ("china", "chinese", "중국", "中,", "中，", "中 ", "中国"))
        and any(term in title for term in ("robot", "로봇", "机器人"))
        and any(term in title for term in ("export", "수출", "出口"))
        and any(term in title for term in ("legged", "leg", "wheel", "walking", "보행", "29", "腿式", "足式"))
    )
