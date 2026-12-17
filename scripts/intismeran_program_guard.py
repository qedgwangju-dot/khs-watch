"""Intismeran-only event/receipt checks; no shared watcher settings."""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import re
from urllib.parse import urlsplit

TRIAL_IDS = {
    "001": "NCT05933577", "002": "NCT06077760", "004": "NCT06307431",
    "005": "NCT06305767", "009": "NCT06623422", "011": "NCT06833073",
    "012": "NCT06961006", "013": "NCT07221474", "014": "NCT07513376",
}
RECOVERY_DAY = dt.date(2026, 12, 17)
OFFICIAL_005_URL = "https://www.merck.com/news/merck-and-moderna-announce-phase-2-interpath-005-trial-evaluating-intismeran-autogene-plus-keytruda-pembrolizumab-in-patients-with-radically-resected-high-risk-muscle-invasive-urothelial-cance/"
OFFICIAL_005_API = "https://www.merck.com/wp-json/wp/v2/news_item/3705912"
RECOVERY_URLS = (
    OFFICIAL_005_API,
    OFFICIAL_005_URL,
    "https://www.reuters.com/legal/litigation/moderna-merck-say-mid-stage-bladder-cancer-vaccine-trial-results-encouraging-2026-12-17/",
    "https://www.marketwatch.com/story/modernas-stock-soars-25-as-cancer-vaccine-developde-with-merck-shows-encouraging-results-in-bladder-cancer-092db6b4",
    "https://www.investors.com/news/technology/moderna-merck-cancer-vaccine-keytruda-bladder-cancer-treatment/",
)
REPORT_HEADER = "[바이오 감시] 인티스메란 방광암 중간 유효성 평가"
EVENT_005 = "intismeran|NCT06305767|phase2|interim-dfs-threshold|2026-12-17"


def host_group(url):
    host = (urlsplit(url).hostname or "").lower()
    for domain in ("merck.com", "msd.com", "modernatx.com", "reuters.com", "marketwatch.com", "investors.com"):
        if host == domain or host.endswith("." + domain):
            return domain
    return ""


def normalize_text(text):
    return " ".join(html.unescape(text).replace("–", "-").replace("—", "-").split()).lower()


def bladder_005_candidate(text):
    low = normalize_text(text)
    explicit = bool(re.search(r"\b(?:interpath[- ]?005|v940[- ]?005|nct06305767)\b", low))
    if explicit:
        return True
    if re.search(r"\b(?:interpath[- ]?011|v940[- ]?011|nct06833073)\b", low) or "non-muscle-invasive" in low:
        return False
    return (any(x in low for x in ("bladder cancer", "urothelial cancer", "방광암", "요로상피암"))
            and (any(x in low for x in ("intismeran", "v940", "mrna-4157", "인티스메란"))
                 or ("merck" in low and "moderna" in low and ("vaccine" in low or "shot" in low))))


def verified_interim_005(body):
    # Evaluate the article lead, not historical background/related stories.
    low = normalize_text(body)[:4500]
    # Background descriptions of 005 in a report about a different study must
    # not establish that 005 itself met a clinical threshold.
    lead = low[:1800]
    if not bladder_005_candidate(lead) or not ("interim" in low and re.search(r"\bphase\s*(?:1/2|2|ii)\b|mid[- ]stage", lead)):
        return False
    if not re.search(r"disease[- ]free survival|\bdfs\b", low):
        return False
    if re.search(r"(?:did not|failed to|has not|had not)\s+(?:meet|met|reach)\b", lead):
        return False
    if re.search(r"(?:expected to|plans? to|will)\s+meet\s+(?:the\s+)?(?:threshold|criteria)", low):
        return False
    return bool(re.search(r"\b(?:met|reached|satisfied|cleared)\b[^.;]{0,150}\b(?:threshold|criteria)\b", lead))


def article_publication_day(page, url):
    # An explicit original publication field or dated article URL is required;
    # never substitute fetch time, dateModified, or an undated headline.
    patterns = (
        r'"datePublished"\s*:\s*"(20\d{2}-\d{2}-\d{2})',
        r'<meta\b[^>]*(?:property|name)=["\'](?:article:published_time|datePublished|pubdate)["\'][^>]*content=["\'](20\d{2}-\d{2}-\d{2})',
        r'<meta\b[^>]*content=["\'](20\d{2}-\d{2}-\d{2})[^"\']*["\'][^>]*(?:property|name)=["\'](?:article:published_time|datePublished|pubdate)["\']',
    )
    days = {m for pattern in patterns for m in re.findall(pattern, page, re.I)}
    dated = re.search(r'(20\d{2}-\d{2}-\d{2})(?:/|$)', urlsplit(url).path)
    if dated:
        days.add(dated[1])
    if len(days) != 1:
        return None
    try:
        return dt.date.fromisoformat(next(iter(days)))
    except ValueError:
        return None


