"""Focused checks for a unilateral signal and a speculative summit headline."""
import unittest

import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_two_color as presentation


class NorthKoreaSummitOutlookTests(unittest.TestCase):
    title = '김정은, 트럼프에 손짓하며 美에 공 넘겨…북미 정상회담 가능할까'

    def row(self, title=None):
        title = title or self.title
        return {
            'id': 'summit-outlook',
            'title_original': title + ' - 연합뉴스',
            'title_ko': title + ' - 연합뉴스',
            'source': '연합뉴스',
            'source_metadata': {'title': title + ' | 연합뉴스', 'publication_status': 'verified'},
            'link': 'https://example.org/outlook',
            'body_verified': True,
            'tags': ['외교 접촉 보도'],
            'classification_color': 'yellow',
            'non_military_kind': 'diplomatic_contact',
            'rendered': True,
        }

    def test_question_and_unilateral_signal_are_reference(self):
        row = self.row()
        self.assertTrue(presentation._verified_north_korea_summit_outlook(row))
        self.assertIsNone(presentation.direction(stage, row))
        body = ('<b>핵심 변화</b>\n🟢 [신규] <b>1. 미국·북한 · 외교 접촉 보도</b>\n'
                + self.title + '\n보도 11:13 KST · 외교 접촉 보도 · '
                '<a href="https://example.org/outlook">원문</a>\n<b>투자 판정</b>')
        shown, evidence = presentation.project(stage, body, {'articles': [row]}, {}, {})
        self.assertIn('참고 1. 북미 정상회담 전망·성사 미확인', shown)
        self.assertIn('회담 전망·성사 미확인', shown)
        self.assertIsNone(evidence['articles'][0]['classification_color'])
        self.assertEqual(evidence['articles'][0]['display_section'], 'context_reference')

    def test_confirmed_contact_or_agreed_meeting_is_not_this_case(self):
        for title in ('북미 정상회담 개최 합의', '김정은, 트럼프와 통화…북미 정상회담 가능할까',
                      '김정은, 북미 정상회담 제안…북미 정상회담 가능할까'):
            with self.subTest(title=title):
                self.assertFalse(presentation._verified_north_korea_summit_outlook(self.row(title)))

    def test_unverified_or_mismatched_source_does_not_trigger(self):
        row = self.row()
        row['body_verified'] = False
        self.assertFalse(presentation._verified_north_korea_summit_outlook(row))
        row = self.row()
        row['source_metadata']['title'] = '다른 기사 | 연합뉴스'
        self.assertFalse(presentation._verified_north_korea_summit_outlook(row))


if __name__ == '__main__':
    unittest.main()
