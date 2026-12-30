#!/usr/bin/env python3
import importlib.util
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "scripts" / "apple_kparts_margin_watch.py"
spec = importlib.util.spec_from_file_location("apple_kparts_margin_watch", MODULE_PATH)
m = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(m)


class AppleKPartsMarginWatchTests(unittest.TestCase):
    def test_baseline_revisions(self):
        self.assertAlmostEqual(m.BASELINE["lg_display_revision_pct"], -40.1, places=1)
        self.assertAlmostEqual(m.BASELINE["lg_innotek_revision_pct"], -51.8, places=1)

    def test_fx_buckets(self):
        self.assertEqual(m._fx_bucket(-2.9), "normal")
        self.assertEqual(m._fx_bucket(-3.1), "yellow")
        self.assertEqual(m._fx_bucket(-5.1), "orange")

    def test_lginnotek_explicit_revision(self):
        blob = (
            "LG이노텍 3분기 영업이익은 1501억원으로 전망했다. "
            "기존 추정치 대비 영업이익을 53.6% 하향 조정했다."
        )
        rows = m._extract_revision(blob)
        self.assertTrue(any(r["company"] == "LG이노텍" and r["revision_pct"] == -53.6 for r in rows))

    def test_semco_plus9_is_not_alert_threshold(self):
        blob = (
            "삼성전기 3분기 영업이익 6500억원으로 시장 컨센서스와 기존 추정치를 약 9% 상회한다."
        )
        rows = m._extract_revision(blob)
        self.assertTrue(any(r["company"] == "삼성전기" and r["revision_pct"] == 9.0 for r in rows))
        self.assertEqual(m._revision_stage(9.0), 0)

    def test_anonymous_north_american_customer_not_relabeled_apple(self):
        blob = "삼성디스플레이는 북미 고객 중심의 판가 인하 압박을 받았다."
        result = m._extract_pricing_pressure(blob)
        self.assertIsNotNone(result)
        self.assertFalse(result["named_customer"])
        self.assertEqual(result["customer"], "북미 고객(실명 미확인)")

    def test_price_pressure_requires_customer_context(self):
        blob = "LG디스플레이는 일반적인 판가 인하 압박을 받고 있다."
        self.assertIsNone(m._extract_pricing_pressure(blob))


    def test_mlcc_refusal_is_not_a_negative_pricing_pressure_alert(self):
        title = "Samsung Electro-Mechanics rejects Apple's MLCC price cut request"
        self.assertEqual(m._mlcc_refusal_kind(title), "named_report")
        self.assertIsNone(m._news_signal({"title": title, "description": "", "source": "MoneyToday"}))
        self.assertEqual(m._mlcc_refusal_kind(
            "삼성전기, 글로벌 빅테크 MLCC 단가 인하 요구 거부"), "anonymous_report")
        self.assertIsNone(m._mlcc_refusal_kind("삼성전기, 애플 MLCC 단가 인하 요구 거부하지 않았다"))
        self.assertIsNone(m._mlcc_refusal_kind("LG이노텍 애플 가격 인하 요구 거부"))
        self.assertIsNone(m._mlcc_refusal_kind("삼성전기 애플 MLCC 가격 인하 요구"))
        self.assertEqual(m._mlcc_refusal_kind(
            "삼성전기 글로벌 빅테크 MLCC 단가 인하 요구 거부. 애플 CEO는 메모리 비용을 설명했다."),
            "anonymous_report")
        self.assertEqual(m._mlcc_refusal_kind("三星电机拒绝苹果MLCC降价要求。"), "named_report")

    def test_mlcc_direct_named_report_keeps_anonymous_variant_and_distinct_context(self):
        named = ("삼성전기 애플 MLCC 단가 인하 요구 거부. 전용 생산 물량 배정 실익 낮음. "
                 "납기 정상 12주에서 40주. 소비자용 25~30%, AI 서버용 10~20%.")
        anonymous = "삼성전기 글로벌 빅테크 MLCC 단가 인하 요구 거부. 전용 생산 물량 배정."
        def get(url, timeout=9):
            if url == m.MLCC_REPORT_URLS[0]:
                return named.encode()
            if url in m.MLCC_REPORT_URLS:
                return anonymous.encode()
            if url == m.MLCC_SEMCO_Q3_URL:
                return "MLCC 1조 8,830억원 장기공급계약".encode()
            if url == m.MLCC_TREND_URL:
                return b"consumer electronics MLCC orders 20-25% decline; AI orders 5% QoQ; first half of 2027"
            raise TimeoutError()
        now = m.dt.datetime(2026, 12, 1, tzinfo=m.KST)
        result, status = m._mlcc_report_signal({}, now, get)
        self.assertEqual(status["status"], "named_media_report_verified")
        self.assertTrue(result["anonymous_versions"])
        self.assertEqual(result["numbers"]["leadtime_weeks"], [12, 40])
        body = m._mlcc_report_alert(result)
        self.assertIn("공식 확인", body)
        self.assertIn("애플 협상 자체는 미확인", body)
        self.assertIn("미확인", body)
        self.assertIn("-20~25%", body)
        self.assertIn("25~30%", body)
        self.assertIsNone(m._mlcc_report_signal(
            {"seen_fact_keys": [m.MLCC_REFUSAL_KEY]}, now,
            lambda *args, **kwargs: self.fail("already delivered event queried again"))[0])

    def test_anonymous_only_or_blocked_source_is_not_named_event(self):
        anonymous = "삼성전기 글로벌 빅테크 MLCC 단가 인하 요구 거부. 전용 생산 물량 배정."
        def get(url, timeout=9):
            return (anonymous if url in m.MLCC_REPORT_URLS else "Access denied").encode()
        result, health = m._mlcc_original_report(get)
        self.assertIsNone(result)
        self.assertTrue(health["anonymous_source"])
        self.assertEqual(health["status"], "named_report_unverified")
        result, health = m._mlcc_original_report(lambda *args, **kwargs: b"Access denied")
        self.assertIsNone(result)
        self.assertFalse(health["anonymous_source"])

    def test_chinese_exact_feed_item_is_report_not_confirmation(self):
        def get(url, timeout=9):
            if url == m.MLCC_CHINA_FEED:
                return ('<rss><channel><item><link>https://wallstreetcn.com/articles/3786988</link>'
                        '<title>三星电机拒绝苹果MLCC降价要求</title>'
                        '<description>否则专用产能缺乏经济效益</description>'
                        '</item></channel></rss>').encode()
            return b"Access denied"
        result, health = m._mlcc_original_report(get)
        self.assertEqual(result["source"], m.MLCC_CHINA_URL)
        self.assertEqual(result["source_grade"], "direct_named_media_report_not_company_confirmation")
        self.assertEqual(result["source_kind"], "publisher_rss_exact_item")
        self.assertIn("원문 전체 열람은 아닙니다", m._mlcc_report_alert(result))

    def test_source_failure_and_deferred_candidate_do_not_consume_new_fact(self):
        import json
        import tempfile
        from unittest.mock import patch
        now = m.dt.datetime.now(m.KST)
        base = {"initial_alert_sent": True, "seen": [], "last_fx_bucket": "orange",
                "seen_fact_keys": ["prior-verified-event"]}
        items = [
            {"title": f"LG디스플레이 북미 고객 판가 인하 압박 {idx}",
             "description": "", "source": "한국경제", "link": f"https://example.com/{idx}",
             "published_at_kst": now.isoformat(timespec="seconds")}
            for idx in range(3)
        ]
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(m, "_load_state", return_value=base), \
                 patch.object(m, "_fx_snapshot", side_effect=TimeoutError), \
                 patch.object(m, "_collect_news", return_value=(items, ["ko:HTTPError"])), \
                 patch.object(m, "_mlcc_report_signal", return_value=(None, {"status": "named_report_unverified"})), \
                 patch.object(m, "_micron_contract_signal", return_value=(None, {"status":"fixture_no_new_contract"})), \
                 patch.object(m, "_sigma_forecast_signal", return_value=(None, {"status":"fixture_no_new_forecast"})), \
                 patch.object(m, "PENDING_PATH", root/"pending.json"), \
                 patch.object(m, "FRAGMENT_PATH", root/"frag.html"), \
                 patch.object(m, "MAIN_ALERT_PATH", root/"main.txt"), \
                 patch.object(m, "STATUS_PATH", root/"status.md"):
                m.main()
                pending = json.loads(m.PENDING_PATH.read_text())
                self.assertEqual(pending["seen_fact_keys"], ["prior-verified-event"])
                self.assertEqual(pending["news_source_status"], "partial")
                self.assertEqual(pending["last_fx_bucket"], "orange")
                self.assertEqual(len(pending["seen"]), 2)
                self.assertNotIn(m.MLCC_REFUSAL_KEY, pending["seen_fact_keys"])


    def test_mlcc_alert_readable_preserves_evidence_and_html(self):
        import xml.etree.ElementTree as ET
        evidence = {
            "source": m.MLCC_CHINA_URL,
            "source_kind": "direct_article",
            "anonymous_versions": ["anonymous-version"],
            "numbers": {"leadtime_weeks": [12, 40], "consumer_hike_pct": [25, 30],
                        "ai_hike_pct": [10, 20]},
            "context_sources": {"semco_q3": "verified", "trendforce_nov30": "verified"},
        }
        body = m._mlcc_report_alert(evidence)
        headings = ["■ 핵심 변화", "■ MLCC 가격·납기 변화", "■ 삼성전기 공식 실적",
                    "■ 수요 변화", "■ 쉽게 해석하면", "■ 확인 수준 및 위험", "■ 다음 확인", "■ 출처"]
        positions = [body.index(heading) for heading in headings]
        self.assertEqual(positions, sorted(positions))
        self.assertGreaterEqual(body.count("\n\n<b>■"), len(headings))
        for value in ("12주 → 40주", "+25~30%", "+10~20%", "1조8,830억원", "+36%",
                      "-20~25%", "약 +5%", "2027년 상반기까지", "배정물량·매출은 미확인",
                      "익명 처리", "미래에셋증권", "동일 사건"):
            self.assertIn(value, body)
        self.assertLess(len(body), 3900)
        ET.fromstring("<root>" + body + "</root>")
        for line in body.splitlines():
            ET.fromstring("<root>" + line + "</root>")

    def test_mlcc_alert_missing_evidence_does_not_display_unverified_metrics(self):
        body = m._mlcc_report_alert({
            "source": m.MLCC_CHINA_URL,
            "source_kind": "publisher_rss_exact_item",
            "numbers": {},
            "context_sources": {},
        })
        for value in ("12주 → 40주", "+25~30%", "+10~20%", "1조8,830억원", "-20~25%", "약 +5%"):
            self.assertNotIn(value, body)
        self.assertIn("원문 전체 열람은 아닙니다", body)
        self.assertIn("발행처 RSS 해당 기사", body)
        self.assertNotIn("직접 확인 보도", body)
        self.assertIn("확인 미완료", body)

    def test_news_alert_readable_and_escaped(self):
        import xml.etree.ElementTree as ET
        body = m._news_alert({
            "item": {"source": "A&B", "published_at_kst": "2026-12-01T07:00:00+09:00",
                     "link": "https://example.com/?a=1&b=2"},
            "revisions": [{"company": "LG디스플레이", "revision_pct": -30.0}],
            "pricing": {"companies": ["LG디스플레이"], "customer": "북미 고객(실명 미확인)",
                        "named_customer": False},
        })
        self.assertIn("<b>-30.0%</b>", body)
        self.assertIn("■ 핵심 변화", body)
        self.assertIn("■ 확인 수준", body)
        self.assertIn("■ 출처", body)
        self.assertIn("애플로 치환하지 않습니다", body)
        self.assertIn("A&amp;B", body)
        ET.fromstring("<root>" + body + "</root>")
        for line in body.splitlines():
            ET.fromstring("<root>" + line + "</root>")



    def _fx_rows(self, now, p=1500, q=1400):
        previous, current, _ = m._quarter_windows(now.date())
        return {day: p if day < current else q
                for i in range((now.date() - previous).days + 1)
                for day in [previous + m.dt.timedelta(days=i)]
                if day.weekday() < 5}

    def test_fx_quarter_rollover(self):
        now = m.dt.datetime(2026, 12, 12, tzinfo=m.KST)
        fx = m._quarter_fx_summary(self._fx_rows(now), now)
        self.assertEqual(fx["previous_period"], "2026년 3분기")
        self.assertEqual(fx["current_period"], "2026년 4분기")
        self.assertEqual(fx["average_as_of"], "2026-12-11")
        self.assertEqual(fx["change_krw"], -100)
        self.assertEqual(fx["qoq_pct"], -6.67)
        self.assertEqual(fx["bucket"], "orange")
        self.assertNotIn("q2_avg", fx)
        now = m.dt.datetime(2027, 2, 12, tzinfo=m.KST)
        fx = m._quarter_fx_summary(self._fx_rows(now), now)
        self.assertEqual(fx["previous_period"], "2026년 4분기")
        self.assertEqual(fx["current_period"], "2027년 1분기")

    def test_fx_rejects_sparse_and_stale(self):
        now = m.dt.datetime(2026, 12, 12, tzinfo=m.KST)
        rows = self._fx_rows(now)
        with self.assertRaisesRegex(ValueError, "stale_current_quarter"):
            m._quarter_fx_summary({d:v for d,v in rows.items() if d <= m.dt.date(2026,11,25)}, now)
        with self.assertRaisesRegex(ValueError, "incomplete_previous_quarter"):
            m._quarter_fx_summary({d:v for d,v in rows.items() if d >= m.dt.date(2026,8,1)}, now)
        early = m.dt.datetime(2027, 1, 8, tzinfo=m.KST)
        with self.assertRaisesRegex(ValueError, "insufficient_current_quarter"):
            m._quarter_fx_summary(self._fx_rows(early), early)
        self.assertIsNone(m._fx_alert("orange", {"bucket":"unknown"}))

    def test_fx_fallback_and_independent_spot_failure(self):
        from unittest.mock import patch
        now = m.dt.datetime(2026, 12, 12, tzinfo=m.KST)
        with patch.object(m, "daily_krw", side_effect=TimeoutError), \
             patch.object(m, "_fetch_fred_usdkrw_series", side_effect=TimeoutError), \
             patch.object(m, "_fetch_h10_usdkrw_series", return_value=self._fx_rows(now)):
            fx = m._fx_snapshot(now)
        self.assertEqual(fx["average_status"], "verified")
        self.assertEqual(fx["latest_status"], "unavailable")
        self.assertEqual(fx["average_source"], "Fed H.10 공식 과거자료")
        self.assertEqual(fx["bucket"], "orange")
        self.assertIsNone(m._fx_alert("orange", fx))
        self.assertIn("조회 실패", m._fx_alert("yellow", fx))

    def test_fx_visualization_and_no_duplicate(self):
        import xml.etree.ElementTree as ET
        now = m.dt.datetime(2026, 12, 12, tzinfo=m.KST)
        fx = m._quarter_fx_summary(self._fx_rows(now), now)
        fx.update(latest_rate=1325.5, latest_date="2026-12-11",
                  latest_source="ECB/Frankfurter", average_source="Fed H.10/FRED")
        body = m._fx_alert("yellow", fx)
        for value in ("2026년 3분기", "2026년 4분기", "1,500.00원", "1,400.00원",
                      "-6.67%", "100.00원", "1,325.50원", "2026-12-11",
                      "■ 경보 기준", "■ 쉽게 해석하면", "■ 자료 기준", "▶ 마진 압박"):
            self.assertIn(value, body)
        self.assertLess(len(body), 3900)
        for line in body.splitlines():
            ET.fromstring("<root>" + line + "</root>")
        self.assertIsNone(m._fx_alert("orange", fx))

    def test_fx_history_parser_rejects_conflicting_rows(self):
        now = m.dt.datetime(2026, 12, 12, tzinfo=m.KST)
        raw = ("Historical Rates for the South Korean Won<table>"
               "<tr><td>10-DEC-26</td><td>1322.24</td></tr>"
               "<tr><td>11-DEC-26</td><td>ND</td></tr></table>")
        self.assertEqual(m._parse_h10_history(raw, now), {m.dt.date(2026,12,10):1322.24})
        with self.assertRaisesRegex(ValueError, "conflicting"):
            m._parse_h10_history(raw+"<tr><td>10-DEC-26</td><td>1400.00</td></tr>", now)

    def test_fx_failure_preserves_bucket_and_verified_snapshot(self):
        import json
        import tempfile
        from unittest.mock import patch
        base = {"initial_alert_sent": True, "seen": [], "last_fx_bucket": "orange",
                "last_fx": {"qoq_pct": -5.55, "q2_avg": 1500.48, "q3_avg": 1417.24},
                "seen_fact_keys": [m.MLCC_REFUSAL_KEY]}
        fx = {"bucket":"unknown", "average_status":"unavailable", "latest_status":"verified",
              "latest_rate":1325.5, "qoq_pct":None}
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(m, "_load_state", return_value=base), \
                 patch.object(m, "_fx_snapshot", return_value=fx), \
                 patch.object(m, "_collect_news", return_value=([],[])), \
                 patch.object(m, "_mlcc_report_signal", return_value=(None,{"status":"already_checkpointed"})), \
                 patch.object(m, "_micron_contract_signal", return_value=(None, {"status":"fixture_no_new_contract"})), \
                 patch.object(m, "_sigma_forecast_signal", return_value=(None, {"status":"fixture_no_new_forecast"})), \
                 patch.object(m, "PENDING_PATH", root/"pending.json"), \
                 patch.object(m, "FRAGMENT_PATH", root/"frag.html"), \
                 patch.object(m, "MAIN_ALERT_PATH", root/"main.txt"), \
                 patch.object(m, "STATUS_PATH", root/"status.md"):
                m.main()
                pending = json.loads(m.PENDING_PATH.read_text())
                self.assertEqual(pending["last_fx_bucket"], "orange")
                self.assertEqual(pending["last_verified_fx"], base["last_fx"])
                self.assertEqual(pending["fx_health"]["average_status"], "unavailable")
                self.assertEqual(pending["seen_fact_keys"], [m.MLCC_REFUSAL_KEY])
                self.assertFalse(m.FRAGMENT_PATH.exists())



    def _micron_release_fixture(self):
        return ("Micron and Apple expand partnership with American-made memory "
                "December 16, 2026. announced a set of strategic agreements. "
                "Apple’s in-house 5G cellular modems. approximately $8.5 billion in direct financial commitments, "
                "which provide for memory product purchases from Micron’s Manassas, Virginia, facility. "
                "1α (1-alpha) process technology, marking the first production of LPDDR5X in the United States. "
                "Production is expected to begin in 2028 and last beyond 2030. "
                "Micron will invest more than $1 billion to expand capacity, bringing its total investment in Virginia to more than $3.5 billion, "
                "supporting more than 3,100 direct manufacturing and community jobs. "
                "invest more than $250 billion in U.S. memory manufacturing and R&D. "
                "$600 billion commitment to the U.S.")

    def _micron_independent_fixture(self):
        return "Dec 16: Micron and Apple signed $8.5 billion for LPDDR5X memory for 5G modems, production in 2028."

    def test_micron_contract_requires_exact_product_commitment_and_date(self):
        body = self._micron_release_fixture()
        result = m._micron_contract_body(body)
        self.assertEqual(result["commitment_usd_bn"], 8.5)
        self.assertEqual(result["product"], "LPDDR5X")
        self.assertEqual(result["production_start_year"], 2028)
        self.assertEqual(result["expansion_min_usd_bn"], 1)
        self.assertEqual(result["virginia_total_min_usd_bn"], 3.5)
        for old, new in (("2026", "2025"), ("$8.5", "$85"), ("LPDDR5X", "HBM"),
                         ("5G cellular modems", "server memory"),
                         ("set of strategic agreements", "considering talks")):
            self.assertIsNone(m._micron_contract_body(body.replace(old, new)))
        short = body.split("Micron will invest")[0]
        self.assertNotIn("expansion_min_usd_bn", m._micron_contract_body(short))

    def test_micron_contract_source_failure_is_not_no_new_event(self):
        now = m.MICRON_APPLE_AT_KST + m.dt.timedelta(hours=2)
        def fetch(url, timeout=9):
            if url in m.MICRON_APPLE_OFFICIAL:
                return self._micron_release_fixture().encode()
            raise TimeoutError()
        event, health = m._micron_contract_signal({}, now, fetch, "no_micron_checkpoint_found")
        self.assertIsNone(event)
        self.assertEqual(health["status"], "independent_report_unverified")
        self.assertTrue(health["errors"])

    def test_micron_contract_recovers_with_independent_evidence_and_correct_amount(self):
        import xml.etree.ElementTree as ET
        now = m.MICRON_APPLE_AT_KST + m.dt.timedelta(hours=2)
        def fetch(url, timeout=9):
            if url == m.MICRON_APPLE_OFFICIAL[0]:
                raise TimeoutError()
            if url in m.MICRON_APPLE_OFFICIAL:
                return self._micron_release_fixture().encode()
            return self._micron_independent_fixture().encode()
        event, health = m._micron_contract_signal({}, now, fetch, "no_micron_checkpoint_found")
        self.assertEqual(health["status"], "official_contract_verified")
        self.assertEqual(event["source"], m.MICRON_APPLE_OFFICIAL[1])
        self.assertEqual(event["independent_source"], m.MICRON_APPLE_INDEPENDENT[0])
        body = m._micron_contract_alert(event, {"latest_status":"verified","latest_rate":1351.5,
                                               "latest_date":"2026-12-16","latest_source":"ECB/Frankfurter"})
        for value in ("85억달러", "114,878억원", "2028년", "2030년 이후", "최저가격 보장", "현재 매출·현금 수령액이 아닙니다"):
            self.assertIn(value, body)
        self.assertLess(len(body), 3900)
        for line in body.splitlines():
            ET.fromstring("<root>" + line + "</root>")

    def test_micron_contract_no_early_or_duplicate_delivery(self):
        now = m.MICRON_APPLE_AT_KST + m.dt.timedelta(hours=2)
        never = lambda *args, **kwargs: self.fail("unnecessary fetch")
        for state, when, other, expected in (
            ({"seen_fact_keys":[m.MICRON_APPLE_KEY]}, now, "no_micron_checkpoint_found", "already_checkpointed"),
            ({}, m.MICRON_APPLE_AT_KST-m.dt.timedelta(minutes=1), "no_micron_checkpoint_found", "before_official_announcement"),
            ({}, now, "other_exact_checkpoint", "other_exact_checkpoint"),
            ({}, now, "other_micron_key_requires_reconciliation", "other_micron_key_requires_reconciliation"),
            ({}, now, "other_state_unverified", "other_state_unverified"),
        ):
            event, health = m._micron_contract_signal(state, when, never, other)
            self.assertIsNone(event)
            self.assertEqual(health["status"], expected)

    def test_micron_contract_only_stages_after_report_generated(self):
        import json
        import tempfile
        from unittest.mock import patch
        base = {"initial_alert_sent":True, "seen":[], "last_fx_bucket":"orange",
                "seen_fact_keys":[m.MLCC_REFUSAL_KEY]}
        event = m._micron_contract_body(self._micron_release_fixture())
        event.update(source=m.MICRON_APPLE_OFFICIAL[0], independent_source=m.MICRON_APPLE_INDEPENDENT[0])
        fx = {"bucket":"unknown", "qoq_pct":None, "latest_rate":None,
              "average_status":"unavailable", "latest_status":"unavailable"}
        for candidate, status in ((None,"official_release_unverified"), (event,"official_contract_verified")):
            with tempfile.TemporaryDirectory() as td:
                root = pathlib.Path(td)
                with patch.object(m,"_load_state",return_value=dict(base)), \
                     patch.object(m,"_fx_snapshot",return_value=fx), \
                     patch.object(m,"_collect_news",return_value=([],[])), \
                     patch.object(m,"_mlcc_report_signal",return_value=(None,{"status":"already_checkpointed"})), \
                     patch.object(m,"_micron_contract_signal",return_value=(candidate,{"status":status})), \
                     patch.object(m, "_sigma_forecast_signal", return_value=(None, {"status":"fixture_no_new_forecast"})), \
                     patch.object(m,"PENDING_PATH",root/"pending.json"), \
                     patch.object(m,"FRAGMENT_PATH",root/"frag.html"), \
                     patch.object(m,"MAIN_ALERT_PATH",root/"main.txt"), \
                     patch.object(m,"STATUS_PATH",root/"status.md"):
                    m.main()
                    pending = json.loads(m.PENDING_PATH.read_text())
                    self.assertIn(m.MLCC_REFUSAL_KEY, pending["seen_fact_keys"])
                    self.assertEqual(m.MICRON_APPLE_KEY in pending["seen_fact_keys"], bool(candidate))
                    self.assertEqual(m.FRAGMENT_PATH.exists(), bool(candidate))
                    self.assertNotIn(m.MICRON_APPLE_KEY, base["seen_fact_keys"])
                    self.assertEqual(pending["micron_apple_contract_health"]["status"], status)



    def _sigma_report_fixture(self):
        return ("Published 2026.12.30. SigmaIntell Forecasts Memory Prices for Q1 2027. "
                "According to SigmaIntell, contract prices for LPDDR4X (generation 4.5) 4GB and "
                "LPDDR5X (generation 6) 12GB low-power mobile DRAM are projected to rise 21% and 13%, respectively. "
                "Contract prices for DDR4 2GB and 16GB are expected to rise 8% and 6%, respectively. "
                "Contract prices for Universal Flash Storage (UFS) 3.1 256GB, used to store photos "
                "and videos on smartphones, are forecast to fall 8% in the first quarter of next year. "
                "Contract prices for embedded MultiMediaCard (eMMC) 5.1 16GB, mainly used in televisions "
                "and entry-level electronic devices, are also expected to drop 16%. "
                "Even consumer solid-state drive (SSD) 512GB products, which had shown relatively firm price "
                "trends, are projected to see contract prices fall 4% in the first quarter of next year. "
                "Samsung Electronics (005930) demanded a supply price increase of about 30% from Apple, "
                "and Apple is known to have accepted it.")

    def _sigma_trend_fixture(self):
        return ("29 December 2026. Conventional DRAM contract prices are projected to rise by 3–8% QoQ in 1Q27, "
                "while overall NAND Flash contract prices are expected to decline by 3–8%. "
                "LPDDR4X and LPDDR5X contract prices for smartphones. "
                "Rising prices amid shrinking transaction volumes. "
                "Enterprise SSD contract prices are consequently expected to remain flat QoQ in 1Q27.")

    def test_sigma_exact_products_and_direction(self):
        body = self._sigma_report_fixture()
        self.assertEqual(m._sigma_q1_values(body), dict(m.SIGMA_PRODUCTS))
        for old, new in (("21% and 13%", "21% and 31%"), ("fall 8%", "rise 8%"),
                         ("drop 16%", "drop 6%"), ("12GB", "8GB"),
                         ("Q1 2027", "Q1 2026")):
            if old == "Q1 2027":
                continue  # The report also says 'first quarter of next year'.
            self.assertIsNone(m._sigma_q1_values(body.replace(old,new)))
        self.assertTrue(m._sigma_trend_verified(self._sigma_trend_fixture()))
        self.assertFalse(m._sigma_trend_verified(self._sigma_trend_fixture().replace("decline by 3–8%", "rise by 3–8%")))

    def test_sigma_chinese_republication_exact_values(self):
        body = ("群智咨询 27Q1DRAM各品类价格仍处上行通道。"
                "传统DDR4继续小幅走高，16Gb(2GB)DDR4环比上涨8%，16GB DDR4环比上涨6%。"
                "LPDDR4X(4GB)环比上涨21%，LPDDR5X(12GB)上涨13%。"
                "苹果接受三星存储器约30%的提价诉求。"
                "16GB eMMC5.1环比下跌16%，256GB UFS3.1下跌8%，512GB PCIe4.0SSD同样回落4%。")
        self.assertEqual(m._sigma_q1_values(body), dict(m.SIGMA_PRODUCTS))
        self.assertIsNone(m._sigma_q1_values(body.replace("UFS3.1下跌8%", "UFS3.1上涨8%")))

    def test_sigma_index_fallback_source_gate_and_no_duplicate(self):
        import json
        import tempfile
        from unittest.mock import patch
        now = m.dt.datetime(2026,12,30,18,tzinfo=m.KST)
        def fetch(url, timeout=9):
            if url == m.SIGMA_Q1_URL:
                raise TimeoutError()
            if url == m.SIGMA_INDEX:
                return ("价格错位，DRAM 续涨、NAND 回调｜2027年一季度Memory价格风向标 "
                        "最新价格预测 DRAM NAND 发布日期：2026-12-27 来源：群智咨询").encode()
            if url == m.SIGMA_Q1_REPORTS[0]:
                return self._sigma_report_fixture().encode()
            if url == m.SIGMA_TREND_URL:
                return self._sigma_trend_fixture().encode()
            if url == m.SIGMA_Q4_URL:
                return ("26Q4 LPDDR4X (4GB) increases by 5.3%, and high-end "
                        "LPDDR5X (12GB) growth narrows to 4.2%.").encode()
            raise AssertionError(url)
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td)/"other.json"
            path.write_text(json.dumps({"seen_fact_keys":["apple_samsung_1q27_dram2.0gb_nand0.33gb_up30_40"]}))
            with patch.object(m,"MEMORY_STATE_PATH",path):
                evidence, health = m._sigma_forecast_signal({},now,fetch)
                self.assertEqual(health["status"],"verified_forecast")
                self.assertEqual(evidence["source_kind"],"publisher_index_plus_attributed_report")
                self.assertTrue(evidence["reported_apple_acceptance"])
                self.assertTrue(evidence["existing_acceptance_key"])
                self.assertEqual(evidence["previous_growth"]["LPDDR4X 4GB"],5.3)
                body = m._sigma_forecast_alert(evidence)
                self.assertIn("+15.7%p",body)
                self.assertIn("+8.8%p",body)
                self.assertIn("추가 인상된 사실은 미확인",body)
                self.assertIn("공식 상세 본문 미확인",body)
                self.assertIn("-16%",body)
                self.assertLess(len(body),3900)
                for line in body.splitlines():
                    m.ET.fromstring("<root>"+line+"</root>")
                self.assertEqual(m._sigma_forecast_signal(
                    {"seen_fact_keys":[m.SIGMA_Q1_KEY]},now,lambda *a,**k:self.fail("duplicate fetched"))[1]["status"],"already_checkpointed")
                path.write_text(json.dumps({"seen_fact_keys":[m.SIGMA_Q1_KEY]}))
                self.assertEqual(m._sigma_forecast_signal({},now,lambda *a,**k:self.fail("other duplicate fetched"))[1]["status"],"other_exact_checkpoint")

    def test_sigma_source_failure_and_unknown_previous_never_invent_values(self):
        import json
        import tempfile
        from unittest.mock import patch
        now = m.dt.datetime(2026,12,30,18,tzinfo=m.KST)
        with tempfile.TemporaryDirectory() as td:
            path = pathlib.Path(td)/"other.json"
            path.write_text(json.dumps({"seen_fact_keys":[]}))
            def fetch(url,timeout=9):
                if url == m.SIGMA_Q1_URL:
                    return self._sigma_report_fixture().encode()
                raise TimeoutError()
            with patch.object(m,"MEMORY_STATE_PATH",path):
                evidence, health = m._sigma_forecast_signal({},now,fetch)
                self.assertIsNone(evidence)
                self.assertEqual(health["status"],"independent_direction_unverified")
                self.assertTrue(health["errors"])
            self.assertEqual(m._sigma_previous_values("26Q4 unknown data"),{})
            evidence = {"values":dict(m.SIGMA_PRODUCTS),"previous_growth":{},
                        "source":m.SIGMA_Q1_REPORTS[0],"source_kind":"publisher_index_plus_attributed_report",
                        "reported_apple_acceptance":False}
            body = m._sigma_forecast_alert(evidence)
            self.assertNotIn("+15.7%p",body)
            self.assertNotIn("30% 인상 요구",body)

    def test_alert_html_rejects_unescaped_query_before_staging(self):
        valid = '<a href="https://example.com/?a=1&amp;b=2">source</a>'
        m._validate_alert_html(valid)
        with self.assertRaises(m.ET.ParseError):
            m._validate_alert_html('<a href="https://example.com/?a=1&b=2">source</a>')
        evidence = {"values": dict(m.SIGMA_PRODUCTS), "previous_growth": {},
                    "source": "https://example.com/?a=1&b=2",
                    "source_kind": "publisher_index_plus_attributed_report",
                    "reported_apple_acceptance": False}
        rendered = m._sigma_forecast_alert(evidence)
        self.assertIn("cid=42&amp;id=25218", rendered)
        self.assertIn("a=1&amp;b=2", rendered)
        m._validate_alert_html(rendered)

    def test_sigma_stage_only_on_generated_report(self):
        import json
        import tempfile
        from unittest.mock import patch
        base = {"initial_alert_sent":True,"seen":[],"last_fx_bucket":"orange",
                "seen_fact_keys":[m.MLCC_REFUSAL_KEY,m.MICRON_APPLE_KEY]}
        fx = {"bucket":"unknown","qoq_pct":None,"latest_rate":None,
              "average_status":"unavailable","latest_status":"unavailable"}
        candidate = {"values":dict(m.SIGMA_PRODUCTS),"previous_growth":{},
                     "source":m.SIGMA_Q1_REPORTS[0],"source_kind":"publisher_index_plus_attributed_report",
                     "reported_apple_acceptance":False}
        for evidence,status in ((None,"forecast_numbers_unverified"),(candidate,"verified_forecast")):
            with tempfile.TemporaryDirectory() as td:
                root=pathlib.Path(td)
                with patch.object(m,"_load_state",return_value=dict(base)), \
                     patch.object(m,"_fx_snapshot",return_value=fx), \
                     patch.object(m,"_collect_news",return_value=([],[])), \
                     patch.object(m,"_mlcc_report_signal",return_value=(None,{"status":"already_checkpointed"})), \
                     patch.object(m,"_micron_contract_signal",return_value=(None,{"status":"already_checkpointed"})), \
                     patch.object(m,"_sigma_forecast_signal",return_value=(evidence,{"status":status})), \
                     patch.object(m,"PENDING_PATH",root/"pending.json"), \
                     patch.object(m,"FRAGMENT_PATH",root/"frag.html"), \
                     patch.object(m,"MAIN_ALERT_PATH",root/"main.txt"), \
                     patch.object(m,"STATUS_PATH",root/"status.md"):
                    m.main()
                    pending=json.loads(m.PENDING_PATH.read_text())
                    self.assertEqual(m.SIGMA_Q1_KEY in pending["seen_fact_keys"],bool(evidence))
                    self.assertEqual(m.FRAGMENT_PATH.exists(),bool(evidence))
                    self.assertIn(m.MICRON_APPLE_KEY,pending["seen_fact_keys"])
                    self.assertNotIn(m.SIGMA_Q1_KEY,base["seen_fact_keys"])
                    self.assertEqual(pending["sigma_q1_forecast_health"]["status"],status)



if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(AppleKPartsMarginWatchTests)
    )
    if not result.wasSuccessful():
        sys.exit(1)
