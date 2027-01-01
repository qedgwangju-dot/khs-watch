from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import re
import sys
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

import qlex_telegram_send as base
import intismeran_program_guard as clinical_guard
import bio_korean_guard as language_guard

KST = ZoneInfo('Asia/Seoul')
CONFIRM_PATH = pathlib.Path('out/intismeran_structured_send_confirmed.json')
STATE_PATH = pathlib.Path('data/intismeran_qlex_watch_state.json')
PENDING_PATH = pathlib.Path('out/intismeran_qlex_watch_state_pending.json')


def report_blocks(text: str) -> list[tuple[str, str]]:
    blocks: list[tuple[str, str]] = []
    current: list[str] = []
    for line in text.splitlines():
        if re.match(r'^\d+[.)]\s+', line.strip()):
            if current:
                blocks.append(parse_block(current))
            current = [line]
        elif current:
            if line.strip() == '판정':
                break
            current.append(line)
    if current:
        blocks.append(parse_block(current))
    return blocks


def parse_block(lines: list[str]) -> tuple[str, str]:
    title = re.sub(r'^\d+[.)]\s+', '', lines[0].strip()).strip() if lines else ''
    url = ''
    for line in lines:
        if line.strip().startswith('- 원문:'):
            url = line.split(':', 1)[1].strip()
            break
    return title, url


def extract_enrollment(text: str) -> str:
    patterns = [
        r'(?:enrolled|included)\s+(\d{1,3}(?:,\d{3})+)\s+(?:patients|participants)',
        r'(\d{1,3}(?:,\d{3})+)\s+(?:patients|participants)',
        r'(\d{1,3}(?:,\d{3})+)\s*(?:例|人)',
    ]
    for pattern in patterns:
        m = re.search(pattern, text, re.I)
        if m:
            return m.group(1)
    return ''


def sentence_candidates(text: str) -> list[str]:
    return [re.sub(r'\s+', ' ', s).strip() for s in re.split(r'(?<=[.!?])\s+', text) if len(s.strip()) >= 30]


def phase3_hr(text: str, label: str) -> str:
    for sentence in sentence_candidates(text):
        low = sentence.lower()
        if 'hr' not in low:
            continue
        if re.search(r'\bphase\s*(?:2\w*|ii(?:a|b)?)\b|keynote-942|\bp201\b', low):
            continue
        if label.lower() not in low and ({'rfs': 'recurrence-free', 'dmfs': 'distant metastasis', 'os': 'overall survival'}[label.lower()] not in low):
            continue
        endpoint = {'rfs': r'\bRFS\b|recurrence-free(?:\s+survival)?',
                    'dmfs': r'\bDMFS\b|distant metastasis(?:-free(?:\s+survival)?)?',
                    'os': r'\bOS\b|overall survival'}[label.lower()]
        # Bind the hazard ratio to this endpoint rather than reusing the first
        # HR when several endpoints appear in the same sentence.
        endpoint_match = re.search(endpoint, sentence, re.I)
        tail = sentence[endpoint_match.end():] if endpoint_match else ''
        other_endpoint = re.search(r'\b(?:RFS|DMFS|OS)\b|recurrence-free|distant metastasis|overall survival', tail, re.I)
        if other_endpoint:
            tail = tail[:other_endpoint.start()]
        m = re.search(r'\bHR\s*[=:]?\s*(\d+(?:\.\d+)?|\.\d+)\b', tail, re.I)
        if m:
            return m.group(1)
    return ''


def source_trial_codes(text: str) -> list[str]:
    normalized = re.sub(r'[－‐‑–—]', '-', text)
    found = [(match.start(), match[1]) for match in
             re.finditer(r'\b(?:interpath|v940)[- ]?(\d{3})\b', normalized, re.I)]
    for code, nct in clinical_guard.TRIAL_IDS.items():
        found.extend((match.start(), code) for match in re.finditer(re.escape(nct), normalized, re.I))
    return list(dict.fromkeys(code for _, code in sorted(found)))


def source_excerpt_ko(text: str) -> str:
    converted = language_guard.apply_common_replacements(text)
    if (language_guard.general_english_words(converted) or language_guard.has_japanese(converted)
            or language_guard.untranslated_hanja(converted)):
        return language_guard.translate_to_korean(text)
    return converted


