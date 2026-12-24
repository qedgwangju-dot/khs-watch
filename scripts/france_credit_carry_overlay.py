#!/usr/bin/env python3
"""France sovereign-rating milestone overlay for the existing European yield watcher.

Runs AFTER europe_sovereign_yield_watch.py and BEFORE the same Telegram delivery.
AFT official rating table is mandatory; press speculation cannot become a rating event.
The shared Europe pending state is finalized only on safe no-alert or Telegram ACK.
No separate bot, schedule, or state writer is created.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import pathlib
import re
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from scripts import europe_sovereign_yield_watch as base
from scripts.khs_source_fetch import fetch_text
from scripts.france_ministry_moodys_fallback import (
    discover_ministry_notice, ministry_publish_date, plain_text,
)

KST = ZoneInfo("Asia/Seoul")
PARIS = ZoneInfo("Europe/Paris")
AFT_EN = "https://www.aft.gouv.fr/en/frances-credit-ratings"
AFT_FR = "https://www.aft.gouv.fr/fr/calendrier-notations-france"
AFT_TEXT_RECOVERY = "https://r.jina.ai/https://www.aft.gouv.fr/en/frances-credit-ratings"
ORIGINAL_STORY = "https://www.briefs.co/news/hedge-funds-scramble-as-french-bond-rout-blows-out-spreads/"
REVIEW_DATE = dt.date(2026, 10, 23)
SP_REVIEW_DATE = dt.date(2026, 11, 27)
SP_MINISTRY_HOST = "presse.economie.gouv.fr"
SP_MINISTRY_REVIEW_NOTICE = "https://presse.economie.gouv.fr/notation-standard-amp-poors-reaction-de-roland-lescure/"
SP_ISSUER_NOV27 = "https://spratings.spglobal.com/ratings/en/regulatory/article/-/view/sourceId/101714731"
SP_MINISTRY_BASELINE = "https://presse.economie.gouv.fr/notation-agence-sampp-reaction-de-roland-lescure-ministre-de-leconomie-des-finances-et-de-la-souverainete-industrielle-energetique-et-numerique/"
SP_MINISTRY_INDEXES = (
    "https://presse.economie.gouv.fr/?s=Standard+Poor",
    "https://presse.economie.gouv.fr/?s=S%26P",
    "https://presse.economie.gouv.fr/?s=notation",
    "https://presse.economie.gouv.fr/",
)
ECB_FSR_DATE = dt.date(2026, 11, 18)
ECB_FSR_URL = "https://www.ecb.europa.eu/press/financial-stability-publications/fsr/html/ecb.fsr202611~e03b919d36.en.html"
ECB_FSR_KEY = "ecb_fsr:2026-11-18:hedge_fund_repo_deleveraging"

# AFT official-site indexed table was cross-checked with Reuters on 2026-10-14.
# This is NOT an AFT live-page fetch. Historical baseline is ONLY for reminders; do
# not treat it as a live agency rating or a rating decision.
VERIFIED_AFT_SNAPSHOT = {
    "agency": "Moody's", "rating": "Aa3", "outlook": "Negative",
    "decision_date": "2026-10-23", "next_review": None,
    "url": AFT_EN, "source_kind": "historical_official_snapshot",
    "verified_on": "2026-11-19",
}
MILESTONES = {7: "일주일 전", 3: "3일 전", 1: "하루 전", 0: "당일"}
# Historical AFT index snapshot, independently verified 2026-10-22.
# Reminder only: must not be mistaken for a live S&P rating action.
VERIFIED_SP_SNAPSHOT = {
    "agency": "S&P Global Ratings", "rating": "A+", "outlook": "Stable",
    "decision_date": "2026-05-29", "next_review": "2026-11-27",
    "url": AFT_EN, "source_kind": "historical_official_snapshot",
    "verified_on": "2026-10-22",
}
# Official government release indexed 2026-12-04 and independently checked
# against Reuters dated 2026-11-27. Context only until live source validation;
# not a new issuer result, and never pre-marked as delivered.
VERIFIED_SP_GOVERNMENT_SNAPSHOT = {
    "date": "2026-11-27", "url": SP_MINISTRY_REVIEW_NOTICE,
    "source_kind": "government_press_index_crosschecked",
    "reported_rating_by_government": "A+",
    "reported_outlook_by_government": "Negative",
    "previous_outlook": "Stable", "verified_on": "2026-12-04",
}
ROOT = pathlib.Path(__file__).resolve().parents[1]
STATUS = ROOT / "out" / "france_credit_overlay_status.md"


class RatingTable(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "tr":
            self._row = []
        elif tag.lower() in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag.lower() in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join(" ".join(self._cell).split()))
            self._cell = None
        elif tag.lower() == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None


_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
    "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
    "november": 11, "december": 12, "janvier": 1, "fevrier": 2,
    "février": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6,
    "juillet": 7, "aout": 8, "août": 8, "septembre": 9,
    "octobre": 10, "novembre": 11, "decembre": 12, "décembre": 12,
}


def parse_date(cell: str) -> str | None:
    txt = " ".join(cell.strip().split()).lower()
    m = re.search(r"(\d{1,2})\s+([a-zàâéêîôûù]+)\s+(20\d{2})", txt, re.I)
    if m:
        month = _MONTHS.get(m.group(2).lower())
        if month:
            try:
                return dt.date(int(m.group(3)), month, int(m.group(1))).isoformat()
            except ValueError:
                pass
    m = re.search(r"([a-zàâéêîôûù]+)\s+(\d{1,2}),?\s+(20\d{2})", txt, re.I)
    if m:
        month = _MONTHS.get(m.group(1).lower())
        if month:
            try:
                return dt.date(int(m.group(3)), month, int(m.group(2))).isoformat()
            except ValueError:
                pass
    return None


def parse_moodys(html_text: str) -> dict:
    table = RatingTable()
    table.feed(html_text)
    rows = [cells for cells in table.rows if cells and "moody" in cells[0].casefold()]
    if len(rows) != 1:
        raise ValueError("Official AFT Moody's rating row missing or ambiguous")
    cells = rows[0]
    if len(cells) < 5:
        raise ValueError("Official rating row missing columns")
    # Agency | rating | outlook | last action | next review
    agency, grade, outlook = cells[:3]
    grade = grade.strip().replace(" ", "")
    if not re.fullmatch(r"(?:Aaa|Aa[1-3]|A[1-3]|Baa[1-3]|Ba[1-3]|B[1-3]|Caa[1-3]|Ca|C)", grade, re.I):
        raise ValueError("Unrecognized Moody's rating; refusing to generate alert")
    if len(outlook) > 60 or not outlook:
        raise ValueError("Unrecognized Moody's outlook")
    last = parse_date(cells[3])
    next_date = parse_date(cells[4])
    if last is None:
        raise ValueError("AFT latest Moody's decision date missing")
    return {"agency": "Moody's", "rating": grade, "outlook": outlook,
            "decision_date": last, "next_review": next_date}


def parse_sp_official(html_text: str) -> dict:
    """Extract the current S&P line only from the official AFT agency table."""
    table = RatingTable()
    table.feed(html_text)
    rows = [x for x in table.rows
            if x and "standard" in x[0].casefold() and "poor" in x[0].casefold()]
    if len(rows) != 1 or len(rows[0]) < 5:
        raise ValueError("Official AFT S&P rating row missing or ambiguous")
    cells = rows[0]
    grade = cells[1].strip().replace(" ", "")
    if not re.fullmatch(r"(?:AAA|AA[+-]?|A[+-]?|BBB[+-]?|BB[+-]?|B[+-]?|CCC[+-]?|CC|C|D)", grade, re.I):
        raise ValueError("Unrecognized S&P sovereign rating")
    last = parse_date(cells[3])
    if not last or not cells[2].strip() or len(cells[2]) > 60:
        raise ValueError("S&P decision date or outlook unavailable")
    return {
        "agency": "S&P Global Ratings",
        "rating": grade,
        "outlook": cells[2].strip(),
        "decision_date": last,
        "next_review": parse_date(cells[4]),
    }


def parse_aft_text_recovery(text: str) -> dict:
    """Read a text-only rendition of AFT, never a generic third-party headline.

    The text must explicitly attribute the URL Source to the exact AFT page.
    This recovery route is used only for scheduled reminders, NOT new rating
    changes unless the official live table has been directly verified.
    """
    if not re.search(r"URL Source:\s*https://www\.aft\.gouv\.fr/en/frances-credit-ratings",
                     text, re.I):
        raise ValueError("AFT text recovery does not identify the original government URL")
    line = next((line for line in text.splitlines()
                 if re.search(r"^\s*\|?\s*Moody'?s\b", line, re.I)), None)
    if line is None:
        raise ValueError("AFT Moody's row absent from recovered text")
    if "|" in line:
        cells = [x.strip() for x in line.split("|") if x.strip()]
    else:
        cells = [x.strip() for x in re.split(r"\s{2,}", line.strip()) if x.strip()]
    if len(cells) < 5 or not re.fullmatch(r"Aa[1-3]|A[1-3]|Baa[1-3]|Aaa", cells[1]):
        raise ValueError("Text recovery rating row does not match expected structure")
    last, upcoming = parse_date(cells[3]), parse_date(cells[4])
    if last is None:
        raise ValueError("Text recovery last-rating date missing")
    return {
        "agency": "Moody's",
        "rating": cells[1],
        "outlook": cells[2],
        "decision_date": last,
        "next_review": upcoming,
        "source_kind": "secondary_text_recovery",
    }


def normalized_outlook(value: str) -> str:
    v = str(value or "").strip().casefold()
    return {"négative": "negative", "négatif": "negative", "negative": "negative",
            "positive": "positive", "positif": "positive", "stable": "stable"}.get(v, v)


def valid_rating_date(row: dict, floor: str | None, today: dt.date | None) -> bool:
    date = str(row.get("decision_date") or "")
    try:
        parsed = dt.date.fromisoformat(date)
    except ValueError:
        return False
    return (not floor or date >= floor) and (today is None or parsed <= today)


def fetch_rating(*, fetch=None, min_moodys_date=None, min_sp_date=None,
                 today=None) -> tuple[dict | None, list[str]]:
    if fetch is None:
        def fetch(url: str) -> str:
            body, error = fetch_text(
                url,
                "Mozilla/5.0 (khs-france-credit-monitor/1.0)",
                timeout=13,
                attempts=1,
                accept="text/html",
            )
            if error is not None or not body:
                raise RuntimeError(error or "official rating page was empty")
            return body
    errors = []
    moodys = sp = None
    for url in (AFT_EN, AFT_FR):
        try:
            document = fetch(url)
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__} {str(exc)[:180]}")
            continue
        try:
            row = parse_moodys(document)
            if not valid_rating_date(row, min_moodys_date, today):
                raise ValueError("stale or future Moody's decision date")
            if moodys is None or row["decision_date"] > moodys["decision_date"]:
                moodys = {**row, "url": url, "source_kind": "official_document"}
        except ValueError as exc:
            errors.append(f"{url}: Moody's {exc}")
        try:
            row = parse_sp_official(document)
            if not valid_rating_date(row, min_sp_date, today):
                raise ValueError("stale or future S&P decision date")
            if sp is None or row["decision_date"] > sp["decision_date"]:
                sp = {**row, "url": url, "source_kind": "official_document"}
        except ValueError as exc:
            if min_sp_date is not None:
                errors.append(f"{url}: S&P {exc}")
        # When the scheduled review is due, a valid but older English row
        # must not prevent checking the French page for a newer S&P decision.
        if moodys and (sp or min_sp_date is None):
            if today is None or today < SP_REVIEW_DATE or (sp and sp["decision_date"] >= SP_REVIEW_DATE.isoformat()):
                break
    if moodys:
        if sp:
            moodys["sp_rating"] = sp
        return moodys, errors

    recovery_text = ""
    try:
        recovery_text = fetch(AFT_TEXT_RECOVERY)
        rating = parse_aft_text_recovery(recovery_text)
        if not valid_rating_date(rating, min_moodys_date, today):
            raise ValueError("stale or future recovered Moody's decision date")
        rating["url"] = AFT_EN
        if sp:
            rating["sp_rating"] = sp
        return rating, errors
    except Exception as exc:
        errors.append(f"Government text recovery: {type(exc).__name__} {str(exc)[:180]}")
        if recovery_text:
            base.OUT.mkdir(parents=True, exist_ok=True)
            (base.OUT / "france_credit_recovery_debug.txt").write_text(
                recovery_text[:15000], encoding="utf-8")
    if sp:
        return {**VERIFIED_AFT_SNAPSHOT, "sp_rating": sp}, errors
    return None, errors


def validate_sp_ministry_notice(document: str, url: str, now: dt.datetime,
                                earliest: dt.date = SP_REVIEW_DATE) -> dict | None:
    """A government statement, never an S&P agency decision or a search snippet."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != SP_MINISTRY_HOST or parsed.username or parsed.password:
        return None
    # A dated release must contain the statement itself, not a navigation link.
    raw = re.split(r"(?i)<h[1-6][^>]*>\s*Derniers communiqués", document, maxsplit=1)[0]
    body = plain_text(raw)
    metadata_date = ministry_publish_date(raw)
    m = re.search(r"(?i)\bParis,\s*le\s+(\d{1,2}\s+[a-zàâéêîôûù]+\s+20\d{2})\b", body)
    stamp = parse_date(m.group(1)) if m else None
    published = dt.date.fromisoformat(stamp) if stamp else metadata_date
    if not published or not earliest <= published <= now.astimezone(PARIS).date():
        return None
    agency = r"(?:S\s*&\s*P|Standard\s*(?:&|and|et)\s*Poor['’]?s)"
    if not re.search(agency, body, re.I):
        return None
    # Match actual government attribution to an already announced decision.
    m = re.search(r"(?i)(?:prend acte|a pris acte|salue)\s+de\s+la\s+décision.{0,180}?"
                  + agency + r".{0,180}?(?:note\s+(?:souveraine\s+)?de\s+la\s+France|notation\s+(?:de\s+la\s+France|française)).{0,220}",
                  body)
    if not m:
        return None
    notice = {"date": published.isoformat(), "url": url,
              "source_kind": "official_government_press"}
    if metadata_date and metadata_date != published:
        notice["publication_metadata_date"] = metadata_date.isoformat()
    # Report only explicitly present grade/outlook; no guessed outcome.
    excerpt = m.group(0)
    grade = re.search(r"(?i)\b(?:note\s+(?:souveraine\s+)?de\s+la\s+France|notation\s+(?:de\s+la\s+France|française))\s+(?:de\s+[A-Z+-]+\s+)?(?:à|au niveau)\s+(AAA|AA[+-]?|A[+-]?|BBB[+-]?|BB[+-]?|B[+-]?|CCC[+-]?|CC|C|D)(?![A-Za-z+-])", excerpt)
    transition = re.search(r"(?i)perspective(?:\s+de\s+la\s+France)?\s+de\s+(stable|négative|negative|positive)\s+à\s+(stable|négative|negative|positive)\b", excerpt)
    outlook = re.search(r"(?i)perspective\s+(stable|négative|negative|positive)\b", excerpt)
    if transition:
        notice["previous_outlook"] = normalized_outlook(transition.group(1)).title()
        notice["reported_outlook_by_government"] = normalized_outlook(transition.group(2)).title()
    if grade:
        notice["reported_rating_by_government"] = grade.group(1).upper()
    if outlook and not transition:
        notice["reported_outlook_by_government"] = normalized_outlook(outlook.group(1)).title()
    return notice


