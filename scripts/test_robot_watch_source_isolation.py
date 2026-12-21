"""Offline source and processing isolation regressions for ROBOTIS only."""
import datetime as dt
import json
import pathlib
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch
import robotis_physical_ai_watch as b

class SourceIsolation(unittest.TestCase):
    def test_valid_empty_is_not_xml_challenge(self):
        with patch.object(b,"fetch",return_value=b"<rss><channel/></rss>"):
            self.assertEqual(b.query_news("test"),[])
        for raw in (b"<html><body>blocked</body></html>",b"<rss/>"):
            with patch.object(b,"fetch",return_value=raw):
                with self.assertRaises(ET.ParseError):
                    b.query_news("test")

    def test_broken_article_preserves_other_rows_and_replays_next_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)
            rows=[{"title":x,"description":"","source":"test",
                   "link":"https://example.com/"+x,
                   "published":"2026-12-21T00:00:00+00:00"}
                  for x in ("bad","good")]
            state=p/"state.json"
            state.write_text(json.dumps({"seeded":True,"seen":[]}))
            from contextlib import ExitStack
            with ExitStack() as stack:
                for k,v in dict(STATE_PATH=state,OUT_DIR=p,PENDING_PATH=p/"pending.json",
                     ALERT_PATH=p/"alert.txt",STATUS_PATH=p/"status.md",
                     NOW=dt.datetime(2026,12,21,12,tzinfo=dt.timezone.utc),
                     QUERIES=["q"],FORCE=False,MAX_ALERTS=8,
                     query_news=lambda q:rows,topic_group=lambda t:"robotis",
                     key=lambda x:x["title"],
                     score=lambda x:(_ for _ in ()).throw(ValueError("bad row")) if x["title"]=="bad" else 30,
                     select_diverse=lambda items,seen,force,limit:[x for x in items if x["key"] not in seen][:limit],
                     category=lambda t,g:"test",meaning=lambda c:"test",risk=lambda c:"test",
                     verification=lambda x,g,t:"test",tag_for=lambda g:"test").items():
                    stack.enter_context(patch.object(b,k,v))
                # Keep a second successful query so the existing global
                # all-sources-failed guard remains active.
                b.QUERIES=["q","empty"]
                b.query_news=lambda q:rows if q=="q" else []
                b.main()
                first=json.loads(b.PENDING_PATH.read_text())
                self.assertEqual(first["last_selected"],["good"])
                self.assertEqual(first["source_health"]["outcome"],"partial")
                self.assertEqual(first["source_health"]["queries_complete"],1)
                self.assertEqual(first["source_health"]["queries_fetched"],2)
                self.assertEqual(len(first["source_retry_items"]),1)
                self.assertNotIn("bad",first["seen"])
                state.write_text(json.dumps(first))
                b.query_news=lambda q:[]
                b.score=lambda x:30
                b.main()
                second=json.loads(b.PENDING_PATH.read_text())
                self.assertEqual(second["last_selected"],["bad"])
                self.assertEqual(second["source_retry_items"],[])
                self.assertEqual(second["source_health"]["outcome"],"complete")

    def test_retry_only_transient_and_no_provider_block(self):
        import urllib.error
        self.assertTrue(b._transient_feed_error(TimeoutError()))
        self.assertTrue(b._transient_feed_error(ET.ParseError("bad")))
        for code in (401,403,429):
            self.assertFalse(b._transient_feed_error(urllib.error.HTTPError("https://example.com",code,"err",{},None)))
        self.assertFalse(b._transient_feed_error(KeyError("bad")))

if __name__=="__main__":unittest.main()
