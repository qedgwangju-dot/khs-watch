"""Offline regression tests for the Wonyotti Telegram watch."""
import datetime as dt
import unittest
import json
import pathlib
import tempfile
from unittest.mock import patch

from scripts import wonyotti_90d_thesis_watch as w


def flow(date="2026-10-30", daily=-643.2, five=-202.4, status="complete"):
    return {
        "date": date,
        "daily_usd_m": daily,
        "five_day_usd_m": five,
        "status": status,
        "five_day_complete": status == "complete",
        "previous_five_day_complete": True,
        "previous_five_day_usd_m": 302.9,
        "previous_five_day_dates": [
            "2026-10-23", "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29",
        ],
        "five_day_dates": [
            "2026-10-26", "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30",
        ],
        "trigger_ready": True,
        "source_url": w.FARSIDE_BTC,
    }


def snap(btc=77108, five=-202.4, verified=True, etf_complete=True):
    return {
        "crypto": {
            "price_trigger_ready": verified,
            "prices": {
                "BTC": {"usd": btc, "verified": verified, "change24": -1.3},
                "ETH": {"usd": 2237.0, "verified": verified, "change24": 0.0},
                "SOL": {"usd": 95.97, "verified": verified, "change24": -1.3},
            },
            "btc_etf": flow(five=five, status="complete" if etf_complete else "partial"),
            "eth_etf": flow(daily=-155.7, five=-431.4),
        },
        "nvidia_sec": {
            "parsed_ok": True,
            "accounts_receivable_m": 63059,
            "revenue_q_m": 96221,
        },
    }


NOW = dt.datetime(2026, 10, 31, 15, 20, tzinfo=w.KST)