def canonical_sp_notice(notice):
    """Known Nov 27 action: website metadata previously used Nov 28.
    Keep the original record/legacy delivered key; normalize action identity only.
    """
    if (notice.get("url") == SP_MINISTRY_REVIEW_NOTICE
            and notice.get("date") in ("2026-11-27", "2026-11-28")
            and notice.get("reported_rating_by_government") == "A+"
            and normalized_outlook(notice.get("reported_outlook_by_government")) == "negative"):
        return "2026-11-27"
    return str(notice.get("date") or "")


def sp_notice_already_delivered(notice, sent_keys):
    date = canonical_sp_notice(notice)
    aliases = {f"sp_government_notice:{date}", f"sp_government_notice:{notice.get('date')}"}
    if notice.get("url") == SP_MINISTRY_REVIEW_NOTICE and date == "2026-11-27":
        aliases.add("sp_government_notice:2026-11-28")
    return bool(aliases.intersection(sent_keys))


def parse_sp_issuer_nov27(raw, local_day):
    """Verify the known issuer decision; a static historical document is not
    a live AFT rating table or proof that no later decision exists.
    """
    body = plain_text(raw)
    if local_day < SP_REVIEW_DATE:
        return None
    if not re.search(r"(?i)France Outlook Revised To Negative", body):
        return None
    if not re.search(r"(?i)(?:27-Nov-2026|Nov\.?\s+27,\s+2026|November\s+27,\s+2026)", body):
        return None
    if not re.search(r"(?i)revised (?:its|our|the) outlook on France to negative from stable", body):
        return None
    if not re.search(r"(?i)affirmed (?:its|our|the) ['’]?A\+/A-1", body):
        return None
    return {"agency":"S&P Global Ratings", "rating":"A+", "outlook":"Negative",
            "decision_date":"2026-11-27", "next_review":None, "url":SP_ISSUER_NOV27,
            "source_kind":"official_issuer_document"}


