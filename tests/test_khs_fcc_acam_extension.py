import datetime as dt
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from scripts import khs_fcc_acam_correction as correction
from scripts import khs_policy_alert_router as router
from scripts import khs_policy_telegram_formatter as formatter
from scripts import khs_policy_watch as watch
from scripts import khs_telegram_delivery_guard as guard


NOW = dt.datetime(2026, 12, 3, 19, 20, tzinfo=ZoneInfo("Asia/Seoul"))
RAW = """[FR Doc No: 2026-24570] ACTION: Final rule. FCC 26-79
adopted on November 16, 2026, and released on November 18, 2026.
91 FR 34201, June 5, 2026. Without the rule it would terminate at the end of 2026.
DATES: Effective January 4, 2027. The Commission extends A-CAM I through December 31, 2028.
The extension applies to nine companies at the holding- company level and provides approximately $8 million in annual high-cost support.
It provides approximately $16 million over the extension period before any recovery.
It does not impose new deployment obligations. Existing obligations include quarterly network performance testing.
They maintain voice service, annual reporting obligations and support recovery.
Those missing existing deployment obligations by December 31, 2026 have through December 31, 2027, to cure such noncompliance.
"""


def item():
    return {
        "source": "Federal Register FCC",
        "title": "Reforming the High-Cost Program for an All-IP Future",
        "document_number": "2026-24570",
        "document_type": "Rule",
        "publication_date": "2026-12-03",
        "link": correction.SOURCE,
        "source_body": RAW,
    }


class FccAcamExtensionTests(unittest.TestCase):
    def test_official_body_and_dates_are_required(self):
        for changed in (
            RAW.replace("2026-24570", "2026-24571"),
            RAW.replace("$8 million", "$80 million"),
            RAW.replace("January 4, 2027", "January 4, 2028"),
            RAW.replace("does not impose new deployment obligations", "imposes new deployment obligations"),
        ):
            self.assertIsNone(watch.fcc_acam_extension_profile(item(), changed))
        wrong = item()
        wrong["link"] = correction.SOURCE.replace("2026-24570", "2026-24571")
        self.assertIsNone(watch.fcc_acam_extension_profile(wrong, RAW))
        wrong = item()
        wrong["publication_date"] = "2026-12-04"
        self.assertIsNone(watch.fcc_acam_extension_profile(wrong, RAW))

    def test_classification_and_delivery_preserve_source_facts(self):
        classified = watch.classify_item(item())
        self.assertIsNotNone(classified)
        self.assertTrue(classified["body_verified"])
        self.assertEqual(classified["importance"], "중")
        selected = router.select_sendable_policy_alerts([classified], NOW)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["policy_event_key"], watch.FCC_ACAM_EXTENSION_EVENT_KEY)
        rendered = router.render_policy_report([classified], NOW)
        with tempfile.TemporaryDirectory() as folder:
            lane = guard.Lane("policy", Path(folder) / "title.txt", Path(folder) / "body.md")
            lane.title.write_text("정책 워치: FCC 농촌 통신 지원", encoding="utf-8")
            lane.body.write_text(rendered, encoding="utf-8")
            rates = {"USD": {"value": 1326.77, "source": "fixture", "reference_time_kst": NOW.isoformat(), "query_time_kst": NOW.isoformat()}}
            with patch.object(formatter, "collect_rates", return_value=rates):
                guard.guard_lane(lane)
            self.assertTrue(lane.body.exists(), "source-verified policy was blocked")
            delivered = lane.body.read_text(encoding="utf-8")
            for fact in ("9개 회사", "800만달러", "1,600만달러", "2028년 말", "분기 성능시험",
                         "2026년 11월 16일", "2026년 11월 18일", "2026년 12월 3일",
                         "2027년 1월 4일", "2027년 12월 31일", "2028년 12월 31일",
                         "신규 지원사업이나 신규 구축 의무가 아닙니다", "환율 기준:"):
                self.assertIn(fact, delivered)
            self.assertIn(f'<a href="{correction.SOURCE}">원문</a>', delivered)
            self.assertNotIn("통신 인프라 정책 시간표를 바꿀 수", delivered)

    def test_generic_fcc_alert_is_quarantined_without_blocking_verified_item(self):
        generic = {
            "source": "Federal Register FCC", "title": "Unknown FCC notice",
            "title_ko": "FCC, 통신·주파수·위성 규제 문서 공표",
            "policy_plain_summary": "FCC 통신·주파수·위성 규제 문서는 통신 인프라 정책 시간표를 바꿀 수 있지만, 문서 성격에 따라 시장 영향 차이가 큽니다.",
            "link": "https://www.federalregister.gov/documents/2026/12/03/2026-24571/example",
        }
        valid = watch.classify_item(item())
        selected = router.select_sendable_policy_alerts([generic, valid], NOW)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["policy_event_key"], watch.FCC_ACAM_EXTENSION_EVENT_KEY)

    def test_correction_refetches_verified_source_and_has_no_unverified_fallback(self):
        with patch.object(watch, "fetch_text", return_value=(RAW, None)):
            title, body = correction.build_correction(NOW)
        self.assertIn("보완", title)
        self.assertIn("800만달러", body)
        self.assertIn("2027년 1월 4일", body)
        with patch.object(watch, "fetch_text", return_value=("unrelated document", None)):
            with self.assertRaises(RuntimeError):
                correction.build_correction(NOW)

    def test_correction_dispatch_does_not_acknowledge_other_candidates(self):
        workflow = (correction.ROOT / ".github/workflows/khs-policy-watch.yml").read_text(encoding="utf-8")
        self.assertIn("fcc_acam_correction_only=true", workflow)
        self.assertIn("Only one manual policy supplement may be requested per run", workflow)
        self.assertIn("env.KHS_FCC_ACAM_CORRECTION != 'true' && hashFiles('out/khs_telegram_delivery_confirmed.json')", workflow)
        self.assertIn('[ "$KHS_FCC_ACAM_CORRECTION" = "true" ]', workflow)
        self.assertIn('state_paths=(data/khs_telegram_delivery_seen.json data/khs_policy_source_contract_state.json)', workflow)


if __name__ == "__main__":
    unittest.main()
