#!/usr/bin/env python3
from __future__ import annotations

import html
import json
import re
import urllib.parse
from pathlib import Path

import requests

ALERT = Path("out/pjm_data_center_policy_alert.txt")
PENDING = Path("out/pjm_data_center_policy_pending_state.json")
LAST_STATE = Path("data/pjm_data_center_policy_state.json")
PJM_AUCTION_OFFICIAL = "https://insidelines.pjm.com/pjm-capacity-auction-procures-138318-mw-of-generation-resources-as-work-continues-to-address-growing-electricity-demand/"
# Same auction metric: 2027/28 BRA cleared UCAP (not FRR-inclusive total).
PJM_PREVIOUS_BRA_CLEARED_MW = 134585.0
PJM_KNOWN_BRA_2829_CLEARED_MW = 138318.0
HEADERS = {"User-Agent": "khs-watch/1.0 (+https://github.com/qedgwangju-dot/khs-watch)"}

# Frequently recurring PJM headlines are translated deterministically first.
# This avoids translation drift in the most important policy alerts.
KNOWN_TRANSLATIONS = {
    "FERC asks grid operator PJM to revise plan to shield homes from data center costs":
        "FERC, 데이터센터 전력비의 가정 전가 방지를 위해 PJM 백스톱 조달안 수정 요구",
    "H.R. 9340 Ratepayer Protection Act": "H.R.9340 데이터센터 전력비 비용배분 법안",
    "S. 5028 Ratepayer Protection Act": "S.5028 데이터센터 전력비 비용배분 법안",
    "S. 5199 GRID Savings Act": "S.5199 GRID Savings Act 대형부하 접속비용 법안",
    "FERC fails to shield PJM consumers from data center transmission costs: ratepayer advocates":
        "소비자단체 “FERC, PJM 데이터센터 송전비용으로부터 소비자 보호에 실패”",
    "PJM files backstop auction plan at FERC to meet capacity shortfall":
        "PJM, 용량 부족 해소를 위한 백스톱 경매 계획을 FERC에 제출",
    "FirstEnergy opposes key part of PJM data center backstop procurement plan":
        "FirstEnergy, PJM 데이터센터 백스톱 조달안의 핵심 조항에 반대",
    "Large loads face reliability requirements under MISO proposal":
        "MISO 제안에 따라 대형부하에 신뢰도 요건 적용",
    "PJM stakeholders advance data center backstop procurement plan":
        "PJM 이해관계자, 데이터센터 백스톱 조달안 진전",
    "PJM Plans to Release Reliability Backstop Design in April":
        "PJM, 4월 신뢰도 백스톱 설계안 공개 계획",
    "PJM Stakeholders Endorse 1 Backstop Procurement Proposal, Reject ‘Connect and Manage’":
        "PJM 이해관계자, 백스톱 조달안 1건 승인·선접속 후관리안 부결",
    "State Advocates in PJM Ask FERC to Squelch Reliability Backstop Plan":
        "PJM 지역 주정부 소비자 옹호단체, FERC에 신뢰도 백스톱 계획 중단 요청",
    "PJM Board Directs Action on Resource Adequacy, Affordability and Large Loads":
        "PJM 이사회, 자원 적정성·전력비 부담·대형부하 대응 조치 지시",
    "PJM Proposes Framework To Connect Data Centers Without Compromising Reliability, Affordability":
        "PJM, 신뢰도와 전력비 부담을 훼손하지 않는 데이터센터 접속 체계 제안",
    "PJM to Create Large Load Registry, Proposes to Hold Backstop Auction in Oct.":
        "PJM, 대형부하 등록부 구축·10월 백스톱 경매 개최 제안",
    "PJM Reliability Backstop Proposal Outlines Steps To Secure New Supply and Maintain Reliability":
        "PJM, 신규 전원 확보·신뢰도 유지를 위한 백스톱 조달 절차 제시",
}

