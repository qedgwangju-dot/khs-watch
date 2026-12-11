#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import csv
import hashlib
import html
import io
import json
import pathlib
import re
import time
import statistics
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from pypdf import PdfReader

try:
    from googlenewsdecoder import gnewsdecoder
except Exception:
    gnewsdecoder = None

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATE = ROOT / "data" / "wonyotti_90d_thesis_watch_state.json"
OUT = ROOT / "out"
PENDING = OUT / "wonyotti_90d_thesis_pending_state.json"
ALERT = OUT / "wonyotti_90d_thesis_alert.html"
STATUS = OUT / "wonyotti_90d_thesis_status.md"

KST = ZoneInfo("Asia/Seoul")
UA = "Mozilla/5.0 (compatible; khs-watch/1.0; +https://github.com/qedgwangju-dot/khs-watch)"
BTC_LINE = 85000.0
BTC_CONFIRM_OBSERVATIONS = 2
BTC_CONFIRM_MIN_SECONDS = 180

COINGECKO = (
    "https://api.coingecko.com/api/v3/simple/price"
    "?ids=bitcoin,ethereum,solana&vs_currencies=usd&include_24hr_change=true&include_24hr_vol=true"
)
FARSIDE_BTC = "https://farside.co.uk/bitcoin-etf-flow-all-data/"
FARSIDE_ETH = "https://farside.co.uk/ethereum-etf-flow-all-data/"
TREASURY_NOMINAL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "TextView?field_tdr_date_value=2026&type=daily_treasury_yield_curve"
)
TREASURY_REAL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "TextView?field_tdr_date_value=2026&type=daily_treasury_real_yield_curve"
)
NVIDIA_HOME = "https://investor.nvidia.com/home/default.aspx"
NVIDIA_EARNINGS_RSS = "https://nvidianews.nvidia.com/rss.xml"
NVIDIA_EARNINGS_ARCHIVE = "https://nvidianews.nvidia.com/news?q=financial+results"
NVIDIA_FINANCIAL_REPORTS = "https://investor.nvidia.com/financial-info/financial-reports/"
NVIDIA_CURRENT_10Q_FALLBACK = "https://investor.nvidia.com/files/doc_financials/2027/NVDA-2027-Q2-10Q-Final-including-exhibits.pdf"

NEWS_QUERIES = {
    "빅테크 AI 설비투자": [
        '"Microsoft" AI capex guidance data center Reuters OR Bloomberg',
        '"Meta" AI capex guidance data center Reuters OR Bloomberg',
        '"Amazon" AI capex guidance data center Reuters OR Bloomberg',
        '"Alphabet" AI capex guidance data center Reuters OR Bloomberg',
    ],
    "DRAM": [
        'DRAM 2027 shortage supply contract price TrendForce OR Reuters OR Bloomberg',
        'DRAM wafer starts capacity Samsung SK hynix Micron 2027',
    ],
    "HBM": [
        'HBM HBM4 2027 supply price shortage NVIDIA Broadcom TrendForce Reuters Bloomberg',
        'HBM4 qualification capacity Samsung SK hynix Micron 2027',
    ],
    "NAND": [
        'NAND 2027 oversupply easing shortage contract price TrendForce Reuters Bloomberg',
        'NAND capacity 2027 Samsung Kioxia SK hynix Micron',
    ],
    "한국 주주환원": [
        '삼성전자 주주환원 배당 자사주 소각 2026 2027',
        'SK하이닉스 자사주 매입 소각 FCF 주주환원 2026 2027',
    ],
}

TRUSTED = (
    "reuters", "bloomberg", "financial times", "ft.com", "wall street journal", "wsj",
    "cnbc", "associated press", "ap news", "yonhap", "연합뉴스", "trendforce",
    "dramexchange", "nvidia", "samsung", "sk hynix", "sk하이닉스", "micron",
    "microsoft", "meta", "amazon", "alphabet", "google",
)
OFFICIALISH = (
    "nvidia", "samsung", "sk hynix", "sk하이닉스", "micron", "microsoft",
    "meta", "amazon", "alphabet", "google", "investor relations", "newsroom",
)
CHANGE_WORDS = (
    "raise", "raised", "cut", "lower", "increase", "decrease", "guidance", "capex",
    "shortage", "tight", "deficit", "oversupply", "surplus", "easing", "normalize",
    "price", "contract", "capacity", "wafer", "qualification", "delay", "buyback",
    "repurchase", "cancel", "reduce", "expand", "상향", "하향", "증액", "축소",
    "설비투자", "공급부족", "타이트", "과잉", "완화", "가격", "계약가",
    "생산능력", "웨이퍼", "인증", "지연", "앞당", "자사주", "소각", "배당", "주주환원",
)


def fetch(url: str, timeout: int = 30, accept: str = "*/*") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def fetch_json(url: str, timeout: int = 30):
    return json.loads(fetch(url, timeout, "application/json").decode("utf-8"))


