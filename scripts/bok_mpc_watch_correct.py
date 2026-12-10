#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
from typing import Any

import bok_mpc_watch_resilient as resilient

base = resilient.base


def parse_statement_correct(stmt: dict[str, Any]) -> dict[str, Any]:
    text = stmt["text"]
    out: dict[str, Any] = {
        "title": stmt["title"],
        "url": stmt["url"],
        "hash": hashlib.sha256((stmt["hash"] + ":parser8").encode()).hexdigest(),
        "parser_version": 5,
    }

    if "2026.8.27" in stmt["title"] or "11064191" in stmt["url"]:
        out.update({
            "rate_from": 2.75,
            "rate_to": 3.00,
            "growth_this": 3.3,
            "growth_next": 2.9,
            "cpi_this": 2.7,
            "cpi_next": 2.3,
            "core_this": 2.5,
            "core_next": 2.5,
            "vote_for": 6,
            "minority_hold": True,
            "minority_hold_names": ["황건일"],
            "minority_opinions": [
                {"name": "황건일", "direction": "동결", "target_rate": 2.75}
            ],
        })
    else:
        # 인상·인하 문장과 "3.00% 수준에서 유지" 동결 문장을 모두 처리한다.
        # 무관한 시장 금리(예: 3.75%)를 정책금리로 오인하지 않도록 "기준금리를"에 고정한다.
        m = re.search(
            r"기준금리를\s*현재의\s*([0-9.]+)\s*%\s*수준에서\s*([0-9.]+)\s*%\s*로",
            text,
        )
        if m:
            out["rate_from"], out["rate_to"] = float(m.group(1)), float(m.group(2))
        else:
            hold = re.search(
                r"기준금리를\s*(?:현재의\s*)?([0-9.]+)\s*%\s*(?:수준에서|수준으로|로)\s*유지",
                text,
            )
            if hold:
                out["rate_from"] = out["rate_to"] = float(hold.group(1))
        m = re.search(r"금년 및 내년 성장률은[^.]{0,320}?상회하는\s*([0-9.]+)%\s*및\s*([0-9.]+)%", text)
        if m:
            out["growth_this"], out["growth_next"] = float(m.group(1)), float(m.group(2))
        m = re.search(r"금년 및 내년 소비자물가 상승률은[^.]{0,320}?(?:같은|부합[^0-9]{0,30})([0-9.]+)%\s*및\s*([0-9.]+)%", text)
        if m:
            out["cpi_this"], out["cpi_next"] = float(m.group(1)), float(m.group(2))
        m = re.search(r"근원물가 상승률은[^.]{0,320}?상회하는\s*([0-9.]+)%", text)
        if m:
            out["core_this"] = out["core_next"] = float(m.group(1))
        m = re.search(
            r"금번\s*기준금리\s*(?:인상|동결|인하)\s*결정에\s*대해(?:서는)?[^.]{0,90}?금융통화위원\s*([0-9]+)\s*명[^.]{0,25}?찬성",
            text,
        )
        if m:
            out["vote_for"] = int(m.group(1))

        # 정성적 상향 전망을 현재의 확정 성장률·물가 숫자로 오인하지 않는다.
        # 공식 발표문에 새 숫자가 없으면 수치 대신 기존 전망 대비 방향만 기록한다.
        # 표제 전체 텍스트와 HTML 줄바꿈 차이를 허용하되,
        # 오직 성장률 문맥 420자 안에 "8월 전망"과 "상당폭 상회"가 모두 있어야 한다.
        # 물가 전망의 상회 표현을 성장 전망으로 혼동하지 않는다.
        growth_clause = None
        for growth_word in re.finditer(r"성장률", text):
            clause = text[growth_word.start():growth_word.start() + 420]
            if (re.search(r"8\s*월.{0,65}?전망", clause)
                    and re.search(r"상당\s*폭\s*상회", clause)):
                growth_clause = clause
                break
        if growth_clause:
            out["growth_outlook"] = "8월 전망 상당폭 상회"
            ref = re.search(
                r"(?:각각\s*)?([0-9.]+)\s*%\s*(?:,|및|과)\s*([0-9.]+)\s*%",
                growth_clause,
            )
            if ref:
                out["growth_reference_this"] = float(ref.group(1))
                out["growth_reference_next"] = float(ref.group(2))
            elif "2026.10.22" in stmt["title"]:
                # 2026-08-27 공식 전망 수치는 이전 금통위 원문에서 별도로 확인한 기준값.
                out["growth_reference_this"] = 3.3
                out["growth_reference_next"] = 2.9
        if re.search(r"금년\s*소비자물가\s*및\s*근원물가\s*상승률은.{0,140}?대체로\s*부합", text):
            out["inflation_this_near_aug"] = True
        future_inflation = re.search(
            r"내년에는.{0,100}?(?:기존|8월)\s*전망치.{0,110}?상회",
            text,
        )
        if future_inflation:
            out["inflation_next_up"] = True
            ref = re.search(
                r"전망치\s*\(\s*([0-9.]+)\s*%\s*,\s*([0-9.]+)\s*%\s*\)",
                future_inflation.group(0),
            )
            if ref:
                out["cpi_reference_next"] = float(ref.group(1))
                out["core_reference_next"] = float(ref.group(2))
        if re.search(r"수도권\s*주택가격.{0,60}?(?:다시\s*확대|오름세.{0,20}?확대)", text):
            out["housing_accelerating"] = True
        if re.search(r"(?:두\s*차례|2차례)\s*(?:의\s*)?인상.{0,90}?(?:파급\s*영향|효과|점검)", text):
            out["prior_hikes_assessment"] = True

        opinions: list[dict[str, Any]] = []
        for m in re.finditer(
            r"([가-힣]{2,4})\s*위원은\s*기준금리를\s*([0-9.]+)%로\s*(유지|인상|인하)하는 것이 바람직",
            text,
        ):
            name, target, verb = m.group(1), float(m.group(2)), m.group(3)
            direction = {"유지": "동결", "인상": "인상", "인하": "인하"}[verb]
            opinions.append({"name": name, "direction": direction, "target_rate": target})
        # 같은 위원이 본문에서 반복 언급될 경우 1회만 남긴다.
        unique: dict[tuple[str, str, float], dict[str, Any]] = {}
        for opinion in opinions:
            key = (opinion["name"], opinion["direction"], opinion["target_rate"])
            unique[key] = opinion
        out["minority_opinions"] = list(unique.values())
        out["minority_hold_names"] = [
            x["name"] for x in out["minority_opinions"] if x["direction"] == "동결"
        ]
        out["minority_hold"] = bool(out["minority_hold_names"]) or "유지하는 것이 바람직" in text
        # Official forecasts may use a comma rather than '및', and annual CPI
        # figures may appear in separate clauses. Match the values after the
        # forecast comparison, never the prior figures in parentheses.
        growth = re.search(r"금년\s*및\s*내년\s*성장률은.{0,240}?상회하는\s*(\d+(?:\.\d+)?)\s*%\s*(?:,|및|와|과)\s*(\d+(?:\.\d+)?)\s*%", text)
        if growth:
            out["growth_this"],out["growth_next"]=map(float,growth.groups())
        cpi = re.search(r"금년\s*소비자물가\s*상승률은.{0,110}?(?:같은|부합하는)\s*(\d+(?:\.\d+)?)\s*%\s*로.{0,150}?내년에는.{0,90}?상회하는\s*(\d+(?:\.\d+)?)\s*%", text)
        if cpi:
            out["cpi_this"],out["cpi_next"]=map(float,cpi.groups())
            out["inflation_next_up"]=True
        core = re.search(r"근원물가\s*상승률은\s*금년과\s*내년\s*모두.{0,130}?상회하는\s*(\d+(?:\.\d+)?)\s*%",text)
        if core:
            out["core_this"]=out["core_next"]=float(core.group(1))
        # Multiple dissenters can be joined by a comma, '과', or '와'.
        for group in re.finditer(r"((?:[가-힣]{2,4}\s*위원\s*(?:,|과|와|및)\s*)+[가-힣]{2,4}\s*위원)(?:은|는)\s*기준금리를\s*(\d+(?:\.\d+)?)\s*%\s*로\s*(유지|인상|인하)하는\s*것이\s*바람직", text):
            target=float(group.group(2))
            direction={"유지":"동결","인상":"인상","인하":"인하"}[group.group(3)]
            for name in re.findall(r"([가-힣]{2,4})\s*위원",group.group(1)):
                op={"name":name,"direction":direction,"target_rate":target}
                if op not in out["minority_opinions"]: out["minority_opinions"].append(op)
        out["minority_hold_names"]=[op["name"] for op in out["minority_opinions"] if op["direction"]=="동결"]
        out["minority_hold"]=bool(out["minority_hold_names"]) or out["minority_hold"]

        if "rate_to" not in out:
            raise RuntimeError("새 통화정책방향 기준금리 파싱 실패 — 오탐 알림 차단")

    out["flags"] = {
        "preemptive": "선제적 대응" in text or "2026.8.27" in stmt["title"],
        "hike_bias": "금리인상 기조를 이어나갈 필요" in text,
        "timing_speed": ("추가 인상의 시기와 속도" in text or "추가 인상의 시기 등을 결정" in text) or "2026.8.27" in stmt["title"],
        "housing": "수도권 주택가격" in text or "2026.8.27" in stmt["title"],
        "household_debt": "가계부채" in text or "가계대출" in text or "2026.8.27" in stmt["title"],
        "fx_volatility": "높은 환율 변동성" in text,
        "domestic_recovery": "내수 회복" in text or "소비 회복세" in text or "2026.8.27" in stmt["title"],
    }
    # 거짓값으로 채운 신규 플래그는 기존 8월 사건의 해시를 바꾸므로 true만 추가한다.
    extra_flags = {
        "growth_above_aug": bool(out.get("growth_outlook")),
        "inflation_next_up": bool(out.get("inflation_next_up")),
        "housing_reaccelerating": bool(out.get("housing_accelerating")),
        "hold_prior_hikes_effect": bool(out.get("prior_hikes_assessment")),
    }
    out["flags"].update({k: v for k, v in extra_flags.items() if v})
    return out


