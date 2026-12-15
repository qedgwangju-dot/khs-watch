"""Regression tests for Rebellions Telegram partner watcher event deduplication."""
import datetime as dt
import contextlib
import io
import json
import os
import pathlib
import tempfile
import textwrap
import unittest
import urllib.error
from unittest import mock
from zoneinfo import ZoneInfo

from scripts import rebellions_partner_watch as watcher
from scripts.rebellions_partner_watch import (
    article_age_minutes,
    capital_event_kind,
    classify,
    domestic_candidate,
    event_signature,
    find_duplicate_event,
    material_stage,
    norm_title,
)


class RebellionsWatcherRegressionTests(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 10, 9, 17, 0, tzinfo=ZoneInfo("Asia/Seoul"))

    def prior(self, title, url="https://publisher.example/a", stage=None, stored_signature=None):
        return {
            "title": title,
            "url": url,
            "first_seen_kst": self.now.isoformat(timespec="seconds"),
            "material_stage": material_stage(title) if stage is None else stage,
            "event_signature": stored_signature or event_signature(title),
            "alerted": True,
        }

    def item(self, title, url="https://publisher.example/b"):
        return {"title": title, "url": url, "summary": ""}

    def test_kepco_mou_and_same_day_poc_are_one_event(self):
        a = "한전, 리벨리온·TTA와 국산 NPU 기반 AI 영상분석 협력 - 뉴스락"
        b = "한전 변전소 AI 관제에 국산 NPU 투입...리벨리온 현장 실증 - zdnet.co.kr"
        self.assertEqual(event_signature(a), event_signature(b))
        self.assertEqual(event_signature(a), "kepco|npu|power_video")
        self.assertTrue(find_duplicate_event(self.item(b), {"a": self.prior(a)}, self.now).startswith("same_event:"))

    def test_cck_existing_mou_is_not_new_equity_investment(self):
        mou = "리벨리온, CCK솔루션과 국산 NPU 협력 업무협약"
        investment = "리벨리온, CCK솔루션에 전략적 투자 참여 - 머니투데이"
        self.assertNotEqual(event_signature(mou), event_signature(investment))
        self.assertEqual(event_signature(investment), "cck|capital|equity")
        self.assertEqual(material_stage(investment), 5)
        self.assertEqual(classify(investment), "투자·지분")
        self.assertIsNone(find_duplicate_event(self.item(investment), {"mou": self.prior(mou)}, self.now))

    def test_different_outlet_same_new_investment_is_suppressed(self):
        first = "리벨리온, CCK솔루션에 전략적 투자 참여 - 머니투데이"
        second = "CCK솔루션, 리벨리온 투자 유치…국산 AI 풀스택 강화 - 이데일리"
        old = self.prior(first, stored_signature="cck|general|general", stage=0)
        self.assertEqual(event_signature(second), "cck|capital|equity")
        self.assertEqual(find_duplicate_event(self.item(second), {"first": old}, self.now), "same_event:cck|capital|equity")

    def test_identical_google_news_link_different_publisher_names(self):
        same_url = "https://news.google.com/rss/articles/example-id?oc=5"
        a = "리벨리온, CCK솔루션에 전략적 투자 참여 - 머니투데이"
        b = "리벨리온, CCK솔루션에 전략적 투자 참여 - mt.co.kr"
        self.assertEqual(norm_title(a), norm_title(b))
        self.assertEqual(find_duplicate_event(self.item(b, same_url), {"a": self.prior(a, same_url)}, self.now), "same_url")

    def test_stale_duplicate_older_than_14_days_does_not_block_new_event(self):
        title = "리벨리온, CCK솔루션에 전략적 투자 참여"
        entry = self.prior(title)
        entry["first_seen_kst"] = (self.now - dt.timedelta(days=15)).isoformat()
        different = "CCK솔루션, 리벨리온 투자 유치 완료"
        self.assertIsNone(find_duplicate_event(self.item(different), {"a": entry}, self.now))

    def test_investment_proposal_is_not_alertable(self):
        title = "리벨리온, CCK솔루션 전략적 투자 추진"
        self.assertFalse(domestic_candidate(title))
        self.assertIsNone(capital_event_kind(title))

    def test_publisher_to_detection_delay_is_measured(self):
        checked = dt.datetime.fromisoformat("2026-10-09T01:55:00+09:00")
        self.assertEqual(article_age_minutes("2026-10-08T19:00+09:00", checked), 415)
        self.assertIsNone(article_age_minutes(None, checked))

    def test_named_acquisition_has_material_stage(self):
        title = "리벨리온, AI 최적화 기업 스퀴즈비츠 인수"
        self.assertEqual(capital_event_kind(title), "acquisition")
        self.assertEqual(classify(title), "인수·합병")
        self.assertEqual(material_stage(title), 5)
        self.assertEqual(event_signature(title), "squeezebits|capital|acquisition")

    def test_second_equity_round_is_distinct(self):
        first = "리벨리온, CCK솔루션에 전략적 투자 참여"
        follow_on = "리벨리온, CCK솔루션에 후속 투자 단행"
        self.assertNotEqual(event_signature(first), event_signature(follow_on))
        self.assertIsNone(find_duplicate_event(self.item(follow_on), {"first": self.prior(first)}, self.now))


