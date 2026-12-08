import datetime as dt
import json
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from scripts import khs_policy_telegram_formatter as formatter
from scripts import khs_trusted_policy_news_watch as host


NOW = dt.datetime(2026, 12, 8, 19, 0, tzinfo=ZoneInfo("Asia/Seoul"))
TITLE = (
    "Certain Oil Country Tubular Goods From the Republic of Korea: Preliminary Results and "
    "Rescission, in Part, of Antidumping Duty Administrative Review; 2024-2025"
)
BODY = """
DEPARTMENT OF COMMERCE
International Trade Administration
[A-580-870]
Certain Oil Country Tubular Goods From the Republic of Korea: Preliminary Results and Rescission, in Part, of Antidumping Duty Administrative Review; 2024-2025
SUMMARY: The U.S. Department of Commerce (Commerce) preliminarily determines that certain oil country tubular goods (OCTG) from Korea were sold at prices below normal value. The period of review (POR) is September 1, 2024, through August 31, 2025. In addition, Commerce is rescinding the review with respect to nine companies.
The merchandise subject to the Order is OCTG from Korea.
Rescission of Administrative Review, in Part: there were no reviewable, suspended entries of subject merchandise during the POR.
ILJIN Steel Corporation..................................... 1.22
SeAH Steel Corporation...................................... 0.00
Review-Specific Rate for Non-Examined Companies *........... 1.22
Commerce intends to verify the information submitted by ILJIN relied upon for the final results.
Case briefs or other written comments may be submitted no later than seven days after the date on which the last verification report is issued in this review. Rebuttal briefs may be filed not later than five days after the date for filing case briefs.
Interested parties who wish to request a hearing must submit a written request within 30 days after the date of publication of this notice.
For the companies listed in Appendix III, Commerce intends to issue rescission instructions to CBP no earlier than 35 days after the date of publication of this notice in the Federal Register.
Cash Deposit Requirements: The following deposit requirements will be effective for shipments entered on or after the publication date of the final results of this administrative review.
For previously investigated or reviewed companies not covered by this review, the cash deposit rate will continue to be the company-specific cash deposit rate published for the most recently completed segment of this proceeding in which the company participated.
If the exporter is not a firm covered in this review, or the LTFV investigation, but the manufacturer is, then the cash deposit rate will be the rate established for the most recent segment for the manufacturer of the merchandise.
The cash deposit rate for all other manufacturers or exporters will continue to be 5.24 percent, the all-others rate established in the LTFV investigation.
Appendix III: Companies for Which the Administrative Review Is Rescinded
1. Dong-A Steel Co., Ltd.
2. HiSteel Co., Ltd.
3. K Steel Corporation on Behalf of MS
4. Kukje Steel Co., Ltd.
5. MSTEEL Co., Ltd.
6. Nissei Trading Co., Ltd.
7. POSCO International Corporation
8. Sung Won Steel Co., Ltd.
9. TGS Pipe Co. Ltd.
"""
API_URL = "https://www.federalregister.gov/api/v1/documents/2026-24848.json"
FULL_TEXT_URL = "https://www.federalregister.gov/documents/full_text/text/2026/12/08/2026-24848.txt"


