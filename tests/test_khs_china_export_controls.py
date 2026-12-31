import datetime as dt
import json
import os
from pathlib import Path
import tempfile
import sys
import types
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from scripts import khs_china_robot_export_control as china
from scripts import khs_china_supply_impact as supply
from scripts import khs_policy_watch as policy
from scripts import khs_trusted_policy_news_watch as trusted
from scripts import khs_telegram_delivery_guard as delivery_guard
from scripts import khs_policy_seen_finalize as finalize
from scripts import khs_policy_runtime_patch as runtime_patch
from scripts import khs_policy_alert_router as router
from scripts.khs_policy_telegram_formatter import format_policy_message, prepare_telegram_html, prepare_telegram_messages, validate_final_policy_message


NOW = dt.datetime(2026, 12, 1, 7, 0, tzinfo=ZoneInfo("Asia/Seoul"))
ARTICLE = " ".join((
    "商务部 海关总署公告2026年第63号 腿式机器人 出口管制",
    "2B905.a.1 具有以下任一特性的足式机器人 额定负载下设备总重（含电池）大于等于80 kg，"
    "或设备总重（不含电池）大于等于65 kg 温度大于等于55℃或小于等于-30℃ 具备电台或卫星通讯能力 "
    "最大运动速度大于等于20 km/h 最大续航距离大于等于15 km 最大跳跃长度大于等于60 cm 最大攀越高度大于等于30 cm",
    "2B905.a.2 具有以下任一特性的轮足机器人 额定负载下设备总重（含电池）大于等于80 kg，"
    "或设备总重（不含电池）大于等于65 kg 温度大于等于55℃或小于等于-30℃ 具备电台或卫星通讯能力 "
    "最大运动速度大于等于25 km/h 最大续航距离大于等于25 km 最大跳跃长度大于等于100 cm 最大攀越高度大于等于80 cm",
    "2B905.a 不能拼接成2B905.a项所管制物项的单足或双足机器人 2B905.b 专门设计用于2B905.a项所管制物项",
    "关节最大扭矩大于200 N·m 关节最大扭矩密度大于100 N·m/kg",
    "2D905 专门设计用于所有类型的腿式机器人 机器人操作系统 虚拟仿真系统 云-边-端协同平台 数据采集与模型训练系统",
    "2E905 专门设计用于所有类型的腿式机器人 机械臂设计技术 灵巧手技术 智能柔性关节技术 多模态传感器技术 多模态感知融合技术 "
    "运动与作业控制技术 任务决策技术 人机交互技术 定位导航技术 多机协同集群作业技术 "
    "2E905.f项不管制用于基础研究的运动与作业控制技术",
    "出口经营者申请许可 2026年11月30日 2026年12月29日",
))
BODY = f'<html><head><title>商务部 海关总署公告2026年第63号 腿式机器人</title></head><body><div ergodic="article">{ARTICLE}</div></body></html>'
RULE = next(rule for rule in trusted.STORY_RULES if rule.key == china.RULE_KEY)
SUPPLY_RULE = next(rule for rule in trusted.STORY_RULES if rule.key == supply.RULE_KEY)
JAPAN_BODY = ('<title>商务部公告2026年第1号 关于加强两用物项对日本出口管制的公告</title>'
              '<div ergodic="article">禁止所有两用物项对日本军事用户、军事用途，'
              '以及一切有助于提升日本军事实力的其他最终用户用途出口。2026年1月6日</div>')
MARKET_TEXT = ("중국 로봇 수출 허가. 유니트리의 주가는 전장 대비 8.04% 하락한 채 거래를 마감했다. "
               "유비테크 주가는 장 중 한때 5.57%까지 떨어졌다. Reuters와 시티그룹에 따르면 "
               "유니트리 매출의 40%가량이 해외 시장에서 나온다. " + "추가 기사 본문. " * 20)
MINERAL_TEXT = ("중국 수출 통제 후 일본 광학계의 저마늄, 갈륨, 이트륨 확보 문제가 제기됐다. "
                "저마늄 기반 광학계 부품 수급은 지금 3~4년까지 대기해야 한다. "
                "셀렌화아연 기반 부품으로 만드는 국내 업체의 납품은 최대 40개월 걸린다. "
                + "추가 기사 본문. " * 20)
ROBOT_COST_TEXT = (
    "중국 로봇 수출허가제가 시행되면 휴머노이드 로봇 공급망 재편 비용이 커질 수 있다. "
    "마켓타임스가 인용한 모건스탠리의 테슬라 옵티머스 2세대 추산에서 휴머노이드 한 대의 중국 공급망 부품비는 4만6000달러, "
    "비중국 공급망은 13만1000달러로 약 2.8배다. 전체 격차 8만5000달러 중 80%인 6만8000달러는 "
    "액추에이터(중국 2만2000달러, 비중국 5만8000달러)와 정밀 로봇손(중국 1만5000달러, 비중국 4만7000달러)에서 발생한다. "
    "맥킨지는 현재 휴머노이드 한 대의 부품비를 3만~15만달러로 추산하고 본격 상용화를 위해 장기적으로 2만달러 미만이 필요하다고 분석했다. "
    "중국 상무부·해관총서 제63호 공고는 일부 로봇의 수출허가를 요구하며 오는 29일부터 시행된다. "
    "이는 일괄 수출금지가 아니며, 추산 비용은 특정 기업의 공시 수치나 실제 조달가격이 아니다."
)


