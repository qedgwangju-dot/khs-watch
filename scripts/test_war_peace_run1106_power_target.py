"""Offline actor/target checks for power infrastructure headlines."""
import datetime as dt
import html
import unittest
from unittest.mock import patch

import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_counterstrike as counter


class PowerTargetTests(unittest.TestCase):
    def render(self, title):
        now = dt.datetime(2026, 12, 27, 11, 52, tzinfo=stage.watch.KST)
        row = dict(title_original=title, title_ko=title, description=title,
                   body_verified=False, body_checked=True, source='example',
                   published='Sun, 27 Dec 2026 01:40:21 GMT',
                   link='https://example.org/power',
                   tags=['반대신호', '에너지위험', '확전'])
        row['signals_ko'], _ = counter._counter_signals(row)
        row['id'] = stage.watch.item_id(row)
        with patch.object(stage.watch, 'load_state', return_value={'seen': []}), \
                patch.object(stage.body_parallel, '_safe_enrich'):
            text = stage.build_alert([row], [], now)
        self.assertEqual(row['id'], stage.watch.item_id(row))
        self.assertNotIn('러시아 발전소·변전소·전력망 공격 신호', text)
        self.assertNotIn('우크라이나 에너지 인프라 공격 신호', text)
        self.assertIn(html.escape(' '.join(title.split())), text)
        self.assertIn('본문 미확인', text)
        return text

    def test_speaker_and_target_stay_together(self):
        text = self.render('젤렌스키 "러시아가 북한산 탄도미사일로 키이우 발전소 공격"… '
                           '"요격미사일 PAC-3·PAC-2 공급이 절대적 우선순위"')
        self.assertIn('전력시설 관련 보도', text)

    def test_other_direction_two_targets_and_denial(self):
        for title in ('우크라이나가 러시아 변전소 공격',
                      '러시아 발전소와 키이우 전력망 모두 피격 보도',
                      '러시아군, 키예프 발전소 공격설 부인',
                      '러시아가 키이우 발전소를 공격할 경우\n대응책 검토'):
            with self.subTest(title=title):
                self.render(title)

    def test_no_inference_from_background(self):
        title = '러시아 발전소 피격'
        self.assertFalse(stage._title_only_power_report(
            dict(title_original=title, description='키이우 발전소도 언급')))
        self.assertFalse(stage._title_only_power_report(
            dict(title_original='러시아가 키이우 발전소 공격', body_verified=True)))


if __name__ == '__main__':
    unittest.main()
