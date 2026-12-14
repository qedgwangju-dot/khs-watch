"""Dedicated fiscal-alert PNG delivery. One non-idempotent request, durable intent first."""
from __future__ import annotations
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo
from PIL import Image
from japan_fiscal_jgb_supply_alert import STATE,PENDING,PNG,MODEL,CAPTION,CONFIRMED,save,state_digest

LANE="japan_fiscal_jgb_supply"
KST=ZoneInfo("Asia/Seoul")

def read(path):
    value=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value,dict): raise RuntimeError("Invalid fiscal delivery state")
    return value

def validate_png(pending,model):
    digest=hashlib.sha256(PNG.read_bytes()).hexdigest()
    if digest!=pending.get("png_sha256") or digest!=model.get("sha256") or model.get("event_id")!=pending.get("event_id"):
        raise RuntimeError("Fiscal PNG/model/pending mismatch")
    layout=model.get("layout") or {}
    charts=model.get("charts") or []
    if (charts and layout.get("chart_count")!=len(charts)) or (not charts and not layout.get("flow_count")):
        raise RuntimeError("Fiscal report has no verified chart or flow")
    with Image.open(PNG) as im:
        if im.format!="PNG" or im.size!=(layout.get("width"),layout.get("height")) or im.width!=1080 or not 400<=im.height<=8000:
            raise RuntimeError("Fiscal PNG dimension/format mismatch")
        im.verify()
    return digest

def git(*args,check=True):
    return subprocess.run(["git",*args],check=check)

def sync_remote():
    git("fetch","origin","main")
    git("reset","--hard","FETCH_HEAD")
    return read(STATE)

def persist(state,message):
    save(STATE,state)
    git("add",str(STATE))
    if git("diff","--cached","--quiet",check=False).returncode==0:
        return True
    git("commit","-m",message)
    return git("push","origin","HEAD:main",check=False).returncode==0

def prepare_intent(state,pending,run_id,run_attempt,digest,now):
    event_id=pending["event_id"]
    intent={"status":"unconfirmed","event_id":event_id,"attempt_id":f"{run_id}:{run_attempt}:{event_id}",
            "png_sha256":digest,"prepared_at_kst":now.astimezone(KST).isoformat(timespec="seconds")}
    intents=state.get("delivery_intents") or {}
    if event_id in intents:
        # Only this exact invocation may reuse a persisted pre-send intent.
        old=intents[event_id]
        if all(old.get(k)==intent.get(k) for k in ("event_id","attempt_id","png_sha256")): return old,state
        raise RuntimeError("Prior fiscal delivery unconfirmed; no automatic repeat")
    if event_id in set(state.get("seen",[])):
        raise RuntimeError("Fiscal event already confirmed")
    if state_digest(state)!=pending.get("base_digest"):
        raise RuntimeError("Fiscal remote state changed; no delivery from stale scan")
    state=dict(state); state["delivery_intents"]={**intents,event_id:intent}
    return intent,state

def finalize_state(state,pending,intent,receipt):
    event_id=pending["event_id"]
    existing=(state.get("delivery_receipts") or {}).get(event_id)
    if existing==receipt and receipt.get("status")=="confirmed": return state
    if (state.get("delivery_intents") or {}).get(event_id)!=intent:
        raise RuntimeError("Fiscal intent mismatch; preserve remote state")
    if (receipt.get("status")!="confirmed" or receipt.get("lane")!=LANE or
        receipt.get("attempt_id")!=intent.get("attempt_id") or receipt.get("event_id")!=event_id or
        receipt.get("png_sha256")!=intent.get("png_sha256") or receipt.get("chat_verified") is not True or
        type(receipt.get("message_id")) is not int or receipt["message_id"]<=0 or
        not receipt.get("document_file_id")):
        raise RuntimeError("Fiscal confirmation invalid")
    prior=dict(state)
    intents=dict(prior.get("delivery_intents") or {}); intents.pop(event_id)
    base=dict(prior)
    if intents: base["delivery_intents"]=intents
    else:
        # Keep original empty map if it was already present in the scan baseline.
        base.pop("delivery_intents",None)
    if state_digest(base)!=pending["base_digest"]:
        alt=dict(base); alt["delivery_intents"]={}
        if state_digest(alt)!=pending["base_digest"]:
            raise RuntimeError("Fiscal baseline changed after send; receipt retained for reconciliation")
    next_state=dict(pending["next_state"])
    next_state["delivery_intents"]=intents
    next_state["delivery_receipts"]={**(state.get("delivery_receipts") or {}),event_id:receipt}
    next_state["last_delivery"]=receipt
    return next_state

