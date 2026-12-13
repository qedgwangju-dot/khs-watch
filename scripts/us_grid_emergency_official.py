#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

PJM_DASHBOARD = "https://emergencyprocedures.pjm.com/ep/pages/dashboard.jsf"
PJM_POSTING = "https://emergencyprocedures.pjm.com/ep/pages/viewposting.jsf?id={msg_id}"
DOE_202C_LIST = "https://www.energy.gov/ceser/2026-doe-202c-orders"


def doe_list_urls(now: dt.datetime) -> list[str]:
    # Use the US operating calendar, including the previous year at rollover.
    # This keeps the same official source family and existing freshness gate.
    day = now.astimezone(ZoneInfo("America/New_York")).date()
    years = [day.year]
    if day.month == 1 and day.day <= 3:
        years.append(day.year - 1)
    return [f"https://www.energy.gov/ceser/{year}-doe-202c-orders" for year in years]
HEADERS = {"User-Agent": "khs-watch/1.0 (+https://github.com/qedgwangju-dot/khs-watch)"}
KST = ZoneInfo("Asia/Seoul")
EPT = ZoneInfo("America/New_York")

GRID_MESSAGE_TYPES = (
    "maximum generation emergency/load management alert",
    "pre-emergency load mgmt reduction action",
    "emergency load mgmt reduction action",
    "deploy all resources action",
    "voltage reduction",
    "emergency use of back-up generator",
    "manual load dump",
    "special notice",
)

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
}


def fetch(url: str, timeout: int = 25) -> requests.Response:
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    return r


def norm(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def text_from_html(raw: str) -> str:
    return norm(BeautifulSoup(raw, "html.parser").get_text(" "))


def parse_ept(value: str) -> dt.datetime | None:
    value = norm(value)
    for fmt in ("%m.%d.%Y %H:%M", "%m/%d/%Y %H:%M"):
        try:
            naive = dt.datetime.strptime(value, fmt)
            return naive.replace(tzinfo=EPT)
        except ValueError:
            pass
    return None


def parse_english_date(value: str) -> dt.date | None:
    value = norm(value)
    m = re.search(
        r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),\s+(\d{4})\b",
        value,
        re.I,
    )
    if not m:
        return None
    return dt.date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)))


def ko_date(value: dt.date | dt.datetime | None) -> str:
    if value is None:
        return "확인 불가"
    return f"{value.year}년 {value.month}월 {value.day}일"


def ko_datetime(value: dt.datetime | None, tz: ZoneInfo = KST) -> str:
    if value is None:
        return "확인 불가"
    local = value.astimezone(tz)
    label = "KST" if tz == KST else "EPT"
    return f"{local.year}년 {local.month}월 {local.day}일 {local:%H:%M} {label}"


def posting_window_from_body(body: str) -> tuple[dt.datetime | None, dt.datetime | None]:
    m = re.search(
        r"(?:issued\s+)?from\s+(\d{1,2}:\d{2})\s+on\s+(\d{2}\.\d{2}\.\d{4})\s+through\s+(\d{1,2}:\d{2})\s+on\s+(\d{2}\.\d{2}\.\d{4})",
        body,
        re.I,
    )
    if not m:
        return None, None
    start = parse_ept(f"{m.group(2)} {m.group(1)}")
    end = parse_ept(f"{m.group(4)} {m.group(3)}")
    return start, end


def posting_relevant(message_type: str, body: str) -> bool:
    low_type = message_type.lower()
    low_body = body.lower()
    if "special notice" in low_type:
        return "202(c)" in low_body or "202 c" in low_body
    return any(term in low_type for term in GRID_MESSAGE_TYPES)


def parse_pjm_posting_html(raw: str, url: str) -> dict | None:
    text = text_from_html(raw)
    id_match = re.search(r"Msg ID:\s*(\d+)", text, re.I)
    type_match = re.search(r"Message Type:\s*(.*?)\s*Priority:", text, re.I)
    priority_match = re.search(r"Priority:\s*(.*?)\s*Effective Start Time:", text, re.I)
    start_match = re.search(
        r"Effective Start Time:\s*(\d{2}\.\d{2}\.\d{4}\s+\d{1,2}:\d{2})",
        text,
        re.I,
    )
    end_match = re.search(
        r"Effective End Time:\s*(\d{2}\.\d{2}\.\d{4}\s+\d{1,2}:\d{2})",
        text,
        re.I,
    )
    region_match = re.search(
        r"Regions\s+(.*?)\s+(?:A\s+|An\s+|The\s+|Additional Comments:)",
        text,
        re.I,
    )
    if not (id_match and type_match and start_match):
        return None
    message_type = norm(type_match.group(1))
    # PJM publishes exercise postings alongside live operating messages.
    # A drill must never become an actual power-emergency Telegram alert.
    if re.search(r"\b(?:drill|exercise|training)\b", message_type, re.I):
        return None
    body_start = type_match.end()
    body = text[body_start:]
    if not posting_relevant(message_type, body):
        return None
    if re.search(r"\bthis is (?:the |a )?(?:\w+\s+){0,5}(?:drill|exercise)\b", body, re.I):
        return None
    effective_start = parse_ept(start_match.group(1))
    effective_end = parse_ept(end_match.group(1)) if end_match else None
    op_start, op_end = posting_window_from_body(body)
    return {
        "kind": "pjm",
        "id": f"pjm:{id_match.group(1)}",
        "msg_id": id_match.group(1),
        "message_type": message_type,
        "priority": norm(priority_match.group(1)) if priority_match else "",
        "effective_start": effective_start,
        "effective_end": effective_end,
        "operational_start": op_start,
        "operational_end": op_end,
        "regions": norm(region_match.group(1)) if region_match else "",
        "body": body,
        "url": url,
    }


def collect_pjm(now: dt.datetime) -> tuple[list[dict], list[str]]:
    errors: list[str] = []
    out: list[dict] = []
    try:
        dashboard = fetch(PJM_DASHBOARD).text
        dash_text = text_from_html(dashboard)
        ids = list(dict.fromkeys(re.findall(r"Msg ID:\s*(\d+)", dash_text, re.I)))[:40]
        # Some JSF renders retain direct posting links even when text extraction changes.
        ids += [
            m.group(1)
            for m in re.finditer(r"viewposting\.jsf\?id=(\d+)", dashboard, re.I)
            if m.group(1) not in ids
        ]
        if not ids and "no records found" not in dash_text.lower():
            errors.append("PJM dashboard: no posting IDs or explicit empty-result marker")
        for msg_id in ids[:40]:
            url = PJM_POSTING.format(msg_id=msg_id)
            try:
                detail = fetch(url, 20).text
                detail_text = text_from_html(detail)
                # Distinguish invalid/redirected pages from valid non-emergency notices.
                identity = re.search(r"Msg ID:\s*(\d+)", detail_text, re.I)
                if (not identity or identity.group(1) != msg_id
                        or not re.search(r"Message Type:\s*.*?\s*Priority:", detail_text, re.I)
                        or not re.search(r"Effective Start Time:\s*\d{2}\.\d{2}\.\d{4}\s+\d{1,2}:\d{2}", detail_text, re.I)):
                    errors.append(f"PJM {msg_id}: invalid posting structure or identity")
                    continue
                event = parse_pjm_posting_html(detail, url)
                if event:
                    out.append(event)
            except Exception as exc:
                errors.append(f"PJM {msg_id}: {type(exc).__name__}")
    except Exception as exc:
        errors.append(f"PJM dashboard: {type(exc).__name__}")
    return out, errors


