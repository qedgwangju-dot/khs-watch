#!/usr/bin/env python3
"""Telegram-first GAMEJOA preopen radar runner.

This keeps source collection in the strict runner, then renders only the
decision-ready Korean core radar for Telegram.
"""

from __future__ import annotations

import importlib.util
import datetime as dt
import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path

import gamejoa_market_materiality as market_materiality
from gamejoa_seen_state_codec import decode_seen_state, dumps_seen_state


STRICT_PATH = Path(__file__).with_name("gamejoa_preopen_news_radar_strict_runner.py")
spec = importlib.util.spec_from_file_location("gamejoa_strict_radar", STRICT_PATH)
strict = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(strict)
base = strict.base
SEEN_PATH = base.ROOT / "data" / "gamejoa_preopen_news_radar_seen.json"
VERIFIED_EVENT_ALIAS_PATH = base.ROOT / "data" / "gamejoa_verified_event_aliases.json"
VERIFIED_CORE_RECEIPTS_PATH = base.ROOT / "data" / "gamejoa_verified_core_receipts.json"
DELIVERY_PATH = base.OUT / "gamejoa_preopen_news_radar_delivery.json"

ISSUER_ALERT_WINDOW = dt.timedelta(hours=24)
ISSUER_ALERT_CAP = 2
ISSUER_HARD_CATALYST_OVERAGE = 1
VERIFIED_DISTINCT_ISSUER_EVENT_TYPES = frozenset({
    "ai_chip_deployment", "capital_participation", "capacity_supply_contract",
    "commercial_delivery", "commercial_order", "construction_order",
    "coupang_quarterly_earnings",
    "dated_public_supply_package", "humanoid_product_launch",
    "industrial_development_mou", "industrial_product_milestone",
    "issuer_quarterly_earnings", "korean_data_center_grid_rule",
    "legislative_action", "license",
    "listing_suspension_ruling", "merger_agreement", "named_supply_order",
    "nvidia_ceo_departure", "politician_equity_trade_policy_overlap",
    "project_safety_assessment",
    "public_energy_supply_assurance", "regulatory_package", "research_award",
    "robot_dram_demand_outlook", "scoped_anonymous_order",
    "site_development_mou", "sk_honam_project_statement", "solidigm_ipo",
    "us_treasury_yield_shock",
})
MARKET_ISSUER_ALIASES = {
    "samsung_electronics": ("삼성전자", "Samsung Electronics", "005930"),
    "sk_hynix": ("SK하이닉스", "하이닉스", "하닉", "SK hynix", "000660"),
    "hanmi_semiconductor": ("한미반도체", "Hanmi Semiconductor", "042700"),
    "samsung_electro_mechanics": ("삼성전기", "Samsung Electro-Mechanics", "009150"),
    "samsung_sdi": ("삼성SDI", "Samsung SDI", "006400"),
    "lg_electronics": ("LG전자", "LG Electronics", "066570"),
    "lg_energy_solution": ("LG에너지솔루션", "LG엔솔", "373220"),
    "lg_chemical": ("LG화학", "LG Chem", "051910"),
    "hyundai_motor": ("현대차", "현대자동차", "Hyundai Motor", "005380"),
    "kia": ("기아", "Kia", "000270"),
    "hyundai_mobis": ("현대모비스", "Hyundai Mobis", "012330"),
    "hd_hyundai_heavy": ("HD현대중공업", "현대중공업", "329180"),
    "hd_korea_shipbuilding": ("HD한국조선해양", "한국조선해양", "009540"),
    "hanwha_ocean": ("한화오션", "Hanwha Ocean", "042660"),
    "hanwha_aerospace": ("한화에어로스페이스", "Hanwha Aerospace", "012450"),
    "hanwha_systems": ("한화시스템", "Hanwha Systems", "272210"),
    "doosan_enerbility": ("두산에너빌리티", "Doosan Enerbility", "034020"),
    "doosan_robotics": ("두산로보틱스", "Doosan Robotics", "454910"),
    "hyundai_rotem": ("현대로템", "Hyundai Rotem", "064350"),
    "lig_nex1": ("LIG넥스원", "LIG Nex1", "079550"),
    "korea_aerospace": ("한국항공우주", "Korea Aerospace", "047810"),
    "posco_holdings": ("POSCO홀딩스", "포스코홀딩스", "POSCO Holdings", "005490"),
    "eco_pro_bm": ("에코프로비엠", "EcoPro BM", "247540"),
    "eco_pro": ("에코프로", "EcoPro", "086520"),
    "celltrion": ("셀트리온", "Celltrion", "068270"),
    "alteogen": ("알테오젠", "Alteogen", "196170"),
    "naver": ("네이버", "NAVER", "035420"),
    "kakao": ("카카오", "Kakao", "035720"),
    "kb_financial": ("KB금융", "KB Financial", "105560"),
    "shinhan_financial": ("신한지주", "신한금융", "055550"),
    "hana_financial": ("하나금융지주", "하나금융", "086790"),
    "woori_financial": ("우리금융지주", "우리금융", "316140"),
    "jb_financial": ("JB금융지주", "JB금융", "175330"),
    "korean_air": ("대한항공", "Korean Air", "003490"),
    "sk_innovation": ("SK이노베이션", "SK Innovation", "096770"),
    "s_oil": ("에쓰오일", "S-Oil", "010950"),
    "korea_zinc": ("고려아연", "Korea Zinc", "010130"),
    "nvidia": ("엔비디아", "NVIDIA", "NVDA"),
    "amd": ("AMD", "Advanced Micro Devices"),
    "micron": ("마이크론", "Micron", "MU"),
    "broadcom": ("브로드컴", "Broadcom", "AVGO"),
    "tsmc": ("TSMC", "Taiwan Semiconductor"),
    "intel": ("인텔", "Intel", "INTC"),
    "qualcomm": ("퀄컴", "Qualcomm", "QCOM"),
    "microsoft": ("마이크로소프트", "Microsoft", "MSFT"),
    "alphabet": ("알파벳", "구글", "Alphabet", "Google", "GOOGL", "GOOG"),
    "meta": ("메타", "Meta Platforms", "META"),
    "apple": ("애플", "Apple Inc", "AAPL"),
    "amazon": ("아마존", "Amazon.com", "Amazon Web Services", "AWS", "AMZN"),
    "tesla": ("테슬라", "Tesla", "TSLA"),
    "oracle": ("오라클", "Oracle", "ORCL"),
    "cisco": ("시스코", "Cisco", "CSCO"),
    "dell": ("Dell", "DELL"),
}


def load_seen_state() -> dict:
    if not SEEN_PATH.exists():
        return {"seen": {}, "updated_at_kst": ""}
    try:
        payload = decode_seen_state(json.loads(SEEN_PATH.read_text(encoding="utf-8")))
    except Exception as exc:
        raise RuntimeError(f"Cannot safely load GAMEJOA sent-history state: {SEEN_PATH}") from exc
    # The remote merge preserves the archive. Only migrate active aliases so
    # an expired title cannot win setdefault over a more recent receipt.
    active = {"seen": payload["seen"].copy()}
    as_of = parse_seen_time(payload.get("updated_at_kst"))
    if as_of and as_of.tzinfo:
        prune_seen_state(active, as_of)
    migrate_seen_title_aliases(active)
    migrate_seen_verified_event_aliases(active)
    migrate_seen_verified_core_receipts(active)
    payload["seen"].update(active["seen"])
    return payload


def save_seen_state(state: dict, now) -> None:
    SEEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at_kst"] = now.isoformat(timespec="seconds")
    SEEN_PATH.write_text(dumps_seen_state(state), encoding="utf-8")


def parse_seen_time(value: str | None):
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value)
    except Exception:
        pass
    match = re.fullmatch(
        r"\s*(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일"
        r"(?:\s*[월화수목금토일]요일)?\s*(오전|오후)\s*"
        r"(\d{1,2}):(\d{2})(?::(\d{2}))?\s*",
        str(value),
    )
    if not match:
        return None
    year, month, day = (int(match.group(index)) for index in (1, 2, 3))
    hour, minute = int(match.group(5)), int(match.group(6))
    second = int(match.group(7) or 0)
    if hour < 1 or hour > 12:
        return None
    hour %= 12
    if match.group(4) == "오후":
        hour += 12
    try:
        return dt.datetime(year, month, day, hour, minute, second, tzinfo=base.KST)
    except ValueError:
        return None


def digest_seen(value: str) -> str:
    return hashlib.sha256(base.norm(value).encode("utf-8")).hexdigest()[:24]


def canonical_article_url(value: str) -> str:
    """Keep article-identifying parameters; drop only known tracking fields."""
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return value
    query = [(key, val) for key, val in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
             if not key.lower().startswith("utm_")
             and not (parsed.hostname in {"www.etoday.co.kr", "etoday.co.kr"}
                      and key.lower() == "trc" and val == "main_list_pick")
             and not (key.lower() == "input" and val == "1195m")
             and not (key.lower() in {"ref", "cp"} and val in {"naver", "nv"})]
    return urllib.parse.urlunsplit(("https", parsed.netloc.lower(), parsed.path,
                                  urllib.parse.urlencode(sorted(query)), ""))


def korean_market_move_theme(alert: dict) -> str:
    title = str(alert.get("source_title") or alert.get("original_news") or alert.get("news") or "")
    if "코스닥" not in title or not any(term in title for term in ("코스피", "천피", "증시")):
        return ""
    move = re.search(r"코스닥\s*([+-]?\d+(?:\.\d+)?)\s*%", title)
    if not move:
        return ""
    catalysts = [term for term in ("마이크론", "반도체 수출", "엔비디아", "관세", "유가", "환율", "금리") if term in title]
    if not catalysts:
        return ""
    published_day = str(alert.get("published") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published_day):
        return ""
    return f"korea_market_move:{published_day}:kosdaq:{move.group(1)}:{'+'.join(catalysts)}"


def korean_bond_demand_theme(alert: dict) -> str:
    title = str(alert.get("source_title") or alert.get("original_news") or alert.get("news") or "")
    if "수요예측" not in title:
        return ""
    issuer = re.match(r"^\s*([가-힣A-Za-z0-9&·]{2,24})\s*,", title)
    multiple = re.search(r"(?:모집(?:예정액)?\s*)?(\d+(?:\.\d+)?)\s*배", title)
    published_day = str(alert.get("published") or "")[:10]
    if not issuer or not multiple or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published_day):
        return ""
    return f"korea_bond_demand:{published_day}:{base.norm(issuer.group(1))}:{multiple.group(1)}"


