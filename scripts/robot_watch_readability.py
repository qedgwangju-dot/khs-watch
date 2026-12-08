#!/usr/bin/env python3
"""Readability-only final presentation pass for the ROBOTIS Telegram watcher.

Preserve every fact, qualification, number, source link, event identity and
the existing delivery grouping. Never truncate an article or write state.
Use only the existing sender's HTML format and safe length limit.
"""
from __future__ import annotations
import html
import json
import re
from robot_watch_delivery import _ARTICLE, _html_links, build_chunks, DeliveryError

FIELD=re.compile(r"^(?P<label>💡 <b>(?:핵심|확인된 내용)</b>|⚠️ <b>체크</b>|<b>(?:추적 기준|확인)</b>|📦 <b>부품 물량 환산</b>)(?:[ \t]+(?P<body>.*))?$")
CIRCLED="①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
NUM=re.compile(r"(?<![\w.,])(?:[+-]?\d{1,3}(?:,\d{3})+|[+-]?\d+(?:\.\d+)?)(?:\s*(?:%p|%|만대|천대|대|개소|개|GWh|MWh|GW|MW|억원|조원|배))(?![\w%])")
KT_KEY="2a14ce1a46904db58584e1e54c737a658e65a2248abdd583887752740855ad25"
KT_GROUP="korea_airan_physical_ai_projects"
KT_GENERIC="국내 AI-RAN 엔비디아 AI-RAN, Physical AI 현장 실증·배치 확대"
KT_TITLE="국내 AI-RAN KT·엔비디아 3개 분야 연구개발 협력, 2027년 국사 GPU 실증 추진"

def visible(text):
    return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>","",text))).strip()

def breakpoints(text, comma=False):
    """Return text slices at existing whitespace only, outside paired signs.

    Do not split decimal numbers, ticker codes, ranges, dates, comma-
    separated digits or explanatory parentheses. Circled item markers are
    natural boundaries. A long clause with no safe boundary is left intact
    for Telegram's own line wrapping.
    """
    parts=[]; start=0; depth=0
    for i,ch in enumerate(text):
        if ch in "([{（【":depth+=1
        elif ch in ")]}）】" and depth:depth-=1
        if not ch.isspace() or depth or i<=start:continue
        if i+1>=len(text) or text[i+1].isspace():continue
        prior=text[i-1]
        following=text[i+1]
        safe=prior in ".;!?。！？" or following in CIRCLED or following=="■"
        if comma:safe=prior in ",，"
        # Decimal or thousands separators never have whitespace inside.
        # Do not break an ordinal such as '1. ' by itself.
        if prior=="." and re.fullmatch(r"\s*\d+\.",text[start:i]):safe=False
        if safe:
            fragment=text[start:i].strip()
            if fragment:parts.append(fragment)
            start=i+1
    fragment=text[start:].strip()
    if fragment:parts.append(fragment)
    return parts

def escape_line(text,level):
    if level<2:return html.escape(text,quote=False)
    # Bold a limited number of meaningful amounts, not dates or model codes.
    result=[];last=0
    for m in NUM.finditer(text):
        result.append(html.escape(text[last:m.start()],quote=False))
        result.append("<b>"+html.escape(m.group(),quote=False)+"</b>")
        last=m.end()
    result.append(html.escape(text[last:],quote=False))
    return "".join(result)

def format_plain(raw,level):
    if not raw.strip() or "<" in raw or ">" in raw:return [raw]
    text=html.unescape(raw.strip())
    if len(text)<80 and not text.startswith("■") and not any(c in text for c in CIRCLED):
        return [raw]
    result=[]
    # Promote existing section labels, never invent or delete a fact.
    # Only recognize a colon in the short initial heading.
    if text.startswith("■"):
        m=re.match(r"^(■ [^:：.!?]{1,66}[:：])\s+(.+)$",text)
        if m:
            label=m.group(1)
            label=html.escape(label,quote=False)
            result.append("<b>"+label+"</b>" if level>=1 else label)
            text=m.group(2)
    clauses=breakpoints(text)
    for clause in clauses:
        # Lists in long sentences are made scannable without splitting
        # inside numerical groups or parenthetical qualifiers.
        sub=breakpoints(clause,comma=True) if len(clause)>78 else [clause]
        if not sub:continue
        result.extend(escape_line(s,level) for s in sub)
    return result or [raw]

