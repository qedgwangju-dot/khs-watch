from __future__ import annotations

import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/crypto-liquidity-watch-telegram.yml"


def step_block(workflow: str, step_name: str) -> str:
    marker = f"- name: {step_name}"
    start = workflow.index(marker)
    next_step = workflow.find("\n      - name:", start + len(marker))
    end = next_step if next_step >= 0 else len(workflow)
    return workflow[start:end]


class CryptoETFWorkflowImageGateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.workflow = WORKFLOW.read_text(encoding="utf-8")

    def test_chart_is_generated_before_the_report_text_is_sent(self) -> None:
        prep = self.workflow.index("- name: Prepare verified BTC ETF flow chart")
        text = self.workflow.index("- name: Send meaningful change to exact Telegram bot")
        self.assertLess(prep, text)
        prep_step = step_block(self.workflow, "Prepare verified BTC ETF flow chart")
        self.assertIn("if: hashFiles('out/crypto_liquidity_watch_telegram.txt') != ''", prep_step)
        self.assertNotIn("continue-on-error: true", prep_step)

    def test_photo_delivery_failure_is_not_silently_ignored(self) -> None:
        photo_step = step_block(self.workflow, "Send verified BTC ETF chart after text confirmation")
        self.assertNotIn("continue-on-error: true", photo_step)

    def test_chart_delivery_still_requires_preparation_and_text_receipt(self) -> None:
        photo_step = step_block(self.workflow, "Send verified BTC ETF chart after text confirmation")
        self.assertIn("steps.prepare_crypto_chart.outcome == 'success'", photo_step)
        self.assertIn("crypto_liquidity_watch_telegram_confirmed.json", photo_step)

    def test_crypto_state_advances_only_after_confirmed_photo(self) -> None:
        photo = self.workflow.index("- name: Send verified BTC ETF chart after text confirmation")
        persist = self.workflow.index("- name: Persist baseline or confirmed state")
        commit = self.workflow.index("- name: Commit watcher state")
        self.assertLess(photo, persist)
        self.assertLess(persist, commit)
        persist_step = step_block(self.workflow, "Persist baseline or confirmed state")
        self.assertIn("crypto_etf_flow_chart_receipt.json", persist_step)
        self.assertIn('data.get("status") == "confirmed"', persist_step)
        self.assertIn("Crypto text and chart delivery were not both confirmed", persist_step)

    def test_workflow_runs_this_regression_for_relevant_changes(self) -> None:
        self.assertIn('"tests/test_crypto_etf_workflow_image_gate.py"', self.workflow)
        self.assertIn("tests.test_crypto_etf_workflow_image_gate", self.workflow)


if __name__ == "__main__":
    unittest.main()
