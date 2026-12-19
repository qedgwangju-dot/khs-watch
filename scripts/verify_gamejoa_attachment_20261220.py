"""Offline evidence, scope, repeat and revision checks. No production state or network."""
import datetime as dt
import json
import os
import tempfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import gamejoa_market_materiality as market
import gamejoa_preopen_news_radar_full_compact_runner as runner
import gamejoa_preopen_news_radar_telegram_runner as telegram
from khs_article_detail import extract_article_detail


path = Path(__file__).resolve().parents[1] / "data/gamejoa_attachment_quality_fixtures_20261220.json"
packet = json.loads(path.read_text("utf-8"))
items = {r["id"]: r for r in packet["items"]}
assert len(packet["items"]) == 69 and set(items) == set(range(1, 70))
assert len({r["url"] for r in items.values()}) == 68
assert items[64]["url"] == items[58]["url"]
assert Counter(r["decision"] for r in items.values()) == packet["counts"]
for row in items.values():
    assert row["title"] and row["reason"] and row["decision"] in packet["categories"]
    if row["decision"] == "D":
        assert items[row["same_event_as"]]["decision"] != "D"
    if row["decision"] == "P":
        assert row["source"] in {"parser_matched", "dart_viewer"} and len(row["body_sha256"]) == 64


def article(title, body, n=1):
    return dict(source_title=title, news=title, source_body=body, body_verified=True,
                korean_business_news=True, published="2026-12-19T10:00:00+09:00",
                link=f"https://www.yna.co.kr/view/fixture-{n}")


def key(title, body):
    return market.source_event_identity(article(title, body))


title = "국제유가 혼조 마감"
oil = "18일(현지시간) 뉴욕상업거래소에서 내년 1월 인도분 WTI 선물은 배럴당 0.31달러(0.38%) 내린 82.25달러에 장을 마감했다."
other = "18일(현지 시간) 뉴욕상업거래소에서 1월 인도분 WTI 선물 종가는 배럴당 82.25달러로 전장보다 0.31달러 하락했다."
identity = key(title, oil)
assert identity.startswith("source_event:v2:wti_settlement:") and identity == key("WTI 하락", other)
for revised in (other.replace("82.25", "82.15"), other.replace("1월", "2월"), other.replace("18일", "17일")):
    assert key("WTI 하락", revised) != identity
assert key("국제유가 주간 마감", other) != identity
assert not market.wti_close_terms(oil.replace("(0.38%) 내린 82.25달러에", " 내린 수준에서"))

now = dt.datetime.fromisoformat("2026-12-19T10:00:00+09:00")
with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), \
        patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
    telegram.record_seen_alerts([article(title, oil)], now)
    for price, keep in (("82.25", False), ("82.15", True)):
        candidate = article("WTI 하락", other.replace("82.25", price), 2)
        fresh, skipped = telegram.filter_previously_seen_alerts([candidate], now + dt.timedelta(hours=2))
        assert bool(fresh) == keep and bool(skipped) != keep

rebase = "국가데이터처는 2025년 기준 소비자물가지수 개편 결과를 발표했다. 대표 품목은 460개에서 471개로 늘었다."
assert key("소비자물가 개편", rebase).startswith("source_event:v2:korea_cpi_rebase:")
assert key("소비자물가 개편", rebase) != key("소비자물가 개편", rebase.replace("471", "472"))
appeal = "트럼프는 18일(현지시간) 이란 해상 봉쇄를 지속하기 위해 국방수권법 통과를 촉구했다."
assert key("트럼프, 이란 봉쇄 국방수권법 촉구", appeal).startswith("source_event:v2:iran_blockade_ndaa_appeal:")
assert key("트럼프, 이란 국방수권법 서명", appeal) != key("트럼프, 이란 국방수권법 촉구", appeal)
capex = "가나다전자는 반도체용 제품 생산설비 및 부대시설에 5,100억원을 투자하기로 결정했다고 18일 공시했다. 투자 기간은 2030년 9월까지다."
investment = key("가나다전자, 반도체 증설", capex)
assert investment.startswith("source_event:v2:semiconductor_facility_decision:")
assert investment == key("가나다전자, 올해 누적 투자", capex.replace("5,100", "5100") + " 누적 투자는 2조원이다.")
assert investment != key("가나다전자, 반도체 투자", capex.replace("2030", "2031"))

