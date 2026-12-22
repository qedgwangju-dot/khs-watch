"""Delivery/checkpoint adapter for the existing HBM workflow; no new bot or schedule.

A durable in-flight journal is written BEFORE each Telegram call. An ambiguous
network failure is quarantined, never blindly retried. Source states are promoted
only after every chunk is acknowledged. Each route checkpoints independently.
"""
from __future__ import annotations
import argparse
import base64
import copy
import hashlib
import html
from html.parser import HTMLParser
import json
import os
import pathlib
import re
import subprocess
from time import sleep
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import currency_krw_guard

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / 'out'
ROUTES = {
    'samsung': ('data/samsung_hbm_watch_state.json', 'out/samsung_hbm_alert.html', ''),
    'rubin': ('data/rubin_hbm_watch_state.json', 'out/rubin_hbm_alert.md', 'out/rubin_hbm_pending_state.json'),
    'skhynix': ('data/skhynix_us_memory_watch_state.json', 'out/skhynix_us_memory_alert.html', ''),
    'solidigm': ('data/solidigm_ipo_watch_state.json', 'out/solidigm_ipo_alert.html', ''),
    'tsmc_foundry': ('data/tsmc_leading_node_watch_state.json', 'out/tsmc_leading_node_alert.html', ''),
    'tsmc_package': ('data/tsmc_advanced_packaging_watch_state.json', 'out/tsmc_advanced_packaging_alert.html', ''),
    'tsmc_cross': ('data/tsmc_hbm_cross_watch_state.json', 'out/tsmc_hbm_cross_alert.html', ''),
    'inference_structure': ('data/ai_inference_structure_watch_state.json', 'out/ai_inference_structure_alert.html', 'out/ai_inference_structure_pending_state.json'),
    'server_bottleneck': ('data/ai_server_physical_bottleneck_watch_state.json', 'out/ai_server_physical_bottleneck_alert.html', 'out/ai_server_physical_bottleneck_pending_state.json'),
}
EXPECTED = 'khs88798879887988798879_bot'
PRODUCTION_STATE_PATHS = frozenset(path for path, _, _ in ROUTES.values())


def now():
    return datetime.now(ZoneInfo('Asia/Seoul')).isoformat(timespec='seconds')


def read(path, default=None):
    p = pathlib.Path(path)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else copy.deepcopy(default or {})


def write(path, value):
    p = pathlib.Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(p)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def guard(value):
    body = json.dumps(value, ensure_ascii=False)
    for name in ('KCS_DATA_GO_SERVICE_KEY', 'TELEGRAM_BOT_TOKEN', 'GITHUB_TOKEN'):
        key = os.getenv(name, '').strip()
        variants = {key, urllib.parse.unquote(key), urllib.parse.quote(key, safe='')}
        if any(k and k in body for k in variants):
            raise RuntimeError('credential detected; checkpoint blocked')


class Repository:
    def __init__(self):
        self.repo = os.environ['GITHUB_REPOSITORY']
        self.token = os.environ['GITHUB_TOKEN']

    def request(self, method, path, payload=None):
        req = urllib.request.Request(
            'https://api.github.com/repos/' + self.repo + '/' + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={'Authorization': 'Bearer ' + self.token, 'Accept': 'application/vnd.github+json',
                     'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'hbm-delivery-checkpoint'}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=35) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raise RuntimeError('repository checkpoint HTTP ' + str(e.code)) from None
        except Exception:
            raise RuntimeError('repository checkpoint unavailable') from None

    def current(self, path):
        obj = self.request('GET', 'contents/' + path + '?ref=main')
        return obj['sha'], json.loads(base64.b64decode(obj['content']))

    def checkpoint(self, path, expected, desired):
        guard(desired)
        for _ in range(3):
            sha, remote = self.current(path)
            if digest(remote) == digest(desired):
                write(ROOT / path, desired)
                return
            if digest(remote) != digest(expected):
                raise RuntimeError('state changed concurrently; refusing stale overwrite: ' + path)
            encoded = base64.b64encode((json.dumps(desired, ensure_ascii=False, indent=2) + '\n').encode()).decode()
            try:
                result = self.request('PUT', 'contents/' + path, {
                    'message': 'Checkpoint HBM delivery state [skip ci]', 'content': encoded,
                    'sha': sha, 'branch': 'main'})
            except RuntimeError:
                # A PUT response can be lost after the server committed it.
                # Re-read and accept only an exact match; never force-overwrite.
                continue
            write(ROOT / path, desired)
            print('hbm_checkpoint_ok path=' + path + ' commit=' + result['commit']['sha'])
            return
        raise RuntimeError('state checkpoint failed after bounded retries: ' + path)


def api(method, payload=None):
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    if not token:
        raise RuntimeError('HBM Telegram token missing')
    if method == 'sendPhoto':
        values = dict(payload or {})
        photo = values.pop('photo', None)
        if not isinstance(photo, bytes) or not photo.startswith(b'\x89PNG\r\n\x1a\n') or len(photo) > 9_500_000:
            raise ValueError('invalid lead-time image bytes')
        boundary = 'leadtime-' + uuid.uuid4().hex
        blocks = []
        for key, value in values.items():
            if key not in ('chat_id', 'caption', 'parse_mode'):
                raise ValueError('unexpected lead-time photo field')
            blocks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'.encode(),
                           str(value).encode('utf-8'), b'\r\n'])
        blocks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="leadtime.png"\r\nContent-Type: image/png\r\n\r\n'.encode(), photo,
                       f'\r\n--{boundary}--\r\n'.encode()])
        req = urllib.request.Request('https://api.telegram.org/bot' + token + '/' + method,
                                     data=b''.join(blocks),
                                     headers={'Content-Type': 'multipart/form-data; boundary=' + boundary})
    else:
        data = urllib.parse.urlencode(payload).encode() if payload else None
        req = urllib.request.Request('https://api.telegram.org/bot' + token + '/' + method, data=data)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            result = json.load(r)
    except urllib.error.HTTPError as exc:
        raise RuntimeError('Telegram HTTP ' + str(exc.code)) from None
    except Exception:
        raise RuntimeError('Telegram response uncertain; automatic retry blocked') from None
    if not result.get('ok'):
        raise RuntimeError('Telegram rejected request')
    return result['result']


