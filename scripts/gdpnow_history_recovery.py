#!/usr/bin/env python3
"""One verified historical correction, independent of the live observation state.

The archived observations are from Actions #493 (12/01, send skipped) and
#510 (12/08, confirmed but compared with 11/25). Runs #493–509 all skipped
the main Telegram send. Atlanta Fed commentary and ALFRED verify the vintages.
Never reset live state or retry an ambiguous historical delivery automatically.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import subprocess
import tempfile
import urllib.parse
import urllib.request
import uuid
from zoneinfo import ZoneInfo

from gdpnow_long_rates_watch import GdpRow
from gdpnow_long_rates_reformat import rate_signal, private_final_contribution

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
LEDGER = "data/gdpnow_historical_recovery_receipts.json"
KEY = "2026-12-01|3.1036|0.4554+2026-12-08|1.6079|0.4414|comparison-correction"
KST = ZoneInfo("Asia/Seoul")

ROWS = [
    GdpRow("2026-11-25","Actions #493 previous",2.9019,1.4417,.8105,.4798,.1961,-.3673,.3089,-.5446,.5766,"2026-Q4"),
    GdpRow("2026-12-01","Actions #493 archive",3.1036,2.2069,1.6933,.4948,.2459,-.1115,.2725,-2.1538,.4554,"2026-Q4"),
    GdpRow("2026-12-08","Actions #510 archive",1.6079,1.6824,1.1915,.4651,.1805,-.2711,.2484,-2.3302,.4414,"2026-Q4"),
]


def render_message() -> str:
    lines = ["<b>미국 GDPNow·장기금리 — 누락 복구 및 정정</b>",
             "2026년 4분기 · 과거 공식 발표 복구 (신규 GDPNow 발표 아님)",
             "12월 1일 본보고 미발송 및 12월 8일 직전 비교 오류를 정정합니다."]
    for prev, row in zip(ROWS, ROWS[1:]):
        private = private_final_contribution(row)
        prior_private = private_final_contribution(prev)
        total = private + row.govt + row.net_exports + row.cipi
        if abs(total-row.gdp) > .14:
            raise RuntimeError("Archived components do not reconcile")
        label, thesis, reasons = rate_signal(row, prev)
        final = row.gdp-row.cipi
        final_prev = prev.gdp-prev.cipi
        lines.extend([
            "", f"<b>{row.date} {'누락 복구' if row.date.endswith('01') else '정정'}</b>",
            html.escape(label), html.escape(thesis),
            f"• GDPNow: {prev.gdp:.4f}% → <b>{row.gdp:.4f}%</b> ({row.gdp-prev.gdp:+.4f}%p, 연율)",
            f"• 민간소비+고정투자 기여도: {prior_private:+.4f}%p → <b>{private:+.4f}%p</b> ({private-prior_private:+.4f}%p)",
            f"• 재고 제외 최종판매: {final_prev:.4f}% → {final:.4f}% ({final-final_prev:+.4f}%p)",
            f"• 재고 기여도: {prev.cipi:+.4f}%p → {row.cipi:+.4f}%p ({row.cipi-prev.cipi:+.4f}%p; 성장률의 {row.cipi/row.gdp*100:.1f}%)",
            f"• 민간소비 기여도 {row.pce:+.4f}%p · 순수출 {row.net_exports:+.4f}%p",
            "• " + html.escape("; ".join(reasons)),
            "• 발표 당시 1분 10년물·30년물 금리 및 Brent·WTI: 미확인 (현재값 대체 금지).",
        ])
        if row.date.endswith("01"):
            lines.append("• 12월 1일 당시 원보고: 미 재무부 금리 조회 404; FRED 11월 30일 실질금리 2.78%, 기대인플레이션 2.15% (별도 일일 관측).")
        else:
            lines.append("• 12월 8일 미 재무부 일일 금리: 10년물 5.01%, 30년물 5.38% (발표 당시 1분값 아님).")
    lines.extend(["", "<b>정정 이유</b>",
                  "12월 8일 기존 본보고는 12월 1일을 건너뛰고 11월 25일과 비교해 금리 상승 압력으로 잘못 분류했습니다. 실제 직전 발표를 적용하면 금리 하락 압력입니다.",
                  "GDP 구성에 따른 이론적 압력이며 실제 시장금리 움직임이나 연준 결정 자체를 확정하지 않습니다.",
                  "", "<b>근거</b>",
                  '<a href="https://www.atlantafed.org/research-and-data/data/gdpnow/current-and-past-gdpnow-commentaries">애틀랜타 연준 공식 발표</a>',
                  '<a href="https://alfred.stlouisfed.org/release?rd=2026-12-01&amp;rid=386">12월 1일 공식 빈티지</a>',
                  '<a href="https://github.com/qedgwangju-dot/khs-watch/actions/runs/46851154003">12월 1일 미발송 원자료</a>',
                  '<a href="https://github.com/qedgwangju-dot/khs-watch/actions/runs/48262927224">12월 8일 전송 원자료</a>'])
    value = "\n".join(lines)
    if len(value.encode("utf-16-le")) // 2 > 3900:
        raise RuntimeError("Historical correction too long for single receipt")
    return value


def git(*args, env=None, input_text=None, allow_failure=False):
    p = subprocess.run(["git", *args], cwd=ROOT, env=env, input=input_text,
                       text=True, capture_output=True, timeout=45)
    if p.returncode and not allow_failure:
        raise RuntimeError(f"Git {args[0]} failed ({p.returncode})")
    return p


def remote_head() -> str:
    git("fetch", "--quiet", "origin", "main")
    return git("rev-parse", "FETCH_HEAD").stdout.strip()


def read_ledger(head: str) -> dict:
    if not git("ls-tree", head, "--", LEDGER).stdout.strip():
        return {}
    data = json.loads(git("show", f"{head}:{LEDGER}").stdout)
    if not isinstance(data, dict):
        raise RuntimeError("Historical receipt ledger invalid")
    return data


def transition(expected_attempt: str | None, new: dict) -> bool:
    """Atomic non-force update with isolated index; never overwrite live state."""
    for _ in range(5):
        head = remote_head()
        ledger = read_ledger(head)
        current = ledger.get(KEY)
        if current == new:
            return True
        if expected_attempt is None:
            if current is not None:
                return False
        elif not isinstance(current, dict) or current.get("attempt_id") != expected_attempt or current.get("status") != "attempted":
            raise RuntimeError("Historical receipt changed; refusing overwrite")
        ledger[KEY] = new
        content = json.dumps(ledger, ensure_ascii=False, indent=2) + "\n"
        blob = git("hash-object", "-w", "--stdin", input_text=content).stdout.strip()
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, GIT_INDEX_FILE=str(pathlib.Path(tmp)/"index"))
            git("read-tree", head, env=env)
            git("update-index", "--add", "--cacheinfo", f"100644,{blob},{LEDGER}", env=env)
            tree = git("write-tree", env=env).stdout.strip()
        commit = git("-c", "user.name=github-actions[bot]", "-c",
                     "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                     "commit-tree", tree, "-p", head, "-m",
                     "Record GDPNow historical recovery "+new["status"]).stdout.strip()
        if git("push", "--quiet", "origin", f"{commit}:refs/heads/main", allow_failure=True).returncode == 0:
            if read_ledger(remote_head()).get(KEY) == new:
                return True
    raise RuntimeError("Historical receipt state could not be safely persisted")


def telegram(token: str, method: str, fields: dict) -> dict:
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}",
                                 data=urllib.parse.urlencode(fields).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            result = json.loads(response.read().decode())
        if result.get("ok") is not True:
            raise RuntimeError("Telegram rejected request")
        return result.get("result") or {}
    except Exception as exc:
        raise RuntimeError(f"Telegram {method} response not verified: {type(exc).__name__}") from None


def confirmed_message_id(result: dict, expected_chat: int) -> int:
    mid = result.get("message_id")
    if (result.get("chat") or {}).get("id") != expected_chat or type(mid) is not int or mid <= 0:
        raise RuntimeError("Telegram chat or message receipt mismatch")
    return mid


def main() -> int:
    current = read_ledger(remote_head()).get(KEY)
    if current is not None:
        print("GDPNow historical recovery: "+("confirmed; no duplicate send" if current.get("status") == "confirmed" else "delivery unverified; automatic retry blocked"))
        return 0
    message = render_message()
    # This one-time historical correction retains its existing receipt key.
    # If it has not already been confirmed, use the same PNG quality gate.
    from gdpnow_image_delivery import render, caption, telegram as image_telegram, verify_receipts
    label,thesis,_=rate_signal(ROWS[-1],ROWS[-2])
    snapshot={"latest":ROWS[-1].__dict__,"previous":ROWS[-2].__dict__,
              "commentary_history":[{"date":row.date,"quarter":row.quarter,"gdp":row.gdp,"precision":4} for row in ROWS]}
    report="<b>GDPNow 과거 누락 복구·정정</b>\n<b>"+html.escape(label)+"</b>\n"+html.escape(thesis)+"\n\n"+message
    pages,links=render(report,ROWS[-1].date,prefix="gdpnow_report_historical",snapshot=snapshot,reaction={})
    cap=caption(ROWS[-1].date,links)
    token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    target = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    expected_bot = (os.getenv("EXPECTED_TELEGRAM_BOT_USERNAME") or "").strip().lstrip("@")
    if not token or not target or not expected_bot:
        raise RuntimeError("Historical recovery route missing; no send attempted")
    bot = telegram(token,"getMe",{}).get("username")
    if not isinstance(bot,str) or bot.lower() != expected_bot.lower():
        raise RuntimeError("Historical recovery bot mismatch")
    chat = telegram(token,"getChat",{"chat_id":target})
    canonical = chat.get("id")
    if type(canonical) is not int:
        raise RuntimeError("Historical recovery destination unresolved")
    if target.lstrip("-").isdigit() and int(target) != canonical:
        raise RuntimeError("Historical recovery destination mismatch")
    if target.startswith("@") and str(chat.get("username") or "").lower() != target[1:].lower():
        raise RuntimeError("Historical recovery username mismatch")
    attempt_id = str(os.getenv("GITHUB_RUN_ID") or "")+":"+uuid.uuid4().hex
    attempt = {"status":"attempted","attempt_id":attempt_id,
               "attempted_at_kst":dt.datetime.now(KST).isoformat(timespec="seconds"),
               "run_id":os.getenv("GITHUB_RUN_ID"), "chat_id_verified_before_send":True}
    if not transition(None, attempt):
        print("GDPNow historical recovery already reserved; no send")
        return 0
    media=[{"type":"photo","media":f"attach://page{i}"} for i in range(len(pages))]
    media[0].update(caption=cap,parse_mode="HTML")
    result=image_telegram(token,"sendMediaGroup",{"chat_id":target,"media":json.dumps(media,ensure_ascii=False)},
                          [(f"page{i}",p,"image/png") for i,p in enumerate(pages)])
    ids=verify_receipts(result,canonical,len(pages),"image")
    receipt = dict(attempt,status="confirmed",message_id=ids[0],message_ids=ids,mode="image",chat_id_verified=True,
                   confirmed_at_kst=dt.datetime.now(KST).isoformat(timespec="seconds"))
    OUT.mkdir(exist_ok=True)
    (OUT/"gdpnow_historical_recovery_confirmed.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n")
    if not transition(attempt_id, receipt):
        raise RuntimeError("Historical recovery receipt not persisted; do not resend")
    print("GDPNow historical recovery confirmed; destination verified; state persisted")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
