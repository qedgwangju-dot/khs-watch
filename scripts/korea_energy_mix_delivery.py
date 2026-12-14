"""Dedicated Telegram delivery with durable per-part acknowledgement journal.
No token, chat ID, or chat username is written to the journal."""
from __future__ import annotations
import hashlib, json, os, re, subprocess, tempfile, time
from pathlib import Path
import requests

JOURNAL="data/korea_energy_mix_delivery_receipts.json"
STATE=Path("data/korea_energy_mix_state.json")

def git(*args,cwd=None):
    return subprocess.check_output(["git",*args],cwd=cwd,text=True,stderr=subprocess.STDOUT).strip()

def digest(x):
    return hashlib.sha256(x).hexdigest()

class Journal:
    def __init__(self):
        self.temp=tempfile.TemporaryDirectory(prefix="energy-receipts-")
        self.dir=Path(self.temp.name)/"checkout"
        git("fetch","origin","main")
        git("worktree","add","--detach",str(self.dir),"origin/main")
        self.refresh()
    def refresh(self):
        git("fetch","origin","main",cwd=self.dir)
        git("reset","--hard","origin/main",cwd=self.dir)
        p=self.dir/JOURNAL
        self.doc=json.loads(p.read_text()) if p.exists() else {}
        return self.doc
    def write(self,k,entry):
        for attempt in range(3):
            self.refresh()
            old=self.doc.get(k)
            if old and old.get("fingerprint")!=entry.get("fingerprint"):
                raise RuntimeError("delivery identity changed")
            self.doc[k]=entry
            p=self.dir/JOURNAL;p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(json.dumps(self.doc,ensure_ascii=False,indent=2)+"\n")
            git("add",JOURNAL,cwd=self.dir)
            if not git("status","--porcelain",cwd=self.dir):return
            git("-c","user.name=korea-energy-mix-watch[bot]","-c","user.email=korea-energy-mix-watch[bot]@users.noreply.github.com","commit","-m","Checkpoint energy mix delivery receipt [skip ci]",cwd=self.dir)
            try:
                git("push","origin","HEAD:main",cwd=self.dir)
                return
            except subprocess.CalledProcessError:
                time.sleep(attempt+1)
        raise RuntimeError("delivery journal could not be persisted")
    def close(self):
        git("worktree","remove","--force",str(self.dir))
        self.temp.cleanup()

def chunks(text):
    result=[];cur=[]
    for line in text.strip().splitlines():
        if len(line)>3400:raise ValueError("Telegram text line too long")
        if cur and len("\n".join(cur+[line]))>3400:
            result.append("\n".join(cur));cur=[]
        cur.append(line)
    if cur:result.append("\n".join(cur))
    for part in result:
        for tag in ("b","a","i"):
            if len(re.findall(fr"<{tag}(?:\s[^>]*)?>",part))!=part.count(f"</{tag}>"):
                raise ValueError("unbalanced Telegram HTML")
    if not result:raise ValueError("empty report")
    return result

def destination(session,token,chat,expected):
    me=session.get(f"https://api.telegram.org/bot{token}/getMe",timeout=20)
    me.raise_for_status(); data=me.json()
    if not data.get("ok") or (data.get("result") or {}).get("username","").lower()!=expected.lower().lstrip("@"):
        raise RuntimeError("wrong Telegram bot")
    r=session.post(f"https://api.telegram.org/bot{token}/getChat",json={"chat_id":chat},timeout=20)
    r.raise_for_status();data=r.json();obj=data.get("result") or {};cid=obj.get("id")
    if not data.get("ok") or type(cid)!=int:raise RuntimeError("chat destination not verified")
    if chat.lstrip("-").isdigit():
        if cid!=int(chat):raise RuntimeError("wrong chat ID")
    elif chat.startswith("@"):
        if obj.get("username","").lower()!=chat[1:].lower():raise RuntimeError("wrong chat username")
    else:raise RuntimeError("invalid destination type")
    return cid

def parts(entry):
    out=[("text",part.encode()) for part in chunks(entry["report"])]
    for chart in entry["charts"]:
        data=Path(chart["path"]).read_bytes()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):raise ValueError("non-PNG report")
        out.append(("photo",data))
    if not any(t=="photo" for t,d in out):raise ValueError("missing chart PNG")
    return out

