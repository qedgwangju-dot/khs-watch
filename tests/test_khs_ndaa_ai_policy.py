import datetime as dt
import html
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import khs_ndaa_ai_policy as watch
import khs_trusted_policy_news_watch as trusted_watch
import khs_policy_telegram_formatter as telegram_formatter

NOW = dt.datetime(2026, 11, 18, 15, tzinfo=ZoneInfo("Asia/Seoul"))
RASA = watch.BILL_SPECS[0]
NDAA = watch.BILL_SPECS[-2]
BASELINE = """<h1>Chairmen Mast, Moolenaar, and Crawford Send Second Request to
Jensen Huang and NVIDIA to Brief Congress on the Chinese Intelligence Asset</h1>
<time>November 12, 2026</time><p>This situation is a prime example of why Congress
must immediately pass the AI OVERWATCH Act, Chip Security Act, MATCH Act, and
Remote Access Security Act in the NDAA.</p>"""
H11244_TEXT = """SEC. 852. PROHIBITION ON THE PROCUREMENT AND OPERATION OF COVERED UNMANNED GROUND VEHICLE SYSTEMS.
§ 4866. Prohibition on the procurement and operation of covered unmanned ground vehicle systems.
(a) PROHIBITION ON OPERATION OF COVERED UNMANNED GROUND VEHICLE SYSTEMS.—Except as provided in subsection (b), beginning on the date that is one 12 year after the date of the enactment of this section, the 13 Secretary of Defense may not procure, lease, or otherwise 14 obtain a covered unmanned ground vehicle system.
(b) EXCEPTION.—The prohibition shall not apply if procurement or operation is in the national interests of the United States and the sole purpose is research, evaluation, training, testing, or analysis for electronic warfare, information warfare operations, cybersecurity, or the development of unmanned ground vehicle system technology or counter-unmanned ground vehicle system technology; or counter-terrorism or counterintelligence activities, protective missions, or Federal criminal or national security investigations (including forensic investigations).
Before operational use, the system can no longer transfer data to, or download data from, a covered foreign entity and poses no national security risk or cybersecurity risk, as determined by the Secretary of Defense.
(c) DEFINITIONS.—Covered foreign entity has its principal place of business in a covered nation, is subject to the influence or control of the government of a covered nation, or is a subsidiary or affiliate of an entity described above. Covered unmanned ground vehicle system means an unmanned ground vehicle system manufactured or assembled by a covered foreign entity. Unmanned ground vehicle system means a vehicle or mechanical device capable of locomotion, navigation, or movement on the ground and operates at a distance from one or more operators or supervisors based on commands or in response to sensor data; includes humanoid robots, mobile robotics, remote surveillance vehicles, and autonomous patrol technologies; and the vehicle or mechanical device, its payload, and any external device used to control it."""
RULES_PAGE = '''<h1>H.R. 11244 - Mike Rogers NDAA</h1><p>Text of H.R. 11244 PDF (as introduced)</p><a href="/sites/evo-subsites/republicans-rules.house.gov/files/documents/ndaa27_hr_xml.pdf">Bill Text</a>'''


def status_xml(spec=RASA, date="2026-11-16", action="Passed House.", code="H37100",
               title="Remote Access Security Act", extra="", version="", update="2026-11-17"):
    return f"""<billStatus><bill><congress>119</congress><type>{spec.bill_type.upper()}</type>
    <number>{spec.number}</number><title>{html.escape(title)}</title><updateDate>{update}</updateDate>
    <latestAction><actionDate>{date}</actionDate><text>{html.escape(action)}</text></latestAction>
    <actions><item><actionDate>{date}</actionDate><actionCode>{code}</actionCode>
    <sourceSystem><name>House floor actions</name></sourceSystem><text>{html.escape(action)}</text>
    </item></actions>{extra}{version}</bill></billStatus>"""


def collect_fixture(raw, spec=RASA):
    def fetch(url, timeout):
        assert timeout == 8
        return BASELINE if url == watch.BASELINE_URL else raw
    with patch.object(watch, "BILL_SPECS", (spec,)), \
            patch.object(watch, "collect_h11244_ugv_item", return_value=None):
        return watch.collect_ndaa_items(NOW, fetch)