class RebellionsSourceHealthTests(unittest.TestCase):
    RSS = '<rss version="2.0"><channel><title>Google News</title></channel></rss>'

    def setUp(self):
        watcher.reset_fetch_stats()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        for name, filename in (
            ("STATE", "state.json"), ("ALERT", "alert.md"),
            ("PENDING", "pending.json"), ("STATUS", "status.md"),
            ("SOURCE_HEALTH", "source_health.json"),
        ):
            patch = mock.patch.object(watcher, name, self.root / filename)
            patch.start()
            self.addCleanup(patch.stop)
        # No test is allowed to escape its fixtures and make a network request.
        patch = mock.patch.object(watcher.urllib.request, "urlopen", side_effect=AssertionError("network forbidden"))
        patch.start()
        self.addCleanup(patch.stop)

    def http_error(self, code):
        return urllib.error.HTTPError("https://news.google.com/rss/search", code, "private response", {}, None)

    def test_access_blocks_open_provider_circuit_without_retry(self):
        for code in (401, 403, 429):
            with self.subTest(code=code):
                watcher.reset_fetch_stats()
                with mock.patch.object(watcher, "fetch_text", side_effect=self.http_error(code)) as fetch, \
                     mock.patch.object(watcher.time, "sleep") as sleep:
                    self.assertEqual(watcher.collect_google_news(), [])
                self.assertEqual(fetch.call_count, 1)
                sleep.assert_not_called()
                self.assertTrue(watcher.FETCH_STATS["google_blocked"])
                self.assertEqual(watcher.FETCH_STATS["google_ok"], 0)
                self.assertEqual(watcher.FETCH_STATS["google_errors"][0]["http_status"], code)
                self.assertEqual(sum(r["status"] == "skipped_provider_block" for r in watcher.FETCH_STATS["google_results"]), 5)

    def test_html_challenge_stops_remaining_provider_requests(self):
        body = '<html><body>Our systems have detected unusual traffic. /sorry/</body></html>'
        with mock.patch.object(watcher, "fetch_text", return_value=body) as fetch:
            watcher.collect_google_news()
        self.assertEqual(fetch.call_count, 1)
        self.assertTrue(watcher.FETCH_STATS["google_blocked"])

    def test_official_access_block_stops_other_pages_and_labels_transport_only(self):
        for code in (401, 403, 429):
            with self.subTest(code=code):
                watcher.reset_fetch_stats()
                with mock.patch.object(watcher, "fetch_text", side_effect=self.http_error(code)) as fetch:
                    self.assertEqual(watcher.collect_official(), [])
                self.assertEqual(fetch.call_count, 1)
                self.assertEqual(watcher.FETCH_STATS["official_skipped"], 9)
                self.assertTrue(watcher.FETCH_STATS["official_blocked"])
                watcher.FETCH_STATS["google_ok"] = 6
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertFalse(watcher.write_source_health(watcher.now_kst()))
                health = json.loads(watcher.SOURCE_HEALTH.read_text())
                self.assertEqual(health["outcome"], "partial")
                self.assertEqual(health["official_validation"], "transport_only")
                self.assertFalse(health["official_content_validated"])

    def test_transient_server_error_retries_once_then_recovers(self):
        with mock.patch.object(watcher, "fetch_text", side_effect=[self.http_error(503)] + [self.RSS] * 6) as fetch, \
             mock.patch.object(watcher.time, "sleep") as sleep:
            watcher.collect_google_news()
        self.assertEqual(fetch.call_count, 7)
        sleep.assert_called_once_with(1)
        self.assertEqual(watcher.FETCH_STATS["google_ok"], 6)
        first = watcher.FETCH_STATS["google_results"][0]
        self.assertEqual(first["attempts"], 2)
        self.assertEqual(first["errors"][0]["http_status"], 503)

    def test_repeated_transient_errors_have_bounded_attempts(self):
        with mock.patch.object(watcher, "fetch_text", side_effect=self.http_error(503)) as fetch, \
             mock.patch.object(watcher.time, "sleep") as sleep:
            watcher.collect_google_news()
        self.assertEqual(fetch.call_count, 12)
        self.assertEqual(sleep.call_count, 6)
        self.assertEqual(watcher.FETCH_STATS["google_ok"], 0)
        self.assertTrue(all(r["attempts"] == 2 for r in watcher.FETCH_STATS["google_results"]))

    def test_timeout_is_retried_but_other_url_errors_are_not(self):
        self.assertTrue(watcher.is_transient_source_error(urllib.error.URLError(TimeoutError())))
        self.assertFalse(watcher.is_transient_source_error(urllib.error.URLError("certificate verification failed")))
        self.assertFalse(watcher.is_transient_source_error(self.http_error(404)))

    def test_valid_empty_rss_counts_as_success(self):
        with mock.patch.object(watcher, "fetch_text", return_value=self.RSS):
            self.assertEqual(watcher.collect_google_news(), [])
        self.assertEqual(watcher.FETCH_STATS["google_ok"], 6)

    def test_non_rss_or_malformed_documents_never_count_as_success(self):
        for body in ('<html><body>No results</body></html>', '<rss/>', '<rss><channel>'):
            with self.subTest(body=body):
                watcher.reset_fetch_stats()
                with mock.patch.object(watcher, "fetch_text", return_value=body) as fetch, \
                     mock.patch.object(watcher.time, "sleep") as sleep:
                    watcher.collect_google_news()
                self.assertEqual(watcher.FETCH_STATS["google_ok"], 0)
                self.assertEqual(fetch.call_count, 6)
                sleep.assert_not_called()

    def test_failure_keeps_state_and_writes_diagnostics_before_raising(self):
        original = {"initialized": True, "last_checked_kst": "2026-10-11T19:00:00+09:00", "seen": {}}
        watcher.STATE.write_text(json.dumps(original))
        for path in (watcher.ALERT, watcher.PENDING, watcher.STATUS):
            path.write_text("stale output")
        # A stale process-global success count must not turn this failed run green.
        watcher.FETCH_STATS["google_ok"] = 6
        with mock.patch.object(watcher, "collect_official", return_value=[]), \
             mock.patch.object(watcher, "fetch_text", side_effect=self.http_error(429)), \
             contextlib.redirect_stdout(io.StringIO()) as logs:
            with self.assertRaisesRegex(RuntimeError, "source-health diagnostics"):
                watcher.main()
        self.assertEqual(json.loads(watcher.STATE.read_text()), original)
        self.assertFalse(watcher.ALERT.exists())
        self.assertFalse(watcher.PENDING.exists())
        health = json.loads(watcher.SOURCE_HEALTH.read_text())
        self.assertTrue(health["collection_attempted"])
        self.assertEqual(health["outcome"], "failed")
        self.assertEqual(health["google_ok"], 0)
        self.assertIn('"http_status": 429', logs.getvalue())
        self.assertNotIn("private response", logs.getvalue())
        self.assertIn("확인 불가", watcher.STATUS.read_text())

    def test_provider_block_fails_closed_even_after_two_successes(self):
        with mock.patch.object(watcher, "fetch_text", side_effect=[self.RSS, self.RSS, self.http_error(403)]):
            watcher.collect_google_news()
        self.assertEqual(watcher.FETCH_STATS["google_ok"], 2)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(watcher.write_source_health(watcher.now_kst()))
        self.assertEqual(json.loads(watcher.SOURCE_HEALTH.read_text())["outcome"], "failed")

    def test_existing_minimum_coverage_guard_is_preserved(self):
        watcher.FETCH_STATS["google_ok"] = 1
        self.assertTrue(watcher.write_source_health(watcher.now_kst()))
        watcher.FETCH_STATS["google_ok"] = 2
        self.assertFalse(watcher.write_source_health(watcher.now_kst()))
        self.assertEqual(json.loads(watcher.SOURCE_HEALTH.read_text())["outcome"], "partial")

    def test_successful_fixture_collection_resets_stats_and_bootstraps(self):
        official = '<a href="/company/newsroom/new-deal/">리벨리온 코난테크놀로지 국산 NPU 협력</a>'
        def fetch(url, timeout=25):
            return self.RSS if "news.google.com" in url else official
        with mock.patch.object(watcher, "fetch_text", side_effect=fetch), contextlib.redirect_stdout(io.StringIO()):
            watcher.main()
            watcher.main()
        health = json.loads(watcher.SOURCE_HEALTH.read_text())
        self.assertEqual(health["outcome"], "passed")
        self.assertEqual((health["official_ok"], health["google_ok"]), (10, 6))
        self.assertEqual(len(json.loads(watcher.PENDING.read_text())["seen"]), 1)
        self.assertFalse(watcher.ALERT.exists())

    def test_stale_article_guard_is_unchanged(self):
        watcher.STATE.write_text(json.dumps({
            "initialized": True, "last_checked_kst": "2026-10-11T19:00:00+09:00", "seen": {},
        }))
        rss = ('<rss><channel><item><title>리벨리온 코난테크놀로지 국산 NPU 협력</title>'
               '<link>https://publisher.example/old</link><pubDate>Mon, 05 Oct 2026 00:00:00 GMT</pubDate>'
               '</item></channel></rss>')
        with mock.patch.object(watcher, "collect_official", return_value=[]), \
             mock.patch.object(watcher, "fetch_text", return_value=rss), \
             mock.patch.object(watcher, "resolve_original_url") as resolve, \
             contextlib.redirect_stdout(io.StringIO()):
            watcher.main()
        self.assertFalse(watcher.ALERT.exists())
        resolve.assert_not_called()
        seen = json.loads(watcher.PENDING.read_text())["seen"]
        self.assertTrue(next(iter(seen.values()))["suppressed_stale"])
        self.assertIn("부분 조회 · 일부 원천 미확인", watcher.STATUS.read_text())

    def test_cadence_skip_has_explicit_unchecked_artifact(self):
        workflow = pathlib.Path(__file__).resolve().parents[1] / ".github/workflows/rebellions-partner-watch-telegram.yml"
        text = workflow.read_text()
        source = textwrap.dedent(text.split("python3 - <<'PY'\n", 1)[1].split("          PY", 1)[0])
        (self.root / "data").mkdir()
        (self.root / "data/rebellions_partner_watch_state.json").write_text(json.dumps({
            "last_checked_kst": watcher.now_kst().isoformat(),
        }))
        old_cwd = pathlib.Path.cwd()
        try:
            os.chdir(self.root)
            with mock.patch.dict(os.environ, {"GITHUB_EVENT_NAME": "workflow_run", "GITHUB_OUTPUT": str(self.root / "github_output")}), \
                 contextlib.redirect_stdout(io.StringIO()):
                exec(compile(source, "cadence-workflow", "exec"), {})
        finally:
            os.chdir(old_cwd)
        health = json.loads((self.root / "out/rebellions_partner_watch_source_health.json").read_text())
        self.assertFalse(health["collection_attempted"])
        self.assertEqual(health["outcome"], "skipped_recent_check")
        self.assertEqual((self.root / "github_output").read_text(), "run=false\n")
        self.assertIn("원천 건강 상태: 확인하지 않음", (self.root / "out/rebellions_partner_watch_status.md").read_text())

    def test_review_publication_cannot_activate_production(self):
        workflow = pathlib.Path(__file__).resolve().parents[1] / ".github/workflows/rebellions-partner-watch-telegram.yml"
        text = workflow.read_text()
        triggers = text.split("permissions:", 1)[0]
        self.assertIn("  push:\n    branches: [main]\n", triggers)
        self.assertIn("  pull_request:\n    branches: [main]\n", triggers)
        self.assertIn("group: rebellions-partner-watch-telegram${{ github.event_name == 'pull_request' && format('-pr-{0}', github.event.pull_request.number) || '' }}", text)
        regression = text.split("  offline-regressions:\n", 1)[1].split("  monitor:\n", 1)[0]
        self.assertIn("if: github.event_name == 'pull_request'", regression)
        self.assertIn("    permissions:\n      contents: read\n", regression)
        self.assertIn("persist-credentials: false", regression)
        self.assertNotIn("ref: main", regression)
        self.assertNotIn("secrets.", regression)
        self.assertNotIn("sendMessage", regression)
        self.assertIn("python -m unittest discover", regression)
        monitor_guard = text.split("  monitor:\n", 1)[1].splitlines()[0]
        self.assertIn("github.event_name != 'pull_request'", monitor_guard)
        self.assertIn("github.event_name != 'push' || github.ref == 'refs/heads/main'", monitor_guard)


