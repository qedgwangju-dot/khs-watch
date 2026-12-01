"""Offline regressions from Telegram #323. No live source or send calls."""
import datetime as dt
import copy
import html
import hashlib
from email.utils import format_datetime
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import Mock, patch

import war_peace_reconstruction_watch_integrity as integrity
import war_peace_reconstruction_watch_evidence as evidence
import war_peace_reconstruction_watch_precise as market
import war_peace_reconstruction_watch_diplomacy_flash as quality
import war_peace_reconstruction_watch_newideas as newideas
import war_peace_reconstruction_watch_bodycolor as source_body

watch = integrity.watch
NOW = dt.datetime(2026, 10, 13, 1, 57, tzinfo=watch.KST)


def article(title, *, source='파이낸셜뉴스', link='https://www.fnnews.com/news/example'):
    return {'id': 'fixture-id', 'title': title, 'title_original': title, 'title_ko': title,
            'description': '', 'source': source, 'link': link, 'tags': ['확전'], 'score': 90,
            'published': format_datetime(NOW - dt.timedelta(minutes=20)), 'body_checked': True}


class IndependentPublisherFeedTests(unittest.TestCase):
    """Network-free fixtures: separate source scope, no fabricated live facts."""

    def test_ukraine_official_feed_keeps_exact_title_timestamp_and_publisher(self):
        name = 'direct-ukraine-president-rss'
        url = integrity._DIRECT_PUBLISHER_FEEDS[name][0]
        raw = b'''<rss version="2.0"><channel><title>President of Ukraine</title>
            <item><title>President discusses peace talks and security guarantees</title>
            <link>https://www.president.gov.ua/en/news/fixture-peace</link>
            <pubDate>Thu, 26 Nov 2026 01:00:00 GMT</pubDate>
            <description>Fixture only</description></item>
            <item><title>President congratulates an athlete</title>
            <link>https://www.president.gov.ua/en/news/fixture-other</link>
            <pubDate>Thu, 26 Nov 2026 01:01:00 GMT</pubDate></item>
            </channel></rss>'''
        with patch.object(watch, 'req', return_value=raw) as request:
            rows, err = watch.google_news(name)
        request.assert_called_once_with(url)
        self.assertIsNone(err)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['source'], 'President of Ukraine')
        self.assertEqual(rows[0]['source_url'], url)
        self.assertEqual(rows[0]['title_original'], 'President discusses peace talks and security guarantees')
        self.assertEqual(rows[0]['published'], 'Thu, 26 Nov 2026 01:00:00 GMT')
        self.assertFalse(rows[0]['body_verified'])
        self.assertIn(name, watch.QUERIES)

    def test_baltic_feed_retains_security_event_but_not_unrelated_headlines(self):
        name = 'direct-err-news-rss'
        raw = b'''<rss version="2.0"><channel><title>ERR News</title>
            <item><title>NATO discusses Russian airspace violation in Poland</title>
            <link>https://news.err.ee/fixture-security</link>
            <pubDate>Thu, 26 Nov 2026 01:00:00 GMT</pubDate></item>
            <item><title>Finland and Estonia exchange art exhibitions</title>
            <link>https://news.err.ee/fixture-art</link>
            <pubDate>Thu, 26 Nov 2026 01:01:00 GMT</pubDate></item>
            </channel></rss>'''
        with patch.object(watch, 'req', return_value=raw):
            rows, err = watch.google_news(name)
        self.assertIsNone(err)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['source'], 'ERR News')
        self.assertEqual(rows[0]['link'], 'https://news.err.ee/fixture-security')
        self.assertFalse(rows[0]['body_verified'])
        self.assertIn(name, watch.QUERIES)

    def test_direct_feed_errors_never_become_successful_empty_searches(self):
        name = 'direct-ukraine-president-rss'
        invalid = (
            b'<html>access denied</html>',
            b'<rss><channel><title>President of Ukraine</title></channel></rss>',
            b'<rss><channel><title>President of Ukraine</title><item><title>Peace talks</title><link>https://example.com/fixture</link><pubDate>Thu, 26 Nov 2026 01:00:00 GMT</pubDate></item></channel></rss>',
            b'<rss><channel><title>President of Ukraine</title><item><title>Peace talks</title><link>https://www.president.gov.ua/en/news/fixture</link></item></channel></rss>',
        )
        for raw in invalid:
            with self.subTest(raw=raw), patch.object(watch, 'req', return_value=raw):
                rows, err = watch.google_news(name)
                self.assertEqual(rows, [])
                self.assertTrue(err)
        from urllib.error import HTTPError
        with patch.object(watch, 'req', side_effect=HTTPError(
                integrity._DIRECT_PUBLISHER_FEEDS[name][0], 429, 'fixture denied', {}, None)):
            rows, err = watch.google_news(name)
        self.assertEqual(rows, [])
        self.assertIn('429', err)


class UnconfirmedExplosionRegression(unittest.TestCase):
    def test_hormuz_explosion_sounds_unverified_not_attack(self):
        row=article('美·이란 협상 진전에도 호르무즈선 폭발음…중간선거 앞두고 중동 긴장 고조 - 헤럴드경제')
        row['body_verified']=False
        self.assertTrue(integrity._title_only_unconfirmed_explosion(row))
        self.assertEqual(integrity.non_military_kind(row),'unconfirmed_explosion')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertIn('폭발음 원인 미확인',integrity.topic_label(row))
        self.assertIn('폭발음 원인 미확인',integrity._primary_topic(row))
        score,tags=integrity.score_item(row,NOW)
        self.assertGreater(score,0)
        self.assertNotIn('확전',tags)

    def test_confirmed_strike_is_not_relabelled(self):
        row=article('호르무즈 해협서 상선, 미사일 공격으로 피격…폭발음')
        self.assertFalse(integrity._title_only_unconfirmed_explosion(row))


