"""Offline stage/target regressions from actual war run 1089 source records.

Run 51691319713, artifact 17811920631, Telegram message 595.
Original semantic evidence SHA-256:
42e1198863afd1e11b2b592a6b884f8347f8c42f3207605d9d2014a39090122d.
Only the two relevant source records are retained; body hashes are not bodies.
"""
import copy
import datetime as dt
import hashlib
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


HOLDING = {
    'id': '15e7f3183ac8cdce323d',
    'title_original': "우크라·러시아 '성탄절 48시간 휴전' 대체로 유지",
    'title_ko': "우크라·러시아 '성탄절 48시간 휴전' 대체로 유지",
    'description': '[파이낸셜뉴스] 우크라이나와 러시아 정상이 일부 위반 보고에도 불구하고 현재 진행 중인 48시간 성탄절 휴전이 대체로 유지되고 있다고 밝혔다. 키이우와 주요 유럽 동맹국들은 연휴 기간 전반으로 휴전을 확대하자고 촉구했지만, 크렘린궁은 연장 논의에 선을 그었다. 24일(현지시간) BBC방송 보도에 따르면 볼로디미르 젤렌스키 우크라이나 대통령은 대규모 공습은 없었고 전선도 대체로 차분했으나, 소형 드론 공격과 포격·총격으로 "사상자가 발생했다"고 전했다. 블라디미르 푸틴 러시아 대통령 역시 "몇몇 사소한 위반이 있었지만 중대한 결과로 이어질 수준은 아니다"라고 말했다. 이번 휴전은 12월 25일 성탄절, 신년 전야·신년, 1월 7일 정교회 성탄절에 맞춰 미국 중재로 이달 초 합의된 세 차례 단기 휴전 가운데',
    'source': '파이낸셜뉴스',
    'link': 'https://www.fnnews.com/news/202612250849213993',
    'resolved_url': 'https://www.fnnews.com/news/202612250849213993',
    'published': 'Fri, 25 Dec 2026 08:54:39 +0900',
    'source_metadata': {
        'title': "우크라·러시아 '성탄절 48시간 휴전' 대체로 유지",
        'publication_status': 'verified',
        'published_at_kst': '2026-12-25T08:54:39+09:00',
        'publication_candidates': [
            {'field': 'article:published_time', 'at_kst': '2026-12-25T08:54:39+09:00'},
            {'field': 'dd:published_time', 'at_kst': '2026-12-25T08:54:39+09:00'},
            {'field': 'jsonld:datePublished', 'at_kst': '2026-12-25T08:54:39+09:00'},
            {'field': 'visible:입력', 'at_kst': '2026-12-25T08:54:00+09:00'},
        ],
    },
    'score': 14, 'tags': ['종전·협상', '확전'],
    'body_checked': True, 'body_verified': True, 'rendered': True,
    'article_text_sha256': 'c3de8c566137c62d0493514ba467c7c0acf0cd7f40e7da0625094f3843362b49',
}
CUBA = {
    'id': 'e36ab17b3bbca6b93f2f',
    'title_original': '베네수, 이란 다음은 쿠바?…트럼프 “수 주 내 결단” 공습 저울질 - 중앙일보',
    'title_ko': '베네수, 이란 다음은 쿠바?…트럼프 “수 주 내 결단” 공습 저울질 - 중앙일보',
    'description': '베네수, 이란 다음은 쿠바?…트럼프 “수 주 내 결단” 공습 저울질 중앙일보',
    'source': '중앙일보', 'source_url': 'https://www.joongang.co.kr',
    'link': 'https://news.google.com/rss/articles/CBMiVkFVX3lxTE0yMk4tOHNzcThkZ2pacEVsQ3dsZzBGS1ZScDBGQjVwcEdibXhFNmkyRGM1NDlsUnJmanZwLVNQNWtsMlBRaXRoWWlBSDdfUjY3d0t2aTBn?oc=5',
    'published': 'Thu, 24 Dec 2026 23:24:17 GMT',
    'score': 10, 'tags': ['확전'], 'body_checked': True, 'body_verified': False,
    'rendered': True,
    'article_text_sha256': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
}
QUERIED = dt.datetime.fromisoformat('2026-12-25T09:12:23.062010+09:00')


class VerifiedHeadlineStageTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        for key, filename in {'OUT': '.', 'STATE': 'state.json', 'ALERT': 'alert.txt',
                              'AUDIT': 'evidence.json', 'PENDING': 'pending.json'}.items():
            self.stack.enter_context(patch.object(stage.watch, key, folder / filename))
        self.stack.enter_context(patch('urllib.request.urlopen', side_effect=AssertionError('network/send forbidden')))
        self.stack.enter_context(patch.object(stage.body_parallel, '_safe_enrich'))
        stage.watch.STATE.write_text('{"seen": ["already-confirmed-source"]}', encoding='utf-8')
        self.state_before = stage.watch.STATE.read_bytes()

    def render(self):
        rows = copy.deepcopy([HOLDING, CUBA])
        text = stage.build_alert(rows, [], QUERIED)
        receipt = evidence.alert_receipt(rows, [], QUERIED, text)
        originals = {row['id']: row for row in [HOLDING, CUBA]}
        for row in receipt['articles']:
            row['article_text_sha256'] = originals[row['id']]['article_text_sha256']
        stage.watch.ALERT.write_text(text, encoding='utf-8')
        stage.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
        stage.watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
        return rows, text, receipt

    def test_real_sources_keep_primary_event_risk_and_target(self):
        self.render()
        pending_before = stage.watch.PENDING.read_bytes()
        presenter = presentation.Presenter(stage)
        presenter.verify_alert()
        text_before = stage.watch.ALERT.read_bytes()
        evidence_before = stage.watch.AUDIT.read_bytes()
        presenter.verify_alert()
        self.assertEqual(stage.watch.ALERT.read_bytes(), text_before)
        self.assertEqual(stage.watch.AUDIT.read_bytes(), evidence_before)
        shown = text_before.decode('utf-8')
        projected = json.loads(evidence_before)['articles']
        rows = {row['id']: row for row in projected}
        self.assertEqual(rows[HOLDING['id']]['classification_color'], 'green')
        self.assertEqual(rows[HOLDING['id']]['tags'], ['휴전 유지 보도', '일부 위반·사상자 보고'])
        self.assertIn('우크라이나·러시아 · 휴전 대체로 유지 보도', shown)
        self.assertIn('일부 위반·사상자 보고', shown)
        self.assertIn('미국·쿠바 · 공습 검토·결정 대기', shown)
        self.assertEqual(rows[CUBA['id']]['classification_color'], 'red')
        self.assertIn('제목 기준·본문 미확인', shown)
        for original in (HOLDING, CUBA):
            self.assertIn(html.escape(original['title_original']), shown)
            self.assertEqual(rows[original['id']]['article_text_sha256'], original['article_text_sha256'])
            self.assertEqual(rows[original['id']]['link'], original['link'])
        self.assertEqual(stage.watch.STATE.read_bytes(), self.state_before)
        self.assertEqual(stage.watch.PENDING.read_bytes(), pending_before)

    def test_holding_does_not_cover_forecast_denial_failure_or_new_attack(self):
        for suffix in (' 전망', ' 부인', ' 실패', '…새 공습 발생'):
            with self.subTest(suffix=suffix):
                row = copy.deepcopy(HOLDING)
                row['title_original'] += suffix
                row['source_metadata']['title'] = row['title_original']
                self.assertFalse(stage._verified_ceasefire_holding(row))

    def test_holding_requires_verification_and_contemporaneous_risk_evidence(self):
        for changes in ({'body_verified': False}, {'source_metadata': {}},
                        {'source_metadata': dict(HOLDING['source_metadata'], publication_status='conflict')},
                        {'description': '휴전 전 공습으로 사상자가 발생했다.'}):
            with self.subTest(changes=changes):
                self.assertFalse(stage._verified_ceasefire_holding(dict(copy.deepcopy(HOLDING), **changes)))

    def test_cuba_relation_does_not_override_reverse_or_denied_or_executed_actions(self):
        for title in ('쿠바 다음은 이란?…트럼프 “수 주 내 결단” 공습 저울질 - 중앙일보',
                      CUBA['title_original'].replace('공습 저울질', '공습 저울질 부인'),
                      CUBA['title_original'].replace('공습 저울질', '공습 개시')):
            with self.subTest(title=title):
                self.assertFalse(stage._cuba_attack_review_headline(dict(CUBA, title_original=title)))

    def test_missing_visible_violation_qualifier_fails_even_with_updated_payload_hash(self):
        _, text, receipt = self.render()
        altered = text.replace(' · 일부 위반·사상자 보고', '')
        self.assertNotEqual(altered, text)
        receipt['alert_sha256'] = hashlib.sha256(altered.strip().encode('utf-8')).hexdigest()
        stage.watch.ALERT.write_text(altered, encoding='utf-8')
        stage.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError, 'ceasefire holding.*violation'):
            stage.verify_alert()

    def test_missing_violation_tag_fails(self):
        _, _, receipt = self.render()
        row = next(row for row in receipt['articles'] if row['id'] == HOLDING['id'])
        row['tags'] = ['휴전 유지 보도']
        stage.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError, 'ceasefire holding.*violation'):
            stage.verify_alert()


if __name__ == '__main__':
    unittest.main(verbosity=2)