def api(token,method,params):
    req=urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}",data=urllib.parse.urlencode(params).encode(),method="POST")
    try:
        with urllib.request.urlopen(req,timeout=25) as response:
            result=json.loads(response.read().decode())
    except Exception:
        raise RuntimeError(f"Telegram {method} preflight failed") from None
    if result.get("ok") is not True: raise RuntimeError(f"Telegram {method} preflight rejected")
    return result["result"]

def document_request(token,chat_id,caption,content):
    boundary="fiscal-"+hashlib.sha256(content).hexdigest()[:24]
    chunks=[]
    for name,value in {"chat_id":str(chat_id),"caption":caption,"parse_mode":"HTML","disable_content_type_detection":"true"}.items():
        chunks.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n').encode())
    chunks.append((f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="japan_fiscal_report.png"\r\nContent-Type: image/png\r\n\r\n').encode()+content+b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return urllib.request.Request(f"https://api.telegram.org/bot{token}/sendDocument",data=b"".join(chunks),
                                  headers={"Content-Type":f"multipart/form-data; boundary={boundary}"},method="POST")

def main():
    pending=read(PENDING); model=read(MODEL)
    digest=validate_png(pending,model)
    content=PNG.read_bytes(); caption=CAPTION.read_text(encoding="utf-8").strip()
    token=os.environ["TELEGRAM_BOT_TOKEN"].strip()
    configured=os.environ["TELEGRAM_CHAT_ID"].strip()
    expected=os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"].strip().lstrip("@")
    if not token or not configured or not expected: raise RuntimeError("Fiscal Telegram route missing")
    actual=str(api(token,"getMe",{}).get("username",""))
    if actual.lower()!=expected.lower(): raise RuntimeError("Fiscal bot identity mismatch")
    chat=api(token,"getChat",{"chat_id":configured})
    chat_id=chat.get("id")
    if type(chat_id) is not int or (re.fullmatch(r"-?\d+",configured) and str(chat_id)!=configured):
        raise RuntimeError("Fiscal chat ID mismatch")
    if configured.startswith("@") and str(chat.get("username","")).lower()!=configured[1:].lower():
        raise RuntimeError("Fiscal chat username mismatch")
    if not configured.startswith("@") and not re.fullmatch(r"-?\d+",configured):
        raise RuntimeError("Unsupported fiscal recipient format")
    git("config","user.name","github-actions[bot]")
    git("config","user.email","41898282+github-actions[bot]@users.noreply.github.com")
    intent=None
    for _ in range(3):
        state=sync_remote()
        intent,next_state=prepare_intent(state,pending,os.environ["GITHUB_RUN_ID"],os.environ["GITHUB_RUN_ATTEMPT"],digest,dt.datetime.now(KST))
        if persist(next_state,"Record fiscal PNG delivery intent before Telegram request"): break
    else: raise RuntimeError("Could not persist fiscal intent; Telegram not called")
    print("FISCAL_PNG_INTENT=stored")
    try:
        with urllib.request.urlopen(document_request(token,chat_id,caption,content),timeout=35) as response:
            result=json.loads(response.read().decode("utf-8"))
    except Exception:
        # A timeout, disconnect or uncertain rejection is not a confirmed
        # absence of delivery. Preserve durable intent; never blindly retry.
        raise RuntimeError("FISCAL_PNG_DELIVERY=unconfirmed; reconcile before retry") from None
    data=result.get("result") or {}
    doc=data.get("document") or {}
    if (result.get("ok") is not True or (data.get("chat") or {}).get("id")!=chat_id or
        type(data.get("message_id")) is not int or data["message_id"]<=0 or not doc.get("file_id") or
        doc.get("file_size")!=len(content)):
        raise RuntimeError("FISCAL_PNG_DELIVERY=unconfirmed; receipt incomplete")
    receipt={"status":"confirmed","lane":LANE,"event_id":intent["event_id"],"attempt_id":intent["attempt_id"],
             "png_sha256":digest,"bot_username":actual,"chat_verified":True,"message_id":data["message_id"],
             "document_file_id":doc["file_id"],"document_size":doc["file_size"],"confirmed_at_kst":dt.datetime.now(KST).isoformat(timespec="seconds")}
    save(CONFIRMED,receipt)
    print("FISCAL_PNG_DELIVERY=confirmed; recipient and document size verified")
    for _ in range(3):
        state=sync_remote()
        next_state=finalize_state(state,pending,intent,receipt)
        if persist(next_state,"Finalize confirmed fiscal PNG delivery"): break
    else: raise RuntimeError("Fiscal PNG sent; state push unconfirmed; no repeat")
    print("FISCAL_PNG_STATE=confirmed")

if __name__=="__main__": main()
