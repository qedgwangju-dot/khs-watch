"""Delivery journal for this watcher only. Never stores Telegram credentials or chat IDs."""
from __future__ import annotations
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT=pathlib.Path(__file__).resolve().parents[1]
JOURNAL=ROOT/"data/ai_safety_policy_watch_delivery_journal.json"
MANIFEST=ROOT/"out/ai_safety_policy_watch_delivery_manifest.json"
BLOCKING={"in_flight","uncertain","partial","confirmed"}
STATES=BLOCKING|{"rejected"}
def read_journal():
    if not JOURNAL.exists():
        return {"version":1,"batches":[]}
    data=json.loads(JOURNAL.read_text(encoding="utf-8"))
    if data.get("version")!=1 or not isinstance(data.get("batches"),list):
        raise ValueError("Unrecognized delivery journal; no send")
    for b in data["batches"]:
        if b.get("status") not in STATES or not isinstance(b.get("events"),list) or not b["events"]:
            raise ValueError("Invalid delivery journal; no send")
        if any(not isinstance(e,dict) or not e.get("key") for e in b["events"]):
            raise ValueError("Invalid delivery event key; no send")
    return data

def blocked_records(journal=None):
    if journal is None:
        journal=read_journal()
    return [e for b in journal["batches"] if b["status"] in BLOCKING for e in b["events"]]

def event_record(item, stage=None):
    return {"key":str(item.get("delivery_key") or ("stage:"+stage if stage else "fp:"+item["fingerprint"])),
            "title":str(item.get("title") or ""), "entity":str(item.get("entity") or ""),
            "category":str(item.get("category") or ""), "url":str(item.get("url") or "")}

def _tokens(s):
    return set(re.findall(r"[a-z0-9가-힣][a-z0-9가-힣+._-]{2,}",s.lower()))-{"the","and","for","with","from","that","this","new","says","said","ai","인공지능","관련","대한","통해","위한","사업","정부"}

def is_blocked(record, records):
    for old in records:
        if old["key"]==record["key"]:
            return True
        # Do not merge separate legal stages or different snapshot digests.
        if not (old["key"].startswith("fp:") and record["key"].startswith("fp:")):
            continue
        if (old.get("entity"),old.get("category"))!=(record.get("entity"),record.get("category")):
            continue
        a,b=_tokens(old.get("title","")),_tokens(record.get("title",""))
        if a and b and len(a&b)/len(a|b)>=0.45:
            return True
    return False