def read_only_telegram(method, payload=None):
    """Retry only idempotent Telegram lookups, never sendMessage."""
    if method not in ('getMe', 'getChat'):
        raise ValueError('only read-only Telegram methods may be retried')
    for attempt in range(3):
        try:
            return api(method, payload)
        except RuntimeError as exc:
            reason = str(exc)
            transient = (reason.startswith('Telegram response uncertain')
                         or reason in ('Telegram HTTP 429', 'Telegram HTTP 500',
                                       'Telegram HTTP 502', 'Telegram HTTP 503',
                                       'Telegram HTTP 504'))
            if not transient or attempt == 2:
                raise
            sleep(attempt + 1)


def recipient_matches(configured, chat):
    """Compare the returned Telegram chat without logging private identifiers."""
    destination = str(configured or '').strip()
    if not destination or not isinstance(chat, dict):
        return False
    if destination.startswith('@'):
        return destination[1:].casefold() == str(chat.get('username') or '').casefold()
    return bool(re.fullmatch(r'-?\d+', destination)) and str(chat.get('id', '')) == destination


def verify_rubin_recipient():
    """Read-only check scoped to Rubin/lead-time; no extra Telegram message."""
    destination = os.environ.get('TELEGRAM_CHAT_ID', '').strip()
    if not destination:
        raise RuntimeError('Rubin Telegram destination missing')
    chat = read_only_telegram('getChat', {'chat_id': destination})
    if not recipient_matches(destination, chat):
        raise RuntimeError('Rubin Telegram recipient mismatch; delivery blocked')
    print('telegram_rubin_recipient_match=true')


def route_check():
    identity = read_only_telegram('getMe')
    if identity.get('username', '').lower() != EXPECTED.lower():
        raise RuntimeError('unexpected Telegram bot; delivery blocked')
    destination = os.environ.get('TELEGRAM_CHAT_ID', '').strip()
    if not destination:
        raise RuntimeError('HBM Telegram chat missing')
    chat = read_only_telegram('getChat', {'chat_id': destination})
    if not recipient_matches(destination, chat):
        raise RuntimeError('HBM Telegram recipient mismatch; delivery blocked')
    print('telegram_route_valid=true bot=@' + EXPECTED + ' recipient_match=true')


class HTMLBalance(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.stack = []
    def handle_starttag(self, tag, attrs):
        self.stack.append((tag, self.get_starttag_text()))
    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1][0] != tag:
            raise ValueError('unbalanced Telegram HTML')
        self.stack.pop()


MESSAGE_BREAK = "<<<TELEGRAM_MESSAGE_BREAK>>>"