def extract_doe_detail_links(raw: str) -> list[str]:
    soup = BeautifulSoup(raw, "html.parser")
    links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = urllib.parse.urljoin(DOE_202C_LIST, a.get("href") or "")
        low = href.lower()
        if "energy.gov/ceser/federal-power-act-section-202c-" not in low:
            continue
        if href not in links:
            links.append(href)
    return links[:40]


def doe_party(text: str) -> str:
    low = text.lower()
    if "pjm interconnection" in low:
        return "PJM"
    if "northern indiana public service company" in low and "midcontinent independent system operator" in low:
        return "NIPSCO·MISO"
    if "centerpoint energy" in low and "midcontinent independent system operator" in low:
        return "CenterPoint Energy·MISO"
    if "duke energy carolinas" in low or "duke energy progress" in low:
        return "Duke Energy"
    # Centralia is the order recipient; SPP Western RC is a dispatch/reliability role.
    if "transalta centralia generation" in low and "centralia" in low:
        return "TransAlta"
    if "orlando utilities commission" in low:
        return "OUC"
    if "southwest power pool" in low:
        return "SPP"
    if "midcontinent independent system operator" in low:
        return "MISO"
    return "대상 기관 확인 필요"


DOE_DATE_PATTERN = (
    r"(?:January|February|March|April|May|June|July|August|"
    r"September|October|November|December)\s+\d{1,2},\s+\d{4}"
)


