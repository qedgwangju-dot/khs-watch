"""Offline checks for Intismeran source/receipt/checkpoint boundaries."""
from __future__ import annotations

import io
import json
import os
import pathlib
import sys
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import intismeran_program_guard as clinical
import intismeran_structured_telegram_send as sender
import bio_single_runner as bio_runner
from bio_korean_guard_strict_v2 import ensure_korean_text
import bio_korean_guard


def receipt(message_id=31, chat_id=123):
    return {"ok": True, "result": {"message_id": message_id, "chat": {"id": chat_id}}}


def response(value):
    return io.BytesIO(json.dumps(value).encode("utf-8"))


class IntismeranDeliveryRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        self.state_path = self.root / "data/state.json"
        self.pending_path = self.root / "out/pending.json"
        self.confirm_path = self.root / "out/confirmed.json"
        self.baseline = {
            "initialized": True, "seen_event_keys": ["earlier-event"],
            "seen": ["earlier-source"], "last_check_kst": "2026-12-12T16:57:20+09:00",
        }
        self.pending = dict(self.baseline, seen_event_keys=["earlier-event", "new-event"])
        sender.atomic_json(self.state_path, self.baseline)
        sender.atomic_json(self.pending_path, self.pending)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for name, value in [
            ("STATE_PATH", self.state_path), ("PENDING_PATH", self.pending_path),
            ("CONFIRM_PATH", self.confirm_path),
        ]:
            self.stack.enter_context(patch.object(sender, name, value))
        self.stack.enter_context(patch.dict(os.environ, {
            "BIO_TELEGRAM_BOT_TOKEN": "offline-test-token",
            "BIO_TELEGRAM_CHAT_ID": "123",
            "EXPECTED_TELEGRAM_BOT_USERNAME": "test_bot",
        }, clear=False))
        self.identity = self.stack.enter_context(patch.object(
            sender.base, "get_bot_identity",
            return_value={"ok": True, "result": {"username": "test_bot"}},
        ))
        # Block requests by default even when this file runs outside the
        # repository-wide no-network harness.
        self.network = self.stack.enter_context(patch.object(
            sender.urllib.request, "urlopen", side_effect=AssertionError("unmocked request"),
        ))

    def read(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def assert_seen_unchanged(self):
        actual = self.read(self.state_path)
        for key, value in self.baseline.items():
            self.assertEqual(actual[key], value, key)

    def verified_report(self):
        message = clinical.REPORT_HEADER + "\n\n공식 원문에서 확인한 중간 결과."
        value = dict(self.pending)
        value["verified_clinical_events"] = {
            clinical.EVENT_005: {
                "trial": clinical.TRIAL_IDS["005"],
                "event": "interim_dfs_threshold",
                "publication": clinical.RECOVERY_DAY.isoformat(),
            }
        }
        value["verified_report_sha256"] = clinical.report_digest(message)
        sender.atomic_json(self.pending_path, value)
        return message

    def test_compiled_generic_summary_and_phase_three_hazard_ratios(self):
        article = (
            "INTerpath-001 Phase III RFS HR 0.58 and DMFS HR 0.62 were reported. "
            "The Phase III OS HR 1.12 remains an exploratory result. "
            "Previously, Phase IIb KEYNOTE-942 reported RFS HR 0.51."
        )
        self.assertEqual(sender.phase3_hr(article, "RFS"), "0.58")
        self.assertEqual(sender.phase3_hr(article, "DMFS"), "0.62")
        self.assertEqual(sender.phase3_hr(article, "OS"), "1.12")
        self.assertEqual(sender.phase3_hr("Phase IIb KEYNOTE-942 reported RFS HR 0.51.", "RFS"), "")
        with patch.object(sender.base, "translate_title_to_ko", return_value="흑색종 임상 결과"):
            result = sender.build_structured_summary("INTerpath-001 results", article, "https://example.com/article")
        self.assertIn("알테오젠", result)

    def test_later_005_interim_uses_new_original_without_permanent_recovery_gate(self):
        title = "INTerpath-005 updated interim results"
        article = (
            "Merck and Moderna announced the Phase 2 INTerpath-005 bladder cancer trial. "
            "At the interim analysis intismeran plus Keytruda met the pre-specified efficacy "
            "threshold for disease-free survival."
        )
        later = clinical.RECOVERY_DAY + sender.dt.timedelta(days=30)
        with patch.object(sender.language_guard, "translate_to_korean", return_value="해당 임상 중간 결과 발표"), \
             patch.object(sender.base, "translate_title_to_ko", side_effect=AssertionError("melanoma fallback")):
            result = sender.build_structured_summary(title, article, "https://example.com/later", later)
            with self.assertRaisesRegex(RuntimeError, "December 17"):
                sender.build_structured_summary(title, article, "https://example.com/old", clinical.RECOVERY_DAY)
            with self.assertRaisesRegex(RuntimeError, "publication date unverified"):
                sender.build_structured_summary(title, article, "https://example.com/undated")
        self.assertIn("NCT06305767", result)
        self.assertIn(later.isoformat(), result)
        self.assertNotIn("흑색종", result)
        self.network.assert_not_called()

    def test_non_melanoma_trial_does_not_inherit_background_enrollment_or_stage(self):
        title = "INTerpath-004 Phase 3 meets primary endpoint"
        body = (
            "INTerpath-004 enrolled 300 participants with renal cell carcinoma. "
            "Background INTerpath-001 in stage IIB and stage IV melanoma enrolled "
            "1,089 patients, randomized 2:1, with RFS and DMFS statistically significant. "
            "The prior melanoma safety profile was consistent with no new safety signals."
        )
        with patch.object(sender.language_guard, "translate_to_korean",
                          side_effect=["INTerpath-004 신장암 평가변수 결과", "INTerpath-004 신장암 환자 300명 등록"]) as translator, \
             patch.object(sender.base, "translate_title_to_ko", side_effect=AssertionError("melanoma fallback")):
            result = sender.build_structured_summary(title, body, "https://example.com/kidney")
        self.assertIn("NCT06307431", result)
        self.assertIn("300명", result)
        for inherited in ("흑색종", "1,089", "2:1", "RFS", "DMFS", "새로운 안전성 신호 없음"):
            self.assertNotIn(inherited, result)
        self.assertEqual(translator.call_count, 2)
        self.assertTrue(all("INTerpath-001" not in call.args[0] for call in translator.call_args_list))
        self.network.assert_not_called()

    def test_leading_trial_identity_overrides_later_melanoma_background(self):
        body = (
            "INTerpath-002 reports new lung cancer results in its current trial. "
            "Background INTerpath-001 melanoma met endpoints, statistically significant RFS and DMFS."
        )
        with patch.object(sender.language_guard, "translate_to_korean", return_value="폐암 임상 결과 발표"):
            result = sender.build_structured_summary("Intismeran lung cancer update", body, "https://example.com/lung")
        self.assertIn("NCT06077760", result)
        self.assertNotIn("흑색종", result)
        self.assertNotIn("RFS", result)
        self.network.assert_not_called()

    def test_original_publication_date_is_passed_to_generic_summary(self):
        title = "INTerpath-005 updated interim results"
        report = "1. " + title + "\n- 원문: https://example.com/later\n판정"
        page = '<html><meta property="article:published_time" content="2027-01-16T12:00:00Z"></html>'
        with patch.object(sender.base, "resolve_google_news_url", side_effect=lambda title, url: url), \
             patch.object(sender.base, "fetch_response", return_value=(page, "https://example.com/later", "text/html")), \
             patch.object(sender.base, "extract_article_text", return_value="원문 " * 120), \
             patch.object(sender, "build_structured_summary", return_value="새로운 발표") as summarizer:
            self.assertEqual(sender.build_message(report), "새로운 발표")
        self.assertEqual(summarizer.call_args.args[3], sender.dt.date(2027, 1, 16))


    def test_preverified_batch_uses_no_second_article_fetch_and_binds_checkpoint(self):
        message = "[바이오 감시] 인티스메란·키트루다 임상 업데이트\n\n검증된 임상 결과\n- 원문: https://example.com/source"
        pending = dict(self.pending, verified_generic_report_sha256=clinical.report_digest(message))
        sender.atomic_json(self.pending_path, pending)
        with patch.object(sender.base, "fetch_response", side_effect=AssertionError("second source fetch")):
            self.assertEqual(sender.build_message(message), message)
            with self.assertRaisesRegex(RuntimeError, "checkpoint mismatch"):
                sender.build_message(message + "\n추가 변경")
        self.network.assert_not_called()

    def test_compact_source_links_preserve_exact_destinations(self):
        a = "https://clinicaltrials.gov/study/NCT06305767"
        b = clinical.OFFICIAL_005_URL
        text = f"공식 임상등록\n{a}\n등록부 마지막 갱신일: 2026-01-13\n\n확인 출처\n{b}"
        rendered = sender.render_html(text)
        self.assertIn(f'<a href="{a}">공식 임상등록</a>', rendered)
        self.assertIn(f'<a href="{b}">회사 공식 발표</a>', rendered)
        self.assertIn("등록부 마지막 갱신일: 2026-01-13", rendered)

    def test_verified_report_requires_matching_digest_and_event(self):
        report = self.verified_report()
        self.assertEqual(sender.build_message(report), report)
        with self.assertRaisesRegex(RuntimeError, "checkpoint mismatch"):
            sender.build_message(report + "\n검증 이후 변경")
        changed = self.read(self.pending_path)
        changed["verified_clinical_events"] = {}
        sender.atomic_json(self.pending_path, changed)
        with self.assertRaisesRegex(RuntimeError, "checkpoint mismatch"):
            sender.build_message(report)
        self.network.assert_not_called()

    def test_registry_only_report_is_not_silently_dropped(self):
        result = sender.build_message(
            "임상등록 변경\n- NCT06305767: 등록 상태 변경\n\n판정\n추가 설명"
        )
        self.assertIn("NCT06305767", result)
        self.assertIn("https://clinicaltrials.gov/study/NCT06305767", result)
        self.network.assert_not_called()

    def test_unknown_registry_line_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "unverified"):
            sender.build_message("임상등록 변경\n- NCT00000000: 새 임상\n판정")
        self.network.assert_not_called()

    def test_one_failed_original_blocks_all_candidate_checkpoint(self):
        report = (
            "1. 첫 번째 기사\n- 원문: https://example.com/one\n\n"
            "2. 두 번째 기사\n- 원문: https://example.com/two\n판정"
        )
        with patch.object(sender.base, "resolve_google_news_url", side_effect=lambda title, url: url), \
             patch.object(sender.base, "fetch_response", side_effect=[
                 ("<html>first</html>", "https://example.com/one", "text/html"),
                 TimeoutError("offline fixture"),
             ]), \
             patch.object(sender.base, "extract_article_text", return_value="원문 " * 120), \
             patch.object(sender, "build_structured_summary", return_value="검증한 첫 기사"):
            with self.assertRaisesRegex(RuntimeError, "source coverage incomplete"):
                sender.build_message(report)
        self.assertEqual(self.read(self.state_path), self.baseline)
        self.assertEqual(self.read(self.pending_path), self.pending)

    def test_source_less_candidate_cannot_be_silently_filtered_out(self):
        with self.assertRaisesRegex(RuntimeError, "missing title or source URL"):
            sender.build_message("1. 원문 주소가 없는 기사\n판정\n추가 확인 필요")
        self.network.assert_not_called()
        self.assertEqual(self.read(self.state_path), self.baseline)

    def test_empty_main_removes_stale_confirmation_and_returns_failure(self):
        report = self.root / "empty.md"
        report.write_text("\n", encoding="utf-8")
        sender.atomic_json(self.confirm_path, {"status": "confirmed", "message_ids": [99]})
        with patch.object(sys, "argv", ["sender", str(report)]):
            self.assertEqual(sender.main(), 2)
        self.assertFalse(self.confirm_path.exists())
        self.network.assert_not_called()
        self.assertEqual(self.read(self.state_path), self.baseline)

    def test_blank_send_fails_before_identity_or_post(self):
        with self.assertRaisesRegex(RuntimeError, "empty"):
            sender.send_message(" \n ")
        self.identity.assert_not_called()
        self.network.assert_not_called()

    def test_wrong_bot_or_unresolved_destination_never_posts(self):
        self.identity.return_value = {"ok": True, "result": {"username": "another_bot"}}
        with self.assertRaisesRegex(RuntimeError, "wrong Telegram bot"):
            sender.send_message("발송할 결과")
        self.network.assert_not_called()
        self.assertEqual(self.read(self.state_path), self.baseline)

    def test_username_destination_checks_identity_before_post(self):
        with patch.dict(os.environ, {"BIO_TELEGRAM_CHAT_ID": "@approved_channel"}):
            self.network.side_effect = [
                response({"ok": True, "result": {"id": -100, "username": "wrong_channel"}})
            ]
            with self.assertRaisesRegex(RuntimeError, "destination identity mismatch"):
                sender.send_message("발송할 결과")
        self.assertEqual(self.network.call_count, 1)
        self.assertIsInstance(self.network.call_args.args[0], str)
        self.assertEqual(self.read(self.state_path), self.baseline)


    def test_older_confirmed_message_cannot_repeat_after_another_report(self):
        first, second = "첫 임상 발표", "별도 신규 허가 발표"
        self.network.side_effect = [response(receipt(31)), response(receipt(32))]
        sender.send_message(first)
        first_state = self.read(self.pending_path)
        sender.atomic_json(self.state_path, first_state)
        sender.atomic_json(self.pending_path, first_state)
        sender.send_message(second)
        second_state = self.read(self.pending_path)
        sender.atomic_json(self.state_path, second_state)
        sender.atomic_json(self.pending_path, second_state)
        history = second_state["confirmed_message_history"]
        self.assertEqual(set(history), {clinical.report_digest(first), clinical.report_digest(second)})
        self.assertEqual(history[clinical.report_digest(first)]["message_ids"], [31])
        self.assertEqual(history[clinical.report_digest(second)]["message_ids"], [32])
        with self.assertRaisesRegex(RuntimeError, "already delivered"):
            sender.send_message(first)
        self.assertEqual(self.network.call_count, 2)

    def test_stale_candidate_checkpoint_cannot_erase_confirmed_history(self):
        prior = "기존 확인된 알림"
        key = clinical.report_digest(prior)
        state = dict(self.baseline, confirmed_message_history={key: {
            "recipient_verified": True, "confirmed_at_kst": "2026-12-29T10:00:00+09:00",
            "message_ids": [31]}})
        sender.atomic_json(self.state_path, state)
        with self.assertRaisesRegex(RuntimeError, "would lose confirmed delivery history"):
            sender.send_message("새로 준비된 알림")
        self.network.assert_not_called()
        self.assertEqual(self.read(self.state_path), state)


    def test_failed_extraction_placeholder_cannot_be_posted_even_with_prepared_checkpoint(self):
        bad = ("[바이오 감시] 인티스메란·키트루다 임상 업데이트\n\n"
               "**인티스메란 원문에 제시된 인티스메란 임상 원문 업데이트**\n"
               "- 본문 확인: 원문을 열람했으나 해당 시험만의 결과 문장을 자동 분리하지 못했습니다.\n"
               "- 원문: https://example.com/retrospective")
        sender.atomic_json(self.pending_path, dict(self.pending, verified_generic_report_sha256=clinical.report_digest(bad)))
        with self.assertRaisesRegex(RuntimeError, "refusing placeholder"):
            sender.send_message(sender.build_message(bad))
        self.network.assert_not_called()
        self.identity.assert_not_called()
        self.assert_seen_unchanged()

    def test_real_event_report_with_explicit_unknown_field_is_not_a_placeholder(self):
        sender.validate_alert_content("신장암 임상 중간 결과: 기준 충족. 위험 감소율 미공개.")
        self.network.assert_not_called()

    def test_pending_receipt_stops_blind_retry(self):
        state = dict(self.baseline, intismeran_delivery_pending={"status": "delivery_unconfirmed"})
        sender.atomic_json(self.state_path, state)
        with self.assertRaisesRegex(RuntimeError, "prior receipt unresolved"):
            sender.send_message("발송할 결과")
        self.network.assert_not_called()
        self.assertEqual(self.read(self.state_path), state)

    def test_post_timeout_keeps_baseline_and_reserves_without_confirmation(self):
        self.network.side_effect = TimeoutError("unknown POST acceptance")
        with self.assertRaisesRegex(RuntimeError, "delivery_unconfirmed"):
            sender.send_message("발송할 결과")
        self.assertEqual(self.network.call_count, 1)
        self.assert_seen_unchanged()
        self.assertEqual(self.read(self.pending_path), self.pending)
        self.assertFalse(self.confirm_path.exists())
        self.assertEqual(self.read(self.state_path)["intismeran_delivery_pending"]["acknowledged_ids"], [])
        with self.assertRaisesRegex(RuntimeError, "prior receipt unresolved"):
            sender.send_message("발송할 결과")
        self.assertEqual(self.network.call_count, 1)

    def test_wrong_chat_and_invalid_message_id_are_not_confirmed(self):
        for bad in [receipt(chat_id=124), receipt(message_id=0), receipt(message_id=True), {"ok": False}]:
            with self.subTest(receipt=bad):
                sender.atomic_json(self.state_path, self.baseline)
                self.network.side_effect = [response(bad)]
                with self.assertRaisesRegex(RuntimeError, "delivery_unconfirmed"):
                    sender.send_message("발송할 결과")
                self.assert_seen_unchanged()
                self.assertFalse(self.confirm_path.exists())
                self.assertEqual(self.read(self.pending_path), self.pending)

    def test_partial_delivery_preserves_acknowledged_ids_and_does_not_advance(self):
        self.network.side_effect = [response(receipt(31)), TimeoutError("second POST unknown")]
        with patch.object(sender.base, "split_message", return_value=["첫 부분", "둘째 부분"]):
            with self.assertRaisesRegex(RuntimeError, "delivery_unconfirmed"):
                sender.send_message("첫 부분\n\n둘째 부분")
        self.assertEqual(self.network.call_count, 2)
        self.assert_seen_unchanged()
        self.assertEqual(self.read(self.pending_path), self.pending)
        marker = self.read(self.state_path)["intismeran_delivery_pending"]
        self.assertEqual(marker["acknowledged_ids"], [31])
        self.assertEqual(marker["chunk_count"], 2)
        self.assertNotIn("expected_chat_id", marker)

    def test_every_chunk_requires_matching_recipient(self):
        self.network.side_effect = [response(receipt(31)), response(receipt(32, 124))]
        with patch.object(sender.base, "split_message", return_value=["첫 부분", "둘째 부분"]):
            with self.assertRaisesRegex(RuntimeError, "delivery_unconfirmed"):
                sender.send_message("첫 부분\n\n둘째 부분")
        self.assert_seen_unchanged()
        self.assertEqual(self.read(self.state_path)["intismeran_delivery_pending"]["acknowledged_ids"], [31])
        self.assertEqual(self.read(self.pending_path), self.pending)

    def test_success_requires_all_receipts_then_main_confirms_for_runner(self):
        message = self.verified_report()
        report = self.root / "report.md"
        report.write_text(message, encoding="utf-8")
        self.network.side_effect = [response(receipt(31)), response(receipt(32))]
        with patch.object(sender.base, "split_message", return_value=["첫 부분", "둘째 부분"]), \
             patch.object(sys, "argv", ["sender", str(report)]):
            self.assertEqual(sender.main(), 0)
        self.assert_seen_unchanged()
        confirm = self.read(self.confirm_path)
        pending = self.read(self.pending_path)
        self.assertEqual(confirm["status"], "confirmed")
        self.assertEqual(confirm["message_ids"], [31, 32])
        self.assertTrue(confirm["recipient_verified"])
        self.assertEqual(pending["telegram_message_ids"], [31, 32])
        self.assertTrue(pending["recipient_verified"])
        self.assertEqual(pending["last_successful_message_sha256"], clinical.report_digest(message))
        self.assertEqual(pending["report_sha256"], confirm["report_sha256"])
        self.assertEqual(pending["message_sha256"], confirm["message_sha256"])
        self.assertEqual(confirm["verified_event_keys"], [clinical.EVENT_005])
        self.assertEqual(pending["verified_event_keys"], confirm["verified_event_keys"])
        self.assertEqual(bio_runner.verified_intismeran_receipt(
            report, self.pending_path, self.confirm_path, self.state_path
        )["message_ids"], [31, 32])
        self.assertNotIn("intismeran_delivery_pending", pending)
        # The existing integrated runner promotes the pending file only after
        # successful sender completion and confirmation creation.
        sender.atomic_json(self.state_path, pending)
        with self.assertRaisesRegex(RuntimeError, "already delivered"):
            sender.send_message(message)
        self.assertEqual(self.network.call_count, 2)

    def test_report_and_delivered_text_fingerprints_survive_sender_wrapper(self):
        message = self.verified_report()
        report = self.root / "report.md"
        report.write_text(message, encoding="utf-8")
        original_send = sender.send_message
        guarded = message + "\n한국어 검사 후 표기"
        self.network.side_effect = [response(receipt(31))]
        with patch.object(sender, "send_message", side_effect=lambda text: original_send(guarded)), \
             patch.object(sys, "argv", ["sender", str(report)]):
            self.assertEqual(sender.main(), 0)
        confirm = self.read(self.confirm_path)
        pending = self.read(self.pending_path)
        self.assertEqual(confirm["report_sha256"], clinical.report_digest(message))
        self.assertEqual(confirm["message_sha256"], clinical.report_digest(guarded))
        self.assertNotEqual(confirm["report_sha256"], confirm["message_sha256"])
        self.assertEqual(pending["message_sha256"], confirm["message_sha256"])
        self.assertEqual(
            self.read(self.state_path)["intismeran_delivery_pending"]["report_digest"],
            confirm["message_sha256"],
        )
        self.assertEqual(bio_runner.verified_intismeran_receipt(
            report, self.pending_path, self.confirm_path, self.state_path
        )["message_ids"], [31])

    def test_actual_recovery_template_passes_production_korean_guard_offline(self):
        row = {
            "url": "https://www.merck.com/news/interpath-005-results/",
            "body": "No new safety signals were observed.", "day": clinical.RECOVERY_DAY,
        }
        report = clinical.report_005([row], {
            "count": 230, "type": "ESTIMATED", "primary": "2027-04-23",
            "completion": "2031-10-20", "iv": True,
        })
        with patch.object(bio_korean_guard, "translate_to_korean",
                          side_effect=AssertionError("no translation request")):
            guarded = ensure_korean_text(report)
        self.assertIn(clinical.REPORT_HEADER, guarded)
        self.assertIn("230", guarded)
        self.network.assert_not_called()


if __name__ == "__main__":
    unittest.main()
