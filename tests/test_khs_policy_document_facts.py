import copy
import contextlib
import datetime as dt
import html
import json
import tempfile
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import khs_policy_document_facts as facts
from scripts import khs_policy_alert_router as router
from scripts import khs_policy_alert_explainer as explainer
from scripts import khs_policy_telegram_formatter as formatter
from scripts import khs_telegram_delivery_guard as guard
from scripts import khs_policy_seen_finalize as finalize
from scripts import khs_policy_runtime_patch as runtime


NOW = dt.datetime(2026, 12, 31, 17, 0, tzinfo=facts.KST)


def source_fixture(spec):
    texts = ["\n".join(source["assertions"]) for source in [spec, *spec.get("supplements", [])]]
    if spec["key"].startswith("kr-welded"):
        texts[0] += "\n" + "\n".join([
            "Hyundai Steel Pipe Co., Ltd 1.11", "SeAH Steel Corporation 0.59",
            "AJU Besteel 0.81", "EEW Korea 0.81", "Husteel 0.81",
            "Kumkang Kind 0.81", "NEXTEEL 0.81",
        ])
    return texts


def profile(spec):
    return facts.build_profile(spec, source_fixture(spec), [])


class PolicyDocumentFactsTests(unittest.TestCase):
    def test_recovered_fact_sheet_and_order_share_one_policy_key(self):
        first = facts.RECOVERED_SPECS[0]
        main = facts.matching_spec({"link": first["url"]})
        duplicate = facts.matching_spec({"link": first["supplements"][0]["url"]})
        self.assertIs(main, duplicate)
        self.assertEqual(facts.fingerprint(main), facts.fingerprint(duplicate))
        self.assertNotIn(first, facts.SPECS)

    def test_material_span_rejects_new_exception_even_if_old_markers_survive(self):
        import hashlib
        value = "Scope: all transfers prohibited. Exception: licensed aid only. End."
        span = facts.normalize(value).split("end.")[0]
        spec = {"key": "test", "assertions": ["all transfers prohibited", "licensed aid only"],
                "material_spans": [{"start": "Scope:", "end": "End.", "sha256": hashlib.sha256(span.encode()).hexdigest()}]}
        self.assertEqual(facts.source_errors(spec, [value]), [])
        changed = value.replace("End.", "New exception: all commercial transfers. End.")
        self.assertIn("source_0:material_conditions_changed", facts.source_errors(spec, [changed]))

    def test_thermal_paper_rate_must_match_company_not_just_appear_somewhere(self):
        spec = {"key": "test", "assertions": ["1.85", "26.74"],
                "company_rates": [["Koehler Paper SE; Koehler Kehl GmbH", "1.85"], ["PCM", "26.74"]]}
        good = "Koehler Paper SE; Koehler Kehl GmbH .... 1.85 PCM .... 26.74"
        wrong = "Koehler Paper SE; Koehler Kehl GmbH .... 26.74 PCM .... 1.85"
        self.assertEqual(facts.source_errors(spec, [good]), [])
        self.assertEqual(len(facts.source_errors(spec, [wrong])), 2)

    def test_recovered_briefs_keep_scope_exception_and_stage_limitations(self):
        somalia, thermal = facts.RECOVERED_SPECS
        body = str(somalia)
        for value in ("해외 지점", "인도적 지원", "상업활동", "자동으로 면제", "이전에 맺은 계약", "발효시각·유예기간"):
            self.assertIn(value, body)
        for value in ("1.85%", "26.74%", "8.38%", "0.50%", "6.27%", "35일", "90일", "17:00", "최종결과", "독일산"):
            self.assertIn(value, str(thermal))

    def test_all_six_documents_have_distinct_event_identity(self):
        self.assertEqual(len(facts.SPECS), 6)
        profiles = [profile(spec) for spec in facts.SPECS]
        self.assertEqual(len({item["fingerprint"] for item in profiles}), 6)
        self.assertEqual(len(router.dedupe_alerts(profiles + copy.deepcopy(profiles))), 6)

    def test_exact_url_and_dated_reuters_reprints(self):
        for spec in facts.SPECS:
            self.assertEqual(facts.matching_spec({"link": spec["url"] + "?utm_source=test"}), spec)
            if spec.get("title_pattern"):
                item = {"original_title": spec["title_pattern"], "published_kst": "2026-12-31T12:00:00+09:00"}
                self.assertEqual(facts.matching_spec(item), spec)
                item["published_kst"] = "2027-12-31"
                self.assertIsNone(facts.matching_spec(item))

    def test_missing_fact_or_annex_is_not_verified(self):
        for spec in facts.SPECS:
            texts = source_fixture(spec)
            texts[0] = "Unblock Federal Register access"
            with self.assertRaises(ValueError):
                facts.build_profile(spec, texts, [])
            if spec.get("supplements"):
                with self.assertRaises(ValueError):
                    facts.build_profile(spec, source_fixture(spec)[:1], [])

    def test_company_rates_cannot_be_swapped(self):
        spec = facts.SPECS[0]
        texts = source_fixture(spec)
        texts[0] = texts[0].replace("Hyundai Steel Pipe Co., Ltd\n1.11", "Hyundai Steel Pipe Co., Ltd\n0.59")
        texts[0] = texts[0].replace("Hyundai Steel Pipe Co., Ltd 1.11", "Hyundai Steel Pipe Co., Ltd 0.59")
        self.assertTrue(any("company_rate_mismatch" in value for value in facts.source_errors(spec, texts)))

    def test_profile_tampering_cannot_reach_renderer(self):
        for spec in facts.SPECS:
            original = profile(spec)
            self.assertIsNotNone(facts.verified_spec(original))
            for key in ("source_body", "title_ko", "policy_plain_summary", "link", "document_fact_digest"):
                item = dict(original, **{key: "altered"})
                self.assertIsNone(facts.verified_spec(item))
                with self.assertRaises(ValueError):
                    facts.render_lines(item)

    def test_explainer_and_router_preserve_source_profile(self):
        for spec in facts.SPECS:
            item = profile(spec)
            explained = explainer.ensure_explained(item)
            router.apply_router_overrides(explained)
            self.assertEqual(explained["title_ko"], spec["headline"])
            self.assertEqual(explained["policy_plain_summary"], spec["core"])
        self.assertEqual(len(router.select_sendable_policy_alerts([profile(s) for s in facts.SPECS], NOW)), 6)

    def test_production_runtime_patch_preserves_document_classification(self):
        module = types.ModuleType("_policy_source_test")
        module.__file__ = str(facts.ROOT / "scripts/khs_policy_watch.py")
        source = runtime.patch_watch_source(Path(module.__file__).read_text(encoding="utf-8"))
        with patch.dict(sys.modules, {module.__name__: module}):
            exec(compile(source, module.__file__, "exec"), module.__dict__)
            with patch.object(module.document_facts, "verify_live", side_effect=profile):
                for spec in facts.SPECS:
                    result = module.classify_item({"title": spec["original_title"], "link": spec["url"],
                                                   "source": spec["source"], "summary": ""})
                    self.assertEqual(result["document_fact_key"], spec["key"])
                    self.assertIsNotNone(facts.verified_spec(result))

    def test_final_guard_and_telegram_split_keep_every_field(self):
        items = [profile(spec) for spec in facts.SPECS]
        body = router.render_policy_report(items, NOW)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            lane = guard.Lane("policy", root / "title.txt", root / "body.md", root / "alerts.json")
            lane.json.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
            lane.title.write_text("정책 워치: 원문 대조 정정", encoding="utf-8")
            lane.body.write_text(body, encoding="utf-8")
            guard.guard_lane(lane)
            self.assertTrue(lane.body.exists(), "Source-specific corrections were quarantined")
            prepared = lane.body.read_text(encoding="utf-8")
            parts = formatter.prepare_telegram_messages(lane.title.read_text(encoding="utf-8"), prepared)
            joined = html.unescape("\n".join(parts))
            parser = facts.SourceTextParser()
            parser.feed(joined)
            visible = "".join(parser.parts)
            self.assertGreater(len(parts), 1)
            self.assertTrue(all(len(part) <= 4096 for part in parts))
            for spec in facts.SPECS:
                for value in [spec["headline"], spec["core"], spec["scope"], spec["limit"], spec["next"],
                              *spec["conditions"], *spec["timeline"]]:
                    self.assertIn(value, visible)
                self.assertIn(f'<a href="{spec["url"]}">원문</a>', joined)
            self.assertNotIn("반덤핑·상계관세 예비결정 공표", joined)

    def test_old_generic_messages_are_rejected_at_last_boundary(self):
        for title in facts.GENERIC_TITLES | {"미 상무부, 한국산 제품 반덤핑·상계관세 예비결정 공표"}:
            self.assertTrue(facts.generic_reason(title, ""))
            self.assertTrue(formatter.validate_final_policy_message(title, "- 핵심: 구체적인 내용입니다."))
        for core in facts.GENERIC_CORES:
            self.assertEqual(facts.generic_reason("구체적인 정책 제목", core), "generic_policy_core")
        self.assertFalse(facts.generic_reason("FCC, 800MHz 드론 통신 허용 의결", "기존 면허 대역의 항공 중 이용 제한을 해제합니다."))

    def test_guard_rejects_omitted_exception(self):
        item = profile(facts.SPECS[0])
        body = router.render_policy_report([item], NOW)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            lane = guard.Lane("policy", root / "title.txt", root / "body.md", root / "alerts.json")
            lane.title.write_text("정책 워치: 송유관 재심", encoding="utf-8")
            lane.json.write_text(json.dumps([item], ensure_ascii=False), encoding="utf-8")
            lane.body.write_text(body.replace(facts.SPECS[0]["conditions"][0], ""), encoding="utf-8")
            guard.guard_lane(lane)
            self.assertFalse(lane.body.exists())

    def test_only_matching_confirmed_telegram_bundle_acknowledges_corrections(self):
        key = facts.fingerprint(facts.SPECS[0])
        title = "정책 워치: 원문 대조 정정·보완 1건"
        for status, sent, ack_title, message_id, expected in [
            ("partial", 1, title, 1, False), ("confirmed", 0, title, 1, False),
            ("confirmed", 1, "다른 정책", 1, False), ("confirmed", 1, title, 0, False),
            ("confirmed", 1, title, 1, True),
        ]:
            with self.subTest(status=status, sent=sent, title=ack_title, message_id=message_id), \
                 tempfile.TemporaryDirectory() as temporary, contextlib.ExitStack() as stack:
                root = Path(temporary)
                for name, value in {
                    "DATA": root, "PENDING_PATH": root / "pending.json", "SEEN_PATH": root / "seen.json",
                    "DELIVERY_PATH": root / "receipt.json", "POLICY_TITLE_PATH": root / "title.txt",
                }.items():
                    stack.enter_context(patch.object(finalize, name, value))
                stack.enter_context(patch.object(finalize, "finalize_confirmed_domestic_stablecoin"))
                stack.enter_context(patch.object(finalize, "finalize_confirmed_outbound_alert"))
                stack.enter_context(patch.object(finalize, "surviving_fingerprints", return_value={key}))
                finalize.POLICY_TITLE_PATH.write_text(title, encoding="utf-8")
                finalize.PENDING_PATH.write_text(json.dumps({"seen": {key: {"title": title}}}), encoding="utf-8")
                finalize.DELIVERY_PATH.write_text(json.dumps({
                    "status": status, "sent": sent,
                    "sent_titles": [{"route": "policy", "title": ack_title}],
                    "message_ids": [{"route": "policy", "message_id": message_id}],
                }), encoding="utf-8")
                finalize.main()
                self.assertEqual(finalize.SEEN_PATH.exists(), expected)

    def test_acknowledged_corrections_are_not_fetched_or_sent_again(self):
        seen = {facts.fingerprint(spec): NOW.isoformat() for spec in facts.SPECS}
        with patch.object(facts, "verify_live") as fetch:
            self.assertEqual(facts.collect_unseen(seen, NOW, requested=True), [])
            fetch.assert_not_called()
        with patch.object(facts, "verify_live", side_effect=profile):
            self.assertEqual(len(facts.collect_unseen({}, NOW, requested=True)), 6)
            self.assertEqual(len(facts.collect_unseen(seen, NOW)), 0)

    def test_failed_fetch_is_withheld_not_filled_with_generic_text(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(facts, "ROOT", Path(temporary)), \
             patch.object(facts, "fetch_evidence", return_value=("", {"status": 502})):
            self.assertIsNone(facts.verify_live(facts.SPECS[0]))
            manifest = next((Path(temporary) / "out/policy_document_evidence").glob("*/manifest.json"))
            self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["status"], "withheld")

    def test_catchup_window_does_not_repeat_old_news_forever(self):
        with patch.object(facts, "verify_live") as fetch:
            self.assertEqual(facts.collect_unseen({}, NOW + dt.timedelta(days=10)), [])
            fetch.assert_not_called()

    def test_chinese_charset_and_html_controls(self):
        raw = '<meta charset="gb2312"><nav>广告</nav><p>加拿大 &amp; 中国</p><script>bad()</script>'
        text = facts.extract_text(raw.encode("gb18030"), "https://m.mof.gov.cn/test")
        self.assertIn("加拿大 & 中国", text)
        self.assertNotIn("广告", text)
        self.assertNotIn("bad()", text)

    def test_pull_request_cannot_start_live_watch(self):
        workflow = (facts.ROOT / ".github/workflows/khs-policy-watch.yml").read_text(encoding="utf-8")
        watch_condition = workflow.split("\n  watch:\n", 1)[1].split("runs-on:", 1)[0]
        self.assertIn("github.event_name != 'pull_request'", watch_condition)
        contract_step = workflow.split("- name: Verify policy Telegram delivery contract", 1)[1].split("- name:", 1)[0]
        self.assertIn("KHS_POLICY_DEC31_CORRECTIONS: 'false'", contract_step)


if __name__ == "__main__":
    unittest.main()