def korean_joint_ceo_theme(alert: dict) -> str:
    title = str(alert.get("source_title") or alert.get("original_news") or alert.get("news") or "")
    if "공동대표" not in title:
        return ""
    company = re.match(r"^\s*([가-힣A-Za-z0-9&·]{2,24})\s*,", title)
    names = re.search(r"([가-힣]{2,4})\s*[·ㆍ]\s*([가-힣]{2,4})\s*공동대표", title)
    published_day = str(alert.get("published") or "")[:10]
    if not company or not names or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published_day):
        return ""
    people = "+".join(sorted((names.group(1), names.group(2))))
    return f"korea_joint_ceo:{published_day}:{base.norm(company.group(1))}:{people}"


def macro_release_theme(alert: dict) -> str:
    """Merge publisher variants of one released macro series and reference period."""
    title = str(alert.get("source_title") or alert.get("original_news") or alert.get("news") or "")
    lowered = title.lower()
    body_verified = bool(alert.get("body_verified"))
    if body_verified and (outlook := market_materiality.bok_core_inflation_outlook_key(
            title, market_materiality.source_reported_body(str(alert.get("source_body") or "")),
            str(alert.get("published") or ""))):
        return outlook
    if body_verified and (official := market_materiality.korea_cpi_release(title, str(alert.get("source_body") or ""))):
        return official["key"]
    core = str(alert.get("telegram_core_fact") or "") if body_verified else ""
    release_text = f"{title} {core}".lower()
    indicators = {
        "pce": ("pce", "개인소비지출"),
        "cpi": ("cpi", "소비자물가"),
        "ppi": ("ppi", "생산자물가", "도매물가"),
    }
    indicator = next((name for name, aliases in indicators.items() if any(
        re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", release_text) for alias in aliases
    )), "")
    countries = {
        "us": ("미국", "美", "u.s.", "us "),
        "china": ("중국", "中", "china"),
        "japan": ("일본", "日", "japan"),
        "eurozone": ("유로존", "eurozone"),
        "korea": ("한국", "국내", "korea"),
    }
    country = next((name for name, aliases in countries.items() if any(
        alias.lower() in release_text for alias in aliases
    )), "")
    source_context = ""
    if not country and body_verified:
        source_context = " ".join(str(alert.get(field) or "") for field in (
            "source_body", "source_abstract", "telegram_core_fact",
        ))
        if (
            re.search(r"국가데이터처|통계청|한국은행", source_context)
            and not re.search(r"부산|대구|인천|광주|대전|울산|세종|충북|충남|전북|전남|경북|경남|제주", title)
        ):
            country = "korea"
    month_pattern = r"(?<!\d)(1[0-2]|[1-9])월"
    month_match = re.search(month_pattern, core) if core else None
    if not month_match:
        month_match = re.search(month_pattern, title)
    if not month_match and body_verified:
        if not source_context:
            source_context = " ".join(str(alert.get(field) or "") for field in (
                "source_body", "source_abstract",
            ))
        month_match = re.search(
            month_pattern + r"\s*(?:소비자\s*물가|개인소비지출|생산자\s*물가|(?:근원\s*)?(?:cpi|pce|ppi))",
            source_context,
            re.I,
        )
    published = parse_seen_time(str(alert.get("published") or ""))
    if re.search(r"(?:상승|하락|증가|감소)\s*(?:예상|전망)", f"{title} {core}"):
        return ""
    rate_text = core if body_verified and core else title
    rates = sorted(set(
        format(float(value), ".12g")
        for value in re.findall(r"([+-]?\d+(?:\.\d+)?)\s*%", rate_text)
    ))
    released_value = bool(re.search(
        r"발표|기록|집계|상승했다|하락했다|상승했다고|하락했다고|rose|fell|reported|released",
        title if not core else f"{title} {core}", re.I,
    ))
    has_release_rate = bool(rates) and (bool(re.search(
        r"상승|하락|증가|감소|발표|기록|집계|↑|↓|rose|fell|reported|released", title, re.I,
    )) or (body_verified and released_value))
    if not (indicator and country and month_match and published and has_release_rate):
        return ""
    month = int(month_match.group(1))
    year = published.year - (month > published.month)
    revision = "revision" if re.search(r"수정치|정정|재개정|\brevised\b|\brevision\b", title, re.I) else "release"
    basis = "core" if "근원" in release_text or re.search(r"\bcore\b", release_text) else "headline"
    comparison = "mom" if re.search(r"전월|전달|\bmom\b", release_text, re.I) else "headline"
    return f"macro_release:{country}:{indicator}:{year}-{month:02d}:{basis}:{comparison}:{revision}:{'+'.join(rates)}"


def verified_trade_theme(alert: dict) -> str:
    """Same sourced trade fact and quantities, without merging changed purchases."""
    if not alert.get("body_verified"):
        return ""
    core = str(alert.get("telegram_core_fact") or "")
    body = str(alert.get("source_body") or alert.get("source_abstract") or "")
    day = str(alert.get("published") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or not re.search(r"(?:주식|지분).{0,30}(?:매수|매입|매도)", core):
        return ""
    amounts = sorted(set(re.sub(r"[\s,]", "", value) for value in re.findall(
        r"(\d[\d,]*(?:만\s*\d[\d,]*)?)\s*주(?:를|을)?\s*(?:장내(?:에서)?\s*)?(?:매수|매입|매도|사들)", body,
    )))
    if not amounts:
        return ""
    fact = re.sub(r"(?<=\d)\.(?=\d)", "decimal", core.lower())
    fact = re.sub(r"[^a-z0-9가-힣%+\-]", "", fact)
    return f"verified_trade:{day}:{fact}:{'+'.join(amounts)}"


def canonical_alert_for_seen(alert: dict) -> dict:
    """Overridden by the final renderer so cross-source stories share a key."""
    return alert


def canonical_edition_title(title: str) -> str:
    return re.sub(r"\s*[\[(](?:종합(?:\s*\d+보)?|\d+보|상보|속보)[\])]\s*$", "", title).strip()


def normalized_telegram_core(alert: dict) -> str:
    if not alert.get("body_verified"):
        return ""
    core = base.norm(alert.get("telegram_core_fact") or alert.get("summary") or alert.get("core"))
    return core if len(core) >= 50 and not core.startswith("공개된 제목에 따르면") else ""


def _edaily_edition(url: str) -> str:
    """The TV extract and the full web story share a case-insensitive NewsId."""
    parsed = urllib.parse.urlsplit(url)
    if (parsed.hostname, parsed.path.lower()) not in {
        ("tv.edaily.co.kr", "/news/newsread"), ("www.edaily.co.kr", "/news/read"),
    }:
        return ""
    ids = [v for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True) if k.lower() == "newsid"]
    return ids[0] if len(ids) == 1 and re.fullmatch(r"\d{14,20}", ids[0]) else ""


def _edition_excerpt_digests(alert: dict) -> set[str]:
    body = market_materiality.source_reported_body(str(alert.get("source_body") or ""))
    return {digest_seen(market_materiality.canonical_source_fact(text))
            for s in market_materiality.source_sentences(body)[:10] if re.search(r"\d", s)
            for text in (s, re.sub(r"^\d{1,2}일\s+(?=\S+에\s*따르면)", "", s))}


def same_publisher_edition(current: dict, prior: dict) -> bool:
    """Compare the printed claim, not a shared issuer or a general topic."""
    if not current.get("body_verified") or not (prior.get("body_verified") or prior.get("source_body_digest")):
        return False
    titles = [str(a.get("source_title") or "") for a in (current, prior)]
    if not titles[0] or titles[0][:4] != titles[1][:4]:
        return False
    if re.search(r"정정|오보|수정|속보|번복|철회|부인|반박|취소|변경|추가|확정|최종", " ".join(titles)):
        return False
    names = [re.sub(r"\s+|\.{2,}|…", "", re.sub(r"\[[가-힣A-Za-z]{2,12}\]\s*$", "", t)) for t in titles]
    if len(names[0]) < 14 or names[0] != names[1]:
        return False
    urls = [str(a.get("link") or "") for a in (current, prior)]
    if not all(urls) or urls[0] == urls[1]:
        return False
    rows = [market_materiality.source_sentences(str(a.get("telegram_core_fact") or "")) for a in (current, prior)]
    if not all(len(r) >= 2 for r in rows):
        return False
    first, other = (market_materiality.canonical_source_fact(r[0]) for r in rows)
    if first != other or len(first) < 35 or not re.search(r"\d", first):
        return False
    tails = [" ".join(r[1:]) for r in rows]
    if re.search(r"정정|번복|취소|오보|부인|철회|반박|변경|추가|신규|확정|조정했|제재|합의|발효|"
                 r"(?:상향|하향)(?!세)|지연|승인|완료|공시|계약|수주|발주|체결|전망치|결정|중단|재개", " ".join(tails)):
        return False
    edition = _edaily_edition(urls[0])
    if edition and edition == _edaily_edition(urls[1]):
        # A matching ID cannot veto a corrected figure. The full edition
        # must still carry the quantitative evidence shown by the short one.
        if urllib.parse.urlsplit(urls[0]).hostname == urllib.parse.urlsplit(urls[1]).hostname:
            return False
        if urllib.parse.urlsplit(urls[0]).hostname == "tv.edaily.co.kr":
            evidence = set(prior.get("source_edition_excerpts") or ()) or _edition_excerpt_digests(prior)
            return bool(evidence) and all(
                digest_seen(market_materiality.canonical_source_fact(s)) in evidence
                for s in rows[0][1:] if re.search(r"\d", s)
            )
        body = market_materiality.canonical_source_fact(str(current.get("source_body") or ""))
        return all(market_materiality.canonical_source_fact(s) in body for s in rows[1] if re.search(r"\d", s))
    day = str(current.get("published") or "")[:10]
    if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day)
            or day != str(prior.get("source_published_kst") or prior.get("published") or "")[:10]
            or urllib.parse.urlsplit(urls[0]).hostname != urllib.parse.urlsplit(urls[1]).hostname):
        return False
    # Re-edited explainers may use different per-unit calculations. They
    # are not revised orders, actual factory output or a new forecast.
    return bool(
        re.search(r"\d+(?:조|억|만)원", first)
        and all(re.search(r"통상|일반적|원판당|장당|단위당|층마다", t)
                and re.search(r"수율|생산량|양품|불량률|효율", t)
                and not re.search(r"억원|조원|달러|\d\s*(?:년|월|분기)|실제|달성|목표|집계|전망|발표|출하했|가동", t)
                for t in tails)
    )


