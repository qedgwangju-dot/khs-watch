import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import ai_component_leadtime_watch as w
import agentic_cpu_watch as cpuw


class LeadTimeParserTests(unittest.TestCase):
    def test_balanced_benchmark_is_not_supply_status(self):
        text = (
            "DRAM current lead time 20 weeks against a balanced lead time of 8 weeks. "
            "ABF current lead time 48-56 weeks against a balanced 12 weeks. "
            "MLCC current lead time 32 weeks against a balanced 12 weeks."
        )
        rows = w.extract_components(text)
        self.assertEqual(rows["DRAM"].get("current"), "20")
        self.assertEqual(rows["DRAM"].get("balanced"), "8")
        self.assertNotIn("status", rows["DRAM"])
        self.assertNotIn("status", rows["ABF"])
        self.assertNotIn("status", rows["MLCC"])

    def test_explicit_status_groups_are_parsed(self):
        text = (
            "균형 상태인 품목은 GPU뿐이다. "
            "DRAM·HDD·ABF는 심각한 공급 부족, "
            "NAND eSSD·MLCC는 공급 제약 상태다."
        )
        rows = w.extract_components(text)
        self.assertEqual(rows["GPU"]["status"], "Balanced")
        self.assertEqual(rows["DRAM"]["status"], "Very Tight")
        self.assertEqual(rows["HDD"]["status"], "Very Tight")
        self.assertEqual(rows["ABF"]["status"], "Very Tight")
        self.assertEqual(rows["NAND(eSSD)"]["status"], "Tight")
        self.assertEqual(rows["MLCC"]["status"], "Tight")

    def test_weekly_002_bad_statuses_are_repaired(self):
        bad = {
            "source": "https://insights.trendforce.com/p/weekly-radar-002",
            "components": {
                "GPU": {"status": "Balanced", "current": "30-40", "balanced": "30-40"},
                "DRAM": {"status": "Balanced", "current": "20", "balanced": "8"},
                "NAND(eSSD)": {"status": "Very Tight", "current": "16", "balanced": "8"},
                "HDD": {"status": "Very Tight", "current": "50", "balanced": "16"},
                "ABF": {"status": "Balanced", "current": "48-56", "balanced": "12"},
                "MLCC": {"status": "Balanced", "current": "32", "balanced": "12"},
            },
        }
        fixed, changed = w.repair_weekly_002_state(bad)
        self.assertEqual(set(changed), {"DRAM", "NAND(eSSD)", "ABF", "MLCC"})
        self.assertEqual(fixed["components"]["DRAM"]["status"], "Very Tight")
        self.assertEqual(fixed["components"]["NAND(eSSD)"]["status"], "Tight")
        self.assertEqual(fixed["components"]["ABF"]["status"], "Very Tight")
        self.assertEqual(fixed["components"]["MLCC"]["status"], "Tight")

    def test_weekly_004_exact_table_lock_matches_user_provided_trendforce_screenshot(self):
        lock = w.WEEKLY_004_LOCK
        self.assertEqual(lock["as_of"], "2026-10-05")
        self.assertEqual(len(lock["components"]), 7)
        expected = {
            "CPU": ("Tight", "25-30", "16-20"),
            "GPU": ("Balanced", "30-40", "30-40"),
            "DRAM": ("Very Tight", "20", "8"),
            "NAND(eSSD)": ("Tight", "16", "8"),
            "HDD": ("Very Tight", "50", "16"),
            "ABF": ("Very Tight", "48-56", "12"),
            "MLCC": ("Tight", "35", "12"),
        }
        for name, triple in expected.items():
            self.assertEqual(w.canonical_component(lock["components"][name]), triple)

    def test_weekly_004_repair_corrects_dram_status_and_mlcc_stale_value(self):
        stale = {
            "as_of": "2026-10-05",
            "source": "https://insights.trendforce.com/p/weekly-radar-004",
            "components": {
                **w.WEEKLY_004_LOCK["components"],
                "DRAM": {"status": "Tight", "current": "20", "balanced": "8"},
                "MLCC": {"status": "Tight", "current": "32", "balanced": "12"},
            },
            "signals": {"MLCC": "old"},
        }
        fixed, component_changes, signal_changes = w.repair_weekly_004_state(stale)
        self.assertEqual(set(component_changes), {"DRAM", "MLCC"})
        self.assertEqual(fixed["components"]["DRAM"]["status"], "Very Tight")
        self.assertEqual(fixed["components"]["MLCC"]["current"], "35")
        self.assertIn("GPU", signal_changes)
        self.assertIn("MLCC", signal_changes)
        alert = w.build_weekly_004_correction_alert(
            stale["components"], fixed["components"], component_changes, signal_changes
        )
        self.assertIn("DRAM 상태 정정", alert)
        self.assertIn("MLCC 최신값", alert)
        self.assertIn("32주 → 35주", alert)
        self.assertIn("7개 품목", alert)

    def test_weekly_004_rows_parse_when_table_text_is_available(self):
        text = (
            "CPU Tight 25-30W 16-20W "
            "GPU Balanced 30-40W 30-40W "
            "DRAM Very Tight 20W 8W "
            "NAND Tight 16W 8W "
            "HDD Very Tight 50W 16W "
            "ABF Very Tight 48-56W 12W "
            "MLCC Tight 35W 12W"
        )
        rows = w.extract_components(text)
        self.assertEqual(rows["DRAM"]["status"], "Very Tight")
        self.assertEqual(rows["MLCC"]["current"], "35")
        self.assertEqual(rows["CPU"]["balanced"], "16-20")


    def test_cross_storage_parser_keeps_trendforce_scope_and_does_not_invent_controller_shortage(self):
        text = (
            "DRAM remains Very Tight at 20 weeks versus an 8-week balanced level, "
            "while shortages are limiting some NAND suppliers’ ability to support enterprise SSD solutions. "
            "HDD remains at 50 weeks, with relief unlikely before late 2027."
        )
        signals = w.extract_signals(text, "https://insights.trendforce.com/p/weekly-radar-005")
        self.assertEqual(
            signals["NAND(eSSD)"],
            "DRAM 공급 부족 → 일부 NAND 공급사의 기업용 SSD 솔루션 지원 능력 제약",
        )
        self.assertEqual(signals["HDD"], "HDD 50주 병목 → 공급 완화는 빨라도 2027년 말")
        self.assertNotIn("컨트롤러", signals["NAND(eSSD)"])

    def test_nand_controller_constraint_requires_explicit_same_sentence_causality(self):
        generic = (
            "DRAM shortage is constraining some NAND suppliers' ability to support enterprise SSD solutions. "
            "NAND controller demand remains healthy."
        )
        explicit = (
            "The DRAM shortage is directly constraining enterprise SSD controller shipments at some NAND suppliers."
        )
        self.assertFalse(w.extract_nand_controller_direct_constraint(generic))
        self.assertTrue(w.extract_nand_controller_direct_constraint(explicit))


    def test_memory_storage_chain_requires_direct_dram_to_essd_causality(self):
        components = w.WEEKLY_004_LOCK["components"]
        signals = w.WEEKLY_004_LOCK["signals"]
        chain = w.memory_storage_chain_state(components, signals)
        self.assertTrue(chain["active"])
        self.assertEqual(chain["dram_lead_ratio"], 2.5)
        self.assertEqual(chain["nand_essd_lead_ratio"], 2.0)
        self.assertEqual(chain["hdd_lead_ratio"], 3.125)
        self.assertTrue(chain["dram_to_enterprise_ssd_constraint_confirmed"])
        self.assertTrue(chain["hdd_relief_late_2027_or_later"])
        self.assertEqual(chain["version"], 3)
        self.assertTrue(chain["hdd_relief_is_market_normalization_outlook"])
        self.assertTrue(chain["toshiba_expanded_nearline_line_first_shipment_confirmed"])
        self.assertTrue(chain["toshiba_fy2027_capacity_nearly_double_target"])
        self.assertTrue(chain["nand_general_supply_easing_2h27_expected"])
        self.assertTrue(chain["enterprise_storage_primary_growth_engine"])
        self.assertTrue(chain["nand_essd_divergence_guard_enabled"])
        self.assertTrue(chain["nand_controller_direct_constraint_detection_enabled"])
        self.assertFalse(chain["nand_controller_direct_constraint_confirmed"])

    def test_weekly_004_hdd_signal_separates_toshiba_first_shipment_from_market_relief(self):
        signal = w.WEEKLY_004_LOCK["signals"]["HDD"]
        self.assertIn("HDD 50주", signal)
        self.assertIn("시장 완화가 빨라도 2027년 말", signal)
        self.assertIn("10/2 증설 nearline HDD 라인 첫 출하", signal)
        self.assertNotIn("가동까지 12~24개월이 필요", signal)


    def test_memory_storage_chain_alert_has_accuracy_boundary(self):
        components = w.WEEKLY_004_LOCK["components"]
        chain = w.memory_storage_chain_state(components, w.WEEKLY_004_LOCK["signals"])
        alert = w.build_memory_storage_chain_alert(
            chain,
            components,
            "https://insights.trendforce.com/p/weekly-radar-004",
        )
        self.assertIn("DRAM→기업용 SSD→HDD", alert)
        self.assertIn("DRAM", alert)
        self.assertIn("기업용 SSD", alert)
        self.assertIn("HDD", alert)
        self.assertIn("NAND 컨트롤러 출하가 DRAM 때문에 직접 제한된다는 주장은", alert)
        self.assertIn("10/2 Laguna 증설 nearline HDD 라인 첫 출하 완료", alert)
        self.assertIn("시장 전체 리드타임 정상화 전망", alert)
        self.assertIn("2H27부터 완화 가능성", alert)
        self.assertIn("기업용 SSD 병목을 전체 NAND", alert)
        self.assertIn("TrendForce 2027 NAND 수급 전망", alert)
        self.assertIn("20주", alert)
        self.assertIn("50주", alert)


    def test_official_source_always_outranks_secondary_recap(self):
        official = w.source_score(
            "https://insights.trendforce.com/p/weekly-radar-003",
            {"HDD": {"current": "50"}},
            "Weekly Radar",
        )
        secondary = w.source_score(
            "https://example.com/repost",
            {name: {"current": "1"} for name in w.ALIASES},
            "TrendForce Weekly Radar",
        )
        self.assertGreater(official, secondary)


    def test_cpu_lead_time_is_parsed_as_seventh_component(self):
        text = (
            "CPU current lead time 25-30 weeks against a balanced lead time of 16-20 weeks. "
            "CPU is Tight while GPU is Balanced."
        )
        rows = w.extract_components(text)
        self.assertEqual(rows["CPU"].get("current"), "25-30")
        self.assertEqual(rows["CPU"].get("balanced"), "16-20")
        self.assertEqual(rows["CPU"].get("status"), "Tight")

    def test_ubs_cross_stack_project_baseline_matches_attached_chart(self):
        base = w.UBS_PROJECT_LEADTIME_BASELINE
        self.assertFalse(base["directly_comparable_to_component_delivery_lead_time"])
        expected = {
            "Foundry": (36, 48),
            "Semicap equipment": (12, 24),
            "Adv. packaging / substrates": (12, 18),
            "Storage systems": (12, 24),
            "GPUs / AI accelerators": (6, 12),
            "Memory (HBM / DRAM)": (6, 12),
            "Optical transceivers / networking": (3, 9),
            "CPUs": (3, 6),
            "Servers": (1, 2),
        }
        for segment, (low, high) in expected.items():
            self.assertEqual(base["segments"][segment]["min_months"], low)
            self.assertEqual(base["segments"][segment]["max_months"], high)


    def test_newer_official_weekly_radar_beats_older_fuller_issue(self):
        older = {
            "direct_url": "https://insights.trendforce.com/p/weekly-radar-002",
            "published_at_kst": "2026-09-21T09:00:00+09:00",
            "score": 1100,
            "full_text": "TrendForce Weekly Radar",
        }
        newer = {
            "direct_url": "https://insights.trendforce.com/p/weekly-radar-003",
            "published_at_kst": "2026-09-28T09:00:00+09:00",
            "score": 1040,
            "full_text": "TrendForce Weekly Radar",
        }
        self.assertGreater(w.candidate_sort_key(newer), w.candidate_sort_key(older))