def parse_doe_effective_period(text: str, issue_date: dt.date | None = None) -> tuple[dt.date | None, dt.date | None]:
    """Read the complete effective window from the SAME DOE order text."""
    # Real DOE variations: "upon issuance", time before or after the date,
    # and "continues until". Only use the issue date when the order explicitly
    # declares that it becomes effective upon issuance.
    window = re.search(
        rf"\b(?:effective|in\s+effect)\s+(?P<start>[^.]{{1,110}}?)\s*,?\s*"
        rf"(?:and\s+)?(?:shall\s+expire|expires?|(?:continues?\s+)?until|through)\s+"
        rf"(?:at\s+[^.,]{{1,45}}?\s+on\s+|on\s+)?(?P<end>{DOE_DATE_PATTERN})",
        text, re.I,
    )
    if window:
        start_text = window.group("start")
        start = parse_english_date(start_text)
        if start is None and re.fullmatch(r"(?:beginning\s+)?upon\s+(?:its\s+)?issuance\s*", start_text, re.I):
            start = issue_date
        end = parse_english_date(window.group("end"))
        if start and end and start <= end and (end - start).days <= 366:
            return start, end
    patterns = (
        # Official short-duration orders may state an hour before each date.
        rf"\b(?:is\s+)?(?:effective|in\s+effect)\s+"
        rf"(?:beginning\s+|from\s+)?(?:at\s+[^.]{{0,45}}?\s+)?(?:on\s+)?"
        rf"({DOE_DATE_PATTERN})\s*,?\s*(?:and\s+)?"
        rf"(?:shall\s+expire|expires?|through|until|to)\s+"
        rf"(?:at\s+[^.]{{0,45}}?\s+)?(?:on\s+)?({DOE_DATE_PATTERN})",
        # "is effective October 13, 2026, through October 16, 2026"
        rf"\b(?:is\s+)?(?:effective|in\s+effect)\s+"
        rf"(?:beginning\s+(?:on\s+)?|from\s+|on\s+)?"
        rf"({DOE_DATE_PATTERN})\s*,?\s*(?:through|until|to)\s+({DOE_DATE_PATTERN})",
        # "effective from July 14, 2026 and shall expire ... on July 21, 2026"
        rf"\b(?:effective|in\s+effect)\s+"
        rf"(?:beginning\s+(?:on\s+)?|from\s+|on\s+)?"
        rf"({DOE_DATE_PATTERN}).{{0,180}}?"
        rf"(?:shall\s+expire|expires?|until|through)\s+"
        rf"(?:at\s+[^.]{{0,45}}?\s+)?(?:on\s+)?({DOE_DATE_PATTERN})",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            start, end = parse_english_date(match.group(1)), parse_english_date(match.group(2))
            if start and end and start <= end and (end - start).days <= 366:
                return start, end

    # "The order is effective September 17 through September 18, 2026"
    match = re.search(
        r"\b(?:effective|in\s+effect)\s+"
        r"(?:beginning\s+(?:on\s+)?|from\s+|on\s+)?"
        r"(January|February|March|April|May|June|July|August|September|October|November|December)"
        r"\s+(\d{1,2})\s+through\s+"
        r"(January|February|March|April|May|June|July|August|September|October|November|December)"
        r"\s+(\d{1,2}),\s+(\d{4})",
        text,
        re.I,
    )
    if match:
        year = int(match.group(5))
        start = dt.date(year, MONTHS[match.group(1).lower()], int(match.group(2)))
        end = dt.date(year, MONTHS[match.group(3).lower()], int(match.group(4)))
        if start <= end and (end - start).days <= 366:
            return start, end
    return None, None


def parse_doe_detail_html(raw: str, url: str) -> dict | None:
    text = text_from_html(raw).translate(str.maketrans({"–": "-", "—": "-", "‑": "-"}))
    # DOE sometimes retains the original order number in a page title/URL
    # while publishing a later renewal (e.g. 25B) in its dated body.
    url_match = re.search(r"(?:order-no-|order-)(202-\d{2}-\d{1,2}[A-Z]?)", url, re.I)
    requested = url_match.group(1).upper() if url_match else ""
    def compatible(number):
        return not requested or number == requested or (
            requested[-1].isdigit() and re.fullmatch(re.escape(requested) + r"[A-Z]", number)
        )
    issuance = list(re.finditer(
        rf"\bOn\s+({DOE_DATE_PATTERN})\s*,?\s*.{{0,220}}?\b(?:issued|extended|renewed)\b"
        rf".{{0,120}}?\bOrder\s+No\.?\s*(202-\d{{2}}-\d{{1,2}}[A-Z]?)",
        text, re.I,
    ))
    choices = [(parse_english_date(m.group(1)), i, m) for i, m in enumerate(issuance)
               if compatible(m.group(2).upper()) and parse_english_date(m.group(1))]
    if choices:
        _, idx, match = max(choices, key=lambda row: (row[0], row[1]))
        text = text[match.start():issuance[idx + 1].start() if idx + 1 < len(issuance) else len(text)]
    order_match = re.search(r"Order No\.?\s*(202-\d{2}-\d{1,2}[A-Z]?)", text, re.I)
    if not order_match:
        return None
    order_no = order_match.group(1).upper()
    # Prevent a related-order link or outdated response from being mistaken for
    # the order named in the URL.
    if not compatible(order_no) or (requested != order_no and requested and not choices):
        return None

    issue_match = re.search(
        r"On\s+((?:January|February|March|April|May|June|July|August|September|October|November|December)"
        r"\s+\d{1,2},\s+\d{4})",
        text,
        re.I,
    )
    issue_date = parse_english_date(issue_match.group(1)) if issue_match else None
    start_date, end_date = parse_doe_effective_period(text, issue_date)

    # Do not suppress a freshly issued, identified order solely because a new
    # effective-date format is not understood. The collector records the
    # missing dates as a source error; the renderer labels them unconfirmed.
    if not issue_date:
        return None
    if order_no == "202-26-54":
        if not (start_date and end_date):
            return None
        low = text.lower()
        if not ("transalta centralia generation" in low and "centralia" in low
                and re.search(r"\bunit\s+2\b", low)
                and "gridforce energy management" in low
                and "southwest power pool western rc" in low
                and "available to operate" in low):
            return None

    # DOE order 202-26-52 is specific to Eddystone Units 3/4.
    # A mismatched redirected/abbreviated page must not be advertised as a
    # system-wide backup-generator authorization.
    if order_no == "202-26-52":
        lower = text.lower()
        if not ("eddystone" in lower and re.search(r"units?\s+3\s+(?:and|&)\s+4", lower)):
            return None

    return {
        "kind": "doe",
        "id": f"doe:{order_no}",
        "order_no": order_no,
        "party": doe_party(text),
        "issue_date": issue_date,
        "effective_start_date": start_date,
        "effective_end_date": end_date,
        "body": text,
        "url": url,
    }

def collect_doe(now: dt.datetime) -> tuple[list[dict], list[str]]:
    errors: list[str] = []
    out: list[dict] = []
    checked_links: set[str] = set()
    for list_url in doe_list_urls(now):
        try:
            raw = fetch(list_url).text
            links = extract_doe_detail_links(raw)
            if not links:
                errors.append(f"DOE list {list_url}: no official order links parsed")
                continue
        except Exception as exc:
            errors.append(f"DOE list {list_url}: {type(exc).__name__}")
            continue
        for url in links:
            if url in checked_links:
                continue
            checked_links.add(url)
            try:
                event = parse_doe_detail_html(fetch(url, 20).text, url)
                if event is None:
                    errors.append(f"DOE detail {url}: order identity/date/scope parse failure")
                elif event.get("party") == "대상 기관 확인 필요":
                    low = event["body"].lower()
                    # Preserve the established mainland alert scope. Explicitly
                    # disclose recognized territorial pages rather than declaring
                    # them a parser failure or silently expanding send coverage.
                    if ("puerto rico electric power authority" in low or "guam power authority" in low):
                        print(f"grid_existing_scope_excluded={event['id']} territory_order=true")
                    else:
                        errors.append(f"DOE detail {url}: order recipient unrecognized")
                else:
                    if not (event.get("effective_start_date") and event.get("effective_end_date")):
                        errors.append(f"DOE detail {url}: effective window unconfirmed")
                    out.append(event)
            except Exception as exc:
                errors.append(f"DOE detail {url}: {type(exc).__name__}")
    # newest first, missing dates last
    out.sort(key=lambda x: x.get("issue_date") or dt.date.min, reverse=True)
    return out[:30], errors


def event_is_alertable(event: dict, now: dt.datetime) -> bool:
    now_kst = now.astimezone(KST)
    if event["kind"] == "pjm":
        end = event.get("operational_end") or event.get("effective_end")
        start = event.get("effective_start")
        if end is not None and now.astimezone(EPT) > end + dt.timedelta(minutes=30):
            return False
        if start is not None and now.astimezone(EPT) - start > dt.timedelta(hours=36):
            return False
        return True
    issue = event.get("issue_date")
    if issue is None:
        return False
    if event.get("party") in {"", None, "대상 기관 확인 필요"}:
        return False
    if not event.get("order_no"):
        return False
    return 0 <= (now_kst.date() - issue).days <= 2


def pjm_notice_stage(event: dict) -> str:
    """Differentiate a filed request, an obtained order, and resource need."""
    body = event.get("body", "").lower()
    if "has identified a reliability need to utilize" in body:
        return "resources_needed"
    if "has not identified a reliability need to utilize" in body:
        return "resources_not_needed"
    if "has received doe 202(c)" in body or "applicability" in body:
        return "order_applicability"
    if "has obtained a 202(c) order" in body or "has obtained a 202(c)" in body:
        return "order_obtained"
    if "has requested a 202(c) order" in body or "has requested a 202(c)" in body:
        return "order_requested"
    if "request for 202(c)" in body:
        return "request_mentioned"
    return "other"


def pjm_title(event: dict) -> str:
    t = event.get("message_type", "")
    low = t.lower()
    if "eea 1" in low or "eea1" in low:
        return "PJM, EEA1·최대발전 비상경보 발령"
    if "emergency load mgmt reduction action" in low and "pre-emergency" not in low:
        return "PJM, 비상 수요감축 실행 지시"
    if "deploy all resources action" in low:
        return "PJM, 가용 발전·수요자원 전면 동원 지시"
    if "voltage reduction" in low:
        if "warning" in low or "alert" in low:
            return "PJM, 전압 저감 사전경보"
        return "PJM, 전압 저감 조치"
    if "emergency use of back-up generator action" in low:
        return "PJM, 대형부하 비상 백업발전 실제 동원 단계 발령"
    if "emergency use of back-up generator warning" in low:
        return "PJM, 대형부하 비상 백업발전 동원 경고 발령"
    if "manual load dump" in low:
        return "PJM, EEA3·수동 부하차단 단계 진입"
    if "special notice" in low and "202(c)" in event.get("body", "").lower():
        stage = pjm_notice_stage(event)
        if stage == "resources_needed":
            return "PJM, DOE 202(c) 지정자원 운영 필요 판정"
        if stage == "resources_not_needed":
            return "PJM, DOE 202(c) 지정자원 운영 불필요 판정"
        if stage == "order_applicability":
            return "PJM, DOE 202(c) 명령의 운영 적용 공지"
        if stage == "order_obtained":
            return "PJM, DOE 202(c) 명령 확보·사전 조율 공지"
        if stage in {"order_requested", "request_mentioned"}:
            return "PJM, DOE 202(c) 긴급명령 요청·사전 준비 공지"
        return "PJM, DOE 202(c) 관련 특별공지"
    if "pre-emergency load mgmt reduction action" in low:
        return "PJM, 비상 전 수요감축 실행 지시"
    return f"PJM, {t}"


def pjm_stage_explanation(event: dict) -> str:
    low = event.get("message_type", "").lower()
    body_low = event.get("body", "").lower()
    if "pre-emergency load mgmt reduction action" in low:
        return (
            "PJM이 등록된 수요반응 자원에 전력 사용 감축을 지시한 단계입니다. "
            "해당 상품 요건에 따라 이행이 의무이며, PJM 해제 지시까지 감축을 유지해야 합니다. "
            "감축 개시시각은 지역별 상세 내역과 DR Hub 등록정보에 따릅니다. "
            "이 공지만으로 실제 감축 MW·MWh는 알 수 없으며, 일반 고객 순환정전이나 "
            "대형부하 비상 백업발전 가동을 의미하지 않습니다."
        )
    if "emergency load mgmt reduction action" in low:
        return (
            "PJM이 비상단계에서 등록된 수요반응 자원에 전력 사용 감축을 지시했습니다. "
            "상품 조건에 따른 이행이 의무이며 실제 감축 MW·MWh는 별도 확인해야 합니다. "
            "일반 고객 순환정전이나 대형부하 백업발전 동원과는 다른 조치입니다."
        )
    if "deploy all resources action" in low:
        return "PJM이 가용 발전·수요반응 자원의 투입을 지시한 단계입니다. 실제 동원량과 적용 자원은 추가 확인이 필요합니다."
    if "voltage reduction" in low:
        if "warning" in low or "alert" in low:
            return "전력계통 전압 저감 가능성을 경고한 단계이며 실제 저감 실행 지시는 아닙니다."
        return "계통 전압을 낮춰 전력 수요를 경감하도록 지시한 단계입니다. 적용 지역과 해제시각은 별도 확인해야 합니다."
    if "eea 1" in low or "eea1" in low:
        explanation = (
            "EEA1은 공급여력이 부족해질 가능성에 대비하는 조기경보이며, "
            "순환정전 지시나 대형부하 백업발전 실제 동원을 뜻하지 않습니다."
        )
        if "early return time" in body_low and "planned outage" in body_low:
            explanation += (
                " 계획정비 중인 발전기에 대해 운전자는 조기 복귀 예상시간을 PJM에 제공하고 "
                "eDART(발전·송전설비 정지 일정 관리시스템)에 갱신해야 합니다. "
                "이는 기존 정비 종료 예정일을 바꾸는 지시는 아닙니다."
            )
        return explanation
    if "emergency use of back-up generator action" in low:
        return "대형부하가 백업발전을 실제 가동하도록 지시하는 단계입니다."
    if "emergency use of back-up generator warning" in low:
        return "대형부하 백업발전 가동 가능성을 사전 경고하는 단계이며, 실제 동원 지시는 아닙니다."
    if "manual load dump" in low:
        return "EEA3에서 추가 비상자원으로도 부족해 강제 부하차단이 필요한 단계입니다."
    if "special notice" in low:
        stage = pjm_notice_stage(event)
        if stage == "resources_not_needed":
            return (
                "미 에너지부(DOE) 202(c) 명령은 존재하지만 PJM은 해당 운영일에 명령서 별첨 A 지정자원을 "
                "사용할 필요가 없다고 판정했습니다. 실제 급전·백업발전 동원이 아닙니다."
            )
        if stage == "resources_needed":
            return (
                "PJM은 해당 운영일에 미 에너지부(DOE) 202(c) 명령서 별첨 A의 지정자원이 "
                "필요하다고 판정했습니다. 실제 급전은 별도 운전지시에 따르며 "
                "최대출력 상시운전 지시나 대형부하 백업발전 실제 가동을 뜻하지 않습니다."
            )
        if stage == "order_applicability":
            return (
                "DOE 202(c) 명령의 지정자원별 운영 적용범위를 알린 공지입니다. "
                "급전 및 백업발전 실제 가동 여부는 별도 지시로 확인해야 합니다."
            )
        if stage == "order_obtained":
            return (
                "PJM은 DOE 202(c) 명령을 이미 확보했다고 공지했습니다. "
                "송전사업자·배전회사·전력공급회사가 배출제한 발전기와 대형부하 "
                "비상 백업발전의 비상운영을 사전 조율하도록 안내했으며, "
                "이는 백업발전 실제 가동 지시가 아닙니다."
            )
        if stage in {"order_requested", "request_mentioned"}:
            return (
                "PJM이 DOE에 202(c) 긴급명령을 요청하고 비상자원 운용을 준비하는 공지입니다. "
                "DOE 명령 발령이나 백업발전 실제 동원을 뜻하지 않습니다."
            )
        return "202(c) 관련 특별공지의 적용범위와 실제 운전지시를 확인해야 합니다."
    return "PJM 공식 비상운영 단계의 실제 의미는 메시지 정의와 운전지시를 함께 확인해야 합니다."

def pjm_message_stage_label(event: dict) -> str:
    message_type = str(event.get("message_type") or "")
    low = message_type.lower()
    if "eea 1" in low or "eea1" in low:
        return "최대발전·부하관리 비상경보 / 전력비상경보 1단계(NERC EEA1)"
    if "pre-emergency load mgmt reduction action" in low:
        return "비상 전 수요감축 실행 지시(이행 의무)"
    if "emergency load mgmt reduction action" in low:
        return "비상 수요감축 실행 지시(이행 의무)"
    if "deploy all resources action" in low:
        return "가용 발전·수요자원 전면 동원 지시"
    if "voltage reduction" in low:
        return "전압 저감 사전경보" if ("warning" in low or "alert" in low) else "전압 저감 조치"
    if "special notice" in low:
        return "특별공지"
    if "emergency use of back-up generator action" in low:
        return "대형부하 비상 백업발전 실제 동원 지시"
    if "emergency use of back-up generator warning" in low:
        return "대형부하 비상 백업발전 동원 경고"
    if "manual load dump" in low:
        return "강제 부하차단 / 전력비상경보 3단계(NERC EEA3)"
    return "비상운영 단계(세부 유형 확인 필요)"


def doe_content(event: dict) -> tuple[str, str]:
    body = event.get("body", "")
    low = body.lower()
    party = event.get("party", "")
    if party == "PJM":
        if "wagner generating station" in low and re.search(r"\bunit\s+4\b", low) and "talen" in low:
            return ("PJM과 Talen Energy가 메릴랜드주 Wagner 발전소 4호기를 예상 전력수요 대응에 필요한 경우 운전할 수 있도록 한 명령입니다.",
                    "특정 발전소 운전 허용이며 PJM 전체 정전이나 대형부하 백업발전기의 실제 가동을 뜻하지 않습니다.")
        if event.get("order_no") == "202-26-52" and "eddystone" in low:
            content = (
                "PJM과 Constellation이 펜실베이니아 Eddystone 발전소 3·4호기의 "
                "가동 가능 상태를 유지하고, 전력망 비상 대응에 필요한 시간에만 "
                "경제급전해 비용을 최소화하도록 하는 명령입니다."
            )
            distinction = (
                "특정 발전소 2개 호기의 운전 가능 상태 유지 지시입니다. "
                "PJM 전역의 백업발전기·대형부하 상시 동원이나 "
                "최대출력 운전·순환정전을 지시한 것은 아닙니다."
            )
            return content, distinction
        # Historical DOE 202-26-45/50 orders included a last-resort backup
        # generator authorization. Never transfer that wording to every PJM order.
        if ("backup generation" in low or "back-up generator" in low) and (
            "last resort" in low or "eea 3" in low
        ):
            content = (
                "PJM이 명령서 지정 발전자원을 필요 시 급전하며, EEA3 직전·"
                "EEA3에서는 최후수단으로 백업발전기를 운용할 수 있게 한 명령입니다."
            )
            return content, "실제 개별 급전 여부는 후속 운전지시로 확인해야 하며 상시 최대출력 지시가 아닙니다."
        return (
            "PJM에 관한 연방전력법 202(c) 명령입니다. 개별 지정자원·운전조건을 원문에서 확인해야 합니다.",
            "명령 자체로 대형부하 백업발전기 전역 동원이나 순환정전을 뜻하지 않습니다.",
        )
    if party == "TransAlta" and "centralia" in low and re.search(r"\bunit\s+2\b", low) and "available to operate" in low:
        # Capacity is independently documented in the signed 202-26-54 order
        # (p.1), not actual MW dispatched; do not infer future capacities.
        capacity = " (명판용량 729.9MW, 명령서 기준)" if event.get("order_no") == "202-26-54" else ""
        dispatch = ""
        if "gridforce energy management" in low and "southwest power pool western rc" in low:
            dispatch = " Gridforce(수급균형 책임기관) 또는 SPP 서부 전력계통 신뢰도 조정기관의 지시에 따라 필요할 때 운전합니다."
        content = f"TransAlta가 미국 워싱턴주 센트럴리아(Centralia) 석탄발전소 2호기{capacity}의 가동 가능 상태를 유지하도록 한 명령입니다." + dispatch
        distinction = "실제 발전 개시·상시 최대출력 운전·신규 발전설비 증설을 뜻하지 않으며 실제 동원 MW·MWh는 별도 확인해야 합니다."
        if event.get("order_no") == "202-26-54":
            distinction = "기존 명령 202-26-44(2026년 12월 11일 종료)에 이어 90일 연장된 가동 가능 상태 유지 명령입니다. 용량자원으로 산입하지 않으며 " + distinction
        return content, distinction
    if party == "OUC" and "stanton" in low and re.search(r"\bunit\s+1\b", low) and "available to operate" in low:
        return ("올랜도 공공전력기관(OUC)이 플로리다주 Stanton 발전소 1호기의 가동 가능 상태를 유지하도록 한 명령입니다.",
                "실제 발전 개시·상시 최대출력 지시를 뜻하지 않습니다.")
    if party == "MISO" and "campbell" in low and "consumers energy" in low and "available to operate" in low:
        return ("MISO(미 중부 전력계통 운영기관)와 Consumers Energy가 미시간주 J.H. Campbell 발전소의 가동 가능 상태를 유지하도록 한 명령입니다.",
                "실제 급전량과 비용 최소화 운전 조건은 후속 공식 자료로 구분해 확인해야 합니다.")
    if party == "NIPSCO·MISO":
        content = "NIPSCO·MISO가 R.M. Schahfer 발전소 17·18호기를 운전 가능한 상태로 유지하고 비용 최소화를 위해 경제급전을 적용하도록 한 명령입니다."
        distinction = "PJM의 대형부하 백업발전 명령이 아니며, 폐지·정지 예정 발전자원의 공급능력을 계속 보존하는 조치입니다."
        return content, distinction
    if "backup generation" in low or "backup generators" in low:
        return (
            "공식 원문에 명시된 지정자원·백업발전 운용 권한을 부여한 202(c) 명령입니다.",
            "실제 가동 여부와 적용 조건은 계통운영자의 후속 필요 판정으로 확인해야 합니다.",
        )
    return (
        "DOE가 연방전력법 202(c)에 따라 전력계통 신뢰도 유지를 위한 긴급 운용을 지시한 명령입니다.",
        "세부 대상 자원과 운전조건은 해당 명령 원문을 기준으로 확인해야 합니다.",
    )


def pjm_region_label(regions: object) -> str:
    """Explain the type of region; retain PJM's exact operational zone codes."""
    value = norm(str(regions or "")) or "PJM-RTO"
    if value.upper() == "PJM-RTO":
        return "PJM 관할 전력계통 전체(PJM-RTO)"
    return f"PJM 전력 운영구역: {value} (공식 운영구역 식별코드)"


def render_event(event: dict, now: dt.datetime) -> str:
    if event["kind"] == "pjm":
        op_start = event.get("operational_start")
        op_end = event.get("operational_end")
        eff_start = event.get("effective_start")
        eff_end = event.get("effective_end")
        timeline = []
        if eff_start:
            timeline.append(
                f"• 공식 효력 시작: {ko_datetime(eff_start, KST)} ({ko_date(eff_start.astimezone(EPT))} {eff_start.astimezone(EPT):%H:%M} EPT)"
            )
        if op_start and op_end:
            timeline.append(
                f"• 경보 대상 운영시간: {ko_datetime(op_start, KST)} ~ {ko_datetime(op_end, KST)}"
            )
        elif eff_end:
            timeline.append(
                f"• 공식 효력: {ko_datetime(eff_start, KST)} ~ {ko_datetime(eff_end, KST)}"
            )
        if "load mgmt reduction action" in str(event.get("message_type") or "").lower():
            raw_body = str(event.get("body") or "")
            lead = re.search(
                r"Lead\s+Time\(s\)\s+dispatched:\s*(.*?)(?:Product\(s\)\s+dispatched|$)",
                raw_body, re.I | re.S,
            )
            times = re.findall(r"(?:Long|Short|Quick)_(120|60|30)", lead.group(1), re.I) if lead else []
            timeline.append(
                "• 감축 사전 대응시간: " + (
                    "·".join(f"{minute}분" for minute in times) if times else "지역별 상세정보 확인"
                )
            )
        return "\n".join(
            [
                "🚨 미국 전력망 비상운영·PJM 중요 변화",
                "",
                pjm_title(event),
                "",
                *timeline,
                f"• 단계: {pjm_message_stage_label(event)}",
                f"• 적용 지역: {pjm_region_label(event.get('regions'))}",
                f"• 실제 내용: {pjm_stage_explanation(event)}",
                "• 다음 확인: EEA 단계 상·하향, 수요반응·백업발전 실제 동원 MW·MWh, 지정자원 운전지시, 비상조치 해제시각",
                "",
                f'<a href="{event["url"]}">원문</a>',
            ]
        )

    party = event.get("party", "대상 기관 확인 필요")
    content, distinction = doe_content(event)
    region = party
    if (party == "TransAlta" and "southwest power pool western rc" in str(event.get("body") or "").lower()):
        region = "TransAlta·SPP 서부"
    heading = f"🚨 미국 전력망 비상운영·{region} 중요 변화"
    return "\n".join(
        [
            heading,
            "",
            f"DOE, {party}에 202(c) 긴급명령 {event.get('order_no')} 발령",
            "",
            f"• DOE 발령일: {ko_date(event.get('issue_date'))}",
            f"• 효력 시작일: {ko_date(event.get('effective_start_date'))}",
            f"• 종료 예정일: {ko_date(event.get('effective_end_date'))}",
            "• 단계: 연방전력법 202(c) 긴급명령",
            f"• 실제 내용: {content}",
            f"• 구분: {distinction}",
            "• 다음 확인: 실제 발전자원 동원 MW·MWh, 계통 비상단계, 명령의 연장·종료, 후속 자원목록·운전지시",
            "",
            f'<a href="{event["url"]}">원문</a>',
        ]
    )


def collect_all(now: dt.datetime) -> tuple[list[dict], list[str]]:
    pjm, pjm_errors = collect_pjm(now)
    doe, doe_errors = collect_doe(now)
    events = pjm + doe
    # Stable identity, newest first.
    def sort_key(item: dict):
        if item["kind"] == "pjm":
            when = item.get("effective_start")
            return when.timestamp() if when else 0
        date = item.get("issue_date")
        return dt.datetime.combine(date, dt.time.max, tzinfo=KST).timestamp() if date else 0
    events.sort(key=sort_key, reverse=True)
    return events, pjm_errors + doe_errors


def self_test() -> None:
    pjm_html = """
    <html><body>
    Msg ID: 105520
    Message Type: Maximum Generation Emergency/Load Management Alert-Capacity Emergency-NERC EEA 1
    Priority: Alert
    Effective Start Time: 09.16.2026 13:05
    Regions PJM-RTO
    A Maximum Generation Emergency/Load Management Alert-Capacity Emergency-NERC EEA 1
    has been issued from 00:01 on 09.17.2026 through 23:59 on 09.17.2026 .
    Maximum Generation Emergency has been called into the operating capacity.
    </body></html>
    """
    p = parse_pjm_posting_html(pjm_html, PJM_POSTING.format(msg_id="105520"))
    assert p and p["msg_id"] == "105520"
    assert p["operational_end"] and p["operational_end"].date() == dt.date(2026, 9, 17)
    stale_now = dt.datetime(2026, 9, 19, 15, 27, tzinfo=KST)
    assert not event_is_alertable(p, stale_now), "expired 105520 must not re-alert on Sep 19"

    pre_order_notice_html = """
    <html><body>
    Msg ID: 105521
    Message Type: Special Notice
    Priority: Informational
    Effective Start Time: 09.16.2026 13:11
    Regions PJM-RTO
    A Special Notice : Request for 202(c) Emergency Use of Back-up Generators and Running Emissions Limited Generation
    Additional Comments: PJM has requested a 202(c) order to permit use of emissions-limited generation and
    emergency back-up generation and is coordinating with large loads in advance.
    </body></html>
    """
    pre = parse_pjm_posting_html(
        pre_order_notice_html, PJM_POSTING.format(msg_id="105521")
    )
    assert pre and pre["msg_id"] == "105521"
    assert "요청·사전 준비" in pjm_title(pre)
    assert "DOE 명령 발령" in pjm_stage_explanation(pre)
    assert "실제 동원" in pjm_stage_explanation(pre)
    assert "운영 적용" not in pjm_title(pre)
    assert not event_is_alertable(pre, stale_now), "stale 105521 must not re-alert on Sep 19"
    rendered_pre = render_event(pre, stale_now)
    assert "요청·사전 준비" in rendered_pre
    assert "실제 동원" in rendered_pre
    assert "2026년 9월 17일 02:11 KST" in rendered_pre

    doe45 = """
    On September 17, 2026, the Department of Energy (DOE) issued emergency DOE Order No. 202-26-45,
    pursuant to section 202(c) of the Federal Power Act, to PJM Interconnection, L.L.C. (PJM).
    The order directs PJM to dispatch specified units and to order their operation as needed to maintain reliability.
    The order also authorizes PJM to direct backup generation resources to operate as a last resort before declaring
    an Energy Emergency Alert (EEA) 3 or during an EEA 3. The order is effective September 17 through September 18, 2026.
    """
    d45 = parse_doe_detail_html(doe45, "https://www.energy.gov/ceser/example-202-26-45")
    assert d45 and d45["party"] == "PJM" and d45["order_no"] == "202-26-45"
    c45, _ = doe_content(d45)
    assert "백업발전" in c45 and "EEA3" in c45

    doe46 = """
    On September 18, 2026, the U.S. Department of Energy (DOE) issued emergency DOE Order No. 202-26-46,
    pursuant to section 202(c) of the Federal Power Act, to Northern Indiana Public Service Company (NIPSCO)
    and the Midcontinent Independent System Operator, Inc. (MISO). The order directs NIPSCO and MISO to take
    all measures necessary to ensure that Units 17 and 18 at the R.M. Schahfer Generating Station in Wheatfield,
    Indiana are available to operate and to employ economic dispatch to minimize costs for the American people.
    The order is in effect beginning on September 20, 2026, through December 18, 2026.
    """
    doe52 = """
    On November 20, 2026, the U.S. Department of Energy (DOE) issued
    emergency DOE Order No. 202-26-52 pursuant to section 202(c) of the
    Federal Power Act to PJM Interconnection L.L.C. (PJM).
    The order directs PJM, in coordination with Constellation Energy,
    to ensure Units 3 and 4 of the Eddystone Generating Station in Pennsylvania
    remain available to operate. The order also directs PJM to employ economic
    dispatch only during the hours necessary to meet the emergency and minimize
    costs. The order is in effect beginning on November 21, 2026, through February 18, 2027.
    """
    d52 = parse_doe_detail_html(
        doe52,
        "https://www.energy.gov/ceser/federal-power-act-section-202c-pjm-interconnection-llc-pjm-order-no-202-26-52"
    )
    assert d52 and d52["order_no"] == "202-26-52" and d52["party"] == "PJM"
    assert d52["issue_date"] == dt.date(2026, 11, 20)
    assert d52["effective_start_date"] == dt.date(2026, 11, 21)
    assert d52["effective_end_date"] == dt.date(2027, 2, 18)
    c52, x52 = doe_content(d52)
    assert "Eddystone" in c52 and "3·4호기" in c52 and "경제급전" in c52
    assert "EEA3" not in c52 and "최후수단으로 대형부하 백업발전" not in c52
    assert "전역" in x52 and "상시" in x52
    assert "Eddystone 발전소 3·4호기" in render_event(
        d52, dt.datetime(2026, 11, 21, 22, 8, tzinfo=KST))
    assert parse_doe_detail_html(
        doe52.replace("Eddystone", "another plant"),
        d52["url"],
    ) is None, "DOE 52 source mismatch must not be sent"

    d46 = parse_doe_detail_html(doe46, "https://www.energy.gov/ceser/example-202-26-46")
    assert d46 and d46["party"] == "NIPSCO·MISO" and d46["order_no"] == "202-26-46"
    c46, distinction46 = doe_content(d46)
    assert "Schahfer" in c46 and "경제급전" in c46
    assert "PJM" in distinction46 and "아니며" in distinction46
    rendered46 = render_event(d46, dt.datetime(2026, 9, 19, 20, 16, tzinfo=KST))
    assert "PJM에 202(c) 긴급명령 202-26-46" not in rendered46
    assert "NIPSCO·MISO에 202(c) 긴급명령 202-26-46" in rendered46
    assert "September" not in rendered46
    assert "2026년 9월 18일" in rendered46
    assert "2026년 9월 20일" in rendered46
    assert "2026년 12월 18일" in rendered46
    assert "R.M. Schahfer 발전소 17·18호기" in rendered46
    assert "경제급전" in rendered46
    assert "대형부하 백업발전 명령이 아니며" in rendered46

    # Dec 11 Centralia order: the named recipient is not its RC.
    doe54 = """
    On December 11, 2026, the U.S. Department of Energy (DOE) issued emergency
    DOE Order No. 202-26-54, pursuant to section 202(c) of the Federal Power Act,
    to TransAlta Centralia Generation, LLC (TransAlta). The order directs
    TransAlta to ensure Unit 2 of the Centralia Generating Facility in Centralia,
    Washington remains available to operate at the direction of either
    Gridforce Energy Management, LLC or Southwest Power Pool Western RC.
    This order is in effect beginning on December 12, 2026, through March 11, 2027.
    """
    url54 = "https://www.energy.gov/ceser/federal-power-act-section-202c-transalta-order-no-202-26-54"
    d54 = parse_doe_detail_html(doe54, url54)
    assert d54 and d54["party"] == "TransAlta" and d54["id"] == "doe:202-26-54"
    assert d54["issue_date"] == dt.date(2026, 12, 11)
    assert d54["effective_start_date"] == dt.date(2026, 12, 12)
    assert d54["effective_end_date"] == dt.date(2027, 3, 11)
    t54 = render_event(d54, dt.datetime(2026, 12, 12, 18, 36, tzinfo=KST))
    for item in ("TransAlta·SPP 서부", "DOE, TransAlta에", "729.9MW", "명판용량", "2호기", "Gridforce", "90일 연장", "202-26-44", "용량자원으로 산입하지 않으며", "실제 발전 개시"):
        assert item in t54, item
    assert "DOE, SPP에" not in t54
    assert parse_doe_detail_html(doe54.replace("Unit 2", "Unit 1"), url54) is None
    assert parse_doe_detail_html(doe54.replace("March 11, 2027", ""), url54) is None
    assert parse_doe_detail_html(doe54, url54.replace("26-54", "26-44")) is None
    doe53 = """
    On November 30, 2026, the U.S. Department of Energy (DOE) issued emergency
    DOE Order No. 202-26-53 to the Orlando Utilities Commission (OUC).
    The order directs OUC to ensure that Unit 1 at the Stanton Energy Center
    in Orlando, Florida remains available to operate. This order is in effect
    beginning on December 1, 2026, through February 28, 2027.
    """
    d53 = parse_doe_detail_html(doe53, url54.replace("26-54", "26-53"))
    assert d53 and d53["party"] == "OUC"
    assert "Stanton 발전소 1호기" in doe_content(d53)[0]
    assert not event_is_alertable(d53, dt.datetime(2026, 12, 13, 4, 9, tzinfo=KST))
    assert doe_list_urls(dt.datetime(2027, 1, 2, 12, tzinfo=KST)) == [
        "https://www.energy.gov/ceser/2027-doe-202c-orders",
        "https://www.energy.gov/ceser/2026-doe-202c-orders",
    ]

    # Preserve genuine hour-specific DOE orders and report missing date fields
    # without silently treating a known fresh event as no announcement.
    timed = ("On June 11, 2026, DOE issued emergency DOE Order No. 202-26-27 "
             "to Duke Energy Carolinas, LLC. This order is in effect beginning "
             "at 4:00 PM ET on June 11, 2026, and shall expire at 10:00 PM ET on June 12, 2026.")
    dtimed = parse_doe_detail_html(timed, url54.replace("26-54", "26-27"))
    assert dtimed and dtimed["effective_start_date"] == dt.date(2026, 6, 11)
    assert dtimed["effective_end_date"] == dt.date(2026, 6, 12)
    partial = timed.split("This order")[0]
    dp = parse_doe_detail_html(partial, url54.replace("26-54", "26-27"))
    assert dp and dp["effective_start_date"] is None
    assert "확인 불가" in render_event(dp, dt.datetime(2026, 6, 12, 12, tzinfo=KST))
    renewal = """Federal Power Act Section 202(c): PJM Order No. 202-26-25
    On May 21, 2026, DOE issued emergency DOE Order No. 202-26-25 to PJM Interconnection.
    This order is effective May 22, 2026, through August 19, 2026.
    On November 17, 2026, DOE issued emergency DOE Order No. 202-26-25B for Unit 4 at the Wagner Generating Station.
    The order authorizes PJM Interconnection, in coordination with Talen Energy, to run Unit 4.
    The order is effective from November 18, 2026, through December 31, 2026."""
    r25 = parse_doe_detail_html(renewal, url54.replace("26-54", "26-25"))
    assert r25 and r25["id"] == "doe:202-26-25B" and r25["issue_date"] == dt.date(2026, 11, 17)
    assert r25["effective_end_date"] == dt.date(2026, 12, 31) and "Wagner 발전소 4호기" in doe_content(r25)[0]
    assert parse_doe_detail_html(renewal, url54.replace("26-54", "26-24")) is None
    # Official date formats from DOE orders 36, 35, 32A, 34, 22 and 16.
    for wording, issued, expected_start, expected_end in (
        ("The order was effective upon issuance on July 20, 2026, and shall expire at 11:59 PM ET on July 21, 2026.", dt.date(2026,7,20), dt.date(2026,7,20), dt.date(2026,7,21)),
        ("This order is in effect beginning on July 14, 2026, at 11:59 PM EDT and shall expire at 11:59 PM EDT on July 21, 2026.", dt.date(2026,7,14), dt.date(2026,7,14), dt.date(2026,7,21)),
        ("This order is effective upon its issuance and shall expire at 11:59 PM ET on July 6, 2026.", dt.date(2026,7,2), dt.date(2026,7,2), dt.date(2026,7,6)),
        ("This order is effective July 2, 2026, upon issuance, and shall expire at 10:00 PM EDT on July 6, 2026.", dt.date(2026,7,2), dt.date(2026,7,2), dt.date(2026,7,6)),
        ("This order is in effect beginning on May 19, 2026 and continues until August 16, 2026.", dt.date(2026,5,18), dt.date(2026,5,19), dt.date(2026,8,16)),
        ("This order is in effect beginning on February 17, 2026 and continues until May 18, 2026.", dt.date(2026,2,17), dt.date(2026,2,17), dt.date(2026,5,18)),
    ):
        assert parse_doe_effective_period(wording, issued) == (expected_start, expected_end), wording
    assert parse_doe_effective_period("This order is effective upon issuance and shall expire on July 6, 2026.") == (None, None)
    # HTTP success with unrecognized HTML must never be a clean no-new-event.
    from unittest.mock import patch
    from types import SimpleNamespace
    test_now = dt.datetime(2026, 12, 12, 18, 36, tzinfo=KST)
    with patch(__name__ + ".fetch", return_value=SimpleNamespace(text="<html>unexpected page</html>")):
        assert collect_doe(test_now)[1]
        assert collect_pjm(test_now)[1]
    with patch(__name__ + ".fetch", return_value=SimpleNamespace(text="<html>No records found.</html>")):
        assert collect_pjm(test_now) == ([], [])
    with patch(__name__ + ".fetch", side_effect=[
        SimpleNamespace(text='<a href="' + url54 + '">DOE order</a>'),
        SimpleNamespace(text="<html>wrong detail</html>"),
    ]):
        empty, failures = collect_doe(test_now)
        assert not empty and failures and "parse failure" in failures[0]

    # October 13 incident: one legally issued order, two distinct Special
    # Notices, and a forward-looking EEA1 warning.  Do not conflate stages.
    doe50 = """
    On October 12, 2026, the Department of Energy (DOE) issued emergency DOE Order No. 202-26-50
    to PJM Interconnection, L.L.C. (PJM). The order directs PJM to dispatch specified units
    and permits backup generation as a last resort before or during EEA 3.
    The order is effective October 13, 2026, through October 16, 2026.
    """
    d50 = parse_doe_detail_html(
        doe50,
        "https://www.energy.gov/ceser/federal-power-act-section-202c-pjm-interconnection-llc-pjm-order-no-202-26-50",
    )
    assert d50 and d50["order_no"] == "202-26-50" and d50["party"] == "PJM"
    assert d50["issue_date"] == dt.date(2026, 10, 12)
    assert d50["effective_start_date"] == dt.date(2026, 10, 13)
    assert d50["effective_end_date"] == dt.date(2026, 10, 16)
    assert "확인 불가" not in render_event(d50, dt.datetime(2026, 10, 13, 13, 0, tzinfo=KST))
    assert parse_doe_detail_html(
        doe50,
        "https://www.energy.gov/ceser/federal-power-act-section-202c-other-order-no-202-26-49",
    ) is None

    pjm_common = """
    Message Type: Special Notice
    Priority: Informational
    Effective Start Time: 10.12.2026 14:49
    Regions PJM-RTO
    """
    p555 = parse_pjm_posting_html(
        "<html><body>Msg ID: 105555 " + pjm_common +
        """A Special Notice : Request for 202(c) Emergency Use of Back-up Generators
        and Running Emissions Limited Generation Additional Comments: In accordance
        with PJM Manual 13: Emergency Operations, PJM has obtained a 202(c) order
        to permit the use of Emissions Limited Generation and Emergency Back-up Generation
        and coordinate with Large Loads in advance. Order issued through 10/16 @ 23:59.
        </body></html>""",
        PJM_POSTING.format(msg_id="105555"),
    )
    assert p555 and pjm_notice_stage(p555) == "order_obtained"
    assert "명령 확보" in pjm_title(p555) and "요청·사전" not in pjm_title(p555)
    assert "이미 확보" in pjm_stage_explanation(p555)
    assert "실제 가동 지시가 아닙니다" in pjm_stage_explanation(p555)

    p556 = parse_pjm_posting_html(
        """<html><body>Msg ID: 105556
        Message Type: Special Notice Priority: Informational
        Effective Start Time: 10.12.2026 14:56 Regions PJM-RTO
        A Special Notice : DOE 202(c) Order No. 202-26-50 Applicability
        Additional Comments: PJM has received DOE 202(c) No. 202-26-50.
        PJM has identified a reliability need to utilize the Specified Resources
        identified in Exhibit A for the 10/13 operating day.
        The order does not constitute a directive to operate at maximum output or full load.
        </body></html>""",
        PJM_POSTING.format(msg_id="105556"),
    )
    assert p556 and pjm_notice_stage(p556) == "resources_needed"
    assert "지정자원 운영 필요" in pjm_title(p556)
    assert "최대출력 상시운전 지시" in pjm_stage_explanation(p556)

    p557 = parse_pjm_posting_html(
        """<html><body>Msg ID: 105557
        Message Type: Maximum Generation Emergency/Load Management Alert-Capacity Emergency-NERC EEA 1
        Priority: Alert Effective Start Time: 10.12.2026 15:49 Regions PJM-RTO
        A Maximum Generation Emergency/Load Management Alert-Capacity Emergency-NERC EEA 1
        has been issued from 00:00 on 10.13.2026 through 23:59 on 10.13.2026.
        Per M-13, Generation Dispatchers should provide PJM with an estimate of the amount
        of time they need to return to service any generator on a Planned Outage.
        This 'Early Return Time' should be updated via eDART, and will not affect
        the Planned Outage estimated end date.
        </body></html>""",
        PJM_POSTING.format(msg_id="105557"),
    )
    assert p557 and "eDART" in pjm_stage_explanation(p557)
    t557 = render_event(p557, dt.datetime(2026, 10, 13, 13, 9, tzinfo=KST))
    assert "2026년 10월 13일 04:49 KST" in t557
    assert "2026년 10월 13일 13:00 KST" in t557
    assert "2026년 10월 14일 12:59 KST" in t557
    assert "경보 대상 운영시간" in t557 and "게시·발효" not in t557
    assert "최대발전·부하관리 비상경보 / 전력비상경보 1단계(NERC EEA1)" in t557
    assert "eDART(발전·송전설비 정지 일정 관리시스템)" in t557 and "<a href=" in t557

    # October PJM demand-response notice: verify Korean stage and real obligations.
    example = parse_pjm_posting_html(
        "<html><body>Msg ID: 105562 Message Type: Pre-Emergency Load Mgmt Reduction Action "
        "Priority: Action Effective Start Time: 10.13.2026 16:00 "
        "Effective End Time: 10.13.2026 21:00 Regions AECO, AEP, BGE "
        "A Pre-Emergency Load Mgmt Reduction Action has been issued. "
        "Reductions are mandatory based on product requirements. "
        "Lead Time(s) dispatched: Quick_30 . "
        "Product(s) dispatched: Capacity Performance DR </body></html>",
        PJM_POSTING.format(msg_id="105562"),
    )
    assert example and pjm_title(example) == "PJM, 비상 전 수요감축 실행 지시"
    sample = render_event(example, dt.datetime(2026, 10, 14, 6, 0, tzinfo=KST))
    assert "비상 전 수요감축 실행 지시(이행 의무)" in sample
    assert "• 감축 사전 대응시간: 30분" in sample
    assert "2026년 10월 14일 05:00 KST" in sample
    assert "2026년 10월 14일 10:00 KST" in sample
    assert "일반 고객 순환정전" in sample
    assert "Pre-Emergency Load Mgmt Reduction Action" not in sample
    assert "PJM 전력 운영구역:" in sample
    assert "공식 운영구역 식별코드" in sample

    drill = parse_pjm_posting_html(
        "<html><body>Msg ID: 105591 Message Type: DRILL - Pre-Emergency Load Mgmt Reduction Action "
        "Priority: Action Effective Start Time: 11.03.2026 09:15 "
        "Effective End Time: 11.03.2026 14:30 Regions AECO, AEP "
        "A Pre-Emergency Load Mgmt Reduction Action has been issued. "
        "This is the 2026 Winter Emergency Procedures Drill.</body></html>",
        PJM_POSTING.format(msg_id="105591"),
    )
    assert drill is None, "PJM practice drill must not trigger a live emergency alert"
    assert "명령서 별첨 A" in pjm_stage_explanation({
        "message_type": "Special Notice",
        "body": "DOE 202(c) Order No. 202-26-50 Applicability. "
                "PJM has identified a reliability need to utilize the Specified Resources "
                "identified in Exhibit A for the operating day.",
    })

    # Regression gate: source anchors must reach Telegram with HTML parsing.
    wf_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "data-center-growth-telegram-watch.yml"
    if wf_path.exists():
        wf = wf_path.read_text(encoding="utf-8")
        route = wf.split('elif p.name == "us_grid_emergency_alert.txt":', 1)
        assert len(route) == 2, "PJM/DOE Telegram source-link route disappeared"
        branch = route[1].split('elif p.name ==', 1)[0]
        assert 'payload["parse_mode"] = "HTML"' in branch, "PJM/DOE HTML links would show literally"

    unknown = {
        "kind": "doe",
        "id": "doe:202-26-99",
        "order_no": "202-26-99",
        "party": "대상 기관 확인 필요",
        "issue_date": dt.date(2026, 10, 4),
    }
    assert not event_is_alertable(
        unknown, dt.datetime(2026, 10, 4, 10, 0, tzinfo=KST)
    ), "unknown DOE counterparty must fail closed"
    print("us_grid_emergency_official_self_test=passed")


if __name__ == "__main__":
    self_test()
