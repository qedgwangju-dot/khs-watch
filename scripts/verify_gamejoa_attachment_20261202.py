"""Offline tests: editorial coverage, source evidence, and event (not issuer) identity."""
import json
import datetime as dt
import os
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import gamejoa_market_materiality as market
import gamejoa_preopen_news_radar_telegram_runner as telegram
from khs_article_detail import extract_article_detail

ROOT = Path(__file__).resolve().parents[1]
packet = json.loads((ROOT / "data/gamejoa_attachment_quality_fixtures_20261202.json").read_text("utf-8"))
items = {i["id"]: i for i in packet["items"]}
assert len(items) == len(packet["items"]) == len({i["url"] for i in items.values()}) == 150
assert set(items) == set(range(1, 151))
assert [i for i, v in items.items() if v["entry"] == "standalone_url"] == [149, 150]
assert Counter(i["decision"] for i in items.values()) == packet["counts"]
for item in items.values():
    assert item["reason"] and item["title"] and item["url"].startswith(("https://", "http://"))
    if item["decision"] == "D":
        assert items[item["same_event_as"]]["decision"] != "D"
    if item["source"] != "parser_matched":
        assert not item.get("equity_gate") and item["materiality"] != "keep"


def key(title, body, published="2026-11-28", verified=True):
    return market.source_event_identity(dict(source_title=title, source_body=body, published=published, body_verified=verified))


stake = "SM은 하이업엔터테인먼트의 지분 74.6%를 100억원에 취득한다고 1일 공시했다."
deal = key("SM, 하이업엔터 인수 발표", stake)
assert deal and deal == key("SM엔터, 하이업엔터 지분 인수", "SM엔터는 신주 인수 방식으로 100억원 규모의 하이업엔터 지분 74.6%를 취득한다고 1일 공시했다.")
for edited in [stake.replace("74.6", "75.1"), stake.replace("100억", "120억")]:
    assert key("SM, 하이업엔터 인수 발표", edited) != deal
assert key("SM, 하이업엔터 인수 협상", stake) != deal
assert key("SM, 하이업엔터 인수 발표", stake, verified=False) != deal
fund = "금융권은 10조 7,600억 원 규모의 증권시장안정펀드 자금 납입을 개시했다."
call = key("증안펀드 납입 개시", fund)
assert call and call == key("증권시장안정펀드 납입 시작", fund.replace("7,600", "7천600"))
assert key("증안펀드 납입 이후 실제 주식 매입", fund) != call
ground = "GS는 28일 강원 동해시 북평제2산단에서 착공식을 열었다. 총 2.4GW 중 1단계 공사다."
ceremony = key("동해 데이터센터 첫 삽", ground)
assert ceremony and key("동해 AI센터 착공", "29일 발표에 따르면 전날 강원 동해시 북평제2산단에서 GS 착공식이 열렸다. 총 2.4GW 중 이번에 착공한 1단계 시설이다.", "2026-11-29") == ceremony
assert key("동해 데이터센터 2단계 착공", ground) != ceremony
assert key("별도 지역 데이터센터 착공", ground) != ceremony
assert key("동해 데이터센터 장비 신규 수주", ground) != ceremony

