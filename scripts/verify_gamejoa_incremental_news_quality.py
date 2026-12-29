#!/usr/bin/env python3
"""Original-body replay plus negative/positive source-event regressions."""

import copy
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Keep the suite's many independent patterns cached; matching behavior is unchanged.
re._MAXCACHE = 20000

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gamejoa_preopen_news_radar_fda_quality_runner as production
import gamejoa_market_materiality as materiality
import verify_gamejoa_generated_report as generated_guard

radar = production.runner
telegram = radar.telegram
ROOT = Path(__file__).resolve().parent.parent
NOW = dt.datetime(2026, 10, 5, 18, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
FIXTURE = json.loads((ROOT / "data/gamejoa_incremental_news_fixtures_20261005.json").read_text(encoding="utf-8"))
CASES = {case["id"]: case for case in FIXTURE["cases"]}
LIVE_FIXTURE = json.loads((ROOT / "data/gamejoa_live_selection_fixtures_20261005.json").read_text(encoding="utf-8"))
LIVE_CASES = {case["id"]: case for case in LIVE_FIXTURE["cases"]}
FOREGROUND_FIXTURE = json.loads((ROOT / "data/gamejoa_foreground_selection_fixtures_20261005.json").read_text(encoding="utf-8"))
FOREGROUND_CASES = {case["id"]: case for case in FOREGROUND_FIXTURE["cases"]}
RUNTIME_FIXTURE = json.loads((ROOT / "data/gamejoa_runtime_selection_fixtures_20261005.json").read_text(encoding="utf-8"))
RUNTIME_CASES = {case["id"]: case for case in RUNTIME_FIXTURE["cases"]}
REPORTED_FIXTURE = json.loads((ROOT / "data/gamejoa_reported_event_fixtures_20261005.json").read_text(encoding="utf-8"))
REPORTED_CASES = {case["id"]: case for case in REPORTED_FIXTURE["cases"]}
EQUIVALENCE_FIXTURE = json.loads((ROOT / "data/gamejoa_event_equivalence_fixtures_20261005.json").read_text(encoding="utf-8"))
EQUIVALENCE_CASES = {case["id"]: case for case in EQUIVALENCE_FIXTURE["cases"]}
DECISION_FIXTURE = json.loads((ROOT / "data/gamejoa_decision_focus_fixtures_20261005.json").read_text(encoding="utf-8"))
DECISION_CASES = {case["id"]: case for case in DECISION_FIXTURE["cases"]}
NOISE_FIXTURE = json.loads((ROOT / "data/gamejoa_market_noise_fixtures_20261005.json").read_text(encoding="utf-8"))
NOISE_CASES = {case["id"]: case for case in NOISE_FIXTURE["cases"]}
BROKER_FIXTURE = json.loads((ROOT / "data/gamejoa_broker_report_fixtures_20261006.json").read_text(encoding="utf-8"))
BROKER_CASES = {case["id"]: case for case in BROKER_FIXTURE["cases"]}
FINAL_RUNTIME_FIXTURE = json.loads((ROOT / "data/gamejoa_final_runtime_fixtures_20261006.json").read_text(encoding="utf-8"))
FINAL_RUNTIME_CASES = {case["id"]: case for case in FINAL_RUNTIME_FIXTURE["cases"]}
FOLLOWON_FIXTURE = json.loads((ROOT / "data/gamejoa_followon_runtime_fixtures_20261006.json").read_text(encoding="utf-8"))
FOLLOWON_CASES = {case["id"]: case for case in FOLLOWON_FIXTURE["cases"]}
EQUITY_FOREGROUND_FIXTURE = json.loads((ROOT / "data/gamejoa_equity_foreground_fixtures_20261006.json").read_text(encoding="utf-8"))
EQUITY_FOREGROUND_CASES = {case["id"]: case for case in EQUITY_FOREGROUND_FIXTURE["cases"]}
SOURCE_PRECISION_FIXTURE = json.loads((ROOT / "data/gamejoa_source_precision_fixtures_20261006.json").read_text(encoding="utf-8"))
SOURCE_PRECISION_CASES = {case["id"]: case for case in SOURCE_PRECISION_FIXTURE["cases"]}
INTRADAY_SCOPE_FIXTURE = json.loads((ROOT / "data/gamejoa_intraday_scope_fixtures_20261006.json").read_text(encoding="utf-8"))
INTRADAY_SCOPE_CASES = {case["id"]: case for case in INTRADAY_SCOPE_FIXTURE["cases"]}
DELIVERY_SCOPE_FIXTURE = json.loads((ROOT / "data/gamejoa_delivery_scope_fixtures_20261006.json").read_text(encoding="utf-8"))
DELIVERY_SCOPE_CASES = {case["id"]: case for case in DELIVERY_SCOPE_FIXTURE["cases"]}
POSTDEPLOY_SCOPE_FIXTURE = json.loads((ROOT / "data/gamejoa_postdeploy_market_scope_fixtures_20261006.json").read_text(encoding="utf-8"))
POSTDEPLOY_SCOPE_CASES = {case["id"]: case for case in POSTDEPLOY_SCOPE_FIXTURE["cases"]}
FINAL_SCOPE_FIXTURE = json.loads((ROOT / "data/gamejoa_final_scope_fixtures_20261006.json").read_text(encoding="utf-8"))
FINAL_SCOPE_CASES = {case["id"]: case for case in FINAL_SCOPE_FIXTURE["cases"]}
PROGRAM_SCOPE_FIXTURE = json.loads((ROOT / "data/gamejoa_program_scope_fixtures_20261006.json").read_text(encoding="utf-8"))
PROGRAM_SCOPE_CASES = {case["id"]: case for case in PROGRAM_SCOPE_FIXTURE["cases"]}
POLICY_SCOPE_FIXTURE = json.loads((ROOT / "data/gamejoa_policy_scope_fixtures_20261006.json").read_text(encoding="utf-8"))
POLICY_SCOPE_CASES = {case["id"]: case for case in POLICY_SCOPE_FIXTURE["cases"]}
EXECUTION_SCOPE_FIXTURE = json.loads((ROOT / "data/gamejoa_execution_scope_fixtures_20261006.json").read_text(encoding="utf-8"))
EXECUTION_SCOPE_CASES = {case["id"]: case for case in EXECUTION_SCOPE_FIXTURE["cases"]}
FOREGROUND_TERMS_FIXTURE = json.loads((ROOT / 'data/gamejoa_foreground_terms_fixtures_20261006.json').read_text(encoding='utf-8'))
FOREGROUND_TERMS_CASES = {case['id']: case for case in FOREGROUND_TERMS_FIXTURE['cases']}
MATERIAL_EXECUTION_FIXTURE = json.loads((ROOT / 'data/gamejoa_material_execution_fixtures_20261006.json').read_text(encoding='utf-8'))
MATERIAL_EXECUTION_CASES = {case['id']: case for case in MATERIAL_EXECUTION_FIXTURE['cases']}
HEARING_SPECULATION_FIXTURE = json.loads((ROOT / 'data/gamejoa_hearing_speculation_fixtures_20261006.json').read_text(encoding='utf-8'))
HEARING_SPECULATION_CASES = {case['id']: case for case in HEARING_SPECULATION_FIXTURE['cases']}
HEADLINE_TERMS_FIXTURE = json.loads((ROOT / 'data/gamejoa_headline_terms_fixtures_20261006.json').read_text(encoding='utf-8'))
HEADLINE_TERMS_CASES = {case['id']: case for case in HEADLINE_TERMS_FIXTURE['cases']}
CONSUMER_SCOPE_FIXTURE = json.loads((ROOT / 'data/gamejoa_consumer_scope_fixtures_20261006.json').read_text(encoding='utf-8'))
CONSUMER_SCOPE_CASES = {case['id']: case for case in CONSUMER_SCOPE_FIXTURE['cases']}
PRIMARY_EVENT_FIXTURE = json.loads((ROOT / 'data/gamejoa_primary_event_scope_fixtures_20261006.json').read_text(encoding='utf-8'))
PRIMARY_EVENT_CASES = {case['id']: case for case in PRIMARY_EVENT_FIXTURE['cases']}
LOCAL_SCOPE_FIXTURE = json.loads((ROOT / 'data/gamejoa_local_scope_fixtures_20261006.json').read_text(encoding='utf-8'))
LOCAL_SCOPE_CASES = {case['id']: case for case in LOCAL_SCOPE_FIXTURE['cases']}
FOREIGN_SALES_FIXTURE = json.loads((ROOT / 'data/gamejoa_foreign_sales_scope_fixtures_20261006.json').read_text(encoding='utf-8'))
FOREIGN_SALES_CASES = {case['id']: case for case in FOREIGN_SALES_FIXTURE['cases']}
FOREGROUND_RECAP_FIXTURE = json.loads((ROOT / 'data/gamejoa_foreground_recap_fixtures_20261006.json').read_text(encoding='utf-8'))
FOREGROUND_RECAP_CASES = {case['id']: case for case in FOREGROUND_RECAP_FIXTURE['cases']}
ACTUAL_MARKET_FIXTURE = json.loads((ROOT / 'data/gamejoa_actual_market_scope_fixtures_20261006.json').read_text(encoding='utf-8'))
ACTUAL_MARKET_CASES = {case['id']: case for case in ACTUAL_MARKET_FIXTURE['cases']}
SOURCE_BINDING_FIXTURE = json.loads((ROOT / 'data/gamejoa_source_binding_fixtures_20261006.json').read_text(encoding='utf-8'))
SOURCE_BINDING_CASES = {case['id']: case for case in SOURCE_BINDING_FIXTURE['cases']}
PRIMARY_SUMMARY_FIXTURE = json.loads((ROOT / 'data/gamejoa_primary_summary_fixtures_20261006.json').read_text(encoding='utf-8'))
PRIMARY_SUMMARY_CASES = {case['id']: case for case in PRIMARY_SUMMARY_FIXTURE['cases']}
CONTRACT_BYLINE_CASE = json.loads((ROOT / 'data/gamejoa_contract_byline_fixture_20261006.json').read_text(encoding='utf-8'))
PACKET_QUALITY_CASES = {case['id']: case for case in json.loads(
    (ROOT / 'data/gamejoa_packet_quality_fixtures_20261006.json').read_text(encoding='utf-8'))['cases']}
ATTACHMENT_QUALITY_20261010 = json.loads(
    (ROOT / 'data/gamejoa_attachment_quality_fixtures_20261010.json').read_text(encoding='utf-8'))
ATTACHMENT_QUALITY_20261011 = json.loads(
    (ROOT / 'data/gamejoa_attachment_quality_fixtures_20261011.json').read_text(encoding='utf-8'))
ATTACHMENT_QUALITY_20261015 = json.loads(
    (ROOT / 'data/gamejoa_attachment_quality_fixtures_20261015.json').read_text(encoding='utf-8'))
ATTACHMENT_TRIAGE_20261013 = [
    line.split('\t')
    for line in (ROOT / 'data/gamejoa_market_attachment_triage_20261013.tsv').read_text(encoding='utf-8').splitlines()[1:]
]
HEADLINE_ANCHOR_FIXTURE = json.loads((ROOT / 'data/gamejoa_headline_anchor_fixtures_20261006.json').read_text(encoding='utf-8'))
HEADLINE_ANCHOR_CASES = {case['id']: case for case in HEADLINE_ANCHOR_FIXTURE['cases']}
LIVE_NOW = NOW.replace(hour=19)
ACKNOWLEDGED_QUALITY_FIXTURE = json.loads(
    (ROOT / 'data/gamejoa_acknowledged_quality_fixtures_20261013.json').read_text(encoding='utf-8'))
ACKNOWLEDGED_QUALITY_CASES = {case['id']: case for case in ACKNOWLEDGED_QUALITY_FIXTURE['cases']}
CONTRACT_BODY = "AMD는 삼성전자와 2027년 데이터센터용 인공지능(AI) 반도체 공동개발을 위한 100억원 규모의 공급 계약을 체결했다고 밝혔다."
ADDITIONAL_FACT = " AMD는 해당 공급 계약을 위한 반도체 설비투자 예산 500억원을 확정했다고 공시했다."
PUBLISHERS = {"yna.co.kr": "연합뉴스", "hankyung.com": "한국경제", "etnews.com": "전자신문",
              "chosun.com": "조선비즈", "mk.co.kr": "매일경제", "newsis.com": "뉴시스"}


def alert(title="AMD·삼성전자, AI 반도체 공급 계약 체결", body=CONTRACT_BODY, url="https://www.etnews.com/20261005009901"):
    return {"news": title, "source_title": title, "original_news": title, "source_body": body,
            "source_abstract": body, "telegram_core_fact": body, "body_verified": True,
            "korean_business_news": True, "published": NOW.isoformat(), "publisher": "전자신문", "link": url}


def classify(case, now=NOW):
    return production.contract.strict.classify({
        "title": case["title"], "source_title": case["title"], "source_body": case["body"],
        "source_abstract": case["body"], "body_verified": True, "layer": "trusted",
        "published": dt.datetime.fromisoformat(case["published"]), "link": case["url"],
        "publisher": next((name for host, name in PUBLISHERS.items() if host in case["url"]), ""),
    }, now)


def eligible(title, body):
    assessment = materiality.assess(title, body)
    return assessment["disposition"] == "keep" and assessment["priority"] >= 2


def replay():
    rows = []
    for case in FIXTURE["cases"]:
        candidate = classify(case)
        with patch.object(radar.base, "kst_now", return_value=NOW):
            selected = radar.quality_display_alerts([candidate], 30) if candidate else []
        rows.append({"id": case["id"], "url": case["url"], "expected_keep": case["expected_keep"],
                     "selected": bool(selected), "core": selected[0]["telegram_core_fact"] if selected else "",
                     "core_errors": radar.source_core_fact_errors(selected[0]) if selected else [],
                     "reason": candidate.get("_exclusion_reason") if candidate else "classifier_not_eligible"})
    return rows


class IncrementalNewsTests(unittest.TestCase):
    def headline_anchor_alert(self, key):
        case = HEADLINE_ANCHOR_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def assert_source_bound_core(self, title, body, expected_terms):
        item = alert(title, body)
        core = radar.verified_alert_core(item, title)
        self.assertTrue(core)
        self.assertTrue(radar.core_sentence_is_complete(core), core)
        self.assertLessEqual(len(core), radar.GAMEJOA_CORE_MAX_CHARS, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}), core)
        for term in expected_terms:
            self.assertIn(term, core)
        return core

    def test_openai_revenue_gap_core_covers_amount_basis_and_ai_market_reaction(self):
        title = '오픈AI 매출 680억달러 아닌 500억달러…엔비디아 등 AI주 동반 하락'
        body = (
            '오픈AI는 최근 투자자들에게 9월 말 기준 연환산 매출이 약 500억달러에 도달했다고 밝혔다. '
            '이는 지난달 말 널리 알려진 680억달러보다 180억달러 적은 규모다. '
            '기존 680억달러에는 오픈AI 파트너사의 총매출까지 포함돼 있었다. '
            '실제 매출이 감소한 것은 아니며, 관련 보도 뒤 엔비디아와 오라클 등 AI 관련주가 동반 하락했다.'
        )
        core = self.assert_source_bound_core(
            title, body, ('500억달러', '680억달러', '180억달러', '협력사 매출 인식 차이', '실제 매출 감소는 아니라고', '관련 AI주는 하락')
        )
        self.assertNotIn('77%', core)
        old_core = '오픈AI의 3분기 전체 연환산 매출 증가율은 77%였다.'
        self.assertIn(
            'headline_actor_population_period_or_standard_mismatch',
            radar.source_core_fact_errors({**alert(title, body), 'telegram_core_fact': old_core}),
        )

        live_title = '"매출 27조원 부풀렸나"…오픈AI 실적에 AI 수익성 의문 재점화'
        live_body = (
            '지난달 말 기준 회사의 연 매출이 500억달러(약 672조원)에 근접한 것으로 확인됐다. '
            '이는 앞서 시장에 알려진 오픈AI의 매출 규모 700억달러 대비 29% 낮은 수치로, '
            '회사 실제 매출이 시장에 알려진 것보다 200억달러나 적은 것이다. '
            '소식통은 투자자들이 앤트로픽의 연환산 매출과 직접 비교할 수치를 산출하는 과정에서 '
            '오픈AI 실적 정보가 와전돼 공유된 것 같다며, 오픈AI가 의도적으로 매출을 부풀린 것은 아니라고 설명했다. '
            '앤트로픽은 클라우드 제공업체를 통한 판매액 전부를 매출로 잡고 수수료를 비용 처리하지만, '
            '오픈AI는 협력 업체를 통한 판매액 중 자사에 유입되는 금액만 매출로 분류한다. '
            '기술주 중심의 나스닥100지수는 이날 1.39% 하락 마감했고 엔비디아는 2.9% 하락했다.'
        )
        live_core = radar.source_headline_event_fact(live_title, live_body)
        for term in ('500억달러', '700억달러', '200억달러', '와전', '고의 부풀리기는 아니라고', '나스닥100은 1.39%', '엔비디아는 2.9%'):
            self.assertIn(term, live_core, live_core)
        self.assertNotIn('672조원', live_core)
        self.assertLessEqual(len(live_core), radar.GAMEJOA_CORE_MAX_CHARS, live_core)
        self.assertFalse(radar.source_core_fact_errors({**alert(live_title, live_body), 'telegram_core_fact': live_core}))
        live_old_core = '이런 차이점을 고려하지 않고 투자자들이 두 회사의 매출을 비교하는 과정에서 오픈AI의 연 매출이 400억달러로 산출됐다.'
        self.assertIn(
            'headline_actor_population_period_or_standard_mismatch',
            radar.source_core_fact_errors({**alert(live_title, live_body), 'telegram_core_fact': live_old_core}),
        )
        live_item = {
            **alert(live_title, live_body, 'https://www.mt.co.kr/world/2026/10/09/2026100910041270366'),
            'published': '2026-10-09T10:04:00+09:00',
            'telegram_core_fact': live_core,
        }
        with patch.object(radar.base, 'kst_now', return_value=NOW.replace(day=9, hour=17)), patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            selected = radar.quality_display_alerts([live_item], 10)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]['telegram_core_fact'], live_core)
        snapshot = {"rates": {"USD": {"value": 1400.0, "status": "일일 기준", "reference_time_kst": "2026-10-08 일일 기준", "query_time_kst": NOW.isoformat(), "source": "test", "url": "https://example.test/fx"}}}
        conversion = radar.build_alert_fx_conversion(
            {**alert(live_title, live_body), "telegram_core_fact": live_core}, snapshot, NOW
        )
        converted = radar.compact_converted_core(live_core, conversion, limit=radar.GAMEJOA_CORE_MAX_CHARS)
        self.assertIn('500억달러(약 70조원)', converted)
        self.assertNotIn('672조원', converted)

    def test_samsung_record_result_core_keeps_actual_result_price_direction_and_flow(self):
        title = "엔비디아 넘어선 '분기 영업익 100조' 삼성전자…내년 전망도 밝은데 주가만 반대로 간다"
        body = (
            '삼성전자가 분기 영업이익 100조원을 처음 넘어섰다. 영업이익은 107조4000억원까지 늘었다. '
            '삼성전자는 이날 올해 3분기 연결 기준 매출 195조원, 영업이익 107조4000억원의 잠정 실적을 발표했다. '
            '삼성전자는 사상 최대 실적을 발표한 8일 2% 넘게 하락했다. '
            '삼성전자는 이날 26만2000원에 거래를 마쳐 전날보다 2.42% 하락했다. '
            '외국인과 기관이 순매도에 나선 반면 개인투자자는 순매수했다.'
        )
        core = self.assert_source_bound_core(
            title, body, ('107조4000억원', '사상 최대', '8일', '2.42% 하락', '외국인·기관 순매도', '개인 순매수')
        )
        old_core = '최근 분기 약 85조원의 영업이익을 기록한 엔비디아보다도 많은 규모다.'
        self.assertIn(
            'headline_actor_population_period_or_standard_mismatch',
            radar.source_core_fact_errors({**alert(title, body), 'telegram_core_fact': old_core}),
        )

    def test_sk_hynix_preview_core_does_not_substitute_samsung_intro(self):
        title = "'꿈의 영업익' 달성한 K-메모리…SK하이닉스로 바통이을까"
        body = (
            '삼성전자가 국내 기업 최초로 100조원이 넘는 분기 영업이익을 기록한 가운데 '
            '이달 말 예정된 SK하이닉스 실적에도 관심이 쏠린다. '
            'SK하이닉스는 이달 28일 또는 29일에 올해 3분기 실적을 발표한다. '
            '증권사 8곳의 전망치 집계 결과 SK하이닉스의 올해 3분기 영업이익 컨센서스(시장 평균 전망치)는 '
            '74조3천433억원이다. 일부 증권사들은 78∼80%의 영업이익률을 전망했다.'
        )
        core = self.assert_source_bound_core(
            title, body, ('SK하이닉스', '증권사 8곳', '74조3천433억원', '78~80%', '10월 28~29일')
        )
        old_core = '삼성전자가 분기 영업이익 100조원을 넘긴 가운데 SK하이닉스 실적에도 관심이 쏠린다.'
        self.assertIn(
            'headline_actor_population_period_or_standard_mismatch',
            radar.source_core_fact_errors({**alert(title, body), 'telegram_core_fact': old_core}),
        )

    def test_october_ninth_honam_site_visit_reprints_select_once_with_schedule_qualified_core(self):
        newis_title = "'호남 반도체' 부지 둘러본 최태원 SK회장 \"빠르게 착공\"(종합)"
        newis_body = (
            '최태원 SK그룹 회장은 9일 호남권 반도체 국가산업단지 부지를 방문했다. '
            '현재까지는 용인(클러스터)의 한 3분의 2 정도 사이즈 계획을 갖고 있다. '
            '땅이 더 있고 수요가 더 있다면 이쪽이 더 커질 것도 충분히 예상하고 있다. '
            '착공 시점은 답을 못하지만 용수와 전력이 늦는다 하더라도 타이밍을 빨리 맞출 수만 있으면 먼저 들어가겠다고 말했다.'
        )
        etoday_title = '최태원 회장 “호남 반도체 기지, 용인보다 클 수도”…SK ‘투트랙 증설’ 시사'
        etoday_body = (
            '최태원 SK그룹 회장은 9일 호남권 반도체 국가산업단지 후보지를 처음 찾았다. '
            '현재까지 들어온 계획은 용인의 한 3분의 2 정도 사이즈이며, 땅이 더 있고 수요가 더 있다면 '
            '이쪽이 더 커질 것도 충분히 예상한다고 밝혔다. 정확한 착공 시점은 추가 검토가 필요하지만 '
            '전력과 용수 공급 일정이 다소 늦어지더라도 공사를 먼저 시작할 수 있다는 입장이다.'
        )
        first_core = radar.source_headline_event_fact(newis_title, newis_body)
        second_core = radar.source_headline_event_fact(etoday_title, etoday_body)
        self.assertTrue(first_core)
        self.assertEqual(first_core, second_core)
        for term in ('현재 용인의 약 3분의 2 규모', '부지·수요에 따라 확대', '구체적인 착공 시점은 미정', '전력·용수 구축이 늦어져도 먼저 착공하겠다고 밝혔다'):
            self.assertIn(term, first_core)
        candidates = [
            {**alert(newis_title, newis_body, 'https://www.newsis.com/view/NISX20261009_0003820200'), 'published': '2026-10-09T16:02:00+09:00'},
            {**alert(etoday_title, etoday_body, 'https://www.etoday.co.kr/news/view/2634162'), 'published': '2026-10-09T15:30:00+09:00'},
        ]
        with patch.object(radar.base, 'kst_now', return_value=NOW.replace(day=9, hour=17)), patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            selected = radar.quality_display_alerts(candidates, 10)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]['telegram_core_fact'], first_core)
        self.assertFalse(radar.source_core_fact_errors(selected[0]))

    def test_legacy_honam_site_visit_receipt_suppresses_cross_run_reprint(self):
        old_title = '최태원 "호남 반도체 공장, 용인 3분의 2 규모…최대한 빨리 건설"'
        old_body = (
            '최태원 SK그룹 회장이 호남권 반도체 생산거점을 용인 반도체 클러스터의 3분의 2 규모로 계획한다고 밝혔다. '
            '빠르게 늘어나는 반도체 수요에 대응하기 위해 최대한 신속하게 건설하겠다고 강조했다. '
            '땅과 수요가 더 있으면 규모를 키우고, 필요하면 용인과 광주에서 병행 건설할 수 있다고 말했다. '
            '전력과 용수 공급이 늦어져도 공사를 먼저 시작할 수 있지만 구체적인 착공 시점은 제시하지 않았다.'
        )
        old_core = '빠르게 늘어나는 반도체 수요에 대응하기 위해 여건이 갖춰지는 대로 최대한 신속하게 건설하겠다는 의지도 강조했다.'
        new_title = '최태원 "전력·용수 늦어도 먼저 착공"…호남 반도체 속도전'
        new_body = (
            '최 회장은 9일 호남 반도체 클러스터 조성 예정지를 방문했다. '
            '현재까지는 용인의 한 3분의 2 정도 사이즈를 계획하고 있으며, 땅이 더 있고 수요가 더 있다면 '
            '이쪽이 더 커질 수도 있다고 말했다. 전력·용수 등 기반시설 공급이 늦어지더라도 '
            '타이밍을 맞출 수 있으면 공사를 먼저 시작할 수 있다고 밝혔다. '
            '구체적인 착공 시점은 추가 검토가 필요하다고 설명했다.'
        )
        old = alert(old_title, old_body, 'https://www.edaily.co.kr/News/Read?newsId=02702726645611280')
        old.update(published='2026-10-09T15:54:00+09:00', telegram_core_fact=old_core)
        current = alert(new_title, new_body, 'https://www.hankyung.com/article/202610092757h')
        current.update(
            source_title=new_title,
            published='2026-10-09T16:18:00+09:00',
            telegram_core_fact=radar.source_headline_event_fact(new_title, new_body),
        )
        self.assertNotEqual(old['telegram_core_fact'], current['telegram_core_fact'])
        old_identity = materiality.source_event_identity(old)
        self.assertEqual(old_identity, materiality.source_event_identity(current))
        completed = alert(
            '최태원, 호남 반도체 팹 투자 이사회 승인…착공 확정',
            'SK하이닉스 이사회가 호남 반도체 팹 투자를 승인하고 착공을 확정했다.',
            'https://www.yna.co.kr/view/AKR20261010000000003',
        )
        completed.update(source_title=completed['news'], published='2026-10-10T09:00:00+09:00')
        self.assertNotEqual(old_identity, materiality.source_event_identity(completed))
        now = dt.datetime(2026, 10, 9, 17, 13, tzinfo=NOW.tzinfo)
        sent_at = dt.datetime(2026, 10, 9, 16, 33, tzinfo=NOW.tzinfo)
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'), \
                patch.object(radar.base, 'kst_now', return_value=now), \
                patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            legacy_receipt = {
                'title': old_title,
                'source_title': old_title,
                'link': old['link'],
                'first_seen_kst': sent_at.isoformat(),
                'last_seen_kst': sent_at.isoformat(),
                'lanes': {'live': sent_at.isoformat()},
                'telegram_core_fact': old_core,
                'source_published_kst': old['published'],
            }
            legacy_key = 'link:' + telegram.digest_seen(old['link'])
            telegram.SEEN_PATH.write_text(json.dumps({'seen': {legacy_key: legacy_receipt}}), encoding='utf-8')
            fresh, skipped = telegram.filter_previously_seen_alerts([current], now, 'live')
        self.assertEqual(fresh, [])
        self.assertEqual(skipped, [current])

    def test_pyeongtaek_recycled_water_core_keeps_project_capacity_cost_and_schedule(self):
        title = '평택시, 반도체 배후산단에 하수처리수 공급…관로공사 착공 | 연합뉴스'
        body = (
            '평택시는 고덕공공하수처리장에서 첨단복합 일반산업단지까지 3.23㎞ 구간의 관로 공사에 착수했다. '
            '삼성전자 협력업체 3곳 등에 하루 2만4천400t을 공업용수로 공급할 계획이다. '
            '공사비 225억원은 가스업체 3곳이 전액 부담한다. 관로 공사는 내년 말까지 진행한다.'
        )
        core = radar.source_headline_event_fact(title, body)
        self.assertTrue(core)
        self.assertTrue(radar.core_sentence_is_complete(core), core)
        self.assertLessEqual(len(core), radar.GAMEJOA_CORE_MAX_CHARS, core)
        for term in ('삼성전자 협력사 3곳', '하루 2만4천400t', '3.23㎞', '225억원', '업체 3곳', '내년 말'):
            self.assertIn(term, core)
        self.assertNotIn('효율적인 수자원 활용', core)
        item = {**alert(title, body), 'published': '2026-10-09T15:10:00+09:00'}
        with patch.object(radar.base, 'kst_now', return_value=NOW.replace(day=9, hour=17)), patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            selected = radar.quality_display_alerts([item], 10)
        self.assertFalse(selected)
        self.assertEqual(
            item.get('_exclusion_reason'),
            'no_source_market_change_evidence:existing_market_gate_required',
        )

    def test_uncommitted_local_data_center_interview_does_not_fill_core_slot(self):
        title = '[인터뷰] 韓 공략 시동 건 코어위브…데이터센터 협력·추론 사업 키운다'
        body = (
            '코어위브는 한국 시장 진출을 위해 국내 여러 데이터센터 사업자들과 협의를 진행하고 있다. '
            '구체적인 투자 규모와 데이터센터 위치, 협력 기업 등은 공개되지 않았다. '
            '국내 주요 기업들이 B300 GPU를 수천 장에서 수만 장 규모로 문의했지만 공급 계약으로 확정된 것은 아니다. '
            '사용 기간은 6개월이나 7개월이라고 답하는 경우가 있어 장기 수요 확약이 필요한 상황이다.'
        )
        item = {**alert(title, body, 'https://zdnet.co.kr/view/?no=20261009152305'), 'published': '2026-10-09T15:23:00+09:00'}
        with patch.object(radar.base, 'kst_now', return_value=NOW.replace(day=9, hour=17)), patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            selected = radar.quality_display_alerts([item], 10)
        self.assertFalse(selected)
        self.assertEqual(item.get('_exclusion_reason'), 'local_data_center_entry_interview_without_disclosed_terms_or_execution')
        self.assertTrue(radar.is_uncommitted_local_dc_entry_interview(item))
        executed = {**item,
            'source_title': '[인터뷰] 코어위브, 한국 사업자와 240MW 데이터센터 구축계약 체결',
            'news': '[인터뷰] 코어위브, 한국 사업자와 240MW 데이터센터 구축계약 체결',
            'source_body': '코어위브는 구체적인 부지와 투자 규모는 추후 공개하되, 국내 사업자와 10년 공급 계약을 체결했다고 밝혔다.',
            'body_verified': True,
        }
        self.assertFalse(radar.is_uncommitted_local_dc_entry_interview(executed))

    def test_live_core_keeps_ck_solution_contract_mix_and_revenue_scale(self):
        body = (
            '씨케이솔루션은 미국 인디애나에서 전기차 배터리 생산라인을 에너지저장장치(ESS)용으로 전환하는 사업을 약 571억원에 수주했다. '
            '반도체에서는 SK하이닉스 인디애나 팹 관련 제조 인프라 구축 사업을 약 1477억원에 확보했다. '
            '두 계약만 약 2048억원으로 지난해 연결 매출의 70% 수준이다. '
            '올해 신규 수주에서는 반도체 비중이 약 3분의 1까지 확대됐다.'
        )
        self.assert_source_bound_core('안근표 씨케이솔루션 대표, 성장축 확대', body,
                                      ('씨케이솔루션', '571억원', '1477억원', '2048억원', '70%', '3분의 1'))

    def test_live_core_keeps_bgf_share_count_amount_post_deal_holding_and_purpose(self):
        body = (
            'BGF[027410]는 자동차 신품 부품 제조업 계열사 케이엔더블유의 주식 911만3천891주를 약 818억원에 취득한다고 7일 공시했다. '
            '주식 취득 뒤 지분율은 56.9%가 된다. 주식 취득 예정일은 12일이다. '
            'BGF는 이번 주식 취득의 목적을 "지배구조 개편을 통한 경영효율성 제고"라고 밝혔다.'
        )
        self.assert_source_bound_core('BGF, 케이엔더블유 지분 확대', body,
                                      ('BGF', '케이엔더블유', '911만3천891주', '818억원', '56.9%', '12일', '경영효율성'))

    def test_live_core_summarizes_cizimedtech_regulatory_approval_not_executive_quote(self):
        body = (
            "시지메드텍은 척추 고정 시스템 '이노버스 스파이널 시스템'이 지난달 30일 콜롬비아 식품의약품감시원(INVIMA)으로부터 "
            'Class IIb 의료기기 허가를 받았다고 7일 밝혔다. '
            '시지메드텍은 2024년 미국 식품의약국(FDA) 510(k) 클리어런스를 획득한 데 이어 과테말라·페루·에콰도르에서도 허가를 확보했다. '
            "회사는 현지 파트너 '임플라멕(IMPLAMEQ)'와 제품 공급을 추진하고 의료진 대상 제품 교육과 학술 활동도 진행할 예정이다."
        )
        core = self.assert_source_bound_core('시지메드텍, 척추 고정 시스템 콜롬비아 허가', body,
                                             ('시지메드텍', '이노버스 스파이널 시스템', '30일', '콜롬비아', 'Class IIb', '임플라멕'))
        self.assertNotIn('대표는', core)
        self.assertNotIn('장기적인 공급 체계를 구축하겠다', core)

    def test_live_core_uses_samsung_ds_bonus_terms_not_union_profit_forecast(self):
        body = (
            '삼성전자가 반도체 사업을 담당하는 디바이스솔루션(DS)부문의 2026년도 특별성과급을 내년 3월 말에서 4월 초 지급한다. '
            '특별성과급 재원은 2026년도 DS부문 영업이익의 10.5%다. '
            '지급 시점은 내년 정기 주주총회가 끝난 뒤인 3월 말에서 4월 초로 정했다. '
            '성과급은 세금과 보험료 등을 공제한 뒤 삼성전자 자사주로 지급한다. '
            '주주총회에서 자사주 지급 관련 안건이 부결될 경우 적용할 별도 지급 방식은 이번 세부안에 포함되지 않은 것으로 알려졌다. '
            '노조는 증권가 전망을 토대로 올해 영업이익이 약 370조원에 이를 것으로 추산했다.'
        )
        core = self.assert_source_bound_core('삼성전자 DS 특별성과급, 영업익 10.5% 지급', body,
                                             ('삼성전자 DS부문', '10.5%', '자사주', '3월 말', '4월 초', '대체 방식은 미정'))
        self.assertNotIn('370조원', core)

    def test_live_core_summarizes_samsung_bonus_estimates_with_years_and_conditions(self):
        title = '내년 3월 7.5억 지급, 내후년엔 10억대 받는다?…삼성전자 반도체 성과급 더 커지나'
        body = (
            '삼성전자가 올해 3분기 연결 기준 잠정 영업이익은 107조4000억원으로 전년 동기보다 782.50% 증가했다. '
            '삼성전자 노사는 기존 초과이익성과급(OPI)과 별도로 2026년도 DS부문 영업이익의 10.5%를 특별성과급 재원으로 지급하기로 했다. '
            '초기업노조는 이 같은 지급 기준과 올해 연간 영업이익 전망치 약 370조원을 토대로 직원별 성과급을 추산했다. '
            '연봉 8000만원대 초반 직원이 받는 성과급은 기존 OPI를 포함해 세전 기준 메모리사업부 약 7억5000만원, '
            '공통 조직 약 5억3000만원, 시스템LSI·파운드리사업부 약 2억4000만원으로 계산됐다. '
            '삼성증권은 삼성전자의 내년 영업이익을 511조원, 하나증권은 519조원으로 전망했다. '
            '현재의 성과급 산정 조건이 유지된다는 가정에 따른 추산으로, 실제 지급액은 사업부별 실적과 향후 노사 협의 결과 등에 따라 달라질 수 있다. '
            '연봉 8000만원대 직원의 내년 예상 성과급 7억5000만원 가운데 기존 OPI를 4000만원으로 가정하면 특별성과급은 약 7억1000만원이다. '
            '기존 OPI 4000만원을 합산한 총성과급은 세전 약 10억2000만~10억4000만원에 달한다.'
        )
        item = alert(title, body, 'https://www.newsis.com/view/NISX20261008_0003818706')
        core = radar.verified_alert_core(item, title)
        self.assertIn('10.5%', core)
        self.assertIn('2027년', core)
        self.assertIn('7억5000만원', core)
        self.assertIn('2028년', core)
        self.assertIn('삼성증권 511조원', core)
        self.assertIn('하나증권 519조원', core)
        self.assertIn('10억2000만~10억4000만원', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}), core)
        self.assertLessEqual(len(core), radar.GAMEJOA_CORE_MAX_CHARS, core)

    def test_live_radar_excludes_unscaled_business_items_from_october_8_artifact(self):
        cases = [
            (
                "우리銀, '수출선도기업대출' 출시…시설자금 최대 15% 추가한도",
                '우리은행은 수출기업 대상 금융상품을 출시했다. 최근 1년 수출실적이 있는 기업은 시설자금 대출에서 최대 15% 추가 한도를 받고 금리와 수수료 우대를 받는다. 총 대출 규모는 공개되지 않았다.',
                'https://www.yna.co.kr/view/AKR20261008074700002',
            ),
            (
                'HPE, AMD 최신 CPU 서버 4종 공개…AI 추론 시장 정조준',
                'HPE가 6세대 AMD EPYC 프로세서를 탑재한 서버 4종을 공개했다. 일부 모델은 최대 256코어와 PCIe Gen6를 지원하며 AI 추론과 데이터 분석을 겨냥한다. 고객 주문, 판매량, 가격, 전작 대비 성능 향상은 공개되지 않았다.',
                'https://www.edaily.co.kr/News/Read?newsId=03053686645610952',
            ),
            (
                'AIDC 병목, GPU·전력서 메모리로…SK하이퍼 대표 "韓에 새 기회"',
                '한국정보통신진흥협회(KAIT)는 8일 디지털 인사이트 포럼을 열었다. SK하이퍼 대표는 포럼에서 추론 수요가 늘면 메모리 역량과 사업성·수익구조가 중요해질 수 있다고 전망했다.',
                'https://www.newsis.com/view/NISX20261008_0003818809',
            ),
            (
                '2년 만에 끝난 2세 경영…적자 늪 모닝글로리, 백약이 무효?',
                '3년 연속 영업적자에 순손실 30억원 급증했다. 모닝글로리는 44기 5억원, 45기 8억원, 46기 6억원 영업적자를 기록했다. 오너 2세 경영은 2년 만에 끝났고 상장·주가·대규모 계약이나 채무불이행 사실은 보도되지 않았다.',
                'https://www.etoday.co.kr/news/view/2633481',
            ),
            (
                '외신 "AI가 서울 집값도 끌어올렸다…李정부 직면한 부동산 딜레마"',
                '외신 분석에 따르면 AI 반도체 호황으로 기업과 근로자 소득이 늘면서 수도권 집값 상승에 영향을 미쳤다. 이는 부동산 시장에 대한 분석이며 새로운 주택정책이나 상장기업의 실적·계약 발표는 아니다.',
                'https://www.mk.co.kr/news/economy/12171264',
            ),
        ]
        for index, (title, body, url) in enumerate(cases):
            with self.subTest(title=title):
                assessment = materiality.assess(title, body)
                self.assertLess(assessment['priority'], 2, assessment)
                candidate = alert(title, body, url)
                with patch.object(radar.base, 'kst_now', return_value=NOW), patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
                    self.assertEqual(radar.quality_display_alerts([candidate], 7), [])

    def test_live_radar_keeps_scaled_credit_server_and_housing_policy_events(self):
        positive_cases = [
            (
                '우리은행, 수출기업 대출 3조원 지원 상품 출시',
                '우리은행은 총 3조원 규모의 수출기업 대출 지원 상품을 출시해 시설자금과 운전자금을 공급한다.',
                [{'kind': 'physical_supply_or_capacity', 'source_excerpt': '총 3조원 규모의 수출기업 대출 지원 상품을 출시한다.'}],
            ),
            (
                'HPE, AMD 서버 4종 공개…현대차와 1200억원 공급계약',
                'HPE는 현대차와 1200억원 규모의 AMD 서버 4000대 공급계약을 체결했다.',
                [{'kind': 'commercial_order', 'source_excerpt': 'HPE는 현대차와 1200억원 규모의 AMD 서버 4000대 공급계약을 체결했다.'}],
            ),
            (
                '정부, 주택공급 5조원 확대안 확정',
                '정부는 전국 주택공급을 늘리기 위해 5조원 예산을 확정하고 내년부터 집행하기로 했다.',
                [{'kind': 'housing_supply_policy', 'source_excerpt': '정부는 주택공급 5조원 예산을 확정하고 집행하기로 했다.'}],
            ),
        ]
        for title, body, evidence in positive_cases:
            with self.subTest(title=title):
                assessment = materiality.equity_publication_assessment(title, evidence, body=body)
                self.assertTrue(assessment['eligible'], assessment)

    def test_live_filter_excludes_ytd_market_cap_recap_without_company_execution_only(self):
        title = '올해 680% 뛴 가온전선, 장중 시총 10조 돌파'
        recap = alert(title, '가온전선은 장중 시가총액 10조원을 넘었지만 종가에는 6.27% 하락했다.')
        execution = alert(title, '가온전선은 북미 데이터센터 배전망 공급계약 500억원을 체결했다.')
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            self.assertEqual(radar.low_impact_live_publication_reason(recap, NOW),
                             'year_to_date_rally_and_market_cap_recap_without_company_execution')
            self.assertEqual(radar.low_impact_live_publication_reason(execution, NOW), '')

    def test_live_filter_excludes_nonghyup_life_internal_target_without_public_equity_event(self):
        item = alert(
            'NH농협생명, 신계약 CSM 1조원 목표 선포',
            'NH농협생명은 신계약 CSM 1조원 추진 선포식을 열고 전사적 목표를 공유했다. 올해 9월까지 8500억원을 기록했다.',
        )
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            self.assertEqual(radar.low_impact_live_publication_reason(item, NOW),
                             'unlisted_insurer_internal_target_without_public_equity_catalyst')

    def test_v98_all_seven_bodies_replay_without_new_delivery(self):
        now = dt.datetime.fromisoformat(HEADLINE_ANCHOR_FIXTURE['query_time_kst'])
        originals, selected = [], []
        for case in HEADLINE_ANCHOR_CASES.values():
            with self.subTest(case=case['id']):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                item = self.headline_anchor_alert(case['id'])
                originals.append(item)
                core = radar.verified_alert_core(item, case['title'])
                self.assertTrue(core)
                self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
                self.assertTrue(radar.core_sentence_is_complete(core))
                with patch.object(radar.base, 'kst_now', return_value=now):
                    selected.extend(radar.quality_display_alerts([classify(case, now)], 7))
        self.assertEqual(len(selected), 7)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'), patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            telegram.record_seen_alerts(originals, now)
            fresh, skipped = telegram.filter_previously_seen_alerts(selected, now, 'live')
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 7)

    def test_won_dollar_headline_keeps_fixing_pair_time_level_and_change(self):
        item = self.headline_anchor_alert('won_dollar_fixing')
        core = radar.verified_alert_core(item, item['news'])
        for value in ('원/달러', '오후 3시 30분', '1,343.6원', '0.4원', '전일'):
            self.assertIn(value, core)
        self.assertNotIn('엔/달러', core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_nasdaq_core_keeps_its_close_not_dow_or_intraday_high(self):
        item = self.headline_anchor_alert('nasdaq_session_close')
        core = radar.verified_alert_core(item, item['news'])
        for value in ('5일(현지시간)', '나스닥', '1.05%', '2만7477.31', '마감'):
            self.assertIn(value, core)
        self.assertNotIn('2만7544.07', core)
        self.assertNotIn('5만1267.90', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        intraday = item['source_body'].replace('거래를 마쳤다', '장중 거래됐다')
        self.assertFalse(materiality.new_york_index_close_observation(item['news'], intraday))

    def test_annual_anonymous_mlcc_contract_matches_acknowledged_filing_terms(self):
        item = self.headline_anchor_alert('annual_mlcc_reprint')
        identity = materiality.source_event_identity(item)
        self.assertEqual(identity, 'source_event:v2:commercial_order:59030539ac8f67d85af931603a5f5d8ae4236604de93f005eabf8665698bb4d2')
        wire = {**item, 'link': 'https://www.yna.co.kr/view/annual-order-fixture',
                'source_title': '삼성전기, MLCC 2900억원 공급계약 공시'}
        self.assertEqual(identity, materiality.source_event_identity(wire))
        self.assertFalse(materiality.source_event_identity({**item, 'body_verified': False}))

    def test_changed_anonymous_filing_is_not_hidden_by_customer_label(self):
        item = self.headline_anchor_alert('annual_mlcc_reprint')
        identity = materiality.source_event_identity(item)
        variants = (item['source_body'].replace('2900', '3000'),
                    item['source_body'].replace('올해 6번째', '올해 7번째'),
                    item['source_body'].replace('2027년 12월 31일', '2028년 12월 31일'),
                    item['source_body'] + ' 삼성전기는 설비투자 예산 100억원을 확정했다고 공시했다.',
                    item['source_body'] + ' 계약 상대방은 엔비디아이다.')
        for body in variants:
            with self.subTest(body=body[-80:]):
                self.assertNotEqual(identity, materiality.source_event_identity({**item, 'source_body': body}))

    def packet_quality_alert(self, key):
        case = PACKET_QUALITY_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_v97_entire_packet_is_hashed_and_selects_four_unique_market_events(self):
        now = NOW.replace(day=6, hour=22)
        candidates = []
        for case in PACKET_QUALITY_CASES.values():
            with self.subTest(case=case['id']):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                item = classify(case, now)
                audit = radar.source_market_materiality(item) if item else {}
                keep = bool(item and audit.get('disposition') == 'keep' and audit.get('priority', 0) >= 2)
                self.assertEqual(keep, case['expected_keep'])
                if keep:
                    candidates.append(item)
        with patch.object(radar.base, 'kst_now', return_value=now), patch.object(radar, 'collect_fx_snapshot', return_value={'rates': {}}):
            selected = radar.compact_quality_final_alerts(candidates, 7)
            self.assertEqual(len(selected), 4)
            report = radar.compact_report(selected, {}, {}, now)
            radar.guard_preopen_report(report)
        for item in selected:
            self.assertFalse(radar.source_core_fact_errors(item))
            self.assertTrue(radar.core_sentence_is_complete(item['telegram_core_fact']))
            self.assertLessEqual(len(item['telegram_core_fact']), radar.GAMEJOA_CORE_MAX_CHARS)
        self.assertEqual(sum('신세계' in item['source_title'] for item in selected), 1)
        self.assertNotIn('골드만', report)
        self.assertNotIn('주식 모으기', report)

    def test_capital_participation_reprints_share_actor_amount_target_and_stage(self):
        first = self.packet_quality_alert('declared_capital_participation')
        second = self.packet_quality_alert('capital_participation_reprint')
        key = materiality.source_event_identity(first)
        self.assertTrue(key.startswith('source_event:v2:capital_participation:'))
        self.assertEqual(key, materiality.source_event_identity(second))
        for item in (first, second):
            core = radar.verified_alert_core(item, item['source_title'])
            for term in ('신세계그룹', '6일', '신세계프라퍼티', '파라마운트 스카이댄스', '워너브라더스', '10억달러', '참여한다고'):
                self.assertIn(term, core)
            self.assertNotIn('1084억달러', core)
            self.assertNotIn('완료', core)
            self.assertNotIn('합병했다', core)
            self.assertTrue(radar.source_core_fact_errors(item))

    def test_capital_participation_new_terms_and_paid_stage_remain_fresh(self):
        item = self.packet_quality_alert('capital_participation_reprint')
        key = materiality.source_event_identity(item)
        for old, new in (('10억달러', '12억달러'), ('신세계프라퍼티', '다른계열사'),
                         ('워너브라더스', '다른인수대상'), ('파라마운트 스카이댄스', '다른 스폰서')):
            changed = {**item, 'source_body': item['source_body'].replace(old, new)}
            self.assertTrue(materiality.source_event_identity(changed).startswith('source_event:v2:capital_participation:'))
            self.assertNotEqual(key, materiality.source_event_identity(changed))
        paid = {**item, 'source_body': '신세계프라퍼티는 투자금 10억달러를 납입했다.\n' + item['source_body']}
        self.assertNotEqual(key, materiality.source_event_identity(paid))
        core = radar.verified_alert_core(paid, paid['source_title'])
        self.assertIn('10억달러를 납입했다고', core)

    def test_partial_capital_payment_does_not_claim_the_entire_budget_was_paid(self):
        item = self.packet_quality_alert('capital_participation_reprint')
        paid = {**item, 'source_body': '신세계프라퍼티는 7일 투자금 2억달러를 납입했다.\n' + item['source_body']}
        core = radar.verified_alert_core(paid, paid['source_title'])
        self.assertIn('7일', core)
        self.assertIn('2억달러를 납입했다고', core)
        self.assertNotIn('10억달러를 납입', core)
        self.assertNotEqual(materiality.source_event_identity(item), materiality.source_event_identity(paid))

    def test_lfp_corporate_reprint_keeps_amount_without_inheriting_old_period(self):
        item = self.packet_quality_alert('lfp_press_release_reprint')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('포스코퓨처엠', '삼성SDI', '6조원', 'LFP 양극재', '체결했다'):
            self.assertIn(term, core)
        for historical in ('2027', '2032', '19만', '45%', 'LMO'):
            self.assertNotIn(historical, core)
        key = materiality.source_event_identity(item)
        self.assertEqual(key, materiality.source_event_identity(self.source_binding_alert('battery_contract_yonhap')))
        changed = {**item, 'source_body': item['source_body'].replace('6조원', '7조원')}
        self.assertNotEqual(key, materiality.source_event_identity(changed))

    def test_nuclear_procurement_keeps_equipment_lead_time_and_nonfixed_epc_interval(self):
        item = self.packet_quality_alert('nuclear_procurement_lead_time')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('미국', '최대 8기', '산업부', '안전제어반', '70개월', '체결 간격', '6개월', '노력', '확정 일정은 아니다'):
            self.assertIn(term, core)
        self.assertNotIn('6개월 안에 계약을 체결', core)
        self.assertNotIn('확정했다', core)
        wrong = core.replace('체결 간격', '체결 기한').replace('확정 일정은 아니다', '확정 일정이다')
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': wrong}))

    def test_oil_shipping_summary_keeps_measurement_period_and_daily_cost_basis(self):
        item = self.packet_quality_alert('iran_oil_shipping_constraints')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('CNN', '인용 보도', '9월', '원유 적재량', '0배럴', '하루 운항 비용', '160만달러', '지난해의 24배'):
            self.assertIn(term, core)
        self.assertNotIn('0만달러', core.replace('160만달러', ''))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('160만달러', '60만달러')}))

    def test_maintained_broker_view_without_quantified_revision_is_excluded(self):
        item = self.packet_quality_alert('unchanged_broker_opinion')
        self.assertFalse(eligible(item['source_title'], item['source_body']))

    def test_maintained_target_with_actual_eps_revision_is_kept(self):
        item = self.packet_quality_alert('unchanged_broker_opinion')
        body = item['source_body'] + '\n골드만삭스는 테슬라의 2026년 주당순이익(EPS) 전망을 3달러에서 4달러로 상향했다.'
        self.assertTrue(eligible(item['source_title'], body))

    def test_fractional_broker_app_definition_is_not_a_capital_commitment(self):
        case = PACKET_QUALITY_CASES['broker_fractional_service']
        self.assertFalse(eligible(case['title'], case['body']))
        definition = '국내 주식 모으기 서비스는 정기적으로 일정 금액을 주식에 투자할 수 있도록 하는 적립식 매수 서비스다.'
        self.assertFalse(materiality.evidence_is_new_event('capital_or_shareholder_action', definition))

    def test_broker_feature_with_new_market_rule_or_financial_result_is_kept(self):
        case = PACKET_QUALITY_CASES['broker_fractional_service']
        for title, change in (('금융위원회, 소수점 주식 매매수량단위 규칙 개정',
                               '금융위원회는 6일 소수점 주식 매매수량단위 규칙을 개정했다고 발표했다.'),
                              ('iM증권, 3분기 연결 매출 30% 증가…소수점 거래 서비스 개시',
                               'iM증권은 3분기 연결 매출이 500억원으로 30% 증가했다고 공시했다.')):
            self.assertTrue(eligible(title, change + '\n' + case['body']))

    def test_bracketed_publisher_byline_does_not_drop_a_verified_contract(self):
        case = CONTRACT_BYLINE_CASE
        self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
        now = NOW.replace(day=6, hour=22)
        candidate = classify(case, now)
        body_before = candidate['source_body']
        with patch.object(radar.base, 'kst_now', return_value=now), patch.object(radar, 'collect_fx_snapshot', return_value={'rates': {}}):
            selected = radar.compact_quality_final_alerts([candidate], 7)
            self.assertEqual(len(selected), 1)
            report = radar.compact_report(selected, {}, {}, now)
            radar.guard_preopen_report(report)
        self.assertEqual(candidate['source_body'], body_before)
        self.assertEqual(selected[0]['source_body'], case['body'])
        core = selected[0]['telegram_core_fact']
        for term in ('삼성전기', '글로벌 대형기업', '2900억원', '인공지능(AI)', 'MLCC', '체결했다'):
            self.assertIn(term, core)
        self.assertNotIn('기자', core)
        self.assertNotIn('아이뉴스24', core)
        self.assertIn(case['url'], report)
        self.assertFalse(radar.source_core_fact_errors(selected[0]))

    def test_bracketed_byline_cleaning_does_not_need_a_publisher_allowlist(self):
        source = '[새경제뉴스 홍길동 기자] ' + CONTRACT_BODY
        self.assertEqual(radar.clean_article_summary_text(source), CONTRACT_BODY)

    def test_bracketed_byline_guard_still_rejects_raw_metadata_in_output(self):
        block = ('1) ' + CONTRACT_BYLINE_CASE['title'] + '\n- 핵심: ' + CONTRACT_BYLINE_CASE['body'].splitlines()[0])
        self.assertIn('article_ui_boilerplate', radar.compact_alert_block_errors(block))

    def test_non_byline_brackets_keep_the_source_actor_and_content(self):
        source = '[한국은행] 기준금리를 0.25%포인트 인상했다고 발표했다.'
        self.assertEqual(radar.clean_article_summary_text(source), source)

    def test_discovery_equivalence_requires_exact_acknowledged_source_reference(self):
        case = CONTRACT_BYLINE_CASE
        item = classify(case, NOW.replace(day=6, hour=22))
        identity = materiality.source_event_identity(item)
        reference = self.headline_terms_alert('mlcc_rounded_reprint')
        self.assertEqual(identity, materiality.source_event_identity(reference))
        proofs = materiality.verified_event_aliases()
        with patch.object(materiality, 'verified_event_aliases', return_value=tuple(
            proof for proof in proofs if proof['link'] != reference['link']
        )):
            self.assertNotEqual(identity, materiality.source_event_identity(item))
        for invalid in ({}, {'link': reference['link']}, {**next(proof['receipt_source'] for proof in proofs if proof.get('receipt_source')),
                                                         'source_body_sha256': '0' * 64}):
            altered = tuple({**proof, 'receipt_source': invalid} if proof.get('receipt_source') else proof for proof in proofs)
            with patch.object(materiality, 'verified_event_aliases', return_value=altered):
                self.assertNotEqual(identity, materiality.source_event_identity(item))
        changed = {**item, 'source_body': item['source_body'].replace('2900억원', '3900억원')}
        self.assertNotEqual(identity, materiality.source_event_identity(changed))

    def test_discovery_alias_never_creates_sent_history_for_unsent_article(self):
        case = CONTRACT_BYLINE_CASE
        now = NOW.replace(day=6, hour=22)
        item = classify(case, now)
        identity = materiality.source_event_identity(item)
        key = 'event:' + telegram.digest_seen(identity)
        state = {'seen': {'unsent_metadata': {'title': case['title'], 'link': case['url'],
                                              'first_seen_kst': now.isoformat()}}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertNotIn(key, state['seen'])
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            path = Path(temp) / 'seen.json'
            path.write_text(json.dumps({'seen': {}}), encoding='utf-8')
            with patch.object(telegram, 'SEEN_PATH', path):
                fresh, _ = telegram.filter_previously_seen_alerts([item], now, 'live')
            self.assertEqual(len(fresh), 1)

    def primary_summary_alert(self, key):
        case = PRIMARY_SUMMARY_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_v96_complete_packet_is_source_hashed_and_replayed(self):
        now = NOW.replace(day=6, hour=21)
        items = []
        for case in PRIMARY_SUMMARY_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                item = classify(case, now)
                publication = radar.source_market_materiality(item) if item else {}
                self.assertEqual(bool(item and publication.get('disposition') == 'keep'
                                      and publication.get('priority', 0) >= 2), case['expected_keep'])
                if item and case['expected_keep']:
                    core = radar.verified_alert_core(item, case['title'])
                    self.assertTrue(radar.core_sentence_is_complete(core), core)
                    self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
                    items.append(item)
        with patch.object(radar.base, 'kst_now', return_value=now):
            self.assertEqual(len(radar.quality_display_alerts(items, 30)), 6)

    def test_truncated_project_safety_title_is_not_a_new_capacity_event(self):
        item = self.primary_summary_alert('truncated_project_safety')
        original = self.foreign_sales_alert('project_safety_denial')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('후티', '공격 주장', '현대차', '6일', '직원 피해', '파악했다고'):
            self.assertIn(term, core)
        self.assertNotIn('작년', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        key = materiality.source_event_identity(item)
        self.assertTrue(key.startswith('source_event:v2:project_safety_assessment:'))
        self.assertEqual(key, materiality.source_event_identity(original))
        changed = {**item, 'source_body': item['source_body'].replace('라빅의 아람코', '다른지역의 다른회사')}
        self.assertNotEqual(key, materiality.source_event_identity(changed))

    def test_conditional_project_payment_retains_amount_and_prerequisites(self):
        item = self.primary_summary_alert('conditional_nuclear_remittance')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('이형일', '한미 원전', '100억 달러', '선급금', '상업적 합리성', '국회 절차', '거쳐야', '지급할 수'):
            self.assertIn(term, core)
        self.assertNotIn('24억', core)
        self.assertNotIn('송금했다', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('100억', '24억')}))
        identity = materiality.source_event_identity(item)
        self.assertTrue(identity.startswith('source_event:v2:conditional_remittance:'))
        revised = {**item, 'source_body': item['source_body'].replace('100억 달러', '120억 달러')}
        self.assertNotEqual(identity, materiality.source_event_identity(revised))

    def test_court_injunction_retains_named_companies_and_interim_stage(self):
        item = self.primary_summary_alert('listing_suspension_ruling')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('서울남부지법', '2일', '주연테크', '케이엠제약', '효력정지 가처분', '각각 받아들였다'):
            self.assertIn(term, core)
        self.assertNotIn('300억', core)
        self.assertNotIn('기준을 폐지', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('효력정지 가처분', '최종 취소')}))
        self.assertTrue(materiality.source_event_identity(item).startswith('source_event:v2:listing_suspension_ruling:'))

    def test_market_outlook_keeps_actual_flow_and_forecast_attribution(self):
        item = self.primary_summary_alert('kospi_flow_outlook')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('9~10월', '21조6000억원', '순매도', '현대차증권', '김재승', '확인되면', '11월 이후', '전망했다'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_retrospective_public_careers_are_not_new_technical_validation(self):
        case = PRIMARY_SUMMARY_CASES['retrospective_career_survey']
        self.assertFalse(eligible(case['title'], case['body']))
        assessment = materiality.assess(case['title'], case['body'])
        self.assertEqual(assessment['equity_publication']['reason'], 'retrospective_career_inventory_not_current_technical_execution')
        self.assertTrue(eligible('반도체기업, HBM 대역폭 30% 향상 검증',
                                 '반도체기업은 6일 HBM 벤치마크 결과 대역폭이 기존 제품보다 30% 향상됐다고 발표했다.'))

    def test_market_close_is_complete_prose_not_a_source_grammar_error(self):
        item = self.primary_summary_alert('new_york_market_close')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('5일(현지시간)', '나스닥종합지수', '1.05%', '2만7477.31', '사상 최고치'):
            self.assertIn(term, core)
        self.assertNotIn('매도세를 이어지면서', core)
        self.assertTrue(radar.core_sentence_is_complete(core))
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))

    def test_new_primary_aliases_require_existing_matching_body_receipts(self):
        for key in ('truncated_project_safety', 'conditional_nuclear_remittance', 'listing_suspension_ruling'):
            item = self.primary_summary_alert(key)
            event_key = 'event:' + telegram.digest_seen(materiality.source_event_identity(item))
            entry = {'title': item['source_title'], 'link': item['link'],
                     'first_seen_kst': '2026-10-06T20:54:05+09:00',
                     'source_body_digest': materiality.verified_source_body_digest(item)}
            for digest in (None, '0' * 64):
                altered = {**entry}
                if digest is None:
                    altered.pop('source_body_digest')
                else:
                    altered['source_body_digest'] = digest
                state = {'seen': {'legacy_receipt': altered}}
                telegram.migrate_seen_verified_event_aliases(state)
                self.assertNotIn(event_key, state['seen'])
            state = {'seen': {'legacy_receipt': entry}}
            telegram.migrate_seen_verified_event_aliases(state)
            self.assertIn(event_key, state['seen'])
            self.assertEqual(state['seen'][event_key]['event_alias_evidence_message_id'], 2330)

    def source_binding_alert(self, key):
        case = SOURCE_BINDING_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_acknowledged_packet_all_seven_sources_are_replayed(self):
        now = NOW.replace(day=6, hour=21)
        items = []
        for case in SOURCE_BINDING_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                item = classify(case, now)
                selected = radar.quality_display_alerts([item], 30) if item else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]['telegram_core_fact']))
                    items.extend(selected)
        with patch.object(radar.base, 'kst_now', return_value=now):
            self.assertEqual(len(radar.quality_display_alerts(items, 30)), 4)

    def test_stockpile_keeps_current_maximum_tender_and_exchange_not_old_release(self):
        item = self.source_binding_alert('stockpile_exchange')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('최대 4000만배럴', '입찰', '진행 중', '빌려간 뒤', '교환'):
            self.assertIn(term, core)
        self.assertNotIn('1억7200만', core)
        for wrong in (item['telegram_core_fact'], core.replace('4000만', '5000만'),
                      core.replace('추진한다', '완료했다'), core.replace('교환 방식', '매각 방식')):
            self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': wrong}))
        self.assertFalse(any(materiality.HISTORICAL_ACTION.search(e['source_excerpt'])
                             for e in materiality.assess(item['source_title'], item['source_body'])['evidence']))

    def test_contract_amount_stage_and_pair_are_used_for_core_and_identity(self):
        first = self.source_binding_alert('battery_contract_newsis')
        second = self.source_binding_alert('battery_contract_yonhap')
        key = materiality.source_event_identity(first)
        self.assertTrue(key.startswith('source_event:v2:commercial_order:'))
        self.assertEqual(key, materiality.source_event_identity(second))
        for item in (first, second):
            core = radar.verified_alert_core(item, item['source_title'])
            for term in ('포스코퓨처엠', '삼성SDI', '6조원', 'LFP 양극재', '체결했다'):
                self.assertIn(term, core)
            self.assertNotIn('2023년', core)
            self.assertNotIn('2032년', core)
            self.assertTrue(radar.source_core_fact_errors(item))
        for old, new in (('6조원', '7조원'), ('삼성SDI', '다른배터리사'), ('LFP', 'NCA'),
                         ('6일', '7일'), ('계약을 체결했다고', '계약을 추진한다고')):
            self.assertNotEqual(key, materiality.source_event_identity({**first, 'source_body': first['source_body'].replace(old, new)}))

    def test_mou_reprint_and_earlier_successful_source_are_one_planned_site_event(self):
        item = self.source_binding_alert('defense_site_mou_reprint')
        old = self.foreground_recap_alert('quantified_defense_mou')
        key = materiality.source_event_identity(item)
        self.assertTrue(key.startswith('source_event:v2:site_development_mou:'))
        self.assertEqual(key, materiality.source_event_identity(old))
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('MSDI', '구미시', '업무협약(MOU)', '2029년', '7000억원', '계획이다'):
            self.assertIn(term, core)
        self.assertNotIn('집행했다', core)
        self.assertNotIn('수주했다', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        for old_text, new_text in (('7000억원', '8000억원'), ('2029년', '2030년'), ('6일', '7일')):
            self.assertNotEqual(key, materiality.source_event_identity({**item, 'source_body': item['source_body'].replace(old_text, new_text)}))

    def test_commercial_property_repricing_keeps_attribution_and_observation_month(self):
        item = self.source_binding_alert('commercial_property_repricing')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('WSJ', '5일(현지시간)', '가격 재협상', '트렙', '8월', '11.42%', '특별관리'):
            self.assertIn(term, core)
        self.assertNotIn('상승다', core)
        self.assertFalse(radar.core_sentence_is_complete('자산가치가 상승다.'))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_source_guard_failure_cannot_fall_through_to_old_unverified_core(self):
        item = self.source_binding_alert('battery_contract_newsis')
        with patch.object(radar, 'source_core_fact_errors', return_value=['source_binding_failed']):
            self.assertEqual(radar.verified_alert_core(item, item['source_title']), '')

    def test_updated_committed_execution_cannot_be_hidden_by_old_contract_or_mou(self):
        for key, added in (
            ('battery_contract_newsis', '포스코퓨처엠은 해당 공급 계약의 설비투자 예산 500억원을 확정했다고 공시했다.'),
            ('defense_site_mou_reprint', 'MSDI는 공장 투자금 7000억원을 집행했다고 밝혔다.'),
        ):
            item = self.source_binding_alert(key)
            original = materiality.source_event_identity(item)
            revised = {**item, 'source_body': item['source_body'].replace('\n◎공감언론', '\n' + added + '\n◎공감언론')}
            self.assertNotEqual(original, materiality.source_event_identity(revised))

    def test_acknowledged_contract_and_site_aliases_upgrade_existing_receipts_only(self):
        for key in ('battery_contract_newsis', 'defense_site_mou_reprint'):
            item = self.source_binding_alert(key)
            identity = materiality.source_event_identity(item)
            event_key = 'event:' + telegram.digest_seen(identity)
            state = {'seen': {}}
            telegram.migrate_seen_verified_event_aliases(state)
            self.assertNotIn(event_key, state['seen'])
            old_key = 'link:' + telegram.digest_seen(telegram.canonical_article_url(item['link']))
            entry = {'title': item['source_title'], 'link': item['link'],
                     'first_seen_kst': NOW.replace(day=6, hour=20).isoformat(), 'lanes': {'live': NOW.replace(day=6, hour=20).isoformat()}}
            state = {'seen': {old_key: entry}}
            telegram.migrate_seen_verified_event_aliases(state)
            self.assertIn(event_key, state['seen'])
            self.assertEqual(state['seen'][event_key]['event_alias_evidence_message_id'], 2325)
            other = self.source_binding_alert('battery_contract_yonhap') if key == 'battery_contract_newsis' else self.foreground_recap_alert('quantified_defense_mou')
            with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
                path = Path(tmp) / 'seen.json'
                path.write_text(json.dumps(state), encoding='utf-8')
                with patch.object(telegram, 'SEEN_PATH', path):
                    fresh, skipped = telegram.filter_previously_seen_alerts([other], NOW.replace(day=6, hour=21), 'live')
                self.assertFalse(fresh)
                self.assertEqual(len(skipped), 1)

    def test_theme_etf_catalog_gates_keep_actual_current_flows_and_earnings(self):
        self.assertFalse(eligible(SOURCE_BINDING_CASES['etf_theme_recap']['title'], SOURCE_BINDING_CASES['etf_theme_recap']['body']))
        self.assertFalse(eligible(SOURCE_BINDING_CASES['consumer_device_catalog']['title'], SOURCE_BINDING_CASES['consumer_device_catalog']['body']))
        title = SOURCE_BINDING_CASES['etf_theme_recap']['title']
        body = SOURCE_BINDING_CASES['etf_theme_recap']['body'] + '\nxETFs는 NECK ETF의 이번 주 순유입이 3000억원으로 전주 대비 40% 증가했다고 6일 밝혔다.'
        self.assertTrue(eligible(title, body))
        self.assertTrue(eligible('삼성전자, 3분기 영업이익 10조원 발표', '삼성전자는 6일 3분기 매출 70조원, 영업이익 10조원을 기록했다고 발표했다.'))

    def actual_market_alert(self, key):
        case = ACTUAL_MARKET_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_all_seven_latest_received_bodies_keep_three_actual_business_changes(self):
        now = NOW.replace(day=6, hour=20)
        selected = []
        for case in ACTUAL_MARKET_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                result = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(result), case['expected_keep'])
                if result:
                    self.assertFalse(radar.source_core_fact_errors(result[0]))
                    selected.extend(result)
        self.assertEqual(len(selected), 3)

    def test_menu_distribution_is_not_company_sales_or_capital_investment(self):
        item = self.actual_market_alert('menu_distribution')
        self.assertFalse(eligible(item['source_title'], item['source_body']))
        self.assertFalse(eligible(item['source_title'].replace('버거킹', '다른외식기업'),
                                 item['source_body'].replace('버거킹', '다른외식기업')))
        self.assertTrue(eligible('외식기업, 분기 영업이익 500억원…메뉴 매장 확대',
                                 '외식기업은 6일 3분기 연결 영업이익 500억원을 공시했다.'))

    def test_consumer_dispute_statistics_need_a_current_financial_or_regulatory_action(self):
        item = self.actual_market_alert('dispute_statistics')
        self.assertFalse(eligible(item['source_title'], item['source_body']))
        self.assertTrue(eligible('네이버, 분기 영업이익 500억원…소비자 분쟁 통계 공개',
                                 '네이버는 6일 3분기 연결 영업이익 500억원을 공시했다. 분쟁 데이터를 전수 분석했다.'))

    def test_automated_quote_only_praise_is_not_a_new_quantified_broker_revision(self):
        item = self.actual_market_alert('automated_quote')
        self.assertFalse(eligible(item['source_title'], item['source_body']))
        self.assertTrue(eligible('장비기업, 신규 공급계약 공시에 강세',
                                 '장비기업은 6일 미국 고객사와 500억원 장비 공급 계약을 체결했다고 공시했다. '
                                 '이 기사는 기사 자동생성 알고리즘으로 작성했다.'))

    def test_local_demolition_reprint_does_not_turn_historical_selection_into_current_order(self):
        item = self.actual_market_alert('local_demolition_reprint')
        self.assertFalse(eligible(item['source_title'], item['source_body']))
        self.assertTrue(eligible('GS건설, 은평구 철거 공사 500억원 신규 수주',
                                 'GS건설은 6일 은평구 철거공사 500억원 공급 계약을 체결했다고 공시했다.'))

    def test_airline_rights_core_is_about_title_routes_not_unrelated_frequency_changes(self):
        item = self.actual_market_alert('airline_rights')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('제주항공', '9월', '인천~베이징', '주 7회', '인천~창사', '주 4회', '운수권'):
            self.assertIn(term, core)
        self.assertNotIn('웨이하이', core)
        self.assertTrue(radar.core_sentence_is_complete(core))

    def test_airline_rights_values_and_award_month_are_source_bound(self):
        item = self.actual_market_alert('airline_rights')
        body = item['source_body'].replace('9월에는', '8월에는').replace('베이징 주 7회', '베이징 주 5회')
        changed = {**item, 'source_body': body, 'source_abstract': body}
        core = radar.verified_alert_core(changed, changed['source_title'])
        self.assertIn('8월', core)
        self.assertIn('주 5회', core)
        self.assertNotIn('9월', core)

    def test_customer_system_deployment_core_keeps_actual_use_and_implementation_not_praise(self):
        item = self.actual_market_alert('customer_system_deployment')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('싸이버로지텍', 'BNCT', '현장 운영', '디지털 트윈', '실시간 모니터링'):
            self.assertIn(term, core)
        self.assertNotIn('최우선 가치', core)
        self.assertNotIn('수주', core)
        self.assertTrue(radar.core_sentence_is_complete(core))

    def foreground_recap_alert(self, key):
        case = FOREGROUND_RECAP_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_all_seven_followup_bodies_keep_four_foreground_catalysts(self):
        now = NOW.replace(day=6, hour=19)
        candidates = []
        for case in FOREGROUND_RECAP_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    candidates.extend(selected)
        self.assertEqual(len(candidates), 4)

    def test_anniversary_memorial_is_not_a_new_factory_or_supply_event(self):
        item = self.foreground_recap_alert('anniversary_memorial')
        self.assertFalse(eligible(item['source_title'], item['source_body']))
        self.assertFalse(eligible(item['source_title'].replace('고려아연', '다른금속'),
                                 item['source_body'].replace('고려아연', '다른금속')))
        self.assertTrue(eligible('금속기업, 창립 50주년 맞아 3000억원 제련공장 건설 계약 체결',
                                 '금속기업은 6일 3000억원 규모 제련공장 건설 계약을 체결했다고 공시했다.'))

    def test_retail_dessert_trend_sales_are_not_company_wide_earnings(self):
        item = self.foreground_recap_alert('consumer_dessert_trend')
        self.assertFalse(eligible(item['source_title'], item['source_body']))
        self.assertTrue(eligible('유통기업, 분기 영업이익 1000억원…디저트 판매 증가',
                                 '유통기업은 6일 3분기 연결 영업이익 1000억원을 발표했다. 디저트 판매도 늘었다.'))

    def test_ownership_exit_scenarios_need_a_current_owner_action(self):
        item = self.foreground_recap_alert('ownership_exit_scenario')
        self.assertFalse(eligible(item['source_title'], item['source_body']))
        body = '산업은행은 6일 한진칼 지분 매각을 검토 중이라고 밝혔다.\n' + item['source_body']
        self.assertTrue(eligible(item['source_title'], body))

    def test_premium_ap_share_core_keeps_forecast_population_and_period(self):
        item = self.foreground_recap_alert('premium_ap_share_forecast')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('카운터포인트리서치', '2026년', '프리미엄 안드로이드 AP', '미디어텍 12%', '삼성전자 엑시노스 11%', '전망'):
            self.assertIn(term, core)
        self.assertNotIn('2분기', core)
        self.assertNotIn('9%', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))

    def test_premium_ap_share_forecasts_are_source_derived_not_fixed(self):
        item = self.foreground_recap_alert('premium_ap_share_forecast')
        body = item['source_body'].replace('2026년', '2027년').replace('12%로', '13%로').replace('11%에', '10%에')
        core = radar.source_headline_event_fact(item['source_title'], body)
        for term in ('2027년', '미디어텍 13%', '엑시노스 10%'):
            self.assertIn(term, core)

    def test_new_listing_power_contract_report_and_quantified_mou_remain_early(self):
        for key in ('ai_listing_report', 'power_contract_early_report', 'quantified_defense_mou'):
            item = self.foreground_recap_alert(key)
            self.assertTrue(eligible(item['source_title'], item['source_body']))
            core = radar.verified_alert_core(item, item['source_title'])
            self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
            self.assertNotIn('확정됐다', core)

    def foreign_sales_alert(self, key):
        case = FOREIGN_SALES_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version94_seven_received_bodies_retain_primary_economic_facts(self):
        now = NOW.replace(day=6, hour=19)
        candidates = []
        for case in FOREIGN_SALES_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    candidates.extend(selected)
        with patch.object(radar.base, 'kst_now', return_value=now):
            self.assertEqual(len(radar.quality_display_alerts(candidates, 30)), 4)

    def test_foreign_sales_all_three_publishers_have_one_primary_milestone(self):
        identities = []
        for key in ('foreign_sales_newsis_roundup', 'foreign_sales_etoday_roundup', 'foreign_sales_newsis_release'):
            item = self.foreign_sales_alert(key)
            core = radar.verified_alert_core(item, item['source_title'])
            for term in ('롯데백화점', '6일', '올해', '누적', '외국인 고객 매출', '1조원', '돌파'):
                self.assertIn(term, core)
            self.assertNotIn('상징적', core)
            self.assertTrue(radar.source_core_fact_errors(item))
            identities.append(materiality.source_event_identity(item))
        self.assertTrue(all(identities))
        self.assertEqual(len(set(identities)), 1)

    def test_foreign_sales_milestone_values_and_issuer_are_source_derived(self):
        item = self.foreign_sales_alert('foreign_sales_etoday_roundup')
        title = item['source_title'].replace('롯데백화점', 'OTHER백화점')
        body = item['source_body'].replace('롯데백화점', 'OTHER백화점').replace('1조원', '1.2조원')
        core = radar.source_headline_event_fact(title, body)
        self.assertIn('OTHER백화점', core)
        self.assertIn('1.2조원', core)
        changed = {**item, 'source_title': title, 'news': title, 'source_body': body}
        self.assertNotEqual(materiality.source_event_identity(item), materiality.source_event_identity(changed))

    def test_foreign_sales_missing_period_or_missing_date_cannot_invent_terms(self):
        item = self.foreign_sales_alert('foreign_sales_etoday_roundup')
        self.assertFalse(materiality.cumulative_foreign_sales_observation(item['source_title'],
                         '롯데백화점이 외국인 매출 1조원을 돌파했다고 발표했다.'))

    def test_foreign_sales_other_retailer_cannot_supply_the_disclosure_date(self):
        item = self.foreign_sales_alert('foreign_sales_etoday_roundup')
        body = '신세계백화점은 5일 올해 외국인 매출 8500억원을 기록했다고 밝혔다.\n' + item['source_body']
        observation = materiality.cumulative_foreign_sales_observation(item['source_title'], body)
        self.assertEqual(observation['day'], '6')
        self.assertEqual(observation['amount'], '1조원')
        self.assertEqual(materiality.source_event_identity(item),
                         materiality.source_event_identity({**item, 'source_body': body}))

    def test_foreign_sales_same_title_cannot_hide_revised_amount_or_period(self):
        item = self.foreign_sales_alert('foreign_sales_etoday_roundup')
        identity = materiality.source_event_identity(item)
        for old, new in (('1조원', '1.2조원'), ('올해', '2027년'), ('6일', '7일')):
            changed = {**item, 'source_body': item['source_body'].replace(old, new)}
            self.assertTrue(materiality.source_event_identity(changed))
            self.assertNotEqual(identity, materiality.source_event_identity(changed))

    def test_segment_forecasts_do_not_become_total_company_profit_or_actual_losses(self):
        item = self.foreign_sales_alert('segment_loss_forecast')
        self.assertEqual(materiality.focus_kind(item['source_title']), 'earnings')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('IBK투자증권', 'MX·네트워크', '3분기', '1조1000억원', '유안타증권', '9000억원', '2000억원', '전망', '추정'):
            self.assertIn(term, core)
        self.assertNotIn('108조6800', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))

    def test_segment_forecast_values_are_not_fixed_template_amounts(self):
        item = self.foreign_sales_alert('segment_loss_forecast')
        body = item['source_body'].replace('1조1000억원', '1조3000억원').replace('9000억원', '8000억원')
        core = radar.source_headline_event_fact(item['source_title'], body)
        self.assertIn('1조3000억원', core)
        self.assertIn('8000억원', core)

    def test_quarterly_consensus_core_keeps_provider_values_period_and_release(self):
        item = self.foreign_sales_alert('quarterly_consensus')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('에프앤가이드', 'LG에너지솔루션', '3분기', '8조8257억원', '3217억원', '16.7%', '183.9%', '8일', '전망'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_quarterly_consensus_cannot_attach_a_different_lg_company(self):
        item = self.foreign_sales_alert('quarterly_consensus')
        self.assertFalse(materiality.quarterly_consensus_observation('LG전자, 3분기 매출 8조원 전망', item['source_body']))
        self.assertFalse(materiality.quarterly_consensus_observation('LG엔솔, 내년 매출 30조원 전망', item['source_body']))

    def test_project_safety_core_keeps_claim_and_current_company_response(self):
        item = self.foreign_sales_alert('project_safety_denial')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('후티', '공격 주장', '현대차', '6일', '건설현장', '직원 피해', '파악했다고'):
            self.assertIn(term, core)
        self.assertNotIn('작년', core)
        self.assertNotIn('5만대', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_local_demolition_cannot_reuse_a_historical_contractor_selection(self):
        item = self.foreign_sales_alert('local_demolition_notice')
        self.assertFalse(eligible(item['source_title'], item['source_body']))
        self.assertFalse(eligible(item['source_title'].replace('불광5', '다른7'), item['source_body'].replace('불광5', '다른7')))
        self.assertTrue(eligible('건설기업, 재개발 철거공사 500억원 수주',
                                '건설기업은 6일 재개발 철거공사 500억원 공급 계약을 체결했다고 공시했다.'))

    def test_non_etf_article_skips_etf_specific_execution_scan(self):
        from unittest.mock import Mock
        evidence = [{'kind': 'earnings_or_guidance', 'stage': 'reported_change',
                     'source_excerpt': '기업은 3분기 영업이익 1000억원을 발표했다.'}]
        counts = []
        for n in (5, 100):
            body = '기업은 3분기 영업이익 1000억원을 발표했다.\n' + '반도체 가격의 방향은 아직 불분명하다.\n' * n
            probe = Mock(wraps=materiality.NEW_EXECUTION)
            with patch.object(materiality, 'NEW_EXECUTION', probe):
                materiality.equity_publication_assessment('기업, 3분기 영업이익 1000억원', evidence, body=body)
            counts.append(probe.search.call_count)
        self.assertEqual(counts[0], counts[1])

    def test_acknowledged_receipt_survives_cancelled_job_but_failed_send_does_not(self):
        import merge_gamejoa_preopen_news_radar_seen as merge
        receipt = {'status': 'sent', 'message_id': 2318, 'sent_chars': 1079, 'attempts': 1, 'error': ''}
        self.assertTrue(merge.delivery_receipt_allows_seen_persistence(receipt))
        for change in ({'status': 'failed'}, {'status': 'dry_run'}, {'message_id': None},
                       {'message_id': True}, {'sent_chars': 0}, {'attempts': 0}, {'error': 'unconfirmed'}):
            self.assertFalse(merge.delivery_receipt_allows_seen_persistence({**receipt, **change}))

    def test_seen_state_compaction_roundtrip_and_merge_preserve_all_aliases(self):
        from gamejoa_seen_state_codec import decode_seen_state, dumps_seen_state, encode_seen_state
        import merge_gamejoa_preopen_news_radar_seen as merge
        entry = {
            'first_seen_kst': '2026-10-30T10:00:00+09:00',
            'last_seen_kst': '2026-10-30T10:00:00+09:00',
            'lanes': {'live': '2026-10-30T10:00:00+09:00'},
            'title': '한미반도체, 분기 실적 발표',
            'source_title': '한미반도체, 분기 실적 발표',
            'telegram_core_fact': '한미반도체가 분기 실적을 발표했다.',
            'source_body_digest': 'a' * 64,
            'link': 'https://example.com/article',
        }
        legacy = {'updated_at_kst': '2026-10-30T10:00:00+09:00', 'seen': {
            'link:article': copy.deepcopy(entry),
            'title:article': copy.deepcopy(entry),
            'core:article': copy.deepcopy(entry),
        }}
        compact = encode_seen_state(legacy)
        self.assertEqual(compact['_storage_format'], 'gamejoa-seen-index-v2')
        self.assertEqual(len(compact['entries']), 1)
        self.assertEqual(len(compact['seen']), 3)
        restored = decode_seen_state(compact)
        self.assertEqual(restored, legacy)
        self.assertIsNot(restored['seen']['link:article'], restored['seen']['title:article'])

        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / 'seen.json'
            state_path.write_text(json.dumps(legacy), encoding='utf-8')
            with patch.object(telegram, 'SEEN_PATH', state_path):
                loaded = telegram.load_seen_state()
                self.assertEqual(loaded['seen']['link:article']['source_body_digest'], 'a' * 64)
                telegram.save_seen_state(loaded, NOW)
            saved = json.loads(state_path.read_text(encoding='utf-8'))
            self.assertEqual(saved['_storage_format'], 'gamejoa-seen-index-v2')
            self.assertEqual(decode_seen_state(saved)['seen']['link:article']['title'], entry['title'])

        with tempfile.TemporaryDirectory() as tmp:
            remote_path = Path(tmp) / 'remote.json'
            pending_path = Path(tmp) / 'pending.json'
            remote_path.write_text(dumps_seen_state(legacy), encoding='utf-8')
            pending = {'updated_at_kst': '2026-10-30T10:05:00+09:00', 'seen': {
                'core:article': {**entry, 'last_seen_kst': '2026-10-30T10:05:00+09:00',
                                 'lanes': {'preopen': '2026-10-30T10:05:00+09:00'}},
                'event:article': {**entry, 'last_seen_kst': '2026-10-30T10:05:00+09:00',
                                  'lanes': {'preopen': '2026-10-30T10:05:00+09:00'}}
            }}
            pending_path.write_text(dumps_seen_state(pending), encoding='utf-8')
            combined = merge.merge_states(merge.load_state(remote_path), merge.load_state(pending_path))
            persisted = json.loads(dumps_seen_state(combined))
            reloaded = decode_seen_state(persisted)
            self.assertEqual(set(reloaded['seen']), {'link:article', 'title:article', 'core:article', 'event:article'})
            self.assertEqual(reloaded['seen']['core:article']['lanes'], {
                'live': '2026-10-30T10:00:00+09:00', 'preopen': '2026-10-30T10:05:00+09:00'
            })

    def test_corrupt_seen_state_fails_closed_instead_of_resending(self):
        from gamejoa_seen_state_codec import decode_seen_state
        with self.assertRaises(ValueError):
            decode_seen_state({'_storage_format': 'gamejoa-seen-index-v2', 'entries': {}, 'seen': {'article': 'missing'}})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'seen.json'
            path.write_text('{not-json', encoding='utf-8')
            with patch.object(telegram, 'SEEN_PATH', path):
                with self.assertRaises(RuntimeError):
                    telegram.load_seen_state()

    def test_received_message_recovers_missing_seen_keys_without_resending(self):
        import gamejoa_recover_delivered_seen as recovery
        folder = ROOT / 'data/gamejoa_receipt_recovery_fixture_20261006'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'seen.json'
            path.write_text(json.dumps({'seen': {'sentinel': {'title': 'Existing receipt'}}}), encoding='utf-8')
            with patch.object(telegram, 'SEEN_PATH', path), patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), \
                    patch.object(radar, 'send_telegram', side_effect=AssertionError('Recovery must not send')):
                self.assertEqual(recovery.recover_delivered_seen(folder / 'gamejoa_preopen_news_radar.json',
                                 folder / 'gamejoa_preopen_news_radar.md', folder / 'gamejoa_preopen_news_radar_delivery.json'), 7)
                self.assertEqual(recovery.recover_delivered_seen(folder / 'gamejoa_preopen_news_radar.json',
                                 folder / 'gamejoa_preopen_news_radar.md', folder / 'gamejoa_preopen_news_radar_delivery.json'), 0)
            self.assertIn('sentinel', json.loads(path.read_text(encoding='utf-8'))['seen'])

    def test_receipt_recovery_rejects_wrong_or_truncated_reports_without_seen_changes(self):
        import gamejoa_recover_delivered_seen as recovery
        folder = ROOT / 'data/gamejoa_receipt_recovery_fixture_20261006'
        receipt = json.loads((folder / 'gamejoa_preopen_news_radar_delivery.json').read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / 'seen.json'
            state.write_text('{"seen": {}}', encoding='utf-8')
            before = state.read_bytes()
            for change in ({'status': 'failed'}, {'original_chars': receipt['original_chars'] + 1},
                           {'sent_chars': receipt['sent_chars'] - 1},
                           {'report_sha256': '0' * 64}, {'sent_text_sha256': '0' * 64}):
                proof = Path(tmp) / 'receipt.json'
                proof.write_text(json.dumps({**receipt, **change}), encoding='utf-8')
                with patch.object(telegram, 'SEEN_PATH', state), patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
                    with self.assertRaises(ValueError):
                        recovery.recover_delivered_seen(folder / 'gamejoa_preopen_news_radar.json',
                            folder / 'gamejoa_preopen_news_radar.md', proof)
                self.assertEqual(before, state.read_bytes())

    def test_workflow_retains_receipt_backed_state_after_timeout(self):
        workflow = (ROOT / '.github/workflows/gamejoa-preopen-news-radar.yml').read_text(encoding='utf-8')
        self.assertIn('timeout-minutes: 40', workflow)
        step = workflow.split('- name: Commit GAMEJOA radar seen state', 1)[1].split('- name: Commit GAMEJOA article retrieval queue', 1)[0]
        self.assertIn('if: always()', step)
        self.assertIn('delivery_receipt_allows_seen_persistence', step)
        self.assertIn('python scripts/gamejoa_recover_delivered_seen.py', step)
        self.assertIn('No acknowledged Telegram delivery', step)
        receipt = workflow.index('- name: Upload report artifact')
        self.assertLess(workflow.index('python scripts/verify_gamejoa_delivery_result.py'), receipt)
        self.assertLess(receipt, workflow.index('- name: Commit GAMEJOA radar seen state'))
        self.assertIn('out/gamejoa_preopen_news_radar_delivery.json', workflow[receipt:])
        for name in ('radar seen state', 'article retrieval queue'):
            block = workflow.split('- name: Commit GAMEJOA ' + name, 1)[1].split('- name:', 1)[0]
            self.assertIn('timeout --kill-after=10s 60s git fetch --depth=1 --no-tags origin', block)
            self.assertIn('git switch --detach origin/main', block)
            self.assertIn('git push origin HEAD:main', block)
            self.assertNotIn('git push --force', block)
            if name == 'radar seen state':
                key = block.split('merge_inputs=$(git ls-tree HEAD --', 1)[1].split(')', 1)[0]
                for path in ('data/gamejoa_preopen_news_radar_seen.json',
                             'scripts/merge_gamejoa_preopen_news_radar_seen.py',
                             'scripts/gamejoa_seen_state_codec.py'):
                    self.assertIn(path, key)
                self.assertIn('[[ -n "$merged_from" && "$merge_inputs" == "$merged_from" ]]', block)
                self.assertLess(block.index('git switch --detach origin/main'), block.index('merge_inputs='))
                self.assertLess(block.index('python scripts/merge_gamejoa_preopen_news_radar_seen.py'),
                                block.index('merged_from="$merge_inputs"'))

    def test_live_selection_drops_unlisted_crime_and_unscoped_event_speech(self):
        criminal_title = '무자료 석유 팔고 전표 위조해 외항선 공급…60대 대표 징역 3년'
        criminal_body = (
            '비상장 업체 대표가 출처 불명 석유를 팔고 정유업체 전표를 위조해 외항선에 공급한 혐의로 징역 3년을 선고받았다.'
        )
        private_case = alert(criminal_title, criminal_body)
        listed_case = alert(
            '상장 정유사 임원, 무자료 석유 거래 혐의로 징역 3년',
            '상장사 임원이 회사 공시와 관련한 불법거래 혐의로 징역 3년을 선고받았다. 주주와 회사는 항소 방침을 밝혔다.',
        )

        event_title = '이소영 중기장관 "생산 자동화 넘어 제조AI 혁신 추진"'
        event_body = (
            '이 장관은 스마트비즈엑스포 개막식에서 제조AI 혁신 정책을 추진하겠다고 밝혔다. '
            '2018년 이후 6천800여개 중소기업이 스마트공장 지원을 받아왔다. '
            '새 예산, 모집 공고, 지원 대상, 시행일은 발표되지 않았다.'
        )
        policy_event = alert(event_title, event_body)
        budgeted_policy_event = alert(
            '중기부, 제조AI 지원사업 1,200억원 예산 확정',
            '중기부는 스마트비즈엑스포에서 2027년 제조AI 지원사업 예산 1,200억원을 편성하고 1,000개 중소기업 모집을 공고했다.',
        )
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            self.assertEqual(
                radar.low_impact_live_publication_reason(private_case, NOW),
                'private_business_criminal_case_without_listed_issuer_exposure',
            )
            self.assertEqual(radar.low_impact_live_publication_reason(listed_case, NOW), '')
            self.assertEqual(
                radar.low_impact_live_publication_reason(policy_event, NOW),
                'official_policy_aspiration_at_event_without_new_instrument_or_budget',
            )
            self.assertEqual(radar.low_impact_live_publication_reason(budgeted_policy_event, NOW), '')

    def test_quantified_global_industry_volume_shift_has_market_wide_scope(self):
        scope = materiality.transmission_scope(
            'AI 호황의 역설, 세계 스마트폰 출하량 20% 급감',
            [{'kind': 'selling_price_or_cost',
              'source_excerpt': '올해 3분기 세계 스마트폰 출하량은 전년 대비 20% 급감했다.'}],
        )
        self.assertEqual(scope, (3, 'quantified_global_industry_operating_shift'))

    def local_scope_alert(self, key):
        case = LOCAL_SCOPE_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version93_all_seven_received_bodies_have_market_scope(self):
        now = NOW.replace(day=6, hour=18)
        for case in LOCAL_SCOPE_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))

    def test_local_inspection_and_small_farm_subsidy_are_not_equity_catalysts(self):
        for key in ('local_fertiliser_inspection', 'local_farm_fuel_subsidy'):
            case = LOCAL_SCOPE_CASES[key]
            self.assertFalse(eligible(case['title'], case['body']))
            self.assertFalse(eligible(case['title'].replace('완주', '다른').replace('익산', '다른'),
                                     case['body'].replace('완주', '다른').replace('익산', '다른')))

    def test_local_industrial_contract_remains_a_real_market_execution(self):
        self.assertTrue(eligible('완주군, 데이터센터 1000억원 건설 계약 체결',
                                 '완주군은 6일 데이터센터 1000억원 건설 계약을 체결했다고 밝혔다.'))

    def test_national_farm_support_instrument_is_not_local_administration(self):
        self.assertTrue(eligible('정부, 전국 농업용 경유 세율 인하 시행',
                                 '정부는 6일 전국 농업용 경유의 세율을 5%에서 3%로 인하하는 고시를 개정했다.'))

    def test_weekly_etf_conditional_return_recap_needs_a_current_catalyst(self):
        case = LOCAL_SCOPE_CASES['weekly_etf_conditional_recap']
        self.assertFalse(eligible(case['title'], case['body']))
        current_flow = '6일 ETF 시장에 3000억원이 신규 순유입됐다고 거래소가 발표했다.\n' + case['body']
        self.assertTrue(eligible(case['title'], current_flow))

    def test_weekly_etf_recap_keeps_actual_power_supply_suspension(self):
        case = LOCAL_SCOPE_CASES['weekly_etf_conditional_recap']
        current = '전력회사는 6일 데이터센터 전력 공급을 중단했다고 발표했다.\n' + case['body']
        self.assertTrue(eligible(case['title'], current))

    def test_generic_build_cost_is_not_committed_capacity_investment(self):
        case = LOCAL_SCOPE_CASES['ai_factory_cost_explainer']
        self.assertFalse(eligible(case['title'], case['body']))
        self.assertFalse(materiality.evidence_is_new_event('physical_supply_or_capacity',
                         '메가와트급 AI 팩토리 하나를 구축하는 데 약 6000만달러가 투입된다.'))
        self.assertTrue(eligible('엔비디아, AI 팩토리 투자액 6000만달러 확정',
                                 '엔비디아는 6일 AI 팩토리 투자액 6000만달러를 확정했다고 공시했다.'))

    def test_new_external_gpu_result_is_separate_from_general_roi_explanation(self):
        self.assertTrue(eligible('엔비디아, GPU 반도체 외부 검증 결과 공개',
                                 '외부 기관은 6일 엔비디아 GPU 반도체의 성능 검증 결과를 공개했다. 처리량은 기존 대비 30배 증가했다.'))

    def test_foundry_core_keeps_reported_price_ranges_and_effective_periods(self):
        item = self.local_scope_alert('foundry_price_ranges')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('보도에 따르면', 'TSMC', '성숙공정', '내년 1월', '3~10%', '전망이다', '2나노', '내년 1분기', '6~8%', '전해졌다'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_foundry_price_values_and_issuer_are_not_fixed_template_values(self):
        case = LOCAL_SCOPE_CASES['foundry_price_ranges']
        title = case['title'].replace('TSMC', 'OTHER')
        body = case['body'].replace('TSMC', 'OTHER').replace('3~10%', '4~12%').replace('6~8%', '7~9%')
        core = radar.source_headline_event_fact(title, body)
        for term in ('OTHER', '4~12%', '7~9%'):
            self.assertIn(term, core)

    def test_airline_core_uses_current_schedule_not_april_rights(self):
        item = self.local_scope_alert('airline_current_schedule')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('제주항공', '부산~상하이', '25일부터 12월15일까지', '주 4회에서 주 7회', '인천~칭다오', '12월31일까지', '주 7회에서 주 11회'):
            self.assertIn(term, core)
        self.assertNotIn('4월', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_airline_schedule_changes_are_source_derived(self):
        case = LOCAL_SCOPE_CASES['airline_current_schedule']
        title = case['title'].replace('제주항공', 'OTHER항공')
        body = case['body'].replace('제주항공', 'OTHER항공').replace('주 4회에서 주 7회', '주 5회에서 주 9회')
        core = radar.source_headline_event_fact(title, body)
        for term in ('OTHER항공', '주 5회에서 주 9회'):
            self.assertIn(term, core)

    def test_publisher_ai_summary_card_is_not_reported_body(self):
        case = LOCAL_SCOPE_CASES['weekly_etf_conditional_recap']
        body = materiality.source_reported_body(case['body'])
        self.assertNotIn('AI 기사요약', body)
        self.assertNotIn('반사이익을 얻을 수 있다는 전망이 나옵니다', body)
        self.assertIn('11.09%', body)

    def test_foundry_reprint_keeps_one_event_across_titles_and_links(self):
        item = self.local_scope_alert('foundry_price_ranges')
        other = {**item, 'news': 'TSMC, 내년 파운드리 단가 인상 전망',
                 'source_title': 'TSMC, 내년 파운드리 단가 인상 전망', 'link': 'https://example.com/foundry-reprint'}
        self.assertTrue(materiality.source_event_identity(item))
        self.assertEqual(materiality.source_event_identity(item), materiality.source_event_identity(other))

    def test_foundry_changed_ranges_and_effective_periods_remain_distinct(self):
        item = self.local_scope_alert('foundry_price_ranges')
        for old, new in (('3~10%', '4~12%'), ('내년 1월', '내년 2월')):
            changed = {**item, 'source_body': item['source_body'].replace(old, new)}
            self.assertNotEqual(materiality.source_event_identity(item), materiality.source_event_identity(changed))

    def test_airline_reprint_keeps_one_event_across_titles_and_links(self):
        item = self.local_scope_alert('airline_current_schedule')
        other = {**item, 'news': '제주항공, 중국 동계 노선 증편 발표',
                 'source_title': '제주항공, 중국 동계 노선 증편 발표', 'link': 'https://example.com/airline-reprint'}
        self.assertTrue(materiality.source_event_identity(item))
        self.assertEqual(materiality.source_event_identity(item), materiality.source_event_identity(other))

    def test_airline_changed_frequencies_and_periods_remain_distinct(self):
        item = self.local_scope_alert('airline_current_schedule')
        for old, new in (('주 4회에서 주 7회', '주 4회에서 주 9회'), ('12월15일까지', '12월20일까지')):
            changed = {**item, 'source_body': item['source_body'].replace(old, new)}
            self.assertNotEqual(materiality.source_event_identity(item), materiality.source_event_identity(changed))

    def test_price_and_airline_terms_cannot_override_primary_earnings_or_contract(self):
        cases = (
            ('foundry_price_ranges', materiality.foundry_price_observation,
             'TSMC, 파운드리 단가 인상에 3분기 영업이익 10억달러', 'earnings'),
            ('foundry_price_ranges', materiality.foundry_price_observation,
             'TSMC, 파운드리 단가 인상 반영한 공급 계약 체결', 'commercial_order'),
            ('airline_current_schedule', materiality.airline_capacity_observation,
             '제주항공, 노선 증편에 3분기 영업이익 300억원', 'earnings'),
            ('airline_current_schedule', materiality.airline_capacity_observation,
             '제주항공, 노선 증편 위한 공급 계약 체결', 'commercial_order'),
        )
        for key, observe, title, focus in cases:
            item = self.local_scope_alert(key)
            changed = {**item, 'news': title, 'source_title': title, 'original_news': title}
            with self.subTest(title=title):
                self.assertEqual(materiality.focus_kind(title), focus)
                self.assertFalse(observe(title, item['source_body']))
                self.assertNotEqual(materiality.source_event_identity(item), materiality.source_event_identity(changed))
                self.assertNotEqual(radar.source_headline_event_fact(item['source_title'], item['source_body']),
                                    radar.source_headline_event_fact(title, item['source_body']))

    def primary_event_alert(self, key):
        case = PRIMARY_EVENT_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version92_all_seven_whole_bodies_replay_primary_events(self):
        now = NOW.replace(day=6, hour=17)
        for case in PRIMARY_EVENT_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))

    def test_police_roundup_cannot_become_a_clinical_approval(self):
        item = self.primary_event_alert('police_roundup_incidental_clinical')
        self.assertFalse(eligible(item['news'], item['source_body']))
        for old, new in (('고범석', '다른경찰청장'), ('신약', '반도체')):
            self.assertFalse(eligible(item['news'].replace(old, new), item['source_body'].replace(old, new)))

    def test_clinical_bribery_is_not_an_approval_but_trial_suspension_is_an_event(self):
        self.assertFalse(materiality.evidence_is_new_event('technology_or_clinical_stage',
                          '경찰은 신약 임상시험 승인 청탁 의혹과 관련해 고발장 5건을 접수해 수사 중이라고 밝혔다.'))
        self.assertTrue(materiality.evidence_is_new_event('technology_or_clinical_stage',
                         '제약사는 수사 중인 신약의 임상시험을 중단했다고 공시했다.'))
        self.assertTrue(eligible('제약기업, 신약 임상 3상 승인', '식약처는 제약기업의 신약 임상 3상을 승인했다고 6일 발표했다.'))

    def test_unrecognised_headline_requires_its_market_topic_in_reported_lead(self):
        title = '기업대표 "이번 행사 정말 뜻깊다"'
        body = '기업대표는 지역 문화행사에 참여했다고 밝혔다.\n시민들은 축하 공연을 관람했다.\n기업대표는 신약 임상시험 승인 소식도 언급했다.'
        self.assertFalse(eligible(title, body))
        self.assertTrue(eligible('기업대표 "사업 전환 본격화"',
                                 '기업대표는 반도체 생산설비 1000억원 투자를 확정했다고 6일 공시했다.'))

    def test_governance_comment_is_not_a_new_insider_trade(self):
        item = self.primary_event_alert('governance_comment_on_old_trade')
        self.assertFalse(eligible(item['news'], item['source_body']))
        self.assertTrue(eligible('최태원 회장, SK 주식 9440억원 매각 공시',
                                 'SK는 6일 최태원 회장이 SK 주식 9440억원어치를 매각한다고 공시했다.'))

    def test_governance_comment_keeps_actual_changed_trade_terms(self):
        item = self.primary_event_alert('governance_comment_on_old_trade')
        changed = 'SK는 6일 매각 계약의 의결권 조건을 변경했다고 공시했다.\n' + item['source_body']
        self.assertTrue(eligible(item['news'], changed))

    def test_logistics_information_sharing_is_not_physical_throughput(self):
        item = self.primary_event_alert('historical_logistics_data_network')
        self.assertFalse(eligible(item['news'], item['source_body']))
        self.assertFalse(materiality.evidence_is_new_event('physical_supply_or_capacity',
                          '한중일 물류 정보 공유 협력도 2년 넘게 멈춘 것으로 나타났다.'))
        self.assertTrue(eligible('물류 항만 중단, 수출 선적 차질',
                                 '항만청은 6일 물류 항만의 하역 작업이 중단돼 수출 선적이 지연됐다고 밝혔다.'))

    def test_logistics_data_outage_with_real_shipping_disruption_remains_eligible(self):
        self.assertTrue(materiality.evidence_is_new_event('physical_supply_or_capacity',
                         '물류 데이터 플랫폼이 중단돼 통관과 선적에 차질이 발생했다고 항만청이 밝혔다.'))
        self.assertTrue(eligible('정부, 중국 물류 데이터 플랫폼 수입 금지',
                                 '정부는 6일 중국 물류 데이터 플랫폼의 수입을 금지하는 규제를 발표했다.'))

    def test_annual_consensus_summary_preserves_source_forecast_and_current_numbers(self):
        item = self.primary_event_alert('annual_earnings_consensus')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('에프앤가이드', '최근 1개월', 'SK이노베이션', '올해', '전망치 평균', '10조851억원', '3분기', '2조187억원', '252%'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        audit = materiality.assess(item['source_title'], item['source_body'])
        self.assertEqual(audit['evidence'][0]['stage'], 'early_signal')

    def test_annual_consensus_values_are_source_derived_not_fixed(self):
        item = self.primary_event_alert('annual_earnings_consensus')
        title = item['source_title'].replace('SK이노베이션', 'OTHER에너지')
        body = item['source_body'].replace('SK이노베이션', 'OTHER에너지').replace('10조851억원', '11조900억원').replace('2조187억원', '3조500억원')
        core = radar.source_headline_event_fact(title, body)
        for term in ('OTHER에너지', '11조900억원', '3조500억원'):
            self.assertIn(term, core)
        self.assertFalse(materiality.annual_earnings_consensus_observation(title, body.replace('컨센서스', '목표')))

    def test_global_ev_core_preserves_population_period_volume_and_issuer_share(self):
        item = self.primary_event_alert('global_ev_volume')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('SNE리서치', '1∼8월', '플러그인하이브리드 포함', '1천372만5천대', '5.9%', '현대차그룹', '49만9천대', '20.4%', '3.2%', '3.6%'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))

    def test_enacted_credit_decree_is_separate_from_conditional_operating_start(self):
        item = self.primary_event_alert('credit_union_decree')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('6일', '국무회의', '신용협동조합법 시행령', '의결됐다', '부실채권 매입', '22일부터', '출자·금융위 의결', '11월 이후', '예정이다'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertFalse(materiality.enacted_financial_decree_observation(item['news'], item['source_body'].replace('의결됐다고', '검토한다고')))

    def test_construction_order_summary_keeps_amount_and_current_cumulative_orders(self):
        item = self.primary_event_alert('construction_order')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('2812억원', '부산 연산13구역', '수주했다', '올해', '누적 수주액', '1조7666억원'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))

    def test_ui_cleaning_does_not_change_successful_body_receipts(self):
        item = self.primary_event_alert('police_roundup_incidental_clinical')
        old_digest = materiality.verified_source_body_digest(item)
        report = materiality.source_reported_body(item['source_body'])
        for term in ('AI 추천 뉴스', '기사 스크랩', '글자크기 조절', '자동차를 숫자와 현장에서'):
            self.assertNotIn(term, report)
        self.assertIn('고발장 5건', report)
        self.assertEqual(old_digest, materiality.verified_source_body_digest(item))

    def consumer_scope_alert(self, key):
        case = CONSUMER_SCOPE_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version91_whole_receipt_replays_consumer_and_report_scope(self):
        now = NOW.replace(day=6, hour=17)
        for case in CONSUMER_SCOPE_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))

    def test_consumer_duty_free_app_is_not_a_tax_policy_event(self):
        item = self.consumer_scope_alert('airport_consumer_app')
        self.assertFalse(eligible(item['news'], item['source_body']))
        self.assertTrue(eligible('트럼프 면세 경유 도로 차량 사용 허용',
                                 HEADLINE_TERMS_CASES['diesel_tax_exemption_executive_order']['body']))

    def test_brand_profile_requires_actual_quantified_market_execution(self):
        item = self.consumer_scope_alert('food_brand_profile')
        self.assertFalse(eligible(item['news'], item['source_body']))
        self.assertTrue(eligible(item['news'], '제키스는 6일 신규 공장 설비투자 예산 500억원을 확정했다고 공시했다.\n' + item['source_body']))

    def test_hearing_robot_appeal_is_not_new_funding_or_technology_validation(self):
        item = self.consumer_scope_alert('hearing_robot_investment_appeal')
        self.assertFalse(eligible(item['news'], item['source_body']))
        self.assertTrue(eligible(item['news'], '정부는 6일 휴머노이드 설비투자 예산 1000억원을 확정했다.\n' + item['source_body']))

    def test_photo_credit_does_not_become_the_report_economic_change(self):
        body = CONSUMER_SCOPE_CASES['bok_eba_report_reprint']['body']
        reported = materiality.source_reported_body(body)
        self.assertNotIn('386억1000만', reported)
        self.assertIn('적정 경상수지는 기존 4.7%에서 3.3%', reported)
        self.assertEqual(materiality.strip_source_photo_caption('▲사업 수주 500억원을 공시했다.'), '▲사업 수주 500억원을 공시했다.')

    def test_macro_model_core_preserves_assessment_not_a_past_balance(self):
        item = self.consumer_scope_alert('bok_eba_report_reprint')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('한국은행이 발표한', 'IMF EBA 모형 개편', 'GDP 대비 적정 경상수지', '4.7%', '3.3%', '0.8%', '3.1%'):
            self.assertIn(term, core)
        self.assertNotIn('386억', core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_same_bok_report_across_publishers_dedupes_but_revision_survives(self):
        first = self.consumer_scope_alert('bok_eba_report')
        other = self.consumer_scope_alert('bok_eba_report_reprint')
        identity = materiality.source_event_identity(first)
        self.assertTrue(identity.startswith('source_event:v2:macro_model_report:'))
        self.assertEqual(identity, materiality.source_event_identity(other))
        corrected = {**other, 'source_body': other['source_body'] + '\n한국은행은 이날 보고서를 정정했다.'}
        self.assertNotEqual(identity, materiality.source_event_identity(corrected))
        self.assertFalse(materiality.source_event_identity({**first, 'body_verified': False}))

    def test_cumulative_foreign_sales_reprint_dedupes_but_amount_and_period_survive(self):
        first = self.consumer_scope_alert('retailer_foreign_sales_first_receipt')
        other = self.consumer_scope_alert('retailer_foreign_sales_reprint')
        identity = materiality.source_event_identity(first)
        self.assertTrue(identity.startswith('source_event:v2:cumulative_foreign_sales:'))
        self.assertEqual(identity, materiality.source_event_identity(other))
        for changed in ({**other, 'source_body': other['source_body'].replace('1조원', '2조원')},
                        {**other, 'published': other['published'].replace('2026-', '2027-')}):
            self.assertNotEqual(identity, materiality.source_event_identity(changed))
        self.assertFalse(materiality.source_event_identity({**first, 'body_verified': False}))

    def test_cumulative_foreign_sales_core_keeps_the_year_and_population(self):
        item = self.consumer_scope_alert('retailer_foreign_sales_reprint')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('롯데백화점', '6일', '올해 누적 외국인 고객 매출', '1조원'):
            self.assertIn(term, core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_short_cancellation_disclosure_core_keeps_execution_date(self):
        item = self.consumer_scope_alert('share_cancellation_schedule')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('삼천리자전거', '44억원', '소각을 결정', '15일'):
            self.assertIn(term, core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_successful_sales_and_report_receipts_block_cross_publisher_reprints(self):
        now = NOW.replace(day=6, hour=17)
        for first_key, other_key in (('retailer_foreign_sales_first_receipt', 'retailer_foreign_sales_reprint'),
                                     ('bok_eba_report', 'bok_eba_report_reprint')):
            first = self.consumer_scope_alert(first_key)
            other = self.consumer_scope_alert(other_key)
            state = {'seen': {'historical': {'title': first['source_title'], 'link': first['link'],
                                             'first_seen_kst': '2026-10-06T16:00:00+09:00'}}}
            with self.subTest(first=first_key), tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'):
                original = json.dumps(state).encode('utf-8')
                telegram.SEEN_PATH.write_bytes(original)
                fresh, skipped = telegram.filter_previously_seen_alerts([other], now, 'live')
                self.assertFalse(fresh)
                self.assertEqual(len(skipped), 1)
                self.assertEqual(telegram.SEEN_PATH.read_bytes(), original)

    def test_sales_and_report_aliases_never_seed_missing_or_changed_evidence(self):
        state = {'seen': {}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertFalse(state['seen'])
        first = self.consumer_scope_alert('retailer_foreign_sales_first_receipt')
        self.assertFalse(materiality.audited_source_event_identity({**first, 'source_body': first['source_body'] + '\n정정 공시.'}))

    def headline_terms_alert(self, key):
        case = HEADLINE_TERMS_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_second_version90_whole_receipt_replays_headline_terms(self):
        now = NOW.replace(day=6, hour=17)
        for case in HEADLINE_TERMS_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))

    def test_two_reporter_names_do_not_become_the_policy_actor(self):
        core = radar.normalized_article_sentence('[세종=뉴시스]여동준 박광온 기자 = 정부가 24억 달러를 송금했다.')
        self.assertEqual(core, '정부가 24억 달러를 송금했다.')
        self.assertEqual(radar.normalized_article_sentence('김경택기자 = 삼성전기는 공급계약을 체결했다.'),
                         '삼성전기는 공급계약을 체결했다.')

    def test_paid_project_core_retains_not_yet_signed_power_purchase_contract(self):
        item = self.headline_terms_alert('paid_texas_project_pending_ppa')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('이형일', '텍사스 천연가스 발전소', '지난 1일', '24억 달러', '송금', '전력구매계약은 아직 체결되지 않았', '향후 체결'):
            self.assertIn(term, core)
        self.assertNotIn('여동준', core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_diesel_core_reports_signed_tax_scope_not_war_background(self):
        item = self.headline_terms_alert('diesel_tax_exemption_executive_order')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('트럼프', '면세 경유', '도로 차량', '행정명령에 서명', '갤런당 24센트', '사용 범위'):
            self.assertIn(term, core)
        self.assertNotIn('러시아', core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_regional_hearing_advocacy_is_not_a_new_capex_commitment(self):
        item = self.headline_terms_alert('regional_cluster_advocacy_not_new_capex')
        self.assertFalse(eligible(item['news'], item['source_body']))
        self.assertTrue(eligible(item['news'], '정부는 6일 반도체산단 기반시설 투자 예산 1000억원을 확정했다.\n' + item['source_body']))

    def test_semiconductor_sales_core_retains_cumulative_period_and_moving_average(self):
        item = self.headline_terms_alert('semiconductor_sales_period_and_ma_basis')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('미국 반도체산업협회(SIA)', '1~8월', '누적 매출', '1조달러', '1597억4000만달러', '6~8월', '3개월 이동평균', '144.3%'):
            self.assertIn(term, core)
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('3개월 이동평균', '8월 단월 매출')}))

    def test_disclosed_contract_core_retains_counterparty_end_date_and_revenue_share(self):
        item = self.headline_terms_alert('refractory_contract_period_share')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('조선내화', '포스코', '351억원', '내화물', '내년 3월 31일까지', '6.60%'):
            self.assertIn(term, core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_foreign_customer_sales_core_is_cumulative_not_regional_subset(self):
        item = self.headline_terms_alert('retailer_cumulative_foreign_sales')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('롯데백화점', '올해 누적', '외국인 고객 매출', '1조원', '돌파'):
            self.assertIn(term, core)
        self.assertNotIn('수도권을 제외', core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_rounded_mlcc_reprint_uses_individually_verified_alias_not_rounding_rule(self):
        item = self.headline_terms_alert('mlcc_rounded_reprint')
        first = self.hearing_speculation_alert('mlcc_first_exact_disclosure')
        self.assertEqual(materiality.source_event_identity(first), materiality.source_event_identity(item))
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('2027년', '1~12월', '약 2900억 원', '올해 5월', '약 3조9000억 원'):
            self.assertIn(term, core)
        changed = {**item, 'source_body': item['source_body'].replace('2027년 1월 1일', '2027년 1월 2일')}
        self.assertFalse(materiality.audited_source_event_identity(changed))

    def hearing_speculation_alert(self, key):
        case = HEARING_SPECULATION_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version90_eight_full_bodies_replay_hearing_speculation(self):
        now = NOW.replace(day=6, hour=16)
        for case in HEARING_SPECULATION_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))

    def test_interrogative_cooperation_interest_is_not_execution(self):
        for ending in ('협력 범위를 넓힐지도 관심이다.', '협력이 구체화될지 주목된다.', '협력 접점을 늘릴지 관심이 쏠린다.'):
            body = 'AMD가 차세대 AI 서버 공급 확대를 앞둔 만큼 이번 방한에서 ' + ending
            for kind in ('physical_supply_or_capacity', 'technology_or_clinical_stage', 'customer_discussions'):
                self.assertFalse(materiality.evidence_is_new_event(kind, body), (kind, body))

    def test_signed_contract_survives_interrogative_extra_cooperation(self):
        body = 'AMD는 삼성전자와 2027년 AI 반도체 공급계약 100억원을 체결했으며, 협력 범위를 더 넓힐지 관심이다.'
        self.assertTrue(materiality.evidence_is_new_event('commercial_order', body))

    def test_hearing_responsibility_and_apology_are_not_market_changes(self):
        for key in ('capex_decision_blame', 'etf_past_decision_blame', 'etf_apology_reprint'):
            item = self.hearing_speculation_alert(key)
            self.assertEqual(materiality.assess(item['news'], item['source_body'])['reason'],
                             'retrospective_hearing_without_new_market_instrument')
        for row in ('투자계획의 결정 주체가 도마 위에 올랐다.', '레버리지 ETF 도입 취지는 규제의 비대칭성 완화였다고 설명했다.',
                    '정책 의도와 달리 시장 변동성을 확대한 데 무거운 마음을 가지고 있다고 밝혔다.'):
            for kind in ('capital_or_shareholder_action', 'policy_scope_or_stage', 'market_price_or_flow'):
                self.assertFalse(materiality.evidence_is_new_event(kind, row))

    def test_new_etf_instrument_survives_a_hearing_apology(self):
        item = self.hearing_speculation_alert('etf_past_decision_blame')
        body = '금융위는 단일종목 레버리지 ETF 규정을 개정했다. 기본예탁금은 7일부터 1000만원에서 3000만원으로 상향하며 시행일을 확정했다.\n' + item['source_body']
        self.assertTrue(eligible(item['news'], body))

    def test_conditional_project_payment_core_retains_condition_and_uncertainty(self):
        item = self.hearing_speculation_alert('conditional_nuclear_payment')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('최대 100억달러', '우선지급 방안', '이형일', '국내법 절차 완료 후', '연내 송금이 가능', '회수 시점·규모는 협의 중'):
            self.assertIn(term, core)
        self.assertNotIn('지급했다', core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_energy_report_core_keeps_targets_and_does_not_repeat_capacity(self):
        item = self.hearing_speculation_alert('energy_work_plan_targets')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('국회에 보고', '2030년', '100GW', '3GW', '2040년', '목표', 'ESS', '유연접속'):
            self.assertIn(term, core)
        self.assertEqual(core.count('100GW'), 1)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_mlcc_core_keeps_period_and_disclosed_revenue_share(self):
        for key in ('mlcc_reprint_exact_disclosure', 'mlcc_first_exact_disclosure'):
            item = self.hearing_speculation_alert(key)
            core = radar.verified_alert_core(item, item['source_title'])
            for term in ('삼성전기', '글로벌 대형기업', '2856억원', '내년 1월 1일', '12월 31일', '지난해 매출의 2.5%'):
                self.assertIn(term, core)
            self.assertTrue(radar.source_core_fact_errors(item))

    def test_mlcc_same_disclosure_terms_dedupe_but_changes_survive(self):
        first = self.hearing_speculation_alert('mlcc_first_exact_disclosure')
        reprint = self.hearing_speculation_alert('mlcc_reprint_exact_disclosure')
        key = materiality.source_event_identity(first)
        self.assertTrue(key.startswith('source_event:v2:commercial_order:'))
        self.assertEqual(key, materiality.source_event_identity(reprint))
        for old, new in (('2856억원', '2857억원'), ('1월 1일', '1월 2일'), ('2.5%', '2.6%'), ('글로벌 대형기업', '마이크로소프트')):
            self.assertNotEqual(key, materiality.source_event_identity({**first, 'source_body': first['source_body'].replace(old, new)}))
        changed = {**first, 'source_body': first['source_body'].replace(
            '\n◎공감언론', '\n삼성전기는 해당 공급계약을 위한 설비투자 예산 500억원을 확정했다고 공시했다.\n◎공감언론')}
        self.assertNotEqual(key, materiality.source_event_identity(changed))

    def test_mlcc_related_content_after_reporter_footer_is_not_new_execution(self):
        first = self.hearing_speculation_alert('mlcc_first_exact_disclosure')
        contaminated = {**first, 'source_body': first['source_body'] + '\n삼성전기는 해당 공급계약을 위한 설비투자 예산 500억원을 확정했다고 공시했다.'}
        self.assertEqual(materiality.source_event_identity(first), materiality.source_event_identity(contaminated))

    def test_mlcc_previous_successful_receipt_blocks_other_publisher_reprint(self):
        first = self.hearing_speculation_alert('mlcc_first_exact_disclosure')
        reprint = self.hearing_speculation_alert('mlcc_reprint_exact_disclosure')
        now = NOW.replace(day=6, hour=16)
        state = {'seen': {'historical': {'title': first['source_title'], 'link': first['link'],
                                         'first_seen_kst': '2026-10-06T11:52:00+09:00'}}}
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'):
            original = json.dumps(state).encode('utf-8')
            telegram.SEEN_PATH.write_bytes(original)
            fresh, skipped = telegram.filter_previously_seen_alerts([reprint], now, 'live')
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            self.assertEqual(telegram.SEEN_PATH.read_bytes(), original)
            changed = {**reprint, 'source_body': reprint['source_body'].replace('2.5%', '2.6%'),
                       'link': 'https://www.edaily.co.kr/News/Read?newsId=new-mlcc-terms'}
            fresh, _ = telegram.filter_previously_seen_alerts([changed], now, 'live')
            self.assertEqual(len(fresh), 1)

    def test_mlcc_verified_alias_cannot_seed_a_missing_receipt(self):
        first = self.hearing_speculation_alert('mlcc_first_exact_disclosure')
        identity = materiality.source_event_identity(first)
        state = {'seen': {}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertNotIn('event:' + telegram.digest_seen(identity), state['seen'])
        changed = {**first, 'source_body': first['source_body'].replace('2856억원', '2857억원')}
        self.assertFalse(materiality.audited_source_event_identity(changed))

    def material_execution_alert(self, key):
        case = MATERIAL_EXECUTION_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version89_all_seven_bodies_replay_material_execution(self):
        now = NOW.replace(day=6, hour=15)
        for case in MATERIAL_EXECUTION_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))

    def test_past_shared_political_statement_is_not_current_price_or_earnings(self):
        item = self.material_execution_alert('retail_survey_not_prior_speech')
        for kind in ('selling_price_or_cost', 'earnings_or_guidance'):
            self.assertFalse(materiality.evidence_is_new_event(kind, item['telegram_core_fact']))
        self.assertFalse(eligible(item['source_title'], item['source_body']))
        self.assertTrue(eligible('교촌에프앤비, 3분기 영업이익 20% 증가',
                                 '교촌에프앤비는 3분기 매출 1500억원, 영업이익 120억원으로 전년 대비 20% 증가했다고 공시했다.'))

    def test_popup_target_attainment_is_not_company_earnings_but_new_capex_survives(self):
        case = MATERIAL_EXECUTION_CASES['popup_not_material_issuer_earnings']
        self.assertFalse(eligible(case['title'], case['body']))
        self.assertTrue(eligible('현대백화점, 신규 물류센터에 500억원 투자 확정',
                                 '현대백화점은 신규 물류센터 건설에 500억원을 투자하기로 확정했다고 6일 공시했다.'))

    def test_structured_filing_core_retains_client_exact_amount_and_period(self):
        item = self.material_execution_alert('structured_wafer_inspection_contract')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('넥스틴', 'SK하이닉스', '254.4억원', '웨이퍼 검사 시스템', '2026년 10월 03일', '2027년 11월 25일', '38.02%'):
            self.assertIn(term, core)
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('254.4억원', '254억원')}))

    def test_structured_contract_terms_do_not_merge_nearby_amount_or_new_customer(self):
        item = self.material_execution_alert('structured_wafer_inspection_contract')
        identity = materiality.source_event_identity(item)
        self.assertTrue(identity.startswith('source_event:v2:commercial_order:'))
        for before, after in (('254.4억원', '254억원'), ('SK하이닉스', '삼성전자'), ('2027년 11월 25일', '2028년 11월 25일')):
            self.assertNotEqual(identity, materiality.source_event_identity({**item, 'source_body': item['source_body'].replace(before, after)}))

    def test_data_center_core_retains_actual_stop_authority_operator_and_reason(self):
        item = self.material_execution_alert('data_center_permit_stop')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('지난주', '인도네시아', '서부 자바 주', 'BDx', '공사 중단', '인허가 미발급'):
            self.assertIn(term, core)
        self.assertNotIn('전문가들은', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.is_actionable_local_dc_policy({**item, 'telegram_core_fact': core, 'local_dc_policy': True}))
        self.assertFalse(radar.is_actionable_local_dc_policy({**item, 'body_verified': False, 'local_dc_policy': True}))

    def test_lta_core_distinguishes_new_contract_from_cumulative_bookings(self):
        item = self.material_execution_alert('mlcc_contract_and_cumulative_lta')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('2027년 1~12월', '약 2900억 원', '올해 5월', '공시한 LTA 합계', '약 3조 9000억 원'):
            self.assertIn(term, core)
        self.assertNotIn('4조', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        changed = {**item, 'source_body': item['source_body'].replace('올해 5월', '지난해 8월')}
        changed_core = radar.verified_alert_core(changed, changed['source_title'])
        self.assertIn('지난해 8월부터', changed_core)
        self.assertNotIn('올해 5월', changed_core)

    def test_fund_core_separates_policy_support_private_matching_and_applicants(self):
        item = self.material_execution_alert('fund_matching_execution')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('최소 3000억원', '1926억원', '민간자금 1074억원', '추가 확보해야', '지원 운용사는 1곳'):
            self.assertIn(term, core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_clinical_core_retains_comparator_duration_and_not_approval(self):
        item = self.material_execution_alert('clinical_result_not_only_conference')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('JW중외제약', '엠파가드', '24주', '0.81%', '0.24%', '55.7%', '25.5%', '대조군'):
            self.assertIn(term, core)
        self.assertNotIn('승인', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('0.81%', '0.24%')}))

    def foreground_terms_alert(self, key):
        case = FOREGROUND_TERMS_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version88_all_source_bodies_retain_concrete_foreground_terms(self):
        now = NOW.replace(day=6, hour=15)
        for case in FOREGROUND_TERMS_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]['telegram_core_fact']))

    def test_caption_boundary_retains_following_article_sentence(self):
        item = self.foreground_terms_alert('regulatory_package_split_clauses_and_caption')
        cleaned = materiality.source_reported_body(item['source_body'])
        self.assertIn('정부가 자동차 내부 디스플레이', cleaned)
        self.assertNotIn('24.6형 OLED', cleaned)
        self.assertNotIn('(사진=', cleaned)
        self.assertEqual(materiality.strip_source_photo_caption('▲전기차 판매 20% 증가'), '▲전기차 판매 20% 증가')
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_split_regulation_clauses_use_same_package_not_caption_or_meeting_date(self):
        item = self.foreground_terms_alert('regulatory_package_split_clauses_and_caption')
        old = self.execution_scope_alert('regulatory_package_reprint')
        identity = materiality.source_event_identity(item)
        self.assertEqual(identity, materiality.source_event_identity(old))
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('수출입공고 개정', '연내', '2027년 1분기', '계획'):
            self.assertIn(term, core)
        self.assertNotIn('GV90', core)
        for old_value, new_value in (('2027년 1분기', '2027년 2분기'), ('연내 개정', '2028년 개정'),
                                     ('개정할 계획', '개정했다'), ('6일 규제', '7일 규제'),
                                     ('재생에너지 특구', '전국 모든 지역')):
            self.assertNotEqual(identity, materiality.source_event_identity({
                **item, 'source_body': item['source_body'].replace(old_value, new_value)}))

    def test_one_named_bill_across_publishers_preserves_new_stage_or_actor(self):
        item = self.foreground_terms_alert('bill_reprint_with_investment_vehicle')
        old = self.policy_scope_alert('legislative_action_not_prior_speech')
        identity = materiality.source_event_identity(item)
        self.assertTrue(identity.startswith('source_event:v2:legislative_action:'))
        self.assertEqual(identity, materiality.source_event_identity(old))
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('오세희', '발의했다', '투자전문회사 설립', '중소기업·중견기업'):
            self.assertIn(term, core)
        for old_value, new_value in (('오세희', '김미래'), ('신안보 혁신기업', '미래 에너지기업'),
                                     ('대표 발의했다', '통과했다')):
            self.assertNotEqual(identity, materiality.source_event_identity({
                **item, 'source_body': item['source_body'].replace(old_value, new_value)}))
        self.assertTrue(radar.source_core_fact_errors(item))

        no_ai_body = item['source_body'].replace('인공지능(AI)·', '')
        no_ai_core = radar.source_headline_event_fact(item['source_title'], no_ai_body)
        self.assertNotIn('AI·', no_ai_core)

    def test_capacity_contract_summary_keeps_customer_quantity_and_pending_expansion(self):
        item = self.foreground_terms_alert('cooling_contract_with_named_customer')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('LG전자', '에어 컨트롤 콘셉트', '5GW', '칠러', '장기 공급계약', 'CDU 공급 확대는 논의 중'):
            self.assertIn(term, core)
        self.assertNotIn('6000억원', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        identity = materiality.source_event_identity(item)
        for old_value, new_value in (('5GW', '6GW'), ('에어 컨트롤 콘셉트', '다른 고객'), ('논의 중', '체결했다')):
            self.assertNotEqual(identity, materiality.source_event_identity({
                **item, 'source_body': item['source_body'].replace(old_value, new_value)}))

    def test_named_bill_cross_run_reprint_is_quiet_but_new_actor_is_fresh(self):
        old = self.policy_scope_alert('legislative_action_not_prior_speech')
        item = self.foreground_terms_alert('bill_reprint_with_investment_vehicle')
        now = NOW.replace(day=6, hour=15)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'):
            telegram.record_seen_alerts([old], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([item], now, 'live')
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            changed = {**item, 'source_body': item['source_body'].replace('오세희', '김미래'),
                       'link': 'https://www.newsis.com/view/new-law-actor'}
            fresh, _ = telegram.filter_previously_seen_alerts([changed], now, 'live')
            self.assertEqual(len(fresh), 1)

    def test_regulatory_package_cross_run_reprint_is_quiet_but_new_deadline_is_fresh(self):
        old = self.execution_scope_alert('regulatory_package_reprint')
        item = self.foreground_terms_alert('regulatory_package_split_clauses_and_caption')
        now = NOW.replace(day=6, hour=15)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'):
            telegram.record_seen_alerts([old], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([item], now, 'live')
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            changed = {**item, 'source_body': item['source_body'].replace('2027년 1분기', '2027년 2분기'),
                       'link': 'https://www.etoday.co.kr/news/view/new-package-deadline'}
            fresh, _ = telegram.filter_previously_seen_alerts([changed], now, 'live')
            self.assertEqual(len(fresh), 1)

    def test_capacity_contract_receipt_migration_preserves_material_followups(self):
        item = self.foreground_terms_alert('cooling_contract_with_named_customer')
        proof = next(row for row in materiality.verified_event_aliases()
                     if row['message_id'] == 2285 and row['source_event_identity'].startswith('source_event:v2:capacity_supply_contract:'))
        now = NOW.replace(day=6, hour=15)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'):
            state = {'seen': {'old-receipt': {'title': proof['source_title'], 'link': proof['link'],
                                            'first_seen_kst': '2026-10-06T07:07:00+09:00'}}}
            telegram.SEEN_PATH.write_text(json.dumps(state), encoding='utf-8')
            fresh, skipped = telegram.filter_previously_seen_alerts([item], now, 'live')
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            for old_value, new_value in (('5GW', '6GW'), ('에어 컨트롤 콘셉트', '다른 고객'),
                                         ('논의 중', '체결했다'), ('6일 밝혔다', '7일 밝혔다')):
                with self.subTest(change=new_value):
                    changed = {**item, 'source_body': item['source_body'].replace(old_value, new_value),
                               'link': 'https://biz.heraldcorp.com/article/new-capacity-contract'}
                    fresh, _ = telegram.filter_previously_seen_alerts([changed], now, 'live')
                    self.assertEqual(len(fresh), 1)

    def test_vehicle_volume_retains_period_population_growth_and_regional_decline(self):
        item = self.foreground_terms_alert('vehicle_volume_period_and_regional_counterfact')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('현대차그룹', '1~8월', 'BEV·PHEV', '49만9500대', '20.4%', '5.9%', '북미', '23.4% 감소'):
            self.assertIn(term, core)
        self.assertTrue(radar.source_core_fact_errors(item))
        for old_value, new_value in (('20.4%', '16.1%'), ('BEV·PHEV', 'BEV'), ('23.4% 감소', '23.4% 증가')):
            self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace(old_value, new_value)}))

    def test_marine_delivery_keeps_partial_application_and_attributed_capacity_claim(self):
        item = self.foreground_terms_alert('marine_delivery_partial_technology_and_claim')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('HD현대', '하이브리드 타입을 부분 적용', '프랑스 선사', '1만3000TEU', '인도했다', '10% 이상', '회사는', '설명했다'):
            self.assertIn(term, core)
        self.assertNotIn('부사장은', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('부분 적용', '전면 적용')}))

    def test_policy_advice_does_not_hide_actual_bill_or_current_tariff_execution(self):
        case = FOREGROUND_TERMS_CASES['scholarly_policy_advice_not_new_execution']
        self.assertFalse(eligible(case['title'], case['body']))
        self.assertTrue(eligible('농지법 개정 필요…의원, 특별법 발의',
                                 '오세희 의원은 6일 농지 공급 규제를 완화하는 특별법안을 발의했다. ' + case['body']))

    def test_property_stress_core_keeps_loan_scope_and_does_not_call_it_delinquency(self):
        item = self.foreground_terms_alert('commercial_property_refinancing_stress')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('미국', 'FTSE', '8월 말', '이달 2일', '8% 넘게', '트렙', '8월 CMBS', '11.42%', '특수관리', '2013년 2월'):
            self.assertIn(term, core)
        self.assertNotIn('연체율', core)
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('특수관리 대상', '연체 상태')}))
        self.assertFalse(materiality.commercial_property_stress_observation(
            item['source_title'], item['source_body'].replace('미국', '일본')))

    def execution_scope_alert(self, key):
        case = EXECUTION_SCOPE_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version87_entire_receipt_checks_quantified_current_execution(self):
        now = NOW.replace(day=6, hour=14)
        for case in EXECUTION_SCOPE_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                item = classify(case, now)
                selected = radar.quality_display_alerts([item], 30) if item else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]['telegram_core_fact']))

    def test_construction_reprints_share_one_precisely_scoped_event(self):
        item = self.execution_scope_alert('construction_reprint_same_lot_share_duration')
        old = self.program_scope_alert('construction_total_not_company_share')
        identity = materiality.source_event_identity(item)
        self.assertTrue(identity.startswith('source_event:v2:construction_order:'))
        self.assertEqual(identity, materiality.source_event_identity(old))
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('제9공구', '8천65억원', '45%', '3천629억원', '60개월'):
            self.assertIn(term, core)
        self.assertTrue(radar.source_core_fact_errors(item))
        for old_value, new_value in (('9공구', '10공구'), ('8천65억원', '8천66억원'),
                                     ('45.0%', '46.0%'), ('60개월', '61개월'),
                                     ('국가철도공단', '다른발주기관'), ('6일 밝혔다', '7일 밝혔다')):
            changed = {**item, 'source_title': item['source_title'].replace(old_value, new_value),
                       'source_body': item['source_body'].replace(old_value, new_value)}
            self.assertNotEqual(identity, materiality.source_event_identity(changed))

    def test_named_regulatory_package_dedupes_only_same_scope_stage_and_dates(self):
        item = self.execution_scope_alert('regulatory_package_reprint')
        old = self.policy_scope_alert('display_regulation_implementation')
        identity = materiality.source_event_identity(item)
        self.assertTrue(identity.startswith('source_event:v2:regulatory_package:'))
        self.assertEqual(identity, materiality.source_event_identity(old))
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('수입 승인 대상에서 제외', '연내', '수출입공고 개정', '내년 1분기', '계획'):
            self.assertIn(term, core)
        self.assertTrue(radar.source_core_fact_errors(item))
        for old_value, new_value in (('연내', '2028년'), ('내년 1분기', '내년 2분기'),
                                     ('개정을 추진한다', '개정을 시행했다'), ('6일 밝혔다', '7일 밝혔다'),
                                     ('현장규제 개선방안', '현장규제 추가개선방안')):
            self.assertNotEqual(identity, materiality.source_event_identity({
                **item, 'source_body': item['source_body'].replace(old_value, new_value)}))

    def test_cooling_summary_binds_new_model_claim_and_each_certification_stage(self):
        item = self.execution_scope_alert('industrial_cooling_model_and_certification')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('65LC', '최대 85%', '설명이다', "1.3MW '65LL'", '엔비디아 인증', '2.6MW 제품 인증은 추진 중'):
            self.assertIn(term, core)
        self.assertNotIn('48MW', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('인증은 추진 중', '인증을 받았')}))
        self.assertNotEqual(materiality.source_event_identity(item), materiality.source_event_identity({
            **item, 'source_body': item['source_body'].replace('85%', '90%')}))

    def test_thermal_policy_core_keeps_instrument_cost_payers_and_deadline(self):
        item = self.execution_scope_alert('thermal_lifespan_cost_sharing_review')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('일본 경제산업성', '휴·폐지', '1~3년', '전력 소매 공급자', '비용을 분담', '검토한다', '올해 안'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_clinical_recommendation_does_not_erase_failed_endpoints(self):
        item = self.execution_scope_alert('pre_submission_recommendation_with_failed_endpoints')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('한독', '레졸루트', '에르소데투그(RZ358)', '허가신청 전 미팅', '권고받았다', '3상', '1차·주요 2차', '충족하지 못했다'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        for old_value, new_value in (('권고받았다', '승인받았다'), ('충족하지 못했다', '충족했다')):
            self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace(old_value, new_value)}))

    def test_poll_gate_preserves_current_policy_execution_and_real_macro_releases(self):
        case = EXECUTION_SCOPE_CASES['political_poll_with_economic_background']
        self.assertFalse(eligible(case['title'], case['body']))
        self.assertTrue(eligible('트럼프, 지지율 하락 속 반도체 관세 행정명령 서명',
                                 '트럼프 대통령은 6일 반도체 관세를 15%로 부과하는 행정명령에 서명했다고 발표했다. ' + case['body']))
        self.assertTrue(eligible('美 소비자심리지수 하락…미시간대 10월 예비치 발표',
                                 '미시간대는 10월 소비자심리지수가 58.0으로 전월 60.0에서 하락했다고 6일 발표했다.'))

    def test_construction_and_regulation_reprints_are_suppressed_across_publishers_and_runs(self):
        now = NOW.replace(day=6, hour=14)
        pairs = ((self.program_scope_alert('construction_total_not_company_share'),
                  self.execution_scope_alert('construction_reprint_same_lot_share_duration')),
                 (self.policy_scope_alert('display_regulation_implementation'),
                  self.execution_scope_alert('regulatory_package_reprint')))
        for old, current in pairs:
            with self.subTest(title=current['source_title']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(len(radar.quality_display_alerts([old, current], 30)), 1)
                with tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'):
                    telegram.record_seen_alerts([old], now)
                    before = telegram.SEEN_PATH.read_bytes()
                    fresh, skipped = telegram.filter_previously_seen_alerts([current], now, 'live')
                    self.assertFalse(fresh)
                    self.assertEqual(len(skipped), 1)
                    self.assertEqual(before, telegram.SEEN_PATH.read_bytes())

    def test_changed_regulatory_zone_or_issued_stage_cannot_use_old_package_alias(self):
        item = self.execution_scope_alert('regulatory_package_reprint')
        identity = materiality.source_event_identity(item)
        for body in (item['source_body'].replace('재생에너지 특구 내', '전국 모든 지역 내'),
                     item['source_body'].replace('내년 1분기', '2028년 1분기'),
                     item['source_body'].replace('총칭명', '실제 물질명'),
                     item['source_body'].replace('공표할 계획이다', '공표했다')):
            self.assertNotEqual(identity, materiality.source_event_identity({**item, 'source_body': body}))

    def policy_scope_alert(self, key):
        case = POLICY_SCOPE_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version86_entire_receipt_replays_current_events_not_prior_speeches(self):
        now = NOW.replace(day=6, hour=13)
        for case in POLICY_SCOPE_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                item = classify(case, now)
                selected = radar.quality_display_alerts([item], 30) if item else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]['telegram_core_fact']))

    def test_named_delivery_ignores_english_model_alias_and_caption_award(self):
        item = self.policy_scope_alert('model_delivery_with_english_alias')
        original = self.delivery_scope_alert('cockpit_delivery_newsis')
        self.assertEqual(materiality.commercial_delivery_terms(item['source_title'], item['source_body'], item['published'])['customer'], '르노그룹')
        self.assertEqual(materiality.source_event_identity(item), materiality.source_event_identity(original))
        for body in (item['source_body'].replace('뉴 트래픽 이테크 일렉트릭', '다른 차종'),
                     item['source_body'].replace('르노그룹', '다른고객'),
                     item['source_body'].replace('공급한다.', '추가 공급한다.')):
            self.assertNotEqual(materiality.source_event_identity(item), materiality.source_event_identity({**item, 'source_body': body}))

    def test_scoped_anonymous_order_dedupes_only_exact_date_equipment_markets_and_target(self):
        item = self.policy_scope_alert('anonymous_battery_order_reprint')
        old = self.postdeploy_scope_alert('battery_order_with_expansion_target')
        identity = materiality.source_event_identity(item)
        self.assertTrue(identity.startswith('source_event:v2:scoped_anonymous_order:'))
        self.assertEqual(identity, materiality.source_event_identity(old))
        for body in (item['source_body'].replace('250억원', '350억원'),
                     item['source_body'].replace('A사', 'B사'),
                     item['source_body'].replace('스태킹', '검사'),
                     item['source_body'].replace('유럽', '미국'),
                     item['source_body'].replace('6일 밝혔다', '7일 밝혔다'),
                     item['source_body'] + ' 이번 계약 금액은 100억원이다.'):
            self.assertNotEqual(identity, materiality.source_event_identity({**item, 'source_body': body}))
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('엠플러스', 'A사', '노칭', '스태킹', '250억원', '목표다'):
            self.assertIn(term, core)
        self.assertNotIn('250억원을 수주', core)
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_legislation_core_preserves_draft_stage_and_current_actor(self):
        item = self.policy_scope_alert('legislative_action_not_prior_speech')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('오세희', '신안보 혁신기업 육성에 관한 특별법', '대표발의했다', '중소기업·중견기업'):
            self.assertIn(term, core)
        self.assertNotIn('지난 6월', core)
        self.assertNotIn('통과했다', core)
        self.assertNotIn('이 대통령은 당시', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        changed = {**item, 'source_title': item['source_title'].replace('오세희', '김미래'),
                   'source_body': item['source_body'].replace('오세희', '김미래').replace('신안보 혁신기업 육성', '첨단산업 경쟁력 강화')}
        changed_core = radar.verified_alert_core(changed, changed['source_title'])
        self.assertIn('김미래', changed_core)
        self.assertIn('첨단산업 경쟁력 강화', changed_core)

    def test_regulatory_core_keeps_implementation_timing_not_generic_announcement(self):
        item = self.policy_scope_alert('display_regulation_implementation')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('수입 승인 대상에서 제외', '연내', '수출입공고 개정', '보안 가이드라인', '내년 1분기', '계획'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))

    def test_hearing_goals_and_precommercial_pilots_do_not_block_committed_execution(self):
        for key in ('national_hearing_energy_aspiration', 'precommercial_cxl_validation_mou'):
            case = POLICY_SCOPE_CASES[key]
            self.assertFalse(eligible(case['title'], case['body']))
        self.assertTrue(eligible('기후장관, 재생에너지 예산 1000억원 증액 확정',
                                 '기후장관은 6일 국정감사에서 재생에너지 지원 예산을 1000억원 증액했다고 발표했다.'))
        telecom = NOISE_CASES['telecom_operating_requirement_is_policy_change']
        self.assertTrue(eligible(telecom['title'], '정부는 국정감사에서 정책 방안을 설명했다. ' + telecom['body']))
        pilot = POLICY_SCOPE_CASES['precommercial_cxl_validation_mou']
        self.assertTrue(eligible('반도체기업, CXL 공급 계약 체결',
                                 '반도체기업은 신규 고객과 100억원의 CXL 공급 계약을 체결했다고 6일 밝혔다. ' + pilot['body']))

    def program_scope_alert(self, key):
        case = PROGRAM_SCOPE_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version85_whole_receipt_keeps_five_distinct_source_events(self):
        now = NOW.replace(day=6, hour=13)
        selected_all = []
        for case in PROGRAM_SCOPE_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                item = classify(case, now)
                selected = radar.quality_display_alerts([item], 30) if item else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]['telegram_core_fact']))
                selected_all.extend(selected)
        with patch.object(radar.base, 'kst_now', return_value=now):
            self.assertEqual(len(radar.quality_display_alerts(selected_all, 30)), 5)

    def test_signed_materials_development_mou_is_one_event_not_future_customer_order(self):
        first = self.program_scope_alert('battery_development_mou_edaily')
        second = self.program_scope_alert('battery_development_mou_zdnet')
        identity = materiality.source_event_identity(first)
        self.assertTrue(identity.startswith('source_event:v2:industrial_development_mou:'))
        self.assertEqual(identity, materiality.source_event_identity(second))
        for body in (second['source_body'].replace('삼성SDI', '다른고객'),
                     second['source_body'].replace('전고체 배터리용 소재개발', '전력 반도체개발'),
                     second['source_body'].replace('6일 밝혔다', '7일 밝혔다'),
                     second['source_body'].replace('체결했다고', '체결할 예정이라고')):
            self.assertNotEqual(identity, materiality.source_event_identity({**second, 'source_body': body}))
        for item in (first, second):
            core = radar.verified_alert_core(item, item['source_title'])
            for value in ('에코프로비엠', '삼성SDI', '전고체', '업무협약(MOU)', '체결했다고 6일 밝혔다'):
                self.assertIn(value, core)
            self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
            self.assertTrue(radar.source_core_fact_errors(item))
            self.assertNotIn('양산 완료', core)

    def test_research_award_title_variants_keep_budget_and_receipt_identity(self):
        item = self.program_scope_alert('research_award_reprint_different_headline')
        old = self.postdeploy_scope_alert('national_research_award_two_budgets')
        self.assertEqual(materiality.source_event_identity(item), materiality.source_event_identity(old))
        self.assertTrue(materiality.source_event_identity(item).startswith('source_event:v2:research_award:'))
        core = radar.verified_alert_core(item, item['source_title'])
        for value in ('차세대 협동로봇', '지능형 용접 솔루션', '2건', '989억원', '681억원'):
            self.assertIn(value, core)
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertNotEqual(materiality.source_event_identity(item), materiality.source_event_identity({
            **item, 'source_body': item['source_body'].replace('989억원', '1089억원')}))

    def test_v100_actual_research_award_cross_publisher_and_changed_terms(self):
        newsis = alert("두산로보틱스, '한국형 피지컬 AI' 시동…989억 국책과제 수주",
                       "두산로보틱스는 산업통상부와 한국산업기술기획평가원이 공동 주관한 'K온디바이스 AI 반도체 기술개발사업'과 '로봇산업 기술개발사업'에서 제안한 과제 2건이 국책과제로 선정됐다고 6일 밝혔다.\n"
                       "두 과제의 총 연구개발비는 약 989억원으로, 이 가운데 정부 지원금은 약 681억원이다.",
                       "https://www.newsis.com/view/NISX20261006_0003814993")
        etoday = alert("두산로보틱스, 989억 규모 피지컬 AI 국책과제 수주",
                       "두산로보틱스는 산업통상부와 한국산업기술기획평가원이 주관하는 ‘K-온디바이스 AI 반도체 기술개발사업’과 ‘로봇산업 기술개발사업’에서 제안한 2개 과제가 국책과제로 선정됐다고 6일 밝혔다.\n"
                       "두 과제의 총 연구개발비는 약 989억원이며 이 가운데 정부 지원금은 약 681억원이다.",
                       "https://www.etoday.co.kr/news/view/2632636")
        for item in (newsis, etoday):
            item['published'] = '2026-10-06T10:05+09:00'
        identity = materiality.source_event_identity(newsis)
        self.assertEqual(identity, materiality.source_event_identity(etoday))
        self.assertTrue(identity.startswith('source_event:v2:research_award:'))
        core = radar.verified_alert_core(etoday, etoday['source_title'])
        for value in ('K온디바이스', '로봇산업 기술개발사업', '2건에 선정됐다고', '전체 과제', '989억원', '681억원'):
            self.assertIn(value, core)
        self.assertNotIn('두산로보틱스 매출', core)
        self.assertFalse(radar.source_core_fact_errors({**etoday, 'telegram_core_fact': core}))
        for old, new in (('989억원', '1089억원'), ('681억원', '700억원'), ('로봇산업 기술개발사업', '드론산업 기술개발사업'),
                         ('6일 밝혔다', '7일 밝혔다')):
            changed = {**etoday, 'source_body': etoday['source_body'].replace(old, new)}
            self.assertNotEqual(identity, materiality.source_event_identity(changed))

    def test_v100_nasdaq_close_same_session_but_intraday_and_new_session_survive(self):
        hankyung = alert("고금리 공포에도…나스닥·엔비디아 '사상 최고가'",
                         "엔비디아와 나스닥이 5일(현지시간) 사상 최고가를 기록했다.\n"
                         "이날 나스닥은 전 거래일 대비 286.45포인트(1.05%) 오른 2만7477.31에 거래를 마쳤다.")
        etoday = alert("뉴욕증시, 국채금리 상승에도 강세⋯나스닥, 사상 최고치",
                       "5일(현지시간) 뉴욕증권거래소에서 다우지수는 상승했다. S&P500지수는 51.23포인트(0.66%) 상승한 7773.95에, 기술주 중심의 나스닥지수는 286.45포인트(1.05%) 오른 2만7477.31에 마감했다.")
        for item in (hankyung, etoday):
            item['published'] = '2026-10-06T15:57+09:00'
        identity = materiality.source_event_identity(hankyung)
        self.assertEqual(identity, materiality.source_event_identity(etoday))
        self.assertEqual(identity, 'source_event:v1:us:equity_close:2026-10-05:nasdaq=27477.31')
        self.assertEqual(identity, materiality.source_event_identity({**etoday, 'source_body': etoday['source_body'].replace('1.05%', '1.06%')}))
        self.assertNotEqual(identity, materiality.source_event_identity({**etoday, 'source_body': etoday['source_body'].replace('5일(현지시간)', '6일(현지시간)')}))
        self.assertNotEqual(identity, materiality.source_event_identity({**etoday, 'source_body': etoday['source_body'].replace('2만7477.31', '2만7500.00')}))
        intraday = alert('유가·美 국채 내리자…S&P500·나스닥 사상 최고치 돌파',
                         '미 동부 시간으로 6일 오전 10시에 S&P500은 0.75% 오른 7832.17을 기록했다. 나스닥은 이 날도 0.73% 올랐다.')
        self.assertFalse(materiality.us_equity_close_identity(intraday))
        self.assertNotEqual(materiality.assess(intraday['source_title'], intraday['source_body'])['reason'],
                            'us_equity_close_session_unverified')

    def test_v100_undated_close_and_conflicting_metric_wait_for_source_check(self):
        roundup = ('[뉴스프레소] 나스닥 사상 최고가…고금리도 못막은 AI 랠리',
                   '미국 10년물 금리가 5.31%로 마감했음에도 나스닥과 S&P500은 상승 마감했습니다. 나스닥은 1%, S&P500은 0.66% 상승했습니다.')
        german = ('8월 독일 산업생산 10.6% 급감…"대형수주 기저효과"',
                  '독일 연방통계청은 6일 8월 산업생산 지수가 10.6% 급락했다고 발표했다. 산업생산은 예상보다 낮았다. '
                  '8월 산업수주 급감은 대형수주 기저효과다. 산업수주 통계가 축소됐다. 산업수주 증가율은 둔화했다. '
                  '산업수주가 감소했다. 산업수주가 변동성을 보였다. 산업수주 관련 제조업 매출은 보합이다.')
        self.assertEqual(materiality.assess(*roundup)['reason'], 'us_equity_close_session_unverified')
        self.assertEqual(materiality.assess(*german)['reason'], 'source_primary_metric_conflict_production_vs_orders')
        self.assertNotEqual(materiality.assess('독일 산업생산 10.6% 급감',
                            '독일 연방통계청은 6일 8월 산업생산이 전월 대비 10.6% 감소했다고 발표했다.')['reason'],
                            'source_primary_metric_conflict_production_vs_orders')

    def test_v100_aliases_upgrade_only_existing_acknowledged_articles(self):
        payload = json.loads((ROOT / 'data/gamejoa_verified_event_aliases.json').read_text(encoding='utf-8'))
        proofs = [entry for entry in payload['entries'] if entry.get('run_id') in {37472158800, 37480540629}
                  and entry.get('link') in {
                      'https://www.newsis.com/view/NISX20261006_0003814993',
                      'https://www.hankyung.com/article/202610065899i',
                      'https://www.etoday.co.kr/news/view/2632636',
                      'https://www.etoday.co.kr/news/view/2632544'}]
        self.assertEqual(len(proofs), 4)
        absent = {'seen': {}}
        telegram.migrate_seen_verified_event_aliases(absent)
        self.assertFalse(absent['seen'])
        original = [proof for proof in proofs if proof['run_id'] == 37472158800]
        state = {'seen': {str(index): {
            'title': proof['source_title'], 'link': proof['link'],
            'first_seen_kst': '2026-10-06T22:51:44+09:00', 'source_event_identity': '',
        } for index, proof in enumerate(original)}}
        telegram.migrate_seen_verified_event_aliases(state)
        for proof in original:
            key = 'event:' + telegram.digest_seen(proof['source_event_identity'])
            self.assertEqual(state['seen'][key]['event_alias_evidence_message_id'], 2339)
        self.assertEqual(sum(key.startswith('event:') for key in state['seen']), 2)

    def test_v100_attributed_oil_report_core_uses_shipment_not_unrelated_dispute(self):
        title = "우크라, '한국의 러 석유공급' 기사 인용해 韓 비판(종합)"
        body = ("블라디슬라우 블라시우크 우크라이나 대통령실 제재 담당 보좌관은 6일(현지시간) "
                "한국이 러시아에 경유 등을 공급했다는 기사 내용을 인용하며 한국의 대러시아 제재 정책과 극명하게 대비된다고 밝혔다.\n"
                "영국 일간 가디언은 이날 항만 기록과 선박 추적 데이터 분석을 토대로 지난 7∼8월 유조선 7척이 "
                "14차례에 나눠 한국 항구에서 실은 총 17만6천t 이상의 석유제품을 러시아 극동 지역에 실어 날랐다고 보도했다.")
        core = radar.source_headline_event_fact(title, body)
        for value in ('가디언', '7∼8월', '17만6천t', '우크라이나 대통령실', '보도했다'):
            self.assertIn(value, core)
        self.assertNotIn('포로', core)
        self.assertIn('article_without_headline_market_change_evidence',
                      radar.source_core_fact_errors({**alert(title, body), 'telegram_core_fact': core}))

    def test_quoted_diplomatic_criticism_needs_a_new_trade_action(self):
        title = "우크라, '한국의 러 석유공급' 기사 인용해 韓 비판"
        body = ("우크라이나 대통령실 보좌관은 한국의 대러 제재 정책을 비판했다. "
                "가디언은 항만 자료를 토대로 지난 7∼8월 한국에서 러시아로 석유제품 17만6천t이 운송됐다고 보도했다.")
        result = materiality.assess(title, body)
        self.assertEqual(result['disposition'], 'exclude')
        self.assertEqual(result['reason'], 'quoted_diplomatic_criticism_without_new_trade_action')
        new_action = ("우크라이나 정부는 한국 정유사에 신규 제재를 부과했다고 발표했다. " + body)
        self.assertNotEqual(materiality.assess(title, new_action)['reason'],
                            'quoted_diplomatic_criticism_without_new_trade_action')

    def test_v100_new_york_close_renderer_accepts_source_date_before_exchange(self):
        title = '뉴욕증시, 국채금리 상승에도 강세⋯나스닥, 사상 최고치 [글로벌마켓 모닝 브리핑]'
        body = ('5일(현지시간) 뉴욕증권거래소에서 다우지수는 전 거래일 대비 90.94포인트(0.18%) 오른 5만1267.90에 거래를 마쳤다. '
                'S&P500지수는 51.23포인트(0.66%) 상승한 7773.95에, 기술주 중심의 나스닥지수는 286.45포인트(1.05%) 오른 2만7477.31에 마감했다. '
                '나스닥지수는 사상 최고치를 경신했다.')
        observation = materiality.new_york_index_close_observation(title, body)
        self.assertEqual((observation['day'], observation['level'], observation['percent']), ('5', '2만7477.31', '1.05'))
        core = radar.source_headline_event_fact(title, body)
        for value in ('5일(현지시간)', '나스닥종합지수', '1.05%', '2만7477.31', '사상 최고치'):
            self.assertIn(value, core)
        self.assertFalse(radar.source_core_fact_errors({**alert(title, body), 'telegram_core_fact': core}))

    def test_v100_personal_ai_product_spec_alone_is_not_market_scale(self):
        title = '엔비디아, DGX 스파크 64GB 공개…로컬 AI 확장 지원'
        body = ('엔비디아가 개인용 AI 슈퍼컴퓨터 DGX 스파크의 64GB 구성을 공개했다. '
                '두 대를 연결하면 통합 메모리 128GB로 최대 2000억 파라미터 모델을 로컬에서 실행할 수 있다. '
                '오는 23일 출시하며 가격은 4999달러부터다.')
        result = materiality.equity_publication_assessment(title, [{
            'kind': 'model_operating_specification', 'source_excerpt': body,
        }], body=body)
        self.assertFalse(result['eligible'])
        self.assertEqual(result['reason'], 'personal_ai_product_spec_without_verified_market_scale')
        scaled = materiality.equity_publication_assessment(title, [{
            'kind': 'model_operating_specification', 'source_excerpt': body,
        }, {'kind': 'commercial_order', 'source_excerpt': '엔비디아는 고객사와 공급 계약을 체결했다.'}],
            body=body + ' 엔비디아는 고객사와 공급 계약을 체결했다.')
        self.assertTrue(scaled['eligible'])

    def test_construction_core_separates_project_total_issuer_share_and_duration(self):
        item = self.program_scope_alert('construction_total_not_company_share')
        core = radar.verified_alert_core(item, item['source_title'])
        for value in ('국가철도공단', '제9공구', '총 공사비', '8065억원', '회사 지분', '45%', '60개월'):
            self.assertIn(value, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('45%', '100%')}))

    def test_national_program_core_preserves_parent_grant_and_subproject_boundaries(self):
        item = self.program_scope_alert('national_program_and_subproject_budgets')
        core = radar.verified_alert_core(item, item['source_title'])
        for value in ('원프레딕트', '공동연구기관', '6종 개발', '2030년', '전체 예산', '7368억원', '국비 5150억원', '세부과제 예산', '720억원'):
            self.assertIn(value, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('국비 5150억원', '회사 수주 5150억원')}))

    def test_prior_clinical_conference_interview_does_not_block_new_results(self):
        case = PROGRAM_SCOPE_CASES['old_clinical_results_interview']
        self.assertFalse(eligible(case['title'], case['body']))
        self.assertTrue(eligible('바이오기업, APB-R3 임상 2상 결과 발표',
                                 '바이오기업은 6일 환자 70명이 참여한 APB-R3 임상 2상 결과를 발표했다. 12주차 증상 점수는 55% 감소해 위약군 22%를 웃돌았다.'))

    def final_scope_alert(self, key):
        case = FINAL_SCOPE_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_last_prefixed_version83_receipt_replays_all_seven_sources(self):
        now = NOW.replace(day=6, hour=12)
        selected_all = []
        for case in FINAL_SCOPE_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                item = classify(case, now)
                selected = radar.quality_display_alerts([item], 30) if item else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]['telegram_core_fact']))
                selected_all.extend(selected)
        with patch.object(radar.base, 'kst_now', return_value=now):
            self.assertEqual(len(radar.quality_display_alerts(selected_all, 30)), 2)

    def test_deliberative_opinion_survey_is_not_current_employment_statistics(self):
        case = FINAL_SCOPE_CASES['public_deliberation_not_employment_data']
        self.assertFalse(eligible(case['title'], case['body']))
        self.assertTrue(eligible('美 비농업 고용 증가 10만명…예상치 하회',
                                 '미 노동부는 9월 비농업 일자리가 10만명 증가해 예상치 15만명을 하회했다고 6일 발표했다.'))

    def test_historical_grid_survey_does_not_block_current_power_outage(self):
        case = FINAL_SCOPE_CASES['historical_grid_audit_not_current_outage']
        self.assertFalse(eligible(case['title'], case['body']))
        self.assertTrue(eligible('서울 폭염에 대규모 정전…3만가구 피해',
                                 '서울시는 6일 폭염으로 변압기 과부하 정전이 발생해 3만가구가 피해를 봤다고 밝혔다.'))

    def test_model_qualifiers_preserve_named_delivery_identity_and_receipt(self):
        original = self.delivery_scope_alert('cockpit_delivery_newsis')
        identity = materiality.source_event_identity(original)
        for key in ('named_model_delivery_zdnet', 'named_model_delivery_fnnews'):
            item = self.final_scope_alert(key)
            self.assertEqual(materiality.source_event_identity(item), identity)
            changed = {**item, 'source_body': item['source_body'].replace('뉴 트래픽 이테크 일렉트릭', '다른 차종')}
            self.assertNotEqual(materiality.source_event_identity(changed), identity)

    def test_broker_backlog_core_uses_issuer_period_amount_and_region_not_peer_margin(self):
        item = self.final_scope_alert('broker_backlog_not_peer_margin')
        core = radar.verified_alert_core(item, item['source_title'])
        for value in ('NH투자증권', '6일', '일진전기', '올해 상반기', '중전기 부문', '13억달러', '북미 비중', '80%에 육박', '분석했다'):
            self.assertIn(value, core)
        self.assertNotIn('30%', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('상반기', '하반기')}))
        changed = {**item, 'source_title': item['source_title'].replace('일진전기', 'OTHER전기'),
                   'source_body': item['source_body'].replace('일진전기', 'OTHER전기').replace('13억달러', '17억달러').replace('80%', '60%')}
        changed_core = radar.verified_alert_core(changed, changed['source_title'])
        for value in ('OTHER전기', '17억달러', '60%'):
            self.assertIn(value, changed_core)

    def postdeploy_scope_alert(self, key):
        case = POSTDEPLOY_SCOPE_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_version83_delivery_all_seven_full_bodies_and_three_unique_events(self):
        self.assertEqual(len(POSTDEPLOY_SCOPE_CASES), 7)
        now = NOW.replace(day=6, hour=12)
        selected_all = []
        for case in POSTDEPLOY_SCOPE_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]['telegram_core_fact']))
                selected_all.extend(selected)
        with patch.object(radar.base, 'kst_now', return_value=now):
            self.assertEqual(len(radar.quality_display_alerts(selected_all, 30)), 3)

    def test_research_award_keeps_whole_project_budget_not_company_sales(self):
        item = self.postdeploy_scope_alert('national_research_award_two_budgets')
        core = radar.verified_alert_core(item, item['source_title'])
        for value in ('차세대 협동로봇', '지능형 용접', '2건', '6일', '전체 과제', '연구개발비는 약 989억원', '정부 지원금은 약 681억원'):
            self.assertIn(value, core)
        self.assertNotIn('매출', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        for old, new in (('989억원', '1660억원'), ('정부 지원금', '두산로보틱스 매출'), ('수주했다고', '상용화를 완료했다고')):
            self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace(old, new)}))

    def test_research_award_core_uses_mutated_source_actor_tasks_and_budgets(self):
        item = self.postdeploy_scope_alert('national_research_award_two_budgets')
        title, body = item['source_title'], item['source_body']
        for old, new in (('두산로보틱스', 'OTHER로봇'), ('차세대 협동로봇', '차세대 물류로봇'),
                         ('989억원', '1200억원'), ('681억원', '800억원'), ('6일 밝혔다', '7일 밝혔다')):
            title, body = title.replace(old, new), body.replace(old, new)
        core = radar.source_headline_event_fact(title, body)
        for value in ('OTHER로봇', '차세대 물류로봇', '1200억원', '800억원', '7일'):
            self.assertIn(value, core)
        self.assertNotIn('989억원', core)

    def test_signed_battery_order_amount_is_separate_from_expansion_target(self):
        item = self.postdeploy_scope_alert('battery_order_with_expansion_target')
        core = radar.verified_alert_core(item, item['source_title'])
        for value in ('엠플러스', '유럽 글로벌 배터리 기업 A사', '노칭 장비와 스태킹 장비', '수주했다고 6일', '250억원', '목표다'):
            self.assertIn(value, core)
        self.assertNotIn('154억원', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        for old, new in (('목표다', '확정됐다'), ('250억원', '400억원'), ('A사', '실명고객사')):
            self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace(old, new)}))

    def test_order_expansion_target_is_derived_not_hardcoded(self):
        item = self.postdeploy_scope_alert('battery_order_with_expansion_target')
        body = item['source_body'].replace('엠플러스', 'OTHER장비').replace('250억원', '310억원').replace('A사', 'B사')
        title = item['source_title'].replace('엠플러스', 'OTHER장비')
        core = radar.source_headline_event_fact(title, body)
        for value in ('OTHER장비', 'B사', '310억원', '목표다'):
            self.assertIn(value, core)

    def test_equipment_adoption_keeps_each_sources_stage_and_current_site(self):
        for key in ('mlcc_adoption_etoday', 'mlcc_adoption_newsis'):
            item = self.postdeploy_scope_alert(key)
            core = radar.verified_alert_core(item, item['source_title'])
            with self.subTest(case=key):
                for value in ('씨피시스템', 'MLCC', '자동광학검사(AOI)', '로보킷', '6일', '베트남 생산거점'):
                    self.assertIn(value, core)
                self.assertEqual('초도 물량 납품을 완료' in core, key == 'mlcc_adoption_etoday')
                self.assertNotIn('3배', core)
                self.assertNotIn('중국·대만', core)
                self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
                self.assertTrue(radar.source_core_fact_errors(item))
                self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('베트남', '인도')}))

    def test_equipment_adoption_observation_uses_changed_product_actor_and_site(self):
        item = self.postdeploy_scope_alert('mlcc_adoption_newsis')
        title, body = item['source_title'], item['source_body']
        for old, new in (('씨피시스템', 'OTHER시스템'), ('로보킷', '뉴로보킷'), ('베트남', '인도')):
            title, body = title.replace(old, new), body.replace(old, new)
        core = radar.source_headline_event_fact(title, body)
        for value in ('OTHER시스템', '뉴로보킷', '인도 생산거점'):
            self.assertIn(value, core)

    def test_audited_anonymous_customer_adoption_is_one_event_not_a_sector_block(self):
        first = self.postdeploy_scope_alert('mlcc_adoption_etoday')
        second = self.postdeploy_scope_alert('mlcc_adoption_newsis')
        identity = materiality.source_event_identity(first)
        self.assertTrue(identity.startswith('source_event:v2:industrial_adoption:'))
        self.assertEqual(identity, materiality.source_event_identity(second))
        for old, new in (('베트남', '인도'), ('로보킷', '다른제품'), ('6일 밝혔다', '7일 밝혔다'), ('제조사', '다른고객사')):
            changed = {**first, 'source_body': first['source_body'].replace(old, new)}
            self.assertFalse(materiality.audited_source_event_identity(changed))
            self.assertNotEqual(identity, materiality.source_event_identity(changed))
        self.assertFalse(materiality.audited_source_event_identity({**first, 'body_verified': False}))

    def test_anonymous_adoption_alias_only_upgrades_existing_sent_receipt(self):
        case = POSTDEPLOY_SCOPE_CASES['mlcc_adoption_newsis']
        identity = materiality.source_event_identity(self.postdeploy_scope_alert(case['id']))
        absent = {'seen': {}}
        telegram.migrate_seen_verified_event_aliases(absent)
        self.assertFalse(absent['seen'])
        state = {'seen': {'old': {'title': case['title'], 'link': case['url'], 'first_seen_kst': '2026-10-06T11:24:00+09:00'}}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertEqual(state['seen']['event:' + telegram.digest_seen(identity)]['event_alias_evidence_message_id'], 2292)

    def test_nonincremental_scope_gates_preserve_crypto_etf_and_actual_policy_changes(self):
        self.assertTrue(eligible('비트코인 ETF에 기관자금 3000억원 순유입',
                                 '비트코인 ETF 기관자금 순유입은 3000억원으로 전주 대비 40% 증가했다고 발표했다.'))
        self.assertTrue(eligible('금융당국, 가상자산 규제 시행',
                                 '금융당국은 가상자산 발행사 규제를 강화해 준비자산 규정을 11월부터 시행한다고 발표했다.'))
        case = POSTDEPLOY_SCOPE_CASES['policy_reiteration_national_hearing']
        body = case['body'] + '\n정부는 수출기업 지원금 3000억원을 신규 배정하기로 결정했다.'
        self.assertTrue(materiality.equity_publication_assessment(case['title'], [
            {'kind': 'policy_scope_or_stage', 'source_excerpt': '정부는 지원금을 신규 배정하기로 결정했다.'}], body=body)['eligible'])

    def test_local_farming_gate_preserves_equipment_contract_and_climate_damage(self):
        self.assertTrue(eligible('충주시 영농사업, 장비기업과 100억원 공급 계약 체결',
                                 '충주시는 장비기업과 농업 장비 100억원 규모의 공급 계약을 체결했다고 밝혔다.'))
        self.assertTrue(eligible('충주시 폭염에 쌀 생산 차질…농작물 피해',
                                 '충주시는 폭염으로 농작물 피해 300억원과 쌀 생산 중단이 발생했다고 밝혔다.'))

    def intraday_scope_alert(self, key):
        case = INTRADAY_SCOPE_CASES[key]
        return {**alert(case["title"], case["body"], case["url"]), "published": case["published"]}

    def test_two_followup_receipts_all_fourteen_full_bodies_are_replayed(self):
        self.assertEqual(len(INTRADAY_SCOPE_CASES), 14)
        now = NOW.replace(day=6, hour=11)
        for case in INTRADAY_SCOPE_CASES.values():
            with self.subTest(case=case['id']), patch.object(radar.base, 'kst_now', return_value=now):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]['telegram_core_fact']))

    def test_intraday_time_before_subject_retains_quote_not_yesterdays_contract(self):
        item = self.intraday_scope_alert('intraday_lg_time_before_issuer')
        self.assertEqual(materiality.focus_kind(item['source_title']), 'intraday_equity')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('LG전자', '6일', '9시40분', '5.56%', '22만8000원', '전 거래일 대비'):
            self.assertIn(term, core)
        self.assertNotIn('공급 계약', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_intraday_omitted_subject_is_bound_to_stock_code_not_session_high(self):
        item = self.intraday_scope_alert('intraday_lg_separate_subject')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('유가증권시장', 'LG전자', '9시13분', '5.32%', '22만7천500원', '전 거래일 대비'):
            self.assertIn(term, core)
        self.assertNotIn('8.80%', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_intraday_variants_do_not_guess_issuer_basis_or_day(self):
        for key in ('intraday_lg_time_before_issuer', 'intraday_lg_separate_subject'):
            item = self.intraday_scope_alert(key)
            source = item['source_body']
            with self.subTest(case=key):
                self.assertTrue(materiality.intraday_equity_event_terms(item))
                basis = '전 거래일 대비' if key.endswith('issuer') else '전장보다'
                self.assertFalse(materiality.intraday_equity_observations(item['source_title'], source.replace(basis, '연초 대비')))
                self.assertFalse(materiality.intraday_equity_event_terms({**item, 'body_verified': False}))
                self.assertFalse(materiality.intraday_equity_event_terms({**item, 'published': '2026-10-07T10:00+09:00'}))
                self.assertFalse(materiality.intraday_equity_observations(item['source_title'], source.replace('LG전자', '다른회사')))

    def test_same_session_issuer_price_ticks_are_one_cross_publisher_event(self):
        first = self.intraday_scope_alert('intraday_lg_time_before_issuer')
        second = self.intraday_scope_alert('intraday_lg_separate_subject')
        identity = materiality.source_event_identity(first)
        self.assertTrue(identity.startswith('source_event:v2:intraday_equity:'))
        self.assertEqual(identity, materiality.source_event_identity(second))
        now = NOW.replace(day=6, hour=11)
        with patch.object(radar.base, 'kst_now', return_value=now):
            candidates = [classify(INTRADAY_SCOPE_CASES[key], now) for key in ('intraday_lg_time_before_issuer', 'intraday_lg_separate_subject')]
            self.assertEqual(len(radar.quality_display_alerts(candidates, 30)), 1)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'):
            telegram.record_seen_alerts([first], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([second], now, 'live')
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)

    def test_larger_intraday_move_reversal_or_new_session_is_not_hidden(self):
        item = self.intraday_scope_alert('intraday_lg_time_before_issuer')
        identity = materiality.source_event_identity(item)
        for changed in (
            {**item, 'source_body': item['source_body'].replace('5.56%', '10.56%')},
            {**item, 'source_body': item['source_body'].replace('5.56% 오른', '5.56% 내린')},
            {**item, 'source_body': item['source_body'].replace('6일', '7일'), 'published': '2026-10-07T09:44+09:00'},
        ):
            self.assertNotEqual(identity, materiality.source_event_identity(changed))

    def test_quote_summary_rejects_another_time_price_or_comparison(self):
        item = self.intraday_scope_alert('intraday_lg_time_before_issuer')
        core = radar.verified_alert_core(item, item['source_title'])
        for old, new in (('9시40분', '9시13분'), ('5.56%', '8.80%'), ('22만8000원', '23만5천원'), ('전 거래일 대비', '연초 대비')):
            self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace(old, new)}))

    def test_stock_price_focus_does_not_replace_primary_contract_or_analyst_revision(self):
        self.assertEqual(materiality.focus_kind('LG전자, 5GW 데이터센터 냉각 공급 계약 체결'), 'commercial_order')
        self.assertEqual(materiality.focus_kind('LG전자 목표주가 상향, 장초반 강세'), 'analyst_revision')

    def test_single_sku_sale_is_not_consolidated_earnings(self):
        item = self.intraday_scope_alert('single_food_sku_sales')
        self.assertFalse(eligible(item['source_title'], item['source_body']))
        title = '식품기업, 3분기 영업이익 30% 증가'
        body = '식품기업은 3분기 연결 영업이익이 전년 동기 대비 30% 증가한 300억원을 기록했다고 6일 공시했다.'
        self.assertTrue(eligible(title, body))

    def test_historical_inventory_is_not_new_project_cancellation(self):
        for key in ('historical_franchise_survey', 'prior_year_lh_inventory'):
            item = self.intraday_scope_alert(key)
            self.assertFalse(eligible(item['source_title'], item['source_body']))
        self.assertTrue(eligible('건설기업, 공공주택 건설 계약 해지 공시',
                                 '건설기업은 오늘 1000억원 규모의 공공주택 건설 계약을 해지했다고 공시했다.'))

    def test_current_national_housing_demand_retains_provider_window_and_population(self):
        item = self.intraday_scope_alert('national_housing_demand')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('직방', '6일', '1월 1일~9월 18일', '입주자모집공고', '전국 1순위', '5.6대 1', '지난해 같은 기간', '10.2대 1'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        for old, new in (('전국', '서울'), ('9월 18일', '12월 31일'), ('5.6대 1', '100대 1')):
            self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace(old, new)}))

    def test_military_core_reports_support_plan_not_interpretation_or_completed_deployment(self):
        item = self.intraday_scope_alert('military_deployment_agreement')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('튀르키예·파키스탄', '군사력 지원 계획', '발표했다', '설명하지 않았다'):
            self.assertIn(term, core)
        self.assertNotIn('배치를 완료했다', core)
        self.assertNotIn('입장으로 보인다', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_contract_power_is_not_operating_power_or_unconditional_2029_supply(self):
        item = self.intraday_scope_alert('contract_power_expansion_conditional')
        core = radar.verified_alert_core(item, item['source_title'])
        for term in ('계약 전력 용량', '500MW', '1GW', '승인', '전제다', '2029년'):
            self.assertIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('계약 전력 용량', '가동 전력 용량')}))

    def test_historical_rankings_product_launch_and_auto_streak_are_not_capital_actions(self):
        for key in ('retrospective_deal_ranking', 'retail_fund_launch', 'automated_stock_streak'):
            item = self.intraday_scope_alert(key)
            self.assertFalse(eligible(item['source_title'], item['source_body']))
        self.assertTrue(eligible('기관, 펀드에 1조원 신규 출자 확정', '기관은 6일 펀드에 1조원 신규 출자를 확정했다고 발표했다.'))

    def test_intraday_aliases_upgrade_only_actual_existing_receipts(self):
        item = self.intraday_scope_alert('intraday_lg_time_before_issuer')
        identity = materiality.source_event_identity(item)
        empty = {'seen': {}}
        telegram.migrate_seen_verified_event_aliases(empty)
        self.assertFalse(empty['seen'])
        state = {'seen': {'historical': {'title': item['source_title'], 'link': item['link'],
                                          'first_seen_kst': '2026-10-06T10:18:00+09:00'}}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertEqual(state['seen']['historical']['source_event_identity'], identity)
        event = state['seen']['event:' + telegram.digest_seen(identity)]
        self.assertEqual(event['event_alias_evidence_run_id'], 37396976374)
        self.assertEqual(event['event_alias_evidence_message_id'], 2289)
        wrong = {'seen': {'historical': {'title': item['source_title'], 'link': item['link'],
                                          'first_seen_kst': '2026-10-05T10:18:00+09:00'}}}
        telegram.migrate_seen_verified_event_aliases(wrong)
        self.assertNotIn('source_event_identity', wrong['seen']['historical'])

    def test_amount_in_separate_sentence_does_not_repeat_audited_same_order(self):
        item = self.intraday_scope_alert('equipment_order_amount_separate_sentence')
        old = self.runtime_alert('equipment_order_precise_reprint')
        self.assertEqual(materiality.source_event_identity(item), materiality.source_event_identity(old))
        changed = {**item, 'source_body': item['source_body'].replace('244억8000만원', '300억원')}
        self.assertNotEqual(materiality.source_event_identity(changed), materiality.source_event_identity(old))
        self.assertFalse(materiality.audited_source_event_identity({**item, 'body_verified': False}))

    def test_military_summary_does_not_borrow_economic_scope_from_another_article(self):
        item = self.intraday_scope_alert('military_deployment_agreement')
        core = radar.verified_alert_core(item, item['source_title'])
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('지원 계획을 발표했다', '배치를 완료했다')}))
        self.assertFalse(eligible('두 나라, 군사력 배치 훈련 실시', '두 나라는 군사력 배치 계획을 발표했다. 정례적인 교육 훈련이다.'))

    def test_contract_power_summary_is_built_from_sourced_names_and_units(self):
        item = self.intraday_scope_alert('contract_power_expansion_conditional')
        changed = {**item, 'source_title': item['source_title'].replace('테라울프', '새기업'),
                   'source_body': item['source_body'].replace('테라울프', '새기업').replace('500메가와트', '300메가와트')
                                                    .replace('1기가와트', '2기가와트').replace('2029년', '2030년')}
        core = radar.verified_alert_core(changed, changed['source_title'])
        for term in ('새기업', '300MW에서 2GW', '2030년', '승인'):
            self.assertIn(term, core)
        self.assertNotIn('테라울프', core)
        self.assertFalse(radar.source_core_fact_errors({**changed, 'telegram_core_fact': core}))

    def source_precision_alert(self, key):
        case = SOURCE_PRECISION_CASES[key]
        return {**alert(case["title"], case["body"], case["url"]), "published": case["published"]}

    def test_next_receipt_all_seven_sources_are_replayed_not_just_order_example(self):
        self.assertEqual(len(SOURCE_PRECISION_CASES), 7)
        now = NOW.replace(day=6, hour=10)
        for case in SOURCE_PRECISION_CASES.values():
            with self.subTest(case=case["id"]), patch.object(radar.base, "kst_now", return_value=now):
                self.assertEqual(hashlib.sha256(case["body"].encode()).hexdigest(), case["full_body_sha256"])
                item = classify(case, now)
                selected = radar.quality_display_alerts([item], 30) if item else []
                self.assertEqual(bool(selected), case["expected_keep"])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]["telegram_core_fact"]))

    def test_stock_code_does_not_make_exact_same_equipment_contract_new(self):
        coded = self.source_precision_alert("exact_order_with_stock_code")
        prior = self.runtime_alert("equipment_order_precise_reprint")
        self.assertEqual(materiality.source_event_identity(coded), materiality.source_event_identity(prior))
        changed = {**coded, "source_body": coded["source_body"].replace("244억8000만원", "300억원")}
        self.assertNotEqual(materiality.source_event_identity(changed), materiality.source_event_identity(prior))
        now = NOW.replace(day=6, hour=10)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([prior], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([coded], now, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)

    def test_menu_pr_with_old_item_sales_is_not_company_earnings(self):
        case = SOURCE_PRECISION_CASES["coffee_menu_publicity"]
        self.assertFalse(eligible(case["title"], case["body"]))
        self.assertTrue(eligible("외식기업, 신메뉴 확대와 분기 영업이익 40% 증가 발표",
                                 "외식기업은 분기 영업이익이 40% 증가한 300억원이라고 공시했다. 회사는 신메뉴 확대를 발표했다."))

    def test_existing_trade_rule_analysis_does_not_hide_a_new_signed_agreement(self):
        case = SOURCE_PRECISION_CASES["existing_trade_rules_and_old_estimate"]
        self.assertFalse(eligible(case["title"], case["body"]))
        new = case["body"] + "\n정부는 6일 CPTPP 가입 협정에 서명했다. 정부는 농산물 관세율을 10%에서 5%로 인하했다고 발표했다."
        self.assertTrue(eligible(case["title"], new))

    def test_freight_cost_retains_maximum_voyage_and_daily_charter_bases(self):
        item = self.source_precision_alert("freight_cost_not_crew_bonus")
        core = radar.verified_alert_core(item, item["source_title"])
        for term in ("WSJ", "5일 현지", "호르무즈", "VLCC", "왕복 1회", "최대 4000만달러", "지난달 말", "페르시아만에서 중국", "하루 약 23만달러", "하루 120만달러"):
            self.assertIn(term, core)
        self.assertNotIn("보상금", core)
        self.assertFalse(radar.source_core_fact_errors({**item, "telegram_core_fact": core}))
        for old, new in (("왕복 1회", "하루"), ("최대 4000만달러", "4000만달러"), ("지난달 말", "오늘")):
            self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": core.replace(old, new)}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_freight_cost_foreign_conversions_remain_inline_not_per_share(self):
        item = self.source_precision_alert("freight_cost_not_crew_bonus")
        core = radar.verified_alert_core(item, item["source_title"])
        converted = core.replace("4000만달러", "4000만달러(약 536억원)").replace("23만달러", "23만달러(약 3억원)").replace("120만달러", "120만달러(약 16억원)")
        self.assertFalse(radar.source_core_fact_errors({**item, "telegram_core_fact": converted}))
        self.assertTrue(radar.core_sentence_is_complete(converted))

    def test_gpu_core_keeps_original_application_period_and_denominator(self):
        item = self.source_precision_alert("public_gpu_allocation_not_new_capex")
        core = radar.verified_alert_core(item, item["source_title"])
        for term in ("NIPA", "2025년 12월부터 올해 1월", "공모", "1만3712장", "4224장", "30.8%", "배정"):
            self.assertIn(term, core)
        for term in ("과감하게", "추가 예산 확정", "3096장", "72.1%"):
            self.assertNotIn(term, core)
        self.assertFalse(radar.source_core_fact_errors({**item, "telegram_core_fact": core}))
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": core.replace("2025년 12월부터 올해 1월", "오늘")}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_public_compute_metrics_need_named_provider_round_and_allocation(self):
        case = SOURCE_PRECISION_CASES["public_gpu_allocation_not_new_capex"]
        self.assertFalse(materiality.public_compute_allocation(case["title"], case["body"].replace("정보통신산업진흥원(NIPA)", "일부 관계자")))
        self.assertFalse(materiality.public_compute_allocation(case["title"], case["body"].replace("2025년 12월부터 올해 1월", "예전에")))

    def test_index_outlook_keeps_broker_conditions_and_target_not_profit_scenarios(self):
        item = self.source_precision_alert("conditional_index_forecast")
        core = radar.verified_alert_core(item, item["source_title"])
        for term in ("대신증권", "6일 보고서", "유가·금리의 추가 급등이 없고", "코스피", "7100선", "돌파·안착", "7500~7700선", "전망했다"):
            self.assertIn(term, core)
        self.assertNotIn("영업이익", core)
        self.assertFalse(radar.source_core_fact_errors({**item, "telegram_core_fact": core}))
        self.assertTrue(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": core.replace("전망했다", "확정했다")}))

    def test_conditional_index_target_is_one_report_but_changed_threshold_is_new(self):
        item = self.source_precision_alert("conditional_index_forecast")
        identity = materiality.source_event_identity(item)
        self.assertTrue(identity.startswith("source_event:v2:conditional_index_outlook:"))
        self.assertEqual(identity, materiality.source_event_identity({**item, "link": "https://www.newsis.com/view/other", "source_title": "코스피 7500~7700 전망, 대신증권 조건부 분석"}))
        self.assertNotEqual(identity, materiality.source_event_identity({**item, "source_body": item["source_body"].replace("7100", "7200")}))

    def test_index_outlook_alias_requires_actual_existing_sent_receipt(self):
        item = self.source_precision_alert("conditional_index_forecast")
        identity = materiality.source_event_identity(item)
        proof = next(p for p in materiality.verified_event_aliases() if p['source_event_identity'] == identity)
        self.assertEqual((proof['run_id'], proof['message_id']), (37395127123, 2287))
        self.assertEqual(proof['source_body_sha256'], hashlib.sha256(item['source_body'].encode()).hexdigest())
        empty = {'seen': {}}
        telegram.migrate_seen_verified_event_aliases(empty)
        self.assertFalse(empty['seen'])
        state = {'seen': {'actual_article': {'title': item['source_title'], 'link': item['link'],
                                           'first_seen_kst': '2026-10-06T09:58:38+09:00', 'lanes': ['live']}}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertEqual(state['seen']['actual_article']['source_event_identity'], identity)

    def test_named_customer_api_delivery_is_preserved_without_inventing_revenue(self):
        item = self.source_precision_alert("named_customer_api_supply")
        core = radar.verified_alert_core(item, item["source_title"])
        for term in ("쿠콘", "현대해상", "API", "공급했다"):
            self.assertIn(term, core)
        self.assertNotIn("억원", core)
        self.assertFalse(radar.source_core_fact_errors({**item, "telegram_core_fact": core}))

    def equity_foreground_alert(self, key):
        case = EQUITY_FOREGROUND_CASES[key]
        return {**alert(case["title"], case["body"], case["url"]), "published": case["published"]}

    def test_equity_foreground_all_seven_full_bodies_not_only_one_example(self):
        self.assertEqual(len(EQUITY_FOREGROUND_CASES), 7)
        now = NOW.replace(day=6, hour=10)
        for case in EQUITY_FOREGROUND_CASES.values():
            with self.subTest(case=case["id"]), patch.object(radar.base, "kst_now", return_value=now):
                self.assertEqual(hashlib.sha256(case["body"].encode()).hexdigest(), case["full_body_sha256"])
                item = classify(case, now)
                selected = radar.quality_display_alerts([item], 30) if item else []
                self.assertEqual(bool(selected), case["expected_keep"])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]["telegram_core_fact"]))

    def test_intraday_core_retains_both_issuers_prices_time_and_comparison(self):
        item = self.equity_foreground_alert("sector_intraday_price_observation")
        core = radar.verified_alert_core(item, item["source_title"])
        for term in ("한국거래소", "6일", "오전 9시4분", "센서뷰", "15.08%", "2175원", "스피어", "10.98%", "2만7300원", "전 거래일 대비"):
            self.assertIn(term, core)
        self.assertNotIn("신규 계약", core)
        self.assertNotIn("궤도", core)
        self.assertFalse(radar.source_core_fact_errors({**item, "telegram_core_fact": core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_intraday_observation_does_not_accept_minor_move_or_another_basis(self):
        case = EQUITY_FOREGROUND_CASES["sector_intraday_price_observation"]
        self.assertTrue(materiality.intraday_equity_observations(case["title"], case["body"]))
        self.assertFalse(materiality.intraday_equity_observations(case["title"], case["body"].replace("15.08%", "0.08%")))
        self.assertFalse(materiality.intraday_equity_observations(case["title"], case["body"].replace("전 거래일 대비", "연초 대비")))

    def test_equity_index_in_crypto_column_keeps_actual_index_and_intraday_yield(self):
        item = self.equity_foreground_alert("equity_index_record_in_crypto_column")
        self.assertEqual(materiality.focus_kind(item["source_title"]), "equity_index")
        core = radar.verified_alert_core(item, item["source_title"])
        for term in ("나스닥지수", "1.05%", "사상 최고치", "10년물", "장중 5.347%"):
            self.assertIn(term, core)
        self.assertNotIn("ETF", core)
        self.assertNotIn("훈풍", core)
        self.assertFalse(radar.source_core_fact_errors({**item, "telegram_core_fact": core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_index_record_forecast_is_not_an_observed_return(self):
        self.assertFalse(materiality.focus_matches("나스닥 사상 최고", "나스닥이 1.05% 올라 사상 최고치를 경신할 것으로 전망했다."))

    def test_equipment_investment_core_retains_population_period_and_observed_growth(self):
        item = self.equity_foreground_alert("computer_equipment_investment_observation")
        self.assertEqual(materiality.focus_kind(item["source_title"]), "capital_spending")
        core = radar.verified_alert_core(item, item["source_title"])
        for term in ("미국 기업", "컴퓨터 및 관련 장비", "올해 2분기", "1000억달러", "넘었고", "전년 동기 대비 60%"):
            self.assertIn(term, core)
        self.assertNotIn("10조달러", core)
        self.assertNotIn("5.5%", core)
        self.assertFalse(radar.source_core_fact_errors({**item, "telegram_core_fact": core}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_equipment_investment_conversion_remains_inline_and_source_aligned(self):
        item = self.equity_foreground_alert("computer_equipment_investment_observation")
        core = radar.verified_alert_core(item, item["source_title"])
        converted = core.replace("1000억달러", "1000억달러(약 134조원)")
        self.assertTrue(materiality.core_focus_aligned(item["source_title"], converted))
        self.assertFalse(radar.source_core_fact_errors({**item, "telegram_core_fact": converted}))
        wrong = converted.replace("컴퓨터 및 관련 장비", "전체 AI 인프라")
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": wrong}))

    def test_hypothetical_rate_quote_is_not_a_released_investment_or_rate_change(self):
        case = EQUITY_FOREGROUND_CASES["computer_equipment_investment_observation"]
        hypothetical = next(s for s in materiality.source_sentences(case["body"]) if "5.5%" in s)
        self.assertFalse(materiality.business_investment_observation(hypothetical))
        self.assertFalse(materiality.evidence_is_new_event("rates_fx_or_macro", hypothetical))
        self.assertFalse(materiality.business_investment_observation("연구팀은 2032년까지 전체 AI 인프라 투자가 10조달러를 넘을 것으로 추산했다."))

    def test_crypto_price_recap_does_not_promote_old_jobs_or_background_policy(self):
        case = EQUITY_FOREGROUND_CASES["crypto_flat_recap"]
        assessment = materiality.assess(case["title"], case["body"])
        self.assertFalse(assessment["equity_publication"]["eligible"])
        self.assertEqual(assessment["scope_note"], "crypto_spot_recap_without_foreground_equity_catalyst")

    def test_crypto_foreground_regulatory_action_or_measured_etf_flow_is_preserved(self):
        self.assertTrue(eligible("CFTC, 가상자산 마진거래 규칙 제안", "CFTC는 가상자산 마진거래 규제에 관한 두 가지 규칙을 제안했다고 밝혔다."))
        self.assertTrue(eligible("비트코인 ETF, 하루 1조원 순유입", "미국 비트코인 ETF에는 5일 하루 1조원의 자금이 순유입됐다."))

    def test_local_robot_service_upgrade_is_not_industrial_deployment(self):
        case = EQUITY_FOREGROUND_CASES["local_cooking_robot_publicity"]
        self.assertFalse(eligible(case["title"], case["body"]))
        self.assertTrue(eligible("강남구, 로봇 업체와 100억원 공급 계약 체결", "강남구는 로봇 업체와 100억원 규모의 신규 로봇 공급 계약을 체결했다고 밝혔다."))

    def test_vendor_self_test_and_old_commercialization_do_not_substitute_for_new_event(self):
        case = EQUITY_FOREGROUND_CASES["unquantified_vendor_self_test"]
        self.assertFalse(eligible(case["title"], case["body"]))
        self.assertFalse(materiality.evidence_is_new_event("technology_or_clinical_stage", case["old_core"]))

    def test_self_test_does_not_block_new_paid_contract(self):
        title = "AI 보안 업체, 100억원 신규 공급계약 체결"
        body = "AI 보안 업체는 자체 테스트를 마쳤다. 업체는 금융 고객사와 100억원 규모 보안 기술 공급 계약을 체결했다고 밝혔다."
        self.assertTrue(eligible(title, body))

    def test_external_measured_technology_validation_is_not_routine_self_test(self):
        title = "반도체 검사 기술, 외부 고객 검증서 성능 30% 향상"
        body = "회사는 자체 시험 이후 외부 고객 검증에서 반도체 검사 기술의 성능이 30% 향상됐다고 밝혔다."
        self.assertTrue(eligible(title, body))

    def test_rounded_industry_order_uses_only_exact_audited_body_not_amount_tolerance(self):
        item = self.equity_foreground_alert("equipment_industry_rounded_reprint")
        identity = materiality.source_event_identity(item)
        precise = self.runtime_alert("equipment_order_precise_reprint")
        self.assertEqual(identity, materiality.source_event_identity(precise))
        for old, new in (("245억원", "246억원"), ("삼성전기", "LG이노텍"), ("6일 관련", "7일 관련"), ("MSVP", "TC본더")):
            with self.subTest(term=old):
                self.assertNotEqual(materiality.source_event_identity({**item, "source_body": item["source_body"].replace(old, new)}), identity)
        self.assertFalse(materiality.audited_source_event_identity({**item, "body_verified": False}))

    def test_audited_rounded_order_receipt_suppresses_other_publisher_reprint(self):
        old = self.equity_foreground_alert("equipment_industry_rounded_reprint")
        other = self.runtime_alert("equipment_order_precise_reprint")
        now = NOW.replace(day=6, hour=10)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([old], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([other], now, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)

    def test_independent_new_equipment_volume_is_not_merged_with_an_old_order(self):
        order = self.equity_foreground_alert("equipment_industry_rounded_reprint")
        volume = alert("한미반도체, MSVP 판매량 200대 돌파", "한미반도체는 올해 MSVP 장비 판매량이 200대를 돌파해 전년 대비 2배 이상 늘었다고 밝혔다.", "https://www.fnnews.com/news/20261006099999")
        self.assertNotEqual(materiality.source_event_identity(volume), materiality.source_event_identity(order))

    def test_price_movement_verb_is_not_semiconductor_shipments(self):
        case = EQUITY_FOREGROUND_CASES["sector_intraday_price_observation"]
        self.assertNotIn("earnings_or_guidance", {row["kind"] for row in materiality.assess(case["title"], case["body"])["evidence"]})

    def followon_alert(self, key):
        case = FOLLOWON_CASES[key]
        return {**alert(case["title"], case["body"], case["url"]), "published": case["published"]}

    def test_followon_seven_full_bodies_keep_five_equity_events_not_two_services(self):
        self.assertEqual(len(FOLLOWON_CASES), 7)
        now = NOW.replace(day=6, hour=10)
        for case in FOLLOWON_CASES.values():
            with self.subTest(case=case["id"]), patch.object(radar.base, "kst_now", return_value=now):
                self.assertEqual(hashlib.sha256(case["body"].encode()).hexdigest(), case["full_body_sha256"])
                item = classify(case, now)
                selected = radar.quality_display_alerts([item], 30) if item else []
                self.assertEqual(bool(selected), case["expected_keep"])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]["telegram_core_fact"]))

    def test_monthly_product_export_core_binds_title_growth_and_source_population(self):
        case = FOLLOWON_CASES["cosmetics_export_data"]
        core = radar.monthly_product_export_core(case["title"], case["body"])
        self.assertEqual(
            core,
            "9월 화장품 수출은 12억1000만달러로 전년 동월 대비 29%, 전월 대비 12% 증가했다.",
        )
        self.assertFalse(radar.source_core_fact_errors({
            **self.followon_alert(case["id"]), "telegram_core_fact": core,
        }))
        mismatched_title = case["title"].replace("29%", "30%")
        self.assertFalse(radar.monthly_product_export_core(mismatched_title, case["body"]))

    def test_data_center_contract_core_keeps_counterparty_capacity_and_discussion_stage(self):
        case = FOLLOWON_CASES["cooling_contract_not_half_year_order_total"]
        item = self.followon_alert(case["id"])
        core = radar.verified_alert_core(item, case["title"])
        for term in ("LG전자", "에어 컨트롤 콘셉트", "5GW", "장기 공급계약", "CDU", "논의 중"):
            self.assertIn(term, core)
        self.assertNotIn("6000억원", core)
        self.assertEqual(radar.source_core_fact_errors({**item, "telegram_core_fact": core}), [])
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_equipment_acronym_description_and_press_release_share_exact_order_identity(self):
        first = self.runtime_alert("equipment_order_precise_reprint")
        other = self.followon_alert("equipment_acronym_description_reprint")
        identity = materiality.source_event_identity(first)
        self.assertTrue(identity.startswith("source_event:v2:commercial_order:"))
        self.assertEqual(materiality.source_event_identity(other), identity)
        self.assertNotEqual(materiality.source_event_identity({**other, "source_body": other["source_body"].replace("삼성전기", "LG이노텍")}), identity)

    def test_route_study_reprint_core_keeps_signed_mou_not_only_country_responsibilities(self):
        case = FOLLOWON_CASES["industrial_route_study_reprint"]
        item = self.followon_alert(case["id"])
        core = radar.verified_alert_core(item, case["title"])
        for term in ("현대글로비스", "LGL", "SMR", "한미 항로", "공동 검토", "업무협약", "체결"):
            self.assertIn(term, core)
        self.assertEqual(radar.source_core_fact_errors({**item, "telegram_core_fact": core}), [])
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_route_study_same_mou_dedupes_across_publisher_and_headline_scope(self):
        first = self.runtime_alert("industrial_mou_not_sector_aspiration")
        other = self.followon_alert("industrial_route_study_reprint")
        identity = materiality.source_event_identity(first)
        self.assertTrue(identity.startswith("source_event:v2:industrial_route_study:"))
        self.assertEqual(materiality.source_event_identity(other), identity)
        now = NOW.replace(day=6, hour=10)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([first], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([other], now, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)

    def test_route_study_changed_partner_date_terms_or_stage_remain_new(self):
        first = self.followon_alert("industrial_route_study_reprint")
        identity = materiality.source_event_identity(first)
        for old, new in (("LGL", "OTHER"), ("6일", "7일"), ("체결했다고", "10억원 규모로 체결했다고"), ("업무협약(MOU)", "추가 협약 업무협약(MOU)")):
            changed = {**first, "source_body": first["source_body"].replace(old, new)}
            with self.subTest(term=old):
                self.assertNotEqual(materiality.source_event_identity(changed), identity)
        uncertain = first["source_body"].replace("체결했다고", "체결할 가능성이 있다고")
        self.assertFalse(materiality.industrial_route_study_terms(first["source_title"], uncertain, first["published"]))
        self.assertFalse(materiality.source_event_identity({**first, "body_verified": False}))

    def test_audited_route_study_alias_uses_existing_receipt_without_seeding_missing_state(self):
        case = FOLLOWON_CASES["industrial_route_study_reprint"]
        identity = materiality.source_event_identity(self.followon_alert(case["id"]))
        proofs = json.loads(telegram.VERIFIED_EVENT_ALIAS_PATH.read_text(encoding="utf-8"))["entries"]
        proof = next(row for row in proofs if row["link"] == case["url"])
        self.assertEqual(proof["source_body_sha256"], case["full_body_sha256"])
        self.assertEqual(proof["source_event_identity"], identity)
        self.assertEqual(proof["message_id"], FOLLOWON_FIXTURE["message_id"])
        absent = {"seen": {}}
        telegram.migrate_seen_verified_event_aliases(absent)
        self.assertFalse(absent["seen"])
        state = {"seen": {"old": {"title": case["title"], "link": case["url"], "first_seen_kst": "2026-10-06T09:25:00+09:00"}}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertIn("event:" + telegram.digest_seen(identity), state["seen"])

    def test_service_promotion_does_not_hide_a_separate_verified_industrial_contract(self):
        title = "정품인증 스티커 업체, 반도체 신규 공급계약 체결"
        body = "정품인증 스티커 업체는 반도체 고객사와 100억원 규모의 신규 장비 공급 계약을 체결했다고 밝혔다."
        self.assertTrue(eligible(title, body))

    def test_student_rental_notice_nationwide_label_is_not_national_housing_underwriting(self):
        case = FOLLOWON_CASES["student_rental_supply_notice"]
        self.assertFalse(eligible(case["title"], case["body"]))
        policy = CASES["housing"]
        self.assertTrue(eligible(policy["title"], policy["body"]))

    def runtime_alert(self, key):
        case = FINAL_RUNTIME_CASES[key]
        return {**alert(case["title"], case["body"], case["url"]), "published": case["published"]}

    def test_all_seven_actual_runtime_sources_keep_only_their_headline_change(self):
        now = NOW.replace(day=6, hour=9)
        for case in FINAL_RUNTIME_CASES.values():
            with self.subTest(case=case["id"]), patch.object(radar.base, "kst_now", return_value=now):
                item = classify(case, now)
                selected = radar.quality_display_alerts([item], 30)
                self.assertEqual(len(selected), 1)
                self.assertFalse(radar.source_core_fact_errors(selected[0]))
                self.assertTrue(radar.core_sentence_is_complete(selected[0]["telegram_core_fact"]))

    def test_actual_background_and_segment_forecast_cores_are_rejected(self):
        now = NOW.replace(day=6, hour=9)
        for case in FINAL_RUNTIME_CASES.values():
            if case.get("old_core"):
                item = radar.normalize_alert_for_output(classify(case, now))
                with self.subTest(case=case["id"]):
                    self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_signed_smr_mou_keeps_parties_route_and_research_not_vessel_order(self):
        item = radar.normalize_alert_for_output(classify(FINAL_RUNTIME_CASES["industrial_mou_not_sector_aspiration"], NOW.replace(day=6, hour=9)))
        for term in ("현대글로비스", "LGL", "SMR", "한국과 미국", "공동 검토", "업무협약", "공동 연구할 예정"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertNotIn("수주", item["telegram_core_fact"])
        self.assertEqual({row["kind"] for row in radar.source_market_materiality(item)["evidence"]}, {"industrial_partnership_execution"})

    def test_smr_sector_aspiration_without_signed_mou_is_not_execution(self):
        case = FINAL_RUNTIME_CASES["industrial_mou_not_sector_aspiration"]
        self.assertFalse(eligible(case["title"], case["old_core"]))
        self.assertFalse(eligible(case["title"], case["body"].replace("체결했다고", "체결할 가능성이 있다고")))

    def test_three_target_cuts_keep_broker_issuer_and_previous_current_prices(self):
        for key, terms in (("department_store_target_cut_not_segment_forecast", ("유안타증권", "현대백화점", "26만3000원", "12만원")),
                           ("biopharma_broker_target_revision", ("다올투자증권", "삼성바이오로직스", "210만원", "200만원")),
                           ("portal_target_cut_not_quarter_forecast", ("대신증권", "NAVER", "32만원", "29만원"))):
            core = radar.normalize_alert_for_output(classify(FINAL_RUNTIME_CASES[key], NOW.replace(day=6, hour=9)))["telegram_core_fact"]
            with self.subTest(case=key):
                for term in terms:
                    self.assertIn(term, core)
                self.assertIn("하향 조정했다", core)

    def test_primary_reported_earnings_are_not_overridden_by_secondary_target_revision(self):
        title = "HL디앤아이한라, 상반기 영업익 34%↑…증권가도 목표주가 상향"
        body = "HL D&I한라의 상반기 연결 기준 매출은 8302억원, 영업이익은 455억원으로 전년비 각각 13.5%, 34.1% 증가했다."
        item = alert(title, body)
        self.assertEqual(materiality.focus_kind(title), "earnings")
        self.assertEqual(materiality.analyst_target_revision_terms(title, body), {})
        core = radar.verified_alert_core(item, title)
        self.assertIn("455억원", core)
        self.assertIn("34.1%", core)
        self.assertEqual(radar.source_core_fact_errors({**item, "telegram_core_fact": core}), [])

    def test_foreign_target_revision_keeps_broker_issuer_and_original_currency(self):
        title = "[美특징주]팔로알토, 수요 증가 전망·플랫폼 전략 ‘긍정적’ 평가…개장전 1%↑"
        body = ("TD코웬은 2일(현지 시간) 인공지능(AI) 확산에 따른 사이버보안 수요 증가와 플랫폼 전략의 성과를 반영해 팔로 알토 네트웍스(PANW)의 목표주가를 기존 400달러에서 440달러로 상향하고, 투자의견은 그대로 ‘매수’를 유지했다.\n"
                "플랫폼화 고객의 순매출유지율(NRR)은 120%를 기록했다.")
        item = {**alert(title, body), "telegram_core_fact": "플랫폼화 고객의 순매출유지율(NRR)은 120%를 기록했다."}
        core = radar.verified_alert_core(item, title)
        for term in ("TD코웬", "PANW", "400달러", "440달러", "상향"):
            self.assertIn(term, core)
        self.assertNotIn("120%", core)
        self.assertEqual(radar.source_core_fact_errors({**item, "telegram_core_fact": core}), [])

    def test_target_revision_same_source_terms_dedupe_but_new_target_or_broker_survives(self):
        first = self.runtime_alert("portal_target_cut_not_quarter_forecast")
        same = {**first, "source_title": "대신證 NAVER 목표가 하향", "news": "대신證 NAVER 목표가 하향", "link": "https://www.etnews.com/20261006009998"}
        self.assertEqual(materiality.source_event_identity(first), materiality.source_event_identity(same))
        for old, new in (("29만원", "28만원"), ("대신", "한화"), ("NAVER", "KAKAO")):
            changed = {**first, "source_title": first["source_title"].replace(old, new), "source_body": first["source_body"].replace(old, new)}
            with self.subTest(term=old):
                self.assertNotEqual(materiality.source_event_identity(first), materiality.source_event_identity(changed))

    def test_equipment_order_same_exact_terms_dedupe_without_rounding_different_values(self):
        first = self.runtime_alert("equipment_order_precise_reprint")
        same = {**first, "source_body": first["source_body"].replace("244억8000만원", "244.8억원"), "source_title": "한미반도체, 삼성전기 MSVP 장비 공급계약"}
        self.assertEqual(materiality.source_event_identity(first), materiality.source_event_identity(same))
        for old, new in (("244억8000만원", "244억9000만원"), ("삼성전기", "LG이노텍"), ("MSVP", "OTHER"), ("6일", "7일"), ("수주했다고", "추가 수주했다고")):
            changed = {**first, "source_title": first["source_title"].replace(old, new), "source_body": first["source_body"].replace(old, new)}
            with self.subTest(term=old):
                self.assertNotEqual(materiality.source_event_identity(first), materiality.source_event_identity(changed))
        prior = FINAL_RUNTIME_FIXTURE["previous_order"]
        rounded = {**alert(prior["title"], prior["body"], prior["url"]), "published": prior["published"]}
        self.assertNotEqual(materiality.source_event_identity(first), materiality.source_event_identity(rounded))

    def test_audited_equipment_alias_migrates_only_the_existing_successful_receipt(self):
        previous = FINAL_RUNTIME_FIXTURE["previous_order"]
        first = self.runtime_alert("equipment_order_precise_reprint")
        identity = materiality.source_event_identity(first)
        proofs = json.loads(telegram.VERIFIED_EVENT_ALIAS_PATH.read_text(encoding="utf-8"))["entries"]
        proof = next(row for row in proofs if row["link"] == previous["url"])
        self.assertEqual(proof["source_body_sha256"], previous["full_body_sha256"])
        self.assertEqual(proof["message_id"], previous["message_id"])
        self.assertEqual(proof["source_event_identity"], identity)
        absent = {"seen": {}}
        telegram.migrate_seen_verified_event_aliases(absent)
        self.assertFalse(absent["seen"])
        state = {"seen": {"historical": {"title": previous["title"], "link": previous["url"], "first_seen_kst": "2026-10-06T08:36:00+09:00"}}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertIn("event:" + telegram.digest_seen(identity), state["seen"])

    def test_current_holdings_core_names_owner_issuer_new_shares_and_stake(self):
        case = FINAL_RUNTIME_CASES["holder_company_and_current_share_change"]
        core = radar.normalize_alert_for_output(classify(case, NOW.replace(day=6, hour=9)))["telegram_core_fact"]
        for term in ("제이엘케이", "KB자산운용", "130만9845주", "168만6664주", "5.09%", "6.56%", "단순투자"):
            self.assertIn(term, core)
        self.assertNotIn("지난 6월", core)

    def test_missing_source_verification_cannot_create_order_or_target_identity(self):
        for key in ("equipment_order_precise_reprint", "portal_target_cut_not_quarter_forecast"):
            item = self.runtime_alert(key)
            self.assertFalse(materiality.source_event_identity({**item, "body_verified": False}))
            self.assertFalse(materiality.source_event_identity({**item, "published": ""}))

    def broker_alert(self, key):
        case = BROKER_CASES[key]
        return {**alert(case["title"], case["body"], case["url"]), "published": case["published"]}

    def test_one_broker_report_is_one_event_despite_company_abbreviation_and_publisher(self):
        first, second = (self.broker_alert(key) for key in BROKER_CASES)
        self.assertEqual(materiality.source_event_identity(first), materiality.source_event_identity(second))
        self.assertTrue(materiality.source_event_identity(first).startswith("source_event:v2:broker_earnings:"))
        now = NOW.replace(day=6, hour=9)
        with patch.object(radar.base, "kst_now", return_value=now):
            candidates = [classify(case, now) for case in BROKER_CASES.values()]
            self.assertTrue(all(candidates))
            self.assertEqual(len(radar.quality_display_alerts(candidates, 30)), 1)

    def test_broker_duplicate_across_runs_is_quiet_but_new_profit_forecast_survives(self):
        now = NOW.replace(day=6, hour=9)
        first, second = (self.broker_alert(key) for key in BROKER_CASES)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([first], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([second], now, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            changed = {**second, "source_body": second["source_body"].replace("5890억", "6890억")}
            fresh, skipped = telegram.filter_previously_seen_alerts([changed], now, "live")
            self.assertEqual(len(fresh), 1)
            self.assertFalse(skipped)

    def test_broker_report_new_terms_and_correction_are_not_hidden(self):
        first = self.broker_alert("broker_report_newsis")
        identity = materiality.source_event_identity(first)
        for old, new in (("5890억", "6890억"), ("1조3380억", "1조4380억"), ("3분기", "2분기"),
                         ("대신", "한화"), ("삼성바이오", "OTHER바이오"), ("200만원", "210만원"),
                         ("2조4780억", "2조5780억"), ("성장폭 확대", "성장폭 확대 정정")):
            changed = {**first, "source_title": first["source_title"].replace(old, new), "source_body": first["source_body"].replace(old, new)}
            with self.subTest(term=old):
                self.assertNotEqual(materiality.source_event_identity(changed), identity)

    def test_broker_core_names_source_issuer_quarter_and_forecast_not_past_strike(self):
        now = NOW.replace(day=6, hour=9)
        for case in BROKER_CASES.values():
            with self.subTest(case=case["id"]):
                item = radar.normalize_alert_for_output(classify(case, now))
                self.assertEqual(item["telegram_core_fact"], "대신증권은 삼성바이오로직스의 3분기 매출을 1조3380억원, 영업이익을 5890억원으로 예상했다.")
                self.assertFalse(radar.source_core_fact_errors(item))
                self.assertTrue(radar.core_sentence_is_complete(item["telegram_core_fact"]))
                self.assertNotIn("지난 5월", item["telegram_core_fact"])
                self.assertNotIn("공시", item["telegram_core_fact"])

    def test_broker_core_amounts_are_source_bound_not_company_specific_template(self):
        case = BROKER_CASES["broker_report_newsis"]
        core = radar.source_headline_event_fact(case["title"].replace("삼성바이오", "OTHER바이오"),
                                              case["body"].replace("삼성바이오", "OTHER바이오").replace("5890억", "6890억"))
        self.assertIn("OTHER바이오로직스", core)
        self.assertIn("6890억원", core)
        self.assertNotIn("삼성바이오", core)

    def test_company_release_unverified_body_and_missing_date_do_not_claim_broker_identity(self):
        first = self.broker_alert("broker_report_newsis")
        self.assertFalse(materiality.source_event_identity({**first, "body_verified": False}))
        self.assertFalse(materiality.source_event_identity({**first, "published": ""}))
        self.assertFalse(materiality.broker_earnings_report_terms("삼성바이오로직스, 3분기 실적 공시", first["source_body"]))
        self.assertFalse(materiality.broker_earnings_report_terms(first["source_title"], first["source_body"].replace("대신증권", "한화증권")))

    def test_broker_copy_forecasts_keep_exact_annual_amounts_and_target(self):
        for case in BROKER_CASES.values():
            terms = materiality.broker_earnings_report_terms(case["title"], case["body"], case["published"])
            self.assertEqual(terms["annual_forecast_won"], ["5531000000000", "2478000000000"])
            self.assertEqual(terms["current_target_won"], ["2000000"])
            self.assertEqual(terms["year"], "2026")

    def test_broker_fiscal_year_is_not_replaced_by_publication_year(self):
        case = BROKER_CASES["broker_report_etoday"]
        terms = materiality.broker_earnings_report_terms(case["title"], case["body"].replace("2026년", "2027회계연도"), case["published"])
        self.assertEqual(terms["year"], "2027")
        unknown = case["body"].replace("2026년", "").replace("올해", "")
        self.assertEqual(materiality.broker_earnings_report_terms(case["title"], unknown, case["published"])["year"], "")
        self.assertFalse(materiality.source_event_identity({**self.broker_alert(case["id"]), "source_body": unknown}))

    def test_broker_aliases_are_bound_to_actual_full_source_and_delivery_receipts(self):
        proofs = json.loads(telegram.VERIFIED_EVENT_ALIAS_PATH.read_text(encoding="utf-8"))["entries"]
        for case in BROKER_CASES.values():
            proof = next(row for row in proofs if row["link"] == case["url"])
            self.assertEqual(proof["source_body_sha256"], case["full_body_sha256"])
            self.assertEqual(proof["run_id"], case["run_id"])
            self.assertEqual(proof["message_id"], case["message_id"])
            self.assertEqual(proof["source_event_identity"], materiality.source_event_identity(self.broker_alert(case["id"])))

    def noise_alert(self, key):
        case = NOISE_CASES[key]
        return {**alert(case["title"], case["body"], case["url"]), "published": case["published"]}

    def test_actual_noise_batch_keeps_three_equity_events_not_four_publicity_notices(self):
        self.assertEqual(len(NOISE_CASES), 7)
        now = LIVE_NOW.replace(hour=22)
        candidates = []
        with patch.object(radar.base, "kst_now", return_value=now):
            for case in NOISE_CASES.values():
                candidate = classify(case, now)
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                with self.subTest(case=case["id"]):
                    self.assertEqual(bool(selected), case["expected_keep"])
                    if selected:
                        self.assertFalse(radar.source_core_fact_errors(selected[0]))
                        self.assertTrue(radar.core_sentence_is_complete(selected[0]["telegram_core_fact"]))
                        candidates.extend(selected)
            self.assertEqual(len(radar.quality_display_alerts(candidates, 30)), 3)

    def test_same_merger_buyer_target_and_short_copies_select_once(self):
        now = LIVE_NOW.replace(hour=22)
        cases = [DECISION_CASES["merger_agreement_short_copy"], DECISION_CASES["merger_agreement_long_copy"],
                 NOISE_CASES["same_merger_from_target_perspective"]]
        candidates = [classify(case, now) for case in cases]
        self.assertTrue(all(candidates))
        identities = {materiality.source_event_identity(item) for item in candidates}
        self.assertEqual(len(identities), 1)
        with patch.object(radar.base, "kst_now", return_value=now):
            self.assertEqual(len(radar.quality_display_alerts(candidates, 30)), 1)

    def test_target_perspective_merger_core_uses_total_not_first_per_share_price(self):
        case = NOISE_CASES["same_merger_from_target_perspective"]
        core = radar.source_headline_event_fact(case["title"], case["body"])
        self.assertEqual(core, "C.H.로빈슨은 58억달러 규모의 RXO 인수에 합의했다.")
        self.assertNotIn("30.25", core)
        changed = radar.source_headline_event_fact(case["title"].replace("58억", "60억"), case["body"].replace("58억", "60억"))
        self.assertIn("60억달러", changed)
        self.assertNotIn("58억", changed)

    def test_target_perspective_merger_does_not_resend_after_buyer_report(self):
        now = LIVE_NOW.replace(hour=22)
        buyer = self.decision_alert("merger_agreement_long_copy")
        target = self.noise_alert("same_merger_from_target_perspective")
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([buyer], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([target], now, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            revised = {**target, "source_title": target["source_title"].replace("58억", "60억"),
                       "source_body": target["source_body"].replace("58억", "60억")}
            fresh, skipped = telegram.filter_previously_seen_alerts([revised], now, "live")
            self.assertEqual(len(fresh), 1)
            self.assertFalse(skipped)

    def test_target_merger_alias_has_source_hash_delivery_proof_and_existing_receipt(self):
        case = NOISE_CASES["same_merger_from_target_perspective"]
        proofs = json.loads(telegram.VERIFIED_EVENT_ALIAS_PATH.read_text(encoding="utf-8"))["entries"]
        proof = next(row for row in proofs if row["link"] == case["url"])
        self.assertEqual(proof["source_body_sha256"], case["full_body_sha256"])
        self.assertEqual(proof["source_event_identity"], materiality.source_event_identity(self.noise_alert(case["id"])))
        self.assertEqual(proof["run_id"], NOISE_FIXTURE["run_id"])
        self.assertEqual(proof["message_id"], NOISE_FIXTURE["message_id"])
        state = {"seen": {"link:actual": {"title": proof["source_title"], "link": proof["link"], "first_seen_kst": case["published"]}}}
        telegram.migrate_seen_verified_event_aliases(state)
        receipt = state["seen"]["event:" + telegram.digest_seen(proof["source_event_identity"])]
        self.assertEqual(receipt["event_alias_evidence_message_id"], NOISE_FIXTURE["message_id"])

    def test_productivity_service_expansion_is_not_industrial_production(self):
        case = NOISE_CASES["subscription_productivity_not_factory_capacity"]
        assessment = materiality.assess(case["title"], case["body"])
        self.assertFalse(any(item["kind"] == "physical_supply_or_capacity" for item in assessment["evidence"]))
        self.assertFalse(eligible(case["title"], case["body"]))
        self.assertTrue(eligible("LG유플러스, 데이터센터 전력설비 증설 예산 확정", "LG유플러스는 AI 데이터센터 전력설비 증설에 1000억원을 집행하기로 확정했다고 공시했다."))

    def test_fashion_launch_noise_does_not_block_real_issuer_earnings_or_contract(self):
        case = NOISE_CASES["fashion_collection_not_industrial_capacity"]
        self.assertEqual(materiality.assess(case["title"], case["body"])["reason"], "consumer_fashion_publicity_without_new_financial_change")
        self.assertTrue(eligible("LF, 패션사업 영업이익 30% 증가 공시", "LF는 3분기 패션사업 영업이익이 전년 대비 30% 증가한 500억원이라고 공시했다."))
        self.assertTrue(eligible("패션기업, 미국 유통사와 1000억원 공급 계약 체결", "패션기업은 미국 유통사와 1000억원 규모의 상품 공급 계약을 체결했다고 밝혔다."))

    def test_local_student_welfare_is_not_equity_policy_but_factory_permit_is(self):
        case = NOISE_CASES["municipal_student_welfare_not_equity_policy"]
        self.assertEqual(materiality.assess(case["title"], case["body"])["reason"], "local_education_welfare_notice_not_equity_event")
        self.assertTrue(eligible("순창군, 반도체 신규 공장 인허가 승인", "순창군은 상장 반도체 기업의 신규 공장 인허가를 승인했다고 발표했다."))

    def test_startup_profile_old_commercialization_does_not_block_new_execution(self):
        case = NOISE_CASES["startup_profile_not_new_cooling_execution"]
        self.assertEqual(materiality.assess(case["title"], case["body"])["reason"], "startup_profile_without_new_verified_execution")
        body = "[판교 창업존 입주기업 인터뷰] 씨이앤에스는 이번에 AI 데이터센터 운영사와 100억원의 냉각장비 공급 계약을 체결했다고 밝혔다."
        self.assertTrue(eligible("씨이앤에스, AI 데이터센터 냉각장비 공급 계약 체결", body))
        body = "[판교 창업존 입주기업 인터뷰] 씨이앤에스는 AI 데이터센터 고객 검증을 완료하고 냉각장비의 전력효율 30% 개선 실증 결과를 발표했다."
        self.assertTrue(eligible("씨이앤에스, AI 데이터센터 냉각장비 고객 검증 완료", body))

    def test_telecom_proposed_staffing_cost_core_retains_scope_numbers_and_stage(self):
        item = radar.normalize_alert_for_output(classify(NOISE_CASES["telecom_operating_requirement_is_policy_change"], LIVE_NOW.replace(hour=22)))
        for term in ("SK텔레콤", "1만명당", "1명", "KT·LG유플러스", "최소 3명", "추진"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertNotIn("확정", item["telegram_core_fact"])

    def decision_alert(self, key):
        case = DECISION_CASES[key]
        return {**alert(case["title"], case["body"], case["url"]), "published": case["published"]}

    def test_actual_decision_articles_select_six_then_five_unique_events(self):
        self.assertEqual(len(DECISION_CASES), 7)
        candidates = [classify(case, LIVE_NOW.replace(hour=22)) for case in DECISION_CASES.values()]
        with patch.object(radar.base, "kst_now", return_value=LIVE_NOW.replace(hour=22)):
            for case, candidate in zip(DECISION_CASES.values(), candidates):
                with self.subTest(case=case["id"]):
                    selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                    self.assertEqual(bool(selected), case["expected_keep"])
                    if selected:
                        self.assertFalse(radar.source_core_fact_errors(selected[0]))
                        self.assertTrue(radar.core_sentence_is_complete(selected[0]["telegram_core_fact"]))
            selected = radar.quality_display_alerts([item for item in candidates if item], 30)
        self.assertEqual(len(selected), 5)
        self.assertFalse(generated_guard.duplicate_event_errors(selected, radar))

    def test_actual_decision_old_cores_cannot_replace_reported_event(self):
        for case in DECISION_CASES.values():
            if not case["expected_keep"]:
                continue
            with self.subTest(case=case["id"]):
                item = radar.normalize_alert_for_output(classify(case, LIVE_NOW.replace(hour=22)))
                self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_opec_core_retains_current_group_period_and_decision(self):
        item = radar.normalize_alert_for_output(classify(DECISION_CASES["opec_production_target_not_old_oil_background"], LIVE_NOW.replace(hour=22)))
        for term in ("OPEC+", "7개국", "내달", "생산 목표", "유지", "합의"):
            self.assertIn(term, item["telegram_core_fact"])
        for term in ("G7", "비축유", "100달러"):
            self.assertNotIn(term, item["telegram_core_fact"])

    def test_opec_population_and_month_are_source_bound(self):
        case = DECISION_CASES["opec_production_target_not_old_oil_background"]
        core = radar.source_headline_event_fact(case["title"], case["body"].replace("내 7개국", "내 8개국").replace("내달 생산", "12월 생산"))
        self.assertIn("8개국", core)
        self.assertIn("12월", core)
        self.assertNotIn("7개국", core)

    def test_fda_core_retains_approval_product_facility_and_capacity(self):
        item = radar.normalize_alert_for_output(classify(DECISION_CASES["fda_facility_approval_not_analyst_revenue"], LIVE_NOW.replace(hour=22)))
        for term in ("알보테크", "FDA", "심랜디", "DSM2", "미국용 원료의약품", "2배", "회사는"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertNotIn("컨센서스", item["telegram_core_fact"])

    def test_fda_facility_and_capacity_are_not_canned(self):
        case = DECISION_CASES["fda_facility_approval_not_analyst_revenue"]
        body = case["body"].replace("DSM2", "DSM3").replace("2배", "3배")
        core = radar.source_headline_event_fact(case["title"], body)
        self.assertIn("DSM3", core)
        self.assertIn("3배", core)
        self.assertNotIn("DSM2", core)
        self.assertNotIn("2배", core)

    def test_nav_core_retains_comparison_basis_and_unaudited_forecast(self):
        item = radar.normalize_alert_for_output(classify(DECISION_CASES["issuer_nav_forecast_not_metric_list"], LIVE_NOW.replace(hour=22)))
        for term in ("디파이 디벨롭먼트", "9월 30일", "8월 12일", "100%", "예상했다", "감사 전", "달라질 수 있다"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertFalse(radar.source_core_fact_errors(item))

    def test_nav_forecast_growth_and_baseline_come_from_source(self):
        case = DECISION_CASES["issuer_nav_forecast_not_metric_list"]
        core = radar.source_headline_event_fact(case["title"], case["body"].replace("8월 12일", "8월 15일").replace("100%", "120%"))
        self.assertIn("8월 15일", core)
        self.assertIn("120%", core)
        self.assertNotIn("100%", core)

    def test_old_unlisted_survey_and_advice_are_not_current_market_change(self):
        case = DECISION_CASES["historical_survey_not_new_execution"]
        assessment = materiality.assess(case["title"], case["body"])
        self.assertEqual(assessment["disposition"], "exclude")
        self.assertEqual(assessment["reason"], "historical_survey_and_policy_advice_without_new_execution")
        self.assertTrue(eligible("상장 반도체 기업, 신규 설비투자 예산 1000억원 확정", "상장 반도체 기업은 신규 공장 설비투자 예산 1000억원을 확정했다고 공시했다. 이전 보고서는 2019년부터 2023년까지 누적 매출을 조사하고 지원 제도를 마련해야 한다고 제언했다."))

    def test_dotted_company_name_is_not_a_sentence_boundary(self):
        case = DECISION_CASES["merger_agreement_long_copy"]
        lead = materiality.source_sentences(case["body"])[0]
        self.assertTrue(lead.startswith("C.H. 로빈슨(CHRW)이"))
        self.assertIn("인수하는 합병계약", lead)
        for sentence in materiality.source_sentences(case["body"]):
            self.assertNotEqual(sentence, "C.H.")

    def test_same_merger_synopsis_and_full_report_have_one_identity(self):
        short = self.decision_alert("merger_agreement_short_copy")
        long = self.decision_alert("merger_agreement_long_copy")
        self.assertEqual(materiality.source_event_identity(short), materiality.source_event_identity(long))
        self.assertTrue(materiality.source_event_identity(short).startswith("source_event:v2:merger_agreement:"))

    def test_merger_changes_amount_target_or_explicit_revised_terms_are_new(self):
        first = self.decision_alert("merger_agreement_long_copy")
        for old, new in (("58억", "60억"), ("RXO", "OTHER"), ("인수 합의", "인수 합의 조건 변경")):
            changed = {**first, "source_title": first["source_title"].replace(old, new), "source_body": first["source_body"].replace(old, new)}
            with self.subTest(change=old):
                self.assertNotEqual(materiality.source_event_identity(first), materiality.source_event_identity(changed))

    def test_merger_duplicates_are_quiet_across_runs_not_changed_contracts(self):
        now = LIVE_NOW.replace(hour=22)
        short = self.decision_alert("merger_agreement_short_copy")
        long = self.decision_alert("merger_agreement_long_copy")
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([long], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([short], now, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            changed = {**short, "source_title": short["source_title"].replace("58억", "60억"), "source_body": short["source_body"].replace("58억", "60억")}
            fresh, skipped = telegram.filter_previously_seen_alerts([changed], now, "live")
            self.assertEqual(len(fresh), 1)
            self.assertFalse(skipped)

    def test_merger_audited_receipts_match_source_hash_and_announcement(self):
        proofs = json.loads(telegram.VERIFIED_EVENT_ALIAS_PATH.read_text(encoding="utf-8"))["entries"]
        for key in ("merger_agreement_short_copy", "merger_agreement_long_copy"):
            case = DECISION_CASES[key]
            proof = next(row for row in proofs if row["link"] == case["url"])
            self.assertEqual(proof["source_body_sha256"], case["full_body_sha256"])
            self.assertEqual(proof["source_event_identity"], materiality.source_event_identity(self.decision_alert(key)))
            self.assertEqual(proof["run_id"], DECISION_FIXTURE["run_id"])
            self.assertEqual(proof["message_id"], DECISION_FIXTURE["message_id"])
        state = {"seen": {}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertFalse(state["seen"])

    def test_merger_uncertain_title_has_no_signed_event_identity(self):
        first = self.decision_alert("merger_agreement_long_copy")
        for suffix in (" 협상 중", " 논의 중", " 검토", " 가능성"):
            self.assertFalse(materiality.merger_agreement_terms(first["source_title"] + suffix, first["source_body"]))

    def test_weekly_preview_keeps_quantified_broker_revision_not_company_guidance(self):
        item = radar.normalize_alert_for_output(classify(DECISION_CASES["broker_consensus_revision_not_optimism"], LIVE_NOW.replace(hour=22)))
        for term in ("NH투자증권에 따르면", "삼성전자", "3분기", "컨센서스", "9월초", "113조1000억원", "109조5000억원", "하향"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertNotIn("가이던스", item["telegram_core_fact"])

    def test_consensus_revision_amount_and_period_are_source_bound(self):
        case = DECISION_CASES["broker_consensus_revision_not_optimism"]
        core = radar.source_headline_event_fact(case["title"], case["body"].replace("3분기", "4분기").replace("109조5000억원", "99조5000억원"))
        self.assertIn("4분기", core)
        self.assertIn("99조5000억원", core)
        self.assertNotIn("109조5000억원", core)

    def test_weekly_preview_cannot_use_other_company_or_old_earnings(self):
        case = DECISION_CASES["broker_consensus_revision_not_optimism"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW.replace(hour=22)))
        wrong = {**item, "telegram_core_fact": "삼성전자는 지난해 연간 영업이익 50조원을 기록했다."}
        self.assertFalse(radar.source_output_aligned(wrong))
        other = {**item, "telegram_core_fact": item["telegram_core_fact"].replace("삼성전자", "SK하이닉스")}
        self.assertFalse(radar.source_output_aligned(other))

    def test_fixture_publication_times_are_retained_without_inferred_dates(self):
        case = DECISION_CASES["broker_consensus_revision_not_optimism"]
        item = classify(case, LIVE_NOW.replace(hour=22))
        self.assertEqual(item["published"], case["published"])

    def event_alert(self, key):
        case = EQUIVALENCE_CASES[key]
        return {**alert(case["title"], case["body"], case["url"]), "published": case["published"]}

    def test_korean_money_units_have_exact_equivalence(self):
        for raw, expected in (("11억 7천만", "1170000000"), ("11억7000만", "1170000000"),
                              ("1조7000억", "1700000000000"), ("3천5백만", "35000000"),
                              ("1.5억", "150000000"), ("3,500", "3500")):
            with self.subTest(raw=raw):
                self.assertEqual(materiality.korean_amount_value(raw), expected)
        for raw in ("금액 미공개", "1억2조", "억", "1만만", ""):
            self.assertFalse(materiality.korean_amount_value(raw))

    def test_foreign_amount_extractor_keeps_adjacent_korean_units(self):
        for text in ("최대 11억 7천만 달러", "최대 11억7000만 달러"):
            amounts = radar.extract_foreign_amounts(text)
            self.assertEqual(len(amounts), 1)
            self.assertEqual(amounts[0]["amount"], 1170000000)
            self.assertEqual(amounts[0]["raw"], text.removeprefix("최대 "))

    def test_short_license_copy_also_has_every_inline_currency_conversion(self):
        now = LIVE_NOW.replace(hour=21)
        candidate = classify(EQUIVALENCE_CASES["exclusive_license_short_copy"], now)
        snapshot = {"rates": {"USD": {"value": 1420.0, "status": "최근거래", "reference_time_kst": now.isoformat(),
                    "query_time_kst": now.isoformat(), "source": "Test only", "url": "https://example.com/test-fx"}}}
        with patch.object(radar.base, "kst_now", return_value=now), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}), patch.object(radar, "collect_fx_snapshot", return_value=snapshot):
            selected = radar.compact_quality_final_alerts([candidate], 30)
            report = radar.compact_report(selected, {}, {}, now)
            radar.guard_preopen_report(report)
        self.assertEqual(len(selected), 1)
        self.assertIn("11억 7천만 달러(약 1조6,614억원)", report)
        self.assertIn("1억 달러(약 1,420억원)", report)

    def test_adjacent_units_do_not_change_foreign_decimal_or_english_scale(self):
        for text, expected in (("1.5억 달러", 150000000), ("$42 billion", 42000000000), ("3천5백만 유로", 35000000)):
            self.assertEqual(radar.extract_foreign_amounts(text)[0]["amount"], expected)

    def test_licensing_short_and_long_wire_have_one_event_identity(self):
        short = self.event_alert("exclusive_license_short_copy")
        long = self.event_alert("exclusive_license_long_copy")
        self.assertNotEqual(materiality.verified_source_fact_identity(short), materiality.verified_source_fact_identity(long))
        self.assertEqual(materiality.source_event_identity(short), materiality.source_event_identity(long))
        terms = materiality.licensing_event_terms(short["source_title"], short["source_body"])
        self.assertEqual(terms["upfront"], ["달러", "100000000"])
        self.assertEqual(terms["milestone"], ["달러", "1170000000", True])

    def test_changed_license_amount_asset_partner_scope_runway_remain_new(self):
        first = self.event_alert("exclusive_license_long_copy")
        identity = materiality.source_event_identity(first)
        for old, new in (("1억 달러", "2억 달러"), ("11억7000만", "12억7000만"),
                         ("AL050", "AL051"), ("제넨텍", "다른제약사"),
                         ("글로벌", "미국내"), ("2029년", "2030년")):
            revised = {**first, "source_title": first["source_title"].replace(old, new),
                       "source_body": first["source_body"].replace(old, new)}
            with self.subTest(term=old):
                self.assertNotEqual(materiality.source_event_identity(revised), identity)

    def test_new_numeric_royalty_terms_survive_duplicate_filter(self):
        first = self.event_alert("exclusive_license_short_copy")
        revised = {**first, "source_body": first["source_body"] + " 로열티율은 12%로 확정됐다."}
        self.assertNotEqual(materiality.source_event_identity(first), materiality.source_event_identity(revised))

    def test_unverified_or_negotiating_license_does_not_claim_signed_identity(self):
        first = self.event_alert("exclusive_license_long_copy")
        self.assertFalse(materiality.source_event_identity({**first, "body_verified": False}))
        self.assertFalse(materiality.source_event_identity({**first, "source_title": first["source_title"] + " 협상 중"}))

    def test_same_license_is_once_in_batch_and_report_guard(self):
        candidates = [classify(EQUIVALENCE_CASES[key], LIVE_NOW.replace(hour=21))
                      for key in ("exclusive_license_short_copy", "exclusive_license_long_copy")]
        self.assertTrue(all(candidates))
        with patch.object(radar.base, "kst_now", return_value=LIVE_NOW.replace(hour=21)):
            selected = radar.quality_display_alerts(candidates, 30)
        self.assertEqual(len(selected), 1)
        self.assertEqual(len(generated_guard.duplicate_event_errors(candidates, radar)), 1)

    def test_same_license_is_once_across_runs_but_new_terms_are_sent(self):
        now = LIVE_NOW.replace(hour=21)
        short, long = self.event_alert("exclusive_license_short_copy"), self.event_alert("exclusive_license_long_copy")
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([long], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([short], now, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            changed = {**short, "source_body": short["source_body"].replace("1억 달러", "2억 달러")}
            fresh, skipped = telegram.filter_previously_seen_alerts([changed], now, "live")
            self.assertEqual(len(fresh), 1)
            self.assertFalse(skipped)

    def test_odd_lot_shares_and_units_are_one_review_event(self):
        case = RUNTIME_CASES["odd_lot_trading_rule"]
        shares = alert(case["title"], case["body"], case["url"])
        units = self.event_alert("odd_lot_units_copy")
        self.assertTrue(materiality.source_event_identity(shares))
        self.assertEqual(materiality.source_event_identity(shares), materiality.source_event_identity(units))

    def test_new_lot_size_or_actual_permission_is_new_event(self):
        first = self.event_alert("odd_lot_units_copy")
        identity = materiality.source_event_identity(first)
        changed = {**first, "source_body": first["source_body"].replace("20좌", "30좌")}
        self.assertNotEqual(materiality.source_event_identity(changed), identity)
        approved = {**first, "source_body": "금융위원회는 단일종목 레버리지 상품의 매매수량단위를 20좌로 확대했다. 단주 처분을 위한 시간외 종가매매를 허용한다고 확정 발표했다."}
        self.assertNotEqual(materiality.source_event_identity(approved), identity)
        self.assertTrue(materiality.source_event_identity(approved))

    def test_trading_rule_specific_disposal_date_remains_new(self):
        first = self.event_alert("odd_lot_units_copy")
        revised = {**first, "source_body": first["source_body"].replace("시간 외 종가 매매를 통해", "2026년 12월 1일부터 시간 외 종가 매매를 통해")}
        self.assertNotEqual(materiality.source_event_identity(first), materiality.source_event_identity(revised))

    def test_ordinary_twenty_share_trade_is_not_the_regulatory_event(self):
        body = "삼성전자 임원은 보통주 20주를 매수했다고 공시했다."
        self.assertFalse(materiality.odd_lot_rule_terms("삼성전자 임원 20주 매수", body))

    def test_audited_aliases_need_an_existing_sent_receipt(self):
        proofs = json.loads(telegram.VERIFIED_EVENT_ALIAS_PATH.read_text(encoding="utf-8"))
        proof = next(row for row in proofs["entries"] if row["link"] == EQUIVALENCE_CASES["exclusive_license_long_copy"]["url"])
        state = {"seen": {}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertFalse(state["seen"])
        state["seen"]["link:test"] = {"title": proof["source_title"], "link": proof["link"], "first_seen_kst": "2026-10-05T20:57:26+09:00"}
        telegram.migrate_seen_verified_event_aliases(state)
        receipt = state["seen"]["event:" + telegram.digest_seen(proof["source_event_identity"])]
        self.assertEqual(receipt["event_alias_evidence_message_id"], 2231)

    def test_aliases_reject_unproved_identity_families(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "proof.json"
            path.write_text(json.dumps({"entries": [{"source_event_identity": "source_event:v2:company:unknown"}]}), encoding="utf-8")
            with patch.object(telegram, "VERIFIED_EVENT_ALIAS_PATH", path):
                with self.assertRaises(ValueError):
                    telegram.migrate_seen_verified_event_aliases({"seen": {}})

    def test_audited_event_aliases_match_the_replayed_source_terms(self):
        proofs = json.loads(telegram.VERIFIED_EVENT_ALIAS_PATH.read_text(encoding="utf-8"))
        for key in ("exclusive_license_short_copy", "exclusive_license_long_copy", "odd_lot_units_copy"):
            case = EQUIVALENCE_CASES[key]
            proof = next(row for row in proofs["entries"] if row["link"] == case["url"])
            with self.subTest(case=key):
                self.assertEqual(proof["source_body_sha256"], case["full_body_sha256"])
                self.assertEqual(proof["source_event_identity"], materiality.source_event_identity(self.event_alert(key)))
                self.assertEqual(proof["run_id"], EQUIVALENCE_FIXTURE["run_id"])
                self.assertEqual(proof["message_id"], EQUIVALENCE_FIXTURE["message_id"])

    def test_maritime_core_retains_actual_reports_and_unknown_incident_time(self):
        case = EQUIVALENCE_CASES["maritime_attack_not_oil_counterfactual"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW.replace(hour=21)))
        fact = item["telegram_core_fact"]
        for term in ("UKMTO", "지난달 28일", "이달 3일", "7건", "보고", "4일", "발생 시점은 미공개"):
            self.assertIn(term, fact)
        self.assertFalse(radar.source_core_fact_errors(item))
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_maritime_report_count_is_source_bound_not_a_canned_core(self):
        case = EQUIVALENCE_CASES["maritime_attack_not_oil_counterfactual"]
        fact = radar.source_headline_event_fact(case["title"], case["body"].replace("7건", "9건").replace("지난달 28일", "지난달 27일"))
        self.assertIn("9건", fact)
        self.assertIn("지난달 27일", fact)
        self.assertNotIn("7건", fact)

    def test_maritime_hypothetical_oil_impact_is_not_the_reported_attack(self):
        case = EQUIVALENCE_CASES["maritime_attack_not_oil_counterfactual"]
        self.assertFalse(materiality.focus_matches(case["title"], case["old_core"]))

    def test_six_actual_sent_events_retain_reported_action_not_commentary(self):
        self.assertEqual(len(REPORTED_CASES), 6)
        for case in REPORTED_CASES.values():
            with self.subTest(case=case["id"]):
                candidate = classify(case, LIVE_NOW.replace(hour=21))
                self.assertIsNotNone(candidate)
                item = radar.normalize_alert_for_output(candidate)
                self.assertFalse(radar.source_core_fact_errors(item))
                self.assertTrue(radar.core_sentence_is_complete(item["telegram_core_fact"]))
                self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_labelled_ai_commentary_is_not_reported_article_evidence(self):
        for case in REPORTED_CASES.values():
            if case["body"].startswith("💡 AI 분석"):
                lines = case["body"].splitlines()
                with self.subTest(case=case["id"]):
                    self.assertNotIn(lines[1], radar.article_summary_body(case["body"]))
                    self.assertTrue(materiality.source_reported_body(case["body"]).startswith(lines[2]))
        ai_only = "AI 분석\n반도체 공급 계약 100억원 체결로 실적 기대가 커졌어요."
        self.assertFalse(eligible("반도체 공급 계약 체결", ai_only))

    def test_embedded_ai_reference_is_not_removed_as_a_leading_card(self):
        body = CONTRACT_BODY + "\n기업은 AI 분석 솔루션도 제공하고 있다."
        self.assertEqual(materiality.source_reported_body(body), body)

    def test_reported_cleanup_does_not_invalidate_previous_body_receipts(self):
        case = REPORTED_CASES["asset_sale_gross_and_buyback_authorization"]
        item = alert(case["title"], case["body"], case["url"])
        previous_digest = hashlib.sha256(materiality.canonical_source_fact(materiality.source_article_body(case["body"])).encode("utf-8")).hexdigest()
        self.assertEqual(materiality.verified_source_body_digest(item), previous_digest)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"):
            receipt = {"title": case["title"], "link": case["url"], "first_seen_kst": NOW.isoformat(),
                       "lanes": {"live": NOW.isoformat()}, "source_body_digest": previous_digest,
                       "source_fact_identity": "source_facts:v1:previous-rule", "source_fact_keys": []}
            telegram.SEEN_PATH.write_text(json.dumps({"seen": {"link:" + telegram.digest_seen(case["url"]): receipt}}), encoding="utf-8")
            before = telegram.SEEN_PATH.read_bytes()
            fresh, skipped = telegram.filter_previously_seen_alerts([item], LIVE_NOW.replace(hour=21), "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            self.assertEqual(telegram.SEEN_PATH.read_bytes(), before)

    def test_acquisition_retains_signed_agreement_and_conditional_future_close(self):
        case = REPORTED_CASES["signed_acquisition_with_future_closing"]
        fact = radar.source_headline_event_fact(case["title"], case["body"])
        for term in ("어드밴스드 드레니쥐 시스템즈", "스톰트랩", "5억3000만 달러", "최종 계약", "규제 승인", "2026년 4분기", "예정"):
            self.assertIn(term, fact)
        self.assertNotIn("인수 완료", fact)
        self.assertGreater(len(fact), 100)

    def test_acquisition_amount_and_closing_year_are_source_bound(self):
        case = REPORTED_CASES["signed_acquisition_with_future_closing"]
        fact = radar.source_headline_event_fact(case["title"].replace("5억3000만", "6억4000만"), case["body"].replace("5억3000만", "6억4000만").replace("2026년 역년", "2027년 역년"))
        self.assertIn("6억4000만 달러", fact)
        self.assertIn("2027년 4분기", fact)
        self.assertNotIn("5억3000만", fact)

    def test_manufacturing_contract_retains_subsidiary_partner_and_permission(self):
        case = REPORTED_CASES["manufacturing_contract_not_prior_license"]
        fact = radar.source_headline_event_fact(case["title"], case["body"])
        for term in ("사이언스 바이오메디컬", "TIRC", "베누비아", "이보가인", "제조 계약을 체결", "DEA", "규제 승인"):
            self.assertIn(term, fact)
        self.assertNotIn("사이언스랩스", fact)
        self.assertNotIn("승인 완료", fact)

    def test_cfo_change_retains_company_guidance_not_analyst_consensus(self):
        case = REPORTED_CASES["cfo_departure_company_guidance"]
        fact = radar.source_headline_event_fact(case["title"], case["body"])
        for term in ("인스메드", "CFO", "10월 30일", "2026년 연간", "유지", "후임"):
            self.assertIn(term, fact)
        self.assertNotIn("198.15%", fact)
        self.assertNotIn("18억800만", fact)

    def test_buyback_end_retains_horizon_and_upcoming_earnings_date(self):
        case = REPORTED_CASES["buyback_ending_not_prior_week_flow"]
        fact = radar.source_headline_event_fact(case["title"], case["body"])
        for term in ("삼성전자", "이달 중순", "종료 예정", "8일", "3분기 잠정실적"):
            self.assertIn(term, fact)
        self.assertNotIn("7조3845", fact)
        self.assertNotIn("100조원", fact)

    def test_asset_sale_retains_gross_proceeds_and_authorization_not_spending(self):
        case = REPORTED_CASES["asset_sale_gross_and_buyback_authorization"]
        fact = radar.source_headline_event_fact(case["title"], case["body"])
        for term in ("지오 그룹", "3곳", "9억5000만 달러", "매각 완료", "승인 한도", "12억5000만 달러"):
            self.assertIn(term, fact)
        self.assertNotIn("7억500만", fact)
        self.assertNotIn("매입 완료", fact)

    def test_us_fund_performance_retains_population_period_and_returns(self):
        case = REPORTED_CASES["us_fund_performance_not_domestic_decline"]
        fact = radar.source_headline_event_fact(case["title"], case["body"])
        for term in ("미국 상장", "ARKG", "지난 2일", "3개월", "24.8%", "연초 이후", "83.5%"):
            self.assertIn(term, fact)
        self.assertNotIn("국내", fact)

    def test_single_fund_historical_return_is_not_promoted_by_macro_background(self):
        case = REPORTED_CASES["us_fund_performance_not_domestic_decline"]
        self.assertFalse(eligible(case["title"], case["body"]))

    def test_reported_events_render_complete_with_inline_fx_inside_limit(self):
        now = LIVE_NOW.replace(hour=21)
        candidates = [classify(case, now) for case in REPORTED_CASES.values()]
        snapshot = {"rates": {"USD": {"value": 1420.0, "status": "최근거래", "reference_time_kst": now.isoformat(),
                    "query_time_kst": now.isoformat(), "source": "Test only", "url": "https://example.com/test-fx"}}}
        with patch.object(radar.base, "kst_now", return_value=now), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}), patch.object(radar, "collect_fx_snapshot", return_value=snapshot):
            selected = radar.compact_quality_final_alerts(candidates, 30)
            report = radar.compact_report(selected, {}, {}, now)
            radar.guard_preopen_report(report)
        self.assertEqual({item["link"] for item in selected}, {case["url"] for case in REPORTED_CASES.values() if case["expected_keep"]})
        for item in selected:
            self.assertFalse(radar.source_core_fact_errors(item))
            self.assertTrue(radar.core_sentence_is_complete(item["telegram_core_fact"]))
            self.assertLessEqual(len(item["telegram_core_fact"]), radar.GAMEJOA_CORE_MAX_CHARS)
            self.assertIn(item["link"], report)
        self.assertIn("(약", report)
        self.assertIn("9억5000만 달러(약 1조3,490억원)", report)
        self.assertIn("12억5000만 달러(약 1조7,750억원)", report)
        self.assertFalse(generated_guard.duplicate_event_errors(selected, radar))

    def test_small_trillion_conversion_does_not_round_away_material_amount(self):
        self.assertEqual(radar.format_krw_amount(1_349_000_000_000), "1조3,490억원")
        self.assertEqual(radar.format_krw_amount(1_775_000_000_000), "1조7,750억원")
        self.assertEqual(radar.format_krw_amount(99_999_990_000_000), "100조원")

    def test_very_large_conversion_retains_requested_whole_trillion_rounding(self):
        self.assertEqual(radar.format_krw_amount(1_388_850_000_000_000), "1,389조원")
        self.assertEqual(radar.format_krw_amount(2_485_600_000_000_000), "2,486조원")

    def test_real_runtime_report_is_replayed_with_its_three_original_bodies(self):
        self.assertEqual(len(RUNTIME_CASES), 3)
        for case in RUNTIME_CASES.values():
            candidate = classify(case, LIVE_NOW.replace(hour=20))
            with patch.object(radar.base, "kst_now", return_value=LIVE_NOW.replace(hour=20)):
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
            with self.subTest(case=case["id"]):
                self.assertEqual(len(selected), 1)
                self.assertFalse(radar.source_core_fact_errors(selected[0]))

    def test_quarter_volume_retains_issuer_units_delivery_basis_and_growth(self):
        case = RUNTIME_CASES["quarter_delivery_volume"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW.replace(hour=20)))
        for term in ("니우 테크놀러지스", "2026년 3분기", "출고 기준", "53만7457대", "15.4%", "4만7051대", "226.3%"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_single_quarter_cannot_be_replaced_by_year_to_date(self):
        self.assertFalse(materiality.period_matches("3분기 판매 54만대", "1~3분기 누적 판매량은 123만대로 증가했다."))

    def test_volume_growth_percentage_without_absolute_units_is_preserved(self):
        self.assertTrue(eligible("아이폰 리뷰…분기 판매량 12% 증가", "아이폰의 분기 판매량이 12% 증가했다고 회사가 밝혔다."))

    def test_primary_quarter_with_explicit_cumulative_context_is_preserved(self):
        self.assertTrue(materiality.period_matches("3분기 판매 54만대", "3분기 판매량은 54만대다. 1~3분기 누적 판매량은 123만대다."))

    def test_odd_lot_core_retains_lot_exception_and_pending_stage(self):
        case = RUNTIME_CASES["odd_lot_trading_rule"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW.replace(hour=20)))
        for term in ("금융위", "단일종목 레버리지 ETF", "20주 미만 단주", "시간외 종가매매", "검토 중", "내달", "예정"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertNotIn("발행가격", item["telegram_core_fact"])
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_odd_lot_quantity_is_source_bound_not_hardcoded(self):
        case = RUNTIME_CASES["odd_lot_trading_rule"]
        fact = radar.source_headline_event_fact(case["title"].replace("20주", "10주"), case["body"].replace("20주", "10주"))
        self.assertIn("10주 미만 단주", fact)
        self.assertNotIn("20주", fact)

    def test_final_remote_foreground_report_is_replayed_with_source_bodies(self):
        self.assertEqual(len(FOREGROUND_CASES), 4)
        for case in FOREGROUND_CASES.values():
            candidate = classify(case, LIVE_NOW)
            with patch.object(radar.base, "kst_now", return_value=LIVE_NOW):
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
            with self.subTest(case=case["id"]):
                self.assertEqual(bool(selected), case["expected_keep"])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]["telegram_core_fact"]))

    def test_standard_core_names_the_issuer_code_and_scope(self):
        case = FOREGROUND_CASES["photonics_standard"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW))
        for term in ("제덱", "JESD264", "실리콘 포토닉스", "발표했다", "구성요소 검증", "제조 공정"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_foreground_compact_render_retains_three_source_events_only(self):
        candidates = [value for case in FOREGROUND_CASES.values() if (value := classify(case, LIVE_NOW))]
        with patch.object(radar.base, "kst_now", return_value=LIVE_NOW), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}), patch.object(radar, "collect_fx_snapshot", return_value={"rates": {}}):
            selected = radar.compact_quality_final_alerts(candidates, 30)
            report = radar.compact_report(selected, {}, {}, LIVE_NOW)
            radar.guard_preopen_report(report)
        self.assertEqual(len(selected), 3)
        self.assertFalse(generated_guard.duplicate_event_errors(selected, radar))
        for item in selected:
            self.assertFalse(radar.source_core_fact_errors(item))
            self.assertIn(item["link"], report)
            self.assertTrue(radar.core_sentence_is_complete(item["telegram_core_fact"]))

    def test_capacity_is_not_employment_macro_data(self):
        audit = materiality.assess("고용량 데이터를 처리하는 AI 데이터센터", "고용량 데이터를 처리하는 AI 데이터센터 산업의 수요가 증가하고 있다.")
        self.assertNotIn("rates_fx_or_macro", {e["kind"] for e in audit["evidence"]})
        self.assertNotEqual(materiality.focus_kind("고용량 데이터 처리 기술"), "macro_release")

    def test_real_employment_data_is_preserved(self):
        audit = materiality.assess("미국 고용 증가 둔화", "미국 고용은 10만명 증가하며 예상치를 밑돌았다.")
        self.assertIn("rates_fx_or_macro", {e["kind"] for e in audit["evidence"]})

    def test_import_share_retains_cumulative_period_and_decimal_change(self):
        case = FOREGROUND_CASES["energy_import_mix"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW))
        for term in ("올해 1~8월", "국내 원유 도입 비중", "사우디산 29.90%", "전월 누적 30.91%", "1.01%p"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_foreign_flow_keeps_issuers_period_and_separate_amounts(self):
        case = FOREGROUND_CASES["foreign_issuer_weekly_flow"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW))
        for term in ("9월28일~10월2일", "외국인", "SK하이닉스 4조3691억원", "삼성전자 3조2174억원", "순매도"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertNotIn("기관", item["telegram_core_fact"])
        self.assertNotIn("9조", item["telegram_core_fact"])
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_institutional_flow_never_uses_foreign_investor_amount(self):
        case = FOREGROUND_CASES["foreign_issuer_weekly_flow"]
        fact = radar.source_headline_event_fact("기관, 삼성전자·SK하이닉스 순매도", case["body"])
        self.assertIn("삼성전자 8445억원", fact)
        self.assertIn("SK하이닉스 4681억원", fact)
        self.assertNotIn("4조3691억원", fact)

    def test_actor_trade_reversal_is_not_rewritten_in_the_opposite_direction(self):
        body = "지난주(9월28일~10월2일) 수급을 집계했다.\n외국인은 삼성전자(-3조2174억원)를 순매도했다."
        self.assertFalse(radar.source_headline_event_fact("외국인, 삼성전자 순매수", body))

    def test_routine_foreign_stock_rank_is_not_a_market_catalyst(self):
        case = FOREGROUND_CASES["retail_foreign_rank"]
        audit = materiality.assess(case["title"], case["body"])
        self.assertFalse(audit["equity_publication"]["eligible"])
        self.assertEqual(audit["equity_publication"]["reason"], "routine_retail_foreign_stock_ranking_not_market_catalyst")

    def test_foreign_rank_article_with_a_new_source_contract_is_preserved(self):
        title = "테슬라 순매수 1위[서학픽]…신규 공급 계약 체결"
        audit = materiality.assess(title, "테슬라는 데이터센터용 반도체 공급 계약을 체결했다고 발표했다.")
        self.assertTrue(audit["equity_publication"]["eligible"])

    def test_remote_generated_report_is_replayed_with_source_bodies(self):
        self.assertEqual(len(LIVE_CASES), 6)
        for case in LIVE_CASES.values():
            candidate = classify(case, LIVE_NOW)
            with patch.object(radar.base, "kst_now", return_value=LIVE_NOW):
                selected = radar.quality_display_alerts([candidate], 30) if candidate else []
            with self.subTest(case=case["id"]):
                self.assertEqual(bool(selected), case["expected_keep"])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]["telegram_core_fact"]))

    def test_acquisition_talks_never_become_a_confirmed_purchase(self):
        case = LIVE_CASES["acquisition_talks"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW))
        for term in ("슈나이더 일렉트릭", "PTC", "200억달러", "논의 중", "보도됐다"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertIn("acquisition_negotiation_reported_as_confirmed", radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_acquisition_summary_is_bound_to_other_source_parties_and_amount(self):
        title = "브로드컴, 소프트웨어 기업 인수 협상"
        body = "브로드컴은 XYZ를 약 50억달러에 인수한다. 로이터는 브로드컴이 XYZ를 인수하는 방안을 논의 중이라고 보도했다."
        fact = radar.acquisition_negotiation_fact(title, body)
        for term in ("브로드컴", "XYZ", "50억달러", "논의 중"):
            self.assertIn(term, fact)
        self.assertNotIn("PTC", fact)

    def test_completed_transaction_is_not_downgraded_to_earlier_talks(self):
        self.assertFalse(radar.acquisition_negotiation_fact(
            "브로드컴, XYZ 인수 완료", "로이터는 브로드컴이 XYZ를 인수하는 방안을 논의 중이라고 보도했다. 브로드컴은 XYZ 인수를 완료했다고 발표했다.",
        ))

    def test_earnings_core_uses_the_headline_metric_and_retains_forecast(self):
        case = LIVE_CASES["earnings_consensus"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW))
        for term in ("에프앤가이드", "3분기", "영업이익 예상", "108조1312억원", "8일", "예정"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_etf_core_names_the_launch_and_date_not_a_general_trend(self):
        case = LIVE_CASES["named_etf_launch"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW))
        for term in ("KB자산운용", "20일", "RISE 반도체소부장액티브 ETF", "상장", "예정"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertFalse(eligible(case["title"], case["old_core"]))

    def test_asian_market_core_retains_probability_change_and_index_close(self):
        case = LIVE_CASES["asian_market_response"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW))
        for term in ("CME 페드워치", "64%", "20% 미만", "닛케이225", "2.40%", "상승 마감"):
            self.assertIn(term, item["telegram_core_fact"])
        self.assertTrue(radar.source_core_fact_errors({**item, "telegram_core_fact": case["old_core"]}))

    def test_partial_sovereign_issuance_article_cannot_use_fx_background(self):
        case = LIVE_CASES["partial_sovereign_issuance"]
        self.assertFalse(eligible(case["title"], radar.article_summary_body(case["body"])))
        self.assertFalse(materiality.core_focus_aligned(case["title"], case["old_core"]))

    def test_actual_new_bank_rate_action_remains_eligible(self):
        self.assertTrue(eligible("은행 주담대 금리 더 오르나[금리 쇼크]", "은행은 주담대 금리를 0.2%포인트 인상했다고 발표했다."))

    def test_all_ten_originals_are_bound_and_hashed(self):
        self.assertEqual(FIXTURE["original_count"], 10)
        self.assertEqual(len(CASES), 10)
        self.assertEqual(len({case["url"] for case in CASES.values()}), 10)
        groups = FIXTURE["event_groups"]
        self.assertEqual(len(groups), FIXTURE["unique_event_count"])
        self.assertEqual(sorted(name for group in groups.values() for name in group), sorted(CASES))
        self.assertEqual(set(groups["amd_visit"]), {"amd_hankyung", "amd_chosun", "amd_yonhap"})
        for case in CASES.values():
            with self.subTest(case=case["id"]):
                self.assertEqual(hashlib.sha256(case["body"].encode("utf-8")).hexdigest(), case["source_body_sha256"])
                self.assertRegex(case["response_sha256"], r"^[a-f0-9]{64}$")

    def test_production_replay_selects_only_two_incremental_actions(self):
        for row in replay():
            with self.subTest(case=row["id"]):
                self.assertEqual(row["selected"], row["expected_keep"])
                self.assertFalse(row["core_errors"])

    def test_radar_does_not_fill_a_large_limit_with_weak_news(self):
        candidates = [value for case in CASES.values() if (value := classify(case))]
        with patch.object(radar.base, "kst_now", return_value=NOW):
            selected = radar.quality_display_alerts(candidates, 30)
        self.assertEqual({item["link"] for item in selected}, {CASES[name]["url"] for name in ("housing", "cyber_regulator")})

    def test_actual_compact_render_has_complete_source_bound_cores_and_links(self):
        candidates = [value for case in CASES.values() if (value := classify(case))]
        with patch.object(radar.base, "kst_now", return_value=NOW), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}), patch.object(radar, "collect_fx_snapshot", return_value={"rates": {}}):
            selected = radar.compact_quality_final_alerts(candidates, 7)
            report = radar.compact_report(selected, {}, {}, NOW)
            radar.guard_preopen_report(report)
        self.assertEqual(len(selected), 2)
        self.assertFalse(generated_guard.duplicate_event_errors(selected, radar))
        for item in selected:
            self.assertTrue(radar.core_sentence_is_complete(item["telegram_core_fact"]))
            self.assertLessEqual(len(item["telegram_core_fact"]), radar.GAMEJOA_CORE_MAX_CHARS)
            self.assertIn(item["link"], report)
        self.assertNotIn("투자 포인트:", report)
        self.assertNotIn("[상 |", report)

    def test_housing_core_is_instruction_not_house_price_background(self):
        row = next(row for row in replay() if row["id"] == "housing")
        self.assertIn("LH", row["core"])
        self.assertIn("미분양", row["core"])
        self.assertIn("매수확약", row["core"])
        self.assertIn("지시했다고", row["core"])
        self.assertNotIn("매입했다", row["core"])
        self.assertNotIn("원인", row["core"])

    def test_network_policy_core_retains_schedule_scope_and_maximum(self):
        row = next(row for row in replay() if row["id"] == "cyber_regulator")
        for fact in ("금융위", "7일", "보안 목적", "49개사에서 75개사", "10개사에서 최대 15개사", "예정"):
            self.assertIn(fact, row["core"])
        self.assertNotIn("유출", row["core"])

    def test_visit_speculation_is_not_a_contact_milestone(self):
        for name in ("amd_hankyung", "amd_chosun", "amd_yonhap"):
            case = CASES[name]
            self.assertFalse(eligible(case["title"], radar.article_summary_body(case["body"])))

    def test_other_ceo_visit_speculation_is_not_a_business_negotiation(self):
        self.assertFalse(eligible("브로드컴 CEO 방한…AI 협력 넓힐까", "업계에서는 브로드컴 CEO가 국내 반도체 기업과 공급 협력을 논의할 가능성이 있다고 보고 있다."))

    def test_unscoped_housing_rhetoric_is_not_a_supply_decision(self):
        self.assertFalse(eligible("대통령, 부동산 공급 확대 강조", "대통령은 주택 공급 부족이 가격 불안의 원인이라고 분석했다. 그는 공급을 늘려야 한다고 강조했다."))

    def test_network_policy_core_cannot_use_prior_breach_counts(self):
        candidate = classify(CASES["cyber_regulator"])
        normalized = radar.normalize_alert_for_output(candidate)
        normalized["telegram_core_fact"] = "신한은행 고객 2만5000명의 정보가 유출됐으며 하나은행에서도 89명의 정보가 빠져나갔다."
        self.assertTrue(radar.source_core_fact_errors(normalized))

    def test_incident_headline_is_not_replaced_by_background_network_policy(self):
        title = "신한은행 고객정보 유출…망분리 완화에도 해킹 피해"
        self.assertEqual(materiality.focus_kind(title), "cyber_incident")

    def test_other_concrete_housing_policy_is_not_forced_into_lh_supply(self):
        title = "대통령, 부동산 취득세율 인하 정책 발표"
        body = "정부는 부동산 취득세율을 3%에서 2%로 인하하는 개정안을 발표했다."
        self.assertNotEqual(materiality.focus_kind(title), "housing_supply_policy")
        self.assertTrue(eligible(title, body))

    def test_future_meeting_interest_is_not_actual_supply_execution(self):
        self.assertFalse(eligible("AMD CEO 방한…반도체 협력 회동 주목", "AMD CEO가 국내 반도체 기업과 공급 협력을 논의할지 주목된다."))

    def test_named_current_supply_negotiations_survive(self):
        self.assertTrue(eligible("AMD·삼성전자, 데이터센터 반도체 협상", "AMD와 삼성전자는 2027년 데이터센터용 반도체 공급과 공동개발 협상을 진행 중이라고 밝혔다."))

    def test_real_agreement_survives_visit_context(self):
        self.assertTrue(eligible("리사 수 방한…AMD·삼성전자 공급 계약 체결", CONTRACT_BODY))

    def test_new_ipo_application_survives(self):
        self.assertTrue(eligible("솔리다임, 나스닥 상장 신청", "솔리다임은 미국 나스닥 상장을 위한 등록 서류를 제출하고 기업공개를 추진한다고 발표했다."))

    def test_column_with_a_new_sourced_decision_survives(self):
        self.assertTrue(eligible("[기자24시] 솔리다임 상장…새 투자 결정", "솔리다임은 생산시설 설비투자 예산 500억원을 확정했다고 공시했다."))

    def test_consumer_article_with_new_earnings_guidance_survives(self):
        self.assertTrue(eligible("애플, 신제품 출시…분기 가이던스 상향", "애플은 분기 매출 가이던스를 10% 상향했다고 발표했다."))

    def test_training_article_with_committed_new_budget_survives(self):
        self.assertTrue(eligible("정부, 반도체 인력양성 예산 확정", "정부는 반도체 인력양성 보조금 예산 500억원을 확정하고 신규 지원금을 배정했다."))

    def test_robot_strategy_with_a_new_order_survives(self):
        self.assertTrue(eligible("中전기차 공장은 로봇 실험장…공급 계약 체결", "BYD는 자동차 공장용 휴머노이드 200대 공급 계약을 체결했다고 발표했다."))

    def test_source_fact_identity_ignores_publisher_typography(self):
        first = alert()
        second = alert("삼성·AMD, 데이터센터 반도체 공동개발 계약", CONTRACT_BODY.replace("인공지능(AI)", "AI").replace("공급 계약", "공급계약"), "https://www.mk.co.kr/news/business/9999001")
        self.assertTrue(materiality.verified_source_fact_identity(first))
        self.assertEqual(materiality.verified_source_fact_identity(first), materiality.verified_source_fact_identity(second))

    def test_unverified_body_never_gets_a_fact_identity(self):
        first = alert()
        first["body_verified"] = False
        self.assertEqual(materiality.verified_source_fact_identity(first), "")

    def test_changed_quantity_is_a_new_fact(self):
        self.assertNotEqual(materiality.verified_source_fact_identity(alert()), materiality.verified_source_fact_identity(alert(body=CONTRACT_BODY.replace("100억원", "200억원"))))

    def test_changed_counterparty_is_a_new_fact(self):
        self.assertNotEqual(materiality.verified_source_fact_identity(alert()), materiality.verified_source_fact_identity(alert(body=CONTRACT_BODY.replace("삼성전자", "SK하이닉스"))))

    def test_changed_period_is_a_new_fact(self):
        self.assertNotEqual(materiality.verified_source_fact_identity(alert()), materiality.verified_source_fact_identity(alert(body=CONTRACT_BODY.replace("2027년", "2028년"))))

    def test_negotiation_and_signed_contract_are_distinct(self):
        unsigned = CONTRACT_BODY.replace("체결했다고", "협상 중이라고")
        self.assertNotEqual(materiality.verified_source_fact_identity(alert()), materiality.verified_source_fact_identity(alert(body=unsigned)))

    def test_later_same_kind_quantity_changes_identity(self):
        case = CASES["cyber_regulator"]
        first = alert(case["title"], case["body"], case["url"])
        second = alert(case["title"], case["body"].replace("최대 15개사", "최대 20개사"), case["url"])
        self.assertNotEqual(materiality.verified_source_fact_identity(first), materiality.verified_source_fact_identity(second))

    def test_additional_material_fact_changes_identity(self):
        first = alert()
        second = alert(body=CONTRACT_BODY + ADDITIONAL_FACT)
        self.assertNotEqual(materiality.verified_source_fact_identity(first), materiality.verified_source_fact_identity(second))

    def test_related_news_cannot_invent_a_new_event_identity(self):
        first = alert()
        footer = alert(body=CONTRACT_BODY + "\n관련 뉴스\n" + ADDITIONAL_FACT)
        self.assertEqual(materiality.verified_source_fact_identity(first), materiality.verified_source_fact_identity(footer))
        self.assertEqual(materiality.verified_source_fact_keys(first), materiality.verified_source_fact_keys(footer))

    def test_shorter_wire_copy_does_not_repeat_previously_sent_facts(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([alert(body=CONTRACT_BODY + ADDITIONAL_FACT)], NOW)
            shorter = alert("AMD·삼성, AI 칩 공급계약 발표", CONTRACT_BODY, "https://www.mk.co.kr/news/business/9999001")
            fresh, skipped = telegram.filter_previously_seen_alerts([shorter], NOW, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)

    def test_additional_fact_is_not_suppressed_by_shared_primary_fact(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([alert()], NOW)
            followup = alert(body=CONTRACT_BODY + ADDITIONAL_FACT)
            fresh, skipped = telegram.filter_previously_seen_alerts([followup], NOW, "live")
            self.assertEqual(len(fresh), 1)
            self.assertFalse(skipped)

    def test_legacy_exact_url_receipt_still_protects_existing_send(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"):
            old = alert()
            key = "link:" + telegram.digest_seen(old["link"])
            telegram.SEEN_PATH.write_text(json.dumps({"seen": {key: {"title": old["news"], "link": old["link"], "first_seen_kst": NOW.isoformat(), "lanes": {"live": NOW.isoformat()}}}}), encoding="utf-8")
            fresh, skipped = telegram.filter_previously_seen_alerts([old], NOW, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)

    def test_actual_legacy_fact_receipt_blocks_tracking_url_repeat(self):
        case = RUNTIME_CASES["foreign_issuer_weekly_flow"]
        receipt = RUNTIME_FIXTURE["previous_foreign_flow_receipt"]
        item = radar.normalize_alert_for_output(classify(case, LIVE_NOW.replace(hour=20)))
        self.assertNotEqual(materiality.verified_source_fact_identity(item), receipt["source_fact_identity"])
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"):
            key = "link:" + telegram.digest_seen(receipt["link"])
            telegram.SEEN_PATH.write_text(json.dumps({"seen": {key: receipt}}), encoding="utf-8")
            before = telegram.SEEN_PATH.read_bytes()
            fresh, skipped = telegram.filter_previously_seen_alerts([item], LIVE_NOW.replace(hour=20), "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            self.assertEqual(before, telegram.SEEN_PATH.read_bytes())

    def test_known_tracking_url_normalization_preserves_article_parameters(self):
        self.assertEqual(telegram.canonical_article_url("https://www.etoday.co.kr/news/view/2632237?trc=main_list_pick"),
                         "https://www.etoday.co.kr/news/view/2632237")
        self.assertNotEqual(telegram.canonical_article_url("https://www.edaily.co.kr/News/Read?newsId=100&mediaCodeNo=257"),
                            telegram.canonical_article_url("https://www.edaily.co.kr/News/Read?newsId=200&mediaCodeNo=257"))
        self.assertIn("trc=article_id", telegram.canonical_article_url("https://example.com/news?trc=article_id"))

    def test_legacy_unknown_revision_is_not_republished_as_proven_new(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"):
            old = alert()
            key = "link:" + telegram.digest_seen(old["link"])
            receipt = {"title": old["news"], "link": old["link"], "first_seen_kst": NOW.isoformat(),
                       "lanes": {"live": NOW.isoformat()}, "source_fact_identity": "source_facts:v1:old-rule"}
            telegram.SEEN_PATH.write_text(json.dumps({"seen": {key: receipt}}), encoding="utf-8")
            fresh, _ = telegram.filter_previously_seen_alerts([alert(body=CONTRACT_BODY + ADDITIONAL_FACT)], NOW, "live")
            self.assertFalse(fresh)

    def test_body_receipt_is_recorded_and_survives_fact_rule_upgrade(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            first = alert()
            telegram.record_seen_alerts([first], NOW)
            state = telegram.load_seen_state()
            state["seen"] = {key: {**value, "source_fact_identity": "source_facts:v1:old-rule", "source_fact_keys": []}
                             for key, value in state["seen"].items() if key.startswith("link:")}
            for value in state["seen"].values():
                self.assertEqual(value["source_body_digest"], materiality.verified_source_body_digest(first))
            telegram.SEEN_PATH.write_text(json.dumps(state), encoding="utf-8")
            repeat = {**first, "link": first["link"] + "?trc=main_list_pick"}
            fresh, skipped = telegram.filter_previously_seen_alerts([repeat], NOW, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)

    def test_legacy_fact_receipt_does_not_hide_new_terms_on_a_new_source_url(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"):
            old = alert()
            key = "link:" + telegram.digest_seen(old["link"])
            receipt = {"title": old["news"], "link": old["link"], "first_seen_kst": NOW.isoformat(),
                       "lanes": {"live": NOW.isoformat()}, "source_fact_identity": "source_facts:v1:old-rule"}
            telegram.SEEN_PATH.write_text(json.dumps({"seen": {key: receipt}}), encoding="utf-8")
            followup = alert(body=CONTRACT_BODY.replace("100억원", "200억원"), url=old["link"] + "new")
            fresh, skipped = telegram.filter_previously_seen_alerts([followup], NOW, "live")
            self.assertEqual(len(fresh), 1)
            self.assertFalse(skipped)

    def test_body_receipt_does_not_hide_a_sourced_revision(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([alert()], NOW)
            for body in (CONTRACT_BODY.replace("100억원", "200억원"), CONTRACT_BODY.replace("2027년", "2028년"),
                         CONTRACT_BODY.replace("삼성전자", "SK하이닉스"), CONTRACT_BODY + ADDITIONAL_FACT):
                with self.subTest(body=body):
                    fresh, skipped = telegram.filter_previously_seen_alerts([alert(body=body)], NOW, "live")
                    self.assertEqual(len(fresh), 1)
                    self.assertFalse(skipped)

    def test_body_digest_ignores_rotating_related_news(self):
        first = alert()
        footer = alert(body=CONTRACT_BODY + "\n관련 뉴스\n" + ADDITIONAL_FACT)
        self.assertEqual(materiality.verified_source_body_digest(first), materiality.verified_source_body_digest(footer))

    def test_unverified_body_does_not_create_a_body_receipt(self):
        self.assertFalse(materiality.verified_source_body_digest({**alert(), "body_verified": False}))

    def test_fact_aliases_survive_seen_state_reload(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            telegram.record_seen_alerts([alert()], NOW)
            state = telegram.load_seen_state()
            state["seen"] = {key: value for key, value in state["seen"].items() if key.startswith("link:")}
            telegram.SEEN_PATH.write_text(json.dumps(state), encoding="utf-8")
            repeat = alert("삼성·AMD, AI 반도체 공동개발 계약", CONTRACT_BODY, "https://www.mk.co.kr/news/business/9999001")
            fresh, skipped = telegram.filter_previously_seen_alerts([repeat], NOW, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)

    def test_generated_report_guard_also_rejects_shorter_duplicate(self):
        errors = generated_guard.duplicate_event_errors([alert(body=CONTRACT_BODY + ADDITIONAL_FACT), alert()], radar)
        self.assertEqual(len(errors), 1)

    def test_duplicate_across_runs_suppresses_cross_lane_but_preserves_followup(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, "SEEN_PATH", Path(folder) / "seen.json"), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            first = alert()
            telegram.record_seen_alerts([first], NOW)
            second = alert("삼성·AMD, 반도체 공동개발 공급계약", CONTRACT_BODY.replace("인공지능(AI)", "AI"), "https://www.mk.co.kr/news/business/9999001")
            fresh, skipped = telegram.filter_previously_seen_alerts([second], NOW, "live")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            changed = alert(body=CONTRACT_BODY.replace("100억원", "200억원"))
            fresh, skipped = telegram.filter_previously_seen_alerts([changed], NOW, "live")
            self.assertEqual(len(fresh), 1)
            self.assertFalse(skipped)
            fresh, skipped = telegram.filter_previously_seen_alerts([second], NOW, "preopen")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
            fresh, skipped = telegram.filter_previously_seen_alerts([changed], NOW, "preopen")
            self.assertEqual(len(fresh), 1)
            self.assertFalse(skipped)
            with patch.dict(os.environ, {"RADAR_RUN_MODE": "preopen"}):
                telegram.record_seen_alerts(fresh, NOW)
            fresh, skipped = telegram.filter_previously_seen_alerts([changed], NOW, "preopen")
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)

    def test_syndicated_long_summaries_deduplicate_on_shared_specific_headline_claim(self):
        first = alert(
            '젠슨황 "2029년 메모리 공급과잉 없다"…中 CXMT엔 "열린 마음"',
            'CNBC 인터뷰에서 젠슨 황은 2029년 메모리 공급과잉 가능성을 일축했다. 중국 CXMT와의 거래 가능성도 언급했다.',
            'https://www.inews24.com/view/2018266',
        )
        repeat = alert(
            '젠슨황 "2029년 메모리 공급과잉 없다…메모리는 다다익선" | 연합뉴스',
            '젠슨 황 엔비디아 CEO가 일각에서 제기된 2029년 메모리 공급과잉 우려를 일축했다.',
            'https://www.yna.co.kr/view/AKR20261023004200091',
        )
        self.assertTrue(materiality.same_headline_event(
            first['source_title'], repeat['source_title'],
            first['telegram_core_fact'], repeat['telegram_core_fact'],
        ))
        with tempfile.TemporaryDirectory() as folder, patch.object(
            telegram, 'SEEN_PATH', Path(folder) / 'seen.json'
        ), patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            telegram.record_seen_alerts([first], NOW)
            fresh, skipped = telegram.filter_previously_seen_alerts([repeat], NOW + dt.timedelta(hours=7), 'live')
        self.assertFalse(fresh)
        self.assertEqual(len(skipped), 1)

    def test_off_window_preopen_report_is_labeled_as_validation_not_0630_digest(self):
        now = dt.datetime(2026, 10, 8, 15, 25, tzinfo=NOW.tzinfo)
        with patch.dict(os.environ, {"RADAR_RUN_MODE": "preopen"}), \
                patch.object(radar, "collect_fx_snapshot", return_value={"rates": {}}):
            report = radar.compact_report([], {}, {}, now)
            self.assertFalse(radar.preopen_clock_window_open(now))
            self.assertTrue(report.startswith("🧪 GAMEJOA 뉴스 레이더 검증용 · 2026년 10월 08일 · 조회 15:25"))
            self.assertNotIn("06:30", report.splitlines()[0])
            radar.guard_preopen_report(report)

            in_window = now.replace(hour=6, minute=30)
            digest = radar.compact_report([], {}, {}, in_window)
            self.assertTrue(digest.startswith("📰 GAMEJOA 장전 핵심 뉴스 레이더 · 2026년 10월 08일 · 06:30"))
            radar.guard_preopen_report(digest)

    def delivery_scope_alert(self, key):
        case = DELIVERY_SCOPE_CASES[key]
        return {**alert(case['title'], case['body'], case['url']), 'published': case['published'],
                'telegram_core_fact': case['old_core']}

    def test_last_version82_receipt_all_seven_original_bodies(self):
        now = dt.datetime(2026, 10, 6, 11, tzinfo=NOW.tzinfo)
        for case in DELIVERY_SCOPE_CASES.values():
            with self.subTest(case=case['id']):
                self.assertEqual(hashlib.sha256(case['body'].encode()).hexdigest(), case['full_body_sha256'])
                candidate = classify(case, now)
                with patch.object(radar.base, 'kst_now', return_value=now):
                    selected = radar.quality_display_alerts([candidate], 30) if candidate else []
                self.assertEqual(bool(selected), case['expected_keep'])
                if selected:
                    self.assertFalse(radar.source_core_fact_errors(selected[0]))
                    self.assertTrue(radar.core_sentence_is_complete(selected[0]['telegram_core_fact']))

    def test_model_delivery_is_one_event_across_publishers_and_runs(self):
        first = self.delivery_scope_alert('cockpit_delivery_newsis')
        second = self.delivery_scope_alert('cockpit_delivery_etoday')
        identity = materiality.source_event_identity(first)
        self.assertTrue(identity.startswith('source_event:v2:commercial_delivery:'))
        self.assertEqual(identity, materiality.source_event_identity(second))
        now = dt.datetime(2026, 10, 6, 11, tzinfo=NOW.tzinfo)
        with patch.object(radar.base, 'kst_now', return_value=now):
            selected = radar.quality_display_alerts([first, second], 30)
        self.assertEqual(len(selected), 1)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'):
            telegram.record_seen_alerts([first], now)
            fresh, skipped = telegram.filter_previously_seen_alerts([second], now, 'live')
        self.assertFalse(fresh)
        self.assertEqual(len(skipped), 1)

    def test_changed_model_customer_product_or_date_is_new_delivery(self):
        first = self.delivery_scope_alert('cockpit_delivery_newsis')
        identity = materiality.source_event_identity(first)
        for old, new in (('르노그룹', 'OTHER그룹'), ('뉴 트래픽 이테크 일렉트릭', '다른 신차 모델'),
                         ('통합 콕핏 솔루션', '차량 통신 솔루션')):
            changed = {**first, 'source_title': first['source_title'].replace(old, new),
                       'source_body': first['source_body'].replace(old, new)}
            self.assertNotEqual(identity, materiality.source_event_identity(changed))
        changed = {**first, 'source_body': first['source_body'].replace('6일 밝혔다', '7일 밝혔다'),
                   'published': '2026-10-07T10:00+09:00'}
        self.assertNotEqual(identity, materiality.source_event_identity(changed))

    def test_marketing_contract_retains_new_period_maximum_and_forecast(self):
        item = self.delivery_scope_alert('marketing_contract_new_maximum_volume')
        core = radar.verified_alert_core(item, item['source_title'])
        for value in ('이녹스리튬', '트라피구라', '2029년', '마케팅 계약', '최대 3만톤', '전망된다'):
            self.assertIn(value, core)
        self.assertNotIn('700톤', core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        for old, new in (('2029년', '2030년'), ('3만톤', '5만톤'), ('전망된다', '확정됐다')):
            self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace(old, new)}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_marketing_contract_is_derived_from_changed_source_not_template(self):
        item = self.delivery_scope_alert('marketing_contract_new_maximum_volume')
        body = item['source_body'].replace('이녹스리튬', 'OTHER리튬').replace('트라피구라', 'OTHER무역').replace('2029년', '2031년').replace('3만톤', '4만톤')
        title = item['source_title'].replace('이녹스리튬', 'OTHER리튬').replace('2029년', '2031년')
        core = radar.source_headline_event_fact(title, body)
        for value in ('OTHER리튬', 'OTHER무역', '2031년', '4만톤'):
            self.assertIn(value, core)
        self.assertNotIn('트라피구라', core)

    def test_airline_summary_preserves_effective_day_routes_and_frequencies(self):
        item = self.delivery_scope_alert('airline_winter_frequency')
        core = radar.verified_alert_core(item, item['source_title'])
        for value in ('제주항공', '25일부터', '부산∼상하이', '주 4회에서 매일', '인천∼칭다오', '주 7회에서 11회', '인천∼웨이하이', '주 7회에서 10회'):
            self.assertIn(value, core)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': core.replace('25일부터', '26일부터')}))
        self.assertTrue(radar.source_core_fact_errors(item))

    def test_local_delivery_gates_preserve_quantified_orders_and_new_flows(self):
        self.assertTrue(eligible('보안기업, 대학에 100억원 보안 솔루션 공급 계약 체결',
                                 '보안기업은 대학에 100억원 규모의 보안 솔루션을 공급하는 계약을 체결했다고 6일 공시했다.'))
        self.assertTrue(eligible('기계기업, 중고 건설장비 100대 수출 계약 체결',
                                 '기계기업은 베트남 기업과 중고 건설장비 100대 공급 계약을 200억원에 체결했다고 6일 밝혔다.'))
        self.assertTrue(eligible('주간 ETF 자금 순유입 3000억원',
                                 'ETF체크는 지난주 국내 ETF 자금 순유입이 3000억원으로 전주 대비 40% 증가했다고 6일 발표했다.'))

    def test_airline_network_focus_does_not_override_primary_earnings_or_contract(self):
        self.assertEqual(materiality.focus_kind('제주항공, 노선 확대에 3분기 영업이익 300억원'), 'earnings')
        self.assertEqual(materiality.focus_kind('항공기업, 노선 확대 위한 공급 계약 체결'), 'commercial_order')
        self.assertNotEqual(materiality.focus_kind('항공기업, 국제 노선 운항 중단'), 'aviation_network')

    def test_current_quantified_etf_turnover_declines_remain_eligible(self):
        self.assertTrue(eligible('삼성전자·SK하이닉스 레버리지 ETF 거래대금 91% 급감',
                                 '삼성전자와 SK하이닉스 레버리지 ETF 거래대금이 한 달 만에 91% 급감했다고 거래소가 6일 발표했다.'))
        self.assertTrue(eligible('단일종목 레버리지 ETF 거래대금 19조원에서 5000억원',
                                 '단일종목 레버리지 ETF 규제 후 거래대금이 19조원에서 5000억원으로 줄었습니다.'))

    def test_hardware_purchase_requires_quantified_commitment_not_wishlist(self):
        self.assertTrue(eligible('아마존, 엔비디아 GPU 200만개 추가 확보 결정',
                                 'AWS는 AI 수요 대응을 위해 엔비디아 GPU 200만개를 추가 확보하기로 했습니다.'))
        self.assertFalse(eligible('아마존, GPU 확보 필요성 제기',
                                  'AWS는 AI 수요 대응을 위해 GPU 200만개를 확보해야 한다는 의견이 나왔습니다.'))
        self.assertFalse(eligible('기업, GPU 구매 검토',
                                  '기업은 GPU를 추가 구매하기로 했습니다.'))

    def test_foundry_share_and_memory_customer_adoption_are_not_device_catalogs(self):
        self.assertTrue(eligible('TSMC 파운드리 점유율 73%·삼성전자 7%',
                                 '2분기 파운드리 점유율은 TSMC 73%, 삼성전자 7%로 격차가 확대됐습니다.'))
        self.assertTrue(eligible('CXMT LPDDR6 양산·샤오미 스마트폰 첫 탑재',
                                 'CXMT가 LPDDR6을 양산해 샤오미 스마트폰에 처음 탑재했습니다.'))

    def test_thin_discovery_templates_cannot_bypass_verified_source_guard(self):
        import verify_gamejoa_cross_market_coverage_contract as coverage
        groups = (coverage.ATTACHMENT_20260827_ALERT_CASES,
                  coverage.ATTACHMENT_20260827_EVENING_ALERT_CASES,
                  coverage.ATTACHMENT_20260827_30_ALERT_CASES)
        tested = set()
        for cases in groups:
            for title, body, kind, _required, *_publisher in cases:
                if kind not in coverage.SOURCE_EVIDENCE_REQUIRED_CASES:
                    continue
                row = coverage.source_row(title, body, publisher=_publisher[0] if _publisher else 'contract fixture')
                item = radar.build_attachment_verified_event_alert(row, NOW, f'{title} {body}'.lower())
                self.assertIsNotNone(item, kind)
                self.assertEqual(radar.verified_alert_core(item, title), '', kind)
                self.assertTrue(radar.source_core_fact_errors(item), kind)
                tested.add(kind)
        self.assertEqual(tested, coverage.SOURCE_EVIDENCE_REQUIRED_CASES)

    def test_same_run_copies_are_selected_once(self):
        first = classify({"title": "AMD·삼성전자, AI 반도체 공급 계약 체결", "body": CONTRACT_BODY, "published": NOW.isoformat(), "url": "https://www.etnews.com/20261005009901"})
        second = copy.deepcopy(first)
        second.update(news="삼성·AMD, 반도체 공동개발 계약", source_title="삼성·AMD, 반도체 공동개발 계약", original_news="삼성·AMD, 반도체 공동개발 계약", link="https://www.mk.co.kr/news/business/9999001", publisher="매일경제")
        with patch.object(radar.base, "kst_now", return_value=NOW):
            selected = radar.quality_display_alerts([first, second], 30)
        self.assertEqual(len(selected), 1)

    def test_identical_verified_core_blocks_distinct_body_fingerprints(self):
        first = alert()
        second = {**first, "source_body": CONTRACT_BODY + ADDITIONAL_FACT,
                  "source_abstract": CONTRACT_BODY + ADDITIONAL_FACT,
                  "link": "https://www.mk.co.kr/news/business/9999002", "publisher": "매일경제"}
        self.assertNotEqual(materiality.verified_source_body_digest(first),
                            materiality.verified_source_body_digest(second))
        self.assertIn("core:", " ".join(telegram.alert_seen_keys(first)))
        self.assertEqual(len(generated_guard.duplicate_event_errors([first, second], radar)), 1)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'):
            telegram.record_seen_alerts([first], NOW)
            fresh, skipped = telegram.filter_previously_seen_alerts([second], NOW + dt.timedelta(minutes=5), 'live')
        self.assertFalse(fresh)
        self.assertEqual(len(skipped), 1)

    def test_core_receipt_migration_needs_original_seen_body_digest(self):
        proof = json.loads(telegram.VERIFIED_CORE_RECEIPTS_PATH.read_text(encoding='utf-8'))['entries'][0]
        seen = {
            'link': proof['link'], 'title': proof['source_title'],
            'first_seen_kst': '2026-10-07T07:39:19+09:00',
            'source_body_digest': proof['source_body_digest'],
            'lanes': {'live': '2026-10-07T07:39:19+09:00'},
        }
        key = 'core:' + telegram.digest_seen(telegram.base.norm(proof['telegram_core_fact']))
        for original, expected in ((seen, True), ({**seen, 'source_body_digest': '0' * 64}, False),
                                   ({**seen, 'first_seen_kst': '2026-10-06T07:39:19+09:00'}, False)):
            with self.subTest(expected=expected, original=original):
                state = {'seen': {'link:original': dict(original)}}
                telegram.migrate_seen_verified_core_receipts(state)
                self.assertEqual(key in state['seen'], expected)
                if expected:
                    self.assertEqual(state['seen'][key]['core_alias_evidence_message_id'], proof['message_id'])

    def test_opinion_is_not_a_new_market_action(self):
        title = '경영권 인수 넘어 성장자본으로…PEF 순기능 살려야 [김앤장 금융·핀테크·가상자산 인사이트]'
        body = 'PEF는 기업 성장에 기여할 수 있다. 2021년 제도 변화로 성장자본의 역할이 확대됐다.'
        self.assertEqual(materiality.assess(title, body)['reason'], 'professional_opinion_without_new_market_action')
        current_action = '삼성전자는 7일 반도체 장비업체와 100억원 규모의 공급 계약을 체결했다고 공시했다.'
        self.assertNotEqual(materiality.assess('반도체 투자 필요 [칼럼]', current_action)['reason'],
                            'professional_opinion_without_new_market_action')

    def test_ceo_appointment_does_not_become_generic_strategy_summary(self):
        title = "'알렉사 주역' 보스턴다이나믹스 지휘한다 …현대차 피지컬 AI 속도"
        body = ('현대차그룹 산하 보스턴다이나믹스가 아마존의 인공지능(AI) 사업을 이끌어온 '
                '로히트 프라사드를 신임 최고경영자(CEO)로 영입했다. '
                '현대차그룹 제조 현장에 로봇을 적용할 것으로 기대된다.')
        fact = radar.source_headline_event_fact(title, body)
        self.assertIn('로히트 프라사드', fact)
        self.assertIn('신임 CEO로 영입했다', fact)
        candidate = alert(title=title, body=body)
        candidate['telegram_core_fact'] = '현대차그룹 제조 현장에 AI를 도입하는 전략이 중요하다.'
        self.assertIn('headline_actor_population_period_or_standard_mismatch',
                      radar.source_core_fact_errors(candidate))

    def test_foreign_local_indicator_and_household_aid_need_korean_equity_channel(self):
        india = '인도 9월 서비스업 PMI 55.2·1.1P↑'
        pmi_body = '인도 서비스업 구매관리자지수는 9월 55.2를 기록해 전월 54.1에서 상승했다.'
        pakistan = '파키스탄, 저소득층 900만여명에 연료보조금 지급'
        aid_body = '파키스탄 정부는 지난달 저소득층 900만명에게 연료보조금 지급을 승인했다.'
        for title, body in ((india, pmi_body), (pakistan, aid_body)):
            with self.subTest(title=title):
                self.assertEqual(materiality.assess(title, body)['reason'],
                                 'foreign_local_measure_without_korean_equity_channel')
        linked = pmi_body + ' 한국 자동차 부품 수출 주문이 이 지표에 맞춰 증가했다고 발표했다.'
        self.assertNotEqual(materiality.assess(india, linked)['reason'],
                            'foreign_local_measure_without_korean_equity_channel')

    def test_regional_pilot_without_funding_or_orders_is_not_equity_news(self):
        title = '인천시, 글로벌캠퍼스에 피지컬 AI 실증센터 구축'
        bare = '인천시는 AI 실증센터를 구축한다고 밝혔다. 내년 4월까지 시설을 조성할 계획이다.'
        funded = bare + ' 인천시는 관련 인프라 구축을 위해 120억원 규모 사업을 발주했다고 밝혔다.'
        self.assertEqual(materiality.assess(title, bare)['reason'],
                         'regional_pilot_facility_without_material_commitment')
        self.assertNotEqual(materiality.assess(title, funded)['reason'],
                            'regional_pilot_facility_without_material_commitment')

    def test_repaired_market_cores_keep_current_supply_capacity_and_broker_basis(self):
        housing = '국토장관, 연내 신규택지 7.3만 가구 발표'
        housing_body = ('홍지선 국토교통부 장관이 수도권 주택 공급 확대를 위해 공공택지 착공 물량을 '
                        '16만 가구 이상 확충하고 연내 7만3000가구+α 규모의 신규택지 입지를 추가 발표하겠다고 밝혔다.')
        housing_core = radar.source_headline_event_fact(housing, housing_body)
        self.assertIn('7만3000가구+α', housing_core)
        self.assertIn('16만 가구', housing_core)
        self.assertIn('8만2000가구', radar.source_headline_event_fact(
            housing, housing_body.replace('7만3000가구', '8만2000가구')))
        lithium = '포스코홀딩스, 아르헨티나 리튬 2공장 준공'
        lithium_body = ('포스코홀딩스가 아르헨티나 염수리튬 2공장 상공정을 준공했다. '
                        '2공장 상공정은 연간 2만3000톤의 탄산리튬 생산능력을 갖췄다. '
                        '기존 1공장을 포함해 총 4만8000톤까지 상업생산 능력을 확대했다.')
        lithium_core = radar.source_headline_event_fact(lithium, lithium_body)
        for token in ('준공했다', '2만3000톤', '4만8000톤'):
            self.assertIn(token, lithium_core)
        self.assertIn('3만1000톤', radar.source_headline_event_fact(
            lithium, lithium_body.replace('2만3000톤', '3만1000톤')))
        broker = '하나證 “효성중공업, 고마진 매출 이연으로 3분기 실적 하회”'
        broker_body = ('하나증권이 7일 효성중공업(298040)에 대해 고마진 물량의 매출 인식 이연으로 '
                       '단기 실적이 기대치를 하회할 것으로 전망했다. '
                       '유 연구원은 효성중공업의 3분기 매출액이 전년 대비 11.6% 증가한 1조3000억원으로 전망했다. '
                       '영업이익은 전년 대비 34.7% 증가한 2961억원으로 전망했다.')
        broker_core = radar.source_headline_event_fact(broker, broker_body)
        for token in ('하나증권', '매출 인식 이연', '1조3000억원', '2961억원'):
            self.assertIn(token, broker_core)
        self.assertIn('3100억원', radar.source_headline_event_fact(
            broker, broker_body.replace('2961억원', '3100억원')))

    def test_media_award_and_multi_issuer_roundup_are_not_new_orders(self):
        award_title = '한화, AI 에너지 관리 기술 미국 차세대 신기술 선정'
        award_body = ('한화 자회사의 AI 에너지 관리 기술이 미국 경제·경영 혁신 전문 매체 '
                      '패스트 컴퍼니의 차세대 신기술에 선정됐다고 7일 밝혔다.')
        self.assertEqual(materiality.assess(award_title, award_body)['reason'],
                         'media_recognition_without_new_commercial_action')
        funded_award = award_body + ' 한화는 프라임그룹과 150억원 규모 공급 계약을 체결했다고 7일 밝혔다.'
        self.assertNotEqual(materiality.assess(award_title, funded_award)['reason'],
                            'media_recognition_without_new_commercial_action')
        roundup_title = '반도체·전력기기 3종목 목표가 모음 [株토피아]'
        roundup_body = ('오늘 오전 주요 증권사 리포트를 정리해드립니다. '
                        'A증권은 SK하이닉스 목표주가를 유지했다. B증권은 효성중공업 목표주가를 유지했다.')
        self.assertEqual(materiality.assess(roundup_title, roundup_body)['reason'],
                         'multi_issuer_analyst_roundup_without_single_event')
        standalone = '하나증권은 효성중공업 영업이익 전망치를 3000억원으로 상향했다고 밝혔다.'
        self.assertNotEqual(materiality.assess('효성중공업, 이익 전망 상향', standalone)['reason'],
                            'multi_issuer_analyst_roundup_without_single_event')

    def test_delivery_contract_and_foreign_allocation_cores_track_source_values(self):
        delivery_title = '삼미금속, 가스터빈 블레이드 납품 개시'
        delivery_body = ('삼미금속(012210)이 지난해 한화파워(구 PSM)로부터 수주한 '
                         '가스터빈용 블레이드 제품의 본격적인 공급을 시작했다고 7일 밝혔다.')
        delivery_core = radar.source_headline_event_fact(delivery_title, delivery_body)
        self.assertIn('한화파워', delivery_core)
        self.assertIn('본격 공급을 시작', delivery_core)
        self.assertIn('다른파워', radar.source_headline_event_fact(
            delivery_title, delivery_body.replace('한화파워', '다른파워')))
        contract_title = '한성크린텍, 삼성전기 베트남 공장 230억원 초순수 E&P 계약 체결'
        contract_body = ('한성크린텍은 삼성이앤에이와 230억원 규모의 삼성전기 베트남 공장 '
                         '초순수 처리 시스템 설계·조달(E&P) 계약을 체결했다고 밝혔다. '
                         '계약기간은 2027년 6월 30일까지다.')
        contract_core = radar.source_headline_event_fact(contract_title, contract_body)
        for value in ('삼성이앤에이', '삼성전기', '230억원', '2027년 6월 30일'):
            self.assertIn(value, contract_core)
        self.assertIn('250억원', radar.source_headline_event_fact(
            contract_title, contract_body.replace('230억원', '250억원')))
        allocation_title = '블룸버그 AI 투자처는 대만...코스피 위험'
        allocation_body = ('블룸버그에 따르면 대만 자취엔지수는 지난 분기 코스피 수익률을 약 23%포인트 웃돌았다. '
                           '지난달 펀드매니저 87명을 대상으로 실시된 BofA 조사에서 이들 중 40%가 '
                           '대만 주식 비중을 확대하고 있다고 답한 반면, 한국 주식의 경우 25%에 불과했다.')
        allocation_core = radar.source_headline_event_fact(allocation_title, allocation_body)
        for value in ('23%포인트', '40%', '25%'):
            self.assertIn(value, allocation_core)
        self.assertIn('30%포인트', radar.source_headline_event_fact(
            allocation_title, allocation_body.replace('23%포인트', '30%포인트')))

    def test_reported_oil_shipments_are_not_replaced_by_diplomatic_quote(self):
        title = '우크라 "한국이 러시아에 석유 공급" 저격'
        body = ('우크라이나 대통령실 제재정 담당 보좌관은 한국의 제재 정책과 극명한 대조를 이룬다고 비판했다. '
                '가디언은 항만 기록과 선박 추적 데이터를 분석한 결과 지난 7~8월 한국 항구에서 '
                '총 17만 6000t이 넘는 석유제품을 싣고 러시아로 운송했다고 보도했다.')
        core = radar.source_headline_event_fact(title, body)
        self.assertIn('17만 6000t', core)
        self.assertIn('7~8월', core)
        self.assertIn('가디언', core)
        self.assertIn('20만 1000t', radar.source_headline_event_fact(
            title, body.replace('17만 6000t', '20만 1000t')))

    def test_regional_output_enforcement_and_small_foreign_brand_sales_are_not_equity_alerts(self):
        regional = '8월 대구 제조업 생산 4.8% 증가·경북 3.2% 감소…수출 동반 증가'
        regional_body = '한국은행 대구경북본부는 8월 대구 제조업 생산이 증가했고 경북은 감소했다고 밝혔다.'
        self.assertEqual(materiality.assess(regional, regional_body)['reason'],
                         'regional_production_without_listed_issuer_change')
        enforcement = '건설현장 불법하도급 연말까지 집중단속…공공현장 275곳 점검'
        enforcement_body = '국토교통부는 기존 불법하도급 의심 공공현장 275곳을 점검한다고 밝혔다.'
        self.assertEqual(materiality.assess(enforcement, enforcement_body)['reason'],
                         'routine_enforcement_without_named_issuer_or_new_penalty')
        brand = '폴스타, 9월 역대 최대 판매…연간 목표 달성 성큼'
        brand_body = '폴스타코리아는 한국수입자동차협회 기준 국내 9월 신규 등록대수가 769대라고 밝혔다.'
        self.assertEqual(materiality.assess(brand, brand_body)['reason'],
                         'foreign_brand_local_sales_without_market_wide_effect')
        global_sales = brand_body + ' 글로벌 분기 판매량과 매출도 전년 대비 늘었다.'
        self.assertNotEqual(materiality.assess(brand, global_sales)['reason'],
                            'foreign_brand_local_sales_without_market_wide_effect')

    def test_earnings_fdi_and_unconfirmed_partnership_follow_source_not_sector_templates(self):
        lg_title = 'LG전자, 3분기 누적 매출 70조·영업익 4조 첫 돌파'
        lg_body = ('LG전자는 2026년 3분기 연결기준 매출액 23조8270억원, 영업이익 7818억원의 잠정실적을 '
                   '기록했다고 7일 밝혔다. 올해 1~3분기 누적 매출액은 71조3807억원으로 증가했다. '
                   '누적 영업이익은 4조346억원으로 늘었다. 시장 전망치인 매출 24조2150억원, '
                   '영업이익 1조301억원을 밑돌았다.')
        lg_core = radar.source_headline_event_fact(lg_title, lg_body)
        self.assertIn('7818억원', lg_core)
        self.assertIn('시장 전망치', lg_core)
        self.assertIn('4조346억원', lg_core)
        self.assertIn('8000억원', radar.source_headline_event_fact(
            lg_title, lg_body.replace('7818억원', '8000억원')))
        lg_full_body = ('LG전자는 2026년 3분기 연결기준 매출 23조8270억원, 영업이익 7818억원의 '
                        '잠정실적을 7일 발표했다. 전년 동기 대비 매출은 8.9%, 영업이익은 13.5% 늘었다. '
                        '3분기 누적 매출은 71조3807억원으로 전년보다 9.2%, 누적 영업이익은 '
                        '4조346억원으로 55.9% 증가했다. 3분기 누적 기준으로 매출 70조원, '
                        '영업이익 4조원을 넘긴 것은 올해가 처음이다.')
        lg_full_title = 'LG전자, 3분기 누적 영업이익 4조 첫 돌파…가전·전장 캐시카우가 끌었다'
        lg_full_core = radar.source_headline_event_fact(lg_full_title, lg_full_body)
        self.assertIn('7818억원', lg_full_core)
        self.assertIn('4조346억원', lg_full_core)
        self.assertIn('넘었다', lg_full_core)
        self.assertLessEqual(len(lg_full_core), 50)
        self.assertTrue(radar.core_sentence_is_complete(lg_full_core))
        self.assertFalse(radar.source_core_fact_errors({
            'source_title': lg_full_title, 'source_body': lg_full_body,
            'body_verified': True, 'telegram_core_fact': lg_full_core,
        }))
        amd_title = 'AI 에이전트 뜨자 CPU도 재부상…AMD·인텔 한 달 새 32%·21%↑'
        amd_body = ('CPU와 GPU 매출을 모두 포함하는 AMD 데이터센터 사업의 6월 종료 분기 매출은 '
                    '67억 달러로 전년 동기보다 두 배 이상 늘어 전체 매출의 약 60%를 차지했다.')
        amd_core = radar.source_headline_event_fact(amd_title, amd_body)
        self.assertIn('AMD 데이터센터 매출', amd_core)
        self.assertIn('67억달러', amd_core)
        self.assertIn('2배', amd_core)
        self.assertLessEqual(len(amd_core), 50)
        self.assertTrue(radar.core_sentence_is_complete(amd_core))
        amd_conversion = radar.build_alert_fx_conversion(
            {'source_title': amd_title, 'telegram_core_fact': amd_core},
            {'rates': {'USD': {'value': 1400.0, 'status': '일일 기준',
                               'reference_time_kst': '2026-10-06', 'source': 'test',
                               'url': 'https://example.com/fx'}}},
            dt.datetime(2026, 10, 7, 13, 22, tzinfo=dt.timezone(dt.timedelta(hours=9))),
        )
        amd_converted_core = radar.compact_converted_core(amd_core, amd_conversion)
        self.assertRegex(amd_converted_core, r'67억달러\(약\s*\d[\d,]*조\d[\d,]*억원\)')
        self.assertTrue(radar.core_sentence_is_complete(amd_converted_core))
        fdi_title = '3분기 外人투자 도착 148.7억弗 전년比 30.6% 증가'
        fdi_body = ('산업통상부는 3분기 누계 외국인 직접투자(신고기준)이 전년동기대비 10.8% 증가한 '
                    '229억 달러를 기록했다고 밝혔다. 자금 도착은 30.6% 증가한 148억7000만 달러를 기록했다. '
                    '정보통신 분야 신고액은 24억3000만 달러다.')
        fdi_core = radar.source_headline_event_fact(fdi_title, fdi_body)
        for token in ('자금 도착액', '148억7000만 달러', '신고액', '229억 달러'):
            self.assertIn(token, fdi_core)
        self.assertNotIn('24억3000만', fdi_core)
        self.assertIn('160억7000만', radar.source_headline_event_fact(
            fdi_title, fdi_body.replace('148억7000만', '160억7000만')))
        fx_alert = {"source_title": fdi_title, "telegram_core_fact": fdi_core}
        fx_now = dt.datetime(2026, 10, 7, 13, 22, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        fx_rate = {"value": 1338.78, "status": "일일 기준", "reference_time_kst": "2026-10-06",
                   "source": "test rate", "url": "https://example.com/fx"}
        conversion = radar.build_alert_fx_conversion(fx_alert, {"rates": {"USD": fx_rate}}, fx_now)
        converted_title = radar.apply_krw_conversions(radar.clean_article_summary_text(fdi_title), conversion)
        converted_core = radar.compact_converted_core(fdi_core, conversion)
        self.assertIn('148.7억달러(약 ', converted_title)
        self.assertIn('148억7000만 달러(약 ', converted_core)
        self.assertIn('229억 달러(약 ', converted_core)
        partnership_title = '애플·LG전자, AI 스마트홈 기기 공동 개발…도어락 출시 추진'
        partnership_body = ('블룸버그통신에 따르면 애플과 LG전자는 스마트 도어락 등 스마트홈 기기를 '
                            '공동 개발 중이다. LG전자는 FCC에 제품 인증을 신청했다. '
                            '다만 인증 문서에는 애플과의 협력 사실이 명시되지 않았다.')
        partnership_core = radar.source_headline_event_fact(partnership_title, partnership_body)
        self.assertIn('소식통', partnership_core)
        self.assertIn('명시되지 않았다', partnership_core)
        self.assertFalse(radar.source_headline_event_fact(
            partnership_title, partnership_body.replace('명시되지 않았다', '명시됐다')))

    def test_municipal_dispute_political_credit_and_exploratory_mou_are_withheld(self):
        cases = (
            ('시장, 인허가 성과 놓고 정부와 공방',
             '시장은 인허가 성과가 정부 아닌 시의 성과라고 정면 반박했다.',
             'housing_credit_dispute_without_new_policy_or_project'),
            ('남해 관광재단, 업체 선정 특혜 논란',
             '남해군 관광재단은 A업체 선정 특혜 논란에 대해 해명했다.',
             'anonymous_municipal_vendor_dispute_without_listed_issuer'),
            ('의료기업, 바이오 신약 공동개발 추진',
             '의료기업은 신약 공동개발 업무협약(MOU)을 맺고 협력 가능성을 검토한다.',
             'biomedical_mou_without_funding_clinical_result_or_approval'),
        )
        for title, body, reason in cases:
            with self.subTest(title=title):
                self.assertEqual(materiality.assess(title, body)['reason'], reason)
        self.assertNotEqual(materiality.assess(
            cases[0][0], cases[0][1] + ' 신규 택지 10만 가구 공급을 확정 발표했다.')['reason'],
            cases[0][2])
        self.assertNotEqual(materiality.assess(
            cases[2][0], cases[2][1] + ' 임상 2상 결과가 발표됐다.')['reason'],
            cases[2][2])

    def test_coupang_quarterly_result_keeps_exact_revenue_and_loss_and_dedupes_reprints(self):
        published = '2026-11-04T13:43:00+09:00'
        title_a = "쿠팡, 분기 매출 14兆 돌파 '역대 최대'…영업손실 6423억에 빛바래"
        body_a = (
            '쿠팡이 올해 3분기 매출 14조원을 돌파하며 사상 최대 실적을 달성했지만 '
            '6000억원을 넘는 대규모 영업손실로 빛이 바랬다. '
            '쿠팡Inc는 4일 미국 증권거래위원회(SEC)에 3분기 실적 보고서를 제출했다. '
            '매출은 99억6200만달러로 전년 동기 대비 7% 증가했다. '
            '원화로 환산하면 14조2209억원이다. 지난해 같은 기간보다 11% 늘었다. '
            '반면 3분기 영업손실은 4억5000만달러(6423억원)로 전년 동기 적자 전환했다. '
            '올해 1분기 3545억원, 2분기 8350억원에 이어 3개 분기 연속 적자다.'
        )
        title_b = '쿠팡 3분기 매출 14조2209억원으로 최대…영업손실 6423억원'
        body_b = (
            '쿠팡Inc는 2026년 3분기 실적 보고서를 미국 증권거래위원회에 제출했다. '
            '원화 기준 매출액 14조2209억원은 전년 동기보다 11% 증가한 분기 최대다. '
            '회사의 3분기 영업손실은 6423억원으로 전년 동기 대비 적자 전환했고, '
            '올해 1분기와 2분기에 이어 3개 분기 연속 적자다.'
        )
        first = {**alert(title_a, body_a, 'https://www.etnews.com/20261104000267'),
                 'published': published}
        second = {**alert(title_b, body_b, 'https://www.newsis.com/view/NISX20261104_0000000000'),
                  'published': published, 'publisher': '뉴시스'}

        observation = materiality.coupang_quarterly_earnings_release_observation(
            title_a, body_a, published,
        )
        observation_b = materiality.coupang_quarterly_earnings_release_observation(
            title_b, body_b, published,
        )
        self.assertEqual(observation['revenue_won'], '14220900000000')
        self.assertEqual(observation['operating_loss_won'], '-642300000000')
        self.assertEqual(observation['revenue_growth_pct'], '11')
        self.assertEqual(observation['loss_streak_quarters'], '3')
        self.assertNotEqual(observation['revenue_display'], '14조원')
        self.assertEqual(observation_b['revenue_display'], '14조2209억원')

        core = radar.detailed_article_core(title_a, body_a, published)
        self.assertEqual(radar.detailed_article_core(title_b, body_b, published), core)
        self.assertIn('14조2209억원', core)
        self.assertIn('원화 기준 전년비 11% 증가', core)
        self.assertIn('영업손실 6423억원', core)
        self.assertIn('3개 분기 연속 적자', core)
        self.assertNotIn('6000억원', core)
        self.assertEqual(radar.source_headline_event_fact(title_a, body_a, published), core)
        first['telegram_core_fact'] = ''
        second['telegram_core_fact'] = ''
        self.assertFalse(radar.source_core_fact_errors(first))
        self.assertFalse(radar.source_core_fact_errors(second))

        identity = materiality.source_event_identity(first)
        self.assertTrue(identity.startswith('source_event:v2:coupang_quarterly_earnings:'))
        self.assertEqual(identity, materiality.source_event_identity(second))
        changed_result = {**second, 'source_body': body_b.replace('6423억원', '6500억원')}
        self.assertNotEqual(identity, materiality.source_event_identity(changed_result))
        changed_period = {**second, 'source_title': '쿠팡 4분기 매출 14조2209억원…영업손실 6423억원',
                          'source_body': body_b.replace('3분기', '4분기')}
        self.assertNotEqual(identity, materiality.source_event_identity(changed_period))

        now = dt.datetime.fromisoformat(published)
        with patch.object(radar.base, 'kst_now', return_value=now):
            selected = radar.quality_display_alerts([first, second], 10)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]['telegram_core_fact'], core)

    def test_nvidia_ceo_departure_reprints_require_official_action_and_preserve_successor_stage(self):
        published = '2026-11-12T18:38:00+09:00'
        english_title = 'NVIDIA board confirms Jensen Huang CEO resignation'
        english_body = (
            'The NVIDIA Board of Directors accepted Jensen Huang’s resignation as President and CEO, '
            'effective immediately. CFO Colette Kress will serve as interim CEO while the board searches '
            'for a permanent successor.'
        )
        korean_title = '엔비디아 이사회, 젠슨 황 CEO 사임 발표…콜렛 크레스 임시 CEO'
        korean_body = (
            '엔비디아 이사회는 젠슨 황의 CEO 사임을 발표하고 즉시 효력이 발생한다고 밝혔다. '
            '최고재무책임자 콜렛 크레스가 후임을 찾을 때까지 임시 CEO를 맡는다.'
        )
        english = {**alert(english_title, english_body, 'https://example.com/nvidia-release'),
                   'published': published, 'publisher': 'NVIDIA'}
        korean = {**alert(korean_title, korean_body, 'https://example.com/nvidia-recap'),
                  'published': published, 'publisher': '연합뉴스'}
        identity = materiality.source_event_identity(english)
        self.assertEqual(identity, 'source_event:v2:nvidia_ceo_departure:confirmed:2026')
        self.assertEqual(identity, materiality.source_event_identity(korean))

        rumor = {**english, 'source_title': '젠슨 황 사임설…엔비디아 위기',
                 'source_body': '시장 소문만 돌고 회사나 이사회는 사임을 공식 발표하지 않았다.'}
        self.assertEqual(materiality.source_event_identity(rumor), '')
        unverified = {**english, 'body_verified': False}
        self.assertEqual(materiality.source_event_identity(unverified), '')

        successor = {**english, 'source_title': '엔비디아, 젠슨 황 후임 CEO 선임',
                     'source_body': english_body + ' The board appointed a permanent successor.'}
        self.assertEqual(materiality.source_event_identity(successor), '')

        market_reaction = {**english, 'source_title': '젠슨 황 사임에 엔비디아 주가 8% 급락, 시총 2천억달러 증발'}
        self.assertEqual(materiality.nvidia_ceo_departure_observation(
            market_reaction['source_title'], market_reaction['source_body'], published,
        ), materiality.nvidia_ceo_departure_observation(
            english_title, english_body, published,
        ))
        self.assertEqual(materiality.source_event_identity(market_reaction), identity)
        self.assertEqual(radar.alert_dedup_key(market_reaction), radar.alert_dedup_key(english))

        attachment_reprints = (
            '젠슨 황 사임 쇼크…엔비디아 시총 일주일새 659조원 증발',
            '엔비디아 시총 장중 801조원 증발…리더십 교체 부담',
            '젠슨 황 퇴진에 HBM 4E 개발 변수…삼성·SK, 기술협력 시험대',
            '젠슨 황 없는 엔비디아 괜찮을까…월가 “향후 3년은 끄떡없다”',
            '황 떠난 엔비디아, 돈줄 조이나…中은 혼란 틈타 한국산 HBM 요구',
            '젠슨 황 결국 쫓겨났는데…중국이 원하는 일',
        )
        for index, title in enumerate(attachment_reprints):
            with self.subTest(reprint=title):
                reprint = {**english, 'source_title': title, 'original_news': title,
                           'news': title, 'link': f'https://example.com/nvidia-exit-reprint-{index}'}
                self.assertEqual(materiality.source_event_identity(reprint), identity)
                self.assertEqual(radar.alert_dedup_key(reprint), radar.alert_dedup_key(english))

        regulatory_update = {
            **english,
            'source_title': '젠슨 황 사퇴 불렀지만…美 법무부 “앨리스 황 간첩 결론 없어”',
            'source_body': english_body + ' The U.S. Department of Justice said it reached no espionage conclusion.',
        }
        self.assertNotEqual(materiality.source_event_identity(regulatory_update), identity)

        congressional_update = {
            **english,
            'source_title': '황의 퇴임 이후 미국 의회가 트럼프와 엔비디아에 대한 감시 강화',
            'source_body': english_body + ' Congress increased oversight of NVIDIA and the administration.',
        }
        self.assertNotEqual(materiality.source_event_identity(congressional_update), identity)

        departure_in_background = {
            **english,
            'source_title': '로이터 “엔비디아 의존 中 AI 프로젝트 규모 4조6000억원 이상”',
            'source_body': 'Reuters estimated China AI projects and equipment contracts at RMB 23 billion. '
                           + english_body,
        }
        self.assertNotEqual(materiality.source_event_identity(departure_in_background), identity)

    def test_quarterly_earnings_identity_matches_outlets_but_preserves_revision(self):
        published = '2026-10-07T11:22+09:00'
        first = {'source_title': 'LG전자 3분기 영업익 7천818억…3분기 누적 첫 4조 넘어(종합)',
                 'published': published, 'body_verified': True,
                 'source_body': 'LG전자는 연결 기준 올해 3분기 영업이익이 7천818억원으로 잠정 집계됐다고 공시했다.'}
        second = {**first, 'source_title': '[속보] LG전자 3분기 영업이익 7천818억원…전년보다 증가'}
        identity = materiality.source_event_identity(first)
        self.assertTrue(identity.startswith('source_event:v2:issuer_quarterly_earnings:'))
        self.assertEqual(identity, materiality.source_event_identity(second))
        self.assertNotEqual(identity, materiality.source_event_identity({
            **second, 'source_body': second['source_body'].replace('7천818억원', '8천100억원')}))
        self.assertNotEqual(identity, materiality.source_event_identity({
            **second, 'published': '2027-10-07T11:22+09:00'}))
        self.assertEqual(materiality.quarterly_earnings_release_observation({
            **second, 'body_verified': False}), {})
        press_release = {'source_title': 'LG전자, 3분기 영업이익 전년 比 13.5% ↑',
                         'published': published, 'body_verified': True,
                         'source_body': ('LG전자가 2026년 3분기 연결기준 매출액 23조 8,270억 원(YoY +8.9%), '
                                         '영업이익 7,818억 원(YoY +13.5%)의 잠정실적을 발표했다.')}
        self.assertEqual(materiality.source_event_identity(press_release), identity)
        article_variant = {
            'source_title': 'LG전자, 3분기 누적 영업이익 4조 첫 돌파…가전·전장 캐시카우가 끌었다',
            'published': published, 'body_verified': True,
            'source_body': ('LG전자는 2026년 3분기 연결기준 매출 23조8270억원, 영업이익 7818억원의 '
                            '잠정실적을 7일 발표했다. 전년 동기 대비 매출은 8.9%, 영업이익은 13.5% 늘었다. '
                            '3분기 누적 영업이익은 4조346억원이다.'),
            'link': 'https://www.etnews.com/20261007000161',
        }
        self.assertEqual(materiality.source_event_identity(article_variant), identity)
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            seen_path = Path(folder) / 'seen.json'
            event_key = 'event:' + telegram.digest_seen(identity)
            seen_path.write_text(json.dumps({'seen': {event_key: {
                'first_seen_kst': published, 'lanes': {'live': published},
                'source_event_identity': identity,
            }}}), encoding='utf-8')
            with patch.object(telegram, 'SEEN_PATH', seen_path):
                fresh, skipped = telegram.filter_previously_seen_alerts(
                    [article_variant], dt.datetime.fromisoformat(published), 'live'
                )
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)

    def test_quarterly_earnings_identity_recognizes_result_recap_without_period_in_title(self):
        published = '2026-10-08T11:46:00+09:00'
        body = ('삼성전자는 2026년 3분기 연결 기준 영업이익 107조원을 기록했다고 '
                '8일 잠정 공시했다. 환율 하락과 실적 컨센서스가 향후 주가 변수로 거론됐다.')
        release = {
            'source_title': '삼성전자 3분기 영업이익 107조원 발표',
            'published': published, 'body_verified': True, 'source_body': body,
        }
        recap = {
            'source_title': '삼성전자 사상 최대 실적에도 주가 향방은',
            'published': published, 'body_verified': True, 'source_body': body,
        }
        identity = materiality.source_event_identity(release)
        self.assertTrue(identity.startswith('source_event:v2:issuer_quarterly_earnings:'))
        self.assertEqual(identity, materiality.source_event_identity(recap))

        quantified_flow = {
            **recap,
            'source_title': '삼성전자 실적 대기록에도 외국인 4조5000억원 순매도',
            'source_body': body + ' 외국인은 삼성전자 주식을 4조5000억원 순매도했고 주가는 1.2% 하락했다.',
        }
        self.assertFalse(materiality.quarterly_earnings_release_observation(quantified_flow))
        self.assertNotEqual(identity, materiality.source_event_identity(quantified_flow))

        forecast = {
            'source_title': '골드만삭스, 삼성전자 3분기 영업이익 전망 하향',
            'published': published, 'body_verified': True,
            'source_body': '골드만삭스는 삼성전자 3분기 영업이익 전망치를 114조원에서 105조5000억원으로 하향했다.',
        }
        self.assertFalse(materiality.quarterly_earnings_release_observation(forecast))

    def test_same_quarterly_result_recap_is_deduped_in_live_selection(self):
        published = '2026-10-08T11:46:00+09:00'
        body = ('삼성전자는 2026년 3분기 연결 기준 영업이익 107조원을 기록했다고 '
                '8일 잠정 공시했다. 환율 하락과 실적 컨센서스가 향후 주가 변수로 거론됐다.')
        first = alert('삼성전자 3분기 영업이익 107조원 발표', body,
                      'https://www.news1.kr/industry/general-industry/6313401')
        second = alert('삼성전자 사상 최대 실적에도 주가 향방은', body,
                       'https://www.newsis.com/view/NISX20261008_0003818890')
        first['published'] = second['published'] = published
        with patch.object(radar.base, 'kst_now', return_value=dt.datetime.fromisoformat(published)):
            selected = radar.quality_display_alerts([first, second], 10)
        self.assertEqual(len(selected), 1)

    def test_live_issuer_frequency_cap_blocks_hanmi_repeats_but_allows_one_verified_catalyst(self):
        now = dt.datetime(2026, 10, 31, 12, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        state = {'seen': {}}
        first = alert('한미반도체, HBM 장비 수요 기대',
                      '한미반도체는 HBM 장비 수요가 늘어날 것으로 기대한다고 밝혔다.',
                      'https://example.com/hanmi-first')
        first['published'] = now.isoformat()
        earnings = alert('한미반도체, 3분기 영업이익 908억원 기록',
                         '한미반도체는 2026년 3분기 영업이익 908억원을 기록했다고 31일 공시했다.',
                         'https://example.com/hanmi-earnings')
        earnings['published'] = (now + dt.timedelta(minutes=40)).isoformat()
        repeated = [
            alert(f'한미반도체, HBM 장비 시장 확대 관련 보도 {index}',
                  '한미반도체는 시장 상황을 고려해 생산 투자 계획을 검토하고 있다.',
                  f'https://example.com/hanmi-repeat-{index}')
            for index in range(1, 9)
        ]
        for index, item in enumerate(repeated, start=1):
            item['published'] = (now + dt.timedelta(minutes=20 + index)).isoformat()

        with (patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}),
              patch.object(telegram, 'load_seen_state', return_value=state),
              patch.object(telegram, 'save_seen_state', return_value=None)):
            self.assertEqual(telegram.alert_issuer_keys(first), ['hanmi_semiconductor'])
            identity = materiality.source_event_identity(earnings)
            self.assertTrue(identity.startswith('source_event:v2:issuer_quarterly_earnings:'))
            candidates = [first, earnings, *repeated]
            accepted, suppressed = telegram.apply_issuer_frequency_cap(candidates, now)
            self.assertEqual(accepted, [first, earnings])
            self.assertEqual(len(suppressed), 8)
            self.assertTrue(all(item['_exclusion_reason'] == 'issuer_frequency_cap_24h' for item in suppressed))
            self.assertTrue(all(item['_issuer_frequency_keys'] == ['hanmi_semiconductor'] for item in suppressed))
            telegram.record_seen_alerts(accepted, now)

            third = alert('한미반도체, TC본더 신제품 공개',
                          '한미반도체는 TC본더 신제품을 공개했다.',
                          'https://example.com/hanmi-third')
            accepted, suppressed = telegram.apply_issuer_frequency_cap([third], now + dt.timedelta(minutes=60))
            self.assertFalse(accepted)
            self.assertEqual(suppressed[0]['_issuer_frequency_keys'], ['hanmi_semiconductor'])

    def test_live_issuer_cap_allows_one_verified_high_impact_event_and_dedupes_its_reprint(self):
        now = dt.datetime(2026, 11, 15, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        seen = {'seen': {}}
        first = alert('엔비디아, AI 수요 전망에 주가 강세', 'AI 수요 전망이 이어졌다.', 'https://example.com/nvda-first')
        second = alert('엔비디아, 신제품 발표에 시장 주목', '신제품 발표가 있었다.', 'https://example.com/nvda-second')
        for item in (first, second):
            item['published'] = now.isoformat()
        trade_body = (
            '도널드 트럼프 대통령은 2025년 5월 AI 반도체 수출 규정인 AI 확산 프레임워크를 '
            '폐기하기 며칠 전 엔비디아 주식 100만~500만 달러어치를 매수한 것으로 공개 재산신고에 나타났다.'
        )
        trade = alert(
            '트럼프, AI 반도체 수출 규제 폐기 직전 엔비디아 주식 매수', trade_body,
            'https://example.com/trump-nvidia-trade',
        )
        reprint = alert(
            '트럼프, 대중 AI칩 규제 철회 전 엔비디아 주식 매입', trade_body,
            'https://example.net/trump-nvidia-trade-reprint',
        )
        weak = alert('엔비디아, AI 업계 전망 관련 보도', '시장이 관심을 보였다.', 'https://example.com/nvda-weak')
        for item in (trade, reprint, weak):
            item['published'] = now.isoformat()

        identity = materiality.source_event_identity(trade)
        self.assertTrue(identity.startswith('source_event:v2:politician_equity_trade_policy_overlap:'))
        self.assertEqual(identity, materiality.source_event_identity(reprint))
        self.assertFalse(materiality.source_event_identity({**trade, 'body_verified': False}))

        with (patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}),
              patch.object(telegram, 'load_seen_state', return_value=seen),
              patch.object(telegram, 'save_seen_state', return_value=None)):
            telegram.record_seen_alerts([first, second], now)
            accepted, suppressed = telegram.apply_issuer_frequency_cap([trade, reprint, weak], now)

        self.assertEqual(accepted, [trade])
        self.assertEqual(len(suppressed), 2)
        self.assertEqual(suppressed[0]['_exclusion_reason'], 'issuer_frequency_cap_24h')
        self.assertEqual(suppressed[1]['_exclusion_reason'], 'issuer_frequency_cap_24h')

    def test_live_issuer_cap_allows_distinct_hard_events_but_blocks_reprints(self):
        now = dt.datetime(2026, 11, 15, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        event_types = (
            'coupang_quarterly_earnings',
            'korean_data_center_grid_rule',
            'nvidia_ceo_departure',
            'robot_dram_demand_outlook',
            'sk_honam_project_statement',
            'us_treasury_yield_shock',
        )

        for event_type in event_types:
            with self.subTest(event_type=event_type):
                state = {'seen': {
                    f'prior-{index}': {
                        'last_seen_kst': now.isoformat(),
                        'issuer_keys': ['nvidia'],
                        'issuer_event_signature': f'prior-event-{index}',
                    }
                    for index in (1, 2)
                }}
                identity = f'source_event:v2:{event_type}:fixture-event'
                distinct = alert(
                    '엔비디아, 확인된 별도 사업·정책 이벤트',
                    '원문 본문에서 확인된 새 사건입니다.',
                    f'https://example.com/{event_type}',
                )
                distinct.update({
                    'published': now.isoformat(),
                    'body_verified': True,
                    '_fixture_identity': identity,
                })
                reprint = {
                    **distinct,
                    'source_title': '엔비디아, 확인된 별도 사업·정책 이벤트 재보도',
                    'link': f'https://example.net/{event_type}-reprint',
                }
                weak = alert(
                    '엔비디아, 업계 전망 관련 해설',
                    '시장 관심이 이어진다는 분석이다.',
                    f'https://example.com/{event_type}-weak',
                )
                weak.update({'published': now.isoformat(), 'body_verified': True})
                unverified = {
                    **distinct,
                    'source_title': '엔비디아, 미확인 별도 이벤트',
                    'link': f'https://example.com/{event_type}-unverified',
                    'body_verified': False,
                    '_fixture_identity': f'source_event:v2:{event_type}:unverified',
                }

                def fixture_identity(item):
                    return str(item.get('_fixture_identity') or '')

                with (patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}),
                      patch.object(telegram, 'load_seen_state', return_value=state),
                      patch.object(telegram, 'save_seen_state', return_value=None),
                      patch.object(telegram.market_materiality, 'source_event_identity',
                                   side_effect=fixture_identity)):
                    accepted, suppressed = telegram.apply_issuer_frequency_cap(
                        [distinct, reprint, weak, unverified], now,
                    )

                self.assertEqual(accepted, [distinct])
                self.assertEqual(len(suppressed), 3)
                self.assertTrue(all(
                    item['_exclusion_reason'] == 'issuer_frequency_cap_24h'
                    for item in suppressed
                ))

    def test_issuer_alias_matching_uses_word_boundaries_for_latin_tickers(self):
        false_positive = alert('뮤직 업계의 새 흐름', '관련 시장 소식입니다.', 'https://example.com/music')
        ticker = alert('MU, 실적 전망 발표', '마이크론의 실적 전망입니다.', 'https://example.com/mu')
        self.assertNotIn('micron', telegram.alert_issuer_keys(false_positive))
        self.assertIn('micron', telegram.alert_issuer_keys(ticker))

    def test_live_issuer_frequency_cap_expires_after_24_hours_and_ignores_other_issuers(self):
        now = dt.datetime(2026, 10, 31, 12, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        state = {'seen': {}}
        first = alert('한미반도체, HBM 장비 수요 전망',
                      '한미반도체 관련 수요 전망이 나왔다.',
                      'https://example.com/hanmi-day-one')
        first['published'] = now.isoformat()
        other_issuer = alert('SK하이닉스, 3분기 영업이익 증가',
                             'SK하이닉스는 실적을 공시했다.',
                             'https://example.com/hynix-day-one')
        other_issuer['published'] = now.isoformat()
        next_day = alert('한미반도체, 장비 수요 전망',
                         '한미반도체 관련 수요 전망이 나왔다.',
                         'https://example.com/hanmi-next-day')
        next_day['published'] = (now + dt.timedelta(hours=25)).isoformat()

        with (patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}),
              patch.object(telegram, 'load_seen_state', return_value=state),
              patch.object(telegram, 'save_seen_state', return_value=None)):
            telegram.record_seen_alerts([first], now)
            accepted, suppressed = telegram.apply_issuer_frequency_cap(
                [other_issuer], now + dt.timedelta(hours=1)
            )
            self.assertEqual(accepted, [other_issuer])
            self.assertFalse(suppressed)
            accepted, suppressed = telegram.apply_issuer_frequency_cap(
                [next_day], now + dt.timedelta(hours=25)
            )
            self.assertEqual(accepted, [next_day])
            self.assertFalse(suppressed)

    def test_october_eighth_low_signal_and_unconfirmed_partnership_cases_are_withheld(self):
        lisa_title = 'AMD 리사 수, 삼성과 "더 폭넓은 파트너십…많은 파트너들 있어"'
        lisa_body = ('리사 수 CEO는 삼성전자와 SK하이닉스의 HBM4 공급과 관련해 더 폭넓은 파트너십을 언급했다. '
                     'HBM4 공급 계약, 물량, 가격, 일정은 공개되지 않았다.')
        self.assertFalse(materiality.evidence_is_new_event(
            'technology_or_clinical_stage', 'HBM4 공급 계약, 물량, 가격, 일정은 공개되지 않았다.'
        ))
        lisa_assessment = materiality.assess(lisa_title, lisa_body, published='2026-10-08T17:46:00+09:00')
        lisa_publication = materiality.equity_publication_assessment(
            lisa_title, lisa_assessment['evidence'], body=lisa_body, published='2026-10-08T17:46:00+09:00'
        )
        self.assertFalse(lisa_publication['eligible'], lisa_publication)

        interview_title = '더벨thebell interview "실행 중심 컨설팅으로 구조조정 성과 증명"'
        interview_body = (
            '최 대표는 반도체 설비 실사 과정에서 삼성전자 제조 공정 출신 전문가들이 직접 참여해 '
            '생산성과 설비 경쟁력 및 추가 투자 필요성을 검토했다고 밝혔다. '
            '이번 실사에서 생산성과 설비 경쟁력, 추가 투자 필요성 등을 검토했다.'
        )
        interview_assessment = materiality.assess(
            interview_title, interview_body, published='2026-10-08T07:16:00+09:00'
        )
        interview_publication = materiality.equity_publication_assessment(
            interview_title, interview_assessment['evidence'], body=interview_body,
            published='2026-10-08T07:16:00+09:00',
        )
        self.assertFalse(interview_publication['eligible'], interview_publication)

        wealth = materiality.assess(
            '머스크 재산이면 모든 사람에게 90달러씩 줄 수 있다',
            '포춘은 머스크의 순자산 규모를 개인별 금액으로 환산해 비교했다.',
            published='2026-10-08T10:16:00+09:00',
        )
        award = materiality.assess(
            '트럼프, 머스크·델·나델라에 국가과학훈장 수여',
            '트럼프 대통령이 과학 정상회의에서 기술기업 임원들에게 훈장을 수여한다.',
            published='2026-10-08T14:16:00+09:00',
        )
        for assessment in (wealth, award):
            self.assertNotEqual(assessment['disposition'], 'keep', assessment)

    def test_goldman_samsung_forecast_revision_remains_market_relevant(self):
        title = '골드만삭스, 삼성전자 3분기 영업이익 전망 하향…환율 가정도 조정'
        body = (
            '골드만삭스는 삼성전자 3분기 영업이익 전망치를 114조원에서 105조5000억원으로 하향했다. '
            '3분기 평균 원·달러 환율 가정도 기존 1460원에서 1418원으로 낮췄다.'
        )
        assessment = materiality.assess(title, body, published='2026-10-07T10:16:00+09:00')
        publication = materiality.equity_publication_assessment(
            title, assessment['evidence'], body=body, published='2026-10-07T10:16:00+09:00'
        )
        self.assertEqual(assessment['disposition'], 'keep', assessment)
        self.assertGreaterEqual(assessment['priority'], 2, assessment)
        self.assertTrue(publication['eligible'], publication)

    def test_october_eighth_material_triggers_survive_but_low_signal_items_do_not(self):
        published = '2026-10-08T12:46:00+09:00'
        solidigm_title = '솔리다임, 美 상장 추진…주관사단 선정해 AI 저장장치 투자 재원 모색'
        solidigm_body = (
            'SK하이닉스 자회사 솔리다임은 내년 미국 증시 상장을 목표로 주관사단을 선정했다. '
            '회사는 AI 저장장치 투자를 위한 자금 조달을 추진한다. 신주 발행과 기존 주주 지분 매각 비중은 아직 확정되지 않았다.'
        )
        solidigm = materiality.assess(solidigm_title, solidigm_body, published=published)
        solidigm_publication = materiality.equity_publication_assessment(
            solidigm_title, solidigm['evidence'], body=solidigm_body, published=published,
        )
        self.assertEqual(solidigm['disposition'], 'keep', solidigm)
        self.assertGreaterEqual(solidigm['priority'], 2, solidigm)
        self.assertTrue(solidigm_publication['eligible'], solidigm_publication)

        hbm_title = '삼성전자 반도체 영업이익 전망 110조원…HBM4 공급 확대'
        hbm_body = (
            '증권업계는 삼성전자 반도체 부문 영업이익을 110조원으로 전망했다. '
            '2027년 HBM4 공급 확대가 전망의 주요 근거로 제시됐다.'
        )
        hbm = materiality.assess(hbm_title, hbm_body, published=published)
        self.assertEqual(hbm['disposition'], 'keep', hbm)
        self.assertTrue(any(item['kind'] == 'earnings_or_guidance' for item in hbm['evidence']), hbm)

        retail_flow = materiality.assess(
            '개미 돌아오나…하닉·마이크론 다시 사들인다',
            '국내 투자자들이 SK하이닉스와 마이크론을 다시 사들이고 엔비디아를 매도했다.',
            published=published,
        )
        self.assertNotEqual(retail_flow['disposition'], 'keep', retail_flow)
        ai_pc = materiality.assess(
            'MS, 엔비디아 칩 탑재 AI PC 공개…윈도11 개편',
            '마이크로소프트가 엔비디아 칩 탑재 PC와 윈도11 AI 기능을 공개했다.',
            published=published,
        )
        self.assertNotEqual(ai_pc['disposition'], 'keep', ai_pc)
        price_move = materiality.assess(
            '반도체 강세에 두산테스나 주가 14.4% 상승',
            '두산테스나 주가가 반도체 대장주 강세에 힘입어 14.4% 상승했다.',
            published=published,
        )
        self.assertLess(price_move['priority'], 2, price_move)

    def test_attachment_book_and_founder_memorial_recaps_are_not_live_market_events(self):
        book = materiality.assess(
            'BOOKS 엔비디아 이후의 승자는… AI 반도체 판도 읽는 법',
            '구글과 아마존 등 빅테크 기업들이 막대한 반도체 구매 비용과 특정 공급사 의존도를 낮추기 위해 자체 AI 칩 개발에 뛰어들고 있다. '
            '새로운 AI 반도체 기업들도 엔비디아의 아성에 도전하며 시장 판도를 흔들고 있다. '
            '이들은 엔비디아 이후의 승자가 되기 위해 경쟁하고 있다.',
            published='2026-10-17T10:00:00+09:00',
        )
        self.assertEqual(book['disposition'], 'exclude', book)
        self.assertEqual(book['reason'], 'book_or_reading_guide_without_current_market_event', book)

        memorial = materiality.assess(
            '故 삼성 이건희 6주기…“5년, 10년 후 무엇으로 먹고살 것인가”',
            '고(故) 이건희 삼성 회장 6주기를 맞아 미래 먹거리에 대한 화두가 재조명되고 있다. '
            '인공지능 확산으로 반도체와 스마트폰, 가전, 소프트웨어 경계가 허물어지고 메모리 시장의 무게중심이 고대역폭메모리로 이동하고 있다. '
            '삼성전자 역시 HBM4 등을 준비하며 시장 변화에 대응하고 있다.',
            published='2026-10-22T12:00:00+09:00',
        )
        self.assertFalse(
            memorial['disposition'] == 'keep' and memorial['priority'] >= 2,
            memorial,
        )
        self.assertLess(memorial['priority'], 2, memorial)
        self.assertFalse(memorial['equity_publication']['eligible'], memorial)
        self.assertEqual(
            memorial['equity_publication']['reason'],
            'anniversary_memorial_reuses_historical_business_profile',
            memorial,
        )

    def test_cultural_ai_reenactment_and_mismatched_core_never_reach_telegram(self):
        title = "[진주소식]저작권박물관, '웃으면 복이와요' AI 재현 영상 등"
        body = (
            '당시 방송 영상은 전해지지 않지만, 연출자 김형진과 백재현, '
            '동국대 대학미디어센터 학생들이 AI 기술을 활용해 이를 영화로 재현했다.'
        )
        item = alert(title, body, 'https://www.newsis.com/view/NISX20261017_0003829839')
        item['telegram_core_fact'] = '하태경은 금융위 AI 투자 반대를 비판하며 삼성전자·SK하이닉스 반등 가능성을 언급했다.'
        assessment = radar.source_market_materiality(item)
        self.assertEqual(assessment['disposition'], 'exclude', assessment)
        self.assertEqual(assessment['reason'], 'noncommercial_cultural_ai_reenactment', assessment)
        self.assertFalse(radar.source_output_aligned(item))
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=NOW):
            self.assertEqual(radar.quality_display_alerts([item], 5), [])

        title_only = {**item, 'body_verified': False, 'source_body': '', 'source_abstract': ''}
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=NOW):
            self.assertEqual(radar.quality_display_alerts([title_only], 5), [])

    def test_bundang_contractor_preference_poll_is_rejected_but_actual_award_is_not(self):
        title = '분당 재건축 시공사 인기 1위 삼성물산…2위는 DL이앤씨'
        body = (
            '분당 주민 574명 온·오프라인 설문조사. 정비사업 커뮤니티 플랫폼 컨센트와 홍보법인 동서남북은 '
            '분당 아파트 입주민 574명을 대상으로 설문조사를 진행했다. 분당 주민에게 재건축을 맡기고 싶은 '
            '건설사를 물어본 결과 삼성물산이 49%로 1위를 차지했고 DL이앤씨 14%, 현대건설 13%였다. '
            '통상 재건축 시공사를 선정할 때 중요한 요소로는 시공사 재무 건전성과 신용등급도 있다. '
            '시행 방식은 61%가 신탁 방식을 선호한다고 답했다. 분담금을 20% 더 내더라도 하이엔드 브랜드를 '
            '선택하겠다는 응답은 81%였다.'
        )
        audit = materiality.assess(title, body, published='2026-10-23T10:07:00+09:00')
        self.assertEqual(audit['disposition'], 'exclude', audit)
        self.assertEqual(
            audit['reason'],
            'resident_contractor_preference_survey_without_award_or_contract',
            audit,
        )
        item = alert(title, body, 'https://www.newsis.com/view/NISX20261023_0003838136')
        item['published'] = '2026-10-23T10:07:00+09:00'
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=NOW):
            self.assertEqual(radar.quality_display_alerts([item], 5), [])

        award_body = body + ' 삼성물산은 24일 정자동 A구역 조합 총회에서 시공사로 선정됐고, 조합과 도급계약을 체결했다.'
        self.assertEqual(materiality.residential_contractor_preference_survey_reason(title, award_body), '')

    def test_gm_vac_termination_article_keeps_current_event_and_rewrites_core(self):
        title = "'전기차 속도조절' GM, 獨 희토류 영구자석업체와 계약 해지 | 연합뉴스"
        termination = (
            "미 증권거래위원회(SEC)에 제출된 공시 문건과 소식통에 따르면 GM은 독일의 자석 제조업체 "
            "바쿰슈멜체(VAC)의 미국 법인 'e-VAC 마그네틱스'와 지난 7월 1일자로 장기 구매계약을 해지했고, "
            'VAC는 GM을 상대로 계약 부당 해지에 따른 손해배상을 청구하는 중재 절차에 착수했다.'
        )
        historical = (
            '두 회사는 2023년 GM의 전기차 모터용 영구자석 장기계약을 체결했고, VAC는 5억달러를 투자해 '
            '연산 2천t 공장을 완공했다.'
        )
        body = (
            '미국 제너럴모터스(GM)가 전기차용 희토류 영구자석 공급업체와 맺은 장기 구매계약을 취소해 '
            f'양측이 중재 절차를 밟고 있다. {termination} {historical}'
        )
        expected = 'GM은 VAC 미국법인과의 영구자석 장기구매계약을 7월 1일자로 해지했고, VAC는 손해배상 중재에 착수했다.'
        item = alert(title, body, 'https://www.yna.co.kr/view/AKR20261023054700009')
        item['published'] = '2026-10-23T17:00:00+09:00'
        item['telegram_core_fact'] = historical
        audit = radar.source_market_materiality(item)
        self.assertEqual(audit['disposition'], 'keep', audit)
        self.assertGreaterEqual(audit['priority'], 2, audit)
        self.assertEqual(audit['evidence'][0]['stage'], 'contract_terminated_and_arbitration_started')
        self.assertIn('headline_actor_population_period_or_standard_mismatch', radar.source_core_fact_errors(item))
        self.assertEqual(radar.verified_alert_core(item, title), expected)
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=NOW):
            selected = radar.quality_display_alerts([item], 5)
        self.assertEqual(len(selected), 1, selected)
        self.assertEqual(selected[0]['telegram_core_fact'], expected)
        self.assertEqual(radar.source_core_fact_errors(selected[0]), [])

    def test_oct23_shipping_airline_and_meta_cores_preserve_market_facts_and_dedupe(self):
        shipping_title = '장금상선, 9월 호르무즈 원유 37% 운송…2~4위 합보다 비중 커'
        shipping_body = (
            '이후 전쟁 장기화로 호르무즈 해협 통항이 막히자, 주요 산유국은 저장 시설 포화로 인한 감산을 막기 위해 '
            '장금상선에 막대한 용선료를 내고 유조선을 임차한 것으로 알려졌다. '
            '장금상선 소속 선박은 9월 호르무즈 해협에서 총 1억560만 배럴을 운송한 것으로 집계된다. '
            '이는 9월 호르무즈 해협을 통과한 원유 총량 2억8630만 배럴의 약 37%이자, '
            '2~4위 업체 운송량 합산인 9730만 배럴을 상회한다고 매체는 분석했다.'
        )
        shipping_core = (
            '장금상선은 9월 호르무즈 통과 원유 1억560만배럴(전체 2억8630만배럴의 약 37%)을 '
            '운송해 2~4위 합산 9730만배럴을 웃돌았다.'
        )
        airline_title = '아메리칸항공 "유가 내려도 항공료 안 내려"…내년 추가인상 전망도'
        airline_body = (
            '미국 아메리칸항공은 국제 유가가 떨어지더라도 항공 운임은 이란 전쟁 이전 수준으로 돌아가지 않을 것이라고 경고했다. '
            '미국 아메리칸항공은 연료 가격이 내려도 항공 운임은 대체로 지금 수준에 머물 것이라고 밝혔다. '
            '항공유 가격 상승으로 3분기에만 19억 달러(약 2조 5100억 원)의 추가 비용이 발생하면서 '
            '연간 실적 전망을 주당 1~1.60달러 손실로 낮췄다.'
        )
        airline_core = (
            '아메리칸항공은 3분기 항공유 추가비용 19억달러로 연간 주당 1~1.60달러 손실 전망으로 낮췄고, '
            '유가가 내려도 운임은 현 수준을 유지한다고 밝혔다.'
        )
        meta_title = '메타 시총 1240억달러 증발…AI 투자 불안에 나스닥 급락·국채 급등'
        meta_body = (
            '메타의 대규모 AI 투자자금 조달 계획이 미국 기술주 급락과 국채 가격 급등을 촉발했다. '
            '메타는 향후 수년에 걸쳐 AI 투자에 필요한 수천억 달러의 자금을 조달해야 한다고 밝힌 뒤 '
            '주가가 7.0% 급락했다.'
        )
        meta_core = '메타는 AI 투자자금 조달 부담이 커진 뒤 주가가 7% 급락했고, 시가총액 1240억달러가 증발했다.'

        cases = (
            (shipping_title, shipping_body, shipping_core, 'https://www.newsis.com/view/NISX20261023_0003838927', '37%'),
            (airline_title, airline_body, airline_core, 'https://www.news1.kr/world/usa-canada/6329592', '19억'),
            (meta_title, meta_body, meta_core, 'https://www.hankyung.com/article/202610230174i', '7.0%'),
        )
        for title, body, expected, url, evidence_metric in cases:
            item = alert(title, body, url)
            item['published'] = '2026-10-23T17:00:00+09:00'
            with self.subTest(title=title):
                audit = radar.source_market_materiality(item)
                self.assertEqual(audit['disposition'], 'keep', audit)
                self.assertEqual(audit['priority'], 3, audit)
                self.assertEqual(audit['news_value_rank'], 4, audit)
                self.assertTrue(audit['equity_publication']['eligible'], audit)
                self.assertIn(evidence_metric, audit['evidence'][0]['source_excerpt'])
                self.assertEqual(radar.verified_alert_core(item, title), expected)
                self.assertEqual(radar.source_core_fact_errors({**item, 'telegram_core_fact': expected}), [])
                with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=NOW):
                    selected = radar.quality_display_alerts([item], 5)
                self.assertEqual(len(selected), 1, selected)
                self.assertEqual(selected[0]['telegram_core_fact'], expected)

        shipping = alert(shipping_title, shipping_body, cases[0][3])
        shipping_reprint = alert('호르무즈 원유 37% 실어 나른 장금상선…2~4위보다 운송량 많아', shipping_body, cases[0][3])
        self.assertEqual(materiality.source_event_identity(shipping), materiality.source_event_identity(shipping_reprint))
        self.assertNotEqual(
            materiality.source_event_identity(shipping),
            materiality.source_event_identity({**shipping, 'source_body': shipping_body.replace('37%', '38%')}),
        )

        airline = alert(airline_title, airline_body, cases[1][3])
        airline_reprint = alert('아메리칸항공, 연료비 부담에 연간 적자 전망…항공료는 유지', airline_body, cases[1][3])
        self.assertEqual(materiality.source_event_identity(airline), materiality.source_event_identity(airline_reprint))
        self.assertNotEqual(
            materiality.source_event_identity(airline),
            materiality.source_event_identity({**airline, 'source_body': airline_body.replace('19억 달러', '20억 달러')}),
        )

        meta = alert(meta_title, meta_body, cases[2][3])
        meta_reprint = alert('메타 주가 7% 하락…AI 투자 조달 우려에 시총 1240억달러 감소', meta_body, cases[2][3])
        self.assertEqual(materiality.source_event_identity(meta), materiality.source_event_identity(meta_reprint))
        self.assertNotEqual(
            materiality.source_event_identity(meta),
            materiality.source_event_identity({**meta, 'source_title': meta_title.replace('1240억달러', '1200억달러')}),
        )

    def test_unquantified_sector_commentary_is_blocked_but_major_executive_supply_signal_survives(self):
        weak = alert(
            '증권가 "AI 반도체 슈퍼사이클 더 간다"…삼전닉스 주목',
            '증권가 관계자는 AI 투자 확대가 이어질 것으로 보고 삼성전자와 SK하이닉스의 실적 개선이 계속될 것이라고 전망했다.',
        )
        weak_audit = {
            'evidence': [{
                'kind': 'sector_demand_outlook',
                'stage': 'early_signal',
                'source_excerpt': 'AI 투자 확대가 이어질 것으로 보고 메모리 수요가 늘어날 것이라고 전망했다.',
            }],
        }
        leader = alert(
            '젠슨 황 "2029년 메모리 공급과잉 없다"…中 CXMT엔 "열린 마음"',
            '젠슨 황 엔비디아 최고경영자(CEO)가 인공지능(AI) 데이터센터의 메모리 수요가 계속 늘어날 것이라며 '
            '2029년 메모리 공급과잉 우려를 일축했다.',
        )
        leader_audit = {
            'evidence': [
                {'kind': 'sector_demand_outlook', 'stage': 'early_signal',
                 'source_excerpt': '엔비디아 CEO가 메모리 수요 증가와 2029년 공급과잉 우려를 언급했다.'},
                {'kind': 'technology_or_clinical_stage', 'stage': 'early_signal',
                 'source_excerpt': '엔비디아 CEO가 메모리 수요 증가와 2029년 공급과잉 우려를 언급했다.'},
            ],
        }
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            with patch.object(radar, 'source_market_materiality', return_value=weak_audit):
                self.assertEqual(
                    radar.live_nonactionable_outlook_reason(weak),
                    'unquantified_commentary_or_forecast_without_new_market_fact',
                )
            with patch.object(radar, 'source_market_materiality', return_value=leader_audit):
                self.assertEqual(radar.live_nonactionable_outlook_reason(leader), '')

    def test_verified_strategic_meetings_and_specific_supply_milestones_survive_outlook_floor(self):
        soft_audit = {
            'evidence': [{
                'kind': 'customer_discussions',
                'stage': 'early_signal',
                'source_excerpt': '구체적인 계약이나 물량은 공개되지 않았습니다.',
            }],
        }
        cases = (
            (
                '이재용, 오픈AI 본사서 샘 올트먼 만났다',
                '이재용 삼성전자 회장과 샘 올트먼 오픈AI CEO가 만나 HBM·D램·첨단 파운드리 협력 가능성을 논의했다. '
                '구체적인 계약이나 공급 물량은 공개되지 않았다.',
            ),
            (
                '정의선, 엔비디아 본사서 젠슨 황과 회동',
                '정의선 현대차그룹 회장과 젠슨 황 엔비디아 CEO가 만났다. '
                '두 사람은 자율주행·로봇·제조 AI 협력 방향을 논의했으며 신규 공급계약은 발표하지 않았다.',
            ),
            (
                '애플, 아이폰에 CXMT칩 테스트',
                '애플이 아이폰용 메모리 공급망 평가 과정에서 CXMT의 D램을 테스트하고 있다. '
                '양산 채택이나 공급계약은 아직 확인되지 않았다.',
            ),
            (
                '엔비디아, 루빈 울트라 HBM4E 12단 사양 하향 검토',
                '엔비디아가 루빈 울트라 가속기에 적용할 HBM4E 12단 사양을 낮추는 방안을 검토 중이다. '
                '최종 사양과 공급사 배정은 확정되지 않았다.',
            ),
            (
                'SK하이닉스, 미국 인디애나 첨단패키징 팹 27일 착공',
                'SK하이닉스는 미국 인디애나주 첨단패키징 팹을 27일 착공하고 2028년 하반기 양산을 목표로 한다.',
            ),
        )
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            for index, (title, body) in enumerate(cases):
                item = alert(title, body, f'https://example.com/verified-market-milestone-{index}')
                with self.subTest(title=title), patch.object(
                    radar, 'source_market_materiality', return_value=soft_audit,
                ):
                    self.assertEqual(radar.live_nonactionable_outlook_reason(item), '')

            generic = alert(
                'K기업들, 엔비디아와 AI 반도체 생태계 협력 확대',
                '국내 기업들이 엔비디아와 AI 반도체 및 인프라 협력을 확대할 전망이다.',
            )
            with patch.object(radar, 'source_market_materiality', return_value=soft_audit):
                self.assertEqual(
                    radar.live_nonactionable_outlook_reason(generic),
                    'unquantified_commentary_or_forecast_without_new_market_fact',
                )

    def test_solidigm_ipo_withdrawal_reprints_dedupe_but_stage_change_survives(self):
        prepared = {
            'source_title': '솔리다임, 美 상장 추진…주관사단 선정',
            'source_body': 'SK하이닉스 자회사 솔리다임은 내년 미국 증시 상장을 추진하기 위해 주관사단을 선정했다.',
            'body_verified': True,
            'published': '2026-10-08T12:00:00+09:00',
        }
        withdrawal_body = (
            'SK하이닉스는 자회사 솔리다임의 생산능력 확대와 경쟁력 강화를 위해 다양한 자금조달 방안을 검토해 왔으나 '
            '현재로서는 미국 증시 상장을 추진하지 않기로 했다고 밝혔다.'
        )
        withdrawal_a = {
            **prepared,
            'source_title': 'SK하이닉스, 손자회사 솔리다임 미국 증시 상장 철회',
            'source_body': withdrawal_body,
            'published': '2026-10-23T10:00:00+09:00',
        }
        withdrawal_b = {
            **withdrawal_a,
            'source_title': '솔리다임 상장 검토 중단…SK하이닉스, 대체 자금조달 모색',
            'source_body': withdrawal_body.replace('추진하지 않기로 했다고 밝혔다', '상장 검토를 중단했다고 밝혔다'),
            'published': '2026-10-23T10:05:00+09:00',
        }
        prepared_identity = materiality.source_event_identity(prepared)
        withdrawn_identity = materiality.source_event_identity(withdrawal_a)
        self.assertTrue(prepared_identity.startswith('source_event:v2:solidigm_ipo:'))
        self.assertTrue(withdrawn_identity.startswith('source_event:v2:solidigm_ipo:'))
        self.assertNotEqual(prepared_identity, withdrawn_identity)
        self.assertEqual(withdrawn_identity, materiality.source_event_identity(withdrawal_b))
        title_only_withdrawal = {**withdrawal_a, 'body_verified': False}
        self.assertEqual(materiality.source_event_identity(title_only_withdrawal), withdrawn_identity)

        now = dt.datetime(2026, 10, 23, 10, 10, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        first = alert(withdrawal_a['source_title'], withdrawal_a['source_body'],
                      'https://www.etnews.com/20261023000005')
        second = alert(withdrawal_b['source_title'], withdrawal_b['source_body'],
                       'https://www.yna.co.kr/view/AKR20261023030400008')
        first['published'] = withdrawal_a['published']
        second['published'] = withdrawal_b['published']
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=now):
            selected = radar.quality_display_alerts([first, second], 5)
        self.assertEqual(len(selected), 1, selected)
        self.assertEqual(materiality.source_event_identity(selected[0]), withdrawn_identity)

        unverified = alert(withdrawal_a['source_title'], withdrawal_a['source_body'],
                           'https://www.etnews.com/20261023000005')
        unverified['body_verified'] = False
        unverified['source_body'] = ''
        unverified['source_abstract'] = ''
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=now):
            self.assertEqual(radar.quality_display_alerts([unverified], 5), [])

    def test_attributed_us_russia_europe_gas_sales_exploration_is_early_not_confirmed(self):
        title = 'Reuters: 미국과 러시아, 우크라이나 전쟁 중 유럽 가스 판매 모색'
        body = (
            '소식통에 따르면 우크라이나 전쟁 중 미국과 러시아가 유럽에 대한 천연가스 판매를 모색하고 있다. '
            '현재 공개된 보도에는 판매 계약, 확정 물량, 구매자, 공급 일정이 제시되지 않았다.'
        )
        assessment = materiality.assess(title, body, published='2026-10-08T16:16:00+09:00')
        self.assertEqual(assessment['disposition'], 'keep', assessment)
        evidence = [item for item in assessment['evidence']
                    if item['kind'] == 'energy_geopolitics_or_supply_risk']
        self.assertTrue(evidence, assessment)
        self.assertTrue(all(item['stage'] == 'early_signal' for item in evidence), evidence)
        publication = materiality.equity_publication_assessment(
            title, assessment['evidence'], body=body, published='2026-10-08T16:16:00+09:00',
        )
        self.assertTrue(publication['eligible'], publication)

        unattributed = materiality.assess(
            '미국과 러시아의 유럽 가스 판매 가능성',
            '미국과 러시아가 유럽 가스 판매를 모색하고 있다.',
            published='2026-10-08T16:16:00+09:00',
        )
        self.assertFalse(any(item['kind'] == 'energy_geopolitics_or_supply_risk'
                             for item in unattributed['evidence']), unattributed)

    def test_lg_energy_quarterly_recap_dedupes_q_alias_and_drops_related_story_cards(self):
        published = '2026-10-08T09:33:00+09:00'
        source_a = (
            'LG에너지솔루션이 올해 3분기 9조6000억원이 넘는 매출을 올리며 분기 기준 역대 최대 실적을 달성했다. '
            'LG에너지솔루션은 연결 기준 올해 3분기 매출 9조6434억원, 영업이익 7560억원을 '
            '기록한 것으로 잠정 집계됐다고 8일 공시했다.'
        )
        source_b = (
            'LG에너지솔루션은 연결 기준 3분기 매출 9조6434억원, 영업이익 7560억원을 '
            '기록했다고 8일 잠정 공시했다.\n'
            '새역사 쓰는 삼성전자, 전세계 테크기업 최초 분기 영업익 100조\n'
            'https://biz.heraldcorp.com/article/10896438\n'
            '[단독] 현대차, 파업에 신형 투싼 양산 계획 연기\n'
            'https://biz.heraldcorp.com/article/10894857\n'
            'eyre@heraldcorp.com'
        )
        title_a = "LG엔솔, 3Q 매출 9.6조 '역대 최대'…ESS·전기차 쌍끌이 [종합]"
        title_b = 'LG엔솔, 3분기 매출 9.6조 분기 사상 최대…영업익도 어닝 서프라이즈'
        first = {**alert(title_a, source_a, 'https://www.etoday.co.kr/news/view/2633734'),
                 'published': published,
                 'telegram_core_fact': 'LG에너지솔루션은 연결 기준 올해 3분기 매출 9조6434억원, 영업이익 7560억원을 기록했다고 공시했다.'}
        second = {**alert(title_b, source_b, 'https://biz.heraldcorp.com/article/10896460'),
                  'published': published,
                  'telegram_core_fact': 'LG에너지솔루션은 연결 기준 3분기 매출 9조6434억원, 영업이익 7560억원을 기록했다고 8일 잠정 공시했다.'}

        first_observation = materiality.quarterly_earnings_release_observation(first)
        second_observation = materiality.quarterly_earnings_release_observation(second)
        self.assertEqual(first_observation, second_observation)
        self.assertEqual(first_observation['issuer'], 'LG에너지솔루션')
        self.assertEqual(first_observation['amount_won'], '756000000000')
        self.assertEqual(materiality.source_event_identity(first), materiality.source_event_identity(second))
        self.assertNotIn('새역사 쓰는 삼성전자', materiality.source_article_body(source_b))
        self.assertNotIn('현대차, 파업', radar.article_summary_body(source_b))

        with patch.object(radar.base, 'kst_now', return_value=NOW):
            selected = radar.quality_display_alerts([first, second], 10)
        self.assertEqual(len(selected), 1)

    def test_kolmar_suncare_headline_core_does_not_borrow_earnings_from_article_tail(self):
        title = "한국콜마, 'K선케어' 글로벌 기준 만든다…개발·임상·생산 전 과정 경쟁력↑"
        body = (
            '기존 사람이 직접 제품을 펴 바르는 방식의 SPF 인체 적용 시험에 로봇 팔을 도입해 '
            '제품을 일정한 양과 두께로 도포할 수 있도록 했다. '
            '이를 통해 시험 편차를 줄이는 동시에 통상 한 달가량 소요되던 시험 기간을 '
            '이틀 수준으로 단축하고 비용도 절반 가까이 낮췄다는 설명이다. '
            '한국콜마의 올해 2분기 연결 기준 매출은 8613억원으로 전년 동기 대비 17.3% 증가했으며, '
            '영업이익은 1103억원으로 50.2% 늘었다.'
        )
        expected = ('한국콜마는 K선케어 SPF 인체시험에 로봇 팔을 도입해 시험 기간을 '
                    '약 한 달에서 이틀 수준으로 줄이고 비용도 절반 가까이 낮췄다.')
        self.assertEqual(radar.source_headline_event_fact(title, body), expected)
        item = {**alert(title, body), 'source_title': title, 'published': '2026-10-07T09:33:00+09:00'}
        self.assertEqual(radar.verified_alert_core(item, title), expected)
        wrong_core = '한국콜마 2분기 영업이익은 1103억원으로 전년비 17.3% 증가했습니다.'
        self.assertTrue(radar.source_core_fact_errors({**item, 'telegram_core_fact': wrong_core}))

    def test_market_radar_quality_filters_local_showcase_and_unfunded_research_but_keeps_execution(self):
        local_title = "울산시, 240억원 규모 '지역주도형 AI 대전환 사업' 성과공유회 | 연합뉴스"
        local_body = (
            "울산시는 240억여원 규모 지역 주도형 AI 대전환 사업 추진 경과를 점검하고자 성과공유회를 개최했다. "
            "AI와 기술 검증 지원을 받은 기업들의 매출 증가, 불량률 감소 등 성과가 소개됐다. "
            "국비 140억원을 포함해 총 240억6000만원을 들여 중소기업 지원 체계를 구축하고 있다."
        )
        local_evidence = [{
            'kind': 'earnings_or_guidance', 'stage': 'reported_change',
            'source_excerpt': '참여 기업 매출 증가·불량률 감소 성과 소개',
        }]
        local_result = materiality.equity_publication_assessment(
            local_title, local_evidence, body=local_body,
        )
        self.assertFalse(local_result['eligible'], local_result)
        self.assertEqual(local_result['reason'], 'local_program_showcase_without_named_issuer_result')

        local_contract = materiality.equity_publication_assessment(
            '울산시 AI 성과공유회…현대자동차, 제조설비 500억원 계약',
            [{'kind': 'commercial_order', 'stage': 'reported_change',
              'source_excerpt': '현대자동차는 AI 제조설비 500억원 공급계약을 체결했다.'}],
            body='울산시 성과공유회에서 현대자동차는 AI 제조설비 500억원 공급계약을 체결했다고 밝혔다.',
        )
        self.assertTrue(local_contract['eligible'], local_contract)

        research_title = '현대엔지니어링, 하이브리드 수전해 기술 개발…수소·에너지 사업 확대'
        research_body = (
            '현대엔지니어링이 재생에너지와 연계한 하이브리드 수전해 플랜트 기술 개발에 나선다. '
            '현대엔지니어링은 한국에너지기술평가원이 추진하는 국책과제에 참여한다고 밝혔다. '
            '이번 사업은 알칼라인과 PEM 수전해 방식을 결합한 플랜트를 구축하고 성능을 검증하는 프로젝트다. '
            '현대엔지니어링은 과거 보령 수소생산기지와 제주 5MW PEM 시스템 개발을 수행했다.'
        )
        research_evidence = [{
            'kind': 'technology_or_clinical_stage', 'stage': 'reported_change',
            'source_excerpt': '현대엔지니어링은 국책과제에 참여한다고 밝혔다.',
        }]
        research_result = materiality.equity_publication_assessment(
            research_title, research_evidence, body=research_body,
        )
        self.assertFalse(research_result['eligible'], research_result)
        self.assertEqual(
            research_result['reason'],
            'unfunded_research_participation_without_commercial_or_measured_milestone',
        )

        funded_result = materiality.equity_publication_assessment(
            '현대엔지니어링, 하이브리드 수전해 국책과제 선정…연구비 80억원 확정',
            research_evidence,
            body=(research_body + ' 현대엔지니어링 연구개발비 80억원이 확정돼 연구기관에 배정됐다.'),
        )
        self.assertTrue(funded_result['eligible'], funded_result)

    def test_local_mayor_vision_interview_needs_funded_policy_or_issuer_execution(self):
        title = '[인터뷰]심재국 평창군수 "평창형 기본소득으로 군민 삶 변화"'
        body = (
            '[평창=뉴시스] 민선9기 출범 100일을 맞은 심재국 강원 평창군수는 군정 방향으로 소득 기반 성장을 제시했다. '
            '지역경제 규모를 키워 농업인의 생산비 부담을 낮추고 소상공인 매출과 일자리를 늘리겠다는 구상이다. '
            "65개 공약 중 가장 먼저 성과를 내고 싶은 사업은 '평창형 군민 기본소득'이다. "
            '농어촌 기본소득 시범사업 등 국비 공모에 대응하고 강원특별자치도와 협의해 국·도비 확보에 힘쓰겠다고 밝혔다. '
            '유휴 군유지를 활용한 풍력·태양광 사업도 주민 의견과 인허가를 거쳐 추진할 계획이다. '
            '실제 수익이 발생하기까지 시간이 필요한 만큼 지급 시기를 약속하지 않았다. '
            '체류형 관광, 청년 일자리와 주거 지원을 추진하겠다는 계획도 제시했다.'
        )
        evidence = [
            {'kind': 'physical_supply_or_capacity', 'stage': 'reported_change',
             'source_excerpt': '농업인은 생산비와 일손 걱정을 덜고 소상공인은 관광객 증가가 매출로 이어진다는 구상이다.'},
            {'kind': 'policy_scope_or_stage', 'stage': 'early_signal',
             'source_excerpt': '국·도비 지원은 선정 절차가 필요하고 에너지 사업도 주민 의견 수렴과 인허가를 거쳐야 수익이 발생한다.'},
            {'kind': 'earnings_or_guidance', 'stage': 'reported_change',
             'source_excerpt': '소상공인 매출과 일자리를 늘리겠다는 계획을 밝혔다.'},
        ]
        result = materiality.equity_publication_assessment(title, evidence, body=body)
        self.assertFalse(result['eligible'], result)
        self.assertEqual(
            result['reason'],
            'local_official_interview_without_funded_policy_or_issuer_execution',
        )

        funded_policy = materiality.equity_publication_assessment(
            title, evidence,
            body=body + ' 평창군의회는 관련 조례를 의결했고 사업비 80억원을 2027년도 예산에 편성했다.',
        )
        self.assertTrue(funded_policy['eligible'], funded_policy)

        company_order = materiality.equity_publication_assessment(
            title,
            evidence + [{'kind': 'commercial_order', 'stage': 'reported_change',
                         'source_excerpt': '현대자동차는 제조 설비 500억원 공급계약을 체결했다.'}],
            body=body + ' 현대자동차는 제조 설비 500억원 공급계약을 체결했다.',
        )
        self.assertTrue(company_order['eligible'], company_order)

    def test_live_radar_cores_use_headline_linked_etf_macro_and_construction_facts(self):
        etf_title = '상장 첫날 개인 58억 샀다…SOL 글로벌DRAM반도체플러스 ETF, 하반기 1위'
        etf_body = (
            '신한자산운용은 SOL 글로벌DRAM반도체플러스 ETF가 하반기 신규 상장한 반도체 ETF 가운데 '
            '상장 첫날 개인 순매수 1위를 기록했다고 8일 밝혔다. 한국거래소에 따르면 상장일인 전날 '
            '개인투자자는 이 상품을 약 58억원 순매수했다. 올해 하반기 국내 증시에 신규 상장한 반도체 ETF 8종 가운데 '
            '상장 첫날 기준 가장 큰 규모다. 퇴직연금 계좌를 통한 매수분까지 포함하면 약 110억원의 '
            '자금이 유입됐다는 게 신한자산운용의 설명이다.'
        )
        self.assertEqual(
            radar.source_headline_event_fact(etf_title, etf_body),
            '한국거래소 기준 상장 첫날 개인 순매수는 58억원으로, 하반기 신규 반도체 ETF 8종 중 최대였다. 퇴직연금 매수 포함 유입액은 110억원이다.',
        )

    def test_oct8_radar_uses_headline_facts_and_downgrades_small_single_etf_flow(self):
        etf_title = "'SOL 글로벌DRAM반도체플러스'ETF, 상장일 개인순매수 몰렸다"
        etf_body = (
            "신한자산운용은 'SOL 글로벌DRAM반도체플러스(9,655원 ▼10 -0.1%)' ETF가 올해 하반기 신규 상장한 "
            '반도체 ETF 중 상장일 개인투자자 순매수 1위를 기록했다고 밝혔다. 한국거래소에 따르면 SOL 글로벌DRAM반도체플러스의 '
            '상장일인 지난 7일 개인투자자 순매수 금액은 약 58억원을 기록했다. 이는 올해 하반기 국내 증시에 신규 상장한 '
            '반도체 ETF 8개의 상장 첫날 개인 순매수액 중 가장 큰 규모다. 퇴직연금 계좌를 통한 매수분을 포함하면 '
            '약 110억원의 자금이 유입됐다는 게 신한자산운용의 설명이다. 신한자산운용은 SOL 글로벌DRAM반도체플러스 ETF의 '
            '신규 상장을 기념해 오는 30일까지 순매수 인증 이벤트를 진행한다.'
        )
        summary = radar.source_headline_event_fact(etf_title, etf_body)
        self.assertIn('개인 순매수는 58억원', summary)
        self.assertIn('퇴직연금 매수 포함 유입액은 110억원', summary)
        self.assertNotIn('인증 이벤트', summary)
        market = materiality.assess(etf_title, etf_body)
        self.assertLess(market['priority'], 2, market)
        self.assertEqual(market['scope_note'], 'single_etf_listing_day_flow_below_market_scale')
        wrong = alert(etf_title, etf_body)
        wrong['telegram_core_fact'] = '신한자산운용은 신규 상장을 기념해 순매수 인증 이벤트를 진행한다.'
        self.assertIn('promotional_tail_not_headline_market_fact', radar.source_core_fact_errors(wrong))

    def test_oct8_energy_and_samsung_cores_preserve_the_reported_market_facts(self):
        samsung_title = '메모리 대호황 올라탄 삼성…엔비디아 넘어 영업익 세계1위 눈앞'
        samsung_body = (
            '삼성전자가 올해 3분기 잠정 영업이익 107조4천억원을 거두며 분기 영업이익 100조원을 넘겼다. '
            '삼성전자는 8일 공시를 통해 올해 3분기 연결 기준 매출 195조원, 영업이익 107조4천억원을 기록했다고 밝혔다.'
        )
        samsung_core = radar.source_headline_event_fact(samsung_title, samsung_body)
        self.assertEqual(
            samsung_core,
            '삼성전자의 올해 3분기 잠정 실적은 매출 195조원, 영업이익 107조4천억원이다.',
        )
        self.assertFalse(radar.source_core_fact_errors({
            **alert(samsung_title, samsung_body), 'telegram_core_fact': samsung_core,
        }))

        iea_title = 'IEA "경유 필요하면 추가 방출…비축량 2억 배럴" | 연합뉴스'
        iea_body = (
            '국제에너지기구(IEA)는 3월 방출 합의한 비축유 4억 배럴 중 3억2천500만 배럴을 방출했다고 밝혔다. '
            '회원국들은 경유 2억 배럴 이상을 포함해 약 11억 배럴을 비축하고 있으며 필요하면 비축유를 시장에 '
            '추가로 방출할 준비가 됐다고 밝혔다. G7은 경유와 원유 등 1억 배럴을 4개월 동안 공동 방출하기로 했지만 '
            '기존 약속과 별도인지 설명하지 않았다.'
        )
        iea_core = radar.iea_existing_stock_release_core(iea_title, iea_body)
        self.assertIn('3억2500만 배럴을 방출', iea_core)
        self.assertIn('경유 2억 배럴 이상', iea_core)
        self.assertIn('별도인지 불분명하다', iea_core)
        self.assertFalse(radar.source_core_fact_errors({
            **alert(iea_title, iea_body), 'telegram_core_fact': iea_core,
        }))

        iraq_title = '이라크산 원유 시리아 통해 육로수송…호르무즈 우회 | 연합뉴스'
        iraq_body = (
            '이라크는 원유를 실은 첫 트럭 행렬이 10월 중순까지 시리아에 도착하길 바란다. '
            '원유 수송 트럭은 하루 1천 대 이상이 될 것으로 예상된다. 트럭 1대가 약 220배럴을 운반하며, '
            '이는 지난달 이라크 전체 원유 수출 하루 평균 약 270만배럴 가운데 작은 비중이다.'
        )
        iraq_core = radar.iraq_syria_oil_route_core(iraq_title, iraq_body)
        self.assertIn('하루 1천대 이상', iraq_core)
        self.assertIn('대당 약 220배럴', iraq_core)
        self.assertIn('270만배럴/일', iraq_core)
        self.assertFalse(radar.source_core_fact_errors({
            **alert(iraq_title, iraq_body), 'telegram_core_fact': iraq_core,
        }))

        macro_title = '[속보] 반도체 호황…8월 경상수지 461억1000만달러 흑자 역대 2위'
        macro_body = (
            '한국은행이 발표한 2026년 8월 국제수지 잠정치에 따르면 8월 경상수지는 '
            '461억1000만달러 흑자로 집계됐다. 흑자 규모로는 역대 2위다. '
            '수출(1048억달러)도 1년 전보다 82.1% 증가했다.'
        )
        macro_core = radar.source_headline_event_fact(macro_title, macro_body)
        self.assertIn('8월 경상수지는 461억1000만달러 흑자(역대 2위)', macro_core)
        self.assertIn('수출은 1048억달러로 전년 대비 82.1% 증가', macro_core)

        construction_title = "신안산선 붕괴 4662억 '청구서'…영업정지에도 수주는 계속"
        construction_body = (
            '4662억원. 올해 상반기 말 포스코이앤씨가 장부에 쌓아둔 충당부채 규모다. '
            '신안산선 붕괴사고에 따른 재시공 비용 등 예상 손실을 반영했다. '
            '전체 충당부채 규모는 올해 상반기 말 4662억원으로 줄었지만 공사손실충당부채는 '
            '같은 기간 1147억원에서 1224억원으로 늘었다.'
        )
        construction_core = radar.source_headline_event_fact(construction_title, construction_body)
        self.assertEqual(
            construction_core,
            '포스코이앤씨의 상반기 말 충당부채는 4662억원; 신안산선 공사손실충당부채는 작년 말 1147억원에서 1224억원으로 늘었다.',
        )

    def test_verified_quarterly_earnings_alias_requires_matching_prior_receipt(self):
        proof = next(item for item in json.loads(telegram.VERIFIED_EVENT_ALIAS_PATH.read_text(encoding='utf-8'))['entries']
                     if item['message_id'] == 2388 and item['source_title'].startswith('LG전자 3분기'))
        receipt = {'link': proof['link'], 'title': proof['source_title'],
                   'first_seen_kst': '2026-10-07T12:49:00+09:00',
                   'source_body_digest': proof['source_body_digest'],
                   'lanes': {'live': '2026-10-07T12:49:00+09:00'}}
        key = 'event:' + telegram.digest_seen(proof['source_event_identity'])
        for original, expected in ((receipt, True),
                                   ({**receipt, 'source_body_digest': '0' * 64}, False),
                                   ({**receipt, 'link': 'https://example.com/other'}, False)):
            with self.subTest(expected=expected, original=original):
                state = {'seen': {'link:prior': dict(original)}}
                telegram.migrate_seen_verified_event_aliases(state)
                self.assertEqual(key in state['seen'], expected)
                if expected:
                    self.assertEqual(state['seen'][key]['event_alias_evidence_message_id'], 2388)

    def test_lithium_downstream_target_is_read_from_the_source(self):
        title = '포스코, 아르헨티나서 리튬 5만t 생산체제 구축 눈앞'
        body = ('포스코홀딩스는 6일 아르헨티나 염수리튬 2공장 상공정 준공식을 개최했다고 밝혔다. '
                '2공장 상공정은 연간 2만3000t의 탄산리튬 생산능력을 갖췄다. '
                '아르헨티나 현지 생산능력은 연간 4만8000t으로 늘어난다. '
                '2027년 국내 하공정과 연계한다. '
                '총 5만t 규모의 염수 기반 수산화리튬 생산체제를 구축하게 된다.')
        core = radar.source_headline_event_fact(title, body)
        self.assertIn('2만3000t', core)
        self.assertIn('4만8000t', core)
        self.assertIn('5만t 체제', core)
        updated = radar.source_headline_event_fact(title, body.replace('총 5만t 규모', '총 6만t 규모'))
        self.assertIn('6만t 체제', updated)
        self.assertNotIn('5만t 체제', updated)

    def test_october_7_live_artifact_keeps_source_bound_market_facts(self):
        company_cash_title = '반도체 호황에 기업 여윳돈 67조…역대 최대'
        company_cash_body = ('반도체 호황으로 기업들의 여유 자금이 불어나면서 2분기 국내 비금융 기업의 순자금 운용 규모가 역대 최대를 기록했다. '
                             '2분기 비금융 기업의 순운용은 67조 1000억원으로 전분기보다 46조 2000억원 증가했다. '
                             '2009년 통계 작성 이후 최대치다. 기업의 금융기관 예치금도 급증했다.')
        company_cash_core = radar.source_headline_event_fact(company_cash_title, company_cash_body)
        for fact in ('비금융기업', '67조1000억원', '46조2000억원', '반도체 호황'):
            self.assertIn(fact, company_cash_core)
        self.assertNotIn('가계의 국내주식 순취득액', company_cash_core)
        self.assertTrue(radar.core_sentence_is_complete(company_cash_core))

        amd_title = '정부, AMD와 국산 AI 반도체 생태계 키운다…이기종 컴퓨팅 협력 확대'
        amd_body = ('과기정통부는 AMD와 이기종 AI 컴퓨팅 인프라 구축 협력을 통해 국산 NPU 기업들을 지원한다. '
                    '내년에는 국산 NPU 지원을 기존 칩 단위에서 대규모 풀스택 인프라 구축으로 확대할 계획이다. '
                    'AMD는 한국에서의 AI 생태계를 확대하기 위해 연내 AMD AI연구센터를 마련하고 '
                    '수백명에 달하는 인재들을 모실 계획이라고 밝혔다.')
        amd_core = radar.source_headline_event_fact(amd_title, amd_body)
        for fact in ('과기정통부와 AMD', 'CPU·GPU·국산 NPU', 'AI 인프라', '연내 국내 AI연구센터', '수백명 채용'):
            self.assertIn(fact, amd_core)
        self.assertTrue(radar.core_sentence_is_complete(amd_core))

        lithium_title = '포스코, 아르헨티나 리튬 2공장 준공…연 5만t 생산체제 | 연합뉴스'
        lithium_body = ('포스코홀딩스가 아르헨티나 염수리튬 2공장 상공정을 준공하며 연산 5만t 규모의 '
                        '수산화리튬 생산 체제를 구축했다. 2공장 상공정은 연간 2만3천t의 탄산리튬 생산능력을 갖췄다. '
                        '아르헨티나 현지의 연간 리튬 생산 능력은 총 4만8천t으로 확대된다. '
                        '여기서 생산된 탄산리튬은 내년 준공 예정인 전남 율촌산업단지 하공정으로 운송돼 '
                        '연간 2만5천t 규모의 배터리용 수산화리튬으로 전환된다. '
                        '기존 물량과 합치면 총 5만t 규모의 독자적인 염수 기반 수산화리튬 생산 체제를 완성하게 된다.')
        lithium_core = radar.source_headline_event_fact(lithium_title, lithium_body)
        for fact in ('2만3천t', '4만8천t', '내년', '5만t'):
            self.assertIn(fact, lithium_core)
        self.assertTrue(radar.core_sentence_is_complete(lithium_core))

        emera_title = '에메라, 캐나디언유틸리티스 143억 달러 인수 합의'
        emera_body = ('에메라(EMA)가 캐나디언유틸리티스(Canadian Utilities) 발행주식 전량을 약 143억 달러 규모의 '
                      '전액 주식 교환 방식으로 인수하는 최종 계약을 체결했으며, 합병 법인의 예상 기업가치는 약 720억 달러다. '
                      '회사는 2030년까지 총 320억 달러 규모의 설비투자를 집행할 계획이다.')
        emera_core = radar.source_headline_event_fact(emera_title, emera_body)
        self.assertIn('143억 달러', emera_core)
        self.assertIn('전액 주식교환', emera_core)
        self.assertIn('320억 달러', emera_core)
        self.assertTrue(radar.core_sentence_is_complete(emera_core))
        emera_conversion = radar.build_alert_fx_conversion(
            {'source_title': emera_title, 'telegram_core_fact': emera_core},
            {'rates': {'USD': {'value': 1338.78, 'status': '일일 기준',
                               'reference_time_kst': '2026-10-06', 'source': 'test',
                               'url': 'https://example.com/fx'}}},
            dt.datetime(2026, 10, 7, 13, 22, tzinfo=dt.timezone(dt.timedelta(hours=9))),
        )
        emera_converted = radar.compact_converted_core(emera_core, emera_conversion)
        self.assertIn('143억 달러(약 ', emera_converted)
        self.assertIn('320억 달러(약 ', emera_converted)
        self.assertTrue(radar.core_sentence_is_complete(emera_converted))

        gi_title = '지아이이노베이션 GI-301, 일본 임상 2상 진입…10월 첫 환자 투약'
        gi_body = ('지아이이노베이션은 2023년 일본 마루호에 기술이전한 알레르기 치료제 GI-301의 일본 임상 2상 첫 환자 투약이 '
                   '10월 중 시작될 예정이라고 7일 밝혔다. 이에 따라 지아이이노베이션은 계약상 개발 마일스톤을 수령할 예정이다. '
                   '마루호는 만성특발성 두드러기 환자를 대상으로 한 임상 2상 IND를 지난 5월 일본 PMDA에 제출했으며, '
                   '양사는 2023년 기술이전 계약 체결 이후 정기적인 공동개발위원회를 통해 일본 개발 전략을 협의해왔다.')
        gi_core = radar.source_headline_event_fact(gi_title, gi_body)
        for fact in ('마루호', '5월 PMDA', '10월 중 첫 환자 투약', '개발 마일스톤'):
            self.assertIn(fact, gi_core)
        self.assertNotIn('2023년 협의', gi_core)
        self.assertTrue(radar.core_sentence_is_complete(gi_core))

        otec_title = '오텍캐리어, 글로벌 캐리어와 협력…AI 데이터센터 CDU 라인업 확대'
        otec_body = ('오텍캐리어는 글로벌 캐리어의 1.3메가와트급 65LL, 2.6㎿급 제품에 이어 프리쿨링 기능을 갖춘 65LC를 '
                     '국내 시장에 추가한다고 밝혔다. 2.6㎿급 제품 연내 인증도 추진하고 있다. '
                     "65LL은 엔비디아 마켓플레이스(NVIDIA Marketplace)에 'Product Qualified'로 등록됐다. "
                     '지난 8월 수도권 48㎿급 하이퍼스케일 데이터센터 공급사로 선정된 이력도 있다.')
        otec_core = radar.source_headline_event_fact(otec_title, otec_body)
        for fact in ('프리쿨링형 CDU 65LC', '65LL', 'Product Qualified', '2.6MW급', '신규 수주·매출액은 기사에 공개되지 않았다'):
            self.assertIn(fact, otec_core)
        self.assertNotIn('48㎿', otec_core)
        self.assertTrue(radar.core_sentence_is_complete(otec_core))

        semco_title = '삼성전기, 목표주가 상향…MLCC·FC-BGA 실적 개선 기대'
        semco_body = ('DS투자증권은 7일 삼성전기 목표주가를 260만원으로 올려 잡았다. '
                      '2026년·2027년 영업이익 추정치를 각각 2조1062억원·3조8362억원으로 높였다. '
                      '기존 추정치보다 각각 6.7%·23.7% 올린 수치다. '
                      'DS투자증권에 따르면 삼성전기 3분기 매출액·영업이익은 전년 동기보다 각각 34.1%·150.3% 늘어난 '
                      '3조8728억원·6516억원을 기록할 전망이다. 영업이익은 시장 전망치인 6214억원을 웃도는 수준이다.')
        semco_core = radar.source_headline_event_fact(semco_title, semco_body)
        for fact in ('목표주가를 260만원', '2조1062억원·3조8362억원', '6.7%·23.7%', '6516억원', '6214억원'):
            self.assertIn(fact, semco_core)
        self.assertTrue(radar.core_sentence_is_complete(semco_core))

        memory_title = '삼전닉스 3분기 실적 추정치 상향…우려보다 견조할 것'
        memory_body = ('대신증권은 삼성전자·SK하이닉스의 3분기 영업이익 전망치를 기존 106조원과 74조원에서 '
                       '110조원과 78조원으로 각각 상향 조정했다. 또한 삼성전자·SK하이닉스의 내년 영업이익 추정치를 '
                       '기존 549조원과 426조원에서 586조원과 449조원으로 각각 상향 조정했다.')
        memory_core = radar.source_headline_event_fact(memory_title, memory_body)
        for fact in ('삼성전자 106조원→110조원', 'SK하이닉스 74조원→78조원',
                     '549조원→586조원', '426조원→449조원'):
            self.assertIn(fact, memory_core)
        self.assertTrue(radar.core_sentence_is_complete(memory_core))

        gs_title = '골드만삭스 “삼성전자 8일 요동친다”…매도 요인 3개나 겹쳤다는데'
        gs_body = ('골드만삭스는 3분기 영업이익 전망치를 기존 112조원에서 106조원으로 약 5% 낮췄다. '
                   '반도체 ETF 7종이 8일 리밸런싱에 나선다. 삼성전자의 15조원 규모 자사주 매입은 '
                   '8일 전후로 마무리될 것으로 예상된다. 옵션 만기와 자사주 매입 효과 약화도 변수로 꼽혔다.')
        gs_core = radar.source_headline_event_fact(gs_title, gs_body)
        for fact in ('112조원', '106조원', 'ETF 7종', '옵션 만기', '15조원'):
            self.assertIn(fact, gs_core)
        self.assertTrue(radar.core_sentence_is_complete(gs_core))

        ukraine_title = '우크라 "한국이 러시아 도왔다"…외신 인용 韓비판 | 연합뉴스'
        ukraine_body = ('영국 일간 가디언은 지난 7∼8월 유조선 7척이 14차례에 나눠 총 17만6천톤 이상의 석유제품을 '
                        '한국에서 러시아 극동 지역으로 실어 날랐다고 보도했다. 유조선 중 3척은 영국과 EU의 대러 제재 대상이었다. '
                        '보도에 따르면 한국 외교부는 비전략 물자까지 포함해 수출 통제 대상을 확대해 엄격히 집행하고 있다고 밝혔다.')
        ukraine_core = radar.source_headline_event_fact(ukraine_title, ukraine_body)
        for fact in ('7~8월', '유조선 7척', '14차례', '17만6천t 이상', '3척', '영국·EU 제재', '외교부'):
            self.assertIn(fact, ukraine_core)
        self.assertTrue(radar.core_sentence_is_complete(ukraine_core))

    def test_live_publisher_rewrites_of_one_kftc_case_collapse_to_one_alert(self):
        titles_and_bodies = (
            ('전쟁 틈타 44조원대 유가담합…SK에너지·현대오일뱅크 심판대에',
             '국제유가가 불안정한 가운데 2개 정유사가 휘발유·경유·등유 가격정보를 공유하고 판매가격을 담합한 혐의가 공정거래위원회의 심판대에 올랐다. '
             '공정거래위원회가 심사보고서를 제출했다. SK에너지와 현대오일뱅크는 2022년 2월부터 2026년 3월까지 가격정보를 교환했고, 올해 3월 두 차례 가격을 담합한 혐의를 받는다. 관련 매출액은 약 44조1천억원으로 추산됐으며 위원회 최종 판단은 아직 나오지 않았다.'),
            ('SK에너지·HD현대오일뱅크 44조 정유 담합 심의…과징금 추산',
             '국제유가가 불안정한 가운데 2개 정유사가 휘발유·경유·등유 가격정보를 공유하고 판매가격을 담합한 혐의가 공정위 심판대에 올랐다. '
             '공정위는 SK에너지와 HD현대오일뱅크의 심사보고서를 위원회에 제출했다. 두 회사는 2022년 2월부터 2026년 3월까지 입금가 등 가격정보를 교환하고 올해 3월 가격을 담합한 혐의를 받는다. 관련 매출액은 44조1000억원이며 최종 제재는 확정되지 않았다.'),
            ('SK에너지·현대오일뱅크, 44조원대 유류 담합 혐의…공정위 제재 착수',
             '국제유가가 불안정한 가운데 2개 정유사가 휘발유·경유·등유 가격정보를 공유하고 판매가격을 담합한 혐의가 공정위 심판대에 올랐다. '
             '공정거래위원회가 SK에너지와 현대오일뱅크의 심사보고서를 위원회에 제출했다. 두 회사가 2022년 2월부터 2026년 3월까지 가격정보를 교환하고 올해 3월 두 차례 담합했다는 혐의이며 관련 매출액은 약 44조1000억원이다. 법 위반 여부와 제재 수위는 전원회의에서 결정된다.'),
        )
        candidates = [
            alert(title, body, f'https://example.com/kftc-{index}')
            for index, (title, body) in enumerate(titles_and_bodies, 1)
        ]
        expected = ('공정위 심사관은 SK에너지·현대오일뱅크가 약 4년간 유류 가격정보를 교환하고 올해 3월 두 차례 가격을 '
                    '담합했다는 혐의로 심의에 넘겼다. 관련 매출은 약 44.1조원이며 최종 위법 여부와 제재는 미확정이다.')
        for candidate in candidates:
            self.assertEqual(radar.korean_petroleum_cartel_event_theme(candidate),
                             radar.korean_petroleum_cartel_event_theme(candidates[0]))
            self.assertEqual(radar.source_headline_event_fact(candidate['source_title'], candidate['source_body']), expected)

        unrelated = alert(
            'SK에너지·현대오일뱅크, 별도 유통 담합 조사',
            '공정위가 두 회사의 2024년 유통계약 관련 조사를 시작했다. 휘발유·경유·등유 가격정보 교환 사건과는 별개다.',
        )
        self.assertEqual(radar.korean_petroleum_cartel_event_theme(unrelated), '')

        now = dt.datetime(2026, 10, 7, 14, 37, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=now):
            selected = radar.quality_display_alerts(candidates, 3)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]['telegram_core_fact'], expected)

    def test_live_radar_withholds_routine_items_and_keeps_material_revisions(self):
        now = dt.datetime(2026, 10, 7, 14, 37, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        cases = (
            ('model_mix_without_sales_volume_or_earnings',
             alert('KGM 액티언, 하이브리드 선택률 82%',
                   '구매 고객 가운데 하이브리드 선택률이 82%로 집계됐다.')),
            ('single_sponsor_cumulative_etf_promotion',
             alert("미래에셋 TIGER 미국 ETF, 연초 이후 개인 순매수 1조 돌파",
                   '세 ETF의 연초 이후 개인 순매수 합계가 1조원을 돌파했다고 밝혔다.')),
            ('routine_etf_product_listing_without_market_flow',
             alert("신한운용, 'SOL 글로벌DRAM반도체플러스 ETF' 신규 상장",
                   '신한자산운용은 글로벌 메모리 반도체 ETF를 유가증권시장에 상장했다고 밝혔다.')),
            ('multi_issuer_broker_opinion_without_revision',
             alert('SK證 “KB·신한·하나금융, 주주환원 50%대…금리 상승 수혜”',
                   'SK증권은 세 금융지주의 투자 매력이 높다고 평가했다.')),
            ('previous_session_market_close_recap',
             {**alert('코스피, 삼전·하닉 자사주 매입 종료 경계감에 약세[fn마감시황]',
                      '전 거래일 코스피가 약세로 마감했다.'),
              'published': '2026-10-06T15:30:00+09:00'}),
            ('unconfirmed_buyback_completion_commentary',
             alert("삼성전자, 자사주 매입 '일단 종료'…주가는 어떻게 되나",
                   '자사주 매입이 마무리된 것으로 알려지면서 단기 변동성이 커질 수 있다.')),
            ('local_official_milestone_without_business_execution',
             alert('우상호 지사 "취임 100일, 강원 변화 시작…기업 투자 가시화"',
                   '지사는 취임 100일 성과로 대기업 투자 유치와 관광 인프라 확충을 꼽았다.')),
            ('industry_member_survey_without_formal_regulatory_action',
             alert('역외IB, 국내 인가 없인 한국물 영업 제한…당국 의견수렴',
                   '금융투자협회가 회원사 의견을 취합한 결과 규제 강화에 반대하는 목소리는 없었다.')),
            ('standalone_customer_spend_kpi_without_business_scale',
             alert('엔키AX, AI챗 이용 확대…플랫폼 결제자당 평균 결제액 약 18% 상승',
                   '회사는 플랫폼 전체 결제단가 상승과 AI챗 이용 확대가 함께 나타나고 있다고 설명했다.')),
            ('minor_provisional_contract_without_award_value',
             alert('삼성SDS 합류한 LIG 컨소, KJCCS 우협 선정…내년 KCCS 수주전 채비',
                   'LIG시스템 컨소시엄이 방사청의 KJCCS 경미한 성능개량 사업 우선협상대상자로 선정됐다.')),
            ('stock_rally_commentary_without_quantified_operating_change',
             alert('AI 에이전트 뜨자 CPU도 재부상…AMD·인텔 한 달 새 32%·21%↑',
                   'AMD 임원은 AI 에이전트 논의가 달라져 CPU 판매가 늘어날 것으로 전망했다.')),
            ('retrospective_agricultural_hearing_without_new_market_action',
             alert('송미령 "산란계협회, 경고에도 가격 고시…농가 비판 과해"',
                   '농식품부 국정감사에서 설립허가 취소를 다뤘다. 지난해 6월 15일 공정위 조사를 의뢰했고 올해 5월 14일 담합 결정이 있었다.')),
            ('regional_finance_initiative_below_market_scale',
             alert('NH농협금융, 전남·광주 전략산업 지원 확대…금융허브 신설',
                   '지역 보증기관에 총 50억원 규모의 특별출연을 추진한다.')),
            ('single_vehicle_municipal_pilot_without_priced_order',
             alert('에이투지, 광명시 자율주행 버스 시범운행…철산역 연결',
                   '투입 차량은 자율주행 버스 1대로, 올해 12월까지 시범운행한다.')),
            ('public_broadcaster_drama_audit_anonymized_counterparties',
             alert('감사원 "KBS, 드라마 제작비 집행 확인 안 해…출연료 부풀려 차액 빼돌려"',
                   '한국방송공사(KBS)는 A업체 등 2개 업체와 드라마 외주제작 계약(KBS 지급 제작비 95억원)을 체결한 후 '
                   'A업체에 선급금 20억원을 지급했다. B업체는 제작비 정산 과정에 등장했다.')),
            ('foreign_affiliate_pipe_ticker_change_with_dilution_risk',
             alert('위스키 인터내셔널 홀딩, 자회사 PIPE 유치…새 티커 WQEY로 거래',
                   'WISeKey(WKEY)는 티커를 변경했다. 자회사 WISeSat.Space가 계열사 SEALSQ로부터 1000만 달러 PIPE를 '
                   '유치했고, 계약에는 가격 보호 조항과 추가 보통주 발행 가능성이 포함돼 기존 주주 지분 희석 우려가 있다.')),
        )
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            for reason, item in cases:
                with self.subTest(reason=reason):
                    self.assertEqual(radar.low_impact_live_publication_reason(item, now), reason)
            positives = (
                alert('자동차사, 하이브리드 판매 확대', '하이브리드 판매량은 8만대로 전년 대비 증가했다.'),
                alert('국내 ETF 개인 순매수 70조원 육박', '개인투자자 순매수 규모가 70조원에 육박했다.'),
                alert('반도체 ETF 5000억원 유입', '이번 달 해당 ETF에 5000억원이 순유입됐다.'),
                alert('SK證, 반도체사 목표주가 상향', '목표주가를 5만원에서 7만원으로 상향했다.'),
                {**alert('코스피 마감, 외국인 순매수 확대', '오늘 코스피가 상승 마감했다.'),
                 'published': '2026-10-07T15:31:00+09:00'},
                alert('삼성전자, 자사주 취득 완료 공시', '삼성전자는 자사주 매입 완료를 공시했다.'),
                alert('강원도, 삼성전자와 2조원 데이터센터 투자계약 체결',
                      '강원도와 삼성전자는 2조원 규모 투자계약을 체결했다.'),
                alert('역외 IB 인가 의무 2027년 시행',
                      '금융위원회는 역외 IB 인가 요건과 2027년 시행 일정을 공식 발표했다.'),
                alert('네이버웹툰, 3분기 매출 1조원·결제자당 평균 결제액 증가',
                      '분기 매출은 1조원, 유료 결제자 수는 500만명으로 집계됐다.'),
                alert('KJCCS 사업 우선협상대상자 선정…사업비 800억원',
                      '우선협상대상자에 선정됐으며 계약 규모는 800억원이다.'),
                alert('AMD, 분기 CPU 매출 80억달러·판매량 25% 증가',
                      '분기 CPU 매출은 80억달러, 판매량은 전년 대비 25% 증가했다.'),
                alert('NH농협금융, 전남·광주에 1조원 첨단산업 투자',
                      '지역의 AI·반도체 기업에 1조원 규모의 금융·투자를 집행한다.'),
                alert('에이투지, 광명시 자율주행 사업 500억원 계약 수주',
                      '광명시와 500억원 규모의 자율주행 버스 공급 계약을 체결했다.'),
                alert('감사원, KBS 재난방송시스템 개선 권고',
                      '한국방송공사 기관정기감사에서 재난방송시스템 개선 사항을 지적했으나 드라마 외주제작이나 익명 계약사는 다루지 않았다.'),
                alert('WISeKey, 외부 투자자로부터 1억달러 PIPE 유치',
                      'WISeKey는 계열사와의 거래가 아닌 외부 투자자로부터 1억달러 PIPE를 조달해 위성사업을 확장한다.'),
            )
            for item in positives:
                with self.subTest(positive=item['source_title']):
                    self.assertEqual(radar.low_impact_live_publication_reason(item, now), '')
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'preopen'}):
            self.assertEqual(radar.low_impact_live_publication_reason(cases[0][1], now), '')

    def test_oct07_market_radar_rejects_low_equity_signal_and_collapses_same_project(self):
        now = dt.datetime(2026, 10, 7, 17, 30, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        hdec_title = '현대엔지니어링, 인천 데이터센터 공사 수주…총 8700억원 규모'
        hdec_body = (
            '현대엔지니어링이 군산에 이어 인천에서도 데이터센터 신축사업 수주에 성공했다. '
            '이도테라원이 설립한 청라 IDC PFV가 발주한 이번 사업은 인천 서해구 원창동 일원에 '
            '50MW급 데이터센터를 구축하는 프로젝트로 총 사업규모는 약 8700억원이다.'
        )
        kt_title = "KT클라우드, 50㎿급 '청라 AIDC' 구축 참여…수도권 AI 인프라 수요 대응"
        kt_body = (
            'KT클라우드는 인천 청라 지역에 구축되는 50메가와트급 인공지능 데이터센터 사업에 참여한다고 밝혔다. '
            'KT클라우드는 설계·구축·운영 파트너로 참여하고 현대엔지니어링은 공동 시공을 담당한다.'
        )
        goldman_title = '골드만삭스, 삼성전자 3분기 이익 전망 112조원에서 106조원으로 하향'
        goldman_body = (
            '골드만삭스는 원·달러 환율 가정을 반영해 삼성전자의 3분기 영업이익 전망을 '
            '112조원에서 106조원으로 약 5% 낮췄다.'
        )
        regional_title = '대구·경북 제조업 생산 엇갈려…소비는 동반 감소'
        regional_body = (
            '한국은행 대구경북본부가 최근 지역 실물경제 동향을 발표했다. '
            '8월 제조업 생산은 대구에서 4.8% 증가하고 경북에서 3.2% 감소했다. '
            '두 지역 모두 출하가 감소하고 재고가 증가했다.'
        )
        reaction_title = '디스플레이協, “디스플레이 산업 규제 개선 환영”'
        reaction_body = (
            '한국디스플레이산업협회가 규제합리화위원회가 발표한 현장규제 개선방안에 환영 뜻을 밝혔다. '
            '위원회는 자동차 디스플레이 강화유리 수입승인 제외, 재생에너지 PPA 방식 확대, '
            '국가핵심기술에 대한 생성형 AI 활용기준 마련을 발표했다.'
        )
        speculation_title = '러 북한에 제트 드론 기술 대거 이전 가능성'
        speculation_body = (
            '러 북한에 제트 드론 기술 대거 이전 가능성\n'
            '등록 2026.10.07 06:35:52수정 2026.10.07 09:48:25\n'
            '구글에서 선호하는 매체로 추가\n작게\n크게\n'
            '우크라에서 일반 드론 요격률의 절반 수준\n북 대량 생산 능력 갖추면 한국 방어 큰 부담\n'
            '저렴한 요격 수단 확보 서둘러야\n'
            '[서울=뉴시스] 강영진 기자 = 러시아가 북한에 제트추진 드론 기술을 이전해 북한의 드론 공격 능력이 강화됐을 '
            '가능성이 있다는 분석이 제기됐다고 미국의 소리(VOA)가 6일(현지시각) 보도했다.\n'
            '전문가들은 값싼 제트추진 드론을 대량으로 투입할 경우 한국에게 요격 수단 소진 등 방공망에 상당한 부담을 줄 수 있다고 평가했다.\n'
            '미 전쟁연구소(ISW)의 조지 바로스 혁신·오픈소스 분석기법 국장은 제트추진 드론의 상대적으로 낮은 비용과 빠른 속도, '
            '대량생산 가능성에 주목하며 북한에 관련 기술이 이전됐다면 상당한 군사적 의미가 있다고 밝혔다.\n'
            '바로스는 “제트추진 드론은 다양한 용도를 가진 저렴한 타격 수단이며 대량생산이 가능하고 요격하기도 매우 어렵다”고 지적했다.\n'
            '바로스는 특히 북한이 탄도미사일과 순항미사일, 기존 저속 드론에 제트추진 드론까지 결합해 대량으로 투입할 경우 '
            '서로 다른 속도와 비행 특성을 가진 무기들이 동시에 날아들면서 방공망에 상당한 부담을 줄 수 있다고 분석했다.\n'
            '앞서 볼로디미르 젤렌스키 우크라이나 대통령은 지난 4일 러시아가 북한에 제트추진 드론 기술을 이전한 것으로 믿는다고 밝혔다. '
            '다만 젤렌스키는 제트추진 드론 기술 이전에 대한 구체적인 증거는 공개하지 않았다.'
        )
        housing_title = '서울 아파트 낙찰가율 1년 7개월 만에 최저…중저가로 실수요 몰려'
        housing_body = (
            '지난달 서울 아파트 낙찰가율은 94.7%로 전월보다 2.3%포인트 하락했다. '
            '서울 도봉구 한 아파트에는 26명이 입찰해 감정가의 95%에 낙찰됐다.'
        )

        for title, body, expected_reason in (
            (regional_title, regional_body, 'regional_production_without_listed_issuer_change'),
            (reaction_title, reaction_body, 'industry_reaction_without_headlined_market_action'),
            (speculation_title, speculation_body, 'expert_scenario_without_official_action_or_market_data'),
            (housing_title, housing_body, 'housing_auction_metric_without_equity_catalyst'),
        ):
            with self.subTest(rejected=title):
                assessment = materiality.assess(title, body)
                if expected_reason == 'expert_scenario_without_official_action_or_market_data':
                    publication = materiality.equity_publication_assessment(
                        title,
                        [
                            {'kind': 'physical_supply_or_capacity', 'stage': 'early_signal',
                             'source_excerpt': '전문가가 북한의 드론 대량생산 가능성을 전망했다.'},
                            {'kind': 'customer_discussions', 'stage': 'early_signal',
                             'source_excerpt': '전문가가 부품 공급망과 기술 이전 가능성을 말했다.'},
                            {'kind': 'technology_or_clinical_stage', 'stage': 'early_signal',
                             'source_excerpt': '연구소 분석가는 실제 배치 가능성을 전망했다.'},
                        ],
                        body=body,
                    )
                    self.assertFalse(publication['eligible'], assessment)
                    self.assertEqual(publication['reason'], expected_reason)
                    continue
                if assessment['disposition'] == 'exclude':
                    self.assertIn(expected_reason, assessment['reason'])
                elif 'equity_publication' not in assessment:
                    self.assertNotEqual(assessment['disposition'], 'keep', assessment)
                else:
                    self.assertFalse(assessment['equity_publication']['eligible'])
                    self.assertEqual(assessment['equity_publication']['reason'], expected_reason)

        hdec = alert(hdec_title, hdec_body)
        hdec['telegram_core_fact'] = '현대엔지니어링이 인천 원창동 50MW 데이터센터 신축사업을 8700억원 규모로 수주했다.'
        kt = alert(kt_title, kt_body, 'https://www.etnews.com/20261007000002')
        kt['telegram_core_fact'] = 'KT클라우드는 청라 50MW 인공지능 데이터센터의 설계·구축·운영에 참여한다.'
        goldman = alert(goldman_title, goldman_body, 'https://www.etnews.com/20261007000003')
        goldman['telegram_core_fact'] = goldman_body
        candidates = [
            hdec,
            kt,
            goldman,
            alert(regional_title, regional_body, 'https://www.newsis.com/view/NISX20261007_0000001'),
            alert(reaction_title, reaction_body, 'https://www.etnews.com/20261007000004'),
            alert(speculation_title, speculation_body, 'https://www.newsis.com/view/NISX20261007_0000005'),
            alert(housing_title, housing_body, 'https://www.etnews.com/20261007000006'),
        ]
        for item in candidates:
            item['published'] = now.isoformat()
        with patch.object(radar.base, 'kst_now', return_value=now):
            selected = radar.quality_display_alerts(candidates, 7)
        self.assertEqual({item['source_title'] for item in selected}, {hdec_title, goldman_title})
        self.assertEqual(kt.get('_exclusion_reason'), 'same_project_in_delivery_batch')

    def test_legacy_title_only_seen_receipt_suppresses_cross_publisher_lisa_su_repeat(self):
        now = dt.datetime(2026, 10, 5, 17, 23, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        old_title = "리사 수 AMD 회장 7개월 만에 방한…7일 용산서 '게이머데이'"
        new_title = "리사 수 AMD 회장, 7개월 만에 방한…7일 ‘게이머 데이’ 참석"
        seen_at = "2026-10-05T17:09:18+09:00"
        legacy_entry = {
            'first_seen_kst': seen_at,
            'last_seen_kst': seen_at,
            'lanes': {'live': seen_at},
            'title': old_title,
            'link': 'https://www.hankyung.com/article/202610053588Y',
        }
        candidate = alert(
            new_title,
            '리사 수 AMD 회장은 7일 용산에서 게이머 데이에 참석한다. '
            '방한 기간 국내 AI 반도체 기업과 협력 방안을 논의할 예정이다.',
            'https://biz.chosun.com/it-science/ict/2026/10/05/TM6DHCN2GNGRLL6BLQQ2FCH24A/',
        )
        candidate['published'] = '2026-10-05T17:16:00+09:00'
        self.assertTrue(materiality.same_headline_event(new_title, old_title))
        with tempfile.TemporaryDirectory() as directory:
            state_path = Path(directory) / 'seen.json'
            state_path.write_text(json.dumps({'seen': {'title:legacy': legacy_entry}}), encoding='utf-8')
            with patch.object(telegram, 'SEEN_PATH', state_path), patch.object(radar.base, 'kst_now', return_value=now):
                fresh, skipped = telegram.filter_previously_seen_alerts([candidate], now, 'live')
        self.assertEqual(fresh, [])
        self.assertEqual(skipped, [candidate])

    def test_search_rank_roundup_does_not_pass_as_samsung_earnings_news(self):
        title = '[증시키워드] 삼전 잠정 실적에 쏠린 눈…바이오는 희비'
        body = (
            '국내 증시가 3분기 실적 시즌의 포문을 여는 삼성전자의 잠정실적 발표를 앞두고 관망세를 나타냈다. '
            '이날 네이버페이증권 검색 상위 종목은 삼성전자, SK하이닉스, 펩트론 등이었다. '
            '삼성전자는 이날 오전 3분기 잠정실적 발표가 예정됐다. '
            '삼성전자는의 3분기 잠정실적은 107조4000억원을 기록한 가운데 전날 19조원 규모의 국내 반도체 '
            '상장지수펀드(ETF) 7종 리밸런싱과 옵션 만기일이 겹치면서 전날 1.29% 하락했다.'
        )
        item = alert(title, body)
        assessment = materiality.equity_publication_assessment(
            title,
            [{'kind': 'earnings_or_guidance', 'stage': 'reported_change',
              'source_excerpt': '삼성전자 3분기 잠정실적이 107조4000억원으로 보도됐다.'}],
            body=body,
        )
        self.assertFalse(assessment['eligible'], assessment)
        self.assertEqual(assessment['reason'], 'search_trend_roundup_without_independent_headline_event')
        with patch.object(radar.base, 'kst_now', return_value=NOW):
            selected = radar.quality_display_alerts([item], 5)
        self.assertEqual(selected, [])

    def test_earnings_and_mining_cores_follow_headline_source_metrics_not_article_tail(self):
        emart_title = '한투증권 “이마트, 3분기 연결 영업익 컨센서스 17% 하회 전망”'
        emart_body = (
            '한국투자증권은 8일 이마트의 3분기 연결 기준 영업이익이 시장 기대치를 17% 이상 밑돌 것으로 추산했다. '
            '김명주 연구원은 보고서에서 이마트의 3분기 연결 기준 영업이익이 1천449억원이 될 것으로 예상했다. '
            '이는 전년 동기 대비 4.3% 늘어난 규모이지만 시장 기대치에는 17.7% 밑도는 수준이다. '
            '다만 3분기 별도 기준 영업이익은 1천659억원으로 시장 기대치를 8.6% 웃돌 것으로 전망했다.'
        )
        emart_core = self.assert_source_bound_core(
            emart_title, emart_body,
            ('이마트', '1천449억원', '17.7%', '4.3%', '1천659억원', '8.6%'),
        )
        self.assertTrue(radar.source_core_fact_errors({
            **alert(emart_title, emart_body),
            'telegram_core_fact': '이마트 3분기 영업이익은 1천449억원으로 전년 대비 4.3% 증가할 전망이다.',
        }))
        self.assertIn('17.7%', emart_core)

        aris_title = '아리스 마이닝, 3분기 금 매출 2억8700만 달러·누적생산 16%↑'
        aris_body = (
            '아리스 마이닝(ARIS)은 올해 3분기(7~9월) 금 생산량이 6만9300온스, 금 판매량이 6만8400온스, '
            '금 매출이 약 2억8700만 달러로 집계됐다고 7일 발표했다. '
            '이번 수치는 확정 재무제표 공개 전 발표한 예비 생산 실적이다. '
            '1~9월 누적 금 생산량은 21만7300온스로 전년 동기 대비 16.4% 증가했다. '
            '다만 분기별 생산량은 감소 흐름을 보였고 3분기 생산량은 6만9300온스로 전분기 대비 약 6.0% 감소했다.'
        )
        aris_core = self.assert_source_bound_core(
            aris_title, aris_body,
            ('아리스 마이닝', '2억8700만달러', '6만9300온스', '21만7300온스', '16.4%', '6.0%'),
        )
        self.assertTrue(radar.source_core_fact_errors({
            **alert(aris_title, aris_body),
            'telegram_core_fact': '컨센서스 기준 매출은 2026년 15억5233만달러, 2027년 19억6567만달러로 늘 전망이다.',
        }))
        self.assertIn('예비', aris_core)

    def test_weak_attendance_pilot_and_summit_discussion_are_filtered_with_hard_event_controls(self):
        collective_title = "유니슨, '한국형 녹색대전환 전략 국민보고회' 참여"
        collective_body = (
            '풍력터빈 전문기업 유니슨은 한국형 녹색대전환 전략 국민보고회에 풍력 분야 기업으로 참여했다고 밝혔다. '
            '정부는 10년간 1000조원 규모 지원을 추진하고 민간은 220조원 프로젝트를 계획했다. '
            '해상풍력 분야에서는 유니슨을 포함한 참여기업들이 약 2조8500억원 민간 투자를 추진한다. '
            '유니슨은 해상풍력 전 주기 공급망 구축 사업에 참여할 계획이다.'
        )
        collective = materiality.equity_publication_assessment(
            collective_title,
            [{'kind': 'commercial_order', 'stage': 'reported_change',
              'source_excerpt': '유니슨을 포함한 참여기업들이 약 2조8500억원 민간 투자를 추진한다.'}],
            body=collective_body,
        )
        self.assertFalse(collective['eligible'], collective)
        self.assertEqual(collective['reason'], 'event_attendance_or_aggregate_investment_without_issuer_commitment')

        pilot_title = "'이상기후 대응' 농진청, 여름철 배추 재배 적지 확대 등 지원"
        pilot_body = (
            '농촌진흥청은 여름철 배추 수급 불안에 대응하기 위해 준고랭지 안정 생산 체계 구축 사업을 한다. '
            '올해 6개 시군 24개 농가가 19.7ha를 시범 재배한다. '
            '고온 피해 저감 기술을 적용해 안정 생산 가능성을 높였으며 전국 단위 생산량이나 가격 변화는 확인되지 않았다.'
        )
        pilot = materiality.equity_publication_assessment(
            pilot_title,
            [{'kind': 'physical_supply_or_capacity', 'stage': 'reported_change',
              'source_excerpt': '6개 시군 24개 농가가 19.7ha를 시범 재배한다.'}],
            body=pilot_body,
        )
        self.assertFalse(pilot['eligible'], pilot)
        self.assertEqual(pilot['reason'], 'agriculture_pilot_without_market_scale_or_issuer_execution')

        summit_title = '이 대통령, 이집트 대통령과 정상회담…공급망 협력 등 논의'
        summit_body = (
            '양 정상은 이날 공식 환영식에 이어 소인수·확대회담과 협정·양해각서 서명식을 진행할 예정이다. '
            '회담에서는 교역·투자, 인프라, 공급망 등 경제협력 방안을 논의한다.'
        )
        summit = materiality.equity_publication_assessment(
            summit_title,
            [{'kind': 'policy_scope_or_stage', 'stage': 'reported_change',
              'source_excerpt': '공급망 협력 방안을 논의할 예정이다.'}],
            body=summit_body,
        )
        self.assertFalse(summit['eligible'], summit)
        self.assertEqual(summit['reason'], 'summit_cooperation_discussion_without_completed_market_outcome')

        contract = materiality.equity_publication_assessment(
            '유니슨, K-GX 보고회 참석…800억원 해상풍력터빈 공급계약 체결',
            [{'kind': 'commercial_order', 'stage': 'reported_change',
              'source_excerpt': '유니슨은 800억원 규모 해상풍력터빈 공급계약을 체결했다.'}],
            body='유니슨은 K-GX 보고회에서 800억원 규모 해상풍력터빈 공급계약을 체결했다고 밝혔다.',
        )
        self.assertTrue(contract['eligible'], contract)

        crop_shock = materiality.equity_publication_assessment(
            '농진청, 배추 시범재배 확대…폭염에 도매가 40% 상승',
            [{'kind': 'climate_operational_damage', 'stage': 'reported_change',
              'source_excerpt': '배추 도매가격이 40% 상승했다.'}],
            body='농촌진흥청은 여름철 배추 시범재배를 확대했다. 배추 도매가격은 전년 대비 40% 상승했다.',
        )
        self.assertTrue(crop_shock['eligible'], crop_shock)

        signed_summit = materiality.equity_publication_assessment(
            '이 대통령, 이집트 대통령과 정상회담…공급망 협정 서명',
            [{'kind': 'policy_scope_or_stage', 'stage': 'reported_change',
              'source_excerpt': '양국은 공급망 협력 양해각서에 서명했다.'}],
            body='양국은 정상회담에서 공급망 협력 양해각서에 서명했다.',
        )
        self.assertTrue(signed_summit['eligible'], signed_summit)

    def test_postdeploy_market_scope_and_headline_cores_match_production_failures(self):
        twim_title = '트윔, 방산 분야 AI 비전 검사기 수주...검사 솔루션 적용 확대'
        twim_body = (
            '코스닥 상장 AI 비전 검사 전문기업 트윔이 방산 분야 AI 비전 검사기를 수주하며 검사 솔루션의 적용 분야를 확대한다. '
            '트윔은 K-방산 제품의 품질 신뢰성 강화를 위해 AI 기반 비전 품질검사기를 공급할 예정이라고 밝혔다. '
            '이번 수주는 방산 제품의 생산량 증대에 따른 검사 속도 개선과 엄격한 품질 확보를 위해 추진됐다.'
        )
        twim = materiality.equity_publication_assessment(
            twim_title,
            [{'kind': 'commercial_order', 'stage': 'reported_change',
              'source_excerpt': twim_body.split('.')[0] + '.'}],
            body=twim_body,
        )
        self.assertFalse(twim['eligible'], twim)
        self.assertEqual(twim['reason'], 'product_application_marketing_without_customer_or_operating_scale')

        scoped_twim = materiality.equity_publication_assessment(
            twim_title,
            [{'kind': 'commercial_order', 'stage': 'reported_change',
              'source_excerpt': '트윔은 방산업체 A사와 12억원 규모 AI 비전 검사기 공급계약을 체결했다.'}],
            body='트윔은 방산업체 A사와 12억원 규모 AI 비전 검사기 공급계약을 체결했다.',
        )
        self.assertTrue(scoped_twim['eligible'], scoped_twim)

        quantified_robot_order = materiality.equity_publication_assessment(
            '中전기차 공장은 로봇 실험장…공급 계약 체결',
            [{'kind': 'commercial_order', 'stage': 'reported_change',
              'source_excerpt': 'BYD는 자동차 공장용 휴머노이드 200대 공급 계약을 체결했다고 발표했다.'}],
            body='BYD는 자동차 공장용 휴머노이드 200대 공급 계약을 체결했다고 발표했다.',
        )
        self.assertTrue(quantified_robot_order['eligible'], quantified_robot_order)

        fsc_title = '이억원 "금리인상기, 정책서민금융 금리 낮추고 공급 확대" | 연합뉴스'
        fsc_body = (
            '이억원 금융위원장은 8일 국회 정무위원회 국정감사 모두발언에서 정책서민금융의 금리수준을 낮추고 '
            '신상품 출시 등 공급을 지속적으로 확대하겠다고 밝혔다.'
        )
        fsc = materiality.equity_publication_assessment(
            fsc_title,
            [{'kind': 'policy_scope_or_stage', 'stage': 'early_signal', 'source_excerpt': fsc_body}],
            body=fsc_body,
        )
        self.assertFalse(fsc['eligible'], fsc)
        self.assertEqual(fsc['reason'], 'financial_policy_statement_without_specific_terms_or_effective_change')

        fsc_with_terms = materiality.equity_publication_assessment(
            '금융위, 정책서민금융 금리 2%p 인하·2조원 공급 확대 시행',
            [{'kind': 'policy_scope_or_stage', 'stage': 'reported_change',
              'source_excerpt': '금융위는 정책서민금융 금리를 2%포인트 내리고 공급을 2조원으로 확대해 11월 시행한다.'}],
            body='금융위는 정책서민금융 금리를 2%포인트 내리고 공급을 2조원으로 확대해 11월 시행한다.',
        )
        self.assertTrue(fsc_with_terms['eligible'], fsc_with_terms)

        maduro_title = '미 검찰, 베네수 마두로 미국인 고문 혐의 추가 기소 예정'
        maduro_body = (
            '미국 검찰이 니콜라스 마두로 전 베네수엘라 대통령 부부를 미국인 고문 혐의로 추가 기소할 예정이다. '
            '당국자는 이르면 9일 추가 기소가 이뤄질 계획이라고 말했다. 과거 미국 정부는 금융 제재 완화 등을 두고 비난해 왔다.'
        )
        legal_update = materiality.equity_publication_assessment(
            maduro_title,
            [{'kind': 'policy_scope_or_stage', 'stage': 'reported_change',
              'source_excerpt': '미국 검찰이 마두로를 추가 기소할 예정이다.'}],
            body=maduro_body,
        )
        self.assertFalse(legal_update['eligible'], legal_update)
        self.assertEqual(legal_update['reason'], 'criminal_case_update_without_policy_or_supply_channel')

        sanction_update = materiality.equity_publication_assessment(
            '미국, 마두로 추가 기소와 베네수엘라 원유 수출 제재 확대 발표',
            [{'kind': 'policy_scope_or_stage', 'stage': 'reported_change',
              'source_excerpt': '미국은 베네수엘라 원유 수출 제재를 확대한다고 발표했다.'}],
            body='미국은 베네수엘라 원유 수출 제재를 확대한다고 발표했다.',
        )
        self.assertTrue(sanction_update['eligible'], sanction_update)

        kns_title = '케이엔에스, 안성 신공장 증설 결정'
        kns_body = (
            '무인 자동화 전문기업 케이엔에스는 안성 신공장 증설을 결정했다고 밝혔다. '
            '신공장은 약 2051평(6781㎡) 규모 부지에 조성되며 내년 초 완공을 목표로 한다. '
            '신공장이 완공되면 케이엔에스의 연간 생산능력(CAPA)은 기존 대비 약 100% 확대될 전망이다. '
            '주요 생산 품목은 46파이 배터리 장비와 ESS 솔루션 장비, 무인자동화 설비다.'
        )
        kns_core = radar.source_headline_event_fact(kns_title, kns_body)
        self.assertIn('2051평', kns_core)
        self.assertIn('내년 초', kns_core)
        self.assertIn('100%', kns_core)
        self.assertIn('ESS', kns_core)

        ok_title = 'OK금융, 예별손보 새 주인으로…종합금융그룹 도약 발판'
        ok_body = (
            'OK금융그룹은 예금보험공사와 예별손해보험 주식매매계약(SPA)을 체결했다고 밝혔다. '
            'OK금융은 예별손보의 실적 악화 등에 따라 약 1100억원 이상의 추가 자금 투입이 불가피해진 상황이다. '
            '경영 정상화를 위해 향후 투자 자금 집행시기를 앞당겨 대응하는 방안을 논의 중이다. '
            'OK금융 관계자는 동시에 진행 중인 중앙일보 인수의 경우 실사에 참여한다고 설명했다.'
        )
        ok_core = radar.source_headline_event_fact(ok_title, ok_body)
        self.assertIn('주식매매계약(SPA)을 체결', ok_core)
        self.assertIn('1100억원', ok_core)
        self.assertNotIn('중앙일보', ok_core)

    def test_oct8_live_artifact_filters_noise_but_keeps_listed_company_exposure(self):
        ga_title = '대형 GA 위법행위 반복…3년간 42건 제재·과태료 18억'
        ga_body = (
            '2024년부터 올해까지 대형 GA에 대한 제재는 모두 42건이었다. 금융위는 지난 6월 17일 '
            '인카금융서비스에 53억1110만원, 한화라이프랩에 5730만원, 아너스금융서비스에 1억5750만원의 '
            '법인 과태료를 각각 의결했다. 기존 제재에 이번 의결액을 합산할 경우 법인 과태료 규모는 '
            '72억9130만원으로 확대된다.'
        )
        ga_result = materiality.equity_publication_assessment(
            ga_title,
            [{'kind': 'policy_scope_or_stage', 'stage': 'reported_change', 'source_excerpt': ga_body}],
            body=ga_body,
        )
        self.assertNotEqual(
            ga_result.get('reason'),
            'insurance_agency_enforcement_roundup_without_listed_issuer_or_rule_change',
        )
        ga_core = radar.source_headline_event_fact(ga_title, ga_body)
        self.assertIn('인카금융서비스', ga_core)
        self.assertIn('53억1110만원', ga_core)
        self.assertIn('72억9130만원', ga_core)

        political = materiality.equity_publication_assessment(
            '美민주당, 트럼프 행정부의 정치 광고 집행 제소',
            [{'kind': 'policy_scope_or_stage', 'stage': 'early_signal',
              'source_excerpt': '민주당이 정부 광고 예산 사용을 중단시켜 달라는 소송을 냈다.'}],
            body='민주당이 정부 광고 예산 사용을 중단시켜 달라는 소송을 냈다. 법원 판단은 아직 나오지 않았다.',
        )
        self.assertEqual(
            political.get('reason'),
            'political_advertising_lawsuit_without_market_policy_or_enacted_spending_change',
        )

        local = materiality.equity_publication_assessment(
            '서울 모든 도로 토허구역 지정…도로 지분 쪼개기 방지',
            [{'kind': 'policy_scope_or_stage', 'stage': 'reported_change',
              'source_excerpt': '서울시는 투기성 도로 지분 거래를 막기 위해 도로를 토지거래허가구역으로 지정했다.'}],
            body='서울시는 투기성 도로 지분 거래를 막기 위해 도로를 토지거래허가구역으로 지정했다.',
        )
        self.assertEqual(
            local.get('reason'),
            'local_land_speculation_control_without_equity_or_housing_supply_transmission',
        )

        fund_title = 'KB운용, 국민성장펀드 2호 일반 판매 시작'
        small_fund = materiality.equity_publication_assessment(
            fund_title,
            [{'kind': 'fund_flow_or_allocation', 'stage': 'reported_change',
              'source_excerpt': '총 2000억원 한도로 선착순 모집한다.'}],
            body='국민성장펀드 2호를 총 2000억원 한도로 선착순 모집한다.',
        )
        self.assertEqual(
            small_fund.get('reason'),
            'retail_fund_distribution_without_committed_scale_or_market_flow',
        )
        large_fund = materiality.equity_publication_assessment(
            fund_title,
            [{'kind': 'fund_flow_or_allocation', 'stage': 'reported_change',
              'source_excerpt': '총 1조원 규모로 모집을 시작했다.'}],
            body='국민성장펀드 2호는 총 1조원 규모로 모집을 시작했다.',
        )
        self.assertNotEqual(
            large_fund.get('reason'),
            'retail_fund_distribution_without_committed_scale_or_market_flow',
        )

        first = alert(
            '공정위 담합 심의에…SK에너지, 공정거래 내부 통제 강화 나선다',
            'SK에너지가 석유 시장 가격 구조 개편 및 내부 통제 강화 조치를 마련했다.',
        )
        second = alert(
            'SK에너지, 석유제품 가격·거래관행 점검…내부통제 강화한다',
            'SK에너지는 석유 시장 가격 구조 개편 및 내부 통제 강화 조치를 마련했다고 밝혔다.',
            'https://www.edaily.co.kr/News/Read?newsId=03273446645610952',
        )
        first['published'] = second['published'] = '2026-10-08T11:00:00+09:00'
        self.assertEqual(radar.alert_dedup_key(first), radar.alert_dedup_key(second))

    def test_oct8_samsung_report_summary_uses_current_official_quarter(self):
        title = '"100조 벽 깼다" 삼성전자 또 신기록…내년엔 130조 찍나'
        body = (
            '삼성전자는 연결 기준 올해 3분기 영업이익이 107조4000억원으로 잠정 집계됐다고 공시했다. '
            '이는 전년 동기 대비 782.50% 폭증한 수치다. 전기 대비로는 20.01% 증가했다. '
            '3분기 매출은 195조원으로, 전년 동기 대비 126.59% 증가했다. '
            '삼성전자는 지난해 4분기 매출 93조8000억원, 영업익 20조1000억원으로 역대 최대 기록을 세웠다.'
        )
        fact = radar.source_headline_event_fact(title, body)
        self.assertIn('올해 3분기', fact)
        self.assertIn('107조4000억원', fact)
        self.assertIn('195조원', fact)
        self.assertIn('782.50%', fact)
        self.assertNotIn('93조8000억원', fact)
        self.assertNotIn('20조1000억원', fact)

    def test_oct8_live_selection_downranks_event_pr_and_low_scope_indicators(self):
        conference_title = '씨이랩, AI 데이터센터 인프라 컨퍼런스 개최…기업 고객 확대 추진'
        conference_body = (
            '인공지능(AI) 인프라 소프트웨어 전문기업 씨이랩이 기업의 AI 데이터센터 전환을 지원하기 위한 '
            '컨퍼런스를 개최하고 기업 고객 확대에 나섰다. 이번 행사는 대기업 계열사의 AI 인프라 담당자와 '
            '데이터·AI 조직장 등을 대상으로 GPU 자원 운영 방안을 논의하기 위해 마련됐다. '
            '씨이랩은 행사에서 GPU 관리 솔루션을 시연하고, 향후 진단부터 구축·운영까지 사업을 확대할 방침이다.'
        )
        rice_title = '올해 쌀 생산량 0.6% 감소 전망…재배면적 축소 영향'
        rice_body = (
            '올해 쌀 생산량은 351만8000t으로 전년 353만9000t보다 2만1000t(0.6%) 감소할 것으로 전망됐다. '
            '벼 재배면적은 전년보다 1.1% 줄었다.'
        )
        fisheries_title = '어획량·조업 위치 데이터로 관리…연근해어업 규제 절반 줄인다'
        fisheries_body = (
            '정부는 어획량과 조업 위치를 데이터로 관리하고 총허용어획량(TAC)을 2031년까지 전체 어종으로 확대한다. '
            '어구·어법 규제는 2031년까지 절반으로 줄이고 근해어선 약 36%를 감척할 방침이다. '
            '수산물 수출 경쟁력 제고에도 도움이 될 것으로 보고 있다.'
        )
        algae_title = '제주 해조류 생산 97% 감소…바다숲 장기 생태조사'
        algae_body = (
            '연구 보고서에 따르면 제주 해조류 생산량은 2010년 5155t에서 2025년 154t으로 감소했다. '
            '보고서는 바다숲과 해양 생태계 변화를 장기간 조사했다.'
        )
        for title, body, note in (
            (conference_title, conference_body, 'business_event_without_contract_shipment_result_or_market_data'),
            (rice_title, rice_body, 'small_domestic_crop_revision_without_price_or_cross_border_market_link'),
            (fisheries_title, fisheries_body, 'long_horizon_fisheries_policy_without_listed_or_observed_market_channel'),
            (algae_title, algae_body, 'long_term_ecological_study_without_public_market_transmission'),
        ):
            with self.subTest(title=title):
                assessment = materiality.assess(title, body)
                self.assertLess(assessment['priority'], 2, assessment)
                self.assertIn(note, assessment.get('scope_note', assessment.get('reason', '')), assessment)

        shipment_title = '램리서치, "한국 반도체 생태계와 밀착…제조 역량·공급망 강화"'
        shipment_body = (
            '램리서치가 한국에서 생산한 반도체 제조 챔버 1만5000호기를 출하했다고 밝혔다. '
            '램리서치는 지난해 국내 협력사에서 1조원 이상 조달했다고 밝혔다. '
            '하나벤처스와 램리서치의 기업형 벤처투자 조직 램캐피탈이 공동 설립한 램리서치-하나 반도체 유니콘 펀드는 '
            '국내 반도체 스타트업과 신기술 기업에 투자한다. '
            '심포지엄에서는 반도체 공급망 협력 방안을 논의했다.'
        )
        shipment_audit = materiality.assess(shipment_title, shipment_body)
        self.assertGreaterEqual(shipment_audit['priority'], 2, shipment_audit)
        shipment_core = radar.source_headline_event_fact(shipment_title, shipment_body)
        self.assertEqual(
            shipment_core,
            '램리서치가 한국 생산 반도체 제조 챔버 1만5000호기를 출하했다. '
            '지난해 국내 협력사에서 1조원 이상 조달했고, 하나벤처스·램캐피탈은 '
            '국내 반도체 스타트업 펀드를 공동 설립했다.',
        )
        self.assertTrue(radar.core_sentence_is_complete(shipment_core))
        shipment_alert = alert(shipment_title, shipment_body)
        shipment_alert.update(
            korean_business_news=True,
            body_verified=True,
            telegram_core_fact=shipment_core,
        )
        self.assertEqual(radar.source_core_fact_errors(shipment_alert), [])
        clipped_event_summary = alert(shipment_title, shipment_body)
        clipped_event_summary.update(
            korean_business_news=True,
            body_verified=True,
            telegram_core_fact=(
                "램리서치는 심포지엄에서 반도체 공급망 협력 방안을 논의했다."
            ),
        )
        self.assertIn(
            'headline_actor_population_period_or_standard_mismatch',
            radar.source_core_fact_errors(clipped_event_summary),
        )

    def test_oct8_live_selection_binds_denial_and_short_sale_to_current_source_event(self):
        denial_title = '정부 "석유정제제품 對러 수출통제 품목 아냐…전략물자 수출은 전면 불허"'
        denial_sentence = (
            '정부는 한국이 러시아에 석유 제품을 공급했다는 영국 보도와 관련해 '
            '경유 등 한국산 연료의 수출 여부도 확인된 사실이 아니라고 반박했다.'
        )
        self.assertTrue(materiality.DENIAL_HEADLINE.search(denial_title))
        self.assertTrue(materiality.DENIAL_SOURCE.search(denial_sentence))
        denial_assessment = materiality.assess(denial_title, denial_sentence)
        self.assertFalse(any(item['kind'] == 'customer_supply_start'
                             for item in denial_assessment['evidence']), denial_assessment)

        ruling_title = "'158억원 무차입 공매도 혐의' 홍콩 HSBC, 대법서 무죄 확정"
        ruling_body = (
            '대법원 2부는 HSBC 홍콩법인의 자본시장법 위반 혐의 사건 상고심에서 검찰의 상고를 기각하고 원심의 무죄판결을 확정했다. '
            'HSBC 홍콩법인 트레이더 3명은 2021년 8∼12월 무차입 공매도 혐의로 2024년 3월 기소됐다.'
        )
        audit = materiality.assess(ruling_title, ruling_body)
        self.assertEqual(audit['disposition'], 'keep', audit)
        self.assertTrue(any(
            item['stage'] == 'final_court_ruling' and '상고를 기각' in item['source_excerpt']
            for item in audit['evidence']
        ), audit)
        core = radar.source_headline_event_fact(ruling_title, ruling_body)
        self.assertIn('검찰 상고를 기각하고 무죄를 확정', core)
        current = alert(ruling_title, ruling_body)
        current['telegram_core_fact'] = core
        self.assertFalse(radar.source_core_fact_errors(current), core)
        historical = alert(ruling_title, ruling_body)
        historical['telegram_core_fact'] = 'HSBC 홍콩법인 트레이더 3명은 2021년 무차입 공매도 혐의로 2024년 기소됐다.'
        self.assertTrue(radar.source_core_fact_errors(historical))

    def test_oct8_market_movers_are_selected_once_with_source_bound_cores(self):
        cases = [
            (
                '브로드컴·스페이스X·오라클, AI칩 위해 수십조 빚낸다…신용지표 경고등',
                '브로드컴은 오픈AI 맞춤형 AI 칩에 쓰일 500억달러(약 67조원)를 마련하기 위해 사모펀드와 자금 조달 논의에 돌입했다. '
                '스페이스X는 엔비디아 AI 칩 구매를 위해 400억달러(약 53조6000억원) 조달에 나서고 있다. '
                '스페이스X의 5년 만기 CDS 스프레드는 194bp로 지난 6월 110bp에서 상승했다. '
                '오라클의 5년 만기 CDS는 지난달 초보다 40bp 오른 244bp를 기록했다.',
                '브로드컴은 오픈AI AI칩용 500억달러(약 67조원) 조달을 논의하고, 스페이스X는 400억달러(약 53조6000억원) 조달을 추진 중입니다. '
                'CDS는 스페이스X가 110bp에서 194bp로, 오라클은 40bp 오른 244bp로 상승했습니다.',
                ('브로드컴', '오픈AI', '500억달러', '스페이스X', '400억달러', '194bp', '110bp', '오라클', '244bp'),
            ),
            (
                '佛 재정불안에 유로존 전염 경고…獨과 국채금리 격차 2012년 이후 최대',
                '프랑스 국채 매도세가 이어져 국채 가격이 하락하고 수익률은 상승했다. '
                '프랑스와 독일 국채 수익률 격차는 2012년 이후 가장 크게 벌어졌다. '
                '시장에서는 프랑스의 불안이 다른 고금리 유럽 국채시장으로 번질 가능성을 우려하고 있다.',
                '프랑스 국채 매도로 독일 국채 대비 수익률 격차가 2012년 이후 최대를 기록해 유로존 재정불안 확산 우려가 커졌습니다.',
                ('프랑스', '독일', '2012년 이후', '유로존 재정불안'),
            ),
            (
                '美, 중부사령부에 이란전 재개 준비 지시…트럼프 결단 남았다',
                '미 국방부가 중부사령부에 이란을 상대로 대규모 전투를 재개할 준비를 마치도록 지시한 것으로 알려졌다. '
                '공격 날짜는 정해지지 않았으며, 도널드 트럼프 대통령도 작전 재개 여부를 최종 결정하지 않은 것으로 전해졌다. '
                '액시오스는 미 당국자들을 인용해 국방부가 수일 전 중부사령부에 이 같은 지시를 내렸다고 보도했다. '
                '대규모 군사작전에 대비해 준비를 마무리하라는 내용으로, 구체적인 실행 시점은 포함되지 않았다.',
                '액시오스가 미 당국자를 인용해, 미 국방부가 중부사령부에 이란 대규모 전투 재개 준비를 지시했다고 보도했습니다. '
                '공격 날짜는 정해지지 않았고 트럼프의 최종 결정도 나오지 않았습니다.',
                ('액시오스', '미 국방부', '중부사령부', '대규모 전투', '공격 날짜는 정해지지', '최종 결정'),
            ),
        ]
        current = NOW.replace(day=8, hour=18)
        for index, (title, body, expected_core, terms) in enumerate(cases):
            with self.subTest(title=title):
                assessment = materiality.assess(title, body)
                self.assertEqual(
                    assessment['disposition'], 'keep',
                    f"assessment={assessment}; focus={materiality.focus_kind(title)}; "
                    f"observation={materiality.sovereign_credit_spread_observation(title, body) if '프랑스' in title or '佛' in title else materiality.ai_infrastructure_credit_stress_observation(title, body) if 'AI' in title else materiality.iran_military_readiness_observation(title, body)}; "
                    f"sentences={materiality.source_sentences(materiality.source_reported_body(body))}",
                )
                self.assertGreaterEqual(assessment['priority'], 2, assessment)
                core = radar.source_headline_event_fact(title, body)
                self.assertEqual(core, expected_core)
                for term in terms:
                    self.assertIn(term, core)
                self.assertTrue(radar.core_sentence_is_complete(core), core)
                candidate = alert(title, body, f'https://www.newsis.com/view/market-event-{index}')
                candidate.update(source_title=title, published=current.isoformat(), telegram_core_fact=core)
                self.assertEqual(
                    radar.source_core_fact_errors(candidate), [],
                    f"expected={expected_core}; recomputed={radar.source_headline_event_fact(title, candidate['source_body'])}; "
                    f"observation={materiality.ai_infrastructure_credit_stress_observation(title, candidate['source_body']) if 'AI' in title else materiality.sovereign_credit_spread_observation(title, candidate['source_body']) if '佛' in title or '프랑스' in title else materiality.iran_military_readiness_observation(title, candidate['source_body'])}",
                )
                with patch.object(radar.base, 'kst_now', return_value=current):
                    selected = radar.quality_display_alerts([candidate], 10)
                self.assertEqual(len(selected), 1)
                self.assertEqual(selected[0]['telegram_core_fact'], core)

    def test_oct8_same_day_cross_publisher_market_event_is_one_alert(self):
        title_a = '브로드컴·스페이스X·오라클, AI칩 위해 수십조 빚낸다…신용지표 경고등'
        title_b = 'AI 자금조달 위험…스페이스X·브로드컴 신용지표 상승'
        body = (
            '브로드컴은 오픈AI 맞춤형 AI 칩에 쓰일 500억달러(약 67조원)를 마련하기 위해 사모펀드와 자금 조달 논의에 돌입했다. '
            '스페이스X는 엔비디아 AI 칩 구매를 위해 400억달러(약 53조6000억원) 조달에 나서고 있다. '
            '스페이스X의 5년 만기 CDS 스프레드는 194bp로 지난 6월 110bp에서 상승했다. '
            '오라클의 5년 만기 CDS는 지난달 초보다 40bp 오른 244bp를 기록했다.'
        )
        published = '2026-10-08T10:31:00+09:00'
        first = alert(title_a, body, 'https://www.mt.co.kr/index.php/world/2026/10/08/2026100809420950784')
        second = alert(title_b, body, 'https://www.fnnews.com/news/202610081030000001')
        for candidate in (first, second):
            candidate.update(source_title=candidate['news'], published=published)
            candidate['telegram_core_fact'] = radar.verified_alert_core(candidate, candidate['source_title'])
            self.assertTrue(candidate['telegram_core_fact'])
            self.assertEqual(radar.source_core_fact_errors(candidate), [])
        self.assertEqual(materiality.source_event_identity(first), materiality.source_event_identity(second))
        with patch.object(radar.base, 'kst_now', return_value=NOW.replace(day=8, hour=18)):
            selected = radar.quality_display_alerts([first, second], 10)
        self.assertEqual(len(selected), 1)

        next_day = {**second, 'published': '2026-10-09T08:00:00+09:00'}
        self.assertEqual(materiality.source_event_identity(first), materiality.source_event_identity(next_day))
        revised = {
            **next_day,
            'source_body': body.replace('194bp', '200bp'),
        }
        revised_observation = materiality.ai_infrastructure_credit_stress_observation(
            revised['source_title'], revised['source_body'],
        )
        self.assertEqual(revised_observation['spacex_cds_current'], '200bp')
        self.assertNotEqual(materiality.source_event_identity(first), materiality.source_event_identity(revised))

    def test_oct8_market_radar_rejects_nonmaterial_training_events_and_unfunded_claims(self):
        low_quality = [
            (
                '[바이오스냅] 동아쏘시오그룹, 협력사 대상 ESG 공급망 교육 | 연합뉴스',
                '동아쏘시오그룹은 서울 동대문구 본사에서 협력사 대상 ESG 공급망 교육을 진행했다. '
                '행사에는 협력사 임직원과 ESG 공급망 담당자 약 70명이 참여했다.',
                'supplier_esg_training_without_enforcement_or_equity_event',
            ),
            (
                '법무법인 세종, 자본시장·M&A 세미나…중복상장 규제 대응 논의',
                '중복상장 제도개선안은 지난 8월 3일부터 시행됐다. 법무법인 세종은 기업의 대응 방안을 다루는 세미나를 개최한다. '
                '세미나에서는 이미 시행된 규제와 기업의 M&A·자금조달 대응을 논의한다.',
                'business_event_without_contract_shipment_result_or_market_data',
            ),
            (
                '램리서치, 한국 반도체 생태계와 밀착…제조 역량·공급망 강화',
                '램리서치가 한국에서 생산한 반도체 제조 챔버 1만 5000호기를 출하했다고 밝혔다. '
                '램리서치는 지난해 국내 협력사에서 1조원 이상 조달했다고 밝혔다. '
                '하나벤처스와 램캐피탈은 국내 반도체 스타트업을 위한 펀드를 공동 설립했다.',
                '',
            ),
            (
                '박홍근 장관, 반도체 호황 재원으로 미래 투자…교육교부금 개편',
                '박홍근 장관은 반도체 호황에 따른 재정 여력을 청년과 성장동력, 지방, 교육·인재 투자에 활용하겠다고 밝혔다. '
                '미래대응기금을 신설하고 AI와 핵융합, SMR, 양자, 우주항공을 육성하겠다는 구상을 제시했다.',
                'uncosted_fiscal_aspiration_without_approved_allocation',
            ),
        ]
        for title, body, expected_note in low_quality:
            with self.subTest(title=title):
                assessment = materiality.assess(title, body)
                self.assertLess(assessment['priority'], 2, assessment)
                if expected_note:
                    self.assertIn(expected_note, assessment.get('scope_note', assessment.get('reason', '')), assessment)
                self.assertFalse(eligible(title, body), assessment)


class ConcreteLiveSelectionRegressions(unittest.TestCase):
    def test_fintech_festival_profile_does_not_pass_as_a_market_policy_event(self):
        now = dt.datetime(2026, 11, 15, 3, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        title = "현지 스타트업에서 필리핀 최대 IPO로: 마인트, 세계 최대 핀테크 무대에서 성장 스토리 소개"
        body = (
            "Singapore FinTech Festival 2026에 참가한 필리핀 핀테크 기업 Mynt는 행사에서 성장 스토리를 소개했다. "
            "패널 세션은 선진적인 규제, 업계 협력과 핀테크 혁신이 더 많은 국민에게 채권·펀드·주식 투자 접근성을 높이고 "
            "비용을 낮추며 소비자 보호를 강화하는 방안을 다뤘다. "
            "과거 기업공개(IPO)와 회사의 기존 성장 과정은 배경으로 소개됐다."
        )
        candidate = alert(title, body, "https://biz.heraldcorp.com/article/10937257")
        candidate["published"] = now.isoformat()

        assessment = materiality.assess(title, body, source_url=candidate["link"], published=candidate["published"])
        self.assertLess(assessment["priority"], 2, assessment)
        self.assertIn("business_event_without_contract_shipment_result_or_market_data", assessment.get("scope_note", ""))
        with patch.object(radar.base, "kst_now", return_value=now), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            self.assertEqual(radar.quality_display_alerts([candidate], 5), [])

        event_with_contract = materiality.assess(
            title,
            body + " Mynt는 상장사와 500억원 규모의 플랫폼 공급계약을 체결했다.",
            source_url=candidate["link"], published=now.isoformat(),
        )
        self.assertGreaterEqual(event_with_contract["priority"], 2, event_with_contract)

        capacity_plan = materiality.assess(
            "에볼루션 메탈스, 포항 희토류 자석공장 쇼케이스…연 1만t 생산능력 확대 추진",
            "회사는 포항 공장의 운영 쇼케이스를 열고 연간 생산능력을 1만 미터톤 이상으로 단계적으로 확대할 계획이라고 밝혔다.",
        )
        self.assertGreaterEqual(capacity_plan["priority"], 2, capacity_plan)

    def test_oct23_attachment_withholds_commentary_and_groups_one_kiet_report(self):
        now = dt.datetime(2026, 10, 25, 18, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        political_spend = alert(
            '일론 머스크가 공화당 지원을 위해 7,600만 달러를 추가로 투입했다',
            '일론 머스크가 공화당 지원을 위해 7,600만 달러를 추가로 투입했다.',
            'https://example.com/musk-campaign-spend',
        )
        labor_comment = alert(
            '이소영 “주52시간 예외, 협상력 있는 근로자에 도입 가능”',
            '이소영 중소벤처기업부 장관이 반도체 산업에 주 52시간제 예외 적용에 찬성했다. '
            '협상력을 갖춘 일부 근로자에 한해 도입할 수 있다는 의견이며, 법안 발의나 시행 일정은 제시되지 않았다.',
            'https://example.com/labor-hours-comment',
        )
        cover_story = alert(
            "M-커버스토리 적자 공포에 '기술 자립' 사활 건 빅테크",
            '빅테크 기업들이 부품 단가 상승에 따른 적자 우려 속에서 기술 자립에 나섰다. '
            '젠슨 황 엔비디아 CEO는 지난 9월 내년에는 올해보다 두 배 많은 칩을 판매할 것으로 예상한다고 밝혔다.',
            'https://example.com/ai-cover-story',
        )
        kiet_total = alert(
            '11월 업황 전망 PSI 102 기록…전월비 11포인트 하락',
            '산업연구원이 발표한 11월 업황 전망 PSI는 102로 전월보다 11포인트 하락했다. '
            '반도체 수요는 개선 요인으로, 휴대폰 업황은 부진 요인으로 평가됐다.',
            'https://example.com/kiet-psi-total',
        )
        kiet_sector = alert(
            '11월 제조업 회복 기대 꺾였다…반도체 웃고 휴대폰 울고',
            '산업연구원의 11월 업황 전망에 따르면 휴대폰 PSI는 53으로 47포인트 하락했다. '
            '반도체는 AI 인프라 투자와 HBM 수요가 개선 요인으로 꼽혔다.',
            'https://example.com/kiet-psi-sector',
        )
        for item in (political_spend, labor_comment, cover_story, kiet_total, kiet_sector):
            item['published'] = now.isoformat()
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=now):
            self.assertEqual(
                radar.low_impact_live_publication_reason(labor_comment, now),
                'labor_hours_exception_comment_without_formal_instrument',
            )
            self.assertEqual(
                radar.low_impact_live_publication_reason(cover_story, now),
                'feature_recycles_prior_executive_comment_without_current_market_catalyst',
            )
            self.assertEqual(
                materiality.assess(political_spend['source_title'], political_spend['source_body'])['disposition'],
                'review',
            )
            total_identity = materiality.source_event_identity(kiet_total)
            sector_identity = materiality.source_event_identity(kiet_sector)
            self.assertTrue(total_identity.startswith('source_event:v2:kiet_industry_outlook:2026-11:'))
            self.assertEqual(total_identity, sector_identity)
            self.assertEqual(radar.alert_dedup_key(kiet_total), radar.alert_dedup_key(kiet_sector))

            formal_labor_action = alert(
                '정부, 반도체 특구 주52시간 예외 법안 발의',
                '정부가 반도체 특구 근로시간 예외를 담은 법안을 국회에 발의했다.',
                'https://example.com/labor-hours-bill',
            )
            self.assertEqual(radar.low_impact_live_publication_reason(formal_labor_action, now), '')

        next_month = {**kiet_sector, 'source_title': '12월 제조업 업황 전망 PSI',
                      'news': '12월 제조업 업황 전망 PSI', 'original_news': '12월 제조업 업황 전망 PSI',
                      'source_body': '산업연구원의 12월 업황 전망 PSI가 발표됐다.'}
        self.assertNotEqual(total_identity, materiality.source_event_identity(next_month))

    def test_oct23_market_sentiment_quotes_do_not_count_as_observed_market_news(self):
        candidate = alert(
            '“내일 삼전이 하닉만큼 감동 주길”…주가 폭등에 개미들 간절',
            '개인 투자자들이 삼성전자 주가 상승을 바란다고 말했다. 새로운 실적, 공시, 거래대금 또는 순매수 수치는 기사에 없다.',
            'https://example.com/retail-sentiment-only',
        )
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            self.assertEqual(
                radar.low_impact_live_publication_reason(candidate, NOW),
                'retail_sentiment_without_observed_market_flow_or_price_change',
            )

    def test_oct15_attachment_has_per_link_audit_and_explicit_source_limits(self):
        fixture = ATTACHMENT_QUALITY_20261015
        rows = fixture["items"]
        self.assertEqual(len(rows), 18)
        self.assertEqual(len({row["id"] for row in rows}), 18)
        self.assertEqual(len({row["url"] for row in rows}), 18)
        self.assertEqual(len({row["event_group"] for row in rows}), fixture["expected_unique_event_groups"])
        self.assertTrue(all(row["url"].startswith(("https://", "http://")) for row in rows))
        allowed_statuses = {
            "exact_page_title_subheading_only",
            "exact_source_full_body_direct_http",
            "same_publisher_canonical_full_body",
            "exact_article_full_text_search_index",
            "direct_page_title_description_video_body_not_extracted",
            "same_publisher_amp_full_body",
            "same_publisher_syndication_full_body",
            "google_news_shell_underlying_origin_unresolved",
            "publisher_canonical_full_text_search_index",
            "exact_article_body_unavailable_duplicate_event",
        }
        for row in rows:
            audit = row.get("source_audit") or {}
            self.assertEqual(audit.get("checked_on"), fixture["attachment_date"], row["id"])
            self.assertIn(audit.get("status"), allowed_statuses, row["id"])
            self.assertTrue(audit.get("method"), row["id"])
            self.assertTrue(audit.get("evidence_urls"), row["id"])
            self.assertTrue(audit.get("verified_facts"), row["id"])
            self.assertTrue(audit.get("limitations"), row["id"])
            self.assertTrue(
                all(url.startswith(("https://", "http://")) for url in audit["evidence_urls"]),
                row["id"],
            )
        self.assertEqual(
            fixture["audit_summary"]["attachment_items"],
            len(rows),
        )
        self.assertEqual(
            fixture["audit_summary"]["full_article_body_or_same_publisher_copy_confirmed"],
            sum(
                row["source_audit"]["status"] in {
                    "exact_source_full_body_direct_http",
                    "same_publisher_canonical_full_body",
                    "exact_article_full_text_search_index",
                    "same_publisher_amp_full_body",
                    "same_publisher_syndication_full_body",
                    "publisher_canonical_full_text_search_index",
                }
                for row in rows
            ),
        )
        self.assertEqual(
            fixture["audit_summary"]["page_header_or_description_only"],
            sum(row["source_audit"]["status"] in {
                "exact_page_title_subheading_only",
                "direct_page_title_description_video_body_not_extracted",
            } for row in rows),
        )
        self.assertEqual(
            fixture["audit_summary"]["full_body_or_underlying_origin_unavailable"],
            sum(row["source_audit"]["status"] in {
                "google_news_shell_underlying_origin_unresolved",
                "exact_article_body_unavailable_duplicate_event",
            } for row in rows),
        )
        by_id = {row["id"]: row for row in rows}
        for group, ids in fixture["duplicate_groups"].items():
            self.assertEqual({by_id[item_id]["event_group"] for item_id in ids}, {group})
        self.assertEqual(
            by_id["trump_investment_claim_yonhap_tv"]["decision"],
            "hold_video_body_transcript_unverified",
        )
        self.assertEqual(
            by_id["trump_korea_67tn_investment_claim"]["decision"],
            "publish_with_claim_attribution_and_official_caveat",
        )
        self.assertEqual(
            by_id["aftermarket_small_move"]["decision"],
            "attach_as_market_reaction_not_standalone_duplicate",
        )
        self.assertEqual(by_id["korea_selloff_newsis_photo"]["source_audit"]["status"],
                         "exact_article_body_unavailable_duplicate_event")
        self.assertEqual(by_id["korea_selloff_seoul"]["publisher"], "서울신문")

    def test_verified_lg_cloid_humanoid_launch_is_eligible_and_cross_publisher_deduped(self):
        body = (
            "LG전자는 두 발로 걷는 휴머노이드 로봇 '클로이드'를 내년 초에 출시할 예정이다. "
            "이번 제품 개발에는 LG전자의 액추에이터, LG이노텍의 센서, LG에너지솔루션의 배터리 등 "
            "주요 계열사의 기술과 역량이 결집된다. LG그룹은 계열사 역량을 활용해 로봇 사업에 속도를 낼 계획이다."
        )
        first = alert(
            "단독 LG전자, 두 발로 걷는 휴머노이드 '클로이드' 내년 초 출시",
            body,
            "https://www.news1.kr/industry/general-industry/6320026",
        )
        first["published"] = "2026-10-15T07:16:00+09:00"
        first["telegram_core_fact"] = radar.detailed_article_core(
            first["source_title"], body, first["published"],
        )
        audit = materiality.assess(first["source_title"], body, published=first["published"])
        self.assertEqual(audit["disposition"], "keep", audit)
        self.assertGreaterEqual(audit["priority"], 2, audit)
        self.assertEqual(audit["news_value_rank"], 3, audit)
        self.assertEqual(
            audit["equity_publication"],
            {"eligible": True, "reason": "verified_listed_humanoid_launch_with_group_component_chain"},
        )
        self.assertIn("2027년 초 출시할 예정", first["telegram_core_fact"])
        self.assertEqual(radar.source_core_fact_errors(first), [])

        reprint = alert(
            "LG전자 휴머노이드 로봇 클로이드, 2027년 초 공개 예정",
            body.replace("내년 초에 출시할 예정이다", "2027년 초 공개를 목표로 한다"),
            "https://example.com/lg-cloid-reprint",
        )
        reprint["published"] = "2026-10-15T08:00:00+09:00"
        self.assertEqual(
            materiality.source_event_identity(first),
            materiality.source_event_identity(reprint),
        )

        with patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}), patch.object(radar.base, "kst_now", return_value=NOW):
            selected = radar.quality_display_alerts([first], 1)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["link"], first["link"])
        self.assertIn("클로이드", selected[0]["telegram_core_fact"])

    def test_kb_samsung_cxmt_gap_reprints_share_one_underlying_event_identity(self):
        body = (
            "KB증권은 삼성전자와 중국 창신메모리(CXMT)의 기술 격차가 최대 7년에 달한다고 분석했다. "
            "중국 업체의 추격에 대한 시장 우려는 과도하며, 삼성전자는 선단 공정과 HBM 기술을 고도화하고 있다고 평가했다."
        )
        variants = (
            alert("삼성전자, CXMT와 기술격차 최대 7년…시장 우려 과도", body,
                  "https://www.hankyung.com/article/2026101528166"),
            alert("KB證 '삼전, 창신메모리 기술격차 최대 7년…시장 우려 과도'", body,
                  "https://www.newsis.com/view/NISX20261015_0003826572"),
            alert("CXMT 추격은 착시…삼성전자 기술 진입장벽 높다-KB", body,
                  "https://www.mt.co.kr/stock/2026/10/15/2026101508284577628"),
        )
        identities = {materiality.source_event_identity(item) for item in variants}
        self.assertEqual(len(identities), 1, identities)
        self.assertTrue(next(iter(identities)).startswith("source_event:v2:samsung_cxmt_analyst_gap:"))

    def test_oct15_semiconductor_selloff_and_sidecar_reprints_share_one_session_identity(self):
        cases = (
            {**alert(
                "오늘 더 빠진다 프리마켓서 삼전닉스 6·7%대 하락",
                "15일 오전 8시27분 삼성전자는 6.68%, SK하이닉스는 7.54% 하락했다. "
                "미국 9월 CPI는 전년 대비 3.7% 올라 예상치 3.6%를 웃돌았다.",
                "https://www.mt.co.kr/stock/2026/10/15/2026101508353838323",
            ), "published": "2026-10-15T08:30:00+09:00"},
            {**alert(
                "속보 삼전 -6%·하이닉스 -8%…코스피 매도 사이드카",
                "삼성전자와 SK하이닉스 주가 급락으로 코스피에 매도 사이드카가 발동됐다. "
                "삼성전자 -6%, SK하이닉스 -8%를 기록했다.",
                "https://www.seoul.co.kr/news/economy/securities/2026/10/15/20261015500023",
            ), "published": "2026-10-15T14:00:00+09:00"},
            {**alert(
                "검은 목요일 코스피·코스닥 매도 사이드카 발동",
                "코스피와 코스닥에 매도 사이드카가 발동했다. 삼성전자와 SK하이닉스도 급락했다.",
                "https://www.newsis.com/view/NISX20261015_0003826841",
            ), "published": "2026-10-15T14:05:00+09:00"},
        )
        identities = {materiality.source_event_identity(item) for item in cases}
        self.assertEqual(len(identities), 1, identities)
        self.assertEqual(next(iter(identities)), "source_event:v2:korea_equity_selloff_episode:2026-10-15")

    def test_live_quality_gate_rejects_hypothetical_flow_advice_and_opinion_but_keeps_measured_shock(self):
        now = dt.datetime(2026, 10, 15, 10, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        cases = (
            (
                "리밸런싱 연기 안 했다면 국민연금 하루 8000억원 매도했을 것",
                "국민연금은 리밸런싱이 연기되지 않았다면 하루 8000억원을 순매도했을 것으로 추산됐다.",
                "hypothetical_investor_flow_without_observed_trade",
            ),
            (
                "전문가 추천 포트폴리오…주식 50%, ETF 30% 담아라",
                "전문가가 권한 자산 배분 전략이다. 금리와 경기 흐름을 고려해 투자 비중을 조절하라고 조언했다.",
                "personal_investment_strategy_without_observed_market_event",
            ),
            (
                "노벨상 수상자, 트럼프 ICC 제재 비판",
                "수상자는 국제형사재판소(ICC)에 대한 미국의 제재를 비판했다. "
                "앞서 트럼프 행정부는 ICC 제재를 발표했으며 조치는 6개월 뒤 발효된다.",
                "opinion_without_new_policy_or_market_action",
            ),
        )
        with patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}), patch.object(radar.base, "kst_now", return_value=now):
            for index, (title, body, expected_reason) in enumerate(cases):
                with self.subTest(title=title):
                    candidate = alert(title, body, f"https://example.com/live-noise-{index}")
                    self.assertEqual(radar.low_impact_live_publication_reason(candidate, now), expected_reason)
            new_policy = alert(
                "FCC, 중국산 광송수신기 수입금지안 의견수렴",
                "FCC가 데이터센터용 중국산 광송수신기의 수입금지안을 발표하고 의견수렴을 시작했다.",
                "https://example.com/live-policy-action",
            )
            self.assertEqual(radar.low_impact_live_publication_reason(new_policy, now), "")

            shock = alert(
                "프리마켓 삼전 6.68%·SK하이닉스 7.54% 하락…미 CPI 예상 상회",
                "15일 오전 8시27분 삼성전자는 6.68%, SK하이닉스는 7.54% 하락했다. "
                "미국 9월 CPI는 전년 대비 3.7% 올라 예상치 3.6%를 웃돌았고, AMD와 인텔도 하락했다.",
                "https://www.mt.co.kr/stock/2026/10/15/2026101508353838323",
            )
            self.assertEqual(radar.low_impact_live_publication_reason(shock, now), "")
            assessment = radar.source_market_materiality(shock)
            self.assertEqual(assessment["disposition"], "keep", assessment)
            self.assertGreaterEqual(assessment["news_value_rank"], 3, assessment)

    def test_mask_pack_cumulative_sales_pr_is_not_a_live_market_catalyst(self):
        title = "넘버즈인, 숫자 마스크팩 1억 장 판매…국내외 유통 채널 확대"
        body = (
            "스킨케어 브랜드 넘버즈인은 자사 숫자 마스크팩의 국내외 누적 판매량이 1억 장을 돌파했다고 밝혔다. "
            "판매량은 2022년부터 2026년 10월까지 전 제품 실적을 합산했으며 회사 자체 집계 기준이다. "
            "현재 올리브영, 아마존, 큐텐에서 판매 중이다. 신규 계약이나 기간 매출 공시는 없었다."
        )
        audit = materiality.assess(title, body)
        self.assertEqual(audit["disposition"], "exclude", audit)
        self.assertEqual(audit["reason"], "cumulative_retail_unit_milestone_without_period_financials", audit)

    def test_live_rank_two_candidate_does_not_fill_an_empty_slot(self):
        candidate = alert("시장 전망 기사", "시장에 대한 단순 논평입니다.")
        now = NOW
        audit = {"disposition": "keep", "priority": 2, "news_value_rank": 2,
                 "transmission_scope_rank": 2, "focus": 1, "axes": [], "reason": "test"}
        with (
            patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}),
            patch.object(radar.telegram, "display_alerts", side_effect=lambda items, _limit: items),
            patch.object(radar.base, "kst_now", return_value=now),
            patch.object(radar, "source_market_materiality", return_value=audit),
        ):
            self.assertEqual(radar.quality_display_alerts([candidate], 7), [])
        self.assertEqual(candidate["_exclusion_reason"], "live_quality_floor_below_rank_3_without_market_wide_scope")

    def test_oct23_production_noise_is_withheld_and_headline_contract_must_be_primary(self):
        now = dt.datetime(2026, 10, 23, 20, 30, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        candidates = [
            alert(
                "AIDC 임대형 세액공제 사각지대…재정당국과 신속 협의",
                "업계는 임대형 AI 데이터센터가 현행 세액공제 대상에서 빠질 수 있다고 주장했다. "
                "배경훈 부총리는 재정당국과 신속히 협의하겠다고 말했다. "
                "구체적인 제도 변경, 세액공제 규모, 시행 일정은 제시되지 않았다.",
                "https://example.com/aidc-tax-consultation",
            ),
            alert(
                "권익위, 서천군 기산면 농업용수 부족 민원 조정으로 해결",
                "국민권익위원회는 충남 서천군 7개 마을 농업용수 부족 민원을 조정으로 해결했다. "
                "수문을 열어 농업용수를 보충하기로 했다.",
                "https://example.com/local-water-mediation",
            ),
            alert(
                "러·우, 3자협상 재개 논의 중 치열한 공방전…집속탄 미사일도",
                "우크라이나와 러시아가 미사일 공격을 주고받았고 전선에서 교전이 이어졌다. "
                "양측 발표는 전황과 피해 상황을 전했다.",
                "https://example.com/battle-recap",
            ),
            alert(
                "[영상] '극초음속 무장' 14조짜리 美스텔스구축함 3번함…해상시험 준비",
                "HII는 미 해군과 구축함 해상시험 지원을 위한 9천9백만 달러 계약을 체결했다. "
                "기사는 구축함 3번함의 해상시험 준비 상황을 다뤘다.",
                "https://example.com/destroyer-trial-background-contract",
            ),
        ]
        audit = {
            "disposition": "keep", "priority": 2, "news_value_rank": 4,
            "transmission_scope_rank": 3, "focus": 80, "axes": ["earnings"],
            "reason": "production-regression-fixture", "evidence": [],
        }

        def materiality_for(candidate):
            value = dict(audit)
            if "스텔스구축함" in candidate["source_title"]:
                value["evidence"] = [{"kind": "commercial_order", "source_excerpt": "배경 계약"}]
            return value

        with (
            patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}),
            patch.object(radar.telegram, "display_alerts", side_effect=lambda items, _limit: items),
            patch.object(radar.base, "kst_now", return_value=now),
            patch.object(radar, "source_market_materiality", side_effect=materiality_for),
        ):
            self.assertEqual(radar.quality_display_alerts(candidates, 10), [])

        self.assertTrue(candidates[0]["_exclusion_reason"].endswith(
            "tax_policy_consultation_without_instrument_budget_or_execution"))
        self.assertTrue(candidates[1]["_exclusion_reason"].endswith(
            "local_water_mediation_without_listed_market_transmission"))
        self.assertTrue(candidates[2]["_exclusion_reason"].endswith(
            "military_update_without_observed_market_or_supply_channel"))
        self.assertEqual(candidates[3]["_exclusion_reason"],
                         "headline_materiality:contract_fact_is_incidental_to_noncontract_headline")

        real_contract = alert(
            "미 해군, HII와 구축함 해상시험 9천9백만달러 계약",
            "미 해군은 HII와 구축함 해상시험 지원 계약을 체결했다.",
            "https://example.com/foreground-contract",
        )
        real_contract["market_materiality"] = {
            "evidence": [{"kind": "commercial_order", "source_excerpt": "공급 계약 체결"}],
        }
        with patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            self.assertEqual(radar.live_headline_materiality_reason(real_contract), "")

        current_war_energy_shock = alert(
            "이란 미사일 공격에 브렌트유 7% 급등",
            "이란의 미사일 공격이 확대되자 브렌트유가 7% 급등했다.",
            "https://example.com/war-energy-shock",
        )
        with patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            self.assertEqual(radar.low_impact_live_publication_reason(current_war_energy_shock, now), "")

    def test_oct23_identical_hd_hyundai_kiewit_shipyard_jv_is_cross_publisher_duplicate(self):
        first_title = "김동관은 인수, 정기선은 신설…HD현대·한화, 美 조선업 선점 경쟁"
        first_core = (
            "HD현대는 미국 대형 건설·엔지니어링·인프라 기업 키윗(Kiewit)과 조선 합작법인(JV) 설립 계약을 체결했다고 23일 밝혔다. "
            "한화가 기존 조선소를 인수해 생산기반을 확보했다면, HD현대는 미국 현지 기업과 손잡고 새 생산시설을 구축하는 '그린필드' 투자를 택했다."
        )
        second_title = "HD현대, 미국에 합작 조선소 설립…1천500불 마스가 승부수(종합)"
        second_core = (
            "HD현대는 22일(현지시간) 미국 텍사스주 휴스턴에서 키윗과 조선 합작법인 설립 계약을 체결했다고 23일 밝혔다. "
            "필리조선소를 인수한 한화에 이어 HD현대도 미국에 생산 거점을 구축하면서, 한미 조선협력 프로젝트 '마스가'(MASGA)를 겨냥한 국내 조선사들의 현지 진출이 가속하는 모양새다."
        )
        self.assertTrue(materiality.same_headline_event(first_title, second_title, first_core, second_core))

        first_signature = materiality.executed_joint_venture_signatures(first_core)
        different_partner = materiality.executed_joint_venture_signatures(
            first_core.replace("키윗(Kiewit)", "삼성전자")
        )
        mou_stage = materiality.executed_joint_venture_signatures(
            first_core.replace("설립 계약을 체결", "설립 MOU를 체결")
        )
        self.assertTrue(first_signature)
        self.assertFalse(first_signature & different_partner)
        self.assertFalse(first_signature & mou_stage)

    def test_live_filter_skips_routine_single_issuer_quarterly_dividends_but_keeps_major_shift(self):
        routine_cases = (
            (
                "머피 USA, 분기배당 0.72달러로 11% 인상",
                "미국 주유소·편의점 운영업체 머피 USA(MUSA)는 이사회가 보통주 1주당 분기 현금배당금을 "
                "0.72달러로 결정했다고 발표했다. 직전 분기보다 11% 인상됐고 시가배당률은 0.5% 안팎이다.",
            ),
            (
                "아르다 메탈 패키징, 분기배당 주당 0.10달러…예상 배당률 8.71%",
                "아르다 메탈 패키징(AMBP)이 이사회에서 보통주 1주당 0.10달러의 분기 중간배당을 승인했다고 발표했다. "
                "예상 배당률은 8.71%다.",
            ),
        )
        now = dt.datetime(2026, 10, 23, 20, 30, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        with patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            for index, (title, body) in enumerate(routine_cases):
                with self.subTest(title=title):
                    item = alert(title, body, f"https://example.com/routine-dividend-{index}")
                    self.assertEqual(
                        radar.low_impact_live_publication_reason(item, now),
                        "routine_single_issuer_quarterly_dividend_without_material_policy_change",
                    )
            material_change = alert(
                "삼성전자, 분기배당 2배 인상…주주환원 정책 전환",
                "삼성전자는 분기배당을 두 배로 늘리고 주주환원 정책을 전환한다고 발표했다.",
                "https://example.com/material-dividend-policy-change",
            )
            self.assertEqual(radar.low_impact_live_publication_reason(material_change, now), "")

            frontier_ai = alert(
                "배경훈, 독파모와 분리해 프론티어 AI 지원…1만 GPU 별도 공모·출자",
                "정부는 기존 독파모의 GPU 1000장 수준 지원과 별도로 1만 장 이상 규모의 프론티어 AI 지원을 추진한다. "
                "기존 출연 방식 대신 별도 공모·출자 구조로 전환하지만 구체적인 출자 구조와 SPC 설립 여부는 미확정이다.",
                "https://example.com/frontier-ai-support-structure",
            )
            self.assertEqual(radar.low_impact_live_publication_reason(frontier_ai, now), "")
            frontier_core = radar.verified_alert_core(frontier_ai, frontier_ai["source_title"])
            self.assertIn("1만장 이상 GPU", frontier_core)
            self.assertIn("별도 공모·출자", frontier_core)
            self.assertIn("SPC 등 세부 투자구조는 미정", frontier_core)
            self.assertTrue(radar.core_sentence_is_complete(frontier_core), frontier_core)
            self.assertFalse(
                radar.source_core_fact_errors({**frontier_ai, "telegram_core_fact": frontier_core}),
                frontier_core,
            )

    def test_skydance_investment_core_reports_acquisition_debt_and_financing_pressure(self):
        title = "머스크, 美 '미디어 공룡' 스카이댄스에 10억달러 투자…엘리슨家와 인연"
        body = (
            "일론 머스크 테슬라 최고경영자가 스카이댄스에 10억달러를 투자했다고 CNBC가 소식통을 인용해 보도했다. "
            "머스크의 투자는 스카이댄스가 추진하는 자금 조달 계획의 일환이다. "
            "파라마운트는 워너브러더스 디스커버리(WBD) 인수를 위해 520억 달러 규모 신규 부채를 조달했으며 "
            "일부는 금리가 9%에 육박한다. AP통신에 따르면 스카이댄스의 예상 순부채는 800억 달러로 추산된다."
        )
        item = alert(title, body, "https://www.newsis.com/view/NISX20261023_0003837719")
        core = radar.verified_alert_core(item, title)
        self.assertIn("10억달러", core)
        self.assertIn("520억달러 신규차입", core)
        self.assertIn("9%에 육박", core)
        self.assertIn("예상 순부채는 800억달러", core)
        self.assertNotIn("엘리슨", core)
        self.assertFalse(radar.source_core_fact_errors({**item, "telegram_core_fact": core}), core)

        stale_relationship_only = (
            "일론 머스크 테슬라 최고경영자가 스카이댄스에 10억달러를 투자했다고 CNBC가 보도했다. "
            "래리 엘리슨은 과거 머스크의 트위터 인수에 투자했다."
        )
        self.assertEqual(radar.skydance_acquisition_financing_core(title, stale_relationship_only), "")

    def test_listed_issuer_investigation_core_uses_the_headline_event_and_denial(self):
        title = "공정위, '식자재 입찰 담합 의혹' CJ프레시웨이 현장 조사"
        body = (
            "공정거래위원회는 CJ프레시웨이[051500]의 식자재 입찰 담합 의혹과 관련해 현장 조사에 착수했다. "
            "CJ프레시웨이는 입찰 담합 혐의를 부인했다. "
            "CJ프레시웨이는 CJ그룹 계열사로 학교와 기업 구내식당에 식자재를 공급한다."
        )
        item = alert(title, body, "https://www.yna.co.kr/view/AKR20261023082200002")
        normalized = radar.normalize_alert_for_output(item)
        core = normalized["telegram_core_fact"]
        self.assertIn("CJ프레시웨이", core)
        self.assertIn("입찰 담합 의혹", core)
        self.assertIn("조사", core)
        self.assertIn("혐의를 부인", core)
        self.assertTrue(radar.core_sentence_is_complete(core), core)
        self.assertLessEqual(len(core), radar.GAMEJOA_CORE_MAX_CHARS, core)
        self.assertFalse(radar.source_core_fact_errors(normalized), core)
        audit = radar.source_market_materiality(item)
        self.assertEqual(audit["reason"], "verified_listed_issuer_regulatory_investigation", audit)
        self.assertEqual(audit["evidence"][0]["kind"], "policy_scope_or_stage", audit)

        foreign_title = "SEC, '회계 공시 의혹' 아크미디어 현장 조사"
        foreign_body = (
            "SEC는 NYSE: ACM인 아크미디어의 회계 공시 의혹을 조사하고 있다. "
            "아크미디어는 관련 의혹을 부인했다."
        )
        foreign_observation = radar.listed_company_investigation_observation(foreign_title, foreign_body)
        self.assertIn("회계 공시 의혹", foreign_observation["core"])
        self.assertNotIn("식자재", foreign_observation["core"])
        self.assertEqual(
            radar.listed_company_investigation_observation(
                foreign_title, foreign_body.replace("NYSE: ACM", "해외 기업")
            ),
            {},
        )

    def test_live_rank_rescues_confirmed_market_transactions_and_quantified_flows(self):
        cases = (
            (
                "confirmed_mna",
                "TPG, 롯데렌탈 1조3000억원 인수 계약",
                "TPG는 롯데렌탈을 1조3000억원에 인수하기로 했고 인수 자금을 자기자본으로 조달한다.",
                4,
            ),
            (
                "aggregate_etf_outflow",
                "변동성에 질렸나, 국내 ETF서 7000억원 자금 유출",
                "국내 ETF에서 4일 만에 7000억원이 빠져나왔으며 단일종목 레버리지 규제 이후 자금 흐름이 바뀌었다.",
                4,
            ),
            (
                "convertible_ownership_change",
                "SK하이닉스, 키옥시아 최대주주 변경…CB 전환·경쟁당국 승인 변수",
                "SK하이닉스는 키옥시아 관련 CB를 주식으로 전환하고 경쟁당국 승인을 거쳐야 의결권을 확보할 수 있다.",
                3,
            ),
        )
        now = dt.datetime(2026, 10, 9, 17, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        with (
            patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}),
            patch.object(radar.base, "kst_now", return_value=now),
            patch.object(radar.telegram, "display_alerts", side_effect=lambda items, _limit: items),
        ):
            for name, title, body, expected_rank in cases:
                with self.subTest(name=name):
                    candidate = alert(title, body)
                    candidate["published"] = now.isoformat()
                    audit = materiality.assess(title, body, published=now.isoformat())
                    self.assertEqual(audit["disposition"], "keep", audit)
                    self.assertEqual(audit["news_value_rank"], expected_rank, audit)
                    self.assertEqual(len(radar.quality_display_alerts([candidate], 1)), 1)

        exploratory = materiality.assess(
            "TPG, 롯데렌탈 인수 검토",
            "TPG가 롯데렌탈 인수 가능성을 검토하고 있으며 구체적 합의나 계약은 없다.",
        )
        self.assertNotEqual(exploratory.get("news_value_rank"), 4, exploratory)

    def test_macro_release_surprise_ranks_above_routine_yield_change(self):
        surprise = materiality.assess(
            "미 9월 CPI 3.7%…예상치 웃돌아",
            "미국 9월 소비자물가 상승률은 3.7%로 시장 예상치 3.6%를 웃돌았다.",
        )
        routine = materiality.assess(
            "국고채 금리 하락",
            "국고채 3년물 금리는 5bp 하락한 연 3.960%를 기록했다.",
        )
        self.assertGreaterEqual(surprise["news_value_rank"], 4, surprise)
        self.assertLess(routine["news_value_rank"], 4, routine)

    def test_oct14_low_signal_theme_rally_and_incubatee_profile_do_not_fill_live_slots(self):
        now = dt.datetime(2026, 10, 14, 1, 23, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        cases = (
            (
                '"호남 반도체 속도전…최태원 한마디에 테마주 이틀 연속 불기둥',
                '시장 일각에서는 반도체 팹(생산 시설) 착공에 필수적인 시멘트·전기 등 인프라 기업과 '
                '반도체 부품·테스트 기업 등을 호남 반도체 클러스터 테마주로 꼽는다.',
                'thematic_stock_rally_without_verified_company_or_market_event',
            ),
            (
                '[한국건설기술연구원 스마트건설지원센터 보육기업 CEO] '
                '초경량·고출력 태양광 모듈을 개발하는 기업 에이스인벤터',
                '현재 경기도 화성에 50MW급 태양광 모듈 생산라인을 구축하고, 초경량·고출력 태양광 모듈과 '
                '건물일체형 태양광 모듈을 개발·생산하고 있다. 에이스인벤터는 아이템을 인정받아 '
                '한국건설기술연구원 스마트건설지원센터 보육기업으로 선정됐다.',
                'startup_profile_without_new_verified_execution',
            ),
        )
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=now):
            for index, (title, body, expected_reason) in enumerate(cases):
                with self.subTest(title=title):
                    candidate = alert(title, body, f'https://www.hankyung.com/article/20261014{index:05d}')
                    candidate['published'] = '2026-10-13T15:00:00+09:00'
                    audit = radar.source_market_materiality(candidate)
                    self.assertEqual(audit['disposition'], 'exclude', audit)
                    self.assertEqual(audit['reason'], expected_reason, audit)
                    self.assertEqual(radar.quality_display_alerts([candidate], 7), [])

        positive_controls = (
            (
                '호남 반도체 속도전…테마주 강세 속 상장사 500억원 장비 공급계약',
                '코스닥 상장사 한미반도체는 호남 반도체 클러스터 신규 팹에 '
                '500억원 규모의 테스트 장비 공급 계약을 체결했다고 공시했다.',
            ),
            (
                '[한국건설기술연구원 보육기업 CEO] 에이스인벤터, 120억원 투자유치',
                '에이스인벤터는 기관투자자로부터 120억원을 유치하고 '
                'AI 데이터센터용 전력반도체 생산라인에 신규 투자한다고 공시했다.',
            ),
        )
        for title, body in positive_controls:
            with self.subTest(positive_title=title):
                audit = materiality.assess(title, body, published='2026-10-14T01:00:00+09:00')
                self.assertEqual(audit['disposition'], 'keep', audit)
                self.assertGreaterEqual(audit['priority'], 2, audit)

    def test_oct13_live_low_signal_audit_estimate_and_local_seedling_asset_are_withheld(self):
        hearing_title = '"상표출원 심사 1년↑…소상공인·중소기업 피해 연간 3조 추정"'
        hearing_body = (
            '(대전=연합뉴스) 이주형 기자 = 13일 정부대전청사에서 열린 국회 산업통상자원중소벤처기업위원회의 '
            '지식재산처 국정감사에서 특허·상표 심사가 장기간 지연되며 기업 기술 보호와 신제품 출시에 차질을 빚고 있다는 지적이 나왔다. '
            '더불어민주당 전은수(충남 아산을) 의원은 "지난해 우리나라 상표 출원 심사 1차 처리 기간은 12.6개월로 '
            '0.52개월이 걸리는 유럽연합(EU)은 물론, 미국(6.1개월)이나 일본(6.9개월)보다도 두배 가까이 길다"며 '
            '"유행에 민감한 패션과 뷰티, 식품 분야는 아이디어가 나온 지 한 달 안에도 모방상품이 개발·출시되고 있다"고 말했다. '
            '실제 화장품은 제조업자개발생산(ODM) 방식을 활용하면 2∼3개월 만에 출시할 수 있고, 식품은 유행에 따라 '
            '2주 만에 신제품을 선보이는 사례도 있다. 우리나라 상표출원 건수는 2023년 31만3천533건 이후 매년 늘어나고 있으나 '
            '심사관 수는 2023년 160명에서 2024년 177명으로 17명 늘어난 이후 올해까지 변동이 없는 상황이다. '
            '올해 상반기 기준 상표 출원 건수는 약 18만 건으로 역대 최고치를 기록했으며, 개인과 소상공인이 전체 출원의 50.7%를 차지했다. '
            '전 의원은 "자금과 법률 대응력이 부족한 소상공인과 중소기업은 상표 등록 지연으로 모방상품에 대응하기 어렵고, '
            '상표 등록이 거절되면 제품 개발과 마케팅에 투입한 비용까지 손실을 볼 수 있다"고 우려했다. '
            '이어 "상표 심사가 6개월 이상 지연될 경우 매출 감소에 따른 경제적 피해가 연간 약 3조원으로 추정된다"고 질타했다. '
            '이에 대해 김용선 지식재산처장은 "심사 기간을 줄이려고 노력 중이나 워낙 물량이 늘어나다 보니 고민이 많다"며 '
            '"바람직한 상표 심사 기간은 6개월 내로 하는 것을 목표로 하고 있다. 연도별 심사인력 증원과 예산 확보, AI 시스템 개발을 '
            '포함한 실행계획을 마련해 보고하겠다"고 말했다.'
        )
        seedling_title = '경북농업자원관리원, 영천포장 딸기묘 생산 거점 확대'
        seedling_body = (
            '경북도 농업자원관리원은 13일 영천포장을 연간 20만주의 딸기 우량 원묘를 생산·공급하는 거점으로 확대한다고 밝혔다. '
            "농림축산식품부 주관 '2027년 종자산업기반구축사업' 공모에 선정돼 최근 국비 7억원을 확보한 데 따른 것이다. "
            '관리원은 국비 포함 14억원을 투입해 영천포장에 종묘생산온실 3300㎡와 저온저장시설·창고 165㎡를 추가로 건립한다. '
            '현재 영천포장에는 종묘생산온실 5110㎡와 저온저장시설 251㎡가 있다. 관리원은 2017년부터 우량 종묘 생산·공급체계를 '
            '구축해 현재 연간 12만주를 공급하고 있다. 이번 투자로 생산시설이 추가되면 공급 규모는 연간 20만주로 늘어난다. '
            '관리원에 따르면 도내 딸기 농가의 80%가 자가육묘를 함으로써 매년 바이러스와 토양 전염성 병해 발생, 종자 순도 저하, '
            '생산성 감소 등의 문제가 이어지고 있고 농가의 육묘 수요에 비해 전문적인 우량 종묘 공급은 부족한 실정이다. '
            '우량 무병묘를 사용하면 주당 생산량이 기존 농가보다 20% 늘어나는 것으로 나타났다. '
            '관리원은 딸기종묘 공급체계를 현재의 선도농가 중심에서 시·군 거점 전문육묘장, 농업기술센터, 수출시범단지 등과 '
            '협력망을 구축하는 방향으로 개편해 무병묘 보급률을 2029년 68%, 2032년 100%로 올린다는 방침이다.'
        )
        published = '2026-10-13T15:12:00+09:00'
        cases = (
            (hearing_title, hearing_body, 'earnings_or_guidance',
             'parliamentary_hearing_conditional_harm_estimate_without_executed_policy_or_listed_issuer'),
            (seedling_title, seedling_body, 'physical_supply_or_capacity',
             'regional_public_agriculture_capacity_without_listed_or_national_market_channel'),
        )
        now = dt.datetime(2026, 10, 13, 19, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=now):
            for title, body, kind, expected_reason in cases:
                with self.subTest(title=title):
                    assessment = materiality.assess(title, body, published=published)
                    self.assertFalse(assessment['equity_publication']['eligible'], assessment)
                    self.assertEqual(assessment['equity_publication']['reason'], expected_reason)
                    candidate = alert(title, body, 'https://www.newsis.com/view/NISX20261013_0003824146')
                    candidate.update(published=published, publisher='뉴시스')
                    self.assertEqual(radar.quality_display_alerts([candidate], 7), [])

        enacted_hearing_body = hearing_body + (
            ' 지식재산처는 심사관 50명 증원 예산 80억원을 2027년도 예산에 편성하고, '
            '2027년 1월 1일부터 6개월 심사 기준을 시행한다고 발표했다.'
        )
        enacted = materiality.equity_publication_assessment(
            hearing_title, [{'kind': 'policy_scope_or_stage', 'source_excerpt': enacted_hearing_body}],
            body=enacted_hearing_body, published=published,
        )
        self.assertTrue(enacted['eligible'], enacted)

        listed_supplier_title = '농우바이오, 경북 영천포장에 딸기 무병묘 30억원 공급 계약'
        listed_supplier_body = (
            '코스닥 상장 종자기업 농우바이오는 경북 영천포장에 딸기 무병묘 30억원어치를 공급하는 계약을 체결했다. '
            + seedling_body
        )
        listed_supplier = materiality.equity_publication_assessment(
            listed_supplier_title, [{'kind': 'commercial_order', 'source_excerpt':
                              '농우바이오는 딸기 무병묘 30억원 공급 계약을 체결했다.'}],
            body=listed_supplier_body, published=published,
        )
        self.assertTrue(listed_supplier['eligible'], listed_supplier)

        national_market_body = seedling_body + (
            ' 전국 도매시장 딸기 평균 가격은 전년 동기보다 35% 상승했고 산지 출하량은 20% 감소했다.'
        )
        self.assertEqual(
            materiality.nonmaterial_publicity_reason(seedling_title, national_market_body, False, published),
            '',
        )

    def test_oct13_crude_and_naphtha_briefing_reprints_share_event_identity(self):
        published = '2026-10-13T13:12:00+09:00'
        yonhap = alert(
            '경유 공급 우려에 정부 "물량 문제 없어…11월까지 원유 100%" | 연합뉴스',
            '정부가 10∼11월 원유 물량을 전년 평균 대비 100% 이상 확보했다고 밝혔다. '
            '산업통상부는 13일 "10∼11월 원유 도입물량은 전년 평균 대비 100% 이상 확보하고 있다"며 '
            '"나프타는 10월 물량을 수요 대비 100% 이상, 11월 물량도 수요 대비 100% 수준으로 확보했다"고 설명했다.',
            'https://www.yna.co.kr/view/AKR20261013086800003',
        )
        newsis = alert(
            '"11월까지 100% 이상 확보"…원유·나프타 수급 이상無',
            '산업통상부는 13일 브리핑을 통해 10월과 11월 원유 도입 물량은 전년 평균 대비 100% 이상 확보했다고 밝혔다. '
            '석유화학 원료인 나프타도 10월 물량은 수요 대비 100% 이상 확보했고 '
            '11월 물량은 수요 대비 100% 수준으로 확보했다.',
            'https://www.newsis.com/view/NISX20261013_0003823838',
        )
        for candidate in (yonhap, newsis):
            candidate['published'] = published
        yonhap_terms = materiality.public_energy_supply_assurance_observation(
            yonhap['source_title'], yonhap['source_body'], published,
        )
        newsis_terms = materiality.public_energy_supply_assurance_observation(
            newsis['source_title'], newsis['source_body'], published,
        )
        self.assertTrue(yonhap_terms, yonhap['source_body'])
        self.assertTrue(newsis_terms, newsis['source_body'])
        self.assertEqual(yonhap_terms, newsis_terms, (yonhap_terms, newsis_terms))
        yonhap_identity = materiality.source_event_identity(yonhap)
        newsis_identity = materiality.source_event_identity(newsis)
        self.assertTrue(yonhap_identity.startswith('source_event:v2:public_energy_supply_assurance:'), yonhap_identity)
        self.assertEqual(yonhap_identity, newsis_identity)
        self.assertEqual(radar.alert_dedup_key(yonhap), radar.alert_dedup_key(newsis))
        next_day = {**newsis, 'published': '2026-10-14T08:00:00+09:00'}
        self.assertEqual(materiality.source_event_identity(newsis), materiality.source_event_identity(next_day))
        now = dt.datetime.fromisoformat(published)
        with tempfile.TemporaryDirectory() as folder, patch.object(telegram, 'SEEN_PATH', Path(folder) / 'seen.json'):
            telegram.record_seen_alerts([yonhap], now)
            fresh, skipped = telegram.filter_previously_seen_alerts(
                [newsis], now + dt.timedelta(hours=1), 'live',
            )
            self.assertFalse(fresh)
            self.assertEqual(len(skipped), 1)
        revised = {**newsis, 'source_body': newsis['source_body'].replace('100% 수준', '90% 수준')}
        self.assertNotEqual(materiality.source_event_identity(newsis), materiality.source_event_identity(revised))
        changed_period = {**newsis, 'source_body': newsis['source_body'].replace('10월과 11월', '9월과 10월')}
        self.assertNotEqual(materiality.source_event_identity(newsis), materiality.source_event_identity(changed_period))

    def test_local_school_meal_union_dispute_is_withheld_but_market_execution_survives(self):
        title = '전교조, 세종시 급식비 분담 축소 강력 규탄'
        body = (
            '전국교직원노동조합 세종지부가 세종시의 무상급식 지원 축소 추진을 규탄했다. '
            '세종시와 교육청은 그동안 무상급식 식품비를 50대 50으로 분담해 왔으나, '
            '세종시는 재정난을 이유로 2027년부터 분담 비율을 낮추겠다는 방침이다. '
            '노조는 시와 교육청에 현행 분담 원칙 유지를 촉구했다.'
        )
        reason = materiality.nonmaterial_publicity_reason(title, body, False, '2026-10-13T13:14:50+09:00')
        self.assertEqual(reason, 'local_school_meal_cost_dispute_without_listed_market_execution')
        national = materiality.nonmaterial_publicity_reason(
            '정부, 전국 학교급식 식품비 지원 기준 개편',
            '교육부는 전국 학교급식 식품비 지원 기준을 개편하고 내년부터 적용한다고 밝혔다.',
            False, '2026-10-13T13:14:50+09:00',
        )
        self.assertNotEqual(national, 'local_school_meal_cost_dispute_without_listed_market_execution')
        execution = materiality.nonmaterial_publicity_reason(
            title + '…급식업체와 120억원 납품 계약',
            body + ' 상장 식자재업체는 세종시와 120억원 규모의 급식 납품 계약을 체결했다.',
            True, '2026-10-13T13:14:50+09:00',
        )
        self.assertNotEqual(execution, 'local_school_meal_cost_dispute_without_listed_market_execution')

    def test_oct13_low_equity_signal_false_positives_are_withheld_but_execution_survives(self):
        cases = (
            (
                '제조현장에 AI 비전검사·공정제어…스마트비즈엑스포 개막',
                '스마트비즈엑스포가 개막해 AI 비전검사와 공정제어 솔루션을 전시했다. '
                '참가 기업별 계약, 수주, 양산, 생산성 개선 수치는 공개되지 않았다.',
                'industry_expo_or_showcase_without_company_execution_or_market_scale',
                'physical_supply_or_capacity',
            ),
            (
                '서울 달빛미식회 대행 용역 입찰 공고',
                '서울시는 달빛미식회 개최를 위해 행사 대행 용역 제안요청서를 공개했다. '
                '사업자 선정 및 계약은 아직 이뤄지지 않았다.',
                'municipal_festival_or_event_tender_without_awarded_listed_company_contract',
                'commercial_order',
            ),
            (
                '카카오게임즈 신작, 구글 플레이스토어 매출 1위',
                '출시 5일 만에 구글 플레이스토어 매출 순위 1위에 올랐다. '
                '회사는 이를 기념해 쿠폰을 제공했으며 실제 매출액이나 이용자 수는 공개하지 않았다.',
                'app_store_rank_without_measured_revenue_or_user_scale',
                'earnings_or_guidance',
            ),
            (
                '정부, 공공기관 44곳 세종 이전 계획 추진',
                '정부는 공공기관 44곳과 직원 9,929명을 세종으로 이전하는 계획을 검토하고 '
                '공청회와 의견 수렴을 진행한다. 이전 예산과 공사 발주, 시행일은 확정되지 않았다.',
                'public_agency_relocation_plan_without_funded_implementation_or_award',
                'policy_scope_or_stage',
            ),
        )
        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
            for title, body, expected_reason, evidence_kind in cases:
                with self.subTest(title=title):
                    reason = materiality.nonmaterial_publicity_reason(title, body, False, '2026-10-13T14:00:00+09:00')
                    self.assertEqual(reason, expected_reason)
                    publication = materiality.equity_publication_assessment(
                        title,
                        [{'kind': evidence_kind, 'source_excerpt': body}],
                        body=body,
                        published='2026-10-13T14:00:00+09:00',
                    )
                    self.assertFalse(publication['eligible'], publication)
                    self.assertEqual(publication['reason'], expected_reason)

        positive_controls = (
            (
                '반도체 기업, 스마트비즈엑스포서 500억원 장비 공급계약',
                '상장사 A반도체는 스마트비즈엑스포에서 고객사와 500억원 규모의 AI 장비 공급계약을 체결했고 '
                '2027년부터 납품한다.',
                True,
            ),
            (
                '서울 달빛미식회 행사 용역, 코스피 상장사 30억원 수주',
                '상장사 A사는 서울시가 발주한 달빛미식회 행사 용역 사업자로 선정돼 30억원 계약을 체결했다.',
                True,
            ),
            (
                '카카오게임즈 신작, 앱스토어 매출 1위…첫 달 결제액 100억원',
                '회사는 신작의 출시 첫 달 실제 결제액이 100억원, 다운로드는 200만건이라고 공시했다.',
                True,
            ),
            (
                '정부, 공공기관 44곳 세종 이전 확정…청사 공사 착수',
                '정부는 이전 사업비 1조 2천억원을 예산에 편성하고 세종청사 공사 시공사를 선정했다.',
                True,
            ),
        )
        for title, body, firm_event in positive_controls:
            with self.subTest(positive_title=title):
                self.assertEqual(
                    materiality.nonmaterial_publicity_reason(title, body, firm_event, '2026-10-13T14:00:00+09:00'),
                    '',
                )

        disclosed_budget_body = ' '.join(
            ['정부는 이전 계획을 발표하고 관계 기관과 협의했다.'] * 14
            + ['청사 건립 예산은 3조1000억원으로 추산했으며 내년 기본설계 예산 286억원을 반영할 계획이다.']
        )
        disclosed_budget_plan = materiality.nonmaterial_publicity_reason(
            '정부, 중앙행정기관 44곳 세종 이전 계획 발표',
            '정부는 기관 44곳과 직원 9,929명을 2027년부터 2031년까지 단계적으로 이전한다. '
            + disclosed_budget_body,
            False,
            '2026-10-13T14:00:00+09:00',
        )
        self.assertEqual(disclosed_budget_plan, '')

    def test_summary_guard_rejects_repeated_zelensky_claim(self):
        title = '젤렌스키 "정유시설 휴전은 러에만 유리…전력망도 포함해야"'
        body = (
            '젤렌스키 대통령은 에너지 휴전에는 정유시설뿐 아니라 전력망에 대한 공격 중단도 포함해야 한다고 요구했다. '
            '그는 러시아가 휴전 발표 뒤 우크라이나 에너지 시설 6곳을 공격했다고 주장했다.'
        )
        repeated = (
            '젤렌스키 대통령은 "에너지 휴전에는 정유시설뿐 아니라 전력망에 대한 공격 중단도 포함해야 한다"고 요구했다. '
            '특히 휴전에는 정유시설뿐 아니라 전력망에 대한 공격 중단도 포함해야 한다고 요구했다.'
        )
        errors = radar.source_core_fact_errors({**alert(title, body), 'telegram_core_fact': repeated})
        self.assertIn('repeated_core_claim', errors)
        concise = '젤렌스키는 정유시설 공격만 중단하는 휴전은 러시아에 유리하다며 전력망 공격 중단도 포함하라고 요구했다.'
        errors = radar.source_core_fact_errors({**alert(title, body), 'telegram_core_fact': concise})
        self.assertNotIn('repeated_core_claim', errors)

    def test_oct10_iran_market_updates_keep_distinct_events_and_drop_same_event_reprint(self):
        now = dt.datetime(2026, 10, 8, 22, 30, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        operation_title = "美, 이란 대규모 군사작전 검토…브렌트유 105달러 돌파"
        operation_reprint_title = "미국, 이란 대규모 군사작전 검토…유가 105달러 돌파"
        diplomacy_title = "트럼프, 이란에 외교적 어조…미 국채 수익률 안정"
        operation_body = (
            "미국 정부가 이란을 상대로 대규모 군사작전을 수주 내 재개하는 방안을 검토 중이다. "
            "보도는 작전이 승인되거나 실행됐다고 밝히지 않았다. 브렌트유는 배럴당 105.12달러로 올랐고 "
            "나스닥 선물은 0.73% 하락했다."
        )
        diplomacy_body = (
            "트럼프 대통령은 중간선거를 앞두고 이란 문제에 외교적 어조를 취했다. "
            "미국 국채 수익률은 안정세를 보였다는 후속 보도다."
        )

        def candidate(title, body, url, publisher):
            item = alert(title, body, url)
            item.update(
                source_title=title,
                original_news=title,
                published=now.isoformat(),
                publisher=publisher,
                iran_hormuz_escalation=True,
            )
            return item

        operation = candidate(
            operation_title, operation_body, "https://www.reuters.com/world/iran-operation-review", "Reuters",
        )
        reprint = candidate(
            operation_reprint_title, operation_body, "https://www.cnbc.com/iran-operation-review", "CNBC",
        )
        diplomacy = candidate(
            diplomacy_title, diplomacy_body, "https://www.reuters.com/world/iran-diplomacy-yields", "Reuters",
        )
        self.assertTrue(materiality.same_headline_event(
            operation_title, operation_reprint_title, operation_body, operation_body,
        ))
        self.assertFalse(materiality.same_headline_event(
            operation_title, diplomacy_title, operation_body, diplomacy_body,
        ))

        materiality_result = {
            "disposition": "keep",
            "priority": 3,
            "news_value_rank": 100,
            "transmission_scope_rank": 2,
            "focus": 1,
            "axes": ["earnings", "discount_rate"],
            "transmission_scope_reason": "verified_market_event",
        }
        with (
            patch.object(radar.telegram, "display_alerts", side_effect=lambda items, _limit: items),
            patch.object(radar.base, "kst_now", return_value=now),
            patch.object(radar, "source_market_materiality", return_value=materiality_result),
            patch.object(radar, "verified_alert_core", side_effect=lambda item, _title: item["telegram_core_fact"]),
            patch.object(radar, "source_output_aligned", return_value=True),
            patch.object(radar, "stock_market_channels", return_value=["energy", "rates"]),
            patch.object(radar, "has_stock_market_link", return_value=True),
            patch.object(radar, "has_decision_impact", return_value=True),
            patch.object(radar, "low_impact_live_publication_reason", return_value=""),
        ):
            selected = radar.quality_display_alerts([operation, reprint, diplomacy], 7)

        self.assertEqual(len(selected), 2)
        self.assertEqual(
            {item["source_title"] for item in selected},
            {operation_title, diplomacy_title},
        )

    def test_oct10_packet_corpus_is_exhaustive_and_send_is_not_implied_by_user_summary(self):
        fixture = ATTACHMENT_QUALITY_20261010
        stories = fixture["stories"]
        self.assertEqual(len(stories), fixture["input_count"])
        self.assertEqual(len({story["url"] for story in stories}), fixture["input_count"])
        self.assertEqual(
            {decision: sum(story["decision"] == decision for story in stories)
             for decision in fixture["decision_counts"]},
            fixture["decision_counts"],
        )
        self.assertIn("not independent verification", fixture["source_boundary"])
        self.assertEqual(fixture["decision_counts"]["send_candidate"], 5)
        self.assertEqual(fixture["decision_counts"]["watch_confirmation"], 3)
        self.assertEqual(fixture["decision_counts"]["exclude_current_evidence"], 2)

    def test_oct11_attachment_corpus_keeps_all_14_unique_links_and_distinct_events(self):
        fixture = ATTACHMENT_QUALITY_20261011
        stories = fixture["stories"]
        self.assertEqual(len(stories), 14)
        self.assertEqual(len(stories), fixture["input_count"])
        self.assertEqual(len({story["id"] for story in stories}), 14)
        self.assertEqual(len({story["url"] for story in stories}), 14)
        self.assertEqual(len({story["event_key"] for story in stories}), 14)
        self.assertEqual(fixture["decision_counts"], {
            "send_candidate": 4,
            "watch_confirmation": 8,
            "exclude_current_evidence": 2,
        })
        self.assertIn("not independent verification", fixture["source_boundary"])
        for story in stories:
            self.assertIn(story["source_status"], {
                "exact_link_body_checked",
                "secondary_confirmation_only",
                "exact_link_unavailable",
                "google_news_origin_unresolved",
            })
            self.assertTrue(story["decision_reason"])
            self.assertTrue(story["market_path"])

    def test_weak_live_candidates_do_not_fill_core_slots(self):
        cases = [
            (
                "대우건설, 정비사업 확대하고 데이터센터 전담팀 신설",
                "대우건설이 도시정비사업과 데이터센터를 전략사업으로 육성한다. "
                "회사는 조직개편을 단행하고 데이터센터사업팀을 신설해 시장 확대에 대응할 계획이다. "
                "올해 도시정비사업에서 역대 최고 수주 실적을 기대한다.",
                "organization_change_without_funded_or_revenue_execution",
            ),
            (
                "[오늘 이 종목] 테슬라 AI 수주 가시화 · 후공정 수혜…두산테스나 '주목'",
                "증권사 강 부장은 외국인과 기관의 매수세가 집중되는 반도체 소부장을 짚었다. "
                "그는 호실적이 기대되는 심텍과 증설 효과가 본격화되는 네패스아크, "
                "테슬라 AI 칩 수주 모멘텀을 보유한 두산테스나를 주목 종목으로 꼽았다.",
                "analyst_stock_pick_without_independent_company_action",
            ),
            (
                "SK케미칼, 2030년 매출 2.8조 목표…리사이클·AIDC 사업 확대",
                "SK케미칼은 2030년까지 매출 2조8000억원, 영업이익 3200억원을 목표로 하는 "
                "중장기 사업 성장 전략과 재무목표를 발표했다. 회사는 리사이클과 AI 데이터센터 사업을 확대할 계획이다.",
                "long_horizon_management_target_without_near_term_execution",
            ),
            (
                "임광현 '선박왕' 권혁에 세금 다 내고 한국 돌아와 사업할 것 제안",
                "임광현 국세청장은 권혁 회장이 개인 체납액 3938억원을 모두 내겠다는 계획을 밝혔고 "
                "해외 선박 5척을 담보로 제공했다고 말했다. 국세청은 세금을 다 내고 한국에 돌아와 "
                "사업하는 방안도 제안했다고 설명했다.",
                "individual_tax_collection_interview_without_equity_channel",
            ),
            (
                "부산 금융단지에 블록체인·AI 디지털금융 혁신 연구센터 개소",
                "부산에 블록체인과 인공지능(AI) 기술을 금융에 접목한 연구센터가 문을 열었다. "
                "부산시는 기업수요 기반 공동 연구·개발과 현장 맞춤형 교육, 인재 양성을 추진한다. "
                "센터는 기업의 기술개발과 사업화를 지원할 계획이다.",
                "municipal_research_center_opening_without_listed_issuer_execution",
            ),
        ]
        now = dt.datetime(2026, 10, 8, 18, 45, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        for index, (title, body, expected_reason) in enumerate(cases):
            with self.subTest(title=title):
                candidate = alert(title, body, f"https://www.newsis.com/view/NISX20261008_{index:07d}")
                candidate["published"] = now.isoformat()
                publication = materiality.equity_publication_assessment(
                    title,
                    [{"kind": "market_price_or_flow", "source_excerpt": body[:240]}],
                    body=body,
                    source_url=candidate["link"],
                    published=candidate["published"],
                )
                self.assertFalse(publication["eligible"], publication)
                self.assertEqual(publication["reason"], expected_reason, publication)
                audit = radar.source_market_materiality(candidate)
                with patch.object(radar.base, "kst_now", return_value=now):
                    selected = radar.quality_display_alerts([candidate], 7)
                self.assertEqual(selected, [])

    def test_firm_earnings_and_signed_contract_remain_eligible(self):
        cases = [
            (
                "삼성전자, 3분기 영업이익 107조원 기록",
                "삼성전자는 3분기 영업이익 107조원을 기록했다고 발표했다. "
                "외국인 투자자는 이날 삼성전자 주식을 순매도했고 주가는 보합 마감했다.",
            ),
            (
                "가온칩스 수주공시 - 주문형 반도체 설계 개발 76.7억원",
                "가온칩스(399720)는 주문형 반도체 설계 개발에 관한 단일판매·공급계약을 8일 공시했다. "
                "계약금액은 76.7억원 규모로 최근 가온칩스 매출액 685.1억원 대비 11.20% 수준이다. "
                "계약 기간은 2025년 12월 26일부터 2027년 7월 31일까지다.",
            ),
        ]
        for index, (title, body) in enumerate(cases):
            with self.subTest(title=title):
                candidate = alert(title, body, f"https://www.etnews.com/20261008000{index + 1}")
                candidate["published"] = "2026-10-08T18:45:00+09:00"
                audit = radar.source_market_materiality(candidate)
                self.assertTrue(audit["equity_publication"]["eligible"], audit)
                self.assertGreaterEqual(audit["priority"], 2, audit)

    def test_oct9_honam_site_visit_core_preserves_scale_timing_and_conditionality(self):
        title = '최태원 "전력·용수 늦어도 먼저 짓겠다"…호남 반도체 팹 속도전'
        body = (
            '최태원 SK그룹 회장이 호남 반도체 국가산업단지 후보지를 찾아 '
            '"전력과 용수 구축이 늦어져 타이밍이 늦어진다면 먼저 착공하겠다"고 밝혔다. '
            '호남 반도체 팹의 구체적인 착공 시점은 아직 정해지지 않았다. '
            '최 회장은 현재 호남 반도체 클러스터를 용인의 3분의 2 정도 규모로 계획하고 있으며, '
            '토지 수요가 더 있다면 이쪽이 더 커질 것이라고 말했다.'
        )
        candidate = alert(title, body, 'https://www.mt.co.kr/index.php/industry/2026/10/09/2026100915175278474')
        direct_core = radar.sk_honam_site_visit_core(title, body)
        self.assertTrue(direct_core, f"source-specific core was not extracted: {body}")
        self.assertIn('용인의 약 3분의 2 규모', direct_core)
        self.assertIn('전력·용수 구축이 늦어져도 먼저 착공', direct_core)
        self.assertIn('구체적인 착공 시점은 미정', direct_core)
        with patch.object(radar.base, 'kst_now', return_value=NOW):
            selected = radar.quality_display_alerts([candidate], 7)
        self.assertEqual(selected, [], "conditional site-visit remarks without an approved investment or start date must not fill a high-impact slot")

    def test_oct9_taiwan_exports_core_keeps_record_growth_and_value(self):
        title = '[올댓차이나] 9월 대만 수출 60% 급증…AI 열풍에 사상 최대'
        body = (
            '대만 9월 수출액이 872억2000만 달러로 전년 동월보다 60.9% 급증했다. '
            '월간 수출액으로는 사상 최대다. 정보통신·시청각 제품과 전자부품 수출이 늘었고 '
            'AI 서버와 고성능 컴퓨팅 수요 확대가 출하를 이끌었다.'
        )
        candidate = alert(title, body, 'https://www.newsis.com/view/NISX20261009_0003820288')
        direct_core = radar.taiwan_monthly_export_core(title, body)
        self.assertTrue(direct_core, f"source-specific core was not extracted: {body}")
        materiality_audit = radar.source_market_materiality(candidate)
        export_observation = materiality.national_export_observation(body.split('. ')[0])
        self.assertTrue(
            materiality_audit['disposition'] == 'keep',
            {"audit": materiality_audit, "focus": materiality.focus_kind(title), "export_observation": export_observation},
        )
        self.assertFalse(radar.source_core_fact_errors({**candidate, 'telegram_core_fact': direct_core}), direct_core)
        core = radar.verified_alert_core(candidate, title)
        self.assertIn('872억2000만 달러', core)
        self.assertIn('60.9%', core)
        self.assertIn('사상 최대', core)
        self.assertFalse(radar.source_core_fact_errors({**candidate, 'telegram_core_fact': core}), core)
        with patch.object(radar.base, 'kst_now', return_value=NOW):
            selected = radar.quality_display_alerts([candidate], 7)
        self.assertEqual(len(selected), 1)

    def test_oct9_pepsico_core_keeps_revenue_and_eps_guidance_directions_distinct(self):
        title = '펩시코, 3분기 매출 253억달러 5.6%↑…연간 EPS 전망 하향'
        body = (
            '펩시코는 3분기 순매출이 252억7400만 달러로 전년 동기 대비 5.6% 증가했고 '
            '핵심 EPS는 2.34달러로 2% 늘었다고 발표했다. '
            '회사는 연간 핵심 EPS 증가율 가이던스를 2.5~3.5%로 하향하고, '
            '순매출 증가율 전망은 약 6%로 상향했다. 북미 음료 자체 물량은 3% 감소했다.'
        )
        candidate = alert(title, body, 'https://www.mk.co.kr/news/stock/12171910')
        core = radar.verified_alert_core(candidate, title)
        self.assertIn('252억7400만 달러', core)
        self.assertIn('5.6%', core)
        self.assertIn('연간 핵심 EPS', core)
        self.assertIn('2.5~3.5%', core)
        self.assertIn('낮췄다', core)
        self.assertFalse(radar.source_core_fact_errors({**candidate, 'telegram_core_fact': core}), core)

    def test_administrative_terminology_article_does_not_fill_market_news_slot(self):
        title = "국토부 우리말 순화 고시 '유명무실'…여전히 일본식·전문용어 남발"
        body = (
            '올해로 한글날 제정 100돌을 맞은 가운데 국토교통부가 잘못 쓰이는 도로·철도 용어를 '
            '우리말로 순화해 사용하자며 고시 개정까지 해놓고도 관행적으로 쓰는 것으로 나타났다. '
            '국토부는 2021년 도로 분야 58개 용어를 표준화했고 2024년 철도 분야 124개 용어도 바꿨다.'
        )
        candidate = alert(title, body, 'https://www.newsis.com/view/NISX20261008_0003819295')
        audit = radar.source_market_materiality(candidate)
        self.assertLess(audit['priority'], 2, audit)
        with patch.object(radar.base, 'kst_now', return_value=NOW):
            selected = radar.quality_display_alerts([candidate], 7)
        self.assertEqual(selected, [])

    def test_nobel_book_sales_spike_without_issuer_financial_impact_is_excluded(self):
        title = '노벨문학상 앤 카슨 효과…국내 출간작 판매 184배 급증'
        body = (
            '예스24에 따르면 앤 카슨의 국내 출간 도서 판매량은 노벨문학상 발표 이후 '
            '전날 집계에서 10월 7일 대비 18345.5% 증가했다.'
        )
        candidate = alert(title, body, 'https://www.etoday.co.kr/news/view/2634154')
        audit = radar.source_market_materiality(candidate)
        self.assertFalse(audit['equity_publication']['eligible'], audit)
        self.assertEqual(audit['equity_publication']['reason'], 'literary_award_book_sales_without_issuer_financial_impact', audit)
        with patch.object(radar.base, 'kst_now', return_value=NOW):
            selected = radar.quality_display_alerts([candidate], 7)
        self.assertEqual(selected, [])

    def test_unmonetized_financial_information_tool_launch_is_excluded_but_paid_adoption_is_not(self):
        title = "에픽AI '수주 레이더' 나왔다…기업들 신규계약 체결 한눈에"
        body = (
            '대체데이터 플랫폼 한경에이셀은 인공지능(AI) 투자정보 서비스인 에픽AI를 통해 '
            '수주 레이더를 출시했다. 전자공시시스템(DART) 내 실시간 계약 규모와 발주처, '
            '체결 후 감액·해지 정보를 보여주는 서비스다.'
        )
        candidate = alert(title, body, 'https://www.hankyung.com/article/2026100928951')
        audit = radar.source_market_materiality(candidate)
        self.assertEqual(audit['equity_publication']['reason'], 'information_tool_launch_without_paid_adoption_or_revenue', audit)
        with patch.object(radar.base, 'kst_now', return_value=NOW):
            self.assertEqual(radar.quality_display_alerts([candidate], 7), [])

        paid_body = body + ' 한경에이셀은 유료 고객사 20곳과 연간 12억원 규모의 서비스 계약을 체결했다.'
        paid = alert(title, paid_body, 'https://www.hankyung.com/article/2026100928951')
        paid_audit = radar.source_market_materiality(paid)
        self.assertNotEqual(
            paid_audit['equity_publication']['reason'],
            'information_tool_launch_without_paid_adoption_or_revenue',
            paid_audit,
        )

    def test_quantified_sampo_cement_silo_expansion_remains_market_eligible(self):
        title = '인천 남항 시멘트부두 사일로 증설 추진…인천해수청, 사업 허가'
        body = (
            '9일 인천지방해양수산청에 따르면 인천해수청은 최근 인천 남항 삼표시멘트 부두 시설을 증설하기 위해 '
            '삼표시멘트 측이 낸 비관리청 항만개발사업 시행을 허가했다. '
            '삼표시멘트는 지난해 38만t 규모였던 시멘트 물동량이 2030년 100만t가량으로 늘어날 것으로 예측했다. '
            '이에 향후 226억6천여만원을 들여 일반시멘트 사일로 1기, 특수시멘트 사일로 2기, '
            '이송 설비 3기를 추가 설치할 계획이다. 사일로 증설이 마무리되면 전체 저장 규모는 현재의 2배 수준이다.'
        )
        candidate = alert(title, body, 'https://stock.mk.co.kr/news/view/1172154')
        audit = radar.source_market_materiality(candidate)
        self.assertTrue(audit['equity_publication']['eligible'], audit)
        self.assertGreaterEqual(audit['priority'], 2, audit)
        with patch.object(radar.base, 'kst_now', return_value=NOW):
            selected = radar.quality_display_alerts([candidate], 7)
        self.assertEqual(len(selected), 1)
        self.assertIn('약 226억6천여만원', selected[0]['telegram_core_fact'])
        self.assertIn('지난해 38만t이던 물동량이 2030년 100만t으로 늘어날 전망', selected[0]['telegram_core_fact'])

    def test_quantified_maia_300_deployment_survives_launch_soft_gate_and_reprints_dedupe(self):
        title = "MS, 자체 AI칩 '마이아 300' 공개…내년 100만개 이상 배치"
        body = (
            "마이크로소프트는 자체 개발한 AI 가속기 마이아 300을 공개했다. "
            "회사는 내년부터 마이아 300을 100만 개 이상 데이터센터에 배치할 계획이라고 밝혔다. "
            "칩 하나에는 HBM4 8개를 탑재한다."
        )
        observation = materiality.quantified_ai_chip_deployment_observation(title, body)
        self.assertEqual(observation.get("deployment_count"), "100만개")
        self.assertEqual(observation.get("stage"), "announced_large_scale_deployment_plan")
        self.assertEqual(
            materiality.quantified_ai_chip_deployment_observation(
                "MS, 마이아 300 AI칩 공개…성능·전력효율 강화", "회사가 새 AI칩을 공개했다."
            ),
            {},
            "A launch headline without a sourced large deployment remains insufficient.",
        )

        candidate = alert(title, body, "https://www.etnews.com/20261011000123")
        candidate["published"] = "2026-10-11T16:45:00+09:00"
        audit = radar.source_market_materiality(candidate)
        self.assertEqual(audit["disposition"], "keep", audit)
        self.assertEqual(audit["equity_publication"]["reason"], "quantified_named_ai_chip_deployment_plan", audit)
        core = radar.verified_alert_core(candidate, title)
        self.assertTrue(core)
        self.assertIn("100만", core)
        self.assertIn("배치", core)
        self.assertFalse(radar.source_core_fact_errors({**candidate, "telegram_core_fact": core}), core)

        reprint = alert(
            "마이크로소프트, AI 가속기 마이아 300 내년 100만개 배치 계획",
            body,
            "https://www.newsis.com/view/NISX20261011_0003800001",
        )
        reprint["published"] = candidate["published"]
        self.assertEqual(
            materiality.source_event_identity(candidate),
            materiality.source_event_identity(reprint),
            "Cross-publisher reprints of the same product deployment plan share one event key.",
        )

    def test_robot_dram_reprints_share_forecast_event_but_new_multiplier_is_distinct(self):
        first = alert(
            "로봇용 D램 수요 4년 새 20배…삼성·SK, 새 시장 공략",
            "시장조사업체에 따르면 로봇용 D램 수요는 4년 사이 20배로 증가할 전망이다.",
            "https://www.inews24.com/view/2013631",
        )
        first["published"] = "2026-10-11T16:45:00+09:00"
        reprint = alert(
            "로봇용 D램 수요, 2030년 20배로",
            "로봇용 D램 수요가 2030년까지 20배로 늘어날 것으로 전망된다.",
            "https://www.hankyung.com/article/2026101144331",
        )
        reprint["published"] = "2026-10-11T18:45:00+09:00"
        revision = alert(
            "로봇용 D램 수요, 2030년 30배로",
            "로봇용 D램 수요가 2030년까지 30배로 늘어날 것으로 전망된다.",
            "https://example.com/robot-dram-revision",
        )
        revision["published"] = reprint["published"]
        self.assertEqual(
            materiality.source_event_identity(first),
            materiality.source_event_identity(reprint),
        )
        self.assertNotEqual(
            materiality.source_event_identity(reprint),
            materiality.source_event_identity(revision),
            "A revised demand multiplier is a changed fact, not a duplicate reprint.",
        )

    def test_market_wide_events_rank_ahead_of_narrower_issuer_stories(self):
        now = NOW
        macro = alert(
            "미국 CPI 상승…연준 금리 경로 주목",
            "미국 소비자물가지수(CPI)는 전년 대비 3.2% 상승했다.",
            "https://example.com/us-cpi",
        )
        issuer = alert(
            "삼성전자, HBM 공급계약 체결",
            "삼성전자는 5조원 규모의 HBM 공급계약을 체결했다.",
            "https://example.com/samsung-hbm-contract",
        )
        macro["published"] = issuer["published"] = now.isoformat()
        ranks = {
            macro["source_title"]: {
                "disposition": "keep", "priority": 3, "transmission_scope_rank": 3,
                "news_value_rank": 3, "focus": 1, "axes": [], "reason": "test",
            },
            issuer["source_title"]: {
                "disposition": "keep", "priority": 3, "transmission_scope_rank": 1,
                "news_value_rank": 3, "focus": 1, "axes": [], "reason": "test",
            },
        }
        with (
            patch.object(radar.telegram, "display_alerts", side_effect=lambda items, _limit: items),
            patch.object(radar.base, "kst_now", return_value=now),
            patch.object(radar, "source_market_materiality", side_effect=lambda item: ranks[item["source_title"]]),
            patch.object(radar, "verified_alert_core", side_effect=lambda item, _title: item["telegram_core_fact"]),
            patch.object(radar, "source_output_aligned", return_value=True),
            patch.object(radar, "stock_market_channels", return_value=["macro", "semiconductor"]),
            patch.object(radar, "has_stock_market_link", return_value=True),
            patch.object(radar, "has_decision_impact", return_value=True),
            patch.object(radar, "low_impact_live_publication_reason", return_value=""),
        ):
            selected = radar.quality_display_alerts([issuer, macro], 2)
        self.assertEqual([item["source_title"] for item in selected], [macro["source_title"], issuer["source_title"]])

    def test_analyst_forecast_summary_binds_growth_to_the_correct_financial_metric(self):
        title = '에이피알, 수익성 둔화에도 성장세 견고…"주가 조정은 매수 기회"'
        body = (
            "메리츠증권은 에이피알에 대해 3분기 실적을 추정했다. "
            "에이피알의 3분기 연결 기준 매출액을 전년 동기 대비 101% 증가한 7770억원, "
            "영업이익은 78% 늘어난 1678억원으로 추정했다. "
            "영업이익은 시장 기대치인 1973억원을 15% 밑돌 것으로 예상했다."
        )
        candidate = alert(title, body, "https://www.edaily.co.kr/news/read?newsid=02138566645612592")
        core = radar.verified_alert_core(candidate, title)
        self.assertIn("7770억(+101%)", core)
        self.assertIn("1678억(+78%)", core)
        self.assertLessEqual(len(core), 50, core)
        wrong = "에이피알 3분기 영업이익은 1678억원으로 전년비 101% 증가할 전망입니다."
        self.assertIn(
            "analyst_forecast_metric_amount_or_growth_mismatch",
            radar.source_core_fact_errors({**candidate, "telegram_core_fact": wrong}),
        )


    def test_oct13_market_attachment_triage_is_exhaustive_and_event_scoped(self):
        rows = ATTACHMENT_TRIAGE_20261013
        self.assertEqual(len(rows), 54)
        self.assertTrue(all(len(row) == 8 for row in rows))
        ids = [row[0] for row in rows]
        urls = [row[6] for row in rows]
        self.assertEqual(ids, [f"{index:02}" for index in range(1, 55)])
        self.assertEqual(len(set(urls)), 54)
        self.assertTrue(all(url.startswith(("https://", "http://")) for url in urls))

        counts = {}
        by_id = {row[0]: row for row in rows}
        for row in rows:
            counts[row[1]] = counts.get(row[1], 0) + 1
            self.assertTrue(row[2] and row[4] and row[5] and row[7], row[0])
            if row[1] == "duplicate_same_event":
                representative = by_id[row[3]]
                self.assertEqual(row[2], representative[2], row[0])
                self.assertNotEqual(representative[1], "duplicate_same_event", row[0])
        self.assertEqual(counts, {
            "send_candidate": 5,
            "watch_confirmation": 18,
            "already_sent": 3,
            "duplicate_same_event": 12,
            "exclude_low_materiality": 16,
        })
        self.assertEqual(
            [row[0] for row in rows if row[1] == "already_sent"],
            ["03", "21", "37"],
        )
        self.assertEqual(
            [row[0] for row in rows if row[1] == "send_candidate"],
            ["20", "42", "45", "46", "52"],
        )
        self.assertEqual(by_id["40"][1], "watch_confirmation")
        self.assertEqual(by_id["53"][1], "watch_confirmation")
        self.assertTrue(all(
            row[4] == "google_news_origin_unresolved"
            for row in rows if row[0] in {"46", "47", "48", "50", "51", "53"}
        ))
        self.assertTrue(all(
            row[4] == "verified_in_prior_production_artifact"
            for row in rows if row[1] == "already_sent"
        ))

    def test_live_quality_suppresses_praise_and_historical_cumulative_context_only(self):
        now = dt.datetime(2026, 10, 14, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        praise = alert(
            '이소영 "스마트공장은 상생 최고 모범"',
            '이 장관은 "AI 혁명과 반도체 호황"을 언급하며 상생형 스마트공장이 좋은 대표적 사례라고 밝혔다.',
        )
        historical_energy = alert(
            "EU, 우크라전 시작후 약 430조원 러 에너지 수입",
            "유럽 국가들이 2022년 이후 3200억 달러가 넘는 러시아산 탄화수소를 구매했다고 보도됐다.",
        )
        options = alert(
            "중동전쟁·100달러 유가에도 美개미 상승 베팅…옵션 거래 '밈주식 광풍' 수준",
            "금리 상승과 배럴당 100달러 유가, 중동전쟁에도 단일종목 옵션 거래가 2021년 수준으로 돌아갔다. "
            "하루 옵션 명목 거래 규모는 7000억달러이며 실제 주식 매수액은 아니다.",
        )
        oil_move = alert(
            "중동발 유가상승·증시 급락에…환율 10원 오른 1,345.1원",
            "브렌트유는 전장보다 1.84% 오른 배럴당 106.65달러에 거래를 마쳤다.",
        )
        with patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            self.assertEqual(radar.low_impact_live_publication_reason(praise, now),
                             "official_praise_without_policy_instrument_or_company_execution")
            self.assertEqual(radar.low_impact_live_publication_reason(historical_energy, now),
                             "historical_cumulative_energy_trade_without_current_market_change")
            self.assertEqual(radar.low_impact_live_publication_reason(options, now), "")
            self.assertEqual(radar.low_impact_live_publication_reason(oil_move, now), "")

    def test_normalizer_rebuilds_commentary_and_event_key_from_verified_source(self):
        title = "중동전쟁·100달러 유가에도 美개미 상승 베팅…옵션 거래 '밈주식 광풍' 수준"
        body = (
            "금리 상승과 배럴당 100달러 수준의 유가, 중동전쟁에도 단일종목 옵션 거래가 2021년 당시 수준으로 돌아갔다. "
            "옵션 운용사 집계에서 단일종목 옵션의 하루 명목 거래 규모는 약 7000억달러였다. "
            "이는 실제 주식 매수액이나 옵션 매수대금이 아니라 계약의 명목상 기초자산 규모다."
        )
        item = alert(title, body, "https://www.newsis.com/view/NISX20261013_0003824428")
        item.update({
            "korean_business_news": True,
            "investment_view": "신규 ETF 상장은 해당 바스켓의 거래 접근성과 초기 편입 수요를 만듭니다.",
            "interpretation": "신규 ETF 상장으로 리밸런싱 수요를 확인합니다.",
            "korea_market_impact": "삼성전자·SK하이닉스와 금융·지주 편입 비중을 확인합니다.",
            "telegram_investment_fact": "신규 ETF 상장은 순자산·설정액·거래대금으로 확인해야 합니다.",
            "supply_chain_theme": "korea_strategic_etf_listing:2026-10-13",
        })
        normalized = radar.normalize_alert_for_output(item)
        self.assertIn("옵션", normalized["telegram_core_fact"])
        self.assertNotIn("ETF", normalized["telegram_core_fact"])
        self.assertNotIn("신규 ETF 상장", normalized["investment_view"])
        self.assertNotIn("신규 ETF 상장", normalized["telegram_investment_fact"])
        self.assertNotIn("삼성전자·SK하이닉스와 금융·지주", normalized["korea_market_impact"])
        self.assertNotEqual(normalized.get("supply_chain_theme"), "korea_strategic_etf_listing:2026-10-13")

    def test_smartphone_memory_mix_core_rejects_unrelated_issuer_earnings(self):
        title = "메모리 호황의 역설…저가폰 2.3억대 줄고 프리미엄폰 뜬다"
        body = (
            "메모리 가격 급등으로 200달러(약 28만원) 미만 스마트폰 출하량이 2030년까지 줄어들 전망이다. "
            "2025년부터 2030년까지 200달러 미만 스마트폰 출하량은 2억3000만대가 감소해 약 40% 줄어들 것으로 예상된다. "
            "반면 프리미엄 스마트폰 시장은 같은 기간 연평균 7% 성장할 전망이다. "
            "삼성전자는 3분기 매출 195조원, 영업이익 107조4000억원을 기록해 전년비 각각 126.6%, 782.5% 증가했다."
        )
        core = radar.source_headline_event_fact(title, body)
        self.assertTrue(core)
        for term in ("2025~2030년", "200달러", "28만원", "2억3000만대", "40%", "프리미엄폰", "7%"):
            self.assertIn(term, core)
        self.assertNotIn("126.6%", core)
        self.assertNotIn("782.5%", core)

        unrelated_earnings = (
            "전년비 각각 126.6%, 782.5% 증가한 수치로, 메모리 가격 상승이 실적 개선의 핵심 동력으로 꼽혔다."
        )
        errors = radar.source_core_fact_errors({
            **alert(title, body), "telegram_core_fact": unrelated_earnings,
        })
        self.assertIn("event_specific_market_fact_missing_or_mismatched", errors)
        self.assertIn("headline_actor_population_period_or_standard_mismatch", errors)

    def test_acknowledged_oct13_entire_inventory_replays_quality_core_and_seen_state(self):
        fixture = ACKNOWLEDGED_QUALITY_FIXTURE
        self.assertEqual(fixture['original_count'], 56)
        self.assertEqual(fixture['unique_link_count'], 56)
        self.assertEqual(len(ACKNOWLEDGED_QUALITY_CASES), 56)
        original_replay_path = os.environ.get('GAMEJOA_FULL_ORIGINAL_REPLAY_PATH', '').strip()
        if not original_replay_path:
            # Public CI fixtures contain source-derived test facts, not complete
            # republished articles. Full-body publication replay is run locally.
            for case in fixture['cases']:
                item = case['alert']
                self.assertRegex(case['original_source_body_sha256'], r'^[0-9a-f]{64}$')
                self.assertEqual(hashlib.sha256(item['source_body'].encode('utf-8')).hexdigest(), case['fixture_body_sha256'])
                if case['expected'] == 'quality_excluded':
                    if case['expected_reason'] == 'stale_opening_market_report':
                        with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}):
                            self.assertTrue(radar.is_stale_opening_market_report(item, dt.datetime.fromisoformat(case['query_time'])))
                    else:
                        reason = materiality.nonmaterial_publicity_reason(item['source_title'], item['source_body'], False, item['published'])
                        self.assertEqual(reason, case['expected_reason'], case['id'])
            self.assertEqual(sum(case['expected'] == 'retained' for case in fixture['cases']), 29)
            self.assertEqual(sum(case['expected'] == 'duplicate' for case in fixture['cases']), 4)
            self.assertEqual(sum(case['expected'] == 'quality_excluded' for case in fixture['cases']), 23)
            return
        originals = json.loads(Path(original_replay_path).read_text(encoding='utf-8'))
        original_alerts = {f"{run['run_id']}_{index}": item for run in originals for index, item in enumerate(run['alerts'], 1)}
        self.assertEqual(set(original_alerts), set(ACKNOWLEDGED_QUALITY_CASES))
        state = {'seen': {}}
        counts = {'retained': 0, 'duplicate': 0, 'quality_excluded': 0}
        original_assess, assessments = materiality.assess, {}
        def cached_assess(title, body, **kwargs):
            key = (title, body, tuple(sorted(kwargs.items())))
            if key not in assessments:
                assessments[key] = original_assess(title, body, **kwargs)
            return copy.deepcopy(assessments[key])
        for run in sorted(fixture['runs'], key=lambda row: row['query_time']):
            now = dt.datetime.fromisoformat(run['query_time'])
            cases = [case for case in fixture['cases'] if case['run_id'] == run['run_id']]
            candidates = [copy.deepcopy(original_alerts[case['id']]) for case in cases]
            self.assertEqual(run['delivery']['status'], 'sent')
            self.assertTrue(run['delivery']['message_id'])
            with (patch.dict(os.environ, {'RADAR_RUN_MODE': 'live', 'SEND_TELEGRAM': 'false'}),
                  patch.object(radar.base, 'kst_now', return_value=now),
                  patch.object(telegram, 'load_seen_state', return_value=state),
                  patch.object(telegram, 'save_seen_state', return_value=None),
                  patch.object(materiality, 'assess', side_effect=cached_assess)):
                selected = radar.quality_display_alerts(candidates, len(candidates))
                fresh, duplicates = telegram.filter_previously_seen_alerts(selected, now, 'live')
                telegram.record_seen_alerts(fresh, now)
            fresh_by_link = {item['link']: item for item in fresh}
            duplicate_links = {item['link'] for item in duplicates}
            for case, candidate in zip(cases, candidates):
                with self.subTest(id=case['id'], title=candidate['source_title']):
                    self.assertEqual(hashlib.sha256(candidate['source_body'].encode('utf-8')).hexdigest(), case['original_source_body_sha256'])
                    self.assertRegex(case['original_source_body_sha256'], r'^[0-9a-f]{64}$')
                    result = 'retained' if candidate['link'] in fresh_by_link else 'duplicate' if candidate['link'] in duplicate_links else 'quality_excluded'
                    self.assertEqual(result, case['expected'], candidate.get('_exclusion_reason'))
                    counts[result] += 1
                    if result == 'quality_excluded':
                        self.assertIn(case['expected_reason'], candidate.get('_exclusion_reason') or '')
                    if result == 'retained':
                        item = fresh_by_link[candidate['link']]
                        self.assertTrue(radar.core_sentence_is_complete(item['telegram_core_fact']))
                        for term in case['required_core_terms']:
                            self.assertIn(term, item['telegram_core_fact'])
        self.assertEqual(counts, {'retained': 29, 'duplicate': 4, 'quality_excluded': 23})

    def test_acknowledged_oct13_named_orders_reprint_in_batch_and_across_publishers(self):
        for first_id, second_id in (('38327760457_1', '38329644567_1'), ('38338429460_6', '38342049527_3')):
            first = copy.deepcopy(ACKNOWLEDGED_QUALITY_CASES[first_id]['alert'])
            second = copy.deepcopy(ACKNOWLEDGED_QUALITY_CASES[second_id]['alert'])
            first_terms = materiality.named_supply_order_observation(first['source_title'], first['source_body'], first['published'])
            second_terms = materiality.named_supply_order_observation(second['source_title'], second['source_body'], second['published'])
            self.assertTrue(materiality.same_named_supply_order(first_terms, second_terms))
            now = dt.datetime.fromisoformat(ACKNOWLEDGED_QUALITY_CASES[second_id]['query_time'])
            with patch.dict(os.environ, {'RADAR_RUN_MODE': 'live'}), patch.object(radar.base, 'kst_now', return_value=now):
                selected = radar.quality_display_alerts([first, second], 7)
            self.assertEqual(len(selected), 1, (first_id, second_id))

    def test_acknowledged_oct13_changed_contract_terms_are_not_reprints(self):
        first = ACKNOWLEDGED_QUALITY_CASES['38327760457_1']['alert']
        baseline = materiality.named_supply_order_observation(first['source_title'], first['source_body'], first['published'])
        self.assertTrue(baseline)
        self.assertFalse(materiality.named_supply_order_observation(
            first['source_title'], first['source_body'], '2026-10-12T12:00:00+09:00'),
            'A disclosure date later than publication must not become an event identity.')
        for field, value in (('customer', '다른고객사'), ('product', '다른제품'),
                             ('disclosure_date', '2026-10-14'), ('stage', 'delivered'),
                             ('delivery_period', '2028-04/2028-07'), ('explicit_revision', True),
                             ('amounts', [['원', '195300000000']]), ('additional_execution', ['newfundedcapex'])):
            with self.subTest(field=field):
                changed = {**baseline, field: value}
                self.assertFalse(materiality.same_named_supply_order(baseline, changed))
        original_currency_conflict = {**baseline, 'amounts': [['원', '185300000000'], ['달러', '140000000']]}
        self.assertFalse(materiality.same_named_supply_order(baseline, original_currency_conflict))

    def test_acknowledged_oct13_public_packages_keep_revisions_and_distinct_populations(self):
        for first_id, second_id in (('38333023311_5', '38342049527_2'), ('38340212461_6', '38342049527_6')):
            first = ACKNOWLEDGED_QUALITY_CASES[first_id]['alert']
            second = ACKNOWLEDGED_QUALITY_CASES[second_id]['alert']
            self.assertEqual(materiality.source_event_identity(first), materiality.source_event_identity(second))
            self.assertTrue(materiality.source_event_identity(first).startswith('source_event:v2:dated_public_supply_package:'))
        rice = ACKNOWLEDGED_QUALITY_CASES['38340212461_6']['alert']
        for old, new in (('6만6000', '7만6000'), ('40만', '50만'), ('3조9000', '4조9000')):
            revised = {**rice, 'source_body': rice['source_body'].replace(old, new)}
            self.assertNotEqual(materiality.source_event_identity(rice), materiality.source_event_identity(revised))

    def test_acknowledged_oct13_legacy_alias_upgrade_requires_existing_matching_receipt(self):
        first = copy.deepcopy(ACKNOWLEDGED_QUALITY_CASES['38327760457_1']['alert'])
        second = copy.deepcopy(ACKNOWLEDGED_QUALITY_CASES['38329644567_1']['alert'])
        now = dt.datetime.fromisoformat(ACKNOWLEDGED_QUALITY_CASES['38329644567_1']['query_time'])
        proof = next(row for row in materiality.verified_event_aliases() if row['link'] == first['link'])
        empty = {'seen': {}}
        telegram.migrate_seen_verified_event_aliases(empty)
        self.assertEqual(empty, {'seen': {}}, 'Proof records must not manufacture sent history.')
        receipt = {'title': first['source_title'], 'link': first['link'], 'source_body_digest': proof['source_body_digest'],
                   'telegram_core_fact': first['telegram_core_fact'], 'first_seen_kst': now.isoformat(),
                   'last_seen_kst': now.isoformat(), 'lanes': {'live': now.isoformat()}}
        state = {'seen': {'legacy_test': receipt}}
        telegram.migrate_seen_verified_event_aliases(state)
        self.assertEqual(receipt['source_event_identity'], proof['source_event_identity'])
        self.assertEqual(receipt['source_supply_terms'], proof['source_supply_terms'])
        with patch.object(telegram, 'load_seen_state', return_value=state):
            fresh, duplicates = telegram.filter_previously_seen_alerts([second], now, 'live')
        self.assertFalse(fresh)
        self.assertEqual(len(duplicates), 1)
        changed = copy.deepcopy(proof)
        changed['source_supply_terms']['customer'] = 'wrong'
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'aliases.json'
            path.write_text(json.dumps({'entries': [changed]}, ensure_ascii=False), encoding='utf-8')
            with patch.object(telegram, 'VERIFIED_EVENT_ALIAS_PATH', path), self.assertRaises(ValueError):
                telegram.migrate_seen_verified_event_aliases({'seen': {}})

    def test_acknowledged_oct13_background_measure_cannot_own_headline_core(self):
        for case_id in ('38329644567_4', '38329644567_5', '38333023311_1', '38333023311_3',
                        '38334847605_1', '38338429460_7', '38340212461_5', '38342049527_1'):
            item = copy.deepcopy(ACKNOWLEDGED_QUALITY_CASES[case_id]['alert'])
            with self.subTest(id=case_id):
                self.assertIn('headline_primary_amount_period_or_population_mismatch', radar.source_core_fact_errors(item))
                regenerated = radar.primary_headline_measure_core(item['source_title'], item['source_body'], item['published'])
                self.assertTrue(regenerated)
                self.assertNotIn('headline_primary_amount_period_or_population_mismatch', radar.source_core_fact_errors({**item, 'telegram_core_fact': regenerated}))


class LiveQualityRegressionTests(unittest.TestCase):
    def test_source_bound_plant_mou_keeps_parties_and_move_stage(self):
        title = '머큐리, 문경에 차세대 광케이블 생산기지 구축 추진'
        mou = '머큐리는 자회사 머큐리광통신이 문경시와 광케이블 생산거점 구축을 위한 투자양해각서(MOU)를 체결했다고 밝혔다.'
        move = '협약에 따라 머큐리광통신은 인천에 있는 광케이블 공장을 문경으로 옮기고 신규 생산라인을 조성할 예정이다.'
        body = '광케이블 수요에 대응하기 위한 계획이다. ' + mou + ' 협약식에는 관계자들이 참석했다. ' + move
        item = alert(title, body)
        core = radar.verified_alert_core(item, title)
        self.assertEqual(core, mou + ' ' + move)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertFalse(radar.source_bound_mou_or_bond_core(title, body.replace('체결했다고', '체결을 검토한다고')))
        self.assertFalse(radar.source_bound_mou_or_bond_core(title.replace('머큐리', '다른회사'), body))
        self.assertFalse(radar.source_bound_mou_or_bond_core(title + ' 협약 철회', body))

    def test_source_bound_bond_keeps_issue_date_and_operating_use(self):
        title = '다우기술, 중앙일보 인수 앞두고 2000억 조달'
        lead = '중앙일보 인수를 추진하는 다우기술이 회사채로 2000억원을 조달한다.'
        issue = '다우기술은 이달 9일 2000억원 규모의 무보증사채를 발행한다.'
        proceeds = '다우기술은 이번 회사채 발행으로 확보한 자금 전액을 운영자금으로 활용할 계획이다.'
        body = lead + ' 배경 설명이다. ' + issue + ' ' + proceeds
        item = alert(title, body)
        core = radar.verified_alert_core(item, title)
        self.assertEqual(core, lead + ' ' + issue + ' ' + proceeds)
        self.assertFalse(radar.source_core_fact_errors({**item, 'telegram_core_fact': core}))
        self.assertFalse(radar.source_bound_mou_or_bond_core(title, body.replace('2000억원', '1000억원')))
        self.assertFalse(radar.source_bound_mou_or_bond_core(title.replace('다우기술', '다른회사'), body))
        self.assertFalse(radar.source_bound_mou_or_bond_core(title, '다우기술은 회사채 2000억원 발행을 검토 중이다.'))
        convertible = '다우기술, 2000억원 전환사채 발행 추진'
        self.assertFalse(radar.source_bound_mou_or_bond_core(convertible, body))

    def test_seasonal_promotion_does_not_reuse_last_year_sales(self):
        title = "연말 케이크 시장 공략"
        body = "업체가 크리스마스 케이크 사전예약 할인에 나섰다. 지난해에는 이틀간 역대 최대 판매량을 기록했다."
        self.assertEqual(materiality.assess(title, body)["reason"], "seasonal_menu_promotion_without_current_issuer_change")
        self.assertNotEqual(materiality.assess(title + " 중 리콜 공시", body)["reason"], "seasonal_menu_promotion_without_current_issuer_change")

    def test_tender_is_not_spliced_into_an_insider_market_purchase(self):
        title = "김동선, 한화M&S 2차 공개매수 205만주 매수…지분율 35%로 상승"
        current = "김동선 사장이 2차 공개매수를 통해 보통주 약 205만주를 추가 확보했다."
        stake = "이번 공개매수로 김 사장의 개인 보통주 지분율은 33.01%에서 35.43%로 높아졌다."
        body = current + " " + stake + " 앞서 1차 공개매수를 통해 2297만주를 취득했다."
        row = alert(title, body, "https://www.yna.co.kr/view/test")
        self.assertEqual(radar.verified_alert_core(row, title), current + " " + stake)
        self.assertFalse(radar.insider_purchase_fact(title, [current, stake]))

    def test_cross_publisher_stages_from_december_receipts(self):
        cases = (
            (4990, 4991, "온코닉테라퓨틱스는 국산 신약 ‘자큐보’의 품목허가로 추가 마일스톤을 청구했다. "
             "리브존제약과 체결한 중화권 기술수출 계약의 누적 기술료가 3450만달러로 늘었다.",
             "3450만달러", "3950만달러"),
            (4968, 4994, "포드는 독일 쾰른 공장의 자동차 생산을 2028년 6월까지 중단할 계획이라고 밝혔다.",
             "2028년 6월", "2029년 1월"),
        )
        proofs = {r["message_id"]: r for r in materiality.verified_event_aliases()
                  if r["source_event_identity"].split(":")[2] in {"assembly_winddown", "license_claim"}
                  and r.get("message_id") in {4968, 4990, 4991, 4994} and "receipt_source" not in r}
        for sent_id, repeated_id, body, old, new in cases:
            old_proof, new_proof = proofs[sent_id], proofs[repeated_id]
            def wrap(proof, text):
                row = alert(proof["source_title"], text, proof["link"])
                row.update(published=proof["source_published_kst"], body_verified=True)
                return row
            left, right = wrap(old_proof, body), wrap(new_proof, body)
            identity = materiality.source_event_identity(right)
            self.assertTrue(identity)
            self.assertEqual(materiality.source_event_identity(left), identity)
            self.assertEqual(identity, old_proof["source_event_identity"])
            changed = wrap(new_proof, body.replace(old, new))
            self.assertNotEqual(materiality.source_event_identity(changed), identity)
            self.assertNotEqual(materiality.source_event_identity({**right, "body_verified": False}), identity)
            first = {**old_proof, "title": old_proof["source_title"], "telegram_core_fact": body,
                     "first_seen_kst": "2026-12-02T12:00:00+09:00", "last_seen_kst": "2026-12-02T12:00:00+09:00"}
            first.pop("source_event_identity")
            state = {"seen": {"old_sent_record": first}}
            telegram.migrate_seen_verified_event_aliases(state)
            now = dt.datetime.fromisoformat("2026-12-02T13:00:00+09:00")
            with patch.object(telegram, "load_seen_state", return_value=state):
                fresh, skipped = telegram.filter_previously_seen_alerts([right, changed], now, "live")
            self.assertEqual([v["source_body"] for v in fresh], [changed["source_body"]])
            self.assertEqual(len(skipped), 1)

    def test_meeting_forecast_and_round_variants_across_sent_receipts(self):
        cases = [
            ("bok_core_outlook", "한은은 2일 물가상황 점검회의를 열었다. 12월 근원물가는 3% 안팎을 이어갈 것으로 전망했다.",
             "3% 안팎", "3.5% 안팎"),
            ("funding_round", "콴델라는 1억3000만유로(약 1915억원) 규모의 투자를 유치했다고 2일 밝혔다. "
             "ALC캐피털, 피어군벤처스가 신규 투자자로 참여했다.", "1억3000만", "2억3000만"),
        ]
        for kind, body, token, replacement in cases:
            left, right = sorted((p for p in materiality.verified_event_aliases()
                                  if p["source_event_identity"].startswith(f"source_event:v2:{kind}:")),
                                 key=lambda p: p["message_id"])[:2]
            row = {**alert(right["source_title"], body, right["link"]), "published": right["source_published_kst"], "body_verified": True}
            key = materiality.source_event_identity(row)
            self.assertEqual(key, left["source_event_identity"])
            self.assertEqual(key, right["source_event_identity"])
            self.assertNotEqual(key, materiality.source_event_identity({**row, "body_verified": False}))
            different = {**row, "source_body": body.replace(token, replacement)}
            self.assertNotEqual(key, materiality.source_event_identity(different))
            if kind == "bok_core_outlook":
                self.assertEqual(key, telegram.macro_release_theme(row))
                for title, text in (("11월 소비자물가 2.7% 상승", body), ("한은 근원물가 전망 상향", body),
                                    (right["source_title"], body.replace("12월", "1월")),
                                    (right["source_title"], body.replace("2일", "1일"))):
                    self.assertNotEqual(key, materiality.bok_core_inflation_outlook_key(title, text, row["published"]))
            else:
                for title, text in ((right["source_title"]+"·별도 공급계약", body),
                                    (right["source_title"], body.replace("ALC", "ABC")),
                                    (right["source_title"], body.replace("2일", "1일"))):
                    self.assertNotEqual(key, materiality.announced_funding_round_key(title, text, row["published"]))
            history = {**left, "title": left["source_title"], "first_seen_kst": left["source_published_kst"],
                       "last_seen_kst": left["source_published_kst"]}
            history.pop("source_event_identity")
            state = {"seen": {"previously_acknowledged": history}}
            telegram.migrate_seen_verified_event_aliases(state)
            now = dt.datetime.fromisoformat("2026-12-02T19:00:00+09:00")
            with patch.object(telegram, "load_seen_state", return_value=state):
                fresh, skipped = telegram.filter_previously_seen_alerts([row, different], now, "live")
            self.assertEqual([r["source_body"] for r in fresh], [different["source_body"]])
            self.assertEqual(len(skipped), 1)

    def test_historical_investment_in_a_tribute_is_not_a_current_price_move(self):
        title = "한국 증시 호평했던 투자자, 국내 기업과의 인연"
        text = "어제 별세한 인물은 20여 년 전 국내 주식을 샀다. 2007년 당시 주가는 3% 뛰었다."
        excluded = "historical_obituary_investments_without_current_market_change"
        self.assertEqual(materiality.assess(title, text)["reason"], excluded)
        self.assertNotEqual(materiality.assess(title, text + " 이날 회사 주가는 9% 하락했다.")["reason"], excluded)

    def test_financing_core_matches_beneficiaries_total_instrument_and_stage(self):
        head = "소상공인·中企 5만2천개사에 6조4천억 후속 대출"
        main = "정부가 발굴한 소상공인·중소기업 5만2천개사에 내년까지 6조4천억원 규모의 민간금융이 연계 지원된다."
        facility = "은행은 보증기관에 1천380억원을 특별출연하고 총 6조4천억원의 후속 대출을 지원한다."
        side = "협회장은 은행권에 대출 만기 연장을 검토해 달라고 요청했다."
        a = alert(head, main + " " + facility + " " + side, "https://www.yna.co.kr/view/test")
        self.assertEqual(radar.primary_headline_measure_core(head, a["source_body"]), main+" "+facility)
        self.assertIn("headline_primary_amount_period_or_population_mismatch", radar.source_core_fact_errors({**a, "telegram_core_fact": side}))
        self.assertFalse(radar.primary_headline_measure_core(head, a["source_body"].replace("5만2천개사", "3만개사")))
        head = "노타, 상장 후 334억원 조달…사업 확대"
        a1 = "노타가 기존 주주로부터 334억원 규모의 전략적 투자를 유치했다."
        repeat = "노타는 총 334억원 규모의 투자를 유치했다고 밝혔다."
        method = "이번 투자는 사모 전환사채(CB) 발행 방식으로 진행된다."
        due = "투자금은 오는 14일 납입될 예정이다."
        a = alert(head, " ".join((a1, repeat, method, due)), "https://www.mk.co.kr/news/example")
        self.assertEqual(radar.primary_headline_measure_core(head, a["source_body"]), " ".join((a1, method, due)))
        self.assertIn("headline_primary_amount_period_or_population_mismatch", radar.source_core_fact_errors({**a, "telegram_core_fact": a1+" "+repeat}))

    def test_syndicated_round_and_overseas_abs_receipts(self):
        rounds = {row["message_id"]: row for row in materiality.verified_event_aliases()
                  if ":funding_round:" in row["source_event_identity"]}
        rival = rounds[5018]
        body = ("콴델라는 1억 3000만유로 규모의 신규 투자를 유치했다고 2일 밝혔다. "
                "ALC 캐피털, 피어군 벤처스, 에콴스 등이 신규 투자자로 참여했다.")
        key = materiality.announced_funding_round_key(rival["source_title"], body, rival["source_published_kst"])
        self.assertEqual(key, rounds[4994]["source_event_identity"])
        self.assertEqual(key, rival["source_event_identity"])
        for title in ("양산 경쟁 격화 속 콴델라 신규 투자 유치", "콴델라의 자금 조달"):
            self.assertEqual(key, materiality.announced_funding_round_key(title,body,rival["source_published_kst"]))
        self.assertFalse(materiality.announced_funding_round_key("다른회사 투자 유치",body,rival["source_published_kst"]))
        proofs = {p["message_id"]: p for p in materiality.verified_event_aliases() if ":overseas_abs_issue:" in p["source_event_identity"]}
        left, right = proofs[5012], proofs[5017]
        body = ("우리카드는 2일 미화 4억5000만 달러 규모의 해외 ABS 발행을 완료했다고 밝혔다. "
                "이번 거래에는 소시에테제네랄이 단독 투자자로 참여했다.")
        entry = {**alert(right["source_title"], body, right["link"]), "published": right["source_published_kst"], "body_verified": True}
        key = materiality.source_event_identity(entry)
        self.assertEqual(key, left["source_event_identity"])
        self.assertEqual(key, right["source_event_identity"])
        for altered in (body.replace("4억5000만","3억"), body.replace("2일","1일"),
                        body.replace("소시에테제네랄","한국투자증권"), body.replace("완료했다고","검토했다고")):
            self.assertNotEqual(materiality.source_event_identity({**entry,"source_body":altered}), key)
        self.assertFalse(materiality.overseas_abs_issue_key(right["source_title"]+" 추가 발행", body, entry["published"]))
        prior = {**left, "first_seen_kst":left["source_published_kst"], "last_seen_kst":left["source_published_kst"], "title":left["source_title"]}
        prior.pop("source_event_identity")
        state = {"seen":{"receipt":prior}}
        telegram.migrate_seen_verified_event_aliases(state)
        with patch.object(telegram,"load_seen_state",return_value=state):
            fresh, skipped = telegram.filter_previously_seen_alerts([entry],dt.datetime.fromisoformat("2026-12-02T21:30:00+09:00"),"live")
        self.assertFalse(fresh)
        self.assertEqual(len(skipped),1)

    def test_actual_market_evidence_not_advocacy_and_promotion(self):
        fn = materiality.publicity_without_business_change
        cases = [
            ("산은 지역벤처플랫폼 내년부터 남부권 전역으로 운영 확대","지난 행사에서 누적 300억원을 유치했다.","이번에 신규 출자 예산 500억원을 확정했다."),
            ("민주 경남도당, BNK 은행 합병 중단해야","도당이 합병 논의 중단을 촉구했다.","이사회가 합병을 승인했다."),
            ("모바일 게임, 원스토어 매출 1위…신규 캐릭터 효과","캐릭터 업데이트 후 순위가 올랐다.","이 게임의 분기 매출은 230억원이었다."),
            ("거래소 지분제한에 막힌 빅딜…규제 자가당착","거래소 대주주 지분을 제한하는 대표 발의 법안을 비판했다.","본회의를 통과했다."),
        ]
        for title,body,change in cases:
            self.assertTrue(fn(title,body),title)
            self.assertFalse(fn(title,body+" "+change),title)

    def test_post_cutoff_receipts_background_is_not_the_event(self):
        fn = materiality.publicity_without_business_change
        for title,body in [
            ("게임사 AI 펠로우십 5기 모집…학부생에 장학금", "이 회사는 GPU에 2770억원을 썼다."),
            ("[영상] AI 기술 한자리에…전시회 개막", "300개 기업이 부스에서 상담회를 연다."),
            ("충북 일자리 늘었는데 고용률 하락", "충북지역 고용 상황을 평가했다.")]:
            self.assertTrue(fn(title,body))
            self.assertFalse(fn(title+"…산업용 장비 공급계약 체결",body))
        for title, foreign, relevant in [
            ("[채권마감] 초장기금리 급등", "미국채 10년물 금리는 5.078%를 기록했다.", "국고30년물은 12.0bp 오른 4.015%를, 국고50년물은 11.1bp 올라 3.994%를 나타냈다."),
            ("금감원, PRS 양도자 대출채권 인식", "최근 PRS 거래가 늘면서 우려가 나오고 있다.", "금감원은 위험과 보상을 양도자가 보유하는 경우 양수자는 대출채권으로 회계처리해야 한다고 밝혔다."),
            ("창신메모리, 고용량 DDR5 양산", "서버 메모리 수요가 급증하고 있다.", "외신에 따르면 CXMT는 32기가비트 용량의 DDR5 D램 양산에 돌입한 것으로 알려졌다.")]:
            self.assertEqual(radar.primary_headline_measure_core(title,foreign+" "+relevant),relevant)

    def test_korea_bond_close_and_issuer_profit_select_reported_period(self):
        t="국고채 금리 일제히 상승…3년물 연 3.739%"
        a="서울 채권시장에서 3년 만기 국고채 금리는 전 거래일보다 4.6bp 오른 연 3.739%에 장을 마쳤다."
        b="10년물 금리는 연 3.930%로 7.0bp 상승했다."
        self.assertEqual(radar.primary_headline_measure_core(t,a+" "+b),a+" "+b)
        self.assertFalse(radar.primary_headline_measure_core(t+" 전망",a+" "+b))
        t="메타바이오메드, 수익성 악화"
        a="메타바이오메드의 올해 3분기 매출은 247억원이고 영업이익은 20억원으로 60.9% 줄었다."
        self.assertEqual(radar.primary_headline_measure_core(t,"지난해 처음 연매출 1000억원을 돌파했다. "+a),a)

    def test_core_prices_and_memory_competition_do_not_lead_with_background(self):
        c="국가데이터처에 따르면 11월 소비자물가는 1년 전보다 2.7% 올라 석 달 연속 둔화했다."
        d="반면 식료품과 에너지를 뺀 근원물가는 2.9% 올라 전월보다 상승폭이 커졌다."
        quote="이 증권사는 금리를 동결할 것으로 예상했다."
        title="근원물가 반등…한은 추가 인상 저울질"
        self.assertEqual(radar.primary_headline_measure_core(title,quote+" "+c+" "+d),c+" "+d)
        self.assertFalse(radar.primary_headline_measure_core(title,quote))
        a="삼성전자와 SK하이닉스가 인공지능에 특화된 차세대 낸드 시장 선점에 나섰다."
        b="삼성전자는 온디바이스 AI, SK하이닉스는 서버 시장에 초점을 맞췄다."
        rival="중국 경쟁사의 점유율은 16%로 상승했다."
        self.assertEqual(radar.primary_headline_measure_core("AI 낸드, 반도체 투톱의 전략",rival+" "+a+" "+b),a+" "+b)
        self.assertFalse(radar.primary_headline_measure_core("AI 낸드, 반도체 투톱의 전략",rival))

    def test_issuer_exit_reports_notice_not_supply_speculation_or_settlement(self):
        title = "[단독]알파산업, 해외 법인 투자금 회수…공급 관계는 유지"
        opinion = "공급선 교체로 이어질 가능성은 낮다는 평가다."
        notice = "알파산업은 지난 7월 현지 법인 지분에 대한 풋옵션 행사 의사를 통지했다."
        forecast = "실제 지분 양도와 대금 회수는 4분기 중 이뤄질 것으로 관측된다."
        peer = "다른기업은 지분 매각을 완료했다."
        source = " ".join([opinion,peer,notice,forecast])
        self.assertEqual(radar.primary_headline_measure_core(title,source),notice)
        done = "알파산업은 이날 지분 양도를 완료했다."
        self.assertEqual(radar.primary_headline_measure_core(title,source+" "+done),done)
        row = {"source_title":title,"source_body":source,"telegram_core_fact":opinion}
        self.assertIn("transaction_core_only_reports_an_opinion",radar.source_core_fact_errors(row))
        self.assertNotIn("transaction_core_only_reports_an_opinion",radar.source_core_fact_errors({**row,"telegram_core_fact":notice}))

    def test_truncated_headline_and_historical_stories_cannot_borrow_market_facts(self):
        reason = "local_party_request_without_merger_decision"
        t = "민주 경남도당"
        b = "경남도당은 성명을 내고 두 은행 합병 논의를 중단할 것을 금융그룹에 촉구했다."
        fn = materiality.publicity_without_business_change
        self.assertEqual(fn(t,b+" 당시 이사회가 합병을 승인했다."),reason)
        self.assertNotEqual(fn(t,b+" 두 은행의 이사회가 이날 합병을 철회했다."),reason)
        self.assertTrue(fn("은행 주식 샀다 판 투자자, 얼마나 벌었을까","별세한 투자자가 생전 투자한 금액이 다시 주목받는다."))
        game = "지난 11월 19일 발매 직후 하루 만에 5조원의 매출을 올렸다."
        self.assertTrue(fn("매출 신기록·평점 99점",game,"2026-12-02"))
        self.assertFalse(fn("매출 신기록·평점 99점",game,"2026-11-20"))
        self.assertFalse(fn("평점 99점, 새 누적 매출 발표",game,"2026-12-02"))

    def test_market_release_keys_require_same_terms_and_stage(self):
        fn=materiality.market_release_fingerprint
        day="2026-12-03T06:00+09:00"
        cases=[
            ("국제유가 마감, WTI 0.7% 상승","2일(현지시간) 내년 1월물 서부텍사스산원유(WTI)는 배럴당 86.99달러에 거래를 마쳤다.","86.99","86.98"),
            ("LH, 내년 주택 투자 확대","LH가 내년 64조8000억원을 투자한다. LH가 잠정 투자계획을 수립했다. 용지비는 29조8000억원으로 잡았다. 건물공사비는 13조1000억원이다.","29조8000억","29조9000억"),
            ("825조 예산 국회 본회의 통과","2027년도 예산안을 국회 본회의에서 최종 의결했다. 재석 의원 251명 중 찬성 181명 반대 34명으로 가결했다.","181명","183명"),
            ("선불 결제수수료 하락","금감원이 올해 3~8월 전자금융업자 17개사의 평균 수수료를 공개했다. 카드 결제 2.00%, 선불 결제 1.68%로 집계됐다.","1.68","1.55"),
            ("미국, 대이란 경제압박 강화…군사행동 불필요","2일(현지시간) 브뤼셀에서 루비오는 군사행동이 필요하지 않다고 말했다. 베선트는 재무부의 경제압박 작전 100일 성명을 발표했다.","100일","120일"),
            ("11월 소비자물가 상승률","국가데이터처가 발표한 11월 소비자물가동향에 따르면 전년 동월 대비 2.7% 상승했다.","2.7%","2.8%")]
        for t,b,x,y in cases:
            with self.subTest(title=t):
                k=fn(t,b,day)
                self.assertTrue(k)
                self.assertNotEqual(k,fn(t,b.replace(x,y),day))
                self.assertFalse(fn(t+" [정정]",b,day))
                self.assertFalse(fn(t,"",day))
        title,body,*_=cases[0]
        self.assertEqual(fn(title,body,day),fn("국제유가, WTI 0.67%↑",body,day))
        self.assertNotEqual(fn(title,body,day),fn(title,body.replace("1월물","2월물"),day))
        self.assertFalse(fn(title,body.replace("거래를 마쳤다","장중 거래됐다"),day))
        self.assertFalse(fn("LH, 내년 확정 투자계획",cases[1][1],day))
        for title,body,*_ in (cases[0],cases[4]):
            expected=fn(title,body,day)
            for label in ("현지 시간","현지 시각"," 현지시간 "):
                self.assertEqual(expected,fn(title,body.replace("현지시간",label),day))
            self.assertNotEqual(expected,fn(title,body.replace("2일(현지시간)","1일(현지 시간)"),day))
        self.assertFalse(fn(cases[4][0]+"·신규 제재 대상 발표",cases[4][1],day))

    def test_overnight_low_value_and_new_contract_controls(self):
        fn=materiality.publicity_without_business_change
        for t,b in [
            ("올해의 VC, 세 투자사 선정","벤처캐피탈 시상식에서 선정됐다."),
            ("출입 금지 마트 사장 해명","주변 상인 문제라고 주장했다."),
            ("전통주 출시…지역마트 공급 추진","지역 마트 진출을 위한 출시 기념행사를 열었다."),
            ("타임스스퀘어 광고 진행…브랜드 입지 확대","광고를 게재했다.")]:
            self.assertTrue(fn(t,b))
            self.assertFalse(fn(t+"…신규 공급계약 체결",b))

    def test_supplier_registration_and_mou_are_not_an_awarded_order(self):
        title = "자연과환경, 신뢰건설기업 2회 연속 선정…대형 건설사 수주 연계 확대"
        text = ("도청에서 선정 기업에 인증서를 수여했다. 대형 건설사 26곳이 참여한 상생협력 업무협약이 체결돼 "
                "수주 연계 효과가 기대된다. 협력사 등록과 하도급 참여 기회를 지원한다.")
        reason = "supplier_certification_without_an_awarded_order"
        self.assertEqual(materiality.assess(title, text)["reason"], reason)
        self.assertNotEqual(materiality.assess(title, text+" 회사는 이날 500억원 규모의 도급계약을 체결했다.")["reason"], reason)

    def test_showcase_and_retrospective_cannot_borrow_unrelated_numbers(self):
        title = "광주 국가AI데이터센터, 기업 기술개발·상용화 성과 견인"
        body = "사업단은 사업 성과보고회를 개최했다. GPU를 이용한 우수사례 5건을 소개했다. 정확도는 98.2%였다."
        self.assertEqual(materiality.assess(title, body)["reason"], "project_showcase_without_new_market_commitment")
        self.assertNotEqual(materiality.assess(title+"·신규 계약", body+" 센터는 800억원 규모 공급계약을 체결했다.")["reason"],
                            "project_showcase_without_new_market_commitment")
        bio = "명예회장이 별세했다. 생전에 보험사를 인수했다. 1965년 이후 누적 수익률은 600만%였다."
        self.assertEqual(materiality.assess("버크셔 명예회장 별세", bio)["reason"], "retired_leader_obituary_without_current_market_change")
        self.assertNotEqual(materiality.assess("버크셔 명예회장 별세", bio+" 이사회는 신임 CEO를 선임했다.")["reason"],
                            "retired_leader_obituary_without_current_market_change")

    def test_etf_core_must_use_headline_flow_not_previous_month_comparison(self):
        title = "한 달 새 49% 급락했지만…서학개미, 美 반도체 3배 ETF 4.2조 순매수"
        current = "국내 투자자들이 11월 미국 반도체 ETF를 약 4조2000억원 순매수했다."
        prior = "해당 ETF가 떨어진 7월에도 국내 투자자는 35억7569만달러를 순매수했다."
        row = alert(title, current + " " + prior, "https://www.etnews.com/20261202000292")
        self.assertEqual(radar.verified_alert_core(row, title), current)
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      radar.source_core_fact_errors({**row, "telegram_core_fact": prior}))

    def test_legacy_korean_delivery_timestamp_parses_in_kst(self):
        parsed = telegram.parse_seen_time("2026년 10월 31일 토요일 오후 7:08:56")
        self.assertEqual(parsed, dt.datetime(2026, 10, 31, 19, 8, 56, tzinfo=dt.timezone(dt.timedelta(hours=9))))

    def test_same_verified_article_is_blocked_even_when_its_alias_key_is_missing(self):
        now = dt.datetime(2026, 10, 31, 19, 9, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        title = "테슬라·스페이스X 합병 추진…머스크의 진짜 노림수와 최대 걸림돌"
        body = (
            "머스크는 합병 가능성을 검토하기 위해 두 회사가 각각 특별위원회를 구성했다고 밝혔다. "
            "합병 조건과 성사 여부는 확정되지 않았다."
        )
        item = alert(title, body, "https://www.newsis.com/view/NISX20261027_0003842966")
        item["published"] = now.isoformat()
        prior = {
            "source_title": "머스크, 테슬라·스페이스X 합병 논의…주주·규제 변수",
            "title": "머스크, 테슬라·스페이스X 합병 논의…주주·규제 변수",
            "link": item["link"],
            "source_fact_identity": materiality.verified_source_fact_identity(item),
            "source_fact_keys": materiality.verified_source_fact_keys(item),
            "source_body_digest": materiality.verified_source_body_digest(item),
            "telegram_core_fact": item["telegram_core_fact"],
            "source_published_kst": item["published"],
            "first_seen_kst": (now - dt.timedelta(hours=12)).isoformat(),
            "last_seen_kst": (now - dt.timedelta(hours=12)).isoformat(),
            "lanes": {"live": (now - dt.timedelta(hours=12)).isoformat()},
        }
        with patch.object(telegram, "load_seen_state", return_value={"seen": {"legacy-event-alias": prior}}):
            fresh, duplicates = telegram.filter_previously_seen_alerts([item], now, "live")
        self.assertFalse(fresh)
        self.assertEqual(len(duplicates), 1)

    def test_same_url_with_a_verified_material_revision_is_not_suppressed(self):
        now = dt.datetime(2026, 10, 31, 19, 9, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        title = "삼성전자, 3분기 영업이익 사상 최대 기록"
        old_body = "삼성전자는 2026년 3분기 연결 기준 영업이익 100조원을 기록했다고 잠정 실적 발표를 통해 밝혔다."
        new_body = "삼성전자는 2026년 3분기 연결 기준 영업이익 106조원을 기록했다고 잠정 실적 발표를 통해 밝혔다."
        item = alert(title, new_body, "https://example.com/samsung-q3")
        item["published"] = now.isoformat()
        prior = {
            "source_title": title,
            "title": title,
            "link": item["link"],
            "source_fact_identity": materiality.verified_source_fact_identity(alert(title, old_body, item["link"])),
            "source_body_digest": materiality.verified_source_body_digest(alert(title, old_body, item["link"])),
            "telegram_core_fact": old_body,
            "source_published_kst": item["published"],
            "first_seen_kst": (now - dt.timedelta(hours=4)).isoformat(),
            "last_seen_kst": (now - dt.timedelta(hours=4)).isoformat(),
            "lanes": {"live": (now - dt.timedelta(hours=4)).isoformat()},
        }
        with patch.object(telegram, "load_seen_state", return_value={"seen": {"legacy-event-alias": prior}}):
            fresh, duplicates = telegram.filter_previously_seen_alerts([item], now, "live")
        self.assertEqual(len(fresh), 1)
        self.assertFalse(duplicates)

    def test_narrow_issuer_stories_need_major_issuer_or_verified_execution(self):
        with patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}, clear=False):
            weak_stories = [
                {"source_title": "지역까지 외국인 관광객 늘어나는데…숙박 수요 이어갈 인프라는 부족",
                 "market_materiality": {"news_value_rank": 4, "transmission_scope_rank": 1,
                                        "priority": 3, "focus": 0,
                                        "equity_publication": {"eligible": True}}},
                {"source_title": "수천억 덩치는 부담…물류센터 뭉칫돈 ‘소형’으로 쏠렸다",
                 "market_materiality": {"news_value_rank": 4, "transmission_scope_rank": 1,
                                        "priority": 3, "focus": 0,
                                        "equity_publication": {"eligible": True}}},
            ]
            samsung = {"source_title": "삼성전자, 3분기 영업이익 106조원", "market_materiality": {
                "news_value_rank": 4, "transmission_scope_rank": 1, "priority": 3,
                "focus": 40, "equity_publication": {"eligible": True}}}
            global_market = {"source_title": "미국 CPI 발표", "market_materiality": {
                "news_value_rank": 3, "transmission_scope_rank": 3}}
            verified_industry_event = {"source_title": "JEDEC, 광통신 반도체 표준 발표", "market_materiality": {
                "news_value_rank": 3, "transmission_scope_rank": 2, "priority": 2,
                "focus": 40, "equity_publication": {"eligible": True}}}
            material_financing = {"source_title": "AI 인프라 기업, 최대 420억달러 금융지원 협상", "market_materiality": {
                "news_value_rank": 3, "transmission_scope_rank": 1, "priority": 3,
                "focus": 25, "equity_publication": {"eligible": True}}}
            verified_capacity = {"source_title": "신성이엔지, 김제공장 신규 라인 가동…태양광 모듈 양산",
                "body_verified": True, "market_materiality": {
                    "news_value_rank": 4, "transmission_scope_rank": 2, "priority": 3,
                    "focus": 0, "equity_publication": {"eligible": True},
                    "evidence": [{"kind": "physical_supply_or_capacity", "stage": "reported_change"}]}}
            uncommitted_interview = {
                "source_title": '"화학업계 新시장 된 로봇·AI…현대차와 휴머노이드 소재 협력"',
                "source_body": (
                    "바스프는 현대자동차와 기아, 보스턴다이내믹스 등과 소재 공동 개발을 논의하고 있다. "
                    "다만 아직 구체적으로 진행 중인 프로젝트는 없고 향후 협력에 관심이 있다고 밝혔다."
                ),
                "body_verified": True,
                "market_materiality": {
                    "news_value_rank": 4, "transmission_scope_rank": 1, "priority": 3,
                    "focus": 0, "equity_publication": {"eligible": True},
                    "evidence": [
                        {"kind": "customer_discussions", "stage": "early_signal"},
                        {"kind": "physical_supply_or_capacity", "stage": "early_signal"},
                        {"kind": "policy_scope_or_stage", "stage": "reported_change"},
                    ],
                },
            }
            insider_trade = {
                "source_title": "최태원 SK하이닉스 회장, 주식 3620주 장내 매수",
                "body_verified": True,
                "market_materiality": {
                    "news_value_rank": 4, "transmission_scope_rank": 1, "priority": 3,
                    "focus": 0, "equity_publication": {"eligible": True},
                    "evidence": [{"kind": "insider_disclosed_trade", "stage": "reported_disclosure"}],
                },
            }
            official_trade_rule = {"source_title": "Enhanced Favorable Treatment for the United Arab Emirates",
                "publisher": "Federal Register", "link": "https://www.federalregister.gov/documents/2026/07/14/2026-14132/example",
                "body_verified": True, "market_materiality": {
                    "news_value_rank": 4, "transmission_scope_rank": 1, "priority": 3,
                    "focus": 0, "equity_publication": {"eligible": True},
                    "evidence": [{"kind": "export_control_scope", "stage": "reported_change"}]}}
            executive_meeting = {"source_title": "이재용, 오픈AI 본사서 샘 올트먼 만났다",
                "source_body": "양측은 HBM·D램·첨단 파운드리 협력을 논의했다.", "body_verified": True,
                "market_materiality": {"news_value_rank": 3, "transmission_scope_rank": 1,
                    "priority": 2, "focus": 0, "equity_publication": {"eligible": True},
                    "evidence": [{"kind": "customer_discussions", "stage": "early_signal"}]}}
            for weak in weak_stories:
                self.assertIn("issuer_only_story", production.runner.low_scope_live_market_relevance_reason(weak))
            self.assertIn(
                "issuer_only_story",
                production.runner.low_scope_live_market_relevance_reason(uncommitted_interview),
            )
            self.assertEqual(production.runner.low_scope_live_market_relevance_reason(insider_trade), "")
            self.assertEqual(production.runner.low_scope_live_market_relevance_reason(samsung), "")
            self.assertEqual(production.runner.low_scope_live_market_relevance_reason(global_market), "")
            self.assertEqual(production.runner.low_scope_live_market_relevance_reason(verified_industry_event), "")
            self.assertEqual(production.runner.low_scope_live_market_relevance_reason(material_financing), "")
            self.assertEqual(production.runner.low_scope_live_market_relevance_reason(verified_capacity), "")
            self.assertEqual(production.runner.low_scope_live_market_relevance_reason(official_trade_rule), "")
            self.assertEqual(production.runner.low_scope_live_market_relevance_reason(executive_meeting), "")

            execution = {**weak_stories[0], "source_title": "중소기업, 대형 공급계약 체결"}
            with patch.object(
                production.runner.market_materiality,
                "source_event_identity",
                return_value="source_event:v2:named_supply_order:fixture",
            ):
                self.assertEqual(production.runner.low_scope_live_market_relevance_reason(execution), "")

    def test_verified_business_core_must_preserve_named_headline_issuer(self):
        title = '현대차, 바스프·보스턴다이내믹스와 휴머노이드 소재 협력 논의'
        body = (
            "바스프는 현대자동차와 기아, 보스턴다이내믹스 등과 소재 공동 개발을 논의하고 있다. "
            "다만 아직 구체적으로 진행 중인 프로젝트는 없고 향후 협력에 관심이 있다고 밝혔다."
        )
        mismatched = alert(
            title,
            body,
            "https://www.hankyung.com/article/2026111574371",
        )
        mismatched.update({
            "body_verified": True,
            "korean_business_news": True,
            "telegram_core_fact": "한국 기업이 미국과 중국, 인도 등으로 해외 생산기지를 확대할 때도 기술, 소재 등에서 협력하고 있습니다.",
        })
        errors = production.runner.source_core_fact_errors(mismatched)
        self.assertIn("headline_issuer_missing_from_core", errors)
        self.assertFalse(production.runner.source_output_aligned(mismatched))

        aligned = {
            **mismatched,
            "telegram_core_fact": (
                "바스프는 현대차·기아·보스턴다이내믹스와 휴머노이드 소재 협력을 논의 중이나, "
                "구체적인 한국 프로젝트는 아직 없다고 밝혔다."
            ),
        }
        self.assertNotIn(
            "headline_issuer_missing_from_core",
            production.runner.source_core_fact_errors(aligned),
        )

    def test_same_us_ppi_release_is_sent_once_across_metric_focused_headlines(self):
        now = dt.datetime(2026, 11, 14, 1, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
        first_title = "美 10월 도매물가 전년 대비 6.5%↑…약 4년만에 최고(종합) | 연합뉴스"
        first_body = (
            "미 노동부 노동통계국은 10월 미국의 생산자물가지수(PPI)가 전년 대비 6.5% 상승했다고 밝혔다. "
            "전월 대비 상승률은 0.3%로 전문가 전망치 0.4%를 밑돌았다. "
            "2022년 11월 이후 가장 높은 상승률이다."
        )
        second_title = "美 10월 생산자물가 0.3%↑…연 6.5% 상승 4년만에 최고"
        second_body = (
            "미 노동통계국(BLS)은 10월 생산자물가지수(PPI)가 전월 대비 0.3% 상승했다고 밝혔다. "
            "시장 예상치인 0.4%를 밑돌았다. 전년 동월 대비 PPI 상승률은 6.5%로 2022년 11월 이후 가장 높았다."
        )
        first_core = radar.us_ppi_release_core(first_title, first_body)
        second_core = radar.us_ppi_release_core(second_title, second_body)
        self.assertTrue(first_core, first_core)
        self.assertEqual(first_core, second_core)
        self.assertIn("전년비 6.5%", first_core)
        self.assertIn("전월비 상승률은 0.3%", first_core)
        self.assertIn("예상 0.4%", first_core)

        first = {**alert(first_title, first_body, "https://example.com/ppi-annual"),
                 "published": now.isoformat(), "telegram_core_fact": first_core}
        second = {**alert(second_title, second_body, "https://example.com/ppi-monthly"),
                  "published": (now - dt.timedelta(minutes=30)).isoformat(), "telegram_core_fact": second_core}
        self.assertEqual(telegram.macro_release_theme(first), telegram.macro_release_theme(second))
        with patch.object(radar.base, "kst_now", return_value=now), patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}):
            selected = radar.quality_display_alerts([first, second], 7)
        self.assertEqual(len(selected), 1, {
            "first_reason": first.get("_exclusion_reason"),
            "second_reason": second.get("_exclusion_reason"),
            "first_theme": telegram.macro_release_theme(first),
            "second_theme": telegram.macro_release_theme(second),
        })
        self.assertIn("전월비 상승률은 0.3%", selected[0]["telegram_core_fact"])
        self.assertIn("전년비 6.5%", selected[0]["telegram_core_fact"])

    def test_unscaled_consumer_product_growth_and_mou_only_summit_do_not_fill_live_slots(self):
        product = alert(
            "코웨이, 음식물처리기 판매 106% 급증…11년만의 재도전 통했다",
            "3분기 음식물처리기 판매량은 직전 분기 대비 106% 증가했다. 국내 사업 매출은 전년 대비 2.0% 늘었다.",
            "https://example.com/coway-food-waste-sales",
        )
        product["telegram_core_fact"] = "코웨이에 따르면 3분기 음식물처리기 판매량은 직전 분기 대비 106% 증가했다."
        summit = alert(
            "VKAISS 2026, 베트남과 한국의 AI 및 반도체 협력 강화",
            "제1회 베트남-한국 AI-반도체 서밋에 50개가 넘는 기업과 기관에서 400명 이상이 참석했다. "
            "이번 서밋에서 양해각서(MOU) 8건이 체결됐고 약 100건의 비즈니스 매칭 상담이 진행됐다. "
            "하나마이크론과 FPT 등은 반도체 패키징·테스트 분야 협력을 포함했다.",
            "https://example.com/vkaiss-mous",
        )
        with patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}, clear=False):
            self.assertEqual(
                radar.low_impact_live_publication_reason(product, LIVE_NOW),
                "single_consumer_product_sales_growth_without_disclosed_scale",
            )
            self.assertEqual(
                radar.low_impact_live_publication_reason(summit, LIVE_NOW),
                "industry_summit_mou_without_issuer_terms_or_commercial_execution",
            )

            scaled_product = {**product, "source_body": product["source_body"].replace(
                "직전 분기 대비 106% 증가했다", "직전 분기 대비 106% 증가해 1만2000대를 판매했다"),
                "telegram_core_fact": "코웨이는 3분기 음식물처리기 1만2000대를 판매해 전분기보다 106% 늘었다."}
            self.assertEqual(radar.low_impact_live_publication_reason(scaled_product, LIVE_NOW), "")

            priced_summit = {**summit, "source_body": summit["source_body"] +
                " 하나마이크론과 FPT는 후공정 생산라인에 500억원을 투자하기로 확정했다."}
            self.assertEqual(radar.low_impact_live_publication_reason(priced_summit, LIVE_NOW), "")

    def test_regional_industry_grant_core_uses_the_funded_event_not_housing_sidebar(self):
        title = "지방 산업 투자 확대⋯영주·구미·천안서 신규 아파트 분양"
        body = (
            "정부가 9월 지방에 공장 신·증설 투자를 결정한 10개 기업에 총 816억원의 지방투자촉진보조금을 지원하기로 했다. "
            "정부는 이번 지원을 통해 3918억원 규모의 지방투자와 429개의 신규 일자리가 창출될 것으로 예상했다. "
            "이런 가운데 지방 주요 도시에서는 신규 아파트 분양이 예정돼 있다."
        )
        expected = "정부는 지방 공장 신·증설 10개사에 816억원 보조금을 지원하고, 3918억원 투자와 429명 고용 효과를 예상했다."
        self.assertEqual(radar.regional_industry_subsidy_core(title, body), expected)
        self.assertEqual(radar.source_headline_event_fact(title, body), expected)

    def test_routine_fuel_and_brand_concept_launch_are_low_impact(self):
        with patch.dict(os.environ, {"RADAR_RUN_MODE": "live"}, clear=False):
            fuel = alert(
                '"기름값 더 오르기 전에 넣어야 하나"…휘발유 다시 뛸 조짐',
                "10월 넷째 주 전국 주유소 휘발유 평균 판매가격은 전주보다 L당 0.4원 내린 1855.7원이다. 국제유가가 다시 오르면서 하락세가 멈출 가능성이 있다.",
                "https://example.com/fuel-weekly",
            )
            restaurant = alert(
                "KFC, 두바이서 세계 최초 몰입형 레스토랑 콘셉트 공개",
                "KFC는 두바이에 브랜드 콘셉트를 적용한 플래그십 매장을 공개한다. 서울 매장은 연말 개점 예정이다.",
                "https://example.com/kfc-concept",
            )
            self.assertEqual(production.runner.low_impact_live_publication_reason(fuel, LIVE_NOW),
                             "routine_weekly_retail_fuel_price_move_below_market_threshold")
            self.assertEqual(production.runner.low_impact_live_publication_reason(restaurant, LIVE_NOW),
                             "brand_experience_store_launch_without_material_rollout_or_financial_scale")

    def test_bok_service_lending_core_matches_headline_and_source_totals(self):
        title = "3분기 서비스업 대출 21.4조원↑…3년9개월 만에 최대폭 증가"
        body = (
            "4일 한국은행이 발표한 '2026년 3분기 예금취급기관 산업별 대출금'에 따르면 서비스업 대출이 늘었다. "
            "서비스업은 금융 및 보험업과 부동산업 등을 중심으로 19조9000억원에서 21조4000억원으로 증가폭이 커졌다. "
            "3분기 연속 증가폭이 확대되며 지난 2022년 4분기 26조1000억원 이후 최대 증가폭을 보였다. "
            "회사채 상환 목적 등으로 제조업(+6조9000억원→+7조9000억원) 증가폭이 커졌지만, "
            "서비스업(+13조7000억원→+12조7000억원)은 둔화됐다. "
            "시설자금은 7조3000억원에서 11조7000억원으로 증가폭이 확대됐다. "
            "서비스업(+6조2000억원→+8조8000억원)은 금융 및 보험업을 중심으로 증가폭이 커졌다."
        )
        core = radar.bok_service_lending_core(title, body)
        self.assertIn("19조9000억원에서 21조4000억원", core)
        self.assertIn("금융·보험업과 부동산업", core)
        self.assertIn("6조2000억원에서 8조8000억원", core)
        self.assertNotIn("12조7000억원", core)
        self.assertFalse(radar.bok_service_lending_core(title.replace("21.4조", "22.4조"), body))
        bad_alert = {
            "source_title": title, "source_body": body, "body_verified": True,
            "korean_business_news": True,
            "telegram_core_fact": "운전자금은 22조3000억원에서 23조3000억원으로 줄었다.",
            "published": "2026-12-04T13:52+09:00",
        }
        self.assertIn("bok_service_lending_headline_or_body_core_mismatch",
                      radar.source_core_fact_errors(bad_alert))
        self.assertEqual(radar.verified_alert_core(bad_alert, title), core)

    def test_aggregate_heritage_budget_needs_direct_market_execution(self):
        title = "국가유산청, 2027년 예산 1조 7131억 확정"
        body = (
            "국가유산청은 2027년 예산 및 기금운용계획 총지출 규모가 1조 7131억원으로 확정됐다고 밝혔다. "
            "이는 올해 1조 4971억원보다 2160억원 늘어난 규모다. "
            "주요 증액 사업은 국가유산 보수정비, 보존기반 구축, 궁궐·조선왕릉 관리 등이다."
        )
        evidence = [{"kind": "policy_scope_or_stage", "source_excerpt": body}]
        assessment = materiality.equity_publication_assessment(title, evidence, body=body, published="2026-12-04")
        self.assertFalse(assessment["eligible"])
        self.assertEqual(assessment["reason"],
                         "national_heritage_aggregate_budget_without_direct_market_execution")
        executed_body = body + " 문화유산 보수공사는 공개입찰 후 시공사에 발주됐다."
        executed = materiality.equity_publication_assessment(
            title, evidence, body=executed_body, published="2026-12-04")
        self.assertNotEqual(executed.get("reason"),
                            "national_heritage_aggregate_budget_without_direct_market_execution")


if __name__ == "__main__":
    test_cases = [
        test
        for test_case in (IncrementalNewsTests, ConcreteLiveSelectionRegressions, LiveQualityRegressionTests)
        for test in unittest.defaultTestLoader.loadTestsFromTestCase(test_case)
    ]
    suite = unittest.TestSuite(test_cases)
    test_filter = os.environ.get('GAMEJOA_TEST_FILTER', '').strip()
    if test_filter:
        selectors = tuple(part.strip() for part in test_filter.split(',') if part.strip())
        selected = [test for test in suite if any(selector in test.id() for selector in selectors)]
        if not selected:
            raise SystemExit(f"No tests matched GAMEJOA_TEST_FILTER={test_filter!r}")
        suite = unittest.TestSuite(selected)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    output = {"passed": result.wasSuccessful(), "tests": result.testsRun, "materiality_version": materiality.VERSION,
              "original_count": 10, "unique_article_count": 10, "unique_event_count": FIXTURE["unique_event_count"],
              "eligible_unique_events": 2, "excluded_unique_events": 6, "event_groups": FIXTURE["event_groups"], "external_delivery": False,
              "seen_state_modified": False, "cases": replay(), "remote_replay_run_id": LIVE_FIXTURE["run_id"],
              "remote_replay_articles": len(LIVE_CASES), "foreground_replay_run_id": FOREGROUND_FIXTURE["run_id"],
              "foreground_replay_articles": len(FOREGROUND_CASES), "runtime_replay_run_id": RUNTIME_FIXTURE["run_id"],
              "runtime_replay_articles": len(RUNTIME_CASES), "reported_event_run_id": REPORTED_FIXTURE["run_id"],
              "reported_event_articles": len(REPORTED_CASES), "decision_focus_run_id": DECISION_FIXTURE["run_id"],
              "decision_focus_articles": len(DECISION_CASES), "event_equivalence_run_id": EQUIVALENCE_FIXTURE["run_id"],
              "event_equivalence_articles": len(EQUIVALENCE_CASES), "market_noise_run_id": NOISE_FIXTURE["run_id"],
              "market_noise_articles": len(NOISE_CASES)}
    output["broker_report_articles"] = len(BROKER_CASES)
    output["final_runtime_run_id"] = FINAL_RUNTIME_FIXTURE["run_id"]
    output["final_runtime_articles"] = len(FINAL_RUNTIME_CASES)
    path = Path(os.environ.get("GAMEJOA_INCREMENTAL_NEWS_VERIFICATION_PATH", ROOT / "out/gamejoa_incremental_news_verification.json"))
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not result.wasSuccessful():
        raise SystemExit(1)
    print(f"gamejoa_incremental_news_quality=passed tests={result.testsRun} cases=10 external_delivery=false")
