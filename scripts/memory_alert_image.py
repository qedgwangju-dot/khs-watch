"""Image delivery for the main memory watcher only.

No collection, event detection or durable delivery keys are changed here.
The combined guarded HTML remains the existing semantic-deduplication input.
All images are rendered before any Telegram request. Source/routing/render
failure can fall back to legacy text before sending, never after an uncertain
network request.
"""
from __future__ import annotations

import hashlib
import html
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request
import uuid
from html.parser import HTMLParser

OUT = pathlib.Path("out")
MAIN = OUT / "memory_spot_cycle_watch_telegram.txt"
SNAPSHOT = OUT / "memory_alert_image_source.txt"
ROUTE = OUT / "memory_alert_image_route.json"
ATTEMPTS = OUT / "memory_alert_image_delivery_attempts.json"
BREAK = "<<<TELEGRAM_MESSAGE_BREAK>>>"
BOUNDARY = "__MEMORY_IMAGE_ROUTING_BOUNDARY_6b32ea__"
FONT_REGULAR = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FONT_BOLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
WIDTH, MAX_HEIGHT = 1200, 1860
PAD, TOP, FOOT = 56, 176, 82


def digest(value):
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()


def snapshot(main=MAIN, dest=SNAPSHOT):
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(main.read_text(encoding="utf-8") if main.exists() else "", encoding="utf-8")


def split_guarded(raw, primary, enforce):
    """Verify producer boundary and preserve EXACT legacy guarded combined body.

    Other watchers use append-only writes. The marker is used in a temporary
    string, never transmitted, and removed before comparing canonical content.
    """
    canonical = enforce(raw)
    primary = primary.strip()
    if not primary:
        return canonical, "", canonical.strip(), "text_only"
    if raw.strip() == primary:
        return canonical, canonical.strip(), "", "image_only"
    if (not raw.startswith(primary) or not raw[len(primary):].startswith("\n")
            or BOUNDARY in raw):
        return canonical, "", canonical.strip(), "boundary_fallback_text"
    boundary = len(primary) + 1
    marked = raw[:boundary] + BOUNDARY + "\n" + raw[boundary:]
    checked = enforce(marked)
    delim = BOUNDARY + "\n"
    if checked.count(delim) != 1:
        return canonical, "", canonical.strip(), "boundary_fallback_text"
    first, rest = checked.split(delim, 1)
    if first + rest != canonical:
        return canonical, "", canonical.strip(), "boundary_fallback_text"
    # The final combined FX guard may append a common basis line at the end.
    # Keep that line unchanged in the other watchers' text and repeat ONLY
    # that metadata in the memory image if its own section lacks the basis.
    image = first.strip()
    fx = [x for x in rest.splitlines() if x.startswith("환율 기준:")]
    for line in fx:
        if line not in image.splitlines():
            image += "\n" + line
    return canonical, image, rest.strip(), "mixed"


