"""Offline regression for the verified source retained in war run 1113.

Source: run 52170232237, artifact 18000865279, Telegram message 609.
The single source record below comes from the saved semantic snapshot whose
evidence SHA-256 is 27ecaf5dc58087adfcf4174516082d00d18f09046067d426c8b8095b213a6a6c.
No article body is reconstructed; its retained digest remains evidence only.
"""
import copy
import datetime as dt
import html
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import war_peace_reconstruction_watch_evidence as evidence
import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_two_color as presentation


OBSERVED = {
    'id': '412de26271ccc56afa15',
    'title_original': '이스라엘, 헤즈볼라 겨냥 이틀 연속 공격…레바논 정부도 반발 - 연합뉴스',
    'title_ko': '이스라엘, 헤즈볼라 겨냥 이틀 연속 공격…레바논 정부도 반발 - 연합뉴스',
    'description': '이스라엘, 헤즈볼라 겨냥 이틀 연속 공격…레바논 정부도 반발 연합뉴스',
    'source': '연합뉴스', 'source_url': 'https://www.yna.co.kr',
    'link': 'https://www.yna.co.kr/view/AKR20261228002700099',
    'resolved_url': 'https://www.yna.co.kr/view/AKR20261228002700099',
    'discovery_url': 'https://news.google.com/rss/articles/CBMiW0FVX3lxTE85TlRzQmhQLVdmVjJuSWhBRVlxanMyQVpRVzVyZlVxdHdUMFhtVWtPTjllZ1hwd08xTjloN2FfZHk4Tl9XZ0hWaHpzMXJMaWNvTF9yVEV3M2JMb3PSAWBBVV95cUxOSDFYVFBrRE5Bd1JITDY1T3VnWUppVGhLX1dOblVwZlMybTRPZGdUaE1MSGtTa2M0VXhISTlFVG9yNk5JeG9LOVM2aDFpLThoeUVoZElQSHYtZmd1RjEzR1Y?oc=5',
    'published': 'Mon, 28 Dec 2026 04:26:10 +0900',
    'rss_published': 'Sun, 27 Dec 2026 19:26:10 GMT',
    'source_metadata': {
        'title': '이스라엘, 헤즈볼라 겨냥 이틀 연속 공격…레바논 정부도 반발 | 연합뉴스',
        'publication_status': 'verified',
        'published_at_kst': '2026-12-28T04:26:10+09:00',
        'publication_candidates': [
            {'field': 'article:published_time', 'at_kst': '2026-12-28T04:26:10+09:00'},
            {'field': 'jsonld:datePublished', 'at_kst': '2026-12-28T04:26:10+09:00'},
        ],
    },
    'score': 7, 'tags': [], 'body_checked': True, 'body_verified': True,
    'classification_color': 'red', 'publication_basis': 'publisher', 'rendered': True,
    'article_text_sha256': '51194d74d843fa7d57f9c94024c26b0106c256754799c8f0860fa7f8b779b5ec',
}
QUERIED = dt.datetime.fromisoformat('2026-12-28T06:01:41.758989+09:00')