def discover_sp_ministry_notice(fetch, now: dt.datetime) -> tuple[dict | None, list[str]]:
    errors, candidates, seen = [], [SP_MINISTRY_REVIEW_NOTICE], {SP_MINISTRY_REVIEW_NOTICE}
    # Known canonical official release is checked even when search indexes omit it.
    try:
        direct = validate_sp_ministry_notice(fetch(SP_MINISTRY_REVIEW_NOTICE), SP_MINISTRY_REVIEW_NOTICE, now)
        if direct and direct.get("reported_rating_by_government") and direct.get("reported_outlook_by_government"):
            return direct, errors
    except Exception as exc:
        errors.append("S&P canonical release: " + type(exc).__name__)
    candidates = []
    for index in SP_MINISTRY_INDEXES:
        try:
            document = fetch(index)
            for href, inner in re.findall(r'<a\b[^>]*\bhref=["\']([^"\']+)["\'][^>]*>(.*?)</a>', document, re.I | re.S):
                label = plain_text(inner)
                if not re.search(r"S\s*&\s*P|Standard\s*(?:&|and|et)\s*Poor", label, re.I):
                    continue
                if not re.search(r"notation|note|rating|r[eé]action", label, re.I):
                    continue
                url = urllib.parse.urljoin(index, html.unescape(href))
                p = urllib.parse.urlsplit(url)
                if p.scheme != "https" or p.hostname != SP_MINISTRY_HOST or p.username or p.password or p.path == "/" or "/wp-" in p.path:
                    continue
                url = urllib.parse.urlunsplit((p.scheme, p.netloc, p.path, "", ""))
                if url not in seen:
                    seen.add(url)
                    candidates.append(url)
        except Exception as exc:
            errors.append(f"S&P ministry index: {type(exc).__name__} {str(exc)[:120]}")
    notices = []
    for url in candidates[:5]:
        try:
            notice = validate_sp_ministry_notice(fetch(url), url, now)
            if notice:
                notices.append(notice)
        except Exception as exc:
            errors.append(f"S&P ministry notice: {type(exc).__name__} {str(exc)[:120]}")
    return max(notices, key=lambda n: n["date"], default=None), errors