def other_trial_summary(title: str, article_text: str, resolved_url: str, code: str,
                        publication_day: dt.date | None) -> str:
    # The December 17 event still belongs to its dated, corroborated recovery
    # path. A later, independently dated 005 update must not be blocked forever.
    if code == '005' and clinical_guard.verified_interim_005(title + ' ' + article_text):
        if publication_day is None:
            raise RuntimeError('Intismeran 005 interim original publication date unverified')
        if publication_day == clinical_guard.RECOVERY_DAY:
            raise RuntimeError('Intismeran December 17 interim report requires its verified recovery path')
    if len(title) > 470:
        raise RuntimeError('Intismeran original title exceeds verified translation bound')
    label = ('INTerpath-' + code + ' (' + clinical_guard.TRIAL_IDS[code] + ')'
             if code in clinical_guard.TRIAL_IDS else '원문에 제시된 인티스메란 임상')
    # Translate sentences explicitly attributed to this trial. Do not infer
    # enrollment, stage, safety, regulatory plans or hazard ratios from another
    # trial described in the article's historical background.
    excerpts = [
        sentence for sentence in sentence_candidates(article_text[:4500])
        if 30 <= len(sentence) <= 470 and code and source_trial_codes(sentence) == [code]
    ][:2]
    lines = [f'**인티스메란 {label} 원문 업데이트**', '',
             '- **원문 제목:** ' + source_excerpt_ko(title),
             '- **시험:** ' + label]
    if publication_day is not None:
        lines.append('- **원문 발표일:** ' + publication_day.isoformat())
    for sentence in excerpts:
        lines.append('- **해당 시험 본문:** ' + source_excerpt_ko(sentence))
    if clinical_guard.host_group(resolved_url) in ('merck.com', 'msd.com', 'modernatx.com'):
        lines.extend(clinical_guard.issuer_mechanism_lines(article_text))
    if not excerpts:
        lines.append('- **본문 확인:** 원문을 열람했으나 해당 시험만의 결과 문장을 자동 분리하지 못했습니다.')
    # Preserve explicitly trial-attributed next-step, comparator and safety
    # statements instead of always keeping only the first two sentences.
    categories = (
        r"\b(?:expand|expansion|final analysis|next steps|will continue)\b",
        r"\b(?:placebo|randomized|comparator|patients|participants)\b",
        r"\b(?:safety|adverse events|tolerability)\b",
    )
    used = set(excerpts)
    for pattern in categories:
        extra = next((sentence for sentence in sentence_candidates(article_text[:4500])
                      if 30 <= len(sentence) <= 470 and sentence not in used
                      and code and source_trial_codes(sentence) == [code]
                      and re.search(pattern, sentence, re.I)), None)
        if extra:
            lines.append('- **해당 시험 추가 사실:** ' + source_excerpt_ko(extra))
            used.add(extra)
    lines += [
        '- **해석 범위:** 제목·해당 시험 문장에 명시된 내용이며, 효과 크기·분석 대상 인원·최종 성공 여부는 원문에서 별도로 확인해야 합니다.',
        '- **알테오젠 관점:** 피하주사 적용과 계약상 수익 발생 여부는 해당 시험별 확인이 필요합니다.',
        '- 원문: ' + resolved_url,
    ]
    return '\n'.join(lines)


