"""Directional presentation regressions; no collection, send, or real state writes."""
import copy
import base64
import datetime as dt
import hashlib
import html
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_evidence as evidence
import war_peace_reconstruction_watch_runtime as runtime
import war_peace_reconstruction_watch_two_color as presentation
import war_peace_reconstruction_watch_oct04_guard as quality_guard


class VerifiedLaunchTests(unittest.TestCase):
    original = 'Russia launches ballistic missiles at Kyiv shortly after Christmas ceasefire ends'

    def source(self, title):
        return dict(id='launch', title_original=title, description='', body_verified=True, body_checked=True,
                    title_ko='러시아, 크리스마스 휴전 종료 직후 키예프에서 탄도미사일 발사',
                    source_metadata={'title': title}, link='https://example.org/launch',
                    tags=['종전·협상', '확전'], rendered=True, classification_color='')

    def test_launch_target_and_ceasefire_sequence(self):
        row = self.source(self.original)
        text = ('<b>핵심 변화</b>\n[신규] <b>1. 우크라이나·러시아</b>\n'
                + row['title_ko'] + '\n보도 07:21 KST · 종전·협상 · 확전 · '
                '<a href="https://example.org/launch">원문</a>\n<b>투자 판정</b>')
        before = copy.deepcopy(row)
        shown, receipt = presentation.project(stage, text, {'articles': [row]}, {}, {})
        entry = receipt['articles'][0]
        self.assertEqual(before, row)
        self.assertEqual(entry['title_original'], self.original)
        self.assertEqual((entry['classification_color'], entry['display_section']), ('red', 'core'))
        self.assertIn('휴전 종료 직후 키이우를 향해 탄도미사일 발사', shown)
        self.assertIn(entry['title_ko'], shown)
        self.assertNotIn('키예프에서', shown)
        self.assertNotIn('시장 참고', shown)
        self.assertIn('미사일 발사 보도', shown)
        self.assertNotIn('종전·협상', shown)
        self.assertIn('07:21 KST', shown)
        self.assertIn(row['link'], shown)

    def test_domestic_reference_does_not_add_a_strait(self):
        title = '이란, 전쟁 중에도 내부단속 고삐…시위대 처형·대규모 감시망 - 연합뉴스'
        row = dict(self.source(title), title_ko=title, description=title, tags=[],
                   classification_color='red', link='https://example.org/iran')
        text = ('<b>핵심 변화</b>\n🔴 [신규] <b>1. 이란·호르무즈</b>\n'
                + title + '\n보도 06:47 KST · 전쟁 · <a href="https://example.org/iran">원문</a>'
                '\n<b>투자 판정</b>')
        shown, receipt = presentation.project(stage, text, {'articles': [row]}, {}, {})
        self.assertIn('참고 1. 이란</b>', shown)
        self.assertNotIn('호르무즈', shown)
        self.assertIn(title, shown)
        self.assertEqual(receipt['articles'][0]['display_section'], 'context_reference')
        self.assertIsNone(receipt['articles'][0]['classification_color'])

    def test_no_target_rewrite_without_corroborated_direction(self):
        for title in ('Russia launches ballistic missiles from Kyiv',
                      'Russia may launch ballistic missiles at Kyiv',
                      'Russia denies launching ballistic missiles at Kyiv',
                      'Ukraine launches ballistic missiles at Russia',
                      self.original + ', official denies report'):
            with self.subTest(title=title):
                self.assertIsNone(presentation._verified_kyiv_launch(self.source(title)))
        for override in ({'body_verified': False}, {'source_metadata': {}},
                         {'source_metadata': {'title': 'Russia launches missiles from Kyiv'}}):
            self.assertIsNone(presentation._verified_kyiv_launch(dict(self.source(self.original), **override)))


class TwoColorTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.folder = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.watch = stage.watch
        for name, filename in {'OUT': '.', 'STATE': 'state.json', 'ALERT': 'alert.txt',
                               'AUDIT': 'evidence.json', 'PENDING': 'pending.json'}.items():
            self.stack.enter_context(patch.object(self.watch, name, self.folder/filename))
        self.watch.STATE.write_text('{"seen": [], "source_aliases": {}}', encoding='utf-8')
        self.state_before = self.watch.STATE.read_bytes()
        self.stack.enter_context(patch('urllib.request.urlopen', side_effect=AssertionError('network/send forbidden')))
        self.stack.enter_context(patch.object(stage.body_parallel, '_safe_enrich'))
        self.presenter = presentation.Presenter(stage)
        self.fixture = json.loads((Path(__file__).parent/'test_fixtures/war_market_plan_39545657385.json').read_text(encoding='utf-8'))

    def prepare(self, indices=(0, 2, 3, 4)):
        rows = [copy.deepcopy(self.fixture['articles'][i]) for i in indices]
        at = dt.datetime.fromisoformat(self.fixture['provenance']['queried_at_kst'])
        markets = self.fixture['markets']
        statuses = self.fixture['market_source_status']
        with patch.object(self.watch, 'market_source_status', statuses, create=True):
            text = stage.build_alert(rows, markets, at)
        receipt = evidence.alert_receipt(rows, markets, at, text, statuses)
        if 'original_semantic_evidence' in self.fixture:
            # The production ZIP preserves body hashes, not the full bodies.
            # Retain those exact metadata references without inventing text.
            originals = {row['id']: row for row in self.fixture['articles']}
            for row in receipt['articles']:
                row['article_text_sha256'] = originals[row['id']]['article_text_sha256']
        ids = [row['id'] for row in receipt['articles'] if row.get('rendered')]
        self.watch.ALERT.write_text(text, encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids': ids}), encoding='utf-8')
        return text, receipt, ids

    def present(self, indices=(0, 2, 3, 4)):
        original = self.prepare(indices)
        self.presenter.verify_alert()
        return original, self.watch.ALERT.read_text(encoding='utf-8'), json.loads(self.watch.AUDIT.read_text(encoding='utf-8'))

    def test_run1093_civilian_references_are_not_market_or_escalation(self):
        fixture = json.loads((Path(__file__).parent/'test_fixtures/war_reference_heading_run1093.json').read_text(encoding='utf-8'))
        proof, snapshot = fixture['semantic_proof'], fixture['semantic_snapshot']
        alert = base64.b64decode(snapshot['alert_utf8_base64'])
        source = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(source).hexdigest(), proof['evidence_sha256'])
        shown, receipt = presentation.project(stage, alert.decode('utf-8'), json.loads(source), proof, snapshot)
        self.assertIn('<b>배경·참고 기사</b>', shown)
        self.assertNotIn('<b>시장 참고</b>', shown)
        self.assertIn('가자 지구의 미망인', shown)
        self.assertIn('가자지구 기독교인', shown)
        references = [r for r in receipt['articles'] if r.get('rendered') and not r.get('classification_color')]
        self.assertEqual(len(references), 2)
        self.assertTrue(all('확전' not in r.get('tags', []) for r in references))
        self.assertEqual([r['classification_color'] for r in receipt['articles'] if r.get('rendered')], ['red', None, None])

    def test_unverified_ceasefire_welcome_preserves_negation_and_market(self):
        row = {'title_original': 'Trump welcomes Russia-Ukraine Christmas ceasefire',
               'body_verified': False}
        self.assertTrue(presentation._unverified_ceasefire_welcome_reference(row))
        self.assertFalse(presentation._unverified_ceasefire_welcome_reference(
            dict(row, body_verified=True)))
        for title in ('Trump denies welcoming ceasefire',
                      'Oil prices rise on ceasefire hopes',
                      'Trump welcomes ceasefire but threatens attacks'):
            self.assertFalse(presentation._unverified_ceasefire_welcome_reference(
                dict(row, title_original=title)))

    def test_run1090_ceasefire_welcome_is_context_not_market(self):
        fixture = json.loads((Path(__file__).parent/'test_fixtures/war_ceasefire_welcome_run1090.json').read_text(encoding='utf-8'))
        proof, snapshot = fixture['semantic_proof'], fixture['semantic_snapshot']
        alert = base64.b64decode(snapshot['alert_utf8_base64'])
        source = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(source).hexdigest(), proof['evidence_sha256'])
        shown, receipt = presentation.project(stage, alert.decode('utf-8'), json.loads(source), proof, snapshot)
        row = next(r for r in receipt['articles'] if r.get('rendered'))
        self.assertIsNone(row['classification_color'])
        self.assertEqual(row['display_section'], 'context_reference')
        self.assertIn('휴전 환영 발언', shown)
        self.assertIn('본문 미확인', shown)
        self.assertNotIn('<b>시장 참고</b>', shown)
        (self.folder / presentation.STAGE_ALERT).write_bytes(alert)
        (self.folder / presentation.STAGE_EVIDENCE).write_bytes(source)
        self.watch.ALERT.write_text(shown, encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids': [r['id'] for r in receipt['articles'] if r.get('rendered')]}), encoding='utf-8')
        self.presenter.verify_alert()

    def test_reported_violation_requires_verified_kinetic_evidence(self):
        row = {'title_original': 'Officials report ceasefire violations',
               'description': 'The violations have caused casualties.',
               'body_verified': True}
        self.assertTrue(presentation._reported_ceasefire_violation_with_harm(row))
        for changes in (
            {'body_verified': False},
            {'description': 'The violations concern a disputed aid delivery schedule.'},
            {'description': 'No shelling was reported; the violations concern aid access.'},
            {'description': 'Shelling remains unconfirmed despite reports of violations.'},
            {'title_original': 'No ceasefire violations recorded'},
            {'title_original': 'Officials deny reported ceasefire violations'},
            {'title_original': 'Officials discuss a possible ceasefire'},
        ):
            self.assertFalse(presentation._reported_ceasefire_violation_with_harm(dict(row, **changes)))

    def test_run1083_reported_ceasefire_violations_remain_adverse(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures/war_ceasefire_violations_run1083.json').read_text(encoding='utf-8'))
        proof, snapshot = fixture['semantic_proof'], fixture['semantic_snapshot']
        alert = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence).hexdigest(), proof['evidence_sha256'])
        shown, receipt = presentation.project(stage, alert.decode('utf-8'), json.loads(evidence), proof, snapshot)
        rows = {row['id']: row for row in receipt['articles']}
        for item in ('e718bfede57702402619', 'db8bdaf6253eb5d5556b'):
            self.assertEqual(rows[item]['classification_color'], 'red')
            self.assertEqual(rows[item]['display_section'], 'core')
        self.assertIsNone(rows['8a35d1b7fd097359c58f']['classification_color'])
        self.assertEqual(rows['8a35d1b7fd097359c58f']['display_section'], 'context_reference')
        self.assertIn('휴전 감시 소통 채널 개설 보도', shown)
        monitor = rows['8a35d1b7fd097359c58f']
        self.assertFalse(presentation._ceasefire_monitoring_channel_reference(
            dict(monitor, description='The report also describes new artillery shelling.')))
        self.assertFalse(presentation._ceasefire_monitoring_channel_reference(
            dict(monitor, body_verified=False)))
        self.assertIn('휴전 위반 보도', shown)
        self.assertNotIn('참고 2. 우크라이나·러시아', shown)
        # Verify the projected result through the production integrity gate
        # using the exact saved stage bytes, without network or delivery.
        (self.folder / presentation.STAGE_ALERT).write_bytes(alert)
        (self.folder / presentation.STAGE_EVIDENCE).write_bytes(evidence)
        self.watch.ALERT.write_text(shown, encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids': [
            row['id'] for row in receipt['articles'] if row.get('rendered')
        ]}), encoding='utf-8')
        self.presenter.verify_alert()

    def test_actual_999_civilian_livelihood_is_not_diplomatic_progress(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures/war_civilian_livelihood_run999.json').read_text(encoding='utf-8'))
        proof, snapshot = fixture['semantic_proof'], fixture['semantic_snapshot']
        semantic_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(semantic_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])
        semantic_evidence = json.loads(evidence_bytes)
        shown, projected = presentation.project(stage, semantic_bytes.decode('utf-8'), semantic_evidence, proof, snapshot)
        articles = {row['id']: row for row in projected['articles']}
        livelihood = articles['7d8da1dbc7030d1a5751']
        self.assertIsNone(livelihood['classification_color'])
        self.assertEqual(livelihood['display_section'], 'context_reference')
        self.assertIn('가자지구의 가족들에게 생명줄이 되어가는 메추라기 사육', shown)
        self.assertIn('민간 생계', shown)
        self.assertNotIn('🟢 <b>대화·협상·완화 관련:</b> 1건', shown)
        self.assertEqual(articles['3f4c4df42f051a5e5d28']['classification_color'], 'red')
        self.assertIn('🔴 <b>공격·타격·확전·압박 관련:</b> 1건', shown)
        # The livelihood exception must not suppress a separate reported attack
        # or a headline that explicitly reports resumption of peace talks.
        for title, expected in (
                ('Airstrike hits quail farming and the family lifeline in Gaza', 'red'),
                ('Ukraine peace talks resume as quail farming lifeline returns', 'green')):
            with self.subTest(title=title):
                row = {'title_original': title, 'tags': ['재건'], 'body_verified': True}
                self.assertEqual(presentation.direction(stage, row), expected)
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_run_1080_reported_ceasefire_start_with_historical_strikes(self):
        title = "Russia, Ukraine begin Christmas ceasefire after a day of deadly strikes"
        row = {"title_original": title, "body_verified": True, "tags": ["종전·협상", "확전"]}
        self.assertTrue(presentation._reported_ceasefire_start(stage, row))
        self.assertEqual(presentation.direction(stage, row), "green")
        for title in (
            "Russia, Ukraine may begin Christmas ceasefire after deadly strikes",
            "Russia, Ukraine begin ceasefire talks after deadly strikes",
            "Russia, Ukraine will not begin a ceasefire after deadly strikes",
        ):
            with self.subTest(title=title):
                candidate = dict(row, title_original=title)
                self.assertFalse(presentation._reported_ceasefire_start(stage, candidate))
        self.assertFalse(presentation._reported_ceasefire_start(stage, dict(row, body_verified=False)))

    def test_actual_977_capture_claim_translation_preserves_claimed_action(self):
        # Actual selected headline and incorrect Korean output from run #977.
        title = 'Russian strikes on Ukraine kill three as Moscow claims to capture village'
        incorrect = '러시아가 우크라이나를 공격해 3명이 사망하고 모스크바는 마을을 점령해야 한다고 주장했다.'
        expected = '러시아의 우크라이나 공격으로 3명 사망…러시아 측은 마을을 점령했다고 주장'
        with patch.object(quality_guard, '_orig_translate_ko', return_value=incorrect):
            translated = self.watch.translate_ko(title)
            self.assertEqual(translated, expected)
            self.assertEqual(self.watch.translate_ko(title.replace('capture village', 'capture a village')), expected)
            # A different casualty count or a plan must not become the recorded claim.
            for unrelated in ('Another unrelated report', title.replace('kill three', 'kill four'),
                              title.replace('claims to capture', 'plans to capture')):
                with self.subTest(title=unrelated):
                    self.assertEqual(self.watch.translate_ko(unrelated), incorrect)
        row = {
            'id': 'd4c9039d2c4f83c49f77', 'title_original': title,
            'title_ko': translated, 'source': 'Al Jazeera',
            'source_url': 'https://www.aljazeera.com/xml/rss/all.xml',
            'link': 'https://www.aljazeera.com/news/2026/11/29/russian-strikes-on-ukraine-kill-three-as-moscow-claims-to-capture-village?traffic_source=rss',
            'published': 'Sun, 29 Nov 2026 19:50:38 +0900',
            'source_metadata': {'publication_status': 'verified', 'publication_candidates': [
                {'field': 'jsonld:datePublished', 'at_kst': '2026-11-29T19:50:38+09:00'}]},
            'score': 8, 'tags': ['확전'], 'body_verified': True,
        }
        at = dt.datetime.fromisoformat('2026-11-29T20:23:45+09:00')
        with patch.object(self.watch, 'market_source_status', {}, create=True):
            semantic = stage.build_alert([row], [], at)
        receipt = evidence.alert_receipt([row], [], at, semantic, {})
        text, _ = presentation.project(stage, semantic, receipt, {}, {})
        self.assertIn(expected, text)
        self.assertNotIn('점령해야 한다고 주장', text)
        self.assertIn('🔴', text)
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_saved_actual_four_sources_and_market_reference(self):
        (_, semantic, ids), text, receipt = self.present()
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['classification_color'] for row in shown], [None, 'red', 'red', 'green'])
        self.assertEqual([row['semantic_classification_color'] for row in shown], ['yellow'] * 4)
        self.assertEqual([row['id'] for row in shown], ids)
        self.assertEqual(shown[0]['display_section'], 'market_reference')
        self.assertNotIn('🟡', text)
        self.assertIn('<b>시장 참고</b>', text)
        for row in semantic['articles']:
            if row.get('rendered'):
                self.assertIn(html.escape(row['title_original']), text)
        self.assertIn('4115달러선', text)
        self.assertIn('21일 푸틴에 전달', text)
        self.assertEqual(text.count('제목 기준·본문 미확인'), 4)
        self.assertIn('🔴 [신규] <b>1.', text)
        self.assertIn('🔴 [신규] <b>2.', text)
        self.assertIn('🟢 [신규] <b>3.', text)
        self.assertEqual(receipt['alert_sha256'], hashlib.sha256(text.strip().encode()).hexdigest())
        self.assertEqual(json.loads(self.watch.PENDING.read_text())['ids'], ids)
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_live_nov19_summit_and_ultimatum_directions(self):
        # Exact headline shapes from scheduled run 44456199277; title-only stage.
        summit = 'APEC｜트럼프·푸틴·시진핑 선전서 첫 대면…우크라 종전 놓고 동상이몽 - OBC 뉴스'
        ultimatum = '진단｜트럼프 특사, 푸틴에 최후통첩…“종전 협상 시간 없다” - OBC 뉴스'
        def row(title, tags):
            return {'title_original': title, 'title_ko': title, 'tags': tags,
                    'body_verified': False}
        self.assertEqual(presentation.direction(stage, row(summit, ['종전·협상'])), 'green')
        # Actual verified headline from run 44499484708. A meeting with
        # uncertain outcome does not establish an attack or failed talks.
        verified_summit = '3대 핵보유국 정상 첫 회동… "밀실 담판" "합의 미지수" [미중러 첫 3자회담]'
        self.assertEqual(presentation.direction(stage, row(verified_summit, ['종전·협상'])), 'green')
        self.assertEqual(presentation.direction(stage, row(
            '3대 핵보유국 정상 첫 회동 취소…우크라 종전 협상 무산', ['종전·협상'])), 'red')
        self.assertEqual(presentation.direction(stage, row(
            '3대 핵보유국 정상 첫 회동 뒤 미사일 공격 재개', ['종전·협상'])), 'red')
        self.assertEqual(presentation.direction(stage, row(ultimatum, ['외교 접촉 보도'])), 'red')
        self.assertEqual(presentation.direction(stage, row(
            '트럼프·푸틴·시진핑 첫 대면 뒤 우크라 종전 협상 결렬', ['종전·협상'])), 'red')
        self.assertEqual(presentation.direction(stage, row(
            '트럼프·푸틴·시진핑 첫 대면 뒤 우크라 드론 공격 재개', ['종전·협상'])), 'red')

    def test_trilateral_summit_projection_keeps_named_participants(self):
        # The semantic blocks in runs 902/907 incorrectly used the parties to
        # the Ukraine war as the label for a US-China-Russia summit.
        titles = (
            'APEC｜트럼프·푸틴·시진핑 선전서 첫 대면…우크라 종전 놓고 동상이몽 - OBC 뉴스',
            '3대 핵보유국 정상 첫 회동… "밀실 담판" "합의 미지수" [미중러 첫 3자회담]',
        )

        def render(title):
            link = 'https://example.com/article'
            row = {'id': 'actual-title', 'title_original': title, 'title_ko': title,
                   'description': title, 'tags': ['종전·협상'], 'link': link,
                   'body_verified': False, 'classification_color': 'red',
                   'rendered': True}
            semantic = ('<b>전쟁·종전·재건 웹감시</b>\n<b>핵심 변화</b>\n'
                        '🔴 [신규] <b>1. 우크라이나·러시아</b>\n'
                        + html.escape(title) + '\n<a href="' + link + '">기사</a>\n'
                        + '<b>투자 판정</b>')
            return presentation.project(stage, semantic, {'articles': [row]}, {}, {})[0]

        for title in titles:
            with self.subTest(title=title):
                projected = render(title)
                self.assertIn('🟢 [신규] <b>1. 미국·중국·러시아 · 3자 정상회담 보도</b>', projected)
                self.assertIn(html.escape(title), projected)
        separate_attack = render('트럼프·푸틴·시진핑 첫 대면 뒤 우크라 드론 공격 재개')
        self.assertIn('🔴 [신규]', separate_attack)
        self.assertNotIn('미국·중국·러시아 · 3자 정상회담 보도', separate_attack)

    def test_ft_early_january_ukraine_deadline_is_bounded_deduplicated_and_not_a_signed_deal(self):
        # Actual FT headline relayed at 2026-11-21 01:19 KST; no network/send.
        self.assertIn('when:1d', stage._JANUARY_PEACE_QUERY)
        self.assertIn(stage._JANUARY_PEACE_QUERY, self.watch.QUERIES)
        self.assertTrue(any(q.startswith('site:ft.com (Iran OR Ukraine)')
                            and q.endswith('when:1d') for q in self.watch.QUERIES))
        ft = {
            'title_original': 'Donald Trump seeks Ukraine peace deal before January - Financial Times',
            'title_ko': '트럼프, 1월 초 전까지 우크라이나 종전 협정 추진',
            'description': '', 'source': 'Financial Times',
            'source_url': 'https://www.ft.com',
            'link': 'https://www.ft.com/content/6c1b8a64-35f9-4aba-8605-45a4abdce6b8',
            'published': 'Fri, 20 Nov 2026 16:19:00 +0000',
            'body_verified': False, 'tags': ['종전·협상'],
            'signals_ko': [], 'forced_tags': [],
        }
        now = dt.datetime(2026, 11, 21, 9, 0, tzinfo=self.watch.KST)
        self.assertTrue(stage._ukraine_january_peace_target_report(ft))
        self.assertTrue(stage._january_peace_target_in_recovery_window(ft, now))
        self.assertEqual(stage.non_military_kind(ft), 'diplomatic_plan')
        score, tags = stage.score_item(ft, now)
        self.assertEqual(score, 98)
        self.assertEqual(tags, ['1월 초 평화협정 추진 보도·실제 합의 미확정'])
        self.assertEqual(presentation.direction(stage, ft), 'green')
        self.assertEqual(stage._primary_topic(ft),
                         '미국·우크라이나·러시아 · 2027년 1월 초 종전 목표 보도')
        relay = dict(ft,
                     title_original='트럼프, 내년 1월 초까지 우크라이나 종전협정 추진 - 연합뉴스',
                     title_ko='트럼프, 내년 1월 초까지 우크라이나 종전협정 추진',
                     source='연합뉴스', source_url='https://www.yna.co.kr',
                     link='https://www.yna.co.kr/example',
                     published='Sat, 21 Nov 2026 03:00:00 +0900')
        self.assertTrue(stage._ukraine_january_peace_target_report(relay))
        self.assertEqual(self.watch.item_id(ft), self.watch.item_id(relay))
        ft_wire = dict(ft, title_original=(
            'TRUMP ADMINISTRATION HAS TOLD EUROPEAN AND UKRAINIAN OFFICIALS '
            'IT WANTS KYIV TO REACH A PEACE DEAL WITH RUSSIA BY EARLY JANUARY-FT'),
            title_ko='트럼프 행정부, 우크라이나에 1월 초까지 종전 협정 촉구',
            source='Walter Bloomberg', source_url='https://t.me/WalterBloomberg',
            link='https://t.me/WalterBloomberg/38785',
            published='Fri, 20 Nov 2026 16:19:16 +0000')
        self.assertTrue(stage._ukraine_january_peace_target_report(ft_wire))
        self.assertEqual(self.watch.item_id(ft_wire), 'bd4d1e34edb44c7987e7')
        self.assertEqual(self.watch.item_id(ft_wire), self.watch.item_id(ft))
        self.assertEqual(presentation.direction(stage, ft_wire), 'green')
        self.assertEqual(presentation.direction(stage, relay), 'green')
        signed = dict(ft, title_original='Trump and Ukraine signed peace agreement in January')
        self.assertFalse(stage._ukraine_january_peace_target_report(signed))
        stale_now = now + dt.timedelta(hours=26)
        self.assertEqual(stage.score_item(dict(ft), stale_now), (0, []))
        ordinary = dict(ft, title_original='Trump Ukraine peace talks with European officials')
        self.assertEqual(stage.score_item(ordinary, now), (0, []))
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_nov29_frontline_ceasefire_offer_prioritised_and_deduped(self):
        from email.utils import format_datetime
        # Published headline and source from the November 29 interview.
        at = dt.datetime(2026, 11, 29, 20, 11, tzinfo=self.watch.KST)
        pub = dt.datetime(2026, 11, 29, 16, 43, tzinfo=self.watch.KST)
        title = 'Zelenskyy: Ceasefire along front line is a major compromise, but we are ready'
        row = {'title': title, 'title_original': title, 'title_ko': '',
               'source': 'Ukrainska Pravda',
               'source_url': 'https://www.pravda.com.ua/eng/rss/view_news/',
               'link': 'https://www.pravda.com.ua/eng/news/2026/11/29/8065182/',
               'published': format_datetime(pub), 'description': '',
               'body_verified': False, 'body_checked': True, 'tags': [],
               'signals_ko': [], 'forced_tags': []}
        self.assertTrue(stage._frontline_ceasefire_offer(row))
        self.assertTrue(stage._frontline_ceasefire_recovery(row, at))
        self.assertEqual(stage.non_military_kind(row), 'diplomatic_plan')
        score, tags = stage.score_item(row, at)
        self.assertEqual(score, 100)
        self.assertIn('러시아 수락 미확인', tags[0])
        self.assertEqual(presentation.direction(stage, row), 'green')
        row.update(id=self.watch.item_id(row), score=score, tags=tags,
                   age=self.watch.age_minutes(row, at))
        row['title_ko'] = stage._display_headline(row)
        relay = dict(row, title_original='Ukraine ready for ceasefire along current front line, Zelensky says',
                     source='The Kyiv Independent', source_url='https://kyivindependent.com/news-archive/rss/',
                     link='https://kyivindependent.com/ukraine-ready-for-ceasefire-along-current-front-line-zelensky-says/',
                     published=format_datetime(dt.datetime(2026, 11, 29, 19, 25, tzinfo=self.watch.KST)))
        self.assertEqual(self.watch.item_id(relay), row['id'])
        korean = dict(row, title_original='젤렌스키: 우크라이나, 현재 전선을 따라 휴전하고 협상 개시할 용의',
                      source='Walter Bloomberg', source_url='https://t.me/WalterBloomberg')
        self.assertEqual(self.watch.item_id(korean), row['id'])
        self.assertEqual(presentation.direction(stage, korean), 'green')
        # The >3h discovery delay must be explicit and not become a new agreement.
        self.assertIn('지연 확인', stage._publication_label(row, at))
        self.assertEqual(stage.score_item(dict(row), at + dt.timedelta(hours=12)), (0, []))
        with patch.object(self.watch, 'market_source_status', {}, create=True):
            semantic = stage.build_alert([row], [], at)
        receipt = evidence.alert_receipt([row], [], at, semantic, {})
        self.assertTrue(receipt['articles'][0]['rendered'], semantic)
        text, projected = presentation.project(stage, semantic, receipt, {}, {})
        self.assertIn('🟢', text)
        self.assertIn('지연 확인', text)
        self.assertIn('러시아 수락 미확인', text)
        self.assertEqual(projected['articles'][0]['classification_color'], 'green')
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_frontline_proposal_does_not_override_refusal_attack_or_agreement(self):
        from email.utils import format_datetime
        at = dt.datetime(2026, 11, 29, 20, 11, tzinfo=self.watch.KST)
        title_cases = (
            'Zelenskyy says Ukraine is not ready for a ceasefire along current front line',
            'Zelenskyy rejects a ceasefire along current front line',
            'Zelenskyy ready for ceasefire along current front line if troops withdraw',
            'Zelenskyy and Putin agreed on a ceasefire along current front line',
            'Zelenskyy ready for ceasefire along current front line; Russia attacks Kyiv',
            '젤렌스키, 현재 전선 휴전 의향 없어',
            '젤렌스키, 현재 전선 휴전 조건부 제안',
            '젤렌스키, 현재 전선 휴전 용의…러시아 공습 재개',
        )
        for title in title_cases:
            with self.subTest(title=title):
                row = {'title_original': title, 'source': 'Ukrainska Pravda',
                       'published': format_datetime(at - dt.timedelta(minutes=240))}
                self.assertFalse(stage._frontline_ceasefire_offer(row))
                self.assertFalse(stage._frontline_ceasefire_recovery(row, at))
        unknown = {'title_original': 'Zelenskyy ready for ceasefire along current front line',
                   'source': 'unidentified account'}
        self.assertFalse(stage._frontline_ceasefire_offer(unknown))

    def test_nov29_independent_feeds_in_early_dispatch_and_validated(self):
        from xml.sax.saxutils import escape
        for query, title in (
            ('direct-pravda-english-rss',
             'Zelenskyy: Ceasefire along front line is a major compromise, but we are ready'),
            ('direct-kyiv-independent-rss',
             'Ukraine ready for ceasefire along current front line, Zelensky says'),
            ('direct-aljazeera-rss',
             'Zelenskyy says Ukraine ready for ceasefire along current front line'),
        ):
            with self.subTest(query=query):
                url, source, _ = stage._DIRECT_PUBLISHER_FEEDS[query]
                link = url.split('/', 3)[:3]
                article_link = '/'.join(link) + '/fixture-ceasefire'
                raw = ('<rss version="2.0"><channel><title>' + escape(source)
                       + '</title><item><title>' + escape(title) + '</title><link>'
                       + escape(article_link) + '</link><pubDate>Sun, 29 Nov 2026 07:43:00 GMT</pubDate>'
                       + '</item></channel></rss>').encode()
                with patch.object(self.watch, 'req', return_value=raw) as request:
                    rows, error = self.watch.google_news(query)
                request.assert_called_once_with(url)
                self.assertIsNone(error)
                self.assertEqual(len(rows), 1)
                self.assertTrue(stage._frontline_ceasefire_offer(rows[0]))
                self.assertFalse(rows[0]['body_verified'])
                self.assertIn(query, self.watch.QUERIES)
        indices = runtime._initial_collection_order(self.watch, list(self.watch.QUERIES))
        priority = [self.watch.QUERIES[index] for index in indices[:8]]
        for query in ('direct-pravda-english-rss', 'direct-kyiv-independent-rss', 'direct-aljazeera-rss'):
            self.assertIn(query, priority)

    def test_direct_publishers_do_not_drop_existing_conflict_regions_or_current_actions(self):
        from xml.sax.saxutils import escape
        cases = (
            ('direct-pravda-english-rss', 'Russian drone attacks damage energy infrastructure in Kyiv', 'Kyiv museum opens new exhibition'),
            ('direct-kyiv-independent-rss', 'Missile strikes reported in Kharkiv', 'Ukraine wins international chess tournament'),
            ('direct-aljazeera-rss', 'Lebanon reports ceasefire violations', 'Champions League football results'),
            ('direct-aljazeera-rss', 'Yemen warns of renewed Red Sea shipping restrictions', 'Champions League football results'),
            ('direct-aljazeera-rss', 'Qatar calls for renewed peace negotiations', 'Champions League football results'),
        )
        for query, relevant, unrelated in cases:
            with self.subTest(query=query, title=relevant):
                url, source, _ = stage._DIRECT_PUBLISHER_FEEDS[query]
                host = '/'.join(url.split('/', 3)[:3])
                def item(title, suffix):
                    return ('<item><title>' + escape(title) + '</title><link>'
                            + host + '/' + suffix + '</link>'
                            + '<pubDate>Thu, 31 Dec 2026 11:00:00 GMT</pubDate></item>')
                raw = ('<rss version="2.0"><channel><title>' + escape(source)
                       + '</title>' + item(relevant, 'relevant') + item(unrelated, 'unrelated')
                       + '</channel></rss>').encode()
                with patch.object(self.watch, 'req', return_value=raw) as request:
                    rows, error = self.watch.google_news(query)
                request.assert_called_once_with(url)
                self.assertIsNone(error)
                self.assertEqual([row['title_original'] for row in rows], [relevant])
                self.assertEqual(rows[0]['link'], host + '/relevant')
                self.assertFalse(rows[0]['body_verified'])
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_nov30_mediator_response_distinct_and_preserves_confirmed_delivery(self):
        from email.utils import format_datetime
        at = dt.datetime(2026, 11, 30, 8, 9, tzinfo=self.watch.KST)
        published = format_datetime(at - dt.timedelta(minutes=40))
        qa = ("Q: Zelensky says he's willing to accept a ceasefire on the current line of contact. "
              "Do you regard that as progress? Trump: Yeah, I believe so.")
        row = {'title': qa, 'title_original': qa, 'title_ko': '',
               'source': 'Clash Report', 'source_url': stage._LEADER_FLASH_URL,
               'link': 'https://t.me/ClashReport/123456', 'published': published,
               'description': '', 'body_verified': False, 'body_checked': True,
               'tags': [], 'signals_ko': [], 'forced_tags': []}
        variants = [
            (qa, 'Clash Report', row['link'], 'mediator_progress'),
            ("Trump believes Zelenskyy's willingness to agree to ceasefire along current line of contact represents progress",
             'Ukrainska Pravda', 'https://www.pravda.com.ua/eng/news/2026/11/30/8065265/', 'mediator_progress'),
            ("Trump sees Zelensky's ceasefire stance as 'progress'", 'The Kyiv Independent',
             'https://kyivindependent.com/trump-sees-zelenskys-ceasefire-stance-as-progress/', 'mediator_progress'),
            ("美国总统特朗普：乌克兰总统泽连斯基已准备好沿当前接触线接受停火。",
             'Sina', 'https://wap.cj.sina.cn/fixture', 'mediator_restatement'),
        ]
        for title, source, link, expected in variants:
            with self.subTest(title=title):
                candidate = dict(row, title_original=title, source=source, link=link, source_url=link)
                self.assertEqual(stage._leader_diplomacy_stage(candidate), expected)
                self.assertFalse(stage._frontline_ceasefire_offer(candidate))
                self.assertEqual(presentation.direction(stage, candidate), 'green')
                self.assertEqual(self.watch.item_id(candidate), '77f820925930a05d3cf4')
        original = dict(row, title_original='Zelenskyy ready for ceasefire along current front line',
                        source='Ukrainska Pravda', source_url='https://www.pravda.com.ua/',
                        link='https://www.pravda.com.ua/eng/news/2026/11/29/8065182/',
                        published='Sun, 29 Nov 2026 16:43:00 +0900')
        self.assertTrue(stage._frontline_ceasefire_offer(original))
        self.assertNotEqual(self.watch.item_id(original), self.watch.item_id(row))
        score, tags = stage.score_item(row, at)
        self.assertEqual(score, 100)
        self.assertIn('러시아 수락 미확인', tags[0])
        self.assertIn('공식 발언록 미확인', tags[0])
        row.update(id=self.watch.item_id(row), score=score, tags=tags,
                   age=self.watch.age_minutes(row, at), title_ko=stage._display_headline(row))
        self.assertIn('공개 채널 보도', stage._publication_label(row, at))
        with patch.object(self.watch, 'market_source_status', {}, create=True):
            semantic = stage.build_alert([row], [], at)
        receipt = evidence.alert_receipt([row], [], at, semantic, {})
        self.assertTrue(receipt['articles'][0]['rendered'], semantic)
        rendered, projected = presentation.project(stage, semantic, receipt, {}, {})
        self.assertIn('🟢', rendered)
        self.assertIn('러시아 수락 미확인', rendered)
        self.assertIn('휴전 입장 평가', rendered)
        self.assertEqual(projected['articles'][0]['classification_color'], 'green')
        self.assertEqual(stage.score_item(dict(row), at + dt.timedelta(hours=13)), (0, []))
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_mediator_criticism_and_negative_controls(self):
        base = {'source': 'Ukrainska Pravda', 'source_url': 'https://www.pravda.com.ua/',
                'link': 'https://www.pravda.com.ua/eng/fixture', 'title_ko': '',
                'published': 'Mon, 30 Nov 2026 07:29:00 +0900', 'tags': []}
        for title in (
            "Q: Zelensky says he's willing to accept a ceasefire on the current line of contact. Do you regard that as progress?",
            "Trump says Zelenskyy's willingness to agree to a ceasefire along the current line of contact is not a progress",
            "Trump believes Zelenskyy's willingness to agree to ceasefire along current line of contact may represent progress",
            "Trump sees Zelenskyy's ceasefire stance as progress after Russia hits energy facilities",
            "Russia Hits Ukrainian Energy Sites After Trump Calls Zelenskyy's Cease-Fire Proposal 'Progress'",
            "Trump says Zelenskyy not ready for ceasefire along current front line",
            "Trump says Zelenskyy and Putin agreed to ceasefire along the current line of contact",
        ):
            with self.subTest(title=title):
                self.assertIsNone(stage._leader_diplomacy_stage(dict(base, title_original=title)))
        criticism = dict(base, title_original="ZELENSKY SAYS THE PROBLEM WITH PUTIN IS THAT HE DOES NOT KNOW HOW TO END THIS WAR")
        self.assertEqual(stage._leader_diplomacy_stage(criticism), 'leader_end_war_criticism')
        self.assertIn('방법을 모른다', stage._display_headline(criticism))
        self.assertNotIn('의지가 없다', stage._display_headline(criticism))
        self.assertIn('협상 결렬 미확인', stage._headline_event_label(criticism, 'diplomatic_position'))
        invalid = dict(base, source='Clash Report', link='https://example.com/fixture',
                       source_url='https://example.com', title_original="Trump sees Zelensky's ceasefire stance as progress")
        self.assertIsNone(stage._leader_diplomacy_stage(invalid))

    def test_leader_flash_priority_and_freshness_without_network(self):
        from xml.sax.saxutils import escape
        now = dt.datetime.now(self.watch.KST)
        quote = ("Q: Zelensky says he's willing to accept a ceasefire on the current line of contact. "
                 "Do you regard that as progress? Trump: Yeah, I think so.")
        def fixture(stamp):
            return ('<div class="tgme_widget_message_wrap"><div data-post="ClashReport/123456">'
                    '<div class="tgme_widget_message_text js-message_text">' + escape(quote)
                    + '</div><time datetime="' + stamp.isoformat() + '"></time></div></div>').encode()
        for raw, expected in ((fixture(now - dt.timedelta(minutes=2)), True),
                              (fixture(now - dt.timedelta(days=3)), False), (b'<html>unavailable</html>', False)):
            with patch.object(self.watch, 'req', return_value=raw):
                rows, error = self.watch.google_news(stage._LEADER_FLASH_QUERY)
            self.assertEqual(error is None, expected)
            self.assertEqual(len(rows), int(expected))
            if expected:
                self.assertFalse(rows[0]['body_verified'])
                self.assertEqual(stage._leader_diplomacy_stage(rows[0]), 'mediator_progress')
        order = runtime._initial_collection_order(self.watch, list(self.watch.QUERIES))
        self.assertIn(stage._LEADER_FLASH_QUERY, [self.watch.QUERIES[i] for i in order[:8]])
        self.assertEqual(sorted(order), list(range(len(self.watch.QUERIES))))
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_record_crude_flow_observation_is_not_new_attack(self):
        # Real 02:03 KST alert message #485 showed this market flow as red.
        row = {
            'title_original': ("BESSENT: LAST NIGHT WAS BIGGEST AMOUNT OF CRUDE OIL "
                               "THAT'S COME THROUGH STRAIT OF HORMUZ SINCE CONFLICT STARTED"),
            'title_ko': '베선트, 분쟁 시작 이래 최대 원유량이 호르무즈 통과',
            'source': 'Walter Bloomberg', 'body_verified': False,
            'tags': ['확전'],
        }
        self.assertIsNone(presentation.direction(stage, row))
        attack = dict(row, title_original='러시아, 호르무즈 원유시설 드론 공격 재개')
        self.assertEqual(presentation.direction(stage, attack), 'red')

    def test_real_nov21_0157_ft_three_relays_one_green_and_real_strike_red(self):
        # Three distinct Telegram posts quoted the SAME FT report in the
        # 01:57 KST production payload (before the classifier was fixed).
        published = ['Sat, 21 Nov 2026 01:26:00 +0900',
                     'Sat, 21 Nov 2026 01:19:00 +0900',
                     'Sat, 21 Nov 2026 01:19:00 +0900']
        titles = [
            '파이낸셜타임스(FT)에 따르면 트럼프 행정부는 우크라이나가 '
            '2027년 1월 초까지 러시아와 평화협정을 맺기를 원한다고 4명의 관계자가 전했다',
            '트럼프 행정부는 유럽과 우크라이나 관리들에게 키예프가 1월 초까지 '
            '러시아와 평화 협정을 맺기를 원한다고 밝혔습니다(@WalterBloomberg)',
            '도널드 트럼프, 1월 이전 우크라이나 평화 협정 모색: FT(@WalterBloomberg)',
        ]
        now = dt.datetime(2026, 11, 21, 1, 57, tzinfo=self.watch.KST)
        rows = []
        for idx, (title, pub) in enumerate(zip(titles, published), 38785):
            row = {
                'title_original': title, 'title_ko': title, 'source': 'Walter Bloomberg',
                'source_url': 'https://t.me/WalterBloomberg',
                'link': f'https://t.me/WalterBloomberg/{idx}',
                'published': pub, 'body_verified': False, 'tags': ['종전·협상'],
                'signals_ko': [], 'forced_tags': [],
            }
            self.assertTrue(stage._ukraine_january_peace_target_report(row), title)
            self.assertEqual(stage.non_military_kind(row), 'diplomatic_plan')
            self.assertEqual(presentation.direction(stage, row), 'green')
            self.assertEqual(stage.score_item(row, now)[0], 98)
            rows.append(row)
        # The three source posts are one source-attributed event, and #485
        # was already delivered with this exact retained event identifier.
        ids = {self.watch.item_id(row) for row in rows}
        self.assertEqual(ids, {'bd4d1e34edb44c7987e7'})
        strike = {
            'title_original': ('러, 미중러 회담 직후 우크라에 미사일 '
                               '110발·드론 400대 대공습…키이우 교량·에너지망 타격'),
            'source': '파이낸셜뉴스', 'body_verified': True,
            'tags': ['확전'], 'description': '',
        }
        self.assertEqual(presentation.direction(stage, strike), 'red')
        self.assertNotEqual(self.watch.item_id(strike), next(iter(ids)))
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_repeat_gate_and_projection_are_idempotent(self):
        self.present()
        before = [path.read_bytes() for path in (self.watch.ALERT, self.watch.AUDIT, self.watch.PENDING)]
        self.presenter.verify_alert()
        self.assertEqual(before, [path.read_bytes() for path in (self.watch.ALERT, self.watch.AUDIT, self.watch.PENDING)])

    def test_final_color_and_rehashed_evidence_tampering_rejected(self):
        self.present()
        text = self.watch.ALERT.read_text(encoding='utf-8').replace('🔴 [신규] <b>1.', '🟢 [신규] <b>1.')
        receipt = json.loads(self.watch.AUDIT.read_text(encoding='utf-8'))
        receipt['articles'][1]['classification_color'] = 'green'
        receipt['alert_sha256'] = hashlib.sha256(text.strip().encode()).hexdigest()
        self.watch.ALERT.write_text(text, encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(receipt), encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError, 'WAR_TWO_COLOR_GATE'):
            self.presenter.verify_alert()

    def test_pending_omission_rejected_by_original_gate(self):
        self.present()
        self.watch.PENDING.write_text('{"ids": []}', encoding='utf-8')
        with self.assertRaises(RuntimeError):
            self.presenter.verify_alert()

    def test_pending_duplication_rejected_by_original_gate(self):
        _, _, ids = self.prepare()
        self.watch.PENDING.write_text(json.dumps({'ids': ids + ids[:1]}), encoding='utf-8')
        with self.assertRaises(RuntimeError):
            self.presenter.verify_alert()

    def test_rehashed_wrong_semantic_subject_still_rejected(self):
        self.present()
        alert = self.folder/presentation.STAGE_ALERT
        ledger = self.folder/presentation.STAGE_EVIDENCE
        wrong = alert.read_text(encoding='utf-8').replace('21일 푸틴에 전달', '21일 시진핑에 전달')
        alert.write_text(wrong, encoding='utf-8')
        semantic = json.loads(ledger.read_text(encoding='utf-8'))
        semantic['alert_sha256'] = hashlib.sha256(wrong.strip().encode()).hexdigest()
        ledger.write_text(json.dumps(semantic), encoding='utf-8')
        receipt = json.loads(self.watch.AUDIT.read_text(encoding='utf-8'))
        receipt['semantic_proof'] = {'alert_sha256': presentation.digest(alert.read_bytes()),
                                     'evidence_sha256': presentation.digest(ledger.read_bytes())}
        self.watch.AUDIT.write_text(json.dumps(receipt), encoding='utf-8')
        with self.assertRaises(RuntimeError):
            self.presenter.verify_alert()

    def test_all_saved_inputs_keep_stale_and_duplicate_exclusions(self):
        (_, _, ids), _, receipt = self.present(tuple(range(8)))
        stale = next(row for row in receipt['articles'] if row['id'] == '877f9a1da6e73bf7e037')
        self.assertFalse(stale['rendered'])
        self.assertEqual(stale['render_withheld'], 'origin_publication_stale_or_future')
        self.assertEqual(len(ids), 4)
        self.assertNotIn('9dc2c6f2254dd75c7b9a', ids)
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_neutral_only_has_no_forced_direction(self):
        (_, _, ids), text, receipt = self.present((0,))
        self.assertEqual(len(ids), 1)
        self.assertNotIn('<b>핵심 변화</b>', text)
        self.assertNotIn('🔴', text)
        self.assertNotIn('🟢', text)
        self.assertIsNone(receipt['articles'][0]['classification_color'])
        self.presenter.verify_alert()

    def test_saved_natural_election_commentary_is_not_an_attack_alert(self):
        fixture = json.loads((Path(__file__).parent/'test_fixtures/war_election_commentary_41929297790.json').read_text(encoding='utf-8'))
        semantic_alert = base64.b64decode(fixture['semantic_alert_utf8_base64']).decode('utf-8')
        semantic_evidence = json.loads(base64.b64decode(fixture['semantic_evidence_utf8_base64']))
        self.assertEqual(fixture['production_run_id'], '41929297790')
        self.assertEqual(hashlib.sha256(semantic_alert.encode()).hexdigest(),
                         fixture['semantic_proof']['alert_sha256'])
        text, receipt = presentation.project(
            stage, semantic_alert, semantic_evidence, fixture['semantic_proof'],
            {'alert_utf8_base64': fixture['semantic_alert_utf8_base64'],
             'evidence_utf8_base64': fixture['semantic_evidence_utf8_base64']})
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        political = [row for row in shown if '중간선거' in row['title_original']
                     and row['source'] == '파이낸스투데이']
        self.assertEqual(len(political), 3)
        self.assertTrue(all(row['classification_color'] is None for row in political))
        self.assertTrue(all(row['display_section'] == 'context_reference' for row in political))
        self.assertIn('<b>배경·시장 참고</b>', text)
        self.assertIn('이란 전쟁 · 중간선거 관련 발언', text)
        self.assertIn('방향성 기사 없음 · 배경·시장 참고만 확인', text)
        self.assertNotIn('🔴 <b>공격·타격·확전·압박</b>', text)
        self.assertNotIn('이란·호르무즈', text)
        self.assertEqual(receipt['alert_sha256'], hashlib.sha256(text.strip().encode()).hexdigest())
        self.assertNotEqual(receipt['alert_sha256'], fixture['original_delivery_alert_sha256'])
        self.watch.ALERT.write_text(semantic_alert, encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(semantic_evidence, ensure_ascii=False), encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in shown]}), encoding='utf-8')
        self.presenter.verify_alert()
        self.assertEqual(self.watch.ALERT.read_text(encoding='utf-8'), text)
        self.presenter.verify_alert()
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_election_commentary_does_not_hide_a_separate_attack(self):
        title = '중간선거 발언 뒤 이란 전쟁 후회 없다…이란이 호르무즈 유조선 공격 재개'
        row = {'title_original': title, 'tags': ['정치일정']}
        self.assertEqual(presentation.direction(stage, row), 'red')

    def test_saved_run_791_election_outlook_does_not_become_war_direction(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures' /
                              'war_election_commentary_41960942520.json').read_text(encoding='utf-8'))
        semantic_alert = base64.b64decode(fixture['semantic_alert_utf8_base64']).decode('utf-8')
        semantic_evidence = json.loads(base64.b64decode(fixture['semantic_evidence_utf8_base64']))
        self.assertEqual(hashlib.sha256(semantic_alert.encode()).hexdigest(),
                         fixture['semantic_proof']['alert_sha256'])
        text, receipt = presentation.project(
            stage, semantic_alert, semantic_evidence, fixture['semantic_proof'],
            {'alert_utf8_base64': fixture['semantic_alert_utf8_base64'],
             'evidence_utf8_base64': fixture['semantic_evidence_utf8_base64']})
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual(len(shown), 4)
        self.assertEqual([row['classification_color'] for row in shown], [None] * 4)
        self.assertTrue(all(row['display_section'] == 'context_reference' for row in shown))
        self.assertNotIn('이란·호르무즈', text)
        self.assertNotIn('🔴', text)
        self.assertNotIn('🟢', text)
        self.assertIn('북미회담 영향은?', html.unescape(text))
        self.assertIn('공습', html.unescape(text))
        self.assertEqual(receipt['alert_sha256'], hashlib.sha256(text.strip().encode()).hexdigest())

    def test_natural_807_commentary_and_pending_decision_are_context(self):
        # Exact pre-presentation inputs from naturally scheduled run 42173758170.
        # All three articles were title-only; the first two were sent as red.
        fixture = json.loads((Path(__file__).parent / 'test_fixtures' /
                              'war_live_headlines_42173758170.json').read_text(encoding='utf-8'))
        snapshot = fixture['semantic_snapshot']
        semantic_alert = base64.b64decode(snapshot['alert_utf8_base64']).decode('utf-8')
        semantic_evidence = json.loads(base64.b64decode(snapshot['evidence_utf8_base64']))
        self.assertEqual(hashlib.sha256(semantic_alert.encode()).hexdigest(),
                         fixture['semantic_proof']['alert_sha256'])
        self.assertEqual(hashlib.sha256(base64.b64decode(snapshot['evidence_utf8_base64'])).hexdigest(),
                         fixture['semantic_proof']['evidence_sha256'])
        text, receipt = presentation.project(
            stage, semantic_alert, semantic_evidence, fixture['semantic_proof'], snapshot)
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['id'] for row in shown], fixture['article_ids'])
        self.assertEqual([row['classification_color'] for row in shown], [None, None, 'red'])
        self.assertEqual([row['display_section'] for row in shown],
                         ['context_reference', 'context_reference', 'core'])
        self.assertTrue(all(not row['body_verified'] for row in shown))
        self.assertIn('중간선거 참패가 이란전쟁을 바꿀까', html.unescape(text))
        self.assertIn('이란 전쟁 논의', html.unescape(text))
        self.assertIn('7개 조건 수용 전엔 호르무즈 봉쇄 못 풀어', html.unescape(text))
        self.assertIn('🔴 <b>공격·타격·확전·압박 관련:</b> 1건', text)
        self.assertIn('<b>배경·시장 참고</b>', text)
        self.assertEqual(text.count('제목 기준·본문 미확인'), 3)
        self.assertNotEqual(receipt['alert_sha256'], fixture['original_delivery_alert_sha256'])
        self.watch.ALERT.write_text(semantic_alert, encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(semantic_evidence, ensure_ascii=False), encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids': fixture['article_ids']}), encoding='utf-8')
        self.presenter.verify_alert()
        self.assertEqual(self.watch.ALERT.read_text(encoding='utf-8'), text)
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_pending_decision_does_not_hide_separate_attack(self):
        title = '트럼프, 안보회의서 이란 전쟁 논의…"곧 결정"·이란 공습 지시'
        self.assertEqual(presentation.direction(stage, {'title_original': title}), 'red')

    def test_saved_run_794_mixed_headlines_keep_market_and_outlook_as_context(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures' /
                              'war_mixed_headlines_42017880202.json').read_text(encoding='utf-8'))
        semantic_alert = base64.b64decode(fixture['semantic_alert_utf8_base64']).decode('utf-8')
        semantic_evidence = json.loads(base64.b64decode(fixture['semantic_evidence_utf8_base64']))
        self.assertEqual(fixture['production_run_id'], '42017880202')
        self.assertEqual(hashlib.sha256(semantic_alert.encode()).hexdigest(),
                         fixture['semantic_proof']['alert_sha256'])
        text, receipt = presentation.project(
            stage, semantic_alert, semantic_evidence, fixture['semantic_proof'],
            {'alert_utf8_base64': fixture['semantic_alert_utf8_base64'],
             'evidence_utf8_base64': fixture['semantic_evidence_utf8_base64']})
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['classification_color'] for row in shown],
                         ['red', None, 'red', None])
        self.assertEqual([row['display_section'] for row in shown],
                         ['core', 'context_reference', 'core', 'context_reference'])
        self.assertTrue(all(not row['body_verified'] for row in shown))
        self.assertIn('종전 기대감', html.unescape(text))
        self.assertIn('공격·협상·봉쇄 유지 모두 난관', html.unescape(text))
        self.assertIn('🔴 <b>공격·타격·확전·압박 관련:</b> 2건', text)
        self.assertIn('<b>배경·시장 참고</b>', text)
        self.assertNotEqual(receipt['alert_sha256'], fixture['original_delivery_alert_sha256'])
        self.watch.ALERT.write_text(semantic_alert, encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(semantic_evidence, ensure_ascii=False), encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in shown]}), encoding='utf-8')
        self.presenter.verify_alert()
        self.assertEqual(self.watch.ALERT.read_text(encoding='utf-8'), text)
        self.presenter.verify_alert()
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_saved_run_796_diplomacy_and_political_commentary_not_false_red(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures' /
                              'war_diplomacy_42019958552.json').read_text(encoding='utf-8'))
        semantic_alert = base64.b64decode(fixture['semantic_alert_utf8_base64']).decode('utf-8')
        semantic_evidence = json.loads(base64.b64decode(fixture['semantic_evidence_utf8_base64']))
        self.assertEqual(fixture['production_run_id'], '42019958552')
        self.assertEqual(hashlib.sha256(semantic_alert.encode()).hexdigest(),
                         fixture['semantic_proof']['alert_sha256'])
        text, receipt = presentation.project(
            stage, semantic_alert, semantic_evidence, fixture['semantic_proof'],
            {'alert_utf8_base64': fixture['semantic_alert_utf8_base64'],
             'evidence_utf8_base64': fixture['semantic_evidence_utf8_base64']})
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual(len(shown), 4)
        self.assertEqual([row['classification_color'] for row in shown],
                         [None, 'green', None, 'green'])
        self.assertEqual([row['body_verified'] for row in shown], [True, False, False, False])
        self.assertEqual([row['display_section'] for row in shown],
                         ['context_reference', 'core', 'context_reference', 'core'])
        self.assertIn('종전 MOU 초안', html.unescape(text))
        self.assertIn('68조원 보상', html.unescape(text))
        self.assertIn('🟢 <b>대화·협상·완화 관련:</b> 2건', text)
        self.assertNotIn('🔴 <b>공격·타격·확전·압박', text)
        self.assertIn('제목 기준·본문 미확인', text)
        self.assertNotEqual(receipt['alert_sha256'], fixture['original_delivery_alert_sha256'])
        self.watch.ALERT.write_text(semantic_alert, encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(semantic_evidence, ensure_ascii=False), encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in shown]}), encoding='utf-8')
        self.presenter.verify_alert()
        self.assertEqual(self.watch.ALERT.read_text(encoding='utf-8'), text)
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_saved_run_798_hypothetical_peace_or_escalation_is_context(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures' /
                              'war_outlook_42023094034.json').read_text(encoding='utf-8'))
        semantic_alert = base64.b64decode(fixture['semantic_alert_utf8_base64']).decode('utf-8')
        semantic_evidence = json.loads(base64.b64decode(fixture['semantic_evidence_utf8_base64']))
        self.assertEqual(fixture['production_run_id'], '42023094034')
        self.assertEqual(hashlib.sha256(semantic_alert.encode()).hexdigest(),
                         fixture['semantic_proof']['alert_sha256'])
        text, receipt = presentation.project(
            stage, semantic_alert, semantic_evidence, fixture['semantic_proof'],
            {'alert_utf8_base64': fixture['semantic_alert_utf8_base64'],
             'evidence_utf8_base64': fixture['semantic_evidence_utf8_base64']})
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual(len(shown), 2)
        self.assertEqual([row['classification_color'] for row in shown], [None, 'red'])
        self.assertEqual([row['display_section'] for row in shown],
                         ['context_reference', 'core'])
        self.assertEqual([row['body_verified'] for row in shown], [False, True])
        self.assertIn('종전이냐 확전이냐', html.unescape(text))
        self.assertIn('튀르키예', html.unescape(text))
        self.assertIn('🔴 <b>공격·타격·확전·압박 관련:</b> 1건', text)
        self.assertIn('<b>배경·시장 참고</b>', text)
        self.assertIn('제목 기준·본문 미확인', text)
        self.assertNotEqual(receipt['alert_sha256'], fixture['original_delivery_alert_sha256'])
        self.watch.ALERT.write_text(semantic_alert, encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(semantic_evidence, ensure_ascii=False), encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in shown]}), encoding='utf-8')
        self.presenter.verify_alert()
        self.assertEqual(self.watch.ALERT.read_text(encoding='utf-8'), text)
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_peace_or_escalation_question_does_not_hide_a_separate_action(self):
        cases = (
            '종전이냐 확전이냐 기로…이란이 공격 재개',
            '종전이냐 확전이냐 기로…이란이 확전 결정',
        )
        for title in cases:
            with self.subTest(title=title):
                self.assertEqual(presentation.direction(
                    stage, {'title_original': title, 'tags': ['종전·협상', '확전']}), 'red')

    def test_election_headline_with_separate_present_action_keeps_direction(self):
        cases = (
            ('중간선거 영향 속 이란 공습 재개', 'red'),
            ('중간선거 전망 속 이란 공습 지시', 'red'),
            ('중간선거 영향 속 미국·이란 회담 재개', 'green'),
        )
        for title, expected in cases:
            with self.subTest(title=title):
                row = {'title_original': title, 'title_ko': title, 'tags': ['정치일정']}
                self.assertEqual(presentation.direction(stage, row), expected)

    def test_market_numbers_and_freshness_labels_preserved(self):
        (old, old_evidence, _), text, receipt = self.present()
        old_market = old.split('<b>시장 반응</b>', 1)[1].split('<b>투자 판정</b>', 1)[0].strip()
        new_market = text.split('<b>시장 반응</b>', 1)[1].split('<b>투자 판정</b>', 1)[0].strip()
        self.assertEqual(new_market, old_market)
        self.assertEqual(receipt['markets'], old_evidence['markets'])
        self.assertEqual(receipt['market_source_status'], old_evidence['market_source_status'])

    def test_direction_matrix_preserves_action_stage(self):
        cases = (
            ('트럼프 특사, 푸틴과 회담 추진', 'green'),
            ('미국·러시아, 평화협상 재개 논의', 'green'),
            ('젤렌스키, 패트리엇 주면 러시아 공격 중단 제안', 'green'),
            ('미국, 이란 공격하지 않겠다', 'green'),
            ('러시아가 우크라이나 공습했다', 'red'),
            ('트럼프, 이란 공격 예고', 'red'),
            ('네타냐후, 이란 공습 검토', 'red'),
            ('트럼프, 젤렌스키에 종전 압박', 'red'),
            ('우크라이나·러시아 평화협상 결렬', 'red'),
            ('러시아, 에너지 휴전 파기', 'red'),
            ('이란, 종전 협상 지연', 'red'),
            ('미국, 이란 공격 부인…호르무즈 봉쇄 유지', 'red'),
            ('트럼프 특사, 푸틴과 회담 추진 부인', 'red'),
            ('우크라, 공격 자제했지만 러는 아냐', 'red'),
            ('이란, 협상 지연하지 않겠다', 'green'),
            ('미국, 이란 제재 완화 논의', 'green'),
            ('미국, 이란 제재 완화 거부', 'red'),
            ('국제 금값, 이란 종전 협상 불확실성에 약세…온스당 4115달러선', None),
        )
        for title, expected in cases:
            with self.subTest(title=title):
                row = {'title_original': title, 'title_ko': title}
                self.assertEqual(presentation.direction(stage, row), expected)

    def test_natural_778_pressure_and_oil_price_are_not_reversed(self):
        # Exact selected article rows and semantic alert from natural run
        # 41730348909. The sent message painted pressure green and turned a
        # US-Iran oil-price story into a red Ukraine energy-ceasefire item.
        fixture = json.loads((Path(__file__).parent / 'test_fixtures' /
                              'war_live_label_41730348909.json').read_text(encoding='utf-8'))
        text, receipt = presentation.project(
            stage, fixture['semantic_text'], {'articles': fixture['articles']}, {}, {})
        rows = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['classification_color'] for row in rows],
                         ['red', 'green', None, None])
        self.assertIn('🔴 [속보] <b>1. 이란·호르무즈</b>', text)
        self.assertIn('설득력 없어', text)
        self.assertIn('[금/유가] 美-이란 종전 기대 속 브렌트유', text)
        self.assertNotIn('우크라이나·러시아 · 에너지 휴전 발표', text)
        self.assertNotIn('🔴 [신규] <b>3.', text)
        self.assertEqual(text.count('<b>참고 '), 2)
        self.assertEqual(text.count('공격·타격·확전·압박 관련:</b> 1건'), 1)
        self.assertEqual(text.count('대화·협상·완화 관련:</b> 1건'), 1)

    def test_natural_780_airstrike_and_conditional_oil_outlook(self):
        # Saved public article rows from the first post-merge production push.
        # It sent an airstrike as green diplomacy and an oil outlook as red.
        fixture = json.loads((Path(__file__).parent / 'test_fixtures' /
                              'war_live_label_41736796260.json').read_text(encoding='utf-8'))
        now = dt.datetime.fromisoformat('2026-11-04T08:11:00+09:00')
        rows = [copy.deepcopy(fixture['articles'][i]) for i in (0, 3)]
        for row in rows:
            score, tags = stage.score_item(row, now)
            row['score'], row['tags'] = score, tags
        self.assertEqual([row['tags'] for row in rows],
                         [['대공습 보도'], ['원유 공급·가격 보도']])
        with patch.object(self.watch, 'market_source_status', {}, create=True):
            semantic = stage.build_alert(rows, [], now)
        receipt = evidence.alert_receipt(rows, [], now, semantic, {})
        text, projected = presentation.project(stage, semantic, receipt, {}, {})
        self.assertIn('🔴 [신규] <b>1. 우크라이나·러시아 · 대공습 보도</b>', text)
        self.assertIn('<b>참고 1. 원유시장 · 원유 공급·가격 보도</b>', text)
        self.assertNotIn('🟢 [신규] <b>1.', text)
        self.assertNotIn('🔴 [속보] <b>2.', text)
        self.assertEqual([row['classification_color'] for row in projected['articles']],
                         ['red', None])
        self.assertFalse(rows[0]['body_verified'])
        self.assertFalse(stage._reported_major_airstrike(
            '러시아 대공습 보류…우크라와 협상 재개'))
        self.assertNotEqual(stage.non_military_kind({
            'title_original': '이란 해법 땐 유가 80달러대로…러시아 대공습'}), 'oil_market')

    def test_saved_nov03_escalation_ahead_of_talks_is_red(self):
        # Natural schedule run 41611279264 sent these two exact headline-only
        # rows as green "외교 접촉 보도" although each reports escalating clashes.
        cases = (
            ('러시아·우크라 충돌 격화…"종전 협상 앞두고 주도권 싸움" - news.sbs.co.kr',
             'Tue, 03 Nov 2026 09:15:24 GMT'),
            ('러·우크라 충돌 격화…"종전협상 앞두고 주도권 싸움" - 연합뉴스',
             'Tue, 03 Nov 2026 08:58:19 GMT'),
        )
        now = dt.datetime.fromisoformat('2026-11-03T18:30:13+09:00')
        for title, published in cases:
            with self.subTest(title=title):
                row = {'title_original': title, 'title_ko': title,
                       'description': title, 'source': title.rsplit(' - ', 1)[-1],
                       'published': published, 'body_verified': False,
                       'tags': ['외교 접촉 보도']}
                kind = stage.non_military_kind(row)
                score, tags = stage.score_item(row, now)
                self.assertGreater(score, 0)
                self.assertEqual(tags, ['충돌·교전 격화 보도'])
                self.assertEqual(kind, 'military_report')
                self.assertEqual(stage._headline_event_label(row, kind), '충돌·교전 격화 보도')
                self.assertEqual(presentation.direction(stage, row), 'red')
        self.assertEqual(presentation.direction(stage, {
            'title_original': '미국·러시아, 종전 협상 재개 논의',
            'title_ko': '미국·러시아, 종전 협상 재개 논의',
        }), 'green')

    def test_saved_unverified_ceasefire_headlines_are_green_not_default_red(self):
        # These two exact rows were sent by natural run 39982159473. Both had
        # an explicit diplomacy tag, no verified article body, no recognized
        # event kind, and an empty semantic color; the old fallback painted
        # them red solely because direction() defaulted unknowns to red.
        cases = (
            {
                'id': 'daaaa24132fd5fc5d15c',
                'title_original': 'Kremlin confirms Oleshky ceasefire, says working with Ukraine on evacuation timing',
                'title_ko': '크렘린은 Oleshky 휴전을 확인하고 대피시기에 대해 우크라이나와 협력하고 있다고 밝혔습니다.',
                'source': 'Reuters',
                'link': 'https://www.reuters.com/world/europe/kremlin-confirms-oleshky-ceasefire-says-working-with-ukraine-evacuation-timing-2026-10-23/',
                'tags': ['종전·협상'], 'body_checked': True, 'body_verified': False,
            },
            {
                'id': '3d8a691a4e8947180e4b',
                'title_original': '크렘린궁 "러시아·우크라이나군, 휴전 날짜 조율 중" - 블루밍비트',
                'title_ko': '크렘린궁 "러시아·우크라이나군, 휴전 날짜 조율 중" - 블루밍비트',
                'description': '크렘린궁 "러시아·우크라이나군, 휴전 날짜 조율 중" 블루밍비트',
                'source': '블루밍비트', 'source_url': 'https://bloomingbit.io',
                'link': 'https://news.google.com/rss/articles/CBMiUEFVX3lxTE5qY0RERUhDQnZVLVlTWjZ5SGJvLWNvOXFJd0FOTjBScnVEMktqMTJGaEJwcHJHN2EyaUZYWVpJeXVzVGVneTI0M0NwYks0anVS?oc=5',
                'tags': ['종전·협상'], 'body_checked': True, 'body_verified': False,
            },
        )
        for row in cases:
            with self.subTest(article_id=row['id']):
                self.assertFalse(row['body_verified'])
                self.assertIsNone(stage.non_military_kind(row))
                self.assertEqual(stage.final_color(row), '')
                self.assertEqual(presentation.direction(stage, row), 'green')

        adverse = (
            'Kremlin delays ceasefire talks',
            'Kremlin denies ceasefire date coordination',
            'Russia resumed attacks as ceasefire talks continue',
        )
        for title in adverse:
            with self.subTest(title=title):
                row = {'title_original': title, 'tags': ['종전·협상'], 'body_verified': False}
                self.assertEqual(presentation.direction(stage, row), 'red')

    def test_saved_unverified_ceasefire_rows_render_green_without_claiming_body_verification(self):
        rows = [
            {
                'id': 'daaaa24132fd5fc5d15c',
                'title_original': 'Kremlin confirms Oleshky ceasefire, says working with Ukraine on evacuation timing',
                'title_ko': '크렘린은 Oleshky 휴전을 확인하고 대피시기에 대해 우크라이나와 협력하고 있다고 밝혔습니다.',
                'source': 'Reuters',
                'link': 'https://www.reuters.com/world/europe/kremlin-confirms-oleshky-ceasefire-says-working-with-ukraine-evacuation-timing-2026-10-23/',
                'tags': ['종전·협상'], 'rendered': True, 'body_checked': True,
                'body_verified': False, 'classification_color': '',
                'article_text_sha256': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
            },
            {
                'id': '3d8a691a4e8947180e4b',
                'title_original': '크렘린궁 "러시아·우크라이나군, 휴전 날짜 조율 중" - 블루밍비트',
                'title_ko': '크렘린궁 "러시아·우크라이나군, 휴전 날짜 조율 중" - 블루밍비트',
                'description': '크렘린궁 "러시아·우크라이나군, 휴전 날짜 조율 중" 블루밍비트',
                'source': '블루밍비트',
                'link': 'https://news.google.com/rss/articles/CBMiUEFVX3lxTE5qY0RERUhDQnZVLVlTWjZ5SGJvLWNvOXFJd0FOTjBScnVEMktqMTJGaEJwcHJHN2EyaUZYWVpJeXVzVGVneTI0M0NwYks0anVS?oc=5',
                'tags': ['종전·협상'], 'rendered': True, 'body_checked': True,
                'body_verified': False, 'classification_color': '',
                'article_text_sha256': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
            },
        ]
        semantic = [
            '<b>조회</b> 2026-10-24 00:54 KST',
            '🔴 <b>공격·타격·확전·압박</b>',
            '<b>핵심 변화</b>',
            '🔴 [속보] <b>1. Kremlin confirms Oleshky ceasefire, says working with Ukraine on evacuation timing</b>',
            '<a href="' + rows[0]['link'] + '">Reuters</a>',
            'RSS 입력 기준·본문 미확인',
            '🔴 [속보] <b>2. 크렘린궁 "러시아·우크라이나군, 휴전 날짜 조율 중" - 블루밍비트</b>',
            '<a href="' + rows[1]['link'] + '">블루밍비트</a>',
            '제목 기준·본문 미확인',
            '<b>투자 판정</b>',
            '- 기존 의미 단계',
        ]
        text, receipt = presentation.project(
            stage, '\n'.join(semantic), {'articles': rows}, {}, {})
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['classification_color'] for row in shown], ['green', 'green'])
        self.assertEqual([row['semantic_classification_color'] for row in shown], ['', ''])
        self.assertTrue(all(row['body_verified'] is False for row in shown))
        self.assertIn('🟢 <b>대화·협상·완화</b>', text)
        self.assertNotIn('🔴 <b>공격·타격·확전·압박</b>', text)
        self.assertIn('본문 미확인', text)
        self.assertIn('대화·협상·완화 관련:</b> 2건', text)

    def test_saved_starlink_speed_restriction_restoration_is_green_despite_background_attack_tags(self):
        row = json.loads((Path(__file__).parent/'test_fixtures/war_starlink_restriction_lift_40087506788.json').read_text(encoding='utf-8'))
        self.assertFalse(row['body_verified'])
        self.assertIn('확전', row['forced_tags'])
        self.assertIsNone(stage.non_military_kind(row))
        self.assertEqual(presentation.direction(stage, row), 'green')

        block = [
            '🔴 [신규] <b>1. ' + html.escape(row['title_original'], quote=False) + '</b>',
            '<a href="' + row['link'] + '">Axios 원문</a>',
            'RSS 입력 기준·본문 미확인',
        ]
        semantic_text = '\n'.join([
            '<b>전쟁·종전·재건 웹감시</b>',
            '🔴 <b>공격·타격·확전·압박</b>',
            '조회 2026-10-24 19:51 KST',
            '<b>핵심 변화</b>',
            *block,
            '<b>투자 판정</b>',
            '- 이전 분류 요약',
        ])
        text, receipt = presentation.project(stage, semantic_text, {'articles': [row]}, {}, {})
        projected = receipt['articles'][0]
        self.assertEqual(projected['classification_color'], 'green')
        self.assertFalse(projected['body_verified'])
        self.assertIn('🟢 [신규]', text)
        self.assertNotIn('🔴 [신규]', text)
        self.assertIn('RSS 입력 기준·본문 미확인', text)

    def test_separate_current_attack_keeps_red_when_restriction_is_lifted(self):
        row = {
            'title_original': 'Starlink speed restrictions lifted as Russia resumes attacks on Ukraine',
            'tags': ['종전·협상'],
            'body_verified': False,
        }
        self.assertEqual(presentation.direction(stage, row), 'red')

    def test_stage_proof_required_on_repeat(self):
        self.present()
        (self.folder/presentation.STAGE_EVIDENCE).unlink()
        with self.assertRaisesRegex(RuntimeError, 'missing verified event-stage proof'):
            self.presenter.verify_alert()

    def test_preserved_inline_stage_proof_survives_existing_artifact_allowlist(self):
        self.present()
        receipt = json.loads(self.watch.AUDIT.read_text(encoding='utf-8'))
        snapshot = receipt['semantic_snapshot']
        for key, filename in [('alert_utf8_base64', presentation.STAGE_ALERT),
                              ('evidence_utf8_base64', presentation.STAGE_EVIDENCE)]:
            self.assertEqual(base64.b64decode(snapshot[key], validate=True), (self.folder/filename).read_bytes())

    def test_attack_plan_hold_and_future_push_keep_distinct_directions(self):
        cases = (
            ('"네타냐후, 이란 대규모 폭격하려다 트럼프 반대에 보류" - 연합뉴스', 'green', '보류·반대'),
            ('네타냐후, 이란에 대한 대규모 공습 재개 추진 - Investing.com 한국어', 'red', '계획·추진'),
            ('"네타냐후, 이란 공격 재개 추진…트럼프는 반대" - 마켓인', 'red', '계획·추진'),
        )
        for title, color, label in cases:
            with self.subTest(title=title):
                row = {'title_original': title, 'title_ko': title}
                self.assertEqual(stage.non_military_kind(row), 'military_discussion')
                self.assertEqual(stage.final_color(row), 'yellow')
                self.assertEqual(presentation.direction(stage, row), color)
                self.assertIn(label, stage.topic_label(row))
                self.assertNotIn('호르무즈', stage.topic_label(row))

    def test_separate_actual_attack_wins_over_held_plan(self):
        for suffix in ('…러시아 공습했다', '…미국 미사일 발사'):
            row = {'title_original': '네타냐후, 이란 대규모 폭격하려다 트럼프 반대에 보류' + suffix}
            self.assertEqual(presentation.direction(stage, row), 'red')
        row = {'title_original': '네타냐후, 이란 공습 계획 보류…러시아 공습 재개 추진'}
        self.assertEqual(presentation.direction(stage, row), 'red')

    def test_attack_plan_denial_and_negated_hold(self):
        row = {'title_original': '네타냐후, 이란 공습 재개 추진 부인'}
        self.assertEqual(stage._attack_plan_status(stage._headline(row)), 'denied')
        self.assertEqual(presentation.direction(stage, row), 'green')
        self.assertIn('계획 부인', stage.topic_label(row))
        row = {'title_original': '네타냐후, 이란 공습 재개 추진 보류하지 않았다'}
        self.assertNotEqual(stage._attack_plan_status(stage._headline(row)), 'held')
        self.assertEqual(presentation.direction(stage, row), 'red')

    def test_latest_operating_saved_full_body_and_inline_proof(self):
        self.fixture = json.loads((Path(__file__).parent/'test_fixtures/war_two_color_hold_39550874373.json').read_text(encoding='utf-8'))
        (_, _, ids), text, receipt = self.present((0, 1, 2, 3))
        rows = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['classification_color'] for row in rows], ['red', 'green', 'red', 'red'])
        self.assertEqual([row['semantic_classification_color'] for row in rows], ['yellow'] * 4)
        self.assertEqual(len(ids), 4)
        self.assertNotIn('호르무즈', text)
        self.assertIn('공습·공격 계획 보류·반대', text)
        self.assertIn('종전 합의 촉구·압박', text)
        for row in rows:
            self.assertIn(html.escape(row['title_original']), text)
        snapshot = receipt['semantic_snapshot']
        self.assertEqual(presentation.digest(base64.b64decode(snapshot['alert_utf8_base64'])), receipt['semantic_proof']['alert_sha256'])
        self.assertEqual(presentation.digest(base64.b64decode(snapshot['evidence_utf8_base64'])), receipt['semantic_proof']['evidence_sha256'])
        self.presenter.verify_alert()

    def test_runtime_cleans_and_preserves_rejected_stage_proof(self):
        self.present()
        report = {'phase': 'parse_render_verify'}
        runtime._preserve_rejected(self.watch, report)
        roles = {row['role'] for row in report['rejected_artifacts']}
        self.assertEqual(roles, {'alert', 'pending', 'evidence', 'stage_alert', 'stage_evidence'})
        self.assertTrue(all(not row['verified'] for row in report['rejected_artifacts']))
        runtime._clean(self.watch)
        for filename in (presentation.STAGE_ALERT, presentation.STAGE_EVIDENCE):
            self.assertFalse((self.folder/filename).exists())
        runtime._clean_rejected(self.watch)
        self.assertFalse(any(self.folder.glob('war_peace_reconstruction_rejected_*')))

    def test_unrealized_attack_plan_after_opposition_is_held(self):
        for title in (
            '"네타냐후, 이란 대규모 공습 추진했지만…트럼프 반대에 실행 불발" - 뉴시스',
            '이스라엘, 최근 대규모 이란 공습 준비했다 불발…트럼프가 제동 - 뉴스1',
            '네타냐후, 이란 공습 추진했지만…트럼프 제동에 실행 불발',
        ):
            with self.subTest(title=title):
                row = {'title_original': title}
                self.assertEqual(stage._attack_plan_status(stage._headline(row)), 'held')
                self.assertEqual(stage.final_color(row), 'yellow')
                self.assertEqual(presentation.direction(stage, row), 'green')
                self.assertIn('계획 보류·반대', stage.topic_label(row))

    def test_unrealized_plan_does_not_hide_separate_action_or_plan(self):
        held = '네타냐후, 이란 공습 추진했지만…트럼프 반대에 실행 불발'
        for suffix in ('…러시아 공습했다', '…미국 미사일 발사', '…이스라엘 공습 재개 추진'):
            with self.subTest(suffix=suffix):
                self.assertEqual(presentation.direction(stage, {'title_original': held + suffix}), 'red')
        for title in ('네타냐후, 이란 공습 추진했지만 실행 불발은 부인',
                      '네타냐후, 이란 공습 준비했지만 실행 불발 가능성'):
            with self.subTest(title=title):
                self.assertNotEqual(stage._attack_plan_status(stage._headline({'title_original': title})), 'held')
                self.assertEqual(presentation.direction(stage, {'title_original': title}), 'red')

    def test_future_attack_question_has_explicit_actors_and_analysis_stage(self):
        title = '미국과 이스라엘은 선거 압력 속에서 이란에 대한 공습을 재개할 것인가? - Vietnam.vn'
        row = {'title_original': title, 'title_ko': title, 'tags': ['확전']}
        self.assertEqual(stage.non_military_kind(row), 'military_analysis')
        self.assertEqual(stage.final_color(row), 'yellow')
        self.assertEqual(presentation.direction(stage, row), 'red')
        self.assertEqual(stage.topic_label(row), '미국·이스라엘·이란 · 공습·공격 재개 가능성 해설')
        self.assertEqual(stage._headline_event_label(row, 'military_analysis'), '공습·공격 재개 가능성 해설')
        self.assertNotIn('호르무즈', stage.topic_label(row))

    def test_future_attack_question_keeps_separate_completed_action(self):
        question = '미국과 이스라엘은 이란 공습을 재개할 것인가?'
        for suffix in ('…러시아는 우크라이나를 공습했다', '…이란 미사일 발사', '…미국 공습 재개했다'):
            with self.subTest(suffix=suffix):
                row = {'title_original': question + suffix}
                self.assertIsNone(stage.non_military_kind(row))
                self.assertEqual(presentation.direction(stage, row), 'red')
        row = {'title_original': question + '…네타냐후 이란 공습 재개 추진'}
        self.assertEqual(stage.non_military_kind(row), 'military_discussion')
        self.assertIn('계획·추진', stage.topic_label(row))
        self.assertEqual(presentation.direction(stage, row), 'red')

    def test_latest_natural_saved_inputs_preserve_outcome_and_question(self):
        self.fixture = json.loads((Path(__file__).parent/'test_fixtures/war_held_plan_question_39578962304.json').read_text(encoding='utf-8'))
        (_, _, ids), text, receipt = self.present((0, 1, 2, 3))
        rows = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['classification_color'] for row in rows], ['green', 'green', 'red', 'green'])
        self.assertEqual(ids, [row['id'] for row in self.fixture['articles'][:4]])
        self.assertIn('보도시각 불일치', text)
        self.assertIn('실행 불발', text)
        self.assertIn('공습·공격 재개 가능성 해설', text)
        self.assertNotIn('호르무즈', text)
        self.assertNotIn('🟡', text)
        self.assertIn('관련:</b> 1건', text)
        self.assertIn('관련:</b> 3건', text)
        self.assertEqual(receipt['markets'], self.fixture['markets'])
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)
        self.presenter.verify_alert()

    def test_original_same_hash_wrong_natural_stage_is_rejected(self):
        fixture = json.loads((Path(__file__).parent/'test_fixtures/war_held_plan_question_39578962304.json').read_text(encoding='utf-8'))
        self.watch.ALERT.write_text(fixture['original_semantic_alert'], encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(fixture['original_semantic_evidence'], ensure_ascii=False), encoding='utf-8')
        ids = [row['id'] for row in fixture['articles'] if row.get('rendered')]
        self.watch.PENDING.write_text(json.dumps({'ids': ids}), encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
            self.presenter.verify_alert()

    def test_oil_export_growth_and_commercial_import_contract_are_market_reference(self):
        for title in ('이란 공격에도 안 멈췄다…걸프산 원유 수출량 오히려 늘어',
                      'Indian Oil to trim Middle East oil imports under annual deals amid Iran war'):
            with self.subTest(title=title):
                row = {'title_original': title, 'tags': ['확전'], 'signals_ko': ['old attack cache']}
                self.assertEqual(stage.non_military_kind(row), 'oil_market')
                self.assertEqual(stage.final_color(row), 'yellow')
                self.assertIsNone(presentation.direction(stage, row))
                self.assertNotIn('호르무즈', stage.topic_label(row))

    def test_labor_rights_report_has_only_headline_actors(self):
        row = {'title_original': '北 노동자들, 러시아 드론 공장서 노예 취급'}
        self.assertEqual(stage.non_military_kind(row), 'security_activity')
        self.assertEqual(stage.topic_label(row), '북한·러시아 · 노동·인권 침해 보도')
        self.assertEqual(stage._headline_event_label(row, 'security_activity'), '노동·인권 침해 보도')
        self.assertEqual(stage.final_color(row), 'yellow')
        self.assertEqual(presentation.direction(stage, row), 'red')

    def test_tanker_mine_collision_keeps_claim_quantity_and_subject(self):
        title = '미 중간선거 앞…이란 “호르무즈서 유조선 3척 기뢰 충돌” - 한겨레'
        row = {'title_original': title, 'title_ko': title}
        self.assertEqual(stage.topic_label(row), '이란·호르무즈 · 선박 기뢰 충돌 보도')
        self.assertEqual(stage.final_color(row), 'red')
        self.assertEqual(stage._display_headline(row), title)
        self.assertIn('3척', stage._display_headline(row))

    def test_market_or_labor_context_does_not_hide_separate_actual_attack(self):
        for title in ('걸프산 원유 수출량 늘어…이란 미사일 발사',
                      '北 노동자 강제노동 보도…러시아 공습했다',
                      'Indian Oil trims oil imports under annual deals…Russia attacked Ukraine'):
            with self.subTest(title=title):
                self.assertEqual(presentation.direction(stage, {'title_original': title}), 'red')

    def test_saved_push_market_references_remain_in_pending(self):
        self.fixture = json.loads((Path(__file__).parent/'test_fixtures/war_market_labor_39582589584.json').read_text(encoding='utf-8'))
        (_, _, ids), text, receipt = self.present((0, 4))
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        refs = [row for row in shown if row['display_section'] == 'market_reference']
        self.assertEqual({row['id'] for row in refs}, {'239e48f494707aea2549', '9fe2b8bad47ba85bafd0'})
        self.assertEqual(len(ids), 2)
        self.assertTrue(all(row['id'] in ids and row['classification_color'] is None for row in refs))
        self.assertIn('원유 교역·계약 보도', text)
        self.assertIn('Indian Oil to trim Middle East oil imports under annual deals amid Iran war', text)
        (_, _, all_ids), text, receipt = self.present(tuple(range(6)))
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual(all_ids, [row['id'] for row in shown])
        self.assertEqual(len(all_ids), len(set(all_ids)))
        self.assertIn('북한·러시아 · 노동·인권 침해 보도', text)
        self.assertIn('이란·호르무즈 · 선박 기뢰 충돌 보도', text)
        self.assertNotIn('원유 가격에 직접 반영', text)
        self.assertNotIn('이란·호르무즈 · 우크라이나·러시아', text)
        self.assertEqual(receipt['markets'], self.fixture['markets'])
        self.presenter.verify_alert()
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)

    def test_original_same_hash_market_labor_push_is_rejected(self):
        fixture = json.loads((Path(__file__).parent/'test_fixtures/war_market_labor_39582589584.json').read_text(encoding='utf-8'))
        self.watch.ALERT.write_text(fixture['original_semantic_alert'], encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(fixture['original_semantic_evidence'], ensure_ascii=False), encoding='utf-8')
        ids = [row['id'] for row in fixture['articles'] if row.get('rendered')]
        self.watch.PENDING.write_text(json.dumps({'ids': ids}), encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
            self.presenter.verify_alert()

    def test_peace_plan_delivery_with_named_recipient_is_dialogue(self):
        for title in ('美특사, 우크라 종전안 푸틴에 전달…러, 구금 미국인 석방 - 연합뉴스',
                      '미국 특사, 새 종전안 21일 푸틴에 전달',
                      'US envoy delivers peace plan to Putin'):
            with self.subTest(title=title):
                row={'title_original':title,'title_ko':title}
                self.assertEqual(stage.non_military_kind(row),'diplomatic_plan')
                self.assertEqual(stage.final_color(row),'yellow')
                self.assertEqual(presentation.direction(stage,row),'green')
                self.assertIn('종전안 논의·전달',stage.topic_label(row))
        row={'title_original':'美특사, 우크라 종전안 푸틴에 전달…러, 구금 미국인 석방'}
        self.assertEqual(stage.topic_label(row),'미국·우크라이나·러시아 · 종전안 논의·전달')

    def test_plan_delivery_denial_or_separate_attack_does_not_turn_green(self):
        for title in ('미국 특사, 종전안 푸틴에 전달 부인',
                      '미국 특사, 종전안 푸틴에 전달하지 않았다',
                      '美특사, 종전안 푸틴에 전달…러시아 공습했다'):
            with self.subTest(title=title):
                self.assertEqual(presentation.direction(stage,{'title_original':title,'title_ko':title}),'red')

    def test_latest_push_peace_plan_delivery_and_reference_preserved(self):
        self.fixture=json.loads((Path(__file__).parent/'test_fixtures/war_peace_plan_recipient_39584508384.json').read_text(encoding='utf-8'))
        (_,_,ids),text,receipt=self.present(tuple(range(len(self.fixture['articles']))))
        shown=[row for row in receipt['articles'] if row.get('rendered')]
        delivered=next(row for row in shown if row['id']=='a84a84da65087cece33e')
        self.assertEqual(delivered['classification_color'],'green')
        self.assertIn('미국·우크라이나·러시아 · 종전안 논의·전달',text)
        self.assertIn('러, 구금 미국인 석방',text)
        self.assertEqual(ids,[row['id'] for row in shown])
        self.assertEqual(receipt['markets'],self.fixture['markets'])
        self.assertTrue(any(row['display_section']=='market_reference' and row['classification_color'] is None for row in shown))
        self.presenter.verify_alert()
        self.assertEqual(self.watch.STATE.read_bytes(),self.state_before)

    def test_original_same_hash_peace_plan_push_rejected(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_peace_plan_recipient_39584508384.json').read_text(encoding='utf-8'))
        self.watch.ALERT.write_text(f['original_semantic_alert'],encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(f['original_semantic_evidence'],ensure_ascii=False),encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in f['articles'] if r['rendered']]}),encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
            self.presenter.verify_alert()

    def test_received_envoy_keeps_all_explicit_actors(self):
        title='러, 우크라 종전안 가져온 美 특사 접견...억류 미국인 1명 석방'
        row={'title_original':title,'title_ko':title}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_contact')
        self.assertEqual(stage.topic_label(row),'미국·우크라이나·러시아 · 외교 접촉 보도')
        self.assertEqual(presentation.direction(stage,row),'green')

    def test_possible_meeting_venue_not_added_as_participant(self):
        title='Putin, at talks with Witkoff, suggests he and Trump could meet in China'
        row={'title_original':title,'title_ko':title}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(stage.topic_label(row),'미국·러시아 · 회담 추진·논의')
        self.assertEqual(presentation.direction(stage,row),'green')
        row={'title_original':'Putin, Trump and Xi could meet in China'}
        self.assertIn('중국',stage.topic_label(row))
        row={'title_original':'Putin and Trump could not meet in China'}
        self.assertEqual(presentation.direction(stage,row),'red')
        row={'title_original':title+'…Russia attacked Ukraine'}
        self.assertEqual(presentation.direction(stage,row),'red')

    def test_saved_last_push_actor_and_venue_full_gate(self):
        self.fixture=json.loads((Path(__file__).parent/'test_fixtures/war_envoy_venue_39585466115.json').read_text(encoding='utf-8'))
        (_,_,ids),text,receipt=self.present(tuple(range(len(self.fixture['articles']))))
        self.assertIn('미국·우크라이나·러시아 · 외교 접촉 보도',text)
        self.assertIn('미국·러시아 · 회담 추진·논의',text)
        self.assertIn('억류 미국인 1명 석방',text)
        self.assertEqual(ids,[r['id'] for r in receipt['articles'] if r['rendered']])
        self.assertEqual(receipt['markets'],self.fixture['markets'])
        self.presenter.verify_alert()
        self.assertEqual(self.watch.STATE.read_bytes(),self.state_before)

    def test_original_same_hash_actor_and_venue_push_rejected(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_envoy_venue_39585466115.json').read_text(encoding='utf-8'))
        self.watch.ALERT.write_text(f['original_semantic_alert'],encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(f['original_semantic_evidence'],ensure_ascii=False),encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in f['articles'] if r['rendered']]}),encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
            self.presenter.verify_alert()

    def test_envoy_meeting_dialogue_preserves_explicit_actors(self):
        title="푸틴, 美특사 만나 우크라 종전 논의…'4년 억류' 미국인도 석방 - 뉴스1"
        row={'title_original':title,'title_ko':title}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_contact')
        self.assertEqual(stage.topic_label(row),'미국·우크라이나·러시아 · 외교 접촉 보도')
        self.assertEqual(presentation.direction(stage,row),'green')
        row={'title_original':title+'…러시아 미사일 발사했다'}
        self.assertEqual(presentation.direction(stage,row),'red')

    def test_saved_envoy_dialogue_full_body_gate(self):
        self.fixture=json.loads((Path(__file__).parent/'test_fixtures/war_envoy_dialogue_39587189116.json').read_text(encoding='utf-8'))
        (_,_,ids),text,receipt=self.present(tuple(range(len(self.fixture['articles']))))
        matched=[r for r in receipt['articles'] if r['rendered'] and '뉴스1' in r['title_original']]
        self.assertEqual(len(matched),1)
        self.assertEqual(matched[0]['classification_color'],'green')
        self.assertIn('미국·우크라이나·러시아 · 외교 접촉 보도',text)
        self.assertIn('4년 억류',text)
        self.assertEqual(ids,[r['id'] for r in receipt['articles'] if r['rendered']])
        self.presenter.verify_alert()
        self.assertEqual(self.watch.STATE.read_bytes(),self.state_before)

    def test_original_same_hash_envoy_dialogue_push_rejected(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_envoy_dialogue_39587189116.json').read_text(encoding='utf-8'))
        self.watch.ALERT.write_text(f['original_semantic_alert'],encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(f['original_semantic_evidence'],ensure_ascii=False),encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in f['articles'] if r['rendered']]}),encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
            self.presenter.verify_alert()

    def test_supply_exports_with_background_attacks_are_market_reference(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_supply_talk_stage_39619132712.json').read_text(encoding='utf-8'))
        row=f['articles'][0]
        self.assertEqual(stage.non_military_kind(row),'oil_market')
        self.assertIsNone(presentation.direction(stage,row))
        self.assertEqual(stage._display_headline(row),' '.join(row['title_original'].split()))
        self.assertIn('exceeded prewar levels',stage._display_headline(row))
        self.assertIn('despite continued attacks',stage._display_headline(row))
        self.assertNotIn('원유 물동량 회복',stage.topic_label(row))

    def test_talks_participation_willingness_and_denial_keep_their_stage(self):
        title='Russia is willing in principle to join new Ukraine peace talks in November, Kremlin says'
        row={'title_original':title,'title_ko':'러시아는 11월 평화 회담에 참여할 의사가 있다고 밝혔다'}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(stage.topic_label(row),'우크라이나·러시아 · 협상 참여 의향')
        self.assertEqual(stage._display_headline(row),title)
        self.assertEqual(presentation.direction(stage,row),'green')
        row['title_original']=title.replace('is willing','is not willing')
        self.assertEqual(stage.non_military_kind(row),'diplomatic_position')
        self.assertIn('협상 참여 의향 부인',stage.topic_label(row))
        self.assertEqual(presentation.direction(stage,row),'red')

    def test_talks_resumption_request_and_spaced_peace_plan_keep_named_actors(self):
        title='위트코프, 푸틴에 우크라 3자 종전협상 재개 요청…억류 미국인 석방 - 마켓인'
        row={'title_original':title,'title_ko':title}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(stage.topic_label(row),'미국·우크라이나·러시아 · 협상 재개 요청')
        self.assertEqual(presentation.direction(stage,row),'green')
        row={'title_original':'미 특사, 푸틴에 러·우 종전 구상 전달…3자 회담 재개 논의 - 경향신문'}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(stage.topic_label(row),'미국·우크라이나·러시아 · 종전안 논의·전달')
        self.assertEqual(presentation.direction(stage,row),'green')
        row={'title_original':title.replace('재개 요청','재개 요청하지 않았다')}
        self.assertEqual(presentation.direction(stage,row),'red')

    def test_supply_or_talks_stage_does_not_hide_separate_actual_action(self):
        for title in ('Middle East oil exports exceeded prewar levels…Russia attacked Ukraine',
                      'Russia is willing in principle to join Ukraine peace talks…Russia attacked Ukraine',
                      '미 특사, 푸틴에 러·우 종전 구상 전달…러시아 미사일 발사했다',
                      '위트코프, 종전협상 재개 요청…러시아 공습했다'):
            with self.subTest(title=title):
                self.assertEqual(presentation.direction(stage,{'title_original':title}),'red')

    def test_saved_natural_supply_and_talks_full_gate(self):
        self.fixture=json.loads((Path(__file__).parent/'test_fixtures/war_supply_talk_stage_39619132712.json').read_text(encoding='utf-8'))
        (_,_,ids),text,receipt=self.present(tuple(range(len(self.fixture['articles']))))
        shown=[r for r in receipt['articles'] if r['rendered']]
        self.assertEqual(ids,['a33dae0cda0efb8ed8e2','539d309243dda80c2b2f','b592bb744ced3c857bb1','bbc4899366754465f5d3'])
        self.assertEqual([r['classification_color'] for r in shown],[None,'green','green','green'])
        self.assertEqual(shown[0]['display_section'],'market_reference')
        self.assertIn('exceeded prewar levels',text)
        self.assertIn('despite continued attacks',text)
        self.assertIn('협상 참여 의향',text)
        self.assertIn('협상 재개 요청',text)
        self.assertIn('미국·우크라이나·러시아 · 종전안 논의·전달',text)
        self.assertNotIn('실물물동량',text)
        self.assertNotIn('🟡',text)
        self.assertEqual(receipt['markets'],self.fixture['markets'])
        self.assertEqual(next(r for r in receipt['articles'] if not r['rendered'])['render_withheld'],'origin_publication_stale_or_future')
        self.presenter.verify_alert()
        self.assertEqual(self.watch.STATE.read_bytes(),self.state_before)

    def test_original_natural_wrong_supply_body_is_still_rejected(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_supply_talk_stage_39619132712.json').read_text(encoding='utf-8'))
        self.watch.ALERT.write_text(f['original_semantic_alert'],encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(f['original_semantic_evidence'],ensure_ascii=False),encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in f['articles'] if r['rendered']]}),encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError,'WAR_ALERT_QUALITY_GATE|WAR_INTEGRITY_GATE'):
            self.presenter.verify_alert()

    def test_election_war_policy_outlook_preserves_stage_and_explicit_actors(self):
        title="Israel's election may change its leader, but not Iran war policy"
        row={'title_original':title,'title_ko':'이스라엘 선거 전망'}
        self.assertEqual(stage.non_military_kind(row),'military_analysis')
        self.assertEqual(stage.final_color(row),'yellow')
        self.assertEqual(stage.topic_label(row),'이스라엘·이란 · 선거·전쟁 정책 전망')
        self.assertEqual(stage._display_headline(row),title)
        self.assertEqual(presentation.direction(stage,row),'red')
        row['title_original']=title+'…Russia attacked Ukraine'
        self.assertIsNone(stage.non_military_kind(row))
        self.assertEqual(presentation.direction(stage,row),'red')

    def test_sabotage_threat_preserves_warning_source_and_target(self):
        title="Germany's military warns of 'significant' Russian sabotage threat"
        row={'title_original':title,'title_ko':title}
        self.assertEqual(stage.non_military_kind(row),'security_activity')
        self.assertEqual(stage.topic_label(row),'독일·러시아 · 파괴공작 관련 보도')
        self.assertEqual(stage.final_color(row),'yellow')
        self.assertEqual(presentation.direction(stage,row),'red')
        self.assertEqual(stage._display_headline(row),title)

    def test_saved_policy_outlook_push_full_gate_keeps_four_selected_sources(self):
        self.fixture=json.loads((Path(__file__).parent/'test_fixtures/war_policy_outlook_39622466859.json').read_text(encoding='utf-8'))
        (_,_,ids),text,receipt=self.present(tuple(range(len(self.fixture['articles']))))
        shown=[r for r in receipt['articles'] if r['rendered']]
        self.assertEqual(ids,['a33dae0cda0efb8ed8e2','b592bb744ced3c857bb1','ae77a16e6fe0613bbdef','72af9f939d0987b42be6'])
        self.assertEqual([r['classification_color'] for r in shown],[None,'green','red','red'])
        self.assertEqual([r['semantic_classification_color'] for r in shown],['yellow']*4)
        self.assertIn('독일·러시아 · 파괴공작 관련 보도',text)
        self.assertIn('이스라엘·이란 · 선거·전쟁 정책 전망',text)
        self.assertIn(html.escape("Israel's election may change its leader, but not Iran war policy"),text)
        self.assertNotIn('이란·호르무즈',text)
        self.assertNotIn('🟡',text)
        self.assertEqual(receipt['markets'],self.fixture['markets'])
        self.presenter.verify_alert()
        self.assertEqual(self.watch.STATE.read_bytes(),self.state_before)

    def test_same_hash_original_policy_outlook_and_actor_omission_rejected(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_policy_outlook_39622466859.json').read_text(encoding='utf-8'))
        self.watch.ALERT.write_text(f['original_semantic_alert'],encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(f['original_semantic_evidence'],ensure_ascii=False),encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in f['articles'] if r['rendered']]}),encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
            self.presenter.verify_alert()

    def test_conditional_diplomacy_keeps_the_separate_war_choice_warning(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_policy_outlook_39622466859.json').read_text(encoding='utf-8'))['natural_cases']['39657556910']
        row=next(x for x in f['articles'] if x['id']=='c770c0f5e083fd6ae47d')
        self.assertEqual(stage.non_military_kind(row),'military_statement')
        self.assertEqual(stage.topic_label(row),'미국·이란 · 조건부 외교 의향·전쟁 선택 경고')
        self.assertEqual(stage._display_headline(row),' '.join(row['title_original'].split()))
        self.assertEqual(presentation.direction(stage,row),'red')
        self.assertIn('BUT IF US CHOOSES WAR',stage._display_headline(row))
        row=copy.deepcopy(row);row['title_original']=row['title_original'].split('\n')[0]
        self.assertEqual(stage.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(presentation.direction(stage,row),'green')
        row['title_original']=row['title_original'].replace('IS PREPARED','IS NOT PREPARED')
        self.assertEqual(presentation.direction(stage,row),'red')

    def test_shipping_sanctions_and_houthi_claim_do_not_invent_geographic_actors(self):
        row={'title_original':'US sanctions Greece-, Panama-based law firm over aid to Iranian shipping'}
        self.assertEqual(stage.topic_label(row),'미국·이란·그리스·파나마 · 해운 지원 제재')
        self.assertEqual(stage._display_headline(row),row['title_original'])
        self.assertEqual(presentation.direction(stage,row),'red')
        title='후티 반군은 적의 작전 지휘 센터를 공격했다고 주장했습니다. - Vietnam.vn'
        row={'title_original':title}
        self.assertEqual(stage.topic_label(row),'후티 · 공격 주장 보도')
        self.assertEqual(stage._display_headline(row),title)
        self.assertEqual(presentation.direction(stage,row),'red')

    def test_resumption_agreement_preparation_and_venue_possibility_are_not_held_talks(self):
        cases=(('푸틴, 美·우크라와 3자 종전협상 재개 동의…11월 개최 추진 - 마켓인','미국·우크라이나·러시아 · 협상 재개 동의·개최 추진'),
               ('젤렌스키 “현재 전선에서 휴전 가능”…푸틴도 3자 종전협상 재개 동의 - 한겨레','우크라이나·러시아 · 협상 재개 동의'),
               ('러시아 "우크라 종전 협상, 내달 중순 UAE 아부다비 개최 가능성" - 뉴스1','우크라이나·러시아 · 협상 개최 가능성'),
               ('美·中·러 사상 첫 3자 정상회담 가시화… 크렘린궁 “APEC 계기 준비 착수” - 조선비즈 - Chosunbiz','미국·중국·러시아 · 회담 준비·개최 추진'),
               ('"다음달 푸틴·트럼프·시진핑 3자회담 준비 중"','미국·중국·러시아 · 회담 준비·개최 추진'))
        for title,topic in cases:
            with self.subTest(title=title):
                row={'title_original':title,'title_ko':title}
                self.assertEqual(stage.non_military_kind(row),'diplomatic_plan')
                self.assertEqual(stage.topic_label(row),topic)
                self.assertEqual(presentation.direction(stage,row),'green')
                self.assertEqual(stage._display_headline(row),title)
                self.assertEqual(presentation.direction(stage,{'title_original':title+'…러시아 미사일 발사했다'}),'red')

    def test_saved_natural_two_runs_keep_selected_sources_and_full_stage_gate(self):
        fixture=json.loads((Path(__file__).parent/'test_fixtures/war_policy_outlook_39622466859.json').read_text(encoding='utf-8'))
        for wid in ('39657556910','39685268322'):
            with self.subTest(run=wid):
                self.fixture=fixture['natural_cases'][wid]
                (_,_,ids),text,receipt=self.present(tuple(range(len(self.fixture['articles']))))
                self.assertEqual(ids,[r['id'] for r in self.fixture['articles'] if r['rendered']])
                self.assertEqual(receipt['markets'],self.fixture['markets'])
                self.assertNotIn('이란·호르무즈',text)
                self.assertNotIn('사우디·후티',text)
                self.assertNotIn('🟡',text)
                if wid=='39657556910':
                    self.assertIn('조건부 외교 의향·전쟁 선택 경고',text)
                    self.assertIn('BUT IF US CHOOSES WAR',text)
                    self.assertIn('미국·이란·그리스·파나마 · 해운 지원 제재',text)
                else:
                    self.assertIn('미국·중국·러시아 · 회담 준비·개최 추진',text)
                self.presenter.verify_alert()
                self.assertEqual(self.watch.STATE.read_bytes(),self.state_before)

    def test_same_hash_actual_natural_omissions_are_rejected(self):
        fixture=json.loads((Path(__file__).parent/'test_fixtures/war_policy_outlook_39622466859.json').read_text(encoding='utf-8'))
        for wid in ('39657556910','39685268322'):
            with self.subTest(run=wid):
                f=fixture['natural_cases'][wid]
                self.watch.ALERT.write_text(f['original_semantic_alert'],encoding='utf-8')
                self.watch.AUDIT.write_text(json.dumps(f['original_semantic_evidence'],ensure_ascii=False),encoding='utf-8')
                self.watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in f['articles'] if r['rendered']]}),encoding='utf-8')
                with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
                    self.presenter.verify_alert()

    def test_named_settlement_discussion_keeps_outlook_and_explicit_actors(self):
        title='트럼프 푸틴과 논의…우크라이나 종전, 어느 때보다 가까워 - 아주경제'
        row={'title_original':title,'title_ko':title}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(stage.topic_label(row),'미국·우크라이나·러시아 · 종전 논의·전망')
        self.assertEqual(stage._display_headline(row),title)
        self.assertEqual(presentation.direction(stage,row),'green')
        self.assertEqual(presentation.direction(stage,{'title_original':title+'…러시아 미사일 발사했다'}),'red')
        row={'title_original':title.replace('논의','논의하지 않았다')}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_position')
        self.assertEqual(presentation.direction(stage,row),'red')
        self.assertIn('종전 논의 부인',stage.topic_label(row))

    def test_saudi_airport_attack_casualties_do_not_impute_houthi_actor(self):
        title='Saudi civil aviation says one killed, eight injured in attack on King Fahd airport'
        row={'title_original':title,'title_ko':'사우디 공항 피격 사상자 보도'}
        self.assertEqual(stage.topic_label(row),'사우디 · 공항 공격·피해 보도')
        self.assertEqual(stage._display_headline(row),title)
        self.assertEqual(presentation.direction(stage,row),'red')
        self.assertNotIn('후티',stage.topic_label(row))
        row={'title_original':'후티, 사우디 공항 공격으로 1명 사망·8명 부상'}
        self.assertEqual(stage.topic_label(row),'사우디·후티 · 공항 공격·피해 보도')

    def test_saved_settlement_airport_push_full_gate(self):
        self.fixture=json.loads((Path(__file__).parent/'test_fixtures/war_settlement_airport_39689493215.json').read_text(encoding='utf-8'))
        (_,_,ids),text,receipt=self.present(tuple(range(len(self.fixture['articles']))))
        self.assertEqual(ids,['25e193a1aa21821b85fb','610fee7b2f1c5296019a'])
        self.assertEqual([r['classification_color'] for r in receipt['articles'] if r['rendered']],['green','red'])
        self.assertIn('미국·우크라이나·러시아 · 종전 논의·전망',text)
        self.assertIn('사우디 · 공항 공격·피해 보도',text)
        self.assertIn('one killed, eight injured',text)
        self.assertNotIn('후티',text)
        self.assertNotIn('🟡',text)
        self.assertEqual(receipt['markets'],self.fixture['markets'])
        self.presenter.verify_alert()
        self.assertEqual(self.watch.STATE.read_bytes(),self.state_before)

    def test_same_hash_wrong_settlement_color_and_assumed_airport_actor_rejected(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_settlement_airport_39689493215.json').read_text(encoding='utf-8'))
        self.watch.ALERT.write_text(f['original_semantic_alert'],encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(f['original_semantic_evidence'],ensure_ascii=False),encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in f['articles'] if r['rendered']]}),encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
            self.presenter.verify_alert()

    def test_detainee_release_easing_retains_explicit_us_russia_and_outlook(self):
        title='푸틴, 트럼프 요청에 억류 미국인 석방…트럼프 “종전 가장 가까운 시점” - 아시아투데이'
        row={'title_original':title,'title_ko':title}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_statement')
        self.assertEqual(stage.topic_label(row),'미국·러시아 · 억류자 석방·완화 보도')
        self.assertEqual(presentation.direction(stage,row),'green')
        self.assertEqual(stage._display_headline(row),title)
        self.assertEqual(presentation.direction(stage,{'title_original':title+'…러시아 미사일 발사했다'}),'red')
        self.assertEqual(presentation.direction(stage,{'title_original':title.replace('석방','석방하지 않았다')}),'red')
        row={'title_original':title.replace('석방','석방 검토')}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_plan')
        self.assertIn('석방 계획·논의',stage.topic_label(row))

    def test_named_persian_gulf_hormuz_ships_do_not_add_iran(self):
        title='페르시아만과 호르무즈 해협서 유조선 2척 피격 - VOA 한국어 홈페이지'
        row={'title_original':title,'title_ko':title}
        self.assertEqual(stage.topic_label(row),'페르시아만·호르무즈 · 선박 피격 보도')
        self.assertEqual(presentation.direction(stage,row),'red')
        self.assertEqual(stage._display_headline(row),title)
        self.assertNotIn('이란',stage.topic_label(row))

    def test_actual_release_maritime_four_full_gate_and_selection(self):
        self.fixture=json.loads((Path(__file__).parent/'test_fixtures/war_release_maritime_39690928966.json').read_text(encoding='utf-8'))
        (_,_,ids),text,receipt=self.present(tuple(range(len(self.fixture['articles']))))
        shown=[r for r in receipt['articles'] if r['rendered']]
        self.assertEqual([r['classification_color'] for r in shown],['red','green','red','green'])
        self.assertEqual(ids,[r['id'] for r in self.fixture['articles'] if r['rendered']])
        self.assertIn('미국·러시아 · 억류자 석방·완화 보도',text)
        self.assertIn('페르시아만·호르무즈 · 선박 피격 보도',text)
        self.assertNotIn('이란',text)
        self.assertIn('유조선 2척',text)
        self.assertIn('종전 가장 가까운 시점',text)
        self.assertEqual(receipt['markets'],self.fixture['markets'])
        self.presenter.verify_alert()
        self.assertEqual(self.watch.STATE.read_bytes(),self.state_before)

    def test_same_hash_release_red_and_invented_geography_rejected(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_release_maritime_39690928966.json').read_text(encoding='utf-8'))
        self.watch.ALERT.write_text(f['original_semantic_alert'],encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(f['original_semantic_evidence'],ensure_ascii=False),encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in f['articles'] if r['rendered']]}),encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
            self.presenter.verify_alert()

    def test_english_strike_plan_retains_actors_reported_stage_and_source_text(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_strike_preparation_39701551356.json').read_text(encoding='utf-8'))
        row=f['articles'][0]
        self.assertEqual(stage.non_military_kind(row),'military_discussion')
        self.assertEqual(stage._attack_plan_status(stage._headline(row)),'planned')
        self.assertEqual(stage.topic_label(row),'미국·이스라엘·이란 · 공습·공격 계획·추진')
        self.assertEqual(stage._display_headline(row),' '.join(row['title_original'].split()))
        self.assertEqual(presentation.direction(stage,row),'red')
        self.assertIn('November 3',stage._display_headline(row))
        self.assertIn('reportedly',stage._display_headline(row))

    def test_english_attack_plan_denial_and_separate_actual_action(self):
        for title in ('U.S. and Israel do not plan new Iran strikes after midterms',
                      'U.S. and Israel deny plans for renewed attacks on Iran'):
            with self.subTest(title=title):
                row={'title_original':title}
                self.assertEqual(stage._attack_plan_status(stage._headline(row)),'denied')
                self.assertEqual(stage.non_military_kind(row),'military_discussion')
                self.assertEqual(presentation.direction(stage,row),'green')
                self.assertEqual(stage._display_headline(row),title)
        title='U.S. and Israel do not plan new Iran strikes; Russia launched attacks on Ukraine'
        self.assertIsNone(stage.non_military_kind({'title_original':title}))
        self.assertEqual(presentation.direction(stage,{'title_original':title}),'red')
        self.assertIsNone(stage._attack_plan_status('U.S. plans new energy imports after attacks'))

    def test_us_ukraine_russia_abbreviations_and_resumption_readiness_stage(self):
        cases=(('푸틴, 미·우크라와 종전협상 재개 동의…11월 개최 가능성 - 신아일보','미국·우크라이나·러시아 · 협상 재개 동의'),
               ('미·러·우, 3자 정상회담 열리나…러시아 "협상 재개 준비 됐다" - 동행미디어 시대','미국·우크라이나·러시아 · 협상 재개 준비'))
        for title,topic in cases:
            with self.subTest(title=title):
                row={'title_original':title}
                self.assertEqual(stage.non_military_kind(row),'diplomatic_plan')
                self.assertEqual(stage.topic_label(row),topic)
                self.assertEqual(presentation.direction(stage,row),'green')
                self.assertEqual(stage._display_headline(row),title)
                self.assertEqual(presentation.direction(stage,{'title_original':title+'…러시아 미사일 발사했다'}),'red')
        row={'title_original':'미·러·우, 러시아 "협상 재개 준비되지 않았다"'}
        self.assertEqual(stage.non_military_kind(row),'diplomatic_position')
        self.assertEqual(stage.topic_label(row),'미국·우크라이나·러시아 · 협상 재개 준비 부인')
        self.assertEqual(presentation.direction(stage,row),'red')

    def test_saved_strike_preparation_natural_full_gate_and_selection(self):
        self.fixture=json.loads((Path(__file__).parent/'test_fixtures/war_strike_preparation_39701551356.json').read_text(encoding='utf-8'))
        (_,_,ids),text,receipt=self.present(tuple(range(len(self.fixture['articles']))))
        shown=[r for r in receipt['articles'] if r['rendered']]
        self.assertEqual(ids,[r['id'] for r in self.fixture['articles'] if r['rendered']])
        self.assertEqual([r['classification_color'] for r in shown],['red','green','green','green'])
        self.assertIn('미국·이스라엘·이란 · 공습·공격 계획·추진',text)
        self.assertIn('미국·우크라이나·러시아 · 협상 재개 준비',text)
        self.assertIn(html.escape(' '.join(shown[0]['title_original'].split())),text)
        self.assertNotIn('후속 협상 실무 의제',text)
        self.assertNotIn('이란·호르무즈',text)
        self.assertNotIn('🟡',text)
        self.assertEqual(receipt['markets'],self.fixture['markets'])
        self.assertEqual(receipt['market_source_status'],self.fixture['market_source_status'])
        self.assertTrue(all(not r.get('signals_ko') for r in shown))
        self.assertEqual(self.watch.STATE.read_bytes(),self.state_before)
        self.presenter.verify_alert()

    def test_same_hash_actual_strike_cache_and_preparation_omission_rejected(self):
        f=json.loads((Path(__file__).parent/'test_fixtures/war_strike_preparation_39701551356.json').read_text(encoding='utf-8'))
        self.watch.ALERT.write_text(f['original_semantic_alert'],encoding='utf-8')
        self.watch.AUDIT.write_text(json.dumps(f['original_semantic_evidence'],ensure_ascii=False),encoding='utf-8')
        self.watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in f['articles'] if r['rendered']]}),encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
            self.presenter.verify_alert()

    def test_production_entry_installs_directional_final_gate(self):
        original = stage.runner.verify_alert
        def entry():
            self.assertIsInstance(stage.runner.verify_alert.__self__, presentation.Presenter)
            return 0
        with patch.object(stage.previous, 'main', side_effect=entry):
            try:
                self.assertEqual(stage.main(), 0)
                presentation.install(stage)
                self.assertIs(stage.runner.verify_alert.__self__, stage._two_color_presenter)
            finally:
                stage.runner.verify_alert = original
        self.assertEqual(self.watch.STATE.read_bytes(), self.state_before)


