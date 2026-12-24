import unittest
from scripts import europe_sovereign_yield_delivery as d

class EuropeDeliveryJournalTests(unittest.TestCase):
    def test_stable_event_key_ignores_quote_timestamp_and_value(self):
        old={"events":[{"key":"fr10:above:4.75","type":"trigger","summary":"4.760%"}]}
        new={"events":[{"key":"fr10:above:4.75","type":"trigger","summary":"4.800%"}]}
        self.assertEqual(d.event_identity(old,"baseline"),d.event_identity(new,"baseline"))
        self.assertNotEqual(d.event_identity(old,"baseline"),d.event_identity(new,"new baseline"))

    def test_unconfirmed_and_partial_cannot_be_retried(self):
        for status in ("in_flight","unknown","partial_confirmed"):
            self.assertEqual(d.decide({"e":{"status":status,"events":["k"],"destination":"d","baseline":"b"}},"e",["k"],"b","d"),"blocked")

    def test_rejected_without_verified_chunk_can_retry(self):
        self.assertEqual(d.decide({"e":{"status":"rejected","events":["k"],"destination":"d","baseline":"b"}},"e",["k"],"b","d"),"send")

    def test_confirmed_state_save_failure_recovers_without_resend(self):
        row={"status":"confirmed","events":["k"],"destination":"d","baseline":"b","chunk_count":2,"confirmed_chunks":2}
        self.assertEqual(d.decide({"e":row},"e",["k"],"b","d"),"recover")
        self.assertEqual(d.decide({"e":row},"new",["k","other"],"b","d"),"blocked")
        self.assertEqual(d.decide({"e":row},"new",["k"],"new baseline","d"),"send")
        self.assertEqual(d.decide({"e":row},"e",["k"],"b","wrong"),"blocked")

    def test_unrelated_event_not_blocked(self):
        self.assertEqual(d.decide({"old":{"status":"unknown","events":["a"]}},"new",["b"],"b","d"),"send")

if __name__=="__main__":
    unittest.main()
