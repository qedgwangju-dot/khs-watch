"""Network-free tests for the real trusted-policy collection, grouping and Telegram guard."""
import datetime as dt
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from scripts import khs_policy_seen_finalize as finalizer
from scripts import khs_policy_telegram_formatter as formatter
from scripts import khs_supply_policy_signals as s
from scripts import khs_telegram_delivery_guard as guard
from scripts import khs_trusted_policy_news_watch as watch


NOW = dt.datetime(2026, 12, 15, 16, tzinfo=s.KST)
RULE = next(r for r in watch.STORY_RULES if r.key == s.RULE_KEY)
ARTICLES = {
    s.GALLIUM: ("First US gallium since 2023", "Three people: approved the first shipment of gallium to the US, "
                "less than one metric ton last month in Shenzhen. Condition of anonymity. "
                "Not clear whether any additional shipments. No gallium metal shipments to the US since June 2023.", 8),
    s.EU_NEWS: ("영구자석·인버터 공급망", "EU 집행위원회 인버터 영구자석 공급 92% 단일 국가에 의존", 10),
    s.AMR_NEWS: ("로봇 AMR·AGV", "국방수권법 자율이동로봇과 무인운반로봇", 10),
    s.ROBOT_NEWS: ("로봇 안보 반사이익", "중국이 핵심 부품의 수출을 통제하고 한국 기업은 대체 공급 가능", 15),
    s.CAR_NEWS: ("2042년 공급망", "외교부는 커넥티드카 공급망을 언급", 10),
    s.ESS_NEWS: ("배터리 ESS", "미국 상무부가 수입산 배터리 에너지저장장치 조사에 착수", 13),
}
DOCS = {
    s.MOFCOM: "2026年第59号 2026年11月28日起至2027年1月27日 2024年第46号 对美国出口管制 第二款暂停实施",
    s.EU: "Diversify EU package 9 December 2026 permanent magnets and inverters "
          "proposals to the European Parliament and to the Council 8-week period of feedback",
    s.CAR: "Connected Vehicle Security Act of 2026 Motor vehicles.--On and after January 1, 2027 "
           "a foreign entity of concern may not manufacture, sell; authorizations SEC. 12. SUNSET "
           "15 years after the date of the enactment; subsequent 5-year periods. "
           "Passed the House of Representatives December 9, 2026",
    s.ESS: "November 3, 2026 Secretary of Commerce initiated an investigation section 232 BIS-2026-0199 "
           "battery cells inverters battery management systems associated software tariffs or quotas "
           "2026-25552 Filed: 12/11/2026 Publication Date: 12/16/2026 21 DAYS AFTER PUBLICATION",
    s.congress.RULES_PAGE_URL: "H.R. 11244 H. Res. 1699 H. RES. 1691: Not agreed to by a record vote of 197-224 "
                               "December 10, 2026 RULE II COMMITTEE ACTION: REPORTED BY A RECORD VOTE of 8-3 on December 14, 2026",
}
CAR_ACTION = {"date": dt.date(2026, 12, 10), "stage": "received-senate"}

# Synthetic wording preserves the source's concepts without a full article copy.
IMPACT_TITLE = "美반도체에 中로봇 '맞불'…미·중 AI 패권 전선 확대"
IMPACT_BODY = "\n".join((
    "뉴욕타임스(NYT)에 따르면 중국은 로봇과 태양광, 바이오의약품, 배터리 분야의 기술 수출 통제를 확대했다.",
    "스타인 미·중기업협의회 회장은 로봇이 차세대 기술 병목이 될 수 있다고 분석했다.",
    "AXT는 중국의 인화인듐 수출통제가 회사의 심각한 사업 과제라고 전했다.",
    "코히런트는 인화인듐 부족이 공급망에 영향을 줄 수 있다고 경고했다.",
    "이트륨, 디스프로슘, 터븀에 대한 수출 제한은 가격 급등으로 이어졌다고 전했다.",
    "내년 1월 10일까지인 무역 휴전의 연장 합의 발표가 나오지 않았다는 보도다.",
))
IMPACT_TIME = dt.datetime(2026, 12, 16, 16, 53, 6, tzinfo=s.KST)
IMPACT_NOW = IMPACT_TIME + dt.timedelta(hours=20)
IMPACT_URL = "https://www.newsis.com/view/NISX20261216_0003911697"


