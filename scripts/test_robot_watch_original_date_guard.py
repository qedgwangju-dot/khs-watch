"""Offline ROBOTIS-only source and original-date regressions; no Telegram."""
import datetime as dt
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import urllib.error
import unittest
import robot_watch_original_date_guard as guard
import robot_watch_dec05_integrity as prior
import physical_ai_watch_figure_entry as figure
import robot_watch_counterpoint_shipments as cp

NOW=dt.datetime(2026,12,26,12,tzinfo=dt.timezone.utc)
TITLE="로봇 제조사 신규 부품 공급계약 체결"
SOURCE="테스트 매체"
def row(title=TITLE,source=SOURCE,published="2026-12-26T10:00:00+09:00",link="https://news.google.com/rss/articles/test"):
    x=dict(title=title+" - "+source,source=source,source_url="https://publisher.example.com",published=published,description=title,link=link,group="robotis",score=40)
    x["key"]=guard.digest(title.lower()+"|"+source.lower())
    return x
def metadata(title=TITLE,pub="2026-12-26",mod=""):
    return '<html><head><meta property="og:title" content="'+title+'"><meta property="article:published_time" content="'+pub+'">'+('<meta property="article:modified_time" content="'+mod+'">' if mod else '')+'</head></html>'
def parsed(pub,mod="",url="https://publisher.example.com/news/new"):
    return dict(guard.parse_metadata(metadata(pub=pub,mod=mod),TITLE),original_url=url)

class OriginalDateTest(unittest.TestCase):
    def test_old_source_not_fresh_rss(self):
        self.assertEqual(guard.classify(row(),parsed("2025-11-04"),NOW,[]),"block_verified_old")
    def test_modified_old_article_is_not_automatic_new_event(self):
        self.assertEqual(guard.classify(row(),parsed("2025-11-04","2026-12-26"),NOW,[]),"hold_old_modified")
    def test_recent_original_and_future_date(self):
        self.assertEqual(guard.classify(row(),parsed("2026-12-25"),NOW,[]),"pass_verified_publication")
        self.assertEqual(guard.classify(row(),parsed("2027-01-01"),NOW,[]),"hold_invalid_date")
    def test_conflict_and_unrelated_page(self):
        self.assertIsNone(guard.parse_metadata(metadata(title="다른 기사"),TITLE))
        h=metadata()+ '<meta property="article:published_time" content="2025-01-01">'
        self.assertIsNone(guard.parse_metadata(h,TITLE))
        h='<script type="application/ld+json">'+json.dumps({"@graph":[{"@type":"NewsArticle","headline":"다른 기사","datePublished":"2026-12-26"},{"@type":"NewsArticle","headline":TITLE,"datePublished":"2025-11-04"}]},ensure_ascii=False)+'</script>'
        self.assertEqual(guard.parse_metadata(h,TITLE)["original_date"],"2025-11-04")
    def test_same_article_cross_day_and_true_update(self):
        original=parsed("2026-12-25")
        self.assertEqual(guard.classify(row(),original,NOW,[dict(row(),**original)]),"block_confirmed_original")
        changed=parsed("2026-12-25","2026-12-26")
        self.assertEqual(guard.classify(row(),changed,NOW,[dict(row(),**original)]),"hold_updated_original")
        different=parsed("2026-12-26",url="https://publisher.example.com/news/other")
        self.assertEqual(guard.classify(row(link="https://news.google.com/rss/articles/different"),different,NOW,[dict(row(),**original)]),"pass_verified_publication")
    def test_unverified_generic_is_held_but_specialized_is_retained(self):
        self.assertTrue(guard.generic(row()))
        self.assertEqual(guard.classify(row(),None,NOW,[]),"hold_unverified_publication")
        self.assertEqual(guard.classify(row(),None,NOW,[row()]),"block_confirmed_article_identity")
        x=dict(row(),key="b"*64)
        self.assertEqual(guard.classify(x,None,NOW,[]),"pass_existing_specialized")
        self.assertEqual(guard.classify(dict(x,direct_recovery=True),None,NOW,[]),"pass_existing")
    def test_publisher_rss_and_public_url_scope(self):
        home="https://publisher.example.com";feed=home+"/rss";article=home+"/news/42"
        docs={home:(home,b'<link rel="alternate" type="application/rss+xml" href="/rss">',"utf-8"),
              feed:(feed,('<rss><channel><item><title>'+TITLE+'</title><link>'+article+'</link></item></channel></rss>').encode(),"utf-8")}
        with patch.object(guard,"_public_read",side_effect=lambda u,*_:docs[u]):
            self.assertEqual(guard.discover_publisher_article(row(),"publisher.example.com"),article)
        self.assertFalse(guard.allowed("https://127.0.0.1/a","127.0.0.1"))
        self.assertFalse(guard.allowed("https://unrelated.example.net/a","publisher.example.com"))
        self.assertTrue(guard.allowed(article,"publisher.example.com"))
    def test_reselection_and_pending_state_not_seen(self):
        old=row("과거 로봇 제조사 신규 부품 공급계약 체결")
        good=row("별도 고객 신규 양산 물량 확정",link="https://news.google.com/rss/articles/new")
        missing=row("원문 확인되지 않은 신규 고객 기사",link="https://news.google.com/rss/articles/missing")
        old["score"]=60;missing["score"]=50;good["score"]=40
        def pick(items,seen,force,limit):return [x for x in items if x["key"] not in seen][:limit]
        with TemporaryDirectory() as d:
            p=Path(d);base=SimpleNamespace(select_diverse=pick,NOW=NOW,PENDING_PATH=p/"pending.json",ALERT_PATH=p/"alert.txt",OUT_DIR=p)
            values={old["key"]:parsed("2025-11-04"),good["key"]:parsed("2026-12-26"),missing["key"]:None}
            g=guard.Gate(base,{},verify_fn=lambda x:values[x["key"]])
            selected=g.select([old,missing,good],set(),False,1)
            self.assertEqual([x["key"] for x in selected],[good["key"]])
            base.PENDING_PATH.write_text(json.dumps({"last_selected":[good["key"]],"last_selected_events":[good],"seen":[good["key"]]}))
            base.ALERT_PATH.write_text("")
            g.finalize();state=json.loads(base.PENDING_PATH.read_text())
            self.assertEqual(state["seen"],[good["key"]])
            self.assertEqual(state["freshness_pending"][0]["item"]["key"],missing["key"])
            self.assertEqual(state["last_selected_events"][0]["original_date"],"2026-12-26")
            self.assertNotIn(old["key"],state["seen"])

