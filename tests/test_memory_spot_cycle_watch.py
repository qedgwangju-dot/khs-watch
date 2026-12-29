import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import memory_spot_cycle_watch as w


class MemorySpotCycleWatchTests(unittest.TestCase):

    def test_reballed_official_short_snippet_restores_prior_2026_band_once(self):
        item = {
            "title": "Reballed Memory, with Smartphone Penetration 7–9% in 2027",
            "description": "TrendForce expects smartphone penetration to climb to 7–9% in 2027.",
            "source": "TrendForce",
            "link": "https://www.trendforce.com/presscenter/news/20261106-13297.html",
            "published_kst": "2026-11-06T09:00:00+09:00",
        }
        obs = w._reballed_smartphone_record(item)
        self.assertEqual((obs["share_2026_low_pct"], obs["share_2026_high_pct"]), (3.0, 4.0))
        prev = dict(obs)
        del prev["share_2026_low_pct"]
        del prev["share_2026_high_pct"]
        keys = ("share_2026_low_pct", "share_2026_high_pct", "share_2027_low_pct", "share_2027_high_pct")
        delta = w._watch_axis_change(prev, obs, keys, "스마트폰 재생 메모리 침투율")
        self.assertEqual(len(delta), 1)
        self.assertIn("2026년 기존 침투율 기준 3~4%", delta[0])
        self.assertEqual(w._watch_axis_change(obs, obs, keys, "스마트폰 재생 메모리 침투율"), [])
        item["link"] = "https://www.trendforce.com/presscenter/news/20261107-other.html"
        different = w._reballed_smartphone_record(item)
        self.assertIsNotNone(different)  # A different issuer article may still report 2027.
        self.assertNotIn("share_2026_low_pct", different)  # No invented historical baseline.

    def test_china_essd_zdnet_report_is_dated_press_stage_not_confirmed_order(self):
        import datetime as dt
        prior = {
            "china_procurement_status": "cautious",
            "north_america_status": "firm",
            "china_ai_subscription_risk": True,
            "confirmed_cancellation_count": None,
            "source_url": "https://www.trendforce.com/research/download/RP261105BM",
        }
        now = dt.datetime(2026, 11, 13, 7, 30, tzinfo=w.KST)
        upgraded, changes = w._china_essd_reported_order_cut(prior, now)
        self.assertEqual(len(changes), 1)
        self.assertIn("보도", changes[0])
        self.assertEqual(upgraded["china_procurement_status"], "cautious")
        self.assertEqual(upgraded["north_america_status"], "firm")
        self.assertIsNone(upgraded["confirmed_cancellation_count"])
        self.assertEqual(upgraded["source_url"], prior["source_url"])
        self.assertEqual(upgraded["press_source_url"], w.CHINA_ESSD_20261112_REPORT_URL)
        self.assertEqual(upgraded["china_order_cut_stage"], "reported_not_supplier_confirmed")
        self.assertEqual(upgraded["north_america_reallocation_stage"], "reported_not_supplier_confirmed")
        self.assertEqual(prior.get("press_report_fact_key"), None)
        second, repeated = w._china_essd_reported_order_cut(upgraded, now)
        self.assertEqual(second, upgraded)
        self.assertEqual(repeated, [])
        late, skipped = w._china_essd_reported_order_cut(prior, dt.datetime(2026, 11, 23, tzinfo=w.KST))
        self.assertEqual(late, prior)
        self.assertEqual(skipped, [])






    def test_google_news_collection_stops_after_persistent_429_without_marking_terms_seen(self):
        import urllib.error
        url = "https://news.google.com/rss/search?q=one"
        blocked = urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
        with patch.object(w, "QUERIES", [("en", "one"), ("en", "two")]), \
             patch.object(w, "_fetch", side_effect=blocked) as fetcher, \
             patch.object(w, "_collect_trendforce_research", return_value=([], [])), \
             patch.object(w, "_collect_trendforce_press", return_value=([], [])), \
             patch.object(w, "_collect_trendforce_search", return_value=([], [])):
            items, errors = w.collect()
            self.assertEqual(items, [])
            self.assertEqual(len(errors), 1)
            self.assertIn("HTTP Error 429", errors[0])
            self.assertIn("remaining_google_news_queries_unchecked=1", errors[0])
            self.assertEqual(fetcher.call_count, 1)


    def test_semia_publisher_upgrade_remains_highest_rank_on_quiet_scans(self):
        moment = w.dt.datetime(2026, 11, 18, 12, 0, tzinfo=w.KST)
        secondary, first = w._semia_revision_gate(
            {}, moment, {"checked_date": "2026-11-18", "verified": False})
        self.assertTrue(first)
        self.assertEqual(secondary["fact_key"], w.SEMIA_REVISED_EVENT)
        verified, upgraded = w._semia_revision_gate(
            secondary, moment, {
                "checked_date": "2026-11-18",
                "verified": True,
                "source_kind": "publisher_numeric_verified",
                "source_url": w.SEMIA_MODEL_URL,
            })
        self.assertTrue(upgraded)
        self.assertEqual(verified["fact_key"], w.SEMIA_CONFIRMED_EVENT)
        self.assertEqual(verified["source_level"], "발행처 수치 직접 확인")
        repeated, duplicate = w._semia_revision_gate(
            verified, moment, dict(verified["publisher_probe"]))
        self.assertFalse(duplicate)
        self.assertEqual(repeated["source_level"], "발행처 수치 직접 확인")
        # Temporary publisher access loss cannot create a downgraded alert.
        outage, duplicate = w._semia_revision_gate(
            repeated, moment, {
                "checked_date": "2026-11-18", "verified": False,
                "source_kind": "publisher_model_numeric_unverified",
            })
        self.assertFalse(duplicate)
        self.assertEqual(outage["fact_key"], w.SEMIA_CONFIRMED_EVENT)
        self.assertEqual(outage["source_level"], "발행처 수치 직접 확인")
        self.assertTrue(outage["publisher_probe"]["verified"])

    def test_existing_semia_secondary_model_does_not_repeat_or_upgrade_from_x_reposts(self):
        moment = w.dt.datetime(2026, 11, 18, 12, 10, tzinfo=w.KST)
        previous = {
            "fact_key": w.SEMIA_REVISED_EVENT,
            "source_level": "SemiAnalysis 모델 이미지·2차 전재; 유료 원표 미열람",
            "nvidia_details_id": w.SEMIA_NVIDIA_DETAILS_ID,
            "capex_mix_id": w.SEMIA_CAPEX_MIX_ID,
        }
        next_state, should_send = w._semia_revision_gate(
            previous, moment, {
                "checked_date": "2026-11-18", "verified": False,
                "source_kind": "publisher_model_numeric_unverified",
            })
        self.assertFalse(should_send)
        self.assertEqual(next_state["fact_key"], previous["fact_key"])
        self.assertEqual(next_state["nvidia_details_id"], previous["nvidia_details_id"])
        self.assertEqual(next_state["capex_mix_id"], previous["capex_mix_id"])
        self.assertIn("유료 원표 미열람", next_state["source_level"])

    def test_semia_chart_independent_429_fallback_preserves_existing_states(self):
        import json
        import datetime as dt
        from types import SimpleNamespace
        old = {
            "initialized": True,
            "seen": {"prior_rss_fact": {"title": "previous confirmation"}},
            "last_successful_delivery_kst": "2026-11-16T22:52:17+09:00",
            "delivery_receipt": {"status": "confirmed", "recipient_verified": True,
                                 "message_ids": [474]},
            "semianalysis_accelerator_revision": {
                "fact_key": w.SEMIA_REVISED_EVENT,
                "nvidia_details_id": w.SEMIA_NVIDIA_DETAILS_ID,
            },
            "trendforce_4q26_revision": {"conventional_dram_min_pct": 12},
        }
        err = ["en:DRAM shortage: HTTPError: HTTP Error 429: Too Many Requests"]
        with tempfile.TemporaryDirectory() as td, \
             patch.object(w, "load_state", return_value=old), \
             patch.object(w, "PENDING_PATH", pathlib.Path(td) / "pending.json"), \
             patch.object(w, "ALERT_PATH", pathlib.Path(td) / "alert.txt"), \
             patch.object(w, "STATUS_PATH", pathlib.Path(td) / "status.md"), \
             patch("fx_api.daily_krw", return_value=SimpleNamespace(rate=1338.00)):
            self.assertTrue(w._semia_independent_chart_fallback(
                err, dt.datetime(2026, 11, 17, 16, 45, tzinfo=w.KST)))
            saved = json.loads(w.PENDING_PATH.read_text(encoding="utf-8"))
            body = w.ALERT_PATH.read_text(encoding="utf-8")
            self.assertEqual(saved["seen"], old["seen"])
            self.assertEqual(saved["trendforce_4q26_revision"], old["trendforce_4q26_revision"])
            self.assertEqual(saved["delivery_receipt"], old["delivery_receipt"])
            self.assertEqual(saved["semianalysis_accelerator_revision"]["capex_mix_id"],
                             w.SEMIA_CAPEX_MIX_ID)
            self.assertIn("11.2%", body)
            self.assertNotIn("기존 뉴스 속보", body)

    def test_semia_independent_fallback_does_not_override_other_source_failures(self):
        import datetime as dt
        old = {"semianalysis_accelerator_revision": {"fact_key": w.SEMIA_REVISED_EVENT},
               "delivery_receipt": {"status": "confirmed",
                                    "recipient_verified": True,
                                    "message_ids": [474]}}
        with tempfile.TemporaryDirectory() as td, \
             patch.object(w, "load_state", return_value=old), \
             patch.object(w, "PENDING_PATH", pathlib.Path(td) / "pending.json"), \
             patch.object(w, "ALERT_PATH", pathlib.Path(td) / "alert.txt"):
            self.assertFalse(w._semia_independent_chart_fallback(
                ["TrendForce primary: HTTP Error 503"],
                dt.datetime(2026, 11, 17, tzinfo=w.KST)))
            self.assertFalse(w.ALERT_PATH.exists())
            self.assertFalse(w.PENDING_PATH.exists())

    def test_google_news_429_paces_retries_without_suppressing_source_errors(self):
        import io
        import urllib.error
        url = "https://news.google.com/rss/search?q=dram"
        throttle = urllib.error.HTTPError(url, 429, "Too Many Requests",
                                          {"Retry-After": "1"}, None)
        with patch.object(w, "_GOOGLE_NEWS_NEXT_ALLOWED", 0.0), \
             patch.object(w.urllib.request, "urlopen",
                          side_effect=[throttle, io.BytesIO(b"<rss>ok</rss>")]) as reader, \
             patch.object(w.time, "sleep") as sleeper:
            self.assertEqual(w._fetch(url), b"<rss>ok</rss>")
            self.assertEqual(reader.call_count, 2)
            self.assertTrue(sleeper.called)

    def test_google_news_429_exhaustion_keeps_existing_fail_closed_rule(self):
        import urllib.error
        url = "https://news.google.com/rss/search?q=memory"
        throttle = urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
        with patch.object(w, "_GOOGLE_NEWS_NEXT_ALLOWED", 0.0), \
             patch.object(w.urllib.request, "urlopen", side_effect=throttle) as reader, \
             patch.object(w.time, "sleep"):
            with self.assertRaises(urllib.error.HTTPError):
                w._fetch(url)
            self.assertEqual(reader.call_count, 3)

    def test_foxconn_q3_issuer_verification_never_treats_neocloud_as_signed(self):
        issuer = (
            "Hon Hai Technology Group (Foxconn) Announces Third Quarter 2026 Financial Results "
            "November 12 2026. Looking ahead to 2027, memory, chips and certain key components "
            "are in tight supply, and overall demand is expected to continue exceeding supply next year. "
            "The outlook for all four major product segments has been revised upward."
        )
        self.assertTrue(w._foxconn_2027_official(issuer))
        self.assertFalse(w._foxconn_2027_official(
            issuer.replace("demand is expected to continue exceeding supply next year", "might improve")
        ))

    def test_trendforce_verbal_hike_is_not_formal_price_notice(self):
        article = (
            "Memory Makers Reportedly Plan New Price Hikes While AI Demand Widens Enterprise-Consumer Divide "
            "formal price increase notices have yet to be issued. Enterprise SSD prices expected 15%-20% in 4Q26 "
            "PC DRAM 13-18% quarter on quarter."
        )
        self.assertTrue(w._trendforce_enterprise_verbal_hike(article))
        self.assertFalse(w._trendforce_enterprise_verbal_hike(
            article.replace("formal price increase notices have yet to be issued", "official signed contracts")
        ))

    def test_issuer_followups_alert_once_and_keep_prior_state(self):
        import json
        baseline = w.load_state()
        fox = {"fact_key": w.FOXCONN_20261112_FACT_KEY, "source_url": w.FOXCONN_20261112_URLS[0]}
        price = {"fact_key": w.TREND_PRICE_20261112_FACT_KEY, "source_url": w.TREND_PRICE_20261112_URL}
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            baseline["foxconn_supply_outlook"] = {}
            baseline["trendforce_price_nov12"] = {}
            (root / "state.json").write_text(json.dumps(baseline), encoding="utf-8")
            with patch.object(w, "STATE_PATH", root / "state.json"), \
                 patch.object(w, "OUT_DIR", root), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                w.write_outputs([], [], fox, price)
                output = w.ALERT_PATH.read_text(encoding="utf-8")
                self.assertIn("폭스콘 2027", output)
                self.assertIn("구두 통지", output)
                pending = json.loads(w.PENDING_PATH.read_text(encoding="utf-8"))
                self.assertEqual(pending["foxconn_supply_outlook"]["fact_key"], fox["fact_key"])
                self.assertEqual(pending["trendforce_price_nov12"]["fact_key"], price["fact_key"])
                self.assertEqual(pending.get("china_essd_demand"), baseline.get("china_essd_demand"))
                w.STATE_PATH.write_text(json.dumps(pending), encoding="utf-8")
                w.write_outputs([], [], fox, price)
                self.assertFalse(w.ALERT_PATH.exists())

    def test_memory_workflow_requires_matching_telegram_ack_recipient(self):
        import memory_alert_image as delivery
        workflow = (pathlib.Path(__file__).resolve().parents[1] /
                    ".github/workflows/memory-spot-cycle-telegram-watch.yml").read_text(encoding="utf-8")
        # Follow the actual shared sender into its new, testable ACK verifier.
        call = "confirmed_ids = validate_response(result, item, chat_id, resolved_chat_id)"
        self.assertIn(call, workflow)
        self.assertLess(workflow.index(call), workflow.index('"recipient_verified": True'))
        self.assertIn('raise RuntimeError("Telegram delivery unconfirmed;', workflow)
        self.assertIn('if: success() && hashFiles(', workflow)
        text_item = {"kind": "text", "text": "기존 보조 감시"}
        photo_item = {"kind": "photo", "pages": [{"path": "test.png"}]}
        msg = {"chat": {"id": -100123, "username": "example"}, "message_id": 5,
               "photo": [{"file_id": "fixture"}]}
        for item in (text_item, photo_item):
            self.assertEqual(delivery.validate_response({"ok": True, "result": msg}, item,
                                                        "-100123"), [5])
            with self.assertRaises(RuntimeError):
                delivery.validate_response({"ok": True, "result": msg}, item, "-100999")
            with self.assertRaises(RuntimeError):
                delivery.validate_response({"ok": True, "result": msg}, item, "@example", -100999)
            with self.assertRaises(RuntimeError):
                delivery.validate_response({"ok": True, "result": {**msg, "message_id": 0}},
                                           item, "-100123")
        with self.assertRaises(RuntimeError):
            delivery.validate_response({"ok": True, "result": {**msg, "photo": []}},
                                       photo_item, "-100123")
        with self.assertRaises(RuntimeError):
            delivery.validate_response({"ok": False}, photo_item, "-100123")

    def test_china_essd_exact_issuer_summary_preserves_monetization_risk(self):
        item = {
            "title": "Module Dumping Drags NAND Spot Prices Lower",
            "description": "China enterprise SSD procurement has turned conservative; North American CSPs demand firm.",
            "link": "https://www.trendforce.com/research/download/RP261105BM",
            "published_kst": "2026-11-05T09:00:00+09:00",
        }
        result = w._china_essd_demand_record(item)
        self.assertTrue(result["china_ai_subscription_risk"])
        self.assertIsNone(result["confirmed_cancellation_count"])


    def test_official_reballed_smartphone_share_and_revision(self):
        item = {
            "title": "Persistently High DRAM Prices Drive Adoption of Reballed Memory, with Smartphone Penetration Expected to Reach 7–9% in 2027",
            "description": "Reballed memory penetration 3–4% in 2026 and 7–9% in 2027. LPDDR4X 4GB.",
            "source": "TrendForce",
            "link": "https://www.trendforce.com/presscenter/news/20261106-13297.html",
            "published_kst": "2026-11-06T09:00:00+09:00",
            "fingerprint": "reball-official",
            "score": 12,
        }
        a = w._reballed_smartphone_record(item)
        self.assertEqual([a["share_2026_low_pct"], a["share_2026_high_pct"],
                          a["share_2027_low_pct"], a["share_2027_high_pct"]], [3, 4, 7, 9])
        self.assertEqual(a["reused_memory_spec"], "LPDDR4X 4GB")
        self.assertFalse(a["oem_specific_supply_confirmed"])
        keys = ("share_2027_low_pct", "share_2027_high_pct")
        self.assertEqual(len(w._watch_axis_change({}, a, keys, "재생 DRAM")), 1)
        self.assertFalse(w._watch_axis_change(a, a, keys, "재생 DRAM"))
        self.assertTrue(w._watch_axis_change(a, dict(a, share_2027_high_pct=10), keys, "재생 DRAM"))
        item["link"] = "https://www.tomshardware.com/pc-components/dram/reballed"
        self.assertIsNone(w._reballed_smartphone_record(item))

    def test_official_china_essd_cautious_not_confirmed_cancellation(self):
        item = {
            "title": "Module Dumping Drags NAND Spot Prices Lower",
            "description": (
                "China's unproven AI business models made server SSD procurement cautious. "
                "Paid AI subscriptions remain hard to monetize; enterprise SSD procurement has turned conservative. "
                "Demand now rests solely on North American CSPs."
            ),
            "link": "https://www.trendforce.com/research/download/RP261105BM",
            "source": "TrendForce Research",
            "published_kst": "2026-11-05T09:00:00+09:00",
            "fingerprint": "china-essd-official",
            "score": 12,
        }
        record = w._china_essd_demand_record(item)
        self.assertEqual(record["china_procurement_status"], "cautious")
        self.assertEqual(record["north_america_status"], "firm")
        self.assertIsNone(record["confirmed_cancellation_count"])
        self.assertFalse(w._watch_axis_change(record, record, ("china_procurement_status",), "eSSD"))
        item["link"] = "https://fakesite.com/research/download/RP261105BM"
        self.assertIsNone(w._china_essd_demand_record(item))

    def test_regional_memory_upgrade_alert_once_with_persisted_state(self):
        import json
        rb = {
            "title": "Reballed smartphone memory penetration 7–9% in 2027",
            "description": "Penetration 3–4% in 2026 and 7–9% in 2027, LPDDR4X 4GB.",
            "link": "https://www.trendforce.com/presscenter/news/20261106-13297.html",
            "source": "TrendForce",
            "published_kst": "2026-11-06T09:00:00+09:00",
            "fingerprint": "rb-v1", "score": 12,
        }
        essd = {
            "title": "Module Dumping Drags NAND Spot Prices Lower",
            "description": "China server SSD procurement cautious. Enterprise SSD procurement has turned conservative; North American CSPs demand firm.",
            "link": "https://www.trendforce.com/research/download/RP261105BM",
            "source": "TrendForce Research",
            "published_kst": "2026-11-05T09:00:00+09:00",
            "fingerprint": "essd-v1", "score": 12,
        }
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "STATE_PATH", root/"state.json"), patch.object(w, "OUT_DIR", root), \
                 patch.object(w, "PENDING_PATH", root/"pending.json"), patch.object(w, "ALERT_PATH", root/"alert.txt"), \
                 patch.object(w, "STATUS_PATH", root/"status.md"):
                w.write_outputs([rb, essd], [])
                alert = w.ALERT_PATH.read_text()
                self.assertIn("재생 스마트폰 DRAM 침투율", alert)
                self.assertIn("중국과 북미 기업용 SSD", alert)
                pending = json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(pending["reballed_smartphone"]["share_2027_high_pct"], 9)
                self.assertEqual(pending["china_essd_demand"]["china_procurement_status"], "cautious")
                w.STATE_PATH.write_text(json.dumps(pending), encoding="utf-8")
                w.write_outputs([rb, essd], [])
                self.assertFalse(w.ALERT_PATH.exists())


    def test_reclaimed_headline_scored_without_price_word(self):
        item = {
            "title": "메모리 품귀에 폐폰까지 뜯는다…中서 재활용 칩 거래 확산",
            "description": "중국 화창베이 폐휴대폰 분해 칩 거래",
            "source": "조세일보",
            "link": "https://joseilbo.com/news/htmls/2026/10/20261019577666.html",
            "published_kst": "2026-10-19T10:00:00+09:00",
        }
        self.assertTrue(w._is_reclaimed_memory_item(item))
        self.assertGreaterEqual(w._score(item), 8)
        self.assertTrue(w._extract_reclaimed_memory(item)["used_phone_chip_trade_reported"])

    def test_reclaimed_rumor_not_official_or_repeat(self):
        item = {
            "title": "Chinese smartphone brands sourcing salvaged memory from used phones",
            "description": "Some smartphone brands are sourcing salvaged memory chips from used iPhones. "
                           "Memory costs up to RMB 500 more per chip; Shenzhen subsidy RMB 300 rumored.",
            "source": "TrendForce News",
            "link": "https://www.trendforce.com/news/2026/10/19/example/",
            "published_kst": "2026-10-19T11:00:00+09:00",
        }
        self.assertEqual(w._reclaimed_memory_source_rank(item), 2)
        obs = w._extract_reclaimed_memory(item)
        self.assertTrue(obs["smartphone_brand_procurement_reported"])
        self.assertEqual(obs["reported_chip_cost_increase_cny"], 500)
        self.assertEqual(obs["reported_shenzhen_oem_subsidy_cny"], 300)
        self.assertNotIn("smartphone_brand_procurement_official_confirmed", obs)
        merged = w._merge_typed_state(w.RECLAIMED_MEMORY_BASELINE, obs)
        self.assertFalse(merged["smartphone_brand_procurement_official_confirmed"])
        self.assertEqual(w._reclaimed_memory_changes(w.RECLAIMED_MEMORY_BASELINE, merged), [])
        kept = w._merge_reclaimed_memory_state(w.RECLAIMED_MEMORY_BASELINE, obs)
        self.assertEqual(kept["source_url"], w.RECLAIMED_MEMORY_BASELINE["source_url"])

    def test_reclaimed_official_oem_grant_is_not_official_oem_chip_purchase(self):
        item = {
            "title": "深圳手机厂商回收内存芯片补贴正式发布",
            "description": "深圳市正式公布手机厂商采购拆机内存芯片补贴300元政策",
            "source": "深圳市人民政府",
            "link": "https://www.sz.gov.cn/test/local-memory-policy.html",
            "published_kst": "2026-10-20T12:00:00+09:00",
        }
        obs = w._extract_reclaimed_memory(item)
        self.assertIsNotNone(obs)
        self.assertTrue(obs["shenzhen_oem_subsidy_official_confirmed"])
        self.assertFalse(obs.get("smartphone_brand_procurement_official_confirmed", False))
        current = w._merge_reclaimed_memory_state(w.RECLAIMED_MEMORY_BASELINE, obs)
        self.assertTrue(any("보조금 제도 공식 발표" in c
                            for c in w._reclaimed_memory_changes(w.RECLAIMED_MEMORY_BASELINE, current)))

    def test_reclaimed_republishers_preserve_primary_source_url(self):
        baseline = dict(w.RECLAIMED_MEMORY_BASELINE)
        republished = {
            "source": "조세일보",
            "source_url": "https://news.google.com/rss/articles/temporary",
            "source_rank": 2,
            "as_of": "2026-10-20",
            "used_phone_chip_trade_reported": True,
        }
        upgraded = w._merge_reclaimed_memory_state(baseline, republished)
        self.assertEqual(upgraded["source"], baseline["source"])
        self.assertEqual(upgraded["source_url"], baseline["source_url"])
        self.assertFalse(upgraded["smartphone_brand_procurement_official_confirmed"])
        self.assertEqual(w._reclaimed_memory_changes(baseline, upgraded), [])

    def test_reclaimed_consumer_subsidy_never_becomes_chip_sourcing(self):
        item = {
            "title": "China consumer smartphone replacement subsidy policy",
            "description": "Government gives 15%, up to 500 yuan for smartphones. "
                           "Used phone recycling is also encouraged.",
            "source": "NDRC",
            "link": "https://www.ndrc.gov.cn/xxgk/zcfb/tz/202512/t20251230_1402851.html",
            "published_kst": "2026-01-01T00:00:00+09:00",
        }
        self.assertIsNone(w._extract_reclaimed_memory(item))
        self.assertFalse(w.RECLAIMED_MEMORY_BASELINE["shenzhen_oem_subsidy_official_confirmed"])

    def test_reclaimed_delta_threshold_and_official_upgrade(self):
        base = dict(w.RECLAIMED_MEMORY_BASELINE)
        self.assertEqual(w._reclaimed_memory_changes(base, base), [])
        big = dict(base, reported_chip_cost_increase_cny=700)
        self.assertTrue(any("원가 상승폭" in x for x in w._reclaimed_memory_changes(base, big)))
        small = dict(base, reported_chip_cost_increase_cny=550)
        self.assertFalse(any("원가 상승폭" in x for x in w._reclaimed_memory_changes(base, small)))
        confirmed = dict(base, smartphone_brand_procurement_official_confirmed=True)
        self.assertTrue(any("공식 확인" in x for x in w._reclaimed_memory_changes(base, confirmed)))
        self.assertEqual(w._reclaimed_memory_changes(confirmed, confirmed), [])

    def test_reclaimed_one_initial_alert_then_no_rebroadcast(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            with patch.object(w, "STATE_PATH", root / "state.json"), \
                 patch.object(w, "OUT_DIR", root), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                w.write_outputs([], [])
                alert = w.ALERT_PATH.read_text(encoding="utf-8")
                self.assertIn("회수 메모리칩 거래", alert)
                self.assertIn("공식 미확인", alert)
                state = json.loads(w.PENDING_PATH.read_text(encoding="utf-8"))
                self.assertEqual(state["reclaimed_memory_track_version"], 1)
                self.assertFalse(state["reclaimed_memory"]["smartphone_brand_procurement_official_confirmed"])
                w.STATE_PATH.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
                w.write_outputs([], [])
                self.assertFalse(w.ALERT_PATH.exists())
                saved = json.loads(w.PENDING_PATH.read_text(encoding="utf-8"))
                self.assertEqual(saved["reclaimed_memory"]["source_url"], w.RECLAIMED_MEMORY_BASELINE["source_url"])

    def test_4q26_price_forecast_exposes_specific_contract_price_changes(self):
        blob = (
            "4Q26 Contract Prices for Enterprise SSD Surge 23-28% QoQ Against Trend, "
            "Consumer Segments See Only Minimal Compensatory Increases, "
            "Overall NAND Flash Up 15-20% QoQ. "
            "AI Server Demand Continues to Support 4Q26 DRAM Price Hikes."
        )
        details = w._price_change_details("4Q26 Memory Price Forecast", blob)
        self.assertIn("기업용 SSD 계약가: 4Q26 +23~28% QoQ", details)
        self.assertIn("NAND Flash 전체 계약가: 4Q26 +15~20% QoQ", details)
        self.assertTrue(any("DRAM 계약가" in x and "세부 등락률 미제시" in x for x in details))

    def test_dram_bulletin_states_price_type_and_public_numeric_limit(self):
        blob = (
            "Tight supply and robust CSP demand keep DRAM undersupplied; "
            "TrendForce lifts its 4Q26 contract price outlook. "
            "Segment Trends: PC and server lead gains; mobile and consumer cool on high bases."
        )
        details = w._price_change_details("DRAM Market Bulletin - Sep. 23, 2026", blob)
        self.assertTrue(any("DRAM 계약가: 4Q26 전망 상향" in x for x in details))
        self.assertTrue(any("PC·서버 DRAM" in x for x in details))

    def test_hbm_bulletin_does_not_invent_a_numeric_band(self):
        blob = (
            "Amid tight supply and richer HBM4 mix, TrendForce sharply lifts its 2027 HBM price outlook. "
            "8-Hi leads shipments and has a per-Gb premium over 12-Hi."
        )
        details = w._price_change_details("HBM Market Bulletin - Sep. 22, 2026", blob)
        self.assertTrue(any("2027년 전망 상향" in x for x in details))
        self.assertTrue(any("새 등락률·단가 범위 미제시" in x for x in details))
        self.assertTrue(any("8단 HBM" in x for x in details))

    def test_hbm_market_pricing_extracts_121_and_8hi_premium(self):
        item = {
            "title": "TrendForce 2027 HBM Blended ASP outlook",
            "description": (
                "트렌드포스는 2027년 HBM의 제품별 판매 비중을 반영한 평균판매가격(Blended ASP)이 "
                "전년 대비 121% 상승할 것으로 봤다. 8단 HBM의 Gb당 판매가격은 12단 제품보다 "
                "약 10~20% 높게 형성될 전망이며 8단 제품을 우선 적용할 것으로 예상된다."
            ),
            "source": "한국경제TV",
            "link": "https://www.wowtv.co.kr/NewsCenter/News/Read?articleId=A202609290194",
            "published_kst": "2026-09-29T18:00:00+09:00",
        }
        obs = w._extract_hbm_market_pricing(item)
        self.assertEqual(obs["blended_asp_yoy_pct"], 121.0)
        self.assertEqual(obs["eight_hi_premium_min_pct"], 10.0)
        self.assertEqual(obs["eight_hi_premium_max_pct"], 20.0)
        self.assertEqual(obs["mainstream_layers"], 8)

    def test_official_trendforce_source_is_not_overwritten_by_republisher(self):
        old = dict(w.HBM_MARKET_PRICE_BASELINE)
        republisher = {
            "period": "2027",
            "blended_asp_yoy_pct": 121.0,
            "source": "조선비즈",
            "source_url": "https://biz.chosun.com/test",
            "source_rank": 2,
            "as_of": "2026-09-29",
        }
        merged = w._merge_hbm_market_pricing(old, republisher)
        self.assertEqual(merged["source"], "TrendForce")
        self.assertIn("trendforce.com/presscenter", merged["source_url"])

    def test_trendforce_press_date_parses_official_url(self):
        d = w._trendforce_press_date("https://www.trendforce.com/presscenter/news/20260929-13255.html")
        self.assertEqual(d.date().isoformat(), "2026-09-29")

    def test_hbm_market_pricing_thresholds(self):
        old = dict(w.HBM_MARKET_PRICE_BASELINE)
        small = dict(old, blended_asp_yoy_pct=128.0)
        big = dict(old, blended_asp_yoy_pct=132.0)
        self.assertFalse(any("Blended ASP" in x for x in w._hbm_market_pricing_changes(old, small)))
        self.assertTrue(any("Blended ASP" in x for x in w._hbm_market_pricing_changes(old, big)))
        premium = dict(old, eight_hi_premium_min_pct=15.0)
        self.assertTrue(any("프리미엄 하단" in x for x in w._hbm_market_pricing_changes(old, premium)))

    def test_hbm_market_alert_format_version_is_precise_v2(self):
        self.assertEqual(w.HBM_MARKET_ALERT_FORMAT_VERSION, 2)
        self.assertEqual(w.HBM_MARKET_PRICE_BASELINE["blended_asp_yoy_pct"], 121.0)
        self.assertEqual(w.HBM_MARKET_PRICE_BASELINE["eight_hi_premium_min_pct"], 10.0)
        self.assertEqual(w.HBM_MARKET_PRICE_BASELINE["eight_hi_premium_max_pct"], 20.0)

    def test_hbm_market_pricing_stack_regime_change_alerts(self):
        old = dict(w.HBM_MARKET_PRICE_BASELINE)
        new = dict(old, mainstream_layers=12)
        self.assertTrue(any("8단→12단" in x for x in w._hbm_market_pricing_changes(old, new)))

    def test_hbm_market_break_even_summary_uses_8hi_premium(self):
        text = w._hbm_market_break_even_summary(w.HBM_MARKET_PRICE_BASELINE)
        self.assertIn("스택당 비트 -33.3%", text)
        self.assertIn("+25.0~36.4%", text)

    def test_partial_121pct_republisher_without_trendforce_name_is_suppressed(self):
        item = {
            "title": "“내년 HBM 가격 121% 오른다…AI發 공급부족 지속”",
            "description": "",
            "source": "v.daum.net",
            "link": "https://example.com/repub",
            "published_kst": "2026-09-29T19:03:13+09:00",
        }
        self.assertTrue(w._is_hbm_market_pricing_republisher(item))

    def test_partial_average_price_republisher_is_suppressed(self):
        item = {
            "title": "“내년 HBM 평균판매가격 121% 오른다…공급 부족 현상”",
            "description": "",
            "source": "매일경제",
            "link": "https://example.com/repub2",
            "published_kst": "2026-09-29T19:02:42+09:00",
        }
        self.assertTrue(w._is_hbm_market_pricing_republisher(item))

    def test_market_pricing_republisher_is_typed_not_generic(self):
        item = {
            "title": "내년 HBM 평균판매가 121% 오른다… AI 수요에 공급 부족 지속",
            "description": "TrendForce says 2027 HBM Blended ASP rises 121% and 8-Hi leads shipments.",
            "source": "조선비즈",
            "link": "https://example.com/repub",
            "published_kst": "2026-09-29T18:14:00+09:00",
        }
        self.assertIsNotNone(w._extract_hbm_market_pricing(item))

    def test_bernstein_memory_cycle_extracts_current_baseline(self):
        item = {
            "title": "Bernstein memory supercycle update",
            "description": (
                "Conventional memory prices rise by the mid-teens to 20% in the third quarter, "
                "followed by a high-single-digit rise in the fourth quarter. "
                "Shortages persist in 2027 and prices normalize in 2028. "
                "Long-term agreements cap further price increases."
            ),
            "source": "Investing.com",
            "link": "https://example.com/bernstein",
            "published_kst": "2026-09-30T01:56:00+09:00",
        }
        obs = w._extract_bernstein_memory_cycle(item)
        self.assertEqual(obs["q3_2026_price_band"], "mid-teens~20%")
        self.assertEqual(obs["q4_2026_price_band"], "high-single-digit")
        self.assertEqual(obs["shortage_through_year"], 2027)
        self.assertEqual(obs["normalization_year"], 2028)
        self.assertTrue(obs["lta_caps_price_increases"])

    def test_bernstein_memory_cycle_only_alerts_on_state_change(self):
        old = dict(w.BERNSTEIN_MEMORY_CYCLE_BASELINE)
        same = dict(old)
        changed = dict(old, normalization_year=2029)
        self.assertEqual(w._bernstein_memory_cycle_changes(old, same), [])
        self.assertTrue(any("2028→2029" in x for x in w._bernstein_memory_cycle_changes(old, changed)))

    def test_bernstein_article_is_typed_not_generic(self):
        item = {
            "title": "Memory Supercycle Intensifies: Bernstein Sees DRAM, NAND Prices Up Nearly 20% This Quarter",
            "description": "Shortages persist in 2027; normalization is expected in 2028 and LTAs cap price increases.",
        }
        self.assertTrue(w._is_bernstein_memory_cycle_item(item))

    def test_nand_divergence_baseline_and_thresholds(self):
        old = dict(w.NAND_DIVERGENCE_BASELINE)
        self.assertEqual(old["enterprise_direction"], "up")
        self.assertEqual(old["consumer_direction"], "weak")
        self.assertEqual(w._nand_divergence_changes(old, dict(old)), [])
        self.assertTrue(any("소비자 SSD/UFS 방향" in x for x in w._nand_divergence_changes(old, dict(old, consumer_direction="recovery"))))

    def test_nand_divergence_extracts_official_4q26_structure(self):
        item = {
            "title": "4Q26 Memory Price Forecast",
            "description": (
                "Enterprise SSD surge 23-28% QoQ. Consumer segments see only minimal compensatory increases. "
                "Overall NAND Flash up 15-20% QoQ. QLC enterprise SSD expands on KV cache offloading."
            ),
            "source": "TrendForce Research",
            "link": "https://www.trendforce.com/research/download/RP260924PL",
            "published_kst": "2026-09-24T09:00:00+09:00",
        }
        obs = w._extract_nand_divergence(item)
        self.assertEqual(obs["enterprise_direction"], "up")
        self.assertEqual(obs["consumer_direction"], "weak")
        self.assertEqual(obs["enterprise_ssd_q4_min_pct"], 23.0)
        self.assertTrue(obs["kv_cache_qlc"])

    def test_legacy_dram_unverified_edgewater_is_not_promoted(self):
        item = {
            "title": "Edgewater says Samsung may extend LP4X support to 2028",
            "description": "SK Hynix plans LP4 EOL in 2027; second-tier fulfillment 50%.",
            "source": "Edgewater",
            "link": "https://example.com/edgewater",
            "published_kst": "2026-09-30T09:00:00+09:00",
        }
        self.assertIsNone(w._extract_legacy_dram_state(item))

    def test_legacy_dram_official_confirmation_promotes(self):
        item = {
            "title": "Samsung LPDDR4X support extension",
            "description": "Samsung LPDDR4X support extended through 2028.",
            "source": "Samsung",
            "link": "https://news.samsung.com/example",
            "published_kst": "2026-10-01T09:00:00+09:00",
        }
        obs = w._extract_legacy_dram_state(item)
        self.assertEqual(obs["samsung_lp4x_support_end_year"], 2028)
        self.assertTrue(any("신규 확인" in x for x in w._legacy_dram_changes({}, obs)))

    def test_nand_wafer_contract_title_is_not_misclassified_as_dram_capa(self):
        self.assertEqual(w.classify("NAND Flash Wafer Contract Price Sep. 2026"), "NAND/eSSD")
        with patch.object(w, "_fetch", side_effect=RuntimeError("offline")):
            translated = w._translate_to_ko("NAND Flash Wafer Contract Price Sep. 2026")
        self.assertIn("NAND Flash 웨이퍼 계약가", translated)
        self.assertNotIn("DRAM 웨이퍼", translated)

    def test_sparse_monthly_price_sheet_is_suppressed(self):
        details = w._price_change_details("NAND Flash Contract Price Sep. 2026", "NAND Flash Contract Price Sep. 2026")
        signals = w._market_signal_details("NAND Flash Contract Price Sep. 2026", "NAND Flash Contract Price Sep. 2026")
        self.assertTrue(w._is_sparse_price_sheet("NAND Flash Contract Price Sep. 2026", details, signals))

    def test_public_nand_summary_is_substantive_and_not_suppressed(self):
        blob = (
            "As original manufacturers shift production capacity to high-layer 3D processes, "
            "niche NAND Flash prices remain high. Buyer cost pressure and supply discrepancies "
            "limit further price increases."
        )
        details = w._price_change_details("NAND Flash Contract Price Sep. 2026", blob)
        signals = w._market_signal_details("NAND Flash Contract Price Sep. 2026", blob)
        self.assertTrue(any("고단수 3D NAND" in x for x in signals))
        self.assertTrue(any("높은 수준" in x for x in signals))
        self.assertFalse(w._is_sparse_price_sheet("NAND Flash Contract Price Sep. 2026", details, signals))

    def test_bernstein_this_quarter_headline_routes_to_typed_state(self):
        item = {
            "title": "Memory Supercycle Intensifies: Bernstein Sees DRAM, NAND Prices Up Nearly 20% This Quarter",
            "description": "",
            "source": "finance.biggo.com",
            "link": "https://example.com/bernstein",
            "published_kst": "2026-09-30T00:35:00+09:00",
        }
        self.assertTrue(w._is_bernstein_memory_cycle_item(item))

    def test_trendforce_4q26_revision_extracts_latest_official_ranges(self):
        item = {
            "title": "AI Server Demand Sustains Memory Contract Price Increases in 4Q26, While Consumer-Side Pressure Persists, Says TrendForce",
            "description": (
                "Conventional DRAM contract prices are projected to grow 10-15% QoQ in 4Q26, "
                "while NAND Flash contract prices are expected to increase 15-20%. "
                "Enterprise SSD contract prices surge 23-28% QoQ."
            ),
            "source": "TrendForce",
            "link": "https://www.trendforce.com/presscenter/news/20260930-13258.html",
            "published_kst": "2026-09-30T09:00:00+09:00",
        }
        obs = w._extract_trendforce_4q26_revision(item)
        self.assertEqual(obs["conventional_dram_min_pct"], 10.0)
        self.assertEqual(obs["conventional_dram_max_pct"], 15.0)
        self.assertEqual(obs["overall_nand_min_pct"], 15.0)
        self.assertEqual(obs["overall_nand_max_pct"], 20.0)
        self.assertEqual(obs["enterprise_ssd_min_pct"], 23.0)
        self.assertEqual(obs["enterprise_ssd_max_pct"], 28.0)

    def test_trendforce_essd_structural_demand_extracts_80pct_and_committed_supply(self):
        item = {
            "title": "AI Server Demand Sustains Memory Contract Price Increases in 4Q26, Says TrendForce",
            "description": (
                "Enterprise SSD bit demand is projected to grow by more than 80% YoY in 2026. "
                "Most incremental supply has already been committed, leaving little available on the open market. "
                "Suppliers are expanding QLC capacity and PCIe 6.0 adoption is ramping. "
                "Consumer demand remains weak."
            ),
            "source": "TrendForce",
            "link": "https://www.trendforce.com/presscenter/news/20260930-13258.html",
            "published_kst": "2026-09-30T09:00:00+09:00",
        }
        obs = w._extract_nand_divergence(item)
        self.assertIsNotNone(obs)
        self.assertEqual(obs["essd_bit_demand_yoy_min_pct"], 80.0)
        self.assertTrue(obs["incremental_supply_mostly_committed"])
        self.assertTrue(obs["qlc_capacity_expansion"])
        self.assertTrue(obs["pcie6_adoption_ramping"])

    def test_nand_divergence_v2_baseline_tracks_capacity_and_easing_timeline(self):
        b = w.NAND_DIVERGENCE_BASELINE
        self.assertEqual(w.NAND_DIVERGENCE_TRACK_VERSION, 2)
        self.assertEqual(b["essd_bit_demand_yoy_min_pct"], 80.0)
        self.assertTrue(b["incremental_supply_mostly_committed"])
        self.assertEqual((b["new_nand_capacity_start_year"], b["new_nand_capacity_end_year"]), (2027, 2028))
        self.assertEqual((b["trendforce_nand_easing_half"], b["trendforce_nand_easing_year"]), ("2H", 2027))
        self.assertEqual(b["secondary_industry_new_fab_earliest_year"], 2028)
        self.assertFalse(b["secondary_industry_new_fab_timeline_official"])

    def test_nand_2028_fab_timeline_keeps_secondary_source_separate_from_trendforce(self):
        item = {
            "title": "글로벌 낸드 제조사, 캐파 확대 위한 증설 검토",
            "description": (
                "업계 관계자는 신규 공장이 완공되려면 최소 2028년은 돼야 한다고 밝혔다. "
                "기업용 SSD 수요 증가와 추가 공급량 계약도 이어지고 있다."
            ),
            "source": "뉴시스",
            "link": "https://www.newsis.com/view/NISX20261002_0003812363",
            "published_kst": "2026-10-04T17:00:00+09:00",
        }
        obs = w._extract_nand_divergence(item)
        self.assertIsNotNone(obs)
        self.assertEqual(obs["secondary_industry_new_fab_earliest_year"], 2028)
        self.assertFalse(obs["secondary_industry_new_fab_timeline_official"])
        self.assertIn("뉴시스", obs["secondary_fab_timeline_source_kind"])
        self.assertEqual(
            obs["secondary_fab_timeline_source_url"],
            "https://www.newsis.com/view/NISX20261002_0003812363",
        )

    def test_essd_bit_demand_only_alerts_on_material_revision(self):
        old = dict(w.NAND_DIVERGENCE_BASELINE)
        small = dict(old, essd_bit_demand_yoy_min_pct=85.0)
        big = dict(old, essd_bit_demand_yoy_min_pct=95.0)
        self.assertFalse(any("비트 수요" in x for x in w._nand_divergence_changes(old, small)))
        self.assertTrue(any("+80%→+95%" in x for x in w._nand_divergence_changes(old, big)))

    def test_trendforce_4q26_revision_compares_july_to_september(self):
        old = dict(w.TREND_4Q26_PRIOR_BASELINE)
        new = dict(w.TREND_4Q26_CURRENT_BASELINE)
        changes = w._trendforce_4q26_revision_changes(old, new)
        self.assertIn("Conventional DRAM: +3~8%→+10~15% QoQ", changes)
        self.assertIn("NAND Flash: +0~5%→+15~20% QoQ", changes)
        self.assertIn("Enterprise SSD: +23~28% QoQ 신규 기준", changes)
        summary = w._trendforce_4q26_revision_summary(old, new)
        self.assertIn("DRAM 밴드 중간값 5.5%→12.5% (+7.0%p)", summary)
        self.assertIn("NAND 밴드 중간값 2.5%→17.5% (+15.0%p)", summary)

    def test_trendforce_3q4q_pace_summary_matches_sep_chart(self):
        s = dict(w.TREND_3Q4Q_PACE_BASELINE)
        summary = w._trend_3q4q_pace_summary(s)
        self.assertIn("Conventional DRAM: 3Q +13~18%→4Q +10~15% (둔화, 중간값 -3.0%p)", summary)
        self.assertIn("HBM Blended: 3Q +8~13%→4Q +15~20% (가속, 중간값 +7.0%p)", summary)
        self.assertIn("Total NAND Flash: 3Q +18~23%→4Q +15~20% (둔화, 중간값 -3.0%p)", summary)
        self.assertEqual(s["q4_enterprise_ssd_min_pct"], 23.0)
        self.assertEqual(s["q4_enterprise_ssd_max_pct"], 28.0)

    def test_alert_semantic_signature_ignores_only_query_timestamp(self):
        a = "[메모리 수급 변화 감지]\n조회 2026-10-01 19:27 KST · 핵심 변화 2건\nDRAM +10~15%"
        b = "[메모리 수급 변화 감지]\n조회 2026-10-01 19:31 KST · 핵심 변화 2건\nDRAM +10~15%"
        c = "[메모리 수급 변화 감지]\n조회 2026-10-01 19:31 KST · 핵심 변화 2건\nDRAM +15~20%"
        self.assertEqual(w.alert_semantic_signature(a), w.alert_semantic_signature(b))
        self.assertNotEqual(w.alert_semantic_signature(a), w.alert_semantic_signature(c))

    def test_goldman_memory_headline_becomes_substantive(self):
        title = (
            "Storage Price Hikes Are Far From Over! Goldman Sachs: Q4 ASP Forecast Beats Expectations "
            "and eSSD Adoption Accelerates, Reaffirms Buy on Samsung and SK Hynix"
        )
        details = w._market_signal_details(title, title)
        joined = " ".join(details)
        self.assertIn("Goldman Sachs가 4Q 메모리 평균판매단가 전망", joined)
        self.assertIn("기업용 SSD(eSSD) 채택 가속", joined)
        self.assertIn("삼성전자·SK하이닉스", joined)
        self.assertIn("구체 상승률은 확인되지 않아 숫자를 추정하지 않음", joined)
        meaning = w._meaning_line(title, title)
        self.assertIn("NAND 제품혼합·평균판매단가", meaning)

    def test_korea_earnings_consensus_is_typed_not_generic(self):
        item = {
            "title": "삼성전자 SK하이닉스 합산 영업이익 올해 640조서 내년 950조로 50% 증가 전망, HBM 가격 상승이 견인차",
            "description": "FnGuide 시장 컨센서스",
            "source": "비즈니스포스트",
            "link": "https://example.com/korea-memory",
            "published_kst": "2026-09-30T17:22:52+09:00",
        }
        obs = w._extract_korea_memory_earnings_state(item)
        self.assertEqual(obs["current_combined_op_krw_trn"], 640.0)
        self.assertEqual(obs["next_combined_op_krw_trn"], 950.0)
        self.assertAlmostEqual(obs["implied_growth_pct"], 48.4375)

    def test_micron_75pct_supply_is_typed_state(self):
        item = {
            "title": "Micron CEO: More than 75% of 2027 output already committed",
            "description": "Memory supply is committed across SCA and non-SCA customers.",
            "source": "Investing.com",
            "link": "https://www.investing.com/example",
            "published_kst": "2026-10-02T05:37:00+09:00",
        }
        obs = w._extract_micron_supply_commitment(item)
        self.assertEqual(obs["commitment_year"], 2027)
        self.assertEqual(obs["output_committed_min_pct"], 75.0)
        self.assertEqual(w._micron_supply_commitment_changes(w.MICRON_SUPPLY_COMMITMENT_BASELINE, obs), [])

    def test_trendforce_relative_spread_summary_flags_hbm_regime_flip(self):
        s = dict(w.TREND_3Q4Q_PACE_BASELINE)
        lines = w._trend_relative_spread_summary(s)
        joined = " ".join(lines)
        self.assertIn("3Q -5.0%p→4Q +5.0%p", joined)
        self.assertIn("+10.0%p 스윙", joined)
        self.assertIn("전체 NAND보다 +8.0%p", joined)
        self.assertIn("국면 전환", joined)

    def test_micron_q1_implied_operating_profit_and_sca_2031_tracking(self):
        item = {
            "title": "Micron Q4 FY2026 earnings and strategic customer agreements",
            "description": (
                "Micron has signed 26 SCAs covering more than 35% of revenue through 2030, "
                "with extensions to 2031. More than 75% of 2027 output is committed. "
                "FQ1-27 revenue $61.5 billion, gross margin 86.25%, operating expenses $2.06 billion."
            ),
            "source": "Micron",
            "link": "https://investors.micron.com/example",
            "published_kst": "2026-10-03T09:00:00+09:00",
        }
        obs = w._extract_micron_supply_commitment(item)
        self.assertEqual(obs["output_committed_min_pct"], 75.0)
        self.assertEqual(obs["sca_count"], 26)
        self.assertEqual(obs["sca_revenue_share_2030_pct"], 35.0)
        self.assertEqual(obs["sca_end_year"], 2031)
        self.assertAlmostEqual(obs["fq1_27_implied_op_usd_bn"], 50.98, places=1)

    def test_goldman_structural_memory_baseline_locks_chart_and_official_token_source(self):
        b = w.GOLDMAN_STRUCTURAL_MEMORY_BASELINE
        self.assertEqual(b["token_consumption_2030_x"], 24.0)
        self.assertEqual(b["token_consumption_2030_monthly_quadrillion"], 120.0)
        self.assertTrue(b["token_forecast_official_confirmed"])
        self.assertEqual(
            [b["dram_undersupply_2026_pct"], b["dram_undersupply_2027_pct"], b["dram_undersupply_2028_pct"]],
            [5.0, 5.9, 3.9],
        )
        self.assertEqual(
            [b["nand_undersupply_2026_pct"], b["nand_undersupply_2027_pct"], b["nand_undersupply_2028_pct"]],
            [4.4, 4.6, 3.0],
        )
        self.assertTrue(b["undersupply_2029_2030_likely"])
        self.assertFalse(b["undersupply_2029_2030_official_public_confirmed"])

    def test_goldman_official_token_forecast_extracts_24x_and_120_quadrillion(self):
        item = {
            "title": "AI Agents Forecast to Boost Tech Cash Flow as Usage Soars | Goldman Sachs",
            "description": (
                "Goldman Sachs Research expects token consumption to multiply 24 times by 2030, "
                "reaching 120 quadrillion tokens per month."
            ),
            "source": "Goldman Sachs",
            "link": "https://www.goldmansachs.com/insights/articles/ai-agents-forecast-to-boost-tech-cash-flow-as-usage-soars",
            "published_kst": "2026-05-20T21:00:00+09:00",
        }
        obs = w._extract_goldman_structural_memory(item)
        self.assertIsNotNone(obs)
        self.assertEqual(obs["token_consumption_2030_x"], 24.0)
        self.assertEqual(obs["token_consumption_2030_monthly_quadrillion"], 120.0)
        self.assertTrue(obs["token_forecast_official_confirmed"])
        self.assertEqual(obs["source_rank"], 3)

    def test_goldman_secondary_memory_balance_extracts_2026_to_2028_without_overpromoting_2029_30(self):
        item = {
            "title": "Goldman memory and storage supply-demand outlook",
            "description": (
                "DRAM supply-demand deficit 5.0% / 5.9% / 3.9% for 2026E / 2027E / 2028E. "
                "NAND supply-demand deficit 4.4% / 4.6% / 3.0% for 2026E / 2027E / 2028E. "
                "The market may remain undersupplied in 2029-2030 as well."
            ),
            "source": "Hilo Research",
            "link": "https://www.xxquant.com/en/institution/institutional-research/e4559cb64799383337f1531cfa347ef3",
            "published_kst": "2026-09-01T09:00:00+09:00",
        }
        obs = w._extract_goldman_structural_memory(item)
        self.assertIsNotNone(obs)
        self.assertEqual(obs["dram_undersupply_2027_pct"], 5.9)
        self.assertEqual(obs["nand_undersupply_2028_pct"], 3.0)
        self.assertTrue(obs["undersupply_2029_2030_likely"])
        self.assertFalse(obs.get("undersupply_2029_2030_official_public_confirmed", False))
        merged = w._merge_typed_state(w.GOLDMAN_STRUCTURAL_MEMORY_BASELINE, obs)
        self.assertEqual(w._goldman_structural_memory_changes(w.GOLDMAN_STRUCTURAL_MEMORY_BASELINE, merged), [])

    def test_goldman_memory_duration_alerts_on_material_deficit_revision_and_official_confirmation(self):
        old = dict(w.GOLDMAN_STRUCTURAL_MEMORY_BASELINE)
        revised = dict(old, dram_undersupply_2027_pct=6.6)
        changes = w._goldman_structural_memory_changes(old, revised)
        self.assertTrue(any("5.9%→6.6%" in x for x in changes))
        confirmed = dict(old, undersupply_2029_2030_official_public_confirmed=True)
        changes2 = w._goldman_structural_memory_changes(old, confirmed)
        self.assertTrue(any("공개 공식자료 확인으로 승격" in x for x in changes2))

    def test_goldman_untrusted_repost_does_not_promote_structural_state(self):
        item = {
            "title": "Goldman Sachs DRAM NAND undersupply to 2030",
            "description": "DRAM and NAND may remain undersupplied in 2029-2030. Token demand 24x by 2030.",
            "source": "Random Blog",
            "link": "https://example.com/goldman-memory",
            "published_kst": "2026-10-05T09:00:00+09:00",
        }
        self.assertTrue(w._is_goldman_structural_memory_item(item))
        self.assertIsNone(w._extract_goldman_structural_memory(item))

    def test_ymtc_duration_baseline_preserves_anonymous_scope_and_counterpoint_metrics(self):
        b = w.YMTC_NAND_DURATION_BASELINE
        self.assertEqual(b["shortage_through_year"], 2029)
        self.assertFalse(b["shortage_official_guidance"])
        self.assertTrue(b["anonymous_employee_source"])
        self.assertEqual(b["q2_2026_nand_shipment_share_pct"], 14.0)
        self.assertEqual(b["q2_2026_nand_shipment_rank"], 3)
        self.assertEqual(b["q2_2026_essd_bit_share_pct"], 48.0)
        self.assertIn("global memory", b["shortage_scope"])

    def test_ymtc_anonymous_three_year_shortage_is_not_promoted_to_official_guidance(self):
        item = {
            "title": "China's YMTC raises chip prices as it braces for three more years of memory shortages",
            "description": (
                "A company employee who spoke to The Wire China on condition of anonymity said "
                "the global memory shortage could last another three years, roughly until late 2029. "
                "YMTC has raised prices and moved production capacity toward higher-margin products."
            ),
            "source": "TweakTown",
            "link": "https://www.tweaktown.com/news/113914/example.html",
            "published_kst": "2026-10-06T10:00:00+09:00",
        }
        obs = w._extract_ymtc_nand_duration(item)
        self.assertIsNotNone(obs)
        self.assertEqual(obs["shortage_through_year"], 2029)
        self.assertFalse(obs["shortage_official_guidance"])
        self.assertTrue(obs["anonymous_employee_source"])
        self.assertTrue(obs["price_increase_reported"])
        self.assertTrue(obs["capacity_shift_high_margin_reported"])
        self.assertIn("global memory", obs["shortage_scope"])

    def test_ymtc_counterpoint_q2_metrics_extract_from_official_source(self):
        item = {
            "title": "Server-Led eSSDs Hit 48% of NAND Shipments; YMTC Enters Global Top Three",
            "description": (
                "In Q2 2026 YMTC climbed to third place with a 14% shipment share. "
                "Enterprise SSDs reached 48% of total NAND bits shipped, up from 26% a year earlier. "
                "Consumer products faced a supply shortage."
            ),
            "source": "Counterpoint Research",
            "link": "https://counterpointresearch.com/default.htm/insights/server-led-essds-hit-48-percent-of-nand-shipments",
            "published_kst": "2026-08-12T09:00:00+09:00",
        }
        obs = w._extract_ymtc_nand_duration(item)
        self.assertIsNotNone(obs)
        self.assertEqual(obs["q2_2026_nand_shipment_share_pct"], 14.0)
        self.assertEqual(obs["q2_2026_nand_shipment_rank"], 3)
        self.assertEqual(obs["q2_2026_essd_bit_share_pct"], 48.0)
        self.assertEqual(obs["q2_2025_essd_bit_share_pct"], 26.0)
        self.assertTrue(obs["consumer_nand_supply_short"])
        self.assertEqual(obs["source_rank"], 3)

    def test_ymtc_duration_alerts_if_end_year_or_officiality_changes(self):
        old = dict(w.YMTC_NAND_DURATION_BASELINE)
        moved = dict(old, shortage_through_year=2030)
        self.assertTrue(any("2029→2030" in x for x in w._ymtc_nand_duration_changes(old, moved)))
        official = dict(old, shortage_official_guidance=True)
        self.assertTrue(any("익명·보도→공식" in x for x in w._ymtc_nand_duration_changes(old, official)))

    def test_ymtc_secondary_cannot_clear_original_anonymous_provenance(self):
        old = dict(w.YMTC_NAND_DURATION_BASELINE)
        self.assertTrue(old["anonymous_employee_source"])
        obs = {
            "shortage_through_year": 2029,
            "shortage_official_guidance": False,
            "source": "XenoSpectrum",
            "source_url": "https://xenospectrum.com/en/ymtc-memory-shortage-nand-outlook/",
            "source_rank": 2,
        }
        merged = w._merge_ymtc_nand_state(old, obs)
        self.assertTrue(merged["anonymous_employee_source"])
        self.assertEqual(
            merged["source_url"],
            "https://www.thewirechina.com/2026/10/04/the-survivor/",
        )

    def test_ymtc_official_guidance_can_supersede_anonymous_status(self):
        old = dict(w.YMTC_NAND_DURATION_BASELINE)
        obs = {
            "shortage_through_year": 2030,
            "shortage_official_guidance": True,
            "anonymous_employee_source": False,
            "source": "YMTC",
            "source_url": "https://www.ymtc.com/example",
            "source_rank": 4,
        }
        merged = w._merge_ymtc_nand_state(old, obs)
        self.assertTrue(merged["shortage_official_guidance"])
        self.assertFalse(merged["anonymous_employee_source"])
        self.assertEqual(merged["source"], "YMTC")

    def test_ymtc_untrusted_repost_is_not_promoted(self):
        item = {
            "title": "YMTC NAND shortage may last until 2029",
            "description": "YMTC raises prices and expects shortages for three more years.",
            "source": "Random Blog",
            "link": "https://example.com/ymtc",
            "published_kst": "2026-10-06T10:00:00+09:00",
        }
        self.assertTrue(w._is_ymtc_nand_duration_item(item))
        self.assertIsNone(w._extract_ymtc_nand_duration(item))

    def test_dgx_spark_official_64gb_state_extracts_capacity_price_and_cluster_limits(self):
        item = {
            "title": "NVIDIA DGX Spark 64GB Gives Developers More Ways to Build and Scale Local AI",
            "description": (
                "DGX Spark is available with 64GB of unified memory and supports up to 100-billion-parameter models. "
                "Two 64GB units connect over 200 GbE, pool memory to 128GB, support up to 200-billion-parameter models, "
                "and in NVIDIA's Qwen 3.8 27B test delivered up to 1.7x performance. "
                "Available Friday, Oct. 23, starting at $4,999."
            ),
            "source": "NVIDIA",
            "link": "https://blogs.nvidia.com/blog/local-ai-dgx-spark-64gb-sync/",
            "published_kst": "2026-10-02T22:00:00+09:00",
        }
        obs = w._extract_dgx_spark_memory_price(item)
        self.assertIsNotNone(obs)
        self.assertEqual(obs["sku_64_memory_gb"], 64)
        self.assertEqual(obs["sku_64_price_usd"], 4999.0)
        self.assertEqual(obs["sku_64_available_date"], "2026-10-23")
        self.assertEqual(obs["sku_64_model_limit_b"], 100.0)
        self.assertEqual(obs["cluster_memory_gb"], 128)
        self.assertEqual(obs["cluster_model_limit_b"], 200.0)
        self.assertEqual(obs["cluster_speedup_x"], 1.7)
        self.assertEqual(obs["cluster_interconnect_gbps"], 200)

    def test_dgx_spark_128gb_reprice_parses_new_price_not_old_from_price(self):
        item = {
            "title": "Nvidia DGX Spark 128GB price jumps to $6,950 amid memory crunch",
            "description": (
                "Nvidia jacked the price of its 128 GB DGX Spark on Friday to $6,950. "
                "The system is amid a memory crunch, and skyrocketing memory prices are to blame for the price adjustment."
            ),
            "source": "The Register",
            "link": "https://www.theregister.com/systems/2026/10/02/nvidia-debuts-4999-dgx-spark-with-half-the-ram-and-storage-amid-memory-crunch/5300622",
            "published_kst": "2026-10-02T23:00:00+09:00",
        }
        obs = w._extract_dgx_spark_memory_price(item)
        self.assertIsNotNone(obs)
        self.assertEqual(obs["sku_128_memory_gb"], 128)
        self.assertEqual(obs["sku_128_fe_price_usd"], 6950.0)
        self.assertIsNone(obs.get("sku_128_fe_price_official_confirmed"))
        self.assertTrue(obs["memory_supply_cost_pressure"])

    def test_dgx_spark_128gb_price_only_becomes_official_when_nvidia_source_states_it(self):
        item = {
            "title": "NVIDIA DGX Spark 128GB pricing update",
            "description": "DGX Spark 128GB Founders Edition is now priced at $6,950.",
            "source": "NVIDIA",
            "link": "https://blogs.nvidia.com/blog/example-dgx-spark-price/",
            "published_kst": "2026-10-03T09:00:00+09:00",
        }
        obs = w._extract_dgx_spark_memory_price(item)
        self.assertIsNotNone(obs)
        self.assertEqual(obs["sku_128_fe_price_usd"], 6950.0)
        self.assertTrue(obs["sku_128_fe_price_official_confirmed"])

    def test_dgx_spark_official_source_keeps_primary_provenance_and_oem_list(self):
        item = {
            "title": "NVIDIA DGX Spark 64GB Gives Developers More Ways to Build and Scale Local AI",
            "description": (
                "Starting Oct. 23, DGX Spark 64GB starts at $4,999 from Acer, ASUS, Dell, "
                "Gigabyte, HP and MSI. It is available exclusively from manufacturer partners."
            ),
            "source": "NVIDIA",
            "link": "https://blogs.nvidia.com/blog/local-ai-dgx-spark-64gb-sync/",
            "published_kst": "2026-10-02T22:00:00+09:00",
        }
        obs = w._extract_dgx_spark_memory_price(item)
        self.assertIsNotNone(obs)
        self.assertTrue(obs["sku_64_price_official_confirmed"])
        self.assertEqual(obs["oem_partner_count"], 6)
        self.assertEqual(obs["oem_partners"], "Acer, ASUS, Dell, Gigabyte, HP, MSI")
        self.assertEqual(obs["source_rank"], 3)

    def test_dgx_spark_secondary_6950_does_not_become_official_or_replace_primary_source(self):
        item = {
            "title": "Nvidia DGX Spark 128GB jumps to $6,950",
            "description": (
                "The 128GB Founders Edition price increased to $6,950 amid memory supply constraints."
            ),
            "source": "The Register",
            "link": "https://www.theregister.com/systems/2026/10/02/nvidia-debuts-4999-dgx-spark-with-half-the-ram-and-storage-amid-memory-crunch/5300622",
            "published_kst": "2026-10-02T23:00:00+09:00",
        }
        obs = w._extract_dgx_spark_memory_price(item)
        self.assertIsNotNone(obs)
        self.assertFalse(obs.get("sku_128_fe_price_official_confirmed", False))
        self.assertIn("신뢰보도", obs["sku_128_fe_price_source_kind"])
        merged = w._merge_typed_state(w.DGX_SPARK_MEMORY_PRICE_BASELINE, obs)
        self.assertEqual(
            merged["source_url"],
            "https://blogs.nvidia.com/blog/local-ai-dgx-spark-64gb-sync/",
        )
        self.assertFalse(merged["sku_128_fe_price_official_confirmed"])

    def test_dgx_spark_typed_state_only_alerts_when_tracked_fact_changes(self):
        same = dict(w.DGX_SPARK_MEMORY_PRICE_BASELINE)
        self.assertEqual(w._dgx_spark_memory_price_changes(w.DGX_SPARK_MEMORY_PRICE_BASELINE, same), [])
        moved = dict(same, sku_128_fe_price_usd=7499.0)
        changes = w._dgx_spark_memory_price_changes(w.DGX_SPARK_MEMORY_PRICE_BASELINE, moved)
        self.assertTrue(any("128GB Founders Edition" in x and "$6,950→$7,499" in x for x in changes))
        confirmed = dict(same, sku_128_fe_price_official_confirmed=True)
        official_changes = w._dgx_spark_memory_price_changes(w.DGX_SPARK_MEMORY_PRICE_BASELINE, confirmed)
        self.assertTrue(any("공식확인 상태" in x and "미확인→확인" in x for x in official_changes))

    def test_dgx_spark_untrusted_republisher_does_not_promote_typed_state(self):
        item = {
            "title": "Nvidia launches DGX Spark 64GB configuration with hardware partners",
            "description": "A sparse repost with no price details.",
            "source": "Unknown Blog",
            "link": "https://example.com/dgx-spark",
            "published_kst": "2026-10-03T09:00:00+09:00",
        }
        self.assertTrue(w._is_dgx_spark_memory_price_item(item))
        self.assertIsNone(w._extract_dgx_spark_memory_price(item))

    def test_pc_notebook_demand_tracks_two_separate_primary_sources(self):
        base = w.PC_NOTEBOOK_DEMAND_BASELINE
        self.assertEqual(w.PC_NOTEBOOK_DEMAND_TRACK_VERSION, 1)
        self.assertEqual(base["notebook_2026_shipment_yoy_pct"], -9.4)
        self.assertEqual(base["notebook_2027_base_outlook"], "low_single_digit_decline")
        self.assertEqual(base["notebook_2027_downside_outlook"], "high_single_digit_decline")
        self.assertEqual(base["cpu_dram_ssd_bom_share_q3_2026_pct"], 68.0)
        self.assertEqual(base["cpu_supply_status"], "improving")
        self.assertIn("20261008-13264", base["source_url"])
        self.assertIn("20260904-13217", base["prior_source_url"])
        self.assertIn(base["source_url"], w.TREND_PINNED_PRESS_URLS)

    def test_pc_notebook_demand_parses_only_trendforce_official_article(self):
        item = {
            "title": "Rising Costs Threaten Notebook Demand in 2027, Says TrendForce",
            "description": (
                "Global notebook shipments are projected to decline by a low-single-digit "
                "percentage in 2027. If DRAM and CPU prices remain elevated, the full-year "
                "shipment decline could reach the high-single-digit range. "
                "CPU supply has improved since 2Q26. PC DRAM faces limited supply growth. "
                "In 3Q26 CPU, DRAM and SSD components accounted for approximately 68% "
                "of the bill of materials cost. Lower-cost inventories are gradually depleted."
            ),
            "source": "TrendForce",
            "link": "https://www.trendforce.com/presscenter/news/20261008-13264.html",
            "published_kst": "2026-10-08T09:00:00+09:00",
        }
        observation = w._extract_pc_notebook_demand(item)
        self.assertIsNotNone(observation)
        self.assertEqual(observation["notebook_2027_base_outlook"], "low_single_digit_decline")
        self.assertEqual(observation["notebook_2027_downside_outlook"], "high_single_digit_decline")
        self.assertEqual(observation["cpu_supply_status"], "improving")
        self.assertEqual(observation["cpu_dram_ssd_bom_share_q3_2026_pct"], 68.0)
        self.assertTrue(observation["low_cost_inventory_depletion_risk"])
        self.assertEqual(w._pc_notebook_demand_changes(w.PC_NOTEBOOK_DEMAND_BASELINE, observation), [])

    def test_pc_notebook_news_cannot_promote_forecast_to_official(self):
        bad = {
            "title": "Notebook demand forecast weak in 2027",
            "description": "Notebook shipments decline 18% in 2027 with CPU and DRAM supply shortage.",
            "source": "매체의 TrendForce 인용 기사",
            "link": "https://zdnet.co.kr/view/?no=20261012150902",
            "published_kst": "2026-10-12T15:46:00+09:00",
        }
        self.assertIsNone(w._extract_pc_notebook_demand(bad))
        # Lookalike URLs must not be treated as TrendForce.
        bad["link"] = "https://www.trendforce.com.fake.example/presscenter/news/20261012-99999.html"
        self.assertIsNone(w._extract_pc_notebook_demand(bad))
        # Even on TrendForce, a product-price headline is not a notebook shipment forecast.
        bad["link"] = "https://www.trendforce.com/presscenter/news/20261012-99999.html"
        bad["title"] = "Server CPU prices surge"
        self.assertIsNone(w._extract_pc_notebook_demand(bad))

    def test_pc_notebook_numeric_revision_respects_annual_context_and_threshold(self):
        base = dict(w.PC_NOTEBOOK_DEMAND_BASELINE)
        unchanged = dict(base)
        self.assertEqual(w._pc_notebook_demand_changes(base, unchanged), [])
        up = dict(base, notebook_2027_shipments_yoy_pct=-8.5)
        self.assertTrue(any("2027 노트북" in x and "-8.5%" in x
                            for x in w._pc_notebook_demand_changes(base, up)))
        prior = dict(base, notebook_2027_shipments_yoy_pct=-8.5)
        small = dict(prior, notebook_2027_shipments_yoy_pct=-9.2)
        self.assertEqual(w._pc_notebook_demand_changes(prior, small), [])
        large = dict(prior, notebook_2027_shipments_yoy_pct=-11.0)
        self.assertTrue(w._pc_notebook_demand_changes(prior, large))

    def test_pc_notebook_numeric_forecast_requires_same_sentence(self):
        item = {
            "title": "Notebook shipments in 2027 outlook",
            "description": (
                "2027 notebook shipments face rising costs. "
                "In 2026 another device line may decline 12%. "
                "Consumer notebooks may be flat."
            ),
            "source": "TrendForce",
            "link": "https://www.trendforce.com/presscenter/news/20261012-99999.html",
            "published_kst": "2026-10-12T09:00:00+09:00",
        }
        self.assertIsNone(w._extract_pc_notebook_demand(item))
        item["description"] += " In 2027 notebook shipments could decline 8.5%."
        obs = w._extract_pc_notebook_demand(item)
        self.assertEqual(obs["notebook_2027_shipments_yoy_pct"], -8.5)

    def test_pc_notebook_baseline_single_alert_then_no_duplicate(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            with patch.object(w, "STATE_PATH", root / "state.json"), \
                 patch.object(w, "OUT_DIR", root), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                w.write_outputs([], [])
                first = w.ALERT_PATH.read_text(encoding="utf-8")
                self.assertIn("2027년 노트북 출하", first)
                self.assertIn("20261008-13264.html", first)
                self.assertIn("20260904-13217.html", first)
                state = json.loads(w.PENDING_PATH.read_text(encoding="utf-8"))
                self.assertEqual(state["pc_notebook_demand_track_version"], 1)
                w.STATE_PATH.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
                w.write_outputs([], [])
                self.assertFalse(w.ALERT_PATH.exists())
                saved = json.loads(w.PENDING_PATH.read_text(encoding="utf-8"))
                self.assertEqual(saved["pc_notebook_demand_track_version"], 1)

    def test_pc_notebook_reverse_cpu_and_dram_supply_is_alerted(self):
        item = {
            "title": "Notebook shipment outlook in 2027 revised",
            "description": (
                "2027 notebook shipments could decline 8.5% from higher costs. "
                "CPU availability has tightened. PC DRAM supply has eased. "
                "Lower-cost inventory has been replenished."
            ),
            "source": "TrendForce",
            "link": "https://www.trendforce.com/presscenter/news/20261012-99999.html",
            "published_kst": "2026-10-12T09:00:00+09:00",
        }
        obs = w._extract_pc_notebook_demand(item)
        self.assertEqual(obs["cpu_supply_status"], "tightening")
        self.assertEqual(obs["pc_dram_supply_status"], "easing")
        self.assertFalse(obs["low_cost_inventory_depletion_risk"])
        changes = w._pc_notebook_demand_changes(w.PC_NOTEBOOK_DEMAND_BASELINE, obs)
        self.assertTrue(any("CPU 공급" in c for c in changes))
        self.assertTrue(any("PC DRAM" in c for c in changes))

    def test_pc_notebook_conflicting_cpu_supply_signals_do_not_override(self):
        item = {
            "title": "Notebook shipments 2027 outlook revised",
            "description": (
                "In 2027 notebook shipments could decline 8.5%. "
                "CPU supply has improved but another report says CPU availability has tightened."
            ),
            "source": "TrendForce",
            "link": "https://www.trendforce.com/presscenter/news/20261012-99999.html",
            "published_kst": "2026-10-12T09:00:00+09:00",
        }
        obs = w._extract_pc_notebook_demand(item)
        self.assertIsNotNone(obs)
        self.assertNotIn("cpu_supply_status", obs)

    def test_china_cycle_ark_stance_not_actual_sale(self):
        item = {
            "title": "Cathie Wood ARK avoids traditional memory-chip makers in Hong Kong",
            "description": "ARK avoids traditional memory companies despite AI productivity growth. CXMT DRAM competition is rising.",
            "link": "https://www.stheadline.com/realtime-finance/3625651/",
            "source": "Bloomberg syndication",
            "published_kst": "2026-10-13T17:30:00+09:00",
        }
        obs = w._extract_china_dram_cycle(item)
        self.assertEqual(obs["ark_traditional_memory_stance"], "avoid_reported")
        self.assertNotIn("ark_actual_20261013_memory_sale_status", obs)
        self.assertFalse(w._china_dram_cycle_changes(w.CHINA_DRAM_CYCLE_BASELINE, obs))

    def test_china_cycle_cxmt_official_g5_not_4f2_mass_production(self):
        item = {
            "title": "CXMT Announces Mass Production of 5th-Generation DRAM Technology Platform",
            "description": "G5 Platform LPDDR5X has entered mass production.",
            "link": "https://www.cxmt.com/en/news/info_22.html", "source": "CXMT",
            "published_kst": "2026-09-20T09:00:00+09:00",
        }
        obs = w._extract_china_dram_cycle(item)
        self.assertTrue(obs["cxmt_g5_lpddr5x_official_mass_production"])
        self.assertNotIn("cxmt_4f2_rdimm_official_mass_production", obs)
        plan = dict(item, title="CXMT 4F² DRAM DDR5 RDIMM",
            description="CXMT plans by year-end to release 4F² DDR5 RDIMM for servers.",
            link="https://www.trendforce.com/news/2026/10/12/cxmt-dram/",
            published_kst="2026-10-12T09:00:00+09:00")
        obs2 = w._extract_china_dram_cycle(plan)
        self.assertEqual(obs2["cxmt_4f2_rdimm_target_year"], 2026)
        self.assertNotIn("cxmt_4f2_rdimm_official_mass_production", obs2)

    def test_china_cycle_capacity_estimate_material_threshold(self):
        item = {
            "title": "CXMT DRAM monthly wafer capacity by 2027",
            "description": "CXMT DRAM grows from 320,000 wafers now to 480,000 wafers by 2027.",
            "link": "https://www.trendforce.com/news/2026/10/14/cxmt-capacity/",
            "source": "TrendForce News", "published_kst": "2026-10-14T09:00:00+09:00",
        }
        obs = w._extract_china_dram_cycle(item)
        self.assertEqual(obs["cxmt_2027_wafer_per_month_industry_est"], 480000)
        self.assertNotIn("cxmt_capacity_estimate_official", obs)
        updated = w._merge_typed_state(w.CHINA_DRAM_CYCLE_BASELINE, obs)
        self.assertTrue(any("420,000→480,000" in x for x in w._china_dram_cycle_changes(w.CHINA_DRAM_CYCLE_BASELINE, updated)))
        small = dict(w.CHINA_DRAM_CYCLE_BASELINE, cxmt_2027_wafer_per_month_industry_est=440000)
        self.assertFalse(w._china_dram_cycle_changes(w.CHINA_DRAM_CYCLE_BASELINE, small))

    def test_china_cycle_fake_host_does_not_promote_hbm_or_capacity(self):
        item = {
            "title": "CXMT HBM3 4F² DDR5 RDIMM new memory chip",
            "description": "CXMT HBM3 customer verified; 900,000 wafers now.",
            "link": "https://cxmt.com.evil.example/fake",
            "source": "unverified", "published_kst": "2026-10-14T09:00:00+09:00",
        }
        self.assertTrue(w._is_china_dram_cycle_item(item))
        self.assertIsNone(w._extract_china_dram_cycle(item))
        self.assertFalse(w.CHINA_DRAM_CYCLE_BASELINE["cxmt_hbm3_official_customer_qualification"])
        self.assertFalse(w.CHINA_DRAM_CYCLE_BASELINE["cxmt_4f2_rdimm_official_mass_production"])

    def test_cxmt_apple_and_taiwan_ddr5_news_have_separate_evidence_status(self):
        b=w.CHINA_DRAM_CYCLE_BASELINE
        self.assertEqual(b["cxmt_apple_discount_refusal_first_report_date"],"2026-08-05")
        self.assertTrue(b["cxmt_taiwan_ddr5_refusal_press_reported"])
        self.assertFalse(b["cxmt_taiwan_ddr5_customer_named"])
        self.assertFalse(b["cxmt_taiwan_ddr5_refusal_official_confirmed"])
        self.assertFalse(b["cxmt_apple_discount_refusal_official_confirmed"])
        self.assertFalse(b["cxmt_domestic_allocation_policy_official_confirmed"])
        self.assertEqual(b["cxmt_now_wafer_per_month_industry_est"],320000)
        self.assertEqual(b["cxmt_2027_wafer_per_month_industry_est"],420000)

    def test_cxmt_taiwan_republications_do_not_create_confirmed_contracts(self):
        for url in (
            "https://finance.ifeng.com/c/8xX3tRT7vfr",
            "https://wccftech.com/cxmt-dram-pricing-apple-china-self-sufficiency/",
            "https://cxmt.com.evil.example/news/fake",
        ):
            item={"title":"CXMT refused Taiwanese server DDR5 order",
                  "description":"CXMT rejected Apple cheaper memory quote.",
                  "link":url,"source":"Wccftech","published_kst":"2026-10-26T10:09:23+09:00"}
            self.assertEqual(w._cxmt_official_foreign_allocation_status(item),{})
            self.assertIsNone(w._extract_china_dram_cycle(item))
        self.assertFalse(w.CHINA_DRAM_CYCLE_BASELINE["cxmt_taiwan_ddr5_refusal_official_confirmed"])

    def test_cxmt_direct_taiwan_ddr5_statement_has_distinct_once_only_change(self):
        direct={"title":"CXMT officially confirmed refused Taiwanese server DDR5 order",
                "description":"CXMT says domestic Chinese customers receive priority allocation.",
                "link":"https://www.cxmt.com/en/news/official_example.html",
                "source":"CXMT","published_kst":"2026-10-27T10:00:00+09:00"}
        obs=w._extract_china_dram_cycle(direct)
        self.assertTrue(obs["cxmt_taiwan_ddr5_refusal_official_confirmed"])
        self.assertTrue(obs["cxmt_domestic_allocation_policy_official_confirmed"])
        updated=w._merge_typed_state(w.CHINA_DRAM_CYCLE_BASELINE, obs)
        changes=w._china_dram_cycle_changes(w.CHINA_DRAM_CYCLE_BASELINE,updated)
        self.assertTrue(any("대만 서버" in x for x in changes))
        self.assertEqual(w._china_dram_cycle_changes(updated,updated),[])
        self.assertFalse(updated["cxmt_apple_discount_refusal_official_confirmed"])

    def test_cxmt_xiaomi_lpddr6_does_not_prove_apple_customer(self):
        page={"title":"CXMT LPDDR6 mass production for Xiaomi 18 Fold",
              "description":"16GB LPDDR6 for XRING O3",
              "link":"https://www.cxmt.com/en/news/info_21.html",
              "source":"CXMT","published_kst":"2026-09-07T10:00:00+09:00"}
        self.assertEqual(w._cxmt_official_foreign_allocation_status(page),{})
        self.assertTrue(w.CHINA_DRAM_CYCLE_BASELINE["cxmt_lpddr6_xiaomi_18fold_official_mass_production"])




    def test_nand_nov19_official_requires_both_quarters_and_numeric_scope(self):
        body = (
            "NAND Flash Prices Set to Decline in 2027 as Chinese CSPs Cut Enterprise SSD Orders. "
            "Overall contract prices will decline in the first quarter of 2027 by 0–5%. "
            "All categories follow in the second quarter. "
            "Fourth quarter of 2026 price increases lowered to 8–13%. "
            "2027 CapEx rises 26.7% to US$29.9 billion and bit supply grows 25–30%.")
        self.assertTrue(w._nand_nov19_primary_verifiable(body))
        self.assertFalse(w._nand_nov19_primary_verifiable(
            body.replace("first quarter", "third quarter")))
        self.assertFalse(w._nand_nov19_primary_verifiable(
            body.replace("8–13%", "15–20%")))
        self.assertFalse(w._nand_nov19_primary_verifiable(
            "NAND prices to decline starting in 2Q27 after Chinese orders cut."))
        chinese = (
            "2027年NAND Flash合約價第一季季減0-5%，第二季全面下跌。"
            "第四季2026漲幅8-13%；2027年資本支出299億美元年增26.7%，"
            "供給位元增長25-30%。")
        self.assertTrue(w._nand_nov19_primary_verifiable(chinese))

    def test_nand_nov19_release_is_not_generic_duplicate(self):
        row = {"title": "NAND Flash Prices Set to Decline in 2027 "
                        "as Chinese CSP Order Cuts Outweigh North American Demand Growth, Says TrendForce",
               "link": "https://news.google.com/rss/articles/abc",
               "source": "TrendForce"}
        self.assertTrue(w._is_nand_nov19_press_story(row))
        self.assertFalse(w._is_nand_nov19_press_story({
            "title": "New enterprise SSD price model in 2027",
            "link": "https://www.trendforce.com/research/download/RP261116WI",
            "source": "TrendForce",
        }))

    def test_nand_nov19_update_preserves_history_and_earlier_delivery(self):
        import json
        import datetime as dt
        existing = {
            "initialized": True,
            "seen": {"older": {"title": "preexisting news"}},
            "delivery_receipt": {"status": "confirmed",
                                 "recipient_verified": True,
                                 "message_ids": [503]},
            "nand_2027_reversal_samr": {
                "fact_key": w.NAND_2Q27_REVISION_ID,
                "old_contract_price_fall_quarter": "2027-Q3",
                "new_contract_price_fall_quarter": "2027-Q2",
                "china_samr_restriction_revocation_status": "not_officially_confirmed",
            }
        }
        with tempfile.TemporaryDirectory() as td, \
             patch.object(w, "load_state", return_value=existing), \
             patch.object(w, "_nand_nov19_live_publisher",
                          return_value=w.NAND_NOV19_PRIMARY_URLS[0]), \
             patch.object(w, "PENDING_PATH", pathlib.Path(td) / "pending.json"), \
             patch.object(w, "ALERT_PATH", pathlib.Path(td) / "alert.txt"), \
             patch.object(w, "STATUS_PATH", pathlib.Path(td) / "status.md"):
            today = dt.datetime(2026, 11, 19, 20, 40, tzinfo=w.KST)
            self.assertTrue(w._stage_nand_nov19_press_update(
                ["en:NAND RSS HTTP Error 429"], today))
            p = json.loads(w.PENDING_PATH.read_text(encoding="utf-8"))
            self.assertEqual(p["seen"], existing["seen"])
            self.assertEqual(p["delivery_receipt"], existing["delivery_receipt"])
            n = p["nand_2027_reversal_samr"]
            self.assertEqual(n["fact_key"], w.NAND_2Q27_REVISION_ID)
            self.assertEqual(n["research_forecast_20261117_previous"], "2027-Q3")
            self.assertEqual(n["research_forecast_20261117_revised"], "2027-Q2")
            self.assertEqual(n["new_contract_price_fall_quarter"], "2027-Q1")
            self.assertEqual(n["all_nand_categories_price_decline_quarter"], "2027-Q2")
            self.assertEqual(n["china_samr_restriction_revocation_status"],
                             "not_officially_confirmed")
            self.assertIn("0~5% 하락", w.ALERT_PATH.read_text(encoding="utf-8"))
            self.assertNotIn("preexisting news", w.ALERT_PATH.read_text(encoding="utf-8"))

    def test_nand_nov19_duplicate_and_missing_primary_do_not_change_state(self):
        import datetime as dt
        from pathlib import Path
        today = dt.datetime(2026, 11, 19, tzinfo=w.KST)
        committed = {
            "nand_2027_reversal_samr": {
                "press_20261119_event_id": w.NAND_NOV19_PRESS_EVENT_ID
            }
        }
        with patch.object(w, "load_state", return_value=committed), \
             patch.object(w, "_nand_nov19_live_publisher") as source:
            self.assertFalse(w._stage_nand_nov19_press_update([], today))
            source.assert_not_called()
        with tempfile.TemporaryDirectory() as td, \
             patch.object(w, "load_state", return_value={}), \
             patch.object(w, "_nand_nov19_live_publisher", return_value=""), \
             patch.object(w, "PENDING_PATH", Path(td) / "pending.json"), \
             patch.object(w, "ALERT_PATH", Path(td) / "alert.txt"):
            self.assertFalse(w._stage_nand_nov19_press_update([], today))
            self.assertFalse(w.PENDING_PATH.exists())
            self.assertFalse(w.ALERT_PATH.exists())

    def test_nand_nov19_correction_keeps_2026q4_positive_not_negative(self):
        out = w._nand_nov19_alert(w.NAND_NOV19_PRIMARY_URLS[0])
        for value in ("2027년 2분기 → 1분기", "0~5% 하락",
                      "2Q27부터", "2026년 4분기", "+8~13%", "299억달러",
                      "26.7%", "25~30%", "20%", "원문"):
            self.assertIn(value, out)
        self.assertEqual(out.count("<b>"), out.count("</b>"))
        self.assertEqual(out.count("<a href="), out.count("</a>"))

    def test_nand_reversal_primary_requires_new_quarter_and_offset(self):
        ok = ("Enterprise SSD Cuts Pull NAND Price Drop to 2Q27 "
              "Chinese CSPs cut orders and fully offset North American CSP demand. "
              "The decline starts in 2Q27.")
        self.assertTrue(w._nand_reversal_primary_words(ok))
        self.assertFalse(w._nand_reversal_primary_words(
            ok.replace("2Q27", "3Q27")))
        self.assertFalse(w._nand_reversal_primary_words(
            "Consumer NAND prices could decline as YMTC supplies more memory"))

    def test_nand_china_price_cap_is_not_global_wafer_spot_cap(self):
        notice = w._nand_china_reversal_text(w.NAND_2Q27_REPORT)
        for expected in (
            "2027년 3분기", "2027년 2분기", "SAMR",
            "PCIe/SATA", "거래조건이 동등할 때", "자동 소멸 아님",
            "미확정", "직접 유발했다는 증거는 없음", "공식 특정된 것은 아님",
        ):
            self.assertIn(expected, notice)
        self.assertEqual(notice.count("<b>"), notice.count("</b>"))
        self.assertEqual(notice.count("<a href="), notice.count("</a>"))

    def test_nand_verified_primary_stages_only_independent_event_on_rss_failure(self):
        import json
        import datetime as dt
        original = {
            "initialized": True,
            "seen": {"old_unique_news": {"title": "previous"}},
            "nand_divergence": {"enterprise_direction": "up"},
            "delivery_receipt": {"status": "confirmed", "recipient_verified": True, "message_ids": [474]},
        }
        with tempfile.TemporaryDirectory() as td, \
             patch.object(w, "load_state", return_value=original), \
             patch.object(w, "_nand_live_publisher_report", return_value=w.NAND_2Q27_REPORT), \
             patch.object(w, "PENDING_PATH", pathlib.Path(td) / "pending.json"), \
             patch.object(w, "ALERT_PATH", pathlib.Path(td) / "alert.txt"), \
             patch.object(w, "STATUS_PATH", pathlib.Path(td) / "status.md"):
            now = dt.datetime(2026, 11, 18, 10, 30, tzinfo=w.KST)
            self.assertTrue(w._stage_nand_verified_reversal(["en:RSS 429"], now))
            pending = json.loads(w.PENDING_PATH.read_text(encoding="utf-8"))
            self.assertEqual(pending["seen"], original["seen"])
            self.assertEqual(pending["nand_divergence"], original["nand_divergence"])
            self.assertEqual(pending["delivery_receipt"], original["delivery_receipt"])
            self.assertEqual(pending["nand_2027_reversal_samr"]["new_contract_price_fall_quarter"], "2027-Q2")
            self.assertFalse(pending["nand_2027_reversal_samr"]["china_csp_cancelled_signed_contracts_confirmed"])
            self.assertIn("2027년 2분기", w.ALERT_PATH.read_text(encoding="utf-8"))

    def test_nand_reversal_refuses_unverified_publisher_and_duplicate(self):
        import datetime as dt
        state = {"nand_2027_reversal_samr": {"fact_key": w.NAND_2Q27_REVISION_ID}}
        now = dt.datetime(2026, 11, 18, tzinfo=w.KST)
        with patch.object(w, "load_state", return_value=state), \
             patch.object(w, "_nand_live_publisher_report") as original:
            self.assertFalse(w._stage_nand_verified_reversal([], now))
            original.assert_not_called()
        with tempfile.TemporaryDirectory() as td, \
             patch.object(w, "load_state", return_value={}), \
             patch.object(w, "_nand_live_publisher_report", return_value=""), \
             patch.object(w, "PENDING_PATH", pathlib.Path(td) / "pending.json"), \
             patch.object(w, "ALERT_PATH", pathlib.Path(td) / "alert.txt"), \
             patch.object(w, "STATUS_PATH", pathlib.Path(td) / "status.md"):
            self.assertFalse(w._stage_nand_verified_reversal([], now))
            self.assertFalse(w.ALERT_PATH.exists())
            self.assertFalse(w.PENDING_PATH.exists())


    def test_quiet_scan_retains_already_confirmed_nand_forecast(self):
        import json
        original = {
            "fact_key": w.NAND_2Q27_REVISION_ID,
            "press_20261119_event_id": w.NAND_NOV19_PRESS_EVENT_ID,
            "new_contract_price_fall_quarter": "2027-Q1",
            "all_nand_categories_price_decline_quarter": "2027-Q2",
        }
        prior = dict(w.load_state())
        prior["nand_2027_reversal_samr"] = original
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "load_state", return_value=prior), \
                 patch.object(w, "_semia_revision_publisher_probe", return_value=(
                     prior.get("semianalysis_accelerator_revision") or {}).get("publisher_probe", {})), \
                 patch.object(w, "OUT_DIR", root), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                w.write_outputs([], [])
                saved = json.loads(w.PENDING_PATH.read_text(encoding="utf-8"))
                self.assertEqual(saved["nand_2027_reversal_samr"], original)
                self.assertEqual(saved.get("delivery_receipt"), prior.get("delivery_receipt"))
                self.assertFalse(w._stage_nand_nov19_press_update([]))


    def test_dram_nov27_scenario_verifier_requires_each_path(self):
        body = (
            "Under the base case, conventional DRAM contract price increases narrow in 2027. "
            "Chinese CSPs reduced demand; North American CSPs have largely absorbed supply. "
            "Contract prices declining across all product categories beginning in 1Q28. "
            "Under the bear case, server OEMs cut procurement, triggering inventory reductions. "
            "Conventional DRAM contract prices begin declining in 4Q27."
        )
        self.assertTrue(w._dram_nov27_primary_verifiable(body))
        self.assertFalse(w._dram_nov27_primary_verifiable(body.replace("1Q28", "4Q27")))
        self.assertFalse(w._dram_nov27_primary_verifiable(body.replace("Under the bear case", "In all cases")))
        zh = ("在基礎情境之下 conventional DRAM 價格漲幅收斂；中系CSP下修，北美CSP接收，"
              "2028年第一季起合約價格將全面下跌。"
              "在悲觀情境下 server OEM業者縮減採購，引發去庫存，"
              "conventional DRAM合約價格自2027年第四季起反轉。")
        self.assertTrue(w._dram_nov27_primary_verifiable(zh))

    def test_dram_nov27_only_routes_exact_release_family(self):
        row = {"title": "New DRAM Demand Concerns Mount, Raising Risk of Contract Price Declines in 2028",
               "published_kst": "2026-11-25T09:00:00+09:00", "link": "https://example.com/research"}
        self.assertTrue(w._is_dram_nov27_story(row))
        self.assertFalse(w._is_dram_nov27_story(dict(row, published_kst="2027-01-03T09:00:00+09:00")))
        self.assertTrue(w._is_dram_nov27_story({"link": w.DRAM_NOV27_URLS[0]}))
        self.assertFalse(w._is_dram_nov27_story({"title": "NAND Flash 2027 Q1 prices"}))

    def test_dram_nov27_partial_rss_preserves_old_events_and_unverified_range(self):
        import datetime as dt
        import json
        previous = {"seen": {"old": {"title": "existing"}},
                    "delivery_receipt": {"status": "confirmed", "message_ids": [578]},
                    "nand_2027_reversal_samr": {"event": "previous NAND"},
                    "trendforce_4q26_revision": {"conventional_dram_min_pct": 10,
                                                 "conventional_dram_max_pct": 15}}
        now = dt.datetime(2026, 11, 28, 2, 53, tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "load_state", return_value=previous), \
                 patch.object(w, "_dram_nov27_live_publisher", return_value=(w.DRAM_NOV27_URLS[0], "verified")), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                self.assertTrue(w._stage_dram_nov27_update(["RSS failed"], now))
                state = json.loads(w.PENDING_PATH.read_text())
                for key, value in previous.items():
                    self.assertEqual(state[key], value)
                record = state[w.DRAM_NOV27_STATE_KEY]
                self.assertEqual(record["base_case_all_product_decline"], "2028-Q1")
                self.assertEqual(record["bear_case_conventional_decline"], "2027-Q4")
                self.assertIsNone(record["confirmed_20261127_q1_qoq_pct"])
                self.assertEqual(record["provided_20261127_q1_qoq_pct"], [3, 8])
                self.assertIn("공식 공개 본문에서 수치 독립 확인 전", w.ALERT_PATH.read_text())
                with patch.object(w, "load_state", return_value=state):
                    self.assertFalse(w._stage_dram_nov27_update([], now))

    def test_dram_nov27_unavailable_source_does_not_stage(self):
        import datetime as dt
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "load_state", return_value={}), \
                 patch.object(w, "_dram_nov27_live_publisher", return_value=("", "access_error:TimeoutError")), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                self.assertFalse(w._stage_dram_nov27_update([], dt.datetime(2026, 11, 28, tzinfo=w.KST)))
                self.assertFalse(w.PENDING_PATH.exists())
                self.assertFalse(w.ALERT_PATH.exists())

    def test_dram_nov27_confirmed_state_survives_quiet_scan(self):
        import json
        prior = dict(w.load_state())
        record = {"event_id": w.DRAM_NOV27_EVENT_ID, "base_case_all_product_decline": "2028-Q1"}
        prior[w.DRAM_NOV27_STATE_KEY] = record
        prior[w.JPM_CYCLE_STATE_KEY] = {"event_id": w.JPM_CYCLE_EVENT_ID}
        prior[w.BOFA_NOV27_STATE_KEY] = {"event_id": w.BOFA_NOV27_EVENT_ID, "confirmed_dram_revenue_usd_bn": None}
        prior[w.NOMURA_NOV27_STATE_KEY] = {"event_id": w.NOMURA_NOV27_EVENT_ID}
        prior[w.EXPORT_PV_STATE_KEY] = {"event_id": "kr-semiconductor-price-volume:2026-10", "month": "2026-10"}
        prior[w.CPU_MEMORY_STATE_KEY] = {"events":{"digitimes_20261019":{"global_server_cpu_units":52600000}}}
        prior[w.GPU_RENTAL_STATE_KEY] = {"report_event_id":w.GPU_RENTAL_REPORT_ID}
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "load_state", return_value=prior), \
                 patch.object(w, "_semia_revision_publisher_probe", return_value=(
                     prior.get("semianalysis_accelerator_revision") or {}).get("publisher_probe", {})), \
                 patch.object(w, "OUT_DIR", root), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                w.write_outputs([], [])
                staged = json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(staged[w.DRAM_NOV27_STATE_KEY], record)
                self.assertEqual(staged[w.JPM_CYCLE_STATE_KEY], prior[w.JPM_CYCLE_STATE_KEY])
                self.assertEqual(staged[w.BOFA_NOV27_STATE_KEY], prior[w.BOFA_NOV27_STATE_KEY])
                self.assertEqual(staged[w.NOMURA_NOV27_STATE_KEY], prior[w.NOMURA_NOV27_STATE_KEY])
                self.assertEqual(staged[w.EXPORT_PV_STATE_KEY], prior[w.EXPORT_PV_STATE_KEY])
                self.assertEqual(staged[w.CPU_MEMORY_STATE_KEY], prior[w.CPU_MEMORY_STATE_KEY])
                self.assertEqual(staged[w.GPU_RENTAL_STATE_KEY], prior[w.GPU_RENTAL_STATE_KEY])
                self.assertEqual(staged.get("delivery_receipt"), prior.get("delivery_receipt"))


    def test_jpm_cycle_body_requires_distinct_axes(self):
        en = ("JPMorgan November 27 cloud service providers 2 to 3 weeks vs "
              "2018 10 to 12 weeks. Early 2028 capacity. WFE up 60%. "
              "Lead times lengthen; long-term agreement pricing memory yellow light. "
              "Revenue increased for 37 consecutive months.")
        self.assertTrue(w._jpm_cycle_body_verified(en))
        self.assertFalse(w._jpm_cycle_body_verified(en.replace("Lead times", "Prices")))
        self.assertFalse(w._jpm_cycle_body_verified("JPMorgan semiconductor cycle peak four indicators"))
        zh = ("摩根大通11月27日云服务商2至3周，2018年10至12周。"
              "2028年初产能释放，WFE较低点上升60%。交货周期、长协、存储亮黄灯，37个月。")
        self.assertTrue(w._jpm_cycle_body_verified(zh))

    def test_jpm_cycle_readable_notice_keeps_all_facts_fx_and_source(self):
        import currency_krw_guard as guard
        url = w.JPM_CYCLE_URLS[0]
        notice = w._jpm_cycle_alert(url)
        self.assertTrue(notice.startswith(w.JPM_CYCLE_HEADER + "\n"))
        headings = ("핵심 판단", "① 재고", "② 생산능력", "③ 납기", "④ 장기공급계약",
                    "시장 판단", "추가 경계 조건", "출처·확인 수준")
        indexes = [notice.index(h) for h in headings]
        self.assertEqual(indexes, sorted(indexes))
        self.assertGreaterEqual(notice.count("\n\n<b>"), len(headings))
        required = (
            "2026년 11월 27일", "아시아 기술 전략", "광범위한 정점 신호는 없지만",
            "메모리 장기계약 가격은 주의", "증권사 판단", "원 리서치는 미열람",
            "AI 관련 클라우드 서비스 업체", "2~3주", "2018년 하락기 10~12주",
            "소비자 PC·스마트폰", "6개 팹리스", "2026년 3분기", "640억달러", "130일",
            "차트 눈금 근사", "대상·분모가 다름", "재고일수·재고주수 증가",
            "현재 설비투자 계획 유지 시", "대부분", "2028년 초",
            "2026년 웨이퍼 제조장비", "2022년 저점 대비 약 60% 증가 추정",
            "발표·장비 반입·양산·실제 비트 생산", "주문·실제 웨이퍼/비트 생산량",
            "웨이퍼·패키징·기판·메모리 납기는 아직 장기화",
            "증설·생산성 개선", "주문 감소·공급과잉",
            "메모리 가격 고정·구매 약정 확대", "선지급금", "최소 구매물량",
            "가격상한·재협상", "실제 취소 및 인도", "장기계약 가격·물량·조건 변화",
            "고점 대비 약 40% 하락", "37개월 연속 전년비 증가",
            "수요 5~10% 약화", "전면 역전은 어렵고", "향후 3~4개월",
            "대규모 이익 하향 위험은 낮다", "메모리 성장률 둔화는 별도",
            "중국·신흥 클라우드 주문 축소", "북미의 추가 물량 흡수 실패",
            "MediaTek·GUC·NVIDIA·AMD·Marvell·Broadcom",
            "기업자료·Bloomberg 표기 사용자 제공 차트", "공식 실측/독립 검증 아님",
            "동일 원출처 전재는 독립 증거 아님", url,
        )
        for fact in required:
            with self.subTest(fact=fact):
                self.assertIn(fact, notice)
        self.assertEqual(notice.count(url), 1)
        self.assertNotIn("<<<TELEGRAM_MESSAGE_BREAK>>>", notice)
        with patch.object(guard, "_rate", return_value=(1334.9, "2026-11-27 test")):
            converted = guard.enforce_text(notice)
        self.assertIn("640억달러(약 85조4,336억원)", converted)
        self.assertIn("환율 기준:", converted)
        guard.validate_text(converted)
        self.assertLessEqual(max(len(converted), len(converted.encode("utf-16-le")) // 2), 3900)
        self.assertEqual(converted.count("<b>"), converted.count("</b>"))
        self.assertEqual(converted.count("<a href="), converted.count("</a>"))

    def test_jpm_cycle_routes_only_report_family(self):
        row = {"title": "JPMorgan Refutes Semiconductor Cycle Peak Theory: Four Key Indicators",
               "published_kst": "2026-11-28T09:00:00+09:00"}
        self.assertTrue(w._is_jpm_nov27_story(row))
        self.assertFalse(w._is_jpm_nov27_story(dict(row, published_kst="2027-01-10")))
        self.assertTrue(w._is_jpm_nov27_story({"link": w.JPM_CYCLE_URLS[0]}))
        self.assertFalse(w._is_jpm_nov27_story({"link": "https://example.org/articles/3786896"}))

    def test_cycle_followups_ack_gated_and_preserve_old_state_on_rss_failure(self):
        import datetime as dt
        import json
        previous = {
            "seen": {"old": {"title": "keep"}},
            "delivery_receipt": {"status": "confirmed", "recipient_verified": True,
                                 "message_ids": [1]},
            "trendforce_4q26_revision": {"conventional_dram_min_pct": 10,
                                         "conventional_dram_max_pct": 15},
            w.DRAM_NOV27_STATE_KEY: {"event_id": w.DRAM_NOV27_EVENT_ID,
                                    "base_case_all_product_decline": "2028-Q1",
                                    "confirmed_20261127_q1_qoq_pct": None},
        }
        now = dt.datetime(2026, 11, 28, 19, tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "load_state", return_value=previous), \
                 patch.object(w, "_jpm_cycle_live_report", return_value=(w.JPM_CYCLE_URLS[1], "verified")), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                self.assertTrue(w._stage_nov28_cycle_followups(["RSS failed"], now))
                saved = json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(saved["seen"], previous["seen"])
                self.assertEqual(saved["delivery_receipt"], previous["delivery_receipt"])
                self.assertEqual(saved["trendforce_4q26_revision"], previous["trendforce_4q26_revision"])
                dram = saved[w.DRAM_NOV27_STATE_KEY]
                self.assertEqual(dram["chart_1q27_qoq_pct"], [3, 8])
                self.assertIsNone(dram["confirmed_20261127_q1_qoq_pct"])
                self.assertEqual(dram["base_case_all_product_decline"], "2028-Q1")
                jpm = saved[w.JPM_CYCLE_STATE_KEY]
                self.assertEqual(jpm["csp_ai_inventory_weeks"], [2, 3])
                self.assertEqual(jpm["fabless_chart_doi_days_approx"], 130)
                self.assertEqual(jpm["memory_lta_price_signal"], "caution")
                self.assertIn(w.DRAM_CHART_HEADER, w.ALERT_PATH.read_text())
                self.assertIn(w.JPM_CYCLE_HEADER, w.ALERT_PATH.read_text())
                self.assertNotIn(w.DRAM_NOV27_HEADER, w.ALERT_PATH.read_text())
                with patch.object(w, "load_state", return_value=saved):
                    self.assertFalse(w._stage_nov28_cycle_followups([], now))

    def test_cycle_source_failure_and_unacknowledged_parent_never_stage(self):
        import datetime as dt
        previous = {w.DRAM_NOV27_STATE_KEY: {"event_id": w.DRAM_NOV27_EVENT_ID}}
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "load_state", return_value=previous), \
                 patch.object(w, "_jpm_cycle_live_report", return_value=("", "access_error:TimeoutError")), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                self.assertFalse(w._stage_nov28_cycle_followups([], dt.datetime(2026, 11, 28, tzinfo=w.KST)))
                self.assertFalse(w.PENDING_PATH.exists())
                self.assertFalse(w.ALERT_PATH.exists())


    def test_bofa_nov27_source_requires_growth_and_distinct_margin_cases(self):
        body = (
            "BofA Global Memory Tech 2028년 글로벌 DRAM 매출 전망 +10% YoY "
            "(ASP -8%, 비트 성장 +19%). 대부분 DRAM 업체 영업이익률 60~70% 전망. "
            "중국 수요와 신규 팹, 미국 AIDC 투자 축소. ASIC 성장과 고사양 메모리 충족률 60~70%. "
            "2028년 ASP 40~50% 하락 민감도 분석. DRAM OPM은 현재 80%+ → 50~60%로 하락. HBM, LTA 효과."
        )
        self.assertTrue(w._bofa_nov27_body_verified(body))
        self.assertFalse(w._bofa_nov27_body_verified(body.replace("+19%", "+9%")))
        self.assertFalse(w._bofa_nov27_body_verified(body.replace("충족률 60~70%", "충족률 90%")))
        self.assertFalse(w._bofa_nov27_body_verified(body.replace("→ 50~60%", "→ 20~30%")))
        self.assertFalse(w._bofa_nov27_body_verified("BofA Global Memory Tech 2028년 메모리 다운턴 없다"))

    def test_bofa_nov27_readable_notice_retains_metrics_evidence_fx(self):
        import currency_krw_guard as guard
        url = w.BOFA_NOV27_URLS[0]
        notice = w._bofa_nov27_alert(url)
        self.assertTrue(notice.startswith(w.BOFA_NOV27_HEADER + "\n"))
        headings = ("핵심 판단", "① 2028년 기본 전망", "② 2028년 제품별 가격 가정",
                    "③ 수익성", "④ 수익성 방어 요인", "⑤ 하락 위험과 조기경보", "출처·확인 수준")
        indices = [notice.index(h) for h in headings]
        self.assertEqual(indices, sorted(indices))
        self.assertGreaterEqual(notice.count("\n\n<b>"), len(headings))
        required = (
            "2026년 11월 27일", "글로벌 DRAM 매출: +10%", "비트 출하량(메모리 용량 기준): +19%",
            "평균판매단가(ASP): -8%", "1.19 × 0.92 = 1.0948", "+9.5%",
            "60~70% 전망", "1,580억달러", "원표 금액·단위 미확인", "확정 기준선 미반영",
            "HBM(고대역폭 메모리): 1% 하락", "DDR5: 5~10% 하락", "DDR4: 10~20% 하락",
            "현물가격: 20~30% 또는 그 이상 하락", "제공 메모 기준", "현물가와 계약가는 구분",
            "삼성전자 80%", "SK하이닉스 82%", "전사 영업이익률 아님",
            "평균판매단가 40~50% 인하 가정", "DRAM 가격 40%·NAND 가격 50% 인하 가정",
            "인하 기준 원표 미확인", "80% 이상 → 급락 가정 50~60%",
            "최저 보장 마진이 아님", "고사양 메모리 공급충족률 60~70%",
            "ASIC(주문형 반도체)", "HBM 제품 구성", "장기공급계약(LTA)",
            "신규 팹 양산", "중국 생산능력 확대", "중국 수요 둔화", "미국 AI 데이터센터 설비투자 축소",
            "공급충족률 상승", "ASIC 출하 하향", "장기계약 외 주문 취소", "실제 비트 공급·평균판매단가",
            "2028년 1분기/비관 2027년 4분기", "JP모건 재고·생산능력·납기·장기계약",
            "BofA 원문 전체·절대 매출·제품별 가격 원표 미열람",
            "11월 10일 웨비나", "동일 보고서 전재, 독립 원문 아님", url,
        )
        for fact in required:
            with self.subTest(fact=fact):
                self.assertIn(fact, notice)
        self.assertEqual(notice.count(url), 1)
        self.assertNotIn("<<<TELEGRAM_MESSAGE_BREAK>>>", notice)
        with patch.object(guard, "_rate", return_value=(1334.9, "2026-11-27 test")):
            converted = guard.enforce_text(notice)
        self.assertIn("1,580억달러(약 210조9,142억원)", converted)
        self.assertIn("환율 기준:", converted)
        guard.validate_text(converted)
        self.assertLessEqual(max(len(converted), len(converted.encode("utf-16-le")) // 2), 3900)
        self.assertEqual(converted.count("<b>"), converted.count("</b>"))
        self.assertEqual(converted.count("<a href="), converted.count("</a>"))

    def test_bofa_nov27_report_family_not_old_or_future_revision(self):
        row = {"title": "BofA Global Memory Tech: trough valuation, webcast takeaways, 2028 downturn scenario",
               "published_kst": "2026-11-27T09:00:00+09:00"}
        self.assertTrue(w._is_bofa_nov27_story(row))
        self.assertFalse(w._is_bofa_nov27_story(dict(row, published_kst="2026-11-11")))
        self.assertFalse(w._is_bofa_nov27_story(dict(row, published_kst="2027-01-10")))
        self.assertTrue(w._is_bofa_nov27_story({"link": "https://t.me/jstockclass/15568?embed=1"}))
        self.assertFalse(w._is_bofa_nov27_story({"link": "https://example.org/jstockclass/15568"}))

    def test_bofa_nov27_ack_gated_separates_unverified_amount_preserves_old_state(self):
        import datetime as dt
        import json
        prior = {"seen": {"old": {"title": "keep"}},
                 "delivery_receipt": {"status": "confirmed", "message_ids": [1], "recipient_verified": True},
                 w.DRAM_NOV27_STATE_KEY: {"event_id": w.DRAM_NOV27_EVENT_ID, "chart_1q27_qoq_pct": [3, 8]},
                 w.JPM_CYCLE_STATE_KEY: {"event_id": w.JPM_CYCLE_EVENT_ID}}
        now = dt.datetime(2026, 11, 28, 21, tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "load_state", return_value=prior), \
                 patch.object(w, "_bofa_nov27_live_report", return_value=(w.BOFA_NOV27_URLS[0], "verified")), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                self.assertTrue(w._stage_bofa_nov27(["RSS failed"], now))
                saved = json.loads(w.PENDING_PATH.read_text())
                for k, v in prior.items():
                    self.assertEqual(saved[k], v)
                self.assertNotIn(w.BOFA_NOV27_STATE_KEY, prior)
                record = saved[w.BOFA_NOV27_STATE_KEY]
                self.assertEqual(record["provided_dram_revenue_usd_bn"], 158)
                self.assertIsNone(record["confirmed_dram_revenue_usd_bn"])
                self.assertEqual(record["base_dram_opm_pct"], [60, 70])
                self.assertEqual(record["stress_dram_opm_pct"], [50, 60])
                body = w.ALERT_PATH.read_text()
                self.assertIn(w.BOFA_NOV27_HEADER, body)
                self.assertIn("원표", body)
                self.assertNotIn(w.JPM_CYCLE_HEADER, body)
                with patch.object(w, "load_state", return_value=saved):
                    self.assertFalse(w._stage_bofa_nov27([], now))

    def test_bofa_nov27_source_failure_never_advances_state(self):
        import datetime as dt
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "load_state", return_value={}), \
                 patch.object(w, "_bofa_nov27_live_report", return_value=("", "access_error:TimeoutError")), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                self.assertFalse(w._stage_bofa_nov27([], dt.datetime(2026, 11, 28, tzinfo=w.KST)))
                self.assertFalse(w.PENDING_PATH.exists())
                self.assertFalse(w.ALERT_PATH.exists())


    def test_nomura_nov27_bilingual_body_requires_paired_revisions(self):
        en = ("Nomura cut its 2026 Rubin and Rubin Ultra estimate from 2.02 million to 1.63 million. "
              "NVL72 racks from 62,000 to 60,000 in 2026; 2027 from 66,000 to 75,000 on SpaceX. "
              "2027 AI server shipments up 54% and revenue up 143%. 2028 growth slows to 3%.")
        zh = ("野村預估2026年Rubin晶片供給由202萬顆下修19%至163萬顆。"
              "NVL72機櫃由6.2萬座下修至6萬座，2027年由6.6萬座上調至7.5萬座，SpaceX需求。"
              "2027年AI伺服器出貨年增54%，營收成長143%。2028年出貨增速放緩至3%。")
        self.assertTrue(w._nomura_nov27_body_verified(en))
        self.assertTrue(w._nomura_nov27_body_verified(zh))
        for broken in (en.replace("1.63 million", "1.83 million"),
                       en.replace("75,000", "85,000"),
                       zh.replace("143%", "43%"),
                       en.replace("3%.", "13%.")):
            self.assertFalse(w._nomura_nov27_body_verified(broken))
        self.assertFalse(w._nomura_nov27_body_verified("Nomura Rubin SpaceX 2028 air pocket"))

    def test_nomura_nov27_routes_exact_report_not_future_updates(self):
        row = {"title": "Nomura cuts Rubin shipments 19%, SpaceX growth",
               "published_kst": "2026-11-29T09:00:00+09:00"}
        self.assertTrue(w._is_nomura_nov27_story(row))
        self.assertFalse(w._is_nomura_nov27_story(dict(row, published_kst="2027-01-01")))
        self.assertTrue(w._is_nomura_nov27_story({"link": w.NOMURA_NOV27_URLS[0] + "#from=android"}))
        self.assertFalse(w._is_nomura_nov27_story({"link": "https://example.org/articles/3786932"}))
        self.assertFalse(w._is_nomura_nov27_story(dict(row, title="Nomura raises future HBM4 forecasts")))

    def test_nomura_nov27_ack_gated_preserves_other_tracks_and_no_resend(self):
        import datetime as dt
        import json
        prior = {"seen": {"old": {"title": "keep"}},
                 "delivery_receipt": {"status": "confirmed", "message_ids": [1], "recipient_verified": True},
                 w.DRAM_NOV27_STATE_KEY: {"event_id": w.DRAM_NOV27_EVENT_ID},
                 w.JPM_CYCLE_STATE_KEY: {"event_id": w.JPM_CYCLE_EVENT_ID},
                 w.BOFA_NOV27_STATE_KEY: {"event_id": w.BOFA_NOV27_EVENT_ID}}
        now = dt.datetime(2026, 11, 29, 21, tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "load_state", return_value=prior), \
                 patch.object(w, "_nomura_nov27_live_report", return_value=(w.NOMURA_NOV27_URLS[1], "verified")) as probe, \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                self.assertTrue(w._stage_nomura_nov27(["RSS failed"], now))
                saved = json.loads(w.PENDING_PATH.read_text())
                for k, v in prior.items():
                    self.assertEqual(saved[k], v)
                self.assertNotIn(w.NOMURA_NOV27_STATE_KEY, prior)
                record = saved[w.NOMURA_NOV27_STATE_KEY]
                self.assertEqual(record["rubin_rubin_ultra_2026_chips_old_new"], [2020000, 1630000])
                self.assertEqual(record["ai_server_chart_yoy_pct"]["2028"], {"units": 3, "revenue": 24})
                self.assertEqual(record["data_center_2028_unconfirmed_gw"], 42.7)
                self.assertIn(w.NOMURA_NOV27_HEADER, w.ALERT_PATH.read_text())
                self.assertNotIn(w.BOFA_NOV27_HEADER, w.ALERT_PATH.read_text())
                with patch.object(w, "load_state", return_value=saved):
                    self.assertFalse(w._stage_nomura_nov27([], now))
                probe.assert_called_once()

    def test_nomura_nov27_source_failure_never_stages(self):
        import datetime as dt
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            with patch.object(w, "load_state", return_value={}), \
                 patch.object(w, "_nomura_nov27_live_report", return_value=("", "access_error:TimeoutError")), \
                 patch.object(w, "PENDING_PATH", root / "pending.json"), \
                 patch.object(w, "ALERT_PATH", root / "alert.txt"), \
                 patch.object(w, "STATUS_PATH", root / "status.md"):
                self.assertFalse(w._stage_nomura_nov27([], dt.datetime(2026, 11, 29, tzinfo=w.KST)))
                self.assertFalse(w.PENDING_PATH.exists())
                self.assertFalse(w.ALERT_PATH.exists())

    def test_nomura_nov27_alert_readable_and_currency_safe(self):
        import currency_krw_guard as guard
        body = w._nomura_nov27_alert(w.NOMURA_NOV27_URLS[1])
        required = ("202만개 → 163만개", "860만개", "6.2만대 → 6만대", "6.6만대 → 7.5만대",
                    "7.7만대", "HBM4", "방열커버", "PCB", "커패시터",
                    "+71% / +79% / 12.8만달러", "+84% / +90% / 13.2만달러",
                    "+54% / +143% / 20.8만달러", "+3% / +24% / 25.2만달러",
                    "20~40%", "55~60%", "79.7GW", "37GW", "42.7GW",
                    "확정 주문 아님", "노무라 원본 보고서 미열람", "출하 개시 확인",
                    "BofA", "JP모건", "TrendForce")
        for token in required:
            self.assertIn(token, body)
        with patch.object(guard, "_rate", return_value=(1334.9, "2026-11-27 test")):
            converted = guard.enforce_text(body)
        self.assertIn("20.8만달러(", converted)
        self.assertIn("환율 기준:", converted)
        guard.validate_text(converted)
        self.assertLessEqual(max(len(converted), len(converted.encode("utf-16-le")) // 2), 3900)
        self.assertEqual(converted.count("<b>"), converted.count("</b>"))
        self.assertEqual(converted.count("<a href="), converted.count("</a>"))


    def test_export_pv_parse_same_month_arithmetic_and_scope(self):
        def row(*cells):
            return "<tr>"+"".join("<td>"+str(x)+"</td>" for x in cells)+"</tr>"
        raw = ("한국은행 기준월 2026년 10월 · 관세청 기준월: 2026년 10월 "
               "2020년 평균 = 100 · 403Y001·403Y002 · 1kg당 단가<table>"
               +row("2026년 9월",844.0,"+259.4%","+25.1%",292.6,"+30.5%","+27.5%",250.5,"+182.0%","+1.5%",1359,"-2.4%","-3.4%")
               +row("반도체 전체",685.8,"+264.3%","-6.4%",256.9,"+40.2%","-12.2%",267.0,"+159.8%","+6.6%","가격 주도")
               +row("DRAMi",17.96,"+529.0%","+7.0%",224.8,"+63.0%","-3.8%","79,901","+285.9%","+11.2%","44.9%")
               +row("HBM 등 (메모리 복합구조칩)i",12.26,"+159.8%","-18.4%",127.7,"+20.1%","-13.6%","95,961","+116.4%","-5.5%")
               +row("플래시 메모리i",2.97,"+341.5%","-9.9%",29.9,"-21.2%","-28.7%","99,386","+459.9%","+26.4%")
               +"</table>")
        core, products = w._export_pv_parse(raw,"2026-10")
        self.assertEqual(core["quantity_yoy"],40.2)
        self.assertEqual(core["price_yoy"],159.8)
        self.assertEqual(core["previous_price_yoy"],182.0)
        self.assertEqual(set(products), {"8542321010","8542323000","8542321030"})
        self.assertEqual(products["8542321030"]["quantity_yoy"],-21.2)
        with self.assertRaises(ValueError):
            w._export_pv_parse(raw,"2026-11")
        with self.assertRaises(ValueError):
            w._export_pv_parse(raw.replace("+264.3%","+26.3%"),"2026-10")

    def test_export_pv_crosscheck_exact_code_month_and_rates(self):
        def row(*cells):
            return "<tr>"+"".join("<td>"+str(x)+"</td>" for x in cells)+"</tr>"
        raw = ("Korea Customs Service<table>"
               +row("DRAM (DRAM) export amount HS 8542321010 · Oct 2026","23.9T","▲529.0%","▲7.0%")
               +row("DRAM (DRAM) export price per weight HS 8542321010 · Oct 2026","106,510,549/kg","▲285.9%","▲11.2%")
               +"</table>")
        p = {"8542321010":{"value_yoy":529.0,"price_yoy":285.9}}
        self.assertEqual(w._export_pv_crosscheck(raw,"2026-10",p),p)
        self.assertEqual(w._export_pv_crosscheck(raw,"2026-11",p),{})
        self.assertEqual(w._export_pv_crosscheck(raw.replace("285.9","28.5"),"2026-10",p),{})

    def test_export_pv_ack_gated_and_independent_rss_failure(self):
        import datetime as dt
        import json
        prior = {"seen":{"old":{}}, "delivery_receipt":{"status":"confirmed","message_ids":[1]},
                 w.NOMURA_NOV27_STATE_KEY:{"event_id":w.NOMURA_NOV27_EVENT_ID}}
        core = {"value_yoy":264.3,"value_mom":-6.4,"quantity_level":256.9,
                "quantity_yoy":40.2,"quantity_mom":-12.2,"price_level":267,
                "price_yoy":159.8,"price_mom":6.6}
        now=dt.datetime(2026,11,30,13,tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value=prior), \
                 patch.object(w,"_export_pv_bok_release",return_value=(w.EXPORT_PV_BOK_KNOWN["2026-10"],"verified")), \
                 patch.object(w,"_export_pv_read",return_value="test"), \
                 patch.object(w,"_export_pv_parse",return_value=(core,{})), \
                 patch.object(w,"_export_pv_crosscheck",return_value={}), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"):
                self.assertTrue(w._stage_export_pv(["RSS failed"],now))
                saved=json.loads(w.PENDING_PATH.read_text())
                for k,v in prior.items():
                    self.assertEqual(saved[k],v)
                self.assertEqual(saved[w.EXPORT_PV_STATE_KEY]["month"],"2026-10")
                self.assertNotIn("product_event_id",saved[w.EXPORT_PV_STATE_KEY])
                self.assertIn(w.EXPORT_PV_HEADER,w.ALERT_PATH.read_text())
                self.assertIn("원 첨부표/API 수치 직접 대조 전",w.ALERT_PATH.read_text())
                with patch.object(w,"load_state",return_value=saved):
                    self.assertFalse(w._stage_export_pv([],now))

    def test_export_pv_missing_official_or_secondary_never_acknowledges(self):
        import datetime as dt
        now=dt.datetime(2026,11,30,tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value={}), \
                 patch.object(w,"_export_pv_bok_release",return_value=("","rss_access_or_parse_error:TimeoutError")), \
                 patch.object(w,"_export_pv_read") as read, \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"):
                self.assertFalse(w._stage_export_pv([],now))
                read.assert_not_called()
                self.assertFalse(w.PENDING_PATH.exists())
                self.assertFalse(w.ALERT_PATH.exists())


    def test_cpu_memory_source_verifiers_preserve_year_scope_and_quantities(self):
        new = ("2027年伺服器CPU出貨突破5,000萬顆 超微伺服器CPU營收將超越英特爾 "
               "Arm架構CPU出貨量年增79% DIGITIMES觀察，2027年全球伺服器CPU出貨量至5,260萬顆、年增45.7% 翁書婷 2026-10-19")
        prior = "2026/07/23-IC設計 預估2027年全球出貨量將達4,857.4萬顆"
        trend = ("Server CPU shipments are projected to increase 31% YoY in 2026. "
                 "In 2027, continued growth will drive server CPU shipments up by more than 40% YoY. "
                 "CPU-to-GPU/ASIC ratio shifts from 1:8 toward 1:2 or even 1:1.")
        amd = ("The 6th generation AMD EPYC Server CPU family will support DDR5 RDIMM and MRDIMMs. "
               "AMD plans to first support LPDDR5X SOCAMM2 with EPYC Server CPU code-named Verano available in 2027.")
        call = ("server revenue to grow more than 70% and Data Center segment revenue to more than double. "
                "We now expect server revenue to double year-over-year in 2027. "
                "More than 540 instance types; committed more than 240 Venice platforms.")
        for parser, body in ((w._cpu_digitimes_verified,new),(w._cpu_digitimes_prior_verified,prior),
                             (w._cpu_trend_verified,trend),(w._cpu_amd_memory_verified,amd),
                             (w._cpu_amd_call_verified,call)):
            self.assertTrue(parser(body), parser.__name__)
        self.assertFalse(w._cpu_digitimes_verified(new.replace("5,260","5,620")))
        self.assertFalse(w._cpu_digitimes_verified(new.replace("2026-10-19","2026-12-01")))
        self.assertFalse(w._cpu_trend_verified(trend.replace("1:8","1:4")))
        self.assertFalse(w._cpu_amd_memory_verified(amd.replace("2027","2028")))

    def test_cpu_memory_future_discovery_and_known_report_routing(self):
        self.assertTrue(w._cpu_memory_candidate({"title":"Server CPU shipment forecast as agentic AI raises DDR5 demand"}))
        self.assertFalse(w._cpu_memory_candidate({"title":"Desktop CPU gaming performance benchmark"}))
        self.assertFalse(w._cpu_memory_candidate({"title":"Server CPU benchmark comparison"}))
        self.assertTrue(w._cpu_baseline_story({"link":w.CPU_DIGITIMES_URLS[0]}))
        self.assertFalse(w._cpu_baseline_story({"link":"https://www.digitimes.com.tw/research/report/?v=20261201-123"}))
        self.assertFalse(w._cpu_baseline_story({"link":"https://example.com/20261019-336"}))

    def test_cpu_memory_partial_verification_ack_only_and_old_states_preserved(self):
        import datetime as dt
        import json
        old={"seen":{"old":{}}, "delivery_receipt":{"status":"confirmed","message_ids":[1]},
             w.NOMURA_NOV27_STATE_KEY:{"event_id":w.NOMURA_NOV27_EVENT_ID}}
        now=dt.datetime(2026,12,1,11,tzinfo=w.KST)
        def probe(urls, verifier):
            if verifier is w._cpu_digitimes_verified:
                return w.CPU_DIGITIMES_URLS[0],"verified"
            if verifier is w._cpu_digitimes_prior_verified:
                return w.CPU_DIGITIMES_PRIOR_URLS[0],"verified"
            return "","access_error:TimeoutError"
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value=old), \
                 patch.object(w,"_cpu_probe",side_effect=probe), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"):
                self.assertTrue(w._stage_cpu_memory(["RSS failed"],now))
                saved=json.loads(w.PENDING_PATH.read_text())
                for k,v in old.items():
                    self.assertEqual(saved[k],v)
                record=saved[w.CPU_MEMORY_STATE_KEY]
                self.assertEqual(set(record["events"]),{"digitimes_20261019"})
                self.assertEqual(record["events"]["digitimes_20261019"]["global_server_cpu_units"],52600000)
                self.assertIsNone(record["confirmed_abf_area_multiple"])
                self.assertIn("4,857.4만개 → 10월 19일 5,260만개",w.ALERT_PATH.read_text())
                self.assertNotIn("2027년 서버 매출 성장률 기존",w.ALERT_PATH.read_text())
                with patch.object(w,"load_state",return_value=saved):
                    self.assertFalse(w._stage_cpu_memory([],now))

    def test_cpu_memory_all_source_failures_do_not_stage(self):
        import datetime as dt
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value={}), \
                 patch.object(w,"_cpu_probe",return_value=("","access_error:TimeoutError")), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"):
                self.assertFalse(w._stage_cpu_memory([],dt.datetime(2026,12,1,tzinfo=w.KST)))
                self.assertFalse(w.PENDING_PATH.exists())
                self.assertFalse(w.ALERT_PATH.exists())

    def test_export_pv_bok_combined_keyword_landing_page_matches_month(self):
        body = ("2026년 10월 수출입물가지수 및 무역지수(잠정) "
                "등록일 2026.11.13 수출입물량지수 첨부파일 자료.xlsx 자료.pdf")
        def read(url,*args):
            return "<rss><channel></channel></rss>" if url == w.EXPORT_PV_BOK_RSS else body
        with patch.object(w,"_export_pv_read",side_effect=read):
            url,status=w._export_pv_bok_release("2026-10")
            self.assertEqual(url,w.EXPORT_PV_BOK_KNOWN["2026-10"])
            self.assertIn("not_attachment",status)
            self.assertEqual(w._export_pv_bok_release("2026-11")[0],"")

    def test_export_pv_rollover_recovers_unacknowledged_previous_month(self):
        import datetime as dt
        import json
        now=dt.datetime(2026,12,1,11,tzinfo=w.KST)
        core={"value_yoy":264.3,"value_mom":-6.4,"quantity_level":256.9,
              "quantity_yoy":40.2,"quantity_mom":-12.2,"price_level":267,
              "price_yoy":159.8,"price_mom":6.6}
        def release(month):
            return (w.EXPORT_PV_BOK_KNOWN["2026-10"],"verified") if month=="2026-10" else ("","target_release_not_found_in_current_feed")
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value={}), \
                 patch.object(w,"_export_pv_bok_release",side_effect=release), \
                 patch.object(w,"_export_pv_read",return_value="data"), \
                 patch.object(w,"_export_pv_parse",return_value=(core,{})) as parse, \
                 patch.object(w,"_export_pv_crosscheck",return_value={}), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"):
                self.assertTrue(w._stage_export_pv([],now))
                parse.assert_called_once_with("data","2026-10")
                saved=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(saved[w.EXPORT_PV_STATE_KEY]["month"],"2026-10")
                self.assertIn("기준월: 2026년 10월",w.ALERT_PATH.read_text())
                with patch.object(w,"load_state",return_value=saved):
                    self.assertFalse(w._stage_export_pv([],now))


    def test_gpu_rental_report_keeps_distinct_terms_and_source_scope(self):
        en=("Nvidia server sellers are offering discounts and faster delivery. "
            "Multiyear GPU rental prices dropped by 30% to 40%. "
            "B200 declined 8.8% between Nov. 8 and Nov. 24. "
            "SpaceX quoted prices fell about 30% for smaller clusters.")
        ko=("엔비디아 서버 판매업체는 할인과 납기 단축을 제안했다. "
            "일부 다년 계약 GPU 임대료가 30~40% 하락. "
            "B200 임대료는 11월 8일부터 24일 사이 8.8% 하락. "
            "스페이스X의 소규모 클러스터 임대 가격 약 30% 하락.")
        self.assertTrue(w._gpu_rental_report_verified(en))
        self.assertTrue(w._gpu_rental_report_verified(ko))
        self.assertFalse(w._gpu_rental_report_verified(en.replace("8.8%","18.8%")))
        self.assertFalse(w._gpu_rental_report_verified("GPU rental rates drop 40%"))
        self.assertTrue(w._gpu_rental_story({"link":w.GPU_RENTAL_ARTICLE_URL}))
        self.assertFalse(w._gpu_rental_story({"link":"https://www.aitimes.com/news/articleView.html?idxno=217981"}))
        self.assertFalse(w._gpu_rental_story({"title":"Nvidia unsold servers rental rates fall","published_kst":"2027-01-01"}))
        self.assertTrue(w._gpu_rental_candidate({"title":"Blackwell GPU rental prices fall amid data center oversupply"}))
        self.assertFalse(w._gpu_rental_candidate({"title":"GPU gaming benchmark and stock price fall"}))

    def test_gpu_rental_rule_is_existing_service_not_immediate_cancel(self):
        body=("Addressing Remote Access to Advanced Semiconductors. This rule is effective November 19, 2026. "
              "Any data center providing compute to Macau or Country Group D:5 prior to the publication date of this rule "
              "that wishes to continue must obtain a license within 90 days.")
        self.assertTrue(w._gpu_rental_rule_verified(body))
        self.assertFalse(w._gpu_rental_rule_verified(body.replace("90 days","60 days")))

    def _gpu_rental_index_fixture(self):
        def row(*cells):
            return "<tr>"+"".join("<td>"+str(c)+"</td>" for c in cells)+"</tr>"
        return ("Ornn Compute Price Index settlements. Executed-market benchmarks, not provider quotes.<table>"
                +row("GPU","Architecture and memory","Settled USD/GPU-hour","USD/GPU-day","USD/30-day month","1-day","7-day","30-day","Per-GPU market page")
                +row("NVIDIA H100 SXM","Hopper","$3.20 November 29, 2026","$76.80","$2,304.00","+2.2%","+10.0%","+5.6%","H100 SXM")
                +row("NVIDIA H200","Hopper","$7.15 November 29, 2026","$171.60","$5,148.00","+0.3%","+23.5%","+30.2%","H200")
                +row("NVIDIA B200","Blackwell","$9.49 November 29, 2026","$227.76","$6,832.80","-0.4%","+4.5%","-2.9%","B200")
                +row("NVIDIA B300","Blackwell Ultra","$10.72 November 29, 2026","$257.28","$7,718.40","-0.6%","-6.5%","-16.5%","B300")+"</table>")

    def test_gpu_rental_index_exact_period_model_unit_and_freshness(self):
        import datetime as dt
        now=dt.datetime(2026,12,1,15,tzinfo=w.KST)
        raw=self._gpu_rental_index_fixture()
        observation=w._gpu_rental_parse_index(raw,now)
        self.assertEqual(observation["settlement_date"],"2026-11-29")
        self.assertEqual(observation["models"]["B300"]["thirty_day_pct"],-16.5)
        self.assertEqual(observation["models"]["H200"]["thirty_day_pct"],30.2)
        for bad in (raw.replace("not provider quotes","provider quotes"),
                    raw.replace("NVIDIA B300","NVIDIA B200"),
                    raw.replace("$257.28","$25.728"),
                    raw.replace("$10.72 November 29","$10.72 November 28"),
                    raw.replace("November 29, 2026","November 10, 2026")):
            with self.assertRaises(ValueError):
                w._gpu_rental_parse_index(bad,now)

    def test_gpu_rental_index_material_change_hysteresis(self):
        import copy
        import datetime as dt
        old=w._gpu_rental_parse_index(self._gpu_rental_index_fixture(),dt.datetime(2026,12,1,15,tzinfo=w.KST))
        self.assertTrue(w._gpu_rental_index_changes({},old))
        self.assertFalse(w._gpu_rental_index_changes(old,old))
        new=copy.deepcopy(old)
        new["settlement_date"]="2026-11-30"
        new["models"]["B300"]["thirty_day_pct"]=-15.9
        self.assertFalse(w._gpu_rental_index_changes(old,new))
        new["models"]["B300"]["thirty_day_pct"]=-4.0
        self.assertTrue(any("B300" in x for x in w._gpu_rental_index_changes(old,new)))
        new["settlement_date"]=old["settlement_date"]
        self.assertIn("동일 관측일 중요 정정",w._gpu_rental_index_changes(old,new))
        new["settlement_date"]="2026-11-28"
        with self.assertRaises(ValueError):
            w._gpu_rental_index_changes(old,new)

    def test_gpu_rental_ack_gated_preserves_old_tracks_and_separates_report(self):
        import datetime as dt
        import json
        old={"seen":{"old":{}}, "delivery_receipt":{"status":"confirmed","message_ids":[1]},
             w.CPU_MEMORY_STATE_KEY:{"events":{"x":{}}}}
        now=dt.datetime(2026,12,1,15,tzinfo=w.KST)
        report={"source_url":w.GPU_RENTAL_REPORT_URLS[1],"official_regulation_verified":False}
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value=old), \
                 patch.object(w,"_gpu_rental_report_probe",return_value=(report,"verified")) as probe, \
                 patch.object(w,"_gpu_rental_supplement",return_value=({},"")), \
                 patch.object(w,"_export_pv_read",return_value=self._gpu_rental_index_fixture()), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"):
                self.assertTrue(w._stage_gpu_rental(["RSS failed"],now))
                saved=json.loads(w.PENDING_PATH.read_text())
                for k,v in old.items():
                    self.assertEqual(saved[k],v)
                self.assertNotIn(w.GPU_RENTAL_STATE_KEY,old)
                record=saved[w.GPU_RENTAL_STATE_KEY]
                self.assertEqual(record["report_event_id"],w.GPU_RENTAL_REPORT_ID)
                self.assertEqual(record["index"]["settlement_date"],"2026-11-29")
                body=w.ALERT_PATH.read_text()
                self.assertIn(w.GPU_RENTAL_REPORT_HEADER,body)
                self.assertIn(w.GPU_RENTAL_INDEX_HEADER,body)
                self.assertIn("공식 본문 검증 보류",body)
                with patch.object(w,"load_state",return_value=saved):
                    self.assertFalse(w._stage_gpu_rental([],now))
                probe.assert_called_once()

    def test_gpu_rental_failed_reads_no_ack_and_currency_safe(self):
        import datetime as dt
        import currency_krw_guard as guard
        now=dt.datetime(2026,12,1,15,tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value={}), \
                 patch.object(w,"_gpu_rental_report_probe",return_value=(None,"access_error:TimeoutError")), \
                 patch.object(w,"_gpu_rental_supplement",return_value=({},"")), \
                 patch.object(w,"_export_pv_read",side_effect=TimeoutError), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"):
                self.assertFalse(w._stage_gpu_rental([],now))
                self.assertFalse(w.PENDING_PATH.exists())
                self.assertFalse(w.ALERT_PATH.exists())
        new=w._gpu_rental_parse_index(self._gpu_rental_index_fixture(),now)
        body=w._gpu_rental_index_alert({},new,["최초 거래지수 기준선"])
        with patch.object(guard,"_rate",return_value=(1334.9,"test rate")):
            converted=guard.enforce_text(body)
        self.assertIn("9.49달러(",converted)
        guard.validate_text(converted)
        self.assertLessEqual(len(converted.encode("utf-16-le"))//2,3900)


    def test_gpu_rental_extra_facts_distinguish_participants_quotes_and_exposure(self):
        body=("Haight Street Compute event: sellers accounted for 59% of participants and buyers 23%. "
              "A provider got 8 to 10 offers for B200 B300 and Rubin, previously one or two offers per month. "
              "Delivery for Rubin previously no earlier than July, now February. "
              "Southeast Asian data centers accounted for 10% to 15% of Nvidia chip sales revenue, nearly half for Chinese end users. "
              "SpaceX Anthropic Google contracts cancelable on 90 days notice after an initial commitment. "
              "Greg Brockman November 18 said compute was severely underbuilt.")
        f=w._gpu_rental_extra_facts(body)
        self.assertEqual(f["haight_participants"]["other_pct_calculated"],18)
        self.assertEqual(f["server_offer_frequency"]["recent_per_week"],[8,10])
        self.assertEqual(f["rubin_delivery_offer"]["months_earlier"],5)
        self.assertEqual(f["sea_chip_revenue_exposure"]["implied_total_chip_sales_pct"],[5,7.5])
        self.assertEqual(f["spacex_contract_flexibility"]["notice_days"],90)
        self.assertIn("demand_counterevidence",f)
        self.assertNotIn("haight_participants",w._gpu_rental_extra_facts(body.replace("59%","159%")))
        self.assertNotIn("haight_participants",w._gpu_rental_extra_facts("59% sellers 23% buyers"))

    def test_gpu_rental_supplement_verifies_independent_contract_and_plan(self):
        oracle=("Nov 4 Reuters: Oracle canceled a five-year deal with Tencent worth $7 billion, "
                "access to 100,000 chips across Southeast Asia, Financial Times reported.")
        auction=("Compute Exchange December 2, 2026 auction B200 B300, 12 months starting April 1, 2027, matched at a clearing price.")
        self.assertTrue(w._gpu_rental_oracle_verified(oracle))
        self.assertFalse(w._gpu_rental_oracle_verified(oracle.replace("Nov 4","Nov 24")))
        self.assertTrue(w._gpu_rental_auction_verified(auction))
        self.assertFalse(w._gpu_rental_auction_verified(auction.replace("April 1, 2027","April 1, 2028")))

    def test_gpu_rental_supplement_only_new_facts_and_no_state_change_on_failure(self):
        import datetime as dt
        now=dt.datetime(2026,12,1,17,tzinfo=w.KST)
        old={"report_event_id":w.GPU_RENTAL_REPORT_ID,
             "index":{"settlement_date":"2026-11-30"},
             "report":{"featherless_new_lease_discount_max_pct_reported":20}}
        def read(url):
            if url in w.GPU_RENTAL_SUPPLEMENT_URLS:
                return "Haight Street Compute: sellers 59%, buyers 23%."
            raise TimeoutError()
        with patch.object(w,"_export_pv_read",side_effect=read):
            events,body=w._gpu_rental_supplement(old,old,now)
            self.assertEqual(set(events),{"haight_participants"})
            self.assertIn(w.GPU_RENTAL_SUPPLEMENT_HEADER,body)
            self.assertIn("참가자 비중",body)
            self.assertNotIn("supplement_events",old)
            saved={**old,"supplement_events":events}
            again,body=w._gpu_rental_supplement(saved,saved,now)
            self.assertEqual(again,events)
            self.assertEqual(body,"")
        with patch.object(w,"_export_pv_read",side_effect=TimeoutError()):
            self.assertEqual(w._gpu_rental_supplement({}, {}, now),({},""))

    def test_kb_dec1_report_family_is_one_event_not_future_revision(self):
        for title in (
            "“삼성전자, 내년 메모리 공급 부족 심화…HBM 가격 150% 인상” - 매일경제",
            '"HBM 가격 150% 올린다"…삼성전자, 실적·주주환원 쌍끌이 기대 - 한국경제',
            "KB證 “삼성전자, 2027년 메모리 공급 부족은 심화될 것…HBM 가격 150% 인상” - Chosunbiz",
            "記憶體庫存跌破10天　2027供應短缺加劇、三星HBM傳漲150%",
        ):
            row = {"title":title,"published_kst":"2026-12-02T11:00:00+09:00"}
            self.assertTrue(w._is_kb_dec1_story(row),title)
            self.assertFalse(w._is_kb_dec1_story(dict(row,published_kst="2026-12-20")))
        self.assertTrue(w._is_kb_dec1_story({"link":w.KB_DEC1_ORIGINAL}))
        self.assertFalse(w._is_kb_dec1_story({"title":"KB증권 삼성전자 HBM 가격 150% 전망 하향 정정","published_kst":"2026-12-02"}))
        self.assertFalse(w._is_kb_dec1_story({"link":"https://www.digitimes.com.tw/tech/dt/n/shwnws.asp?id=776692"}))

    def test_kb_dec1_body_gate_and_preserved_ack_state(self):
        import datetime as dt
        import json
        body = ("2026.12.01 KB증권 김동원 삼성전자 메모리 재고 10일 미만. D램 50~60%, 낸드 60~70%. "
                "전체 D램 생산능력의 32%. 신규 팹 건설 1.5년에서 3년 이상. "
                "2027년 비트 공급 최대 20%, 수요 26%. HBM4 가격 협상을 이미 완료했다. "
                "HBM 가격 150% 인상 전망. 내년 하반기 HBM4E 출하. 주요 고객 10개사 LTA 체결, 생산능력 70% 목표. "
                "2028~2029년 HBM 탑재량 증가 예상. " + "세부 수급 분석 설명. "*20)
        self.assertTrue(w._kb_dec1_body_verified(body))
        self.assertFalse(w._kb_dec1_body_verified(body.replace("50~60%","30~40%")))
        self.assertFalse(w._kb_dec1_body_verified("HBM 가격 150% 인상"))
        official = "Samsung HBM4 2027 demand exceeds supply, multi-year contracts"
        self.assertTrue(w._kb_dec1_official_verified(official))
        def reader(url):
            if url == w.KB_DEC1_ORIGINAL: raise TimeoutError()
            if url == w.KB_DEC1_SOURCES[0]: return body
            if url == w.KB_DEC1_OFFICIAL_URLS[0]: return official
            return ""
        source, org, outcomes = w._kb_dec1_probe(reader)
        self.assertEqual(source,w.KB_DEC1_SOURCES[0])
        self.assertEqual(org,w.KB_DEC1_OFFICIAL_URLS[0])
        self.assertIn("access_error:TimeoutError",outcomes[0][2])
        previous={"seen":{"old":{"title":"keep"}},"delivery_receipt":{"status":"confirmed","recipient_verified":True,"message_ids":[596]},
                  "hbm_market_pricing":{"blended_asp_yoy_pct":121}}
        now=dt.datetime(2026,12,2,12,tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value=previous), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"), \
                 patch.object(w,"_kb_dec1_probe",return_value=("","",outcomes)):
                self.assertFalse(w._stage_kb_dec1(["RSS failed"],now))
                self.assertFalse(w.PENDING_PATH.exists())
            with patch.object(w,"load_state",return_value=previous), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"), \
                 patch.object(w,"_kb_dec1_probe",return_value=(source,org,outcomes)):
                self.assertTrue(w._stage_kb_dec1(["RSS failed"],now))
                staged=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(staged["seen"],previous["seen"])
                self.assertEqual(staged["delivery_receipt"],previous["delivery_receipt"])
                self.assertEqual(staged["hbm_market_pricing"],previous["hbm_market_pricing"])
                report=staged[w.KB_DEC1_STATE_KEY]
                self.assertEqual(report["samsung_hbm_blended_asp_2027_yoy_forecast_pct"],150)
                self.assertIsNone(report["same_spec_hbm4_signed_unit_price_yoy_pct"])
                self.assertIsNone(report["lta_capacity_share_signed_pct"])
                notice=w.ALERT_PATH.read_text()
                for token in ("10일 미만","50~60%","60~70%","20%","26%","32%","+100~150%","2027년 하반기","10개사","70%","원 리서치 미열람",w.KB_DEC1_ORIGINAL):
                    self.assertIn(token,notice)
                self.assertLessEqual(len(notice.encode("utf-16-le"))//2,3900)
                with patch.object(w,"load_state",return_value=staged), patch.object(w,"_kb_dec1_probe",side_effect=AssertionError("already ACKed")):
                    self.assertFalse(w._stage_kb_dec1([],now))


    def test_gs_feedback_source_gate_and_evidence_scope(self):
        press=("2026-12-01 Goldman Sachs met with Hong Kong investors about memory. "
               "The market is underestimating the price elasticity of demand and potential positive offsetting effects.")
        relay=("2026.12.02 골드만삭스 홍콩 투자자들이 메모리 가격 20~30% 또는 70~80% 하락 주장. "
               "서버당 메모리 탑재 용량 증가 가능성. 가격 탄력성.")
        self.assertTrue(w._gs_feedback_press_verified(press))
        self.assertTrue(w._gs_feedback_relay_verified(relay))
        self.assertFalse(w._gs_feedback_press_verified("Goldman memory price elasticity"))
        self.assertFalse(w._gs_feedback_relay_verified(relay.replace("70~80%","50~60%")))
        self.assertFalse(w._gs_feedback_relay_verified(relay.replace("2026.12.02","2025.12.02")))
        def read(url):
            if url==w.GS_FEEDBACK_PRESS[0]:
                return press
            if url==w.GS_FEEDBACK_RELAYS[0]:
                return relay
            raise TimeoutError()
        p,n,context,prior,notes=w._gs_feedback_probe(read)
        self.assertEqual((p,n),(w.GS_FEEDBACK_PRESS[0],w.GS_FEEDBACK_RELAYS[0]))
        self.assertEqual((context,prior),("",""))
        self.assertTrue(any("access_error" in x[2] for x in notes))
        report=w._gs_feedback_alert(p,"","","")
        for token in ("70~80%","20~30%","3.33배","5배","독립 확인 전","골드만삭스 기본 전망이나 현재 실제 가격 하락률이 아님"):
            self.assertIn(token,report)
        self.assertNotIn("기본 전망은 DRAM -19%",report)
        self.assertNotIn("독립 확인 전",w._gs_feedback_alert(p,n,"",""))
        self.assertTrue(w._is_gs_feedback_story({"title":"골드만삭스 홍콩 투자자 미팅 메모리 가격 탄력성","published_kst":"2026-12-02"}))
        self.assertFalse(w._is_gs_feedback_story({"title":"골드만삭스 홍콩 투자자 미팅 메모리 가격 전망 하향 정정","published_kst":"2026-12-02"}))
        self.assertFalse(w._is_gs_feedback_story({"title":"Goldman Sachs memory price elasticity Hong Kong investors","published_kst":"2026-12-20"}))
        self.assertNotIn("4Q",w._meaning_line("Goldman Sachs memory price elasticity",""))
        self.assertNotIn("강하게 제시"," ".join(w._market_signal_details("Goldman Sachs memory price elasticity", "2028 price forecast")))

    def test_gs_feedback_pending_only_and_no_duplicate(self):
        import datetime as dt
        import json
        now=dt.datetime(2026,12,2,23,tzinfo=w.KST)
        previous={"seen":{"keep":{"title":"old"}},"delivery_receipt":{"status":"confirmed","recipient_verified":True,"message_ids":[3]},
                  "goldman_structural_memory":{"dram_undersupply_2028_pct":3.9}}
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value=previous), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"), \
                 patch.object(w,"_gs_feedback_probe",return_value=("","","","",[("press","source","access_error:TimeoutError")])):
                self.assertFalse(w._stage_gs_feedback(["RSS failed"],now))
                self.assertFalse(w.PENDING_PATH.exists())
            with patch.object(w,"load_state",return_value=previous), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"), \
                 patch.object(w,"_gs_feedback_probe",return_value=(w.GS_FEEDBACK_PRESS[0],"","","",[])):
                self.assertTrue(w._stage_gs_feedback(["RSS failed"],now))
                staged=json.loads(w.PENDING_PATH.read_text())
                for key in previous:
                    self.assertEqual(staged[key],previous[key])
                self.assertNotIn(w.GS_FEEDBACK_STATE_KEY,previous)
                data=staged[w.GS_FEEDBACK_STATE_KEY]
                self.assertEqual(data["investor_extreme_decline_pct"],[70,80])
                self.assertFalse(data["actual_price_decline_confirmed"])
                self.assertFalse(data["actual_server_content_increase_confirmed"])
                self.assertEqual(data["numeric_evidence"],"user_memo_independent_confirmation_pending")
                self.assertIn(w.GS_FEEDBACK_HEADER,w.ALERT_PATH.read_text())
                with patch.object(w,"load_state",return_value=staged),patch.object(w,"_gs_feedback_probe",side_effect=AssertionError("already confirmed")):
                    self.assertFalse(w._stage_gs_feedback([],now))



    def test_dec4_two_source_families_independent_and_ack_gated(self):
        import datetime as dt
        import json
        tf=("TrendForce 4 December 2026 2027 AI server shipments lowered from 36% to nearly 30%. "
            "In 2028 AI server shipment growth is projected to narrow to around 10%. 2029 recovery. "
            "Incoming orders remain largely unchanged; GPUs CPUs substrates kitting issues NVIDIA AMD ASIC. "
            "Export controls state-level restrictions. China 66% North America 85%. "
            "Capex 1.46 trillion 1.67 trillion 55% Oracle Microsoft.")
        sd=("SanDisk UBS Goeckeler data center is now half the market. A year or two into the future, data center probably 60%. "
            "Enterprise SSDs don't go to the spot market. Consumer markets adjust. "
            "Three U.S. hyperscalers. 50% this fiscal year, two-thirds next fiscal year. "
            "Floors on pricing give us about 80% gross margin. Third-party financial institution.")
        self.assertTrue(w._tf_server_dec4_verified(tf))
        self.assertFalse(w._tf_server_dec4_verified(tf.replace("66%","44%")))
        self.assertTrue(w._sndk_dec2_verified(sd))
        self.assertTrue(w._sndk_dec2_contracts_verified(sd))
        self.assertFalse(w._sndk_dec2_verified(sd.replace("60%","70%")))
        self.assertEqual(w.TF_SERVER_CHART[-1],(2028,4020,10.3,"전망"))
        self.assertTrue(w._dec4_family({"link":w.TF_SERVER_DEC4_URL}))
        self.assertFalse(w._dec4_family({"title":"TrendForce AI server further revision","published_kst":"2026-12-09"}))
        self.assertTrue(w._server_mix_candidate({"title":"TrendForce AI server shipment outlook"}))
        now=dt.datetime(2026,12,4,19,tzinfo=w.KST)
        prior={"seen":{"keep":{"title":"old"}},"delivery_receipt":{"status":"confirmed","message_ids":[3],"recipient_verified":True},"goldman_structural_memory":{"keep":1}}
        def read(url):
            if url==w.TF_SERVER_DEC4_URL:return tf
            if url==w.SNDK_DEC2_TRANSCRIPTS[0]:return sd
            if url==w.SNDK_DEC2_IR:return "UBS December 2, 2026"
            raise TimeoutError()
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value=prior), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"):
                self.assertFalse(w._stage_dec4_memory_demand(["RSS failed"],now,lambda url:"Access denied"))
                self.assertFalse(w.PENDING_PATH.exists())
                self.assertTrue(w._stage_dec4_memory_demand(["RSS failed"],now,read))
                staged=json.loads(w.PENDING_PATH.read_text())
                for key in prior:self.assertEqual(staged[key],prior[key])
                self.assertEqual(staged[w.TF_SERVER_DEC4_KEY]["chart_rows"][-1],[2028,4020,10.3,"전망"])
                self.assertFalse(staged[w.TF_SERVER_DEC4_KEY]["actual_order_cancellation_confirmed"])
                self.assertTrue(staged[w.SNDK_DEC2_KEY]["contracts_verified"])
                self.assertNotIn(w.TF_SERVER_DEC4_KEY,prior)
                report=w.ALERT_PATH.read_text()
                for token in ("1,180천 대","1,723천 대","2,138천 대","2,816천 대","3,645천 대","4,020천 대","50%","60%","80%","14,600억달러","16,700억달러"):
                    self.assertIn(token,report)
                with patch.object(w,"load_state",return_value=staged):
                    self.assertFalse(w._stage_dec4_memory_demand([],now,lambda u: self.fail("duplicate source fetch")))



    def test_nomura_dec3_scope_and_exact_annual_numbers(self):
        core="December 06, 2026 Nomura expects standard DRAM prices to rise moderately in the first half of 2027 before stabilizing near the ceiling for long-term contract prices."
        numeric="2026.12.05 범용 D램 LTA 가격 상한 노무라(12/3) 범용 D램 ASP(YoY) 전망: 26F 317% → 27F 35% → 28F -4%"
        self.assertTrue(w._nomura_dec3_core_verified(core))
        self.assertFalse(w._nomura_dec3_core_verified(core.replace("2026","2025")))
        self.assertFalse(w._nomura_dec3_core_verified("Nomura DRAM price ceiling"))
        self.assertTrue(w._nomura_dec3_numeric_verified(numeric))
        self.assertFalse(w._nomura_dec3_numeric_verified(numeric.replace("28F -4%","28F +4%")))
        self.assertFalse(w._nomura_dec3_numeric_verified(numeric.replace("317%","31.7%")))
        row={"title":"노무라 범용 D램 LTA 상한 2027 상반기 이후 안정","published_kst":"2026-12-07"}
        self.assertTrue(w._nomura_dec3_family(row))
        self.assertFalse(w._nomura_dec3_family(dict(row,title=row["title"]+" 정정")))
        self.assertFalse(w._nomura_dec3_family(dict(row,published_kst="2026-12-20")))
        report=w._nomura_dec3_alert(w.NOMURA_DEC3_CORE_URLS[0],"","","")
        for v in ("2026F: +317%","2027F: +35%","2028F: -4%","-282%p","-39%p","제공 메모 기준","실제 시세 아님"):
            self.assertIn(v,report)

    def test_nomura_dec3_ack_and_source_hold(self):
        import datetime as dt
        import json
        now=dt.datetime(2026,12,7,23,tzinfo=w.KST)
        previous={"seen":{"old":{"title":"keep"}},"delivery_receipt":{"status":"confirmed","recipient_verified":True,"message_ids":[123]},w.NOMURA_NOV27_STATE_KEY:{"event_id":"old"}}
        def read(url):
            if url==w.NOMURA_DEC3_CORE_URLS[0]:
                return "December 06, 2026 Nomura expects standard DRAM prices to rise moderately in the first half of 2027 before stabilizing near the ceiling for long-term contract prices."
            raise TimeoutError()
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            with patch.object(w,"load_state",return_value=previous), \
                 patch.object(w,"PENDING_PATH",root/"pending.json"), \
                 patch.object(w,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(w,"STATUS_PATH",root/"status.md"):
                self.assertFalse(w._stage_nomura_dec3(["rss"],now,lambda u:"Access denied"))
                self.assertFalse(w.PENDING_PATH.exists())
                self.assertTrue(w._stage_nomura_dec3(["rss"],now,read))
                staged=json.loads(w.PENDING_PATH.read_text())
                for k,v in previous.items():self.assertEqual(staged[k],v)
                self.assertNotIn(w.NOMURA_DEC3_KEY,previous)
                entry=staged[w.NOMURA_DEC3_KEY]
                self.assertEqual(entry["annual_asp_yoy_forecast_pct"],{"2026":317,"2027":35,"2028":-4})
                self.assertEqual(entry["annual_numeric_grade"],"user_memo_independent_verification_pending")
                self.assertIsNone(entry["actual_price_floor"])
                self.assertFalse(entry["price_ceiling_reached_confirmed"])
                self.assertIn(w.NOMURA_DEC3_HEADER,w.ALERT_PATH.read_text())
                with patch.object(w,"load_state",return_value=staged):
                    self.assertFalse(w._stage_nomura_dec3([],now,lambda u:self.fail("duplicate fetch")))



    def test_weekly_radar_013_evidence_and_pending(self):
        import datetime as dt
        import json
        core=("Weekly Radar 013 Dec 07, 2026 lead times shortening across four of the seven components. "
              "GPU returns to Balanced, tightness eases for DRAM and eSSD, and CPU supply remains tight despite shorter lead times. "
              "Severe shortages persist in HDD, ABF, and MLCC. Export controls and supply allocation. Trainium3SR SRAM MediaTek Broadcom TPU.")
        numeric=("메리츠증권 전기전자/IT부품 양승수 GPU의 리드타임은 기존 30~45주에서 30~40주로 단축, Tightening에서 Balanced. "
                 "CPU 역시 기존 25~30주에서 25주. DRAM과 eSSD의 리드타임은 각각 18주에서 16주, 16주에서 12주로 단축. "
                 "Very Tight에서 Tight, Tight에서 Easing. ABF 기판(48~56주), HDD(50주), MLCC(40주).")
        self.assertTrue(w._radar_013_verified(core))
        self.assertFalse(w._radar_013_verified(core.replace("four of the seven","three of the seven")))
        self.assertTrue(w._radar_numeric_verified(numeric))
        self.assertFalse(w._radar_numeric_verified(numeric.replace("18주에서 16주","18주에서 19주")))
        self.assertFalse(w._radar_numeric_verified("GPU 30~40주 DRAM 16주"))
        self.assertTrue(w._radar_family({"link":w.RADAR_CONFLICT}))
        self.assertFalse(w._radar_family({"title":"TrendForce Weekly Radar 014 new lead time revision","published_kst":"2026-12-14"}))
        prev={"seen":{"old":{"title":"keep"}},"delivery_receipt":{"status":"confirmed","message_ids":[4]}}
        now=dt.datetime(2026,12,8,11,tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as td:
            p=pathlib.Path(td)
            with patch.object(w,"load_state",return_value=prev),patch.object(w,"PENDING_PATH",p/"pending"),patch.object(w,"ALERT_PATH",p/"alert"),patch.object(w,"STATUS_PATH",p/"status"):
                self.assertFalse(w._stage_weekly_radar(["RSS"],now,lambda u:"Access denied"))
                self.assertFalse(w.PENDING_PATH.exists())
                def read(u):
                    if u==w.RADAR_013:return core
                    if u==w.RADAR_ARCHIVE:return "Weekly Radar 013"
                    if u==w.RADAR_NUMERIC[0]:return numeric
                    if u==w.RADAR_CONFLICT:return "TrendForce DRAM lead times improved to 19 weeks. eSSD lead times are at 16 weeks. CPUs holding at 25 to 30 weeks."
                    raise TimeoutError()
                self.assertTrue(w._stage_weekly_radar(["RSS"],now,read))
                pending=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(pending["seen"],prev["seen"])
                self.assertEqual(pending["delivery_receipt"],prev["delivery_receipt"])
                self.assertNotIn(w.RADAR_KEY,prev)
                record=pending[w.RADAR_KEY]["events"]["013"]
                self.assertEqual(len(record["rows"]),7)
                self.assertTrue(record["numeric_conflict_verified"])
                report=w.ALERT_PATH.read_text()
                for token in ("DRAM: 18주 → 16주","eSSD: 16주 → 12주","19주","25~30주","유료 원표","SRAM","MediaTek"):
                    self.assertIn(token,report)
                with patch.object(w,"load_state",return_value=pending):
                    self.assertFalse(w._stage_weekly_radar([],now,read))

    def test_weekly_radar_future_issue_has_date_and_explicit_change(self):
        body=("Weekly Radar 014 Dec 14, 2026 This Week in 30 Seconds "
              "GPU returns to Balanced, while DRAM lead times shorten further. "
              "Paid subscribers get the table.")
        got=w._radar_public_issue(body,14)
        self.assertEqual(got["date"],"2026-12-14")
        self.assertFalse(got["unchanged"])
        self.assertIsNone(w._radar_public_issue(body,15))
        self.assertIsNone(w._radar_public_issue("Weekly Radar 014 Access denied",14))


    def test_main_runs_currency_guard_after_output_generation(self):
        from contextlib import ExitStack
        with ExitStack() as stack:
            stack.enter_context(patch.object(w, "collect", return_value=([], [])))
            stack.enter_context(patch.object(w, "write_outputs"))
            stack.enter_context(patch.object(w, "_stage_nand_verified_reversal", return_value=False))
            stack.enter_context(patch.object(w, "_stage_nand_nov19_press_update", return_value=False))
            stack.enter_context(patch.object(w, "_stage_dram_nov27_update", return_value=False))
            stack.enter_context(patch.object(w, "_stage_nov28_cycle_followups", return_value=False))
            stack.enter_context(patch.object(w, "_stage_bofa_nov27", return_value=False))
            stack.enter_context(patch.object(w, "_stage_nomura_nov27", return_value=False))
            stack.enter_context(patch.object(w, "_stage_export_pv", return_value=False))
            stack.enter_context(patch.object(w, "_stage_cpu_memory", return_value=False))
            stack.enter_context(patch.object(w, "_stage_gpu_rental", return_value=False))
            stack.enter_context(patch.object(w, "_stage_kb_dec1", return_value=False))
            stack.enter_context(patch.object(w, "_stage_gs_feedback", return_value=False))
            stack.enter_context(patch.object(w, "_stage_dec4_memory_demand", return_value=False))
            stack.enter_context(patch.object(w, "_stage_nomura_dec3", return_value=False))
            stack.enter_context(patch.object(w, "_stage_weekly_radar", return_value=False))
            stack.enter_context(patch.object(w, "_stage_robot_memory", return_value=False))
            stack.enter_context(patch.object(w, "_stage_jpm_dec12", return_value=False))
            stack.enter_context(patch.object(w, "_stage_nand_dec12_evidence", return_value=False))
            stack.enter_context(patch.object(w, "_stage_dec13_details", return_value=False))
            stack.enter_context(patch.object(w, "_stage_dec21_evidence", return_value=False))
            stack.enter_context(patch.object(w, "_stage_tf_ai_revision", return_value=False))
            stack.enter_context(patch.object(w, "_stage_dec29_evidence", return_value=False))
            guard = stack.enter_context(patch.object(w.currency_krw_guard, "enforce_file"))
            w.main()
        guard.assert_called_once_with(w.ALERT_PATH)


class AppleCXMTPriceIntegrityTests(unittest.TestCase):
    def test_august_refusal_and_october_reprints_share_semantic_event(self):
        import apple_memory_procurement_watch as applewatch
        texts = (
            "CXMT refuses Apple's request for lower LPDDR5X DRAM prices.",
            "长鑫存储拒绝苹果低价采购要求，优先满足中国内需。",
            "애플의 메모리 단가 인하 요구를 창신메모리가 거절했다.",
        )
        for item in texts:
            with self.subTest(item=item):
                self.assertTrue(applewatch._apple_cxmt_discount_reprint(item))
        self.assertFalse(applewatch._verified_apple_cxmt_supply_event({
            "title":texts[0], "description":"", "link":"https://www.reuters.com/test"
        }))

    def test_xiaomi_lpddr6_or_open_talk_is_not_apple_supply_contract(self):
        import apple_memory_procurement_watch as applewatch
        self.assertFalse(applewatch._apple_cxmt_pair(
            "CXMT LPDDR6 mass produced for Xiaomi 18 Fold with Xring O3"))
        self.assertFalse(applewatch._verified_apple_cxmt_supply_event({
            "title":"Apple open to working with CXMT on memory",
            "description":"", "link":"https://www.cxmt.com/en/news/info_21.html"
        }))

    def test_new_cxmt_apple_contract_requires_direct_publisher(self):
        import apple_memory_procurement_watch as applewatch
        item={"title":"Apple and CXMT signed a supply agreement for LPDDR memory",
              "description":"", "link":"https://www.cxmt.com/en/news/agreement.html"}
        self.assertTrue(applewatch._verified_apple_cxmt_supply_event(item))
        item["link"]="https://cxmt.com.evil.example/news"
        self.assertFalse(applewatch._verified_apple_cxmt_supply_event(item))
        item["link"]="https://news.google.com/rss/articles/example"
        self.assertFalse(applewatch._verified_apple_cxmt_supply_event(item))

    def test_cxmt_supplier_has_a_distinct_fingerprint(self):
        import apple_memory_procurement_watch as applewatch
        key=applewatch._fact_key("Apple CXMT LPDDR5X memory contract 2027 Q2",{})
        self.assertIn("cxmt",key)
        self.assertNotIn("samsung",key)


    def test_russia_parallel_import_headlines_do_not_confirm_amendment(self):
        press = {
            "title": "Russia considers restoring Samsung and SK Hynix parallel imports for servers and SSD",
            "description": "Working group discussing imports; the Ministry has not adopted a decision.",
            "source": "Forbes / CNews",
            "link": "https://www.cnews.ru/news/top/2026-10-20_vlasti_zakrutili_gajki_i",
            "published_kst": "2026-10-20T12:00:00+09:00",
        }
        self.assertTrue(w._is_russia_memory_import_item(press))
        self.assertIsNone(w._extract_russia_memory_import_update(press))
        self.assertFalse(w.RUSSIA_MEMORY_IMPORT_BASELINE["official_restoration_confirmed"])
        self.assertTrue(w.RUSSIA_MEMORY_IMPORT_BASELINE["separate_memory_chip_codes"])
        self.assertEqual(w._russia_memory_import_changes(
            w.RUSSIA_MEMORY_IMPORT_BASELINE, {"stage": "working_group_discussion"}), [])

    def test_russia_old_ministry_order_does_not_become_restoration(self):
        original = {
            "title": "Россия: Приказ Минпромторга 4769 параллельного импорта",
            "description": "SAMSUNG HYNIX исключены из перечня 8471 70. Restrictions entered into force.",
            "source": "Минпромторг",
            "link": "https://minpromtorg.gov.ru/press-centre/news/4769/",
            "published_kst": "2026-05-27T12:00:00+09:00",
        }
        self.assertIsNone(w._extract_russia_memory_import_update(original))

    def test_russia_official_restore_and_effective_distinct(self):
        announcement = {
            "title": "Россия: приказ Минпромторга 4769 о параллельном импорте",
            "description": "SAMSUNG HYNIX возвращены в перечень параллельного импорта 8471 70",
            "source": "Минпромторг",
            "link": "https://minpromtorg.gov.ru/press-centre/news/real-decision/",
            "published_kst": "2026-11-15T09:00:00+09:00",
        }
        obs = w._extract_russia_memory_import_update(announcement)
        self.assertIsNotNone(obs)
        self.assertEqual(obs["stage"], "official_amendment")
        merged = w._merge_russia_memory_import(w.RUSSIA_MEMORY_IMPORT_BASELINE, obs)
        self.assertEqual(len(w._russia_memory_import_changes(w.RUSSIA_MEMORY_IMPORT_BASELINE, merged)), 1)
        assert merged["official_restoration_confirmed"]
        self.assertEqual(w._merge_russia_memory_import(merged, {"stage": "working_group_discussion"}), merged)
        effective = dict(obs, stage="effective")
        final = w._merge_russia_memory_import(merged, effective)
        self.assertEqual(final["stage"], "effective")
        self.assertEqual(w._russia_memory_import_changes(final, effective), [])

    def test_russia_newspaper_cannot_promote_official_state(self):
        report = {
            "title": "Russia Samsung SK Hynix parallel import restored",
            "description": "Government reportedly permits all SSD brands again, 8471 70.",
            "source": "News syndication",
            "link": "https://news.example.com/russia-policy",
            "published_kst": "2026-10-27T10:00:00+09:00",
        }
        self.assertIsNone(w._extract_russia_memory_import_update(report))

    def test_asp_rerating_context_is_not_standalone_price_alert(self):
        notes = "\n".join(w._asp_stock_rerating_context())
        self.assertIn("상승률의 전분기 대비 변화(%p)", notes)
        self.assertIn("실제 매입·소각", notes)
        self.assertIn("주가 t와 ASP 상승률 t-1", notes)
        self.assertIn("6~10개 분기", notes)
        self.assertIn("독립 재현 전", notes)
        self.assertIn("예측이 아님", notes)


class AppleNeoEvidenceTests(unittest.TestCase):
    def test_current_spec_and_forecast_are_separate(self):
        import apple_memory_procurement_watch as a
        import datetime as dt
        old = "MacBook Neo Apple A18 Pro chip 8GB unified memory"
        article = ("Bloomberg Mark Gurman MacBook Neo 2 around March. "
                   "The current A18 Pro has 8GB; A19 Pro has 12GB.")
        def source(url, timeout=12):
            return (old if url == a.NEO_SPEC_URL else article).encode()
        now = dt.datetime(2026, 11, 24, 10, 30, tzinfo=a.KST)
        key, body, health = a._neo_verified_signal({}, now, source)
        self.assertEqual(key, a.NEO_REPORT_KEY)
        self.assertIn("공식 출시일은 미발표", body)
        self.assertIn("OLED 전환 확인 없음", body)
        self.assertEqual(health["report_source"], "direct_article_verified")
        second, _, _ = a._neo_verified_signal({"seen_fact_keys": [key]}, now, source)
        self.assertIsNone(second)
        new = lambda url, timeout=12: b"MacBook Neo Apple A19 Pro chip 12GB unified memory"
        confirmed, _, _ = a._neo_verified_signal({"seen_fact_keys": [key]}, now, new)
        self.assertEqual(confirmed, a.NEO_OFFICIAL_KEY)

    def test_incomplete_or_failed_source_never_advances_neo_event(self):
        import apple_memory_procurement_watch as a
        import datetime as dt
        now = dt.datetime(2026, 11, 24, tzinfo=a.KST)
        def fake(url, timeout=12):
            if url == a.NEO_SPEC_URL:
                return b"MacBook Neo Apple A18 Pro chip 8GB unified memory"
            return b"Access denied"
        key, _, health = a._neo_verified_signal({}, now, fake)
        self.assertIsNone(key)
        self.assertEqual(health["report_source"], "content_unverified")
        with patch.object(a, "_fetch", side_effect=TimeoutError):
            health = {}
            self.assertEqual(a._collect(health), [])
            self.assertEqual(health["successful"], 0)
            self.assertEqual(health["failed"], len(a.SEARCHES))

    def test_neo_context_does_not_create_supplier_contract(self):
        import apple_memory_procurement_watch as a
        title = "MacBook Neo 2 likely to launch around March with A19 Pro and 12GB"
        self.assertTrue(a._neo_product_context(title))
        self.assertFalse(a._neo_explicit_supplier_milestone(title))
        self.assertTrue(a._neo_explicit_supplier_milestone(
            "Apple signed a memory supply agreement for the MacBook Neo"))
        self.assertEqual(a._neo_current_spec("MacBook Neo A18 Pro 8GB unified memory A19 Pro 12GB unified memory"),
                         "unverified")



class RobotMemoryEvidenceTests(unittest.TestCase):
    FORECAST=("2026년 10월 10일 자료. 발행일 2026년 10월 10일. 카운터포인트 휴머노이드 로봇 DRAM 전망. "
              "2026년 약 8,300Tbit에서 2030년 약 172,000Tbit로 증가. "
              "2026년 19GB에서 2030년 39GB로 증가.")
    SHIPMENT=("Counterpoint Research. Published Dec 4, 2026. "
              "Global humanoid robot shipments exceeded 16,000 units in Q3 2026, "
              "lifting cumulative 2026 shipments past 38,000 units.")
    KOREAN=("카운터포인트리서치. 2026년 3분기 글로벌 휴머노이드 로봇 출하량이 16,000대를 돌파하며 "
            "2026년 누적 출하량이 38,000대를 넘어섰다. 서울 – 2026년 12월 3일")
    RELAY=("Published: 2026-12-07. according to Counterpoint Research, third quarter of 2026. "
           "Global humanoid robot shipments exceeded 16,000 units during the quarter, "
           "bringing total shipments for the first nine months of 2026 to more than 38,000 units.")

    def test_historical_forecast_units_and_scope(self):
        x=w._robot_forecast_observation(self.FORECAST)
        self.assertEqual((x["publication_date"],x["start_tbit"],x["end_tbit"],x["start_gb"],x["end_gb"]),
                         ("2026-10-10",8300,172000,19,39))
        self.assertIsNone(w._robot_forecast_observation(self.FORECAST.replace("Tbit","GB")))
        self.assertIsNone(w._robot_forecast_observation("Access denied"))

    def test_shipments_period_and_lower_bounds(self):
        for raw,relay in ((self.SHIPMENT,False),(self.KOREAN,False),(self.RELAY,True)):
            x=w._robot_shipment_observation(raw,relay)
            self.assertIsNotNone(x)
            self.assertEqual((x["period"],x["quarter_units"],x["cumulative_units"]),("2026Q3",16000,38000))
            self.assertTrue(x["quarter_lower_bound"] and x["cumulative_lower_bound"])
        self.assertIsNone(w._robot_shipment_observation(self.SHIPMENT.replace("exceeded","projected")))
        self.assertIsNone(w._robot_shipment_observation(self.SHIPMENT.replace("Dec 4","Aug 4")))
        self.assertIsNone(w._robot_shipment_observation(self.SHIPMENT.replace("Counterpoint","Other")))

    def test_scope_and_safe_publisher_links(self):
        self.assertTrue(w._robot_family({"link":w.ROBOT_SHIP_Q3+"?cat=top-stories"}))
        self.assertFalse(w._robot_source_url("https://counterpointresearch.com.evil.example/en/insights/humanoid-robot-dram"))
        self.assertFalse(w._robot_family({"title":"Robot supplier revised memory deal", "source":"Other"}))
        self.assertFalse(w._robot_family({"title":"Robotics factory new production target"}))
        self.assertFalse(w._robot_family({"title":"Robot DRAM demand 20 fold", "source":"Other"}))

    def test_ack_gated_recovery_and_repeat(self):
        import datetime as dt, json
        now=dt.datetime(2026,12,8,18,49,tzinfo=w.KST)
        old={"seen":{"preserve":{"title":"previous event"}},"delivery_receipt":{"status":"confirmed"}}
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old))
                def read(url):
                    if url==w.ROBOT_MEMORY_BASELINE:return self.FORECAST
                    if url==w.ROBOT_SHIP_Q3:return self.SHIPMENT
                    raise TimeoutError()
                self.assertTrue(w._stage_robot_memory(["RSS"],now=now,read=read,discover=lambda:[]))
                self.assertEqual(w.load_state(),old)
                pending=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(pending["seen"],old["seen"])
                self.assertIn("2026Q3",pending[w.ROBOT_MEMORY_KEY]["shipments"])
                self.assertIn("신규 발표 아님",w.ALERT_PATH.read_text())
                self.assertIn("16,000대 초과",w.ALERT_PATH.read_text())
                self.assertIn("172,000Tbit",w.ALERT_PATH.read_text())
                self.assertTrue(w._stage_robot_memory(["RSS"],now=now,read=read,discover=lambda:[]))
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text())
                w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_robot_memory([],now=now,read=read,discover=lambda:[]))
                self.assertFalse(w.ALERT_PATH.exists())

    def test_failure_does_not_ack_or_replace_existing_alert(self):
        import datetime as dt,json
        now=dt.datetime(2026,12,8,18,49,tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text("{}")
                w.PENDING_PATH.write_text('{"seen":{"old":{}}}')
                w.ALERT_PATH.write_text("another existing alert")
                w.STATUS_PATH.write_text("status\n")
                self.assertFalse(w._stage_robot_memory([],now=now,read=lambda u:"Access denied",discover=lambda:[]))
                self.assertEqual(w.ALERT_PATH.read_text(),"another existing alert")
                self.assertNotIn(w.ROBOT_MEMORY_KEY,json.loads(w.PENDING_PATH.read_text()))
                self.assertIn("검증 보류",w.STATUS_PATH.read_text())

    def test_future_revision_and_same_values_are_distinct(self):
        import datetime as dt,json
        now=dt.datetime(2027,1,20,tzinfo=w.KST)
        baseline=w._robot_forecast_observation(self.FORECAST)
        url="https://counterpointresearch.com/ko/insights/humanoid-robot-dram-forecast-update"
        future=self.FORECAST.replace("2026년 10월 10일","2027년 1월 15일").replace("172,000","180,000")+" 전망 상향."
        old={"seen":{},"counterpoint_robot_memory":{"baseline":baseline,"shipments":{"2026Q3":w._robot_shipment_observation(self.SHIPMENT)},"forecasts":{}}}
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                # Real persisted baseline includes its source; avoid testing invented metadata.
                old[w.ROBOT_MEMORY_KEY]["baseline"]["source_url"]=w.ROBOT_MEMORY_BASELINE
                w.STATE_PATH.write_text(json.dumps(old))
                self.assertTrue(w._stage_robot_memory([],now=now,read=lambda u:future,discover=lambda:[url]))
                pending=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(pending[w.ROBOT_MEMORY_KEY]["forecasts"]["2026-2030"]["end_tbit"],180000)
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text())
                w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_robot_memory([],now=now,read=lambda u:future,discover=lambda:[url]))