def chunks(text, limit=3600):
    """Keep Telegram HTML balanced and honor explicit independent-alert boundaries."""
    if not text.strip():
        return []
    result = []
    for segment in text.split(MESSAGE_BREAK):
        if not segment.strip():
            continue
        parser, current = HTMLBalance(), ''
        for line in segment.strip().splitlines():
            if len(line.encode('utf-16-le')) // 2 > limit - 180:
                raise ValueError('single alert line exceeds safe Telegram length; not truncated')
            closing = ''.join('</' + tag + '>' for tag, _ in reversed(parser.stack))
            candidate = current + ('\n' if current else '') + line
            if len((candidate + closing).encode('utf-16-le')) // 2 > limit:
                result.append(current + closing)
                current = ''.join(raw for _, raw in parser.stack) + line
            else:
                current = candidate
            parser.feed(line)
        parser.close()
        if parser.stack:
            raise ValueError('unclosed Telegram HTML')
        if current.strip():
            result.append(current)
    for part in result:
        if len(part.encode('utf-16-le')) // 2 > 4096:
            raise ValueError('Telegram chunk too large')
    return result



def validate_rubin_hybrid_notification(text: str) -> None:
    """Final fail-closed Telegram gate for the user's HBM hybrid-bond alerts.

    The source-to-state pipeline can be correct even when a downstream
    formatter accidentally inserts an unrelated price model, breaks a URL,
    or emits a fake "unknown" headline. Never advance the durable state
    or send the offending notification in any of those cases.
    """
    title = "<b>🚨 HBM 하이브리드 본딩"
    segments = [
        part.strip() for part in text.split(MESSAGE_BREAK)
        if "🚨 HBM 하이브리드 본딩 · 삼성전자 vs SK하이닉스" in part
        or "■ 하이브리드 본딩 고객 샘플 검증" in part
    ]
    if not segments:
        return
    for part in segments:
        if not part.startswith(title):
            raise ValueError("hybrid alert malformed title or mixed section")
        if any(bad in part for bad in (
            "[이번 변화]", "신규 변화 확인 불가",
            "[핵심 숫자]", "[HBM 수요·가격 레버리지]",
            "디스펙 상쇄선", "<b>2026</b>",
            "&#xC774;", "&#xc774;",
            "technology_showcase",
        )):
            raise ValueError("hybrid alert contains stale wrapper or malformed Unicode")
        # A legitimate official upgrade replaces "기술 가능성 확인" with a
        # higher stage. Do not accidentally block the very milestone this
        # monitor was built to deliver.
        if ("• 공식 추적 단계:" not in part
                or "• 원보도:" not in part
                or "독립 검증 2곳 아님" not in part):
            raise ValueError("hybrid alert lacks required official/report distinctions")
        if re.search(r"<b>20\\d{2}</b>|&(?:amp;)?\\#(?:x[0-9a-f]{4,6}|[0-9]{4,7});", part, re.I):
            raise ValueError("hybrid alert contains split year or literal Unicode escape")
        if any(tag not in ("a", "b") for tag in
               re.findall(r"</?([a-z][a-z0-9-]*)\\b", part, re.I)):
            raise ValueError("hybrid alert has unsupported Telegram HTML markup")
        # Normalize the visible text, not attributes inside links.
        without_anchors = re.sub(r'<a\s+href="[^"]+">.*?</a>', "", part, flags=re.S)
        visible = html.unescape(re.sub(r"<[^>]+>", "", without_anchors))
        if re.search(r"https?://\S+", visible):
            raise ValueError("raw long URL leaking into hybrid alert visible text")
        links = re.findall(r'<a\s+href="([^"]+)">원문 보기</a>', part)
        if len(links) < 5:
            raise ValueError("hybrid alert lost short-form source links")
        allowed_hosts = {
            "damnang.com", "www.damnang.com",
            "techpowerup.com", "www.techpowerup.com",
            "news.skhynix.com", "news.skhynix.co.kr", "www.skhynix.com",
            "news.samsung.com", "semiconductor.samsung.com", "www.samsung.com",
            "counterpointresearch.com", "www.counterpointresearch.com",
        }
        for href in links:
            parsed = urllib.parse.urlparse(html.unescape(href))
            if parsed.scheme != "https" or (parsed.hostname or "").lower() not in allowed_hosts:
                raise ValueError("hybrid alert source hyperlink host not approved")
        # The transactional sender will split these into valid Telegram HTML
        # chunks, or fail before the first send.
        chunks(part)