SOURCE_SUFFIX_RE = re.compile(
    r"\s+-\s+(?:utilitydive\.com|rtoinsider\.com|reuters\.com|energy-storage\.news|publicpower\.org|PJM Inside Lines)\s*$",
    re.I,
)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def clean_source(source: str) -> str:
    low = source.lower().strip()
    if "utilitydive" in low or "utility dive" in low:
        return "Utility Dive"
    if "rtoinsider" in low or "rto insider" in low:
        return "RTO Insider"
    if "reuters" in low:
        return "Reuters"
    if "energy-storage" in low:
        return "Energy-Storage.News"
    if "publicpower" in low or "public power" in low:
        return "Public Power"
    if "pjm" in low:
        return "PJM"
    if "federal register" in low:
        return "Federal Register"
    return source


def strip_source_suffix(title: str) -> str:
    return SOURCE_SUFFIX_RE.sub("", html.unescape(normalize(title))).strip()


def has_korean(text: str) -> bool:
    return bool(re.search(r"[가-힣]", text or ""))


def translate_google(text: str) -> str | None:
    try:
        params = {
            "client": "gtx",
            "sl": "auto",
            "tl": "ko",
            "dt": "t",
            "q": text,
        }
        url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode(params)
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
        data = r.json()
        translated = "".join(
            seg[0] for seg in (data[0] or [])
            if isinstance(seg, list) and seg and isinstance(seg[0], str)
        )
        translated = normalize(translated)
        return translated if has_korean(translated) else None
    except Exception:
        return None


def translate_mymemory(text: str) -> str | None:
    try:
        r = requests.get(
            "https://api.mymemory.translated.net/get",
            params={"q": text, "langpair": "en|ko"},
            headers=HEADERS,
            timeout=15,
        )
        r.raise_for_status()
        translated = normalize((r.json().get("responseData") or {}).get("translatedText") or "")
        return translated if has_korean(translated) else None
    except Exception:
        return None


def classify(text: str) -> str:
    low = text.lower()
    if any(x in low for x in ("er26-3515", "er27-520", "er27-531", "fast energization", "ride-through", "ride through", "er27-522")):
        return "대형부하 접속·등록·운영 요건"
    if any(x in low for x in ("er27-330", "er27-454", "resource adequacy")):
        return "전력수급 적정성·조달"
    if any(k in low for k in ("h.r. 9340", "hr 9340", "s. 5028", "s 5028", "s. 5199", "s 5199", "ratepayer protection act", "grid savings act")):
        return "연방법안·비용배분"
    if any(k in low for k in ("consumer", "ratepayer", "transmission", "affordability", "cost allocation", "costs")):
        return "비용부담·송전망"
    if any(k in low for k in ("large load", "registry", "iras", "connect and manage", "connect data center", "connect data centre")):
        return "대형부하 접속·등록"
    if any(k in low for k in ("elcc", "capacity credit", "effective load carrying")):
        return "ELCC·용량인정"
    if any(k in low for k in ("backstop", "rbp", "auction", "procurement", "reliability")):
        return "RBP 조달·FERC 심사"
    return "기타 정책 변화"


def fallback_korean(theme: str) -> str:
    return {
        "연방법안·비용배분": "데이터센터 연방법안·비용배분 관련 신규 자료",
        "비용부담·송전망": "데이터센터 비용부담·송전망 관련 신규 자료",
        "대형부하 접속·등록": "대형부하 접속·등록 관련 신규 자료",
        "ELCC·용량인정": "ELCC·용량인정 관련 신규 자료",
        "RBP 조달·FERC 심사": "RBP 조달·FERC 심사 관련 신규 자료",
    }.get(theme, "PJM 데이터센터 전력정책 관련 신규 자료")


def translate_title(title: str, theme: str) -> str:
    clean = strip_source_suffix(title)
    low = clean.lower()
    # A docket identifies a proceeding, not a fixed filing date or outcome.
    if has_korean(clean):
        return clean

    for en, ko in KNOWN_TRANSLATIONS.items():
        if clean.casefold() == en.casefold():
            return ko

    translated = translate_google(clean) or translate_mymemory(clean)
    if translated:
        # Normalize recurring technical descriptions while preserving identifiers.
        replacements = {
            "데이터 센터": "데이터센터",
            "백 스톱": "백스톱",
            "송전 비용": "송전비용",
            "대규모 부하": "대형부하",
            "리소스 적절성": "전력수급 적정성",
            "자원 적절성": "전력수급 적정성",
            "자원 적정성": "전력수급 적정성",
            "RTO 내부자": "RTO Insider",
        }
        for old, new in replacements.items():
            translated = translated.replace(old, new)
        return translated

    # English headlines are never emitted untranslated. If both translation
    # services fail, emit a Korean topic label while preserving the clickable URL.
    return f"{fallback_korean(theme)} · 원문 제목: {clean}"