def ecb_financial_stability_event(
    today: dt.date,
    sent_keys: set[str],
    fetch=None,
) -> dict | None:
    """One-off new official ECB publication, not a recycled October news alert.

    Confirm the official November 2026 report directly. Generic search snippets
    and stale cached summaries do not qualify for automated delivery.
    """
    if today < ECB_FSR_DATE or today > dt.date(2026, 12, 2) or ECB_FSR_KEY in sent_keys:
        return None
    if fetch is None:
        def fetch(url: str) -> str:
            data, err = fetch_text(
                url, "Mozilla/5.0 (khs-france-credit-carry/1.0)",
                timeout=13, attempts=1, accept="text/html",
            )
            if err is not None or not data:
                raise RuntimeError(err or "ECB report empty")
            return data
    document = fetch(ECB_FSR_URL)
    plain = re.sub(r"<[^>]+>", " ", html.unescape(document))
    plain = re.sub(r"\s+", " ", plain).casefold()
    if not all(p in plain for p in ("november 2026", "hedge funds", "repo", "sovereign")):
        raise ValueError("ECB Financial Stability Review verification incomplete")
    return {"kind": "ecb_fsr", "key": ECB_FSR_KEY, "date": ECB_FSR_DATE.isoformat(),
            "url": ECB_FSR_URL}


def credit_events(now: dt.date, old: dict, rating: dict) -> list[dict]:
    """A verified future event, or a changed official rating/decision, only once."""
    delivered = set(old.get("sent_keys") or [])
    events = []
    prev = old.get("last_official") or {}
    last_old = prev.get("decision_date")
    last_new = rating.get("decision_date")
    changed_rating = bool(prev and (prev.get("rating") != rating["rating"]
                    or normalized_outlook(prev.get("outlook")) != normalized_outlook(rating["outlook"])))
    new_official_review = bool(prev and last_old and last_new and last_new > last_old)
    if (changed_rating or new_official_review) and rating.get("source_kind") == "official_document" and valid_rating_date(rating, last_old, now):
        key = f"decision:{last_new}:{rating['rating']}:{rating['outlook']}"
        if key not in delivered:
            events.append({"kind": "decision", "key": key})
    # Pre-review milestones are derived from VERIFIED official next-review date.
    review = rating.get("next_review")
    if review == REVIEW_DATE.isoformat() and now <= REVIEW_DATE:
        remaining = (REVIEW_DATE - now).days
        if remaining in MILESTONES:
            key = f"milestone:{review}:D-{remaining}"
            if key not in delivered:
                events.append({"kind": "milestone", "key": key,
                               "days": remaining})
    return events


def sp_review_events(local_day: dt.date, sent_keys: set[str],
                     official: dict | None = None, prior: dict | None = None) -> list[dict]:
    """Separately label official S&P decisions, scheduled checks and data gaps."""
    prior = prior or VERIFIED_SP_SNAPSHOT
    if official and official.get("source_kind") in ("official_document", "official_issuer_document"):
        prior_date = str(prior.get("decision_date") or "")
        new_date = str(official.get("decision_date") or "")
        changed = (prior.get("rating") != official.get("rating") or
                   normalized_outlook(prior.get("outlook")) != normalized_outlook(official.get("outlook")))
        new_review = bool(prior_date and new_date > prior_date)
        if (changed or new_review) and valid_rating_date(official, prior_date, local_day):
            key = f"sp_decision:{new_date}:{official['rating']}:{official['outlook']}"
            if key not in sent_keys:
                return [{"kind": "sp_decision", "key": key,
                         "rating": official["rating"],
                         "outlook": official["outlook"],
                         "decision_date": new_date,
                         **({"source_url": official.get("url"), "source_kind": official.get("source_kind")} if official.get("source_kind") == "official_issuer_document" else {})}]
        if new_date >= SP_REVIEW_DATE.isoformat() and local_day >= SP_REVIEW_DATE:
            return []
    if local_day > SP_REVIEW_DATE:
        overdue = f"sp_review_unverified_after_due:{SP_REVIEW_DATE.isoformat()}"
        return [] if overdue in sent_keys else [{"kind": "sp_review_overdue", "key": overdue}]
    remaining = (SP_REVIEW_DATE - local_day).days
    if remaining not in MILESTONES:
        return []
    key = f"sp_milestone:{SP_REVIEW_DATE.isoformat()}:D-{remaining}"
    return [] if key in sent_keys else [
        {"kind": "sp_milestone", "key": key, "days": remaining}
    ]


def money_spread(pending: dict) -> tuple[str, str]:
    data = pending.get("last_values") or {}
    dates = pending.get("last_source_dates") or {}
    stale = pending.get("stale") or []
    if dates.get("fr_mkt") and dates.get("fr_mkt") == dates.get("de_mkt") and not (
        "fr_mkt" in stale or "de_mkt" in stale
    ):
        try:
            gap = (float(data["fr_mkt"]) - float(data["de_mkt"])) * 100
            return f"{gap:.1f}bp", dates["fr_mkt"]
        except (KeyError, ValueError, TypeError):
            pass
    return "확인 불가(동일 기준일 자료 부족)", "확인 불가"


