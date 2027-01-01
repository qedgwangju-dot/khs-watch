"""Dated US funding indicators for the Treasury report.

H.4.1 weekly averages, Wednesday assets, and Wednesday ON RRP are
explicitly identified. The liquidity figure is a proxy, not a Fed series.
All rates are matched by effective date. No missing observation is zero.
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import html
import hashlib
import json
import math
import re
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

BOARD = "https://www.federalreserve.gov"
NY = "https://markets.newyorkfed.org/api"
FRED = "https://fred.stlouisfed.org"
SOURCES = {
    "h41": BOARD + "/releases/h41/current/",
    "sofr": NY + "/rates/secured/sofr/search.json",
    "tgcr": NY + "/rates/secured/tgcr/last/30.json",
    "rrp": NY + "/rp/reverserepo/all/results/last/60.json",
    "iorb": BOARD + "/monetarypolicy/fomccalendars.htm",
    "hy": FRED + "/series/BAMLH0A0HYM2",
}


def read(url, timeout=14, limit=12_000_000, receipts=None):
    host = urllib.parse.urlsplit(url).hostname
    if host not in {"www.federalreserve.gov", "markets.newyorkfed.org", "fred.stlouisfed.org"}:
        raise ValueError("unapproved source host")
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; TreasuryFundingReport/1.0)",
        "Cache-Control": "no-cache", "Accept": "*/*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as response:
        if urllib.parse.urlsplit(response.url).hostname != host:
            raise ValueError("unexpected source redirect")
        raw = response.read(limit + 1)
    if not raw or len(raw) > limit:
        raise ValueError("invalid source size")
    if receipts is not None:
        receipts[url] = {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
                         "retrieved_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
    return raw.decode("utf-8-sig")


def plain(raw):
    raw = re.sub(r"<(?:script|style|sup)\b[^>]*>.*?</(?:script|style|sup)>", " ", raw, flags=re.I | re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).replace("\u2212", "-").split())


def number(value):
    if isinstance(value, bool):
        raise ValueError("boolean observation")
    result = float(str(value).replace(",", "").replace(" ", "").replace("\u2212", "-"))
    if not math.isfinite(result):
        raise ValueError("nonfinite observation")
    return result


def cells(table):
    result = []
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table, re.I | re.S):
        values = [plain(x) for x in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.I | re.S)]
        if values:
            result.append(values)
    return result


def parse_h41(raw, today):
    weekly = assets = None
    for table in re.findall(r"<table\b[^>]*>.*?</table>", raw, re.I | re.S):
        title = plain(table)
        rows = cells(table)
        if "Averages of daily figures" in title and "Week ended" in title:
            m = re.search(r"Week ended\s+([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(20\d\d)", title)
            if not m:
                continue
            stamp = None
            for fmt in ("%b %d %Y", "%B %d %Y"):
                try:
                    stamp = dt.datetime.strptime(" ".join(m.groups()), fmt).date()
                    break
                except ValueError:
                    pass
            if not stamp or stamp.weekday() != 2 or not 0 <= (today - stamp).days <= 10:
                continue
            values = {}
            for row in rows:
                label = row[0].lower()
                key = {"u.s. treasury, general account": "tga",
                       "reserve balances with federal reserve banks": "reserves"}.get(label)
                if key:
                    if key in values or len(row) != 5:
                        raise ValueError("ambiguous weekly balance")
                    value, change = number(row[1]), number(row[2])
                    if value <= 0 or value - change <= 0:
                        raise ValueError("invalid weekly balance")
                    values[key] = [value / 1000, (value - change) / 1000]
            if set(values) == {"tga", "reserves"}:
                weekly = {"date": stamp.isoformat(), **values}
        if "Eliminations from consolidation" in title and "Wednesday" in title:
            matching = [r for r in rows if r[0].lower() == "total assets"]
            if len(matching) == 1 and len(matching[0]) == 5:
                m = re.search(r"Wednesday\s+([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(20\d\d)", title)
                if not m:
                    continue
                stamp = None
                for fmt in ("%b %d %Y", "%B %d %Y"):
                    try:
                        stamp = dt.datetime.strptime(" ".join(m.groups()), fmt).date()
                        break
                    except ValueError:
                        pass
                row = matching[0]
                value, change = number(row[2]), number(row[3])
                if stamp and value > 0 and value - change > 0:
                    assets = {"date": stamp.isoformat(), "values": [value / 1000, (value - change) / 1000]}
    if not weekly or not assets or weekly["date"] != assets["date"]:
        raise ValueError("H.4.1 tables do not match")
    return {**weekly, "assets": assets["values"]}


def parse_rates(raw, kind, start, end):
    result = {}
    for item in json.loads(raw)["refRates"]:
        if item.get("type") != kind:
            raise ValueError("rate identity")
        day = dt.date.fromisoformat(item["effectiveDate"])
        if not start <= day <= end:
            continue
        value = number(item["percentRate"])
        if day in result or not -5 <= value <= 30:
            raise ValueError("invalid rate observation")
        result[day] = value
    if not result:
        raise ValueError("empty rate series")
    return result


def parse_rrp(raw, start, end):
    result = {}
    for item in json.loads(raw)["repo"]["operations"]:
        if item.get("operationType") != "Reverse Repo" or item.get("term") != "Overnight":
            continue
        if item.get("auctionStatus") != "Results" or item.get("operationMethod") != "Fixed Rate":
            continue
        day = dt.date.fromisoformat(item["operationDate"])
        if not start <= day <= end:
            continue
        value = number(item["totalAmtAccepted"]) / 1_000_000_000
        if value < 0 or day in result:
            raise ValueError("invalid ON RRP observation")
        result[day] = value
    if not result:
        raise ValueError("empty ON RRP series")
    return result


def parse_policy_note(raw, decision):
    text = plain(raw)
    m = re.search(
        r"interest rate (?:paid on|on) reserve balances\s+(?:to|at|of)\s+"
        r"(\d+(?:\.\d+)?)\s+percent,?\s+effective\s+([A-Za-z]+\s+\d{1,2},\s+20\d\d)",
        text, re.I,
    )
    if not m:
        raise ValueError("IORB implementation note missing rate")
    effective = dt.datetime.strptime(m[2], "%B %d, %Y").date()
    value = number(m[1])
    if not decision <= effective <= decision + dt.timedelta(days=4) or not -5 <= value <= 30:
        raise ValueError("IORB effective date or rate invalid")
    return effective, value


def policy_rates(start, end, receipts=None):
    # The implementation notes specify the rate and effective date. An
    # effective rate remains in force until the next verified decision.
    calendar = read(SOURCES["iorb"], receipts=receipts)
    recent = read(BOARD + "/recentpostings.htm", receipts=receipts)
    links = {}
    pattern = r'href=["\']([^"\']*/newsevents/pressreleases/monetary(20\d{6})a1\.htm)["\']'
    for href, stamp in re.findall(pattern, calendar + " " + recent, re.I):
        day = dt.datetime.strptime(stamp, "%Y%m%d").date()
        url = urllib.parse.urljoin(BOARD, href)
        if (urllib.parse.urlsplit(url).hostname == "www.federalreserve.gov"
                and urllib.parse.urlsplit(url).path == f"/newsevents/pressreleases/monetary{stamp}a1.htm"
                and day <= end):
            links[day] = url
    statements = [dt.datetime.strptime(x, "%Y%m%d").date() for x in
                  re.findall(r"/newsevents/pressreleases/monetary(20\d{6})a\.htm\b", recent, re.I)]
    for day in statements:
        if not start <= day <= end or day in links:
            continue
        release = read(BOARD + f"/newsevents/pressreleases/monetary{day:%Y%m%d}a.htm", receipts=receipts)
        title = plain(release)[:6000]
        if re.search(r"Minutes of (?:the )?Federal Open Market Committee", title, re.I):
            continue
        if re.search(r"FOMC statement|Federal Reserve issues.*?monetary policy", title, re.I):
            raise ValueError("unmatched recent FOMC policy decision")
    before = sorted(d for d in links if d < start)
    if not before or not links or (end - max(links)).days > 70:
        raise ValueError("IORB policy history incomplete")
    decisions = [before[-1]] + sorted(d for d in links if start <= d <= end)
    def get(day):
        return parse_policy_note(read(links[day], receipts=receipts), day)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        points = sorted(pool.map(get, decisions))
    if not points or points[0][0] > start or len({d for d, _ in points}) != len(points):
        raise ValueError("IORB history does not cover requested start")
    return points


def spread_series(sofr, policy):
    out = []
    for day, rate in sorted(sofr.items()):
        active = [(d, v) for d, v in policy if d <= day]
        if active:
            iorb = active[-1][1]
            out.append({"date": day.isoformat(), "sofr": rate, "iorb": iorb,
                        "bps": round((rate - iorb) * 100, 8)})
    if len(out) < 2:
        raise ValueError("insufficient matching SOFR and IORB observations")
    return out


def parse_fred_hy(raw, end):
    text = plain(raw)
    if "(BAMLH0A0HYM2)" not in text or "Observations" not in text:
        raise ValueError("HY OAS identity")
    section = re.split(r"\bUnits\s*:|\bData in this graph\b", text.split("Observations", 1)[1], maxsplit=1)[0]
    values = {}
    for day, value in re.findall(r"(?<![\d-])(20\d\d-\d\d-\d\d)\s*:\s*([\d.]+)", section):
        stamp = dt.date.fromisoformat(day)
        if stamp <= end:
            v = number(value)
            if not 0 <= v <= 50 or (stamp in values and values[stamp] != v):
                raise ValueError("HY OAS invalid")
            values[stamp] = v
    if len(values) < 2:
        raise ValueError("HY OAS observations missing")
    return sorted(values.items())[-2:]


def build_snapshot(now=None):
    now = now or dt.datetime.now(ZoneInfo("America/New_York"))
    end = now.astimezone(ZoneInfo("America/New_York")).date()
    start = end - dt.timedelta(days=1100)
    params = urllib.parse.urlencode({"startDate": start.isoformat(), "endDate": end.isoformat()})
    recent = end - dt.timedelta(days=35)
    urls = {"h41": SOURCES["h41"], "sofr": SOURCES["sofr"] + "?" + params,
            "tgcr": SOURCES["tgcr"], "rrp": SOURCES["rrp"],
            "hy": SOURCES["hy"]}
    result, errors, receipts = {}, {}, {}
    def get(key):
        return read(urls[key], timeout=8 if key == "hy" else 18, receipts=receipts)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futures = {key: pool.submit(get, key) for key in urls}
        for key, future in futures.items():
            try:
                result[key] = future.result()
            except Exception as exc:
                errors[key] = type(exc).__name__
    out = {"checked_at": now.isoformat(), "sources": SOURCES, "errors": errors, "receipts": receipts}
    if "h41" in result:
        try:
            out["weekly"] = parse_h41(result["h41"], end)
        except Exception as exc:
            errors["h41"] = type(exc).__name__
    if "rrp" in result:
        try:
            rrp = parse_rrp(result["rrp"], recent, end)
            days = sorted(rrp)
            out["rrp"] = {"date": days[-1].isoformat(), "value": rrp[days[-1]],
                          "previous": rrp[days[-2]]} if len(days) >= 2 else None
            w = out.get("weekly")
            if w:
                date = dt.date.fromisoformat(w["date"])
                prior = date - dt.timedelta(days=7)
                if date in rrp and prior in rrp:
                    w["rrp"] = [rrp[date], rrp[prior]]
                    w["net"] = [w["assets"][i] - w["tga"][i] - w["rrp"][i] for i in range(2)]
        except Exception as exc:
            errors["rrp"] = type(exc).__name__
    if "sofr" in result:
        try:
            sofr = parse_rates(result["sofr"], "SOFR", start, end)
            policy = policy_rates(start, end, receipts=receipts)
            out["spread"] = spread_series(sofr, policy)
        except Exception as exc:
            errors["spread"] = type(exc).__name__
    if "tgcr" in result:
        try:
            rates = parse_rates(result["tgcr"], "TGCR", recent, end)
            day = max(rates)
            out["tgcr"] = {"date": day.isoformat(), "value": rates[day]}
        except Exception as exc:
            errors["tgcr"] = type(exc).__name__
    if "hy" in result:
        try:
            previous, latest = parse_fred_hy(result["hy"], end)
            out["hy"] = {"date": latest[0].isoformat(), "value": latest[1],
                         "change_bps": round((latest[1] - previous[1]) * 100, 8)}
        except Exception as exc:
            errors["hy"] = type(exc).__name__
    return out


def amount(billions, fx):
    usd = f"${billions:,.3f}B"
    return f"{usd} (약 {billions * fx / 1000:,.1f}조원)" if fx else f"{usd} (원화 환산 확인 불가)"


def signed_amount(billions, fx):
    sign = "+" if billions >= 0 else "-"
    krw = f"약 {sign}{abs(billions) * fx / 1000:,.1f}조원" if fx else "원화 환산 확인 불가"
    return f"{sign}${abs(billions):,.3f}B ({krw})"


def report_lines(snapshot, fx):
    lines = ["[단기자금 스트레스·유동성]"]
    spread = snapshot.get("spread") or []
    if len(spread) >= 2:
        cur, prev = spread[-1], spread[-2]
        lines.append(f"SOFR−IORB {cur['bps']:+.1f}bp ({cur['bps']-prev['bps']:+.1f}bp, 직전 관측 대비) "
                     f"· {cur['date']} · SOFR {cur['sofr']:.2f}% / IORB {cur['iorb']:.2f}%")
        lines.append("양수는 담보부 익일물 조달금리가 준비금 이자보다 높다는 뜻입니다. "
                     "연말·분기말 수급의 영향도 있어 이 값만으로 자금 경색을 단정할 수 없습니다.")
    else:
        lines.append("SOFR−IORB 확인 불가 · 같은 기준일의 원천 자료 확인 필요")
    weekly = snapshot.get("weekly")
    if weekly:
        lines.append(f"Fed 총자산 {amount(weekly['assets'][0], fx)} "
                     f"({signed_amount(weekly['assets'][0]-weekly['assets'][1], fx)}) · {weekly['date']} 수요일")
        for key, label in (("reserves", "지급준비금"), ("tga", "TGA")):
            a, b = weekly[key]
            lines.append(f"{label} 주간 평균 {amount(a, fx)} ({signed_amount(a-b, fx)}) · {weekly['date']} 주")
        if "net" in weekly:
            a, b = weekly["net"]
            lines.append(f"순유동성 참고치 {amount(a, fx)} ({signed_amount(a-b, fx)}) · "
                         "WALCL 수요일−WTREGEN 주간 평균−같은 수요일 ON RRP")
        else:
            lines.append("순유동성 참고치 확인 불가 · 수요일 ON RRP 대조 실패")
    else:
        lines.append("Fed 주간 자산·준비금·TGA 확인 불가")
    rrp = snapshot.get("rrp")
    if rrp:
        lines.append(f"ON RRP {amount(rrp['value'], fx)} "
                     f"({signed_amount(rrp['value']-rrp['previous'], fx)}) · {rrp['date']} 직전 관측 대비")
    else:
        lines.append("ON RRP 확인 불가")
    tgcr = snapshot.get("tgcr")
    if tgcr:
        lines.append(f"TGCR {tgcr['value']:.2f}% · {tgcr['date']}")
    hy = snapshot.get("hy")
    if hy:
        lines.append(f"ICE BofA 미국 하이일드 OAS {hy['value']:.2f}% "
                     f"({hy['change_bps']:+.0f}bp) · {hy['date']} · HYG 보유채권 OAS와 별도")
    else:
        lines.append("ICE BofA 미국 하이일드 OAS 확인 불가 · HYG OAS와 별도")
    lines.append("순유동성은 계산 참고치이며 실제 주식 유입액이나 연준 공식 지표가 아닙니다.")
    lines.append("출처 · Fed H.4.1 / NY Fed SOFR·TGCR·ON RRP / Fed IORB 시행문 / FRED ICE BofA")
    return lines