class KoreaOctgFederalRegisterTests(unittest.TestCase):
    def setUp(self):
        self.rule = next(rule for rule in host.STORY_RULES if rule.key == "global_korea_policy_shock_broad")
        self.link = host.KOREA_OCTG_AD_REVIEW_URL
        self.facts = host.korea_octg_ad_review_facts(
            TITLE, BODY, host.KOREA_OCTG_AD_REVIEW_DOC, self.link,
        )
        self.assertIsNotNone(self.facts)
        self.item = {
            "title": TITLE,
            "description": BODY,
            "link": self.link,
            "source": "미 연방관보·미 상무부",
            "published_kst": NOW.isoformat(timespec="seconds"),
            "official_api_verified": True,
            "official_full_text_verified": True,
            "federal_register_document_number": host.KOREA_OCTG_AD_REVIEW_DOC,
            "korea_octg_ad_review_facts": self.facts,
        }

    def test_article_margins_scope_and_procedural_facts_are_fail_closed(self):
        self.assertEqual(self.facts["margins"], {"ILJIN": "1.22", "SeAH": "0.00", "non_examined": "1.22"})
        self.assertEqual(self.facts["rescinded_count"], 9)
        self.assertEqual(self.facts["all_other_rate"], "5.24")
        self.assertIsNone(host.korea_octg_ad_review_facts(
            TITLE.replace("Antidumping Duty Administrative Review", "Antidumping and Countervailing Duty Administrative Review"),
            BODY, host.KOREA_OCTG_AD_REVIEW_DOC, self.link,
        ))
        self.assertIsNone(host.korea_octg_ad_review_facts(
            TITLE, BODY.replace("SeAH Steel Corporation...................................... 0.00", "SeAH Steel Corporation...................................... 2.00"),
            host.KOREA_OCTG_AD_REVIEW_DOC, self.link,
        ))
        self.assertIsNone(host.korea_octg_ad_review_facts(
            TITLE, BODY.replace("5.24 percent", "4.24 percent"),
            host.KOREA_OCTG_AD_REVIEW_DOC, self.link,
        ))
        self.assertIsNone(host.korea_octg_ad_review_facts(
            TITLE, BODY, host.KOREA_OCTG_AD_REVIEW_DOC, "https://example.com/2026-24848",
        ))

    def test_policy_message_names_the_action_and_keeps_preliminary_stage_clear(self):
        profile = host.item_story_profile(self.rule, [self.item])
        self.assertIn("반덤핑 행정재심 예비결과", profile["title"])
        self.assertNotIn("상계관세", profile["title"])
        rendered = host.render_alert_bundle([{
            "rule": self.rule,
            "items": [self.item],
            "fingerprint": host.story_event_fingerprint(self.rule, [self.item]),
            "legacy_fingerprint": host.fingerprint(self.rule, [self.item]),
        }], NOW)
        for expected in (
            "ILJIN Steel 1.22%", "SeAH Steel 0.00%", "개별심사 미선정 업체 1.22%",
            "2024년 9월 1일~2025년 8월 31일", "9개사", "POSCO International Corporation",
            "최종결과 게재일(당일 포함)부터 미국에 수입 통관되는 대상 선적분에 적용",
            "가장 최근 참여 구간의 회사별 예치율을 유지합니다",
            "5.24% 기타율을 적용", "최종결과 발표일: 미공표",
            "공청회 신청 기한: 게재 후 30일 이내", "상계관세(CVD) 결정은 아닙니다",
            "마지막 검증보고서 발행일부터 7일 이내 본안 의견서",
            "그 제출기한부터 5일 이내 반박서면", "91 FR 80159–80162",
        ):
            self.assertIn(expected, rendered)
        for company in host.KOREA_OCTG_RESCINDED_COMPANIES:
            self.assertEqual(rendered.count(company), 1)
        for heading in (
            "- 핵심:", "- 예비 덤핑마진:", "- 재심 철회 9개사:",
            "- 현금예치율:", "- 절차 일정:", "- 적용 범위:", "- 다음 확인:",
        ):
            self.assertEqual(rendered.count(heading), 1)
        self.assertEqual(rendered.count("ILJIN 제출자료 검증"), 1)
        self.assertEqual(rendered.count("최종결과 게재일(당일 포함)부터 미국에 수입 통관되는 대상 선적분"), 1)
        self.assertNotIn("- 실제 내용:", rendered)
        self.assertNotIn("- 현재 단계:", rendered)
        self.assertNotIn("- 타임라인:", rendered)
        self.assertNotIn("[상·", rendered)
        self.assertNotIn("투자 조언이 아닌 참고용 정책·규제 알림입니다", rendered)
        self.assertLess(len(rendered), 4096)
        title, formatted = formatter.format_policy_message(
            f"정책 워치: {profile['title']}", rendered, now=NOW,
        )
        self.assertEqual(formatter.validate_final_policy_message(title, formatted), [])

    def test_live_collector_requires_official_full_text_not_category_or_abstract(self):
        document = {
            "document_number": host.KOREA_OCTG_AD_REVIEW_DOC,
            "publication_date": "2026-12-08",
            "title": TITLE,
            "abstract": "OCTG administrative review, preliminary results.",
            "html_url": self.link,
            "raw_text_url": FULL_TEXT_URL,
        }

        def fake_fetch(url, timeout=8):
            if url == API_URL:
                return json.dumps(document)
            if url == FULL_TEXT_URL:
                return BODY
            return ""

        with patch.object(host, "fetch_text", side_effect=fake_fetch):
            items = host.collect_rule_items(self.rule, NOW)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["official_full_text_verified"])
        self.assertEqual(host.semantic_policy_event_key(items[0]), host.KOREA_OCTG_AD_REVIEW_EVENT)
        self.assertEqual(host.alert_confirmation_status(self.rule, items)[0], "공식 확인")


if __name__ == "__main__":
    unittest.main()