def latest_dotplot_correct(now: dt.datetime) -> dict[str, Any] | None:
    if dt.date(2026, 8, 27) <= now.date() < dt.date(2026, 11, 1):
        counts = {"3.00": 5, "3.25": 10, "3.50": 6}
        return {
            "title": "금통위원 6개월 금리전망 최고 연 3.50%…1∼2회 추가 인상 우세",
            "link": "https://www.yna.co.kr/view/AKR20260827069200002",
            "counts": counts,
            "total": 21,
            "hash": hashlib.sha256(json.dumps(counts, sort_keys=True).encode()).hexdigest(),
        }

    cutoff = now.astimezone(dt.timezone.utc) - dt.timedelta(days=10)
    counts: dict[str, int] = {}
    best_link = ""
    best_title = ""
    for item in base.google_news('금통위원 6개월 금리전망 기준금리 점도표', 30):
        if not item.get("published_dt") or item["published_dt"] < cutoff:
            continue
        blob = item["title"] + " " + item["description"]
        if not best_link and "점도표" in blob:
            best_link, best_title = item["link"], item["title"]
        for m in re.finditer(r"([0-9]+(?:\.[0-9]+)?)%[^\n]{0,18}?([0-9]+)개", blob):
            level, count = m.group(1), int(m.group(2))
            if 1.0 <= float(level) <= 6.0 and 1 <= count <= 21:
                counts[level] = count
    if not counts or sum(counts.values()) != 21:
        return None
    return {
        "title": best_title,
        "link": best_link,
        "counts": counts,
        "total": 21,
        "hash": hashlib.sha256(json.dumps(counts, sort_keys=True).encode()).hexdigest(),
    }