class WonyottiRegressionTest(unittest.TestCase):
    def test_official_flow_six_dates_and_previous_window(self):
        rows = [
            ("23 Oct 2026", -137.9),
            ("26 Oct 2026", 110.3),
            ("27 Oct 2026", 176.0),
            ("28 Oct 2026", 137.3),
            ("29 Oct 2026", 17.2),
            ("30 Oct 2026", -643.2),
        ]
        html = "<table>" + "".join(
            "<tr><td>" + day + "</td><td>" + (
                "(" + str(abs(val)) + ")" if val < 0 else str(val)
            ) + "</td><td>" + (
                "(" + str(abs(val)) + ")" if val < 0 else str(val)
            ) + "</td></tr>" for day, val in rows
        ) + "</table>"
        with patch.object(w, "fetch", return_value=html.encode()):
            out = w.farside_flow(w.FARSIDE_BTC)
        self.assertEqual(out["previous_five_day_usd_m"], 302.9)
        self.assertEqual(out["five_day_usd_m"], -202.4)
        self.assertTrue(out["five_day_complete"])
        self.assertEqual(out["date"], "2026-10-30")

    def test_correct_previous_window_even_if_old_same_day_was_partial(self):
        old = {"crypto": {"btc_etf": flow(daily=-409.5, five=31.3, status="partial")}}
        new = {"crypto": {"btc_etf": flow()}}
        hits = w.build_signals(old, new, [])
        self.assertEqual(len(hits), 1)
        self.assertIn("302.9", hits[0][2])
        self.assertIn("-202.4", hits[0][2])
        self.assertNotIn("+31.3", hits[0][2])
        self.assertIn("전환", hits[0][1])

    def test_same_etf_observation_is_silent(self):
        v = {"crypto": {"btc_etf": flow()}}
        self.assertEqual(w.build_signals(v, v, []), [])

    def test_deduplicate_same_day_same_market_event(self):
        crypto = {"btc_etf": flow()}
        event = (
            "암호화폐",
            "BTC ETF 최근 5거래일 순유입에서 순유출로 전환",
            "details",
            "meaning",
            "next",
            None,
        )
        first, keys = w.deduplicate_etf_events([event], crypto, [])
        second, _ = w.deduplicate_etf_events([event], crypto, keys)
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 0)

    def test_krw_conversion(self):
        line = w._money_usd_m(-643.2, {"rate": 1335.3})
        self.assertEqual(line, "-6억4,320만달러(약 -8,589억원)")

    def test_bearish_pressure_is_plain(self):
        verdict = w._crypto_direction(snap(), NOW)
        self.assertIn("단기 하락 압력 우세", verdict["direction"])

    def test_mixed_flows_not_called_bearish(self):
        verdict = w._crypto_direction(snap(five=200.0), NOW)
        self.assertIn("혼조", verdict["direction"])

    def test_price_source_failure_suspends_direction(self):
        verdict = w._crypto_direction(snap(verified=False), NOW)
        self.assertEqual(verdict["direction"], "판단 보류")

    def test_provisional_flow_suspends_direction(self):
        verdict = w._crypto_direction(snap(etf_complete=False), NOW)
        self.assertEqual(verdict["direction"], "판단 보류")

    def test_alert_starts_with_verdict_and_omits_static_nvidia(self):
        signal = (
            "암호화폐",
            "BTC ETF 최근 5거래일 순유입에서 순유출로 전환",
            "이전 302.9 → 최신 -202.4",
            "기대감",
            "ETF",
            w.FARSIDE_BTC,
        )
        with patch.object(w, "_read_official_fx", return_value={"rate": 1335.3, "date": "2026-10-30"}):
            text = w.build_alert([signal], NOW, snap())
        self.assertIn("단기 하락 압력 우세", text)
        self.assertLess(text.index("[지금 방향"), text.index("[이번에 실제"))
        self.assertIn("원화 환산", text)
        self.assertNotIn("63.06B", text)
        self.assertIn("85,000달러", text)

    def test_technical_only_alert_does_not_claim_market_direction(self):
        tech = (
            "감시원천 이상",
            "암호화폐 가격 2회 연속 조회 실패",
            "투자판정 보류",
            "기술 경보",
            "다음 조회",
            None,
        )
        text = w.build_alert([tech], NOW, snap())
        self.assertIn("기술 알림", text)
        self.assertNotIn("단기 하락 압력 우세", text)
        self.assertNotIn("63.06B", text)


    def test_partial_large_etf_flow_is_not_prematurely_sent(self):
        prior = {"crypto": {"btc_etf": flow(date="2026-11-19", daily=-582.2, five=-1306.2)}}
        provisional = flow(date="2026-11-20", daily=-669.2, five=-1790.0, status="partial")
        provisional["previous_five_day_usd_m"] = -1306.2
        provisional["trigger_ready"] = True
        self.assertEqual(w.build_signals(prior, {"crypto": {"btc_etf": provisional}}, []), [])
        final = dict(provisional, status="complete", five_day_complete=True)
        hits = w.build_signals(prior, {"crypto": {"btc_etf": final}}, [])
        self.assertEqual(len(hits), 1)
        self.assertIn("당일 큰 규모", hits[0][1])

    def test_etf_delivery_event_identity_is_stable(self):
        event = ("암호화폐", "BTC ETF 당일 큰 규모의 순유출", "test", "", "", w.FARSIDE_BTC)
        snapshot = {"crypto": {"btc_etf": flow(date="2026-11-20", daily=-669.2, five=-1790.0)}}
        key = w._signal_delivery_key(event, snapshot, NOW)
        self.assertEqual(key, "BTC|2026-11-20|large_daily|out")

    def test_nvidia_latest_official_release_is_detectable_separately_from_10q(self):
        link = "https://nvidianews.nvidia.com/news/nvidia-announces-financial-results-for-third-quarter-fiscal-2027"
        rss = ('<rss><channel><item><title>NVIDIA Announces Financial Results for Third Quarter Fiscal 2027</title>'
               '<pubDate>Tue, 17 Nov 2026 21:20:00 GMT</pubDate>'
               '<link>' + link + '</link></item></channel></rss>')
        body = "<html><body>Revenue of $115.8 billion, up 103 percent from a year ago.</body></html>"
        def official_fetch(url, *args, **kwargs):
            return rss.encode() if url == w.NVIDIA_EARNINGS_RSS else body.encode()
        with patch.object(w, "fetch", side_effect=official_fetch):
            release, errors = w.nvidia_earnings_snapshot()
        self.assertFalse(errors, errors)
        self.assertTrue(release["verified"])
        self.assertEqual(release["revenue_b"], 115.8)
        self.assertEqual(release["date"], "2026-11-18")

    def test_one_unconfirmed_news_source_does_not_poison_future_corroboration(self):
        published = dt.datetime.now(w.KST).isoformat(timespec="seconds")
        reuters = {
            "title": "Microsoft raises AI capex guidance 10% for data center buildout",
            "description": "AI capex guidance increased", "source": "Reuters",
            "link": "https://example.com/official-article-a", "published": published,
        }
        bloomberg = {
            "title": "Microsoft raises AI capex guidance 10% for data center buildout",
            "description": "AI capex guidance increased", "source": "Bloomberg",
            "link": "https://example.com/official-article-b", "published": published,
        }
        def single_source(query):
            return [dict(reuters)] if query.startswith('"Microsoft"') else []
        def two_sources(query):
            return [dict(reuters), dict(bloomberg)] if query.startswith('"Microsoft"') else []
        with patch.object(w, "google_news", side_effect=single_source):
            alerts, remembered, errors = w.high_signal_news(set())
        self.assertFalse(alerts)
        self.assertFalse(remembered)
        self.assertFalse(errors)
        with patch.object(w, "google_news", side_effect=two_sources):
            alerts, remembered, errors = w.high_signal_news(remembered)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(remembered, set())
        self.assertFalse(errors)
        self.assertEqual(w.rendered_news_keys(alerts, []), set())
        signal = (alerts[0]["category"], "검증 뉴스", "", "", "", alerts[0]["link"])
        self.assertGreaterEqual(len(w.rendered_news_keys(alerts, [signal])), 2)



    def test_price_rally_with_negative_etf_five_day_is_mixed_not_certain_down(self):
        current = snap(btc=61433, five=-1790)
        current["crypto"]["prices"]["BTC"]["change24"] = 3.03
        current["crypto"]["btc_etf"]["date"] = "2026-11-20"
        now = dt.datetime(2026, 11, 23, 17, 51, tzinfo=w.KST)
        result = w._crypto_direction(current, now)
        self.assertIn("혼조", result["direction"])
        self.assertIn("반등", result["reason"])
        self.assertNotIn("단기 하락 압력 우세", result["direction"])
        self.assertIn("반대", result["counter"])

    def test_official_fx_is_report_date_not_etf_trade_date(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            path = root / "data" / "korea_market_stress_watch_state.json"
            path.parent.mkdir(parents=True)
            row = {"snapshot": {"usdkrw": {"ecos_official": {
                "date": "2026-11-23", "value": 1337.3,
                "stat_code": "731Y001", "item_code": "0000001",
            }}}}
            path.write_text(json.dumps(row), encoding="utf-8")
            with patch.object(w, "ROOT", root):
                fx = w._read_official_fx("2026-11-23")
        self.assertEqual(fx["rate"], 1337.3)
        self.assertEqual(fx["date"], "2026-11-23")
        self.assertEqual(fx["source"], "한국은행 ECOS")

    def test_ecb_official_cross_rate_fallback(self):
        csv_text = (
            "CURRENCY,TIME_PERIOD,OBS_VALUE\n"
            "KRW,2026-11-20,1472.04\n"
            "USD,2026-11-20,1.0990\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(w, "ROOT", pathlib.Path(directory)):
                with patch.object(w, "fetch", return_value=csv_text.encode("utf-8")):
                    fx = w._read_official_fx("2026-11-23")
        self.assertEqual(fx["source"], "유럽중앙은행 ECB")
        self.assertEqual(fx["method"], "KRW/EUR ÷ USD/EUR 교차환산")
        self.assertAlmostEqual(fx["rate"], 1472.04 / 1.0990, places=3)

    def test_every_usd_amount_gets_krw_annotation_without_html_url_edits(self):
        sample = (
            '<b>BTC 61,433달러</b> · 적정가 85,000달러 '
            '· ETF -17억9,000만달러 · 달러 집계 -1,306.2백만달러 '
            '· NVIDIA $115.8B · ETH 1,722달러\n'
            '• 환율 1달러=1,337.30원\n'
            '<a href="https://site.example/path?x=$115.8B">원문</a>'
        )
        result = w._append_krw_to_text(sample, {"rate": 1337.3})
        for value in ("61,433달러", "85,000달러", "-17억9,000만달러",
                      "-1,306.2백만달러", "$115.8B", "1,722달러"):
            self.assertIn(value + "(약 ", result, value)
        self.assertIn("1달러=1,337.30원", result)
        self.assertIn('href="https://site.example/path?x=$115.8B"', result)
        self.assertEqual(result.count("(약 "), 6)
        self.assertAlmostEqual(w._usd_token_value("-17억9,000만달러"), -1790000000)
        self.assertAlmostEqual(w._usd_token_value("8만5,000달러"), 85000)

    def test_alert_currency_direction_and_source_period_labels(self):
        current = snap(btc=61433, five=-1790)
        current["crypto"]["prices"]["BTC"]["change24"] = 3.03
        current["crypto"]["btc_etf"]["date"] = "2026-11-20"
        current["crypto"]["btc_etf"]["daily_usd_m"] = -669.2
        now = dt.datetime(2026, 11, 23, 17, 51, tzinfo=w.KST)
        signal = (
            "암호화폐", "BTC ETF 당일 큰 규모의 순유출",
            "이전 -1,306.2백만달러 → 최근 -1,790.0백만달러; 당일 -669.2백만달러",
            "자금 확인", "다음 ETF 자료 확인", w.FARSIDE_BTC,
        )
        message = w.build_alert(
            [signal], now, current,
            {"rate": 1337.3, "date": "2026-11-23", "source": "한국은행 ECOS"},
        )
        self.assertIn("혼조 — 가격 반등·ETF 자금 순유출", message)
        self.assertIn("반대 근거", message)
        self.assertIn("판단 신뢰수준", message)
        self.assertIn("85,000달러(약 ", message)
        self.assertIn("61,433달러(약 ", message)
        self.assertIn("-1,306.2백만달러(약 ", message)
        self.assertIn("2026-11-23 한국은행 ECOS", message)
        self.assertIn("1달러=1,337.30원", message)

    def test_alert_reads_fx_at_alert_date_not_older_etf_date(self):
        with patch.object(w, "_read_official_fx", return_value={"rate": 1337.3, "date": "2026-10-31", "source": "한국은행 ECOS"}) as fx:
            w.build_alert(
                [("암호화폐", "ETF 순유출", "ETF 자금 감소", "", "", None)],
                NOW, snap(),
            )
        fx.assert_called_once_with("2026-10-31")



    def test_news_rss_retry_and_valid_empty(self):
        good = b"<rss><channel><title>News</title></channel></rss>"
        with patch.object(w, "fetch", side_effect=[TimeoutError("temporary"), good]) as fetch:
            with patch.object(w.time, "sleep"):
                self.assertEqual(w.google_news("test"), [])
            self.assertEqual(fetch.call_count, 2)
        with patch.object(w, "fetch", return_value=b"<html><body>error</body></html>"):
            with patch.object(w.time, "sleep"):
                with self.assertRaises(ValueError):
                    w.google_news("test")

    def test_complete_rolling_window_can_trigger_after_prior_partial_window(self):
        current = flow()
        before = dict(current, five_day_complete=False, trigger_ready=False)
        hits = w.build_signals({"crypto": {"btc_etf": before}}, {"crypto": {"btc_etf": current}}, [])
        self.assertEqual(len(hits), 1)

    def test_alert_renders_every_selected_signal(self):
        signals = [("DRAM", f"검증 사건 {i}", "내용", "의미", "다음", None)
                   for i in range(1, 16)]
        body = w.build_alert(signals, NOW, snap(),
                             {"rate": 1337.3, "date": "2026-10-30", "source": "한국은행 ECOS"})
        self.assertIn("15. <b>DRAM · 검증 사건 15</b>", body)
        self.assertIn("13. <b>DRAM · 검증 사건 13</b>", body)

    def test_invalid_existing_state_is_not_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "state.json"
            path.write_text("{broken", encoding="utf-8")
            with patch.object(w, "STATE", path):
                with self.assertRaises(ValueError):
                    w.load_state()

    def test_nvidia_balance_sheet_comparison_is_not_yoy(self):
        before = {"nvidia_sec": {"q10_url": "https://example.com/old"}}
        after = {"nvidia_sec": {"q10_url": "https://example.com/new", "parsed_ok": True,
                                "accounts_receivable_m": 81033, "accounts_receivable_prev_m": 38466,
                                "revenue_q_m": 115844, "revenue_q_prev_m": 57006}}
        hits = w.build_signals(before, after, [])
        self.assertEqual(len(hits), 1)
        self.assertIn("직전 회계연도말 대비", hits[0][2])


    def test_nvidia_empty_rss_official_archive_is_healthy_not_new_release(self):
        title = "NVIDIA Announces Financial Results for Third Quarter Fiscal 2027"
        url = "https://nvidianews.nvidia.com/news/nvidia-announces-financial-results-for-third-quarter-fiscal-2027"
        old = {"title": title, "url": url, "date": "2026-11-18", "revenue_b": 115.8, "verified": False}
        listing = f'<html><a href="{url}">{title}</a></html>'.encode()
        article = f"<h1>{title}</h1><p>November 17, 2026</p><p>Revenue of $115.8 billion</p>".encode()
        def source(address, *args, **kwargs):
            if address == w.NVIDIA_EARNINGS_RSS:
                return b"<rss><channel><title>News</title></channel></rss>"
            if address == w.NVIDIA_EARNINGS_ARCHIVE:
                return listing
            if address == url:
                return article
            raise AssertionError(address)
        with patch.object(w, "fetch", side_effect=source):
            result, errors = w.nvidia_earnings_snapshot(old)
        self.assertFalse(errors, errors)
        self.assertTrue(result["verified"])
        self.assertEqual(result["source"], "공식 뉴스 보관함")
        self.assertEqual(result["date"], old["date"])
        self.assertEqual(w.build_signals({"nvidia_earnings": old}, {"nvidia_earnings": result}, []), [])
        self.assertEqual(w._earnings_canonical_key(title), "source|166d6124867c787b073a2d783f59c567")

    def test_nvidia_rss_and_archive_failure_uses_ir(self):
        title = "NVIDIA Announces Financial Results for Third Quarter Fiscal 2027"
        url = "https://investor.nvidia.com/news/press-release-details/2026/NVIDIA-Announces-Financial-Results-for-Third-Quarter-Fiscal-2027/default.aspx"
        old = {"title": title, "date": "2026-11-18", "revenue_b": 115.8}
        def source(address, *args, **kwargs):
            if address in (w.NVIDIA_EARNINGS_RSS, w.NVIDIA_EARNINGS_ARCHIVE):
                raise TimeoutError("unavailable")
            if address == w.NVIDIA_FINANCIAL_REPORTS:
                return f'<a href="{url}">Read More</a>'.encode()
            if address == url:
                return f"<h1>{title}</h1><p>November 17, 2026</p><p>Revenue of $115.8 billion</p>".encode()
            raise AssertionError(address)
        with patch.object(w, "fetch", side_effect=source):
            result, errors = w.nvidia_earnings_snapshot(old)
        self.assertFalse(errors, errors)
        self.assertTrue(result["verified"])
        self.assertEqual(result["source"], "공식 재무보고서")
        self.assertEqual(w.build_signals({"nvidia_earnings": old}, {"nvidia_earnings": result}, []), [])

    def test_nvidia_all_sources_fail_preserves_last_result_stale(self):
        old = {"title": "NVIDIA Announces Financial Results for Third Quarter Fiscal 2027",
               "date": "2026-11-18", "revenue_b": 115.8, "verified": True}
        with patch.object(w, "fetch", side_effect=TimeoutError("offline")):
            result, errors = w.nvidia_earnings_snapshot(old)
        self.assertTrue(errors)
        self.assertFalse(result["verified"])
        self.assertTrue(result["stale_due_to_error"])
        self.assertEqual(result["revenue_b"], 115.8)
        self.assertEqual(result["date"], old["date"])

    def test_nvidia_older_listing_does_not_mark_recovery(self):
        old = {"title": "NVIDIA Announces Financial Results for Third Quarter Fiscal 2027",
               "date": "2026-11-18", "revenue_b": 115.8, "verified": False}
        def source(address, *args, **kwargs):
            if address == w.NVIDIA_EARNINGS_RSS:
                return b"<rss><channel/></rss>"
            return b'<a href="https://nvidianews.nvidia.com/news/nvidia-announces-financial-results-for-second-quarter-fiscal-2027">NVIDIA Announces Financial Results for Second Quarter Fiscal 2027</a>'
        with patch.object(w, "fetch", side_effect=source):
            result, errors = w.nvidia_earnings_snapshot(old)
        self.assertTrue(errors)
        self.assertFalse(result["verified"])
        self.assertEqual(result["title"], old["title"])

    def test_nvidia_fourth_quarter_title_has_stable_period_identity(self):
        self.assertEqual(w._earnings_period("NVIDIA Announces Financial Results for Fourth Quarter and Fiscal 2027"), (2027, 4))


    def test_treasury_empty_first_table_and_valid_second_table(self):
        body = b"<table></table><table><tr><th>Date</th><th>10 Yr</th></tr><tr><td>12/08/2026</td><td>5.01</td></tr><tr><td>12/09/2026</td><td>4.92</td></tr></table>"
        with patch.object(w, "fetch", return_value=body):
            result = w.treasury_10y(w.TREASURY_NOMINAL)
        self.assertEqual(result["date"], "2026-12-09")
        self.assertEqual(result["value"], 4.92)
        self.assertEqual(len(result["history"]), 2)

    def test_fred_fallback_matches_nominal_and_real_observation_dates(self):
        def source(url, *args, **kwargs):
            if "DGS10" in url:
                return b"observation_date,DGS10\n2026-12-08,5.01\n2026-12-09,4.92\n2026-12-10,4.95\n"
            if "DFII10" in url:
                return b"observation_date,DFII10\n2026-12-08,2.88\n2026-12-09,2.81\n2026-12-10,.\n"
            return b"<table></table>"
        with patch.object(w, "_fresh_enough", return_value=True), patch.object(w, "fetch", side_effect=source):
            rates, errors = w.rates_snapshot()
        self.assertFalse(errors, errors)
        self.assertEqual(rates["nominal10y"]["date"], "2026-12-09")
        self.assertEqual(rates["real10y"]["date"], "2026-12-09")
        self.assertEqual(rates["nominal10y"]["value"], 4.92)
        self.assertEqual(rates["real10y"]["value"], 2.81)

    def test_report_from_confirmed_historical_event_and_mocked_upload(self):
        import os
        import hashlib
        from PIL import Image
        from scripts import wonyotti_90d_report as report
        # Frozen actual watcher state: commit 893f367, delivered message 4795.
        current = json.loads(RECORDED_SNAPSHOT)
        now = dt.datetime.fromisoformat(current["updated_at_kst"])
        previous = {"crypto":{"btc_etf":{"date":"2026-12-09","daily_usd_m":177.1,"five_day_usd_m":-442.0}}}
        signals = w.build_signals(previous, current, [])
        signals = [s for s in signals if "BTC ETF" in s[1]]
        self.assertEqual(len(signals), 1)
        fx = {"rate":1319.60, "date":"2026-12-11", "source":"한국은행 ECOS", "method":"직접 고시"}
        body = w.build_alert(signals, now, current, fx)
        with tempfile.TemporaryDirectory() as directory:
            out = pathlib.Path(directory)
            m = report.render(signals, previous, current, now, fx, body, out=out)
            self.assertEqual(m["quality"], "pass")
            self.assertGreaterEqual(m["chart_count"], 3)
            self.assertEqual(m["charts"][0]["rows"][0][1], -442)
            self.assertEqual(m["charts"][0]["rows"][1][1], 232.8)
            self.assertAlmostEqual(m["charts"][0]["rows"][1][1]-m["charts"][0]["rows"][0][1],674.8)
            self.assertIn("최신 거래일 자체는 순유출",body)
            self.assertEqual(m["charts"][1]["rows"],[("구간에서 제외 12-03",-715.6),("새로 반영 12-10",-40.8)])
            self.assertTrue(1 <= len(m["pages"]) <= 10)
            for page in m["pages"]:
                p = out / page["name"]
                self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),page["sha256"])
                with Image.open(p) as im:
                    self.assertEqual(im.size,(page["width"],page["height"]))
                    self.assertEqual(im.width,1080)
                    self.assertTrue(480 <= im.height <= 1900)
                    im.verify()
            class Response:
                def __enter__(self): return self
                def __exit__(self,*args): return None
                def read(self):
                    messages=[{"message_id":1000+i,"chat":{"id":123},"photo":[{"file_id":f"mock{i}","width":p["width"],"height":p["height"]}]} for i,p in enumerate(m["pages"])]
                    return json.dumps({"ok":True,"result":messages[0] if len(messages)==1 else messages}).encode()
            receipt=out / "receipt.json"
            with patch.object(report,"OUT",out), patch.object(report,"RECEIPT",receipt), patch.dict(os.environ,{"TELEGRAM_BOT_TOKEN":"mock","TELEGRAM_CHAT_ID":"123"}), patch.object(report.urllib.request,"urlopen",return_value=Response()) as send:
                with patch("builtins.print"):
                    report.send_report(out / "wonyotti_90d_report_manifest.json")
                self.assertEqual(send.call_count,1)
                req=send.call_args.args[0]
                if len(m["pages"]) == 1:
                    self.assertTrue(req.full_url.endswith("/sendPhoto"))
                    self.assertIn(b'name="photo"; filename=',req.data)
                else:
                    self.assertTrue(req.full_url.endswith("/sendMediaGroup"))
                    self.assertIn(b'"type": "photo"',req.data)
                self.assertNotIn(b'"type": "document"',req.data)
                self.assertNotIn(b'name="document"; filename=',req.data)
            saved=json.loads(receipt.read_text())
            self.assertEqual(saved["expected_count"],len(m["pages"]))
            self.assertEqual(saved["media_type"],"photo")
            self.assertEqual(saved["png_sha256"],[p["sha256"] for p in m["pages"]])
            # An actual PNG preview is generated for visual inspection only. It is never selected for delivery.
            if os.getenv("WONYOTTI_PREVIEW") == "1":
                report.render(signals, previous, current, now, fx, body, out=w.OUT, prefix="wonyotti_90d_preview_")


    def test_inline_photo_receipts_and_fail_closed(self):
        import os
        import hashlib
        from PIL import Image
        from scripts import wonyotti_90d_report as report

        class Response:
            def __init__(self, payload): self.payload=payload
            def __enter__(self): return self
            def __exit__(self,*args): return None
            def read(self): return json.dumps(self.payload).encode()

        with tempfile.TemporaryDirectory() as directory:
            out=pathlib.Path(directory)
            receipt=out / "receipt.json"
            manifest=out / "manifest.json"
            pages=[]
            for i in range(2):
                p=out / f"page{i}.png"
                Image.new("RGB",(1080,600),"white").save(p)
                pages.append({"name":p.name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"width":1080,"height":600})
            def photo(mid=1000, chat=123):
                return {"message_id":mid,"chat":{"id":chat},"photo":[{"file_id":"mock","width":720,"height":400}]}
            with patch.object(report,"OUT",out), patch.object(report,"RECEIPT",receipt), patch.dict(os.environ,{"TELEGRAM_BOT_TOKEN":"mock","TELEGRAM_CHAT_ID":"123"}):
                for count in (1,2):
                    manifest.write_text(json.dumps({"quality":"pass","pages":pages[:count],"sources":[],"observed_at":"2026-12-11T18:51:00+09:00"}))
                    messages=[photo(1000+i) for i in range(count)]
                    with patch.object(report.urllib.request,"urlopen",return_value=Response({"ok":True,"result":messages[0] if count==1 else messages})) as send, patch("builtins.print"):
                        report.send_report(manifest)
                        self.assertEqual(send.call_count,1)
                        req=send.call_args.args[0]
                        self.assertTrue(req.full_url.endswith("/sendPhoto" if count==1 else "/sendMediaGroup"))
                        self.assertNotIn(b'"type": "document"',req.data)
                        self.assertIn(b'name="photo"; filename=' if count==1 else b'"type": "photo"',req.data)
                    saved=json.loads(receipt.read_text())
                    self.assertEqual(saved["message_ids"],[1000+i for i in range(count)])
                    self.assertEqual(saved["png_sha256"],[p["sha256"] for p in pages[:count]])
                    receipt.unlink()
                for result in (
                    [photo(1000),{"message_id":1001,"chat":{"id":123},"document":{"file_name":"page1.png","file_id":"mock"}}],
                    [photo(1000),photo(1001,999)],
                    [photo(1000),photo(1000)],
                    [photo(1000)],
                    [photo(1000),{"message_id":1001,"chat":{"id":123},"photo":[]}],
                ):
                    with patch.object(report.urllib.request,"urlopen",return_value=Response({"ok":True,"result":result})) as send:
                        with self.assertRaises(RuntimeError): report.send_report(manifest)
                        self.assertEqual(send.call_count,1)
                    self.assertFalse(receipt.exists())

    def test_recover_verified_missed_daily_rate_event_without_duplicate(self):
        now=dt.datetime(2026,12,11,18,44,tzinfo=w.KST)
        dates=["2026-11-30","2026-12-01","2026-12-02","2026-12-03","2026-12-04","2026-12-07","2026-12-08","2026-12-09"]
        values=[[4.93,5.06,5.07,5.08,5.01,5.01,5.01,4.92],[2.78,2.88,2.91,2.95,2.90,2.89,2.88,2.81]]
        snapshot={"health":{"rates":True},"rates":{key:{"date":dates[-1],"value":values[i][-1],"history":[{"date":d,"value":v} for d,v in zip(dates,values[i])]} for i,key in enumerate(("nominal10y","real10y"))}}
        events,covered=w.rate_replay_signals("2026-11-30",snapshot,set(),now)
        self.assertTrue(covered)
        self.assertEqual(len(events),1)
        self.assertIn("2026-12-01 과거 누락 복구",events[0][1])
        self.assertIn("+13.0bp",events[0][2])
        self.assertIn("+10.0bp",events[0][2])
        key=w._signal_delivery_key(events[0],snapshot,now)
        self.assertEqual(key,"rates|historical|2026-12-01")
        self.assertEqual(w.rate_replay_signals("2026-11-30",snapshot,{key},now),([],True))
        self.assertEqual(w.rate_replay_signals("2026-11-01",snapshot,set(),now),([],False))
        from scripts import wonyotti_90d_report as report
        charts=report.chart_specs(events,{},snapshot,now)
        self.assertEqual(charts[0]["rows"],[("2026-11-30",4.93),("2026-12-01",5.06)])
        self.assertEqual(charts[1]["rows"],[("2026-11-30",2.78),("2026-12-01",2.88)])
        with tempfile.TemporaryDirectory() as directory:
            body=w.build_alert(events,now,snapshot,{"date":"2026-12-11","source":"한국은행 ECOS","rate":1319.6})
            self.assertIn("과거 누락 복구",body)
            self.assertIn("최신 별도 확인",body)
            manifest=report.render(events,{},snapshot,now,{"date":"2026-12-11","source":"한국은행 ECOS","rate":1319.6},body,out=pathlib.Path(directory))
            self.assertEqual(manifest["chart_count"],2)

    def test_material_same_date_etf_revision_is_not_blocked_by_prior_flip(self):
        current=json.loads(RECORDED_SNAPSHOT)
        previous=json.loads(RECORDED_SNAPSHOT)
        previous["etf_notified_event_keys"]=["BTC|2026-12-10|flow5_flip|in"]
        current["crypto"]["btc_etf"]["daily_usd_m"]=-86.3
        current["crypto"]["btc_etf"]["five_day_usd_m"]=187.3
        signals=w.build_signals(previous,current,[])
        self.assertEqual(len(signals),1)
        self.assertIn("확정 집계 정정",signals[0][1])
        selected,keys=w.deduplicate_etf_events(signals,current["crypto"],previous["etf_notified_event_keys"])
        self.assertEqual(len(selected),1)
        self.assertIn(w._signal_delivery_key(signals[0],current,dt.datetime.fromisoformat(current["updated_at_kst"])),keys)
        self.assertEqual(w.deduplicate_etf_events(signals,current["crypto"],keys)[0],[])
        from scripts import wonyotti_90d_report as report
        charts=report.chart_specs(signals,previous,current,dt.datetime.fromisoformat(current["updated_at_kst"]))
        self.assertEqual(charts[0]["rows"],[("정정 이전",232.8),("정정 이후",187.3)])
        self.assertEqual(charts[1]["rows"],[("정정 이전",-40.8),("정정 이후",-86.3)])


