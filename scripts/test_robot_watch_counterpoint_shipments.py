"""Offline full-path regression for the new statistical lane; never send."""
import contextlib
import datetime as dt
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import physical_ai_watch_airan_guard as entry
import robot_watch_counterpoint_shipments as cp
from robot_watch_delivery import build_chunks

def run():
    base=entry.base
    saved=base.STATE_PATH.read_bytes()
    state=json.loads(saved); seen=set(state["seen"])
    now=dt.datetime(2026,12,8,8,tzinfo=dt.timezone.utc)
    row=cp.reviewed(now)[0]
    key=cp.event_key(cp.BASELINE)
    assert base.key(row)==key and base.score(row)==85
    assert base.topic_group(row["title"]+" "+row["description"])==cp.GROUP
    same=dict(title="AGIBOT Leads Q3 2026 Global Humanoid Shipments as UBTECH Climbs to Third, Counterpoint Says",source="Humanoids Daily",description="",link=cp.MEDIA,published="2026-12-07T09:00:00+09:00")
    assert cp.known_reprint(same) and base.key(same)==key and base.score(same)==0
    assert not cp.reviewed(dt.datetime(2026,12,15,tzinfo=dt.timezone.utc))
    assert cp.period("2026년 3분기 글로벌 휴머노이드 출하량")=="2026-Q3"
    assert cp.period("4Q26")=="2026-Q4"
    assert cp.period("H1 2027")=="2027-H1"
    new=dict(title="Global Humanoid Robot Shipments Top 25,000 Units in Q4 2026",source="Counterpoint Research",source_url=cp.CP,link="https://news.google.com/rss/articles/future",description="",published="2027-01-20T00:00:00+09:00")
    assert cp.report_period(new)=="2026-Q4"
    assert base.key(new)==cp.event_key("2026-Q4","discovery")
    assert base.key(new)!=key and base.score(new)>=11
    company=dict(title="AGIBOT 신규 수주 공급계약 1,000대",source="AGIBOT",description="")
    assert cp.report_period(company)=="" and base.key(company)!=key
    p=cp.PublicHTML();p.feed("<h1>Global Humanoid Robot Shipments in Q4 2026</h1><p>Published Jan 20, 2027</p><p>Global humanoid robot shipments exceeded 25,000 units. AGIBOT took 30% shipment share.</p>")
    result=cp.parse_body(cp.CP+"/en/insights/global-humanoid-robot-shipments-q4-2026",p,dt.datetime(2027,1,21,tzinfo=dt.timezone.utc))
    assert result["cp_total"]==25000 and "AGIBOT 30%" in result["description"]
    assert base.key(result)==cp.event_key("2026-Q4")
    bad=cp.PublicHTML();bad.feed("<h1>Global humanoid robot shipments Q4 2026</h1><p>Published Jan 20, 2027</p><p>Forecast 25,000 units.</p>")
    try:cp.parse_body(cp.CP+"/en/insights/humanoid-shipments-q4-2026",bad,dt.datetime(2027,1,21,tzinfo=dt.timezone.utc))
    except ValueError:pass
    else:raise AssertionError("Forecast wrongly accepted as actual")
    with TemporaryDirectory(prefix="robot-counterpoint-") as temp:
        root=Path(temp)
        with patch.object(base,"NOW",now),patch.object(base,"FORCE",False), \
             patch.object(base,"QUERIES",[cp.REVIEW]),patch.object(base,"query_news",return_value=[row,same]), \
             patch.object(base,"STATE_PATH",root/"state.json"),patch.object(base,"OUT_DIR",root), \
             patch.object(base,"PENDING_PATH",root/"pending.json"),patch.object(base,"ALERT_PATH",root/"alert.txt"), \
             patch.object(base,"STATUS_PATH",root/"status.md"), \
             patch.object(entry.qty.current,"_usdkrw",return_value=(1330.2,True)), \
             patch.object(entry.qty,"_official_prices",return_value=({},{})), \
             patch("urllib.request.urlopen",side_effect=AssertionError("offline test HTTP")):
            # Use isolated state; never remove keys from production.
            isolated=dict(state,seen=[x for x in state["seen"] if x!=key],seeded=True)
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
                    cp.enrich_rendered(base)
                    base.reconcile_pending_with_rendered(before)
                pending=json.loads(base.PENDING_PATH.read_text())
                text=base.ALERT_PATH.read_text()
                chunks=build_chunks(text,pending)
                if attempt==0:
                    assert pending["last_selected"]==[key], pending["last_selected"]
                    assert len(chunks)==1 and chunks[0]["event_keys"]==[key]
                    for token in ("16,000","38,000","28.8%","26.1%","19.8%","5.3%","5.0%","300대","1,000대","3,168대","33.6%","5,000대","2027년 상반기","4.7%"):
                        assert token in text,token
                else:assert not chunks and not text.strip()
                assert (seen-{key})<=set(pending["seen"])
                base.STATE_PATH.write_text(json.dumps(pending,ensure_ascii=False))
    assert base.STATE_PATH.read_bytes()==saved
    print("Counterpoint Q3 all key facts / future period / source grade / full-render / duplicate silence: PASS")
if __name__=="__main__":run()
