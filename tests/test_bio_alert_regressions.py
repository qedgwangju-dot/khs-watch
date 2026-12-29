from __future__ import annotations

import datetime as dt
import hashlib
import pathlib
import sys
import unittest
import json
import os
import tempfile
from unittest.mock import patch
from unittest.mock import patch
import xml.etree.ElementTree as ET
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import bio_korean_guard_strict_v2 as guard
import bio_korean_guard as basic_guard
import bio_single_runner as bio_runner
import qlex_sc_conversion_watch as qlex_watch
import qlex_telegram_send as qlex_sender
import bio_korean_guard as base_korean_guard
import optogenetics_translation_watch as optogenetics
import jemperli_altb4_watch as jem_base
import jemperli_altb4_watch_v2 as jem
import qlex_wac_ir_watch_v2 as wac
import halozyme_legal_watch_v4 as halo


class BioAlertRegressionTests(unittest.TestCase):
    def _intismeran_receipt_fixture(self):
        import intismeran_program_guard as clinical_guard

        report = clinical_guard.REPORT_HEADER + "\n확인한 당일 중간분석 보고"
        report_hash = hashlib.sha256(report.encode("utf-8")).hexdigest()
        message_hash = hashlib.sha256("한국어 검증 후 실제 전송문".encode("utf-8")).hexdigest()
        event_keys = [clinical_guard.EVENT_005]
        state = {"initialized": True, "seen": ["old"], "intismeran_delivery_pending": {
            "status": "delivery_unconfirmed", "report_digest": message_hash,
            "acknowledged_ids": [123], "chunk_count": 1,
        }}
        pending = {
            "initialized": True, "seen": ["old", "new"], "recipient_verified": True,
            "telegram_message_ids": [123], "report_sha256": report_hash,
            "message_sha256": message_hash, "last_successful_message_sha256": message_hash,
            "verified_event_keys": event_keys, "verified_report_sha256": report_hash,
            "verified_clinical_events": {clinical_guard.EVENT_005: {
                "trial": clinical_guard.TRIAL_IDS["005"],
                "publication": clinical_guard.RECOVERY_DAY.isoformat(), "event": "interim_dfs_threshold",
            }},
        }
        proof = {"status": "confirmed", "recipient_verified": True, "message_ids": [123],
                 "report_sha256": report_hash, "message_sha256": message_hash,
                 "verified_event_keys": event_keys, "confirmed_at_kst": "2026-12-17T22:00:00+09:00"}
        return report, state, pending, proof

    def test_intismeran_receipt_binds_report_event_checkpoint_and_post_acknowledgments(self):
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            paths = [root / name for name in ("report.md", "pending.json", "proof.json", "state.json")]

            def write_fixture():
                report, state, pending, proof = self._intismeran_receipt_fixture()
                paths[0].write_text(report + "\n", encoding="utf-8")
                for path, payload in ((paths[1], pending), (paths[2], proof), (paths[3], state)):
                    path.write_text(json.dumps(payload), encoding="utf-8")
                return report, state, pending, proof

            write_fixture()
            self.assertEqual(bio_runner.verified_intismeran_receipt(*paths)["message_ids"], [123])
            for target, key, invalid in (
                ("proof", "message_ids", []), ("proof", "message_ids", [True]),
                ("proof", "message_ids", [0]), ("proof", "message_ids", [123, 123]),
                ("proof", "recipient_verified", "true"), ("proof", "report_sha256", "0" * 64),
                ("proof", "message_sha256", "0" * 64), ("proof", "verified_event_keys", []),
                ("pending", "telegram_message_ids", [124]), ("pending", "recipient_verified", False),
                ("pending", "last_successful_message_sha256", "0" * 64),
                ("pending", "verified_clinical_events", {}),
                ("reservation", "acknowledged_ids", []), ("reservation", "chunk_count", 2),
            ):
                with self.subTest(target=target, key=key, invalid=invalid):
                    _, state, pending, proof = write_fixture()
                    payload = {"proof": proof, "pending": pending,
                               "reservation": state["intismeran_delivery_pending"]}[target]
                    payload[key] = invalid
                    for path, value in ((paths[1], pending), (paths[2], proof), (paths[3], state)):
                        path.write_text(json.dumps(value), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        bio_runner.verified_intismeran_receipt(*paths)
            write_fixture()
            paths[0].write_text("보고서가 다른 내용으로 바뀜", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "digest"):
                bio_runner.verified_intismeran_receipt(*paths)
            write_fixture()
            paths[2].unlink()
            with self.assertRaisesRegex(ValueError, "unavailable"):
                bio_runner.verified_intismeran_receipt(*paths)

    def test_intismeran_runner_never_promotes_unconfirmed_or_mismatched_delivery(self):
        import io

        for outcome in ("confirmed", "confirmed_partial", "missing_proof", "wrong_message_ids", "sender_failed"):
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as temp:
                root = pathlib.Path(temp)
                data, out = root / "data", root / "out"
                data.mkdir()
                out.mkdir()
                report, state, pending, proof = self._intismeran_receipt_fixture()
                int_state = data / "intismeran_qlex_watch_state.json"
                int_state.write_text(json.dumps({"initialized": True, "seen": ["old"]}), encoding="utf-8")
                today = dt.datetime.now(bio_runner.KST).date().isoformat()
                heartbeat = data / "bio_watch_heartbeat.json"
                heartbeat.write_text(json.dumps({"status": "ok", "last_health_notice_date": today}), encoding="utf-8")

                def fake_run(cmd, timeout=240):
                    script = cmd[1]
                    if script == "scripts/intismeran_qlex_watch.py":
                        stamp = dt.datetime.now(bio_runner.KST).isoformat(timespec="seconds")
                        pending["last_registry_attempt_kst"] = stamp
                        pending["last_registry_check_kst"] = stamp
                        pending["last_attempt_health"] = {"news_succeeded": 35, "news_failed": 0,
                            "trial_failed": [], "issuer_list_verified": True,
                            "candidate_retry": {"deferred": 12 if outcome == "confirmed_partial" else 0},
                            "regulatory_priority": "no_new_verified_priority"}
                        (out / "intismeran_qlex_alert.md").write_text(report, encoding="utf-8")
                        (out / "intismeran_qlex_watch_state_pending.json").write_text(json.dumps(pending), encoding="utf-8")
                    elif script == "scripts/intismeran_structured_telegram_send.py":
                        int_state.write_text(json.dumps(state), encoding="utf-8")
                        if outcome != "missing_proof":
                            candidate = dict(proof)
                            if outcome == "wrong_message_ids":
                                candidate["message_ids"] = [124]
                            (out / "intismeran_structured_send_confirmed.json").write_text(json.dumps(candidate), encoding="utf-8")
                        return (2, "source body not verified") if outcome == "sender_failed" else (0, "sender exited")
                    elif script == "scripts/halozyme_legal_watch_v4.py":
                        (data / "halozyme_ptab_watch_state.json").write_text(json.dumps({"source_health": "ok"}), encoding="utf-8")
                    else:
                        name = pathlib.Path(script).stem
                        (out / f"{name}_state_pending.json").write_text(json.dumps({"initialized": True}), encoding="utf-8")
                    return 0, ""

                with (
                    patch.object(bio_runner, "ROOT", root), patch.object(bio_runner, "DATA", data),
                    patch.object(bio_runner, "OUT", out), patch.object(bio_runner, "HEARTBEAT", heartbeat),
                    patch.object(bio_runner, "verify_route", return_value=("offline-token", "-100", "test")),
                    patch.object(bio_runner, "run", side_effect=fake_run),
                    patch.object(bio_runner, "send_text", return_value=999),
                    patch("sys.stdout", new=io.StringIO()),
                ):
                    rc = bio_runner.main()
                hb = json.loads(heartbeat.read_text(encoding="utf-8"))
                saved = json.loads(int_state.read_text(encoding="utf-8"))
                if outcome in ("confirmed", "confirmed_partial"):
                    self.assertEqual(rc, 1 if outcome == "confirmed_partial" else 0)
                    self.assertEqual(hb["execution_status"], "ok")
                    self.assertEqual(hb["intismeran_source_coverage"]["status"], "partial" if outcome == "confirmed_partial" else "complete")
                    self.assertEqual(hb["intismeran_send_outcome"], "success")
                    self.assertTrue(hb["intismeran_state_persisted"])
                    self.assertEqual(hb["last_intismeran_telegram_message_ids"], [123])
                    self.assertEqual(saved["seen"], ["old", "new"])
                    self.assertNotIn("intismeran_delivery_pending", saved)
                else:
                    self.assertEqual(rc, 1)
                    self.assertEqual(hb["status"], "degraded")
                    self.assertEqual(hb["intismeran_send_outcome"], "failure")
                    self.assertFalse(hb["intismeran_state_persisted"])
                    self.assertEqual(saved["seen"], ["old"])
                    self.assertIn("intismeran_delivery_pending", saved)


    def test_intismeran_source_observation_is_independent_of_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "state.json"
            now = dt.datetime.now(bio_runner.KST)
            stamp = now.isoformat(timespec="seconds")
            health = {"news_succeeded": 35, "news_failed": 0, "trial_failed": [],
                      "issuer_list_verified": True, "candidate_retry": {"deferred": 12},
                      "regulatory_priority": "no_new_verified_priority"}
            state = {"last_registry_attempt_kst": stamp, "last_registry_check_kst": stamp,
                     "last_attempt_health": health}
            path.write_text(json.dumps(state))
            self.assertEqual(bio_runner.intismeran_scan_health(path, now)["status"], "partial")
            health["candidate_retry"]["deferred"] = 0
            path.write_text(json.dumps(state))
            self.assertEqual(bio_runner.intismeran_scan_health(path, now)["status"], "complete")
            self.assertEqual(bio_runner.intismeran_scan_health(path, now + dt.timedelta(minutes=1))["status"], "unverified")
            path.unlink()
            self.assertEqual(bio_runner.intismeran_scan_health(path, now)["status"], "unverified")

    def test_optogenetics_runs_independently_and_both_workflows_save_state(self):
        primary = (ROOT / ".github/workflows/bio-qlex-intismeran-watch.yml").read_text()
        fallback = (ROOT / ".github/workflows/qlex-sc-bio-fallback.yml").read_text()
        for workflow in (primary, fallback):
            self.assertIn("python scripts/bio_optogenetics_runner.py", workflow)
            self.assertIn("!cancelled() &&", workflow)
            self.assertIn("steps.bio_regressions.outcome == 'success'", workflow)
            self.assertIn("data/bio_optogenetics_run_health.json", workflow)
            self.assertIn("data/optogenetics_translation_watch_state.json", workflow)
        self.assertIn("steps.stale.outputs.run_opto == 'true'", fallback)
        self.assertIn("opto_age >= 25", fallback)
        self.assertIn('previous_status != "ok" and execution_status != "ok"', fallback)
        # Preserve explicit source-completeness failure after state persistence.
        self.assertGreater(primary.index("source_collection_health.py maplight-check"),
                           primary.index("Commit bio watch states"))

    def test_optogenetics_known_products_do_not_require_machine_translation(self):
        line = "- 망막 광유전학: MOGENRY 허가결정·RTx-015 후기임상 전환이 가장 가까운 상용화 검증 신호입니다."
        with patch.object(basic_guard, "translate_to_korean", side_effect=AssertionError("unexpected network translation")):
            self.assertEqual(guard.ensure_korean_text(line), line)

    def test_optogenetics_footer_passes_strict_guard_offline(self):
        rendered = optogenetics.render_alert([], [], [], [], [], [], [], dt.datetime(2026, 10, 11))
        with patch.object(basic_guard, "translate_to_korean", side_effect=AssertionError("unexpected network translation")):
            guarded = guard.ensure_korean_text(rendered)
        self.assertIn("MOGENRY·RTx-015/021·GS030·BS01·ZM-02·RV-001은 옵신", guarded)
        self.assertIn("MapLight(MPLT)", guarded)
        self.assertIn("미국 식품의약국(FDA)", guarded)
        self.assertEqual(basic_guard.general_english_words(guarded), [])

    def test_optogenetics_registered_trial_labels_remain_identifiable(self):
        # Keep the producer and strict sender in the same regression test so a new
        # company/program cannot silently recreate the production send failure.
        with patch.object(basic_guard, "translate_to_korean", side_effect=AssertionError("unexpected network translation")):
            for nct, meta in optogenetics.TRIALS.items():
                with self.subTest(nct=nct):
                    line = f"{meta['company']} · {meta['program']} · {nct}"
                    self.assertEqual(guard.ensure_korean_text(line), line)

    def test_optogenetics_press_and_registry_alerts_pass_strict_guard_offline(self):
        item = {
            "company": "Ray Therapeutics", "program": "RTx-015/RTx-021",
            "stage": "FDA RMAT", "meaning": "FDA 재생의료첨단치료제(RMAT) 지정",
            "published": "2026-10-10",
            "url": "https://raytherapeutics.com/example",
        }
        registry = {"trial_id": "jRCT2033240611", "changes": ["목표 환자수: 10 → 20"]}
        maplight = {
            "program": "ML-007C-MA", "stage": "FDA EOP2 완료",
            "meaning": "FDA와 후기임상·허가 경로가 실제로 조율된 단계 변화",
            "url": "https://ir.maplightrx.com/example",
        }
        rendered = optogenetics.render_alert(
            [item], [], [registry], [maplight], [], [], [], dt.datetime(2026, 10, 11)
        )
        with patch.object(basic_guard, "translate_to_korean", side_effect=AssertionError("unexpected network translation")):
            guarded = guard.ensure_korean_text(rendered)
        self.assertIn("레이 테라퓨틱스 · RTx-015/RTx-021", guarded)
        self.assertIn("발표일: 2026-10-10", guarded)
        self.assertIn("Restore Vision · RV-001 · jRCT2033240611", guarded)
        self.assertIn("광유전학·회로지도", guarded)

    def test_optogenetics_original_publication_date_cannot_be_missing_or_invented(self):
        title = "Ray Therapeutics Receives FDA RMAT Designation for RTx-015"
        url = "https://raytherapeutics.com/example"
        body = (
            f"<h1>{title}</h1>"
            "<p>Ray Therapeutics announced that the FDA granted regenerative medicine "
            "advanced therapy designation to RTx-015 for its ongoing clinical development.</p>"
        )
        for metadata in (
            "",
            '<meta property="article:modified_time" content="2026-10-10T08:00:00Z">',
            '<script type="application/ld+json">{"dateModified":"2026-10-10"}</script>',
            '<meta property="article:published_time" content="2026-02-30">',
        ):
            with self.subTest(metadata=metadata):
                with self.assertRaisesRegex(ValueError, "original publication date unavailable"):
                    optogenetics.press_detail_fields(metadata + body, url, title)
        conflict = (
            '<meta property="article:published_time" content="2026-10-10T08:00:00Z">'
            '<script type="application/ld+json">{"datePublished":"2026-10-09"}</script>'
        )
        with self.assertRaisesRegex(ValueError, "conflicting original publication dates"):
            optogenetics.press_detail_fields(conflict + body, url, title)

    def test_identifier_allowlist_does_not_scrub_inside_english_words(self):
        self.assertEqual(basic_guard.general_english_words("cost dose host ecosystem"),
                         ["cost", "dose", "host", "ecosystem"])
        protected, mapping = basic_guard.protect_identifiers("cost dose host ecosystem")
        self.assertEqual(protected, "cost dose host ecosystem")
        self.assertEqual(mapping, {})

    def test_identifiers_accept_korean_particles_but_not_english_suffixes(self):
        line = "MOGENRY는 RTx-015와 FDA가 확인"
        protected, mapping = basic_guard.protect_identifiers(line)
        self.assertNotIn("MOGENRY", protected)
        self.assertNotIn("RTx-015", protected)
        self.assertNotIn("FDA", protected)
        self.assertEqual(basic_guard.restore_identifiers(protected, mapping), line)
        self.assertEqual(basic_guard.scrub_identifiers("MOGENRYextra prefixMOGENRY"),
                         "MOGENRYextra prefixMOGENRY")

    def test_unknown_optogenetics_names_and_generic_english_still_blocked(self):
        lines = (
            "- 후보: RTx-999 신규 임상",
            "- 후보: MOGENRYextra 신규 임상",
            "- 후보: UnknownCompany 신규 임상",
            "- 설명: MOGENRY cost dose host",
            "- 설명: MOGENRY treatment remains experimental",
        )
        with patch.object(basic_guard, "translate_to_korean", side_effect=lambda text: text):
            for line in lines:
                with self.subTest(line=line):
                    with self.assertRaisesRegex(RuntimeError, "한국어 송출 검증 실패"):
                        guard.ensure_korean_text(line)

    def test_optogenetics_japanese_prose_still_blocked(self):
        with patch.object(basic_guard, "translate_to_korean", side_effect=lambda text: text):
            with self.assertRaisesRegex(RuntimeError, "한국어 송출 검증 실패"):
                guard.ensure_korean_text("MOGENRY 日本語の説明")

    def test_optogenetics_explanatory_terms_are_translated_not_allowlisted(self):
        self.assertEqual(basic_guard.apply_common_replacements("opsin optogenetics Fast Track"),
                         "옵신 광유전학 신속심사")
        self.assertEqual(basic_guard.general_english_words("opsin optogenetics Fast Track"),
                         ["opsin", "optogenetics", "Fast", "Track"])

    def test_jemperli_canada_cross_source_dedupes_to_one_event(self):
        a = jem_base.Item(
            "Google News",
            "GSK's Jemperli accepted for review by Health Canada for dMMR/MSI-H locally advanced rectal cancer",
            "https://markets.ft.com/example",
            "Thu, 24 Sep 2026 12:00:00 GMT",
        )
        b = jem_base.Item(
            "Google News",
            "Santé Canada accepte d'examiner la présentation de GSK concernant Jemperli pour le cancer du rectum",
            "https://www.lesaffaires.com/example",
            "Thu, 24 Sep 2026 13:00:00 GMT",
            "Jemperli dostarlimab Health Canada Project Orbis rectal cancer accepted for review",
        )
        self.assertEqual(jem.event_key(a), jem.CANADA_EVENT_KEY)
        self.assertEqual(jem.event_key(b), jem.CANADA_EVENT_KEY)
        self.assertEqual(jem.event_key(a), jem.event_key(b))

    def test_jemperli_fda_and_sc_events_use_distinct_verified_keys(self):
        fda = jem_base.Item(
            "GSK 공식",
            "Jemperli dostarlimab approved in US for MSI-H/dMMR locally advanced rectal cancer by FDA",
            jem.FDA_APPROVAL_URL, "Mon, 19 Oct 2026 14:00:00 GMT",
        )
        sc = jem_base.Item(
            "ClinicalTrials.gov 공식",
            "Jemperli subcutaneous SAPPHIRE NCT07860450 trial registration",
            jem.SAPPHIRE_URL, "Tue, 06 Oct 2026 12:00:00 GMT",
        )
        self.assertTrue(jem.is_fda_approved_rectal(fda))
        self.assertTrue(jem.is_sc_sapphire(sc))
        self.assertEqual(jem.event_key(fda), jem.FDA_APPROVAL_EVENT)
        self.assertEqual(jem.event_key(sc), jem.SAPPHIRE_EVENT)
        self.assertNotEqual(jem.event_key(fda), jem.event_key(sc))
        self.assertNotEqual(jem.event_key(fda), jem_base.digest("jemperli|us|rectal|approved"))
        self.assertTrue(jem.is_recent(sc))
        self.assertIn("자궁내막암", jem.build_item_summary(sc))
        self.assertIn("정맥주사", jem.build_item_summary(fda))

    def test_jemperli_fda_recovery_removes_only_untransmitted_key_once(self):
        with tempfile.TemporaryDirectory() as td:
            state_path = pathlib.Path(td) / "jemperli.json"
            state_path.write_text(json.dumps({
                "initialized": True, "dedupe_version": 4,
                "seen_event_keys": [jem.FDA_APPROVAL_EVENT, jem.CURRENT_EVENT_KEY, "keep-older"]
            }), encoding="utf-8")
            with patch.object(jem_base, "STATE", state_path):
                jem.migrate_state_once()
                state = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertNotIn(jem.FDA_APPROVAL_EVENT, state["seen_event_keys"])
                self.assertIn("keep-older", state["seen_event_keys"])
                self.assertTrue(state["fda_approval_ack_repair_20261020"])
                state["seen_event_keys"].append(jem.FDA_APPROVAL_EVENT)
                state_path.write_text(json.dumps(state), encoding="utf-8")
                jem.migrate_state_once()
                again = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertIn(jem.FDA_APPROVAL_EVENT, again["seen_event_keys"])

    def test_sapphire_identifier_passes_sender_without_general_english_exception(self):
        with patch.object(base_korean_guard, "translate_to_korean",
                          side_effect=AssertionError("unexpected translation network")):
            rendered = guard.ensure_korean_text(
                "- 임상: SAPPHIRE · Jemperli · NCT07860450 · 피하주사 등록"
            )
            self.assertIn("SAPPHIRE", rendered)
            self.assertEqual(base_korean_guard.general_english_words(rendered), [])

    def test_jemperli_preapproval_language_cannot_advance_regulatory_stage(self):
        old = jem_base.Item(
            "GSK 공식",
            "Jemperli priority review for rectal cancer; if approved may avoid surgery",
            jem_base.CURRENT_GSK_URL,
            "Mon, 24 Aug 2026 12:00:00 GMT",
        )
        self.assertFalse(jem.is_fda_approved_rectal(old))
        self.assertEqual(jem._stage(old), "priority_review")
        self.assertNotEqual(jem.event_key(old), jem.FDA_APPROVAL_EVENT)

    def test_jemperli_unmatched_articles_do_not_mark_new_events_delivered(self):
        source = (ROOT / "scripts" / "jemperli_altb4_watch.py").read_text(encoding="utf-8")
        self.assertIn("if ekey in seen_events:", source)
        self.assertNotIn("if item.key in seen or ekey in seen_events:", source)
        self.assertIn("if len(new_items) >= 5:", source)
        self.assertIn("summaries = [build_item_summary(x) for x in new_items]", source)

    def test_jemperli_telegram_message_ids_are_kept_as_evidence(self):
        source = (ROOT / "scripts" / "bio_single_runner.py").read_text(encoding="utf-8")
        self.assertIn('"last_jemperli_telegram_message_ids"', source)
        self.assertIn('hb["last_jemperli_telegram_message_ids"] = ids', source)

    def test_jemperli_generic_unclassified_repost_is_blocked(self):
        item = jem_base.Item(
            "Google News",
            "Jemperli regulatory update",
            "https://example.com/repost",
            "Fri, 25 Sep 2026 00:00:00 GMT",
            "Jemperli FDA regulatory update",
        )
        self.assertTrue(jem_base.is_relevant(item))
        self.assertEqual(jem._stage(item), "material")
        self.assertFalse(jem.is_relevant(item))

    def test_bio_sources_and_esmo_are_korean_without_network(self):
        report = "- 출처: Bing News\n- 출처: Google News\n- 발표: ESMO Congress\n- 학회: ESMO"
        with patch.object(base_korean_guard, "translate_to_korean", side_effect=AssertionError("unexpected translation network")):
            converted = guard.ensure_korean_text(report)
        self.assertIn("- 출처: Bing 뉴스", converted)
        self.assertIn("- 출처: Google 뉴스", converted)
        self.assertIn("- 발표: ESMO 학회", converted)
        self.assertIn("- 학회: ESMO", converted)

    def test_bio_oncology_stage_labels_are_not_blocked(self):
        report = "- 임상: IIB~IV기 흑색종 대상\n- 병기: IIIA, IIIB, IIIC\n- 평가: ESMO"
        with patch.object(base_korean_guard, "translate_to_korean", side_effect=AssertionError("unexpected translation network")):
            converted = guard.ensure_korean_text(report)
        self.assertIn("IIB~IV기", converted)
        self.assertIn("IIIA, IIIB, IIIC", converted)
        self.assertIn("ESMO", converted)

    def test_bio_unknown_general_english_still_fails_closed(self):
        with patch.object(base_korean_guard, "translate_to_korean", side_effect=RuntimeError("translation unavailable")):
            with self.assertRaises(RuntimeError):
                guard.ensure_korean_text("- 설명: unknownuntranslatedgeneralword")


    def test_safe_getme_retries_without_exposing_token_or_sendmessage(self):
        import urllib.error
        with patch.object(qlex_sender.urllib.request, "urlopen",
                          side_effect=urllib.error.URLError("connection reset")) as mocked, \
             patch.object(qlex_sender.time, "sleep", return_value=None) as delays:
            with self.assertRaisesRegex(RuntimeError, "getMe connectivity failure before sending") as caught:
                qlex_sender.get_bot_identity("offline-token")
            self.assertNotIn("offline-token", str(caught.exception))
            self.assertEqual(mocked.call_count, 3)
            self.assertEqual(delays.call_count, 2)

    def test_wac_ambiguous_post_marker_blocks_resend_until_checkpoint_confirmed(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = pathlib.Path(directory)
            report = folder / "qlex_wac_ir_alert.md"
            report.write_text("월간 WAC 10월", encoding="utf-8")
            (folder / "qlex_wac_ir_watch_state_pending.json").write_text(
                json.dumps({"last_post_id":361, "last_post_url":"https://t.me/alteogenIR/361"}),
                encoding="utf-8")
            qlex_sender.mark_wac_delivery_uncertain(report, [], 1)
            uncertain = json.loads((folder / "qlex_wac_delivery_uncertain.json").read_text(encoding="utf-8"))
            self.assertEqual(uncertain["post_id"], 361)
            self.assertEqual(uncertain["status"], "unconfirmed")
            self.assertNotIn("token", json.dumps(uncertain).lower())
            data = folder / "data"
            data.mkdir()
            (data / "qlex_wac_ir_watch_state.json").write_text(json.dumps({"last_post_id":328}), encoding="utf-8")
            (data / "qlex_wac_delivery_uncertain.json").write_text(json.dumps(uncertain), encoding="utf-8")
            with patch.object(bio_runner, "DATA", data):
                self.assertEqual(bio_runner.unresolved_wac_delivery()["post_id"], 361)
                (data / "qlex_wac_ir_watch_state.json").write_text(json.dumps({"last_post_id":361}), encoding="utf-8")
                self.assertEqual(bio_runner.unresolved_wac_delivery(), {})
                self.assertFalse((data / "qlex_wac_delivery_uncertain.json").exists())

    def test_telegram_response_confirms_correct_numeric_or_username_route(self):
        self.assertTrue(qlex_sender.correct_destination("-1001234", {"chat":{"id":-1001234}}))
        self.assertFalse(qlex_sender.correct_destination("-1001234", {"chat":{"id":-1001235}}))
        self.assertTrue(qlex_sender.correct_destination("@confirmed_name", {"chat":{"username":"Confirmed_Name"}}))
        self.assertFalse(qlex_sender.correct_destination("@wrong", {"chat":{"username":"Correct"}}))
        self.assertFalse(qlex_sender.correct_destination("invalid", {"chat":{"id":123}}))

    def test_bio_message_ids_require_real_sender_acknowledgment(self):
        self.assertEqual(bio_runner.confirmed_telegram_ids(
            "telegram_delivery_confirmed=true bot=@sample message_ids=[170, 171]"), [170, 171])
        self.assertEqual(bio_runner.confirmed_telegram_ids(
            "telegram_delivery_confirmed=false message_ids=[170]"), [])
        self.assertEqual(bio_runner.confirmed_telegram_ids("message_ids=[170]"), [])
        self.assertEqual(bio_runner.confirmed_telegram_ids(
            "telegram_delivery_confirmed=true message_ids=[0]"), [])
        self.assertEqual(bio_runner.confirmed_telegram_ids(
            "telegram_delivery_confirmed=true message_ids=[]"), [])

    def test_bio_delivery_error_signature_is_stable_and_specific(self):
        example = (
            'Traceback (most recent call last):\n'
            '  File "/home/runner/a.py", line 17, in main\n'
            'RuntimeError: 한국어 송출 검증 실패 — 일반 영어/일본어 설명어가 남아 있음: Bing, News'
        )
        self.assertEqual(
            bio_runner.concise_delivery_error(example),
            "RuntimeError: 한국어 송출 검증 실패 — 일반 영어/일본어 설명어가 남아 있음: Bing, News",
        )

    def test_optional_wac_quarantine_file_does_not_break_state_commit(self):
        for workflow_path in (
            ".github/workflows/bio-qlex-intismeran-watch.yml",
            ".github/workflows/qlex-sc-bio-fallback.yml",
        ):
            text = (ROOT / workflow_path).read_text(encoding="utf-8")
            self.assertIn("data/qlex_wac_delivery_uncertain.json", text)
            self.assertNotIn('git add "${files[@]}" 2>/dev/null || true', text)
            self.assertIn('git add -A -- "$file"', text)
            self.assertIn('git ls-files --error-unmatch "$file"', text)
            self.assertIn('rm -f "$file"', text)

    def test_watchdog_does_not_repeat_primary_failure_notice(self):
        source = (ROOT / ".github/workflows/qlex-sc-bio-fallback.yml").read_text(encoding="utf-8")
        primary = (ROOT / ".github/workflows/bio-qlex-intismeran-watch.yml").read_text(encoding="utf-8")
        self.assertIn("failure() && steps.stale.outputs.previous_status == 'ok'", source)
        self.assertIn("bio_watchdog_failure_notice=skipped_existing_primary_notice", source)
        for workflow in (source, primary):
            self.assertIn("group: bio-qlex-intismeran-watch", workflow)
            self.assertIn("cancel-in-progress: false", workflow)

    def test_regulatory_identifiers_render_korean_first(self):
        rendered = guard.ensure_korean_text(
            "GSK Jemperli sBLA FDA EMA PDUFA Project Orbis"
        )
        required = (
            "추가 생물학적 제제 허가 신청(sBLA)",
            "미국 식품의약국(FDA)",
            "유럽의약품청(EMA)",
            "허가 결정 예정일(PDUFA)",
            "국제 공동심사 프로그램(Project Orbis)",
        )
        for phrase in required:
            self.assertIn(phrase, rendered)


    def test_qlex_kr_reimbursement_separate_from_conversion_and_receipt_gate(self):
        day = dt.date(2026, 12, 29)
        notice = "보건복지부 고시 제2026-285호 약제 급여 목록 및 급여 상한금액표를 다음과 같이 개정 발령합니다. 2026년 12월 28일"
        msd = ("한국MSD는 키트루다 피하주사가 보건복지부 고시에 따라 내년 1월1일부터 "
               "13개 암종 19개 적응증에서 건강보험 급여가 적용된다고 밝혔다. 기존 정맥주사와 동일한 급여 기준.")
        price = "키트루다 피하주사 상한금액 420만1112원, 840만2224원."
        mapping = {qlex_watch.KR_NOTICE_URL: notice, qlex_watch.KR_MSD_NEWS: msd,
                   qlex_watch.KR_PRICE_NEWS: price, qlex_watch.KR_SECOND_PRICE_NEWS: price}
        with patch.object(qlex_watch, "fetch", side_effect=lambda url, **kw: mapping[url]):
            rows, status = qlex_watch.kr_initial_reimbursement({}, day)
        self.assertEqual(status, "initial_verified")
        self.assertEqual(rows[0]["key"], qlex_watch.KR_EVENT_ID)
        self.assertEqual(rows[0]["effective"], "2027-01-01")
        self.assertIn("420만 1,112원", "\n".join(rows[0]["lines"]))
        self.assertIn("첨부표 직접 확인 전", "\n".join(rows[0]["lines"]))
        self.assertIsNone(qlex_watch.parse_kr_coverage(msd.replace("내년 1월1일부터", "내년부터"), day))
        self.assertIsNone(qlex_watch.parse_kr_coverage("급여등재 신청 " + msd, day))
        self.assertIsNone(qlex_watch.parse_kr_coverage(msd.replace("피하주사", "정맥주사"), day))
        with patch.object(qlex_watch, "fetch", side_effect=TimeoutError()):
            self.assertEqual(qlex_watch.kr_initial_reimbursement({}, day),
                             ([], "initial_notice_or_product_scope_unverified"))
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            state = {"dedupe_version": qlex_watch.DEDUPE_VERSION,
                     "seen_regulatory_events": [qlex_watch.EU_MIBC_REGULATORY_EVENT_ID, qlex_watch.CMS_2029_FINAL_RULE_ID],
                     "last_conversion": 10.5, "last_qlex_sales_m": 830}
            with patch.object(qlex_watch, "OUT", root), patch.object(qlex_watch, "PENDING", root / "pending.json"), \
                 patch.object(qlex_watch, "ALERT", root / "alert.md"), patch.object(qlex_watch, "STATUS", root / "status.md"), \
                 patch.object(qlex_watch, "cms_final_rule_signal", return_value=(False, "previously_delivered")):
                qlex_watch.check([], state, (rows, status))
                pending = json.loads(qlex_watch.PENDING.read_text())
                self.assertNotIn(qlex_watch.KR_EVENT_ID, state["seen_regulatory_events"])
                self.assertIn(qlex_watch.KR_EVENT_ID, pending["seen_regulatory_events"])
                self.assertEqual(pending["last_conversion"], 10.5)
                self.assertEqual(pending["last_qlex_sales_m"], 830)
                report = qlex_watch.ALERT.read_text()
                self.assertIn("2027-01-01", report)
                with patch.object(basic_guard, "translate_to_korean", side_effect=AssertionError("network translation")):
                    guard.ensure_korean_text(report)
                qlex_watch.ALERT.unlink()
                qlex_watch.check([], pending, (rows, status))
                self.assertFalse(qlex_watch.ALERT.exists())
        with patch.object(qlex_watch, "fetch", side_effect=AssertionError("already delivered")):
            self.assertEqual(qlex_watch.kr_initial_reimbursement({"seen_regulatory_events": [qlex_watch.KR_EVENT_ID]}, day),
                             ([], "previously_delivered"))

    def test_qlex_new_eu_mibc_approval_is_distinct_from_june_approval(self):
        old = dt.datetime(2026, 10, 21, 10, 44, tzinfo=dt.timezone.utc)
        new = dt.datetime(2026, 10, 21, 10, 46, tzinfo=dt.timezone.utc)
        self.assertFalse(qlex_watch.eu_mibc_approval_due({}, old))
        self.assertTrue(qlex_watch.eu_mibc_approval_due({}, new))
        self.assertFalse(qlex_watch.eu_mibc_approval_due({
            "seen_regulatory_events": [qlex_watch.EU_MIBC_REGULATORY_EVENT_ID]
        }, new))
        self.assertIn("CISPLATIN_ALL", qlex_watch.EU_MIBC_REGULATORY_EVENT_ID)

    def test_qlex_eu_mibc_brand_identifiers_pass_strict_sender_without_external_translation(self):
        # 공식 제품·임상 식별자는 보존하고, 일반 영어 설명어 차단 정책은 유지한다.
        from bio_korean_guard_strict_v2 import ensure_korean_text
        from qlex_telegram_send import normalize_alert_language
        report = "\n".join(qlex_watch.eu_mibc_regulatory_lines())
        with patch.object(basic_guard, "translate_to_korean",
                          side_effect=AssertionError("외부 번역 요청 금지 — 문구는 이미 한국어")):
            rendered = ensure_korean_text(normalize_alert_language(report))
        for ident in ("Padcev", "KEYNOTE-B15", "EV-304", "MIBC", "EP622", "MDASE"):
            self.assertIn(ident, rendered)
        self.assertIn("**2026년 10월 21일**", rendered)
        for original_url in (
            qlex_watch.EU_MIBC_MERCK_URL,
            qlex_watch.EU_MIBC_EMA_URL,
            qlex_watch.EU_MIBC_EUROPE_INJUNCTION_URL,
        ):
            self.assertIn(original_url, rendered)
        self.assertNotIn("유럽의약품청(EMA).europa", rendered)

    def test_bio_regulatory_source_urls_are_never_modified_by_korean_normalization(self):
        lines = (
            "- 원문: https://www.ema.europa.eu/en/medicines/human/variation/keytruda-1",
            "- 원문: https://www.fda.gov/drugs",
            "https://www.ema.europa.eu/en/medicines/human/variation/keytruda-1",
        )
        for line in lines:
            self.assertEqual(guard.ensure_korean_text(line), line)
        self.assertEqual(guard.ensure_korean_text("FDA 승인"), "미국 식품의약국(FDA) 승인")

    def test_qlex_eu_mibc_alert_contains_bold_dated_legal_gate(self):
        rendered = qlex_sender.render_html("\n".join(qlex_watch.eu_mibc_regulatory_lines()))
        for date in ("2026년 6월 24일", "2026년 9월 17일", "2026년 10월 7일", "2026년 10월 21일"):
            self.assertIn("<b>" + date + "</b>", rendered)
        self.assertIn("이번 허가만으로 원화 매출이나 마일스톤 확정액을 만들지 않습니다", rendered)
        self.assertIn("위험비 0.53", rendered)
        self.assertIn("금지명령의 집행정지·취소가 아닙니다", rendered)

    def test_qlex_eu_mibc_alert_uses_existing_pending_state_until_delivery(self):
        # 원래 QLEX의 pending->Telegram message_id->state 승격 경로를 그대로 이용한다.
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            with patch.object(qlex_watch, "OUT", root), \
                patch.object(qlex_watch, "PENDING", root / "pending.json"), \
                patch.object(qlex_watch, "ALERT", root / "alert.md"), \
                patch.object(qlex_watch, "STATUS", root / "status.md"), \
                patch.object(qlex_watch, "eu_mibc_approval_due", return_value=True), \
                patch.object(qlex_watch, "cms_final_rule_signal", return_value=(False, "previously_delivered")):
                state = {"dedupe_version": qlex_watch.DEDUPE_VERSION, "seen_fingerprints": [],
                         "seen_story_keys": [], "seen_semantic_keys": []}
                qlex_watch.check([], state)
                self.assertTrue((root / "alert.md").exists())
                self.assertIn("<b>2026년 10월 21일</b>", qlex_sender.render_html((root / "alert.md").read_text(encoding="utf-8")))
                pending = json.loads((root / "pending.json").read_text(encoding="utf-8"))
                self.assertEqual(pending["seen_regulatory_events"], [qlex_watch.EU_MIBC_REGULATORY_EVENT_ID])
                (root / "alert.md").unlink()
                # 재진입에서 이미 배송된 상태를 사용하면 중복 보고를 만들지 않는다.
                with patch.object(qlex_watch, "eu_mibc_approval_due", return_value=False):
                    qlex_watch.check([], pending)
                self.assertFalse((root / "alert.md").exists())




    def test_qlex_prior_false_conversion_correction_delivered_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            old = {
                "dedupe_version": qlex_watch.DEDUPE_VERSION,
                "seen_fingerprints": [],
                "seen_story_keys": [qlex_watch.QLEX_FALSE_CONVERSION_SOURCE_STORY_KEY],
                "seen_semantic_keys": [],
                "seen_regulatory_events": [qlex_watch.CMS_2029_FINAL_RULE_ID, qlex_watch.EU_MIBC_REGULATORY_EVENT_ID],
                "last_cms_policy_event_date": "2026-11-05",
            }
            with patch.object(qlex_watch, "OUT", root), patch.object(qlex_watch, "PENDING", root / "pending.json"), \
                 patch.object(qlex_watch, "ALERT", root / "alert.md"), patch.object(qlex_watch, "STATUS", root / "status.md"), \
                 patch.object(qlex_watch, "cms_final_rule_signal", return_value=(False, "previously_delivered")):
                qlex_watch.check([], old)
                rendered = (root / "alert.md").read_text(encoding="utf-8")
                self.assertIn("주가 하락률", rendered)
                self.assertIn("잘못된 해석", rendered)
                self.assertIn("14.0%", rendered)
                self.assertNotIn("QLEX 전환·채택 수치 16.0%", rendered)
                pending = json.loads((root / "pending.json").read_text(encoding="utf-8"))
                self.assertIn(qlex_watch.QLEX_FALSE_CONVERSION_CORRECTION, pending["seen_operational_corrections"])
                self.assertNotIn("seen_operational_corrections", old)
                self.assertIn(qlex_watch.QLEX_FALSE_CONVERSION_SOURCE_STORY_KEY, old["seen_story_keys"])
                (root / "alert.md").unlink()
                qlex_watch.check([], pending)
                self.assertFalse((root / "alert.md").exists())
                with patch.object(base_korean_guard, "translate_to_korean", side_effect=AssertionError("no external translate")):
                    self.assertEqual(guard.ensure_korean_text(rendered).strip(), rendered.strip())

    def test_qlex_stock_drop_is_never_drug_conversion(self):
        for title in (
            "알테오젠, 키트루다SC 특허 분쟁 우려에 주가 14% 급락",
            "알테오젠 주가 16% 폭락...美 약가 인하 우려",
            "Alteogen stock plunges 23.94% on Keytruda SC policy change",
        ):
            with self.subTest(title=title):
                item = qlex_watch.Item(
                    "Bing News", title, "https://example.com/stock",
                    text="알테오젠의 키트루다SC 제형 전환 기술과 로열티 전망이 시장에서 논의됐다.",
                )
                self.assertIsNone(qlex_watch.conversion_pct(item.full))
                self.assertFalse(qlex_watch.relevant(item))

    def test_qlex_true_conversion_and_revenue_still_detected(self):
        samples = (
            ("Keytruda Qlex gross-sales conversion rate rose to 10.5%", 10.5),
            ("키트루다 큐렉스 채택률 23.5% 기록", 23.5),
            ("KEYTRUDA QLEX achieved 32% adoption rate in the reported quarter", 32.0),
        )
        for title, expected in samples:
            with self.subTest(title=title):
                item = qlex_watch.Item("Google News", title, "https://example.com/usage")
                self.assertEqual(qlex_watch.conversion_pct(item.full), expected)
                self.assertTrue(qlex_watch.relevant(item))
        self.assertTrue(qlex_watch.relevant(qlex_watch.Item(
            "Merck 공식", "Keytruda Qlex sales reached $830 million", "https://example.com/merck"
        )))

    def test_qlex_news_batch_overflow_not_marked_sent_before_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            items = [
                qlex_watch.Item("Bing News", f"KEYTRUDA QLEX adoption rate {10+i}%",
                                f"https://example.com/adoption/{i}") for i in range(7)
            ]
            state = {"dedupe_version": qlex_watch.DEDUPE_VERSION,
                     "seen_fingerprints": [], "seen_story_keys": [], "seen_semantic_keys": [],
                     "seen_regulatory_events": [qlex_watch.EU_MIBC_REGULATORY_EVENT_ID,
                       qlex_watch.CMS_2029_FINAL_RULE_ID]}
            with patch.object(qlex_watch, "OUT", root), patch.object(qlex_watch, "PENDING", root / "pending.json"), \
                 patch.object(qlex_watch, "ALERT", root / "alert.md"), patch.object(qlex_watch, "STATUS", root / "status.md"), \
                 patch.object(qlex_watch, "cms_final_rule_signal", return_value=(False,"previously_delivered")):
                qlex_watch.check(items, state)
                pending = json.loads((root / "pending.json").read_text(encoding="utf-8"))
                self.assertEqual(len(pending["seen_fingerprints"]), 6)
                self.assertNotIn(items[6].fingerprint, pending["seen_fingerprints"])
                self.assertNotIn(items[6].story_key, pending["seen_story_keys"])
                self.assertNotIn(items[6].semantic_key, pending["seen_semantic_keys"])
                self.assertNotIn(items[0].fingerprint, state["seen_fingerprints"])

    def test_korean_guard_normalizes_known_hanja_and_preserves_real_japanese_check(self):
        with patch.object(base_korean_guard, "translate_to_korean", side_effect=AssertionError("no translation for common shorthand")):
            line = "알테오젠 주가 16% 폭락...美 약가 인하 우려"
            self.assertEqual(guard.ensure_korean_text(line),
                             "알테오젠 주가 16% 폭락...미국 약가 인하 우려")
            self.assertFalse(base_korean_guard.has_japanese("美"))
            self.assertTrue(base_korean_guard.has_japanese("日本語の説明"))
            self.assertFalse(base_korean_guard.has_japanese("日本語"))
        self.assertIn("美", base_korean_guard.untranslated_hanja("美"))

    def test_identifier_markers_survive_translation_spacing_or_block_delivery(self):
        restored = base_korean_guard.restore_identifiers(
            "알테오젠 【고유명 46】 공급", {"【고유명46】": "ALT-B4"}
        )
        self.assertEqual(restored, "알테오젠 ALT-B4 공급")
        with self.assertRaisesRegex(RuntimeError, "보존 표식"):
            base_korean_guard.restore_identifiers("알테오젠 【고유명 99】 공급", {})
        with self.assertRaisesRegex(RuntimeError, "보존 표식"):
            guard.ensure_korean_text("알테오젠 【고유명 99】 공급")

    def test_cms_final_rule_korean_sender_identifiers_remain_readable(self):
        lines = qlex_watch.cms_final_rule_lines()
        for line in lines:
            self.assertEqual(guard.ensure_korean_text(line), line, line)
        self.assertIn("2029년", "\n".join(lines))

    def test_cms_final_rule_requires_exact_official_final_source(self):
        old = {"seen_regulatory_events": []}
        good = (
            "Medicare Drug Price Negotiation Program and Medicare Prescription Drug Benefit Program "
            "Final Rule (CMS-4215-F) Nov 05, 2026. Initial price applicability year 2029. "
            "Hyaluronidase in a new formulation, active ingredient and same NDA/BLA holder."
        )
        with patch.object(qlex_watch, "fetch", return_value=good):
            self.assertEqual(qlex_watch.cms_final_rule_signal(old), (True, "official_final_verified"))
        with patch.object(qlex_watch, "fetch", return_value="2029 proposal hyaluronidase"):
            self.assertEqual(qlex_watch.cms_final_rule_signal(old)[0], False)
        with patch.object(qlex_watch, "fetch", side_effect=TimeoutError):
            self.assertEqual(qlex_watch.cms_final_rule_signal(old)[1], "official_fetch_failed:TimeoutError")
        with patch.object(qlex_watch, "fetch", side_effect=AssertionError("already sent")):
            self.assertEqual(qlex_watch.cms_final_rule_signal({
                "seen_regulatory_events": [qlex_watch.CMS_2029_FINAL_RULE_ID],
            }), (False, "previously_delivered"))

    def test_cms_alert_state_advances_only_in_pending_until_telegram_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            initial = {"dedupe_version": qlex_watch.DEDUPE_VERSION,
                       "seen_fingerprints": [], "seen_story_keys": [], "seen_semantic_keys": [],
                       "seen_regulatory_events": [qlex_watch.EU_MIBC_REGULATORY_EVENT_ID]}
            with patch.object(qlex_watch, "OUT", root), patch.object(qlex_watch, "PENDING", root / "pending.json"), \
                patch.object(qlex_watch, "ALERT", root / "alert.md"), patch.object(qlex_watch, "STATUS", root / "status.md"), \
                patch.object(qlex_watch, "cms_final_rule_signal", return_value=(True, "official_final_verified")):
                qlex_watch.check([], initial)
                alert = (root / "alert.md").read_text(encoding="utf-8")
                self.assertIn("CMS-4215-F", alert)
                self.assertIn("2029년", alert)
                self.assertIn("확정된 것은 대상 선정 기준", alert)
                self.assertNotIn(qlex_watch.CMS_2029_FINAL_RULE_ID, initial["seen_regulatory_events"])
                pending = json.loads((root / "pending.json").read_text(encoding="utf-8"))
                self.assertIn(qlex_watch.CMS_2029_FINAL_RULE_ID, pending["seen_regulatory_events"])
                self.assertIn(qlex_watch.EU_MIBC_REGULATORY_EVENT_ID, pending["seen_regulatory_events"])
                (root / "alert.md").unlink()
                with patch.object(qlex_watch, "cms_final_rule_signal", return_value=(False, "previously_delivered")):
                    qlex_watch.check([], pending)
                self.assertFalse((root / "alert.md").exists())

    def test_cms_official_source_failure_does_not_mark_regulatory_event_sent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            old = {"dedupe_version": qlex_watch.DEDUPE_VERSION,
                   "seen_fingerprints": [], "seen_story_keys": [], "seen_semantic_keys": [],
                   "seen_regulatory_events": [qlex_watch.EU_MIBC_REGULATORY_EVENT_ID]}
            with patch.object(qlex_watch, "OUT", root), patch.object(qlex_watch, "PENDING", root / "pending.json"), \
                patch.object(qlex_watch, "ALERT", root / "alert.md"), patch.object(qlex_watch, "STATUS", root / "status.md"), \
                patch.object(qlex_watch, "cms_final_rule_signal", return_value=(False, "official_fetch_failed:HTTPError")):
                qlex_watch.check([], old)
                self.assertFalse((root / "alert.md").exists())
                pending = json.loads((root / "pending.json").read_text(encoding="utf-8"))
                self.assertNotIn(qlex_watch.CMS_2029_FINAL_RULE_ID, pending["seen_regulatory_events"])
                self.assertIn("official_fetch_failed", pending["cms_policy_status"])
                self.assertIn("official_fetch_failed", (root / "status.md").read_text(encoding="utf-8"))


    def test_wac_ecb_exchange_label_is_korean_without_network(self):
        from qlex_wac_ir_watch import Post, Metrics
        from unittest.mock import patch as local_patch
        post = Post(361, "https://t.me/alteogenIR/361", "2026-11-15T00:37:58+00:00", "")
        metrics = Metrics(month=10, wac_m=370.0, mom_pct=14.3, share_pct=18.4,
                          prev_share_pct=15.7, share_delta_pp=2.7, cumulative_m=1790,
                          cumulative_month=10)
        old = {"last_wac_m":324.0, "last_share_pct":15.7}
        with local_patch.object(wac, "usdkrw", return_value=(1337.13, "2026-11-13")):
            notice = wac.build_alert(post, metrics, old)
        for fact in ("370.0M달러", "18.4%", "+2.7%p", "1.790B달러", "2조3,935억원"):
            self.assertIn(fact, notice)
        self.assertNotIn("ECB", notice)
        with local_patch.object(base_korean_guard, "translate_to_korean",
                                side_effect=AssertionError("unexpected external translation")):
            self.assertEqual(guard.ensure_korean_text(notice), notice.strip())
            self.assertIn("유럽중앙은행", guard.ensure_korean_text("ECB 기준"))
        self.assertIn("https://t.me/alteogenIR/361", notice)

    def test_bio_error_labels_follow_actual_error_not_last_attempted_component(self):
        halo = "Halozyme 검색 원천 가용성 저하: 정상 응답 부족"
        wac = "QLEX WAC sender rc=1: RuntimeError: 한국어 송출 검증 실패 — ECB"
        network = "QLEX WAC sender rc=1: urllib.error.URLError: <urlopen error [Errno 104] Connection reset by peer>"
        self.assertEqual(bio_runner.error_component(halo), "Halozyme 특허분쟁")
        self.assertEqual(bio_runner.error_component(wac), "월간 WAC")
        self.assertEqual(bio_runner.error_component(network), "월간 WAC")
        self.assertEqual(bio_runner.error_family(wac), "월간 WAC|language_validation")
        self.assertEqual(bio_runner.error_family(network), "월간 WAC|network_transport")
        self.assertEqual(bio_runner.error_family(halo), "Halozyme 특허분쟁|source_access")
        self.assertNotEqual(bio_runner.error_family(wac), bio_runner.error_family(network))
        self.assertEqual(bio_runner.error_family(wac), bio_runner.error_family(wac))

    def test_qlex_wac_cumulative_has_krw_formatter(self):
        self.assertEqual(
            wac.format_krw_from_usd_m(1026.0, 1343.8),
            "약 1조3,787억원",
        )

    def test_halozyme_official_ir_fetch_is_bounded(self):
        self.assertEqual(halo.OFFICIAL_IR_HTTP_TIMEOUT, 7)
        self.assertEqual(halo.OFFICIAL_IR_HTTP_ATTEMPTS, 2)
        self.assertEqual(halo.OFFICIAL_IR_WORKERS, 4)
        self.assertLessEqual(halo.OFFICIAL_IR_MAX_ARTICLES, 12)

    def test_halozyme_search_matrix_is_bounded_and_covers_every_known_case(self):
        searches = halo.base.SEARCHES
        self.assertLessEqual(len(searches), 40)
        for case in halo.base.KNOWN_CASES:
            self.assertTrue(any(case in query for query in searches), case)
        self.assertEqual(halo.base.SEARCH_WORKERS, 8)
        self.assertEqual(halo.v3.SEARCH_HTTP_TIMEOUT, 7)
        self.assertEqual(halo.v3.SEARCH_HTTP_ATTEMPTS, 2)

    def test_bio_schedule_avoids_top_of_hour_load(self):
        source = (ROOT / ".github" / "workflows" / "bio-qlex-intismeran-watch.yml").read_text(encoding="utf-8")
        self.assertIn('cron: "7,22,37,52 * * * *"', source)
        self.assertIn('cron: "12,27,42,57 * * * *"', source)
        self.assertNotIn('cron: "*/15 * * * *"', source)

    def test_bio_runner_timeout_returns_structured_rc(self):
        rc, log = bio_runner.run(
            [sys.executable, "-c", "import time; time.sleep(0.2)"],
            timeout=0.05,
        )
        self.assertEqual(rc, 124)
        self.assertIn("TimeoutExpired", log)

    def test_bio_runner_handles_timeout_without_aborting_all_state_work(self):
        source = (ROOT / "scripts" / "bio_single_runner.py").read_text(encoding="utf-8")
        self.assertIn("except subprocess.TimeoutExpired", source)
        self.assertIn("return 124", source)
        self.assertIn("[바이오 감시] 오류 복구 확인", source)
        self.assertIn("동일 원인이 반복되면 중복 오류 알림은 보내지 않고", source)

    def test_existing_bio_watchdog_covers_full_integrated_route(self):
        source = (ROOT / ".github" / "workflows" / "qlex-sc-bio-fallback.yml").read_text(encoding="utf-8")
        self.assertIn(
            'Bio QLEX, Intismeran, Jemperli, Enhertu & Halozyme PTAB Telegram Watch',
            source,
        )
        self.assertIn('cron: "2,17,32,47 * * * *"', source)
        self.assertIn("data/bio_watch_heartbeat.json", source)
        self.assertIn("data/halozyme_ptab_watch_state.json", source)
        self.assertIn("python scripts/bio_single_runner_v3.py", source)
        self.assertIn("QLEX 전환율·월간 WAC·Intismeran·Jemperli·Enhertu·Halozyme 특허분쟁", source)

    def test_bio_runner_exposes_failed_status_to_actions(self):
        source = (ROOT / "scripts" / "bio_single_runner.py").read_text(encoding="utf-8")
        self.assertIn('return 0 if hb.get("status") == "ok" else 1', source)
        self.assertIn('"failed_component"', source)
        self.assertIn("- 실패 구간:", source)

    def test_halozyme_runner_has_timeout_safety_margin(self):
        source = (ROOT / "scripts" / "bio_single_runner_v3.py").read_text(encoding="utf-8")
        self.assertIn("max(timeout, 300)", source)

    def test_halozyme_news_locale_avoids_redundant_dual_fetch(self):
        with patch.object(halo.v3, "_fetch_search_xml", return_value=ET.Element("rss")) as mocked:
            halo.v3.rss('"PGR2025-00052" Halozyme Merck', 'Google 뉴스')
            self.assertEqual(mocked.call_count, 1)
            self.assertIn('ceid=US%3Aen', mocked.call_args.args[0])
        with patch.object(halo.v3, "_fetch_search_xml", return_value=ET.Element("rss")) as mocked:
            halo.v3.rss('알테오젠 할로자임 특허 분쟁 MSD', 'Google 뉴스')
            self.assertEqual(mocked.call_count, 1)
            self.assertIn('ceid=KR%3Ako', mocked.call_args.args[0])

    def test_halozyme_source_health_flags_real_feed_outage(self):
        f = halo.base.search_source_health
        self.assertEqual(f(72, 0, {'Bing 웹': 36, 'Google 뉴스': 36}), 'ok')
        self.assertEqual(f(72, 1, {'Bing 웹': 36, 'Google 뉴스': 35}), 'partial')
        self.assertEqual(f(72, 20, {'Bing 웹': 36, 'Google 뉴스': 16}), 'degraded')
        self.assertEqual(f(72, 36, {'Bing 웹': 36, 'Google 뉴스': 0}), 'degraded')
        self.assertEqual(f(0, 0, {}), 'degraded')

    def test_halozyme_existing_docket_url_cannot_hide_new_appeal(self):
        f = halo.base.event_already_sent
        self.assertFalse(f('new-appeal', 'same-docket', 'nl_appeal', set(), {'same-docket'}))
        self.assertFalse(f('new-review', 'same-docket', 'director_review', set(), {'same-docket'}))
        self.assertTrue(f('old-appeal', 'same-docket', 'nl_appeal', {'old-appeal'}, {'same-docket'}))
        self.assertTrue(f('historical-news', 'same-docket', 'institution', set(), {'same-docket'}))

    def test_halozyme_nl_stay_application_and_decision_not_conflated(self):
        self.assertEqual(
            halo.classify("Merck Dutch EP622 motion for stay filed", halo.DUTCH_VRO_CASE),
            "nl_stay_request",
        )
        self.assertEqual(
            halo.classify("Merck Dutch EP622 court granted a stay", halo.DUTCH_VRO_CASE),
            "nl_stay_decision",
        )
        self.assertNotEqual(
            halo.base.digest(f"{halo.DUTCH_VRO_CASE}|nl_stay_request"),
            halo.base.digest(f"{halo.DUTCH_VRO_CASE}|nl_stay_decision"),
        )
        self.assertFalse(halo.base.event_already_sent(
            "new-nl-stay-order", "https://docket.example/unchanged", "nl_stay_decision",
            set(), {"https://docket.example/unchanged"},
        ))

    def test_halozyme_forecast_is_not_reported_as_actual_appeal(self):
        self.assertEqual(halo.classify(
            "Halozyme Merck EP622 Dutch court issued an injunction and Merck plans to appeal",
            halo.DUTCH_VRO_CASE), "")
        self.assertEqual(halo.classify(
            "Halozyme Merck EP622 Dutch court; notice of appeal filed after injunction",
            halo.DUTCH_VRO_CASE), "nl_appeal")
        self.assertEqual(halo.classify(
            "UK 2026 EWHC 1838 procedural disclosure judgment concerns EP347",
            halo.UK_EP347_CASE), "")
        self.assertEqual(halo.classify(
            "German injunction upheld in December 2025 and appeal hearing scheduled November 19 2026",
            halo.GERMAN_EP622_CASE), "")
        self.assertEqual(halo.classify(
            "UK Patents Court trial judgment issued finding EP347 invalid",
            halo.UK_EP347_CASE), "uk_judgment")

    def test_halozyme_heartbeat_records_search_source_health(self):
        source = (ROOT / "scripts" / "bio_single_runner.py").read_text(encoding="utf-8")
        self.assertIn('"halozyme_source_health"', source)
        self.assertIn('"halozyme_search_failed_tasks"', source)
        self.assertIn('정상 응답 부족', source)

    def test_halozyme_europe_searches_are_bounded_and_present(self):
        searches = halo.base.SEARCHES
        self.assertLessEqual(len(searches), 40)
        self.assertTrue(any("C/09/695432" in query for query in searches))
        self.assertTrue(any("EP 2 797 622" in query for query in searches))
        self.assertTrue(any("EP 3 130 347" in query for query in searches))

    def test_halozyme_verified_europe_event_reaches_live_classifier(self):
        item = halo.VERIFIED_EUROPE_DECISIONS[0]
        blob = f"{item['title']} {item['description']} {item['url']}"
        case, patent = halo.get_case(blob)
        self.assertEqual(case, halo.DUTCH_VRO_CASE)
        self.assertEqual(patent, halo.DUTCH_VRO_PATENT)
        self.assertEqual(halo.classify(blob, case), "nl_injunction")

    def test_halozyme_dutch_vro_event_is_detected_conservatively(self):
        text = (
            "Halozyme Merck Keytruda SC C/09/695432 Dutch court recognized the validity of EP 2,797,622 "
            "and found Merck to be infringing and granted injunction stopping manufacture and sale"
        )
        case, patent = halo.get_case(text)
        self.assertEqual(case, halo.DUTCH_VRO_CASE)
        self.assertEqual(patent, halo.DUTCH_VRO_PATENT)
        self.assertEqual(halo.classify(text, case), "nl_injunction")
        old_text = (
            "Halozyme Merck Keytruda SC C/09/695432 counterclaimed for infringement of EP 2,797,622 "
            "and the hearing was set for July 31, 2026"
        )
        self.assertEqual(halo.classify(old_text, halo.DUTCH_VRO_CASE), "")

    def test_halozyme_dutch_vro_alert_has_bold_timeline_and_caveats(self):
        item = halo.VERIFIED_EUROPE_DECISIONS[0]
        rendered = halo.alert(halo.DUTCH_VRO_CASE, halo.DUTCH_VRO_PATENT, "nl_injunction", item)
        self.assertIn("• <b>2026년 7월 3일</b>", rendered)
        self.assertIn("• <b>2026년 7월 31일</b>", rendered)
        self.assertIn("• <b>2026년 10월 7일</b>", rendered)
        self.assertEqual(rendered.count("<b>2026년 10월 7일</b>"), 1)
        self.assertIn("2032년 12월 27일", rendered)
        self.assertIn("US$463M", rendered)
        self.assertIn("미국 외 US$68M의 일부", rendered)
        self.assertIn("Keytruda 정맥주사(IV)는", rendered)
        self.assertIn("실제 항소장 제출을 구분", rendered)
        self.assertIn("GSK·Biogen·Novartis 제품이 자동으로 EP622 침해가 되는 것은 아닙니다", rendered)
        self.assertIn("<b>2026년 11월 19일</b>", rendered)
        self.assertIn("<b>2026년 11월 23일</b>", rendered)
        self.assertIn("판결문 전체 ECLI는 아직 직접 확보하지 못해", rendered)

    def test_halozyme_dutch_appeal_beats_old_injunction_language(self):
        text = (
            "Halozyme Merck Keytruda SC C/09/695432 notice of appeal filed after the Dutch court "
            "recognized the validity of EP622 and granted injunction stopping sale"
        )
        self.assertEqual(halo.classify(text, halo.DUTCH_VRO_CASE), "nl_appeal")

    def test_halozyme_does_not_invent_case_for_unnumbered_patent_story(self):
        text = "알테오젠 파트너 MSD, 할로자임 PH20 특허 2건 청구항 특허성 없음"
        self.assertEqual(halo.get_case(text), ("", ""))
        self.assertEqual(
            halo.get_case("PGR2025-00033 Halozyme patent 12,049,652 final written decision"),
            ("PGR2025-00033", "12,049,652"),
        )

    def test_halozyme_current_fwd_cases_upgrade_to_unpatentable(self):
        for case in ("PGR2025-00033", "PGR2025-00039", "PGR2025-00046", "PGR2025-00052"):
            self.assertEqual(
                halo.classify("Status Final Written Decision", case),
                "final_unpatentable",
            )

    def test_halozyme_pgr_last_two_lead_notice_is_one_time_and_never_a_final_verdict(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = pathlib.Path(directory) / "halozyme.json"
            state_path.write_text(json.dumps({
                "initialized": True,
                "seen_portfolio_updates": [
                    halo.portfolio_scorecard_key(halo.PTAB_NOV9_PORTFOLIO_SCORECARD["score"])
                ],
                "seen_events": [],
            }), encoding="utf-8")
            now = dt.datetime(2026, 11, 18, 19, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
            with patch.object(halo.base, "STATE", state_path), \
                 patch.dict(os.environ, {"BIO_TELEGRAM_BOT_TOKEN": "offline-token"}), \
                 patch.object(halo.base, "resolve_chat_id", return_value="-100123456"), \
                 patch.object(halo, "_send_verified_pgr_lead", return_value=922) as sender:
                self.assertEqual(halo.maybe_send_pgr_deadline_lead_notice(now), [922])
                self.assertEqual(halo.maybe_send_pgr_deadline_lead_notice(now), [])
                sender.assert_called_once()
                text = sender.call_args.args[2]
                self.assertIn("최종결정 미확인", text)
                self.assertIn("14전 14승은 아직 확정하지 않습니다", text)
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertIn(halo.PGR_FINAL_WINDOW_LEAD_KEY, saved["seen_lead_warning_keys"])
                self.assertTrue(saved["last_pgr_lead_notice_receipt"]["destination_verified"])

    def test_halozyme_pgr_lead_skips_after_any_actual_final_or_outside_window(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = pathlib.Path(directory) / "halozyme.json"
            state = {
                "initialized": True,
                "seen_portfolio_updates": [
                    halo.portfolio_scorecard_key(halo.PTAB_NOV9_PORTFOLIO_SCORECARD["score"])
                ],
                "seen_events": [halo.base.digest("PGR2025-00050|final_decision")],
            }
            state_path.write_text(json.dumps(state), encoding="utf-8")
            now = dt.datetime(2026, 11, 19, 12, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
            with patch.object(halo.base, "STATE", state_path), \
                 patch.object(halo, "_send_verified_pgr_lead") as sender:
                self.assertEqual(halo.maybe_send_pgr_deadline_lead_notice(now), [])
                state["seen_events"] = []
                state_path.write_text(json.dumps(state), encoding="utf-8")
                self.assertEqual(halo.maybe_send_pgr_deadline_lead_notice(
                    dt.datetime(2026, 11, 23, 12, tzinfo=now.tzinfo)
                ), [])
                sender.assert_not_called()

    def test_halozyme_pgr_lead_ambiguous_receipt_quarantined_without_dedup_success(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = pathlib.Path(directory) / "halozyme.json"
            state_path.write_text(json.dumps({
                "initialized": True,
                "seen_portfolio_updates": [
                    halo.portfolio_scorecard_key(halo.PTAB_NOV9_PORTFOLIO_SCORECARD["score"])
                ],
                "seen_events": [],
            }), encoding="utf-8")
            now = dt.datetime(2026, 11, 19, 12, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
            with patch.object(halo.base, "STATE", state_path), \
                 patch.dict(os.environ, {"BIO_TELEGRAM_BOT_TOKEN": "offline-token"}), \
                 patch.object(halo.base, "resolve_chat_id", return_value="-100123456"), \
                 patch.object(halo, "_send_verified_pgr_lead", side_effect=TimeoutError("offline")) as sender:
                with self.assertRaisesRegex(RuntimeError, "automatic resend blocked"):
                    halo.maybe_send_pgr_deadline_lead_notice(now)
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["pgr_deadline_lead_uncertain"]["key"], halo.PGR_FINAL_WINDOW_LEAD_KEY)
                self.assertNotIn("seen_lead_warning_keys", saved)
                self.assertEqual(halo.maybe_send_pgr_deadline_lead_notice(now), [])
                sender.assert_called_once()

    def test_halozyme_report_explicit_event_date_precedes_later_publication(self):
        item = {
            "event_date": "2026-11-18",
            "published": "Thu, 19 Nov 2026 07:30:00 GMT",
            "title": "PGR2025-00050 Final Written Decision",
        }
        self.assertEqual(halo._event_date(item), "2026-11-18")
        rendered = halo.timeline_html("PGR2025-00050", "final_decision", item)
        self.assertIn("2026년 11월 18일", rendered)
        self.assertIn("2026년 11월 19일", rendered)
        self.assertIn("자료 게시일", rendered)
        self.assertEqual(halo._event_date({**item, "event_date": "2026-11-99"}), "")

    def test_halozyme_german_confirmed_appeal_suppresses_stale_planned_hearing(self):
        with tempfile.TemporaryDirectory() as directory:
            state_file = pathlib.Path(directory) / "state.json"
            event = {
                "event_date": "2026-11-19",
                "published": "Thu, 19 Nov 2026 14:20:00 GMT",
                "title": "Halozyme German Higher Regional Court Keytruda SC appeal",
            }
            state_file.write_text(json.dumps({"case_event_timelines": {
                halo.GERMAN_EP622_CASE: [
                    {"date": "2026-11-19", "kind": "",
                     "label": "독일 가처분 항소심 예정"},
                    {"date": "2026-11-19", "kind": "de_appeal_decision",
                     "label": "독일 가처분 항소심 — 2025년 판매금지명령 취소"},
                ],
            }}), encoding="utf-8")
            with patch.object(halo.base, "STATE", state_file):
                rendered = halo.timeline_html(halo.GERMAN_EP622_CASE, "de_appeal_decision", event)
                self.assertIn("가처분 항소심 — 2025년 판매금지명령 취소", rendered)
                self.assertNotIn("독일 가처분 항소심 예정", rendered)
                self.assertIn("2025년 12월 4일", rendered)
                # The original state file is not reset, silently rewritten, or deleted.
                self.assertEqual(len(json.loads(state_file.read_text())["case_event_timelines"][
                    halo.GERMAN_EP622_CASE]), 2)

    def test_halozyme_material_alerts_label_event_report_and_future_dates(self):
        usa = halo._verified_material_report("pgr14")
        germany = halo._verified_material_report("de_reversal")
        for expected in ("확정 타임라인", "2025년 11월 19일",
                         "2026년 11월 18일", "보도일", "후속 확인"):
            self.assertIn(expected, usa)
        for expected in ("확정 타임라인", "2025년 12월 4일",
                         "2026년 11월 19일", "공식 발표일", "후속 예정", "계획 단계"):
            self.assertIn(expected, germany)
        self.assertNotIn("독일 본안 최종 판결", germany)

    def test_halozyme_uk_window_and_latest_scheduled_trial_distinguished(self):
        timeline = halo.CASE_TIMELINES[halo.UK_EP347_CASE]
        self.assertIn(
            ("2026-11-23",
             "영국 법원 7월 결정의 심리 가능 기간 시작(이전 일정, 실제 개시 아님)"),
            timeline,
        )
        self.assertIn(
            ("2026-11-30",
             "MSD 11월 4일 미국 공시 기준 영국 EP347 본안 심리 시작 예정"),
            timeline,
        )
        self.assertNotIn(("2026-11-23", "영국 EP347 본안 심리 시작 예정"), timeline)

    def test_halozyme_nov18_last_two_final_and_german_reversal_recognition(self):
        for case in ("PGR2025-00050", "PGR2025-00053"):
            self.assertEqual(
                halo.classify("Final Written Decision Determining All Challenged Claims Unpatentable", case),
                "final_unpatentable",
            )
        release = ("Halozyme and Merck Keytruda SC German Higher Regional Court "
                   "overturned the preliminary injunction in Munich")
        self.assertEqual(halo.get_case(release), (halo.GERMAN_EP622_CASE, halo.DUTCH_VRO_PATENT))
        self.assertEqual(halo.classify(release, halo.GERMAN_EP622_CASE), "de_appeal_decision")
        self.assertEqual(
            halo.classify("Merck will appeal preliminary injunction in Germany",
                          halo.GERMAN_EP622_CASE),
            "",
        )
        self.assertIn("14/14", halo._verified_material_report("pgr14"))
        self.assertIn("독일", halo._verified_material_report("de_reversal"))

    def test_halozyme_two_material_events_share_existing_route_and_dedupe(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "halo_state.json"
            path.write_text(json.dumps({
                "initialized": True,
                "seen_events": [],
                "seen_portfolio_updates": [],
                "seen_urls": [],
            }), encoding="utf-8")
            when = dt.datetime.fromisoformat("2026-11-20T00:30:00+09:00")
            with patch.object(halo.base, "STATE", path), \
                 patch.object(halo, "_sent_ids", []), \
                 patch.object(halo, "_successful_timeline_events", []), \
                 patch.dict(os.environ, {"BIO_TELEGRAM_BOT_TOKEN": "offline-token"}), \
                 patch.object(halo.base, "resolve_chat_id", return_value="-100123456"), \
                 patch.object(halo, "_send_verified_pgr_lead", side_effect=[714, 715]) as sender:
                self.assertEqual(halo.send_missing_verified_material(when), [714, 715])
                self.assertEqual(halo.send_missing_verified_material(when), [])
                self.assertEqual(sender.call_count, 2)
                state = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn(halo.portfolio_scorecard_key(halo.PGR_LAST_TWO_SCORE),
                              state["seen_portfolio_updates"])
                for case in halo.PGR_LAST_TWO_FINAL_CASES:
                    for stage in ("final_decision", "final_unpatentable"):
                        self.assertIn(halo.base.digest(f"{case}|{stage}"), state["seen_events"])
                self.assertIn(halo.base.digest(f"{halo.GERMAN_EP622_CASE}|de_appeal_decision"),
                              state["seen_events"])
                self.assertEqual([x["message_id"] for x in
                                  state["halozyme_verified_delivery_receipts"]], [714, 715])
                self.assertTrue(all(x["destination_verified"] for x in
                                    state["halozyme_verified_delivery_receipts"]))

    def test_halozyme_uncertain_final_receipt_quarantined_never_marked_sent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "halo_state.json"
            german_event = halo.base.digest(f"{halo.GERMAN_EP622_CASE}|de_appeal_decision")
            path.write_text(json.dumps({
                "initialized": True, "seen_events": [german_event],
                "seen_portfolio_updates": [], "seen_urls": [],
            }), encoding="utf-8")
            when = dt.datetime.fromisoformat("2026-11-20T00:30:00+09:00")
            with patch.object(halo.base, "STATE", path), \
                 patch.object(halo, "_sent_ids", []), \
                 patch.dict(os.environ, {"BIO_TELEGRAM_BOT_TOKEN": "offline-token"}), \
                 patch.object(halo.base, "resolve_chat_id", return_value="-100123456"), \
                 patch.object(halo, "_send_verified_pgr_lead",
                              side_effect=TimeoutError("no reply")) as sender:
                with self.assertRaisesRegex(RuntimeError, "automatic resend disabled"):
                    halo.send_missing_verified_material(when)
                state = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(state["halozyme_delivery_uncertain"]["event_id"], "pgr14")
                self.assertFalse(state["halozyme_delivery_uncertain"]["retransmission_allowed"])
                self.assertNotIn(halo.portfolio_scorecard_key(halo.PGR_LAST_TWO_SCORE),
                                 state["seen_portfolio_updates"])
                self.assertEqual(halo.send_missing_verified_material(when), [])
                self.assertEqual(sender.call_count, 1)

    def test_halozyme_dated_recovery_does_not_send_before_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "halo_state.json"
            path.write_text(json.dumps({"initialized": True, "seen_events": [],
                                        "seen_portfolio_updates": []}), encoding="utf-8")
            with patch.object(halo.base, "STATE", path), \
                 patch.object(halo, "_send_verified_pgr_lead") as sender:
                result = halo.send_missing_verified_material(
                    dt.datetime.fromisoformat("2026-11-19T10:00:00+09:00")
                )
                self.assertEqual(result, [])
                sender.assert_not_called()

    def test_halozyme_unknown_fwd_does_not_assume_invalidity(self):
        for case in ("PGR2025-00050", "PGR2025-00053"):
            self.assertEqual(
                halo.classify("Status Final Written Decision", case),
                "final_decision",
            )
        self.assertEqual(
            halo.classify("Status Final Written Decision", "PGR2025-00042"),
            "final_unpatentable",
        )

    def test_halozyme_post_fwd_stage_beats_quoted_fwd_language(self):
        self.assertEqual(
            halo.classify(
                "Request for Director Review of the Final Written Decision determining all challenged claims unpatentable",
                "PGR2025-00052",
            ),
            "director_review",
        )
        self.assertEqual(
            halo.classify(
                "Notice of Appeal to the Federal Circuit from the Final Written Decision determining all challenged claims unpatentable",
                "PGR2025-00046",
            ),
            "appeal",
        )
        self.assertEqual(
            halo.classify(
                "Request for Rehearing of the Final Written Decision determining all challenged claims unpatentable",
                "PGR2025-00039",
            ),
            "rehearing",
        )

    def test_halozyme_timeline_html_bolds_each_date(self):
        item = {"published": "Thu, 01 Oct 2026 00:00:00 GMT"}
        rendered = halo.timeline_html("PGR2025-00052", "final_unpatentable", item)
        self.assertIn("• <b>2025년 6월 27일</b> PGR 청구", rendered)
        self.assertIn("• <b>2025년 10월 16일</b> 심판 개시", rendered)
        self.assertIn("• <b>2026년 7월 23일</b> 공동 구술심리", rendered)
        self.assertIn("• <b>2026년 10월 1일</b> 최종서면결정", rendered)
        self.assertNotIn("2026-10-01", rendered)

    def test_halozyme_alert_timeline_dates(self):
        item = {
            "published": "Fri, 25 Sep 2026 12:00:00 GMT",
        }
        self.assertEqual(
            halo.timeline_line("PGR2025-00033", "final_unpatentable", item),
            "2025-03-07 PGR 청구 → 2025-10-01 심판 개시 → 2026-07-23 공동 구술심리 → 2026-09-25 최종서면결정",
        )
        self.assertEqual(
            halo.timeline_line("PGR2025-00039", "final_unpatentable", item),
            "2025-03-28 PGR 청구 → 2025-10-01 심판 개시 → 2026-07-23 공동 구술심리 → 2026-09-25 최종서면결정",
        )

    def test_halozyme_new_fwd_timelines_are_complete(self):
        item_52 = {"published": "Thu, 01 Oct 2026 00:00:00 GMT"}
        self.assertEqual(
            halo.timeline_line("PGR2025-00052", "final_unpatentable", item_52),
            "2025-06-27 PGR 청구 → 2025-10-16 심판 개시 → 2026-07-23 공동 구술심리 → 2026-10-01 최종서면결정",
        )
        item_46 = {"published": "Fri, 02 Oct 2026 00:00:00 GMT"}
        self.assertEqual(
            halo.timeline_line("PGR2025-00046", "final_unpatentable", item_46),
            "2025-04-29 PGR 청구 → 2025-10-10 심판 개시 → 2026-07-23 공동 구술심리 → 2026-10-02 최종서면결정",
        )

    def test_halozyme_ptab_verified_rollup_is_nine_of_fourteen(self):
        item = halo.PTAB_VERIFIED_PORTFOLIO_SCORECARD
        self.assertEqual(item["score"]["won"], 9)
        self.assertEqual(item["score"]["pending"], 5)
        rendered = halo.portfolio_alert(item)
        self.assertIn("누적 9/14건", rendered)
        self.assertIn("PTAB 확인 기준 9/14건", rendered)
        self.assertIn("• <b>2026년 10월 1일</b> PGR2025-00052", rendered)
        self.assertIn("• <b>2026년 10월 2일</b> PGR2025-00046", rendered)
        self.assertIn("알테오젠이 9/14를 새 공식 IR로 발표했다는 뜻이 아니라", rendered)
        self.assertIn("30일 내 USPTO 국장 재검토 또는 PTAB 재심", rendered)

    def test_halozyme_oct15_docket_and_correct_portfolio_tally(self):
        self.assertEqual(len(halo.OCT15_VERIFIED_DECISIONS), 2)
        for item in halo.OCT15_VERIFIED_DECISIONS:
            text = " ".join(str(item.get(key) or "") for key in ("title", "description", "url"))
            case, patent = halo.get_case(text)
            self.assertIn(case, ("PGR2025-00024", "PGR2025-00030"))
            self.assertEqual(patent, halo.base.KNOWN_CASES[case])
            self.assertEqual(halo.classify(text, case), "final_unpatentable")
            alert = halo.alert(case, patent, "final_unpatentable", item)
            self.assertIn("<b>2026년 10월 15일</b>", alert)
            self.assertIn("Paper 100", alert)
        self.assertEqual(halo.PTAB_OCT15_PORTFOLIO_SCORECARD["score"]["won"], 11)
        self.assertEqual(halo.PTAB_OCT15_PORTFOLIO_SCORECARD["score"]["pending"], 3)
        rendered = halo.portfolio_alert(halo.PTAB_OCT15_PORTFOLIO_SCORECARD)
        self.assertIn("9/14 → 11/14", rendered)
        self.assertIn("합계 53개", rendered)
        self.assertIn("• <b>2026년 10월 15일</b>", rendered)
        self.assertIn("잔여 사건:", rendered)
        self.assertIn("유럽 8개국 금지명령", rendered)
        self.assertNotIn("확정 취소됐습니다", rendered)
        score_9 = halo.PTAB_VERIFIED_PORTFOLIO_SCORECARD["score"]
        score_11 = halo.PTAB_OCT15_PORTFOLIO_SCORECARD["score"]
        self.assertNotEqual(halo.portfolio_scorecard_key(score_9), halo.portfolio_scorecard_key(score_11))

    def test_halozyme_oct15_timeline_has_one_final_decision_per_date(self):
        for case in ("PGR2025-00024", "PGR2025-00030"):
            with tempfile.TemporaryDirectory() as temp:
                state_path = pathlib.Path(temp, "state.json")
                state_path.write_text(json.dumps({"case_event_timelines": {
                    case: [
                        {"date": "2026-10-15", "label": "Paper 100 최종서면결정 — 심판 대상 청구항 26개 특허성 부정"},
                        {"date": "2026-10-15", "kind": "final_unpatentable", "label": "최종서면결정"},
                    ]
                }}), encoding="utf-8")
                with patch.object(halo.base, "STATE", state_path):
                    item = {"published": "Thu, 15 Oct 2026 12:00:00 GMT"}
                    timeline = halo.timeline_html(case, "final_unpatentable", item)
                    self.assertEqual(timeline.count("<b>2026년 10월 15일</b>"), 1)
                    state = json.loads(state_path.read_text(encoding="utf-8"))
                    normalized = halo._merged_case_timelines(state)[case]
                    final_rows = [row for row in normalized if row["date"] == "2026-10-15"]
                    self.assertEqual(len(final_rows), 1)




    def test_halozyme_article_technical_reason_followup_is_distinct_not_second_fwd(self):
        item = halo.NOV10_PGR42_TECHNICAL_ANALYSIS[0]
        blob = " ".join(str(item.get(k) or "") for k in ("title", "description", "url"))
        self.assertEqual(halo.get_case(blob)[0], "PGR2025-00042")
        self.assertEqual(halo.classify(blob, "PGR2025-00042"), "decision_rationale")
        message = halo.alert("PGR2025-00042", "12,037,618", "decision_rationale", item)
        for fact in ("40개", "10개", "총 30개", "309번", "91%", "명세서", "자명성",
                     "307번·317번", "12/14건", "PGR2025-00050·00053", "2차 자료"):
            self.assertIn(fact, message)
        self.assertNotIn("최종결정 13건", message)
        self.assertIsNone(halo._timeline_event("PGR2025-00042", "decision_rationale", item))
        old = halo.base.digest("PGR2025-00042|final_unpatentable")
        follow = halo.base.digest("PGR2025-00042|decision_rationale")
        self.assertNotEqual(old, follow)
        self.assertFalse(halo.base.event_already_sent(
            follow, item["url"], "decision_rationale", {old}, {item["url"]}))
        self.assertTrue(halo.base.event_already_sent(
            follow, item["url"], "decision_rationale", {old, follow}, {item["url"]}))

    def test_halozyme_rationale_material_ignores_headline_only_and_incomplete_claim(self):
        self.assertFalse(halo.decision_rationale_material(
            "PGR2025-00042 final written decision all challenged claims unpatentable",
            "PGR2025-00042"))
        self.assertFalse(halo.decision_rationale_material(
            "PGR2025-00042: 30 claims and no further detail", "PGR2025-00042"))
        self.assertFalse(halo.decision_rationale_material(
            "Halozyme patent technical analysis on 309 amino acid and obviousness",
            "PGR2025-00042"))
        self.assertTrue(halo.decision_rationale_material(
            halo.NOV10_PGR42_TECHNICAL_ANALYSIS[0]["description"], "PGR2025-00042"))

    def test_halozyme_technical_followup_survives_rss_outage_and_dedupes(self):
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp, "state.json")
            status = pathlib.Path(temp, "status.md")
            follow = halo.NOV10_PGR42_TECHNICAL_ANALYSIS[0]
            old_key = halo.base.digest("PGR2025-00042|final_unpatentable")
            path.write_text(json.dumps({"initialized": True, "seen_events":[old_key],
                "seen_urls":[follow["url"]]}),encoding="utf-8")
            delivered = []
            with (
                patch.object(halo.base, "STATE", path),
                patch.object(halo.base, "STATUS", status),
                patch.object(halo.base, "SEARCHES", ['"PGR2025-00042" Merck Halozyme']),
                patch.object(halo.base, "VERIFIED_BACKFILL_ITEMS", [follow]),
                patch.object(halo.base, "rss", side_effect=RuntimeError("news unavailable")),
                patch.object(halo.base, "resolve_chat_id", return_value="existing-bio-chat"),
                patch.object(halo.base, "send", side_effect=lambda tok, ch, msg: delivered.append(msg) or 734),
                patch.dict(os.environ, {"BIO_TELEGRAM_BOT_TOKEN": "offline-token"}, clear=False),
            ):
                self.assertEqual(halo.base.main(), 2)
                self.assertEqual(len(delivered), 1)
                self.assertIn("309번", delivered[0])
                self.assertIn("30개", delivered[0])
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn(old_key, saved["seen_events"])
                self.assertIn(halo.base.digest("PGR2025-00042|decision_rationale"),
                              saved["seen_events"])
                self.assertEqual(halo.base.main(), 2)
                self.assertEqual(len(delivered), 1)

    def test_halozyme_nov9_fwd_timeline_dedupes_legacy_paper95_row(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = pathlib.Path(tmpdir) / "state.json"
            state_path.write_text(json.dumps({"case_event_timelines": {
                "PGR2025-00042": [
                    {"date":"2026-11-09","kind":"","label":"Paper 95 최종서면결정 — 심판 대상 청구항 전부 특허성 부정"},
                    {"date":"2026-11-09","kind":"final_unpatentable","label":"최종서면결정"},
                ],
            }}), encoding="utf-8")
            with patch.object(halo.base, "STATE", state_path):
                item = halo.NOV9_USER_DOCUMENTED_FWD[0]
                timeline = halo.timeline_html("PGR2025-00042", "final_unpatentable", item)
                self.assertEqual(timeline.count("<b>2026년 11월 9일</b>"), 1)
                normalized = halo._merged_case_timelines(json.loads(state_path.read_text(encoding="utf-8")))
                self.assertEqual(len([r for r in normalized["PGR2025-00042"] if r["date"] == "2026-11-09"]), 1)

    def test_halozyme_nov9_pgr42_user_paper95_fwd_metadata_and_alert(self):
        item = halo.NOV9_USER_DOCUMENTED_FWD[0]
        txt = " ".join(str(item.get(key) or "") for key in ("title", "description", "url"))
        self.assertEqual(halo.get_case(txt), ("PGR2025-00042", "12,037,618"))
        self.assertEqual(halo.classify(txt, "PGR2025-00042"), "final_unpatentable")
        self.assertEqual(halo._event_date(item), "2026-11-09")
        alert = halo.alert("PGR2025-00042", "12,037,618", "final_unpatentable", item)
        for evidence in ("2026년 11월 9일", "Paper 95", "11건 → <b>12건</b>", "PGR2025-00050·00053",
                         "전체의 공식 직접 열람은 미완료", "법적 취소"):
            self.assertIn(evidence, alert)

    def test_halozyme_nov9_rollup_twelve_of_fourteen_preserves_old_scores(self):
        score = halo.PTAB_NOV9_PORTFOLIO_SCORECARD["score"]
        self.assertEqual((score["won"], score["pending"], score["total"]), (12, 2, 14))
        self.assertNotEqual(halo.portfolio_scorecard_key(score),
                            halo.portfolio_scorecard_key(halo.PTAB_OCT15_PORTFOLIO_SCORECARD["score"]))
        rendered = halo.portfolio_alert(halo.PTAB_NOV9_PORTFOLIO_SCORECARD)
        self.assertIn("11/14 → 12/14건", rendered)
        self.assertIn("Paper 95", rendered)
        self.assertNotIn("특허가 12건 취소 확정", rendered)

    def test_halozyme_nov9_fwd_same_docket_url_not_suppressed_by_old_institution(self):
        item = halo.NOV9_USER_DOCUMENTED_FWD[0]
        key = halo.base.digest("PGR2025-00042|final_unpatentable")
        self.assertFalse(halo.base.event_already_sent(key, item["url"], "final_unpatentable",
                                                         set(), {item["url"]}))
        self.assertTrue(halo.base.event_already_sent(key, item["url"], "final_unpatentable",
                                                        {key}, {item["url"]}))
        old_key = halo.base.digest("PGR2025-00042|institution")
        self.assertTrue(halo.base.event_already_sent(old_key, item["url"], "institution",
                                                        {old_key}, {item["url"]}))

    def test_halozyme_nov9_decision_not_lost_on_news_outage_or_resent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            state_file = root / "state.json"
            status_file = root / "status.md"
            docket = halo.NOV9_USER_DOCUMENTED_FWD[0]["url"]
            state_file.write_text(json.dumps({"initialized": True, "seen_events": [
                halo.base.digest("PGR2025-00042|institution")
            ], "seen_urls": [docket]}), encoding="utf-8")
            sent = []
            with (
                patch.object(halo.base, "STATE", state_file),
                patch.object(halo.base, "STATUS", status_file),
                patch.object(halo.base, "SEARCHES", ['"PGR2025-00042" Halozyme Merck']),
                patch.object(halo.base, "VERIFIED_BACKFILL_ITEMS", halo.NOV9_USER_DOCUMENTED_FWD),
                patch.object(halo.base, "rss", side_effect=RuntimeError("news feed down")),
                patch.object(halo.base, "resolve_chat_id", return_value="offline-test-chat"),
                patch.object(halo.base, "send", side_effect=lambda token, chat, msg: sent.append(msg) or 42),
                patch.dict(os.environ, {"BIO_TELEGRAM_BOT_TOKEN": "offline-test"}, clear=False),
            ):
                self.assertEqual(halo.base.main(), 2)
                self.assertEqual(len(sent), 1)
                self.assertIn("Paper 95", sent[0])
                persisted = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertIn(halo.base.digest("PGR2025-00042|final_unpatentable"), persisted["seen_events"])
                self.assertEqual(halo.base.main(), 2)
                self.assertEqual(len(sent), 1)

    def test_halozyme_oct15_not_lost_if_news_rss_fails_and_never_double_sends(self):
        # Independent trusted decision items must still be sent, but RSS outage is marked degraded.
        with tempfile.TemporaryDirectory() as temp:
            state = pathlib.Path(temp, "state.json")
            status = pathlib.Path(temp, "status.md")
            state.write_text(json.dumps({
                "initialized": True, "seen_events": [], "seen_urls": []
            }), encoding="utf-8")
            sends = []
            with (
                patch.object(halo.base, "STATE", state),
                patch.object(halo.base, "STATUS", status),
                patch.object(halo.base, "SEARCHES", ['"Halozyme" "Merck" PTAB PGR']),
                patch.object(halo.base, "VERIFIED_BACKFILL_ITEMS", halo.OCT15_VERIFIED_DECISIONS),
                patch.object(halo.base, "rss", side_effect=RuntimeError("network outage")),
                patch.object(halo.base, "resolve_chat_id", return_value="test-chat"),
                patch.object(halo.base, "send", side_effect=lambda token, chat, message: sends.append(message) or 501),
                patch.dict(os.environ, {"BIO_TELEGRAM_BOT_TOKEN": "offline-test"}, clear=False),
            ):
                self.assertEqual(halo.base.main(), 2)
                self.assertEqual(len(sends), 2)
                persisted = json.loads(state.read_text(encoding="utf-8"))
                self.assertEqual(persisted["source_health"], "degraded")
                self.assertEqual(len(persisted["seen_urls"]), 2)
                self.assertEqual(halo.base.main(), 2)
                self.assertEqual(len(sends), 2)

    def test_halozyme_portfolio_scorecard_is_separate_event(self):
        sample = (
            "파트너사 MSD가 할로자임(Halozyme)의 MDASE 관련 특허에 제기한 PGR 2건에서 "
            "PTAB이 심판 대상 청구항 모두에 대해 특허성이 없다고 최종 판단했습니다. "
            "이로써 MSD가 제기해 심리가 개시된 PGR 14건 가운데 7건에서 심판 대상 청구항의 특허성이 부정됐습니다. "
            "아직 최종 결정이 나오지 않은 나머지 7건도 이번 2건과 함께 지난 7월 23일 구술심리에서 다뤄졌습니다. "
            "특허 번호 12,049,652 / 12,104,185"
        )
        score = halo.parse_portfolio_scorecard(sample)
        self.assertIsNotNone(score)
        self.assertEqual(score["total"], 14)
        self.assertEqual(score["won"], 7)
        self.assertEqual(score["pending"], 7)
        self.assertEqual(score["oral_date"], "2026-07-23")

    def test_halozyme_final_unpatentable_alert_renders_timeline(self):
        item = {
            "published": "Fri, 25 Sep 2026 12:00:00 GMT",
            "url": "https://example.com/source",
            "title": "PGR2025-00033 Final Written Decision",
        }
        rendered = halo.alert(
            "PGR2025-00033",
            "12,049,652",
            "final_unpatentable",
            item,
        )
        self.assertIn("<b>타임라인:</b>", rendered)
        self.assertIn("• <b>2025년 3월 7일</b> PGR 청구", rendered)
        self.assertIn("• <b>2026년 9월 25일</b> 최종서면결정", rendered)

    def test_halozyme_portfolio_ir_update_is_distinct_event(self):
        text = (
            "MSD가 제기해 심리가 개시된 PGR 14건 가운데 7건에서 "
            "심판 대상 청구항의 특허성이 부정됐습니다. "
            "아직 최종 결정이 나오지 않은 나머지 7건도 지난 7월 23일 구술심리에서 다뤄졌습니다."
        )
        score = halo.parse_portfolio_scorecard("Halozyme " + text)
        self.assertIsNotNone(score)
        item = {
            "url": "https://www.alteogen.com/kr/sub/ir/information.php?bid=2&idx=374&mode=view&page=1",
            "published": "",
            "title": "알테오젠 파트너 MSD, 할로자임 MDASE 여섯 번째, 일곱 번째 특허 무효화 판정",
            "score": score,
        }
        rendered = halo.portfolio_alert(item)
        self.assertIn("판세 업데이트", rendered)
        self.assertIn("14건 중 7건", rendered)
        self.assertIn("7/14건", rendered)
        self.assertIn("잔여:</b> 7건", rendered)

    def test_halozyme_portfolio_key_ignores_hearing_date_and_keeps_legacy_dedup(self):
        score = {"total": 14, "won": 11, "pending": 3, "oral_date": "2026-07-23"}
        repeat = {**score, "oral_date": ""}
        self.assertEqual(halo.portfolio_scorecard_key(score), halo.portfolio_scorecard_key(repeat))
        previous_key = halo.base.digest("portfolio|14|11|3|2026-07-23")
        self.assertIn(previous_key, halo._legacy_portfolio_scorecard_keys(repeat))
        item = {"score": repeat, "url": "https://example.org/verified", "title": "same 11/14"}

        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory, "state.json")
            path.write_text(json.dumps({
                "seen_portfolio_updates": [previous_key],
                "last_portfolio_message_ids": [186],
            }), encoding="utf-8")
            delivered = []
            with (
                patch.object(halo.base, "STATE", path),
                patch.object(halo, "portfolio_updates", return_value=[item]),
                patch.object(halo.base, "resolve_chat_id", return_value="test-chat"),
                patch.object(halo.base, "send", side_effect=lambda *_: delivered.append(777) or 777),
                patch.dict(os.environ, {"BIO_TELEGRAM_BOT_TOKEN": "offline-test"}, clear=False),
            ):
                self.assertEqual(halo.send_portfolio_updates(), [])
                self.assertEqual(delivered, [])
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(saved["last_portfolio_message_ids"], [186])
                self.assertIn(halo.portfolio_scorecard_key(repeat), saved["seen_portfolio_updates"])

                next_item = {"score": {"total": 14, "won": 12, "pending": 2, "oral_date": ""},
                             "url": "https://example.org/new", "title": "new 12/14"}
                with patch.object(halo, "portfolio_updates", return_value=[next_item]):
                    self.assertEqual(halo.send_portfolio_updates(), [777])
                    self.assertEqual(halo.send_portfolio_updates(), [])
                self.assertEqual(delivered, [777])

    def test_halozyme_portfolio_scorecard_key_changes_only_with_real_score_change(self):
        score_7 = {"total": 14, "won": 7, "pending": 7, "oral_date": "2026-07-23"}
        score_7_repeat = {"total": 14, "won": 7, "pending": 7, "oral_date": "2026-07-23"}
        score_9 = {"total": 14, "won": 9, "pending": 5, "oral_date": "2026-07-23"}
        self.assertEqual(
            halo.portfolio_scorecard_key(score_7),
            halo.portfolio_scorecard_key(score_7_repeat),
        )
        self.assertNotEqual(
            halo.portfolio_scorecard_key(score_7),
            halo.portfolio_scorecard_key(score_9),
        )

    def test_halozyme_case_timeline_appends_later_review_stage(self):
        rendered = halo.timeline_line(
            "PGR2025-00033",
            "director_review",
            {
                "published": "Mon, 19 Oct 2026 12:00:00 GMT",
                "title": "Director Review",
            },
        )
        self.assertIn("2025-03-07 PGR 청구", rendered)
        self.assertIn("2025-10-01 심판 개시", rendered)
        self.assertIn("2026-09-25 최종서면결정", rendered)
        self.assertIn("2026-10-19 국장 재검토", rendered)

    def test_single_runner_health_schema_covers_all_bio_lanes(self):
        source = (ROOT / "scripts" / "bio_single_runner.py").read_text(encoding="utf-8")
        required = (
            '"qlex_collector_rc"',
            '"qlex_wac_collector_rc"',
            '"intismeran_collector_rc"',
            '"jemperli_collector_rc"',
            '"enhertu_collector_rc"',
            '"halozyme_collector_rc"',
            '"qlex_wac_state_persisted"',
            '"halozyme_state_persisted"',
        )
        for token in required:
            self.assertIn(token, source)


if __name__ == "__main__":
    unittest.main()


