"""Regression for a truce discussion with fighting in the background."""
import unittest
from unittest.mock import patch

import war_peace_reconstruction_watch_integrity as integrity


class TruceDiscussionContextTests(unittest.TestCase):
    def row(self):
        return {
            'title_original': 'Trump and Putin discuss final steps of fragile holiday truce',
            'description': 'Both sides bombarded each other with missiles ahead of the next ceasefire.',
            'tags': ['종전·협상', '협상내용', '확전', '휴전·평화'],
        }

    def test_background_is_qualified_without_changing_diplomacy(self):
        row = self.row()
        with patch.object(integrity, 'final_color', return_value='green'):
            self.assertTrue(integrity._qualify_truce_discussion_tags(row))
        self.assertEqual(row['tags'], ['종전·협상', '협상내용', '교전 배경 언급', '휴전·평화'])

    def test_real_attack_denial_and_missing_context_are_untouched(self):
        for field, value in (
            ('title_original', 'Russia strikes Kyiv ahead of the ceasefire'),
            ('title_original', 'Trump and Putin did not discuss the truce'),
            ('title_original', 'Trump and Putin discuss truce after missile attacks'),
            ('description', 'The sides may attack if talks fail.'),
        ):
            row = self.row()
            row[field] = value
            before = list(row['tags'])
            with patch.object(integrity, 'final_color', return_value='green'):
                self.assertFalse(integrity._qualify_truce_discussion_tags(row))
            self.assertEqual(row['tags'], before)

    def test_non_green_stage_is_untouched(self):
        row = self.row()
        with patch.object(integrity, 'final_color', return_value='red'):
            self.assertFalse(integrity._qualify_truce_discussion_tags(row))
        self.assertIn('확전', row['tags'])


if __name__ == '__main__':
    unittest.main()