class ChinaRobotNoticeTests(unittest.TestCase):
    def setUp(self):
        self.seen_patch = patch.object(trusted, "load_seen", return_value={"seen": {}})
        self.seen_patch.start()
        self.addCleanup(self.seen_patch.stop)

    def test_source_identity_and_conditions(self):
        self.assertTrue(china.official_body_verified(BODY))
        self.assertTrue(china.detailed_scope_verified(BODY))
        for changed in (
            BODY.replace("第63号", "第62号"),
            BODY.replace("2026年12月29日", "2026年12月30日"),
            BODY.replace("200 N·m", "250 N·m"),
            BODY.replace("不能拼接成", "能够拼接成"),
        ):
            self.assertFalse(china.official_body_verified(changed))

    def test_detailed_scope_requires_each_official_section(self):
        for original, wrong in (
            ("最大跳跃长度大于等于60 cm", "最大跳跃长度大于等于70 cm"),
            ("最大运动速度大于等于25 km/h", "最大运动速度大于等于30 km/h"),
            ("人机交互技术", "其他技术"),
            ("数据采集与模型训练系统", "其他系统"),
            ("不管制用于基础研究的运动与作业控制技术", "其他条件"),
        ):
            altered = BODY.replace(original, wrong)
            self.assertTrue(china.official_body_verified(altered))
            self.assertFalse(china.detailed_scope_verified(altered))
        self.assertFalse(china.detailed_scope_verified(BODY.replace('ergodic="article"', 'class="navigation"')))

    def test_direct_collection_and_failure_are_gated(self):
        with patch.object(trusted, "fetch_text", return_value=BODY):
            items = trusted.collect_rule_items(RULE, NOW)
        self.assertEqual(len(items), 1)
        self.assertEqual(trusted.semantic_policy_event_key(items[0]), china.EVENT_KEY)
        self.assertEqual(trusted.alert_confirmation_status(RULE, items)[0], "공식 확인")
        fp = trusted.story_event_fingerprint(RULE, items)
        context_marker = {"china_robot_context_key": china.CONTEXT_EVENT_KEY, "body_verified": True,
                          "official_direct_verified": True, "official_url": china.OFFICIAL_URL}
        context_fp = trusted.story_event_fingerprint(RULE, [context_marker])
        with patch.object(trusted, "load_seen", return_value={"seen": {fp: {}, context_fp: {}}}), \
             patch.object(trusted, "fetch_text") as fetch:
            self.assertEqual(trusted.collect_rule_items(RULE, NOW), [])
            fetch.assert_not_called()
        with patch.object(trusted, "fetch_text", return_value=BODY.replace("申请许可", "")), \
             patch.object(trusted, "record_policy_source_failure") as failure:
            self.assertEqual(trusted.collect_rule_items(RULE, NOW), [])
            self.assertEqual(failure.call_count, 1)
        with patch.object(trusted, "fetch_text", side_effect=TimeoutError), \
             patch.object(trusted, "record_policy_source_failure") as failure:
            self.assertEqual(trusted.collect_rule_items(RULE, NOW), [])
            self.assertEqual(failure.call_count, 1)

    def test_render_and_delivery_contract(self):
        with patch.object(trusted, "fetch_text", return_value=BODY):
            items = trusted.collect_rule_items(RULE, NOW)
        alert = {"rule": RULE, "items": items, "fingerprint": trusted.story_event_fingerprint(RULE, items)}
        body = trusted.render_alert_bundle([alert], NOW)
        title, body = format_policy_message("정책 워치: 중국 로봇 수출통제", body, now=NOW)
        self.assertEqual(validate_final_policy_message(title, body), [])
        for text in ("2026년 11월 30일", "2026년 12월 29일", "200N·m", "100N·m/kg", "외다리·두다리", "일괄 수출금지가 아닙니다", china.OFFICIAL_URL):
            self.assertIn(text, body)
        for text in ("80kg", "65kg", "60cm", "시속 20km", "55°C", "모델 훈련", "로봇 팔", "정교한 손", "인간-컴퓨터 상호작용"):
            self.assertIn(text, body)
        self.assertTrue(all(len(part) <= 4096 for part in prepare_telegram_messages(title, body)))
        self.assertIn('<a href="' + china.OFFICIAL_URL + '">', body)
        fp = trusted.story_event_fingerprint(RULE, items)
        self.assertEqual(trusted.unseen_items_for_rule(RULE, items, {fp: {"key": RULE.key}}), [])
        self.assertEqual(trusted.unseen_items_for_rule(RULE, items, {}), items)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            lane = delivery_guard.Lane("trusted_policy_news", root / "title.txt", root / "body.md")
            lane.title.write_text(title, encoding="utf-8")
            lane.body.write_text(body, encoding="utf-8")
            delivery_guard.guard_lane(lane)
            self.assertTrue(lane.body.exists(), "final guard must not suppress the verified notice")
            self.assertIn(china.OFFICIAL_URL, lane.body.read_text(encoding="utf-8"))

    def test_seen_only_after_matching_delivery(self):
        with patch.object(trusted, "fetch_text", return_value=BODY):
            items = trusted.collect_rule_items(RULE, NOW)
        fp = trusted.story_event_fingerprint(RULE, items)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            title = root / "title.txt"
            alerts = root / "alerts.json"
            state = root / "seen.json"
            title.write_text("China robot", encoding="utf-8")
            alerts.write_text(json.dumps([{"key": RULE.key, "title": RULE.title, "fingerprint": fp}]), encoding="utf-8")
            delivery = {"status": "confirmed", "confirmed_at_kst": NOW.isoformat(),
                        "sent_titles": [{"route": "policy", "title": "Other"}],
                        "message_ids": [{"route": "policy", "message_id": 100}]}
            with patch.object(finalize, "TRUSTED_TITLE_PATH", title), \
                 patch.object(finalize, "TRUSTED_ALERTS_PATH", alerts), \
                 patch.object(finalize, "TRUSTED_STATE_PATH", state):
                finalize.finalize_confirmed_outbound_alert(delivery)
                self.assertFalse(state.exists())
                delivery["sent_titles"][0]["title"] = "China robot"
                finalize.finalize_confirmed_outbound_alert(delivery)
                self.assertIn(fp, json.loads(state.read_text(encoding="utf-8"))["seen"])

    def test_duplicate_reprint_is_narrow(self):
        baseline = {"title": "China imposes export controls on legged robots", "published_kst": "2026-12-01T07:00:00+09:00"}
        self.assertTrue(china.is_baseline_reprint(baseline))
        self.assertTrue(china.is_baseline_reprint({**baseline, "title": "China controls humanoid robot exports"}))
        actual_reprint = {**baseline, "title": "China imposes export controls on certain robots, Unitree shares plunge - Reuters"}
        self.assertTrue(china.is_baseline_reprint(actual_reprint))
        self.assertFalse(china.is_baseline_reprint({**actual_reprint, "title": "China suspends robot export controls; Unitree shares rise"}))
        self.assertFalse(china.is_baseline_reprint({**baseline, "title": "China imposes export controls on robot components for aerospace"}))
        self.assertFalse(china.is_baseline_reprint({**baseline, "title": "China suspends legged robot export controls"}))
        self.assertFalse(china.is_baseline_reprint({**baseline, "published_kst": "2026-12-15T07:00:00+09:00"}))
        general = next(rule for rule in trusted.STORY_RULES if rule.key == "china_mofcom_export_controls_tariffs")
        actual_reprint.update({"source": "Reuters", "link": "https://example.com/actual-reprint"})
        self.assertEqual(trusted.suppress_china_robot_reprints([{"rule": general, "items": [actual_reprint]}], True), [])
        baseline.update({"source": "Reuters", "link": "https://example.com/robot"})
        unrelated = {**baseline, "title": "China announces rare earth export controls", "link": "https://example.com/rare-earth"}
        candidate = {"rule": general, "items": [baseline, unrelated], "fingerprint": "original"}
        self.assertEqual(trusted.suppress_china_robot_reprints([candidate], False), [candidate])
        kept = trusted.suppress_china_robot_reprints([candidate], True)
        self.assertEqual(kept[0]["items"], [unrelated])

    def test_tesla_context_discovery_body_and_one_time_dedupe(self):
        now = dt.datetime(2026, 12, 1, 17, 0, tzinfo=ZoneInfo("Asia/Seoul"))
        text = ("중국 상무부는 2026년 12월 29일부터 로봇 부품 수출 허가를 요구합니다. "
                "아스테크니카는 중국산 부품에 의존하는 테슬라 옵티머스가 타격을 받을 수 있다고 보도했습니다. "
                + "검증된 기사 본문입니다. " * 15)
        detail = {"title": china.CONTEXT_RECOVERY_TITLE, "body": text, "body_verified": True,
                  "title_aligned": True, "published_kst": "2026-12-01T15:12:56+09:00"}
        rss = ('<rss><channel><item><title>' + china.CONTEXT_RECOVERY_TITLE + '</title>'
               '<link>https://www.bing.com/news/apiclick.aspx?url='
               'https%3A%2F%2Fzdnet.co.kr%2Fview%2F%3Fno%3D20261201140622</link></item></channel></rss>')

        def get(url, **kwargs):
            if url == china.OFFICIAL_URL:
                return BODY
            if "bing.com/news/search" in url:
                return rss
            if url == china.CONTEXT_RECOVERY_URL:
                return "verified article html"
            raise AssertionError(url)

        with patch.object(trusted, "fetch_text", side_effect=get), \
             patch.object(trusted, "extract_article_detail", return_value=detail):
            items = trusted.collect_china_robot_tesla_context(RULE, now)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["link"], china.CONTEXT_RECOVERY_URL)
        self.assertEqual(trusted.semantic_policy_event_key(items[0]), china.CONTEXT_EVENT_KEY)
        self.assertEqual(trusted.alert_confirmation_status(RULE, items)[0], "공고·보도 확인")
        fp = trusted.story_event_fingerprint(RULE, items)
        original = {"china_robot_event_key": china.EVENT_KEY, "official_direct_verified": True, "link": china.OFFICIAL_URL}
        original_fp = trusted.story_event_fingerprint(RULE, [original])
        with patch.object(trusted, "load_seen", return_value={"seen": {original_fp: {}}}), \
             patch.object(trusted, "fetch_text", side_effect=get), \
             patch.object(trusted, "extract_article_detail", return_value=detail):
            followup = trusted.collect_rule_items(RULE, now)
        self.assertEqual([trusted.semantic_policy_event_key(i) for i in followup], [china.CONTEXT_EVENT_KEY])
        with patch.object(trusted, "fetch_text", side_effect=get), \
             patch.object(trusted, "extract_article_detail", return_value=detail):
            both = trusted.collect_rule_items(RULE, now)
        self.assertEqual(len(trusted.alert_item_groups(RULE, both)), 2)
        self.assertEqual(trusted.unseen_items_for_rule(RULE, items, {fp: {}}), [])
        republished = {**items[0], "link": "https://zdnet.co.kr/view/?no=other", "title": "다른 제목"}
        self.assertEqual(trusted.story_event_fingerprint(RULE, [republished]), fp)
        alert = {"rule": RULE, "items": items, "fingerprint": fp}
        title, body = format_policy_message("정책 워치: 중국 로봇 공급망", trusted.render_alert_bundle([alert], now), now=now)
        self.assertEqual(validate_final_policy_message(title, body), [])
        generic_rule = next(rule for rule in trusted.STORY_RULES if rule.key == "china_mofcom_export_controls_tariffs")
        generic_item = {"title": "China export control", "source": "Reuters", "link": "https://example.com/reuters",
                        "published_kst": "2026-12-01T18:00:00+09:00"}
        mixed = trusted.render_alert_bundle([alert, {"rule": generic_rule, "items": [generic_item]}], now)
        self.assertIn("확인 상태가 다른 정책 뉴스 2건", mixed)
        self.assertNotIn("공식 문서 확인 전 정책 뉴스 2건", mixed)
        self.assertIn("공식 공고와 공급망 후속 보도 확인", body)
        self.assertNotIn("공식 문서 확인 전 정책 뉴스", body)
        telegram_html = prepare_telegram_html(title, body)
        self.assertIn('<a href="' + china.OFFICIAL_URL + '">중국 상무부 제63호 공고</a>', telegram_html)
        self.assertIn('<a href="' + china.CONTEXT_RECOVERY_URL + '">원문</a>', telegram_html)
        self.assertNotIn("[중국 상무부 제63호 공고](", telegram_html)
        for phrase in ("새 규제 발표가 아닙니다", "테슬라", "확인되지 않았습니다", "2026년 12월 29일", china.OFFICIAL_URL, china.CONTEXT_RECOVERY_URL):
            self.assertIn(phrase, body)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            lane = delivery_guard.Lane("trusted_policy_news", root / "title.txt", root / "body.md")
            lane.title.write_text(title, encoding="utf-8")
            lane.body.write_text(body, encoding="utf-8")
            delivery_guard.guard_lane(lane)
            self.assertTrue(lane.body.exists())
        with patch.object(trusted, "load_seen", return_value={"seen": {fp: {}}}), \
             patch.object(trusted, "fetch_text") as fetch:
            self.assertEqual(trusted.collect_china_robot_tesla_context(RULE, now), [])
            fetch.assert_not_called()

    def test_tesla_context_never_trusts_snippets_or_wrong_notice(self):
        now = dt.datetime(2026, 12, 1, 17, 0, tzinfo=ZoneInfo("Asia/Seoul"))
        text = "중국 상무부 2026년 12월 29일 수출 허가. 아스테크니카 테슬라 옵티머스 중국산 부품 타격을 받을 수 있다."
        self.assertTrue(china.tesla_context_evidence(china.CONTEXT_RECOVERY_TITLE, text))
        self.assertFalse(china.tesla_context_evidence(china.CONTEXT_RECOVERY_TITLE, text.replace("12월 29일", "12월 30일")))
        self.assertFalse(china.tesla_context_evidence(china.CONTEXT_RECOVERY_TITLE, text.replace("중국산 부품", "미국산 부품")))
        self.assertEqual(trusted.china_robot_context_url("https://evil.example/view/?no=1"), "")
        self.assertEqual(trusted.china_robot_context_url("https://zdnet.co.kr.evil.example/view/?no=1"), "")
        with patch.object(trusted, "fetch_text", return_value=BODY.replace("第63号", "第62号")):
            self.assertEqual(trusted.collect_china_robot_tesla_context(RULE, now), [])
        detail = {"title": china.CONTEXT_RECOVERY_TITLE, "body": text, "body_verified": False,
                  "title_aligned": True, "published_kst": "2026-12-01T15:12:56+09:00"}
        with patch.object(trusted, "fetch_text", side_effect=lambda url, **kw: BODY if url == china.OFFICIAL_URL else "bad"), \
             patch.object(trusted, "extract_article_detail", return_value=detail):
            self.assertEqual(trusted.collect_china_robot_tesla_context(RULE, now), [])

    @unittest.skipUnless(os.environ.get("KHS_CHINA_ROBOT_LIVE_PROBE") == "1", "explicit network probe only")
    def test_live_china_robot_context_source(self):
        items = trusted.collect_china_robot_tesla_context(RULE, trusted.now_kst())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["link"], china.CONTEXT_RECOVERY_URL)
        self.assertIn("2026-12-01", items[0]["published_kst"])
        self.assertTrue(items[0]["china_robot_scope_verified"])