class NdaaPolicyTests(unittest.TestCase):
    def test_h11244_ugv_profile_covers_scope_exceptions_and_legislative_stage(self):
        item = watch._h11244_ugv_item(H11244_TEXT)
        profile = item["ndaa_profile"]
        detail = " ".join(profile["actual_bullets"])
        self.assertEqual(item["ndaa_bill_id"], "119-HR11244")
        self.assertIn("as introduced", profile["stage"])
        self.assertIn("아직 법률로 제정", profile["core"])
        self.assertIn("국방부 조달 제한", profile["scope_note"])
        self.assertIn("조달·임차·기타 확보", detail)
        self.assertIn("휴머노이드 로봇", detail)
        self.assertIn("외부 제어장치", detail)
        self.assertIn("예외 1", detail)
        self.assertIn("예외 2", detail)
        self.assertIn("UGV/대(對)UGV 기술 개발", detail)
        self.assertIn("포렌식 포함", detail)
        self.assertIn("일괄 금지", detail)
        self.assertEqual(item["link"], watch.RULES_PDF_URL)

    def test_h11244_pdf_text_fails_closed_if_a_material_clause_is_missing(self):
        with self.assertRaisesRegex(ValueError, "text incomplete or mismatched"):
            watch._h11244_ugv_item(H11244_TEXT.replace("humanoid robots", "robots"))

    def test_h11244_telegram_summary_is_compact_without_losing_material_facts(self):
        item = watch._h11244_ugv_item(H11244_TEXT)
        item["official_direct_verified"] = True
        rule = next(row for row in trusted_watch.STORY_RULES if row.key == watch.NDAA_KEY)
        rendered = trusted_watch.render_alert_bundle(
            [{"rule": rule, "items": [item]}],
            dt.datetime(2026, 12, 9, 12, 49, tzinfo=ZoneInfo("Asia/Seoul")),
        )
        now = dt.datetime(2026, 12, 9, 12, 49, tzinfo=ZoneInfo("Asia/Seoul"))
        title, body = telegram_formatter.format_policy_message(
            "정책 워치", rendered, rates={}, now=now,
        )
        messages = telegram_formatter.prepare_telegram_messages(title, body)
        self.assertEqual(len(messages), 1)
        self.assertLessEqual(len(messages[0]), 1800)
        for expected in (
            "발의 문안(as introduced)", "아직 통과·제정 전", "조달·임차·기타 확보",
            "북한·중국·러시아·이란", "휴머노이드", "원격감시 차량",
            "탑재체·외부 제어장치", "전자전·정보전·사이버보안", "포렌식 포함",
            "데이터 송수신을 차단", "일반 민간 판매 금지", "12월 10일 02:00",
            "한국 업체의 미 국방부 계약",
        ):
            self.assertIn(expected, messages[0])
        self.assertIn(f'href="{watch.RULES_PDF_URL}"', messages[0])
        self.assertEqual(messages[0].count("href="), 1)
        self.assertEqual(messages[0].count("12월 9일 12:00 ET"), 1)

    def test_pdf_page_footer_is_removed_before_joining_split_statutory_text(self):
        joined = watch._join_rules_pdf_pages([
            "or the development of unmanned ground vehicle system",
            "855 technology or counter-unmanned ground vehicle system technology VerDate Mar 15 2010 page metadata",
        ])
        normalized = watch._normalize_rules_pdf_text(joined)
        self.assertIn("or the development of unmanned ground vehicle system technology", normalized)

    def test_rules_page_must_link_to_the_official_as_introduced_pdf(self):
        self.assertEqual(watch._rules_pdf_url(RULES_PAGE), watch.RULES_PDF_URL)
        with self.assertRaisesRegex(ValueError, "as introduced"):
            watch._rules_pdf_url(RULES_PAGE.replace("as introduced", "final"))
        bad_host = RULES_PAGE.replace("/sites/evo-subsites", "https://example.com/sites/evo-subsites")
        with self.assertRaisesRegex(ValueError, "PDF link missing"):
            watch._rules_pdf_url(bad_host)

    def test_h11244_collector_reads_official_page_and_pdf_once(self):
        calls = []
        def fetch_text(url, timeout):
            calls.append((url, timeout))
            return RULES_PAGE
        def fetch_pdf(url, timeout):
            calls.append((url, timeout))
            return b"%PDF-test"
        current = dt.datetime(2026, 12, 9, 9, tzinfo=ZoneInfo("Asia/Seoul"))
        with patch.object(watch, "_ugv_event_already_confirmed", return_value=False), \
                patch.object(watch, "_extract_h11244_ugv_section", return_value=H11244_TEXT):
            item = watch.collect_h11244_ugv_item(current, fetch_text, fetch_pdf)
        self.assertEqual(calls, [(watch.RULES_PAGE_URL, watch.RULES_PAGE_TIMEOUT),
                                 (watch.RULES_PDF_URL, watch.RULES_PDF_TIMEOUT)])
        self.assertEqual(item["ndaa_event_key"], watch.UGV_EVENT_KEY)
        self.assertEqual(item["ndaa_stage"], "introduced-text-pending-hearing")

    def test_baseline_is_urging_not_enactment(self):
        item = watch.baseline_item(BASELINE, NOW)
        self.assertEqual(item["ndaa_event_key"], "package-urged-2026-11-12")
        self.assertIn("촉구", item["ndaa_profile"]["stage"])
        self.assertIn("제정 확인 아님", item["ndaa_profile"]["stage"])
        self.assertIsNone(watch.classify_action("Congress must immediately pass these bills in the NDAA."))

    def test_baseline_requires_all_four_bills_and_exact_date(self):
        for old, new in (("Remote Access Security Act", "another bill"),
                         ("November 12, 2026", "November 12, 2025"),
                         ("must immediately pass", "has now passed")):
            with self.assertRaises(ValueError):
                watch.baseline_item(BASELINE.replace(old, new), NOW)

    def test_baseline_does_not_assert_chip_hardware_or_gps_mandate(self):
        text = " ".join(watch.baseline_item(BASELINE, NOW)["ndaa_profile"]["actual_bullets"])
        self.assertNotIn("GPS 의무", text)
        self.assertIn("일률적 의무화로 단정하지 않습니다", text)

    def test_submission_does_not_equal_adoption(self):
        self.assertEqual(watch.classify_action("Amendment SA 6683 submitted and ordered to lie on the table."), "amendment-submitted")
        self.assertEqual(watch.classify_action("Amendment SA 6683 agreed to in Senate."), "amendment-adopted")
        self.assertIsNone(watch.classify_action("Amendment SA 6683 not agreed to."))

    def test_an_act_and_enacting_clause_do_not_prove_enactment(self):
        doc = watch.parse_bill_status(status_xml(action="Referred to the Senate Committee.", code="", title="AN ACT",
            extra="<summaries><text>Be it enacted by the Senate and House</text></summaries>"), RASA, NOW)
        self.assertEqual(doc["action"]["stage"], "committee-referred")
        self.assertIsNone(watch.classify_action("Be it enacted by the Senate and House of Representatives"))

    def test_wrong_bill_and_nested_related_bill_cannot_contaminate(self):
        with self.assertRaises(ValueError):
            watch.parse_bill_status(status_xml(spec=NDAA), RASA, NOW)
        nested = "<relatedBills><item><actions><item><actionDate>2026-11-18</actionDate><text>Became Public Law No: 119-999.</text></item></actions></item></relatedBills>"
        doc = watch.parse_bill_status(status_xml(extra=nested), RASA, NOW)
        self.assertEqual(doc["action"]["stage"], "passed-house")

    def test_same_action_key_survives_metadata_update_and_late_text(self):
        first = collect_fixture(status_xml())
        later = collect_fixture(status_xml(update="2026-11-18",
            version="<textVersions><item><type>Engrossed in House</type><date>2026-11-16T05:00:00Z</date></item></textVersions>"))
        self.assertEqual(first[0]["ndaa_event_key"], later[0]["ndaa_event_key"])

    def test_new_stage_has_independent_key(self):
        before = collect_fixture(status_xml())[0]
        after = collect_fixture(status_xml(date="2026-11-17", action="Passed Senate.", code=""))[0]
        self.assertNotEqual(before["ndaa_event_key"], after["ndaa_event_key"])

    def test_explicit_law_number_required_for_became_law(self):
        self.assertEqual(watch.classify_action("Became Public Law No: 119-123."), "enacted")
        self.assertIsNone(watch.classify_action("Became Public Law"))
        item = collect_fixture(status_xml(action="Became Public Law No: 119-123."))[0]
        self.assertIn("119-123", item["ndaa_event_key"])
        self.assertIn("조항별 시행", " ".join(item["ndaa_profile"]["actual_bullets"]))

    def test_old_actions_not_replayed_and_future_actions_rejected(self):
        old = watch.parse_bill_status(status_xml(date="2026-01-13"), RASA, NOW)
        self.assertIsNone(old["action"])
        with self.assertRaisesRegex(ValueError, "future"):
            watch.parse_bill_status(status_xml(date="2026-11-19"), RASA, NOW)
        self.assertIsNone(watch.baseline_item(BASELINE, NOW - dt.timedelta(days=8)))
        self.assertIsNone(watch.baseline_item(BASELINE, NOW + dt.timedelta(days=22)))

    def test_http_and_identity_failures_are_visible_not_no_change(self):
        def fail(url, timeout):
            raise TimeoutError("probe timeout")
        with patch.object(watch, "BILL_SPECS", (RASA,)):
            self.assertEqual(watch.collect_ndaa_items(NOW, fail), [])
        failures = watch.get_source_failures()
        self.assertEqual(len(failures), 2)
        self.assertIn("TimeoutError", failures[0]["error"])
        collect_fixture(status_xml(spec=NDAA))
        self.assertIn("identity mismatch", watch.get_source_failures()[0]["error"])

    def test_ndaa_passage_without_body_does_not_claim_package_inclusion(self):
        item = collect_fixture(status_xml(spec=NDAA), NDAA)[0]
        self.assertEqual(item["ndaa_included_topics"], [])
        self.assertIn("편입 확정 아님", item["ndaa_profile"]["scope_note"])
        self.assertIn("모두 포함됐다고 판단하지 않습니다", " ".join(item["ndaa_profile"]["actual_bullets"]))

    def test_body_requires_operative_short_title_not_contents_or_reference(self):
        self.assertEqual(watch._inclusion("<bill><toc>Chip Security Act</toc><section><text>Congress should pass the MATCH Act.</text></section></bill>"), [])
        raw = '<bill><section><header>Short title</header><text>This subtitle may be cited as the “Chip Security Act”.</text></section></bill>'
        self.assertEqual(watch._inclusion(raw), ["chip_security"])

    def test_body_identity_and_failed_reads_preserve_inclusion_uncertainty(self):
        raw = '<bill><form><congress>119th CONGRESS</congress><legis-num>H. R. 2683</legis-num></form><section><text>This subtitle may be cited as the “Chip Security Act”.</text></section></bill>'
        with self.assertRaisesRegex(ValueError, "identity mismatch"):
            watch._inclusion(raw, NDAA)
        with self.assertRaisesRegex(ValueError, "not an official"):
            watch._inclusion('<html><body>Access denied</body></html>')
        url = 'https://www.govinfo.gov/content/pkg/BILLS-119hr8800eh/xml/BILLS-119hr8800eh.xml'
        doc = watch.parse_bill_status(status_xml(spec=NDAA), NDAA, NOW)
        doc['versions'] = [{'type': 'Engrossed in House', 'date': '2026-11-16', 'urls': [url]}]
        def fail(url, timeout):
            raise TimeoutError('body fetch timeout')
        item, failure = watch._action_item(doc, fail)
        self.assertEqual(item['ndaa_included_topics'], [])
        self.assertIn('조회 실패', item['ndaa_profile']['scope_note'])
        self.assertIn('TimeoutError', failure['error'])

    def test_body_short_title_check_does_not_upgrade_legislative_stage(self):
        url = 'https://www.govinfo.gov/content/pkg/BILLS-119hr8800eh/xml/BILLS-119hr8800eh.xml'
        doc = watch.parse_bill_status(status_xml(spec=NDAA), NDAA, NOW)
        doc['versions'] = [{'type': 'Engrossed in House', 'date': '2026-11-16', 'urls': [url]}]
        raw = '<bill><form><congress>119th CONGRESS</congress><legis-num>H. R. 8800</legis-num></form><section><text>This subtitle may be cited as the “Chip Security Act”.</text></section></bill>'
        item, failure = watch._action_item(doc, lambda url, timeout: raw)
        self.assertIsNone(failure)
        self.assertEqual(item['ndaa_stage'], 'passed-house')
        self.assertEqual(item['ndaa_included_topics'], ['chip_security'])
        self.assertIn('하원 통과본', item['ndaa_profile']['scope_note'])

    def test_unrelated_ndaa_amendments_are_excluded(self):
        doc = watch.parse_bill_status(status_xml(spec=NDAA, action="Amendment SA 9999 agreed to in Senate."), NDAA, NOW)
        self.assertIsNone(doc["action"])
        doc = watch.parse_bill_status(status_xml(spec=NDAA, action="Amendment SA 6683 submitted in Senate."), NDAA, NOW)
        self.assertEqual(doc["action"]["stage"], "amendment-submitted")

    def test_cloture_and_failed_passage_do_not_become_passage(self):
        self.assertEqual(set(watch.STAGE_LABELS), set(watch.STAGE_EXPLANATIONS))
        item = collect_fixture(status_xml(
            action="Cloture motion on the motion to proceed not invoked in Senate by Yea-Nay Vote. 50 - 46.",
            code="",
        ))[0]
        self.assertIn("법안 자체가 부결된 것은 아닙니다", item["ndaa_profile"]["core"])
        self.assertIn("찬성 50표·반대 46표", item["ndaa_profile"]["actual_bullets"][0])
        self.assertEqual(watch.classify_action("Cloture motion on the motion to proceed not invoked in Senate by Yea-Nay Vote. 50 - 46."), "cloture-failed")
        self.assertEqual(watch.classify_action("On passage Failed by the Yeas and Nays: 210 - 220."), "passage-failed")
        self.assertEqual(watch.classify_action("Ordered to be Reported in the Nature of a Substitute by the Yeas and Nays: 42 - 0."), "committee-approved")

    def test_correct_bulk_endpoint_and_bounded_workers(self):
        self.assertTrue(RASA.url.endswith("/BILLSTATUS-119hr2683.xml"))
        with patch.object(watch, "ThreadPoolExecutor", wraps=watch.ThreadPoolExecutor) as executor:
            collect_fixture(status_xml())
        executor.assert_called_once_with(max_workers=4)


if __name__ == "__main__":
    unittest.main()
