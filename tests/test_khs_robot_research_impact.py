import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import khs_policy_seen_finalize as finalizer
from scripts import khs_policy_telegram_formatter as fmt
from scripts import khs_robot_research_impact as research
from scripts import khs_supply_policy_signals as signals
from scripts import khs_trusted_policy_news_watch as watch
from tests.test_khs_china_export_controls import BODY


OFFICIAL = BODY.replace("2026年12月29日", "本公告自2026年12月29日起正式实施")
TITLE = "中, 휴머노이드 기술 수출 통제…연구 장비 대체 부담"
TEXT = (
    "중국은 29일부터 보행 로봇 기술에 대한 수출 통제를 시행한다. "
    "세계 휴머노이드 출하량의 97%를 차지하는 중국의 공급망에 대한 의존이 크다. "
    "미국 대학의 휴머노이드 연구 중 최대 80%가 유니트리와 애지봇 등 중국산 플랫폼을 활용한다는 추정이 나왔다. "
    "이를 미국산 로봇으로 교체하면 구매비가 10배 가까이 든다는 분석이다. "
    "산업부 조사 결과 휴머노이드 보유 대학 13곳의 중국산 하드웨어 비율은 92.3%였다. "
    "동작 제어 소프트웨어의 미국산 비중은 84.6%이다."
)
STAMP = dt.datetime(2026, 12, 25, 0, 39, tzinfo=signals.KST)
NOW = STAMP + dt.timedelta(hours=45)
RULE = next(r for r in watch.STORY_RULES if r.key == signals.RULE_KEY)


def publisher(body=TEXT, **changes):
    data = dict(canonical_url=research.PUBLISHER.split(".com")[1], canonical_website="chosun",
                _id=research.PUBLISHER.split("/")[-2], first_publish_date="2026-12-24T15:39:00Z",
                headlines={"basic": TITLE}, content_elements=[{"type": "text", "content": body},
                                                              {"type": "image", "content": TEXT}])
    return "<script>Fusion.globalContent=" + json.dumps(data | changes) + ";</script>"


def collect(seen=(), text=TEXT, official=OFFICIAL, include_feed=True, portal=False):
    feed = next(iter(research.FEEDS))
    docs = {
        feed: f"<rss><item><title>{TITLE}</title><link>{research.PUBLISHER}</link></item></rss>",
        research.PUBLISHER: publisher(text),
        research.china.OFFICIAL_URL: official,
    }
    if portal:
        docs[research.NAVER] = (f'<meta property="og:url" content="{research.NAVER}">'
                                f'<title>{TITLE}</title><span class="_ARTICLE_DATE_TIME" '
                                f'data-date-time="2026-12-25 00:40:24"></span><article>{text}</article>')
        del docs[research.PUBLISHER]
    def fetch(url, timeout):
        if url not in docs:
            raise TimeoutError()
        return docs[url]
    with patch.object(signals.milestones, "sources", return_value=set()), \
            patch.object(signals, "_pdf", side_effect=TimeoutError):
        return signals.collect(NOW, fetch, seen.__contains__, feeds={feed} if include_feed else {})