def build_structured_summary(title: str, article_text: str, resolved_url: str,
                             publication_day: dt.date | None = None) -> str:
    low = article_text.lower()
    title_low = title.lower()
    japanese = bool(re.search(r'[ぁ-んァ-ン]', article_text + title))
    title_trials = source_trial_codes(title)
    lead_trials = source_trial_codes(article_text[:900])
    code = (title_trials[0] if len(title_trials) == 1 else
            '005' if clinical_guard.bladder_005_candidate(title) else
            lead_trials[0] if not title_trials and lead_trials else '')
    if code != '001':
        return other_trial_summary(title, article_text, resolved_url, code, publication_day)
    is_interpath001 = True
    has_rfs = 'recurrence-free survival' in low or bool(re.search(r'\bRFS\b', article_text))
    has_dmfs = 'distant metastasis-free survival' in low or bool(re.search(r'\bDMFS\b', article_text))
    endpoints_met = any(x in low for x in ('met endpoints', 'met its primary endpoint', 'met the primary endpoint', 'statistically significant')) or any(
        x in article_text for x in ('評価項目を達成', '主要評価項目を達成', '有意に改善', '統計学的に有意')
    )

    # Do not attach melanoma efficacy/ALT-B4 statements to another trial.
    title_code = re.search(r'\binterpath[- ]?(\d{3})\b', title_low)
    if (title_code and title_code[1] != '001') or clinical_guard.bladder_005_candidate(title):
        is_interpath001 = False
    if is_interpath001 and has_rfs and has_dmfs and endpoints_met:
        headline = 'Merck·Moderna, INTerpath-001 흑색종 3상에서 RFS·DMFS 모두 달성'
    else:
        headline = base.translate_title_to_ko(title)

    enrollment = extract_enrollment(article_text)
    stage = (
        '완전 절제된 IIB~IV기 흑색종 환자'
        if (
            ('stage iib' in low and ('stage iv' in low or 'iib-iv' in low))
            or (('IIB' in article_text or 'ⅡB' in article_text) and ('IV' in article_text or 'Ⅳ' in article_text) and ('黒色腫' in article_text or 'メラノーマ' in article_text))
        )
        else '시험 대상 환자'
    )
    if enrollment:
        trial_line = f'{stage} {enrollment}명'
        if 'randomized 2:1' in low or '2:1' in low:
            trial_line += ', 2:1 무작위 배정'
    else:
        trial_line = f'{stage} — 원문에서 등록인원 직접 확인되지 않음'

    if is_interpath001 and has_rfs and has_dmfs and (
        ('clinically meaningful' in low and 'statistically significant' in low)
        or ('有意に改善' in article_text)
        or ('統計学的に有意' in article_text)
    ):
        result_line = 'Intismeran+KEYTRUDA가 KEYTRUDA 단독 대비 RFS·DMFS를 모두 통계적으로 유의하게 개선'
    elif is_interpath001 and has_rfs and has_dmfs and endpoints_met:
        result_line = 'Intismeran+KEYTRUDA가 RFS·DMFS 평가변수를 모두 달성'
    else:
        result_line = '원문에서 핵심 효능 결과를 자동 확정하지 못함'

    if is_interpath001 and (
        'first positive phase 3' in low
        or 'first positive phase iii' in low
        or ('初' in article_text and ('第3相' in article_text or 'フェーズ3' in article_text) and ('mRNA' in article_text or '個別化' in article_text))
    ):
        meaning_line = '개인맞춤형 신생항원 치료이자 mRNA 기반 항암치료의 첫 긍정적 3상 결과'
    elif is_interpath001 and endpoints_met:
        meaning_line = '개인맞춤형 mRNA 항암치료의 후기 임상 플랫폼 검증이 강화됨'
    else:
        meaning_line = '원문의 임상적 의미를 추가 확인해야 함'

    rfs_hr = phase3_hr(article_text, 'RFS')
    dmfs_hr = phase3_hr(article_text, 'DMFS')
    os_hr = phase3_hr(article_text, 'OS')
    missing: list[str] = []
    if not rfs_hr:
        missing.append('3상 RFS HR')
    if not dmfs_hr:
        missing.append('3상 DMFS HR')
    if not rfs_hr or not dmfs_hr:
        missing.append('정확한 위험감소율')
    if not os_hr:
        missing.append('OS 세부값')
    unpublished_line = ('·'.join(missing) + '은 해당 원문에서 미확인' if missing else f'3상 RFS HR {rfs_hr}, DMFS HR {dmfs_hr}') if is_interpath001 else '해당 시험의 평가변수별 정확한 수치와 통계검정 결과를 원문에서 별도로 확인해야 합니다.'

    next_parts: list[str] = []
    if any(x in low for x in ('upcoming international medical meeting', 'future medical meeting', 'will present data', 'present detailed results')) or any(
        x in article_text for x in ('医学会で発表', '学会で発表', '詳細データを発表', '今後発表')
    ):
        next_parts.append('상세 데이터를 후속 국제 의학 학회에서 공개')
    if any(x in low for x in ('engage with regulators', 'regulatory submissions', 'filing submissions', 'discuss with regulators')) or any(
        x in article_text for x in ('規制当局', '承認申請', '申請を協議')
    ):
        next_parts.append('Merck·Moderna가 규제기관과 허가신청 제출 협의')
    next_line = ' → '.join(next_parts) if next_parts else '후속 데이터 공개·허가 일정은 원문에서 추가 확인 필요'

    if (
        ('safety profile' in low and ('consistent' in low or 'no new safety' in low or 'no new signals' in low))
        or ('安全性' in article_text and any(x in article_text for x in ('一貫', '新たな安全性シグナルは認められなかった', '新たな安全性シグナルなし')))
    ):
        safety_line = '기존 병용요법 경험과 대체로 일관됐고 새로운 안전성 신호는 없었다는 설명'
    elif 'no new safety' in low or 'no new signals' in low or '新たな安全性シグナルなし' in article_text:
        safety_line = '새로운 안전성 신호 없음'
    else:
        safety_line = '안전성 세부 내용은 원문에서 직접 확인되지 않음'

    alteogen_line = (('이번 흑색종 3상에는 ALT-B4가 직접 사용된 것은 아닙니다. ' if is_interpath001 else '이 사건의 피하주사 적용 여부는 시험별로 구분해야 합니다. ')
                     + '다만 Intismeran 병용영역 확대 후 해당 적응증에서 KEYTRUDA QLEX 사용·허가가 확대되면 '
                     '알테오젠 판매 마일스톤·후속 로열티 기반이 넓어질 수 있습니다.')

    lines = [
        f'**{headline}**',
        '',
        f'- **시험:** {trial_line}',
        f'- **결과:** {result_line}',
        f'- **의미:** {meaning_line}',
        f'- **아직 미공개:** {unpublished_line}',
        f'- **다음 일정:** {next_line}',
        f'- **안전성:** {safety_line}',
        f'- **알테오젠 관점:** {alteogen_line}',
        '- **원문 확인:** 기사 본문 직접 열람',
        f'- 원문: {resolved_url}',
    ]
    return '\n'.join(lines)