class JPMDec12EvidenceTests(unittest.TestCase):
    BODY=("摩根大通在12月12日发布报告，预计DRAM和NAND价格将在2027年上半年见顶，NAND将先于DRAM走弱。"
          "2028年转向供需平衡或轻度过剩。2027年传统DRAM、HBM和NAND的平均售价分别上涨38%、96%和24%。"
          "2028年NAND供需将转向宽松，价格同比下跌约23%；传统DRAM价格则预计下跌约10%。"
          "HBM仍将保持相对强劲，2028年平均售价预计继续上涨15%。"
          "长协LTA目前覆盖DRAM超过50%、NAND超过40%的位元出货量。"
          "2028年LTA NAND价格跌幅约为14%，明显小于非LTA产品约31%的跌幅。"
          "三星和SK海力士2027年HBM业务平均营业利润率将超过70%。"
          "三星、SK海力士、美光、铠侠和闪迪累计自由现金流1.5万亿美元，9000亿美元返还股东。"
          "现金派发比例预计将升至约60%，高于2024至2026年的约40%。"
          "累计股东总回报率（TSR）收益率将超过40%。部分厂商2027年预期市盈率不足3倍。")

    def test_source_numbers_and_distinct_report_identity(self):
        rec=w._jpm_dec12_verified(self.BODY)
        self.assertEqual(rec["asp"],{"DRAM":[38,-10],"HBM":[96,15],"NAND":[24,-23]})
        self.assertTrue(rec["cash_and_margin_verified"])
        self.assertIsNone(w._jpm_dec12_verified(self.BODY.replace("96%","69%")))
        self.assertFalse(w._jpm_dec12_verified(self.BODY.replace("9000亿美元",""))["cash_and_margin_verified"])
        self.assertFalse(w._jpm_dec12_family({"link":w.JPM_CYCLE_URLS[0]}))
        self.assertTrue(w._jpm_dec12_family({"link":w.JPM_DEC12_URL}))
        self.assertFalse(w._jpm_dec12_family({"title":"JPMorgan revises NAND DRAM peak forecast","published_kst":"2026-12-14"}))

    def test_pending_then_ack_and_no_duplicate(self):
        import datetime as dt,json
        now=dt.datetime(2026,12,12,21,8,tzinfo=w.KST)
        old={"seen":{"old":{}},"jpm_memory_cycle_20261127":{"event_id":"old"}}
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old))
                self.assertFalse(w._stage_jpm_dec12(["RSS"],now,lambda u:"Access denied"))
                self.assertTrue(w._stage_jpm_dec12(["RSS"],now,lambda u:self.BODY))
                self.assertEqual(w.load_state(),old)
                pending=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(pending["seen"],old["seen"])
                self.assertEqual(pending[w.JPM_CYCLE_STATE_KEY],old[w.JPM_CYCLE_STATE_KEY])
                self.assertIn("2027년 +96% → 2028년 +15%",w.ALERT_PATH.read_text())
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text())
                w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_jpm_dec12([],now,lambda u:self.BODY))
                self.assertFalse(w.ALERT_PATH.exists())


