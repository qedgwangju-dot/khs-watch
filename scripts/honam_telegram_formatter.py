#!/usr/bin/env python3
import datetime as dt
import email.utils
import html
import json
import pathlib
import re
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[1]
IN_PATH = ROOT / "out" / "honam_semiconductor_alert.json"
OUT_PATH = ROOT / "out" / "honam_semiconductor_telegram_chunks.json"

CORE_STAGE_LABELS = {
    "1_용역선정_현지조사": "① 용역업체 선정·현지조사",
    "2_수량수질_조사범위": "② 장록습지 수량·수질",
    "3_람사르_심사결과": "③ 람사르 등록 심사",
}

PROJECT_STAGE_LABELS = {
    "4_정주주거_배후도시": "④ 정주·주거·배후도시",
    "5_기반시설_생활SOC": "⑤ 전력·용수·교통·생활 인프라",
    "6_산단투자_기업일정": "⑥ 산단·기업투자·팹 일정",
}

STAGE_LABELS = {**CORE_STAGE_LABELS, **PROJECT_STAGE_LABELS}


def esc(value):
    return html.escape(str(value or ""), quote=True)


def clean_title(title: str, source: str) -> str:
    title = (title or "").strip()
    source = (source or "").strip()
    candidates = [
        source,
        source.replace("(네이버)", ""),
        source.replace("(다음)", ""),
        source.replace("Google 뉴스 경유 · ", ""),
    ]
    for suffix in candidates:
        suffix = suffix.strip()
        if suffix and title.endswith(" - " + suffix):
            return title[: -(len(suffix) + 3)].strip()

    # Google News RSS는 같은 원문을 뉴스1 / news1.kr처럼 다른 매체표기로
    # 붙이는 경우가 있어 마지막 매체 꼬리표는 표시용 제목에서 제거한다.
    if source.startswith("Google 뉴스 경유") and " - " in title:
        tail = title.rsplit(" - ", 1)[1].strip()
        if len(tail) <= 40:
            return title.rsplit(" - ", 1)[0].strip()
    return title