def build_message(report_text: str) -> str:
    # The collector prepared each independent candidate from its original,
    # including Korean validation, before creating candidate checkpoint keys.
    # A second network fetch here would recreate the all-or-nothing failure.
    if report_text.startswith("[바이오 감시] 인티스메란·키트루다 임상 업데이트"):
        pending = json.loads(PENDING_PATH.read_text(encoding='utf-8'))
        if pending.get('verified_generic_report_sha256') != clinical_guard.report_digest(report_text):
            raise RuntimeError('Intismeran verified generic report/checkpoint mismatch')
        return report_text.strip()
    if report_text.startswith(clinical_guard.REPORT_HEADER):
        pending = json.loads(PENDING_PATH.read_text(encoding='utf-8'))
        event = (pending.get('verified_clinical_events') or {}).get(clinical_guard.EVENT_005)
        if (pending.get('verified_report_sha256') != clinical_guard.report_digest(report_text)
                or not isinstance(event, dict)
                or event.get('trial') != clinical_guard.TRIAL_IDS['005']
                or event.get('publication') != clinical_guard.RECOVERY_DAY.isoformat()
                or event.get('event') != 'interim_dfs_threshold'):
            raise RuntimeError('Intismeran verified report/checkpoint mismatch')
        return report_text.strip()
    summaries: list[str] = []
    blocks = report_blocks(report_text)
    for title, url in blocks:
        if not title or not url:
            raise RuntimeError('Intismeran report candidate missing title or source URL')
        resolved = base.resolve_google_news_url(title, url)
        try:
            page, final, ctype = base.fetch_response(resolved, timeout=20)
            if final:
                resolved = base.clean_source_url(final)
            if not ('html' in ctype or '<html' in page[:1000].lower()):
                continue
            article_text = base.extract_article_text(page)
        except Exception:
            continue
        if len(article_text) < 350:
            continue
        publication_day = clinical_guard.article_publication_day(page, resolved)
        summaries.append(build_structured_summary(title, article_text, resolved, publication_day))
    # No partial-news success: a failed source must not advance all candidate
    # keys. Registry-only reports were previously dropped by report_blocks().
    if len(summaries) != len(blocks):
        raise RuntimeError('Intismeran report source coverage incomplete; pending state retained')
    registry = []
    in_registry = False
    for line in report_text.splitlines():
        if line.strip() == '임상등록 변경':
            in_registry = True
            continue
        if line.strip() == '판정':
            break
        if in_registry and line.startswith('- '):
            match = re.search(r'\bNCT\d{8}\b', line)
            if not match or match[0] not in clinical_guard.TRIAL_IDS.values():
                raise RuntimeError('unverified Intismeran trial-change line')
            registry.extend((line, '- 원문: https://clinicaltrials.gov/study/' + match[0], ''))
    if registry:
        summaries.append('**임상등록 변경**\n\n' + '\n'.join(registry).strip())
    return '\n\n'.join(summaries).strip()