title = "미국 주식에 자금 유입"
flow = "이번 주 미국 주식형 펀드에 125억 달러의 신규 자금이 유입됐다고 운용 통계가 집계했다."
assert market.assess(title, flow).get("transmission_scope_reason") == "measured_fund_flow"
assert market.assess(title, flow.replace("유입됐다고", "유입된다고 가정하면")).get("transmission_scope_reason") != "measured_fund_flow"
assert market.assess(title, "")["disposition"] != "keep"
assert market.assess("전문기업 인수 결정", "제조사는 부품업체의 발행주식 5만 주를 전량 취득하기로 결정했다고 공시했다.").get("transmission_scope_reason") == "disclosed_full_acquisition"
assert market.assess("신주 12% 풀린다", "한국예탁결제원에 따르면 해당 기업 주식 40만주(발행주식 총수의 12%)가 전날 보호예수에서 풀렸다.").get("transmission_scope_reason") == "confirmed_share_unlock"
assert market.assess("회장이 밝힌 투자 후회", flow)["disposition"] == "exclude"
assert not market.headline_publicity_only("CEO의 투자 후회 이후 자사주 매입 결정")
assert market.headline_publicity_only("제조사 대표, 산업인의 날 동탑산업훈장")
assert market.headline_publicity_only("방송 신기술 시상식에 3억원 후원")
assert not market.headline_publicity_only("방송 신기술 공급계약 체결, 시상식에 3억원 후원")
for title_, body_, reason_ in (
    ("배우의 빌딩 재테크, 시세차익은", "배우가 개인 명의로 건물을 매입했다.", "personal_property_investment"),
    ("올해 수상한 이 펀드", "운용사의 상품은 베스트펀드로 선정됐다.", "fund_award_profile"),
    ("5900원 메뉴 판매량 경쟁", "이 회사는 신메뉴인 도시락의 판매량을 발표했다.", "retail_menu_sales_without_issuer_results"),
    ("[창업멘토링] 새 기업 이야기", "회사는 이번 프로그램 4기에 참여했다.", "startup_mentoring_profile"),
    ("[경제논단] 수출 기록, 성장 도약대", "경제 성과를 투자와 연결할 때 다음 성장을 뒷받침할 것이다.", "opinion_recap_without_new_market_event"),
    ("총리 실각 임박? 차기 연정 구상", "그가 총리에 오르면 정책에 변화가 생길 수 있다.", "conditional_political_profile"),
):
    assert market.assess(title_, body_)["reason"] == reason_
assert not market.publicity_without_business_change("분기 실적 발표, 5900원 메뉴 판매량도 증가", "신메뉴 도시락의 판매가 증가했고 부문 매출도 늘었다.")
assert not market.publicity_without_business_change("작년 수상한 펀드 환매 중단", "이 상품은 펀드대상을 받았다.")
show = "오후 8시 30분 방송되는 프로그램에서 연 매출 60억원을 올린 출연자를 만난다."
ceremony = "대표가 해외 시장 교류에 기여한 공로를 인정받아 시상식에 참석했다."
hearing = "현행 조례는 예산 200억원 이상인 산하기관의 후보자를 인사청문 대상으로 정한다."
retail = "신제품 출시 한 달 만에 초도 물량 7만 봉지가 완판돼 2억원의 매출을 기록했다."
for title_, body_, expected in (
    ("방송인이 밝힌 간식 취향", show, "broadcast_preview_not_issuer_results"),
    ("대표, 해외 리더십상 수상", ceremony, "ceremonial_recognition_not_new_investment"),
    ("시의회, 산하 기관장 인사청문 조례 개정", hearing, "appointment_eligibility_not_budget_change"),
    ("지난달 나온 과자 한 달 만에 완판", retail, "initial_retail_sellout_without_issuer_impact"),
):
    assert market.assess(title_, body_)["reason"] == expected
assert not market.publicity_without_business_change("방송사 분기 매출과 가이던스 발표", show)
assert not market.publicity_without_business_change("대표 리더십상 수상, 시설 투자 확정", ceremony)
assert not market.publicity_without_business_change("시의회 인사청문 조례와 별도로 항만 예산 증액", hearing)
assert not market.publicity_without_business_change("신제품 완판으로 이익 개선", retail + " 이 제품은 부문 매출의 30%를 차지했다.")
training = "도청은 공무원 70명을 대상으로 행정문서 작성 워크숍을 열었다. 향후 투자 유치 성과를 높이겠다고 말했다."
assert market.assess("도청, AI 행정 실무 교육 개최", training)["reason"] == "internal_public_staff_training_without_market_action"
assert not market.publicity_without_business_change("도청, AI 행정 실무 교육 개최", training + " 교육 업체와 12억원 위탁계약을 체결했다.")
assert not market.publicity_without_business_change("산업부, 반도체 인력 교육 지원 예산 확정", "내년부터 지원금을 지급한다.")
assert not market.publicity_without_business_change("총리 실각 임박? 별도로 원유 수출 동결", "차기 총리에 오르면 풀릴 수도 있다.")
dc_title = "태안에 AI 데이터센터 추진"
dc = "태안군은 1일 군청에서 가상클라우드, 미래전력 등 3개 기업과 180㎿ 규모 데이터센터 투자 업무협약을 체결했다. 건축비는 2조4천억원이다."
dc_key = key(dc_title, dc)
assert dc_key.startswith("source_event:v2:datacenter_investment_mou:")
assert dc_key == key(dc_title, dc.replace("180㎿", "180MW").replace("2조4천억", "2조 4000억").replace("업무협약을", "업무협약(MOU)을"))
for other in (dc.replace("180㎿", "220MW"), dc.replace("2조4천억", "2조8천억"), dc.replace("가상클라우드", "다른법인"), dc + " 이후 시공계약을 체결했다."):
    assert key(dc_title, other) != dc_key
