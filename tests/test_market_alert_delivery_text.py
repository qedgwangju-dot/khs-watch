import io
import json
import unittest
from unittest.mock import patch

from scripts import market_alert_delivery as delivery


class MarketDeliveryTextTests(unittest.TestCase):
    def send(self, returned_text, chat_id=123):
        route = {
            "public": {"bot_username": "test_bot", "recipient_sha256": "test_hash"},
            "chat_id": "123",
            "bot_id": 456,
            "configured_chat": "123",
            "token": "test",
        }
        response = {
            "ok": True,
            "result": {
                "message_id": 1,
                "chat": {"id": chat_id, "type": "private"},
                "from": {"id": 456},
                "date": 1797305695,
                "text": returned_text,
            },
        }
        events = []
        with (
            patch.object(delivery, "verify_route", return_value=route),
            patch.object(delivery, "_states", return_value={}),
            patch.object(delivery, "_append", side_effect=events.append),
            patch.object(delivery.urllib.request, "urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as post,
            patch.object(delivery, "_receipts", {}),
        ):
            try:
                result = delivery.send_message("<b>Market</b>\nDetail\n")
            except delivery.DeliveryUncertain:
                result = None
            self.assertEqual(post.call_count, 1)
        return result, events

    def test_terminal_newline_removed_by_telegram(self):
        result, events = self.send("Market\nDetail")
        self.assertEqual(result, 1)
        self.assertEqual(events[-1]["status"], "confirmed")

    def test_other_text_changes_remain_uncertain(self):
        result, events = self.send("Market\nChanged")
        self.assertIsNone(result)
        self.assertEqual(events[-1]["status"], "uncertain")

    def test_wrong_destination_remains_uncertain(self):
        result, events = self.send("Market\nDetail", chat_id=999)
        self.assertIsNone(result)
        self.assertEqual(events[-1]["status"], "uncertain")


if __name__ == "__main__":
    unittest.main()
