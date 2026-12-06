#!/usr/bin/env python3
"""Deep Fission only. Persist an uncertainty journal BEFORE sendMessage.
No credential or destination ID is stored in the repository.
"""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.parse
import urllib.request
import urllib.error
import time

STATE = Path("data/deep_fission_watch_state.json")
SCRATCH = Path("data/deep_fission_watch_v3_state.json")
JOURNAL = Path("data/deep_fission_delivery_state.json")
PENDING = Path("out/deep_fission_watch_state_pending.json")
ALERT = Path("out/deep_fission_alert.md")
ERRORS = Path("out/deep_fission_errors.log")
CONFIRMED = Path("out/deep_fission_telegram_confirmed.json")
TEST = Path("out/deep_fission_connection_test.md")


def load(path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix+".tmp")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    temp.replace(path)


def git(*args, check=True):
    return subprocess.run(["git", *args], check=check, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def persist(paths, message):
    paths = [str(x) for x in paths]
    git("config", "user.name", "deep-fission-watch[bot]")
    git("config", "user.email", "deep-fission-watch[bot]@users.noreply.github.com")
    git("restore", "--worktree", str(SCRATCH), check=False)
    git("add", "--", *paths)
    if git("diff", "--cached", "--quiet", "--", *paths, check=False).returncode != 0:
        git("commit", "-m", message, "--", *paths)
    for attempt in range(5):
        if git("pull", "--rebase", "origin", "main", check=False).returncode == 0:
            if git("push", "origin", "HEAD:main", check=False).returncode == 0:
                return
        git("rebase", "--abort", check=False)
        time.sleep(2+attempt)
    raise RuntimeError("Deep Fission 전송 상태 저장 충돌/실패; 강제 덮어쓰기 금지")


def render_chunks(text):
    chunks, lines, size = [], [], 0
    for line in text.splitlines():
        m = re.fullmatch(r"\s*(원문|공시 원문|링크|근거\([^()\n]+\)):\s*(https?://\S+)", line)
        if m:
            label = html.escape(m.group(1))
            rendered = label+': <a href="'+html.escape(m.group(2), quote=True)+'">'+label+' 보기</a>'
        elif line.startswith(("■ ", "[Deep Fission", "판정:")):
            rendered = "<b>"+html.escape(line)+"</b>"
        else:
            rendered = html.escape(line)
        if len(rendered) > 3500:
            raise RuntimeError("Telegram 보고서 단일 행이 길이 한도 초과; 내용 절단 금지")
        if lines and size+len(rendered)+1 > 3500:
            chunks.append("\n".join(lines))
            lines, size = [], 0
        lines.append(rendered)
        size += len(rendered)+1
    if lines:
        chunks.append("\n".join(lines))
    if not chunks or not any(x.strip() for x in chunks):
        raise RuntimeError("발송 본문 없음")
    return chunks


class Rejected(RuntimeError):
    pass


def api(token, method, data=None):
    url = f"https://api.telegram.org/bot{token}/{method}"
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        try:
            result = json.loads(exc.read())
        except Exception:
            raise RuntimeError("Telegram 응답 불명확; 재발송 보류") from None
        if exc.code in (400,401,403,404,429) and isinstance(result,dict) and result.get("ok") is False:
            raise Rejected(f"Telegram 명시적 거부 HTTP {exc.code}") from None
        raise RuntimeError("Telegram 응답 불명확; 재발송 보류") from None
    except Exception:
        raise RuntimeError("Telegram 연결/응답 불명확; 재발송 보류") from None
    if not isinstance(result,dict) or result.get("ok") is not True:
        if isinstance(result,dict) and result.get("ok") is False:
            raise Rejected("Telegram 명시적 전송 거부")
        raise RuntimeError("Telegram 응답 형식 불명확")
    return result.get("result")


def verify_receipt(result, chat_id):
    if not isinstance(result,dict):
        raise RuntimeError("Telegram 결과 객체 누락")
    chat = result.get("chat") or {}
    mid = result.get("message_id")
    if str(chat.get("id")) != str(chat_id) or type(mid) is not int or mid <= 0:
        raise RuntimeError("Telegram 실제 수신처 또는 메시지 식별자 검증 실패; 재발송 보류")
    return mid


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def self_test():
    assert verify_receipt({"chat":{"id":-100},"message_id":2}, "-100")==2
    for bad in ({"chat":{"id":-101},"message_id":2}, {"chat":{"id":-100},"message_id":0}, {"chat":{"id":-100}}, {"chat":{"id":-100},"message_id":True}):
        try:
            verify_receipt(bad,"-100")
        except RuntimeError:
            pass
        else:
            raise AssertionError("unverified Telegram receipt accepted")
    chunks=render_chunks("■ 핵심 변화\n원문: https://example.org/?a=1&b=2\n공시 원문: https://example.org/sec")
    assert "href=" in chunks[0] and "&amp;" in chunks[0] and "공시 원문" in chunks[0]
    extra=render_chunks("[Deep Fission(FISN) | 사건]\n판정: 조건부 긍정\n\n■ 핵심\n근거(회사 발표): https://example.org/reference")
    assert "<b>■ 핵심</b>" in extra[0] and "근거(회사 발표) 보기</a>" in extra[0]
    print("deep_fission_delivery_receipt_regression=passed")


def main():
    token=os.environ["DEEP_FISSION_TELEGRAM_BOT_TOKEN"].strip()
    configured=os.environ["DEEP_FISSION_TELEGRAM_CHAT_ID"].strip()
    expected=os.environ["EXPECTED_TELEGRAM_BOT_USERNAME"].lstrip("@").casefold()
    identity=api(token,"getMe")
    if not isinstance(identity,dict) or str(identity.get("username","")).casefold()!=expected:
        raise RuntimeError("지정 봇 인증 실패")
    chat=api(token,"getChat",{"chat_id":configured})
    if not isinstance(chat,dict) or type(chat.get("id")) is not int:
        raise RuntimeError("지정 수신처 조회 실패")
    chat_id=chat["id"]
    if configured.startswith("@"):
        if str(chat.get("username","")).casefold()!=configured[1:].casefold():
            raise RuntimeError("지정 수신처 사용자명 불일치")
    elif str(chat_id)!=configured:
        raise RuntimeError("지정 수신처 ID 불일치")
    print("deep_fission_destination_verified=true")
    journal=load(JOURNAL,{"version":1,"active":None,"last_confirmed":None})
    if journal.get("version")!=1:
        raise RuntimeError("기존 전송 상태 버전 불일치; 초기화 금지")
    active=journal.get("active")
    pending=load(PENDING)
    current=load(STATE,{})
    if active is None and ALERT.exists():
        if not isinstance(pending,dict):
            raise RuntimeError("알림 대응 상태파일 없음")
        old_ids=set(current.get("sent_event_ids",[]))
        ids=sorted(set(pending.get("sent_event_ids",[]))-old_ids)
        if not ids:
            raise RuntimeError("새 사건 식별자 없는 알림 차단")
        chunks=render_chunks(ALERT.read_text(encoding="utf-8"))
        active={"key":hashlib.sha256("\n".join(ids).encode()).hexdigest(),
                "event_ids":ids,"chunks":chunks,"pending_state":pending,
                "confirmed":[],"inflight":None,"created_at":now()}
        journal["active"]=active
        write(JOURNAL,journal)
        persist([JOURNAL],"Prepare Deep Fission delivery journal")
    if active is not None:
        if active.get("inflight") is not None:
            print("deep_fission_delivery_uncertain=true automatic_retry=false")
            raise RuntimeError("이전 전송 응답 미확인: 중복 방지를 위해 사용자 확인 전 자동 재발송 금지")
        chunks=active["chunks"]
        done=active["confirmed"]
        if len(done)>len(chunks) or any(type(x) is not int or x<=0 for x in done):
            raise RuntimeError("전송 영수증 상태 불일치")
        for index in range(len(done),len(chunks)):
            active["inflight"]=index
            write(JOURNAL,journal)
            persist([JOURNAL],"Record Deep Fission send intent")
            try:
                result=api(token,"sendMessage",{"chat_id":chat_id,"text":chunks[index],"parse_mode":"HTML","disable_web_page_preview":"true"})
                mid=verify_receipt(result,chat_id)
            except Rejected:
                # Only an explicit negative response is safely retryable.
                active["inflight"]=None
                write(JOURNAL,journal)
                persist([JOURNAL],"Record Deep Fission explicit send rejection")
                raise
            done.append(mid)
            active["inflight"]=None
            write(JOURNAL,journal)
            persist([JOURNAL],"Record Deep Fission verified send receipt")
            print(f"deep_fission_part_confirmed={index+1}/{len(chunks)}")
        receipt={"status":"confirmed","event_ids":active["event_ids"],"message_ids":done,
                 "confirmed_at":now(),"receiver_verified":True}
        # Never replace an independently advanced operating state.
        latest=load(STATE,{})
        if not set(latest.get("sent_event_ids",[])).issubset(set(active["pending_state"].get("sent_event_ids",[]))):
            raise RuntimeError("동시 상태 변경 감지; 발송 기록 보존 후 상태 덮어쓰기 금지")
        write(STATE,active["pending_state"])
        journal["last_confirmed"]=receipt
        journal["active"]=None
        write(JOURNAL,journal)
        persist([STATE,JOURNAL],"Finalize Deep Fission verified delivery")
        write(CONFIRMED,receipt)
        print("deep_fission_telegram_messages_sent="+str(len(done)))
        print("deep_fission_state_confirmed_persisted=true")
    else:
        if ERRORS.exists() and ERRORS.read_text(encoding="utf-8").strip():
            print("deep_fission_no_alert_source_failure=true state_unchanged=true")
        elif isinstance(pending,dict):
            compare=lambda x:{k:v for k,v in x.items() if k!="updated_at"}
            if compare(current)!=compare(pending):
                write(STATE,pending)
                persist([STATE],"Update Deep Fission silent verified observations")
            print("deep_fission_no_new_event=true")
    # Existing explicitly requested manual connection test remains separate.
    if TEST.exists():
        for chunk in render_chunks(TEST.read_text(encoding="utf-8")):
            verify_receipt(api(token,"sendMessage",{"chat_id":chat_id,"text":chunk,"parse_mode":"HTML","disable_web_page_preview":"true"}),chat_id)
        print("deep_fission_manual_connection_test_confirmed=true")


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--self-test",action="store_true")
    args=ap.parse_args()
    if args.self_test:
        self_test()
    else:
        main()