assert key("태안 AI 데이터센터 착공식", dc) != dc_key
assert key(dc_title, dc, verified=False) != dc_key
war_title = "우크라 전선의 병사, 그 장면을 지금도 못 잊는다"
war_history = "2023년 우크라이나 전선에 있던 병사는 당시 추가 공격 명령이 내려졌다고 전했다."
assert market.assess(war_title, war_history, published="2026-12-01")["disposition"] == "exclude"
assert market.conflict_personal_account("A frontline veteran recalls the war")
assert not market.conflict_personal_account("우크라 병사의 회고와 별개로 정유 시설 가동 중단, 원유 공급 차질")
assert not market.conflict_personal_account("미 정부, 원유 수출 제재 발표")
old = market.assess("우크라이나 전선 추가 공격 보도", war_history, published="2026-12-01")
assert all(e["kind"] != "energy_geopolitics_or_supply_risk" for e in old["evidence"])
now = dt.datetime.fromisoformat("2026-11-28T17:00:00+09:00")
def article(title, body, slug):
    return dict(news=title, source_title=title, source_body=body, body_verified=True,
                published=now.isoformat(), telegram_core_fact=body, link="https://example.org/" + slug)
renew = "금융위원회는 26일 관계기관 회의를 개최했다. 유관기관은 현행 50조원+ 시장안정프로그램을 내년에도 연장해 운영하기로 결정했다."
renewal_a = article("50조원+α 시장안정프로그램 내년에도 가동", renew, "policy-a")
renewal_b = article("50조원+ 시장안정프로그램 연장", renew.replace("50조원+", "50조원+α"), "policy-b")
renew_key = market.source_event_identity(renewal_a)
assert renew_key.startswith("source_event:v2:fsc_market_stability_renewal:") and renew_key == market.source_event_identity(renewal_b)
for t, b in (
    ("50조원+ 시장안정프로그램 연장 검토", renew),
    ("50조원+ 시장안정프로그램 연장, 한도 증액도 확정", renew),
    ("50조원+ 시장안정프로그램 연장", renew + " 별도로 신규 채권을 추가 매입했다."),
    ("50조원+ 시장안정프로그램 연장", renew.replace("26일", "27일")),
    ("50조원+ 시장안정프로그램 연장", renew.replace("금융위원회", "다른 기관")),
    ("60조원+ 시장안정프로그램 연장", renew.replace("50조원", "60조원")),
    ("50조원+ 시장안정프로그램 연장", renew.replace("내년에도", "이번 분기까지")),
):
    assert key(t, b) != renew_key
assert key(renewal_a["source_title"], renew, verified=False) != renew_key
with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
    telegram.record_seen_alerts([renewal_a], now)
    fresh, skipped = telegram.filter_previously_seen_alerts([renewal_b], now + dt.timedelta(minutes=30), "live")
    assert not fresh and len(skipped) == 1
proofs = json.loads(telegram.VERIFIED_EVENT_ALIAS_PATH.read_text("utf-8"))["entries"]
proofs = [p for p in proofs if p["source_event_identity"].startswith("source_event:v2:fsc_market_stability_renewal:")]
assert {p["message_id"] for p in proofs} >= {4999, 5002}
for proof in proofs:
    old_receipt = dict(title=proof["source_title"], link=proof["link"], source_body_digest=proof["source_body_digest"],
                       first_seen_kst=proof["source_published_kst"])
    state = {"seen": {"old": dict(old_receipt)}}
    telegram.migrate_seen_verified_event_aliases(state)
    assert state["seen"]["old"].get("source_event_identity") == proof["source_event_identity"]
    state = {"seen": {"old": dict(old_receipt, source_body_digest="0"*64)}}
    telegram.migrate_seen_verified_event_aliases(state)
    assert "source_event_identity" not in state["seen"]["old"]