def prepare(main=MAIN, source=SNAPSHOT, route=ROUTE, enforce=None):
    if not main.exists():
        return
    if enforce is None:
        from currency_krw_guard import enforce_text
        enforce = enforce_text
    raw = main.read_text(encoding="utf-8")
    primary = source.read_text(encoding="utf-8") if source.exists() else ""
    canonical, image, other, mode = split_guarded(raw, primary, enforce)
    main.write_text(canonical, encoding="utf-8")
    route.write_text(json.dumps({"digest": digest(canonical), "image_html": image,
                                 "other_html": other, "route": mode},
                                ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print("memory_image_route_prepared="+mode)


def split_message(value, limit=3900):
    # Existing text split semantics, unchanged for the non-memory watchers.
    chunks = []
    for segment in value.split(BREAK):
        current = ""
        for line in segment.strip().splitlines():
            candidate = line if not current else current + "\n" + line
            if len(candidate) <= limit:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                current = line
        if current:
            chunks.append(current)
    return chunks


class LineParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.links = [], []
        self.anchor = None
        self.anchor_parts = []
        self.bold = False

    def handle_starttag(self, tag, attrs):
        if tag in ("b", "strong"):
            self.bold = True
        if tag == "a":
            href = dict(attrs).get("href") or ""
            u = urllib.parse.urlparse(href)
            if u.scheme not in ("http","https") or not u.hostname:
                raise ValueError("unsupported_source_link")
            self.anchor, self.anchor_parts = href, []
        elif tag == "br":
            self.handle_data(" ")
        elif tag not in ("b","strong","i","em","u","ins","s","strike","del","code",
                         "pre","blockquote","span","tg-spoiler","tg-emoji"):
            raise ValueError("unsupported_telegram_html:"+tag)

    def handle_data(self, data):
        self.parts.append(data)
        if self.anchor:
            self.anchor_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor:
            label = "".join(self.anchor_parts).strip() or "원문"
            self.links.append((label,self.anchor))
            self.anchor = None

    def finish(self):
        if self.anchor:
            raise ValueError("unterminated_link")
        plain = "".join(self.parts)
        known = {u for _,u in self.links}
        for url in re.findall(r'https?://[^\s<>"\']+',plain):
            url = url.rstrip(".,;)]")
            if url and url not in known:
                self.links.append(("원문",url))
                known.add(url)
        return plain, self.links, self.bold


def parsed_lines(value):
    for segment in value.split(BREAK):
        if not segment.strip():
            continue
        for raw in segment.strip().splitlines():
            parser = LineParser()
            parser.feed(raw)
            parser.close()
            plain, links, bold = parser.finish()
            stripped = plain.strip()
            is_title = (stripped.startswith("[") and stripped.endswith("]"))
            is_section = (bold and len(stripped)<=100) or stripped.startswith("■")
            yield plain, links, "title" if is_title else "section" if is_section else "body"
        yield None, [], "break"


def _fonts():
    from PIL import ImageFont
    for path in (FONT_REGULAR,FONT_BOLD):
        if not pathlib.Path(path).is_file():
            raise FileNotFoundError("Korean Noto CJK font missing")
    return {"title":ImageFont.truetype(FONT_BOLD,43,index=1),
            "section":ImageFont.truetype(FONT_BOLD,36,index=1),
            "body":ImageFont.truetype(FONT_REGULAR,32,index=1),
            "small":ImageFont.truetype(FONT_REGULAR,25,index=1),
            "header":ImageFont.truetype(FONT_BOLD,40,index=1)}


def _wrap(draw, text, font, width):
    """Wrap by measured pixel widths, preserving every character and space."""
    if not text:
        return [""]
    result, current = [], ""
    # Korean has no mandatory word spaces; split on whitespace/words and
    # split long tokens (including source URLs) by individual characters.
    for token in re.findall(r"\s+|\S+", text):
        if draw.textlength(current+token,font=font)<=width:
            current+=token
            continue
        if current:
            result.append(current)
            current=""
        if draw.textlength(token,font=font)<=width:
            current=token
        else:
            for ch in token:
                if current and draw.textlength(current+ch,font=font)>width:
                    result.append(current)
                    current=""
                current+=ch
    if current:
        result.append(current)
    return result


def _caption(links, page, count):
    unique = {}
    for label,url in links:
        unique.setdefault(url,label)
    result = [f"메모리·GPU 수급 보고서 {page}/{count}"]
    visible = result[0]
    for url,label in unique.items():
        label = label.strip().replace("\n"," ")[:60] or "원문"
        result.append(f'<a href="{html.escape(url,quote=True)}">{html.escape(label)}</a>')
        visible += "\n"+label
    if len(visible.encode("utf-16-le"))//2>950:
        raise ValueError("source_caption_too_long")
    return "\n".join(result)


def render_pages(value, out=OUT):
    from PIL import Image, ImageDraw
    fonts = _fonts()
    measure = ImageDraw.Draw(Image.new("RGB",(WIDTH,10)))
    pages, blocks, links, height = [], [], [], TOP
    gpu_index = False

    def finish():
        nonlocal blocks,links,height
        if blocks:
            pages.append((blocks,links,height))
        blocks,links,height=[],[],TOP

    def add(block, newlinks, cost):
        nonlocal height
        prospective = {u for _,u in links+newlinks}
        if blocks and (height+cost+FOOT>MAX_HEIGHT or len(prospective)>10):
            finish()
        if height+cost+FOOT>MAX_HEIGHT or len({u for _,u in newlinks})>10:
            raise ValueError("oversized_page_block")
        blocks.append(block)
        links.extend(newlinks)
        height+=cost

    for plain, source_links, kind in parsed_lines(value):
        if plain is None:
            finish()
            gpu_index=False
            continue
        if kind=="title":
            gpu_index = "GPU 실제 임대 거래지수" in plain
        if not plain.strip():
            if blocks:
                add(("blank","",0),[],16)
            continue
        font=fonts[kind]
        step={"title":67,"section":58,"body":49}[kind]
        # Every input line is retained (only Telegram formatting is removed).
        wrapped=_wrap(measure,plain,font,WIDTH-2*PAD-20)
        for n,line in enumerate(wrapped):
            add((kind,line,step),source_links if n==len(wrapped)-1 else [],step)
        # Small chart ONLY for an explicitly labelled 30-day GPU index row.
        # Keep the full original row (including FX) above the chart.
        if gpu_index:
            m=re.fullmatch(r"\s*•\s*(H100 SXM|H200|B200|B300):.+?/\s*([+\-−]?\d+(?:\.\d+)?)%\s*/\s*([+\-−]?\d+(?:\.\d+)?)%\s*",plain)
            if m:
                v=float(m.group(3).replace("−","-"))
                add(("bar",v,54),[],54)
    finish()
    if not pages:
        raise ValueError("empty_image_report")
    out.mkdir(parents=True,exist_ok=True)
    result=[]
    for i,(blocks,links,height) in enumerate(pages,1):
        canvas=Image.new("RGB",(WIDTH,max(410,height+FOOT)),"#F3F6FA")
        d=ImageDraw.Draw(canvas)
        d.rectangle((0,0,WIDTH,132),fill="#142C49")
        d.text((PAD,22),"메모리·GPU 수급 변화",font=fonts["header"],fill="#FFFFFF")
        d.text((PAD,83),"검증된 원문 기반 · 이미지 보고서",font=fonts["small"],fill="#D5E2EF")
        y=TOP
        for kind,value,step in blocks:
            if kind=="blank":
                y+=16
                continue
            if kind=="bar":
                center=WIDTH//2
                length=min(abs(value),50)/50*340
                d.line((center-340,y+22,center+340,y+22),fill="#C8D2DE",width=2)
                d.line((center,y+7,center,y+38),fill="#8798AB",width=2)
                color="#15803D" if value>=0 else "#C52E3C"
                if length>0:
                    d.rectangle((min(center,center+(-length if value<0 else length)),y+12,
                                 max(center,center+(-length if value<0 else length)),y+32),fill=color)
                d.text((PAD,y+2),f"30일 {value:+.1f}%",font=fonts["small"],fill=color)
                if abs(value)>50:
                    d.text((WIDTH-PAD-110,y+4),"50%+ 축",font=fonts["small"],fill="#475569")
                y+=step
                continue
            if kind in ("title","section"):
                d.rounded_rectangle((PAD-15,y+2,WIDTH-PAD+15,y+step-5),radius=9,
                                    fill="#DDE8F4" if kind=="title" else "#E7EEF6")
            font=fonts[kind]
            x=PAD
            # Sign colors describe the reported number, not a recommendation.
            for part in re.split(r"([+\-−]\d+(?:\.\d+)?(?:~[+\-−]?\d+(?:\.\d+)?)?%)",value):
                if not part:
                    continue
                color="#142C49" if kind!="body" else "#26374A"
                if re.fullmatch(r"[+\-−]\d+(?:\.\d+)?(?:~[+\-−]?\d+(?:\.\d+)?)?%",part):
                    color="#15803D" if part.startswith("+") else "#C52E3C"
                d.text((x,y+4),part,font=font,fill=color)
                x+=d.textlength(part,font=font)
            y+=step
        footer=canvas.height-FOOT+10
        d.line((PAD,footer,WIDTH-PAD,footer),fill="#CBD5E1",width=2)
        d.text((PAD,footer+10),"원문 링크는 사진 설명란 · 수치/검증 구분은 원문 유지",font=fonts["small"],fill="#475569")
        d.text((WIDTH-PAD-90,footer+10),f"{i}/{len(pages)}",font=fonts["small"],fill="#475569")
        path=out/f"memory_alert_image_page_{i:03d}.png"
        canvas.save(path,format="PNG",optimize=True)
        if path.stat().st_size>=9_500_000 or canvas.width+canvas.height>10000 or canvas.height/canvas.width>20:
            raise ValueError("telegram_photo_limits")
        result.append({"path":str(path),"caption":_caption(links,i,len(pages))})
    return result


def build_plan(text, out=OUT, renderer=None):
    """Prepare every photo before send. A failure BEFORE send can use legacy text."""
    out=pathlib.Path(out)
    renderer=renderer or render_pages
    def legacy(reason):
        print("memory_image_delivery_route="+reason)
        return [{"kind":"text","text":x} for x in split_message(text)]
    try:
        route=json.loads((out/ROUTE.name).read_text(encoding="utf-8"))
        if route.get("digest")!=digest(text):
            return legacy("digest_mismatch_text_fallback")
        primary=route.get("image_html","")
        if not primary:
            return legacy(route.get("route","text_only"))
        photos=renderer(primary,out)
        if not photos:
            raise ValueError("no_photos")
        # Each 2-10 photo batch is a single API request. One photo uses sendPhoto.
        plan=[{"kind":"photo","pages":photos[i:i+10]} for i in range(0,len(photos),10)]
        plan.extend({"kind":"text","text":x} for x in split_message(route.get("other_html","")))
        print(f"memory_image_delivery_route=image:{len(photos)}:text:{sum(x['kind']=='text' for x in plan)}")
        return plan
    except Exception as exc:
        return legacy("pre_send_render_failure_text_fallback:"+type(exc).__name__)


def make_request(token, chat_id, item):
    """Build upload without contacting Telegram; safe to test without credentials."""
    base=f"https://api.telegram.org/bot{token}/"
    if item["kind"]=="text":
        fields={"chat_id":chat_id,"text":item["text"],"parse_mode":"HTML","disable_web_page_preview":"true"}
        return urllib.request.Request(base+"sendMessage",data=urllib.parse.urlencode(fields).encode(),method="POST")
    pages=item["pages"]
    if not 1<=len(pages)<=10:
        raise ValueError("invalid_album_size")
    boundary="memory"+uuid.uuid4().hex
    parts=[]
    def field(name,value):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8"))
    def attachment(name,p):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="report.png"\r\nContent-Type: image/png\r\n\r\n'.encode())
        parts.append(pathlib.Path(p).read_bytes())
        parts.append(b"\r\n")
    field("chat_id",chat_id)
    if len(pages)==1:
        method="sendPhoto"
        field("caption",pages[0]["caption"])
        field("parse_mode","HTML")
        attachment("photo",pages[0]["path"])
    else:
        method="sendMediaGroup"
        media=[{"type":"photo","media":f"attach://p{i}","caption":p["caption"],"parse_mode":"HTML"} for i,p in enumerate(pages)]
        field("media",json.dumps(media,ensure_ascii=False))
        for i,p in enumerate(pages):
            attachment(f"p{i}",p["path"])
    parts.append(f"--{boundary}--\r\n".encode())
    return urllib.request.Request(base+method,data=b"".join(parts),
                                  headers={"Content-Type":"multipart/form-data; boundary="+boundary},method="POST")


def validate_response(response, item, chat_id, expected_chat_id=None):
    """Do not confirm an image from a successful HTTP status alone."""
    if not response.get("ok"):
        raise RuntimeError("telegram_ok_false")
    photo=item["kind"]=="photo"
    expected=len(item["pages"]) if photo else 1
    raw=response.get("result")
    messages=raw if isinstance(raw,list) else [raw]
    if len(messages)!=expected:
        raise RuntimeError("telegram_message_count_mismatch")
    ids=[]
    for msg in messages:
        if not isinstance(msg,dict):
            raise RuntimeError("telegram_result_missing")
        chat=msg.get("chat") or {}
        message_id=msg.get("message_id")
        matches=(str(chat.get("username") or "").casefold()==chat_id[1:].casefold()
                 if chat_id.startswith("@") else str(chat.get("id") or "")==chat_id)
        if expected_chat_id is not None:
            # Username is resolved through getChat before any image send.
            matches=str(chat.get("id"))==str(expected_chat_id)
        if not matches or type(message_id) is not int or message_id<=0:
            raise RuntimeError("telegram_recipient_or_message_mismatch")
        if photo and not msg.get("photo"):
            raise RuntimeError("telegram_photo_missing")
        ids.append(message_id)
    if len(set(ids))!=len(ids):
        raise RuntimeError("telegram_duplicate_message_id")
    return ids


if __name__=="__main__":
    if sys.argv[1:]==["snapshot"]:
        snapshot()
    elif sys.argv[1:]==["prepare"]:
        prepare()
    else:
        raise SystemExit("usage: memory_alert_image.py snapshot|prepare")