class TitleOnlyIranRegionRegression(unittest.TestCase):
    """Run #990: a title-only Iranian threat named no strait."""

    def test_iran_title_does_not_add_hormuz(self):
        row = article('이란 안보 수장 “전쟁 재개하면 미국 데이터센터 공격할 것” - 한겨레',
                      source='한겨레', link='https://news.google.com/fixture-run990')
        row.update(id='fdac119c95027638e5ed', tags=[], score=7, body_verified=False,
                   description='이란 안보 수장 “전쟁 재개하면 미국 데이터센터 공격할 것” 한겨레')
        self.assertEqual(integrity.topic_label(row), '이란')
        with patch.object(integrity.body_parallel, '_safe_enrich'), \
             patch.object(watch, 'load_state', return_value={'seen': []}), \
             patch('urllib.request.urlopen', side_effect=AssertionError('network forbidden')):
            rendered = integrity.build_alert([copy.deepcopy(row)], [], NOW)
        self.assertIn('<b>1. 이란</b>', rendered)
        self.assertNotIn('이란·호르무즈', rendered)

    def test_hormuz_in_title_is_preserved(self):
        row = article('이란, 호르무즈 해협 통항 제한 가능성 경고')
        row['body_verified'] = False
        self.assertIn('호르무즈', integrity.topic_label(row))

    def test_verified_body_context_is_not_discarded(self):
        row = article('이란 안보 수장 “전쟁 재개하면 미국 데이터센터 공격할 것”')
        row['body_verified'] = True
        with patch.object(integrity, '_primary_topic', return_value=None), \
             patch.object(integrity, '_topic', return_value='이란·호르무즈'):
            self.assertIn('호르무즈', integrity.topic_label(row))


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.network = patch('urllib.request.urlopen', side_effect=AssertionError('network/send forbidden'))
        self.network.start()
        self.addCleanup(self.network.stop)
        # Fixture headlines must not inherit confirmed deliveries from the checkout.
        self.state_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.state_dir.cleanup)
        self.state_patch = patch.object(watch, 'STATE', Path(self.state_dir.name)/'state.json')
        self.state_patch.start()
        self.addCleanup(self.state_patch.stop)
        watch.STATE.write_text('{"seen": []}', encoding='utf-8')

    def oil_shipping_fixture(self):
        value = json.loads((Path(__file__).parent/'test_fixtures/war_oil_shipping_39357999506.json').read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def conditional_support_fixture(self):
        value = json.loads((Path(__file__).parent/'test_fixtures/war_conditional_support_39360628209.json').read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def attack_cause_delay_fixture(self):
        value = json.loads((Path(__file__).parent/'test_fixtures/war_attack_cause_delay_39361325251.json').read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def publication_stage_fixture(self):
        value = json.loads((Path(__file__).parent/'test_fixtures/war_publication_stage_39388589148.json').read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def withdrawal_fixture(self):
        value = json.loads((Path(__file__).parent/'test_fixtures/war_withdrawal_position_39391758440.json').read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def market_claim_fixture(self):
        value = json.loads((Path(__file__).parent/'test_fixtures/war_market_claim_reaction_39393068852.json').read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def tanker_route_fixture(self):
        value=json.loads((Path(__file__).parent/'test_fixtures/war_tanker_route_39393915931.json').read_text(encoding='utf-8'))
        return value,dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def current_stage_fixture(self):
        value=json.loads((Path(__file__).parent/'test_fixtures/war_denial_casualty_39427171063.json').read_text(encoding='utf-8'))
        return value,dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def oct21_stage_fixture(self, scope='rejected'):
        path=Path(__file__).parent/'test_fixtures/war_headline_stage_39501042790.json'
        value=json.loads(path.read_text(encoding='utf-8'))['runs'][scope]
        return value,dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def market_plan_fixture(self):
        path=Path(__file__).parent/'test_fixtures/war_market_plan_39545657385.json'
        value=json.loads(path.read_text(encoding='utf-8'))
        return value,dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def meeting_plan_fixture(self):
        path=Path(__file__).parent/'test_fixtures/war_meeting_plan_39547155058.json'
        value=json.loads(path.read_text(encoding='utf-8'))
        return value,dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def test_meeting_plan_saved_pursuit_is_not_completed_contact(self):
        fixture,_=self.meeting_plan_fixture();row=copy.deepcopy(fixture['articles'][1])
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'미국·우크라이나·러시아 · 회담 추진·논의')
        self.assertEqual(integrity._display_headline(row),row['title_original'])

    def test_meeting_plan_denial_and_actual_attack_remain_distinct(self):
        row=article('트럼프 특사, 푸틴과 회담 추진 부인')
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_position')
        self.assertEqual(integrity.topic_label(row),'미국·러시아 · 회담 추진 부인')
        self.assertEqual(integrity.final_color(row),'yellow')
        row=article('트럼프 특사, 푸틴과 회담 추진…러시아 공습했다')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row),'red')

    def test_meeting_plan_unqualified_contact_keeps_existing_kind(self):
        row=article('트럼프 특사, 푸틴과 회담')
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_contact')
        self.assertIn('외교 접촉 보도',integrity.topic_label(row))

    def test_meeting_plan_full_saved_candidates_pass_final_gate(self):
        fixture,now=self.meeting_plan_fixture();rows=copy.deepcopy(fixture['articles'])
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            root=Path(folder)
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,root/name))
            stack.enter_context(patch.object(integrity.body_parallel,'_safe_enrich'))
            text=integrity.build_alert(rows,fixture['markets'],now)
            receipt=evidence.alert_receipt(rows,fixture['markets'],now,text,fixture['market_source_status'])
            shown=[x for x in receipt['articles']if x['rendered']]
            self.assertEqual([x['id']for x in shown],[fixture['articles'][i]['id']for i in(1,2)])
            self.assertEqual([x['classification_color']for x in shown],['yellow','yellow'])
            self.assertIn('회담 추진·논의',text);self.assertIn('원유 공급·가격 보도',text)
            for x in shown:self.assertIn(html.escape(x['title_original']),text)
            watch.ALERT.write_text(text,encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt),encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[x['id']for x in shown]}),encoding='utf-8')
            integrity.verify_alert()
            self.assertEqual(json.loads(watch.STATE.read_text()),{'seen':[]})

    def test_meeting_plan_original_same_hash_contact_topic_rejected(self):
        fixture,_=self.meeting_plan_fixture()
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            root=Path(folder)
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,root/name))
            original=dict(run_id=str(fixture['provenance']['run_id']),code_sha=fixture['provenance']['actual_code_sha'],
                          queried_at_kst=fixture['provenance']['queried_at_kst'],alert_sha256=fixture['provenance']['alert_sha256'],
                          articles=fixture['articles'],markets=fixture['markets'],market_source_status=fixture['market_source_status'])
            self.assertEqual(hashlib.sha256(fixture['original_alert'].strip().encode()).hexdigest(),original['alert_sha256'])
            watch.ALERT.write_text(fixture['original_alert'],encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(original),encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[x['id']for x in fixture['articles']if x['rendered']]}),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def test_market_plan_gold_price_is_market_report_not_contact(self):
        fixture,_=self.market_plan_fixture();row=copy.deepcopy(fixture['articles'][0])
        self.assertEqual(integrity.non_military_kind(row),'commodity_market')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'금시장 · 금 가격·시장 반응 보도')
        self.assertEqual(integrity._display_headline(row),row['title_original'])
        self.assertIn('4115달러',integrity._display_headline(row))

    def test_market_plan_sabotage_report_keeps_main_subject(self):
        fixture,_=self.market_plan_fixture();row=copy.deepcopy(fixture['articles'][2])
        self.assertEqual(integrity.non_military_kind(row),'security_activity')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'우크라이나·러시아·유럽 · 파괴공작 관련 보도')
        self.assertEqual(integrity._display_headline(row),row['title_original'])

    def test_market_plan_new_peace_plan_is_discussion_not_implemented_peace(self):
        fixture,_=self.market_plan_fixture();row=copy.deepcopy(fixture['articles'][4])
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'미국·우크라이나·러시아 · 종전안 논의·전달')
        self.assertEqual(integrity._display_headline(row),row['title_original'])

    def test_market_plan_unrendered_supply_and_delay_keep_their_own_stage(self):
        fixture,now=self.market_plan_fixture()
        for index,kind,topic in ((5,'diplomatic_position','협상 교착·지연 보도'),
                                 (7,'oil_market','원유 공급·가격 보도')):
            row=copy.deepcopy(fixture['articles'][index])
            with self.subTest(title=row['title_original']):
                self.assertEqual(integrity.non_military_kind(row),kind)
                self.assertEqual(integrity.final_color(row),'yellow')
                self.assertIn(topic,integrity.topic_label(row))
                _,tags=integrity.score_item(row,now)
                self.assertNotIn('확전',tags)

    def test_market_plan_full_actual_candidates_preserve_selection_and_final_gate(self):
        fixture,now=self.market_plan_fixture();rows=copy.deepcopy(fixture['articles'])
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            root=Path(folder)
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,root/name))
            stack.enter_context(patch.object(integrity.body_parallel,'_safe_enrich'))
            text=integrity.build_alert(rows,fixture['markets'],now)
            receipt=evidence.alert_receipt(rows,fixture['markets'],now,text,fixture['market_source_status'])
            shown=[x for x in receipt['articles']if x['rendered']]
            ids=[x['id']for x in shown]
            self.assertEqual(ids,[fixture['articles'][i]['id']for i in (0,2,3,4)])
            self.assertEqual([x['classification_color']for x in shown],['yellow']*4)
            self.assertIn('금시장 · 금 가격·시장 반응 보도',text)
            self.assertIn('파괴공작 관련 보도',text)
            self.assertIn('종전안 논의·전달',text)
            self.assertEqual(text.count('제목 기준·본문 미확인'),4)
            for x in shown:self.assertIn(html.escape(x['title_original']),text)
            watch.ALERT.write_text(text,encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt),encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':ids}),encoding='utf-8')
            integrity.verify_alert()
            self.assertEqual(json.loads(watch.STATE.read_text()),{'seen':[]})

    def test_market_plan_actual_original_same_hash_wrong_topics_rejected(self):
        fixture,_=self.market_plan_fixture()
        self.assertEqual(hashlib.sha256(fixture['original_alert'].strip().encode()).hexdigest(),
                         fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            root=Path(folder)
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,root/name))
            watch.ALERT.write_text(fixture['original_alert'],encoding='utf-8')
            original=dict(code_sha=fixture['provenance']['actual_code_sha'],
                          run_id=str(fixture['provenance']['run_id']),
                          queried_at_kst=fixture['provenance']['queried_at_kst'],
                          alert_sha256=fixture['provenance']['alert_sha256'],articles=fixture['articles'],
                          markets=fixture['markets'],market_source_status=fixture['market_source_status'])
            watch.AUDIT.write_text(json.dumps(original),encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[x['id']for x in fixture['articles']if x['rendered']]}),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def test_market_plan_separate_actual_attacks_still_red(self):
        for title in ('금값 하락…러시아 미사일 발사',
                      '걸프산 원유 공급량 회복…이란 공격을 했다',
                      '우크라 평화협상 교착 속 러시아 파괴공작…러시아 공습했다',
                      '美특사, 젤렌스키와 새 종전안 논의…러시아 미사일 발사'):
            with self.subTest(title=title):
                row=article(title)
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row),'red')

    def test_market_plan_negations_questions_and_price_units_preserved(self):
        for title,kind in (('국제 금값 온스당 4115달러 하락하지 않아…이란 종전 협상 불확실성','commodity_market'),
                           ('러시아, 유럽 파괴공작 부인…우크라 협상 교착','security_activity'),
                           ('이란, 종전 협상 미루지 않는다','diplomatic_position')):
            with self.subTest(title=title):
                row=article(title)
                self.assertEqual(integrity.non_military_kind(row),kind)
                self.assertEqual(integrity._display_headline(row),title)
                self.assertEqual(integrity.final_color(row),'yellow')

    def test_market_plan_separate_missile_review_is_not_completed_launch(self):
        for title in ('금값 하락…러시아 미사일 발사 검토',
                      '美특사, 젤렌스키와 새 종전안 논의…이란 미사일 발사 검토'):
            with self.subTest(title=title):
                row=article(title)
                self.assertEqual(integrity.final_color(row),'yellow')
                self.assertEqual(integrity._display_headline(row),title)

    def test_oct21_information_normalization_is_support_not_attack(self):
        fixture,_=self.oct21_stage_fixture();row=copy.deepcopy(fixture['articles'][3])
        self.assertEqual(integrity.non_military_kind(row),'support_statement')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'미국·우크라이나 · 정보 제공·공유 정상화 보도')

    def test_oct21_information_normalization_does_not_hide_separate_attack(self):
        row=article('젤렌스키, 美 정보 공유 정상화…러시아 미사일 발사')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row),'red')

    def test_oct21_settlement_pressure_is_not_implemented_peace(self):
        fixture,_=self.oct21_stage_fixture()
        for index in (2,6,7):
            row=copy.deepcopy(fixture['articles'][index])
            with self.subTest(title=row['title_original']):
                self.assertEqual(integrity.non_military_kind(row),'diplomatic_position')
                self.assertEqual(integrity.final_color(row),'yellow')
                self.assertIn('종전 합의 촉구·압박',integrity.topic_label(row))

    def test_oct21_pressure_does_not_hide_completed_separate_attack(self):
        row=article('트럼프 종전 합의 촉구…러시아 미사일 발사')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row),'red')

    def test_oct21_explicit_bilateral_implementation_remains_green(self):
        row=article('우크라이나·러시아 양측 휴전 합의, 공격 중단 이행 시작')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row),'green')

    def test_oct21_completed_predicates_survive_statement_context(self):
        for title in ('트럼프 종전 합의 촉구…러시아 공습했다',
                      '젤렌스키, 美 정보 공유 정상화…러시아 공격을 했다',
                      'Trump came very close to ordering strikes on Iran; Iran bombed Israel'):
            with self.subTest(title=title):
                row=article(title)
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row),'red')

    def test_oct21_near_authorization_preserves_english_order_and_negation(self):
        fixture,now=self.oct21_stage_fixture('sent');row=copy.deepcopy(fixture['articles'][2])
        self.assertEqual(integrity.non_military_kind(row),'military_statement')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'미국·이란 · 군사 대응·보복 발언')
        score,tags=integrity.score_item(row,now)
        self.assertGreater(score,0);self.assertNotIn('확전',tags)
        self.assertEqual(integrity._display_headline(row),' '.join(row['title_original'].split()))
        self.assertIn('no new strikes before November 3',integrity._display_headline(row))

    def test_oct21_near_authorization_does_not_hide_separate_launch(self):
        row=article('Trump came very close to ordering strikes on Iran; US launched strikes on Iran')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row),'red')

    def test_oct21_conditional_meeting_participation_is_request(self):
        fixture,_=self.oct21_stage_fixture();row=copy.deepcopy(fixture['articles'][4])
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_position')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'미국·우크라이나·중국·러시아 · 회담 참여 요구')

    def test_oct21_distinct_publishers_same_headline_deferred_without_alias(self):
        fixture,now=self.oct21_stage_fixture();rows=copy.deepcopy(fixture['articles'])
        with patch.object(integrity.body_parallel,'_safe_enrich'):
            text=integrity.build_alert(rows,fixture['markets'],now)
        receipt=evidence.alert_receipt(rows,fixture['markets'],now,text)
        self.assertEqual([x['id']for x in receipt['articles']if x['rendered']],
                         [rows[i]['id']for i in (0,2,3,4)])
        self.assertEqual(rows[1]['render_withheld'],'same_headline_distinct_publisher')
        self.assertNotIn('duplicate_of',rows[1])
        self.assertNotIn('동일 제목 중복',quality._alert_quality_issues(text))
        self.assertEqual(json.loads(watch.STATE.read_text()),{'seen':[]})

    def test_oct21_deferred_source_is_eligible_when_selected_alone(self):
        fixture,now=self.oct21_stage_fixture();rows=copy.deepcopy(fixture['articles'][:2])
        with patch.object(integrity.body_parallel,'_safe_enrich'):
            integrity.build_alert(rows,[],now)
            text=integrity.build_alert([rows[1]],[],now)
        self.assertIn(rows[1]['link'],text)
        self.assertNotIn('render_withheld',rows[1])

    def test_oct21_deferred_publisher_never_enters_seen_or_aliases(self):
        fixture,now=self.oct21_stage_fixture();rows=copy.deepcopy(fixture['articles'])
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            root=Path(folder)
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,root/name))
            stack.enter_context(patch.object(integrity.body_parallel,'_safe_enrich'))
            text=integrity.build_alert(rows,fixture['markets'],now)
            receipt=evidence.alert_receipt(rows,fixture['markets'],now,text,fixture['market_source_status'])
            ids=[x['id']for x in receipt['articles']if x['rendered']]
            watch.ALERT.write_text(text,encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt),encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':ids}),encoding='utf-8')
            integrity.verify_alert();watch.finalize()
            state=json.loads(watch.STATE.read_text())
            self.assertEqual(state['seen'],ids)
            self.assertNotIn(rows[1]['id'],state['seen'])
            self.assertNotIn(rows[1]['id'],state.get('source_aliases',{}))

    def test_oct21_same_source_different_time_is_not_cross_publisher_selection(self):
        fixture,now=self.oct21_stage_fixture();rows=copy.deepcopy(fixture['articles'][:2])
        rows[1]['source']=rows[0]['source'];rows[1]['source_url']=rows[0]['source_url']
        rows[1]['title_original']=rows[1]['title_ko']=rows[0]['title_original']
        self.assertFalse(integrity._same_source_article(*rows))
        self.assertEqual(integrity._distinct_publisher_headlines(rows),rows)
        self.assertTrue(all('render_withheld'not in row for row in rows))

    def test_oct21_publisher_selection_preserves_negation_word_order_and_counts(self):
        fixture,now=self.oct21_stage_fixture()
        for title in ('이란, 종전협상 지연하지 않는다 - 연합뉴스TV',
                      '트럼프, 이란에 타격 주려 종전협상 지연 - 연합뉴스TV',
                      '이란, 종전협상 30일 지연 - 연합뉴스TV'):
            rows=copy.deepcopy(fixture['articles'][:2]);rows[1]['title_original']=rows[1]['title_ko']=title
            with self.subTest(title=title),patch.object(integrity.body_parallel,'_safe_enrich'):
                text=integrity.build_alert(rows,[],now)
                self.assertIn(rows[0]['link'],text);self.assertIn(rows[1]['link'],text)

    def test_oct21_saved_full_candidates_pass_existing_final_gate(self):
        fixture,now=self.oct21_stage_fixture();rows=copy.deepcopy(fixture['articles'])
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            root=Path(folder)
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,root/name))
            stack.enter_context(patch.object(integrity.body_parallel,'_safe_enrich'))
            text=integrity.build_alert(rows,fixture['markets'],now)
            receipt=evidence.alert_receipt(rows,fixture['markets'],now,text,fixture['market_source_status'])
            ids=[x['id']for x in receipt['articles']if x['rendered']]
            watch.ALERT.write_text(text,encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt),encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':ids}),encoding='utf-8')
            integrity.verify_alert()
            self.assertTrue(all(x['classification_color']=='yellow'for x in receipt['articles']if x['rendered']))
            self.assertNotIn('🟢',text);self.assertNotIn('🔴',text)

    def test_oct21_original_same_hash_wrong_stage_is_rejected(self):
        fixture,now=self.oct21_stage_fixture();rows=copy.deepcopy(fixture['articles'][2:4])
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            root=Path(folder)
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,root/name))
            stack.enter_context(patch.object(integrity.body_parallel,'_safe_enrich'))
            text=integrity.build_alert(rows,fixture['markets'],now)
            text=text.replace('🟡 [','🟢 [')
            receipt=evidence.alert_receipt(rows,fixture['markets'],now,text,fixture['market_source_status'])
            for row in receipt['articles']:row['classification_color']='green'
            watch.ALERT.write_text(text,encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt),encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[x['id']for x in receipt['articles']if x['rendered']]}),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def blockade_attack_fixture(self):
        path=Path(__file__).parent/'test_fixtures/war_blockade_attack_39511535962.json'
        value=json.loads(path.read_text(encoding='utf-8'))
        return value,dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def test_blockade_saved_future_attack_denial_is_statement(self):
        fixture,_=self.blockade_attack_fixture();row=copy.deepcopy(fixture['articles'][0])
        self.assertEqual(integrity.non_military_kind(row),'military_position')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'미국·이란 · 공격 부인·봉쇄 유지 입장')

    def test_blockade_denial_clears_escalation_and_retains_both_clauses(self):
        fixture,now=self.blockade_attack_fixture();row=copy.deepcopy(fixture['articles'][0])
        _,tags=integrity.score_item(row,now)
        self.assertNotIn('확전',tags);self.assertFalse(row.get('signals_ko'))
        with patch.object(integrity.body_parallel,'_safe_enrich'):
            text=integrity.build_alert([row],[],now)
        self.assertIn(html.escape(row['title_original']),text)
        self.assertIn('미국·이란 · 공격 부인·봉쇄 유지 입장',text)
        self.assertNotIn('🟢',text);self.assertNotIn('🔴',text)

    def test_blockade_does_not_hide_separate_completed_action(self):
        for ending in ('이란 미사일 발사','이란 공습했다'):
            with self.subTest(ending=ending):
                row=article('백악관 이란 공격하지 않을 것…호르무즈 봉쇄는 유지; '+ending)
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row),'red')

    def test_blockade_saved_attack_strength_precedes_negotiation_background(self):
        fixture,now=self.blockade_attack_fixture();row=copy.deepcopy(fixture['articles'][4])
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row),'red')
        self.assertEqual(integrity.topic_label(row),'이란 · 선박 공격 강화 보도')
        _,tags=integrity.score_item(row,now)
        self.assertNotIn('협상 교착·지연 보도',tags)
        self.assertFalse(row.get('signals_ko'))

    def test_blockade_planned_denied_strength_is_not_completed_action(self):
        for title in ('이란, 선박 공격 강화 예고','이란, 선박 공격 강화 계획',
                      '이란, 선박 공격 강화 부인','이란, 선박 공격 강화하지 않겠다'):
            with self.subTest(title=title):
                row=article(title)
                self.assertFalse(integrity._maritime_attack_expansion(row))

    def test_blockade_current_full_body_and_original_wrong_hash_gate(self):
        fixture,now=self.blockade_attack_fixture();rows=copy.deepcopy(fixture['articles'])
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            root=Path(folder)
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch,attr,root/name))
            stack.enter_context(patch.object(integrity.body_parallel,'_safe_enrich'))
            text=integrity.build_alert(rows,fixture['markets'],now)
            receipt=evidence.alert_receipt(rows,fixture['markets'],now,text,fixture['market_source_status'])
            shown=[x for x in receipt['articles']if x['rendered']]
            self.assertEqual([x['id']for x in shown],[rows[i]['id']for i in (0,1,3,4)])
            self.assertEqual([x['classification_color']for x in shown],['yellow','yellow','yellow','red'])
            watch.ALERT.write_text(text,encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt),encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[x['id']for x in shown]}),encoding='utf-8')
            integrity.verify_alert()
            self.assertIn('실제 공격·해상안보·운영 위험',text)
            original=copy.deepcopy(fixture['articles']);oldtext=fixture['original_alert']
            oldreceipt=evidence.alert_receipt(original,fixture['markets'],now,oldtext,fixture['market_source_status'])
            self.assertEqual(oldreceipt['alert_sha256'],fixture['provenance']['alert_sha256'])
            watch.ALERT.write_text(oldtext,encoding='utf-8');watch.AUDIT.write_text(json.dumps(oldreceipt),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):integrity.verify_alert()

    def energy_operation_fixture(self):
        value=json.loads((Path(__file__).parent/'test_fixtures/war_energy_operation_39436762007.json').read_text(encoding='utf-8'))
        return value,dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def test_energy_operation_saved_active_predicate_preserves_actual_title(self):
        fixture,now=self.energy_operation_fixture();row=copy.deepcopy(fixture['articles'][0])
        self.assertTrue(integrity._headline_energy_operation(row));self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row),'red')
        self.assertEqual(integrity.topic_label(row),'우크라이나·러시아 · 에너지 시설 공격 확대 보도')
        self.assertEqual(integrity._display_headline(row),row['title_original'])

    def test_energy_operation_completed_predicates_keep_target_without_adding_actors(self):
        for title,topic in (('Russian forces resume strikes against energy infrastructure in Ukraine','우크라이나·러시아'),
                            ('Iran launched attacks on nuclear facilities','이란')):
            with self.subTest(title=title):
                row=article(title)
                self.assertTrue(integrity._headline_energy_operation(row));self.assertEqual(integrity.final_color(row),'red')
                self.assertTrue(integrity.topic_label(row).startswith(topic+' · '))
                self.assertEqual(integrity._display_headline(row),title)

    def test_energy_operation_future_denied_nominal_actions_do_not_match_actual_predicate(self):
        for title in ('Russia will expand attacks on energy facilities in Ukraine',
                      'Russia plans to expand attacks on energy facilities in Ukraine',
                      'Russia does not expand attacks on energy facilities in Ukraine',
                      'Russia denies expanding attacks on energy facilities in Ukraine',
                      'Officials discuss Russia expanding attacks on energy facilities in Ukraine'):
            with self.subTest(title=title):self.assertFalse(integrity._headline_energy_operation(article(title)))

    def test_energy_operation_scoring_discards_old_negotiation_cache(self):
        fixture,now=self.energy_operation_fixture();row=copy.deepcopy(fixture['articles'][0])
        integrity.score_item(row,now)
        self.assertEqual(row['tags'],['에너지 시설 공격 확대 보도'])
        self.assertEqual(row['signals_ko'],[]);self.assertEqual(row['forced_tags'],[])

    def test_energy_operation_separate_diplomatic_clause_keeps_real_action(self):
        row=article('Russia expands attacks on energy facilities; Trump discusses peace talks')
        self.assertIsNone(integrity.non_military_kind(row));self.assertEqual(integrity.final_color(row),'red')
        self.assertIn('에너지 시설 공격 확대 보도',integrity.topic_label(row))

    def test_energy_operation_whole_final_gate_rejects_original_same_hash_wrong_summary(self):
        fixture,now=self.energy_operation_fixture();before=watch.STATE.read_bytes();rows=copy.deepcopy(fixture['articles'])
        with patch.object(integrity.body_parallel,'_safe_enrich'),patch.object(watch,'market_source_status',fixture['market_source_status'],create=True):text=integrity.build_alert(rows,fixture['markets'],now)
        self.assertIn(html.escape(rows[0]['title_original']),text);self.assertNotIn('후속 협상 실무 의제',text)
        receipt=evidence.alert_receipt(rows,fixture['markets'],now,text,fixture['market_source_status'])
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch,attr,Path(folder)/name))
            watch.ALERT.write_text(text,encoding='utf-8');watch.PENDING.write_text(json.dumps({'ids':[rows[0]['id']]}),encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8');integrity.verify_alert()
            badtext=fixture['original_alert'];badreceipt=evidence.alert_receipt(fixture['articles'],fixture['markets'],now,badtext,fixture['market_source_status'])
            self.assertEqual(badreceipt['alert_sha256'],fixture['provenance']['alert_sha256'])
            watch.ALERT.write_text(badtext,encoding='utf-8');watch.AUDIT.write_text(json.dumps(badreceipt,ensure_ascii=False),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(),before)

    def test_current_stage_saved_headline_classification_and_named_actors(self):
        fixture,now=self.current_stage_fixture()
        expected={0:('diplomatic_position','yellow','미국·이란 · 협상 교착·지연 보도'),
                  1:('diplomatic_position','yellow','미국·우크라이나 · 위해 의도 부인·설명'),
                  2:(None,'red','후티·예멘 · 공습·공격 피해 보도'),
                  4:('diplomatic_plan','yellow','우크라이나·러시아 · 휴전 제안')}
        for i,(kind,color,topic) in expected.items():
            row=copy.deepcopy(fixture['articles'][i])
            with self.subTest(title=row['title_original']):
                self.assertEqual(integrity.non_military_kind(row),kind)
                self.assertEqual(integrity.final_color(row),color)
                self.assertEqual(integrity.topic_label(row),topic)

    def test_current_stage_uses_ordered_original_instead_of_translation_or_cached_summary(self):
        fixture,_=self.current_stage_fixture()
        for i in (0,1,2,4):
            row=copy.deepcopy(fixture['articles'][i]);row['title_ko']='이전 사건의 휴전 발표'
            with self.subTest(title=row['title_original']):
                self.assertEqual(integrity._display_headline(row),row['title_original'])

    def test_current_stage_clears_inferred_escalation_and_stalemate_summary_cache(self):
        fixture,now=self.current_stage_fixture()
        for i,label in ((0,'협상 교착·지연 보도'),(1,'위해 의도 부인·설명'),
                        (2,'공습·공격 피해 보도'),(4,'휴전 제안')):
            row=copy.deepcopy(fixture['articles'][i]);row['forced_tags']=['확전'];row['signals_ko']=['다른 사건 배경']
            with self.subTest(title=row['title_original']):
                integrity.score_item(row,now)
                self.assertEqual(row['tags'],[label]);self.assertEqual(row['signals_ko'],[])
                self.assertEqual(row['forced_tags'],[])

    def test_current_stage_harm_intent_denial_is_a_statement_even_with_attack_background(self):
        fixture,_=self.current_stage_fixture()
        titles=("Trump isn't out to hurt Ukraine, Rubio tells Zelensky",
                'Trump is not trying to harm Ukraine, Rubio says',
                '트럼프, 우크라이나를 해치려는 것이 아니다…루비오가 젤렌스키에게 설명')
        for title in titles:
            row=article(title);row['description']=fixture['articles'][1]['description']
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(row),'diplomatic_position')
                self.assertEqual(integrity.final_color(row),'yellow')
                self.assertNotIn('러시아',integrity.topic_label(row))

    def test_current_stage_separate_actual_operations_are_not_hidden_by_statement(self):
        titles=("Trump isn't out to hurt Ukraine; Russia launches new airstrikes",
                'Iran prolongs talks in stalemate; Iran launches new attacks',
                '우크라이나, 30일 휴전 제안…러시아 미사일 발사')
        for title in titles:
            with self.subTest(title=title):
                self.assertIsNone(integrity.non_military_kind(article(title)))
                self.assertEqual(integrity.final_color(article(title)),'red')

    def test_current_stage_stalemate_does_not_invent_israel_or_new_hostilities(self):
        fixture,now=self.current_stage_fixture();row=copy.deepcopy(fixture['articles'][0])
        with patch.object(integrity.body_parallel,'_safe_enrich'):
            text=integrity.build_alert([row],[],now)
        self.assertIn(html.escape(row['title_original']),text)
        self.assertIn('미국·이란 · 협상 교착·지연 보도',text)
        self.assertNotIn('이스라엘',text);self.assertNotIn('적대행위 재개 가능성이 거론',text)
        self.assertNotIn('미국 중간고사',text);self.assertNotIn('🟢',text)

    def test_current_stage_deferred_summit_question_keeps_named_participants(self):
        fixture,now=self.current_stage_fixture();row=copy.deepcopy(fixture['articles'][5])
        self.assertFalse(row['rendered'])
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_analysis')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'미국·중국·러시아 · 정상회담·담판 가능성 해설')
        with patch.object(integrity.body_parallel,'_safe_enrich'):text=integrity.build_alert([row],[],now)
        self.assertIn(html.escape(row['title_original']),text)
        self.assertIn('젤렌스키는 빠져라',text);self.assertNotIn('미국·우크라이나·중국·러시아',text)
        self.assertNotIn('🟢',text)

    def test_current_stage_separate_operation_wins_over_summit_question(self):
        row=article('트럼프, 푸틴·시진핑과 종전 담판 짓나…러시아 미사일 발사')
        self.assertIsNone(integrity.non_military_kind(row));self.assertEqual(integrity.final_color(row),'red')

    def test_current_stage_ceasefire_proposal_remains_proposal(self):
        for title in ('우크라이나는 러시아 석유 시설에 대한 30일간의 휴전을 제안했다.',
                      'Ukraine proposes a 30-day ceasefire on Russian oil facilities',
                      '양측에 30일 휴전을 제안했다'):
            with self.subTest(title=title):
                row=article(title)
                self.assertEqual(integrity.non_military_kind(row),'diplomatic_plan')
                self.assertEqual(integrity.final_color(row),'yellow')
                self.assertIn('휴전 제안',integrity.topic_label(row))

    def test_current_stage_denied_proposal_and_bilateral_implementation_keep_distinct_stages(self):
        for title in ('우크라이나, 30일 휴전 제안 부인',
                      'Ukraine denies proposing a 30-day ceasefire'):
            with self.subTest(title=title):
                row=article(title)
                self.assertEqual(integrity.non_military_kind(row),'diplomatic_position')
                self.assertIn('휴전 제안 부인',integrity.topic_label(row))
                self.assertEqual(integrity.final_color(row),'yellow')
        row=article('러시아·우크라이나, 정식 휴전 합의…양측 공격 중단 이행 확인')
        self.assertIsNone(integrity.non_military_kind(row));self.assertEqual(integrity.final_color(row),'green')

    def test_current_stage_english_casualty_count_retains_only_named_yemen_scope(self):
        for count in ('73','1,073'):
            title='Death toll from Houthi attack on Yemen training camp rises to '+count
            row=article(title)
            with self.subTest(count=count),patch.object(integrity.body_parallel,'_safe_enrich'):
                text=integrity.build_alert([row],[],NOW)
                self.assertTrue(integrity._headline_attack_casualties(row));self.assertEqual(integrity.final_color(row),'red')
                self.assertIn('후티·예멘 · 공습·공격 피해 보도',text)
                self.assertIn(title,text);self.assertNotIn('사우디',text)

    def test_current_stage_unconfirmed_or_forecast_casualties_are_not_completed_count(self):
        for title in ('Death toll from Houthi attack on Yemen camp may rise to 73',
                      'Officials deny death toll from Houthi attack on Yemen camp rose to 73'):
            with self.subTest(title=title):self.assertFalse(integrity._headline_attack_casualties(article(title)))

    def test_current_stage_actual_sent_same_hash_wrong_body_is_rejected(self):
        fixture,now=self.current_stage_fixture();text=fixture['original_alert']
        receipt=evidence.alert_receipt(fixture['articles'],fixture['markets'],now,text,fixture['market_source_status'])
        self.assertEqual(receipt['alert_sha256'],fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch,attr,Path(folder)/name))
            watch.ALERT.write_text(text,encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[r['id']for r in receipt['articles']if r['rendered']]}),encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):integrity.verify_alert()

    def test_current_stage_saved_selection_whole_gate_without_source_or_state_change(self):
        fixture,now=self.current_stage_fixture();rows=copy.deepcopy(fixture['articles']);before=watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel,'_safe_enrich'),patch.object(watch,'market_source_status',fixture['market_source_status'],create=True):
            text=integrity.build_alert(rows,fixture['markets'],now)
        receipt=evidence.alert_receipt(rows,fixture['markets'],now,text,fixture['market_source_status'])
        shown=[r for r in receipt['articles']if r['rendered']]
        self.assertEqual([r['id']for r in shown],[fixture['articles'][i]['id']for i in (0,1,2,4)])
        self.assertEqual([r['classification_color']for r in shown],['yellow','yellow','red','yellow'])
        self.assertEqual(rows[3]['render_withheld'],'origin_publication_stale_or_future')
        for row in shown:self.assertIn(html.escape(row['title_original']),text)
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch,attr,Path(folder)/name))
            watch.ALERT.write_text(text,encoding='utf-8');watch.PENDING.write_text(json.dumps({'ids':[r['id']for r in shown]}),encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8');integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(),before)

    def test_tanker_route_actual_movement_preserves_count_and_named_route(self):
        fixture,now=self.tanker_route_fixture();row=copy.deepcopy(fixture['articles'][3])
        self.assertEqual(integrity.non_military_kind(row),'maritime_routing')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'한국·호르무즈·수에즈 · 선박 항로·운송 보도')
        self.assertEqual(integrity._display_headline(row),row['title_original'])
        integrity.score_item(row,now)
        self.assertEqual(row['tags'],['선박 항로·운송 보도']);self.assertEqual(row['signals_ko'],[]);self.assertEqual(row['forced_tags'],[])

    def test_tanker_route_no_inferred_crude_cargo_and_planning_keeps_original_words(self):
        for title in ('한국 유조선 19척 우회 운송…수에즈 경유 귀항',
                      '한국 유조선, 호르무즈 우회 운항 검토',
                      'Tankers reroute around the blockade'):
            row=article(title)
            with self.subTest(title=title),patch.object(integrity.body_parallel,'_safe_enrich'):
                self.assertEqual(integrity.non_military_kind(row),'maritime_routing')
                text=integrity.build_alert([row],[],NOW)
                self.assertIn(html.escape(title),text)
                self.assertNotIn('원유·연료 운송',text)
                self.assertNotIn('확전',row['tags'])

    def test_tanker_route_preserves_attacks_and_existing_explicit_oil_shipping(self):
        for title in ('한국 유조선 우회 운송…미사일 발사',
                      '호르무즈 한국 유조선 피격…수에즈 우회 운항'):
            with self.subTest(title=title):self.assertNotEqual(integrity.non_military_kind(article(title)),'maritime_routing')
        row=article('호르무즈 봉쇄 속 한국 유조선 18척 원유 운송')
        self.assertEqual(integrity.non_military_kind(row),'maritime_shipping')

    def test_tanker_route_saved_full_gate_rejects_old_same_hash_escalation_tag(self):
        fixture,now=self.tanker_route_fixture();before=watch.STATE.read_bytes()
        rows=copy.deepcopy(fixture['articles'])
        with patch.object(integrity.body_parallel,'_safe_enrich'),patch.object(watch,'market_source_status',fixture['market_source_status'],create=True):
            text=integrity.build_alert(rows,fixture['markets'],now);shown=[x for x in rows if x['link']in html.unescape(text)]
            self.assertEqual([x['classification_color']for x in shown],['yellow','yellow','red','yellow'])
            self.assertIn('19척 우회 운송',text);self.assertIn('한국·호르무즈·수에즈',text)
            receipt=evidence.alert_receipt(rows,fixture['markets'],now,text)
            with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
                for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch,attr,Path(folder)/name))
                watch.ALERT.write_text(text,encoding='utf-8');watch.PENDING.write_text(json.dumps({'ids':[x['id']for x in shown]}),encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8');integrity.verify_alert()
        wrong=fixture['dryrun_alert'].strip();receipt=evidence.alert_receipt(fixture['articles'],fixture['markets'],now,wrong)
        self.assertEqual(receipt['alert_sha256'],fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory()as folder,ExitStack()as stack:
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch,attr,Path(folder)/name))
            watch.ALERT.write_text(wrong,encoding='utf-8');watch.PENDING.write_text(json.dumps({'ids':[x['id']for x in fixture['articles']if x['rendered']]}),encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(),before)

    def test_market_claim_actual_bourse_reaction_is_not_a_new_operation(self):
        fixture, _ = self.market_claim_fixture(); row = fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'market_reaction')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '걸프 증시 · 증시 반응 보도')
        self.assertEqual(integrity._display_headline(row), row['title_original'])

    def test_market_claim_move_and_claim_both_required(self):
        for title in ('Gulf stocks fall after Houthis claim attacks on Saudi sites',
                      '후티가 사우디 공격을 주장하자 걸프 증시 하락'):
            with self.subTest(title=title): self.assertEqual(integrity.non_military_kind(article(title)), 'market_reaction')
        for title in ('후티, 사우디 공항 공격 주장', 'Gulf bourses retreat after Saudi airport attack'):
            with self.subTest(title=title): self.assertNotEqual(integrity.non_military_kind(article(title)), 'market_reaction')

    def test_market_claim_separate_actual_action_preserved(self):
        for title in ('Gulf bourses retreat after Houthis claim attacks…Iran launches attacks',
                      '후티가 공격을 주장하자 걸프 증시 하락…사우디 공습 개시'):
            with self.subTest(title=title):
                self.assertIsNone(integrity.non_military_kind(article(title)))
                self.assertEqual(integrity.final_color(article(title)), 'red')

    def test_market_claim_score_clears_attack_background_cache(self):
        fixture, now = self.market_claim_fixture(); row = copy.deepcopy(fixture['articles'][0])
        row.update(tags=['확전'], signals_ko=['새로운 공격 확대'], forced_tags=['확전'])
        integrity.score_item(row, now)
        self.assertEqual(row['tags'], ['증시 반응 보도'])
        self.assertEqual(row['signals_ko'], []); self.assertEqual(row['forced_tags'], [])

    def test_market_claim_actual_single_full_gate_and_old_body_rejection(self):
        fixture, now = self.market_claim_fixture(); before = watch.STATE.read_bytes()
        for selected in (fixture['articles'][:1], fixture['articles']):
            rows = copy.deepcopy(selected)
            with self.subTest(candidates=len(rows)), patch.object(integrity.body_parallel,'_safe_enrich'), patch.object(watch,'market_source_status',fixture['market_source_status'],create=True):
                text=integrity.build_alert(rows,fixture['markets'],now)
                shown=[row for row in rows if row['link'] in html.unescape(text)]
                self.assertIn('걸프 증시 · 증시 반응 보도',text)
                self.assertIn(html.escape(fixture['articles'][0]['title_original']),text)
                receipt=evidence.alert_receipt(rows,fixture['markets'],now,text)
                with tempfile.TemporaryDirectory() as folder,ExitStack() as stack:
                    for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch,attr,Path(folder)/name))
                    watch.ALERT.write_text(text,encoding='utf-8');watch.PENDING.write_text(json.dumps({'ids':[x['id'] for x in shown]}),encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
                    integrity.verify_alert()
        wrong=fixture['dryrun_alert'].strip(); rows=fixture['articles'];receipt=evidence.alert_receipt(rows,fixture['markets'],now,wrong)
        self.assertEqual(receipt['alert_sha256'],fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder,ExitStack() as stack:
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch,attr,Path(folder)/name))
            watch.ALERT.write_text(wrong,encoding='utf-8');watch.PENDING.write_text(json.dumps({'ids':[x['id'] for x in rows if x['rendered']]}),encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(),before)

    def test_withdrawal_actual_possibility_preserves_us_iran_and_source_title(self):
        fixture, _ = self.withdrawal_fixture(); row = fixture['articles'][4]
        self.assertEqual(integrity.non_military_kind(row), 'military_position')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·이란 · 군사 개입·철수 입장')
        self.assertEqual(integrity._display_headline(row), row['title_original'])

    def test_withdrawal_modal_variants_and_denial_remain_statements(self):
        for title in ('트럼프 "미국은 이란 전쟁에서 철수할 수 없다"',
                      '미군, 이란 전쟁에서 철수 가능성 언급',
                      'Trump: U.S. troops can withdraw from the Iran war',
                      'Trump: U.S. forces cannot withdraw from the Iran war'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'military_position')
                self.assertEqual(integrity.final_color(article(title)), 'yellow')
                self.assertEqual(integrity._display_headline(article(title)), title)

    def test_withdrawal_possibility_keeps_actual_action_and_company_boundaries(self):
        row = article('미국, 이란 전쟁에서 철수할 수 있다…이란 공습 개시')
        self.assertIsNone(integrity.non_military_kind(row)); self.assertEqual(integrity.final_color(row), 'red')
        for title in ('미군, 이란 전쟁에서 병력 철수를 완료했다',
                      '미국 기업, 이란 전쟁 때문에 공장에서 철수할 수 있다'):
            with self.subTest(title=title): self.assertNotEqual(integrity.non_military_kind(article(title)), 'military_position')

    def test_corporate_spending_actual_windfall_is_not_observed_oil_price_or_hormuz(self):
        fixture, _ = self.withdrawal_fixture(); row = fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'corporate_spending')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '석유기업 · 기업 투자·자본배분 보도')
        self.assertEqual(integrity._display_headline(row), row['title_original'])

    def test_corporate_spending_does_not_relabel_plain_oil_supply_or_actual_attack(self):
        row = article('Oil majors review capital spending and dividends after Iran war windfall')
        self.assertEqual(integrity.non_military_kind(row), 'corporate_spending')
        for title in ('Iran war threatens oil supply recovery',
                      'U.S. defense spending rises during Iran war',
                      'Oil majors review spending…Iran launches attacks'):
            with self.subTest(title=title): self.assertNotEqual(integrity.non_military_kind(article(title)), 'corporate_spending')

    def test_withdrawal_and_corporate_spending_clear_background_cache_on_score(self):
        fixture, now = self.withdrawal_fixture()
        for index, kind in ((0, 'corporate_spending'), (4, 'military_position')):
            row = copy.deepcopy(fixture['articles'][index]); row.update(tags=['확전','시장파급'], signals_ko=['에너지 휴전 발표'], forced_tags=['확전'])
            integrity.score_item(row, now)
            self.assertEqual(row['tags'], [integrity.KIND_LABELS[kind]])
            self.assertEqual(row['signals_ko'], []); self.assertEqual(row['forced_tags'], [])

    def test_withdrawal_and_corporate_spending_saved_single_and_full_candidates_gate(self):
        fixture, now = self.withdrawal_fixture(); before = watch.STATE.read_bytes()
        for selected in ([fixture['articles'][0]], [fixture['articles'][4]], fixture['articles']):
            rows = copy.deepcopy(selected)
            with self.subTest(candidates=len(rows)), patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
                text = integrity.build_alert(rows, fixture['markets'], now)
                shown = [row for row in rows if row['link'] in html.unescape(text)]
                self.assertTrue(shown)
                self.assertNotIn('호르무즈', text)
                self.assertNotIn('원유 가격에 직접 반영', text)
                self.assertNotIn('🟢', text)
                receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
                with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                    for attr, name in {'ALERT':'alert.txt', 'PENDING':'pending.json', 'AUDIT':'evidence.json'}.items():
                        stack.enter_context(patch.object(watch, attr, Path(folder)/name))
                    watch.ALERT.write_text(text, encoding='utf-8')
                    watch.PENDING.write_text(json.dumps({'ids':[row['id'] for row in shown]}), encoding='utf-8')
                    watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                    integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_publication_stage_actual_negotiation_is_contact_not_implemented_peace(self):
        fixture, _ = self.publication_stage_fixture()
        row = fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_contact')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertIn('미국·우크라이나·러시아', integrity.topic_label(row))
        self.assertEqual(integrity._display_headline(row), row['title_original'])

    def test_publication_stage_actual_bombing_rumor_question_is_not_attack(self):
        fixture, _ = self.publication_stage_fixture()
        row = fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row), 'military_analysis')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertIn('미국·이스라엘·이란', integrity.topic_label(row))
        self.assertEqual(integrity._display_headline(row), row['title_original'])

    def test_publication_stage_talks_keep_real_ceasefire_and_separate_attack(self):
        for title in ('미 특사, 젤렌스키와 평화 협상…이어 러시아행',
                      'U.S. envoy meets Zelensky for peace talks, then heads to Russia'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'diplomatic_contact')
                self.assertEqual(integrity.final_color(article(title)), 'yellow')
        row = article('우크라이나·러시아, 양측 휴전 합의…오늘부터 발효')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'green')
        row = article('러시아, 젤렌스키와 종전 협상…우크라이나 공습 개시')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'red')

    def test_publication_stage_rumor_does_not_hide_separate_actual_action(self):
        for title in ('이란 폭격설 힘 얻나', '선거 후 이란 공습설 확산되나?'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'military_analysis')
                self.assertEqual(integrity.final_color(article(title)), 'yellow')
        for title in ('이란 폭격설 힘 얻나…미국 공습 개시',
                      '이란 공습설 확산되나…이스라엘 미사일 발사'):
            with self.subTest(title=title):
                self.assertIsNone(integrity.non_military_kind(article(title)))
                self.assertEqual(integrity.final_color(article(title)), 'red')

    def test_publication_stage_explicit_iso_timezone_and_milliseconds(self):
        expected = dt.datetime(2026, 10, 20, 1, 5, 49, 543000, tzinfo=watch.KST)
        for value in ('2026-10-19T16:05:49.543Z', '2026-10-19T16:05:49.543+00:00',
                      '2026-10-20T01:05:49.543+09:00'):
            with self.subTest(value=value): self.assertEqual(watch.parse_pub(value), expected)
        for value in ('2026-10-19', '2026-10-19T16:05:49', 'bad date', ''):
            with self.subTest(value=value): self.assertIsNone(watch.parse_pub(value))

    def test_publication_stage_unknown_time_cannot_bypass_special_score(self):
        for value in ('', 'bad date', '2026-10-20', '2026-10-20T01:05:49'):
            row = article('사우디, 미사일 공격에 국제투자회의 연기')
            row['published'] = value
            with self.subTest(value=value): self.assertEqual(integrity.score_item(row, NOW), (0, []))

    def test_publication_stage_actual_old_iso_cannot_be_new_candidate(self):
        fixture, now = self.publication_stage_fixture()
        row = fixture['articles'][3]
        self.assertGreater(watch.age_minutes(row, now), 3 * 60)
        self.assertEqual(integrity.score_item(row, now), (0, []))

    def test_publication_stage_recent_iso_remains_eligible_with_exact_time(self):
        row = article('사우디, 미사일 공격에 국제투자회의 연기')
        row['published'] = (NOW - dt.timedelta(minutes=25)).astimezone(dt.timezone.utc).isoformat()
        self.assertEqual(watch.age_minutes(row, NOW), 25)
        self.assertGreater(integrity.score_item(row, NOW)[0], 0)
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([row], [], NOW)
        self.assertIn(row['link'], text)
        self.assertIn('25분 경과', text)

    def test_publication_stage_future_cannot_bypass_special_score(self):
        row = article('사우디, 미사일 공격에 국제투자회의 연기')
        row['published'] = format_datetime(NOW + dt.timedelta(minutes=6))
        self.assertEqual(integrity.score_item(row, NOW), (0, []))

    def test_publication_stage_render_excludes_unknown_future_and_old_keeps_current(self):
        for stamp in ('bad date', format_datetime(NOW + dt.timedelta(minutes=6)),
                      (NOW - dt.timedelta(hours=4)).isoformat()):
            held = article('사우디, 미사일 공격에 국제투자회의 연기', link='https://example.org/held')
            held.update(id='held', published=stamp)
            current = article('러시아, 우크라이나 공습 개시', link='https://example.org/current')
            current['id'] = 'current'
            with self.subTest(stamp=stamp), patch.object(integrity.body_parallel, '_safe_enrich'):
                text = integrity.build_alert([held, current], [], NOW)
                self.assertNotIn(held['link'], text)
                self.assertTrue(held.get('render_withheld'))
                self.assertIn(current['link'], text)

    def test_publication_stage_rejected_input_corrected_full_gate_and_state(self):
        fixture, now = self.publication_stage_fixture()
        rows = copy.deepcopy(fixture['articles']); before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
            shown = [row for row in rows if row['link'] in html.unescape(text)]
            self.assertEqual([row['id'] for row in shown], [row['id'] for row in rows[:3]])
            self.assertEqual([row['classification_color'] for row in shown], ['yellow', 'yellow', 'red'])
            self.assertEqual(rows[3]['render_withheld'], 'discovery_publication_stale')
            self.assertNotIn('🟢', text); self.assertIn('폭격설', text); self.assertIn('53명 사망', html.unescape(text))
            receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
            with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                for attr, name in {'ALERT':'alert.txt', 'PENDING':'pending.json', 'AUDIT':'evidence.json'}.items():
                    stack.enter_context(patch.object(watch, attr, Path(folder)/name))
                watch.ALERT.write_text(text, encoding='utf-8')
                watch.PENDING.write_text(json.dumps({'ids':[row['id'] for row in shown]}), encoding='utf-8')
                watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                integrity.verify_alert()
            self.assertFalse(receipt['articles'][3]['rendered'])
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_publication_stage_final_gate_rechecks_unknown_and_future_receipt_dates(self):
        row = article('사우디, 미사일 공격에 국제투자회의 연기')
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([row], [], NOW)
        for stamp in ('bad date', format_datetime(NOW + dt.timedelta(minutes=6))):
            forged = copy.deepcopy(row); forged['published'] = stamp
            receipt = evidence.alert_receipt([forged], [], NOW, text)
            with self.subTest(stamp=stamp), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                for attr, name in {'ALERT':'alert.txt', 'PENDING':'pending.json', 'AUDIT':'evidence.json'}.items():
                    stack.enter_context(patch.object(watch, attr, Path(folder)/name))
                watch.ALERT.write_text(text, encoding='utf-8')
                watch.PENDING.write_text(json.dumps({'ids':[row['id']]}), encoding='utf-8')
                watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                with self.assertRaisesRegex(RuntimeError, 'unverified or future discovery publication'):
                    integrity.verify_alert()

    def test_attack_cause_delay_actual_current_event_is_postponement(self):
        fixture, _ = self.attack_cause_delay_fixture();row=fixture['articles'][3]
        self.assertEqual(row['id'],'e63492b9b171333801b9')
        self.assertEqual(integrity.non_military_kind(row),'operational_disruption')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertIn('행사·운영 일정 변경 보도',integrity.topic_label(row))
        self.assertEqual(integrity._display_headline(row),row['title_original'])

    def test_attack_cause_delay_variants_and_separate_action(self):
        for cause in ('미사일 공격에','미사일 공격으로','공습에','폭격으로'):
            title='사우디, 후티 '+cause+' 국제투자회의 내년으로 연기'
            with self.subTest(title=title):self.assertEqual(integrity.non_military_kind(article(title)),'operational_disruption')
        for title in ('사우디, 후티 공격에 나섰다…국제투자회의 내년으로 연기',
                      '사우디, 후티 미사일 공격에 국제투자회의 내년으로 연기…후티 공습 개시'):
            with self.subTest(title=title):
                self.assertNotEqual(integrity.non_military_kind(article(title)),'operational_disruption')
                self.assertEqual(integrity.final_color(article(title)),'red')

    def test_attack_cause_delay_actual4_full8_render_gate_and_wrong_body(self):
        fixture,now=self.attack_cause_delay_fixture();before=watch.STATE.read_bytes()
        for count in (4,len(fixture['articles'])):
            rows=copy.deepcopy(fixture['articles'][:count])
            with self.subTest(candidates=count),patch.object(integrity.body_parallel,'_safe_enrich'),patch.object(watch,'market_source_status',fixture['market_source_status'],create=True):
                text=integrity.build_alert(rows,fixture['markets'],now);shown=[x for x in rows if x['link'] in html.unescape(text)]
                self.assertEqual([x['id'] for x in shown],[x['id'] for x in rows[:4]])
                self.assertEqual([x['classification_color'] for x in shown],['yellow']*4)
                self.assertIn('국제투자회의 내년으로 연기',text)
                self.assertIn('조건부 공격 중단 제안',text)
                self.assertIn('협상 지속·재개 의향',text)
                self.assertNotIn('🔴',text);self.assertNotIn('🟢',text)
                receipt=evidence.alert_receipt(rows,fixture['markets'],now,text)
                with tempfile.TemporaryDirectory() as folder,ExitStack() as stack:
                    for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch,attr,Path(folder)/name))
                    watch.ALERT.write_text(text,encoding='utf-8');watch.PENDING.write_text(json.dumps({'ids':[x['id'] for x in shown]}),encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8');integrity.verify_alert()
        rows=fixture['articles'][:4];wrong=fixture['sent_alert'].strip();receipt=evidence.alert_receipt(rows,fixture['markets'],now,wrong)
        self.assertEqual(receipt['alert_sha256'],fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder,ExitStack() as stack:
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch,attr,Path(folder)/name))
            watch.ALERT.write_text(wrong,encoding='utf-8');watch.PENDING.write_text(json.dumps({'ids':[x['id'] for x in rows]}),encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(),before)

    def test_actual_conditional_support_and_negotiation_intent_are_not_implemented_peace(self):
        fixture, _ = self.conditional_support_fixture()
        for index in (1, 2):
            row = fixture['articles'][index]
            with self.subTest(title=row['title_original']):
                self.assertEqual(integrity.non_military_kind(row), 'diplomatic_plan')
                self.assertEqual(integrity.final_color(row), 'yellow')
                self.assertNotIn('호르무즈', integrity.topic_label(row))
        self.assertIn('조건부 공격 중단 제안', integrity.topic_label(fixture['articles'][1]))
        self.assertIn('협상 지속·재개 의향', integrity.topic_label(fixture['articles'][2]))

    def test_conditional_support_exchange_verbs_preserve_offer_stage(self):
        for term in ('주면', '지원하면', '제공하면', '공급하면', '받으면'):
            row = article('젤렌스키 "미국 패트리엇 ' + term + ' 러 공격 중단"')
            with self.subTest(title=row['title_original']):
                self.assertEqual(integrity.non_military_kind(row), 'diplomatic_plan')
                self.assertEqual(integrity.final_color(row), 'yellow')

    def test_conditional_support_denial_preserves_negation(self):
        for title in ('젤렌스키 "미국 패트리엇 주면 러 공격 중단하지 않겠다"',
                      '젤렌스키, 미국 패트리엇 주면 러 공격 중단한다는 제안 부인'):
            with self.subTest(title=title):
                row = article(title)
                self.assertEqual(integrity.non_military_kind(row), 'ceasefire_position')
                self.assertEqual(integrity.final_color(row), 'yellow')
                self.assertEqual(integrity._display_headline(row), title)

    def test_negotiation_intent_denial_is_a_position_not_peace(self):
        row = article('트럼프 "우크라이나 종전 협상 지속 의지 없다"')
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_position')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertIn('의향 부인', integrity.topic_label(row))

    def test_conditional_support_and_intent_keep_separate_actual_action(self):
        for title in ('젤렌스키 "패트리엇 주면 러 공격 중단"…후티 미사일 발사',
                      '트럼프 우크라이나 종전 협상 지속 의지…미국 공습 개시'):
            with self.subTest(title=title):
                row = article(title)
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row), 'red')
        self.assertEqual(integrity.final_color(article('미국·이란 양측 휴전 합의 체결·발효')), 'green')

    def test_conditional_support_score_clears_background_caches(self):
        fixture, now = self.conditional_support_fixture()
        for row in fixture['articles'][1:3]:
            with self.subTest(id=row['id']):
                row.update(signals_ko=['에너지 휴전 발표'], forced_tags=['휴전·평화'], deep_signal='과거 휴전')
                integrity.score_item(row, now)
                self.assertEqual(row['tags'], ['협상 추진·논의'])
                self.assertFalse(row['signals_ko'])
                self.assertFalse(row['forced_tags'])
                self.assertNotIn('deep_signal', row)

    def test_conditional_support_full_render_gate_keeps_three_yellow_one_red(self):
        fixture, now = self.conditional_support_fixture()
        before = watch.STATE.read_bytes()
        for count in (4, 8):
            rows = copy.deepcopy(fixture['articles'][:count])
            with self.subTest(candidates=count), patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
                text = integrity.build_alert(rows, fixture['markets'], now)
                shown = [row for row in rows if row['link'] in html.unescape(text)]
                self.assertEqual([row['id'] for row in shown], [row['id'] for row in rows[:4]])
                self.assertEqual([row['classification_color'] for row in shown], ['yellow','yellow','yellow','red'])
                self.assertNotIn('🟢', text)
                self.assertIn('조건부 공격 중단 제안', text)
                self.assertIn('협상 지속·재개 의향', text)
                self.assertIn('패트리엇', text)
                self.assertNotIn('이란·호르무즈', text)
                for row in shown[1:]:self.assertIn(html.escape(row['title_original']), text)
                receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
                with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                    for attr, name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch, attr, Path(folder)/name))
                    watch.ALERT.write_text(text, encoding='utf-8');watch.PENDING.write_text(json.dumps({'ids':[row['id'] for row in shown]}), encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                    integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_conditional_support_same_hash_old_dry_body_rejected(self):
        fixture, now = self.conditional_support_fixture();rows = fixture['articles'][:4];text = fixture['sent_alert'].strip()
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8');watch.PENDING.write_text(json.dumps({'ids':[row['id'] for row in rows]}), encoding='utf-8');watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):integrity.verify_alert()

    def test_actual_oil_shipping_source_roles(self):
        fixture, _ = self.oil_shipping_fixture()
        expected = ['maritime_shipping', 'oil_market', 'oil_pressure', 'oil_pressure',
                    None, None, 'diplomatic_plan', 'diplomatic_plan']
        for row, kind in zip(fixture['articles'], expected):
            with self.subTest(title=row['title_original']):
                self.assertEqual(integrity.non_military_kind(row), kind)
                self.assertEqual(integrity.final_color(row), 'red' if kind is None else 'yellow')

    def test_shipping_topic_uses_named_korean_vessel_and_route(self):
        fixture, _ = self.oil_shipping_fixture()
        topic = integrity.topic_label(fixture['articles'][0])
        self.assertIn('한국', topic)
        self.assertIn('홍해', topic)
        self.assertIn('원유', topic)
        self.assertNotIn('이란', topic)

    def test_supply_recovery_threat_is_not_a_threat_to_attack(self):
        for title in ('호르무즈 해협 공격으로 공급 회복 위협받으며 유가 5개월 최고치 유지',
                      'Oil prices stay at five-month high as Hormuz attacks threaten supply recovery'):
            with self.subTest(title=title):
                row = article(title)
                self.assertEqual(integrity.non_military_kind(row), 'oil_market')
                self.assertNotIn('군사 대응', integrity.topic_label(row))

    def test_oil_market_does_not_hide_actual_attack_or_explicit_attack_threat(self):
        for title in ('유가 5개월 최고치…후티 미사일 발사',
                      '한국 선박 원유 운송…후티 공습 개시',
                      '호르무즈 한국 선박 원유 운송 중 피격됐다',
                      '이란, 유가 압박 위해 호르무즈 선박 공격 확대'):
            with self.subTest(title=title):
                row = article(title)
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row), 'red')
        self.assertEqual(integrity.non_military_kind(article('후티 공격 예고…유가 5개월 최고치')), 'military_statement')
        self.assertEqual(integrity.non_military_kind(article('Iran threatens attacks as oil prices stay high')), 'military_statement')

    def test_maritime_expansion_plan_denial_not_executed_action(self):
        for title in ('이란, 호르무즈 선박 공격 확대 예고',
                      '이란, 호르무즈 선박 공격 확대 계획 검토',
                      '이란, 호르무즈 선박 공격 확대 보도 부인'):
            with self.subTest(title=title):
                self.assertFalse(integrity._maritime_attack_expansion(article(title)))

    def test_shipping_and_market_score_clear_old_event_cache(self):
        fixture, now = self.oil_shipping_fixture()
        for row in fixture['articles'][:4]:
            with self.subTest(id=row['id']):
                row['signals_ko'] = ['과거 공격 확대']
                row['forced_tags'] = ['확전']
                row['newidea_marks'] = ['과거 휴전']
                row['deep_signal'] = '과거 공격'
                integrity.score_item(row, now)
                self.assertNotIn('확전', row['tags'])
                self.assertFalse(row['signals_ko'])
                self.assertFalse(row['forced_tags'])
                self.assertNotIn('newidea_marks', row)
                self.assertNotIn('deep_signal', row)

    def test_negotiation_possibility_and_discussion_preserve_named_participants(self):
        fixture, _ = self.oil_shipping_fixture()
        self.assertIn('미국·이란', integrity.topic_label(fixture['articles'][6]))
        self.assertIn('파키스탄', integrity.topic_label(fixture['articles'][7]))
        self.assertNotEqual(integrity.final_color(article('美·이란 종전 협상 진전되나…이번 주 발표 가능성')), 'green')
        signed = article('미국·이란 양측 휴전 합의 체결·발효')
        self.assertIsNone(integrity.non_military_kind(signed))
        self.assertEqual(integrity.final_color(signed), 'green')

    def test_oil_shipping_actual4_and_full8_render_gate_without_state_write(self):
        fixture, now = self.oil_shipping_fixture()
        before = watch.STATE.read_bytes()
        for count in (4, 8):
            with self.subTest(candidates=count):
                rows = copy.deepcopy(fixture['articles'][:count])
                with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
                    text = integrity.build_alert(rows, fixture['markets'], now)
                shown = [row for row in rows if row['link'] in html.unescape(text)]
                self.assertEqual([row['id'] for row in shown], [row['id'] for row in rows[:4]])
                self.assertEqual([row['classification_color'] for row in shown], ['yellow']*4)
                self.assertNotIn('군사 대응·보복 발언', text)
                self.assertNotIn(' · 확전 · ', text)
                self.assertNotIn('이란·호르무즈', text)
                self.assertNotIn('🟢', text)
                for row in shown:
                    self.assertIn(html.escape(row['title_original']), text)
                self.assertEqual(text.count('제목 기준·본문 미확인'), 4)
                receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
                with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                    for attr, name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                        stack.enter_context(patch.object(watch, attr, Path(folder)/name))
                    watch.ALERT.write_text(text, encoding='utf-8')
                    watch.PENDING.write_text(json.dumps({'ids':[row['id'] for row in shown]}), encoding='utf-8')
                    watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                    integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_final_gate_rejects_same_hash_actual_oil_shipping_wrong_body(self):
        fixture, now = self.oil_shipping_fixture()
        rows = fixture['articles'][:4]
        text = fixture['sent_alert'].strip()
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def event_background_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_event_background_39343779440.json'
        value = json.loads(path.read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def test_actual_airport_background_event_delay_keeps_current_stage_and_actor(self):
        fixture, _ = self.event_background_fixture()
        row = fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'operational_disruption')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '사우디 · 행사·운영 일정 변경 보도')
        self.assertEqual(integrity._display_headline(row), row['title_original'])

    def test_event_delay_background_variants_preserve_45_percent_and_quotes(self):
        for name in ('사막의 다보스', "'사막의 다보스'", '‘사막의 다보스’', '포럼', '행사'):
            title = '공항 피격·항공편 45% 취소·투자자 이탈…사우디 ' + name + ' 연기'
            with self.subTest(title=title):
                row = article(title)
                self.assertEqual(integrity.non_military_kind(row), 'operational_disruption')
                self.assertEqual(integrity.final_color(row), 'yellow')
                self.assertEqual(integrity.topic_label(row), '사우디 · 행사·운영 일정 변경 보도')
                self.assertEqual(integrity._display_headline(row), title)

    def test_actual_event_delay_score_clears_old_attack_cache(self):
        fixture, now = self.event_background_fixture()
        row = fixture['articles'][0]
        metadata = copy.deepcopy(row['source_metadata'])
        row['signals_ko'] = ['Aramco 공격 주장']
        row['forced_tags'] = ['확전']
        row['newidea_marks'] = ['과거 공격']
        row['deep_signal'] = '과거 공격'
        integrity.score_item(row, now)
        self.assertEqual(row['tags'], ['행사·운영 일정 변경 보도'])
        self.assertFalse(row['signals_ko'])
        self.assertFalse(row['forced_tags'])
        self.assertNotIn('newidea_marks', row)
        self.assertNotIn('deep_signal', row)
        self.assertEqual(row['source_metadata'], metadata)
        self.assertTrue(row['body_verified'])

    def test_event_delay_does_not_hide_separate_new_or_completed_attack(self):
        for title in ('공항 피격·항공편 45% 취소…사우디 행사 연기…후티 미사일 발사',
                      '항공편 45% 취소…사우디 행사 연기…후티 공습 개시',
                      '항공편 45% 취소…사우디 행사 연기…공항 피격됐다',
                      '항공편 45% 취소…사우디 행사 연기…후티가 공항을 공격했다'):
            with self.subTest(title=title):
                row = article(title)
                self.assertNotEqual(integrity.non_military_kind(row), 'operational_disruption')
                self.assertEqual(integrity.final_color(row), 'red')

    def test_airport_background_requires_actual_event_schedule_change(self):
        for title in ('공항 피격·항공편 45% 취소·투자자 이탈',
                      '공항 피격…사우디 행사 예정대로 개최',
                      '항공편 45% 취소…사우디 행사 연기 여부 미정'):
            with self.subTest(title=title):
                self.assertNotEqual(integrity.non_military_kind(article(title)), 'operational_disruption')

    def test_actual_event_background_full_render_gate_and_state_preserved(self):
        fixture, now = self.event_background_fixture()
        rows = fixture['articles']
        before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        shown = [row for row in rows if row['link'] in html.unescape(text)]
        self.assertEqual([row['id'] for row in shown], [row['id'] for row in rows[:4]])
        self.assertEqual([row['classification_color'] for row in shown], ['yellow']*4)
        for row in shown:
            self.assertIn(html.escape(row['title_original']), text)
        self.assertIn('45%', text)
        self.assertIn('사우디 · 행사·운영 일정 변경 보도', text)
        self.assertNotIn('Aramco', text)
        self.assertNotIn('🔴', text)
        self.assertNotIn('🟢', text)
        self.assertNotIn('신규 변화의 중심은 실제 공격', text)
        self.assertIn('제목 기준·본문 미확인', text)
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[row['id'] for row in shown]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_final_gate_rejects_actual_same_hash_event_background_wrong_body(self):
        fixture, now = self.event_background_fixture()
        rows = fixture['articles'][:4]
        text = fixture['sent_alert'].strip()
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def conditional_summit_fixture(self):
        path=Path(__file__).parent/'test_fixtures/war_conditional_summit_39336422842.json'
        value=json.loads(path.read_text(encoding='utf-8'))
        return value,dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def test_actual_willingness_excludes_explicitly_excluded_Zelensky(self):
        fixture,_=self.conditional_summit_fixture()
        row=fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'미국·중국·러시아 · 회담 용의 발언')

    def test_actual_negotiation_exclusion_keeps_dispute_actors(self):
        fixture,_=self.conditional_summit_fixture()
        row=fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_position')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'미국·우크라이나 · 협상 참여·배제 입장')

    def test_actual_conditional_summit_keeps_compact_three_party_subject(self):
        fixture,_=self.conditional_summit_fixture()
        row=fixture['articles'][2]
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(integrity.final_color(row),'yellow')
        self.assertEqual(integrity.topic_label(row),'미국·중국·러시아 · 조건부 회담 의향')

    def test_actual_conditional_and_exclusion_render_preserves_full_gate(self):
        fixture,now=self.conditional_summit_fixture()
        rows=fixture['articles'];before=watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel,'_safe_enrich'),patch.object(watch,'market_source_status',fixture['market_source_status'],create=True):
            text=integrity.build_alert(rows,fixture['markets'],now)
        receipt=evidence.alert_receipt(rows,fixture['markets'],now,text)
        shown=[r for r in receipt['articles'] if r['rendered']]
        self.assertEqual([r['id'] for r in shown],[r['id'] for r in rows[:4]])
        self.assertEqual([r['classification_color'] for r in shown],['yellow']*4)
        self.assertNotIn('미국·우크라이나·중국·러시아',text)
        self.assertIn('中이 원하면 할 것',html.unescape(text))
        for r in rows[:4]:self.assertIn(html.escape(r['title_original']),text)
        self.assertNotIn('🔴',text)
        self.assertNotIn('🟢',text)
        with tempfile.TemporaryDirectory() as folder,ExitStack() as stack:
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,Path(folder)/name))
            watch.ALERT.write_text(text,encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in shown]}),encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
            integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(),before)

    def test_final_gate_rejects_same_hash_conditional_and_exclusion_errors(self):
        fixture,now=self.conditional_summit_fixture()
        rows=fixture['articles'][:4];text=fixture['dry_run_alert'].strip()
        receipt=evidence.alert_receipt(rows,fixture['markets'],now,text)
        self.assertEqual(receipt['alert_sha256'],fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder,ExitStack() as stack:
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,Path(folder)/name))
            watch.ALERT.write_text(text,encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in rows]}),encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):integrity.verify_alert()

    def test_willingness_denial_and_condition_keep_negation(self):
        for title in ('트럼프, 푸틴·시진핑과 회담 용의 없어',
                      '트럼프, 푸틴과 회담 용의 부인'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)),'diplomatic_position')
                self.assertIn('회담 의향 부인',integrity.topic_label(article(title)))
        title='트럼프, 미중러 정상회담 "중국이 원하면 할 것"'
        with patch.object(integrity.body_parallel,'_safe_enrich'):
            text=integrity.build_alert([article(title)],[],NOW)
        self.assertIn(html.escape(title),text)
        self.assertNotIn('🟢',text)

    def test_conditional_or_exclusion_does_not_hide_actual_operations(self):
        for title in ('트럼프, 미중러 정상회담 원하면 할 것…이란 미사일 발사',
                      '트럼프, 젤렌스키 종전협상에서 배제…러시아 공습 개시'):
            with self.subTest(title=title):
                row=article(title)
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row),'red')
        self.assertNotEqual(integrity.non_military_kind(article('트럼프, 푸틴·시진핑과 정상회담 개최')),'diplomatic_plan')

    def test_unrendered_North_Russia_contact_keeps_both_explicit_actors(self):
        fixture,_=self.conditional_summit_fixture()
        row=fixture['articles'][4]
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_contact')
        self.assertEqual(integrity.topic_label(row),'북한·러시아 · 외교 접촉 보도')

    def postponement_summit_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_postponement_summit_39317765794.json'
        value = json.loads(path.read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def test_actual_Davos_alias_postponement_is_an_operating_schedule_report(self):
        fixture, _ = self.postponement_summit_fixture()
        row = fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'operational_disruption')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '사우디·후티 · 행사·운영 일정 변경 보도')

    def test_actual_summit_openness_preserves_three_explicit_participants(self):
        fixture, _ = self.postponement_summit_fixture()
        row = fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_plan')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·중국·러시아 · 정상회담 의향·논의')
        self.assertEqual(integrity._display_headline(row), row['title_original'])

    def test_actual_bargain_proposal_question_is_not_an_energy_ceasefire(self):
        fixture, _ = self.postponement_summit_fixture()
        row = fixture['articles'][2]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_plan')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·러시아 · 담판 제안·논의')

    def test_actual_meeting_uncertainty_preserves_Kim_and_no_confirmed_contact(self):
        fixture, _ = self.postponement_summit_fixture()
        row = fixture['articles'][3]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_position')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·북한 · 회담 여부 미정 발언')

    def test_actual_postponement_and_summit_render_preserves_full_gate_and_limits(self):
        fixture, now = self.postponement_summit_fixture()
        rows = fixture['articles']
        before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        shown = [r for r in rows if r['link'] in html.unescape(text)]
        self.assertEqual([r['id'] for r in shown], [r['id'] for r in rows[:4]])
        self.assertEqual([r['classification_color'] for r in shown], ['yellow']*4)
        for row in shown:
            self.assertIn(html.escape(row['title_original']), text)
        self.assertNotIn('🔴', text)
        self.assertNotIn('🟢', text)
        self.assertNotIn('에너지 휴전 발표·양측 검증 대기', text)
        self.assertNotIn('후속 3자 협상·회담이 실제 준비 단계로 이동하는지 확인', text)
        self.assertIn('RSS 입력 기준·본문 미확인', text)
        self.assertIn('제목 기준·본문 미확인', text)
        self.assertEqual([r['body_verified'] for r in shown], [True, False, True, False])
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,Path(folder)/name))
            watch.ALERT.write_text(text,encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in shown]}),encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
            integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(),before)

    def test_final_gate_rejects_actual_same_hash_postponement_summit_wrong_body(self):
        fixture, now = self.postponement_summit_fixture()
        rows = fixture['articles'][:4]
        text = fixture['sent_alert'].strip()
        receipt = evidence.alert_receipt(rows,fixture['markets'],now,text)
        self.assertEqual(receipt['alert_sha256'],fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                stack.enter_context(patch.object(watch,attr,Path(folder)/name))
            watch.ALERT.write_text(text,encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in rows]}),encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def test_final_gate_rechecks_each_wrong_topic_with_a_matching_body_hash(self):
        fixture, now = self.postponement_summit_fixture()
        for index, wrong in enumerate(('사우디·후티','우크라이나·러시아','우크라이나·러시아 · 에너지 휴전 발표·양측 검증 대기','미국 · 외교 접촉 보도')):
            with self.subTest(index=index):
                rows = copy.deepcopy(fixture['articles'][:4])
                with patch.object(integrity.body_parallel,'_safe_enrich'):
                    text = integrity.build_alert(rows,fixture['markets'],now)
                topic = integrity.topic_label(rows[index])
                text = text.replace(html.escape(topic),html.escape(wrong),1)
                receipt = evidence.alert_receipt(rows,fixture['markets'],now,text)
                with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                    for attr,name in {'ALERT':'alert.txt','PENDING':'pending.json','AUDIT':'evidence.json'}.items():
                        stack.enter_context(patch.object(watch,attr,Path(folder)/name))
                    watch.ALERT.write_text(text,encoding='utf-8')
                    watch.PENDING.write_text(json.dumps({'ids':[r['id'] for r in rows]}),encoding='utf-8')
                    watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False),encoding='utf-8')
                    with self.assertRaisesRegex(RuntimeError,'WAR_INTEGRITY_GATE'):
                        integrity.verify_alert()

    def test_postponement_and_summit_words_do_not_hide_separate_actual_actions(self):
        for title in ("후티 미사일 발사…사우디 '사막의 다보스' 내년으로 연기",
                      'Trump open to summit with Xi and Putin; Russia attacked Ukraine',
                      '푸틴, 담판 제안…러시아 공습 개시',
                      '트럼프, 김정은 회담 여부 모르겠다…이란 미사일 발사'):
            with self.subTest(title=title):
                row=article(title)
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row),'red')

    def test_negated_summit_openness_is_not_a_positive_proposal(self):
        for title in ('Trump not open to summit with Xi and Putin',
                      "Trump isn't open to a summit with Xi and Putin",
                      'Trump not yet open to summit with Xi and Putin'):
            with self.subTest(title=title):
                row=article(title)
                self.assertEqual(integrity.non_military_kind(row),'diplomatic_position')
                self.assertEqual(integrity.topic_label(row),'미국·중국·러시아 · 정상회담 의향 부인')
                self.assertEqual(integrity._display_headline(row),title)

    def test_openness_preserves_contrast_without_an_agreement(self):
        title='Trump open to summit with Xi and Putin, but no agreement reached'
        row=article(title)
        with patch.object(integrity.body_parallel,'_safe_enrich'):
            text=integrity.build_alert([row],[],NOW)
        self.assertEqual(integrity.non_military_kind(row),'diplomatic_plan')
        self.assertEqual(row['classification_color'],'yellow')
        self.assertIn(html.escape(title),text)
        self.assertNotIn('🟢',text)

    def test_completed_summit_is_not_openness_or_a_proposal(self):
        for title in ('트럼프, 시진핑·푸틴과 정상회담 개최',
                      'Trump held a summit with Xi and Putin to discuss denuclearization'):
            with self.subTest(title=title):
                self.assertNotEqual(integrity.non_military_kind(article(title)),'diplomatic_plan')

    def test_explicit_bilateral_implemented_peace_is_not_a_summit_plan(self):
        for title in ('미국·러시아 정상회담…양측 휴전 합의 발효',
                      'Trump and Putin summit: ceasefire agreed and implemented by both sides'):
            with self.subTest(title=title):
                self.assertNotIn(integrity.non_military_kind(article(title)),('diplomatic_plan','diplomatic_position'))

    def test_meeting_location_is_not_an_extra_confirmed_participant(self):
        row=article('트럼프, 중국서 김정은과 회담 여부에 "모르겠다"')
        self.assertEqual(integrity.topic_label(row),'미국·북한 · 회담 여부 미정 발언')
        explicit=article('트럼프, 중국 시진핑과 회담 여부에 "모르겠다"')
        self.assertEqual(integrity.topic_label(explicit),'미국·중국 · 회담 여부 미정 발언')

    def test_postponement_background_and_generated_cache_do_not_change_new_event(self):
        fixture, now=self.postponement_summit_fixture()
        row=fixture['articles'][0]
        metadata=copy.deepcopy(row['source_metadata'])
        row['signals_ko']=['에너지 인프라 상호 공격 자제·중단']
        row['forced_tags']=['휴전·평화']
        with patch.object(integrity.body_parallel,'_safe_enrich'):
            text=integrity.build_alert([row],fixture['markets'],now)
        self.assertEqual(row['classification_color'],'yellow')
        self.assertTrue(row['body_verified'])
        self.assertEqual(row['source_metadata'],metadata)
        self.assertFalse(row['signals_ko'])
        self.assertFalse(row.get('forced_tags'))
        self.assertIn(html.escape(row['title_original']),text)
        self.assertNotIn('신규 변화의 중심은 실제 공격',text)

    def alias_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_source_alias_38526317484.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def refinery_statement_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_refinery_statement_38706618570.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def restart_declaration_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_restart_declaration_38824896981.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def ceasefire_rejection_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_ceasefire_rejection_38830288661.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def report_stage_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_report_stage_38836451449.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def condemnation_shipping_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_condemnation_shipping_38896365398.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def marked_analysis_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_marked_analysis_39004365855.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def maritime_proposal_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_maritime_proposal_39101605203.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def diplomatic_contact_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_diplomatic_contact_39158841555.json'
        return json.loads(path.read_text(encoding='utf-8'))['runs']

    def talk_plan_drone_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_talk_plan_drone_39177756870.json'
        value = json.loads(path.read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def summit_support_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_diplomatic_actors_info_39187221621.json'
        value = json.loads(path.read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def bilateral_possibility_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_bilateral_possibility_39276986309.json'
        value = json.loads(path.read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def test_actual_Iran_Russia_ministers_keep_explicit_bilateral_contact(self):
        fixture, _ = self.bilateral_possibility_fixture()
        row = fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_contact')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '이란·러시아 · 외교 접촉 보도')

    def test_actual_summit_possibility_reaction_is_not_a_completed_contact(self):
        fixture, _ = self.bilateral_possibility_fixture()
        row = fixture['articles'][2]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_position')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '러시아 · 회담 가능성에 대한 반응')

    def test_actual_bilateral_possibility_render_passes_full_gate(self):
        fixture, now = self.bilateral_possibility_fixture()
        rows = fixture['articles']
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        self.assertEqual([row['classification_color'] for row in rows], ['red', 'yellow', 'yellow'])
        for row in rows:
            self.assertIn(html.escape(row['title_original']), text)
        self.assertNotIn('이란·호르무즈', text)
        self.assertIn('이란·러시아 · 외교 접촉 보도', text)
        self.assertIn('러시아 · 회담 가능성에 대한 반응', text)
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            integrity.verify_alert()

    def test_final_gate_rejects_same_hash_wrong_bilateral_possibility_topics(self):
        fixture, now = self.bilateral_possibility_fixture()
        text = fixture['dry_run_alert'].strip()
        receipt = evidence.alert_receipt(fixture['articles'], fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in fixture['articles']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def test_bilateral_contact_keeps_separate_operations_and_implemented_peace(self):
        for title in ('이란·러 외무장관 회담…양국 공조 강조',
                      'Iran and Russia foreign ministers hold talks'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'diplomatic_contact')
                self.assertEqual(integrity.topic_label(article(title)), '이란·러시아 · 외교 접촉 보도')
        for title in ('이란·러 외무장관 회담…이란 미사일 발사',
                      '이란·러 외무장관 회담…양측 휴전 합의 발효'):
            with self.subTest(title=title):
                self.assertNotEqual(integrity.non_military_kind(article(title)), 'diplomatic_contact')

    def demands_disruption_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_demands_disruption_attack_39271931307.json'
        value = json.loads(path.read_text(encoding='utf-8'))
        return value, dt.datetime.fromisoformat(value['provenance']['queried_at_kst'])

    def test_actual_navigation_negotiation_demands_are_not_implemented_peace(self):
        fixture, _ = self.demands_disruption_fixture()
        row = fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_appeal')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '러시아 · 항행·협상 재개 요구')

    def test_actual_forum_postponement_is_not_a_new_attack(self):
        fixture, _ = self.demands_disruption_fixture()
        row = fixture['articles'][2]
        self.assertEqual(integrity.non_military_kind(row), 'operational_disruption')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '사우디·후티 · 행사·운영 일정 변경 보도')

    def test_actual_casualties_keep_attack_title_and_explicit_Yemeni_actor(self):
        fixture, _ = self.demands_disruption_fixture()
        for index, group in ((0, '우크라이나·러시아'), (3, '후티·예멘 정부군'), (4, '후티·예멘 정부군')):
            with self.subTest(index=index):
                row = fixture['articles'][index]
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row), 'red')
                self.assertEqual(integrity.topic_label(row), group + ' · 공습·공격 피해 보도')

    def test_unrendered_conditional_exchange_proposal_is_not_a_completed_pause(self):
        fixture, _ = self.demands_disruption_fixture()
        row = fixture['articles'][5]
        self.assertFalse(row['rendered'])
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_plan')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '우크라이나·러시아 · 조건부 공격 중단 제안')

    def test_demands_postponement_scores_do_not_inherit_peace_cache(self):
        fixture, now = self.demands_disruption_fixture()
        for index in (1, 2, 5):
            with self.subTest(index=index):
                row = fixture['articles'][index]
                expected, _ = integrity.source_score._original_score(copy.deepcopy(row), now)
                score, tags = integrity.score_item(row, now)
                self.assertEqual(score, expected)
                self.assertEqual(tags, [integrity.KIND_LABELS[integrity.non_military_kind(row)]])
                self.assertFalse(row.get('signals_ko') or row.get('forced_tags'))
                self.assertNotIn('newidea_marks', row)
                self.assertNotIn('deep_signal', row)

    def test_actual_demand_disruption_render_and_full_candidate_gate(self):
        fixture, now = self.demands_disruption_fixture()
        rows = fixture['articles']
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        shown = [row for row in receipt['articles'] if row['rendered']]
        self.assertEqual([row['id'] for row in shown], [row['id'] for row in rows[:4]])
        self.assertEqual([row['classification_color'] for row in shown], ['red', 'yellow', 'yellow', 'red'])
        for row in shown:
            self.assertIn(html.escape(' '.join(row['title_original'].split())), text)
            self.assertFalse(row.get('signals_ko') or row.get('forced_tags'))
        self.assertNotIn('후속 협상 실무 의제', text)
        self.assertNotIn('🟢', text)
        self.assertIn('53명 사망·200여명 부상', text)
        self.assertIn('본문 미확인', text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in shown]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            integrity.verify_alert()

    def test_final_gate_rejects_actual_same_hash_demand_disruption_wrong_body(self):
        fixture, now = self.demands_disruption_fixture()
        rows = [row for row in fixture['articles'] if row['rendered']]
        text = fixture['sent_alert'].strip()
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def test_appeals_do_not_hide_separate_operations_or_implemented_ceasefire(self):
        for title in ('Lavrov calls for resumption of Yemen negotiations',
                      '라브로프, 호르무즈 항행 자유 회복 촉구'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'diplomatic_appeal')
        for title in ('Lavrov calls for negotiations; Russia launched airstrikes',
                      '라브로프, 항행 자유 회복 촉구…러시아 미사일 발사',
                      '라브로프, 협상 재개 촉구…양측 휴전 합의 발효'):
            with self.subTest(title=title):
                self.assertNotEqual(integrity.non_military_kind(article(title)), 'diplomatic_appeal')
        self.assertEqual(integrity.non_military_kind(article('Zelensky calls Trump')), 'diplomatic_contact')
        self.assertEqual(integrity.non_military_kind(article("Zelensky calls Trump's diesel deal a peace incentive")), 'diplomatic_statement')

    def test_postponement_and_casualty_boundaries_preserve_action_stage(self):
        for title in ('Saudi Arabia postpones event after Houthi attacks; Houthis launched new attacks',
                      '사우디 행사 연기…후티 미사일 발사'):
            with self.subTest(title=title):
                self.assertNotEqual(integrity.non_military_kind(article(title)), 'operational_disruption')
        for title in ('러 대규모 공습에 우크라 사상자 속출 가능성',
                      '러 공습 사상자 조사보고서 공표 연기',
                      '후티 미사일 공격에 53명 사망 보도 부인',
                      '후티 미사일 공격에 53명 사망 예상',
                      '미국, 후티 미사일 공격에 53명 사망한 사건 규탄'):
            with self.subTest(title=title):
                self.assertNotIn('공습·공격 피해 보도', integrity.topic_label(article(title)))

    def test_only_appeal_and_postponement_verdict_has_no_implemented_peace(self):
        fixture, now = self.demands_disruption_fixture()
        rows = fixture['articles'][1:3]
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        self.assertTrue(all(integrity.non_military_kind(row) for row in rows))
        self.assertNotIn('🟢', text)
        self.assertNotIn('신규 변화의 중심은 실제 공격', text)
        self.assertIn('별도 확인', text)
        self.assertEqual(('<b>투자 판정</b>' + text.split('<b>투자 판정</b>', 1)[1]).strip(), integrity.verdict(rows).strip())

    def test_actual_information_resumption_reaction_is_not_energy_ceasefire(self):
        fixture, _ = self.summit_support_fixture()
        row = fixture['articles'][3]
        self.assertEqual(integrity.non_military_kind(row), 'support_statement')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·우크라이나·러시아 · 정보 제공·공유 재개 보도')

    def test_actual_summit_proposals_preserve_three_parties_and_proposal_stage(self):
        fixture, _ = self.summit_support_fixture()
        for index in (0, 1, 2, 6):
            with self.subTest(index=index):
                row = fixture['articles'][index]
                self.assertEqual(integrity.non_military_kind(row), 'diplomatic_plan')
                self.assertEqual(integrity.final_color(row), 'yellow')
                self.assertEqual(integrity.topic_label(row), '미국·중국·러시아 · 정상회담 제안·논의')

    def test_information_policy_score_clears_cached_energy_event(self):
        fixture, now = self.summit_support_fixture()
        row = fixture['articles'][3]
        expected_score, _ = integrity.source_score._original_score(copy.deepcopy(row), now)
        score, tags = integrity.score_item(row, now)
        self.assertEqual(score, expected_score)
        self.assertEqual(tags, [integrity.KIND_LABELS['support_statement']])
        self.assertEqual(row['tags'], tags)
        self.assertFalse(row.get('signals_ko') or row.get('forced_tags'))
        self.assertNotIn('newidea_marks', row)
        self.assertNotIn('deep_signal', row)

    def test_actual_summit_support_render_retains_titles_and_full_final_gate(self):
        fixture, now = self.summit_support_fixture()
        rows = [row for row in fixture['articles'] if row['rendered']]
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        self.assertEqual([row['classification_color'] for row in rows], ['yellow'] * 4)
        self.assertEqual(text.count('미국·중국·러시아 · 정상회담 제안·논의'), 3)
        for row in rows:
            self.assertIn(html.escape(row['title_original']), text)
            self.assertFalse(row.get('signals_ko') or row.get('forced_tags'))
            self.assertEqual(row['tags'], [integrity.KIND_LABELS[integrity.non_military_kind(row)]])
        self.assertNotIn('에너지 휴전 발표', text)
        self.assertNotIn('신규 변화의 중심은 실제 공격', text)
        self.assertNotIn('🟢', text)
        self.assertIn('제목 기준·본문 미확인', text)
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            integrity.verify_alert()

    def test_final_gate_rejects_actual_same_hash_summit_support_wrong_topics(self):
        fixture, now = self.summit_support_fixture()
        rows = [row for row in fixture['articles'] if row['rendered']]
        text = fixture['sent_alert'].strip()
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def test_full_candidate_verdict_uses_only_four_rendered_headlines(self):
        fixture, now = self.summit_support_fixture()
        rows = fixture['articles']
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        shown = [row for row in receipt['articles'] if row['rendered']]
        self.assertEqual([row['id'] for row in shown], [row['id'] for row in rows[:4]])
        self.assertEqual([row['classification_color'] for row in shown], ['yellow'] * 4)
        self.assertEqual(('<b>투자 판정</b>' + text.split('<b>투자 판정</b>', 1)[1]).strip(), integrity.verdict(shown).strip())
        self.assertNotIn('신규 변화의 중심은 실제 공격', text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in shown]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            integrity.verify_alert()

    def test_final_gate_rejects_attack_verdict_after_correct_diplomatic_items(self):
        fixture, now = self.summit_support_fixture()
        rows = [row for row in fixture['articles'] if row['rendered']]
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        text = text.split('<b>투자 판정</b>', 1)[0] + '<b>투자 판정</b>' + fixture['sent_alert'].split('<b>투자 판정</b>', 1)[1]
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE.*verdict'):
                integrity.verify_alert()

    def test_information_resumption_keeps_denial_and_separate_actual_actions(self):
        for title in ('젤렌스키, 美 정보 제공 재개에 감사·러시아 정책에는 우려',
                      '미국, 우크라 군사 정보 공유 재개 보도 부인',
                      'Zelensky thanks U.S. for resuming intelligence sharing, worries about Russia policy'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'support_statement')
        for title in ('젤렌스키, 미국 정보 제공 재개에 감사…러시아 미사일 발사',
                      '미국 정보 공유 재개…우크라이나 러 정유시설 공습 재개',
                      '젤렌스키, 미국 정보 공유 재개에 감사…양측 휴전 합의 발효',
                      'Zelensky thanks U.S. for resuming intelligence sharing; Russia launched airstrikes'):
            with self.subTest(title=title):
                self.assertNotEqual(integrity.non_military_kind(article(title)), 'support_statement')

    def test_summit_proposals_keep_contact_and_completed_operation_boundaries(self):
        for title in ('푸틴, 트럼프·시진핑에 3자 정상회담 제안',
                      '트럼프, 푸틴·시진핑과 정상회담 개최 논의',
                      'Putin proposes three-way summit with Trump and Xi'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'diplomatic_plan')
                self.assertIn('미국·중국·러시아', integrity.topic_label(article(title)))
        for title in ('트럼프·푸틴, 정상회담 개최',
                      '트럼프·시진핑·푸틴 정상회담 제안…러시아 미사일 발사',
                      '트럼프·시진핑·푸틴 정상회담 제안…양측 휴전 합의 발효'):
            with self.subTest(title=title):
                self.assertNotEqual(integrity.non_military_kind(article(title)), 'diplomatic_plan')

    def test_actual_talk_restart_plan_is_not_implemented_peace(self):
        fixture, _ = self.talk_plan_drone_fixture()
        row = fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_plan')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertIn('협상 추진·논의', integrity.topic_label(row))

    def test_actual_preference_for_Russian_participation_is_not_implemented_peace(self):
        fixture, _ = self.talk_plan_drone_fixture()
        row = fixture['articles'][4]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_position')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·러시아 · 외교 갈등·압박 보도')

    def test_full_saved_candidates_do_not_promote_next_negotiation_preference(self):
        fixture, now = self.talk_plan_drone_fixture()
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(fixture['articles'], fixture['markets'], now)
        self.assertIn(html.escape(fixture['articles'][4]['title_original']), text)
        self.assertEqual(fixture['articles'][4]['classification_color'], 'yellow')
        self.assertNotIn('🟢', text)
        self.assertNotIn('에너지 휴전 발표', text)
        self.assertFalse(quality._alert_quality_issues(text))

    def test_actual_calls_deal_a_name_is_not_phone_contact(self):
        fixture, _ = self.talk_plan_drone_fixture()
        row = fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_statement')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertIn('거래·정책 평가 발언', integrity.topic_label(row))

    def test_actual_drone_airstrike_overrides_background_ceasefire(self):
        fixture, _ = self.talk_plan_drone_fixture()
        row = fixture['articles'][3]
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'red')
        self.assertEqual(integrity.topic_label(row), '우크라이나·러시아 · 드론 공습 보도')

    def test_diplomatic_source_score_does_not_bypass_three_hour_limit(self):
        fixture, now = self.talk_plan_drone_fixture()
        self.assertGreater(watch.age_minutes(fixture['articles'][1], now), 180)
        self.assertEqual(integrity.score_item(fixture['articles'][1], now), (0, []))

    def test_actual_rejected_inputs_keep_headlines_and_drop_stale_discovery(self):
        fixture, now = self.talk_plan_drone_fixture()
        rows = [row for row in fixture['articles'] if row['rendered']]
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        shown = [row for row in receipt['articles'] if row['rendered']]
        self.assertEqual([row['id'] for row in shown], [rows[i]['id'] for i in (0, 2, 3)])
        self.assertEqual([row['classification_color'] for row in shown], ['yellow', 'yellow', 'red'])
        for row in shown:
            self.assertIn(html.escape(row['title_original']), text)
            self.assertFalse(row.get('signals_ko') or row.get('forced_tags'))
        self.assertNotIn('🟢', text)
        self.assertNotIn('에너지 휴전 발표', text)
        self.assertNotIn('협상 재개 의사를 공개적으로 확인', text)
        self.assertEqual(rows[1]['render_withheld'], 'discovery_publication_stale')
        self.assertFalse(quality._alert_quality_issues(text))
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in shown]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            integrity.verify_alert()

    def test_final_gate_rechecks_stale_discovery_independent_of_age_label(self):
        fixture, now = self.talk_plan_drone_fixture()
        row = fixture['articles'][1]
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([row], [], now - dt.timedelta(hours=4))
        self.assertTrue(text)
        receipt = evidence.alert_receipt([row], [], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, Path(folder)/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stack.enter_context(patch.object(integrity, '_verify'))
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE.*stale discovery'):
                integrity.verify_alert()

    def test_final_gate_rechecks_actual_wrong_plan_contact_and_drone_topics(self):
        fixture, now = self.talk_plan_drone_fixture()
        rows = fixture['articles']
        text = fixture['rejected_alert'].strip()
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        for index in (0, 1, 3):
            with self.subTest(id=rows[index]['id']), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                # Isolate each stored topic from the earlier global quality gate.
                one = copy.deepcopy(receipt)
                one['articles'] = [row for row in one['articles'] if not row['rendered'] or row['id'] == rows[index]['id']]
                blocks = text.splitlines()
                starts = [i for i, line in enumerate(blocks) if '[신규]' in line or '[후속]' in line or '[속보]' in line]
                start = starts[index]
                end = starts[index+1] if index+1 < len(starts) else next(i for i in range(start+1, len(blocks)) if blocks[i] == '<b>투자 판정</b>')
                isolated = '\n'.join(blocks[start:end])
                one['alert_sha256'] = hashlib.sha256(isolated.encode()).hexdigest()
                for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                    stack.enter_context(patch.object(watch, attr, Path(folder)/name))
                watch.ALERT.write_text(isolated, encoding='utf-8')
                watch.PENDING.write_text(json.dumps({'ids': [rows[index]['id']]}), encoding='utf-8')
                watch.AUDIT.write_text(json.dumps(one, ensure_ascii=False), encoding='utf-8')
                stack.enter_context(patch.object(integrity, '_verify'))
                with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
                    integrity.verify_alert()

    def test_talk_plans_label_calls_and_actual_operations_keep_separate_stages(self):
        for title, kind in (
            ('젤렌스키, 이번 주 평화협상 재개 추진…푸틴 회동 논의', 'diplomatic_plan'),
            ('젤렌스키, 평화협상 재개 안 해…푸틴 회동 논의도 거부', 'diplomatic_plan'),
            ('Zelensky plans to resume peace talks; Putin meeting under discussion', 'diplomatic_plan'),
            ("Wright calls Trump's diesel deal a peace incentive. Rubio disagrees.", 'diplomatic_statement'),
            ('Wright calls Trump to discuss a diesel deal', 'diplomatic_contact'),
        ):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), kind)
                self.assertEqual(integrity.final_color(article(title)), 'yellow')
        for title in ('우크라, 드론 1000대로 러시아 공습…트럼프와 통화',
                      '우크라, 드론 1000대로 러시아 공습…평화협상 재개 논의'):
            with self.subTest(title=title):
                self.assertIsNone(integrity.non_military_kind(article(title)))
                self.assertEqual(integrity.final_color(article(title)), 'red')
        bilateral = article('러시아·우크라이나, 평화협상 끝에 양측 휴전 합의 발효')
        self.assertIsNone(integrity.non_military_kind(bilateral))
        self.assertEqual(integrity.final_color(bilateral), 'green')
        self.assertNotEqual(integrity.non_military_kind(article("Zelensky calls Trump's proposal unacceptable")), 'diplomatic_contact')

    def test_drone_attack_denial_plan_analysis_and_report_are_not_actual_action(self):
        for title in ('우크라, 드론 1000대로 러시아 공습 계획',
                      '우크라 드론 1000대 러시아 공습 재개 논의',
                      '우크라, 드론 1000대로 러시아 공습한 적 없다고 부인',
                      '우크라 드론 1000대 러시아 공습 가능성 검토',
                      '우크라 드론 1000대 러시아 공습 왜? [해설]',
                      '우크라 드론 1000대 러시아 공습 조사보고서 공개'):
            with self.subTest(title=title):
                self.assertFalse(integrity._headline_drone_action(article(title)))


    def test_actual_envoy_call_is_not_a_new_peace_commitment(self):
        row = self.diplomatic_contact_fixture()[0]['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_contact')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·우크라이나 · 외교 접촉 보도')

    def test_actual_worldview_is_diplomatic_analysis_not_energy_ceasefire(self):
        row = self.diplomatic_contact_fixture()[1]['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_analysis')
        self.assertEqual(integrity.topic_label(row), '미국·우크라이나 · 외교·안보 해설')

    def test_actual_surrender_pressure_reaction_is_not_energy_ceasefire(self):
        row = self.diplomatic_contact_fixture()[1]['articles'][2]
        self.assertEqual(integrity.non_military_kind(row), 'diplomatic_position')
        self.assertEqual(integrity.topic_label(row), '미국·우크라이나·러시아 · 외교 갈등·압박 보도')

    def test_actual_diplomatic_inputs_keep_full_headlines_and_clear_background(self):
        for fixture in self.diplomatic_contact_fixture():
            with self.subTest(run=fixture['provenance']['run_id']):
                rows = fixture['articles']
                now = dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])
                with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
                    text = integrity.build_alert(rows, fixture['markets'], now)
                for row in rows:
                    self.assertIn(html.escape(integrity._display_headline(row)), text)
                    if integrity.non_military_kind(row) in ('diplomatic_contact', 'diplomatic_analysis', 'diplomatic_position'):
                        self.assertFalse(row.get('signals_ko') or row.get('forced_tags'))
                        self.assertEqual(row['tags'], [integrity.KIND_LABELS[integrity.non_military_kind(row)]])
                expected = ['yellow', 'red'] if len(rows) == 2 else ['yellow', 'yellow', 'yellow']
                self.assertEqual([row['classification_color'] for row in rows], expected)
                self.assertNotIn('에너지 휴전 발표', text)
                self.assertNotIn('협상 재개 의사를 공개적으로 확인', text)
                self.assertNotIn('🟢', text)
                if len(rows) == 3:
                    self.assertIn('접촉·갈등·해설', text)
                receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
                with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                    for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                        stack.enter_context(patch.object(watch, attr, Path(folder)/name))
                    watch.ALERT.write_text(text, encoding='utf-8')
                    watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
                    watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                    integrity.verify_alert()

    def test_final_gate_rejects_same_hash_actual_diplomatic_wrong_topics(self):
        for fixture in self.diplomatic_contact_fixture():
            with self.subTest(run=fixture['provenance']['run_id']), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                    stack.enter_context(patch.object(watch, attr, Path(folder)/name))
                rows = fixture['articles']
                now = dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])
                text = fixture['actual_alert'].strip()
                receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
                self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
                watch.ALERT.write_text(text, encoding='utf-8')
                watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
                watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
                    integrity.verify_alert()

    def test_diplomatic_contact_and_pressure_language_boundaries(self):
        for title, kind in (
            ('젤렌스키, 미국 특사 위트코프·쿠슈너와 통화…양국 갈등 논의', 'diplomatic_contact'),
            ('Zelensky talks with U.S. envoys about Ukraine crisis', 'diplomatic_contact'),
            ('Zelensky calls Witkoff amid U.S.-Ukraine crisis', 'diplomatic_contact'),
            ('젤렌스키, 미국의 항복 압박에 반발', 'diplomatic_position'),
            ('[월드뷰] 미국 외교 기조와 우크라이나 불확실성', 'diplomatic_analysis'),
        ):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), kind)
                self.assertEqual(integrity.final_color(article(title)), 'yellow')

    def test_separate_actual_attack_and_explicit_peace_are_not_contact(self):
        for title in (
            '젤렌스키, 미국 특사와 통화…러시아 미사일 발사',
            '[월드뷰] 미국 외교 기조 변화…러시아 공습 재개',
            'Zelensky speaks to Witkoff; Russia launched airstrikes',
            '젤렌스키, 미국 특사와 통화…양측 휴전 합의 발효',
            'Zelensky calls for military aid from U.S.',
        ):
            with self.subTest(title=title):
                self.assertNotIn(integrity.non_military_kind(article(title)), ('diplomatic_contact', 'diplomatic_analysis', 'diplomatic_position'))

    def test_actual_gas_import_proposal_is_not_implemented_peace(self):
        fixture, _ = self.maritime_proposal_fixture()
        row = fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row), 'trade_proposal')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '우크라이나·러시아 · 에너지 거래 재개 제안')

    def test_actual_maritime_headline_is_not_a_specific_UKMTO_template(self):
        fixture, now = self.maritime_proposal_fixture()
        row = fixture['articles'][0]
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([row], [], now)
        self.assertIn(html.escape(row['title_original']), text)
        self.assertNotIn('UKMTO', text)
        self.assertNotIn('미확인 발사체', text)
        self.assertNotIn('피격이 반복', text)
        self.assertFalse(row.get('signals_ko') or row.get('forced_tags'))
        self.assertEqual(row['classification_color'], 'red')

    def test_actual_three_item_render_retains_titles_stages_and_body_limits(self):
        fixture, now = self.maritime_proposal_fixture()
        rows = fixture['articles']
        before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        for row in rows:
            self.assertIn(html.escape(row['title_original']), text)
        self.assertEqual([row['classification_color'] for row in rows], ['red', 'yellow', ''])
        self.assertNotIn('🟢', text)
        self.assertIn('제목 기준·본문 미확인', text)
        self.assertEqual(rows[1]['source_metadata']['published_at_kst'], '2026-10-18T14:29:41+09:00')
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_final_gate_rejects_actual_same_hash_UKMTO_green_proposal_body(self):
        fixture, now = self.maritime_proposal_fixture()
        rows = fixture['articles']; text = fixture['actual_alert'].strip()
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def test_trade_proposal_requires_energy_trade_and_a_proposal(self):
        for title in ('美, 유럽에 러시아산 천연가스 수입재개 제안',
                      '미국, 러시아 가스관 재가동 추진…유럽 거부',
                      'US proposes resuming Russian natural gas imports to Europe'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'trade_proposal')
                self.assertEqual(integrity.final_color(article(title)), 'yellow')
        for title in ('유럽, 러시아산 천연가스 수입 재개했다', '미국, 선거제도 변경 제안',
                      '러시아산 천연가스 가격 상승', '미국, 에너지 시설 공습 재개'):
            with self.subTest(title=title):
                self.assertNotEqual(integrity.non_military_kind(article(title)), 'trade_proposal')

    def test_trade_proposal_preserves_separate_attack_and_implemented_ceasefire(self):
        for title in ('美, 러시아 가스 수입 재개 제안…이스라엘 공습 개시',
                      'US proposes Russian gas imports and launches airstrikes'):
            with self.subTest(title=title):
                self.assertIsNone(integrity.non_military_kind(article(title)))
                self.assertEqual(integrity.final_color(article(title)), 'red')
        row = article('러시아 가스 수입 재개 제안…양측 휴전 이행 중')
        self.assertNotEqual(integrity.non_military_kind(row), 'trade_proposal')

    def test_single_trade_proposal_verdict_does_not_claim_peace_implementation(self):
        fixture, now = self.maritime_proposal_fixture()
        row = fixture['articles'][1]
        row.update(signals_ko=['새 휴전 이행'], forced_tags=['휴전·평화'], tags=['휴전·평화'])
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([row], [], now)
        self.assertIn(html.escape(row['title_original']), text)
        self.assertIn('제안·검토 단계', text)
        self.assertIn('양측 휴전 이행을 뜻하지 않음', text)
        self.assertNotIn('🟢', text)
        self.assertFalse(row.get('signals_ko') or row.get('forced_tags'))

    def test_maritime_current_title_counts_and_UKMTO_attribution_retained(self):
        for title in ('호르무즈 유조선 피격…테헤란 재개방안 제시',
                      'UKMTO, 오만 유조선 피격 2건 보고'):
            row = article(title)
            row.update(signals_ko=['옛 유조선 사건 요약'], forced_tags=['유조선피격'])
            with self.subTest(title=title), patch.object(integrity.body_parallel, '_safe_enrich'):
                text = integrity.build_alert([row], [], NOW)
            self.assertIn(html.escape(title), text)
            self.assertNotIn('옛 유조선 사건 요약', text)

    def test_ship_tally_remains_distinct_from_single_ship_report(self):
        row = article('호르무즈 피격 선박 2주에 24척, 개전 이후 최대 규모')
        self.assertTrue(integrity.maritime_attack_tally(row))
        self.assertEqual(integrity.topic_label(row), '호르무즈 · 선박 피격 집계 보도')

    def test_actual_marked_dilemma_headline_is_military_analysis(self):
        fixture, _ = self.marked_analysis_fixture()
        row = fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'military_analysis')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '사우디·후티 · 군사·안보 해설')

    def test_marked_analysis_preserves_separate_actual_military_actions(self):
        for action in ('사우디 공습 재개', '후티 미사일 발사', '후티 미사일 2발 발사',
                       '사우디 미사일 요격했다', '후티가 사우디를 공격했다',
                       '사우디 공습 진행 중', '사우디 정유시설 피격됐다'):
            row = article('후티 공습에 딜레마 빠진 사우디…' + action + ' [디브리핑]')
            with self.subTest(action=action):
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row), 'red')

    def test_marked_analysis_requires_both_editorial_marker_and_context(self):
        for title in ('후티 공습에 딜레마 빠진 사우디',
                      '후티 사우디 공습 [디브리핑]',
                      '사우디 경제 딜레마 [디브리핑]'):
            with self.subTest(title=title):
                self.assertNotEqual(integrity.non_military_kind(article(title)), 'military_analysis')

    def test_actual_marked_analysis_render_clears_attack_cache_and_preserves_limits(self):
        fixture, now = self.marked_analysis_fixture()
        rows = fixture['articles']; row = rows[0]
        row.update(forced_tags=['확전'], signals_ko=['새로운 실제 공격'],
                   deep_signal='공격 확대', newidea_marks=['공격 확대'])
        before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        self.assertEqual(row['classification_color'], 'yellow')
        self.assertIn(html.escape(row['title_original']), text)
        self.assertIn('군사·안보 해설', text)
        self.assertIn('본문 미확인', text)
        self.assertNotIn('신규 변화의 중심은 실제 공격', text)
        self.assertNotIn(' · 확전 · ', text)
        self.assertFalse(row.get('signals_ko') or row.get('forced_tags') or row.get('deep_signal') or row.get('newidea_marks'))
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_final_gate_rejects_actual_same_hash_marked_analysis_red_body(self):
        fixture, now = self.marked_analysis_fixture()
        rows = fixture['articles']; text = fixture['actual_alert'].strip()
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def test_actual_refinery_restart_condemnation_is_diplomatic_reaction(self):
        fixture, _ = self.condemnation_shipping_fixture()
        row = fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'reaction')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·우크라이나·러시아 · 외교반응·개입검토')

    def test_condemnation_object_scope_does_not_hide_separate_actual_action(self):
        for title in ('트럼프, 우크라이나의 러시아 정유 시설 공격 재개를 비난했다',
                      '미국, 이란의 미사일 발사를 규탄했다',
                      'Trump condemned the resumption of Ukrainian refinery attacks',
                      'Trump denounced the resumption of Ukrainian refinery attacks'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'reaction')
                self.assertEqual(integrity.final_color(article(title)), 'yellow')
        for title in ('트럼프, 정유시설 공격 재개를 비난…이스라엘 공습 개시',
                      '우크라이나 러 정유시설 공격 재개했다…트럼프 비난',
                      '트럼프 비난에도 우크라이나 러 정유시설 공격 재개',
                      'Trump condemns Ukraine and launches airstrikes'):
            with self.subTest(title=title):
                self.assertIsNone(integrity.non_military_kind(article(title)))
                self.assertEqual(integrity.final_color(article(title)), 'red')
        row = article('우크라이나 러시아 에너지 시설 공격 재개를 발표했고 모스크바는 비난했다')
        self.assertEqual(integrity.non_military_kind(row), 'military_statement')

    def test_actual_blockade_fuel_shipments_are_not_a_new_military_attack(self):
        fixture, _ = self.condemnation_shipping_fixture()
        row = fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row), 'fuel_shipping')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·이란 · 봉쇄·연료 선적 보도')

    def test_fuel_shipments_preserve_a_separate_actual_military_action(self):
        row = article('이란 연료 선적, 미국 해군 봉쇄 위반…미국 공습 개시')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'red')
        self.assertNotEqual(integrity.non_military_kind(article('Iran launches attacks on fuel tankers despite blockade')), 'fuel_shipping')
        self.assertNotEqual(integrity.non_military_kind(article('이란 연료 가격 상승 전망')), 'fuel_shipping')

    def test_actual_condemnation_and_shipping_render_and_final_gate(self):
        fixture, now = self.condemnation_shipping_fixture()
        rows = fixture['articles']
        before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert(rows, fixture['markets'], now)
        self.assertEqual([r['classification_color'] for r in rows], ['yellow', 'yellow'])
        self.assertIn(html.escape(rows[0]['title_original']), text)
        for phrase in ('7월 이후', '최소 8척', '410만 배럴', '알려졌습니다', '가능성이 높습니다'):
            self.assertIn(phrase, text)
        self.assertNotIn(' · 확전 · ', text)
        self.assertNotIn('신규 변화의 중심은 실제 공격', text)
        self.assertEqual(text.count('본문 미확인'), 2)
        self.assertTrue(all(not r.get('signals_ko') and not r.get('forced_tags') for r in rows))
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [r['id'] for r in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            integrity.verify_alert()
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_final_gate_rejects_actual_same_hash_condemnation_shipping_body(self):
        fixture, now = self.condemnation_shipping_fixture()
        rows = fixture['articles']; text = fixture['actual_alert'].strip()
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [r['id'] for r in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE'):
                integrity.verify_alert()

    def test_final_gate_requires_visible_unverified_body_for_direct_feed_link(self):
        fixture, now = self.condemnation_shipping_fixture()
        rows = fixture['articles']
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert(rows, fixture['markets'], now)
        text = text.replace(' · RSS 입력 기준·본문 미확인', '')
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [r['id'] for r in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'unverified source body'):
                integrity.verify_alert()

    def energy_facility_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_energy_facility_38861224312.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def test_actual_energy_facility_plan_is_a_statement(self):
        fixture, _ = self.energy_facility_fixture()
        row = fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'military_statement')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·이란 · 군사 대응·보복 발언')

    def test_actual_energy_facility_nominal_restart_announcement_is_a_statement(self):
        fixture, _ = self.energy_facility_fixture()
        row = fixture['articles'][2]
        self.assertEqual(integrity.non_military_kind(row), 'military_statement')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '우크라이나·러시아 · 군사 대응·보복 발언')

    def test_actual_fallen_ceasefire_is_not_restraint(self):
        fixture, _ = self.energy_facility_fixture()
        row = fixture['articles'][3]
        self.assertFalse(integrity.mixed_restraint_attack(row))
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'red')

    def test_energy_facility_plans_and_announcement_scope_keep_other_attacks(self):
        for title in ('미국은 이란 에너지 시설에 대한 새로운 공격을 계획하고 있다',
                      '우크라이나, 러시아 에너지 시설 공격 재개를 발표',
                      '미국, 이란 핵 및 에너지 시설 공격을 검토하고 있다'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'military_statement')
        for title in ('우크라이나, 러시아 에너지 시설 공격 재개를 발표…이스라엘 공습 개시',
                      '우크라이나, 러시아 에너지 시설 공격 재개했다…성명을 발표',
                      '미국, 이란 에너지 시설 공격을 계획…러시아 미사일 발사'):
            with self.subTest(title=title):
                self.assertIsNone(integrity.non_military_kind(article(title)))
                self.assertEqual(integrity.final_color(article(title)), 'red')

    def test_fallen_truce_still_preserves_explicit_separate_restraint(self):
        for title in ('휴전 무너졌다…우크라이나 공격 자제했지만 러시아 공격 계속',
                      '휴전 무너졌지만 우크라이나 공격 중단…러시아 공격 재개'):
            with self.subTest(title=title):
                self.assertTrue(integrity.mixed_restraint_attack(article(title)))

    def test_energy_facility_explicit_future_and_negation_not_promoted_to_attack(self):
        for title in ('미국, 이란 에너지 시설 공격 재개하겠다',
                      '미국, 이란 에너지 시설 공격 재개하지 않겠다',
                      '미국, 이란 핵 시설을 공격하지 않겠다고 밝혔다'):
            with self.subTest(title=title):
                row = article(title)
                self.assertEqual(integrity.non_military_kind(row), 'military_statement')
                self.assertEqual(integrity.final_color(row), 'yellow')

    def test_actual_energy_facility_render_preserves_distinct_headlines_and_gate(self):
        fixture, now = self.energy_facility_fixture()
        rows = fixture['articles']
        before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert(rows, fixture['markets'], now)
        self.assertEqual([r['classification_color'] for r in rows], ['yellow', 'yellow', 'yellow', 'red'])
        self.assertTrue(all(html.escape(r['title_original']) in text for r in rows))
        self.assertNotIn('후속 협상 실무 의제에 에너지 인프라 포함', text)
        self.assertTrue(all(not r.get('signals_ko') and not r.get('forced_tags') for r in rows))
        self.assertNotIn('동일 제목 중복', quality._alert_quality_issues(text))
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [r['id'] for r in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            integrity.verify_alert()
        self.assertTrue(all(r.get('body_verified') is False for r in receipt['articles']))
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_final_gate_rechecks_energy_plan_color_with_matching_body_hash(self):
        fixture, now = self.energy_facility_fixture()
        rows = fixture['articles']
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert(rows, fixture['markets'], now)
        rows[0]['classification_color'] = 'red'
        text = text.replace('🟡 [신규] <b>1.', '🔴 [신규] <b>1.')
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [r['id'] for r in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stack.enter_context(patch.object(integrity, '_verify'))
            with self.assertRaisesRegex(RuntimeError, 'statement presented as a new attack'):
                integrity.verify_alert()

    def test_actual_ceasefire_collapse_restart_is_not_restraint(self):
        fixture, _ = self.report_stage_fixture()
        row = fixture['articles'][0]
        self.assertFalse(integrity.mixed_restraint_attack(row))
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'red')
        self.assertEqual(integrity.topic_label(row), '우크라이나·러시아 · 정유시설 공격 보도')

    def test_actual_bombing_report_delay_is_not_a_new_bombing(self):
        fixture, _ = self.report_stage_fixture()
        row = fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row), 'military_report')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·이란 · 공격 조사·보고서 공표')

    def test_collapsed_ceasefire_mentions_do_not_establish_restraint(self):
        for title in ('트럼프 에너지 휴전 파기…우크라이나 러 정유시설 공습 재개',
                      '휴전 결렬…러시아 공격 계속',
                      'Ceasefire has collapsed…Russia continues attacks',
                      'Truce failed but Russia resumes strikes'):
            with self.subTest(title=title):
                self.assertFalse(integrity.mixed_restraint_attack(article(title)))

    def test_explicit_restraint_survives_another_failed_truce_mention(self):
        row = article('휴전 붕괴…우크라이나 공격 자제했지만 러시아는 계속 공격')
        self.assertTrue(integrity.mixed_restraint_attack(row))
        self.assertEqual(integrity.final_color(row), 'yellow')

    def test_bombing_report_keeps_its_stage_despite_body_attack_background(self):
        row = article('미 국방부, 이란 초등학교 폭격 조사보고서 공개')
        row['description'] = '배경에는 앞선 미사일 공격과 폭격 피해, 호르무즈 항로 제한이 있다.'
        row['signals_ko'] = ['새 공격과 호르무즈 봉쇄']
        row['forced_tags'] = ['확전']
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([row], [], NOW)
        self.assertEqual(row['classification_color'], 'yellow')
        self.assertEqual(row['tags'], ['공격 조사·보고서 공표'])
        self.assertIn('미국·이란 · 공격 조사·보고서 공표', text)
        self.assertIn(html.escape(row['title_original']), text)
        self.assertNotIn('이란·호르무즈', text)
        self.assertNotIn('새 공격과 호르무즈 봉쇄', text)
        self.assertIn('조사·보고서 공표 단계', text)

    def test_report_mention_does_not_hide_a_separate_new_attack(self):
        for title in ('미 국방부, 이란 초등학교 폭격 조사보고서 공개…러시아 공습 개시',
                      '우크라이나, 러 정유시설 공습 재개…폭격 조사보고서도 공개',
                      'US releases bombing investigation report; Russia resumes airstrikes',
                      '미 국방부, 폭격 조사보고서 공개…러시아는 우크라이나를 폭격했다',
                      '이란 공격 조사보고서 공개…이스라엘이 레바논을 공습하고 있다',
                      'US releases bombing investigation report; Russia bombs Ukraine'):
            with self.subTest(title=title):
                row = article(title)
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row), 'red')

    def test_english_investigation_report_is_not_an_attack(self):
        row = article('US delays Iran school bombing investigation report until after midterms')
        self.assertEqual(integrity.non_military_kind(row), 'military_report')
        self.assertEqual(integrity.final_color(row), 'yellow')

    def test_actual_report_stage_render_preserves_four_titles_without_background_cache(self):
        fixture, now = self.report_stage_fixture()
        rows = fixture['articles']
        before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert(rows, fixture['markets'], now)
        self.assertEqual([row['classification_color'] for row in rows], ['red', 'yellow', 'red', 'red'])
        for row in rows:
            self.assertIn(html.escape(row['title_original']), text)
        self.assertEqual(rows[0]['tags'], ['정유시설 공격 보도'])
        self.assertEqual(rows[1]['tags'], ['공격 조사·보고서 공표'])
        self.assertTrue(all(not row.get('body_verified') for row in rows))
        self.assertNotIn('자제 발언·상대 공격 주장', text)
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_final_gate_rejects_actual_same_hash_report_stage_errors(self):
        fixture, now = self.report_stage_fixture()
        receipt = evidence.alert_receipt(fixture['articles'], fixture['markets'], now, fixture['bad_alert'])
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(fixture['bad_alert'], encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in fixture['articles']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stack.enter_context(patch.object(integrity, '_verify'))
            with self.assertRaisesRegex(RuntimeError, 'rendered topic differs'):
                integrity.verify_alert()

    def test_final_gate_recomputes_report_stage_after_other_items_are_corrected(self):
        fixture, now = self.report_stage_fixture()
        rows = fixture['articles']
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert(rows, fixture['markets'], now)
        text = text.replace('🟡 [속보] <b>2.', '🔴 [속보] <b>2.')
        rows[1]['classification_color'] = 'red'
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in rows]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stack.enter_context(patch.object(integrity, '_verify'))
            with self.assertRaisesRegex(RuntimeError, 'statement presented as a new attack'):
                integrity.verify_alert()

    def test_rejected_pause_request_is_not_an_observed_attack_pause(self):
        fixture, _ = self.ceasefire_rejection_fixture()
        row = fixture['articles'][0]
        self.assertFalse(integrity.mixed_restraint_attack(row))
        self.assertEqual(integrity.non_military_kind(row), 'military_statement')
        self.assertEqual(integrity.topic_label(row), '우크라이나·러시아 · 군사 대응·보복 발언')

    def test_ceasefire_rejection_is_not_a_new_ceasefire_announcement(self):
        fixture, _ = self.ceasefire_rejection_fixture()
        row = fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row), 'ceasefire_position')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '우크라이나·러시아 · 휴전·공격 중단 입장')

    def test_rejection_title_with_separate_actual_attack_stays_red(self):
        for title in ('젤렌스키, 휴전 구상 거부…러 정유시설 공격 재개했다',
                      '젤렌스키, 트럼프 휴전 구상에 반기…러 정유시설 폭격 재개 - 데일리안',
                      '젤렌스키, 공격 중단 요구 거부…러시아 미사일 발사',
                      '러시아 공습 개시…젤렌스키, 에너지 휴전 걷어찼다'):
            with self.subTest(title=title):
                row = article(title)
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row), 'red')

    def test_rejected_pause_is_detected_from_the_current_title_only(self):
        row = article('트럼프, 에너지 휴전 발표…우크라이나 조건부 동참')
        row['description'] = '그보다 앞선 공격 중단 요구 거부와 휴전 철회 발언을 배경으로 소개했다.'
        self.assertNotEqual(integrity.non_military_kind(row), 'ceasefire_position')

    def test_explicit_future_after_rejection_is_not_completed_action(self):
        for title in ('젤렌스키, 공격 중단 요구 거부…“공격 재개하겠다”',
                      '우크라이나, 휴전 요구 거부…미사일 발사할 계획',
                      '젤렌스키, 휴전 거부…공습 재개할 수 있다'):
            with self.subTest(title=title):
                row = article(title)
                self.assertEqual(integrity.non_military_kind(row), 'military_statement')
                self.assertEqual(integrity.final_color(row), 'yellow')

    def test_refinery_action_title_overrides_old_ceasefire_topic(self):
        row = article('젤렌스키, 트럼프에 반기 들었다…러 정유시설 공습 재개')
        row['description'] = '과거 트럼프의 에너지 휴전 발표와 양측 검증을 배경으로 설명했다.'
        row['signals_ko'] = ['에너지 인프라 상호 공격 자제·중단']
        row['classification_color'] = 'yellow'
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([row], [], NOW)
        self.assertEqual(row['classification_color'], 'red')
        self.assertIn('우크라이나·러시아 · 정유시설 공격 보도', text)
        self.assertIn(html.escape(row['title_original']), text)
        self.assertNotIn('에너지 인프라 상호 공격 자제·중단', text)
        self.assertEqual(row['tags'], ['정유시설 공격 보도'])

    def test_refinery_future_and_negation_are_not_forced_actual_attacks(self):
        for title in ('젤렌스키, 러 정유시설 공격 재개하겠다',
                      '우크라이나, 러 정유시설 공습 재개하지 않았다',
                      '젤렌스키, 러 정유소 공격 재개 여부 검토'):
            with self.subTest(title=title):
                self.assertFalse(integrity._headline_refinery_action(article(title)))

    def test_actual_rejection_render_preserves_negation_request_and_future(self):
        fixture, now = self.ceasefire_rejection_fixture()
        rows = fixture['articles']
        before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert(rows, fixture['markets'], now)
        self.assertEqual([row['classification_color'] for row in rows], ['yellow', 'yellow'])
        for row in rows:
            self.assertIn(html.escape(row['title_original']), text)
        self.assertNotIn('에너지 휴전 발표·양측 검증 대기', text)
        self.assertNotIn('자제 발언·상대 공격 주장', text)
        self.assertNotIn('조건부 동참 의사', text)
        self.assertIn('거부·철회·재개 방침', text)
        self.assertEqual([row['body_verified'] for row in rows], [False, True])
        self.assertEqual(watch.STATE.read_bytes(), before)

    def test_final_gate_rejects_actual_same_hash_rejection_wrong_topics(self):
        fixture, now = self.ceasefire_rejection_fixture()
        text = fixture['bad_alert']
        receipt = evidence.alert_receipt(fixture['articles'], fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in fixture['articles']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stack.enter_context(patch.object(integrity, '_verify'))
            with self.assertRaisesRegex(RuntimeError, 'rendered topic differs'):
                integrity.verify_alert()

    def test_actual_unquoted_restart_declaration_is_a_statement(self):
        fixture, _ = self.restart_declaration_fixture()
        row = fixture['articles'][0]
        self.assertEqual(integrity.non_military_kind(row), 'military_statement')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '우크라이나·러시아 · 군사 대응·보복 발언')

    def test_unquoted_refinery_declaration_forms_are_scoped_statements(self):
        for title in ('젤렌스키 "美 요구 거부"… 러시아 정유시설 공격 재개 선언',
                      '젤렌스키, 러 정유시설 공격 재개 방침',
                      '우크라이나, 러시아 정유소 공습 재개 계획',
                      '젤렌스키, 러시아 정유공장 타격을 재개하기로 선언'):
            with self.subTest(title=title):
                row = article(title)
                self.assertEqual(integrity.non_military_kind(row), 'military_statement')
                self.assertEqual(integrity.final_color(row), 'yellow')

    def test_declaration_keeps_independent_and_completed_actions(self):
        for title in ('젤렌스키, 러 정유시설 공격 재개 선언…러시아 미사일 발사',
                      '러시아 공습 개시…젤렌스키, 러 정유시설 공격 재개 선언',
                      '젤렌스키, 러 정유시설 공격 재개했다…추가 방침 선언',
                      '우크라이나, 러 정유시설 공격 재개하고 있다…추가 대응 선언'):
            with self.subTest(title=title):
                row = article(title)
                self.assertIsNone(integrity.non_military_kind(row))
                self.assertEqual(integrity.final_color(row), 'red')

    def test_restart_declaration_is_not_inferred_from_body_background(self):
        row = article('우크라이나, 러시아 정유시설 공격 재개')
        row['description'] = '앞선 인터뷰에서 공격 재개 선언과 방침을 설명했다.'
        self.assertIsNone(integrity.non_military_kind(row))

    def test_actual_declaration_render_preserves_headline_and_other_rows(self):
        fixture, now = self.restart_declaration_fixture()
        rows = fixture['articles']
        metadata = copy.deepcopy(rows[0]['source_metadata'])
        before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', fixture['market_source_status'], create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        self.assertEqual([row['classification_color'] for row in rows], ['yellow', '', 'red'])
        first = text.split('[신규] <b>2.')[0]
        self.assertIn(html.escape(rows[0]['title_original']), first)
        self.assertIn('우크라이나·러시아 · 군사 대응·보복 발언', first)
        self.assertNotIn('에너지 휴전 발표', first)
        self.assertNotIn('랴잔 정유공장 공격·피격 신호', first)
        self.assertNotIn('우크라이나 에너지 인프라 공격 신호', first)
        self.assertNotIn('휴전·평화', first)
        self.assertEqual(rows[0]['source_metadata'], metadata)
        self.assertTrue(rows[0]['body_verified'])
        self.assertEqual(watch.STATE.read_bytes(), before)
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual([r['id'] for r in receipt['articles'] if r['rendered']], [r['id'] for r in rows])
        for row in rows[1:]:
            self.assertIn(html.escape(row['title_original']), text)

    def test_final_gate_rejects_actual_same_hash_declaration_wrong_topic(self):
        fixture, now = self.restart_declaration_fixture()
        text = fixture['bad_alert']
        receipt = evidence.alert_receipt(fixture['articles'], fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in fixture['articles']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stack.enter_context(patch.object(integrity, '_verify'))
            with self.assertRaisesRegex(RuntimeError, 'rendered topic differs'):
                integrity.verify_alert()

    def test_declaration_score_clears_prior_peace_tags_without_new_sources(self):
        fixture, now = self.restart_declaration_fixture()
        row = fixture['articles'][0]
        score, tags = integrity.score_item(row, now)
        self.assertGreater(score, 0)
        self.assertEqual(tags, ['군사 대응·보복 발언'])
        self.assertEqual(row['tags'], tags)
        self.assertEqual(row['signals_ko'], [])
        self.assertEqual(row['forced_tags'], [])
        self.assertTrue(row['body_verified'])

    def test_declaration_final_gate_rechecks_extra_summary_and_cache(self):
        fixture, now = self.restart_declaration_fixture()
        rows = fixture['articles']
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            clean = integrity.build_alert(rows, fixture['markets'], now)
        title = html.escape(rows[0]['title_original'])
        for mutate_text, mutate_cache, expected in (
                (True, False, 'background summary'),
                (False, True, 'background event cache')):
            with self.subTest(summary=mutate_text, cache=mutate_cache), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                text = clean.replace(title, title + '\n- 에너지 인프라 상호 공격 자제·중단이 부상') if mutate_text else clean
                current = copy.deepcopy(rows)
                if mutate_cache:
                    current[0]['forced_tags'] = ['휴전·평화']
                receipt = evidence.alert_receipt(current, fixture['markets'], now, text)
                root = Path(folder)
                for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                    stack.enter_context(patch.object(watch, attr, root/name))
                watch.ALERT.write_text(text, encoding='utf-8')
                watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in current]}), encoding='utf-8')
                watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                stack.enter_context(patch.object(integrity, '_verify'))
                with self.assertRaisesRegex(RuntimeError, expected):
                    integrity.verify_alert()

    def test_declared_article_body_precedes_unrelated_global_paragraphs(self):
        # 38709332236's later exact-source HTML has nested div#font nodes;
        # the unrelated navigation/footer are p elements. Text is synthetic.
        body = '원문 기사 본문에서 군 당국의 추가 작전 검토와 결정 전 단계를 설명한다. ' * 12
        unrelated = '<p>' + '다른 기사 목록과 저작권 안내문은 현재 기사 본문이 아니다. ' * 12 + '</p>'
        page = unrelated + '<div id="font" class="article_body"><div id="font" class="news_bm">' + body + '</div></div>' + unrelated
        actual = source_body._extract_body(page)
        self.assertEqual(actual, body.strip())
        self.assertNotIn('저작권', actual)

    def test_empty_declared_article_body_does_not_fall_back_to_footer(self):
        page = '<div class="article_body"></div><p>' + '저작권과 관련 기사 목록 안내문. ' * 30 + '</p>'
        self.assertEqual(source_body._extract_body(page), '')

    def test_declared_body_ignores_script_and_related_widgets(self):
        body = '주 기사 본문의 내용이며 별도 문장의 순서와 부정을 그대로 보존한다. ' * 12
        page = ('<div class="article_body"><div>' + body + '</div><script>오류 신호</script>'
                '<aside><p>관련기사 공격 재개</p></aside><div class="related_news">다른 사건</div></div>')
        self.assertEqual(source_body._extract_body(page), body.strip())

    def test_declared_body_handles_void_tags_without_capturing_footer(self):
        first, second = '첫 기사 문장과 검토 단계. ' * 15, '다음 기사 문장과 조건부 방침. ' * 15
        page = '<div itemprop="articleBody">' + first + '<br><img src="x">' + second + '</div><p>본문 밖</p>'
        self.assertEqual(source_body._extract_body(page), ' '.join((first + ' ' + second).split()))

    def test_short_declared_body_remains_unverified(self):
        self.assertEqual(source_body._extract_body('<div class="article-body">짧은 소개문</div><p>'+'다른 기사 내용. '*80+'</p>'), '')

    def test_existing_jsonld_article_body_keeps_precedence(self):
        body = '구조화된 주 기사 본문이며 실제 기사 내용과 기준을 보존한다. ' * 12
        page = '<script type="application/ld+json">' + json.dumps({'articleBody':body},ensure_ascii=False) + '</script>'
        page += '<div class="article_body">별도 짧은 소개</div>'
        self.assertEqual(source_body._extract_body(page), body.strip())

    def test_kbs_speech_article_precedes_recommendation_boilerplate(self):
        # Run #826's KBS page stored the article in messageText while the
        # generic declared body captured recommendations and copyright text.
        first = '참모진은 외교와 군사 선택지를 놓고 이견을 보였으며 결정은 아직 발표되지 않았다. ' * 6
        second = '이 문장은 새 공습이 일어났다는 뜻이 아니라 정책 논의 단계를 설명한다. ' * 6
        speech = first + '<br />' + second
        footer = '각 플랫폼에서 최근 1시간 동안 많이 본 KBS 기사를 제공합니다. ' * 8
        page = ('<link rel="canonical" href="https://news.kbs.co.kr/news/view.do?ncd=8706883">'
                '<script>var messageText = ' + json.dumps(speech, ensure_ascii=False) + ';</script>'
                '<div class="article_body">' + footer + '</div>')
        actual = source_body._extract_body(page)
        self.assertEqual(actual, ' '.join((first + ' ' + second).split()))
        self.assertNotIn('최근 1시간 동안 많이 본', actual)
        short = page.replace(json.dumps(speech, ensure_ascii=False), json.dumps('짧은 안내문', ensure_ascii=False))
        self.assertEqual(source_body._extract_body(short), '')

    def test_actual_quoted_refinery_resumption_is_a_statement(self):
        fixture, _ = self.refinery_statement_fixture()
        row = fixture['articles'][1]
        self.assertEqual(integrity.non_military_kind(row), 'military_statement')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '우크라이나·러시아 · 군사 대응·보복 발언')

    def test_refinery_statement_preserves_original_over_attack_cache(self):
        fixture, now = self.refinery_statement_fixture()
        row = fixture['articles'][1]
        row['title_ko'] = '우크라이나가 러시아 정유시설 공격을 재개했다'
        row['signals_ko'] = ['우크라정유시설공격재개확인']
        row['tags'] = ['확전', '공격확대예고']
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([row], [], now)
        self.assertIn(html.escape(row['title_original']), text)
        self.assertEqual(row['classification_color'], 'yellow')
        self.assertEqual(row['signals_ko'], [])
        self.assertNotIn('🔴 [신규]', text)
        self.assertNotIn('공격을 재개했다', text)

    def test_preserved_four_article_replay_has_statement_stage_and_same_ids(self):
        fixture, now = self.refinery_statement_fixture()
        rows = fixture['articles']
        state_before = watch.STATE.read_bytes()
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', {}, create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual([r['id'] for r in receipt['articles'] if r['rendered']], [r['id'] for r in rows])
        self.assertEqual([r['classification_color'] for r in rows], ['yellow'] * 4)
        self.assertIn('발언·검토 단계', text)
        self.assertNotIn('신규 변화의 중심은 실제 공격', text)
        self.assertNotIn('🔴 [신규]', text)
        for row in rows:
            self.assertIn(html.escape(row['title_original']), text)
            self.assertFalse(row['body_verified'])
        self.assertEqual(watch.STATE.read_bytes(), state_before)

    def test_final_gate_rejects_actual_same_hash_red_refinery_statement(self):
        fixture, now = self.refinery_statement_fixture()
        text = fixture['bad_alert']
        receipt = evidence.alert_receipt(fixture['articles'], fixture['markets'], now, text)
        self.assertEqual(receipt['alert_sha256'], fixture['provenance']['alert_sha256'])
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id'] for row in fixture['articles']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stack.enter_context(patch.object(integrity, '_verify'))
            with self.assertRaisesRegex(RuntimeError, 'rendered topic differs'):
                integrity.verify_alert()

    def test_refinery_statement_gate_rechecks_color_with_correct_topic(self):
        fixture, now = self.refinery_statement_fixture()
        row = fixture['articles'][1]
        text = ('🔴 [신규] <b>1. ' + integrity.topic_label(row) + '</b>\n'
                + html.escape(row['title_original']) + '\n<a href="' + row['link'] + '">원문</a>')
        receipt = evidence.alert_receipt([row], [], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stack.enter_context(patch.object(integrity, '_verify'))
            with self.assertRaisesRegex(RuntimeError, 'statement presented'):
                integrity.verify_alert()

    def test_quoted_future_refinery_forms_remain_statements(self):
        for title in ('젤렌스키 “러 정유시설 공격 재개”…정면돌파 시사',
                      '우크라이나 "러시아 정유소 공격 재개할 계획"',
                      '젤렌스키 "러 정유시설 공격 재개하겠다"'):
            with self.subTest(title=title):
                self.assertEqual(integrity.non_military_kind(article(title)), 'military_statement')
                self.assertEqual(integrity.final_color(article(title)), 'yellow')

    def test_quoted_completed_refinery_actions_remain_attacks(self):
        for title in ('젤렌스키 "러 정유시설 공격 재개했다"…정면돌파 시사',
                      '젤렌스키 "러 정유시설 공격 재개하고 있다"…추가 대응 시사',
                      '우크라이나, 러 정유시설 공격 재개…젤렌스키 추가 압박 시사'):
            with self.subTest(title=title):
                self.assertIsNone(integrity.non_military_kind(article(title)))
                self.assertEqual(integrity.final_color(article(title)), 'red')

    def test_independent_action_outside_refinery_policy_quote_wins(self):
        for title in ('젤렌스키 "러 정유시설 공격 재개"…방침 시사, 러시아 미사일 발사',
                      '러시아 공습 개시…젤렌스키 "러 정유시설 공격 재개" 방침 시사'):
            with self.subTest(title=title):
                self.assertIsNone(integrity.non_military_kind(article(title)))
                self.assertEqual(integrity.final_color(article(title)), 'red')

    def test_other_actual_action_inside_same_policy_quote_is_not_hidden(self):
        row = article('젤렌스키 "러시아 미사일 발사, 러 정유시설 공격 재개" 방침 시사')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'red')


    def riyadh_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_riyadh_headline_38636753771.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def test_rejected_riyadh_reports_keep_three_distinct_source_headlines(self):
        fixture, now = self.riyadh_fixture()
        rows = fixture['articles']
        with patch.object(integrity.body_parallel, '_safe_enrich'), patch.object(watch, 'market_source_status', {}, create=True):
            text = integrity.build_alert(rows, fixture['markets'], now)
        receipt = evidence.alert_receipt(rows, fixture['markets'], now, text)
        self.assertEqual([r['id'] for r in receipt['articles'] if r['rendered']],
                         [r['id'] for r in rows])
        self.assertFalse(integrity._same_source_article(rows[0], rows[1]))
        for row in rows:
            self.assertIn(row['title_original'], html.unescape(text))
            self.assertEqual(row['classification_color'], 'red')
            self.assertNotIn('duplicate_of', row)
        self.assertNotIn('공격·요격 신호', text)
        self.assertNotIn('동일 제목 중복', quality._alert_quality_issues(text))

    def test_riyadh_topic_does_not_add_houthi_actor_absent_from_headline(self):
        row = article('사우디, 리야드서 이란 미사일 요격')
        self.assertFalse(integrity._riyadh_missile_headline(row))
        self.assertNotIn('후티', integrity.topic_label(row))

    def test_riyadh_attack_claim_does_not_inherit_background_interception(self):
        fixture, _ = self.riyadh_fixture()
        row = fixture['articles'][1]
        row['article_text'] = '배경: 사우디 주도 연합군이 리야드 북쪽에서 탄도미사일을 요격했다고 발표했다.'
        row['title_ko'] = '사우디 주도 연합군, 후티 미사일 요격 확인'
        self.assertEqual(integrity.topic_label(row), '사우디·후티 · 리야드 미사일 보도')
        self.assertEqual(integrity._display_headline(row), row['title_original'])
        self.assertIn('명중', integrity._display_headline(row))
        self.assertNotIn('요격', integrity._display_headline(row))

    def test_riyadh_explicit_interception_preserves_actor_and_claim_contrast(self):
        row = article('사우디 연합군, 리야드 후티 미사일 요격…후티는 공항 명중 주장')
        text = integrity.build_alert([row], [], NOW)
        self.assertIn(row['title_original'], text)
        self.assertIn('후티는 공항 명중 주장', text)
        self.assertEqual(row['classification_color'], 'red')

    def test_riyadh_warning_and_discussion_remain_yellow(self):
        for title, kind in (
                ('후티, 리야드 미사일 공격 예고', 'military_statement'),
                ('후티, 리야드 미사일 발사 검토', 'military_discussion')):
            with self.subTest(title=title):
                row = article(title)
                text = integrity.build_alert([row], [], NOW)
                self.assertEqual(integrity.non_military_kind(row), kind)
                self.assertEqual(row['classification_color'], 'yellow')
                self.assertIn(title, text)
                self.assertNotIn('🔴 [신규]', text)

    def test_english_riyadh_claim_retains_original_over_cached_translation(self):
        row = article('Houthis claim missile hit Riyadh airport')
        row['title_ko'] = '사우디 연합군, 리야드 미사일 요격 확인'
        text = integrity.build_alert([row], [], NOW)
        self.assertIn(row['title_original'], text)
        self.assertNotIn('요격 확인', text)

    def test_final_gate_rejects_same_hash_riyadh_summary_or_invented_topic(self):
        fixture, _ = self.riyadh_fixture()
        for topic, summary, expected in (
                ('사우디·후티 · 리야드 미사일 요격', fixture['articles'][1]['title_original'], 'topic differs'),
                ('사우디·후티 · 리야드 미사일 보도', '후티의 리야드 탄도미사일 공격·요격 신호', 'headline differs')):
            with self.subTest(topic=topic, summary=summary), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                row = copy.deepcopy(fixture['articles'][1])
                text = '🔴 [신규] <b>1. ' + topic + '</b>\n' + summary + '\n<a href="' + row['link'] + '">원문</a>'
                receipt = evidence.alert_receipt([row], [], NOW, text)
                root = Path(folder)
                for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                    stack.enter_context(patch.object(watch, attr, root/name))
                watch.ALERT.write_text(text, encoding='utf-8')
                watch.PENDING.write_text(json.dumps({'ids': [row['id']]}), encoding='utf-8')
                watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                stack.enter_context(patch.object(integrity, '_verify'))
                with self.assertRaisesRegex(RuntimeError, expected):
                    integrity.verify_alert()

    def macro_fixture(self):
        path = Path(__file__).parent/'test_fixtures/war_macro_effect_38570159999.json'
        fixture = json.loads(path.read_text(encoding='utf-8'))
        return fixture, dt.datetime.fromisoformat(fixture['provenance']['queried_at_kst'])

    def test_preserved_cpi_report_keeps_prices_instead_of_cached_peace_meeting(self):
        fixture, now = self.macro_fixture()
        row = fixture['article']
        score, tags = integrity.score_item(row, now)
        row['score'], row['tags'] = score, tags
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([row], [], now)
        self.assertGreater(score, 0)
        self.assertEqual(integrity.non_military_kind(row), 'market_effect')
        self.assertEqual(row['classification_color'], 'yellow')
        self.assertIn('미국·물가 · 전쟁 파급 보도', text)
        self.assertIn(row['title_original'], text)
        self.assertIn('9월 CPI 3.7% 상승', text)
        self.assertEqual(row['signals_ko'], [])
        self.assertEqual(row['forced_tags'], [])
        self.assertEqual(row['tags'], ['전쟁의 물가 파급 보도'])
        for stale in ('젤렌스키', 'Trump 회동', '휴전·평화', '종전·협상'):
            self.assertNotIn(stale, text)
        receipt = evidence.alert_receipt([row], [], now, text)
        self.assertEqual([x['id'] for x in receipt['articles'] if x['rendered']], [row['id']])

    def test_late_september_requires_source_actors_and_meeting_predicate(self):
        fixture, _ = self.macro_fixture()
        signals, marks = newideas._newidea_signals(fixture['article'])
        self.assertNotIn('트럼프후속회동', marks)
        self.assertFalse(any('젤렌스키' in x for x in signals))
        actual_meeting = article('젤렌스키, 9월 말 트럼프와 회동 예정')
        _, marks = newideas._newidea_signals(actual_meeting)
        self.assertIn('트럼프후속회동', marks)

    def test_same_hash_cpi_body_with_cached_meeting_is_rejected(self):
        fixture, now = self.macro_fixture()
        row, text = fixture['article'], fixture['bad_rendered_block']
        receipt = evidence.alert_receipt([row], [], now, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stack.enter_context(patch.object(integrity, '_verify'))
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE: rendered topic differs'):
                integrity.verify_alert()

    def test_explicit_new_attack_clause_is_not_replaced_by_macro_stage(self):
        row = article('이란, 공습 재개…전쟁 여파에 미국 CPI 물가 상승')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'red')

    def test_explicit_bilateral_peace_implementation_is_not_replaced_by_macro_stage(self):
        row = article('러시아·우크라이나, 휴전 합의·양측 공격 중단 이행 확인…전쟁 물가 부담 완화 기대')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'green')

    def test_rejected_production_alias_pair_keeps_exact_origin_once(self):
        fixture, now = self.alias_fixture()
        feed, origin = fixture['articles'][:2]
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert(fixture['articles'], fixture['markets'], now)
        receipt = evidence.alert_receipt(fixture['articles'], fixture['markets'], now, text)
        rendered = [row['id'] for row in receipt['articles'] if row['rendered']]
        self.assertEqual(rendered, [origin['id'], *[row['id'] for row in fixture['articles'][2:]]])
        self.assertNotIn(feed['link'], text)
        self.assertIn(origin['link'], text)
        self.assertEqual(feed['duplicate_of'], origin['id'])
        self.assertEqual(feed['render_withheld'], 'duplicate_source_article')
        self.assertFalse(feed['body_verified'])
        self.assertTrue(origin['body_verified'])
        self.assertNotIn('동일 제목 중복', quality._alert_quality_issues(text))

    def test_alias_preference_is_independent_of_input_order(self):
        fixture, now = self.alias_fixture()
        for reverse in (False, True):
            pair = copy.deepcopy(fixture['articles'][:2])
            if reverse:
                pair.reverse()
            with self.subTest(reverse=reverse), patch.object(integrity.body_parallel, '_safe_enrich'):
                text = integrity.build_alert(pair, [], now)
            receipt = evidence.alert_receipt(pair, [], now, text)
            self.assertEqual([row['id'] for row in receipt['articles'] if row['rendered']],
                             [fixture['articles'][1]['id']])

    def test_alias_shared_resolved_url_does_not_mark_hidden_feed_rendered(self):
        fixture, now = self.alias_fixture()
        feed, origin = fixture['articles'][:2]
        feed['resolved_url'] = origin['link']
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([feed, origin], [], now)
        receipt = evidence.alert_receipt([feed, origin], [], now, text)
        self.assertFalse(receipt['articles'][0]['rendered'])
        self.assertTrue(receipt['articles'][1]['rendered'])

    def test_same_publisher_words_negation_order_and_count_are_required(self):
        for title in ('우크라이나 러시아 공격', '러시아 우크라이나 공격 안 한다',
                      '러시아 우크라이나 선박 24척 공격'):
            left = article(title)
            right = article({'우크라이나 러시아 공격': '러시아 우크라이나 공격',
                             '러시아 우크라이나 공격 안 한다': '러시아 우크라이나 공격 한다',
                             '러시아 우크라이나 선박 24척 공격': '러시아 우크라이나 선박 42척 공격'}[title])
            with self.subTest(title=title):
                self.assertFalse(integrity._same_source_article(left, right))

    def test_alias_different_publisher_host_or_publication_remains_unresolved(self):
        fixture, _ = self.alias_fixture()
        feed, origin = fixture['articles'][:2]
        variants = [dict(origin, source='다른 매체'),
                    dict(origin, link='https://other.example/article', resolved_url='https://other.example/article'),
                    dict(origin, published=format_datetime(dt.datetime(2026, 10, 14, 15, 48, tzinfo=watch.KST))),
                    dict(origin, published=''),
                    dict(origin, source_metadata={'publication_status': 'conflict'})]
        for row in variants:
            with self.subTest(row=row):
                self.assertFalse(integrity._same_source_article(feed, row))

    def test_alias_same_title_different_time_still_hits_existing_quality_gate(self):
        fixture, now = self.alias_fixture()
        feed, origin = fixture['articles'][:2]
        origin['published'] = format_datetime(now-dt.timedelta(minutes=10))
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([feed, origin], [], now)
        self.assertIn('동일 제목 중복', quality._alert_quality_issues(text))

    def test_run742_matching_event_summary_uses_verified_original_once(self):
        """The real run #742 had a verified original and a matching RSS relay."""
        now = dt.datetime(2026, 11, 3, 12, 43, tzinfo=watch.KST)
        summary = '이란 남부 시리크·게슘 일대: 단순 폭발음에서 발사체 피격 보도로 단계 상승'
        feed = article('미국, 선거 전날 이란 게슘 섬 타격…"선박 공격에 방어적 조치" - SBS 뉴스',
                       source='SBS 뉴스', link='https://news.google.com/rss/articles/run742')
        original = article('美, 선거전날 이란 게슘섬 타격…"선박 공격에 방어적 조치"',
                           link='https://www.fnnews.com/news/202611031033239690')
        for row, item_id in ((feed, 'run742-feed'), (original, 'run742-original')):
            row['id'] = item_id
            row['signals_ko'] = [summary, '공격 주체·정확한 표적·사상자는 확인 대기']
            row['published'] = format_datetime(now - dt.timedelta(minutes=60))
        original['body_verified'] = True
        original['source_metadata'] = {'title': original['title_original'], 'publication_status': 'verified'}
        with patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([feed, original], [], now)
        receipt = evidence.alert_receipt([feed, original], [], now, text)
        self.assertEqual([x['id'] for x in receipt['articles'] if x['rendered']], ['run742-original'])
        self.assertEqual(feed['render_withheld'], 'same_rendered_event_summary')
        self.assertNotIn('동일 제목 중복', quality._alert_quality_issues(text))

    def test_same_summary_with_different_source_headlines_is_not_collapsed(self):
        first = article('이란 게슘 섬 타격 보도', link='https://www.fnnews.com/news/one')
        other = article('러시아 우크라이나 항구 공습 보도', source='다른 매체', link='https://other.example/two')
        first['signals_ko'] = other['signals_ko'] = ['공격 보도 단계 상승']
        self.assertEqual(len(integrity._distinct_rendered_event_summaries([first, other])), 2)

    def test_run744_reposts_share_event_phrase_despite_political_prefaces(self):
        summary = '이란 남부 시리크·게슘 일대: 단순 폭발음에서 발사체 피격 보도로 단계 상승'
        original = article('美, 선거전날 이란 게슘섬 타격…"선박 공격에 방어적 조치"',
                           link='https://www.fnnews.com/news/202611031033239690')
        original['body_verified'] = True
        original['source_metadata'] = {'title': original['title_original'], 'publication_status': 'verified'}
        animal = article('"중간선거 전 공격 없다! 또 뒤통수 친 트럼프"...WSJ “美, 이란 게슘섬 타격” - 애니멀플래닛',
                         source='애니멀플래닛', link='https://news.google.com/rss/articles/animal')
        seoul = article('중간선거 전 공격 없다더니…WSJ “美, 이란 게슘섬 타격” [핫이슈] - 서울신문',
                        source='서울신문', link='https://news.google.com/rss/articles/seoul')
        for row in (original, animal, seoul):
            row['signals_ko'] = [summary]
        selected = integrity._distinct_rendered_event_summaries([original, animal, seoul])
        self.assertEqual(selected, [original])
        self.assertEqual(animal['render_withheld'], 'same_rendered_event_summary')
        self.assertEqual(seoul['render_withheld'], 'same_rendered_event_summary')

    def test_run746_unverified_explosion_sound_stays_yellow(self):
        row = article('"이란 게슘섬서 5차례 폭발음"…호르무즈해협 다시 긴장 - 데일리안',
                      source='데일리안', link='https://news.google.com/rss/articles/run746')
        row['body_verified'] = False
        row['article_text'] = '과거 다른 지역의 미사일 공격을 언급한 배경 문장'
        self.assertEqual(integrity.final_color(row), 'yellow')
        bad = ('🔴 [신규] <b>1. 이란 남부 · 폭발 원인 미확정</b>\n'
               '이란 게슘섬서 5차례 폭발음\n'
               'RSS 보도 · 원인미확정 · 제목 기준·본문 미확인\n'
               '<b>투자 판정</b>')
        self.assertIn('원인 미확정 폭발음을 공격·확전으로 표시', quality._alert_quality_issues(bad))

    def test_alias_pipeline_saves_only_rendered_seen_and_then_suppresses_feed(self):
        fixture, _ = self.alias_fixture()
        pair = fixture['articles'][:2]
        now = dt.datetime.now(watch.KST)
        published = now-dt.timedelta(minutes=20)
        for row in pair:
            row['published'] = format_datetime(published)
        origin = pair[1]
        origin['source_metadata']['published_at_kst'] = published.isoformat()
        origin['source_metadata']['publication_candidates'] = [
            {'field': 'article:published_time', 'at_kst': published.isoformat()}]
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'OUT': '.', 'STATE': 'state.json', 'ALERT': 'alert.txt',
                               'PENDING': 'pending.json', 'AUDIT': 'evidence.json',
                               'SUMMARY': 'summary.md'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            initial = {'seen': ['already-confirmed'], 'updated_at': 'old'}
            watch.STATE.write_text(json.dumps(initial), encoding='utf-8')
            stack.enter_context(patch.object(watch, 'QUERIES', ['fixture']))
            stack.enter_context(patch.object(watch, 'google_news', return_value=(pair, None)))
            stack.enter_context(patch.object(watch, 'score_item', return_value=(90, ['확전'])))
            stack.enter_context(patch.object(watch, 'market_snapshot', return_value=[]))
            stack.enter_context(patch.object(watch, 'translate_ko', side_effect=lambda value: value))
            stack.enter_context(patch.object(integrity.body_parallel, '_safe_enrich'))
            watch.run()
            integrity.runner.verify_alert()
            pending = json.loads(watch.PENDING.read_text(encoding='utf-8'))
            self.assertEqual(pending['ids'], [origin['id']])
            self.assertEqual(json.loads(watch.STATE.read_text()), initial)
            # Offline simulation of the existing post-delivery finalize stage.
            watch.finalize()
            confirmed = json.loads(watch.STATE.read_text(encoding='utf-8'))
            self.assertEqual(confirmed['seen'], ['already-confirmed', origin['id']])
            self.assertEqual(confirmed['source_aliases'], {pair[0]['id']: origin['id']})
            watch.google_news.return_value = ([pair[0]], None)
            watch.run()
            self.assertFalse(watch.ALERT.exists())
            self.assertFalse(watch.PENDING.exists())
            receipt = json.loads(watch.AUDIT.read_text(encoding='utf-8'))
            self.assertFalse(receipt['articles'][0]['rendered'])
            self.assertEqual(receipt['articles'][0]['render_withheld'], 'source_alias_already_seen')
            self.assertEqual(json.loads(watch.STATE.read_text()), confirmed)

    def test_alias_finalization_does_not_learn_an_unrendered_target(self):
        fixture, _ = self.alias_fixture()
        feed, origin, shown = fixture['articles'][:3]
        feed.update(render_withheld='duplicate_source_article', duplicate_of=origin['id'], rendered=False)
        origin['rendered'] = False
        shown['rendered'] = True
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'STATE': 'state.json', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.STATE.write_text('{"seen":["old"]}', encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [shown['id']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps({'articles': [feed, origin, shown]}), encoding='utf-8')
            watch.finalize()
            state = json.loads(watch.STATE.read_text())
            self.assertEqual(state['seen'], ['old', shown['id']])
            self.assertNotIn('source_aliases', state)

    def test_alias_finalization_rejects_mismatch_without_state_write(self):
        fixture, _ = self.alias_fixture()
        feed, origin = fixture['articles'][:2]
        feed.update(render_withheld='duplicate_source_article', duplicate_of=origin['id'], rendered=False)
        origin['published'] = 'Wed, 14 Oct 2026 14:00:00 +0900'
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'STATE': 'state.json', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            before = '{"seen":["old"]}'
            watch.STATE.write_text(before, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [origin['id']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps({'articles': [feed, origin]}), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'source alias lacks matching'):
                watch.finalize()
            self.assertEqual(watch.STATE.read_text(), before)

    def test_alias_history_without_confirmed_seen_target_does_not_suppress(self):
        fixture, now = self.alias_fixture()
        feed, origin = fixture['articles'][:2]
        state = {'seen': [], 'source_aliases': {feed['id']: origin['id']}}
        with patch.object(watch, 'load_state', return_value=state), patch.object(integrity.body_parallel, '_safe_enrich'):
            text = integrity.build_alert([feed], [], now)
        self.assertIn(feed['link'], text)

    def test_bad_alias_history_is_not_silently_reset(self):
        for aliases in ([], {'feed': ''}, {'feed': 'feed'}):
            with self.subTest(aliases=aliases), self.assertRaisesRegex(RuntimeError, 'invalid source alias history'):
                integrity._source_aliases({'source_aliases': aliases})

    def test_maritime_tally_preserves_period_count_and_ship_population(self):
        row = article('호르무즈 피격 선박 2주에 24척, 개전 이후 최대 규모')
        row['description'] = 'FT는 UKMTO와 유럽 안보 당국자 자료를 종합해 지난 11일까지 2주 동안 선박 24척이 공격당했다고 보도했다.'
        row['signals_ko'] = ['UKMTO 기준 호르무즈·오만 인근 유조선의 미확인 발사체 피격이 반복']
        row['tags'] = ['유조선피격', '해상안보', '확전']
        text = integrity.build_alert([row], [], NOW)
        self.assertEqual(integrity.topic_label(row), '호르무즈 · 선박 피격 집계 보도')
        self.assertEqual(integrity.final_color(row), 'red')
        self.assertIn(row['title_original'], text)
        self.assertIn('선박피격집계', row['tags'])
        self.assertNotIn('유조선피격', row['tags'])
        self.assertNotIn('미확인 발사체', text)
        self.assertNotIn('오만 인근', text)
        self.assertNotIn('유조선 피격', text)
        self.assertIn('기사 공표시각과 집계 기간을 구분', text)

    def test_maritime_tally_does_not_promote_denial_forecast_or_question(self):
        for title in ('호르무즈 선박 2주에 24척 피격설 부인',
                      '호르무즈 선박 2주에 24척 피격 가능성 우려',
                      '호르무즈 피격 선박 2주에 24척?',
                      '24 ships were not attacked in Hormuz in two weeks'):
            with self.subTest(title=title):
                self.assertFalse(integrity.maritime_attack_tally(article(title)))
                self.assertIsNone(integrity._primary_topic(article(title)))

    def test_single_new_ship_hit_keeps_existing_incident_classification(self):
        for title in ('호르무즈 유조선 피격…미확인 발사체로 선원 부상',
                      '호르무즈에서 10월 23일 선박 24척 피격',
                      '24 ships hit record profits in two weeks',
                      '24 vessels struck a deal over two weeks'):
            with self.subTest(title=title):
                self.assertFalse(integrity.maritime_attack_tally(article(title)))

    def test_english_tally_keeps_verified_translation_and_does_not_invent_iran(self):
        row = article('24 ships attacked in Hormuz in two weeks', source='Reuters')
        row['title_ko'] = '호르무즈에서 2주 동안 선박 24척 피격'
        self.assertEqual(integrity.topic_label(row), '호르무즈 · 선박 피격 집계 보도')
        text = integrity.build_alert([row], [], NOW)
        self.assertIn(row['title_ko'], text)
        self.assertNotIn('이란·호르무즈', text)

    def test_final_gate_rejects_changed_summary_even_when_topic_and_receipt_match(self):
        row = article('호르무즈 피격 선박 2주에 24척, 개전 이후 최대 규모')
        row['classification_color'] = 'red'
        for summary in ('호르무즈 피격 선박 2주에 42척, 개전 이후 최대 규모',
                        'UKMTO 기준 호르무즈·오만 인근 유조선의 미확인 발사체 피격이 반복'):
            with self.subTest(summary=summary), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                root = Path(folder)
                text = '🔴 [신규] <b>1. 호르무즈 · 선박 피격 집계 보도</b>\n' + summary + '\n<a href="' + row['link'] + '">원문</a>'
                receipt = evidence.alert_receipt([row], [], NOW, text)
                for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                    stack.enter_context(patch.object(watch, attr, root/name))
                watch.ALERT.write_text(text, encoding='utf-8')
                watch.PENDING.write_text(json.dumps({'ids': [row['id']]}), encoding='utf-8')
                watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                stack.enter_context(patch.object(integrity, '_verify'))
                with self.assertRaisesRegex(RuntimeError, 'rendered headline differs'):
                    integrity.verify_alert()

    def test_retaliation_statement_ignores_background_attack_and_iran_actor(self):
        row = article('美 트럼프, 중간선거 다음 후티 반군에 보복 시사 "잊지 않을 것"')
        row['description'] = '발언은 선거 이후의 대응 가능성을 설명한다. 배경에는 과거 미국 폭격과 후티의 사우디 공격, 이란 관련 주장이 있다.'
        row['signals_ko'] = ['사우디리야드후티미사일요격확인']
        self.assertEqual(integrity.non_military_kind(row), 'military_statement')
        self.assertEqual(integrity.final_color(row), 'yellow')
        self.assertEqual(integrity.topic_label(row), '미국·후티 · 군사 대응·보복 발언')
        text = integrity.build_alert([row], [], NOW)
        self.assertIn('🟡 [', text)
        self.assertNotIn('🔴', text)
        self.assertNotIn('이란·호르무즈', text)
        self.assertIn('보복 시사', text)

    def test_attack_resumption_disagreement_is_not_resumed_airstrikes(self):
        title = '네타냐후 "이란 바로 공격", 트럼프 "선거 전엔 안 돼"…이란 공습 재개 놓고 이견 - JTBC'
        row = article(title, source='JTBC', link='https://news.google.com/rss/articles/disagreement')
        row['description'] = '미국과 이스라엘이 공습 재개를 논의한다. 배경에는 과거 공습과 호르무즈 피격 보도가 있다.'
        row['signals_ko'] = ['이란호르무즈공격']
        self.assertEqual(integrity.non_military_kind(row), 'military_discussion')
        self.assertEqual(integrity.topic_label(row), '미국·이스라엘·이란 · 공습 재개 논의·이견')
        self.assertEqual(integrity.final_color(row), 'yellow')
        text = integrity.build_alert([row], [], NOW)
        self.assertIn('🟡 [', text)
        self.assertNotIn('🔴', text)
        self.assertNotIn('이란·호르무즈', text)
        self.assertIn('선거 전엔 안 돼', text)
        self.assertIn('실제 작전·운영 변화', text)

    def test_resumption_discussion_ignores_past_attack_body(self):
        row = article('네타냐후, 트럼프와 이란 공습 재개 논의…양국 선거 앞두고 고심', source='뉴시스')
        row['article_text'] = '배경에는 과거 미사일 공격과 공습 재개 및 후티 보복 공격이 언급된다.'
        self.assertEqual(integrity.non_military_kind(row), 'military_discussion')
        self.assertEqual(integrity.final_color(row), 'yellow')

    def test_actual_resumed_attack_in_separate_clause_is_preserved(self):
        row = article('이란 공습 재개…미국과 추가 공격 논의')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'red')

    def test_english_discussion_keeps_three_headline_actors(self):
        row = article('Trump and Netanyahu discuss resuming airstrikes on Iran', source='Reuters')
        row['description'] = 'The background mentions earlier airstrikes and missile attacks.'
        self.assertEqual(integrity.non_military_kind(row), 'military_discussion')
        self.assertEqual(integrity.topic_label(row), '미국·이스라엘·이란 · 공습 재개 논의·이견')
        self.assertEqual(integrity.final_color(row), 'yellow')

    def test_missile_defense_question_is_an_analysis_not_a_new_attack(self):
        row = article('사우디아라비아가 수십억 달러를 들여 구축한 "방패"가 왜 여전히 후티 반군의 미사일 공격을 막지 못하는 걸까요? - Vietnam.vn', source='Vietnam.vn')
        row['body_verified'] = False
        self.assertEqual(integrity.non_military_kind(row), 'military_analysis')
        self.assertEqual(integrity.topic_label(row), '사우디·후티 · 군사·안보 해설')
        text = integrity.build_alert([row], [], NOW)
        self.assertIn('🟡 [', text)
        self.assertNotIn('🔴', text)
        self.assertIn('새로운 군사작전 개시는 별도 확인 필요', text)

    def test_explicit_new_attack_wins_over_following_analysis_question(self):
        row = article('후티, 공습 개시…사우디 방공망은 왜 뚫렸나?')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'red')

    def test_discussion_analysis_and_attack_pass_the_full_render_and_integrity_path(self):
        now = dt.datetime.now(watch.KST)
        rows = [article('네타냐후, 트럼프와 이란 공습 재개 놓고 이견', link='https://www.fnnews.com/news/discussion'),
                article('사우디 방공망이 왜 후티 미사일 공격을 막지 못했나?', link='https://www.fnnews.com/news/analysis'),
                article('후티, 사우디 아람코 본사 미사일 공격…화재', link='https://www.fnnews.com/news/attack')]
        for n, row in enumerate(rows):
            row['id'] = f'fixture-{n}'
            row['published'] = format_datetime(now - dt.timedelta(minutes=20))
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            stack.enter_context(patch.object(watch, 'OUT', root))
            for attr, name in {'STATE': 'state.json', 'ALERT': 'alert.txt', 'PENDING': 'pending.json',
                               'AUDIT': 'evidence.json', 'SUMMARY': 'summary.md'}.items():
                stack.enter_context(patch.object(watch, attr, root/name))
            watch.STATE.write_text('{"seen":["already-confirmed"]}', encoding='utf-8')
            stack.enter_context(patch.object(watch, 'QUERIES', ['fixture']))
            stack.enter_context(patch.object(watch, 'google_news', return_value=(rows, None)))
            stack.enter_context(patch.object(watch, 'score_item', return_value=(90, ['확전'])))
            stack.enter_context(patch.object(watch, 'market_snapshot', return_value=[]))
            stack.enter_context(patch.object(watch, 'translate_ko', side_effect=lambda value: value))
            watch.run()
            integrity.runner.verify_alert()
            receipt = json.loads(watch.AUDIT.read_text(encoding='utf-8'))
            self.assertEqual({row['title_original']: row['classification_color'] for row in receipt['articles']},
                             {row['title_original']: color for row, color in zip(rows, ('yellow', 'yellow', 'red'))})
            pending = json.loads(watch.PENDING.read_text())['ids']
            self.assertEqual(len(pending), 3)
            self.assertEqual(set(pending), {row['id'] for row in receipt['articles'] if row['rendered']})
            self.assertEqual(json.loads(watch.STATE.read_text())['seen'], ['already-confirmed'])

    def test_final_gate_rechecks_discussion_and_analysis_not_saved_red_color(self):
        for title in ('네타냐후, 트럼프와 이란 공습 재개 놓고 이견',
                      '사우디 방공망이 왜 후티 미사일 공격을 막지 못했나?'):
            with self.subTest(title=title), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                row = article(title)
                row['classification_color'] = 'red'
                topic = integrity.topic_label(row)
                text = '🔴 [신규] <b>1. ' + topic + '</b>\n' + title + '\n<a href="' + row['link'] + '">원문</a>'
                receipt = evidence.alert_receipt([row], [], NOW, text)
                root = Path(folder)
                for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                    stack.enter_context(patch.object(watch, attr, root/name))
                watch.ALERT.write_text(text, encoding='utf-8')
                watch.PENDING.write_text(json.dumps({'ids': [row['id']]}), encoding='utf-8')
                watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
                stack.enter_context(patch.object(integrity, '_verify'))
                with self.assertRaisesRegex(RuntimeError, 'statement presented'):
                    integrity.verify_alert()

    def test_aramco_headquarters_headline_overrides_unrelated_interception_cache(self):
        row = article('후티 반군, 사우디 아람코 본사 공격 정황…국제유가 긴장')
        row['description'] = '본사 공격 보도에 관한 기사이며 피해 범위는 확인되지 않았다. 배경에 리야드 미사일 요격 소식이 언급된다.'
        row['signals_ko'] = ['사우디리야드후티미사일요격확인']
        self.assertEqual(integrity.topic_label(row), '사우디·후티 · 아람코 본사 공격 보도')
        text = integrity.build_alert([row], [], NOW)
        self.assertIn('아람코 본사 공격 보도', text)
        self.assertNotIn('리야드 미사일 요격', text)
        self.assertIn('공격 정황', text)

    def test_support_statement_is_not_a_fresh_energy_ceasefire_announcement(self):
        row = article('美 트럼프, 우크라 정보 지원 유지 "러시아도 종전 원해"')
        row['description'] = '새 발언은 정보 공유 중단 의혹의 부인이다. 배경에는 앞선 에너지 휴전 주장과 그 이후 러시아의 공격이 있다.'
        row['signals_ko'] = ['우크라러에너지휴전발표양측검증대기']
        self.assertEqual(integrity.non_military_kind(row), 'support_statement')
        self.assertEqual(integrity.final_color(row), 'yellow')
        text = integrity.build_alert([row], [], NOW)
        self.assertIn('정보 지원·종전 의향 발언', text)
        self.assertNotIn('에너지 휴전 발표', text)
        self.assertNotIn('🔴', text)

    def test_explicit_current_attack_wins_over_warning_in_same_headline(self):
        row = article('후티, 사우디 미사일 공격 개시…미국 보복 경고')
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'red')

    def test_aramco_attack_denial_or_sanctions_do_not_gain_attack_report_topic(self):
        for title in ('사우디, 아람코 본사 공격 부인', 'EU, 아람코 시설 공격 관련 업체 제재'):
            with self.subTest(title=title):
                self.assertIsNone(integrity._primary_topic(article(title)))

    def test_aramco_aggressive_investment_is_not_a_military_attack(self):
        row = article('아람코, 공격적 투자 확대…원유 사업 경쟁력 강화')
        self.assertIsNone(integrity._primary_topic(row))

    def test_aramco_topic_does_not_invent_an_unstated_country_or_facility(self):
        row = article('Aramco attacked, damage not yet assessed', source='Reuters')
        self.assertEqual(integrity._primary_topic(row), '아람코 · 아람코 공격 보도')

    def test_aramco_attack_negation_stays_attached_to_attack_predicate(self):
        for title in ('Aramco headquarters was not attacked', 'Saudi denies Aramco HQ was attacked',
                      '사우디, 아람코 본사 공격 보도를 부인'):
            with self.subTest(title=title):
                self.assertIsNone(integrity._primary_topic(article(title)))

    def test_english_threat_headline_remains_a_statement_with_past_attacks(self):
        for actor in ('Trump', 'U.S.', 'US'):
            with self.subTest(actor=actor):
                row = article(actor + ' threatens retaliation against Houthis after election', source='Reuters')
                row['description'] = 'Background mentions earlier airstrikes and ongoing attacks in Saudi Arabia.'
                self.assertEqual(integrity.non_military_kind(row), 'military_statement')
                self.assertEqual(integrity.final_color(row), 'yellow')
                self.assertEqual(integrity.topic_label(row), '미국·후티 · 군사 대응·보복 발언')

    def test_final_gate_rechecks_headline_topic_and_statement_color(self):
        inputs = [
            (article('후티 반군, 사우디 아람코 본사 공격 정황…국제유가 긴장'),
             '사우디·후티 · 리야드 미사일 요격', 'red', 'headline event'),
            (article('美 트럼프, 중간선거 다음 후티 반군에 보복 시사 "잊지 않을 것"'),
             '미국·후티 · 군사 대응·보복 발언', 'red', 'statement presented'),
        ]
        for row, topic, color, reason in inputs:
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                root = Path(folder)
                row['classification_color'] = color
                row['non_military_kind'] = None
                marker = '🔴' if color == 'red' else '🟡'
                text = marker + ' [신규] <b>1. ' + topic + '</b>\n<a href="' + row['link'] + '">원문</a>'
                receipt = evidence.alert_receipt([row], [], NOW, text)
                for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                    stack.enter_context(patch.object(watch, attr, root/name))
                watch.ALERT.write_text(text, encoding='utf-8')
                watch.PENDING.write_text(json.dumps({'ids':[row['id']]}), encoding='utf-8')
                watch.AUDIT.write_text(json.dumps(receipt,ensure_ascii=False), encoding='utf-8')
                stack.enter_context(patch.object(integrity,'_verify'))
                with self.assertRaisesRegex(RuntimeError, reason):
                    integrity.verify_alert()

    def test_weapon_nouns_in_sanctions_are_not_an_attack(self):
        row = article("EU, 러시아 무기망 겨냥 1569개 '역대 최대' 제재…北 미사일 기술자 등 7곳도 추가")
        row['description'] = '우크라이나 전쟁 관련 미사일·드론 핵심 부품 공급업체 826곳과 경영진 743명을 제재했다.'
        _, tags = integrity.score_item(row, NOW)
        self.assertNotIn('확전', tags)
        self.assertIn('제재·압박', tags)
        self.assertEqual(integrity.final_color(row), 'yellow')
        rendered = integrity.build_alert([row], [], NOW)
        self.assertNotIn('🔴', rendered)
        self.assertIn('제재·압박', rendered)
        self.assertIn('새로운 군사작전 개시는 확인되지 않음', rendered)

    def test_condemnation_and_reported_request_are_not_new_airstrikes(self):
        row = article('Israel condemns deadly Houthi attack on Saudi airport amid reports US wants Israel to strike in Yemen',
                      source='All Israel News', link='https://allisraelnews.com/example')
        self.assertEqual(integrity.non_military_kind(row), 'reaction')
        self.assertEqual(integrity.final_color(row), 'yellow')

    def test_explicit_new_military_action_is_preserved(self):
        for title in ('Russia launches strikes after EU sanctions',
                      'Israel condemns Houthi attack and launches airstrikes in Yemen',
                      '사우디, 공항 피격 규탄 후 보복 공습 개시'):
            with self.subTest(title=title):
                self.assertIsNone(integrity.non_military_kind(article(title)))

    def test_sanctions_background_cannot_turn_negotiations_into_actual_attacks(self):
        sanctions = article('EU sanctions Russian missile and drone suppliers')
        sanctions['description'] = 'Russia has conducted missile attacks on civilian infrastructure.'
        negotiation = article('이란, 미국 종전 제안 불충분…협상 조건 이견', source='토큰포스트')
        rendered = integrity.verdict([sanctions, negotiation])
        self.assertNotIn('실제 공격·', rendered)
        self.assertNotIn('신규 변화의 중심은 실제 공격', rendered)

    def test_refinery_denial_and_opponent_attacks_keep_speaker_and_negation(self):
        row = article('젤렌스키 "러 정유시설 이틀간 공격 안 했다…러는 계속 공격" - 뉴스1',
                      source='뉴스1', link='https://news.google.com/rss/articles/fixture')
        self.assertFalse(integrity.future_refinery_policy(row))
        _, tags = integrity.score_item(row, NOW)
        self.assertNotIn('공격확대예고', tags)
        row['tags'] = tags
        self.assertEqual(integrity.non_military_kind(row), 'mixed_restraint')
        text = integrity.build_alert([row], [], NOW)
        self.assertIn('공격 안 했다', text)
        self.assertIn('러는 계속 공격', text)
        self.assertNotIn('공격 확대 방침', text)
        self.assertNotIn('🔴', text)
        self.assertNotIn('🟢', text)
        self.assertIn('휴전 합의·실제 이행이 확인되지는 않음', text)

    def test_explicit_future_refinery_warning_is_yellow_after_final_render(self):
        row = article('젤렌스키, 러시아 정유시설 공격을 강화하고 계속 타격할 것')
        row['description'] = '우크라이나가 러시아의 새 공습 교리에 대응해 정유시설 공격을 강화할 방침이다.'
        self.assertTrue(integrity.future_refinery_policy(row))
        text = integrity.build_alert([row], [], NOW)
        self.assertNotIn('🔴 [', text)
        self.assertIn('🟡 [', text)

    def test_opponent_denial_is_not_reassigned_to_ukraine(self):
        row = article('러시아 "정유시설 공격 안 했다"…우크라이나는 공습 계속')
        self.assertFalse(integrity.refinery_attack_denial(row))

    def test_restraint_and_opponent_attack_clauses_never_become_confirmed_peace(self):
        titles = ('젤렌스키 "트럼프 휴전 언급에 공격 자제했지만 러는 계속" - 연합뉴스',
                  '젤렌스키 "트럼프 에너지 휴전 언급에도 러 공격 계속" - 연합뉴스TV',
                  'Zelensky halted attacks after Trump truce but Russia continues strikes')
        for title in titles:
            with self.subTest(title=title):
                row = article(title, source='연합뉴스')
                self.assertTrue(integrity.mixed_restraint_attack(row))
                self.assertEqual(integrity.final_color(row), 'yellow')
                _, row['tags'] = integrity.score_item(row, NOW)
                text = integrity.build_alert([row], [], NOW)
                self.assertNotIn('🟢', text)
                self.assertIn('양측 휴전 이행 미확인', text)
                metadata_line = next(line for line in text.splitlines() if '<a href=' in line)
                self.assertEqual(metadata_line.count(integrity.KIND_LABELS['mixed_restraint']), 1)

    def test_bilateral_agreement_and_implementation_without_attack_continuation_remains_green(self):
        row = article('러시아·우크라이나, 정식 휴전 합의…양측 공격 중단 이행 확인', source='Reuters')
        self.assertFalse(integrity.mixed_restraint_attack(row))
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'green')

    def test_opponent_ellipsis_negation_keeps_unilateral_restraint_unconfirmed(self):
        titles = (
            '젤렌스키 "트럼프 휴전 언급에 공격 자제했지만 러는 아냐" - MBC 뉴스',
            '젤렌스키 "공격 자제했지만 러시아는 아니다"',
            '우크라이나, 공격 중단했으나 러시아는 그렇지 않아',
            '이란, 공격 자제했지만 이스라엘은 아님',
            "Zelensky halted attacks after Trump truce but Russia didn't",
            'Ukraine stopped energy strikes while Russia did not',
            'Ukraine paused attacks, but Moscow has not',
        )
        for title in titles:
            with self.subTest(title=title):
                row = article(title, source='MBC 뉴스')
                self.assertTrue(integrity.mixed_restraint_attack(row))
                _, row['tags'] = integrity.score_item(row, NOW)
                text = integrity.build_alert([row], [], NOW)
                self.assertEqual(integrity.final_color(row), 'yellow')
                self.assertNotIn('🟢', text)
                self.assertIn('🟡 [', text)
                self.assertIn('양측 휴전 이행 미확인', text)
                metadata = next(line for line in text.splitlines() if '<a href=' in line)
                self.assertEqual(metadata.count(integrity.KIND_LABELS['mixed_restraint']), 1)

    def test_unrelated_negation_does_not_erase_confirmed_bilateral_ceasefire(self):
        row = article('러시아·우크라이나, 정식 휴전 합의…양측 공격 중단 이행 확인, 재건 완료는 아냐',
                      source='Reuters')
        self.assertFalse(integrity.mixed_restraint_attack(row))
        self.assertIsNone(integrity.non_military_kind(row))
        self.assertEqual(integrity.final_color(row), 'green')

    def test_attack_object_is_not_mistaken_for_the_opponent_actor(self):
        row = article('우크라이나, 공격 자제했지만 테러는 아냐')
        self.assertFalse(integrity.mixed_restraint_attack(row))

    def test_final_gate_rechecks_headline_even_when_saved_kind_and_color_are_wrong(self):
        row = article('젤렌스키 "트럼프 휴전 언급에 공격 자제했지만 러는 아냐" - MBC 뉴스',
                      source='MBC 뉴스')
        row['classification_color'] = 'green'
        row['non_military_kind'] = None
        text = '🟢 [신규] <b>1. 우크라이나·러시아</b>\n<a href="' + row['link'] + '">원문</a>'
        receipt = evidence.alert_receipt([row], [], NOW, text)
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            for attr, name in {'ALERT': 'alert.txt', 'PENDING': 'pending.json', 'AUDIT': 'evidence.json'}.items():
                stack.enter_context(patch.object(watch, attr, root / name))
            watch.ALERT.write_text(text, encoding='utf-8')
            watch.PENDING.write_text(json.dumps({'ids': [row['id']]}), encoding='utf-8')
            watch.AUDIT.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
            stack.enter_context(patch.object(integrity, '_verify'))
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE.*unilateral restraint'):
                integrity.verify_alert()

    def test_real_attack_and_sanctions_keep_separate_colors(self):
        attack = article('후티, 사우디 공항에 미사일 공격…여행객 부상', source='MBC 뉴스', link='https://imnews.imbc.com/example')
        attack['id'] = 'attack'
        sanctions = article('EU, 러시아 군수 공급업체 제재 확대')
        text = integrity.build_alert([attack, sanctions], [], NOW)
        self.assertRegex(text, r'🔴 \[(?:신규|속보|후속)\].*1\.')
        self.assertRegex(text, r'🟡 \[(?:신규|속보|후속)\].*2\.')

    def test_mbc_visible_and_machine_publication_conflict_is_visible(self):
        row = article("탑승 줄 섰는데 '섬광'‥사우디 공항 또 피격 - MBC 뉴스", source='MBC 뉴스',
                      link='https://imnews.imbc.com/example')
        page = '''<meta property="og:title" content="탑승 줄 섰는데 '섬광'‥사우디 공항 또 피격">
                  <meta property="article:published_time" content="2026-10-13T00:10:00+09:00">
                  <div>입력 2026-10-13 00:15 | 수정 2026-10-13 01:39</div>'''
        self.assertTrue(evidence.attach_article(row, row['link'], page, 'fixture article body'))
        self.assertEqual(row['source_metadata']['publication_status'], 'conflict')
        text = integrity.build_alert([row], [], NOW)
        self.assertIn('보도시각 불일치', text)
        self.assertIn('00:15', text)
        self.assertIn('00:10', text)

    def test_exact_publisher_and_title_are_required_for_body_verification(self):
        row = article('EU, 러시아 군수 공급업체 제재 확대')
        good = '<meta property="og:title" content="EU, 러시아 군수 공급업체 제재 확대">'
        self.assertFalse(evidence.attach_article(row, 'https://other-news.example/article', good, 'body'))
        wrong = '<meta property="og:title" content="사우디 공항 신규 공격 여행객 사망">'
        self.assertFalse(evidence.attach_article(row, row['link'], wrong, 'body'))
        self.assertFalse(row.get('body_verified', False))
        dashed = article('Iran talks - agreement signed by both sides')
        self.assertFalse(evidence.title_matches(dashed, 'Iran talks - agreement rejected by either side'))
        actors = article('Russia attacks Ukraine', source='Reuters')
        self.assertFalse(evidence.title_matches(actors, 'Ukraine attacks Russia'))
        denial = article('이란, 공격 안 한다', source='Reuters')
        self.assertFalse(evidence.title_matches(denial, '이란, 공격 한다'))
        self.assertTrue(evidence.title_matches(actors, 'Russia attacks Ukraine | Reuters'))

    def test_old_origin_date_cannot_be_refreshed_by_recent_rss(self):
        row = article('EU, 러시아 군수 공급업체 제재 확대')
        page = '''<meta property="og:title" content="EU, 러시아 군수 공급업체 제재 확대">
                  <meta property="article:published_time" content="2026-10-10T00:20:00+09:00">'''
        evidence.attach_article(row, row['link'], page, 'fixture body')
        self.assertEqual(integrity.build_alert([row], [], NOW), '')
        self.assertEqual(row['render_withheld'], 'origin_publication_stale_or_future')

    def test_receipt_identifies_rendered_rows_without_marking_deferred_seen(self):
        shown, deferred = article('first'), article('second', link='https://www.fnnews.com/news/second')
        shown['id'], deferred['id'] = 'shown', 'deferred'
        text = '<a href="https://www.fnnews.com/news/example">원문</a>'
        with patch.dict('os.environ', {'WAR_WATCH_CODE_SHA': 'actual-checkout', 'GITHUB_SHA': 'event-sha'}):
            receipt = evidence.alert_receipt([shown, deferred], [], NOW, text)
        self.assertEqual(receipt['code_sha'], 'actual-checkout')
        self.assertEqual([x['id'] for x in receipt['articles'] if x['rendered']], ['shown'])
        self.assertFalse(receipt['articles'][0]['body_verified'])
        shown['source_metadata'] = {'publication_status': 'unavailable'}
        receipt = evidence.alert_receipt([shown], [], NOW, text)
        self.assertEqual(receipt['articles'][0]['publication_basis'], 'discovery_feed')

    def test_run_and_final_gate_only_mark_rendered_article_seen(self):
        now = dt.datetime.now(watch.KST)
        stale = article('EU, 러시아 군수 공급업체 제재 확대', link='https://www.fnnews.com/news/stale')
        shown = article('후티, 사우디 공항에 미사일 공격…여행객 부상',
                        source='MBC 뉴스', link='https://imnews.imbc.com/replay/current')
        for row in (stale, shown):
            row['published'] = format_datetime(now - dt.timedelta(minutes=20))
        stale['source_metadata'] = {'publication_candidates': [
            {'field': 'article:published_time', 'at_kst': (now - dt.timedelta(days=1)).isoformat()}]}
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            root = Path(folder)
            stack.enter_context(patch.object(watch, 'OUT', root))
            for attr, name in {'STATE': 'state.json', 'ALERT': 'alert.txt', 'PENDING': 'pending.json',
                               'AUDIT': 'evidence.json', 'SUMMARY': 'summary.md'}.items():
                stack.enter_context(patch.object(watch, attr, root / name))
            watch.STATE.write_text('{"seen":["already-confirmed"]}', encoding='utf-8')
            stack.enter_context(patch.object(watch, 'QUERIES', ['fixture']))
            stack.enter_context(patch.object(watch, 'google_news', return_value=([stale, shown], None)))
            stack.enter_context(patch.object(watch, 'score_item', return_value=(90, ['확전'])))
            stack.enter_context(patch.object(watch, 'market_snapshot', return_value=[]))
            stack.enter_context(patch.object(watch, 'translate_ko', side_effect=lambda value: value))
            watch.run()
            integrity.runner.verify_alert()
            pending = json.loads(watch.PENDING.read_text(encoding='utf-8'))
            receipt = json.loads(watch.AUDIT.read_text(encoding='utf-8'))
            self.assertEqual(pending['ids'], [shown['id']])
            self.assertEqual([row['id'] for row in receipt['articles'] if row['rendered']], [shown['id']])
            self.assertNotIn(stale['id'], pending['ids'])
            self.assertEqual(json.loads(watch.STATE.read_text())['seen'], ['already-confirmed'])
            watch.PENDING.write_text(json.dumps({'ids': [stale['id']]}), encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'WAR_INTEGRITY_GATE.*pending'):
                integrity.runner.verify_alert()

    def test_stooq_price_never_uses_yahoo_previous_close(self):
        now = dt.datetime.now(watch.KST)
        yahoo = {'price': 100.0, 'prev': 98.0, 'pct': (100 / 98 - 1) * 100,
                 'asof': now - dt.timedelta(minutes=2), 'source': 'Yahoo Finance 1분봉'}
        stooq = {'price': 100.1, 'asof': now - dt.timedelta(minutes=1), 'source': 'Stooq'}
        with patch.object(market, '_yahoo_quote', return_value=yahoo), patch.object(market, '_stooq_quote', return_value=stooq):
            rows = market.precise_market_snapshot()
        self.assertTrue(rows)
        self.assertTrue(all(row['price'] == 100.0 for row in rows))
        self.assertTrue(all(row['previous_close'] == 98.0 for row in rows))
        self.assertTrue(all(not row['verified'] for row in rows))

    def test_invalid_state_never_resets_seen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'state.json'
            path.write_text('{broken', encoding='utf-8')
            with patch.object(watch, 'STATE', path), self.assertRaisesRegex(RuntimeError, 'unreadable'):
                watch.load_state()
            self.assertEqual(path.read_text(encoding='utf-8'), '{broken')

    def test_invalid_price_or_previous_close_never_reaches_report(self):
        for px, previous in [(0, 98), (100, 0), (-1, 98), (float('nan'), 98), (100, float('inf'))]:
            fixture = {'chart': {'result': [{'meta': {'symbol': 'NQ=F', 'previousClose': previous},
                'timestamp': [int(NOW.timestamp())], 'indicators': {'quote': [{'close': [px]}]}}]}}
            with self.subTest(price=px, previous=previous), patch.object(watch, 'req', return_value=json.dumps(fixture).encode()):
                self.assertIsNone(market._yahoo_quote('NQ=F'))

    def test_provider_comparison_closes_must_agree(self):
        meta = {'symbol': 'DX-Y.NYB', 'previousClose': 102.21, 'chartPreviousClose': 102.589,
                'exchangeTimezoneName': 'America/New_York', 'instrumentType': 'INDEX'}
        fixture = {'chart': {'result': [{'meta': meta, 'timestamp': [int(NOW.timestamp())],
                   'indicators': {'quote': [{'close': [102.263]}]}}]}}
        with patch.object(watch, 'req', return_value=json.dumps(fixture).encode()):
            self.assertIsNone(market._yahoo_quote('DX-Y.NYB'))
        diagnostic = market.QUOTE_DIAGNOSTICS['DX-Y.NYB']
        self.assertEqual(diagnostic['reason'], '제공처 비교종가 필드 불일치')
        self.assertEqual(diagnostic['quote_metadata']['previousClose'], 102.21)
        self.assertEqual(diagnostic['quote_metadata']['chartPreviousClose'], 102.589)

    def test_matching_close_fields_keep_exact_field_and_date_limit(self):
        for fields, expected in [({'previousClose': 98, 'chartPreviousClose': 98}, 'chartPreviousClose'),
                                 ({'previousClose': 98}, 'previousClose')]:
            fixture = {'chart': {'result': [{'meta': {'symbol': 'NQ=F', **fields},
                'timestamp': [int(NOW.timestamp())], 'indicators': {'quote': [{'close': [100]}]}}]}}
            with self.subTest(fields=fields), patch.object(watch, 'req', return_value=json.dumps(fixture).encode()):
                quote = market._yahoo_quote('NQ=F')
            self.assertEqual(quote['previous_close_field'], expected)
            self.assertFalse(quote['previous_close_date_verified'])
            self.assertAlmostEqual(quote['pct'], (100 / 98 - 1) * 100)

    def test_wrong_instrument_is_withheld_even_when_numbers_are_valid(self):
        fixture = {'chart': {'result': [{'meta': {'symbol': 'OTHER', 'previousClose': 98},
            'timestamp': [int(NOW.timestamp())], 'indicators': {'quote': [{'close': [100]}]}}]}}
        with patch.object(watch, 'req', return_value=json.dumps(fixture).encode()):
            self.assertIsNone(market._yahoo_quote('NQ=F'))
        self.assertEqual(market.QUOTE_DIAGNOSTICS['NQ=F']['reason'], '제공처 종목 코드 불일치')

    def test_missing_market_reason_is_visible_and_saved(self):
        statuses = {'DX-Y.NYB': {'name': '달러지수', 'status': 'withheld', 'reason': '제공처 비교종가 필드 불일치'}}
        row = article('EU, 러시아 군수 공급업체 제재 확대')
        with patch.object(watch, 'market_source_status', statuses, create=True):
            text = integrity.build_alert([row], [], NOW)
        self.assertIn('달러지수 (제공처 비교종가 필드 불일치)', text)
        receipt = evidence.alert_receipt([row], [], NOW, text, statuses)
        self.assertEqual(receipt['market_source_status'], statuses)

    def test_future_market_timestamp_is_withheld(self):
        quote = {'price': 100, 'prev': 98, 'pct': 2.0,
                 'asof': dt.datetime.now(watch.KST) + dt.timedelta(hours=1), 'source': 'fixture'}
        with patch.object(market, '_yahoo_quote', return_value=quote), patch.object(market, '_stooq_quote', return_value=None):
            self.assertEqual(market.precise_market_snapshot(), [])

    def test_malformed_rss_is_retried_once_at_the_same_url(self):
        response_bad = Mock()
        response_bad.__enter__ = Mock(return_value=response_bad)
        response_bad.__exit__ = Mock(return_value=False)
        response_bad.read.return_value = b'<html>temporary response</html>'
        response_ok = Mock()
        response_ok.__enter__ = Mock(return_value=response_ok)
        response_ok.__exit__ = Mock(return_value=False)
        response_ok.read.return_value = b'<rss><channel/></rss>'
        opener = Mock()
        opener.open.side_effect = [response_bad, response_ok]
        url = 'https://www.bing.com/news/search?format=rss&q=fixture'
        with patch.object(watch.urllib.request, 'build_opener', return_value=opener), patch.object(watch.time, 'sleep'):
            result = watch.req(url)
        self.assertEqual(result, b'<rss><channel/></rss>')
        self.assertEqual(opener.open.call_count, 2)
        self.assertTrue(all(call.args[0].full_url == url for call in opener.open.call_args_list))

    def test_malformed_json_and_missing_channel_are_not_zero_news(self):
        for url, body in [('https://api.gdeltproject.org/api/v2/doc/doc?format=json', b'not json'),
                          ('https://api.gdeltproject.org/api/v2/doc/doc?format=json', b'[]'),
                          ('https://www.bing.com/news/search?format=rss', b'<rss/>')]:
            with self.subTest(url=url), self.assertRaises(watch.SourcePayloadError):
                watch._validate_source_payload(url, body)