def format_event(rating: dict, events: list[dict], pending: dict,
                 now_kst: dt.datetime) -> tuple[str, str]:
    spread, date = money_spread(pending)
    changed = any(event["kind"] == "decision" for event in events)
    if changed:
        name = "프랑스 Moody’s 공식 신용등급 검토 결과"
        status = (f"공식자료 기준 Moody’s {rating['rating']} / 전망 {rating['outlook']} / "
                  f"최근 결정일 {rating['decision_date']}.")
        caveat = "등급 변동·전망 변경 여부는 이전 공식 기록과 비교해 판단합니다."
    elif any(x["kind"] == "sp_decision" for x in events):
        event = next(x for x in events if x["kind"] == "sp_decision")
        name = "프랑스 S&P 공식 신용등급 평가 결과"
        source = "S&P 공식 결정문" if event.get("source_kind") == "official_issuer_document" else "프랑스 국채관리청 공식 등급표"
        status = (f"{source}: "
                  f"S&P {event['rating']} / 전망 {event['outlook']} / "
                  f"최근 평가일 {event['decision_date']}.")
        caveat = "확인된 공식 결정 자료이며, 이후 별도 평가 변경 여부는 최신 원천에서 확인합니다."
    elif any(x["kind"] == "sp_government_notice" for x in events):
        notice = next(x for x in events if x["kind"] == "sp_government_notice")
        name = "프랑스 S&P 평가 관련 재무부 공식 입장"
        status = (f"{notice['date']} 프랑스 재무부가 S&P의 프랑스 신용등급 결정에 대한 공식 입장을 발표했습니다. "
                  f"정부 발표 내 등급: {notice.get('reported_rating_by_government', '미확인')} / "
                  f"전망: {outlook_ko(notice.get('previous_outlook')) + ' → ' if notice.get('previous_outlook') else ''}{outlook_ko(notice.get('reported_outlook_by_government'))}.")
        caveat = "정부 발표로 확인된 내용이며 S&P 결정문·AFT 최신 등급표 직접 확인과 구분합니다."
    elif any(x["kind"] == "government_rating_notice" for x in events):
        notice = next(x for x in events if x["kind"] == "government_rating_notice")
        name = "프랑스 재무부의 Moody’s 신용등급 관련 공식 입장"
        government_result = (
            "프랑스 재무부의 공식 발표는 Moody’s Aa3·부정적 전망 유지를 전합니다. "
            if notice.get("reported_rating_by_government") == "Aa3"
            and notice.get("reported_outlook_by_government") == "Negative"
            else "프랑스 재무부의 공식 보도자료가 공개됐습니다. "
        )
        status = (f"{notice['date']} {government_result}"
                  "이는 정부 공식 입장이며 Moody’s 직접 발표·결정문 또는 프랑스 국채관리청 "
                  "최신 등급표의 검증 전까지 별도 출처로 구분합니다.")
        caveat = "정부의 대응 발표 확인과 Moody’s 신용등급 결정문 직접 확인은 서로 다른 단계입니다."
    elif any(x["kind"] == "milestone" for x in events):
        days = min(x["days"] for x in events if x["kind"] == "milestone")
        name = f"프랑스 Moody’s 신용등급 검토 D-{days}"
        if rating.get("source_kind") in ("historical_official_snapshot", "secondary_text_recovery"):
            status = (f"2026-10-14 확인한 AFT 공식 페이지 검색 색인의 일정: 2026-10-23(프랑스 현지 날짜). "
                      f"당일 공식 페이지 재조회는 제한되어 최신 일정 변경 여부는 확인 불가. "
                      f"마지막 확인 등급 {rating['rating']}·전망 {rating['outlook']}.")
        else:
            status = (f"공식 최신 확인 일정: 2026-10-23(프랑스 현지 날짜), "
                      f"등급 {rating['rating']}·전망 {rating['outlook']}.")
        caveat = "등급 강등 확정이 아닌 예정된 심사입니다. 포지션 청산 마감일도 아닙니다."
    elif any(x["kind"] == "ecb_fsr" for x in events):
        name = "ECB 11월 금융안정보고서 — 국채 레버리지 청산 전염 위험"
        status = (
            "2026년 11월 18일 ECB 공식 금융안정보고서가 "
            "유럽 국채 레포시장 헤지펀드의 높은 차입과 "
            "급격한 포지션 축소 시 국채가격·시장 유동성 악화 가능성을 경고했습니다."
        )
        caveat = (
            "ECB의 구조적 경고이지 11월 당일 특정 프랑스 펀드의 "
            "포지션 청산 규모나 한국 메모리주 직접 매도를 입증하는 자료는 아닙니다."
        )
    elif any(x["kind"] == "sp_milestone" for x in events):
        days = min(x["days"] for x in events if x["kind"] == "sp_milestone")
        name = f"프랑스 S&P 신용등급 검토 D-{days}"
        status = ("2026-10-22 확인한 프랑스 국채관리청(AFT) 공식 일정: "
                  "S&P 2026-11-27(현지 날짜). "
                  "당시 등급 A+·전망 Stable. 날짜 변경 여부와 새 결정은 직접 원문 재검증 필요.")
        caveat = "심사 예정일은 하향조정 확정이나 캐리 포지션 청산 마감일이 아닙니다."
    elif any(x["kind"] == "sp_review_overdue" for x in events):
        name = "프랑스 S&P 신용등급 평가 결과 확인 필요"
        status = ("2026-11-27 예정된 S&P 평가일 경과. "
                  "이번 알림에서는 신용등급 결과를 직접 검증하지 못했으므로 "
                  "하향·유지·전망 변경을 확정하지 않습니다.")
        caveat = "프랑스 국채관리청·S&P 공식 자료 확인 전까지 미확인 상태입니다."
    elif any(x["kind"] == "review_overdue" for x in events):
        name = "프랑스 신용등급 결과 재검증 필요"
        status = "10월 23일 예정일이 지났지만 신용등급 결과는 공식 원문 접근 제한으로 확인되지 않았습니다."
        caveat = "심사 결과 발표 여부나 등급 유지는 확인되지 않았으므로 추정하지 않습니다."
    else:
        name = "프랑스 신용등급 공식자료 조회 장애"
        status = ("프랑스 국채관리청의 Moody’s 등급표가 반복적으로 접근 제한 상태입니다. "
                  "AFT 공식 페이지 검색 색인 확인일은 2026-10-14이며 직접 원문 조회는 제한됐습니다.")
        caveat = "등급 변경이나 시장의 강등 가능성을 확정할 수 없습니다. 공식 결과 조회가 지연될 수 있습니다."

    # Link and subject must follow the event that was actually chosen above.
    # Mixed event batches may contain an independent government response.
    sp_only = name.startswith("프랑스 S&P")
    primary_link = ("• AFT France S&P rating calendar: " + AFT_EN if sp_only else
                    "• AFT France Moody's rating calendar: " + rating["url"])
    issuer = next((e for e in events if e.get("source_kind") == "official_issuer_document"), None)
    if issuer and sp_only:
        primary_link = "• S&P France issuer decision: " + SP_ISSUER_NOV27
    if any(e["kind"] == "ecb_fsr" for e in events):
        primary_link = "• ECB Financial Stability Review: " + ECB_FSR_URL
    next_boundary = base.next_spread_marker(
        float(spread.replace("bp", "")) if re.fullmatch(r"\d+(?:\.\d+)?bp", spread) else None
    )
    rating_checkpoint = (
        ("• S&P 2026년 11월 27일 평가 일정과 2027년 예산 논의(현재 확정 등급 변동 아님)"
         if now_kst.astimezone(PARIS).date() < SP_REVIEW_DATE else
         "• " + sp_context(pending, now_kst.astimezone(PARIS).date())[0] + " 2027년 예산 논의 후속 확인.")
        if sp_only else
        "• Moody's 2026년 10월 23일 평가 결과 검증과 2027년 예산 논의"
    )
    companion = []
    for event in events:
        if event["kind"] == "sp_decision" and not name.startswith("프랑스 S&P"):
            companion.append(
                f"• 별도 S&P 공식 결과: {event['rating']}·전망 {event['outlook']} "
                f"({event['decision_date']}); 출처: 프랑스 국채관리청"
            )
        elif event["kind"] == "government_rating_notice" and name != "프랑스 재무부의 Moody’s 신용등급 관련 공식 입장":
            companion.append(
                f"• 프랑스 재무부의 별도 공식 대응 발표: {event['date']} "
                "(신용등급 결과와 구분)"
            )
        elif event["kind"] == "sp_government_notice" and "재무부 공식 입장" not in name:
            companion.append(f"• S&P 관련 재무부 공식 입장: {event['date']} (평가사 직접 결정문과 구분)")
        elif event["kind"] == "ecb_fsr" and "ECB 11월 금융안정보고서" not in name:
            companion.append(
                "• ECB 2026년 11월 18일 금융안정 새 보고서: 국채 레버리지 청산 전염 위험"
            )
        elif event["kind"] == "source_outage" and "조회 장애" not in name:
            companion.append("• 공식 AFT 신용등급표 접근 제한: 등급 변경 확정 불가")
        elif event["kind"] in ("review_overdue", "sp_review_overdue") and "확인 필요" not in name:
            companion.append("• 다른 신용평가 일정의 결과는 직접 공식 확인이 필요합니다")
    companion_section = ["", "■ 함께 발생한 별도 이벤트", *companion] if companion else []
    msg = "\n".join([
        f"🔔 [프랑스 국채·신용등급] {name}",
        "",
        f"■ 확인 시각: {now_kst.strftime('%Y-%m-%d %H:%M')} 한국시간",
        f"• {status}",
        f"• 같은 제공사 기준 프랑스-독일 10년 금리차: {spread} (기준일 {date}).",
        f"• 주의: {caveat}",
        *companion_section,
        "",
        "■ 캐리거래와 글로벌 시장 연결",
        "• 보도된 구조: 프랑스 국채와 금리스와프 사이 가격 차이에 레버리지 투자 → "
        "국채가격 급락 → 담보가치 감소·증거금 요구 증가 → 차입 축소·포지션 정리.",
        "• 메모리주 영향은 조건부: 프랑스 국채 금리차 재확대 + 금융시장 변동성 상승"
        " + 기술주 동반 매도가 겹칠 때 광범위한 레버리지 축소 가능성을 점검합니다.",
        "• 반대 경로: 스프레드 축소와 국채 입찰 수요 회복이 확인되면"
        " 재정위기·캐리 청산 전염 가설은 약해집니다.",
        "",
        "■ 먼저 확인할 지표",
        f"• 프랑스-독일 동일 기준일 국채금리차 다음 경계 {next_boundary} 및 일간 변화",
        "• 유럽 국채 유동성·매수/매도 호가차·환매조건부채권 거래조건",
        rating_checkpoint,
        "",
        primary_link,
        *([f"• AFT France S&P rating calendar: {AFT_EN}"]
          if any(x["kind"] == "sp_decision" for x in events) and not sp_only else []),
        f"• Briefs France carry story: {ORIGINAL_STORY}",
        *([f"• France government S&P press: {next(x for x in events if x['kind'] == 'sp_government_notice')['url']}"]
          if any(x["kind"] == "sp_government_notice" for x in events) else []),
        *([f"• France government Moody press: {next(x for x in events if x['kind'] == 'government_rating_notice')['url']}"]
          if any(x["kind"] == "government_rating_notice" for x in events) else []),
    ])
    return name, msg


