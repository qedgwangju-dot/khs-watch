"""Offline controls from the live receipt review. No requests, secrets or sends."""
import datetime as dt
import hashlib
import json
import os
import re
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

re._MAXCACHE = 20000

import gamejoa_preopen_news_radar_fda_quality_runner as prod
from merge_gamejoa_preopen_news_radar_seen import merge_entry

q, tg = prod.runner, prod.telegram
m = q.market_materiality
INVENTORY = Path(__file__).resolve().parents[1] / "data/gamejoa_live_event_quality_fixtures_20261226.json"
NOW = dt.datetime.fromisoformat("2026-12-26T17:00:00+09:00")
DAY = NOW.date().isoformat()
FLOW = (
    "서학개미, 알파테크 한 주간 순매수",
    "예탁결제원 통계상 국내 투자자는 지난 18∼24일 알파테크를 2억5천875만달러 순매수했다.",
)
FLOW_ALT = (
    "국내 투자자 알파테크 순매수 규모 공개",
    "예탁결제원의 자료를 보면 국내 투자자는 12월 18일~24일 알파테크를 2억5,875만 달러어치 순매수했다.",
)
SHARE = (
    "삼성 HBM 내년 점유율 전망",
    "카운터포인트리서치는 삼성전자의 2027년 HBM 출하량 점유율이 40%에 달할 것으로 전망했다.",
)
SHARE_ALT = (
    "삼성전자 HBM 반등 기대",
    "카운터포인트는 삼성전자 HBM 출하량 기준 점유율을 내년 40.0%로 예상했다.",
)
STRIKE = (
    "러시아, 크리스마스 휴전 끝나고 키이우 공격",
    "러시아가 성탄절 휴전 종료 직후 우크라이나 수도 키이우에 미사일 공격을 가했다.",
)
WARNING = (
    "中, 미국의 반도체 수출통제 방침에 경고",
    "중국은 26일 미국이 반도체 수출통제 법안을 시행하면 공급 차질이 발생할 것이라고 경고했다.",
)


def item(pair, link="https://news.example/a"):
    title, body = pair
    return dict(source_title=title, original_news=title, news=title, source_body=body,
                body_verified=True, telegram_core_fact=body, link=link, published=NOW.isoformat())


class LiveQuality(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, RADAR_RUN_MODE="live", SEND_TELEGRAM="false"))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(tg, "SEEN_PATH", Path(folder) / "history.json"))
        self.enterContext(patch.object(q.base, "kst_now", return_value=NOW))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("offline only")))

    def assert_one_release(self, first, second, family):
        alerts = [item(first), item(second, "https://other.example/second")]
        key = m.source_event_identity(alerts[0])
        self.assertIn(":" + family + ":", key)
        self.assertEqual(m.source_event_identity(alerts[1]), key)
        self.assertEqual(q.alert_dedup_key(alerts[0]), q.alert_dedup_key(alerts[1]))
        for previous, current in (("live", "preopen"), ("preopen", "live"), ("live", "live")):
            with patch.object(tg, "SEEN_PATH", tg.SEEN_PATH.with_name(previous + current + ".json")):
                with patch.dict(os.environ, RADAR_RUN_MODE=previous):
                    tg.record_seen_alerts(alerts[:1], NOW)
                with patch.dict(os.environ, RADAR_RUN_MODE=current):
                    fresh, blocked = tg.filter_alerts_for_run_mode(alerts[1:], NOW, current == "live")
                    self.assertEqual((len(fresh), len(blocked)), (0, 1))
        return key

    def test_subsidiary_private_debt_across_midnight_and_radar_lanes(self):
        first = item(("알파텍 홀딩스, 자회사 3억 엔 사채 발행",
                      "알파텍 자회사가 총 3억 엔 사채를 사모 방식으로 발행했으며 연 5.0%와 신주 인수 우선권을 부여했다."))
        second = item(("알파텍, 자회사 3억엔 사채 발행으로 자금 확보",
                       "자회사가 3억엔 규모 사모사채를 발행해 자금을 확보했다. 연 5% 금리에 신주 우선권도 준다."),
                      "https://other.example/bonds")
        later = NOW + dt.timedelta(hours=13)
        second["published"] = later.isoformat()

        def repeat(alert):
            return m.same_quantified_reprint(alert, first, m.reprint_evidence(alert, stored=False))

        self.assertTrue(repeat(second))
        for changed in (dict(second, published=(NOW + dt.timedelta(hours=25)).isoformat()),
                        dict(second, source_title=second["source_title"].replace("알파텍", "베타텍")),
                        dict(second, body_verified=False),
                        dict(second, source_title="정정 " + second["source_title"]),
                        dict(second, source_body=second["source_body"].replace("5%", "6%")),
                        dict(second, source_body=second["source_body"] + " 만기를 연장했다."),
                        dict(second, source_body=second["source_body"] + " 만기는 2028년 3월 1일이다.")):
            self.assertFalse(repeat(changed))
        tg.record_seen_alerts([first], NOW)
        with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
            fresh, blocked = tg.filter_alerts_for_run_mode([second], later, False)
            self.assertEqual((len(fresh), len(blocked)), (0, 1))

    def test_intraday_snapshot_stays_stale_after_midnight(self):
        a = dict(source_title="코스피 1.7% 하락, 기관 순매수 [오후시황]", published=DAY + "T14:19+09:00")
        self.assertFalse(q.is_stale_intraday_market_report(a, NOW.replace(hour=14, minute=30)))
        for lane in ("live", "preopen"):
            with patch.dict(os.environ, RADAR_RUN_MODE=lane):
                then = NOW + dt.timedelta(hours=13)
                self.assertTrue(q.is_stale_intraday_market_report(a, then))
                self.assertFalse(q.is_stale_intraday_market_report(dict(a, source_title="코스피 하락 마감"), then))
                self.assertFalse(q.is_stale_intraday_market_report(dict(a, source_title="뉴욕증시 장중 상승"), then))

    def test_us_premarket_price_does_not_replay_after_midnight(self):
        article = dict(source_title="[美특징주] 알파칩, 차세대 메모리 양산…개장 전 주가는↓",
                       source_body="알파칩이 양산을 시작했지만 미국 개장 전 거래에서 주가는 3% 넘게 밀리고 있다.",
                       published=DAY + "T20:30:00+09:00")
        stamp = dt.datetime.fromisoformat(article["published"])
        morning = stamp + dt.timedelta(hours=10, minutes=44)
        for lane in ("live", "preopen"):
            with patch.dict(os.environ, RADAR_RUN_MODE=lane):
                self.assertFalse(q.is_stale_opening_market_report(article, stamp + dt.timedelta(minutes=119)))
                self.assertTrue(q.is_stale_opening_market_report(article, stamp + dt.timedelta(hours=2)))
                self.assertTrue(q.is_stale_opening_market_report(article, morning))
                fresh = dict(article, source_title="미국 증시 프리마켓 하락", published=stamp.astimezone(dt.timezone.utc).isoformat())
                self.assertFalse(q.is_stale_opening_market_report(fresh, stamp + dt.timedelta(minutes=20)))
                self.assertTrue(q.is_stale_opening_market_report(fresh, morning))
                for title in ("미국 증시 하락 마감", "미국 개장 전 알파칩 신규 공급계약 공시",
                              "미국 개장 전 주가 하락에도 정규장 반등", "미국 프리마켓 거래 방식 시행"):
                    self.assertFalse(q.is_stale_opening_market_report(dict(article, source_title=title), morning))
                self.assertFalse(q.is_stale_opening_market_report(dict(article, source_body="새 양산 일정을 발표했다."), morning))

    def test_financial_words_are_not_evidence_of_investable_news(self):
        cases = [
            ("개인 주식 매수 고민", "방송인이 투자자의 사연을 유튜브에서 상담했다."),
            ("반도체 종목 공략법", "방송에서 어드바이저가 투자 전략을 추천했다."),
            ("지방 재정 우수, 교부세 8억원 확보", "장관상을 받아 인센티브로 교부세를 받았다."),
            ("창업패키지 주관기관 선정", "창업 지원과 멘토링을 맡는다."),
            ("초기창업패키지 주관기관 선정…창업기업 육성", "첫 투자유치까지 창업을 지원한다."),
            ("자회사 사채 발행 부각되며 주목", "저금리 기대가 매수세로 이어진 것으로 보입니다."),
            ("비트코인 우위 지속", "시장 전망 보고서에서 가격 핵심 변수를 지목했다."),
            ("방산 기업과 LOI 체결", "구속력이 없는 의향서로 계약 당사자를 정하지 않았다."),
            ("주당 150표 의결권 정관 공개", "정관의 채택일과 효력 발생일은 공란이다."),
            ("공모액 전액 신탁 예치", "기업인수목적회사가 지난주 IPO를 마쳤다."),
        ]
        for title, body in cases:
            with self.subTest(title=title):
                self.assertTrue(m.non_catalyst_context(title, body))
        self.assertFalse(m.non_catalyst_context("신규 수주 공시", cases[0][1]))
        self.assertFalse(m.non_catalyst_context("방산사와 LOI 체결", "구속력 없는 의향서에 최소 구매 조건을 명시했다."))

    def test_direct_terms_replace_questions_and_ancillary_filing_text(self):
        title = "중앙산업, 베타전기 지분 36% 확보해 자회사 편입"
        lead = "중앙산업은 베타전기 주식을 취득해 지분 36%를 확보했다고 공시했다."
        other = "중앙산업은 공정거래위원회에 계열편입을 신고할 예정이다."
        self.assertEqual(q.primary_headline_measure_core(title, lead + " " + other), lead)
        self.assertFalse(q.primary_headline_measure_core(title, lead.replace("36%", "30%")))
        question = "김 기자, 로봇 핵심 기술 수출까지 통제한다고요?."
        a = item(("중국 휴머노이드 기술 수출통제", "중국이 29일부터 로봇 기술 수출 통제에 나섭니다."))
        self.assertIn("interview_question_not_a_reported_fact",
                      q.source_core_fact_errors(dict(a, telegram_core_fact=question)))

    def test_two_material_facts_survive_the_rendered_headline_check(self):
        cases = [
            ("알파투자, ETH 공급량 5% 확보..자사주 매입",
             "알파투자는 이더리움(ETH) 보유량이 늘어 전체 ETH 공급량의 5.00%에 도달했으며 보유액을 발표했다. "
             "회사는 지난 한 주 동안 보통주 약 200만 주를 총 300억원에 매입했다고 밝혔다.",
             ("5.00%", "자사주", "300억원")),
            ("보험규제 풀려...현대해상 배당·주주환원 나설까",
             "금융당국이 보험업권의 건전성 규제를 일부 완화하는 안을 내놓았기 때문이다. "
             "보험업권의 규제가 배당을 가로막아 이번 조치로 주주환원 확대 기대감이 나온다. "
             "현대해상은 전 거래일보다 4.54% 오른 4만7200원에 주간 거래를 마쳤다.",
             ("4.54%", "기대감")),
        ]
        for title, source, anchors in cases:
            core = q.primary_headline_measure_core(title, source)
            with self.subTest(title=title):
                for anchor in anchors:
                    self.assertIn(anchor, core)
                self.assertTrue(m.core_focus_aligned(title, core))
                self.assertFalse(q.source_core_fact_errors(dict(item((title, source)), telegram_core_fact=core)))

    def test_personal_purchase_total_over_funding_subset_or_subsidiary_sales(self):
        title = "베타식품 대표, 지분 1만주 매수"
        trade = "금융감독원 전자공시시스템에 따르면 김 대표는 13차례에 걸쳐 베타식품 주식 1만주를 장내 매수했다."
        source = (trade + " 이에 김 대표가 보유한 베타식품 주식은 1만1000주로 늘어났다. 지분율은 0.29%로 확대됐다. "
                  "네 차례의 매입에 증여 자금 12억원을 활용했다. 해외법인 매출은 566억원으로 늘었다.")
        self.assertEqual(q.primary_headline_measure_core(title, source), trade + " 지분율은 0.29%로 확대됐다.")
        self.assertFalse(q.primary_headline_measure_core(title, source.replace("13차례", "이달").replace("1만주", "5천주")))
        self.assertIn("incomplete_share_purchase_attribution", q.source_core_fact_errors(
            dict(item((title, source)), telegram_core_fact="등의 대량보유상황보고서에 따르면 김 대표 12억원를 매수했습니다.")))
        line = "가람건설은 이사에게 200억원을 단기 차입한 지 사흘 만에 세원에 190억원을 대여했다."
        self.assertEqual(q.primary_headline_measure_core("가람건설, 200억 빌리고 세원에 190억 대여", line), line)

    def test_industry_reserve_plan_balance_and_reduction_are_one_release(self):
        title = "해약준비금 손질에 보험사 배당 여력 확대"
        basis = ("26일 금융당국에 따르면 올해 9월 말 기준 67조6000억원인 보험업권의 해약환급금준비금은 "
                 "이번 제도 개선으로 28조8000억원까지 줄어들 전망이다.")
        split = "업권별 감소 규모는 생명보험사 24조3000억원, 손해보험사 14조4000억원으로 추산된다."
        when = "금융당국은 내년 1월 감독규정을 개정해 올해 말 결산부터 적용할 계획이다."
        context = "보험사의 해약환급금준비금 감소로 주주환원 여력이 늘어날 전망이다."
        body = " ".join([context, basis, split, when])
        other_title = "보험사 배당여력 높여주고 과당경쟁 제동"
        other = ("보험사는 해약환급금준비금(해준금) 부담으로 배당을 하지 못했다. "
                 "26일 금융위원회에 따르면 보험업권 전체 해준금은 지난해 34조원에서 올해 9월 말 67조6000억원으로 늘었다. "
                 "제도 개선으로 해준금은 약 39조원(생보사 약 24조원, 손보사 약 14조원) 줄고 자본비율도 개선될 전망이다.")
        key = self.assert_one_release((title, body), (other_title, other), "institutional_release")
        core = q.primary_headline_measure_core(title, body, DAY)
        self.assertTrue(m.core_focus_aligned(title, core))
        self.assertIn("28조8000억원", core)
        self.assertIn(when, core)
        other_core = q.primary_headline_measure_core(other_title, other, DAY)
        self.assertTrue(m.core_focus_aligned(other_title, other_core))
        self.assertIn("약 39조원", other_core)
        for old, new in (("26일", "25일"), ("9월", "8월"), ("67조", "68조"), ("금융위원회", "증권사"),
                         ("39조", "38조"), ("생보사", "타기관"), ("14조", "15조"), ("줄고", "늘고")):
            self.assertNotEqual(key, m.source_event_identity(item((other_title, other.replace(old, new)))))
        for change in ("이사회 배당 결정", "감독규정 시행", "추정치 수정", "적용일 연기"):
            self.assertNotEqual(key, m.source_event_identity(item((title + " " + change, body))))
        self.assertFalse(m.insurer_reserve_release(title, body + " 보험사는 주당 500원 배당을 결정했다.", DAY))

    def test_voting_commitment_is_not_a_merger_result_or_the_buyers_motive(self):
        title = "가온 인프라, 세움 1억유닛 합병 찬성 약정"
        lead = ("가온 인프라의 최대 주주 세움 계열 2개 법인이 보유 지분 전량인 약 1억112만 유닛을 "
                "합병 승인 안건에 찬성 투표하기로 약정했다고 회사가 28일 발표했다.")
        body = lead + " 인수 측은 합병계약 체결의 조건으로 이번 약정을 요구했다."
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), lead)
        self.assertEqual(q.verified_alert_core(dict(item((title, body)), korean_business_news=True), title), lead)
        for other in (title + " 철회", title.replace("찬성", "반대"), "가온 인프라 합병 안건 가결"):
            self.assertNotEqual(q.primary_headline_measure_core(other, body, DAY), lead)

    def test_existing_stake_is_not_a_new_equity_event(self):
        title = "전기차 충전기 디자인 국제 등록"
        for holding in ("지분 51%를 보유한 자회사", "32.5% 지분을 보유하고 있는 관계사"):
            context = "모회사는 " + holding
            note = context + " 세움이 전기차 충전기 디자인 등록을 확보했다고 28일 발표했다."
            self.assertFalse(m.assess(title, note, published=DAY)["evidence"])
            for kind in ("capital_or_shareholder_action", "corporate_ownership_execution"):
                self.assertFalse(m.evidence_is_new_event(kind, note))
                self.assertTrue(m.evidence_is_new_event(kind, context + "의 잔여 지분 49%를 취득했다고 발표했다."))
            self.assertTrue(m.evidence_is_new_event("capital_or_shareholder_action",
                                                   context + "가 300억원의 설비투자를 결정했다고 공시했다."))

    def test_unlabelled_commentary_does_not_return_via_abstract_or_cached_core(self):
        teasers = "회사 지분 취득 발표\n주식 교환 없는 현금 인수\n향후 인수 일정 공개\n"
        card = "주가가 단기적으로 오를 수 있어요. 다만 부채 부담이 있어요."
        statement = "가온은 세움 지분 52%를 650억원에 인수하는 계약을 체결했다고 28일 발표했다."
        body = teasers + card + "\n" + statement
        title = "가온, 세움 지분 52% 인수 계약 체결"
        alert = dict(item((title, body)), source_abstract=body, korean_business_news=True, telegram_core_fact=card)
        self.assertEqual(m.source_reported_body(body), teasers + statement)
        self.assertIn("publisher_commentary_not_a_reported_fact", q.source_core_fact_errors(alert))
        self.assertNotIn("있어요", q.verified_alert_core(alert, title))
        self.assertIn("650억원", q.verified_alert_core(alert, title))
        for keep in (card, teasers + "“" + card + "”\n" + statement, teasers + card + "\n다음은 인터뷰 전문이다."):
            self.assertIn(card, m.source_reported_body(keep))

    def test_long_licensing_lead_keeps_cap_dates_and_converted_value(self):
        title = "가온바이오, 美 독점 공급계약…마일스톤 최대 130만 달러"
        lead = ("가온바이오메디컬(GBM)의 100% 자회사 텍사스 의약품 연구개발센터(TXC)가 관계사 세움바이오(SeumBio)와 "
                "미국 및 미국 영토 내 신물질 의약품 후보물질의 개발·상업화를 위한 독점 지식재산권(IP) 라이선스, "
                "공급, 미국 도매 유통 본계약을 12월 14일 체결했으며, 첫 의약품 후보물질 기준 "
                "개발·규제 마일스톤은 최대 약 130만 달러라고 12월 28일 발표했다.")
        fact = q.primary_headline_measure_core(title, lead, DAY)
        fx = {"amounts": [{"original": "130만 달러", "krw_text": "17.4억원", "krw_value": 1740000000}]}
        wire = q.compact_converted_core(fact, fx)
        self.assertTrue(m.core_focus_aligned(title, wire))
        self.assertTrue(q.core_sentence_is_complete(wire))
        for part in ("자회사 텍사스 의약품 연구개발센터(TXC)", "관계사 세움바이오", "독점", "12월 14일 체결", "최대 약 130만 달러(약 17.4억원)", "12월 28일 발표"):
            self.assertIn(part, wire)
        for altered in (lead.replace("130만", "150만"), lead.replace("최대 약", "정액"), lead.replace("체결했", "논의 중이")):
            self.assertNotEqual(q.primary_headline_measure_core(title, altered, DAY), fact)

    def test_editorial_call_for_cooperation_is_not_customer_negotiation(self):
        title = "차세대 메모리 띄운 관영매체…신흥시장과 협력 주문"
        story = ("신형 HBM 개발 계기로 협력 확대 강조\n"
                 "관영매체가 신형 메모리의 양산 개시 발표를 두고 국내 반도체 업계에 협력 확대를 주문했다. "
                 "미 의회는 최근 수출통제법을 가결했고 지난달 반도체 수출 비중은 51.8%였다.")
        result = m.assess(title, story, published=DAY)
        self.assertEqual((result["disposition"], result["reason"]), ("exclude", "opinion_without_new_market_action"))
        for action in ("양사가 공급계약을 체결했다.", "정부는 수출 통제 조치를 발표했다.",
                       "두 회사가 기술 협의에 착수했다.", "해당 기업의 주가는 이날 3.2% 상승했다."):
            self.assertFalse(m.non_catalyst_context(title, story + " " + action))
        self.assertFalse(m.non_catalyst_context("미국, 수출통제 시행…관영매체는 협력 주문", story))
        self.assertFalse(m.non_catalyst_context(title, "반도체 기업 대표가 현지 공급망 협력 확대를 촉구했다."))

    def test_conflict_motives_without_new_action_do_not_replay_a_market_move(self):
        title = "양국 견제까지 노리나…공습 이유"
        body = "하루 전 공습의 배경이 분석된다. 유가의 불확실성을 키울 수 있다."
        self.assertIn("geopolitical_motive", m.non_catalyst_context(title, body))
        self.assertFalse(m.non_catalyst_context("북부 항만 공습", body))
        for action in ("국제유가는 배럴당 4% 급등했다.", "원유 공급을 중단했다.",
                       "양국이 휴전에 합의했다.", "군이 추가 공습을 단행했다."):
            self.assertFalse(m.non_catalyst_context(title, action + " " + body))
        market_title = "공습에 달러 강세, 가상화폐 가격 하락"
        market_body = ("국채 10년물 금리는 1bp 하락했다. 달러현물지수가 전 거래일보다 0.3% 상승했다. "
                       "반면 비트코인은 3% 넘게 하락했다.")
        core = q.primary_headline_measure_core(market_title, market_body, DAY)
        self.assertIn("0.3%", core)
        self.assertIn("3% 넘게", core)
        self.assertNotIn("국채", core)

    def test_core_keeps_transition_schedule_and_divestiture_cash_basis(self):
        plan = ("금융위원회는 금융권 공동망 전환 방안을 논의했다. 내년 1월 협의체를 구성해 전환 로드맵을 마련한다. "
                "우선 전환 대상은 공동망과 대형 금융사다.")
        self.assertEqual(plan, q.primary_headline_measure_core("금융권 결제망 전환 대비", plan, DAY))
        deal = ("예시지주가 경영권을 6000억원에 매각하지만 투자차익은 미미할 전망이다. "
                "이번 지분의 투자원가는 1962억원인 반면 순현금은 약 2000억원에 그친다.")
        self.assertEqual(deal, q.primary_headline_measure_core("예시지주, 장기 투자 사실상 본전", deal, DAY))

    def test_supply_notice_uses_the_actual_counterparty_particle(self):
        for issuer, partner in (("예시산업은", "고객사와"), ("예시테크는", "제조업체와"), ("예시기계는", "공급원과")):
            title = f"{issuer[:-1]} 수주공시 - 반도체 기판 검사장비 68.6억원"
            body = (f"{issuer[:-1]}(420770){issuer[-1]} 반도체 기판 검사장비에 관한 단일판매 공급계약체결을 26일에 공시했다. "
                    f"계약 상대방은 {partner[:-1]}이고, 계약금액은 68.6억원 규모다.")
            self.assertIn(issuer + " " + partner, q.primary_headline_measure_core(title, body, DAY))

    def test_bok_rewrites_require_dated_annual_report_and_same_outlook(self):
        body = ("한국은행이 내년 물가상승률이 상당 기간 목표 수준인 2%를 웃돌 것으로 전망했다. "
                "한은은 26일 '2027년 통화신용정책 운영방향'을 발표했다.")
        title = "한은, 내년 물가와 금융안정에 방점"
        other = ("한은은 26일 내놓은 '2027년 통화신용정책 운영 방향'에서 정책 방향을 밝혔다. "
                 "한은은 내년에도 물가가 목표치인 2.0%를 상회할 것으로 내다봤다.")
        key = self.assert_one_release((title, body), ("한국은행 내년 물가 2% 상회 전망", other),
                                      "bok_annual_guidance")
        for old, new in (("2027", "2028"), ("26일", "24일"), ("2%", "3%"), ("웃돌", "밑돌"),
                         ("통화신용정책 운영방향", "소비자물가 조사"), ("전망했다", "전망하지 않았다")):
            self.assertNotEqual(key, m.source_event_identity(item((title, body.replace(old, new)))))
        for extra in (" 금통위 금리 동결", " 전망치 수정", " 목표 3%", " 근원물가 발표"):
            self.assertNotEqual(key, m.source_event_identity(item((title + extra, body))))

    def test_hbm_stack_in_direct_following_sentence_not_later_sample(self):
        title = "SK하이닉스 HBM4E 조기 양산"
        direct = "SK하이닉스는 26일 HBM4E 8단 제품 양산에 돌입했다."
        launch = "SK하이닉스는 7세대 HBM인 HBM4E 개발을 완료하고 양산을 시작한다고 26일 밝혔다."
        detail = "이번에 양산하는 제품은 D램 칩 8개를 쌓아 올린 32GB 용량의 8단 제품이다."
        other = "삼성전자는 12단 제품의 샘플을 공개했다."
        body = " ".join([launch, detail, other])
        key = self.assert_one_release((title, direct), ("SK, 차세대 HBM4E 양산", body), "hbm_production")
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), launch + " " + detail)
        for wrong in (detail.replace("8단", "12단"), detail.replace("제품은", "제품은 삼성전자의"),
                      detail.replace("제품은", "제품은 HBM4의"), other + " " + detail, detail.replace("이번에", "내년에")):
            self.assertNotEqual(key, m.source_event_identity(item((title, launch + " " + wrong))))

    def test_unsigned_statement_is_not_a_warning_or_enactment(self):
        title = "트럼프, 반도체 수출통제법 서명 않고 발효 허용"
        source = ("트럼프 미국 대통령이 대중국 반도체 수출통제 강화 법안에 서명하지 않겠다고 밝혔다. "
                  "트럼프 대통령은 25일(현지시간) 트루스소셜을 통해 법안이 입법 절차를 밟도록 허용하지만 서명하지는 않을 것이라고 밝혔다.")
        alternate = ("트럼프 미국 대통령이 대중국 반도체 수출통제법 발효를 허용하되 서명은 하지 않기로 했다. "
                     "25일(현지시간) 트럼프 대통령은 트루스소셜에 법안이 진행되도록 두겠지만 서명하진 않을 것이라고 적었다.")
        key = self.assert_one_release((title, source), ("트럼프 대중 반도체 수출규제, 서명은 안 해", alternate),
                                      "unsigned_chip_bill")
        for change in ("시행일 확정", "법률로 발효됐다", "거부권 행사", "서명했다", "입장 번복"):
            self.assertNotEqual(key, m.source_event_identity(item((title + " " + change, source))))
        self.assertNotEqual(key, m.source_event_identity(item(("트럼프, 반도체 수출통제법에 경고", source))))
        self.assertNotEqual(key, m.source_event_identity(item((title, source.replace("25일", "26일")))))

    def test_chip_bill_implementation_speculation_is_not_a_new_action(self):
        first = ("트럼프, 반도체 수출통제법 서명 않고 발효 허용",
                 "대중국 반도체 수출통제 강화 법안이 의회를 통과했다. "
                 "트럼프는 25일(현지시간) 트루스소셜에 법안의 진행을 막지 않되 서명하지 않겠다고 썼다.")
        title = "美 칩수출통제법 발효 유력…트럼프 손에 효과 완화될 수도"
        scope = "대중국 반도체 수출통제 강화법안의 발효가 유력하지만 실제 적용은 미정이다."
        statement = "트럼프 미국 대통령은 25일(현지시간) 서명을 거부하면서도 거부권은 행사하지 않기로 했다."
        body = scope + " " + statement + " 이후 집행 방식에 따라 일부 조정될 수 있다는 분석이다."
        key = self.assert_one_release(first, (title, body), "unsigned_chip_bill")
        for change in ("거부권을 행사했다.", "법률로 확정됐다.", "대통령이 서명했다.",
                       "상무부는 최종 시행 규정을 공표했다."):
            self.assertNotEqual(key, m.source_event_identity(item((title, body + " " + change))))
        for changed in (body.replace("하지 않기로", "하기로"), body.replace("25일", "26일"),
                        body.replace("대중국", "대러시아"), scope, body + " H.R. 1234"):
            self.assertNotEqual(key, m.source_event_identity(item((title, changed))))
        for update in ("상무부 시행일 확정", "중국 보복 조치 발표", "미국 칩수출통제법 시행령 초안 공개"):
            self.assertNotEqual(key, m.source_event_identity(item((title + " " + update, body))))

    def test_one_month_of_industrial_profit_is_not_cumulative_revenue(self):
        title = "11월 中 공업기업 이익 4.9%↑"
        news = "중국 11월 공업기업 이익은 전년 동월 대비 4.9% 늘어나 증가율이 둔화했다."
        unrelated = "중국 1~11월 공업기업 매출은 전년 동기 대비 6.6% 늘었다."
        other = "중국 1~11월 공업기업 이익은 전년 동월 대비 8% 늘었다."
        body = " ".join((unrelated, other, news))
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), news)
        key = self.assert_one_release((title, body), ("중국 11월 공업이익 4.90% 증가", news),
                                      "industrial_profit_yoy")
        for changed in (news.replace("11월", "10월"), unrelated, other, news.replace("늘어나", "줄어"),
                        news.replace("4.9", "5.1"), news.replace("중국", "한국"), news + " " + news.replace("4.9", "3.9")):
            self.assertFalse(m.headline_statistic(title, changed, DAY))
        self.assertNotEqual(key, m.source_event_identity(item((title + " 정정", news))))

    def test_port_annual_outlook_is_not_bulk_freight(self):
        title = "인천항 컨테이너 물동량 올해 반등 전망"
        scope = "인천항의 컨테이너 물동량이 올해 소폭 늘어날 전망이다."
        amount = "올해 연간 컨테이너 물동량은 348만TEU로 예상된다."
        bulk = "반면 올해 인천항 벌크 물동량은 작년보다 4% 줄었다."
        body = " ".join([scope, amount, bulk])
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), scope + " " + amount)
        ytd = "1~11월 인천항의 컨테이너 물동량은 317만TEU로 전년 동기보다 1% 늘었다."
        self.assertEqual(q.primary_headline_measure_core(title, ytd + " " + body, DAY), ytd + " " + amount)
        key = self.assert_one_release((title, body),
                                      ("올해 인천항의 컨테이너 물동량 전망", amount.replace("348만", "3,480,000") + " " + scope),
                                      "port_annual_forecast")
        for changed in (bulk, body.replace("올해", "내년"), body.replace("인천항", "부산항"),
                        body + " " + amount.replace("348만", "359만"), body.replace("TEU", "RT")):
            self.assertFalse(m.headline_statistic(title, changed, DAY))
        self.assertNotEqual(key, m.source_event_identity(item((title, body.replace("348만", "359만")))))

    def test_named_plan_requires_agency_day_units_and_same_effects(self):
        title = "LH, 1만호 착공 4개월 앞당긴다"
        report = "LH는 '원형지 사업 추진 방안'을 마련했다고 25일 밝혔다."
        scope = "LH는 내년부터 주택 1만호에 원형지 방식을 적용할 계획이다."
        saving = "착공 기간이 평균 4개월 단축되고 공사비 총 119억원이 절감될 것으로 추산된다."
        body = " ".join((report, scope, "이를 통해", saving))
        other = ("LH, 주택공급 10,000가구 착공 속도", body.replace("1만호", "1만 가구")
                 .replace("사업 추진", "사업추진").replace("4개월 단축되고", "4개월 앞당겨지고"))
        key = self.assert_one_release((title, body), other, "institutional_release")
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), scope + " " + saving)
        for a, b in (("25일", "26일"), ("1만호", "2만호"), ("119억", "110억"),
                     ("4개월", "3개월"), ("원형지", "신도시"), ("LH", "다른공사")):
            self.assertNotEqual(key, m.source_event_identity(item((title, body.replace(a, b)))))
        for action in ("취소", "연기", "입찰 공고", "계약 체결", "착공식", "준공"):
            self.assertNotEqual(key, m.source_event_identity(item((title + " " + action, body))))

    def test_report_rewrites_require_same_analyst_terms_and_dates(self):
        title = "가상證 배당락에 코스피 60P 하락 전망"
        first = ("김가람 가상증권 연구원은 26일 코스피 배당락 영향을 분석했다. "
                 "김 연구원은 27일 배당락에 따른 코스피 하락 폭을 약 60포인트로 추산했다.")
        second = ("가상증권은 26일 코스피 배당락을 일시적인 조정으로 봤다. "
                  "가상증권 김가람 연구원은 이날 보고서에서 27일 배당락에 따른 예상 하락폭을 60포인트로 제시했다.")
        key = self.assert_one_release((title, first), ("가상증권, 배당락은 일시적", second), "ex_dividend_report")
        for a, b in (("김가람", "김다름"), ("26일", "25일"), ("27일", "28일"), ("60포인트", "30포인트"),
                     ("코스피", "코스닥"), ("가상증권", "다른증권")):
            self.assertNotEqual(key, m.source_event_identity(item((title, first.replace(a, b)))))
        self.assertNotEqual(key, m.source_event_identity(item((title + " 장중 실제 하락폭", first))))

    def test_only_old_transaction_is_not_a_current_update(self):
        title = "[기업 탐방] 한빛전자, M&A로 전방산업 다변화"
        old = "한빛전자는 2023년 장비업체 새빛을 인수했다."
        self.assertTrue(m.historical_transaction_only(old, DAY))
        self.assertIn("historical_action_replaces_current_headline_event", q.source_core_fact_errors(item((title, old))))
        self.assertFalse(m.historical_transaction_only("한빛전자는 2023년 인수한 새빛을 올해 매각했다.", DAY))
        self.assertFalse(m.historical_transaction_only(old.replace("2023", "2026"), DAY))
        self.assertFalse(m.historical_transaction_only(old, ""))
        lead = "한빛전자가 의료 분야로 사업 영역을 넓히고 있다."
        context = "장비 부문 매출은 회복세다."
        measured = "올해 3분기 누적 장비 부문 매출은 120억원으로 전년 동기 대비 15% 증가했다."
        body = " ".join((lead, context, old, "한빛전자는 수요처도 늘렸다.", measured))
        result = measured.replace("전년 동기 대비", "전년비")
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), lead + " " + result)
        self.assertNotIn(result, q.primary_headline_measure_core(title, body.replace("장비 부문 매출은 회복", "제약 부문 매출은 회복"), DAY))
        self.assertNotIn(result, q.primary_headline_measure_core(title, body.replace("올해", "다른전자는 올해"), DAY))

    def test_forward_booking_is_not_a_firm_order_or_different_capacity(self):
        title = "한빛산업, 가스터빈 2031년 물량까지 예약…수주 공백 메워"
        fact = "한빛산업은 가스터빈 2031년 출하 물량까지 예약을 받고 있다."
        plan = "밀려드는 수요에 대응해 연간 8기 수준인 대형 가스터빈 생산능력도 2028년까지 12기로 확대할 계획이다."
        body = fact + " " + plan
        alt = "2031년까지 가스터빈 예약 받는 한빛산업"
        key = self.assert_one_release((title, body), (alt, body.replace("출하", "생산")), "capacity_booking")
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), body)
        self.assertTrue(m.core_focus_aligned(title, body))
        for old, new in (("2031", "2032"), ("2028", "2029"), ("12기", "13기"),
                         ("예약을 받고", "예약을 받지 않고"), ("밀려드는 수요에 대응해", "다른전자는")):
            self.assertNotEqual(key, m.source_event_identity(item((title, body.replace(old, new)))))
        self.assertNotIn("12기", q.primary_headline_measure_core(title, body.replace("밀려드는 수요에 대응해", "타사는"), DAY))
        self.assertFalse(m.forward_booking(title + " 계약 체결", body))
        self.assertFalse(m.forward_booking(title, body.replace("한빛산업", "한빛기계")))

    def test_tentative_calendar_keeps_uncertainty_and_only_same_parties_match(self):
        title = "호남권 반도체 입주 협약식 내년 1월 7일 열릴 듯"
        site = "호남권 반도체 입주 협약식이 내년 1월 7일 열릴 예정으로 알려졌다."
        caveat = "기업 일정에 따라 변동 여지가 있어 아직 공식 발표 전이다."
        firms = "호남권 반도체 단지에 한빛전자와 새빛전자가 공동 투자한다."
        body = " ".join((site, caveat, firms))
        alt = title.replace("내년", "2027년").replace("입주 협약식", "입주협약식")
        key = self.assert_one_release((title, body), (alt, body.replace("한빛전자와 새빛전자", "새빛전자와 한빛전자")),
                                      "project_schedule")
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), site + " " + caveat)
        for old, new in (("호남권", "충청권"), ("새빛전자", "다른전자"), ("7일", "8일"),
                         ("입주 협약식", "착공식"), ("내년", "올해"), ("1월 7일", "2월 30일")):
            self.assertNotEqual(key, m.source_event_identity(item((title.replace(old, new), body.replace(old, new)))))
        for change in ("확정", "취소", "연기"):
            self.assertNotEqual(key, m.source_event_identity(item((title + " " + change, body))))
        self.assertNotEqual(key, m.source_event_identity(item((title, site + " " + caveat))))
        self.assertFalse(m.scheduled_project_event(title, body + " 입주협약식이 취소됐다.", DAY))

    def test_weak_hooks_and_historical_figures_are_not_new_market_events(self):
        cases = [
            ("[오늘의 청약 일정] 부산 아파트 무순위 공급", "아파트 2가구에 대한 청약이 진행된다.", "공모주 청약 일정"),
            ("[시론] 반도체 경쟁력", "2023년 수입 비중은 98%였다.", "반도체 공급계약 체결 공시"),
            ("물가 30% 오른 지역, 트럭 뒤집히자 500명 몰려", "주민들이 현장에 모였다.", "파업으로 물류 차질"),
            ("빌린 돈 조심하라…우량주에 장기 투자하라", "장기 투자해야 한다는 전문가의 조언이다.", "레버리지 규제 시행"),
            ("새해 첫 사장단 회의…로봇 논의할듯", "신년 만찬 회의를 연다. 작년 2조원에 인수했다.", "신규 투자 결정"),
            ("수익률 150% 오른 ETF", "올해 ETF 수익률 상위 상품을 정리했다.", "ETF 순유입"),
            ("내년 서울 집값 조정 올까", "실수요자와 은퇴자는 전략을 재정비해야 한다.", "부동산 대책 발표"),
            ("[오늘의 증시] 수급 경계…변수는 배당락", "조정 가능성이 제기됐다.", "금리 결정"),
            ("밀크티 매출 81% 상승…브랜드 협업 확대", "편의점 신상품 밀크티가 인기다.", "연결 매출 발표"),
            ("플래그십 스토어의 외국인 공략법", "명동 플래그십 매장의 외국인 고객 매출이 늘었다.", "분기 실적 발표"),
        ]
        for title, body, exception in cases:
            with self.subTest(title=title):
                self.assertTrue(m.non_catalyst_context(title, body))
                self.assertFalse(m.non_catalyst_context(title + " " + exception, body))

    def test_public_spending_and_advice_need_a_market_action(self):
        cases = (
            ("해솔구, 교육예산 120억 돌파…미래 인재 양성 투자",
             "해솔구는 학교 교육 환경 개선 예산을 120억원으로 확정했다. "
             "인공지능 교육과 로봇 방과 후 활동에 1억원을 투자한다.",
             "local_school_spending_not_issuer_investment", "교육 장비 공급계약 체결"),
            ("LH 경기지역본부, 민간 신축매입약정 주택 조기 착공 지원",
             "지역본부는 착공 지연 해소를 위해 전담지원반을 운영한다. "
             "담당 직원 4명이 행정절차 단축을 요청했다.",
             "housing_administration_not_construction_start", "공공주택 2천 가구 착공 확정"),
            ("[人사이트] 채권연구센터장 “단기 국고채 도입해 수요 넓혀야”",
             "연구원은 정부가 단기물로 국채 발행 부담을 줄일 수 있다고 설명했다. "
             "지난해 MMF 규모는 250조원이었다.",
             "bond_policy_advice_without_issuance_change", "기재부, 단기 국채 발행 확정"),
            ("직장인 물가 부담, 스텔스 증세 손볼까",
             "정부는 근로소득세 과세표준 물가연동제를 대안 중 하나로 검토 중이다. "
             "기존 과표구간은 18년째 그대로다.",
             "household_tax_options_without_new_decision", "소득세법 개정안 국회 통과"),
        )
        for title, body, reason, action in cases:
            with self.subTest(title=title):
                self.assertEqual(m.assess(title, body)["reason"], reason)
                self.assertFalse(m.non_catalyst_context(title + " " + action, body))
                self.assertFalse(m.non_catalyst_context(title, action + ". " + body))
        self.assertFalse(m.non_catalyst_context(
            "정부, AI 인프라에 내년 교육 예산 배정", "전국 학교에 GPU 서버를 도입한다."))
        self.assertFalse(m.non_catalyst_context(
            "지방 공기업, 공공주택 착공 지연", "지역본부 지원반이 공사 중단과 PF 부도 원인을 조사한다."))
        self.assertFalse(m.non_catalyst_context(
            "연구원 “국고채 금리 반등”", "국고채 3년물 금리가 전일 대비 15bp 올랐다."))

    def test_certification_change_retains_threshold_date_and_benefit(self):
        title = "가정용 히트펌프 고효율 인증…공공기관 우선구매"
        scope = "히트펌프의 고효율 인증을 20㎾ 이하 가정용 제품으로 확대한다."
        date = "정부는 고효율 기자재 규정을 개정해 내년 1월 1일부터 시행한다고 밝혔다."
        benefit = "인증 제품은 공공기관 우선구매 혜택을 받는다."
        history = "고효율 인증은 1996년에 도입됐다."
        source = " ".join([date, history, benefit, scope])
        self.assertEqual(q.primary_headline_measure_core(title, source), " ".join([scope, date, benefit]))
        self.assertNotIn("우선구매", q.primary_headline_measure_core(title, source.replace(benefit, "")))
        self.assertNotIn(scope, q.primary_headline_measure_core(title + " 시행 연기", source))
        self.assertNotIn(scope, q.primary_headline_measure_core(title.replace("히트펌프", "냉동기"), source))

    def test_etf_rotation_never_invents_a_regulatory_prediction(self):
        title = "국장 레버리지 팔고 미국 지수 ETF 담았다"
        sell = "최근 한 달간 개인은 국내 레버리지 ETF 4종을 총 5336억원어치 순매도했다."
        buy = "미국 대표지수 ETF의 개인 순매수액은 총 8339억원에 달했다."
        background = "단일종목 레버리지 규제와 코스닥 시장도 변수다."
        body = " ".join([sell, background, "반면 최근 한 달간 미국 주식에 자금이 몰렸다.", buy])
        self.assertEqual(q.primary_headline_measure_core(title, body), sell + " " + buy)
        self.assertFalse(q.single_stock_leverage_kosdaq_fact(title, body))
        self.assertFalse(q.single_stock_leverage_kosdaq_fact("레버리지 규제와 코스닥", background))
        self.assertNotIn(buy, q.primary_headline_measure_core(title, body.replace("반면 최근 한 달간", "지난해")))

    def test_analyst_estimate_keeps_actor_period_rationale_and_units(self):
        title = "한빛증권, 나래 내년 흑자전환 전망"
        lead = "한빛증권은 26일 나래에 대해 신규 납품에 따라 내년 흑자전환을 전망했다."
        terms = "한빛증권은 나래의 내년 매출액을 269억원, 영업이익을 46억원으로 추정했다."
        self.assertEqual(q.primary_headline_measure_core(title, lead + " " + terms), lead + " " + terms)
        for mismatch in (terms.replace("나래", "다른기업"), terms.replace("내년", "지난해")):
            self.assertNotIn(mismatch, q.primary_headline_measure_core(title, lead + " " + mismatch))

    def test_product_or_broadcast_growth_does_not_promote_company_earnings(self):
        examples = (
            ("모바일 쇼핑 매출 연평균 87% 성장",
             "유통사는 자체 라이브커머스 방송의 매출이 연평균 87% 증가했다고 발표했다. 회당 평균 주문액도 40% 늘었다."),
            ("겨울 생활용품 판매량 303% 증가",
             "유통사는 신상품 출시 이후 판매량이 303% 늘었다고 밝혔다. 쇼핑 행사에서 소비자들의 관심을 모았다."),
            ("단독 판매 행사 주문액 5배로",
             "기획전이 진행된 자체 쇼핑몰 주문액이 5배로 늘었다. 참여 브랜드가 늘었다."),
        )
        for title, body in examples:
            with self.subTest(title=title):
                self.assertTrue(m.retail_metric_scope_reason(title, body))
                self.assertEqual(m.assess(title, body)["disposition"], "exclude")
                for protected in ("영업이익 공시", "연결 매출 발표", "공급 계약 체결", "기존점 매출 동향", "수출 증가"):
                    self.assertFalse(m.retail_metric_scope_reason(title + " " + protected, body))
                for fact in ("연결 기준 매출액은 200억원을 기록했다.", "산업통상부 통계상 시장이 성장했다.",
                             "회사는 매출 전망을 상향했다."):
                    self.assertFalse(m.retail_metric_scope_reason(title, body + " " + fact))
        self.assertFalse(m.retail_metric_scope_reason("기업 매출 87% 성장", "올해 공장 가동률이 오르며 매출이 87% 성장했다."))

    def test_different_store_marketing_angles_reconstruct_the_same_dated_fact(self):
        title = "짐 보관 서비스 등 새봄의 외국인 공략법"
        row = "새봄의 서울 플래그십 스토어 '테스트 서울'의 올해 1월1일부터 이달 20일까지 외국인 매출은 전년비 80% 증가했다."
        other = "새봄, 방한 관광객 대상 고객 경험 강화"
        restated = ("관광객을 겨냥한 서비스 확대를 발표했다. "
                    "플래그십 매장 ‘테스트 서울’의 올해 1월 1일부터 12월 20일까지 외국인 매출은 전년 동기 대비 80.0% 증가했다.")
        key = self.assert_one_release((title, row), (other, restated), "outlet_sales")
        self.assertEqual(m.reported_market_event(title, row, DAY), key)
        for source, replacement in (("서울", "부산"), ("80%", "88%"), ("20일", "21일"), ("20일", "31일"),
                                    ("외국인", "내국인"), ("증가", "감소"), ("전년비", "전월비")):
            self.assertNotEqual(m.reported_market_event(title, row.replace(source, replacement), DAY), key)
        self.assertNotEqual(m.reported_market_event(title + " 매출 정정", row, DAY), key)
        self.assertNotEqual(m.reported_market_event(title, row, "2026-11-26"), key)
        self.assertFalse(m.reported_market_event(title, row + " " + row.replace("80%", "83%"), DAY))
        self.assertFalse(m.reported_market_event(title, "", DAY))
        self.assertEqual(m.assess(other, restated)["disposition"], "exclude")

    def test_box_office_and_product_counts_need_independent_issuer_evidence(self):
        cases = (
            ("해외 영화 개봉 12일 만에 2조원 넘게 벌었다",
             "새 영화가 세계 개봉 12일 만에 누적 매출액 15억 달러를 넘어섰다."),
            ("새 간식, 출시 한 달 만에 200만봉 판매",
             "신제품 판매량이 200만 봉지를 돌파했다. 소비자가 기준 매출은 36억원으로 집계됐다."),
            ("한국 관광객 고객 경험 확대", "현지 플래그십 매장의 외국인 매출은 전년비 80% 증가했다."),
        )
        for title, body in cases:
            with self.subTest(title=title):
                self.assertTrue(m.non_catalyst_context(title, body))
                self.assertEqual(m.assess(title, body)["disposition"], "exclude")
                for action in ("공급계약 체결", "영업익 발표", "수출 규제", "가이던스 하향"):
                    self.assertFalse(m.non_catalyst_context(title + " " + action, body))
                for action in ("공급계약을 체결했다.", "분기 매출은 500억원으로 늘었다."):
                    self.assertFalse(m.non_catalyst_context(title, body + " " + action))
        self.assertFalse(m.non_catalyst_context("완성차 출시 첫 달 200만대 판매", "신제품 판매가 급증했다."))

    def test_weekly_preview_is_about_the_forthcoming_release_not_the_old_rate(self):
        title = "주간 뉴욕증시, 12월 FOMC 의사록 주목"
        release = "투자자들은 30일 공개되는 12월 FOMC 의사록을 주목하고 있다."
        history = "연준은 지난 회의에서 기준금리를 0.25%포인트 인상했다."
        forward = "시장은 내년 1월 금리 인상 가능성을 85%로 반영하고 있어 이번 의사록에 관심이 크다."
        source = " ".join((release, history, forward))
        self.assertEqual(q.primary_headline_measure_core(title, source), release + " " + forward)
        for altered in ("공개된", "공개되지 않는", "당초 공개될", "연기된"):
            self.assertNotIn(forward, q.primary_headline_measure_core(title, source.replace("공개되는", altered)))
        self.assertNotIn(forward, q.primary_headline_measure_core(title, source.replace("12월", "9월")))

    def test_bsi_outlook_requires_correct_forward_quarter(self):
        title = "회계사들 내년 1분기 경기 개선 전망"
        lead = "회계사들은 내년 1분기 경기 개선 폭이 제한될 것으로 전망했다."
        history = "설문조사에서 올해 4분기 현황 BSI는 97로 하락했다."
        outlook = "내년 1분기 전망 BSI는 102로 전기 대비 11포인트 하락했다."
        source = " ".join((lead, history, outlook))
        self.assertEqual(q.primary_headline_measure_core(title, source), lead + " " + outlook)
        for period in ("올해 1분기", "내년 2분기"):
            self.assertNotIn("102", q.primary_headline_measure_core(title, source.replace(outlook, outlook.replace("내년 1분기", period))))

    def test_unconfirmed_agency_rumour_does_not_inherit_old_profit(self):
        title = "배우 소속사 떠나나…결별설에 결정된 사항 없다"
        body = ("배우의 전속 계약과 관련해 소속사는 확정된 바는 없다고 밝혔다. "
                "매니지먼트 회사의 영업이익은 2021년 40억원에서 2023년 15억원으로 줄었다.")
        self.assertIn("unconfirmed_talent", m.non_catalyst_context(title, body))
        self.assertEqual(m.assess(title, body)["disposition"], "exclude")
        self.assertFalse(m.non_catalyst_context("엔터사 전속 계약 해지 확정 공시", body))

    def test_disclosure_uses_exact_price_after_nearest_eok_headline(self):
        title = "나래전기, 3729억원 규모 X2 변압기 계약"
        deal = "나래전기는 가상전력과 'X2 변압기 4차 공급' 계약을 체결했다고 26일 공시했다."
        amount = "계약금액은 3728억7400만원으로 지난해 연결 매출액의 6.4%에 해당한다."
        body = deal + " " + amount
        alt = "나래전기 X2 변압기 공급계약 체결"
        key = self.assert_one_release((title, body), (alt, body.replace("3728억7400만", "3728.74억")),
                                      "priced_disclosure")
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), body)
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, body)), telegram_core_fact=deal)))
        for old, new in (("7400만", "7500만"), ("가상전력", "다른전력"), ("26일", "25일"),
                         ("4차", "5차"), ("계약금액은", "누적 수주액은"), ("공시했다", "전망했다")):
            self.assertNotEqual(key, m.source_event_identity(item((title, body.replace(old, new)))))
        for wrong in (title.replace("X2", "X3"), title.replace("3729", "3829"), title + " 해지",
                      title.replace("억원", "억달러"), title + " 정정", title + " 추가 수주"):
            self.assertFalse(m.priced_disclosure(wrong, body, DAY))

    def test_financing_withdrawal_includes_replacement_not_just_cancellation(self):
        title = "나래, 103억 유상증자 철회…최대주주 대상 60억 CB 발행"
        first = "나래가 103억원 유상증자를 자진 철회했다."
        next_action = "회사는 철회 당일 최대주주를 상대로 60억원 전환사채(CB) 발행을 결의했다."
        self.assertEqual(q.primary_headline_measure_core(title, first + " " + next_action), first + " " + next_action)
        for wrong in (next_action.replace("60억", "70억"), next_action.replace("회사는", "다른 회사는"),
                      next_action.replace("결의했다", "검토했다"), next_action.replace("철회 당일", "지난해")):
            self.assertNotIn(wrong, q.primary_headline_measure_core(title, first + " " + wrong))

    def test_annual_launch_total_not_a_single_spaceport_history(self):
        title = "中 올해 궤도 로켓 발사 99회 신기록"
        new = "중국은 26일 로켓을 발사해 상업용 위성 12개를 궤도에 진입시켰다."
        total = "집계 결과 이날 궤도 발사는 99회째로 나타났다."
        port = "해당 우주항은 지금까지 31회 발사를 통해 181개 위성을 궤도에 진입시켰다."
        body = " ".join([new, total, port])
        self.assertEqual(q.primary_headline_measure_core(title, body), new + " " + total)
        self.assertNotIn(total, q.primary_headline_measure_core(title.replace("99회", "199회"), body))
        self.assertNotIn(total, q.primary_headline_measure_core(title.replace("中", "美"), body))

    def test_scheduled_program_needs_both_time_and_preview(self):
        title = "[경제TV] 배당락 이후 증시 자금 어디로 갈까"
        body = ("마켓 리포트(27일 오후 6시 30분) 주주환원 정책을 짚어본다. "
                "증시 코너에서는 삼성전자 배당락 전후 수급과 내년 매수 타점을 진단한다.")
        for mode in ("live", "preopen"):
            with patch.dict(os.environ, RADAR_RUN_MODE=mode):
                self.assertIn("scheduled_market_program", m.non_catalyst_context(title, body))
                self.assertFalse(m.non_catalyst_context("[경제TV] 삼성전자 배당 결정 공시", body))
                self.assertFalse(m.non_catalyst_context(title, body.split(") ")[1]))
                self.assertFalse(m.non_catalyst_context(title, "27일 오후 6시 이사회에서 배당을 결의했다."))

    def test_hbm_launch_keeps_named_stack_not_competitor_share(self):
        title = "SK, 첫 HBM4E 양산 발표…차세대 메모리 경쟁"
        fact = "SK하이닉스는 HBM4E 8단 제품의 개발을 완료하고 양산에 돌입한다고 26일 밝혔다."
        body = fact + " " + SHARE[1]
        alert = dict(item((title, body)), korean_business_news=True, telegram_core_fact=SHARE[1])
        key = m.source_event_identity(alert)
        self.assertIn(":hbm_production:", key)
        self.assertEqual(q.verified_alert_core(alert, title), fact)
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(alert))
        other = item(("SK하이닉스, HBM4E 8단 양산 개시", fact.replace("돌입", "착수")), "https://news.example/b")
        other["published"] = "2026-12-27T01:00:00+09:00"
        self.assertEqual(key, m.source_event_identity(other))
        with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
            tg.record_seen_alerts([dict(alert, telegram_core_fact=fact)], NOW)
        fresh, blocked = tg.filter_alerts_for_run_mode([other], NOW + dt.timedelta(hours=9), True)
        self.assertEqual((len(fresh), len(blocked)), (0, 1))
        for old, new in (("8단", "12단"), ("26일", "25일"), ("SK하이닉스", "삼성전자"),
                         ("HBM4E", "HBM4"), ("돌입한다고", "돌입하지 않는다고")):
            self.assertNotEqual(key, m.source_event_identity(item((title, fact.replace(old, new)))))
        for wrong in ("SK, HBM4 양산", "SK, HBM4E 12단 양산", "삼성전자 HBM4E 양산", "SK, HBM4E 양산 연기"):
            self.assertFalse(m.hbm_production_observation(wrong, fact, DAY))

    def test_generation_headline_resolves_from_dated_source_after_page_controls(self):
        direct = item(("SK하이닉스, HBM4E 8단 양산", "SK하이닉스는 26일 HBM4E 8단 제품 양산에 돌입했다."))
        key = m.source_event_identity(direct)
        self.assertIn(":hbm_production:", key)
        controls = "인쇄\n폰트크기\n가\n공유하기\n" * 8
        fact = "SK하이닉스는 7세대 HBM인 HBM4E 8단 제품 개발을 완료하고 양산을 시작한다고 26일 밝혔다."
        rival = "삼성전자는 내년 상반기 HBM4E 양산에 돌입하고 하반기에는 생산량을 확대할 방침이다."
        body = controls + "SK하이닉스가 7세대 고대역폭메모리 양산을 시작했다.\n" + fact + " " + rival
        for title in ("[기획] SK, 7세대 첫 양산…HBM 주도권", "SK하닉, 7세대 고대역폭메모리 첫 양산",
                      "SK하이닉스, 차세대 메모리 양산", "HBM4E 8단 양산 개시", "SK, HBM 4E 8단 양산"):
            with self.subTest(title=title):
                alert = dict(item((title, body), "https://another.example/production"),
                             korean_business_news=True, telegram_core_fact=rival)
                self.assertEqual(m.source_event_identity(alert), key)
                self.assertEqual(q.primary_headline_measure_core(title, body, DAY), fact)
                self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(alert))
        for title in ("SK, 6세대 HBM 양산", "SK, HBM4 8단 양산", "삼성전자, 7세대 첫 양산",
                      "SK, 7세대 HBM 양산 중단", "SK, 7세대 HBM 양산 재개", "SK, 7세대 HBM 양산 가격 공개"):
            self.assertFalse(m.hbm_production_observation(title, body, DAY))
        title = "SK, 7세대 HBM 첫 양산"
        for altered in (body.replace("26일", "1일"), body.replace("26일", "이날"),
                        body.replace("양산을 시작한다고", "양산을 검토한다고"),
                        body + " " + fact.replace("8단", "12단"), body.replace("8단", "8단과 12단")):
            self.assertFalse(m.hbm_production_observation(title, altered, DAY))

    def test_generation_report_and_different_headline_share_seen_history(self):
        variant = ("SK, 7세대 첫 양산…HBM 최강 굳히기",
                   "공유\n크게\n작게\n" * 8 +
                   "SK하이닉스는 7세대 HBM인 HBM4E 8단 제품 개발을 완료하고 양산을 시작한다고 26일 밝혔다.")
        original = ("SK하이닉스, HBM4E 8단 양산", "SK하이닉스는 26일 HBM4E 8단 제품 양산에 돌입했다.")
        for first, second in ((variant, original), (original, variant)):
            with tempfile.TemporaryDirectory() as folder, patch.object(tg, "SEEN_PATH", Path(folder) / "seen.json"):
                with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
                    tg.record_seen_alerts([item(first)], NOW)
                fresh, blocked = tg.filter_alerts_for_run_mode(
                    [item(second, "https://other.example/launch")], NOW + dt.timedelta(minutes=5), True)
                self.assertEqual((len(fresh), len(blocked)), (0, 1))

    def test_stack_comparison_is_not_a_second_launch(self):
        direct = item(("SK하이닉스, HBM4E 8단 양산", "SK하이닉스는 26일 HBM4E 8단 제품 양산에 돌입했다."))
        title = "적층 단수 조정으로 HBM 생산 50% 늘려"
        detail = "이날 SK하이닉스의 HBM4E 발표에서 새로 양산하는 제품이 12단(48GB)이 아닌 8단(32GB)이라는 점이다."
        calculation = "같은 수량으로 12단 대신 8단을 생산하면 산술적으로 HBM을 50% 더 확보할 수 있다."
        body = "SK하이닉스가 26일 HBM4E(7세대) 조기 양산을 발표했다. " + detail + " " + calculation
        follow = item((title, body), "https://other.example/analysis")
        identity = m.source_event_identity(direct)
        self.assertIn(":hbm_production:", identity)
        self.assertEqual(m.source_event_identity(follow), identity)
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), detail + " " + calculation)
        self.assertEqual(q.alert_dedup_key(follow), q.alert_dedup_key(direct))
        for old, new in (("26일", "25일"), ("8단", "16단"), ("이 아닌", "과"), ("조기 양산", "양산 철회"),
                         ("이날 SK하이닉스", "이날 삼성전자")):
            self.assertNotEqual(identity, m.source_event_identity(item((title, body.replace(old, new)))))
        for action in ("신규 공급계약", "출하", "양산 연기", "양산 취소", "수주", "증설"):
            self.assertNotEqual(identity, m.source_event_identity(item((title + " " + action, body))))
        with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
            tg.record_seen_alerts([direct], NOW)
        fresh, blocked = tg.filter_alerts_for_run_mode([follow], NOW, True)
        self.assertEqual((len(fresh), len(blocked)), (0, 1))

    def test_hbm_new_priced_contract_is_not_a_launch_rewrite(self):
        old = ("SK하이닉스, HBM4E 8단 양산", "SK하이닉스는 26일 HBM4E 8단 제품 양산에 돌입했다.")
        title = "SK하이닉스 HBM4E 8단 신규 공급계약 체결"
        contract = "SK하이닉스는 26일 고객사와 HBM4E 8단 제품을 1조원에 공급하는 계약을 체결했다고 공시했다."
        self.assertFalse(m.same_headline_event(title, old[0], contract, old[1]))
        self.assertFalse(m.same_headline_event(old[0], title, old[1], contract))
        for prior, current in (("preopen", "live"), ("live", "preopen")):
            with patch.dict(os.environ, RADAR_RUN_MODE=prior):
                tg.record_seen_alerts([item(old)], NOW)
            with patch.dict(os.environ, RADAR_RUN_MODE=current):
                candidate = item((title, contract + " " + old[1]), "https://other.example/contract")
                fresh, blocked = tg.filter_alerts_for_run_mode([candidate], NOW, current == "live")
                self.assertEqual((len(fresh), len(blocked)), (1, 0))

    def test_hbm_receipt_lookup_requires_matched_prior_delivery(self):
        proofs = [p for p in m.verified_event_aliases() if p["message_id"] in (6280, 6286)]
        self.assertEqual(len(proofs), 2)
        self.assertEqual(len({p["source_event_identity"] for p in proofs}), 1)
        self.check_delivery_proofs(proofs, "2026-12-27T17:35+09:00")

    def test_schedule_and_booking_need_distinct_verified_receipts(self):
        proofs = [p for p in m.verified_event_aliases() if p["message_id"] == 6317]
        self.assertEqual({p["source_event_identity"].split(":")[2] for p in proofs},
                         {"capacity_booking", "project_schedule"})
        self.check_delivery_proofs(proofs, "2026-12-28T14:23:56+09:00")

    def check_delivery_proofs(self, proofs, received):
        for p in proofs:
            key = "event:" + tg.digest_seen(p["source_event_identity"])
            prior = dict(link=p["link"], title=p["source_title"], first_seen_kst=received,
                         source_body_digest=p["source_body_digest"], lanes={"live": received})
            for edits in (dict(source_body_digest="0"*64), dict(title="다른 기사"), dict(link="https://news.example/other"),
                          dict(first_seen_kst="2026-12-26T17:35+09:00")):
                state = {"seen": {"old": dict(prior, **edits)}}
                tg.migrate_seen_verified_event_aliases(state)
                self.assertNotIn(key, state["seen"])
            state = {"seen": {"old": prior}}
            tg.migrate_seen_verified_event_aliases(state)
            self.assertEqual(state["seen"][key]["event_alias_evidence_message_id"], p["message_id"])
            self.assertEqual(state["seen"][key]["lanes"], prior["lanes"])

    def test_market_lead_beats_background_data(self):
        cases = [
            ("KT·한화 우주사업 수장 잇단 퇴진", "KT와 한화의 우주사업 수장들이 잇따라 물러났다. "
             "KT 위성사업 대표에 이어 한화 우주사업총괄 부사장도 보직에서 해임된 것으로 확인됐다."),
            ("中 배터리·태양광 공급과잉에 제동", "중국 정부가 내년부터 배터리와 태양광 산업의 생산능력 조절을 본격화한다. "
             "배터리 수출에 적용해 온 세금 환급을 폐지하고 태양광 생산설비에 대한 에너지 효율 기준을 강화한다."),
            ("수출 증가 전망…반도체 의존도 심화", "한국무역협회의 수출산업경기전망조사(EBSI)에 따르면 내년 1분기 EBSI는 101.7로 집계됐다. "
             "특히 반도체(143.3)는 7분기 연속 가장 높은 전망지수를 기록했다."),
        ]
        for title, facts in cases:
            with self.subTest(title=title):
                body = facts + " 지난해 우주 인프라 투자 규모는 2조원을 넘어섰다."
                self.assertEqual(q.primary_headline_measure_core(title, body, DAY), facts)
        self.assertNotIn(cases[0][1], q.primary_headline_measure_core(cases[0][0] + " 부인", cases[0][1], DAY))
        self.assertNotIn("143.3", q.primary_headline_measure_core("자동차 수출 전망", cases[2][1], DAY))

    def test_policy_and_survey_keep_comparators(self):
        facility = "금융중개지원대출은 총한도 30조원을 유지하되 통화정책 수단으로서의 기능을 강화하는 방향으로 개편한다."
        inflation = "한국은행이 내년 물가상승률이 목표 수준인 2%를 웃돌 것으로 전망했다."
        title = "한은, 내년 물가·금융안정에 방점…30조 금융중개지원대출 개편"
        body = inflation + " " + facility
        self.assertEqual(q.primary_headline_measure_core(title, body), body)
        self.assertNotIn(facility, q.primary_headline_measure_core(title.replace("30조", "40조"), body))
        survey = ("유럽 경제학자 설문조사에서 응답자의 60% 이상은 국가부채 위기를 최대 위협으로 꼽았다. "
                  "인플레이션을 위협으로 지목한 응답자(49%)보다 높은 비율이다.")
        self.assertEqual(q.primary_headline_measure_core("물가보다 무서운 국가부채", survey), survey)

    def test_caption_repetition_preserves_changes_and_qualifiers(self):
        first = "이스라엘이 6개월 만에 레바논 수도 베이루트 일대를 공습해 친이란 무장단체 헤즈볼라의 2인자를 제거했다."
        second = "이스라엘군은 6월 휴전 이후 처음으로 베이루트 일대를 공습해 친이란 무장단체 헤즈볼라의 2인자이자 군사령관인 빌랄 아부 이사를 제거했다."
        body = first + " " + second
        self.assertEqual(q.repeated_lead_and_caption(body), (second, first))
        title = "이스라엘, 6개월 만에 베이루트 일대 공습…헤즈볼라 2인자 제거"
        alert = dict(item((title, body)), korean_business_news=True)
        self.assertEqual(q.verified_alert_core(alert, title), second)
        self.assertFalse(q.repeated_lead_and_caption(body.replace("6월", "7월")))
        self.assertFalse(q.repeated_lead_and_caption(body.replace("처음으로", "다만 예상을 깨고")))
        self.assertFalse(q.repeated_lead_and_caption(body.replace("이스라엘군", "다른 세력")))

    def test_agency_survey_is_one_release_across_metrics_and_delivery_lanes(self):
        first = item(("벤처기업 작년 매출 128조원·고용 41만명",
                      "중기부가 발표한 벤처기업정밀실태조사에 따르면 지난해 기준 벤처기업은 "
                      "2만3천456개사이고, 총매출액은 128조5천억원으로 전년보다 3% 늘었다. "
                      "벤처기업의 총종사자 수는 41만명으로 증가했다."))
        other = item(("국내 벤처, 평균 매출 증가…순이익 흑자 전환",
                      "중소벤처기업부의 2026년 벤처기업·소셜벤처 실태조사 결과다. "
                      "2025년 기준 벤처기업 2만3456개사의 총매출은 128.5조원으로 집계됐다. "
                      "기업당 평균 매출액은 54억7000만원으로 늘었다. 평균 순이익도 흑자로 전환했다."),
                     "https://other.example/survey")
        key = m.source_event_identity(first)
        self.assertIn(":public_survey:", key)
        self.assertEqual(q.alert_dedup_key(first), q.alert_dedup_key(other))
        self.assertEqual(key, m.source_event_identity(dict(other, published="2026-12-27T02:00:00+09:00")))
        for entry, term in [(first, "41만명"), (other, "54억7000만원")]:
            core = q.primary_headline_measure_core(entry["source_title"], entry["source_body"], NOW.isoformat())
            self.assertIn(term, core)
            self.assertIn("총매출", core)
            self.assertNotIn("소셜벤처", core)
        with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
            tg.record_seen_alerts([first], NOW)
        fresh, blocked = tg.filter_alerts_for_run_mode([other], NOW, True)
        self.assertEqual((len(fresh), len(blocked)), (0, 1))
        for old, new in (("2025년 기준", "2024년 기준"), ("2만3456", "2만3457"), ("128.5", "129.5"),
                         ("중소벤처기업부", "민간연구소"), ("실태조사", "실태조사 수정치")):
            revised = dict(other, source_body=other["source_body"].replace(old, new))
            self.assertNotEqual(key, m.source_event_identity(revised))
        for title in ("소셜벤처 매출 사상 최대", "정정 벤처기업 평균매출 변경", "벤처기업 매출 전망 상향"):
            self.assertNotEqual(key, m.source_event_identity(dict(first, source_title=title)))
        self.assertNotEqual(key, m.source_event_identity(dict(first, body_verified=False)))

    def test_completed_deal_and_conditional_payment_are_kept_together(self):
        title = "[외신]한빛, 안과질환 치료제 업체 인수 완료…주가 상승"
        deal = "외신에 따르면 한빛은 새봄바이오 인수를 완료했다고 발표했다."
        price = "선지급 인수대금은 22억원으로 향후 허가 성과에 따라 추가 지급금이 발생할 수 있다."
        self.assertEqual(q.primary_headline_measure_core(title, deal + " " + price, DAY), deal + " " + price)
        for body in (deal.replace("한빛", "다른회사") + " " + price, deal + " 다른 거래도 소개됐다. " + price):
            self.assertNotIn("22억원", q.primary_headline_measure_core(title, body, DAY))

    def test_permanent_ceasefire_stance_does_not_replace_temporary_dates(self):
        title = '러 외무 "우크라 영구 휴전 불가…협상 중에도 군사작전 계속"'
        stance = "러시아 외무장관은 우크라이나와 영구 휴전에는 동의하지 않겠다는 입장을 재확인했다."
        dates = "미국 중재로 추진되는 임시 휴전 중 두 번째 휴전이 오는 31일부터 내년 1월 2일 발효된다."
        self.assertEqual(q.primary_headline_measure_core(title, stance + " " + dates, DAY), stance + " " + dates)
        for other in (dates.replace("발효된다", "발효될 수 있다"), dates + " " + dates.replace("2일", "5일")):
            self.assertNotIn("31일부터", q.primary_headline_measure_core(title, stance + " " + other, DAY))

    def test_one_monthly_financing_release_across_stock_bond_and_total_angles(self):
        total = "26일 금융감독원에 따르면 11월 중 주식 및 회사채 공모발행액은 32조1595억원으로 집계됐다."
        detail = " 주식 발행액은 2조9562억원으로 전월 대비 76.1% 늘었다. 회사채 발행액은 29조2033억원으로 전월 대비 8.2% 감소했다."
        first = ("11월 주식 발행액 76.1% 증가", total + detail)
        other = ("11월 주식·회사채 조달 32.1조…전월 대비 4.0% 감소",
                 "26일 금감원이 발표한 '11월 중 기업의 직접금융 조달실적'에 따르면 지난달 주식과 회사채 공모 발행액은 총 32조1595억원으로 감소했다.")
        key = self.assert_one_release(first, other, "institutional_release")
        bond = ("기업 자금조달 4% 감소…회사채 발행 줄어", total.replace(" 및 ", "·"))
        self.assertEqual(key, m.source_event_identity(item(bond)))
        core = q.primary_headline_measure_core(*first, DAY)
        for term in ("32조1595억원", "76.1%", "8.2%"):
            self.assertIn(term, core)
        self.assertEqual(len(m.monthly_issuance_release(first[0], first[1].replace("9562", "9550"), DAY)[1]), 1)
        for old, new in (("26일", "25일"), ("1595", "1596"), ("11월", "10월"), ("금감원", "거래소"), ("발표", "정정 발표")):
            self.assertNotEqual(key, m.source_event_identity(item((other[0], other[1].replace(old, new)))))

    def test_survey_edition_is_not_the_sales_reference_year(self):
        first = ("우주항공산업 매출 13조 돌파…발사체 제작 급증",
                 "26일 우주항공청이 발표한 '우주산업 및 항공제조산업 실태조사'에 따르면, "
                 "지난해 국내 우주항공산업 기업 매출액은 13조4319억원으로 전년 대비 19.9% 증가했다.")
        other = ("작년 국내 우주항공산업 매출 13.4조…전년 대비 19.9% 증가",
                 "우주항공청은 26일 '2026년 우주산업·항공제조산업 실태조사' 결과를 발표했다. "
                 "조사에 따르면 2025년 국내 우주산업·항공제조산업 기업의 전체 매출은 13조4319억원을 기록했다.")
        key = self.assert_one_release(first, other, "institutional_release")
        for old, new in (("2025년", "2024년"), ("2026년", "2025년"), ("26일", "25일"),
                         ("우주항공청", "통계청"), ("4319", "4320"), ("항공제조", "항공수출"),
                         ("발표했다", "수정 발표했다")):
            with self.subTest(change=new):
                self.assertNotEqual(key, m.source_event_identity(item((other[0], other[1].replace(old, new)))))
        self.assertNotEqual(key, m.source_event_identity(item((first[0], first[1].replace("지난해", "올해")))))

    def test_survey_headline_threshold_is_not_a_second_exact_total(self):
        title = "벤처기업 매출 128조원 돌파"
        row = ("중기부가 발표한 벤처기업정밀실태조사 결과다. 지난해 기준 벤처기업 2만3456개사를 조사했다. "
               "지난해 벤처기업의 총매출은 128조5000억원으로 전년 대비 증가했다.")
        headline = "국내 벤처기업의 총매출이 128조원을 돌파했다. "
        self.assert_one_release((title, row), ("벤처기업 매출 성장", headline + row), "public_survey")
        self.assertIn("128조5000억원", q.primary_headline_measure_core(title, headline + row, DAY))
        for extra in (headline.replace("128조", "130조"), "총매출은 127조원으로 확인됐다. "):
            self.assertFalse(m.public_survey_observation(title, extra + row, DAY))
        self.assertFalse(m.public_survey_observation(title, headline + row.split("지난해 벤처기업의")[0], DAY))

    def test_named_meeting_rewrite_keeps_a_later_vote_or_another_session(self):
        title = "정부, 주가 누르기 방지 기준 마련…물납 검토"
        agenda = ("정부가 주가 누르기 적용에서 제외할 기업의 배당 확대와 자사주 소각 노력을 평가하기로 했다. "
                  "정부는 상장주식 물납도 검토한다.")
        meeting = "재정경제부는 26일 '주가 누르기 방지 전문가 태스크포스(TF)' 첫 회의를 주재했다."
        other = "주가 누르기 예외기준 엄격 설정…배당 평가"
        rewrite = "재정경제부 1차관은 26일 ‘주가 누르기 방지 전문가 TF’ 1차 회의를 열고 기준을 논의했다."
        key = self.assert_one_release((title, agenda + " " + meeting), (other, rewrite), "policy_meeting")
        self.assertEqual(q.primary_headline_measure_core(title, title + "\n" + agenda + " " + meeting, DAY), agenda)
        for attr, changed in (("1차 회의", "2차 회의"), ("26일", "25일"), ("재정경제부", "금융위원회"),
                              ("방지", "대응"), ("열고", "취소하고")):
            self.assertNotEqual(key, m.source_event_identity(item((other, rewrite.replace(attr, changed)))))
        for action in (" 시행령 의결", " 입법예고", " 공포", " 기준 확정"):
            self.assertNotEqual(key, m.source_event_identity(item((title + action, meeting))))

    def test_price_survey_matches_only_one_publisher_independent_observation(self):
        title = "美 기업 가격 인상에 고물가 우려"
        cohort = "듀크대와 리치먼드·애틀랜타 연방준비은행의 기업 CFO 설문조사에서 올해 평균 가격 인상률은 "
        row = cohort + "1분기 3.6%에서 11월 6%로 높아졌다."
        other = cohort + "1분기에 평균 3.6%로 집계됐으나 지난달에는 6.0%로 올랐다."
        key = self.assert_one_release((title, row), ("미국 기업들 가격 인상 지속", other), "public_survey")
        context = "미국 기업들의 가격 인상은 물가 안정의 변수가 될 수 있다."
        self.assertEqual(q.primary_headline_measure_core(title, row + " " + context, DAY), row + " " + context)
        self.assertEqual(q.primary_headline_measure_core("미국 기업 가격 인상 지속", row, DAY), row)
        for old, new in (("3.6%", "3.2%"), ("11월", "10월"), ("6%로", "7%로"), ("듀크대", "타 연구원"),
                         ("가격 인상률", "임금 인상률"), ("리치먼드", "다른 지역")):
            self.assertNotEqual(key, m.source_event_identity(item((title, row.replace(old, new)))))
        self.assertNotEqual(key, m.source_event_identity(item((title + "…연준 금리 동결", row))))

    def test_in_house_production_does_not_use_old_earnings_as_the_lead(self):
        title = "나래전자, 핵심 부품 자체 생산…원가 절감"
        previous = "나래전자의 지난해 3분기 매출은 전년보다 64% 늘었다."
        permit = "나래전자는 부품 자체 생산을 위한 변경허가를 획득했다."
        estimate = "회사는 해당 제품을 자체 생산하면 제조원가를 약 40% 절감할 수 있을 것으로 예상한다."
        body = " ".join((previous, permit, estimate))
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), permit + " " + estimate)
        self.assertNotIn(estimate, q.primary_headline_measure_core(title, body.replace("획득했다", "신청했다"), DAY))
        self.assertNotIn(estimate, q.primary_headline_measure_core(title, body.replace("나래전자는", "다른회사는"), DAY))
        self.assertNotIn(estimate, q.primary_headline_measure_core(title + " 허가 취소", body, DAY))

    def test_household_filing_example_is_not_a_corporate_tax_change(self):
        title = "외국인 근로자도 연말정산, 단일세율 선택하면 공제 제외"
        body = ("국세청은 외국인 근로자 연말정산 유의사항을 안내했다. "
                "19% 단일세율을 선택할 수 있다. 근로소득 2억원이면 결정세액은 3800만원이다.")
        self.assertEqual(m.assess(title, body)["reason"], "personal_tax_filing_guide_without_market_change")
        for change in ("배당소득 분리과세", "반도체 투자 세액공제", "기업 법인세 인하", "세법 개정안 국회 통과"):
            self.assertFalse(m.non_catalyst_context(change + " 및 " + title, body))

    def test_unnamed_probe_requires_identifiable_issuer_or_exchange_action(self):
        title = "수사 당국, 회계부정 혐의 코스닥 상장사 압수수색"
        body = "코스닥 상장사 H사는 매출을 부풀린 혐의를 받는다. 앞서 5억원의 과징금이 부과됐다."
        self.assertEqual(m.assess(title, body)["reason"], "anonymous_issuer_investigation_without_market_action")
        for name in ("한빛전자", "H사(123456)", "H사 거래정지", "H사 상장적격성 심사"):
            self.assertFalse(m.non_catalyst_context(title, body.replace("H사", name)))

    def test_closing_print_does_not_depend_on_the_publishers_session_verb(self):
        title = "코스피, 장 막판 낙폭 키우며 5130선 후퇴"
        first = "26일 코스피가 반도체주 약세로 하락했다. 한국거래소에 따르면 이날 코스피는 전 거래일보다 2.05% 내린 5139.09에 거래를 마쳤다."
        alt = "코스피 2% 하락해 5130선 마감"
        second = "26일 한국거래소에 따르면 코스피 지수는 전 거래일 대비 107.34p(2.05%) 내린 5,139.09에 장을 마감했다."
        key = self.assert_one_release((title, first), (alt, second), "krx_index_print")
        self.assertIn("5139.09", q.primary_headline_measure_core(title, first, DAY))
        for verb in ("장을 마쳤다", "거래를 마쳤다", "거래를 마감했다", "마감했다"):
            self.assertEqual(key, m.source_event_identity(item((alt, second.replace("장을 마감했다", verb)))))
        for verb in ("장을 시작했다", "거래를 시작했다", "개장했다"):
            opening = second.replace("장을 마감했다", verb)
            self.assertEqual(m.korean_index_snapshot("코스피 하락 출발", opening, DAY)[0][1], "open")
            self.assertFalse(m.korean_index_snapshot(alt, opening, DAY))
        for a, b in (("26일", "25일"), ("5139.09", "5139.10"), ("2.05%", "2.06%"), ("코스피", "코스닥")):
            self.assertNotEqual(key, m.source_event_identity(item((title, first.replace(a, b)))))
        self.assertFalse(m.korean_index_snapshot("정정 " + alt, second, DAY))
        for outlook in ("박스피 갇힌 코스피, 11월 연말 랠리 올까?", "코스피 5500선 돌파 가능할까",
                        "코스피 수급 분석…외국인 순매도 배경"):
            self.assertFalse(m.korean_index_snapshot(outlook, second, DAY))
            self.assertNotEqual(key, m.source_event_identity(item((outlook, second))))
        wire = "26일 코스피가 하락했다. 이날 코스피 지수는 전장보다 107.34포인트(2.05%) 내린 5,139.09로 장을 마감했다."
        self.assertEqual(key, m.source_event_identity(item(("반도체 약세에 코스피 2%↓(종합)", wire))))
        for old, new in (("107.34", "100.00"), ("107.34포인트(2.05%)", "2.05%"),
                         ("26일", "25일"), ("장을 마감했다", "거래를 시작했다")):
            self.assertFalse(m.korean_index_snapshot(title, wire.replace(old, new), DAY))

    def test_reverse_point_notation_matches_the_previous_live_close(self):
        first = ("코스피 반도체 약세에 하락", "26일 한국거래소에 따르면 코스피 지수는 전 거래일 대비 107.34p(2.05%) 내린 5,139.09에 장을 마감했다.")
        title = "반도체 규제 예고에 코스피, 2% 하락 5100선 마감"
        body = "26일 한국거래소에 따르면 이날 코스피는 2.05%(107.34P) 하락한 5139.09에 거래를 마쳤다."
        key = self.assert_one_release(first, (title, body), "krx_index_print")
        self.assertIn("5139.09", q.primary_headline_measure_core(title, body, DAY))
        for change in ("107.34포인트", "107.34p"):
            self.assertEqual(key, m.source_event_identity(item((title, body.replace("107.34P", change)))))
        for old, new in (("107.34P", "101.34P"), ("(107.34P)", ""), ("26일", "25일"),
                         ("마쳤다", "시작했다"), ("2.05%", "2.15%"), ("하락한", "상승한")):
            self.assertFalse(m.korean_index_snapshot(title, body.replace(old, new), DAY))

    def test_list_removal_prefers_the_named_action_over_supply_background(self):
        title = "美국방부, ABCD 군사기업 명단서 제외…메모리주 약세"
        action = "미국 국방부가 메모리 업체(ABCD)를 군사기업 명단에서 제외했다."
        limit = "다만 ABCD 반도체에 대한 연방정부 조달 제한은 여전히 유지된다."
        body = action + " " + limit + " 데이터센터 수요 증가로 메모리 공급이 부족하다."
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), action + " " + limit)
        for other in (title.replace("ABCD", "EFGH"), title + " 검토", title + " 부인"):
            self.assertNotIn(action, q.primary_headline_measure_core(other, body, DAY))

    def test_ny_close_does_not_lead_with_a_wire_photo_credit(self):
        title = "뉴욕증시, 기술주 약세에 하락…나스닥 0.38%↓"
        lead = "뉴욕증시는 기술주 약세로 하락했다."
        photo = "뉴욕/로이터연합뉴스" + lead
        move = ("25일 뉴욕증권거래소에서 다우지수는 전 거래일 대비 0.11% 하락한 5만481.92에 마감했다. "
                "S&P500지수는 0.16% 내린 7418.97, 나스닥지수는 96.52포인트(0.38%) 하락한 2만5090.63에 거래를 마쳤다.")
        self.assertEqual(q.normalized_article_sentence(photo), lead)
        self.assertEqual(q.primary_headline_measure_core(title, photo + " " + move, DAY), move)
        for other in (title.replace("↓", "↑"), title.replace("0.38", "0.39"), title + " 장중"):
            self.assertNotEqual(q.primary_headline_measure_core(other, move, DAY), move)

    def test_survey_reprint_checks_measures_not_just_topic_or_headline_angle(self):
        title = "기업 R&D 투자 반등…기업 규모별 온도차"
        sample = "한국산업기술진흥협회는 26일 기업 500개사를 대상으로 한 '2027년 연구개발전망조사' 결과를 발표했다."
        first = sample + " 내년 전체 투자 전망지수(RSI)는 102.4, 인력 RSI는 99.0으로 집계됐다."
        alt = "기업 연구개발 인력 채용은 감소 전망"
        second = ("한국산업기술진흥협회가 26일 발표한 ‘2027년 연구개발 전망조사’에 따르면 기업 500개사의 투자 전망지수(RSI)는 102.40으로 집계됐다. "
                  "정보통신 업종의 인력 RSI는 90.0으로 나타났다. 내년 인력 RSI는 99로 집계됐다.")
        key = self.assert_one_release((title, first), (alt, second), "institutional_release")
        core = q.primary_headline_measure_core(alt, second, DAY)
        self.assertIn("102.40", core)
        self.assertIn("99로", core)
        self.assertNotIn("90.0", core)
        for pair in (("26일", "25일"), ("500개사", "550개사"), ("102.40", "102.41"),
                     ("99로", "98로"), ("2027년", "2028년"), ("협회", "연구원")):
            self.assertNotEqual(key, m.source_event_identity(item((alt, second.replace(*pair)))))
        self.assertFalse(m.indexed_survey_release("정정 " + title, first, DAY))
        self.assertFalse(m.indexed_survey_release(alt, second.split(" 내년 인력")[0], DAY))

    def test_indexed_survey_acronym_and_separate_sample_sentence(self):
        title = "내년 R&D 투자 5년 만 반등"
        agency = "한국산업기술진흥협회는 26일 "
        first = (agency + "기업 500개사를 대상으로 한 '2027년 연구개발전망조사' 결과를 발표했다. "
                 "내년 전체 투자 전망지수(RSI)는 102.4, 인력 RSI는 99.0으로 집계됐다.")
        second = (agency + "'2027년 연구개발전망조사'(RSI) 결과를 발표했다. "
                  "산기협은 매년 기업의 연구인력 채용 전망을 조사한다. "
                  "표본기업 500개 사를 조사한 결과 내년 투자 RSI는 102.40, 인력 RSI는 99로 집계됐다.")
        alt = "대기업 내년 R&D 채용 축소 전망"
        key = self.assert_one_release((title, first), (alt, second), "institutional_release")
        core = q.primary_headline_measure_core(alt, second, DAY)
        self.assertIn("표본기업 500", core)
        self.assertIn("102.40", core)
        self.assertIn("99로", core)
        for old, new in (("500개", "450개"), ("26일", "25일"), ("협회", "연구원"), ("2027년", "2028년"),
                         ("99로", "98로"), ("102.40", "102.5"), ("표본기업", "IT기업"), ("(RSI)", "(BSI)"),
                         ("산기협은", "다른 조사 결과를 발표했다. 산기협은"), ("투자 RSI", "중견기업 투자 RSI"),
                         ("표본기업", "별도 조사 표본기업"), ("표본기업", "정정 발표. 표본기업")):
            with self.subTest(replacement=new):
                self.assertNotEqual(key, m.source_event_identity(item((alt, second.replace(old, new)))))

    def test_filing_date_is_not_the_announcement_date(self):
        title = "한빛, 새봄 주식 전량 인수"
        filing = ("한빛은 새봄을 인수하는 계약을 체결했으며 지분 가치는 300억원이라고 12월 16일 발표했다. "
                  "주식 교환 방식이다. 이 내용은 회사가 12월 26일 공시한 중대변경보고서에도 담겼다.")
        buyback = "예시기업, 자사주 매입 한도 40% 소진"
        purchase = ("예시기업이 15일(현지시간) 자사주를 매입했으며 주총에서 승인한 한도를 40% 소진했다. "
                    "회사는 거래소에 익일공시보고서를 제출했다.")
        for name, body in ((title, filing), (buyback, purchase)):
            self.assertEqual(m.assess(name, body, published=DAY)["reason"], "prior_announcement_reprinted_in_filing")
            self.assertFalse(m.historical_disclosure_reprint(name, body, ""))
            for new in ("인수 조건을 변경했다.", "이사회가 계획을 승인했다.", "거래를 완료했다.", "새로 공개했다."):
                self.assertFalse(m.historical_disclosure_reprint(name, body + " " + new, DAY))
        self.assertTrue(m.historical_disclosure_reprint(title, filing, "2027-01-02"))
        self.assertFalse(m.historical_disclosure_reprint(title, filing.replace("16일", "24일"), DAY))
        self.assertFalse(m.historical_disclosure_reprint(title, filing.split(" 이 내용")[0], DAY))
        self.assertFalse(m.historical_disclosure_reprint(buyback, purchase, "2027-01-02"))
        self.assertFalse(m.historical_disclosure_reprint(buyback, purchase.replace("15일", "25일"), DAY))
        for term in ("임원", "회장", "이사회", "한도 상향", "소각 완료"):
            self.assertFalse(m.historical_disclosure_reprint(term + " " + buyback, purchase, DAY))

    def test_keep_deal_stage_and_conditional_consideration_together(self):
        note = "한빛, 새봄 인수 추진 416만 달러 어음 확보"
        agreement = ("한빛은 새봄 인수 추진을 위해 416만달러의 약속어음 취득 계약을 체결했다. "
                     "한빛은 그 대가로 연 10% 금리에 만기 12개월인 약속어음을 발행한다.")
        fact = q.primary_headline_measure_core(note, agreement, DAY)
        self.assertIn("인수 추진", fact)
        self.assertIn("만기 12개월", fact)
        self.assertNotIn("만기 12개월", q.primary_headline_measure_core(note.replace("416", "16"), agreement, DAY))
        sale = "한빛에너지 지분 10.67% 매각 최대 4억 달러"
        detail = ("한빛에너지가 사업 지분 10.67%를 새봄에 매각하는 계약을 체결했다. "
                  "기본대가는 3억달러이며 조건부 대가는 1억달러다. "
                  "기본대가와 조건부 대가를 합친 최대 거래 규모는 4억 달러다.")
        core = q.primary_headline_measure_core(sale, detail, DAY)
        self.assertIn("10.67%", core)
        self.assertIn("조건부 대가", core)
        for other in (sale.replace("10.67", "0.67"), sale.replace("4억", "14억")):
            self.assertNotIn("합친 최대", q.primary_headline_measure_core(other, detail, DAY))
        tender = ("한빛은 새봄리츠에 총 2740억엔 규모의 공개매수를 개시했다. "
                  "각 리츠 지분을 최대 49%까지 확보하되 상장폐지는 추진하지 않는다.")
        self.assertIn("49%", q.primary_headline_measure_core("일본 리츠 공개매수", tender, DAY))

    def test_league_promotion_requires_revenue_rights_or_an_investment_amount(self):
        title = "두 회사, e스포츠 브랜드 출범…팀리그 공동 투자"
        plan = "양사는 리그를 함께 운영하고 대회 종목을 늘린다. 본선은 16강으로 확대된다."
        self.assertEqual(m.non_catalyst_context(title, plan), "league_promotion_without_disclosed_business_terms")
        for update in ("중계권 계약을 체결했다.", "회사는 450억원을 출자한다.", "공동 투자액은 60억원이다.",
                       "리그의 매출이 20% 증가했다.", "기업 간 수익 배분 조건을 확정했다."):
            self.assertFalse(m.non_catalyst_context(title, plan + " " + update))

    def test_past_cumulative_total_is_not_a_fresh_supply_order(self):
        title = "한빛전기, 변압기 누적 수주 5000억원 돌파"
        old = ("한빛전기는 2025년 4월 고객사와 첫 계약을 체결한 이후 2026년 10월 변압기 공급 계약을 추가하며 "
               "누적 수주액 5000억원을 돌파했다.")
        self.assertEqual(m.assess(title, old, published=DAY)["reason"], "historical_order_milestone_without_new_action")
        self.assertFalse(m.historical_order_milestone(title, old.replace("10월", "12월"), DAY))
        self.assertFalse(m.historical_order_milestone(title, old, ""))
        self.assertFalse(m.historical_order_milestone(title, old, "2026-11-30"))
        for action in ("신규 계약", "정정", "추가 수주", "납품 개시"):
            self.assertFalse(m.historical_order_milestone(title + " " + action, old, DAY))
        for sentence in ("한빛전기는 26일 추가 계약을 체결했다.", "이번에 공급 납기를 변경했다.",
                         "한빛전기는 새로 계약을 체결했다.", "올해 누적 수주액이 6000억원을 넘었다."):
            self.assertFalse(m.historical_order_milestone(title, old + " " + sentence, DAY))

    def test_regulator_discussion_and_market_outlook_keep_context(self):
        title = "한빛제약, 허가임상 눈앞"
        earlier = "지난 1월에 기술이전 계약을 체결했다."
        status = "한빛제약은 식약처와 추가 임상 시험계획(IND) 협의를 진행하고 있다. 내년 승인을 받을 계획이다."
        body = earlier + " " + status
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), status)
        self.assertFalse(q.primary_headline_measure_core(title + " 반려", body, DAY))
        self.assertFalse(q.primary_headline_measure_core(title, body.replace("한빛제약", "다른회사"), DAY))
        outlook = "아시아 증시 불안이 이어질 것이라는 관측이 나왔다. 통신사는 인터뷰를 토대로 분석했다. 코스피는 지난달 고점 대비 4% 하락했다."
        self.assertEqual(q.primary_headline_measure_core("아시아 증시 변동성 전망", outlook, DAY), outlook)

    def test_annual_profile_does_not_resurface_old_investment_as_new(self):
        title = "가온전자 대표, 50조원 투자 결단[올해의 CEO]"
        body = "가온전자는 6월 중장기 투자 계획을 발표했다. 지난 3분기 누적 실적은 역대 최대였다."
        self.assertEqual(m.non_catalyst_context(title, body), "annual_executive_profile_without_new_disclosure")
        self.assertFalse(m.non_catalyst_context(title, "가온전자는 이날 공급 계약을 체결했다. " + body))
        self.assertFalse(m.non_catalyst_context(title + " 신규 투자", body))
        self.assertFalse(m.non_catalyst_context(title.replace("[올해의 CEO]", ""), body))

    def test_ministry_program_dates_and_proposals_outrank_slogans(self):
        title = "산업부 장관, 차세대 SMR 공급망 이끌 것"
        lead = "장관은 공급망을 주도하겠다고 밝혔다."
        goals = ("장관은 내년부터 SMR 연구개발과 검증을 지원하겠다고 말했다. "
                 "정부는 SMR 표준설계를 2028년까지 마치고 2035년까지 상용화한다는 목표다.")
        body = lead + " " + goals
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), goals)
        self.assertNotEqual(q.primary_headline_measure_core(title + " 일정 연기", body, DAY), goals)
        self.assertNotEqual(q.primary_headline_measure_core(title.replace("SMR", "배터리"), body, DAY), goals)
        title = "양자클러스터 3곳 산업화 준비…2곳 추가 지정 추진"
        plan = "정부가 세 지역 양자클러스터의 지정 범위를 정했다. 내년에는 2개 내외의 클러스터 추가 지정도 추진한다."
        self.assertEqual(q.primary_headline_measure_core(title, plan + " 앞서 행정예고했다.", DAY), plan)
        self.assertNotEqual(q.primary_headline_measure_core(title + " 취소", plan, DAY), plan)

    def test_cross_publisher_copy_needs_multiple_passages_figures_and_no_new_terms(self):
        shared = ("실증 과정에서 확보한 자료는 협력업체에 순차적으로 전달된다. "
                  "이날 협의체는 현장별 수요를 집계하고 지역별 준비 상황을 점검했다. "
                  "각 부문 전문가들은 운영 상황을 검토하는 한편 시장 동향을 공유했다. ")
        first = item(("한빛소재 기술 검증 추진", "한빛소재가 실증을 추진한다. " + shared +
                      "시범 사업은 45개사에 125억원을 배분하며 인력은 700명이다."))
        copy = item(("소재 국산화 공동실험 나선 한빛소재", "실험이 본격화된다. " + shared +
                     "현장 인력은 700명, 예산은 125억 원, 참여사는 45개사다."), "https://other.example/b")

        def same(a, b=first):
            return m.same_quantified_reprint(a, b, m.reprint_evidence(a, stored=False))

        self.assertTrue(same(copy))
        self.assertFalse(same({**copy, "body_verified": False}))
        self.assertFalse(same({**copy, "published": "2026-12-27"}))
        self.assertFalse(same({**copy, "source_title": "다른기관의 공동실험"}))
        for new in ("정정 ", "신규 수주 ", "목표가 상향 ", "2027년 5월 ", "예산 200억원 "):
            self.assertFalse(same({**copy, "source_title": new + copy["source_title"]}))
        for body in (copy["source_body"].replace("700명", "701명"), copy["source_body"].replace(shared, "")):
            self.assertFalse(same({**copy, "source_body": body}))
        self.assertFalse(m.source_event_identity(first))
        self.assertFalse(m.source_event_identity(copy))
        with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
            tg.record_seen_alerts([first], NOW)
        entry = next(iter(tg.load_seen_state()["seen"].values()))
        self.assertNotIn(shared, json.dumps(entry["source_reprint"], ensure_ascii=False))
        self.assertTrue(same(copy, entry))
        self.assertFalse(same(copy, {**entry, "source_body_digest": ""}))
        with patch.object(tg, "_seen_match_trace", wraps=tg._seen_match_trace) as trace:
            fresh, blocked = tg.filter_alerts_for_run_mode([copy], NOW, True)
            self.assertEqual((len(fresh), len(blocked)), (0, 1))
            self.assertEqual(trace.call_args.args[-1], "quantified_reprint")

    def test_numbered_vote_uses_agenda_effective_month_and_actual_price_bands(self):
        title = "배출권 가격 급등락 막는다…내년 1월부터 예비분 자동 공급"
        caption = "정부, 제22차 배출권 할당위원회 개최\n"
        vote = "정부는 26일 제22차 배출권 할당위원회를 개최했다고 밝혔다. '시장안정화예비분(K-MSR) 제도 운영방안'이 의결됐다."
        action = "정부가 배출권 경매 공급량을 자동 조절하는 제도를 내년 1월 도입한다."
        price = "배출권 발동가격은 하단 2만원, 1단계 상단 4만5000원, 2단계 상단 6만원이다."
        first = caption + " ".join((action, vote, price))
        alt = "탄소배출권 2만원 아래면 공급 축소…2027년 1월 시행"
        other = "정부가 2027년 1월부터 탄소배출권 가격이 2만원 미만이면 공급을 줄이고 4.5만원과 6만원에 도달하면 추가 공급한다."
        second = " ".join((other, vote.replace("(K-MSR)", ""), price.replace("4만5000원", "45,000원")))
        key = self.assert_one_release((title, first), (alt, second), "institutional_release")
        self.assertEqual(q.primary_headline_measure_core(title, first, DAY), action + " " + price)
        self.assertEqual(q.primary_headline_measure_core(alt, second, DAY), other)
        for a, b in (("22차", "23차"), ("26일", "25일"), ("의결됐다", "보류됐다"),
                     ("시장안정화", "수급조절"), ("4만5000원", "4만6000원"),
                     ("1월", "2월"), ("1단계 상단", "3단계 상단")):
            self.assertNotEqual(key, m.source_event_identity(item((title.replace(a, b), first.replace(a, b)))))
        self.assertFalse(m.numbered_threshold_decision(alt, second.replace("4.5만원", "4.6만원"), DAY))
        self.assertFalse(m.numbered_threshold_decision(alt + " 연기", second, DAY))

    def test_issuer_project_forecast_binds_unrounded_amount_and_horizon(self):
        title = "가나다라에너지, 북해 가스전서 연평균 영업이익 기대"
        first = "가나다라에너지는 북해 가스전에서 2029년부터 22년간 연평균 약 1억3200만 달러(약 1800억원)의 영업이익을 거둘 것으로 추산했다."
        alt = "가나다라, 북해 해상 가스전 연 1.3억달러 이익 전망"
        second = ("가나다라에너지는 북해 해상 가스전에서 매년 평균 1억3천200만달러의 영업이익을 예측했다. "
                  "가나다라에너지는 2029년 이후 22년간 이 정도의 이익을 기대한다고 밝혔다.")
        key = self.assert_one_release((title, first), (alt, second), "project_profit_guidance")
        self.assertEqual(q.primary_headline_measure_core(alt, second, DAY), second)
        for change in (("에너지", "자원"), ("북해", "남해"), ("22년", "20년"), ("2029", "2030"),
                       ("3천200만", "3천300만"), ("달러", "유로"), ("영업이익", "매출"), ("예측", "확정")):
            self.assertNotEqual(key, m.source_event_identity(item((alt, second.replace(*change)))))
        self.assertFalse(m.project_profit_guidance(alt, second.split(". ")[0]))
        self.assertFalse(m.project_profit_guidance(alt + " 하향", second))
        self.assertFalse(m.project_profit_guidance(alt, second.replace("가나다라에너지는 2029", "다른회사는 2029")))

    def test_index_reprints_match_by_session_time_and_level(self):
        title = "코스피 약세, 코스닥은 상승 전환"
        kospi = "26일 한국거래소에 따르면 오후 12시 53분 기준 코스피는 전 거래일 대비 53.51p(1.02%) 내린 5192.92에 거래되고 있다."
        kosdaq = "코스닥 지수는 전 거래일 대비 4.20p(0.57%) 오른 741.43에 거래되고 있다."
        body = kospi + " 반도체주 중심으로 매물이 나왔다. " + kosdaq
        other = body.replace("53.51p(1.02%) 내린 5192.92", "1.02% 하락한 5,192.92")
        key = self.assert_one_release((title, body), ("코스닥 반등…코스피는 하락", other), "krx_index_print")
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY),
                         q.normalized_article_sentence(kospi) + " " + kosdaq)
        for before, after in (("53분", "58분"), ("26일", "25일"), ("741.43", "751.43"),
                              ("오른", "내린"), ("코스닥", "다른"), ("오후 12시 53분 기준", "")):
            self.assertNotEqual(key, m.source_event_identity(item((title, body.replace(before, after)))))
        self.assertFalse(m.korean_index_snapshot("정정 " + title, body, DAY))
        self.assertFalse(m.korean_index_snapshot(title.replace("약세", "강세"), body, DAY))
        self.assertFalse(m.korean_index_snapshot(title, body.replace("26일", "11월 26일"), DAY))
        self.assertFalse(m.korean_index_snapshot(title, body.replace("코스닥 지수", "25일 코스닥 지수"), DAY))
        self.assertFalse(m.korean_index_snapshot(title, body.replace("코스닥 지수", "오후 1시 코스닥 지수"), DAY))
        self.assertFalse(m.korean_index_snapshot(title, body.replace("코스닥 지수", "오후 1시 11분 기준 코스닥 지수"), DAY))
        self.assertFalse(m.korean_index_snapshot(title, body + " " + kosdaq, DAY))

    def test_index_open_uses_same_market_flows_not_close_or_other_board(self):
        title = "코스피, 외국인과 기관 매도에 1.4% 하락 출발"
        price = "한국거래소에 따르면 이날 코스피는 전 거래일보다 1.40% 내린 5173.20에 개장했다."
        flow = "외국인과 기관은 각각 65억원, 638억원을 순매도하고 있다."
        body = "코스피가 26일 약세로 출발했다. " + price + " " + flow
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), price + " " + flow)
        self.assertNotIn(flow, q.primary_headline_measure_core(title, body.replace(flow, "코스닥에서는 " + flow), DAY))
        close = (title.replace("출발", "마감"), body.replace("개장했다", "마감했다"))
        self.assertNotEqual(m.source_event_identity(item((title, body))), m.source_event_identity(item(close)))

    def test_routine_notices_do_not_override_material_news(self):
        cases = [
            ("주거공사, 전세주택 400가구 입주자 모집", "다음 주 400가구를 공급한다.", "미분양 PF 대책"),
            ("A ETF, 11월 분배금 161원 지급", "11월 분배금으로 주당 161원을 지급한다.", "분배금 삭감"),
            ("일자리창출 '우수기업' 선정…고용 52% 증가", "고용 우수기업에 선정됐다.", "공급 계약 체결"),
        ]
        for title, body, action in cases:
            with self.subTest(title=title):
                self.assertTrue(m.non_catalyst_context(title, body))
                self.assertFalse(m.non_catalyst_context(title + " " + action, body))

    def test_pending_supply_does_not_lose_vote_status(self):
        title = "엔진테크, 한빛전자와 내년까지 장비 공급 추진"
        proposal = "엔진테크가 한빛전자와 내년까지 생산장비 납품을 보장하는 계약을 추진한다."
        approval = "주주총회 승인을 남겨뒀으며 총 계약액은 공개하지 않았다."
        body = proposal + " 최근 장비 공급망 재편이 가속화됐다. " + approval
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), proposal + " " + approval)
        for wrong in (title.replace("추진", "추진 중단"), "다른전자, 타사와 납품 계약 추진",
                      title.replace("한빛전자", "타사전자")):
            self.assertNotIn(approval, q.primary_headline_measure_core(wrong, body, DAY))
        self.assertNotIn(approval, q.primary_headline_measure_core(title, body.replace(approval, "별개 회사는 " + approval), DAY))
        self.assertNotIn(approval, q.primary_headline_measure_core(title, body + " 이후 부결됐다.", DAY))

    def test_gross_and_net_issuance_are_not_interchangeable(self):
        title = "올해 회사채 순발행액 15% 감소"
        gross = "금융투자협회에 따르면 올해 회사채 발행액은 100조원으로 집계됐다."
        net = "발행액에서 상환액을 뺀 순발행액은 15조원으로 지난해보다 15.1% 감소했다."
        rows = gross + " 상환액은 85조원에 달했다. " + net
        self.assertEqual(q.primary_headline_measure_core(title, rows, DAY), gross + " " + net)
        self.assertNotEqual(q.primary_headline_measure_core(title + " 전망", rows, DAY), gross + " " + net)

    def test_credit_support_or_lending_preserves_actual_scope(self):
        title = "중소조선소 보증 확대"
        measure = "내년 선수금환급 특례보증 규모를 2조원으로 확대하고 중소조선소에 금융 혜택을 제공한다."
        prior = "중소조선사 한 곳은 지난해 8척을 수주했다. "
        release = " 해양수산부는 중소조선 지원 방안을 발표했다."
        self.assertEqual(q.primary_headline_measure_core(title, prior + measure + release, DAY), measure)
        self.assertNotIn(measure, q.primary_headline_measure_core(title, prior + measure, DAY))
        credit = "한국금융이 연간 목표액의 1.5배에 달하는 25조원을 공급했다."
        self.assertEqual(q.primary_headline_measure_core("한국금융, 목표 1.5배 달성", credit, DAY), credit)
        self.assertFalse(q.primary_headline_measure_core("한국금융, 목표 5배 달성", credit, DAY))

    def test_manufacturing_survey_keeps_period_value_and_scope(self):
        title = "제조업 체감경기 하락"
        row = "대한상의는 전국 2200개 제조기업을 조사한 내년 1분기 제조업 기업경기전망지수(BSI)가 82로 하락했다고 밝혔다."
        key = m.source_event_identity(item((title, row)))
        self.assertIn(":public_survey:", key)
        self.assertEqual(key, m.source_event_identity(item(("제조기업 BSI 하락", row.replace("내년", "2027년")))))
        for a, b in (("1분기", "2분기"), ("82로", "85로"), ("전국", "대전"), ("대한상의", "한국은행")):
            self.assertNotEqual(key, m.source_event_identity(item((title, row.replace(a, b)))))

    def test_expansion_review_does_not_turn_into_confirmed_investment(self):
        title = "한빛전자, 12인치 라인 증설 검토"
        detail = "한빛전자는 12인치 생산라인의 추가 증설 방안을 검토하고 있다."
        limit = "투자 규모와 증설 일정은 확정되지 않았다."
        full = "한빛전자가 생산능력 확대에 나선다. " + detail + " " + limit
        self.assertEqual(q.primary_headline_measure_core(title, full), detail + " " + limit)
        self.assertFalse(q.primary_headline_measure_core(title, full.replace("한빛전자", "다른회사")))
        self.assertFalse(q.primary_headline_measure_core(title, full.replace("12인치", "8인치")))
        self.assertFalse(q.primary_headline_measure_core(title + " 중단", full))

    def test_real_price_headline_does_not_pick_nominal_example_or_country(self):
        title = "전세계 집값, 물가 빼면 4년째 뒷걸음"
        real = "올해 2분기 세계 실질 집값은 1년 전보다 1.5% 하락했다."
        streak = "2023년 이후 가장 큰 하락폭으로, 16개 분기 연속 내림세다."
        nominal = "세계 명목 집값은 전년보다 2% 상승했다."
        local = "미국의 3분기 실질 집값은 전년보다 1.6% 하락했다."
        body = " ".join([nominal, local, real, streak])
        for mode in ("preopen", "live"):
            with patch.dict(os.environ, RADAR_RUN_MODE=mode):
                chosen = q.primary_headline_measure_core(title, body)
                self.assertEqual(chosen, real + " " + streak)
                self.assertFalse(q.source_core_fact_errors(dict(item((title, body)), telegram_core_fact=chosen)))
                for wrong in (local, nominal):
                    self.assertTrue(q.source_core_fact_errors(dict(item((title, body)), telegram_core_fact=wrong)))
                rejected = dict(item((title, nominal)), telegram_core_fact=nominal)
                self.assertIn("headline_house_price_basis_mismatch", q.source_core_fact_errors(rejected))
        self.assertEqual(q.primary_headline_measure_core("세계 명목 집값 상승", body), nominal)
        self.assertEqual(q.primary_headline_measure_core(title, real + " " + local), real)
        self.assertFalse(q.primary_headline_measure_core(title, real.replace("하락", "상승")))
        intro = "물가 상승분을 뺀 세계 집값이 4년째 떨어지고 있다."
        source = " ".join([intro, real, streak, nominal])
        chosen = q.primary_headline_measure_core(title, source)
        self.assertEqual(chosen, " ".join([intro, real, streak]))
        self.assertTrue(m.core_focus_aligned(title, chosen))
        self.assertFalse(q.source_core_fact_errors(dict(item((title, source)), telegram_core_fact=chosen)))

    def test_named_rollout_keeps_the_announcement_instead_of_historical_growth(self):
        title = "한빛전자, B2B 전용 솔루션 '한빛 홈' 글로벌로 확대"
        rollout = "한빛전자가 한빛 홈을 북미에 이어 국내와 유럽 등 글로벌 서비스로 확대한다."
        growth = "한빛전자는 최근 3년간 북미 사업에서 연평균 45%의 매출 성장을 기록했다."
        body = growth + " " + rollout
        self.assertEqual(q.primary_headline_measure_core(title, body), rollout)
        self.assertTrue(q.source_core_fact_errors(dict(item((title, body)), telegram_core_fact=growth)))
        for alternate in (rollout.replace("한빛전자", "한빛전자서비스"), rollout.replace("한빛 홈", "다른 제품"),
                          rollout.replace("확대한다", "확대할 것으로 관측된다")):
            self.assertFalse(q.primary_headline_measure_core(title, alternate))

    def test_sampled_sales_and_recap_noise_never_fill_either_lane(self):
        samples = [
            ("유통사, 한파에 난방가전 매출 34% 증가", "한파로 난방가전을 할인 판매한다. 전주보다 매출이 34% 증가했다."),
            ("온라인 영상 효과로 가맹점 매출 71.5% 급증", "전국 250곳의 매장당 주간 매출은 71.5% 증가했다."),
            ("교육통합 역량 모아 AI 지역인재 양성", "교육청이 반도체 생산기지 조성 계획에 맞춰 영재학교 설립을 제안했다."),
            ("관광개발사업장 도민 고용 453명 증가", "도민 고용률은 직전 조사보다 1.7%포인트 올랐다."),
            ("시, 민생경제 평가 우수 특교세 확보", "정부 평가 결과 지자체가 높은 점수를 받아 교부세를 확보했다."),
            ("장기 투자로 연 8% 수익률 가능", "과거 위기 때 주식을 매수했다는 투자 경험을 공개했다."),
            ("고배당 ETF가 답일까", "연 4%를 주는 ETF를 매수할걸 하는 생각이 들었다."),
            ("신약 판권 계약 확정…다른 업체 경영진 지분 매도 [바이오 주간 결산]",
             "12월 넷째 주에는 두 기업의 소식이 전해졌다. 지난주 지분을 처분했다."),
            ("경매 지연에 집 못 팔아 세금 폭탄, 불복 결과는",
             "A씨가 취득한 주택은 공동소유여서 지분 처분이 쉽지 않았다. 조세심판원에 불복했다."),
        ]
        for lane in ("preopen", "live"):
            with patch.dict(os.environ, RADAR_RUN_MODE=lane):
                for pair in samples:
                    with self.subTest(lane=lane, headline=pair[0]):
                        candidate = item(pair)
                        self.assertEqual(q.source_market_materiality(candidate)["disposition"], "exclude")
                        self.assertFalse(q.compact_quality_final_alerts([candidate], 7))
        for title, body in (
            ("유통사, 한파에 분기 매출 34% 증가", samples[0][1]),
            ("동일 매장 매출 5% 증가", samples[1][1]),
            ("유통사, 한파에 난방가전 매출 34% 증가", samples[0][1] + " 회사는 올해 가이던스를 상향했다."),
            ("지역 인재 양성 사업 장비 공급 계약 체결", samples[2][1]),
            ("레버리지 ETF 예탁금 규제 강화", samples[6][1]),
            ("정부, 다주택자 취득세 시행령 개정", samples[-1][1]),
            ("상장사 주식 지분 처분 후 양도세 불복", samples[-1][1]),
        ):
            self.assertFalse(m.non_catalyst_context(title, body))

    def test_issuer_background_is_not_the_stage_of_the_reported_order(self):
        heading = '한빛솔루션 "올해 유럽·중동 공급계약 전년比 66%↑"'
        rewrite = "한빛솔루션, 유럽·중동 공급계약 건수 급증…전년比 66%↑"
        outcome = "한빛솔루션은 올해 11월까지 유럽·중동 공급계약 건수가 58건을 기록해 전년 대비 66% 증가했다고 밝혔다."
        first = "코스닥 상장을 추진 중인 정보기술 기업 " + outcome
        next_report = "한빛솔루션은 올해 1월부터 11월까지 유럽과 중동 지역에서 총 58건의 공급계약을 체결했다고 밝혔다."
        self.assertTrue(m.same_headline_event(heading, rewrite, first, next_report))
        key = self.assert_one_release((heading, first), (rewrite, next_report), "contract_volume")
        self.assertEqual(key, m.reported_market_event(heading, first, DAY))
        prior = "이는 지난해 같은 기간(35건)보다 66% 증가한 수치다."
        self.assertEqual(q.primary_headline_measure_core(rewrite, next_report + " " + prior, DAY), next_report + " " + prior)
        for mismatch in (prior.replace("66%", "166%"), prior.replace("증가", "감소"), prior.replace("수치", "매출")):
            self.assertNotIn(mismatch, q.primary_headline_measure_core(rewrite, next_report + " " + mismatch, DAY))
        self.assertFalse(m.same_headline_event(heading, rewrite, "한빛솔루션은 공급계약을 검토 중이다.", next_report))
        self.assertFalse(m.same_headline_event(heading + " 상장 추진", rewrite, first, next_report))
        for old, new in (("58건", "59건"), ("1월부터", "2월부터"), ("11월까지", "10월까지"),
                         ("중동", "북미"), ("66%", "67%"), ("↑", "↓"), ("한빛솔루션", "다른솔루션")):
            changed = item((rewrite.replace(old, new), next_report.replace(old, new)))
            self.assertNotEqual(key, m.source_event_identity(changed))
        self.assertFalse(m.reported_contract_volume(heading, outcome.replace("증가", "감소"), DAY))
        self.assertFalse(m.reported_contract_volume(heading, outcome.replace("66%", "68%"), DAY))
        self.assertFalse(m.reported_contract_volume(heading, outcome.replace("기록해", "기록할 것으로 예상해"), DAY))
        for suffix in (" 정정", " 신규 수주", " 계약 해지", " 금액 확정"):
            self.assertNotEqual(key, m.source_event_identity(item((heading + suffix, first))))
        tg.record_seen_alerts([item((heading, first))], NOW)
        update = item((rewrite, next_report.replace("58건", "59건")), "https://other.example/update")
        fresh, blocked = tg.filter_alerts_for_run_mode([update], NOW, True)
        self.assertEqual((len(fresh), len(blocked)), (1, 0))

    def test_monthly_release_uses_unrounded_total_not_headline_breakdown(self):
        t = "10월 외화예금 1천201억달러 돌파"
        a = "한국은행이 발표한 '10월 거주자 외화예금 동향'에 따르면 거주자 외화예금은 1201억7000만 달러다."
        b = ("한국은행이 26일 발표한 거주자 외화예금 동향에 따르면 10월 말 기준 국내 외국환은행의 거주자 "
             "외화예금 잔액은 1천201억7천만달러로 전월보다 3억달러 늘었다.")
        key = self.assert_one_release(("기업 달러예금 4개월째 증가", a), (t, b), "institutional_release")
        for old, new in (("10월", "11월"), ("7천만", "6천만"), ("한국은행", "다른은행"),
                         ("거주자 외화예금 잔액", "기업 달러예금 잔액")):
            self.assertNotEqual(key, m.source_event_identity(item((t, b.replace(old, new)))))
        self.assertNotEqual(key, m.source_event_identity(item((t + " 정정", b))))
        self.assertFalse(m.institutional_release(t, a, "2027-06-04"))

    def test_bank_component_rewrite_with_total_after_eighteenth_sentence(self):
        title = "기업 달러예금 두 달 연속 증가"
        aggregate = "한국은행이 발표한 '11월 거주자 외화예금 동향'에 따르면 거주자 외화예금은 1234억5000만 달러다."
        lead = ("한국은행이 발표한 '2026년 11월중 거주자외화예금 동향'에 따르면 "
                "기업 달러화예금 잔액은 전월보다 1억달러 늘어난 990억달러로 집계됐다.")
        total = "지난달 말 전체 거주자외화예금 잔액은 1천234억5천만달러로 전월보다 2억달러 늘었다."
        body = lead + " 기업의 수출 대금이 유입됐다." * 24 + " " + total
        key = self.assert_one_release(("11월 외화예금 증가", aggregate), (title, body), "institutional_release")
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), lead + " " + total)
        for old, new in (("전체", "국내은행의"), ("지난달", "10월"), ("지난달", "작년 11월"),
                         ("5천만", "6천만"), ("11월중", "10월중"), ("전체 거주자", "전체 비거주자"),
                         ("발표한", "수정 발표한")):
            self.assertNotEqual(key, m.source_event_identity(item((title, body.replace(old, new)))))
        self.assertFalse(m.institutional_release(title, lead, DAY))
        self.assertFalse(m.institutional_release(title, lead.replace("전월보다", "10월 말 기준") + " " + total, DAY))
        self.assertFalse(m.institutional_release(title, body + " " + total.replace("5천만", "8천만"), DAY))

    def test_product_grant_and_survey_leads_beat_background_statistics(self):
        title = "한빛, A국 화장품·B국 의료기기 허가"
        grant = "한빛이 A국에서 화장품, B국에서 의료기기 품목허가를 획득했다고 밝혔다."
        background = "한빛은 지난해 현지 시장점유율이 15%를 넘어섰다."
        self.assertEqual(q.primary_headline_measure_core(title, grant + " " + background, DAY), grant)
        self.assertNotEqual(q.primary_headline_measure_core(title.replace("B국", "C국"), grant, DAY), grant)
        self.assertNotEqual(q.primary_headline_measure_core(title + " 신청", grant, DAY), grant)
        report = "대한상공회의소는 '2027년 산업 기상도' 조사 결과를 발표했다."
        lead = "반도체가 11개 업종 중 유일하게 맑음으로 예보됐다. 철강과 석유화학은 흐림으로 전망됐다."
        self.assertEqual(q.primary_headline_measure_core("산업 기상도, 반도체만 맑음…철강은 흐림",
                                                      lead + " " + report + " " + background, DAY), report + " " + lead)
        sample = "한국산업기술진흥협회는 500개사를 대상으로 한 연구개발전망조사 결과를 발표했다."
        rsi = "내년 투자 전망지수(RSI)는 102.4, 인력 RSI는 99.0으로 집계됐다."
        self.assertEqual(q.primary_headline_measure_core("내년 기업 R&D 투자 반등",
                                                      sample + " " + rsi + " " + background, DAY), sample + " " + rsi)

    def test_named_forecast_requires_same_publisher_release_date_and_amount(self):
        title = "세계 광통신 시장 견조한 성장"
        first = "한국광통신협회는 26일 ‘2027년 광통신 전망’을 발표했다. 내년 세계 시장 규모는 980억달러로 예상했다."
        next_report = "한국광통신협회가 2027년 글로벌 광통신 시장 규모가 980억 달러라는 '2027년 광통신 전망'을 26일 내놨다."
        key = self.assert_one_release((title, first), ("광통신協 “2027년 시장 980억달러”", next_report), "institutional_release")
        self.assertEqual(q.primary_headline_measure_core(title, first, DAY), first)
        for old, new in (("26일", "25일"), ("한국광통신협회", "대한광통신협회"),
                         ("980억", "990억"), ("2027년", "2028년"), ("달러", "원")):
            self.assertNotEqual(key, m.source_event_identity(item((title, next_report.replace(old, new)))))
        for headline in ("다른 산업 시장", title + " 수정", title + " 신규 계약 체결"):
            self.assertNotEqual(key, m.source_event_identity(item((headline, first))))

    def test_closed_deals_and_actual_revenue_precede_old_plans_or_definitions(self):
        title = "서진전자, 아람소재 인수 완료"
        past = "서진전자는 앞서 아람소재 인수 작업을 연내 마칠 것이라고 예고했다."
        closed = "서진전자가 아람소재 인수를 마쳤다고 26일 밝혔다."
        self.assertEqual(q.primary_headline_measure_core(title, closed + " " + past, DAY), closed)
        self.assertNotIn(closed, q.primary_headline_measure_core(title.replace("아람", "다른"), closed, DAY))
        actual = "운송 기업 예시산업이 연간 반복매출(ARR) 71억 원을 돌파했다고 밝혔다."
        title = "예시산업, 연간 반복매출 71억원 돌파"
        self.assertEqual(q.primary_headline_measure_core(title, actual, DAY), actual)
        self.assertNotIn(actual, q.primary_headline_measure_core(title.replace("71", "1"), actual, DAY))
        outlook = "조사업체는 내년 HBM 시장 규모가 전년보다 2배 늘어난 150억 달러에 이를 것으로 봤다."
        self.assertEqual(q.primary_headline_measure_core("내년 HBM 시장 2배", outlook, DAY), outlook)
        self.assertNotIn(outlook, q.primary_headline_measure_core("올해 HBM 시장 2배", outlook, DAY))

    def test_deposit_headline_keeps_currency_total_distinct_from_company_balances(self):
        title = "달러예금 800.5억 달러 기록"
        release = "한국은행이 발표한 '10월 거주자 외화예금 동향'에 따르면 거주자 외화예금은 930억 달러다."
        dollar = "통화별로는 미국 달러예금이 800억5000만 달러로 사상 최대를 기록했다."
        firm = "기업 달러예금은 720억 달러로 집계됐다."
        body = " ".join((release, firm, dollar))
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), release + " " + dollar)
        self.assertNotIn(dollar, q.primary_headline_measure_core(title.replace("800.5", "720"), body, DAY))
        self.assertNotIn(dollar, q.primary_headline_measure_core("기업 " + title, body, DAY))

    def test_program_budget_is_not_the_first_grant_round(self):
        title = "중소기업 협력 R&D 내년 650억 지원"
        lead = "협력 R&D 사업에 내년 총 650억원을 투입할 계획이다."
        full = "내년 협력기술개발 지원 규모는 총 650억원 내외, 300개 과제다."
        first = "이번 1차 공고에서는 총 100개 과제(130억원)를 우선 선정한다."
        body = " ".join((lead, full, first))
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), lead + " " + first)
        self.assertTrue(m.core_focus_aligned(title, q.primary_headline_measure_core(title, body, DAY)))
        self.assertNotIn(full, q.primary_headline_measure_core(title.replace("650", "50"), body, DAY))
        self.assertNotIn(full, q.primary_headline_measure_core(title + " 보류", body, DAY))

    def test_sales_reprints_match_even_when_secondary_statistics_differ(self):
        pair = ("한빛전자, 산업용기기 매출 34% 증가",
                "한빛전자는 지난 18일부터 23일까지 산업용기기 매출이 전주보다 34% 증가했다고 밝혔다.")
        other = ("해외 호조에 한빛전자 산업용기기 매출 34.0%↑",
                 "한빛전자에 따르면 18일부터 23일까지 산업용기기 매출은 전주 대비 약 34.0% 뛰었다.")
        first = dict(item(pair), telegram_core_fact="다른 부문 매출은 42% 늘었다.")
        rewrite = dict(item(other, "https://other.example/report"), telegram_core_fact="부품 매출도 22% 증가했다.")
        key = m.source_event_identity(first)
        self.assertIn("reported_sales_rate", key)
        self.assertEqual(key, m.source_event_identity(rewrite))
        self.assertEqual(q.alert_dedup_key(first), q.alert_dedup_key(rewrite))
        self.assertEqual(q.primary_headline_measure_core(*other), other[1])
        self.assertTrue(q.source_core_fact_errors(rewrite))
        with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
            tg.record_seen_alerts([first], NOW)
        self.assertEqual(tg.filter_alerts_for_run_mode([rewrite], NOW, True), ([], [rewrite]))
        for before, after in (("한빛전자", "하늘전자"), ("산업용기기", "통신용기기"), ("34.0%", "35%"),
                              ("18일", "17일"), ("전주", "전월")):
            update = item(tuple(part.replace(before, after) for part in other), "https://other.example/update")
            self.assertNotEqual(key, m.source_event_identity(update))
        for invalid in (dict(first, body_verified=False), dict(first, source_body=pair[1].replace("34%", "24%")),
                        dict(first, source_body=pair[1].replace("증가", "감소")),
                        dict(first, source_title="정정 " + pair[0])):
            self.assertNotEqual(key, m.source_event_identity(invalid))
        revised = item(tuple(part.replace("34.0%", "35%") for part in other), "https://other.example/revised")
        fresh, skipped = tg.filter_alerts_for_run_mode([revised], NOW, True)
        self.assertEqual([r["link"] for r in fresh], [revised["link"]])
        self.assertFalse(skipped)

    def test_weekly_store_sample_matches_regardless_of_comparison_order(self):
        first = item(("한빛상점 매출 71.5% 급증",
                      "한빛상점 매장 250곳은 10월 마지막주와 비교한 12월 셋째 주 매장당 주간 매출이 71.5% 급증했다."))
        other = item(("인기 영상, 한빛상점 매출 71.5% 끌어올렸다",
                      "전국 한빛상점 매장 250곳의 12월 셋째 주 매장당 주간 매출은 10월 마지막 주 대비 71.5% 증가했다."))
        identity = m.source_event_identity(first)
        self.assertIn("reported_sales_rate", identity)
        self.assertEqual(identity, m.source_event_identity(other))
        self.assertNotEqual(identity, m.source_event_identity(
            dict(other, source_body=other["source_body"].replace("셋째 주", "넷째 주"))))

    def test_primary_numbers_keep_source_scope_and_qualification(self):
        margin = "한빛전자의 올해 3분기 영업이익률은 12.4%로 전년비 4.1%포인트 상승했다."
        competitor = margin.replace("한빛전자", "하늘전자")
        title = "한빛전자, 이익률 개선폭 1위"
        self.assertEqual(q.primary_headline_measure_core(title, competitor + " " + margin), margin)
        self.assertFalse(q.primary_headline_measure_core(title, competitor))
        debt = "대출금리가 0.25%포인트만 올라도 자영업자의 연간 이자 부담은 1조9천억원 늘어나는 것으로 추산됐다."
        self.assertEqual(q.primary_headline_measure_core("자영업자 빚, 금리 오르면 이자 급증", debt), debt)
        proposal = "정부는 내년 시행령을 개정해 퇴직연금기금의 벤처투자를 허용할 방침이다."
        self.assertEqual(q.primary_headline_measure_core("정부, 퇴직연금 벤처투자 허용 추진",
                         "올해 출자액은 3%에 불과했다. " + proposal), proposal)

    def test_reported_cloud_failure_requires_multiple_actual_shipping_stops(self):
        title = "한빛통신 자회사에 사이버 공격, 315개 기업 피해"
        body = ("한빛통신의 자회사 하늘서버가 고객사 피해를 확인했다. "
                "하늘서버가 지난 25일 기업용 클라우드가 사이버 공격을 받았다고 발표했다. "
                "이번 장애로 한빛유통은 전국 12곳의 물류센터에서 배송이 중단됐다.")
        self.assertFalse(m.measured_market_change(title, body))
        body = body.replace("발표했다.", "발표했다며 기업 315곳에 영향이 발생했다고 보도했다.")

        def select(headline, text, path):
            row = dict(item((headline, text), "https://news.example/" + path),
                       title=headline, published=NOW, source_abstract=text, publisher="연합뉴스")
            candidate = q.build_verified_korean_business_alert(row, NOW)
            self.assertTrue(candidate)
            chosen = q.compact_quality_final_alerts([candidate], 7)
            self.assertEqual(len(chosen), 1, candidate.get("_exclusion_reason"))
            self.assertFalse(q.source_core_fact_errors(chosen[0]))
            return chosen[0]

        first = select(title, body, "provider")
        core = first["telegram_core_fact"]
        for term in ("한빛통신", "하늘서버", "315곳", "12곳", "배송이 중단됐다."):
            self.assertIn(term, core)
        self.assertIn("cloud_logistics_interruption", m.source_event_identity(first))
        self.assertIn("measured_market_change_terms_mismatch", q.source_core_fact_errors(
            {**first, "telegram_core_fact": core.replace("315곳", "351곳")}))
        tg.record_seen_alerts([first], NOW)
        other = select("하늘서버 사이버 공격, 고객사 315곳에 영향", body, "another")
        changed = select(title, body.replace("12곳", "14곳"), "update")
        fresh, skipped = tg.filter_alerts_for_run_mode([other, changed], NOW, True)
        self.assertEqual(skipped, [other])
        self.assertEqual([a["link"] for a in fresh], [changed["link"]])
        for old, new in (("한빛통신", "새빛전자"), ("315곳", "316곳"), ("12곳", "1곳"),
                         ("중단됐다", "중단될 수 있다"), ("이번 장애로", "별개 사건으로"),
                         ("공격을", "공격 모의훈련을"), ("발생했다", "발생하지 않았다")):
            self.assertFalse(m.measured_market_change(title, body.replace(old, new)), new)
        for number in ("3", "9,5", "0,315"):
            self.assertFalse(m.measured_market_change(title.replace("315", number), body.replace("315", number)))
        self.assertFalse(m.measured_market_change(title, body + " 다만 실제 피해 규모는 확인되지 않았다."))
        self.assertFalse(m.measured_market_change(title, body.replace("기업 315곳", "개인 계정 315곳")))
        self.assertTrue(m.measured_market_change(title.replace("315", "1,315"), body.replace("315", "1315")))

    def test_supply_outlook_beats_unrelated_chip_and_lease_mentions(self):
        title = "데이터센터 투자와 공급 전망"
        estimate = ("골드만삭스의 전망에 따르면 데이터센터 신규 공급 규모는 2026년 18GW에서 "
                    "2027년 28GW로 확대될 것으로 예상되며 건물뿐 아니라 전력 여건도 변수다.")
        body = ("데이터센터 투자와 공급 전망이 바뀌면서 엔비디아의 실적이 관심을 모았다. "
                "장기 계약을 통한 자금 조달도 논의됐다. "
                + estimate)
        row = dict(item((title, body)), title=title, published=NOW, channel="korean_business",
                   publisher="뉴시스", source_abstract=body, _korean_business_news=True)
        row.pop('telegram_core_fact')
        candidate = q.build_verified_korean_business_alert(row, NOW)
        self.assertTrue(candidate)
        self.assertNotEqual(candidate.get("korean_business_kind"), "nvidia_amkor_advanced_packaging_contract")
        chosen_set = q.compact_quality_final_alerts([candidate], 7)
        self.assertEqual(len(chosen_set), 1, candidate.get("_exclusion_reason"))
        chosen = chosen_set[0]
        self.assertEqual(chosen["telegram_core_fact"], estimate)
        self.assertFalse(q.source_core_fact_errors(chosen))
        event = m.source_event_identity(chosen)
        self.assertIn('dc_supply_forecast', event)
        alt = estimate.replace("골드만삭스", "골드만 삭스").replace("28GW", "28000MW")
        self.assertEqual(event, m.reported_market_event("데이터 센터 공급 확대", alt, "2027-01-01"))
        revised = m.reported_market_event(title, estimate.replace("28GW", "27GW"), DAY)
        self.assertTrue(revised)
        self.assertNotEqual(event, revised)
        for old, new in (("28GW", "15GW"), ("2027", "2025"), ("골드만삭스", "익명 관계자"),
                         ("예상되며", "예상되지 않았으며"), ("예상되며", "확정됐으며"),
                         ("변수다", "변수라며 해당 전망을 철회했다")):
            self.assertFalse(m.measured_market_change(title, estimate.replace(old, new)))

    def test_packaging_contract_needs_both_parties_in_the_transaction(self):
        title = "엔비디아의 첨단 패키징 계약"
        deal = "엔비디아가 앰코와 함께 첨단 패키징 물량을 확보하기 위한 장기 공급 계약을 체결했다."

        def classify(body):
            row = dict(item((title, body)), title=title, published=NOW)
            row.pop("telegram_core_fact")
            return q.build_attachment_verified_event_alert(row, NOW, f"{title} {body}".lower()) or {}

        kind = "nvidia_amkor_advanced_packaging_contract"
        confirmed = classify(deal)
        self.assertEqual(confirmed.get('korean_business_kind'), kind)
        self.assertEqual(confirmed.get('telegram_core_fact'), deal)
        for body in ("엔비디아는 데이터센터 장기 계약을 추진하고 있다.",
                     "엔비디아가 투자를 늘렸다. 앰코는 다른 기업과 패키징 공급 계약을 맺었다.",
                     deal.replace("체결했다", "체결하지 않았다고 부인했다")):
            self.assertNotEqual(classify(body).get('korean_business_kind'), kind)

    def test_inventory(self):
        entries = json.loads(INVENTORY.read_text(encoding="utf8"))["articles"]
        self.assertEqual(len(entries), 85)
        self.assertEqual(len({r["id"][:-1] for r in entries}), 53)
        by_id = {r["id"]: r for r in entries}
        self.assertEqual(len(by_id), len(entries))
        for r in entries:
            self.assertRegex(r["source_sha256"], "^[a-f0-9]{64}$")
            self.assertTrue(r["topic"])
            self.assertIn(r["decision"], {"retain", "repeat", "exclude"})
            if r["decision"] == "repeat":
                self.assertLess(r["original"], r["id"])
                self.assertEqual(by_id[r["original"]]["decision"], "retain")

    def test_extended_receipt_inventory(self):
        doc = json.loads(INVENTORY.read_text(encoding="utf8"))
        other = doc["additional_receipt_review"]
        pairs = other["reprints"]
        self.assertEqual(len(pairs), 4)
        self.assertEqual(len({r["message"] for pair in pairs for r in pair}), 8)
        for prior, later in pairs:
            self.assertLess(prior["message"], later["message"])
        self.assertEqual(pairs[-1][-1]["source_sha256"],
                         next(a["source_sha256"] for a in doc["articles"] if a["id"] == "6209b"))
        self.assertEqual([x["expected"] for x in other["holdout"]], ["retain"] * 4 + ["exclude"])
        for r in [x for pair in pairs for x in pair] + other["holdout"]:
            self.assertRegex(r["source_sha256"], "^[a-f0-9]{64}$")

    def test_edition_alias_needs_the_article_id_and_the_original_figures(self):
        title = "가계의 주식 매수 전환과 통화량 증가율 변화 발표"
        top = "주식시장에서 개인의 매수세가 늘면서 이달 가계 통화량 증가폭은 직전 달보다 15% 줄었다."
        figure = "이번 달 개인 순매수 규모는 총 4300억원을 기록했다."
        short = item((title, top + " " + figure), "https://tv.edaily.co.kr/News/NewsRead?NewsId=12345678901234567&Kind=257")
        full = item((title, top + " " + figure + " 세부 업종별 차이가 컸다."),
                    "https://www.edaily.co.kr/News/Read?newsId=12345678901234567")
        full["telegram_core_fact"] = top + " 개별 업종의 비중은 달랐다."
        self.assertTrue(tg.same_publisher_edition(full, short))
        self.assertTrue(tg.same_publisher_edition(short, full))
        tg.record_seen_alerts([full], NOW)
        self.assertFalse(tg.filter_previously_seen_alerts([short], NOW)[0])
        for override in (dict(link=full["link"][:-1] + "6"),
                         dict(link=full["link"].replace("edaily.co.kr", "else.example")),
                         dict(source_title="[정정] " + title),
                         dict(source_body=full["source_body"].replace("4300", "5300")),
                         dict(telegram_core_fact=top + " 금융당국은 기준을 변경했다."),
                         dict(body_verified=False)):
            self.assertFalse(tg.same_publisher_edition({**full, **override}, short), override.keys())

    def test_technical_background_is_not_a_new_factory_decision(self):
        title = "차세대 인공지능 기판... 주요 장비 회사에 관심 쏠린 이유"
        top = "장비 제조사들은 대형 컴퓨터용 기판 생산설비를 확충하기 위해 모두 7조원을 투자한다고 밝혔다."
        a = item((title, top + " 원판당 생산량은 40개에서 14개로 줄어든다."))
        b = item((title.replace("...", "…") + " [산업리뷰]", top + " 통상 적층 횟수에 따라 수율은 12% 낮아진다."),
                 "https://news.example/new")
        self.assertTrue(tg.same_publisher_edition(b, a))
        for suffix in (" 실제 1분기 생산량이 20% 줄었다.", " 신규 계약을 체결했다.", " 납기가 지연됐다."):
            changed = {**b, "telegram_core_fact": b["telegram_core_fact"] + suffix}
            self.assertFalse(tg.same_publisher_edition(changed, a))
        self.assertFalse(tg.same_publisher_edition({**b, "published": (NOW + dt.timedelta(days=2)).isoformat()}, a))

    def test_same_budget_with_revised_installment_is_new(self):
        title = "알파제조, 생산시설 4조원 투자"
        text = ("알파제조는 신규 투자에 나선다고 26일 공시했다. 공시된 투자 규모는 3조원이다. "
                "알파제조는 2028년까지 국내 공장에 3조원을 투입한다. 2030년까지 설비 개선에 1조원을 투자한다. "
                "총 투자 규모는 4조원이다.")
        a = item((title, text))
        b = item(("[속보]" + title, text + " 업계는 이번 소식을 관심 있게 지켜본다."), "https://wire.example/b")
        event = m.source_event_identity(a)
        self.assertTrue(event.startswith("source_event:v2:disclosed_capex:"))
        self.assertEqual(event, m.source_event_identity(b))
        for before, after in (("2030", "2031"), ("1조원", "9천억원"), ("국내", "일본"), ("공시했다", "철회했다")):
            changed = item((title, text.replace(before, after)))
            self.assertNotEqual(m.source_event_identity(changed), event)
        changed = item((title, text.replace("2028", "2029")))
        for x in (a, b, changed):
            x["telegram_core_fact"] = q.scoped_market_change_core(x["source_title"], x["source_body"])
        tg.record_seen_alerts([a], NOW)
        self.assertFalse(tg.filter_previously_seen_alerts([b], NOW)[0])
        self.assertTrue(tg.filter_previously_seen_alerts([changed], NOW)[0])
        self.assertIn("2029년", changed["telegram_core_fact"])

    def test_benchmarks_require_the_population_period_and_evidence(self):
        tests = [
            ("신용융자 잔고 8거래일 연속 증가", "금융투자협회에 따르면 지난 21일 기준 유가증권시장과 코스닥시장의 "
             "신용거래융자 잔고는 17조원으로 집계됐다. 신용융자 잔고는 8거래일 연속 증가했다.",
             "kr_margin_balance", "17조", "18조", [("코스닥시장", "선물시장"), ("8거래일", "9거래일"), ("증가", "감소")]),
            ("국민연금 국내주식 운용 규정 변경", "국민연금 기금운용위원회는 내년 2월부터 국내주식의 전략적 자산배분 "
             "허용범위를 ±3%p로 조정하기로 했다. 내년 국내주식 목표 비중은 20%다. 주식 편입 범위는 17~23%다.",
             "pension_allocation_band", "2월", "3월", [("±3", "±5"), ("조정하기로 했다", "조정할 수 있다")]),
            ("은행주 실적 눈높이, 미래금융과 한빛금융 엇갈려", "에프앤가이드에 따르면 미래금융의 내년 영업이익 컨센서스는 "
             "120억원으로 2개월 전(100억원)보다 20% 높아졌다. 한빛금융의 내년 영업이익 컨센서스는 80억원으로 "
             "2개월 전(100억원)보다 20% 낮아졌다.", "paired_consensus_revisions", "2개월", "3개월",
             [("120억원", "110억원"), ("한빛금융", "푸른은행"), ("낮아졌다", "높아졌다"), ("에프앤가이드", "업계")]),
            ("산은, 생산적 금융 180조 계획", "한국산업은행이 생산적 금융 프로그램을 120조원에서 180조원으로 확대한다. "
             "금융 백서에 따르면 산은은 지원 규모를 180조원으로 늘려 2028년부터 3년간 운용할 계획이다. "
             "8월 말 기준 첨단전략산업 공급액은 13조원이다.", "policy_bank_program",
             "2028", "2029", [("늘려", "줄여"), ("확대한다", "확대할지 검토한다"), ("지원 규모를 180", "지원 규모를 160")]),
        ]
        for title, body, stage, old, new, errors in tests:
            with self.subTest(stage=stage):
                fact = m.measured_market_change(title, body)
                self.assertTrue(fact)
                self.assertEqual(fact[0], stage)
                self.assertIn(old, fact[2])
                self.assertTrue(m.core_focus_aligned(title, fact[2]))
                a = item((title, body))
                key = m.source_event_identity(a)
                self.assertTrue(key.startswith("source_event:v2:" + stage + ":"), key)
                self.assertEqual(key, m.source_event_identity(item((title, body + " 더 자세한 내용은 뒤에 나왔다."))))
                self.assertNotEqual(key, m.source_event_identity(item((title, body.replace(old, new)))))
                self.assertFalse(m.measured_market_change(title, ""))
                for x, y in errors:
                    self.assertFalse(m.measured_market_change(title, body.replace(x, y)), y)
                self.assertIn("measured_market_change_terms_mismatch",
                              q.source_core_fact_errors({**a, "telegram_core_fact": fact[2].replace(old, new)}))

    def test_war_context_does_not_make_a_human_interest_story_market_news(self):
        evidence = "energy_geopolitics_or_supply_risk"
        story = ("우크라이나에서는 러시아와 성탄 휴전이 이뤄지며 아이들이 오랜만에 광장에 모였다. "
                 "소년은 올해 처음으로 광장에 불을 밝힌 기념 장식을 보며 감탄했다.")
        for title in ("우크라 소년, 태어나 처음 본 성탄 장식에 감탄",
                      "휴전 속 우크라 가족의 오랜만의 나들이",
                      "Families reunite during a ceasefire in Ukraine"):
            self.assertFalse(m.foreground_evidence_is_material(title, story, evidence))
            self.assertNotEqual(m.assess(title, story)["disposition"], "keep")
        self.assertFalse(m.foreground_evidence_is_material(
            "Families reunite during a ceasefire in Ukraine", "Ukraine families met during a ceasefire.", evidence))
        for headline in (STRIKE[0], "휴전 속 우크라 전력망 피격", "러시아와 우크라이나 휴전 연장 합의",
                         "Oil rises despite ceasefire talks", "호르무즈 통항 재개"):
            self.assertTrue(m.foreground_evidence_is_material(headline, STRIKE[1], evidence))
        self.assertEqual(m.assess(*STRIKE)["disposition"], "keep")
        self.assertTrue(m.foreground_evidence_is_material(
            "양국, 석유 회수 프로젝트 추진 발표", "두 나라가 협상에 따라 원유 회수 사업을 발표했다.", evidence))
        self.assertTrue(m.foreground_evidence_is_material("철강사 합병 협상", story, "corporate_transaction"))

    def test_index_ownership_is_not_a_constituent_or_a_reprint(self):
        title = "코스피 외국인 비중 6개월 만에 최저"
        ratio = ("26일 한국거래소에 따르면 코스피 기업 시가총액 대비 외국인 보유 비중은 "
                 "지난 21일 기준 32.41%로 집계됐다. 6개월 만에 가장 낮았다. ")
        flow = "외국인은 이달 들어 유가증권시장에서 2조3천억원을 순매도했다."
        body = ratio + flow + " 한빛전자 외국인 지분율은 41.3%로 나타났다."

        def article(headline, text, path):
            row = dict(item((headline, text), "https://news.example/" + path), title=headline,
                       published=NOW, source_abstract=text, publisher="연합뉴스")
            candidate = q.build_verified_korean_business_alert(row, NOW)
            selected = q.compact_quality_final_alerts([candidate], 7)
            self.assertEqual(len(selected), 1, candidate.get("_exclusion_reason"))
            self.assertFalse(q.source_core_fact_errors(selected[0]))
            return selected[0]

        a = article(title, body, "a")
        core = a["telegram_core_fact"]
        self.assertIn("21일 기준 32.41%", core)
        self.assertIn(flow, core)
        self.assertNotIn("41.3%", core)
        key = m.source_event_identity(a)
        self.assertTrue(key.startswith("source_event:v2:krx_foreign_share:"))
        tg.record_seen_alerts([a], NOW)
        alternate = body.replace("3천억원", "3000억원").replace("이달 들어", "이번 달에만")
        b = article("코스피 외인 비중 6개월만 최저…팔자 지속", alternate, "b")
        self.assertEqual(m.source_event_identity(b), key)
        self.assertFalse(tg.filter_alerts_for_run_mode([b], NOW, True)[0])
        for headline in ("외인 '팔자' 지속…코스피 보유 비중 6개월 만에 최저",
                         "외국인 ‘팔자’에 코스피 보유 비중 6개월 만에 최저"):
            syndicated = article(headline, body.replace("한국거래소", "한국거래소와 연합뉴스"), "wire")
            self.assertEqual(m.source_event_identity(syndicated), key)
            self.assertFalse(tg.filter_alerts_for_run_mode([syndicated], NOW, True)[0])
            self.assertFalse(m.measured_market_change(headline, body.replace("코스피 기업", "코스닥 기업")))
        for old, new in (("21일", "22일"), ("32.41%", "32.35%"), ("2조", "3조")):
            changed = article(title, body.replace(old, new), "c")
            self.assertIn(new, changed["telegram_core_fact"])
            self.assertNotEqual(key, m.source_event_identity(changed))
            self.assertTrue(tg.filter_alerts_for_run_mode([changed], NOW, True)[0])
        for old, new in (("한국거래소", "업계"), ("유가증권시장", "코스닥시장"), ("순매도", "순매수"),
                         ("시가총액 대비", "한빛전자"), ("32.41%", "32.41%포인트"), (flow, "")):
            self.assertFalse(m.measured_market_change(title, body.replace(old, new)))
        self.assertFalse(m.measured_market_change(title.replace("6개월", "1개월"), body))
        self.assertFalse(m.measured_market_change("[정정] " + title, body))
        high = title.replace("코스피", "코스닥").replace("최저", "최고")
        inflow = (body.replace("코스피", "코스닥").replace("유가증권", "코스닥")
                  .replace("낮았다", "높았다").replace("순매도", "순매수"))
        self.assertEqual(m.measured_market_change(high, inflow)[0], "krx_foreign_share")
        self.assertFalse(m.measured_market_change(high, body))

    def test_only_confirmed_market_falls_share_a_day_key(self):
        slide = item(("삼전닉스 프리마켓 동반 급락",
                      "삼성전자는 6.4%, SK하이닉스는 7.3% 하락했다."))
        sidecar = item(("코스피 매도 사이드카 발동", "코스피에서 매도 사이드카가 발동됐다."),
                       "https://news.example/sidecar")
        key = m.KOREA_SELLOFF_PREFIX + DAY
        self.assertEqual(m.source_event_identity(slide), key)
        self.assertEqual(m.source_event_identity(sidecar), key)
        for headline in ("예금보다 못한 종목은 얼마나 되나", "삼성전자·SK하이닉스 공급 전망",
                         "삼전닉스 실적 급락", "코스피 매도 사이드카 발동 우려"):
            self.assertFalse(m.korea_semiconductor_selloff_episode_identity(
                item((headline, slide["source_body"] + " " + sidecar["source_body"]))))
        for row in ("삼성전자는 6.4% 상승했고 SK하이닉스는 7.3% 하락했다.",
                    "삼성전자와 SK하이닉스의 매출은 각각 6.4%, 7.3% 하락했다."):
            self.assertFalse(m.korea_semiconductor_selloff_episode_identity(dict(slide, source_body=row)))
        self.assertFalse(m.korea_semiconductor_selloff_episode_identity(
            dict(sidecar, source_body="코스피 매도 사이드카 발동 가능성이 제기됐다.")))
        # A v163 receipt with this same day key actually discussed HBM share.
        tg.record_seen_alerts([item(SHARE, "https://news.example/share")], NOW)
        state = tg.load_seen_state()
        state["seen"]["event:" + tg.digest_seen(key)] = dict(
            next(iter(state["seen"].values())), source_event_identity=key)
        tg.save_seen_state(state, NOW)
        self.assertTrue(tg.filter_alerts_for_run_mode([slide], NOW, True)[0])
        tg.record_seen_alerts([slide], NOW)
        self.assertFalse(tg.filter_alerts_for_run_mode([sidecar], NOW, True)[0])
        self.assertTrue(tg.filter_alerts_for_run_mode(
            [dict(sidecar, published=(NOW + dt.timedelta(days=1)).isoformat())], NOW, True)[0])

    def test_unrelated_articles_do_not_share_background_issuer_aliases(self):
        story = item(("한빛설계, 국내 매출 공개",
                      "한빛설계는 올해 매출을 공개했다. 고객사 삼성전자의 실적도 언급했다."))
        other = item(("정부, 국내 AI 사업 설명", "정부는 국내 AI 사업 예산을 설명했다. 삼성전자의 지난 실적을 인용했다."),
                     "https://news.example/ai")
        self.assertFalse(q.semantic_event_theme(story))
        self.assertFalse(q.semantic_event_theme(other))
        self.assertNotEqual(q.alert_dedup_key(story), q.alert_dedup_key(other))
        self.assertIn("earnings", q.semantic_event_theme(item(("삼성전자 실적 발표", "삼성전자 실적을 발표했다."))))
        portfolio = item(("삼전 차세대 기술 공개", "삼성전자가 HBM과 차세대 메모리 로드맵을 소개했다."))
        rewrite = item(("삼성전자 메모리 생태계 확장", "행사에서 삼성전자는 HBM 기술을 공개했다."))
        self.assertEqual(q.alert_dedup_key(portfolio), q.alert_dedup_key(rewrite))
        recap = item(("[국내 10대 뉴스] 레버리지 ETF 급락",
                      "레버리지 ETF의 기본예탁금은 지난 7월 31일 올랐다."))
        self.assertNotIn("2026-07-31", q.semantic_event_theme(recap))
        self.assertIn("roundup", q.low_impact_live_publication_reason(recap, NOW))

    def test_foreign_net_purchase_does_not_inherit_example_amount(self):
        title = "삼성전자·SK하이닉스, 외국인 순매수 규모 발표"
        body = "외국인은 사흘간 삼성전자와 SK하이닉스 주식을 합계 8200억원 순매수했다."
        row = dict(item((title, body)), title=title, published=NOW, source_abstract=body, publisher="테스트")
        result = q.build_verified_korean_business_alert(row, NOW)
        self.assertIn("8200억원", result["telegram_core_fact"])
        self.assertNotIn("4.5조원", str(result))

    def test_event_equivalence_and_changes(self):
        controls = [
            (FLOW, FLOW_ALT, ["2억", "18∼", "달러"], ["3억", "17∼", "유로"]),
            (SHARE, SHARE_ALT, ["40%", "2027년", "출하량", "카운터포인트리서치"], ["39%", "2028년", "매출액", "옴디아"]),
            (STRIKE, ("성탄 휴전 만료한 뒤 러시아 재공격", STRIKE[1] + " 부상자는 18명이다."),
             ["키이우에", "공격을", "공격을"], ["키이우 항만에", "추가 공격을", "공격으로 전력망 피해를"]),
            (WARNING, ("중국, 반도체 수출 규제에 반발", WARNING[1] + " 책임은 미국에 있다고 밝혔다."),
             ["경고했다", "법안을", "시행하면"], ["경고했다. 수출금지를 결정했다", "법안 H.R. 1234를", "시행했다"]),
        ]
        for before, after, old, new in controls:
            with self.subTest(topic=before[0]):
                first = m.source_event_identity(item(before))
                self.assertTrue(first.startswith(m.REPORTED_MARKET_PREFIXES), first)
                self.assertEqual(first, m.source_event_identity(item(after)))
                for left, right in zip(old, new):
                    changed = (before[0], before[1].replace(left, right))
                    self.assertNotEqual(first, m.source_event_identity(item(changed)), changed)
                self.assertNotEqual(first, m.source_event_identity({**item(before), "body_verified": False}))
                self.assertNotEqual(first, m.source_event_identity(item(("정정 " + before[0], before[1]))))
        self.assertFalse(m.reported_market_event(*FLOW, ""))
        self.assertFalse(m.reported_market_event(FLOW[0], FLOW[1].replace("24일", "35일"), DAY))
        self.assertFalse(m.reported_market_event(SHARE[0], "AI 분석\n" + SHARE[1] + "\n원문은 다르다.", DAY))

    def test_preopen_same_chip_outlook_across_publishers_and_lanes(self):
        first = ("美 칩수출통제법, 中과 AI 기술 격차 2개월 더 벌릴 것",
                 "미국 의회가 통과시킨 반도체 수출통제법으로 중국과 AI 기술 격차를 "
                 "2개월 더 벌릴 수 있다고 뉴욕타임스가 보도했다.")
        later = ("인공지능 반도체 수출통제법 대중국 기술격차 2개월 늘릴 듯-NYT",
                 "NYT 분석에 따르면 수출 통제로 중국에 대한 미국의 우위를 최소 2개월 더 연장할 것으로 보인다.")

        def matches(a, b):
            return m.same_headline_event(a[0], b[0], a[1], b[1])

        self.assertTrue(matches(first, later))
        self.assertTrue(matches(later, first))
        for months in ("3개월", "6개월"):
            self.assertTrue(matches(*(tuple(s.replace("2개월", months) for s in pair)
                                      for pair in (first, later))))
        for change in [
            tuple(s.replace("2개월", "3개월") for s in later),
            tuple(s.replace("NYT", "로이터") for s in later),
            (later[0], later[1].replace("최소", "최대")),
            (later[0], later[1].replace("2개월", "4개월")),
            (later[0], later[1] + " 미국 대통령은 법안에 서명했다."),
            ("정정 " + first[0], first[1]),
            (first[0], first[1] + " 수출 제한이 시행됐다."),
            (first[0], first[1] + " 관련 수출액은 8% 감소했다."),
        ]:
            self.assertFalse(matches(first, change), change)
            self.assertFalse(matches(change, first), change)
        with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
            tg.record_seen_alerts([item(first)], NOW)
        other = item(later, "https://other.example/chips")
        with patch.object(tg, "canonical_alert_for_seen", side_effect=lambda a: a):
            for live in (False, True):
                fresh, skipped = tg.filter_alerts_for_run_mode([other], NOW, live)
                self.assertEqual(fresh, [])
                self.assertEqual(skipped, [other])

    def test_talks_claim_requires_prior_action_same_target_and_explicit_caveat(self):
        first = item(("트럼프 쿠바 공습 소식에 달러 강세", "미국이 쿠바를 공습하면서 달러 지수가 0.3% 상승했다."))
        quote = "트럼프 대통령은 인터뷰에서 쿠바가 대화할 준비가 돼 있다고 밝혔다."
        caveat = "쿠바 정부가 협상 의사를 전달했는지는 확인되지 않았다."
        title = "쿠바 직접 공격한 미국…트럼프 쿠바는 대화할 준비 돼 있다"
        later = item((title, quote + " " + caveat), "https://wire.example/b")
        later["published"] = (NOW + dt.timedelta(hours=8)).isoformat()
        self.assertEqual(q.primary_headline_measure_core(title, later["source_body"], DAY), quote + " " + caveat)
        self.assertTrue(tg.repeated_attack_commentary(later, first))
        self.assertFalse(tg.repeated_attack_commentary(first, later))
        for change in (dict(source_title="이란 직접 공격한 트럼프"), dict(source_title="트럼프 쿠바 공습 검토"),
                       dict(body_verified=False), dict(source_title="미국 쿠바 공습")):
            self.assertFalse(tg.repeated_attack_commentary(later, {**first, **change}))
        for change in (dict(source_body=quote), dict(body_verified=False), dict(source_title="쿠바 공격 직후 회담 합의"),
                       dict(published=(NOW - dt.timedelta(minutes=1)).isoformat()),
                       dict(published=(NOW + dt.timedelta(hours=19)).isoformat())):
            self.assertFalse(tg.repeated_attack_commentary({**later, **change}, first))
        for update in ("이후 협상을 개시했다.", "양국이 휴전에 합의했다.", "원유 공급에 차질이 생겼다.",
                       "추가 공습을 단행했다.", "국제유가는 5% 급등했다.", "쿠바 정부가 반박했다."):
            followup = later["source_body"] + " " + "후속 취재. " * 200 + update
            self.assertFalse(tg.repeated_attack_commentary({**later, "source_body": followup}, first))
        for prev, next_mode in (("live", "preopen"), ("preopen", "live"), ("live", "live")):
            with patch.object(tg, "SEEN_PATH", tg.SEEN_PATH.with_name(prev + next_mode + ".json")):
                with patch.dict(os.environ, RADAR_RUN_MODE=prev):
                    tg.record_seen_alerts([first], NOW)
                with patch.dict(os.environ, RADAR_RUN_MODE=next_mode), patch.object(tg, "_seen_match_trace", wraps=tg._seen_match_trace) as trace:
                    fresh, blocked = tg.filter_alerts_for_run_mode([later], NOW + dt.timedelta(hours=9), next_mode == "live")
                    self.assertEqual((len(fresh), len(blocked)), (0, 1))
                    self.assertEqual(trace.call_args.args[-1], "attack_commentary")

    def test_cross_midnight_shorter_reprint_but_not_new_supply_damage(self):
        first = item(("러, 성탄 휴전 끝나자 우크라 공격…북한산 미사일 사용",
                      "젤렌스키는 휴전 종료 후 1시간 만에 탄도미사일 14발이 발사됐다고 밝혔다."))
        later = item(("젤렌스키, 러 성탄절 휴전 종료 직후 북한산 미사일 공습 언급",
                      "러시아가 우크라이나를 공격했다고 젤렌스키가 밝혔다. "
                      "휴전 종료 한 시간 이내에 탄도 미사일 14발이 발사됐다. 발전소도 피해를 입었다."),
                     "https://other.example/next-day")
        later["published"] = (NOW + dt.timedelta(hours=8)).isoformat()
        later["telegram_core_fact"] = "젤렌스키는 러시아가 우크라이나를 공습했다고 밝혔다."
        self.assertTrue(tg.repeated_truce_statement(later, first))
        tg.record_seen_alerts([first], NOW)
        with patch.object(tg, "canonical_alert_for_seen", side_effect=lambda a: a):
            self.assertFalse(tg.filter_alerts_for_run_mode([later], NOW + dt.timedelta(hours=9), True)[0])
        for change in (dict(telegram_core_fact="발전소가 파손돼 전력 공급이 중단됐다."),
                       dict(source_body=later["source_body"].replace("14발", "16발")),
                       dict(source_title="러, 성탄 휴전 종료 후 추가 공습"),
                       dict(published=(NOW + dt.timedelta(days=2)).isoformat()),
                       dict(body_verified=False)):
            self.assertFalse(tg.repeated_truce_statement(dict(later, **change), first))

    def test_skip_trace_distinguishes_another_source_and_does_not_log_text(self):
        original = item(FLOW)
        later = item(FLOW_ALT, "https://other.example/news?utm_source=ref")
        revised = item((FLOW[0], FLOW[1].replace("875만", "890만")), "https://news.example/revised")
        tg.record_seen_alerts([original], NOW)
        with patch("builtins.print") as log:
            fresh, skipped = tg.filter_alerts_for_run_mode([original, later, revised], NOW, True)
        self.assertEqual(skipped, [original, later])
        self.assertEqual([a["link"] for a in fresh], [revised["link"]])
        prefix = "GAMEJOA radar receipt match: "
        lines = [c.args[0] for c in log.call_args_list if c.args[0].startswith(prefix)]
        self.assertEqual(len(lines), 2)
        self.assertNotIn("https", str(lines))
        self.assertNotIn("알파테크", str(lines))
        same, other = (json.loads(line[len(prefix):]) for line in lines)
        prior = hashlib.sha256(original["link"].encode()).hexdigest()[:24]
        self.assertEqual(same["candidate"], prior)
        self.assertIn("url", same["prior"][prior])
        self.assertEqual(other["candidate"], hashlib.sha256(b"https://other.example/news").hexdigest()[:24])
        self.assertEqual(other["rule"], "event")
        self.assertEqual(other["prior"], {prior: ["event"]})
        self.assertEqual(tg._seen_match_trace("", "", "", [{"link": "https://["}], "headline"),
                         {"candidate": "", "prior": {"": []}, "rule": "headline"})

    def test_staged_investment_reprint_keeps_changed_terms_and_exercise_fresh(self):
        first = item(("한빛글로벌, 하늘뷰티 인수 추진",
                      "한빛글로벌은 이달 초 하늘뷰티 지분 15% 인수를 완료했다. "
                      "거래금액은 1000억원 안팎으로 알려졌다. "
                      "잔여 지분 85%에 대한 콜옵션 행사가격은 추후 산정한다."))
        rewrite = item(("상장 앞둔 한빛글로벌, 하늘뷰티 대상 전략적 투자",
                        "한빛글로벌은 이달 초 하늘뷰티 지분 일부를 인수한 것으로 알려졌다. "
                        "향후 잔여 지분을 추가로 확보할 수 있는 조건도 계약에 담겼다."),
                       "https://other.example/shorter")
        a = m.staged_acquisition_terms(first["source_title"], first["source_body"], DAY)
        b = m.staged_acquisition_terms(rewrite["source_title"], rewrite["source_body"], DAY)
        self.assertTrue(a and b)
        self.assertTrue(m.same_staged_acquisition(b, a))
        self.assertFalse(m.same_staged_acquisition(a, b))
        self.assertIn(":staged_acquisition:", m.source_event_identity(first))
        with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
            tg.record_seen_alerts([first], NOW)
        self.assertEqual(tg.filter_alerts_for_run_mode([rewrite], NOW, True), ([], [rewrite]))
        for old, new in (("15%", "20%"), ("1000억원", "2000억원"), ("85%", "80%"),
                         ("이달 초", "지난달 초"), ("이달 초", "이달 말"),
                         ("하늘뷰티", "새빛뷰티"), ("한빛글로벌", "다른글로벌")):
            changed = dict(first, source_title=first["source_title"].replace(old, new),
                           source_body=first["source_body"].replace(old, new),
                           telegram_core_fact=first["source_body"].replace(old, new),
                           link="https://other.example/changed")
            self.assertNotEqual(m.source_event_identity(first), m.source_event_identity(changed))
            self.assertTrue(tg.filter_alerts_for_run_mode([changed], NOW, True)[0], new)
        for extra in (" 정정", " 잔여 지분 인수 완료", " 콜옵션 행사", " 계약 철회"):
            changed = dict(rewrite, source_title=rewrite["source_title"] + extra)
            self.assertFalse(m.staged_acquisition_terms(changed["source_title"], changed["source_body"], DAY))
        for price in ("거래금액은 2000억원이다.", "인수가격은 약 2000억원이다."):
            changed = dict(rewrite, source_body=rewrite["source_body"].replace("알려졌다.", "알려졌다. " + price),
                           link="https://other.example/price-change")
            terms = m.staged_acquisition_terms(changed["source_title"], changed["source_body"], DAY)
            self.assertTrue(terms)
            self.assertFalse(m.same_staged_acquisition(terms, a))
        unknown_price = rewrite["source_body"].replace("알려졌다.", "알려졌다. 인수가격은 1조5000억원이다.")
        self.assertFalse(m.staged_acquisition_terms(rewrite["source_title"], unknown_price, DAY))
        self.assertFalse(m.staged_acquisition_terms(first["source_title"], first["source_body"], ""))
        self.assertFalse(m.source_event_identity(dict(first, body_verified=False)))

    def test_staged_acquisition_migration_requires_matching_delivered_source(self):
        proof = next(p for p in m.verified_event_aliases() if p.get("source_acquisition_terms"))
        state = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(state)
        self.assertFalse(state["seen"])
        entry = dict(title=proof["source_title"], link=proof["link"],
                     first_seen_kst="2026-12-29T19:02:00+09:00", source_body_digest="wrong")
        state["seen"]["legacy"] = entry
        tg.migrate_seen_verified_event_aliases(state)
        self.assertNotIn("source_acquisition_terms", entry)
        entry["source_body_digest"] = proof["source_body_digest"]
        tg.migrate_seen_verified_event_aliases(state)
        self.assertEqual(entry["source_acquisition_terms"], proof["source_acquisition_terms"])
        self.assertEqual(state["seen"]["event:" + tg.digest_seen(proof["source_event_identity"])]["first_seen_kst"],
                         entry["first_seen_kst"])

    def test_sector_credit_outlook_preserves_divergence_not_only_background_backlog(self):
        title = "반도체·조선·전력기기 내년 전망"
        overview = ("국내 신용평가 3사의 2027년 산업 전망을 종합하면 한국신용평가는 메모리반도체·조선·전력기기, "
                    "한국기업평가는 반도체·조선, NICE신용평가는 조선·전력기기를 긍정적으로 평가했다.")
        revision = ("한신평과 한기평은 메모리반도체의 신용도 전망을 긍정적으로 평가했지만 "
                    "나신평은 기존 긍정적에서 안정적으로 조정했다.")
        reason = "나신평 본부장은 AI 투자여력 저하, 전력 인프라 및 데이터센터 건축 지연을 위험으로 꼽았다."
        backlog = "전력기기 수주잔고는 44조원으로 7.7배 늘었다."
        source = " ".join((overview, revision, reason, backlog))
        expected = " ".join((overview.replace("국내 신용평가 3사의 2027년 산업 전망을 종합하면", "2027년 산업 전망:"), revision, reason))
        self.assertEqual(q.material_detail_core(title, m.source_sentences(source)), expected)
        alert = dict(item((title, source)), telegram_core_fact=backlog)
        self.assertTrue(q.source_core_fact_errors(alert))
        self.assertFalse(q.source_core_fact_errors(dict(alert, telegram_core_fact=expected)))
        self.assertFalse(q.material_detail_core(title, m.source_sentences(source.replace(revision, ""))))
        headline = "AI가 밀고 수주잔고가 받치고…반도체·조선·전력기기 전망"
        period = "국내 주요 전력기기 3사의 합산 수주잔고는 2021년 말 5조7000억원에서 올해 9월 말 약 44조원으로 7.7배 늘었다."
        detailed = q.material_detail_core(headline, m.source_sentences(source + " " + period))
        self.assertIn(period, detailed)
        block = f'1) {headline}\n- 핵심: {detailed}\n- 출처: <a href="https://news.example/report">원문 뉴스보기</a>'
        self.assertFalse(q.compact_alert_block_errors(block))

    def test_customer_counts_need_financial_evidence_not_vague_revenue_aspiration(self):
        title = "알파테크, AI 클라우드 출시 3개월 고객 100곳 돌파"
        body = ("알파테크는 AI 플랫폼 계약 고객사 100곳을 확보했다고 발표했다. "
                "2027년 수천만 위안 신규 매출을 기대하지만 구체적인 매출 가이던스 수치는 제시되지 않았다. "
                "글로벌 출판 시장은 1338억 달러에 이를 전망이다.")
        self.assertEqual(m.assess(title, body)["disposition"], "exclude")
        for added in (" 플랫폼 서비스 매출액은 300만 달러를 기록했다.",
                      " 고객 공급계약의 계약금액은 500만 달러다."):
            self.assertNotEqual(m.foreground_noise_reason(title, body + added),
                                "customer_count_publicity_without_priced_contract_or_realized_revenue")

    def test_short_ai_reaction_is_not_a_second_earnings_or_investment_release(self):
        body = ("2027년 투자에 1억5000만 달러를 배정했지만 지분 희석 부담이 커질 수 있습니다. "
                "< 초이스스탁 AI 투자속보 >")
        title = "알파테크, 투자 계획 발표 속 지분 희석 우려 부각"
        self.assertEqual(m.assess(title, body)["disposition"], "exclude")
        for update in (" 회사는 30일 새 공급계약 체결을 발표했다.",
                       " 30일 주가는 전날보다 8.5% 하락한 12달러에 마감했다."):
            self.assertNotEqual(m.foreground_noise_reason(title, body + update),
                                "publisher_ai_reaction_without_new_sourced_event")
        self.assertNotEqual(m.foreground_noise_reason(title, body.replace("초이스스탁 AI 투자속보", "통신사 취재")),
                            "publisher_ai_reaction_without_new_sourced_event")

    def test_administrative_and_retrospective_profiles_do_not_borrow_background_financial_terms(self):
        negatives = [
            ("알파테크, 데이터센터 상표 출원", "상표를 출원했다. 향후 매출 확대를 기대한다."),
            ("알파항공 회장, 인수 돌아가도 같은 결정", "매거진 인터뷰에서 과거 인수 소회를 밝혔다. 방산 비중은 58%다."),
            ("30대 여성 고용률 10년 새 상승", "최근 10년간 고용률이 15%포인트 상승했다."),
            ("알파 사장·베타 사장, 전문경영인 자사주 1·2위", "올해 경영인 자사주 취득액을 조사했다. 보상으로 받은 주식이 61.6%다."),
            ("알파바이오, 자폐 임상 면허 갱신", "연간 면허를 갱신했으나 새로운 임상 결과는 없다."),
        ]
        for title, body in negatives:
            with self.subTest(title=title):
                self.assertEqual(m.assess(title, body)["disposition"], "exclude")
        for title, body in [
            ("알파테크, 데이터센터 상표 등록과 공급계약 체결", "이날 공급계약 500억원을 체결했다."),
            ("알파바이오, 임상 면허 갱신·중단 시험 재개", "안전성 보류가 해제돼 시험을 재개했다."),
            ("알파 사장, 자사주 1만주 신규 매수", "30일 1만주를 30억원에 장내 매수했다고 공시했다."),
        ]:
            with self.subTest(title=title):
                self.assertFalse(m.foreground_noise_reason(title, body))

    def test_headline_money_prefers_announced_transaction_and_guidance(self):
        title = "알파해운, 유조선 7000만 달러 매각..순현금 3100만 달러 확보"
        fact = ("알파해운이 유조선을 특수관계사에 7000만 달러에 매각해 대출 상환 후 거래비용 차감 전 "
                "3100만 달러의 순현금을 확보한다고 29일 발표했다.")
        background = "매각이 마무리되면 알파해운의 선단은 5만톤 선박 2척과 30만톤 선박 3척으로 구성된다."
        self.assertEqual(q.headline_money_announcement_core(title, [fact, background]), fact)
        self.assertEqual(q.headline_money_announcement_core(title, [background]), "")
        guidance = "알파모빌리티, 2027년 매출 가이던스 1억2000만 달러"
        primary = ("알파모빌리티가 2027년 매출 가이던스로 1억2000만 달러, 조정 EBITDA로 1300만 달러를 "
                   "제시하고 2026년 매출은 8300만 달러, 조정 EBITDA는 900만 달러로 수정한다고 29일 발표했다.")
        revisions = ["매출 가이던스는 기존 8500만 달러에서 8300만 달러로 낮췄다.",
                     "조정 EBITDA 가이던스는 기존 700만 달러에서 900만 달러로 높였다."]
        core = q.headline_money_announcement_core(guidance, [primary, *revisions])
        self.assertEqual(core, primary + " 2026년 매출 목표는 하향, 조정 EBITDA 목표는 상향했다.")
        self.assertTrue(q.core_sentence_is_complete(core))
        alert = item((guidance, " ".join([primary, *revisions])))
        fx = q.build_alert_fx_conversion(dict(alert, telegram_core_fact=core), {"rates": {}}, NOW)
        self.assertTrue(q.compact_converted_core(core, fx))

    def test_retrospective_funding_profile_keeps_new_financing_and_credit_events(self):
        title = "[조달 워치] 알파카드, 만기·채널 다변화"
        body = "알파카드의 올 3분기 평균 조달금리는 지난해 말 3.5%에서 3.9%로 올랐다."
        self.assertEqual(m.assess(title, body)["disposition"], "exclude")
        for extra in (" 이날 신규 회사채 3000억원을 발행했다.", " 신용등급을 하향했다."):
            self.assertNotEqual(m.foreground_noise_reason(title, body + extra),
                                "retrospective_treasury_profile_without_new_financing_or_credit_event")

    def test_port_claim_uses_report_date_and_preserves_casualty_updates(self):
        title = '후티 "사우디 공격에 28명 숨져"'
        first = ('29일(현지시간) 로이터통신에 따르면 후티는 항구도시 모카에서 발생한 사우디 공격으로 '
                 '사망자가 최소 28명으로 늘었다고 밝혔다. 후티는 12명이 다쳤다고 주장했다. '
                 '예멘 정부는 민간인 공격을 부인했다.')
        other = ('26일 사나 공격 사진. 후티는 사우디가 항구도시 모카를 공격해 지금까지 28명이 사망했다고 '
                 '오늘(29일) 밝혔습니다. 로이터는 부상자도 12명이라고 전했다. 정부는 민간인 공격을 부인했다.')
        a = m.port_casualty_claim_terms(title, first, '2026-12-29T20:00+09:00')
        b = m.port_casualty_claim_terms(title, other, '2026-12-30T05:00+09:00')
        self.assertTrue(a)
        self.assertEqual(a, b)
        self.assertEqual(a['report_date'], '2026-12-29')
        self.assertNotEqual(a, m.port_casualty_claim_terms(title, other.replace('28명이', '31명이'), '2026-12-30'))
        self.assertNotEqual(a, m.port_casualty_claim_terms(title, other.replace('오늘(29일)', '오늘(30일)'), '2026-12-30'))

    def test_headline_material_risks_are_not_lost_to_earnings_numbers(self):
        release = '알파메디컬은 상반기 순손실 1억원을 기록했다고 29일 발표했다.'
        warning = '회사는 계속기업으로서의 존속 능력에 중대한 의문이 있다고 공시했다.'
        title = '알파메디컬, 상반기 순손실 1억원..계속기업 의문'
        self.assertEqual(q.headline_financial_risk_core(title, release + ' ' + warning), release + ' ' + warning)
        self.assertFalse(q.headline_financial_risk_core(title, release))
        trial = ('알파바이오(ABCD)가 2026 회계연도 4분기(7~9월) 순손실 1828만 달러, '
                 '주당순손실 0.20달러를 기록해 전년 동기(순손실 983만 달러)보다 적자가 커졌다고 29일 발표했다. '
                 '회사는 레트 증후군 3상 임상시험의 소아 투여량 피드백을 받았다. '
                 'FDA는 소아 용량에 동의하지 않았다. FDA와 용량에 합의할 때까지 임상 개시 준비를 중단했다. '
                 '합의 시점과 시험 개시 시기를 예측할 수 없다고 밝혔다. 취약 X 증후군 프로그램도 멈췄다.')
        core = q.headline_financial_risk_core('알파바이오, 적자 확대·레트 임상 중단', trial)
        for term in ('1828만 달러', '983만 달러', 'FDA', '개시 준비를 중단', '미정'):
            self.assertIn(term, core)
        self.assertFalse(q.headline_financial_risk_core('알파바이오, 적자 확대·레트 임상 중단',
                                                      trial.replace('소아 용량에 동의하지 않았다', '소아 용량에 동의했다')))

    def test_agricultural_package_keys_amounts_and_announcement_not_outlet(self):
        title = '대동 경영위기 대응 농기계 지원자금'
        body = ('농식품부는 TF를 꾸렸다고 29일 밝혔다. 내년 생산 지원 자금은 3700억원이다. '
                '나머지 190억원은 사후관리 지원자금이다.')
        alternative = body.replace('생산 지원 자금은', '생산지원 자금').replace(
            '나머지 190억원은 사후관리 지원자금이다.', '사후관리 지원자금 190억원을 집행할 예정이다.')
        a = m.agricultural_support_package_terms(title, body, '2026-12-29')
        self.assertTrue(a)
        self.assertEqual(a, m.agricultural_support_package_terms(title, alternative, '2026-12-30'))
        self.assertNotEqual(a, m.agricultural_support_package_terms(title, body.replace('3700', '4700'), '2026-12-29'))

    def test_industrial_activity_release_groups_outlet_angles_but_keeps_revisions(self):
        title = "11월 산업생산 반등 소비 감소"
        body = ("국가데이터처가 30일 발표한 '11월 산업활동동향'에 따르면 전산업생산은 전월보다 0.6% 증가했다. "
                "소매판매는 전월보다 1.8% 감소했다. 설비투자는 전월보다 1.3% 감소했다.")
        other = body.replace("'11월", "'2026년 11월").replace("전월보다", "전월대비")
        a = dict(item((title, body)), published="2026-12-30T08:00+09:00")
        b = dict(item(("생산 늘었지만 소비 투자 감소", other)), published=a["published"])
        identity = m.source_event_identity(a)
        self.assertTrue(identity.startswith("source_event:v2:monthly_industrial_activity:"))
        self.assertEqual(identity, m.source_event_identity(b))
        for before, after in (("1.8%", "1.9%"), ("11월", "10월"), ("30일", "29일")):
            self.assertNotEqual(identity, m.source_event_identity(dict(b, source_body=other.replace(before, after))))
        self.assertFalse(m.industrial_activity_release_terms("정정 " + title, body, a["published"]))
        for extract in (q.source_headline_event_fact, q.primary_headline_measure_core):
            core = extract(title, body, a["published"])
            for required in ("2026년 11월", "전월 대비", "0.6% 증가", "1.8% 감소", "1.3% 감소"):
                self.assertIn(required, core)

    def test_retail_release_groups_channel_angles_and_preserves_changed_facts(self):
        title = "11월 유통업체 매출 2.1% 증가"
        body = ("산업통상부가 30일 발표한 '2026년 11월 주요 유통업체 매출 동향'이다. "
                "전체 매출은 전년 동월 대비 2.1% 증가했다. 온라인 유통업체는 6.7% 성장했다. "
                "오프라인 매출은 전년 동월 대비 4.7% 줄었다. "
                "백화점(-4.5%)과 대형마트(-15.9%)가 부진했다. 홈플러스 11월 실적은 제외됐다. "
                "매출 비중은 온라인(62.0%), 오프라인(38.0%), 백화점(14.8%)이다.")
        other = ("산업통상부는 30일 이같은 내용의 11월 주요 유통업체 매출동향을 발표했다. "
                 "전체 매출은 전년 동월보다 2.1% 증가했다. 온라인 매출은 6.7% 늘었지만 "
                 "오프라인 매출은 4.7% 줄었다. 백화점 매출은 4.5% 감소했다. "
                 "대형마트 매출은 15.9% 감소했다. 홈플러스 11월 실적은 포함되지 않았다.")
        a = dict(item((title, body)), published="2026-12-30T11:00+09:00")
        b = dict(item(("백화점 매출 17개월 만에 감소", other)), published=a["published"])
        identity = m.source_event_identity(a)
        self.assertTrue(identity.startswith("source_event:v2:monthly_retail_sales:"))
        self.assertEqual(identity, m.source_event_identity(b))
        self.assertEqual(q.alert_dedup_key(a), q.alert_dedup_key(b))
        sent_at = dt.datetime.fromisoformat(a["published"])
        for previous, current in (("live", "preopen"), ("preopen", "live"), ("live", "live")):
            with patch.object(tg, "SEEN_PATH", tg.SEEN_PATH.with_name(previous + current + ".json")):
                with patch.dict(os.environ, RADAR_RUN_MODE=previous):
                    tg.record_seen_alerts([a], sent_at)
                with patch.dict(os.environ, RADAR_RUN_MODE=current):
                    fresh, blocked = tg.filter_alerts_for_run_mode([b], sent_at, current == "live")
                    self.assertEqual((len(fresh), len(blocked)), (0, 1))
        for before, after in (("2.1%", "2.2%"), ("6.7%", "6.8%"), ("11월", "10월"), ("30일", "29일")):
            self.assertNotEqual(identity, m.source_event_identity(dict(b, source_body=other.replace(before, after))))
        self.assertFalse(m.retail_sales_release_terms("정정 " + title, body, a["published"]))
        for issuer_title in ("알파백화점 4분기 영업이익 발표", "알파백화점 신규 공급계약", "이마트 11월 매출 발표"):
            self.assertFalse(m.retail_sales_release_terms(issuer_title, body, a["published"]))
        for extract in (q.source_headline_event_fact, q.primary_headline_measure_core):
            core = extract(title, body, a["published"])
            for required in ("2026년 11월", "전년 동월", "2.1% 증가", "6.7% 증가", "4.7% 감소", "4.5% 감소", "15.9% 감소", "홈플러스", "제외"):
                self.assertIn(required, core)

    def test_retail_release_handles_agency_attribution_and_elliptical_channel_rates(self):
        title = "추운 날씨, 배달 주문 늘었다...11월 온라인식품 13% 증가"
        original = ("산업통상부가 30일 발표한 11월 주요 유통업체 매출 동향이다. "
                    "전체 매출은 전년 동월 대비 2.1% 증가했다. 온라인 매출은 6.7% 늘었지만 "
                    "오프라인 매출은 4.7% 줄었다. 백화점 매출은 4.5% 감소했다. "
                    "대형마트 매출은 15.9% 감소했다.")
        reported = ("30일 산업통상부에 따르면 11월 국내 주요 26개 유통업체 매출은 작년 같은 달보다 2.1% 증가했다. "
                    "오프라인 매출이 4.7% 줄었지만 온라인에서 6.7%나 늘었다. "
                    "오프라인 매출에서는 대형마트(-15.9%), 백화점(-4.5%) 등이 감소했다. "
                    "11월 전체 유통업체 매출에서 온라인 비중은 62.0%까지 올랐다. "
                    "백화점(14.8%), 대형마트(7.3%) 순이었다. 홈플러스 실적은 포함되지 않았다.")
        a = dict(item(("11월 유통업체 매출 증가", original)), published="2026-12-30T11:00+09:00")
        identity = m.source_event_identity(a)
        self.assertTrue(identity)
        for source in (reported, reported.replace("30일 산업통상부에 따르면", "산업통상부에 따르면 30일"),
                       reported.replace("작년 같은 달보다", "지난해 같은 달 대비")):
            with self.subTest(source=source[:65]):
                b = dict(item((title, source)), published=a["published"])
                self.assertEqual(identity, m.source_event_identity(b))
                for extract in (q.source_headline_event_fact, q.primary_headline_measure_core):
                    core = extract(title, source, a["published"])
                    for fact in ("2.1% 증가", "6.7% 증가", "4.7% 감소", "4.5% 감소", "15.9% 감소", "홈플러스"):
                        self.assertIn(fact, core)
                self.assertNotEqual(identity, m.source_event_identity(dict(b, source_body=source.replace("2.1%", "2.2%"))))
        self.assertFalse(m.retail_sales_release_terms(title, reported.replace("산업통상부", "민간업체"), a["published"]))

    def test_same_takeover_vote_across_buyer_and_new_owner_angles(self):
        deal = "최대주주는 보유 지분 전량(39.33%)을 베타인수에 9200억원에 매각하는 계약을 체결했다."
        a = ("알파게임은 30일 임시 주주총회를 열고 사내이사 4인 및 감사위원을 맡는 사외이사 2인을 "
             "신규 선임하고 정관상 이사 수 상한을 없애는 안건을 통과시켰다. " + deal +
             " 베타인수는 이날로 예정된 매각대금 잔금 지급과 지분 이전 절차가 끝나면 최대주주가 된다.")
        b = ("알파게임은 30일 임시주주총회를 열고 신임 이사 6명을 선임했다. "
             "이들의 선임 효력은 보유 지분 매각이 완료되면 발생한다. " + deal.replace("9200", "9천200"))
        first = dict(item(("알파게임, 외국 컨소시엄에 인수 완료", a)), published="2026-12-30T09:00+09:00")
        other = dict(item(("알파게임 주인, 외국자본으로 바뀐다", b)), published="2026-12-30T11:30+09:00")
        identity = m.source_event_identity(first)
        self.assertTrue(identity.startswith("source_event:v2:takeover_board_vote:"))
        self.assertEqual(identity, m.source_event_identity(other))
        for old, new in (("6명", "7명"), ("30일", "29일"), ("9천200", "9천300"), ("베타인수", "감마인수")):
            self.assertNotEqual(identity, m.source_event_identity(dict(other, source_body=b.replace(old, new))))
        self.assertFalse(m.takeover_board_vote_terms(other["news"], b.replace("선임했다", "선임할 예정이다"), other["published"]))

    def test_takeover_board_vote_summary_preserves_pending_closing_condition(self):
        title = "알파게임 주인, 외국자본으로 바뀐다"
        vote = "알파게임은 30일 임시주주총회를 열고 신임 이사 6명을 선임했다."
        condition = "이들의 선임 효력은 최대주주의 보유 지분 매각이 완료되면 발생한다."
        payment = "잔금 8280억원의 지급이 이날 예정된 만큼 이르면 이날부터 새 이사진이 경영에 참여할 전망이다."
        body = (vote + " " + condition + " 상정된 안건은 모두 원안대로 가결됐다. "
                "최대주주는 6월 30일 보유 지분 39.33%를 9200억원에 매각하는 계약을 체결했다. "
                + payment + " 자회사는 2028년까지 5000억원 독점 라이선스 계약을 맺었다.")
        for extract in (q.source_headline_event_fact, q.primary_headline_measure_core):
            core = extract(title, body, "2026-12-30")
            for fact in ("임시주주총회", "6명", "완료되면", "8280억원", "예정"):
                self.assertIn(fact, core)
            self.assertNotIn("5000억원", core)
            self.assertNotIn("지급했다", core)
        self.assertFalse(q.takeover_board_vote_core(title, body.replace("선임했다", "선임할 예정이다")))

    def test_research_order_needs_economic_scale_or_commercial_execution(self):
        title = "알파시스템, 대학 태양전지 시료 제작 연구용 증착장비 수주"
        body = "알파시스템은 과학기술원으로부터 연구용 증착시스템을 수주했다고 30일 밝혔다."
        reason = "academic_research_order_without_commercial_scale"
        self.assertEqual(m.foreground_noise_reason(title, body), reason)
        self.assertNotEqual(m.foreground_noise_reason(title, body + " 이번 계약금액은 300억원이다."), reason)
        self.assertNotEqual(m.foreground_noise_reason("알파시스템, 태양전지 양산 장비 수주", body), reason)
        self.assertNotEqual(m.foreground_noise_reason("알파시스템, 연구용 장비 임상 상용화 승인", body), reason)

    def test_farm_fuel_aid_renewal_is_not_automatically_market_moving(self):
        title = "정부, 내년 1분기 농업용 면세유 구입비 431억원 지원"
        body = "농식품부는 올해에 이어 내년에도 농업용 면세유 유가연동보조금을 지원한다고 밝혔다."
        reason = "farm_fuel_aid_renewal_without_market_catalyst"
        self.assertEqual(m.foreground_noise_reason(title, body), reason)
        self.assertNotEqual(m.foreground_noise_reason("정부, 유류세 인하율 변경 시행", body), reason)
        self.assertNotEqual(m.foreground_noise_reason("농기계 업체 회생에 공급자금 조기 집행", body), reason)

    def test_investment_deadline_summary_keeps_amounts_not_background_projects(self):
        title = "알파, 해외법인 출자기한 연장"
        body = ("알파는 해외법인의 출자기한을 내년 12월 31일까지 연장했다고 30일 밝혔다. "
                "출자 예정금액은 기존 700만 달러로 동일하다. 현재까지 누적 출자금액은 53만 달러다. "
                "지난해 사업 타당성조사 대상으로 선정돼 기술적 검토를 추진하고 있다.")
        for extract in (q.source_headline_event_fact, q.primary_headline_measure_core):
            core = extract(title, body, "2026-12-30")
            for required in ("12월 31일", "700만 달러", "동일", "53만 달러"):
                self.assertIn(required, core)
            self.assertNotIn("타당성조사", core)

    def test_multi_issue_digest_cannot_borrow_another_storys_figures(self):
        title = "[ESGX 이슈 5] 재생에너지 전력망 병목 해소"
        body = ("정부가 재생에너지 접속을 앞당긴다.\n전력망 6.8GW 조기 접속\n"
                "정부는 전력망에 발전설비를 연결한다.\n지주회사 총수 지분율 28.8%\n"
                "지주회사 상표권 사용료는 1조4620억원으로 집계됐다.")
        self.assertEqual(m.foreground_noise_reason(title, body), "multi_issue_digest_without_single_event_scope")
        self.assertNotEqual(m.foreground_noise_reason(title, body.split("지주회사")[0]),
                            "multi_issue_digest_without_single_event_scope")
        self.assertNotEqual(m.foreground_noise_reason("정부, 재생에너지 전력망 6.8GW 조기 접속", body.split("지주회사")[0]),
                            "multi_issue_digest_without_single_event_scope")

    def test_public_housing_allocation_needs_business_execution(self):
        title = "서울 강서 하남 등에 청년특화주택 982가구 공급"
        body = "국토교통부는 하반기 특화주택 공모사업을 통해 공공임대주택 사업을 선정했다고 30일 밝혔다."
        reason = "public_housing_allocation_without_market_execution"
        self.assertEqual(m.foreground_noise_reason(title, body), reason)
        self.assertNotEqual(m.foreground_noise_reason("알파건설, 청년특화주택 600억원 시공계약 체결", body), reason)
        self.assertNotEqual(m.foreground_noise_reason("전국 주택 공급 규제 완화 시행", body), reason)

    def test_cumulative_portfolio_count_is_not_a_current_capital_action(self):
        title = "알파기술지주, 누적 투자기업 143개사 사업화 저변 확대"
        body = ("대표는 올해 투자와 회수에서 성과를 거뒀으며 앞으로 생태계를 이끄는 기관 역할을 다하겠다고 말했다. "
                "올해 투자기업 5곳 중 한 곳이 코스닥에 상장했다.")
        reason = "portfolio_count_review_without_new_market_transaction"
        self.assertEqual(m.foreground_noise_reason(title, body), reason)
        self.assertNotEqual(m.foreground_noise_reason("알파기술지주, 1조원 신규 펀드 결성 확정", body), reason)
        self.assertNotEqual(m.foreground_noise_reason("알파기술지주 투자기업, 600억원 공급계약 수주", body), reason)

    def test_single_consumer_product_growth_needs_issuer_financial_scope(self):
        title = "알파헬스, 순환 체어 11월 판매량 114% 증가"
        body = "알파헬스는 순환 체어 판매량이 전월 대비 114% 증가했다고 밝혔다. 소비자 관심에 제품군을 확대한다."
        reason = "single_consumer_product_ratio_without_issuer_scale"
        self.assertEqual(m.foreground_noise_reason(title, body), reason)
        self.assertNotEqual(m.foreground_noise_reason(title, body + " 회사 연결 매출액은 1000억원이다."), reason)
        self.assertNotEqual(m.foreground_noise_reason("알파헬스 순환 체어 신규 임상 승인", body), reason)

    def test_facility_timetable_precedes_promotional_management_quotes(self):
        title = "알파제조, 대전 파운드리 거점화 부품 양산 추진"
        action = "알파제조는 내년 1월 4일부터 대전 신축 파운드리에서 임직원 근무를 시작한다고 30일 밝혔다."
        plan = "회사는 이곳을 거점으로 부품을 직접 양산해 공급하는 제조체계를 마련할 계획이다."
        body = (action + " " + plan + " 회사는 11월 연구기관으로 선정돼 총 50억원 규모의 정부 연구개발 지원금을 확보했다. "
                "이어 24일 20억2000만원 규모의 CB 납입을 마무리했다. "
                "대표는 '전략적 거점으로 중장기 성장 기반을 강화할 것'이라고 밝혔다.")
        for extract in (q.source_headline_event_fact, q.primary_headline_measure_core):
            core = extract(title, body, "2026-12-30")
            for word in ("1월 4일", "시작한다고", "계획", "11월", "50억원", "24일", "20억2000만원"):
                self.assertIn(word, core)
            self.assertNotIn("전략적 거점", core)
            self.assertNotIn("양산을 시작했다", core)

    def test_regional_economic_profiles_do_not_replace_national_market_news(self):
        for title in ("전북 경제 0% 성장 지역총소득 전국 16위", "충남북부상의 내년 1분기 BSI 88"):
            self.assertEqual(m.foreground_noise_reason(title, "지역 조사와 비교 통계입니다."),
                             "regional_economic_indicator_without_national_or_issuer_catalyst")
        self.assertNotEqual(m.foreground_noise_reason("전북 경제 기업 1000억원 공급계약 체결", "공급계약을 공시했다."),
                            "regional_economic_indicator_without_national_or_issuer_catalyst")
        self.assertNotEqual(m.foreground_noise_reason("반도체 호황에 수도권 생산비중 53.3%", "전국의 지역내총생산 발표입니다."),
                            "regional_economic_indicator_without_national_or_issuer_catalyst")

    def test_nonbinding_rescue_acquisition_keeps_separate_financing_and_conditions(self):
        title = "알파테크, 베타컴 인수 제안..212만 달러 대여 지원"
        action = "알파테크(ABCD)가 베타컴 지분 100%를 1세켈에 인수하는 구속력 없는 의향서를 제출했다고 12월 29일 발표했다."
        body = (action + " 인수 대가와 별도로 채권단 채무조정에 쓸 대여금 704만2천 세켈(약 212만 달러)을 별도로 지원한다. "
                "회생비용 명목으로 최대 300만 세켈(약 90만 달러)의 단기 브리지 금융을 추가 제공한다. "
                "브리지 금융은 법원의 해당 지위 승인을 전제로 하며 베타컴 매출채권을 담보로 한다. "
                "구속력이 없는 만큼 ABCD의 실사 완료, 최종 조건 합의, 채권자 동의, 법원 및 관계 당국 승인, 확정 계약 체결이 모두 충족돼야 거래가 성사된다.")
        core = q.material_detail_core(title, m.source_sentences(body))
        self.assertEqual(core, q.material_detail_core(title, m.source_sentences(
            body.replace("채권단 채무조정", "채권단 부채 조정"))))
        for term in ("구속력 없는", "1세켈", "704만2천", "212만 달러", "최대 300만", "90만 달러",
                     "법원 승인", "매출채권 담보", "실사 완료", "채권자 동의", "확정 계약", "미확정"):
            self.assertIn(term, core)
        alert = item((title, body))
        self.assertTrue(q.source_core_fact_errors(dict(alert, telegram_core_fact=action)))
        self.assertFalse(q.source_core_fact_errors(dict(alert, telegram_core_fact=core)))
        fx = q.build_alert_fx_conversion(dict(alert, telegram_core_fact=core), {"rates": {}}, NOW)
        self.assertEqual({a["currency"] for a in fx["amounts"]}, {"ILS", "USD"})
        self.assertIn("1세켈(원화 환산 확인 불가)", q.apply_krw_conversions(core, fx))
        self.assertTrue(q.compact_converted_core(core, fx))
        for amount in ("704만2천 세켈", "300만 세켈", "212만 달러", "90만 달러"):
            self.assertIn(amount + "(원화 환산 확인 불가)", q.apply_krw_conversions(core, fx))

    def test_telegram_confirmation_uses_response_and_never_resends_after_acceptance(self):
        message = "한국 시장 원문"
        link = {"type": "text_link", "url": "https://news.example/item", "offset": 6, "length": 2}
        result = dict(message_id=123, chat={"id": -789}, text=message, entities=[link])

        def compare(**changes):
            response = dict(ok=True, result={**result, **changes})
            return q.telegram_ack_checks(response, "-789", message, [link])

        self.assertEqual(compare(), {"recipient": True, "text": True, "links": True})
        self.assertFalse(compare(chat={"id": -987})["recipient"])
        self.assertFalse(compare(text="한국 시장")["text"])
        self.assertFalse(compare(entities=[dict(link, offset=5)])["links"])
        self.assertFalse(compare(entities=[dict(link, url="https://other.example")])["links"])
        with (patch.dict(os.environ, TELEGRAM_CHAT_ID="-789", TELEGRAM_BOT_TOKEN="dummy"),
              patch.object(q, "guard_preopen_report", side_effect=lambda text: text),
              patch.object(q, "telegram_text_and_entities", return_value=(message, [link])),
              patch.object(q.urllib.request, "urlopen") as call,
              patch.object(q, "write_delivery_status", side_effect=OSError("receipt unavailable"))):
            call.return_value.__enter__.return_value.read.return_value = json.dumps({"ok": True, "result": result}).encode()
            with self.assertRaises(OSError):
                q.send_telegram(message)
            self.assertEqual(call.call_count, 1)

    def test_telegram_root_url_equivalence_does_not_relax_article_or_span_checks(self):
        message = "원문 환율"
        link = dict(type="text_link", offset=3, length=2, url="https://rates.example")
        def check(url, **changes):
            response = dict(ok=True, result=dict(message_id=123, chat={"id": -789},
                text=message, entities=[dict(link, url=url, **changes)]))
            return q.telegram_ack_checks(response, "-789", message, [link])["links"]
        self.assertTrue(check("https://rates.example/"))
        for changed in ("http://rates.example/", "https://other.example/", "https://rates.example/path",
                        "https://rates.example/?different=1", "https://rates.example/#different"):
            self.assertFalse(check(changed))
        self.assertFalse(check("https://rates.example/", offset=2))
        self.assertFalse(check("https://rates.example/", length=1))
        link["url"] = "https://news.example/article"
        self.assertFalse(check("https://news.example/article/"))

    def test_runtime_success_requires_the_actual_three_telegram_checks(self):
        import verify_gamejoa_delivery_result as runtime
        folder = tg.SEEN_PATH.parent
        report, data, receipt = (folder / name for name in ("message.md", "items.json", "receipt.json"))
        report.write_text("1) News\n", encoding="utf-8")
        data.write_text(json.dumps(dict(alerts=[{}], selection_diagnostics=dict(selected_alerts=1),
                                        query_time_kst=NOW.isoformat())), encoding="utf-8")
        correct = dict(recipient=True, text=True, links=True)
        sent = dict(status="sent", sent_chars=7, attempts=1, message_id=123, ack_checks=correct)
        with (patch.object(runtime, "REPORT", report), patch.object(runtime, "JSON_REPORT", data),
              patch.object(runtime, "DELIVERY", receipt), patch("builtins.print")):
            receipt.write_text(json.dumps(sent), encoding="utf-8")
            self.assertEqual(runtime.main(), 0)
            for checks in (None, {}, dict(correct, recipient=False), dict(correct, links=False),
                           dict(correct, text=False), dict(correct, text="true")):
                receipt.write_text(json.dumps(dict(sent, ack_checks=checks)), encoding="utf-8")
                self.assertEqual(runtime.main(), 1)

    def test_telegram_wire_text_and_recovery_use_the_same_untruncated_message(self):
        import gamejoa_recover_delivered_seen as recovery
        folder = INVENTORY.parent / "gamejoa_receipt_recovery_fixture_20261006"
        markdown = folder / "gamejoa_preopen_news_radar.md"
        report = folder / "gamejoa_preopen_news_radar.json"
        saved = markdown.read_text(encoding="utf-8").rstrip("\r\n") + "\n"
        copy = tg.SEEN_PATH.parent / "report.md"
        copy.write_text(saved, encoding="utf-8")
        receipt = copy.with_suffix(".json")
        raw, entities = q.telegram_text_and_entities(q.guard_preopen_report(saved))
        wire = raw.rstrip("\r\n")
        self.assertNotEqual(raw, wire)
        self.assertIn("\n", wire)
        response = dict(ok=True, result=dict(chat={"id": -789}, message_id=123, text=wire, entities=entities))
        with (patch.dict(os.environ, TELEGRAM_CHAT_ID="-789", TELEGRAM_BOT_TOKEN="dummy"),
              patch.object(q.urllib.request, "urlopen") as call,
              patch.object(q, "write_delivery_status") as record):
            call.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()
            q.send_telegram(saved)
            self.assertEqual(call.call_count, 1)
            payload = urllib.parse.parse_qs(call.call_args.args[0].data.decode())
            self.assertEqual(payload["text"], [wire])
            self.assertEqual(json.loads(payload["entities"][0]), entities)
            args, checked = record.call_args
            self.assertEqual(checked["ack_checks"], {"text": True, "recipient": True, "links": True})
            self.assertEqual(checked["sent_text_sha256"], hashlib.sha256(wire.encode()).hexdigest())
            proof = dict(status=args[0], original_chars=args[2], sent_chars=args[4],
                         attempts=args[5], message_id=args[6], **checked)
            receipt.write_text(json.dumps(proof), encoding="utf-8")
            self.assertEqual(recovery.recover_delivered_seen(report, copy, receipt), 7)
            self.assertEqual(recovery.recover_delivered_seen(report, copy, receipt), 0)
            for short in (wire[:-1], wire[:-4]):
                bad = dict(proof, sent_chars=len(short), sent_text_sha256=hashlib.sha256(short.encode()).hexdigest())
                receipt.write_text(json.dumps(bad), encoding="utf-8")
                with self.assertRaises(ValueError):
                    recovery.recover_delivered_seen(report, copy, receipt)
            self.assertEqual(call.call_count, 1)

    def test_receipt_across_runs_and_legacy_upgrade(self):
        original = item(FLOW)
        later = item(FLOW_ALT, "https://other.example/news")
        def counts(alert):
            fresh, skipped = tg.filter_previously_seen_alerts([alert], NOW)
            return len(fresh), len(skipped)

        self.assertEqual(counts(original), (1, 0))
        self.assertEqual(counts(later), (1, 0))  # selection isn't an acknowledgement
        with patch.object(tg, "canonical_alert_for_seen", wraps=tg.canonical_alert_for_seen) as normalise:
            tg.record_seen_alerts([original], NOW)
            self.assertEqual(normalise.call_count, 1)
        self.assertEqual(counts(later), (0, 1))
        updated = item((FLOW[0], FLOW[1].replace("2억", "3억")))
        self.assertEqual(counts(updated), (1, 0))
        history = tg.load_seen_state()
        old = dict(next(iter(history["seen"].values())))
        old["source_event_identity"] = ""
        old["lanes"] = {"preopen": NOW.isoformat()}
        history["seen"] = {"link:old": old}
        tg.save_seen_state(history, NOW)
        self.assertEqual(counts(later), (0, 1))
        self.assertEqual(counts(updated), (1, 0))

    def test_last_success_survives_archive_merge_and_expired_title_collision(self):
        old = (NOW - dt.timedelta(days=30)).isoformat()
        recent = (NOW - dt.timedelta(hours=13)).isoformat()
        legacy = dict(title=FLOW[0], first_seen_kst=old, last_seen_kst=old, link="https://old.example/news")
        new = dict(title=FLOW[0], first_seen_kst=recent, last_seen_kst=recent, link="https://new.example/news")
        merged = merge_entry(legacy, new)
        self.assertEqual(merged["first_seen_kst"], old)
        tg.save_seen_state({"seen": {"prior": legacy, "merged": merged}}, NOW)
        state = tg.load_seen_state()
        self.assertIn("prior", state["seen"])  # deriving aliases must not delete archived receipts
        tg.prune_seen_state(state, NOW)
        self.assertNotIn("prior", state["seen"])
        self.assertIn("merged", state["seen"])
        self.assertEqual(state["seen"]["title:" + tg.digest_seen(FLOW[0])]["link"], new["link"])
        tg.prune_seen_state(state, NOW + dt.timedelta(days=15))
        self.assertFalse(state["seen"])

    def test_identical_wire_lead_does_not_hide_material_updates(self):
        fact = "해외 반도체 장비 회사는 지난 분기 수출 계약 금액이 700억원으로 집계됐다고 밝혔다."
        base = m.reported_lead_claim("장비 업체 수출 실적", fact)
        self.assertTrue(base)
        self.assertEqual(base, m.reported_lead_claim("반도체 수출 계약 규모", fact + " 시장이 주목하는 대목이다."))
        for extra in (" 추가로 납품을 계약했다.", " 다음 분기 전망치는 9%다.", " 해당 공시는 정정됐다."):
            self.assertFalse(m.reported_lead_claim("장비 업체 수출 실적", fact + extra))
        self.assertFalse(m.reported_lead_claim("장비 회사 900억원 계약", fact))
        self.assertFalse(m.reported_lead_claim("정정: 업체 수출", fact))
        self.assertTrue(m.reported_lead_claim("Orders rise", "A chip supplier reported global orders of 12 billion dollars."))

    def test_background_is_not_material(self):
        cases = (
            ("배우의 빌딩 투자 승률은", "연예인 개인 투자 사례를 살폈다."),
            ("시민 연대, 화재 유가족 애도", "유가족이 화재 희생자를 추모했다."),
            ("AI 활용 영화 시사회", "관련 기업이 다른 제작사를 인수한 적이 있다."),
            ("개인 피고인 면소", "법원이 과거 회사 인수를 언급했다."),
            ("시즌 굿즈 인기", "쇼핑 행사에서 인기를 끌었다."),
            ("지역 선거 후보 홍보 논란", "과거 투자 유치를 내세웠다."),
            ("일본 명품 투어 인기", "쇼핑을 다녀온 개인 인터뷰다."),
            ("미국 관세 방침 강조", "장관은 방침을 재차 강조했다. 앞서 대통령은 해당 문서에 서명했다."),
            ("앱 이용료 면제 실험", "주간 스타트업 소식이다. 별도 회사가 시리즈A 자금을 확보했다."),
            ("연말 AI 경기 향방", "해마다 시장에 관심이 쏠린다."),
        )
        for title, body in cases:
            a = item((title, body))
            a["market_materiality"] = {"evidence": [{"kind": "capital_or_shareholder_action"}]}
            self.assertTrue(q.live_foreground_reason(a), title)
        bad = m.assess("화재 희생자 애도", "유가족에게 위로를 전했다. 주택에서 화재가 발생했다.", published=DAY)
        self.assertNotIn("energy_geopolitics_or_supply_risk", {e["kind"] for e in bad["evidence"]})
        for text in ("국제유가", "유가 상승", "고유가"):
            self.assertRegex(text, m.OIL_PRICE)
        for text in ("유가족", "유가증권"):
            self.assertNotRegex(text, m.OIL_PRICE)
        for title, body in (
            ("정유 공장 화재로 생산 중단", "공장이 정지했다. 회사가 유가족 지원을 약속했다."),
            ("수출 장비 60대 확보", "공급처가 장비 인수를 최종 완료했다."),
            ("주간 IPO 시장", "이달 상장을 앞둔 회사가 공모 일정을 내년으로 미루기로 했다."),
            ("금리 향방의 새 변수", "중앙은행이 기준금리를 인하했다."),
            ("미국 관세 강조", "기존 입장을 재차 강조했다. 정부가 적용 확대를 결정했다."),
            ("지역 축제 중 공장 화재", "생산라인의 공급 차질이 발생했다."),
        ):
            a = item((title, body))
            self.assertFalse(q.live_foreground_reason(a), title)
        for title in ["중앙은행 기준금리 동결", "공장 공급계약 수주"]:
            self.assertFalse(q.live_foreground_reason(item((title, "주간 스타트업 소식이다."))))

    def test_scope_and_sentence_boundaries(self):
        brokers = ["가증권은 목표주가를 3만원에서 3만7000원으로 상향했다.",
                   "나증권은 목표주가를 4만 1000원에서 4만 5000원으로 상향했다."]
        self.assertEqual(q.headline_population_core("목표주가 4.5만원까지?", brokers), brokers[1])
        self.assertFalse(q.headline_population_core("목표주가 4.1만원까지?", brokers))
        merger = "신규 운송사와 자회사의 합병 절차가 모두 완료됐다."
        full = q.headline_population_core("항공사 합병에 4.5만원까지?", [merger] + brokers)
        self.assertEqual(full, merger + " " + brokers[1])
        self.assertTrue(m.core_focus_aligned("항공사 합병에 4.5만원까지?", full))
        cases = (
            ("유조선 4척 기뢰 충돌", ["당국은 항행을 경고했다.", "유조선 4척이 기뢰와 충돌해 항로에 위험이 발생했다고 외신이 현지 방송에 나온 해군 관계자 발언을 인용해 보도했다.",
                              "하지만 기뢰와 충돌했다는 주장을 입증할 근거가 부족하다는 지적도 있다."]),
            ("미국 물가 상승", ["금리 인상 전망이 나왔다.", "미 상무부는 9월 개인소비지출 물가지수가 전년 대비 3% 올랐다고 발표했다.",
                            "근원 개인소비지출 지수도 2% 상승했다."]),
            ("계열사 상장폐지와 청산", ["정관상 상장폐지는 해산 사유다.", "회사는 상장폐지 이후 청산 일정을 공시했다.",
                                "예치자금은 공모 주주에게 지분율에 따라 분배된다."]),
            ("장비 조건부 승인", ["해외 진출이 기대된다.", "업체는 해외 장비 판매에 필요한 조건부 승인을 획득했다.",
                            "업체의 A-1 모델은 커버드 리스트에서 제외됐다."]),
            ("휴전 협상 진전과 제재", ["협상 분위기에 관심이 쏠린다.", "외무장관은 휴전 협상이 지연되고 있다고 밝혔다.",
                               "장관은 경제 제재를 지속한 상대국을 비판했다."]),
        )
        for title, rows in cases:
            self.assertEqual(q.headline_population_core(title, rows), " ".join(rows[1:]), title)
        with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
            self.assertFalse(q.headline_population_core(cases[0][0], cases[0][1]))
            self.assertFalse(q.live_foreground_reason(item(("연예인 투자 승률", "개인 계좌 보도"))))


class ReceiptRepairQuality(unittest.TestCase):
    def test_actual_energy_shipping_change_beats_speculation_about_motives(self):
        title = "미국 공습 배경에 해협 봉쇄 우려 작용했나"
        speculation = "미국의 공습 배경에 해협 봉쇄 우려가 작용했다는 분석이 제기됐다."
        context = "외신에 따르면 알파 해협은 연안 연료 공급의 81%가 통과한다."
        actual = "실제로 미국이 공습하자 이 곳을 지나려던 LNG 운반선 두 척이 베타 해협 쪽으로 항로를 우회한 바 있다."
        body = " ".join((speculation, context, actual))
        expected = context + " " + actual
        self.assertEqual(m.observed_energy_shipping_change(title, body), expected)
        self.assertEqual(q.current_operating_update_core(title, body), expected)
        self.assertTrue(q.source_core_fact_errors(dict(item((title, body)), telegram_core_fact=speculation)))
        self.assertFalse(q.source_core_fact_errors(dict(item((title, body)), telegram_core_fact=expected)))
        for changed in (actual.replace("실제로", "과거 지난해 실제로"),
                        actual.replace("우회한 바 있다", "우회할 가능성이 있다"),
                        actual.replace("우회한 바 있다", "우회했다는 보도는 사실이 아니라고 부인했다")):
            self.assertFalse(m.observed_energy_shipping_change(title, changed))
        self.assertFalse(m.observed_energy_shipping_change(title, speculation))
        self.assertEqual(m.observed_energy_shipping_change(title, actual), actual)

    def test_multiple_reporter_byline_does_not_enter_core(self):
        fact = "양국은 내달 협상을 재개하기로 합의했다고 정부가 밝혔다."
        self.assertEqual(q.normalized_article_sentence(
            "[워싱턴·서울=뉴시스] 홍길동 특파원, 김철수 기자 = " + fact), fact)
        quote = "홍길동 특파원은 협상 재개 여부가 미확정이라고 말했다."
        self.assertEqual(q.normalized_article_sentence(quote), quote)

    def test_automated_capital_notice_needs_more_than_issuer_numbers(self):
        title = "알파, 발행주식 5% 자사주 매입·소각 승인"
        body = ("알파는 발행주식 5%인 99만9210주 매입을 승인했다고 30일 발표했다. "
                "최소 매입 의무는 없으며 ATM 증자는 유지된다. "
                "2027년 매출은 272.64% 증가할 전망이다. "
                "초이스스탁 AI 투자속보 애드가플래시")
        self.assertTrue(m.automated_capital_brief_without_transmission(title, body))
        evidence = [{"kind": "capital_or_shareholder_action", "source_excerpt": body}]
        self.assertFalse(m.equity_publication_assessment(title, evidence, body=body)["eligible"])
        assessment = m.assess(title, body)
        self.assertEqual(assessment["disposition"], "exclude")
        self.assertEqual(assessment["reason"],
                         "automated_issuer_capital_brief_without_verified_market_transmission")
        self.assertLessEqual(assessment["priority"], 1)
        for extra in (" AI 데이터센터 시장 성장이 기대된다.",
                      " 이날 주가 10% 상승이 예상된다.",
                      " 조달금 300억원은 공장 투자에 쓸 계획이며 아직 미확정이다."):
            self.assertTrue(m.automated_capital_brief_without_transmission(title, body + extra))
        self.assertFalse(m.automated_capital_brief_without_transmission(
            title, body.replace("초이스스탁 AI 투자속보 애드가플래시", "취재 기자")))

    def test_automated_capital_filter_preserves_measured_transmission(self):
        title = "알파, 우선주 발행 계약 체결"
        marker = " 초이스스탁 AI 투자속보 애드가플래시"
        for fact in (
            "공시 후 이날 주가가 18.3% 급락해 마감했다.",
            "이번 조달금 300억원은 신규 반도체 공장 설비투자에 집행됐다.",
        ):
            self.assertFalse(m.automated_capital_brief_without_transmission(title, fact + marker))
        for other in ("알파, 분기 영업이익 40% 증가", "정부, 반도체 수출통제 시행",
                      "알파, 2000억원 설비투자 확정", "알파 회장, 개인 명의 주식 3620주 매수",
                      "국회, 자사주 의무 소각 법안 의결", "신주 발행 공시 관련 자본시장법 시행령 개정"):
            self.assertFalse(m.automated_capital_brief_without_transmission(other, marker))
        self.assertTrue(m.automated_capital_brief_without_transmission(
            title, "지난해 공시 후 주가가 18.3% 급락해 마감했다." + marker))

    def test_brand_experience_cannot_borrow_a_past_quarters_sales(self):
        title = "힐튼호텔 조식에 등장한 신라면…농심, 현지 마케팅 확대"
        body = ("농심은 호텔 브랜드 체험 공간을 조성했다. SNS 인증 이벤트도 마련했다. "
                "올해 3분기 중국법인 매출은 1105억원으로 전년 대비 20.8% 증가했다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "brand_experience_marketing_not_new_issuer_results")
        self.assertFalse(m.non_catalyst_context(
            title, body + " 오늘 농심은 300억원 공급 계약을 체결했다고 공시했다."))
        self.assertFalse(m.non_catalyst_context("농심, 중국법인 매출 실적 발표", body))

    def test_conditional_executive_options_keep_vote_vesting_and_dilution(self):
        title = "리 오토, 대표 스톡옵션 1억주 부여 추진"
        rows = [
            "리 오토(LI)는 이사회가 리샹 이사회 의장 겸 대표에게 일반주식(Class A) 1억306만1466주를 매수할 수 있는 스톡옵션을 조건부로 부여하기로 결의했다고 발표했다.",
            "이는 자기주식을 제외한 전체 발행주식의 약 5.00%에 해당하며, 주주총회에서 승인돼야 확정된다.",
            "옵션은 5개 구간으로 나뉘어 각 20%씩 확정되며, 시가총액이 처음으로 2000억·4000억·6000억·8000억 홍콩달러, 1조 홍콩달러에 도달할 때마다 행사 가능하다.",
            "시가총액은 30거래일 연속 평균 종가에 발행주식 수를 곱해 산정한다.",
            "행사 기간은 부여일로부터 최장 10년이다.",
            "임시주주총회는 2027년 2월 19일 열릴 예정이다.",
            "이번 스톡옵션의 행사가격은 ADS(미국예탁증권, 1ADS=Class A 2주) 기준 14.38달러다.",
            "모든 권리가 행사돼 신주로 충당되면 신주는 확대된 총발행주식의 약 4.76%를 차지한다.",
            "임시주주총회에서 독립 주주의 별도 승인이 필요하다.",
        ]
        core = q.material_detail_core(title, rows)
        for fact in ("조건부", "5.00%", "2027년 2월 19일", "독립 주주", "30거래일",
                     "2000억 홍콩달러", "1조 홍콩달러", "5단계", "20%", "14.38달러", "2주", "10년", "4.76%"):
            self.assertIn(fact, core)
        self.assertLessEqual(len(core), q.GAMEJOA_CORE_MAX_CHARS)
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(
            dict(item((title, " ".join(rows))), telegram_core_fact=rows[0])))
        self.assertFalse(q.material_detail_core(title, rows[:-1]))

    def test_weekly_buyback_progress_is_not_a_new_capital_action(self):
        title = "알파 그룹, 자사주 매입 40% 소화…누적 6억 유로"
        body = ("알파가 한 주간 자사주를 매입했다. 이번 발표는 기존 프로그램의 "
                "주간 진행 상황을 알리는 정례 공시다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "routine_weekly_buyback_progress_without_changed_capital_action")
        for change in (" 신규 계획", " 한도 증액", " 매입 완료", " 조기 종료", " 소각"):
            self.assertFalse(m.non_catalyst_context(title + change, body))
        self.assertFalse(m.non_catalyst_context(title, body + " 추가 매입 한도 1조원을 의결했다."))

    def test_weekly_buyback_with_volume_in_headline_is_still_progress(self):
        title = "알파 바이오, 자사주 13만주 매입..400만 유로 규모"
        body = ("알파가 나흘간 자사주 12만6127주를 매입했다고 30일 발표했다. "
                "이번 매입은 회사가 지난 11월 16일 공개한 자사주 매입 프로그램의 일부다. "
                "일자별 매입량은 21일 3만주, 22일 3만주다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "routine_weekly_buyback_progress_without_changed_capital_action")
        for change in (" 신규 계획", " 한도 증액", " 매입 완료", " 조기 종료", " 소각"):
            self.assertFalse(m.non_catalyst_context(title + change, body))
        self.assertFalse(m.non_catalyst_context(
            title, body + " 추가 매입 한도 1조원을 의결했다."))

    def test_convertible_preferred_keeps_dilution_and_pending_closing(self):
        title = "알파바이오, 700만 달러 우선주 발행..전환채 400만 달러 상환"
        rows = [
            "알파바이오가 700만 달러 시리즈E 전환우선주 사모 발행 계약을 체결하고 조달금 중 400만 달러를 연 10% 전환사채 상환에 투입한다고 30일 발표했다.",
            "거래 종결은 12월 30일 전후로 예상되며, 통상적인 종결 조건을 충족해야 한다.",
            "보통주 전환가격은 주당 0.6807달러로, 전환가격 기준 단순 환산 시 약 1,028만 주의 보통주로 전환될 수 있어 기존 주주의 지분 희석 가능성이 있다.",
        ]
        core = q.current_operating_update_core(title, " ".join(rows), "2026-12-30T22:56+09:00")
        for fact in ("700만 달러", "400만 달러", "10%", "0.6807달러", "1,028만", "희석", "예상", "조건"):
            self.assertIn(fact, core)
        self.assertLessEqual(len(core), q.GAMEJOA_CORE_MAX_CHARS)
        self.assertTrue(q.core_sentence_is_complete(core))
        self.assertFalse(q.current_operating_update_core(title, " ".join(rows[:2])))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, " ".join(rows))),
                                                     telegram_core_fact=rows[0])))
        self.assertFalse(q.source_core_fact_errors(dict(item((title, " ".join(rows))),
                                                        telegram_core_fact=core)))

    def test_unchanged_employee_treasury_completion_is_not_new_market_action(self):
        title = "알파, 임직원 대상 자기주식 10만4017주 처분 완료"
        body = ("알파는 30일 임직원에게 보통주 10만4017주를 지급했다고 공시했다. "
                "자기주식 계좌에서 지급대상자 증권계좌로 직접 대체 입고했다. "
                "처분 예정 주식수와 실제 처분 주식 총수는 모두 보통주 10만4017주로 일치했다. "
                "세부사항은 28일 제출한 주요사항보고서(자기주식 처분 결정) 공시를 참고한다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "unchanged_employee_treasury_transfer_completion")
        for change in (" 조건 변경", " 처분 규모 확대", " 추가 처분", " 신주 발행", " 최대주주 변경"):
            self.assertFalse(m.non_catalyst_context(title + change, body))
        self.assertFalse(m.non_catalyst_context("알파, 임직원 자사주 지급 신규 의결", body))
        self.assertFalse(m.non_catalyst_context("알파 회장, 개인 명의 주식 3620주 매수", body))

    def test_attraction_staffing_is_not_a_funded_investment(self):
        title = "경제자유구역청, 투자 유망기업에 전담 전문관 배정"
        body = "경자청은 전문관 5명을 배치했다. 투자 의향 기업과 MOU 단계 기업의 상담을 맡는다."
        self.assertEqual(m.non_catalyst_context(title, body),
                         "investment_attraction_staffing_without_committed_market_execution")
        self.assertFalse(m.non_catalyst_context(
            title, body + " 오늘 상장기업은 2000억원 공급 계약을 체결했다고 공시했다."))
        self.assertFalse(m.non_catalyst_context(
            title, body + " 이번 투자 예산 5000억원을 확정했다."))

    def test_annual_platform_usage_roundup_needs_a_public_market_execution(self):
        title = "알파, 올해 80억원 투자 유치…누적 전자처방 100만건 돌파"
        body = "플랫폼 기업 알파는 올해 투자 유치로 누적 투자액 227억원을 기록했다."
        self.assertEqual(m.non_catalyst_context(title, body),
                         "annual_service_funding_and_usage_roundup_without_public_market_execution")
        for extra in (" 상장기업이 지분을 취득했다고 공시했다.",
                      " 기업공개 공모 신청을 완료했다.",
                      " 이번 시리즈 B 투자 라운드를 마감했다.",
                      " 오늘 300억원 공급 계약을 체결했다고 공시했다."):
            self.assertFalse(m.non_catalyst_context(title, body + extra))
        self.assertFalse(m.non_catalyst_context(title.replace("80억원", "2000억원"), body))
        self.assertFalse(m.non_catalyst_context(title.replace("80억원", "1조원"), body))

    def test_annual_profit_growth_keeps_a_downward_forecast_revision(self):
        title = '교보證 "삼성전자, 내년 영업익 591兆 전망…목표가 유지"'
        forecast = ("최보영 교보증권 연구원은 29일 리포트를 통해 삼성전자의 올해 영업이익을 "
                    "379조9000억원, 내년 영업이익은 55.7% 늘어난 591조5000억원으로 추산했다.")
        revision = ('최 연구원은 "SSD 주문 둔화를 반영해 내년 영업이익 추정치를 기존 '
                    '644조2000억원에서 8.2% 하향했다"고 설명했다.')
        expected = forecast + " " + revision
        self.assertEqual(q.material_detail_core(title, [forecast, revision]), expected)
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(
            dict(item((title, expected)), telegram_core_fact=forecast)))
        for changed in (revision.replace("최 연구원", "김 연구원"), revision.replace("내년", "올해")):
            self.assertFalse(q.material_detail_core(title, [forecast, changed]))

    def test_demand_forecast_keeps_attribution_base_year_and_target_year(self):
        title = "주문형 칩 HBM 수요, 2028년까지 35배…다음은 용량"
        forecast = ("29일 시장조사업체 카운터포인트리서치는 오는 2028년 AI 서버용 ASIC의 "
                    "HBM 비트 수요가 2024년 대비 약 35배 증가할 것으로 내다봤다.")
        mix = ("2028년에는 HBM3E가 56.3%로 과반을 차지할 것으로 예상되며, "
               "HBM4는 22.1%, HBM4E는 15.6%의 비중이 예상된다.")
        capacity = "AI 추론 서비스의 확대로 메모리 용량의 중요성이 점차 높아질 것으로 보인다."
        expected = " ".join((forecast, mix, capacity))
        self.assertEqual(q.material_detail_core(title, [forecast, mix, capacity]), expected)
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(
            dict(item((title, expected)), telegram_core_fact=capacity)))
        self.assertFalse(q.material_detail_core(title, [forecast.replace("2024년 대비", "향후")]))
        self.assertFalse(q.material_detail_core(title, [forecast.replace("내다봤다", "집계됐다")]))

    def test_reviewed_cmo_revision_aliases_require_both_receipt_and_exact_body(self):
        proofs = [p for p in m.verified_event_aliases()
                  if p["source_event_identity"] == "source_event:v2:commercial_order:18832bcc7342b360709fcd900322d20544b2d9c72091d58ff4ed62f3c94f6492"]
        self.assertEqual(len(proofs), 2)
        self.check_delivery_proofs(proofs, "2026-12-29T19:22:47+09:00")
        empty = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(empty)
        self.assertFalse(empty["seen"])

    def test_research_acceptance_and_staff_housing_need_a_market_execution(self):
        self.assertEqual(m.non_catalyst_context("알파, AI 논문 2편 채택",
            "학회에서 메모리 70% 절감 논문이 채택됐다. 대표는 기술을 고도화하겠다고 말했다."),
            "academic_paper_acceptance_without_commercial_execution")
        self.assertFalse(m.non_catalyst_context("알파, AI 논문 2편 채택",
            "학회에서 논문이 채택됐다. 오늘 고객사와 100억원 공급 계약을 체결했다고 공시했다."))
        title = "이전 공무원에 임대주택 3000호 추가 공급"
        body = "정부가 공무원들의 주거 부담을 덜기 위해 공무원 임대주택 3000호를 공급한다."
        self.assertEqual(m.non_catalyst_context(title, body),
                         "civil_service_housing_not_market_wide_supply_or_contractor_award")
        self.assertFalse(m.non_catalyst_context(title, body + " 시공사 선정 후 오늘 2000억원 공급 계약을 체결했다고 공시했다."))

    def test_contract_revision_core_does_not_replace_amounts_with_annual_ranking(self):
        title = "알파, 위탁생산 계약 1800억 증액"
        rows = ["알파는 유럽 제약사와 계약 금액을 2738억원으로 확정했다고 공시했다.",
                "당시 계약 금액을 935억원으로 발표했지만 1803억원을 증액했다.",
                "변경된 계약 금액은 지난해 매출의 6.01%에 해당한다.",
                "계약기간은 올해 10월 2일부터 2031년 12월 31일까지다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
        self.assertIn("headline_financial_amount_omitted_from_core", q.source_core_fact_errors(
            dict(item((title, " ".join(rows))), telegram_core_fact="이번 증액 계약은 올해 공시 수주 중 네 번째다.")))

    def test_overseas_permission_is_not_the_korean_partners_final_denial(self):
        title = "국내 거래소의 해외 사업은 안갯속"
        rows = ["재무부는 첫 가상자산 거래시장 운영 허가를 내줬다.",
                "허가할 수 있는 사업자는 최대 5곳이다.",
                "그러나 이 업체는 국내 거래소가 협력을 밝힌 기업이 아니다.",
                "협력사들은 초기 서류심사를 통과한 5곳에도 들지 못했다.",
                "당시 심사는 서류의 적격성을 판단한 절차로 최종 운영 허가를 불허한 것은 아니었다.",
                "양사는 사업의 구체적인 일정을 밝히지 않았다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))

    def test_monthly_port_release_is_shared_but_period_and_measurement_changes_are_not(self):
        first = ("울산항 11월 물동량 4% 감소",
                 "울산항만공사는 지난달 울산항 물동량이 전년 대비 4.0% 감소한 1562만 톤을 기록했다고 26일 밝혔다.")
        second = ("11월 울산항 물동량 감소",
                  "26일 울산항만공사에 따르면 11월 울산항 물동량은 1천562만t으로 작년보다 4.0% 줄었다.")
        key = self.assert_one_release(first, second, "monthly_port_throughput")
        for title, body in [
            (first[0].replace("11월", "10월"), first[1]),
            (first[0], first[1].replace("1562만", "1563만")),
            (first[0], first[1].replace("4.0%", "5.0%")),
            (first[0].replace("울산", "부산"), first[1].replace("울산", "부산")),
            ("정정 " + first[0], first[1]),
        ]:
            self.assertNotEqual(key, m.source_event_identity(item((title, body))))
        self.assertNotEqual(key, m.source_event_identity(dict(item(first), published="2027-12-26T17:00:00+09:00")))
        self.assertFalse(m.source_event_identity(dict(item(first), body_verified=False)))
        proofs = [p for p in m.verified_event_aliases()
                  if p["source_event_identity"].startswith("source_event:v2:monthly_port_throughput:")]
        self.assertEqual(len(proofs), 2)
        self.check_delivery_proofs(proofs, "2026-12-29T19:02:08+09:00")
        empty = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(empty)
        self.assertFalse(empty["seen"])

    def test_conditional_deal_and_debt_disposal_keep_economic_terms(self):
        title = "알파, 베타 인수 추진"
        rows = ["투자은행 업계에 따르면 알파는 베타 지분 15% 인수를 완료했다.",
                "거래금액은 1000억원 안팎으로 알려졌다.",
                "잔여 지분 85% 콜옵션 행사가격은 행사 시점에 재평가해 산정하기로 했다.",
                "매도자는 콜옵션을 행사하지 않으면 지분을 되살 수 있는 권리를 확보했다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
        self.assertEqual(q.material_detail_core(title, ["로그인 안내"] * 7 + rows), " ".join(rows))
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(
            dict(item((title, " ".join(rows))), telegram_core_fact=rows[0])))
        title = "알파, 11억 전환사채 만기 전 취득"
        rows = ["알파는 11억원 전환사채를 만기 전 취득했다고 공시했다.",
                "취득 사유는 상호 협의에 따른 것이며 취득 후 소각할 예정이라고 설명했다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
        self.assertNotIn("소각했다", q.material_detail_core(title, rows))

    def test_cpo_interview_keeps_order_base_attributed_forecast_and_factory_target(self):
        title = "알파 대표, CPO 양산 전환 목표"
        rows = ["올해 알파의 연간 신규 수주액은 890억원으로 집계됐다.",
                '대표는 "파일럿 고객이 내년 초기 양산으로 전환할 가능성이 있어 신규 수주는 최대 2배 늘어날 수 있다"고 말했다.',
                "내년 6월 준공을 목표로 신공장을 짓고 있다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
        self.assertIn("가능성", q.material_detail_core(title, rows))
        self.assertIn("목표", q.material_detail_core(title, rows))
        action = '대표는 인터뷰에서 "CPO 파일럿 물량을 양산 수주로 연결하겠다"고 밝혔다.'
        self.assertEqual(q.material_detail_core(title, [action] + rows), " ".join([action] + rows))

    def test_audited_issuance_terms_upgrade_only_matching_existing_receipts(self):
        proofs = [p for p in m.verified_event_aliases() if p.get("source_issuance_terms")]
        self.assertEqual(len(proofs), 2)
        self.check_delivery_proofs(proofs, "2026-12-29T17:14:22+09:00")
        for proof in proofs:
            digest = hashlib.sha256(json.dumps(proof["source_issuance_terms"], sort_keys=True).encode()).hexdigest()
            self.assertEqual(proof["source_event_identity"], "source_event:v2:sovereign_issuance_plan:" + digest)
        empty = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(empty)
        self.assertFalse(empty["seen"])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "proof.json"
            bad = dict(proofs[0], source_issuance_terms=dict(proofs[0]["source_issuance_terms"], gross="1"))
            path.write_text(json.dumps({"entries": [bad]}), encoding="utf-8")
            with patch.object(tg, "VERIFIED_EVENT_ALIAS_PATH", path):
                with self.assertRaisesRegex(ValueError, "issuance terms"):
                    tg.migrate_seen_verified_event_aliases({"seen": {}})

    def test_silence_speculation_is_not_an_independent_geopolitical_event(self):
        title = "쿠바 공격에 침묵하는 대통령…종전 논의 또 밀리나"
        body = "쿠바 공격 이후 대통령이 논평을 내놓지 않고 있다. 종전 논의가 지체될 수 있다는 우려와 해석이다."
        self.assertEqual(m.non_catalyst_context(title, body),
                         "geopolitical_silence_speculation_without_new_market_action")
        for changed in ("쿠바 추가 공격", "협상 재개 확정 발표", "쿠바 공격 후 유가 5% 상승"):
            self.assertFalse(m.non_catalyst_context(changed, body))

    def test_partial_annual_plan_matches_full_receipt_without_deriving_missing_amount(self):
        release = "재정경제부는 26일 '2027년 국고채 발행계획 및 국채시장 정책방향'을 발표했다. "
        full = release + ("국고채 총 발행규모는 219조8000억원이다. 순발행 규모는 91조3000억원이다. "
                          "차환발행 규모는 128조6000억원이다. 내년 2분기부터 최소 청약단위를 10만원에서 1만원으로 낮춘다.")
        partial = release + ("내년 국고채 총발행 규모는 219조8000억원이다. 순발행 규모는 91조3000억원이다. "
                             "내년 2분기부터 개인투자용 국채 최소 청약단위를 현행 10만원에서 1만원으로 낮춘다.")
        first = item(("내년 국고채 219.8조 발행", full))
        second = item(("내년 1만원으로 국채 투자", partial), "https://other.example/retail")
        observed = m.sovereign_issuance_observation(second["news"], partial, DAY)
        self.assertTrue(observed)
        self.assertNotIn("refinance", observed)
        for previous, current in (("live", "preopen"), ("preopen", "live"), ("live", "live")):
            with patch.object(tg, "SEEN_PATH", tg.SEEN_PATH.with_name(previous + current + "_plan.json")):
                with patch.dict(os.environ, RADAR_RUN_MODE=previous):
                    tg.record_seen_alerts([first], NOW)
                state = tg.load_seen_state()
                for entry in state["seen"].values():
                    entry.pop("source_issuance_terms", None)
                tg.save_seen_state(state, NOW)
                with patch.dict(os.environ, RADAR_RUN_MODE=current):
                    fresh, blocked = tg.filter_alerts_for_run_mode([second], NOW, current == "live")
                    self.assertEqual((len(fresh), len(blocked)), (0, 1))
                    for changed in (partial.replace("219조8000", "229조8000"),
                                    partial.replace("91조3000", "95조3000"),
                                    partial.replace("2분기", "3분기"),
                                    partial.replace("26일", "25일"),
                                    partial.replace("2027년", "2028년")):
                        candidate = dict(second, source_body=changed, telegram_core_fact=changed)
                        fresh, blocked = tg.filter_alerts_for_run_mode([candidate], NOW, current == "live")
                        self.assertEqual((len(fresh), len(blocked)), (1, 0))
        self.assertFalse(m.same_sovereign_issuance_plan(observed, {"day": observed["day"]}))
        self.assertFalse(m.sovereign_issuance_observation("정정 " + second["news"], partial, DAY))
        contradictory = m.sovereign_issuance_observation(first["news"], full.replace("128조6000", "129조6000"), DAY)
        self.assertFalse(m.same_sovereign_issuance_plan(
            m.sovereign_issuance_observation(first["news"], full, DAY), contradictory))

    def test_retail_plan_core_keeps_subscription_window_and_exceptions(self):
        title = "내년 1만원으로 국채 투자…24시간 청약"
        prefix = ("재정경제부는 26일 '2027년 국고채 발행계획 및 국채시장 정책방향'을 발표했다. "
                  "국고채 총발행 규모는 219조8000억원이다. 순발행 규모는 91조3000억원이다. ")
        rows = ["정부는 내년 2분기부터 개인투자용 국채 최소 청약단위를 현행 10만원에서 1만원으로 낮춘다.",
                "주말과 공휴일을 포함해 24시간 비대면 청약을 받는다.",
                "다만 청약 첫날은 오전 9시부터, 마지막 날은 오후 4시까지만 신청할 수 있다.",
                "내년 2분기부터는 5년물에도 투자할 수 있어 만기를 선택할 수 있다.",
                "내년 4분기부터는 생산적 금융 ISA에서도 직접 투자할 수 있다."]
        body = prefix + " ".join(rows)
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), " ".join(rows))
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(
            dict(item((title, body)), telegram_core_fact=rows[3])))

    def test_headline_actions_keep_approval_scope_control_and_pending_vote(self):
        cases = [
            ("반도체 국가산단 기업이전단지 조성", [
                "시는 산업단지계획 2차 변경안이 국토부 승인을 받아 고시됐다고 밝혔다.",
                "변경안은 이전해야 하는 기업을 위해 기업이전단지를 포함했다.",
                "이전단지는 약 49만제곱미터 규모로 조성된다.",
                "하루 3만2000세제곱미터 배수지 설치 계획도 반영됐다."]),
            ("대표, 최대주주 된다", [
                "회사는 최대주주 변경을 수반하는 주식양수도 계약을 체결했다.",
                "매수자는 보통주 541만주(6.22%)를 약 154억원에 취득한다.",
                "거래 후 매도자 지분율은 15.54%에서 9.33%로 낮아진다.",
                "대표의 직간접 보유 주식은 특수관계인 포함 16.26%로 늘어난다."]),
            ("알파 노사, 임금 6.2% 인상안 잠정 합의", [
                "알파 노사는 임금을 6.2% 인상하기로 잠정 합의했다.",
                "일시금은 월 기본급인 상여기초의 200%로 알려졌다.",
                "노조는 쟁의행위를 중단하고 30일까지 조합원 찬반투표를 진행한다."]),
            ("알파페이, 오프라인 결제 영역 확장", [
                "알파의 결제 자회사는 최근 앱을 내놓고 편의점 3사에서 QR코드 결제 서비스를 열었다.",
                "지금은 정식 출시에 앞서 시작한 시범운영 기간이다.",
                "기존에는 알파 플랫폼과 일부 외부 온라인몰에서만 사용할 수 있었다."]),
        ]
        for title, rows in cases:
            with self.subTest(title=title):
                self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
                stale = dict(item((title, " ".join(rows))), telegram_core_fact=rows[0])
                self.assertIn("headline_primary_amount_period_or_population_mismatch",
                              q.source_core_fact_errors(stale))

    def test_ongoing_strategy_and_local_offers_do_not_replace_new_market_events(self):
        cases = [
            ("알파, 전력 기술 개발…경쟁력 강화",
             "알파는 전력 기술 개발에 나섰다. 29일 업계에 따르면 연구개발 일환으로 제어 알고리즘을 개발하고 있다. 기술 개발 배경은 재생에너지 확대다.",
             "ongoing_rd_strategy_without_verified_milestone_or_commercial_terms"),
            ("기보, 강원지역 중소기업에 1000억원 규모 보증 공급",
             "기보가 지역 중소기업을 대상으로 협약보증을 공급한다. 금융지원 업무협약으로 보증료를 감면한다.",
             "regional_guarantee_offer_not_disclosed_issuer_financing"),
            ("미 쿠바 공습, 시장 충격은 제한적…장기화 주목",
             "연구원은 보고서에서 충격이 제한적이라고 전망했다. 간밤 시장의 반응을 해설했다.",
             "attack_market_impact_commentary_not_new_action_or_market_print"),
        ]
        for title, body, reason in cases:
            with self.subTest(title=title):
                self.assertEqual(m.non_catalyst_context(title, body), reason)
                self.assertEqual(m.assess(title, body, published=DAY)["disposition"], "exclude")
        self.assertFalse(m.non_catalyst_context(
            "알파, 전력 기술 개발 성공·효율 30% 개선", cases[0][1]))
        self.assertFalse(m.non_catalyst_context(
            "전국 중소기업 신규 보증 공급 확정", cases[1][1]))
        self.assertFalse(m.non_catalyst_context(
            "쿠바 추가 공습, 시장 충격은 제한적", cases[2][1]))
        self.assertFalse(m.non_catalyst_context(
            "쿠바 공습 후 유가 5% 상승", cases[2][1]))

    def test_automated_contract_disclosure_keeps_counterparty_price_and_dates(self):
        title = "알파 수주공시 - 2026년 IT 서비스 계약 4403.1억원"
        rows = ["알파는 2026년 IT 서비스 계약에 관한 단일판매ㆍ공급계약체결을 26일 공시했다.",
                "계약 상대방은 베타이고, 계약금액은 4403.1억원으로 최근 알파 매출액 대비 3.16%다.",
                "이번 계약의 기간은 2026년 01월 01일부터 2026년 12월 31일까지로 약 11개월이다."]
        core = q.material_detail_core(title, rows)
        self.assertIn(rows[1], core)
        self.assertIn("2026년 01월 01일부터 2026년 12월 31일까지다.", core)
        self.assertNotIn("11개월", core)
        a = dict(item((title, " ".join(rows))), telegram_core_fact=rows[0])
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(a))

    def test_board_injunction_keeps_ruling_and_conditional_control_change(self):
        title = "알파, 가처분 고비 넘어 이사회 우위·3월 주총 준비"
        rows = ["서울중앙지법은 전날 알파 이사 6명의 직무집행정지 가처분 신청을 모두 기각했다.",
                "모두 인용됐다면 이사회 구도가 12대 7에서 6대 7로 역전될 상황이었다.",
                "경영권 분쟁은 내년 3월 정기주총에서 분수령을 맞는다.",
                "전체 이사 19명 중 9명이 임기 만료를 앞두고 있다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
        a = dict(item((title, " ".join(rows))), telegram_core_fact=rows[-1])
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(a))

    def test_retrospective_and_personal_reports_do_not_borrow_market_numbers(self):
        cases = [
            ("하반기 낙폭 코스피 3분의 1…잘 버틴 ETF",
             "최근 6개월간 ETF의 평균 수익률은 -13%였다. 비교지수와 포트폴리오를 살폈다.",
             "fund_historical_relative_returns_not_incremental_market_news"),
            ("직장인 세금 얼마나 줄까…연봉 8500만원 최대 55만원",
             "과표 변경에 따른 개인별 세 부담 경감액을 계산했다.",
             "personal_tax_calculation_not_new_legislative_action"),
            ("수십조원 공급한 생산적 금융…금융지주별 셈법",
             "금융지주들이 연간 목표 달성 실적을 백서로 공개했다. 집계 기준이 달라 공급액을 비교하기 어렵다.",
             "bank_annual_financing_roundup_with_incomparable_bases"),
            ("김해시의회, 수의계약 논란 의원 사퇴 요구",
             "의원의 배우자가 소유한 회사와 수의계약을 했다는 개인 이해충돌 논란이다.",
             "local_political_procurement_dispute_without_market_scope"),
        ]
        for title, body, reason in cases:
            with self.subTest(title=title):
                self.assertEqual(m.non_catalyst_context(title, body), reason)
                for lane in ("live", "preopen"):
                    with patch.dict(os.environ, RADAR_RUN_MODE=lane):
                        self.assertEqual(m.assess(title, body, published=DAY)["disposition"], "exclude")
        self.assertFalse(m.non_catalyst_context(
            "ETF 수익률 반등·신규 상장", cases[0][1]))
        self.assertFalse(m.non_catalyst_context(
            "ETF 수익률 반등", cases[0][1] + " 이번 주 순유입은 1조원이다."))
        self.assertFalse(m.non_catalyst_context(
            "소득세 법안 국회 통과", cases[1][1]))
        self.assertFalse(m.non_catalyst_context(
            "생산적 금융 신규 대출 약정 체결", cases[2][1]))
        self.assertFalse(m.non_catalyst_context(
            "상장사, 공공 공급계약 해지 공시", cases[3][1]))

    def test_disclosed_stake_purchase_keeps_amount_ownership_and_pending_date(self):
        title = '알파글로벌 "계열사 베타 주식 41억원에 취득"'
        rows = ["코스피 상장사 알파글로벌은 계열사 베타의 주식 2만5500주를 41억원에 취득한다고 26일 공시했다.",
                "주식 취득 뒤 알파글로벌의 베타 지분율은 51%가 된다.",
                "주식 취득 예정일은 내년 1월 6일이다.",
                '알파글로벌은 이번 주식 취득의 목적을 "사업 확장"이라고 밝혔다.']
        core = q.material_detail_core(title, rows)
        self.assertEqual(core, " ".join(rows))
        self.assertIn("예정일", core)
        self.assertNotIn("완료했다", core)
        same_day = rows.copy()
        same_day[2] = "주식 취득 예정일은 공시 당일이다."
        self.assertIn(same_day[2], q.material_detail_core(title, same_day))
        investment_title = title.replace("계열사 베타", "베타투자조합")
        investment_body = " ".join(same_day).replace("계열사 베타", "베타투자조합").replace("베타 지분율", "베타투자조합 지분율")
        full_core = q.primary_headline_measure_core(investment_title, investment_body, DAY)
        for required in ("41억원", "51%", "취득 예정일은 공시 당일"):
            self.assertIn(required, full_core)
        a = dict(item((title, " ".join(rows))), telegram_core_fact=rows[1])
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(a))

    def test_exact_audited_body_overrides_lossy_parsing_but_not_changed_facts(self):
        title = "내년 국고채 219.8조원 발행"
        body = ("재정경제부는 26일 '2027년 국고채 발행계획 및 국채시장 정책방향'을 발표했다. "
                "국고채 총 발행계획은 219.8조원이다. 순발행 규모는 91조3000원이다. "
                "차환발행 규모는 128조6000억원이다. 내년 2분기부터 최소 청약단위를 10만원에서 1만원으로 낮춘다.")
        a = item((title, body))
        raw_key = m.source_event_identity(a)
        self.assertTrue(raw_key)
        reviewed_key = "source_event:v2:sovereign_issuance_plan:" + "a" * 64
        proof = dict(source_title=title, link=a["link"], source_published_kst=a["published"],
                     source_body_sha256=hashlib.sha256(body.encode()).hexdigest(),
                     source_event_identity=reviewed_key, run_id=123, message_id=456)
        with patch.object(m, "verified_event_aliases", return_value=(proof,)):
            self.assertEqual(m.source_event_identity(a), reviewed_key)
            for changed in (dict(a, source_body=body.replace("2분기", "3분기")),
                            dict(a, source_title="정정 " + title), dict(a, body_verified=False),
                            dict(a, link="https://other.example/changed")):
                self.assertNotEqual(m.source_event_identity(changed), reviewed_key)
        self.assertEqual(m.source_event_identity(a), raw_key)
        proofs = [p for p in m.verified_event_aliases() if p["message_id"] == 6387]
        self.assertEqual(len(proofs), 1)
        self.check_delivery_proofs(proofs, "2026-12-29T17:57:30+09:00")
        empty = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(empty)
        self.assertFalse(empty["seen"])

    def test_genre_filters_do_not_depend_on_financial_words_in_headline(self):
        cases = [
            ("북미 로봇용 영구자석 수주…매수자금 부족하다면",
             "국내 기업이 영구자석 공급계약을 체결했다. 하이스탁론은 주식자금 상품을 운영한다. "
             "신용미수 대환 상담센터에서 대출 상담을 할 수 있다.",
             "investment_loan_solicitation_not_market_news"),
            ("양산시, 혼인신고하면 50만원 지원",
             "경남 양산시는 혼인신고한 국민에게 개인별 50만원을 현금으로 지급한다. 신혼부부 신청을 안내했다.",
             "local_household_benefits_without_market_scope"),
            ("스테이크 먹으려 4시간 대기…성탄 연휴 패밀리레스토랑 특수",
             "크리스마스 연휴 나흘간 주요 레스토랑 매장 매출이 늘었다. 방문객과 한정 메뉴 판매가 증가했다.",
             "holiday_brand_sales_promotion_not_issuer_results"),
            ("관세청, 올해 금융범죄 4666억원 적발",
             "관세청이 합동단속 활동실적을 발표했다. 연간 범죄 적발액을 집계한 운영실적이다.",
             "annual_enforcement_totals_not_new_issuer_or_market_rule"),
        ]
        for title, body, reason in cases:
            with self.subTest(title=title):
                result = m.assess(title, body, published=DAY)
                self.assertEqual(result["disposition"], "exclude")
                self.assertEqual(result["reason"], reason)
        self.assertFalse(m.retail_metric_scope_reason(
            "외식기업 연결 매출 실적 발표",
            "크리스마스 연휴 나흘간 매장 방문객이 늘었다. 분기 연결 매출 1조원과 영업이익을 공시했다."))

    def test_broadcast_designation_uses_action_not_past_earnings(self):
        body = ("미국이 CXMT를 중국 군사기업 명단에서 제외했습니다. "
                "지난 7월 CXMT가 상장했습니다. 상장 당시 주가가 올랐습니다. 자금을 확보했습니다. "
                "미국 국방부는 현지시간 25일 연방관보를 통해 중국군을 지원하는 기업 명단에서 CXMT를 제외한다고 밝혔습니다. "
                "다만 이번 결정이 미국의 대중국 반도체 수출통제 완화를 의미하는 건 아닙니다. "
                "미국 국방부는 추가 근거를 확보하면 CXMT를 다시 군사기업으로 지정할 수 있다는 입장을 밝혔습니다.")
        title = "미 군사기업 명단서 빠진 중국 CXMT…추격 빨라지나"
        key = m.source_event_identity(item((title, body)))
        self.assertIn(":military_list_action:", key)
        core = q.primary_headline_measure_core(title, body, DAY)
        self.assertIn("25일", core)
        self.assertIn("명단", core)
        self.assertIn("완화를 의미하는 건", core)
        self.assertNotIn("지난 7월", core)
        self.assertTrue(m.core_focus_aligned(title, core))
        self.assertNotEqual(key, m.source_event_identity(item(("정정 " + title, body))))

    def test_freight_comparison_does_not_attribute_prior_rise_to_new_attack(self):
        rows = ["미국 걸프에서 유럽으로 향하는 운반선 운임은 이날 t당 123.09달러로 집계됐다.",
                "전 거래일과 같지만 지난 22일보다 29.4% 상승했다.",
                '한 LNG 거래업자는 "선적과 수출에 즉각적인 영향은 없을 것으로 본다"고 밝혔다.']
        core = q.material_detail_core("공습으로 공급망 긴장…운송비 우려", rows)
        self.assertEqual(core, " ".join(rows))

    def test_plan_and_warning_aliases_require_matching_sent_receipts(self):
        proofs = [p for p in m.verified_event_aliases() if p["message_id"] == 6385]
        self.assertEqual(len(proofs), 4)
        self.check_delivery_proofs(proofs, "2026-12-29T17:14:22+09:00")
        empty = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(empty)
        self.assertFalse(empty["seen"])

    def test_annual_issuance_plan_is_one_release_across_headline_angles(self):
        rows = [
            "재정경제부는 26일 '2027년 국고채 발행계획 및 국채시장 정책방향'을 발표했다.",
            "국고채 총 발행계획은 219조8천억원으로 정해졌다.",
            "순발행 규모는 91조3천억원, 차환발행 규모는 128조6천억원이다.",
            "내년 2분기부터는 최소 청약단위도 10만원에서 1만원으로 낮춘다.",
        ]
        first = ("내년 국고채 219.8조 발행", " ".join(rows))
        second = ("개인 국채 1만원부터 산다", " ".join(rows).replace("219조8천억", "219.8조"))
        key = self.assert_one_release(first, second, "sovereign_issuance_plan")
        core = q.primary_headline_measure_core(*first, DAY)
        self.assertIn("219조8천억원", core)
        self.assertIn("91조3천억원", core)
        self.assertIn("2분기부터", core)
        for title, body in (
            ("정정 " + first[0], first[1]), (first[0], first[1].replace("219조8천억", "229조8천억")),
            (first[0], first[1].replace("26일", "25일")), (first[0], first[1].replace("2027년", "2028년")),
            (first[0], first[1].replace("2분기", "3분기")),
        ):
            self.assertNotEqual(key, m.source_event_identity(item((title, body))))
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(
            dict(item(first), telegram_core_fact=rows[-1])))

    def test_intelligence_warning_does_not_duplicate_but_attack_is_new(self):
        body = ("새해 휴전을 앞두고 러시아의 미사일 공격 가능성을 우크라이나 정보당국이 경고했다. "
                "25일(현지 시간) 우크라이나 국방정보국장은 러시아가 공습을 준비 중이라고 밝혔다. "
                "미사일 약 70발이 동원될 가능성이 있다.")
        first = ("러시아, 새해 휴전 전 공습 준비", body)
        second = ('우크라 "러, 미사일 70발 가능성"', body.replace("미사일 약 70발", "미사일 70발 이상"))
        key = self.assert_one_release(first, second, "ceasefire_attack_warning")
        for pair in (("러시아, 실제 공격 개시", body),
                     (first[0], body.replace("70발", "100발")),
                     (first[0], body.replace("25일", "26일")),
                     ("우크라, 러시아 경고 부인", body)):
            self.assertNotEqual(key, m.source_event_identity(item(pair)))
        self.assertFalse(m.source_event_identity(dict(item(first), body_verified=False)))

    def test_administration_annual_achievements_are_not_new_capex(self):
        title = "강원도, AI 데이터센터 착공 등 올해 성과 발표"
        body = ("강원도는 AI 데이터센터 착공 등을 올해 도정 주요 성과로 꼽았다. "
                "29일 도정 주요 성과를 발표했다. 민선 출범 이후 투자유치를 추진했다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "local_administration_retrospective_not_new_policy")
        self.assertFalse(m.non_catalyst_context("강원도, 공장 착공과 신규 예산 확정", body))

    def test_hack_loss_summary_preserves_amount_attribution_and_customer_scope(self):
        title = "코인베이스 소액 털렸다더니 3분기 영업익 1.4배"
        rows = ["미국 거래소 코인베이스의 해킹 피해액이 8640만달러로 추산됐다.",
                "가상자산 전문매체 더블록은 거래 기록을 분석해 탈취액을 8640만달러로 추산했다.",
                "코인베이스의 3분기 영업이익의 약 1.4배다.",
                "코인베이스는 정확한 탈취액을 공개하지 않았다.",
                "코인베이스는 고객 자금에는 피해가 없다고 밝혔다."]
        core = q.primary_headline_measure_core(title, " ".join(rows), DAY)
        for term in ("더블록", "8640만달러", "추산", "3분기 영업이익", "공개하지", "고객 자금"):
            self.assertIn(term, core)
        self.assertFalse(q.source_core_fact_errors(dict(item((title, " ".join(rows))), telegram_core_fact=core)))
        self.assertTrue(q.source_core_fact_errors(dict(item((title, " ".join(rows))), telegram_core_fact=rows[2])))

    def test_closing_and_fiscal_aliases_require_existing_matching_receipts(self):
        proofs = [p for p in m.verified_event_aliases()
                  if p["message_id"] in (6382, 6384)
                  and not p["source_event_identity"].startswith("source_event:v2:monthly_port_throughput:")]
        self.assertEqual(len(proofs), 3)
        self.check_delivery_proofs(proofs, "2026-12-29T16:52:09+09:00")
        empty = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(empty)
        self.assertFalse(empty["seen"])

    def test_closing_both_indices_do_not_depend_on_title_scope_or_particle(self):
        a = ("코스피 1.9%·코스닥 3% 강세",
             "26일 한국거래소에 따르면 코스피 지수는 전장보다 99.35포인트(1.93%) 오른 5238.44에 거래를 마쳤다. "
             "코스닥 지수도 24.10포인트(3.27%) 상승한 761.80에 장을 마감했다.")
        b = ("코스피 5200선 회복",
             "[마감시황] 26일 코스피는 전 거래일 대비 99.35포인트(1.93%) 오른 5238.44에 거래를 마쳤다. "
             "코스닥은 전 거래일 대비 24.10포인트(3.27%) 오른 761.80에 마감했다.")
        key = self.assert_one_release(a, b, "krx_index_print")
        self.assertNotEqual(key, m.source_event_identity(item((b[0], b[1].replace("761.80", "771.80")))))
        self.assertNotEqual(key, m.source_event_identity(item(("정정 " + b[0], b[1]))))

    def test_unfunded_brand_targets_do_not_borrow_competitor_results(self):
        title = "경쟁사 견제하는 브랜드, 동네 상권 파고든다"
        body = ("라이프스타일 브랜드가 매장을 400개까지 늘리며 생활용품 시장에 진출한다. "
                "중장기적으로 확대하지만 구체적인 일정은 확정되지 않았다. "
                "경쟁사 의류용품 매출은 90% 늘었다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "brand_store_target_without_committed_market_execution")
        self.assertFalse(m.non_catalyst_context(title, body + " 오늘 신규 투자 1조원을 확정했다."))

    def test_negotiation_warning_keeps_statement_not_assumed_attack_order(self):
        body = ("28일(현지시간) 파이낸셜타임스(FT)에 따르면 트럼프 대통령은 기자회견을 했다. "
                "트럼프 대통령은 협상이 실패하면 행동에 나설 것이라고 경고했다. "
                "이어 협상 조건은 명확하고 인내심에 한계가 있다고 말했다.")
        core = q.primary_headline_measure_core("트럼프, 쿠바 협상 결렬 시 행동", body, DAY)
        self.assertIn("28일(현지시간)", core)
        self.assertIn("협상이 실패하면", core)
        self.assertNotIn("공습을 명령", core)

    def test_return_backtest_and_annual_theme_outlook_need_new_execution(self):
        title = "배당금 미리 공개한 8곳, 수익 지켰나"
        body = ("기자가 투자 수익률을 분석했다. 28일 종가에 매수해 29일 종가에 매도했다고 가정했다. "
                "매수 시점에 따라 수익률이 달랐다. 세금과 거래비용을 반영하지 않았다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "hypothetical_dividend_return_backtest_not_new_payout")
        self.assertFalse(m.non_catalyst_context("신규 배당 결정과 수익 전망", body))
        title = "운용사 내년 AI 주목…투자 기회 확대"
        body = ("대체투자 운용사는 주요 투자 테마로 AI와 국방을 꼽았다. "
                "2027년 투자 전망에서 지난해 누적 투자액을 소개했다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "asset_manager_annual_theme_outlook_not_new_market_execution")
        self.assertFalse(m.non_catalyst_context(
            title, body + " 오늘 신규 투자 1조원을 확정했다."))

    def test_old_crisis_context_is_not_a_new_macro_release(self):
        title = "[군사 공격] 33년 만의 최악 경제난"
        body = ("유엔은 지난 16일 발표한 보고서에서 경제가 11.5% 감소할 것으로 추산했다. "
                "이번 침체는 1993년 이후 최악이다. 당시 옛 소련의 지원이 중단됐다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "retrospective_country_crisis_not_new_macro_or_policy_action")
        self.assertFalse(m.non_catalyst_context(
            title, body + " 오늘 중앙은행이 금리를 2%포인트 인상했다."))

    def test_fiscal_estimate_is_attributed_followup_not_enactment(self):
        title = "소득세 물가연동제로 2.6조 세수 완화 추정"
        rows = ["청와대는 25일 소득세 과세표준 조정으로 2조6000억원 세수 완화 효과를 추정했다.",
                "소득세 물가연동제 도입안이다.",
                "과표 조정은 2027년 소득분부터 적용된다.",
                "정부는 소득세법 개정안을 발의해 국회와 협의할 방침이다."]
        core = q.material_detail_core(title, rows)
        self.assertIn("2조6000억원", core)
        self.assertIn("2027년 소득분", core)
        self.assertIn("국회와 협의", core)
        a = item((title, " ".join(rows)))
        key = m.source_event_identity(a)
        self.assertIn(":income_tax_fiscal_estimate:", key)
        self.assertEqual(key, m.source_event_identity(dict(a, source_title="靑 소득세 세수 감소 추산")))
        self.assertNotEqual(key, m.source_event_identity(
            dict(a, source_body=a["source_body"].replace("2조6000억원", "3조6000억원"))))

    def test_market_close_and_hbm_forecast_preserve_measures_and_basis(self):
        rows = ["29일 한국거래소에 따르면 코스피 지수는 1.93% 오른 5238.44에 거래를 마쳤다.",
                "코스닥 지수도 3.27% 상승한 761.80에 장을 마감했다.",
                "이날은 외국인과 기관이 순매도했으나 개인의 매수세가 이를 상쇄했다."]
        core = q.material_detail_core("코스피·코스닥 강세", rows)
        self.assertEqual(core, " ".join(map(q.normalized_article_sentence, rows)))
        rows = ["29일 시장조사업체 카운터포인트에 따르면 2028년 AI 서버용 ASIC의 HBM 비트 수요가 2024년 대비 약 35배 증가할 것으로 내다봤다.",
                "2028년에는 HBM3E가 56.3%, HBM4가 22.1%의 비중을 차지할 것으로 예상된다.",
                "AI 추론 서비스에서는 대화가 길어질수록 KV 캐시가 커진다."]
        core = q.material_detail_core("AI 추론이 바꾸는 HBM 시장", rows)
        self.assertEqual(core, " ".join(map(q.normalized_article_sentence, rows)))

    def test_port_monthly_volume_keeps_total_and_mixed_components(self):
        rows = ["항만공사는 11월 물동량이 전년 대비 4% 감소한 1562만 톤이라고 밝혔다.",
                "원유는 9.3% 감소한 반면 석유정제품은 7.2% 늘었다.",
                "차량 13.9%, 철강 23.1% 감소가 전체 물동량 감소에 영향을 줬다."]
        self.assertEqual(q.material_detail_core("11월 항만 물동량 감소", rows), " ".join(rows))

    def test_past_strategy_decks_and_unfunded_startup_profiles_are_not_new_actions(self):
        title = "그룹 전략 성과 가시화…핵심자원 공급망 확대"
        body = ("그룹은 지난 7월 전략을 발표했다. 지난 10월 리튬 공장을 준공했다. "
                "지난 11월 가스전을 인수했다. 사업 연계를 강화할 계획이다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "corporate_strategy_roundup_of_past_actions_not_new_execution")
        self.assertFalse(m.non_catalyst_context(title, body + " 오늘 신규 투자 1조원을 확정했다."))
        title = "스타트업 스케일업…폐자원의 재발견"
        body = ("기술지주 출자기업인 스타트업은 재생연료 기술을 개발했다. "
                "당시 19억원 투자유치를 받았고 누적 투자유치는 80억원이다. "
                "내년 자금 조달과 착공을 거쳐 공장을 건립할 계획이다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "startup_profile_with_unfunded_factory_not_current_market_execution")
        self.assertFalse(m.non_catalyst_context(title, body + " 오늘 500억원 공급 계약을 체결했다고 공시했다."))
        self.assertFalse(m.evidence_is_new_event(
            "capital_or_shareholder_action", "기술지주의 출자기업 알파는 생산 기술을 보유한 기업이다."))
        self.assertTrue(m.evidence_is_new_event(
            "capital_or_shareholder_action", "기술지주가 출자기업에 추가 출자하기로 결정했다."))

    def test_money_market_aum_is_not_net_inflow(self):
        title = "5조원 몰린 ETF, 무엇?"
        body = ("머니마켓 ETF의 순자산이 5조원을 돌파했다. 연환산 수익률은 3.9%다. "
                "총보수는 0.04%로 현금관리 수단이다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "money_market_fund_aum_promotion_without_new_flow_or_terms")
        self.assertFalse(m.non_catalyst_context(title, body + " 이번 주 순유입은 1조원이다."))
        self.assertFalse(m.non_catalyst_context(title, body + " 총보수를 0.03%로 인하했다."))

    def test_current_attack_not_old_embargo_and_euv_estimate_not_order(self):
        title = "트럼프, 쿠바 수도 공습"
        body = ("트럼프 대통령이 28일(현지시간) 새벽 쿠바 수도를 타격했다. "
                "지난 1월 원유 봉쇄를 시작했다. "
                "블룸버그통신에 따르면 달러지수는 0.3% 상승했고 미 국채 금리는 1bp 하락했다.")
        core = q.primary_headline_measure_core(title, body, DAY)
        self.assertIn("28일", core)
        self.assertIn("0.3%", core)
        self.assertNotIn("지난 1월", core)
        title = "EUV 수요도 HBM이 주도"
        body = ("불과 3년 전 EUV 수요는 GPU 중심이었지만 올해 HBM 수요가 GPU를 넘어선 것으로 추산됐다. "
                "장비업체 주가 반등에는 설비투자 확대 기대가 있다는 분석이 나온다.")
        core = q.primary_headline_measure_core(title, body, DAY)
        self.assertIn("추산됐다", core)
        self.assertIn("기대", core)
        self.assertNotIn("수주했다", core)

    def test_holiday_brand_sales_are_not_issuer_earnings(self):
        title = "외식 브랜드 연휴 매출 200억원 돌파"
        body = ("레스토랑 브랜드는 크리스마스 나흘간 매출 200억원을 기록했다. "
                "전국 매장 방문객은 20% 늘었으며 예약과 시즌 메뉴 판매가 증가했다.")
        reason = "holiday_brand_sales_promotion_not_issuer_results"
        self.assertEqual(m.retail_metric_scope_reason(title, body), reason)
        self.assertEqual(m.retail_metric_scope_reason("외식 브랜드 연휴 실적 역대 최대", body), reason)
        self.assertEqual(m.assess(title, body)["disposition"], "exclude")
        self.assertFalse(m.retail_metric_scope_reason(
            "외식기업 분기 연결 매출 2조원",
            body + " 회사의 분기 연결 매출은 2조원, 영업이익은 500억원이다."))
        self.assertFalse(m.retail_metric_scope_reason(
            "외식 브랜드 공급 계약 체결", body + " 회사가 공급 계약을 체결했다고 공시했다."))

    def test_donation_and_private_operator_results_need_market_transmission(self):
        title = "국민연금, 지역사회 상생형 햇빛발전소 설립"
        body = ("국민연금은 사옥 옥상을 협동조합에 임대했다. "
                "임직원과 주민 출자, KB금융 기부금으로 설립했다. "
                "수익은 사회공헌기금으로 지역사회에 환원한다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "donation_funded_community_project_not_market_capital_action")
        self.assertEqual(m.assess(title, body)["disposition"], "exclude")
        self.assertFalse(m.non_catalyst_context(
            title, body + " 상장사와 500억원 공급 계약을 체결했다고 공시했다."))
        private_title = "사모펀드 리조트 정상화…영업손실 축소"
        private = ("사모펀드가 인수한 카지노 리조트의 실적이 개선됐다. "
                   "회계연도 매출 5148억원, 영업손실 37억원을 기록했다. "
                   "지난해 11월 1조2700억원 PF 차환에 성공했다.")
        self.assertEqual(m.non_catalyst_context(private_title, private),
                         "private_consumer_operator_results_without_public_market_event")
        self.assertFalse(m.non_catalyst_context(
            private_title, private + " 상장 모기업의 연결 실적에 포함됐다."))
        self.assertFalse(m.non_catalyst_context(
            private_title, private + " 오늘 대출 차환에 실패해 채무불이행을 발표했다."))

    def test_new_transaction_and_adoption_metrics_keep_basis(self):
        title = "물류센터 5곳 인수"
        rows = ["하인즈는 물류센터 5곳을 인수했다고 29일 밝혔다.",
                "이번 거래의 총 매입가는 약 4042억원이다.",
                "물류센터 5곳의 총면적은 약 20만5000제곱미터다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
        title = "국내 스마트폰 10대 중 9대는 AI폰"
        rows = ["카운터포인트리서치에 따르면 3분기 국내 스마트폰 판매량 중 AI폰 비중은 90%로 집계됐다.",
                "지난해 같은 기간 75%보다 15%포인트 상승했다.",
                "같은 기간 글로벌 AI폰 판매 비중은 35%에서 42%로 늘었다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))

    def test_direct_financing_summary_preserves_decline_and_exception(self):
        title = "유상증자 빼면…기업 자금조달 전방위 축소"
        rows = ["대규모 유상증자를 제외하면 모든 분야에서 조달 규모가 감소했다.",
                "금융감독원이 29일 발표한 11월 직접금융 조달실적은 총 32조1595억원으로 집계됐다.",
                "전월 대비 1조3470억원 감소(4.0% 감소)한 규모다.",
                "회사채 발행실적은 29조2033억원으로 전월 대비 8.2% 감소했다."]
        core = q.material_detail_core(title, rows)
        for phrase in ("유상증자를 제외하면", "32조1595억원", "4.0%", "회사채", "8.2%"):
            self.assertIn(phrase, core)

    def test_tax_receipt_upgrade_requires_existing_sent_source(self):
        proofs = [p for p in m.verified_event_aliases()
                  if p["message_id"] in (6378, 6379)
                  and ":income_tax_indexation_plan:" in p["source_event_identity"]]
        self.assertEqual(len(proofs), 2)
        self.assertEqual(len({p["source_event_identity"] for p in proofs}), 1)
        self.check_delivery_proofs(proofs, "2026-12-29T14:55:42+09:00")
        state = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(state)
        self.assertFalse(state["seen"])

    def test_tax_package_rewrites_keep_event_year_not_past_tax_law(self):
        title = "소득세 과표 상향·물가연동제 추진"
        common = ("비서실장은 25일 월급방위대 과제 브리핑을 발표했다. "
                  "연봉 1억2000만원 초과자의 공제한도를 축소한다. "
                  "식대 비과세는 월 20만원에서 25만원으로 올린다. "
                  "2년마다 물가에 연동한다. 정부는 소득세법 개정안을 발의할 계획이다. "
                  "2027년 소득분에 적용할 계획이다.")
        a = ("정부 예시안에서 세율 6%를 매기는 과표 상한은 1400만원에서 1500만원으로, "
             "15%를 매기는 상한은 5000만원에서 5300만원으로 오른다. " + common)
        b = ("기존 상단은 1400만원, 5000만원이다. "
             "예시안에서 세율 6% 구간 상단은 1500만원, 15% 구간 상단은 5300만원이다. "
             "2022년 소득세법 개정이 있었다. " + common)
        first, other = item((title, a)), item(("정부 소득세 개편안 발표", b))
        key = m.source_event_identity(first)
        self.assertIn(":income_tax_indexation_plan:", key)
        self.assertEqual(key, m.source_event_identity(other))
        self.assertEqual(key, m.source_event_identity(dict(other, published="2026-12-27T06:30+09:00")))
        for changed in (b.replace("5300만원", "5400만원"), b.replace("2027년 소득", "2028년 소득"),
                        b.replace("25만원", "30만원"), b.replace("발의할 계획", "공포했다"),
                        b.replace("25일", "26일")):
            self.assertNotEqual(key, m.source_event_identity(dict(other, source_body=changed)))
        core = q.primary_headline_measure_core(title, b, DAY)
        self.assertIn("2027년 소득", core)
        self.assertNotIn("2022년", core)
        self.assertIn("국회 처리가 남아", core)
        self.assertIn("1억2000만원", core)

    def test_published_designation_notice_not_proposed_or_different_list(self):
        title = "美 CXMT 군사기업 명단서 삭제"
        a = "미 국방부는 25일 CXMT를 1260H 명단에서 제외했다고 밝혔다."
        b = "25일 로이터에 따르면 미 국방부는 연방관보를 통해 CXMT를 1260H 명단에서 제외한다고 공고했다."
        key = self.assert_one_release((title, a), (title, b), "military_list_action")
        self.assertTrue(m.core_focus_aligned(title + "…메모리 업계 우려", b))
        self.assertFalse(m.core_focus_aligned(title + "…메모리 업계 우려", "CXMT는 D램 점유율 9%를 기록했다."))
        self.assertFalse(m.core_focus_aligned(title, b.replace("CXMT", "YMTC")))
        self.assertEqual(m.assess(title, b, published=NOW.isoformat())["disposition"], "keep")
        block = "1) " + title + "…메모리 업계 우려\n- 핵심: " + b + '\n- 출처: <a href="https://news.example/">원문</a>'
        self.assertFalse(q.compact_alert_block_errors(block))
        for changed in (b.replace("공고했다", "공고할 예정이다"),
                        b.replace("국방부", "상무부"), b.replace("25일", "26일")):
            self.assertNotEqual(key, m.source_event_identity(item((title, changed))))

    def test_local_retail_old_project_and_private_rescue_without_execution(self):
        pairs = [
            ("서울 외식 매출 3주 연속 감소", "서울 외식업 사업장의 카드 매출이 감소했다. 점포당 카드 매출은 3.1% 줄었다.",
             "local_merchant_card_sales_not_national_macro_or_issuer_results"),
            ("기업들 동남아 LNG 시장 공략 속도",
             "업계에 따르면 기업들은 사업을 확대하고 있다. 지난 23일 자산 인수 계약을 맺었다.",
             "industry_expansion_roundup_with_prior_deal_not_new_execution"),
            ("스타트업, 로봇 무선충전 65억 투자유치",
             "창업기업은 투자 유치를 발표했다. 자금난 해소를 위한 구원투자(레스큐 펀딩)다.",
             "private_rescue_funding_without_public_market_execution"),
        ]
        for title, body, reason in pairs:
            self.assertEqual(m.non_catalyst_context(title, body), reason)
        self.assertFalse(m.non_catalyst_context("기업들 동남아 LNG 시장 공략 속도",
                         pairs[1][1] + " 이번 신규 공급 계약을 체결했다고 공시했다."))
        self.assertFalse(m.non_catalyst_context(pairs[2][0], pairs[2][1] + " 상장 기업이 투자를 공시했다."))
        self.assertFalse(m.non_catalyst_context("전국 소매판매 감소", pairs[0][1]))

    def test_research_advice_and_private_portfolio_roundup_not_new_policy(self):
        t = "연구원, 공공기술 지역기업 성장으로 이어져야"
        b = ("연구기관의 정책지가 지역 기술사업화 생태계가 필요하다는 제언을 발표했다. "
             "2027년 1월 법률 시행을 계기로 한 필요성을 짚었다. 과거 연구개발비는 73%가 수도권에 집중됐다.")
        self.assertEqual(m.non_catalyst_context(t, b),
                         "research_policy_recommendation_not_new_market_execution")
        self.assertFalse(m.non_catalyst_context(t, b + " 이번 100억원 공급 계약을 체결했다고 공시했다."))
        t = '초기투자사, 올해 96개사에 237억원 "역대 최대 투자 규모"'
        b = ("투자 전문 액셀러레이터는 올해 투자 규모를 잠정 집계했다. "
             "17개 분야 96개 기업에 투자했다. 연간 투자액은 237억원이다.")
        self.assertEqual(m.non_catalyst_context(t, b),
                         "accelerator_annual_portfolio_roundup_without_public_market_event")
        self.assertFalse(m.non_catalyst_context(t, b + " 코스닥 상장사가 이번 투자계약을 공시했다."))

    def test_cancelled_order_keeps_revenue_exposure_and_reason(self):
        title = "알파건설, 2673억 규모 공급계약 해지"
        rows = ["알파건설은 2673억원 아파트 공급계약이 해지됐다고 29일 공시했다.",
                "이는 지난해 매출액 대비 24.29%에 해당하는 규모다.",
                "해지 사유는 상호 합의에 따른 대여금 및 공사대금 전액 상환과 시공권 포기다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
        self.assertFalse(q.material_detail_core(title, rows[:-1]))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, " ".join(rows))), telegram_core_fact=rows[0])))

    def test_oled_share_core_preserves_current_vs_forecast_and_attribution(self):
        title = "삼성D, LGD 과반 점유율 흔든다"
        rows = ["옴디아에 따르면 태블릿용 OLED 매출이 늘어날 전망이다.",
                "올해 3분기 매출 기준 LG디스플레이와 삼성디스플레이의 글로벌 태블릿용 OLED 시장점유율은 각각 60%, 22%다.",
                "내년 3분기 점유율 전망치는 각각 49%, 39%로 양사의 격차가 10%p까지 좁혀진다."]
        expected = "옴디아의 태블릿용 OLED 전망이다. " + " ".join(rows[1:])
        self.assertEqual(q.material_detail_core(title, rows), expected)
        self.assertFalse(q.material_detail_core(title, rows[:2]))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, " ".join(rows))), telegram_core_fact=rows[1])))

    def test_income_tax_plan_keeps_rates_scope_and_legislative_status(self):
        title = "정부, 소득세 물가연동제 도입 추진"
        rows = [
            "정부가 제시한 예시안에서 세율 6%를 매기는 과표 상한은 1400만원에서 1500만원으로, 15%를 매기는 상한은 5000만원에서 5300만원으로 오른다.",
            "세율 35% 이상을 매기는 8800만원 초과 구간은 그대로다.",
            "정부는 2년 뒤에도 물가를 반영해 과표구간을 다시 조정하고, 이를 주기적으로 반복하는 방식으로 소득세 물가연동제를 구현하기로 했다.",
            "식대 비과세 한도는 2023년 월 20만원이 된 지 4년 만에 25만원으로 오른다.",
            "바뀐 기준은 2027년에 번 소득부터 적용된다.",
            "근로자는 2028년 초 연말정산에서, 자영업자는 2028년 5월 종합소득세 신고에서 줄어든 세금을 적용받는다.",
            "정부는 소득세법 개정안을 발의하고 후속 대책을 차례로 내놓을 계획이다.",
            "정부는 외식 물가가 9.1% 올랐다는 점을 반영했다.",
        ]
        core = q.material_detail_core(title, rows)
        for term in ("6%", "15%", "35%", "1400만원", "5300만원", "2027년", "2028년", "2년마다", "개정안을 발의할 계획"):
            self.assertIn(term, core)
        self.assertNotIn("9.1%", core)
        self.assertLessEqual(len(core), q.GAMEJOA_CORE_MAX_CHARS)
        self.assertFalse(q.material_detail_core(title, rows[:6] + rows[7:]))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, " ".join(rows))), telegram_core_fact=rows[-1])))

    def test_growth_fund_same_decision_not_new_eligibility_or_effect(self):
        title = "국민성장펀드, 우주항공·양자 지원 대상 확대"
        body = ("29일 금융위원회에 따르면 한국산업은행법 시행령 개정안이 국무회의에서 의결됐다. "
                "기존 12대 첨단전략산업에서 14대 첨단전략산업으로 확대한다. "
                "우주항공 분야의 항공기·발사체·위성, 양자컴퓨팅·양자통신·양자센싱과 소프트웨어가 포함된다. "
                "내년 1월 초 공포·시행될 예정이다.")
        a = dict(item((title, body)), published="2026-12-29T13:00+09:00")
        b = dict(a, source_title="국민성장펀드 지원, 우주항공·양자 추가",
                 source_body=body.replace("금융위원회", "금융위").replace("한국산업은행법", "산은법"))
        key = m.source_event_identity(a)
        self.assertIn(":growth_fund_sectors:", key)
        self.assertEqual(key, m.source_event_identity(b))
        self.assertEqual(key, m.source_event_identity(dict(b, published="2026-12-30T06:30+09:00")))
        self.assertEqual(key, m.source_event_identity(dict(b, published="2027-01-01T06:30+09:00")))
        for changed in (body.replace("1월", "2월"), body.replace("14대", "15대"),
                        body.replace("의결됐다", "논의 중이다"), body.replace("소프트웨어", "검토 항목")):
            self.assertNotEqual(key, m.source_event_identity(dict(a, source_body=changed)))

    def test_construction_award_retains_share_and_relative_completion_period(self):
        title = "알파건설, 4407억 규모 신축공사 수주"
        rows = ["알파건설은 4407억원 신축공사를 수주했다고 29일 공시했다.",
                "이는 지난해 매출액 대비 25.30%에 해당하며 계약 기간은 실착공일로부터 50개월이다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))

    def test_trade_deficit_core_preserves_actual_revision_consensus_and_driver(self):
        title = "美 11월 상품무역 적자 1627억달러…AI 설비 수입 급증"
        rows = ["미국 2026년 11월 상품수지 적자가 전월보다 8.7% 늘어난 1627억 달러를 기록했다.",
                "10월 적자는 애초 1495억 달러에서 1497억 달러로 조정했다.",
                "시장에서는 적자가 1464억 달러로 줄어든다고 예상했다.",
                "자본재 수입은 전월에 비해 5.2% 늘어난 1815억 달러로 역대 최대다.",
                "원자재 수입 감소가 전체 수입 증가를 제한했다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows[:4]))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, " ".join(rows))), telegram_core_fact=rows[-1])))

    def test_advocacy_and_multiyear_roundup_do_not_borrow_background_numbers(self):
        title = "게임산업, 전환기 맞아 정부 지원 필요"
        body = "국회 토론회에서 협회는 세액공제 확대를 제안했다. 과거 게임산업 매출은 13조원이었다."
        self.assertEqual(m.non_catalyst_context(title, body),
                         "industry_support_advocacy_not_adopted_policy_or_new_release")
        self.assertFalse(m.non_catalyst_context(title, body + " 정부는 지원 규모를 확정했다."))
        title = "알파건설, 정비사업 확대…2년간 1조원 수주"
        body = "지난해부터 올해까지 2년간 수주한 공사 금액을 집계했다."
        self.assertEqual(m.non_catalyst_context(title, body),
                         "multi_year_construction_order_roundup_not_new_disclosed_award")
        self.assertFalse(m.non_catalyst_context(title, body + " 이날 신규 계약을 체결했다."))

    def test_disclosed_supply_contract_keeps_revenue_share_and_period(self):
        rows = ["알파전자는 베타연구소와 9억원 공급계약을 체결했다고 29일 공시했다.",
                "이는 지난해 매출액 대비 14.64%로 계약 기간은 2030년 7월 29일까지다."]
        title = "알파전자, 9억원 장치 공급계약"
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, " ".join(rows))), telegram_core_fact=rows[0])))

    def test_growth_fund_scope_keeps_vote_sectors_and_planned_effect(self):
        title = "국민성장펀드, 우주항공·양자산업 지원 확대…시행령 개정"
        rows = ["지원 대상을 확대하는 시행령 개정안이 국무회의에서 의결됐다.",
                "우주항공 분야의 소재·부품·장비 생산기업과 응용서비스 기업이 포함된다.",
                "양자산업 분야의 소재·부품·장비와 시스템·소프트웨어 기업도 지원한다.",
                "이번 시행령 개정안은 내년 1월 초 공포·시행될 예정이다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))

    def test_unpriced_device_talks_and_payout_rehash_are_not_new_execution(self):
        title = "AI 기업, LG와 손잡나…기기 협력 논의"
        body = ("파트너십을 논의하지만 구체적으로 어느 계열사와 어떤 기기를 놓고 협의하는지 밝히지 않았다. "
                "구체적인 투자액은 공개하지 않았다. 과거 투자 라운드가 있었다.")
        self.assertEqual(m.non_catalyst_context(title, body),
                         "unpriced_device_collaboration_talks_with_background_funding")
        self.assertFalse(m.non_catalyst_context(title, body + " 이번에는 탑재 계약을 체결했다."))
        self.assertEqual(m.non_catalyst_context("배당 빗장 풀리나…주주환원 시동",
                         "하나증권에 따르면 금융당국은 전날 준비금 제도 개선방안을 발표했다."),
                         "broker_dividend_expectation_rehash_not_new_payout")
        self.assertFalse(m.non_catalyst_context("배당 빗장 풀리나…주주환원 시동",
                         "하나증권에 따르면 금융당국은 전날 준비금 제도 개선방안을 발표했다. 주당 500원 배당금을 의결했다."))

    def test_local_building_finish_rule_needs_material_market_contract(self):
        title = "알파시, 창고용 가설건축물 마감재료 규제 완화"
        body = "'알파시 건축 조례'를 개정해 강판 사용을 허용한다."
        self.assertEqual(m.non_catalyst_context(title, body),
                         "municipal_building_finish_rule_without_material_market_transmission")
        self.assertFalse(m.non_catalyst_context(title, body + " 신규 공급 계약 금액은 800억원이다."))

    def test_regional_production_release_retains_year_population_and_real_growth(self):
        title = "반도체 호황에 수도권 생산비중 53.3% 역대 최대"
        rows = [
            "국가데이터처가 29일 발표한 '2025년 지역소득(잠정)'에 따르면 작년 전국의 지역내총생산(명목)은 2천680조원으로 전년보다 4.4% 증가했다.",
            "인천까지 수도권이 1천429조원으로 전국의 53.3%를 차지했다.",
            "수도권 실질 성장률은 2.0%로 비수도권(0.2%)보다 1.8%p 높았다.",
        ]
        core = q.material_detail_core(title, rows)
        for token in ("2025년", "잠정", "명목", "2천680조원", "1천429조원", "53.3%", "실질", "0.2%"):
            self.assertIn(token, core)
        self.assertFalse(core.startswith("인천까지"))

    def test_supply_chain_entry_keeps_indirect_channel_and_no_sales_yet(self):
        title = "알파산업, 로봇업체 공급망 진입"
        rows = ["알파산업은 홈페이지 고객 명단에 베타로봇을 추가했다.",
                '알파산업 관계자는 "직접 공급하는 것은 아니고 1차 협력사를 통해 납품한다"고 설명했다.',
                '이 관계자는 "아직 로봇 매출은 발생하지 않았지만 내년부터 매출을 기대한다"고 설명했다.']
        core = q.material_detail_core(title, rows)
        self.assertEqual(core, " ".join(rows))
        self.assertFalse(q.source_core_fact_errors(dict(item((title, core)), telegram_core_fact=core)))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, core)), telegram_core_fact=rows[1])))

    def test_blockchain_sandbox_rewrites_share_only_the_same_stage_and_scope(self):
        first = ("금융당국, 내년부터 블록체인 활용 망분리 규제 특례 추진",
                 "29일 금융위원회는 망분리 규제 완화를 추진한다고 밝혔다. 내년 1월부터 블록체인 활용 혁신금융서비스 지정 절차를 추진한다. "
                 "서비스 혁신성과 대체 보안수단을 평가해 지정 여부를 결정한다. "
                 "스테이블코인 발행·이전·결제·송금 서비스는 특례 대상에서 제외한다. "
                 "고유식별정보와 개인신용정보는 블록체인에 직접 기록할 수 없다. "
                 "내부 업무망과 블록체인 네트워크의 직접 연결도 차단한다. "
                 "외부 연계는 보안통제된 전용 시스템을 통해서만 허용한다.")
        second = ("금융권 블록체인 망분리 규제 푼다…스테이블코인은 제외",
                  first[1].replace("내년", "새해").replace("금융위원회", "금융위"))
        now = dt.datetime.fromisoformat("2026-12-29T13:00+09:00")
        a, b = [dict(item(pair, link), published=now.isoformat(), korean_business_news=True)
                for pair, link in [(first, "https://www.newsis.com/view/fixture-one"),
                                   (second, "https://www.etnews.com/fixture-two")]]
        key = m.source_event_identity(a)
        self.assertIn(":financial_blockchain_sandbox:", key)
        self.assertEqual(key, m.source_event_identity(b))
        for previous, lane in (("preopen", "live"), ("live", "preopen"), ("live", "live")):
            with tempfile.TemporaryDirectory() as tmp, patch.object(tg, "SEEN_PATH", Path(tmp) / "seen.json"):
                with patch.dict(os.environ, RADAR_RUN_MODE=previous):
                    tg.record_seen_alerts([a], now)
                with patch.dict(os.environ, RADAR_RUN_MODE=lane):
                    fresh, repeated = tg.filter_alerts_for_run_mode([b], now, lane == "live")
                self.assertFalse(fresh)
                self.assertEqual(len(repeated), 1)
        for changed in (first[1].replace("1월", "2월"),
                        first[1].replace("대상에서 제외한다", "대상에 포함한다"),
                        first[1].replace("지정 절차를 추진한다", "지정을 완료했다")):
            self.assertNotEqual(key, m.source_event_identity(dict(a, source_body=changed)))
        core = q.primary_headline_measure_core(*first, a["published"])
        for detail in ("2027년 1월", "추진", "스테이블코인", "심사", "직접 기록", "직접 연결", "전용시스템"):
            self.assertIn(detail, core)
        self.assertFalse(q.source_core_fact_errors(dict(a, telegram_core_fact=core)))
        self.assertTrue(m.core_focus_aligned(first[0], core))
        with patch.dict(os.environ, RADAR_RUN_MODE="live"), patch.object(q.base, "kst_now", return_value=now):
            selected = q.compact_quality_final_alerts([dict(a), dict(b)], 7)
        self.assertEqual(len(selected), 1)
        self.assertIn("망분리", selected[0]["telegram_core_fact"])

    def test_us_close_wraps_share_session_and_observed_indices_not_publication_title(self):
        first = ("뉴욕증시, 반도체 규제 우려로 하락 마감",
                 "뉴욕증권거래소에서 15일(현지시간) 트레이더가 주가를 살피고 있다.\n"
                 "28일(현지시간) 뉴욕증시는 하락했다. S&P500지수는 11.96포인트(0.16%) 내린 7418.97, "
                 "나스닥지수는 96.52포인트(0.38%) 하락한 2만5090.63에 거래를 마쳤다.")
        second = ("[뉴욕증시] 칩 수출통제법에 소폭 하락…반도체 ETF 상승",
                  "28일(현지시간) 뉴욕증시가 하락했다. 나스닥은 96.52p(0.38%) 하락한 2만5090.63, "
                  "스탠더드앤드푸어스(S&P)500은 11.96p(0.16%) 내린 7418.97로 마감했다. "
                  "나스닥100은 78.88p(0.28%) 내린 2만7924.64로 마감했다.")
        now = dt.datetime.fromisoformat("2026-12-29T13:00+09:00")
        a, b = [dict(item(pair, link), published=now.isoformat())
                for pair, link in [(first, "https://news.example/close"), (second, "https://other.example/close")]]
        key = m.source_event_identity(a)
        self.assertIn(":us:equity_close:", key)
        self.assertEqual(key, m.source_event_identity(b))
        self.assertNotIn("nasdaq=7418.97", m.us_equity_close_identity(b))
        bare_percent = second[1].replace('(현지시간)', '(현지 시각)').replace('96.52p(0.38%)', '0.37%')
        self.assertEqual(key, m.source_event_identity(dict(b, source_body=bare_percent)))
        for changed in (second[1].replace("2만5090.63", "2만5200.12"), second[1].replace("28일", "29일")):
            self.assertNotEqual(key, m.source_event_identity(dict(b, source_body=changed)))
        self.assertNotEqual(key, m.source_event_identity(dict(b, source_title="뉴욕증시 선물 장중 상승")))
        self.assertNotEqual(key, m.source_event_identity(dict(b, source_title="뉴욕증시 마감 수치 정정")))
        with tempfile.TemporaryDirectory() as tmp, patch.object(tg, "SEEN_PATH", Path(tmp) / "seen.json"):
            with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
                tg.record_seen_alerts([a], now)
            fresh, repeated = tg.filter_alerts_for_run_mode([b], now, True)
            self.assertFalse(fresh)
            self.assertEqual(len(repeated), 1)
        yield_title = "뉴욕증시, 국채금리 상승에 하락 마감"
        yield_body = first[1] + " 미국 10년물 국채금리는 장중 5.105%까지 오른 뒤 5.06%로 내려왔다."
        core = q.primary_headline_measure_core(yield_title, yield_body, now.isoformat())
        for token in ("S&P500", "나스닥", "5.105%", "5.06%"):
            self.assertIn(token, core)
        self.assertFalse(q.compact_alert_block_errors(f"1) {yield_title}\n- 핵심: {core}\n- 출처: 원문"))

    def test_macro_release_keeps_actual_prior_revision_and_consensus(self):
        title = "11월 美 도매재고 0.2% 증가"
        rows = ["미국의 11월 도매재고가 전월보다 0.2% 늘어났다.",
                "상무부 인구조사국에 따르면 도매 재고액(속보치)은 1조280억 달러를 기록했다.",
                "증가율은 10월 1.1%(조정치)에서 둔화했다.",
                "시장 예상치 0.5%도 미달했다."]
        core = q.material_detail_core(title, rows)
        self.assertEqual(core, " ".join(rows))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, core)), telegram_core_fact=rows[0])))

    def test_anonymous_fx_outlook_and_program_intake_are_not_market_execution(self):
        self.assertEqual(m.non_catalyst_context("환율 내년 1200원대 안착 가능할까",
                         "금융권 등에 따르면 내년 연평균 환율은 1280~1400원으로 전망된다."),
                         "anonymous_fx_outlook_roundup_without_new_forecast_revision")
        self.assertFalse(m.non_catalyst_context("환율 전망 하향", "키움증권은 환율 전망치를 하향했다."))
        body = "중기부는 스마트서비스 지원사업을 개편하고 주관기관 모집을 공고한다."
        self.assertEqual(m.non_catalyst_context("스마트서비스 사업 100개사 지원", body),
                         "support_program_operator_intake_without_awarded_market_contract")
        self.assertFalse(m.non_catalyst_context("스마트서비스 공급 계약 체결", body))

    def test_existing_fund_strategy_promotion_is_not_a_new_flow(self):
        title = "미래에셋운용, 미국 배당주에 커버드콜 더해 월 2회 현금흐름 추구"
        body = ("미국 배당주 ETF가 투자 대안으로 주목받고 있다. "
                "기존 ETF 순자산은 4조6000억원이며 연 10% 분배를 목표로 한다.")
        self.assertEqual(m.assess(title, body)["reason"],
                         "existing_fund_income_strategy_promotion_without_new_market_change")
        for changed in ("미국 배당주 ETF 순유입 급증", "커버드콜 ETF 분배금 삭감",
                        "미국 배당주 ETF 보수 인하", "국내 최초 배당주 ETF 승인",
                        "'순자산 30조' 커버드콜 ETF 시장 확대"):
            self.assertFalse(m.non_catalyst_context(changed, body))
        self.assertFalse(m.non_catalyst_context("'순자산 30조' 커버드콜 ETF 시장 확대",
                         "월 현금흐름을 추구하는 ETF 시장의 순자산은 연초보다 14조원 증가했다."))

    def test_drug_supply_summary_keeps_conditional_maximum_and_separate_royalties(self):
        title = "지엘팜텍, 안구건조증 신약 태국 공급 계약"
        rows = [
            "지엘팜텍은 신약 레코듀의 태국 독점 실시권 및 공급 계약을 체결했다.",
            "계약 규모는 계약금과 마일스톤을 포함해 최대 1250만달러다.",
            "지엘팜텍은 계약금 25만달러와 품목허가 취득에 따른 기술료 25만달러를 수령한다.",
            "이후 매출 목표를 달성하면 추가 마일스톤을 받는다.",
            "현지 순매출액에 연동해 10% 이상의 로열티와 공급 대금을 별도로 받는다.",
        ]
        expected = " ".join(rows)
        self.assertEqual(q.material_detail_core(title, rows), expected)
        self.assertFalse(q.material_detail_core(title, rows[:2]))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, expected)), telegram_core_fact=rows[0])))
        changed = [r.replace("1250만", "1500만").replace("25만", "30만") for r in rows]
        self.assertEqual(q.material_detail_core(title, changed), " ".join(changed))

    def test_cash_balance_summary_uses_issuer_period_not_other_biotech_financing(self):
        title = "유바이오로직스, 석 달 만에 현금 늘려 1000억원 넘겼다"
        rows = [
            "유바이오로직스의 9월 말 연결 기준 현금 및 단기금융상품은 총 1052억원이다.",
            "지난해 말 745억원 대비 41.2% 증가했다.",
            "6월 말 664억원과 비교하면 3개월 만에 58.6% 늘었다.",
            "올해 3분기 영업활동현금흐름은 411억원의 순유입을 기록했다.",
            "같은 분기 매출액과 영업이익은 각각 496억원과 219억원이다.",
            "9월 말 기준 금융 차입금 잔액은 없다.",
        ]
        other = "다른 바이오기업들은 전환사채 발행으로 운영자금을 마련한다."
        self.assertEqual(q.material_detail_core(title, [other, *rows]), " ".join(rows))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, other + " " + " ".join(rows))),
                                                     telegram_core_fact=other)))

    setUp = LiveQuality.setUp
    assert_one_release = LiveQuality.assert_one_release
    check_delivery_proofs = LiveQuality.check_delivery_proofs
    def test_military_list_korean_name_and_agency_alias_preserve_identity(self):
        first = ("미국 국방부, CXMT 중국 군사기업 명단서 제외",
                 "미국 국방부는 28일 CXMT를 1260H 중국 군사기업 명단에서 제외한다고 밝혔다.")
        second = ("美, 中 창신메모리 제재 일부 풀어…D램 업계 긴장",
                  "재지정 가능 단서 달아\n美 전쟁부가 명단을 변경했다. 정부는 28일 중국 창신메모리테크놀로지(CXMT)를 1260H 명단에서 삭제한다고 밝혔다. "
                  "다만 전쟁부는 추가 사유가 있으면 CXMT를 다시 지정할 수 있다는 단서를 달았다. "
                  "CXMT의 조달 제한은 다른 조항에 따라 내년 12월 23일부터 시행된다. "
                  "상무부의 거래 금지 명단도 별도로 존재한다.")
        a = dict(item(first), published="2026-12-29T09:00+09:00")
        b = dict(item(second, "https://other.example/rewrite"), published=a["published"])
        self.assertTrue(m.source_event_identity(a))
        self.assertEqual(m.source_event_identity(a), m.source_event_identity(b))
        core = q.primary_headline_measure_core(second[0], second[1], b["published"])
        for fact in ("1260H", "다시 지정", "다른 조항", "12월 23일"):
            self.assertIn(fact, core)
        self.assertNotIn("단서 달아", core)
        other = dict(b, source_body=second[1].replace("1260H", "BIS Entity List"))
        self.assertNotEqual(m.source_event_identity(b), m.source_event_identity(other))

    def test_signature_withheld_is_not_a_veto(self):
        title = "트럼프, 반도체 수출통제법 서명 않겠다"
        rows = ["트럼프 대통령은 수출통제법에 서명하지 않겠다고 밝혔다.",
                "다만 거부권은 행사하지 않아 법안이 자동 발효되도록 두겠다고 시사했다.",
                "서명하지 않더라도 거부권을 행사하지 않으면 법률로 성립하며 시한은 내년 1월 1일까지다."]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
        self.assertFalse(q.material_detail_core(title, rows[:1]))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, " ".join(rows))),
                                                     telegram_core_fact=rows[0])))

    def test_fx_opening_uses_the_observed_time_not_late_publication(self):
        a = dict(item(("달러·원 환율 상승 출발", "29일 오전 9시 8분 서울 외환시장에서 환율은 1337.5원에 거래됐다.")),
                 published="2026-12-29T12:00+09:00")
        for lane in ("live", "preopen"):
            with patch.dict(os.environ, RADAR_RUN_MODE=lane):
                self.assertTrue(q.is_stale_intraday_market_report(a, dt.datetime.fromisoformat("2026-12-29T12:20+09:00")))
                self.assertFalse(q.is_stale_intraday_market_report(a, dt.datetime.fromisoformat("2026-12-29T09:20+09:00")))
                self.assertFalse(q.is_stale_intraday_market_report(dict(a, source_title="환율 1337원 마감"),
                                                                 dt.datetime.fromisoformat("2026-12-29T12:20+09:00")))

    def test_fx_conversion_replaces_existing_korean_translation_once(self):
        conversion = {"amounts": [{"original": "100달러", "krw_text": "14만원", "krw_value": 140000}]}
        for annotation in ("(한화 약 13만원)", "(원화 약 13만원)", "(약 13만원)", "(13만원)"):
            self.assertEqual(q.apply_krw_conversions("100달러" + annotation + "를 확보했다.", conversion),
                             "100달러(약 14만원)를 확보했다.")
        self.assertIn("(조건부)", q.apply_krw_conversions("100달러(조건부)를 확보했다.", conversion))

    def test_repeated_foreign_amounts_are_annotated_without_substring_or_repeat_corruption(self):
        conversion = {"amounts": [{"original": "25만달러", "krw_text": "3억5000만원", "krw_value": 350000000}]}
        core = "계약금 25만달러와 허가 조건부 25만달러를 받는다. 최대액은 125만달러다."
        result = q.apply_krw_conversions(core, conversion)
        self.assertEqual(result.count("25만달러(약 3억5000만원)"), 2)
        self.assertIn("최대액은 125만달러다.", result)
        self.assertEqual(q.apply_krw_conversions(result, conversion), result)
        missing = {"amounts": [{"original": "25만달러", "krw_value": None}]}
        unknown = q.apply_krw_conversions(core, missing)
        self.assertEqual(unknown.count("(원화 환산 확인 불가)"), 2)
        self.assertEqual(q.apply_krw_conversions(unknown, missing), unknown)

    def test_household_tax_debate_and_old_sector_survey_are_not_current_decisions(self):
        debate = "정책위의장은 소득세 물가연동제 도입을 검토할 필요가 있다고 말했다."
        self.assertEqual(m.non_catalyst_context("소득세 물가연동제 도입 검토해야", debate),
                         "household_tax_debate_without_new_legislative_action")
        self.assertFalse(m.non_catalyst_context("소득세 물가연동 법안 발의", debate))
        survey = "자본시장연구원 연구위원은 해외사업 현황 및 발전방향 보고서에서 낮은 자본효율성을 지적했다."
        self.assertEqual(m.non_catalyst_context("국내증권사 작년 해외서 역대급 순익", survey),
                         "historical_broker_survey_not_current_earnings_revision")
        self.assertFalse(m.non_catalyst_context("국내증권사 분기 실적 전망 상향", survey))

    def test_disclosure_rules_keep_effective_date_scope_and_frequency(self):
        title = "기업공시서식 개정…임원 보수 공시 연 1회"
        rows = [
            "금감원은 임원 보수 공시를 연 1회로 조정하도록 기업공시서식을 개정한다고 밝혔다.",
            "내년 1월 1일 이후 제출되는 사업보고서부터 적용한다.",
            "기존 반기보고서까지 연 2회 공시했으나 사업보고서 연 1회로 바꿨다.",
            "공시 대상에서 감사와 독립이사를 제외하고 사내이사는 포함한다.",
        ]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))

    def test_annual_governance_survey_and_new_year_aspirations_need_fresh_actions(self):
        cases = [
            ("지주회사 총수 지분율 28.8%…상승 폭 최대",
             "공정위가 2026년 지주회사 소유·출자 현황 및 수익구조 분석을 발표했다. 총수일가의 지배력을 살펴볼 필요가 있다고 밝혔다.",
             "annual_ownership_survey_without_new_enforcement_or_capital_action"),
            ("지주사 밖 계열사 85개 증가",
             "공정거래위원회의 지주회사 소유·출자 현황 및 수익 구조 분석 결과다. 지난해 상표권 수익이 1조원으로 늘었다.",
             "annual_ownership_survey_without_new_enforcement_or_capital_action"),
            ("회장, 수출 성과 기술·사람에 재투자 [신년사]",
             "회장은 신년사에서 기술과 사람에 대한 투자를 늘리겠다고 밝혔다. 지난해 수출은 1조달러였다.",
             "new_year_aspiration_without_committed_market_change"),
        ]
        for title, body, reason in cases:
            self.assertEqual(m.assess(title, body)["reason"], reason)
        self.assertFalse(m.non_catalyst_context("지주회사에 과징금 부과", cases[0][1]))
        self.assertFalse(m.non_catalyst_context(cases[2][0],
                         "회사는 신규 생산시설 투자금 2조원을 확정했다고 발표했다."))

    def test_disclosed_merger_terms_are_not_blocked_as_risk_recap(self):
        title = "C.H.로빈슨, RXO 58억달러 인수 합의 후 주식 희석 우려"
        body = "기업가치 58억달러의 RXO를 현금·주식으로 인수하기로 합의하면서 희석 우려가 커졌다."
        self.assertFalse(m.non_catalyst_context(title, body))

    def test_distress_policy_and_buyback_summaries_preserve_material_limits(self):
        cases = [
            ("항공부품사, 현금 확보·CB 대응 과제",
             ["이에 현금성자산은 연초 258억원에서 9월 말 17억원으로 급감했다.",
              "외부 투자자가 보유한 CB는 액면 기준 615억원이 남아 있다.",
              "두 CB는 올해 9월부터 3개월마다 연 5.5% 수익률로 조기상환청구권 행사가 가능하다.",
              "만기도 내년 9~10월에 도래한다."]),
            ("보험사 사업비 직접규제…준비금 39조 축소",
             ["이에 금융위는 올해 말 결산부터 준비금을 계산할 때 음수인 보험부채를 0원으로 간주한다.",
              "올해 9월 말 기준 개편안을 적용하면 준비금은 약 39조원 줄어든다.",
              "금융위는 내년 1월부터 분급제를 시행하고 보험업법 개정을 추진한다.",
              "이번 개선으로 모든 보험사가 배당을 재개할 수 있는 것은 아니다."]),
            ("농기계 업체 회생 신청…정부 금융 지원",
             ["대동은 18일 서울회생법원에 회생절차 개시를 신청했다.",
              "정부는 내년도 농기계 융자금 3890억원을 신속히 집행할 계획이다.",
              "3890억원은 업계 전체를 대상으로 한 두 사업의 융자 규모다.",
              "정부는 대동 관련 업체의 별도 배정액이나 우대 조건을 밝히지 않았다."]),
            ("삐아, 20억 규모 자사주 취득 신탁계약",
             ["삐아는 소각 목적으로 20억원 자사주 취득 신탁계약을 체결했다고 29일 공시했다.",
              "계약 기간은 내년 6월 28일까지다."]),
        ]
        for title, rows in cases:
            with self.subTest(title=title):
                expected = " ".join(rows).removeprefix("이에 ")
                self.assertEqual(q.material_detail_core(title, rows), expected)
                a = dict(item((title, " ".join(rows))), telegram_core_fact=rows[0])
                self.assertIn("headline_primary_amount_period_or_population_mismatch",
                              q.source_core_fact_errors(a))
        title, rows = cases[0]
        self.assertEqual(q.material_detail_core(title, [
            "보유 현금이 급감한 가운데 615억원 규모 CB의 조기상환청구 시기가 겹쳤다.",
            *rows,
        ]), " ".join(rows).removeprefix("이에 "))
        overview = "아스트가 워크아웃을 졸업하고 3조원대 수주잔액을 앞세워 경영 정상화에 나섰다."
        expected = overview + " " + " ".join(rows).removeprefix("이에 ")
        title = "아스트, 수주잔액 3조…현금 확보·CB 대응 과제"
        self.assertEqual(q.material_detail_core(title, [overview, *rows]), expected)
        block = f"1) {title}\n- 핵심: {expected}\n- 출처: <a href=\"https://news.example/risk\">원문 뉴스보기</a>"
        self.assertFalse(q.compact_alert_block_errors(block))

    def test_household_benefits_and_administration_recap_are_not_market_news(self):
        cases = [
            ("전주시, 내년 농식품바우처 25% 인상",
             "전주시는 취약계층 가구의 지원금을 25% 올린다. 사용처는 GS25와 CU다.",
             "local_household_benefits_without_market_scope"),
            ("집값 25%만 내세요…나머지 돈은 어떻게",
             "민선 경기도의 지난 6개월을 되짚어 본다. 지난달 공급한 지분적립형 주택의 지분을 20년에 걸쳐 취득한다.",
             "local_administration_retrospective_not_new_policy"),
        ]
        for title, body, reason in cases:
            self.assertEqual(m.assess(title, body)["reason"], reason)
        self.assertFalse(m.non_catalyst_context("정부, 전국 소비바우처 10조원 예산 확정", cases[0][1]))
        self.assertFalse(m.non_catalyst_context("경기도, 반도체 공장 착공", cases[1][1]))

    def test_unpriced_private_round_is_not_listed_manager_financing(self):
        title = "공간데이터 기업, 증권사 운용 조합서 시리즈A 투자 유치"
        body = ("공간데이터 기업은 증권사가 운용하는 투자조합에서 시리즈A 투자를 유치했다. "
                "회사는 내년 매출 200억원을 목표로 해외 촬영에 투자를 집중할 방침이다.")
        self.assertEqual(m.assess(title, body)["reason"],
                         "unpriced_fund_portfolio_round_without_public_market_terms")
        self.assertFalse(m.non_catalyst_context(title, body + " 이번 라운드에서는 300억원 투자를 유치했다."))
        self.assertFalse(m.non_catalyst_context(title, body + " 투자금은 300억원이다."))
        self.assertFalse(m.non_catalyst_context(title, "코스닥 상장기업이 주체다. " + body))
        self.assertFalse(m.non_catalyst_context("기업, 공간데이터 공급 계약 체결", body))

    def test_long_run_regional_correlations_are_not_new_employment_releases(self):
        title = "수출 늘어도 일자리는 제자리…서비스 산업 비중 낮아"
        body = ("연구보고서는 22개국 257개 지역의 약 10년간 수출과 고용 추이를 분석했다. "
                "수출 증가율이 2%p 높은 지역의 일자리 증가율도 0.8%p 높았다. "
                "고용률과 경제활동참가율 상승 폭도 각각 0.3%p 높았다. "
                "지난달 반도체 수출액은 역대 최대였다.")
        self.assertEqual(m.assess(title, body)["reason"],
                         "regional_long_run_correlation_not_current_macro_release")
        self.assertFalse(m.non_catalyst_context("미국 고용보고서 발표, 일자리 20만개 증가", body))
        self.assertFalse(m.non_catalyst_context("OECD, 한국 성장률 전망 하향", body))

    def test_deal_risk_recap_requires_a_new_action_or_observed_market_reaction(self):
        title = "에너지기업, 우라늄업체 전액 주식 인수에 지분 희석 우려 부각"
        body = ("우라늄업체를 전액 주식 교환 방식으로 100% 인수하기로 하면서 지분 희석 우려가 커졌다. "
                "승인과 종결 조건 충족, 자금 조달 부담이 남아 있어 매도세가 나타나고 있다.")
        self.assertEqual(m.assess(title, body)["reason"],
                         "deal_risk_recap_without_new_terms_or_measured_reaction")
        for update in (
            " 회사는 28일 확정 계약을 체결했다고 발표했다.",
            " 회사는 계약 조건을 수정했다고 공시했다.",
            " 주가는 전일 대비 12% 하락했다.",
            " 당국은 28일 인수를 승인했다.",
        ):
            self.assertFalse(m.non_catalyst_context(title, body + update))

    def test_stacked_memory_prototype_is_not_commercial_mass_production(self):
        title = "반도체 기업, 3D 적층 메모리 상용화 개발 속도"
        rows = [
            "SK하이닉스는 최근 3D 적층 D램의 명칭을 sHBM으로 정했다.",
            "이 회사는 내년 시제품 출시를 목표로 성능 검증 장비를 설치하고 있다.",
            "삼성전자는 제품명을 zHBM, 마이크론은 vHBM으로 정했다.",
            "상용화 시점은 2030년 전후로 예상된다.",
        ]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))
        self.assertFalse(q.material_detail_core(title, rows[:-1]))

    def test_entertainment_release_cannot_reuse_background_investment(self):
        title = "아이돌, 일본 게임 프로젝트와 신곡 합작"
        body = ("그룹 아이돌이 신곡과 뮤직비디오를 제작한다. 팬들이 댄스 협업을 반겼다. "
                "소속사는 최근 게임업체에서 52억원 투자를 유치했다.")
        reason = "entertainment_release_with_background_financing"
        self.assertEqual(m.nonmarket_entertainment_reason(title, body), reason)
        self.assertNotEqual(m.assess(title, body)["disposition"], "keep")
        self.assertFalse(m.nonmarket_entertainment_reason(
            "소속사, 게임업체에서 52억원 전략적 투자 유치", body))
        self.assertFalse(m.nonmarket_entertainment_reason(
            "소속사, 새 앨범 호조에 분기 영업이익 30% 증가", body))

    def test_local_consumer_grants_and_product_history_are_not_stock_catalysts(self):
        cases = [
            ("신안군, 전기차 14대 추가 지원",
             "신안군은 군비 1억원을 편성해 군민 전기자동차 구매 보조금을 지원한다.",
             "local_household_ev_grant_not_market_policy_change"),
            ("생수 브랜드, 28년간 지켜온 시장 왕좌",
             "출시 첫해 매출은 88억원이었다. 2021년 연 매출은 3000억원을 기록했다.",
             "brand_history_not_current_issuer_results"),
            ("국산 건강기능식품 원료 누적 44건 인정",
             "농식품부는 원료 개발을 지원했다. 누적 성과로 한 기업의 과거 매출이 70억원이었다.",
             "cumulative_public_program_approvals_not_new_issuer_catalyst"),
            ("침대회사, 호텔 객실에 매트리스 공급",
             "호텔 객실에 매트리스를 공급했다. 5년간 호텔 시장을 공략해 왔다.",
             "ordinary_hospitality_supply_without_material_contract_terms"),
        ]
        for title, body, reason in cases:
            self.assertEqual(m.non_catalyst_context(title, body), reason)
        self.assertFalse(m.non_catalyst_context("전국 전기차 보조금 기준 변경", cases[0][1]))
        self.assertFalse(m.non_catalyst_context(cases[3][0], cases[3][1] + " 계약 금액은 100억원이다."))
        self.assertFalse(m.non_catalyst_context("생수 업체, 분기 영업이익 50% 증가", cases[1][1]))
        rewritten = "공공기관 기능개혁에 따라 경비와 시설관리 자회사를 통합한다."
        self.assertTrue(m.non_catalyst_context("조폐공사 자회사 합병계약 체결", rewritten))

    def test_intraday_snapshot_expires_by_observation_not_headline_wording(self):
        title = "[속보] 코스피 1%대 상승"
        body = ("26일 한국거래소에 따르면 오전 9시10분 현재 코스피는 전 거래일 대비 "
                "55.57포인트(1.08%) 상승한 5194.66에 거래되고 있다.")
        a = item((title, body))
        with patch.dict(os.environ, RADAR_RUN_MODE="live"):
            self.assertFalse(q.is_stale_intraday_market_report(a, NOW.replace(hour=9, minute=30)))
            self.assertTrue(q.is_stale_intraday_market_report(a, NOW.replace(hour=11, minute=15)))
        a["source_title"] = "코스피 마감"
        a["source_body"] = body.replace("오전 9시10분 현재 ", "").replace("거래되고 있다", "거래를 마쳤다")
        self.assertFalse(q.is_stale_intraday_market_report(a, NOW.replace(hour=17)))

    def test_ai_funding_comparison_keeps_raised_cash_and_dated_equity_risk(self):
        title = "앤트로픽 주가 공모가 2배…오픈AI 투자 유치 난항"
        rows = [
            "오픈AI는 최대 200억달러를 모으려 하고 있지만 투자자가 난색을 보였다.",
            "오픈AI는 110억달러를 확보했지만 나머지 조달에 어려움을 겪었다.",
            "지난 24일에는 공모가보다 89% 높은 157달러로 종가 기준 최고치를 찍었다.",
            "다음달 5일에는 주식 최대 3억주가 시장에 나올 수 있다.",
        ]
        expected = rows[:2] + ["앤트로픽은 " + rows[2].replace("24일에는", "24일"), rows[3]]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(expected))

    def test_designation_without_section_number_or_agency_in_heading(self):
        first = ("미 국방부, CXMT 중국 군사기업 명단 제외",
                 "미국 국방부는 25일 CXMT를 1260H조 중국 군사기업 명단에서 제외했다.")
        alternate = ("美, 中 CXMT 블랙리스트서 제외…삼성·SK 추격 속도",
                     "미국 국방부는 현지시간 25일 연방관보 공고를 통해 중국 D램 제조사 CXMT를 중국 군사기업 명단에서 제외했다고 밝혔다.")
        key = self.assert_one_release(first, alternate, "military_list_action")
        for body in (
            alternate[1].replace("미국 국방부", "미국 상무부").replace("중국 군사기업", "BIS 수출통제"),
            alternate[1].replace("제외했다고 밝혔다", "제외를 검토하고 있다"),
            alternate[1].replace("25일", "26일"),
            alternate[1].replace("CXMT를", "SK를"),
        ):
            self.assertNotEqual(key, m.source_event_identity(item((alternate[0], body))))

    def test_public_administration_and_support_promotion_are_not_stock_catalysts(self):
        cases = [
            ("공사 자회사 합병 통합법인 출범",
             "공사가 경비와 시설관리 자회사를 합병한다. 공사는 두 회사의 지분 100%를 보유한다.",
             "public_agency_internal_support_reorganisation_not_equity_event"),
            ("AI 스타트업 글로벌 시장 진출 성과",
             "창업 지원 프로그램은 데모데이와 비즈니스 미팅을 진행했다. 투자 검토와 협력 가능성을 논의했다.",
             "startup_support_promotion_without_committed_funding"),
            ("AI발 고용 명암…신입 좁은문",
             "교수의 논문과 기업 인터뷰가 채용 변화를 설명했다.",
             "workplace_ai_feature_without_new_market_catalyst"),
            ("크리에이터 산업 매출 첫 6조 돌파",
             "산업 실태조사 결과 지난해 산업 전체 매출액은 6조원이다.",
             "retrospective_sector_structure_survey_not_current_market_catalyst"),
        ]
        for title, body, reason in cases:
            self.assertEqual(m.non_catalyst_context(title, body), reason)
        self.assertFalse(m.non_catalyst_context(cases[0][0], cases[0][1] + " 코스피 상장사와 통합한다."))
        self.assertFalse(m.non_catalyst_context(cases[1][0], cases[1][1] + " 100억원 투자를 유치했다."))
        self.assertFalse(m.non_catalyst_context("미국 비농업 고용보고서 발표", cases[2][1]))
        self.assertFalse(m.non_catalyst_context("반도체 실적 전망 상향", cases[3][1]))

    def test_ipo_summary_keeps_count_scope_and_capital_not_only_delays(self):
        title = "올해 코스닥 신규 상장 12년만 최저"
        rows = [
            "한국거래소에 따르면 올해 코스닥 신규 상장 기업(스팩 제외)은 65개사로 지난해 84개보다 줄었다.",
            "올해 상장을 추진한 16개사가 시장 변동성 때문에 상장을 연기한 영향이다.",
            "공모 금액은 지난해 2조3천억원에서 올해 2조원으로 감소했다.",
        ]
        self.assertEqual(q.material_detail_core(title, rows), " ".join(rows))

    def test_designation_is_one_event_across_lanes_but_not_new_action(self):
        title = "美국방부, CXMT 中군사기업 명단서 제외"
        body = "미국 국방부는 25일 CXMT를 국방수권법 1260H조 중국 군사기업 명단에서 삭제한다고 밝혔다."
        alternate = ("미 국방부, CXMT 블랙리스트서 제외",
                     "25일 미국 국방부는 1260H조 군사기업 명단에서 CXMT를 삭제했다.")
        key = self.assert_one_release((title, body), alternate, "military_list_action")
        for other in (
            item((title.replace("제외", "재지정"), body.replace("삭제", "재지정"))),
            item((title, body.replace("25일", "26일"))),
            item((title.replace("CXMT", "SMIC"), body.replace("CXMT", "SMIC"))),
            item((title, body.replace("1260H", "BIS Entity List"))),
            item((title + " 검토", body.replace("삭제한다고 밝혔다", "삭제를 검토하고 있다"))),
            dict(item((title, body)), body_verified=False),
        ):
            self.assertNotEqual(key, m.source_event_identity(other))

    def test_live_ticker_widgets_and_rewritten_heading_do_not_create_new_index_news(self):
        title = "코스피·코스닥 1%대 상승"
        body = ("[개장시황]\n코스피와 코스닥은 1%대 오름세를 보인다. "
                "26일 오전 9시24분 현재 코스피는 전 거래일 대비 56.74포인트(1.10%) 오른 5195.83을 나타내고 있다. "
                "한국거래소에서 기관은 999억원을 순매도했다. "
                "삼성전자(181,400원 ▲2,700 +1.51%)가 상승 중이다. "
                "코스닥은 전 거래일 대비 8.23포인트(1.12%) 오른 745.93을 나타내고 있다.")
        alternative = body.replace("181,400원 ▲2,700 +1.51%", "179,800원 ▲1,100 +0.62%")
        key = self.assert_one_release((title, body), ("미장 약세에도 삼전닉스 껑충", alternative), "krx_index_print")
        self.assertEqual(m.source_reported_body(body), m.source_reported_body(alternative))
        self.assertNotEqual(m.verified_source_body_digest(item((title, body))),
                            m.verified_source_body_digest(item((title, alternative))))
        for changed in (body.replace("9시24분", "10시24분"), body.replace("5195.83", "5200.83")):
            self.assertNotEqual(m.source_event_identity(item((title, changed))), key)
        self.assertNotIn("181,400", q.primary_headline_measure_core(title, body, DAY))
        proofs = [p for p in m.verified_event_aliases() if p["message_id"] in (6365, 6366)]
        self.assertEqual(len(proofs), 2)
        self.check_delivery_proofs(proofs, "2026-12-29T10:12:00+09:00")

    def test_completed_equipment_delivery_is_not_an_old_contract(self):
        title = "자비스, 34억원 배터리 검사장비 출하"
        current = "자비스는 지난 9월 공시한 34억원 계약에 따라 검사장비를 출하했다고 26일 밝혔다."
        share = "이 계약은 전년 연결 매출액의 12.19%에 해당한다."
        body = current + " " + share + " 10월에는 배터리 검사장비 3대 공급 계약을 맺었다."
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), current + " " + share)

    def test_quarterly_target_gap_beats_past_annualised_revenue(self):
        title = "4분기 매출 목표 밑도는 오픈AI…광고 확대 검토"
        gap = "오픈AI가 올 4분기 자체 매출 목표를 밑돌고 있는 것으로 나타났다."
        response = "성장 둔화에 광고 사업을 확대하고 자체 칩 판매까지 검토하고 있다."
        history = "여름 연환산 매출은 500억달러를 기록했다."
        self.assertEqual(q.primary_headline_measure_core(title, gap + " " + response + " " + history, DAY),
                         gap + " " + response)

    def test_promotional_venue_deployment_is_not_a_quantified_rollout(self):
        title = "알파AI, 신협 웰니스 로봇 공급"
        body = "알파AI는 신협 영업점에 방문 고객용 웰니스 로봇을 공급했다. 다른 영업점에도 보급을 확대할 계획이다."
        self.assertEqual(m.non_catalyst_context(title, body), "single_venue_service_robot_without_material_contract_terms")
        self.assertFalse(m.non_catalyst_context(title, body + " 계약 금액은 100억원이다."))
        self.assertFalse(m.non_catalyst_context(title, body + " 전국 영업점 공급 계약을 확정했다."))
        self.assertEqual(m.non_catalyst_context("올해 4500만명 찾은 의류 매장", "패션 매장 방문객이 늘었다."),
                         "retail_footfall_promotion_without_issuer_materiality")
        self.assertFalse(m.non_catalyst_context("올해 4500만명 찾은 의류 매장", "패션 회사 연결 매출은 4000억원이다."))

    def test_master_contract_retains_partners_scope_and_negotiation_right(self):
        title = "엘앤케이바이오, 드퓨신테스와 아태 마스터 계약"
        rows = ["엘앤케이바이오는 드퓨 신테스(DePuy Synthes)와 아태지역 마스터 계약(Master Agreement)을 체결했다.",
                "이번 계약은 제품군 공급을 기반으로 말레이시아 등 4개국을 거점으로 한다.",
                "신제품 출시에 대해서는 우선 공급 협의권을 부여하는 조항이 포함됐다."]
        core = q.material_detail_core(title, rows)
        self.assertIn("엘앤케이바이오", core)
        self.assertIn("드퓨 신테스", core)
        self.assertIn("4개국", core)
        self.assertIn("우선 공급 협의권", core)
        self.assertNotIn("Master Agreement", core)

    def test_shipping_risk_keeps_no_disruption_advisory_deadline_and_route(self):
        title = '美 쿠바 공습에 車·해운 "당장 차질 없어"…확전 땐 물류 영향권'
        rows = [
            "운항 차질은 확인되지 않았지만 충돌이 확대되면 완성차와 부품 운송을 비롯한 해상 물류 전반이 흔들릴 수 있다는 관측이 나온다.",
            "외신에 따르면 해상보안업체 EOS 리스크 그룹은 플로리다 해협 4개 구역을 내년 1월 4일까지 위험 수역으로 지정했다.",
            "아직 봉쇄로 이어지지는 않았으나, 긴장이 지속되면 항로 조정과 해상 보험료 인상이 뒤따를 것이라는 우려도 있다.",
            "HMM이 운영하는 부산~미국 휴스턴·모빌 노선도 파나마 운하를 거쳐 쿠바 인근 해역을 지나는 만큼, 긴장이 길어지면 영향을 받을 수 있다.",
        ]
        side_fact = "물류 차질 외에 시장 수요의 위축도 변수다."
        expected = " ".join(rows)
        body = expected + " " + side_fact
        self.assertEqual(q.primary_headline_measure_core(title, body, DAY), expected)
        self.assertTrue(q.core_sentence_is_complete(expected))
        self.assertIn("headline_primary_amount_period_or_population_mismatch",
                      q.source_core_fact_errors(dict(item((title, body)), telegram_core_fact=side_fact)))
        self.assertNotIn("봉쇄했다", expected)
        self.assertFalse(q.material_detail_core(title, [rows[0], rows[2], rows[3]]))

    def test_retail_receipt_upgrade_never_creates_unsent_history(self):
        proofs = [p for p in m.verified_event_aliases() if p["message_id"] == 6427]
        self.assertEqual(len(proofs), 2)
        self.assertEqual(len({p["source_event_identity"] for p in proofs}), 1)
        self.check_delivery_proofs(proofs, "2026-12-30T11:26:43+09:00")
        state = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(state)
        self.assertFalse(state["seen"])

    def test_designation_receipt_upgrade_never_creates_unsent_history(self):
        proofs = [p for p in m.verified_event_aliases() if p["message_id"] in (6356, 6361)
                  and ":military_list_action:" in p["source_event_identity"]]
        self.assertEqual(len(proofs), 2)
        self.assertEqual(len({p["source_event_identity"] for p in proofs}), 1)
        self.check_delivery_proofs(proofs, "2026-12-29T08:21:40+09:00")
        state = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(state)
        self.assertFalse(state["seen"])

    def test_session_and_sandbox_receipt_upgrade_requires_existing_sent_body(self):
        proofs = [p for p in m.verified_event_aliases()
                  if (p["message_id"] in (6356, 6374)
                      and re.search(r":(?:us:equity_close|financial_blockchain_sandbox):", p["source_event_identity"]))]
        self.assertEqual(len(proofs), 4)
        self.check_delivery_proofs(proofs, "2026-12-29T13:08:10+09:00")
        state = {"seen": {}}
        tg.migrate_seen_verified_event_aliases(state)
        self.assertFalse(state["seen"])

    def test_preview_subbrand_and_broker_recaps_are_not_new_catalysts(self):
        pairs = [
            ("[마켓뷰] 쿠바 공습 속 코스피 하락 출발 전망", "간밤 재료를 반영해 하락 출발할 전망이다."),
            ("LF 헤지스 서브라인 매출 2.2배 증가",
             "패션 브랜드의 서브라인 의류 매출은 전년보다 늘었다."),
            ('하나증권 "보험사 배당 재개 기대감…한화생명 주목"',
             "금융당국이 전날 발표한 준비금 완화로 보험사들의 배당 기대가 높아졌다."),
        ]
        for title, body in pairs:
            self.assertTrue(m.non_catalyst_context(title, body))
            self.assertEqual(m.assess(title, body)["disposition"], "exclude")
        self.assertFalse(m.non_catalyst_context("[마켓뷰] 긴급 금리 결정 발표", "기준금리를 낮췄다."))
        self.assertFalse(m.non_catalyst_context(
            "LF 분기 영업이익 40% 증가", "의류 서브라인 성장으로 회사 분기 영업이익은 500억원이다."))
        title = "하나증권 포스코인터 가스전 인수 평가…매수 유지"
        body = ("하나증권은 투자의견 매수와 목표주가 8만원을 유지했다. "
                "최근 포스코인터내셔널은 가스전 지분 인수 계약을 체결했다.")
        self.assertFalse(m.assess(title, body)["equity_publication"]["eligible"])
        revised = body + " 내년 영업이익 추정치를 기존 1조원에서 1조3000억원으로 상향했다."
        self.assertTrue(m.assess(title.replace("매수 유지", "이익 추정치 상향"), revised)["equity_publication"]["eligible"])

    def test_complete_detail_groups_preserve_terms_and_comparison_basis(self):
        cases = [
            ("알파 에너지, 배터리 사업 매각",
             ["알파 에너지는 배터리 사업을 매각하고 현금 200만달러를 수령했다.",
              "성과급으로 최대 400만달러를 추가 수령할 수 있다.",
              "차입금과 거래 전 세금 부채는 회사에 남는다."]),
            ("아우라, 12개월 EBITDA 61% 증가",
             ["아우라는 최근 12개월(LTM) 조정 EBITDA 8억달러를 기록했다.",
              "2025년 연간 조정 EBITDA 5억달러와 비교하면 60% 증가했다."]),
            ("조어, 최대 3000만달러 차입 약정",
             ["조어는 최대 3000만달러 대출 약정을 맺고 초기 대출 750만달러를 실행했다.",
              "실수령액은 초기 대출액의 절반에 못 미친다.",
              "주가가 약세이면 변동 전환가격 때문에 발행 주식 수가 늘어날 수 있다."]),
            ("대신증권, 게임산업 하반기 실적 반등 전망",
             ["게임사 8곳의 내년 하반기 합산 영업이익은 29% 증가할 것으로 전망했다.",
              "연간 합산 영업이익률은 22.3%에서 21.6%로 낮아질 것으로 봤다.",
              "업종 의견은 중립으로 제시했다."]),
            ("영광, 연료전지 설비 공급 계약",
             ["영광은 연료전지 설비 공급 계약을 체결했다고 밝혔다.",
              "이번 계약에 따라 연간 200기 발주가 예정돼 있고 1차 90기를 내년 5월까지 납품한다."]),
            ("국제유가 안정…호르무즈 경계",
             ["브렌트유 2월물은 0.62% 내린 배럴당 90.24달러에 거래 중이다.",
              "한국시간 29일 오전 7시33분 기준이다."]),
        ]
        for title, rows in cases:
            with self.subTest(title=title):
                expected = " ".join(rows)
                self.assertEqual(q.material_detail_core(title, rows), expected)
                self.assertTrue(q.core_sentence_is_complete(expected))
                self.assertIn("headline_primary_amount_period_or_population_mismatch",
                              q.source_core_fact_errors(dict(item((title, expected)), telegram_core_fact=rows[0])))

    def test_credit_levels_are_not_capex_or_insurance_cost_examples(self):
        title = "AI 투자 빚의 역습…빅테크 부도보험료 최고"
        rows = ["오라클의 5년물 CDS는 이달 420bp를 넘어선 뒤 내렸다.",
                "소프트뱅크의 CDS는 이달 600bp까지 올라 최고를 기록했다.",
                "코어위브의 CDS는 지난달 1400bp를 넘긴 뒤 진정됐다."]
        body = " ".join(rows)
        self.assertEqual(q.material_detail_core(title, rows), body)
        self.assertTrue(m.assess(title, body)["equity_publication"]["eligible"])
        self.assertFalse(q.source_core_fact_errors(dict(item((title, body)), telegram_core_fact=body)))
        self.assertFalse(m.observed_ai_credit_spreads(title, body.replace("이달", "향후 전망").replace("지난달", "향후 전망")))
        self.assertFalse(m.observed_ai_credit_spreads(title, "예를 들면 오라클 CDS가 이달 500bp까지 올라 보험료가 커진다."))

    def test_bid_compliance_does_not_clear_all_delisting_risks(self):
        title = "AI 파이낸셜, 나스닥 최소호가 회복…상장폐지 우려 해소"
        body = "AI 파이낸셜은 나스닥 최소 매수호가 요건을 회복해 관련 사안이 종결됐다고 밝혔다."
        a = dict(item((title, body)), korean_business_news=True)
        self.assertIn("최소호가 미달 사안 종결", q.korean_title(a))
        self.assertEqual(a["source_title"], title)
        self.assertNotIn("최소호가 미달 사안 종결", q.korean_title(dict(a, body_verified=False)))

    def test_fx_limit_does_not_discard_the_last_condition(self):
        core = "회사는 200만달러를 수령했다. 추가 400만달러는 성과 조건을 충족해야 받는다."
        with patch.object(q, "apply_krw_conversions", return_value=core):
            self.assertEqual(q.compact_converted_core(core, {}, limit=25), "")
            self.assertEqual(q.compact_converted_core(core, {}, limit=360), core)

    def test_required_detail_overflow_cannot_fall_back_to_a_side_fact(self):
        title = "알파 에너지, 배터리 사업 매각"
        fact = "알파 에너지는 배터리 사업을 매각하고 현금 200만달러를 수령했다."
        condition = "성과급은 " + ("개별 사업 조건과 고객 검수 기준을 함께 충족해야 한다는 조건 " * 14) + "하에 지급된다."
        body = fact + " " + condition
        expected = q.primary_headline_measure_core(title, body, DAY)
        self.assertGreater(len(expected), q.GAMEJOA_CORE_MAX_CHARS)
        a = dict(item((title, body)), korean_business_news=True, telegram_core_fact=fact)
        self.assertIn("headline_primary_amount_period_or_population_mismatch", q.source_core_fact_errors(a))
        self.assertFalse(q.verified_alert_core(a, title))

    def test_telegram_budget_keeps_whole_items_and_source_entities(self):
        alerts = [dict(item(("기사", "내용")), n=n, impacts=[]) for n in range(7)]
        def block(a, number, *_):
            return f"{number}) 기업 공급 계약\n- 핵심: " + ("가" * 350) + f'다.\n- 출처: <a href="https://news.example/{a["n"]}">원문</a>\n'
        with (patch.object(q, "quality_display_alerts", side_effect=lambda a, limit: a),
              patch.object(q, "collect_fx_snapshot", return_value={"rates": {}}),
              patch.object(q, "build_alert_fx_conversion", return_value={}),
              patch.object(q, "compact_alert", side_effect=block),
              patch.object(q, "compact_alert_block_errors", return_value=[]),
              patch.object(q, "guard_preopen_report", side_effect=lambda text: text),
              patch.object(q.base, "TELEGRAM_LIMIT", 1600)):
            for lane in ("preopen", "live"):
                with patch.dict(os.environ, RADAR_RUN_MODE=lane):
                    chosen = q.compact_quality_final_alerts(alerts, 7)
                    text = q.compact_report(chosen, {}, {}, NOW.replace(hour=6, minute=30))
                    message, entities = q.telegram_text_and_entities(text)
                    self.assertGreater(len(chosen), 0)
                    self.assertLess(len(chosen), 7)
                    self.assertLessEqual(q.telegram_utf16_length(message), 1600)
                    self.assertEqual(message.count("- 출처:"), len(chosen))
                    self.assertEqual(len([e for e in entities if e["type"] == "text_link"]), len(chosen))


class CurrentOperatingQuality(unittest.TestCase):
    setUp = LiveQuality.setUp
    assert_one_release = LiveQuality.assert_one_release

    def test_annual_index_ranking_is_not_a_new_trading_session(self):
        self.assertEqual(m.assess('코스피 상승률 G20 1위',
                         '올해 코스피는 전년 말 대비 22.9% 올라 한 해를 마쳤다. 국가별 수익률 순위다.',
                         published=NOW.isoformat())['disposition'], 'exclude')
        self.assertFalse(m.annual_recap_noise_reason('홍콩 증시, 전일 대비 1.12% 상승 마감',
                         '홍콩 증시는 이날 정책 기대에 상승했다. 연간 G20 순위도 소개했다.'))

    def test_reaction_without_a_new_filing_is_not_another_regulatory_event(self):
        title = '알파홀딩스 "방송ABC 승인 취소 부당", 법적 대응 나선다'
        body = '알파홀딩스는 이날 입장문을 내고 취소소송과 집행정지를 신청하기로 했다. 과거 인수 절차는 적법했다고 반발했다.'
        self.assertEqual(m.assess(title, body, published=NOW.isoformat())['disposition'], 'exclude')
        self.assertFalse(m.background_business_recap_reason(title,
                         body + ' 알파홀딩스는 이날 취소소송을 제기했다.', NOW.isoformat()))

    def test_technology_efficiency_keeps_yield_and_undecided_mass_production(self):
        title = '신규 투자 부담 낮춘 OLED 기술'
        body = ('알파디스플레이는 대규모 신규 설비투자 없이도 OLED 시장을 공략할 해법을 찾았다. '
                '이를 통해 신공정은 기존 대비 1.9배 높은 증착 효율을 확보할 수 있다고 덧붙였다. '
                '전문위원은 고객사와 협의해 구체적인 양산 시점을 결정할 예정이며 수율 확보가 필요하다고 설명했다. '
                '3년 전에는 영업적자 2조원을 기록했다.')
        core = q.current_operating_update_core(title, body, NOW.isoformat())
        for term in ('알파디스플레이', '1.9배', '양산 시점', '예정', '수율'):
            self.assertIn(term, core)
        self.assertNotIn('영업적자', core)
        self.assertTrue(q.core_sentence_is_complete(core))

    def test_background_profiles_need_a_new_catalyst(self):
        profiles = [
            ('AI 데이터센터 핵심 기술 부상', 'AI가 산업 지형을 바꿨다. 오랜 기간 공조설비 사업을 운영했다. 2020년부터 확장으로 수혜를 받았다.'),
            ('알파그룹, 반도체 소재로 사업 체질 바꾼다', '중장기 성장축을 육성한다. 계열사는 2026년 3분기 매출 360억원을 기록했다.'),
        ]
        for title, body in profiles:
            self.assertEqual(m.assess(title, body, published=NOW.isoformat())['disposition'], 'exclude')
            fresh = body + ' 알파그룹은 이날 500억원 신규 공급계약을 체결했다고 발표했다.'
            self.assertFalse(m.background_business_recap_reason(title, fresh, NOW.isoformat()))
        self.assertFalse(m.background_business_recap_reason('알파그룹, 반도체 500억원 신규 계약 체결', profiles[1][1], NOW.isoformat()))

    def test_old_aggregate_buyback_statistics_not_a_new_decision(self):
        title = '자사주 소각 역대 최대, 주주환원 열풍'
        body = 'DART에 따르면 올해 들어 지난 9일까지 자사주 매입은 104조원이다. 지난 3월 시행한 법률이 배경이다.'
        self.assertEqual(m.assess(title, body, published='2026-12-30T19:00+09:00')['disposition'], 'exclude')
        self.assertFalse(m.background_business_recap_reason(title, body.replace('9일까지', '29일까지'), '2026-12-30'))
        self.assertFalse(m.background_business_recap_reason(title, body + ' 이날 새로운 자사주 정책을 발표했다.', '2026-12-30'))

    def test_current_quarter_consensus_keeps_both_issuers_and_forecast_status(self):
        title = '알파·베타, 분기 영업익 동반 증가 전망'
        body = ('알파의 올해 4분기 영업이익 컨센서스(증권사 전망치 평균)는 126조4000억원, 베타는 103조3000억원으로 집계됐다. '
                '양사의 합산 영업이익은 229조7000억원으로 전분기보다 20.4% 늘어날 전망이다. '
                '지난 3분기 알파는 매출 100조원을 넘어섰다.')
        a = dict(item((title, body)), korean_business_news=True)
        core = q.verified_alert_core(a, title)
        for fact in ('126조4000억원', '103조3000억원', '20.4%', '전망'):
            self.assertIn(fact, core)
        self.assertNotIn('지난 3분기', core)
        self.assertEqual(q.source_core_fact_errors({**a, 'telegram_core_fact': core}), [])

    def test_current_yen_quote_precedes_old_trade_comparison(self):
        title = '엔저, 원엔 환율 820원까지 하락'
        body = ('26일 뉴욕 외환시장에서 엔화 환율은 달러당 162.49엔을 기록했다. '
                '원엔 환율은 100엔당 820.25원까지 떨어졌다. '
                '원엔 환율 하락 자체보다는 AI 수요와 메모리 가격이 실적에 영향을 준다는 분석이다. '
                '2015년부터 한국 수출은 20.6%, 일본은 6.4% 증가했다.')
        a = dict(item((title, body)), korean_business_news=True)
        core = q.verified_alert_core(a, title)
        self.assertIn('162.49', core)
        self.assertIn('820.25', core)
        self.assertIn('분석', core)
        self.assertNotIn('2015년', core)
        self.assertEqual(q.source_core_fact_errors({**a, 'telegram_core_fact': core}), [])

    def test_official_site_visit_intent_is_not_market_change(self):
        title = '국토장관 "최단기 착공모델 적극 활용해 3기 신도시 적기 입주"'
        body = ('장관은 취임 100일을 맞아 건설현장을 방문해 기존 공급계획을 점검했다. '
                '내년 3만8천가구 착공 계획을 보고받았다. '
                '주택공급에 역량을 집중해 2027년은 국민이 변화를 체감하는 해로 만들겠다고 말했다.')
        self.assertEqual(m.assess(title, body, published=NOW.isoformat())['disposition'], 'exclude')
        self.assertFalse(m.evidence_is_new_event('physical_supply_or_capacity',
                         '주택공급에 역량을 집중해 2027년은 국민이 변화를 체감하는 해로 만들겠다.'))
        self.assertFalse(m.public_official_reaffirmation('장관, 현장 점검 후 주택공급 예산 10조원 확정', body))
        self.assertTrue(m.evidence_is_new_event('physical_supply_or_capacity',
                        '알파전자는 공급 확대에 역량을 집중하고 이날 새 반도체 공장을 착공했다.'))

    def test_approval_revocation_reaction_is_same_decision(self):
        first = ('방미통위, 알파홀딩스 방송ABC 최대주주 자격 직권 취소',
                 '방미통위는 26일 제62차 회의를 열고 알파홀딩스의 방송ABC 최다액출자자 변경승인처분을 취소하기로 의결했다.')
        other = ('민영화 승인 취소된 방송ABC, 알파 법적 대응 예고',
                 '알파홀딩스가 법적 대응을 예고했다. 방미통위는 26일 제62차 전체회의를 열고 '
                 '알파홀딩스에 대한 방송ABC 최다액출자자 변경승인처분 취소 안건을 의결했다.')
        key = self.assert_one_release(first, other, 'shareholder_approval_revocation')
        for old, new in (('62차', '63차'), ('26일', '25일'), ('방송ABC', '방송DEF'), ('알파홀딩스', '베타홀딩스')):
            self.assertNotEqual(key, m.source_event_identity(item((other[0], other[1].replace(old, new)))))
        for title in ('방송ABC 승인 취소, 법원 집행정지 인용', '방송ABC 승인 취소, 취소소송 제기',
                      '방송ABC 승인 취소 후 주식처분 명령'):
            self.assertNotEqual(key, m.source_event_identity(item((title, other[1]))))
        fresh = '알파홀딩스는 이날 취소소송을 제기했다. ' + other[1]
        self.assertNotEqual(key, m.source_event_identity(item((other[0], fresh))))
        self.assertFalse(m.source_event_identity(dict(item(first), body_verified=False)))

    def test_revocation_receipt_upgrade_requires_acknowledged_body(self):
        proofs = [p for p in m.verified_event_aliases() if ':shareholder_approval_revocation:' in p['source_event_identity']]
        self.assertEqual(len(proofs), 2)
        self.assertEqual({p['message_id'] for p in proofs}, {6448, 6449})
        self.assertEqual(len({p['source_event_identity'] for p in proofs}), 1)
        for digest_ok in (True, False):
            proof = proofs[0]
            state = {'seen': {'prior': dict(title=proof['source_title'], link=proof['link'],
                     first_seen_kst='2026-12-30T18:45+09:00',
                     source_body_digest=proof['source_body_digest'] if digest_ok else '0' * 64)}}
            tg.migrate_seen_verified_event_aliases(state)
            self.assertEqual(bool(state['seen']['prior'].get('source_event_identity')), digest_ok)
        empty = {'seen': {}}
        tg.migrate_seen_verified_event_aliases(empty)
        self.assertEqual(empty, {'seen': {}})

    def test_annual_etf_syndication_across_lanes(self):
        first = ("국내 ETF 400조 시대",
                 "연간 평균수익률은 1% 미만이다. 한국거래소는 30일 '2026년 ETF·ETN시장 결산'을 발표했다. "
                 "국내 ETF 순자산총액은 전년 대비 39.2% 증가한 413조5000억원을 기록했다. "
                 "연간 평균수익률은 0.34%다. 순자금유입은 전년 대비 78.0% 증가한 132조1000억원이다.")
        other = ("400조 돌파 ETF, 외국인 거래 증가",
                 "한국거래소에 따르면 올해 ETF 순자산총액은 413조5000억원이다. "
                 "올해 ETF 전체 평균 수익률은 0.34%다. 순자금 유입액은 132조1000억원으로 늘었다.")
        key = self.assert_one_release(first, other, "annual_etf_release")
        for body in (other[1].replace("132조1000억", "133조1000억"),
                     other[1].replace("413조5000억", "423조5000억"),
                     other[1].replace("0.34%", "0.35%")):
            self.assertNotEqual(key, m.source_event_identity(item((other[0], body))))
        self.assertNotEqual(key, m.source_event_identity(item(("ETF 규제 변경", other[1]))))

    def test_board_cancellation_units_and_new_stage(self):
        first = ("알파테크, 자사주 2741억원 소각",
                 "알파테크는 제238차 이사회에서 자사주 1720만6276주를 소각하기로 의결했다. "
                 "전체 발행주식의 8%가 넘는다. 발행주식총수의 8.04%다. 소각 예정일은 내년 1월 15일이다.")
        other = ("알파테크, 자사주 전량 소각 발표",
                 "알파테크는 제238차 이사회에서 소각을 의결했다. 소각 대상은 보통주 1천720만6천276주로 "
                 "발행주식총수의 8.04%다. 소각 예정일은 내년 1월 15일이다.")
        key = self.assert_one_release(first, other, "board_share_cancellation")
        for old, new in (("1천720만6천276", "1천820만6천276"), ("8.04", "9.04"),
                         ("1월 15일", "1월 18일"), ("238", "239")):
            self.assertNotEqual(key, m.source_event_identity(item((other[0], other[1].replace(old, new)))))
        for stage in ("소각 완료", "소각 취소", "소각 정정"):
            self.assertNotEqual(key, m.source_event_identity(item(("알파테크, 자사주 " + stage, other[1]))))
        plan = other[1] + " 앞으로 3년간 1천억원 규모의 자사주를 매입한다."
        self.assertNotEqual(m.source_event_identity(item((other[0], plan))),
                            m.source_event_identity(item((other[0], plan.replace("1천억원", "2천억원")))))
        self.assertFalse(m.source_event_identity(dict(item(first), body_verified=False)))

    def test_audited_new_aliases_never_seed_unsent_history(self):
        proofs = [p for p in m.verified_event_aliases() if p['message_id'] in (6444, 6445, 6446)]
        self.assertEqual(len(proofs), 4)
        self.assertEqual(len({p['source_event_identity'] for p in proofs}), 2)
        state = {'seen': {}}
        tg.migrate_seen_verified_event_aliases(state)
        self.assertEqual(state, {'seen': {}})
        proof = proofs[0]
        entry = dict(title=proof['source_title'], link=proof['link'],
                     first_seen_kst='2026-12-30T18:00+09:00',
                     source_body_digest=proof['source_body_digest'])
        for digest, expected in ((proof['source_body_digest'], True), ('0' * 64, False)):
            state = {'seen': {'old': {**entry, 'source_body_digest': digest}}}
            tg.migrate_seen_verified_event_aliases(state)
            self.assertEqual(bool(state['seen']['old'].get('source_event_identity')), expected)

    def test_year_end_publicity_does_not_become_capital_action(self):
        cases = [
            ("올해 수익률 1위는 원유", "올해 주요 투자 자산의 투자지표를 분석한 순위다. 원유는 36% 상승했다."),
            ("알파證 주식발행 1위 탈환", "올해 리그테이블 주관 실적은 2조원이다. 과거 유상증자를 담당했다."),
            ("경남도, 투자유치 10조원 역대 최대", "도정 주요 성과를 발표했다. 올해 총 투자유치 10조원을 달성했다."),
        ]
        for title, body in cases:
            self.assertEqual(m.assess(title, body, published=NOW.isoformat())["disposition"], "exclude")
        self.assertFalse(m.annual_recap_noise_reason("경남도, 신규 계약 체결", cases[-1][1]))
        self.assertFalse(m.evidence_is_new_event("corporate_ownership_execution",
                         "삼성전자는 2019년 사업을 7850억원에 인수한 뒤 칩을 생산해 왔다."))

    def test_current_supply_not_old_policy_background(self):
        title = "알파센서, 로봇 라이다 공급 195% 증가"
        body = ("알파센서는 올해 3분기 누적 라이다 공급량이 지난해 연간 공급량을 넘었다고 30일 밝혔다. "
                "3분기 공급량은 전 분기 대비 195% 증가했다. "
                "미국은 올해 6월 중국산 라이다 사용을 금지했다.")
        a = dict(item((title, body)), korean_business_news=True)
        core = q.verified_alert_core(a, title)
        self.assertIn("전 분기 대비 195%", core)
        self.assertIn("3분기 누적", core)
        self.assertNotIn("6월", core)
        self.assertEqual(q.source_core_fact_errors({**a, "telegram_core_fact": core}), [])

    def test_industrial_land_contract_not_municipal_quote(self):
        title = "베타도시공사, 산단 시설용지 분양"
        body = ("베타도시공사는 이차전지 소재기업 알파와 산업시설용지 매매계약을 체결했다고 밝혔다. "
                "이번 계약의 공급면적은 9만6434㎡(약 2만9000평), 공급금액은 470억원이다. "
                "알파는 이차전지 알루미늄 파우치 필름을 생산하며 이번 계약을 통해 신규 생산거점을 조성할 계획이다. "
                "공사는 지속적인 노력으로 큰 계약을 성공시켰다고 말했다.")
        a = dict(item((title, body)), korean_business_news=True)
        core = q.verified_alert_core(a, title)
        self.assertIn("470억원", core)
        self.assertIn("9만6434㎡", core)
        self.assertIn("계획", core)
        self.assertNotIn("노력", core)
        self.assertEqual(q.source_core_fact_errors({**a, "telegram_core_fact": core}), [])

    def test_panel_current_qualification_not_historic_acquisition(self):
        title = "알파·베타, 반도체 패널 패키징 경쟁"
        body = ("알파는 국내 공장에서 고객사 AI 칩의 패키징을 검증하고 있다. "
                "알파는 2019년 사업을 7850억원에 인수한 뒤 칩을 생산해 왔다. "
                "AI 칩용 PLP는 아직 개발 단계다.")
        a = dict(item((title, body)), korean_business_news=True)
        core = q.verified_alert_core(a, title)
        self.assertIn("검증", core)
        self.assertIn("개발 단계", core)
        self.assertNotIn("7850", core)
        self.assertEqual(q.source_core_fact_errors({**a, "telegram_core_fact": core}), [])
        self.assertFalse(q.current_operating_update_core(title + " 검증 실패", body, NOW.isoformat()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