def restore_title(block,event):
    # Earlier legacy finalization overwrote this precise KT event headline
    # with a generic stage label. Restore the already selected event's
    # actual title only when both its identity and the known old heading
    # match. This is not a new milestone or an alteration of body facts.
    if event.get("key")!=KT_KEY or event.get("group")!=KT_GROUP:return block
    if not all(x in str(event.get("title","")) for x in ("KT·엔비디아","3개 분야","2027년","GPU 실증")):return block
    old=r"(?m)^(<b>\d+\.\s+)"+re.escape(KT_GENERIC)+r"(</b>)$"
    return re.sub(old,lambda m:m.group(1)+KT_TITLE+m.group(2),block,count=1)

def format_block(block,level):
    out=[]; active=False
    for line in block.splitlines(keepends=False):
        m=FIELD.fullmatch(line)
        if m:
            active=True;body=m.group("body") or ""
            if body and (len(html.unescape(body))>=80 or body.startswith("■") or any(c in body for c in CIRCLED)):
                out.append(m.group("label"))
                out.extend(format_plain(body,level))
            else:out.append(line)
            continue
        if not line.strip():
            out.append(line);continue
        # Metadata, source links, separators, and other structured blocks
        # are not prose and retain their exact HTML.
        if line.lstrip().startswith(("<","─","━","📎","📌","🔗")):
            active=False;out.append(line);continue
        if active:
            if level>=1 and line.startswith("■") and out and out[-1].strip() and not FIELD.fullmatch(out[-1]):
                out.append("")
            out.extend(format_plain(line,level))
        else:out.append(line)
    result="\n".join(out)
    if block.endswith("\n"):result+="\n"
    return result

def blocks(text,pending):
    matches=list(_ARTICLE.finditer(text))
    if not matches:return text,[]
    by_link={x["link"]:x for x in pending.get("last_selected_events",[])}
    rows=[]
    for i,m in enumerate(matches):
        end=matches[i+1].start() if i+1<len(matches) else len(text)
        block=text[m.start():end]
        found=[by_link[u] for u in _html_links(block) if u in by_link]
        if len(found)!=1:raise DeliveryError("Readability article mapping differs")
        rows.append((block,found[0]))
    return text[:matches[0].start()],rows

def _grouping(chunks):
    return [tuple(c["event_keys"]) for c in chunks]

def format_alert(original,pending):
    """Use progressive presentation fallbacks; never sacrifice content."""
    if not original.strip():return original,"empty"
    try:
        old_chunks=build_chunks(original,pending)
        prefix,rows=blocks(original,pending)
        corrected=[restore_title(block,event) for block,event in rows]
        reference=prefix+"".join(corrected)
        expected=visible(reference)
        old_links=_html_links(original)
        for level in (2,1,0):
            candidate=prefix+"".join(format_block(block,level) for block in corrected)
            if visible(candidate)!=expected or _html_links(candidate)!=old_links:continue
            try:
                new_chunks=build_chunks(candidate,pending)
            except DeliveryError:continue
            if _grouping(new_chunks)!=_grouping(old_chunks):continue
            return candidate,"formatted" if candidate!=original else "unchanged"
        # If the length budget is unusually tight, retain the original
        # valid alert rather than omitting facts or changing its recipients,
        # number of messages or confirmation mapping.
        return original,"safe_original"
    except (DeliveryError,KeyError,ValueError,TypeError):
        # The existing delivery guard still rejects any invalid original.
        return original,"original_validation_deferred"

def apply(base):
    if not base.ALERT_PATH.exists() or not base.PENDING_PATH.exists():return
    original=base.ALERT_PATH.read_text(encoding="utf-8")
    if not original.strip():return
    pending=json.loads(base.PENDING_PATH.read_text(encoding="utf-8"))
    revised,outcome=format_alert(original,pending)
    if revised!=original:base.ALERT_PATH.write_text(revised,encoding="utf-8")
    print("ROBOTIS readability: "+outcome+"; facts, links and delivery grouping preserved",flush=True)