class NANDDec12EvidenceTests(unittest.TestCase):
    SPOTS=("Spot prices of 512Gb TLC wafers fell 8.18% this week (Nov. 30), average quotations came to US$12.659.",
           "Spot prices of 512Gb TLC wafers dropped by 20.46% this week (Dec. 7), with average quotations arriving at US$10.069.")
    CAP=("Omdia estimates quarterly NAND wafer input. YMTC will reach 666,000 in the fourth quarter of 2027, "
         "from 345,000 in the first quarter of 2026. SK hynix including Solidigm is expected to use 450,000 wafers per quarter, "
         "down from 525,000 in early 2024.")
    def test_period_and_price_gates(self):
        self.assertTrue(w._nand_dec12_spot(self.SPOTS[0],0))
        self.assertTrue(w._nand_dec12_spot(self.SPOTS[1],1))
        self.assertFalse(w._nand_dec12_spot(self.SPOTS[1].replace("10.069","10.690"),1))
        self.assertTrue(w._nand_dec12_capacity(self.CAP))
        self.assertFalse(w._nand_dec12_capacity(self.CAP+" YMTC 666,000 per month"))
        self.assertFalse(w._nand_dec12_capacity(self.CAP.replace("345,000","335,000")))
        self.assertFalse(w._nand_dec12_review_family({"link":w.NAND_DEC12_REVIEW_URLS[0],"title":"Samsung confirms cancelled NAND expansion"}))
        self.assertTrue(w._nand_dec12_review_family({"link":w.NAND_DEC12_REVIEW_URLS[0],"title":"NAND reconsider expansion"}))

    def test_backfill_only_new_data_with_ack_gate_and_two_capacity_sources(self):
        import datetime as dt,json
        now=dt.datetime(2026,12,13,tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            old={"seen":{"preserve":{}},"jpm_memory_cycle_20261212":{"event_id":"confirmed"}}
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old))
                def read(u):
                    if u in w.NAND_DEC12_SPOT_URLS:return self.SPOTS[w.NAND_DEC12_SPOT_URLS.index(u)]
                    if u==w.NAND_DEC12_CAPACITY_URLS[0]:return self.CAP
                    raise TimeoutError()
                self.assertTrue(w._stage_nand_dec12_evidence(["RSS"],now,read))
                pending=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(w.load_state(),old)
                self.assertIn("spot_id",pending[w.NAND_DEC12_KEY])
                self.assertNotIn("capacity_id",pending[w.NAND_DEC12_KEY])
                self.assertEqual(pending["seen"],old["seen"])
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text())
                w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_nand_dec12_evidence([],now,read))
                def read2(u):
                    if u in w.NAND_DEC12_CAPACITY_URLS:return self.CAP
                    raise TimeoutError()
                self.assertTrue(w._stage_nand_dec12_evidence([],now,read2))
                self.assertIn("666,000장",w.ALERT_PATH.read_text())
                self.assertNotIn("NAND 현물 호가 11/30",w.ALERT_PATH.read_text())
                self.assertEqual(w.load_state()["seen"],old["seen"])
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text())
                w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_nand_dec12_evidence([],now,read2))