class RebellionsDeliveryAndForumTests(unittest.TestCase):
    def test_taiwan_forum_is_not_navercloud_contract(self):
        a = "퓨리오사AI·리벨리온·네이버클라우드…대만과 AI 협력판 키운다 - 중소기업투데이"
        b = "한·대만 제50차 경제협력위원회, 리벨리온 AI 반도체 공급망 협력 논의"
        self.assertEqual(watcher.event_signature(a), watcher.event_signature(b))
        self.assertEqual(watcher.material_stage(a), 0)
        self.assertIn("계약 미확정", watcher.classify(a))
        self.assertTrue(watcher.domestic_candidate(b))
        c = "리벨리온, 네이버클라우드와 대만 AI 서버 공급계약 체결"
        self.assertNotEqual(watcher.event_signature(a), watcher.event_signature(c))

    def test_all_matching_stages_checked_and_new_quantity_distinct(self):
        now = dt.datetime(2026, 12, 2, 16, tzinfo=ZoneInfo("Asia/Seoul"))
        def p(title):
            return {"title": title, "url": "https://example.com/" + str(len(title)),
                    "alerted": True, "first_seen_kst": now.isoformat()}
        old = p("리벨리온 SKT 리벨100 협력")
        high = p("리벨리온 SKT 리벨100 서버 40대 공급")
        item = {"title": "SKT에 '리벨' 칩 서버 40대 공급 리벨리온", "url": "https://example.com/new", "summary": ""}
        self.assertEqual(watcher.material_stage(item["title"]), 5)
        self.assertEqual(watcher.event_signature(item["title"]), watcher.event_signature(high["title"]))
        self.assertTrue(watcher.find_duplicate_event(item, {"old": old, "high": high}, now))
        item["title"] = "리벨리온 SKT 리벨100 서버 80대 공급"
        self.assertIsNone(watcher.find_duplicate_event(item, {"old": old, "high": high}, now))

    def test_unrelated_defense_company_excluded(self):
        self.assertFalse(watcher.relevant("한화시스템, 리벨리온 인더스트리즈에 레이다 공급"))

    def test_delivery_state_and_interrupted_attempt(self):
        from scripts import rebellions_partner_delivery as d
        state = {"seen": {"k": {"pending_alert": True}},
                 "delivery_batches": {"b": {"keys": ["k"], "body": "a", "status": "queued"}}}
        state = d.claim(state, "b", "1:1")
        self.assertEqual(state["delivery_batches"]["b"]["status"], "attempting")
        self.assertFalse(state["seen"]["k"].get("alerted", False))
        d.recover_interrupted(state, "2:1")
        self.assertEqual(state["delivery_batches"]["b"]["status"], "uncertain")
        self.assertFalse(d.due(state["delivery_batches"]["b"], d.now()))
        self.assertFalse(state["seen"]["k"].get("alerted", False))
        d.batch_status(state, "b", "confirmed", receipt={"message_id": 611})
        self.assertTrue(state["seen"]["k"]["alerted"])
        self.assertEqual(state["seen"]["k"]["delivery_receipt"]["message_id"], 611)

    def test_telegram_ack_requires_message_and_expected_chat(self):
        from scripts import rebellions_partner_delivery as d
        valid = {"ok": True, "result": {"message_id": 42, "chat": {"id": 10}}}
        self.assertEqual(d.outcome(valid, 10), ("confirmed", {"message_id": 42}))
        self.assertEqual(d.outcome(valid, 99)[0], "uncertain")
        self.assertEqual(d.outcome({"ok": True, "result": {}}, 10)[0], "uncertain")
        self.assertEqual(d.outcome({"ok": False, "error_code": 429, "parameters": {"retry_after": 60}}, 10),
                         ("queued", {"error_code": 429, "retry_after": 60}))
        self.assertEqual(d.outcome({"ok": False, "error_code": 400}, 10)[0], "rejected")
        self.assertEqual(d.outcome({"ok": False, "error_code": 502}, 10)[0], "uncertain")
        request = mock.Mock(side_effect=TimeoutError())
        self.assertEqual(d.send_once({"body": "a"}, "unused", "10", 10, request)[0], "uncertain")
        request.assert_called_once()

    def test_prepare_refuses_stale_state_and_is_idempotent(self):
        from scripts import rebellions_partner_delivery as d
        remote = {"seen": {"old": {"alerted": True}}, "initialized": True}
        pending = {**remote, "_scan_base_hash": d.state_digest(remote),
                   "last_scan_transaction": "scan1", "delivery_batches": {}}
        result = d.prepare_state(remote, pending)
        self.assertNotIn("_scan_base_hash", result)
        self.assertEqual(d.prepare_state(result, pending), result)
        with self.assertRaises(RuntimeError):
            d.prepare_state({**remote, "last_checked_kst": "newer"}, pending)


    def test_official_pagination_ends_only_with_matching_count_and_links(self):
        import scripts.rebellions_partner_watch as m
        url = "https://kr.rebellions.ai/company/newsroom/"
        articles = [url + "article-" + str(i) for i in range(12)]
        body = '<div>82 Articles</div><a href="/company/newsroom/page/2/">2</a><a href="/company/newsroom/page/7/">7</a>'
        soup = m.BeautifulSoup(body, "html.parser")
        self.assertEqual(m.official_page_count(soup, articles, url), 7)
        bad = m.BeautifulSoup('<div>82 Articles</div><a href="/company/newsroom/page/3/">3</a>', "html.parser")
        self.assertIsNone(m.official_page_count(bad, articles, url))
        no_count = m.BeautifulSoup('<a href="/company/newsroom/page/7/">7</a>', "html.parser")
        self.assertIsNone(m.official_page_count(no_count, articles, url))



