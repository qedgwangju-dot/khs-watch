"""Offline incident regression: all 33 delivered rows, material upgrades,
source metadata distinction, bounded retry, and actual renderer. No sends."""
import datetime as dt
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import urllib.error
import robot_watch_dec05_integrity as repair
import physical_ai_watch_airan_guard as entry
from robot_watch_delivery import build_chunks

def row(x):
    return dict(x, description=repair._title(x)+" "+x["source"])

def run():
    base=entry.base
    saved=base.STATE_PATH.read_bytes()
    state=json.loads(saved)
    seen=set(state["seen"])
    assert len(repair.RECORDS)==33
    assert repair.HISTORICAL <= seen, "Historical verified delivery keys missing"
    items=[row(x) for x in repair.RECORDS]
    keys=[]
    for x in items:
        assert repair.family(x)==x["family"], x["title"]
        actual=base.key(x)
        assert actual==repair.CANONICAL[x["family"]], (x["title"],actual)
        assert actual in seen
        keys.append(actual)
    assert len(set(keys))==7, "Only verified direct duplicates may collapse"
    assert not base.select_diverse([dict(x,key=base.key(x),score=40) for x in items],seen,False,8)
    for t,d,s in [
       ("LG전자, CES 2027 이족보행 클로이드 실제 작업 시연 완료","2027-01-05T08:00:00+09:00","LG전자"),
       ("삼성SDI, 미국 LFP ESS SBB 2.0 신규 고객 5GWh 공급계약 체결","2026-12-05T10:00:00+09:00","신규 보도"),
       ("삼성SDI, 3차 ESS 최종 낙찰 물량 800MW 변경","2026-12-05T10:00:00+09:00","신규 보도"),
       ("머스크, 옵티머스 대량생산 일정 2028년으로 변경","2026-12-05T10:00:00+09:00","신규 보도")]:
        x=dict(title=t,description=t,source=s,published=d,link="https://news.google.com/rss/articles/upgrade")
        assert repair.family(x)=="" and base.key(x) not in repair.HISTORICAL, t
    # A new detail under the same old headline cannot be swallowed.
    old=row(next(x for x in repair.RECORDS if x["family"]=="sdi_jabon_combo"))
    changed=dict(old,description="12월 4일 최종 낙찰 물량 800MW로 변경")
    assert base.key(changed)!=repair.CANONICAL[old["family"]]
    # Test new dated exact-title dedup through a known source-dependent stub,
    # keeping independent dates/real detailed bodies eligible.
    import hashlib
    h=lambda x:hashlib.sha256((x["title"]+"|"+x["source"]).encode()).hexdigest()
    stub=SimpleNamespace(key=h,topic_group=lambda _: "ess_battery",query_news=lambda q:[])
    repair.install(stub)
    def new(src,day):
        t="삼성SDI 북미 ESS 배터리 신규 공급계약 체결"
        return dict(title=t+" - "+src,source=src,description=t+" "+src,published=day,link="https://news.google.com/rss/articles/"+src)
    a,b=new("A","2026-12-06T11:00:00+09:00"),new("B","2026-12-06T12:00:00+09:00")
    assert stub.key(a)==stub.key(b)
    assert stub.key(new("B","2026-12-07T12:00:00+09:00"))!=stub.key(a)
    assert stub.key(dict(b,description="새 계약 17GWh, 2028년 공급"))!=stub.key(a)
    # Bounded transient retry, no retry on forbidden HTTP.
    calls=[]
    def transient(q):
        calls.append(q)
        if len(calls)==1: raise urllib.error.URLError("transient")
        return []
    s=SimpleNamespace(key=h,topic_group=lambda _:None,query_news=transient)
    repair.install(s)
    with patch.object(repair.time,"sleep"):
        assert s.query_news("test")==[] and len(calls)==2
    calls=[]
    def forbidden(q):
        calls.append(q); raise urllib.error.HTTPError("https://example.com",403,"blocked",None,None)
    s=SimpleNamespace(key=h,topic_group=lambda _:None,query_news=forbidden)
    repair.install(s)
    try: s.query_news("test")
    except urllib.error.HTTPError: pass
    else: raise AssertionError("failure converted to no news")
    assert len(calls)==1
    # Run the existing base selection/rendering without live I/O or state writes.
    with TemporaryDirectory(prefix="robot-dec05-") as d:
        root=Path(d)
        with patch.object(base,"STATE_PATH",root/"state.json"), \
             patch.object(base,"OUT_DIR",root),patch.object(base,"PENDING_PATH",root/"pending.json"), \
             patch.object(base,"ALERT_PATH",root/"alert.txt"),patch.object(base,"STATUS_PATH",root/"status.md"), \
             patch.object(base,"NOW",dt.datetime(2026,12,5,0,0,tzinfo=dt.timezone.utc)), \
             patch.object(base,"QUERIES",["incident-fixture"]),patch.object(base,"query_news",return_value=items), \
             patch.object(base,"FORCE",False),patch("urllib.request.urlopen",side_effect=AssertionError("offline HTTP")):
            base.STATE_PATH.write_bytes(saved)
            base.main()
            repair.enrich_rendered(base)
            base.reconcile_pending_with_rendered(state)
            pending=json.loads(base.PENDING_PATH.read_text())
            assert not pending["last_selected"] and not base.ALERT_PATH.read_text().strip()
            assert seen<=set(pending["seen"])
            # Verify rendering with an uncommitted synthetic single event.
            x=row(repair.RECORDS[0])
            x["key"]=repair.CANONICAL[x["family"]]
            base.PENDING_PATH.write_text(json.dumps({"last_selected":[x["key"]],"last_selected_events":[x]},ensure_ascii=False))
            base.ALERT_PATH.write_text('<b>알림</b>\n\n<b>1. '+repair._title(x)+'</b>\n<b>분류</b>  ESS\n<b>출처</b>  보도\n<b>확인</b>  보도 단계\n\n💡 <b>핵심</b>  중국 공급조절·가격 반등\n⚠️ <b>체크</b>  기존 확인\n<a href="'+x["link"]+'"><b>원문</b></a>\n\n──────────────────\n')
            repair.enrich_rendered(base)
            rendered=base.ALERT_PATH.read_text()
            assert "273Ah" in rendered and "16GWh" in rendered and "기존 계약" in rendered
            assert len(build_chunks(rendered,json.loads(base.PENDING_PATH.read_text())))==1
    assert base.STATE_PATH.read_bytes()==saved
    print("Dec-05 33/33 verified delivery fixtures, 7 retained identities, material upgrades, bounded retry and no-send rendering: PASS")