class IranNoStrikeProjectionTests(unittest.TestCase):
    def test_no_rush_titles_are_not_red_in_final_two_color(self):
        for title in (
            "트럼프 대통령, 이란 공습 서두르지 않겠다고 단언",
            "중간선거 후 공습 부인한 트럼프…호르무즈 재개방 조건 내건 이란(종합)",
        ):
            with self.subTest(title=title):
                row = {'title': title, 'title_original': title, 'title_ko': title,
                       'source': '신아일보', 'tags': ['확전'], 'score': 98}
                self.assertEqual(presentation.direction(stage, row), 'green')

    def test_oil_price_fall_on_peace_hopes_is_reference_not_attack(self):
        title = "미국-이란 종전 외교적 해결 기대감에 유가 큰 폭 하락"
        row = {'title': title, 'title_original': title, 'title_ko': title,
               'source': '에너지플랫폼뉴스', 'tags': ['확전'], 'score': 95}
        self.assertIsNone(presentation.direction(stage, row))

    def test_oil_price_plunge_on_possible_talks_is_reference(self):
        title = "고개 든 미ㆍ이란 협상 재개 가능성⋯국제유가, 7%대 급락 [종합]"
        row = {'title': title, 'title_original': title, 'title_ko': title,
               'source': '이투데이', 'tags': ['종전·협상'], 'score': 90}
        self.assertIsNone(presentation.direction(stage, row))

    def test_actual_separate_attack_remains_red(self):
        title = "트럼프, 이란 공습 서두르지 않겠다 밝혔지만 동시에 미군이 이란 시설 공격을 감행"
        row = {'title': title, 'title_original': title, 'title_ko': title,
               'source': '통신사', 'tags': ['확전'], 'score': 100}
        self.assertEqual(presentation.direction(stage, row), 'red')