def validate_rubin_nvhbm_foundry_notification(text: str) -> None:
    """Fail closed on foundry attribution and area metric presentation errors."""
    target = "🚨 NVHBM 베이스 다이 · 삼성전자·SK하이닉스·Micron"
    segments = [
        segment.strip() for segment in text.split(MESSAGE_BREAK)
        if target in segment
    ]
    if not segments:
        return
    allowed_domains = {
        "developer.nvidia.com", "blogs.nvidia.com", "www.tsmc.com", "tsmc.com",
        "news.samsung.com", "semiconductor.samsung.com", "www.samsung.com", "samsung.com",
        "news.skhynix.co.kr", "news.skhynix.com", "skhynix.com", "www.skhynix.com",
        "thelec.kr", "www.thelec.kr", "thelec.net", "www.thelec.net", "zdnet.co.kr", "www.zdnet.co.kr",
        "www1.edaily.co.kr", "www.edaily.co.kr", "edaily.co.kr",
        "trendforce.com", "www.trendforce.com", "micron.com", "www.micron.com",
    }
    for part in segments:
        if not part.startswith("<b>" + target + "</b>"):
            raise ValueError("NVHBM foundry alert must start with its distinct title")
        required = (
            "NVIDIA 공식 구조와 성능",
            "삼성전자", "SK하이닉스", "Micron",
            "표준 HBM4E 대비", "최대 +30%", "최대 -15%",
            "PHY·지원 면적 최대 -67%",
            "전체 반도체 패키지 면적 -67%가 아닙니다",
            "TSMC", "외부 파운드리", "확정",
            "TrendForce News", "독립",
            "양산 탑재", "미확인", "원문 보기",
        )
        for value in required:
            if value not in part:
                raise ValueError("NVHBM foundry alert missing evidence context: " + value)
        for forbidden in (
            "[이번 변화]", "신규 변화 확인 불가", "[HBM 수요·가격 레버리지]",
            "디스펙 상쇄선", "<b>2026</b>", "technology_showcase",
            "100% 외주 전환 확정", "Trainium4 NVHBM 양산 확정",
        ):
            if forbidden in part:
                raise ValueError("NVHBM foundry alert contains unsupported or unrelated material")
        if re.search(r"&#x[0-9a-f]{4,6};|<b>20\d{2}</b>", part, re.I):
            raise ValueError("NVHBM foundry alert contains broken date or Korean entity")
        if any(tag not in ("a", "b") for tag in re.findall(r"</?([a-z][a-z0-9-]*)\b", part, re.I)):
            raise ValueError("NVHBM foundry alert contains unsupported Telegram HTML tags")
        no_links = re.sub(r'<a\s+href="[^"]+">.*?</a>', "", part, flags=re.S)
        visible = html.unescape(re.sub(r"<[^>]+>", "", no_links))
        if re.search(r"https?://\S+", visible):
            raise ValueError("NVHBM foundry alert leaks a raw full URL")
        links = re.findall(r'<a\s+href="([^"]+)">원문 보기</a>', part)
        if len(links) < 9:
            raise ValueError("NVHBM foundry alert lost authoritative source links")
        for url in links:
            p = urllib.parse.urlparse(html.unescape(url))
            if p.scheme != "https" or (p.hostname or "").lower() not in allowed_domains:
                raise ValueError("NVHBM foundry alert has an unsafe or unrelated source URL")
        # Validate Telegram entities/length before sending the first message.
        chunks(part)


def promote(candidate, before):
    # Keep independent lead-time metadata rather than deleting it with a
    # collector pending-state document that lacks those fields.
    result = copy.deepcopy(before)
    result.pop('_delivery', None)
    result.update(candidate)
    result.pop('_delivery', None)
    return result


def _photo_marker(path, index):
    return ('<<<SAMSUNG_SHARE_PNG_' if path == ROUTES['samsung'][0] else '<<<LEADTIME_PNG_') + str(index) + '>>>'


def _route_page(path, page):
    if path == ROUTES['rubin'][0]:
        from leadtime_photo import render, caption
        return render(page), caption(page)
    if path == ROUTES['samsung'][0]:
        from samsung_hbm_share_photo import render_delivery_page, delivery_caption
        return render_delivery_page(page), delivery_caption(page)
    raise RuntimeError('photo is only allowed on the approved HBM routes')


def _samsung_photo_scope(path, pages):
    if path != ROUTES['samsung'][0]:
        return False
    from samsung_hbm_share_photo import PAGE_KIND
    return len(pages) == 1 and isinstance(pages[0],dict) and pages[0].get('kind') == PAGE_KIND


