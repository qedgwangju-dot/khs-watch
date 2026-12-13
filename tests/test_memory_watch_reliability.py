import datetime as dt
import json
import pathlib
import tempfile
import unittest
from unittest.mock import patch

from scripts import memory_watch_reliability as m


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 12, 13, 13, 27, tzinfo=m.UTC)
        self.state = {"last_scan_coverage": {"complete": True,
            "started_at_kst": "2026-12-13T13:17:01+00:00",
            "finished_at_kst": "2026-12-13T13:24:00+00:00"}}

    def test_missing_stale_partial_future(self):
        self.assertTrue(m.backup_due({}, self.now))
        self.assertFalse(m.backup_due(self.state, self.now))
        self.assertTrue(m.backup_due(self.state, self.now+dt.timedelta(hours=1)))
        self.assertTrue(m.backup_due(self.state, self.now-dt.timedelta(minutes=5)))
        self.state["last_scan_coverage"]["complete"]=False
        self.assertTrue(m.backup_due(self.state, self.now))

    def test_pending_jpm_requires_recovery_even_after_green_scan(self):
        self.state["jpm_memory_cycle_20261212"]={"event_id":"jpm-global-memory-20261212-v1"}
        self.assertTrue(m.backup_due(self.state,self.now))
        self.state["memory_dec13_revision_order_detail"]={"jpm_revision_id":"sent"}
        self.assertFalse(m.backup_due(self.state,self.now))

    def test_hour_boundary(self):
        self.assertTrue(m.backup_due(self.state,self.now.replace(hour=14,minute=7)))


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.sig="a"*64
        self.other="b"*64
        self.digests={"memory_pending_state.json":"hash"}
        self.receipt={"status":"confirmed","recipient_verified":True,
                      "message_ids":[698,699],"alert_signature":self.sig}
        self.active={"signature":self.sig,"status":"started","pending_digests":self.digests}
        self.doc={"active":self.active}

    def test_before_request_and_lost_ack_block_next_run_even_changed_text(self):
        for signature in (self.sig,self.other,None):
            with self.assertRaises(RuntimeError):
                m.decision(self.doc,{},signature,self.digests)

    def test_partial_delivery_blocks_retry(self):
        self.active["operations"]=[{"status":"confirmed","message_ids":[698]},
                                   {"status":"delivery_unconfirmed"}]
        with self.assertRaises(RuntimeError):
            m.decision(self.doc,{},self.sig,self.digests)

    def test_confirmed_receipt_recovery_without_resend_requires_same_state(self):
        self.active.update(status="confirmed",receipt=self.receipt)
        self.doc["confirmed_signatures"]={self.sig:[698,699]}
        self.assertEqual(m.decision(self.doc,{},self.sig,self.digests),"recover")
        with self.assertRaises(RuntimeError):
            m.decision(self.doc,{},self.sig,{"different":"hash"})
        with self.assertRaises(RuntimeError):
            m.decision(self.doc,{},self.other,self.digests)
        state={"delivery_receipt":self.receipt}
        self.assertEqual(m.decision(self.doc,state,self.other,self.digests),"new")
        self.assertEqual(m.decision(self.doc,state,None,{}),"clear")
        with self.assertRaises(RuntimeError):
            m.decision(self.doc,state,self.sig,self.digests)

    def test_journal_begin_requires_persist_before_send_and_finish_rejects_partial(self):
        j=m.RemoteJournal()
        j.doc={}
        j.state={}
        with patch.object(j,"check",return_value="new"),patch.object(j,"persist",side_effect=RuntimeError("push failed")):
            with self.assertRaises(RuntimeError):
                j.begin(self.sig,self.digests,[2],"123")
        def persist(doc):
            j.doc=doc
        with patch.object(j,"check",return_value="new"),patch.object(j,"persist",side_effect=persist):
            self.assertIsNone(j.begin(self.sig,self.digests,[2],"123"))
            j.progress([{"status":"requested_unconfirmed"}])
            with self.assertRaises(RuntimeError):
                j.finish(self.receipt)
            j.progress([{"status":"confirmed","message_ids":[698,699]}])
            j.finish(self.receipt)
            self.assertEqual(j.doc["active"]["receipt"],self.receipt)
            self.assertEqual(j.doc["confirmed_signatures"][self.sig],[698,699])

    def test_pending_fingerprint_preserves_semantic_state(self):
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d)/"memory_pending_state.json"
            path.write_text(json.dumps({"updated_at_kst":"1","event":"a"}))
            a=m.pending_digests(d)
            path.write_text(json.dumps({"updated_at_kst":"2","event":"a"}))
            self.assertEqual(a,m.pending_digests(d))
            path.write_text(json.dumps({"updated_at_kst":"2","event":"b"}))
            self.assertNotEqual(a,m.pending_digests(d))

    def test_signature_matches_existing_normalization(self):
        a="조회 2026-12-13 13:17 KST\n\n\nnew   facts"
        b="조회 2026-12-13 13:47 KST\n\nnew facts"
        self.assertEqual(m.semantic_signature(a),m.semantic_signature(b))


if __name__=="__main__":
    unittest.main()
