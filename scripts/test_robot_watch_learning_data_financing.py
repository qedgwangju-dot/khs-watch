"""No-network regression for the scoped robot-learning-data financing lane."""
import datetime as dt
import types
import unittest
from unittest.mock import Mock
import robot_watch_learning_data_financing as m

class FundingTests(unittest.TestCase):
    def fixture(self, seen=(), when="2026-12-21T21:20:00+09:00"):
        responses={m.MECKA:b"<h2>Mecka raised a $126M Series C at $1.4B valuation</h2><img alt='Samsung'>",
                   m.NEWS:b"Dec 8, 2026 Series C Mecka $126M",
                   m.SBVA:"2026-12-10 메카 1억2600만 달러 시리즈 C 14억 달러".encode()}
        base=types.SimpleNamespace(NOW=dt.datetime.fromisoformat(when),QUERIES=[],
            load_state=lambda:{"seeded":True,"seen":list(seen)},
            fetch=Mock(side_effect=lambda url,timeout=10:responses[url]),
            query_news=lambda q:[],topic_group=lambda t:"prior",score=lambda x:12,key=lambda x:"prior:"+x["title"],
            category=lambda t,g:"old",meaning=lambda c:"old",risk=lambda c:"old",verification=lambda x,g,t:"old",
            tag_for=lambda g:"old",select_diverse=lambda items,seen,force,limit:[x for x in items if x["key"] not in seen][:limit],
            clean_title=lambda t,s:t)
        return base
    def test_review_requires_official_sources_and_uses_real_report_date(self):
        b=self.fixture()
        item=m.reviewed(b)[0]
        self.assertEqual(item["published"],m.REPORT)
        self.assertEqual(item["link"],m.NAVER)
        self.assertTrue(item["mecka_reviewed"])
        self.assertEqual(b.fetch.call_count,3)
        self.assertIn("개별 투자액",item["description"])
        self.assertIn("2026-12-08",item["description"])
        b.fetch=Mock(return_value=b"no verified data")
        with self.assertRaises(RuntimeError):m.reviewed(b)
    def test_confirmed_state_and_expiry_never_backfill_again(self):
        for b in (self.fixture([m.KEY]),self.fixture(when="2026-12-26T00:00:00+09:00")):
            self.assertEqual(m.reviewed(b),[])
            b.fetch.assert_not_called()
    def test_same_round_korean_english_reprints_get_one_key(self):
        b=self.fixture();m.install(b)
        for t in (m.ORIGINAL_TITLE,
                  "로봇 학습 데이터 기업 메카, 1억2600만달러 시리즈C 투자 유치 - 매일경제",
                  "Robotics startup Mecka raises $126M Series C at $1.4B valuation - TechCrunch",
                  "SBVA, 美 로봇 훈련 데이터 기업 메카에 시리즈C 투자 참여"):
            x={"title":t,"link":"https://publisher.example/a"}
            self.assertTrue(m.mecka_c(x),t)
            self.assertEqual(b.key(x),m.KEY)
            self.assertEqual(b.score(x),0)
        self.assertFalse(m.mecka_c({"title":"뉴로메카 시리즈C 투자 유치"}))
        self.assertFalse(m.mecka_c({"title":"Mecka Series D raises new investment"}))
        self.assertFalse(m.mecka_c({"title":"Mecka Series C extension funding"}))
    def test_new_named_round_and_false_positives(self):
        a={"title":"Robot training data startup Acme raises Series A funding","source_url":"https://techcrunch.com"}
        self.assertEqual(m.named_round(a),"acme|series-a|round")
        self.assertEqual(m.named_round(dict(a,title="Robot training data startup Acme raises Series B funding")),"acme|series-b|round")
        for x in (dict(a,source_url="https://untrusted.example"),
                  dict(a,title="Robot training data startup Acme seeks funding Series A"),
                  dict(a,title="로봇 관련주 주가 급등 투자 기대감 시리즈A")):
            self.assertEqual(m.named_round(x),"")
    def test_installed_selection_respects_cap_and_seen(self):
        b=self.fixture();m.install(b);m.install(b)
        x=b.query_news(m.RECOVERY)[0];x["key"]=b.key(x)
        self.assertEqual(b.topic_group(x["title"]+" "+x["description"]),m.GROUP)
        self.assertEqual(b.key(x),m.KEY)
        self.assertEqual(b.score(x),89)
        self.assertEqual(len(b.QUERIES),5)
        self.assertEqual(b.select_diverse([{"key":"old"},x],set(),False,1),[x])
        self.assertEqual(b.select_diverse([x],{m.KEY},False,1),[])

if __name__=="__main__":unittest.main()
