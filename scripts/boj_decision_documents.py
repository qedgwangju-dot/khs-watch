"""BOJ-only decision document parsing. Never use a preview or an infographic as a vote."""
from __future__ import annotations
import datetime as dt
import re

def is_guideline_title(title):
    t=title.lower().strip()
    return ("change in the guideline for money market operations" in t and
            not any(x in t for x in ("(reference)", "mpm)", "summary", "minutes", "reference:")))

def normalize_guideline(body):
    # Remove standalone page numbers before collapsing text; also handle
    # already flattened page boundaries at the policy clause and CPI clause.
    t=re.sub(r"(?m)^[ \t]*[1-9][ \t]*$","",body or "")
    t=re.sub(r"\s+"," ",t).strip().replace("’","'").replace("‘","'")
    t=re.sub(r"\bA[lI1][\s-]*related\b","AI-related",t,flags=re.I)
    t=re.sub(r"\b(timing and)\s+(?:\d{1,2}\s+)?(pace of adjustment)\b",r"\1 \2",t,flags=re.I)
    t=re.sub(r"\b(decline toward)\s+(?:\d{1,2}\s+)?(around 2 percent)\b",r"\1 \2",t,flags=re.I)
    return t

def parse_guideline(body):
    t=normalize_guideline(body)
    low=t.lower()
    # First policy proposal only, before lending/deposit or minority proposals.
    m=re.search(r"the bank will encourage the uncollateralized overnight call rate to remain at around\s+(\d+(?:\.\d+)?)\s+percent",low)
    vote=re.search(r"decided,\s*by a\s+([1-9])\s*[-–]\s*([0-8])\s+majority vote,\s*to set the following guideline",low)
    unanimous=bool(re.search(r"decided(?:,|\s)+unanimously.{0,80}to set the following guideline",low))
    if not m or not (vote or unanimous): return None
    y,n=map(int,vote.groups()) if vote else (9,0)
    rate=float(m.group(1))
    if not 0<=rate<=10 or y+n!=9 or y<=n: return None
    out={"rate":rate,"vote_for":y,"vote_against":n}
    for name,pattern in (
        ("deposit",r"excluding required reserve balances\)\s*will be\s+(\d+(?:\.\d+)?)\s+percent"),
        ("loan",r"basic loan rate applicable under the complementary lending facility will be\s+(\d+(?:\.\d+)?)\s+percent"),
    ):
        x=re.search(pattern,low)
        if x and 0<=float(x.group(1))<=10: out[name]=float(x.group(1))
    effective=re.search(r"new guideline for money market operations will be effective from\s+([A-Za-z]+ \d{1,2},? \d{4})",t,re.I)
    if effective:
        try: out["effective"]=dt.datetime.strptime(effective.group(1).replace(",",""),"%B %d %Y").date().isoformat()
        except ValueError: pass
    # The vote note is not the attendee roster.
    note=re.search(r"Voting for the action:\s*(.*?)\s*Voting against the action:\s*(.*?)(?=\.\s|$)",t,re.I)
    if note:
        names=note.group(1); against=note.group(2)
        names_map={"ueda":"우에다","himino":"히미노","uchida":"우치다","takata":"다카타","tamura":"다무라","koeda":"고에다","masu":"마스","asada":"아사다","sato":"사토"}
        for key,part,count in (("supporters",names,y),("opponents",against,n)):
            got=[kr for en,kr in names_map.items() if re.search(r"\b"+en+r"\b",part,re.I)]
            if len(got)==count: out[key]=got
    facts=[]
    rules=[
        (("recovered moderately","middle east"),"경기: 중동 정세의 부담에도 완만한 회복."),
        (("global ai-related demand","various measures"),"성장 지지 요인: 글로벌 AI 수요·정부 대책·완화적 금융환경."),
        (("producer price index","crude oil","depreciation of the yen","ai-related demand"),"생산자물가 압력: 원유 상승·엔화 약세·AI 관련 수요(반도체 등)."),
        (("upward pressure","consumer prices"),"기업 비용 상승 압력이 소비자 가격으로 전이."),
        (("around 2.5 percent","less fresh food"),"신선식품 제외 소비자물가: 최근 약 2.5%."),
        (("clearly above 2 percent","crude oil"),"신선식품 제외 소비자물가가 2%를 뚜렷이 웃돈 뒤 유가 영향 약화 시 둔화할 전망."),
        (("around 2 percent","second half of the projection period","october 2026"),"10월 2026년 전망 기간 후반에는 신선식품 제외 소비자물가가 2% 부근으로 둔화할 전망."),
        (("inflation expectations","around 2 percent"),"중장기 기대 인플레이션은 2% 부근; 임금과 가격의 상호 상승 지속."),
        (("corporate profits","business fixed investment","housing investment"),"기업이익 높은 수준·설비투자 완만한 증가·민간소비 견조·주택투자 감소·공공투자 대체로 보합."),
        (("lending attitudes","corporate bonds","favorable"),"금융기관 대출 적극적, 기업어음·회사채 발행 여건 양호."),
        (("underlying cpi inflation","around 2 percent"),"기조물가: 2% 부근에서 안정시키는 정책으로 전환."),
        (("deviate upward","price stability target"),"기조물가의 2% 상방 이탈 위험을 경계."),
        (("real interest rates","low levels"),"실질금리는 단기 구간을 중심으로 낮은 수준."),
        (("accommodative financial conditions","after the change"),"인상 이후에도 완화적인 금융환경 유지 예상."),
        (("continue to raise the policy interest rate","timing and pace"),"추가 인상 방향 유지; 시기·속도는 전망 실현 가능성과 위험에 따라 결정."),
        (("middle east","ai-related demand","foreign exchange"),"3대 위험: 중동 정세·AI 수요·환율."),
    ]
    for terms,kr in rules:
        if all(x in low for x in terms): facts.append(kr)
    for name,kr,markers in (("asada","아사다",("lag","cumulative")),("sato","사토",("uncertaint","cumulative"))):
        for sentence in re.split(r"(?<=[.!?])\s+",t):
            st=sentence.lower()
            if name in st and any(x in st for x in ("dissent","proposed","considered")) and all(x in st for x in markers):
                facts.append(f"{kr} 위원: "+("과거 인상의 시차·누적 효과 점검." if name=="asada" else "경기·물가 불확실성 및 누적 효과 점검."))
                break
    if "clearly above 2 percent" in low and "semiconductors" in low:
        facts.append("AI 수요에 따른 반도체 등 가격 상승과 엔화 약세는 내구재 물가 상승 요인.")
    out["conditional_pace"]=bool(re.search(r"timing and\s+(?:\d{1,2}\s+)?pace",low) and ("adjustment" in low))
    out["further_hikes"]="continue to raise the policy interest rate" in low
    out["facts"]=facts
    return out