# Actual delivered message 524 candidate; date variants are intentional.
DEC26_INCIDENT = json.loads("{\"title\":\"삼성SDI, 테슬라와 ESS 배터리 공급 협상…3조원 규모 ‘빅딜’ 가시화 - 다나와 자동차\",\"source\":\"다나와 자동차\",\"source_url\":\"https://auto.danawa.com\",\"link\":\"https://news.google.com/rss/articles/CBMipAFBVV95cUxOdEV2V0ltblVUaEMwLUxGT2J4c3lvcWJJOE5ycFYxVXA2Nm9fVFRCM2NTdDBaX0k1VHVnc3lHLTlTT0syRHZ5NDBQeXZoUHpMYm5WclA2UnFnaU5VOEFkMnpZQ3hycTNuMTRFWWw0dEZBMk1fY01WS3hVb2xzVjA4S085ZHRXd2FZcldERDBRZ2tRU2ltdi1lQlZ4LUU3bTItb1ZwOA?oc=5\",\"published\":\"2026-12-25T17:24:10+00:00\",\"group\":\"ess_battery\"}")

def run_dec26_replay(base):
    old = dict(DEC26_INCIDENT, description=repair._title(DEC26_INCIDENT))
    same = [
        old,
        dict(old, published="2027-01-04T02:24:00+09:00"),
        dict(old, title="삼성SDI 테슬라 ESS 배터리 공급 협상 3조원 빅딜 - 새 매체",
             source="새 매체", link="https://news.google.com/rss/articles/repost2"),
        dict(old, title="Samsung SDI in talks with Tesla for ESS battery supply worth 3 trillion won",
             source="Other media", link="https://news.google.com/rss/articles/repost3"),
        dict(old, link=repair.SDI_TESLA_ORIGINAL_URL, published="2025-11-04T00:00:00+09:00"),
        dict(old, description="향후 3년간 연간 10GWh 수준 공급 가능성. 협상 막바지로 알려졌으나 구체 사항 미확정."),
    ]
    for x in same:
        assert repair.historical_replay(x), x["title"]
        assert base.key(x) == repair.SDI_TESLA_NEGOTIATION_KEY, x["title"]
        # Even if old history is absent or a force summary runs, no replay.
        scored = dict(x, key=base.key(x), score=50)
        assert not base.select_diverse([scored], set(), False, 8), x["title"]
        assert not base.select_diverse([scored], set(), True, 8), x["title"]
    updates = [
        ("삼성SDI, 테슬라 ESS 배터리 추가 공급계약 체결", "추가 공급계약 체결 12GWh"),
        ("삼성SDI 테슬라 3조원 ESS 배터리 공급 협상 재개", "협상 재개"),
        ("삼성SDI 테슬라 ESS 3조원 계약 물량 증액", "기존 대비 계약 물량 증액"),
        ("삼성SDI 테슬라 ESS 배터리 3조원 공급 협상 관련 양산 일정 변경", "양산 일정 변경"),
        ("삼성SDI, 글로벌 ESS 신규 고객 3조원대 10GWh 계약", "SPE 4라인 320Ah, 장비 반입"),
        ("삼성SDI, 테슬라 ESS 배터리 3조원 공급 협상", "신규 계약 체결, 12GWh 확정"),
        ("로보티즈 DYNAMIXEL 신규 고객 2만대 공급계약 체결", "공급계약 체결"),
    ]
    for n,(title,body) in enumerate(updates):
        x=dict(old,title=title,description=body,source="독립 보도",
               link="https://news.google.com/rss/articles/new"+str(n),
               group="robotis" if "로보티즈" in title else "ess_battery")
        assert not repair.historical_replay(x), title
        assert base.key(x)!=repair.SDI_TESLA_NEGOTIATION_KEY, title
        x=dict(x,key=base.key(x),score=50)
        assert x in base.select_diverse([x],set(),False,8), title
    saved=base.STATE_PATH.read_bytes()
    with TemporaryDirectory(prefix="robot-dec26-") as d:
        root=Path(d)
        with patch.object(base,"STATE_PATH",root/"state.json"), \
             patch.object(base,"OUT_DIR",root),patch.object(base,"PENDING_PATH",root/"pending.json"), \
             patch.object(base,"ALERT_PATH",root/"alert.txt"),patch.object(base,"STATUS_PATH",root/"status.md"), \
             patch.object(base,"NOW",dt.datetime(2026,12,26,9,2,tzinfo=dt.timezone.utc)), \
             patch.object(base,"QUERIES",["dec26-actual-incident"]),patch.object(base,"query_news",return_value=[old]), \
             patch.object(base,"FORCE",False),patch("urllib.request.urlopen",side_effect=AssertionError("offline HTTP")):
            baseline={"seeded":True,"seen":[]}
            base.STATE_PATH.write_text(json.dumps(baseline))
            base.main()
            repair.enrich_rendered(base)
            base.reconcile_pending_with_rendered(baseline)
            pending=json.loads(base.PENDING_PATH.read_text())
            assert not pending["last_selected"]
            assert not base.ALERT_PATH.read_text().strip()
            assert repair.SDI_TESLA_NEGOTIATION_KEY not in pending["seen"]
            # Exercise the generic ESS renderer with no China evidence.
            fresh=dict(old,title="삼성SDI ESS 신규 고객 10GWh 공급계약 체결",
                       description="",link="https://example.com/new-contract",
                       source="보도",key="test_new_ess",group="ess_battery")
            base.PENDING_PATH.write_text(json.dumps({"last_selected":[fresh["key"]],"last_selected_events":[fresh]},ensure_ascii=False))
            (root/"robotis_physical_ai_watch_candidates.json").write_text(json.dumps({"events":[fresh]},ensure_ascii=False))
            base.ALERT_PATH.write_text('<b>알림</b>\n\n<b>1. '+fresh["title"]+'</b>\n<b>분류</b>  ESS\n<b>출처</b>  보도\n<b>확인</b>  보도 단계\n\n💡 <b>핵심</b>  중국 공급조절·가격 반등\n⚠️ <b>체크</b>  중국 공급조절\n<a href="'+fresh["link"]+'"><b>원문</b></a>\n\n──────────────────\n')
            repair.enrich_rendered(base)
            rendered=base.ALERT_PATH.read_text()
            assert "중국 공급조절" not in rendered and "원문 전문" in rendered
            assert "계약 단계" in rendered and fresh["link"] in rendered
            assert len(build_chunks(rendered,json.loads(base.PENDING_PATH.read_text())))==1
    assert base.STATE_PATH.read_bytes()==saved
    print("Dec-26 historical replay guard: 6 old aliases blocked, 7 material/independent updates eligible, live-pipeline fixture silence and scoped ESS rendering: PASS")

if __name__=="__main__":
    run()
    run_dec26_replay(entry.base)
