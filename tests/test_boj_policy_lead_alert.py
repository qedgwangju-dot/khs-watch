import datetime as dt
import sys
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from boj_policy_lead_alert import (
    QUERIES,
    Item,
    build,
    classify,
    enrich_decision_context,
    extract_rate,
    extract_vote,
    friendly_market_error,
    next_official_check,
    signal_signature,
    should_alert,
    verified_event_signals,
    verified_press_conference_signals,
)

KST = ZoneInfo("Asia/Seoul")


class BojPolicyPathAlertTests(unittest.TestCase):
    def mk(self, title, desc="", source="Reuters", hour=0):
        return Item(
            title=title,
            source=source,
            link="https://example.com",
            published=dt.datetime(2026, 9, 18, 12 + hour, tzinfo=KST),
            description=desc,
        )

    def test_october_meeting_schedule_and_queries_are_current(self):
        queries = " ".join(QUERIES)
        self.assertNotIn("1.25 Reuters", queries)
        self.assertNotIn("7-2 Asada Sato", queries)
        self.assertIn("rate decision", queries)
        next_check = next_official_check(
            dt.datetime(2026, 10, 29, 12, 0, tzinfo=KST)
        )
        self.assertIn("10월 30일", next_check)
        self.assertIn("15:30", next_check)

    def test_market_errors_never_expose_long_provider_urls(self):
        raw = (
            "RuntimeError: https://query1.finance.yahoo.com/v8/finance/chart: "
            "event reference too old: 603m"
        )
        friendly = friendly_market_error(raw)
        self.assertNotIn("http", friendly)
        self.assertIn("기준시점", friendly)

    def test_reuters_october_19_parliament_remarks_not_press_conference(self):
        item = Item(
            title="BOJ Governor Ueda says underlying inflation 'quite close' to 2% target - Reuters",
            source="Reuters",
            link="https://www.reuters.com/world/asia-pacific/boj-governor-ueda-says-underlying-inflation-quite-close-2-target-2026-10-19/",
            published=dt.datetime(2026, 10, 19, 9, 17, tzinfo=KST),
            description=(
                "Ueda told parliament underlying inflation was approaching 2%. "
                "Photo caption: Governor Ueda speaks at a press conference on September 18."
            ),
        )
        signal = classify(item)
        self.assertIsNotNone(signal)
        self.assertEqual(signal.event_type, "parliament_testimony")
        self.assertIn("국회 답변", signal.note)
        self.assertNotIn("기자회견", signal.note)
        title, body, _ = build(
            signal, "새 고신뢰 정책 이벤트",
            dt.datetime(2026, 10, 19, 9, 34, tzinfo=KST), {},
        )
        self.assertIn("우에다 총재 국회 출석·답변", body)
        self.assertIn("일본 국회 출석·답변, 기자회견·금융정책결정회의 아님", body)
        self.assertIn("이번 국회 답변: 새로운 정책금리 결정 없음", body)
        self.assertNotIn("회견 검증: Reuters 회견 원문 직접 확인", body)
        self.assertIn("보도 공개 시점 기준", body)
        self.assertIn("reuters.com/world/asia-pacific/boj-governor-ueda", body)

    def test_reuters_oct19_rss_title_alone_is_parliament_not_conference(self):
        signal = classify(
            Item(
                title="BOJ Governor Ueda says underlying inflation 'quite close' to 2% target - Reuters",
                source="Reuters",
                link="https://example.com/reuters",
                published=dt.datetime(2026, 10, 19, 9, 17, tzinfo=KST),
                description="",
            )
        )
        self.assertEqual(signal.event_type, "parliament_testimony")

    def test_governor_comment_is_not_a_press_conference_without_explicit_venue(self):
        signal = classify(
            Item(
                title="BOJ Governor Ueda says no rush to tighten - Reuters",
                source="Reuters",
                link="https://example.com/gov",
                published=dt.datetime(2026, 10, 20, 10, 0, tzinfo=KST),
                description="Markets assess his remarks on policy rates.",
            )
        )
        self.assertEqual(signal.event_type, "official_speech")
        conference = classify(
            self.mk("BOJ Governor Ueda's comments at news conference - Reuters", hour=3)
        )
        self.assertEqual(conference.event_type, "press_conference")

    def test_previous_oct19_delivery_is_not_resent_after_type_correction(self):
        item = Item(
            title="BOJ Governor Ueda says underlying inflation 'quite close' to 2% target - Reuters",
            source="Reuters",
            link="https://example.com/original",
            published=dt.datetime(2026, 10, 19, 9, 17, tzinfo=KST),
            description="",
        )
        signal = classify(item)
        previous = signal_signature(signal)
        previous["event_type"] = "press_conference"
        state = {
            "last_signal_key": "0ca202f1e4a7c555620da279",
            "last_alert_at_kst": "2026-10-19T09:34:33+09:00",
            "last_published_at_kst": "2026-10-19T09:17:00+09:00",
            "last_source": "Reuters",
            "last_title": item.title,
            "signature": previous,
        }
        ok, reason = should_alert(signal, state, dt.datetime(2026, 10, 19, 11, 30, tzinfo=KST))
        self.assertFalse(ok)
        self.assertEqual(reason, "이미 송출한 국회 발언 보도 — 사건 유형만 정정")

    def test_delayed_quotes_are_not_labeled_realtime(self):
        from boj_policy_lead_alert import market_quote_age_label
        now = dt.datetime(2026, 10, 19, 9, 35, tzinfo=KST)
        quote = {
            "time": dt.datetime(2026, 10, 19, 9, 19, 45, tzinfo=KST),
            "price": 64046.94,
            "change_pct": -1.96,
            "fresh": True,
        }
        self.assertIn("15분 지연", market_quote_age_label(quote, now))
        self.assertNotIn("실시간", market_quote_age_label(quote, now))
        signal = classify(
            Item(
                title="BOJ Governor Ueda says underlying inflation 'quite close' to 2% target - Reuters",
                source="Reuters",
                link="https://example.com/reuters",
                published=dt.datetime(2026, 10, 19, 9, 17, tzinfo=KST),
                description="",
            )
        )
        _, body, _ = build(signal, "test", now, {"nikkei": quote})
        self.assertIn("15분 지연", body)
        self.assertNotIn("실시간", body)

    def test_source_health_outage_is_distinct_from_quiet_period(self):
        from boj_policy_lead_alert import source_health_verified
        self.assertFalse(source_health_verified({"rss_ok": 0, "official_index_ok": 0}))
        self.assertTrue(source_health_verified({"rss_ok": 1, "official_index_ok": 0}))
        self.assertTrue(source_health_verified({"rss_ok": 0, "official_index_ok": 1}))

    def test_oct19_google_news_source_label_opens_reuters_original(self):
        from unittest.mock import patch
        signal = classify(
            Item(
                title="BOJ Governor Ueda says underlying inflation 'quite close' to 2% target - Reuters",
                source="Reuters",
                link="https://news.google.com/rss/articles/example",
                published=dt.datetime(2026, 10, 19, 9, 17, tzinfo=KST),
                description="",
            )
        )
        with patch("boj_policy_lead_alert.decode_google_link", return_value=signal.link):
            _, body, payload = build(
                signal, "test",
                dt.datetime(2026, 10, 19, 9, 34, tzinfo=KST), {},
            )
        self.assertIn("reuters.com/world/asia-pacific/boj-governor-ueda", body)
        self.assertNotIn("news.google.com/rss/articles/", body)
        self.assertEqual(payload["signal"]["event_type"], "parliament_testimony")

    def test_expected_25bp_with_conditional_guidance_stays_yellow(self):
        signal = classify(
            self.mk(
                "BOJ raises interest rates to 1.25% in 25 basis-point move - Reuters",
                "The BOJ said it would continue to raise interest rates if the outlook is realised, "
                "while the timing and pace will depend on economic and price risks. "
                "Financial conditions will remain accommodative.",
            )
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.event_type, "decision")
        self.assertEqual(signal.level, 1)
        self.assertAlmostEqual(signal.policy_rate, 1.25)
        self.assertEqual(signal.hike_bp, 25)
        self.assertTrue(signal.further_hikes)
        self.assertTrue(signal.conditional_pace)
        self.assertTrue(signal.accommodative)

    def test_title_only_press_conference_is_suppressed_until_policy_content_arrives(self):
        sparse = classify(
            self.mk(
                "BOJ Governor Ueda's comments at news conference - Reuters",
                "",
                hour=3,
            )
        )
        state = {
            "last_signal_key": "decision-key",
            "last_alert_at_kst": "2026-09-18T13:00:00+09:00",
            "last_published_at_kst": "2026-09-18T12:23:00+09:00",
            "signature": {
                "event_type": "decision",
                "level": 1,
                "policy_rate": 1.25,
                "hike_bp": 25,
            },
        }
        ok, reason = should_alert(
            sparse,
            state,
            dt.datetime(2026, 9, 18, 17, 10, tzinfo=KST),
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "회견 본문 정책경로 확인 전")

    def test_press_conference_layout_is_scan_first_without_empty_unknown_blocks(self):
        signal = verified_press_conference_signals(
            dt.datetime(2026, 9, 18, 17, 20, tzinfo=KST)
        )[0]
        market = {
            "event_time": dt.datetime(2026, 9, 18, 15, 30, tzinfo=KST),
            "usd_jpy_event": {
                "change_pct": 0.4,
                "reference_price": 157.0,
                "latest_price": 157.628,
            },
            "nikkei_event": {
                "change_pct": 0.5,
                "reference_price": 64800.0,
                "latest_price": 65124.0,
            },
            "nasdaq_future_event": {
                "change_pct": 0.3,
                "reference_price": 29800.0,
                "latest_price": 29889.4,
            },
            "usd_jpy": {
                "price": 157.628,
                "m15": 0.1,
                "m30": 0.2,
            },
            "nikkei": {
                "price": 65124.0,
                "change_pct": 1.2,
                "fresh": False,
            },
            "nasdaq_future": {
                "price": 29889.4,
                "change_pct": 0.5,
                "fresh": True,
            },
            "jgb2": {
                "value": 1.868,
                "date": "2026/9/17",
                "change_bp": 1.6,
                "note": "장중 반응 판정에는 사용하지 않음",
            },
        }
        _, body, _ = build(
            signal,
            "정책 가이던스 핵심 문구 변화",
            dt.datetime(2026, 9, 18, 17, 20, tzinfo=KST),
            market,
        )
        self.assertIn("【한눈에 보기】", body)
        self.assertIn("【정책경로】", body)
        self.assertIn("【시장 반응 | 이벤트 이후】", body)
        self.assertIn("직전 결정: 1.00% → 1.25% (+25bp)", body)
        self.assertIn("USD/JPY: +0.40%", body)
        self.assertNotIn("정책 표결: 새 명시적 표결 수치 미확인", body)
        self.assertNotIn("가이던스 체크", body)

    def test_verified_ueta_press_conference_signal_is_complete(self):
        signals = verified_press_conference_signals(
            dt.datetime(2026, 9, 18, 17, 20, tzinfo=KST)
        )
        self.assertEqual(len(signals), 1)
        signal = signals[0]
        self.assertEqual(signal.event_type, "press_conference")
        self.assertEqual(signal.level, 1)
        self.assertTrue(signal.hawkish_tail_50bp)
        self.assertTrue(signal.further_hikes)
        self.assertTrue(signal.conditional_pace)
        self.assertTrue(signal.neutral_rate)
        self.assertTrue(signal.inflation_upside)
        self.assertTrue(signal.stabilize_underlying_around_2)
        self.assertIn("조건부 꼬리위험", signal.note)

    def test_ueta_press_conference_keeps_50bp_as_conditional_tail(self):
        signal = classify(
            self.mk(
                "BOJ Governor Ueda's comments at news conference - Reuters",
                "On 50-bp or back-to-back rate hikes, Ueda said that depends on how price "
                "conditions develop and various possibilities should not be ruled out. "
                "As for the pace of future rate hikes, there is no pre-set idea and the Bank "
                "will determine policy at each policy meeting. The neutral rate is hard to "
                "pinpoint. Underlying inflation is approaching 2% and the Bank wants underlying "
                "inflation to stabilise at 2%.",
                hour=3,
            )
        )
        self.assertEqual(signal.event_type, "press_conference")
        self.assertEqual(signal.level, 1)
        self.assertTrue(signal.hawkish_tail_50bp)
        self.assertTrue(signal.further_hikes)
        self.assertTrue(signal.conditional_pace)
        self.assertTrue(signal.neutral_rate)
        self.assertTrue(signal.stabilize_underlying_around_2)
        self.assertIn("조건부 꼬리위험", signal.note)

    def test_faster_next_meeting_signal_is_orange(self):
        signal = classify(
            self.mk(
                "BOJ Governor Ueda says next meeting could bring another rate hike - Reuters",
                "The central bank may raise rates faster if underlying inflation and upside risks persist.",
            )
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.event_type, "official_speech")
        self.assertEqual(signal.level, 2)

    def test_surprise_half_point_is_red(self):
        signal = classify(
            self.mk(
                "BOJ raises policy rate to 1.50% in 50 basis-point move - Reuters",
                "The surprise half-point hike was approved at the policy meeting.",
            )
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.level, 3)

    def test_pause_signal_is_green(self):
        signal = classify(
            self.mk(
                "BOJ Governor Ueda says no rush for further rate hike - Reuters",
                "The bank can wait and see before raising rates again.",
            )
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.level, 0)

    def test_vote_parser(self):
        self.assertEqual(extract_vote("The decision passed by a 7-2 vote."), (7, 2))
        self.assertEqual(extract_vote("No vote count was provided."), (None, None))

    def test_widely_expected_decision_marks_expected_move(self):
        signal = classify(
            self.mk(
                "BOJ raises interest rates to 1.25% in widely expected 25 basis-point move - Reuters",
                "The quarter-point increase was widely expected.",
            )
        )
        self.assertTrue(signal.expected_move)
        self.assertEqual(signal.level, 1)

    def test_dovish_dissent_direction_is_recorded(self):
        signal = classify(
            self.mk(
                "BOJ raises interest rates to 1.25% in 25 basis-point move - Reuters",
                "The decision passed by a 7-2 vote. Asada and Sato dissented against the hike "
                "and preferred to keep rates unchanged.",
            )
        )
        self.assertEqual(signal.dissent_direction, "hold")
        self.assertEqual(signal.dissenters, ("아사다", "사토"))

    def test_hawkish_dissent_direction_is_recorded(self):
        signal = classify(
            self.mk(
                "BOJ raises interest rates to 1.25% in 25 basis-point move - Reuters",
                "One member called for a 50 basis-point hike and dissented.",
            )
        )
        self.assertEqual(signal.dissent_direction, "larger_hike")

    def test_separate_economic_assessment_vote_requires_same_sentence(self):
        signal = classify(
            self.mk(
                "BOJ raises interest rates to 1.25% in 25 basis-point move - Reuters",
                "The policy decision passed 7-2. The economic assessment passed 7-2 as "
                "members debated whether underlying inflation had already exceeded 2%.",
            )
        )
        self.assertEqual((signal.assessment_vote_for, signal.assessment_vote_against), (7, 2))
        self.assertIn("2%", signal.assessment_view)

    def test_policy_vote_is_not_copied_into_economic_assessment(self):
        signal = classify(
            self.mk(
                "BOJ raises interest rates to 1.25% in 25 basis-point move - Reuters",
                "The decision passed by a 7-2 vote. Underlying inflation is close to 2%.",
            )
        )
        self.assertIsNone(signal.assessment_vote_for)
        self.assertIsNone(signal.assessment_vote_against)

    def test_sparse_current_decision_is_filled_from_verified_event_context(self):
        sparse = classify(
            self.mk(
                "BOJ raises interest rates to 31-year high in widely expected move - Reuters",
                "The move was widely expected.",
                hour=0,
            )
        )
        merged = enrich_decision_context([sparse])[0]
        self.assertAlmostEqual(merged.policy_rate, 1.25)
        self.assertEqual(merged.hike_bp, 25)
        self.assertEqual((merged.vote_for, merged.vote_against), (7, 2))
        self.assertEqual(merged.dissent_direction, "hold")
        self.assertEqual(merged.dissenters, ("아사다", "사토"))
        self.assertTrue(merged.expected_move)
        self.assertTrue(merged.hawkish_tail_50bp)
        self.assertTrue(merged.further_hikes)
        self.assertTrue(merged.conditional_pace)
        self.assertTrue(merged.accommodative)
        self.assertTrue(merged.inflation_upside)
        self.assertTrue(merged.risk_channels)
        self.assertIsNone(merged.assessment_vote_for)
        self.assertIsNone(merged.assessment_vote_against)

    def test_verified_event_fallback_does_not_apply_to_future_meeting(self):
        future = Item(
            title="BOJ raises interest rates in expected move - Reuters",
            source="Reuters",
            link="https://example.com/future",
            published=dt.datetime(2026, 10, 30, 12, 0, tzinfo=KST),
            description="The move was widely expected.",
        )
        signal = classify(future)
        merged = enrich_decision_context([signal])[0]
        self.assertIsNone(merged.policy_rate)
        self.assertIsNone(merged.vote_for)
        self.assertIsNone(merged.dissent_direction)

    def test_decision_context_merges_actual_dissent_but_not_predecision_hawkish_tail(self):
        base = classify(
            self.mk(
                "BOJ raises interest rates in widely expected move - Reuters",
                "The quarter-point move was widely expected.",
                hour=0,
            )
        )
        actual = classify(
            self.mk(
                "BOJ raised interest rates to 1.25% after 7-2 vote - Reuters",
                "Asada and Sato dissented against the hike and preferred to keep rates unchanged. "
                "The move was 25 basis points.",
                hour=1,
            )
        )
        tail = classify(
            self.mk(
                "BOJ faces internal calls for a 50 basis-point hike before policy meeting - Reuters",
                "Some hawkish voices had discussed a half-point move as an upside tail risk.",
                hour=-1,
            )
        )
        merged = [
            x for x in enrich_decision_context([base, actual, tail])
            if x.title == base.title
        ][0]
        self.assertAlmostEqual(merged.policy_rate, 1.25)
        self.assertEqual(merged.hike_bp, 25)
        self.assertEqual((merged.vote_for, merged.vote_against), (7, 2))
        self.assertEqual(merged.dissent_direction, "hold")
        self.assertEqual(merged.dissenters, ("아사다", "사토"))
        self.assertTrue(merged.expected_move)
        self.assertTrue(merged.hawkish_tail_50bp)

    def test_risk_asset_message_is_conditional_for_expected_hike_with_hold_dissent(self):
        signal = classify(
            self.mk(
                "BOJ raises interest rates to 1.25% in widely expected 25 basis-point move - Reuters",
                "The decision passed by a 7-2 vote. Asada and Sato dissented against the hike "
                "and preferred to keep rates unchanged.",
            )
        )
        title, body, _ = build(
            signal,
            "test",
            dt.datetime(2026, 9, 18, 13, 0, tzinfo=KST),
            None,
        )
        self.assertIn("시장 의미 | 부담 완화 가능", body)
        self.assertIn("USD/JPY · Nikkei 225 · Nasdaq 100 선물 · JGB 2년물 · FX 변동성", body)
        self.assertTrue(title.startswith("🏦"))

    def test_rate_parser(self):
        self.assertEqual(extract_rate("The policy rate was raised to 1.25%."), 1.25)

    def test_event_type_change_realerts(self):
        decision = classify(
            self.mk(
                "BOJ raises interest rates to 1.25% in 25 basis-point move - Reuters",
                "The timing and pace will depend on the outlook.",
            )
        )
        conference = classify(
            self.mk(
                "BOJ Governor Ueda press conference focuses on rate path - Reuters",
                "The timing and pace will depend on the outlook.",
                hour=1,
            )
        )
        state = {
            "last_signal_key": decision.key,
            "last_alert_at_kst": "2026-09-18T12:10:00+09:00",
            "signature": signal_signature(decision),
        }
        ok, reason = should_alert(
            conference,
            state,
            dt.datetime(2026, 9, 18, 13, 5, tzinfo=KST),
        )
        self.assertTrue(ok)
        self.assertEqual(reason, "새 고신뢰 정책 이벤트")

    def test_official_statement_sets_detail_verification_flag(self):
        signal = classify(
            self.mk(
                "Statement on Monetary Policy",
                "The Bank will continue to raise the policy interest rate while examining the "
                "timing and pace. Price pressures have started to spill over into consumer prices.",
                source="Bank of Japan",
            )
        )
        self.assertTrue(signal.official_statement_detail_verified)

    def test_statement_tracks_inflation_regime_shift_and_outlook_dissent(self):
        signal = classify(
            self.mk(
                "Statement on Monetary Policy",
                "The Bank will continue to raise the policy interest rate. The timing and pace "
                "will depend on the outlook. Price pressures have started to spill over into "
                "consumer prices. CPI inflation is expected to be clearly above 2 percent in "
                "the second half of fiscal 2026. It is important to stabilise underlying CPI "
                "inflation at a level around 2 percent. Takata opposed the description regarding "
                "the outlook for prices, and Tamura opposed the description regarding the outlook "
                "for underlying inflation, considering underlying inflation had already reached "
                "the price stability target.",
                source="Bank of Japan",
            )
        )
        self.assertTrue(signal.further_hikes)
        self.assertTrue(signal.conditional_pace)
        self.assertTrue(signal.inflation_spillover)
        self.assertTrue(signal.cpi_h2_clearly_above_2)
        self.assertTrue(signal.stabilize_underlying_around_2)
        self.assertEqual(signal.outlook_dissenters, ("다카타", "다무라"))
        self.assertIn("2% 목표", signal.outlook_dissent_view)

    def test_outlook_wording_dissent_is_separate_from_policy_dissent(self):
        signal = classify(
            self.mk(
                "Statement on Monetary Policy",
                "Takata opposed the description regarding the outlook for prices and Tamura "
                "opposed the description regarding the outlook for underlying inflation. "
                "Underlying inflation had already reached the price stability target.",
                source="Bank of Japan",
            )
        )
        self.assertIsNone(signal.dissent_direction)
        # Outlook wording dissent is not a dissent on the policy-rate vote.
        self.assertEqual(signal.dissenters, ())
        self.assertEqual(signal.outlook_dissenters, ("다카타", "다무라"))

    def test_verified_event_signal_has_complete_current_decision(self):
        signals = verified_event_signals(dt.datetime(2026, 9, 18, 13, 40, tzinfo=KST))
        self.assertEqual(len(signals), 1)
        signal = signals[0]
        self.assertAlmostEqual(signal.policy_rate, 1.25)
        self.assertEqual(signal.hike_bp, 25)
        self.assertEqual((signal.vote_for, signal.vote_against), (7, 2))
        self.assertEqual(signal.dissent_direction, "hold")
        self.assertEqual(signal.dissenters, ("아사다", "사토"))
        self.assertTrue(signal.expected_move)
        self.assertTrue(signal.hawkish_tail_50bp)
        self.assertTrue(signal.inflation_spillover)
        self.assertTrue(signal.cpi_h2_clearly_above_2)
        self.assertTrue(signal.stabilize_underlying_around_2)
        self.assertEqual(signal.outlook_dissenters, ("다카타", "다무라"))

    def test_older_market_path_cannot_roll_back_after_decision(self):
        stale = classify(
            Item(
                title="BOJ set to raise interest rates to 31-year high as inflation risks loom - Reuters",
                source="Reuters",
                link="https://example.com/stale",
                published=dt.datetime(2026, 9, 16, 11, 49, tzinfo=KST),
                description="The BOJ is expected to raise rates.",
            )
        )
        state = {
            "last_signal_key": "latest-decision",
            "last_alert_at_kst": "2026-09-18T13:00:00+09:00",
            "last_published_at_kst": "2026-09-18T12:01:00+09:00",
            "signature": {
                "event_type": "decision",
                "level": 1,
                "policy_rate": 1.25,
                "hike_bp": 25,
            },
        }
        ok, reason = should_alert(
            stale,
            state,
            dt.datetime(2026, 9, 18, 13, 40, tzinfo=KST),
        )
        self.assertFalse(ok)
        self.assertIn("오래된 보도", reason)

    def test_nikkei_currency_alliance_followup_is_not_new_event(self):
        signal = classify(
            Item(
                title="How the BOJ's rate hike became tangled in a 'currency alliance' with the US - Nikkei Asia",
                source="Nikkei Asia",
                link="https://example.com/nikkei-followup",
                published=dt.datetime(2026, 9, 19, 2, 3, tzinfo=KST),
                description="A follow-up analysis of the BOJ rate hike and the currency relationship with the US.",
            )
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.event_type, "market_path")

        conference = verified_press_conference_signals(
            dt.datetime(2026, 9, 18, 17, 24, tzinfo=KST)
        )[0]
        state = {
            "last_signal_key": conference.key,
            "last_alert_at_kst": "2026-09-18T17:24:07+09:00",
            "last_published_at_kst": "2026-09-18T15:49:00+09:00",
            "signature": signal_signature(conference),
        }
        ok, reason = should_alert(
            signal,
            state,
            dt.datetime(2026, 9, 20, 7, 39, tzinfo=KST),
        )
        self.assertFalse(ok)
        self.assertIn("오래된 보도", reason)

    def test_recent_market_path_without_material_policy_change_is_suppressed(self):
        signal = classify(
            Item(
                title="BOJ rate hike reverberates through yen markets - Nikkei Asia",
                source="Nikkei Asia",
                link="https://example.com/market-followup",
                published=dt.datetime(2026, 9, 18, 18, 10, tzinfo=KST),
                description="Investors continued to assess the BOJ interest rate outlook and market reaction.",
            )
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.event_type, "market_path")

        conference = verified_press_conference_signals(
            dt.datetime(2026, 9, 18, 17, 24, tzinfo=KST)
        )[0]
        state = {
            "last_signal_key": conference.key,
            "last_alert_at_kst": "2026-09-18T17:24:07+09:00",
            "last_published_at_kst": "2026-09-18T15:49:00+09:00",
            "signature": signal_signature(conference),
        }
        ok, reason = should_alert(
            signal,
            state,
            dt.datetime(2026, 9, 18, 19, 0, tzinfo=KST),
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "시장 정책경로 핵심 변화 없음")

    def test_financial_times_stale_decision_recap_is_suppressed(self):
        signal = classify(
            Item(
                title="Yen sinks after Bank of Japan raises rates to highest level since 1995 - Financial Times",
                source="Financial Times",
                link="https://news.google.com/rss/articles/example",
                published=dt.datetime(2026, 9, 19, 1, 28, 24, tzinfo=KST),
                description="The yen weakened after the Bank of Japan rate hike.",
            )
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.event_type, "decision")

        conference = verified_press_conference_signals(
            dt.datetime(2026, 9, 18, 17, 24, tzinfo=KST)
        )[0]
        state = {
            "last_signal_key": conference.key,
            "last_alert_at_kst": "2026-09-18T17:24:07+09:00",
            "last_published_at_kst": "2026-09-18T15:49:00+09:00",
            "signature": signal_signature(conference),
        }
        ok, reason = should_alert(
            signal,
            state,
            dt.datetime(2026, 9, 21, 1, 15, 43, tzinfo=KST),
        )
        self.assertFalse(ok)
        self.assertIn("오래된 보도", reason)

    def test_same_meeting_decision_recap_cannot_roll_back_press_conference(self):
        signal = classify(
            Item(
                title="Yen sinks after Bank of Japan raises rates to highest level since 1995 - Financial Times",
                source="Financial Times",
                link="https://www.ft.com/example",
                published=dt.datetime(2026, 9, 18, 18, 30, tzinfo=KST),
                description=(
                    "The Bank of Japan raised its policy rate to 1.25% in a 25 basis-point move "
                    "approved by a 7-2 vote."
                ),
            )
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.event_type, "decision")

        conference = verified_press_conference_signals(
            dt.datetime(2026, 9, 18, 17, 24, tzinfo=KST)
        )[0]
        state = {
            "last_signal_key": conference.key,
            "last_alert_at_kst": "2026-09-18T17:24:07+09:00",
            "last_published_at_kst": "2026-09-18T15:49:00+09:00",
            "signature": signal_signature(conference),
        }
        ok, reason = should_alert(
            signal,
            state,
            dt.datetime(2026, 9, 18, 18, 31, tzinfo=KST),
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "이미 반영한 동일 회의의 후속 결정 보도")

    def test_workflow_rechecks_remote_state_before_send(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github"
            / "workflows"
            / "boj-policy-lead-alert.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("Recheck latest BOJ state before Telegram send", workflow)
        self.assertIn("--guard-state /tmp/boj_remote_state.json", workflow)
        self.assertIn("|| 'main' }}", workflow)

    def test_only_main_push_can_trigger_live_boj_lane(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github" / "workflows" / "boj-policy-lead-alert.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("  push:\\n    # Live Telegram runs", workflow.replace("\n", "\\n"))
        self.assertIn("    branches:\n      - main\n    paths:", workflow)

    def test_workflow_renders_clean_clickable_links(self):
        workflow = (
            Path(__file__).resolve().parents[1]
            / ".github"
            / "workflows"
            / "boj-policy-lead-alert.yml"
        ).read_text(encoding="utf-8")
        from boj_policy_report import make_caption
        self.assertIn("make_caption(title,body,data,model)",workflow)
        self.assertIn('model.get("page_count")!=1',workflow)
        self.assertNotIn("/sendMediaGroup",workflow)
        self.assertIn("/sendDocument",workflow)
        payload={"signal":{"key":"test","event_type":"official_speech","source":"Bank of Japan"},"source_link":"https://www.boj.or.jp/example.pdf"}
        self.assertIn('<a href="https://www.boj.or.jp/example.pdf">원문</a>',make_caption("BOJ","본문",payload))
        payload["source_link"]="https://news.google.com/rss/articles/test"
        self.assertIn("보도 중계 링크",make_caption("BOJ","본문",payload))

    def test_provisional_statement_detail_does_not_alert_before_official_verification(self):
        signal = verified_event_signals(dt.datetime(2026, 9, 18, 14, 0, tzinfo=KST))[0]
        previous = signal_signature(signal)
        previous["outlook_dissenters"] = []
        previous["outlook_dissent_view"] = None
        state = {
            "last_signal_key": "older-provisional-key",
            "last_alert_at_kst": "2026-09-18T13:00:00+09:00",
            "last_published_at_kst": "2026-09-18T12:23:00+09:00",
            "signature": previous,
        }
        ok, reason = should_alert(
            signal,
            state,
            dt.datetime(2026, 9, 18, 14, 0, tzinfo=KST),
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "정책경로 실질 변화 없음")

    def test_official_verification_only_does_not_repeat_alert(self):
        official = classify(
            self.mk(
                "Statement on Monetary Policy",
                "The Bank will continue to raise the policy interest rate while examining the "
                "timing and pace. Price pressures have started to spill over into consumer prices.",
                source="Bank of Japan",
            )
        )
        previous = signal_signature(official)
        previous["official_statement_detail_verified"] = False
        state = {
            "last_signal_key": "provisional-key",
            "last_alert_at_kst": "2026-09-18T13:00:00+09:00",
            "last_published_at_kst": official.published.isoformat(),
            "signature": previous,
        }
        ok, reason = should_alert(
            official,
            state,
            dt.datetime(2026, 9, 18, 14, 0, tzinfo=KST),
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "정책경로 실질 변화 없음")

    def test_same_key_with_new_official_guidance_is_re_evaluated(self):
        base = classify(
            self.mk(
                "Statement on Monetary Policy",
                "The Bank will continue to raise the policy interest rate. "
                "The timing and pace will depend on economic and price risks. "
                "Financial conditions will remain accommodative.",
                source="Bank of Japan",
            )
        )
        self.assertTrue(base.official_statement_detail_verified)
        previous = signal_signature(base)
        previous["further_hikes"] = False
        previous["conditional_pace"] = False
        previous["accommodative"] = False
        state = {
            "last_signal_key": base.key,
            "last_alert_at_kst": "2026-09-18T13:00:00+09:00",
            "last_published_at_kst": base.published.isoformat(),
            "signature": previous,
        }
        ok, reason = should_alert(
            base,
            state,
            dt.datetime(2026, 9, 18, 14, 0, tzinfo=KST),
        )
        self.assertTrue(ok)
        self.assertIn("가이던스", reason)

    def test_same_signature_is_suppressed_inside_cooldown(self):
        signal = classify(
            self.mk(
                "BOJ raises interest rates to 1.25% in 25 basis-point move - Reuters",
                "The timing and pace will depend on the outlook.",
            )
        )
        state = {
            "last_signal_key": "different-key",
            "last_alert_at_kst": "2026-09-18T12:10:00+09:00",
            "signature": signal_signature(signal),
        }
        ok, reason = should_alert(
            signal,
            state,
            dt.datetime(2026, 9, 18, 13, 0, tzinfo=KST),
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "정책경로 실질 변화 없음")

    def test_official_statement_is_decision(self):
        signal = classify(
            self.mk(
                "Statement on Monetary Policy",
                source="Bank of Japan",
            )
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.event_type, "decision")


    def test_reuters_outlook_language_detects_hawkish_opposite_split(self):
        signal = classify(
            self.mk(
                "Investors react to BOJ raising interest rates to 31-year high - Reuters",
                "Asada and Sato opposed the hike and preferred to keep rates unchanged. "
                "Takata and Tamura opposed the outlook language from the opposite direction, "
                "arguing underlying inflation has already reached a level consistent with the 2 percent target.",
            )
        )
        self.assertIsNotNone(signal)
        self.assertEqual(signal.dissent_direction, "hold")
        self.assertEqual(signal.outlook_dissenters, ("다카타", "다무라"))
        self.assertIn("2% 목표", signal.outlook_dissent_view)

    def test_alert_shows_two_way_board_split_but_does_not_invent_assessment_vote(self):
        signal = verified_event_signals(
            dt.datetime(2026, 9, 18, 13, 0, tzinfo=KST)
        )[0]
        _title, body, _payload = build(
            signal,
            "test",
            dt.datetime(2026, 9, 18, 13, 0, tzinfo=KST),
            {},
        )
        self.assertIn("위원회 분열 구조", body)
        self.assertIn("완화파는 '지금은 동결'", body)
        self.assertIn("기조물가가 이미 2% 목표에 도달", body)
        self.assertIn("경제·물가 진단 별도 표결", body)
        self.assertIn("정책 7대2와 자동 동일시하지 않음", body)


    def test_oct30_hold_8_to_1_hawkish_dissent_and_inflation_target(self):
        item = Item(
            title="BOJ keeps interest rates steady, signals further hikes - Reuters",
            source="Reuters",
            link="https://www.reuters.com/world/asia-pacific/boj-keeps-interest-rates-steady-signals-further-rate-hikes-2026-10-30/",
            published=dt.datetime(2026, 10, 30, 12, 8, tzinfo=KST),
            description=(
                "The Bank of Japan held its short-term policy rate at 1.25% in an 8-1 vote "
                "to keep borrowing costs unchanged. Board member Hajime Takata dissented "
                "and called for a 0.25-percentage-point hike to 1.5%. "
                "The BOJ said underlying inflation had reached a level broadly consistent "
                "with its 2% target."
            ),
        )
        signal = classify(item)
        self.assertIsNotNone(signal)
        self.assertEqual(signal.event_type, "decision")
        self.assertTrue(signal.rate_unchanged)
        self.assertEqual(signal.policy_rate, 1.25)
        self.assertIsNone(signal.hike_bp)  # A dissenting proposal is not an executed hike.
        self.assertEqual((signal.vote_for, signal.vote_against), (8, 1))
        self.assertEqual(signal.dissent_direction, "hike")
        self.assertEqual(signal.dissenters, ("다카타",))
        self.assertTrue(signal.underlying_target_reached)
        title, body, _payload = build(
            signal, "새 정책금리 동결 결정", dt.datetime(2026, 10, 30, 12, 30, tzinfo=KST), {}
        )
        self.assertIn("0bp", body)
        self.assertIn("동결", body)
        self.assertIn("8대1", body)
        self.assertIn("매파 반대", body)
        self.assertIn("2% 목표", body)
        self.assertNotIn("이번 조정폭: +25bp", body)
        self.assertNotIn("1.25% → 1.50%", body)
        self.assertLessEqual(len(title + "\n\n" + body), 4096)

    def test_oct30_new_decision_is_alert_and_same_event_suppressed(self):
        prior = classify(Item(
            title="BOJ Governor Ueda says underlying inflation quite close to 2% target - Reuters",
            source="Reuters",
            link="https://www.reuters.com",
            published=dt.datetime(2026, 10, 19, 9, 17, tzinfo=KST),
            description="Ueda told parliament that underlying inflation was quite close to 2% target.",
        ))
        current = classify(Item(
            title="BOJ keeps interest rates steady at 1.25% - Reuters",
            source="Reuters",
            link="https://www.reuters.com",
            published=dt.datetime(2026, 10, 30, 12, 8, tzinfo=KST),
            description="The BOJ held its policy rate at 1.25% in an 8-1 vote. Takata dissented and called for a hike.",
        ))
        state = {
            "last_signal_key": prior.key,
            "last_alert_at_kst": "2026-10-19T09:34:33+09:00",
            "last_published_at_kst": "2026-10-19T09:17:00+09:00",
            "signature": signal_signature(prior),
        }
        now = dt.datetime(2026, 10, 30, 12, 30, tzinfo=KST)
        allowed, _reason = should_alert(current, state, now)
        self.assertTrue(allowed)
        state.update(
            last_signal_key=current.key,
            last_published_at_kst=current.published.isoformat(),
            last_alert_at_kst=now.isoformat(),
            signature=signal_signature(current),
        )
        allowed, reason = should_alert(current, state, now)
        self.assertFalse(allowed)
        self.assertIn("중복", reason)

    def test_hawkish_target_claim_is_not_confused_with_member_outlook_dissent(self):
        reported = classify(self.mk(
            "BOJ raises interest rates to 1.25% in 25 basis-point move - Reuters",
            "Takata and Tamura opposed the outlook wording, arguing underlying inflation "
            "has already reached a level consistent with the 2 percent target.",
        ))
        self.assertFalse(reported.underlying_target_reached)

    def test_unconfirmed_preview_is_not_official_target_achievement(self):
        anticipated = classify(Item(
            title="BOJ may signal underlying inflation reached 2% at policy meeting - Reuters",
            source="Reuters",
            link="https://www.reuters.com",
            published=dt.datetime(2026, 10, 29, 12, 0, tzinfo=KST),
            description="Sources say the BOJ may signal underlying inflation has reached the 2% target.",
        ))
        self.assertIsNotNone(anticipated)
        self.assertFalse(anticipated.underlying_target_reached)

    def test_official_boj_target_finding_is_distinct_from_aiming_to_stabilize(self):
        item = Item(
            title="Statement on Monetary Policy — official full text",
            source="Bank of Japan",
            link="https://www.boj.or.jp/en/",
            published=dt.datetime(2026, 10, 30, 12, 0, tzinfo=KST),
            description=(
                "The underlying inflation rate has reached a level broadly consistent with "
                "the 2 percent price stability target. The Bank will continue to raise "
                "the policy interest rate if the outlook is realized."
            ),
        )
        signal = classify(item)
        self.assertTrue(signal.underlying_target_reached)
        self.assertTrue(signal.official_statement_detail_verified)

    def test_hawkish_dissent_cannot_turn_hold_into_actual_25bp_increase(self):
        item = Item(
            title="BOJ holds rates steady at 1.25% after 8-1 vote - Reuters",
            source="Reuters",
            link="https://www.reuters.com",
            published=dt.datetime(2026, 10, 30, 12, 6, tzinfo=KST),
            description="The BOJ kept rates at 1.25%, while Takata dissented and sought a 25 basis-point hike to 1.5%.",
        )
        signal = classify(item)
        self.assertTrue(signal.rate_unchanged)
        self.assertIsNone(signal.hike_bp)
        self.assertEqual(signal.policy_rate, 1.25)


    def test_boj_title_only_rss_cannot_send_empty_decision(self):
        official = classify(Item(
            title="Statement on Monetary Policy",
            source="Bank of Japan",
            link="https://www.boj.or.jp/en/mopo/mpmdeci/",
            published=dt.datetime(2026, 10, 30, 12, 2, tzinfo=KST),
            description="",
        ))
        now = dt.datetime(2026, 10, 30, 13, 0, tzinfo=KST)
        ok, reason = should_alert(official, {}, now)
        self.assertFalse(ok)
        self.assertIn("핵심 수치 확보 전", reason)

    def test_same_day_title_only_alert_gets_labelled_as_fact_correction(self):
        prior = classify(Item(
            title="Statement on Monetary Policy",
            source="Bank of Japan",
            link="https://www.boj.or.jp/en/",
            published=dt.datetime(2026, 10, 30, 12, 2, tzinfo=KST),
            description="",
        ))
        complete = classify(Item(
            title="BOJ keeps interest rates steady at 1.25% - Reuters",
            source="Reuters",
            link="https://www.reuters.com",
            published=dt.datetime(2026, 10, 30, 12, 8, tzinfo=KST),
            description="The BOJ held the policy rate at 1.25% in an 8-1 vote.",
        ))
        state = {
            "last_signal_key": prior.key,
            "last_alert_at_kst": "2026-10-30T12:55:48+09:00",
            "last_published_at_kst": prior.published.isoformat(),
            "signature": signal_signature(prior),
        }
        ok, reason = should_alert(
            complete, state, dt.datetime(2026, 10, 30, 13, 0, tzinfo=KST)
        )
        self.assertTrue(ok)
        self.assertIn("핵심 수치 보완", reason)
        title, _body, _data = build(
            complete, reason, dt.datetime(2026, 10, 30, 13, 0, tzinfo=KST), {}
        )
        self.assertIn("핵심 수치 보완", title)

    def test_boj_october_outlook_pdf_source_is_recent_and_classifiable(self):
        from unittest.mock import patch
        import boj_policy_lead_alert as mod
        index = (
            '<a href="/en/mopo/outlook/g261030a.pdf">'
            "October 2026 (The Bank's View) [PDF]"
            "</a>"
        )
        outlook = (
            "The underlying inflation rate has reached a level broadly "
            "consistent with the 2 percent price stability target."
        )
        now = dt.datetime(2026, 10, 30, 13, 0, tzinfo=KST)
        with patch.object(mod, "fetch_text", return_value=(index, None)):
            with patch.object(mod, "_fetch_boj_document_text", return_value=(outlook, None)):
                items = mod.fetch_official_outlook_items(now)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].published.date(), dt.date(2026, 10, 30))
        signal = classify(items[0])
        self.assertEqual(signal.event_type, "decision")
        self.assertTrue(signal.underlying_target_reached)

    def test_2026_oct30_official_rss_pdf_uses_text_parser(self):
        from unittest.mock import patch
        import boj_policy_lead_alert as mod
        source = Item(
            title="Statement on Monetary Policy",
            source="Bank of Japan",
            link="https://www.boj.or.jp/en/mopo/mpmdeci/k261030a.pdf",
            published=dt.datetime(2026, 10, 30, 12, 2, tzinfo=KST),
            description="",
        )
        with patch.object(mod, "_fetch_boj_document_text", return_value=(
            "The Bank kept the policy rate at 1.25 percent.", None
        )) as pdf_fetch:
            result = mod.enrich_official_items([source], dt.datetime(
                2026, 10, 30, 13, 0, tzinfo=KST
            ))
        pdf_fetch.assert_called_once_with(source.link)
        self.assertIn("1.25 percent", result[0].description)


    def test_quarterly_outlook_charts_and_roster_do_not_create_fake_policy_votes(self):
        from boj_policy_lead_alert import extract_vote, extract_dissenters
        text = (
            "The 2026 Outlook Report Figure 5-1 shows GDP contribution. "
            "The policy board members include Asada, Sato, Takata, Tamura, "
            "Himino, Koeda, Masu and Uchida. "
            "The BOJ said underlying inflation had reached a level broadly "
            "consistent with its 2% target."
        )
        self.assertEqual(extract_vote(text), (None, None))
        self.assertEqual(extract_dissenters(text), ())
        source = Item(
            title="Outlook for Economic Activity and Prices — The Bank's View",
            source="Bank of Japan",
            link="https://www.boj.or.jp/en/mopo/outlook/g261030a.pdf",
            published=dt.datetime(2026, 10, 30, 12, 0, tzinfo=KST),
            description=text + " In the longer run, rapid economic growth could accelerate.",
        )
        signal = classify(source)
        self.assertIsNone(signal.policy_rate)
        self.assertIsNone(signal.hike_bp)
        self.assertIsNone(signal.vote_for)
        self.assertIsNone(signal.vote_against)
        self.assertEqual(signal.dissenters, ())
        self.assertEqual(signal.level, 1)
        self.assertTrue(signal.underlying_target_reached)

    def test_policy_vote_requires_voting_context_not_chart_reference(self):
        from boj_policy_lead_alert import extract_vote
        self.assertEqual(extract_vote("Figure 5-1 shows inflation. The vote was 8-1."), (8, 1))
        self.assertEqual(extract_vote("Figure 5-1 shows inflation."), (None, None))
        self.assertEqual(extract_vote("The policy decision passed by a 7-2 vote."), (7, 2))


    def test_boj_statement_percent_word_rate_is_extracted_without_using_forecast(self):
        from boj_policy_lead_alert import extract_boj_policy_rate
        source = (
            "The Bank will encourage the uncollateralized overnight call rate "
            "to remain at around 1.25 percent. Inflation is projected at 2.6 percent. "
            "The monetary policy decision was approved by an 8-1 vote."
        )
        self.assertEqual(extract_boj_policy_rate(source), 1.25)
        self.assertIsNone(extract_boj_policy_rate(
            "Underlying inflation is expected to rise to 2.6 percent."
        ))
        signal = classify(Item(
            title="Statement on Monetary Policy",
            source="Bank of Japan",
            link="https://www.boj.or.jp/en/mopo/mpmdeci/k261030a.pdf",
            published=dt.datetime(2026, 10, 30, 12, 2, tzinfo=KST),
            description=source,
        ))
        self.assertEqual(signal.policy_rate, 1.25)
        self.assertEqual((signal.vote_for, signal.vote_against), (8, 1))


    def test_sparse_official_outlook_uses_confirmed_reuters_hold_but_not_proposal(self):
        official = classify(Item(
            title="Outlook for Economic Activity and Prices — The Bank's View",
            source="Bank of Japan",
            link="https://www.boj.or.jp/en/mopo/outlook/g261030a.pdf",
            published=dt.datetime(2026, 10, 30, 12, 0, tzinfo=KST),
            description=(
                "The BOJ said underlying inflation had reached a level broadly "
                "consistent with the 2% target."
            ),
        ))
        reuters = classify(Item(
            title="BOJ keeps interest rates steady, signals more hikes - Reuters",
            source="Reuters",
            link="https://www.reuters.com",
            published=dt.datetime(2026, 10, 30, 12, 10, tzinfo=KST),
            description=(
                "The BOJ held its policy rate at 1.25%. "
                "Takata dissented and called for a 25 basis-point hike to 1.5%."
            ),
        ))
        self.assertTrue(reuters.rate_unchanged)
        self.assertIsNone(reuters.hike_bp)
        self.assertEqual(reuters.policy_rate, 1.25)
        merged = enrich_decision_context([official, reuters])[0]
        self.assertTrue(merged.rate_unchanged)
        self.assertEqual(merged.policy_rate, 1.25)
        self.assertIsNone(merged.hike_bp)
        self.assertEqual(merged.dissenters, ("다카타",))
        self.assertEqual(merged.dissent_direction, "hike")
        self.assertTrue(merged.underlying_target_reached)


    def test_first_screen_says_today_hold_but_later_hikes_conditional(self):
        item = Item(
            title="BOJ keeps interest rates steady, signals further hikes - Reuters",
            source="Reuters",
            link="https://www.reuters.com/world/asia-pacific/boj-keeps-interest-rates-steady-signals-further-rate-hikes-2026-10-30/",
            published=dt.datetime(2026, 10, 30, 12, 15, tzinfo=KST),
            description=(
                "The BOJ held its short-term policy rate at 1.25% in an 8-1 vote. "
                "Takata dissented and called for a 25 basis-point hike. "
                "The BOJ said underlying inflation had reached a level consistent with the 2% target "
                "and would continue to raise interest rates if the outlook was realised."
            ),
        )
        signal = classify(item)
        title, body, _ = build(
            signal, "새 정책 결정", dt.datetime(2026, 10, 30, 13, 0, tzinfo=KST), {}
        )
        lines = body.splitlines()
        self.assertIn("1.25% 동결", title)
        self.assertIn("추가 인상 가능성 유지", title)
        self.assertEqual(lines[0], "【한눈에 보기】")
        self.assertIn("오늘(확정) | 금리 1.25% 동결(0bp)", lines[1])
        self.assertIn("8대1", lines[1])
        self.assertIn("앞으로(조건부) | 추가 인상 가능성 유지", lines[2])
        self.assertIn("날짜·폭은 확정되지 않음", lines[2])
        self.assertIn("2% 목표", lines[3])
        self.assertIn("오늘 동결은 인하 전환이 아님", lines[4])
        self.assertIn("시장 영향(가능성)", lines[5])
        self.assertIn("USD/JPY 하락", lines[5])
        self.assertIn("실제 관측 | 발표 전후 비교 가능한 최신 시세 부족", body)
        self.assertNotIn("정책 7대2", body)
        self.assertIn("정책금리 표결(8대1)", body)
        self.assertLess(len(title + "\n\n" + body), 3950)

    def test_hold_without_explicit_future_guidance_does_not_claim_more_hikes(self):
        signal = classify(Item(
            title="BOJ keeps interest rates steady at 1.25% - Reuters",
            source="Reuters", link="https://www.reuters.com/",
            published=dt.datetime(2026, 10, 30, 12, 15, tzinfo=KST),
            description="The Bank of Japan held the policy rate at 1.25% in a vote.",
        ))
        title, body, _ = build(
            signal, "새 정책 결정", dt.datetime(2026, 10, 30, 13, 0, tzinfo=KST), {}
        )
        self.assertIn("다음 방향 확인 전", title)
        self.assertIn("다음 금리 방향은 아직 명시적으로 확인되지 않음", body.splitlines()[2])
        self.assertNotIn("오늘 동결은 인하 전환이 아님", body)
        self.assertNotIn("앞으로(조건부) | 추가 인상 가능성 유지", body)

    def test_parliament_speech_front_does_not_mislabel_as_new_rate_decision(self):
        signal = classify(Item(
            title="BOJ Governor Ueda says underlying inflation 'quite close' to 2% target - Reuters",
            source="Reuters",
            link="https://www.reuters.com/world/asia-pacific/boj-governor-ueda-says-underlying-inflation-quite-close-2-target-2026-10-19/",
            published=dt.datetime(2026, 10, 19, 9, 17, tzinfo=KST),
            description="Ueda told parliament that underlying inflation was quite close to 2%.",
        ))
        title, body, _ = build(
            signal, "새 정책경로 발언", dt.datetime(2026, 10, 19, 10, tzinfo=KST), {}
        )
        self.assertIn("정책경로 발언", title)
        self.assertIn("새 정책금리 결정 없음", body.splitlines()[1])
        self.assertNotIn("오늘(확정) | 금리 1.25% 동결", body)

    def test_old_quotes_do_not_show_fake_zero_percent_market_reaction(self):
        event_time = dt.datetime(2026, 10, 30, 13, tzinfo=KST)
        signal = classify(Item(
            title="BOJ keeps interest rates steady at 1.25% - Reuters",
            source="Reuters", link="https://www.reuters.com/",
            published=event_time,
            description="The BOJ kept interest rates unchanged at 1.25%.",
        ))
        _, body, _ = build(signal, "새 결정", event_time + dt.timedelta(minutes=10), {
            "event_time": event_time,
            "nikkei_event": {
                "change_pct": 0.0, "reference_price": 60000.0,
                "latest_price": 60000.0,
                "reference_epoch": 100, "latest_epoch": 100,
                "latest_time": event_time - dt.timedelta(minutes=3),
            },
        })
        self.assertIn("Nikkei 225: 발표 후 갱신된 유효 시세 확인 전", body)
        self.assertNotIn("Nikkei 225 +0.00%", body)
        self.assertIn("시세 부족", body)

    def test_larger_hike_possibility_alone_is_not_presented_as_enacted(self):
        signal = verified_press_conference_signals(
            dt.datetime(2026, 9, 18, 17, 20, tzinfo=KST)
        )[0]
        title, body, _ = build(
            signal, "기자회견", dt.datetime(2026, 9, 18, 17, 20, tzinfo=KST), {}
        )
        self.assertIn("새 정책금리 결정 없음", body.splitlines()[1])
        self.assertNotIn("오늘(확정) | 금리 +50bp 인상", body)
        self.assertIn("고정된 인상 간격", body)


    def test_completed_two_percent_finding_survives_later_conditional_rate_clause(self):
        from boj_policy_lead_alert import has_confirmed_underlying_target
        confirmed = Item(
            title="BOJ keeps interest rates steady - Reuters", source="Reuters",
            link="https://www.reuters.com",
            published=dt.datetime(2026, 10, 30, 12, 15, tzinfo=KST),
            description=(
                "The BOJ said underlying inflation had reached a level "
                "consistent with the 2% target and would continue to raise rates if needed."
            ),
        )
        forecast_only = Item(
            title="BOJ may signal underlying inflation at 2% target - Reuters",
            source="Reuters", link="https://www.reuters.com",
            published=confirmed.published,
            description=(
                "Sources say the BOJ may signal underlying inflation has reached "
                "the 2% target if more data supports it."
            ),
        )
        self.assertTrue(has_confirmed_underlying_target(confirmed, "decision"))
        self.assertFalse(has_confirmed_underlying_target(forecast_only, "decision"))


    def test_realistic_market_payload_stays_below_telegram_message_limit(self):
        signal = verified_event_signals(
            dt.datetime(2026, 9, 18, 13, 0, tzinfo=KST)
        )[0]
        event_time = dt.datetime(2026, 9, 18, 12, 23, tzinfo=KST)
        quote_time = event_time + dt.timedelta(minutes=15)
        move = lambda change: {
            "change_pct": change, "reference_price": 157.0,
            "latest_price": 157.4, "reference_epoch": 10,
            "latest_epoch": 15, "latest_time": quote_time,
        }
        market = {
            "event_time": event_time,
            "usd_jpy_event": move(0.3),
            "nikkei_event": move(-1.2),
            "nasdaq_future_event": move(-0.8),
            "usd_jpy": {
                "price": 157.45, "m15": 0.3, "m30": -0.2,
                "time": quote_time,
            },
            "nikkei": {
                "price": 61111.1, "change_pct": -1.2, "time": quote_time,
            },
            "nasdaq_future": {
                "price": 28888.8, "change_pct": -0.8, "time": quote_time,
            },
            "jgb2": {
                "value": 1.9, "date": "2026/09/17", "change_bp": 1.2,
                "note": "BOJ 회의 당시 거래 종가가 아니므로 장중 반응 판정에 사용하지 않음",
            },
            "fx_volatility_proxy": {"m15_abs": 0.3, "m30_abs": 0.4, "m60_abs": 0.5},
        }
        title, body, _ = build(
            signal, "의미 있는 정책 신호",
            event_time + dt.timedelta(minutes=30), market,
        )
        self.assertLessEqual(
            len(title + "\n\n" + body), 3880,
            "Telegram HTML markup requires margin inside the 4096-character limit",
        )
        self.assertIn("【한눈에 보기】", body)
        self.assertIn("원문:", body)


    def test_same_meeting_sparse_source_cannot_reverse_already_reported_guidance(self):
        from dataclasses import replace
        base = classify(Item(
            title="BOJ keeps interest rates steady at 1.25% - Reuters",
            source="Reuters", link="https://www.reuters.com/",
            published=dt.datetime(2026, 10, 30, 13, 0, tzinfo=KST),
            description="The Bank of Japan held the policy rate at 1.25% in an 8-1 vote.",
        ))
        verified = replace(
            base, key="previous-full-policy-outlook",
            official_statement_detail_verified=True,
            underlying_target_reached=True,
            further_hikes=True, conditional_pace=True, accommodative=True,
            cpi_h2_clearly_above_2=True, stabilize_underlying_around_2=True,
            inflation_upside=True, risk_channels=True,
        )
        state = {
            "last_signal_key": verified.key,
            "last_alert_at_kst": "2026-10-30T13:14:00+09:00",
            "last_published_at_kst": verified.published.isoformat(),
            "last_source": verified.source,
            "signature": signal_signature(verified),
        }
        # A different BOJ document from the *same meeting* simply omits
        # these statements. They have not been withdrawn.
        partial = replace(
            verified, key="other-document-with-fewer-fields",
            further_hikes=False, conditional_pace=False, accommodative=False,
            cpi_h2_clearly_above_2=False, stabilize_underlying_around_2=False,
            inflation_upside=False, risk_channels=False,

        )
        allowed, reason = should_alert(
            partial, state, dt.datetime(2026, 10, 30, 14, 0, tzinfo=KST)
        )
        self.assertFalse(allowed)
        self.assertEqual(reason, "정책경로 실질 변화 없음")

    def test_positive_new_official_guidance_can_still_alert(self):
        from dataclasses import replace
        prior = classify(Item(
            title="BOJ keeps interest rates steady at 1.25% - Reuters",
            source="Reuters", link="https://www.reuters.com/",
            published=dt.datetime(2026, 10, 30, 13, 0, tzinfo=KST),
            description="The BOJ held interest rates at 1.25% in an 8-1 vote.",
        ))
        prior = replace(prior, official_statement_detail_verified=True)
        later = replace(
            prior, key="confirmed-additional-hikes",
            further_hikes=True, conditional_pace=True,
        )
        state = {
            "last_signal_key": prior.key,
            "last_alert_at_kst": "2026-10-30T13:14:00+09:00",
            "last_published_at_kst": prior.published.isoformat(),
            "signature": signal_signature(prior),
        }
        allowed, reason = should_alert(
            later, state, dt.datetime(2026, 10, 30, 14, 0, tzinfo=KST)
        )
        self.assertTrue(allowed)
        self.assertIn("가이던스", reason)


    def test_second_boj_pdf_neutral_rate_mention_is_not_new_meeting(self):
        from dataclasses import replace
        old = classify(Item(
            title="Statement on Monetary Policy",
            source="Bank of Japan",
            link="https://www.boj.or.jp/en/mopo/mpmdeci/mpr_2026/k261030a.pdf",
            published=dt.datetime(2026, 10, 30, 13, 0, tzinfo=KST),
            description=(
                "The uncollateralized overnight call rate was held at 1.25 percent. "
                "The underlying inflation rate has reached the 2 percent target. "
                "The Bank will continue to raise interest rates while examining timing and pace."
            ),
        ))
        verified = replace(
            old, key="previously-delivered-both-facts",
            official_statement_detail_verified=True, policy_rate=1.25,
            rate_unchanged=True, vote_for=8, vote_against=1,
            underlying_target_reached=True, further_hikes=True,
            neutral_rate=False, inflation_spillover=False,
            cpi_h2_clearly_above_2=True, stabilize_underlying_around_2=True,
        )
        partial = replace(
            verified, key="same-meeting-different-pdf",
            further_hikes=False, conditional_pace=False,
            neutral_rate=True, inflation_upside=False,
        )
        state = {
            "last_signal_key": verified.key,
            "last_source": "Bank of Japan",
            "last_alert_at_kst": "2026-10-30T13:13:29+09:00",
            "last_published_at_kst": verified.published.isoformat(),
            "signature": signal_signature(verified),
        }
        allowed, reason = should_alert(
            partial, state, dt.datetime(2026, 10, 30, 14, tzinfo=KST)
        )
        self.assertFalse(allowed)
        self.assertIn("실질 변화 없음", reason)
        genuinely_new_vote = replace(partial, key="new-vote", vote_for=7, vote_against=2)
        allowed, reason = should_alert(
            genuinely_new_vote, state, dt.datetime(2026, 10, 30, 14, tzinfo=KST)
        )
        self.assertTrue(allowed)
        self.assertIn("표결", reason)


    def tamura_fixture(self, verified=True):
        return Item(
            title="Speech by Board Member TAMURA in Yamanashi",
            source="Bank of Japan",
            link="https://www.boj.or.jp/en/about/press/koen_2026/data/ko261126a1.pdf",
            published=dt.datetime(2026, 11, 26, 10, 0, tzinfo=KST),
            description=(
                "Given that financial conditions remain accommodative, I believe that the Bank "
                "needs to bring the policy interest rate to the neutral level soon. "
                "I believe that within a few months of each rate hike the Bank can make a reasonable assessment. "
                "Given that underlying CPI inflation in Japan is less firmly anchored at the 2 percent target, "
                "I believe the Bank is required to respond swiftly to signs of an upward deviation in prices, "
                "including by accelerating the pace of policy interest rate hikes. "
                "The neutral interest rate is most likely around 2 percent, and my view has not changed."
            ),
            body_verified=verified,
        )

    def test_tamura_original_attribution_condition_and_neutral_rate(self):
        signal = classify(self.tamura_fixture())
        self.assertEqual(signal.speaker, "다무라 나오키 위원")
        self.assertEqual(signal.event_type, "official_speech")
        self.assertEqual(signal.level, 2)
        self.assertTrue(signal.speech_conditional)
        self.assertTrue(signal.speech_verified)
        self.assertIsNone(signal.hike_bp)
        self.assertIsNone(signal.policy_rate)
        self.assertIsNone(signal.vote_for)
        self.assertTrue(any("기존 개인 견해 유지" in x and "2%" in x for x in signal.speech_evidence))
        title, body, payload = build(signal, "test", signal.published, {})
        self.assertIn("다무라 나오키 위원", title)
        self.assertIn("위원 개인 의견", body)
        self.assertIn("BOJ 전체 목표금리 아님", body)
        self.assertIn("ko261126a1.pdf", body)
        self.assertNotIn("조정폭 추가 확인", body)

    def test_tamura_headline_only_never_sends_and_legacy_665_deduplicates(self):
        item = self.tamura_fixture(False)
        from dataclasses import replace
        headline = classify(replace(
            item,
            title="BOJ's Tamura signals chance of faster-pace interest rate hikes - Reuters",
            source="Reuters", description="",
        ))
        allowed, reason = should_alert(headline, {}, item.published)
        self.assertFalse(allowed)
        self.assertIn("원문·핵심 조건 확인 대기", reason)
        state = {
            "last_title": "BOJ's Tamura signals chance of faster-pace interest rate hikes - Reuters",
            "last_source": "Reuters",
            "last_alert_at_kst": "2026-11-26T11:12:11+09:00",
            "last_published_at_kst": "2026-11-26T10:15:00+09:00",
            "last_signal_key": "c851b9e960f8a086abb0d89c",
            "signature": {"level": 2, "event_type": "market_path"},
        }
        allowed, reason = should_alert(classify(self.tamura_fixture()), state, dt.datetime(2026, 11, 26, 11, 20, tzinfo=KST))
        self.assertFalse(allowed)
        self.assertIn("동일 위원 발언", reason)

    def test_official_speech_landing_page_follows_pdf(self):
        from dataclasses import replace
        from unittest.mock import patch
        import boj_policy_lead_alert as mod
        item = replace(self.tamura_fixture(False), description="",
                       link="https://www.boj.or.jp/en/about/press/koen_2026/ko261126a.htm")
        landing = '<a href="data/ko261126a1.pdf">Full text</a>'
        with patch.object(mod, "fetch_text", return_value=(landing, None)), \
             patch.object(mod, "_fetch_boj_document_text", return_value=(self.tamura_fixture().description, None)) as pdf:
            rows = mod.enrich_official_items([item], item.published)
        self.assertTrue(rows[0].body_verified)
        self.assertTrue(rows[0].link.endswith("ko261126a1.pdf"))
        pdf.assert_called_once()
        self.assertEqual(classify(rows[0]).level, 2)

    def test_growth_acceleration_is_not_policy_evidence_and_invalid_rss_fails(self):
        import boj_policy_lead_alert as mod
        self.assertFalse(mod.member_policy_details("Economic growth may accelerate next year.")["facts"])
        with self.assertRaises(ValueError):
            mod.parse_rss("<html><title>Unavailable</title></html>")

    def test_delivery_receipt_and_uncertain_retry_state_machine(self):
        from dataclasses import asdict
        import tempfile
        from unittest.mock import patch
        import boj_policy_lead_alert as mod
        signal = classify(self.tamura_fixture())
        now = signal.published
        with tempfile.TemporaryDirectory() as d:
            paths = {name: Path(d) / (name + ".json") for name in
                     ("STATE", "DATA", "PENDING", "ATTEMPT", "CONFIRMED", "REJECTED")}
            with patch.multiple(mod, **paths):
                old = {"last_signal_key": "old", "signature": {"level": 1},
                       "last_title": "old decision", "last_published_at_kst": "2026-11-25T10:00:00+09:00"}
                mod.write_json_atomic(mod.STATE, old)
                mod.write_json_atomic(mod.DATA, {"signal": dict(asdict(signal), published=now.isoformat())})
                mod.write_json_atomic(mod.PENDING, {
                    "last_signal_key": signal.key, "last_title": signal.title,
                    "last_source": signal.source, "last_published_at_kst": now.isoformat(),
                    "signature": signal_signature(signal),
                })
                attempt = mod.prepare_delivery_attempt("test", "1", now)
                self.assertEqual(mod.load_state()["last_signal_key"], "old")
                self.assertFalse(should_alert(signal, mod.load_state(), now)[0])
                mod.finalize()
                self.assertEqual(mod.load_state()["last_signal_key"], "old")
                receipt = {"status": "confirmed", "lane": "boj_policy",
                           "bot_username": "khs8879887988798879_bot",
                           "attempt_id": attempt["attempt_id"], "signal_key": signal.key,
                           "confirmed_at_kst": now.isoformat(), "message_id": 123}
                for bad in (None, 0, True):
                    self.assertFalse(mod.valid_delivery_confirmation(dict(receipt, message_id=bad), attempt))
                self.assertFalse(mod.valid_delivery_confirmation(dict(receipt, signal_key="wrong"), attempt))
                mod.write_json_atomic(mod.CONFIRMED, receipt)
                mod.finalize()
                self.assertEqual(mod.load_state()["last_signal_key"], signal.key)
                self.assertEqual(mod.load_state()["last_delivery"]["message_id"], 123)
                self.assertFalse(mod.load_state()["unconfirmed_deliveries"])
                self.assertFalse(should_alert(signal, mod.load_state(), now)[0])
                mod.finalize()

    def test_explicit_rejection_retains_baseline_and_waits_before_retry(self):
        from dataclasses import asdict
        from unittest.mock import patch
        import tempfile
        import boj_policy_lead_alert as mod
        signal = classify(self.tamura_fixture())
        now = signal.published
        with tempfile.TemporaryDirectory() as d:
            paths = {name: Path(d) / (name + ".json") for name in
                     ("STATE", "DATA", "PENDING", "ATTEMPT", "CONFIRMED", "REJECTED")}
            with patch.multiple(mod, **paths):
                mod.write_json_atomic(mod.STATE, {"last_signal_key": "old", "signature": {"level": 1}})
                mod.write_json_atomic(mod.DATA, {"signal": dict(asdict(signal), published=now.isoformat())})
                attempt = mod.prepare_delivery_attempt("test", "1", now)
                mod.write_json_atomic(mod.REJECTED, {
                    "status": "rejected", "attempt_id": attempt["attempt_id"],
                    "event_id": attempt["event_id"], "error_code": 429,
                    "retry_not_before_kst": (now + dt.timedelta(minutes=5)).isoformat(),
                })
                mod.finalize()
                state = mod.load_state()
                self.assertEqual(state["last_signal_key"], "old")
                self.assertFalse(state["unconfirmed_deliveries"])
                self.assertFalse(should_alert(signal, state, now)[0])
                self.assertTrue(should_alert(signal, state, now + dt.timedelta(minutes=6))[0])
                mod.finalize()

    def test_inline_sender_compiles_and_persists_before_send(self):
        import textwrap
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/boj-policy-lead-alert.yml").read_text(encoding="utf-8")
        code = textwrap.dedent(workflow.split("python - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])
        compile(code, "<BOJ sender>", "exec")
        self.assertLess(code.index("prepare_delivery_attempt(run_id"), code.index("with urllib.request.urlopen(request"))
        self.assertIn("BOJ_DELIVERY_INTENT=stored", code)
        self.assertIn("valid_delivery_confirmation(confirmed, attempt)", code)



    def ueda_nov30_fixture(self, verified=True):
        return Item(
            title="Speech by Governor UEDA in Nagoya (Japan's Economy and Monetary Policy)",
            source="Bank of Japan",
            link="https://www.boj.or.jp/en/about/press/koen_2026/data/ko261130a1.pdf",
            published=dt.datetime(2026, 11, 30, 10, 5, tzinfo=KST),
            description=(
                "The Bank assesses that Japan's economy has recovered moderately. "
                "GDP growth decelerated due to temporary factors. "
                "The economic growth rate is likely to rise moderately from fiscal 2027 onward. "
                "There are delays in construction schedules arising from labor shortages. "
                "The rate of increase in the producer price index has continued to be high on a year-on-year basis, at around 7 percent. "
                "The rate of increase in the consumer price index (CPI) for all items excluding fresh food has accelerated to the range of 2.0-2.5 percent. "
                "The median of the forecasts of the Bank's nine Policy Board members projects a year-on-year rate of increase of 2.5 percent in the CPI for all items excluding fresh food for this fiscal year. "
                "There is a possibility that the monthly 4 figure for the CPI will surpass 3 percent toward the end of the fiscal year. "
                "The mechanism in which wages and prices rise in interaction with each other has been restored. "
                "Both sides have set out positive stances for next year's annual spring labor-management wage negotiations. "
                "This is the first time in several decades that people's inflation expectations have risen to 2 percent. "
                "The yen has recently depreciated and exchange rate developments are more likely to affect prices. "
                "It is necessary to pay attention to the profitability of such investment and to developments in financing. "
                "Regulations on data center construction in the United States could become a topic of discussion. "
                "The policy interest rate is currently around 1.25 percent. "
                "Real interest rates have remained at low levels, mainly in the short-term zone. "
                "Financial conditions have remained accommodative. "
                "Given that underlying CPI inflation is at a level that is generally consistent with the price stability target of 2 percent and financial conditions have been accommodative, the Bank will continue to raise the policy interest rate and adjust the degree of monetary accommodation. "
                "The Bank will consider the timing and pace of adjustment. "
                "Underlying CPI inflation has reached 2 percent, and it is necessary to pay attention to both upside and downside risks. "
                "The Bank will thoroughly analyze developments and make policy decisions as appropriate at each MPM, including the next meeting."
            ),
            body_verified=verified,
        )

    def test_ueda_governor_verified_speech_has_direction_conditions_and_numbers(self):
        from boj_policy_lead_alert import governor_speech_details
        item = self.ueda_nov30_fixture()
        speech = governor_speech_details(item.description)
        self.assertTrue(speech["next_meeting"])
        self.assertTrue(speech["target"])
        signal = classify(item)
        self.assertEqual(signal.speaker, "우에다 가즈오 총재")
        self.assertEqual(signal.event_type, "official_speech")
        self.assertTrue(signal.speech_verified)
        self.assertTrue(signal.further_hikes)
        self.assertTrue(signal.conditional_pace)
        self.assertTrue(signal.underlying_target_reached)
        self.assertIsNone(signal.policy_rate)
        self.assertIsNone(signal.hike_bp)
        self.assertIsNone(signal.vote_for)
        title, body, _ = build(signal, "기존 총재 연설 알림 핵심 내용 보완", item.published + dt.timedelta(minutes=5), {})
        self.assertIn("다음 회의 인상 가능성 강화", title)
        self.assertIn("기존 알림 정정·보완", title)
        self.assertIn("총재 공식 정책 설명", body)
        self.assertIn("현재 정책금리 1.25%", body)
        self.assertIn("생산자물가 전년 대비 약 7%", body)
        self.assertIn("2.0~2.5%", body)
        self.assertIn("회계연도 말 단월 CPI 3% 초과 가능성", body)
        self.assertIn("전망 중앙값 2.5%", body)
        self.assertIn("데이터센터 건설 규제", body)
        self.assertIn("다음 회의 인상 확약은 아님", body)
        self.assertIn("12월 1일", body)
        self.assertNotIn("위원 개인 의견", body)
        self.assertNotIn("조정폭 추가 확인", body)
        self.assertNotIn("다음 금리 방향은 아직 명시적으로 확인되지 않음", body)
        self.assertLess(len(title + body), 3880)

    def test_speech_readability_keeps_every_fact_and_unknown_future_fact(self):
        from dataclasses import replace
        from boj_policy_lead_alert import speech_readable_evidence
        item = self.ueda_nov30_fixture()
        signal = classify(item)
        facts = signal.speech_evidence
        self.assertEqual(len(facts), 20)
        unknown = "새로운 정책 관련 확인 사실 3.75% — 조건부 전망"
        current, rows = speech_readable_evidence(facts + (unknown,))
        rendered = "\n".join(current + rows)
        for fact in facts + (unknown,):
            self.assertEqual(rendered.count(fact), 1, fact)
        for section in ("금리 경로·금융환경", "물가·임금", "경기·투자·외부 위험", "추가 확인 내용"):
            self.assertIn(f"【{section}】", rendered)
        self.assertLess(sum(row.startswith("• ") for row in rows), len(facts))
        _, body, payload = build(replace(signal, speech_evidence=facts + (unknown,)), "test", item.published, {})
        for fact in facts + (unknown,):
            self.assertIn(fact, body)
        self.assertEqual(tuple(payload["signature"]["speech_evidence"]), facts + (unknown,))
        self.assertNotIn("근거 |", body)
        self.assertTrue(body.startswith("【핵심 판단】"))
        self.assertIn("【다음 확인 일정】", body)
        self.assertIn("【검증 상태】", body)
        self.assertLess(body.index("현재 정책금리"), body.index("【금리 경로·금융환경】"))

    def test_speech_readability_separates_event_from_latest_quotes(self):
        item = self.ueda_nov30_fixture()
        signal = classify(item)
        qtime = item.published + dt.timedelta(hours=4, minutes=15)
        now = qtime + dt.timedelta(minutes=5)
        def move(before, after, pct):
            return {"reference_price": before, "latest_price": after,
                    "change_pct": pct, "reference_epoch": 10, "latest_epoch": 15,
                    "latest_time": qtime}
        market = {
            "event_time": item.published,
            "usd_jpy_event": move(159.414, 159.524, .07),
            "nikkei_event": move(59796, 59880.84, .14),
            "nasdaq_future_event": move(27072, 27110.75, .14),
            "usd_jpy": {"price": 159.527, "m15": .01, "m30": .03, "time": qtime},
            "nikkei": {"price": 59880.84, "change_pct": 1.99, "time": qtime},
            "nasdaq_future": {"price": 27110, "change_pct": 1.29, "time": qtime},
            "jgb2": {"value": 1.761, "date": "2026/11/27", "change_bp": 1.4,
                     "note": "15시 종가 기준·다음 영업일 공개이므로 장중 반응 판정에 사용하지 않음"},
            "fx_volatility_proxy": {"m15_abs": .01, "m30_abs": .03, "m60_abs": .05},
        }
        title, body, payload = build(signal, "test", now, market)
        self.assertIn("【시장 영향·실제 반응】", body)
        self.assertIn("159.414 → 159.524", body)
        self.assertIn("【최신 시장 시세·시각】", body)
        self.assertIn("\n- USD/JPY 159.527", body)
        self.assertIn("\n- Nikkei 59880.84", body)
        self.assertIn("\n- NQ선물 27110.00", body)
        self.assertIn("JGB 2년물 1.761%", body)
        self.assertIn("60분 0.05%", body)
        self.assertIn("JYVIX: 자동 수치 미사용", body)
        self.assertIn("각 시세 관측 시각이 다르며 발언 단독 효과로 단정하지 않음", body)
        self.assertLess(len(title + "\n\n" + body), 3880)
        self.assertEqual(payload["market"], market)
        for fact in signal.speech_evidence:
            self.assertIn(fact, body)

    def government_notice_fixture(self):
        return Item(
            title="日銀、今月利上げ方針を政府に伝達", source="Kyodo",
            link="https://kumanichi.com/articles/2065678",
            published=dt.datetime(2026, 12, 6, 15, 11, tzinfo=KST),
            description="日銀が１７、１８日に開く次回の金融政策決定会合で、政策金利を現在の１・２５％程度から１・５％程度に引き上げる方針を政府に伝えたことが６日、分かった。市場の状況を見極めた上で最終判断する。",
            body_verified=True,
        )

    def test_government_notice_verified_not_actual_decision(self):
        item = self.government_notice_fixture()
        signal = classify(item)
        self.assertIsNotNone(signal)
        self.assertEqual(signal.event_type, "government_notice")
        self.assertEqual(signal.notice_meeting, "2026-12-18")
        self.assertEqual(signal.notice_current, 1.25)
        self.assertEqual(signal.notice_target, 1.5)
        self.assertIsNone(signal.policy_rate)
        self.assertIsNone(signal.hike_bp)
        self.assertIsNone(signal.vote_for)
        self.assertFalse(signal.official_statement_detail_verified)
        self.assertTrue(should_alert(signal, {"signature": {"level": 1, "event_type": "official_speech"}}, item.published)[0])
        title, body, payload = build(signal, "test", item.published, {})
        self.assertIn("정부에 금리 인상 방침 전달 보도", title)
        self.assertIn("12월 17~18일 회의에서 1.25% → 1.50% (+25bp)", body)
        self.assertIn("공식 결정·정부 승인 아님", body)
        self.assertIn("인상폭·표결 미확정", body)
        self.assertNotIn("오늘(확정)", body)
        self.assertIn("추정값 미사용", body)
        self.assertEqual(payload["signature"]["notice_target"], 1.5)
        self.assertLess(len(title + body), 3880)

    def test_government_notice_rejects_headline_future_denial_untrusted_and_expired(self):
        from dataclasses import replace
        item = self.government_notice_fixture()
        for bad in (
            replace(item, description="", body_verified=False),
            replace(item, body_verified=False),
            replace(item, source="Unknown"),
            replace(item, link="https://example.com/story"),
            replace(item, description=item.description.replace("伝えたことが", "伝える予定であることが")),
            replace(item, description=item.description + "日銀は報道を否定した。"),
            replace(item, description=item.description.replace("１・５％程度", "高い水準")),
            replace(item, published=dt.datetime(2026, 12, 19, 15, 11, tzinfo=KST)),
        ):
            self.assertIsNone(classify(bad), bad.description)
        signal = classify(item)
        self.assertFalse(should_alert(signal, {}, item.published + dt.timedelta(hours=13))[0])
        self.assertFalse(should_alert(signal, {}, item.published - dt.timedelta(minutes=1))[0])

    def test_government_notice_dedup_across_syndication_and_later_policy_event(self):
        from dataclasses import replace
        from boj_policy_lead_alert import delivery_event_id
        item = self.government_notice_fixture()
        signal = classify(item)
        other = classify(replace(item, link="https://news.livedoor.com/article/detail/32992497/",
                                 title="日銀、1.5％に今月利上げへ", published=item.published+dt.timedelta(minutes=26)))
        self.assertEqual(signal.key, other.key)
        self.assertEqual(delivery_event_id(signal), delivery_event_id(other))
        state = {"signature": {"event_type": "official_speech", "level": 1},
                 "government_notice_deliveries": {delivery_event_id(signal): {"receipt": {"status": "confirmed"}}}}
        self.assertFalse(should_alert(other, state, other.published)[0])
        pending = {"unconfirmed_deliveries": {delivery_event_id(signal): {"status": "unconfirmed"}}}
        self.assertFalse(should_alert(other, pending, other.published)[0])
        later = dt.datetime(2026, 12, 18, 12, 0, tzinfo=KST)
        decision = classify(Item("BOJ raises interest rates to 1.50% - Reuters", "Reuters",
                                  "https://www.reuters.com/", later,
                                  "The Bank of Japan raised rates by 25 basis points to 1.50%."))
        self.assertTrue(should_alert(decision, state, later)[0])

    def test_government_notice_source_recovery_requires_article_and_distinguishes_failure(self):
        import boj_policy_lead_alert as mod
        from unittest.mock import patch
        item = self.government_notice_fixture()
        now = item.published + dt.timedelta(hours=1)
        doc = '<article>共同通信 2026年12月6日 15時11分<p>' + item.description + '</p></article>'
        self.assertEqual(mod.notice_article_time(doc), item.published)
        self.assertEqual(mod.notice_article_time('<script>{"datePublished":"2026-12-06T15:11:00+09:00"}</script>'), item.published)
        self.assertEqual(mod.verified_notice_document("<h1>共同通信 日銀、政府に伝達</h1>"), "")
        def rss(*args):
            mod.SOURCE_HEALTH["rss_ok"] += 1
            return []
        with patch.dict(mod.SOURCE_HEALTH, {"rss_ok": 0}, clear=True), \
             patch.object(mod, "fetch_rss", side_effect=rss), \
             patch.object(mod, "fetch_text", return_value=(doc, None)):
            signals = mod.fetch_government_notices(now)
            self.assertEqual(len(signals), 1)
            self.assertEqual(signals[0].notice_target, 1.5)
            self.assertEqual(mod.SOURCE_HEALTH["notice_rss_ok"], 2)
            self.assertFalse(mod.government_notice_source_pending())
        with patch.dict(mod.SOURCE_HEALTH, {"rss_ok": 0}, clear=True), \
             patch.object(mod, "fetch_rss", return_value=[]), \
             patch.object(mod, "fetch_text", return_value=(None, "403")), \
             patch.object(mod, "record_source_failure"):
            self.assertEqual(mod.fetch_government_notices(now), [])
            self.assertTrue(mod.government_notice_source_pending())

    def test_government_notice_market_pricing_is_timestamped_not_trigger(self):
        from boj_policy_lead_alert import government_notice_pricing
        item = self.government_notice_fixture()
        signal = classify(item)
        doc = "次回会合（12月18日）で市場が見込む確率がいちばん高いのは利上げ（93.6%）です。現在の政策金利は1.25%です。最終取引：2026/12/04 17:59 JST 確率は市場金利を25bp刻みのシナリオに換算した推計です。"
        value = government_notice_pricing(doc, signal, item.published)
        self.assertEqual(value["probability"], 93.6)
        self.assertIn("2026-12-04 17:59", value["observed"])
        for bad in (doc.replace("12月18日", "1月18日"), doc.replace("12/04", "12/07"),
                    doc.replace("93.6%", "193.6%"), doc.replace("1.25%", "1.00%"),
                    doc.replace("12/04", "11/20"), doc.replace("25bp刻み", "")):
            self.assertIsNone(government_notice_pricing(bad, signal, item.published))
        stale_quote = {"change_pct": 0, "reference_price": 159, "latest_price": 159,
                       "reference_epoch": 1, "latest_epoch": 2, "latest_time": item.published-dt.timedelta(days=2)}
        _, body, _ = build(signal, "test", item.published, {"government_notice_pricing": value,
                                                           "event_time": item.published, "usd_jpy_event": stale_quote})
        self.assertIn("인상 확률 93.6%", body)
        self.assertIn("발표 후 갱신된 유효 시세 확인 전", body)
        self.assertNotIn("USD/JPY: +0.00%", body)

    def test_government_notice_readability_retains_all_facts_and_weekend_quote_times(self):
        from dataclasses import replace
        item = self.government_notice_fixture()
        signal = classify(item)
        signal = replace(signal, notice_evidence=signal.notice_evidence + (
            "실현 시 37년 만에 연 3회 인상", "새 보도 확인 사실 — 조건부 전망 유지",
        ))
        fx_time = dt.datetime(2026, 12, 5, 6, 55, tzinfo=KST)
        nikkei_time = dt.datetime(2026, 12, 4, 15, 45, tzinfo=KST)
        nq_time = dt.datetime(2026, 12, 5, 6, 59, tzinfo=KST)
        now = dt.datetime(2026, 12, 6, 16, 25, tzinfo=KST)
        market = {
            "event_time": item.published,
            "usd_jpy_event_error": "event reference too old",
            "nikkei_event_error": "event reference too old",
            "nasdaq_future_event_error": "event reference too old",
            "usd_jpy": {"price": 160.706, "m15": -.02, "m30": .01, "time": fx_time},
            "nikkei": {"price": 59944.73, "change_pct": -2.70, "time": nikkei_time},
            "nasdaq_future": {"price": 26937.75, "change_pct": -2.60, "time": nq_time},
            "jgb2": {"value": 1.862, "date": "2026/12/3", "change_bp": 1.1,
                     "note": "15시 종가 기준·다음 영업일 09:30 공개이므로 BOJ 직후 반응 판정에는 사용하지 않음"},
            "fx_volatility_proxy": {"m15_abs": .02, "m30_abs": .01, "m60_abs": .02},
            "government_notice_pricing": {"probability": 93.6, "observed": "2026-12-04 17:59 KST",
                                          "source": "MogWatch 시장금리 25bp 시나리오 추정",
                                          "url": "https://mogwatch.jp/v2/policy/jpy?tab=history"},
        }
        title, body, payload = build(signal, "test", now, market)
        for fact in signal.notice_evidence:
            self.assertEqual(body.count(fact), 1)
        self.assertEqual(body.count("1.25% → 1.50%"), 1)
        self.assertLess(body.index("93.6%"), body.index("【추가 보도 내용】"))
        self.assertEqual(body.count("기준시점 시세가 너무 오래돼 직접 비교 생략"), 1)
        self.assertIn("USD/JPY · Nikkei 225 · Nasdaq 100 선물", body)
        self.assertIn("160.706 | 12-05 06:55 · 보도 전", body)
        self.assertIn("59,944.73 (-2.70%) | 12-04 15:45 · 보도 전", body)
        self.assertIn("26,937.75 (-2.60%) | 12-05 06:59 · 보도 전", body)
        self.assertIn("15분 -0.02% / 30분 +0.01%", body)
        self.assertIn("15분 0.02% / 30분 0.01% / 60분 0.02%", body)
        self.assertIn("1.862% (직전 대비 +1.1bp) | 2026/12/3", body)
        self.assertIn(market["jgb2"]["note"], body)
        self.assertIn("JYVIX(엔화 변동성지수) 자동 수치 미사용", body)
        self.assertIn("원문:", body)
        self.assertIn(market["government_notice_pricing"]["url"], body)
        self.assertNotRegex(body, r"\d{4,}분 지연")
        self.assertNotIn("오늘(확정)", body)
        self.assertEqual(payload["market"], market)
        self.assertEqual(payload["signature"], signal_signature(signal))
        self.assertLess(len(title + body), 3880)

    def test_government_notice_readability_groups_only_identical_missing_reactions(self):
        from boj_policy_lead_alert import compact_notice_reactions, notice_quote_stamp
        item = self.government_notice_fixture()
        before = item.published - dt.timedelta(minutes=1)
        after = item.published + dt.timedelta(minutes=1)
        now = after + dt.timedelta(minutes=1)
        rows = [
            "- USD/JPY: +0.15% (159.000 → 159.239) · 엔화 약세",
            "- Nikkei 225: 이벤트 시점 대비 확인 불가 — 복수 시세원 값 불일치",
            "- Nasdaq 100 선물: 이벤트 시점 대비 확인 불가 — 시세원 응답 지연",
        ]
        self.assertEqual(compact_notice_reactions(rows), rows)
        self.assertIn("보도 전", notice_quote_stamp({"time": before}, item.published, now))
        self.assertIn("보도 후", notice_quote_stamp({"time": after}, item.published, now))
        self.assertIn("시각 불일치", notice_quote_stamp({"time": now+dt.timedelta(minutes=1)}, item.published, now))
        self.assertEqual(notice_quote_stamp({}, item.published, now), "시세 시각 미확인")

    def test_government_notice_confirmation_preserves_policy_baseline_and_receipt(self):
        import tempfile
        from dataclasses import asdict
        from unittest.mock import patch
        import boj_policy_lead_alert as mod
        item = self.government_notice_fixture()
        signal = classify(item)
        now = item.published
        with tempfile.TemporaryDirectory() as d:
            paths = {name: Path(d) / (name + ".json") for name in
                     ("STATE", "DATA", "PENDING", "ATTEMPT", "CONFIRMED", "REJECTED")}
            with patch.multiple(mod, **paths):
                old = {"last_signal_key": "old", "signature": {"level": 1, "event_type": "official_speech"},
                       "last_title": "old policy event", "last_delivery": {"status": "confirmed", "message_id": 684},
                       "superseded_delivery_receipts": {"683": {"status": "confirmed"}}}
                mod.write_json_atomic(mod.STATE, old)
                mod.write_json_atomic(mod.DATA, {"signal": dict(asdict(signal), published=now.isoformat())})
                mod.write_json_atomic(mod.PENDING, {"last_signal_key": signal.key, "last_title": signal.title,
                                      "last_published_at_kst": now.isoformat(), "signature": signal_signature(signal)})
                attempt = mod.prepare_delivery_attempt("test", "1", now)
                mod.finalize()
                self.assertFalse(mod.load_state().get("government_notice_deliveries"))
                self.assertFalse(should_alert(signal, mod.load_state(), now)[0])
                receipt = {"status": "confirmed", "lane": "boj_policy", "bot_username": "khs8879887988798879_bot",
                           "attempt_id": attempt["attempt_id"], "signal_key": signal.key,
                           "confirmed_at_kst": now.isoformat(), "message_id": 999}
                mod.write_json_atomic(mod.CONFIRMED, receipt)
                mod.finalize()
                state = mod.load_state()
                for key in old:
                    self.assertEqual(state[key], old[key])
                self.assertEqual(state["government_notice_deliveries"][mod.delivery_event_id(signal)]["receipt"], receipt)
                self.assertFalse(state["unconfirmed_deliveries"])
                self.assertFalse(should_alert(signal, state, now)[0])
                mod.finalize()

    def test_ueda_legacy_683_receipt_allows_one_material_correction_only(self):
        from dataclasses import replace
        item = self.ueda_nov30_fixture()
        signal = classify(item)
        now = item.published + dt.timedelta(hours=4)
        state = {
            "last_title": item.title, "last_source": "Bank of Japan",
            "last_signal_key": "9f6f17cf3c060c6a332d822a",
            "last_published_at_kst": item.published.isoformat(),
            "last_alert_at_kst": "2026-11-30T10:14:30+09:00",
            "signature": {"level": 1, "event_type": "official_speech", "further_hikes": False},
            "last_delivery": {"status": "confirmed", "message_id": 683,
                              "signal_key": "9f6f17cf3c060c6a332d822a"},
        }
        ok, reason = should_alert(signal, state, now)
        self.assertTrue(ok)
        self.assertIn("핵심 내용 보완", reason)
        self.assertFalse(should_alert(classify(replace(item, description="", body_verified=False)), state, now)[0])
        self.assertFalse(should_alert(signal, dict(state, last_delivery={}), now)[0])
        self.assertFalse(should_alert(signal, state, item.published + dt.timedelta(hours=13))[0])
        corrected = dict(state, signature=signal_signature(signal), last_signal_key=signal.key)
        self.assertFalse(should_alert(signal, corrected, now)[0])
        recap = classify(replace(item, source="Reuters", title="BOJ chief signals strong chance of December rate hike - Reuters"))
        self.assertFalse(should_alert(recap, corrected, now)[0])

    def test_governor_http_rss_landing_follows_https_pdf(self):
        from unittest.mock import patch
        from dataclasses import replace
        import boj_policy_lead_alert as mod
        item = replace(self.ueda_nov30_fixture(False), description="",
                       link="http://www.boj.or.jp/en/about/press/koen_2026/ko261130a.htm")
        landing = '<a href="data/ko261130a1.pdf">Full Text</a>'
        with patch.object(mod, "fetch_text", return_value=(landing, None)), \
             patch.object(mod, "_fetch_boj_document_text", return_value=(self.ueda_nov30_fixture().description, None)) as pdf:
            rows = mod.enrich_official_items([item], item.published)
        self.assertTrue(rows[0].body_verified)
        pdf.assert_called_once_with("https://www.boj.or.jp/en/about/press/koen_2026/data/ko261130a1.pdf")
        self.assertTrue(classify(rows[0]).further_hikes)

    def test_governor_economic_acceleration_is_not_rate_guidance(self):
        from boj_policy_lead_alert import governor_speech_details
        self.assertFalse(governor_speech_details("Economic growth may accelerate next year. The next meeting is in December.")["facts"])


    def test_new_guideline_title_actual_decision_not_reference(self):
        from boj_decision_documents import is_guideline_title, parse_guideline, parse_dec18_reuters
        self.assertTrue(is_guideline_title("Change in the Guideline for Money Market Operations [PDF]"))
        self.assertFalse(is_guideline_title("(Reference) Change in the Guideline for Money Market Operations (December 2026 MPM)"))
        doc=("December 18, 2026 Bank of Japan. At the Monetary Policy Meeting held today, "
             "the Policy Board of the Bank of Japan decided, by a 7-2 majority vote, to set the following guideline for money market operations. "
             "The Bank will encourage the uncollateralized overnight call rate to remain at around 1.5 percent. "
             "The interest rate applied to the complementary deposit facility (excluding required reserve balances) will be 1.5 percent. "
             "The basic loan rate applicable under the complementary lending facility will be 1.75 percent. "
             "The new guideline for money market operations will be effective from December 21, 2026. "
             "The Bank will continue to raise the policy interest rate and consider the timing and pace of adjustment. "
             "Voting for the action: UEDA Kazuo, HIMINO Ryozo, UCHIDA Shinichi, TAKATA Hajime, TAMURA Naoki, KOEDA Junko, and MASU Kazuyuki. "
             "Voting against the action: ASADA Toichiro and SATO Ayano.")
        d=parse_guideline(doc)
        self.assertEqual((d["rate"],d["vote_for"],d["vote_against"],d["deposit"],d["loan"]),(1.5,7,2,1.5,1.75))
        self.assertEqual(d["effective"],"2026-12-21")
        self.assertEqual(d["opponents"],["아사다","사토"])
        split=doc.replace("timing and pace","timing and \n2\n\fpace")
        self.assertTrue(parse_guideline(split)["conditional_pace"])
        self.assertIn("추가 인상 방향 유지; 시기·속도는 전망 실현 가능성과 위험에 따라 결정.",parse_guideline(split)["facts"])
        noisy=doc.replace("timing and pace","timing and 2 pace")+" CPI (all items less fresh food) has been at around 2.5 percent. The CPI is likely to accelerate to a level clearly above 2 percent. Global Al-related demand and the government's various measures. Producer price index crude oil depreciation of the yen."
        self.assertTrue(parse_guideline(noisy)["conditional_pace"])
        self.assertIn("신선식품 제외 소비자물가: 최근 약 2.5%.",parse_guideline(noisy)["facts"])
        from unittest.mock import patch
        import boj_policy_lead_alert as mod
        now=dt.datetime(2026,12,18,12,20,tzinfo=KST)
        item=mod.Item(title="Change in the Guideline for Money Market Operations",source="Bank of Japan",link="https://www.boj.or.jp/en/mopo/mpmdeci/mpr_2026/k261218a.pdf",published=now,description=noisy)
        with patch.object(mod,"_fetch_boj_document_text",return_value=(None,"unavailable")):
            sig=mod.structured_guideline(item,now)
        self.assertEqual(sig.level,1)
        self.assertTrue(sig.conditional_pace)

        self.assertIsNone(parse_guideline("Forecast: Bank may raise rates to 1.5 percent. Figure 7-2."))
        self.assertIsNone(parse_guideline(doc.replace("7-2 majority vote","7-1 majority vote")))
        wire="TOKYO, Dec 18. The Bank of Japan raised interest rates. The central bank raised its policy rate by 25 basis points to 1.5% in a 7-2 vote. Board members Asada and Sato dissented, calling to keep rates steady. A widely expected move."
        self.assertEqual(parse_dec18_reuters(wire)["old_rate"],1.25)
        self.assertIsNone(parse_dec18_reuters("The Bank of Japan is expected to raise its rate to 1.5% on Dec 18."))

    def test_png_chart_preserves_numeric_decision_and_rejects_stale_market(self):
        import tempfile
        from PIL import Image
        from boj_policy_report import chart_model, render, make_caption, multipart_document
        data={"signal":{"key":"dec18","event_type":"decision","policy_rate":1.5,"hike_bp":25,
                        "vote_for":7,"vote_against":2,"decision_details":{"verification":"official","old_rate":1.25,
                        "deposit":1.5,"old_deposit":1.25,"loan":1.75,"old_loan":1.5}},
              "market":{"event_time":"2026-12-18T12:00:46+09:00","usd_jpy_event":{"reference_price":161.5,
                        "latest_price":161.3,"change_pct":-0.1238,"reference_epoch":1,"latest_epoch":2,
                        "latest_time":"2026-12-18T12:00:00+09:00"}},
              "source_link":"https://www.boj.or.jp/test.pdf"}
        m=chart_model(data)
        self.assertEqual(m["headline"],"1.25% → 1.50% (+25bp)")
        self.assertEqual(m["charts"][0]["rows"],[["직전",1.25],["이번 결정",1.5]])
        self.assertEqual(m["charts"][1]["rows"],[["찬성",7],["반대",2]])
        self.assertEqual(len(m["charts"]),4)
        body="【정책경로】\n기조물가 2% 안정과 상방 위험 차단.\n【검증】\n반대 의견·시행일 보존.\n원문: https://www.boj.or.jp/test.pdf"
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"report.png"
            r=render(path,"BOJ 금리 결정",body,data)
            self.assertEqual(r["chart_count"],4)
            self.assertGreater(r["height"],800)
            with Image.open(path) as im:
                self.assertEqual(im.size,(1080,r["height"]))
                im.verify()
            payload,typ=multipart_document(123,make_caption("BOJ",body,data),path.read_bytes())
            self.assertIn(b'filename="BOJ_policy_report.png"',payload)
            self.assertIn(path.read_bytes(),payload)
            self.assertIn("multipart/form-data",typ)
        notice={"signal":{"key":"notice","event_type":"government_notice","notice_current":1.25,"notice_target":1.5}}
        self.assertIn("실제 정책 결정 아님",chart_model(notice)["stage"])
        speech={"signal":{"key":"speech","event_type":"official_speech","source":"BOJ","note":"조건부 인상"}}
        self.assertTrue(chart_model(speech)["flow"])
        self.assertFalse(chart_model(speech)["charts"])

    def test_png_confirmation_must_match_intent_and_recipient(self):
        from boj_policy_lead_alert import valid_delivery_confirmation
        attempt={"attempt_id":"test","signal_key":"k","png_sha256":"abc"}
        receipt={"status":"confirmed","lane":"boj_policy","bot_username":"khs8879887988798879_bot",
                 "attempt_id":"test","signal_key":"k","message_id":123,
                 "confirmed_at_kst":"2026-12-18T12:30:00+09:00"}
        self.assertFalse(valid_delivery_confirmation(receipt,attempt))
        receipt.update(png_sha256="abc",chat_verified=True,document_file_id="fixture",document_size=1234)
        self.assertTrue(valid_delivery_confirmation(receipt,attempt))
        self.assertFalse(valid_delivery_confirmation(dict(receipt,png_sha256="other"),attempt))
        self.assertFalse(valid_delivery_confirmation(dict(receipt,chat_verified=False),attempt))
        self.assertFalse(valid_delivery_confirmation(dict(receipt,message_id=0),attempt))



    def test_dec18_context_is_dated_verified_and_not_a_market_probability(self):
        from boj_decision_documents import dec18_context, decision_context_lines, parse_official_board_term
        when=dt.datetime(2026,12,18,0,0,tzinfo=KST)
        data={"verification":"official","old_rate":1.25,"rate":1.5,"vote_for":7,"vote_against":2}
        context=dec18_context(when,data)
        self.assertEqual(context["poll"]["hike_total"],70)
        self.assertEqual(context["poll"]["yearend_new"],2.0)
        self.assertEqual(context["history"]["rows"],[["01-23",.75],["06-16",1.0],["09-18",1.25],["12-18",1.5]])
        self.assertEqual([r["end"] for r in context["terms"][:2]],["2027-07-23"]*2)
        body="\n".join(decision_context_lines(context,1.5))
        for phrase in ("70/70명(100%)","시장 내재확률 아님","7:2 → 5:4","18/31명(58.1%)","17/31명(54.8%)","11:59","161.40","누적 +75bp"):
            self.assertIn(phrase,body)
        self.assertFalse(dec18_context(when+dt.timedelta(days=1),data))
        self.assertFalse(dec18_context(when,dict(data,verification="wire")))
        self.assertFalse(dec18_context(when,dict(data,rate=1.75)))
        self.assertEqual(parse_official_board_term("Present Term of Office <br> from July 24, 2022 to July 23, 2027"),
                         {"start":"2022-07-24","end":"2027-07-23"})
        self.assertIsNone(parse_official_board_term("Term ends July 2027"))

    def test_dec18_context_supplement_once_requires_confirmed_receipt(self):
        from dataclasses import replace
        from boj_decision_documents import dec18_context
        import boj_policy_lead_alert as mod
        now=dt.datetime(2026,12,18,12,40,tzinfo=KST)
        item=mod.Item("Statement on Monetary Policy — official full text","Bank of Japan",
                      "https://www.boj.or.jp/en/mopo/mpmdeci/mpr_2026/k261218a.pdf",now,
                      "The Bank will encourage the uncollateralized overnight call rate to remain at around 1.5 percent.")
        base=classify(item)
        details={"verification":"official","old_rate":1.25,"rate":1.5,"vote_for":7,"vote_against":2,
                 "facts":["기조물가 2% 안정"]}
        old=replace(base,key="old-dec18",level=1,policy_rate=1.5,hike_bp=25,vote_for=7,vote_against=2,
                    official_statement_detail_verified=True,decision_details=details)
        new=replace(old,key="new-dec18",expected_move=True,decision_details={**details,"policy_context":dec18_context(now,details)})
        state={"last_signal_key":old.key,"last_title":old.title,"last_published_at_kst":now.isoformat(),
               "last_alert_at_kst":now.isoformat(),"last_source":old.source,"signature":signal_signature(old),
               "last_delivery":{"status":"confirmed","signal_key":old.key,"message_id":123}}
        ok,reason=should_alert(new,state,now)
        self.assertTrue(ok)
        self.assertIn("위원 임기",reason)
        self.assertFalse(should_alert(new,dict(state,last_delivery={}),now)[0])
        self.assertFalse(should_alert(new,dict(state,last_delivery={"status":"confirmed","signal_key":"wrong","message_id":123}),now)[0])
        self.assertFalse(should_alert(new,dict(state,last_signal_key=new.key,signature=signal_signature(new)),now)[0])
        self.assertFalse(should_alert(new,dict(state,unconfirmed_deliveries={mod.delivery_event_id(new):{"status":"unconfirmed"}}),now)[0])
        self.assertFalse(should_alert(new,state,now+dt.timedelta(hours=73))[0])

    def test_context_charts_are_actual_vs_survey_and_reaction_not_event_returns(self):
        from boj_decision_documents import dec18_context
        from boj_policy_report import chart_model
        when=dt.datetime(2026,12,18,0,0,tzinfo=KST)
        detail={"verification":"official","old_rate":1.25,"rate":1.5,"vote_for":7,"vote_against":2}
        detail["policy_context"]=dec18_context(when,detail)
        model=chart_model({"signal":{"key":"context","event_type":"decision","policy_rate":1.5,
                           "hike_bp":25,"vote_for":7,"vote_against":2,"decision_details":detail}})
        charts={c["title"]:c for c in model["charts"]}
        self.assertEqual(charts["2026년 실제 정책금리 경로"]["rows"][-1],["12-18",1.5])
        self.assertEqual(charts["시장 조사 예상 대비 실제"]["rows"],[["예상",1.5],["실제",1.5]])
        self.assertEqual(charts["2027년 말 금리 전망 수정"]["rows"],[["11월 조사",1.75],["12월 조사",2.]])
        self.assertEqual(charts["위원 인선 관련 전문가 조사"]["rows"][0][1],58.06)
        self.assertEqual(charts["Reuters 보도상 엔화 강세폭"]["rows"],[["장초",.3],["11:59",.1]])
        self.assertNotIn("자료 공개 이후 시장 반응",charts)



    def test_mobile_report_replays_delivered_dec18_full_body_and_all_charts(self):
        import json
        import os
        import tempfile
        from PIL import Image
        from boj_policy_pages import render_pages, verified_pages, validate_layout, plan_blocks, multipart_pages, verify_page_receipts
        from boj_policy_report import chart_model, font, make_caption
        from boj_policy_lead_alert import valid_delivery_confirmation
        fixture_path=Path(__file__).resolve().parent/"fixtures"/"boj_dec18_mobile_replay.json"
        fixture=json.loads(fixture_path.read_text(encoding="utf-8"))
        body,data,title=fixture["body"],fixture["data"],fixture["title"]
        expected=chart_model(data)
        self.assertEqual(len(expected["charts"]),10)
        self.assertEqual(len(body.splitlines()),115)
        with tempfile.TemporaryDirectory() as d:
            directory=Path(d)
            if os.getenv("GITHUB_EVENT_NAME")=="pull_request":
                directory=Path("out/boj_mobile_preview")
            model=render_pages(directory,title,body,data,expected,font)
            self.assertGreaterEqual(model["page_count"],3)
            self.assertLessEqual(model["page_count"],10)
            self.assertEqual(model["chart_count"],10)
            self.assertTrue(all(p["width"]==1080 and p["height"]<=2240 for p in model["pages"]))
            self.assertEqual(sorted(c for p in model["pages"] for c in p["chart_ids"]),list(range(10)))
            ids={i for p in model["pages"] for i in p["line_ids"]}
            self.assertEqual(ids|{int(k) for k in model["aliases"]},{i for i,line in enumerate(body.splitlines()) if line.strip()})
            self.assertTrue(model["aliases"])
            self.assertEqual(model["pages"][0]["line_ids"][0],0)
            for page in model["pages"]:
                with Image.open(directory/page["name"]) as im:
                    self.assertEqual(im.size,(1080,page["height"]))
                    im.verify()
            if os.getenv("GITHUB_EVENT_NAME")=="pull_request":
                (directory/"layout_manifest.json").write_text(json.dumps(model,ensure_ascii=False,indent=2),encoding="utf-8")
            _,contents=verified_pages(directory,model,body,data,expected)
            method,request,ctype=multipart_pages(123,make_caption(title,body,data),model,contents)
            self.assertEqual(method,"sendMediaGroup")
            self.assertIn(b'"type": "document"',request)
            self.assertIn(b"attach://page1",request)
            self.assertTrue(ctype.startswith("multipart/form-data"))
            responses=[{"chat":{"id":123},"message_id":i+1,"media_group_id":"test_group",
                        "document":{"file_name":p["name"],"file_size":p["size"],"file_id":f"file{i}"}}
                       for i,p in enumerate(model["pages"])]
            receipts=verify_page_receipts(responses,123,model)
            manifest=[{k:p[k] for k in ("name","sha256","size")} for p in model["pages"]]
            attempt={"attempt_id":"mobile","signal_key":data["signal"]["key"],"png_sha256":model["sha256"],"png_pages":manifest}
            confirmed={"status":"confirmed","lane":"boj_policy","bot_username":"khs8879887988798879_bot",
                       "attempt_id":"mobile","signal_key":data["signal"]["key"],"message_id":receipts[0]["message_id"],
                       "confirmed_at_kst":"2026-12-18T12:50:00+09:00","chat_verified":True,
                       "png_sha256":model["sha256"],"document_file_id":receipts[0]["document_file_id"],
                       "document_size":sum(p["size"] for p in receipts),"document_pages":receipts}
            self.assertTrue(valid_delivery_confirmation(confirmed,attempt))
            self.assertFalse(valid_delivery_confirmation(dict(confirmed,document_pages=receipts[:-1]),attempt))
            self.assertFalse(valid_delivery_confirmation(dict(confirmed,document_pages=receipts[::-1]),attempt))
            with self.assertRaises(RuntimeError): verify_page_receipts(responses[:-1],123,model)
            with self.assertRaises(RuntimeError): verify_page_receipts(responses,124,model)
            with self.assertRaises(RuntimeError): verify_page_receipts(responses[::-1],123,model)
            with self.assertRaises(RuntimeError): validate_layout(model,body+"\n추가 내용",data,expected)
            # A manifest must not be accepted if it silently loses a body line or chart.
            from copy import deepcopy
            damaged=deepcopy(model);damaged["pages"][0]["line_ids"].pop()
            with self.assertRaises(RuntimeError): validate_layout(damaged,body,data,expected)
            damaged=deepcopy(model);p=next(p for p in damaged["pages"] if p["chart_ids"]);p["chart_ids"].pop()
            with self.assertRaises(RuntimeError): validate_layout(damaged,body,data,expected)
            print("BOJ_MOBILE_REPLAY_QUALITY",json.dumps({"page_count":model["page_count"],"chart_count":10,
                  "body_nonblank":len(ids)+len(model["aliases"]),"duplicate_lines_merged":len(model["aliases"]),
                  "max_height":model["height"]},ensure_ascii=False))

    def test_mobile_single_page_and_short_speech_use_one_document(self):
        import tempfile
        from boj_policy_pages import render_pages, multipart_pages, verified_pages, verify_page_receipts
        from boj_policy_report import chart_model, font
        data={"signal":{"key":"speech","event_type":"official_speech","source":"Bank of Japan","note":"조건부 인상"},
              "next_official_check":"다음 회의"}
        body="【핵심 판단】\n추가 인상은 조건부."
        with tempfile.TemporaryDirectory() as d:
            expected=chart_model(data)
            model=render_pages(d,"BOJ | 짧은 발언",body,data,expected,font)
            self.assertEqual(model["page_count"],1)
            _,contents=verified_pages(d,model,body,data,expected)
            method,request,_=multipart_pages(123,"본문",model,contents)
            self.assertEqual(method,"sendDocument")
            self.assertIn(b'filename="boj_policy_report_01.png"',request)
            p=model["pages"][0]
            receipt={"chat":{"id":123},"message_id":1,"document":{"file_name":p["name"],"file_size":p["size"],"file_id":"file"}}
            self.assertEqual(len(verify_page_receipts(receipt,123,model)),1)



    def test_dec18_conference_verified_recovery_keeps_meeting_and_speech_separate(self):
        from unittest.mock import patch
        import boj_policy_lead_alert as mod
        from boj_policy_report import chart_model
        now=dt.datetime(2026,12,18,16,40,tzinfo=KST)
        with patch.object(mod,"fetch_text",return_value=(None,"blocked")), \
             patch.object(mod,"record_source_failure") as failed, \
             patch.dict(mod.SOURCE_HEALTH,{},clear=True):
            sig=mod.dec18_conference_signal(now)
            self.assertIsNotNone(sig)
            self.assertEqual(mod.SOURCE_HEALTH["dec18_conference_reviewed_recovery"],1)
            self.assertNotIn("dec18_conference_live_ok",mod.SOURCE_HEALTH)
            self.assertTrue(failed.called)
            self.assertIsNone(mod.dec18_conference_signal(mod.DEC18_CONF_PUBLISHED-dt.timedelta(seconds=1)))
            self.assertIsNone(mod.dec18_conference_signal(mod.DEC18_CONF_PUBLISHED+dt.timedelta(hours=13)))
        self.assertEqual(sig.event_type,"press_conference")
        self.assertEqual(sig.speech_event,"기자회견")
        self.assertEqual(sig.published,mod.DEC18_CONF_PUBLISHED)
        self.assertEqual(sig.level,1)
        self.assertTrue(sig.conditional_pace)
        self.assertIsNone(sig.policy_rate)
        self.assertIsNone(sig.hike_bp)
        self.assertIsNone(sig.vote_for)
        self.assertFalse(sig.official_statement_detail_verified)
        state={"last_signal_key":"morning","last_published_at_kst":"2026-12-18T00:00:00+09:00",
               "last_alert_at_kst":"2026-12-18T12:49:35+09:00",
               "signature":{"event_type":"decision","policy_rate":1.5}}
        self.assertTrue(mod.should_alert(sig,state,now)[0])
        duplicate=dict(state,last_published_at_kst=sig.published.isoformat(),signature=mod.signal_signature(sig))
        self.assertFalse(mod.should_alert(sig,duplicate,now)[0])
        self.assertFalse(mod.should_alert(sig,dict(state,unconfirmed_deliveries={mod.delivery_event_id(sig):{}}),now)[0])
        title,body,data=mod.build(sig,"후속 회견",now,{})
        self.assertIn("총재 기자회견",title)
        self.assertIn("새 금리 결정 없음",body)
        self.assertIn("전체 본문 확인 불완전",body)
        self.assertIn("12월 21일",body)
        self.assertIn("제공 메모",body)
        self.assertIn("1.1~2.5%",body)
        self.assertIn("차입비용 상승",body)
        self.assertNotIn("오늘(확정) | 금리",body)
        chart=next(c for c in chart_model(data)["charts"] if "중립금리" in c["title"])
        self.assertEqual(chart["rows"],[["추정 하단",1.1],["현재 정책금리",1.5],["추정 상단",2.5]])
        self.assertIn("수정 범위",chart["note"])

    def test_dec18_conference_requires_substantive_quote_and_marks_early_fetch_failure(self):
        from unittest.mock import patch
        import boj_policy_lead_alert as mod
        self.assertFalse(mod.parse_ueda_conference_facts("Ueda will hold a news conference at 3:30."))
        before=dt.datetime(2026,12,18,16,5,tzinfo=KST)
        with patch.object(mod,"fetch_text",return_value=(None,"blocked")), \
             patch.dict(mod.SOURCE_HEALTH,{},clear=True):
            self.assertIsNone(mod.dec18_conference_signal(before))
            self.assertEqual(mod.SOURCE_HEALTH["dec18_conference_pending"],1)



    def test_production_single_sheet_preserves_both_delivered_reports(self):
        import hashlib
        import json
        import os
        import tempfile
        from unittest.mock import patch
        from PIL import Image
        import boj_policy_report as report
        from boj_policy_pages import multipart_pages, verify_page_receipts, source_links
        base=Path(__file__).resolve().parent/"fixtures"
        for filename,name,chart_count in (
            ("boj_dec18_mobile_replay.json","decision",10),
            ("boj_dec18_conference_single_replay.json","conference",2),
        ):
            fixture=json.loads((base/filename).read_text(encoding="utf-8"))
            title,body,data=fixture["title"],fixture["body"].strip(),fixture["data"]
            if name=="conference":
                self.assertEqual(hashlib.sha256(body.encode()).hexdigest(),"e1cf61f07f14cbde3a2183c0483ba31a61d4447c07e702dff86863d087ade461")
            with tempfile.TemporaryDirectory() as d:
                folder=Path(d)
                if os.getenv("GITHUB_EVENT_NAME")=="pull_request":
                    folder=Path("out/boj_single_preview")/name
                    folder.mkdir(parents=True,exist_ok=True)
                (folder/"boj_policy_lead_alert.json").write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
                (folder/"boj_policy_lead_alert.md").write_text(body,encoding="utf-8")
                (folder/"boj_policy_lead_alert_title.txt").write_text(title,encoding="utf-8")
                with patch.object(report,"OUT",folder),patch.object(report,"MODEL",folder/"boj_policy_report_chart.json"):
                    model=report.prepare()
                    self.assertEqual(model["layout_version"],3)
                    self.assertEqual(model["page_count"],1)
                    self.assertEqual(model["chart_count"],chart_count)
                    self.assertEqual(model["body_font_px"],34)
                    page=model["pages"][0]
                    self.assertEqual(set(page["line_ids"])|{int(k) for k in model["aliases"]},
                                     {i for i,l in enumerate(body.splitlines()) if l.strip()})
                    self.assertEqual(sorted(page["chart_ids"]),list(range(chart_count)))
                    self.assertEqual(model["source_links"],source_links(body,data))
                    self.assertLess(model["height"],9623 if name=="decision" else 6000)
                    self.assertEqual(len(list(folder.glob("boj_policy_report_*.png"))),1)
                    with Image.open(folder/page["name"]) as im:
                        self.assertEqual(im.size,(1080,model["height"]))
                        im.verify()
                    _,contents=report.verified_png()
                    caption=report.make_caption(title,body,data,model)
                    for link in model["source_links"]:
                        from html import escape
                        self.assertIn(escape(link,quote=True),caption)
                    method,req,_=multipart_pages(123,caption,model,contents)
                    self.assertEqual(method,"sendDocument")
                    self.assertNotIn(b"attach://page2",req)
                    receipt={"chat":{"id":123},"message_id":1,"document":{"file_name":page["name"],"file_size":page["size"],"file_id":"file"}}
                    self.assertEqual(len(verify_page_receipts(receipt,123,model)),1)
                    damaged=bytearray(contents[0]);damaged[-1]^=1
                    (folder/page["name"]).write_bytes(damaged)
                    with self.assertRaises(RuntimeError):report.verified_png()
                    (folder/page["name"]).write_bytes(contents[0])
                    print("BOJ_SINGLE_SHEET_REPLAY",json.dumps({"report":name,"height":model["height"],"pages":1,
                          "charts":chart_count,"body_lines":len(page["line_ids"])+len(model["aliases"]),
                          "source_count":len(model["source_links"])},ensure_ascii=False))



if __name__ == "__main__":
    unittest.main()
