#!/usr/bin/env python3
"""Durable delivery ledger for this watcher only; unknown outcome never auto-resends."""
import datetime as dt
import hashlib
import json
import os
import pathlib
import subprocess
import urllib.error
import urllib.parse
import urllib.request

ROOT=pathlib.Path(__file__).resolve().parents[1]
DATA=ROOT/"data/japan_treasury_spillover_delivery.json"
OUT=ROOT/"out"
PREFIX="japan_treasury_spillover_"


def outcome(response, chat_id):
    if not isinstance(response,dict):
        return "unknown",None
    if response.get("ok") is False:
        code=response.get("error_code")
        return ("rejected" if isinstance(code,int) and 400<=code<500 else "unknown"),None
    result=response.get("result") or {}
    mid=result.get("message_id")
    chat=str((result.get("chat") or {}).get("id",""))
    username=str((result.get("chat") or {}).get("username","")).lower()
    target_ok=chat==chat_id if chat_id.lstrip("-").isdigit() else (
        chat_id.startswith("@") and username==chat_id[1:].lower())
    if response.get("ok") is True and isinstance(mid,int) and mid>0 and chat and target_ok:
        return "confirmed",mid
    return "unknown",None


def run_git(*args):
    return subprocess.run(["git",*args],cwd=ROOT,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)


def persist(ledger):
    DATA.write_text(json.dumps(ledger,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    run_git("config","user.name","github-actions[bot]")
    run_git("config","user.email","41898282+github-actions[bot]@users.noreply.github.com")
    run_git("add",str(DATA.relative_to(ROOT)))
    run_git("commit","-m","Record Japan spillover delivery outcome")
    for _ in range(3):
        try:
            run_git("pull","--rebase","origin","main")
            run_git("push")
            return
        except subprocess.CalledProcessError:
            subprocess.run(["git","rebase","--abort"],cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    raise RuntimeError("delivery ledger push failed; no blind retry")


def main():
    token=os.environ["TELEGRAM_BOT_TOKEN"].strip()
    chat_id=os.environ["TELEGRAM_CHAT_ID"].strip()
    expected=os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"].lstrip("@")
    if not token or not chat_id:
        raise RuntimeError("missing Telegram credentials")
    title=(OUT/(PREFIX+"title.txt")).read_text(encoding="utf-8").strip()
    body=(OUT/(PREFIX+"alert.html")).read_text(encoding="utf-8").strip()
    message="<b>"+title+"</b>\n\n"+body
    if len(message.encode("utf-16-le"))//2>3900:
        raise RuntimeError("brief exceeds single-message safety limit")
    keys=json.loads((OUT/(PREFIX+"events.json")).read_text(encoding="utf-8"))
    if not keys or len(keys)!=len(set(keys)):
        raise RuntimeError("missing or duplicate event identifiers")
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/getMe",timeout=20) as r:
            identity=json.loads(r.read().decode())
    except Exception:
        raise RuntimeError("Telegram identity verification failed before sending") from None
    actual=str((identity.get("result") or {}).get("username") or "")
    if not identity.get("ok") or actual.lower()!=expected.lower():
        raise RuntimeError("unexpected Telegram bot; no message sent")
    ledger=json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {"events":{}}
    events=ledger.setdefault("events",{})
    if any((events.get(k) or {}).get("status") in ("confirmed","inflight","unknown") for k in keys):
        raise RuntimeError("delivery ledger already contains confirmed/unknown event; do not resend")
    stamp=dt.datetime.now(dt.timezone.utc).isoformat()
    digest=hashlib.sha256(message.encode()).hexdigest()
    for key in keys:
        events[key]={"status":"inflight","at":stamp,"body_sha256":digest,"run_id":os.getenv("GITHUB_RUN_ID")}
    persist(ledger)  # Must be durable before the Telegram POST.
    status,mid="unknown",None
    try:
        payload=urllib.parse.urlencode({"chat_id":chat_id,"text":message,"parse_mode":"HTML",
                                         "disable_web_page_preview":"true"}).encode()
        req=urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",data=payload,method="POST")
        with urllib.request.urlopen(req,timeout=25) as r:
            status,mid=outcome(json.loads(r.read().decode()),chat_id)
    except urllib.error.HTTPError as exc:
        try:
            status,mid=outcome(json.loads(exc.read().decode()),chat_id)
        except Exception:
            pass
    except Exception:
        pass
    for key in keys:
        events[key].update(status=status,message_id=mid,checked_at=dt.datetime.now(dt.timezone.utc).isoformat())
    persist(ledger)  # If push fails, the durable inflight record still blocks a blind repeat.
    if status!="confirmed":
        raise RuntimeError("Telegram outcome "+status+"; rejected can retry, unknown is held")
    receipt={"status":"confirmed","lane":"japan_treasury_spillover","bot_username":actual,
             "message_ids":[mid],"event_keys":keys,"confirmed_at":dt.datetime.now(dt.timezone.utc).isoformat()}
    (OUT/(PREFIX+"telegram_confirmed.json")).write_text(json.dumps(receipt,ensure_ascii=False),encoding="utf-8")
    print(f"telegram_delivery_confirmed=true bot=@{actual} message_ids={[mid]}")


if __name__=="__main__":
    main()
