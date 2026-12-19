#!/usr/bin/env python3
"""Construction-cycle-only source, PNG and acknowledged-delivery adapter."""
from __future__ import annotations
import base64
import copy
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from datetime import date, datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
import us_data_center_cycle_watch as w

REPO = "qedgwangju-dot/khs-watch"
STATE = "data/us_data_center_cycle_watch_state.json"
OUT = Path("out")
PNG = OUT / "us_data_center_cycle_report.png"
REPORT = OUT / "us_data_center_cycle_report.txt"
RECEIPT = OUT / "us_data_center_cycle_receipt.json"
VERSION = 7
MONTH = "(?:" + "|".join(w.FULL_MONTHS) + ")"
NUMBER = r"([+-]?\d+(?:\.\d+)?)"
MONEY = r"\$([\d,.]+)\s+(billion|million)\b"
VERBS = r"(?:were\s+up|were\s+down|are\s+up|are\s+down|ticked\s+up|pulled\s+back|jumped|rose|increased|grew|improved|expanded|rebounded|surged|gained|declined|decreased|fell|dropped|slipped|receded|slowed|were\s+unchanged)"
METRICS = [
    ("office_dc_change_pct", "오피스·데이터센터", "전월 대비"),
    ("commercial_change_pct", "상업용 건축", "전월 대비"),
    ("nonresidential_change_pct", "비주거용 건축", "전월 대비"),
    ("utility_change_pct", "전력·공공설비", "전월 대비"),
    ("total_change_pct", "전체 건설", "전월 대비"),
    ("commercial_12m_change_pct", "상업용 착공", "최근 12개월 전년 대비"),
    ("utility_ytd_change_pct", "전력·공공설비", "연초 이후 전년 대비"),
    ("total_ytd_change_pct", "전체 착공금액", "연초 이후 전년 대비"),
    ("building_area_ytd_pct", "건축 착공면적", "연초 이후 전년 대비"),
]
CKEYS = ("period_key", "data_center_saar_musd", "previous_month_saar_musd",
         "year_ago_saar_musd", "reported_mom_pct", "reported_yoy_pct")


def now():
    return datetime.now(timezone.utc).isoformat()


def shift_month(period, n):
    y, m = map(int, period.split("-"))
    v = y * 12 + m - 1 + n
    return f"{v//12:04d}-{v%12+1:02d}"


def normalized_date(raw):
    raw = str(raw or "")
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        m = re.search(r"(" + "|".join(w.FULL_MONTHS) + r")\s+(\d{1,2}),\s+(20\d{2})", raw, re.I)
        return date(int(m[3]), w.FULL_MONTHS[m[1].lower()], int(m[2])) if m else None


def signed(text, subject, ending=""):
    m = re.search(subject + r"\s*[, ]*\s*(" + VERBS + r")\s+(?:by\s+)?" + NUMBER + r"%" + ending, text, re.I)
    if not m:
        return None
    v = abs(float(m[2]))
    return -v if re.search(r"down|back|declin|decreas|fell|drop|slipp|reced|slow", m[1], re.I) else v


def paren(text, subject):
    return w.pct(text, subject + r"\s*\(" + NUMBER + r"%\s*m/m\)")


def project_name(name):
    name = w.clean(name.strip(" ,.;"))
    for src, dst in (("Microsoft Data Center", "마이크로소프트 데이터센터"),
                     ("in La Porte, Indiana", "인디애나주 라포트"),
                     ("Amazon", "아마존"), ("Data Center", "데이터센터"),
                     ("data center", "데이터센터"), ("Microgrid", "마이크로그리드")):
        name = name.replace(src, dst)
    return name


def projects(text):
    result = []
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if not re.search(r"largest non(?:residential building|building) projects", sentence, re.I):
            continue
        if not re.search(r"data[\s-]+cent(?:er|re)", sentence, re.I):
            continue
        # Postpositive per-phase prices must be detached BEFORE prefix-price parsing.
        group = re.compile(
            r"\bPhases?\s+((?:\d+[A-Za-z]?\s*(?:,|and|&)\s*)+\d+[A-Za-z]?)"
            r"\s+of\s+(?:the\s+)?([^$;]+?)\s*,?\s+each(?:\s+individually)?\s+valued\s+at\s+" + MONEY, re.I)
        def add_group(m):
            name = m[2].strip(" ,")
            phases = re.findall(r"\d+[A-Za-z]?", m[1])
            if re.search(r"data[\s-]+cent(?:er|re)", name, re.I) and 2 <= len(phases) <= 10:
                value = float(m[3].replace(",", "")) / (1000 if m[4].lower() == "million" else 1)
                for phase in phases:
                    result.append({"label_ko": project_name(name) + " " + phase + "단계",
                                   "amount_usd_bn": value, "kind": "데이터센터"})
            return " ; "
        sentence = group.sub(add_group, sentence)
        # Unknown trailing-price grammar: do not attribute a nearby amount.
        if re.search(r"each(?:\s+individually)?\s+valued\s+at", sentence, re.I):
            continue
        matches = list(re.finditer(MONEY, sentence, re.I))
        for i, m in enumerate(matches):
            end = matches[i+1].start() if i+1 < len(matches) else len(sentence)
            name = w.clean(sentence[m.end():end]).strip(" ,.;")
            name = re.sub(r",?\s*(?:and\s+)?the\s*$", "", name, flags=re.I)
            # A semicolon or another phase clause is a boundary, not part of the name.
            name = name.split(" ; ", 1)[0].strip(" ,.;")
            if not name or not re.search(r"\bdata[\s-]+cent(?:er|re)\b", name, re.I):
                continue
            if re.search(r"semiconductor|fabrication plant|steel manufacturing|,\s*phase[s]?\s+\d+.*\bof the\b", name, re.I):
                continue
            value = float(m[1].replace(",", "")) / (1000 if m[2].lower() == "million" else 1)
            result.append({"label_ko": project_name(name), "amount_usd_bn": value,
                           "kind": "데이터센터 직접전력" if re.search("microgrid", name, re.I) else "데이터센터"})
    return list({(r["label_ko"], r["amount_usd_bn"]): r for r in result}.values())


