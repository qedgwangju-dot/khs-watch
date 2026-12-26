"""Offline tests: real receipt history, known aliases, new material changes."""
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
import robot_watch_receipt_history as receipts
import robot_watch_original_date_guard as guard

NOW=dt.datetime(2026,12,26,14,tzinfo=dt.timezone.utc)
def row(title,link="https://news.google.com/rss/articles/new",source="독립 보도",day="2026-12-26",description=None):
    r=dict(title=title+" - "+source,link=link,source=source,source_url="https://example.com",published=day+"T12:00:00+09:00",description=description if description is not None else title,group="ess_battery",score=40)
    r["key"]=guard.digest(title.lower()+"|"+source.lower());return r
class ReceiptTest(unittest.TestCase):
    def setUp(self):self.history=receipts.merge_history({})
    def test_seed(self):
        self.assertEqual(len(self.history),43)
        self.assertEqual(len({x["receipt_run_id"] for x in self.history}),21)
        self.assertEqual(len({x["key"] for x in self.history}),43)
        self.assertTrue(all(x["state_commit"] for x in self.history))
    def test_known_old(self):
        for x in [
            row("삼성SDI, 2조 원대 미국 ESS 시장 진출... 전기차 배터리 라인 LFP 전환"),
            row("LG전자 CES 2026에서 홈 로봇 클로이드 공개"),
            row("LG전자 16만8100원 강보합…LG전자·엔비디아 로봇 학습 거점 추진",source="잡포스트"),
        ]:self.assertEqual(guard.classify(x,None,NOW,self.history),"block_reviewed_old_or_recap")
    def test_confirmed_event_aliases(self):
        for x in [
            row("SK온·현대글로비스 북미 ESS 물류 협력"),
            row("LG전자 데이터팩토리 로봇 1,000대로 늘린다"),
            row("피겨 AI The Loop 400대 연구시설 공개"),
            row("Figure AI 핵심 업데이트",link="https://x.com/adcock_brett/status/2135405574384984472"),
            row("SK온 네오볼타 9GWh ESS 팩 공급 본계약 체결"),
        ]:self.assertEqual(guard.classify(x,None,NOW,self.history),"block_confirmed_event_family",x["title"])
    def test_material_updates_not_aliases(self):
        for t in [
            "SK온·현대글로비스 북미 ESS 신규 물류계약 체결",
            "SK온·현대글로비스 북미 ESS 실제 운송 개시",
            "LG전자 데이터팩토리 로봇 1,000대 배치 완료",
            "LG전자 데이터팩토리 로봇 1,000대 실제 투입",
            "LG전자 데이터팩토리 로봇 1,000대 배치",
            "SK온·현대글로비스 북미 ESS 물류 운영 시작",
            "LG전자 데이터팩토리 1,500대 목표 상향",
            "LG전자 CES 2027 이족보행 클로이드 첫 공개",
            "피겨 AI The Loop 500대 연구시설 증설",
            "피겨 AI The Loop 400대 작업 성공률 80%",
            "SK온 네오볼타 9GWh ESS 셀 공급계약",
            "SK온 네오볼타 9GWh ESS 팩 계약 납기 변경",
        ]:self.assertEqual(receipts.family(row(t)),"",t)
        x=row("LG전자 데이터팩토리 로봇 1,000대로 늘린다",description="2027년 별도 신규 고객 계약 체결")
        self.assertEqual(receipts.family(x),"")
    def test_exact_link_and_tracking(self):
        x=row("신규 로봇 공급계약",link="https://news.google.com/rss/articles/id?oc=5")
        y=dict(x,link="https://news.google.com/articles/id?hl=ko")
        self.assertEqual(guard.classify(y,None,NOW,[x]),"block_confirmed_article_identity")
        changed=dict(y,title="실제 새 고객 공급계약 체결")
        self.assertEqual(guard.classify(changed,None,NOW,[x]),"hold_confirmed_article_changed")
        self.assertNotEqual(receipts.canonical_url("https://publisher.com/a?id=1"),receipts.canonical_url("https://publisher.com/a?id=2"))
    def test_same_original_within_run_and_expiry(self):
        x=row("별도 신규 고객 부품 양산",link="https://news.google.com/rss/articles/a")
        y=row("별도 신규 고객 부품 양산",link="https://news.google.com/rss/articles/b",source="다른 매체")
        meta=dict(original_date="2026-12-26",modified_date="",original_url="https://example.com/real")
        old=row("기한 만료 검증대기 기사",day="2026-12-20")
        def pick(items,seen,force,limit):return items[:limit]
        with TemporaryDirectory() as tmp:
            p=Path(tmp);base=SimpleNamespace(select_diverse=pick,NOW=NOW,PENDING_PATH=p/"pending.json",ALERT_PATH=p/"alert.txt",OUT_DIR=p)
            g=guard.Gate(base,{"freshness_pending":[{"item":old,"reason":"hold_unverified_publication"}]},verify_fn=lambda _:meta)
            self.assertEqual(len(g.select([x,y],set(),False,2)),1)
            base.PENDING_PATH.write_text(json.dumps({"last_selected":[x["key"]],"last_selected_events":[x],"seen":[x["key"]]}))
            base.ALERT_PATH.write_text("")
            g.finalize();state=json.loads(base.PENDING_PATH.read_text())
            self.assertEqual(state["freshness_expired"][0]["status"],"expired_unverified_not_sent")
            self.assertNotIn(old["key"],state["seen"])
            self.assertNotIn(y["key"],state["seen"])
if __name__=="__main__":unittest.main(verbosity=2)