def deliver_event(journal,session,token,chat,cid,entry):
    bundle=parts(entry)
    sig=digest(json.dumps([(kind,digest(data)) for kind,data in bundle]).encode())
    k=digest((entry["key"]+"|"+str(entry["level"])).encode())
    old=journal.refresh().get(k)
    if old and old.get("complete") and all(p.get("status")=="confirmed" for p in old["parts"]):
        print("energy_delivery_already_confirmed=true event="+k[:12]);return True
    if old and old.get("fingerprint")!=sig:
        print("energy_delivery_held=true reason=changed_bundle_after_attempt event="+k[:12]);return False
    row=old or {"fingerprint":sig,"event":entry["key"],"level":entry["level"],"complete":False,"parts":[{"status":"ready","kind":kind} for kind,data in bundle]}
    for i,(kind,data) in enumerate(bundle):
        p=row["parts"][i]
        if p["status"]=="confirmed":continue
        if p["status"] in ("sending","uncertain"):
            print("energy_delivery_held=true reason=ambiguous_prior_receipt event="+k[:12]);return False
        if p.get("attempts",0)>=3:
            print("energy_delivery_held=true reason=explicit_rejection_retry_limit event="+k[:12]);return False
        p.update({"status":"sending","attempts":p.get("attempts",0)+1})
        journal.write(k,row) # durable intent BEFORE any send
        try:
            if kind=="text":
                response=session.post(f"https://api.telegram.org/bot{token}/sendMessage",json={"chat_id":chat,"text":data.decode(),"parse_mode":"HTML","disable_web_page_preview":True},timeout=35)
            else:
                response=session.post(f"https://api.telegram.org/bot{token}/sendPhoto",data={"chat_id":chat},files={"photo":("energy-mix.png",data,"image/png")},timeout=45)
            ack=response.json(); obj=ack.get("result") or {};mid=obj.get("message_id")
            if response.ok and ack.get("ok") and type(mid)==int and mid>0 and (obj.get("chat") or {}).get("id")==cid and (kind!="photo" or obj.get("photo")):
                p.update({"status":"confirmed","receipt_digest":digest(str(mid).encode()),"receiver_verified":True})
                print(f"energy_telegram_part_confirmed=true kind={kind} receiver_verified=true event={k[:12]}")
            elif 400<=response.status_code<500 and ack.get("ok") is False:
                p["status"]="rejected" # explicit API rejection only; no blind retry
            else:p["status"]="uncertain"
        except Exception:
            p["status"]="uncertain" # HTTP exception may occur after server acceptance
        journal.write(k,row)
        if p["status"]!="confirmed":
            print("energy_delivery_held=true reason="+p["status"]+" event="+k[:12]);return False
    row["complete"]=True
    journal.write(k,row)
    print("energy_delivery_confirmed=true text_and_png=true event="+k[:12])
    return True

def rollback(state,old,entry):
    key=entry["key"]; oldevents=old.get("seen_events",{})
    if key in oldevents:state["seen_events"][key]=oldevents[key]
    else:state["seen_events"].pop(key,None)
    oldids=set(old.get("seen",[]))
    state["seen"]=[i for i in state["seen"] if i not in set(entry["member_ids"]) or i in oldids]

def main():
    token=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
    chat=os.environ.get("TELEGRAM_CHAT_ID","").strip() or os.environ.get("FALLBACK_TELEGRAM_CHAT_ID","").strip()
    expected=os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"]
    if not token or not chat:raise RuntimeError("existing Telegram configuration missing")
    entries=json.loads(Path(os.environ["MANIFEST_PATH"]).read_text())
    if not entries:raise RuntimeError("no delivery manifest")
    for entry in entries:parts(entry) # image quality gate before sending anything
    old=json.loads(git("show","HEAD:"+str(STATE)))
    state=json.loads(STATE.read_text())
    session=requests.Session()
    try:cid=destination(session,token,chat,expected)
    except Exception as exc:raise RuntimeError("Telegram destination verification failed: "+type(exc).__name__) from None
    journal=Journal();success=0
    try:
        for entry in entries:
            try:ok=deliver_event(journal,session,token,chat,cid,entry)
            except Exception as exc:
                print("energy_delivery_held=true error="+type(exc).__name__);ok=False
            if ok:success+=1
            else:rollback(state,old,entry)
    finally:journal.close()
    # Persist only confirmed events; preserve unconfirmed keys and IDs for retry.
    STATE.write_text(json.dumps(state,ensure_ascii=False,indent=2)+"\n")
    with open(os.environ["GITHUB_OUTPUT"],"a") as handle:
        handle.write("delivered="+str(success==len(entries)).lower()+"\n")
        handle.write("state_ready="+str(success>0).lower()+"\n")
    print(f"energy_delivery_summary confirmed_events={success} held_events={len(entries)-success}")
    if success==0:raise RuntimeError("all new deliveries held; success state not saved")

if __name__=="__main__":
    main()
