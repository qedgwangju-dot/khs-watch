"""Source relations and unconfirmed sounds in the run 1180 presentation."""
import unittest

import war_peace_reconstruction_watch_newideas as ideas
import war_peace_reconstruction_watch_two_color as presentation
import war_peace_reconstruction_watch_integrity as stage


class Run1180SourceFaithfulTests(unittest.TestCase):
    def test_energy_target_does_not_create_a_negotiation_agenda(self):
        title = '미·이스라엘, 이란 공습…최고지도자 하메네이도 표적'
        row = {
            'title_original': title, 'title_ko': title,
            'description': '군사작전이 이란의 핵·에너지 시설 공격에 국한되지 않는 것으로 보인다.',
            'signals_ko': ['후속 협상 실무 의제에 에너지 인프라 포함'],
            'forced_tags': ['종전·협상', '협상내용', '휴전·평화'],
            'tags': ['협상내용', '확전'],
        }
        self.assertEqual(ideas._agenda_topics(row), [])
        self.assertFalse(any(s.startswith('후속 협상 실무 의제에 ') for s in ideas._newidea_signals(row)[0]))
        block = ['표제', row['signals_ko'][0], '원문 링크']
        self.assertEqual(presentation._remove_unsupported_agenda(row, block)[1], title)
        self.assertEqual(row['signals_ko'], [])
        self.assertNotIn('협상내용', row['tags'])
        self.assertEqual(row['forced_tags'], [])

    def test_only_explicitly_linked_topics_are_retained(self):
        cases = [
            ('평화협상에서 에너지 시설을 의제로 논의했다.', ['에너지 인프라']),
            ('Peace talks included grain shipments and energy infrastructure.',
             ['곡물 수송', '에너지 인프라']),
            ('에너지 시설 피해가 보고됐다. 양측은 협상을 재개했다.', []),
            ('에너지 시설은 협상 의제에 포함되지 않았다.', []),
            ('Energy infrastructure was not included in peace talks.', []),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(ideas._agenda_topics({'description': text}), expected)

    def test_sound_and_concern_are_reference_but_separate_attack_stays_red(self):
        row = {
            'title_original': '[속보] ″두바이서 폭발음 들려″...전쟁 확산 우려',
            'non_military_kind': 'unconfirmed_explosion', 'body_verified': True,
            'classification_color': 'red', 'tags': ['폭발음 보도·공격 원인 미확인'],
        }
        self.assertTrue(presentation._unconfirmed_explosion_only(row))
        self.assertIsNone(presentation.direction(stage, row))
        row['title_original'] = '美·이스라엘 공격에 이란도 맞대응…이스라엘에 미사일, 두바이서 폭발음'
        self.assertFalse(presentation._unconfirmed_explosion_only(row))
        self.assertEqual(presentation.direction(stage, row), 'red')


if __name__ == '__main__':
    unittest.main()