def parse_dodge_text(text, title, url, published, *, today=None):
    today = today or datetime.now(timezone.utc).date()
    text = w.clean(text)
    lead = re.search(r"Total construction starts\s+(" + VERBS + r")\s+(?:by\s+)?" + NUMBER +
                     r"%\s+in\s+(" + MONTH + r").{0,150}?seasonally adjusted(?: annual)? rate of\s+\$([\d,.]+)\s+(trillion|billion)", text, re.I)
    if not lead:
        raise ValueError("Dodge 공식 월간 본문·계절조정 연율 확인 불가")
    dateline = re.search(r"\bBOSTON\s*,\s*MA\s*[-–—]\s*(" + MONTH + r"\s+\d{1,2},\s+20\d{2})", text, re.I)
    release = normalized_date(dateline[1] if dateline else published)
    if not release or release > today:
        raise ValueError("Dodge 공식 발표일 확인 불가")
    month = w.FULL_MONTHS[lead[3].lower()]
    year = release.year - int(month > release.month)
    period = f"{year:04d}-{month:02d}"
    if period >= release.strftime("%Y-%m"):
        raise ValueError("Dodge 기준월과 발표월 불일치")
    total = float(lead[4].replace(",", "")) * (1000 if lead[5].lower() == "trillion" else 1)
    utility = paren(text, r"\butilities")
    if utility is None:
        utility = signed(text, r"\bUtility starts(?:,\s*meanwhile,)?", r"\s+over the month")
    if utility is None:
        utility = signed(text, r"\butilities", r"\s+(?:m/m|over the month)")
    area = signed(text, r"In square footage terms,\s*total building starts", r"\s+year-to-date")
    result = {
        "source": "Dodge Construction Network Total Construction Starts",
        "index_url": w.DODGE_INDEX_URL, "title": title, "url": url,
        "published": published, "release_date": release.isoformat(), "period_key": period,
        "total_starts_saar_usd_bn": total,
        "total_change_pct": signed(text, "Total construction starts"),
        "nonresidential_change_pct": signed(text, "Nonresidential building starts"),
        "commercial_change_pct": signed(text, "Commercial starts", r"\s+over the month"),
        "commercial_12m_change_pct": signed(text, r"For the 12 months ending.{0,400}?Commercial starts"),
        "office_dc_change_pct": paren(text, r"\bOffices and data centers"),
        "utility_change_pct": utility,
        "utility_ytd_change_pct": w.pct(text, NUMBER + r"%\s+year-to-date growth in electric power/utilities"),
        "total_ytd_change_pct": signed(text, "On a year-to-date basis,\s*total construction starts"),
        "building_area_ytd_pct": area,
        "data_center_projects": projects(text),
        "data_center_mention_count": text.lower().count("data center"),
        "retrieved_at_utc": now(),
    }
    if result["total_change_pct"] is None or total <= 0:
        raise ValueError("Dodge 핵심 수치 검증 실패")
    return result


def dodge_period(d):
    if d.get("period_key"):
        return d["period_key"]
    pub = normalized_date(d.get("published"))
    m = re.search(r"\bin\s+(" + MONTH + r")\b", d.get("title", ""), re.I)
    if pub and m:
        month = w.FULL_MONTHS[m[1].lower()]
        return f"{pub.year-int(month>pub.month):04d}-{month:02d}"
    return ""


def fetch_dodge():
    links = {}
    errors = []
    for index in (w.DODGE_INDEX_URL, w.DODGE_NEWS_URL, w.DODGE_HOME_URL):
        try:
            soup = BeautifulSoup(w.get(index, timeout=18).text, "html.parser")
            for a in soup.find_all("a", href=True):
                url = urljoin(index, a["href"]).split("?")[0].split("#")[0]
                parsed = urlparse(url)
                if parsed.scheme != "https" or parsed.hostname not in ("www.construction.com", "construction.com"):
                    continue
                if re.search(r"/construction-starts-[^/]+/?$", parsed.path, re.I):
                    links.setdefault(url.rstrip("/") + "/", w.clean(a.get_text(" ", strip=True)))
            if links:
                break
        except Exception as exc:
            errors.append("목록 " + type(exc).__name__)
    rows = []
    for url, title in list(links.items())[:4]:
        try:
            response = w.get(url, timeout=18)
            soup = BeautifulSoup(response.text, "html.parser")
            row = None
            for root in (soup.find("article"), soup.find("main"), soup):
                if root is None:
                    continue
                try:
                    row = parse_dodge_text(root.get_text(" ", strip=True), title, url, w.extract_published(soup))
                    break
                except ValueError:
                    continue
            if row is None:
                raise ValueError("Dodge 본문 식별 실패")
            row["article_sha256"] = hashlib.sha256(response.content).hexdigest()
            rows.append(row)
        except Exception as exc:
            errors.append("기사 " + type(exc).__name__ + " " + url)
    if not rows:
        raise RuntimeError("Dodge 원문 조회·파싱 실패: " + "; ".join(errors))
    rows.sort(key=lambda x: (x["period_key"], x["release_date"]), reverse=True)
    latest = rows[0]
    previous = next((r for r in rows if r["period_key"] == shift_month(latest["period_key"], -1)), None)
    return latest, previous, errors