def extract_docket(text: str) -> str:
    m = re.search(r"\b(?:ER|EL|RM)\d{2}-\d+(?:-\d+)?\b", text or "", re.I)
    return m.group(0).upper() if m else ""


def event_key(item: dict[str, str]) -> str:
    docket = extract_docket(f"{item.get('title', '')} {item.get('url', '')}")
    # Do not merge distinct filings, decisions, or appeals sharing a docket.
    url = item.get("url", "")
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower().replace("www.", "")
    path = parsed.path.rstrip("/") or "/"
    if host == "pjm.com" and path == "/" and item.get("theme") == "기타 정책 변화":
        return "generic:pjm-home"
    return f"{docket}|{host}|{path}|{strip_source_suffix(item.get('title','')).casefold()}"


def row_quality(item: dict[str, str]) -> tuple[int, int, int]:
    title = item.get("title", "")
    low = title.lower()
    docket = extract_docket(title)
    action = sum(
        1 for k in (
            "filed", "submitted", "motion", "answer", "request", "effective",
            "approved", "order", "accept", "reject", "registry", "large load",
        )
        if k in low
    )
    generic_penalty = 1 if item.get("theme") == "기타 정책 변화" else 0
    return (generic_penalty, -action, -len(title))


def _load_pjm_baseline(path: Path) -> dict:
    try:
        data=json.loads(path.read_text(encoding="utf-8"))
        return data.get("baseline") or {}
    except (OSError, ValueError, TypeError):
        return {}


def _trend(previous, current, unit="MW"):
    if previous is None or current is None:
        return "비교 가능한 이전값 없음"
    prev=float(previous); now=float(current); difference=now-prev
    if abs(difference)<0.05:
        return f"→ 변화 없음 (이전 {prev:,.0f}{unit} = 현재 {now:,.0f}{unit})"
    word="↑ 증가" if difference>0 else "↓ 감소"
    rate=f" ({difference/prev*100:+.1f}%)" if prev>0 else " (기존 0·증감률 미산출)"
    return f"{word} {difference:+,.0f}{unit}{rate} · {prev:,.0f}→{now:,.0f}{unit}"


def pjm_power_direction_lines(latest: dict | None = None, prior: dict | None = None) -> list[str]:
    """Never classify a policy/news headline as new generated power capacity."""
    latest = latest if latest is not None else _load_pjm_baseline(PENDING)
    prior = prior if prior is not None else _load_pjm_baseline(LAST_STATE)
    current_bra = latest.get("capacity_cleared_mw")
    last_bra = prior.get("capacity_cleared_mw")
    result=[
        "• <b>이번 뉴스로 실제 발전·전원 인가 증감</b> │ <b>확인 불가</b> (정책·조달 절차 발표는 전력 증설 아님)",
    ]
    if current_bra is not None:
        if last_bra is not None:
            result.append(f"• <b>이번 저장기준 경매 확보용량</b> │ {_trend(last_bra,current_bra)} · 실제 상업운전 MW 아님")
        if (
            float(current_bra)==PJM_KNOWN_BRA_2829_CLEARED_MW
            and str(latest.get("capacity_delivery_year",""))=="2028/2029"
        ):
            result.append(
                f"• <b>과거 공식 경매간 비교</b> │ {_trend(PJM_PREVIOUS_BRA_CLEARED_MW,current_bra)}"
                " (2027/28→2028/29 낙찰, 오늘 증가 아님)"
            )
    added=latest.get("capacity_new_generation_uprates_mw")
    peak=latest.get("capacity_peak_load_increase_mw")
    shortage=latest.get("capacity_shortfall_mw")
    parts=[]
    if added is not None:
        parts.append(f"신규발전·증출력 {float(added):,.0f}MW 경매 확보(가동 아님)")
    if peak is not None:
        parts.append(f"피크수요 전망 ↑+{float(peak):,.0f}MW(전년 경매 대비)")
    if parts:
        result.append("• <b>공급·수요 차이</b> │ "+" / ".join(parts))
    if shortage is not None:
        diff = _trend(prior.get("capacity_shortfall_mw"), shortage)
        result.append(f"• <b>신뢰도 부족</b> │ {float(shortage):,.0f}MW · 직전 저장값 대비: {diff}")
    previous = latest.get("capacity_previous") or {}
    if previous.get("capacity_delivery_year") and previous.get("capacity_delivery_year") != latest.get("capacity_delivery_year"):
        for field,label in (("capacity_shortfall_mw","신뢰도 부족"),("capacity_cleared_mw","경매 확보량"),("capacity_total_mw","FRR 포함 총량")):
            if previous.get(field) is not None and latest.get(field) is not None:
                result.append(f"• <b>직전 인도연도 경매 대비 {label}</b> │ {_trend(previous[field],latest[field])} · 오늘 변화 아님")
    if latest.get("capacity_precision") == "official_press_rounded":
        result.append("• 자료 정밀도: 공식 보도자료 반올림 수치 · 상세 PDF 검증과 구분")
    elif latest.get("capacity_precision") == "official_pdf":
        result.append("• 자료 정밀도: 공식 상세 PDF 검산 완료 · 실제 공급/가동 MW와 구분")
    return result


