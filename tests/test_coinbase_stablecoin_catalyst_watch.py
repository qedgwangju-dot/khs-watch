import importlib.util
import pathlib
import datetime as dt
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "coinbase_stablecoin_catalyst_watch",
    ROOT / "scripts" / "coinbase_stablecoin_catalyst_watch.py",
)
MOD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MOD)


class CoinbaseStablecoinCatalystWatchTest(unittest.TestCase):
    def sitemap(self, *urls):
        return '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(
            f"<url><loc>{url}</loc><lastmod>2026-12-28T12:00:00Z</lastmod></url>" for url in urls
        ) + "</urlset>"

    def test_blog_baseline_does_not_resend_historical_posts(self):
        url = "https://www.coinbase.com/blog/coinbase-launches-stablecoin-payments"
        errors = []
        with patch.object(MOD, "fetch_text", return_value=self.sitemap(url)):
            events, hashes, initialized = MOD.collect_recent_coinbase_blog(errors, dt.date(2026, 12, 29), {})
        self.assertTrue(initialized)
        self.assertEqual(events, [])
        self.assertEqual(hashes, [MOD.blog_url_hash(url)])
        self.assertEqual(errors, [])

    def test_new_blog_card_is_emitted_once_and_key_is_stable(self):
        old = "https://www.coinbase.com/blog/old-post"
        new = "https://www.coinbase.com/blog/coinbase-launches-stablecoin-payments"
        state = {"blog_sitemap_initialized": True, "blog_sitemap_url_hashes": [MOD.blog_url_hash(old)]}
        card = ("Coinbase launches stablecoin payments", "2026-12-28", "Coinbase launches new payment services.")
        with patch.object(MOD, "fetch_text", return_value=self.sitemap(old, new)), \
             patch.object(MOD, "blog_index_cards", return_value={new: card}):
            events, hashes, initialized = MOD.collect_recent_coinbase_blog([], dt.date(2026, 12, 29), state)
            again, _, _ = MOD.collect_recent_coinbase_blog(
                [], dt.date(2026, 12, 29), {"blog_sitemap_initialized": initialized, "blog_sitemap_url_hashes": hashes}
            )
        self.assertEqual(len(events), 1)
        self.assertEqual(again, [])
        changed = MOD.Event(events[0].kind, "Updated title", new, "2026-12-28", "Official", "Updated summary")
        self.assertEqual(events[0].key, changed.key)

    def test_inaccessible_or_future_blog_remains_pending(self):
        url = "https://www.coinbase.com/blog/coinbase-launches-stablecoin-payments"
        state = {"blog_sitemap_initialized": True, "blog_sitemap_url_hashes": []}
        for result in (ValueError("403"), ("Title", "2027-01-01", "stablecoin launch")):
            errors = []
            options = {"side_effect": result} if isinstance(result, Exception) else {"return_value": result}
            with patch.object(MOD, "fetch_text", return_value=self.sitemap(url)), \
                 patch.object(MOD, "blog_index_cards", return_value={}), \
                 patch.object(MOD, "blog_article_metadata", **options):
                events, hashes, _ = MOD.collect_recent_coinbase_blog(errors, dt.date(2026, 12, 29), state)
            self.assertEqual(events, [])
            self.assertNotIn(MOD.blog_url_hash(url), hashes)
            self.assertTrue(errors)

    def test_sitemap_failure_keeps_previous_baseline(self):
        state = {"blog_sitemap_initialized": True, "blog_sitemap_url_hashes": ["abc"]}
        errors = []
        with patch.object(MOD, "fetch_text", side_effect=ValueError("unavailable")):
            events, hashes, initialized = MOD.collect_recent_coinbase_blog(errors, dt.date(2026, 12, 29), state)
        self.assertEqual((events, hashes, initialized), ([], ["abc"], True))
        self.assertTrue(errors)

    def test_official_blog_cards_and_url_validation(self):
        markup = ('<div data-testid="card-article"><a href="/blog/test-launch"></a>'
                  '<h3 data-testid="card-article-title">Stablecoin launch</h3>'
                  '<span>Dec 28, 2026</span><p>Payments launch.</p></div>')
        with patch.object(MOD, "fetch_text", return_value=markup):
            cards = MOD.blog_index_cards()
        self.assertEqual(cards["https://www.coinbase.com/blog/test-launch"],
                         ("Stablecoin launch", "2026-12-28", "Payments launch."))
        self.assertEqual(MOD.canonical_blog_url("https://example.org/blog/test"), "")
        self.assertEqual(MOD.canonical_blog_url("/blog/landing"), "")

    def test_extract_coinbase_dco_registered_row(self):
        sample = (
            "Gemini Olympus, LLC Registered 04/29/2026 Registered by Commission order. "
            "Coinbase Clearing LLC Registered 09/28/2026 Registered by Commission order; "
            "permitted to clear fully collateralized futures, options on futures, and swaps. "
            "CX Clearinghouse, L.P. Registered 04/20/2010 Registered by Commission order."
        )
        row = MOD.extract_coinbase_clearing_row(sample)
        self.assertIsNotNone(row)
        self.assertEqual(row["status"], "Registered")
        self.assertEqual(row["date"], "09/28/2026")
        self.assertIn("fully collateralized futures", row["remarks"])

    def test_citi_alert_explains_business_meaning_in_korean(self):
        event = MOD.Event(
            "citi_coinbase_stablecoin_payments",
            "Citi·Coinbase, 기업 결제망과 스테이블코인 결제 인프라 직접 연결",
            MOD.COINBASE_CITI_URL,
            "2026-09-28",
            "Coinbase 공식 발표",
            "법정화폐가 스테이블코인으로 자동 전환되고 Citi 기관고객은 스테이블코인 결제를 받을 수 있습니다.",
        )
        rendered = MOD.build_alert([event])
        self.assertIn("<b>🧩 핵심</b>", rendered)
        self.assertIn("기업 결제망", rendered)
        self.assertIn("반복수익 경로", rendered)
        self.assertIn("USDC 사용 비중", rendered)
        self.assertIn("<b>⚠️ 실패 경로</b>", rendered)
        self.assertNotIn("핵심 한 줄 요약", rendered)

    def test_dco_alert_explains_exchange_broker_clearing_stack(self):
        event = MOD.Event(
            "coinbase_clearing_dco_registered",
            "Coinbase Clearing LLC, CFTC DCO(파생상품청산기관) 등록 완료",
            MOD.CFTC_DCO_URL,
            "2026-09-28",
            "CFTC 공식 등록목록",
            "CFTC가 Coinbase Clearing LLC를 DCO(파생상품청산기관)로 등록했습니다.",
        )
        rendered = MOD.build_alert([event])
        self.assertIn("거래소(DCM)·중개(FCM)", rendered)
        self.assertIn("청산(DCO)", rendered)
        self.assertIn("실제 상품의 자체 DCO 이전·USDC 담보·24/7 청산 적용은 별도 확인 필요", rendered)
        self.assertIn("Coinbase 자체 DCO 청산 거래량", rendered)
        self.assertNotIn("핵심 한 줄 요약", rendered)


if __name__ == "__main__":
    unittest.main()
