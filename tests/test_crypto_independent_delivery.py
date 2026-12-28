"""Offline checks for independent crypto delivery and recovery gating."""
import copy
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.parse

from scripts import crypto_independent_delivery as delivery
from scripts import telegram_delivery_evidence as tg


class MemoryJournal:
    def __init__(self):
        self.rows = {}

    def load(self):
        return copy.deepcopy(self.rows), "revision"

    def save(self, rows, revision):
        self.rows = copy.deepcopy(rows)
        return "revision"


class Response(io.BytesIO):
    status = 200


class TelegramStub:
    def __init__(self, fail_at=None):
        self.posts = []
        self.fail_at = fail_at

    def __call__(self, request, timeout=0):
        url = request if isinstance(request, str) else request.full_url
        if url.endswith("/getMe"):
            body = {"ok": True, "result": {"username": "test_bot"}}
        else:
            assert url.endswith("/sendMessage")
            form = urllib.parse.parse_qs(request.data.decode())
            self.posts.append(form["text"][0])
            if len(self.posts) == self.fail_at:
                raise TimeoutError("simulated uncertain response")
            body = {"ok": True, "result": {
                "message_id": len(self.posts), "date": 1798350253,
                "chat": {"id": int(form["chat_id"][0])},
                "text": tg.rendered(form["text"][0], True),
            }}
        return Response(json.dumps(body).encode())


class IndependentDeliveryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)
        self.env = patch.dict(os.environ, {
            "TELEGRAM_BOT_TOKEN": "fake", "EXPECTED_TELEGRAM_BOT_USERNAME": "test_bot",
            "TELEGRAM_CHAT_ID_PRIMARY": "123", "GITHUB_RUN_ID": "1",
            "GITHUB_RUN_ATTEMPT": "1",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.journal = MemoryJournal()

    def plan(self, text="<b>New event</b>", members=None):
        stem = "coinbase_stablecoin_catalyst"
        (self.out / (stem + "_telegram.txt")).write_text(text, encoding="utf-8")
        (self.out / (stem + "_delivery_plan.json")).write_text(
            json.dumps({"members": members or ["event-a"]}), encoding="utf-8"
        )

    def send(self, stub):
        delivery.deliver("coinbase", out=self.out, opener=stub, journal=self.journal)

    def test_confirmed_single_part_recovered_without_post(self):
        self.plan()
        stub = TelegramStub()
        self.send(stub)
        (self.out / "coinbase_stablecoin_catalyst_telegram_confirmed.json").unlink()
        self.send(stub)
        self.assertEqual(len(stub.posts), 1)

    def test_uncertain_send_and_overlapping_batch_never_resend(self):
        self.plan()
        stub = TelegramStub(fail_at=1)
        with self.assertRaises(RuntimeError):
            self.send(stub)
        self.plan("<b>Changed batch</b>", ["event-a", "event-b"])
        with self.assertRaises(RuntimeError):
            self.send(stub)
        self.assertEqual(len(stub.posts), 1)
        self.assertEqual(next(iter(self.journal.rows.values()))["status"], "unconfirmed")

    def test_partial_multipart_is_not_retried(self):
        self.plan("<b>" + "x" * 5000 + "</b>")
        stub = TelegramStub(fail_at=2)
        with self.assertRaises(RuntimeError):
            self.send(stub)
        with self.assertRaises(RuntimeError):
            self.send(stub)
        self.assertEqual(len(stub.posts), 2)
        self.assertFalse((self.out / "coinbase_stablecoin_catalyst_telegram_confirmed.json").exists())


class RecoveryPolicyTest(unittest.TestCase):
    def setUp(self):
        workflow = (Path(__file__).resolve().parents[1] /
                    ".github/workflows/crypto-liquidity-watch-telegram.yml").read_text(encoding="utf-8")
        recovery = workflow.split("  recovery:\n", 1)[1].split("\n  monitor:\n", 1)[0]
        self.code = "\n".join(line[10:] for line in
                              recovery.split("          python3 - <<'PY'\n", 1)[1]
                              .split("\n          PY", 1)[0].splitlines())

    def run_policy(self, path, event, ages):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            now = dt.datetime.now(dt.timezone(dt.timedelta(hours=9)))
            files = [("crypto", "updated_at_kst"), ("wallet", "updated_at_kst"),
                     ("coinbase", "last_checked_kst")]
            for (name, field), age in zip(files, ages):
                (p / (name + "-baseline.json")).write_text(json.dumps({
                    field: (now - dt.timedelta(minutes=age)).isoformat()
                }), encoding="utf-8")
            (p / "event.json").write_text(json.dumps({"workflow_run": {
                "id": 1, "path": path, "event": event,
            }}), encoding="utf-8")
            env = dict(os.environ, RUNNER_TEMP=tmp, GITHUB_EVENT_PATH=str(p / "event.json"),
                       GITHUB_OUTPUT=str(p / "output"), GITHUB_STEP_SUMMARY=str(p / "summary"))
            result = subprocess.run([sys.executable, "-c", self.code], env=env,
                                    capture_output=True, text=True)
            output = (p / "output").read_text() if (p / "output").exists() else ""
            return result.returncode, dict(line.split("=", 1) for line in output.splitlines())

    def test_watchdog_can_recover_stale_independent_lanes(self):
        rc, result = self.run_policy(".github/workflows/yen-carry-watchdog.yml",
                                     "workflow_run", [1, 20, 1])
        self.assertEqual(rc, 0)
        self.assertEqual((result["full"], result["due"]), ("true", "true"))
        self.assertEqual(len(result["wallet_baseline"]), 64)

    def test_fresh_watchdog_does_not_poll(self):
        rc, result = self.run_policy(".github/workflows/yen-carry-watchdog.yml",
                                     "schedule", [1, 2, 3])
        self.assertEqual((rc, result["due"]), (0, "false"))

    def test_additional_trusted_wakeups_check_all_lanes(self):
        for path, event in (
            (".github/workflows/ai-security-web-watch.yml", "workflow_run"),
            (".github/workflows/wonyotti-90d-thesis-telegram-watch.yml", "workflow_run"),
            (".github/workflows/rubin-hbm-telegram.yml", "schedule"),
        ):
            with self.subTest(path=path):
                rc, result = self.run_policy(path, event, [2, 2, 20])
                self.assertEqual((rc, result["full"], result["due"]), (0, "true", "true"))
                self.assertEqual(len(result["coinbase_baseline"]), 64)

    def test_other_upstream_workflow_run_and_future_times_are_rejected(self):
        self.assertNotEqual(self.run_policy(".github/workflows/global-rates-telegram-watch.yml",
                                             "workflow_run", [20, 20, 20])[0], 0)
        self.assertNotEqual(self.run_policy(".github/workflows/yen-carry-watchdog.yml",
                                             "schedule", [-1, 20, 20])[0], 0)

    def test_existing_schedule_recovery_remains_core_only(self):
        rc, result = self.run_policy(".github/workflows/global-rates-telegram-watch.yml",
                                     "schedule", [20, 1, 1])
        self.assertEqual((rc, result["full"], result["due"]), (0, "false", "true"))
        self.assertEqual(len(result["baseline"]), hashlib.sha256().digest_size * 2)


if __name__ == "__main__":
    unittest.main()