class Dec13DetailEvidenceTests(unittest.TestCase):
    JPM=("JP모건은 46쪽 분량의 보고서. 일반 DRAM, HBM, NAND의 평균 가격은 2027년에 각각 38%, 96%, 24% 상승할 것으로 전망된다. "
         "2028년 전망은 각각 10% 하락, 15% 상승, 23% 하락이다. 2028년 일반 DRAM 전망은 7% 상승에서 10% 하락으로 바뀌었고, "
         "NAND 전망은 4% 하락에서 23% 하락으로 바뀌었다. ASIC 고객은 칩당 HBM 용량을 계속 늘리고 있으며, "
         "2028년에는 HBM 비트 수요의 거의 절반을 차지할 것으로 예상된다.")
    DDR=("The average spot price of mainstream chips (i.e., DDR4 1Gx8 3200MT/s) has dropped by 1.85% "
         "from US$41.57 last week (Dec. 2) to US$40.80 this week (Dec. 8).")
    MLC=("The average price of 128-gigabit (Gb) multi-level cell (MLC) NAND fell 7.97% to $28.17 in November. "
         "It marked the first decline in 23 months. Prices remained unchanged at $30.61 in October. "
         "Customers are switching to SLC and TLC.")
    RELAY=("128Gb MLC 낸드의 11월 평균 고정거래가격은 28.17달러로 전월보다 7.97% 떨어졌다. "
           "2024년 12월 이후 첫 하락. 고객들이 SLC와 TLC로 전환했다.")
    ORDER=("Some Chinese CSPs began reducing their 2027 server DRAM bit demand outside long-term agreements (LTAs). "
           "However, North American CSPs quickly absorbed the resulting supply availability. Chinese CSPs began scaling back their "
           "enterprise SSD procurement plans for 2027. These reductions have exceeded the additional orders placed by North American CSPs.")

    def test_exact_evidence_and_scope(self):
        self.assertTrue(w._dec13_jpm_values(self.JPM))
        self.assertFalse(w._dec13_jpm_values(self.JPM.replace("7% 상승","7% 하락")))
        self.assertTrue(w._dec13_ddr4_values(self.DDR))
        self.assertFalse(w._dec13_ddr4_values(self.DDR.replace("40.80","40.08")))
        self.assertTrue(w._dec13_mlc_elec(self.MLC))
        self.assertTrue(w._dec13_mlc_relay(self.RELAY))
        self.assertTrue(w._dec13_order_values(self.ORDER))
        self.assertFalse(w._dec13_order_values(self.ORDER.replace("have exceeded","were lower than")))
        self.assertFalse(w._dec13_reprint_family({"title":"정정 낸드 현물가 한 주 새 20% 급락…메모리 피크아웃 우려","published_kst":"2026-12-13"}))

    def test_jpm_repost_fallback_only_missing_event_and_no_resend(self):
        import datetime as dt,json
        now=dt.datetime(2026,12,13,tzinfo=w.KST)
        parent={"event_id":w.JPM_DEC12_EVENT,"asp":{"DRAM":[38,-10],"HBM":[96,15],"NAND":[24,-23]}}
        detail={"ddr4_id":"already-sent","mlc_id":"already-sent","order_id":"already-sent",
                "bernstein_id":"already-sent","samsung_context_id":"already-sent"}
        old={"seen":{},w.JPM_DEC12_KEY:parent,w.DEC13_DETAIL_KEY:detail}
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old))
                fallback=w.DEC13_JPM_DETAIL_SOURCES[2]
                def read(u):
                    if u==fallback:return self.JPM
                    raise TimeoutError()
                self.assertTrue(w._stage_dec13_details(["RSS"],now,read))
                pending=json.loads(w.PENDING_PATH.read_text())
                actual=pending[w.DEC13_DETAIL_KEY]
                self.assertEqual(actual["jpm_revision"],{"DRAM":[7,-10],"NAND":[-4,-23]})
                self.assertEqual(actual["jpm_source"],fallback)
                self.assertIn("not_independently_verified",actual["jpm_grade"])
                self.assertEqual(w.load_state(),old)
                body=w.ALERT_PATH.read_text()
                self.assertIn("+7% → -10% (-17%p)",body)
                self.assertIn("-4% → -23% (-19%p)",body)
                from scripts.memory_alert_image import dec13_detail_charts
                charts=dec13_detail_charts(body)
                self.assertEqual(len(charts),1)
                self.assertEqual(charts[0]["rows"],[("2028년 범용 DRAM",7,-10),("2028년 NAND",-4,-23)])
                self.assertNotIn("DDR4 현물 호가",body)
                self.assertNotIn("번스타인 12/7",body)
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text())
                w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_dec13_details([],now,read))

    def test_jpm_all_relays_fail_or_disagree_stays_pending(self):
        import datetime as dt,json
        now=dt.datetime(2026,12,13,tzinfo=w.KST)
        old={"seen":{},w.JPM_DEC12_KEY:{"event_id":w.JPM_DEC12_EVENT,"asp":{"DRAM":[38,-10],"HBM":[96,15],"NAND":[24,-23]}},
             w.DEC13_DETAIL_KEY:{"ddr4_id":"sent","mlc_id":"sent","order_id":"sent","bernstein_id":"sent","samsung_context_id":"sent"}}
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old))
                self.assertFalse(w._stage_dec13_details([],now,lambda u:self.JPM.replace("7% 상승","7% 하락")))
                self.assertFalse(w.ALERT_PATH.exists())
                self.assertFalse(w.PENDING_PATH.exists())
                self.assertEqual(w.load_state(),old)

    def test_partial_evidence_and_ack_only(self):
        import datetime as dt,json
        now=dt.datetime(2026,12,13,tzinfo=w.KST)
        parent={"event_id":w.JPM_DEC12_EVENT,"asp":{"DRAM":[38,-10],"HBM":[96,15],"NAND":[24,-23]}}
        old={"seen":{"preserve":{}},"jpm_memory_cycle_20261212":parent}
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old))
                def read(u):
                    if u==w.DEC13_JPM_DETAIL:return self.JPM
                    if u==w.DEC13_TF_ORDER:return self.ORDER
                    if u==w.NAND_DEC12_SPOT_URLS[1]:return self.DDR
                    if u==w.DEC13_MLC_ELEC:return self.MLC
                    raise TimeoutError()
                self.assertTrue(w._stage_dec13_details(["RSS"],now,read))
                pending=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(w.load_state(),old)
                self.assertEqual(pending["seen"],old["seen"])
                self.assertEqual(pending[w.JPM_DEC12_KEY],parent)
                self.assertIn("jpm_revision_id",pending[w.DEC13_DETAIL_KEY])
                self.assertNotIn("mlc_id",pending[w.DEC13_DETAIL_KEY])
                self.assertIn("원문 독립확인 전",w.ALERT_PATH.read_text())
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text())
                w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_dec13_details([],now,read))
                def read2(u):
                    if u==w.DEC13_MLC_ELEC:return self.MLC
                    if u==w.DEC13_INFOMAX[0]:return self.RELAY
                    raise TimeoutError()
                self.assertTrue(w._stage_dec13_details([],now,read2))
                self.assertIn("30.61달러",w.ALERT_PATH.read_text())
                self.assertNotIn("2028년 범용 DRAM 수정",w.ALERT_PATH.read_text())
                self.assertEqual(w.load_state()["seen"],old["seen"])
                self.assertIn("mlc_id",json.loads(w.PENDING_PATH.read_text())[w.DEC13_DETAIL_KEY])


