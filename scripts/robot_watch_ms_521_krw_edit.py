"""One verified in-place edit of the already delivered MS chart document 521.
No sendDocument, no new message, no replay of an uncertain edit.
"""
from __future__ import annotations
import base64, copy, hashlib, io, json, os, sys, urllib.request, uuid, zipfile
from pathlib import Path
import robot_watch_delivery as d
import robot_watch_ms_almanac_dec26 as ms
import robot_watch_ms_523_edit as proof
import robot_watch_visual_send as transport
ARTIFACT_ID=17888490093
ARTIFACT_SHA="f6ea1a685ab926c1a8863f016aa49f941b596fa41e61d3c620606bf0f13253ab"
OLD_SHA="741316a5307fe0e2998fe59519d082cbedabe3603254b57a0bc4797d186e0e69"
MSG=521
BATCH="ms_almanac_20261226_521_krw_primary_v1"
OUT=Path("out/robotis_visual")
CAPTION="로봇 시장·공급망 차트 보고서 | 상세 본문 별도"
def sha(raw):return hashlib.sha256(raw).hexdigest()
def source_proof(api,state,chat):
    _,pending,receipt=proof._check_original(api,state,chat)
    if receipt.get("message_thread_id") is not None:raise d.DeliveryError("Unexpected message thread")
    meta=api.json(f"/repos/{api.repository}/actions/artifacts/{ARTIFACT_ID}")
    if (meta.get("id")!=ARTIFACT_ID or meta.get("name")!="robotis-physical-ai-visual-51886649837"
        or (meta.get("workflow_run") or {}).get("id")!=proof.SOURCE_RUN_ID or meta.get("expired")
        or meta.get("digest")!="sha256:"+ARTIFACT_SHA):raise d.DeliveryError("Original chart archive identity differs")
    raw=api.download(ARTIFACT_ID)
    if len(raw)>4*1024*1024 or sha(raw)!=ARTIFACT_SHA:raise d.DeliveryError("Original chart archive hash differs")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        expected={"manifest.json","visual_receipts.json","robot_report_1_1.png","robot_report_1_2.png"}
        if set(z.namelist())!=expected or len(z.infolist())!=4 or sum(i.file_size for i in z.infolist())>4*1024*1024:raise d.DeliveryError("Unexpected original chart archive")
        manifest=json.loads(z.read("manifest.json")); rows=json.loads(z.read("visual_receipts.json"))
        if sha(z.read("robot_report_1_1.png"))!=OLD_SHA:raise d.DeliveryError("Original chart PNG hash differs")
    if (manifest.get("pending_sha256")!=d._pending_digest(pending) or manifest.get("text_sha256")!=proof.ORIGINAL_TEXT_SHA
        or len(manifest.get("chunks",[]))!=1 or len(rows)!=1 or rows[0].get("status")!="verified"
        or rows[0].get("event_keys")!=[ms.KEY] or rows[0].get("text_message_id")!=523):
        raise d.DeliveryError("Original chart/text delivery mapping differs")
    pages=rows[0].get("pages",[])
    matched=[x for x in pages if x.get("message_id")==MSG and x.get("name")=="robot_report_1_1.png"]
    if (len(matched)!=1 or matched[0].get("event_key")!=ms.KEY or matched[0].get("status")!="verified"
        or matched[0].get("recipient_verified")!="numeric_id_equal" or matched[0].get("sha256")!=OLD_SHA
        or matched[0].get("download_sha256")!=OLD_SHA):raise d.DeliveryError("Original chart receipt differs")
    return True
def record(api,route,new_sha,status):
    for _ in range(5):
        state,blob=d._load_remote_state(api)
        prior=(state.get("ms_almanac_media_edits") or {}).get(BATCH)
        identity={"message_id":MSG,"source_run_id":proof.SOURCE_RUN_ID,"source_artifact_id":ARTIFACT_ID,
            "old_sha256":OLD_SHA,"new_sha256":new_sha,"route_fingerprint":route}
        if prior and any(prior.get(k)!=v for k,v in identity.items()):raise d.DeliveryError("Prior chart edit identity differs")
        if status=="in_flight" and prior:raise d.DeliveryError("Prior chart edit exists; no replay")
        if status!="in_flight" and (not prior or prior.get("status")!="in_flight"):raise d.DeliveryError("Chart confirmation lacks durable intent")
        row=dict(prior or {},**identity,status=status)
        if status=="in_flight":row["attempted_at_utc"]=d._now()
        if status=="confirmed":row.update(verified_at_utc=d._now(),download_sha256=new_sha,recipient_verified=True)
        new=copy.deepcopy(state);new.setdefault("ms_almanac_media_edits",{})[BATCH]=row
        payload=base64.b64encode((json.dumps(new,ensure_ascii=False,indent=2)+"\n").encode()).decode()
        try:
            api.json(f"/repos/{api.repository}/contents/{d.STATE_PATH.as_posix()}","PUT",{"message":"Record scoped ROBOTIS 521 chart edit [skip ci]","content":payload,"sha":blob,"branch":"main"})
            return row
        except d.APIError as e:
            if e.status not in (409,422):raise
    raise d.DeliveryError("Chart edit state CAS failed")