def parse_census_text(text, full_text, digest, *, today=None):
    today = today or datetime.now(timezone.utc).date()
    text = w.clean(text)
    if not re.search(r"Value of Private Construction Put in Place", text, re.I) or not re.search(r"Seasonally Adjusted Annual Rate", text, re.I):
        raise ValueError("Census 민간 건설 지출·계절조정 연율 표 식별 실패")
    pm = re.search(r"\b(" + "|".join(w.MONTHS) + r")\s+(20\d{2})\s*p\b", text, re.I)
    rm = re.search(r"\bData center\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+(-?[\d.]+)\s+(-?[\d.]+)", text, re.I)
    if not pm or not rm:
        raise ValueError("Census 기준월 또는 데이터센터 행 확인 실패")
    p = f"{pm[2]}-{w.MONTHS.index(pm[1].title())+1:02d}"
    v = [int(rm[i].replace(",", "")) for i in range(1, 7)]
    if min(v) <= 0:
        raise ValueError("Census 원자료 분모 오류")
    mom, yoy = float(rm[7]), float(rm[8])
    cm, cy = (v[0]/v[1]-1)*100, (v[0]/v[5]-1)*100
    if abs(cm-mom) > .15 or abs(cy-yoy) > .15:
        raise ValueError("Census 증감률 원자료 검산 불일치")
    release = re.search(r"Source:\s*U\.S\. Census Bureau,\s*Construction Spending,\s*(" + MONTH + r"\s+\d{1,2},\s+20\d{2})", w.clean(full_text), re.I)
    rd = normalized_date(release[1]) if release else None
    if rd and (rd.strftime("%Y-%m") <= p or rd > today):
        raise ValueError("Census 기준월·발표일 불일치")
    if p >= today.strftime("%Y-%m"):
        raise ValueError("Census 미래 또는 미완료 기준월")
    return {"source": "U.S. Census Bureau Construction Spending", "url": w.CENSUS_URL,
            "release_schedule_url": w.CENSUS_RELEASE_URL, "period": f"{pm[1]} {pm[2]}",
            "period_key": p, "release_date": rd.isoformat() if rd else None,
            "data_center_saar_musd": v[0], "previous_month_saar_musd": v[1],
            "year_ago_saar_musd": v[5], "reported_mom_pct": mom, "reported_yoy_pct": yoy,
            "calculated_mom_pct": round(cm, 3), "calculated_yoy_pct": round(cy, 3),
            "monthly_series": [{"period": shift_month(p, -i), "value_musd": v[i]} for i in range(4, -1, -1)],
            "pdf_sha256": digest, "retrieved_at_utc": now()}


def fetch_census():
    pdf = w.get(w.CENSUS_URL, timeout=25).content
    reader = w.PdfReader(BytesIO(pdf))
    texts = [(p.extract_text() or "") for p in reader.pages]
    return parse_census_text(texts[0], " ".join(texts), hashlib.sha256(pdf).hexdigest())


def legacy_wrong(d):
    return any(p.get("amount_usd_bn") == 10.0 and "Samsung" in p.get("label_ko", "") and
               "Microsoft" in p.get("label_ko", "") for p in d.get("data_center_projects", []))


def changed(old, new, key):
    if not old:
        return True
    if key == "census":
        return any(old.get(k) != new.get(k) for k in CKEYS)
    if dodge_period(old) != dodge_period(new):
        return True
    if legacy_wrong(old):
        return True
    if any(old.get(k) is not None and new.get(k) is not None and old[k] != new[k] for k, _, _ in METRICS):
        return True
    if old.get("total_starts_saar_usd_bn") != new.get("total_starts_saar_usd_bn"):
        return True
    # Compare fully structured projects only, ignoring title/URL/timestamp changes.
    if old.get("period_key"):
        def pkey(d):
            return sorted((p["label_ko"], p["amount_usd_bn"]) for p in d.get("data_center_projects", []))
        return pkey(old) != pkey(new)
    return False


def state_api():
    token = os.environ.get("GH_TOKEN", "").strip()
    if not token or os.environ.get("GITHUB_REPOSITORY") != REPO:
        raise RuntimeError("건설 감시 상태 저장 권한·저장소 미확인")
    return ("https://api.github.com/repos/" + REPO + "/contents/" + STATE,
            {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
             "X-GitHub-Api-Version": "2022-11-28"})


def read_state():
    url, headers = state_api()
    r = requests.get(url, params={"ref": "main"}, headers=headers, timeout=18)
    r.raise_for_status()
    data = r.json()
    value = json.loads(base64.b64decode(data["content"]).decode("utf-8"))
    if not isinstance(value, dict) or not value.get("watch"):
        raise RuntimeError("기존 상태 파일 검증 실패")
    return value, data["sha"]


def save_state(expected, new, label):
    url, headers = state_api()
    for _ in range(3):
        current, sha = read_state()
        if current == new:
            return
        if current != expected:
            raise RuntimeError("다른 실행이 상태를 변경함: 전송·덮어쓰기 중단")
        body = {"message": "US data center construction cycle: " + label,
                "content": base64.b64encode((json.dumps(new, ensure_ascii=False, sort_keys=True, indent=2)+"\n").encode()).decode(),
                "sha": sha, "branch": "main"}
        try:
            r = requests.put(url, headers=headers, json=body, timeout=18)
            if r.status_code not in (409, 422):
                r.raise_for_status()
        except requests.RequestException:
            pass
        # Even a successful PUT is not considered durable until reread.
        observed, _ = read_state()
        if observed == new:
            return
        if observed != expected:
            raise RuntimeError("상태 저장 충돌: 전송 중단")
    raise RuntimeError("건설 감시 상태 저장 확인 실패")