def parse_dec18_reuters(body):
    """Bounded recovery for the actually published Dec 18 wire; no forecasts."""
    low=re.sub(r"\s+"," ",body or "").lower()
    if not ("bank of japan" in low and re.search(r"dec(?:ember)?\.?\s+18|2026-12-18",low)): return None
    actual=bool(re.search(r"(?:raised|raises)\s+(?:its\s+)?(?:policy\s+)?interest rates?",low) or
                re.search(r"raised its policy rate by\s+25 basis points to\s+1\.5\s*%",low))
    if not actual or not re.search(r"25 basis points to\s+1\.5\s*%",low) or not re.search(r"7\s*[-–]\s*2\s+vote",low):
        return None
    if not all(x in low for x in ("asada","sato","dissented")) or not re.search(r"keep rates steady|rates (?:should )?remain unchanged|keep rates unchanged",low): return None
    return {"rate":1.5,"old_rate":1.25,"bp":25,"vote_for":7,"vote_against":2,
            "opponents":["아사다","사토"],"expected":("widely expected" in low or "widely anticipated" in low)}


# Dated source-backed decision context, not a rolling market quote or BOJ
# forecast. Used only for the independently verified December 18 decision.
# Reviewed 2026-12-18 against the linked original and syndication.
DEC18_POLL_SOURCE = "https://www.reuters.com/world/boj-raise-rates-december-twice-more-reach-2-next-year-2026-12-09/"
DEC18_POLL_COPY = "https://www.channelnewsasia.com/business/boj-raise-rates-december-and-twice-more-reach-2-next-year-reuters-poll-6660176"
DEC18_REACTION_SOURCE = "https://www.reuters.com/markets/asia/yen-pares-advance-nikkei-futures-extend-gains-slightly-after-boj-rate-hike-2026-12-18/"
BOARD_INDEX = "https://www.boj.or.jp/en/about/organization/policyboard/"
HISTORY_SOURCE = "https://www.boj.or.jp/en/mopo/diet/d_report/hanki26b.htm"
JAN_RATE_SOURCE = "https://www.boj.or.jp/en/mopo/mpmdeci/state_2026/k260123a.htm"