class Run813AttackDuringTalksTests(unittest.TestCase):
    def test_saved_publisher_headline_is_attack_not_diplomatic_contact(self):
        # Run 42346222868 sent this body-verified publisher headline in green.
        title = '美, 종전 협상 중 또 이란 공습 …"게슘섬 방공시설 무력화" - 경북도민일보'
        row = {'title_original': title, 'title_ko': title, 'description': title,
               'source': '경북도민일보', 'tags': ['외교 접촉 보도'],
               'body_verified': True, 'classification_color': 'green',
               'non_military_kind': 'diplomatic_contact'}
        self.assertEqual([m.group() for m in stage._military_actions(title.lower())],
                         ['또 이란 공습'])
        self.assertIsNone(stage.non_military_kind(row))
        self.assertEqual(stage.final_color(row), 'red')
        self.assertEqual(presentation.direction(stage, row), 'red')

        # Replay the saved discovery fields as a newly scored item.  The ZIP
        # keeps a body hash, so this validates classification without
        # claiming to have re-fetched the publisher body.
        fresh = {key: value for key, value in row.items()
                 if key not in ('tags', 'classification_color', 'non_military_kind')}
        fresh['published'] = 'Sat, 07 Nov 2026 13:28:15 +0900'
        at = dt.datetime.fromisoformat('2026-11-07T15:17:54+09:00')
        score, tags = stage.score_item(fresh, at)
        self.assertEqual(score, 12)
        self.assertIn('확전', tags)
        self.assertNotIn('외교 접촉 보도', tags)
        fresh['tags'] = tags
        self.assertNotIn('외교 접촉 보도', stage.topic_label(fresh))
        self.assertEqual(presentation.direction(stage, fresh), 'red')

    def test_speculative_or_stopped_strike_is_not_a_completed_action(self):
        for title in ('美, 종전 협상 중 또 이란 공습할까?',
                      '美, 종전 협상 중 또 이란 공습 가능성',
                      '美, 종전 협상 중 또 이란 공습을 중단'):
            with self.subTest(title=title):
                self.assertEqual(stage._military_actions(title.lower()), [])