class JPM2027RevisionRecoveryTests(unittest.TestCase):
    OLD = ("摩根大通在8月9日发布的全球存储市场报告中，受供给短缺推动，"
           "DRAM平均售价（ASP）2026年同比上涨236%，2027年再涨29%，2028年仍上涨7%。")
    NEW = ("December 12, 2026, J.P. Morgan Asia Pacific Equity Research report. "
           "The team now expects both DRAM and NAND to move to balance or slight over-supply in 2028, "
           "after a shortage in 2027. For conventional DRAM, J.P. Morgan forecasts average selling prices "
           "up 38% in 2027 and down 10% in 2028. For NAND, it expects a 24% rise in 2027 followed by a 23% fall in 2028.")
    def test_source_scope_and_direction(self):
        self.assertTrue(w._dec13_jpm_2027_old(self.OLD))
        self.assertTrue(w._dec13_jpm_2027_new(self.NEW))
        self.assertFalse(w._dec13_jpm_2027_old(self.OLD.replace("再涨29%","再涨28%")))
        self.assertFalse(w._dec13_jpm_2027_old(self.OLD.replace("DRAM","HBM")))
        self.assertFalse(w._dec13_jpm_2027_new(self.NEW.replace("up 38%","up 83%")))
        self.assertFalse(w._dec13_jpm_2027_new(self.NEW.replace("December 12, 2026","December 11, 2026")))

    def test_recover_once_after_confirmed_2028_without_resend(self):
        import datetime as dt,json
        from scripts.memory_alert_image import dec13_detail_charts
        now=dt.datetime(2026,12,14,tzinfo=w.KST)
        parent={"event_id":w.JPM_DEC12_EVENT,"asp":{"DRAM":[38,-10],"HBM":[96,15],"NAND":[24,-23]}}
        detail={"jpm_revision_id":"jpm-20261212-asp-old-vs-new-repost-v1","jpm_revision":{"DRAM":[7,-10],"NAND":[-4,-23]},
                "ddr4_id":"sent","mlc_id":"sent","order_id":"sent","bernstein_id":"sent","samsung_context_id":"sent"}
        old={"seen":{"preserve":{}},w.JPM_DEC12_KEY:parent,w.DEC13_DETAIL_KEY:detail}
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old))
                w.STATUS_PATH.write_text("status\n")
                def failed(u):
                    if u in w.DEC13_JPM_2027_NEW_SOURCES:return self.NEW
                    raise TimeoutError()
                self.assertFalse(w._stage_dec13_details([],now,failed))
                self.assertFalse(w.ALERT_PATH.exists())
                self.assertIn("검증 보류",w.STATUS_PATH.read_text())
                def read(u):
                    if u in w.DEC13_JPM_2027_OLD_SOURCES:return self.OLD
                    if u in w.DEC13_JPM_2027_NEW_SOURCES:return self.NEW
                    raise AssertionError(u)
                self.assertTrue(w._stage_dec13_details(["RSS"],now,read))
                self.assertEqual(w.load_state(),old)
                pending=json.loads(w.PENDING_PATH.read_text())
                new=pending[w.DEC13_DETAIL_KEY]
                self.assertEqual(new["jpm_2027_revision"],{"DRAM":[29,38]})
                self.assertEqual(new["jpm_revision"],detail["jpm_revision"])
                self.assertIsNone(new["jpm_balance_2028"]["exact_sufficiency_pct"])
                self.assertEqual(pending["seen"],old["seen"])
                body=w.ALERT_PATH.read_text()
                self.assertIn("+29% → +38% (+9%p)",body)
                self.assertNotIn("2028년 범용 DRAM 수정:",body)
                self.assertEqual(dec13_detail_charts(body)[0]["rows"],[("2027년 범용 DRAM",29,38)])
                # State is still pending until the existing Telegram ACK path.
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text())
                w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_dec13_details([],now,read))