def transact(repo, path, before, candidate, text, send=api, photo_pages=None):
    if before.get('_delivery'):
        raise RuntimeError('pending delivery must be recovered before a new transaction: ' + path)
    candidate = promote(candidate, before)
    photo_pages = photo_pages or []
    if photo_pages and path != ROUTES['rubin'][0] and not _samsung_photo_scope(path, photo_pages):
        raise RuntimeError('photo is only allowed on Rubin or the approved Samsung share route')
    if not text.strip() and not photo_pages:
        candidate['delivery_check'] = {'checked_at_kst': now(), 'status': 'no_message_due'}
        repo.checkpoint(path, before, candidate)
        return {'status': 'no_message_due', 'message_ids': []}
    parts = chunks(text)
    journal = {
        'id': digest({'text': text, 'candidate': candidate}), 'status': 'queued',
        'created_at_kst': now(), 'chunks': parts, 'next_chunk': 0,
        'message_ids': [], 'candidate': candidate,
    }
    if photo_pages:
        image_jobs = {}
        for page in photo_pages:
            # Validate render and caption before creating the first durable send.
            _route_page(path, page)
            idx = len(parts)
            parts.append(_photo_marker(path, idx))
            image_jobs[str(idx)] = page
        journal['photo_pages'] = image_jobs
        journal['id'] = digest({'chunks': parts, 'photo_pages': image_jobs, 'candidate': candidate})
    queued = copy.deepcopy(before)
    queued['_delivery'] = journal
    repo.checkpoint(path, before, queued)
    return resume_one(repo, path, queued, send)


def resume_one(repo, path, state, send=api):
    journal = copy.deepcopy(state.get('_delivery') or {})
    if not journal:
        return {'status': 'no_pending_delivery'}
    if journal.get('status') in ('in_flight', 'uncertain'):
        raise RuntimeError('unconfirmed prior send; duplicate prevention hold: ' + path)
    index_start = journal.get('next_chunk')
    parts, ids = journal.get('chunks'), journal.get('message_ids')
    if (journal.get('status') not in ('queued', 'partial')
            or not isinstance(parts, list) or not parts
            or not all(isinstance(part, str) and part.strip() for part in parts)
            or type(index_start) is not int or not 0 <= index_start <= len(parts)
            or not isinstance(ids, list) or len(ids) != index_start
            or any(type(mid) is not int or mid <= 0 for mid in ids)
            or not isinstance(journal.get('candidate'), dict)):
        raise RuntimeError('invalid delivery journal; manual review required: ' + path)
    images = journal.get('photo_pages', {})
    if not isinstance(images, dict) or (images and path != ROUTES['rubin'][0] and not _samsung_photo_scope(path, list(images.values()))):
        raise RuntimeError('invalid or out-of-scope image journal')
    # Every marker must map to one image; reject wrong-route placeholders.
    expected = {str(i) for i, part in enumerate(parts) if part == _photo_marker(path,i)}
    if set(images) != expected or any(
            ('<<<LEADTIME_PNG_' in part or '<<<SAMSUNG_SHARE_PNG_' in part) and str(i) not in expected
            for i, part in enumerate(parts)):
        raise RuntimeError('image journal mismatch')
    rendered = {}
    if images:
        for i in range(index_start, len(parts)):
            if str(i) in images:
                # Never re-query an already queued image.
                rendered[i] = _route_page(path, images[str(i)])
    samsung_chat_id = None
    if images and path == ROUTES['samsung'][0]:
        destination = os.environ.get('TELEGRAM_CHAT_ID','')
        chat = read_only_telegram('getChat', {'chat_id':destination})
        if not recipient_matches(destination,chat) or type(chat.get('id')) is not int:
            raise RuntimeError('Samsung share recipient lookup mismatch')
        samsung_chat_id = chat['id']
    if path == ROUTES['rubin'][0]:
        verify_rubin_recipient()
    current = copy.deepcopy(state)
    for index in range(index_start, len(parts)):
        moving = copy.deepcopy(current)
        moving['_delivery']['status'] = 'in_flight'
        moving['_delivery']['attempt_at_kst'] = now()
        repo.checkpoint(path, current, moving)
        current = moving
        try:
            if index in rendered:
                png, desc = rendered[index]
                result = send('sendPhoto', {
                    'chat_id': os.environ.get('TELEGRAM_CHAT_ID', ''), 'photo': png,
                    'caption': desc, 'parse_mode': 'HTML'})
                if (not isinstance(result, dict) or not isinstance(result.get('photo'), list)
                        or not any(isinstance(p, dict) and isinstance(p.get('file_id'), str) and p['file_id'] for p in result['photo'])):
                    raise RuntimeError('Telegram acknowledgement lacks actual photo')
            else:
                result = send('sendMessage', {
                    'chat_id': os.environ.get('TELEGRAM_CHAT_ID', ''), 'text': journal['chunks'][index],
                    'parse_mode': 'HTML', 'disable_web_page_preview': 'true'})
            mid = result.get('message_id') if isinstance(result, dict) else None
            if type(mid) is not int or mid <= 0:
                raise RuntimeError('Telegram acknowledgement lacks a usable positive message_id')
            if path in PRODUCTION_STATE_PATHS:
                if not recipient_matches(os.environ.get('TELEGRAM_CHAT_ID'), result.get('chat')):
                    raise RuntimeError('HBM Telegram send recipient mismatch; state not promoted')
                if samsung_chat_id is not None and result['chat'].get('id') != samsung_chat_id:
                    raise RuntimeError('Samsung share resolved chat ID mismatch; state not promoted')
                if path == ROUTES['rubin'][0]:
                    print('telegram_rubin_send_recipient_match=true')
                else:
                    print('telegram_hbm_send_recipient_match=true')
        except Exception as exc:
            held = copy.deepcopy(current)
            held['_delivery']['status'] = 'uncertain'
            held['_delivery']['error_type'] = type(exc).__name__
            repo.checkpoint(path, current, held)
            raise RuntimeError('delivery not acknowledged; state not promoted: ' + path) from None
        done = copy.deepcopy(current)
        done['_delivery']['message_ids'].append(result['message_id'])
        done['_delivery']['next_chunk'] = index + 1
        done['_delivery']['status'] = 'partial'
        repo.checkpoint(path, current, done)
        current = done
    receipt = {'status': 'confirmed', 'bot_username': EXPECTED,
               'message_ids': current['_delivery']['message_ids'], 'confirmed_at_kst': now(),
               'payload_hash': digest({'chunks': journal['chunks'], 'photo_pages': images}) if images else digest(journal['chunks'])}
    if path in PRODUCTION_STATE_PATHS:
        receipt['all_message_chat_ids_verified'] = index_start == 0
    if images:
        image_ids = [receipt['message_ids'][i] for i in range(len(parts)) if str(i) in images]
        if path == ROUTES['samsung'][0]:
            receipt['samsung_share_photo_message_ids'] = image_ids
            receipt['samsung_share_photo_pages'] = len(images)
            receipt['samsung_share_resolved_chat_verified'] = True
            print('samsung_share_photo_delivery_confirmed=true pages=' + str(len(images)))
        else:
            receipt['leadtime_photo_message_ids'] = image_ids
            receipt['leadtime_photo_pages'] = len(images)
            print('leadtime_photo_delivery_confirmed=true pages=' + str(len(images)))
    final = promote(journal['candidate'], current)
    final['last_successful_delivery_kst'] = receipt['confirmed_at_kst']
    final['telegram_message_ids'] = receipt['message_ids']
    final['telegram_message_id'] = receipt['message_ids'][-1]
    final['bot_username'] = EXPECTED
    final['delivery_receipt'] = receipt
    final['delivery_check'] = {'checked_at_kst': now(), 'status': 'confirmed'}
    repo.checkpoint(path, current, final)
    return receipt