class Run820AttackAheadOfTalksTests(unittest.TestCase):
    def test_saved_title_only_attack_intensification_is_red(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run820_saved_attack_ahead_talks_42417723619.json')
                             .read_text(encoding='utf-8'))
        row = fixture['article']
        self.assertEqual(fixture['provenance']['zip_sha256'],
                         '03d69f975137e14783eba96f4950c15288198930ae449445d81b6a95037d8638')
        self.assertEqual(row['id'], 'e5856589c729cd7a2a56')
        self.assertEqual(row['title_original'],
                         '러시아, 종전 협상 앞두고 우크라이나 공격 강화 - VOA 한국어 홈페이지')
        self.assertFalse(row['body_verified'])
        self.assertEqual(row['publication_basis'], 'discovery_feed')
        self.assertEqual(row['classification_color'], 'green')  # Actual run #820 send.

        fresh = {key: copy.deepcopy(value) for key, value in row.items()
                 if key not in ('tags', 'score', 'classification_color',
                                'semantic_classification_color', 'rendered')}
        at = dt.datetime.fromisoformat('2026-11-08T06:52:17+09:00')
        self.assertEqual(stage.non_military_kind(fresh), 'military_report')
        score, tags = stage.score_item(fresh, at)
        self.assertGreater(score, 0)
        self.assertEqual(tags, ['공격 강화 보도'])
        fresh['tags'] = tags
        self.assertEqual(stage._primary_topic(fresh), '우크라이나·러시아 · 공격 강화 보도')
        self.assertEqual(presentation.direction(stage, fresh), 'red')
        semantic = stage.build_alert([fresh], [], at)
        receipt = evidence.alert_receipt([fresh], [], at, semantic, {})
        text, projected = presentation.project(stage, semantic, receipt, {}, {})
        self.assertIn('🔴 [신규] <b>1. 우크라이나·러시아 · 공격 강화 보도</b>', text)
        self.assertIn('제목 기준·본문 미확인', text)
        self.assertEqual(projected['articles'][0]['classification_color'], 'red')

    def test_planned_or_speculative_attack_intensification_is_not_reported_action(self):
        titles = (
            '러시아, 종전 협상 앞두고 우크라이나 공격 강화 계획',
            '러시아, 종전 협상 앞두고 우크라이나 공격 강화를 검토',
            '러시아, 종전 협상 앞두고 우크라이나 공격 강화 가능성',
            '러시아, 종전 협상 앞두고 우크라이나 공격 강화 우려',
            '러시아, 종전 협상 앞두고 우크라이나 공격 강화 안 한다',
            '러시아, 종전 협상 앞두고 우크라이나 공격 강화 중단',
        )
        for title in titles:
            with self.subTest(title=title):
                self.assertFalse(stage._reported_attack_escalation(title.lower()))