def alert_seen_keys(alert: dict, *, canonical: dict | None = None) -> list[str]:
    if canonical is None:
        try:
            canonical = canonical_alert_for_seen(alert)
        except Exception:
            canonical = alert
    keys: list[str] = []

    def add(prefix: str, value: str | None) -> None:
        text = base.norm(value or "")
        if not text:
            return
        keys.append(f"{prefix}:{digest_seen(text)}")

    link = str(canonical.get("link") or alert.get("link") or "")
    if "news.google.com/rss/articles" not in link:
        add("link", link)
        add("link", canonical_article_url(link))
    add(
        "event",
        str(canonical.get("supply_chain_theme") or alert.get("supply_chain_theme") or ""),
    )
    add("event", macro_release_theme(canonical))
    add("event", verified_trade_theme(canonical))
    add("event", market_materiality.source_event_identity(canonical))
    add("fact", market_materiality.verified_source_fact_identity(canonical))
    for fact_key in market_materiality.verified_source_fact_keys(canonical):
        add("source_fact", fact_key)
    add("core", normalized_telegram_core(canonical))
    add("title", str(canonical.get("news") or alert.get("news") or ""))
    add("original", str(canonical.get("original_news") or alert.get("original_news") or ""))
    for value in (canonical.get("news"), canonical.get("source_title"), canonical.get("original_news")):
        add("title", canonical_edition_title(str(value or "")))
    return list(dict.fromkeys(keys))


def alert_issuer_keys(alert: dict) -> list[str]:
    """Return recognized public issuers named in the headline, not background text."""
    headline = base.norm(" ".join(
        str(alert.get(field) or "")
        for field in ("source_title", "original_news", "news", "title")
    ))
    if not headline:
        return []
    return [
        issuer for issuer, aliases in MARKET_ISSUER_ALIASES.items()
        if any(
            re.search(
                rf"(?<![a-z0-9]){re.escape(base.norm(alias))}(?![a-z0-9])",
                headline,
            )
            if re.search(r"[a-z0-9]", base.norm(alias))
            else base.norm(alias) in headline
            for alias in aliases
        )
    ]


def issuer_event_signature(alert: dict) -> str:
    identity = market_materiality.source_event_identity(alert)
    if identity:
        return identity
    fact_identity = market_materiality.verified_source_fact_identity(alert)
    if fact_identity:
        return fact_identity
    link = canonical_article_url(str(alert.get("link") or ""))
    return link or base.norm(str(alert.get("source_title") or alert.get("news") or ""))


def verified_distinct_issuer_event(alert: dict) -> bool:
    if not alert.get("body_verified"):
        return False
    identity = market_materiality.source_event_identity(alert)
    parts = identity.split(":")
    return (
        len(parts) >= 4
        and parts[:2] == ["source_event", "v2"]
        and parts[2] in VERIFIED_DISTINCT_ISSUER_EVENT_TYPES
    )


def apply_issuer_frequency_cap(alerts: list[dict], now) -> tuple[list[dict], list[dict]]:
    """Limit live volume per named issuer while permitting one new hard catalyst."""
    state = load_seen_state()
    seen = state.setdefault("seen", {})
    cutoff = now - ISSUER_ALERT_WINDOW
    events_by_issuer: dict[str, dict[str, dict]] = {}

    for entry in seen.values():
        if not isinstance(entry, dict):
            continue
        last_seen = parse_seen_time(entry.get("last_seen_kst"))
        if not last_seen or last_seen < cutoff or last_seen > now + dt.timedelta(minutes=5):
            continue
        issuer_keys = entry.get("issuer_keys")
        if not isinstance(issuer_keys, list) or not issuer_keys:
            issuer_keys = alert_issuer_keys(entry)
        if not issuer_keys:
            continue
        signature = str(entry.get("issuer_event_signature") or "")
        if not signature:
            signature = str(entry.get("source_event_identity") or entry.get("source_fact_identity") or "")
        if not signature:
            signature = canonical_article_url(str(entry.get("link") or ""))
        if not signature:
            signature = base.norm(str(entry.get("source_title") or entry.get("title") or ""))
        if not signature:
            continue
        event = {
            "signature": signature,
            "event_type": str(entry.get("issuer_event_type") or ""),
        }
        for issuer in issuer_keys:
            events_by_issuer.setdefault(str(issuer), {}).setdefault(signature, event)

    kept: list[dict] = []
    suppressed: list[dict] = []
    for alert in alerts:
        issuer_keys = alert_issuer_keys(alert)
        if not issuer_keys:
            kept.append(alert)
            continue

        signature = issuer_event_signature(alert)
        event_type = market_materiality.source_event_identity(alert).split(":")[2:3]
        event_type_value = event_type[0] if event_type else ""
        is_distinct_hard_event = verified_distinct_issuer_event(alert)
        blocking_issuers = []
        for issuer in issuer_keys:
            issuer_events = events_by_issuer.setdefault(issuer, {})
            if signature in issuer_events:
                blocking_issuers.append(issuer)
                continue
            issuer_cap = ISSUER_ALERT_CAP + (
                ISSUER_HARD_CATALYST_OVERAGE if is_distinct_hard_event else 0
            )
            if len(issuer_events) >= issuer_cap:
                blocking_issuers.append(issuer)
                continue
            if issuer_events and not is_distinct_hard_event:
                blocking_issuers.append(issuer)

        if blocking_issuers:
            held = dict(alert)
            held["_exclusion_reason"] = "issuer_frequency_cap_24h"
            held["_issuer_frequency_keys"] = sorted(set(blocking_issuers))
            held["_issuer_event_signature"] = signature
            suppressed.append(held)
            continue

        kept.append(alert)
        event = {"signature": signature, "event_type": event_type_value}
        for issuer in issuer_keys:
            events_by_issuer.setdefault(issuer, {})[signature] = event

    return kept, suppressed


def migrate_seen_title_aliases(state: dict) -> None:
    """Add canonical title aliases for state written before canonical keys existed."""
    seen = state.setdefault("seen", {})
    processed = set()
    for entry in list(seen.values()):
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title") or "")
        if not base.norm(title):
            continue
        # Sent history stores multiple alias keys for one receipt. Their key
        # inputs are identical, and setdefault preserves the first receipt.
        signature = (title, str(entry.get("link") or ""),
                     str(entry.get("source_event_identity") or ""),
                     str(entry.get("source_fact_identity") or ""),
                     tuple(entry.get("source_fact_keys") or ()),
                     str(entry.get("source_published_kst") or ""),
                     str(entry.get("first_seen_kst") or ""))
        if signature in processed:
            continue
        processed.add(signature)
        alias = f"title:{digest_seen(title)}"
        seen.setdefault(alias, dict(entry))
        seen.setdefault(f"title:{digest_seen(canonical_edition_title(title))}", dict(entry))
        link = str(entry.get("link") or "")
        if link and "news.google.com/rss/articles" not in link:
            seen.setdefault(f"link:{digest_seen(canonical_article_url(link))}", dict(entry))
        source_identity = str(entry.get("source_event_identity") or "") or market_materiality.source_event_identity({
            "source_title": title,
            "published": entry.get("source_published_kst") or entry.get("first_seen_kst") or "",
        })
        if source_identity:
            seen.setdefault(f"event:{digest_seen(source_identity)}", dict(entry))
        fact_identity = str(entry.get("source_fact_identity") or "")
        if fact_identity:
            seen.setdefault(f"fact:{digest_seen(fact_identity)}", dict(entry))
        for fact_key in entry.get("source_fact_keys") or []:
            seen.setdefault(f"source_fact:{digest_seen(fact_key)}", dict(entry))
        market_theme = korean_market_move_theme({
            "source_title": title,
            "published": entry.get("first_seen_kst"),
        })
        if market_theme:
            seen.setdefault(f"event:{digest_seen(market_theme)}", dict(entry))
        bond_theme = korean_bond_demand_theme({
            "source_title": title,
            "published": entry.get("first_seen_kst"),
        })
        if bond_theme:
            seen.setdefault(f"event:{digest_seen(bond_theme)}", dict(entry))
        ceo_theme = korean_joint_ceo_theme({
            "source_title": title,
            "published": entry.get("first_seen_kst"),
        })
        if ceo_theme:
            seen.setdefault(f"event:{digest_seen(ceo_theme)}", dict(entry))
        macro_theme = macro_release_theme({
            "source_title": title,
            "published": entry.get("first_seen_kst"),
        })
        if macro_theme:
            seen.setdefault(f"event:{digest_seen(macro_theme)}", dict(entry))


def seen_entries_by_proof_url(seen: dict, proofs: list[dict]) -> dict[str, list[dict]]:
    urls = {canonical_article_url(str(proof.get("link") or "")) for proof in proofs}
    urls.discard("")
    result = {url: [] for url in urls}
    for entry in seen.values():
        if not isinstance(entry, dict) or not entry.get("link"):
            continue
        url = canonical_article_url(str(entry["link"]))
        if url in result:
            result[url].append(entry)
    return result


