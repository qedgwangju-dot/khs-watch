import datetime as dt
import html
import json
import pathlib
import re
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

kst = ZoneInfo("Asia/Seoul")

keep_terms = [
    "NVIDIA", "Broadcom", "Arista Networks", "Marvell", "Lumentum",
    "Coherent", "Astera Labs", "Corning", "Samsung Electronics", "Samsung Foundry",
    "Chieftek", "Chieftek Precision", "GMT Global", "GMT GLOBAL",
    "TOYO Automation", "ficonTEC", "Suruga Seiki", "Allring Tech", "FitTech",
    "PhotonLink", "Spectrum-X", "NVLink", "BlueField", "Tomahawk", "Thor",
    "CPO", "NPO", "OOI", "DWDM", "EIC", "SiPh", "InP", "PIC", "FAU", "ELS", "OSAT", "CAPA",
    "DSP", "PCIe", "CXL",
    "GPU", "XPU", "AI", "Lambda", "Blackwell", "1.6T", "3.2T", "800G", "100Tbps", "FY25", "FY26",
    "FY27", "FY28", "FCC", "Covered List", "Buy American", "InP", "AXT", "AXTI",
    "AAOI", "Applied Optoelectronics", "Innolight", "Eoptolink", "HBOM", "SBOM",
    "Morgan Stanley", "Marc Lehman", "Sumitomo Electric", "IQE",
    "Volantis", "A-1", "Lightmatter", "Passage", "Ayar Labs", "TeraPHY", "SuperNova",
    "Xscape Photonics", "FalconX", "ChromX", "CombX", "Celestial AI",
    "GaAs", "gallium arsenide", "WIN Semiconductors", "WIN Semi",
    "VPEC", "Visual Photonics Epitaxy", "Casela", "AXT-Tongmei", "Tongmei",
    "AVGO", "NVDA", "ANET", "MRVL", "LITE", "COHR", "ALAB", "GLW", "005930.KS",
]

DISPLAY_KO = {
    "NVIDIA": "엔비디아",
    "Broadcom": "브로드컴",
    "Arista Networks": "아리스타 네트웍스",
    "Marvell": "마벨",
    "Lumentum": "루멘텀",
    "Coherent": "코히런트",
    "Astera Labs": "아스테라 랩스",
    "Corning": "코닝",
    "Samsung Electronics": "삼성전자",
    "Samsung Foundry": "삼성전자 파운드리",
    "Chieftek Precision": "즈더",
    "Chieftek": "즈더",
    "GMT Global": "가오밍톄",
    "GMT GLOBAL": "가오밍톄",
    "TOYO Automation": "둥유다",
    "TOYO": "둥유다",
    "ficonTEC": "피콘텍",
    "Suruga Seiki": "스루가세이키",
    "Allring Tech": "올링테크",
    "FitTech": "핏테크",
    "PhotonLink": "포톤링크",
    "直得": "즈더",
    "高明鐵": "가오밍톄",
    "東佑達": "둥유다",
    "萬潤": "완룬",
    "WIN Semiconductors": "윈 세미컨덕터스",
    "WIN Semi": "윈 세미",
    "Visual Photonics Epitaxy": "VPEC",
    "Casela": "카셀라",
    "Sumitomo Electric": "스미토모전기공업",
    "Volantis": "볼란티스",
    "Lightmatter": "라이트매터",
    "Ayar Labs": "아야르 랩스",
    "Xscape Photonics": "엑스케이프 포토닉스",
    "Celestial AI": "셀레스티얼 AI",
}

def localize_names(value: str) -> str:
    # Longest names first so e.g. Chieftek Precision is replaced before Chieftek.
    for raw, ko in sorted(DISPLAY_KO.items(), key=lambda kv: len(kv[0]), reverse=True):
        value = re.sub(re.escape(raw), ko, value, flags=re.I)
    return value

