"""Regression for a non-peace EU accession article included as a green war signal in run 1037."""
import copy
import datetime as dt
import unittest

import war_peace_reconstruction_watch_relevance_guard as relevance


RUN_1037_ARTICLE = {
    "id": "176472cbe9520634cdf6",
    "title_original": (
        "Volodymyr Zelenskyy and Emmanuel Macron Discussed the Outcomes of the G20 Summit "
        "and the Opening of Negotiating Clusters for EU Accession"
    ),
    "title_ko": "볼로디미르 젤렌스키 대통령과 에마뉘엘 마크롱 대통령, G20 정상회의 결과 및 EU 가입 협상 클러스터 개설 논의",
    "description": (
        "The Ukrainian leader thanked the President of France for all the assistance for Ukraine, "
        "his leadership, strong words of support, and all the aid packages."
    ),
    "source": "President of Ukraine",
    "link": "https://www.president.gov.ua/en/news/volodimir-zelenskij-obgovoriv-z-emmanyuelem-makronom-pidsumk-107849",
    "article_text": "",
    "body_verified": False,
    "tags": ["협상 추진·논의"],
    "classification_color": "green",
    "semantic_classification_color": "yellow",
}


class Run1037ScopeChecks(unittest.TestCase):
    def test_exact_run_1037_eu_accession_discussion_is_not_a_war_peace_signal(self):
        row = copy.deepcopy(RUN_1037_ARTICLE)
        now = dt.datetime(2026, 12, 17, 3, 17, tzinfo=dt.timezone.utc)

        self.assertFalse(relevance.is_relevant(row))
        score, tags = relevance.score_item(row, now)
        self.assertEqual(score, -1000)
        self.assertEqual(tags, [])
        self.assertTrue(row["relevance_rejected"])
        self.assertEqual(
            row["relevance_rejection_reason"],
            "eu_accession_without_war_or_peace_action",
        )

    def test_eu_accession_context_remains_relevant_with_explicit_war_or_peace_action(self):
        peace = copy.deepcopy(RUN_1037_ARTICLE)
        peace["title_original"] += " alongside Ukraine-Russia ceasefire talks"
        self.assertTrue(relevance.is_relevant(peace))

        attack = copy.deepcopy(RUN_1037_ARTICLE)
        attack["title_original"] += " after a Russian missile attack"
        self.assertTrue(relevance.is_relevant(attack))


if __name__ == "__main__":
    unittest.main()