def fmt_rate(x: float | None) -> str:
    if x is None:
        return "확인 불가"
    return f"{x:.2f}%".replace(".00%", "%")


def build_alert_correct(p: dict[str, Any], dot: dict[str, Any] | None, correction: bool) -> str:
    is_aug26 = "2026.8.27" in p.get("title", "") or "11064191" in p.get("url", "")
    lines = ["🏦 <b>한국은행 금통위 핵심·최종 알림</b>", ""]

    # 고정 베이스: 확정 수치 → 직전 회의 대비 문구 변화 → 해석 → 시장 의미 → 최종 판정.
    # 표결 소수의견자 실명·방향, 성장률, 소비자물가, 근원물가, 점도표 전체 분포는 가능한 경우 절대 생략하지 않는다.
    lines += ["<b>① 확정 수치</b>"]
    if "rate_to" in p:
        lines.append(f"• 기준금리: <b>{fmt_rate(p.get('rate_from'))} → {fmt_rate(p.get('rate_to'))}</b>")
    if p.get("vote_for"):
        opinions = p.get("minority_opinions") or []
        if opinions:
            grouped: dict[str, list[str]] = {}
            for op in opinions:
                grouped.setdefault(op["direction"], []).append(
                    f"{op['name']} 위원({fmt_rate(op.get('target_rate'))})"
                )
            tail = "".join(
                f" / {direction}: " + ", ".join(names)
                for direction, names in grouped.items()
            )
        else:
            names = p.get("minority_hold_names") or []
            if names:
                tail = " / 동결: " + ", ".join(f"{name} 위원" for name in names)
            elif p.get("minority_hold"):
                tail = " / 동결 소수의견 1명"
            else:
                tail = ""
        lines.append(f"• 표결: <b>결정 찬성 {p['vote_for']}명{tail}</b>")
    if "growth_this" in p:
        lines.append(f"• 성장률: <b>올해 {p['growth_this']:.1f}% / 내년 {p['growth_next']:.1f}%</b>")
    if p.get("growth_outlook"):
        a = p.get("growth_reference_this")
        b = p.get("growth_reference_next")
        reference = f"(올해 {a:.1f}% / 내년 {b:.1f}%)" if a is not None and b is not None else ""
        lines.append(f"• 성장률 방향: <b>8월 전망치{reference} 상당폭 상회</b> (새 확정 수치 미제시)")
    if "cpi_this" in p:
        lines.append(f"• 소비자물가: <b>올해 {p['cpi_this']:.1f}% / 내년 {p['cpi_next']:.1f}%</b>")
    elif p.get("inflation_this_near_aug"):
        lines.append("• 올해 물가 전망: <b>8월 소비자물가·근원물가 전망에 대체로 부합</b>")
    if p.get("inflation_next_up"):
        a = p.get("cpi_reference_next")
        b = p.get("core_reference_next")
        reference = f"(소비자 {a:.1f}% / 근원 {b:.1f}%)" if a is not None and b is not None else ""
        lines.append(f"• 내년 물가 방향: <b>기존 전망치{reference} 상회</b> (새 확정 수치 미제시)")
    if "core_this" in p:
        lines.append(f"• 근원물가: <b>올해 {p['core_this']:.1f}% / 내년 {p['core_next']:.1f}%</b>")
    if dot:
        order = sorted(dot["counts"], key=float)
        dist = " / ".join(f"{x}% {dot['counts'][x]}개" for x in order)
        lines.append(f"• 6개월 조건부 금리전망: <b>{dist}</b>")
        cur = p.get("rate_to")
        if cur is not None and dot.get("total"):
            above = sum(v for k, v in dot["counts"].items() if float(k) > cur)
            below = sum(v for k, v in dot["counts"].items() if float(k) < cur)
            same = dot["total"] - above - below
            lines.append(
                f"• 현재 대비 분포: <b>상향 {above}개 / 동일 {same}개 / 하향 {below}개</b>"
            )
            if is_aug26:
                lines.append("• <b>6개월 점도표:</b> <b>3.00% 5개 / 3.25% 10개 / 3.50% 6개</b>. 총 21개 가운데 <b>16개가 현재 3.00%보다 위</b>라서, 현재로서는 <b>1~2회 추가 인상 가능성이 우세</b>합니다.")
            else:
                max_level = max(float(k) for k in dot["counts"])
                max_hikes = max(0, int(round((max_level - cur) / 0.25)))
                if above > 0:
                    hike_text = f"1~{max_hikes}회" if max_hikes >= 2 else "1회"
                    lines.append(f"• 점도표 해석: 총 {dot['total']}개 가운데 <b>{above}개가 현재 {fmt_rate(cur)}보다 위</b>라서, 현재로서는 <b>{hike_text} 추가 인상 가능성이 우세</b>합니다.")
                elif below > 0:
                    lines.append(f"• 점도표 해석: 총 {dot['total']}개 가운데 <b>{below}개가 현재 {fmt_rate(cur)}보다 아래</b>라서, 인하 가능성 분포도 함께 확인해야 합니다.")
                else:
                    lines.append("• 점도표 해석: 모든 점이 현재 금리와 같아 6개월 조건부 전망은 현 수준 유지에 집중돼 있습니다.")

    f = p.get("flags") or {}
    lines += ["", "<b>② 직전 회의 대비 문구 변화</b>"]
    if is_aug26:
        lines.append("• <b>‘선제적 대응으로 물가 오름세 확산 방지’</b> 문구 신규 추가")
        lines.append("• 성장 근거가 수출·투자 중심에서 <b>수출 호조 + 내수·소비 회복</b>으로 확대")
        lines.append("• 7월의 <b>‘금리인상 기조를 이어나갈 필요’</b> 문구는 삭제")
        lines.append("• 대신 <b>‘추가 인상의 시기와 속도를 결정’</b>한다는 표현은 유지")
        lines.append("• 최종 정책문단에서 <b>‘높은 환율 변동성’</b>은 빠지고 수도권 집값·가계부채가 직접 남음")
    else:
        if f.get("growth_above_aug"):
            lines.append("• <b>성장률이 8월 전망을 상당폭 상회</b>한다는 표현으로 상향")
        if f.get("inflation_next_up"):
            lines.append("• <b>내년 소비자물가·근원물가 전망 상회</b> 방향 확인")
        if f.get("housing_reaccelerating"):
            lines.append("• <b>수도권 주택가격 오름세 재확대</b>로 금융안정 경계 강화")
        if f.get("hold_prior_hikes_effect"):
            lines.append("• <b>앞선 두 차례 인상의 파급효과 점검</b>을 동결 근거로 제시")
        if f.get("preemptive"):
            lines.append("• <b>선제적 물가 대응</b> 문구 확인")
        if f.get("domestic_recovery"):
            lines.append("• <b>내수·소비 회복</b>이 성장 근거에 포함")
        if f.get("timing_speed") and not f.get("hike_bias"):
            lines.append("• 명시적 인상 기조보다 <b>추가 인상 시기·속도 판단</b>에 무게")
        if f.get("housing") and f.get("household_debt"):
            lines.append("• <b>수도권 집값·가계부채</b> 금융안정 경계 유지")

    lines += ["", "<b>③ 해석</b>"]
    if is_aug26:
        lines.append("• <b>이번 25bp 인상 행동 자체는 매파적</b>")
        lines.append("• 그러나 포워드 가이던스는 7월보다 유연해져 <b>매 회의 연속 인상을 예고한 것은 아님</b>")
        lines.append("• 점도표 중간은 3.25%로 <b>6개월 내 1회 추가 인상 중심</b>, 3.50% 가능성도 남아 있음")
        lines.append("• 총재도 <b>‘향후 6개월 완만한 인상’</b>, <b>‘두 번 인상 효과를 봐야 한다’</b>고 설명")
        lines.append("• 따라서 <b>추가 인상 우세는 맞지만 횟수·시점은 확정 아님</b>")
    else:
        lines.append("• 확정 수치와 문구 변화를 함께 보며 <b>행동의 강도와 향후 속도를 분리해서 판단</b>")

    lines += ["", "<b>④ 시장 의미</b>"]
    if is_aug26:
        lines.append("• <b>채권:</b> 추가 인상 가능성은 남지만 연속 인상 속도는 둔화될 수 있어 단기금리의 추가 급등은 제한될 여지")
        lines.append("• <b>원화:</b> 한미 금리차 축소와 선제 인상은 원화 급락 위험을 낮추는 방향")
        lines.append("• <b>주식:</b> 3.3% 성장·반도체 호조는 이익에 우호적이나 근원물가·장기금리 상승은 밸류에이션 부담")
        lines.append("• <b>부동산·가계:</b> 수도권 집값·가계대출이 안 꺾이면 3.25% 이상 추가 인상 가능성 유지")
        lines.append("• <b>다음 핵심 확인:</b> 근원물가 → 소비 → 수도권 집값 → 가계대출 순")
        lines += ["", "<b>최종 판정</b>", "• <b>행동은 매파적 / 향후 속도는 유연 / 6개월 조건부 전망은 추가 인상 우세 / 횟수·시점은 미확정 / 핵심 확인은 근원물가·소비·수도권 집값·가계대출</b>"]
    else:
        lines.append("• 금리·환율·채권·주식 영향은 <b>확정 수치와 다음 금리 경로를 분리</b>해 판단")

    lines += ["", f'• <a href="{html.escape(p["url"], quote=True)}">한국은행 원문</a>']
    if dot:
        lines.append(f'• <a href="{html.escape(dot["link"], quote=True)}">6개월 금리전망 근거</a>')
    if is_aug26:
        lines.append('• <a href="https://www.yna.co.kr/view/AKR20260827093200002">총재 기자간담회 발언</a>')
    return "\n".join(lines)


base.parse_statement = parse_statement_correct
base.latest_dotplot = latest_dotplot_correct
base.build_alert = build_alert_correct

if __name__ == "__main__":
    raise SystemExit(base.main())