def sp_context(pending: dict, local_day: dt.date) -> tuple[str, str | None]:
    if local_day < SP_REVIEW_DATE:
        return "S&P 2026년 11월 27일 평가 예정(일정 변경 가능).", None
    credit = pending.get("france_credit") or {}
    direct = credit.get("sp_last_official") or {}
    gov = credit.get("sp_last_government_notice") or {}
    if not gov and local_day >= dt.date(2026, 12, 4):
        gov = VERIFIED_SP_GOVERNMENT_SNAPSHOT
    if direct.get("decision_date", "") >= SP_REVIEW_DATE.isoformat() and direct.get("decision_date", "") >= canonical_sp_notice(gov):
        source = "저장된 S&P 공식 결정문" if direct.get("source_kind") == "official_issuer_document" else "저장된 공식 등급표 결과"
        return f"S&P {direct['decision_date']} 평가: {direct['rating']}·전망 {outlook_ko(direct['outlook'])} ({source}; 실시간 갱신 여부 별도 확인).", direct.get("url") if direct.get("source_kind") == "official_issuer_document" else None
    if gov.get("date", "") >= SP_REVIEW_DATE.isoformat() and gov.get("reported_rating_by_government") and gov.get("reported_outlook_by_government"):
        source = ("재무부 공식 발표 확인" if gov.get("source_kind") == "official_government_press"
                  else "재무부 공개 색인·Reuters 교차확인; 운영 직접조회 제한")
        before = gov.get("previous_outlook")
        change = (outlook_ko(before) + " → " if before and normalized_outlook(before) != normalized_outlook(gov["reported_outlook_by_government"]) else "")
        return f"S&P {canonical_sp_notice(gov)} 평가: {gov['reported_rating_by_government']}·전망 {change}{outlook_ko(gov['reported_outlook_by_government'])} ({source}).", gov["url"]
    return "S&P 11월 27일 평가일 경과, 최신 결정문 미확인(예정일 아님).", None


def outlook_ko(value):
    return {"negative":"부정적", "stable":"안정적", "positive":"긍정적"}.get(normalized_outlook(value), str(value or "미확인"))


