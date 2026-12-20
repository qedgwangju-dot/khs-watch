#!/usr/bin/env python3
"""AI 하드웨어·소프트웨어 상대강도: 동일 거래일 종가·독립 가격원천 검증."""
import hashlib
import html
import io
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import uuid
import warnings
from datetime import date, datetime, time as clock_time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / 'data/warsh_ai_rotation_watch_state.json'
TOKEN = (os.getenv('TELEGRAM_BOT_TOKEN') or '').strip()
CHAT_ID = (os.getenv('TELEGRAM_CHAT_ID') or '').strip()
EXPECTED_BOT = (os.getenv('EXPECTED_BOT_USERNAME') or 'khs887900887900008879_bot').strip().lstrip('@')
FORCE_NOTIFY = os.getenv('FORCE_NOTIFY', '0') == '1'
THRESH_5D = float(os.getenv('WARSH_ROTATION_5D_PP') or '5')
THRESH_3D = float(os.getenv('WARSH_ROTATION_3D_PP') or '3')
MAX_SOURCE_GAP_BP = float(os.getenv('WARSH_AI_ROTATION_MAX_SOURCE_GAP_BP') or '12')
METHODOLOGY_VERSION = '2026-12-01-v7-exact-exchange-sessions'
PNG_REPORT_VERSION = '2026-12-20-v1-verified-price-charts'
UA = 'Mozilla/5.0 (compatible; khs-watch/3.2; +https://github.com/qedgwangju-dot/khs-watch)'
YAHOO = 'https://query1.finance.yahoo.com/v8/finance/chart/{}?range=1mo&interval=1d&includePrePost=false'
SYMBOLS = {
    '반도체': 'SOXX', '소프트웨어': 'IGV',
    'Micron': 'MU', 'SanDisk': 'SNDK',
    'Coherent': 'COHR', 'Lumentum': 'LITE', 'Marvell': 'MRVL',
    'Applied Materials': 'AMAT', 'KLA': 'KLAC',
}
BASKETS = {
    '메모리': ['Micron', 'SanDisk'],
    '광연결·네트워크': ['Coherent', 'Lumentum', 'Marvell'],
    '반도체 장비': ['Applied Materials', 'KLA'],
}
NUM = r'[0-9][0-9,.]*'
ROW_PATTERN = re.compile(
    rf'(?<![A-Za-z])([A-Z][a-z]{{2}}\s+\d{{1,2}},\s+20\d{{2}})\s+'
    rf'({NUM})\s+({NUM})\s+({NUM})\s+({NUM})\s+({NUM}|-)\s+'
)
NY = ZoneInfo('America/New_York')
# Published NYSE Group cash-equity holiday / early-close schedules, cross-checked
# against Nasdaq 2026 trading calendar. Fail closed outside the confirmed years.
# https://www.nyse.com/trade/hours-calendars
# https://www.nasdaqtrader.com/Trader.aspx?id=Calendar
EXCHANGE_HOLIDAYS = {
    2025: '01-01 01-09 01-20 02-17 04-18 05-26 06-19 07-04 09-01 11-27 12-25',
    2026: '01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25',
    2027: '01-01 01-18 02-15 03-26 05-31 06-18 07-05 09-06 11-25 12-24',
    2028: '01-17 02-21 04-14 05-29 06-19 07-04 09-04 11-23 12-25',
}
EARLY_CLOSE = {
    2025: '07-03 11-28 12-24',
    2026: '11-27 12-24',
    2027: '11-26',
    2028: '07-03 11-24',
}

def exchange_session(day):
    if day.year not in EXCHANGE_HOLIDAYS:
        raise RuntimeError('공식 거래소 일정 확인 범위 초과 — 휴장일 갱신 필요')
    return day.weekday() < 5 and day.strftime('%m-%d') not in EXCHANGE_HOLIDAYS[day.year].split()

def session_ready_at(day):
    if not exchange_session(day):
        return None
    hour = 13 if day.strftime('%m-%d') in EARLY_CLOSE[day.year].split() else 16
    return datetime.combine(day, clock_time(hour, 45), tzinfo=NY)

def expected_sessions(now, count=7):
    now = now.astimezone(NY)
    day = now.date()
    result = []
    while len(result) < count:
        ready = session_ready_at(day)
        if ready is not None and ready <= now:
            result.append(day.isoformat())
        day -= timedelta(days=1)
    return list(reversed(result))

def today_completed(now):
    ready = session_ready_at(now.date())
    return ready is not None and now >= ready


class DataNotReady(RuntimeError):
    """정상적인 제공처 게시 시차: 잘못된 판정 없이 이번 실행만 보류."""
    pass

def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9'})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read().decode('utf-8', 'replace')

def parse_independent_history(raw):
    plain = html.unescape(re.sub(r'<[^>]+>', ' ', raw))
    plain = re.sub(r'\s+', ' ', plain)
    if 'Historical Data' not in plain:
        raise RuntimeError('외부 마감가격 제공처: 과거가격 표 누락')
    plain = plain.split('Historical Data', 1)[1]
    if 'Data Source:' in plain:
        plain = plain.split('Data Source:', 1)[0]
    out = {}
    for match in ROW_PATTERN.finditer(plain):
        date = datetime.strptime(match.group(1), '%b %d, %Y').date().isoformat()
        price = float(match.group(5).replace(',', ''))
        if not math.isfinite(price) or price <= 0:
            raise RuntimeError(f'비정상 종가: {date} {price}')
        if date in out and out[date] != price:
            raise RuntimeError(f'외부 제공처 중복 날짜 종가 불일치: {date}')
        out[date] = price
    if len(out) < 7:
        raise RuntimeError(f'외부 마감가격 제공처: 유효 일봉 {len(out)}개로 부족')
    return out

def independent_series(symbol, now=None):
    group = 'etf' if symbol in {'SOXX', 'IGV'} else 'stocks'
    url = f'https://stockanalysis.com/{group}/{symbol.lower()}/history/'
    raw = fetch(url)
    headline = html.unescape(re.sub(r'<[^>]+>', ' ', raw))
    headline = re.sub(r'\s+', ' ', headline)
    before_table = headline.split('Historical Data', 1)[0]
    series = parse_independent_history(raw)
    ny_now = now or datetime.now(NY)
    today = ny_now.date().isoformat()
    unfinished_session = not today_completed(ny_now)
    # A live quote may appear as the newest history-table row during market
    # hours. Exclude only that SAME-DAY row; preserve the previous completed
    # session, so every intraday poll is not needlessly suppressed.
    if today in series and ('market open' in before_table.lower() or unfinished_session):
        del series[today]
    if len(series) < 7:
        raise DataNotReady(f'{symbol} 외부 제공처 장중값 제외 후 확정 일봉 부족')
    return series, url

def yahoo_series(symbol, now=None):
    ny_now = now or datetime.now(NY)
    raw = fetch(YAHOO.format(urllib.parse.quote(symbol, safe='')) + f'&cb={int(time.time())}')
    result = ((json.loads(raw).get('chart') or {}).get('result') or [None])[0]
    if not result:
        raise RuntimeError(f'{symbol} Yahoo 가격 이력 없음')
    ticks = result.get('timestamp') or []
    quotes = (((result.get('indicators') or {}).get('quote') or [{}])[0]).get('close') or []
    if len(ticks) != len(quotes):
        raise RuntimeError(f'{symbol} Yahoo 일자/종가 길이 불일치')
    out = {}
    for stamp, value in zip(ticks, quotes):
        if value is None:
            continue
        d = datetime.fromtimestamp(stamp, NY).date().isoformat()
        if d == ny_now.date().isoformat() and not today_completed(ny_now):
            continue
        value = float(value)
        if not math.isfinite(value) or value <= 0:
            raise RuntimeError(f'{symbol} Yahoo 비정상 종가: {d}={value}')
        if d in out and out[d] != value:
            raise RuntimeError(f'{symbol} Yahoo 중복 날짜 종가 불일치: {d}')
        out[d] = value
    # A 1-month Yahoo chart can lag even when the same provider's short
    # rolling chart already has the completed U.S. close. The secondary API
    # is only a fresher retrieval path; StockAnalysis still independently
    # verifies all closes and alert thresholds remain unchanged.
    current_day=ny_now.date().isoformat()
    after_close=today_completed(ny_now)
    if after_close and (not out or max(out)<current_day):
        try:
            alt=YAHOO.replace('query1.finance.yahoo.com','query2.finance.yahoo.com')
            alt=alt.replace('range=1mo','range=5d')
            url=alt.format(urllib.parse.quote(symbol,safe=''))+f'&cb={int(time.time())}'
            payload=json.loads(fetch(url,timeout=10))
            record=((payload.get('chart') or {}).get('result') or [None])[0]
            if isinstance(record,dict):
                dates=record.get('timestamp') or []
                closes=(((record.get('indicators') or {}).get('quote') or [{}])[0]
                        .get('close') or [])
                if len(dates)==len(closes):
                    for stamp,value in zip(dates,closes):
                        if value is None:
                            continue
                        when=datetime.fromtimestamp(stamp,NY).date().isoformat()
                        if when==current_day and math.isfinite(float(value)) and float(value)>0:
                            out[current_day]=float(value)
                            break
        except (ValueError,TypeError,KeyError,RuntimeError,OSError):
            pass
    if len(out) < 7:
        raise RuntimeError(f'{symbol} Yahoo 완료 일봉 부족')
    return out