class Dec21EvidenceTests(unittest.TestCase):
    PRIOR="25 November 2026. 2027 DRAM market is expected to remain undersupplied. North American CSPs quickly absorbed supply. NAND Flash oversupplied market."
    OUTLOOK=("2027 Memory Outlook: BIS Rules Ease Memory Shortage 2026-12-21. Downgrade in Server Demand to Shift 2027 DRAM Market into Mild Oversupply. "
             "DRAM undersupply is expected to ease. RDIMM inventory is piling up. PC OEMs are also pulling in less. Consumer DRAM prices should start falling in late 2027. "
             "Full-year ASP and supplier revenue are still expected to grow. NAND Flash Oversupply Widens. Contract prices are expected to fall step by step from 1H27. "
             "Flat full-year ASP and revenue growth coming from higher bit shipments. Server shipment growth downward. Notebook and smartphone volumes to decline in 2027. "
             "Enterprise SSD's share of total demand keeps rising. Lowered its 2027 bit demand forecasts for both DRAM and NAND Flash.")
    BULLETIN=("DRAM Market Bulletin - Dec. 16, 2026 2026-12-16. Contract gains possibly turn negative by year-end. "
              "Inventory should come back down in 1H27. Supply is being redirected to US CSPs. Server memory inventory is building. Focus on destocking.")
    ELEC=("DDR5까지 현물가 하락. 16일 시장조사업체 트렌드포스. DDR5 16기가비트(Gb) 최근 4주간 11.6% 하락. 52.5달러 61.5달러 대비 14.6%. "
          "DDR4 8Gb 39.8달러 47.04달러 대비 15.4%. DDR4 16Gb 68.5달러 83.61달러 대비 18.1%. "
          "지난 7일 기준 DDR5 32기가바이트(GB) RDIMM 1365달러 전주 대비 12.78% 하락. 4분기 PC용 D램 고정거래가격 18~23%보다 5%p 축소.")
    CATALOG="DRAM Market Tracker – 4Q26 Database 16 Dec 2026"
    YNA=("옴디아 2026년12월20일 1Gb당 2.36달러 1.67달러 40.9% 1.60달러 2.10달러 31.5% 9.4%포인트 "
         "1조1천428억달러 6천850억달러 66.8% 6천348억달러 1조14억달러 57.8% 1조2천604억달러 1조1천834억달러 1조2천748억달러 "
         "10.3% 6.1% 감소 7.7% 49.2% 52.7% 2.21달러 1.68달러 1.44달러 6.5% 23.7% 14.8% "
         "4천93억Gb 4천845억Gb 5천713억Gb 7천26억Gb 8천880억Gb 29.4% 18.4% 17.9% 23.0% 26.4%")
    CHOSUN=("Omdia 2026.12.20 40.9% 31.5% 9.4 percentage points 66.8% 57.8% $1.1428 trillion $685 billion "
            "$1.2604 trillion $1.1834 trillion $1.2748 trillion 10.3% 6.1% 7.7% 52.7% 49.2% $2.21 $1.68 $1.44 484.5 billion Gb 888 billion Gb")
    def read(self,url):
        return {w.DEC21_TF_PRIOR:self.PRIOR,w.DEC21_TF_OUTLOOK:self.OUTLOOK,w.DEC21_TF_BULLETIN:self.BULLETIN,w.DEC21_ELEC:self.ELEC,w.DEC21_OMDIA:self.CATALOG,w.DEC21_YNA:self.YNA,w.DEC21_CHOSUN:self.CHOSUN}[url]
    def test_source_scope(self):
        for name,body in (("prior",self.PRIOR),("outlook",self.OUTLOOK),("bulletin",self.BULLETIN),("elec",self.ELEC),("catalog",self.CATALOG),("yna",self.YNA),("chosun",self.CHOSUN)):
            self.assertTrue(w._dec21_verified(name,body),name)
        self.assertFalse(w._dec21_verified("outlook",self.OUTLOOK.replace("Mild Oversupply","Severe Shortage")))
        self.assertFalse(w._dec21_verified("outlook",self.OUTLOOK.replace("2026-12-21","2026-12-20")))
        self.assertFalse(w._dec21_verified("elec",self.ELEC.replace("52.5달러","52.0달러")))
        self.assertFalse(w._dec21_verified("yna",self.YNA.replace("1조1천428","1조1천482")))
    def test_independent_recovery_pending_and_no_duplicate(self):
        import datetime as dt,json
        now=dt.datetime(2026,12,22,tzinfo=w.KST)
        old={"seen":{"generic-tf":{"title":"2027 Memory Outlook: BIS Rules Ease Memory Shortage"}},"unchanged":{"x":1}}
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old));w.STATUS_PATH.write_text("status\n")
                def first(u):
                    if u in (w.DEC21_TF_PRIOR,w.DEC21_TF_OUTLOOK):return self.read(u)
                    raise TimeoutError()
                self.assertTrue(w._stage_dec21_evidence(["RSS"],now,first))
                pending=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(w.load_state(),old)
                self.assertEqual(pending["seen"],old["seen"])
                self.assertIsNone(pending[w.DEC21_EVIDENCE_KEY]["dram_sufficiency"]["exact_pct"])
                self.assertNotIn("spot_id",pending[w.DEC21_EVIDENCE_KEY])
                self.assertIn("검증 보류",w.STATUS_PATH.read_text())
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text());w.ALERT_PATH.unlink()
                self.assertTrue(w._stage_dec21_evidence([],now,self.read))
                new=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(new["unchanged"],old["unchanged"])
                self.assertNotIn(w.DEC21_TF_HEADER,w.ALERT_PATH.read_text())
                self.assertIn(w.DEC21_OMDIA_HEADER,w.ALERT_PATH.read_text())
                self.assertIsNone(new[w.DEC21_EVIDENCE_KEY]["rdimm"]["prior_usd"])
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text());w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_dec21_evidence([],now,self.read))
    def test_exact_family(self):
        self.assertTrue(w._dec21_family({"link":w.DEC21_TF_OUTLOOK}))
        self.assertFalse(w._dec21_family({"link":w.DEC21_TF_OUTLOOK,"title":"정정 발표"}))
        self.assertFalse(w._dec21_family({"link":w.DEC21_ELEC.replace("66972","66973")}))
        self.assertFalse(w._dec21_family({"title":"2027 Memory Outlook: January update","published_kst":"2027-01-02"}))