def add_market_carry_context(existing: str, pending: dict, local_day: dt.date) -> str:
    """Add context to a genuine bond-spread alert; never emit a separate alert."""
    gap_text, asof = money_spread(pending)
    if "확인 불가" in gap_text or not gap_text.endswith("bp"):
        return existing
    try:
        gap = float(gap_text[:-2])
    except ValueError:
        return existing
    if gap < 125.0 or "■ 캐리·레버리지 전염 확인" in existing:
        return existing
    review = (
        "• 10월 23일 예정된 Moody’s 심사는 채권 포지션 청산의 확정 마감일이 아닙니다."
        if local_day < REVIEW_DATE else
        "• Moody’s는 2026년 10월 23일 프랑스 Aa3·부정적 전망을 유지했습니다"
        " (11월 19일 AFT 등급표·독립 보도 교차확인; 실시간 공식 페이지 직접 열람과 구분)."
    )
    sp_line, sp_url = sp_context(pending, local_day)
    section = "\n".join([
        "■ 캐리·레버리지 전염 확인",
        f"• 동일 기준일 프랑스-독일 시장금리차: {gap:.1f}bp ({asof}). 다음 감시 {base.next_spread_marker(gap)}.",
        "• 10월 2일 보도: 프랑스 국채·금리스와프 가격차에 투자한 레버리지 포지션 축소가 관측됐습니다.",
        "• 메모리주에 직접 영향을 줬는지는 미확인입니다."
        " 국채 유동성 악화·달러 및 엔화 변화·기술주 동반 매도가 확인돼야 전염 가설을 강화할 수 있습니다.",
        review,
        "• " + sp_line,
        *([f"• {'S&P France issuer decision' if sp_url == SP_ISSUER_NOV27 else 'France government S&P press'}: {sp_url}"] if sp_url else []),
        *(
            [
                "• ECB 11월 18일 금융안정보고서: 국채 레포시장의 헤지펀드 레버리지와"
                " 급격한 포지션 축소가 변동성을 증폭할 수 있다고 분석했습니다.",
                "• ECB 분석은 유럽 국채시장 전염 위험을 뒷받침하지만"
                " 한국 메모리주 매도의 직접 원인이나 특정 펀드 청산 규모를 입증하지는 않습니다.",
                "• ECB Financial Stability Review: "
                "https://www.ecb.europa.eu/press/financial-stability-publications/fsr/html/ecb.fsr202611~e03b919d36.en.html",
            ] if local_day >= dt.date(2026, 11, 18) else []
        ),
    ])
    marker = "■ 시장 영향"
    return existing.replace(marker, section + "\n\n" + marker, 1) if marker in existing else existing + "\n\n" + section