def compare_two_sources(name, symbol, official, yahoo, sample_dates):
    differences = {}
    for d in sample_dates:
        if d not in official or d not in yahoo:
            raise RuntimeError(f'{symbol} {d} 두 제공처의 완료 종가가 일치하는 날짜에 없음')
        a = float(official[d])
        b = float(yahoo[d])
        if not all(math.isfinite(v) and v > 0 for v in (a,b)):
            raise RuntimeError(f'{symbol} {d} 유효하지 않은 종가')
        diff_bp = abs(a - b) / a * 10000
        differences[d] = round(diff_bp, 4)
        if diff_bp > MAX_SOURCE_GAP_BP:
            raise RuntimeError(
                f'{symbol} {d} 마감 종가 제공처 불일치 {diff_bp:.2f}bp '
                f'(독립 마감가격 {a:.4f}, Yahoo {b:.4f})'
            )
    return {
        'ticker': symbol,
        'date': sample_dates[-1],
        'primary_close': float(official[sample_dates[-1]]),
        'yahoo_close': float(yahoo[sample_dates[-1]]),
        'max_gap_bp': max(differences.values()),
        'gap_by_date_bp': differences,
        'checked_close_prices': {d: round(float(official[d]), 4) for d in sample_dates},
    }

# Official issuer/SEC prospectus supplement: 3-for-1 SOXX forward split,
# distributed after 2026-11-04 close; ex-date 2026-11-05.
# https://www.sec.gov/Archives/edgar/data/1100663/000119312526430480/d156277d497.htm
SOXX_SPLIT_EX_DATE = '2026-11-05'
SOXX_SPLIT_RATIO = 3.0


def align_official_soxx_split_basis(independent, yahoo):
    """Compare SOXX closes on the same share basis, never infer a market crash.

    StockAnalysis may back-adjust history to post-split units before Yahoo does.
    Only the disclosed SOXX split, dates before its ex-date and an exact 3:1
    scale agreement qualify. Other vendors, symbols and wrong prices fail closed.
    """
    primary = {name: dict(series) for name, series in independent.items()}
    secondary = {name: dict(series) for name, series in yahoo.items()}
    a = primary.get('SOXX') or {}
    b = secondary.get('SOXX') or {}
    adjusted = []
    for d in sorted(set(a) & set(b)):
        if d >= SOXX_SPLIT_EX_DATE:
            continue
        x, y = float(a[d]), float(b[d])
        if x <= 0 or y <= 0:
            raise RuntimeError('SOXX 액면분할 가격이 유효하지 않음')
        if abs((y / x) / SOXX_SPLIT_RATIO - 1) * 10000 <= MAX_SOURCE_GAP_BP:
            b[d] = y / SOXX_SPLIT_RATIO
            adjusted.append('Yahoo ' + d)
        elif abs((x / y) / SOXX_SPLIT_RATIO - 1) * 10000 <= MAX_SOURCE_GAP_BP:
            a[d] = x / SOXX_SPLIT_RATIO
            adjusted.append('independent ' + d)

    # A vendor might not back-adjust either pre-split price even after the
    # first split-adjusted post-ex-date bar. Detect this discontinuity on the
    # first post-split session and scale that vendor's old bars only.
    for vendor, series in (('independent', a), ('Yahoo', b)):
        pre = [d for d in series if d < SOXX_SPLIT_EX_DATE]
        post = [d for d in series if d >= SOXX_SPLIT_EX_DATE]
        if not pre or not post:
            continue
        last_pre, first_post = max(pre), min(post)
        prior, current = float(series[last_pre]), float(series[first_post])
        if prior <= 0 or current <= 0:
            raise RuntimeError('SOXX 분할 전후 가격이 유효하지 않음')
        # A legitimate next-day move should not be confused with a 3:1 share
        # split; only an unmistakable ratio near the official split is fixed.
        ratio = prior / current
        if 2.3 <= ratio <= 3.7:
            for d in pre:
                series[d] = float(series[d]) / SOXX_SPLIT_RATIO
            adjusted.append(vendor + ' pre-ex historical bars')
    return primary, secondary, {
        'ticker': 'SOXX', 'event': 'official 3:1 split',
        'ex_date': SOXX_SPLIT_EX_DATE,
        'factor': SOXX_SPLIT_RATIO,
        'adjusted_bars': len(adjusted),
        'note': 'price-basis adjustment only; no trading return or confirmed signal inferred',
    }


def _soxx_split_day_close_references():
    """Get 2026-11-05 SOXX close only from dated public sources."""
    proven={}
    url=('https://api.nasdaq.com/api/quote/SOXX/historical'
         '?assetclass=etf&fromdate=2026-11-05&todate=2026-11-05&limit=5')
    try:
        payload=json.loads(fetch(url,timeout=12))
        rows=(((payload.get('data') or {}).get('tradesTable') or {}).get('rows') or [])
        for row in rows:
            if str(row.get('date') or '').strip() in ('11/05/2026','Nov 5, 2026','Nov 05, 2026'):
                value=float(str(row.get('close') or '').replace('$','').replace(',',''))
                if 0<value<2000:
                    proven['Nasdaq historical']=value
                    break
    except (ValueError,TypeError,KeyError,OSError,RuntimeError):
        pass
    url='https://www.schwab.wallst.com/Prospect/Research/etfs/performance.asp?symbol=soxx'
    try:
        raw=fetch(url,timeout=12)
        plain=html.unescape(re.sub(r'<[^>]+>',' ',raw))
        plain=re.sub(r'\s+',' ',plain)
        match=re.search(r'Last Price.{0,350}?(\$\s*[\d,]+\.\d{2})'
                        r'.{0,700}?As of close\s+11/05/2026\b',plain,re.I)
        if match:
            value=float(match.group(1).replace('$','').replace(',','').strip())
            if 0<value<2000:
                proven['Schwab dated close']=value
    except (ValueError,TypeError,OSError,RuntimeError):
        pass
    return proven


def _soxx_split_exdate_consensus(primary,secondary,reference):
    """Resolve a split-day outlier only with date-specific third-source proof."""
    key=SOXX_SPLIT_EX_DATE
    a=(primary.get('SOXX') or {}).get(key)
    b=(secondary.get('SOXX') or {}).get(key)
    if a is None or b is None:
        return primary,secondary,None
    a,b=float(a),float(b)
    if a<=0 or b<=0:
        raise RuntimeError('SOXX split-day invalid close')
    if abs(a-b)/a*10000<=MAX_SOURCE_GAP_BP:
        return primary,secondary,None
    match_a=[name for name,v in (reference or {}).items()
             if float(v)>0 and abs(float(v)-a)/float(v)*10000<=MAX_SOURCE_GAP_BP]
    match_b=[name for name,v in (reference or {}).items()
             if float(v)>0 and abs(float(v)-b)/float(v)*10000<=MAX_SOURCE_GAP_BP]
    if bool(match_a)==bool(match_b):
        raise RuntimeError('SOXX ex-date close unverified; original alert remains blocked')
    left={k:dict(v) for k,v in primary.items()}
    right={k:dict(v) for k,v in secondary.items()}
    if match_b:
        left['SOXX'][key]=b
        accepted,outlier,proof=b,a,match_b
    else:
        right['SOXX'][key]=a
        accepted,outlier,proof=a,b,match_a
    return left,right,{'date':key,'accepted':accepted,'outlier':outlier,
                       'independent_source':proof,'max_gap_bp':MAX_SOURCE_GAP_BP}