def migrate_seen_verified_event_aliases(state: dict) -> None:
    """Upgrade historical sent receipts only with audited source-event evidence."""
    if not VERIFIED_EVENT_ALIAS_PATH.exists():
        return
    proofs = json.loads(VERIFIED_EVENT_ALIAS_PATH.read_text(encoding="utf-8"))
    seen = state.setdefault("seen", {})
    indexed = seen_entries_by_proof_url(seen, proofs.get("entries", []))
    for proof in proofs.get("entries", []):
        identity = str(proof.get("source_event_identity") or "")
        published = parse_seen_time(proof.get("source_published_kst"))
        if not (
            (identity.startswith("source_event:v1:us:equity_close:")
             or (re.fullmatch(r"source_event:v2:(?:hbm_production|bok_annual_guidance|unsigned_chip_bill|ex_dividend_report|"
                              r"priced_disclosure|policy_meeting|public_survey|institutional_release|capacity_booking|"
                                 r"project_schedule|project_profit_guidance|port_annual_forecast|monthly_port_throughput|staged_acquisition|industrial_profit_yoy|krx_index_print|military_list_action|financial_blockchain_sandbox|growth_fund_sectors|income_tax_indexation_plan|income_tax_fiscal_estimate|sovereign_issuance_plan|ceasefire_attack_warning):[0-9a-f]{64}", identity)
                 and proof.get("source_body_digest"))
             or (re.fullmatch(r"source_event:v2:(?:shareholder_approval_revocation|annual_etf_release|board_share_cancellation|reported_port_casualties|completed_asset_transfer|agricultural_support_package|monthly_industrial_activity|monthly_retail_sales|takeover_board_vote):[0-9a-f]{64}", identity)
                 and proof.get("source_body_digest"))
             or re.fullmatch(r"source_event:v2:(?:wti_settlement|lh_provisional_capex|kr_budget_passage|fss_payment_fee_release|iran_economic_pressure_statement|local_investment_award|reported_tour_gross|diesel_cargo_diversion|customs_export_support_plan|ticker_merger_agreement|named_vessel_boarding|executive_share_purchase|agency_approved_budget|sector_preliminary_earnings|factory_acquisition_plan|bok_industry_loans):[0-9a-f]{64}", identity)
             or re.fullmatch(r"source_event:v2:(?:fsc_market_stability_renewal|korea_monthly_cpi|bok_core_outlook|funding_round|overseas_abs_issue|license_claim|assembly_winddown):[0-9a-f]{64}", identity)
             or re.fullmatch(r"source_event:v2:(?:license|odd_lot_rule|merger_agreement|broker_earnings|commercial_order|commercial_delivery|named_supply_order|dated_public_supply_package|scoped_anonymous_order|construction_order|regulatory_package|industrial_product_milestone|legislative_action|industrial_development_mou|capacity_supply_contract|industrial_adoption|site_development_mou|project_safety_assessment|conditional_remittance|listing_suspension_ruling|capital_participation|research_award|analyst_target|industrial_route_study|conditional_index_outlook|intraday_equity|cumulative_foreign_sales|macro_model_report|issuer_quarterly_earnings):[0-9a-f]{64}", identity)) and published
            and re.fullmatch(r"[0-9a-f]{64}", str(proof.get("source_body_sha256") or ""))
            and (not proof.get('source_body_digest') or re.fullmatch(r'[0-9a-f]{64}', str(proof['source_body_digest'])))
            and proof.get("run_id") and proof.get("message_id")
        ):
            raise ValueError("Invalid verified event-alias evidence")
        if proof.get('source_supply_terms'):
            terms_digest = hashlib.sha256(json.dumps(proof['source_supply_terms'], ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
            if identity != f'source_event:v2:named_supply_order:{terms_digest}':
                raise ValueError('Verified supply terms do not match the event identity')
        if proof.get("source_issuance_terms"):
            terms_digest = hashlib.sha256(json.dumps(proof["source_issuance_terms"], sort_keys=True).encode()).hexdigest()
            if identity != f"source_event:v2:sovereign_issuance_plan:{terms_digest}":
                raise ValueError("Verified issuance terms do not match the event identity")
        if proof.get("source_acquisition_terms"):
            digest = hashlib.sha256(json.dumps(proof["source_acquisition_terms"], sort_keys=True).encode()).hexdigest()
            if identity != f"source_event:v2:staged_acquisition:{digest}":
                raise ValueError("Verified acquisition terms do not match the event identity")
        # A discovery-side equivalence references another article's receipt;
        # it cannot create sent history for the still-unsent source.
        if 'receipt_source' in proof:
            continue
        proof_url = canonical_article_url(proof["link"])
        for entry in list(indexed.get(proof_url, [])):
            first_seen = parse_seen_time(entry.get("first_seen_kst")) if isinstance(entry, dict) else None
            if not first_seen or first_seen < published:
                continue
            if base.norm(canonical_edition_title(str(entry.get("title") or ""))) != base.norm(canonical_edition_title(proof["source_title"])):
                continue
            if proof.get('source_body_digest') and entry.get('source_body_digest') != proof['source_body_digest']:
                continue
            existing_identity = str(entry.get("source_event_identity") or "")
            if existing_identity and existing_identity != identity:
                continue
            entry["source_event_identity"] = identity
            if proof.get('source_supply_terms'):
                entry['source_supply_terms'] = proof['source_supply_terms']
            if proof.get("source_issuance_terms"):
                entry["source_issuance_terms"] = proof["source_issuance_terms"]
            if proof.get("source_acquisition_terms"):
                entry["source_acquisition_terms"] = proof["source_acquisition_terms"]
            entry.setdefault("source_published_kst", proof["source_published_kst"])
            key = f"event:{digest_seen(identity)}"
            if key not in seen:
                seen[key] = {
                    **entry, "source_event_identity": identity,
                    "source_published_kst": proof["source_published_kst"],
                    "event_alias_evidence_run_id": proof["run_id"],
                    "event_alias_evidence_message_id": proof["message_id"],
                }
                indexed[proof_url].append(seen[key])


def migrate_seen_verified_core_receipts(state: dict) -> None:
    """Restore a core key only for an independently audited Telegram receipt."""
    if not VERIFIED_CORE_RECEIPTS_PATH.exists():
        return
    proofs = json.loads(VERIFIED_CORE_RECEIPTS_PATH.read_text(encoding="utf-8"))
    seen = state.setdefault("seen", {})
    indexed = seen_entries_by_proof_url(seen, proofs.get("entries", []))
    for proof in proofs.get("entries", []):
        published = parse_seen_time(proof.get("source_published_kst"))
        core = base.norm(proof.get("telegram_core_fact"))
        if not (published and proof.get("run_id") and proof.get("message_id")
                and len(core) >= 50 and core.endswith(".")
                and re.fullmatch(r"[0-9a-f]{64}", str(proof.get("source_body_sha256") or ""))
                and re.fullmatch(r"[0-9a-f]{64}", str(proof.get("source_body_digest") or ""))):
            raise ValueError("Invalid verified core-receipt evidence")
        proof_url = canonical_article_url(proof["link"])
        for entry in list(indexed.get(proof_url, [])):
            first_seen = parse_seen_time(entry.get("first_seen_kst")) if isinstance(entry, dict) else None
            if not first_seen or first_seen < published:
                continue
            if base.norm(canonical_edition_title(str(entry.get("title") or ""))) != base.norm(
                canonical_edition_title(proof["source_title"])
            ):
                continue
            if entry.get("source_body_digest") != proof["source_body_digest"]:
                continue
            key = f"core:{digest_seen(core)}"
            if key not in seen:
                seen[key] = {
                    **entry,
                    "core_alias_evidence_run_id": proof["run_id"],
                    "core_alias_evidence_message_id": proof["message_id"],
                }
                indexed[proof_url].append(seen[key])


def prune_seen_state(state: dict, now) -> None:
    ttl_days = max(1, int(os.getenv("GAMEJOA_RADAR_SEEN_TTL_DAYS", "14")))
    cutoff = now - dt.timedelta(days=ttl_days)
    seen = state.setdefault("seen", {})
    for key, value in list(seen.items()):
        if not isinstance(value, dict):
            continue
        # merge_entry retains the earliest first_seen across delivery cycles.
        # The current TTL starts at the most recent acknowledged delivery.
        stamp = parse_seen_time(value.get("last_seen_kst"))
        if not stamp or not stamp.tzinfo or stamp > now + dt.timedelta(minutes=5):
            stamp = parse_seen_time(value.get("first_seen_kst"))
        if stamp and stamp.tzinfo and stamp < cutoff:
            seen.pop(key, None)


def seen_entry_has_lane(entry: object, lane: str) -> bool:
    """Treat pre-lane state as seen everywhere to prevent legacy repeats."""
    if not isinstance(entry, dict):
        return True
    lanes = entry.get("lanes")
    if isinstance(lanes, dict):
        return lane in lanes or "legacy" in lanes
    if isinstance(lanes, list):
        return lane in lanes or "legacy" in lanes
    return True


def recent_seen_event_entries(seen: dict, now, lane: str) -> list[dict]:
    cutoff = now - dt.timedelta(hours=36)
    unique: dict[tuple[str, str, str], dict] = {}
    for entry in seen.values():
        if not isinstance(entry, dict) or (lane not in {"live", "all"} and not seen_entry_has_lane(entry, lane)):
            continue
        last_seen = parse_seen_time(entry.get("last_seen_kst"))
        if not last_seen or last_seen < cutoff or last_seen > now + dt.timedelta(minutes=5):
            continue
        title = str(entry.get("source_title") or entry.get("title") or entry.get("news") or "").strip()
        fact = str(entry.get("telegram_core_fact") or entry.get("summary") or entry.get("core") or "").strip()
        if not title:
            continue
        # Older successful-send receipts stored only the display title. Keep
        # those as a conservative cross-publisher duplicate signal for 36h.
        legacy_title_only = not fact and not entry.get("source_body_digest")
        if legacy_title_only:
            fact = title
        if not fact:
            continue
        key = (base.norm(title), base.norm(fact), str(entry.get("source_published_kst") or ""))
        unique.setdefault(key, {**entry, "source_title": title, "telegram_core_fact": fact,
                                "_legacy_title_only": legacy_title_only})
    return sorted(unique.values(), key=lambda row: str(row.get("last_seen_kst") or ""), reverse=True)[:250]


def repeated_attack_commentary(current: dict, prior: dict) -> bool:
    """Suppress only a later, unconfirmed overture about an already sent action."""
    if (not current.get("body_verified") or not current.get("telegram_core_fact")
            or not (prior.get("source_body_digest") or prior.get("body_verified"))):
        return False
    title = str(current.get("source_title") or "")
    if "준비" not in title:
        return False
    body = str(current.get("source_body") or "")
    claim = market_materiality.unconfirmed_talks_after_attack(title, body)
    if not claim:
        return False
    old = str(prior.get("source_title") or "")
    target, official = claim[:2]
    if official not in old or market_materiality.reported_attack_target(old) != target:
        return False
    left = parse_seen_time(current.get("published"))
    right = parse_seen_time(prior.get("source_published_kst") or prior.get("published"))
    if not (left and right and left.tzinfo and right.tzinfo and dt.timedelta() <= left - right <= dt.timedelta(hours=18)):
        return False
    if re.search(r"위협|위기|가능성|검토|계획|예고|임박|할\s*경우|경고|하지\s*않", old):
        return False
    return not market_materiality.attack_followup_is_material(str(current["telegram_core_fact"]))


def repeated_truce_statement(current: dict, prior: dict) -> bool:
    """Compare a shorter dispatch with a previously delivered, attributed statement."""
    title = str(current.get("source_title") or "")
    if "휴전" not in title or not current.get("body_verified") or not current.get("telegram_core_fact"):
        return False
    previous = str(prior.get("source_title") or "")
    if "휴전" not in previous or not (prior.get("body_verified") or prior.get("source_body_digest")):
        return False
    left = parse_seen_time(str(current.get("published") or ""))
    right = parse_seen_time(str(prior.get("source_published_kst") or prior.get("published") or ""))
    if not (left and right and left.tzinfo and right.tzinfo) or abs(left - right) > dt.timedelta(hours=36):
        return False
    shown = title + " " + str(current.get("telegram_core_fact") or "")
    if re.search(r"추가|[2-9]차|두\s*번째|재차|새로|정정|철회|부인|반박|오보|정전|난방|단수|피해|정유|증가|확대|새\s*공습|다시\s*공격|"
                 r"발전소|전력|송전|에너지|항만|공급|수출|원전|제재|유가|가스|합의|연장|발효", shown):
        return False

    def signature(headline: str, evidence: str) -> tuple:
        holiday = re.search(r"성탄절?|크리스마스|부활절|새해", headline)
        if not holiday or not re.search(r"휴전.{0,8}(?:끝|종료|만료|직후)", headline):
            return ()
        text = headline + " " + evidence
        counts = set(re.findall(r"탄도\s*미사일\s*(\d+)\s*발", text))
        if (len(counts) != 1 or "젤렌스키" not in text
                or not re.search(r"북한산\s*(?:탄도\s*)?미사일", text)
                or not re.search(r"러시아|\b러\b", text)
                or not re.search(r"우크라|키이우|키예프", text)
                or not re.search(r"휴전.{0,14}(?:1|한)\s*시간", text)):
            return ()
        return (re.sub(r"성탄절|크리스마스", "성탄", holiday[0]), counts.pop())

    old = signature(previous, str(prior.get("telegram_core_fact") or ""))
    return bool(old and old == signature(title, str(current.get("source_body") or "")[:1400]))


def _seen_match_trace(link: str, event: str, body: str, entries: list[dict], rule: str) -> dict:
    """Link a suppressed candidate to its receipts without logging article text or URLs."""
    def marker(url: str) -> str:
        return hashlib.sha256(url.encode("utf-8")).hexdigest()[:24] if url else ""

    previous = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        try:
            prior_link = canonical_article_url(str(entry.get("link") or ""))
        except ValueError:
            prior_link = ""
        # Aliases for a single receipt are not independent observations.
        prior = previous.setdefault(marker(prior_link), set())
        if event and entry.get("source_event_identity") == event:
            prior.add("event")
        if body and entry.get("source_body_digest") == body:
            prior.add("body")
        if link and link == prior_link:
            prior.add("url")
        if rule == "quantified_reprint":
            prior.add("reprint")
        if rule == "same_dated_issuance_plan":
            prior.add("issuance_plan")
    return {"candidate": marker(link), "rule": rule, "prior": {k: sorted(v) for k, v in previous.items()}}


def filter_previously_seen_alerts(
    alerts: list[dict],
    now,
    lane: str = "live",
) -> tuple[list[dict], list[dict]]:
    state = load_seen_state()
    prune_seen_state(state, now)
    seen = state.setdefault("seen", {})
    fresh: list[dict] = []
    skipped: list[dict] = []
    recent = recent_seen_event_entries(seen, now, "all") if alerts else []
    for alert in alerts:
        canonical = canonical_alert_for_seen(alert)
        keys = alert_seen_keys(alert, canonical=canonical)
        identity = market_materiality.source_event_identity(alert)
        fact_identity = market_materiality.verified_source_fact_identity(canonical)
        body_digest = market_materiality.verified_source_body_digest(canonical)
        verified_fact_keys = market_materiality.verified_source_fact_keys(canonical)
        supply_terms = market_materiality.named_supply_order_observation(
            str(canonical.get('source_title') or canonical.get('news') or ''),
            str(canonical.get('source_body') or '') if canonical.get('body_verified') else '',
            str(canonical.get('published') or ''),
        )
        issuance_terms = market_materiality.sovereign_issuance_observation(
            str(canonical.get("source_title") or canonical.get("news") or ""),
            str(canonical.get("source_body") or "") if canonical.get("body_verified") else "",
            str(canonical.get("published") or ""),
        )
        fact_keys = [f"source_fact:{digest_seen(key)}" for key in verified_fact_keys]
        acquisition_terms = market_materiality.staged_acquisition_terms(
            str(canonical.get("source_title") or ""),
            str(canonical.get("source_body") or "") if canonical.get("body_verified") else "",
            str(canonical.get("published") or ""),
        )
        candidate_core = normalized_telegram_core(canonical)
        # A sourced change of amount/stage may keep the same title or URL.
        # Its structured identity must outrank older coarse title/link keys.
        structured_match_keys = ([f"event:{digest_seen(identity)}"] if identity else
                                 [f"fact:{digest_seen(fact_identity)}"] if fact_identity else [])
        core_match_keys = [key for key in keys if key.startswith("core:")]
        matching_entries = [seen[key] for key in structured_match_keys if key in seen]
        if identity.startswith(market_materiality.KOREA_SELLOFF_PREFIX):
            # Legacy day keys could describe a market-share forecast with
            # background stock moves, not a market selloff at all.
            matching_entries = [
                entry for entry in matching_entries
                if market_materiality.domestic_selloff_headline(
                    str(entry.get("source_title") or entry.get("title") or ""))
            ]
        match_rule = "event" if identity else "fact"
        if not matching_entries and identity.startswith("source_event:v1:us:equity_close:") and body_digest:
            matching_entries = [entry for entry in recent if entry.get("source_body_digest")
                                and str(entry.get("source_event_identity") or "").split(":change=", 1)[0]
                                == identity.split(":change=", 1)[0]]
            if matching_entries:
                match_rule = "same_us_session_close"
        if not matching_entries and acquisition_terms and body_digest:
            matching_entries = [entry for entry in recent if entry.get("source_body_digest")
                                and market_materiality.same_staged_acquisition(
                                    acquisition_terms, entry.get("source_acquisition_terms") or {})]
            if matching_entries:
                match_rule = "same_staged_acquisition"
        if not matching_entries and issuance_terms and body_digest:
            for entry in recent:
                if not entry.get("source_body_digest"):
                    continue
                prior_terms = entry.get("source_issuance_terms") or market_materiality.sovereign_issuance_observation(
                    str(entry.get("source_title") or entry.get("title") or ""),
                    str(entry.get("telegram_core_fact") or ""),
                    str(entry.get("source_published_kst") or ""),
                )
                if market_materiality.same_sovereign_issuance_plan(issuance_terms, prior_terms):
                    matching_entries = [entry]
                    match_rule = "same_dated_issuance_plan"
                    break
        if not matching_entries and identity.startswith(market_materiality.REPORTED_MARKET_PREFIXES):
            # Earlier receipts lack these structured keys. Match only evidence
            # actually shown in a body-verified delivery, never a candidate URL.
            for entry in recent:
                if not entry.get("source_body_digest"):
                    continue
                prior = market_materiality.reported_market_event(
                    entry["source_title"], entry["telegram_core_fact"], str(entry.get("source_published_kst") or ""),
                )
                if prior == identity:
                    matching_entries = [entry]
                    match_rule = "reconstructed_event"
                    break
        if not structured_match_keys and not matching_entries:
            matching_entries = [seen[key] for key in keys if key in seen]
            match_rule = "alias"
        core_matching_entries = [seen[key] for key in core_match_keys if key in seen]
        coarse_entries = [seen[key] for key in keys if key in seen
                          and key.startswith(("link:", "title:", "original:"))
                          and isinstance(seen[key], dict)]
        revision_families = ('source_event:v2:factory_acquisition_plan:', 'source_event:v2:agency_approved_budget:',
                             'source_event:v2:bok_industry_loans:', 'source_event:v2:staged_acquisition:')
        candidate_link = canonical_article_url(str(canonical.get("link") or ""))
        structured_source_revision = any(
            identity and prior_identity and identity != prior_identity
            and any(identity.startswith(family) and prior_identity.startswith(family) for family in revision_families)
            and candidate_link and candidate_link == canonical_article_url(str(entry.get('link') or ''))
            and body_digest and prior_digest and body_digest != prior_digest
            for entry in coarse_entries
            for prior_identity in [str(entry.get('source_event_identity') or '')]
            for prior_digest in [str(entry.get('source_body_digest') or '')]
        )
        if not matching_entries and body_digest and alert.get("body_verified"):
            candidate_core = normalized_telegram_core(canonical)
            day = str(canonical.get("published") or "")[:10]
            lead = market_materiality.reported_lead_claim(
                str(canonical.get("source_title") or ""), str(canonical.get("telegram_core_fact") or "")
            ) if not identity and len(day) == 10 else ""
            for entry in recent:
                prior_digest = str(entry.get("source_body_digest") or "")
                prior_fact = str(entry.get("source_fact_identity") or "")
                prior_link = canonical_article_url(str(entry.get("link") or ""))
                prior_core = base.norm(str(entry.get("telegram_core_fact") or ""))
                prior_identity = str(entry.get('source_event_identity') or '')
                if (structured_source_revision and identity != prior_identity and prior_digest != body_digest
                        and any(identity.startswith(family) and prior_identity.startswith(family)
                                for family in revision_families)):
                    continue
                same_verified_fact = bool(
                    fact_identity and prior_fact == fact_identity
                    and not identity.startswith('source_event:v2:sector_final_earnings:')
                )
                same_verified_body = prior_digest == body_digest
                same_link_and_core = bool(
                    candidate_link and candidate_link == prior_link
                    and candidate_core and candidate_core == prior_core
                )
                repeated_lead = bool(
                    lead and prior_digest and not prior_identity
                    and day == str(entry.get("source_published_kst") or "")[:10]
                    and lead == market_materiality.reported_lead_claim(entry["source_title"], entry["telegram_core_fact"])
                )
                if same_verified_fact:
                    match_rule = "verified_fact"
                elif same_verified_body:
                    match_rule = "verified_body"
                elif same_link_and_core:
                    match_rule = "link_and_core"
                elif repeated_lead:
                    match_rule = "lead"
                elif repeated_truce_statement(canonical, entry):
                    match_rule = "attributed_statement"
                elif repeated_attack_commentary(canonical, entry):
                    match_rule = "attack_commentary"
                elif not identity and not prior_identity and same_publisher_edition(canonical, entry):
                    match_rule = "publisher_edition"
                else:
                    continue
                matching_entries = [entry]
                break
        if not matching_entries and body_digest:
            # A rule upgrade is not a new event, even when fact kinds change.
            match_rule = "unchanged_body"
            matching_entries = [entry for entry in coarse_entries
                                if entry.get("source_body_digest") == body_digest]
        if (not matching_entries and not identity and body_digest
                and (evidence := market_materiality.reprint_evidence(canonical, stored=False))):
            for entry in recent:
                if (not entry.get("source_event_identity")
                        and market_materiality.same_quantified_reprint(canonical, entry, evidence)):
                    matching_entries = [entry]
                    match_rule = "quantified_reprint"
                    break
        if not matching_entries and identity.startswith('source_event:v2:named_supply_order:') and supply_terms:
            match_rule = "supply_order"
            matching_entries = [entry for entry in recent
                                if str(entry.get('source_event_identity') or '').startswith('source_event:v2:named_supply_order:')
                                and market_materiality.same_named_supply_order(supply_terms, entry.get('source_supply_terms') or {})]
        if not identity and fact_keys and not matching_entries:
            # A shorter syndication may omit a previously sent secondary fact.
            # An added fact must remain fresh; matching just one is insufficient.
            if all(key in seen for key in fact_keys):
                matching_entries = [seen[key] for key in fact_keys]
                match_rule = "all_facts"
        if (identity or fact_identity) and not matching_entries:
            # Legacy receipts without sufficient event terms still protect
            # their exact URL/title. They cannot prove a material revision.
            match_rule = "legacy_receipt"
            matching_entries = [entry for entry in coarse_entries
                                if not entry.get("source_body_digest")
                                and (not entry.get("source_fact_identity")
                                     or canonical_article_url(str(entry.get("link") or ""))
                                     == canonical_article_url(str(canonical.get("link") or "")))
                                and not (entry.get("source_event_identity")
                                         or market_materiality.source_event_identity({"source_title": entry.get("title", "")}))]
        structured_revision = structured_source_revision
        if not matching_entries and coarse_entries:
            candidate_fact_keys = set(verified_fact_keys)
            for entry in coarse_entries:
                entry_event_identity = str(entry.get("source_event_identity") or "")
                entry_fact_identity = str(entry.get("source_fact_identity") or "")
                entry_fact_keys = set(entry.get("source_fact_keys") or [])
                entry_core = base.norm(str(entry.get("telegram_core_fact") or ""))
                core_reflects_revision = bool(candidate_core and entry_core and candidate_core != entry_core)
                if identity and entry_event_identity:
                    if identity != entry_event_identity and core_reflects_revision:
                        structured_revision = True
                        break
                    # A stable event identity is stronger than incidental
                    # extraction differences between two versions.
                    continue
                if (fact_identity and entry_fact_identity and fact_identity != entry_fact_identity
                        and core_reflects_revision):
                    structured_revision = True
                    break
                if (candidate_fact_keys and entry_fact_keys and candidate_fact_keys > entry_fact_keys
                        and core_reflects_revision):
                    structured_revision = True
                    break
        if not matching_entries and not structured_revision and body_digest and candidate_core:
            candidate_link = canonical_article_url(str(canonical.get("link") or ""))
            for entry in recent:
                prior_link = canonical_article_url(str(entry.get("link") or ""))
                prior_digest = str(entry.get("source_body_digest") or "")
                prior_core = base.norm(str(entry.get("telegram_core_fact") or ""))
                if (candidate_link and candidate_link == prior_link and prior_digest
                        and prior_digest != body_digest and prior_core
                        and prior_core != base.norm(candidate_core)):
                    structured_revision = True
                    break
        if not matching_entries and not structured_revision:
            # A verified body revision outranks a stale generated summary.
            # Otherwise an identical core remains a useful duplicate receipt
            # for publisher rewrites that lack a common URL or event identity.
            matching_entries = core_matching_entries
            match_rule = "core"
        if (not matching_entries and not structured_revision
                and body_digest and alert.get("body_verified")):
            candidate_title = str(
                canonical.get("source_title") or canonical.get("original_news") or canonical.get("news") or ""
            )
            candidate_fact = str(canonical.get("telegram_core_fact") or "")
            for entry in recent:
                prior_title = str(entry.get("source_title") or "")
                if entry.get("_legacy_title_only"):
                    same_event = market_materiality.same_headline_event(candidate_title, prior_title)
                else:
                    same_event = market_materiality.same_headline_event(
                        candidate_title,
                        prior_title,
                        candidate_fact,
                        str(entry.get("telegram_core_fact") or ""),
                    )
                if not same_event:
                    continue
                entry_event_identity = str(entry.get("source_event_identity") or "")
                if identity and entry_event_identity and identity != entry_event_identity:
                    # Similar headlines may describe a later deadline, stage,
                    # counterparty, quantity, or other source-backed revision.
                    if candidate_core != base.norm(str(entry.get("telegram_core_fact") or "")):
                        continue
                match_rule = "headline"
                matching_entries = [entry]
                break
        if matching_entries:
            trace = _seen_match_trace(candidate_link, identity, body_digest, matching_entries, match_rule)
            print("GAMEJOA radar receipt match: " + json.dumps(trace, separators=(",", ":")))
            skipped.append(alert)
            continue
        alert = dict(alert)
        alert["_seen_keys"] = keys
        fresh.append(alert)
    if skipped:
        print(f"GAMEJOA radar: skipped_seen_alerts={len(skipped)} lane={lane}")
    return fresh, skipped


def filter_alerts_for_run_mode(classified: list[dict], now, live_mode: bool) -> tuple[list[dict], list[dict]]:
    """Suppress the same source event across live and preopen lanes.

    A body-verified factual revision remains eligible because its structured
    event identity differs from the receipt for the earlier version.
    """
    if live_mode:
        return filter_previously_seen_alerts(classified, now, "live")
    digest_alerts, skipped = filter_previously_seen_alerts(classified, now, "preopen")
    print(f"GAMEJOA radar: preopen_digest_cross_lane_repeats_suppressed={len(skipped)}")
    return digest_alerts, skipped


def record_seen_alerts(alerts: list[dict], now) -> None:
    if not alerts:
        return
    state = load_seen_state()
    prune_seen_state(state, now)
    seen = state.setdefault("seen", {})
    lane = "live" if os.getenv("RADAR_RUN_MODE", "").strip().lower() == "live" else "preopen"
    seen_at = now.isoformat(timespec="seconds")
    for alert in alerts:
        canonical = canonical_alert_for_seen(alert)
        keys = list(dict.fromkeys([*(alert.get("_seen_keys") or []), *alert_seen_keys(alert, canonical=canonical)]))
        issuer_keys = alert_issuer_keys(alert)
        event_identity = market_materiality.source_event_identity(alert)
        event_type_parts = event_identity.split(":")
        event_type = event_type_parts[2] if len(event_type_parts) >= 4 and event_type_parts[:2] == ["source_event", "v2"] else ""
        event_signature = event_identity or issuer_event_signature(alert)
        # URL, title and fact aliases all prove the same delivered article.
        # Do not re-render its source summary for every alias after sending.
        supply_terms = {
            field: value for field, value in market_materiality.named_supply_order_observation(
                str(alert.get('source_title') or alert.get('news') or ''),
                str(alert.get('source_body') or '') if alert.get('body_verified') else '',
                str(alert.get('published') or ''),
            ).items() if field != 'source_excerpt'
        }
        fact_identity = market_materiality.verified_source_fact_identity(canonical)
        fact_keys = market_materiality.verified_source_fact_keys(canonical)
        body_digest = market_materiality.verified_source_body_digest(canonical)
        issuance_terms = market_materiality.sovereign_issuance_observation(
            str(canonical.get("source_title") or canonical.get("news") or ""),
            str(canonical.get("source_body") or "") if canonical.get("body_verified") else "",
            str(canonical.get("published") or ""),
        )
        edition = (_edition_excerpt_digests(canonical)
                   if body_digest and _edaily_edition(str(canonical.get("link") or "")) else set())
        reprint = market_materiality.reprint_evidence(canonical, stored=True) if body_digest and not event_identity else {}
        acquisition_terms = market_materiality.staged_acquisition_terms(
            str(canonical.get("source_title") or ""),
            str(canonical.get("source_body") or "") if canonical.get("body_verified") else "",
            str(canonical.get("published") or ""),
        )
        for key in keys:
            existing = seen.get(key) if isinstance(seen.get(key), dict) else {}
            raw_lanes = existing.get("lanes")
            if isinstance(raw_lanes, dict):
                lanes = dict(raw_lanes)
            elif isinstance(raw_lanes, list):
                lanes = {name: existing.get("first_seen_kst") or seen_at for name in raw_lanes}
            else:
                lanes = {"legacy": existing.get("first_seen_kst") or seen_at} if existing else {}
            lanes[lane] = seen_at
            seen[key] = {
                **existing,
                "first_seen_kst": existing.get("first_seen_kst") or seen_at,
                "last_seen_kst": seen_at,
                "lanes": lanes,
                "title": alert.get("news") or alert.get("original_news") or "",
                "source_title": (alert.get("source_title") or alert.get("original_news")
                                 or alert.get("news") or alert.get("title") or ""),
                "telegram_core_fact": (alert.get("telegram_core_fact") or alert.get("summary")
                                       or alert.get("core") or ""),
                "source": alert.get("publisher") or alert.get("source") or "",
                "link": alert.get("link") or "",
                "source_event_identity": event_identity,
                "source_supply_terms": supply_terms,
                **({"source_issuance_terms": issuance_terms} if issuance_terms else {}),
                **({"source_acquisition_terms": acquisition_terms} if acquisition_terms else {}),
                "source_fact_identity": fact_identity,
                "source_fact_keys": fact_keys,
                **({"source_edition_excerpts": sorted(edition)} if edition else {}),
                "source_body_digest": body_digest,
                "source_reprint": reprint,
                "source_published_kst": str(alert.get("published") or ""),
                "issuer_keys": issuer_keys,
                "issuer_event_signature": event_signature,
                "issuer_event_type": event_type,
            }
    save_seen_state(state, now)


def reset_delivery_status() -> None:
    try:
        DELIVERY_PATH.unlink()
    except FileNotFoundError:
        pass


def delivery_confirmed_sent() -> bool:
    if not DELIVERY_PATH.exists():
        print("GAMEJOA radar: seen_state_not_recorded delivery_status_missing")
        return False
    try:
        payload = json.loads(DELIVERY_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"GAMEJOA radar: seen_state_not_recorded delivery_status_unreadable={type(exc).__name__}")
        return False
    status = str(payload.get("status") or "").strip().lower()
    if status != "sent":
        print(f"GAMEJOA radar: seen_state_not_recorded delivery_status={status or 'missing'}")
        return False
    return True


def parse_hhmm(value: str, fallback: tuple[int, int]) -> int:
    match = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", value or "")
    if not match:
        return fallback[0] * 60 + fallback[1]
    hour, minute = int(match.group(1)), int(match.group(2))
    return max(0, min(23, hour)) * 60 + max(0, min(59, minute))


def preopen_send_window_open(now) -> bool:
    if os.getenv("RADAR_RUN_MODE", "").strip().lower() == "live":
        return True
    if os.getenv("ALLOW_OFF_WINDOW_TELEGRAM", "").lower() in {"1", "true", "yes", "y"}:
        return True
    return preopen_clock_window_open(now)


def preopen_clock_window_open(now) -> bool:
    current = now.hour * 60 + now.minute
    start = parse_hhmm(os.getenv("PREOPEN_SEND_WINDOW_START_KST", "05:30"), (5, 30))
    end = parse_hhmm(os.getenv("PREOPEN_SEND_WINDOW_END_KST", "07:30"), (7, 30))
    if start <= end:
        return start <= current <= end
    return current >= start or current <= end


def strip_news_suffix(title: str) -> str:
    return re.split(r"\s+-\s+", title or "", maxsplit=1)[0].strip()


def ko_place(value: str) -> str:
    return value.strip().replace(", ", "·").replace(" and ", "·")


def ko_local_dc_title(raw_title: str) -> str:
    title = strip_news_suffix(raw_title)
    patterns = [
        (r"^(?P<place>.+?) residents seek (?:a )?fall vote to block big data centers", "{place} 주민, 대형 데이터센터 차단 위한 가을 주민투표 추진"),
        (r"^(?P<place>.+?) City Council working to ban data centers", "{place} 시의회, 데이터센터 금지 추진"),
        (r"^(?P<place>.+?) City Council votes to pass data center moratorium.*", "{place} 시의회, 데이터센터 모라토리엄 통과"),
        (r"^(?P<place>.+?) to vote on (?P<months>\d+)-month pause for data center development", "{place}, 데이터센터 개발 {months}개월 중단안 표결 예정"),
        (r"^(?P<place>.+?) data center development pause approved by city council", "{place}, 시의회가 데이터센터 개발 일시중단 승인"),
        (r"^Metro Planning Commission backs two bills on data centers", "메트로 계획위원회, 데이터센터 관련 법안 2건 지지"),
        (r"^What.?s in Sen\. Brown.?s proposed .Residents First. data center legislation", "브라운 상원의 '주민 우선' 데이터센터 법안 내용 부각"),
    ]
    for pattern, template in patterns:
        match = re.search(pattern, title, re.I)
        if match:
            return template.format(**{k: ko_place(v) for k, v in match.groupdict().items()})
    if re.search(r"moratorium|pause", title, re.I):
        return "미국 지역 데이터센터 모라토리엄·개발 일시중단 움직임 확인"
    if re.search(r"ban|block", title, re.I):
        return "미국 지역 데이터센터 금지·차단 움직임 확인"
    if re.search(r"planning commission|public hearing|ordinance|permit|zoning", title, re.I):
        return "미국 지역 데이터센터 인허가·조례 일정 확인"
    return "미국 지역 데이터센터 규제 뉴스 확인"


def korean_title(alert: dict) -> str:
    original = alert.get("original_news") or alert.get("news") or ""
    sectors = alert.get("sectors") or []
    if alert.get("local_dc_policy"):
        return ko_local_dc_title(original)
    if "데이터센터/전력망/전력기기" in sectors:
        return "데이터센터·전력망 정책/수급 뉴스 확인"
    if "반도체/AI" in sectors:
        return "반도체·AI 밸류체인 고충격 뉴스 확인"
    if "관세/수출통제" in sectors:
        return "미국 관세·수출통제 정책 뉴스 확인"
    if "방산/정유/해운/지정학" in sectors:
        return "지정학·에너지 공급망 뉴스 확인"
    if "바이오/FDA" in sectors:
        return "바이오·FDA 이벤트 뉴스 확인"
    if "한국 직접 영향" in sectors:
        return "한국 기업 직접 영향 뉴스 확인"
    return strip_news_suffix(original)


def normalize_alert(alert: dict) -> dict:
    alert = dict(alert)
    alert["original_news"] = alert.get("original_news") or alert.get("news") or ""
    alert["news"] = korean_title(alert)
    return alert


def source_summary(items: list[dict]) -> str:
    counts: dict[str, int] = {}
    for item in items:
        publisher = item.get("publisher") or "출처 확인 불가"
        counts[publisher] = counts.get(publisher, 0) + 1
    return " / ".join(f"{name} {count}건" if count > 1 else name for name, count in counts.items())


def compact_real_yield(fred: dict, te: dict) -> str:
    if fred.get("value") is None or te.get("value") is None:
        return "FRED/TE 중 일부 확인 불가"
    mismatch = abs(float(fred["value"]) - float(te["value"])) >= 0.03 or str(fred.get("reference")) != str(te.get("reference"))
    state = "지연/불일치" if mismatch else "교차확인"
    return f"{state}: DFII10 {fred['value']:.2f}%({fred.get('reference')}), TE TIPS {te['value']:.2f}%({te.get('reference')})"


def local_dc_cluster(alerts: list[dict]) -> dict | None:
    local_items = [a for a in alerts if a.get("local_dc_policy")]
    if len(local_items) < 2:
        return None
    cluster_seen_keys = list(dict.fromkeys(
        key
        for item in local_items
        for key in (item.get("_seen_keys") or alert_seen_keys(item))
    ))
    examples = [
        {"title": item["news"], "publisher": item.get("publisher") or item.get("source") or "출처 확인 불가", "link": item.get("link") or ""}
        for item in local_items[:4]
    ]
    return {
        "score": max(int(a.get("score", 0)) for a in local_items),
        "importance": "상",
        "news": "미국 지역 데이터센터 금지·모라토리엄 확산",
        "impacts": ["시간표", "할인율"],
        "sectors": ["데이터센터/전력망/전력기기"],
        "interpretation": "지역 조례·주민투표·인허가 보류가 AI 데이터센터 CAPEX의 승인 시간표와 전력망 접속 프리미엄을 건드리는 신호입니다.",
        "counter": "개별 지역 이슈일 수 있어 공식 의사록·조례·투표일 확인 전에는 전국 CAPEX 둔화로 과대해석하지 않습니다.",
        "examples": examples,
        "cluster_count": len(local_items),
        "_seen_keys": cluster_seen_keys,
    }


def display_alerts(alerts: list[dict], limit: int) -> list[dict]:
    cluster = local_dc_cluster(alerts)
    if not cluster:
        return alerts[:limit]
    non_local = [a for a in alerts if not a.get("local_dc_policy")]
    return ([cluster] + non_local[: max(0, limit - 1)])[:limit]


def final_alerts_for_output(alerts: list[dict], limit: int) -> list[dict]:
    """Return the single final list shared by report, JSON, send, and seen state."""
    return display_alerts(alerts, limit)


def unique_alert_candidates(alerts: list[dict]) -> list[dict]:
    """Keep every unseen candidate until the final source and impact gates run."""
    deduped: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for alert in alerts:
        key = (
            base.norm(str(alert.get("original_news") or alert.get("news") or "")),
            base.norm(str(alert.get("publisher") or alert.get("source") or "")),
            str(alert.get("published") or "")[:10],
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(alert)
    return deduped


def partition_realtime_policy_alerts(alerts: list[dict], live_mode: bool) -> tuple[list[dict], list[dict]]:
    """Keep market-moving policy news in the radar's verified delivery path.

    A topic marker is not evidence that another workflow delivered the event.
    The normal source, impact and seen-state gates still apply to every item.
    """
    return alerts, []


def alert_identity(alert: dict) -> tuple[str, str, str]:
    return (
        base.norm(str(alert.get("original_news") or alert.get("news") or "")),
        base.norm(str(alert.get("publisher") or alert.get("source") or "")),
        str(alert.get("published") or "")[:10],
    )


def selection_diagnostics(
    rows: list[dict],
    notes: list[str],
    classified: list[dict],
    skipped_seen: list[dict],
    candidates: list[dict],
    selected: list[dict],
    live_mode: bool,
    issuer_frequency_suppressed: list[dict] | None = None,
) -> dict:
    source_failures = [
        note for note in notes
        if "확인 불가" in note or "HTTPError" in note or "TimeoutError" in note or "URLError" in note
    ]
    detail_coverage = {}
    detail_queue_stats = {}
    for note in notes:
        if note.startswith("Korean business detail queue:"):
            detail_queue_stats = {
                name: int(value) for name, value in re.findall(r"(\w+)=(\d+)", note)
            }
    for note in notes:
        match = re.search(
            r"(?:Korean business detail:|korean_business_detail) attempted=(\d+) verified=(\d+) failed=(\d+) deferred=(\d+)",
            note,
        )
        if match:
            detail_coverage = dict(zip(
                ("attempted", "verified", "failed", "deferred"),
                (int(value) for value in match.groups()),
            ))
            if detail_coverage["failed"]:
                source_failures.append(
                    f"Korean business article body verification failed={detail_coverage['failed']}"
                )
            break
    selected_keys = {alert_identity(alert) for alert in selected}
    market_channels: dict[str, int] = {}
    for alert in selected:
        for channel in alert.get("stock_market_channels") or []:
            market_channels[channel] = market_channels.get(channel, 0) + 1
    excluded = []
    for alert in candidates:
        if alert_identity(alert) in selected_keys:
            continue
        excluded.append({
            "title": alert.get("original_news") or alert.get("news") or "",
            "source": alert.get("publisher") or alert.get("source") or "",
            "reason": alert.get("_exclusion_reason") or alert.get("guardrail_note") or "final_quality_filter",
            "guardrail_note": alert.get("guardrail_note") or "",
            "decision_debug": alert.get("_decision_debug") or {},
            "market_materiality": alert.get("market_materiality") or {},
        })
    for alert in issuer_frequency_suppressed or []:
        excluded.append({
            "title": alert.get("original_news") or alert.get("source_title") or alert.get("news") or "",
            "source": alert.get("publisher") or alert.get("source") or "",
            "reason": "issuer_frequency_cap_24h",
            "guardrail_note": ", ".join(alert.get("_issuer_frequency_keys") or []),
            "decision_debug": alert.get("_decision_debug") or {},
            "market_materiality": alert.get("market_materiality") or {},
        })
    return {
        "collected_rows": len(rows),
        "classified_alerts": len(classified),
        "seen_filter_applied": True,
        "seen_filter_scope": "all_lanes",
        "preopen_digest_seen_bypass": 0,
        "seen_filtered_alerts": len(skipped_seen),
        "deduped_candidates": len(candidates),
        "selected_alerts": len(selected),
        "issuer_frequency_suppressed_alerts": len(issuer_frequency_suppressed or []),
        "stock_market_channels": market_channels,
        "excluded_alerts": excluded,
        "source_failures": source_failures,
        "detail_coverage": detail_coverage,
        "detail_queue": detail_queue_stats,
        "coverage_incomplete": bool(detail_coverage.get("failed") or detail_coverage.get("deferred")),
    }


def compact_alert(alert: dict, idx: int, now) -> str:
    examples = alert.get("examples") or []
    count_suffix = f" ({alert['cluster_count']}건 묶음)" if alert.get("cluster_count") else ""
    lines = [f"{idx}) [{alert['importance']}] {alert['news']}{count_suffix}"]
    if examples:
        lines.append("- 확인: " + " / ".join(item["title"] for item in examples[:4]))
        source_text = source_summary(examples[:4])
    else:
        source_text = alert.get("publisher") or alert.get("source") or "출처 확인 불가"
    lines += [
        f"- 영향: {'·'.join(alert['impacts'])} | 섹터: {', '.join(alert['sectors'])}",
        f"- 해석: {alert['interpretation']}",
        f"- 체크: {alert['counter']}",
        f"- 출처: {source_text} · 조회 {now:%H:%M KST}",
        "",
    ]
    return "\n".join(lines)


def compact_report(alerts: list[dict], fred: dict, te: dict, now) -> str:
    limit = max(1, min(7, int(os.getenv("RADAR_DISPLAY_LIMIT", "7"))))
    visible = display_alerts(alerts, limit)
    live_mode = os.getenv("RADAR_RUN_MODE", "").strip().lower() == "live"
    if live_mode:
        title = f"📰 실시간 핵심 뉴스 레이더 · {now:%Y년 %m월 %d일} · {now:%H:%M}"
        empty_line = "실시간 고충격 뉴스 직접 확인 없음"
    else:
        if preopen_clock_window_open(now):
            title = f"장전 핵심 뉴스 레이더 · {now:%Y년 %m월 %d일} · 06:30"
            comment_title = "💡 06:30 장전 뉴스 코멘트"
            followup_line = "06:50 투자기상도에서 수치·수급·테마와 재확인 필요."
            empty_line = "장전 고충격 뉴스 직접 확인 없음"
        else:
            title = f"🧪 뉴스 레이더 검증용 · {now:%Y년 %m월 %d일} · 조회 {now:%H:%M}"
            comment_title = "💡 검증 결과"
            followup_line = "검증용 결과이며 정규 장전 발송 기록으로 간주하지 않습니다."
            empty_line = "검증 기준을 통과한 고충격 뉴스 없음"
    lines = [title, f"선별: 핵심 {len(visible)}건", ""]
    if visible:
        for idx, alert in enumerate(visible, 1):
            lines.append(compact_alert(alert, idx, now))
        changed = "·".join(visible[0]["impacts"])
    else:
        lines += [empty_line, ""]
        changed = "명확한 변화 없음"
    if live_mode:
        lines += ["투자 조언이 아닌 참고용 뉴스 브리핑입니다."]
    else:
        lines += [
            comment_title,
            f"오늘 핵심 변화는 `{changed}`입니다. 한국장에서는 관련 해외 티커 반응과 국내 수급 확산 여부를 먼저 확인합니다.",
            f"할인율: {compact_real_yield(fred, te)}",
            followup_line,
            "",
            "투자 조언이 아닌 참고용 뉴스 브리핑입니다.",
        ]
    return "\n".join(lines).strip() + "\n"


def send_telegram(text: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram: TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID missing")
        return
    body = urllib.parse.urlencode({"chat_id": chat_id, "text": text[:base.TELEGRAM_LIMIT], "disable_web_page_preview": "true"}).encode("utf-8")
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body, method="POST")
    with urllib.request.urlopen(req, timeout=25) as resp:
        resp.read()
    print("Telegram: sent")


def main() -> int:
    now = base.kst_now()
    rows, notes = strict.collect_items(now)
    classified = [normalize_alert(a) for a in (strict.classify(r, now) for r in rows if base.fresh(r, now)) if a]
    live_mode = os.getenv("RADAR_RUN_MODE", "").strip().lower() == "live"
    classified, routed_policy = partition_realtime_policy_alerts(classified, live_mode)
    if routed_policy:
        print(f"GAMEJOA radar: routed_to_realtime_policy={len(routed_policy)}")
    alerts, skipped_seen = filter_alerts_for_run_mode(classified, now, live_mode)
    # Preserve body-verified direct-watch articles before the score cutoff.
    # These rows are explicitly curated because broad search ranking can bury
    # market-moving follow-up analysis below generic high-score policy items.
    alerts.sort(key=lambda a: (
        0 if a.get("_pinned_direct_article") else 1,
        -a["score"],
        a["published"],
    ))
    alerts, issuer_frequency_suppressed = apply_issuer_frequency_cap(alerts, now)
    if issuer_frequency_suppressed:
        print(
            "GAMEJOA radar issuer frequency: "
            f"suppressed={len(issuer_frequency_suppressed)} window_hours=24 cap={ISSUER_ALERT_CAP}"
        )

    pinned_count = sum(bool(a.get("_pinned_direct_article")) for a in classified)
    pinned_fresh_count = sum(bool(a.get("_pinned_direct_article")) for a in alerts)
    print(
        "GAMEJOA radar direct-watch: "
        f"classified={pinned_count} fresh_after_seen={pinned_fresh_count}"
    )

    output_limit = max(1, min(7, int(os.getenv("RADAR_DISPLAY_LIMIT", "7"))))
    deduped = unique_alert_candidates(alerts)
    deduped.sort(key=lambda a: (-a["score"], a["published"]))
    final_alerts = final_alerts_for_output(deduped, output_limit)
    diagnostics = selection_diagnostics(
        rows, notes, classified, skipped_seen, deduped, final_alerts, live_mode,
        issuer_frequency_suppressed,
    )
    print(
        "GAMEJOA radar selection: "
        f"rows={diagnostics['collected_rows']} "
        f"classified={diagnostics['classified_alerts']} "
        f"seen_filtered={diagnostics['seen_filtered_alerts']} "
        f"candidates={diagnostics['deduped_candidates']} "
        f"selected={diagnostics['selected_alerts']} "
        f"source_failures={len(diagnostics['source_failures'])}"
    )
    print("GAMEJOA radar market scope: " + json.dumps(
        diagnostics["stock_market_channels"], ensure_ascii=False, sort_keys=True
    ))
    for excluded in diagnostics["excluded_alerts"][:10]:
        print(
            "GAMEJOA radar excluded: "
            f"reason={excluded['reason']} "
            f"guardrail={excluded.get('guardrail_note') or '-'} "
            f"debug={json.dumps(excluded.get('decision_debug') or {}, ensure_ascii=False, default=str)} "
            f"source={excluded['source']} title={excluded['title']}"
        )
    fred, te = base.collect_dfii10(), base.collect_te()
    report = compact_report(final_alerts, fred, te, now)
    if not final_alerts and (diagnostics["source_failures"] or diagnostics["coverage_incomplete"]):
        report = report.replace(
            "실시간 고충격 뉴스 직접 확인 없음",
            "실시간 고충격 뉴스 최종 선별 0건 · 일부 기사 본문 미확인",
        ).replace(
            "장전 고충격 뉴스 직접 확인 없음",
            "장전 고충격 뉴스 최종 선별 0건 · 일부 기사 본문 미확인",
        )

    base.OUT.mkdir(parents=True, exist_ok=True)
    (base.OUT / "gamejoa_preopen_news_radar.md").write_text(report, encoding="utf-8")
    (base.OUT / "gamejoa_preopen_news_radar_title.txt").write_text(report.splitlines()[0] + "\n", encoding="utf-8")
    (base.OUT / "gamejoa_preopen_news_radar.json").write_text(
        json.dumps({"query_time_kst": now.isoformat(timespec="seconds"), "run_mode": "live" if live_mode else "preopen", "alerts": final_alerts, "selection_diagnostics": diagnostics, "skipped_seen_alerts": len(skipped_seen), "source_notes": notes, "fred_dfii10": fred, "tradingeconomics_tips": te}, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    base.print_utf8(report)
    if os.getenv("TELEGRAM_DRY_RUN", "").lower() in {"1", "true", "yes", "y"}:
        print("Telegram: dry run")
        return 0
    if os.getenv("SEND_TELEGRAM", "").lower() in {"1", "true", "yes", "y"}:
        reset_delivery_status()
        send_telegram(report)
        if final_alerts and preopen_send_window_open(now) and delivery_confirmed_sent():
            record_seen_alerts(final_alerts, now)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
