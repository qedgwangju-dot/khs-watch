#!/usr/bin/env python3
"""GDPNow-only image delivery. No changes to economic calculations or Telegram route.
A durable attempt is recorded before the single Telegram request. Ambiguous
responses are never replayed; verified receipts can restore the ordinary state
without sending again. Rendering failures may fall back BEFORE any send.
"""
from __future__ import annotations
import datetime as dt
import hashlib
import html
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

from gdpnow_history_recovery import git, remote_head
from gdpnow_long_rates_watch import GdpRow, equivalent_gdpnow_observation

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "out"
ALERT = OUT / "gdpnow_long_rates_alert.html"
PENDING = OUT / "gdpnow_long_rates_pending_state.json"
MARKER = OUT / "gdpnow_long_rates_telegram_confirmed.json"
LEDGER = "data/gdpnow_image_delivery_receipts.json"
LIVE = "data/gdpnow_long_rates_state.json"
KST = ZoneInfo("Asia/Seoul")
DECOR = dict.fromkeys(map(ord, "📊⏱🛢🎯📌📈🧭⚠ℹ🗓🔗🟠🔵🟢🔴⚪️"), None)


def stamp():
    return dt.datetime.now(KST).isoformat(timespec="seconds")


class LineParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.links = []
        self.link = None
        self.anchor = []
        self.bold = False

    def handle_starttag(self, tag, attrs):
        if tag == "b":
            self.bold = True
        if tag == "a":
            self.link = dict(attrs).get("href")
            self.anchor = []

    def handle_data(self, data):
        self.parts.append(data)
        if self.link:
            self.anchor.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.link:
            if urllib.parse.urlsplit(self.link).scheme == "https":
                self.links.append(("".join(self.anchor).strip(), self.link))
            self.link = None


def parse_report(report):
    rows, links = [], []
    for raw in report.splitlines():
        p = LineParser()
        p.feed(raw)
        p.close()
        line = "".join(p.parts).translate(DECOR).strip()
        if line and set(line) == {"━"}:
            continue
        if line:
            # Original headings have a bold tag and no bullet.
            heading = p.bold and not line.startswith(("•", "1.", "2.", "3.", "4.", "5.")) and len(line) < 60
            rows.append((line, heading))
        elif rows and rows[-1][0]:
            rows.append(("", False))
        for link in p.links:
            if link not in links:
                links.append(link)
    if not any(line for line, _ in rows):
        raise ValueError("GDPNow report empty")
    return rows, links


def fonts():
    from PIL import ImageFont
    def get(pattern, size):
        raw = subprocess.check_output(
            ["fc-match", "-f", "%{file}\n%{index}\n%{family}\n", pattern],
            text=True, timeout=8).splitlines()
        if len(raw) < 3 or "Noto Sans CJK" not in raw[2]:
            raise RuntimeError("Korean Noto CJK font unavailable")
        return ImageFont.truetype(raw[0], size=size, index=int(raw[1]))
    return get("Noto Sans CJK KR:style=Regular", 36), get("Noto Sans CJK KR:style=Bold", 42), get("Noto Sans CJK KR:style=Bold", 26)


def wrap(text, font, draw, width):
    # Measure rendered glyphs; never truncate a numeric token or a long URL.
    lines, buf = [], ""
    for ch in text:
        candidate = buf + ch
        if buf and draw.textlength(candidate, font=font) > width:
            cut = buf.rfind(" ")
            if cut > 0 and cut >= len(buf) // 2:
                lines.append(buf[:cut])
                buf = buf[cut+1:] + ch
            else:
                lines.append(buf)
                buf = ch
        else:
            buf = candidate
    if buf:
        lines.append(buf)
    return lines