class ChinaSupplyImpactTests(unittest.TestCase):
    def setUp(self):
        self.seen_patch = patch.object(trusted, "load_seen", return_value={"seen": {}})
        self.seen_patch.start()
        self.addCleanup(self.seen_patch.stop)
        self.now = dt.datetime(2026, 12, 1, 21, 0, tzinfo=ZoneInfo("Asia/Seoul"))

    def test_official_source_and_report_evidence_are_scoped(self):
        self.assertTrue(supply.japan_notice_verified(JAPAN_BODY))
        self.assertFalse(supply.japan_notice_verified(JAPAN_BODY.replace('ergodic="article"', 'class="navigation"')))
        self.assertFalse(supply.japan_notice_verified(JAPAN_BODY.replace("日本军事用户", "日本所有用户")))
        market_title = supply.CASES[supply.ROBOT_MARKET_EVENT]["headline"]
        mineral_title = supply.CASES[supply.MINERAL_EVENT]["headline"]
        cost_title = supply.CASES[supply.ROBOT_COST_EVENT]["headline"]
        self.assertTrue(supply.report_verified(supply.ROBOT_MARKET_EVENT, market_title, MARKET_TEXT))
        self.assertTrue(supply.report_verified(supply.MINERAL_EVENT, mineral_title, MINERAL_TEXT))
        self.assertTrue(supply.report_verified(supply.ROBOT_COST_EVENT, cost_title, ROBOT_COST_TEXT))
        self.assertFalse(supply.report_verified(supply.ROBOT_MARKET_EVENT, market_title, MARKET_TEXT.replace("8.04%", "7.04%")))
        self.assertFalse(supply.report_verified(supply.MINERAL_EVENT, mineral_title, MINERAL_TEXT.replace("40개월", "30개월")))
        self.assertFalse(supply.report_verified(supply.ROBOT_COST_EVENT, cost_title, ROBOT_COST_TEXT.replace("13만1000달러", "12만1000달러")))
        self.assertFalse(supply.report_verified(supply.ROBOT_COST_EVENT, cost_title, ROBOT_COST_TEXT.replace("오는 29일부터", "오는 25일부터")))
        self.assertFalse(supply.report_verified(supply.MINERAL_EVENT, market_title, MARKET_TEXT))
        self.assertEqual({case["url"] for case in supply.CASES.values()}, {
            "https://www.yna.co.kr/view/AKR20261201041851009", "https://www.etnews.com/20261201000361",
            supply.CASES[supply.ROBOT_COST_EVENT]["url"]})

    def _fetch(self, url, **kwargs):
        if url == china.OFFICIAL_URL:
            return BODY
        if url == supply.JAPAN_NOTICE_URL:
            return JAPAN_BODY
        if url in {case["url"] for case in supply.CASES.values()}:
            return "article html"
        raise AssertionError(url)

    def _detail(self, raw, title, source_url=""):
        event = next(e for e, case in supply.CASES.items() if case["url"] == source_url)
        bodies = {
            supply.ROBOT_MARKET_EVENT: MARKET_TEXT,
            supply.MINERAL_EVENT: MINERAL_TEXT,
            supply.ROBOT_COST_EVENT: ROBOT_COST_TEXT,
        }
        published = "2026-12-04T14:14:29+09:00" if event == supply.ROBOT_COST_EVENT else "2026-12-01T17:31:18+09:00"
        return {"title": title, "body": bodies[event], "body_verified": True,
                "title_aligned": True, "published_kst": published}

    def test_reports_group_dedupe_and_telegram_guard(self):
        with patch.object(trusted, "fetch_text", side_effect=self._fetch), \
             patch.object(trusted, "extract_article_detail", side_effect=self._detail):
            items = trusted.collect_rule_items(SUPPLY_RULE, self.now)
        self.assertEqual({trusted.semantic_policy_event_key(i) for i in items}, {supply.ROBOT_MARKET_EVENT, supply.MINERAL_EVENT})
        groups = trusted.alert_item_groups(SUPPLY_RULE, items)
        self.assertEqual(len(groups), 2)
        alerts = [{"rule": SUPPLY_RULE, "items": group, "fingerprint": trusted.story_event_fingerprint(SUPPLY_RULE, group)} for group in groups]
        market = next(alert for alert in alerts if trusted.semantic_policy_event_key(alert["items"][0]) == supply.ROBOT_MARKET_EVENT)
        self.assertTrue(market["items"][0]["china_robot_scope_verified"])
        for alert in alerts:
            self.assertEqual(trusted.unseen_items_for_rule(SUPPLY_RULE, alert["items"], {alert["fingerprint"]: {}}), [])
        seen = {alert["fingerprint"]: {} for alert in alerts}
        with patch.object(trusted, "load_seen", return_value={"seen": seen}), \
             patch.object(trusted, "fetch_text") as fetch:
            self.assertEqual(trusted.collect_rule_items(SUPPLY_RULE, self.now), [])
            fetch.assert_not_called()
        title, body = format_policy_message("정책 워치: 중국 공급망", trusted.render_alert_bundle(alerts, self.now), now=self.now)
        self.assertEqual(validate_final_policy_message(title, body), [])
        for text in ("8.04%", "5.57%", "종가 수치가 아닙니다", "3~4년", "최대 40개월", "민간 수출 전체", "2026년 12월 29일"):
            self.assertIn(text, body)
        for text in ("80kg", "65kg", "60cm", "시속 20km", "55°C", "모델 훈련", "로봇 팔", "정교한 손", "인간-컴퓨터 상호작용"):
            self.assertIn(text, body)
        self.assertTrue(all(len(part) <= 4096 for part in prepare_telegram_messages(title, body)))
        telegram_html = prepare_telegram_html(title, body)
        included_events = {trusted.semantic_policy_event_key(item) for item in items}
        for event in included_events:
            case = supply.CASES[event]
            self.assertIn('<a href="' + case["official"] + '">', telegram_html)
            self.assertIn('<a href="' + case["url"] + '">원문</a>', telegram_html)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            lane = delivery_guard.Lane("trusted_policy_news", root / "title.txt", root / "body.md")
            lane.title.write_text(title, encoding="utf-8")
            lane.body.write_text(body, encoding="utf-8")
            delivery_guard.guard_lane(lane)
            self.assertTrue(lane.body.exists())
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            title_path, alerts_path, state = root / "title.txt", root / "alerts.json", root / "seen.json"
            title_path.write_text(title, encoding="utf-8")
            alerts_path.write_text(json.dumps([{"key": SUPPLY_RULE.key, "title": SUPPLY_RULE.title,
                                               "fingerprint": alert["fingerprint"]} for alert in alerts]), encoding="utf-8")
            receipt = {"status": "confirmed", "confirmed_at_kst": self.now.isoformat(),
                       "sent_titles": [{"route": "policy", "title": title}],
                       "message_ids": [{"route": "policy", "message_id": 123}]}
            with patch.object(finalize, "TRUSTED_TITLE_PATH", title_path), \
                 patch.object(finalize, "TRUSTED_ALERTS_PATH", alerts_path), \
                 patch.object(finalize, "TRUSTED_STATE_PATH", state):
                finalize.finalize_confirmed_outbound_alert({**receipt, "status": "failed"})
                self.assertFalse(state.exists())
                finalize.finalize_confirmed_outbound_alert(receipt)
                self.assertEqual(set(json.loads(state.read_text(encoding="utf-8"))["seen"]), set(seen))

    def test_robot_bom_cost_article_is_collected_once_with_live_fx_format(self):
        self.now = dt.datetime(2026, 12, 5, 20, 0, tzinfo=ZoneInfo("Asia/Seoul"))
        with patch.object(trusted, "fetch_text", side_effect=self._fetch), \
             patch.object(trusted, "extract_article_detail", side_effect=self._detail):
            items = trusted.collect_rule_items(SUPPLY_RULE, self.now)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(trusted.semantic_policy_event_key(item), supply.ROBOT_COST_EVENT)
        self.assertEqual(item["link"], supply.CASES[supply.ROBOT_COST_EVENT]["url"])
        self.assertEqual(item["published_kst"], "2026-12-04T14:14:29+09:00")
        alert = {"rule": SUPPLY_RULE, "items": [item],
                 "fingerprint": trusted.story_event_fingerprint(SUPPLY_RULE, [item])}
        report = trusted.render_alert_bundle([alert], self.now)
        title, rendered = format_policy_message(
            "정책 워치: 중국 휴머노이드 로봇 조달비", report,
            rates={"USD": {"value": 1318.8, "source": "fixture", "reference_time_kst": "2026-12-04T15:00:00+09:00",
                            "query_time_kst": self.now.isoformat(timespec="minutes")}},
            now=self.now,
        )
        self.assertEqual(validate_final_policy_message(title, rendered), [])
        for original in ("46,000달러", "131,000달러", "22,000달러", "58,000달러", "15,000달러", "47,000달러", "68,000달러", "30,000달러", "150,000달러", "20,000달러"):
            self.assertIn(original + "(약", rendered)
        for detail in ("액추에이터", "정밀 로봇손", "2.8배", "12월 29일", "포괄적 수출금지는 아닙니다", "모건스탠리", "맥킨지"):
            self.assertIn(detail, rendered)
        self.assertIn("USD/KRW 1,318.80원", rendered)
        self.assertIn('<a href="' + supply.CASES[supply.ROBOT_COST_EVENT]["url"] + '">원문</a>',
                      prepare_telegram_html(title, rendered))
        self.assertTrue(all(len(message) <= 4096 for message in prepare_telegram_messages(title, rendered)))

    def test_missing_body_or_official_does_not_consume_seen(self):
        with patch.object(trusted, "fetch_text", side_effect=self._fetch), \
             patch.object(trusted, "extract_article_detail", side_effect=lambda *a, **k: {**self._detail(*a, **k), "body_verified": False}):
            self.assertEqual(trusted.collect_rule_items(SUPPLY_RULE, self.now), [])
        with patch.object(trusted, "fetch_text", return_value="bad official page"), \
             patch.object(trusted, "record_policy_source_failure") as failures:
            self.assertEqual(trusted.collect_rule_items(SUPPLY_RULE, self.now), [])
            self.assertEqual(failures.call_count, 2)

    def test_unverified_detail_is_explicit_not_fabricated(self):
        def fetch_without_threshold(url, **kwargs):
            raw = self._fetch(url, **kwargs)
            return raw.replace("最大跳跃长度大于等于60 cm", "最大跳跃长度大于等于70 cm")
        with patch.object(trusted, "fetch_text", side_effect=fetch_without_threshold), \
             patch.object(trusted, "extract_article_detail", side_effect=self._detail):
            items = trusted.collect_rule_items(SUPPLY_RULE, self.now)
        market = next(item for item in items if trusted.semantic_policy_event_key(item) == supply.ROBOT_MARKET_EVENT)
        self.assertFalse(market["china_robot_scope_verified"])
        body = trusted.render_alert_bundle([{"rule": SUPPLY_RULE, "items": [market]}], self.now)
        self.assertIn("공식 본문 재확인 필요", body)
        self.assertNotIn("60cm 도약", body)
        self.assertIn("8.04%", body)

    @unittest.skipUnless(os.environ.get("KHS_CHINA_SUPPLY_LIVE_PROBE") == "1", "explicit network probe only")
    def test_live_both_sources(self):
        items = trusted.collect_rule_items(SUPPLY_RULE, trusted.now_kst())
        self.assertTrue({supply.ROBOT_MARKET_EVENT, supply.MINERAL_EVENT}.issubset(
            {trusted.semantic_policy_event_key(i) for i in items}
        ))
        for item in items:
            self.assertEqual(item["link"], supply.CASES[item["china_supply_event"]]["url"])
            if item["china_supply_event"] == supply.ROBOT_MARKET_EVENT:
                self.assertTrue(item["china_robot_scope_verified"])


