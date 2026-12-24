#!/usr/bin/env python3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from bok_rate_signal_upgrade_v3 import policy_flags, event_score
from bok_mpc_watch_correct import parse_statement_correct, build_alert_correct
from bok_mpc_watch_final import _main_direction, parser_only_enrichment


class PolicySemanticsTests(unittest.TestCase):
    def test_september_cpi_distinguishes_headline_from_core_and_older_months(self):
        from bok_rate_signal_upgrade import parse_cpi_text
        txt = ("2026년 9월 소비자물가동향 "
               "지난달 소비자물가지수는 전년동월대비 3.1% 상승했다. "
               "□ 9월 소비자물가지수는 전월대비 0.3%, 전년동월대비 2.9% 각각 상승 "
               "□ 식료품및에너지제외지수는 전월대비 0.1% 하락, 전년동월대비 2.8% 상승")
        result = parse_cpi_text(txt, "https://mods.go.kr/board.es?list_no=447322")
        self.assertEqual(result["period"], "2026-09")
        self.assertEqual(result["headline_yoy"], 2.9)
        self.assertEqual(result["core_yoy"], 2.8)

    def test_household_september_decline_and_mortgage_slowdown(self):
        from bok_rate_signal_upgrade import parse_household_text
        txt = ("2026년 9월 가계대출 동향(잠정) "
               "’26.9월 全 금융권 가계대출 은 △2.2조원 감소 하여 올해 첫 순감. "
               "주택담보대출 은 +3.3조원 증가 하여 전월(+4.3조원) 대비 증가폭 축소.")
        result = parse_household_text(txt, "https://www.fsc.go.kr/no010101/87939")
        self.assertEqual(result["period"], "2026-09")
        self.assertEqual(result["total_trn"], -2.2)
        self.assertEqual(result["mortgage_trn"], 3.3)
        self.assertEqual(result["mortgage_prev_trn"], 4.3)
        self.assertFalse(result["mortgage_reaccelerating"])

    def test_official_policy_score_resists_news_headline_churn(self):
        from bok_rate_signal_upgrade_v3 import official_statement_score
        statement = {
            "title": "통화정책방향(2026.10.22)",
            "flags": {"timing_speed": True, "inflation_next_up": True}
        }
        self.assertEqual(official_statement_score(statement), 1)
        self.assertEqual(official_statement_score({**statement, "flags": {}}), 0)
        self.assertEqual(official_statement_score({
            "title": "신현송 매파 발언 기사",
            "flags": {"timing_speed": True, "inflation_next_up": True}
        }), 0)

    def test_housing_missing_rate_must_not_be_scored_as_easing(self):
        from bok_rate_signal_upgrade import rp
        self.assertEqual(rp(None), 0)
        self.assertEqual(rp({"seoul_wow": None, "broad_diffusion": False}), 0)
        self.assertEqual(rp({"seoul_wow": -0.1, "broad_diffusion": False}), -1)
        self.assertEqual(rp({"seoul_wow": 0.2, "broad_diffusion": False}), 1)

    def test_bad_monthly_source_does_not_pass_recency_guard(self):
        from bok_rate_signal_upgrade import monthly_cutoff
        from datetime import datetime
        from zoneinfo import ZoneInfo
        now = datetime(2026, 10, 23, tzinfo=ZoneInfo("Asia/Seoul"))
        self.assertEqual(monthly_cutoff(now, release_day=16), "2026-09")
        self.assertEqual(monthly_cutoff(now, release_day=5), "2026-09")

    def test_new_oil_bar_gate_does_not_send_same_day_threshold_alert(self):
        from bok_rate_signal_upgrade_v3 import oil_alert_transition
        old = {"date": "2026-10-22", "change_5d_pct": 6.84}
        intraday = {"date": "2026-10-22", "change_5d_pct": 3.49}
        self.assertIsNone(oil_alert_transition(old, intraday))
        completed_next = {"date": "2026-10-23", "change_5d_pct": 3.49}
        self.assertIsNotNone(oil_alert_transition(old, completed_next))

    def test_k_shaped_household_inflation(self):
        text = "신현송 총재: 한국 경제 K자형 양극화 뚜렷, 저소득층에 인플레이션 피해 집중"
        self.assertTrue(policy_flags(text)["k_shaped_low_income"])

    def test_ai_middle_east_is_inflation_not_decided_hike(self):
        text = "신현송 총재: AI 호황과 중동 전쟁이 함께 물가 상승 압력"
        flags = policy_flags(text)
        self.assertTrue(flags["ai_war_inflation"])
        self.assertFalse(flags["next_meeting_hawk"])

    def test_fvi_leverage_and_investment_outlook(self):
        flags = policy_flags("금융취약성지수 FVI는 46, 레버리지 선제 관리는 중요하다")
        self.assertTrue(flags["fvi_leverage"])
        self.assertFalse(flags["next_meeting_hawk"])
        self.assertTrue(policy_flags("AI 투자 3~4년 1조달러 전망")["ai_investment_duration"])

    def test_no_hike_from_fvi_or_k_shape_alone(self):
        flags = policy_flags("K자형 경제, 저소득층 물가 부담. FVI 46 금융취약성 레버리지")
        self.assertFalse(flags["next_meeting_hawk"])
        self.assertLessEqual(event_score(flags), 1)

    def test_background_hike_mention_is_not_a_direct_request(self):
        flags = policy_flags("신현송 총재는 물가를 낮추겠다고 밝혔다. 이전의 추가 인상 기대가 언급됐다.")
        self.assertFalse(flags["hike_needed"])

    def test_reclassification_same_day_does_not_send_duplicate(self):
        from bok_rate_signal_upgrade_v3 import is_new_policy_event
        before = {"speaker": "신현송", "date": "2026-10-14", "flags": {"k_shaped_low_income": True}}
        after = {"speaker": "신현송", "date": "2026-10-14", "flags": {"k_shaped_low_income": True, "ai_war_inflation": True}}
        self.assertFalse(is_new_policy_event(after, before))
        self.assertTrue(is_new_policy_event(
            {"speaker": "신현송", "date": "2026-10-14", "flags": {"next_meeting_hawk": True}}, before
        ))
        self.assertTrue(is_new_policy_event(
            {"speaker": "신현송", "date": "2026-10-15", "flags": {"ai_war_inflation": True}}, before
        ))


    def test_wealth_effect_does_not_imply_a_rate_cut_or_hike(self):
        flags = policy_flags(
            "신현송 최근 반도체 주가 조정이 일시적 소비 조정으로 이어지고 "
            "부의 효과가 과거보다 커졌을 가능성"
        )
        self.assertTrue(flags["wealth_effect_reassessment"])
        self.assertFalse(flags["next_meeting_hawk"])
        self.assertEqual(event_score(flags), 0)
        self.assertFalse(policy_flags("신현송 반도체 호황과 수출 증가")["wealth_effect_reassessment"])

    def test_market_rate_fiscal_ai_fx_and_inflation_signals(self):
        flags = policy_flags(
            "신현송 시장 금리를 참고하지만 따라갈 필요는 없으며 "
            "최종금리는 열린 마음으로 판단한다"
        )
        self.assertTrue(flags["market_rate_independence"])
        self.assertTrue(flags["terminal_rate_openness"])
        self.assertFalse(flags["next_meeting_hawk"])
        self.assertEqual(event_score(flags), 0)
        self.assertTrue(policy_flags("신현송 일시적 재원으로 재정지출 확대, 되돌리기 어려워")["fiscal_reversibility"])
        self.assertTrue(policy_flags("신현송 AI 투자재원 확보 경쟁으로 국채와 회사채가 경쟁해 장기금리 상승")["ai_long_rate_financing"])
        self.assertTrue(policy_flags("신현송 원화 강세시 1분위 저소득층 구매력 개선")["fx_low_income_purchasing_power"])
        self.assertTrue(policy_flags("신현송 내후년이면 물가 목표 수준에 가까이 갈 것")["inflation_target_horizon"])

    def test_material_same_day_event_dedup(self):
        from bok_rate_signal_upgrade_v3 import is_new_policy_event
        earlier = {"speaker": "신현송", "date": "2026-10-22", "flags": {"two_hikes_effect": True}}
        new = {"speaker": "신현송", "date": "2026-10-22",
               "flags": {"two_hikes_effect": True, "wealth_effect_reassessment": True}}
        self.assertTrue(is_new_policy_event(new, earlier))
        self.assertFalse(is_new_policy_event(new, new))
        self.assertFalse(is_new_policy_event(
            {**new, "flags": {**new["flags"], "ai_war_inflation": True}}, new
        ))


    def test_potential_growth_tfp_and_working_paper_are_not_a_rate_hike(self):
        text = ("신현송 총재는 AI 투자로 한국 경제의 잠재성장률이 변곡점을 맞고 "
                "장기침체론이 흔들린다고 말했다. 혁신을 통한 총요소생산성 증가가 중요하고 "
                "연말에 잠재성장률 워킹페이퍼 공개 예정. IMF에서는 장기금리 상승이 "
                "투자수익률 재평가 때문이라는 공감대가 있었다.")
        flags = policy_flags(text)
        for name in ("potential_growth_reassessment", "secular_stagnation_reassessment",
                     "tfp_innovation", "productive_investment_rates",
                     "potential_working_paper_expected"):
            self.assertTrue(flags[name], name)
        self.assertEqual(event_score(flags), 0)
        self.assertFalse(flags["next_meeting_hawk"])

    def test_generic_growth_does_not_trigger_potential_paper(self):
        flags = policy_flags("신현송 총재가 올해 수출 성장률 개선과 금리 동결을 설명")
        self.assertFalse(flags["potential_working_paper_expected"])
        self.assertFalse(flags["tfp_innovation"])

    def test_representative_headline_matches_the_new_growth_signal(self):
        from bok_rate_signal_upgrade_v3 import representative_priority
        fiscal = policy_flags("신현송 재정지출 오래 지속되면 되돌리기 어렵다")
        growth = policy_flags(
            "신현송 AI 투자로 잠재성장률 변곡점, 연말 연구자료 공개"
        )
        self.assertGreater(representative_priority(growth, 2),
                           representative_priority(fiscal, 2))
        self.assertTrue(representative_priority(growth, 2) >
                        representative_priority(fiscal, 1))
    
    def test_official_paper_parser_and_identifier(self):
        from bok_rate_signal_upgrade_v3 import parse_bok_research_listing
        fixture = """
        <a href="/imerEng/bbs/B0000268/view.do?menuNo=600354&amp;nttId=101&amp;pageIndex=1">
        BOK Working Paper No.2026-15, Co-movement of Long-Term Interest Rates</a>
        <a href="/imerEng/bbs/B0000268/view.do?menuNo=600354&amp;nttId=102&amp;pageIndex=1">
        BOK Working Paper No.2026-16, Potential Growth and Total Factor Productivity in Korea</a>
        <a href="https://example.com/imerEng/bbs/B0000268/view.do?nttId=999">
        Potential Growth of Korea</a>
        """
        docs = parse_bok_research_listing(fixture)
        self.assertEqual([x["id"] for x in docs], ["102"])
        self.assertIn("nttId=102", docs[0]["url"])

    def test_official_paper_first_scan_and_repeated_scan_not_alerted(self):
        from bok_rate_signal_upgrade_v3 import official_paper_transition
        paper = {"id": "102", "title": "Potential Growth", "url": "https://www.bok.or.kr/xxx"}
        state, alerts = official_paper_transition(None, [paper])
        self.assertTrue(state["initialized"])
        self.assertEqual(alerts, [])
        again, alerts2 = official_paper_transition(state, [paper])
        self.assertEqual(alerts2, [])
        self.assertEqual(again, state)
        failed, alerts3 = official_paper_transition(again, None)
        self.assertEqual(failed, state)
        self.assertEqual(alerts3, [])

    def test_official_paper_new_item_only_once(self):
        from bok_rate_signal_upgrade_v3 import official_paper_transition
        state, _ = official_paper_transition(None, [{"id": "100", "title": "older"}])
        state2, fresh = official_paper_transition(state, [
            {"id": "100", "title": "older"},
            {"id": "200", "title": "new potential growth"},
        ])
        self.assertEqual([x["id"] for x in fresh], ["200"])
        _, repeated = official_paper_transition(state2, [{"id": "200", "title": "new potential growth"}])
        self.assertEqual(repeated, [])

    def test_october_hold_and_qualitative_forecasts(self):
        document = {
            "title": "통화정책방향(2026.10.22)",
            "url": "https://www.bok.or.kr/portal/bbs/P0000559/view.do?nttId=99999999",
            "hash": "fixture-only",
            "text": (
                "금융통화위원회는 다음 통화정책방향 결정시까지 한국은행 기준금리를 "
                "현재의 3.00% 수준에서 유지하여 통화정책을 운용하기로 하였다. "
                "금년 및 내년 성장률은 지난 8월 전망치(각각 3.3%, 2.9%)를 상당폭 상회할 것이다. "
                "금년 소비자물가 및 근원물가 상승률은 8월 전망치에 대체로 부합하겠으나, "
                "내년에는 기존 전망치(2.3%, 2.5%)를 상회할 것이다. "
                "수도권 주택가격의 오름세는 다시 확대되었다. "
                "금번 기준금리 동결 결정에 대해서는 금융통화위원 7명 모두 찬성하였다. "
                "별도 시장금리 3.75%는 한국은행 기준금리가 아니다."
            ),
        }
        parsed = parse_statement_correct(document)
        self.assertEqual((parsed["rate_from"], parsed["rate_to"]), (3.0, 3.0))
        self.assertEqual(_main_direction(parsed), "동결")
        self.assertEqual(parsed["vote_for"], 7)
        self.assertNotIn("growth_this", parsed)
        self.assertNotIn("cpi_next", parsed)
        self.assertTrue(parsed["flags"]["growth_above_aug"])
        self.assertTrue(parsed["flags"]["inflation_next_up"])
        self.assertTrue(parsed["flags"]["housing_reaccelerating"])
        alert = build_alert_correct(parsed, None, False)
        self.assertIn("3%", alert)  # 텔레그램의 기존 금리 표기는 소수점 .00을 생략
        self.assertIn("상당폭 상회", alert)
        self.assertIn("7명", alert)
        self.assertIn("새 확정 수치 미제시", alert)

    def test_parser_upgrade_does_not_resend_same_policy_document(self):
        before = {
            "title": "통화정책방향(2026.10.22)",
            "url": "https://www.bok.or.kr/portal/bbs/P0000559/view.do?nttId=11065823",
            "parser_version": 3,
            "rate_from": 3.0, "rate_to": 3.0, "vote_for": 7,
            "flags": {"timing_speed": True, "housing": True},
        }
        after = dict(before)
        after.update(parser_version=4, hash="changed-dynamic-web-content")
        after["flags"] = {
            "timing_speed": True, "housing": True,
            "growth_above_aug": True,
        }
        self.assertTrue(parser_only_enrichment(before, after, None, None))
        self.assertFalse(parser_only_enrichment({**before, "vote_for": 6}, after, None, None))
        self.assertFalse(parser_only_enrichment(before, {**after, "rate_to": 3.25}, None, None))
        self.assertFalse(parser_only_enrichment(
            before, {**after, "flags": {**after["flags"], "unexpected_new_signal": True}},
            None, None,
        ))

    def test_growth_qualitative_wording_variants(self):
        document = {
            "title": "통화정책방향(2026.10.22)",
            "url": "https://www.bok.or.kr/portal/bbs/P0000559/view.do?nttId=99999999",
            "hash": "growth-variant",
            "text": (
                "금융통화위원회는 기준금리를 현재의 3.00% 수준에서 유지한다. "
                "올해와 내년의 경제성장률 전망에 관한 판단은 8월 경제전망보다 "
                "상당 폭 상회할 것으로 보이며 향후 여건 변화에 유의한다."
            ),
        }
        p = parse_statement_correct(document)
        self.assertEqual(p["growth_outlook"], "8월 전망 상당폭 상회")
        self.assertEqual(p["growth_reference_this"], 3.3)
        self.assertEqual(p["growth_reference_next"], 2.9)

    def test_august_baseline_does_not_gain_false_new_event_flags(self):
        document = {
            "title": "통화정책방향(2026.8.27)",
            "url": "https://www.bok.or.kr/portal/bbs/P0000559/view.do?nttId=11064191",
            "hash": "aug-fixture",
            "text": "금융통화위원회는 기준금리를 2.75%에서 3.00%로 상향 조정하였다.",
        }
        parsed = parse_statement_correct(document)
        self.assertEqual((parsed["rate_from"], parsed["rate_to"]), (2.75, 3.0))
        for key in ("growth_above_aug", "inflation_next_up", "housing_reaccelerating"):
            self.assertNotIn(key, parsed["flags"])