def _direction_regression():
    try:
        from pjm_policy_capacity_results import regression_checks
    except ModuleNotFoundError:
        from scripts.pjm_policy_capacity_results import regression_checks
    regression_checks()
    assert _trend(618,824).startswith("↑ 증가 +206MW (+33.3%)")
    assert _trend(824,618).startswith("↓ 감소 -206MW (-25.0%)")
    assert _trend(824,824).startswith("→ 변화 없음")
    assert "비교 가능한 이전값 없음" in _trend(None,824)
    benchmark={
        "capacity_cleared_mw":138318,
        "capacity_delivery_year":"2028/2029",
        "capacity_new_generation_uprates_mw":525,
        "capacity_peak_load_increase_mw":2000,
        "capacity_shortfall_mw":6831,
    }
    rows=pjm_power_direction_lines(benchmark,benchmark)
    content=" ".join(rows)
    assert "↑ 증가 +3,733MW" in content
    assert "이번 뉴스로 실제 발전·전원 인가 증감" in content
    assert "오늘 증가 아님" in content and "가동 아님" in content
    assert "피크수요 전망 ↑+2,000MW" in content
    new=dict(benchmark,capacity_cleared_mw=139318,capacity_delivery_year="2029/2030")
    assert "↑ 증가 +1,000MW" in " ".join(pjm_power_direction_lines(new,benchmark))
    assert "과거 공식 경매간 비교" not in " ".join(pjm_power_direction_lines(new,benchmark))
    a = {"title": "ER27-454 revised filing", "url": "https://www.pjm.com/filing.pdf", "theme": "RBP"}
    b = {"title": "ER27-454 final order", "url": "https://www.ferc.gov/order.pdf", "theme": "RBP"}
    assert event_key(a) != event_key(b)
    assert event_key(a) == event_key(dict(a))
    assert classify("PJM ER27-531 Fast Energization") == "대형부하 접속·등록·운영 요건"
    saved=dict(benchmark,capacity_delivery_year="2029/2030",capacity_shortfall_mw=16313,capacity_previous=benchmark,capacity_precision="official_press_rounded")
    rows=" ".join(pjm_power_direction_lines(saved,saved))
    assert "직전 인도연도 경매 대비 신뢰도 부족" in rows and "+9,482MW" in rows
    assert "직전 저장값 대비: → 변화 없음" in rows and "반올림" in rows
    # The existing code-push-only validation already calls this function.
    # Exercise both of the two explicitly scoped alert modules before the
    # unrelated legacy check. No live queries, state writes, or Telegram.
    import os
    if os.environ.get("GITHUB_EVENT_NAME") == "push":
        import subprocess,sys,tempfile,shutil
        root=Path(__file__).resolve().parent
        subprocess.run([sys.executable,str(root/"us_hyperscaler_company_risk_watch.py"),"--self-test"],check=True,timeout=45)
        with tempfile.TemporaryDirectory(prefix="pjm-guard-test-") as tmp:
            dst=Path(tmp)/"scripts"
            dst.mkdir()
            for name in ("pjm_data_center_policy_watch.py","guard_pjm_baseline_source.py","pjm_policy_capacity_results.py"):
                shutil.copyfile(root/name,dst/name)
            target=dst/"pjm_data_center_policy_watch.py"
            target.write_text(target.read_text(encoding="utf-8").replace("FORMAT_VERSION = 2","FORMAT_VERSION = 5",1),encoding="utf-8")
            subprocess.run([sys.executable,str(dst/"guard_pjm_baseline_source.py")],cwd=tmp,check=True,timeout=20)
            compile(target.read_text(encoding="utf-8"),str(target),"exec")
            import ast
            parsed=ast.parse(target.read_text(encoding="utf-8"))
            # Load definitions and constants only; do not run the live main.
            nodes=[]
            for node in parsed.body:
                if isinstance(node,(ast.Import,ast.ImportFrom,ast.FunctionDef,ast.ClassDef)):
                    nodes.append(node)
                elif isinstance(node,(ast.Assign,ast.AnnAssign)) and node.lineno < 90:
                    nodes.append(node)
                else:
                    if isinstance(node,ast.Expr) and isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Attribute) and node.value.func.attr=="mkdir":
                        break
            module=ast.Module(body=nodes,type_ignores=[])
            env={"__name__":"pjm_offline_fixture"}
            exec(compile(module,str(target),"exec"),env)
            env["policy_news_regression"]()
        print("pjm_hyperscaler_scoped_offline_regressions=passed")
        # No network added to unrelated validation pushes. This probe runs
        # only when a push actually modifies the PJM parser, never on schedule.
        try:
            event=json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
            commits=event.get("commits",[])+([event["head_commit"]] if event.get("head_commit") else [])
            changed={p for commit in commits for key in ("added","modified") for p in commit.get(key,[])}
        except (KeyError,OSError,ValueError,TypeError):
            changed=set()
        # GitHub push webhook metadata may omit per-commit path arrays.
        # A scoped PJM-only validation commit explicitly requests this probe.
        subject=subprocess.run(["git","log","-1","--format=%s"],cwd=root.parent,
                               capture_output=True,text=True,timeout=5,check=False).stdout.strip()
        if "scripts/pjm_policy_capacity_results.py" in changed or subject.startswith("PJM only:"):
            try:
                probe=subprocess.run([sys.executable,str(root/"pjm_policy_capacity_results.py"),"--live-probe"],
                                     cwd=root.parent,timeout=95,check=False)
                print("pjm_live_probe_exit="+str(probe.returncode))
            except subprocess.TimeoutExpired:
                print("pjm_live_pdf_probe=failed reason=bounded_timeout")
        else:
            print("pjm_live_pdf_probe=not_requested_on_this_push")