def render(report, date, prefix="gdpnow_report", directory=OUT):
    from PIL import Image, ImageDraw
    rows, links = parse_report(report)
    normal, bold, small = fonts()
    width, max_height = 1200, 2080
    margin, top, bottom = 64, 114, 80
    available = max_height - top - bottom
    dummy = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    pages, page, used = [], [], 0

    def flush():
        nonlocal page, used
        if page:
            pages.append(page)
        page, used = [], 0

    for line, heading in rows:
        if not line:
            if used and used + 22 <= available:
                page.append(("", False, 22))
                used += 22
            continue
        font = bold if heading else normal
        height = 66 if heading else 55
        wrapped = wrap(line, font, dummy, width - margin * 2)
        # Avoid a heading at the bottom with no following context.
        if heading and used and used + len(wrapped)*height + 55 > available:
            flush()
        for part in wrapped:
            if used + height > available:
                flush()
            page.append((part, heading, height))
            used += height
    flush()
    if not pages or len(pages) > 10:
        raise RuntimeError("Report cannot fit a single Telegram photo album without omission")
    directory.mkdir(parents=True, exist_ok=True)
    for old in directory.glob(prefix + "_*.png"):
        old.unlink()
    paths = []
    for i, lines in enumerate(pages, 1):
        h = max(440, top + sum(x[2] for x in lines) + bottom)
        img = Image.new("RGB", (width, h), "#F7F9FC")
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 0, width, 82), fill="#172D48")
        draw.text((margin, 20), "GDPNow · 미국 장기금리", font=small, fill="#FFFFFF")
        label = f"{date}  |  {i}/{len(pages)}"
        draw.text((width-margin, 20), label, font=small, fill="#FFFFFF", anchor="ra")
        y = top
        for line, heading, height in lines:
            if line:
                color = "#152942" if heading else "#25354A"
                if heading and "장기금리 상승 압력" in line:
                    color = "#B45309"
                elif heading and "장기금리 하락 압력" in line:
                    color = "#176A63"
                elif heading and "판단 유" in line:
                    color = "#64748B"
                draw.text((margin, y), line, font=bold if heading else normal, fill=color, anchor="lt")
            y += height
        draw.line((margin, h-54, width-margin, h-54), fill="#CBD5E1", width=2)
        draw.text((margin, h-44), "공식 GDPNow 기반 · 실제 시장 반응과 구분", font=small, fill="#52677E", anchor="lt")
        path = directory / f"{prefix}_{i:02d}.png"
        img.save(path, optimize=True)
        if path.stat().st_size > 10_000_000 or width+h > 10000 or max(width,h)/min(width,h)>20:
            raise RuntimeError("Telegram photo dimensions/size rejected locally")
        paths.append(path)
    return paths, links


def read_json_at(head, path):
    if not git("ls-tree", head, "--", path).stdout.strip():
        return {}
    value = json.loads(git("show", f"{head}:{path}").stdout)
    if not isinstance(value, dict):
        raise RuntimeError("GDPNow delivery/state JSON invalid")
    return value


def equivalent(a, b):
    r = dict(b["latest"])
    r.pop("final_sales", None)
    row = GdpRow(**r)
    v = [getattr(row,k) for k in ("pce","equipment","ipp","nonres","residential")]
    private = sum(v) if all(x is not None for x in v) else None
    return equivalent_gdpnow_observation(a,row,private)


def lookup(ledger, state):
    matches = [(k,v) for k,v in ledger.items()
               if isinstance(v,dict) and isinstance(v.get("observation"),dict)
               and equivalent(v["observation"],state)]
    if len(matches) > 1:
        raise RuntimeError("Multiple matching GDPNow delivery records; manual review required")
    return matches[0] if matches else (None,None)


def transition(key, old, new):
    """Non-force atomic isolated-index update; no writes to other watch lanes."""
    for _ in range(5):
        head = remote_head()
        ledger = read_json_at(head, LEDGER)
        current = ledger.get(key)
        if current == new:
            return
        if current != old:
            raise RuntimeError("GDPNow delivery record changed; refusing overwrite")
        if old is None:
            if lookup(ledger,new["observation"])[1] is not None:
                raise RuntimeError("Equivalent GDPNow delivery already recorded")
            live = read_json_at(head,LIVE)
            if live.get("observation_key") and (
                equivalent(live,new["observation"]) or
                str(live.get("latest",{}).get("date","")) > new["observation"]["latest"]["date"]
            ):
                raise RuntimeError("GDPNow live state already confirmed or newer; refusing replay")
        ledger[key] = new
        value = json.dumps(ledger, ensure_ascii=False, indent=2) + "\n"
        blob = git("hash-object","-w","--stdin",input_text=value).stdout.strip()
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ,GIT_INDEX_FILE=str(pathlib.Path(tmp)/"index"))
            git("read-tree",head,env=env)
            git("update-index","--add","--cacheinfo",f"100644,{blob},{LEDGER}",env=env)
            tree = git("write-tree",env=env).stdout.strip()
        commit = git("-c","user.name=github-actions[bot]","-c",
                     "user.email=41898282+github-actions[bot]@users.noreply.github.com",
                     "commit-tree",tree,"-p",head,"-m",
                     "Record GDPNow image delivery "+new["status"]).stdout.strip()
        if git("push","--quiet","origin",f"{commit}:refs/heads/main",allow_failure=True).returncode == 0:
            if read_json_at(remote_head(),LEDGER).get(key) == new:
                return
    raise RuntimeError("GDPNow image delivery record could not be persisted")