def build_snapshot(independent, yahoo, now=None):
    ny_now = now or datetime.now(NY)
    syms = set(SYMBOLS.values())
    if set(independent) != syms or set(yahoo) != syms:
        raise RuntimeError('9개 검증 종목 목록 불일치')
    independent, yahoo, split_audit = align_official_soxx_split_basis(independent, yahoo)
    # Lock the required exchange sessions BEFORE comparing prices. Intersecting
    # vendor dates and counting rows silently turns missing sessions into
    # older 3/5-day anchors even when all prices agree.
    check_dates = expected_sessions(ny_now)
    latest = check_dates[-1]
    ny_today = ny_now.date().isoformat()
    for source, series in (('StockAnalysis', independent), ('Yahoo', yahoo)):
        for ticker in sorted(syms):
            bars = series[ticker]
            if not bars:
                raise RuntimeError(f'{source} {ticker} 조회 결과 비어 있음')
            if max(bars) > ny_today:
                raise RuntimeError(f'{source} {ticker} 미래 날짜 일봉')
            if max(bars) > latest:
                raise RuntimeError(f'{source} {ticker} 장중값 또는 휴장일 일봉 사용 금지')
            missing = [d for d in check_dates if d not in bars]
            if missing:
                if missing == [latest]:
                    ready = session_ready_at(date.fromisoformat(latest))
                    if ready is not None and ny_now - ready <= timedelta(hours=4):
                        raise DataNotReady(f'{source} {ticker} 최신 종가 게시 시차: {latest}')
                raise RuntimeError(f'{source} {ticker} 필수 거래일 종가 누락: {", ".join(missing)} — 판정·송출·상태 갱신 차단')
    d1, d3, d5 = check_dates[-2], check_dates[-4], check_dates[-6]
    source_checks = {}
    returns = {}
    secondary_returns = {}
    for name, symbol in SYMBOLS.items():
        a, b = independent[symbol], yahoo[symbol]
        source_checks[name] = compare_two_sources(name, symbol, a, b, check_dates)
        returns[name] = {
            '1d': (a[latest] / a[d1] - 1) * 100,
            '3d': (a[latest] / a[d3] - 1) * 100,
            '5d': (a[latest] / a[d5] - 1) * 100,
        }
        secondary_returns[name] = {
            '1d': (b[latest] / b[d1] - 1) * 100,
            '3d': (b[latest] / b[d3] - 1) * 100,
            '5d': (b[latest] / b[d5] - 1) * 100,
        }
    sw, semi = returns['소프트웨어'], returns['반도체']
    rel3 = semi['3d'] - sw['3d']
    rel5 = semi['5d'] - sw['5d']
    baskets = {}
    count = 0
    for group, names in BASKETS.items():
        ret5 = sum(returns[name]['5d'] for name in names) / len(names)
        diff5 = ret5 - sw['5d']
        baskets[group] = {'5d': ret5, 'vs_software_5d': diff5, 'sample_count': len(names)}
        if diff5 >= THRESH_5D:
            count += 1
    active = rel5 >= THRESH_5D and rel3 >= THRESH_3D and count >= 2

    # Keep exact-price validation and the final threshold gate strict.
    # A few basis points in otherwise verified closes may round to adjacent
    # tenths (e.g. SNDK -39.34% vs -39.37% => -39.3% vs -39.4%).
    # Treat ONLY a <=0.05 percentage-point difference across a one-decimal
    # boundary as presentation uncertainty, with an explicit message note.
    # Larger discrepancies or any threshold disagreement still fail closed.
    def shown(value):
        return f'{float(value):+.1f}'
    rounding_disagreements = []
    def verify_display(label, first, second, unit='%'):
        if shown(first) == shown(second):
            return
        if abs(float(first) - float(second)) < 0.05:
            rounding_disagreements.append(
                f'{label}: {shown(first)}{unit} / {shown(second)}{unit} (반올림 경계)'
            )
            return
        raise RuntimeError(
            f'{label} 표시 수익률 제공처 불일치: '
            f'{shown(first)}{unit} vs {shown(second)}{unit}'
        )
    for name in SYMBOLS:
        for window in ('3d', '5d'):
            verify_display(f'{name} {window}', returns[name][window],
                           secondary_returns[name][window])
    alt_rel3 = secondary_returns['반도체']['3d'] - secondary_returns['소프트웨어']['3d']
    alt_rel5 = secondary_returns['반도체']['5d'] - secondary_returns['소프트웨어']['5d']
    for label, x, y in [('3거래일 초과수익', rel3, alt_rel3), ('5거래일 초과수익', rel5, alt_rel5)]:
        verify_display(label, x, y, unit='%p')
    alt_count = 0
    for group, names in BASKETS.items():
        alt_avg = sum(secondary_returns[name]['5d'] for name in names) / len(names)
        alt_diff = alt_avg - secondary_returns['소프트웨어']['5d']
        verify_display(f'{group} 묶음 5d', baskets[group]['5d'], alt_avg)
        verify_display(f'{group} 대 소프트웨어 5d', baskets[group]['vs_software_5d'], alt_diff, unit='%p')
        if (alt_diff >= THRESH_5D) != (diff5_by_group := (baskets[group]['vs_software_5d'] >= THRESH_5D)):
            raise RuntimeError(f'{group} 묶음 확정 임계값 제공처 불일치 — 송출 차단')
        if alt_diff >= THRESH_5D:
            alt_count += 1
    alt_active = alt_rel5 >= THRESH_5D and alt_rel3 >= THRESH_3D and alt_count >= 2
    if (alt_active != active
            or (alt_rel3 >= THRESH_3D) != (rel3 >= THRESH_3D)
            or (alt_rel5 <= -THRESH_5D) != (rel5 <= -THRESH_5D)
            or (alt_rel5 >= THRESH_5D) != (rel5 >= THRESH_5D)):
        raise RuntimeError('두 제공처의 상대강도 임계값 판정 불일치 — 송출 차단')

    if active and count == 3:
        verdict = 'AI 하드웨어 확산 확인 — 반도체에서 메모리·광연결·장비까지 동반 우위'
    elif active:
        verdict = 'AI 하드웨어 우위 지속 — 공급망 확산 일부 확인'
    elif rel5 >= THRESH_5D:
        verdict = '반도체 우위지만 공급망 확산 확인 부족'
    elif rel5 <= -THRESH_5D:
        verdict = '소프트웨어 상대우위 — 하드웨어 로테이션 약화'
    else:
        verdict = '뚜렷한 구조적 로테이션 미확인'
    return {
        'date': latest, 'window': {'1d': d1, '3d': d3, '5d': d5},
        'methodology_version': METHODOLOGY_VERSION,
        'price_basis': 'StockAnalysis / S&P Global Market Intelligence·Yahoo 완료 일봉 교차검증; SOXX 2026-11-05 3:1 분할조정 기준',
        'source_gap_limit_bp': MAX_SOURCE_GAP_BP,
        'source_checks': source_checks,
        'rounding_uncertainty': rounding_disagreements,
        'corporate_action_basis': split_audit,
        'returns': returns, 'relative_3d': rel3, 'relative_5d': rel5,
        'baskets': baskets, 'confirm_count': count, 'active': active,
        'verdict': verdict, 'updated_at_utc': datetime.now(timezone.utc).isoformat(),
    }

def snapshot():
    independent,yahoo={},{}
    now = datetime.now(NY)
    for ticker in SYMBOLS.values():
        independent[ticker],_=independent_series(ticker, now=now)
        yahoo[ticker]=yahoo_series(ticker, now=now)
    audit=None
    key=SOXX_SPLIT_EX_DATE
    a=(independent.get('SOXX') or {}).get(key)
    b=(yahoo.get('SOXX') or {}).get(key)
    if a is not None and b is not None and a>0 and b>0:
        if abs(a-b)/a*10000>MAX_SOURCE_GAP_BP:
            independent,yahoo,audit=_soxx_split_exdate_consensus(
                independent,yahoo,_soxx_split_day_close_references())
    result=build_snapshot(independent,yahoo,now=now)
    if audit:
        result['corporate_action_basis']['exdate_external_reference']=audit
        result['price_basis']+=' · SOXX 분할일 외부 종가 추가 검증'
    return result