COHORT = json.loads(r'''[
  {
    "batch": 649,
    "title": "SKT, 인프라·서비스에 리벨리온 최신 NPU 서버 도입…소버린 AI 강화 - 전자신문",
    "summary": "SKT, 인프라·서비스에 리벨리온 최신 NPU 서버 도입…소버린 AI 강화 전자신문",
    "published_kst": "2026-12-08T09:07+09:00",
    "first_seen_kst": "2026-12-08T09:13:16+09:00"
  },
  {
    "batch": 649,
    "title": "SKT, AI 데이터센터에 리벨리온 추론 서버 40대 도입 - 지디넷코리아",
    "summary": "SKT, AI 데이터센터에 리벨리온 추론 서버 40대 도입 지디넷코리아",
    "published_kst": "2026-12-08T09:06+09:00",
    "first_seen_kst": "2026-12-08T09:13:16+09:00"
  },
  {
    "batch": 650,
    "title": "SKT, 리벨리온 2세대 NPU 탑재 AI 추론용 '리벨서버' 40대 도입…'모두의 AI' 일부 적용 - 컨슈머타임스",
    "summary": "SKT, 리벨리온 2세대 NPU 탑재 AI 추론용 '리벨서버' 40대 도입…'모두의 AI' 일부 적용 컨슈머타임스",
    "published_kst": "2026-12-08T09:24+09:00",
    "first_seen_kst": "2026-12-08T09:56:13+09:00"
  },
  {
    "batch": 650,
    "title": "SK텔레콤, 리벨리온 추론 서버 40대 도입…‘모두의 AI’ 등 AI 추론에 적용 - 라이센스뉴스",
    "summary": "SK텔레콤, 리벨리온 추론 서버 40대 도입…‘모두의 AI’ 등 AI 추론에 적용 라이센스뉴스",
    "published_kst": "2026-12-08T09:17+09:00",
    "first_seen_kst": "2026-12-08T09:56:13+09:00"
  },
  {
    "batch": 654,
    "title": "SKT, AIDC에 리벨리온 국산 NPU 도입…'모두의 AI' 적용 - MTN 머니투데이방송",
    "summary": "SKT, AIDC에 리벨리온 국산 NPU 도입…'모두의 AI' 적용 MTN 머니투데이방송",
    "published_kst": "2026-12-08T11:15+09:00",
    "first_seen_kst": "2026-12-08T11:47:04+09:00"
  },
  {
    "batch": 656,
    "title": "SKT, AI 데이터센터에 리벨리온 2세대 NPU 서버 ‘리벨서버’ 40대 도입 - 직썰",
    "summary": "SKT, AI 데이터센터에 리벨리온 2세대 NPU 서버 ‘리벨서버’ 40대 도입 직썰",
    "published_kst": "2026-12-08T13:55+09:00",
    "first_seen_kst": "2026-12-08T16:24:53+09:00"
  }
]''')

def item(i):
    return dict(COHORT[i], url=f"https://publisher{i}.example/article",
                official=False, alerted=False)

class SKTDeploymentReplay(unittest.TestCase):
    def test_same_run_pending_and_later_confirmed(self):
        first=item(0)
        now=dt.datetime.fromisoformat(first["first_seen_kst"])
        prior={"first":dict(first,pending_alert=True)}
        self.assertIsNotNone(watcher.find_duplicate_event(item(1),prior,now))
        prior={"first":dict(first,alerted=True)}
        for i in range(2,6):
            with self.subTest(i=i):
                self.assertIsNotNone(watcher.find_duplicate_event(item(i),prior,dt.datetime.fromisoformat(item(i)["first_seen_kst"])))

    def test_publication_order_does_not_change_the_single_event(self):
        for i in range(6):
            now=dt.datetime.fromisoformat(item(5)["first_seen_kst"])
            prior={"first":dict(item(i),pending_alert=True)}
            for j in range(6):
                if i != j:
                    self.assertIsNotNone(watcher.find_duplicate_event(item(j),prior,now),(i,j))

    def test_new_order_milestone_or_separate_project_is_not_suppressed(self):
        prior={"first":dict(item(0),alerted=True)}
        now=dt.datetime.fromisoformat(item(5)["first_seen_kst"])
        for title in (
            "SKT, 리벨리온 리벨서버 80대 추가 도입 계약 체결",
            "SKT, 리벨리온 리벨서버 40대 추가 도입 계약 체결",
            "SKT, 리벨리온 리벨서버 40대 도입 계약금액 처음 공개",
            "SKT, 리벨리온 리벨서버 40대 도입 후 실제 가동 개시",
            "SKT·엔비디아·리벨리온 차세대 R200 NVLink 공동개발",
            "SKT, 리벨리온 별도 의료센터 추론 서버 70대 도입",
        ):
            with self.subTest(title=title):
                self.assertIsNone(watcher.find_duplicate_event(dict(item(2),url="https://new.example",title=title,summary=title),prior,now))
        official=dict(item(0),title="SKT 보도자료",summary="",url="https://news.sktelecom.com/233655",official=True,pending_alert=True)
        self.assertIsNotNone(watcher.find_duplicate_event(item(5),{"official":official},now))