class DeliveryGuardRegression(unittest.TestCase):
    def test_unknown_never_requeued(self):
        from bok_mpc_delivery_guard import journal_of, propose, project
        state={"event_hash":"old"}
        j=propose(journal_of(state),{"event_hash":"new"},"<b>new report</b>")
        report=next(iter(j["pending"].values()))
        report["parts"][0]["status"]="sending"
        pending_state=project(state,j)
        self.assertEqual(pending_state["event_hash"],"old")
        self.assertEqual(next(iter(journal_of(pending_state)["pending"].values()))["parts"][0]["status"],"uncertain")
        self.assertEqual(len(propose(journal_of(pending_state),{"event_hash":"new"},"<b>new report</b>")["pending"]),1)

    def test_route_and_receipt_validation(self):
        from bok_mpc_delivery_guard import classify
        self.assertEqual(classify(200,{"ok":True,"result":{"chat":{"id":123},"message_id":7}},123)[0],"confirmed")
        self.assertEqual(classify(200,{"ok":True,"result":{"chat":{"id":124},"message_id":7}},123)[0],"uncertain")
        self.assertEqual(classify(200,{"ok":True,"result":{"chat":{"id":123}}},123)[0],"uncertain")
        self.assertEqual(classify(429,{"ok":False,"error_code":429},123)[0],"queued")
        self.assertEqual(classify(503,{},123)[0],"uncertain")
        self.assertEqual(classify(403,{"ok":False,"error_code":403},123)[0],"blocked")

    def test_split_keeps_markup(self):
        from bok_mpc_delivery_guard import split_report
        report=("<b>line</b>\n"*500)
        parts=split_report(report)
        self.assertGreater(len(parts),1)
        self.assertEqual(sum(p.count("<b>") for p in parts),500)
        with self.assertRaises(ValueError): split_report("<b>unfinished")