class Rejected(RuntimeError):
    """Telegram explicitly rejected the entire request; not an uncertain send."""


def telegram(token, method, fields, files=()):
    if files:
        boundary = "gdpnow-" + uuid.uuid4().hex
        chunks = []
        for name,value in fields.items():
            chunks.extend([f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n".encode(),
                           str(value).encode("utf-8"),b"\r\n"])
        for name,path,mime in files:
            chunks.extend([f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"{path.name}\"\r\nContent-Type: {mime}\r\n\r\n".encode(),
                           path.read_bytes(),b"\r\n"])
        chunks.append(f"--{boundary}--\r\n".encode())
        data = b"".join(chunks)
        headers = {"Content-Type":"multipart/form-data; boundary="+boundary}
    else:
        data = urllib.parse.urlencode(fields).encode("utf-8")
        headers = {}
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}",
                                 data=data,headers=headers,method="POST")
    try:
        with urllib.request.urlopen(req,timeout=35) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {}
        if exc.code in (400,401,403,404,413,429) and payload.get("ok") is False:
            raise Rejected(f"Telegram {method} explicitly rejected ({exc.code})") from None
        raise RuntimeError(f"Telegram {method} response unverified (HTTP {exc.code})") from None
    except Exception as exc:
        raise RuntimeError(f"Telegram {method} response unverified: {type(exc).__name__}") from None
    if result.get("ok") is not True:
        raise RuntimeError(f"Telegram {method} response unverified")
    return result.get("result")


def verify_receipts(result, expected_chat, count, mode):
    messages = result if isinstance(result,list) else [result]
    if len(messages) != count:
        raise RuntimeError("Telegram receipt count mismatch; no automatic replay")
    ids = []
    for receipt in messages:
        if not isinstance(receipt,dict):
            raise RuntimeError("Telegram receipt malformed")
        mid = receipt.get("message_id")
        if (receipt.get("chat") or {}).get("id") != expected_chat or type(mid) is not int or mid <= 0:
            raise RuntimeError("Telegram destination/message receipt mismatch")
        if mode=="image" and not receipt.get("photo"):
            raise RuntimeError("Telegram receipt lacks photo")
        if mode=="document" and not receipt.get("document"):
            raise RuntimeError("Telegram receipt lacks document")
        ids.append(mid)
    if len(set(ids)) != len(ids):
        raise RuntimeError("Telegram returned duplicate message IDs")
    return ids


def caption(date, links):
    text = f"<b>미국 GDPNow·장기금리 | {html.escape(date)}</b>\n공식 출처: "
    text += " · ".join(f'<a href="{html.escape(url,quote=True)}">{html.escape(name)}</a>' for name,url in links)
    # Telegram counts visible UTF-16 text after parsing; source names are short.
    visible = f"미국 GDPNow·장기금리 | {date}\n공식 출처: " + " · ".join(name for name,_ in links)
    if len(visible.encode("utf-16-le"))//2 > 1024:
        raise RuntimeError("Caption exceeds Telegram limit")
    return text