def corroborated_005(rows, now):
    if not 0 <= (now - RECOVERY_DAY).days <= 10:
        return []
    matched = {}
    for row in rows:
        domain = host_group(row["url"])
        if domain and row.get("day") == RECOVERY_DAY and verified_interim_005(row.get("body", "")):
            matched.setdefault(domain, row)
    if any(d in matched for d in ("merck.com", "msd.com", "modernatx.com")):
        return list(matched.values())
    distinct = {normalize_text(row["body"]) for row in matched.values()}
    return list(matched.values()) if len(distinct) >= 2 else []


def issuer_api_row(payload, requested_url):
    """Accept only the publisher's exact released article, never search snippets."""
    if requested_url != OFFICIAL_005_API or payload.get("status") != "publish":
        raise ValueError("unexpected issuer article response")
    if payload.get("link") != OFFICIAL_005_URL or payload.get("id") != 3705912:
        raise ValueError("issuer article identity mismatch")
    stamp = dt.datetime.fromisoformat(payload["date_gmt"]).replace(tzinfo=dt.timezone.utc)
    rendered = payload["content"]["rendered"]
    if not isinstance(rendered, str) or len(rendered) < 120:
        raise ValueError("issuer article body missing")
    from qlex_telegram_send import strip_html
    return {"url": payload["link"], "day": stamp.date(), "body": strip_html(rendered),
            "published_at_utc": stamp.isoformat(), "retrieved_via": requested_url}


def validate_registry_005(payload):
    p = payload["protocolSection"]
    ident = p["identificationModule"]
    sponsor = p["sponsorCollaboratorsModule"]["leadSponsor"]["name"]
    title = ident.get("officialTitle", "") + " " + ident.get("briefTitle", "")
    if ident.get("nctId") != TRIAL_IDS["005"] or "merck" not in sponsor.lower() or not bladder_005_candidate(title):
        raise ValueError("trial 005 identity/sponsor mismatch")
    design, status = p["designModule"], p["statusModule"]
    if "PHASE2" not in design.get("phases", []):
        raise ValueError("trial 005 phase mismatch")
    enrollment = design.get("enrollmentInfo") or {}
    drugs = (p.get("armsInterventionsModule") or {}).get("interventions") or []
    pembrolizumab = [drug for drug in drugs if "pembrolizumab" in str(drug.get("name", "")).lower()]
    iv = bool(pembrolizumab) and all("intravenous" in normalize_text(str(drug.get("description", "")))
                                    and "subcutaneous" not in normalize_text(str(drug.get("description", "")))
                                    for drug in pembrolizumab)
    return {"count": enrollment.get("count"), "type": enrollment.get("type"),
            "primary": (status.get("primaryCompletionDateStruct") or {}).get("date"),
            "primary_type": (status.get("primaryCompletionDateStruct") or {}).get("type"),
            "completion": (status.get("completionDateStruct") or {}).get("date"),
            "completion_type": (status.get("completionDateStruct") or {}).get("type"),
            "updated": (status.get("lastUpdatePostDateStruct") or {}).get("date"),
            "iv": iv}


def report_005(rows, registry):
    official = any(host_group(x["url"]) in ("merck.com", "msd.com", "modernatx.com") for x in rows)
    combined = normalize_text(" ".join(x["body"] for x in rows))
    lines = [REPORT_HEADER, "", "■ 발표일: 2026-12-17 미국 현지.", "",
             "■ 임상: V940-005(NCT06305767), 근육침윤성 요로상피암 수술 후 보조치료 2상.", "",
             "■ 결과: 인티스메란과 키트루다 병용요법의 사전 설정 무질병생존기간 중간 유효성 기준 충족.", "",
             "■ 단계: 개발 확대 판단을 위한 중간 평가이며, 최종 유효성 검정·3상 개시·허가 확정과는 구별합니다.", ""]
    issuer_body = " ".join(x["body"] for x in rows if host_group(x["url"]) in ("merck.com", "msd.com", "modernatx.com"))
    cohort = re.search(r"in the adjuvant cohort,\s*(\d+)\s*patients were randomized\s*1:1", issuer_body, re.I)
    if cohort:
        lines += [f"■ 실제 비교 규모: 회사 발표의 수술 후 보조치료 2상 코호트 {int(cohort[1])}명, 병용군과 대조군 1:1 배정.", ""]
    if "without formal statistical testing" in combined:
        lines += ["■ 해석: 이번 중간분석에는 정식 통계검정이 없었고, 무질병생존기간의 정식 검정은 최종분석에서 시행할 예정입니다.", ""]
    if type(registry.get("count")) is int:
        label = "목표" if registry.get("type") == "ESTIMATED" else "실제" if registry.get("type") == "ACTUAL" else "구분 미확인"
        lines += [f"■ 등록부 규모: 전체 1/2상 {registry['count']}명({label}); 수술 전후 치료 코호트를 포함하는 등록부 수치로 이번 2상 비교 규모와 다릅니다.", ""]
    if re.search(r"no new safety (?:signals|concerns|issues)", combined):
        lines += ["■ 안전성: 새로운 안전성 신호는 보고되지 않았습니다.", ""]
    lines += ["■ 아직 미확정: 중간 기준 충족만으로 통계적 유의성·위험감소율·최종 임상 성공을 단정할 수 없습니다.", ""]
    if registry.get("primary"):
        label = "실제" if registry.get("primary_type") == "ACTUAL" else "예정" if registry.get("primary_type") == "ESTIMATED" else "구분 미확인"
        lines += [f"■ 등록부 주요 평가 완료일({label}): " + registry["primary"], ""]
    if registry.get("completion"):
        label = "실제" if registry.get("completion_type") == "ACTUAL" else "예정" if registry.get("completion_type") == "ESTIMATED" else "구분 미확인"
        lines += [f"■ 등록부 전체 완료일({label}): " + registry["completion"], ""]
    lines += ["■ 알테오젠: " + ("등록상 정맥주사 키트루다 시험으로 ALT-B4 피하주사 직접 임상 성과는 아닙니다." if registry.get("iv") else "피하주사 적용 여부는 미확인입니다.") + " 병용 적응증 확대와 피하주사 사용 확대는 별도로 확인해야 합니다.", "",
              "검증: " + ("회사 공식 발표 본문과 임상등록 대조." if official else "독립 보도 두 곳 이상 원문 및 공식 임상등록 대조; 회사 발표 원문 직접 확인 전."), "",
              "공식 임상등록", "https://clinicaltrials.gov/study/NCT06305767"]
    if registry.get("updated"):
        lines += ["등록부 마지막 갱신일: " + registry["updated"]]
    for row in rows:
        lines += ["", "확인 출처", row["url"]]
    return "\n".join(lines).strip()


