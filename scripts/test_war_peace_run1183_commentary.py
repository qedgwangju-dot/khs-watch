import unittest
import war_peace_reconstruction_watch_two_color as presenter
import war_peace_reconstruction_watch_integrity as stage


class CommentaryTests(unittest.TestCase):
    def test_title_only_criticism_and_end_war_appeal(self):
        row = dict(title_original="Abdul El-Sayed criticises Trump Iran strikes, calls to end war",
                   title_ko="압둘 엘사예드, 트럼프의 이란 공습을 비판하며 전쟁 종식을 촉구",
                   body_verified=False, tags=["종전·협상", "확전"], classification_color="red")
        self.assertTrue(presenter._title_only_antiwar_commentary(row))
        self.assertIsNone(presenter.direction(stage, row))

    def test_independent_strike_and_verified_body_are_preserved(self):
        row = dict(title_original="US launched strikes; senator criticises strikes, calls to end war",
                   body_verified=False, tags=["확전"], classification_color="red")
        self.assertFalse(presenter._title_only_antiwar_commentary(row))
        row["title_original"] = "Senator criticises Trump Iran strikes, calls to end war"
        row["body_verified"] = True
        self.assertFalse(presenter._title_only_antiwar_commentary(row))


if __name__ == '__main__':
    unittest.main()