class SourceRecoveryRegression(unittest.TestCase):
    def test_signed_sale_prices_and_partial(self):
        from bok_rate_signal_upgrade import housing_text, rp
        import datetime as dt
        row=housing_text("[매매가격] 서울(-0.01%→-0.05%) 경기(0.15%→0.10%) 강북 14개구(-0.03%) 강남 11개구(-0.07%) [전세가격] 서울(0.50%)",dt.date(2026,12,7),"https://www.reb.or.kr")
        self.assertEqual(row["seoul_wow"],-0.05)
        self.assertEqual(row["previous"]["seoul_wow"],-0.01)
        self.assertFalse(row["partial"])
        self.assertEqual(rp(row),-1)
        partial=housing_text("[매매가격] 서울(-0.05%) [전세가격] 경기(0.20%)",dt.date(2026,12,7),"https://www.reb.or.kr")
        self.assertTrue(partial["partial"])
        self.assertEqual(rp(partial),0)

    def test_year_validation(self):
        from bok_rate_signal_upgrade import parse_mpc_year
        import datetime as dt
        page="<h3>2027년</h3><table><tr><th>회의일자</th></tr><tr><td>1월 14일</td></tr></table>"
        self.assertEqual(parse_mpc_year(page,2027),[dt.date(2027,1,14)])
        with self.assertRaises(RuntimeError): parse_mpc_year(page,2026)

    def test_stale_month_is_not_new(self):
        from bok_rate_signal_upgrade import safe
        self.assertTrue(safe({"period":"2026-10","total_trn":6.4},{"period":"2026-11","total_trn":5.8})["stale"])

    def test_visual_previous_current(self):
        from bok_rate_signal_upgrade_v3 import build_message
        state={"grade_emoji":"🟡","grade_label":"추가인상 가능성 유지","risk_score":3,"current_policy_rate":3.25,"next_mpc_date":"2027-01-14","components":{"inflation":{"period":"2026-11","prev_core_yoy":2.8,"core_yoy":2.9,"prev_headline_yoy":2.8,"headline_yoy":2.7},"household":{"period":"2026-11","prev_total_trn":6.4,"total_trn":5.8,"mortgage_prev_trn":3.9,"mortgage_trn":4.1}}}
        msg=build_message(state,[],[])
        self.assertIn("2.8% → <b>2.9%</b>",msg)
        self.assertIn("+6.4조원 → <b>+5.8조원</b>",msg)
        self.assertIn("2027-01-14",msg)


