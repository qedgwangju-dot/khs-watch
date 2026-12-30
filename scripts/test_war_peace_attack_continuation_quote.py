"""Focused tests for a verified attack-continuation quote in a mixed headline."""
import unittest

import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_two_color as presentation


class AttackContinuationQuoteTests(unittest.TestCase):
    title = ('트럼프, 쿠바 공격 "매우 성공적, 계속할 것…국무장관, '
             '쿠바와 매일 매시간 대화"[美 쿠바 공습]')

    def row(self, title=None, verified=True, metadata_title=None):
        title = title or self.title
        return {
            'id': 'attack-continuation',
            'title_original': title,
            'title_ko': title,
            'source': '파이낸셜뉴스',
            'description': '쿠바를 향한 압박과 필요하다면 군사 행동도 멈추지 않겠다는 뜻으로 풀이된다.',
            'source_metadata': {
                'title': metadata_title or title + ' | 파이낸셜뉴스',
                'publication_status': 'verified',
            },
            'link': 'https://example.org/article',
            'body_verified': verified,
            'tags': ['외교 접촉 보도'],
            'classification_color': 'yellow',
            'non_military_kind': 'diplomatic_contact',
            'rendered': True,
        }

    def test_verified_quote_takes_precedence_over_later_dialogue(self):
        row = self.row()
        self.assertTrue(presentation._verified_attack_continuation_statement(row))
        self.assertEqual(presentation.direction(stage, row), 'red')
        body = ('<b>핵심 변화</b>\n🟢 [신규] <b>1. 미국·쿠바 · 공습 관련 보도</b>\n'
                + self.title + '\n보도 11:00 KST · 외교 접촉 보도 · '
                '<a href="https://example.org/article">원문</a>\n<b>투자 판정</b>')
        shown, evidence = presentation.project(stage, body, {'articles': [row]}, {}, {})
        self.assertIn('🔴 [신규] <b>1. 미국·쿠바 · 압박 지속 해석</b>', shown)
        self.assertIn(' · 압박 지속 해석 · ', shown)
        self.assertIn(self.title, shown)
        self.assertEqual(evidence['articles'][0]['classification_color'], 'red')

    def test_talks_continuation_and_denials_do_not_trigger(self):
        for title in (
            '미국, 쿠바 공격 이후 "대화를 계속할 것"',
            '미국, 쿠바 공격 "매우 성공적, 계속할 것" 발언 부인',
            '미국, 쿠바 공격 "매우 성공적, 계속할 것" 보도는 오보',
            '미국, 쿠바 공격 중단하고 대화 계속할 것',
        ):
            with self.subTest(title=title):
                self.assertFalse(presentation._verified_attack_continuation_statement(self.row(title)))

    def test_unverified_or_mismatched_publisher_title_does_not_trigger(self):
        self.assertFalse(presentation._verified_attack_continuation_statement(self.row(verified=False)))
        self.assertFalse(presentation._verified_attack_continuation_statement(
            self.row(metadata_title='다른 기사 | 파이낸셜뉴스')))
        row = self.row()
        row['description'] = '국무장관은 대화를 계속한다고 밝혔다.'
        self.assertFalse(presentation._verified_attack_continuation_statement(row))


if __name__ == '__main__':
    unittest.main()