class TFAIServerRevisionTests(unittest.TestCase):
    EN=("23 December 2026. Global AI server shipment growth for 2027 has been revised downward to 28-29% YoY, "
        "with growth expected to slow to around 8% in 2028. TrendForce lowered its forecast for global AI server "
        "shipment growth to 28–29% YoY in 2027 and to approximately 8% in 2028. "
        "Remote access to computing resources, midterm elections, HBM, CPUs, IC substrates, high-end MLCCs, "
        "lengthy assembly cycles, 2H27, Export Controls Modernization Act awaiting President Trump's signature.")
    TW=("23 December 2026 下調2027年全球AI server出貨年增幅預估至28-29%，2028年約為8%。"
        "遠端存取 期中選舉 HBM CPU 載板 MLCC 機櫃組裝 2027下半年 出口管制現代化法案 待總統川普簽署生效")
    NEXT="TrendForce has revised global AI server shipment growth to 26-27% YoY in 2027 and to approximately 6% in 2028."
    def test_explicit_scope_ranges(self):
        self.assertTrue(w._tf_ai_initial_verified(self.EN))
        self.assertTrue(w._tf_ai_initial_verified(self.TW))
        self.assertFalse(w._tf_ai_initial_verified(self.EN.replace("28–29%","30–31%")))
        self.assertFalse(w._tf_ai_rates(self.NEXT.replace("AI server","GPU accelerator")))
        self.assertEqual(w._tf_ai_rates(self.NEXT),{"2027":[26,27,False],"2028":[6,6,True]})
        self.assertEqual(w._tf_ai_delta([30,30,True],[28,29,False]),[-2,-1,True])
    def test_pending_fallback_followup_no_duplicate(self):
        import datetime as dt,json
        from scripts.memory_alert_image import tf_ai_revision_charts
        now=dt.datetime(2026,12,23,tzinfo=w.KST)
        old={"seen":{"keep":{}},w.DEC21_EVIDENCE_KEY:{"omdia_id":"sent"},
             w.TF_SERVER_DEC4_KEY:{"event_id":w.TF_SERVER_DEC4_ID,"shipment_growth_2027_prior_approx_pct":36,
             "shipment_growth_2027_new_approx_pct":30,"shipment_growth_2028_approx_pct":10}}
        next_url="https://www.trendforce.com/presscenter/news/20261224-13400.html"
        index='<a href="/presscenter/news/20261224-13400.html">Global AI server shipment growth forecast</a>'
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old));w.STATUS_PATH.write_text("status\n")
                def fail(url):raise TimeoutError()
                self.assertFalse(w._stage_tf_ai_revision([],now=now,read=fail))
                self.assertIn("검증 보류",w.STATUS_PATH.read_text())
                self.assertFalse(w.PENDING_PATH.exists())
                def read(url):
                    if url==w.TF_AI_EN:raise TimeoutError()
                    if url==w.TF_AI_TW:return self.TW
                    if url==next_url:return self.NEXT
                    raise AssertionError(url)
                self.assertTrue(w._stage_tf_ai_revision(["RSS"],now=now,read=read))
                self.assertEqual(w.load_state(),old)
                staged=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(staged["seen"],old["seen"])
                self.assertEqual(staged[w.DEC21_EVIDENCE_KEY],old[w.DEC21_EVIDENCE_KEY])
                self.assertEqual(staged[w.TF_AI_REV_KEY]["latest"]["rates"],w.TF_AI_FIRST)
                self.assertEqual(len(tf_ai_revision_charts(w.ALERT_PATH.read_text())),2)
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text());w.ALERT_PATH.unlink()
                same='<a href="/presscenter/news/20261223-13370.html">AI server shipment growth forecast</a>'
                self.assertFalse(w._stage_tf_ai_revision([],now=now,read=lambda u:self.EN,index_read=lambda u:same))
                tomorrow=now+dt.timedelta(days=1)
                self.assertEqual(w._tf_ai_index_links(index,w.TF_AI_INDEXES[0],tomorrow),[next_url])
                self.assertTrue(w._stage_tf_ai_revision([],now=tomorrow,read=read,index_read=lambda u:index))
                self.assertIn("2027년 이전 전망: +28~29%",w.ALERT_PATH.read_text())
                self.assertIn("2027년 신규 전망: +26~27%",w.ALERT_PATH.read_text())
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text());w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_tf_ai_revision([],now=tomorrow,read=read,index_read=lambda u:index))