class NovemberStatementRegression(unittest.TestCase):
    def test_forecast_and_hike_wording(self):
        from bok_mpc_watch_correct import parse_statement_correct
        from bok_rate_signal_upgrade_v3 import official_statement_score
        doc={"title":"통화정책방향(2026.11.26)","url":"https://www.bok.or.kr/portal/bbs/P0000559/view.do?nttId=11067084","hash":"fixture","text":"금융통화위원회는 기준금리를 현재의 3.00% 수준에서 3.25%로 상향 조정하였다. 금년 및 내년 성장률은 지난 8월 전망치(각각 3.3%, 2.9%)를 큰 폭 상회하는 3.9%, 4.1%를 나타낼 것으로 전망된다. 금년 소비자물가 상승률은 지난 전망과 같은 2.7%로, 내년에는 지난 전망치(2.3%)를 상회하는 2.4%로 전망되며, 근원물가 상승률은 금년과 내년 모두 지난 전망치(2.5%)를 상회하는 2.6%를 나타낼 것으로 예상된다. 추가 인상의 시기 등을 결정해 나갈 것이다. 금번 기준금리 인상 결정에 대해서는 금융통화위원 5명이 찬성하였으며 황건일 위원과 이수형 위원은 기준금리를 3.00%로 유지하는 것이 바람직하다는 의견을 나타내었다."}
        parsed=parse_statement_correct(doc)
        self.assertEqual((parsed["growth_this"],parsed["growth_next"]),(3.9,4.1))
        self.assertEqual((parsed["cpi_this"],parsed["cpi_next"]),(2.7,2.4))
        self.assertEqual((parsed["core_this"],parsed["core_next"]),(2.6,2.6))
        self.assertEqual(parsed["vote_for"],5)
        self.assertEqual(set(parsed["minority_hold_names"]),{"황건일","이수형"})
        self.assertEqual(official_statement_score(parsed),1)
        from bok_mpc_watch_final import parser_only_enrichment
        before={k:v for k,v in parsed.items() if k not in ("growth_this","growth_next","cpi_this","cpi_next","core_this","core_next")}
        before["parser_version"]=4
        before["minority_opinions"]=[]
        before["minority_hold_names"]=[]
        before["flags"]={**parsed["flags"],"timing_speed":False}
        before["flags"].pop("inflation_next_up",None)
        self.assertTrue(parser_only_enrichment(before,parsed,None,None))
        self.assertFalse(parser_only_enrichment({**before,"vote_for":6},parsed,None,None))