class ResearchTests(unittest.TestCase):
    def test_original_and_mirror_produce_one_event_with_distinct_sources(self):
        item, = collect()
        other, = collect(portal=True, include_feed=False)
        self.assertEqual(item["supply_event"], other["supply_event"])
        self.assertEqual(item["link"], research.PUBLISHER)
        self.assertEqual(other["link"], research.NAVER)
        self.assertEqual(len(item["supply_impact_facts"]), 4)
        self.assertEqual(watch.alert_confirmation_status(RULE, [item])[0], "후속 분석")
        body = watch.render_alert_bundle([{"rule": RULE, "items": [item]}], NOW)
        title, body = fmt.format_policy_message("정책 워치: " + item["title"], body, now=NOW)
        self.assertFalse(fmt.validate_final_policy_message(title, body))
        message, = fmt.prepare_telegram_messages(title, body)
        for phrase in ("[분석]", "최대 80%", "약 10배", "13곳", "92.3%", "84.6%", "휴머노이드 출하량",
                       "기초연구", "11월 30일", "12월 25일", "12월 29일", "전면 금지", research.china.OFFICIAL_URL):
            self.assertIn(phrase, message)
        self.assertNotIn("60~80%", message)

    def test_false_positives_and_unverified_scope(self):
        for text in (TEXT.replace("수출 통제", "기술 박람회"), "로봇 업계의 예상 매출 10배",
                     TEXT.replace("분석이다", "분석은 사실무근이다")):
            self.assertFalse(research.evidence(TITLE, text))
        for label in ("구매 비용이", "구입 가격은", "구매비가"):
            self.assertIn(research.PREFIX + "us-cost:10", research.evidence(TITLE, TEXT.replace("구매비가", label)))
        for change in ("개발비가", "총연구비가", "매출이"):
            self.assertFalse(any("us-cost" in key for key in research.evidence(TITLE, TEXT.replace("구매비가", change))))
        self.assertNotIn(research.PREFIX + "us-cost:10", research.evidence(TITLE, TEXT.replace("이를", "공장 설비를")))
        self.assertEqual(collect(official=OFFICIAL.replace("2E905.f", "other").replace("基础研究", "其他")), [])
        self.assertEqual(collect(official=None), [])
        self.assertEqual(collect(text=TEXT.replace("80%", "45%")), [])

    def test_canonical_article_identity_and_original_publication_only(self):
        for raw in (publisher(_id="wrong"), publisher(first_publish_date="2026-12-26T12:00:00Z"),
                    publisher("짧은 본문"), publisher(canonical_url="/other/")):
            with self.assertRaises(ValueError):
                signals._article(raw, research.PUBLISHER, NOW)
        feed = next(iter(research.FEEDS))
        for host in ("www.chosun.com.example", "foreign.example"):
            url = research.PUBLISHER.replace("www.chosun.com", host)
            self.assertFalse(list(signals._candidates(feed, f"<rss><item><title>{TITLE}</title><link>{url}</link></item></rss>")))

    def test_new_feed_article_changes_only_new_measurement(self):
        future = NOW + dt.timedelta(days=10)
        url = research.PUBLISHER.replace("2026/12/25", "2027/01/05").replace("GP3V", "AS3V")
        feed = next(iter(research.FEEDS))
        source = publisher(TEXT.replace("10배", "7배"), canonical_url=url.split(".com")[1],
                           _id=url.split("/")[-2], first_publish_date="2027-01-05T01:03:00Z")
        docs = {feed: f"<rss><item><title>{TITLE}</title><link>{url}</link></item></rss>",
                url: source, research.china.OFFICIAL_URL: OFFICIAL}
        seen = {signals.impact_fact_key(research.PREFIX + key) for key in research.BASE_FACTS}
        def fetch(url, timeout):
            if url not in docs:
                raise TimeoutError()
            return docs[url]
        with patch.object(signals.milestones, "sources", return_value=set()):
            item, = signals.collect(future, fetch, seen.__contains__, feeds={feed})
        self.assertEqual(item["supply_impact_facts"], [research.PREFIX+"us-cost:7"])
        self.assertIn("7배", item["title"])
        self.assertNotIn("최대 80%", str(item["supply_profile"]))
        self.assertNotIn("92.3%", str(item["supply_profile"]))
        self.assertFalse(research.verified_facts(url, (TITLE, TEXT, STAMP), future))

    def test_receipt_required_before_suppressing_facts(self):
        item, = collect()
        fingerprint = watch.story_event_fingerprint(RULE, [item])
        event = {"key": RULE.key, "items": [item], "fingerprint": fingerprint, "title": item["title"]}
        receipt = {"status": "confirmed", "confirmed_at_kst": NOW.isoformat(),
                   "message_ids": [{"route": "policy", "message_id": 390}],
                   "sent_titles": [{"route": "policy", "title": item["title"]}]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            title, alerts, state = root/"title", root/"alerts", root/"seen"
            title.write_text(item["title"], encoding="utf8")
            alerts.write_text(json.dumps([event]), encoding="utf8")
            with patch.multiple(finalizer, TRUSTED_TITLE_PATH=title, TRUSTED_ALERTS_PATH=alerts, TRUSTED_STATE_PATH=state):
                finalizer.finalize_confirmed_outbound_alert({**receipt, "message_ids": []})
                self.assertFalse(state.exists())
                finalizer.finalize_confirmed_outbound_alert(receipt)
            seen = json.loads(state.read_text(encoding="utf8"))["seen"]
        self.assertIn(fingerprint, seen)
        self.assertEqual(len(seen), 5)
        markers = {signals.impact_fact_key(v["assertion"]) for v in seen.values() if "assertion" in v}
        self.assertEqual(collect(markers), [])