def dec18_context(published, data):
    """Never apply these dated survey/market observations to another meeting."""
    if published.date() != dt.date(2026, 12, 18) or data.get("verification") != "official":
        return {}
    if (data.get("old_rate"), data.get("rate"), data.get("vote_for"), data.get("vote_against")) != (1.25, 1.5, 7, 2):
        return {}
    return {
        "version": "2026-12-18-context-v1",
        "basis": "2026-12-18 원문 검토에서 확인한 날짜 고정 자료; 실시간 재조회값 아님",
        "history": {"rows": [["01-23", 0.75], ["06-16", 1.0], ["09-18", 1.25], ["12-18", 1.5]],
                    "sources": [JAN_RATE_SOURCE, HISTORY_SOURCE, "https://www.boj.or.jp/en/mopo/mpmdeci/mpr_2026/k261218a.pdf"]},
        "poll": {"date": "2026-12-10", "fieldwork": "2026-12-01~09", "expected": 1.5,
                 "hike_expected": 70, "hike_total": 70,
                 "march_rate": 1.75, "march_count": 47, "march_total": 65,
                 "yearend_old": 1.75, "yearend_new": 2.0,
                 "yearend_at_least_count": 27, "yearend_total": 53,
                 "both_dovish": 18, "successor_total": 31,
                 "hikes_impeded": 17, "impeded_total": 31,
                 "source": DEC18_POLL_SOURCE, "copy": DEC18_POLL_COPY},
        "terms": [
            {"name":"다카타 하지메", "end":"2027-07-23", "stance":"매파(Reuters 평가)", "source":BOARD_INDEX+"bm_takata.htm"},
            {"name":"다무라 나오키", "end":"2027-07-23", "stance":"매파(Reuters 평가)", "source":BOARD_INDEX+"bm_tamura.htm"},
            {"name":"아사다 도이치로", "start":"2026-04-01", "end":"2031-03-31", "stance":"9·12월 동결 요구", "source":BOARD_INDEX+"bm_asada.htm"},
            {"name":"사토 아야노", "start":"2026-06-30", "end":"2031-06-29", "stance":"9·12월 동결 요구", "source":BOARD_INDEX+"bm_asato.htm"},
        ],
        "reaction_report": {"reported_at":"2026-12-18 12:15 KST", "observed_at":"2026-12-18 11:59 KST",
                            "usd_jpy":161.40, "yen_early_strength_pct":0.3, "yen_strength_pct":0.1,
                            "nikkei_futures_before_pct":0.9, "nikkei_futures_after_pct":1.0,
                            "jgb10_yield_pct":2.715, "jgb10_change_bp":6,
                            "source":DEC18_REACTION_SOURCE},
    }


def parse_official_board_term(body):
    """Extract explicit term dates only; no assumption about successor stance."""
    import html
    raw=html.unescape(re.sub(r"<[^>]+>"," ",body or ""))
    raw=re.sub(r"\s+"," ",raw).strip()
    m=re.search(r"Present Term of Office\s+from\s+([A-Za-z]+ \d{1,2}, \d{4})\s+to\s+([A-Za-z]+ \d{1,2}, \d{4})",raw,re.I)
    if not m:
        return None
    try:
        start,end=[dt.datetime.strptime(x,"%B %d, %Y").date() for x in m.groups()]
    except ValueError:
        return None
    if end<=start:
        return None
    return {"start":start.isoformat(),"end":end.isoformat()}


