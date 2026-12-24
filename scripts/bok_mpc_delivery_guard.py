"""BOK-only durable delivery journal. No message is sent in dry-run."""
import copy
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from html.parser import HTMLParser
import requests
import bok_mpc_watch_final as mpc
import bok_rate_signal_upgrade_v3 as signals
from bok_mpc_chart import render_png, photo_caption

ROOT=Path(__file__).resolve().parents[1]
STATE=ROOT/"data/bok_mpc_watch_state.json"
OUT=ROOT/"out"
OBS=OUT/"bok_mpc_observed_input.json"
J="_delivery_journal"
PATHS=[".github/workflows/bok-mpc-telegram-watch.yml","scripts/bok_mpc_watch_v2.py","scripts/bok_mpc_watch_resilient.py","scripts/bok_mpc_watch_correct.py","scripts/bok_mpc_watch_final.py","scripts/bok_rate_signal_upgrade.py","scripts/bok_rate_signal_upgrade_v2.py","scripts/bok_rate_signal_upgrade_v3.py","scripts/bok_mpc_delivery_guard.py","scripts/bok_mpc_chart.py","tests/test_bok_policy_semantics.py"]

def digest(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def read(p):
    v=json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(v,dict): raise RuntimeError("state is not a JSON object")
    return v

def write(p,v):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

class Tags(HTMLParser):
    def __init__(self):
        super().__init__(); self.stack=[]
    def handle_starttag(self,tag,attrs): self.stack.append(tag)
    def handle_endtag(self,tag):
        if not self.stack or self.stack.pop()!=tag: raise ValueError("unbalanced Telegram HTML")

def split_report(text):
    parts=[]; chunk=""; tags=Tags()
    for line in text.splitlines(keepends=True):
        if len(line)>3700: raise ValueError("Telegram report line too long")
        if len(chunk)+len(line)>3700:
            if tags.stack: raise ValueError("unsafe HTML split")
            parts.append(chunk.strip()); chunk=""; tags=Tags()
        tags.feed(line); chunk+=line
    tags.close()
    if tags.stack: raise ValueError("unbalanced Telegram HTML")
    if chunk.strip(): parts.append(chunk.strip())
    return parts

def journal_of(state):
    if J in state:
        j=copy.deepcopy(state[J])
        for report in j["pending"].values():
            for p in report["parts"]:
                if p["status"]=="sending": p["status"]="uncertain"
        return j
    return {"observed":copy.deepcopy(state),"pending":{},"receipts":{}}

def project(state,j):
    result=copy.deepcopy({k:v for k,v in state.items() if k!=J} if j["pending"] else j["observed"])
    result[J]=copy.deepcopy(j)
    return result

def propose(j,observed,message,visual=False):
    previous=copy.deepcopy(j["observed"])
    j=copy.deepcopy(j); j["observed"]=copy.deepcopy(observed)
    j["observed"].pop(J,None)
    if message:
        key=digest(message.strip())
        if key not in j["pending"] and key not in j["receipts"]:
            parts=[{"text":p,"status":"queued"} for p in split_report(message)]
            if visual:
                for part in parts:
                    part["visual"]={"current":copy.deepcopy(observed),"previous":previous}
            j["pending"][key]={"parts":parts}
    return j

def git(*args):
    return subprocess.check_output(["git",*args],cwd=ROOT,text=True,stderr=subprocess.STDOUT).strip()

def fingerprint(ref):
    return git("ls-tree",ref,"--",*PATHS)

def save(before,after,version):
    if before==after: return
    for attempt in range(5):
        git("fetch","origin","main")
        if fingerprint("origin/main")!=version: raise RuntimeError("BOK code changed during run; stop safely")
        git("reset","--hard","origin/main")
        if read(STATE)!=before: raise RuntimeError("BOK state changed during run; no overwrite")
        write(STATE,after)
        git("config","user.name","bok-mpc-watch[bot]")
        git("config","user.email","bok-mpc-watch[bot]@users.noreply.github.com")
        git("add",str(STATE.relative_to(ROOT)))
        git("commit","-m","Update BOK MPC watch delivery state")
        try:
            git("push","origin","HEAD:main")
            return
        except subprocess.CalledProcessError:
            # A failed response can still mean the push reached GitHub.
            git("fetch","origin","main"); git("reset","--hard","origin/main")
            if read(STATE)==after: return
            time.sleep(2*(attempt+1))
    raise RuntimeError("BOK durable state push failed")

def resolve_route():
    token=os.environ["TELEGRAM_BOT_TOKEN"].strip()
    chat=os.environ["TELEGRAM_CHAT_ID"].strip()
    expected=os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"].strip().lstrip("@")
    if not token or not chat or not expected: raise RuntimeError("Telegram route unset")
    def lookup(method,data):
        try:
            res=requests.post("https://api.telegram.org/bot"+token+"/"+method,data=data,timeout=20)
            body=res.json()
            if not res.ok or body.get("ok") is not True: raise ValueError()
            return body["result"]
        except Exception:
            raise RuntimeError("Telegram route verification failed: "+method) from None
    ident=lookup("getMe",{})
    if str(ident.get("username","")).lower()!=expected.lower(): raise RuntimeError("Wrong Telegram bot")
    target=lookup("getChat",{"chat_id":chat})
    cid=target.get("id")
    if not isinstance(cid,int) or isinstance(cid,bool): raise RuntimeError("Invalid Telegram chat identity")
    if chat.startswith("@"):
        if str(target.get("username","")).lower()!=chat[1:].lower(): raise RuntimeError("Wrong Telegram chat")
    elif str(cid)!=chat: raise RuntimeError("Wrong Telegram chat")
    print("telegram_bot_and_chat_verified=true")
    return token,cid

def classify(status,body,chat):
    if isinstance(body,dict) and body.get("ok") is True:
        result=body.get("result") or {}; mid=result.get("message_id")
        if 200<=status<300 and (result.get("chat") or {}).get("id")==chat and isinstance(mid,int) and not isinstance(mid,bool) and mid>0:
            return "confirmed",digest(str(chat)+":"+str(mid))
        return "uncertain",None
    if isinstance(body,dict) and body.get("ok") is False and body.get("error_code")==status:
        if status==429: return "queued",None
        if status in (400,401,403,404): return "blocked",None
    return "uncertain",None

def deliver(token,chat,text):
    try:
        res=requests.post("https://api.telegram.org/bot"+token+"/sendMessage",data={"chat_id":chat,"text":text,"parse_mode":"HTML","disable_web_page_preview":"true"},timeout=30)
        return classify(res.status_code,res.json(),chat)
    except Exception:
        return "uncertain",None

def deliver_photo(token,chat,png,caption):
    try:
        with Path(png).open("rb") as f:
            res=requests.post("https://api.telegram.org/bot"+token+"/sendPhoto",
                data={"chat_id":chat,"caption":caption,"parse_mode":"HTML"},
                files={"photo":("bok_mpc_report.png",f,"image/png")},timeout=45)
        body=res.json();status,receipt=classify(res.status_code,body,chat)
        if status=="confirmed" and not (isinstance(body.get("result",{}).get("photo"),list) and body["result"]["photo"]):
            return "uncertain",None
        return status,receipt
    except Exception:
        return "uncertain",None

def main():
    dry="--dry-run" in sys.argv
    OUT.mkdir(exist_ok=True)
    version=fingerprint("HEAD")
    state=read(STATE); j=journal_of(state)
    write(OBS,j["observed"])
    mpc.base.STATE_PATH=OBS; signals.base.STATE=OBS
    signals.base.PENDING.unlink(missing_ok=True)
    if mpc.main_final()!=0:
        print("official_statement_query_failed=true"); return 2
    if signals.main()!=0: return 2
    candidate=read(signals.base.PENDING)
    message=signals.base.ALERT.read_text(encoding="utf-8").strip() if signals.base.ALERT.exists() else ""
    previous=copy.deepcopy(j["observed"])
    j=propose(j,candidate,message,visual=True)
    print("candidate_report="+("yes" if message else "no"))
    signal=candidate.get("rate_signal_upgrade",{})
    print("source_health="+json.dumps(signal.get("source_health",{}),ensure_ascii=False,sort_keys=True))
    print("next_mpc_date="+str(signal.get("next_mpc_date"))+" verified="+str(signal.get("next_mpc_verified")))
    print("risk_score="+str(signal.get("risk_score"))+" grade="+str(signal.get("grade_label")))
    print("score_parts="+json.dumps(signal.get("score_parts",{}),ensure_ascii=False))
    if signals.base.ERROR.exists():
        print("source_diagnostics="+signals.base.ERROR.read_text(encoding="utf-8"))
    if dry:
        resolve_route()
        preview=message or signals.build_message(signal,["시각화 검사 · 새 알림 아님"],[])
        render_png(candidate,previous,split_report(preview)[0],OUT/"bok_mpc_report.png")
        print("dry_run=true telegram_send=false state_write=false"); return 0
    def persist():
        nonlocal state
        after=project(state,j); save(state,after,version); state=after
    # Save the observed data and pending report BEFORE any actual send.
    persist()
    token,chat=resolve_route()
    for key,report in list(j["pending"].items()):
        for index,part in enumerate(report["parts"]):
            status=part["status"]
            if status=="confirmed": continue
            if status!="queued": break
            visual=part.get("visual")
            if visual:
                png=render_png(visual["current"],visual["previous"],part["text"],OUT/("bok_mpc_"+key[:12]+"_"+str(index)+".png"))
                caption=photo_caption(visual["current"],part["text"])
            part["status"]="sending"; persist()
            if visual:
                result,receipt=deliver_photo(token,chat,png,caption)
            else:
                result,receipt=deliver(token,chat,part["text"])
            part["status"]=result
            if receipt:
                part["receipt"]=receipt
                if visual:
                    part["media"]="PNG"
                    part["png_sha256"]=hashlib.sha256(png.read_bytes()).hexdigest()
                    print("telegram_photo_confirmed=true chat_match=true message_id_present=true")
            persist()
            print("telegram_delivery_status="+result)
            if result!="confirmed": break
        if all(p["status"]=="confirmed" for p in report["parts"]):
            j["receipts"][key]=[p["receipt"] for p in report["parts"]]
            del j["pending"][key]; persist()
            print("telegram_delivery_confirmed=true report="+key[:12])
    if j["pending"]:
        print("unresolved_delivery_reports="+str(len(j["pending"])))
        return 3
    print("delivery_journal_settled=true")
    health=j["observed"].get("rate_signal_upgrade",{}).get("source_health",{})
    if any(v in ("failed","partial") for v in health.values()):
        print("source_coverage_incomplete=true")
        return 4
    return 0

if __name__=="__main__":
    raise SystemExit(main())