def edit_document(token,chat,path):
    boundary="----RobotChartEdit"+uuid.uuid4().hex
    fields={"chat_id":chat,"message_id":str(MSG),"media":json.dumps({"type":"document","media":"attach://report","caption":CAPTION,"disable_content_type_detection":True},ensure_ascii=False)}
    pieces=[("--"+boundary+"\r\nContent-Disposition: form-data; name=\""+k+"\"\r\n\r\n"+v+"\r\n").encode() for k,v in fields.items()]
    pieces.extend([("--"+boundary+"\r\nContent-Disposition: form-data; name=\"report\"; filename=\""+path.name+"\"\r\nContent-Type: image/png\r\n\r\n").encode(),path.read_bytes(),("\r\n--"+boundary+"--\r\n").encode()])
    req=urllib.request.Request("https://api.telegram.org/bot"+token+"/editMessageMedia",data=b"".join(pieces),headers={"Content-Type":"multipart/form-data; boundary="+boundary})
    try:
        with urllib.request.build_opener(d._NoRedirect()).open(req,timeout=40) as reply:return json.loads(d._read_bounded(reply,d.MAX_API_BODY))
    except Exception:raise d.DeliveryError("Chart edit response unresolved") from None
def edit_once(api,token,chat,root=OUT,edit=None,download=None):
    d._require_first_run_attempt()
    if not token:raise d.DeliveryError("Missing bot credential")
    route=d.route_fingerprint(chat);state,_=d._load_remote_state(api)
    prior=(state.get("ms_almanac_media_edits") or {}).get(BATCH)
    root.mkdir(parents=True,exist_ok=True)
    path=root/"robot_ms_market_krw.png"
    meta=ms.market_png(path);new_sha=sha(path.read_bytes())
    if meta["charts"][0].get("unit")!="KRW trillion" or meta["charts"][0]["values"]!=[157.5772,602.2654,3445.332,11497.794,22474.782,32784.07] or new_sha==OLD_SHA:
        raise d.DeliveryError("KRW chart data guard failed")
    d._atomic_json(root/"ms_521_krw_manifest.json",meta)
    if prior:
        if (prior.get("status")=="confirmed" and prior.get("message_id")==MSG and prior.get("route_fingerprint")==route and prior.get("new_sha256")==new_sha and prior.get("download_sha256")==new_sha):
            return {"status":"confirmed","message_id":MSG,"already_confirmed":True,"sha256":new_sha}
        raise d.DeliveryError("Prior media edit unresolved; no automatic replay")
    source_proof(api,state,chat)
    account=d._telegram(token,"getMe")
    if not account.get("ok") or str((account.get("result") or {}).get("username") or "").casefold()!=d.EXPECTED_BOT.casefold():raise d.DeliveryError("Bot route mismatch")
    edit=edit or (lambda p:edit_document(token,chat,p))
    download=download or (lambda fid:transport.read_remote(token,fid))
    record(api,route,new_sha,"in_flight")
    try:
        response=edit(path);msg=response.get("result") or {}
        fid=(msg.get("document") or {}).get("file_id")
        if response.get("ok") is not True or msg.get("message_id")!=MSG or msg.get("message_thread_id") is not None or not isinstance(fid,str) or not fid or msg.get("caption")!=CAPTION:
            raise d.DeliveryError("Chart edit message proof differs")
        if d._recipient(msg,chat)!="numeric_id_equal" or sha(download(fid))!=new_sha:raise d.DeliveryError("Edited chart recipient or remote bytes differ")
    except Exception:
        try:record(api,route,new_sha,"ambiguous")
        except Exception:pass
        raise d.DeliveryError("Chart edit response unclear; no automatic retry") from None
    result=record(api,route,new_sha,"confirmed")
    d._atomic_json(root/"ms_521_krw_edit_receipt.json",result)
    return {"status":"confirmed","message_id":MSG,"sha256":new_sha,"recipient_verified":True,"download_verified":True,"new_messages":0}
def main():
    try:
        api=d.GitHubAPI(os.environ.get("GITHUB_REPOSITORY",""),os.environ.get("GH_TOKEN",""))
        result=edit_once(api,os.environ.get("TELEGRAM_BOT_TOKEN","").strip(),os.environ.get("TELEGRAM_CHAT_ID","").strip())
        print("ROBOTIS KRW chart edit "+json.dumps(result,ensure_ascii=False));return 0
    except Exception as exc:
        print("ROBOTIS KRW chart edit stopped: "+(str(exc) if isinstance(exc,d.DeliveryError) else type(exc).__name__),file=sys.stderr);return 1
if __name__=="__main__":raise SystemExit(main())