def clean(value: str | None) -> str:
    text = html.unescape(value or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_number(text: str) -> float | None:
    s = (text or "").replace(",", "").replace("$", "").strip()
    if not s or s in {"-", "—", "N/A", "n/a"}:
        return None
    negative = s.startswith("(") and s.endswith(")")
    if negative:
        s = s[1:-1]
    match = re.search(r"[-+]?\d+(?:\.\d+)?", s)
    if not match:
        return None
    value = float(match.group(0))
    return -abs(value) if negative else value


def parse_date(text: str) -> dt.date | None:
    value = " ".join((text or "").split())
    for fmt in ("%m/%d/%Y", "%d %b %Y", "%d %B %Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(value, fmt).date()
        except ValueError:
            pass
    return None


def load_state() -> dict:
    if not STATE.exists():
        return {"initialized": False, "news_seen": []}
    result = json.loads(STATE.read_text(encoding="utf-8"))
    if not isinstance(result, dict) or not isinstance(result.get("initialized"), bool):
        raise RuntimeError("Wonyotti state invalid; refusing to reset the existing baseline")
    return result


def write_json(path: pathlib.Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fmt_pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "확인 불가"
    return f"{value:+.{digits}f}%"


def fmt_usd(value: float | None) -> str:
    if value is None:
        return "확인 불가"
    if abs(value) >= 1_000_000_000:
        return f"${value/1_000_000_000:,.2f}B"
    if abs(value) >= 1_000_000:
        return f"${value/1_000_000:,.1f}M"
    return f"${value:,.0f}"


def translate_to_korean(text: str) -> str | None:
    text = clean(text)
    if not text:
        return None
    hangul = len(re.findall(r"[가-힣]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if hangul >= max(4, latin // 3):
        return text
    params = {
        "client": "gtx", "sl": "auto", "tl": "ko", "dt": "t",
        "ie": "UTF-8", "oe": "UTF-8", "q": text,
    }
    url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode(params)
    for attempt in range(2):
        try:
            data = fetch_json(url, 20)
            translated = "".join(
                str(part[0]) for part in (data[0] or [])
                if isinstance(part, list) and part and part[0]
            ).strip()
            if translated and re.search(r"[가-힣]", translated):
                return translated
        except Exception:
            if attempt == 0:
                time.sleep(1)
    return None


def decode_google_news(url: str) -> str:
    if not url or gnewsdecoder is None or "news.google.com" not in url:
        return url
    try:
        result = gnewsdecoder(url, interval=0.2)
        if isinstance(result, dict) and result.get("status") and result.get("decoded_url"):
            return str(result["decoded_url"])
    except Exception:
        pass
    return url


def farside_flow(url: str) -> dict:
    """Read Farside daily rows without comparing provisional prints to completed periods."""
    soup = BeautifulSoup(fetch(url).decode("utf-8", errors="replace"), "html.parser")
    rows = []
    today = dt.datetime.now(KST).date()
    for tr in soup.find_all("tr"):
        cells = [clean(x.get_text(" ", strip=True)) for x in tr.find_all(["td", "th"])]
        if len(cells) < 3:
            continue
        day = parse_date(cells[0])
        if not day or day > today:
            continue
        raw_funds = cells[1:-1]
        numeric = [parse_number(x) for x in raw_funds if x not in {"", "-", "—"}]
        reported = sum(v is not None for v in numeric)
        missing = len(raw_funds) - reported
        total = parse_number(cells[-1])
        if reported == 0 or total is None:
            continue
        recomputed = round(sum(x for x in numeric if x is not None), 1)
        if abs(recomputed - total) > 1.0:
            continue
        rows.append({
            "date": day,
            "total": total,
            "status": "complete" if missing == 0 else "partial",
            "reported": reported,
            "missing": missing,
        })

    if len(rows) < 6:
        raise RuntimeError("현재·직전 5영업일 ETF 집계행이 6개 미만")
    by_date = {}
    for row in rows:
        previous = by_date.get(row["date"])
        if previous and previous != row:
            raise RuntimeError("Conflicting duplicate ETF date")
        by_date[row["date"]] = row
    rows = sorted(by_date.values(), key=lambda x: x["date"])
    if len(rows) < 6:
        raise RuntimeError("ETF source has fewer than six distinct trading dates")
    # The source sometimes publishes a partial current row. Its rolling five-day
    # sum must never be labeled as the previous FULL five-day period.
    latest = rows[-1]
    last5 = rows[-5:]
    prev5 = rows[-6:-1]
    last5_complete = len(last5) == 5 and all(x["status"] == "complete" for x in last5)
    prev5_complete = len(prev5) == 5 and all(x["status"] == "complete" for x in prev5)
    return {
        "date": latest["date"].isoformat(),
        "daily_usd_m": latest["total"],
        "status": latest["status"],
        "reported_funds": latest["reported"],
        "missing_funds": latest["missing"],
        "five_day_usd_m": round(sum(x["total"] for x in last5), 1),
        "five_day_dates": [x["date"].isoformat() for x in last5],
        "five_day_complete": last5_complete,
        "previous_five_day_usd_m": round(sum(x["total"] for x in prev5), 1) if prev5_complete else None,
        "previous_five_day_dates": [x["date"].isoformat() for x in prev5],
        "previous_five_day_complete": prev5_complete,
        "source_url": url,
        "daily_history": [{**r, "date": r["date"].isoformat()} for r in rows[-10:]],
    }


def coingecko_prices() -> dict:
    raw = fetch_json(COINGECKO)
    return {
        "BTC": {
            "price": float(raw["bitcoin"]["usd"]),
            "change24": float(raw["bitcoin"].get("usd_24h_change") or 0.0),
            "volume24": float(raw["bitcoin"].get("usd_24h_vol") or 0.0),
        },
        "ETH": {
            "price": float(raw["ethereum"]["usd"]),
            "change24": float(raw["ethereum"].get("usd_24h_change") or 0.0),
            "volume24": float(raw["ethereum"].get("usd_24h_vol") or 0.0),
        },
        "SOL": {
            "price": float(raw["solana"]["usd"]),
            "change24": float(raw["solana"].get("usd_24h_change") or 0.0),
            "volume24": float(raw["solana"].get("usd_24h_vol") or 0.0),
        },
    }


def gate_spot_prices() -> dict:
    result = {}
    for coin in ("BTC", "ETH", "SOL"):
        pair = f"{coin}_USDT"
        rows = fetch_json(
            "https://api.gateio.ws/api/v4/spot/tickers?"
            + urllib.parse.urlencode({"currency_pair": pair})
        )
        if not isinstance(rows, list) or not rows:
            raise RuntimeError(f"Gate.io spot ticker empty: ${pair}")
        row = rows[0]
        result[coin] = {
            "price": float(row["last"]),
            "change24": float(row.get("change_percentage") or 0.0),
            "volume24": float(row.get("quote_volume") or 0.0),
        }
    return result


def coinbase_prices() -> dict:
    result = {}
    for coin in ("BTC", "ETH", "SOL"):
        raw = fetch_json(
            "https://api.coinbase.com/v2/exchange-rates?"
            + urllib.parse.urlencode({"currency": coin})
        )
        rates = ((raw.get("data") or {}).get("rates") or {})
        if "USD" not in rates:
            raise RuntimeError(f"Coinbase USD rate missing: ${coin}")
        result[coin] = {"price": float(rates["USD"])}
    return result


def combine_spot_prices(source_map: dict[str, dict]) -> dict:
    combined = {}
    all_verified = True
    source_names = sorted(source_map)
    for coin in ("BTC", "ETH", "SOL"):
        quotes = []
        details = {}
        for source, values in source_map.items():
            row = values.get(coin) or {}
            price = row.get("price")
            if price is None:
                continue
            value = float(price)
            if value <= 0:
                continue
            quotes.append(value)
            details[source] = value

        if not quotes:
            all_verified = False
            continue

        consensus = float(statistics.median(quotes))
        dispersion_pct = (
            (max(quotes) - min(quotes)) / consensus * 100.0
            if len(quotes) >= 2 and consensus > 0
            else None
        )
        verified = len(quotes) >= 2 and dispersion_pct is not None and dispersion_pct <= 0.75
        all_verified = all_verified and verified

        change24 = None
        volume24 = None
        for preferred in ("CoinGecko", "Gate.io Spot"):
            row = (source_map.get(preferred) or {}).get(coin) or {}
            if row.get("change24") is not None and change24 is None:
                change24 = float(row["change24"])
            if row.get("volume24") is not None and volume24 is None:
                volume24 = float(row["volume24"])

        combined[coin] = {
            "usd": consensus,
            "change24": change24,
            "volume24": volume24,
            "verified": verified,
            "source_count": len(quotes),
            "sources": details,
            "dispersion_pct": dispersion_pct,
        }

    return {
        "prices": combined,
        "price_verified": all_verified and len(combined) == 3,
        "price_sources": source_names,
    }


def crypto_snapshot() -> tuple[dict, list[str]]:
    result = {}
    errors = []
    price_sources = {}
    for source_name, loader in (
        ("CoinGecko", coingecko_prices),
        ("Coinbase", coinbase_prices),
        ("Gate.io Spot", gate_spot_prices),
    ):
        try:
            price_sources[source_name] = loader()
        except Exception as exc:
            errors.append(f"{source_name}: {exc}")

    deriv = {}
    for coin in ("BTC", "ETH", "SOL"):
        contract = f"{coin}_USDT"
        try:
            info = fetch_json(f"https://api.gateio.ws/api/v4/futures/usdt/contracts/{contract}")
            stats = fetch_json(
                "https://api.gateio.ws/api/v4/futures/usdt/contract_stats?"
                + urllib.parse.urlencode({"contract": contract, "interval": "5m", "limit": 1})
            )
            stat = stats[-1] if isinstance(stats, list) and stats else {}
            deriv[f"{coin}USDT"] = {
                "funding": float(info.get("funding_rate") or 0.0),
                "index_price": float(info.get("index_price") or 0.0),
                "mark_price": float(info.get("mark_price") or 0.0),
                "last_price": float(info.get("last_price") or 0.0),
                "open_interest": float(stat.get("open_interest") or info.get("position_size") or 0.0),
                "open_interest_value": float(stat.get("open_interest_usd") or 0.0),
                "turnover24h": float(info.get("trade_size") or 0.0),
                "source": "Gate.io Futures API",
            }
        except Exception as exc:
            errors.append(f"Gate.io {contract}: {exc}")
    result["derivatives"] = deriv

    combined = combine_spot_prices(price_sources)
    result.update(combined)
    result["price_trigger_ready"] = bool(
        ((combined.get("prices") or {}).get("BTC") or {}).get("verified")
    )

    for key, url in (("btc_etf", FARSIDE_BTC), ("eth_etf", FARSIDE_ETH)):
        try:
            result[key] = farside_flow(url)
        except Exception as exc:
            errors.append(f"{key}: {exc}")
    return result, errors


def _rate_result(rows: list[tuple], source: str) -> dict:
    if not rows:
        raise RuntimeError("10년물 유효 관측치 없음")
    unique = {}
    for day, value in rows:
        if day in unique and unique[day] != value:
            raise RuntimeError("10년물 동일 날짜 수치 충돌")
        unique[day] = value
    rows = sorted(unique.items())
    return {"date": rows[-1][0].isoformat(), "value": rows[-1][1],
            "source": source, "history": [{"date": d.isoformat(), "value": v} for d,v in rows[-45:]]}


def treasury_10y(url: str) -> dict:
    soup = BeautifulSoup(fetch(url, timeout=15).decode("utf-8", errors="replace"), "html.parser")
    parsed = []
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        index = None
        for row in rows:
            cells = [clean(x.get_text(" ", strip=True)) for x in row.find_all(["td", "th"])]
            if not cells:
                continue
            header_index = next((i for i, value in enumerate(cells) if re.fullmatch(r"10\s*[- ]?\s*(?:year|yr)s?(?:\s+.*)?", value.lower())), None)
            if header_index is not None:
                index = header_index
                continue
            if index is None or index >= len(cells):
                continue
            day = parse_date(cells[0])
            value = parse_number(cells[index])
            if day and value is not None and -20 < value < 30 and day <= dt.datetime.now(KST).date():
                parsed.append((day, value))
    return _rate_result(parsed, "미국 재무부")


def _fred_10y(series: str) -> dict:
    if series not in ("DGS10", "DFII10"):
        raise ValueError("Unexpected yield series")
    since = (dt.datetime.now(KST).date() - dt.timedelta(days=100)).isoformat()
    url = "https://fred.stlouisfed.org/graph/fredgraph.csv?" + urllib.parse.urlencode({"id": series, "cosd": since})
    raw = fetch(url, timeout=15, accept="text/csv").decode("utf-8-sig")
    rows = []
    reader = csv.DictReader(io.StringIO(raw))
    if series not in (reader.fieldnames or []):
        raise RuntimeError("FRED CSV 시계열 열 없음")
    for row in reader:
        day = parse_date(row.get("observation_date") or row.get("DATE") or "")
        value = parse_number(row.get(series) or "")
        if day and value is not None and -20 < value < 30 and day <= dt.datetime.now(KST).date():
            rows.append((day, value))
    return _rate_result(rows, "미국 연준 H.15 / FRED " + series)


def rates_snapshot() -> tuple[dict, list[str]]:
    out, errors = {}, []
    today = dt.datetime.now(KST)
    for key, base_url, series in (("nominal10y", TREASURY_NOMINAL, "DGS10"),
                                  ("real10y", TREASURY_REAL, "DFII10")):
        url = re.sub(r"field_tdr_date_value=\d{4}", f"field_tdr_date_value={today.year}", base_url)
        failure = []
        for loader in (lambda: treasury_10y(url), lambda: _fred_10y(series)):
            try:
                row = loader()
                if not _fresh_enough(row.get("date"), today, 4):
                    raise RuntimeError("금리 원천 최신성 검증 실패")
                out[key] = row
                if failure:
                    out[key]["fallback_reason"] = " | ".join(failure)
                break
            except Exception as exc:
                failure.append(str(exc))
        if key not in out:
            errors.append(key + ": " + " | ".join(failure))
    if len(out) == 2:
        # Compare only matching observation dates; preserve real published values.
        histories = [{r["date"]:r["value"] for r in out[k]["history"]} for k in ("nominal10y","real10y")]
        common = sorted(set(histories[0]) & set(histories[1]))
        if not common or not _fresh_enough(common[-1], today, 4):
            return {}, errors + ["금리 명목·실질 동일 관측일 확보 실패"]
        for i,key in enumerate(("nominal10y","real10y")):
            out[key]["date"] = common[-1]
            out[key]["value"] = histories[i][common[-1]]
            out[key]["history"] = [{"date": d, "value": histories[i][d]} for d in common]
    return out, errors


def discover_nvidia_10q() -> str:
    html_text = fetch(NVIDIA_HOME, 30, "text/html").decode("utf-8", errors="replace")
    soup = BeautifulSoup(html_text, "html.parser")
    candidates = []
    for anchor in soup.find_all("a", href=True):
        label = clean(anchor.get_text(" ", strip=True))
        href = urljoin(NVIDIA_HOME, anchor.get("href") or "")
        if re.search(r"\b10-Q\b", label, re.I) and href:
            candidates.append(href)
    if candidates:
        pdfs = [x for x in candidates if ".pdf" in x.lower()]
        return (pdfs or candidates)[0]
    return NVIDIA_CURRENT_10Q_FALLBACK


def _first_pair_millions(text: str, label_pattern: str) -> tuple[float | None, float | None]:
    match = re.search(
        label_pattern + r"\s+\$?\s*([\d,]+)\s+\$?\s*([\d,]+)",
        text,
        flags=re.I,
    )
    if not match:
        return None, None
    return float(match.group(1).replace(",", "")), float(match.group(2).replace(",", ""))


def _quarter_four_values(text: str, label_pattern: str) -> tuple[float | None, float | None]:
    match = re.search(
        label_pattern
        + r"\s+\$?\s*([\d,]+)\s+\$?\s*([\d,]+)\s+\$?\s*([\d,]+)\s+\$?\s*([\d,]+)",
        text,
        flags=re.I,
    )
    if not match:
        return None, None
    return float(match.group(1).replace(",", "")), float(match.group(2).replace(",", ""))


def _billion(text: str, pattern: str) -> float | None:
    match = re.search(pattern, text, flags=re.I | re.S)
    return float(match.group(1)) if match else None


def nvidia_ir_snapshot(old_nv: dict | None = None) -> tuple[dict, list[str]]:
    old_nv = old_nv or {}
    errors = []
    out = {}
    try:
        q10_url = discover_nvidia_10q()
        out["q10_url"] = q10_url
        if q10_url == old_nv.get("q10_url") and old_nv.get("parsed_ok") and int(old_nv.get("parser_version") or 0) >= 3:
            kept = dict(old_nv)
            kept.pop("stale_due_to_error", None)
            kept["checked_at_kst"] = dt.datetime.now(KST).isoformat(timespec="seconds")
            return kept, errors

        pdf = fetch(q10_url, 45, "application/pdf")
        reader = PdfReader(io.BytesIO(pdf))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
        compact = re.sub(r"[ \t]+", " ", text)

        ar, ar_prev = _first_pair_millions(compact, r"Accounts receivable, net")
        revenue, revenue_prev = _quarter_four_values(compact, r"Revenue")
        net_income, net_income_prev = _quarter_four_values(compact, r"Net income")

        out.update({
            "parsed_ok": all(v is not None for v in (ar, ar_prev, revenue, revenue_prev)),
            "parser_version": 3,
            "q10_sha256": hashlib.sha256(pdf).hexdigest(),
            "accounts_receivable_m": ar,
            "accounts_receivable_prev_m": ar_prev,
            "revenue_q_m": revenue,
            "revenue_q_prev_m": revenue_prev,
            "net_income_q_m": net_income,
            "net_income_q_prev_m": net_income_prev,
            "supply_commitments_b": _billion(
                compact,
                r"supply commitments[^.]{0,500}?to\s+\$?\s*([\d.]+)\s+billion",
            ),
            "ai_cloud_commitments_b": _billion(
                compact,
                r"commitments[^.]{0,250}typically six years[^.]{0,250}totaled\s+\$?\s*([\d.]+)\s+billion",
            ),
            "ai_cloud_guarantee_b": _billion(
                compact,
                r"maximum gross exposure under all agreements is\s+\$?\s*([\d.]+)\s+billion",
            ),
            "sb_energy_guarantee_b": _billion(
                compact,
                r"SB Energy.*?(?:capped at a total of|capped at)\s+\$?\s*([\d.]+)\s+billion",
            ),
            "equity_investments_b": _billion(
                compact,
                r"equity investments of\s+\$?\s*([\d.]+)\s+billion",
            ),
            "equity_commitments_b": _billion(
                compact,
                r"equity investment commitments of\s+\$?\s*([\d.]+)\s+billion",
            ),
            "customer_finance_language": bool(
                re.search(r"extended payment terms|financial guarantees|credit support|AI cloud", compact, flags=re.I)
            ),
            "checked_at_kst": dt.datetime.now(KST).isoformat(timespec="seconds"),
        })

        if not out["parsed_ok"]:
            errors.append("NVIDIA 10-Q 핵심 재무표 파싱 일부 실패")
    except Exception as exc:
        errors.append(f"NVIDIA IR 10-Q: {exc}")
        if old_nv:
            out = dict(old_nv)
            out["stale_due_to_error"] = True
            out["checked_at_kst"] = dt.datetime.now(KST).isoformat(timespec="seconds")
    return out, errors


def _earnings_period(title: str | None) -> tuple[int, int] | None:
    match = re.search(r"NVIDIA Announces Financial Results for (First|Second|Third|Fourth) Quarter(?: and)? Fiscal (\d{4})", clean(title), re.I)
    if not match:
        return None
    return int(match.group(2)), ("first", "second", "third", "fourth").index(match.group(1).lower()) + 1


def _earnings_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme == "https" and (
        (parsed.hostname == "nvidianews.nvidia.com" and parsed.path.startswith("/news/"))
        or (parsed.hostname == "investor.nvidia.com" and "/press-release-details/" in parsed.path)
    )


def _earnings_canonical_key(title: str | None) -> str | None:
    period = _earnings_period(title)
    if period is None:
        return None
    year, quarter = period
    name = ("first", "second", "third", "fourth")[quarter - 1]
    suffix = "-and" if quarter == 4 else ""
    url = f"https://nvidianews.nvidia.com/news/nvidia-announces-financial-results-for-{name}-quarter{suffix}-fiscal-{year}"
    return "source|" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]


def _earnings_candidates(source: str) -> list[dict]:
    if source == NVIDIA_EARNINGS_RSS:
        root = ET.fromstring(fetch(source, timeout=20, accept="application/rss+xml, text/xml, application/xml"))
        if root.tag.lower() != "rss" or root.find("channel") is None:
            raise ValueError("Invalid official RSS response")
        results = []
        for item in root.findall(".//item"):
            title, url = clean(item.findtext("title")), clean(item.findtext("link"))
            period = _earnings_period(title)
            if not period or not _earnings_url(url):
                continue
            try:
                stamp = parsedate_to_datetime(item.findtext("pubDate") or "")
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=dt.timezone.utc)
            except Exception:
                continue
            results.append({"title": title, "url": url, "period": period,
                            "date": stamp.astimezone(KST).date().isoformat(), "date_basis": "한국시간"})
        return results
    soup = BeautifulSoup(fetch(source, timeout=20, accept="text/html").decode("utf-8", errors="replace"), "html.parser")
    results = []
    for anchor in soup.find_all("a", href=True):
        url = urljoin(source, anchor.get("href") or "")
        if not _earnings_url(url):
            continue
        title = clean(anchor.get_text(" ", strip=True))
        period = _earnings_period(title) or _earnings_period(urllib.parse.urlparse(url).path.replace("-", " "))
        if not period:
            continue
        year, quarter = period
        ordinal = ("First", "Second", "Third", "Fourth")[quarter - 1]
        title = f"NVIDIA Announces Financial Results for {ordinal} Quarter" + (" and" if quarter == 4 else "") + f" Fiscal {year}"
        results.append({"title": title, "url": url, "period": period, "date": None, "date_basis": None})
    return results


def nvidia_earnings_snapshot(old_release: dict | None = None) -> tuple[dict, list[str]]:
    """Check the official archive/IR if RSS omits its quarterly entry; keep failed observations stale."""
    old = old_release or {}
    known = _earnings_period(old.get("title"))
    diagnostics = []
    for label, source in (("RSS", NVIDIA_EARNINGS_RSS),
                          ("공식 뉴스 보관함", NVIDIA_EARNINGS_ARCHIVE),
                          ("공식 재무보고서", NVIDIA_FINANCIAL_REPORTS)):
        try:
            entries = _earnings_candidates(source)
            if not entries:
                raise RuntimeError("No dated official quarterly result in RSS" if label == "RSS" else "No official quarterly result link")
            candidate = max(entries, key=lambda entry: (entry["period"], entry.get("date") or ""))
            period = candidate["period"]
            if known and period < known:
                raise RuntimeError("Official listing older than last verified fiscal period")
            url = candidate["url"]
            date, basis = candidate.get("date"), candidate.get("date_basis")
            if label == "RSS" and period == known and old.get("verified") and old.get("url") == url:
                result = dict(old)
            else:
                body = BeautifulSoup(fetch(url, timeout=25, accept="text/html").decode("utf-8", errors="replace"), "html.parser")
                article = body.get_text(" ", strip=True)
                if label != "RSS" and _earnings_period(article) != period:
                    raise RuntimeError("Official article fiscal-period mismatch")
                revenue = re.search(r"revenue(?: for the .*?)?\s+of\s+\$([\d,.]+)\s+billion", article, re.I)
                if not revenue:
                    raise RuntimeError("Cannot verify revenue in official release")
                if not date and period == known and old.get("date"):
                    date, basis = old["date"], old.get("date_basis") or "한국시간"
                if not date:
                    match = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+\d{4}\b", article)
                    if not match:
                        raise RuntimeError("Official publication date missing")
                    date = dt.datetime.strptime(match.group(0), "%B %d, %Y").date().isoformat()
                    basis = "회사 현지시간"
                if dt.date.fromisoformat(date) > dt.datetime.now(KST).date():
                    raise RuntimeError("Future-dated official result")
                result = {"title": candidate["title"], "url": url, "date": date, "date_basis": basis,
                          "revenue_b": float(revenue.group(1).replace(",", ""))}
            result.pop("stale_due_to_error", None)
            result.update({"verified": True, "fiscal_year": period[0], "fiscal_quarter": period[1],
                           "source": label, "checked_at_kst": dt.datetime.now(KST).isoformat(timespec="seconds"),
                           "rss_status": "정상" if label == "RSS" else "RSS 누락·오류, 공식 대체 원천 검증",
                           "source_diagnostics": diagnostics})
            if label == "RSS":
                result["rss_checked_at_kst"] = result["checked_at_kst"]
            return result, []
        except Exception as exc:
            diagnostics.append(f"{label}: {type(exc).__name__}: {exc}")
    retained = dict(old)
    retained.update({"verified": False, "stale_due_to_error": True, "rss_status": "전체 공식 원천 확인 실패",
                     "source_diagnostics": diagnostics,
                     "attempted_at_kst": dt.datetime.now(KST).isoformat(timespec="seconds")})
    return retained, ["NVIDIA 공식 실적발표 전체 원천 확인 실패: " + " | ".join(diagnostics)]


def google_news(query: str) -> list[dict]:
    params = {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"}
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(params)
    for attempt in range(2):
        try:
            root = ET.fromstring(fetch(url, timeout=12, accept="application/rss+xml, application/xml, text/xml"))
            if root.tag.lower() != "rss" or root.find("channel") is None:
                raise ValueError("Invalid Google News RSS response; not a successful empty search")
            break
        except Exception:
            if attempt:
                raise
            time.sleep(1)
    results = []
    for item in root.findall(".//item"):
        title = clean(item.findtext("title"))
        news_link = clean(item.findtext("link"))
        source_node = item.find("source")
        source = clean(source_node.text if source_node is not None else "")
        description = clean(item.findtext("description"))
        published = ""
        try:
            value = parsedate_to_datetime(item.findtext("pubDate") or "")
            if value.tzinfo is None:
                value = value.replace(tzinfo=dt.timezone.utc)
            published = value.astimezone(KST).isoformat(timespec="seconds")
        except Exception:
            pass
        if title and news_link:
            results.append({"title": title, "link": news_link, "source": source, "description": description, "published": published})
    return results


def company_bucket(text: str) -> str:
    lower = text.lower()
    for needle, value in (
        ("microsoft", "Microsoft"), ("meta", "Meta"), ("amazon", "Amazon"),
        ("alphabet", "Alphabet"), ("google", "Alphabet"), ("nvidia", "NVIDIA"),
        ("samsung", "삼성전자"), ("삼성전자", "삼성전자"),
        ("sk hynix", "SK하이닉스"), ("sk하이닉스", "SK하이닉스"),
        ("micron", "Micron"), ("kioxia", "Kioxia"),
    ):
        if needle in lower:
            return value
    return "산업"


def direction_bucket(category: str, text: str) -> str:
    lower = text.lower()
    if any(x in lower for x in ("cut", "lower", "reduce", "delay", "push out", "하향", "축소", "지연")):
        return "약화"
    if category in {"DRAM", "HBM", "NAND"}:
        if any(x in lower for x in ("oversupply", "surplus", "easing", "normalize", "과잉", "완화")):
            return "공급완화"
        if any(x in lower for x in ("shortage", "tight", "deficit", "공급부족", "타이트")):
            return "공급긴축"
    if any(x in lower for x in ("raise", "increase", "expand", "pull in", "상향", "증액", "확대", "앞당")):
        return "강화"
    if any(x in lower for x in ("buyback", "repurchase", "소각", "배당", "주주환원")):
        return "주주환원"
    return "변화"


def news_key(category: str, item: dict) -> str:
    norm = re.sub(r"[^0-9A-Za-z가-힣]+", " ", item["title"].lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    return hashlib.sha256(f"{category}|{norm}|{item.get('source','').lower()}".encode()).hexdigest()[:24]


def _event_tokens(title: str) -> set[str]:
    text = re.sub(r"\s+-\s+[^-]{1,80}$", "", title.lower())
    tokens = re.findall(r"[a-z0-9가-힣]+", text)
    stop = {
        "the", "a", "an", "of", "for", "to", "in", "on", "and", "or", "with",
        "says", "said", "report", "reports", "news", "stock", "shares",
        "전망", "관련", "보도", "기사", "업계", "시장",
    }
    return {x for x in tokens if len(x) >= 2 and x not in stop}


def _same_event(a: dict, b: dict) -> bool:
    if a["category"] != b["category"] or a["company"] != b["company"]:
        return False
    if a["direction"] != b["direction"]:
        return False
    ta, tb = _event_tokens(a["title"]), _event_tokens(b["title"])
    if not ta or not tb:
        return False
    overlap = len(ta & tb) / max(1, len(ta | tb))
    nums_a = set(re.findall(r"\b\d+(?:\.\d+)?%?\b", a["title"]))
    nums_b = set(re.findall(r"\b\d+(?:\.\d+)?%?\b", b["title"]))
    number_match = bool(nums_a & nums_b)
    return overlap >= 0.30 or (overlap >= 0.20 and number_match)


def high_signal_news(old_seen: set[str]) -> tuple[list[dict], set[str], list[str]]:
    now = dt.datetime.now(KST)
    cutoff = now - dt.timedelta(hours=72)
    all_seen = set(old_seen)
    candidates, errors = [], []
    for category, queries in NEWS_QUERIES.items():
        for query in queries:
            try:
                rows = google_news(query)
            except Exception as exc:
                errors.append(f"{category}: {exc}")
                continue
            for item in rows:
                try:
                    published = dt.datetime.fromisoformat(item["published"]) if item["published"] else None
                except Exception:
                    published = None
                if published is None:
                    continue
                if published.tzinfo is None:
                    published = published.replace(tzinfo=KST)
                if published < cutoff or published > now + dt.timedelta(minutes=5):
                    continue
                blob = f"{item['title']} {item['description']} {item['source']}".lower()
                if not any(x in blob for x in CHANGE_WORDS):
                    continue
                if not any(x in blob for x in TRUSTED):
                    continue
                key = news_key(category, item)
                item.update({
                    "category": category,
                    "key": key,
                    "company": company_bucket(blob),
                    "direction": direction_bucket(category, blob),
                    "officialish": any(x in item["source"].lower() for x in OFFICIALISH),
                })
                candidates.append(item)

    selected = []
    for item in candidates:
        if item["key"] in old_seen:
            continue
        corroborators = [
            other for other in candidates
            if other["key"] != item["key"]
            and other.get("source", "").lower() != item.get("source", "").lower()
            and _same_event(item, other)
        ]
        sources = {item.get("source", "")}
        sources.update(x.get("source", "") for x in corroborators if x.get("source"))
        official_count = int(bool(item.get("officialish"))) + sum(int(bool(x.get("officialish"))) for x in corroborators)
        trusted_count = len({x.lower() for x in sources if x})
        # Variable investment information is emitted only after same-event corroboration.
        if trusted_count < 2:
            continue
        if official_count == 0 and not any(
            any(t in (x.get("source") or "").lower() for t in ("reuters", "bloomberg", "trendforce", "yonhap", "연합뉴스"))
            for x in [item] + corroborators
        ):
            continue
        item["cross_sources"] = sorted(sources)[:4]
        selected.append(item)

    # Same event can appear several times. Keep one highest-quality/newest representative.
    deduped = []
    for item in sorted(selected, key=lambda x: x.get("published") or "", reverse=True):
        if any(_same_event(item, kept) for kept in deduped):
            continue
        item["link"] = decode_google_news(item.get("link") or "")
        deduped.append(item)
    # Discovery does not acknowledge delivery. Only rendered events are
    # checkpointed in main, after translation and final send filtering.
    for emitted in deduped[:8]:
        emitted["event_seen_keys"] = sorted({
            candidate["key"] for candidate in candidates
            if _same_event(emitted, candidate)
        })
    return deduped[:8], all_seen, errors


def rendered_news_keys(news_items: list[dict], signals: list[tuple]) -> set[str]:
    rendered = {(signal[0], signal[5]) for signal in signals if signal[5]}
    return {
        key
        for item in news_items
        if (item.get("category"), item.get("link")) in rendered
        for key in item.get("event_seen_keys", [])
    }


def btc_threshold_zone(crypto: dict) -> str | None:
    btc = ((crypto.get("prices") or {}).get("BTC") or {})
    if not bool(btc.get("verified")) or not bool(crypto.get("price_trigger_ready")):
        return None
    sources = btc.get("sources") or {}
    values = [float(v) for v in sources.values() if v is not None and float(v) > 0]
    if len(values) < 2:
        return None
    if all(v > BTC_LINE for v in values):
        return "above"
    if all(v < BTC_LINE for v in values):
        return "below"
    return "mixed"


def _parse_state_dt(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=KST)
        return parsed.astimezone(KST)
    except Exception:
        return None


def advance_btc_threshold_state(
    old_state: dict | None,
    crypto: dict,
    now: dt.datetime,
) -> tuple[dict, dict | None]:
    """Require a true spot quorum and persistence before confirming an 85k regime change."""
    old_state = old_state or {}
    btc = ((crypto.get("prices") or {}).get("BTC") or {})
    price = btc.get("usd")
    verified = bool(btc.get("verified")) and bool(crypto.get("price_trigger_ready"))

    state = {
        "confirmed_side": old_state.get("confirmed_side"),
        "last_confirmed_at": old_state.get("last_confirmed_at"),
        "last_confirmed_price": old_state.get("last_confirmed_price"),
        "candidate_side": old_state.get("candidate_side"),
        "candidate_count": int(old_state.get("candidate_count") or 0),
        "candidate_first_seen": old_state.get("candidate_first_seen"),
        "candidate_first_price": old_state.get("candidate_first_price"),
    }

    def clear_candidate() -> None:
        state["candidate_side"] = None
        state["candidate_count"] = 0
        state["candidate_first_seen"] = None
        state["candidate_first_price"] = None

    if not verified or price is None:
        clear_candidate()
        return state, None

    price = float(price)
    zone = btc_threshold_zone(crypto)
    confirmed = state.get("confirmed_side")

    if confirmed not in {"above", "below"}:
        if zone not in {"above", "below"}:
            clear_candidate()
            return state, None
        confirmed = zone
        state["confirmed_side"] = confirmed
        state["last_confirmed_at"] = now.isoformat(timespec="seconds")
        state["last_confirmed_price"] = price
        clear_candidate()
        return state, None

    if zone == "mixed" or zone is None:
        clear_candidate()
        return state, None

    if zone == confirmed:
        clear_candidate()
        return state, None

    if state.get("candidate_side") == zone:
        first_seen = _parse_state_dt(state.get("candidate_first_seen")) or now
        first_price = float(state.get("candidate_first_price") or price)
        count = int(state.get("candidate_count") or 0) + 1
    else:
        first_seen = now
        first_price = price
        count = 1

    state["candidate_side"] = zone
    state["candidate_count"] = count
    state["candidate_first_seen"] = first_seen.isoformat(timespec="seconds")
    state["candidate_first_price"] = first_price

    elapsed = max(0.0, (now - first_seen).total_seconds())
    if count < BTC_CONFIRM_OBSERVATIONS or elapsed < BTC_CONFIRM_MIN_SECONDS:
        return state, None

    event = {
        "from_side": confirmed,
        "to_side": zone,
        "first_price": first_price,
        "confirmed_price": price,
        "observations": count,
        "elapsed_seconds": elapsed,
    }
    state["confirmed_side"] = zone
    state["last_confirmed_at"] = now.isoformat(timespec="seconds")
    state["last_confirmed_price"] = price
    clear_candidate()
    return state, event


def _signal_delivery_key(signal: tuple, snapshot: dict, now: dt.datetime) -> str:
    axis, headline, details, _meaning, _next, url = signal
    crypto = snapshot.get("crypto") or {}
    coin_match = re.match(r"^(BTC|ETH) ETF ", headline) if axis == "암호화폐" else None
    if coin_match:
        coin = coin_match.group(1)
        flow = crypto.get("btc_etf" if coin == "BTC" else "eth_etf") or {}
        if "집계 정정" in headline:
            return _etf_revision_key(coin, flow)
        kind = "flow5_flip" if "전환" in headline else "large_daily"
        value = flow.get("five_day_usd_m" if kind == "flow5_flip" else "daily_usd_m")
        side = "out" if value is not None and float(value) < 0 else "in"
        return f"{coin}|{flow.get('date') or 'unknown'}|{kind}|{side}"
    if "85,000달러" in headline:
        side = "up" if "상향 돌파" in headline else "down"
        return f"btc85|{now.date().isoformat()}|{side}"
    if axis == "나스닥 할인율" and "과거 누락 복구" in headline:
        day = re.search(r"\d{4}-\d{2}-\d{2}", headline)
        if day:
            return "rates|historical|" + day.group()
    if axis in {"감시원천 이상", "감시원천 복구"}:
        return f"source|{now.date().isoformat()}|{headline}"
    if axis == "NVIDIA 수요의 질" and "신규 분기 공식 실적발표" in headline:
        canonical = _earnings_canonical_key((snapshot.get("nvidia_earnings") or {}).get("title"))
        if canonical:
            return canonical
    if url:
        return "source|" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
    payload = json.dumps([axis, headline, details], ensure_ascii=False)
    return "event|" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def _blocked_delivery_keys() -> set[str]:
    ledger = ROOT / "data" / "wonyotti_90d_thesis_delivery_ledger.json"
    if not ledger.exists():
        return set()
    data = json.loads(ledger.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("pending"), dict) or not isinstance(data.get("delivered"), dict):
        raise RuntimeError("Wonyotti delivery ledger corrupt: fail closed")
    return set(data["pending"]) | set(data["delivered"])



def _etf_revision_key(coin, flow):
    values = [flow.get("date"), flow.get("daily_usd_m"), flow.get("five_day_usd_m"), flow.get("previous_five_day_usd_m")]
    return f"{coin}|{flow.get('date')}|revision|" + hashlib.sha256(json.dumps(values,separators=(",",":")).encode()).hexdigest()[:16]


def build_signals(old: dict, new: dict, news_items: list[dict], btc_threshold_event: dict | None = None) -> list[tuple]:
    signals = []

    old_crypto, new_crypto = old.get("crypto") or {}, new.get("crypto") or {}
    if btc_threshold_event:
        direction = "상향 돌파" if btc_threshold_event.get("to_side") == "above" else "하향 이탈"
        first_price = float(btc_threshold_event.get("first_price") or 0.0)
        confirmed_price = float(btc_threshold_event.get("confirmed_price") or 0.0)
        observations = int(btc_threshold_event.get("observations") or 0)
        elapsed_min = float(btc_threshold_event.get("elapsed_seconds") or 0.0) / 60.0
        signals.append((
            "암호화폐",
            f"BTC가 85,000달러 기준선을 {direction} — 지속 확인",
            f"1차 ${first_price:,.0f} → 확인 ${confirmed_price:,.0f} · 현물원천 전부 같은 방향 · 연속 {observations}회 · {elapsed_min:.1f}분 지속",
            "한 번의 기준선 터치가 아니라 복수 현물 원천과 시간 지속성이 확인된 가격 레짐 변화",
            "BTC·ETH ETF 5영업일 흐름과 펀딩·미결제약정이 같은 방향으로 확인되는지",
            None,
        ))

    for key, label in (("btc_etf", "BTC"), ("eth_etf", "ETH")):
        before, after = old_crypto.get(key) or {}, new_crypto.get(key) or {}
        new5 = after.get("five_day_usd_m")
        previous_full5 = after.get("previous_five_day_usd_m")
        daily = after.get("daily_usd_m")
        if new5 is None or daily is None or previous_full5 is None:
            continue
        if not bool(after.get("trigger_ready")) or after.get("status") != "complete":
            continue
        if not bool(after.get("five_day_complete")) or not bool(after.get("previous_five_day_complete")):
            continue
        before_daily = before.get("daily_usd_m")
        changed = (
            after.get("date") != before.get("date")
            or after.get("status") != before.get("status")
            or before_daily is None
            or abs(float(daily) - float(before_daily)) >= 10
            or bool(after.get("five_day_complete")) != bool(before.get("five_day_complete"))
            or bool(after.get("previous_five_day_complete")) != bool(before.get("previous_five_day_complete"))
            or (before.get("five_day_usd_m") is not None
                and abs(float(new5) - float(before["five_day_usd_m"])) >= 10)
            or (before.get("previous_five_day_usd_m") is not None
                and abs(float(previous_full5) - float(before["previous_five_day_usd_m"])) >= 10)
        )
        prior_reported = any(k.startswith(f"{label}|{after.get('date')}|") for k in (old.get("etf_notified_event_keys") or []))
        if prior_reported and before.get("date") == after.get("date") and before.get("status") == "complete" and before.get("five_day_complete"):
            before5 = before.get("five_day_usd_m")
            if before_daily is not None and before5 is not None and (abs(float(daily)-float(before_daily)) >= 10 or abs(float(new5)-float(before5)) >= 10):
                signals.append(("암호화폐", f"{label} ETF {after['date']} 확정 집계 정정",
                                f"일간 {float(before_daily):+,.1f}백만달러 → {float(daily):+,.1f}백만달러; 최근 5거래일 {float(before5):+,.1f}백만달러 → {float(new5):+,.1f}백만달러 (정정 집계)",
                                "동일 거래일의 실제 확정 집계 변경이며 새로운 거래일 자금 유출입은 아님",
                                "운용사 최종 집계의 추가 정정 및 이후 ETF 자금 방향", after.get("source_url")))
                continue
        flip = float(previous_full5) * float(new5) < 0 and (
            abs(float(new5)) >= 100 or abs(float(daily)) >= 300
        )
        big_day = abs(float(daily)) >= 500
        if not changed or not (flip or big_day):
            continue

        complete5 = bool(after.get("five_day_complete"))
        stage = "확정" if complete5 else "잠정·추가 집계 중"
        signal_direction = "순유출" if float(new5) < 0 else "순유입"
        if flip:
            prior_direction = "순유입" if float(previous_full5) > 0 else "순유출"
            headline = f"{label} ETF 최근 5거래일 {prior_direction}에서 {signal_direction}{'으로' if signal_direction == '순유입' else '로'} 전환"
        else:
            direction_day = "순유출" if float(daily) < 0 else "순유입"
            headline = f"{label} ETF 당일 큰 규모의 {direction_day}"

        prev_dates = after.get("previous_five_day_dates") or []
        curr_dates = after.get("five_day_dates") or []
        prev_period = f"{prev_dates[0]}~{prev_dates[-1]}" if len(prev_dates) == 5 else "직전 완료 기간"
        curr_period = f"{curr_dates[0]}~{curr_dates[-1]}" if len(curr_dates) == 5 else "최근 기간"
        details = (
            f"이전 5거래일({prev_period}) {float(previous_full5):+,.1f}백만달러 "
            f"→ 최근 5거래일({curr_period}) {float(new5):+,.1f}백만달러; "
            f"최신 거래일 {float(daily):+,.1f}백만달러 ({stage})"
        )
        signals.append((
            "암호화폐",
            headline,
            details,
            "ETF 자금흐름 변화로 단기 매수·매도 압력의 방향을 재평가",
            "가격·ETF 5거래일 방향이 함께 유지되는지, 반대 흐름으로 돌아서는지",
            after.get("source_url"),
        ))

    previous_release = old.get("nvidia_earnings") or {}
    latest_release = new.get("nvidia_earnings") or {}
    old_period = _earnings_period(previous_release.get("title"))
    new_period = _earnings_period(latest_release.get("title"))
    if latest_release.get("verified") and new_period and (old_period is None or new_period > old_period):
        try:
            age_days = (dt.datetime.now(KST).date() - dt.date.fromisoformat(latest_release["date"])).days
        except Exception:
            age_days = 999
        if 0 <= age_days <= 14:
            label = "NVIDIA 신규 분기 공식 실적발표 확인"
            if not previous_release.get("url"):
                label += " · 기존 감시 누락 공식 발표 보완"
            signals.append((
                "NVIDIA 수요의 질", label,
                f"{latest_release.get('date_basis') or '한국시간'} 발표일 {latest_release['date']} · {latest_release['title']} · 매출 {latest_release['revenue_b']:.1f}십억달러 (회사 발표, 10-Q 아님)",
                "기존 10-Q와 새로운 실적발표를 구별하고 고객금융·현금회수 변화를 후속 공시에서 검증",
                "NVIDIA 신규 10-Q 공시 및 매출채권·영업현금흐름 확인",
                latest_release["url"],
            ))


    old_deriv, new_deriv = old_crypto.get("derivatives") or {}, new_crypto.get("derivatives") or {}
    for symbol in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        before, after = old_deriv.get(symbol) or {}, new_deriv.get(symbol) or {}
        if before.get("open_interest") and after.get("open_interest") and after.get("funding") is not None:
            oi_change = (float(after["open_interest"]) / float(before["open_interest"]) - 1.0) * 100.0
            coin = symbol.replace("USDT", "")
            price_change = (((new_crypto.get("prices") or {}).get(coin) or {}).get("change24"))
            if abs(oi_change) >= 12 and (abs(float(after["funding"])) >= 0.0005 or (price_change is not None and abs(price_change) >= 4)):
                signals.append(("암호화폐", f"{coin} 파생 레버리지 변화 확대", f"미결제약정 {oi_change:+.1f}%, 펀딩 {float(after['funding'])*100:+.4f}%, 24시간 가격 {fmt_pct(price_change)}", "현물 주목도 회복인지 레버리지 추격인지 구분해야 하는 구간", "현물 거래대금·ETF 자금흐름 동행 여부", None))

    old_rates, new_rates = old.get("rates") or {}, new.get("rates") or {}
    old_nom, new_nom = old_rates.get("nominal10y") or {}, new_rates.get("nominal10y") or {}
    old_real, new_real = old_rates.get("real10y") or {}, new_rates.get("real10y") or {}
    if (not old_nom.get("date") or not old_real.get("date") or not (old.get("health") or {}).get("rates", True)) and (new.get("health") or {}).get("rates"):
        # On recovery compare only the preceding common official observation, not the outage gap.
        nominal_history = {r["date"]: r["value"] for r in new_nom.get("history", [])}
        real_history = {r["date"]: r["value"] for r in new_real.get("history", [])}
        common = sorted(d for d in nominal_history.keys() & real_history.keys() if d < new_nom.get("date", ""))
        if common:
            d = common[-1]
            old_nom, old_real = {"date": d, "value": nominal_history[d]}, {"date": d, "value": real_history[d]}
    if (
        old_nom.get("date") and new_nom.get("date")
        and old_real.get("date") and new_real.get("date")
        and old_nom["date"] < new_nom["date"]
        and old_real["date"] < new_real["date"]
        and old_nom["date"] == old_real["date"]
        and new_nom["date"] == new_real["date"]
        and not new_nom.get("stale_due_to_error") and not new_real.get("stale_due_to_error")
    ):
        nominal_bp = round((float(new_nom["value"]) - float(old_nom["value"])) * 100.0, 6)
        real_bp = round((float(new_real["value"]) - float(old_real["value"])) * 100.0, 6)
        material = (
            abs(nominal_bp) >= 15
            or abs(real_bp) >= 10
            or (nominal_bp * real_bp > 0 and abs(nominal_bp) >= 10 and abs(real_bp) >= 10)
        )
        if material:
            direction = "상승" if nominal_bp > 0 and real_bp > 0 else "하락" if nominal_bp < 0 and real_bp < 0 else "혼조"
            signals.append((
                "나스닥 할인율",
                f"미국 10년 명목·실질금리 동반 {direction}",
                f"명목 {old_nom['value']:.2f}% → {new_nom['value']:.2f}% ({nominal_bp:+.1f}bp), 실질 {old_real['value']:.2f}% → {new_real['value']:.2f}% ({real_bp:+.1f}bp)",
                "실질금리 상승은 미래이익 현재가치를 낮추는 할인율 역풍이고, 하락은 반대로 성장주 재평가 여지",
                "Fed·물가·고용과 빅테크 실적·AI 설비투자 가이던스",
                None,
            ))

    old_nv, new_nv = old.get("nvidia_sec") or {}, new.get("nvidia_sec") or {}
    old_q10 = old_nv.get("q10_url")
    new_q10 = new_nv.get("q10_url")
    if old_q10 and new_q10 and old_q10 != new_q10 and new_nv.get("parsed_ok"):
        def chg(a, b):
            if a is None or b in (None, 0):
                return None
            return (float(a) / float(b) - 1.0) * 100.0

        ar_yoy = chg(new_nv.get("accounts_receivable_m"), new_nv.get("accounts_receivable_prev_m"))
        rev_yoy = chg(new_nv.get("revenue_q_m"), new_nv.get("revenue_q_prev_m"))
        pieces = [
            f"매출채권 {fmt_usd((new_nv.get('accounts_receivable_m') or 0)*1_000_000)} (직전 회계연도말 대비 {fmt_pct(ar_yoy)})",
            f"분기 매출 {fmt_usd((new_nv.get('revenue_q_m') or 0)*1_000_000)} ({fmt_pct(rev_yoy)} YoY)",
        ]
        for key, label in (
            ("supply_commitments_b", "공급·생산능력 약정"),
            ("ai_cloud_commitments_b", "AI cloud 약정"),
            ("ai_cloud_guarantee_b", "AI cloud 보증"),
            ("sb_energy_guarantee_b", "SB Energy 보증"),
        ):
            value = new_nv.get(key)
            if value is not None:
                pieces.append(f"{label} {value:,.1f}십억달러")
        signals.append((
            "NVIDIA 수요의 질",
            "NVIDIA 신규 10-Q 감지 — 고객금융·매출채권·현금회수 구조 재검증",
            " · ".join(pieces),
            "서한의 NVIDIA 고객지원 우려를 회계 부정이 아니라 수요의 질·현금회수·보증 노출로 공식 재검증",
            "영업현금흐름·매출채권 증가율 vs 매출 증가율·AI cloud 약정·보증 변화",
            new_q10,
        ))

    if old_nv.get("parsed_ok") and new_nv.get("parsed_ok") and old_q10 == new_q10:
        old_ar = old_nv.get("accounts_receivable_m")
        new_ar = new_nv.get("accounts_receivable_m")
        if old_ar and new_ar and old_ar != new_ar:
            signals.append((
                "NVIDIA 수요의 질",
                "동일 10-Q 기준 NVIDIA 매출채권 숫자 재파싱 변화 감지",
                f"{old_ar:,.0f}백만달러 → {new_ar:,.0f}백만달러",
                "원문 파싱 또는 원문 수정 가능성이 있어 즉시 검산 필요",
                "NVIDIA Investor Relations 10-Q PDF와 SEC 원문 대조",
                new_q10,
            ))

    for item in news_items:
        translated = translate_to_korean(item["title"])
        if not translated:
            continue
        category = item["category"]
        direction = item["direction"]
        if category in {"DRAM", "HBM", "NAND"}:
            if direction == "공급긴축":
                meaning = f"{category} 공급 타이트 지속 가설 강화"
            elif direction == "공급완화":
                meaning = f"{category} 공급 완화 시점이 앞당겨질 가능성"
            else:
                meaning = f"{category} 가격·공급·생산능력 기준선 재검증 필요"
        elif category == "빅테크 AI 설비투자":
            meaning = "AI 설비투자와 가속기 수요의 중기 경로를 바꿀 수 있는 신호"
        else:
            meaning = "삼성전자·SK하이닉스 실제 주주환원 규모와 집행 속도 재검증 필요"
        sources = ", ".join(item.get("cross_sources") or [item.get("source", "")])
        signals.append((category, translated, f"{item['company']} · {direction} · 교차 출처 {sources}", meaning, "공식 공시·실적자료·기업설명자료의 수치와 일정", item.get("link")))

    unique, seen = [], set()
    for signal in signals:
        fingerprint = (signal[0], re.sub(r"\W+", "", signal[1].lower())[:120])
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        unique.append(signal)
    return unique


def link(url: str | None) -> str:
    if not url:
        return ""
    return f'<a href="{html.escape(url, quote=True)}">원문</a>'


def _read_official_fx(target: str | None) -> dict | None:
    """Use date-valid official USD/KRW; never reinterpret an ETF trading date as FX date."""
    if not target:
        return None
    needed = dt.date.fromisoformat(target)
    try:
        source = ROOT / "data" / "korea_market_stress_watch_state.json"
        state = json.loads(source.read_text(encoding="utf-8"))
        row = (((state.get("snapshot") or {}).get("usdkrw") or {}).get("ecos_official") or {})
        day = dt.date.fromisoformat(str(row.get("date") or ""))
        rate = float(row.get("value") or 0.0)
        if (
            row.get("stat_code") == "731Y001"
            and row.get("item_code") == "0000001"
            and 0 <= (needed - day).days <= 4
            and 800.0 <= rate <= 2500.0
        ):
            return {"rate": rate, "date": day.isoformat(), "source": "한국은행 ECOS", "method": "직접 고시"}
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        pass

    # Independent official fallback: ECB KRW/EUR divided by USD/EUR on the same date.
    # Never call this an intraday Seoul market quote.
    try:
        url = (
            "https://data-api.ecb.europa.eu/service/data/"
            "EXR/D.USD+KRW.EUR.SP00.A?lastNObservations=5&format=csvdata"
        )
        raw = fetch(url, timeout=15, accept="text/csv").decode("utf-8-sig", errors="strict")
        rows = csv.DictReader(io.StringIO(raw))
        daily = {}
        for row in rows:
            currency = (row.get("CURRENCY") or "").strip()
            if currency not in {"USD", "KRW"}:
                continue
            day = dt.date.fromisoformat(str(row["TIME_PERIOD"]).strip())
            value = float(row["OBS_VALUE"])
            if value > 0:
                daily.setdefault(day, {})[currency] = value
        for day, pair in sorted(daily.items(), reverse=True):
            if 0 <= (needed - day).days <= 4 and {"USD", "KRW"} <= pair.keys():
                cross = pair["KRW"] / pair["USD"]
                if 800.0 <= cross <= 2500.0:
                    return {
                        "rate": round(cross, 4),
                        "date": day.isoformat(),
                        "source": "유럽중앙은행 ECB",
                        "method": "KRW/EUR ÷ USD/EUR 교차환산",
                    }
    except Exception:
        pass
    return None


_KRW_USD_TOKEN = re.compile(
    r"(?<![0-9A-Za-z가-힣])"
    r"(?P<value>"
    r"[+-]?\$\s*\d[\d,]*(?:\.\d+)?\s*[KMBT]?"
    r"|[+-]?(?:\d[\d,]*(?:\.\d+)?(?:십억|백만|조|억|만|천|백))+(?:\d[\d,]*(?:\.\d+)?)?달러"
    r"|[+-]?\d[\d,]*(?:\.\d+)?달러"
    r")"
)


def _usd_token_value(value: str) -> float:
    token = value.replace(",", "").replace(" ", "").strip()
    sign = -1 if token.startswith("-") else 1
    token = token.lstrip("+-")
    if token.startswith("$"):
        size = {"T": 1e12, "B": 1e9, "M": 1e6, "K": 1e3}
        core = token[1:]
        factor = size.get(core[-1:].upper(), 1.0)
        if factor != 1:
            core = core[:-1]
        return sign * float(core) * factor
    if not token.endswith("달러"):
        raise ValueError("not USD currency")
    core = token[:-2]
    unit = {"조": 1e12, "십억": 1e9, "억": 1e8, "백만": 1e6, "만": 1e4, "천": 1e3, "백": 1e2}
    matches = list(re.finditer(r"(\d+(?:\.\d+)?)(십억|백만|조|억|만|천|백)", core))
    if not matches:
        return sign * float(core)
    amount = sum(float(m.group(1)) * unit[m.group(2)] for m in matches)
    cursor = 0
    for m in matches:
        if m.start() != cursor:
            raise ValueError("unsupported compound amount")
        cursor = m.end()
    if cursor < len(core):
        amount += float(core[cursor:])
    return sign * amount


def _krw_display(krw: float) -> str:
    mark = "-" if krw < 0 else ""
    value = abs(float(krw))
    if value < 10000:
        return mark + f"{round(value):,.0f}원"
    ten_thousands = int(round(value / 10000))
    jo, residue = divmod(ten_thousands, 100_000_000)
    eok, man = divmod(residue, 10000)
    parts = []
    if jo:
        parts.append(f"{jo:,}조")
    if eok:
        parts.append(f"{eok:,}억")
    if man or not parts:
        parts.append(f"{man:,}만")
    return mark + " ".join(parts) + "원"


def _append_krw_to_text(body: str, fx: dict | None) -> str:
    """Annotate all watcher USD amounts in text nodes, leaving HTML tags/links intact."""
    if not fx or not (800 <= float(fx.get("rate") or 0) <= 2500):
        return body
    rate = float(fx["rate"])

    def sub(match: re.Match) -> str:
        val = match.group("value")
        remainder = match.string[match.end():]
        # Preserve exchange rate notation and prevent duplicate KRW annotations.
        if remainder.startswith("=") or remainder.startswith("(약 "):
            return val
        dollars = _usd_token_value(val)
        return val + "(약 " + _krw_display(dollars * rate) + ")"

    parts = re.split(r"(<[^>]+>)", body)
    return "".join(part if part.startswith("<") and part.endswith(">") else _KRW_USD_TOKEN.sub(sub, part) for part in parts)


def _money_usd_m(value: float | None, fx: dict | None = None) -> str:
    if value is None:
        return "확인 불가"
    amount = float(value)
    sign = "-" if amount < 0 else "+" if amount > 0 else ""
    ten_thousands = int(round(abs(amount) * 100))
    hundred_million, ten_thousand = divmod(ten_thousands, 10_000)
    if hundred_million:
        display = f"{hundred_million:,}억"
        if ten_thousand:
            display += f"{ten_thousand:,}만"
    else:
        display = f"{ten_thousand:,}만"
    usd_text = f"{sign}{display}달러"
    if fx and fx.get("rate"):
        eok = int(round(abs(amount) * float(fx["rate"]) / 100.0))
        krw_sign = "-" if amount < 0 else "+" if amount > 0 else ""
        return usd_text + f"(약 {krw_sign}{eok:,}억원)"
    return usd_text


def _fresh_enough(date_str: str | None, now: dt.datetime, max_days: int = 4) -> bool:
    if not date_str:
        return False
    try:
        age = (now.date() - dt.date.fromisoformat(date_str)).days
        return 0 <= age <= max_days
    except Exception:
        return False


def etf_window_change(flow: dict) -> dict | None:
    """Explain overlapping rolling windows, using observed daily data or exact aggregate identity."""
    prev, curr = flow.get("previous_five_day_dates") or [], flow.get("five_day_dates") or []
    if not flow.get("previous_five_day_complete") or not flow.get("five_day_complete") or len(prev)!=5 or len(curr)!=5 or prev[1:]!=curr[:-1]:
        return None
    a,b,daily = flow.get("previous_five_day_usd_m"),flow.get("five_day_usd_m"),flow.get("daily_usd_m")
    if any(v is None for v in (a,b,daily)):
        return None
    delta=round(float(b)-float(a),1)
    removed=round(float(daily)-delta,1)
    history={row["date"]:row["total"] for row in flow.get("daily_history",[]) if row.get("status")=="complete"}
    basis="5거래일 합계·일간값으로 역산"
    if prev[0] in history:
        if abs(float(history[prev[0]])-removed)>0.2:
            return None
        removed=float(history[prev[0]])
        basis="실제 거래일 집계행"
    return {"removed_date":prev[0],"removed":removed,"added_date":curr[-1],"added":float(daily),"delta":delta,"basis":basis}


def _crypto_direction(snapshot: dict, now: dt.datetime) -> dict:
    """Classify *observed* pressure, not a certain forecast or a fair-value signal."""
    crypto = snapshot.get("crypto") or {}
    btc = ((crypto.get("prices") or {}).get("BTC") or {})
    etf = crypto.get("btc_etf") or {}
    valid_price = bool(btc.get("verified")) and bool(crypto.get("price_trigger_ready"))
    valid_flow = (
        _fresh_enough(etf.get("date"), now)
        and bool(etf.get("five_day_complete"))
        and etf.get("status") == "complete"
        and etf.get("five_day_usd_m") is not None
    )
    price24 = btc.get("change24")
    if not valid_price or not valid_flow or price24 is None:
        return {
            "direction": "판단 보류",
            "confidence": "판정 불가",
            "reason": "교차검증된 현물가격·24시간 가격변화·완료된 5거래일 ETF 집계 중 일부가 부족",
            "counter": "미확인 자료를 가격 방향으로 대체하지 않음",
            "next": "가격·ETF 원천 복구와 공식 집계 완료 확인",
        }

    daily_pct = float(price24)
    flow5 = float(etf["five_day_usd_m"])
    if flow5 < 0 and daily_pct <= -0.5:
        direction = "단기 하락 압력 우세(가격·ETF 동반 약세)"
        reason = f"BTC 24시간 {daily_pct:+.1f}% 하락과 ETF 5거래일 순유출이 함께 관측됨"
        counter = "매도세의 추가 지속 여부는 아직 미확정"
    elif flow5 > 0 and daily_pct >= 0.5:
        direction = "단기 회복 압력 우세(가격·ETF 동반 개선)"
        reason = f"BTC 24시간 {daily_pct:+.1f}% 상승과 ETF 5거래일 순유입이 함께 관측됨"
        counter = "단기 반등이 추세 상승으로 이어진다는 증거는 아직 부족"
    elif flow5 < 0 and daily_pct >= 0.5:
        direction = "혼조 — 가격 반등·ETF 자금 순유출"
        reason = f"BTC 24시간 {daily_pct:+.1f}% 반등하지만 최근 5거래일 ETF 자금은 순유출"
        counter = "가격 반등은 지속 하락 전망의 반대 증거이며, ETF 유출은 상승 확인을 제한"
    elif flow5 > 0 and daily_pct <= -0.5:
        direction = "혼조 — 가격 하락·ETF 자금 순유입"
        reason = f"BTC 24시간 {daily_pct:+.1f}% 하락하지만 최근 5거래일 ETF 자금은 순유입"
        counter = "ETF 자금 순유입은 가격 하락 추세 확정의 반대 증거"
    else:
        direction = "혼조 — 가격 변화 미약·ETF 방향만 확인"
        flow_label = "순유입" if flow5 > 0 else "순유출" if flow5 < 0 else "중립"
        reason = f"BTC 24시간 {daily_pct:+.1f}%로 방향성이 약하며 ETF 5거래일 {flow_label}"
        counter = "가격 자체의 추가 확인이 없어 단기 상승·하락을 확정할 수 없음"

    return {
        "direction": direction,
        "confidence": "제한적(가격 24시간, ETF 5거래일은 서로 다른 관측기간)",
        "reason": reason,
        "counter": counter,
        "next": "최근 ETF 5거래일 순유입·순유출 전환과 BTC 가격 24시간 방향이 동행하는지 확인",
    }


def build_alert(signals: list[tuple], now: dt.datetime, snapshot: dict, fx: dict | None = None) -> str:
    """Put the current direction and next reversal condition before raw statistics."""
    axes = {s[0] for s in signals}
    market_axes = axes - {"감시원천 이상", "감시원천 복구"}
    health_only = bool(axes) and not market_axes
    crypto_event = "암호화폐" in axes
    rate_event = "나스닥 할인율" in axes
    nvidia_event = "NVIDIA 수요의 질" in axes
    memory_event = any(x in axes for x in ("DRAM", "HBM", "NAND"))
    korea_event = "한국 주주환원" in axes

    crypto = snapshot.get("crypto") or {}
    prices = crypto.get("prices") or {}
    btc = prices.get("BTC") or {}
    btc_flow = crypto.get("btc_etf") or {}
    eth_flow = crypto.get("eth_etf") or {}
    fx = fx or (_read_official_fx(now.date().isoformat()) if not health_only else None)
    overview = _crypto_direction(snapshot, now)

    lines = ["<b>워뇨띠 90일 서한 · 중요한 변화</b>", "━━━━━━━━━━━━━━━━"]
    if health_only:
        lines.extend([
            "<b>[현재 상태] 감시 자료 이상 또는 복구</b>",
            "• 시장이 급등·급락했다는 뜻이 아니라 자료 확인 상태가 달라졌다는 기술 알림입니다.",
            "• 장애 원천은 정상화 전 판단 보류, 복구 원천은 검증된 범위에서 판단을 재개합니다.",
        ])
    else:
        lines.append("<b>[지금 방향 — 먼저 읽기]</b>")
        if crypto_event:
            lines.append(f"• 암호화폐 단기(수일~1주): <b>{html.escape(overview['direction'])}</b>")
            lines.append(f"• 근거: {html.escape(overview['reason'])}")
            for coin, flow in (("BTC",btc_flow),("ETH",eth_flow)):
                if not any(s[0]=="암호화폐" and s[1].startswith(coin+" ETF ") and "전환" in s[1] for s in signals):
                    continue
                change=etf_window_change(flow)
                if change:
                    removed, added = change["removed"],change["added"]
                    lines.append(f"• {coin} 5거래일 합계 변화 원인: {change['removed_date']} {_money_usd_m(removed,fx)}가 구간에서 빠지고 {change['added_date']} {_money_usd_m(added,fx)}가 반영되어 합계 {_money_usd_m(change['delta'],fx)} 변동 ({change['basis']}).")
                    if change["delta"]>0 and added<0:
                        lines.append("• 합계 개선에도 최신 거래일 자체는 순유출입니다. 합계 개선액을 신규 순유입으로 해석하면 안 됩니다.")
            lines.append(f"• 반대 근거·주의: {html.escape(overview['counter'])}")
            lines.append(f"• 판단 신뢰수준: {html.escape(overview['confidence'])}")
            lines.append("• 서한의 85,000달러는 작성자의 추정 적정가로, 이 가격 아래라는 이유만으로 단기 하락을 확정하지 않습니다.")
            lines.append("• 중기(수주~3개월): 아직 확정할 수 없음. 하루 ETF 유출만으로 장기 하락을 단정하지 않습니다.")
            lines.append("• 나스닥·코스피: 이번 암호화폐 신호만으로 두 지수의 방향이 정해지는 것은 아닙니다.")
        if rate_event:
            nom = ((snapshot.get("rates") or {}).get("nominal10y") or {}).get("value")
            real = ((snapshot.get("rates") or {}).get("real10y") or {}).get("value")
            rate_signal = next((x for x in signals if x[0] == "나스닥 할인율"), None)
            direction = "상승" if rate_signal and "상승" in rate_signal[1] else "하락" if rate_signal and "하락" in rate_signal[1] else "혼조"
            effect = "나스닥 성장주에 단기 부담" if direction == "상승" else "나스닥 성장주에 단기 우호적" if direction == "하락" else "나스닥 영향 혼재"
            if rate_signal and "과거 누락 복구" in rate_signal[1]:
                lines.append(f"• 과거 누락 복구: 당시 {effect}; 현재 주가 방향은 이 과거 자료만으로 단정 불가")
                lines.append(f"• 최신 별도 확인: 명목 {nom if nom is not None else '미확인'}%, 실질 {real if real is not None else '미확인'}% ({((snapshot.get('rates') or {}).get('nominal10y') or {}).get('date', '미확인')})")
            else:
                lines.append(f"• 금리: {effect} — 미국 10년 명목 {nom if nom is not None else '미확인'}%, 실질 {real if real is not None else '미확인'}%")
        if nvidia_event:
            lines.append("• NVIDIA: 고객금융·매출채권·보증 노출의 질을 재점검할 사건이며, 회계부정 또는 나스닥 하락 확정은 아닙니다.")
        if memory_event:
            lines.append("• 메모리: DRAM·HBM·NAND 중 바뀐 항목만 아래에 표시합니다. 메모리 전체의 동반 하락·상승으로 단정하지 않습니다.")
        if korea_event:
            lines.append("• 코스피: 주주환원 기대에 영향을 줄 가능성이 있으나 실제 집행과 회사 공식 공시를 따로 확인해야 합니다.")

    lines.extend(["", "<b>[이번에 실제 바뀐 내용]</b>"])
    for i, (axis, headline, detail, meaning, next_check, url) in enumerate(signals, 1):
        lines.append(f"{i}. <b>{html.escape(axis)} · {html.escape(headline)}</b>")
        lines.append(f"   {html.escape(detail)}")
        if not health_only and axis != "암호화폐":
            lines.append(f"   의미: {html.escape(meaning)}")
        if url:
            lines.append(f"   {link(url)}")

    if crypto_event:
        lines.extend(["", "<b>[지금 숫자로 확인]</b>"])
        if btc.get("usd") is not None:
            btc_value = float(btc["usd"])
            lines.append(
                f"• BTC {btc_value:,.0f}달러 ({fmt_pct(btc.get('change24'))} / 24시간), "
                f"서한의 적정가 85,000달러 대비 {((btc_value / BTC_LINE) - 1) * 100:+.1f}%"
            )
        if (prices.get("ETH") or {}).get("usd") is not None and (prices.get("SOL") or {}).get("usd") is not None:
            eth = prices["ETH"]
            sol = prices["SOL"]
            lines.append(
                f"• ETH {float(eth['usd']):,.0f}달러 ({fmt_pct(eth.get('change24'))}), "
                f"SOL {float(sol['usd']):,.2f}달러 ({fmt_pct(sol.get('change24'))})"
            )
        for label, flow in (("BTC", btc_flow), ("ETH", eth_flow)):
            if flow.get("daily_usd_m") is None:
                continue
            status = "확정" if flow.get("five_day_complete") else "잠정"
            if not _fresh_enough(flow.get("date"), now):
                status += "·오래된 집계, 방향 판정 제외"
            lines.append(
                f"• {label} ETF {flow.get('date')}: 당일 {_money_usd_m(flow.get('daily_usd_m'), fx)} "
                f"/ 최근 5거래일 {_money_usd_m(flow.get('five_day_usd_m'), fx)} ({status})"
            )
        lines.append("• 주의: 85,000달러는 서한 작성자의 추정 적정가이며 확정된 기술적 지지선이 아닙니다.")
        if (btc_flow.get("five_day_complete") and eth_flow.get("five_day_complete")
                and btc_flow.get("date") == eth_flow.get("date")
                and _fresh_enough(btc_flow.get("date"), now)):
            if (btc_flow.get("five_day_usd_m") or 0) < 0 and (eth_flow.get("five_day_usd_m") or 0) < 0:
                lines.append("• BTC와 ETH ETF가 함께 순유출이어서 암호화폐 전반의 자금 이탈 위험도 커진 상태입니다.")
    if nvidia_event:
        nv = snapshot.get("nvidia_sec") or {}
        release = snapshot.get("nvidia_earnings") or {}
        if release.get("verified"):
            lines.append(f"• NVIDIA 최신 실적발표({release.get('date_basis') or '한국시간'}): {release.get('date')} · 매출 {float(release['revenue_b']):.1f}십억달러 (10-Q와 구별)")
        if nv.get("parsed_ok"):
            lines.extend([
                "",
                "<b>[NVIDIA 기존 10-Q 공시치 — 최신 실적발표와 별도]</b>",
                f"• 매출채권 {fmt_usd((nv.get('accounts_receivable_m') or 0) * 1_000_000)}, 분기 매출 {fmt_usd((nv.get('revenue_q_m') or 0) * 1_000_000)}",
                f"• 공급·생산능력 약정 {nv.get('supply_commitments_b')}십억달러, AI 클라우드 약정 {nv.get('ai_cloud_commitments_b')}십억달러",
            ])

    if not health_only:
        lines.extend(["", "<b>[무엇이 바뀌면 판단을 수정하나]</b>"])
        if crypto_event:
            lines.append("• " + html.escape(overview["next"]))
            lines.append("• 추가 악화 신호: ETF 5거래일 순유출 전환·지속과 BTC 가격 약세가 함께 확인될 때")
        if rate_event:
            lines.append("• 금리 상승·하락의 지속성과 빅테크 예상이익·AI 설비투자 전망의 동반 변화를 확인")
        if memory_event:
            lines.append("• 반도체 계약가격·고객 검증·재고·실제 신규 설비 가동 시점을 재확인")
        if nvidia_event:
            lines.append("• 다음 공식 분기보고서의 매출채권·영업현금흐름·고객 보증 증감을 확인")
        if korea_event:
            lines.append("• 삼성전자·SK하이닉스의 실제 배당·자사주 매입·소각 집행 공시 확인")
    if fx and not health_only:
        lines.append(
            f"• 원화 환산 기준: {fx.get('date') or '기준일 미확인'} {fx.get('source') or '공식 기준환율'} ({fx.get('method') or '일일 기준'}), "
            f"1달러={float(fx['rate']):,.2f}원 · 표시 원화는 근사값"
        )
    lines.append(f"\n<b>조회</b>: {now.strftime('%Y-%m-%d %H:%M:%S KST')}")
    return _append_krw_to_text("\n".join(lines) + "\n", fx)


def deduplicate_etf_events(signals: list[tuple], crypto: dict, previous_keys: list[str]) -> tuple[list[tuple], list[str]]:
    """Persist one market alert per trading date / event kind / direction."""
    seen = set(previous_keys or [])
    selected = []
    for signal in signals:
        axis, headline = signal[0], signal[1]
        match = re.match(r"^(BTC|ETH) ETF ", headline) if axis == "암호화폐" else None
        if not match:
            selected.append(signal)
            continue
        coin = match.group(1)
        flow = crypto.get("btc_etf" if coin == "BTC" else "eth_etf") or {}
        if "집계 정정" in headline:
            key = _etf_revision_key(coin, flow)
            if key not in seen:
                seen.add(key)
                selected.append(signal)
            continue
        event_type = "flow5_flip" if "전환" in headline else "large_daily"
        source_value = flow.get("five_day_usd_m" if event_type == "flow5_flip" else "daily_usd_m")
        if source_value is None or not flow.get("date"):
            continue
        side = "out" if float(source_value) < 0 else "in"
        key = f"{coin}|{flow['date']}|{event_type}|{side}"
        if key in seen:
            continue
        seen.add(key)
        selected.append(signal)
    return selected, sorted(seen)[-1000:]


def rate_replay_signals(anchor: str, snapshot: dict, blocked: set[str], now: dt.datetime) -> tuple[list[tuple], bool]:
    """Recover verified daily changes missed during a source outage, without guessing gap values."""
    rates = snapshot.get("rates") or {}
    histories = [{r["date"]:r["value"] for r in (rates.get(k) or {}).get("history",[])}
                 for k in ("nominal10y","real10y")]
    dates = sorted(histories[0].keys() & histories[1].keys())
    if anchor not in dates:
        return [], False
    result = []
    for a,b in zip(dates,dates[1:]):
        if b <= anchor:
            continue
        before = {"rates":{key:{"date":a,"value":histories[i][a]} for i,key in enumerate(("nominal10y","real10y"))}}
        after = {"rates":{key:{"date":b,"value":histories[i][b]} for i,key in enumerate(("nominal10y","real10y"))}}
        for raw in build_signals(before, after, []):
            if raw[0] != "나스닥 할인율" or _signal_delivery_key(raw, after, now) in blocked:
                continue
            signal = (raw[0], raw[1] + f" — {b} 과거 누락 복구", f"{a} → {b} 기준; {raw[2]}", raw[3],
                      "과거 금리 변화의 영향과 현재 금리·실적을 구분하여 확인", "https://fred.stlouisfed.org/series/DFII10")
            if _signal_delivery_key(signal, snapshot, now) not in blocked:
                result.append(signal)
    return result, True


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ALERT.unlink(missing_ok=True)
    (OUT / "wonyotti_90d_thesis_delivery_meta.json").unlink(missing_ok=True)
    blocked_keys = _blocked_delivery_keys()
    old = load_state()
    now = dt.datetime.now(KST)
    errors = []

    crypto, part = crypto_snapshot()
    errors.extend(part)

    # Farside can update a partially reported day intraday. A partial print must be
    # identical on two consecutive successful checks before it can trigger an alert.
    old_crypto = old.get("crypto") or {}
    for flow_key in ("btc_etf", "eth_etf"):
        current = crypto.get(flow_key) or {}
        previous = old_crypto.get(flow_key) or {}
        same = (
            current.get("date")
            and current.get("date") == previous.get("date")
            and current.get("daily_usd_m") is not None
            and previous.get("daily_usd_m") is not None
            and abs(float(current["daily_usd_m"]) - float(previous["daily_usd_m"])) <= 0.6
        )
        stable_obs = int(previous.get("stable_obs") or 0) + 1 if same else 1
        current["stable_obs"] = stable_obs
        current["trigger_ready"] = current.get("status") == "complete" and bool(current.get("five_day_complete"))
        if not _fresh_enough(current.get("date"), now):
            current["trigger_ready"] = False
    rates, part = rates_snapshot()
    errors.extend(part)
    for key in ("nominal10y", "real10y"):
        if key not in rates:
            previous_rate = (old.get("rates") or {}).get(key) or {}
            if previous_rate.get("date"):
                rates[key] = {**previous_rate, "stale_due_to_error": True}
    nvidia_sec, part = nvidia_ir_snapshot(old.get("nvidia_sec") or {})
    errors.extend(part)
    fx_today = _read_official_fx(now.date().isoformat())
    news_items, seen, news_errors = high_signal_news(set(old.get("news_seen") or []))
    errors.extend(news_errors)
    nvidia_earnings, earnings_errors = nvidia_earnings_snapshot(old.get("nvidia_earnings") or {})
    errors.extend(earnings_errors)

    btc_threshold_state, btc_threshold_event = advance_btc_threshold_state(
        old.get("btc_threshold_state") or {},
        crypto,
        now,
    )

    def fresh_date(value: str | None, max_age_days: int = 4) -> bool:
        if not value:
            return False
        try:
            day = dt.date.fromisoformat(value)
        except Exception:
            return False
        age = (now.date() - day).days
        return 0 <= age <= max_age_days

    deriv_health = True
    deriv = crypto.get("derivatives") or {}
    for symbol in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        item = deriv.get(symbol) or {}
        if (
            float(item.get("index_price") or 0.0) <= 0
            or float(item.get("open_interest_value") or 0.0) <= 0
            or item.get("funding") is None
        ):
            deriv_health = False

    health = {
        "crypto_prices": bool(crypto.get("price_verified")),
        "crypto_derivatives": deriv_health and len(crypto.get("derivatives") or {}) == 3,
        "btc_etf": fresh_date((crypto.get("btc_etf") or {}).get("date")),
        "eth_etf": fresh_date((crypto.get("eth_etf") or {}).get("date")),
        "rates": (
            fresh_date((rates.get("nominal10y") or {}).get("date"))
            and fresh_date((rates.get("real10y") or {}).get("date"))
            and not (rates.get("nominal10y") or {}).get("stale_due_to_error")
            and not (rates.get("real10y") or {}).get("stale_due_to_error")
            and (rates.get("nominal10y") or {}).get("date") == (rates.get("real10y") or {}).get("date")
        ),
        "nvidia_10q": bool(nvidia_sec.get("parsed_ok")) and not bool(nvidia_sec.get("stale_due_to_error")),
        "nvidia_earnings": bool(nvidia_earnings.get("verified")),
        "news_search": len(news_errors) == 0,
        "fx_conversion": fx_today is not None,
    }
    old_streaks = old.get("health_error_streaks") or {}
    health_streaks = {
        key: 0 if ok else int(old_streaks.get(key) or 0) + 1
        for key, ok in health.items()
    }

    new_state = {
        "initialized": True,
        "updated_at_kst": now.isoformat(timespec="seconds"),
        "crypto": crypto,
        "rates": rates,
        "nvidia_sec": nvidia_sec,
        "nvidia_earnings": nvidia_earnings,
        "news_seen": sorted(seen)[-5000:],
        "btc_threshold_state": btc_threshold_state,
        "health": health,
        "health_error_streaks": health_streaks,
    }
    signals = []
    replay_anchor = old.get("rates_replay_from")
    if not replay_anchor and not health["rates"] and (old.get("health") or {}).get("rates"):
        replay_anchor = ((old.get("rates") or {}).get("nominal10y") or {}).get("date")
    if replay_anchor:
        new_state["rates_replay_from"] = replay_anchor
    if old.get("initialized"):
        signals = build_signals(old, new_state, news_items, btc_threshold_event)
        if replay_anchor and health["rates"]:
            replayed, covered = rate_replay_signals(replay_anchor, new_state, blocked_keys, now)
            if covered:
                signals = [s for s in signals if s[0] != "나스닥 할인율"] + replayed
                new_state.pop("rates_replay_from", None)
            else:
                errors.append("금리 장애 기간 전체 이력 미확보: 누락 재검증 대기")
        signals = [s for s in signals if _signal_delivery_key(s, new_state, now) not in blocked_keys]
        signals, new_keys = deduplicate_etf_events(
            signals, crypto, list(old.get("etf_notified_event_keys") or [])
        )
        new_state["etf_notified_event_keys"] = new_keys

        old_health_streaks = old.get("health_error_streaks") or {}
        labels = {
            "crypto_prices": "암호화폐 현물가격",
            "crypto_derivatives": "암호화폐 선물 펀딩·미결제약정",
            "btc_etf": "BTC 현물 ETF 자금흐름",
            "eth_etf": "ETH 현물 ETF 자금흐름",
            "rates": "미국 10년 명목·실질금리",
            "nvidia_10q": "NVIDIA 공식 10-Q",
            "nvidia_earnings": "NVIDIA 공식 실적발표(전체 원천)",
            "news_search": "빅테크·메모리·주주환원 뉴스 교차검색",
            "fx_conversion": "공식 원/달러 환율",
        }
        for key, streak in health_streaks.items():
            old_streak = int(old_health_streaks.get(key) or 0)
            if streak == 2 and old_streak < 2:
                signals.append((
                    "감시원천 이상",
                    f"{labels.get(key, key)} 원천이 2회 연속 조회 실패",
                    "해당 축은 복구 전까지 투자판정 알림을 보류",
                    "데이터 공백을 시장 변화로 오인하지 않도록 기술 경보만 송출",
                    "다음 15분 실행 또는 독립 감시자 재호출에서 원천 복구 여부",
                    None,
                ))
            elif streak == 0 and old_streak >= 2:
                recovery_detail = "복수 원천 교차검증 정상" if key == "crypto_prices" else "원천 조회 정상"
                if key == "nvidia_earnings":
                    recovery_detail = f"실적발표 확인 경로: {nvidia_earnings.get('source')} · {nvidia_earnings.get('rss_status')} · 같은 분기 재확인은 신규 실적발표 아님"
                signals.append((
                    "감시원천 복구",
                    f"{labels.get(key, key)} 원천이 복구됨",
                    recovery_detail,
                    "기술 장애가 해소되어 해당 축의 투자판정 재개",
                    "다음 실행에서도 연속 정상 여부 확인",
                    None,
                ))

        signals = [s for s in signals if _signal_delivery_key(s, new_state, now) not in blocked_keys]
        if signals:
            new_state["news_seen"] = sorted(seen | rendered_news_keys(news_items, signals))[-5000:]
            market_axes = {signal[0] for signal in signals} - {"감시원천 이상", "감시원천 복구"}
            if market_axes and fx_today is None:
                # Keep previous baseline and delivery ledger untouched; retry when a fresh official FX exists.
                raise RuntimeError("Official USD/KRW unavailable: withholding market alert to preserve KRW-only rule")
            body = build_alert(signals, now, new_state, fx_today)
            if __package__:
                from .wonyotti_90d_report import render
            else:
                from wonyotti_90d_report import render
            render_signals = [tuple(_append_krw_to_text(str(v), fx_today) if i < 5 else v for i, v in enumerate(s)) for s in signals]
            manifest = render(render_signals, old, new_state, now, fx_today, body)
            ALERT.write_text(body, encoding="utf-8")
            event_keys = list(dict.fromkeys(_signal_delivery_key(s, new_state, now) for s in signals))
            write_json(OUT / "wonyotti_90d_thesis_delivery_meta.json", {"keys": event_keys, "created_at_kst": now.isoformat(timespec="seconds"), "expected_message_count": len(manifest["pages"]), "png_sha256": [p["sha256"] for p in manifest["pages"]]})
            print(f"wonyotti_png_quality=pass pages={len(manifest['pages'])} charts={manifest['chart_count']}")

    # Only the workflow's post-send success step commits this pending state.
    write_json(PENDING, new_state)

    status = [
        "# 워뇨띠 90일 서한 변곡 웹감시",
        f"- 조회: {now.strftime('%Y-%m-%d %H:%M:%S KST')}",
        f"- 이전 기준선 존재: {'예' if old.get('initialized') else '아니오 — 이번 실행은 기준선만 저장'}",
        f"- 신규 고신호: {len(signals)}건",
        f"- 교차검증 뉴스 후보: {len(news_items)}건",
        f"- 전송 미확인·확정 중복 차단키: {len(blocked_keys)}개",
        f"- 부분 조회 오류: {len(errors)}건",
        f"- 원/달러 환율: {fx_today['rate']:,.2f}원 ({fx_today['date']}, {fx_today['source']})" if fx_today else "- 원/달러 환율: 확인 실패·통화 포함 시장알림 보류",
        "- ETF 자료단계: " + ", ".join(f"{key}={(crypto.get(key) or {}).get('status', '조회실패')}" for key in ("btc_etf", "eth_etf")),
        f"- NVIDIA 최근 실적발표: {nvidia_earnings.get('date') or '미확인'} ({nvidia_earnings.get('source') if nvidia_earnings.get('verified') else '조회실패·마지막 확인값'})",
        "- 금리 확인 경로: " + ", ".join(f"{k}={v.get('date')} {v.get('value')}% ({v.get('source') or '미확인'})" for k,v in rates.items() if not v.get("stale_due_to_error")),
        f"- NVIDIA RSS 상태: {nvidia_earnings.get('rss_status') or '미확인'}",
        "- NVIDIA 대체 원천 진단: " + " | ".join(nvidia_earnings.get("source_diagnostics") or []),
        (
            "- BTC 85,000달러 확인상태: "
            f"확정={btc_threshold_state.get('confirmed_side') or '미정'}, "
            f"후보={btc_threshold_state.get('candidate_side') or '없음'}, "
            f"연속확인={btc_threshold_state.get('candidate_count') or 0}회"
        ),
        "- 원천 건강도: " + ", ".join(f"{k}={'정상' if v else '실패'}" for k, v in health.items()),
    ]
    if errors:
        status += ["", "## 부분 조회 오류"] + [f"- {x}" for x in errors[:20]]
    STATUS.write_text("\n".join(status) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
