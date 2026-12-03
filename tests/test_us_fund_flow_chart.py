"""Offline chart, source parity and duplicate-safe Telegram receipt tests."""
from datetime import date
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
import us_fund_flow_chart as chart
import us_fund_flow_chart_delivery as delivery


def sample():
    fp = "a" * 64
    horizons = {"m1": {"value_bn": 87.983}, "m3": {"value_bn": None}}
    status = ("- ICI combined | November 24, 2026 | " + fp[:12]
              + "\n- USD/KRW: 1324.7 (20261202)\n").encode()
    source = {
        "source": "ICI", "period": "November 24, 2026", "fingerprint": fp,
        "observations": [{"date": "2026-11-18", "value_bn": 38.241},
                         {"date": "2026-11-24", "value_bn": -0.775}],
        "horizons": horizons,
    }
    data = {"schema": "us-fund-flow-chart-v1", "run_id": "123",
            "checked_at_kst": "2026-12-03T01:56:00+09:00",
            "status_sha256": hashlib.sha256(status).hexdigest(),
            "fx": {"date": "20261202", "usdkrw": 1324.7}, "sources": {"combined": source}}
    state = {"values": {"ICI|combined": {"period": source["period"], "fingerprint": fp,
                 "metrics": {"domestic": -0.775, "domestic_flow_horizons": horizons}}}}
    return data, status, state


class ChartTests(unittest.TestCase):
    def test_source_notice_does_not_hide_unavailable_bofa(self):
        status = b'- error: BofA/EPFR Reuters: missing\n- error: ICI MMF: timeout\n- error: LSEG: missing\n'
        self.assertEqual(chart._source_notice(status), '원천 확인 대기: BofA/EPFR Reuters · ICI MMF 외 1건')
        self.assertIn('본문', chart._source_notice(b'- parsed sources: 3\n'))

    def test_current_source_parity_and_missing_is_not_zero(self):
        data, status, state = sample()
        rate, _, _, verified = chart.validate(data, status, state, "123")
        self.assertEqual(rate, 1324.7)
        self.assertEqual(verified["combined"]["observations"][-1], (date(2026, 11, 24), -0.775))
        self.assertNotIn("mmf", verified)
        self.assertNotIn("margin", verified)
        data["sources"]["combined"]["fingerprint"] = "b" * 64
        self.assertNotIn("combined", chart.validate(data, status, state, "123")[3])

    def test_bad_status_fx_period_or_value_fails_closed(self):
        for mutation in ("hash", "fx", "period", "value", "horizon", "run"):
            data, status, state = sample()
            if mutation == "hash": data["status_sha256"] = "bad"
            if mutation == "fx": data["fx"]["usdkrw"] = 1300.0
            if mutation == "period": data["sources"]["combined"]["observations"][-1]["date"] = "2026-11-23"
            if mutation == "value": data["sources"]["combined"]["observations"][-1]["value_bn"] = 100.0
            if mutation == "horizon": data["sources"]["combined"]["horizons"] = {"m1": {"value_bn": 0}}
            if mutation == "run": data["run_id"] = "other"
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                chart.validate(data, status, state, "123")

    def test_image_is_rendered_at_readable_dimensions(self):
        data, status, state = sample()
        with TemporaryDirectory() as tmp:
            result = chart.render(data, status, state, "123", Path(tmp))
            with Image.open(result) as image:
                self.assertEqual(image.size, (1440, 1460))
                self.assertEqual(image.format, "PNG")
                self.assertNotEqual(image.getpixel((100, 60)), image.getpixel((100, 240)))