class SamsungInvestmentPhaseReplay(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime.fromisoformat("2026-12-13T16:12:00+09:00")
        self.titles = [
            "[단독] 삼성전자, 리벨리온에 2억 달러 투자한다 - 서울경제",
            "삼성전자, 국내 AI반도체 설계기업 리벨리온에 지분 투자 검토 - 연합뉴스",
            "삼성전자, 토종 AI 반도체 리벨리온에 3000억 투자 추진 - 뉴스1",
            "삼성전자, 리벨리온에 2655억 원 지분 투자 - Traders Union",
            "삼성전자, 토종 AI반도체 리벨리온에 3천억 베팅…지분 투자 세부 조건 조율 - 연합인포맥스",
        ]

    def item(self, title, url="https://example.test/next", **extra):
        return {"title": title, "summary": "", "url": url, "published_kst": "2026-12-13T14:29+09:00",
                "first_seen_kst": self.now.isoformat(), **extra}

    def test_actual_headlines_are_same_negotiation_not_funding(self):
        for title in self.titles:
            with self.subTest(title=title):
                self.assertEqual(watcher.samsung_investment_phase(title), ("negotiation", 2))
                self.assertEqual(watcher.event_signature(title), "samsung_scf|capital|equity")
                self.assertEqual(watcher.material_stage(title), 2)
                self.assertIn("납입 미확인", watcher.classify(title))
                self.assertTrue(watcher.domestic_candidate(title))
        self.assertTrue(watcher.samsung_source_allowed("https://www.yna.co.kr"))
        self.assertFalse(watcher.samsung_source_allowed("https://tradersunion.com"))
        self.assertFalse(watcher.samsung_source_allowed("https://sedaily.com.evil.test"))

    def test_repeated_media_and_prior_legacy_stage_five_are_one_event(self):
        a = self.item(self.titles[0], "https://example.test/a", alerted=True, material_stage=5,
                      event_signature="samsung|capital|equity")
        for title in self.titles[1:]:
            self.assertEqual(watcher.find_duplicate_event(self.item(title), {"a": a}, self.now),
                             "same_event:samsung_scf|capital|equity")

    def test_contract_and_payment_are_new_milestones(self):
        a = self.item(self.titles[0], "https://example.test/a", alerted=True)
        signed = self.item("삼성전자, 리벨리온 지분 투자계약 체결")
        paid = self.item("삼성전자, 리벨리온 투자금 납입 완료")
        self.assertEqual(watcher.material_stage(signed["title"]), 4)
        self.assertEqual(watcher.material_stage(paid["title"]), 5)
        self.assertIsNone(watcher.find_duplicate_event(signed, {"a": a}, self.now))
        self.assertIsNone(watcher.find_duplicate_event(paid, {"a": a, "s": dict(signed, alerted=True)}, self.now))
        self.assertIsNotNone(watcher.find_duplicate_event(self.item(self.titles[1]), {"a": a, "s": dict(signed, alerted=True)}, self.now))

    def test_ambiguous_or_future_language_cannot_upgrade(self):
        title = "삼성전자, 리벨리온 지분 투자계약 체결"
        self.assertEqual(watcher.material_stage(title, "세부 조건 협상 중, 실제 계약 체결은 예정"), 2)
        self.assertEqual(watcher.material_stage("삼성전자, 리벨리온 투자금 납입 완료 예정"), 2)
        self.assertFalse(watcher.domestic_candidate("특징주 삼성전자 리벨리온 지분 투자 기대감"))
        self.assertIsNone(watcher.samsung_investment_phase("리벨리온 삼성증권 삼성벤처투자 시리즈C 투자 참여"))

    def test_signed_agreement_with_future_payment_remains_signed(self):
        title = "삼성전자, 리벨리온 지분 투자계약 체결…2027년 1분기 납입 예정"
        self.assertEqual(watcher.material_stage(title), 4)
        self.assertEqual(watcher.samsung_investment_phase("삼성전자, 리벨리온 투자설 부인"), ("cancelled", 3))
        self.assertIsNone(watcher.samsung_investment_phase("삼성전자·리벨리온 AI 반도체 협력…업계 투자 확대"))
        self.assertTrue(watcher.relevant("Samsung Electronics considers equity investment in Rebellions"))

    def test_body_downgrades_overstated_headline_and_keeps_unavailable_explicit(self):
        title = "삼성전자, 리벨리온 지분 투자계약 체결"
        article = self.item(title, "https://www.sedaily.com/article/example", official=False)
        body = '<article><p>삼성전자는 리벨리온 지분 투자를 검토하고 있다. 양사는 세부 조건 협상 중으로 계약 체결은 예정돼 있고 아직 조건은 정해지지 않았다.</p><p>투자 시기와 방식은 당사자들의 합의에 따라 달라질 수 있다.</p></article>'
        with mock.patch.object(watcher, "resolve_original_url", return_value=article["url"]), mock.patch.object(watcher, "fetch_text", return_value=body):
            revised = watcher.review_samsung_article(article)
        self.assertEqual(watcher.material_stage(revised["title"], revised["summary"]), 2)
        self.assertIn("단계 하향", revised["capital_body_status"])
        with mock.patch.object(watcher, "resolve_original_url", return_value=article["url"]), mock.patch.object(watcher, "fetch_text", side_effect=OSError()):
            revised = watcher.review_samsung_article(article)
        self.assertIn("본문 미확인", revised["capital_body_status"])
        self.assertEqual(watcher.material_stage(revised["title"], revised["summary"]), 4)

    def test_round_identity_preserves_later_real_step_and_distinct_round(self):
        a = self.item(self.titles[0], "https://example.test/a", alerted=True)
        later = dt.datetime.fromisoformat("2027-02-10T16:00:00+09:00")
        replay = self.item("삼성전자, 리벨리온 2억 달러 투자 추진", published_kst=later.isoformat())
        self.assertIsNotNone(watcher.find_duplicate_event(replay, {"a": a}, later))
        paid = self.item("삼성전자, 리벨리온 2억 달러 투자금 납입 완료", published_kst=later.isoformat())
        self.assertIsNone(watcher.find_duplicate_event(paid, {"a": a}, later))
        different = self.item("삼성전자, 리벨리온 별도 신규 투자계약 체결", published_kst=later.isoformat())
        self.assertIsNone(watcher.find_duplicate_event(different, {"a": a}, later))

    def test_in_place_stage_progression_and_official_confirmation(self):
        a = self.item(self.titles[0], "https://example.test/same", alerted=True)
        same_title = self.item(self.titles[0], "https://example.test/same",
                               summary="삼성전자 리벨리온 지분 투자계약 체결")
        self.assertNotEqual(watcher.samsung_candidate_key(a), watcher.samsung_candidate_key(same_title))
        self.assertIsNone(watcher.find_duplicate_event(same_title, {"a": a}, self.now))
        previous = dict(same_title, alerted=True, official=False)
        official = dict(same_title, official=True, url="https://rebellions.ai/newsroom/contract/")
        self.assertIsNone(watcher.find_duplicate_event(official, {"p": previous}, self.now))

    def test_existing_704_delivery_is_preserved_while_stage_corrected(self):
        receipt = {"message_id": 704, "run_id": "49076246214"}
        seen = {"d897626a5b327c27e0af2dc8": self.item(self.titles[0], "https://example.test/original", alerted=True,
                material_stage=5, delivery_status="confirmed", delivery_receipt=receipt)}
        watcher.reconcile_samsung_dec13(seen)
        record = next(iter(seen.values()))
        self.assertEqual(record["material_stage"], 2)
        self.assertEqual(record["original_material_stage"], 5)
        self.assertEqual(record["delivery_receipt"], receipt)
        self.assertTrue(record["alerted"])
        self.assertEqual(record["delivery_status"], "confirmed")
        self.assertEqual(watcher.find_duplicate_event(self.item(self.titles[1]), seen, self.now),
                         "same_event:samsung_scf|capital|equity")

    def test_rss_admission_filters_untrusted_copies_not_verified_negotiations(self):
        rss = ('<rss><channel><item><title>삼성전자, 리벨리온에 지분 투자 검토</title>'
               '<link>https://example.test/1</link><source url="https://www.yna.co.kr">연합뉴스</source>'
               '<pubDate>Sun, 13 Dec 2026 05:19:00 GMT</pubDate></item>'
               '<item><title>삼성전자, 리벨리온에 2655억 원 지분 투자</title>'
               '<link>https://example.test/2</link><source url="https://tradersunion.com">Traders Union</source>'
               '</item></channel></rss>')
        watcher.reset_fetch_stats()
        with mock.patch.object(watcher, "fetch_text", return_value=rss):
            got = watcher.collect_google_news()
        self.assertEqual(len(got), len(watcher.GOOGLE_QUERIES))
        self.assertTrue(all(x["source"] == "연합뉴스" for x in got))



class RebellionsCurrencyTests(unittest.TestCase):
    def setUp(self):
        self.fx = watcher.currency
        self.guard = self.fx.guard
        self.sample = "[단독] 삼성전자, 리벨리온에 2억 달러 투자한다 - 서울경제"
        self.basis = "2026-12-11 일일 기준 · test source · 조회 2026-12-13 16:30 KST · 교차검증"
        self.now = dt.datetime.fromisoformat("2026-12-13T16:30:00+09:00")

    def rate(self, code):
        return ({"USD": 1327.7, "EUR": 1430.8, "JPY": 8.2226, "TWD": 42.0}[code], self.basis)

    def test_actual_samsung_title_immediate_krw_and_rate_basis(self):
        with mock.patch.object(self.guard, "_rate", side_effect=self.rate):
            display, basis = self.fx.title_and_basis(self.sample)
        self.assertIn("2억 달러(약 2,655억원)", display)
        self.assertIn("2026-12-11", basis)
        self.assertIn("1,327.7000원", basis)
        self.assertIn("2억 달러 투자한다", self.sample)
        self.fx.validate_alert(display + "\n- 환율 기준: " + basis)

    def test_other_currency_and_common_headline_spellings(self):
        with mock.patch.object(self.guard, "_rate", side_effect=self.rate):
            for raw, token in (("2억불 투자", "달러(약 2,655억원)"),
                               ("200 million dollars", "USD(약 2,655억원)"),
                               ("$200 million", "$200 million(약 2,655억원)"),
                               ("2억유로", "2억유로(약 2,862억원)"),
                               ("100억엔", "100억엔(약 822억원)"),
                               ("50억대만달러", "50억대만달러(약 2,100억원)")):
                with self.subTest(raw=raw):
                    rendered = self.fx.convert_visible(raw)
                    self.assertIn(token, rendered)
                    self.fx.validate_alert(rendered)

    def test_already_paired_and_non_currency_keep_content_without_query(self):
        for raw in ("2억 달러(약 2,655억원)", "SKT 리벨서버 40대 도입",
                    "12/13 엔비디아 협력 3,000억원"):
            with self.subTest(raw=raw), mock.patch.object(self.guard, "_rate", side_effect=AssertionError("unexpected FX request")):
                self.assertEqual(self.fx.convert_visible(raw), raw)

    def test_sender_validation_rejects_unpaired_and_keeps_opaque_url(self):
        raw = '<a href="https://news.google.com/rss/articles/CBMiSGd0abcdUSD9999?oc=5">기사</a>'
        self.fx.validate_alert(raw)
        with self.assertRaises(RuntimeError):
            self.fx.validate_alert(self.sample + "\n" + raw)
        with mock.patch.object(self.guard, "_rate", side_effect=self.rate):
            rendered = self.fx.convert_visible(self.sample + "\n" + raw)
        self.assertIn(raw, rendered)
        self.fx.validate_alert(rendered)

    def test_fx_failure_keeps_candidate_and_retry_generates_only_one_batch(self):
        from scripts import rebellions_partner_delivery as delivery
        with tempfile.TemporaryDirectory() as root, contextlib.ExitStack() as stack:
            root = pathlib.Path(root)
            for name, filename in (("STATE", "state.json"), ("PENDING", "pending.json"),
                                   ("ALERT", "alert.md"), ("STATUS", "status.md"),
                                   ("SOURCE_HEALTH", "source_health.json")):
                stack.enter_context(mock.patch.object(watcher, name, root / filename))
            article = {"title": self.sample, "summary": self.sample, "source": "서울경제",
                       "url": "https://www.sedaily.com/article/example", "official": False,
                       "published_kst": "2026-12-13T14:29:00+09:00"}
            def official():
                watcher.FETCH_STATS.update(official_ok=7, official_content_ok=7, official_expected=7)
                return []
            def news():
                watcher.FETCH_STATS["google_ok"] = len(watcher.GOOGLE_QUERIES)
                return [dict(article)]
            stack.enter_context(mock.patch.object(watcher, "collect_official", side_effect=official))
            stack.enter_context(mock.patch.object(watcher, "collect_google_news", side_effect=news))
            stack.enter_context(mock.patch.object(watcher, "now_kst", return_value=self.now))
            stack.enter_context(mock.patch.object(watcher, "resolve_original_url", side_effect=lambda url: url))
            watcher.STATE.write_text(json.dumps({"initialized": True, "seen": {},
                "last_checked_kst": "2026-12-13T14:00:00+09:00"}), encoding="utf-8")
            with mock.patch.object(self.guard, "_rate", return_value=(None, "unavailable")):
                watcher.main()
            first = json.loads(watcher.PENDING.read_text())
            self.assertEqual(first["fx_deferred_count"], 1)
            self.assertEqual(len(first["deferred"]), 1)
            self.assertEqual(first["seen"], {})
            self.assertEqual(first["delivery_batches"], {})
            self.assertFalse(watcher.ALERT.exists())
            persisted = delivery.prepare_state(json.loads(watcher.STATE.read_text()), first)
            watcher.STATE.write_text(json.dumps(persisted), encoding="utf-8")
            # The RSS item may disappear before exchange rates recover.
            with mock.patch.object(watcher, "collect_google_news", side_effect=lambda: (watcher.FETCH_STATS.update(google_ok=6) or [])), \
                 mock.patch.object(self.guard, "_rate", side_effect=self.rate):
                watcher.main()
            second = json.loads(watcher.PENDING.read_text())
            self.assertEqual(second["deferred"], {})
            self.assertEqual(second["fx_deferred_count"], 0)
            self.assertEqual(len(second["delivery_batches"]), 1)
            batch = next(iter(second["delivery_batches"].values()))
            self.assertEqual(batch["status"], "queued")
            self.assertIn("2억 달러(약 2,655억원)", batch["body"])
            self.assertIn("환율 기준:", batch["body"])
            entry = next(iter(second["seen"].values()))
            self.assertEqual(entry["title"], self.sample)
            self.assertFalse(entry.get("alerted", False))
            self.fx.validate_alert(batch["body"])
            watcher.STATE.write_text(json.dumps(delivery.prepare_state(persisted, second)), encoding="utf-8")
            with mock.patch.object(self.guard, "_rate", side_effect=AssertionError("duplicate must not request FX")):
                watcher.main()
            third = json.loads(watcher.PENDING.read_text())
            self.assertFalse(watcher.ALERT.exists())
            self.assertEqual(len(third["delivery_batches"]), 1)

    def test_queued_invalid_fx_is_not_claimed_or_sent(self):
        from scripts import rebellions_partner_delivery as delivery
        state = {"seen": {"k": {"pending_alert": True}},
                 "delivery_batches": {"b": {"status": "queued", "keys": ["k"], "body": self.sample}}}
        def api(method, token, fields=None):
            if method == "getMe":
                return {"ok": True, "result": {"username": "test_bot"}}
            if method == "getChat":
                return {"ok": True, "result": {"id": 10}}
            raise AssertionError("sendMessage forbidden")
        with mock.patch.object(delivery, "load", return_value=state), \
             mock.patch.object(delivery, "persist", side_effect=AssertionError("must not claim or save")), \
             mock.patch.object(delivery, "api", side_effect=api), \
             mock.patch.object(delivery, "send_once", side_effect=AssertionError("must not send")), \
             mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "fixture", "TELEGRAM_CHAT_ID": "10",
                                         "EXPECTED_TELEGRAM_BOT_USERNAME": "test_bot"}), \
             mock.patch.object(self.guard, "_rate", return_value=(None, "unavailable")):
            delivery.deliver()
        self.assertEqual(state["delivery_batches"]["b"]["status"], "queued")
        self.assertFalse(state["seen"]["k"].get("alerted", False))




