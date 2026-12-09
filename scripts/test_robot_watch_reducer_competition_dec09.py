"""No-send regression; tested dated reviewed reports, aliases and future signals."""
import contextlib
import datetime as dt
import io
import json
import html
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import physical_ai_watch_airan_guard as entry
import robot_watch_reducer_competition_dec09 as ex
from robot_watch_delivery import build_chunks
from robot_watch_readability import visible

def run():
    base=entry.base
    raw=base.STATE_PATH.read_bytes()
    state=json.loads(raw);seen=set(state["seen"])
    now=dt.datetime(2026,12,9,10,0,tzinfo=dt.timezone.utc)
    rows=ex.reviewed(now)
    assert len(rows)==2
    assert {base.key(x) for x in rows}=={ex.NEO_KEY,ex.SUPPLY_KEY}
    assert ex.reviewed(dt.datetime(2026,12,20,tzinfo=dt.timezone.utc))==[]
    def mk(t,source="한국경제",url="https://www.hankyung.com"):
        return dict(title=t,description=t+" "+source,source=source,source_url=url,link=url+"/article",published="2026-12-09T15:00:00+09:00")
    neo=mk("[단독] 기어 강자의 공격적 투자…네오오토, 국내 최대 로봇 감속기 양산라인 구축")
    supply=mk("삼성 휴머노이드 참전에…로봇 협력사 쟁탈전 가열")
    assert base.key(neo)==ex.NEO_KEY and base.score(neo)==0
    assert base.key(supply)==ex.SUPPLY_KEY and base.score(supply)==0
    # New stages never share the old reviewed report keys.
    for t in ("네오오토 휴머노이드 감속기 신규 공급계약 체결",
              "네오오토 휴머노이드 감속기 양산 개시",
              "에스비비테크 로봇 감속기 고객 승인",
              "리더드라이브 로봇 감속기 판가 10% 하락"):
        x=mk(t)
        assert ex.family(x)=="" and base.key(x) not in {ex.NEO_KEY,ex.SUPPLY_KEY}
    # The future discovery wrapper marks only actual scoped headline inputs.
    candidate=mk("네오오토 휴머노이드 감속기 신규 공급계약 체결")
    candidate=dict(candidate,description=candidate["description"]+" "+ex.MARKER,reducer_discovery=True)
    assert base.score(candidate)>=11 and base.topic_group(candidate["description"])==ex.GROUP
    # Reproduce the production renderer; no network, no actual send or writes
    # to the real state. Both reports, their facts and key/link mapping survive.
    with TemporaryDirectory(prefix="robot-reducer-") as temp:
        root=Path(temp)
        with patch.object(base,"NOW",now),patch.object(base,"FORCE",False), \
             patch.object(base,"QUERIES",[ex.REVIEW]),patch.object(base,"query_news",return_value=[neo,supply,*rows]), \
             patch.object(base,"STATE_PATH",root/"state.json"),patch.object(base,"OUT_DIR",root), \
             patch.object(base,"PENDING_PATH",root/"pending.json"),patch.object(base,"ALERT_PATH",root/"alert.txt"), \
             patch.object(base,"STATUS_PATH",root/"status.md"), \
             patch.object(entry.qty.current,"_usdkrw",return_value=(1330.2,True)), \
             patch.object(entry.qty,"_official_prices",return_value=({},{})), \
             patch("urllib.request.urlopen",side_effect=AssertionError("offline test HTTP")):
            base.STATE_PATH.write_text(json.dumps(dict(state,seeded=True,seen=[x for x in state["seen"] if x not in {ex.NEO_KEY,ex.SUPPLY_KEY}]),ensure_ascii=False))
            for i in range(2):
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
                    ex.enrich_rendered(base)
                    base.reconcile_pending_with_rendered(before)
                    entry._robot_readability.apply(base)
                pending=json.loads(base.PENDING_PATH.read_text());body=base.ALERT_PATH.read_text()
                chunks=build_chunks(body,pending)
                if i==0:
                    assert set(pending["last_selected"])=={ex.NEO_KEY,ex.SUPPLY_KEY},pending["last_selected"]
                    assert {k for c in chunks for k in c["event_keys"]}=={ex.NEO_KEY,ex.SUPPLY_KEY}
                    assert visible(html.escape(ex.NEO_DETAIL)) in visible(body)
                    assert visible(html.escape(ex.SUPPLY_DETAIL)) in visible(body)
                    for t in ("2028년 초","수백억원","4,000만개","400~500개","45%","-35.6%","24.6%","11.6%","32.7%","독점 공급","미공개"):
                        assert t in visible(body),t
                else:assert not chunks and not body.strip()
                assert (seen-{ex.NEO_KEY,ex.SUPPLY_KEY})<=set(pending["seen"])
                base.STATE_PATH.write_text(json.dumps(pending,ensure_ascii=False))
    assert base.STATE_PATH.read_bytes()==raw
    print("Reducer competition: 2 reviewed events, aliases, future upgrades, complete facts, readability, repeat silence: PASS")
if __name__=="__main__":run()