class Run820StrikeLinkDenialTests(unittest.TestCase):
    def test_saved_title_only_denial_is_unconfirmed_reference(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run820_saved_strike_denial_42417723619.json')
                             .read_text(encoding='utf-8'))
        row = fixture['article']
        self.assertEqual(fixture['provenance']['zip_sha256'],
                         '03d69f975137e14783eba96f4950c15288198930ae449445d81b6a95037d8638')
        self.assertEqual(row['id'], 'd35454940e8c149aa92b')
        self.assertIn('EXPLOSIONS HEARD ON QESHM ISLAND NOT RELATED TO MISSILE STRIKES',
                      row['title_original'])
        self.assertFalse(row['body_verified'])
        self.assertEqual(row['tags'], ['확전'])  # Actual run #820 classification.
        self.assertEqual(row['classification_color'], 'red')

        fresh = {key: copy.deepcopy(value) for key, value in row.items()
                 if key not in ('tags', 'score', 'classification_color',
                                'semantic_classification_color', 'rendered', 'signals_ko')}
        at = dt.datetime.fromisoformat('2026-11-08T06:52:17+09:00')
        self.assertEqual(stage.non_military_kind(fresh), 'unconfirmed_explosion')
        score, tags = stage.score_item(fresh, at)
        self.assertGreater(score, 0)
        self.assertEqual(tags, ['폭발음 보도·공격 원인 미확인'])
        fresh['tags'] = tags
        self.assertEqual(stage.final_color(fresh), 'yellow')
        self.assertIsNone(presentation.direction(stage, fresh))
        semantic = stage.build_alert([fresh], [], at)
        receipt = evidence.alert_receipt([fresh], [], at, semantic, {})
        text, projected = presentation.project(stage, semantic, receipt, {}, {})
        self.assertIn('<b>참고 1. 폭발음 원인 미확인</b>', text)
        self.assertIn('RSS 입력 기준·본문 미확인', text)
        self.assertNotIn('🔴 [신규] <b>1.', text)
        self.assertIsNone(projected['articles'][0]['classification_color'])

    def test_separate_actual_strike_does_not_inherit_denial(self):
        title = ('EXPLOSIONS HEARD ON QESHM ISLAND NOT RELATED TO MISSILE STRIKES; '
                 'AIRSTRIKE HITS NEARBY PORT')
        row = {'title_original': title, 'body_verified': False}
        self.assertFalse(stage._title_only_unconfirmed_explosion(row))
        self.assertEqual(presentation.direction(stage, row), 'red')


class Run824PendingIranDecisionTests(unittest.TestCase):
    def test_saved_undecided_war_option_is_reference(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run824_saved_pending_iran_decision_42451024874.json')
                             .read_text(encoding='utf-8'))
        row = fixture['article']
        self.assertEqual(fixture['provenance']['zip_sha256'],
                         'd3505d792646ea6f3f8c8050c0ad6bed69669185bd7f80b09a2bf4cc0c64d742')
        self.assertEqual(row['id'], '2b922e16bf78d4337329')
        self.assertIn('밴스는 협상, 헤그세스는 공습…트럼프 이란전 결단 임박',
                      row['title_original'])
        self.assertFalse(row['body_verified'])
        self.assertEqual(row['tags'], ['확전'])  # Actual run #824 classification.
        self.assertEqual(row['classification_color'], 'red')

        fresh = {key: copy.deepcopy(value) for key, value in row.items()
                 if key not in ('tags', 'score', 'classification_color',
                                'semantic_classification_color', 'rendered', 'signals_ko')}
        at = dt.datetime.fromisoformat('2026-11-08T14:32:25+09:00')
        self.assertEqual(stage.non_military_kind(fresh), 'military_analysis')
        score, tags = stage.score_item(fresh, at)
        self.assertGreater(score, 0)
        self.assertEqual(tags, ['이란전 결단 전망'])
        fresh['tags'] = tags
        self.assertEqual(stage.final_color(fresh), 'yellow')
        self.assertIsNone(presentation.direction(stage, fresh))
        semantic = stage.build_alert([fresh], [], at)
        receipt = evidence.alert_receipt([fresh], [], at, semantic, {})
        text, projected = presentation.project(stage, semantic, receipt, {}, {})
        self.assertIn('이란전 결단 전망', text)
        self.assertIn('본문 미확인', text)
        self.assertNotIn('🔴 [신규] <b>1.', text)
        self.assertIsNone(projected['articles'][0]['classification_color'])

    def test_separate_current_strike_keeps_risk(self):
        title = ('밴스는 협상, 헤그세스는 공습…트럼프 이란전 결단 임박; '
                 '미군이 이란을 공습했다')
        row = {'title_original': title, 'body_verified': False}
        self.assertFalse(stage._pending_iran_war_decision_outlook(title.lower()))
        self.assertEqual(presentation.direction(stage, row), 'red')
        verified = {'title_original': '밴스는 협상, 헤그세스는 공습…트럼프 이란전 결단 임박',
                    'body_verified': True}
        self.assertNotEqual(stage.non_military_kind(verified), 'military_analysis')


class Run826ElectionIranOptionsTests(unittest.TestCase):
    def test_four_saved_staff_debate_headlines_are_neutral_outlook(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run826_saved_iran_options_42451661639.json')
                             .read_text(encoding='utf-8'))
        self.assertEqual(fixture['provenance']['zip_sha256'],
                         '7811ed6d0953cc7d7a53f10d7ad52572a3f02d3b968895933193ac83f0306124')
        rows = fixture['articles']
        self.assertEqual(len(rows), 4)
        self.assertEqual([row['classification_color'] for row in rows], ['red'] * 4)
        at = dt.datetime.fromisoformat('2026-11-08T14:42:08+09:00')
        fresh_rows = []
        for row in rows:
            with self.subTest(article_id=row['id']):
                fresh = {key: copy.deepcopy(value) for key, value in row.items()
                         if key not in ('tags', 'score', 'classification_color',
                                        'semantic_classification_color', 'rendered', 'signals_ko')}
                self.assertTrue(stage._election_iran_war_staff_options(
                    stage._headline(fresh)))
                self.assertEqual(stage.non_military_kind(fresh), 'military_analysis')
                score, tags = stage.score_item(fresh, at)
                self.assertGreater(score, 0)
                self.assertEqual(tags, ['이란전 선택·참모진 이견'])
                fresh['tags'] = tags
                self.assertEqual(stage.final_color(fresh), 'yellow')
                self.assertIsNone(presentation.direction(stage, fresh))
                fresh_rows.append(fresh)
        semantic = stage.build_alert(fresh_rows, [], at)
        receipt = evidence.alert_receipt(fresh_rows, [], at, semantic, {})
        text, projected = presentation.project(stage, semantic, receipt, {}, {})
        self.assertEqual(text.count('이란전 선택·참모진 이견</b>'), 4)
        self.assertNotIn('🔴 [신규] <b>', text)
        self.assertEqual([row['classification_color'] for row in projected['articles']],
                         [None] * 4)

    def test_separate_reported_action_is_not_staff_options(self):
        base = '중간선거 후 이란전 고심…트럼프 참모들 협상 vs 공습 대립'
        for title in (base + '; 미군이 이란을 공습했다',
                      base + '; 미군이 이란 공습을 재개',
                      base + '; 미국이 새 제재를 부과'):
            with self.subTest(title=title):
                self.assertFalse(stage._election_iran_war_staff_options(title.lower()))


class Run817EnergyMissileUseTests(unittest.TestCase):
    def test_saved_publisher_attack_claim_is_red_at_both_stages(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run817_saved_energy_missile_use_42399686297.json')
                             .read_text(encoding='utf-8'))
        row = fixture['article']
        self.assertEqual(
            fixture['provenance']['zip_sha256'],
            'f901f6917dbaeb8611c6dea57b72159d2c8a4ce3e20727602b72d324335df450')
        self.assertEqual(row['id'], 'b29c5de3f75215ee4a00')
        self.assertEqual(
            row['title_original'],
            '젤렌스키 "러, 우크라 에너지 시설 타격에 북한제 KN-23 미사일 사용"')
        self.assertIn('러시아가 자국 에너지 시설을 공격하는 데 북한제 탄도미사일을 사용했다고 주장했다',
                      row['description'])
        self.assertEqual(row['classification_color'], 'green')  # Actual run #817 send.
        self.assertEqual(row['semantic_classification_color'], 'yellow')
        self.assertTrue(row['body_verified'])
        self.assertEqual(stage.final_color(row), 'red')
        self.assertEqual(presentation.direction(stage, row), 'red')

        # Rescore the saved publisher input without carrying forward its old
        # presentation decision. The original article body is not in the ZIP.
        fresh = {key: copy.deepcopy(value) for key, value in row.items()
                 if key not in ('tags', 'score', 'classification_color',
                                'semantic_classification_color', 'rendered')}
        at = dt.datetime.fromisoformat('2026-11-08T03:08:35+09:00')
        score, tags = stage.score_item(fresh, at)
        self.assertGreater(score, 0)
        self.assertIn('에너지 시설 공격 보도', tags)
        fresh['tags'] = tags
        self.assertEqual(stage.final_color(fresh), 'red')
        self.assertEqual(presentation.direction(stage, fresh), 'red')

    def test_plan_question_and_denial_do_not_become_completed_strikes(self):
        prefix = '젤렌스키 "러, 우크라 에너지 시설 타격에 북한제 KN-23 미사일 사용'
        for title in (prefix + ' 검토"', prefix + ' 가능성"',
                      prefix + '할 계획"', prefix + '하지 않았다고 부인"',
                      prefix + '했다는 주장 부인"', prefix + '?"'):
            with self.subTest(title=title):
                self.assertFalse(stage._reported_energy_facility_missile_use(title.lower()))


class Run801SavedInputTests(unittest.TestCase):
    def test_reported_deal_review_and_election_commentary_keep_their_stages(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run801_saved_semantic_snapshot_42088307800.json')
                             .read_text(encoding='utf-8'))
        snapshot = fixture['semantic_snapshot']
        proof = fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])
        self.assertEqual(fixture['observed_delivered_colors'], ['red'] * 4)

        text, receipt = presentation.project(
            stage, alert_bytes.decode('utf-8'), json.loads(evidence_bytes),
            proof, snapshot)
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['id'] for row in shown], fixture['selected_ids'])
        self.assertEqual([row['classification_color'] for row in shown],
                         ['red', 'green', None, 'red'])
        self.assertEqual(shown[2]['display_section'], 'context_reference')
        self.assertIn('🟢 <b>대화·협상·완화</b>', text)
        self.assertIn('<b>배경·시장 참고</b>', text)
        self.assertNotEqual(receipt['alert_sha256'],
                            fixture['observed_delivered_alert_sha256'])


class Run803RejectedInputTests(unittest.TestCase):
    def test_pending_decision_and_mediator_review_do_not_bypass_quality_gate(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run803_rejected_alert_42131474397.json')
                             .read_text(encoding='utf-8'))
        original = fixture['rejected_alert']
        self.assertEqual(hashlib.sha256(original.encode('utf-8')).hexdigest(),
                         fixture['rejected_alert_sha256'])
        rows = fixture['selected_rows']
        self.assertEqual([row['id'] for row in rows],
                         ['ffb70a81e815e9affa6f', '9e15753f20f3aea7d279',
                          'ff7d919eafae79fdcc0b', 'cc50dc1373fb830ae9d8'])
        self.assertEqual([stage.final_color(row) for row in rows],
                         fixture['expected_stage_colors'])
        self.assertEqual([presentation.direction(stage, row) for row in rows],
                         fixture['expected_two_color'])

        with tempfile.TemporaryDirectory() as folder:
            alert = Path(folder) / 'alert.txt'
            with patch.object(quality_guard.watch, 'ALERT', alert), \
                    patch.object(quality_guard, '_orig_verify_alert', return_value=None):
                alert.write_text(original, encoding='utf-8')
                with self.assertRaisesRegex(RuntimeError, 'WAR_OCT04_QUALITY_GATE'):
                    quality_guard.verify_alert(test_mode=False)
                corrected = original.replace(
                    '🔴 [속보] <b>1.', '🟡 [속보] <b>1.', 1).replace(
                    '🔴 [신규] <b>3.', '🟢 [신규] <b>3.', 1)
                alert.write_text(corrected, encoding='utf-8')
                quality_guard.verify_alert(test_mode=False)