def session_id():
    return os.getenv('GITHUB_RUN_ID', 'local') + ':' + os.getenv('GITHUB_RUN_ATTEMPT', '1')


def begin():
    """Recover each route separately; a held send must not stop healthy routes."""
    repo = Repository()
    summary = {'session_id': session_id(), 'checked_at_kst': now(), 'routes': {}}
    for name, (path, alert, pending) in ROUTES.items():
        baseline = OUT / ('hbm_before_' + name + '.json')
        # Never let a previous local attempt authorize a new collection.
        baseline.unlink(missing_ok=True)
        (OUT / (name + '_hbm_delivery_receipt.json')).unlink(missing_ok=True)
        if name == 'rubin':
            from leadtime_photo import REPORT_FILE
            (OUT / REPORT_FILE).unlink(missing_ok=True)
        if name == 'samsung':
            from samsung_hbm_share_photo import PREVIEW_FILE, DELIVERY_FILE
            for filename in ('hbm_memory_axes_status.json', PREVIEW_FILE, DELIVERY_FILE):
                (OUT / filename).unlink(missing_ok=True)
        (ROOT / alert).unlink(missing_ok=True)
        if pending:
            (ROOT / pending).unlink(missing_ok=True)
        try:
            _, state = repo.current(path)
            write(ROOT / path, state)
            recovery = {'status': 'no_pending_delivery'}
            if state.get('_delivery'):
                recovery = resume_one(repo, path, state)
                print('resumed=' + name + ' status=' + recovery['status'])
                _, state = repo.current(path)
                write(ROOT / path, state)
            write(baseline, state)
            summary['routes'][name] = {
                'status': 'ready', 'baseline_hash': digest(state), 'recovery': recovery}
        except Exception as exc:
            # Preserve the durable journal. No retry or state promotion is guessed.
            baseline.unlink(missing_ok=True)
            summary['routes'][name] = {'status': 'blocked', 'error_type': type(exc).__name__}
            print('hbm_recovery_held route=' + name + ' error_type=' + type(exc).__name__)
    write(OUT / 'hbm_begin_summary.json', summary)
    ready = sum(r['status'] == 'ready' for r in summary['routes'].values())
    print('hbm_transaction_baselines_ready=' + str(ready) + '/' + str(len(ROUTES)))
    return summary