def fmt_checked(value: str) -> str:
    try:
        parsed = dt.datetime.fromisoformat(value)
        return parsed.astimezone(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d %H:%M KST")
    except Exception:
        return value


def fmt_published(value: str) -> str:
    if not value:
        return ""
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        return parsed.astimezone(ZoneInfo("Asia/Seoul")).strftime("%Y-%m-%d %H:%M KST")
    except Exception:
        return value


def impact_label(value: str) -> str:
    # Do not discard a specific funding or supply warning into a generic label.
    return str(value or "").strip()


def link_line(url: str, label: str = "원문 보기") -> str:
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    return f'<a href="{esc(url)}">{esc(label)}</a>'


def source_name(value):
    text = re.sub(r"^Google 뉴스 경유\s*·\s*", "", str(value or "").strip(), flags=re.I)
    text = re.sub(r"\s+on\s+MSN$", "", text, flags=re.I)
    text = re.sub(r"\((?:네이버|다음)\)$", "", text).strip()
    return {"yna.co.kr": "연합뉴스", "newsis.com": "뉴시스", "news1.kr": "뉴스1",
            "namdonews.com": "남도일보", "mdilbo.com": "무등일보"}.get(text.casefold(), text or "근거자료")


def evidence_lines(item: dict):
    evidence = item.get("evidence_sources") or [{
        "source": item.get("source"), "url": item.get("url"),
        "published": item.get("published"), "body_status": item.get("body_status")
    }]
    groups = {}
    seen = set()
    for ev in evidence:
        url = str(ev.get("url") or "")
        name = source_name(ev.get("source"))
        if not link_line(url) or (name, url) in seen:
            continue
        seen.add((name, url))
        groups.setdefault(name, []).append(ev)
    if not groups:
        return []
    lines = ["출처"]
    compact_sources = bool(item.get("intake_verified")) and len(seen) > 1
    source_rows = []
    for name, refs in groups.items():
        # Different articles by the same publisher remain separate links,
        # without presenting a syndicated copy as an independent publisher.
        for ev in refs:
            url = ev["url"]
            host = (urlparse(url).hostname or "").lower()
            if host == "news.google.com" or host.endswith(".bing.com") or host == "bing.com":
                label = "검색 경유 링크(원문 미확보)"
            elif host == "msn.com" or host.endswith(".msn.com"):
                label = "재게시 링크"
            elif "재게시" in str(ev.get("body_status") or ""):
                label = "재게시 링크"
            elif "공고 목록" in str(ev.get("body_status") or "") or "공고 등록" in str(ev.get("body_status") or ""):
                label = "공고 목록"
            elif "미확보" in str(ev.get("body_status") or "") or "직접 열람 실패" in str(ev.get("body_status") or ""):
                label = "발행사 링크(본문 미확보)"
            else:
                label = "원문 보기"
            when = fmt_published(ev.get("published") or "")
            # A feed timestamp is not a verified publication time.
            if when and item.get("intake_verified") and ev.get("body_status") == "등록된 출처별 검증 메모":
                when = when.replace("2026-", "").replace(" KST", "")
                label = f"{when} · {label}"
            elif when and not item.get("intake_verified"):
                label += f" · RSS {when}(송고시각 미확인)"
            if compact_sources:
                # Publisher names are clickable; link type remains explicit.
                short_label = name
                if label == "원문 보기":
                    short_label += " 원문"
                elif label == "재게시 링크":
                    short_label += " 재게시 링크"
                elif "검색 경유" in label:
                    short_label += " 검색 경유 링크(원문 미확보)"
                elif label == "공고 목록":
                    short_label += " 공고 목록"
                elif "미확보" in label:
                    short_label += " 본문 미확보"
                else:
                    short_label += " · " + label
                source_rows.append(link_line(url, short_label))
            else:
                lines.append(f"• {esc(name)} · {link_line(url, label)}")
    # Two short links per row where possible; never omit or truncate a link.
    row = ""
    for ref in source_rows:
        combined = row + " · " + ref if row else ref
        visible = html.unescape(re.sub(r"<[^>]+>", "", combined))
        if row and (len(visible) > 43 or len(combined) > 1050):
            lines.append("• " + row)
            row = ref
        else:
            row = combined
    if row:
        lines.append("• " + row)
    return lines


def _fact_parts(value):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return []
    # Split complete sentences only, without changing number/date strings.
    return [part.strip() for part in re.split(r"(?<=[.!?。])\s+(?=[가-힣A-Z0-9\[])", text) if part.strip()]


def _fact_identity(value):
    return re.sub(r"[\s·•\"'“”‘’]+", "", str(value or "")).strip(" .。").casefold()


def _compact_source_fact(part):
    text = re.sub(r"\s+", " ", str(part or "")).strip().rstrip(".")
    text = re.sub(r"^\[[^\]]{1,50}기자\]\s*", "", text)
    text = re.sub(r"^\[[^\]]{1,50}=[^\]]{1,25}\]\s*[가-힣]{2,5}\s*기자\s*=\s*", "", text)
    # Common complete-sentence formulations. A replacement must account for
    # all material information; unmatched sentences pass through intact.
    templates = [

        (r"신규 반도체 공장\(FAB\) 투자의 전력수요가 수도권에 쏠리면서 2040년 수도권의 연간 전력 순수입이 최대 181\.1\s*TWh까지 늘어날 수 있다는 분석이 나왔다",
         "수도권: 2040년 연간 순수입 최대 181.1 TWh(연구 전망)"),
        (r"연구진이 공개된 발표와 보도로 확인한 신규 FAB 사업 8건의 계약전력 약 24\.4\s*GW\(보정 전 24\.36\s*GW\) 가운데 약 16\.8\s*GW가 수도권에 몰려 있다",
         "신규 팹 8건: 계약전력 약 24.4 GW(보정 전 24.36 GW), 수도권 약 16.8 GW(공개 발표·보도 기준)"),
        (r"발표 사업을 반영한 ['‘]Fab 변경['’] 조건에서 신규 FAB 전력수요 중 서울·경기가 차지하는 비중은 2035년 66\.8%, 2040년 69\.1%에 이른다",
         "서울·경기 수요 비중: 2035년 66.8% → 2040년 69.1%(발표 팹 반영 시나리오)"),
        (r"제12차 전력수급기본계획\(12차 전기본\) 수립을 위한 2026년 8월 공개토론회에서는 2040년 첨단산업\(반도체\) 추가수요 잠정 전망치가 29\.3\s*TWh에서 170\.5\s*TWh로 상향됐다",
         "반도체 추가수요: 2040년 29.3 → 170.5 TWh(2026년 8월 12차 전기본 토론회 잠정치)"),
        (r"연구진은 2040년의 공급 여유가 광주·전남 태양광\(24\.1→31\.6\s*GW\)과 풍력\(12\.6→20\.7\s*GW\), 광주·전남-서울·경기 HVDC\(16\s*GW\) 등 계획 설비의 적기 건설을 전제로 한다고 짚었다",
         "호남 공급 전제: 광주·전남 태양광 24.1→31.6 GW, 풍력 12.6→20.7 GW, 광주·전남-서울·경기 초고압직류송전(HVDC) 16 GW 적기 건설"),
        (r"호남권은 2028년 말 1단계 3\.1\s*GW 공급을 목표로 전력구 설계 용역과 변전소 공사 입찰이 공고됐으나, 현행 제11차 장기 송변전설비계획에 반영되지 않았고 국가기간 전력망 설비로도 지정되지 않았다\(2026년 10월 기준, 지중화 지원사업 제외\)",
         "호남 전력: 2028년 말 3.1 GW 목표·설계/입찰 공고. 11차 송변전계획 미반영·국가기간 전력망 미지정(2026년 10월 기준, 지중화 지원사업 제외)"),
        (r"1단계 사업비 약 1조\s*4000억 원은 한전이 약 20%, 입주 기업이 약 80%를 부담하는 것으로 알려졌다",
         "1단계 비용: 약 1조4,000억원, 한전 약 20%·입주기업 약 80% 부담 보도"),
        (r"기업에는 단계별 계약전력과 가동 일정을 약정 수준으로 구체화하라고 주문했으며, 계획 지연·철회 시 이미 지은 전력설비 비용이 다른 소비자 요금으로 전가되는 문제를 막기 위해 해외 사례처럼 용량 반납과 비용 부담 기준을 검토할 필요가 있다고 밝혔다",
         "연구 제안: 단계별 계약전력·가동일 약정, 지연·철회 시 소비자 요금 전가 방지를 위한 용량 반납·비용 부담 기준 검토"),
        (r"(?:통합시는 우선 )?민간 임대주택을 (?:우선 )?활용하되?,?\s*(?:주택 공급이 수요를 따라가지 못할 경우|공급이 부족하면) 기업과 공공(?:기관)?이 협력해 조립식 주택인 모듈러 주택을 공급하는 방안까지 검토하고 있다",
         "주거 공급: 민간임대 우선, 부족 시 기업·공공 협력 모듈러(조립식) 주택 검토"),
        (r"민간 임대주택을 우선 활용하고, 공급이 부족하면 기업과 공공(?:기관)?이 모듈러 주택을 공급하는 방안도 검토한다",
         "주거 공급: 민간임대 우선, 부족 시 기업·공공 협력 모듈러(조립식) 주택 검토"),
        (r"전남광주통합특별시는 25일 광역도시국 소관 2027년도 본예산안 심사에서 반도체 산단 조성에 따른 인구 유입에 대비한 정주 여건 개선 대책 초안을 올해 말부터 내년 초까지 마련할 계획이라고 밝혔다",
         "정주대책: 11/25 광역도시국 2027년 본예산안 심사, 반도체 인력 유입 대응 초안 올해 말~내년 초 마련 목표"),
        (r"통합시는 5개 자치구와 한국토지주택공사\(LH\), 광주도시공사 등이 참여하는 신속 행정 협의체도 연말까지 구성할 예정이다",
         "행정협의체: 5개 자치구·LH(한국토지주택공사)·광주도시공사 등 참여, 연말 구성 예정"),
        (r"지난 10월 현장을 점검하면서 기업 일정에 맞춘 부지 제공과 함께 교통·정주 여건 개선을 병행하겠다고 밝혔다",
         "기존 10월 현장점검: 기업 일정에 맞춘 부지 제공과 교통·정주 개선 병행 방침"),
        (r"신재욱 광역도시국장은 삼성 측이 요구한 사항으로 국제학교와 도로, 용수를 들며 관련 부서들이 대응하고 있다고 설명했다",
         "삼성 요구: 국제학교·도로·용수(신재욱 광역도시국장, 관련 부서 대응 중)"),
        (r"마스터플랜 수립을 위한 용역비가 2027년도 본예산에 반영되지 않았기 때문이다",
         "마스터플랜 용역비: 2027년 본예산 미반영"),
        (r"이어 특구 지정 가능성을 포함해 개발 방향을 구체화한 뒤 내년 추가경정예산에서 용역비를 확보할 방침이라고 밝혔다",
         "후속 예산: 특구 지정 가능성 등 개발방향 구체화 후 내년 추경 확보 방침"),
        (r"호남권 반도체 국가산단 예정지 일대는 지난 7월 토지거래허가구역으로 지정됐으며, 광주 군공항 부지 약 250만 평이 국가산단 후보지로 우선 지정됐다",
         "기존 기준선: 7월 토지거래허가구역 지정, 광주 군공항 약 250만평 국가산단 후보지")
    ]
    for pattern, replacement in templates:
        if re.fullmatch(pattern, text):
            return replacement
    # Shorten attribution boilerplate without changing subjects, quantities,
    # date references, negation, or the distinction between a plan and action.
    for old, new in (
        ("할 계획이라고 밝혔다", "할 계획"),
        ("할 예정이라고 밝혔다", "할 예정"),
        ("할 방침이라고 밝혔다", "할 방침"),
        ("하고 있다고 설명했다", "하고 있다고 설명"),
        ("검토하고 있다", "검토 중"),
        ("구성할 예정이다", "구성 예정"),
        ("이라고 설명했다", "이라고 설명"),
    ):
        if text.endswith(old):
            text = text[:-len(old)] + new
            break
    return text



# Presentation-only substitutions for reviewed, recurring long phrases.
# Exact matches deliberately fail open: a new number, date, or qualification
# must be rendered verbatim rather than accidentally removed.
DISPLAY_SHORTEN = {
    "협약: 2026년 12월→2027년 1월 초→1월 7일 예정 발언. 12/9부터 7일 유력 보도; 양사 공식 일정 미확정.":
        "협약: 2026년 12월 → 2027년 1월 초 → 1월 7일 예정 발언(12/9부터 보도·양사 미확정).",
    "제공 인터뷰: 2027년 중반 SK하이닉스 패키징 공장 선착공 전망. 삼성 메모리 팹 2기+SK 메모리 팹 2기, 별도 SK 패키징 공장 2기 구상(전공정 4기·후공정 2기, 확정 계약 아님). 양사 첫 메모리 양산 시기는 비슷할 전망.":
        "공장: 2027년 중반 SK 패키징 선착공 전망. 삼성·SK 메모리 팹 각 2기(전공정 4기) + SK 패키징 공장 2기(후공정), 계약 전. 첫 메모리 양산 시기는 양사 비슷할 전망.",
    "기존 800조원 투자 구상·2030년 6월 첫 양산 목표. 군공항 이전·무안 주민투표·전력 및 용수 공급이 선행 조건. 4기 초과 추가 투자는 시장 및 기업 전략에 따라 미확정.":
        "투자·양산: 기존 800조원 구상, 2030년 6월 첫 양산 목표. 군공항 이전·무안 주민투표·전력·용수 필요. 4기 초과 투자는 시장·기업 전략에 따라 미확정.",
    "용수: 팹 4기 하루 65만t 필요(기존 공급계획). 제공 인터뷰상 공장 내부 재활용률 30% 안팎→장기 70~80% 목표. 하수 재이용수 공급량과 내부 재활용률은 별개.":
        "용수: 팹 4기 하루 65만t(기존 계획), 내부 재활용률 30% 안팎 → 장기 70~80% 목표(하수 재이용수 공급과 별개).",
    "전력: 제12차 전력수급기본계획에 10~15년 이후 추가 팹·AI 데이터센터 수요 반영 및 신규 원전 확대 필요성 제안(확정 정책 아님).":
        "전력: 12차 전력수급기본계획에 10~15년 이후 추가 팹·AI 데이터센터 수요 반영, 신규 원전 확대 제안(정책 미확정).",
    "소부장 기업 부지 물색·여수석유화학산단 소재 생산기지 전환 및 일자리 3만~5만명 전망(제공 인터뷰). 지역 조달 확대·동반 입지·이전 및 신증설 지원 특별법 개정안 준비, K반도체 마이스터 아카데미 제안. 발의·예산·계약 확정 전.":
        "소부장·고용: 기업 부지 물색, 여수석유화학산단 소재 생산기지 전환·일자리 3만~5만명 전망.\n입법·교육: 지역 조달·동반 입지·이전·신증설 지원 특별법 개정 준비, K반도체 마이스터 아카데미 제안(발의·예산·계약 전).",
    "1월 7일은 12/9 뉴스토마토·아이뉴스24 및 중앙일보 등의 기존 독립 보도에서 대조. 정진욱 의원 12/20 머니투데이 인터뷰는 사용자 제공 본문(발행사 원문 URL·독립 열람 미확보). 아래 패키징 공장 수·중반 착공·재활용률·고용·입법 구상의 직접 근거는 제공 본문이며 다른 출처가 동일 세부 수치를 확인한 것으로 해석 금지.":
        "1월 7일은 기존 복수 보도 대조. 그 외 인터뷰 세부는 12/20 정진욱 의원 머니투데이 제공 본문(원문 URL·독립 열람 미확보).",
    "협약 예정일 구체화 및 후공정·용수·소부장 지원 구상. 양사 공식 협약·개별 시설 투자·착공 미확정.":
        "양사 공식 협약·개별 시설 투자·착공 미확정.",
    "기업·정부 공식 일정, 협약문·부지 배치·별도 패키징 공장 수·선착공 위치와 시기, 용수 재활용 목표·특별법 개정안 실제 발의 추적.":
        "공식 일정·협약문·부지, 패키징 공장 수·착공 위치/시기, 용수 목표·특별법 발의.",
    "11/6 입찰공고 → 12/17 10:00 마감·11:00 개찰 예정(공고 재게시본) → 12/21 개찰 완료·연내 계약 절차 진행 보도.":
        "진행: 11/6 공고 → 12/17 10:00 마감·11:00 개찰 예정(공고 재게시본) → 12/21 개찰 완료·연내 계약 절차 보도.",
    "공고 E012607946: 기초금액 65억8,208만1천원(부가가치세 포함), 추정가격 59억8,371만원, 착공 후 240일 공사. 실제 낙찰·계약금액 아님.":
        "공고 E012607946: 기초금액 65억8,208만1천원(부가세 포함), 추정가격 59억8,371만원(낙찰·계약금액 아님), 착공 후 240일.",
    "345kV 송전 8회선·통신 1조, 수직구 깊이 24.8m. 계약일로부터 20일 이내 착수 조건 보도, 2027년 1월 하순 착공 전망.":
        "공사: 345kV 송전 8회선·통신 1조, 수직구 24.8m. 계약 후 20일 이내 착수 조건 보도, 2027년 1월 하순 착공 전망.",
    "기존 23㎞ 송전망·2028년 말 초기 3.1GW 공급 목표·최종 6.3GW 구상 유지. 공사 개찰과 실제 전원 인가는 별도.":
        "전력: 기존 23㎞ 송전망, 2028년 말 3.1GW → 최종 6.3GW 목표 유지(개찰≠전원 인가).",
    "뉴시스 최신 기사와 비드프로·서울비드의 한전 입찰공고 재게시본 대조. 공고상 개찰 예정일은 실제 개찰 결과와 다름. 한전 공식 개찰·계약 결과 직접 확인 전.":
        "뉴시스 보도·한전 공고 재게시본 대조. 개찰 예정일≠실제 결과, 한전 공식 개찰·계약 결과 직접 확인 전.",
    "전력구 선행 토목공사 개찰·계약 절차 보도. 실제 낙찰업체·계약 체결·착공은 공식 확인 전.":
        "낙찰업체·계약 체결·착공 공식 확인 전.",
    "한전 전자조달 공고 E012607946 계약 당사자·계약금액·착수일, 후속 전력구/송전선·변전소 및 전원 인가 확인.":
        "한전 계약 당사자·금액·착수일, 전력구·송전선·변전소·전원 인가.",
}


def compact_display(value):
    text = str(value or "").strip()
    return DISPLAY_SHORTEN.get(text, text)


def fact_display(item):
    lines, seen = [], set()
    # Reviewed structured facts are the report; raw article copies remain
    # evidence rather than being printed a second time.
    reviewed = bool(item.get("summary_lines") or item.get("detail_lines"))
    fields = list(item.get("summary_lines") or []) + list(item.get("detail_lines") or [])
    if not reviewed:
        fields += list(item.get("fact_lines") or [])
        if not fields and item.get("detail"):
            fields.append(item["detail"])
        # Headline and factual bullets already identify this section.
    for field in fields:
        if re.fullmatch(r"【[^】]+】", str(field).strip()):
            title = str(field).strip()[1:-1]
            lines.extend(["", f"<b>{esc(title)}</b>"])
            continue
        # Keep each reviewed topic together. Split only explicit topic
        # breaks or overly long lines; preserve all unreviewed facts.
        parts = []
        if reviewed:
            for line in compact_display(field).splitlines():
                parts.extend([line] if len(line) <= 220 else _fact_parts(line))
        else:
            parts = _fact_parts(field)
        for part in parts:
            if not reviewed:
                part = _compact_source_fact(part)
            key = _fact_identity(part)
            if not key or key in seen:
                continue
            seen.add(key)
            # Short explicit labels make values easier to find on a phone.
            # Require a real label, not a clock such as 10:00.
            labeled = re.match(r"^([가-힣A-Za-z][^:：]{0,23})[:：]\s*(.+)$", part)
            if labeled and re.search(r"\d$", labeled.group(1)) and re.match(r"\d", labeled.group(2)):
                labeled = None
            if labeled:
                lines.append(f"• <b>{esc(labeled.group(1))}</b>: {esc(labeled.group(2))}")
            else:
                lines.append(f"• {esc(part)}")
    return lines


def event_stages(item):
    stages = [stage for stage in item.get("stages", []) if stage in STAGE_LABELS]
    if not stages and item.get("stage") in STAGE_LABELS:
        stages = [item["stage"]]
    return list(dict.fromkeys(stages))


def _event_block(item, index, official=False):
    title = clean_title(item.get("title") or item.get("headline") or "관련 변화", item.get("source", ""))
    stages = event_stages(item)
    labels = " · ".join(STAGE_LABELS[key] for key in stages) or "관련 변화"
    if item.get("recovery"):
        title = re.sub(r"^\d+월\s*\d+일\s*누락 보완:\s*", "", title)
    lead = item.get("alert_type") == "선행경보"
    verification = str(item.get("verification_status") or item.get("source_status") or ("공식자료" if official else "보도 단계"))
    if lead:
        verification = verification.replace(" · 실행·계약 확정 아님", "")
        phase = "선행경보(확정 전)"
    else:
        phase = "신규 상태 변화"
    phase = str(item.get("display_phase") or phase)
    lines = [
        f"<b>■ {index}. {esc(title)}</b>",
        f"<b>{esc(phase)}</b> · {esc(verification)}" + (" · 누락 보완" if item.get("recovery") else ""),
    ]
    event_date = str(item.get("event_date_kst") or "")
    if re.fullmatch(r"20\d{2}-\d{2}-\d{2}", event_date):
        lines.append(f"사건일: {esc(event_date)} · {esc(labels)}")
    else:
        lines.append(esc(labels))
    if item.get("verification_upgrade"):
        lines.append("검증: 공식 확인 단계 상승")
    facts = fact_display(item)
    if facts:
        lines.extend(["", *facts])
    body_status = str(item.get("body_status") or "")
    if "미확보" in body_status:
        if not facts:
            lines.append("확인 범위: 제목·요약만(세부 원문 미확보)" if not item.get("intake_verified") else f"원천: {esc(body_status)}")
        elif not item.get("verification_note"):
            lines.append(f"원천: {esc(body_status)}")
    elif not facts and not official and not item.get("intake_verified"):
        lines.append("확인된 세부 수치·일정 없음")
    note = compact_display(item.get("verification_note"))
    if note:
        lines.extend(["", f"검증: {esc(note)}"])
    impact = compact_display(impact_label(item.get("impact", "")))
    reason = compact_display(item.get("reason"))
    generic_impacts = {"영향 확인 필요", "정주·인력유입 준비도 변화", "기반시설·전원 인가 시간표 영향", "산단·팹 투자 시간표 변화"}
    generic_reasons = {
        "2030년 전후 인력 유입을 받을 주택·배후도시 공급 속도가 팹 가동의 정주 병목이 될 수 있음",
        "전력·용수·교통·교육·의료가 실제 착공·가동과 인력 정착을 결정",
        "앵커기업 투자·팹 착공·준공·양산 일정이 후속 발주와 산단 수요를 결정",
        "호남 반도체 국가산단 진행상황과 직접 연결",
        "람사르 등록 결과가 환경협의 조건과 첫 구간 시간표에 영향을 줄 수 있음",
        "환경영향평가가 실제 조사 단계로 넘어가는 핵심 관문",
        "장록습지 수량·수질 검증 범위가 산단 배치·저감대책과 승인 속도에 연결",
    }
    if impact and impact not in generic_impacts:
        if not note:
            lines.append("")
        lines.append(f"<b>판정</b>: {esc(impact)}")
    if reason and reason not in generic_reasons and _fact_identity(reason) != _fact_identity(impact):
        lines.append(f"다음 확인: {esc(reason)}")
    sources = evidence_lines(item)
    if sources:
        lines.extend(["", *sources])
    return "\n".join(lines)


def build_message(data: dict) -> str:
    official = list(data.get("official_changes") or [])
    news = list(data.get("new_items") or [])
    events = [(item, True) for item in official] + [(item, False) for item in news]
    total = len(events)
    lead_count = sum(item.get("alert_type") == "선행경보" for item, _ in events)
    active = {key: set() for key in STAGE_LABELS}
    for item, _ in events:
        for stage in event_stages(item):
            active[stage].add("선행경보" if item.get("alert_type") == "선행경보" else "상태 변화")
    header = [
        "<b>호남 반도체 국가산단</b>",
        f"신규 변화 <b>{total - lead_count}건</b> · 선행경보 <b>{lead_count}건</b>",
        f"조회: {esc(fmt_checked(data.get('checked_at_kst', '')))}",
    ]
    blocks = ["\n".join(header)]
    for index, (item, is_official) in enumerate(events, 1):
        blocks.append(_event_block(item, index, is_official))
    partial = bool(data.get("rss_failed_queries") or data.get("official_source_partial_failure"))
    # Unchanged items are summarized once at the bottom, not interposed
    # between the headline and the facts that the user needs to read.
    # Only the exceptional source limitation needs repeating in an alert.
    # The full six-axis audit remains in the workflow's status file.
    unchanged = [label[0] for key, label in STAGE_LABELS.items() if not active[key]]
    footer = []
    if partial:
        count = int(data.get("rss_failed_queries") or 0)
        suffix = f"({count}건)" if count else ""
        footer.append(f"조회 한계: 일부 원천 조회 실패{suffix} · 미감지 분야는 미확인")
    elif unchanged:
        footer.append("기타: 조회 범위 내 변화 미감지")
    if footer:
        blocks.append("\n".join(footer))
    return "\n\n".join(blocks).strip()


def split_message(text: str, limit: int = 3900):
    if not text.strip():
        return []
    if len(text) <= limit:
        return [text]
    budget = limit - 80
    if budget < 100:
        raise ValueError("호남 알림 길이 설정 오류")
    # Prefer complete event blocks. If a single event is long, split
    # only between complete lines, and retain its heading on continuation.
    blocks = re.split(r"\n\n(?=<b>(?:■ \d+\. |감시 상태</b>))", text)
    chunks, current = [], ""
    for block in blocks:
        if len(block) <= budget:
            joined = current + "\n\n" + block if current else block
            if len(joined) <= budget:
                current = joined
            else:
                if current:
                    chunks.append(current)
                current = block
            continue
        if current:
            chunks.append(current)
            current = ""
        heading = block.split("\n", 1)[0]
        continuation = heading[:-4] + " (계속)</b>" if heading.startswith("<b>■ ") and heading.endswith("</b>") else "<b>호남 반도체 상세(계속)</b>"
        for line in block.split("\n"):
            if len(line) > budget - len(continuation) - 1:
                raise ValueError("호남 알림 단일 행 길이 초과: 내용 임의 절단 금지")
            joined = current + "\n" + line if current else line
            if len(joined) > budget:
                chunks.append(current.rstrip())
                current = continuation + "\n" + line
            else:
                current = joined
    if current.strip():
        chunks.append(current.rstrip())
    result = [f"<b>호남 반도체 알림 {idx}/{len(chunks)}</b>\n{chunk}" for idx, chunk in enumerate(chunks, 1)]
    if any(len(chunk) > limit for chunk in result):
        raise ValueError("호남 알림 분할 길이 오류")
    return result

def main():
    data = json.loads(IN_PATH.read_text(encoding="utf-8"))
    chunks = split_message(build_message(data))
    OUT_PATH.write_text(json.dumps(chunks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("\n--- Telegram preview ---\n")
    print("\n\n".join(chunks))


if __name__ == "__main__":
    main()