class SourceRegression(unittest.TestCase):
    def test_real_xml_and_invalid_entity(self):
        xml='<?xml version="1.0"?>\n<rss><channel><title>adcock_brett</title><item><title>A & B\\x test</title><description>c\x01d</description><link>https://nitter.ca/adcock_brett/status/1234567890123456789</link></item></channel></rss>'
        self.assertEqual(figure._parse_nitter_rss(xml).findtext("./channel/item/title"),r"A & B\x test")
        self.assertEqual(figure._parse_nitter_rss(xml).findtext("./channel/item/description"),"cd")
        with self.assertRaises(ValueError):figure._parse_nitter_rss("<html>Access denied</html>")
    def test_figure_account_and_no_news_distinction(self):
        xml='<rss><channel><title>adcock_brett</title><link>https://nitter.ca/adcock_brett</link></channel></rss>'
        with patch.object(figure.legacy,"_request_text",return_value=xml):
            self.assertEqual(figure._from_figure_nitter("https://nitter.ca/adcock_brett/rss"),[])
        with patch.object(figure.legacy,"_request_text",return_value='<rss><channel><title>other account</title></channel></rss>'):
            with self.assertRaises(ValueError):figure._from_figure_nitter("https://nitter.ca/adcock_brett/rss")
        with patch.object(figure,"_from_figure_x_syndication",side_effect=ValueError("blocked")),patch.object(figure,"_from_figure_nitter",return_value=[]),patch.object(figure,"_from_figure_mirror",side_effect=ValueError("blocked")):
            self.assertEqual(figure._fetch_figure_founder_x(),[])
        with patch.object(figure,"_from_figure_x_syndication",side_effect=ValueError("blocked")),patch.object(figure,"_from_figure_nitter",side_effect=ValueError("blocked")),patch.object(figure,"_from_figure_mirror",return_value=[dict(x_status_id="1",discovery_only=True)]):
            with self.assertRaises(RuntimeError):figure._fetch_figure_founder_x()
    def test_counterpoint_independent_press_route(self):
        page=cp.PublicHTML();page.feed('<h1>Robotics Latest Research</h1><a href="/en/insights/physical-ai-ces-2027">Dec 22, 2026</a>')
        with patch.object(cp,"fetch_public",return_value=page):self.assertEqual(cp.direct_rows(NOW),[])
        blocked=urllib.error.HTTPError(cp.COVERAGE,403,"blocked",None,None)
        press=cp.PublicHTML();press.feed('<h1>Latest insights</h1><a href="/en/insights/global-humanoid-robot-shipments-q4-2026">new</a>')
        body=cp.PublicHTML();body.feed('<h1>Global Humanoid Robot Shipments Q4 2026</h1><p>Published Dec 26, 2026</p><p>Global humanoid robot shipments exceeded 25,000 units.</p>')
        def read(url):
            if url==cp.COVERAGE:raise blocked
            if url==cp.PRESS_URL:return press
            return body
        with patch.object(cp,"fetch_public",side_effect=read):
            with self.assertRaises(urllib.error.HTTPError):cp.direct_rows(NOW)
            self.assertEqual(cp.press_rows(NOW)[0]["cp_total"],25000)
    def test_rate_limit_not_immediately_retried(self):
        calls=[]
        def limited(q):
            calls.append(q);raise urllib.error.HTTPError("https://example.com",429,"rate limit",None,None)
        base=SimpleNamespace(key=lambda x:"a"*64,topic_group=lambda _:None,query_news=limited)
        prior.install(base)
        with self.assertRaises(urllib.error.HTTPError):base.query_news("test")
        self.assertEqual(calls,["test"])

if __name__=="__main__":unittest.main(verbosity=2)