def load_state():
    if not STATE_PATH.exists():
        return {}
    try:
        state = json.loads(STATE_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise RuntimeError('AI 상대강도 상태파일 조회·해석 실패 — 기준선 초기화 금지') from None
    if not isinstance(state, dict) or (state and not state.get('date')):
        raise RuntimeError('AI 상대강도 상태파일 스키마 오류 — 전송 차단')
    return state

def save_state(s):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(s, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    tmp.replace(STATE_PATH)

def in_actions():
    return os.getenv('GITHUB_ACTIONS') == 'true'

def git(*args, env=None, data=None, check=True):
    # Do not expose credential-containing remote URLs or stderr.
    result = subprocess.run(['git', *args], cwd=ROOT, env=env, input=data,
                            text=True, capture_output=True, timeout=45)
    if check and result.returncode:
        raise RuntimeError(f'AI 상대강도 상태 Git {args[0]} 실패')
    return result

def remote_baseline():
    git('fetch', '--quiet', 'origin', 'main')
    head = git('rev-parse', 'refs/remotes/origin/main').stdout.strip()
    rel = STATE_PATH.relative_to(ROOT).as_posix()
    payload = git('show', f'{head}:{rel}')
    state = json.loads(payload.stdout)
    if not isinstance(state, dict) or (state and not state.get('date')):
        raise RuntimeError('AI 상대강도 원격 상태 스키마 오류')
    return head, state

def persist_exact_state(expected, updated):
    """Write this alert's state only, without touching the shared checkout/index.
    Compare-and-swap existing remote state, no force-push or other staged files.
    """
    if not in_actions():
        save_state(updated)
        return
    rel = STATE_PATH.relative_to(ROOT).as_posix()
    for attempt in range(4):
        head, actual = remote_baseline()
        if actual == updated:
            save_state(updated)
            return
        if actual != expected:
            raise RuntimeError('AI 상대강도 원격 기준선 변경 — 중복 발송 방지로 중단')
        with tempfile.TemporaryDirectory(prefix='ai-rotation-index-') as directory:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
            blob = git('hash-object', '-w', '--stdin',
                       data=json.dumps(updated, indent=2, ensure_ascii=False)+'\n').stdout.strip()
            git('read-tree', head, env=env)
            git('update-index', '--add', '--cacheinfo', f'100644,{blob},{rel}', env=env)
            tree = git('write-tree', env=env).stdout.strip()
            commit = git('-c', 'user.name=github-actions[bot]', '-c',
                         'user.email=41898282+github-actions[bot]@users.noreply.github.com',
                         'commit-tree', tree, '-p', head,
                         '-m', 'Persist AI rotation delivery state only').stdout.strip()
        pushed = git('push', 'origin', f'{commit}:refs/heads/main', check=False)
        if pushed.returncode == 0:
            _, confirmed = remote_baseline()
            if confirmed != updated:
                raise RuntimeError('AI 상대강도 원격 상태 저장 재확인 실패')
            save_state(updated)
            return
        time.sleep(attempt+1)
    raise RuntimeError('AI 상대강도 상태 원격 저장 실패 — 기존 전송 기록 재확인 필요')

def telegram_json(request, timeout=25):
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            output = json.loads(response.read().decode('utf-8'))
    except Exception:
        raise RuntimeError('Telegram 응답 조회 실패 또는 전송 결과 미확인') from None
    if not isinstance(output,dict):
        raise RuntimeError('Telegram 응답 형식 오류')
    return output

def get_bot_username():
    if not TOKEN:
        raise RuntimeError('Telegram 토큰이 없습니다')
    payload = telegram_json(f'https://api.telegram.org/bot{TOKEN}/getMe', timeout=20)
    if not payload.get('ok'):
        raise RuntimeError('Telegram 봇 신원확인 실패')
    return str((payload.get('result') or {}).get('username') or '')

def source_link(label, url):
    return f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'

def send(msg, before_send=None, photo=None, audit=True):
    if not CHAT_ID:
        raise RuntimeError('Telegram 채팅 식별값이 없습니다')
    username = get_bot_username()
    if username.lower() != EXPECTED_BOT.lower():
        raise RuntimeError(f'Telegram 봇 불일치: 예상 @{EXPECTED_BOT}, 실제 @{username}')
    if photo is None and len(msg) >= 4096:
        raise RuntimeError('Telegram 글자 수 초과 — 내용 잘림 전송 금지')
    query = urllib.parse.urlencode({'chat_id': CHAT_ID})
    target = telegram_json(f'https://api.telegram.org/bot{TOKEN}/getChat?{query}')
    chat = target.get('result') or {}
    resolved = chat.get('id')
    matches = (str(chat.get('username') or '').casefold() == CHAT_ID[1:].casefold()
               if CHAT_ID.startswith('@') else str(resolved) == CHAT_ID)
    if target.get('ok') is not True or type(resolved) is not int or not matches:
        raise RuntimeError('Telegram 지정 채팅 검증 실패 — 전송 차단')
    payload = urllib.parse.urlencode({
        'chat_id': str(resolved), 'text': msg, 'parse_mode': 'HTML', 'disable_web_page_preview': 'true'
    }).encode()
    request = (photo_request(resolved,msg,photo) if photo is not None else
               urllib.request.Request(f'https://api.telegram.org/bot{TOKEN}/sendMessage',data=payload,method='POST'))
    if before_send is not None:
        before_send()
    output = telegram_json(request,timeout=40 if photo is not None else 25)
    result = output.get('result') or {}
    mid = result.get('message_id')
    if (output.get('ok') is not True or type(mid) is not int or mid <= 0
            or (result.get('chat') or {}).get('id') != resolved):
        raise RuntimeError('Telegram 전송·수신처 미확인 — 보류 기록 대조 전 재시도 금지')
    if photo is not None:
        sizes=result.get('photo')
        if not isinstance(sizes,list) or not sizes or not any(
                isinstance(q,dict) and q.get('file_id') and q.get('width',0)>0 and q.get('height',0)>0 for q in sizes):
            raise RuntimeError('Telegram 사진 전송 결과 미확인 — 텍스트 대체 성공 처리 금지')
        if audit:
            print('ai_rotation_photo_delivery_confirmed=true',flush=True)
    if audit:
        print('ai_rotation_response_chat_verified=true', flush=True)
        print(f'ai_rotation_telegram_delivery_confirmed=true bot=@{username} id={mid}',flush=True)
    return mid

def displayed_signature(s):
    """Hash only what a reader actually sees, not raw float noise or timestamps."""
    def fmt(x): return f'{float(x):+.1f}'
    shown = {
        'date': s['date'],
        'window': s['window'],
        'verdict': s['verdict'],
        'main': {
            name: {w: fmt(s['returns'][name][w]) for w in ('3d', '5d')}
            for name in ('반도체', '소프트웨어')
        },
        'relative_3d': fmt(s['relative_3d']),
        'relative_5d': fmt(s['relative_5d']),
        'baskets': {
            name: {k: fmt(s['baskets'][name][k]) for k in ('5d', 'vs_software_5d')}
            for name in BASKETS
        }
    }
    return hashlib.sha256(json.dumps(shown, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

def visible_changed(old, s):
    def fmt(x): return f'{float(x):+.1f}'
    try:
        fields = [
            ('반도체', '3d'), ('반도체', '5d'),
            ('소프트웨어', '3d'), ('소프트웨어', '5d')
        ]
        if any(fmt(old['returns'][n][w]) != fmt(s['returns'][n][w]) for n, w in fields):
            return True
        for w in ('relative_3d', 'relative_5d'):
            if fmt(old[w]) != fmt(s[w]):
                return True
        for group in BASKETS:
            for key in ('5d', 'vs_software_5d'):
                if fmt(old['baskets'][group][key]) != fmt(s['baskets'][group][key]):
                    return True
    except (KeyError, TypeError, ValueError):
        return True
    return False

def message(s, correction=False, old=None):
    old = old or {}
    semi = s['returns']['반도체']
    sw = s['returns']['소프트웨어']
    title = '[정정·AI 하드웨어·소프트웨어 상대강도]' if correction else '[AI 하드웨어·소프트웨어 상대강도]'
    lines = [
        title, f"기준: {s['date']} 미국 정규장 마감 종가",
        f"3거래일 비교: {s['window']['3d']} → {s['date']}",
        f"5거래일 비교: {s['window']['5d']} → {s['date']}", ''
    ]
    if correction:
        lines += [
            '<b>정정 사유</b>',
            '• 이전 송출과 비교해 기준일·표시 수익률·판정 중 실제 변경된 항목이 있어 재검산했습니다.',
            '• 두 원천의 종가와 표시 수익률까지 일치하는 자료로 판정합니다.',
            ''
        ]
        if old.get('date') == s['date']:
            lines.append(f"• 직전 반도체 3거래일 {float(old.get('returns',{}).get('반도체',{}).get('3d',0)):+.1f}% → 재검산 {semi['3d']:+.1f}%")
    lines += [
        '<b>핵심 판정</b>', f"• <b>{html.escape(s['verdict'])}</b>", '',
        '<b>현재 숫자</b>',
        f"• 반도체(SOXX): 3거래일 {semi['3d']:+.1f}% · 5거래일 {semi['5d']:+.1f}%",
        f"• 소프트웨어(IGV): 3거래일 {sw['3d']:+.1f}% · 5거래일 {sw['5d']:+.1f}%",
        f"• 반도체 초과수익: 3거래일 {s['relative_3d']:+.1f}%p · 5거래일 {s['relative_5d']:+.1f}%p"
    ]
    for group, basket in s['baskets'].items():
        lines.append(
            f"• {html.escape(group)} 표본 {basket['sample_count']}개: "
            f"5거래일 {basket['5d']:+.1f}% · 소프트웨어 대비 {basket['vs_software_5d']:+.1f}%p"
        )
    if s['relative_5d'] <= -THRESH_5D:
        meaning = '최근 5거래일은 반도체가 소프트웨어보다 약했습니다. 주가의 상대강도 신호이지 실제 AI 설비투자 축소나 기업 수주 감소가 확인됐다는 뜻은 아닙니다.'
    elif s['relative_5d'] >= THRESH_5D:
        meaning = '최근 5거래일은 반도체가 소프트웨어보다 강했습니다. 본업 수주·매출까지 개선됐는지는 따로 확인해야 합니다.'
    else:
        meaning = '현재 상대강도 차이만으로 지속적인 투자자 선호 변화를 단정하기 어렵습니다.'
    maxgap = max(row['max_gap_bp'] for row in s['source_checks'].values())
    lines += [
        '', '<b>쉽게 말하면</b>', f"• {meaning}",
        '• 메모리·광연결·장비는 지정된 대표 종목의 동일가중 수익률 평균이며 업종 전체의 수익률이나 자금유입 통계가 아닙니다.',
        '• 첫째, 3거래일·5거래일 신호가 이어지는지 보고, 둘째, 실제 실적·주문·ETF 자금흐름을 별도로 확인합니다.',
        '', '<b>가격 검증</b>',
        f"• 기준: 9개 종목 공식 7개 연속 거래일·두 제공처 종가 검증 · 최대 차이 {maxgap:.2f}bp (허용 {MAX_SOURCE_GAP_BP:.0f}bp)",
        '• 3·5거래일 수익률·초과수익·업종 묶음·임계값 판정을 대조하며 반올림 경계 차이는 최대 0.05%p만 별도 표시합니다.',
        '• 종가 허용 범위 초과·반올림 경계 이외 수익률 불일치·임계값 판정 차이는 전송과 상태 갱신을 차단합니다.',
        *(('• 반올림 경계: ' + '; '.join(s['rounding_uncertainty']),)
          if s.get('rounding_uncertainty') else ()),
        '', '<b>원천</b>',
        f"{source_link('SOXX 마감가격', 'https://stockanalysis.com/etf/soxx/history/')} · "
        f"{source_link('IGV 마감가격', 'https://stockanalysis.com/etf/igv/history/')} · "
        f"{source_link('SOXX 원자료 보조', 'https://finance.yahoo.com/quote/SOXX/')} · "
        f"{source_link('IGV 원자료 보조', 'https://finance.yahoo.com/quote/IGV/')}"
    ]
    return '\n'.join(lines)


def chart_data(s, old=None, correction=False):
    """Use the same checked 7 consecutive closes as the text signal.
    No extra quote provider, interpolation, simulated prices or inferred flows.
    """
    names = list(SYMBOLS)
    prices = {name: s['source_checks'][name]['checked_close_prices'] for name in names}
    dates = sorted(prices['반도체'])
    expected = expected_sessions(datetime.combine(date.fromisoformat(s['date']),
                                                   clock_time(18), tzinfo=NY))
    if dates != expected or dates[-1] != s['date'] or any(sorted(v) != dates for v in prices.values()):
        raise RuntimeError('PNG 원자료의 공식 7개 거래일 불일치')
    if s['window'] != {'1d':dates[-2], '3d':dates[-4], '5d':dates[-6]}:
        raise RuntimeError('PNG·본문 비교기간 불일치')
    if any(not math.isfinite(float(v)) or float(v)<=0
           for row in prices.values() for v in row.values()):
        raise RuntimeError('PNG 원자료 종가 오류')
    def ret(name, end, start):
        return (float(prices[name][dates[end]])/float(prices[name][dates[start]])-1)*100
    cur = {name: {w:float(s['returns'][name][w]) for w in ('3d','5d')} for name in names}
    prev = {name:{'3d':ret(name,-2,-5),'5d':ret(name,-2,-7)} for name in names}
    prev_date = dates[-2]
    # A correction compares with the actual preceding same-date snapshot only
    # if its trading window was valid; normal reports compare prior close.
    if correction and old and old.get('date')==s['date'] and old.get('window')==s['window']:
        try:
            candidate={name:{w:float(old['returns'][name][w]) for w in ('3d','5d')} for name in names}
            if all(math.isfinite(v) for row in candidate.values() for v in row.values()):
                prev,prev_date=candidate,old['date']+' 직전판'
        except (KeyError,TypeError,ValueError):
            pass
    for name in names:
        for w,n in (('3d',-4),('5d',-6)):
            if abs(ret(name,-1,n)-cur[name][w])>0.005:
                raise RuntimeError(f'PNG와 본문 수익률 불일치: {name} {w}')
    def group_values(rows):
        return {g:sum(rows[n]['5d'] for n in members)/len(members) for g,members in BASKETS.items()}
    groups=group_values(cur)
    pgroups=group_values(prev)
    spread={w:cur['반도체'][w]-cur['소프트웨어'][w] for w in ('3d','5d')}
    pspread={w:prev['반도체'][w]-prev['소프트웨어'][w] for w in ('3d','5d')}
    for w in ('3d','5d'):
        if abs(spread[w]-float(s['relative_'+w]))>1e-8:
            raise RuntimeError('PNG·본문 반도체 초과수익 불일치')
    for g,value in groups.items():
        if abs(value-float(s['baskets'][g]['5d']))>1e-8 or abs(value-cur['소프트웨어']['5d']-float(s['baskets'][g]['vs_software_5d']))>1e-8:
            raise RuntimeError('PNG·본문 업종 묶음 불일치')
    return dict(dates=dates,prices=prices,current=cur,previous=prev,prev_date=prev_date,
                groups=groups,previous_groups=pgroups,spread=spread,previous_spread=pspread)

def visual_interpretation(s, v):
    # Explain the measured arithmetic change; never invent economic causation.
    c,p=v['spread']['5d'],v['previous_spread']['5d']
    direction='확대' if c>p else ('축소' if c<p else '유지')
    ds=v['current']['반도체']['5d']-v['previous']['반도체']['5d']
    dw=v['current']['소프트웨어']['5d']-v['previous']['소프트웨어']['5d']
    count=int(s['confirm_count'])
    lead=max(s['baskets'],key=lambda g:s['baskets'][g]['vs_software_5d'])
    return (
        f'변화 원인(가격 기준): 5일 격차 {direction} {abs(c-p):.1f}%p = 반도체 수익률 변화 {ds:+.1f}%p - 소프트웨어 변화 {dw:+.1f}%p.',
        f'증시·산업 의미: 5일 상대우위가 가장 큰 표본은 {lead}({s["baskets"][lead]["vs_software_5d"]:+.1f}%p); 확산 기준 충족 {count}/3개.',
        '실제 자금유입·AI 주문·기업 실적·금리 등 경제적 원인은 이 가격자료만으로 미확인.',
        f'다음 확인: 3일 격차 {THRESH_3D:g}%p 이상, 5일 {THRESH_5D:g}%p 이상, 3개 묶음 중 2개 이상 {THRESH_5D:g}%p 우위가 동시에 충족되면 하드웨어 우위 신호.',
        f'5일 격차 -{THRESH_5D:g}%p 이하이면 소프트웨어 우위 신호. 가격 지속성과 실제 ETF 자금흐름·수주를 별도로 확인.',
    )

def caption_chars(value):
    plain=html.unescape(re.sub(r'<[^>]+>','',value))
    return len(plain.encode('utf-16-le'))//2

def report_caption(s, v, correction=False, old=None):
    base=message(s,correction=correction,old=old)
    change=(f"\n\n직전 비교({v['prev_date']}): "
            f"3일 {v['previous_spread']['3d']:+.1f} → {v['spread']['3d']:+.1f}%p "
            f"({v['spread']['3d']-v['previous_spread']['3d']:+.1f}%p), "
            f"5일 {v['previous_spread']['5d']:+.1f} → {v['spread']['5d']:+.1f}%p "
            f"({v['spread']['5d']-v['previous_spread']['5d']:+.1f}%p).")
    full=base+change
    if caption_chars(full)<=1024:
        return full
    # Telegram photo caption cap. Keep ALL measured headline figures and links;
    # the chart report contains the full expanded analysis and validation notes.
    title='정정·AI 하드웨어·소프트웨어 상대강도' if correction else 'AI 하드웨어·소프트웨어 상대강도'
    semi,sw=s['returns']['반도체'],s['returns']['소프트웨어']
    lines=[f'<b>[{title}]</b>',f"기준: {s['date']} 미국 정규장 종가",
           f"3일 {s['window']['3d']} → {s['date']} / 5일 {s['window']['5d']} → {s['date']}",
           '<b>'+html.escape(s['verdict'])+'</b>',
           f"반도체(SOXX): 3일 {semi['3d']:+.1f}% · 5일 {semi['5d']:+.1f}%",
           f"소프트웨어(IGV): 3일 {sw['3d']:+.1f}% · 5일 {sw['5d']:+.1f}%",
           f"초과수익: 3일 {s['relative_3d']:+.1f}%p · 5일 {s['relative_5d']:+.1f}%p"]
    for g,b in s['baskets'].items():
        lines.append(f"{g} {b['sample_count']}개: 5일 {b['5d']:+.1f}% · 대비 {b['vs_software_5d']:+.1f}%p")
    lines.extend([change.strip(),
        f"검증: 9종목·7거래일·2원천, 최대 {max(x['max_gap_bp'] for x in s['source_checks'].values()):.2f}bp (한도 {MAX_SOURCE_GAP_BP:g}bp).",
        '가격 상대강도이며 실제 자금유입·실적 확정 아님. 세부 추세·원인·다음 조건은 이미지 참조.',
        source_link('SOXX 종가','https://stockanalysis.com/etf/soxx/history/')+' · '+
        source_link('IGV 종가','https://stockanalysis.com/etf/igv/history/')+' · '+
        source_link('Yahoo SOXX','https://finance.yahoo.com/quote/SOXX/')+' · '+
        source_link('Yahoo IGV','https://finance.yahoo.com/quote/IGV/')])
    result='\n'.join(lines)
    if caption_chars(result)>1024:
        raise RuntimeError('PNG 설명문 Telegram 글자수 제한 초과')
    return result

def render_png(s, v, correction=False):
    """Render one real-data PNG in an isolated temporary dependency directory."""
    with tempfile.TemporaryDirectory(prefix='ai-rotation-png-') as temp:
        tmp=Path(temp)
        os.environ.setdefault('MPLCONFIGDIR',str(tmp/'mpl-config'))
        try:
            import matplotlib
        except ImportError:
            target=tmp/'packages'
            subprocess.run([sys.executable,'-m','pip','install','--disable-pip-version-check',
                            '--quiet','--target',str(target),'matplotlib==3.10.8'],
                           check=True,timeout=100)
            sys.path.insert(0,str(target))
            import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        import matplotlib.ticker as mt
        from matplotlib import font_manager as fm
        from matplotlib.ft2font import FT2Font
        from matplotlib.patches import FancyBboxPatch
        from PIL import Image
        notes=visual_interpretation(s,v)
        required=set('AI 하드웨어 소프트웨어 상대강도 '+s['verdict']+' '.join(notes)+' '.join(BASKETS))
        required={ord(ch) for ch in required if '\uac00'<=ch<='\ud7a3'}
        paths=[]
        try:
            paths=subprocess.check_output(['fc-list',':lang=ko','-f','%{file}\n'],text=True,timeout=8).splitlines()
        except (OSError,subprocess.SubprocessError):
            pass
        family=None
        def usable(path):
            try:
                if required.issubset(FT2Font(str(path)).get_charmap()):
                    fm.fontManager.addfont(str(path))
                    return fm.FontProperties(fname=str(path)).get_name()
            except (OSError,ValueError,RuntimeError):
                pass
            return None
        for path in paths:
            family=usable(path)
            if family:
                break
        if not family:
            # Official open-source Noto Sans KR from Google Fonts, no OS
            # package installation, repository asset, secret or paid service.
            font=tmp/'NotoSansKR.ttf'
            url='https://raw.githubusercontent.com/google/fonts/main/ofl/notosanskr/NotoSansKR%5Bwght%5D.ttf'
            req=urllib.request.Request(url,headers={'User-Agent':UA})
            with urllib.request.urlopen(req,timeout=25) as response:
                raw=response.read(20_000_001)
            if len(raw)>20_000_000 or raw[:4] not in (b'\x00\x01\x00\x00',b'OTTO',b'ttcf'):
                raise RuntimeError('한글 PNG 글꼴 다운로드 검증 실패')
            font.write_bytes(raw)
            family=usable(font)
        if not family:
            raise RuntimeError('PNG 한글 글꼴 확인 실패 — 깨진 이미지 전송 금지')
        navy='#172B43'; blue='#2474B7'; teal='#13877C'; red='#B64846'; gray='#5A6A7A'; pale='#EDF3F8'
        fig=plt.figure(figsize=(10,13.8),dpi=155,facecolor='#FFFFFF')
        def label(x,y,t,sz=12,color=navy,weight='normal',**kw):
            return fig.text(x,y,t,fontsize=sz,color=color,fontweight=weight,va='center',**kw)
        def panel(x,y,w,h):
            fig.add_artist(FancyBboxPatch((x,y),w,h,transform=fig.transFigure,
                          boxstyle='round,pad=0.012,rounding_size=0.014',facecolor=pale,
                          edgecolor='none',zorder=0))
        try:
            with plt.rc_context({'font.family':[family,'DejaVu Sans'],'axes.unicode_minus':False,
                                 'axes.edgecolor':'#C7D1DB','font.size':11}):
                label(.055,.968,'AI 하드웨어 · 소프트웨어 상대강도',23,weight='bold')
                label(.055,.942,('정정 보고 · ' if correction else '')+s['date']+' 미국 정규장 마감 종가',11,gray)
                verdict=s['verdict'].replace('로테이션','순환매')
                label(.055,.911,verdict,15,weight='bold')
                for x,w,name,limit in ((.06,'3d','3거래일',THRESH_3D),(.54,'5d','5거래일',THRESH_5D)):
                    p=v['previous_spread'][w]; c=v['spread'][w]; d=c-p
                    color=teal if d>0 else red if d<0 else gray
                    arrow='↑' if d>0 else '↓' if d<0 else '→'
                    panel(x,.797,.40,.085)
                    label(x+.018,.868,name+' 반도체 초과수익',11,gray)
                    label(x+.018,.838,f'{c:+.1f}%p',27,weight='bold')
                    label(x+.018,.809,f'{p:+.1f} → {c:+.1f}  {arrow} {d:+.1f}%p',11,color,weight='bold')
                label(.055,.780,f"비교: {v['prev_date']} → {s['date']} · 판정 기준 3일 {THRESH_3D:g}%p / 5일 {THRESH_5D:g}%p · 확산 {s['confirm_count']}/3",10,gray)
                label(.055,.751,'01  실제 종가 추세 · 5거래일 시작일=100',15,weight='bold')
                dates=v['dates'][-6:]; xs=list(range(len(dates)))
                ax=fig.add_axes([.085,.589,.86,.14])
                for name,color,ticker in (('반도체',blue,'SOXX'),('소프트웨어',teal,'IGV')):
                    prices=v['prices'][name]; values=[float(prices[d])/float(prices[dates[0]])*100 for d in dates]
                    ax.plot(xs,values,marker='o',markersize=4,linewidth=2.7,color=color,label=f'{name}({ticker})')
                ax.axhline(100,color='#A9B7C5',linewidth=.8)
                ax.set_xticks(xs,[d[5:].replace('-','/') for d in dates])
                ax.set_ylabel('지수',fontsize=10)
                ax.grid(axis='y',alpha=.23);ax.spines[['top','right']].set_visible(False)
                ax.legend(loc='best',frameon=False,fontsize=10,ncol=2)
                label(.055,.558,'02  수익률 비교 · 동일 거래일 기준',15,weight='bold')
                labels=['반도체(SOXX)','소프트웨어(IGV)']+list(BASKETS)
                keys=['반도체','소프트웨어']+list(BASKETS)
                previous=[v['previous'][k]['5d'] if k in ('반도체','소프트웨어') else v['previous_groups'][k] for k in keys]
                current=[v['current'][k]['5d'] if k in ('반도체','소프트웨어') else v['groups'][k] for k in keys]
                ax2=fig.add_axes([.25,.375,.69,.157])
                ys=list(range(5));ax2.barh([y-.17 for y in ys],previous,height=.30,color='#BAC9D6',label='직전 5일')
                ax2.barh([y+.17 for y in ys],current,height=.30,color=[blue,teal,blue,blue,blue],label='최신 5일')
                lo=min(0,*previous,*current);hi=max(0,*previous,*current);span=max(hi-lo,2)
                ax2.set_xlim(lo-span*.20,hi+span*.24)
                for y,p,c in zip(ys,previous,current):
                    ax2.text(p+(span*.012 if p>=0 else -span*.012),y-.17,f'{p:+.1f}%',va='center',ha='left' if p>=0 else 'right',fontsize=9,color=gray)
                    ax2.text(c+(span*.012 if c>=0 else -span*.012),y+.17,f'{c:+.1f}%',va='center',ha='left' if c>=0 else 'right',fontsize=10,color=navy,fontweight='bold')
                ax2.set_yticks(ys,labels);ax2.invert_yaxis();ax2.axvline(0,color='#A9B7C5',linewidth=.8)
                ax2.grid(axis='x',alpha=.20);ax2.spines[['top','right','left']].set_visible(False)
                ax2.xaxis.set_major_formatter(mt.PercentFormatter(xmax=100,decimals=0))
                label(.25,.540,'회색: 직전 5일  |  색상: 최신 5일',9,gray)
                label(.055,.349,f"최신 3일: 반도체 {v['current']['반도체']['3d']:+.1f}%  ·  소프트웨어 {v['current']['소프트웨어']['3d']:+.1f}%",12,weight='bold')
                label(.055,.319,'03  공급망 확산 · 소프트웨어 대비 5일 초과수익',15,weight='bold')
                ax3=fig.add_axes([.25,.205,.69,.093])
                vals=[s['baskets'][g]['vs_software_5d'] for g in BASKETS]
                ax3.barh(range(3),vals,color=[teal if q>=THRESH_5D else (red if q<0 else '#7A99B6') for q in vals],height=.48)
                lo=min(0,*vals);hi=max(THRESH_5D,*vals);span=max(hi-lo,2)
                ax3.set_xlim(lo-span*.22,hi+span*.25)
                ax3.axvline(0,color='#A9B7C5',linewidth=.8)
                ax3.axvline(THRESH_5D,color=teal,linewidth=1.3,linestyle='--')
                for y,q in enumerate(vals):
                    ax3.text(q+(span*.015 if q>=0 else -span*.015),y,f'{q:+.1f}%p',ha='left' if q>=0 else 'right',va='center',fontsize=10,fontweight='bold',color=navy)
                ax3.set_yticks(range(3),[f"{g} ({len(BASKETS[g])}개)" for g in BASKETS])
                ax3.invert_yaxis();ax3.grid(axis='x',alpha=.18);ax3.spines[['top','right','left']].set_visible(False)
                ax3.xaxis.set_major_formatter(mt.FuncFormatter(lambda val,_:f'{val:g}%p'))
                label(.055,.182,'04  쉽게 해석 · 다음 확인 조건',14,weight='bold')
                # Hangul is wide; limit visual rows and reserve footer space.
                import textwrap
                y=.162
                for note in notes:
                    for line in textwrap.wrap(note,width=76,break_long_words=False,break_on_hyphens=False):
                        label(.055,y,line,9.3,navy)
                        y-=.014
                if y<.035:
                    raise RuntimeError('PNG 해석 영역 레이아웃 초과')
                maxgap=max(x['max_gap_bp'] for x in s['source_checks'].values())
                rounding=' · 반올림 경계 있음(설명문 참조)' if s.get('rounding_uncertainty') else ''
                label(.055,.026,f"자료: StockAnalysis / Yahoo · 9개 종목·7개 공식 거래일 · 최대 차이 {maxgap:.2f}bp (허용 {MAX_SOURCE_GAP_BP:g}bp){rounding}",8,gray)
                label(.055,.011,'종가 수익률(배당 제외) · 대표 종목 동일가중 평균 · 실제 자금흐름과 다름 · 미보간',8,gray)
                out=io.BytesIO()
                with warnings.catch_warnings():
                    warnings.filterwarnings('error',message='Glyph .* missing from font')
                    fig.savefig(out,format='png',dpi=155,facecolor='white')
                blob=out.getvalue()
        finally:
            plt.close(fig)
        validate_png(blob)
        # Decode the image fully as an additional local integrity check.
        with Image.open(io.BytesIO(blob)) as im:
            im.verify()
        print(f'ai_rotation_real_data_png_verified=true date={s["date"]} bytes={len(blob)} sha256={hashlib.sha256(blob).hexdigest()}',flush=True)
        return blob

def validate_png(blob):
    if not isinstance(blob,bytes) or len(blob)<1000 or len(blob)>9_500_000 or blob[:8]!=b'\x89PNG\r\n\x1a\n' or blob[12:16]!=b'IHDR':
        raise RuntimeError('PNG 형식 또는 크기 검증 실패')
    width,height=struct.unpack('>II',blob[16:24])
    if min(width,height)<800 or width+height>10000 or max(width,height)/min(width,height)>20:
        raise RuntimeError('PNG 해상도/Telegram 사진 제한 오류')
    return width,height

def photo_request(chat_id, caption, photo):
    validate_png(photo)
    if caption_chars(caption)>1024:
        raise RuntimeError('Telegram 사진 설명문 길이 초과')
    boundary='airotation-'+uuid.uuid4().hex
    chunks=[]
    for k,value in (('chat_id',str(chat_id)),('caption',caption),('parse_mode','HTML')):
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n'.encode(),
                       value.encode('utf-8'),b'\r\n'])
    chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="ai_rotation.png"\r\nContent-Type: image/png\r\n\r\n'.encode(),
                   photo,b'\r\n',f'--{boundary}--\r\n'.encode()])
    return urllib.request.Request(f'https://api.telegram.org/bot{TOKEN}/sendPhoto',
        data=b''.join(chunks),headers={'Content-Type':f'multipart/form-data; boundary={boundary}'},method='POST')

