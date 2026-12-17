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
    for line in issuer_mechanism_lines(issuer_body):
        lines += [line, ""]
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



# Dated, human-audited follow-up to the already delivered December 17 event.
# It is context, not a second clinical milestone or a live price quote.
CONTEXT_005_KEY = EVENT_005 + "|context-20261218-v1"
MELANOMA_DETAIL_URL = "https://www.merck.com/news/merck-and-moderna-will-present-results-from-landmark-phase-3-interpath-001-trial-for-intismeran-autogene-plus-keytruda-pembrolizumab-at-esmo-2026-presidential-symposium/"
MECHANISM_URL = "https://www.merck.com/news/merck-showcases-first-time-pivotal-phase-3-results-from-oncology-pipeline-and-continued-innovative-potential-of-existing-portfolio-at-esmo-2026/"
MARKET_005_URL = "https://www.wsj.com/health/pharma/merck-moderna-see-positive-results-for-cancer-vaccine-in-bladder-cancer-study-49a05e0f"
INDEPENDENT_005_URL = RECOVERY_URLS[2]
PROTOCOL_005_URL = "https://clinical-trials-search.canada.ca/en/clinical-trial/280654-carcinoma"


def issuer_mechanism_lines(body):
    """Extract the product fact from issuer text, not from an unrelated trial.
    Keep this separate from efficacy, patient counts and regulatory stage.
    """
    low = normalize_text(body)
    match = re.search(r"\bup to\s+(\d{1,2})\s+(?:tumor[- ]specific\s+)?(?:tumor\s+)?neoantigens?\b", low)
    if not match or not any(x in low for x in ("intismeran", "v940", "mrna-4157")):
        return []
    if not any(x in low for x in ("mrna", "messenger rna")):
        return []
    return [f"■ 작용 원리: 환자 종양의 변이 정보를 기반으로 최대 {int(match[1])}개 신생항원을 암호화해 암세포 특이적 면역반응을 유도하는 개인맞춤형 메신저 리보핵산 치료제입니다. 키트루다는 면역 억제 신호를 차단합니다."]


def context_005_eligible(state, today):
    record = (state.get("verified_clinical_events") or {}).get(EVENT_005)
    return (state.get("initialized") is True
            and state.get("recipient_verified") is True
            and bool(state.get("last_successful_delivery_kst"))
            and isinstance(record, dict)
            and record.get("trial") == TRIAL_IDS["005"]
            and record.get("publication") == RECOVERY_DAY.isoformat()
            and record.get("event") == "interim_dfs_threshold"
            and CONTEXT_005_KEY not in (state.get("supplemental_reports") or {})
            and 0 <= (today - RECOVERY_DAY).days <= 10)


def report_005_context(issuer_row):
    """Only augment the exact verified original, never a new trial result.
    Background and historical market reactions were checked separately during
    the December 18 audit. They are not attributed to the current trial.
    """
    if (issuer_row.get("url") != OFFICIAL_005_URL
            or issuer_row.get("day") != RECOVERY_DAY
            or not verified_interim_005(issuer_row.get("body", ""))):
        raise ValueError("supplement original event not verified")
    return "\n\n".join([
        "**12월 17일 방광암 임상 발표 보충 — 기존 결과 재발송 아님**",
        "■ 작용 원리: 인티스메란은 환자 종양의 변이 정보를 바탕으로 최대 34개 신생항원을 암호화하는 개인맞춤형 메신저 리보핵산 치료제이며, 키트루다와 병용해 암세포 특이적 면역반응을 유도하는 전략입니다.",
        "■ 암종 확장 의미: 흑색종 외 암종에서 무질병생존기간 중간 유효성 기준을 충족해 개발 확대 근거를 확보했습니다. 회사는 개발 프로그램 확대 및 최종분석 진행을 제시했으며, 신규 3상 시작은 미확정입니다.",
        "■ 종양 돌연변이 부담: 방광암은 흑색종보다 돌연변이 부담이 상대적으로 낮지만 여전히 비교적 돌연변이가 많은 암종입니다. 신장암 등 저돌연변이 암종으로의 확장 가능성은 별도의 임상 검증이 필요합니다.",
        "■ 과거 비교 — 흑색종 3상: 2026-08-19 평가변수 달성 발표 후 2026-10-22 상세 발표에서 재발·사망 위험 42% 감소(위험비 0.58), 원격전이·사망 위험 38% 감소(위험비 0.62)를 확인했습니다. 이 수치는 방광암 2상 결과가 아닙니다.",
        "■ 시험군·대조군: 방광암 수술 후 보조치료 2상은 인티스메란+키트루다와 위약+키트루다를 비교합니다. 기존 전체 등록 목표 230명과 실제 비교군 전체 210명을 구별합니다.",
        "■ 시장 반응: 2026-12-17 미국 장전 특정 시점 모더나 약 30~31% 상승 보도. 당시 관측값으로 현재 주가·종가·임상 위험 감소율이 아닙니다.",
        "■ 알테오젠: 제공된 회사 설명도 최대 34개 신생항원 및 새로운 암종 확장 가능성을 강조합니다(제공 메모 기준·해당 게시물 독립 확인 전). 키트루다 피하주사 적용 및 계약상 매출 증가는 별도 검증이 필요합니다.",
        "■ 남은 관문: 방광암 최종 무질병생존기간 검정·위험비·후속 임상 설계와 신장암 등 추가 암종의 결과를 구분합니다.",
        "**원문 및 비교 근거**\n" + OFFICIAL_005_URL + "\n" + MECHANISM_URL + "\n" + MELANOMA_DETAIL_URL + "\n" + PROTOCOL_005_URL + "\n" + INDEPENDENT_005_URL + "\n" + MARKET_005_URL,
        "검증 범위: 방광암 회사 발표는 공식 원문 재조회, 기전·흑색종 수치는 별도 회사 공식 발표, 암종·시장 해석은 독립 보도 기준이며 로이터 전체 기사 및 알테오젠 게시물 직접 확인은 제한됐습니다.",
    ])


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