class Run831SavedSemanticTests(unittest.TestCase):
    def test_actual_sent_policy_options_replay_and_fresh_title_scoring(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run831_saved_semantic_snapshot_42459155624.json')
                             .read_text(encoding='utf-8'))
        self.assertEqual(fixture['provenance']['zip_sha256'],
                         'fa122ccb858e71c34050e3bc2a33184a37f24427add3a90c5f2f4ac87dc7d3fc')
        self.assertEqual(fixture['provenance']['telegram_message_id'], 424)
        self.assertEqual(fixture['observed_delivered_colors'], ['red', 'green', 'red', 'red'])
        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])

        text, receipt = presentation.project(stage, alert_bytes.decode('utf-8'),
                                             json.loads(evidence_bytes), proof, snapshot)
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['id'] for row in shown], fixture['selected_ids'])
        self.assertEqual([row['classification_color'] for row in shown],
                         [None, 'green', None, 'red'])
        self.assertEqual([shown[i]['display_section'] for i in (0, 2)],
                         ['context_reference', 'context_reference'])
        self.assertIn('이란전 대응 방안·정책 이견', text)
        self.assertNotEqual(receipt['alert_sha256'],
                            fixture['provenance']['observed_delivered_alert_sha256'])

        queried = dt.datetime.fromisoformat('2026-11-08T16:33:00+09:00')
        for index in (0, 2):
            prior = fixture['selected_rows'][index]
            with self.subTest(id=prior['id']):
                fresh = {key: copy.deepcopy(value) for key, value in prior.items()
                         if key not in ('tags', 'score', 'classification_color',
                                        'semantic_classification_color', 'rendered', 'signals_ko')}
                self.assertFalse(fresh['body_verified'])
                score, tags = stage.score_item(fresh, queried)
                self.assertGreater(score, 0)
                self.assertEqual(stage.non_military_kind(fresh), 'military_analysis')
                self.assertEqual(tags, ['이란전 대응 방안·정책 이견'])
                fresh['tags'] = tags
                self.assertEqual(stage.final_color(fresh), 'yellow')
                self.assertIsNone(presentation.direction(stage, fresh))

        strike = fixture['selected_rows'][3]
        self.assertFalse(stage._iran_war_policy_options_headline(stage._headline(strike)))
        self.assertEqual(presentation.direction(stage, strike), 'red')

    def test_separate_executed_strike_is_not_policy_context(self):
        title = ('이란전 놓고 세 갈래 대립…종전협상, 군사작전 재개, 경제압박 강화; '
                 '한편 미군이 이란 공습을 실시했다')
        self.assertFalse(stage._iran_war_policy_options_headline(title))
        self.assertEqual(presentation.direction(stage, {'title_original': title}), 'red')


class Run829SavedSemanticTests(unittest.TestCase):
    def test_actual_sent_mislabels_replay_and_fresh_title_scoring(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run829_saved_semantic_snapshot_42457812096.json')
                             .read_text(encoding='utf-8'))
        self.assertEqual(fixture['provenance']['zip_sha256'],
                         '6ef4753ed9fe8785693a5ede108982df8e91b650be3cb5db351be44bef5ab361')
        self.assertEqual(fixture['provenance']['telegram_message_id'], 423)
        self.assertEqual(fixture['observed_delivered_colors'],
                         ['red', 'green', 'green', 'green'])
        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])

        text, receipt = presentation.project(stage, alert_bytes.decode('utf-8'),
                                             json.loads(evidence_bytes), proof, snapshot)
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['id'] for row in shown], fixture['selected_ids'])
        self.assertEqual([row['classification_color'] for row in shown],
                         [None, 'green', 'red', 'red'])
        self.assertEqual(shown[0]['display_section'], 'market_reference')
        self.assertIn('<b>참고 1. 폭발음 원인 미확인</b>', text)
        self.assertNotEqual(receipt['alert_sha256'],
                            fixture['provenance']['observed_delivered_alert_sha256'])

        queried = dt.datetime.fromisoformat('2026-11-08T16:14:00+09:00')
        expected = [('unconfirmed_explosion', '폭발음 보도·공격 원인 미확인', None),
                    ('diplomatic_appeal', '종전협상 요구', 'green'),
                    ('diplomatic_position', '협상 제동 보도', 'red'),
                    ('diplomatic_position', '협상 양보 요구·압박', 'red')]
        for prior, (kind, tag, color) in zip(fixture['selected_rows'], expected):
            with self.subTest(id=prior['id']):
                fresh = {key: copy.deepcopy(value) for key, value in prior.items()
                         if key not in ('tags', 'score', 'classification_color',
                                        'semantic_classification_color', 'rendered', 'signals_ko')}
                self.assertFalse(fresh['body_verified'])
                score, tags = stage.score_item(fresh, queried)
                self.assertGreater(score, 0)
                self.assertEqual(stage.non_military_kind(fresh), kind)
                self.assertEqual(tags, [tag])
                fresh['tags'] = tags
                self.assertEqual(presentation.direction(stage, fresh), color)

    def test_negations_and_separate_strike_keep_their_meaning(self):
        self.assertFalse(stage._negotiation_obstruction_headline('종전 협상에 제동을 걸지 않겠다'))
        self.assertFalse(stage._negotiation_concession_pressure_headline('종전협상서 양보 요구 철회'))
        self.assertFalse(stage._negotiation_obstruction_headline('이란 공습 계획에 제동'))
        strike = {'title_original': '이란 남부에서 폭발음…미사일 공격으로 시설 피격',
                  'body_verified': False}
        self.assertFalse(stage._title_only_unconfirmed_explosion(strike))
        self.assertEqual(presentation.direction(stage, strike), 'red')


class Run834SavedSemanticTests(unittest.TestCase):
    def test_sent_policy_cards_replay_as_context_without_changing_attack_reports(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run834_saved_semantic_snapshot_42489418887.json')
                             .read_text(encoding='utf-8'))
        self.assertEqual(fixture['provenance']['telegram_message_id'], 426)
        self.assertEqual(fixture['observed_delivered_colors'], ['red'] * 4)
        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])

        text, receipt = presentation.project(stage, alert_bytes.decode('utf-8'),
                                             json.loads(evidence_bytes), proof, snapshot)
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['id'] for row in shown], fixture['selected_ids'])
        self.assertEqual([row['classification_color'] for row in shown],
                         ['red', None, 'red', 'red'])
        self.assertEqual(shown[1]['display_section'], 'context_reference')
        self.assertFalse(shown[1]['body_verified'])
        self.assertIn('이란전 대응 방안·정책 이견', text)
        self.assertIn('부분 확인 전쟁 상황 알림 · 원천 216/227', text)
        self.assertNotEqual(receipt['alert_sha256'],
                            fixture['provenance']['observed_delivered_alert_sha256'])

        card = shown[1]
        self.assertEqual(stage.non_military_kind(card), 'military_analysis')
        self.assertIsNone(presentation.direction(stage, card))
        fresh = {key: copy.deepcopy(value) for key, value in card.items()
                 if key not in ('tags', 'score', 'classification_color',
                                'semantic_classification_color', 'rendered',
                                'signals_ko', 'display_section')}
        score, tags = stage.score_item(
            fresh, dt.datetime.fromisoformat('2026-11-08T23:23:36+09:00'))
        self.assertGreater(score, 0)
        self.assertEqual(tags, ['이란전 대응 방안·정책 이견'])
        self.assertEqual(stage.topic_label(fresh),
                         '전쟁·외교 · 이란전 대응 방안·정책 이견')
        self.assertEqual(stage.final_color(fresh), 'yellow')
        separate = card['title_original'] + '; 한편 미군이 이란을 공습했다'
        self.assertFalse(stage._iran_war_policy_options_headline(separate.lower()))
        self.assertEqual(presentation.direction(stage, {'title_original': separate}), 'red')
        blockade = card['title_original'] + '; 한편 미군이 이란 해상 봉쇄를 개시했다'
        self.assertFalse(stage._iran_war_policy_options_headline(blockade.lower()))
        self.assertEqual(presentation.direction(stage, {'title_original': blockade}), 'red')


class Run837SavedHeadlineTests(unittest.TestCase):
    def test_historical_attack_in_gaza_plan_is_not_new_escalation(self):
        # Run 42512428632 carried an Oct. 7 history sentence in its RSS
        # description. The dated sentence must not override the new headline.
        row = {
            'title_original': 'Scoop: Trump asked Netanyahu to move on Gaza peace plan in post-election call',
            'title_ko': '트럼프가 네타냐후에게 가자 평화 계획 추진을 요청',
            'description': ('The ceasefire released hostages taken during the Oct. 7, 2023 attacks. '
                            'Reconstruction would only begin after verified disarmament.'),
            'source': 'Axios',
            'published': 'Sun, 08 Nov 2026 17:59:28 +0000',
            'body_verified': False,
        }
        observed = dt.datetime.fromisoformat('2026-11-09T03:57:50+09:00')
        score, tags = stage.score_item(copy.deepcopy(row), observed)
        self.assertGreater(score, 0)
        self.assertIn('종전·협상', tags)
        self.assertNotIn('확전', tags)
        self.assertEqual(stage.topic_label(dict(row, tags=tags)), '이스라엘·가자')

        separate_attack = copy.deepcopy(row)
        separate_attack['description'] += ' Israeli forces attacked Gaza overnight.'
        self.assertIn('확전', stage.score_item(separate_attack, observed)[1])

    def test_conditional_no_renewed_war_is_green_unless_attack_is_separate(self):
        title = ("TRUMP ON IRAN: 'HIGHLY UNLIKELY' WILL ORDER US BACK TO WAR "
                 'WITH IRAN IF TALKS CONTINUE TO PROGRESS')
        self.assertEqual(presentation.direction(stage, {
            'title_original': title, 'body_verified': False}), 'green')
        for attack in ('; separately US forces struck Iran',
                       '; 한편 미군이 이란을 공습했다'):
            with self.subTest(attack=attack):
                self.assertEqual(presentation.direction(stage, {
                    'title_original': title + attack, 'body_verified': False}), 'red')


class Run839SavedSemanticTests(unittest.TestCase):
    def test_sent_unknown_blast_and_low_reattack_titles_replay_without_false_red(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run839_saved_semantic_snapshot_42528186503.json')
                             .read_text(encoding='utf-8'))
        self.assertEqual(fixture['provenance']['telegram_message_id'], 427)
        self.assertEqual(fixture['observed_delivered_colors'], ['red'] * 4)
        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])

        text, receipt = presentation.project(stage, alert_bytes.decode('utf-8'),
                                             json.loads(evidence_bytes), proof, snapshot)
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['id'] for row in shown], fixture['selected_ids'])
        self.assertEqual([row['classification_color'] for row in shown],
                         [None, None, 'red', 'green'])
        self.assertEqual([row['display_section'] for row in shown[:2]],
                         ['context_reference', 'context_reference'])
        self.assertIn('폭발 원인 미확정', text)
        self.assertIn('낮은 재공격 가능성 발언·폭발음 원인 미확인', text)
        self.assertIn('원인 미확정 폭발음·조건부 발언은 실제 공격·완화 행동을 입증하지 않음', text)
        self.assertIn('부분 확인 전쟁 상황 알림 · 원천 216/227', text)
        self.assertNotIn('🟡', text)
        self.assertNotEqual(receipt['alert_sha256'],
                            fixture['provenance']['observed_delivered_alert_sha256'])

        for idx in (0, 1, 3):
            separate = copy.deepcopy(shown[idx])
            separate['title_original'] += '; 한편 미군이 이란을 공습했다'
            self.assertEqual(presentation.direction(stage, separate), 'red')


class Run842SavedSemanticTests(unittest.TestCase):
    def test_conditional_no_further_strikes_and_impeachment_replay(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run842_saved_semantic_snapshot_42531763532.json')
                             .read_text(encoding='utf-8'))
        self.assertEqual(fixture['provenance']['telegram_message_id'], 429)
        self.assertEqual(fixture['observed_delivered_colors'], ['red'] * 3)
        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])

        semantic_rows = json.loads(evidence_bytes)['articles']
        no_strike = next(row for row in semantic_rows
                         if '추가 공습 없을 것' in row['title_original'])
        self.assertTrue(stage._iran_attack_restraint_statement(no_strike))
        self.assertEqual(stage.non_military_kind(no_strike), 'military_position')
        self.assertEqual(stage.final_color(no_strike), 'yellow')
        text, receipt = presentation.project(stage, alert_bytes.decode('utf-8'),
                                             json.loads(evidence_bytes), proof, snapshot)
        shown = [row for row in receipt['articles'] if row.get('rendered')]
        self.assertEqual([row['id'] for row in shown], fixture['selected_ids'])
        self.assertEqual([row['classification_color'] for row in shown],
                         ['red', 'green', None])
        self.assertEqual(shown[2]['display_section'], 'context_reference')
        self.assertIn('이란과 강력한 합의 이뤄지면 추가 공습 없을 것',
                      html.unescape(text))
        self.assertIn('미국 전쟁장관 탄핵 논의', text)
        self.assertIn('부분 확인 전쟁 상황 알림 · 원천 216/227', text)
        self.assertNotEqual(receipt['alert_sha256'],
                            fixture['provenance']['observed_delivered_alert_sha256'])

        for row in (shown[1], shown[2]):
            separate = copy.deepcopy(row)
            separate['title_original'] += '; 한편 미군이 이란을 공습했다'
            self.assertEqual(presentation.direction(stage, separate), 'red')


class Run848PoliticalCeasefireQuestionTests(unittest.TestCase):
    def test_saved_question_is_context_without_erasing_current_actions(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run848_political_ceasefire_question_42595658342.json')
                             .read_text(encoding='utf-8'))
        provenance, saved = fixture['provenance'], fixture['article']
        self.assertEqual(provenance['zip_sha256'],
                         'e534ce7fbaa97a59371ba7c768106a386e7e95f30d06225a442b8b2a360c2ab4')
        self.assertEqual(provenance['telegram_message_id'], 433)
        self.assertEqual(provenance['observed_delivered_color'], 'red')
        self.assertEqual(saved['semantic_classification_color'], 'green')
        self.assertEqual(saved['article_text_sha256'],
                         provenance['operating_article_text_sha256'])
        self.assertTrue(provenance['later_refetch_body_hash_matched'])
        self.assertFalse(provenance['operating_http_bytes_archived'])

        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])
        text, projected = presentation.project(stage, alert_bytes.decode('utf-8'),
                                               json.loads(evidence_bytes), proof, snapshot)
        target = next(row for row in projected['articles']
                      if row['id'] == saved['id'])
        self.assertIsNone(target['classification_color'])
        self.assertEqual(target['display_section'], 'context_reference')
        self.assertIn('민주당 의회가 종전 앞당길까', text)
        self.assertIn('<b>참고 1.', text)
        self.assertNotIn('🔴 [신규]', text)
        self.assertEqual([row['classification_color'] for row in projected['articles']
                          if row.get('rendered')], [None, 'green', None, 'green'])

        for title, expected in (
            ('美 민주당 의회가 종전 앞당길까…미군이 이란을 공습했다', 'red'),
            ('미 민주당 의회가 종전 앞당길까…미·이란 회담 재개 합의', 'green'),
        ):
            with self.subTest(title=title):
                row = {'title_original': title, 'body_verified': False}
                self.assertEqual(presentation.direction(stage, row), expected)


class Run850AirstrikeRestraintSignalTests(unittest.TestCase):
    def test_saved_title_only_restraint_signal_is_not_escalation(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run850_airstrike_restraint_signal_42603233123.json')
                             .read_text(encoding='utf-8'))
        provenance, saved = fixture['provenance'], fixture['article']
        self.assertEqual(provenance['zip_sha256'],
                         '57b1e01e1e481c35be280d8f0b51ed4e87bf5dd0e6aa879608cef4f541f3e205')
        self.assertEqual(provenance['telegram_message_id'], 434)
        self.assertEqual(provenance['observed_delivered_color'], 'red')
        self.assertFalse(saved['body_verified'])
        self.assertEqual(saved['publication_basis'], 'discovery_feed')
        self.assertEqual(saved['article_text_sha256'], hashlib.sha256(b'').hexdigest())

        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])
        original = json.loads(evidence_bytes)
        original_row = next(row for row in original['articles'] if row['id'] == saved['id'])
        self.assertEqual(original_row['classification_color'], 'red')
        self.assertTrue(stage._iran_attack_restraint_statement(original_row))
        self.assertEqual(stage.non_military_kind(original_row), 'military_position')
        self.assertEqual(stage.final_color(original_row), 'yellow')
        now = dt.datetime.fromisoformat(original['queried_at_kst'])
        score, tags = stage.score_item(original_row, now)
        self.assertGreater(score, 0)
        self.assertNotIn('확전', tags)
        self.assertIn('군사 개입·철수 입장', tags)

        text, projected = presentation.project(stage, alert_bytes.decode('utf-8'),
                                               original, proof, snapshot)
        target = next(row for row in projected['articles'] if row['id'] == saved['id'])
        self.assertEqual(target['classification_color'], 'green')
        self.assertEqual(target['semantic_classification_color'], 'red')
        self.assertEqual(target['display_section'], 'core')
        self.assertIn('공습을 제한할 것이라는 신호', text)
        self.assertIn('제목 기준·본문 미확인', text)
        self.assertNotEqual(projected['alert_sha256'],
                            provenance['observed_delivered_alert_sha256'])

        separate = copy.deepcopy(original_row)
        separate['title_original'] += '; 한편 미군이 이란을 공습했다'
        self.assertFalse(stage._iran_attack_restraint_statement(separate))
        self.assertEqual(presentation.direction(stage, separate), 'red')
        denial = copy.deepcopy(original_row)
        denial['title_original'] += '는 보도는 허위라고 부인했다'
        self.assertFalse(stage._iran_attack_restraint_statement(denial))


class Run854NuclearTalksSignalTests(unittest.TestCase):
    def test_saved_sent_false_red_replays_as_reported_diplomacy(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run854_nuclear_talks_42690647940.json')
                             .read_text(encoding='utf-8'))
        provenance, saved = fixture['provenance'], fixture['article']
        self.assertEqual(provenance['telegram_message_id'], 436)
        self.assertEqual(provenance['observed_delivered_color'], 'red')
        self.assertFalse(provenance['source_coverage_complete'])
        self.assertFalse(saved['body_verified'])
        self.assertEqual(saved['publication_basis'], 'discovery_feed')

        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])
        original = json.loads(evidence_bytes)
        original_row = next(row for row in original['articles'] if row['id'] == saved['id'])
        self.assertEqual(original_row['classification_color'], '')
        self.assertEqual(stage.non_military_kind(original_row), 'diplomatic_contact')
        self.assertEqual(stage.final_color(original_row), 'yellow')
        self.assertEqual(stage.topic_label(original_row), '미국·이란 · 핵 회담 재개 보도')
        self.assertEqual(presentation.direction(stage, original_row), 'green')

        text, projected = presentation.project(stage, alert_bytes.decode('utf-8'),
                                               original, proof, snapshot)
        target = next(row for row in projected['articles'] if row['id'] == saved['id'])
        self.assertEqual(target['classification_color'], 'green')
        self.assertEqual(target['semantic_classification_color'], '')
        self.assertIn('🟢 [신규] <b>1. 미국·이란 · 핵 회담 재개 보도</b>', text)
        self.assertNotIn('이란·호르무즈', text.split('🟢 [신규] <b>2.', 1)[0])
        self.assertIn('RSS 입력 기준·본문 미확인', text)
        self.assertNotEqual(projected['alert_sha256'],
                            provenance['observed_delivered_alert_sha256'])

    def test_denial_or_separate_strike_does_not_turn_green(self):
        base = {'title_original': 'US-IRAN NUCLEAR TALKS REPORTEDLY REVIVED',
                'body_verified': False}
        denied = dict(base, title_original='US-IRAN NUCLEAR TALKS NOT REVIVED')
        attacked = dict(base, title_original=base['title_original']
                        + '; US attacked Iran today')
        self.assertNotEqual(stage.non_military_kind(denied), 'diplomatic_contact')
        self.assertNotEqual(presentation.direction(stage, denied), 'green')
        self.assertNotEqual(stage.non_military_kind(attacked), 'diplomatic_contact')
        self.assertEqual(presentation.direction(stage, attacked), 'red')


class Run854AirstrikeRestraintPossibilityTests(unittest.TestCase):
    def test_saved_sent_possibility_replays_as_conditional_easing(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run854_airstrike_restraint_possibility_42690647940.json')
                             .read_text(encoding='utf-8'))
        provenance, saved = fixture['provenance'], fixture['article']
        self.assertEqual(provenance['telegram_message_id'], 436)
        self.assertEqual(provenance['observed_delivered_color'], 'red')
        self.assertFalse(saved['body_verified'])
        self.assertEqual(saved['classification_color'], 'red')
        self.assertEqual(saved['semantic_classification_color'], 'yellow')

        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])
        original = json.loads(evidence_bytes)
        original_row = next(row for row in original['articles'] if row['id'] == saved['id'])
        self.assertEqual(original_row['classification_color'], 'yellow')
        self.assertTrue(stage._iran_attack_restraint_statement(original_row))
        self.assertEqual(stage.non_military_kind(original_row), 'military_position')
        self.assertEqual(stage.topic_label(original_row), '미국·이란 · 공습 제한 가능성 시사')
        self.assertEqual(presentation.direction(stage, original_row), 'green')

        text, projected = presentation.project(stage, alert_bytes.decode('utf-8'),
                                               original, proof, snapshot)
        target = next(row for row in projected['articles'] if row['id'] == saved['id'])
        self.assertEqual(target['classification_color'], 'green')
        self.assertEqual(target['semantic_classification_color'], 'yellow')
        self.assertIn('🟢 [신규] <b>3. 미국·이란 · 공습 제한 가능성 시사</b>', text)
        self.assertIn('공습 제한 가능성 시사', text)
        self.assertIn('제목 기준·본문 미확인', text)
        self.assertNotEqual(projected['alert_sha256'],
                            provenance['observed_delivered_alert_sha256'])

    def test_denial_or_separate_current_strike_blocks_easing(self):
        title = '미국, 이란에 대한 공습 제한 가능성 시사'
        denied = {'title_original': title + '했다는 보도를 부인', 'body_verified': False}
        attacked = {'title_original': title + '; 한편 미군이 이란을 공습했다',
                    'body_verified': False}
        self.assertFalse(stage._iran_attack_restraint_statement(denied))
        self.assertNotEqual(presentation.direction(stage, denied), 'green')
        self.assertFalse(stage._iran_attack_restraint_statement(attacked))
        self.assertEqual(presentation.direction(stage, attacked), 'red')


