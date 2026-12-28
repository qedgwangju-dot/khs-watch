from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import pathlib
import tempfile
import textwrap
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/crypto-liquidity-watch-telegram.yml"


def step_block(workflow: str, step_name: str) -> str:
    marker = f"- name: {step_name}"
    start = workflow.index(marker)
    next_step = workflow.find("\n      - name:", start + len(marker))
    end = next_step if next_step >= 0 else len(workflow)
    return workflow[start:end]


class CryptoRecoveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")

    def run_gate(self, stamp, path=".github/workflows/global-rates-telegram-watch.yml"):
        step = step_block(self.workflow, "Check the latest persisted crypto poll")
        code = textwrap.dedent(step.split("python3 - <<'PY'\n", 1)[1].split("\n          PY", 1)[0])
        clock = dt.datetime(2026, 12, 27, 2, 20, 34, tzinfo=dt.timezone.utc)

        class Frozen(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return clock.astimezone(tz)

        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            raw = json.dumps({"updated_at_kst": stamp}).encode()
            (root / "crypto-baseline.json").write_bytes(raw)
            (root / "event").write_text(json.dumps({"workflow_run": {
                "id": 123, "path": path, "event": "schedule"
            }}))
            env = dict(RUNNER_TEMP=tmp, GITHUB_EVENT_PATH=str(root / "event"),
                       GITHUB_OUTPUT=str(root / "result"), GITHUB_STEP_SUMMARY=str(root / "summary"))
            with mock.patch.dict(os.environ, env), mock.patch.object(dt, "datetime", Frozen):
                exec(compile(code, "<crypto recovery>", "exec"), {})
            result = dict(row.split("=", 1) for row in (root / "result").read_text().splitlines())
            self.assertEqual(result["baseline"], hashlib.sha256(raw).hexdigest())
            return result["due"]

    def test_uses_poll_time_and_inclusive_fifteen_minute_boundary(self):
        self.assertEqual(self.run_gate("2026-12-27T11:05:35+09:00"), "false")
        self.assertEqual(self.run_gate("2026-12-27T11:05:34+09:00"), "true")
        self.assertEqual(self.run_gate("2026-12-27T08:00:00+09:00"), "true")
        self.assertEqual(self.run_gate("2026-12-27T11:20:34+09:00"), "false")

    def test_unknown_or_future_poll_and_unknown_source_are_rejected(self):
        for stamp in ("", "invalid", "2026-12-27T11:05:34", "2026-12-27T11:20:35+09:00"):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                self.run_gate(stamp)
        with self.assertRaises(ValueError):
            self.run_gate("2026-12-27T11:05:34+09:00", path=".github/workflows/untrusted.yml")

    def test_only_trusted_schedules_and_watchdog_can_wake_the_recovery_job(self):
        triggers, jobs = self.workflow.split("\njobs:", 1)
        self.assertIn('cron: "7,22,37,52 * * * *"', triggers)
        self.assertIn("branches: [main]", triggers)
        self.assertIn("types: [completed]", triggers)
        self.assertNotIn("Crypto Liquidity Telegram Watch", triggers.split("  workflow_run:", 1)[1])
        self.assertIn("queue: max", triggers)
        self.assertIn("cancel-in-progress: false", triggers)
        gate, monitor = jobs.split("\n  monitor:", 1)
        gate = gate.split("\n  recovery:", 1)[1]
        for condition in ("workflow_run.event == 'schedule'", "workflow_run.head_branch == 'main'",
                          "workflow_run.path == '.github/workflows/yen-carry-watchdog.yml'",
                          "workflow_run.event == 'workflow_run'",
                          "workflow_run.head_repository.full_name == github.repository",
                          "workflow_run.run_attempt == 1", "github.run_attempt == '1'",
                          "contents: read", "?ref=main"):
            self.assertIn(condition, gate)
        for unsafe in ("secrets.", "actions/checkout", "download-artifact", "workflow_run.head_sha"):
            self.assertNotIn(unsafe, gate)
        for condition in ("needs: recovery", "!cancelled()", "github.event_name != 'workflow_run' ||",
                          "needs.recovery.result == 'success'", "needs.recovery.outputs.due == 'true'"):
            self.assertIn(condition, monitor)
        self.assertLess(monitor.index("git restore --source=origin/main"), monitor.index("id: collect_crypto"))
        self.assertIn("needs.recovery.outputs.baseline", monitor)
        self.assertIn('sha256sum "$state"', monitor)

    def test_full_watch_is_required_for_sibling_state_and_delivery(self):
        for step in ("Check Samsung Wallet", "Check Coinbase", "Send Samsung Wallet",
                     "Send Coinbase", "Persist independent Wallet and Coinbase states"):
            with self.subTest(step=step):
                self.assertIn("env.FULL_CRYPTO_WATCH == 'true'", step_block(self.workflow, step))
        commit = step_block(self.workflow, "Commit watcher state")
        self.assertIn("files=(crypto_liquidity_watch_state.json)", commit)
        self.assertIn('if [ "$FULL_CRYPTO_WATCH" = true ]; then\n            files+=(samsung_', commit)
        self.assertIn("Independent crypto baseline advanced during recovery", commit)
        self.assertEqual(commit.count('for file in "${files[@]}"'), 2)
        self.assertIn("needs.recovery.outputs.baseline", commit)
        self.assertLess(commit.index("git reset --hard origin/main"), commit.index('sha256sum "$state"'))
        self.assertLess(commit.index('sha256sum "$state"'), commit.index('git add -- "data/$file"'))
        self.assertNotIn("git add data/samsung", commit)
        self.assertNotIn("git add data/coinbase", commit)


class CryptoETFWorkflowImageGateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")

    def test_chart_is_generated_and_delivered_before_report_text(self) -> None:
        prep = self.workflow.index("- name: Prepare verified BTC ETF flow chart")
        photo = self.workflow.index("- name: Send verified BTC ETF chart before text alert")
        text = self.workflow.index("- name: Send meaningful change to exact Telegram bot")
        self.assertLess(prep, photo)
        self.assertLess(photo, text)
        prep_step = step_block(self.workflow, "Prepare verified BTC ETF flow chart")
        self.assertIn("continue-on-error: true", prep_step)
        photo_step = step_block(self.workflow, "Send verified BTC ETF chart before text alert")
        self.assertIn("continue-on-error: true", photo_step)
        self.assertIn("steps.prepare_crypto_chart.outcome == 'success'", photo_step)
        self.assertNotIn("crypto_liquidity_watch_telegram_confirmed.json", photo_step)

    def test_text_is_suppressed_until_telegram_confirms_the_image(self) -> None:
        text_step = step_block(self.workflow, "Send meaningful change to exact Telegram bot")
        self.assertIn("steps.send_crypto_chart.outcome == 'success'", text_step)
        self.assertIn("crypto_etf_flow_chart_receipt.json", text_step)
        self.assertIn("crypto_liquidity_watch_telegram.txt", text_step)

    def test_chart_failure_does_not_block_samsung_or_coinbase_alerts(self) -> None:
        photo = self.workflow.index("- name: Send verified BTC ETF chart before text alert")
        text = self.workflow.index("- name: Send meaningful change to exact Telegram bot")
        samsung = self.workflow.index("- name: Send Samsung Wallet stablecoin change as separate Telegram alert")
        coinbase = self.workflow.index("- name: Send Coinbase stablecoin business catalyst as separate Telegram alert")
        validate = self.workflow.index("- name: Validate crypto text and chart delivery")
        persist = self.workflow.index("- name: Persist baseline or confirmed state")
        self.assertLess(photo, text)
        self.assertLess(text, samsung)
        self.assertLess(samsung, coinbase)
        self.assertLess(coinbase, validate)
        self.assertLess(validate, persist)
        self.assertIn("if: always() && hashFiles('out/crypto_liquidity_watch_telegram.txt') != ''", step_block(self.workflow, "Validate crypto text and chart delivery"))

    def test_state_uses_confirmed_primary_image_to_avoid_duplicate_reports(self) -> None:
        persist_step = step_block(self.workflow, "Persist baseline or confirmed state")
        self.assertIn("steps.verify_crypto_delivery.outcome", persist_step)
        self.assertIn("python scripts/crypto_delivery_parts.py persist", persist_step)
        verify_step = step_block(self.workflow, "Validate crypto text and chart delivery")
        self.assertIn("python scripts/crypto_delivery_parts.py verify", verify_step)
        self.assertNotIn("continue-on-error", verify_step)
        text_step = step_block(self.workflow, "Send meaningful change to exact Telegram bot")
        self.assertIn("continue-on-error: true", text_step)
        self.assertIn("python scripts/crypto_delivery_parts.py send", text_step)
        self.assertIn("out/crypto_delivery_progress.json", self.workflow)

    def test_workflow_runs_this_regression_for_relevant_changes(self) -> None:
        self.assertIn('"tests/test_crypto_etf_workflow_image_gate.py"', self.workflow)
        self.assertIn("tests.test_crypto_etf_workflow_image_gate", self.workflow)


if __name__ == "__main__":
    unittest.main()
