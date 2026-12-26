"""No-network tests for exact chart-edit receipt, ambiguous reply and no replay."""
import tempfile
from pathlib import Path
from unittest.mock import patch,Mock
import robot_watch_ms_521_krw_edit as e
import robot_watch_delivery as d
def run():
    api=Mock()
    for good in (True,False):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);calls=[];checkpoint={}
            def record(api,route,sha,status):
                calls.append(status);checkpoint.update(message_id=e.MSG,route_fingerprint=route,new_sha256=sha,status=status)
                if status=="confirmed":checkpoint["download_sha256"]=sha
                return dict(checkpoint)
            def load(api):
                return ({"ms_almanac_media_edits":{e.BATCH:dict(checkpoint)} if checkpoint else {}}, "mock")
            def reply(path):
                return {"ok":True,"result":{"message_id":e.MSG,"chat":{"id":123},"caption":e.CAPTION,"document":{"file_id":"mock"}}}
            with patch.object(d,"_load_remote_state",side_effect=load),patch.object(e,"source_proof",return_value=True),patch.object(d,"_telegram",return_value={"ok":True,"result":{"username":d.EXPECTED_BOT}}),patch.object(e,"record",side_effect=record),patch.dict("os.environ",{"GITHUB_RUN_ATTEMPT":"1"}):
                if good:
                    result=e.edit_once(api,"mock","123",root,edit=reply,download=lambda _: (root/"robot_ms_market_krw.png").read_bytes())
                    assert result["message_id"]==521 and result["new_messages"]==0 and calls==["in_flight","confirmed"]
                    assert e.edit_once(api,"mock","123",root,edit=lambda _: (_ for _ in ()).throw(AssertionError("replayed")),download=lambda _:b"")["already_confirmed"]
                else:
                    try:e.edit_once(api,"mock","123",root,edit=reply,download=lambda _:b"wrong")
                    except d.DeliveryError:pass
                    else:raise AssertionError("Wrong remote PNG accepted")
                    assert calls==["in_flight","ambiguous"]
                    try:e.edit_once(api,"mock","123",root,edit=lambda _: (_ for _ in ()).throw(AssertionError("replayed")))
                    except d.DeliveryError:pass
                    else:raise AssertionError("Unresolved prior edit replayed")
    print("ROBOTIS KRW chart edit: verified existing-message-only path, exact remote bytes, ambiguous no replay PASS")
if __name__=="__main__":run()