def finish(name):
    path, alert, pending = ROUTES[name]
    before = read(OUT / ('hbm_before_' + name + '.json'))
    if not (OUT / ('hbm_before_' + name + '.json')).exists():
        raise RuntimeError('transaction baseline missing')
    candidate_path = ROOT / (pending or path)
    if not candidate_path.exists():
        raise RuntimeError('collector did not produce pending state: ' + name)
    candidate = read(candidate_path)
    if name == 'rubin':
        # ai_component_leadtime_watch.py writes the newest lead-time snapshot into
        # the shared Rubin pending state. Preserve it. Only fall back to the
        # committed state when an older collector did not populate the field.
        local = read(ROOT / path)
        if 'ai_component_leadtime' not in candidate and 'ai_component_leadtime' in local:
            candidate['ai_component_leadtime'] = local['ai_component_leadtime']
    write(OUT / ('hbm_candidate_' + name + '.json'), candidate)
    # Working-tree mutations from the old collector are not a committed delivery.
    write(ROOT / path, before)
    text = (ROOT / alert).read_text(encoding='utf-8') if (ROOT / alert).exists() else ''
    if name == 'samsung':
        from samsung_hbm_watch import validate_monthly_payload
        validate_monthly_payload(text, candidate, OUT)
    if name == 'rubin':
        # A later shared-state collector must not erase acknowledged dedupe keys.
        # Check before Telegram send or state promotion, even when there is no alert.
        from hbm_material_event_watch import require_durable_seen_keys
        require_durable_seen_keys(before, candidate)
        validate_rubin_hybrid_notification(text)
        validate_rubin_nvhbm_foundry_notification(text)
        verify_rubin_recipient()
    pages = []
    share_status = None
    if name == 'samsung':
        from samsung_hbm_share_photo import prepare_delivery
        report = read(OUT / 'hbm_memory_axes_status.json').get('counterpoint_share_preview') or {}
        share_status = report.get('status','source_or_render_held')
        pages = prepare_delivery(report, before, candidate, OUT)
        write(OUT / ('hbm_candidate_' + name + '.json'), candidate)
        print('samsung_counterpoint_source_status=' + share_status)
    if name == 'rubin':
        from leadtime_photo import REPORT_FILE, valid_spec, prepare_pages
        sidecar = OUT / REPORT_FILE
        if sidecar.exists():
            spec = read(sidecar)
            if not valid_spec(spec, candidate.get('ai_component_leadtime') or {}):
                raise RuntimeError('lead-time report does not match pending snapshot')
            guard({'leadtime_report': spec})
            notice = currency_krw_guard.enforce_text(spec['notice'], hbm_mode=True)
            currency_krw_guard.validate_text(notice, hbm_mode=True)
            pages = prepare_pages(spec, notice)
            # Keep images available as normal run artifacts without changing delivery state.
            from leadtime_photo import render
            for page in pages:
                (OUT / ('leadtime_report_' + str(page['page']) + '.png')).write_bytes(render(page))
    guard({'state': candidate, 'text': text, 'leadtime_pages': pages})
    receipt = transact(Repository(), path, before, candidate, text, photo_pages=pages) if pages else transact(Repository(), path, before, candidate, text)
    if name == 'samsung':
        receipt['counterpoint_share_source_status'] = share_status
    write(OUT / (name + '_hbm_delivery_receipt.json'), receipt)
    print(name + '_hbm_delivery_status=' + receipt['status'] + ' message_ids=' + str(receipt.get('message_ids', [])))
    return receipt