def route():
    token = os.environ.get("DATA_CENTER_TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("CONFIGURED_DATA_CENTER_TELEGRAM_CHAT_ID", "").strip()
    verified = os.environ.get("CYCLE_VERIFIED_CHAT_ID", "").strip()
    expected = os.environ.get("EXPECTED_TELEGRAM_BOT_USERNAME", "").lstrip("@")
    if not token or not chat or chat != verified or os.environ.get("CYCLE_VERIFIED_CHAT_ROUTE") != "secret":
        raise RuntimeError("명시적 기존 Telegram 수신 경로 불일치: 발송 보류")
    try:
        data = requests.get(f"https://api.telegram.org/bot{token}/getMe", timeout=15).json()
    except Exception:
        raise RuntimeError("Telegram 봇 확인 실패") from None
    if data.get("ok") is not True or str(data.get("result", {}).get("username", "")).lower() != expected.lower():
        raise RuntimeError("Telegram 봇 불일치")
    return token, chat, expected


def acknowledged(data, chat, expected, caption):
    item = data.get("result") or {}
    dest = item.get("chat") or {}
    match = (str(dest.get("id")) == chat if chat.lstrip("-").isdigit()
             else str(dest.get("username", "")).lower() == chat.lstrip("@").lower() if chat.startswith("@") else False)
    return bool(data.get("ok") is True and type(item.get("message_id")) is int and item["message_id"] > 0
                and match and str((item.get("from") or {}).get("username", "")).lower() == expected.lower()
                and item.get("caption") == caption and item.get("photo") and type(item.get("date")) is int)


def send_photo(token, chat, expected, path, caption):
    try:
        with path.open("rb") as fp:
            r = requests.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                              data={"chat_id": chat, "caption": caption},
                              files={"photo": (path.name, fp, "image/png")}, timeout=(10, 45))
        data = r.json()
    except Exception:
        return "attempted_unconfirmed", None
    if acknowledged(data, chat, expected, caption):
        item = data["result"]
        return "acknowledged", {"message_id": item["message_id"], "telegram_date": item["date"]}
    # Only an explicit Telegram rejection is safe to retry. Never retry an ambiguous response.
    if data.get("ok") is False and r.status_code in (400, 401, 403, 429) and data.get("error_code") == r.status_code:
        return "rejected", {"error_code": r.status_code}
    return "attempted_unconfirmed", None


def verdict(c, d):
    a = d.get("office_dc_change_pct")
    b = c.get("reported_mom_pct")
    if a is None or b is None:
        return "확인 가능 지표만 판단 · 단독 사이클 판정 보류"
    if a > 0 and b > 0:
        return "착공·지출 증가 신호 · 서로 다른 기준월·범위"
    if a < 0 and b < 0:
        return "착공·지출 약화 신호 · 후속 발표 확인"
    return "착공·지출 방향 혼조 · 기준월 차이 유의"


def caption_for(state, correction, health):
    c, d, fx = (state.get(k) or {} for k in ("census", "dodge", "fx"))
    lines = ["[미국 데이터센터 건설 사이클 감시] " + ("기존 알림 정정" if correction else "새 변화"), verdict(c, d)]
    if correction:
        lines.append("정정: 기존 100억달러는 삼성 반도체 착공입니다. 마이크로소프트 1A·1B는 각각 35억달러, 합계 70억달러입니다.")
    if d:
        lines.append(w.period_ko(d.get("period_key")) + " 도지 착공: 전체 " +
                     w.money_pair(d.get("total_starts_saar_usd_bn"), fx) + " (계절조정 연율)")
        if d.get("office_dc_change_pct") is not None:
            lines.append(f"오피스·데이터센터 합산 전월 대비 {d['office_dc_change_pct']:+.1f}% (단독 지표 아님)")
        ps = d.get("data_center_projects") or []
        if ps:
            lines.append("명시된 데이터센터·직접전력 프로젝트 합계: " +
                         w.money_pair(sum(p["amount_usd_bn"] for p in ps), fx) + " (전체 시장 아님)")
    if c:
        lines.append(w.period_ko(c.get("period_key")) + " 민간 데이터센터 건설 지출 " +
                     w.money_pair(c["data_center_saar_musd"]/1000, fx) +
                     f" (연율, 전월 {c['reported_mom_pct']:+.1f}% / 전년 {c['reported_yoy_pct']:+.1f}%)")
    lines.append("출처 상태: " + " / ".join(f"{k} {v}" for k,v in health.items()))
    lines.append(f"환율: 1달러 {fx['usdkrw']:,.2f}원 · {str(fx.get('basis_kst','')).split(' · ')[0]}")
    if d: lines.append(d["url"])
    if c: lines.append(c["url"])
    caption = "\n".join(lines)
    if len(caption) > 1000:
        raise ValueError("Telegram 사진 설명 길이 초과")
    return caption