def impact(body=IMPACT_BODY, seen=(), **changes):
    params = dict(url=IMPACT_URL, source="뉴시스", title=IMPACT_TITLE, body=body,
                  published=IMPACT_TIME, now=IMPACT_NOW, already_seen=seen.__contains__)
    return s.supply_impact(**(params | changes))


def simulate(seen=(), docs=DOCS, articles=ARTICLES):
    def article(raw, url, now):
        title, body, day = articles[url]
        return title, body, NOW.replace(day=day)

    def fetch(url, timeout):
        return docs.get(url, "")

    with patch.object(s, "_article", article), patch.object(s, "_pdf", docs.__getitem__), \
            patch.object(s, "_read_section", lambda fetcher: docs[s.congress.RULES_PAGE_URL]), \
            patch.object(s, "_status", lambda spec, *_: CAR_ACTION if spec == s.CAR_STATUS else None):
        return s.collect(NOW, fetch, seen.__contains__, feeds={})


class SupplyPolicyTests(unittest.TestCase):
    TRANSFORMER_TITLE = "中 변압기 보복 카드 분석, 데이터센터 공급망 영향"
    TRANSFORMER_BODY = "\n".join((
        "SCMP에 따르면 한 전문가는 중국이 변압기를 새로운 대응 카드로 활용할 수 있다고 분석했다.",
        "중국전력기업연합회는 중국의 전 세계 변압기 생산 능력의 약 60%를 언급했다.",
        "미국은 변압기 수요의 약 72%를 수입에 의존하고 있다.",
        "중국의 미국 변압기 시장 점유율은 약 4%라고 보도했다.",
        "올해 1~7월 중국의 변압기 수출액은 전년 동기 대비 31.9% 증가했다.",
        "올해 1~2월 대미 수출은 182% 늘었다.",
    ))
    TRANSFORMER_TIME = dt.datetime(2026, 12, 30, 15, 16, tzinfo=s.KST)

    def transformer_item(self, body=None, seen=(), **changes):
        params = dict(event=s._event, url=next(iter(s.transformer.RECOVERY)), source="연합뉴스",
                      title=self.TRANSFORMER_TITLE, body=body or self.TRANSFORMER_BODY,
                      published=self.TRANSFORMER_TIME, now=self.TRANSFORMER_TIME + dt.timedelta(hours=1),
                      already_seen=seen.__contains__)
        item = s.transformer.extract(**(params | changes))
        return s._set_impact_facts(item, item["supply_impact_facts"]) if item else None

    def test_transformer_analysis_retains_denominators_not_a_prohibition(self):
        item = self.transformer_item()
        self.assertEqual(len(item["supply_impact_facts"]), 6)
        self.assertFalse(item["official_direct_verified"])
        self.assertEqual(watch.alert_confirmation_status(RULE, [item])[0], "후속 분석")
        details = " ".join(item["supply_profile"]["details"])
        for word in ("60%", "72%", "4%", "31.9%", "182%", "중국산 비중이 아닙니다", "2026년 1~7월", "2026년 1~2월"):
            self.assertIn(word, details)
        self.assertIn("시행일은 이 보도로 확인되지", str(item["supply_profile"]["timeline"]))

    def test_transformer_rss_discovery_is_not_exact_url_only(self):
        url = "https://www.yna.co.kr/view/new-transformer-supply-risk"
        raw = f"<rss><channel><item><title>{self.TRANSFORMER_TITLE}</title><link>{url}</link></item></channel></rss>"
        self.assertIn(url, dict(s._candidates("https://www.yna.co.kr/rss/international.xml", raw)))
        self.assertFalse(s.transformer.recovery(self.TRANSFORMER_TIME + dt.timedelta(days=4)))

    def test_transformer_reprints_and_subset_do_not_create_another_alert(self):
        first = self.transformer_item()
        second = self.transformer_item(url="https://n.news.naver.com/article/138/0002253791",
                                       source="디지털데일리", title="중국 변압기 공급망 보복 가능성")
        self.assertEqual(first["supply_event"], second["supply_event"])
        reversed_subject = self.TRANSFORMER_BODY.replace(
            "미국은 변압기 수요의 약 72%를 수입에 의존하고 있다.",
            "변압기 수요의 72%가량을 수입에 의존하는 미국이 공급 부족에 직면했다.")
        self.assertEqual(first["supply_event"], self.transformer_item(reversed_subject)["supply_event"])
        seen = {s.impact_fact_key(key) for key in first["supply_impact_facts"]}
        self.assertIsNone(self.transformer_item(seen=seen))
        subset = "\n".join(self.TRANSFORMER_BODY.splitlines()[:3])
        self.assertIsNone(self.transformer_item(subset, seen=seen))
        self.assertEqual(len(s.merge_impact_reports({"a": first, "b": second, "c": self.transformer_item(subset)})), 1)
        fresh = self.transformer_item(self.TRANSFORMER_BODY.replace("72%", "73%"), seen=seen)
        self.assertEqual(fresh["supply_impact_facts"], [s.transformer.PREFIX + "imports:73"])
        self.assertEqual(len(fresh["supply_profile"]["details"]), 1)

    def test_transformer_missing_scope_negation_and_stale_article_are_rejected(self):
        self.assertIsNone(self.transformer_item("중국 변압기 규제가 주가에 영향을 준다는 분석이다."))
        self.assertIsNone(self.transformer_item(self.TRANSFORMER_BODY.replace("72%", "172%")))
        self.assertIsNone(self.transformer_item(self.TRANSFORMER_BODY.replace("미국은 변압기 수요의 약 72%를 수입에 의존하고 있다.", "미국은 태양광 수요의 72%를 수입에 의존한다.")))
        self.assertIsNone(self.transformer_item(self.TRANSFORMER_BODY + " 당국은 보도를 부인했다."))
        self.assertIsNone(self.transformer_item(now=self.TRANSFORMER_TIME + dt.timedelta(hours=49)))
        self.assertIsNone(self.transformer_item(now=self.TRANSFORMER_TIME - dt.timedelta(seconds=1)))
        self.assertIsNone(self.transformer_item(title="변압기 업체 직원 보복 해고 논란"))
        self.assertIsNone(self.transformer_item(self.TRANSFORMER_BODY.replace("미국은 변압기 수요", "한국은 변압기 수요")))

    def test_transformer_future_rss_collection_reprints_and_actual_action(self):
        now = self.TRANSFORMER_TIME.replace(year=2027, month=1, day=3)
        url = "https://www.yna.co.kr/view/future-risk-report"
        feed = "https://www.yna.co.kr/rss/international.xml"
        raw = f"<rss><channel><item><title>{self.TRANSFORMER_TITLE}</title><link>{url}</link></item></channel></rss>"
        def fetch(address, timeout):
            if address == feed:
                return raw
            if address == url:
                return "article"
            raise TimeoutError("offline unrelated source")
        with patch.object(s.milestones, "sources", return_value=set()), \
                patch.object(s, "_article", return_value=(self.TRANSFORMER_TITLE, self.TRANSFORMER_BODY, now)):
            first = s.collect(now, fetch, lambda _: False, feeds={feed: s.FEEDS[feed]})
            self.assertEqual(len(first), 1)
            seen = {s.impact_fact_key(key) for key in first[0]["supply_impact_facts"]}
            again = s.collect(now, fetch, seen.__contains__, feeds={feed: s.FEEDS[feed]})
            self.assertEqual(again, [])
        action = s._followup(url, "연합뉴스", "중국, 변압기 수출 통제 시행",
                             "중국 상무부는 2027년 1월 3일부터 변압기 수출 통제를 시행했다.", now, now)
        self.assertIsNotNone(action)
        self.assertFalse(action.get("supply_analysis"))

    def test_transformer_full_guard_html_and_receipt_gated_dedupe(self):
        item = self.transformer_item()
        body = watch.render_alert_bundle([{"rule": RULE, "items": [item]}], self.TRANSFORMER_TIME)
        lane = MagicMock(name="lane")
        lane.name = "trusted_policy_news"
        with patch.object(guard, "read_pair", return_value=(item["title"], body)), \
                patch.object(guard, "write_pair") as write, patch.object(guard, "delete_lane") as delete:
            guard.guard_lane(lane)
            delete.assert_not_called()
            _, title, rendered = write.call_args.args
        self.assertEqual(formatter.validate_final_policy_message(title, rendered), [])
        messages = formatter.prepare_telegram_messages(title, rendered)
        self.assertEqual(len(messages), 1)
        self.assertIn('href="' + item["link"] + '"', messages[0])
        self.assertIn("72%", messages[0])
        self.assertIn("4%", messages[0])
        self.assertIn("신규 규제 확정 아님", messages[0])
        event = {"key": RULE.key, "title": item["title"], "items": [item], "status": "후속 분석",
                 "fingerprint": watch.story_event_fingerprint(RULE, [item])}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            tp, ap, sp = p / "title", p / "alerts", p / "state"
            tp.write_text(item["title"], encoding="utf8")
            ap.write_text(json.dumps([event]), encoding="utf8")
            receipt = {"status": "confirmed", "confirmed_at_kst": self.TRANSFORMER_TIME.isoformat(),
                       "message_ids": [{"route": "policy", "message_id": 999}],
                       "sent_titles": [{"route": "policy", "title": item["title"]}]}
            with patch.multiple(finalizer, TRUSTED_TITLE_PATH=tp, TRUSTED_ALERTS_PATH=ap, TRUSTED_STATE_PATH=sp):
                finalizer.finalize_confirmed_outbound_alert({**receipt, "status": "failed"})
                self.assertFalse(sp.exists())
                finalizer.finalize_confirmed_outbound_alert(receipt)
            seen = json.loads(sp.read_text(encoding="utf8"))["seen"]
            self.assertEqual(len(seen), 7)
            self.assertIsNone(self.transformer_item(already_seen=lambda key: watch.semantic_fingerprint(key) in seen))

    def test_newsis_rivalry_title_discovery_without_a_fake_action(self):
        feed = "https://www.newsis.com/RSS/international.xml"
        rss = f"<rss><channel><item><title>{IMPACT_TITLE}</title><link>{IMPACT_URL}</link></item></channel></rss>"
        self.assertIn(IMPACT_URL, dict(s._candidates(feed, rss)))
        self.assertFalse(dict(s._candidates(feed, rss.replace("www.newsis.com", "www.newsis.com.example"))))
        item = impact()
        self.assertEqual(len(item["supply_impact_facts"]), 5)
        self.assertFalse(item["official_direct_verified"])
        self.assertEqual(watch.alert_confirmation_status(RULE, [item])[0], "후속 분석")
        self.assertIn("2027년 1월 10일", str(item["supply_profile"]["timeline"]))
        self.assertIn("공식 협상 결과", str(item["supply_profile"]["timeline"]))
        self.assertEqual(set(item["supply_impact_evidence_sha256"]), set(item["supply_impact_facts"]))
        self.assertTrue(all(len(h) == 64 for h in item["supply_impact_evidence_sha256"].values()))

    def test_all_five_facts_survive_actual_telegram_guard(self):
        item = impact()
        body = watch.render_alert_bundle([{"rule": RULE, "items": [item]}], IMPACT_NOW)
        lane = MagicMock()
        lane.name = "trusted_policy_news"
        with patch.object(guard, "read_pair", return_value=(item["title"], body)), \
                patch.object(guard, "write_pair") as write, patch.object(guard, "delete_lane") as delete:
            guard.guard_lane(lane)
            delete.assert_not_called()
            _, title, converted = write.call_args.args
        self.assertEqual(formatter.validate_final_policy_message(title, converted), [])
        messages = formatter.prepare_telegram_messages(title, converted)
        self.assertEqual(len(messages), 1)
        for value in ("AXT", "코히런트", "바이오의약품", "태양광", "배터리", "희토류", "미·중기업협의회", "신규 규제 확정 아님"):
            self.assertIn(value, messages[0])
        self.assertIn(f'href="{IMPACT_URL}"', messages[0])
        self.assertLess(len(messages[0]), 1800)

    def test_commentary_without_concrete_business_risk_and_negation_rejected(self):
        self.assertIsNone(impact("\n".join(IMPACT_BODY.splitlines()[:2])))
        self.assertIsNone(impact(title="AI 활용한 배우의 영상 화제"))
        self.assertIsNone(impact(now=IMPACT_TIME + dt.timedelta(hours=49)))
        self.assertIsNone(impact(now=IMPACT_TIME - dt.timedelta(seconds=1)))
        self.assertIsNone(impact("AXT는 중국의 인화인듐 수출통제로 어려움이 있다는 주장을 부인했다."))
        self.assertIsNone(impact("코히런트는 중국의 수출통제에 따른 인화인듐 부족 경고를 철회했다."))

    def test_original_newsis_date_preferred_over_revision(self):
        data = {"@type": "NewsArticle", "headline": IMPACT_TITLE, "articleBody": IMPACT_BODY,
                "datePublished": IMPACT_TIME.isoformat(), "dateModified": IMPACT_NOW.isoformat()}
        raw = (f'<meta property="og:title" content="{IMPACT_TITLE}">'
               f'<meta property="article:published_time" content="{IMPACT_NOW.isoformat()}">'
               '<script type="application/ld+json">' + json.dumps(data) + '</script>')
        self.assertEqual(s._article(raw, IMPACT_URL, IMPACT_NOW)[2], IMPACT_TIME)
        with self.assertRaises(ValueError):
            s._article(raw, IMPACT_URL, IMPACT_NOW, "관계없는 기사 제목")

    def test_reprints_subsets_and_additional_facts(self):
        first = impact()
        second = impact(url="https://www.hankyung.com/article/copy", source="한국경제",
                        title="중국 수출통제, 로봇과 AI 공급망 병목")
        self.assertEqual(first["supply_event"], second["supply_event"])
        seen = {s.impact_fact_key(key) for key in first["supply_impact_facts"]}
        self.assertIsNone(impact(seen=seen))
        subset = IMPACT_BODY.replace(IMPACT_BODY.splitlines()[3], "")
        self.assertIsNone(impact(subset, seen=seen))
        selected = s.merge_impact_reports({"full": first, "subset": impact(subset), "reprint": second})
        self.assertEqual(len(selected), 1)
        prior = {s.impact_fact_key(key) for key in impact(subset)["supply_impact_facts"]}
        addition = impact(seen=prior)
        self.assertEqual(addition["supply_impact_facts"], ["coherent-inp-shortage"])
        self.assertEqual(len(addition["supply_profile"]["details"]), 1)

    def test_receipt_only_marks_assertions_that_were_in_sent_item(self):
        item = impact()
        event = {"key": RULE.key, "title": item["title"], "items": [item],
                 "status": "후속 분석", "fingerprint": watch.story_event_fingerprint(RULE, [item])}
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            title, alerts, state = root / "title", root / "alerts.json", root / "seen.json"
            title.write_text(item["title"], encoding="utf-8")
            alerts.write_text(json.dumps([event]), encoding="utf-8")
            receipt = {"status": "confirmed", "confirmed_at_kst": IMPACT_NOW.isoformat(),
                       "message_ids": [{"route": "policy", "message_id": 99}],
                       "sent_titles": [{"route": "policy", "title": item["title"]}]}
            with patch.multiple(finalizer, TRUSTED_TITLE_PATH=title, TRUSTED_ALERTS_PATH=alerts,
                                TRUSTED_STATE_PATH=state):
                finalizer.finalize_confirmed_outbound_alert({**receipt, "message_ids": []})
                finalizer.finalize_confirmed_outbound_alert({**receipt, "status": "failed"})
                self.assertFalse(state.exists())
                finalizer.finalize_confirmed_outbound_alert(receipt)
            seen = json.loads(state.read_text(encoding="utf-8"))["seen"]
            self.assertEqual(len(seen), 6)
            confirmed = {s.impact_fact_key(k) for k in item["supply_impact_facts"]
                         if watch.semantic_fingerprint(s.impact_fact_key(k)) in seen}
            self.assertEqual(len(confirmed), 5)
            self.assertIsNone(impact(seen=confirmed))

    def test_spare_slot_does_not_reintroduce_an_unrelated_wire(self):
        for title in ("Trump says Turkey made a deal to get rid of Russian imports - Reuters",
                      "Trump says Russian cinema will feature at festival",
                      "Trump says Ukraine and Russia attended the meeting"):
            self.assertIsNone(watch.trump_story_profile(title))
        wire = next(r for r in watch.STORY_RULES if r.key == "trump_direct_policy_remarks_watch")
        item = {"title": "Trump says Russia and Ukraine will begin peace talks",
                "source": "Reuters", "link": "https://www.reuters.com/example",
                "published_kst": NOW.isoformat()}
        self.assertIsNotNone(watch.trump_story_profile(item["title"]))
        other = {"rule": wire, "items": [item]}
        supply = [{"rule": RULE, "items": [row]} for row in simulate()[-2:]]
        choose = watch.select_currency_safe_general_alerts
        self.assertEqual(choose(supply + [other], NOW), supply)
        self.assertEqual(choose([other] + supply, NOW), [other])
        self.assertEqual(choose([other], NOW), [other])

    def test_six_reports_five_decisions_two_bundles(self):
        items = simulate()
        self.assertEqual(len(items), 5)
        self.assertIn(RULE.key, finalizer.DELIVERY_GATED_RULE_KEYS)
        self.assertEqual(len(watch.alert_item_groups(RULE, items + [items[0]])), 5)
        self.assertEqual(watch.alert_confirmation_status(RULE, items[-1:])[0], "공식 확인 전")
        self.assertEqual(watch.alert_confirmation_status(RULE, items[:1])[0], "공식 확인")
        sent = set()
        for batch in (items[:3], items[3:]):
            body = watch.render_alert_bundle([{"rule": RULE, "items": [item]} for item in batch], NOW)
            lane = MagicMock()
            lane.name = "trusted_policy_news"
            with patch.object(guard, "read_pair", return_value=("정책 워치: " + batch[0]["title"], body)), \
                    patch.object(guard, "write_pair") as save, patch.object(guard, "delete_lane") as delete:
                guard.guard_lane(lane)
                delete.assert_not_called()
                _, title, converted = save.call_args.args
            self.assertEqual(formatter.validate_final_policy_message(title, converted), [])
            messages = formatter.prepare_telegram_messages(title, converted)
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0].count("타임라인:"), len(batch))
            for url in ARTICLES:
                if url in messages[0]:
                    sent.add(url)
        self.assertEqual(sent, set(ARTICLES))
        self.assertEqual(len(simulate({i["supply_event"] for i in items[:3]})), 2)
        self.assertEqual(simulate({i["supply_event"] for i in items}), [])
        for item in items:
            fp = watch.story_event_fingerprint(RULE, [item])
            copy = dict(item, title="다른 제목", source="다른 매체", link="https://example.org/news")
            self.assertFalse(watch.unseen_items_for_rule(RULE, [copy], {fp: {}}))

    def test_failures_do_not_promote_or_erase_other_topics(self):
        for url in DOCS:
            if url != s.MOFCOM:
                self.assertEqual(len(simulate(docs={**DOCS, url: "unrelated"})), 4)
        items = simulate(articles={**ARTICLES, s.GALLIUM: ("US gallium 2023", "", 8)})
        self.assertEqual(len(items), 4)
        self.assertNotIn("상무부", str(simulate(docs={**DOCS, s.MOFCOM: ""})[-1]))
        self.assertIsNone(s._vehicles(DOCS, {}, None))
        self.assertIsNone(s._vehicles(DOCS, {}, dict(CAR_ACTION, stage="introduced")))
        with self.assertRaises(ValueError):
            s._article("<title>중국 갈륨 선적</title>", s.GALLIUM, NOW)

    def test_distinct_milestones_not_stale_claims(self):
        later = s._vehicles(DOCS, {}, {"stage": "passed-senate", "date": dt.date(2026, 12, 20)})
        self.assertNotIn("2042", str(later))
        self.assertIn("상원 본회의 통과", later["title"])
        self.assertNotIn("15년", str(later))
        next_day = NOW + dt.timedelta(days=1)
        self.assertIsNone(s._batteries(DOCS, {}, next_day))
        final = DOCS[s.ESS] + " December 16, 2026 DATES: Comments must be received by January 6, 2027."
        published = s._batteries({s.ESS_FINAL: final}, {}, next_day)
        self.assertIn("2027-01-06", str(published))
        self.assertNotEqual(published["supply_event"], s._batteries(DOCS, {}, NOW)["supply_event"])

    def test_new_articles_require_subject_action_and_freshness(self):
        title = "중국, 미국행 갈륨 선적 재개"
        raw = f"<item><title>{title}</title><link>https://www.yna.co.kr/view/abc</link></item>"
        feed = "https://www.yna.co.kr/rss/international.xml"
        self.assertEqual(len(list(s._candidates(feed, raw))), 1)
        self.assertFalse(list(s._candidates(feed, raw.replace("co.kr", "co.kr.example"))))
        def match(body, date=NOW):
            return s._followup(s.GALLIUM, "연합뉴스", title, body, date, NOW)

        line = "중국 당국은 미국으로 가는 갈륨의 선적을 재개했다고 발표했다."
        self.assertEqual(match(line)["supply_event"], "supply:cn-gallium:shipment")
        self.assertIsNone(match(line, NOW - dt.timedelta(days=3)))
        self.assertIsNone(match(line.replace("발표했다", "주장했지만 당국은 부인했다")))
        self.assertIsNone(match("전기차는 중국에서 생산되며 미국으로 가는 차량의 선적을 재개했다."))
        self.assertIsNone(match("중국 당국은 미국으로 가는 갈륨의 선적 재개를 검토할 예정이다."))
