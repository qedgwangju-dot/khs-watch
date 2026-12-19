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