class IranRestraintHeadlineTests(unittest.TestCase):
    def test_korean_trump_no_rush_is_not_an_attack(self):
        row = article("트럼프 대통령, 이란 공습 서두르지 않겠다고 단언")
        self.assertEqual(integrity.non_military_kind(row), 'military_position')
        self.assertEqual(integrity.final_color(row), 'yellow')

    def test_korean_midterm_restraint_with_hormuz_condition(self):
        row = article("중간선거 후 공습 부인한 트럼프…호르무즈 재개방 조건 내건 이란")
        self.assertEqual(integrity.non_military_kind(row), 'military_position')
        self.assertEqual(integrity.final_color(row), 'yellow')

    def test_actual_separate_attack_is_not_suppressed(self):
        row = article("트럼프, 이란 공습 서두르지 않겠다 밝혔지만 동시에 미군이 이란 시설 공격을 감행")
        self.assertFalse(integrity._iran_attack_restraint_statement(row))


class IranCampaignCommentRegressions(unittest.TestCase):
    def test_campaign_justification_is_not_new_attack(self):
        title = "트럼프, 중간선거 전날 밤까지 이란 전쟁 정당성 강조"
        row = article(title)
        self.assertTrue(integrity._iran_war_justification_campaign_comment(row))
        self.assertEqual(integrity.score_item(row, NOW), (0, []))

    def test_separate_completed_attack_is_not_suppressed(self):
        title = "트럼프 중간선거 전야 이란 전쟁 정당성 강조, 한편 미군이 이란 시설 공습을 감행"
        row = article(title)
        self.assertFalse(integrity._iran_war_justification_campaign_comment(row))