def report_digest(text):
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def verified_message_id(receipt, expected_chat_id):
    if receipt.get("ok") is not True:
        raise RuntimeError("intismeran delivery unconfirmed: Telegram response")
    result = receipt.get("result") or {}
    chat_id = (result.get("chat") or {}).get("id")
    mid = result.get("message_id")
    if type(chat_id) is not int or str(chat_id) != str(expected_chat_id) or type(mid) is not int or mid <= 0:
        raise RuntimeError("intismeran delivery unconfirmed: destination or message_id")
    return mid


def self_test():
    good = "Merck and Moderna announced the Phase 2 INTerpath-005 bladder cancer trial. At the interim analysis intismeran plus Keytruda met the pre-specified efficacy threshold for disease-free survival. No new safety signals."
    assert verified_interim_005(good)
    assert not verified_interim_005(good.replace("met the", "did not meet the"))
    assert not verified_interim_005(good.replace("met the", "will meet the"))
    assert not verified_interim_005("INTerpath-011 BCG phase 2 bladder cancer interim met the disease-free survival threshold")
    assert not verified_interim_005("INTerpath-001 phase 3 melanoma interim met the disease-free survival threshold")
    a = {"url": RECOVERY_URLS[2], "day": RECOVERY_DAY, "body": good}
    b = {"url": RECOVERY_URLS[3], "day": RECOVERY_DAY, "body": "The companies reported a Phase 2 interim analysis of intismeran for bladder cancer. The combination met the efficacy threshold for disease-free survival."}
    assert not corroborated_005([a], RECOVERY_DAY)
    assert not corroborated_005([a, a], RECOVERY_DAY)
    assert not corroborated_005([a, dict(a, url=RECOVERY_URLS[3])], RECOVERY_DAY)
    assert len(corroborated_005([a, b], RECOVERY_DAY)) == 2
    assert not corroborated_005([a, b], dt.date(2027, 1, 1))
    assert article_publication_day('<meta property="article:published_time" content="2026-12-17T12:00:00Z">', b["url"]) == RECOVERY_DAY
    assert article_publication_day('{"dateModified":"2026-12-17"}', b["url"]) is None
    assert article_publication_day('{"datePublished":"2025-12-17"}', a["url"]) is None
    msg = report_005([a, b], {"count": 230, "type": "ESTIMATED", "primary": "2027-04-23", "iv": True})
    assert "230명(목표)" in msg and "2027-04-23" in msg and "정맥주사" in msg
    assert "3상 개시·허가 확정과는 구별" in msg and a["url"] in msg and b["url"] in msg
    assert verified_message_id({"ok": True, "result": {"chat": {"id": 123}, "message_id": 7}}, 123) == 7
    for receipt in ({"ok": False}, {"ok": True, "result": {"chat": {"id": 124}, "message_id": 7}}, {"ok": True, "result": {"chat": {"id": 123}, "message_id": 0}}):
        try:
            verified_message_id(receipt, 123)
        except RuntimeError:
            pass
        else:
            raise AssertionError("invalid receipt accepted")
    print("intismeran_program_guard: 005 stage, dates, independent corroboration, report and receipts passed")


if __name__ == "__main__":
    self_test()

