from __future__ import annotations

import io
import hashlib
import datetime as dt
import html
import json
import os
import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from scripts import crypto_etf_chart_telegram as sender
from scripts import crypto_etf_flow_chart as chart
from scripts import crypto_liquidity_watch as watcher


class Response:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


class CryptoFlowChartTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        days = watcher.expected_nyse_dates(dt.date(2026, 5, 28), dt.date(2026, 11, 27))
        assert len(days) == 128
        headings = ["Date", *watcher.FUND_TICKERS, "Total"]
        table = ["<table><tr>" + "".join(f"<th>{html.escape(x)}</th>" for x in headings) + "</tr>"]
        for index, day in enumerate(days):
            value = f"{(index % 9) - 5}.0"
            cells = [day.strftime("%d %b %Y"), value, *(["0.0"] * 11), value]
            table.append("<tr>" + "".join(f"<td>{html.escape(x)}</td>" for x in cells) + "</tr>")
        table.append("</table>")
        cls.synthetic_html = "".join(table).encode("utf-8")

    def test_correct_direction_when_both_periods_are_outflows(self):
        self.assertEqual(chart.direction(-2312.3, -1306.2), "순유출 규모 확대")
        self.assertEqual(chart.direction(-389, -453), "순유출 규모 축소")
        self.assertEqual(chart.direction(-1, 1), "순유입 → 순유출")

    def test_missing_fund_chart_label_tracks_arkb_tbit_rename(self):
        tickers = list(watcher.FUND_TICKERS)
        before = watcher.fund_ticker_labels_for_date(dt.date(2026, 12, 14))
        after = watcher.fund_ticker_labels_for_date(dt.date(2026, 12, 15))
        self.assertEqual(before[3], "ARKB")
        self.assertEqual(after[3], "TBIT")
        cells = ["0.0"] * (len(tickers) + 1)
        cells[3] = "-"
        missing = chart.missing_source_tickers_by_date(
            [{"date": "2026-12-16", "ticker_labels": after, "source_cells": cells}],
            tickers,
        )
        self.assertEqual(missing["2026-12-16"], ["TBIT"])
        legacy = chart.missing_source_tickers_by_date(
            [{"date": "2026-12-14", "source_cells": cells}], tickers
        )
        self.assertEqual(legacy["2026-12-14"], ["ARKB"])

    def test_rate_conversion_uses_decimal_rounding(self):
        self.assertEqual(chart.krw_text(-389, "1342.70"), "-5,223억원")
        self.assertEqual(chart.krw_text(-6268.8, "1342.70"), "-8조 4,171억원")
        self.assertEqual(chart.amount_label(-160.8, None), "-160.8백만달러 (원화 환산 확인 불가)")
        self.assertEqual(chart.krw_note(-160.8, None), "원화 환산 확인 불가")

    def test_prior_official_fx_allowed_but_future_or_stale_rejected(self):
        fx = {"rate_krw_per_usd": "1342.7", "date": "2026-11-25", "source": "한국은행 ECOS"}
        self.assertEqual(chart.validate_fx(fx, "2026-11-27"), chart.number("1342.7"))
        for bad in ("2026-11-28", "2026-11-19"):
            with self.subTest(fx_date=bad), self.assertRaisesRegex(ValueError, "within seven days"):
                chart.validate_fx({**fx, "date": bad}, "2026-11-27")

    def test_stale_run_and_unreconciled_source_never_create_an_image(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "state.json"
            series = root / "series.json"
            fx = root / "fx.jsonl"
            output = root / "chart.png"
            state.write_text(json.dumps({"btc_etf": {"date": "2026-11-27"}, "errors": []}), encoding="utf-8")
            fx.write_text(json.dumps({"rate": 1342.7, "date": "2026-11-27", "requested_date": "2026-11-27", "source": "한국은행 ECOS"}) + "\n", encoding="utf-8")
            rows = [{"date": f"2026-11-{day:02d}", "total_usd_m": 0,
                     "source_cells": ["0.0"] * 13} for day in range(18, 28)]
            data = {"run_id": "old", "rows": rows,
                    "ticker_order": list(watcher.FUND_TICKERS)}
            series.write_text(json.dumps(data), encoding="utf-8")
            args = ["chart", "--state", str(state), "--series", str(series), "--fx-log", str(fx),
                    "--output", str(output), "--run-id", "new"]
            with patch.object(sys, "argv", args), self.assertRaisesRegex(ValueError, "current workflow"):
                chart.main()
            self.assertFalse(output.exists())
            data["run_id"] = "new"
            data["rows"][-1]["source_cells"][0] = "1.0"
            series.write_text(json.dumps(data), encoding="utf-8")
            with patch.object(sys, "argv", args), self.assertRaisesRegex(ValueError, "daily fund sum mismatch"):
                chart.main()
            self.assertFalse(output.exists())

    def test_partial_rows_render_only_when_alert_declares_them(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            history = root / "history.json"
            fx = root / "fx.jsonl"
            output = root / "chart.png"
            with patch.object(watcher, "fetch", return_value=self.synthetic_html), patch.dict(os.environ, {"GITHUB_RUN_ID": "partial-run"}):
                etf = watcher.btc_etf_flow(chart_history_path=history)
            data = json.loads(history.read_text(encoding="utf-8"))
            partial_dates = []
            for row in data["rows"][-3:]:
                # This cell is a published zero in the fixture. Removing it must not change the reported subtotal.
                row["source_cells"][1] = "-"
                partial_dates.append(row["date"])
            history.write_text(json.dumps(data), encoding="utf-8")
            state = {"btc_etf": etf, "rates": {}, "errors": [], "updated_at_kst": "2026-11-30T09:55:47+09:00"}
            fx.write_text(json.dumps({"rate": 1342.7, "date": etf["date"], "requested_date": etf["date"], "source": "한국은행 ECOS"}) + "\n", encoding="utf-8")
            state_path = root / "state.json"
            state_path.write_text(json.dumps(state), encoding="utf-8")
            args = ["chart", "--state", str(state_path), "--series", str(history), "--fx-log", str(fx),
                    "--run-id", "partial-run", "--output", str(output)]

            # A source gap not represented in the alert's completeness metadata blocks the chart.
            with patch.object(sys, "argv", args), self.assertRaisesRegex(ValueError, "partial-source coverage"):
                chart.main()
            self.assertFalse(output.exists())

            for key in ("1m", "2m", "3m"):
                window = etf["windows"][key]
                in_window = [day for day in partial_dates if window["start"] <= day <= window["end"]]
                window["partial_dates"] = in_window
                window["partial_days"] = len(in_window)
                if in_window:
                    window["status"] = "잠정"
            state_path.write_text(json.dumps(state), encoding="utf-8")
            with patch.object(sys, "argv", args):
                chart.main()
            with Image.open(output) as picture:
                self.assertEqual(picture.size, (1600, 2144))
                picture.verify()
            self.assertEqual(chart.source_row_coverage(data["rows"][-1], len(data["ticker_order"])), 11)

    def test_current_source_snapshot_renders_without_network_or_state_change(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            history = root / "history.json"
            with patch.object(watcher, "fetch", return_value=self.synthetic_html), patch.dict(os.environ, {"GITHUB_RUN_ID": "fixture-run"}):
                baseline = watcher.btc_etf_flow()
                observed = watcher.btc_etf_flow(chart_history_path=history)
            self.assertEqual(observed, baseline)
            self.assertEqual(len(json.loads(history.read_text(encoding="utf-8"))["rows"]), 64)
            state = root / "state.json"
            fx = root / "fx.log"
            output = root / "chart.png"
            state.write_text(json.dumps({"btc_etf": observed, "rates": {}, "errors": [], "updated_at_kst": "2026-11-30T09:55:47+09:00"}), encoding="utf-8")
            fx.write_text(json.dumps({"rate": 1342.7, "date": "2026-11-27", "requested_date": "2026-11-27", "source": "한국은행 ECOS"}), encoding="utf-8")
            args = ["chart", "--state", str(state), "--series", str(history), "--fx-log", str(fx), "--run-id", "fixture-run", "--output", str(output)]
            with patch.object(sys, "argv", args):
                chart.main()
            with Image.open(output) as picture:
                self.assertEqual(picture.size, (1600, 2144))
                picture.verify()

            fx.write_text(json.dumps({
                "krw_conversion": "deferred",
                "requested_date": observed["date"],
                "source": "한국은행 ECOS 원/미국달러(매매기준율)",
                "reason": "fixture: official lookup unavailable",
            }) + "\n", encoding="utf-8")
            usd_output = root / "chart-usd-only.png"
            args[-1] = str(usd_output)
            with patch.object(sys, "argv", args):
                chart.main()
            with Image.open(usd_output) as picture:
                self.assertEqual(picture.size, (1600, 2144))
                picture.verify()

            if os.getenv("CRYPTO_CHART_CI_ARTIFACT") == "1":
                target = Path("out/crypto_etf_flow_chart_ci.png")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(usd_output.read_bytes())

    def test_daily_chart_renders_when_calendar_history_is_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            history = root / "history.json"
            state_path = root / "state.json"
            fx = root / "fx.jsonl"
            output = root / "chart.png"

            def fetch_live_only(url, timeout=30):
                if url == watcher.FARSIDE_BTC_HISTORY_URL:
                    raise OSError("fixture: historical endpoint unavailable")
                return self.synthetic_html

            with patch.object(watcher, "fetch", side_effect=fetch_live_only), patch.dict(os.environ, {"GITHUB_RUN_ID": "window-unavailable-run"}):
                etf = watcher.btc_etf_flow(chart_history_path=history)
            self.assertTrue(all(not etf["windows"][key]["valid"] for key in ("1m", "2m", "3m")))
            self.assertTrue(history.is_file())
            evidence = json.loads(history.read_text(encoding="utf-8"))
            self.assertEqual(evidence["rows"][-1]["date"], etf["date"])
            self.assertGreaterEqual(len(evidence["rows"]), 10)

            state_path.write_text(json.dumps({
                "btc_etf": etf, "rates": {}, "errors": [],
                "updated_at_kst": "2026-11-30T09:55:47+09:00",
            }), encoding="utf-8")
            fx.write_text(json.dumps({
                "rate": 1342.7, "date": etf["date"], "requested_date": etf["date"],
                "source": "한국은행 ECOS",
            }) + "\n", encoding="utf-8")
            args = ["chart", "--state", str(state_path), "--series", str(history),
                    "--fx-log", str(fx), "--run-id", "window-unavailable-run",
                    "--output", str(output)]
            with patch.object(sys, "argv", args):
                chart.main()
            with Image.open(output) as picture:
                self.assertEqual(picture.size, (1600, 2144))
                picture.verify()
            if os.getenv("CRYPTO_CHART_CI_ARTIFACT") == "1":
                target = Path("out/crypto_etf_flow_chart_fallback_ci.png")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(output.read_bytes())

    def test_history_write_failure_does_not_break_existing_collection(self):
        with patch.object(watcher, "fetch", return_value=self.synthetic_html):
            baseline = watcher.btc_etf_flow()
            with patch.object(watcher, "atomic_write", side_effect=OSError("simulated")):
                observed = watcher.btc_etf_flow(chart_history_path=Path("unused.json"))
        self.assertEqual(observed, baseline)

    def test_photo_confirmation_and_uncertain_response_never_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            photo = root / "chart.png"
            Image.new("RGB", (40, 60), "white").save(photo)
            preparation = root / "preparation.json"
            receipt = root / "chart-receipt.json"
            preparation.write_text(json.dumps({"status": "generated", "photo_sha256": hashlib.sha256(photo.read_bytes()).hexdigest()}), encoding="utf-8")
            # The chart is deliberately sent before the ordinary text receipt exists.
            with patch.object(sender, "PHOTO", photo), patch.object(sender, "PREPARATION_STATUS", preparation), patch.object(sender, "CHART_RECEIPT", receipt):
                requests = []

                journal = Mock()
                journal.load.side_effect = lambda: ({}, None)

                def successful(req, timeout):
                    requests.append(req)
                    if isinstance(req, str):
                        return Response({"ok": True, "result": {"username": "expected_bot"}})
                    return Response({"ok": True, "result": {"message_id": 88, "date": 100, "chat": {"id": 123},
                                                            "caption": sender.CAPTION, "photo": [{"file_id": "mock"}]}})

                preparation.write_text(json.dumps({"status": "generated", "photo_sha256": "incorrect"}), encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "does not match"):
                    sender.send_chart("token", "123", "expected_bot", journal=journal, urlopen=successful)
                self.assertEqual(requests, [])
                preparation.write_text(json.dumps({"status": "generated", "photo_sha256": hashlib.sha256(photo.read_bytes()).hexdigest()}), encoding="utf-8")
                result = sender.send_chart("token", "123", "expected_bot", journal=journal, urlopen=successful)
                self.assertEqual(result["status"], "confirmed")
                self.assertEqual(result["message_id"], 88)
                self.assertEqual(len(requests), 2)
                self.assertEqual(requests[-1].get_method(), "POST")
                self.assertEqual(json.loads(receipt.read_text(encoding="utf-8"))["status"], "confirmed")

                receipt.unlink()
                requests.clear()

                def timed_out(req, timeout):
                    requests.append(req)
                    if isinstance(req, str):
                        return Response({"ok": True, "result": {"username": "expected_bot"}})
                    raise TimeoutError()

                with self.assertRaisesRegex(RuntimeError, "unconfirmed"):
                    sender.send_chart("token", "123", "expected_bot", journal=journal, urlopen=timed_out)
                self.assertEqual(json.loads(receipt.read_text(encoding="utf-8"))["status"], "unconfirmed")
                self.assertEqual(len(requests), 2)
                with self.assertRaisesRegex(RuntimeError, "already recorded"):
                    sender.send_chart("token", "123", "expected_bot", journal=journal, urlopen=timed_out)
                self.assertEqual(len(requests), 2)


if __name__ == "__main__":
    unittest.main()