class ChinaIndexTests(unittest.TestCase):
    def test_queued_policy_runtime_checks_out_current_main(self):
        workflow = (Path(policy.__file__).resolve().parents[1] / ".github/workflows/khs-policy-watch.yml").read_text(encoding="utf-8")
        watch = workflow.split("\n  watch:\n", 1)[1]
        checkout = watch.split("      - name: Set up Python", 1)[0]
        self.assertIn("uses: actions/checkout@v4", checkout)
        self.assertIn("          ref: main", checkout)
        self.assertIn("khs-policy-watch-${{ (github.event_name == 'push' || github.event_name == 'pull_request') && format('validation-{0}', github.ref) || 'runtime' }}", workflow)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'push' || github.event_name == 'pull_request' }}", workflow)
        self.assertIn("github.event_name != 'pull_request'", watch.split("runs-on:", 1)[0])

    def test_current_index_and_dedupe_owner(self):
        source = policy.Source("China MOFCOM announcements", "https://www.mofcom.gov.cn/zcjd/index.html", "mofcom_html")
        index = f'''<li><a href="{china.OFFICIAL_URL}">商务部 海关总署公告2026年第63号 公布对部分腿式机器人相关物项实施出口管制的决定</a><span>[2026-11-30]</span></li>
        <li><a href="/zcfb/dwmygl/art/2026/example.html">商务部公告2026年第70号 对稀土实施出口管制</a><span>[2026-11-30]</span></li>'''
        items = policy.parse_mofcom_html(index, source)
        self.assertEqual(len(items), 1)
        self.assertIn("第70号", items[0]["title"])
        title = items[0]["title"]
        raw = f'<html><title>{title}</title><body><div ergodic="article">' + ("正文" * 400) + "本公告自2026年12月29日起正式实施</div></body></html>"
        with patch.object(policy, "fetch_text", return_value=(raw, None)):
            verified = policy.enrich_mofcom_items(items, NOW)
        self.assertEqual(len(verified), 1)
        self.assertEqual(verified[0]["policy_timeline"][-1]["date"], "2026-12-29")
        classified = policy.classify_item(verified[0])
        report = router.render_policy_report([classified], NOW)
        telegram_title, rendered = format_policy_message("정책 워치: 중국 상무부", report, now=NOW)
        self.assertEqual(validate_final_policy_message(telegram_title, rendered), [])
        self.assertIn("희토류", rendered)
        self.assertIn("2026년 12월 29일", rendered)
        self.assertIn('>원문</a>', rendered)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            lane = delivery_guard.Lane("policy", root / "title.txt", root / "body.md", root / "alerts.json")
            lane.title.write_text(telegram_title, encoding="utf-8")
            lane.body.write_text(rendered, encoding="utf-8")
            lane.json.write_text(json.dumps([classified], ensure_ascii=False), encoding="utf-8")
            delivery_guard.guard_lane(lane)
            self.assertTrue(lane.body.exists(), "general Chinese policy must pass the final delivery guard")
            lane.body.write_text(rendered, encoding="utf-8")
            lane.json.write_text(json.dumps([{**classified, "body_verified": False}]), encoding="utf-8")
            delivery_guard.guard_lane(lane)
            self.assertFalse(lane.body.exists(), "unverified metadata must not relax the delivery guard")
        with patch.object(policy, "fetch_text", return_value=(raw.replace(title, "其他公报"), None)), \
             patch.object(policy, "record_source_failure") as failure:
            self.assertEqual(policy.enrich_mofcom_items(items, NOW), [])
            self.assertEqual(failure.call_count, 1)

    def test_index_does_not_borrow_next_item_date(self):
        source = policy.Source("China MOFCOM announcements", "https://www.mofcom.gov.cn/zcjd/index.html", "mofcom_html")
        index = '<li><a href="/zcfb/dwmygl/art/2026/a.html">商务部公告2026年第70号 稀土出口管制</a></li><li><a href="/zcfb/dwmygl/art/2026/b.html">其他公告</a>2026-11-30</li>'
        self.assertEqual(policy.parse_mofcom_html(index, source), [])

    def test_proposal_and_suspension_are_not_reported_as_export_bans(self):
        for headline, expected in (("商务部公告2026年第70号 就稀土出口管制公开征求意见", "의견수렴"),
                                   ("商务部公告2026年第71号 暂停实施稀土出口管制措施", "시행 중단")):
            item = {"title": headline, "body_verified": True, "mofcom_index_verified": True}
            policy.ensure_explained(item)
            self.assertIn(expected, item["policy_plain_summary"])
            self.assertNotIn("수출금지", item["policy_plain_summary"])

    def test_runtime_patch_keeps_china_discovery_and_dedupe(self):
        path = Path(policy.__file__)
        source = runtime_patch.patch_watch_source(path.read_text(encoding="utf-8"))
        module = types.ModuleType("scripts._patched_china_policy_test")
        module.__file__ = str(path)
        with patch.dict(sys.modules, {module.__name__: module}):
            exec(compile(source, str(path), "exec"), module.__dict__)
            source_obj = module.Source("China MOFCOM announcements", "https://www.mofcom.gov.cn/zcjd/index.html", "mofcom_html")
            index = '<li><a href="/zcfb/dwmygl/art/2026/a.html">商务部公告2026年第70号 稀土出口管制</a>2026-11-30</li>'
            rows = module.parse_mofcom_html(index, source_obj)
            self.assertEqual(len(rows), 1)
            rows[0]["mofcom_index_verified"] = True
            rows[0]["body_verified"] = True
            item = module.classify_item(rows[0])
            mirror = module.classify_item({**rows[0], "link": "https://www.mofcom.gov.cn/art/2026/mirror.html"})
            self.assertEqual(item["fingerprint"], mirror["fingerprint"])


if __name__ == "__main__":
    unittest.main()