chip = "삼성전자는 주요 기판 공급사들과 DDR5 패키지 기판 가격을 13% 안팎 인상하기로 합의했다."
peer = "SK하이닉스도 기판 업체와 추가 인상 폭을 협의 중이다."
both = f"{chip} 업계의 주목을 받는 분야다. {peer}"
chip_title = "삼성·SK 기판값 인상"
assert runner.primary_headline_measure_core(chip_title, both) == f"{chip} {peer}"
assert key(chip_title, both).startswith("source_event:v2:substrate:")
assert key(chip_title, both) != key(chip_title, both.replace("13%", "14%"))
assert key(chip_title, both) != key(chip_title, both.replace("협의 중이다", "확정했다"))
wind_title = "가나다, 해상풍력 조사업무 용역계약 체결"
wind = ("가나다(123456)가 계열회사 바다풍력과 125억원 규모의 해상풍력 조사업무 용역계약을 체결했다고 8일 공시했다. "
        "계약금액은 최근 매출액 650억원 대비 19.23%에 해당한다. 계약기간은 2026년 12월 8일부터 2027년 5월 31일까지다.")
service_key = key(wind_title, wind)
assert service_key.startswith("source_event:v2:service_contract:")
core = runner.primary_headline_measure_core(wind_title, wind)
assert all(s in core for s in ("125억원", "19.23%", "2027년 5월 31일", "바다풍력")) and "650억원" not in core
assert key(wind_title, wind.replace("5월", "6월")) != service_key
for missing in (wind.replace("125억원", "미공개"), wind.replace("19.23%", "1.23%"), wind.replace("체결했다고", "검토한다고")):
    assert not market.material_service_contract(wind_title, missing)
filing = "A사는 지난 4일 마감된 분기보고서(Form 10-Q)를 기한 내 제출하지 못했다고 공시했다."
assert market.packet_market_evidence("A사 분기보고서 미제출", filing)[3] == "missed_reporting_deadline"
assert not market.packet_market_evidence("A사 분기보고서 미제출", filing.replace("공시했다", "알려졌으나 회사가 부인했다"))
assert market.assess("A사 분기보고서 추가 연기 가능성", filing)["disposition"] != "keep"
quarter = "가나다가 지난 18일 마감된 분기보고서(Form 10-Q)를 기한 내 제출하지 못했다고 보도했다."
reaction = ("가나다 시가총액이 분기보고서 제출 지연 여파로 하루 새 1200억달러 줄었다. "
            "가나다 주가는 18일(현지시간) 뉴욕증시에서 하락 마감했다. 가나다는 장 마감 뒤 SEC에 분기보고서 지연을 신고했다.")
delay = key("가나다, 분기보고서 지연", quarter)
assert delay.startswith("source_event:v2:quarterly_filing_delay:") and key("가나다 시총 증발", reaction) == delay
assert key("가나다 분기보고서 제출 완료", quarter) != delay
assert key("가나다, 분기보고서 지연", quarter.replace("18일", "19일")) != delay
conversion = "가나다가 나래의 전환사채(CB)를 지난 4월 인수해 올해 9월 보통주로 전환한 것으로 확인됐다."
assert runner.primary_headline_measure_core("가나다, 나래 CB 인수·전환", conversion) == conversion
assert market.assess("국중박, 관람객 급증", "관람객과 굿즈 매출이 각각 40% 늘었다.")["disposition"] == "exclude"
assert market.assess("수구 대표팀 경기 취소", "러시아 제재와 관련해 대표팀이 경기를 거부했다.")["disposition"] == "exclude"
assert not market.foreground_noise_reason("경기 중계권 공급계약 체결", "방송사가 중계권을 확보했다.")
kospi = "코스피 공매도 순보유 잔고는 3일 16조2192억원으로 전주 대비 1조47억원이 늘었다."
assert runner.primary_headline_measure_core("코스피 공매도 잔고 증가", kospi.replace("코스피", "코스닥") + " " + kospi) == kospi

url = "https://www.metroseoul.co.kr/article/fixture"
assert runner.korean_business_publisher({"link": url}) == "메트로신문"
assert runner.korean_business_publisher({"link": "https://example.org/?via=seoul.co.kr"}) != "서울신문"
html = (f'<title>{chip_title}</title><div class="byline-set01">2026-12-19 14:01:03</div>'
        f'<div class="article-txt-contents"><p>{chip}</p><p>{peer}</p></div>'
        f'<article>{"관련기사 추천 기사입니다. " * 50}</article>')
detail = extract_article_detail(html, listing_title=chip_title, source_url=url)
assert chip in detail["body"] and "관련기사" not in detail["body"]
assert detail["published_kst"] == "2026-12-19T14:01:03+09:00"
print("GAMEJOA: 69 items, scoped facts, changed terms and persisted dedup OK")
