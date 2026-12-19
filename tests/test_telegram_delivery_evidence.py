"""Offline only. No credentials, real network, persisted state or Telegram replays."""
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image

from scripts import crypto_delivery_parts as crypto
from scripts import crypto_etf_chart_telegram as photo
from scripts import telegram_delivery_evidence as tg

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(ROOT/"scripts"), str(ROOT/"samsung_svic_tracker/samsung_svic_tracker"), *sys.path]):
    import telegram_delivery_evidence as shared
    import notifier
    import trump_portfolio_claim_watch as watch
    import trump_portfolio_claim_watch_entry as entry


class Ledger:
    def __init__(self):
        self.rows, self.revision = {}, 0

    def load(self):
        return copy.deepcopy(self.rows), self.revision

    def save(self, rows, revision):
        if self.revision != revision:
            raise RuntimeError("Concurrent update")
        self.revision += 1
        self.rows = copy.deepcopy(rows)
        return self.revision


class Reply(io.BytesIO):
    status = 200

    def __init__(self, body):
        super().__init__(json.dumps(body).encode())


class FakeTelegram:
    def __init__(self, bot="test_bot", case="ok"):
        self.bot, self.case, self.posts = bot, case, []

    def __call__(self, request, timeout):
        if isinstance(request, str):
            if request.endswith("/getMe"):
                return Reply({"ok": True, "result": {"username": self.bot}})
            if "/getChat?" in request:
                return Reply({"ok": True, "result": {"username": "channel", "id": -99}})
            raise AssertionError("Unexpected GET")
        self.posts.append(request)
        msg = {"message_id": len(self.posts), "date": 123, "chat": {"id": -99}}
        if request.full_url.endswith("/sendPhoto"):
            msg.update(photo=[{"file_id": "test"}], caption=photo.CAPTION)
            if self.case == "no_photo_id":
                del msg["message_id"]
            if self.case == "missing_photo":
                del msg["photo"]
            if self.case == "wrong_photo_chat":
                msg["chat"] = {"id": 18}
            return Reply({"ok": True, "result": msg})
        if not request.full_url.endswith("/sendMessage"):
            raise AssertionError("Unexpected POST")
        if request.get_header("Content-type") == "application/json":
            params = json.loads(request.data)
        else:
            params = dict(urllib.parse.parse_qsl(request.data.decode()))
        msg["text"] = tg.rendered(params["text"], params.get("parse_mode") == "HTML")
        if self.case == "no_id":
            del msg["message_id"]
        if self.case in ("zero_id", "bool_id", "duplicate_id", "negative_id"):
            msg["message_id"] = {"zero_id": 0, "bool_id": True, "duplicate_id": 1, "negative_id": -2}[self.case]
        if self.case == "wrong_chat":
            msg["chat"]["id"] = -44
        if self.case == "wrong_text":
            msg["text"] = "different"
        if self.case == "no_date":
            del msg["date"]
        if self.case == "timeout":
            raise TimeoutError("do-not-print")
        if self.case == "reject" or (self.case == "reject_second" and len(self.posts) == 3):
            return Reply({"ok": False})
        return Reply({"ok": True, "result": msg})


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        env = dict(TELEGRAM_BOT_TOKEN="mock_token", EXPECTED_TELEGRAM_BOT_USERNAME="test_bot",
                   TELEGRAM_CHAT_ID_PRIMARY="-99", SVIC_TELEGRAM_CHAT_ID="-99",
                   SVIC_EXPECTED_TELEGRAM_BOT_USERNAME="test_bot", GITHUB_RUN_ID="12345",
                   GITHUB_RUN_ATTEMPT="1", THIRTEENF_TELEGRAM_BOT_TOKEN="mock_token",
                   THIRTEENF_TELEGRAM_CHAT_ID="-99")
        self.enterContext(patch.dict(os.environ, env))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("Network prohibited")))
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def paths(self, case):
        base = self.temp / case
        base.mkdir()
        for name in ("TEXT", "IMAGE", "PHOTO_RECEIPT", "TEXT_RECEIPT", "PROGRESS", "PENDING", "STATE"):
            self.enterContext(patch.object(crypto, name, base / getattr(crypto, name).name))
        self.enterContext(patch.object(photo, "CHART_RECEIPT", crypto.PHOTO_RECEIPT))
        self.enterContext(patch.object(photo, "PHOTO", crypto.IMAGE))
        self.enterContext(patch.object(photo, "PREPARATION_STATUS", base / "prepared.json"))
        Image.new("RGB", (40, 60)).save(crypto.IMAGE)
        crypto.save(photo.PREPARATION_STATUS, dict(status="generated", photo_sha256=tg.digest(crypto.IMAGE.read_bytes())))
        crypto.save(crypto.PENDING, {"updated_at_kst": "later", "btc_etf": {"date": "2026-12-01"}})
        crypto.save(crypto.STATE, {"updated_at_kst": "earlier"})
        crypto.TEXT.write_text("<b>요약 &amp; 판단</b>\n<a href=\"https://example.invalid/\">근거</a>", encoding="utf8")

    def picture(self, server, ledger):
        event, parts = crypto.plan()
        photo.send_chart("mock_token", "-99", "test_bot", event=event, total=len(parts) + 1,
                         urlopen=server, journal=ledger)

    def test_crypto(self):
        for case in ("ok", "no_photo_id", "no_id", "zero_id", "bool_id", "wrong_chat", "reject",
                     "timeout", "reject_second", "invalid_text_file", "wrong_bot",
                     "missing_photo", "duplicate_id", "wrong_text", "no_date", "wrong_photo_chat",
                     "negative_id", "different_run", "article_changed", "image_changed", "missing_record"):
            with self.subTest(case=case):
                self.paths(case)
                if case == "reject_second":
                    crypto.TEXT.write_text("<b>" + "가" * 4100 + "</b>", encoding="utf8")
                server, ledger = FakeTelegram(case=case), Ledger()
                no_photo = case in ("missing_photo", "no_photo_id", "wrong_photo_chat")
                if no_photo:
                    with self.assertRaises(RuntimeError):
                        self.picture(server, ledger)
                    with self.assertRaises(ValueError):
                        crypto.persist()
                    self.assertEqual(crypto.read(crypto.STATE), {"updated_at_kst": "earlier"})
                    self.assertEqual(len(server.posts), 1)
                    continue
                self.picture(server, ledger)
                if case == "wrong_bot":
                    server.bot = "unexpected"
                if case in ("ok", "invalid_text_file", "different_run", "article_changed",
                            "image_changed", "missing_record"):
                    crypto.send_text(journal=ledger, opener=server)
                    if case == "invalid_text_file":
                        crypto.TEXT_RECEIPT.write_text("{", encoding="utf8")
                    if case == "different_run":
                        with patch.dict(os.environ, GITHUB_RUN_ATTEMPT="2"):
                            with self.assertRaises(ValueError):
                                crypto.verify_bundle(journal=ledger)
                        continue
                    if case == "article_changed":
                        crypto.TEXT.write_text("changed", encoding="utf8")
                    if case == "image_changed":
                        crypto.IMAGE.write_bytes(b"different")
                    if case == "missing_record":
                        next(iter(ledger.rows.values()))["parts"].pop("1")
                    if case == "ok":
                        crypto.verify_bundle(journal=ledger)
                        with patch.dict(os.environ, BUNDLE_OUTCOME="success"):
                            crypto.persist()
                        self.assertEqual(crypto.read(crypto.STATE)["last_delivery"]["status"], "confirmed")
                        self.assertEqual(len(server.posts), 2)
                        continue
                else:
                    with self.assertRaises(RuntimeError):
                        crypto.send_text(journal=ledger, opener=server)
                    self.assertFalse(crypto.TEXT_RECEIPT.exists())
                    if case == "reject_second":
                        self.assertEqual(crypto.read(crypto.PROGRESS)["message_ids"], [2])
                        self.assertEqual(len(server.posts), 3)
                    if case == "wrong_bot":
                        self.assertEqual(len(server.posts), 1)
                with self.assertRaises((ValueError, FileNotFoundError, KeyError)):
                    crypto.verify_bundle(journal=ledger)
                if case == "image_changed":
                    with self.assertRaises(ValueError):
                        crypto.persist()
                    continue
                with patch.dict(os.environ, BUNDLE_OUTCOME="failure"):
                    crypto.persist()
                state = crypto.read(crypto.STATE)
                self.assertEqual(state["last_delivery"]["status"], "partial")
                self.assertNotIn("text_message_ids", state["last_delivery"])
                self.assertNotIn("mock_token", json.dumps(ledger.rows))
                self.assertNotIn("do-not-print", json.dumps(ledger.rows))

    def test_separate_text_monitors(self):
        for lane in ("svic", "trump"):
            for case in ("ok", "no_id", "zero_id", "wrong_chat", "reject", "timeout",
                         "bool_id", "wrong_text", "no_date"):
                bot = "test_bot" if lane == "svic" else watch.EXPECTED_BOT_USERNAME
                server, ledger = FakeTelegram(bot, case), Ledger()
                with self.subTest(lane=lane, case=case), patch.object(urllib.request, "urlopen", server), \
                        patch.object(shared, "Journal", return_value=ledger):
                    def call():
                        if lane == "svic":
                            return notifier.notify({"company": "test"}, event_id="item")
                        watch.verify_bot("mock_token")
                        return watch.telegram_api("mock_token", "sendMessage",
                                                  {"text": "<b>Hello</b>", "chat_id": "-99", "parse_mode": "HTML"},
                                                  events=["item"])
                    if case == "ok":
                        self.assertEqual(call()["message_id"], 1)
                    else:
                        with self.assertRaises(RuntimeError):
                            call()
                    if case == "ok" and lane == "svic":
                        self.assertEqual(call()["message_id"], 1)
                    else:
                        with self.assertRaises(RuntimeError):
                            call()
                    self.assertEqual(len(server.posts), 1)
                    self.assertEqual(next(iter(ledger.rows.values()))["status"] == "confirmed", case == "ok")

    def test_multi_part_and_replay_after_lost_state(self):
        self.paths("multi")
        text = "<b>" + "본" * 4100 + "</b>"
        crypto.TEXT.write_text(text, encoding="utf8")
        self.assertEqual("".join(tg.rendered(p, True) for p in crypto.split_message(text)), "본" * 4100)
        ledger, server = Ledger(), FakeTelegram()
        self.picture(server, ledger)
        crypto.send_text(journal=ledger, opener=server)
        crypto.verify_bundle(journal=ledger)
        self.assertEqual(crypto.read(crypto.TEXT_RECEIPT)["message_ids"], [2, 3])
        crypto.PHOTO_RECEIPT.unlink()
        crypto.save(crypto.PENDING, {**crypto.read(crypto.PENDING), "updated_at_kst": "another time"})
        with self.assertRaises(RuntimeError):
            self.picture(server, ledger)
        self.assertEqual(len(server.posts), 3)

    def test_no_post_if_reservation_fails_and_no_repost_on_interrupted_save(self):
        for n in (1, 2):
            self.paths("write" + str(n))
            ledger, server = Ledger(), FakeTelegram()
            save = ledger.save

            def fail(rows, revision):
                if revision == n-1:
                    raise RuntimeError("lost write")
                return save(rows, revision)

            with patch.object(ledger, "save", side_effect=fail), self.assertRaises(RuntimeError):
                self.picture(server, ledger)
            if n == 2:
                crypto.PHOTO_RECEIPT.unlink()
                with self.assertRaises(RuntimeError):
                    self.picture(server, ledger)
            self.assertEqual(len(server.posts), n-1)

    def test_alias_and_missing_svic_route(self):
        self.assertEqual(tg.resolve_chat("mock", "@channel", FakeTelegram()), "-99")
        with self.assertRaises(RuntimeError):
            tg.resolve_chat("mock", "@other", FakeTelegram())
        with patch.dict(os.environ, SVIC_TELEGRAM_CHAT_ID="", ALERT_WEBHOOK_URL=""):
            with self.assertRaises(RuntimeError):
                notifier.notify({})

    def test_claim_digest_partial_does_not_retire_or_repeat_other_members(self):
        claims = [{"id": "id1", "title": "first claim"}, {"id": "id2", "title": "second claim"}]
        state = self.temp / "claims.json"
        crypto.save(state, {"seen": [], "updated_at": "earlier"})
        server, ledger = FakeTelegram(watch.EXPECTED_BOT_USERNAME, "timeout"), Ledger()
        with patch.object(watch, "STATE_PATH", state), patch.object(shared, "Journal", return_value=ledger), \
                patch.object(urllib.request, "urlopen", server), patch.object(watch, "discover_claims", return_value=claims), \
                patch.object(entry, "build_generic_digest", side_effect=lambda items: ",".join(c["id"] for c in items)):
            with self.assertRaises(RuntimeError):
                entry.main_readable()
            self.assertEqual(crypto.read(state)["seen"], [])
            server.case = "ok"
            claims.append({"id": "id3", "title": "third claim"})
            with self.assertRaises(RuntimeError):
                entry.main_readable()
            self.assertEqual(crypto.read(state)["seen"], ["id3"])
            self.assertEqual(len(server.posts), 2)
            crypto.save(state, {"seen": [], "updated_at": "lost"})
            with self.assertRaises(RuntimeError):
                entry.main_readable()
            self.assertEqual(crypto.read(state)["seen"], ["id3"])
            self.assertEqual(len(server.posts), 2)
            state.write_text("{", encoding="utf-8")
            with self.assertRaises(ValueError):
                watch.load_state()

    def test_github_journal_only_main_cas_and_read_back(self):
        remote = {}

        def github(req, timeout):
            if req.get_method() == "GET":
                if not remote:
                    raise urllib.error.HTTPError(req.full_url, 404, "absent", {}, None)
                return Reply(remote)
            payload = json.loads(req.data)
            self.assertEqual(payload["branch"], "main")
            self.assertEqual(payload.get("sha"), remote.get("sha"))
            data = base64.b64decode(payload["content"])
            sha = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
            remote.update(content=payload["content"], sha=sha)
            return Reply({"content": {"sha": sha}})

        with patch.dict(os.environ, DELIVERY_STATE_TOKEN="mock", GITHUB_REPOSITORY="example/mock",
                        GITHUB_REF="refs/heads/main"):
            ledger = tg.Journal("crypto", opener=github)
            self.assertEqual(ledger.load(), ({}, None))
            state = {"event": {"status": "unconfirmed", "updated": "date"}}
            revision = ledger.save(state, None)
            self.assertEqual(ledger.load(), (state, revision))
            state["event"]["status"] = "confirmed"
            self.assertNotEqual(ledger.save(state, revision), revision)
            with patch.dict(os.environ, GITHUB_REF="refs/heads/experiment"), self.assertRaises(RuntimeError):
                tg.Journal("crypto", opener=github)


if __name__ == "__main__":
    unittest.main()
