"""Offline regression for the saved run 1154 ceasefire headline."""
import copy
import unittest
import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_two_color as presentation


class PrisonerSwapCeasefireTests(unittest.TestCase):
    title = 'Russia-Ukraine brief ceasefire takes effect after prisoner swap'

    def row(self):
        return dict(id='36dbe757404bbf4dbded', title_original=self.title,
                    title_ko='러시아-우크라이나 휴전', description=self.title,
                    source='Al Jazeera', body_verified=True, body_checked=True,
                    source_metadata={'title': self.title, 'publication_status': 'unavailable',
                                     'published_at_kst': None},
                    published='Thu, 31 Dec 2026 02:25:41 +0000',
                    link='https://example.org/ceasefire', rendered=True,
                    classification_color='', tags=['종전·협상'])

    def test_report_keeps_stage_sequence_and_rss_time(self):
        row = self.row()
        before = copy.deepcopy(row)
        card = ('<b>핵심 변화</b>\n[신규] <b>1. 우크라이나·러시아</b>\n'
                + row['title_ko'] + '\nRSS 보도 12-31 11:25 KST · 종전·협상 · '
                '<a href="https://example.org/ceasefire">원문</a>\n<b>투자 판정</b>')
        shown, receipt = presentation.project(stage, card, {'articles': [row]}, {}, {})
        self.assertEqual(row, before)
        self.assertIn('🟢 [신규]', shown)
        self.assertIn('포로 교환 뒤 단기 휴전 발효 보도', shown)
        self.assertIn('RSS 보도 12-31 11:25 KST', shown)
        self.assertEqual(receipt['articles'][0]['display_section'], 'core')
        self.assertEqual(receipt['articles'][0]['source_metadata']['publication_status'], 'unavailable')

    def test_unverified_or_conditional_headline_is_not_promoted(self):
        row = self.row()
        self.assertFalse(presentation._verified_prisoner_swap_ceasefire_report(dict(row, body_verified=False)))
        self.assertFalse(presentation._verified_prisoner_swap_ceasefire_report(
            dict(row, source_metadata={'title': 'Other headline', 'publication_status': 'verified'})))
        for title in (self.title.replace('takes effect', 'may take effect'),
                      self.title.replace('takes effect', 'does not take effect'),
                      self.title.replace('after', 'before')):
            changed = dict(row, title_original=title,
                           source_metadata={'title': title, 'publication_status': 'unavailable'})
            self.assertFalse(presentation._verified_prisoner_swap_ceasefire_report(changed))


class AirstrikeDiscussionTests(unittest.TestCase):
    title = '美 수뇌부 이란 공습 재개 논의…트럼프 결정만 남았나 - 머니투데이'

    def row(self):
        return dict(id='5351016f82c5cf058fe6', title_original=self.title, title_ko=self.title,
                    description=self.title, source='머니투데이', body_verified=True,
                    source_metadata={'title': self.title, 'publication_status': 'verified'},
                    link='https://example.org/discussion', rendered=True,
                    classification_color='yellow', tags=['공습 재개 논의·이견'])

    def test_discussion_does_not_invent_disagreement(self):
        row = self.row()
        card = ('<b>핵심 변화</b>\n🟡 [신규] <b>1. 미국·이란 · 공습 재개 논의·이견</b>\n'
                + self.title + '\n보도 11:23 KST · 공습 재개 논의·이견 · '
                '<a href="https://example.org/discussion">원문</a>\n<b>투자 판정</b>')
        shown, receipt = presentation.project(stage, card, {'articles': [row]}, {}, {})
        self.assertIn('미국·이란 · 공습 재개 논의 보도', shown)
        self.assertNotIn('공습 재개 논의·이견', shown)
        self.assertEqual(receipt['articles'][0]['tags'], ['공습 재개 논의 보도'])

    def test_explicit_disagreement_or_unverified_source_is_untouched(self):
        row = self.row()
        self.assertFalse(presentation._verified_airstrike_resumption_discussion(dict(row, body_verified=False)))
        for title in (self.title + '…참모 이견', self.title.replace('논의', '논의 부인')):
            changed = dict(row, title_original=title,
                           source_metadata={'title': title, 'publication_status': 'verified'})
            self.assertFalse(presentation._verified_airstrike_resumption_discussion(changed))


if __name__ == '__main__':
    unittest.main(verbosity=2)