def decision_context_lines(context,actual_rate):
    """Separate prior survey, official terms, and dated media observations."""
    lines=[]
    if not context:
        return lines
    poll=context.get("poll")
    if poll:
        y,n=poll["hike_expected"],poll["hike_total"]
        lines+=["【시장 예상 대비 실제】",
                f"- 예상 {poll['expected']:.2f}% → 실제 {actual_rate:.2f}% ({(actual_rate-poll['expected'])*100:+.0f}bp 차이).",
                f"- Reuters 12월 1~9일 조사: {y}/{n}명({y/n:.0%})이 25bp 인상 예상. 경제전문가 응답 비율이며 시장 내재확률 아님.",
                f"- 2027년 3월 말 {poll['march_rate']:.2f}% 예상 {poll['march_count']}/{poll['march_total']}명({poll['march_count']/poll['march_total']:.1%}).",
                f"- 2027년 말 중앙값 전망: 기존 {poll['yearend_old']:.2f}% → 신규 {poll['yearend_new']:.2f}% (+25bp); BOJ 확정 경로 아님.",
                f"- 2027년 말 2% 이상 예상 {poll['yearend_at_least_count']}/{poll['yearend_total']}명.",
                "- 조사 원문: "+poll["copy"],""]
    history=context.get("history")
    if history:
        lines+=["【2026년 실제 금리 경로】",
                "- 1월 0.75% → 6월 1.00% → 9월 1.25% → 12월 1.50%; 연 3회 인상, 누적 +75bp.",
                "- 6→9→12월 약 3개월 간격은 과거 실적; 다음 회의 인상 확약 아님.",
                "- 공식 과거 금리: "+HISTORY_SOURCE,""]
    terms=context.get("terms") or []
    if terms:
        lines+=["【심의위원 임기·정책 구성 위험】"]
        for row in terms:
            lines.append("- "+row["name"]+" · 임기 "+(row["start"]+"~" if row.get("start") else "만료 ")+row["end"]+
                         (" · "+row["stance"] if row.get("stance") else " · 성향 단정 안 함"))
        if poll and len(terms)==4:
            lines += ["- 다카타·다무라 두 위원은 이번 인상 찬성; 아사다·사토는 동결 요구.",
                      "- 두 매파 위원 후임이 모두 동결표를 던지고 나머지 7명의 선택이 같다는 가정: 7:2 → 5:4. 실제 미래 표결 아님.",
                      f"- Reuters 조사: 두 후임 모두 비둘기파 예상 {poll['both_dovish']}/{poll['successor_total']}명({poll['both_dovish']/poll['successor_total']:.1%}); 한 명 이상 비둘기파이면 인상 제약 예상 {poll['hikes_impeded']}/{poll['impeded_total']}명({poll['hikes_impeded']/poll['impeded_total']:.1%}).",
                      "- 임기 만료 전 인상 압력 강화, 이후 둔화 모두 가능하나 후보·국회 동의·내각 임명·실제 표결 확인 전 확정 아님. 재임명도 가능."]
        lines+=["- 공식 인사자료: "+BOARD_INDEX,""]
    reaction=context.get("reaction_report")
    if reaction:
        lines+=["【보도에서 확인된 실제 시장 반응】",
                f"- Reuters {reaction['reported_at']} 보도: {reaction['observed_at']} 관측 USD/JPY {reaction['usd_jpy']:.2f}; 엔화 강세폭 장초 +{reaction['yen_early_strength_pct']:.1f}% → +{reaction['yen_strength_pct']:.1f}%로 축소.",
                f"- 닛케이 선물 상승률 발표 전 +{reaction['nikkei_futures_before_pct']:.1f}% → 이후 +{reaction['nikkei_futures_after_pct']:.1f}%. 현물·국채는 점심 휴장 중 발표.",
                f"- 일본 10년물 금리 장초 {reaction['jgb10_yield_pct']:.3f}% (+{reaction['jgb10_change_bp']}bp); 발표 직후 변화로 단정하지 않음.",
                "- 보도상 등락 기준·관측 시각과 자체 15·30분 수익률을 혼합하지 않음.",
                "- 시장 반응 원문: "+reaction["source"],""]
    if context.get("basis"):
        lines.append("- 보완자료 기준: "+context["basis"])
    return lines
