#!/usr/bin/env python3
"""Europe-only durable text delivery guard, independent of shared state code.
Persist an intent before Telegram POST; a timeout is unknown, not an ACK.
A confirmed delivery can be recovered after state-commit failure without
retransmitting. Do not store private chat IDs, bot credentials or message IDs
in the public journal.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request

from scripts import europe_sovereign_yield_watch as base
from scripts.europe_sovereign_yield_telegram_html import render_chunks, verified_telegram_message_id

JOURNAL = "data/europe_sovereign_yield_delivery_journal.json"
LANE = "europe_sovereign_yields"
UNRESOLVED = {"in_flight", "unknown", "partial_confirmed"}


def utc_stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def event_identity(detail, baseline):
    keys = []
    for event in detail.get("events") or []:
        if event.get("key"):
            keys.append("market:"+str(event.get("type",""))+":"+str(event["key"]))
    for event in detail.get("related_events") or []:
        if event.get("key"):
            keys.append("credit:"+str(event["key"]))
    if detail.get("kind") == "source_health":
        keys.append("source_health")
    keys = sorted(set(keys))
    if not keys:
        raise ValueError("Missing stable Europe alert event identity")
    raw = json.dumps([baseline,keys],ensure_ascii=False,separators=(",",":"))
    return hashlib.sha256(raw.encode()).hexdigest(),keys


def decide(entries, ident, keys, baseline, destination):
    row=entries.get(ident)
    if row and row.get("destination") != destination:
        return "blocked"
    # A confirmed batch on the same uncommitted baseline must not be repeated.
    if row and row.get("status") == "confirmed" and row.get("confirmed_chunks",0) == row.get("chunk_count") and row.get("chunk_count",0)>0:
        return "recover"
    for other_id, other in entries.items():
        overlap = set(keys).intersection(other.get("events") or [])
        if not overlap:
            continue
        if other.get("status") in UNRESOLVED:
            return "blocked"
        if other_id != ident and other.get("status") == "confirmed" and other.get("baseline") == baseline:
            return "blocked"
    return "send"


class Store:
    def __init__(self, repo, token):
        if not repo or not token:
            raise ValueError("Journal authorization unavailable")
        self.url = "https://api.github.com/repos/"+repo+"/contents/"+JOURNAL
        self.token=token

    def request(self,url,payload=None):
        req=urllib.request.Request(url,data=None if payload is None else json.dumps(payload).encode(),
              method="GET" if payload is None else "PUT",
              headers={"Authorization":"Bearer "+self.token,"Accept":"application/vnd.github+json",
                       "Content-Type":"application/json","X-GitHub-Api-Version":"2022-11-28",
                       "User-Agent":"europe-yield-delivery-journal"})
        with urllib.request.urlopen(req,timeout=20) as r:
            return json.loads(r.read())

    def read(self):
        data=self.request(self.url+"?ref=main")
        obj=json.loads(base64.b64decode(data["content"]))
        if obj.get("schema")!=1 or not isinstance(obj.get("entries"),dict):
            raise ValueError("Invalid Europe delivery journal")
        return obj,data["sha"]

    def put(self, obj, sha):
        raw=(json.dumps(obj,ensure_ascii=False,indent=2)+"\n").encode()
        self.request(self.url,{"branch":"main","sha":sha,
                     "message":"Update Europe yield delivery journal (no private identifiers)",
                     "content":base64.b64encode(raw).decode()})

    def update(self, ident, entry):
        for attempt in range(5):
            obj,sha=self.read()
            obj["entries"][ident]=dict(entry,updated_at=utc_stamp())
            # Never prune unresolved or partial deliveries.
            done=sorted((k for k,v in obj["entries"].items() if v.get("status") in ("confirmed","rejected")),
                        key=lambda k:obj["entries"][k].get("updated_at",""))
            for k in done[:-160]:
                if k!=ident:
                    obj["entries"].pop(k,None)
            try:
                self.put(obj,sha)
                return
            except urllib.error.HTTPError as exc:
                if exc.code not in (409,422) or attempt==4:
                    raise
                time.sleep(1+attempt)


def telegram(token, method, fields=None):
    url="https://api.telegram.org/bot"+token+"/"+method
    req=urllib.request.Request(url,data=None if fields is None else urllib.parse.urlencode(fields).encode(),
                                method="GET" if fields is None else "POST")
    with urllib.request.urlopen(req,timeout=25) as r:
        return json.loads(r.read())


def explicit_rejection(exc):
    # Only an actual Bot API negative response is a known non-delivery.
    if not isinstance(exc,urllib.error.HTTPError) or exc.code not in (400,401,403,429):
        return False
    try:
        body=json.loads(exc.read())
        return body.get("ok") is False and type(body.get("error_code")) is int
    except Exception:
        return False


def main():
    token=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
    chat=os.environ.get("TELEGRAM_CHAT_ID","").strip()
    expected=os.environ.get("EXPECTED_TELEGRAM_BOT_USERNAME","").strip().lstrip("@")
    if not token or not chat or not expected:
        raise ValueError("Missing existing Telegram configuration")
    store=Store(os.environ.get("GITHUB_REPOSITORY",""),os.environ.get("GH_TOKEN",""))
    body=base.ALERT.read_text(encoding="utf-8").strip()
    chunks=render_chunks(body)
    detail=base.load_json(base.DETAIL,{})
    baseline=base.load_json(base.STATE,{}).get("last_checked_kst","initial")
    ident,keys=event_identity(detail,baseline)
    destination=hmac.new(token.encode(),(expected.lower()+":"+chat).encode(),hashlib.sha256).hexdigest()
    obj,_=store.read()
    choice=decide(obj["entries"],ident,keys,baseline,destination)
    # Verify bot identity before any POST; no token, response or raw IDs in stdout.
    me=telegram(token,"getMe")
    actual=str((me.get("result") or {}).get("username") or "")
    if me.get("ok") is not True or actual.lower()!=expected.lower():
        raise ValueError("Wrong Telegram bot configured")
    preview=base.OUT/"europe_sovereign_yield_telegram_preview.json"
    result_path=base.OUT/"europe_sovereign_yield_text_delivery_status.json"
    save(preview,{"parse_mode":"HTML","chunks":chunks})
    if choice=="blocked":
        save(result_path,{"status":"unconfirmed_reconciliation_required","journal_event_id":ident})
        print("europe_text_delivery=unconfirmed_reconciliation_required")
        return 1
    if choice=="recover":
        old=obj["entries"][ident]
        receipt={"status":"confirmed","lane":LANE,"bot_username":actual,
                 "chat_id_verified":True,"recovered_from_journal":True,
                 "journal_event_id":ident,"confirmed_chunks":old["confirmed_chunks"],
                 "confirmed_at_kst":dt.datetime.now(base.KST).isoformat(timespec="seconds")}
        save(base.CONFIRMED,receipt)
        save(result_path,{"status":"confirmed_recovered_without_resend","journal_event_id":ident})
        print("europe_text_delivery=confirmed_recovered_without_resend")
        return 0
    entry={"baseline":baseline,"events":keys,"destination":destination,
           "status":"in_flight","confirmed_chunks":0,"chunk_count":len(chunks),
           "payload_sha":hashlib.sha256(body.encode()).hexdigest(),"run_id":os.environ.get("GITHUB_RUN_ID","")}
    # Durable intent BEFORE POST. If this fails, send nothing.
    store.update(ident,entry)
    ids=[]
    for idx,chunk in enumerate(chunks,start=1):
        if idx>1:
            chunk=f"유럽 국채금리 경보 (계속 {idx})\n\n{chunk}"
        try:
            reply=telegram(token,"sendMessage",{"chat_id":chat,"text":chunk,"parse_mode":"HTML","disable_web_page_preview":"true"})
            mid=verified_telegram_message_id(reply,chat)
            ids.append(mid)
        except Exception as exc:
            rejected=explicit_rejection(exc)
            entry["status"]=("rejected" if rejected and not ids else "partial_confirmed" if rejected else "unknown")
            entry["confirmed_chunks"]=len(ids)
            try:
                store.update(ident,entry)
            finally:
                save(result_path,{"status":entry["status"],"journal_event_id":ident,
                                  "confirmed_chunks":len(ids),"chunk_count":len(chunks)})
            print("europe_text_delivery="+entry["status"])
            return 1
        entry["confirmed_chunks"]=len(ids)
        # Keep in_flight until every chunk has a verified response. A failure
        # to write here leaves a durable unresolved intent, not a false success.
        store.update(ident,entry)
    entry["status"]="confirmed"
    store.update(ident,entry)
    receipt={"status":"confirmed","lane":LANE,"bot_username":actual,
             "chat_id_verified":True,"message_ids":ids,"journal_event_id":ident,
             "confirmed_at_kst":dt.datetime.now(base.KST).isoformat(timespec="seconds")}
    save(base.CONFIRMED,receipt)
    save(result_path,{"status":"confirmed","journal_event_id":ident,"confirmed_chunks":len(ids)})
    print("telegram_delivery_confirmed=true lane=europe_sovereign_yields chat_id_verified=true positive_message_ids=true")
    return 0


if __name__=="__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        # Public Actions logs must never include token-bearing URLs.
        print("europe_text_delivery=failed_or_unconfirmed type="+type(exc).__name__)
        raise SystemExit(1)
