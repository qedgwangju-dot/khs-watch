import datetime as dt
import json
from pathlib import Path
import tempfile
import sys
import types
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from scripts import khs_china_robot_export_control as china
from scripts import khs_policy_watch as policy
from scripts import khs_trusted_policy_news_watch as trusted
from scripts import khs_telegram_delivery_guard as delivery_guard
from scripts import khs_policy_seen_finalize as finalize
from scripts import khs_policy_runtime_patch as runtime_patch
from scripts import khs_policy_alert_router as router
from scripts.khs_policy_telegram_formatter import format_policy_message, validate_final_policy_message


NOW = dt.datetime(2026, 12, 1, 7, 0, tzinfo=ZoneInfo("Asia/Seoul"))
ARTICLE = " ".join((
    "商务部 海关总署公告2026年第63号 腿式机器人 出口管制",
    "2B905.a 2B905.b 2D905 2E905 2026年11月30日 2026年12月29日",
    "关节最大扭矩大于200 N·m 关节最大扭矩密度大于100 N·m/kg",
    "专门设计用于所有类型的腿式机器人 不能拼接成2B905.a项所管制物项的单足或双足机器人",
    "申请许可",
))
BODY = f'<html><head><title>商务部 海关总署公告2026年第63号 腿式机器人</title></head><body><div ergodic="article">{ARTICLE}</div></body></html>'
RULE = next(rule for rule in trusted.STORY_RULES if rule.key == china.RULE_KEY)


class ChinaRobotNoticeTests(unittest.TestCase):
    def setUp(self):
        self.seen_patch = patch.object(trusted, "load_seen", return_value={"seen": {}})
        self.seen_patch.start()
        self.addCleanup(self.seen_patch.stop)

    def test_source_identity_and_conditions(self):
        self.assertTrue(china.official_body_verified(BODY))
        for changed in (
            BODY.replace("第63号", "第62号"),
            BODY.replace("2026年12月29日", "2026年12月30日"),
            BODY.replace("200 N·m", "250 N·m"),
            BODY.replace("不能拼接成", "能够拼接成"),
        ):
            self.assertFalse(china.official_body_verified(changed))

    def test_direct_collection_and_failure_are_gated(self):
        with patch.object(trusted, "fetch_text", return_value=BODY):
            items = trusted.collect_rule_items(RULE, NOW)
        self.assertEqual(len(items), 1)
        self.assertEqual(trusted.semantic_policy_event_key(items[0]), china.EVENT_KEY)
        self.assertEqual(trusted.alert_confirmation_status(RULE, items)[0], "공식 확인")
        fp = trusted.story_event_fingerprint(RULE, items)
        with patch.object(trusted, "load_seen", return_value={"seen": {fp: {}}}), \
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
        self.assertFalse(china.is_baseline_reprint({**baseline, "title": "China suspends legged robot export controls"}))
        self.assertFalse(china.is_baseline_reprint({**baseline, "published_kst": "2026-12-15T07:00:00+09:00"}))
        general = next(rule for rule in trusted.STORY_RULES if rule.key == "china_mofcom_export_controls_tariffs")
        baseline.update({"source": "Reuters", "link": "https://example.com/robot"})
        unrelated = {**baseline, "title": "China announces rare earth export controls", "link": "https://example.com/rare-earth"}
        candidate = {"rule": general, "items": [baseline, unrelated], "fingerprint": "original"}
        self.assertEqual(trusted.suppress_china_robot_reprints([candidate], False), [candidate])
        kept = trusted.suppress_china_robot_reprints([candidate], True)
        self.assertEqual(kept[0]["items"], [unrelated])


class ChinaIndexTests(unittest.TestCase):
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