class ContinuingAttackTests(unittest.TestCase):
    def source(self, title=None):
        row = copy.deepcopy(OBSERVED)
        if title is not None:
            row.update(title_original=title, title_ko=title, description=title)
            row['source_metadata']['title'] = title
        return row

    def test_observed_source_retains_attack_direction_without_body_bytes(self):
        row = self.source()
        before = copy.deepcopy(row)
        self.assertNotIn('article_text', row)
        self.assertEqual(stage.final_color(row), 'red')
        self.assertEqual(presentation.direction(stage, row), 'red')
        self.assertEqual(row, before)

    def test_observed_source_through_production_presenter(self):
        row = self.source()
        with ExitStack() as stack:
            folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            for name, filename in {'OUT': '.', 'STATE': 'state.json', 'ALERT': 'alert.txt',
                                   'AUDIT': 'evidence.json', 'PENDING': 'pending.json'}.items():
                stack.enter_context(patch.object(stage.watch, name, folder / filename))
            stage.watch.STATE.write_text('{"seen": ["existing-delivered-source"]}', encoding='utf-8')
            state_before = stage.watch.STATE.read_bytes()
            stack.enter_context(patch('urllib.request.urlopen', side_effect=AssertionError('network/send forbidden')))
            stack.enter_context(patch.object(stage.body_parallel, '_safe_enrich'))
            semantic = stage.build_alert([row], [], QUERIED)
            receipt = evidence.alert_receipt([row], [], QUERIED, semantic)
            # Preserve the real source's retained body digest. No substitute
            # body is supplied to either rendering or verification.
            receipt['articles'][0]['article_text_sha256'] = OBSERVED['article_text_sha256']
            stage.watch.ALERT.write_text(semantic, encoding='utf-8')
            stage.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stage.watch.PENDING.write_text(json.dumps({'ids': [row['id']]}), encoding='utf-8')
            pending_before = stage.watch.PENDING.read_bytes()
            presenter = presentation.Presenter(stage)
            presenter.verify_alert()
            shown_before = stage.watch.ALERT.read_bytes()
            audit_before = stage.watch.AUDIT.read_bytes()
            presenter.verify_alert()
            self.assertEqual(stage.watch.ALERT.read_bytes(), shown_before)
            self.assertEqual(stage.watch.AUDIT.read_bytes(), audit_before)
            shown = shown_before.decode('utf-8')
            projected = json.loads(audit_before)['articles'][0]
            self.assertEqual((projected['classification_color'], projected['display_section']), ('red', 'core'))
            self.assertIn('🔴 [신규] <b>1. 이스라엘·레바논', shown)
            self.assertIn(html.escape(OBSERVED['title_original']), shown)
            self.assertIn(OBSERVED['link'], shown)
            self.assertNotIn('<b>참고 1.', shown)
            self.assertEqual(projected['id'], OBSERVED['id'])
            self.assertEqual(projected['article_text_sha256'], OBSERVED['article_text_sha256'])
            self.assertEqual(stage.watch.STATE.read_bytes(), state_before)
            self.assertEqual(stage.watch.PENDING.read_bytes(), pending_before)

    def test_stop_plan_possibility_and_denial_do_not_become_completed_attacks(self):
        cases = (
            ('이스라엘, 헤즈볼라 겨냥 이틀 연속 공격 중단', 'green'),
            ('이스라엘, 헤즈볼라 겨냥 이틀 연속 공격 계획', 'yellow'),
            ('이스라엘, 헤즈볼라 겨냥 이틀 연속 공격 가능성', 'yellow'),
            ('이스라엘, 헤즈볼라 겨냥 이틀 연속 공격 부인', ''),
            ('이스라엘, 헤즈볼라 겨냥 이틀 연속 공격하지 않았다', ''),
            ('이스라엘, 헤즈볼라 겨냥 이틀 연속 공격…연속 공격 보도는 사실무근', ''),
        )
        for title, existing_stage in cases:
            with self.subTest(title=title):
                row = self.source(title)
                self.assertFalse(stage._verified_continuing_attack(row))
                self.assertEqual(stage.final_color(row), existing_stage)

    def test_body_verification_and_matching_publisher_title_are_required(self):
        cases = ({'body_verified': False}, {'source_metadata': {}},
                 {'source_metadata': {'title': '이스라엘, 공격 계획 부인', 'publication_status': 'verified'}},
                 {'source_metadata': dict(OBSERVED['source_metadata'], publication_status='conflict')})
        for changes in cases:
            with self.subTest(changes=changes):
                row = dict(self.source(), **changes)
                self.assertFalse(stage._verified_continuing_attack(row))
                self.assertEqual(stage.final_color(row), '')
                self.assertIsNone(presentation.direction(stage, row))

    def test_actor_and_target_cannot_come_from_background(self):
        for title in ('레바논 정부, 이스라엘 공격 계획에 반발',
                      '이스라엘, 헤즈볼라 겨냥 이틀 연속 공격 가능성 검토',
                      '이스라엘, 헤즈볼라와 이틀 연속 협상',
                      '헤즈볼라, 이스라엘 겨냥 이틀 연속 공격'):
            with self.subTest(title=title):
                row = self.source(title)
                self.assertFalse(stage._verified_continuing_attack(row))

    def test_actual_attack_is_distinct_from_later_appeal_to_stop(self):
        title = '이스라엘, 헤즈볼라 겨냥 이틀 연속 공격…레바논은 공격 중단 촉구'
        row = self.source(title)
        self.assertEqual(stage.final_color(row), 'red')
        self.assertEqual(presentation.direction(stage, row), 'red')
        self.assertEqual(row['title_original'], title)


if __name__ == '__main__':
    unittest.main(verbosity=2)