def render_html(text: str) -> str:
    rendered: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        source_line = stripped.startswith('- 원문:')
        url = stripped.split(':', 1)[1].strip() if source_line else stripped
        if re.fullmatch(r'https?://[^\s<>]+', url):
            host = (urllib.parse.urlsplit(url).hostname or '').lower()
            if host == 'clinicaltrials.gov' or host.endswith('.clinicaltrials.gov'):
                label = '공식 임상등록'
            elif clinical_guard.host_group(url) in ('merck.com', 'msd.com', 'modernatx.com'):
                label = '회사 공식 발표'
            else:
                label = '기사 원문'
            if not source_line and rendered and rendered[-1] in ('공식 임상등록', '확인 출처'):
                rendered.pop()
            prefix = '- ' if source_line else ''
            rendered.append(f'{prefix}<a href="{html.escape(url, quote=True)}">{label}</a>')
            continue
        escaped = html.escape(line, quote=False)
        escaped = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', escaped)
        rendered.append(escaped)
    return '\n'.join(rendered)


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def expected_chat_id(token, configured):
    if configured.lstrip('-').isdigit():
        return int(configured)
    if not configured.startswith('@'):
        raise RuntimeError('Intismeran destination configuration invalid')
    query = urllib.parse.urlencode({'chat_id': configured})
    try:
        with urllib.request.urlopen(f'https://api.telegram.org/bot{token}/getChat?{query}', timeout=15) as response:
            result = json.loads(response.read().decode('utf-8'))
    except Exception as exc:
        raise RuntimeError('Intismeran destination verification failed: ' + type(exc).__name__) from None
    chat = result.get('result') or {}
    if (result.get('ok') is not True or type(chat.get('id')) is not int
            or str(chat.get('username') or '').casefold() != configured[1:].casefold()):
        raise RuntimeError('Intismeran destination identity mismatch')
    return chat['id']


def confirmed_message_history(state: dict) -> dict:
    history = state.get("confirmed_message_history", {})
    if (not isinstance(history, dict) or any(
            not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{64}", key)
            or not isinstance(value, dict) or value.get("recipient_verified") is not True
            for key, value in history.items())):
        raise RuntimeError("Intismeran confirmed message history invalid")
    history = dict(history)
    # Migrate only a real existing verified receipt; never invent older sends.
    last = state.get("last_successful_message_sha256")
    ids = state.get("telegram_message_ids")
    stamp = state.get("last_successful_delivery_kst")
    if (state.get("recipient_verified") is True and isinstance(last, str)
            and re.fullmatch(r"[0-9a-f]{64}", last) and isinstance(stamp, str) and stamp
            and isinstance(ids, list) and ids and all(type(mid) is int and mid > 0 for mid in ids)):
        history.setdefault(last, {"recipient_verified": True, "confirmed_at_kst": stamp, "message_ids": ids})
    return history


def validate_alert_content(text: str) -> None:
    """A failed extraction is operational evidence, not an investment alert.
    Applies to this dedicated sender only; never change the shared sender.
    """
    if not text.strip():
        raise RuntimeError("Intismeran report empty before POST")
    invalid = (
        "원문에 제시된 인티스메란 임상",
        "해당 시험만의 결과 문장을 자동 분리하지 못했습니다",
        "원문에서 핵심 효능 결과를 자동 확정하지 못함",
    )
    if any(phrase in text for phrase in invalid):
        raise RuntimeError("Intismeran material report incomplete; refusing placeholder before POST")