RECORDED_SNAPSHOT = "{\"updated_at_kst\":\"2026-12-11T18:20:10+09:00\",\"crypto\":{\"derivatives\":{\"BTCUSDT\":{\"funding\":0.0000239,\"index_price\":46644.11,\"mark_price\":46623.3,\"last_price\":46614.7,\"open_interest\":709990450,\"open_interest_value\":3304727228.4936,\"turnover24h\":722824925853,\"source\":\"Gate.io Futures API\"},\"ETHUSDT\":{\"funding\":0.0000713,\"index_price\":1446.14,\"mark_price\":1445.55,\"last_price\":1445.42,\"open_interest\":76778114,\"open_interest_value\":1106411011.797,\"turnover24h\":198292047133,\"source\":\"Gate.io Futures API\"},\"SOLUSDT\":{\"funding\":0.0000417,\"index_price\":57.082,\"mark_price\":57.06,\"last_price\":57.05,\"open_interest\":7283256,\"open_interest_value\":414271601.28,\"turnover24h\":4749706138,\"source\":\"Gate.io Futures API\"}},\"prices\":{\"BTC\":{\"usd\":46592.24,\"change24\":-2.1553335540581298,\"volume24\":30261991363.354492,\"verified\":true,\"source_count\":3,\"sources\":{\"CoinGecko\":46591,\"Coinbase\":46592.24,\"Gate.io Spot\":46655},\"dispersion_pct\":0.13736192979775175},\"ETH\":{\"usd\":1443.78,\"change24\":-0.9640431298908011,\"volume24\":8890121121.139948,\"verified\":true,\"source_count\":3,\"sources\":{\"CoinGecko\":1443.78,\"Coinbase\":1443.69,\"Gate.io Spot\":1446.63},\"dispersion_pct\":0.20363213231933222},\"SOL\":{\"usd\":57.03,\"change24\":-4.5262332861299,\"volume24\":2442041763.6671777,\"verified\":true,\"source_count\":3,\"sources\":{\"CoinGecko\":56.99,\"Coinbase\":57.03,\"Gate.io Spot\":57.08},\"dispersion_pct\":0.15781167806417026}},\"price_verified\":true,\"price_sources\":[\"CoinGecko\",\"Coinbase\",\"Gate.io Spot\"],\"price_trigger_ready\":true,\"btc_etf\":{\"date\":\"2026-12-10\",\"daily_usd_m\":-40.8,\"status\":\"complete\",\"reported_funds\":12,\"missing_funds\":0,\"five_day_usd_m\":232.8,\"five_day_dates\":[\"2026-12-04\",\"2026-12-07\",\"2026-12-08\",\"2026-12-09\",\"2026-12-10\"],\"five_day_complete\":true,\"previous_five_day_usd_m\":-442,\"previous_five_day_dates\":[\"2026-12-03\",\"2026-12-04\",\"2026-12-07\",\"2026-12-08\",\"2026-12-09\"],\"previous_five_day_complete\":true,\"source_url\":\"https://farside.co.uk/bitcoin-etf-flow-all-data/\",\"stable_obs\":1,\"trigger_ready\":true},\"eth_etf\":{\"date\":\"2026-12-10\",\"daily_usd_m\":19.1,\"status\":\"complete\",\"reported_funds\":11,\"missing_funds\":0,\"five_day_usd_m\":-88.7,\"five_day_dates\":[\"2026-12-04\",\"2026-12-07\",\"2026-12-08\",\"2026-12-09\",\"2026-12-10\"],\"five_day_complete\":true,\"previous_five_day_usd_m\":null,\"previous_five_day_dates\":[\"2026-12-03\",\"2026-12-04\",\"2026-12-07\",\"2026-12-08\",\"2026-12-09\"],\"previous_five_day_complete\":false,\"source_url\":\"https://farside.co.uk/ethereum-etf-flow-all-data/\",\"stable_obs\":1,\"trigger_ready\":true}},\"health\":{\"crypto_prices\":true,\"crypto_derivatives\":true,\"btc_etf\":true,\"eth_etf\":true,\"rates\":false,\"nvidia_10q\":true,\"nvidia_earnings\":true,\"news_search\":true,\"fx_conversion\":true}}"


if __name__ == "__main__":
    unittest.main()
