"""No-send regression: both delivered examples, complete facts, links and limits."""
import contextlib
import datetime as dt
import hashlib
import html
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import physical_ai_watch_airan_guard as entry
import robot_watch_counterpoint_shipments as cp
import robot_watch_korea_airan_dec08 as kt
import robot_watch_readability as fmt
from robot_watch_delivery import build_chunks, _html_links, MAX_CHARS

def grouping(text,pending):
    return [tuple(c["event_keys"]) for c in build_chunks(text,pending)]

def run():
    base=entry.base
    original_state=base.STATE_PATH.read_bytes()
    state=json.loads(original_state)
    cpkey=cp.event_key(cp.BASELINE)
    ktkey=kt.KT_KEY
    # Reconstruct both already delivered examples from the actual production
    # source constants and complete renderer; isolate the test's seen set.
    now=dt.datetime(2026,12,8,10,30,tzinfo=dt.timezone.utc)
    cases=[(cp.reviewed(now)[0],cpkey,cp.FACTS,cp.RISK),
           (kt.reviewed(now)[0],ktkey,kt.DETAIL,kt.RISK)]
    with TemporaryDirectory(prefix="robot-readability-") as temp:
        root=Path(temp)
        for row,key,facts,risk in cases:
            with patch.object(base,"NOW",now),patch.object(base,"FORCE",False), \
                 patch.object(base,"QUERIES",["readability-fixture"]),patch.object(base,"query_news",return_value=[row]), \
                 patch.object(base,"STATE_PATH",root/"state.json"),patch.object(base,"OUT_DIR",root), \
                 patch.object(base,"PENDING_PATH",root/"pending.json"),patch.object(base,"ALERT_PATH",root/"alert.txt"), \
                 patch.object(base,"STATUS_PATH",root/"status.md"), \
                 patch.object(entry.qty.current,"_usdkrw",return_value=(1330.2,True)), \
                 patch.object(entry.qty,"_official_prices",return_value=({},{})), \
                 patch("urllib.request.urlopen",side_effect=AssertionError("offline test HTTP")):
                isolated=dict(state,seen=[x for x in state["seen"] if x!=key],seeded=True)
                base.STATE_PATH.write_text(json.dumps(isolated,ensure_ascii=False))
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
                    entry._korea_airan_dec08.enrich_rendered(base)
                    base.reconcile_pending_with_rendered(before)
                old=base.ALERT_PATH.read_text()
                pending_bytes=base.PENDING_PATH.read_bytes()
                pending=json.loads(pending_bytes)
                assert pending["last_selected"]==[key],pending["last_selected"]
                assert fmt.visible(html.escape(facts)) in fmt.visible(old)
                assert fmt.visible(html.escape(risk)) in fmt.visible(old)
                old_group=grouping(old,pending)
                fmt.apply(base)
                new=base.ALERT_PATH.read_text()
                prefix,rows=fmt.blocks(old,pending)
                ref=prefix+"".join(fmt.restore_title(b,e) for b,e in rows)
                assert fmt.visible(new)==fmt.visible(ref), "Alert content changed or missing"
                assert fmt.visible(html.escape(facts)) in fmt.visible(new)
                assert fmt.visible(html.escape(risk)) in fmt.visible(new)
                assert _html_links(new)==_html_links(old)
                assert grouping(new,pending)==old_group
                assert base.PENDING_PATH.read_bytes()==pending_bytes
                assert len(new.splitlines())>len(old.splitlines())+10
                assert all(len(c["text"])<=MAX_CHARS for c in build_chunks(new,pending))
                if key==cpkey:
                    for vendor in ("AGIBOT","Unitree","UBTECH","Booster Robotics","Galbot"):
                        assert re_line_vendor(new,vendor),vendor
                else:
                    assert "KT·엔비디아 3개 분야" in new.splitlines()[4] or "KT·엔비디아 3개 분야" in new
                    for marker in ("①","②","③"):
                        assert any(line.startswith(marker) for line in new.splitlines()),marker
                assert fmt.format_alert(new,pending)[0]==new, "Formatting is not idempotent"
                print("Readability fixture "+row["title"]+": "+str(len(old.splitlines()))+" -> "+str(len(new.splitlines()))+" lines; all visible facts and links retained")
    # A short alert is not padded, an empty alert is never made nonempty.
    assert fmt.format_alert("",{"last_selected":[],"last_selected_events":[]})==("","empty")
    key=hashlib.sha256(b"readability-boundary").hexdigest()
    link="https://example.com/verified"
    pending={"last_selected":[key],"last_selected_events":[{"key":key,"link":link}]}
    short='<b>1. 간단한 계약</b>\n💡 <b>핵심</b>  계약 체결 확인.\n<a href="'+link+'"><b>원문</b></a>'
    assert fmt.format_alert(short,pending)[0]==short
    # Build the boundary specimen with exactly one intact source link.
    header='<b>1. 길이 경계</b>\n💡 <b>핵심</b>  '
    tail='\n<a href="'+link+'"><b>원문</b></a>'
    body="■ 항목: 수량 1,234대. 계약 검증 50%. " * 180
    long=header+body[:MAX_CHARS-len(header)-len(tail)-2]+tail
    assert MAX_CHARS-3<=len(long)<=MAX_CHARS
    assert _html_links(long)==[link]
    new,mode=fmt.format_alert(long,pending)
    assert fmt.visible(new)==fmt.visible(long)
    assert _html_links(new)==_html_links(long)
    assert grouping(new,pending)==grouping(long,pending)
    assert all(len(c["text"])<=MAX_CHARS for c in build_chunks(new,pending))
    assert base.STATE_PATH.read_bytes()==original_state
    print("ROBOTIS readability: both full examples, complete content, unchanged links/chunks, idempotence, safe limits, no production writes: PASS")

def re_line_vendor(text,vendor):
    return any(line.startswith(vendor) for line in text.splitlines())

if __name__=="__main__":run()