class DeliveryTests(unittest.TestCase):
    def test_parent_receipt_must_match_current_run_and_saved_state(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            state = root / "state.json"
            daily = root / "daily.json"
            state.write_text('{"values": {}}', encoding="utf-8")
            receipt = {"topic": "us", "run_id": "123", "message_id": 7}
            (out / "us_fund_flow_daily_status_receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
            daily.write_text(json.dumps(receipt), encoding="utf-8")
            with patch.object(delivery, "OUT", out), patch.object(delivery, "STATE", state), patch.object(delivery, "DAILY_STATE", daily):
                self.assertEqual(delivery.acknowledged_parent("123", "skipped", "success", "skipped")[0]["message_ids"], [7])
                self.assertIsNone(delivery.acknowledged_parent("124", "skipped", "success", "skipped")[0])
                self.assertIsNone(delivery.acknowledged_parent("123", "skipped", "failure", "skipped")[0])
                daily.write_text('{}', encoding="utf-8")
                self.assertIsNone(delivery.acknowledged_parent("123", "skipped", "success", "skipped")[0])

    def test_factual_parent_requires_same_committed_receipt_and_alert(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            state, daily = root / "state.json", root / "daily.json"
            receipt = {"message_ids": [8, 9], "bot_username": "ExampleBot"}
            state.write_text(json.dumps({"values": {}, "factual_delivery_receipt": receipt}), encoding="utf-8")
            (out / "us_fund_flow_pending_state.json").write_text(json.dumps({"factual_delivery_receipt": receipt}), encoding="utf-8")
            with patch.object(delivery, "OUT", out), patch.object(delivery, "STATE", state), patch.object(delivery, "DAILY_STATE", daily):
                self.assertIsNone(delivery.acknowledged_parent("123", "success", "skipped", "success")[0])
                (out / "us_fund_flow_alert.html").write_text("actual alert", encoding="utf-8")
                self.assertEqual(delivery.acknowledged_parent("123", "success", "skipped", "success")[0]["message_ids"], [8, 9])
                self.assertIsNone(delivery.acknowledged_parent("123", "failure", "skipped", "success")[0])
                self.assertIsNone(delivery.acknowledged_parent("123", "success", "skipped", "failure")[0])
                state.write_text('{"values": {}}', encoding="utf-8")
                self.assertIsNone(delivery.acknowledged_parent("123", "success", "skipped", "success")[0])

    def test_no_parent_does_not_call_the_network(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            with patch.object(delivery, "OUT", out), patch.object(delivery, "STATE", out / "missing"), \
                 patch.object(delivery, "DAILY_STATE", out / "daily"), patch.object(delivery.requests, "post") as send, \
                 patch.dict(os.environ, {"GITHUB_RUN_ID": "123"}):
                delivery.main()
                send.assert_not_called()

    def test_send_acknowledgement_and_timeout_never_retry(self):
        class Response:
            def __init__(self, payload): self.payload = payload
            def json(self): return self.payload
        class Session:
            count = 0
            fail = False
            def get(self, *args, **kwargs): return Response({"ok": True, "result": {"username": "ExampleBot"}})
            def post(self, *args, **kwargs):
                self.count += 1
                if self.fail: raise TimeoutError("ambiguous response")
                return Response({"ok": True, "result": {"message_id": 17, "date": 100,
                    "from": {"username": "ExampleBot"}, "chat": {"id": -12},
                    "caption": kwargs["data"]["caption"], "photo": [{"width": 800}]}})
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = root / "test.png"
            image.write_bytes(b"test-image-not-sent")
            session = Session()
            with patch.object(delivery, "OUT", root), patch.dict(os.environ, {"GITHUB_RUN_ID": "123"}):
                receipt = delivery.send_photo("secret", "-12", "ExampleBot", image, {"message_ids": [7]}, session=session)
                self.assertEqual(receipt["status"], "acknowledged")
                self.assertEqual(session.count, 1)
                (root / "us_fund_flow_chart_receipt.json").unlink()
                session.fail = True
                with self.assertRaises(TimeoutError):
                    delivery.send_photo("secret", "-12", "ExampleBot", image, {"message_ids": [7]}, session=session)
                self.assertEqual(session.count, 2)
                self.assertFalse((root / "us_fund_flow_chart_receipt.json").exists())
                self.assertEqual(json.loads((root / "us_fund_flow_chart_attempt.json").read_text(encoding="utf-8"))["status"], "attempted_unconfirmed")


if __name__ == "__main__":
    unittest.main()
