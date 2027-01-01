import copy
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import khs_policy_source_contract as c
from scripts.khs_policy_telegram_formatter import format_policy_message, prepare_telegram_messages, validate_final_policy_message


TITLE = "한국산 강관 반덤핑 행정재심 예비결과와 의견서 제출 일정"
CORE = "미 상무부는 한국산 강관의 반덤핑 행정재심 예비결과를 공표했습니다. 이는 상계관세 결정이 아닙니다."
SCOPE = "적용 대상은 한국산 용접 송유관이며 전체 한국산 제품에는 적용하지 않습니다."
CONDITION = "현대스틸파이프 1.11%, 세아제강 0.59%이며 새 예치율은 최종결과 게재 이후 수입 신고분에만 적용됩니다."
EXCEPTION = "예외: 0.50% 미만의 최종마진에는 현금예치율 0%를 적용하며 이전에 수입한 물량에는 새 예치율을 적용하지 않습니다."
TIMELINE = "2026년 12월 30일 예비결과 게재, 게재 후 30일 이내 의견서를 제출합니다. 최종결과 날짜는 미정입니다."
URL = "https://www.federalregister.gov/documents/2026/12/30/2026-26505/example"


def document(url=URL):
    return {"title": TITLE, "url": url, "canonical_url": url, "links": [],
            "blocks": [("Summary", CORE), ("Scope", SCOPE), ("Conditions", CONDITION),
                       ("Exceptions", EXCEPTION), ("Dates", TIMELINE)],
            "evidence": [{"url": url, "status": 200, "sha256": "test-only"}]}


def fetch(url, folder):
    return document(url)


class SourceContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "out").mkdir()

    def contract(self, url=URL):
        return c.build_contract({"link": url}, self.root, fetch, lambda x: x)

    def prepare(self, *, other_lane=False):
        snapshot = {"khs_policy_watch": {"items": [{"link": URL, "fingerprint": "first"}]}}
        if other_lane:
            snapshot["khs_trusted_policy_news"] = {"items": [{"items": [{"link": "https://news.example/reprint"}], "fingerprint": "second"}]}
        c.write_json(self.root / "out/khs_policy_source_candidates.json", snapshot)
        return c.run(self.root, fetch=fetch, translator=lambda x: x)

    def test_all_required_sections_include_complete_source_conditions(self):
        item = self.contract()
        body = c.render_contract(item, 1)
        for value in [CORE, SCOPE, CONDITION, EXCEPTION, TIMELINE]:
            for sentence in re.split(r"(?<=[다요][.!?])\s+", value):
                self.assertIn(sentence, body)
        for label in ["핵심", "적용 대상", "조건·예외", "타임라인"]:
            self.assertIn(label, body)
        self.assertNotIn("상계관세 예비결정 공표", body)

    def test_operative_rate_and_effective_date_stay_in_core_not_background(self):
        doc = document()
        first = "The Proclamation imposes a 15% tariff on imports of refined copper, including copper alloys, effective January 1, 2027."
        second = "The Proclamation also imposes a 30% tariff on imports of refined copper, including copper alloys, effective January 1, 2028."
        doc["blocks"] = [("", "Today the President signed a Proclamation under Section 232 of the Trade Expansion Act of 1962."),
                         ("", first), ("", second), ("", "Over decades the United States off-shored the industry to foreign competition including subsidies.")]
        sections = c.material_blocks(doc)
        self.assertEqual(sections["core"], [first, second])
        self.assertIn(first, sections["scope"])
        translated = [{"section": "core", "original": first, "korean": "정제 구리 수입품에 2027년 1월 1일부터 15% 관세를 부과합니다."}]
        view, _ = c.readable_sections(sections, translated)
        self.assertIn("15%", view["core"][0])
        self.assertNotIn("Over decades", str(sections))

    def test_delivery_digest_allows_material_change_at_same_url(self):
        a = self.contract()
        b = copy.deepcopy(a)
        b["version_key"] = "new-rate-version"
        self.assertNotEqual(c.delivery_material_digest({"contracts": [a]}, "policy", "same-url-digest"),
                            c.delivery_material_digest({"contracts": [b]}, "policy", "same-url-digest"))
        self.assertEqual(c.delivery_material_digest({}, "policy", "legacy"), "legacy")

    def test_headline_promotes_verified_scope_rate_and_date(self):
        core = "이 선언문은 2027년 1월 1일부터 구리 합금을 포함한 정제 구리 수입품에 대해 15%의 종가 관세를 부과합니다."
        title = c.source_bound_headline("미국 산업 보호를 통해 국가 안보 위험 해결", [core], "https://www.whitehouse.gov/fact-sheets/example")
        for value in ("미국", "2027년 1월 1일", "구리 합금", "15%"):
            self.assertIn(value, title)
        self.assertNotIn("이 선언문", title)

    def test_english_dates_are_not_merged_as_thousands(self):
        self.assertEqual(c.numbers("December 30,2026"), {"12", "30", "2026"})
        self.assertEqual(c.numbers("$1,200.50 and 20,000 units"), {"1,200.50", "20,000"})

    def test_modal_may_is_not_a_fifth_month_or_missing_number(self):
        self.assertEqual(c.numbers("The Secretary may issue licenses. May the agency act?"), set())
        self.assertEqual(c.numbers("May 6, 2027; in May 2028 the agency may act."), {"5", "6", "2027", "2028"})

    def test_persistence_keeps_delivery_bundles_atomic(self):
        old = {"status": "complete", "recorded_at_utc": "2026-12-31T09:35:00+00:00",
               "receipt": {"digest": "old", "confirmed_message_ids": [841]},
               "parts": ["old text"], "lane": {"contracts": [{"version_key": "old"}]}}
        new = {"status": "partial", "recorded_at_utc": "2026-12-31T10:26:00+00:00",
               "receipt": {"digest": "new", "confirmed_message_ids": [842]},
               "parts": ["new part 1", "new part 2"], "lane": {"contracts": [{"version_key": "new"}]}}
        base = {"partial": {"body.md": old}, "sent": {"old": {"message_ids": [841]}}}
        pending = {"partial": {"body.md": new}, "sent": {"new": {"message_ids": [842]}}}
        merged = c.merge_persisted_state(base, pending)
        self.assertEqual(merged["partial"]["body.md"], new)
        self.assertEqual(set(merged["sent"]), {"old", "new"})
        self.assertEqual(base["partial"]["body.md"], old)
        self.assertEqual(c.merge_persisted_state(merged, pending), merged)

    def test_persistence_does_not_regress_completed_bundle_or_rewrite_receipt(self):
        complete = {"status": "complete", "recorded_at_utc": "2026-12-31T10:26:00+00:00",
                    "receipt": {"digest": "same", "confirmed_message_ids": [842, 843]},
                    "parts": ["one", "two"]}
        retry = {**complete, "status": "partial", "recorded_at_utc": "2026-12-31T10:27:00+00:00",
                 "receipt": {"digest": "same", "confirmed_message_ids": [842]}}
        base = {"partial": {"body.md": complete}, "sent": {"event": {"message_ids": [842, 843]}}}
        pending = {"partial": {"body.md": retry}, "sent": {"event": {"message_ids": [999]}}}
        result = c.merge_persisted_state(base, pending)
        self.assertEqual(result, base)
        self.assertEqual(c.merge_persisted_state({"partial": {"body.md": retry}},
                                                {"partial": {"body.md": complete}})["partial"]["body.md"], complete)

    def test_persistence_rejects_older_bundle_and_replaces_queue_record(self):
        recent = {"status": "partial", "recorded_at_utc": "2026-12-31T10:26:00+00:00", "receipt": {"digest": "recent"}}
        old = {"status": "complete", "recorded_at_utc": "2026-12-31T09:00:00+00:00", "receipt": {"digest": "old"}}
        base = {"partial": {"body.md": recent}, "pending": {"url": {"status": "pending", "candidate": {"items": ["old"]}}}}
        queued = {"status": "delivered", "candidate": {"items": ["new"]}}
        result = c.merge_persisted_state(base, {"partial": {"body.md": old}, "pending": {"url": queued}})
        self.assertEqual(result["partial"]["body.md"], recent)
        self.assertEqual(result["pending"]["url"], queued)

    def test_workflow_uses_atomic_source_contract_state_merge(self):
        workflow = (c.ROOT / ".github/workflows/khs-policy-watch.yml").read_text(encoding="utf-8")
        self.assertIn('if pending_path.name == "khs_policy_source_contract_state.json":', workflow)
        self.assertIn("merged = merge_persisted_state(base, pending)", workflow)
        self.assertEqual(c.validate_translation("The Secretary may issue licenses.", "장관은 허가를 발급할 수 있습니다."),
                         "장관은 허가를 발급할 수 있습니다.")
        with self.assertRaisesRegex(ValueError, "translation_numeric_fidelity"):
            c.validate_translation("The tariff is 15% from May 6, 2027.", "2027년 5월 6일부터 30% 관세입니다.")

    def test_remittance_prohibition_is_a_financial_policy(self):
        doc = document("https://www.whitehouse.gov/fact-sheets/transfer-order")
        doc["title"] = "Ending Money Transfers to Somalia"
        doc["blocks"] = [("", "The Order prohibits direct or indirect remittances to Somalia from or through the United States."),
                         ("", "Humanitarian assistance requires Treasury authorization.")]
        self.assertIn("remittances", c.material_blocks(doc)["core"][0])

    def test_reviewed_identity_tracks_original_not_korean_copyediting(self):
        from scripts.khs_policy_document_facts import RECOVERED_SPECS
        spec = copy.deepcopy(RECOVERED_SPECS[0])
        before = c.profile_source_units(spec, [spec["core"]])
        self.assertEqual(before, c.profile_source_units(spec, ["같은 사실을 더 읽기 쉽게 정리한 문장입니다."]))
        spec["material_spans"][0]["sha256"] = "changed-original-conditions"
        self.assertNotEqual(before, c.profile_source_units(spec, [spec["core"]]))

    def test_http_200_access_screen_uses_public_govinfo_copy(self):
        url = "https://www.federalregister.gov/documents/2026/12/30/2026-26501/thermal-paper-from-germany"
        title = "Thermal Paper From Germany: Preliminary Results of Antidumping Duty Administrative Review"
        raws = [b"<title>Request Access</title><h1>Request Access</h1><p>Your request was flagged. Complete the CAPTCHA.</p>",
                ("<title>Federal Register Volume 91</title><pre>" + title + "\n\nAGENCY: Department of Commerce.\n\n"
                 "The Department of Commerce announces preliminary antidumping duty administrative review results for thermal paper from Germany.\n\n"
                 "Koehler Paper SE: 1.85 percent. The final result will govern deposits.</pre>").encode()]
        def fresh(address, folder, index):
            raw = raws[index]
            path = folder / f"source-{index}.raw"
            path.write_bytes(raw)
            return raw.decode(), {"url": address, "status": 200, "raw_path": str(path),
                                  "final_url": "https://unblock.federalregister.gov/" if index == 0 else address}
        with patch.object(c, "fetch_evidence", side_effect=fresh) as retrieve:
            doc = c.fetch_single_document(url, self.root)
        self.assertEqual(retrieve.call_count, 2)
        self.assertEqual(doc["title"], title)
        self.assertEqual(doc["evidence"][0]["parse_error"], "blocked_source_page")
        self.assertIn("www.govinfo.gov", doc["url"])
        self.assertEqual(doc["canonical_url"], url)

    def test_reviewed_exclusion_is_bound_to_fresh_content_not_url_forever(self):
        doc = document("https://www.whitehouse.gov/briefings-statements/public-event")
        decision = {"url": doc["url"], "reason": "reviewed_non_market_event", "explanation": "행사 소개",
                    "content_digest": c.digest([c.normalize(doc["title"]), *[c.normalize(v) for _, v in doc["blocks"]]])}
        c.write_json(self.root / "out/khs_policy_source_candidates.json", {"khs_policy_watch": {"items": [{"link": doc["url"]}]}})
        with patch.object(c, "REVIEWED_EXCLUSIONS", [decision]):
            result = c.run(self.root, fetch=lambda *args: doc, translator=lambda x: x)
            self.assertEqual(len(result["excluded"]), 1)
            self.assertEqual(result["withheld"], [])
            self.assertEqual(result["lanes"], {})
            state = c.read_json(self.root / c.STATE, {})
            self.assertEqual(next(iter(state["pending"].values()))["status"], "excluded")
            doc["blocks"].append(("", "New tariff rate of 10% applies from January 1, 2027."))
            self.assertIsNone(c.reviewed_exclusion(doc))

    def test_foreign_amount_is_not_rescaled_by_translation(self):
        import io
        from urllib.parse import parse_qs, urlsplit
        def translated_response(request, **kwargs):
            query = parse_qs(urlsplit(request.full_url).query)["q"][0]
            self.assertNotIn("$3 billion", query)
            response = query.replace("The regulation requires", "이 규정은").replace("in funds.", "의 자금을 요구합니다.")
            return io.BytesIO(json.dumps([[[response]]]).encode())
        with patch.object(c, "urlopen", side_effect=translated_response):
            result = c.translate("The regulation requires $3 billion in funds.")
        self.assertIn("$3 billion", result)

    def test_combined_source_fact_is_shown_once_without_empty_reference_fields(self):
        item = self.contract()
        item["sections"]["scope"] = item["sections"]["core"][:]
        body = c.render_contract(item, 1)
        self.assertEqual(body.count(item["sections"]["core"][0]), 1)
        self.assertNotIn("항목의 해당 원문", body)
        self.assertNotIn("별도 대상 정의", body)

    def test_primary_currency_scope_preserves_audi_and_money_precision(self):
        from scripts import khs_policy_telegram_formatter as f
        source = "In October 2026, Audi announced $4 billion. AUD 200 and 200 AUD."
        with f.primary_policy_display_scope():
            amounts = f.extract_foreign_amounts(source)
            self.assertEqual([(x["code"], x["amount"]) for x in amounts],
                             [("USD", 4_000_000_000), ("AUD", 200), ("AUD", 200)])
            self.assertEqual(f.format_krw_amount(4_000_000_000 * 1330.65), "5조3,226억원")
            text, codes = f._convert_text("2026, Audi는 $4 billion 투자", {"USD": {"value": 1330.65}})
            self.assertIn("2026, Audi", text)
            self.assertNotIn("Aud(", text)
            self.assertEqual(codes, {"USD"})
        self.assertFalse(f._PRIMARY_POLICY_DISPLAY.get())

    def test_primary_compact_projection_preserves_all_operative_facts(self):
        from scripts import khs_policy_telegram_formatter as f
        item = self.contract()
        metadata = "원문 공개시각(원문 메타데이터 표기): 2026-12-31T21:25:49+00:00"
        item["pairs"].append({"section": "timeline", "original": metadata, "korean": metadata})
        item["sections"]["timeline"].append(metadata)
        before = copy.deepcopy(item["pairs"])
        units = copy.deepcopy(item["source_units"])
        item["sections"]["scope"] = [*item["sections"]["scope"], item["sections"]["core"][0]]
        body = c.render_primary_compact_contract(item, 1)
        self.assertNotIn(metadata, body)
        self.assertNotIn("별도 대상 정의", body)
        self.assertNotIn("- 세부 내용:", body)
        self.assertEqual(item["pairs"], before)
        self.assertEqual(item["source_units"], units)
        self.assertEqual(body.count(item["sections"]["core"][0]), 1)
        lane = {"body_name": "khs_policy_watch_alert.md", "contracts": [item]}
        with f.primary_policy_display_scope():
            title, formatted = format_policy_message("정책 워치: " + item["headline"], body, rates={})
            parts = prepare_telegram_messages(title, formatted)
            self.assertEqual(validate_final_policy_message(title, formatted), [])
            c.require_final_fields(lane, parts)
            self.assertNotIn("<blockquote expandable>", " ".join(parts))
            with self.assertRaisesRegex(RuntimeError, "field_lost"):
                c.require_final_fields(lane, [x.replace(EXCEPTION, "") for x in parts])
        self.assertIn(metadata, c.render_contract(item, 1))

    def test_translation_retries_transient_http_errors_only(self):
        import io
        from urllib.error import HTTPError
        result = "새 규정을 시행합니다."
        responses = [HTTPError("https://translate.googleapis.com", 503, "retry", {}, None),
                     io.BytesIO(json.dumps([[[result]]]).encode())]
        with patch.object(c, "urlopen", side_effect=responses) as request, patch.object(c.time, "sleep"):
            self.assertEqual(c.translate("The new rule is adopted."), result)
            self.assertEqual(request.call_count, 2)
        with patch.object(c, "urlopen", side_effect=HTTPError("https://translate.googleapis.com", 403, "blocked", {}, None)) as request:
            with self.assertRaisesRegex(ValueError, "translation_http_403"):
                c.translate("The new rule is adopted.")
            self.assertEqual(request.call_count, 1)

    def test_translation_cache_never_replaces_fresh_source_fetch(self):
        self.prepare()
        source_calls = []
        def fresh(url, folder):
            source_calls.append(url)
            return fetch(url, folder)
        with patch.object(c, "translate", side_effect=RuntimeError("must use verified exact-input translation")):
            result = c.run(self.root, fetch=fresh, translator=c.translate)
        self.assertTrue(source_calls)
        self.assertEqual(len(result["lanes"]), 1)

    def test_partial_retry_keeps_original_wording_when_translation_changes(self):
        report = self.prepare()
        lane = report["lanes"]["khs_policy_watch_alert.md"]
        body = (self.root / "out/khs_policy_watch_alert.md").read_text(encoding="utf-8")
        c.checkpoint_contract(self.root, lane, {"status": "partial"}, [body])
        state = c.read_json(self.root / c.STATE, {})
        state["translations"] = {}
        c.write_json(self.root / c.STATE, state)
        result = c.run(self.root, fetch=fetch, translator=lambda value: value.replace("공표", "발표"))
        retry_lane = result["lanes"]["khs_policy_watch_alert.md"]
        c.require_final_fields(retry_lane, retry_lane["frozen_parts"])

    def test_unsent_prepared_wording_can_be_corrected(self):
        report = self.prepare()
        lane = report["lanes"]["khs_policy_watch_alert.md"]
        state = c.read_json(self.root / c.STATE, {})
        state["prepared"][lane["contracts"][0]["version_key"]]["block"] = "1. 오래된 미발송 시험문안"
        c.write_json(self.root / c.STATE, state)
        c.run(self.root, fetch=fetch, translator=lambda x: x)
        self.assertNotIn("오래된 미발송", (self.root / "out/khs_policy_watch_alert.md").read_text(encoding="utf-8"))

    def test_timestamp_never_becomes_effective_date(self):
        doc = document()
        doc["blocks"] = [("", CORE), ("", SCOPE)]
        doc["published"] = "2026-12-30T10:00:00-05:00"
        sections = c.material_blocks(doc)
        self.assertIn("원문 공개시각", sections["timeline"][0])
        self.assertNotIn("시행", sections["timeline"][0])

    def test_source_is_fetched_not_trusted_from_input(self):
        with patch.object(c, "fetch_document") as wrong:
            contract = c.build_contract({"link": URL, "source_body": "틀린 본문", "title_ko": "틀린 제목"}, self.root, fetch, lambda x: x)
        self.assertEqual(contract["headline"], TITLE)
        self.assertNotIn("틀린", json.dumps(contract, ensure_ascii=False))
        wrong.assert_not_called()

    def test_no_generic_or_title_only_send(self):
        doc = document()
        doc["blocks"] = [("", "통신 인프라 정책 시간표를 보는 일반적인 이야기입니다.")]
        with self.assertRaises(ValueError):
            c.material_blocks(doc)

    def test_entertainment_ai_keyword_is_not_market_policy(self):
        doc = document()
        doc["title"] = "AI 박물관 전시회"
        doc["blocks"] = [("", "AI로 옛 방송을 복원해 전시한다고 발표했습니다.")]
        with self.assertRaisesRegex(ValueError, "no_concrete_market_policy"):
            c.material_blocks(doc)

    def test_html_is_article_specific_not_related_news(self):
        raw = f'<html><title>{TITLE}</title><nav>관세 90% 확정</nav><article><h1>{TITLE}</h1><p>{CORE}</p><p>{SCOPE}</p><p>{CONDITION}</p><aside>다른 회사 100% 관세</aside><p>{EXCEPTION}</p><p>{TIMELINE}</p></article></html>'.encode()
        parsed = c.parse_document(raw, "", URL)
        body = json.dumps(parsed, ensure_ascii=False)
        self.assertNotIn("다른 회사", body)
        self.assertNotIn("90%", body)
        self.assertIn(EXCEPTION, body)

    def test_table_company_rate_pairs_preserved(self):
        raw = f'<html><title>{TITLE}</title><article><p>{CORE + SCOPE + TIMELINE}</p><table><tr><td>Hyundai Steel</td><td>1.11%</td></tr><tr><td>SeAH Steel</td><td>0.59%</td></tr></table></article></html>'.encode()
        parsed = c.parse_document(raw, "", URL)
        self.assertIn(("", "Hyundai Steel 1.11%"), parsed["blocks"])
        self.assertIn(("", "SeAH Steel 0.59%"), parsed["blocks"])

    def test_missing_annex_blocks_publication(self):
        doc = document()
        doc["links"] = [("/annex.pdf", "필수 별표")]
        with self.assertRaisesRegex(ValueError, "annex_requires_verification"):
            c.material_blocks(doc)
        doc["annexes_verified"] = ["https://www.federalregister.gov/annex.pdf"]
        self.assertTrue(c.material_blocks(doc))

    def test_oversized_document_not_silently_cut(self):
        doc = document()
        doc["blocks"].append(("Scope", SCOPE * 60))
        with self.assertRaisesRegex(ValueError, "no_truncation"):
            c.material_blocks(doc)

    def test_translation_empty_and_fragment_fail(self):
        for translated in ("", "중국산 로봇의 규제를..."):
            with self.assertRaises(ValueError):
                c.build_contract({"link": URL}, self.root, fetch, lambda x: translated)

    def test_pending_not_seen_after_source_failure(self):
        self.prepare()
        def failed(url, folder):
            raise ValueError("fresh_source_unavailable")
        report = c.run(self.root, fetch=failed, translator=lambda x: x)
        state = c.read_json(self.root / c.STATE, {})
        self.assertEqual(state["sent"], {})
        self.assertTrue(report["withheld"])
        self.assertTrue(all(row["status"] == "pending" for row in state["pending"].values()))
        self.assertFalse((self.root / "out/khs_policy_watch_alert.md").exists())

    def test_new_rate_does_not_count_as_duplicate(self):
        left = self.contract()
        def changed(url, folder):
            doc = document(url)
            doc["blocks"][2] = ("Conditions", CONDITION.replace("1.11%", "2.11%"))
            return doc
        right = c.build_contract({"link": URL}, self.root, changed, lambda x: x)
        self.assertFalse(c.same_event(left, right))

    def test_new_exception_does_not_count_as_duplicate(self):
        left = self.contract()
        def changed(url, folder):
            doc = document(url)
            doc["blocks"].append(("Exceptions", "단, 연구 목적의 수입은 이번 규정에서 제외됩니다."))
            return doc
        right = c.build_contract({"link": URL}, self.root, changed, lambda x: x)
        self.assertFalse(c.same_event(left, right))

    def test_new_legal_stage_is_deliverable(self):
        left = self.contract()
        def changed(url, folder):
            doc = document(url)
            doc["blocks"][0] = ("Summary", CORE.replace("예비결과", "최종결과"))
            return doc
        right = c.build_contract({"link": URL}, self.root, changed, lambda x: x)
        self.assertFalse(c.same_event(left, right))

    def test_publisher_timestamp_does_not_make_a_new_policy_event(self):
        def with_stamp(stamp):
            def fetch_stamped(url, folder):
                doc = document(url)
                doc["published"] = stamp
                doc["blocks"].append(("", stamp[:10].replace("-", "/") + " 来源：发布机构"))
                return doc
            return fetch_stamped
        a = c.build_contract({"link": URL}, self.root, with_stamp("2026-12-30T12:00:00Z"), lambda x: x)
        b = c.build_contract({"link": "https://example.gov/reprint"}, self.root,
                             with_stamp("2027-01-01T10:00:00Z"), lambda x: x)
        self.assertTrue(c.same_event(a, b))
        self.assertNotEqual(a["sections"]["timeline"], b["sections"]["timeline"])

    def test_changed_effective_date_remains_material(self):
        a = self.contract()
        def changed(url, folder):
            doc = document(url)
            doc["blocks"].append(("Dates", "2027년 2월 1일부터 새 규정을 시행합니다."))
            return doc
        b = c.build_contract({"link": URL}, self.root, changed, lambda x: x)
        self.assertFalse(c.same_event(a, b))

    def test_cross_lane_reprint_sends_once(self):
        report = self.prepare(other_lane=True)
        self.assertEqual(len(report["lanes"]), 1)
        self.assertEqual(len(report["duplicates"]), 1)

    def test_final_formatter_preserves_all_fields_and_clickable_link(self):
        report = self.prepare()
        lane = report["lanes"]["khs_policy_watch_alert.md"]
        body = (self.root / "out/khs_policy_watch_alert.md").read_text(encoding="utf-8")
        title, formatted = format_policy_message(lane["title"], body, rates={})
        parts = prepare_telegram_messages(title, formatted)
        self.assertEqual(validate_final_policy_message(title, formatted), [])
        c.require_final_fields(lane, parts)
        self.assertTrue(all(len(part) <= 4096 for part in parts))
        self.assertIn('<a href="', " ".join(parts))

    def test_final_removed_exception_is_blocked(self):
        report = self.prepare()
        lane = report["lanes"]["khs_policy_watch_alert.md"]
        body = (self.root / "out/khs_policy_watch_alert.md").read_text(encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "field_lost"):
            c.require_final_fields(lane, [body.replace(EXCEPTION, "")])

    def test_changed_body_cannot_bypass_source_binding(self):
        report = self.prepare()
        lane = report["lanes"]["khs_policy_watch_alert.md"]
        with self.assertRaises(RuntimeError):
            c.require_contract(self.root, "khs_policy_watch_alert.md", lane["title"], "다른 본문")

    def test_missing_manifest_blocks_send(self):
        with self.assertRaises(RuntimeError):
            c.require_contract(self.root, "khs_policy_watch_alert.md", "제목", "내용")

    def test_no_duplicate_after_confirmed_delivery(self):
        report = self.prepare()
        lane = report["lanes"]["khs_policy_watch_alert.md"]
        body = (self.root / "out/khs_policy_watch_alert.md").read_text(encoding="utf-8")
        c.confirm(self.root, lane, {"confirmed_message_ids": [456]}, [body], "policy")
        second = c.run(self.root, fetch=fetch, translator=lambda x: x)
        self.assertEqual(len(second["lanes"]), 0)
        self.assertEqual(len(second["duplicates"]), 1)
        self.assertEqual(len(c.read_json(self.root / c.STATE, {})["sent"]), 1)

    def test_partial_or_missing_ack_does_not_consume_state(self):
        report = self.prepare()
        lane = report["lanes"]["khs_policy_watch_alert.md"]
        for ids in ([], [True], [-1]):
            with self.assertRaises(RuntimeError):
                c.confirm(self.root, lane, {"confirmed_message_ids": ids}, ["partial"], "policy")
        self.assertEqual(c.read_json(self.root / c.STATE, {})["sent"], {})

    def test_corrupt_history_fails_closed(self):
        (self.root / "data").mkdir()
        (self.root / c.STATE).write_text("{broken", encoding="utf-8")
        with self.assertRaises(json.JSONDecodeError):
            c.run(self.root, fetch=fetch, translator=lambda x: x)

    def test_tracking_parameters_do_not_create_new_identity(self):
        self.assertEqual(c.canonical_url(URL + "?utm_source=a"), c.canonical_url(URL + "?utm_source=b"))

    def test_real_reference_parameter_and_http_are_preserved(self):
        self.assertEqual(c.canonical_url("http://example.gov/doc?ref=123&utm_source=x"), "http://example.gov/doc?ref=123")

    def test_late_manual_supplement_is_captured_without_replacing_other_candidates(self):
        self.prepare()
        before = c.read_json(self.root / "out/khs_policy_source_candidates.json", {})
        (self.root / "out/khs_fcc_acam_correction_alert.md").write_text(
            "1. 보충 정책\n- 출처: [원문](https://www.fcc.gov/new-notice)", encoding="utf-8")
        c.capture(self.root, supplements_only=True)
        after = c.read_json(self.root / "out/khs_policy_source_candidates.json", {})
        self.assertEqual(after["khs_policy_watch"], before["khs_policy_watch"])
        self.assertEqual(after["khs_fcc_acam_correction"]["items"][0]["link"], "https://www.fcc.gov/new-notice")

    def test_currency_annotation_preserves_original_amount_and_condition(self):
        from scripts.khs_policy_telegram_formatter import _convert_text
        fact = "미 정부는 2만2000달러 이상의 전력망 장비 조달에 조건을 적용합니다."
        changed, codes = _convert_text(fact, {"USD": {"value": 1400}})
        self.assertEqual(codes, {"USD"})
        self.assertIn("약", changed)
        lane = {"contracts": [{"pairs": [{"korean": fact}], "url": URL}]}
        c.require_final_fields(lane, [changed + "\n" + URL])
        with self.assertRaisesRegex(RuntimeError, "field_lost"):
            c.require_final_fields(lane, [changed.replace("이상", "미만") + "\n" + URL])

    def test_private_source_rejected(self):
        for url in ("http://127.0.0.1/", "http://10.1.2.3/", "file:///tmp/source"):
            with self.assertRaises(ValueError):
                c.canonical_url(url)

    def test_budget_deferral_keeps_pending(self):
        self.prepare()
        result = c.run(self.root, fetch=fetch, translator=lambda x: x, budget=-1)
        self.assertEqual(result["lanes"], {})
        self.assertEqual(result["withheld"][0]["reason"], "deferred_run_budget")

    def test_partial_bundle_is_frozen_when_new_candidates_arrive(self):
        report = self.prepare()
        lane = report["lanes"]["khs_policy_watch_alert.md"]
        body = (self.root / "out/khs_policy_watch_alert.md").read_text(encoding="utf-8")
        c.checkpoint_contract(self.root, lane, {"status": "partial"}, [body])
        c.write_json(self.root / "out/khs_policy_source_candidates.json", {
            "khs_policy_watch": {"items": [{"link": "https://example.gov/new"}]},
        })
        result = c.run(self.root, fetch=fetch, translator=lambda x: x)
        next_lane = result["lanes"]["khs_policy_watch_alert.md"]
        self.assertEqual(next_lane["frozen_parts"], [body])
        self.assertEqual((self.root / "out/khs_policy_watch_alert.md").read_text(encoding="utf-8"), body)

    def test_in_batch_duplicate_is_not_acknowledged_before_peer_delivery(self):
        self.prepare(other_lane=True)
        pending = c.read_json(self.root / c.STATE, {})["pending"]
        self.assertEqual({row["status"] for row in pending.values()}, {"pending"})

    def test_first_real_title_survives_embedded_footer_title(self):
        raw = f'<html><title>{TITLE}</title><div class="TRS_Editor"><p>{CORE + SCOPE + CONDITION + TIMELINE}</p></div><title>无标题文档</title><p>주소: 다른 회사 90% 관세</p></html>'.encode()
        doc = c.parse_document(raw, "", URL)
        self.assertEqual(doc["title"], TITLE)
        self.assertNotIn("주소:", " ".join(x[1] for x in doc["blocks"]))

    def test_metadata_with_tariff_committee_is_not_operative_core(self):
        doc = document()
        doc["blocks"].insert(0, ("", "2026年12月31日 来源：国务院关税税则委员会办公室"))
        sections = c.material_blocks(doc)
        self.assertEqual(sections["core"], [CORE])

    def test_relative_timeline_not_replaced_by_generic_date(self):
        item = self.contract()
        item["sections"]["timeline"] = ["최종결과 게재 후 30일 이내 의견서를 제출합니다."]
        body = c.render_contract(item, 1)
        title, formatted = format_policy_message("정책 워치: " + TITLE, body, rates={})
        self.assertIn(item["sections"]["timeline"][0], formatted)
        self.assertEqual(validate_final_policy_message(title, formatted), [])

    def test_ordinary_health_news_is_not_a_policy_health_notice(self):
        with self.assertRaises(RuntimeError):
            c.require_contract(self.root, "khs_health_news_alert.md", "뉴스", "내용")

    def test_specialized_collectors_share_clarity_floor(self):
        c.assert_specialized_policy_clarity("핵심: 메디케어 적용 조건은 아직 미확정. 2026년 12월 31일 발표. https://cms.gov/example")
        with self.assertRaises(ValueError):
            c.assert_specialized_policy_clarity("트럼프 대통령 발언, 시장 영향 정책 신호")

    def test_legacy_market_quality_exclusions_are_not_bypassed(self):
        def administrative(url, folder):
            doc = document(url)
            doc["title"] = "Petition for Reconsideration of Action in Rulemaking Proceeding"
            return doc
        with self.assertRaisesRegex(ValueError, "low_impact"):
            c.build_contract({"link": URL, "source": "Federal Register FCC"}, self.root, administrative, lambda x: x)

    def test_uncertain_post_outcome_never_blindly_resends(self):
        report = self.prepare()
        lane = report["lanes"]["khs_policy_watch_alert.md"]
        c.begin_send(self.root, lane, "part sent but response lost")
        second = c.run(self.root, fetch=fetch, translator=lambda x: x)
        self.assertEqual(second["lanes"], {})
        self.assertIn("outcome_uncertain", second["withheld"][0]["reason"])
        self.assertEqual(c.read_json(self.root / c.STATE, {})["sent"], {})

    def test_partial_ack_survives_before_old_checkpoint_file_is_written(self):
        report = self.prepare()
        lane = report["lanes"]["khs_policy_watch_alert.md"]
        receipt = {"status": "partial", "route": "policy", "digest": "hash", "confirmed_message_ids": [789]}
        c.checkpoint_contract(self.root, lane, receipt, ["part1", "part2"])
        sent = {}
        c.restore_partial_receipts(self.root, lane, ["part1", "part2"], "policy", sent)
        self.assertEqual(len(sent), 1)
        self.assertEqual(next(iter(sent.values()))["message_id"], 789)

    def test_related_article_body_cannot_match_only_the_page_heading(self):
        raw = ('<html><title>폭염 속 아파트 정전 피해</title><article><h1>폭염 속 아파트 정전 피해</h1><p>'
               + '삼성전자 주식 매수와 금융위원회 반도체 투자 정책 발표입니다. ' * 8
               + '</p></article></html>').encode()
        with self.assertRaisesRegex(ValueError, "title_body_mismatch"):
            c.parse_document(raw, "", "https://example.gov/article")

    def test_health_notice_is_not_a_news_contract(self):
        self.assertEqual(c.require_contract(self.root, "khs_policy_source_status_alert.md", "소스 점검", "오류"), {})

    def test_workflow_enforces_contract_before_every_common_send(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/khs-policy-watch.yml").read_text(encoding="utf-8")
        self.assertIn("Capture all policy source candidates", workflow)
        self.assertIn("Verify every policy original", workflow)
        self.assertIn("source_contract = require_contract", workflow)
        self.assertIn("require_final_fields(source_contract", workflow)
        self.assertIn("confirm(pathlib.Path('.')", workflow)
        self.assertIn("data/khs_policy_source_contract_state.json", workflow)
        self.assertLess(workflow.index("Verify every policy original"), workflow.index("- name: Send Telegram alert"))


if __name__ == "__main__":
    unittest.main()