class RebellionsPublicAXConferenceRegression(unittest.TestCase):
    HEADLINES = (
        '[현장] 박성현 리벨리온 대표 "국산 NPU 대규모 상용화까지 단 한 발자국" - 파이낸셜포스트',
        '[현장] 박성현 리벨리온 대표 "국산 NPU 대규모 상용화까지 단 한 발자국" By FinancialPost - Investing.com 한국어',
        '리벨리온, 공공 AX 공략… “국산 NPU 상용화 한 발짝” - 동아일보',
        '리벨리온, 국산 AI 반도체 대규모 상용화 눈앞…공공 넘어 민간·해외 시장 공략 - 중앙이코노미뉴스',
    )

    def setUp(self):
        self.now = dt.datetime.fromisoformat("2026-12-15T16:42:22+09:00")

    def item(self, title, n, day="2026-12-15"):
        return {"title": title, "summary": title, "url": f"https://publisher.example/{n}",
                "published_kst": f"{day}T14:44:00+09:00"}

    def prior(self, title=None, pending=False):
        return dict(self.item(title or self.HEADLINES[0], 0),
                    first_seen_kst="2026-12-15T15:15:36+09:00",
                    event_signature=None, material_stage=4,
                    alerted=not pending, pending_alert=pending)

    def test_original_and_explicit_syndication_share_title(self):
        self.assertEqual(norm_title(self.HEADLINES[0]), norm_title(self.HEADLINES[1]))
        self.assertEqual(find_duplicate_event(self.item(self.HEADLINES[1], 1),
                                             {"old": self.prior()}, self.now), "same_title")

    def test_four_real_headlines_replay_as_one_event_not_commercialization(self):
        seen = {}
        emitted = []
        for n, title in enumerate(self.HEADLINES):
            item = self.item(title, n)
            self.assertEqual(material_stage(title, title), 0)
            self.assertEqual(classify(title, title), "상용화 전망·행사 발표(계약 미확정)")
            if not find_duplicate_event(item, seen, self.now):
                emitted.append(title)
                seen[str(n)] = self.prior(title, pending=True)
        self.assertEqual(emitted, [self.HEADLINES[0]])

    def test_legacy_confirmed_record_and_named_event_next_day_are_deduped(self):
        for title in self.HEADLINES[2:] + (
            "리벨리온, 첫 공공 AX 컨퍼런스 K-AI Day 2026 개최…국산 NPU 확산",
            "리벨리온, 첫 공공부문 K-AI 데이 2026 개최",
        ):
            with self.subTest(title=title):
                item = self.item(title, 2, "2026-12-16")
                result = find_duplicate_event(item, {"old": self.prior()},
                                              self.now + dt.timedelta(days=1))
                self.assertEqual(result, "same_event:forum|rebellions|public_ax|2026-12-15")

    def test_actual_new_orders_deployments_and_validation_not_suppressed(self):
        for title in (
            "리벨리온 K-AI Day서 한국전력 NPU 100대 신규 수주",
            "리벨리온 K-AI Day서 SKT 리벨서버 80대 추가 도입",
            "리벨리온 K-AI Day서 신규 고객 NPU 공급계약 체결",
            "리벨리온 K-AI Day서 공공 AX NPU 실증 완료",
            "리벨리온 K-AI Day서 국산 NPU 상용화 개시",
        ):
            with self.subTest(title=title):
                self.assertFalse(watcher.public_ax_outlook(title))
                self.assertNotEqual(event_signature(title), "forum|rebellions|public_ax")
                self.assertIsNone(find_duplicate_event(self.item(title, 3),
                                                       {"old": self.prior()}, self.now))

    def test_distinct_later_conference_not_suppressed_by_generic_window(self):
        title = "리벨리온, 새 공공 AX 컨퍼런스 K-AI Day 개최…국산 NPU 확산"
        self.assertIsNone(find_duplicate_event(self.item(title, 4, "2026-12-22"),
                                              {"old": self.prior()},
                                              self.now + dt.timedelta(days=7)))



class RebellionsQuantifiedDeploymentRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime.fromisoformat("2026-12-15T16:55:00+09:00")
        self.state = {"initialized": True, "bootstrap_kst": "2026-08-24T21:32:19+09:00",
                      "last_checked_kst": "2026-12-15T16:42:22+09:00", "seen": {},
                      "delivery_batches": {}}
        self.article = "<html>2026.12.10 리벨리온 시범사업 17개 변전소 358대 96장 48장 182억원</html>"
        self.official = "<html>2026-12-10 리벨리온 명지녹산 144장 내년 2월</html>"

    def test_quantified_headline_without_deal_verb_is_admitted(self):
        title = watcher.DEC10_DEPLOYMENT_TITLE
        self.assertTrue(watcher.relevant(title))
        self.assertTrue(domestic_candidate(title))
        self.assertEqual(material_stage(title), 2)
        self.assertEqual(classify(title), "도입 현황 보도(시범·계약 단계 별도 확인)")
        self.assertFalse(watcher.quantified_public_deployment("리벨리온 한전 변전소 17곳에 국산 NPU 도입 검토"))

    def test_same_project_new_site_count_is_material_but_same_count_is_not(self):
        title = watcher.DEC10_DEPLOYMENT_TITLE
        old = {"title": title, "url": "https://publisher.example/old",
               "first_seen_kst": self.now.isoformat(), "alerted": True}
        new = {"title": "리벨리온 한전 변전소 20곳에 국산 NPU", "url": "https://publisher.example/new"}
        copy = {"title": "리벨리온 한전 변전소 17곳에 국산 NPU 현장", "url": "https://publisher.example/copy"}
        self.assertIsNone(find_duplicate_event(new, {"old": old}, self.now))
        self.assertTrue(find_duplicate_event(copy, {"old": old}, self.now).startswith("same_event:"))

    def test_two_sources_required_and_existing_delivery_never_recovered(self):
        with mock.patch.object(watcher, "fetch_text", side_effect=[self.article, self.official]):
            result = watcher.recover_dec10_deployment(self.state, self.now)
        self.assertEqual(result["published_kst"], watcher.DEC10_PUBLISHED)
        self.assertEqual(result["url"], watcher.DEC10_DEPLOYMENT_URL)
        self.assertIn("96장", " ".join(result["recovery_details"]))
        self.assertIn("144장", " ".join(result["recovery_details"]))
        with mock.patch.object(watcher, "fetch_text", side_effect=[self.article, "<html>no verified facts</html>"]):
            self.assertIsNone(watcher.recover_dec10_deployment(self.state, self.now))
        with mock.patch.object(watcher, "fetch_text", side_effect=OSError("offline")):
            self.assertIsNone(watcher.recover_dec10_deployment(self.state, self.now))
        self.state["delivery_batches"]["prior"] = {"status": "uncertain",
            "body": "17개 변전소 CCTV 358대 리벨리온 NPU 96장"}
        with mock.patch.object(watcher, "fetch_text", side_effect=AssertionError("must not retry uncertain")):
            self.assertIsNone(watcher.recover_dec10_deployment(self.state, self.now))

    def test_recovery_uses_original_date_and_queue_then_no_resend(self):
        from scripts import rebellions_partner_delivery as delivery
        with tempfile.TemporaryDirectory() as root, contextlib.ExitStack() as stack:
            root = pathlib.Path(root)
            for name, filename in (("STATE", "state.json"), ("PENDING", "pending.json"),
                                   ("ALERT", "alert.md"), ("STATUS", "status.md"),
                                   ("SOURCE_HEALTH", "source_health.json")):
                stack.enter_context(mock.patch.object(watcher, name, root / filename))
            def official():
                watcher.FETCH_STATS.update(official_ok=7, official_content_ok=7, official_expected=7)
                return []
            def news():
                watcher.FETCH_STATS["google_ok"] = len(watcher.GOOGLE_QUERIES)
                return []
            stack.enter_context(mock.patch.object(watcher, "collect_official", side_effect=official))
            stack.enter_context(mock.patch.object(watcher, "collect_google_news", side_effect=news))
            stack.enter_context(mock.patch.object(watcher, "now_kst", return_value=self.now))
            watcher.STATE.write_text(json.dumps(self.state), encoding="utf-8")
            with mock.patch.object(watcher, "fetch_text", side_effect=[self.article, self.official]):
                watcher.main()
            pending = json.loads(watcher.PENDING.read_text())
            batch = next(iter(pending["delivery_batches"].values()))
            self.assertEqual(batch["status"], "queued")
            self.assertIn("누락 복구", batch["body"])
            self.assertIn("2026-12-10T17:57:00+09:00", batch["body"])
            self.assertIn("개별 계약액·납품 완료 미확인", batch["body"])
            self.assertIn(watcher.DEC10_OFFICIAL_URL, batch["body"])
            saved = delivery.prepare_state(self.state, pending)
            watcher.STATE.write_text(json.dumps(saved), encoding="utf-8")
            with mock.patch.object(watcher, "fetch_text", side_effect=AssertionError("must not regenerate existing recovery")):
                watcher.main()
            again = json.loads(watcher.PENDING.read_text())
            self.assertEqual(len(again["delivery_batches"]), 1)
            self.assertFalse(watcher.ALERT.exists())

    def test_strategy_commentary_is_not_new_signed_investment_or_order(self):
        for title in (
            "‘학습’에서 ‘추론 비용 절감’으로…국내 AI 반도체 투자 축 이동…리벨리온·퓨리오사 수혜 - 인더스트리뉴스",
            "삼성전자의 리벨리온 투자 '다중 효과', 전영현 파운드리 외부 수주 늘리고 첨단 패키징 확대한다 - 비즈니스포스트",
        ):
            self.assertEqual(material_stage(title), 0)
            self.assertEqual(classify(title), "산업·전략 해설(신규 계약 미확정)")


if __name__ == "__main__":
    unittest.main()

