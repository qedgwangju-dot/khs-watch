from __future__ import annotations

import datetime as dt
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import japan_fiscal_jgb_supply_alert as alert  # noqa: E402
from krw_fx import JpyKrwQuote, format_krw, yen_to_krw  # noqa: E402


class JapanFiscalJgbSupplyAlertTests(unittest.TestCase):
    def item(self, title: str, source: str = "Reuters", description: str = "") -> alert.Item:
        return alert.Item(
            title=title,
            link="https://example.com/story",
            source=source,
            description=description,
            published=dt.datetime(2026, 8, 28, 10, 0, tzinfo=dt.timezone.utc),
        )

    def test_reuters_40_trillion_headline_is_high_materiality(self) -> None:
        result = alert.classify(
            self.item("Japan aims to cap FY27 new bond issuance at 40 trillion yen, PM says in Yomiuri interview")
        )
        self.assertEqual(result, ("일본 신규 국채 발행 목표·상한 변화", 5))

    def test_korean_40_trillion_headline_is_captured(self) -> None:
        result = alert.classify(self.item("일본, 신규 국채 발행 규모 40조엔으로 제한 계획", source="요미우리신문"))
        self.assertEqual(result, ("일본 신규 국채 발행 목표·상한 변화", 5))

    def test_chinese_40_trillion_headline_is_captured(self) -> None:
        result = alert.classify(self.item("日本首相计划将新国债发行规模限制在40万亿日元", source="读卖新闻"))
        self.assertEqual(result, ("일본 신규 국채 발행 목표·상한 변화", 5))

    def test_extract_trillion_yen_in_four_languages(self) -> None:
        self.assertEqual(alert.extract_trillion_yen("40 trillion yen"), 40.0)
        self.assertEqual(alert.extract_trillion_yen("40兆円"), 40.0)
        self.assertEqual(alert.extract_trillion_yen("40조엔"), 40.0)
        self.assertEqual(alert.extract_trillion_yen("40万亿日元"), 40.0)

    def test_generic_jgb_market_story_is_not_a_policy_alert(self) -> None:
        self.assertIsNone(alert.classify(self.item("Japan 10-year JGB yield rises to 2.9%")))
        self.assertIsNone(alert.classify(self.item("Japan offers 2.6 trillion yen of 10-year JGBs at auction")))

    def test_40_trillion_vs_fy26_revised_baseline(self) -> None:
        diff = 40.0 - alert.FY26_NEW_BONDS_TRILLION_YEN
        pct = diff / alert.FY26_NEW_BONDS_TRILLION_YEN * 100.0
        self.assertAlmostEqual(diff, 7.3025, places=4)
        self.assertAlmostEqual(pct, 22.333, places=2)

    def test_krw_formatter_uses_same_cross_quote(self) -> None:
        quote = JpyKrwQuote("2026-08-21", 1385.01, 158.91, 1385.01 / 158.91)
        won = yen_to_krw(40_000_000_000_000.0, quote)
        self.assertGreater(won, 348_000_000_000_000)
        self.assertLess(won, 349_000_000_000_000)
        rendered = format_krw(won)
        self.assertIn("조", rendered)
        self.assertTrue(rendered.endswith("원"))

    def test_context_contains_krw_for_every_yen_money_item(self) -> None:
        quote = JpyKrwQuote("2026-08-21", 1385.01, 158.91, 1385.01 / 158.91)
        text = "\n".join(alert.context_lines("일본 신규 국채 발행 목표·상한 변화", 40.0, quote))
        self.assertIn("40.00조엔 (약", text)
        self.assertIn("32.6975조엔 (약", text)
        self.assertIn("36.6386조엔 (약", text)
        self.assertIn("31.2758조엔 (약", text)
        self.assertIn("원화 환산 기준", text)

    def test_main_withholds_money_alert_if_krw_quote_fails(self) -> None:
        now = dt.datetime(2026, 8, 28, 10, 15, tzinfo=dt.timezone.utc)
        item = self.item(
            "Japan aims to cap FY27 new bond issuance at 40 trillion yen, PM says in Yomiuri interview"
        )
        rss = (
            "<rss><channel><item>"
            f"<title>{item.title}</title>"
            f"<link>{item.link}</link>"
            f"<source>{item.source}</source>"
            "<description>Japan plans to limit new government bond issuance to around 40 trillion yen.</description>"
            "<pubDate>Fri, 28 Aug 2026 10:00:00 GMT</pubDate>"
            "</item></channel></rss>"
        )
        with mock.patch.object(alert, "fetch", return_value=rss), \
             mock.patch.object(alert, "latest_jpy_krw", side_effect=RuntimeError("fx unavailable")), \
             mock.patch.object(alert, "load_state", return_value={}):
            result = alert.main(now)
        self.assertEqual(result, 2)
        self.assertFalse(alert.BODY.exists())


    def tax_documents(self):
        from japan_fiscal_food_tax import CABINET, PARTY, OANDA, SUPPORT
        return {
            CABINET:"令和9年4月1日から2年間、飲食料品に係る消費税率を1%とする。",
            PARTY:"消費税・支援金法が12月14日の参院本会議で可決成立しました。",
            OANDA:("2026年12月14日 15時47分。消費税・支援金法は参院本会議で可決、成立。"
                   "2027年4月から2年間8%から1%に下げる。賛成126票、反対117票。"
                   "年4.3兆円の税収減。原資は1%分にあたる約6000億円。"
                   "支援金は2兆円台後半。対象約3400万人、最大2万5000円、最大10万円。"),
            SUPPORT:("2026年12月10日。中小農家と外食支援に年3千億円。"
                     "農家には税抜き売上高の5.4%分、外食割引券1店舗最大31万5千円。"),
        }

    def test_tax_requires_live_official_and_independent_sources(self):
        from japan_fiscal_food_tax import verified_dec14, ANCHOR_TIME, CABINET, PARTY, OANDA
        now=ANCHOR_TIME+dt.timedelta(hours=3)
        docs=self.tax_documents()
        e=verified_dec14(docs,now)
        self.assertEqual((e["old"],e["new"],e["yes"],e["no"]),(8,1,126,117))
        self.assertEqual(e["loss"],4.3)
        self.assertEqual(e["grant"],.6)
        self.assertEqual(e["industry_support"],.3)
        self.assertEqual(e["farm_pct"],5.4)
        self.assertNotIn("restaurant_pct",e)
        for key in (CABINET,PARTY,OANDA):
            self.assertIsNone(verified_dec14({k:v for k,v in docs.items() if k!=key},now))
        self.assertIsNone(verified_dec14(docs,ANCHOR_TIME-dt.timedelta(seconds=1)))
        self.assertIsNone(verified_dec14(docs,ANCHOR_TIME+dt.timedelta(hours=19)))
        bad=dict(docs); bad[PARTY]="12月14日の参院本会議で消費税法案を審議予定。"
        self.assertIsNone(verified_dec14(bad,now))

    def test_tax_chart_numeric_values_and_facts_are_preserved(self):
        import tempfile
        from PIL import Image
        from japan_fiscal_food_tax import verified_dec14, ANCHOR_TIME, make_report
        from japan_fiscal_report import render
        now=ANCHOR_TIME+dt.timedelta(hours=3)
        e=verified_dec14(self.tax_documents(),now)
        q=JpyKrwQuote("2026-12-14",1325.0,161.39,1325.0/161.39)
        title,headline,charts,sections,footer=make_report(e,q,now)
        self.assertIn("8% → 1%",headline)
        self.assertIn("-7%p",headline)
        self.assertEqual(charts[0]["rows"],[("현행",8),("2027.4~2029.3",1),("2029.4 이후 복귀",8)])
        self.assertEqual(charts[1]["rows"],[("찬성",126),("반대",117)])
        self.assertEqual(charts[2]["rows"],[("세수 감소 추정",4.3),("초기 취업자 지원금",.6),("외식·농가 지원 전망",.3)])
        text="\n".join(row for _,rows in sections for row in rows)
        self.assertIn("5.4%",text)
        self.assertIn("2조엔대 후반",text)
        self.assertIn("-6.48%",text)
        self.assertIn("제공 메모의 외식 할인쿠폰 7%는 직접 원문 교차확인 전",text)
        self.assertNotIn("외식 할인쿠폰 7% 지원 제시.",text)
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"report.png"
            result=render(p,title,"국회 가결",headline,charts,sections,footer)
            self.assertEqual(result["chart_count"],3)
            with Image.open(p) as img:
                self.assertEqual(img.format,"PNG"); self.assertEqual(img.width,1080)
                img.verify()
            with self.assertRaises(RuntimeError):
                render(p,"test","test","test",[],[],[])

    def test_legacy_jgb_comparable_numbers_get_charts(self):
        _,c,_=alert.legacy_chart_data("일본 신규 국채 발행 목표·상한 변화",40.0)
        self.assertEqual(c[0]["rows"][1][1],40.0)
        _,c,_=alert.legacy_chart_data("일본 국채비·재정조달 부담 변화",None)
        self.assertEqual(len(c[0]["rows"]),2)
        _,c,flow=alert.legacy_chart_data("일본 초장기 JGB 발행물량·만기구조 변화",None)
        self.assertFalse(c); self.assertTrue(flow)

    def test_fiscal_png_intent_confirmation_and_duplicate_guard(self):
        from japan_fiscal_delivery import prepare_intent, finalize_state
        now=dt.datetime(2026,12,14,15,0,tzinfo=dt.timezone.utc)
        old={"seen":["prior"],"cluster":{"score":5},"unrelated":{"keep":True}}
        p={"event_id":"tax-event","base_digest":alert.state_digest(old),
           "next_state":{**old,"seen":["prior","tax-event"]},"png_sha256":"hash"}
        intent,state=prepare_intent(old,p,"run","1","hash",now)
        self.assertEqual(state["seen"],["prior"])
        self.assertIn("tax-event",state["delivery_intents"])
        with self.assertRaises(RuntimeError): prepare_intent(state,p,"run","2","hash",now)
        with self.assertRaises(RuntimeError): finalize_state(state,p,intent,{"status":"unconfirmed"})
        receipt={"status":"confirmed","lane":"japan_fiscal_jgb_supply","event_id":"tax-event",
                 "attempt_id":intent["attempt_id"],"png_sha256":"hash","chat_verified":True,
                 "message_id":321,"document_file_id":"fixture"}
        after=finalize_state(state,p,intent,receipt)
        self.assertEqual(after["seen"],["prior","tax-event"])
        self.assertEqual(after["unrelated"],old["unrelated"])
        self.assertFalse(after["delivery_intents"])
        self.assertEqual(finalize_state(after,p,intent,receipt),after)
        with self.assertRaises(RuntimeError): prepare_intent(after,p,"run","3","hash",now)

    def test_invalid_rss_and_future_tax_headline_not_confused_with_no_news(self):
        from japan_fiscal_food_tax import tax_headline_candidate
        self.assertTrue(tax_headline_candidate("食料品の消費税減税・支援金法が成立"))
        self.assertFalse(tax_headline_candidate("日本国債10年金利上昇"))
        with self.assertRaises(ValueError): alert.parse_rss("<html><body>blocked</body></html>")



if __name__ == "__main__":
    unittest.main()
