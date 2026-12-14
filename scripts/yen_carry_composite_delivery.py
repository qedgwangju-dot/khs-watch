#!/usr/bin/env python3
"""Composite-only delivery journal. No blind repeat after an ambiguous Telegram request.

The journal contains hashes and status only, never bot credentials, chat IDs,
message bodies or raw message IDs. It is committed before a send and after a
verified response using an isolated Git index and a fast-forward push.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import io
import json
import os
import pathlib
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from zoneinfo import ZoneInfo

OUT = pathlib.Path("out")
JOURNAL = "data/yen_carry_composite_delivery_state.json"
BASELINE = "data/yen_carry_composite_state.json"
BLOCK = OUT / "yen_carry_composite_delivery_blocked.txt"
CONFIRM = OUT / "yen_carry_composite_telegram_confirmed.json"
KST = ZoneInfo("Asia/Seoul")


def digest(value):
    if not isinstance(value, bytes):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(value).hexdigest()


def stamp():
    return dt.datetime.now(KST).isoformat(timespec="seconds")


def load(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def git(*args, env=None, data=None):
    p = subprocess.run(["git", *args], input=data, capture_output=True, env=env, timeout=35)
    if p.returncode:
        raise RuntimeError("Git journal operation failed: " + args[0])
    return p.stdout


def remote_json(ref, path):
    # Distinguish a truly absent first-use file from a failed fetch/read.
    entries = git("ls-tree", ref, "--", path).strip()
    if not entries:
        return {}
    return json.loads(git("show", f"{ref}:{path}"))


class GitJournal:
    def __init__(self, baseline):
        self.baseline = baseline

    def read(self):
        git("fetch", "--quiet", "--depth=1", "origin", "main")
        head = git("rev-parse", "FETCH_HEAD").decode().strip()
        state = remote_json(head, BASELINE)
        if state.get("updated_at_kst") != self.baseline:
            raise RuntimeError("local composite baseline is no longer current; no delivery attempted")
        return head, remote_json(head, JOURNAL)

    def save(self, before, after):
        after = copy.deepcopy(after)
        after["updated_at_kst"] = stamp()
        env = dict(os.environ, GIT_AUTHOR_NAME="github-actions[bot]",
                   GIT_AUTHOR_EMAIL="41898282+github-actions[bot]@users.noreply.github.com",
                   GIT_COMMITTER_NAME="github-actions[bot]",
                   GIT_COMMITTER_EMAIL="41898282+github-actions[bot]@users.noreply.github.com")
        for attempt in range(3):
            head, current = self.read()
            if current != before:
                raise RuntimeError("delivery journal changed concurrently; no repeat")
            with tempfile.TemporaryDirectory() as tmp:
                idxenv = dict(env, GIT_INDEX_FILE=str(pathlib.Path(tmp)/"index"))
                blob = git("hash-object", "-w", "--stdin", data=(json.dumps(after,ensure_ascii=False,indent=2)+"\n").encode()).decode().strip()
                git("read-tree", head, env=idxenv)
                git("update-index","--add","--cacheinfo",f"100644,{blob},{JOURNAL}",env=idxenv)
                tree = git("write-tree",env=idxenv).decode().strip()
                commit = git("commit-tree",tree,"-p",head,"-m","Record yen carry composite delivery checkpoint",env=idxenv).decode().strip()
                try:
                    git("push","--quiet","origin",f"{commit}:refs/heads/main")
                    return after
                except RuntimeError:
                    if attempt == 2:
                        raise
                    time.sleep(1 + attempt)
        raise RuntimeError("delivery journal persistence failed")


class Rejected(RuntimeError):
    def __init__(self, code, retry_after=0):
        super().__init__(f"Telegram explicitly rejected request ({code})")
        self.code=code
        self.retry_after=retry_after


def request(token, method, fields, file_bytes=None):
    url=f"https://api.telegram.org/bot{token}/{method}"
    if file_bytes is None:
        body=urllib.parse.urlencode(fields).encode()
        headers={"Content-Type":"application/x-www-form-urlencoded"}
    else:
        boundary=uuid.uuid4().hex
        pieces=[]
        for key,value in fields.items():
            pieces.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        pieces += [f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="yen_carry_composite_report.png"\r\nContent-Type: image/png\r\n\r\n'.encode(),file_bytes,b"\r\n",f"--{boundary}--\r\n".encode()]
        body=b"".join(pieces)
        headers={"Content-Type":f"multipart/form-data; boundary={boundary}"}
    try:
        with urllib.request.urlopen(urllib.request.Request(url,data=body,headers=headers,method="POST"),timeout=30) as response:
            value=json.loads(response.read())
    except urllib.error.HTTPError as exc:
        try:
            value=json.loads(exc.read())
        except Exception:
            raise RuntimeError("Telegram response unknown; no automatic repeat") from None
        if 400<=exc.code<500 and value.get("ok") is False and value.get("error_code")==exc.code:
            raise Rejected(exc.code,int((value.get("parameters") or {}).get("retry_after") or 0)) from None
        raise RuntimeError("Telegram response unknown; no automatic repeat") from None
    except Exception:
        # Never print a URL/exception containing a credential.
        raise RuntimeError("Telegram response unknown; no automatic repeat") from None
    if value.get("ok") is not True:
        code=value.get("error_code")
        if value.get("ok") is False and isinstance(code,int) and 400<=code<500:
            raise Rejected(code,int((value.get("parameters") or {}).get("retry_after") or 0))
        raise RuntimeError("Telegram response unknown; no automatic repeat")
    return value.get("result")


def resolve_chat(configured, chat):
    if not isinstance(chat,dict) or type(chat.get("id")) is not int:
        raise RuntimeError("Telegram getChat did not identify recipient")
    if configured.startswith("@"):
        if str(chat.get("username") or "").casefold()!=configured[1:].casefold():
            raise RuntimeError("Telegram recipient username mismatch")
    elif str(chat["id"])!=configured:
        raise RuntimeError("Telegram recipient ID mismatch")
    return chat["id"]


def verify_message(result, recipient, is_png=False, size=None):
    if not isinstance(result,dict) or type(result.get("message_id")) is not int or result["message_id"]<=0:
        raise RuntimeError("Telegram message ID missing; delivery unknown")
    if (result.get("chat") or {}).get("id") != recipient:
        raise RuntimeError("Telegram response chat ID mismatch; delivery unknown")
    if is_png:
        doc=result.get("document") or {}
        if not doc.get("file_id") or doc.get("file_name")!="yen_carry_composite_report.png":
            raise RuntimeError("Telegram PNG document not verified")
        if doc.get("file_size") is not None and doc["file_size"]!=size:
            raise RuntimeError("Telegram PNG file size mismatch")
    return result["message_id"]


def make_key(previous,pending,payload):
    return digest({"baseline":previous.get("updated_at_kst"),
                   "reasons":sorted(set(str(x) for x in payload.get("reasons",[]))),
                   "dates":pending.get("source_dates") or {},
                   "unwind":pending.get("unwind_level"),"rebuild":pending.get("rebuild_level")})


def complete(j):
    return bool(j.get("parts")) and all(x.get("status")=="confirmed" for x in j["parts"])


def prepare(prior,baseline,key,hashes):
    """Return a safe new/resumed journal or fail closed on unconfirmed delivery."""
    if prior and not complete(prior):
        statuses=[p.get("status") for p in prior.get("parts",[])]
        if "inflight" in statuses:
            raise RuntimeError("previous Telegram delivery unknown; manual receipt reconciliation required")
        if "confirmed" in statuses:
            if (prior.get("baseline"),prior.get("event_key"),[p["sha256"] for p in prior["parts"]])!=(baseline,key,hashes):
                raise RuntimeError("partially delivered report changed; no automatic repeat")
            return prior
        # No part was sent or all attempts were explicitly rejected. Safe to prepare again
        # only for the same event and baseline; do not discard a missing historical event.
        if (prior.get("baseline"),prior.get("event_key"))!=(baseline,key):
            raise RuntimeError("previous rejected report requires reconciliation")
    if complete(prior) and prior.get("baseline")==baseline:
        if prior.get("event_key")==key:
            return prior
        raise RuntimeError("confirmed prior report has unadvanced baseline; reconcile before another send")
    return {"version":1,"baseline":baseline,"event_key":key,
            "parts":[{"sha256":h,"status":"ready"} for h in hashes]}


def deliver(title, chunks):
    OUT.mkdir(exist_ok=True)
    BLOCK.write_text("Composite delivery not yet reconciled\n",encoding="utf-8")
    previous=load(BASELINE)
    baseline=previous.get("updated_at_kst")
    journal=GitJournal(baseline)
    _,prior=journal.read()
    alert=OUT/"yen_carry_composite_alert.md"
    if not alert.exists():
        if prior and not complete(prior):
            raise RuntimeError("unresolved composite delivery; baseline not advanced")
        BLOCK.unlink()
        return
    pending=load(OUT/"yen_carry_composite_pending_state.json")
    payload=load(OUT/"yen_carry_composite_alert.json")
    png=(OUT/"yen_carry_composite_report.png").read_bytes()
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png)<1024:
        raise RuntimeError("data PNG invalid; no partial send")
    chart=load(OUT/"yen_carry_composite_chart_data.json")
    if chart.get("checked_at")!=pending.get("updated_at_kst"):
        raise RuntimeError("PNG chart observation mismatch")
    from PIL import Image
    with Image.open(io.BytesIO(png)) as image:
        if image.format!="PNG" or image.width<1000 or image.height<1000:
            raise RuntimeError("PNG dimensions or type invalid")
        image.verify()
    if not chunks:
        raise RuntimeError("missing text message")
    key=make_key(previous,pending,payload)
    hashes=[digest({"kind":"text","html":c}) for c in chunks]+[digest(png)]
    current=prepare(prior,baseline,key,hashes)
    token=os.environ["TELEGRAM_BOT_TOKEN"].strip()
    configured=os.environ["TELEGRAM_CHAT_ID"].strip()
    expected=os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"].strip().lstrip("@")
    if not token or not configured or not expected:
        raise RuntimeError("dedicated Telegram route missing")
    identity=request(token,"getMe",{})
    if str((identity or {}).get("username") or "").casefold()!=expected.casefold():
        raise RuntimeError("Telegram bot mismatch")
    recipient=resolve_chat(configured,request(token,"getChat",{"chat_id":configured}))
    route_key=digest({"bot":expected.casefold(),"recipient":recipient})
    if current.get("route_key") and current["route_key"]!=route_key:
        raise RuntimeError("recipient changed during existing delivery; no repeat")
    if prior and any(p.get("status")=="confirmed" for p in prior.get("parts",[])) and prior.get("baseline")==baseline and prior.get("route_key")!=route_key:
        raise RuntimeError("previous receipt route cannot be verified")
    current=copy.deepcopy(current)
    current["route_key"]=route_key
    # A durable fully confirmed event must not be resent just because final state commit failed.
    if complete(current):
        CONFIRM.write_text(json.dumps({"status":"confirmed","lane":"yen_carry_composite",
            "event_key":key,"reused_receipt":True,"chat_id_verified":True,"png_confirmed":True,
            "receipt_hashes":[p["receipt_sha256"] for p in current["parts"]]},indent=2)+"\n",encoding="utf-8")
        BLOCK.unlink()
        print("yen_carry_composite_delivery=previous_verified_receipt_reused")
        return
    if current!=prior:
        current=journal.save(prior,current)
    ids=[]
    for i,h in enumerate(hashes):
        if current["parts"][i]["status"]=="confirmed":
            continue
        is_png=i==len(chunks)
        for attempt in range(2):
            next_state=copy.deepcopy(current)
            next_state["parts"][i]["status"]="inflight"
            current=journal.save(current,next_state)
            try:
                if is_png:
                    result=request(token,"sendDocument",{"chat_id":recipient,"caption":title[:200]+" · 실측 차트 PNG","disable_notification":"true"},png)
                else:
                    result=request(token,"sendMessage",{"chat_id":recipient,"text":chunks[i],"parse_mode":"HTML","disable_web_page_preview":"true"})
            except Rejected as exc:
                next_state=copy.deepcopy(current)
                next_state["parts"][i]["status"]="rejected"
                next_state["parts"][i]["error_code"]=exc.code
                current=journal.save(current,next_state)
                if attempt==0 and exc.code==429 and 0<exc.retry_after<=20:
                    time.sleep(exc.retry_after)
                    continue
                raise
            mid=verify_message(result,recipient,is_png,len(png) if is_png else None)
            next_state=copy.deepcopy(current)
            next_state["parts"][i].update(status="confirmed",receipt_sha256=digest({"chat":recipient,"message":mid,"payload":h}))
            current=journal.save(current,next_state)
            ids.append(mid)
            break
    if not complete(current):
        raise RuntimeError("incomplete composite delivery")
    CONFIRM.write_text(json.dumps({"status":"confirmed","lane":"yen_carry_composite",
        "event_key":key,"bot_username":expected,"message_ids":ids,"chat_id_verified":True,
        "png_confirmed":True,"receipt_hashes":[p["receipt_sha256"] for p in current["parts"]],
        "confirmed_at_kst":stamp()},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    BLOCK.unlink()
    print(f"telegram_delivery_confirmed=true lane=yen_carry_composite chat_id_verified=true png_confirmed=true parts={len(hashes)}")
