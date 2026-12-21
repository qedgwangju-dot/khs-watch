"""No-send regression for Korea AI-RAN aliases, distinct KT R&D and future upgrades."""
import contextlib
import datetime as dt
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import physical_ai_watch_airan_guard as entry
import robot_watch_korea_airan_dec08 as ex
from robot_watch_delivery import build_chunks

def run():
    base=entry.base
    original=base.STATE_PATH.read_bytes()
    state=json.loads(original); seen=set(state["seen"])
    assert ex.HISTORY<=seen, "Confirmed historical MOU keys missing"
    old=[dict(x,description=ex.title(x)+" "+x["source"]) for x in ex.RECORDS]
    assert all(ex.family(x)=="mou" and base.key(x)==ex.MOU_KEY for x in old)
    now=dt.datetime(2026,12,8,10,15,tzinfo=dt.timezone.utc)
    row=ex.reviewed(now)[0]
    assert base.key(row)==ex.KT_KEY and base.score(row)==87 and ex.KT_KEY not in ex.HISTORY
    def mk(t,s="연합뉴스",url="https://www.yna.co.kr",day="2026-12-08T13:33:00+09:00"):
        return dict(title=t,description=t+" "+s,source=s,link=url+"/article",source_url=url,published=day)
    mou=mk("정부·엔비디아, 연세대에 지능형 기지국 연구거점 조성")
    kt=mk("KT·엔비디아, '피지컬 AI 시대' 통신망 바꾼다…AI 6G 맞손")
    assert base.key(mou)==ex.MOU_KEY and base.key(kt)==ex.KT_KEY
    for text in ("KT·엔비디아 AI-RAN 공급계약 체결",
                 "과기정통부·엔비디아 연세대 AI-RAN 연구장비 반입 완료",
                 "KT·엔비디아 6G 국사 GPU 실증 성공",
                 "RFHIC 6G AI-RAN 신규 공급계약",
                 "정부·엔비디아 AI-RAN 500개 목표 상향"):
        x=mk(text)
        assert not ex.family(x) and base.key(x) not in {ex.KT_KEY,ex.MOU_KEY},text
    assert base.key(mk("KT·엔비디아 AI-RAN 공급계약 체결"))!=base.key(mk("KT·엔비디아 AI-RAN 신규 고객 공급계약"))
    changed=dict(kt,description="추가 수주 100억원")
    assert not ex.family(changed)
    assert ex.reviewed(dt.datetime(2026,12,15,tzinfo=dt.timezone.utc))==[]
    for old_title in (
        "과기정통부, 엔비디아와 지능형 기지국 생태계 협력 양해각서 체결",
        "연세대, NVIDIA 및 국내 6대 기관과 ‘AI-RAN’ 공동연구 협약 체결",
        "KT도 엔비디아와 맞손…'6G 핵심 기술 개발 나선다'",
    ):
        item=mk(old_title,s="뉴스통",url="https://news.example.com",day="2026-12-21T12:39:34+09:00")
        assert base.score(item)<11,old_title
    for new_title in (
        "KT·엔비디아 AI-RAN 공급계약 체결",
        "과기정통부·엔비디아 연세대 AI-RAN 연구장비 반입 완료",
        "KT·엔비디아 6G 국사 GPU 실증 성공",
        "RFHIC 6G AI-RAN 신규 공급계약",
    ):
        item=mk(new_title,day="2026-12-21T12:39:34+09:00")
        assert base.score(item)>=55,new_title
    # Test actual renderer and final filters without a production state mutation.
    with TemporaryDirectory(prefix="robot-korea-airan-") as temp:
        root=Path(temp)
        with patch.object(base,"NOW",now),patch.object(base,"FORCE",False), \
             patch.object(base,"QUERIES",[ex.REVIEW]),patch.object(base,"query_news",return_value=[*old,mou,kt,row]), \
             patch.object(base,"STATE_PATH",root/"state.json"),patch.object(base,"OUT_DIR",root), \
             patch.object(base,"PENDING_PATH",root/"pending.json"),patch.object(base,"ALERT_PATH",root/"alert.txt"), \
             patch.object(base,"STATUS_PATH",root/"status.md"), \
             patch.object(entry.qty.current,"_usdkrw",return_value=(1330.2,True)), \
             patch.object(entry.qty,"_official_prices",return_value=({},{})), \
             patch("urllib.request.urlopen",side_effect=AssertionError("offline test HTTP")):
            isolated=dict(state,seen=[x for x in state["seen"] if x!=ex.KT_KEY],seeded=True)
            base.STATE_PATH.write_text(json.dumps(isolated,ensure_ascii=False))
            for attempt in range(2):
                before=base.load_state()
                with contextlib.redirect_stdout(io.StringIO()):
                    base.main()
                    entry.qty.current.opt.current.fig.legacy.repair_pending_seen(before)
                    entry.qty.current.opt._finalize_alert_text()
                    entry.qty.current._append_value_estimate()
                    entry.qty.enrich_quantity_values()
                    entry._finalize_airan_criteria()
                    entry._dec05_integrity.enrich_rendered(base)
                    entry._counterpoint_shipments.enrich_rendered(base)
                    ex.enrich_rendered(base)
                    base.reconcile_pending_with_rendered(before)
                pending=json.loads(base.PENDING_PATH.read_text())
                text=base.ALERT_PATH.read_text()
                chunks=build_chunks(text,pending)
                if attempt==0:
                    assert pending["last_selected"]==[ex.KT_KEY],pending["last_selected"]
                    assert len(chunks)==1 and chunks[0]["event_keys"]==[ex.KT_KEY]
                    for token in ("500개 이상","2025년 12월 18일","2027년","Jetson Orin NX","CUDA-X","Aerial","HD현대삼호","RFHIC","케이엠더블유","현물","공급계약 미확인","5G","발언 전문은 미확인"):
                        assert token in text,token
                else:assert not chunks and not text.strip()
                assert (seen-{ex.KT_KEY})<=set(pending["seen"])
                base.STATE_PATH.write_text(json.dumps(pending,ensure_ascii=False))
    assert base.STATE_PATH.read_bytes()==original
    print("Korea AI-RAN: 459 aliases, separate KT milestone, upgrades, full-render, repeat silence: PASS")
if __name__=="__main__":run()