def render(state, previous, correction, health, path):
    from PIL import Image, ImageDraw, ImageFont
    font_path = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    if not Path(font_path).exists():
        import subprocess
        font_path = subprocess.check_output(["fc-match", "-f", "%{file}", "sans:lang=ko"], text=True).strip()
        if not font_path or not re.search(r"noto|nanum|cjk|un", font_path, re.I):
            raise RuntimeError("한글 그래프 글꼴 확인 불가")
    c, d, fx = (state.get(k) or {} for k in ("census","dodge","fx"))
    prior = previous or {}
    width = 1440
    im = Image.new("RGB", (width, 4300), "#f1f5f9")
    draw = ImageDraw.Draw(im)
    navy, muted, green, red, blue, pale = "#142d49", "#4b5e72", "#08785f", "#b53c42", "#1767a0", "#d7e3ed"
    def font(size):
        return ImageFont.truetype(font_path, size)
    def tx(x,y,s,size=28,color=navy):
        draw.text((x,y), str(s), font=font(size), fill=color)
    def wrap(x,y,s,size=27,color=muted,maxw=1300):
        f=font(size); line=""
        for ch in str(s):
            if line and draw.textlength(line+ch,font=f)>maxw:
                tx(x,y,line,size,color); y+=size+13; line=ch.lstrip()
            else:
                line+=ch
        if line: tx(x,y,line,size,color); y+=size+13
        return y
    def section(y, text, sub=""):
        draw.rounded_rectangle((48,y,1392,y+63),radius=12,fill=navy)
        tx(72,y+8,text,32,"white")
        return wrap(66,y+75,sub,25) + 12 if sub else y+82
    draw.rectangle((0,0,width,230),fill=navy)
    tx(56,25,"미국 데이터센터 건설 사이클",52,"white")
    tx(56,100,"기존 알림 정정" if correction else "공식 신규·수정 발표",37,"#7ee0c3")
    tx(56,162,"도지 착공 × 인구조사국 실제 건설 지출",27,"#d7e3ed")
    y=250
    y=wrap(56,y,verdict(c,d),36,navy)
    if correction:
        y=wrap(56,y,"기존 100억달러(삼성 반도체) → 정정 70억달러(마이크로소프트 1A·1B 각각 35억달러)",31,red)
        y=wrap(56,y,"금액 수정은 산업 축소가 아니라 서로 다른 프로젝트를 섞은 분류 오류의 정정입니다.",25,muted)
    y=wrap(56,y," / ".join(f"{k}: {v}" for k,v in health.items()),24,muted)+12
    if d and prior.get("total_change_pct") is not None and d.get("total_change_pct") is not None:
        tx(56,y,"전체 착공 전월비 · 직전 발표 → 신규",27,muted); y+=46
        tx(56,y,f"{prior['total_change_pct']:+.1f}% → {d['total_change_pct']:+.1f}%  ({d['total_change_pct']-prior['total_change_pct']:+.1f}%p)",43,navy); y+=77
    if c:
        tx(56,y,"민간 데이터센터 실제 건설 지출 연율 · 전월 → 최신",27,muted); y+=46
        tx(56,y,f"{c['previous_month_saar_musd']/1000:.3f} → {c['data_center_saar_musd']/1000:.3f} 십억달러",38,blue); y+=62
        y=wrap(56,y,f"전월 {c['reported_mom_pct']:+.1f}% · 증감 "+w.money_pair((c["data_center_saar_musd"]-c["previous_month_saar_musd"])/1000,fx),26,muted)+12
    if d:
        y=section(y,"01  착공 선행지표",w.period_ko(d.get("period_key"))+" · 도지 공식 자료 · 전체 착공 계절조정 연율")
        tx(65,y,w.money_pair(d.get("total_starts_saar_usd_bn"),fx),38); y+=65
        old_total=prior.get("total_starts_saar_usd_bn")
        if old_total is not None:
            y=wrap(65,y,"직전 공개 연율 "+w.money_pair(old_total,fx)+" → "+w.money_pair(d["total_starts_saar_usd_bn"],fx)+" (각 발표 시점, 수정치 가능)",25)
        for group in ("전월 대비","최근 12개월 전년 대비","연초 이후 전년 대비"):
            rows=[(k,l,d[k],prior.get(k)) for k,l,g in METRICS if g==group and d.get(k) is not None]
            if not rows: continue
            tx(64,y,group+" (%) · 파랑: 최신 / 회색: 직전 공식 발표",28); y+=53
            maximum=max([abs(v) for _,_,a,b in rows for v in (a,b) if isinstance(v,(int,float))]+[1])
            for k,label,value,oldval in rows:
                tx(66,y,label,27)
                delta = f" / {value-oldval:+.1f}%p" if oldval is not None else ""
                tx(530,y,(f"{oldval:+.1f}% → " if oldval is not None else "")+f"{value:+.1f}%"+delta,29,green if value>=0 else red)
                zero=900; scale=430/maximum
                draw.line((zero,y+45,zero,y+82),fill=muted,width=2)
                for z,v,col in ((y+46,oldval,"#a4b5c5"),(y+63,value,blue if value>=0 else red)):
                    if isinstance(v,(int,float)):
                        e=zero+v*scale
                        draw.rounded_rectangle((min(zero,e),z,max(zero,e)+1,z+13),radius=5,fill=col)
                y+=93
            y+=8
        y=wrap(65,y,"오피스·데이터센터 합산 지표이며 데이터센터 단독 증가율이 아닙니다. 금액 증가와 건축 면적 변화는 구분합니다.",26,muted)+8
        ps=d.get("data_center_projects") or []
        if ps:
            y=section(y,"02  명시된 프로젝트","원문에 금액이 명시된 개별 착공 사례 · 시장 전체 합계 아님")
            for p in ps:
                y=wrap(67,y,p["label_ko"],28,navy)
                y=wrap(67,y,w.money_pair(p["amount_usd_bn"],fx),26,blue)
                bar=1250*p["amount_usd_bn"]/max(q["amount_usd_bn"] for q in ps)
                draw.rounded_rectangle((67,y,67+max(bar,1),y+18),radius=7,fill=blue);y+=32
            y=wrap(67,y,"합계: "+w.money_pair(sum(p["amount_usd_bn"] for p in ps),fx),32,navy)+10
    if c:
        y=section(y,"03  실제 건설 지출",w.period_ko(c.get("period_key"))+" · 미국 인구조사국 · 민간 데이터센터만 · 계절조정 연율")
        tx(64,y,w.money_pair(c["data_center_saar_musd"]/1000,fx),38); y+=58
        y=wrap(64,y,f"전월 {c['reported_mom_pct']:+.1f}% / 전년 동월 {c['reported_yoy_pct']:+.1f}%  |  전월 "+w.money_pair(c["previous_month_saar_musd"]/1000,fx),27)
        y=wrap(64,y,"전년 동월 "+w.money_pair(c["year_ago_saar_musd"]/1000,fx),25)
        series=c.get("monthly_series") or [{"period":shift_month(c["period_key"],-1),"value_musd":c["previous_month_saar_musd"]},{"period":c["period_key"],"value_musd":c["data_center_saar_musd"]}]
        vals=[s["value_musd"]/1000 for s in series]
        chart_top=y+45; bottom=y+335; maxv=max(vals)*1.14
        tx(67,y,"월별 지출 추세 (십억달러, 연율)",26)
        for i in range(3):
            value=maxv*i/2; yy=bottom-(value/maxv)*260
            draw.line((145,yy,1340,yy),fill=pale,width=2);tx(54,yy-16,f"{value:.0f}",22)
        points=[]
        for i,s in enumerate(series):
            x=190+i*(1080/max(1,len(series)-1)); yy=bottom-vals[i]/maxv*260
            points.append((x,yy))
            tx(x-45,yy-40,f"{vals[i]:.1f}",26,blue)
            tx(x-43,bottom+10,s["period"][2:],23)
        if len(points)>1: draw.line(points,fill=blue,width=7)
        for x,yy in points: draw.ellipse((x-7,yy-7,x+7,yy+7),fill=blue)
        y=bottom+67
    y=section(y,"04  투자 해석 및 다음 확인")
    if d.get("building_area_ytd_pct") is not None and d.get("total_ytd_change_pct",0)>0 and d["building_area_ytd_pct"]<0:
        y=wrap(65,y,"착공금액은 늘었지만 건축 면적은 감소했습니다. 대형 사업·비용 상승에 따른 명목 성장과 실제 물량을 분리합니다.",28,red)
    for i,label in enumerate(("착공","건설 지출","설비 발주·설치","전원 인가")):
        x=65+i*335
        draw.rounded_rectangle((x,y,x+300,y+63),radius=10,fill="#e0edf7",outline=blue,width=2)
        tx(x+17,y+12,label,26,navy)
        if i<3: tx(x+305,y+12,"→",27,muted)
    y+=83
    y=wrap(65,y,"시차는 프로젝트마다 다릅니다. 건설 지출은 GPU 매출이나 전력기기 확정 매출이 아닙니다.",28)
    y=wrap(65,y,"다음 조건: 월별 착공과 실제 지출의 동반 변화, 대형 프로젝트 집중도, 전력망 접속·인허가 지연. 한 달 수치만으로 증시 방향이나 사이클 정점을 확정하지 않습니다.",28)
    y+=10
    y=wrap(65,y,f"환율 1달러 = {fx['usdkrw']:,.2f}원 · "+str(fx.get("basis_kst","")),24)
    y=wrap(65,y,"출처: Dodge Construction Network / U.S. Census Bureau C30. 발표 기준월 차이 및 잠정·수정치 유의. 원문 링크는 사진 설명에 첨부.",23)
    if y+50>im.height:
        raise RuntimeError("PNG 보고서 높이 초과")
    im.crop((0,0,width,y+40)).save(path,"PNG",optimize=True)
    if path.stat().st_size > 9_000_000:
        raise RuntimeError("PNG 파일 용량 초과")


