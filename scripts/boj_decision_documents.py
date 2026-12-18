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