def write_marker(entry):
    OUT.mkdir(exist_ok=True)
    marker = {
        "telegram_delivery_confirmed":True,"chat_id_verified":True,
        "lane":"gdpnow_long_rates","message_ids":entry["message_ids"],
        "delivery_mode":entry["mode"],"confirmed_at_kst":entry["confirmed_at_kst"],
        "observation_key":entry["observation"]["observation_key"],
    }
    MARKER.write_text(json.dumps(marker,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def main():
    if os.getenv("GITHUB_REF") != "refs/heads/main":
        raise RuntimeError("GDPNow production sender restricted to main")
    if not ALERT.exists():
        return 0
    if MARKER.exists():
        MARKER.unlink()
    state = json.loads(PENDING.read_text(encoding="utf-8"))
    report = ALERT.read_text(encoding="utf-8")
    date = state["latest"]["date"]
    ledger = read_json_at(remote_head(),LEDGER)
    key, old = lookup(ledger,state)
    if old and old.get("status") == "confirmed":
        write_marker(old)
        print("GDPNow confirmed receipt restored; no duplicate send")
        return 0
    if old and old.get("status") != "rejected":
        raise RuntimeError("Prior GDPNow delivery unverified; automatic replay blocked")
    if key is None:
        key = state["observation_key"]+"|"+hashlib.sha256(
            json.dumps({k:v for k,v in state["latest"].items() if k not in ("release",)},sort_keys=True).encode()
        ).hexdigest()[:20]
    rows, links = parse_report(report)
    mode, paths = "image", []
    try:
        if os.getenv("IMAGE_READY") != "yes":
            raise RuntimeError("Image dependency/preflight unavailable")
        paths, links = render(report,date)
        cap = caption(date,links)
    except Exception as exc:
        # No Telegram send has been attempted. Keep every line and source.
        print(f"::warning::GDPNow image rendering unavailable ({type(exc).__name__}); one safe text fallback")
        plain = "[GDPNow 이미지 생성 실패 — 원문 대체 보고]\n" + "\n".join(x for x,_ in rows)
        plain += "\n" + "\n".join(f"{label}: {url}" for label,url in links)
        mode = "text" if len(plain.encode("utf-16-le"))//2 <= 3900 else "document"
        if mode == "document":
            doc = OUT/"gdpnow_report_fallback.txt"
            doc.write_text(plain,encoding="utf-8")
    token=(os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    target=(os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    expected=(os.getenv("EXPECTED_TELEGRAM_BOT_USERNAME") or "").strip().lstrip("@")
    if not token or not target or not expected:
        raise RuntimeError("Dedicated GDPNow Telegram route missing")
    identity = telegram(token,"getMe",{})
    if str(identity.get("username","")).lower() != expected.lower():
        raise RuntimeError("Wrong GDPNow Telegram bot")
    chat = telegram(token,"getChat",{"chat_id":target})
    canonical = chat.get("id")
    if type(canonical) is not int:
        raise RuntimeError("GDPNow destination unresolved")
    if target.lstrip("-").isdigit():
        if int(target)!=canonical:
            raise RuntimeError("GDPNow chat mismatch")
    elif target.startswith("@"):
        if str(chat.get("username","")).lower()!=target[1:].lower():
            raise RuntimeError("GDPNow destination username mismatch")
    else:
        raise RuntimeError("Unsupported GDPNow destination")
    attempt = {"status":"attempted","observation":state,"attempt_id":uuid.uuid4().hex,
               "run_id":os.getenv("GITHUB_RUN_ID"),"attempted_at_kst":stamp(),
               "mode":mode,"expected_count":len(paths) if mode=="image" else 1,
               "chat_id_verified_before_send":True}
    transition(key,old,attempt)
    try:
        if mode == "image" and len(paths)==1:
            result=telegram(token,"sendPhoto",{"chat_id":target,"caption":cap,"parse_mode":"HTML"},
                            [("photo",paths[0],"image/png")])
        elif mode == "image":
            media=[{"type":"photo","media":f"attach://page{i}"} for i in range(len(paths))]
            media[0].update(caption=cap,parse_mode="HTML")
            result=telegram(token,"sendMediaGroup",{"chat_id":target,"media":json.dumps(media,ensure_ascii=False)},
                            [(f"page{i}",p,"image/png") for i,p in enumerate(paths)])
        elif mode == "text":
            result=telegram(token,"sendMessage",{"chat_id":target,"text":plain,"disable_web_page_preview":"true"})
        else:
            result=telegram(token,"sendDocument",{"chat_id":target,"caption":"GDPNow 이미지 생성 실패 — 전체 원문 보고"},
                            [("document",doc,"text/plain")])
    except Rejected:
        transition(key,attempt,dict(attempt,status="rejected",rejected_at_kst=stamp()))
        raise
    ids=verify_receipts(result,canonical,attempt["expected_count"],mode)
    confirmed=dict(attempt,status="confirmed",message_ids=ids,chat_id_verified=True,confirmed_at_kst=stamp())
    write_marker(confirmed)
    transition(key,attempt,confirmed)
    print(f"GDPNow delivery confirmed: mode={mode}, messages={len(ids)}, destination verified, receipt persisted")
    return 0


def self_test():
    from gdpnow_history_recovery import render_message
    from PIL import Image
    from unittest.mock import patch
    sample = render_message()
    rows, links = parse_report(sample)
    assert "3.1036%" in "\n".join(x for x,_ in rows) and links
    paths, links = render(sample,"검증용",prefix="gdpnow_report_preview")
    assert paths and len(paths)<=10 and all(Image.open(p).width==1200 for p in paths)
    assert "https://" in caption("검증용",links)
    with tempfile.TemporaryDirectory() as tmp:
        pages,_=render("<b>긴 보고서 검증</b>\n"+("• 한글 숫자 1.6079% "+("누락 없이 " * 15)+"\n")*30,"검증용",directory=pathlib.Path(tmp))
        assert 2<=len(pages)<=10
    assert verify_receipts({"chat":{"id":-1},"message_id":42,"photo":[{}]},-1,1,"image")==[42]
    for bad in ({"chat":{"id":-2},"message_id":42,"photo":[{}]},
                {"chat":{"id":-1},"message_id":42},
                {"chat":{"id":-1},"message_id":0,"photo":[{}]}):
        try:
            verify_receipts(bad,-1,1,"image")
        except RuntimeError:
            pass
        else:
            raise AssertionError("Invalid receipt accepted")
    state={"observation_key":"2026-12-08|1.6079|0.4414","latest":{
        "date":"2026-12-08","release":"fixture","gdp":1.6079,"cipi":.4414,
        "pce":1.6824,"equipment":1.1915,"ipp":.4651,"nonres":.1805,
        "residential":-.2711,"govt":.2484,"net_exports":-2.3302,"quarter":"2026-Q4"}}
    entry={"status":"attempted","observation":state}
    assert lookup({"k":entry},state)==("k",entry)
    altered=json.loads(json.dumps(state))
    altered["latest"]["pce"]+=.2
    assert lookup({"k":entry},altered)==(None,None)
    # Simulate ambiguous and confirmed ledger paths; no network send permitted.
    with tempfile.TemporaryDirectory() as tmp:
        p=pathlib.Path(tmp)
        (p/"a").write_text(sample,encoding="utf-8")
        (p/"s").write_text(json.dumps(state),encoding="utf-8")
        with patch(__name__+".ALERT",p/"a"),patch(__name__+".PENDING",p/"s"),patch(__name__+".MARKER",p/"m"),patch.dict(os.environ,{"GITHUB_REF":"refs/heads/main"}),patch(__name__+".remote_head",return_value="fixture"),patch(__name__+".read_json_at",return_value={"k":entry}),patch(__name__+".telegram",side_effect=AssertionError("Network forbidden")):
            try:
                main()
            except RuntimeError as exc:
                assert "unverified" in str(exc)
            else:
                raise AssertionError("Ambiguous attempt was not blocked")
        done=dict(entry,status="confirmed",mode="image",message_ids=[42],confirmed_at_kst=stamp())
        with patch(__name__+".ALERT",p/"a"),patch(__name__+".PENDING",p/"s"),patch(__name__+".MARKER",p/"m"),patch.dict(os.environ,{"GITHUB_REF":"refs/heads/main"}),patch(__name__+".remote_head",return_value="fixture"),patch(__name__+".read_json_at",return_value={"k":done}),patch(__name__+".telegram",side_effect=AssertionError("Network forbidden")):
            assert main()==0 and json.loads((p/"m").read_text())["message_ids"]==[42]
    print("GDPNow image regression passed: Korean rendering, pagination, source links, receipt validation, economic identity, ambiguous replay block, confirmed receipt restore (no sends)")


if __name__=="__main__":
    if sys.argv[1:]==["--self-test"]:
        self_test()
    elif len(sys.argv)==1:
        raise SystemExit(main())
    else:
        raise SystemExit("Unsupported GDPNow image command")
