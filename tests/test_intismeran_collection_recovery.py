"""No-network regressions for clinical stage, source dates and checkpoints."""
import contextlib
import copy
import datetime as dt
import json
import pathlib
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import intismeran_program_guard as guard
import intismeran_qlex_watch as watch
import bio_korean_guard as korean
import bio_korean_guard_strict_v2 as strict_korean

GOOD = ("The Phase 2 INTerpath-005 trial of intismeran for bladder cancer met the "
        "efficacy threshold at an interim analysis of disease-free survival. "
        "It was performed without formal statistical testing. "
        "In the adjuvant cohort, 210 patients were randomized 1:1. No new safety signals.")


class CollectionRecoveryTests(unittest.TestCase):
    def test_serialized_workflows_load_latest_receipts_instead_of_trigger_sha(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        for name in ("bio-qlex-intismeran-watch.yml", "qlex-sc-bio-fallback.yml"):
            workflow = (root / ".github/workflows" / name).read_text()
            checkout = re.search(r"(?ms)^      - name: Checkout[^\n]*\n(.*?)(?=^      - name:|\Z)", workflow)
            self.assertIsNotNone(checkout, name)
            self.assertRegex(checkout[1], r"(?m)^          ref: main\s*$", name)

    def test_nine_verified_trial_names_survive_korean_guard_without_translation(self):
        with patch.object(korean, "translate_to_korean", side_effect=AssertionError("known trial needs no translation")):
            for code in guard.TRIAL_IDS:
                line = f"INTerpath-{code} 임상 결과"
                self.assertEqual(strict_korean.ensure_korean_text(line), line)
        with patch.object(korean, "translate_to_korean", side_effect=lambda text: text):
            with self.assertRaises(RuntimeError):
                strict_korean.ensure_korean_text("INTerpath-999 임상 결과")

    def row(self):
        return {"url": guard.OFFICIAL_005_URL, "day": guard.RECOVERY_DAY, "body": GOOD}

    def registry(self):
        return {"protocolSection": {
            "identificationModule": {"nctId": guard.TRIAL_IDS["005"], "officialTitle": "INTerpath-005 bladder cancer"},
            "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Merck Sharp & Dohme LLC"}},
            "designModule": {"phases": ["PHASE1", "PHASE2"], "enrollmentInfo": {"count": 230, "type": "ESTIMATED"}},
            "statusModule": {"overallStatus": "ACTIVE_NOT_RECRUITING", "studyFirstPostDateStruct": {"date": "2024-03-11"},
                             "lastUpdatePostDateStruct": {"date": "2026-01-13"},
                             "primaryCompletionDateStruct": {"date": "2027-04-23", "type": "ESTIMATED"},
                             "completionDateStruct": {"date": "2031-10-20", "type": "ESTIMATED"}},
            "armsInterventionsModule": {"interventions": [{"name": "Pembrolizumab", "description": "intravenous infusion"}]},
        }}

    def test_phase2_interim_not_melanoma_or_nonmuscle_invasive(self):
        self.assertTrue(guard.verified_interim_005(GOOD))
        for bad in (GOOD.replace("met the", "did not meet the"), GOOD.replace("met the", "will meet the"),
                    GOOD.replace("INTerpath-005", "INTerpath-011"),
                    GOOD.replace("INTerpath-005", "INTerpath-001").replace("bladder cancer", "melanoma")):
            self.assertFalse(guard.verified_interim_005(bad), bad)

    def test_original_date_not_modified_or_conflicting_date(self):
        self.assertIsNone(guard.article_publication_day('{"dateModified":"2026-12-17"}', guard.OFFICIAL_005_URL))
        self.assertIsNone(guard.article_publication_day('{"datePublished":"2026-12-17","x":{"datePublished":"2026-12-16"}}', guard.OFFICIAL_005_URL))

    def test_issuer_api_validates_publisher_article_and_date(self):
        payload = {"id": 3705912, "status": "publish", "link": guard.OFFICIAL_005_URL,
                   "date_gmt": "2026-12-17T11:45:00", "modified_gmt": "2026-12-18T12:00:00",
                   "content": {"rendered": "<p>" + GOOD + "</p>"}}
        row = guard.issuer_api_row(payload, guard.OFFICIAL_005_API)
        self.assertEqual(row["day"], dt.date(2026, 12, 17))
        self.assertEqual(row["published_at_utc"], "2026-12-17T11:45:00+00:00")
        for bad in ({**payload, "id": 1}, {**payload, "status": "draft"}, {**payload, "link": "https://example.com/"}):
            with self.assertRaises(ValueError):
                guard.issuer_api_row(bad, guard.OFFICIAL_005_API)

    def test_copies_are_not_independent_corroboration(self):
        row = {**self.row(), "url": guard.RECOVERY_URLS[2]}
        copy_row = {**row, "url": guard.RECOVERY_URLS[3]}
        self.assertEqual(guard.corroborated_005([row, copy_row], guard.RECOVERY_DAY), [])
        self.assertEqual(guard.corroborated_005([self.row()], dt.date(2027, 1, 1)), [])

    def test_report_separates_actual_cohort_estimated_total_and_final_testing(self):
        registry = guard.validate_registry_005(self.registry())
        rendered = guard.report_005([self.row()], registry)
        self.assertIn("코호트 210명", rendered)
        self.assertIn("230명(목표)", rendered)
        self.assertIn("정식 통계검정이 없었고", rendered)
        self.assertIn("정맥주사", rendered)
        self.assertNotIn("0.58", rendered)
        registry["primary_type"] = "ACTUAL"
        self.assertIn("주요 평가 완료일(실제)", guard.report_005([self.row()], registry))

    def test_registry_identity_and_update_date(self):
        data = self.registry()
        with patch.object(watch, "clinical_trial", return_value=data):
            snap = watch.trial_snapshot(guard.TRIAL_IDS["005"])
        self.assertEqual(snap["lastUpdate"], "2026-01-13")
        self.assertEqual(snap["firstPosted"], "2024-03-11")
        data["protocolSection"]["identificationModule"]["nctId"] = guard.TRIAL_IDS["011"]
        with self.assertRaises(ValueError):
            guard.validate_registry_005(data)

    def test_iso_publication_and_atom_feed_without_original_date(self):
        self.assertEqual(watch.parse_published("2026-12-17T11:45:00Z").utcoffset(), dt.timedelta(0))
        atom = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>INTerpath-005</title><link href="https://example.com/news"/><updated>2026-12-17T11:45:00Z</updated></entry></feed>'
        with patch.object(watch, "fetch", return_value=atom):
            rows = watch.rss("intismeran", "Google News")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].published, "")
        self.assertFalse(watch.is_recent(rows[0]))

    def test_final_event_not_consumed_by_interim_recovery(self):
        item = watch.Item("Merck 공식", "INTerpath-005 final results reported", "https://www.merck.com/news/final/", "2026-12-18T11:45:00Z")
        self.assertFalse(watch.is_recovery_story(item))
        self.assertIsNotNone(watch.event_key(item))
        self.assertFalse(watch.looks_like_phase3_result(item))

    def test_december17_publisher_headline_variants_share_verified_recovery(self):
        # These lead variants escaped the original interim/threshold-only
        # classifier and re-entered the generic sender after delivery.
        variants = (
            "Merck and Moderna Phase 2 INTerpath-005 Met Criteria to Support Clinical Program Expa",
            "Intismeran Shows Promise in Bladder Cancer INTerpath-005",
            "Merck Moderna bladder cancer vaccine shows early promise",
            "Merck Moderna cancer vaccine shows promising early signs in bladder cancer",
            "Merck Moderna bladder cancer vaccine shows sign of efficacy",
            "Merck Moderna Cancer Shot Shows Early Promise in Bladder Cancer",
            "Intismeran advances in bladder cancer",
            "Merck Moderna Expand Bladder Cancer Vaccine Trials",
            "Moderna Merck cancer vaccine showed promising signs in bladder cancer",
            "Moderna jumps on early bladder cancer vaccine data with Merck",
            "Moderna and Merck rise after advances in a bladder cancer vaccine",
        )
        for title in variants:
            with self.subTest(title=title):
                item = watch.Item("Google News", title, "https://news.google.com/rss/articles/example", "2026-12-17T12:00:00Z")
                self.assertTrue(watch.is_recovery_story(item))
        for title in ("INTerpath-005 final results", "INTerpath-005 enrollment completed",
                      "INTerpath-005 trial suspended", "INTerpath-011 shows promise in bladder cancer"):
            item = watch.Item("Google News", title, "https://example.com/news", "2026-12-17T12:00:00Z", GOOD)
            self.assertFalse(watch.is_recovery_story(item), title)

    def test_search_index_date_does_not_override_original_publication(self):
        item = watch.Item("Bing News", "Merck Moderna report early Intismeran results in bladder cancer",
                          "https://example.com/news", "2026-12-16T20:25:00Z")
        self.assertTrue(watch.is_recovery_story(item))
        old_original = {**self.row(), "day": dt.date(2026, 12, 16)}
        self.assertEqual(guard.corroborated_005([old_original], guard.RECOVERY_DAY), [])

    def test_verified_melanoma_reprint_alias_does_not_hide_other_disclosures(self):
        title = "Intismeran plus pembrolizumab lowers melanoma recurrence in phase 3 trial"
        url = "https://www.findarticles.com/intismeran-pembrolizumab-melanoma-phase-3-recurrence-results/"
        item = watch.Item("Bing News", title, url, "2026-12-11T17:07:00Z")
        self.assertEqual(watch.event_key(item), "886e806a7045faf095775b6f")
        item.url = "https://example.com/new-results"
        self.assertIsNone(watch.event_key(item))
        item.url = url
        item.published = "2026-12-18T12:00:00Z"
        self.assertIsNone(watch.event_key(item))

    def test_verified_market_reaction_reprint_does_not_hide_new_trial_news(self):
        title = "Why is Moderna stock rallying 22% in premarket trading on Thursday?"
        url = "https://invezz.com/news/2026/12/17/why-is-moderna-stock-rallying-22-in-premarket-trading-on-thursday/"
        item = watch.Item("Bing News", title, url, "Thu, 17 Dec 2026 00:07:00 GMT")
        self.assertTrue(watch.is_recovery_story(item))
        item.url = "https://invezz.com/news/2026/12/17/new-trial-results/"
        self.assertFalse(watch.is_recovery_story(item))
        item.url = url
        item.title = "INTerpath-005 final results after Moderna stock rally"
        self.assertFalse(watch.is_recovery_story(item))
        item.title = title
        item.published = "2026-12-18T13:08:02Z"
        self.assertFalse(watch.is_recovery_story(item))


    def test_actual_failed_run_headlines_are_recognized_without_hiding_new_results(self):
        titles = (
            "Why is Moderna stock up today? Its cancer vaccine with Merck passed an early test in bladder cancer - Nacionale",
            "Why is Moderna stock up today? Its cancer vaccine with Merck passed an early test in bladder cancer - شبكة تواصل الإخبارية",
            "Moderna and Merck say bladder cancer vaccine trial suggests broader use, shares rise - AOL.com",
            "Moderna and Merck say bladder cancer vaccine trial suggests broader use, shares rise",
        )
        for title in titles:
            item = watch.Item("Google News", title, "https://example.com/reprint", "2026-12-17T13:25:10Z")
            self.assertTrue(watch.is_recovery_story(item), title)
        self.assertFalse(watch.is_recovery_story(watch.Item("Google News", "INTerpath-005 final results", "https://example.com/new", "2026-12-17T14:30:00Z")))

    def test_failed_original_is_deferred_independently_and_not_marked_seen(self):
        bad = watch.Item("Bing News", "INTerpath-004 phase 2 trial results", "https://example.com/bad", "2026-12-17T12:00:00Z")
        good = watch.Item("Merck 공식", "INTerpath-002 phase 3 trial results", "https://www.merck.com/news/good", "2026-12-17T12:00:00Z")
        now = dt.datetime(2026, 12, 17, 14, tzinfo=dt.timezone.utc)
        state = {"seen": ["existing"], "seen_event_keys": ["old-event"]}
        def verify(item):
            if item.key == bad.key:
                raise TimeoutError()
            return "폐암 임상 검증 결과\n- 원문: " + item.url
        with patch.object(watch, "prepare_candidate", side_effect=verify):
            reports, keys, semantic, events, retry, remaining = watch.prepare_independent_batch(state, [bad, good], now)
        self.assertEqual(len(reports), 1)
        self.assertIn(good.key, keys)
        self.assertNotIn(bad.key, keys)
        self.assertNotIn(bad.semantic_key, semantic)
        self.assertNotIn(watch.event_key(bad), events)
        self.assertIn("old-event", events)
        self.assertEqual(len(retry), 2)  # ready item retained until receipt
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["reason"], "TimeoutError")
        state = {"seen": list(keys), "deferred_candidates": remaining}
        with patch.object(watch, "prepare_candidate", return_value="신장암 임상 확인") as verify_again:
            result = watch.prepare_independent_batch(state, [], now + dt.timedelta(minutes=1))
            verify_again.assert_not_called()
            self.assertEqual(len(result[-1]), 1)
            result = watch.prepare_independent_batch(state, [], now + dt.timedelta(minutes=31))
        self.assertIn(bad.key, result[1])
        self.assertEqual(result[-1], [])

    def test_all_candidate_failures_persist_only_retry_metadata(self):
        item = watch.Item("Bing News", "INTerpath-004 phase 2 trial results", "https://example.com/bad", "2026-12-17T12:00:00Z")
        with self.isolated() as initial:
            with patch.object(watch, "collect", return_value=[item]), patch.object(watch, "is_recent", return_value=True), \
                 patch.object(watch, "SOURCE_SUCCEEDED", 1), \
                 patch.object(watch, "recover_bladder_005", return_value=("", "previously_delivered")), \
                 patch.object(watch, "trial_snapshot", side_effect=lambda nct: {"nct": nct}), \
                 patch.object(watch, "prepare_candidate", side_effect=TimeoutError()):
                self.assertEqual(watch.main(), 2)
            live = json.loads(watch.STATE.read_text())
            for key, value in initial.items():
                self.assertEqual(live[key], value)
            self.assertEqual(len(live["deferred_candidates"]), 1)
            self.assertFalse(watch.ALERT.exists())
            self.assertFalse(watch.PENDING.exists())

    def test_verified_candidate_and_registry_are_not_blocked_by_one_failed_article(self):
        bad = watch.Item("Bing News", "INTerpath-004 phase 2 trial results", "https://example.com/bad", "2026-12-17T12:00:00Z")
        good = watch.Item("Bing News", "INTerpath-002 phase 3 trial results", "https://example.com/good", "2026-12-17T12:00:00Z")
        with self.isolated() as initial:
            with patch.object(watch, "collect", return_value=[bad, good]), patch.object(watch, "is_recent", return_value=True), \
                 patch.object(watch, "SOURCE_SUCCEEDED", 2), \
                 patch.object(watch, "recover_bladder_005", return_value=("", "previously_delivered")), \
                 patch.object(watch, "trial_snapshot", side_effect=lambda nct: {"nct": nct}), \
                 patch.object(watch, "prepare_candidate", side_effect=lambda x: "폐암 임상 검증 결과" if x.key == good.key else (_ for _ in ()).throw(TimeoutError())):
                self.assertEqual(watch.main(), 0)
            live = json.loads(watch.STATE.read_text())
            pending = json.loads(watch.PENDING.read_text())
            self.assertEqual(live["seen"], initial["seen"])
            self.assertEqual(len(live["deferred_candidates"]), 2)
            self.assertIn(good.key, pending["seen"])
            self.assertNotIn(bad.key, pending["seen"])
            self.assertEqual(len(pending["deferred_candidates"]), 1)
            self.assertEqual(pending["verified_generic_report_sha256"], guard.report_digest(watch.ALERT.read_text()))
            self.assertIn("미확인 후보 1건", watch.ALERT.read_text())


    def test_context_only_after_confirmed_original_and_never_again_after_receipt(self):
        state = {"initialized": True, "recipient_verified": True,
                 "last_successful_delivery_kst": "2026-12-17T21:58:46+09:00",
                 "verified_clinical_events": {guard.EVENT_005: {
                     "trial": guard.TRIAL_IDS["005"], "publication": "2026-12-17",
                     "event": "interim_dfs_threshold"}}}
        today = dt.date(2026, 12, 18)
        self.assertTrue(guard.context_005_eligible(state, today))
        self.assertFalse(guard.context_005_eligible(dict(state, recipient_verified=False), today))
        self.assertFalse(guard.context_005_eligible(dict(state, supplemental_reports={guard.CONTEXT_005_KEY: {}}), today))
        self.assertFalse(guard.context_005_eligible(state, dt.date(2027, 1, 1)))
        text = guard.report_005_context(self.row())
        for value in ("최대 34개", "종양 돌연변이 부담", "위험비 0.58", "위험비 0.62",
                      "방광암 2상 결과가 아닙니다", "30~31%", "독립 확인 전",
                      guard.MELANOMA_DETAIL_URL, guard.INDEPENDENT_005_URL, guard.MARKET_005_URL):
            self.assertIn(value, text)
        with self.assertRaises(ValueError):
            guard.report_005_context({**self.row(), "day": dt.date(2026, 12, 16)})
        with patch.object(watch, "fetch", side_effect=TimeoutError()):
            self.assertEqual(watch.prepare_005_context(state, today), ("", "source_or_format_incomplete:TimeoutError"))
        self.assertNotIn("supplemental_reports", state)

    def test_issuer_mechanism_extracted_without_unrelated_number(self):
        lines = guard.issuer_mechanism_lines("Intismeran is a personalized mRNA therapy encoding up to 34 neoantigens.")
        self.assertIn("최대 34개", lines[0])
        self.assertEqual(guard.issuer_mechanism_lines("Intismeran phase 2 enrolled 34 patients."), [])
        self.assertEqual(guard.issuer_mechanism_lines("Other mRNA therapy encodes up to 34 neoantigens."), [])


    def priority_fixture(self):
        title = "Merck and Moderna Receive U.S. FDA Priority Review for Intismeran Autogene Plus KEYTRUDA as Adjuvant Therapy for Completely Resected Stage IIB-IV Melanoma"
        body = ("The U.S. Food and Drug Administration (FDA) has accepted and granted priority review for a BLA for intismeran in melanoma. "
                "The FDA has set a Prescription Drug User Fee Act (PDUFA), or target action, date of June 28, 2027. "
                "The trial enrolled 1,137 patients randomized 2:1. After a median follow-up of 24.6 months, "
                "the combination reduced the risk of recurrence or death by 42% (HR=0.58) and the risk of distant metastasis or death by 38% (HR=0.62). "
                "The first six months HR=0.99 and HR=1.01. A pre-specified sensitivity analysis HR=0.42 and HR=0.50. "
                "No new safety signals. Intismeran is an mRNA therapy coding for up to 34 neoantigens.")
        return watch.Item("Merck 공식", title, guard.PRIORITY_001_URL, "2026-12-22T11:45:00Z", body)

    def test_priority_approval_stage_distinct_and_target_date_bound(self):
        item = self.priority_fixture()
        record = guard.priority_record_001(item.title, item.text, item.url, guard.PRIORITY_001_DAY)
        self.assertEqual(record["key"], guard.PRIORITY_001_KEY)
        self.assertEqual(record["pdufa"], "2027-06-28")
        self.assertFalse(watch.looks_like_phase3_result(item))
        self.assertIsNone(watch.event_key(item))
        for title, body, url in (
            (item.title.replace("Receive", "Seek"), item.text, item.url),
            (item.title, item.text.replace("has accepted and granted", "has not granted"), item.url),
            (item.title, item.text.replace("June 28, 2027", "June 28, 2026"), item.url),
            (item.title, item.text, "https://example.com/press"),
        ):
            self.assertIsNone(guard.priority_record_001(title, body, url, guard.PRIORITY_001_DAY))
        with patch.object(korean, "translate_to_korean", side_effect=AssertionError("regulatory report must not require network translation")):
            report = strict_korean.ensure_korean_text(guard.report_priority_001(record, item.text, True))
        for value in ("2027-06-28", "1,137명", "42%", "38%", "58%", "50%", "최대 34개", "보완", "판매허가 확정은 아닙니다"):
            self.assertIn(value, report)

    def test_priority_direct_receipt_gate_and_already_delivered_event(self):
        item = self.priority_fixture()
        today = dt.date(2026, 12, 26)
        with self.isolated() as initial:
            initial["seen"] = [guard.PRIORITY_001_LEGACY_ITEM]
            initial["seen_event_keys"] = [guard.PRIORITY_001_LEGACY_EVENT]
            initial["recipient_verified"] = True
            initial["last_successful_delivery_kst"] = "2026-12-23T06:26:28+09:00"
            watch.STATE.write_text(json.dumps(initial))
            with patch.object(watch, "read_priority_original", return_value=item):
                reports, records, status = watch.prepare_priority_reports(initial, [], today)
            self.assertEqual(status, "verified")
            self.assertIn(guard.PRIORITY_001_KEY, records)
            self.assertIn("보완", reports[0])
            watch.OUT.mkdir(parents=True, exist_ok=True)
            watch.write_priority_batch(initial, reports, records, status)
            self.assertEqual(json.loads(watch.STATE.read_text()), initial)
            pending = json.loads(watch.PENDING.read_text())
            self.assertEqual(pending["verified_generic_report_sha256"], guard.report_digest(watch.ALERT.read_text()))
            self.assertIn(guard.PRIORITY_001_KEY, pending["verified_regulatory_events"])
            with patch.object(watch, "read_priority_original", side_effect=AssertionError("duplicate original")):
                self.assertEqual(watch.prepare_priority_reports(pending, [item], today)[0], [])
            with patch.object(watch, "read_priority_original", side_effect=TimeoutError()):
                self.assertEqual(watch.prepare_priority_reports(initial, [], today)[2], "source_incomplete")

    def test_fresh_regulatory_and_older_due_candidates_get_independent_slots(self):
        item = self.priority_fixture()
        now = dt.datetime(2026, 12, 26, 12, tzinfo=dt.timezone.utc)
        rows = [(watch.Item("Bing News", f"old {i}", f"https://example.com/old/{i}", "2026-12-17T12:00:00Z"),
                 {"reason": "TimeoutError", "retry_at": "2026-12-26T10:00:00Z"}) for i in range(37)]
        selected = watch.candidate_selection(rows + [(item, {})])
        self.assertIn(item, selected)
        self.assertEqual(len(selected), watch.MAX_CANDIDATES_PER_RUN)

    def test_verified_priority_reprint_is_not_a_new_delivery(self):
        item = self.priority_fixture()
        record = guard.priority_record_001(item.title, item.text, item.url, guard.PRIORITY_001_DAY)
        now = dt.datetime(2026, 12, 26, 12, tzinfo=dt.timezone.utc)
        related = {}
        state = {"verified_regulatory_events": {record["key"]: record}}
        with patch.object(watch, "prepare_candidate", return_value=watch.PriorityEvidence(record)):
            reports, seen, _, _, retry, remaining = watch.prepare_independent_batch(state, [item], now, related)
        self.assertEqual(reports, [])
        self.assertNotIn(item.key, seen)
        self.assertEqual(retry, [])
        self.assertEqual(remaining, [])
        self.assertEqual(related[item.key]["event"], record["key"])
        with patch.object(watch, "prepare_candidate", return_value=watch.PriorityEvidence(record)):
            reports, _, _, _, _, remaining = watch.prepare_independent_batch({}, [item], now)
        self.assertEqual(reports, [])
        self.assertEqual(remaining[0]["reason"], "official_regulatory_event_pending")


    def test_same_url_index_copies_preserve_observations_and_updated_snippet(self):
        old = watch.Item("Bing News", "same clinical source", "https://example.com/trial",
                         "2026-12-22T03:53:00Z", "same snippet")
        copy_item = watch.Item("Bing News", old.title, old.url + "?utm_source=bing",
                               "2026-12-21T21:08:00Z", old.text)
        revised = watch.Item("Bing News", old.title, old.url, "2026-12-23T04:00:00Z", "new result")
        original = watch.deferred_candidate(old, "TimeoutError", "2026-12-26T11:00:00Z")
        rows = watch.merge_candidate_records({"deferred_candidates": [original]}, [copy_item, revised])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["reason"], "TimeoutError")
        self.assertEqual(rows[0]["duplicate_index_observations"][0]["published"], copy_item.published)
        self.assertEqual(rows[1]["text"], "new result")
        retry = watch.carry_retry_metadata({"reason": "TimeoutError"}, rows[0])
        self.assertEqual(retry["duplicate_index_observations"], rows[0]["duplicate_index_observations"])

    def test_priority_send_also_reads_registry_and_preserves_fresh_candidates(self):
        item = self.priority_fixture()
        record = guard.priority_record_001(item.title, item.text, item.url, guard.PRIORITY_001_DAY)
        good = watch.Item("Bing News", "INTerpath-004 phase 2 trial results",
                          "https://example.com/new", "2026-12-26T12:00:00Z")
        nct = guard.TRIAL_IDS["014"]
        baseline = {code: {"nct": code, "overallStatus": "RECRUITING", "lastUpdate": "2026-12-17", "enrollment": 10}
                    for code in guard.TRIAL_IDS.values()}
        actual = {code: dict(snap) for code, snap in baseline.items()}
        actual[nct]["enrollment"] = 11
        actual[nct]["lastUpdate"] = "2026-12-26"
        with self.isolated() as initial:
            initial["trials"] = baseline
            watch.STATE.write_text(json.dumps(initial))
            with patch.object(watch, "collect", return_value=[good]), patch.object(watch, "is_recent", return_value=True), \
                 patch.object(watch, "SOURCE_SUCCEEDED", 35), patch.object(watch, "ISSUER_QUERY_OK", True), \
                 patch.object(watch, "prepare_priority_reports", return_value=(["공식 우선심사 지정"], {record["key"]: record}, "verified")), \
                 patch.object(watch, "recover_bladder_005", return_value=("", "previously_delivered")), \
                 patch.object(watch, "trial_snapshot", side_effect=lambda code: dict(actual[code])) as registry, \
                 patch.object(watch, "prepare_candidate", side_effect=AssertionError("priority must not wait for article translations")):
                self.assertEqual(watch.main(), 0)
            self.assertEqual(registry.call_count, len(guard.TRIAL_IDS))
            live = json.loads(watch.STATE.read_text())
            pending = json.loads(watch.PENDING.read_text())
            self.assertEqual(live["trials"][nct]["enrollment"], 10)
            self.assertEqual(pending["trials"][nct]["enrollment"], 11)
            self.assertNotIn("verified_regulatory_events", live)
            self.assertIn(record["key"], pending["verified_regulatory_events"])
            self.assertEqual(pending["deferred_candidates"][0]["title"], good.title)
            self.assertIn(nct + " 등록 인원: 10 → 11", watch.ALERT.read_text())
            self.assertIn("last_registry_check_kst", pending)
            self.assertIn("last_issuer_check_kst", pending)
            self.assertNotIn("last_complete_check_kst", pending)
            self.assertEqual(pending["verified_generic_report_sha256"], guard.report_digest(watch.ALERT.read_text()))

    def test_registry_and_issuer_checkpoint_clocks_are_independent(self):
        trials = {code: {"overallStatus": "RECRUITING", "lastUpdate": "2026-12-17"}
                  for code in guard.TRIAL_IDS.values()}
        state = {"last_registry_check_kst": "old", "last_issuer_check_kst": "old"}
        watch.observe_registry_clock(state, trials, [], "new",
                                     {"issuer_list_verified": False, "regulatory_priority": "source_incomplete"})
        self.assertEqual(state["last_registry_check_kst"], "new")
        self.assertEqual(state["last_issuer_check_kst"], "old")
        watch.observe_registry_clock(state, trials, ["failed"], "later",
                                     {"issuer_list_verified": True, "regulatory_priority": "no_new_verified_priority"})
        self.assertEqual(state["last_registry_check_kst"], "new")
        self.assertEqual(state["last_issuer_check_kst"], "later")
        self.assertEqual(state["last_regulatory_check_kst"], "later")


    def test_audited_source_requires_exact_observation_and_delivered_event(self):
        item = watch.Item("Google News", "archived article", "https://example.com/article",
                          "2026-12-17T12:00:00Z", "same source snippet")
        row = watch.deferred_candidate(item, "HTTPError")
        fp = watch.source_observation_fingerprint(item)
        audit = {"event": guard.EVENT_005, "source": guard.OFFICIAL_005_URL,
                 "status": "same_clinical_event", "reason": "checked original"}
        delivered = {"verified_clinical_events": {guard.EVENT_005: {"trial": guard.TRIAL_IDS["005"]}}}
        with patch.object(watch, "AUDITED_DEC26", {fp: audit}):
            self.assertIsNone(watch.audited_related_source(item, {}, row))
            related = {}
            with patch.object(watch, "prepare_candidate", side_effect=AssertionError("rechecked audited exact source")):
                reports, seen, _, _, retry, remaining = watch.prepare_independent_batch(
                    delivered, [item], dt.datetime(2026, 12, 26, 13, tzinfo=dt.timezone.utc), related)
            self.assertFalse(reports or seen or retry or remaining)
            self.assertFalse(related[item.key]["delivered_as_new_event"])
            self.assertEqual(related[item.key]["observation"]["url"], row["url"])
            self.assertTrue(watch.previous_related_matches(item, related[item.key], delivered))
            item.text += " revised new material"
            self.assertFalse(watch.previous_related_matches(item, related[item.key], delivered))
            self.assertIsNone(watch.audited_related_source(item, delivered, row))

    def test_priority_countdown_original_body_is_related_not_new_result(self):
        item = watch.Item("Bing News", "Priority review countdown begins for Moderna and MSD’s personalised cancer vaccine",
                          "https://example.com/priority", "2026-12-23T12:40:00Z")
        body = ("The US Food and Drug Administration (FDA) has granted priority review to "
                "intismeran autogene. A PDUFA date of 28 June next year has been set. "
                "The BLA is for resected stage IIB-IV melanoma.")
        date = dt.date(2026, 12, 23)
        record = watch.dated_priority_reprint(item, body, item.url, date)
        self.assertIsNotNone(record)
        self.assertEqual(record["key"], guard.PRIORITY_001_KEY)
        self.assertIsNone(watch.dated_priority_reprint(item, body.replace("28 June", "29 June"), item.url, date))
        self.assertIsNone(watch.dated_priority_reprint(item, body.replace("has granted", "has not granted"), item.url, date))
        item.title = "FDA approves Intismeran after priority review"
        self.assertIsNone(watch.dated_priority_reprint(item, body, item.url, date))

    def test_source_error_preserves_safe_reason_without_url(self):
        import urllib.error
        err = urllib.error.HTTPError("https://example.com/?secret=hidden", 403, "forbidden", {}, None)
        self.assertEqual(watch.safe_candidate_error(err), "HTTPError:403")
        self.assertEqual(watch.safe_candidate_error(ValueError("original publication date or full article unavailable")),
                         "ValueError:original publication date or full article unavailable")
        self.assertEqual(watch.safe_candidate_error(ValueError("https://example.com/?secret=hidden")), "ValueError")


    def test_audited_publisher_url_survives_index_tracking_and_date_changes(self):
        original = watch.Item("Bing News", "exact old title", "https://example.com/article",
                              "2026-12-22T12:00:00Z", "unchanged source text")
        old = watch.deferred_candidate(original)
        state = {"verified_regulatory_events": {guard.PRIORITY_001_KEY: {}},
                 "verified_related_regulatory_sources": {original.key: {
                     "event": guard.PRIORITY_001_KEY, "source": "https://example.com/article",
                     "observation": old, "fingerprint": watch.source_observation_fingerprint(original)}}}
        new = watch.Item(original.source, original.title, original.url + "?utm_source=bing",
                         "2026-12-23T01:00:00Z", original.text)
        alias = watch.matching_audited_observation(new, state, watch.deferred_candidate(new))
        self.assertEqual(alias["event"], guard.PRIORITY_001_KEY)
        self.assertFalse(alias["delivered_as_new_event"])
        self.assertEqual(alias["audit_original_observation"], old)
        for value in (watch.Item(new.source, new.title, new.url, new.published, "new risk data"),
                      watch.Item(new.source, new.title, "https://example.com/different", new.published, new.text),
                      watch.Item(new.source, new.title, new.url, "2026-12-26T12:00:00Z", new.text)):
            self.assertIsNone(watch.matching_audited_observation(value, state, watch.deferred_candidate(value)))
        self.assertIsNone(watch.matching_audited_observation(new, {}, watch.deferred_candidate(new)))


    def test_dec29_piper_same_article_is_related_analysis_not_fourth_alert(self):
        state = {"verified_clinical_events": {guard.EVENT_005: {}},
                 "verified_regulatory_events": {guard.PRIORITY_001_KEY: {}}}
        rows = watch.PIPER_AUDIT_ROWS
        related = {}
        with patch.object(watch, "prepare_candidate", side_effect=AssertionError("audited exact source should not fetch again")):
            result = watch.prepare_independent_batch(state, [watch.candidate_from_record(row) for row in rows],
                dt.datetime(2026, 12, 29, 0, tzinfo=dt.timezone.utc), related)
        self.assertFalse(result[0] or result[-1])
        self.assertEqual(len(related), len(rows))
        self.assertTrue(all(r["delivered_as_new_event"] is False for r in related.values()))
        item = watch.candidate_from_record(rows[0])
        item.text += " genuinely changed article evidence"
        self.assertIsNone(watch.audited_piper_observation(item, state, watch.deferred_candidate(item)))
        self.assertIsNone(watch.audited_piper_observation(watch.candidate_from_record(rows[0]), {}, rows[0]))

    def test_piper_recap_original_date_and_body_not_new_trial(self):
        title = watch.PIPER_AUDIT_HEADING
        body = ("Piper Sandler said in a note to investors on Monday it expects the companies to announce new studies. "
                "The firm reiterated its Overweight rating on Moderna with a $305 price target. "
                "Earlier this month, the companies announced an interim analysis of their Phase 2 INTerpath-005 trial. "
                "Last week the FDA granted Priority Review, setting June 28, 2027 as the deadline.")
        day = watch.PIPER_AUDIT_DAY
        self.assertTrue(watch.analyst_context_article(title, body))
        self.assertEqual(watch.piper_recap_evidence(title, body, watch.PIPER_ORIGINAL_URL, day)["key"], guard.EVENT_005)
        self.assertIsNone(watch.piper_recap_evidence(title, body + " Today announced first patient dosed.", watch.PIPER_ORIGINAL_URL, day))
        self.assertIsNone(watch.piper_recap_evidence(title, body, watch.PIPER_ORIGINAL_URL, day + dt.timedelta(days=1)))
        self.assertFalse(watch.analyst_context_article("Merck announces new Phase 3 results", body))

    def test_verified_original_body_dedupes_index_title_and_publisher_variants(self):
        day = dt.date(2026, 12, 29)
        one = watch.Item("Bing News", "INTerpath-004 phase 2 trial results", "https://example.com/one", day.isoformat(), "first")
        two = watch.Item("Google News", "INTerpath-004 phase 2 clinical data", "https://example.com/two", day.isoformat(), "second")
        body = "Actual independently verified clinical results: HR=0.42."
        rec1 = watch.verified_article_record("https://publisher.example/article?utm_source=a", day, body)
        rec2 = watch.verified_article_record("https://mirror.example/article", day, body.replace(" ", "  "))
        self.assertEqual(rec1["key"], rec2["key"])
        revised = watch.verified_article_record(rec1["source"], day, body.replace("0.42", "0.37"))
        self.assertNotEqual(rec1["key"], revised["key"])
        now = dt.datetime(2026, 12, 29, 0, tzinfo=dt.timezone.utc)
        updates = {}
        related = {}
        with patch.object(watch, "event_key", return_value=None), \
             patch.object(watch, "prepare_candidate", side_effect=[watch.VerifiedArticle("검증 결과", rec1),
                                                                   watch.VerifiedArticle("다른 제목 결과", rec2)]):
            result = watch.prepare_independent_batch({}, [one, two], now, related, updates)
        self.assertEqual(len(result[0]), 1)
        self.assertEqual(len(updates), 1)
        self.assertEqual(len(result[-2]), 2)  # both retryable before receipt
        self.assertEqual(result[-1], [])
        self.assertFalse(related)
        delivered = {"delivered_original_articles": updates}
        with patch.object(watch, "event_key", return_value=None), \
             patch.object(watch, "prepare_candidate", return_value=watch.VerifiedArticle("다른 제목 결과", rec2)):
            result = watch.prepare_independent_batch(delivered, [two], now, related, {})
        self.assertEqual(result[0], [])
        self.assertEqual(result[-1], [])
        self.assertEqual(related[two.key]["status"], "same_receipt_verified_original_body")

    def test_original_article_checkpoint_only_pending_until_receipt(self):
        item = watch.Item("Bing News", "INTerpath-004 phase 2 trial results", "https://example.com/new",
                          "2026-12-29T00:00:00Z")
        rec = watch.verified_article_record(item.url, dt.date(2026, 12, 29), "new clinical data")
        with self.isolated() as initial:
            with patch.object(watch, "collect", return_value=[item]), patch.object(watch, "is_recent", return_value=True), \
                 patch.object(watch, "SOURCE_SUCCEEDED", 35), patch.object(watch, "ISSUER_QUERY_OK", True), \
                 patch.object(watch, "prepare_priority_reports", return_value=([], {}, "no_new_verified_priority")), \
                 patch.object(watch, "recover_bladder_005", return_value=("", "previously_delivered")), \
                 patch.object(watch, "trial_snapshot", side_effect=lambda nct: {"nct": nct}), \
                 patch.object(watch, "prepare_candidate", return_value=watch.VerifiedArticle("새 임상 결과", rec)):
                self.assertEqual(watch.main(), 0)
            live = json.loads(watch.STATE.read_text())
            pending = json.loads(watch.PENDING.read_text())
            self.assertNotIn("delivered_original_articles", live)
            self.assertEqual(pending["delivered_original_articles"][rec["key"]], rec)
            self.assertIn("새 임상 결과", watch.ALERT.read_text())


    def test_original_identity_checked_before_translation_and_only_one_translation_per_body(self):
        day = dt.date(2026, 12, 29)
        a = watch.Item("Bing News", "INTerpath-004 phase 2 trial results", "https://example.com/a", day.isoformat())
        b = watch.Item("Google News", "INTerpath-004 phase 2 data", "https://example.com/b", day.isoformat())
        rec = watch.verified_article_record("https://publisher.example/article", day, "same verified original")
        article = watch.VerifiedArticle("", rec, "source title", "same verified original")
        now = dt.datetime(2026, 12, 29, tzinfo=dt.timezone.utc)
        with patch.object(watch, "event_key", return_value=None), \
             patch.object(watch, "prepare_candidate", return_value=article), \
             patch.object(watch, "render_verified_article", return_value="검증된 새 결과") as render:
            updates = {}
            result = watch.prepare_independent_batch({}, [a, b], now, {}, updates)
            render.assert_called_once()
            self.assertEqual(len(result[0]), 1)
            self.assertEqual(len(updates), 1)
            self.assertEqual(len(result[-2]), 2)
            self.assertEqual(result[-1], [])
            render.reset_mock()
            result = watch.prepare_independent_batch({"delivered_original_articles": updates}, [a, b], now, {}, {})
            render.assert_not_called()
            self.assertFalse(result[0] or result[-1])
        with patch.object(watch, "event_key", return_value=None), \
             patch.object(watch, "prepare_candidate", return_value=article), \
             patch.object(watch, "render_verified_article", side_effect=RuntimeError("한국어 검증 실패")) as render:
            updates = {}
            result = watch.prepare_independent_batch({}, [a, b], now, {}, updates)
            render.assert_called_once()
            self.assertFalse(result[0] or updates)
            self.assertEqual(len(result[-1]), 2)

    def test_news_retry_is_bounded_and_does_not_treat_access_failure_as_empty(self):
        import time
        import urllib.error
        for code, headers, retry in ((503, {}, True), (429, {"Retry-After": "1"}, True),
                                     (403, {}, False), (429, {"Retry-After": "60"}, False)):
            err = urllib.error.HTTPError("https://example.com/rss", code, "fixture", headers, None)
            with self.subTest(code=code, headers=headers), \
                 patch.object(watch, "fetch", side_effect=[err, "<rss><channel/></rss>"]) as fetch, \
                 patch.object(time, "sleep") as sleep:
                if retry:
                    self.assertEqual(watch.rss("fixture", "Bing News"), [])
                    self.assertEqual(fetch.call_count, 2)
                    sleep.assert_called_once()
                else:
                    with self.assertRaises(urllib.error.HTTPError):
                        watch.rss("fixture", "Bing News")
                    fetch.assert_called_once()
                    sleep.assert_not_called()


    def test_jan01_recap_is_historical_context_not_new_trial(self):
        day = watch.JAN01_RECAP_DATE
        title = watch.JAN01_RECAP_HEADING
        body = ("Moderna soared 765% in 2026. Its CEO thinks it will work in more cancers than melanoma, "
                "he said on Bloomberg Talks on Oct. 26. On Aug. 19 the partners announced melanoma results; "
                "the full data showed a 42% lower risk. An interim win in bladder cancer and FDA priority review "
                "with a June 28, 2027 decision date followed. Kidney cancer comes next, and analysts expect interim "
                "data in early 2027. The article discusses valuation, not a new clinical result.")
        evidence = watch.jan01_recap_evidence(title, body, watch.JAN01_RECAP_URLS[0], day)
        self.assertIsNotNone(evidence)
        self.assertEqual(evidence["key"], guard.EVENT_005)
        self.assertIsNone(watch.jan01_recap_evidence(title, body, watch.JAN01_RECAP_URLS[0], day + dt.timedelta(days=1)))
        self.assertIsNone(watch.jan01_recap_evidence(title, body + " Kidney cancer results showed new benefit.",
                                                      watch.JAN01_RECAP_URLS[0], day))
        self.assertEqual(watch.original_material_evidence(title, body, watch.JAN01_RECAP_URLS[0], day), [])
        item = watch.Item("Bing News", title, watch.JAN01_RECAP_URLS[0], day.isoformat(), body)
        state = {"verified_clinical_events": {guard.EVENT_005: {}}, "verified_regulatory_events": {guard.PRIORITY_001_KEY: {}}}
        related = {}
        with patch.object(watch, "prepare_candidate", return_value=watch.PriorityEvidence(evidence)), \
             patch.object(watch, "render_verified_article", side_effect=AssertionError("historical recap cannot render")):
            result = watch.prepare_independent_batch(state, [item], dt.datetime(2027, 1, 1, tzinfo=dt.timezone.utc), related)
        self.assertFalse(result[0] or result[-1])
        self.assertEqual(related[item.key]["status"], "verified_jan01_recap_not_new_clinical_event")
        self.assertFalse(related[item.key]["delivered_as_new_event"])

    def test_actual_new_trial_evidence_is_retained_and_background_is_excluded(self):
        day = dt.date(2027, 1, 1)
        title = "INTerpath-004 renal cell carcinoma trial results"
        body = ("Merck and Moderna today announced that INTerpath-004 met its primary endpoint in renal cell carcinoma. "
                "INTerpath-004 enrolled 272 patients. "
                "Previously INTerpath-001 reduced melanoma recurrence by 42%.")
        facts = watch.original_material_evidence(title, body, "https://www.merck.com/news/test", day)
        self.assertEqual(len(facts), 2)
        self.assertIn("272 patients", facts[1])
        self.assertTrue(all("42%" not in fact for fact in facts))
        from intismeran_structured_telegram_send import language_guard
        record = watch.verified_article_record("https://www.merck.com/news/test", day, body)
        record["material_evidence"] = facts
        art = watch.VerifiedArticle("", record, title, body)
        with patch.object(language_guard, "translate_to_korean", side_effect=[
            "INTerpath-004 신장암 임상 1차 평가변수 달성", "INTerpath-004 환자 272명 등록"
        ]):
            report = watch.build_source_fact_report(art)
        self.assertIn("272명", report)
        self.assertIn(guard.TRIAL_IDS["004"], report)
        self.assertNotIn("원문에 제시된 인티스메란 임상", report)
        with patch.object(language_guard, "translate_to_korean", return_value="숫자가 빠진 번역"):
            with self.assertRaisesRegex(ValueError, "numeric translation incomplete"):
                watch.build_source_fact_report(art)
        self.assertFalse(watch.original_material_evidence(
            "Is it too late to buy Moderna stock?", "The author expects intismeran might work in more cancers than melanoma.",
            "https://example.com/column", day))


    def test_jan02_audited_backlog_requires_existing_receipt_and_exact_observation(self):
        rows = watch.AUDITED_JAN02_ROWS
        self.assertEqual(len(rows), 7)
        state = {"verified_clinical_events": {guard.EVENT_005: {}},
                 "verified_regulatory_events": {guard.PRIORITY_001_KEY: {}}}
        items = [watch.candidate_from_record(row["observation"]) for row in rows]
        related = {}
        with patch.object(watch, "prepare_candidate", side_effect=AssertionError("verified exact recap must not refetch")):
            reports, seen, _, _, retry, remaining = watch.prepare_independent_batch(
                state, items, dt.datetime(2027, 1, 2, tzinfo=dt.timezone.utc), related)
        self.assertFalse(reports or seen or retry or remaining)
        self.assertEqual(len(related), len(rows))
        self.assertTrue(all(x["delivered_as_new_event"] is False and x["confirmation_source"].startswith("https://")
                            for x in related.values()))
        for item in items:
            self.assertIsNone(watch.audited_jan02_source(item, {}, watch.deferred_candidate(item)))
            changed = watch.Item(item.source, item.title, item.url, item.published, item.text + " New adverse event data.")
            self.assertIsNone(watch.audited_jan02_source(changed, state, watch.deferred_candidate(changed)))
        # A different, unverified source remains eligible rather than being
        # consumed merely for mentioning the old milestone.
        other = watch.Item("Bing News", "New INTerpath-004 clinical trial results", "https://example.com/new",
                           "2027-01-02T00:00:00Z")
        with patch.object(watch, "prepare_candidate", side_effect=TimeoutError()):
            result = watch.prepare_independent_batch(state, [other], dt.datetime(2027, 1, 2, tzinfo=dt.timezone.utc))
        self.assertEqual(len(result[-1]), 1)
        self.assertNotIn(other.key, result[1])


    def test_direct_undated_reference_needs_exact_registry_checkpoint(self):
        page = ("A Phase 3 study of subcutaneous pembrolizumab and berahyaluronidase alfa "
                "in Stage I Non-Small Cell Lung Cancer INTerpath-014 NCT07513376")
        payload = {"protocolSection": {"identificationModule": {"nctId": "NCT07513376",
                   "officialTitle": "INTerpath-014 berahyaluronidase alfa"},
                   "statusModule": {"studyFirstPostDateStruct": {"date": "2026-04-07"},
                                    "lastUpdatePostDateStruct": {"date": "2026-12-17"},
                                    "overallStatus": "RECRUITING"},
                   "designModule": {"enrollmentInfo": {"count": 876}}}}
        rec = watch.registry_reference_014(page, payload)
        self.assertIsNone(rec["publication"])
        state = {"trials": {"NCT07513376": {"firstPosted": "2026-04-07", "lastUpdate": "2026-12-17",
                                           "overallStatus": "RECRUITING", "enrollment": 876}}}
        self.assertTrue(watch.same_registry_reference(rec, state))
        self.assertFalse(watch.same_registry_reference(rec, {}))
        with self.assertRaises(ValueError):
            watch.registry_reference_014(page.replace("NCT07513376", "NCT07513377"), payload)
        item = watch.candidate_from_record(next(x["observation"] for x in watch.DIRECT_SOURCE_ALIASES if x["kind"] == "registry"))
        state["deferred_candidates"] = [watch.deferred_candidate(item, "ValueError", "2027-01-03T00:00:00Z")]
        related = {}
        with patch.object(watch, "prepare_candidate", return_value=watch.PriorityEvidence(rec)):
            result = watch.prepare_independent_batch(state, [], dt.datetime(2027, 1, 2, tzinfo=dt.timezone.utc), related)
        self.assertFalse(result[0] or result[-1])
        self.assertTrue(watch.previous_related_matches(item, related[item.key], state))
        self.assertFalse(related[item.key]["delivered_as_new_event"])
        self.assertIsNone(watch.direct_source_alias(watch.Item(item.source, item.title, item.url, item.published, "changed content")))

    def test_paper_detail_requires_independent_endpoint_and_safety_evidence(self):
        primary = ("Intismeran melanoma NCT05933577. Recurrence-free survival was 82.2% and 70.0%. "
                   "Distant metastasis-free survival was 88.5% and 80.2%. Grade 3 adverse events "
                   "occurred in 23.6% and 20.3%.")
        secondary = ("Intismeran INTerpath-001 melanoma. 1137 patients, 24.6 months follow-up, 755 and 380 treated. "
                     "Overall survival did not meet the boundary (HR, 0.77; 95% CI, 0.45-1.31; P = .33). "
                     "Grade 3 to 5 adverse effects were 23.6% and 20.3%. Treatment-related AEs were 14.2% and 13.4%. "
                     "Discontinuation was 16.6% and 9.5%. Fatal AEs occurred in 8 patients (1.1%) vs none. "
                     "Of these deaths, 5 preceded the initial intismeran dose. "
                     "Investigators did not attribute any deaths to intismeran.")
        self.assertTrue(watch.verify_paper_details(primary, secondary))
        self.assertFalse(watch.verify_paper_details(primary, secondary.replace("16.6%", "6.6%")))
        self.assertFalse(watch.verify_paper_details(primary.replace("82.2%", "8.2%"), secondary))
        self.assertFalse(watch.verify_paper_details(primary, secondary.replace("did not meet", "met")))
        with patch.object(watch, "direct_body", return_value="Access denied"), \
             patch.object(watch, "fetch", return_value="not a paper"):
            with self.assertRaises(ValueError):
                watch.verified_paper_detail()

    def test_paper_detail_does_not_consume_pending_receipt_or_repeat(self):
        row = next(x for x in watch.DIRECT_SOURCE_ALIASES if x["kind"] == "paper")
        item = watch.candidate_from_record(row["observation"])
        rec = {"key": watch.PAPER_DETAIL_KEY, "kind": "historical_clinical_detail",
               "source": watch.PAPER_ONCLIVE, "publication": "2026-11-11"}
        article = watch.VerifiedArticle("흑색종 기존 상세 안전성 자료 보완", rec)
        now = dt.datetime(2027, 1, 2, tzinfo=dt.timezone.utc)
        with patch.object(watch, "prepare_candidate", return_value=article), \
             patch.object(watch, "event_key", return_value=None):
            result = watch.prepare_independent_batch({}, [item], now, {}, {})
            self.assertFalse(result[0])
            self.assertEqual(result[-1][0]["reason"], "prior_priority_receipt_unverified")
            state = {"verified_regulatory_events": {guard.PRIORITY_001_KEY: {}}}
            updates = {}
            result = watch.prepare_independent_batch(state, [item], now, {}, updates)
            self.assertEqual(len(result[0]), 1)
            self.assertIn(watch.PAPER_DETAIL_KEY, updates)
            self.assertNotIn("delivered_original_articles", state)
            self.assertTrue(result[-2])
            state["delivered_original_articles"] = updates
            result = watch.prepare_independent_batch(state, [item], now, {}, {})
            self.assertFalse(result[0] or result[-1])


    def test_invalid_feed_retries_same_query_and_validates_real_xml(self):
        import urllib.parse
        import xml.etree.ElementTree as ET
        malformed = "<rss><channel><item>"
        valid = "<rss><channel><item><title>New result</title><link>https://example.com/result</link></item></channel></rss>"
        for broken in (malformed, "<html><body>challenge</body></html>", "<rss/>"):
            with self.subTest(broken=broken), patch.object(watch, "fetch_news_xml", side_effect=[broken, valid]) as get, \
                 patch.object(watch, "SOURCE_RECOVERIES", []):
                rows = watch.rss("INTerpath-001 trial", "Bing News")
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0].url, "https://example.com/result")
                self.assertEqual(get.call_count, 2)
                first, second = [urllib.parse.parse_qs(urllib.parse.urlsplit(call.args[0]).query) for call in get.call_args_list]
                self.assertEqual(first["q"], second["q"])
                self.assertEqual(second["mkt"], ["en-US"])
                self.assertTrue(watch.SOURCE_RECOVERIES[0]["validated_alternative"])
        with patch.object(watch, "fetch_news_xml", side_effect=[malformed, malformed]) as get, \
             patch.object(watch, "SOURCE_RECOVERIES", []):
            with self.assertRaises(ET.ParseError):
                watch.rss("INTerpath-001 trial", "Bing News")
            self.assertEqual(get.call_count, 2)
            self.assertFalse(watch.SOURCE_RECOVERIES)

    def test_paper_timeline_requires_actual_confirmed_detail_and_exact_observation(self):
        obs = watch.PAPER_TIMELINE_AUDIT["observation"]
        item = watch.candidate_from_record(obs)
        state = {"delivered_original_articles": {watch.PAPER_DETAIL_KEY: {}},
                 "recipient_verified": True, "last_successful_delivery_kst": "2027-01-02T00:24:47+09:00"}
        related = {}
        with patch.object(watch, "prepare_candidate", side_effect=AssertionError("exact audited reference should not refetch")):
            result = watch.prepare_independent_batch(state, [item], dt.datetime(2027, 1, 2, tzinfo=dt.timezone.utc), related)
        self.assertFalse(result[0] or result[-1])
        self.assertFalse(related[item.key]["delivered_as_new_event"])
        self.assertEqual(related[item.key]["additional_context_not_sent"]["pyrexia_pct"], [52.2, 8.2])
        self.assertIsNone(watch.audited_paper_timeline(item, {}, obs))
        self.assertIsNone(watch.audited_paper_timeline(item, dict(state, recipient_verified=False), obs))
        changed = watch.Item(item.source, item.title, item.url, item.published, item.text + " New results")
        self.assertIsNone(watch.audited_paper_timeline(changed, state, obs))

    @contextlib.contextmanager
    def isolated(self, initialized=True):
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root = pathlib.Path(tmp)
            for name, path in (("STATE", root / "state.json"), ("OUT", root / "out"),
                               ("PENDING", root / "out/pending.json"), ("ALERT", root / "out/alert.md"), ("STATUS", root / "out/status.md")):
                stack.enter_context(patch.object(watch, name, path))
            state = {"initialized": initialized, "seen": ["existing"], "trials": {}}
            watch.STATE.write_text(json.dumps(state))
            stack.enter_context(patch.object(watch, "SOURCE_SUCCEEDED", 0))
            stack.enter_context(patch.object(watch, "SOURCE_ERRORS", []))
            stack.enter_context(patch.object(watch, "collect", return_value=[]))
            yield state

    def test_failed_initial_collection_does_not_create_checkpoint(self):
        with self.isolated(initialized=False) as initial:
            with patch.object(watch, "recover_bladder_005", return_value=("", "outside_recovery_window")), patch.object(watch, "trial_snapshot", side_effect=lambda nct: {"nct": nct, "error": "TimeoutError"}):
                self.assertEqual(watch.main(), 2)
            self.assertEqual(json.loads(watch.STATE.read_text()), initial)
            self.assertFalse(watch.PENDING.exists())

    def test_verified_recovery_is_only_pending_until_receipt(self):
        with self.isolated() as initial:
            report = guard.report_005([self.row()], guard.validate_registry_005(self.registry()))
            with patch.object(watch, "recover_bladder_005", return_value=(report, "verified")):
                self.assertEqual(watch.main(), 0)
            self.assertEqual(json.loads(watch.STATE.read_text()), initial)
            pending = json.loads(watch.PENDING.read_text())
            self.assertIn(guard.EVENT_005, pending["verified_clinical_events"])
            self.assertEqual(pending["verified_report_sha256"], guard.report_digest(watch.ALERT.read_text()))

    def test_uncertain_receipt_blocks_collection_and_preserves_baseline(self):
        with self.isolated() as initial:
            initial["intismeran_delivery_pending"] = {"message_ids": [7]}
            watch.STATE.write_text(json.dumps(initial))
            with patch.object(watch, "collect") as collect:
                self.assertEqual(watch.main(), 2)
                collect.assert_not_called()
            self.assertEqual(json.loads(watch.STATE.read_text()), initial)


if __name__ == "__main__":
    unittest.main()