def run_collectors():
    """Separate failures in recovery, collection, delivery AND error cleanup."""
    prepared = read(OUT / 'hbm_begin_summary.json')
    if prepared.get('session_id') != session_id() or not isinstance(prepared.get('routes'), dict):
        raise RuntimeError('current execution recovery manifest missing; no collector may send')
    errors, results = [], {}
    for name, commands in (
        ('rubin', [['scripts/rubin_hbm_watch.py'], ['scripts/rubin_hbm_pretty.py'], ['scripts/rubin_hbm_leverage.py'], ['scripts/ai_component_leadtime_watch.py'], ['scripts/hbm_material_event_watch.py'], ['scripts/agentic_cpu_watch.py'], ['scripts/samsung_electromechanics_cpu_watch.py'], ['scripts/abf_cpu_monetization_watch.py']]),
        ('inference_structure', [['scripts/ai_inference_structure_watch.py']]),
        ('server_bottleneck', [['scripts/ai_server_physical_bottleneck_watch.py']]),
        ('skhynix', [['scripts/skhynix_us_memory_watch.py']]),
        ('samsung', [['scripts/hbm_memory_axes.py']]),
        ('solidigm', [['scripts/solidigm_ipo_watch.py']]),
        ('tsmc_foundry', [['scripts/tsmc_leading_node_watch.py']]),
        ('tsmc_package', [['scripts/tsmc_advanced_packaging_watch.py', '--mode', 'package']]),
        ('tsmc_cross', [['scripts/tsmc_advanced_packaging_watch.py', '--mode', 'hbm']]),
    ):
        entry = prepared['routes'].get(name, {})
        if entry.get('status') != 'ready':
            errors.append(name + ':recovery_blocked')
            results[name] = {'status': 'blocked', 'stage': 'recovery'}
            # A quarantined delivery stays quarantined. The same Samsung route
            # may still inspect the public table and archive a read-only preview.
            if name == 'samsung' and os.getenv('GITHUB_WORKFLOW') == 'Rubin HBM Telegram Watch':
                try:
                    _, durable = Repository().current(ROUTES[name][0])
                    journal = durable.get('_delivery') or {}
                    if journal.get('id') and journal.get('status') in ('in_flight','uncertain'):
                        from samsung_hbm_share_photo import preview
                        report = preview(durable, OUT)
                        write(OUT / 'hbm_memory_axes_status.json', {
                            'delivery_hold': 'unconfirmed_prior_send',
                            'counterpoint_share_preview': report,
                            'checked_at_kst': now()})
                        results[name]['counterpoint_share_source_status'] = report['status']
                        print('samsung_counterpoint_read_only=' + report['status'])
                        for err in report.get('errors',[]):
                            print('samsung_counterpoint_source_diagnostic=' + str(err.get('reason','')) + ':' + str(err.get('detail','')))
                except Exception as exc:
                    results[name]['counterpoint_share_source_status'] = 'audit_held'
                    print('samsung_counterpoint_read_only_held=' + type(exc).__name__)
            continue
        try:
            baseline_path = OUT / ('hbm_before_' + name + '.json')
            if (not baseline_path.exists()
                    or digest(read(baseline_path)) != entry.get('baseline_hash')
                    or read(baseline_path).get('_delivery')):
                raise RuntimeError('route baseline missing or changed; collection blocked')
            for args in commands:
                if ('pretty' in args[0] or 'leverage' in args[0]) and not (OUT / 'rubin_hbm_alert.md').exists():
                    continue
                command_timeout = 720 if args[0].endswith('hbm_memory_axes.py') else 440
                if name == 'samsung':
                    env = dict(os.environ, HBM_COUNTERPOINT_PHOTO_ROUTE='1')
                    subprocess.run(['python', *args], cwd=ROOT, check=True, timeout=command_timeout, env=env)
                else:
                    subprocess.run(['python', *args], cwd=ROOT, check=True, timeout=command_timeout)
            alert_path = ROOT / ROUTES[name][1]
            currency_krw_guard.enforce_file(alert_path, hbm_mode=True)
            results[name] = finish(name)
            if name == 'samsung' and results[name].get('counterpoint_share_source_status') == 'source_or_render_held':
                errors.append('samsung:counterpoint_source_or_render_held')
        except Exception as exc:
            # A second failure during cleanup must not cancel the next route.
            errors.append(name + ':' + type(exc).__name__)
            results[name] = {'status': 'failed', 'error_type': type(exc).__name__}
            try:
                _, latest = Repository().current(ROUTES[name][0])
                write(ROOT / ROUTES[name][0], latest)
            except Exception as refresh_exc:
                results[name]['refresh_error_type'] = type(refresh_exc).__name__
        results[name]['recovery'] = entry.get('recovery', {})
    write(OUT / 'hbm_delivery_summary.json', {
        'session_id': session_id(), 'checked_at_kst': now(), 'errors': errors, 'routes': results})
    if errors:
        raise RuntimeError('HBM routes require review: ' + ','.join(errors))
    return results


if __name__ == '__main__':
    OUT.mkdir(exist_ok=True)
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['check', 'begin', 'run'])
    action = p.parse_args().action
    if action == 'check':
        route_check()
    elif action == 'begin':
        begin()
    else:
        run_collectors()