def main() -> None:
    _direction_regression()
    if not ALERT.exists():
        return
    text = ALERT.read_text(encoding="utf-8").strip()
    if not text:
        return

    lines = text.splitlines()
    chosen: list[dict[str, str]] = []
    hidden = 0
    new_lines = list(lines)

    # When news rows exist, translate and deduplicate them first. Numeric-only
    # policy changes still continue to the compact layout below.
    try:
        start = lines.index("<b>🆕 신규 확인</b>")
    except ValueError:
        start = -1

    if start >= 0:
        end = next(
            (i for i in range(start + 1, len(lines)) if lines[i] == "<b>📊 투자 해석</b>"),
            len(lines),
        )
        section_rows = lines[start + 1:end]
        source_rows = [ln for ln in section_rows if "<a href=" in ln and ("[공식]" in ln or "[보도]" in ln)]
        row_re = re.compile(
            r'^• <b>\[(?P<badge>공식|보도)\] (?P<source>.*?)</b> · (?P<title>.*?)\s+<a href="(?P<url>[^"]+)">원문</a>$'
        )

        parsed: list[dict[str, str]] = []
        for row in source_rows:
            m = row_re.match(row)
            if not m:
                continue
            original_title = html.unescape(m.group("title").strip())
            parsed.append({
                "badge": m.group("badge"),
                "source": clean_source(html.unescape(m.group("source"))),
                "title": original_title,
                "url": html.unescape(m.group("url")),
                "theme": classify(original_title),
            })

        if parsed:
            by_event: dict[str, dict[str, str]] = {}
            raw_count = len(parsed)
            for item in parsed:
                key = event_key(item)
                if key == "generic:pjm-home":
                    continue
                previous = by_event.get(key)
                if previous is None or row_quality(item) < row_quality(previous):
                    by_event[key] = item

            chosen = sorted(by_event.values(), key=row_quality)
            official_unique = sum(1 for item in chosen if item["badge"] == "공식")
            news_unique = len(chosen) - official_unique
            rebuilt = [
                "<b>🆕 핵심 신규 변화</b>",
                f"• 신규 사건 <b>{len(chosen)}건</b> · 공식 <b>{official_unique}건</b> · 신뢰보도 <b>{news_unique}건</b>",
            ]
            for item in chosen:
                theme = item["theme"]
                badge = item["badge"]
                source = item["source"]
                title_ko = translate_title(item["title"], theme)
                url = html.escape(item["url"], quote=True)
                rebuilt.append(f"• <b>{html.escape(theme)}</b> · [{badge}] {html.escape(source)}")
                rebuilt.append(f"  ↳ 🔗 <a href=\"{url}\">{html.escape(title_ko)}</a>")
            hidden = max(0, raw_count - len(chosen))
            new_lines = lines[:start] + rebuilt + [""] + lines[end:]

    headings = {
        "<b>📌 현재 공식 기준</b>",
        "<b>🏛 연방법안·FERC 비용배분 상태</b>",
        "<b>⚡ 용량시장 실제 스트레스</b>",
        "<b>💰 비용 감각</b>",
        "<b>🔄 숫자 변경</b>",
        "<b>🆕 핵심 신규 변화</b>",
        "<b>🆕 신규 확인</b>",
        "<b>📊 투자 해석</b>",
        "<b>💱 환율</b>",
        "<b>🔗 공식 원문</b>",
    }

    def sec(heading: str) -> list[str]:
        try:
            s = new_lines.index(heading) + 1
        except ValueError:
            return []
        e = len(new_lines)
        for j in range(s, len(new_lines)):
            if new_lines[j] in headings:
                e = j
                break
        return [x for x in new_lines[s:e] if x.strip()]

    current = sec("<b>📌 현재 공식 기준</b>")
    federal = sec("<b>🏛 연방법안·FERC 비용배분 상태</b>")
    capacity = sec("<b>⚡ 용량시장 실제 스트레스</b>")
    cost = sec("<b>💰 비용 감각</b>")
    numeric = sec("<b>🔄 숫자 변경</b>")
    fresh = sec("<b>🆕 핵심 신규 변화</b>") or sec("<b>🆕 신규 확인</b>")
    fx = sec("<b>💱 환율</b>")

    compact = [new_lines[0], "", "<b>🧭 핵심</b>"]
    if numeric:
        compact.append(f"• <b>변화</b> │ {html.escape(re.sub(r'<[^>]+>', '', numeric[0]).lstrip('• ').strip())}")
    elif chosen:
        compact.append(f"• <b>변화</b> │ {html.escape(translate_title(chosen[0]['title'], chosen[0]['theme']))}")
    else:
        compact.append("• <b>변화</b> │ 공식 정책·용량시장 실행 단계 변화")
    compact.append("• <b>판정</b> │ 부족 MW → 실제 조달 MW → 상업운전 MW 순서로 확인")
    try:
        current_state = json.loads(PENDING.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        current_state = {}
    latest_baseline = current_state.get("baseline") or {}
    failures = current_state.get("source_errors") or []
    if failures:
        compact.append(f"• <b>원천 조회 일부 실패</b> │ {len(failures)}건. 조회 실패 원천의 신규 발표 여부는 미확인.")
        for error in failures:
            compact.append("  ↳ " + html.escape(str(error)))
    if chosen and any(row["badge"] == "보도" for row in chosen):
        compact.append("• 보도는 신뢰매체 RSS 제목 기준이며 원문 본문·공식 의결 확인과 구분.")
    compact += ["", "<b>⚡ 전력 증가·감소 방향</b>"] + pjm_power_direction_lines()

    if current:
        compact += ["", "<b>📌 별도 RBP 조달 기준(최신 BRA 부족량과 구분)</b>"] + current[:4]
        if latest_baseline.get("rbp_proposed_commencement"):
            compact.append("• RBP 수정 제안: 2027-03-01 조달 개시(2026-11-09 ER27-454, FERC 승인 전제), 법규 효력 예정 2027-02-28과 별개.")

    if federal:
        hr = next((x for x in federal if "H.R.9340" in re.sub(r"<[^>]+>", "", x)), None)
        senate = [x for x in federal if any(k in re.sub(r"<[^>]+>", "", x) for k in ("S.5028", "S.5199"))]
        rm = next((x for x in federal if "RM26-4" in re.sub(r"<[^>]+>", "", x)), None)
        compact += ["", "<b>🏛️ 법안·FERC</b>"]
        if hr:
            compact.append(hr)
        compact.extend(senate[:2])
        if rm:
            compact.append(rm)

    if capacity:
        auction_date = latest_baseline.get("capacity_release_date")
        if auction_date:
            label = f"⚡ 용량시장 · {html.escape(str(auction_date))} 발표 기준"
        elif latest_baseline.get("capacity_delivery_year") == "2028/2029":
            label = "⚡ 용량시장 · 2026-07-14 발표 기준"
        else:
            label = "⚡ 용량시장 · 발표일 미확인"
        compact += ["", f"<b>{label}</b>"] + capacity

    if cost:
        money = [x for x in cost if "단순상단" in re.sub(r"<[^>]+>", "", x)]
        if money:
            compact += ["", "<b>💰 비용 상단</b>"] + money[:2]
            compact.append("• <i>확정비용이 아니라 RBP 최대가격·기간을 단순 적용한 상단</i>")

    if numeric:
        compact += ["", "<b>🔄 숫자 변경</b>"] + numeric

    if fresh:
        compact += ["", "<b>🆕 신규 확인</b>"] + fresh
        if hidden:
            compact.append(f"• 동일 문서·제목 또는 일반 홈페이지 {hidden}건은 표시에서 제외")

    compact += [
        "",
        "<b>📊 투자 의미</b>",
        "• <b>수혜</b> │ 실제 조달·착공·상업운전으로 내려오는 발전·BESS·송전·변전만 실적 연결",
        "• <b>실패모드</b> │ 법안·FERC 절차 지연 또는 발전원과 부하 위치 불일치 시 비용·일정 악화",
    ]

    fx_row = next((x for x in fx if "1달러" in re.sub(r"<[^>]+>", "", x)), None)
    if fx_row:
        compact += ["", "<b>💱 환율</b>", fx_row]

    # Keep the official-source URLs supplied by the existing PJM collector.
    official_links = sec("<b>🔗 공식 원문</b>")
    if official_links:
        compact += ["", "<b>🔗 기준 원문</b>"] + official_links
    output = "\n".join(compact).strip() + "\n"
    output = output.replace("FERC Decisions", "FERC 결정·공고")
    visible = html.unescape(re.sub(r"<[^>]+>", "", output))
    # The unchanged workflow splits long reports by complete line.
    if any(len(line) > 3000 for line in output.splitlines()):
        raise RuntimeError("PJM alert single line exceeds safe split length")
    missing = [item["url"] for item in chosen if html.escape(item["url"], quote=True) not in output]
    if missing:
        raise RuntimeError(f"PJM selected report links missing: {len(missing)}")
    ALERT.write_text(output, encoding="utf-8")
    print(
        f"pjm_alert_compact chars={len(visible)} themes={len(chosen)} "
        f"hidden={hidden} korean_links={len(chosen)}"
    )


if __name__ == "__main__":
    main()
