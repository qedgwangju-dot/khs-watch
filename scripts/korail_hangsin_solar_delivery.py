"""Dedicated receipt journal for the Hangsin solar watcher; no shared code changes."""
from __future__ import annotations
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

import requests

JOURNAL = "data/korail_hangsin_solar_delivery_receipts.json"
PENDING = Path("out/korail_hangsin_solar_pending.json")
RECEIPT = Path("out/korail_hangsin_solar_telegram_confirmed.json")

def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()

def git(*args, cwd=None) -> str:
    return subprocess.check_output(["git",*args],cwd=cwd,text=True,stderr=subprocess.STDOUT).strip()

class Journal:
    def __init__(self):
        self.temp=tempfile.TemporaryDirectory(prefix="hangsin-receipts-")
        self.path=Path(self.temp.name)/"checkout"
        git("fetch","origin","main")
        git("worktree","add","--detach",str(self.path),"origin/main")
    def read(self):
        git("fetch","origin","main",cwd=self.path)
        git("reset","--hard","origin/main",cwd=self.path)
        p=self.path/JOURNAL
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    def write(self,key,entry):
        for i in range(3):
            doc=self.read()
            old=doc.get(key)
            if old and old["fingerprint"]!=entry["fingerprint"]:
                raise RuntimeError("receipt identity changed")
            doc[key]=entry
            p=self.path/JOURNAL
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(json.dumps(doc,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
            git("add",JOURNAL,cwd=self.path)
            if not git("status","--porcelain",cwd=self.path):
                return
            git("-c","user.name=korail-hangsin-solar-watch[bot]","-c",
                "user.email=korail-hangsin-solar-watch[bot]@users.noreply.github.com",
                "commit","-m","Checkpoint Hangsin solar delivery [skip ci]",cwd=self.path)
            try:
                git("push","origin","HEAD:main",cwd=self.path)
                return
            except subprocess.CalledProcessError:
                time.sleep(i+1)
        raise RuntimeError("receipt journal persistence failed")
    def close(self):
        git("worktree","remove","--force",str(self.path))
        self.temp.cleanup()

def chunks(report):
    out=[]
    cur=[]
    for line in report.strip().splitlines():
        if len(line)>3400:
            raise ValueError("report line too long")
        if cur and len("\n".join(cur+[line]))>3400:
            out.append("\n".join(cur));cur=[]
        cur.append(line)
    if cur:out.append("\n".join(cur))
    for part in out:
        for tag in ("a","b","i"):
            if len(re.findall(fr"<{tag}(?:\s[^>]*)?>",part))!=part.count(f"</{tag}>"):
                raise ValueError("unbalanced HTML")
    if not out:raise ValueError("empty report")
    return out

def verify_destination(session,token,chat,expected):
    r=session.get(f"https://api.telegram.org/bot{token}/getMe",timeout=25)
    r.raise_for_status()
    me=r.json()
    if not me.get("ok") or str((me.get("result") or {}).get("username","")).lower()!=expected.lower().lstrip("@"):
        raise RuntimeError("wrong bot")
    r=session.post(f"https://api.telegram.org/bot{token}/getChat",json={"chat_id":chat},timeout=25)
    r.raise_for_status()
    obj=r.json()
    data=obj.get("result") or {}
    cid=data.get("id")
    if not obj.get("ok") or type(cid)!=int:
        raise RuntimeError("receiver unresolved")
    if chat.lstrip("-").isdigit():
        if str(cid)!=chat:raise RuntimeError("wrong chat")
    elif chat.startswith("@"):
        if str(data.get("username","")).lower()!=chat[1:].lower():raise RuntimeError("wrong username")
    else:
        raise RuntimeError("invalid destination")
    return cid

def deliver(journal,session,token,chat,cid,event_types,report):
    parts=chunks(report)
    events=sorted(set(event_types))
    key=sha(json.dumps(events).encode())
    fingerprint=sha(json.dumps(parts,ensure_ascii=False).encode())
    doc=journal.read()
    old=doc.get(key)
    if old and old.get("complete") and all(p.get("status")=="confirmed" for p in old["parts"]):
        return [p["message_id"] for p in old["parts"]]
    # A changed bundle or overlapping ambiguous event cannot be resent safely.
    if any(k!=key and set(row.get("event_types",[]))&set(events) for k,row in doc.items()):
        raise RuntimeError("overlapping prior delivery requires reconciliation")
    if old and old["fingerprint"]!=fingerprint:
        raise RuntimeError("report changed after delivery attempt; hold")
    entry=old or {"fingerprint":fingerprint,"event_types":events,"complete":False,
                  "parts":[{"status":"ready","attempts":0} for _ in parts]}
    for i,part in enumerate(parts):
        row=entry["parts"][i]
        if row["status"]=="confirmed":continue
        if row["status"] in ("sending","uncertain"):
            raise RuntimeError("previous receipt ambiguous; no blind retry")
        if row.get("attempts",0)>=3:
            raise RuntimeError("explicit rejection retry limit")
        row.update(status="sending",attempts=row.get("attempts",0)+1)
        journal.write(key,entry)
        try:
            r=session.post(f"https://api.telegram.org/bot{token}/sendMessage",
                           json={"chat_id":chat,"text":part,"parse_mode":"HTML","disable_web_page_preview":True},timeout=35)
            ack=r.json()
            result=ack.get("result") or {}
            mid=result.get("message_id")
            if r.ok and ack.get("ok") and type(mid)==int and mid>0 and (result.get("chat") or {}).get("id")==cid:
                row.update(status="confirmed",message_id=mid,receiver_verified=True)
            elif 400<=r.status_code<500 and ack.get("ok") is False:
                row["status"]="rejected"
            else:
                row["status"]="uncertain"
        except Exception:
            row["status"]="uncertain"
        journal.write(key,entry)
        if row["status"]!="confirmed":
            raise RuntimeError("send not confirmed: "+row["status"])
    entry["complete"]=True
    journal.write(key,entry)
    return [p["message_id"] for p in entry["parts"]]

def main():
    token=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
    chat=os.environ.get("TELEGRAM_CHAT_ID","").strip() or os.environ.get("FALLBACK_TELEGRAM_CHAT_ID","").strip()
    expected=os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"]
    if not token or not chat:raise RuntimeError("existing Telegram configuration missing")
    report=Path(os.environ["REPORT_PATH"]).read_text(encoding="utf-8")
    pending=json.loads(PENDING.read_text(encoding="utf-8"))
    events=pending.get("last_event_types",[])
    if not events:raise RuntimeError("no verified event")
    session=requests.Session()
    try:
        cid=verify_destination(session,token,chat,expected)
    except Exception:
        raise RuntimeError("Telegram recipient verification failed") from None
    journal=Journal()
    try:
        ids=deliver(journal,session,token,chat,cid,events,report)
    finally:
        journal.close()
    RECEIPT.write_text(json.dumps({"status":"confirmed","receiver_verified":True,"event_types":events,
                                   "message_ids":ids},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as out:
        out.write("delivered=true\n")
    print("rail_solar_delivery_confirmed=true receiver_verified=true message_count="+str(len(ids)))

if __name__=="__main__":
    main()
