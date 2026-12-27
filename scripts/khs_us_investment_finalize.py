#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import html
import importlib.util
import json
import pathlib
import re
import sys
import urllib.parse
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

ROOT = pathlib.Path(__file__).resolve().parents[1]
ALERT = ROOT / "out" / "khs_us_investment_alert.html"
STATE = ROOT / "data" / "khs_us_investment_seen.json"
PENDING = ROOT / "out" / "khs_us_investment_pending_seen.json"
MANIFEST = ROOT / "out" / "khs_us_investment_delivery_manifest.json"
CORE_PATH = ROOT / "scripts" / "khs_us_investment_watch_core.py"
KST = ZoneInfo("Asia/Seoul")
FX = 1342.04


def _load_core():
    spec = importlib.util.spec_from_file_location("khs_us_investment_watch_core_finalize", CORE_PATH)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _clean(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value or "")).strip()


def _load_state() -> dict:
    for path in [PENDING, STATE]:
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
    return {}


def _parse_published(value: str) -> str:
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        kst = parsed.astimezone(KST)
        now = dt.datetime.now(KST)
        age_min = max(0, int((now - kst).total_seconds() // 60))
        if age_min < 60:
            age = f"{age_min}분 전"
        elif age_min < 1440:
            age = f"{age_min // 60}시간 전"
        else:
            age = f"{age_min // 1440}일 전"
        return f"{kst.strftime('%m-%d %H:%M KST')} · {age}"
    except Exception:
        return ""


def _source_time(core, title: str, source: str, link: str, lookup_time: str) -> str:
    for bucket in (_load_state().get("event_states") or {}).values():
        for row in bucket.get("evidence") or []:
            if row.get("link") == html.unescape(link):
                stamp = _parse_published(row.get("published"))
                if stamp:
                    return stamp
    if core is not None:
        try:
            query_title = _clean(title).replace('"', " ")
            rows = core._rss(f'"{query_title}" when:7d')
            raw_link = html.unescape(link)
            exact = next((r for r in rows if str(r.get("link") or "") == raw_link), None)
            if exact is None:
                exact = next(
                    (
                        r for r in rows
                        if _clean(str(r.get("title") or "")) == _clean(title)
                        and _clean(str(r.get("source") or "")) == _clean(source)
                    ),
                    None,
                )
            if exact is not None:
                parsed = _parse_published(exact.get("published"))
                if parsed:
                    return parsed
        except Exception as exc:
            print(f"publication_time_lookup_failed={type(exc).__name__}")
    return f"{lookup_time} 조회" if lookup_time else "시각 확인 불가"


def _funding_state_values() -> tuple[set[str], str, str]:
    state = _load_state()
    bucket = ((state.get("event_states") or {}).get("funding_execution") or {})
    facts = {str(x) for x in (bucket.get("facts") or [])}
    amount = ""
    date = ""
    for fact in facts:
        if fact.startswith("funding_amount_usd:"):
            amount = fact.split(":", 1)[1] + "달러"
        elif fact.startswith("funding_date:"):
            date = fact.split(":", 1)[1]
    return facts, amount, date


def _short_judgment(title: str, tags: str) -> str:
    blob = f"{title} {tags}".lower()
    if "대미투자 후속 자금" in title:
        if "실제 추가 집행 공식 확인" in title:
            return "이번 추가 납입의 실제 집행 공식 확인. 첫 송금과 합산하되 실제 지급액·수취 주체·사용처를 별도 확인."
        if "의결 공식 확인" in title:
            return "이번 추가 납입의 운영위원회 의결 확인. 실제 송금 완료와 별개."
        return "기존 첫 송금과 별개인 후속 자금요청·검토 단계. 한국 정부 의결과 실제 송금은 아직 별도 확인."
    if "대미 원전 투자 일정 변경" in title:
        return "원전의 기존 조건부 선지급 일정과 변경된 일정만 비교. 개별 원전 사업의 확정·실제 집행으로 간주하지 않음."
    # A new official denial must not inherit a completed first transfer
    # from the historical funding baseline.
    if any(x in title.lower() for x in (
        "정부 공식상태 미확정", "확정된 바가 없습니다", "확정된 바 없습니다",
        "결정된 바가 없습니다", "결정된 바 없습니다",
    )):
        return "정부 설명자료상 해당 조건은 미확정. 기존에 확인된 집행 이력과 이번 협의 사항은 분리하며 실제 송금으로 승격하지 않음."
    if any(x in blob for x in ["사용후핵연료", "파이로", "pyroprocessing", "핵연료주기"]):
        return "미국의 신규 핵연료주기 투자 제안 보도. 정부 사업선정·투자금·사업주체·법규 검토 전까지 협의 단계."
    if "두산에너빌리티" in blob or "doosan" in blob:
        return "후보 수혜. Encinal 직접 수주·제조사 확정은 아직 아님."
    if "비에이치아이" in blob or "bhi" in blob:
        return "증권사 추정·후보 수혜. HRSG 실제 공급계약은 아직 미확정."
    if "송금절차" in blob or "45영업일" in blob or "송금" in blob or "첫 자금 집행" in blob:
        facts, amount, date = _funding_state_values()
        if "stage:송금집행" in facts:
            detail = amount or "첫 투자금"
            when = f" · {date} 집행" if date else ""
            return f"실제 첫 송금 집행 확인. {detail} 송금 완료{when}. 다음은 수취 SPV·실제 사용처/발주·후속 자금요청을 추적."
        if "stage:송금예정" in facts:
            return "송금 예정 단계. 실제 송금 완료·수취 SPV·집행일·금액 확인 전에는 집행 완료로 승격하지 않음."
        return "자금 집행 관련 변화. 실제 송금 여부·수취 주체·집행일을 교차 확인."
    if "공식정정/정부입장" in blob:
        return "정부 공식상태를 우선. 언론 선행보도와 확정 단계를 분리."
    if "ercot" in blob or "계통연계" in blob:
        return "신청량보다 승인·전원 인가·실제 가동 단계 상승을 우선."
    if (
        ("원전" in blob or "project power" in blob)
        and any(x in blob for x in ["선지급", "먼저 지급", "upfront payment", "advance payment", "prepayment"])
    ):
        if any(x in blob for x in ["지급 완료", "송금 완료", "집행 완료", "paid", "transferred", "disbursed"]):
            return "Project Power 선지급의 실제 집행 단계 상승. 수취주체·집행액·장주기 품목 구매주문·공급사·납기를 다음 확인 대상으로 전환."
        return "Project Power 최대 100억달러 선지급은 상업적 합리성 검토·국회보고 등 조건부 협의 단계. 실제 지급·구매주문 전에는 집행으로 승격하지 않음."
    if "원전 프레임워크" in blob or "project power" in blob:
        return "한미 원전 8기 프레임워크는 정부·Westinghouse·Cameco 측 공식 확인 단계. 다만 조건은 비구속이며 최종계약·부지·규제·금융·2025 타협협정 예외·개별 발주가 후속 확정."
    if "원전" in blob:
        return "원전 관련 보도는 한미 공동 팩트시트의 프레임워크 범위와 개별 프로젝트 확정 수준을 구분."
    if "대미 무역흑자" in blob or "대미무역흑자" in blob:
        if "실제 초과 확인" in blob:
            return "대미 무역흑자 1,000억달러 실제 돌파 상태 변화. 대미 관세·투자요구는 별도 공식 문서가 있어야 확정으로 승격."
        return "2026년 1~9월 대미 흑자 847억달러는 누적 실적. 연간 1,000억달러는 아직 전망이며 관세·알래스카 투자요구 강화는 가능성."
    if "알래스카 lng" in blob or "project north" in blob:
        if any(x in blob for x in ("5등급", "5 등급", "class 5", "사업비 초기", "비용 추정", "오차 최대", "오차 -50")):
            return "GaffneyCline 초기 비용 추정(5등급) 상방 오차 +100%는 가능 위험범위일 뿐 실제 공사비 2배 증액이 아님. 정밀설계·자금조달·최종투자결정 확인 필요."
        if "재산세" in blob:
            if "법적 발효" in blob or "실제 시행" in blob:
                return "알래스카 주 세제 감면 실제 발효 단계. 적용 시설·대체세액·실제 납세액은 별도로 확인하며 한국 투자승인으로 간주하지 않음."
            if "법률 성립" in blob or "법률 제정" in blob:
                return "알래스카 주 법률 성립 단계. 발효일·대체세율·주정부 및 지방정부 적용범위는 아직 따로 확인."
            if "감면 요청" in blob or "감면을 요청" in blob or "면제 요청" in blob:
                return "10월15일 한국의 재산세 감면 요청 보도. 미국의 법적 수용·감면 시행은 미확정. 2033년 연 최대 약 1조원 부담 추산은 확정 절감액이 아님."
        if "대만" in blob or "taiwan" in blob:
            return "미국 측 발표: 대만 30%·20년 구매와 44억달러 출자 주장은 구속력 있는 계약·실제 납입과 별개. CPC·Glenfarne 공식 서명을 확인."
        if "연방 인허가" in blob or "permit" in blob or "착공 가능" in blob:
            return "미국 연방 인허가는 2025년 말 완료된 이력. 신규 허가 취득과 실제 FID·금융종결·현장 착공 여부를 구분."
        if "fid 이후" in blob or "fid 후" in blob:
            return "알래스카 주의원 발언 보도: Glenfarne FID 이후에도 한국은 상업성·법적 요건을 별도 검토. 투자 승인·송금은 아님."
        if "검토 착수" in blob or "project north" in blob:
            return "한미 공동 팩트시트상 Project North는 검토 착수 단계. 상업적 합리성·국내법 요건 충족 후 추진 여부를 결정하므로 한국의 투자 확정으로 표시하지 않음."
        if any(x in blob for x in ["540억", "54 billion", "발표예정", "발표 가능성", "발표 예상"]):
            return "미국측 540억달러 발표와 한미 공동 팩트시트의 검토 착수 수준을 분리. 한국 실제 투자 집행은 아직 별도 확정 필요."
        return "Project North 공식 상태·FID·금융종결·한국 실제 투자액 변화를 우선 추적."
    return "기사 반복이 아니라 사업 상태·금액·당사자·일정의 실제 변화만 추적."


def _change_area(text: str) -> str:
    marker = "<b>💰 대미투자 프로젝트 기준 사업비</b>"
    return text.split(marker, 1)[0] if marker in text else text


def _aggregate_flags(records: list[dict], text: str) -> dict[str, bool]:
    current = _change_area(text)
    blob = (" ".join(f"{r['title']} {r['tags']}" for r in records) if records else current).lower()
    return {
        "pyro": any(x in blob for x in [
            "사용후핵연료·파이로 투자", "사용후핵연료", "파이로프로세싱", "pyroprocessing",
            "spent nuclear fuel", "핵연료주기", "fuel cycle",
        ]),
        "cap": any(x in blob for x in ["전략투자 한도 압박", "2천억달러", "200 billion", "한도 초과"]),
        "supply": any(x in blob for x in ["가스터빈·hrsg 공급망", "두산에너빌리티", "비에이치아이", "hrsg"]),
        "funding": any(x in blob for x in ["송금절차", "45영업일", "첫 투자금", "송금 임박", "조기송금"]),
        "energy": any(x in blob for x in ["대미투자 첫사업", "에너지 패키지", "1천억달러", "1000억달러", "2천억달러", "2000억달러", "200 billion", "원전 최대 8기"]),
        "ercot": any(x in blob for x in ["474gw", "batch zero", "ercot 신청", "계통연계"]),
        "encinal": any(x in blob for x in ["encinal", "엔시날", "6.3gw", "1.4gw", "4.9gw"]),
        "nuclear": any(x in blob for x in ["원전", "ap1000", "apr1400", "project power", "westinghouse", "웨스팅하우스"]),
        "alaska": "알래스카 lng" in blob or "alaska lng" in blob,
    }


def _official_line(flags: dict[str, bool] | None = None) -> str:
    state = _load_state()
    if flags and (flags.get("alaska") or flags.get("energy")):
        states = state.get("event_states") or {}
        encinal_facts = {str(x) for x in ((states.get("encinal") or {}).get("facts") or [])}
        nuclear_facts = {str(x) for x in ((states.get("nuclear_build") or {}).get("facts") or [])}
        alaska_facts = {str(x) for x in ((states.get("alaska_lng") or {}).get("facts") or [])}
        if (
            "encinal_status:confirmed_first" in encinal_facts
            and "nuclear_framework_status:agreed" in nuclear_facts
            and "alaska_bilateral_status:review_started" in alaska_facts
        ):
            return "🏛 <b>한미 공동 팩트시트 확인 · Star 1호 확정 / Power 프레임워크 합의 / North 검토 착수</b>"
        package_facts = {str(x) for x in ((states.get("energy_package") or {}).get("facts") or [])}
        if "stage:발표실행" in alaska_facts or "stage:발표실행" in package_facts:
            return "🏛 <b>미국측 발표 확인 · 한국측 실제 집행확정 별도 관리</b>"
        if "stage:발표예정" in alaska_facts or "stage:발표예정" in package_facts:
            return "🏛 <b>미국측 발표 예정/확인 보도 · 한국측 집행확정 별도 관리</b>"
    status = (state.get("official_status") or {}).get("status")
    if status == "confirmed":
        return "🏛 <b>정부 공식단계 상승</b> · 최신 공식문서를 우선해 확정 상태를 갱신합니다."
    if status == "unconfirmed":
        return "🏛 <b>정부 공식상태: 미확정</b> · 첫 투자금·원전 세부·수익배분은 공식 확정 전입니다."
    return "🏛 <b>정부 공식확정 여부 별도 관리</b>"


def _current_state_block(flags: dict[str, bool]) -> list[str]:
    if not flags.get("nuclear"):
        return []

    state = _load_state()
    states = state.get("event_states") or {}
    nuclear = (states.get("nuclear_build") or {})
    facts = {str(x) for x in (nuclear.get("facts") or [])}
    stake_facts = {str(x) for x in ((states.get("westinghouse_stake") or {}).get("facts") or [])}

    def value(prefix: str) -> str:
        for fact in facts:
            if fact.startswith(prefix):
                return fact.split(":", 1)[1]
        return "미확인"

    total = value("nuclear_total_units:")
    ap1000 = value("ap1000_units:")
    apr1400 = value("apr1400_units:")

    if "nuclear_framework_status:agreed" in facts:
        lines = [
            "<b>📌 원전 공식 기준</b>",
            f"• 한미 프레임워크: <b>전체 {html.escape(total)}기 = AP1000 {html.escape(ap1000)}기 + APR1400 {html.escape(apr1400)}기</b> · 최대 1,200억달러",
        ]
        if "nuclear_counterparty_confirmation:official" in facts:
            lines.append("• <b>Westinghouse·Cameco 측 공식 확인</b>까지 완료 · 단순 언론보도 단계 아님")
        if (
            "nuclear_construction_cost_usd_b:100" in facts
            and "nuclear_contingency_usd_b:20" in facts
        ):
            lines.append("• 재원 분해: <b>최대 1,200억달러 = 건설비 1,000억달러 + 예비비 200억달러</b> · 서로 다른 금액 역할로 별도 추적")
        if "nuclear_upfront_payment_usd_b:10" in facts:
            if "nuclear_upfront_payment_status:executed" in facts:
                lines.append("• 선지급: <b>최대 100억달러 실제 집행 확인</b> · 수취주체·실제 발주·장주기 품목 PO를 후속 추적")
            else:
                lines.append("• 선지급: <b>연말까지 최대 100억달러</b> 방안은 상업적 합리성 검토·국회보고 등 국내법 요건을 전제로 한 협의 단계 · 아직 실제 집행 아님")
        if "nuclear_longlead_order_status:ordered" in facts:
            lines.append("• 장주기 품목: <b>구매주문·발주 단계 상승 확인</b> · 원자로용기·증기발생기·원자로냉각재펌프 등 실제 공급사·금액·납기를 추적")
        if "nuclear_framework_binding:nonbinding" in facts or "nuclear_definitive_agreement_status:pending" in facts:
            lines.append("• 법적 단계: <b>비구속 프레임워크</b> · 최종계약·특정부지·규제승인·금융조달은 아직 후속 조건")
        if "nuclear_initial_ap1000_units:2" in facts:
            lines.append("• 실행 순서: <b>AP1000 2기부터 시작</b> · 연방정부 부지는 방향만 확인됐고 개별 부지는 아직 미확정")
        if "nuclear_settlement_waiver_status:contemplated" in facts:
            lines.append("• APR1400: <b>2025 Westinghouse-KEPCO-KHNP 타협협정의 일회성 예외를 적용하는 구조</b> · 예외계약 자체는 아직 미체결")
        if "nuclear_apr1400_wh_value_per_unit_usd_b:2" in facts:
            lines.append("• Westinghouse 예상 가치: <b>APR1400 1기당 약 20억달러</b> · IP·엔지니어링/조달·하도급·장기 핵연료 가공을 합친 예상가치이며 현재 인식매출 아님")
        if "nuclear_korean_ap1000_supply_chain:included" in facts:
            lines.append("• AP1000 6기에도 <b>한국 시공·기자재 기업 참여 방향</b>이 공식 문서에 포함 · 개별 공급사 PO·수주금액은 아직 미확정")
        stake_range = next(
            (x.split(":", 1)[1] for x in stake_facts if x.startswith("stake_range_percent:")),
            None,
        )
        if stake_range:
            if "equity_closing_status:completed" in stake_facts:
                lines.append(f"• Westinghouse 지분: <b>{html.escape(stake_range)}% 인수 종결 확인</b> · 실제 납입금액·지분가치·의결권을 후속 추적")
            else:
                lines.append(f"• Westinghouse 지분: <b>{html.escape(stake_range)}% 잠재 지분투자</b> · 최종계약·실사·회사승인·규제승인 전이므로 아직 인수 완료 아님")
        return lines

    official = "미확정" if "official_status:unconfirmed" in facts else (
        "공식확정" if "official_status:confirmed" in facts else "확인 중"
    )
    return [
        "<b>📌 현재 기준</b>",
        f"• 원전 구성: 전체 {html.escape(total)}기 · AP1000 {html.escape(ap1000)}기 · APR1400 {html.escape(apr1400)}기",
        f"• 정부 공식상태: <b>{official}</b>",
    ]


def _mandatory_project_block() -> list[str]:
    return [
        "<b>💰 대미투자 프로젝트 기준 사업비</b>",
        "",
        "🔥 <b>엔시날 가스복합발전</b>",
        "• 6.3GW · Reuters·이데일리 등 보도 기준 <b>223억달러 ≈ 29조9,275억원</b>",
        "• 산업통상부 9월 9일 설명자료가 인용한 한겨레 보도에는 <b>233억달러 ≈ 31조2,695억원</b>",
        "• <b>223억달러 ↔ 233억달러는 언론 보도 간 불일치이며 정부 확정액이 아님</b>",
        "└ GW당 단순환산: 223억달러 기준 <b>35.40억달러 ≈ 4조7,504억원</b> / 233억달러 기준 <b>36.98억달러 ≈ 4조9,634억원</b>",
        "",
        "⚛️ <b>미국 대형원전</b>",
        "• 최대 8기 · 기존 보도상 <b>1,200억달러 ≈ 161조448억원</b>",
        "└ 기당 <b>150억달러 ≈ 20조1,306억원</b>",
        "",
        "🧊 <b>알래스카 LNG</b>",
        "• 한국 협상 보도 기준 <b>670억달러 ≈ 89조9,167억원</b>",
        "",
        "📦 <b>3개 프로젝트 보도상 총사업비 단순합</b>",
        "• 223억달러+1,200억달러+670억달러 = <b>2,093억달러 ≈ 280조8,890억원</b>",
        "",
        "🟧 <b>WSJ 2026-09-10 에너지 패키지 신호</b>",
        "• 원전 최대 8기+텍사스 가스발전 포함 <b>1,000억달러 초과 ≈ 134조2,040억원 초과</b>",
        "• 이달 초기 집행 <b>20억달러 초과 ≈ 2조6,841억원 초과</b> 가능성 보도",
        "• 기존 별도 보도상 첫 송금 <b>22억달러+α ≈ 2조9,525억원+α</b>도 병행 추적",
        "• 전략투자 실제 납입 한도: <b>총 2,000억달러 ≈ 268조4,080억원 / 연 200억달러 ≈ 26조8,408억원</b>",
    ]


def _context_numbers(flags: dict[str, bool], records: list[dict]) -> list[str]:
    lines: list[str] = []
    titles = " ".join(r["title"].lower() for r in records)
    if flags["pyro"]:
        lines += [
            "• <b>신규 사업축</b>: 사용후핵연료 파이로프로세싱 투자 제안 보도 · 기존 원전 건설과 별도 추적",
            "• <b>전략투자 한도</b>: 총 2,000억달러 ≈ 268조4,080억원 · 연 200억달러 ≈ 26조8,408억원",
            "• 후보사업 총사업비 단순합이 2,000억달러를 넘는 것과 <b>실제 전략투자 집행액이 한도를 넘는 것은 다름</b>",
        ]
    if flags["supply"] or flags["encinal"]:
        lines.append("• Encinal <b>6.3GW = 1단계 1.4GW → 후속 4.9GW</b> · 가스터빈·HRSG 제조사 미확정")
    if "두산에너빌리티" in titles:
        lines.append("• 두산 기존 미국 계약 <b>380MW급 7기</b> · 2029년 5월부터 순차 공급 · Encinal과 별개")
    if "비에이치아이" in titles:
        lines.append("• 비에이치아이 HRSG <b>8~10기·4,000억~5,000억원</b>은 증권사 추정 · 확정 수주 아님")
    if flags["funding"]:
        facts, amount, date = _funding_state_values()
        if "stage:송금집행" in facts:
            detail = amount or "첫 투자금"
            when = date or "집행일 확인"
            lines.append(f"• 실제 첫 송금: <b>{detail}</b> · <b>{when}</b> 집행 확인 · 후속 자금은 사업 진척도에 따른 자금요청 방식")
        lines.append("• 2025-11-14 MOU 원칙: 미국의 투자처 선정 통지 후 <b>최소 45영업일 경과 뒤 납입</b> · 이번 실제 송금과 연결되는 선정 통지일을 별도 확인")
    if flags["ercot"]:
        lines.append("• ERCOT <b>474GW+</b>는 계통연계 요청량 · 승인·전원 인가·실제 가동과 구분")
    return lines[:5]


def _official_project_status_block() -> list[str]:
    return [
        "<b>🏛 한미 공동 팩트시트 공식 단계</b>",
        "• <b>Project Star</b>: 텍사스 엔시날 가스복합화력 <b>제1호 전략투자 공식 추진</b> · 총사업비 223억달러 · 6,472MW · 2029년 1단계 상업운전 · 2032년 전체 가동 목표",
        "• <b>Project Power</b>: 미국 대형원전 <b>8기 프레임워크 합의</b> · AP1000 6기 + APR1400 2기 · 최대 1,200억달러",
        "• <b>Project North</b>: 알래스카 LNG는 <b>투자 확정이 아니라 검토 착수</b> · 상업적 합리성 및 국내법 요건 충족 시 추진 여부 결정",
        "• 따라서 트럼프의 알래스카 투자 발표와 <b>한미 공동문서의 확정 수준은 구분</b>해서 추적",
        '<b>공식 원문</b> · <a href="https://www.korea.kr/briefing/pressReleaseView.do?newsId=156783865">산업통상부·정책브리핑 2026-10-01</a>',
    ]


def _alaska_kumkang_context() -> list[str]:
    state = _load_state()
    states = state.get("event_states") or {}
    alaska = states.get("alaska_lng") or {}
    package = states.get("energy_package") or {}
    facts = {str(x) for x in (alaska.get("facts") or [])}
    package_facts = {str(x) for x in (package.get("facts") or [])}
    announced = "stage:발표실행" in facts or "stage:발표실행" in package_facts
    bilateral_review = "alaska_bilateral_status:review_started" in facts
    if bilateral_review:
        status_lines = [
            "<b>🧊 알래스카 LNG 공식 단계</b>",
            "• 한미 공동 팩트시트: <b>Project North는 검토 착수</b> 단계이며 투자 확정이 아님",
            "• 추진 조건: <b>Glenfarne FID → 한국의 상업성 심사·국내법 절차 → 한국 투자확정 → 실제 지급</b>",
            "• 한국 정부의 상업성 심사는 별도 단계. 백악관의 540억달러 주장을 한국 투자 확정으로 보지 않음",
            "• 미 연방 인허가는 2025년 12월 완료. <b>FID·금융종결·실제 착공은 별개</b>",
        ]
    elif announced:
        status_lines = [
            "<b>🧊 9월 30일 미국측 발표 확인</b>",
            "• Reuters 2026-09-30: 트럼프가 한국의 <b>2,000억달러 미국 인프라·에너지 투자계획</b>을 공개했고 <b>알래스카 LNG 540억달러·대형원전 8기·텍사스 6GW 발전시설·807마일 가스관</b>을 포함한다고 보도",
            "• <b>미국측 발표 ≠ 한국의 즉시 집행 확정</b>: 한국측 실제 자금집행·사업성 검토·투자구조·FID·금융종결은 별도 확인",
        ]
    else:
        status_lines = [
            "<b>🧊 9월 30일 발표 예정/백악관 확인 보도</b>",
            "• Reuters·Bloomberg: 한국 대미투자 첫 사업군에 <b>알래스카 LNG 540억달러</b>가 포함될 수 있다고 보도",
            "• 한국 정부 9월22일 국회 보고 기준 알래스카 LNG는 <b>추후 협의 과제</b>였으므로 미국측 발표와 한국측 실제 집행을 분리 확인",
        ]
    if "alaska_taiwan_term_reported_years:20" in facts:
        status_lines.append("• 미국 발표: <b>대만 30%·20년 구매</b> 주장 · 대만 측 구속력 있는 장기구매계약 미확인")
    if "alaska_taiwan_us_investment_claim_usd_b:4.4" in facts:
        status_lines.append("• 미국 발표: <b>대만 44억달러 추가 출자</b> 주장 · 대만 승인·실제 납입 미확인")
    tax_request_official = "alaska_tax_relief_request_status:official_confirmed" in facts
    tax_request_reported = "alaska_tax_relief_request_status:reported" in facts
    if tax_request_official or tax_request_reported:
        request_label = "한국 정부 공식 문서로 확인" if tax_request_official else "10월15일 매일경제 단독 보도"
        status_lines.append(
            f"• 재산세 감면 요청: <b>{request_label}</b> · 미국 측 감면 승인 또는 한국 투자 확정이 아님"
        )
        if "alaska_tax_2033_liability_estimate_usd_m:740" in facts:
            status_lines.append(
                "• 재산세 부담: <b>2033년 연 최대 약 1조원(기사 추산)</b> · 전액 면제·대체세금·실제 절감액은 별도 확인"
            )
        status_lines.append(
            "• 알래스카 주: <b>기존 평가액 기준 2% 재산세</b> · 2026년 7월 HB 381 협의안 부결, "
            "8월 감면법 재추진도 의회 문턱을 넘지 못함 · 법안 발의/하원 통과와 실제 법률 성립 구분"
        )
        if "alaska_tax_law_status:enacted" in facts:
            status_lines.append("• 감면법: <b>주정부·주의회 근거로 법률 성립 확인</b> · 발효 전은 현재 비용 절감으로 계산하지 않음")
        if "alaska_tax_relief_status:effective" in facts:
            status_lines.append("• 실제 적용: <b>감면 법률 발효 확인</b> · 새 대체세율·적용시점·총절감액 후속 검증")
        status_lines.append(
            '• 세제 근거: <a href="https://m.mk.co.kr/news/economy/12177076">매일경제 단독</a> · '
            '<a href="https://gov.alaska.gov/governor-dunleavy-introduces-legislation-to-advance-alaska-lng-project-with-alternative-tax-structure/">알래스카 주지사 세법안</a> · '
            '<a href="https://www.akleg.gov/basis/Bill/Detail/34?Root=HB+381">HB 381 주의회 기록</a>'
        )
    return status_lines + [
        "• 한국 대미투자 약속: <b>전략투자 2,000억달러 + 조선협력 1,500억달러 = 총 3,500억달러</b>",
        "",
        "<b>🇰🇷 금강공업 강관 후보 추적</b>",
        "• 2026-09-28 데이터투자: API 5L <b>5L-0864</b> · HFW·PSL1 기준 최대 <b>X70</b> 인증범위 확인",
        "• <b>Alaska LNG 공급계약·벤더 승인·수주 확정은 아님</b> · 현재는 규격 연관성 기반 후보 단계",
        "• 금강공업 공식 공개 생산범위 <b>1/2~8인치 HFW</b> ↔ Phase One 주배관 <b>42인치·약 70만톤 API 5L X70</b>",
        "• Glenfarne 공식: Corinth Pipeworks+Europipe가 강관 약 <b>2/3 예비 공급</b> · POSCO International은 강관용 강재 일부 공급",
        "• 공개 API 인증서 표시 유효기간은 <b>2026-06-02까지</b> · 최신 API Active 상태 재확인 필요",
        "• 승격 조건: <b>API Active + vendor approval/공급계약 + 물량·규격·납기</b> 또는 32~42인치 대구경 생산·협력 구조 공식 확인",
        '• 근거: <a href="https://m.datatooza.com/article/202609281204524261e80ea65769_80">데이터투자</a> · <a href="https://www.kumkangkind.com/eng/company/network_eonyang.asp">금강공업 언양공장</a> · <a href="https://glenfarnegroup.com/glenfarne-announces-major-phase-one-alaska-lng-milestones-with-construction-line-pipe-supply-and-in-state-gas-agreements/">Glenfarne</a>',
    ]


def _next_checks(flags: dict[str, bool]) -> list[str]:
    checks: list[str] = []
    if flags["pyro"]:
        checks += [
            "미국 제안 주체·투자액·부지·처리규모",
            "한국 투자주체·2,000억달러 한도 내 배분 또는 별도 민간자금 여부",
            "한미 원자력협정·미국 동의·비확산·인허가 조건",
            "실증→상용 일정·본계약·국내기업 실명 참여",
        ]
    if flags["supply"] or flags["encinal"]:
        checks += ["제조사 실명·구매주문(PO)·실제 기수·납기", "AI 고객 실명·PPA·4.9GW 후속 승인"]
    if flags["funding"]:
        facts, amount, date = _funding_state_values()
        if "stage:송금집행" in facts:
            checks += [
                "첫 송금 수취 SPV·실제 사용처·자재/설비 발주내역",
                "후속 자금요청(capital call) 규모·시점·2·3단계 집행 일정",
                "투자처 선정 통지일과 MOU 최소 45영업일 경과 요건의 실제 적용 경로",
            ]
        else:
            checks += ["사업 선정일·한국 통보일·자금요청·실제 송금일/금액"]
    if flags["nuclear"] and not flags["pyro"]:
        checks += [
            "한미·Westinghouse·KEPCO·KHNP 최종계약 서명과 2025 타협협정 일회성 예외계약 체결",
            "연말 최대 100억달러 선지급의 실제 자금요청·지급일·수취주체와 장주기 품목 구매주문(PO)·공급사·납기",
            "첫 AP1000 2기 개별 부지·EPC 계약·장납기 기자재 구매주문(PO)",
            "AP1000 한국 시공·기자재 업체 실명 수주·물량·납기",
            "Westinghouse 5~10% 지분투자 최종계약·실사·규제승인·종결",
        ]
    if flags["ercot"]:
        checks += ["계통연계 승인·전원 인가·실제 가동"]
    if flags["alaska"]:
        checks += [
            "재산세 감면 요청의 한국 공식 확인·알래스카 주의회 법안 처리·법률 발효·대체세율·실제 비용절감",
            "한국 정부 상업성 심사·투자 승인·실제 송금 및 백악관 주장과의 차이",
            "대만 CPC·Glenfarne 30%·20년 구매 본계약과 44억달러 출자 승인·납입",
            "Glenfarne 1단계 내수 가스관·2단계 LNG 수출기지 각각의 FID·금융종결·실제 착공",
            "POSCO International LNG 구매 본계약·강재 공급 실수주·납기",
            "금강공업 API Active·공급계약·대구경 생산/협력 여부",
        ]
    out: list[str] = []
    for item in checks:
        if item not in out:
            out.append(item)
    return out[:4]


def _alaska_cost_risk_context() -> list[str]:
    return [
        "<b>알래스카 LNG 사업비 위험·확정 상태</b>",
        "• 기존 개발사 추정: <b>445억~545억달러</b> · 초기 5등급 오차 상한 +100% 적용 시 <b>890억~1,090억달러</b>는 단순 위험 시나리오. 실제 확정 증액이 아님",
        "• 실물 병목: 약 1,300km 가스관·가스 처리·액화시설, 정밀설계(FEED)·원가 검증·장기 구매계약·금융종결이 선행돼야 투자 실행",
        "• 한국 투자: <b>상업적 합리성·국내법 검토 단계</b>. 미국의 540억달러 투자 주장은 한국의 납입 확정이 아님",
        "• 재산세: 2033년 연 최대 7억4,000만달러 부담 추정·감면 요청 보도와 법률 발효는 별개. 세금 절감도 실제 확정 현금흐름이 아님",
        '<b>근거</b> · <a href="https://lba.akleg.gov/wp-content/uploads/Key-Issues_Legislative-Policy-Options-for-Alaska-LNG-GaffneyCline-FINAL-COPY-issued-December-2025.pdf">알래스카 주의회 GaffneyCline 보고서</a> · <a href="https://www.reuters.com/world/asia-pacific/alaska-lng-could-cost-more-than-double-gulf-coast-rivals-raising-questions-over-2026-10-01/">Reuters 기존 사업비</a>',
    ]


def _compact_generic(text: str, core, lookup_time: str) -> str | None:
    article_re = re.compile(
        r"(?P<title><b>\d+\.\s+.*?</b>)\n"
        r"(?P<class>• 🟧 <b>구분:\s*(?P<tags>.*?)</b>)\n"
        r"• 의미:\s*(?P<meaning>.*?)\n"
        r"• 출처:\s*<a href=\"(?P<link>[^\"]+)\">(?P<source>.*?)</a>",
        re.S,
    )
    matches = list(article_re.finditer(text))
    if not matches:
        return None

    records: list[dict] = []
    for m in matches[:5]:
        records.append({
            "title": _clean(m.group("title")),
            "tags": _clean(m.group("tags")),
            "link": m.group("link"),
            "source": _clean(m.group("source")),
        })

    flags = _aggregate_flags(records, text)
    is_followup = any("대미투자 후속 자금" in r["title"] for r in records)
    is_nuclear_timing = any("대미 원전 투자 일정 변경" in r["title"] for r in records)
    if is_followup or is_nuclear_timing:
        title = "🇺🇸 대미투자 | 추가 송금·원전 일정 변화" if is_followup and is_nuclear_timing else ("🇺🇸 대미투자 | 추가 송금" if is_followup else "🇺🇸 대미투자 | 원전 투자 일정")
    elif flags["pyro"]:
        title = "🇺🇸 대미투자 | 사용후핵연료·파이로 신규 제안"
    elif flags["supply"] and flags["funding"]:
        title = "🇺🇸 대미투자 | 공급망·송금 변화"
    elif flags["supply"]:
        title = "🇺🇸 대미투자 | 가스터빈·HRSG 공급망"
    elif flags["funding"]:
        title = "🇺🇸 대미투자 | 송금·45영업일"
    elif flags["energy"]:
        title = "🇺🇸 대미투자 | 첫사업·에너지 패키지"
    elif flags["ercot"]:
        title = "🇺🇸 대미투자 | 텍사스 AI 전력"
    else:
        first = text.splitlines()[0] if text.splitlines() else "🇺🇸 대미투자 | 중요 변화"
        title = _clean(first).replace(" | 중요 업데이트", "").replace(" | 최상위 중요 업데이트", "")

    official_line = _official_line(flags)
    if is_followup or is_nuclear_timing:
        official_line = "🏛 <b>요청·검토 보도와 정부 의결·실제 송금을 별도 관리</b>"
    parts = [f"<b>{title}</b>", "", official_line, "", "<b>🟧 이번 신규 변화</b>"]
    for idx, r in enumerate(records, 1):
        timestamp = _source_time(core, r["title"], r["source"], r["link"], lookup_time)
        title_text = re.sub(r"^\d+\.\s*", "", r["title"])
        parts += [
            f'<b>{idx}. <a href="{html.escape(r["link"], quote=True)}">{html.escape(title_text)}</a></b>',
            f"• 판정: {_short_judgment(r['title'], r['tags'])}",
            f"• {html.escape(r['source'])} · {timestamp}",
            "",
        ]

    context = _context_numbers(flags, records)
    if is_followup:
        state = _load_state()
        bucket = ((state.get("event_states") or {}).get("funding_followup") or {})
        facts = set(bucket.get("facts") or [])
        if "followup_funding:2026:star:2:76:request_reported" in facts:
            context.insert(0, "• 정정: 앞선 76억달러 관련 '송금집행' 표기는 요청·검토 보도를 잘못 분류한 것. 기존 실제 24억달러는 유지하며 추가 76억달러를 전액 집행할 때만 누적 100억달러.")
        if "followup_request_date_reported:2026-10-15" in facts and "followup_due_date_et_reported:2026-12-22" in facts:
            context.insert(1, '• 12월 8일 정부 브리핑 보도: 미국의 요청일 10월 15일, 납입 기한 12월 22일(미 동부시간) · <a href="https://www.khan.co.kr/article/202612081600001/amp">경향신문</a>')
        if "followup_funding:2026:star:2:76:request_reported" in facts:
            context.insert(2, '• 교차 출처: <a href="https://www.hankyung.com/article/2026120752321">한국경제</a> · <a href="https://biz.heraldcorp.com/article/10962462?sec=002">헤럴드경제</a> · 정부 의결·실제 2차 송금은 별도 확인')
    if context:
        parts += ["<b>📌 이번 변화 핵심</b>"] + context + [""]

    if flags["energy"] or flags["alaska"]:
        parts += _official_project_status_block() + [""]
    cost_alert = flags["alaska"] and any(
        x in " ".join(r["title"] for r in records).lower()
        for x in ("5등급", "5 등급", "초기 비용 추정", "오차 최대", "사업비 2배")
    )
    if cost_alert:
        parts += _alaska_cost_risk_context() + [""]
    elif flags["alaska"]:
        parts += _alaska_kumkang_context() + [""]

    baseline = _current_state_block(flags)
    if baseline:
        parts += baseline + [""]

    checks = _next_checks(flags)
    if is_followup or is_nuclear_timing:
        new_checks = []
        if is_followup:
            new_checks += ["미국 후속 자금요청 금액·기한 변경, 한국 운영위원회 실제 의결", "추가 송금 실제 완료일·수취 SPV·사용처 및 가스터빈·증기터빈·EPC 실제 발주"]
        if is_nuclear_timing:
            new_checks += ["원전 선지급 일정의 정부 공식 정정·국내법 절차·자금요청·실제 지급"]
        checks = list(dict.fromkeys(new_checks + checks))[:4]
    if cost_alert:
        checks = [
            "Glenfarne·정밀설계(FEED) 완성 뒤 세부 공사비 공식 재산정과 기존 445억~545억달러 대비 증감",
            "알래스카 주의회 세법·재산세 감면 실제 발효 및 감면 후 사업 수익성",
            "LNG 최종 장기구매계약·금융종결·1단계와 2단계 FID·실제 착공",
            "한국 상업성 심사 완료·투자승인 여부·실제 투자금과 민간자금 분담",
        ]
    if checks:
        parts += ["<b>다음 확인</b>"] + [f"• {html.escape(x)}" for x in checks] + [""]

    if flags["pyro"]:
        parts += [
            '<b>공식 기준</b> · <a href="https://www.motir.go.kr/kor/article/ATCL3f49a5a8c/171196/view">전략투자 MOU: 총 2,000억달러·연 200억달러</a> · <a href="https://www.motir.go.kr/kor/article/ATCLe0854704d/172177/view">산업통상부: 전략적 투자가 2,000억달러를 초과한다는 것은 사실이 아님</a>',
            "",
        ]
    elif flags["funding"] or flags["energy"] or flags["alaska"]:
        parts += [
            '<b>공식 기준</b> · <a href="https://www.korea.kr/briefing/pressReleaseView.do?newsId=156783865">한미 전략투자 공동 팩트시트</a> · <a href="https://www.cameco.com/media/news/cameco-acknowledges-united-states-and-republic-of-korea-announcement-of-framework-for">Cameco 공식</a> · <a href="https://info.westinghousenuclear.com/news/u.s.-korea-framework-advances-deployment-of-westinghouse-nuclear-technology-in-the-united-states">Westinghouse/Brookfield 공식</a>',
            "",
        ]
    if flags["supply"]:
        parts += [
            '<b>공급망 원천</b> · <a href="https://www.doosanenerbility.com/kr/about/news_board_view?id=21000800&page=0&pageSize=9">두산 미국 가스터빈 7기 공식</a>',
            "",
        ]

    if lookup_time:
        parts.append(f"조회 {lookup_time} · 새 변화 중심 · 핵심 사업비 블록은 고정 표시")

    return "\n".join(parts).strip() + "\n"


def _compact_energy_package(text: str, lookup_time: str) -> str | None:
    if "대미투자 첫사업·에너지 패키지" not in text:
        return None
    flags = _aggregate_flags([], text)
    parts = [
        "<b>🇺🇸 대미투자 | 첫사업·에너지 패키지</b>",
        "",
        _official_line(flags),
        "",
        "<b>🟧 공식 단계</b>",
        "• Project Star: <b>텍사스 엔시날 제1호 공식 추진</b> · 223억달러 · 6,472MW",
        "• Project Power: <b>원전 8기 프레임워크 합의</b> · AP1000 6기 + APR1400 2기 · 최대 1,200억달러",
        "• Project North: <b>알래스카 LNG 검토 착수</b> · 상업적 합리성·국내법 요건 충족 시 추진 여부 결정",
        "",
    ]
    baseline = _current_state_block(flags)
    if baseline:
        parts += baseline + [""]
    parts += [
        "<b>다음 확인</b>",
        "• 정부 공식 첫 사업 선정·투자금·지분·수익배분",
        "• 원전 부지·노형·기수·발주주체",
        "• 실제 선정 통지일·자금요청·송금일/금액",
        "",
        '<b>출처</b> · <a href="https://www.korea.kr/briefing/pressReleaseView.do?newsId=156783865">산업통상부·정책브리핑 공동 팩트시트</a> · <a href="https://www.reuters.com/legal/government/trump-expected-announce-54-billion-south-korea-investment-alaska-lng-sources-say-2026-09-30/">Reuters</a>',
    ]
    if lookup_time:
        parts += ["", f"조회 {lookup_time} · 새 변화 중심 · 핵심 사업비 블록은 고정 표시"]
    return "\n".join(parts).strip() + "\n"


def _visible_len(text: str) -> int:
    return len(_clean(text.replace("\n", " ")))


# Only newly accepted facts are rendered. Historical monitoring and
# evidence remain in the existing state/journal, not in every message.
_DELTA_MARKER = "신규 변화만 표시"
_COMPACT_LABELS = {
    "funding_followup": "추가 송금",
    "funding_execution": "자금 집행",
    "nuclear_funding_timing": "원전 투자 일정",
    "nuclear_build": "원전(Project Power·프레임워크)",
    "westinghouse_stake": "웨스팅하우스 지분",
    "encinal": "텍사스 엔시날(Project Star)",
    "encinal_detail": "텍사스 엔시날 | 국내 발주·사업 진척",
    "encinal_pm": "텍사스 엔시날 | 국내 수주·남부발전 참여",
    "samsung_texas_expansion": "삼성전자 | 텍사스 자체 투자 확대",
    "alaska_lng": "알래스카 LNG(Project North)",
    "ercot_large_load": "텍사스 전력망",
    "power_equipment_supply": "발전 기자재·대체전원",
    "nuclear_fuel_cycle_pyro": "사용후핵연료·파이로",
    "us_trade_surplus": "대미 무역흑자",
    "return_safeguard": "수익배분·투자금 회수",
    "energy_package": "전략투자 사업",
    "texas_ai_power": "텍사스 AI 전력",
    "semiconductor_investment": "반도체 대미투자",
    "legacy_funding_official": "정부 자금 관련 입장",
    "legacy_funding_media": "자금 관련 보도",
}


def _compact_event_label(event: dict) -> str:
    family = str(event.get("family") or "")
    title = str(event.get("title") or "")
    return _COMPACT_LABELS.get(family) or re.sub(r"^\[상태 변화\]\s*", "", title.split(" — ", 1)[0]).strip() or "사업 변화"


def _delta_next(family: str) -> str:
    checks = {
        "funding_followup": "운영위원회 의결·실제 추가 납입·수취 주체·사용처",
        "funding_execution": "실제 납입일·금액·수취 주체·후속 요청",
        "nuclear_funding_timing": "공식 수정 일정·국내법 절차·실제 지급",
        "nuclear_build": "개별 부지·최종계약·인허가·기자재 발주",
        "westinghouse_stake": "최종계약·실사·규제승인·거래종결",
        "encinal": "계약 상대·기자재 발주·전력구매계약·착공",
        "encinal_detail": "국내 공급사·계약금액·물량·납기·EPC 본계약·중소 기자재 설명회/직접 발주·인허가·전력구매계약",
        "encinal_pm": "영상회의 결과·PM 선정/실제 파견·확정 발주 및 업체별 금액·납기",
        "samsung_texas_expansion": "공장별 투자 집행·착공·장비 발주·양산·고객 계약",
        "alaska_lng": "법률·최종투자결정·금융종결·한국 투자 승인",
        "ercot_large_load": "계통 승인·전원 인가·실제 가동",
        "power_equipment_supply": "제조사·확정 발주·물량·납기",
        "nuclear_fuel_cycle_pyro": "법적 승인·투자 주체·사업 계약",
        "us_trade_surplus": "공식 무역통계·후속 정책 변경",
        "return_safeguard": "실제 계약·원금회수·손실분담 조건",
        "energy_package": "사업별 의결·자금집행·계약",
        "texas_ai_power": "전력계약·허가·실제 가동",
        "semiconductor_investment": "투자 확정·설비 발주·양산",
    }
    return checks.get(family, "후속 공식자료·계약·실제 집행")


def _followup_compact_context(event: dict, state: dict) -> list[str]:
    changes = set(event.get("delta") or [])
    states = state.get("event_states") or {}
    first = set((states.get("funding_execution") or {}).get("facts") or [])
    followup = set((states.get("funding_followup") or {}).get("facts") or [])
    entries = []
    for fact in changes:
        parts = fact.split(":")
        if len(parts) == 6 and parts[:4] == ["followup_funding", "2026", "star", "2"]:
            entries.append(parts)
    # No historical amount repeated for unrelated tranches or projects.
    if not entries and not changes.intersection({"followup_request_date_reported:2026-10-15", "followup_due_date_et_reported:2026-12-22"}):
        return []
    lines = []
    if entries and "stage:송금집행" in first and "funding_amount_usd:24억" in first:
        amounts = {x[4] for x in entries}
        if len(amounts) == 1:
            try:
                amount = next(iter(amounts))
                stages = {x[5] for x in entries}
                total = format(Decimal(amount) + Decimal("24"), "f")
                if "executed_official" in stages:
                    lines.append(f"• 1차 24억달러 + 이번 실제 집행액 = 누적 {total}억달러.")
                elif not stages.intersection({"unconfirmed_official", "unconfirmed_reported"}):
                    lines.append(f"• 기존 1차 실제 송금 24억달러(한국시간 10월 1일), 이번 전액 납입 시 누적 {total}억달러.")
            except InvalidOperation:
                pass
    # Previously confirmed request/deadline are short context, not new facts.
    # These dated slots are tied to the verified 2026 second Star call.
    if any(x[4] == "76" for x in entries):
        date_bits = []
        for fact, label in (
            ("followup_request_date_reported:2026-10-15", "요청일 10월 15일"),
            ("followup_due_date_et_reported:2026-12-22", "미 동부시간 납입기한 12월 22일"),
        ):
            if fact in followup and fact not in changes:
                date_bits.append(label)
        if date_bits:
            lines.append("• " + " · ".join(date_bits) + " (12월 8일 정부 브리핑 보도).")
    return lines


# Group only the accepted delta. Keep the exact facts/links in the manifest.
_ENCINAL_DETAIL_GROUPS = (
    ("국내 기업 참여", ("transformer_order", "vendor", "vendor_scope", "participation", "additional_supply", "local_candidates")),
    ("자금 사용·집행 일정", ("first_use", "first_use_until", "second_use", "second_use_items", "receiver")),
    ("사업·계약 진행", ("preparation", "slot_land", "epc", "contract_target")),
    ("단계별 착공·가동 목표", ("phase",)),
    ("집행 배경·관리", ("risk:procurement", "risk:credit_customer", "monitoring")),
)


def _detail_group(change: dict) -> tuple[int, int, str]:
    fact = str(change.get("fact") or "").removeprefix("encinal_detail_")
    for i, (_, prefixes) in enumerate(_ENCINAL_DETAIL_GROUPS):
        for j, prefix in enumerate(prefixes):
            if fact == prefix or fact.startswith(prefix + ":"):
                return i, j, fact
    return len(_ENCINAL_DETAIL_GROUPS), 0, fact


def _encinal_grouped_lines(display: list[dict]) -> list[str]:
    ordered = sorted(display, key=_detail_group)
    parts = []
    current = -1
    rendered = []
    for change in ordered:
        group, _, _ = _detail_group(change)
        if group != current:
            current = group
            name = _ENCINAL_DETAIL_GROUPS[group][0] if group < len(_ENCINAL_DETAIL_GROUPS) else "기타 신규 변화"
            parts += ["", "<b>■ " + html.escape(name) + "</b>"]
        label = re.sub(r"[ \t]+", " ", str(change.get("label") or "")).strip()
        before = re.sub(r"[ \t]+", " ", str(change.get("previous") or "")).strip()
        if not label:
            raise RuntimeError("empty accepted Encinal fact")
        # Strip redundant trailing report attribution only. Preserve
        # qualification on contracts, dates, approval and actual orders.
        if label.endswith("(보도)"):
            label = label[:-4].rstrip()
        if before.endswith("(보도)"):
            before = before[:-4].rstrip()
        parts.append("• " + html.escape(f"{before} → {label}" if before and before != label else label))
        rendered.append(change["fact"])
    if set(rendered) != {x["fact"] for x in display} or len(rendered) != len(display):
        raise RuntimeError("Encinal grouping omitted accepted facts")
    return parts


def _compact_delta(events: list[dict], state: dict, lookup_time: str) -> str:
    if not events:
        raise RuntimeError("missing investment delta manifest")
    labels = [_compact_event_label(event) for event in events]
    heading = labels[0] if len(events) == 1 else f"중요 변화 {len(events)}건"
    parts = [f"<b>대미투자 | {html.escape(heading)}</b>", ""]
    for index, event in enumerate(events, 1):
        family = str(event.get("family") or "")
        facts = list(event.get("delta") or [])
        display = list(event.get("display") or [])
        if not facts or len(facts) != len(set(facts)) or len(display) != len(facts) or {x.get("fact") for x in display} != set(facts):
            raise RuntimeError("incomplete investment delta; refuse to mark undisplayed facts sent")
        if len(events) > 1:
            parts.append(f"<b>{index}. {html.escape(labels[index-1])}</b>")
        links = {}
        if family == "encinal_detail":
            direct = any(
                urllib.parse.urlparse(str(ref.get("link") or "")).hostname in {"korea.kr", "www.korea.kr", "m.korea.kr", "www.mofe.go.kr", "mofe.go.kr", "www.moef.go.kr", "moef.go.kr", "www.motir.go.kr", "motir.go.kr"}
                for change in display for ref in (change.get("sources") or [])
            )
            parts.append("정부·언론 근거별 단계 구분" if direct else "언론 보도 기준 · 기업/정부 공식 확인 전")
            parts += _encinal_grouped_lines(display)
        if family == "encinal_pm":
            parts += ["정부·당사자 확인 전 선행 신호는 계약·파견 완료와 분리", "", "<b>■ 국내 기업 참여·수주 목표</b>"]
            priority = ("status", "target", "meeting", "host", "role", "precedent")
            display = sorted(display,key=lambda x:(next((i for i,k in enumerate(priority) if str(x.get("fact","")).startswith("encinal_pm_"+k)),len(priority)),str(x.get("fact",""))))
        if family == "samsung_texas_expansion":
            parts += ["회사 자체 투자 계획 · 정부 전략투자금과 중복 합산 금지", "", "<b>■ 투자액·공장 일정</b>"]
            priority = ("prior","total","additional","fab_budget","new_fabs","process","fab1","fab2","infrastructure")
            display = sorted(display,key=lambda x:(next((i for i,k in enumerate(priority) if str(x.get("fact","")).startswith("samsung_texas_"+k+":")),len(priority)),str(x.get("fact",""))))
        for change in display:
            value = str(change.get("label") or "").strip()
            previous = str(change.get("previous") or "").strip()
            if not value:
                raise RuntimeError("empty accepted fact label")
            # The old value is only displayed for the same state slot.
            if family != "encinal_detail":
                parts.append("• " + html.escape(f"{previous} → {value}" if previous and previous != value else value))
            refs = change.get("sources") or []
            if not refs:
                refs = [{"source": event.get("source"), "link": event.get("link"), "published": event.get("published")}]
            for ref in refs:
                url = str(ref.get("link") or "")
                if url.startswith(("https://", "http://")):
                    links.setdefault(url, (str(ref.get("source") or "원문"), str(ref.get("published") or "")))
        if family == "funding_followup":
            parts += _followup_compact_context(event, state)
        # Include minimum qualification where the sender's existing semantic
        # guards require it, but never append the unrelated fixed dossiers.
        event_plain = " ".join(str(x.get("label") or "") for x in display)
        if "알래스카 LNG" in event_plain and "Project North" not in labels[index-1] and "검토 착수" not in event_plain:
            parts.append("• Project North: 해당 변화와 한국 투자 승인 여부는 별도 확인.")
        if re.search(r"원전\s*(?:최대\s*)?8\s*기", event_plain) and "프레임워크" not in labels[index-1] and "프레임워크" not in event_plain:
            parts.append("• 원전 8기 프레임워크와 개별 사업 확정은 구분.")
        if family == "encinal_detail":
            parts += ["", "<b>■ 다음 확인</b>", "• " + html.escape(_delta_next(family))]
        else:
            parts.append("• 다음 확인: " + html.escape(_delta_next(family)))
        if not links:
            raise RuntimeError("investment event has no usable source link")
        # Direct article URLs are preferable; do not claim an opaque RSS
        # redirect itself is the original publisher page.
        def source_anchor(url, source):
            label = source if source.endswith("원문") else source + " 원문"
            if "news.google.com/rss/" in url:
                label = source.removesuffix(" 원문") + " 기사"
            return f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
        if family == "encinal_detail":
            parts += ["", "<b>■ 출처</b>"]
            dated = {}
            for url, (source, stamp) in links.items():
                parsed = _parse_published(stamp)
                day = parsed.split(" ", 1)[0] if parsed else "일자 미확인"
                dated.setdefault(day, []).append(source_anchor(url, source))
            for day in sorted(dated, reverse=True):
                parts.append(html.escape(day) + ": " + " · ".join(dated[day]))
        else:
            parts.append("출처: " + " · ".join(source_anchor(url, source) for url, (source, _) in links.items()))
            published = _parse_published(str(event.get("published") or ""))
            if published:
                # Publication time is not the event time; no synthetic title search.
                parts.append("보도: " + html.escape(published.split(" · ", 1)[0]))
        parts.append("")
    parts.append(f"조회 {lookup_time} · {_DELTA_MARKER}")
    return "\n".join(parts).strip() + "\n"


def _delta_self_test() -> int:
    ref = {"source": "뉴스1", "link": "https://example.com/followup", "published": "2026-12-08T07:00:00+00:00"}
    facts = ["followup_funding:2026:star:2:76:request_reported", "followup_request_date_reported:2026-10-15", "followup_due_date_et_reported:2026-12-22"]
    event = {"family": "funding_followup", "delta": facts, "display": [
        {"fact": facts[0], "label": "텍사스 엔시날 2차 76억달러 납입 요청 보도", "sources": [ref]},
        {"fact": facts[1], "label": "미국 요청일 10월 15일", "sources": [ref]},
        {"fact": facts[2], "label": "납입 기한 12월 22일(미 동부시간)", "sources": [ref]},
    ], **ref}
    state = {"event_states": {"funding_execution": {"facts": ["stage:송금집행", "funding_amount_usd:24억"]}, "funding_followup": {"facts": facts}}}
    result = _compact_delta([event], state, "2026-12-09 05:41 KST")
    if _visible_len(result) > 700 or any(x in result for x in ("금강공업", "알래스카 LNG", "가스터빈 병목", "정정:", "원전 공식 기준", "핵심 사업비 블록")):
        raise RuntimeError("single capital-call alert still contains unrelated baseline")
    if any(x not in result for x in ("76억달러", "24억달러", "100억달러", "10월 15일", "12월 22일", "운영위원회")):
        raise RuntimeError("important capital-call fact lost during compression")
    extra = {"family": "power_equipment_supply", "delta": [f"test:{i}" for i in range(9)], "display": [
        {"fact": f"test:{i}", "label": f"신규사실{i}번", "sources": [ref]} for i in range(9)
    ], **ref}
    multi = _compact_delta([event, extra], state, "2026-12-09 05:41 KST")
    if any(f"신규사실{i}번" not in multi for i in range(9)) or "중요 변화 2건" not in multi:
        raise RuntimeError("multi-event or more-than-six accepted facts were truncated")
    try:
        _compact_delta([{**extra, "display": extra["display"][:6]}], state, "test")
    except RuntimeError:
        pass
    else:
        raise RuntimeError("missing displayed facts did not fail closed")
    detail_event = {"family":"encinal_detail","delta":["encinal_detail_transformer_order:reported","encinal_detail_phase:1:564:2027:2029"],"display":[{"fact":"encinal_detail_phase:1:564:2027:2029","label":"1단계 564MW 2027년 착공 2029년 가동 목표","sources":[ref]},{"fact":"encinal_detail_transformer_order:reported","label":"국내 변압기 실제 발주 보도","sources":[ref]}],**ref}
    rendered = _compact_delta([detail_event], state, "2026-12-18 14:23 KST")
    if rendered.index("국내 변압기") >= rendered.index("1단계 564MW") or "76억달러" in rendered or 'href="https://example.com/followup">뉴스1 원문</a>' not in rendered:
        raise RuntimeError("procurement-first report lost facts, repeated funding, or broke clickable link")
    # Re-render a 19-fact fixture equivalent to the delivered Dec 18 update.
    # Grouping must preserve every accepted fact and every distinct article.
    keys = [
        "transformer_order:reported", "additional_supply:negotiating", "local_candidates:recommended",
        "first_use:confirmed_report", "first_use_until:1:2027- 1분기", "second_use:plan_report",
        "second_use_items:hrsg_transformer", "receiver:planned_ispv", "preparation:reported",
        "slot_land:final_signature", "epc:negotiation", "contract_target:gt_epc:2027- 1분기",
        "phase:1:564:2027:2029", "phase:2:1388:2027:2029", "phase:3:2260:2028:2031", "phase:4:2260:2029:2032",
        "risk:procurement", "risk:credit_customer", "monitoring:us_office",
    ]
    full_facts = ["encinal_detail_" + x for x in keys]
    ref2 = {**ref, "source":"이데일리", "link":"https://example.com/detail", "published":"2026-12-18T02:13:14+00:00"}
    full = {**detail_event, "delta":full_facts, "display":[
        {"fact":v, "label":f"확인사실 {i:02d} · 2027년  1분기(보도)", "sources":[ref,ref2]}
        for i,v in enumerate(full_facts)
    ]}
    grouped = _compact_delta([full], state, "2026-12-18 14:31 KST")
    if any(f"확인사실 {i:02d}" not in grouped for i in range(19)):
        raise RuntimeError("grouped Encinal alert lost an accepted fact")
    if any("■ " + title not in grouped for title,_ in _ENCINAL_DETAIL_GROUPS):
        raise RuntimeError("missing Encinal section heading")
    if "2027년  1분기" in grouped or "12-08:" not in grouped or "12-18:" not in grouped:
        raise RuntimeError("spacing or source-date distinction failed")
    print("encinal_grouped_19_fact_render_self_test=passed")
    print("encinal_detail_render_self_test=passed")
    print(f"delta_readability_self_test=passed single_visible_chars={_visible_len(result)} all_9_facts_preserved=true")
    return 0


def main() -> int:
    if not ALERT.exists():
        print("finalize_alert=none")
        return 0

    text = ALERT.read_text(encoding="utf-8")
    footer = re.search(r"^조회\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}\s+KST)", text, re.M)
    lookup_time = footer.group(1) if footer else dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    events = manifest.get("events") or []
    if len(events) == 1 and events[0].get("key") == "bootstrap_investment":
        # Existing first-time setup only; normal alerts never use this path.
        compact = text
    else:
        compact = _compact_delta(events, _load_state(), lookup_time)
    # Delivery already splits at safe line boundaries. Never truncate or
    # drop a newly accepted fact just to meet a one-message target.

    ALERT.write_text(compact, encoding="utf-8")
    print(f"final_alert_compacted=true visible_chars={_visible_len(compact)}")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        raise SystemExit(_delta_self_test())
    raise SystemExit(main())