class Weekly006ScreenshotRegressionTests(unittest.TestCase):
    """TrendForce Oct 19 image and preserved Oct 12 state: no genuine easing."""

    def test_weekly_006_all_seven_rows_exactly_match_user_screenshot(self):
        issue = w.WEEKLY_006_LOCK
        self.assertEqual(issue["as_of"], "2026-10-19")
        self.assertEqual(issue["source"], "https://insights.trendforce.com/p/weekly-radar-006")
        self.assertEqual(len(issue["components"]), 7)
        expected = {
            "CPU": ("Tight", "25-30", "16-20"),
            "GPU": ("Balanced", "30-40", "30-40"),
            "DRAM": ("Very Tight", "20", "8"),
            "NAND(eSSD)": ("Tight", "16", "8"),
            "HDD": ("Very Tight", "50", "16"),
            "ABF": ("Very Tight", "48-56", "12"),
            "MLCC": ("Tight", "35", "12"),
        }
        for name, vals in expected.items():
            with self.subTest(name=name):
                self.assertEqual(w.canonical_component(issue["components"][name]), vals)

    def test_weekly_005_checkpoint_to_006_shows_zero_worsening_and_zero_easing(self):
        old, new = w.WEEKLY_005_ARCHIVED_COMPONENTS, w.WEEKLY_006_LOCK["components"]
        self.assertEqual(w.changed_components(old, new), [])
        self.assertEqual(w.supply_direction(old, new), ("→ 변화 제한", 0, 0))
        self.assertEqual(w.supply_direction_details(old, new), {
            "worse": [], "better": [], "uncertain": [],
        })

    def test_weekly_006_repair_changes_only_its_wrong_hdd_status(self):
        from copy import deepcopy
        previous = {
            "source": w.WEEKLY_006_LOCK["source"], "as_of": "2026-10-19",
            "components": deepcopy(w.WEEKLY_006_LOCK["components"]),
        }
        previous["components"]["HDD"]["status"] = "Tight"
        fixed, changes = w.repair_weekly_006_state(previous)
        self.assertEqual(changes, ["HDD"])
        self.assertEqual(fixed["components"]["HDD"]["status"], "Very Tight")
        self.assertEqual(fixed["components"]["HDD"]["current"], "50")
        self.assertEqual(w.repair_weekly_006_state(fixed)[1], [])
        self.assertEqual(fixed["image_verified_issue"], "weekly-radar-006")
        self.assertIn("2028년", fixed["signals"]["HDD"])
        correction = w.build_weekly_006_correction_alert(
            previous["components"], fixed["components"], changes,
        )
        self.assertIn("기존 알림의 ‘완화 1개’", correction)
        self.assertIn("완화 0개 (없음)", correction)
        self.assertIn("HDD", correction)
        self.assertIn("50주", correction)
        self.assertIn("완화 아님", correction)
        self.assertIn("2028년 장기계약", correction)
        self.assertIn("MLCC 35주/12주", correction)

    def test_weekly_006_outlook_extends_into_2028_without_claiming_shorter_hdd_lead(self):
        issue = w.WEEKLY_006_LOCK["components"]
        official = w.extract_signals(
            "HDD supply is tight into 2028 with 50-week lead times.",
            w.WEEKLY_006_LOCK["source"],
        )
        self.assertIn("2028년", official["HDD"])
        chain = w.memory_storage_chain_state(
            issue, {
                "NAND(eSSD)": "DRAM 부족이 일부 NAND 업체의 기업용 SSD 지원 능력까지 제약",
                "HDD": official["HDD"],
            }
        )
        self.assertTrue(chain["hdd_relief_late_2027_or_later"])
        self.assertTrue(chain["active"])
        self.assertEqual(issue["HDD"]["current"], "50")

    def test_weekly_006_repair_does_not_modify_007_or_old_vintages(self):
        from copy import deepcopy
        data = {
            "source": "https://insights.trendforce.com/p/weekly-radar-007",
            "components": deepcopy(w.WEEKLY_006_LOCK["components"]),
        }
        data["components"]["HDD"] = {"status": "Tight", "current": "44", "balanced": "16"}
        fixed, changes = w.repair_weekly_006_state(data)
        self.assertEqual(changes, [])
        self.assertEqual(fixed["components"]["HDD"]["current"], "44")
        data["source"] = "https://insights.trendforce.com/p/weekly-radar-005"
        fixed, changes = w.repair_weekly_006_state(data)
        self.assertEqual(changes, [])

    def test_status_only_narrative_does_not_promote_unverified_relief(self):
        old = w.WEEKLY_005_ARCHIVED_COMPONENTS
        merged, evidence = w.merge_verified_weekly_components(old, {
            "HDD": {"status": "Tight"},
        })
        self.assertEqual(merged["HDD"]["status"], "Very Tight")
        self.assertEqual(evidence.get("HDD"), None)
        self.assertEqual(w.supply_direction(old, merged)[1:], (0, 0))

    def test_full_official_row_can_confirm_status_only_relief_and_names_item(self):
        old = w.WEEKLY_005_ARCHIVED_COMPONENTS
        merged, evidence = w.merge_verified_weekly_components(old, {
            "HDD": {"status": "Tight", "current": "50", "balanced": "16"},
        })
        self.assertEqual(merged["HDD"]["status"], "Tight")
        self.assertEqual(evidence["HDD"], {"status", "current", "balanced"})
        label, worse, better = w.supply_direction(old, merged)
        self.assertEqual((worse, better), (0, 1))
        self.assertIn("HDD: 납기 50주 유지", w.supply_direction_details(old, merged)["better"][0])
        text = w.build_alert(
            old, merged, ["HDD"], w.WEEKLY_006_LOCK["source"],
            "2026-10-19T19:00:00+09:00", False,
        )
        self.assertIn("완화 1개 (HDD:", text)
        self.assertIn("심각한 공급 부족→공급 제약", text)

    def test_real_hdd_leadtime_improvement_names_item_and_weeks(self):
        from copy import deepcopy
        old = w.WEEKLY_005_ARCHIVED_COMPONENTS
        new = deepcopy(old)
        new["HDD"]["current"] = "46"
        self.assertEqual(w.supply_direction(old, new)[1:], (0, 1))
        msg = w.build_alert(
            old, new, ["HDD"], w.WEEKLY_006_LOCK["source"],
            "2026-10-19T19:00:00+09:00", False,
        )
        self.assertIn("완화 1개 (HDD: 50주→46주 (4주 단축))", msg)

    def test_balanced_benchmark_only_change_is_not_delivery_easing(self):
        from copy import deepcopy
        old = w.WEEKLY_005_ARCHIVED_COMPONENTS
        new = deepcopy(old)
        new["HDD"]["balanced"] = "20"
        self.assertEqual(w.supply_direction(old, new)[1:], (0, 0))
        new["HDD"]["balanced"] = "16"
        new["HDD"]["status"] = ""
        self.assertEqual(w.supply_direction(old, new)[1:], (0, 0))

    def test_conflicting_status_and_time_moves_is_held(self):
        from copy import deepcopy
        old = w.WEEKLY_005_ARCHIVED_COMPONENTS
        new = deepcopy(old)
        new["HDD"]["current"] = "54"
        new["HDD"]["status"] = "Tight"
        self.assertEqual(w.supply_component_direction(old["HDD"], new["HDD"]), "uncertain")
        self.assertEqual(w.supply_direction(old, new)[1:], (0, 0))
        msg = w.build_alert(
            old, new, ["HDD"], w.WEEKLY_006_LOCK["source"],
            "2026-10-19T19:00:00+09:00", False,
        )
        self.assertIn("방향 판정 보류", msg)
        self.assertIn("HDD", msg)

    def test_fake_official_domain_does_not_rank_above_real_trendforce(self):
        trusted = "https://insights.trendforce.com/p/weekly-radar-006"
        spoof = "https://some-trendforce.com/p/weekly-radar-006"
        self.assertEqual(w.source_tier(trusted), 3)
        self.assertNotEqual(w.source_tier(spoof), 3)
        self.assertGreater(w.source_score(trusted, {}, ""), w.source_score(spoof, {}, ""))

    def test_existing_upstream_pending_state_is_preserved(self):
        from copy import deepcopy
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            state = root / "rubin.json"
            pending = root / "pending.json"
            alert = root / "alert.md"
            snapshot = {
                "source": w.WEEKLY_006_LOCK["source"],
                "as_of": "2026-10-19",
                "components": deepcopy(w.WEEKLY_006_LOCK["components"]),
                "signals": {"HDD": w.WEEKLY_006_HDD_OUTLOOK},
            }
            state.write_text(json.dumps({
                "ai_component_leadtime": snapshot,
                "telegram_message_id": 308,
            }, ensure_ascii=False), encoding="utf-8")
            pending.write_text(json.dumps({
                "telegram_message_id": 308,
                "upstream_collector_update": {"preserve": "yes"},
            }, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(w, "STATE_PATH", state), \
                 mock.patch.object(w, "PENDING_PATH", pending), \
                 mock.patch.object(w, "ALERT_PATH", alert), \
                 mock.patch.object(w, "read_rss", return_value=[]):
                w.main()
                actual = json.loads(pending.read_text(encoding="utf-8"))
                self.assertEqual(actual["upstream_collector_update"]["preserve"], "yes")
                self.assertEqual(actual["telegram_message_id"], 308)
                self.assertEqual(actual["ai_component_leadtime"]["components"]["HDD"]["status"], "Very Tight")

    def test_existing_rubin_state_and_delivery_route_unchanged_after_one_correction(self):
        from copy import deepcopy
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            state_file = root / "rubin_hbm_watch_state.json"
            pending = root / "rubin_hbm_pending_state.json"
            alert = root / "rubin_hbm_alert.md"
            bad = {
                "as_of": "2026-10-19",
                "source": w.WEEKLY_006_LOCK["source"],
                "components": deepcopy(w.WEEKLY_006_LOCK["components"]),
                "signals": {"HDD": "에이전틱 AI 수요 증가 → HDD 공급 압박 지속"},
                "seen_urls": [w.WEEKLY_006_LOCK["source"]],
            }
            bad["components"]["HDD"]["status"] = "Tight"
            original = {
                "ai_component_leadtime": bad,
                "last_successful_delivery_kst": "2026-10-19T20:04:28+09:00",
                "telegram_message_id": 308,
                "unrelated_existing_route": {"do_not_touch": True},
            }
            state_file.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(w, "STATE_PATH", state_file), \
                 mock.patch.object(w, "PENDING_PATH", pending), \
                 mock.patch.object(w, "ALERT_PATH", alert), \
                 mock.patch.object(w, "read_rss", return_value=[]):
                w.main()
                text = alert.read_text(encoding="utf-8")
                self.assertIn("완화 0개 (없음)", text)
                snapshot = json.loads(pending.read_text(encoding="utf-8"))
                self.assertEqual(snapshot["ai_component_leadtime"]["components"]["HDD"]["status"], "Very Tight")
                self.assertEqual(snapshot["telegram_message_id"], 308)
                self.assertEqual(snapshot["unrelated_existing_route"], {"do_not_touch": True})
                # Emulate the existing delivery path's confirmed state checkpoint.
                state_file.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
                alert.unlink(missing_ok=True)
                w.main()
                self.assertFalse(alert.exists())


class VendorMLCCAndCASPAGuards(unittest.TestCase):
    def test_vendor_report_not_merged_into_trendforce_average(self):
        data = w.MLCC_VENDOR_BASELINE
        self.assertEqual((data["maker_weeks"], data["channel_max_weeks"]), (52, 61))
        self.assertEqual(w.WEEKLY_006_LOCK["components"]["MLCC"]["current"], "35")
        self.assertEqual(data["official_2027_lta_krw"], 1072200000000)

    def test_first_vendor_alert_has_source_separation_and_contract(self):
        state, events = w.mlcc_vendor_update({}, [])
        self.assertEqual([e["kind"] for e in events], ["initial"])
        msg = w.mlcc_vendor_notice(events[0], state, w.WEEKLY_006_LOCK["components"])
        for p in ("52주", "61주", "35주", "+17주", "+22주", "FC-BGA", "1조 722억원"):
            self.assertIn(p, msg)
        state2, e2 = w.mlcc_vendor_update(state, [])
        self.assertEqual(e2, [])
        self.assertEqual(state2["maker_weeks"], 52)


    def test_philippines_factory_official_july_2027_not_after_2027(self):
        factory = w.MLCC_VENDOR_BASELINE["philippines_factory"]
        self.assertEqual(factory["official_government_goal"], "2027-07")
        self.assertEqual(factory["official_scope"], "전장용 MLCC 신설시설")
        self.assertEqual(factory["later_report_earliest"], "2027-Q1말")
        self.assertFalse(factory["ai_grade_customer_mass_production_verified"])
        self.assertIn("pco.gov.ph", factory["source_url"])

    def test_version_one_state_migration_preserves_quotes_and_corrects_once(self):
        prev = {
            "version": 1, "maker_weeks": 52, "channel_max_weeks": 61,
            "seen_facts": ["maker|52|2026-10-25"],
            "unique_existing_setting": "do not delete",
        }
        new, events = w.mlcc_vendor_update(prev, [])
        self.assertEqual([x["kind"] for x in events], ["philippines_timing_correction"])
        self.assertEqual(new["maker_weeks"], 52)
        self.assertEqual(new["channel_max_weeks"], 61)
        self.assertEqual(new["seen_facts"], prev["seen_facts"])
        self.assertEqual(new["unique_existing_setting"], prev["unique_existing_setting"])
        self.assertEqual(new["version"], w.MLCC_VENDOR_VERSION)
        notice = w.mlcc_vendor_notice(events[0], new, {})
        self.assertIn("2027년 7월까지", notice)
        self.assertIn("2027년 1분기 말", notice)
        self.assertIn("전장용", notice)
        self.assertIn("AI용", notice)
        quiet, repeated = w.mlcc_vendor_update(new, [])
        self.assertEqual(repeated, [])
        self.assertEqual(quiet, new)

    def test_untrusted_or_old_supplier_article_never_upgrades(self):
        item = {"title": "Samsung Electro Mechanics MLCC lead time 60 weeks",
                "published_at_kst": "2026-10-24T06:00:00+09:00",
                "direct_url": "https://www.digitimes.com.tw/tech/new"}
        self.assertIsNone(w.mlcc_vendor_new_fact(item))
        item["published_at_kst"] = "2026-10-27T06:00:00+09:00"
        item["direct_url"] = "https://digitimes.com.tw.fake.example/post"
        self.assertIsNone(w.mlcc_vendor_new_fact(item))

    def test_vendor_quote_material_change_only_with_named_source(self):
        state, _ = w.mlcc_vendor_update({}, [])
        source = "https://www.digitimes.com.tw/tech/new"
        item = {"title": "Samsung Electro Mechanics MLCC lead time 60 weeks",
                "published_at_kst": "2026-10-27T06:00:00+09:00",
                "direct_url": source}
        updated, events = w.mlcc_vendor_update(state, [item])
        self.assertEqual(len(events), 1)
        self.assertEqual(updated["maker_weeks"], 60)
        self.assertIn("52주 → 60주", w.mlcc_vendor_notice(events[0], updated, {}))
        _, repeat = w.mlcc_vendor_update(updated, [item])
        self.assertEqual(repeat, [])

    def test_vendor_channel_max_does_not_raise_maker_to_70(self):
        state, _ = w.mlcc_vendor_update({}, [])
        item = {"title": "Samsung Electro Mechanics MLCC distributor lead time 70 weeks",
                "published_at_kst": "2026-10-27T06:00:00+09:00",
                "direct_url": "https://www.digitimes.com.tw/tech/new"}
        modified, events = w.mlcc_vendor_update(state, [item])
        self.assertEqual(len(events), 1)
        self.assertEqual(modified["maker_weeks"], 52)
        self.assertEqual(modified["channel_max_weeks"], 70)

    def test_caspa_correction_and_company_link_one_time(self):
        state, text = w.caspa_panel_update({}, {"rate": 1324.6})
        self.assertIn("3~4배", text)
        self.assertIn("'34배'", text)
        self.assertIn("Sharon AI", text)
        self.assertIn("400억달러(약", text)
        self.assertIn("600억달러 이상(약", text)
        self.assertIn("200억달러(약", text)
        self.assertEqual(state["version"], 2)
        state2, alert2 = w.caspa_panel_update(state, {"rate": 1324.6})
        self.assertEqual(alert2, "")
        self.assertEqual(state2, state)

    def test_caspa_previous_delivery_version_one_migrates_once_without_reposting_old_costs(self):
        previous = {
            "version": 1, "as_of": "2026-10-23",
            "source_url": w.CASPA_ORIGINAL_URL,
            "wafer_hbm_relative_ddr5_min": 3, "wafer_hbm_relative_ddr5_max": 4,
            "existing_user_setting": "must_not_delete",
        }
        updated, note = w.caspa_panel_update(previous, {"rate": 1324.6})
        self.assertEqual(updated["version"], 2)
        self.assertEqual(updated["existing_user_setting"], "must_not_delete")
        self.assertTrue(updated["power_constraint_exists"])
        self.assertFalse(updated["memory_total_output_decline_unconditional"])
        self.assertTrue(updated["nvidia_can_gain_absolute_profit_despite_losing_component_spend_share"])
        self.assertIn("기판", note)
        self.assertIn("전력", note)
        self.assertIn("조건부", note)
        self.assertIn("2027년 일부", note)
        self.assertIn("CASPA 영상", note)
        self.assertNotIn("400억달러", note)
        same, repeat = w.caspa_panel_update(updated, {"rate": 1324.6})
        self.assertEqual(repeat, "")
        self.assertEqual(same, updated)

    def test_caspa_context_cannot_be_mistaken_for_company_capex_guidance(self):
        state, _ = w.caspa_panel_update({}, {"rate": 1324.6})
        self.assertEqual(state["source_kind"], "2026-10-23 CASPA participant statements; not company guidance")
        self.assertEqual(state["bottleneck_ranking"], ["패키지기판·PCB 소재", "메모리", "광결합·레이저"])
        self.assertTrue(state["power_on_site_generation_partial_workaround_not_universal"])
        self.assertTrue(state["neocloud_debt_risk_not_eliminated_by_offtake"])
        self.assertEqual(state["video_url"], "https://www.youtube.com/watch?v=NXv0qvam9yg")

    def test_caspa_without_fx_omits_unconverted_usd_amounts(self):
        _, text = w.caspa_panel_update({}, {})
        self.assertNotIn("400억달러", text)
        self.assertIn("환율 검증 실패", text)


class Weekly008CorrectionRegression(unittest.TestCase):
    def test_008_three_changes_and_balanced_are_not_corrupt(self):
        data=w.WEEKLY_008_LOCK["components"]
        self.assertEqual(data["GPU"],{"status":"Tightening","current":"30-45","balanced":"30-40"})
        self.assertEqual(data["DRAM"]["balanced"],"8")
        self.assertEqual(data["DRAM"]["current"],"19")
        self.assertEqual(data["MLCC"]["balanced"],"12")
        self.assertEqual(data["MLCC"]["current"],"38")
        self.assertEqual(w.status_from_exact("Tightening"),"Tightening")

    def test_008_broken_save_repaired_only_one_time(self):
        import copy
        d={"source":w.WEEKLY_008_LOCK["source"],"as_of":"2026-11-02",
           "components":copy.deepcopy(w.WEEKLY_008_LOCK["components"])}
        d["components"]["GPU"].update(status="Balanced",current="30-40",balanced="38")
        d["components"]["DRAM"].update(current="20",balanced="38")
        d["components"]["MLCC"].update(current="35",balanced="38")
        repaired,changes=w.repair_weekly_008_state(d)
        self.assertEqual(set(changes),{"GPU","DRAM","MLCC"})
        self.assertEqual(w.repair_weekly_008_state(repaired)[1],[])
        d["source"]="https://insights.trendforce.com/p/weekly-radar-009"
        unchanged,changes=w.repair_weekly_008_state(d)
        self.assertEqual(changes,[])
        self.assertEqual(unchanged["components"]["DRAM"]["balanced"],"38")

    def test_008_worsening_and_relief_named_with_range_bound(self):
        details=w.supply_direction_details(w.WEEKLY_006_LOCK["components"],w.WEEKLY_008_LOCK["components"])
        self.assertEqual((len(details["worse"]),len(details["better"])),(2,1))
        self.assertTrue(any("GPU: 30~40주→30~45주 (상한 5주 연장)" in x for x in details["worse"]))
        self.assertTrue(any("MLCC: 35주→38주 (3주 연장)" in x for x in details["worse"]))
        self.assertTrue(any("DRAM: 20주→19주 (1주 단축)" in x for x in details["better"]))
        note=w.build_weekly_008_correction_alert(["GPU","DRAM","MLCC"])
        for x in ("악화 2개","완화 1개","균형 38주는","Tightening"):
            self.assertIn(x,note)

    def test_008_standalone_preserves_other_routes_and_no_repeat(self):
        import tempfile,json,copy
        from unittest import mock
        with tempfile.TemporaryDirectory() as root:
            folder=pathlib.Path(root)
            state,pending,alert=folder/"state.json",folder/"pending.json",folder/"alert.md"
            bad={"source":w.WEEKLY_008_LOCK["source"],"as_of":"2026-11-02",
                 "components":copy.deepcopy(w.WEEKLY_008_LOCK["components"])}
            bad["components"]["GPU"].update(status="Balanced",current="30-40",balanced="38")
            bad["components"]["DRAM"].update(current="20",balanced="38")
            bad["components"]["MLCC"].update(current="35",balanced="38")
            state.write_text(json.dumps({"ai_component_leadtime":bad,"telegram_message_id":368,"unrelated":{"retain":True}}),encoding="utf-8")
            with mock.patch.object(w,"STATE_PATH",state),mock.patch.object(w,"PENDING_PATH",pending),mock.patch.object(w,"ALERT_PATH",alert),mock.patch.object(w,"read_rss",return_value=[]):
                w.main()
                saved=json.loads(pending.read_text(encoding="utf-8"))
                self.assertEqual(saved["ai_component_leadtime"]["components"]["DRAM"]["balanced"],"8")
                self.assertEqual(saved["ai_component_leadtime"]["components"]["MLCC"]["current"],"38")
                self.assertEqual(saved["telegram_message_id"],368)
                self.assertTrue(saved["unrelated"]["retain"])
                self.assertIn("완화 1개",alert.read_text(encoding="utf-8"))
                state.write_text(json.dumps(saved),encoding="utf-8")
                alert.unlink()
                w.main()
                self.assertFalse(alert.exists())

class Weekly009ScreenshotRegression(unittest.TestCase):
    """11/9 source provenance and once-only delivery across existing routes."""

    def test_all_seven_screenshot_rows_match_exactly(self):
        rows = w.WEEKLY_009_IMAGE_LOCK["components"]
        expected = {
            "CPU": ("Tight", "25-30", "16-20"),
            "GPU": ("Tightening", "30-45", "30-40"),
            "DRAM": ("Very Tight", "18", "8"),
            "NAND(eSSD)": ("Tight", "16", "8"),
            "HDD": ("Very Tight", "50", "16"),
            "ABF": ("Very Tight", "48-56", "12"),
            "MLCC": ("Tight", "38", "12"),
        }
        self.assertEqual(set(rows), set(expected))
        for item, values in expected.items():
            self.assertEqual(
                (rows[item]["status"], rows[item]["current"], rows[item]["balanced"]),
                values,
            )
        self.assertIn("독립 확인 전", w.WEEKLY_009_IMAGE_LOCK["source_kind"])
        self.assertTrue(w.WEEKLY_009_IMAGE_LOCK["source"].startswith("user-provided:"))

    def test_only_exact_previous_week_is_eligible(self):
        import copy
        before = copy.deepcopy(w.WEEKLY_008_LOCK)
        components = copy.deepcopy(before["components"])
        promote = w.weekly_009_image_upgrade(
            before, before["as_of"], before["source"], components, "2026-11-09"
        )
        self.assertEqual(promote["components"]["DRAM"]["current"], "18")
        self.assertEqual(
            set(w.supply_direction_details(components, promote["components"])["better"]),
            {"DRAM: 19주→18주 (1주 단축)"},
        )
        self.assertEqual(w.supply_direction(components, promote["components"])[1:], (0, 1))
        self.assertIn("수급 정상화", w.build_weekly_009_image_alert(components, promote["components"]))
        self.assertNotIn("href=", w.build_weekly_009_image_alert(components, promote["components"]))
        self.assertIsNone(w.weekly_009_image_upgrade(
            before, before["as_of"], before["source"], components, "2026-11-08"
        ))
        changed = copy.deepcopy(components)
        changed["DRAM"]["balanced"] = "10"
        self.assertIsNone(w.weekly_009_image_upgrade(
            before, before["as_of"], before["source"], changed, "2026-11-09"
        ))
        self.assertIsNone(w.weekly_009_image_upgrade(
            before, "2026-11-10", before["source"], components, "2026-11-10"
        ))
        already = copy.deepcopy(before)
        already["as_of"] = "2026-11-09"
        already["source"] = w.WEEKLY_009_IMAGE_LOCK["source"]
        self.assertIsNone(w.weekly_009_image_upgrade(
            already, already["as_of"], already["source"],
            w.WEEKLY_009_IMAGE_LOCK["components"], "2026-11-10"
        ))

    def test_new_issue_title_alone_cannot_advance_numeric_baseline_or_repeat(self):
        import copy
        import tempfile
        from unittest import mock
        item = {
            "kind": "trendforce_feed",
            "title": "Weekly Radar 007: tracking CPU GPU DRAM NAND HDD ABF MLCC lead time",
            "link": "https://insights.trendforce.com/p/weekly-radar-007",
            "description": "We track CPU GPU DRAM NAND HDD ABF MLCC lead times.",
            "published_at_kst": "2026-10-26T19:00:00+09:00",
        }
        base = {
            "as_of": "2026-10-12",
            "source": "https://insights.trendforce.com/p/weekly-radar-005",
            "components": copy.deepcopy(w.WEEKLY_005_ARCHIVED_COMPONENTS),
            "seen_urls": ["https://insights.trendforce.com/p/weekly-radar-005"],
            "mlcc_vendor_watch": copy.deepcopy(w.MLCC_VENDOR_BASELINE),
            "caspa_panel_watch": copy.deepcopy(w.CASPA_PANEL_BASELINE),
        }
        # Freeze the clock: this historical 2026-10-26 issue falls outside the
        # rolling 21-day collection window after 2026-11-16.
        class FrozenDatetime(w.datetime):
            @classmethod
            def now(cls, tz=None):
                fixed = cls.fromisoformat("2026-10-27T12:00:00+09:00")
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

        with tempfile.TemporaryDirectory() as root:
            folder = pathlib.Path(root)
            state, pending, alert = folder / "state.json", folder / "pending.json", folder / "alert.md"
            state.write_text(json.dumps({
                "ai_component_leadtime": base,
                "telegram_message_id": 308,
                "another_route": {"preserve": True},
            }, ensure_ascii=False), encoding="utf-8")
            feed = lambda kind, query: [item] if kind == "trendforce_feed" else []
            with mock.patch.object(w, "datetime", FrozenDatetime), \
                 mock.patch.object(w, "STATE_PATH", state), \
                 mock.patch.object(w, "PENDING_PATH", pending), \
                 mock.patch.object(w, "ALERT_PATH", alert), \
                 mock.patch.object(w, "read_rss", side_effect=feed), \
                 mock.patch.object(w, "article_text", return_value=""):
                w.main()
                first = json.loads(pending.read_text(encoding="utf-8"))
                self.assertEqual(first["ai_component_leadtime"]["as_of"], "2026-10-12")
                self.assertEqual(first["ai_component_leadtime"]["source"], base["source"])
                self.assertIn(item["link"], first["ai_component_leadtime"]["seen_urls"])
                self.assertFalse(alert.exists())
                state.write_text(json.dumps(first), encoding="utf-8")
                with mock.patch.object(
                    w, "article_text",
                    return_value="Current lead time DRAM Very Tight 21W 8W.",
                ):
                    # Explicit complete row is the genuine material observation.
                    # Simpler precise input: status + current + balanced adjacent.
                    item["description"] = (
                        "We track CPU GPU DRAM NAND HDD ABF MLCC lead times. "
                        "DRAM Very Tight 21W 8W."
                    )
                    w.main()
                second = json.loads(pending.read_text(encoding="utf-8"))
                self.assertEqual(second["ai_component_leadtime"]["as_of"], "2026-10-26")
                self.assertEqual(second["ai_component_leadtime"]["components"]["DRAM"]["current"], "21")
                self.assertEqual(second["telegram_message_id"], 308)
                self.assertEqual(second["another_route"], {"preserve": True})
                self.assertTrue(alert.exists())
                state.write_text(json.dumps(second), encoding="utf-8")
                alert.unlink()
                w.main()
                self.assertFalse(alert.exists())


    def test_009_publisher_date_with_stale_embedded_table_does_not_hide_screenshot(self):
        import copy
        prev = copy.deepcopy(w.WEEKLY_008_LOCK)
        stale = copy.deepcopy(prev["components"])
        official_url = "https://insights.trendforce.com/p/weekly-radar-009"
        upgraded = w.weekly_009_image_upgrade(
            prev, "2026-11-09", official_url, stale, "2026-11-09"
        )
        self.assertIsNotNone(upgraded)
        self.assertEqual(upgraded["components"]["DRAM"]["current"], "18")
        # When yesterday's table is merely carried forward after the issue
        # date advances, the *next* run must still repair it once.
        partial = {"as_of": "2026-11-09", "source": official_url}
        repaired = w.weekly_009_image_upgrade(
            partial, "2026-11-09", official_url, stale, "2026-11-09"
        )
        self.assertEqual(repaired["components"]["DRAM"]["current"], "18")
        new_table = copy.deepcopy(stale)
        new_table["DRAM"]["current"] = "18"
        self.assertIsNone(w.weekly_009_image_upgrade(
            partial, "2026-11-09", official_url, new_table, "2026-11-09"
        ))

    def test_009_erroneous_same_day_state_is_corrected_once_without_receipt_loss(self):
        import copy
        import tempfile
        from unittest import mock
        official_url = "https://insights.trendforce.com/p/weekly-radar-009"
        with tempfile.TemporaryDirectory() as root:
            folder = pathlib.Path(root)
            state = folder / "state.json"
            pending = folder / "pending.json"
            alert = folder / "alert.md"
            previous = copy.deepcopy(w.WEEKLY_008_LOCK)
            previous["as_of"] = "2026-11-09"
            previous["source"] = official_url
            previous["mlcc_vendor_watch"] = copy.deepcopy(w.MLCC_VENDOR_BASELINE)
            previous["caspa_panel_watch"] = copy.deepcopy(w.CASPA_PANEL_BASELINE)
            existing = {
                "ai_component_leadtime": previous,
                "last_successful_delivery_kst": "2026-11-09T21:36:35+09:00",
                "telegram_message_id": 386,
                "delivery_receipt": {"status": "confirmed", "message_ids": [386]},
                "other_route": {"untouched": 1},
            }
            state.write_text(json.dumps(existing, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(w, "STATE_PATH", state), \
                 mock.patch.object(w, "PENDING_PATH", pending), \
                 mock.patch.object(w, "ALERT_PATH", alert), \
                 mock.patch.object(w, "read_rss", return_value=[]):
                w.main()
                actual = json.loads(pending.read_text(encoding="utf-8"))
                lead = actual["ai_component_leadtime"]
                self.assertEqual(lead["components"]["DRAM"]["current"], "18")
                self.assertEqual(lead["components"]["DRAM"]["status"], "Very Tight")
                self.assertEqual(lead["source"], w.WEEKLY_009_IMAGE_LOCK["source"])
                self.assertIn("사용자 제공", lead["source_kind"])
                self.assertEqual(actual["delivery_receipt"], existing["delivery_receipt"])
                self.assertEqual(actual["telegram_message_id"], 386)
                self.assertEqual(actual["other_route"], existing["other_route"])
                self.assertIn("정정", alert.read_text(encoding="utf-8"))
                state.write_text(json.dumps(actual, ensure_ascii=False), encoding="utf-8")
                alert.unlink()
                w.main()
                self.assertFalse(alert.exists())


    def test_existing_delivery_state_and_other_modules_survive_once_only_update(self):
        import copy
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as root:
            folder = pathlib.Path(root)
            state = folder / "rubin_hbm_watch_state.json"
            pending = folder / "rubin_hbm_pending_state.json"
            alert = folder / "rubin_hbm_alert.md"
            prior = copy.deepcopy(w.WEEKLY_008_LOCK)
            prior["seen_urls"] = [w.WEEKLY_008_LOCK["source"]]
            prior["mlcc_vendor_watch"] = copy.deepcopy(w.MLCC_VENDOR_BASELINE)
            prior["caspa_panel_watch"] = copy.deepcopy(w.CASPA_PANEL_BASELINE)
            existing = {
                "ai_component_leadtime": prior,
                "telegram_message_id": 371,
                "last_successful_delivery_kst": "2026-11-03T16:01:38+09:00",
                "delivery_receipt": {"message_ids": [371], "status": "confirmed"},
                "upstream_other_route": {"preserve": True},
            }
            state.write_text(json.dumps(existing, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(w, "STATE_PATH", state), \
                 mock.patch.object(w, "PENDING_PATH", pending), \
                 mock.patch.object(w, "ALERT_PATH", alert), \
                 mock.patch.object(w, "read_rss", return_value=[]):
                w.main()
                saved = json.loads(pending.read_text(encoding="utf-8"))
                current = saved["ai_component_leadtime"]
                self.assertEqual(current["as_of"], "2026-11-09")
                self.assertEqual(current["components"]["DRAM"]["current"], "18")
                self.assertEqual(current["components"]["DRAM"]["status"], "Very Tight")
                self.assertEqual(current["image_verified_issue"], "weekly-radar-009-user-image")
                self.assertEqual(saved["telegram_message_id"], 371)
                self.assertEqual(saved["delivery_receipt"], existing["delivery_receipt"])
                self.assertEqual(saved["upstream_other_route"], {"preserve": True})
                message = alert.read_text(encoding="utf-8")
                self.assertIn("DRAM", message)
                self.assertIn("19주 → 18주", message)
                state.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
                alert.unlink()
                w.main()
                self.assertFalse(alert.exists())


class Weekly010MLCCRegression(unittest.TestCase):
    def test_010_mlcc_changed_only_one_row_and_alert_provenance(self):
        import copy
        old = copy.deepcopy(w.WEEKLY_009_IMAGE_LOCK)
        self.assertIsNone(w.weekly_010_mlcc_upgrade(
            old, old["as_of"], old["components"], "2026-11-16"))
        new = w.weekly_010_mlcc_upgrade(old, old["as_of"], old["components"], "2026-11-16", True)
        self.assertIsNotNone(new)
        self.assertEqual(new["as_of"], "2026-11-16", True)
        self.assertEqual(new["components"]["MLCC"]["status"], "Very Tight")
        self.assertEqual(new["components"]["MLCC"]["current"], "40")
        for item in ("CPU", "GPU", "DRAM", "NAND(eSSD)", "HDD", "ABF"):
            self.assertEqual(new["components"][item], old["components"][item])
        notice = w.build_weekly_010_mlcc_alert(old["components"], new["components"])
        for expected in ("38주 → 40주(+2주)", "Tight(공급 제약) → Very Tight",
                         "3.33배", "다른 6개", "유료 상세표", "weekly-radar-010"):
            self.assertIn(expected, notice)

    def test_010_never_replays_or_overwrites_other_data(self):
        import copy
        old = copy.deepcopy(w.WEEKLY_009_IMAGE_LOCK)
        new = w.weekly_010_mlcc_upgrade(old, old["as_of"], old["components"], "2026-11-16", True)
        self.assertIsNone(w.weekly_010_mlcc_upgrade(
            new, new["as_of"], new["components"], "2026-11-17", True))
        self.assertIsNone(w.weekly_010_mlcc_upgrade(
            old, old["as_of"], old["components"], "2026-11-15", True))
        self.assertIsNone(w.weekly_010_mlcc_upgrade(
            old, old["as_of"], old["components"], "2026-11-28", True))
        self.assertIsNone(w.weekly_010_mlcc_upgrade(
            old, "2026-11-23", old["components"], "2026-11-23", True))
        changed = copy.deepcopy(old["components"])
        changed["MLCC"]["current"] = "39"
        self.assertIsNone(w.weekly_010_mlcc_upgrade(
            old, old["as_of"], changed, "2026-11-16", True))

    def test_010_existing_pending_route_send_gate_and_no_repeat(self):
        import copy
        class Clock(w.datetime):
            @classmethod
            def now(cls, tz=None):
                fixed = cls.fromisoformat("2026-11-16T22:05:00+09:00")
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            state, pending, alert = (
                root / "state.json", root / "pending.json", root / "alert.html",
            )
            state.write_text(json.dumps({
                "ai_component_leadtime": copy.deepcopy(w.WEEKLY_009_IMAGE_LOCK),
                "telegram_message_id": 461,
                "another_route": {"preserve": True},
            }, ensure_ascii=False), encoding="utf-8")
            official_010 = {
                "kind": "trendforce_feed",
                "title": "Weekly Radar 010: AI Demand Pushes MLCC to Very Tight",
                "link": w.WEEKLY_010_MLCC_LOCK["source"],
                "description": "MLCC lead times extend, moving to Very Tight.",
                "published_at_kst": "2026-11-16T21:45:00+09:00",
            }
            feed = lambda kind, query: [official_010] if kind == "trendforce_feed" else []
            with mock.patch.object(w, "datetime", Clock), \
                 mock.patch.object(w, "STATE_PATH", state), \
                 mock.patch.object(w, "PENDING_PATH", pending), \
                 mock.patch.object(w, "ALERT_PATH", alert), \
                 mock.patch.object(w, "read_rss", side_effect=feed), \
                 mock.patch.object(w, "article_text", return_value=""):
                w.main()
                first = json.loads(pending.read_text(encoding="utf-8"))
                self.assertEqual(first["ai_component_leadtime"]["as_of"], "2026-11-16", True)
                self.assertEqual(first["ai_component_leadtime"]["components"]["MLCC"]["current"], "40")
                self.assertEqual(first["telegram_message_id"], 461)
                self.assertEqual(first["another_route"], {"preserve": True})
                self.assertTrue(alert.exists())
                self.assertIn("38주 → 40주", alert.read_text(encoding="utf-8"))
                state.write_text(json.dumps(first, ensure_ascii=False), encoding="utf-8")
                alert.unlink()
                w.main()
                self.assertFalse(alert.exists())


class Weekly011NoChangeRegression(unittest.TestCase):
    @staticmethod
    def previous_snapshot():
        import copy
        prior = copy.deepcopy(w.WEEKLY_009_IMAGE_LOCK)
        prior["as_of"] = "2026-11-16"
        prior["source"] = w.WEEKLY_010_MLCC_LOCK["source"]
        prior["components"]["MLCC"] = copy.deepcopy(w.WEEKLY_010_MLCC_LOCK["mlcc"])
        return prior

    def previous_full_state(self):
        import copy
        prior = self.previous_snapshot()
        prior["mlcc_vendor_watch"] = copy.deepcopy(w.MLCC_VENDOR_BASELINE)
        prior["caspa_panel_watch"] = copy.deepcopy(w.CASPA_PANEL_BASELINE)
        return {"ai_component_leadtime": prior}

    def test_011_exact_seven_rows_no_status_change(self):
        old = self.previous_snapshot()
        snapshot = w.weekly_011_unchanged_update(old, "2026-11-23")
        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot["as_of"], "2026-11-23")
        self.assertEqual(snapshot["source"], w.WEEKLY_011_IMAGE_LOCK["source"])
        self.assertEqual(
            w.changed_components(old["components"], snapshot["components"]), [])
        self.assertEqual(len(snapshot["components"]), 7)
        self.assertEqual(snapshot["components"]["GPU"],
                         {"status": "Tightening", "current": "30-45", "balanced": "30-40"})
        self.assertEqual(snapshot["components"]["MLCC"],
                         {"status": "Very Tight", "current": "40", "balanced": "12"})
        self.assertTrue(snapshot["policy_context"]["requires_new_metric_evidence_to_alert"])
        self.assertIn("remote_access", snapshot["policy_context"]["scope"])

    def test_011_conflicting_or_future_rows_never_overwritten(self):
        import copy
        old = self.previous_snapshot()
        self.assertIsNone(w.weekly_011_unchanged_update(old, "2026-11-22"))
        self.assertIsNone(w.weekly_011_unchanged_update(old, "2026-12-08"))
        old["as_of"] = "2026-11-23"
        self.assertIsNone(w.weekly_011_unchanged_update(old, "2026-11-23"))
        old = self.previous_snapshot()
        old["components"]["DRAM"]["current"] = "17"
        self.assertIsNone(w.weekly_011_unchanged_update(old, "2026-11-23"))

    def test_011_publisher_probe_reports_access_and_error(self):
        from unittest import mock
        valid = (
            "Weekly Radar 011: New U.S. Export Rules Cloud the Supply Outlook. "
            "This week's radar holds every status unchanged. CPU DRAM eSSD."
        )
        with mock.patch.object(w, "fetch", return_value=valid.encode()):
            self.assertEqual(
                w.weekly_011_source_probe()["status"], "verified_public_summary")
        with mock.patch.object(w, "fetch", side_effect=TimeoutError("down")):
            failed = w.weekly_011_source_probe()
        self.assertEqual(failed["status"], "lookup_failed")
        self.assertEqual(failed["error_type"], "TimeoutError")
        with mock.patch.object(w, "fetch", return_value=b"Weekly Radar 011"):
            self.assertEqual(
                w.weekly_011_source_probe()["status"], "content_incomplete")

    def test_011_real_main_no_new_message_preserves_old_receipt_and_retry(self):
        import copy
        from unittest import mock
        class Clock(w.datetime):
            @classmethod
            def now(cls, tz=None):
                fixed = cls.fromisoformat("2026-11-23T21:08:00+09:00")
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            state, pending, alert = (
                root / "state.json", root / "pending.json", root / "alert.html",
            )
            before = {
                **self.previous_full_state(),
                "telegram_message_id": 554,
                "delivery_receipt": {"status": "confirmed", "message_ids": [554]},
                "other_route": {"preserve": True},
            }
            state.write_text(json.dumps(before, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(w, "datetime", Clock), \
                 mock.patch.object(w, "STATE_PATH", state), \
                 mock.patch.object(w, "PENDING_PATH", pending), \
                 mock.patch.object(w, "ALERT_PATH", alert), \
                 mock.patch.object(w, "read_rss", return_value=[]), \
                 mock.patch.object(w, "weekly_011_source_probe", side_effect=[
                     {"status": "lookup_failed", "error_type": "TimeoutError"},
                     {"status": "verified_public_summary"},
                     {"status": "lookup_failed", "error_type": "TimeoutError"},
                 ]):
                w.main()
                candidate = json.loads(pending.read_text(encoding="utf-8"))
                lead = candidate["ai_component_leadtime"]
                self.assertEqual(lead["as_of"], "2026-11-23")
                self.assertEqual(lead["source_health"]["source_observation"], "partial")
                self.assertEqual(lead["latest_weekly_issue"]["metric_change_count"], 0)
                self.assertEqual(candidate["delivery_receipt"], before["delivery_receipt"])
                self.assertEqual(candidate["other_route"], before["other_route"])
                self.assertFalse(alert.exists())
                self.assertEqual(json.loads(state.read_text(encoding="utf-8")),
                                 before)  # pending only; live Telegram gate promotes
                state.write_text(json.dumps(candidate, ensure_ascii=False), encoding="utf-8")
                w.main()
                self.assertFalse(alert.exists())
                second = json.loads(pending.read_text(encoding="utf-8"))
                recovered = second["ai_component_leadtime"]
                self.assertEqual(recovered["as_of"], "2026-11-23")
                proof = recovered["source_health"]["weekly_011_publisher"]
                self.assertEqual(proof["status"], "verified_public_summary")
                self.assertTrue(proof.get("last_verified_at_kst"))
                state.write_text(json.dumps(second, ensure_ascii=False), encoding="utf-8")
                w.main()
                third = json.loads(pending.read_text(encoding="utf-8"))["ai_component_leadtime"]
                self.assertEqual(third["source_health"]["source_observation"], "partial")
                failed = third["source_health"]["weekly_011_publisher"]
                self.assertEqual(failed["status"], "lookup_failed")
                self.assertEqual(failed["last_verified_at_kst"], proof["last_verified_at_kst"])
                self.assertFalse(alert.exists())

    def test_011_official_teaser_does_not_create_false_56_week_metric(self):
        from unittest import mock
        class Clock(w.datetime):
            @classmethod
            def now(cls, tz=None):
                fixed = cls.fromisoformat("2026-11-23T21:08:00+09:00")
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)
        item = {
            "kind": "trendforce_feed",
            "title": "Weekly Radar 011: New U.S. Export Rules Cloud the Supply Outlook",
            "link": w.WEEKLY_011_IMAGE_LOCK["source"],
            "description": "Every status unchanged. CPU DRAM eSSD severe shortage, up to 56 weeks lead time.",
            "published_at_kst": "2026-11-23T20:00:00+09:00",
        }
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            state, pending, alert = root/"state.json", root/"pending.json", root/"alert.html"
            state.write_text(json.dumps(self.previous_full_state()), encoding="utf-8")
            feed = lambda kind, query: [item] if kind == "trendforce_feed" else []
            with mock.patch.object(w, "datetime", Clock), \
                 mock.patch.object(w, "STATE_PATH", state), \
                 mock.patch.object(w, "PENDING_PATH", pending), \
                 mock.patch.object(w, "ALERT_PATH", alert), \
                 mock.patch.object(w, "read_rss", side_effect=feed), \
                 mock.patch.object(w, "article_text", return_value=""), \
                 mock.patch.object(w, "weekly_011_source_probe",
                                   return_value={"status": "verified_public_summary"}):
                w.main()
                report = json.loads(pending.read_text())["ai_component_leadtime"]
                self.assertEqual(report["as_of"], "2026-11-23")
                self.assertEqual(report["components"]["ABF"]["current"], "48-56")
                self.assertEqual(report["components"]["DRAM"]["current"], "18")
                self.assertFalse(alert.exists())

    def test_011_total_rss_outage_is_not_no_new_issuer_claim(self):
        from unittest import mock
        class Clock(w.datetime):
            @classmethod
            def now(cls, tz=None):
                fixed = cls.fromisoformat("2026-11-23T21:08:00+09:00")
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            state, pending, alert = root/"state.json", root/"pending.json", root/"alert.html"
            state.write_text(json.dumps(self.previous_full_state()), encoding="utf-8")
            with mock.patch.object(w, "datetime", Clock), \
                 mock.patch.object(w, "STATE_PATH", state), \
                 mock.patch.object(w, "PENDING_PATH", pending), \
                 mock.patch.object(w, "ALERT_PATH", alert), \
                 mock.patch.object(w, "read_rss", side_effect=TimeoutError("blocked")), \
                 mock.patch.object(w, "weekly_011_source_probe",
                                   return_value={"status": "lookup_failed", "error_type": "TimeoutError"}):
                w.main()
                report = json.loads(pending.read_text())["ai_component_leadtime"]
                self.assertEqual(report["source_health"]["source_observation"], "lookup_failed")
                self.assertEqual(report["source_health"]["primary_feed_status"], "lookup_failed")
                self.assertGreater(report["source_health"]["rss_failure_count"], 0)
                self.assertFalse(alert.exists())


    def test_newer_complete_issue_never_overwritten_by_011_and_counts_real_change(self):
        import copy
        class Clock(w.datetime):
            @classmethod
            def now(cls, tz=None):
                fixed = cls.fromisoformat("2026-11-30T22:00:00+09:00")
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)
        url = "https://insights.trendforce.com/p/weekly-radar-012"
        for prior_date in ("2026-11-16", "2026-11-23"):
            for dram, expected_count in (("18", 0), ("19", 1)):
                with self.subTest(prior=prior_date, dram=dram), tempfile.TemporaryDirectory() as folder:
                    root = pathlib.Path(folder)
                    state, pending, alert = root/"state.json", root/"pending.json", root/"alert.html"
                    before = self.previous_full_state()
                    prior = before["ai_component_leadtime"]
                    prior["as_of"] = prior_date
                    if prior_date == "2026-11-23":
                        prior["source"] = w.WEEKLY_011_IMAGE_LOCK["source"]
                    state.write_text(json.dumps(before), encoding="utf-8")
                    item = {"kind": "trendforce_feed", "title": "Weekly Radar 012: AI component lead times",
                            "link": url, "description": "CPU GPU DRAM NAND HDD ABF MLCC lead times.",
                            "published_at_kst": "2026-11-30T20:00:00+09:00"}
                    body = ("CPU Tight 25-30W 16-20W GPU Tightening 30-45W 30-40W "
                            f"DRAM Very Tight {dram}W 8W NAND Tight 16W 8W HDD Very Tight 50W 16W "
                            "ABF Very Tight 48-56W 12W MLCC Very Tight 40W 12W")
                    feed = lambda kind, query: [item] if kind == "trendforce_feed" else []
                    with mock.patch.object(w, "datetime", Clock), \
                         mock.patch.object(w, "STATE_PATH", state), \
                         mock.patch.object(w, "PENDING_PATH", pending), \
                         mock.patch.object(w, "ALERT_PATH", alert), \
                         mock.patch.object(w, "read_rss", side_effect=feed), \
                         mock.patch.object(w, "article_text", return_value=body), \
                         mock.patch.object(w, "weekly_011_source_probe") as probe:
                        w.main()
                        report = json.loads(pending.read_text())["ai_component_leadtime"]
                        self.assertEqual(report["as_of"], "2026-11-30")
                        self.assertEqual(report["source"], url)
                        self.assertEqual(report["components"]["DRAM"]["current"], dram)
                        self.assertEqual(report["latest_weekly_issue"]["metric_change_count"], expected_count)
                        self.assertEqual(alert.exists(), bool(expected_count))
                        probe.assert_not_called()

    def test_all_rss_failure_outside_011_window_is_still_failure(self):
        class Clock(w.datetime):
            @classmethod
            def now(cls, tz=None):
                fixed = cls.fromisoformat("2026-12-08T21:08:00+09:00")
                return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            state, pending, alert = root/"state.json", root/"pending.json", root/"alert.html"
            before = self.previous_full_state()
            before["ai_component_leadtime"]["as_of"] = "2026-11-23"
            before["ai_component_leadtime"]["source"] = w.WEEKLY_011_IMAGE_LOCK["source"]
            state.write_text(json.dumps(before), encoding="utf-8")
            with mock.patch.object(w, "datetime", Clock), \
                 mock.patch.object(w, "STATE_PATH", state), \
                 mock.patch.object(w, "PENDING_PATH", pending), \
                 mock.patch.object(w, "ALERT_PATH", alert), \
                 mock.patch.object(w, "read_rss", side_effect=TimeoutError("blocked")), \
                 mock.patch.object(w, "weekly_011_source_probe") as probe:
                w.main()
                report = json.loads(pending.read_text())["ai_component_leadtime"]
                self.assertEqual(report["source_health"]["source_observation"], "lookup_failed")
                self.assertEqual(report["source_health"]["weekly_011_publisher"]["status"], "not_checked")
                self.assertFalse(alert.exists())
                probe.assert_not_called()


class LeadTimeAlertTests(unittest.TestCase):
    def setUp(self):
        self.old = {
            "GPU": {"status": "Balanced", "current": "20-30", "balanced": "20-30"},
            "DRAM": {"status": "Very Tight", "current": "20", "balanced": "8"},
            "NAND(eSSD)": {"status": "Tight", "current": "16", "balanced": "8"},
            "HDD": {"status": "Very Tight", "current": "50", "balanced": "16"},
            "ABF": {"status": "Very Tight", "current": "48-56", "balanced": "12"},
            "MLCC": {"status": "Tight", "current": "30", "balanced": "12"},
        }
        self.new = {
            "GPU": {"status": "Balanced", "current": "30-40", "balanced": "30-40"},
            "DRAM": {"status": "Very Tight", "current": "20", "balanced": "8"},
            "NAND(eSSD)": {"status": "Tight", "current": "16", "balanced": "8"},
            "HDD": {"status": "Very Tight", "current": "50", "balanced": "16"},
            "ABF": {"status": "Very Tight", "current": "48-56", "balanced": "12"},
            "MLCC": {"status": "Tight", "current": "32", "balanced": "12"},
        }

    def test_alert_is_compact_and_keeps_all_current_numbers(self):
        alert = w.build_alert(
            self.old,
            self.new,
            ["GPU", "MLCC"],
            "https://insights.trendforce.com/p/weekly-radar-002",
            "2026-09-21T19:01:52+09:00",
            False,
            signals=w.BASELINE["signals"],
            changed_signals=["GPU", "MLCC"],
            evidence={name: {"status", "current", "balanced"} for name in self.new},
        )
        self.assertIn("<b>핵심 변화</b>", alert)
        self.assertIn("<b>현재 숫자</b>", alert)
        self.assertIn("<b>미래 재평가</b>", alert)
        self.assertIn("<b>관련 기업</b>", alert)
        self.assertIn("<b>역풍·다음 확인</b>", alert)
        self.assertIn("ABF 48~56주/12주 (4.3배)", alert)
        self.assertIn("HDD 50주/16주 (3.1배)", alert)
        self.assertIn("DRAM 20주/8주 (2.5배)", alert)
        self.assertIn("NAND(eSSD) 16주/8주 (2.0배)", alert)
        self.assertIn("MLCC 32주/12주 (2.7배)", alert)
        self.assertIn("GPU 30~40주/30~40주 (1.0배)", alert)
        self.assertIn("삼성전기·Ibiden·Unimicron·Nan Ya PCB", alert)
        self.assertNotIn("<b>수익구조</b>", alert)
        self.assertNotIn("<b>공정 병목 후보</b>", alert)
        self.assertNotIn("<b>추적 기준</b>", alert)
        self.assertLess(len(alert), 2400)

    def test_unverified_status_is_labeled_not_silently_claimed(self):
        evidence = {name: {"current", "balanced"} for name in self.new}
        alert = w.build_alert(
            self.old,
            self.new,
            [],
            "https://insights.trendforce.com/p/weekly-radar-003",
            "2026-09-28T09:00:00+09:00",
            True,
            evidence=evidence,
        )
        self.assertIn("이전 확정값 유지:", alert)
        self.assertNotIn("직전 확정값 유지·이번 주 직접 판독 미확인", alert)


    def test_cpu_change_shows_ubs_project_horizon_without_equating_metrics(self):
        old = dict(self.new)
        new = dict(self.new)
        new["CPU"] = {"status": "Tight", "current": "25-30", "balanced": "16-20"}
        alert = w.build_alert(
            old,
            new,
            ["CPU"],
            "https://insights.trendforce.com/p/weekly-radar-003",
            "2026-09-28T09:00:00+09:00",
            False,
            signals={"CPU": "에이전틱 AI·CSP 인하우스 설계 확대로 서버 CPU 조달 압력이 부각"},
            changed_signals=["CPU"],
            evidence={"CPU": {"status", "current", "balanced"}},
        )
        self.assertIn("<b>신규 추적 CPU:</b> 25~30주 / 균형 16~20주 / 공급 제약", alert)
        self.assertIn("UBS 프로젝트 기준", alert)
        self.assertIn("CPU 3~6개월", alert)
        self.assertIn("직접 비교 금지", alert)
        direction, worse, better = w.supply_direction(old, new)
        self.assertEqual((direction, worse, better), ("→ 변화 제한", 0, 0))


    def test_combined_leadtime_and_cpu_alert_fits_one_telegram_chunk(self):
        old = dict(self.new)
        new = dict(self.new)
        new["CPU"] = {"status": "Tight", "current": "25-30", "balanced": "16-20"}
        lead = w.build_alert(
            old,
            new,
            ["CPU"],
            "https://insights.trendforce.com/p/weekly-radar-003",
            "2026-09-28T19:03:30+09:00",
            False,
            signals={"CPU": "에이전틱 AI·CSP 인하우스 설계 확대로 서버 CPU 조달 압력이 부각"},
            changed_signals=["CPU"],
            evidence={"CPU": {"status", "current", "balanced"}},
        )
        cpu = cpuw.snapshot_block(
            cpuw.BASELINE,
            1348.3,
            "2026-10-02",
            [{"key": "server_cpu_tam_2030_usd_bn", "label": "2030 서버 CPU 시장", "before": 190.0, "after": 210.6, "delta": 10.8, "mode": "pct"}],
            None,
            [{"title": "AMD confirms higher CPU intensity for agentic AI"}],
            standalone=False,
        )
        combined = lead.rstrip() + "\n\n" + cpu.strip()
        utf16_units = len(combined.encode("utf-16-le")) // 2
        self.assertLess(utf16_units, 3300)
        for verbose_heading in (
            "<b>수익구조</b>",
            "<b>공정 병목 후보</b>",
            "<b>숨은 역풍·실패모드</b>",
            "<b>알림 기준</b>",
            "<b>추적 기준</b>",
        ):
            self.assertNotIn(verbose_heading, combined)



class OpticalSupplyCapitalTests(unittest.TestCase):
    @staticmethod
    def body(url):
        for spec in w.OPTICAL_EVENT_SOURCES.values():
            if url in spec["official"]:
                return " ".join(group[0] for group in spec["official_markers"])
            if url in spec["corroboration"]:
                return " ".join(group[0] for group in spec["corroboration_markers"])
        raise TimeoutError("unavailable")

    def test_current_events_verified_once_and_separate_from_weekly_table(self):
        fx = {"rate": 1343.6, "date": "2026-11-25"}
        state, alerts = w.optical_leadtime_update({}, "2026-11-25", fx, self.body, lambda *a: [])
        self.assertEqual(len(alerts), 2)
        self.assertEqual(len(state["seen_event_keys"]), 2)
        self.assertIn("59.3%→58.9%", alerts[0])
        self.assertIn("고객 자본 지원 약정 없음", alerts[1])
        self.assertIn("22억달러(약 2조9,559억원)", alerts[1])
        self.assertNotIn("components", state)
        next_state, again = w.optical_leadtime_update(state, "2026-11-26", fx, self.body, lambda *a: [])
        self.assertEqual(again, [])
        self.assertEqual(next_state["seen_event_keys"], state["seen_event_keys"])

    def test_failure_or_incomplete_not_seen_and_retryable(self):
        fx = {"rate": 1343.6, "date": "2026-11-25"}
        def down(*args):
            raise TimeoutError("blocked")
        state, alerts = w.optical_leadtime_update({}, "2026-11-25", fx, down, down)
        self.assertEqual(alerts, [])
        self.assertEqual(state["seen_event_keys"], [])
        self.assertEqual(state["followup_health"]["status"], "lookup_failed")
        for evidence in state["source_health"].values():
            self.assertEqual(evidence["official"]["status"], "lookup_failed")
        next_state, recovered = w.optical_leadtime_update(state, "2026-11-25", fx, self.body, lambda *a: [])
        self.assertEqual(len(recovered), 2)
        self.assertEqual(len(next_state["seen_event_keys"]), 2)

    def test_fx_missing_does_not_consume_aaoi_event(self):
        state, alerts = w.optical_leadtime_update({}, "2026-11-25", {}, self.body, lambda *a: [])
        self.assertEqual(len(alerts), 1)
        self.assertEqual(len(state["seen_event_keys"]), 1)
        key = next(k for k in w.OPTICAL_EVENT_SOURCES if k.startswith("aaoi|"))
        self.assertEqual(state["source_health"][key]["status"], "fx_unavailable")
        _, alerts = w.optical_leadtime_update(state, "2026-11-26", {"rate":1343.6,"date":"2026-11-25"}, self.body, lambda *a: [])
        self.assertEqual(len(alerts), 1)
        self.assertIn("AAOI", alerts[0])

    def test_followup_filters_old_undated_and_nonissuer_urls(self):
        for url in ("https://investors.ao-inc.com/2026-11-24-old",
                    "https://example.com/2026-11-27-news",
                    "https://investors.ao-inc.com/news"):
            self.assertFalse(w.optical_followup_candidate({"link":url}, "2026-11-28"))
        url = "https://investors.ao-inc.com/2026-11-27-new-contract"
        self.assertEqual(w.optical_followup_candidate({"link":url+"?utm_source=x"}, "2026-11-28"),
                         ("aaoi","2026-11-27",url))
        self.assertEqual(w.optical_followup_kind("aaoi", "New long-term agreement",
                          "transceiver minimum purchase no commitment of capital"), "new_lta_no_capital")
        self.assertFalse(w.optical_followup_kind("aaoi", "Quarterly results",
                         "transceiver minimum purchase no commitment of capital"))
        self.assertFalse(w.optical_followup_kind("aaoi", "New long-term agreement",
                         "transceiver minimum purchase. Forward-looking statements: no commitment of capital"))



class NvidiaModelSupplyReportTests(unittest.TestCase):
    MODEL_BODY = ("NVIDIA new orders. Commercial Times: B300 GPU orders range from 26 to 40 weeks, "
                  "GB300 lead time ranges from 14 to 26 weeks.")
    GAMING_BODY = ("Board Channels: NVIDIA cuts consumer and gaming GPU supply by 20-30% "
                   "from November 2026 through January 2027.")

    def seed_body(self, url):
        if url in w.GPU_REPORT_SOURCES["new_orders"]:
            return self.MODEL_BODY
        if url in w.GPU_REPORT_SOURCES["gaming_allocation"]:
            return self.GAMING_BODY
        raise TimeoutError("unavailable")

    def test_model_and_allocation_distinct_once_not_industry_benchmark(self):
        state, alerts = w.gpu_report_update({}, "2026-11-26", self.seed_body, lambda *a: [])
        self.assertEqual(len(alerts), 2)
        self.assertEqual(state["observations"]["new_orders"]["B300"], [26,40])
        self.assertEqual(state["observations"]["new_orders"]["GB300"], [14,26])
        self.assertEqual(state["observations"]["gaming_allocation"]["cut_pct"], [20,30])
        self.assertFalse(state["observations"]["new_orders"]["official_numeric_confirmation"])
        self.assertNotIn("components", state)
        self.assertEqual(len(state["seen_event_keys"]), 2)
        _, again = w.gpu_report_update(state, "2026-11-27", self.seed_body, lambda *a: [])
        self.assertEqual(again, [])

    def test_full_body_source_fallback_and_failure_not_seen(self):
        def down(*args):
            raise TimeoutError("unavailable")
        state, alerts = w.gpu_report_update({}, "2026-11-26", down, down)
        self.assertEqual(alerts, [])
        self.assertEqual(state["seen_event_keys"], [])
        self.assertEqual(state["followup_health"]["status"], "lookup_failed")
        self.assertTrue(all(x["status"]=="lookup_failed" for x in state["source_health"].values()))
        incomplete, alerts = w.gpu_report_update({}, "2026-11-26", lambda *a:"B300 40 weeks", lambda *a:[])
        self.assertEqual(alerts, [])
        self.assertEqual(incomplete["seen_event_keys"], [])
        self.assertTrue(all(x["status"]=="content_incomplete" for x in incomplete["source_health"].values()))
        recovered, alerts = w.gpu_report_update(state, "2026-11-26", self.seed_body, lambda *a:[])
        self.assertEqual(len(alerts), 2)

    def test_exact_publisher_word_orders_and_chinese_units(self):
        for body in (
            "Commercial Times. Lead times for new B300 GPU orders range from 26 to 40 weeks, compared with 14 to 26 weeks for the GB300.",
            "China Times. For new orders, for the B300, the delivery time ranges between 26 weeks and 40 weeks, while for the GB300 it is 14 weeks to 26 weeks.",
            "工商時報：新訂單交期拉長。B300的GPU交期26周至40周，GB300交期約14周～26周。",
        ):
            self.assertTrue(w.gpu_seed_matches("new_orders", body), body)
        self.assertFalse(w.gpu_seed_matches("new_orders",
            "Commercial Times new orders GB300 26 to 40 weeks, GB300 14 to 26 weeks."))

    def test_seed_scope_source_and_wrong_values_blocked(self):
        self.assertFalse(w.gpu_seed_matches("new_orders", self.MODEL_BODY.replace("new orders","existing shipments")))
        self.assertFalse(w.gpu_seed_matches("new_orders", self.MODEL_BODY.replace("26 to 40","26 to 45")))
        self.assertFalse(w.gpu_seed_matches("gaming_allocation", self.GAMING_BODY.replace("Board Channels","social media")))
        self.assertFalse(w.gpu_seed_matches("gaming_allocation", self.GAMING_BODY.replace("gaming GPU","AI GPU")))

    def test_future_model_change_unchanged_relay_and_stale_url(self):
        state, _ = w.gpu_report_update({}, "2026-11-26", self.seed_body, lambda *a:[])
        url="https://www.trendforce.com/news/2026/11/27/nvidia-test/"
        old="https://www.trendforce.com/news/2026/11/25/nvidia-old/"
        feed=lambda *a:[{"link":url+"?utm_source=x"},{"link":url},{"link":old}]
        same, alerts=w.gpu_report_update(state,"2026-11-27",lambda u:self.MODEL_BODY,feed)
        self.assertEqual(alerts,[])
        self.assertEqual(same["observations"]["new_orders"]["as_of"],"2026-11-25")
        changed, alerts=w.gpu_report_update(state,"2026-11-27",lambda u:self.MODEL_BODY.replace("26 to 40","28 to 42"),feed)
        self.assertEqual(len(alerts),1)
        self.assertEqual(changed["observations"]["new_orders"]["B300"],[28,42])
        self.assertIn("26~40주 → 28~42주",alerts[0])
        _, again=w.gpu_report_update(changed,"2026-11-28",lambda u:self.MODEL_BODY.replace("26 to 40","28 to 42"),feed)
        self.assertEqual(again,[])
        self.assertEqual(w.gpu_followup_ranges("NVIDIA existing shipments. Commercial Times B300 28-42 weeks GB300 14-26 weeks"),{})
        self.assertEqual(w.gpu_followup_ranges("NVIDIA new orders. Commercial Times B300 28-42 weeks GB300 14-26 weeks. B300 29-44 weeks."),{})



class FcbgaEquipmentLeadTimeTests(unittest.TestCase):
    KO = ("FC-BGA 기판 생산을 위한 일부 가공 장비 납기가 평시 대비 5배 가까이 늘어난 것으로 파악됐다. "
          "구매주문(PO) 후 6개월 안팎이면 납품받을 수 있던 장비를 약 30개월 기다려야 받을 수 있는 수준이다. "
          "한 FC-BGA 접합 장비 업체 대표는 평소라면 당장 구매할 수 있는 일본산 부품이 최근에는 반년 정도 기다려야 받을 수 있다고 밝혔다. "
          "접합·절단·금속화 장비, 정밀모터·서보모터·컨트롤러. 구매의향서·선수금.")
    EN = ("Delivery lead times for certain processing equipment used to produce FC-BGA substrates have increased. "
          "Equipment that previously could be delivered within approximately six months of placing a purchase order (PO) now requires a wait of about 30 months. "
          "Japanese-made components that would normally be available for immediate purchase now require a wait of about six months.")
    TF = ("According to ETNews, lead times for certain equipment used in FC-BGA substrate production have increased nearly fivefold, "
          "from around six months after order placement to approximately 30 months. "
          "An FC-BGA bonding equipment manufacturer notes that previously readily available Japanese components now take around six months to procure.")

    def test_report_wording_separate_equipment_and_parts(self):
        for body in (self.KO,self.EN,self.TF):
            self.assertEqual(w.fcbga_equipment_pair(body),(6,30))
            self.assertEqual(w.fcbga_parts_months(body),6)

    def test_wrong_scope_forecast_and_conflict_blocked(self):
        for body in (
            "FC-BGA substrates lead times for some products rose from 6 months to 30 months.",
            "FC-BGA substrate equipment. Some Japanese components went from 6 months to 30 months.",
            "Certain FC-BGA substrate equipment lead times may reach 30 months from 6 months.",
            "FC-BGA 기판 일부 장비 납기가 30주에서 36주로 늘었다.",
            "Some FC-BGA substrate equipment lead times rose from 6 months to 30 months. Certain FC-BGA substrate equipment lead times rose from 6 months to 32 months.",
        ):
            self.assertEqual(w.fcbga_equipment_pair(body),(),body)
        self.assertIsNone(w.fcbga_parts_months("FC-BGA substrate equipment now takes 6 months to procure."))

    def test_fallback_and_reprint_deduplication(self):
        def body(url):
            if url==w.FCBGA_EQUIPMENT_SOURCES[0]:
                raise TimeoutError("blocked")
            return self.EN
        state,alerts=w.fcbga_equipment_update({},"2026-11-26",body,lambda *a:[])
        self.assertEqual(len(alerts),2)
        self.assertEqual(state["observations"]["equipment"]["reported_months"],30)
        self.assertEqual(state["observations"]["japanese_parts"]["reported_months"],6)
        self.assertEqual(state["seed_health"]["status"],"verified")
        self.assertEqual(len(state["seed_health"]["failed_sources"]),1)
        self.assertNotIn("components",state)
        self.assertNotIn("ubs_project_leadtime_baseline",state)
        before=json.loads(json.dumps(state))
        after,again=w.fcbga_equipment_update(state,"2026-11-27",body,lambda *a:[])
        self.assertEqual(again,[])
        self.assertEqual(state,before)
        self.assertEqual(after["seen_event_keys"],state["seen_event_keys"])

    def test_partial_lookup_retry_without_duplicate(self):
        def down(*args):
            raise TimeoutError("blocked")
        state,alerts=w.fcbga_equipment_update({},"2026-11-26",down,down)
        self.assertEqual(alerts,[])
        self.assertEqual(state["seen_event_keys"],[])
        self.assertEqual(state["seed_health"]["status"],"lookup_failed")
        self.assertEqual(state["followup_health"]["status"],"lookup_failed")
        partial,alerts=w.fcbga_equipment_update(state,"2026-11-26",
            lambda u:"Some FC-BGA substrate equipment lead times rose from 6 months to 30 months.",lambda *a:[])
        self.assertEqual(len(alerts),1)
        self.assertEqual(partial["seed_health"]["status"],"partial")
        recovered,alerts=w.fcbga_equipment_update(partial,"2026-11-26",lambda u:self.TF,lambda *a:[])
        self.assertEqual(len(alerts),1)
        self.assertIn("상류 부품",alerts[0])
        self.assertEqual(len(recovered["seen_event_keys"]),2)

    def test_followup_dates_hosts_changes_and_units(self):
        state,_=w.fcbga_equipment_update({},"2026-11-26",lambda u:self.KO,lambda *a:[])
        url="https://www.trendforce.com/news/2026/11/27/substrate-equipment-update/"
        self.assertFalse(w.fcbga_equipment_url("https://www.etnews.com/news/section.html","2026-11-27"))
        self.assertFalse(w.fcbga_equipment_url("https://evil.example/news/2026/11/27/substrate/","2026-11-27"))
        self.assertFalse(w.fcbga_equipment_url(url,"2026-11-26"))
        self.assertEqual(w.fcbga_equipment_url("https://www.etnews.com/20261127000352","2026-11-27")[0],"2026-11-27")
        feed=lambda *a:[{"link":url},{"link":url+"?utm_source=x"}]
        same,alerts=w.fcbga_equipment_update(state,"2026-11-27",lambda u:self.TF,feed)
        self.assertEqual(alerts,[])
        updated,alerts=w.fcbga_equipment_update(same,"2026-11-27",
            lambda u:"Some FC-BGA substrate equipment lead times rose from 30 months to 36 months.",feed)
        self.assertEqual(len(alerts),1)
        self.assertEqual(updated["observations"]["equipment"]["reported_months"],36)
        self.assertEqual(updated["observations"]["japanese_parts"]["reported_months"],6)
        _,again=w.fcbga_equipment_update(updated,"2026-11-28",
            lambda u:"Some FC-BGA substrate equipment lead times rose from 30 months to 36 months.",feed)
        self.assertEqual(again,[])
        next_url="https://www.etnews.com/20261128000352"
        updated,alerts=w.fcbga_equipment_update(updated,"2026-11-28",
            lambda u:"FC-BGA 기판. 일본산 부품이 과거 당장 구매 가능했으나 이제 8개월 기다려야 한다.",
            lambda *a:[{"link":next_url}])
        self.assertEqual(len(alerts),1)
        self.assertEqual(updated["observations"]["japanese_parts"]["reported_months"],8)
        self.assertEqual(updated["observations"]["equipment"]["reported_months"],36)



class UpstationProcurementTests(unittest.TestCase):
    BODY=('2026-11-03: HGX lead times, November 2026: the 8-12 week B300 band is gone for new orders. '
          'Suppliers said on 2026-10-16 that lead times had been 30-32 weeks since NVIDIA closed the quick-ship lane (first reported as ending in January 2027); '
          'NVIDIA quoted about 32 weeks for B300 and 20-22 weeks for B200 on 2026-10-13. '
          'NVIDIA has moved OEMs to about 50% upfront on GPU orders, so nothing is reserved without a deposit. '
          '2026-11-03: Price direction: a system builder reported large B200 and B300 price increases across the industry the week of 2026-10-22, and an OEM priced Q2 2027 B300 lots slightly higher on material costs. ')

    def test_exact_seed(self):
        state,alerts=w.upstation_update({},'2026-11-30',lambda u:self.BODY)
        self.assertEqual(len(alerts),1)
        self.assertEqual(len(state['history']),4)
        self.assertEqual(state['source_health']['status'],'checked')
        self.assertIn('8~12주 → 30~32주',alerts[0])
        self.assertIn('2027년 2분기',alerts[0])
        self.assertIn('약 50%',alerts[0])
        self.assertNotIn('components',state)
        after,again=w.upstation_update(state,'2026-12-01',lambda u:self.BODY)
        self.assertEqual(again,[])
        self.assertEqual(after['history'],state['history'])

    def test_failed_partial_recovery(self):
        def fail(u): raise TimeoutError()
        state,alerts=w.upstation_update({},'2026-11-30',fail)
        self.assertFalse(alerts)
        self.assertEqual(state['source_health']['status'],'lookup_failed')
        state,alerts=w.upstation_update(state,'2026-11-30',lambda u:self.BODY.split('2026-11-03: Price direction:')[0])
        self.assertEqual(len(state['history']),3)
        self.assertEqual(state['source_health']['status'],'partial')
        state,alerts=w.upstation_update(state,'2026-12-01',lambda u:self.BODY)
        self.assertEqual(len(state['history']),4)
        self.assertEqual(len(alerts),1)
        self.assertIn('가격 상승',alerts[0])
        self.assertNotIn('50%',alerts[0])

    def test_relay_and_changed_deposit(self):
        state,_=w.upstation_update({},'2026-11-30',lambda u:self.BODY)
        extra='2026-12-01: NVIDIA GPU order terms: NVIDIA now requires OEMs to pay about 50% upfront on GPU orders. '
        state,alerts=w.upstation_update(state,'2026-12-01',lambda u:self.BODY+extra)
        self.assertFalse(alerts)
        extra='2026-12-02: NVIDIA GPU order terms: NVIDIA now requires OEMs to pay about 60% upfront on GPU orders. '
        changed,alerts=w.upstation_update(state,'2026-12-02',lambda u:self.BODY+extra)
        self.assertIn('50% → 약 60%',alerts[0])
        self.assertEqual(changed['latest']['oem_deposit']['value']['pct'],60)
        _,alerts=w.upstation_update(changed,'2026-12-03',lambda u:self.BODY)
        self.assertFalse(alerts)

    def test_older_baseline_backfill_never_rolls_back(self):
        later="2026-12-01: NVIDIA GPU order terms: NVIDIA now requires OEMs to pay about 60% upfront on GPU orders."
        state,_=w.upstation_update({},"2026-12-01",lambda u:later)
        state,alerts=w.upstation_update(state,"2026-12-02",lambda u:self.BODY+later)
        self.assertEqual(len(state["history"]),5)
        self.assertEqual(state["latest"]["oem_deposit"]["value"]["pct"],60)
        self.assertIn("약 50%",alerts[0])

    def test_scope_and_conflict(self):
        body='2026-11-03: HGX lead times: Aivres asks OEMs to pay 25% upfront on GPU orders. NVIDIA has moved OEMs to about 50% upfront on GPU orders. NVIDIA has moved OEMs to about 75% upfront on GPU orders.'
        state,alerts=w.upstation_update({},'2026-11-30',lambda u:body)
        self.assertFalse(alerts)
        self.assertEqual(state['source_health']['conflicts'],1)
        body='2026-12-02: HGX lead times: NVIDIA has moved OEMs to about 50% upfront on GPU orders.'
        self.assertFalse(w.upstation_update({},'2026-11-30',lambda u:body)[1])


if __name__ == "__main__":
    unittest.main()