class Run856DiplomacyAndStalemateTests(unittest.TestCase):
    def _replay(self, slug, article_id):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / f'war_run856_{slug}_42711323558.json')
                             .read_text(encoding='utf-8'))
        self.assertEqual(fixture['provenance']['telegram_message_id'], 437)
        self.assertEqual(fixture['article']['classification_color'], 'red')
        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])
        original = json.loads(evidence_bytes)
        row = next(row for row in original['articles'] if row['id'] == article_id)
        text, projected = presentation.project(stage, alert_bytes.decode('utf-8'),
                                               original, proof, snapshot)
        target = next(row for row in projected['articles'] if row['id'] == article_id)
        self.assertNotEqual(projected['alert_sha256'],
                            fixture['provenance']['observed_delivered_alert_sha256'])
        return row, target, text

    def test_saved_qatar_us_meeting_is_reported_diplomatic_contact(self):
        row, target, text = self._replay('qatar_iran_talks', '27fb05307ed11cd04cf7')
        self.assertFalse(row['body_verified'])
        self.assertEqual(stage.non_military_kind(row), 'diplomatic_contact')
        self.assertEqual(stage.topic_label(row), '카타르·미국 · 이란 협상 논의 보도')
        self.assertEqual(presentation.direction(stage, row), 'green')
        self.assertEqual(target['classification_color'], 'green')
        self.assertIn('🟢 [신규] <b>1. 카타르·미국 · 이란 협상 논의 보도</b>', text)
        self.assertNotIn('이란·호르무즈', text.split('🟢 [신규] <b>2.', 1)[0])
        self.assertIn('RSS 입력 기준·본문 미확인', text)

    def test_saved_ambiguous_order_is_context_without_direction(self):
        row, target, text = self._replay('iran_no_war_no_peace', '78a832477ee92c567732')
        self.assertTrue(row['body_verified'])
        self.assertEqual(stage.non_military_kind(row), 'diplomatic_position')
        self.assertEqual(stage.topic_label(row), '이란 · 전쟁·평화 교착 종식 지시')
        scored = copy.deepcopy(row)
        score, tags = stage.score_item(
            scored, dt.datetime.fromisoformat('2026-11-10T07:24:00+09:00'))
        self.assertGreater(score, 0)
        self.assertEqual(tags, ['전쟁·평화 교착 종식 지시'])
        self.assertIsNone(presentation.direction(stage, row))
        self.assertIsNone(target['classification_color'])
        self.assertEqual(target['display_section'], 'context_reference')
        self.assertIn('<b>참고 1. 이란 · 전쟁·평화 교착 종식 지시</b>', text)
        self.assertNotIn('이란·호르무즈', text)

    def test_separate_current_attack_retains_red(self):
        qatar = {'title_original': 'QATAR PRIME MINISTER: MET WITH TRUMP AND VANCE, '
                 'DISCUSSED WAYS TO MAKE PROGRESS IN IRAN NEGOTIATIONS; '
                 'MEANWHILE US ATTACKED IRAN', 'body_verified': False}
        stalemate = {'title_original': '이란 대통령 "최고지도자, 전쟁도 평화도 아닌 상황 종식 지시"; '
                     '한편 이란군이 공습했다', 'body_verified': True}
        self.assertFalse(stage._qatar_us_iran_negotiations_contact(stage._headline(qatar)))
        self.assertFalse(stage._no_war_no_peace_stalemate_statement(stage._headline(stalemate)))
        self.assertEqual(presentation.direction(stage, qatar), 'red')
        self.assertEqual(presentation.direction(stage, stalemate), 'red')


class Run858LowReattackStatementTests(unittest.TestCase):
    def test_saved_sent_false_red_replays_as_qualified_easing(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run858_low_reattack_42713168248.json')
                             .read_text(encoding='utf-8'))
        provenance, saved = fixture['provenance'], fixture['article']
        self.assertEqual(provenance['telegram_message_id'], 438)
        self.assertEqual(saved['classification_color'], 'red')
        self.assertEqual(saved['semantic_classification_color'], 'red')
        self.assertFalse(saved['body_verified'])
        snapshot, proof = fixture['semantic_snapshot'], fixture['semantic_proof']
        alert_bytes = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert_bytes).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])
        original = json.loads(evidence_bytes)
        row = next(row for row in original['articles'] if row['id'] == saved['id'])
        self.assertTrue(stage._iran_attack_restraint_statement(row))
        self.assertEqual(stage.non_military_kind(row), 'military_position')
        self.assertEqual(stage.final_color(row), 'yellow')
        self.assertEqual(stage.topic_label(row), '미국·이란 · 공격 재개 가능성 낮다는 발언')
        self.assertEqual(presentation.direction(stage, row), 'green')
        scored = copy.deepcopy(row)
        score, tags = stage.score_item(
            scored, dt.datetime.fromisoformat('2026-11-10T07:37:00+09:00'))
        self.assertGreater(score, 0)
        self.assertEqual(tags, ['공격 재개 가능성 낮다는 발언'])

        text, projected = presentation.project(stage, alert_bytes.decode('utf-8'),
                                               original, proof, snapshot)
        target = next(row for row in projected['articles'] if row['id'] == saved['id'])
        self.assertEqual(target['classification_color'], 'green')
        self.assertEqual(target['semantic_classification_color'], 'red')
        self.assertIn('🟢 [속보] <b>1. 미국·이란 · 공격 재개 가능성 낮다는 발언</b>', text)
        self.assertIn('제목 기준·본문 미확인', text)
        self.assertNotIn('이란·호르무즈', text.split('<b>2.', 1)[0])
        self.assertNotEqual(projected['alert_sha256'],
                            provenance['observed_delivered_alert_sha256'])

    def test_denial_and_separate_attack_stay_out_of_easing(self):
        base = '트럼프 "이란戰 종식 긍정적 모멘텀…공격 재개 가능성 작아"'
        denied = {'title_original': base + '라는 발언을 부인', 'body_verified': False}
        attacked = {'title_original': base + '; 한편 미군이 이란을 공습했다',
                    'body_verified': False}
        self.assertFalse(stage._iran_attack_restraint_statement(denied))
        self.assertNotEqual(presentation.direction(stage, denied), 'green')
        self.assertFalse(stage._iran_attack_restraint_statement(attacked))
        self.assertEqual(presentation.direction(stage, attacked), 'red')


class Run869NegotiationStandoffTests(unittest.TestCase):
    def test_saved_sent_false_contact_and_green_replay(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run869_negotiation_standoff_43177720603.json')
                             .read_text(encoding='utf-8'))
        provenance, saved = fixture['provenance'], fixture['article']
        self.assertEqual(provenance['telegram_message_id'], 448)
        self.assertEqual(saved['non_military_kind'], 'diplomatic_contact')
        self.assertEqual(saved['classification_color'], 'green')
        self.assertFalse(saved['body_verified'])
        self.assertEqual(hashlib.sha256(saved['title_original'].encode('utf-8')).hexdigest(),
                         provenance['title_sha256'])

        row = copy.deepcopy(saved)
        row['classification_color'] = row['semantic_classification_color']
        self.assertEqual(stage.non_military_kind(row), 'diplomatic_position')
        self.assertEqual(stage.topic_label(row), '미국·이란 · 협상 입장 대립·신경전')
        self.assertEqual(presentation.direction(stage, row), 'red')
        fresh = copy.deepcopy(row)
        fresh.pop('non_military_kind', None)
        fresh.pop('classification_color', None)
        score, tags = stage.score_item(
            fresh, dt.datetime.fromisoformat('2026-11-12T16:48:18+09:00'))
        self.assertGreater(score, 0)
        self.assertEqual(tags, ['외교 갈등·압박 보도'])
        self.assertEqual(stage.final_color(fresh), 'yellow')
        self.assertEqual(presentation.direction(stage, fresh), 'red')

    def test_standoff_ending_does_not_hide_negotiation_resumption(self):
        row = {'title_original': '트럼프·이란, 종전협상 신경전 끝내고 회담 재개 합의',
               'body_verified': False}
        self.assertFalse(stage._negotiation_standoff_headline(row['title_original']))
        self.assertEqual(presentation.direction(stage, row), 'green')


class Run872SatelliteThrottleTests(unittest.TestCase):
    def test_saved_title_only_restriction_has_no_invented_direction(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run872_satellite_throttle_43257768510.json')
                             .read_text(encoding='utf-8'))
        provenance, saved = fixture['provenance'], fixture['article']
        self.assertEqual(provenance['telegram_message_id'], 451)
        self.assertEqual(saved['classification_color'], 'red')
        self.assertFalse(saved['body_verified'])
        self.assertEqual(hashlib.sha256(saved['title_original'].encode()).hexdigest(),
                         provenance['title_sha256'])
        proof, snapshot = fixture['semantic_proof'], fixture['semantic_snapshot']
        alert = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])
        original = json.loads(evidence_bytes)
        row = next(row for row in original['articles'] if row['id'] == saved['id'])
        self.assertIsNone(presentation.direction(stage, row))

        text, projected = presentation.project(stage, alert.decode('utf-8'),
                                               original, proof, snapshot)
        target = next(row for row in projected['articles'] if row['id'] == saved['id'])
        self.assertIsNone(target['classification_color'])
        self.assertEqual(target['display_section'], 'context_reference')
        self.assertIn('위성 시스템 제한 보도·원인 미확인', text)
        self.assertIn('RSS 입력 기준·본문 미확인', text)
        self.assertNotIn('🔴 [신규]', text)
        self.assertNotIn('🟡', text)
        self.assertNotEqual(projected['alert_sha256'],
                            provenance['observed_delivered_alert_sha256'])

    def test_explicit_attack_pressure_and_restoration_keep_their_direction(self):
        for title, expected in (
                ('Russia attacked a Starshield satellite station today', 'red'),
                ('SpaceX throttled Starshield to pressure Ukraine', 'red'),
                ('Starshield satellite service restored after restriction', 'green')):
            with self.subTest(title=title):
                self.assertEqual(presentation.direction(stage, {
                    'title_original': title, 'body_verified': False}), expected)


class Run873NoDealRejectionTests(unittest.TestCase):
    def test_saved_no_deal_headline_cannot_turn_semantic_red_green(self):
        fixture = json.loads((Path(__file__).parent / 'test_fixtures'
                              / 'war_run873_no_deal_43319215337.json')
                             .read_text(encoding='utf-8'))
        provenance, saved = fixture['provenance'], fixture['article']
        self.assertEqual(provenance['telegram_message_id'], 452)
        self.assertEqual(saved['classification_color'], 'green')
        self.assertEqual(saved['semantic_classification_color'], 'red')
        self.assertTrue(saved['body_verified'])
        self.assertEqual(hashlib.sha256(saved['title_original'].encode()).hexdigest(),
                         provenance['title_sha256'])
        proof, snapshot = fixture['semantic_proof'], fixture['semantic_snapshot']
        alert = base64.b64decode(snapshot['alert_utf8_base64'])
        evidence_bytes = base64.b64decode(snapshot['evidence_utf8_base64'])
        self.assertEqual(hashlib.sha256(alert).hexdigest(), proof['alert_sha256'])
        self.assertEqual(hashlib.sha256(evidence_bytes).hexdigest(), proof['evidence_sha256'])
        original = json.loads(evidence_bytes)
        row = next(row for row in original['articles'] if row['id'] == saved['id'])
        self.assertEqual(row['classification_color'], 'red')
        self.assertEqual(presentation.direction(stage, row), 'red')

        text, projected = presentation.project(stage, alert.decode('utf-8'),
                                               original, proof, snapshot)
        target = next(row for row in projected['articles'] if row['id'] == saved['id'])
        self.assertEqual(target['classification_color'], 'red')
        self.assertIn('🔴 [신규] <b>1.', text)
        self.assertNotIn('🟢 [신규] <b>1.', text)
        self.assertNotEqual(projected['alert_sha256'],
                            provenance['observed_delivered_alert_sha256'])

    def test_no_deal_rejection_does_not_hide_a_separate_easing_event(self):
        title = '트럼프 "이란과 합의 필요 없다"는 보도를 부인하고 회담 재개에 합의'
        self.assertEqual(presentation.direction(stage, {
            'title_original': title, 'body_verified': False}), 'green')


class ReferenceHeadlineTopicTests(unittest.TestCase):
    def test_body_analogy_does_not_override_headline_location(self):
        cases = [
            ('미군, 쿠바 앞바다 집결… 트럼프 "공격 여부 몇주내 결정"', '쿠바·미국'),
            ('쿠바 주변 군사 동향', '쿠바'),
            ('이란 외교 당국 발표', '이란'),
            ('호르무즈 항행 상황', '호르무즈'),
            ('이란, 호르무즈 항행 관련 발표', '이란·호르무즈'),
            ('군사·외교 동향', '전쟁·외교'),
        ]
        for title, expected in cases:
            with self.subTest(title=title):
                self.assertEqual(presentation._reference_topic_from_headline(
                    '이란·호르무즈', title), expected)
        self.assertEqual(presentation._reference_topic_from_headline(
            '우크라이나·러시아', '우크라이나 관련 보도'), '우크라이나·러시아')


class DirectTalksProposalTests(unittest.TestCase):
    title = '美, 이란에 \'직접 협상\' 제안…"긴장 고조 피하려면 수일 내 접촉해야" - 뉴스1'

    def row(self, title=None, **changes):
        title = title or self.title
        return dict(dict(id='proposal', title_original=title, title_ko=title,
                         body_verified=False, rendered=True, tags=['외교 접촉 보도'],
                         link='https://example.org/proposal'), **changes)

    def test_headline_proposal_is_not_completed_contact(self):
        row = self.row()
        text = ('<b>핵심 변화</b>\n[신규] <b>1. 미국·이란 · 외교 접촉 보도</b>\n'
                + html.escape(self.title, quote=False)
                + '\n보도 05:15 KST · 외교 접촉 보도 · <a href="https://example.org/proposal">원문</a>'
                + ' · 제목 기준·본문 미확인\n<b>투자 판정</b>')
        shown, receipt = presentation.project(stage, text, {'articles': [row]}, {}, {})
        self.assertIn('미국·이란 · 직접 협상 제안', shown)
        self.assertIn('협상 제안·접촉 미확인', shown)
        self.assertNotIn('외교 접촉 보도', shown)
        self.assertEqual(receipt['articles'][0]['tags'], ['협상 제안·접촉 미확인'])
        self.assertEqual(row['tags'], ['외교 접촉 보도'])

    def test_other_or_completed_or_denied_events_unchanged(self):
        for title in ('미국·이란 직접 협상 개최', '美, 이란에 직접 협상 제안 부인',
                      '美, 이란에 직접 협상 제안 후 회담을 개최했다',
                      '미국, 유럽에 직접 협상 제안', '美, 이란에 직접 협상 제안하지 않았다'):
            with self.subTest(title=title):
                self.assertFalse(presentation._unverified_us_iran_direct_talks_proposal(stage, self.row(title)))
        self.assertFalse(presentation._unverified_us_iran_direct_talks_proposal(
            stage, self.row(body_verified=True)))


class IranNuclearBackgroundTests(unittest.TestCase):
    title = '공습에도 멈추지 않은 이란 핵…사찰 문 걸어 잠그고 러시아와 손잡았다 - 글로벌이코노믹'

    def row(self, title=None, **changes):
        title = title or self.title
        return dict(dict(id='nuclear', title_original=title, title_ko=title, body_verified=True,
                         rendered=True, tags=['확전'], link='https://example.org/nuclear'), **changes)

    def test_background_airstrike_does_not_make_a_new_attack(self):
        row = self.row()
        text = ('<b>핵심 변화</b>\n🔴 [속보] <b>1. 우크라이나·러시아</b>\n' + self.title
                + '\n보도 09:26 KST · 확전 · <a href="https://example.org/nuclear">원문</a>'
                + '\n<b>투자 판정</b>')
        shown, receipt = presentation.project(stage, text, {'articles': [row]}, {}, {})
        self.assertIn('참고 1. 이란·러시아 · 핵 사찰·협력 보도', shown)
        self.assertNotIn('우크라이나', shown)
        self.assertNotIn(' · 확전 · ', shown)
        self.assertIsNone(receipt['articles'][0]['classification_color'])
        self.assertEqual(receipt['articles'][0]['display_section'], 'context_reference')
        self.assertEqual(row['tags'], ['확전'])

    def test_separate_attack_or_unverified_source_is_not_suppressed(self):
        self.assertFalse(presentation._iran_nuclear_cooperation_background(
            stage, self.row(self.title + '…이란 추가 공습')))
        self.assertFalse(presentation._iran_nuclear_cooperation_background(
            stage, self.row(body_verified=False)))


class CubaHeadlineAttributionTests(unittest.TestCase):
    """Run 1126 showed unrelated countries and a cached facility signal."""

    def row(self, original, translated, link, **extra):
        return dict(id=link, title_original=original, title_ko=translated,
                    link=link, rendered=True, tags=[], **extra)

    def test_actual_headlines_bind_labels_to_named_actors(self):
        cases = (
            ('China, Russia condemn U.S. strikes on Cuba, pledge support for Havana',
             '미국·중국·러시아·쿠바'),
            ('전문가들 "美 공습은 국제법 위반" [美, 쿠바 공습]', '미국·쿠바'),
            ('Photos show Cuba\'s "somewhat crude" drone arsenal', '쿠바'),
        )
        for title, expected in cases:
            with self.subTest(title=title):
                self.assertEqual(presentation._cuba_headline_actors({'title_original': title}), expected)
        self.assertIsNone(presentation._cuba_headline_actors(
            {'title_original': 'Russia and Ukraine discuss energy supplies'}))

    def test_cached_unrelated_signal_is_replaced_with_the_source_title(self):
        title = '쿠바의 \'다소 조잡한\' 드론 무기고를 보여주는 사진들'
        signal = '러시아 정유시설 공격·피격 신호 — 화재·가동중단·처리량 감소 여부 후속 확인'
        row = {'title_original': 'Photos show Cuba\'s "somewhat crude" drone arsenal',
               'title_ko': title, 'signals_ko': [signal],
               'tags': ['반대신호', '에너지위험', '참고 보도'],
               'forced_tags': ['확전', '에너지위험', '반대신호']}
        block = ['<b>참고 1. 러시아·우크라이나 · 에너지 인프라 공격</b>', signal,
                 'RSS 보도 · 반대신호 · 에너지위험 · 참고 보도 · <a href="https://example.org">원문</a>']
        shown = presentation._remove_unrelated_energy_signals(row, block)
        self.assertEqual(shown[1], html.escape(title, quote=False))
        self.assertEqual(row['signals_ko'], [])
        self.assertEqual(row['tags'], ['참고 보도'])
        self.assertNotIn('에너지위험', shown[2])
        self.assertIn('https://example.org', shown[2])

    def test_real_energy_headline_keeps_its_signal(self):
        signal = '러시아 정유시설 공격·피격 신호'
        row = {'title_original': 'Cuba discusses Russian energy supplies',
               'signals_ko': [signal], 'tags': ['에너지위험']}
        block = ['heading', signal, 'metadata']
        self.assertEqual(presentation._remove_unrelated_energy_signals(row, block), block)
        self.assertEqual(row['signals_ko'], [signal])
        row.update(title_original='Cuba discusses its position', body_verified=True)
        self.assertEqual(presentation._remove_unrelated_energy_signals(row, block), block)

    def test_full_projection_rebinds_stale_core_and_reference_headings(self):
        rows = [
            {'id': '1', 'title_original': 'China, Russia condemn U.S. strikes on Cuba, pledge support for Havana',
             'title_ko': '중국과 러시아, 미국의 쿠바 공격을 비난하며 쿠바에 대한 지지 약속',
             'link': 'https://example.org/1', 'rendered': True, 'tags': ['외교반응·개입검토']},
            {'id': '2', 'title_original': '전문가들 "美 공습은 국제법 위반" [美, 쿠바 공습]',
             'title_ko': '전문가들 "美 공습은 국제법 위반" [美, 쿠바 공습]',
             'link': 'https://example.org/2', 'rendered': True, 'tags': ['공격·타격 관련']},
            {'id': '3', 'title_original': 'Photos show Cuba\'s "somewhat crude" drone arsenal',
             'title_ko': '쿠바의 사진 보도', 'link': 'https://example.org/3', 'rendered': True,
             'tags': ['반대신호', '에너지위험', '참고 보도'],
             'signals_ko': ['러시아 정유시설 공격·피격 신호']},
        ]
        for row in rows:
            row['description'] = ''
        text = ('<b>핵심 변화</b>\n'
                '🔴 [속보] <b>1. 미국·우크라이나·러시아 · 외교반응·개입검토</b>\n'
                + rows[0]['title_ko'] + '\n<a href="https://example.org/1">원문</a>\n'
                '🔴 [신규] <b>2. 이란·호르무즈</b>\n' + rows[1]['title_ko']
                + '\n<a href="https://example.org/2">원문</a>\n'
                '🔴 [신규] <b>3. 러시아·우크라이나 · 에너지 인프라 공격</b>\n'
                '러시아 정유시설 공격·피격 신호\n'
                'RSS 보도 · 반대신호 · 에너지위험 · 참고 보도 · <a href="https://example.org/3">원문</a>\n'
                '<b>투자 판정</b>')
        shown, receipt = presentation.project(stage, text, {'articles': rows}, {}, {})
        self.assertNotIn('미국·우크라이나·러시아', shown)
        self.assertNotIn('이란·호르무즈', shown)
        self.assertNotIn('러시아 정유시설 공격·피격 신호', shown)
        self.assertIn('미국·중국·러시아·쿠바', shown)
        self.assertIn('미국·쿠바', shown)
        self.assertIn('쿠바 · 참고 보도', shown)
        self.assertEqual([r['id'] for r in receipt['articles']], ['1', '2', '3'])
        self.assertEqual(rows[2]['signals_ko'], ['러시아 정유시설 공격·피격 신호'])



class Run1131MarketComparisonTests(unittest.TestCase):
    # Source title and card from scheduled run 52484260609, message 615.
    title = '제한적인 경제적 영향...시장 눈은 미중 관계와 호르무즈, 미국 이란 협상에 더 주목 [미 쿠바 공습]'
    link = 'https://www.fnnews.com/news/202612291534063202'

    def row(self, title=None, verified=True):
        title = title or self.title
        return dict(id='3b3fe3165fceda4cae9d', title_original=title, title_ko=title,
                    description='미국의 쿠바 공습은 글로벌 경제와 한국에 미치는 직접적인 충격은 제한적이었다.',
                    link=self.link, resolved_url=self.link, rendered=True,
                    body_verified=verified, classification_color='red', tags=['확전'])

    def test_market_comparison_is_reference(self):
        row = self.row()
        card = ('<b>핵심 변화</b>\n🔴 [신규] <b>1. 이란·호르무즈</b>\n'
                + self.title + '\n보도 16:09 KST · 확전 · <a href="' + self.link
                + '">파이낸셜뉴스 원문</a>\n<b>투자 판정</b>')
        shown, receipt = presentation.project(stage, card, {'articles': [row]}, {}, {})
        self.assertIsNone(presentation.direction(stage, row))
        self.assertIn('시장 영향 평가', shown)
        self.assertIn(self.title, shown)
        self.assertIn(self.link, shown)
        self.assertNotIn('🔴 [신규]', shown)
        self.assertNotIn('1. 이란·호르무즈', shown)
        self.assertEqual(receipt['articles'][0]['display_section'], 'market_reference')
        self.assertNotIn('확전', receipt['articles'][0]['tags'])
        self.assertEqual(row['tags'], ['확전'])

    def test_explicit_new_action_and_unverified_body_are_not_reclassified(self):
        active = self.title + '…미국이 쿠바 공습을 감행했다'
        self.assertEqual(presentation.direction(stage, self.row(active)), 'red')
        self.assertEqual(presentation.direction(stage, self.row(verified=False)), 'red')


if __name__ == '__main__':
    unittest.main(verbosity=2)
