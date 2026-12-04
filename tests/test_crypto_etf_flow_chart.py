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
from unittest.mock import patch

from PIL import Image

from scripts import crypto_etf_chart_telegram as sender
from scripts import crypto_etf_flow_chart as chart
from scripts import crypto_liquidity_watch as watcher


class Response:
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

    def test_actual_747_chart_holds_cached_rates_after_source_failure(self):
        state = json.loads((Path(__file__).parent / 'fixtures/crypto_run747_pending.json').read_text(encoding='utf-8'))
        note = chart.treasury_chart_note(state)
        self.assertIn('확인 불가', note)
        self.assertIn('조회·검증 실패', note)
        self.assertNotIn('4.93%', note)
        self.assertNotIn('5.31%', note)

        healthy = {**state, 'errors': []}
        note = chart.treasury_chart_note(healthy)
        self.assertIn('2026-11-30', note)
        self.assertIn('4.93%', note)
        self.assertIn('5.31%', note)
        for bad in ({}, {'date': '2026-11-30', '10y': None, '30y': 5.31}):
            with self.subTest(rates=bad):
                self.assertIn('확인 불가', chart.treasury_chart_note({'rates': bad, 'errors': []}))

    def test_correct_direction_when_both_periods_are_outflows(self):
        self.assertEqual(chart.direction(-2312.3, -1306.2), "순유출 규모 확대")
        self.assertEqual(chart.direction(-389, -453), "순유출 규모 축소")
        self.assertEqual(chart.direction(-1, 1), "순유입 → 순유출")

    def test_rate_conversion_uses_decimal_rounding(self):
        self.assertEqual(chart.krw_text(-389, "1342.70"), "-5,223억원")
        self.assertEqual(chart.krw_text(-6268.8, "1342.70"), "-8조 4,171억원")

    def test_prior_official_fx_allowed_but_future_or_stale_rejected(self):
        fx = {"rate_krw_per_usd": "1342.7", "date": "2026-11-25", "source": "한국은행 ECOS"}
        self.assertEqual(chart.validate_fx(fx, "2026-11-27"), chart.number("1342.7"))
        for bad in ("2026-11-28", "2026-11-19"):
            with self.subTest(fx_date=bad), self.assertRaisesRegex(ValueError, "within seven days"):
                chart.validate_fx({**fx, "date": bad}, "2026-11-27")

    def test_stale_run_and_missing_fund_never_create_an_image(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "state.json"
            series = root / "series.json"
            output = root / "chart.png"
            state.write_text(json.dumps({"btc_etf": {"date": "2026-11-27"}, "errors": []}), encoding="utf-8")
            rows = [{"date": f"2026-11-{day:02d}", "total_usd_m": 0,
                     "source_cells": ["0.0"] * 13} for day in range(18, 28)]
            data = {"run_id": "old", "rows": rows,
                    "fx": {"rate_krw_per_usd": 1342.7, "date": "2026-11-27", "source": "한국은행 ECOS"}}
            series.write_text(json.dumps(data), encoding="utf-8")
            args = ["chart", "--state", str(state), "--series", str(series), "--output", str(output), "--run-id", "new"]
            with patch.object(sys, "argv", args), self.assertRaisesRegex(ValueError, "current workflow"):
                chart.main()
            self.assertFalse(output.exists())
            data["run_id"] = "new"
            data["rows"][-1]["source_cells"][0] = "-"
            series.write_text(json.dumps(data), encoding="utf-8")
            with patch.object(sys, "argv", args), self.assertRaisesRegex(ValueError, "incomplete daily"):
                chart.main()
            self.assertFalse(output.exists())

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
            if os.getenv("CRYPTO_CHART_CI_ARTIFACT") == "1":
                target = Path("out/crypto_etf_flow_chart_ci.png")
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
            text = root / "text-receipt.json"
            preparation = root / "preparation.json"
            receipt = root / "chart-receipt.json"
            text.write_text(json.dumps({"status": "confirmed", "message_ids": [437]}), encoding="utf-8")
            preparation.write_text(json.dumps({"status": "generated", "photo_sha256": hashlib.sha256(photo.read_bytes()).hexdigest()}), encoding="utf-8")
            with patch.object(sender, "PHOTO", photo), patch.object(sender, "TEXT_RECEIPT", text), patch.object(sender, "PREPARATION_STATUS", preparation), patch.object(sender, "CHART_RECEIPT", receipt):
                requests = []

                def successful(req, timeout):
                    requests.append(req)
                    if isinstance(req, str):
                        return Response({"ok": True, "result": {"username": "expected_bot"}})
                    return Response({"ok": True, "result": {"message_id": 88, "date": 100, "chat": {"id": 123}}})

                preparation.write_text(json.dumps({"status": "generated", "photo_sha256": "incorrect"}), encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "does not match"):
                    sender.send_chart("token", "123", "expected_bot", urlopen=successful)
                self.assertEqual(requests, [])
                preparation.write_text(json.dumps({"status": "generated", "photo_sha256": hashlib.sha256(photo.read_bytes()).hexdigest()}), encoding="utf-8")
                result = sender.send_chart("token", "123", "expected_bot", urlopen=successful)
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
                    sender.send_chart("token", "123", "expected_bot", urlopen=timed_out)
                self.assertEqual(json.loads(receipt.read_text(encoding="utf-8"))["status"], "unconfirmed")
                self.assertEqual(len(requests), 2)
                with self.assertRaisesRegex(RuntimeError, "already recorded"):
                    sender.send_chart("token", "123", "expected_bot", urlopen=timed_out)
                self.assertEqual(len(requests), 2)


if __name__ == "__main__":
    unittest.main()