def main() -> int:
    base.OUT.mkdir(parents=True, exist_ok=True)
    pending = base.load_json(base.PENDING, {})
    if not pending:
        STATUS.write_text("공식 국채 감시 대기: 공유 상태 파일 없음\n", encoding="utf-8")
        return 0
    state = base.load_json(base.STATE, {})
    existing_credit = state.get("france_credit") or {}
    now = dt.datetime.now(KST)
    local_day = now.astimezone(PARIS).date()
    sp_previous = existing_credit.get("sp_last_official") or VERIFIED_SP_SNAPSHOT
    moody_previous = existing_credit.get("last_official") or VERIFIED_AFT_SNAPSHOT
    official, errors = fetch_rating(
        min_moodys_date=max(moody_previous.get("decision_date") or "", VERIFIED_AFT_SNAPSHOT["decision_date"]),
        min_sp_date=max(sp_previous.get("decision_date") or "", VERIFIED_SP_SNAPSHOT["decision_date"]),
        today=local_day,
    )
    # A recovery gateway is not equivalent to direct official-source access.
    source_ok = bool(official and official.get("source_kind") in ("official_document", "secondary_text_recovery"))
    direct_official = bool(official and official.get("source_kind") == "official_document")
    fail_streak = (0 if direct_official else
                   int(existing_credit.get("source_fail_streak") or 0) + 1)
    # Do not fabricate a live rating when the issuer website and proxy reject
    # automation. Carry forward the date-stamped official snapshot only.
    if source_ok:
        rating = official
    else:
        previously_seen = existing_credit.get("last_official") or {}
        # Never restore the obsolete April 2026 Moody's value when the
        # October 23 result is already independently verified.
        # A live official page, if available, still takes priority.
        previous_date = str(previously_seen.get("decision_date") or "")
        baseline_date = VERIFIED_AFT_SNAPSHOT["decision_date"]
        best = previously_seen if previous_date > baseline_date else VERIFIED_AFT_SNAPSHOT
        rating = {
            **best,
            "source_kind": "historical_official_snapshot",
            "verified_on": best.get("verified_on", "2026-11-19"),
        }
    events = credit_events(local_day, existing_credit, rating)
    delivered = set(existing_credit.get("sent_keys") or [])
    sp_live = official.get("sp_rating") if official else None
    # The exact issuer release is a separate historical verification, not a live rating-table success.
    if local_day >= SP_REVIEW_DATE and not (sp_live and sp_live.get("decision_date","") >= SP_REVIEW_DATE.isoformat()) and sp_previous.get("decision_date","") < SP_REVIEW_DATE.isoformat():
        try:
            body, err = fetch_text(SP_ISSUER_NOV27, "Mozilla/5.0 (khs-france-rating/1.0)", timeout=10, attempts=1,
                response_validator=lambda raw: None if parse_sp_issuer_nov27(raw,local_day) else "S&P decision body invalid")
            sp_live = parse_sp_issuer_nov27(body,local_day) if body and err is None else sp_live
            if err:
                errors.append("S&P issuer decision: source unavailable")
        except Exception as exc:
            errors.append("S&P issuer decision: " + type(exc).__name__)
    events.extend(sp_review_events(local_day, delivered, sp_live, sp_previous))

    # Independent S&P government lane. Keep the existing rating-source failure
    # counter and the agency verification requirement intact.
    sp_notice, sp_errors, sp_probe = None, [], "not_due"
    sp_saved_government = existing_credit.get("sp_last_government_notice") or {}
    def sp_fetch(url):
        data, err = fetch_text(url, "Mozilla/5.0 (khs-france-rating-press/1.0)",
                               timeout=13, attempts=1, accept="text/html")
        if err is not None or not data:
            raise RuntimeError(err or "empty S&P ministry response")
        return data
    if local_day < SP_REVIEW_DATE and not sp_live:
        try:
            baseline = validate_sp_ministry_notice(
                sp_fetch(SP_MINISTRY_BASELINE), SP_MINISTRY_BASELINE, now, dt.date(2026, 5, 29))
            sp_probe = "historical_statement_verified" if baseline else "historical_statement_unverified"
        except Exception as exc:
            sp_probe = "historical_statement_fetch_failed"
            sp_errors.append(f"S&P ministry preflight: {type(exc).__name__} {str(exc)[:120]}")
    if local_day >= SP_REVIEW_DATE and not (sp_live and sp_live["decision_date"] >= SP_REVIEW_DATE.isoformat()):
        sp_notice, sp_errors = discover_sp_ministry_notice(sp_fetch, now)
        sp_probe = "government_statement_verified" if sp_notice else ("search_incomplete" if sp_errors else "no_matching_statement")
        if sp_notice:
            if sp_notice.get("reported_rating_by_government") and sp_notice.get("reported_outlook_by_government") and sp_notice.get("date", "") >= sp_saved_government.get("date", ""):
                sp_saved_government = sp_notice
            # Suppress only the misleading generic overdue reminder when an
            # independent government statement has been found.
            events = [e for e in events if e["kind"] != "sp_review_overdue"]
            key = f"sp_government_notice:{sp_notice['date']}"
            if not sp_notice_already_delivered(sp_notice, delivered):
                events.append({**sp_notice, "kind": "sp_government_notice", "key": key})


    # A past successful government result is preserved during access outages.
    if sp_saved_government and sp_saved_government.get("date", "") >= SP_REVIEW_DATE.isoformat():
        events = [e for e in events if e["kind"] != "sp_review_overdue"]
        if sp_notice_already_delivered(sp_saved_government, delivered):
            events = [e for e in events if not (e["kind"] == "sp_decision" and e.get("decision_date") == canonical_sp_notice(sp_saved_government) and e.get("rating") == sp_saved_government.get("reported_rating_by_government") and normalized_outlook(e.get("outlook")) == normalized_outlook(sp_saved_government.get("reported_outlook_by_government")))]

    # First-party French Finance Ministry is a backup for the AFT's HTTP 403
    # problem. A ministry response can confirm publication of an official
    # government statement, but it must NOT be interpreted as a Moody's
    # rating or outlook action without Moody's issuer decision.
    government_notice = None
    government_errors = []
    if local_day >= REVIEW_DATE:
        def government_fetch(url):
            data, err = fetch_text(
                url, "Mozilla/5.0 (khs-france-rating-press/1.0)",
                timeout=13, attempts=1, accept="text/html",
            )
            if err is not None or not data:
                raise RuntimeError(err or "empty ministry notice")
            return data
        government_notice, government_errors = discover_ministry_notice(government_fetch, now)
        if government_notice:
            digest = hashlib.sha256(government_notice["url"].encode("utf-8")).hexdigest()[:16]
            key = f"government_notice:{government_notice['date']}:{digest}"
            if key not in delivered:
                events.append({"kind": "government_rating_notice",
                               "key": key, "date": government_notice["date"],
                               "url": government_notice["url"],
                               "title": government_notice.get("title", ""),
                               "reported_rating_by_government": government_notice.get("reported_rating_by_government"),
                               "reported_outlook_by_government": government_notice.get("reported_outlook_by_government")})
    if not direct_official and fail_streak >= 4:
        key = "official_rating_source_unavailable:2026-10"
        if key not in delivered:
            events.append({"kind": "source_outage", "key": key})
    if (not source_ok and rating.get("decision_date", "") < REVIEW_DATE.isoformat()
            and now.astimezone(PARIS).date() >= dt.date(2026, 10, 24)):
        key = "review_unverified_after_due:2026-10-23"
        if key not in delivered:
            events.append({"kind": "review_overdue", "key": key})

    # A fresh, separately dated ECB official publication is a valid new
    # catalyst even when French bond yields have not crossed a new threshold.
    # Its event ID is stable and shares the existing Telegram dedupe lane.
    if ECB_FSR_KEY not in delivered:
        try:
            fsr_event = ecb_financial_stability_event(local_day, delivered)
            if fsr_event:
                events.append(fsr_event)
        except Exception as exc:
            errors.append(f"ECB November financial stability source: {type(exc).__name__}: {str(exc)[:120]}")

    next_credit = {
        "last_official": rating,
        "sp_last_official": (sp_live if sp_live is not None else sp_previous),
        "sp_last_government_notice": sp_saved_government,
        "sent_keys": list(dict.fromkeys(existing_credit.get("sent_keys") or [])),
        "checked_at_kst": now.isoformat(timespec="seconds"),
        "source_fail_streak": fail_streak,
        "sp_ministry_source_status": sp_probe,
        "sp_ministry_last_checked_kst": now.isoformat(timespec="seconds"),
        "source_access": ("official_document" if direct_official
                          else "secondary_text_recovery" if source_ok
                          else "access_restricted"),
    }
    if events:
        next_credit["sent_keys"] = list(dict.fromkeys(next_credit["sent_keys"] + [e["key"] for e in events]))
    pending["france_credit"] = next_credit
    base.PENDING.write_text(json.dumps(pending, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if base.ALERT.exists() and not events:
        # Same alert ID and delivery lane: no independent memory alert.
        original = base.ALERT.read_text(encoding="utf-8").strip()
        enriched = add_market_carry_context(original, pending, now.astimezone(PARIS).date())
        if enriched != original:
            base.ALERT.write_text(enriched + "\n", encoding="utf-8")

    if events:
        title, body = format_event(rating, events, pending, now)
        if base.ALERT.exists():
            # Preserve the existing sovereign-yield event and append new factual context.
            original = base.ALERT.read_text(encoding="utf-8").strip()
            base.ALERT.write_text(original + "\n\n" + body + "\n", encoding="utf-8")
        else:
            base.ALERT.write_text(body + "\n", encoding="utf-8")
            base.TITLE.write_text(title + "\n", encoding="utf-8")
        detail = base.load_json(base.DETAIL, {})
        detail.setdefault("related_events", []).extend(events)
        detail["moody_source"] = rating
        base.DETAIL.write_text(json.dumps(detail, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    STATUS.write_text(
        "\n".join([
            "# 프랑스 신용등급·국채 캐리 감시",
            f"- 조회: {now.isoformat(timespec='seconds')}",
            f"- 출처 상태: {'공식 페이지 직접 확인' if direct_official else '공식 페이지 직접 검증 미완료·보조 복원' if source_ok else '접근 제한·2026-11-19 AFT 검증 스냅샷 참고'}",
            f"- 최근 확인된 평가: Moody's {rating['rating']}, {rating['outlook']}, {rating['decision_date']}; 출처 단계 {rating.get('source_kind')}",
            f"- S&P 관측: {sp_live['rating'] + '/' + sp_live['outlook'] + '/' + sp_live['decision_date'] if sp_live else '실시간 공식 등급표 확인 불가 (과거 스냅샷만 보유)'}",
            f"- S&P 재무부 독립 확인: {sp_probe}",
            f"- S&P 결과 문맥: {sp_context(pending, local_day)[0]}",
            *([f"- S&P 재무부: {sp_notice['url']}"] if sp_notice else []),
            *([f"- S&P 재무부 보조원천: {x}" for x in sp_errors[:3]] if sp_errors else []),
            f"- 다음 심사: {rating['next_review'] or '미게시'}",
            f"- 연속 원문 오류: {fail_streak}",
            f"- 프랑스 재무부 공식 입장: {government_notice['url'] if government_notice else '신규 확인 없음'}",
            f"- 이번 새 이벤트: {len(events)}",
            f"- 중복키: {', '.join(x['key'] for x in events) if events else '없음'}",
            f"- 공식 페이지: {rating['url']}",
            *([f"- {x}" for x in errors[:3]] if errors else []),
            *([f"- 재무부 보조원천: {x}" for x in government_errors[:2]] if government_errors else []),
        ]) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