def write_manifest(records):
    MANIFEST.parent.mkdir(parents=True,exist_ok=True)
    # Exact-key dedup; each member of a rendered cluster remains covered.
    MANIFEST.write_text(json.dumps(list({r["key"]:r for r in records}.values()),ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def read_manifest():
    rows=json.loads(MANIFEST.read_text(encoding="utf-8"))
    if not isinstance(rows,list) or any(not isinstance(r,dict) or not r.get("key") for r in rows):
        raise ValueError("Missing/invalid delivery manifest")
    return rows

def append_manifest(record):
    write_manifest(read_manifest()+[record])

def persist_journal(journal):
    """Commit only this journal with a fresh main parent. Never force-push or reset other state."""
    rel=str(JOURNAL.relative_to(ROOT))
    before=JOURNAL.read_bytes() if JOURNAL.exists() else None
    body=(json.dumps(journal,ensure_ascii=False,indent=2,sort_keys=True)+"\n").encode()
    def git(*args, input=None, env=None):
        return subprocess.check_output(["git","-C",str(ROOT),*args],input=input,env=env,stderr=subprocess.PIPE,timeout=20)
    for attempt in range(3):
        git("fetch","origin","main")
        parent=git("rev-parse","FETCH_HEAD").decode().strip()
        try:
            actual=git("show",parent+":"+rel)
        except subprocess.CalledProcessError:
            # A genuinely absent initial journal is allowed; other errors fail closed.
            if git("ls-tree",parent,"--",rel).strip():
                raise
            actual=None
        if actual!=before:
            raise RuntimeError("Delivery journal changed concurrently; no send/replay")
        with tempfile.TemporaryDirectory() as tmp:
            env=dict(os.environ,GIT_INDEX_FILE=str(pathlib.Path(tmp)/"index"),
                     GIT_AUTHOR_NAME="ai-safety-policy-watch[bot]",GIT_AUTHOR_EMAIL="ai-safety-policy-watch[bot]@users.noreply.github.com",
                     GIT_COMMITTER_NAME="ai-safety-policy-watch[bot]",GIT_COMMITTER_EMAIL="ai-safety-policy-watch[bot]@users.noreply.github.com")
            git("read-tree",parent,env=env)
            blob=git("hash-object","-w","--stdin",input=body,env=env).decode().strip()
            git("update-index","--add","--cacheinfo","100644,"+blob+","+rel,env=env)
            newtree=git("write-tree",env=env).decode().strip()
            commit=git("commit-tree",newtree,"-p",parent,"-m","Update AI safety policy delivery journal",env=env).decode().strip()
            try:
                git("push","origin",commit+":refs/heads/main")
            except subprocess.CalledProcessError:
                if attempt==2:
                    raise RuntimeError("Delivery journal push failed; no automatic replay")
                time.sleep(1)
                continue
        JOURNAL.parent.mkdir(parents=True,exist_ok=True)
        JOURNAL.write_bytes(body)
        return
    raise RuntimeError("Delivery journal not persisted")

class DefiniteReject(RuntimeError):
    pass

class AmbiguousDelivery(RuntimeError):
    pass

def telegram_post(token,chat_id,chunk,opener=urllib.request.urlopen,sleep=time.sleep):
    data=urllib.parse.urlencode({"chat_id":chat_id,"text":chunk,"parse_mode":"HTML","disable_web_page_preview":"true"}).encode()
    req=urllib.request.Request("https://api.telegram.org/bot"+token+"/sendMessage",data=data,method="POST")
    result=None
    for attempt in range(1,4):
        try:
            with opener(req,timeout=30) as r:
                result=json.loads(r.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            if exc.code==429 and attempt<3:
                sleep(attempt*3)
                continue
            if 400<=exc.code<500 and exc.code not in (408,425):
                raise DefiniteReject("Telegram explicitly rejected HTTP "+str(exc.code)) from None
            raise AmbiguousDelivery("Telegram HTTP response uncertain") from None
        except (urllib.error.URLError,TimeoutError,OSError,ValueError):
            raise AmbiguousDelivery("Telegram delivery outcome uncertain") from None
    if not isinstance(result,dict):
        raise AmbiguousDelivery("Telegram malformed response")
    if result.get("ok") is not True:
        if result.get("ok") is False and isinstance(result.get("error_code"),int) and 400<=result["error_code"]<500 and result["error_code"] not in (408,425):
            raise DefiniteReject("Telegram explicitly rejected request")
        raise AmbiguousDelivery("Telegram success not established")
    response=result.get("result") or {}
    mid=response.get("message_id")
    actual=(response.get("chat") or {}).get("id")
    if mid is None or actual is None or str(actual)!=str(chat_id):
        raise AmbiguousDelivery("Telegram message_id/chat.id not verified")
    return {"message_id":mid,"chat_id_verified":True}

def deliver_batch(chunks,records,post,*,journal=None,persist=persist_journal,batch_id=None):
    # An event batch is held if any message might have been accepted. The
    # ordinary successful-event state is still advanced only by the old gate.
    if not chunks or not records:
        raise ValueError("Alert body without exact event manifest; no send")
    if journal is None:
        journal=read_journal()
    if any(is_blocked(r,blocked_records(journal)) for r in records):
        raise RuntimeError("Previously attempted event still held; no repeat")
    batch={"id":batch_id or os.environ.get("GITHUB_RUN_ID","local")+":"+os.environ.get("GITHUB_RUN_ATTEMPT","1"),
           "created_at":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"in_flight",
           "events":records,"expected_chunks":len(chunks),"confirmed_chunks":0}
    journal["batches"].append(batch)
    persist(journal)  # Must succeed before any external send.
    ids=[]
    try:
        for chunk in chunks:
            ids.append(post(chunk))
    except Exception as exc:
        batch["confirmed_chunks"]=len(ids)
        batch["status"]="partial" if ids else ("rejected" if isinstance(exc,DefiniteReject) else "uncertain")
        persist(journal)
        raise
    batch["confirmed_chunks"]=len(ids)
    batch["status"]="confirmed"
    # If this fails, the durable in-flight record still prevents replay.
    persist(journal)
    return ids

def selftest():
    import copy
    history=[]
    persist=lambda j: history.append(copy.deepcopy(j))
    a={"key":"stage:qsec_us:government_joint_20261202"}
    b={"key":"stage:qsec_au:asd_assessment_20261202"}
    journal={"version":1,"batches":[]}
    calls=[]
    def timeout(c):
        assert history[-1]["batches"][-1]["status"]=="in_flight"
        calls.append(c)
        raise AmbiguousDelivery("synthetic timeout")
    try:
        deliver_batch(["one"],[a],timeout,journal=journal,persist=persist,batch_id="test1")
    except AmbiguousDelivery:
        pass
    else:
        raise AssertionError("Timeout must not be successful")
    assert journal["batches"][-1]["status"]=="uncertain" and is_blocked(a,blocked_records(journal))
    try:
        deliver_batch(["one"],[a],timeout,journal=journal,persist=persist,batch_id="test2")
    except RuntimeError:
        pass
    assert calls==["one"] and not is_blocked(b,blocked_records(journal))
    assert len(deliver_batch(["new"],[b],lambda c:{"message_id":1,"chat_id_verified":True},journal=journal,persist=persist,batch_id="test3"))==1
    assert journal["batches"][-1]["status"]=="confirmed"
    c={"key":"stage:third"}
    def partial(chunk):
        if chunk=="first":
            return {"message_id":2,"chat_id_verified":True}
        raise DefiniteReject("synthetic rejection")
    try:
        deliver_batch(["first","second"],[c],partial,journal=journal,persist=persist)
    except DefiniteReject:
        pass
    assert journal["batches"][-1]["status"]=="partial" and is_blocked(c,blocked_records(journal))
    d={"key":"stage:fourth"}
    try:
        deliver_batch(["second"],[d],partial,journal=journal,persist=persist)
    except DefiniteReject:
        pass
    assert journal["batches"][-1]["status"]=="rejected" and not is_blocked(d,blocked_records(journal))
    def failed_persist(_):
        raise OSError("synthetic state push failure")
    n=len(calls)
    try:
        deliver_batch(["never"],[{"key":"stage:fifth"}],timeout,journal=journal,persist=failed_persist)
    except OSError:
        pass
    assert len(calls)==n
    assert "message_id" not in json.dumps(journal) and "chat_id" not in json.dumps(journal)
    print("ai_policy_delivery_journal_regression=PASS")

if __name__=="__main__":
    selftest()