FX_SYMBOLS = {
    "USD": "KRW=X",
    "EUR": "EURKRW=X",
    "GBP": "GBPKRW=X",
    "JPY": "JPYKRW=X",
    "CNY": "CNYKRW=X",
}
CURRENCY_NAMES = {
    "USD": "달러",
    "EUR": "유로",
    "GBP": "파운드",
    "JPY": "엔",
    "CNY": "위안",
}
fx_cache = {}

def strip_publisher_suffix(value: str) -> str:
    publishers = [
        "Investing.com", "Reuters", "Bloomberg", "Financial Times",
        "The Wall Street Journal", "CNBC", "DigiTimes", "DIGITIMES",
        "Barron's", "MarketWatch",
    ]
    for publisher in publishers:
        value = re.sub(rf"\s+-\s+{re.escape(publisher)}\s*$", "", value, flags=re.I)
    # Google News titles also append publishers not in the preferred list.
    value = re.sub(r"\s+-\s+[A-Za-z0-9][A-Za-z0-9 .&'/-]{1,60}\.com\s*$", "", value, flags=re.I)
    # Remove short trailing publisher labels in English/Chinese/Korean.
    value = re.sub(r"\s+-\s+[^-]{2,50}$", "", value)
    return value.strip()

def fetch_fx(currency: str):
    if currency in fx_cache:
        return fx_cache[currency]
    symbol = FX_SYMBOLS[currency]
    errors = []
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?interval=1m&range=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 khs-watch/1.0"})
        with urllib.request.urlopen(req, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
        result = (payload.get("chart") or {}).get("result") or []
        meta = (result[0] if result else {}).get("meta") or {}
        rate = meta.get("regularMarketPrice")
        if not rate:
            closes = (((result[0] if result else {}).get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
            rate = next((x for x in reversed(closes) if x), None)
        rate = float(rate)
        if not (0.001 < rate < 100000):
            raise ValueError(f"invalid Yahoo FX rate {rate}")
        value = (rate, "Yahoo Finance", dt.datetime.now(kst).strftime("%Y-%m-%d"))
        fx_cache[currency] = value
        return value
    except Exception as exc:
        errors.append(f"Yahoo: {type(exc).__name__}: {exc}")

    try:
        url = f"https://api.frankfurter.app/latest?from={currency}&to=KRW"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 khs-watch/1.0"})
        with urllib.request.urlopen(req, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
        rate = float((payload.get("rates") or {})["KRW"])
        value = (rate, "Frankfurter", str(payload.get("date") or dt.datetime.now(kst).date()))
        fx_cache[currency] = value
        return value
    except Exception as exc:
        errors.append(f"Frankfurter: {type(exc).__name__}: {exc}")

    raise RuntimeError(f"{currency}/KRW 환율 조회 실패 — 원화 환산 없는 알림은 발송하지 않습니다: {' | '.join(errors)}")

def format_krw(value: float) -> str:
    eok = int(round(value / 100_000_000))
    if eok >= 10_000:
        jo, rem = divmod(eok, 10_000)
        return f"약 {jo:,}조{rem:,}억원" if rem else f"약 {jo:,}조원"
    if eok >= 1:
        return f"약 {eok:,}억원"
    man = int(round(value / 10_000))
    return f"약 {man:,}만원"

def unit_multiplier(unit: str | None) -> float:
    key = (unit or "").strip().lower()
    return {
        "t": 1e12, "trillion": 1e12,
        "b": 1e9, "billion": 1e9,
        "m": 1e6, "million": 1e6,
    }.get(key, 1.0)

def extract_money(value: str):
    original = html.unescape(value)
    patterns = [
        ("USD", r"(?:US\$|\$)\s*(?P<num>[0-9][0-9,]*(?:\.[0-9]+)?)\s*(?P<unit>trillion|billion|million|T|B|M)?\b"),
        ("EUR", r"€\s*(?P<num>[0-9][0-9,]*(?:\.[0-9]+)?)\s*(?P<unit>trillion|billion|million|T|B|M)?\b"),
        ("GBP", r"£\s*(?P<num>[0-9][0-9,]*(?:\.[0-9]+)?)\s*(?P<unit>trillion|billion|million|T|B|M)?\b"),
        (None, r"\b(?P<code>USD|EUR|GBP|JPY|CNY)\s*(?P<num>[0-9][0-9,]*(?:\.[0-9]+)?)\s*(?P<unit>trillion|billion|million|T|B|M)?\b"),
    ]
    found = []
    occupied = []
    for fixed_currency, pattern in patterns:
        for match in re.finditer(pattern, original, flags=re.I):
            span = match.span()
            if any(not (span[1] <= used[0] or span[0] >= used[1]) for used in occupied):
                continue
            currency = fixed_currency or match.group("code").upper()
            number = float(match.group("num").replace(",", ""))
            amount = number * unit_multiplier(match.groupdict().get("unit"))
            if amount <= 0:
                continue
            found.append((match.group(0).strip(), currency, amount))
            occupied.append(span)
    return found

def naturalize_dollar_tokens(value: str) -> str:
    def repl_b(match):
        number = float(match.group(1).replace(",", ""))
        eok_dollar = number * 10
        text = f"{eok_dollar:,.2f}".rstrip("0").rstrip(".")
        return f"{text}억달러"
    def repl_m(match):
        number = float(match.group(1).replace(",", ""))
        man_dollar = number * 100
        text = f"{man_dollar:,.2f}".rstrip("0").rstrip(".")
        return f"{text}만달러"
    def repl_t(match):
        number = float(match.group(1).replace(",", ""))
        text = f"{number:,.2f}".rstrip("0").rstrip(".")
        return f"{text}조달러"
    value = re.sub(r"\$([0-9][0-9,]*(?:\.[0-9]+)?)\s*T\b", repl_t, value, flags=re.I)
    value = re.sub(r"\$([0-9][0-9,]*(?:\.[0-9]+)?)\s*B\b", repl_b, value, flags=re.I)
    value = re.sub(r"\$([0-9][0-9,]*(?:\.[0-9]+)?)\s*M\b", repl_m, value, flags=re.I)
    return value

# Reviewed translations of complete source headlines. Exact matching
# preserves the original assertion without introducing article-body facts.
# This observed HPCwire title must remain readable during translator 429s.
VERIFIED_HEADLINE_TRANSLATIONS = {
    "lambda touts first cpo deployment of blackwell gpus":
        "Lambda, Blackwell GPU 기반 첫 CPO 구축 사례 강조",
    "ayar labs and mediatek tape out optical engines on tsmc's coupe platform":
        "아야르 랩스와 미디어텍, TSMC COUPE 플랫폼에서 광엔진 테이프아웃",
    "[news] broadcom lifts fy2027 ai revenue outlook to $125b, eyes 5+ xpus for four customers in fy2028":
        "브로드컴, 2027 회계연도 AI 매출 전망 1,250억달러로 상향, 2028 회계연도 고객 4곳 대상 XPU 5개 이상 목표",
    "[news] aws, nvidia’s sram push could favor samsung 4nm amid high foundry costs, tsmc capacity constraints":
        "높은 파운드리 비용과 TSMC 생산능력 제약 속 AWS·엔비디아 SRAM 추진이 삼성 4nm에 유리할 가능성",
    "[news] aws, nvidia's sram push could favor samsung 4nm amid high foundry costs, tsmc capacity constraints":
        "높은 파운드리 비용과 TSMC 생산능력 제약 속 AWS·엔비디아 SRAM 추진이 삼성 4nm에 유리할 가능성",
}

def translate_to_korean(value: str) -> str:
    original = strip_publisher_suffix(html.unescape(value).strip())
    reviewed = VERIFIED_HEADLINE_TRANSLATIONS.get(re.sub(r"\s+", " ", original).casefold())
    if reviewed:
        return reviewed

    # Convert known company/product identifiers to Korean before translation.
    # This prevents a fallback or machine translation from dropping the actual subject.
    expected_names = []
    for raw, ko in sorted(DISPLAY_KO.items(), key=lambda kv: len(kv[0]), reverse=True):
        if re.search(re.escape(raw), original, flags=re.I):
            expected_names.append(ko)
    expected_names = list(dict.fromkeys(expected_names))

    protected = localize_names(original)
    replacements = {}
    protected_terms = [term for term in keep_terms if term not in DISPLAY_KO]
    for idx, term in enumerate(sorted(protected_terms, key=len, reverse=True)):
        marker = f"ZXKEEP{idx}QZ"
        if term in protected:
            protected = protected.replace(term, marker)
            replacements[marker] = term

    translated = ""
    last_error = None
    # A transient HTTP 429/5xx from the first Google Translate host
    # blocked an alert on 2026-11-11. Rotate between both public
    # frontends with bounded exponential retries, retaining the
    # fail-closed title-fidelity and Korean-script guards below.
    endpoints = (
        "https://translate.googleapis.com/translate_a/single?",
        "https://translate.google.com/translate_a/single?",
    )
    params = urllib.parse.urlencode({
        "client": "gtx",
        "sl": "auto",
        "tl": "ko",
        "dt": "t",
        "q": protected,
    })
    for attempt in range(6):
        try:
            req = urllib.request.Request(
                endpoints[attempt % len(endpoints)] + params,
                headers={
                    "User-Agent": "Mozilla/5.0 khs-watch/1.0",
                    "Accept": "application/json",
                },
            )
            with urllib.request.urlopen(req, timeout=20) as response:
                payload = json.loads(response.read().decode("utf-8"))
            translated = "".join(
                str(segment[0]) for segment in (payload[0] or [])
                if segment and segment[0]
            ).strip()
            if translated:
                break
            last_error = RuntimeError("empty translation response")
        except Exception as exc:
            last_error = exc
            print(
                f"optics_title_translation_retry={attempt + 1} "
                f"endpoint={urllib.parse.urlsplit(endpoints[attempt % len(endpoints)]).hostname} "
                f"error={type(exc).__name__}: {str(exc)[:300]}"
            )
        if attempt < 5:
            time.sleep(min(2 ** attempt, 8))

    # No lossy summary fallback. If accurate Korean translation is unavailable,
    # hold the alert and retry on the next run instead of sending a distorted title.
    if not translated:
        raise RuntimeError(
            "Korean translation unavailable; alert held for retry: "
            + (f"{type(last_error).__name__}: {last_error}" if last_error else "empty result")
        )

    for marker, term in replacements.items():
        translated = translated.replace(marker, term)
    translated = localize_names(translated)
    translated = naturalize_dollar_tokens(translated)
    translated = re.sub(r"\s+", " ", translated).strip()

    if re.search(r"ZX\s*KEEP\s*\d+\s*QZ", translated, re.I):
        raise RuntimeError("Translation altered a protected identifier; alert held for retry")

    if not re.search(r"[가-힣]", translated):
        raise RuntimeError(f"No Korean text after translation; refusing to send: {original}")
    if re.search(r"[\u3400-\u4DBF\u4E00-\u9FFF]", translated):
        raise RuntimeError(f"Chinese/Hanja remained after translation; refusing to send: {translated}")

    # Semantic fidelity guard: every named company/product present in the raw
    # headline must still be present in the Korean headline.
    missing = [name for name in expected_names if name not in translated]
    if missing:
        raise RuntimeError(
            "Translated title lost named subject(s) "
            + ", ".join(missing)
            + f"; refusing to send. raw={original} translated={translated}"
        )
    return translated


def offline_title(value: str):
    original = strip_publisher_suffix(html.unescape(value).strip())
    reviewed = VERIFIED_HEADLINE_TRANSLATIONS.get(re.sub(r"\s+", " ", original).casefold())
    if reviewed:
        return reviewed
    if re.search(r"[가-힣]", original) and not re.search(r"[\u3400-\u4DBF\u4E00-\u9FFF]", original):
        return original
    return None

