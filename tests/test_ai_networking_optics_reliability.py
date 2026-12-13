"""Offline regressions for real optics alert loss and policy-stage ambiguity."""
import importlib.util
import json
import pathlib
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("optics_reliability_watch", ROOT / "scripts/ai_networking_optics_watch.py")
watch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(watch)


class OpticsReliabilityTests(unittest.TestCase):

    def test_spil_cpo_known_plans_do_not_replay_and_real_changes_are_separate(self):
        old = "Nvidia targets 15x optics capacity expansion by 2027 to meet CPO demand"
        other = "SPIL and NVIDIA Expand Optical Engine Assembly Capacity for Co-Packaged Optics in Taiwan"
        nov = "Nvidia, SPIL target CPO volume shipments in 2027 - digitimes"
        self.assertEqual(watch.canonical_story_key("NVIDIA", old), watch.SPIL_CPO_BASELINE_KEY)
        self.assertEqual(watch.canonical_story_key("CPO Packaging & Test", other), watch.SPIL_CPO_BASELINE_KEY)
        self.assertEqual(watch.canonical_story_key("NVIDIA", nov), watch.SPIL_CPO_SHIPMENT_PLAN_KEY)
        self.assertEqual(watch.canonical_story_key("NVIDIA", "SPIL plans CPO optical-engine capacity 15x by mid 2027 and 2x by Q4 2028"), watch.SPIL_CPO_BASELINE_KEY)
        changed = "SPIL delays CPO optical-engine 15x capacity target to late 2027"
        actual = "SPIL achieves 15x CPO optical-engine assembly capacity in mid 2027"
        mass = "SPIL begins CPO optical engine volume production in 2027"
        shipped = "SPIL ships CPO optical engines in 2027"
        keys = [watch.spil_cpo_milestone(x)[2] for x in (changed, actual, mass, shipped)]
        self.assertEqual(len(set(keys)), 4)
        self.assertTrue(set(keys).isdisjoint(watch.SPIL_CPO_HISTORICAL_KEYS))
        self.assertIsNone(watch.spil_cpo_milestone("SPIL and NVIDIA triple advanced chip packaging capacity in Taiwan"))
        self.assertIsNone(watch.spil_cpo_milestone("NVIDIA stock price rallies on CPO and SPIL 15x capacity"))

    def test_spil_cpo_independent_health_and_verified_evidence(self):
        now = watch.dt.datetime(2026, 12, 13, 5, tzinfo=watch.dt.timezone.utc)
        title = "SPIL delays CPO optical-engine 15x capacity target to late 2027"
        direct_url = "https://www.spilglobal.com/NewsDetail/new"
        raw = f"<html><p>December 12, 2026</p><p>{title}.</p></html>"
        item = watch.spil_cpo_article_item(raw, direct_url, title, now)
        self.assertEqual(item["spil_evidence"], "official_body")
        self.assertEqual(len(watch.spil_cpo_pick_candidates([item], now)), 1)
        with self.assertRaises(ValueError):
            watch.spil_cpo_article_item(raw, "https://fake-spilglobal.com/NewsDetail/new", title, now)
        with self.assertRaises(ValueError):
            watch.spil_cpo_article_item(f"<p>{title}</p>", direct_url, title, now)
        self.assertIsNone(watch.spil_cpo_article_item(raw.replace("December 12", "October 21"), direct_url, title, now))
        row = dict(title=title, link="https://www.digitimes.com/news/a", source="DigiTimes", source_url="https://www.digitimes.com", published=now.isoformat())
        self.assertEqual(watch.spil_cpo_pick_candidates([row], now), [])
        same = dict(row, link="https://www.sdxcentral.com/news/b", source="SDxCentral", source_url="https://www.sdxcentral.com")
        self.assertEqual(watch.spil_cpo_pick_candidates([row, same], now), [])
        independent = dict(same, title="SPIL postpones CPO optical-engine capacity target of 15x to late 2027")
        picked = watch.spil_cpo_pick_candidates([row, independent], now)
        self.assertEqual(len(picked), 1)
        self.assertEqual(picked[0]["spil_evidence"], "trade_crosscheck")
        def fail(*args, **kwargs):
            raise OSError("fixture outage")
        items, errors, health = watch.spil_cpo_collect([], now, reader=fail, searcher=fail)
        self.assertEqual(items, [])
        self.assertEqual(health["status"], "unavailable")
        self.assertEqual(len(errors), 4)
        old_row = dict(row, title="Nvidia targets 15x optics capacity expansion by 2027 to meet CPO demand")
        self.assertEqual(watch.spil_cpo_pick_candidates([old_row], now), [])

    def test_spacex_official_role_ids_distinguish_satellite_and_datacenter(self):
        today = watch.dt.datetime(2026, 11, 26, 5, 45, tzinfo=watch.dt.timezone.utc)
        rows = [
            {"id":8827682002, "absolute_url":watch.SPACEX_JOB_BOARD+"8827682002",
             "title":"Manufacturing Engineer - Supplier Development, Optics & Optomechanical Systems (Starlink)",
             "content":"Starlink Space Lasers satellite free-space optical communication. Develop suppliers, manufacturing quality and production part approval process (PPAP)."},
            {"id":8563613002, "absolute_url":watch.SPACEX_JOB_BOARD+"8563613002",
             "title":"Sourcing Specialist, Mechanical & Optical Commodities (Starlink)",
             "content":"Starlink satellites optical commodities. Develop supply base, capacity planning, long-term agreements and qualification."},
            {"id":8949272002, "absolute_url":watch.SPACEX_JOB_BOARD+"8949272002",
             "title":"Sourcing Manager (Network Infrastructure)",
             "content":"Datacenter network hardware, optical transceivers, supplier capacity reservations, 800G, 1.6T, 3.2T, co-packaged optics, InP, GaAs, 224G SerDes."},
        ]
        body = json.dumps({"jobs":rows, "meta":{"total":len(rows)}}).encode()
        items, errors, status = watch.spacex_optical_jobs(fetcher=lambda *args, **kwargs: body, observed=today)
        self.assertEqual((len(items), errors, status), (3, [], "official_board_verified"))
        self.assertEqual({x["category"] for x in items}, {"스타링크 위성 광학 공급업체 개발", "스타링크 위성 광학 부품 조달", "SpaceX AI 데이터센터 네트워크 조달"})
        for item in items:
            self.assertTrue(watch.spacex_job_source_verified(item))
            self.assertEqual(watch.canonical_story_key(watch.SPACEX_OPTICS_COMPANY, item["title"]),
                             f"spacex|optical-job|{item['spacex_job_id']}")
            self.assertIn("미확정", item["stage"])
        self.assertEqual(items[0]["spacex_date_reference"], "2026-09-23")
        self.assertEqual(items[1]["spacex_date_reference"], "2026-07-16")
        self.assertIn("224G 고속 신호전송", items[2]["spacex_features"])
        self.assertIsNone(watch.spacex_job_item(dict(rows[0], absolute_url="https://example.com/jobs/8827682002"), observed=today))
        self.assertIsNone(watch.spacex_job_item(dict(rows[2], content="Non-optical network software hiring"), observed=today))
        self.assertIsNone(watch.spacex_job_item(dict(rows[0], title="General accounting specialist"), observed=today))
        self.assertFalse(watch.spacex_job_source_verified(dict(items[0], link=watch.SPACEX_JOB_BOARD+"8563613002")))

    def test_spacex_compact_presentation_preserves_every_job_and_feature_variant(self):
        today = watch.dt.datetime(2026, 11, 26, 6, 11, 52, tzinfo=watch.dt.timezone.utc)
        roles = [
            (8827682002, "Manufacturing Engineer - Supplier Development, Optics & Optomechanical Systems (Starlink)",
             "Starlink Space Lasers satellite free-space optical communication. Develop suppliers, manufacturing quality and production part approval process (PPAP)."),
            (8563613002, "Sourcing Specialist, Mechanical & Optical Commodities (Starlink)",
             "Starlink satellites optical commodities. Develop supply base, capacity planning, long-term agreements and qualification."),
        ]
        common_body = "Datacenter network hardware, optical transceivers, supplier capacity reservations, CPO, DSP and optical fiber."
        for job_id in (8949272002, 8950942002, 8952123002, 8949091002, 8957252002, 8957359002):
            body = common_body
            if job_id in (8949272002, 8957252002):
                body += " 800G, 1.6T, 3.2T, InP, GaAs, 224G SerDes."
            else:
                body += " long-term agreements."
            roles.append((job_id, "Sourcing Manager (Network Infrastructure)", body))
        items = [watch.spacex_job_item({"id": job_id, "absolute_url": watch.SPACEX_JOB_BOARD + str(job_id),
                                        "title": title, "content": body}, observed=today)
                 for job_id, title, body in roles]
        self.assertTrue(all(items))
        before = json.dumps(items, sort_keys=True, ensure_ascii=False)
        rendered = watch.render_spacex_job_sections(items)
        message = "\n".join(rendered)
        self.assertEqual(json.dumps(items, sort_keys=True, ensure_ascii=False), before)
        self.assertIn("공식 채용 8건 · 직무군 3개", message)
        self.assertEqual(message.count("계약·수주·개별 공급사·수량·수주금액 미확정"), 1)
        self.assertEqual(message.count("• 투자 의미:"), 3)
        self.assertEqual(message.count("• 역풍 확인:"), 3)
        self.assertEqual(message.count("• 최초 포착:"), 1)
        self.assertIn("원래 게시일은 미확인", message)
        self.assertIn("공개 흔적 2026-09-23", message)
        self.assertIn("공개 흔적 2026-07-16", message)
        self.assertIn("공개 흔적 2026-11-22", message)
        for item in items:
            self.assertEqual(message.count(f'>{item["spacex_job_id"]}</a>'), 1)
            self.assertIn(item["link"], message)
            for feature in item["spacex_features"]:
                self.assertIn(watch.html.escape(feature), message)
            if item.get("spacex_date_reference_url"):
                self.assertIn(watch.html.escape(item["spacex_date_reference_url"], quote=True), message)
        # Exact feature variants: the following ID line belongs only to the listed extra features.
        extra_index = next(i for i, line in enumerate(rendered) if "추가 직무·기술" in line and "224G" in line)
        self.assertIn("8949272002", rendered[extra_index + 1])
        self.assertIn("8957252002", rendered[extra_index + 1])
        self.assertNotIn("8950942002", rendered[extra_index + 1])
        self.assertIn("8950942002", message)
        self.assertLess(len(message.encode("utf-16-le")) // 2, 3500)
        mixed_times = [dict(items[0], spacex_observed_at="2026-11-26T15:11:52+09:00"),
                       dict(items[1], spacex_observed_at="2026-11-26T15:49:14+09:00")]
        mixed = "\n".join(watch.render_spacex_job_sections(mixed_times))
        for item in mixed_times:
            self.assertIn(item["spacex_observed_at"], mixed)
        with self.assertRaises(ValueError):
            watch.render_spacex_job_sections([dict(items[0], link="https://example.com")])
        self.assertEqual(watch.render_spacex_job_sections([]), [])

    def test_spacex_source_failure_is_not_empty_verified_board(self):
        def broken(*args, **kwargs):
            raise OSError("unavailable")
        items, errors, status = watch.spacex_optical_jobs(fetcher=broken, seen_ids=watch.SPACEX_REVIEW_IDS)
        self.assertEqual(items, [])
        self.assertEqual(status, "official_source_unavailable")
        self.assertTrue(errors)
        items, errors, status = watch.spacex_optical_jobs(fetcher=lambda *args, **kwargs: b'{"jobs":[],"meta":{"total":5}}', seen_ids=watch.SPACEX_REVIEW_IDS)
        self.assertEqual(status, "official_source_unavailable")
        self.assertTrue(errors)


    def test_avicena_round_and_evaluation_are_separate_events(self):
        a = "Avicena Raises $100 Million Series C to Accelerate Commercialization of microLED Optical Interconnects for AI Infrastructure"
        b = "Avicena raises $100M to commercialize microLED optical links"
        self.assertEqual(watch.avicena_milestone(a)[2], watch.AVICENA_SERIES_C_KEY)
        self.assertEqual(watch.avicena_milestone(b)[2], watch.AVICENA_SERIES_C_KEY)
        self.assertNotIn(watch.AVICENA_SERIES_C_KEY, watch.AVICENA_PRIOR_KEYS)
        self.assertEqual(watch.canonical_story_key("Samsung Electronics", a), watch.AVICENA_SERIES_C_KEY)
        self.assertTrue(watch.same_underlying_story({"company":"Avicena","title":a},
                                                    {"company":"Samsung Electronics","title":b}))
        for old in (
            "Avicena raises $25 million in Series A",
            "Avicena announces Series B funding round led by Tiger Global",
            "Avicena Ships World's First 1Tbps Evaluation Kits",
            "Avicena to Demonstrate World's First Connectorized microLED Optical Interconnect Evaluation Kit",
            "Avicena plans first commercial product launch in 2027 for LightBundle",
        ):
            self.assertIn(watch.avicena_milestone(old)[2], watch.AVICENA_PRIOR_KEYS, old)
        self.assertIsNone(watch.avicena_milestone("Unrelated microLED display maker raises $100M"))
        self.assertIsNone(watch.avicena_milestone("Avicena stock price rises on microLED"))
        self.assertIsNone(watch.avicena_milestone("Avicena seeks Series C funding"))
        self.assertEqual(watch.avicena_milestone("Avicena begins volume production of LightBundle optical interconnects")[0],
                         "아비세나 실제 양산·상용화")
        self.assertEqual(watch.avicena_milestone("Avicena signs new supply agreement for LightBundle with SK hynix")[0],
                         "아비세나 고객·공급계약")
        self.assertEqual(watch.avicena_milestone("Avicena LightBundle customer qualification completed at Samsung")[0],
                         "아비세나 고객 검증·샘플")

    def test_avicena_direct_verified_and_unavailable_sources(self):
        issuer = b"Avicena Series C LightBundle $100 million InterVest SK hynix Ventures Samsung Catalyst Fund AMD Ventures November 24, 2026"
        investor = "Avicena InterVest SK hynix Ventures Samsung Catalyst Fund シリーズC 2026/11/25".encode()
        def valid_fetch(url, timeout=12):
            return {watch.AVICENA_RELEASE_URL: issuer, watch.AVICENA_INVESTOR_URL: investor}[url]
        today = watch.dt.date(2026, 11, 25)
        item, errors = watch.avicena_series_c_backfill(fetcher=valid_fetch, on_date=today)
        self.assertTrue(item["avicena_direct_verified"])
        self.assertEqual(errors, [])
        self.assertTrue(watch.avicena_source_verified(item, [item]))
        self.assertFalse(watch.avicena_source_verified(dict(item, link="https://fake.example"), []))
        def blocked(url, timeout=12):
            raise OSError("source unavailable")
        none, failures = watch.avicena_series_c_backfill(fetcher=blocked, on_date=today)
        self.assertIsNone(none)
        self.assertTrue(failures)
        self.assertEqual(watch.avicena_series_c_backfill(fetcher=blocked, on_date=watch.dt.date(2026, 12, 9)), (None, []))

    def test_avicena_index_requires_primary_and_distinct_news_for_known_round(self):
        a = {"company":"Avicena", "title":watch.AVICENA_SERIES_C_TITLE, "source":"Avicena",
             "source_url":"https://avicena.tech", "link":"https://avicena.tech/a"}
        b = dict(a, source="VentureBurn", source_url="https://ventureburn.com", link="https://ventureburn.com/a")
        wire = dict(a, source="Business Wire", source_url="https://businesswire.com", link="https://businesswire.com/a")
        self.assertFalse(watch.avicena_source_verified(a, [a, wire]))
        self.assertTrue(watch.avicena_source_verified(a, [a, b]))
        self.assertFalse(watch.avicena_source_verified(dict(a, source_url="https://avicena.tech.fake.example"), [b]))
        self.assertFalse(watch.avicena_source_verified(b, [b]))


    def test_huang_exit_cpo_raises_questions_is_not_new_investment(self):
        headline = (
            "[News] Huang’s Exit Raises Questions Over NVIDIA’s CPO Roadmap "
            "and Supply Chain; TSMC Ties Expected to Hold - TrendForce"
        )
        self.assertTrue(watch.nvidia_cpo_leadership_outlook_only(headline))
        self.assertEqual(
            watch.canonical_story_key("NVIDIA", headline),
            watch.NVIDIA_HUANG_CPO_OUTLOOK_KEY,
        )
        self.assertEqual(
            watch.canonical_story_key("CPO Packaging & Test", headline),
            watch.NVIDIA_HUANG_CPO_OUTLOOK_KEY,
        )
        self.assertNotEqual(watch.stage_for(headline), "투자·개발자금")
        self.assertEqual(
            watch.category_for(headline, "NVIDIA"),
            "CPO 경영진 교체·공급망 영향 전망",
        )
        self.assertFalse(
            any(watch.re.search(p, headline, watch.re.I) for p in watch.ACTION_PATTERNS),
            "Raises questions cannot masquerade as a financing or new commercial event",
        )

    def test_stale_cpo_opinion_blocked_but_actual_deals_remain_eligible(self):
        now = watch.dt.datetime(2026, 11, 22, 11, 47, tzinfo=watch.dt.timezone.utc)
        published = watch.dt.datetime(2026, 11, 16, 8, 25, tzinfo=watch.dt.timezone.utc)
        stale = "NVIDIA CPO roadmap raises questions over TSMC ties and supply chain"
        self.assertTrue(watch.stale_nvidia_cpo_commentary("NVIDIA", stale, published, now))
        self.assertTrue(watch.stale_nvidia_cpo_commentary(
            "CPO Packaging & Test", stale, published, now))
        self.assertFalse(watch.stale_nvidia_cpo_commentary(
            "NVIDIA", stale, now - watch.dt.timedelta(hours=4), now))
        actual = "NVIDIA signs new CPO supply contract with TSMC amid questions over executive exit"
        self.assertFalse(watch.stale_nvidia_cpo_commentary("NVIDIA", actual, published, now))
        self.assertFalse(watch.nvidia_cpo_leadership_outlook_only(actual))
        self.assertFalse(watch.stale_nvidia_cpo_commentary(
            "Fabrinet", stale, published, now))

    def test_real_optical_funding_remains_detected(self):
        funding = "Ayar Labs raises $650 million in series B funding for optical compute"
        self.assertEqual(watch.stage_for(funding), "투자·개발자금")
        self.assertTrue(any(watch.re.search(p, funding, watch.re.I)
                            for p in watch.ACTION_PATTERNS))

    def test_lambda_blackwell_reprint_keeps_original_event_identity(self):
        official = "Lambda Boosts AI Factory Resiliency and Efficiency With NVIDIA Photonics - NVIDIA Blog"
        reprint = "Lambda Touts First CPO Deployment of Blackwell GPUs - HPCwire"
        expected = "sc26|lambda|cpo|first-deployment-2026-11-16"
        self.assertEqual(watch.canonical_story_key(watch.SC26_NVIDIA, official), expected)
        self.assertEqual(watch.canonical_story_key("NVIDIA", reprint), expected)
        self.assertEqual(watch.canonical_story_key(watch.SC26_NVIDIA, reprint), expected)

    def test_explicit_event_identity_merges_reprints_across_query_scopes(self):
        official = {"company": watch.SC26_NVIDIA,
                    "title": "Lambda Boosts AI Factory Resiliency and Efficiency With NVIDIA Photonics"}
        reprint = {"company": "NVIDIA", "title": "Lambda Touts First CPO Deployment of Blackwell GPUs"}
        self.assertTrue(watch.same_underlying_story(official, reprint))
        self.assertTrue(watch.same_underlying_story(reprint, official))

    def test_lambda_new_cluster_and_contract_are_not_first_deployment_reprints(self):
        original = {"company": watch.SC26_NVIDIA,
                    "title": "Lambda Boosts AI Factory Resiliency and Efficiency With NVIDIA Photonics"}
        for title in ("Lambda expands its cluster with Blackwell CPO to 20,000 GPUs",
                      "Lambda signs new contract for NVIDIA CPO Blackwell GPUs"):
            item = {"company": "NVIDIA", "title": title}
            with self.subTest(title=title):
                self.assertIn("|expansion|", watch.canonical_story_key("NVIDIA", title))
                self.assertFalse(watch.same_underlying_story(original, item))

    def test_unrelated_lambda_or_cross_company_text_is_not_globally_deduplicated(self):
        title = "Lambda Touts First CPO Deployment for New Cloud Infrastructure"
        self.assertIsNone(watch.sc26_milestone(watch.SC26_NVIDIA, title))
        a = {"company": "AlphaOptics", "title": "New 1.6T optical module starts volume production"}
        b = {"company": "BetaOptics", "title": a["title"]}
        self.assertFalse(watch.same_underlying_story(a, b))

    def test_finalizing_is_pending_and_cannot_consume_final_event(self):
        draft = "FCC is finalizing a ban on Chinese optical transceivers"
        final = "FCC finalizes a ban on Chinese optical transceivers"
        self.assertNotEqual(watch.canonical_story_key("US Optical Policy", draft),
                            watch.canonical_story_key("US Optical Policy", final))
        self.assertNotEqual(watch.stage_for(draft), watch.stage_for(final))

    def test_conditional_effective_does_not_consume_implementation(self):
        pending = "FCC optical transceiver ban could take effect after a final rule is adopted"
        effective = "FCC optical transceiver ban takes effect"
        self.assertNotEqual(watch.canonical_story_key("US Optical Policy", pending),
                            watch.canonical_story_key("US Optical Policy", effective))
        self.assertNotEqual(watch.stage_for(pending), watch.stage_for(effective))

    def test_silent_update_preserves_verified_receipt_without_inventing_one(self):
        prior = {"telegram_chat_identity_verified": True, "telegram_message_ids": [394]}
        self.assertIs(watch.preserve_delivery_metadata(prior, {})["telegram_chat_identity_verified"], True)
        self.assertNotIn("telegram_chat_identity_verified", watch.preserve_delivery_metadata({}, {}))

    def test_ninth_event_survives_eight_alert_limit_and_is_reported_next_run(self):
        companies = {name: {"ticker": name, "query": name} for name in (
            "AlphaOptics", "BetaOptics", "GammaOptics", "DeltaOptics", "EpsilonOptics",
            "ZetaOptics", "EtaOptics", "ThetaOptics", "IotaOptics")}
        rows = {name: [{"title": f"{name} starts 1.6T optical transceiver volume production for AI data centers",
                        "source": "Reuters", "source_url": "https://www.reuters.com",
                        "link": f"https://www.reuters.com/technology/{name.lower()}",
                        "published": watch.NOW.isoformat()}] for name in companies}
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            (root / "data").mkdir()
            state_path = root / "data/state.json"
            pending_path = root / "out/pending.json"
            state = {"initialized": True, "dedupe_version": 3,
                     "aaoi_power_prior_alert_correction_done": True,
                     "seen_story_keys": ["taihan|2026-09-second-shipment"]}
            state_path.write_text(json.dumps(state))
            with mock.patch.multiple(watch, ROOT=root, STATE_PATH=state_path,
                    PENDING_PATH=pending_path, ALERT_PATH=root / "out/alert.html",
                    STATUS_PATH=root / "out/status.md", COMPANIES=companies), \
                 mock.patch.object(watch, "networking_supplier_regression_checks"), \
                 mock.patch.object(watch, "new_optical_infra_regression_checks"), \
                 mock.patch.object(watch, "query_google_news", side_effect=lambda q, **kw: [dict(x) for x in rows[q]]), \
                 mock.patch.object(watch, "translate_to_korean", side_effect=lambda title: "검증용 제목 " + title), \
                 mock.patch.dict("os.environ", {"GITHUB_EVENT_NAME": "schedule"}):
                watch.main()
                pending = json.loads(pending_path.read_text())
                first_alert = (root / "out/alert.html").read_text()
                self.assertIn("신규 변화: <b>8건</b>", first_alert)
                item_keys = {watch.event_key(name, rows[name][0]["title"], "Reuters") for name in companies}
                self.assertEqual(len(item_keys & set(pending["seen_keys"])), 8,
                                 "An untransmitted ninth event was prematurely consumed")
                # This emulates a confirmed successful delivery committing the pending state.
                state_path.write_text(json.dumps(pending))
                watch.main()
                second_alert = (root / "out/alert.html").read_text()
                self.assertIn("신규 변화: <b>1건</b>", second_alert)
                pending2 = json.loads(pending_path.read_text())
                self.assertEqual(len(item_keys & set(pending2["seen_keys"])), 9)
                # Rendering must finish before any consumable pending state exists.
                state_path.write_text(json.dumps(state))
                with mock.patch.object(watch, "_self_test_korean_optics_alerts"), \
                     mock.patch.object(watch, "meaning_for", side_effect=RuntimeError("render failed")):
                    with self.assertRaisesRegex(RuntimeError, "render failed"):
                        watch.main()
                self.assertFalse(pending_path.exists())
                for baseline_state in ({**state, "initialized": False},
                                       {**state, "dedupe_version": 1}):
                    state_path.write_text(json.dumps(baseline_state))
                    watch.main()
                    self.assertFalse((root / "out/alert.html").exists())
                    baseline_pending = json.loads(pending_path.read_text())
                    self.assertEqual(len(item_keys & set(baseline_pending["seen_keys"])), 9)



    def test_translation_outage_keeps_other_verified_titles_eligible(self):
        items = [
            {"key":"first","company":"Coherent","title":"Coherent announces new factory"},
            {"key":"second","company":"Broadcom","title":"[News] Broadcom Lifts FY2027 AI Revenue Outlook to $125B, Eyes 5+ XPUs for Four Customers in FY2028 - TrendForce"},
            {"key":"third","company":"Other","title":"Another English headline"},
            {"key":"fourth","company":"Other","title":"광통신 출하량 신규 발표"},
        ]
        with mock.patch.object(watch, "translate_to_korean", side_effect=RuntimeError("HTTP Error 429")) as tr:
            ready, held = watch.prepare_alert_items(items)
        self.assertEqual([x["key"] for x in ready], ["second","fourth"])
        self.assertEqual([x[0] for x in held], ["first","third"])
        self.assertEqual(tr.call_count, 1)
        self.assertIn("1,250억달러", ready[0]["verified_public_title"])

    def test_yole_forecast_scope_and_staged_dedupe(self):
        body = ("Yole Group: Same-year demand will fill 18% of silicon photonics foundry capacity in 2026, "
                "51% in 2027, and by 2031 it will reach 124% of today's capacity. "
                "Foundry capacity must grow about 1.5x. InP lasers, 3D bonding and fiber-array assembly.")
        self.assertTrue(watch.yole_capacity_verified(body))
        self.assertFalse(watch.yole_capacity_verified(body.replace("today's capacity","2031 capacity")))
        self.assertFalse(watch.yole_capacity_verified(body.replace("124%","142%")))
        state = {"initialized":True,"seen_story_keys":["old"],"last_successful_delivery_kst":"old"}
        def reader(url):
            if url == watch.YOLE_PRIMARY:
                raise TimeoutError()
            return body
        report, errors, result = watch.yole_capacity_report(state, reader)
        self.assertEqual(result, "verified_report_pending")
        self.assertEqual(len(errors), 1)
        payload, staged = report
        self.assertIn("124%", payload)
        self.assertIn("발행사 원문 미확인", payload)
        self.assertIn("현재 생산능력", payload)
        self.assertIn("█", payload)
        self.assertEqual(state["seen_story_keys"], ["old"])
        self.assertEqual(staged["seen_story_keys"], [watch.YOLE_CAPACITY_KEY,"old"])
        self.assertEqual(staged["last_successful_delivery_kst"], "old")
        self.assertIsNone(watch.yole_capacity_report(staged, reader)[0])
        self.assertIsNone(watch.yole_capacity_report(state, lambda u: "Access denied")[0])
        self.assertFalse(watch.yole_known_release_title("Yole revises silicon photonics moves closer to the chip forecast"))

    def test_apple_november_siph_hiring_and_market_reprint_are_one_event(self):
        company = watch.APPLE_SIPH_COMPANY
        hiring = "Apple recruits silicon photonics engineers for data center SoC (official roles 200684866, 200695336) Nov 2026"
        article = "Apple joins Samsung, SK hynix in $39 bn optical chip race"
        self.assertEqual(
            watch.canonical_story_key(company, hiring),
            watch.APPLE_SIPH_HIRING_KEY,
        )
        self.assertEqual(
            watch.canonical_story_key(company, article),
            watch.APPLE_SIPH_HIRING_KEY,
        )
        self.assertTrue(watch.same_underlying_story(
            {"company": company, "title": hiring},
            {"company": company, "title": article},
        ))
        self.assertIn("양산 전", watch.apple_siph_milestone(article)[1])
        self.assertIsNone(watch.apple_siph_milestone(
            "Apple stock rallies on a $39 billion optical chip market forecast"
        ))
        self.assertIsNone(watch.apple_siph_milestone(
            "Apple iPhone Duo hinge camera module production update"
        ))

    def test_apple_contract_is_not_conflated_with_official_hiring(self):
        company = watch.APPLE_SIPH_COMPANY
        contract = "Apple signs data center silicon photonics optical chip supply agreement"
        hiring = "Apple hiring silicon photonics engineers in Nov 2026"
        self.assertNotEqual(
            watch.apple_siph_milestone(contract)[0],
            watch.apple_siph_milestone(hiring)[0],
        )
        self.assertFalse(watch.same_underlying_story(
            {"company": company, "title": contract, "category": watch.apple_siph_milestone(contract)[0]},
            {"company": company, "title": hiring, "category": watch.apple_siph_milestone(hiring)[0]},
        ))

    def test_apple_official_job_role_identity_is_required(self):
        urls = watch.APPLE_SIPH_ROLE_SOURCES
        def valid_fetch(url, timeout=12):
            role = next(role_id for role_id, _, u in urls if u == url)
            return f"<html>Role Number: {role} Silicon Photonics Data Center SoC optical packaging</html>".encode()
        item, problems = watch.apple_siph_hiring_item(fetcher=valid_fetch, on_date=watch.dt.date(2026, 11, 20))
        self.assertEqual(item["verified_role_ids"], ["200684866", "200695336"])
        self.assertEqual(item["source"], "Apple Jobs")
        self.assertEqual(problems, [])
        self.assertTrue(watch.apple_siph_source_verified(item, [item]))
        self.assertEqual(watch.canonical_story_key(item["company"], item["title"]), watch.APPLE_SIPH_HIRING_KEY)
        self.assertIsNone(watch.apple_siph_hiring_item(
            fetcher=valid_fetch, on_date=watch.dt.date(2026, 12, 1))[0])
        invalid, failures = watch.apple_siph_hiring_item(
            fetcher=lambda url, timeout=12: b"Silicon Photonics anonymous job, missing role",
            on_date=watch.dt.date(2026, 11, 20),
        )
        self.assertIsNone(invalid)
        self.assertEqual(len(failures), 2)

    def test_apple_media_scope_cannot_bootstrap_future_contract(self):
        company = watch.APPLE_SIPH_COMPANY
        old = "Apple joins Samsung, SK hynix in $39 bn optical chip race"
        valid_news = {
            "company": company, "title": old, "source": "Pulse",
            "source_url": "https://pulse.mk.co.kr", "link": "https://pulse.mk.co.kr/news/all/12214394"
        }
        self.assertTrue(watch.apple_siph_source_verified(valid_news, [valid_news]))
        untrusted = {**valid_news, "source_url": "https://stock-blog.example"}
        self.assertFalse(watch.apple_siph_source_verified(untrusted, [untrusted]))
        contract = {
            "company": company, "title": "Apple signs data center silicon photonics chip supply agreement",
            "category": "애플 광연결 고객·공급계약", "source": "Reuters",
            "source_url": "https://www.reuters.com", "link": "https://reuters.com/a"
        }
        self.assertFalse(watch.apple_siph_source_verified(contract, [contract]))
        independent = {**contract, "source": "Bloomberg",
                       "source_url": "https://www.bloomberg.com",
                       "title": "Apple signs new agreement to supply silicon photonics chips for data center",
                       "link": "https://bloomberg.com/b"}
        self.assertTrue(watch.apple_siph_source_verified(contract, [contract, independent]))
        self.assertFalse(watch.apple_siph_source_verified(
            {**valid_news, "official_apple_job_verified": True,
             "source": "Apple Jobs", "source_url": "https://jobs.apple.com",
             "link": "https://malicious.example/job"},
            [],
        ))


if __name__ == "__main__":
    unittest.main()
