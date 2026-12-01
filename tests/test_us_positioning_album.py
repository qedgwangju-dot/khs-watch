"""Offline checks for CFTC amounts and Telegram album delivery guards."""
import copy
import io
import json
import os
import struct
import sys
import tempfile
import unittest
import zlib
from datetime import date
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import us_positioning_album as album
import us_positioning_telegram as telegram
import us_positioning_presentation as presentation
from bs4 import BeautifulSoup
from test_us_positioning_collectors import functions as load_collector_functions
from us_positioning_amounts import reference_price
from us_positioning_fx import parse_ecos_usdkrw
from test_us_positioning_telegram import ALERT


def tiny_png():
    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff))
    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff"))
            + chunk(b"IEND", b""))


class Response:
    def __init__(self, data, status=200):
        self.data, self.status = data, status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(self.data).encode()


def messages():
    return {"ok": True, "result": [
        {"message_id": 401 + i, "media_group_id": "same-group", "chat": {"id": -100123},
         "photo": [{"width": 1280, "height": 1400}, {"width": 500, "height": 550}]}
        for i in range(album.PAGE_COUNT)
    ]}


class AlbumDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.alert = self.root / "alert.html"
        self.image = self.root / "alert.png"
        self.guard = self.root / "guard.json"
        self.attempt = self.root / "attempt.json"
        self.receipt = self.root / "receipt.json"
        self.rejection = self.root / "rejection.json"
        self.unknown = self.root / "unknown.json"
        self.alert.write_text(ALERT, encoding="utf-8")
        for page in album.page_paths(self.image):
            page.write_bytes(tiny_png())
        candidate = album.prepare_attempt(self.alert, self.image, self.guard, self.attempt,
                                          "99", "abc", "watch_bot", "-100123")
        self.guard.write_text(json.dumps(candidate), encoding="utf-8")

    def test_four_pages_are_bound_to_persisted_attempt(self):
        guard = telegram.read_json(self.guard)
        self.assertEqual(guard["delivery_method"], "sendMediaGroup")
        self.assertEqual(len(guard["pages"]), 4)
        self.assertTrue(album.attempt_matches_files(guard, self.alert, self.image))
        album.page_paths(self.image)[2].write_bytes(b"changed")
        self.assertFalse(album.attempt_matches_files(guard, self.alert, self.image))
        self.assertTrue(telegram.guard_blocks_send(guard))

    def test_every_message_must_confirm_same_recipient_and_group(self):
        guard = telegram.read_json(self.guard)
        receipt = album.build_receipt(messages(), 200, "-100123", guard, "watch_bot")
        self.assertEqual(receipt["message_count"], 4)
        self.assertEqual(receipt["message_ids"], [401, 402, 403, 404])
        for alter in ("missing", "wrong_chat", "wrong_group", "duplicate", "no_photo"):
            payload = copy.deepcopy(messages())
            if alter == "missing":
                payload["result"].pop()
            elif alter == "wrong_chat":
                payload["result"][1]["chat"]["id"] = -9
            elif alter == "wrong_group":
                payload["result"][1]["media_group_id"] = "different"
            elif alter == "duplicate":
                payload["result"][1]["message_id"] = payload["result"][0]["message_id"]
            else:
                payload["result"][1]["photo"] = []
            with self.subTest(alter=alter), self.assertRaises(ValueError):
                album.build_receipt(payload, 200, "-100123", guard, "watch_bot")

    def test_one_album_request_and_confirmation_require_all_pages(self):
        calls = [Response({"ok": True, "result": {"username": "watch_bot"}}), Response(messages())]
        with patch.object(album, "urlopen", side_effect=calls) as network:
            receipt = album.send_album(self.alert, self.image, self.guard, self.receipt,
                                       self.rejection, self.unknown, "token", "-100123", "watch_bot")
        request = network.call_args_list[1].args[0]
        self.assertTrue(request.full_url.endswith("/sendMediaGroup"))
        for i in range(4):
            self.assertIn(f"attach://page{i}".encode(), request.data)
        self.assertEqual(receipt["album_sha256"], telegram.read_json(self.guard)["album_sha256"])
        confirmed = album.confirm_guard(self.guard, self.receipt)
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertFalse(telegram.guard_blocks_send(confirmed))

    def test_workflow_album_command_dispatches_to_guarded_album_sender(self):
        paths = ["--alert", str(self.alert), "--image", str(self.image),
                 "--guard", str(self.guard), "--receipt", str(self.receipt),
                 "--rejection", str(self.rejection), "--unconfirmed", str(self.unknown)]
        env = {"TELEGRAM_BOT_TOKEN": "test-token", "TELEGRAM_CHAT_ID": "-100123",
               "EXPECTED_TELEGRAM_BOT_USERNAME": "watch_bot"}
        with patch.dict(os.environ, env), patch.object(album, "send_album", return_value={"message_count": 4}) as send, redirect_stdout(io.StringIO()):
            album.main(["send-photo-album", *paths])
        send.assert_called_once_with(self.alert, self.image, self.guard, self.receipt,
                                     self.rejection, self.unknown, "test-token", "-100123", "watch_bot")

    def test_ambiguous_partial_result_blocks_automatic_resend(self):
        partial = messages()
        partial["result"].pop()
        calls = [Response({"ok": True, "result": {"username": "watch_bot"}}), Response(partial)]
        with patch.object(album, "urlopen", side_effect=calls), self.assertRaisesRegex(RuntimeError, "blocked"):
            album.send_album(self.alert, self.image, self.guard, self.receipt,
                             self.rejection, self.unknown, "token", "-100123", "watch_bot")
        self.assertEqual(telegram.read_json(self.unknown)["status"], "unconfirmed")
        self.assertTrue(telegram.guard_blocks_send(telegram.read_json(self.guard)))
        self.assertFalse(self.receipt.exists())

    def test_wrong_or_incomplete_receipt_cannot_advance_state(self):
        guard = telegram.read_json(self.guard)
        receipt = album.build_receipt(messages(), 200, "-100123", guard, "watch_bot")
        receipt["telegram_photos"].pop()
        self.receipt.write_text(json.dumps(receipt), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "photo evidence"):
            album.confirm_guard(self.guard, self.receipt)
        self.assertTrue(telegram.guard_blocks_send(telegram.read_json(self.guard)))


class ConsolidatedNotionalTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 11, 24)
        self.spec = {"status": "verified", "period": "November 24, 2026",
                     "cftc_code": "20974+", "multiplier_usd_per_point": "20",
                     "source_url": "https://www.cftc.gov/dea/futures/financial_lf.htm",
                     "source_header": "NASDAQ-100 Consolidated - CHICAGO MERCANTILE EXCHANGE   (NASDAQ 100 INDEX X $20)"}
        row = {"STAT_CODE": "731Y001", "ITEM_CODE1": "0000001",
               "ITEM_NAME1": "원/미국달러(매매기준율)", "UNIT_NAME": "원",
               "TIME": "20261124", "DATA_VALUE": "1346.6"}
        self.amounts = {
            "nq_reference": reference_price([("2026-11-24", 26214.17)],
                                            [("2026-11-24", 26214.169921875)], self.day),
            "nq_fx": parse_ecos_usdkrw({"StatisticSearch": {"list_total_count": 1, "row": [row]}}, self.day),
        }

    def test_official_x20_basis_and_same_date_amounts(self):
        self.assertTrue(presentation.consolidated_spec_verified({"consolidated_spec": self.spec}, self.day))
        level = presentation.position_with_notional(88059, self.amounts, self.day, contract_verified=True)
        self.assertIn("88,059계약", level)
        self.assertIn("461.68억달러 (62.17조원)", level)
        short = presentation.position_with_notional(-3576, self.amounts, self.day, contract_verified=True)
        self.assertIn("순숏 3,576계약", short)
        self.assertIn("18.75억달러 (2.52조원)", short)
        movement = presentation.movement_with_notional(-8937, 1991, self.amounts, self.day, contract_verified=True)
        self.assertIn("1,991계약", movement)
        self.assertIn("10.44억달러 (1.41조원)", movement)

    def test_live_official_table_extraction_preserves_metrics_and_unit_gate(self):
        # Official Nov 24 futures-only table's consolidated header and rows.
        table = """Positions as of November 24, 2026
NASDAQ-100 Consolidated - CHICAGO MERCANTILE EXCHANGE   (NASDAQ 100 INDEX X $20)
CFTC Code #20974+                                                    Open Interest is   340,451
Positions
    50,088    156,263     12,026    120,928     32,869      6,371     55,852     59,428     19,571     16,694     14,429        296     58,626     39,199
Changes from:       November 17, 2026                                Total Change is:    26,133
     2,993     22,420     -1,984      6,950      3,271      1,016      4,848     -4,044      4,201      7,735     -3,070        274        100      4,049
Percent of Open Interest
"""
        def parse(text):
            env = load_collector_functions({"fp", "cftc_fixed_fields", "_parse_cftc_live"}, {
                "get": lambda url: SimpleNamespace(text=f"<pre>{text}</pre>"),
                "CFTC": "https://www.cftc.gov/dea/futures/financial_lf.htm",
                "BeautifulSoup": BeautifulSoup,
                "parse_cftc_nq_mini": lambda plain: None,
            })
            return env["_parse_cftc_live"]()
        result = parse(table)
        self.assertEqual(result["metrics"]["asset_net"], 88059)
        self.assertEqual(result["metrics"]["asset_net_wow"], 3679)
        self.assertEqual(result["metrics"]["lev_net"], -3576)
        self.assertEqual(result["metrics"]["lev_net_wow"], 8892)
        self.assertTrue(presentation.consolidated_spec_verified(result, self.day))
        missing_code = parse(table.replace("20974+", "20974-"))
        self.assertFalse(presentation.consolidated_spec_verified(missing_code, self.day))
        self.assertEqual(result["fingerprint"], missing_code["fingerprint"])

    def test_mismatched_source_unit_date_or_fx_is_not_invented(self):
        for key, bad in (("cftc_code", "209747"), ("multiplier_usd_per_point", "2"),
                         ("period", "November 17, 2026"), ("source_url", "https://example.com")):
            spec = dict(self.spec, **{key: bad})
            self.assertFalse(presentation.consolidated_spec_verified({"consolidated_spec": spec}, self.day))
        self.assertIn("명목액 확인 불가", presentation.position_with_notional(
            88059, self.amounts, self.day, contract_verified=False))
        no_fx = dict(self.amounts, nq_fx={})
        self.assertIn("원화 환산 확인 불가", presentation.position_with_notional(
            88059, no_fx, self.day, contract_verified=True))
        bad_ref = dict(self.amounts, nq_reference={})
        self.assertIn("명목액 확인 불가", presentation.position_with_notional(
            88059, bad_ref, self.day, contract_verified=True))

    def test_shortened_previous_session_is_disclosed_without_implying_flow(self):
        note = presentation.turnover_session_note("2026-11-27", "2026-11-30")
        self.assertIn("2026-11-27 13:00 ET", note)
        self.assertIn("거래시간 차이", note)
        self.assertIsNone(presentation.turnover_session_note("2026-11-25", "2026-11-30"))
        self.assertIn("확인 불가", presentation.turnover_session_note("not-a-date", "2026-11-30"))


if __name__ == "__main__":
    unittest.main()