def main():
    old = load_state()
    if in_actions():
        _, latest_state = remote_baseline()
        if latest_state != old:
            old = latest_state
            save_state(old)
    if old.get('pending_delivery'):
        raise RuntimeError('AI 상대강도 전송 미확인 기록 존재 — 기존 전송 기록 대조 전 재발송 금지')
    try:
        s = snapshot()
    except DataNotReady as exc:
        # 서로 다른 제공처가 같은 거래일 종가를 게시하는 시점은 수분~수시간
        # 어긋날 수 있다. 이는 데이터 오류가 아니라 정상적인 게시 시차다.
        # 기존 상태·전송 기준선은 그대로 두고 다음 실행에서 다시 확인한다.
        print(json.dumps({
            'data_valid': False, 'sent': False, 'retry_later': True,
            'waiting': str(exc),
            'rule': '제공처 게시 시차 → 판정·송출·상태 갱신 보류, 워크플로는 정상 지속'
        }, ensure_ascii=False))
        return
    except Exception as exc:
        print(json.dumps({
            'data_valid': False, 'sent': False,
            'failure': f'{type(exc).__name__}: {exc}',
            'rule': '실제 데이터 검증 실패 → 판정·송출·상태 갱신 차단'
        }, ensure_ascii=False))
        raise
    if ((old.get('date') and old['date'] > s['date'])
            or (old.get('last_sent_date') and old['last_sent_date'] > s['date'])):
        raise RuntimeError('AI 상대강도 기준일 역행 — 정정 송출·상태 갱신 차단')
    old_version = old.get('methodology_version')
    method_change = bool(old and old_version != METHODOLOGY_VERSION)
    changed = (old.get('active') not in (None, s['active']) or old.get('verdict') not in (None, s['verdict']))
    relevant_changed = visible_changed(old, s) if old else False
    # A validation-only code revision is NOT a numerical correction.
    # Re-sending unchanged metrics as "corrected" creates false alarms.
    method_correction = bool(method_change and old.get('date') == s['date'] and relevant_changed)
    signature = displayed_signature(s)
    previously_sent_same_date = bool(old.get('last_sent_date') == s['date'] and old.get('last_sent_message_id'))
    old_signature = old.get('last_sent_signature')
    if old_signature is None and previously_sent_same_date:
        try:
            old_signature = displayed_signature(old)
        except (KeyError, TypeError, ValueError):
            old_signature = None
    content_correction = bool(previously_sent_same_date and old_signature and old_signature != signature)
    # A same-date already delivered identical signature is not a correction.
    correction = content_correction or (method_correction and previously_sent_same_date
                                        and old_signature != signature)
    should_send = FORCE_NOTIFY or correction or (bool(old) and changed)

    # Rendering is a pre-send gate; the same data drives the caption and PNG.
    # Validate this format on a real snapshot once even on a no-notify run.
    # Do not send a format-only replay or mutate existing delivery receipts.
    png=None
    if should_send or old.get('png_report_version')!=PNG_REPORT_VERSION:
        visual=chart_data(s,old,correction)
        caption=report_caption(s,visual,correction,old)
        png=render_png(s,visual,correction)
        s['png_report_version']=PNG_REPORT_VERSION
    else:
        s['png_report_version']=old['png_report_version']
    if should_send:
        pending = dict(old) if old else dict(s)
        pending['pending_delivery'] = {
            'date': s['date'], 'signature': signature, 'verdict': s['verdict'],
            'created_at_utc': datetime.now(timezone.utc).isoformat(),
            'format':'png_photo', 'png_sha256':hashlib.sha256(png).hexdigest(),
        }
        pending['updated_at_utc'] = pending['pending_delivery']['created_at_utc']
        def before_send():
            persist_exact_state(old, pending)
            print('ai_rotation_delivery_intent_persisted=true', flush=True)
        mid = send(caption, before_send=before_send, photo=png)
        s['last_sent_message_id'] = mid
        s['last_sent_date'] = s['date']
        s['last_sent_verdict'] = s['verdict']
        s['last_sent_signature'] = signature
        s['last_sent_format']='png_photo'
        s['last_sent_png_sha256']=hashlib.sha256(png).hexdigest()
        s['last_sent_photo_verified']=True
        s['updated_at_utc'] = datetime.now(timezone.utc).isoformat()
        # Save a confirmed local receipt even if the remote write races.
        save_state(s)
        persist_exact_state(pending, s)
        print('ai_rotation_confirmed_state_persisted=true', flush=True)
    else:
        s['last_sent_message_id'] = old.get('last_sent_message_id')
        s['last_sent_date'] = old.get('last_sent_date')
        s['last_sent_verdict'] = old.get('last_sent_verdict')
        s['last_sent_signature'] = old_signature
        for key in ('last_sent_format','last_sent_png_sha256','last_sent_photo_verified'):
            if key in old:
                s[key]=old[key]
    save_state(s)
    print(json.dumps({
        'data_valid': True, 'date': s['date'], 'methodology': METHODOLOGY_VERSION,
        'window': s['window'], 'source_checks': s['source_checks'],
        'relative_3d': s['relative_3d'], 'relative_5d': s['relative_5d'],
        'verdict': s['verdict'], 'method_change': method_change,
        'visible_changed': relevant_changed,
        'correction': correction, 'content_revision_correction': content_correction,
        'validation_only_upgrade': bool(method_change and not correction), 'sent': bool(should_send),
        'message_id': s.get('last_sent_message_id') if should_send else None,
        'png_validated_this_run': png is not None,
        'png_report_version':s.get('png_report_version'),
        'photo_sent':bool(should_send),
    }, ensure_ascii=False))