class Dec21RegionalFallbackTests(unittest.TestCase):
    def test_same_publisher_chinese_summary(self):
        prior="25 November 2026 DRAM市場儘管得以延續供不應求態勢 北美CSP即時補上 供過於求 NAND Flash"
        outlook=("2026-12-21 2027年記憶體展望 DRAM供不應求情勢緩解 Server需求下修帶動2027年DRAM市場轉為小幅供過於求 "
                 "中系CSPs下修採購致庫存攀升 2027年底轉跌 全年ASP與營收仍成長 NAND Flash供過於求擴大 "
                 "合約價自上半年起陸續轉跌 ASP持平、營收靠出貨成長 NB與smartphone皆衰退 enterprise SSD")
        bulletin="2026-12-16 DRAM市場快訊 年底恐轉跌 2027年上半年可望回落 供給轉往美系 伺服器記憶體庫存累積 以去化為主"
        self.assertTrue(w._dec21_tw_verified("prior",prior))
        self.assertTrue(w._dec21_tw_verified("outlook",outlook))
        self.assertTrue(w._dec21_tw_verified("bulletin",bulletin))
        self.assertFalse(w._dec21_tw_verified("outlook",outlook.replace("小幅供過於求","嚴重供不應求")))
        import datetime as dt,json
        now=dt.datetime(2026,12,23,tzinfo=w.KST)
        old={"seen":{"keep":{}},w.DEC21_EVIDENCE_KEY:{"omdia_id":w.DEC21_EVENTS["omdia_id"]}}
        bodies={w.DEC21_TW_ALTERNATIVES["prior"]:prior,w.DEC21_TW_ALTERNATIVES["outlook"]:outlook}
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old));w.STATUS_PATH.write_text("status\n")
                def read(url):
                    if url in bodies:return bodies[url]
                    raise TimeoutError()
                self.assertTrue(w._stage_dec21_evidence([],now,read))
                self.assertEqual(w.load_state(),old)
                staged=json.loads(w.PENDING_PATH.read_text())[w.DEC21_EVIDENCE_KEY]
                self.assertEqual(staged["trend_id_sources"],list(bodies))
                self.assertEqual(staged["omdia_id"],old[w.DEC21_EVIDENCE_KEY]["omdia_id"])
                self.assertNotIn("spot_id",staged)
                self.assertIn("번체판",w.ALERT_PATH.read_text())


class Dec29EvidenceTests(unittest.TestCase):
    PRICE=("29 December 2026 1Q27 conventional DRAM合約價格季增3-8%，整體NAND Flash價格季減3-8%，僅enterprise SSD可望持平前一季 "
           "遠端存取禁令 先進製程投片 server DRAM價格持續上漲 LPDDR4X LPDDR5X consumer DRAM價格將大致持平前一季 "
           "client SSD合約價將轉為下跌 eMMC/UFS wafer將成為跌幅最深 "+w.DEC29_PRICE_TABLE)
    NAND=("2 December 2026 NAND Flash 25.2% Samsung 28 billion SK hynix Solidigm 17.7 billion "
          "Kioxia 15 billion Micron 14.5 billion SanDisk 11 billion total 86.25 billion "+w.DEC29_NAND_SOURCES[0][1])
    ESSD=("7 December 2026 Enterprise SSD 48.2% Samsung 19.21 billion SK hynix Solidigm 13.47 billion "
          "Kioxia 6.6 billion Micron 11.6 billion SanDisk 4.8 billion total 55.69 billion "+w.DEC29_ESSD_SOURCES[0][1])
    def test_source_scope_and_signed_revision(self):
        self.assertTrue(w._dec29_check("price",self.PRICE,w.DEC29_PRICE_TABLE))
        self.assertFalse(w._dec29_check("price",self.PRICE.replace("價格季減3-8%","價格季增3-8%"),w.DEC29_PRICE_TABLE))
        self.assertFalse(w._dec29_check("price",self.PRICE.replace(w.DEC29_PRICE_TABLE,""),w.DEC29_PRICE_TABLE))
        self.assertTrue(w._dec29_check("nand",self.NAND,w.DEC29_NAND_SOURCES[0][1]))
        self.assertTrue(w._dec29_check("essd",self.ESSD,w.DEC29_ESSD_SOURCES[0][1]))
        self.assertFalse(w._dec29_check("essd",self.ESSD.replace("4.8 billion","6.0 billion"),w.DEC29_ESSD_SOURCES[0][1]))
    def test_pending_independent_and_no_duplicate(self):
        import datetime as dt,json
        now=dt.datetime(2026,12,29,tzinfo=w.KST)
        old={"seen":{"keep":{}},w.DEC21_EVIDENCE_KEY:{"omdia_id":"sent"},
             "nand_2027_reversal_samr":{"press_20261119_event_id":w.NAND_NOV19_PRESS_EVENT_ID,"contract_price_2027q1_qoq_pct":[-5,0]}}
        bodies={w.DEC29_PRICE_URL:self.PRICE,w.DEC29_NAND_SOURCES[0][0]:self.NAND,w.DEC29_ESSD_SOURCES[0][0]:self.ESSD}
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text(json.dumps(old));w.STATUS_PATH.write_text("status\n")
                self.assertTrue(w._stage_dec29_evidence(["RSS"],now,lambda u:bodies[u]))
                self.assertEqual(w.load_state(),old)
                staged=json.loads(w.PENDING_PATH.read_text())
                self.assertEqual(staged["seen"],old["seen"])
                self.assertEqual(staged[w.DEC21_EVIDENCE_KEY],old[w.DEC21_EVIDENCE_KEY])
                self.assertEqual(staged[w.DEC29_KEY]["mix_pct"]["샌디스크"],43.5)
                w.STATE_PATH.write_text(w.PENDING_PATH.read_text());w.ALERT_PATH.unlink()
                self.assertFalse(w._stage_dec29_evidence([],now,lambda u:bodies[u]))
    def test_lookup_failure_not_delivered(self):
        import datetime as dt,json
        now=dt.datetime(2026,12,29,tzinfo=w.KST)
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            with patch.object(w,"STATE_PATH",p/"state.json"),patch.object(w,"PENDING_PATH",p/"pending.json"),patch.object(w,"ALERT_PATH",p/"alert.txt"),patch.object(w,"STATUS_PATH",p/"status.md"):
                w.STATE_PATH.write_text("{}");w.STATUS_PATH.write_text("status\n")
                def fail(u):raise TimeoutError()
                self.assertFalse(w._stage_dec29_evidence([],now,fail))
                self.assertIn("검증 보류",w.STATUS_PATH.read_text())
                self.assertFalse(w.PENDING_PATH.exists())

if __name__ == "__main__":
    unittest.main()