def signature(state, keys):
    payload={}
    for k in keys:
        v=state[k]
        if k=="census":
            payload[k]={x:v.get(x) for x in CKEYS}
        else:
            payload[k]={"period":v["period_key"],"total":v["total_starts_saar_usd_bn"],
                        "metrics":{x:v.get(x) for x,_,_ in METRICS},
                        "projects":v["data_center_projects"]}
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def status(lines):
    w.STATUS_PATH.write_text("# 미국 데이터센터 건설 사이클 감시\n\n"+"\n".join("- "+x for x in lines)+"\n",encoding="utf-8")
    print("\n".join(lines))


def run():
    OUT.mkdir(exist_ok=True)
    for p in (w.ALERT_PATH,w.PENDING_PATH,w.ERROR_PATH,PNG,REPORT,RECEIPT):
        p.unlink(missing_ok=True)
    old,_=read_state()
    pending=old.get("pending_delivery") or {}
    if pending.get("status")=="attempted_unconfirmed":
        status(["이전 Telegram 송신 응답 미확인: 중복 방지를 위해 자동 재송신 보류",
                "이벤트 "+str(pending.get("event_key")),"기존 실행 기록과 메시지 확인 필요"])
        print("::error::construction cycle previous delivery unconfirmed; reconcile before retry")
        return 2
    candidate=copy.deepcopy(old)
    candidate["format_version"]=VERSION
    health={}; errors=[]; changes=[]; prior=None
    for key, name in (("census","인구조사국"),("dodge","도지")):
        try:
            if key=="census":
                row=fetch_census()
            else:
                row,prior,warnings=fetch_dodge()
                errors.extend(warnings)
            previous=old.get(key) or {}
            prevperiod=previous.get("period_key","") if key=="census" else dodge_period(previous)
            if prevperiod and row["period_key"]<prevperiod:
                raise ValueError("기존 확인 기준월보다 과거 원문")
            # Do not let missing optional fields erase verified same-period observations.
            if row["period_key"]==prevperiod:
                for k,v in previous.items():
                    if row.get(k) is None and v is not None:
                        row[k]=v
            if key=="dodge" and legacy_wrong(previous) and row["period_key"]==prevperiod:
                labels=[p["label_ko"] for p in row.get("data_center_projects",[]) if "마이크로소프트" in p["label_ko"]]
                if not any("1A단계" in x for x in labels) or not any("1B단계" in x for x in labels):
                    raise ValueError("기존 오분류 정정용 원문 프로젝트 재검증 실패")
            if changed(previous,row,key):
                changes.append(key)
            candidate[key]=row
            health[name]="신규·정정" if key in changes else "정상 조회·변화 없음"
            if key=="dodge" and warnings:
                health[name]+="(일부 후보 조회 실패)"
        except Exception as exc:
            health[name]="조회·검증 실패 / 직전 확인값 유지"
            errors.append(name+" "+type(exc).__name__+" "+str(exc)[:200])
    if errors:
        w.ERROR_PATH.write_text("\n".join(errors)+"\n",encoding="utf-8")
    if not changes:
        status([f"{k}: {v}" for k,v in health.items()]+["신규 알림 없음" if not errors else "신규 확인 실패 또는 일부 원천 오류; 기존 기준선 유지"])
        if errors: print("::warning::construction cycle source check incomplete")
        return 0
    try:
        from fx_api import daily_krw
        q=daily_krw()
        if not math.isfinite(float(q.rate)) or float(q.rate)<=0 or q.source!="ECB/Frankfurter" or "보조 API" not in q.check:
            raise ValueError("official/independent FX cross-check incomplete")
        candidate["fx"]={"usdkrw":q.rate,"basis_kst":q.basis,"source":q.source,"source_type":"교차검증 일일 기준환율"}
    except Exception:
        status([f"{k}: {v}" for k,v in health.items()]+["신규 데이터 확인 / 최신 환율 조회 실패로 전송·상태 소비 보류"])
        return 2
    correction=bool("dodge" in changes and legacy_wrong(old.get("dodge") or {}) and dodge_period(old["dodge"])==dodge_period(candidate["dodge"]))
    candidate["updated_at_utc"]=now()
    if not prior:
        before=old.get("dodge") or {}
        if dodge_period(before)==shift_month((candidate.get("dodge") or {}).get("period_key","1900-01"),-1):
            prior=before
    if prior:
        candidate["dodge_previous"]=prior
    elif candidate.get("dodge_previous"):
        prior=candidate["dodge_previous"]
    if prior and dodge_period(prior)!=shift_month((candidate.get("dodge") or {}).get("period_key","1900-01"),-1):
        prior=None
    display=copy.deepcopy(candidate)
    if legacy_wrong(display.get("dodge") or {}):
        display["dodge"]["data_center_projects"]=[]
        health["도지"]+=" / 기존 오분류 프로젝트 표시 보류"
    if display.get("dodge") and not display["dodge"].get("period_key"):
        display["dodge"]["period_key"]=dodge_period(display["dodge"])
    render(display,prior,correction,health,PNG)
    caption=caption_for(display,correction,health)
    REPORT.write_text(caption+"\n",encoding="utf-8")
    token,chat,expected=route()
    event=signature(candidate,changes)
    attempt={"status":"reserved","event_key":event,"run_id":os.environ.get("GITHUB_RUN_ID"),"run_attempt":os.environ.get("GITHUB_RUN_ATTEMPT"),
             "started_at":now(),"png_sha256":hashlib.sha256(PNG.read_bytes()).hexdigest(),
             "caption_sha256":hashlib.sha256(caption.encode()).hexdigest(),
             "candidate":{k:candidate[k] for k in changes}}
    reserved=copy.deepcopy(old);reserved["pending_delivery"]=attempt
    save_state(old,reserved,"reserve event before photo")
    attempt=dict(attempt,status="attempted_unconfirmed")
    claimed=copy.deepcopy(reserved);claimed["pending_delivery"]=attempt
    save_state(reserved,claimed,"arm one Telegram photo attempt")
    result,ack=send_photo(token,chat,expected,PNG,caption)
    record=dict(attempt,status=result,**(ack or {}))
    RECEIPT.write_text(json.dumps(record,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    if result=="acknowledged":
        print("construction_cycle_photo_acknowledged=true message_id="+str(ack["message_id"])+" event="+event,flush=True)
        candidate.pop("pending_delivery",None);candidate["delivery_receipt"]=record
        save_state(claimed,candidate,"confirm Telegram photo")
        status([f"{k}: {v}" for k,v in health.items()]+["PNG 발송 확인 및 상태 저장", "message_id="+str(ack["message_id"])])
        return 0
    if result=="rejected":
        rejected=copy.deepcopy(claimed);rejected["pending_delivery"]=record
        save_state(claimed,rejected,"record explicit Telegram rejection")
    status(["Telegram "+result+" / 기존 데이터 기준선 미소비", "event="+event])
    print("::error::construction cycle photo delivery not confirmed")
    return 2


NOV = """BOSTON, MA — December 18, 2026 — Total construction starts rose 0.8% in November to a seasonally adjusted annual rate of $1.65 trillion. On a year-to-date basis, total construction starts were up 19.1% through November. In square footage terms, total building starts are down 0.9% year-to-date through November. Nonresidential building starts ticked up 1.8% in November to a seasonally adjusted annual rate of $883 billion. Commercial starts jumped 47.0% over the month. Stores (21.4% m/m), offices and data centers (54.2% m/m), garages and hotels all saw double-digit growth over the month. For the 12 months ending November 2026, total nonresidential starts were up 38.3% compared to the 12 months ending November 2025. Commercial starts were up 67.4%, institutional starts rose 0.1%. The largest nonresidential building projects to break ground in November were $10.0 billion Samsung Taylor Semiconductor (Fab 2) in Taylor, Texas, Phase 1A and 1B of the Microsoft Data Center in La Porte, Indiana, each individually valued at $3.5 billion, and the $2.9 billion Hyundai Steel Manufacturing Facility in Donaldsonville, Louisiana. Meanwhile, utilities (22.1% m/m) and miscellaneous nonbuilding (25.4% m/m) saw robust growth. On a year-to-date basis through November, nonbuilding construction was up 11.0% alongside the 30.9% year-to-date growth in electric power/utilities."""
OCT = """BOSTON, MA — November 20, 2026 — Total construction starts rose 22.8% in October to a seasonally adjusted annual rate of $1.63 trillion. Nonresidential building starts increased 47.7% in October. Commercial starts jumped 89.2% over the month. Offices saw their fourth consecutive decline (-7.3%). For the 12 months ending October 2026, total nonresidential starts were up 25.8%. Commercial starts were up 47.8%. Utility starts, meanwhile, pulled back 29.6% over the month. On a year-to-date basis through October, nonbuilding construction was up 10.7% alongside the 35.1% year-to-date growth in electric power/utilities. The largest nonresidential building projects to break ground in October were $16.8 billion Tesla Terafab Semiconductor Fabrication Plant Phase 1 in Anderson, Texas, the $4.9 billion Mattameade Data Center Campus-Amazon Bldgs 2-7 in Woodford, Virginia, and the $3.7 billion CF Industries Ammonia Blue Point Complex (Blue Point No. 1) in Modeste, Louisiana."""
CENSUS_FIXTURE = """Value of Private Construction Put in Place - Seasonally Adjusted Annual Rate (Millions of dollars.) Oct 2026p Sep 2026r Aug 2026r Jul 2026 Jun 2026 Oct 2025 Data center 105,186 97,392 89,744 80,718 72,695 54,260 8.0 93.9 Source: U.S. Census Bureau, Construction Spending, December 1, 2026"""


def self_test():
    d=parse_dodge_text(NOV,"Construction Starts Rise 0.8% in November","https://www.construction.com/construction-starts-rise-0-8-in-november/","2026-12-18",today=date(2026,12,19))
    p=parse_dodge_text(OCT,"Construction Starts Jump 22.8% in October","https://www.construction.com/construction-starts-jump-22-8-in-october/","2026-11-19",today=date(2026,12,19))
    assert d["period_key"]=="2026-11" and d["total_starts_saar_usd_bn"]==1650
    assert [d[k] for k,_,_ in METRICS]==[54.2,47.0,1.8,22.1,0.8,67.4,30.9,19.1,-0.9]
    assert [r["amount_usd_bn"] for r in d["data_center_projects"]]==[3.5,3.5]
    assert all("마이크로소프트" in r["label_ko"] and "Samsung" not in r["label_ko"] for r in d["data_center_projects"])
    assert p["office_dc_change_pct"] is None and p["utility_change_pct"]==-29.6
    assert [r["amount_usd_bn"] for r in p["data_center_projects"]]==[4.9]
    c=parse_census_text(CENSUS_FIXTURE,CENSUS_FIXTURE,"fixture",today=date(2026,12,19))
    assert [r["value_musd"] for r in c["monthly_series"]]==[72695,80718,89744,97392,105186]
    try:
        parse_census_text(CENSUS_FIXTURE.replace("8.0 93.9","9.0 93.9"),CENSUS_FIXTURE,"bad",today=date(2026,12,19))
    except ValueError:
        pass
    else:
        raise AssertionError("Census rate mismatch accepted")
    assert not changed(d,dict(d,title="different",retrieved_at_utc="later"),"dodge")
    bad=dict(d,data_center_projects=[{"amount_usd_bn":10.0,"label_ko":"Samsung semiconductor, Microsoft Data Center"}])
    assert changed(bad,d,"dodge")
    fixture={"census":c,"dodge":d,"fx":{"usdkrw":1345.05,"basis_kst":"2026-12-18 일일 기준"}}
    health={"인구조사국":"정상 조회·변화 없음","도지":"정정"}
    cap=caption_for(fixture,True,health)
    assert "70억달러" in cap and "오피스·데이터센터 합산" in cap and len(cap)<=1000
    good={"ok":True,"result":{"message_id":357,"from":{"username":"example_bot"},"chat":{"id":123},"caption":cap,"photo":[{"file_id":"fixture"}],"date":1}}
    assert acknowledged(good,"123","example_bot",cap)
    assert not acknowledged(good,"456","example_bot",cap)
    assert not acknowledged({"ok":True},"123","example_bot",cap)
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/"report.png";render(fixture,p,True,health,path)
        from PIL import Image
        with Image.open(path) as im:
            assert im.format=="PNG" and im.width==1440 and im.height>1000
            im.verify()
    print("construction_cycle_regression_tests=PASS (Dodge phase prices, signs, basis, Census arithmetic, dedupe, receipt, PNG)")


if __name__=="__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        try:
            raise SystemExit(run())
        except Exception as exc:
            OUT.mkdir(exist_ok=True)
            # Avoid leaking request URLs/tokens on exception.
            status(["건설 감시 처리 실패: "+type(exc).__name__,"신규 발송·상태 확정 여부는 receipt와 원격 상태 확인 필요"])
            print("::error::construction cycle check failed ("+type(exc).__name__+")")
            raise SystemExit(2)
