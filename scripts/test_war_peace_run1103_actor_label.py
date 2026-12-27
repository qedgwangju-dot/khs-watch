"""Offline regression for the unverified run 1103 headline."""
import datetime as dt
import unittest

import war_peace_reconstruction_watch_clean as clean


class NamedActorHeadingTests(unittest.TestCase):
    def test_unverified_headline_does_not_infer_lebanon(self):
        title = "이스라엘, 헤즈볼라 '군 1인자' 은신처 공습…사망 여부 확인 중 - 마켓인"
        row = {
            "title_original": title, "title_ko": title, "description": title,
            "body_verified": False, "tags": ["확전"],
            "published": "Sat, 26 Dec 2026 23:06:45 GMT",
            "source": "마켓인", "link": "https://example.org/headline",
        }
        now = dt.datetime(2026, 12, 27, 8, 37, tzinfo=clean.watch.KST)
        report = clean.build_clean_alert([row], [], now)
        self.assertIn("<b>1. 이스라엘·헤즈볼라</b>", report)
        self.assertNotIn("레바논", report)
        self.assertIn("사망 여부 확인 중", report)

    def test_unverified_description_does_not_add_location(self):
        row = {"title_original": "이스라엘 관련 보도", "description": "레바논 언급", "body_verified": False}
        self.assertEqual(clean.clean_topic_label(row), "이스라엘")

    def test_single_actor_and_verified_location(self):
        self.assertEqual(clean.clean_topic_label({"title_original": "헤즈볼라 관련 보도"}), "헤즈볼라")
        row = {"title_original": "이스라엘·레바논 관련 보도", "body_verified": True}
        self.assertEqual(clean.clean_topic_label(row), "이스라엘·레바논")


if __name__ == "__main__":
    unittest.main()
