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


if __name__ == '__main__':
    unittest.main(verbosity=2)
