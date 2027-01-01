"""Verified body review is not a completed airstrike."""
import copy
import unittest

import war_peace_reconstruction_watch_two_color as presentation


class Run1177ReviewStageTests(unittest.TestCase):
    def setUp(self):
        title = '미국과 이란 문제 논의, 안보회의 예정'
        self.row = {
            'title_original': title,
            'description': '정부가 공습 재개를 저울질하고 있는 것으로 알려진 가운데 회의가 열릴 예정이다.',
            'body_verified': True,
            'source_metadata': {'title': title, 'publication_status': 'verified'},
            'tags': ['공격·타격 관련'],
        }
        self.block = ['원제목', '보도 01-02 05:18 KST · 공격·타격 관련 · 원문']

    def test_verified_review_is_qualified_without_changing_title(self):
        block = presentation._qualify_airstrike_review_context(self.row, self.block)
        self.assertEqual(self.row['tags'], ['공습 재개 검토 보도'])
        self.assertEqual(block[0], self.block[0])
        self.assertIn('공습 재개 검토 보도', block[1])

    def test_unverified_denied_and_completed_actions_are_unchanged(self):
        changes = [
            {'body_verified': False},
            {'source_metadata': {'title': '다른 제목', 'publication_status': 'verified'}},
            {'description': '공습 재개를 저울질하고 있는 것으로 알려진 것은 사실이 아니다.'},
            {'description': '공습 재개를 저울질하고 있는 것으로 알려진 뒤 공습을 감행했다.'},
            {'title_original': '공습 재개를 발표했다'},
        ]
        for change in changes:
            with self.subTest(change=change):
                row = copy.deepcopy(self.row)
                row.update(change)
                self.assertEqual(presentation._qualify_airstrike_review_context(row, self.block), self.block)
                self.assertEqual(row['tags'], ['공격·타격 관련'])


if __name__ == '__main__':
    unittest.main()
