"""Offline regression for the service-cut and casualty headline in run 1144."""
import unittest
from unittest.mock import patch

import war_peace_reconstruction_watch_oct04_guard as guard


class Run1144ServiceCutsTests(unittest.TestCase):
    original = ("Russian attacks cut power, heating and water hours before New Year's "
                "ceasefire, as 8 killed, 56 injured across Ukraine")
    recorded = ("러시아의 공격으로 새해 휴전 몇 시간 전에 전력, 난방, 물 공급이 "
                "차단되어 우크라이나 전역에서 8명이 사망하고 56명이 부상당했습니다.")

    def test_recorded_headline_keeps_claims_separate(self):
        with patch.object(guard, '_orig_translate_ko', return_value=self.recorded) as translate:
            result = guard.translate_ko(self.original)
        translate.assert_not_called()
        self.assertEqual(result, '러시아 공격으로 전력·난방·수도 공급 차단… '
                         '우크라이나 전역에서 8명 사망·56명 부상, 새해 휴전 몇 시간 전')
        self.assertNotIn('차단되어', result)

    def test_other_headlines_still_use_the_normal_translator(self):
        for title in (self.original.replace('cut power', 'could cut power'),
                      self.original.replace('56 injured', 'casualties unconfirmed')):
            with patch.object(guard, '_orig_translate_ko', return_value='기존 번역') as translate:
                self.assertEqual(guard.translate_ko(title), '기존 번역')
                translate.assert_called_once_with(title)


if __name__ == '__main__':
    unittest.main()