class RebListRecoveryRegression(unittest.TestCase):
    def test_official_board_post_id(self):
        from bok_rate_signal_upgrade import reb_documents
        import datetime as dt
        page='<a href="#" data-id="118486">주간아파트가격동향(20261130기준)</a>'
        docs=reb_documents(page,"https://www.reb.or.kr/reb/main.do")
        self.assertEqual(docs[0][0],dt.date(2026,11,30))
        self.assertIn("nttSn=118486",docs[0][1])
        self.assertIn("mi=9565",docs[0][1])
        with self.assertRaises(RuntimeError):
            reb_documents('<a href="https://example.com/nttSn=118486">주간아파트가격동향(20261130기준)</a>',"https://www.reb.or.kr/reb/main.do")


class BokPngRegression(unittest.TestCase):
    def fixture(self):
        return {"rate_signal_upgrade":{"updated_at_kst":"2026-12-24T11:29:47+09:00","risk_score":6,"grade_emoji":"🟠","grade_label":"인상 압력 높음","current_policy_rate":3.25,"next_mpc_date":"2027-01-14","score_parts":{"물가":2,"가계대출":2,"주택가격":0,"유가":1,"공식 정책":1},"source_health":{"housing":"failed"},"components":{"inflation":{"period":"2026-11","headline_yoy":2.7,"prev_headline_yoy":2.8,"core_yoy":2.9,"prev_core_yoy":2.8},"household":{"period":"2026-11","total_trn":5.8,"prev_total_trn":6.4,"mortgage_trn":4.1,"mortgage_prev_trn":3.9},"oil":{"date":"2026-12-23","brent_usd":90.65,"change_5d_pct":5.19},"housing":None}}}
    def test_png_and_frozen_payload(self):
        from bok_mpc_delivery_guard import render_png,photo_caption,propose,journal_of
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from PIL import Image
        cur=self.fixture()
        old={"rate_signal_upgrade":{"risk_score":7,"components":{"oil":{"date":"2026-12-22","brent_usd":93.9,"change_5d_pct":12.9}}}}
        msg='<b>이번에 달라진 점</b>\n유가 12.9% → 5.2%\n<a href="https://www.bok.or.kr">공식자료</a>'
        j=propose(journal_of(old),cur,msg,visual=True)
        part=next(iter(j["pending"].values()))["parts"][0]
        self.assertEqual(part["visual"]["previous"]["rate_signal_upgrade"]["risk_score"],7)
        self.assertEqual(part["visual"]["current"]["rate_signal_upgrade"]["risk_score"],6)
        with TemporaryDirectory() as tmp:
            p=render_png(cur,old,msg,Path(tmp)/"report.png")
            with Image.open(p) as im:
                self.assertEqual(im.format,"PNG")
                self.assertEqual(im.width,1440)
                self.assertGreater(im.height,1200)
                self.assertLessEqual(im.width+im.height,10000)
            self.assertGreater(p.stat().st_size,20000)
        self.assertIn("https://www.bok.or.kr",photo_caption(cur,msg))
    def test_photo_receipt_requires_media_and_chat(self):
        from bok_mpc_delivery_guard import deliver_photo
        from unittest.mock import patch,Mock
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"x.png";p.write_bytes(b"mock")
            response=Mock(status_code=200)
            with patch("bok_mpc_delivery_guard.requests.post",return_value=response) as post:
                response.json.return_value={"ok":True,"result":{"chat":{"id":42},"message_id":7,"photo":[{"file_id":"fixture"}]}}
                self.assertEqual(deliver_photo("fixture",42,p,"test")[0],"confirmed")
                self.assertTrue(post.call_args.args[0].endswith("/sendPhoto"))
                response.json.return_value={"ok":True,"result":{"chat":{"id":42},"message_id":7}}
                self.assertEqual(deliver_photo("fixture",42,p,"test")[0],"uncertain")
                response.json.return_value={"ok":True,"result":{"chat":{"id":43},"message_id":7,"photo":[{}]}}
                self.assertEqual(deliver_photo("fixture",42,p,"test")[0],"uncertain")

if __name__ == "__main__":
    unittest.main()