def self_test():
    sample = ('Historical Data Daily Date Open High Low Close Adj. Close Change Volume '
              'Oct 9, 2026 1.00 1.10 0.95 1.02 1.02 +2.0% 123,456 '
              'Oct 8, 2026 1.03 1.09 0.97 1.00 1.00 -1.0% 123,456 ')
    assert len(ROW_PATTERN.findall(sample)) == 2
    assert abs(parse_independent_history(
        'Historical Data ' + ' '.join(
            f'Oct {i}, 2026 1.00 1.10 0.95 1.02 1.02 +2.0% 123,456'
            for i in range(1, 8))
        + ' Data Source: S&P'
    )['2026-10-07'] - 1.02) < 1e-9
    dates = ['2026-10-01','2026-10-02','2026-10-05','2026-10-06',
             '2026-10-07','2026-10-08','2026-10-09']
    independent = {symbol: {d: 100 + i for i, d in enumerate(dates)} for symbol in SYMBOLS.values()}
    yahoo = {symbol: dict(rows) for symbol, rows in independent.items()}
    yahoo['SOXX']['2026-10-09'] = 106.03
    check = compare_two_sources('반도체', 'SOXX', independent['SOXX'], yahoo['SOXX'], dates)
    assert check['max_gap_bp'] > 2 and check['max_gap_bp'] < MAX_SOURCE_GAP_BP
    now = datetime(2026,10,9,18,30,tzinfo=NY)
    out = build_snapshot(independent, yahoo, now)
    assert out['window']['3d'] == '2026-10-06'
    assert out['window']['5d'] == '2026-10-02'
    assert out['date'] == '2026-10-09'
    # A sub-12bp price discrepancy can flip the displayed 3-day return.
    yahoo['SOXX']['2026-10-09'] = 106.07
    try:
        build_snapshot(independent,yahoo,now)
        raise AssertionError('one-decimal return mismatch must block')
    except RuntimeError as e:
        assert '표시 수익률' in str(e) or '초과수익' in str(e)
    yahoo['SOXX']['2026-10-09'] = 108
    try:
        build_snapshot(independent,yahoo,now)
        raise AssertionError('source disagreement must block')
    except RuntimeError as e:
        assert '불일치' in str(e)
    # Close prices 806.80 and 806.43 both pass <12bp on SNDK;
    # their five-session returns round to adjacent tenths without crossing
    # any existing AI-rotation regime threshold. Flag, do not misclassify.
    precision_dates=['2026-10-29','2026-10-30','2026-11-02',
                     '2026-11-03','2026-11-04','2026-11-05','2026-11-06']
    primary={sym:{d:100.0 for d in precision_dates} for sym in SYMBOLS.values()}
    alternate={sym:dict(values) for sym,values in primary.items()}
    for anchor in (precision_dates[-6], precision_dates[-4]):
        primary['SNDK'][anchor]=1330.05
        alternate['SNDK'][anchor]=1330.05
    primary['SNDK'][precision_dates[-1]]=806.80
    alternate['SNDK'][precision_dates[-1]]=806.43
    compare=build_snapshot(primary,alternate,datetime(2026,11,6,18,30,tzinfo=NY))
    assert compare['rounding_uncertainty']
    assert '-39.3% / -39.4%' in ';'.join(compare['rounding_uncertainty'])
    assert '반올림 경계' in message(compare)
    alternate['SNDK'][precision_dates[-1]]=805.5
    try:
        build_snapshot(primary,alternate,datetime(2026,11,6,18,30,tzinfo=NY))
        raise AssertionError('material SNDK price mismatch must still fail')
    except RuntimeError as exc:
        assert '불일치' in str(exc)
    yahoo['SOXX']['2026-10-09'] = 106
    try:
        build_snapshot(independent,yahoo,datetime(2026,10,9,11,30,tzinfo=NY))
        raise AssertionError('intraday close must block')
    except RuntimeError as e:
        assert '장중값' in str(e)
    bad_html = ('Market open Historical Data ' + ' '.join(
        f'Oct {i}, 2026 1.00 1.10 0.95 1.02 1.02 +2.0% 123,456'
        for i in range(1, 8)))
    assert 'market open' in bad_html.lower()
    lagged = {symbol: dict(rows) for symbol, rows in independent.items()}
    for symbol in lagged:
        lagged[symbol].pop('2026-10-09', None)
    try:
        build_snapshot(lagged, yahoo, now)
        raise AssertionError('provider publication lag must defer safely')
    except DataNotReady as e:
        assert '게시 시차' in str(e)
    original = displayed_signature(out)
    updated = dict(out)
    updated['relative_5d'] = out['relative_5d'] + 0.2
    assert displayed_signature(updated) != original, 'visible price revision must change signature'
    updated['relative_5d'] = out['relative_5d'] + 0.000001
    assert displayed_signature(updated) == original, 'sub-decimal price noise must not trigger correction'
    # Preserve the previous completed close during an open U.S. trading day.
    live_history = ('SOXX · Nov 5, 2026, 10:15 AM EST - Market open '
                    'Historical Data ' + ' '.join(
                        f"{label} 1.00 1.10 0.95 1.02 1.02 +2.0% 123,456"
                        for label in ('Nov 5, 2026','Nov 4, 2026','Nov 3, 2026',
                                      'Nov 2, 2026','Oct 30, 2026',
                                      'Oct 29, 2026','Oct 28, 2026',
                                      'Oct 27, 2026')
                    ) + ' Data Source: S&P')
    saved_fetch = globals()['fetch']
    try:
        globals()['fetch'] = lambda url,timeout=25: live_history
        closed_bars, _ = independent_series(
            'SOXX', now=datetime(2026,11,5,10,20,tzinfo=NY))
        assert '2026-11-05' not in closed_bars
        assert max(closed_bars) == '2026-11-04'
        assert len(closed_bars) == 7
    finally:
        globals()['fetch'] = saved_fetch
    # Official SOXX 3:1 split effective 2026-11-05: two vendors can differ
    # 3x on pre-split history. Normalize price basis, NOT the alert threshold.
    split_dates = ['2026-10-28','2026-10-29','2026-10-30',
                   '2026-11-02','2026-11-03','2026-11-04','2026-11-05']
    adjusted_pre = [170.0,171.0,157.0,151.0,155.0,150.0]
    split_adjusted = {d: adjusted_pre[i] for i,d in enumerate(split_dates[:-1])}
    split_adjusted[split_dates[-1]] = 145.0
    split_a = {symbol: {d: 100.0 for d in split_dates} for symbol in SYMBOLS.values()}
    split_b = {symbol: dict(leg) for symbol,leg in split_a.items()}
    split_a['SOXX'] = dict(split_adjusted)
    split_b['SOXX'] = {d: (v*3 if d < SOXX_SPLIT_EX_DATE else v)
                       for d,v in split_adjusted.items()}
    split_now = datetime(2026,11,5,18,30,tzinfo=NY)
    valid_split = build_snapshot(split_a,split_b,split_now)
    assert valid_split['corporate_action_basis']['adjusted_bars'] >= 6
    assert abs(valid_split['returns']['반도체']['1d'] - (145/150-1)*100) < 1e-8
    assert valid_split['source_checks']['반도체']['max_gap_bp'] < MAX_SOURCE_GAP_BP
    raw_a = {name: dict(leg) for name,leg in split_a.items()}
    raw_a['SOXX'] = dict(split_b['SOXX'])
    valid_both_raw = build_snapshot(raw_a,split_b,split_now)
    assert abs(valid_both_raw['returns']['반도체']['1d'] - (145/150-1)*100) < 1e-8
    wrong_b = {name: dict(leg) for name,leg in split_b.items()}
    wrong_b['SOXX'] = {d: (v*2 if d < SOXX_SPLIT_EX_DATE else v)
                       for d,v in split_adjusted.items()}
    try:
        build_snapshot(split_a,wrong_b,split_now)
        raise AssertionError('SOXX wrong 2x vendor prices must fail closed')
    except RuntimeError as e:
        assert '불일치' in str(e)
    wrong_igv = {name: dict(leg) for name,leg in split_b.items()}
    wrong_igv['IGV'][split_dates[-1]] = 300.0
    try:
        build_snapshot(split_a,wrong_igv,split_now)
        raise AssertionError('unrelated ETF 3x discrepancy must still fail closed')
    except RuntimeError as e:
        assert '불일치' in str(e)
    split_audit_left={name:dict(x) for name,x in split_a.items()}
    split_audit_right={name:dict(x) for name,x in split_a.items()}
    split_audit_left['SOXX'][SOXX_SPLIT_EX_DATE]=130.94
    split_audit_right['SOXX'][SOXX_SPLIT_EX_DATE]=131.90
    aa,bb,proof=_soxx_split_exdate_consensus(
        split_audit_left,split_audit_right,{'Schwab dated close':131.90})
    assert aa['SOXX'][SOXX_SPLIT_EX_DATE]==bb['SOXX'][SOXX_SPLIT_EX_DATE]
    assert proof['accepted']==131.90 and proof['outlier']==130.94
    for bad in ({},{'Schwab dated close':130.94,'Nasdaq':131.90}):
        try:
            _soxx_split_exdate_consensus(split_audit_left,split_audit_right,bad)
            raise AssertionError('unconfirmed SOXX close must remain blocked')
        except RuntimeError as exc:
            assert 'SOXX' in str(exc)
    original_fetch=globals()['fetch']
    try:
        def test_fetch(url,timeout=25):
            if 'nasdaq.com' in url:
                return json.dumps({'data':{'tradesTable':{'rows':[
                    {'date':'11/05/2026','close':'$131.90'}]}}})
            return '<div>Last Price $131.90 As of close 11/05/2026</div>'
        globals()['fetch']=test_fetch
        checks=_soxx_split_day_close_references()
        assert len(checks)==2 and all(v==131.90 for v in checks.values())
    finally:
        globals()['fetch']=original_fetch
    # Yahoo query2 may publish the completed close before query1 1mo does.
    last_dates = ['2026-10-27','2026-10-28','2026-10-29','2026-10-30',
                  '2026-11-02','2026-11-03','2026-11-04','2026-11-05']
    def chart_payload(end):
        times=[int(datetime.strptime(d,'%Y-%m-%d')
                   .replace(tzinfo=NY).timestamp()) for d in last_dates[:end]]
        values=[100.0+i for i in range(end)]
        return json.dumps({'chart':{'result':[{
            'timestamp':times,
            'indicators':{'quote':[{'close':values}]},
        }]}})
    original=globals()['fetch']
    try:
        globals()['fetch']=lambda url,timeout=25: (
            chart_payload(8) if 'query2.finance.yahoo.com' in url
            else chart_payload(7))
        fresh=yahoo_series('SOXX',now=datetime(2026,11,5,18,30,tzinfo=NY))
        assert max(fresh)=='2026-11-05' and fresh['2026-11-05']==107.0
        early=yahoo_series('SOXX',now=datetime(2026,11,5,13,30,tzinfo=NY))
        assert max(early)=='2026-11-04'
    finally:
        globals()['fetch']=original
    # Reproduce the actual Nov 30 incident: all nine series contain the
    # same latest close but omit five intervening sessions. Must reject.
    missing_dates=['2026-11-12','2026-11-13','2026-11-16','2026-11-17',
                   '2026-11-18','2026-11-19','2026-11-30']
    nov_now=datetime(2026,12,1,0,30,tzinfo=NY)
    incomplete={sym:{d:100.0 for d in missing_dates} for sym in SYMBOLS.values()}
    try:
        build_snapshot(incomplete,incomplete,nov_now)
        raise AssertionError('common missing sessions must not pass')
    except RuntimeError as exc:
        assert '필수 거래일 종가 누락' in str(exc)
    exact=['2026-11-19','2026-11-20','2026-11-23','2026-11-24',
           '2026-11-25','2026-11-27','2026-11-30']
    assert expected_sessions(nov_now)==exact
    valid={sym:{d:100.0 for d in exact} for sym in SYMBOLS.values()}
    valid['SOXX'].update({'2026-11-20':123.40,'2026-11-24':128.62,'2026-11-30':137.91})
    valid['IGV'].update({'2026-11-20':91.66,'2026-11-24':95.35,'2026-11-30':98.75})
    rebuilt=build_snapshot(valid,valid,nov_now)
    assert rebuilt['window']['3d']=='2026-11-24' and rebuilt['window']['5d']=='2026-11-20'
    assert f"{rebuilt['relative_3d']:.1f}"=='3.7' and f"{rebuilt['relative_5d']:.1f}"=='4.0'
    assert expected_sessions(datetime(2026,11,26,18,0,tzinfo=NY))[-1]=='2026-11-25'
    assert expected_sessions(datetime(2026,11,27,13,44,tzinfo=NY))[-1]=='2026-11-25'
    assert expected_sessions(datetime(2026,11,27,13,45,tzinfo=NY))[-1]=='2026-11-27'
    partial={sym:dict(rows) for sym,rows in valid.items()}
    partial['MU'].pop('2026-11-24')
    try:
        build_snapshot(valid,partial,nov_now)
        raise AssertionError('single-symbol intermediate missing session must block')
    except RuntimeError as exc:
        assert '필수 거래일 종가 누락' in str(exc)
    # Delivery identity and pending-before-POST regression; no live Telegram.
    from unittest.mock import Mock, patch
    with patch.dict(globals(), {'TOKEN':'test-token','CHAT_ID':'1234','EXPECTED_BOT':'test_bot'}):
        before=Mock()
        with patch.dict(globals(), {'telegram_json':Mock(side_effect=[
                {'ok':True,'result':{'username':'test_bot'}},
                {'ok':True,'result':{'id':1234}},
                {'ok':True,'result':{'message_id':99,'chat':{'id':1234}}}])}):
            assert send('test',before_send=before,audit=False)==99
            before.assert_called_once()
        before=Mock()
        with patch.dict(globals(), {'telegram_json':Mock(side_effect=[
                {'ok':True,'result':{'username':'test_bot'}},
                {'ok':True,'result':{'id':1234}},
                {'ok':True,'result':{'message_id':99,'chat':{'id':9999}}}])}):
            try:
                send('test',before_send=before,audit=False)
                raise AssertionError('wrong destination must not confirm delivery')
            except RuntimeError as exc:
                assert '미확인' in str(exc)
            before.assert_called_once()
    # Numeric/chart/text parity from exact-session fixture (no network).
    v=chart_data(rebuilt)
    assert v['dates']==exact and v['spread']['5d']==rebuilt['relative_5d']
    assert v['prev_date']=='2026-11-27'
    assert caption_chars(report_caption(rebuilt,v))<=1024
    assert '5거래일' in report_caption(rebuilt,v) or '5일' in report_caption(rebuilt,v)
    bad=dict(rebuilt,window=dict(rebuilt['window'],**{'5d':'2026-11-13'}))
    try:
        chart_data(bad)
        raise AssertionError('chart window mismatch must block')
    except RuntimeError as exc:
        assert '비교기간' in str(exc)
    # Multipart structure and response verification tested with mock bytes;
    # a real PNG decode is separately required in render_png before any send.
    fake=b'\x89PNG\r\n\x1a\n'+b'\x00\x00\x00\rIHDR'+struct.pack('>II',1000,1400)+b'\0'*1000
    with patch.dict(globals(), {'TOKEN':'test-token','CHAT_ID':'1234','EXPECTED_BOT':'test_bot'}):
        from urllib.parse import urlparse
        req=photo_request(1234,'검증',fake)
        assert urlparse(req.full_url).path.endswith('/sendPhoto')
        assert b'name="photo"; filename="ai_rotation.png"' in req.data and fake in req.data
        for accepted in (True,False):
            before=Mock()
            response={'ok':True,'result':{'message_id':99,'chat':{'id':1234}}}
            if accepted:
                response['result']['photo']=[{'file_id':'test','width':1000,'height':1400}]
            with patch.dict(globals(), {'telegram_json':Mock(side_effect=[
                {'ok':True,'result':{'username':'test_bot'}},
                {'ok':True,'result':{'id':1234}},response])}):
                if accepted:
                    assert send('test',before_send=before,photo=fake,audit=False)==99
                else:
                    try:
                        send('test',before_send=before,photo=fake,audit=False)
                        raise AssertionError('missing photo receipt must block')
                    except RuntimeError as exc:
                        assert '사진' in str(exc)
                before.assert_called_once()
    print('ai_rotation_regression_tests=true checks=price_gap,display_rounding,spread,baskets,close_alignment,intraday_guard,revision_signature,exact_sessions,holiday,early_close,missing_sessions,delivery_identity,chart_parity,caption_limit,photo_receipt')

if __name__ == '__main__':
    if '--self-test' in sys.argv:
        self_test()
    else:
        main()
