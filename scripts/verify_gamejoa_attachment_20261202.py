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
with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
    telegram.record_seen_alerts([article("SM, 하이업엔터 인수 발표", stake, "first")], now)
    repeat = article("SM엔터, 하이업엔터 지분 인수", "SM엔터는 신주 인수 방식으로 100억원 규모의 하이업엔터 지분 74.6%를 취득한다고 1일 공시했다.", "second")
    fresh, skipped = telegram.filter_previously_seen_alerts([repeat], now + dt.timedelta(hours=1), "live")
    assert not fresh and len(skipped) == 1
headline = "기관 자금 흐름 확인"
panel = "기사 읽어주기 다시듣기<br>글자크기 설정 닫기. 다른 기사의 본문에도 동일하게 적용 됩니다.<br>프린트<br>URL 복사<br>"
meta = f'<meta property="og:title" content="{headline}">'
assert not extract_article_detail(meta + "<div>" + panel * 6 + "</div>", headline)["body_verified"]
print("Attachment: 150 distinct URLs; source, financing, negative controls, duplicate and material-update regressions passed.")