with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
    telegram.record_seen_alerts([article("SM, 하이업엔터 인수 발표", stake, "first")], now)
    repeat = article("SM엔터, 하이업엔터 지분 인수", "SM엔터는 신주 인수 방식으로 100억원 규모의 하이업엔터 지분 74.6%를 취득한다고 1일 공시했다.", "second")
    fresh, skipped = telegram.filter_previously_seen_alerts([repeat], now + dt.timedelta(hours=1), "live")
    assert not fresh and len(skipped) == 1
headline = "기관 자금 흐름 확인"
panel = "기사 읽어주기 다시듣기<br>글자크기 설정 닫기. 다른 기사의 본문에도 동일하게 적용 됩니다.<br>프린트<br>URL 복사<br>"
meta = f'<meta property="og:title" content="{headline}">'
assert not extract_article_detail(meta + "<div>" + panel * 6 + "</div>", headline)["body_verified"]

import gamejoa_preopen_news_radar_full_compact_runner as render

headline = "소비자물가 상승세 둔화, 근원물가는 더 올랐다"
survey = ("통계청이 3일 발표한 ‘2026년 9월 소비자물가 동향’에 따르면 지난달 소비자물가는 전년 동월 대비 2.1% 상승했다. "
          "식료품 및 에너지 제외지수는 2.4% 상승했다. 은행은 10월에 3%를 예상했다.")
report_a = article(headline, survey, "cpi-a")
report_b = article("석 달째 둔화한 물가…근원 상승", survey.replace("통계청이 3일", "국가데이터처가 이날"), "cpi-b")
report_a["telegram_core_fact"] = "은행은 10월에 금리가 3%에 이를 것으로 예상했다."
report_b["telegram_core_fact"] = "석 달째 소비자물가가 2%대에 머물렀다."
cpi_key = market.source_event_identity(report_a)
assert cpi_key.startswith("source_event:v2:korea_monthly_cpi:") and cpi_key == market.source_event_identity(report_b)
assert telegram.macro_release_theme(report_a) == telegram.macro_release_theme(report_b) == cpi_key
for t, b in ((headline, survey.replace("2.1%", "2.2%")), (headline, survey.replace("2.4%", "2.5%")),
             (headline, survey.replace("9월", "8월")), ("수정치: " + headline, survey),
             ("내달 " + headline + " 전망", survey), ("부산 " + headline, survey),
             ("미국 " + headline, survey), (headline, survey.replace("전년 동월 대비", "전월 대비"))):
    assert key(t, b) != cpi_key
assert not market.korea_cpi_release(headline, survey.replace("식료품 및 에너지", "농산물 및 석유류"))
release_core = render.verified_alert_core(dict(report_a, korean_business_news=True), headline)
assert all(x in release_core for x in ("9월", "2.1%", "2.4%")) and "10월" not in release_core
charge = "구단 직원이 자금을 본인 명의 계좌로 송금해 개인적으로 사용한 혐의로 기소됐다."
assert market.assess("지역 구단 직원 횡령 첫 재판", charge)["reason"] == "personal_embezzlement_not_securities_flow"
assert not market.publicity_without_business_change("상장사 횡령 첫 재판, 거래정지 공시", charge)
buy_title = "한빛산업, 1,200억 자사주 소각"
board = "한빛산업은 1일 이사회를 열고 1200억원 규모의 자기주식 취득을 의결했다고 밝혔다. 취득한 주식은 3개월 이내에 전량 매입한 뒤 소각할 예정이다."
old_policy = "한빛산업은 작년에 주주환원율을 30%로 하는 정책을 발표했다."
bb = article(buy_title, old_policy + " " + board, "buyback")
bb.update(korean_business_news=True, telegram_core_fact=old_policy)
fact = render.verified_alert_core(bb, buy_title)
assert all(t in fact for t in ("1200억원", "의결", "3개월", "예정")) and "30%" not in fact
assert not render.primary_headline_measure_core(buy_title, board.replace("한빛산업", "다른회사"))
assert not render.primary_headline_measure_core(buy_title, board.replace("1200억원", "800억원"))
assert not render.primary_headline_measure_core(buy_title + " 검토", board)
with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
    telegram.record_seen_alerts([report_a], now)
    fresh, skipped = telegram.filter_previously_seen_alerts([report_b], now + dt.timedelta(minutes=20), "live")
    assert not fresh and len(skipped) == 1
print("Attachment: 150 distinct URLs; source, financing, negative controls, duplicate and material-update regressions passed.")