class ElectionSpeculativeWarOpinionRegressions(unittest.TestCase):
    def test_third_party_nuclear_fear_not_new_military_event(self):
        row = article('김태형 “트럼프, 중간선거 패배하면 이란 핵공격까지 우려”')
        self.assertTrue(integrity._speculative_election_nuclear_opinion(row))
        self.assertEqual(integrity.score_item(row, NOW), (0, []))

    def test_report_of_actual_action_not_suppressed(self):
        row = article('미군, 이란 시설 실제 공격을 감행')
        self.assertFalse(integrity._speculative_election_nuclear_opinion(row))


class PublisherActorLabelRegressions(unittest.TestCase):
    def test_iran_us_negotiation_halt_does_not_name_china_or_hormuz(self):
        row = article('이란 "중간선거 후 협상 중단…美, 종전 아니면 지옥불 택해야" - 뉴시스', source='뉴시스')
        row['body_verified'] = True
        row['article_text'] = '이란과 미국의 종전 조건을 둘러싼 협상 중단 발언'
        self.assertEqual(integrity.topic_label(row), '미국·이란 · 협상 중단 발언')

    def test_legacy_generic_china_label_uses_named_headline_actors(self):
        row = article('이란, 미국과 종전 조건 논의')
        with patch.object(integrity, '_topic', return_value='이란·중국 · 중동 외교'):
            self.assertEqual(integrity.topic_label(row), '미국·이란 · 외교 보도')


if __name__ == '__main__':
    unittest.main()