def send_message(text: str) -> list[int]:
    validate_alert_content(text)
    token = (os.getenv('BIO_TELEGRAM_BOT_TOKEN') or '').strip()
    chat_id = (os.getenv('BIO_TELEGRAM_CHAT_ID') or '').strip()
    expected = (os.getenv('EXPECTED_TELEGRAM_BOT_USERNAME') or '').strip().lstrip('@')
    if not token or not chat_id or not expected:
        raise RuntimeError('bio Telegram token/chat_id/expected username is missing')
    identity = base.get_bot_identity(token)
    actual = str((identity.get('result') or {}).get('username') or '')
    if identity.get('ok') is not True or actual.casefold() != expected.casefold():
        raise RuntimeError('Intismeran wrong Telegram bot')
    destination = expected_chat_id(token, chat_id)
    chunks = base.split_message(text)
    if not chunks:
        raise RuntimeError('Intismeran report empty before POST')
    state = json.loads(STATE_PATH.read_text(encoding='utf-8'))
    pending = json.loads(PENDING_PATH.read_text(encoding='utf-8'))
    if not state.get('initialized') or state.get('intismeran_delivery_pending') or not pending.get('initialized'):
        raise RuntimeError('Intismeran prior receipt unresolved or checkpoint missing')
    digest = clinical_guard.report_digest(text)
    history = confirmed_message_history(state)
    if state.get('last_successful_message_sha256') == digest or digest in history:
        raise RuntimeError('Intismeran report already delivered; refusing duplicate POST')
    # Never overwrite receipt evidence with a stale pending checkpoint.
    pending_history = confirmed_message_history(pending)
    if any(key not in pending_history or pending_history[key] != value
           for key, value in history.items()):
        raise RuntimeError('Intismeran pending checkpoint would lose confirmed delivery history')
    # Existing workflow always persists this state after sender failure. No
    # seen keys are advanced by this local reservation. A hard runner crash
    # before GitHub persistence remains a limitation, not a confirmed send.
    reservation = {'status': 'delivery_unconfirmed', 'report_digest': digest,
                   'run_id': os.getenv('GITHUB_RUN_ID', ''),
                   'reserved_at_kst': dt.datetime.now(KST).isoformat(timespec='seconds'),
                   'bot_username': actual,
                   'chunk_count': len(chunks),
                   'acknowledged_ids': []}
    state['intismeran_delivery_pending'] = reservation
    atomic_json(STATE_PATH, state)
    ids: list[int] = []
    for chunk in chunks:
        payload = urllib.parse.urlencode({
            'chat_id': str(destination), 'text': render_html(chunk),
            'parse_mode': 'HTML', 'disable_web_page_preview': 'true',
        }).encode('utf-8')
        request = urllib.request.Request(f'https://api.telegram.org/bot{token}/sendMessage', data=payload, method='POST')
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                result = json.loads(response.read().decode('utf-8'))
            mid = clinical_guard.verified_message_id(result, destination)
        except Exception as exc:
            raise RuntimeError('Intismeran delivery_unconfirmed after POST: ' + type(exc).__name__) from None
        ids.append(mid)
        reservation['acknowledged_ids'] = list(ids)
        atomic_json(STATE_PATH, state)
    pending['last_successful_delivery_kst'] = dt.datetime.now(KST).isoformat(timespec='seconds')
    pending['telegram_message_ids'] = ids
    pending['recipient_verified'] = True
    pending['last_successful_message_sha256'] = digest
    pending['message_sha256'] = digest
    history[digest] = {"recipient_verified": True,
                       "confirmed_at_kst": pending['last_successful_delivery_kst'], "message_ids": list(ids)}
    pending['confirmed_message_history'] = history
    pending.pop('intismeran_delivery_pending', None)
    atomic_json(PENDING_PATH, pending)
    return ids


def main() -> int:
    CONFIRM_PATH.unlink(missing_ok=True)
    if len(sys.argv) != 2:
        print('usage: intismeran_structured_telegram_send.py REPORT_PATH', file=sys.stderr)
        return 2
    report = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8').strip()
    message = build_message(report)
    if not message:
        print('intismeran_structured_alert_skipped=true reason=original_body_not_verified')
        return 2
    ids = send_message(message)
    # The production wrapper performs the Korean guard immediately before
    # send_message. Preserve both the input report and the actual delivered
    # text fingerprints; the integrated runner checks both before promotion.
    pending = json.loads(PENDING_PATH.read_text(encoding='utf-8'))
    message_digest = pending.get('last_successful_message_sha256')
    if (pending.get('telegram_message_ids') != ids or pending.get('recipient_verified') is not True
            or not isinstance(message_digest, str) or not re.fullmatch(r'[0-9a-f]{64}', message_digest)):
        raise RuntimeError('Intismeran completed receipt/checkpoint mismatch')
    report_digest = clinical_guard.report_digest(report)
    event_keys = [clinical_guard.EVENT_005] if report.startswith(clinical_guard.REPORT_HEADER) else []
    pending['report_sha256'] = report_digest
    pending['message_sha256'] = message_digest
    pending['verified_event_keys'] = event_keys
    atomic_json(PENDING_PATH, pending)
    atomic_json(CONFIRM_PATH, {
        'status': 'confirmed',
        'confirmed_at_kst': dt.datetime.now(KST).isoformat(timespec='seconds'),
        'message_ids': ids,
        'recipient_verified': True,
        'report_sha256': report_digest,
        'message_sha256': message_digest,
        'verified_event_keys': event_keys,
    })
    print(f'intismeran_structured_delivery_confirmed=true chat_verified=true message_ids={ids}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

# Telegram route smoke trigger 2026-08-21

