"""Saved-headline presentation regression for run 1151. No network or sends."""
import copy
import unittest

import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_two_color as presentation


class CivilianHarmBeforeCeasefireTests(unittest.TestCase):
    title = ("Russian drone attack critically injures 12-day-old baby in Kherson "
             "hours before New Year's ceasefire")

    def row(self):
        return dict(id='13ddc942ed1b127b802c', title_original=self.title,
                    title_ko='새해 휴전 몇 시간 전, 러시아 드론 공격으로 헤르손에서 12일 된 아기가 중상을 입었습니다.',
                    description='The newborn suffered a blast injury and an open traumatic brain injury, according to the local governor.',
                    source='The Kyiv Independent', body_verified=True, body_checked=True,
                    source_metadata={'title': self.title, 'publication_status': 'verified'},
                    link='https://example.org/kherson', rendered=True,
                    classification_color='red', tags=['종전·협상', '확전'])

    def test_stale_energy_heading_is_replaced(self):
        row = self.row()
        before = copy.deepcopy(row)
        card = ('<b>핵심 변화</b>\n🔴 [신규] <b>1. 우크라이나·러시아 · 에너지 휴전·제재</b>\n'
                + row['title_ko'] + '\n보도 05:05 KST · 종전·협상 · 확전 · '
                '<a href="https://example.org/kherson">원문</a>\n<b>투자 판정</b>')
        shown, receipt = presentation.project(stage, card, {'articles': [row]}, {}, {})
        self.assertEqual(row, before)
        self.assertIn('러시아 · 드론 공격·민간 피해 보도', shown)
        self.assertIn('휴전 전 시점', shown)
        self.assertNotIn('에너지 휴전·제재', shown)
        self.assertIn(row['title_ko'], shown)
        self.assertEqual(receipt['articles'][0]['classification_color'], 'red')
        self.assertEqual(receipt['articles'][0]['display_section'], 'core')

    def test_requires_verified_matching_title_and_before_timing(self):
        row = self.row()
        self.assertTrue(presentation._verified_pre_ceasefire_civilian_drone_harm(row))
        for changes in ({'body_verified': False},
                        {'source_metadata': {'title': 'Another title', 'publication_status': 'verified'}}):
            self.assertFalse(presentation._verified_pre_ceasefire_civilian_drone_harm(dict(row, **changes)))
        for title in (self.title.replace('before', 'after'), self.title.replace('injures', 'may injure')):
            changed = dict(row, title_original=title,
                           source_metadata={'title': title, 'publication_status': 'verified'})
            self.assertFalse(presentation._verified_pre_ceasefire_civilian_drone_harm(changed))


if __name__ == '__main__':
    unittest.main(verbosity=2)
