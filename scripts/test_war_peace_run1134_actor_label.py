"""Offline regression for the run 1134 Cuba diplomacy heading."""
import unittest

import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_two_color as presentation


class Run1134ActorLabelTests(unittest.TestCase):
    title = '푸틴, 쿠바 대통령에 "확고한 연대"…크렘린궁 "美 사전 통보 없었지만 대화는 지속" [美, 쿠바 공습]'

    def test_named_actors_and_diplomatic_stage(self):
        row = {
            'id': 'run1134-cuba-diplomacy',
            'title_original': self.title,
            'title_ko': self.title,
            'description': '푸틴 대통령은 쿠바 대통령과 통화했고 크렘린궁은 미국과의 대화 지속 입장을 밝혔다.',
            'link': 'https://example.org/cuba-diplomacy',
            'tags': ['외교 접촉 보도'],
            'body_checked': True,
            'body_verified': True,
            'classification_color': 'yellow',
            'non_military_kind': 'diplomatic_contact',
            'rendered': True,
        }
        text = ('<b>핵심 변화</b>\n🟡 [속보] <b>1. 이란 · 조건부 선제공격 경고</b>\n'
                + self.title + '\n보도 01:24 KST · 외교 접촉 보도 · '
                '<a href="https://example.org/cuba-diplomacy">원문</a>\n<b>투자 판정</b>')
        shown, receipt = presentation.project(stage, text, {'articles': [row]}, {}, {})
        self.assertIn('미국·러시아·쿠바 · 외교 접촉 보도', shown)
        self.assertIn('🟢 [속보]', shown)
        self.assertEqual(receipt['articles'][0]['classification_color'], 'green')
        self.assertNotIn('이란 · 조건부 선제공격 경고', shown)

    def test_no_russia_inferred_from_cuba_alone(self):
        self.assertEqual(presentation._cuba_headline_actors(
            {'title_original': '미국, 쿠바 관련 발표'}), '미국·쿠바')

    def test_english_named_actor_is_recognized(self):
        self.assertEqual(presentation._cuba_headline_actors(
            {'title_original': 'Putin speaks with Cuba president about US relations'}),
            '미국·러시아·쿠바')


if __name__ == '__main__':
    unittest.main()
