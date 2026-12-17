from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request

UA = 'Mozilla/5.0 (compatible; BioKoreanGuard/1.0)'

# 제품명·회사명·임상명·규제 약어·종목코드처럼 번역하면 식별성이 깨지는 항목만 보존한다.
ALLOWED_IDENTIFIERS = (
    'Enhertu', 'Jemperli', 'dostarlimab', 'trastuzumab deruxtecan', 'pertuzumab',
    'Intismeran', 'Intismeran autogene', 'pembrolizumab', 'berahyaluronidase alfa',
    'KEYTRUDA', 'QLEX', 'ALT-B4', 'Hybrozyme', 'Padcev', 'KEYNOTE-B15', 'EV-304',
    'MIBC', 'EP622', 'MDASE', 'Halozyme', 'MSD', 'GSK', 'Merck', 'Moderna', 'MRK',
    'AstraZeneca', 'Daiichi Sankyo', 'Tesaro', 'FDA', 'EMA', 'EU', 'EC', 'PDUFA',
    'CHMP', 'Project Orbis', 'ClinicalTrials.gov', 'DESTINY-Breast09', 'DESTINY-Breast05',
    'AZUR-1', 'AZUR-2', 'AZUR-4', 'DOMENICA', 'JADE', 'SAPPHIRE',
    'INTerpath-001', 'INTerpath-002', 'INTerpath-004', 'INTerpath-005',
    'INTerpath-009', 'INTerpath-011', 'INTerpath-012', 'INTerpath-013', 'INTerpath-014',
    'KEYNOTE-942', 'HER2', 'dMMR', 'MSI-H', 'sBLA', 'RFS', 'DMFS', 'OS', 'HR', 'PFS',
    'ORR', 'cCR12', 'mRNA', 'SC', 'IV', 'THP', 'WAC', 'QoQ', 'YoY', 'USD', 'KRW',
    'ESMO', 'Bing', 'Google', 'CMS-4215-F', 'CMS', 'Alteogen',
    # Oncology clinical stage identifiers must not be mistaken for untranslated English.
    'IA', 'IB', 'IC', 'II', 'IIA', 'IIB', 'IIC', 'III', 'IIIA', 'IIIB',
    'IIIC', 'IIID', 'IVA', 'IVB', 'IVC',
    # optogenetics_translation_watch의 실제 회사·제품·임상 식별자만 허용한다.
    # RTx 같은 접두어나 임의의 대문자 단어를 포괄적으로 허용하지 않는다.
    'Ray Therapeutics', 'Nanoscope Therapeutics', 'GenSight Biologics',
    'Bionic Sight', 'Augelux Therapeutics', 'Restore Vision',
    'MapLight Therapeutics', 'MapLight', 'MPLT', 'Bruker', 'Inscopix',
    'MOGENRY', 'MCO-010', 'RTx-015', 'RTx-021', 'GS030', 'BS01', 'ZM-02', 'RV-001',
    'RTx-021/AURORA', 'MCO-010 RESTORE', 'MCO-010 STARLIGHT', 'ZM-02/MOON', 'ZM-02/PRISM',
    'ML-007C-MA', 'ML-004', 'ML-009', 'ML-055', 'ML-021', 'VISTA', 'ZEPHYR-2',
    'BLA', 'IND', 'CRL', 'PMDA', 'RMAT', 'PRIME', 'EOP2', 'NDA', 'CMC', 'cGMP',
    'CNS', 'BCI', 'DBS', 'RSS', 'jRCT',
)

COMMON_REPLACEMENTS = (
    (r'\bECB\b', '유럽중앙은행'),
    # Single-character geographic shorthand in Korean financial headlines.
    (r'(?<![一-龯])美(?![一-龯])', '미국'),
    (r'(?<![一-龯])日(?![一-龯])', '일본'),
    (r'(?<![一-龯])中(?![一-龯])', '중국'),
    (r'(?<![一-龯])韓(?![一-龯])', '한국'),
    (r'(?<![一-龯])英(?![一-龯])', '영국'),
    # 검색 플랫폼의 고유명만 보존하고, 설명어 News/Web/Congress는 한국어로 표시한다.
    (r'\bBing\s+News\b', 'Bing 뉴스'),
    (r'\bGoogle\s+News\b', 'Google 뉴스'),
    (r'\bBing\s+Web\b', 'Bing 웹'),
    (r'\bESMO\s+Congress\b', 'ESMO 학회'),
    (r'\boptogenetics\b', '광유전학'),
    (r'\bopsin\b', '옵신'),
    (r'\bFast Track\b', '신속심사'),
    (r'\bNational Priority Voucher program\b', '국가 우선 바우처 프로그램'),
    (r'\bNational Priority Voucher\b', '국가 우선 바우처'),
    (r'\bCommissioner[’\']s National Priority Voucher\b', '미국 FDA 국가 우선 바우처'),
    (r'\brecurrence[- ]free survival\b', '재발 없는 생존기간'),
    (r'\bdistant metastasis[- ]free survival\b', '원격전이 없는 생존기간'),
    (r'\bprogression[- ]free survival\b', '무진행 생존기간'),
    (r'\boverall survival\b', '전체생존기간'),
    (r'\bobjective response rate\b', '객관적 반응률'),
    (r'\bhazard ratio\b', '위험비'),
    (r'\bclinical complete response\b', '임상적 완전반응'),
    (r'\bpriority review\b', '우선 검토'),
    (r'\bprimary endpoint(?:s)?\b', '1차 평가변수'),
    (r'\bmet endpoints?\b', '평가변수 달성'),
    (r'\bphase\s*iii\b', '3상'),
    (r'\bphase\s*3\b', '3상'),
    (r'\bphase\s*ii\b', '2상'),
    (r'\bphase\s*2\b', '2상'),
    (r'\bfirst[- ]line\b', '1차 치료'),
    (r'\bsecond[- ]line\b', '2차 치료'),
    (r'\bsubcutaneous\b', '피하주사'),
    (r'\bintravenous\b', '정맥주사'),
    (r'\bgross sales\b', '총판매액'),
    (r'\bconversion rate\b', '전환율'),
    (r'\badoption rate\b', '채택률'),
    (r'\badoption\b', '채택'),
    (r'\buptake\b', '채택 확대'),
    (r'\bsafety profile\b', '안전성 프로파일'),
    (r'\bregulatory submission(?:s)?\b', '허가 신청'),
    (r'\bapproval\b', '승인'),
    (r'\bapproved\b', '승인'),
    (r'\btrial\b', '임상'),
    (r'\bstudy\b', '임상'),
    (r'\bresults?\b', '결과'),
    (r'\bendpoints?\b', '평가변수'),
    (r'\bpatients?\b', '환자'),
    (r'\bsales\b', '판매'),
    (r'\brevenue\b', '매출'),
    (r'\bmonths?\b', '개월'),
    (r'\bcompared to\b', '대비'),
    (r'\bversus\b', '대비'),
)


def apply_common_replacements(text: str) -> str:
    out = text
    for pattern, replacement in COMMON_REPLACEMENTS:
        out = re.sub(pattern, replacement, out, flags=re.I)
    return out


def identifier_pattern(identifier: str) -> re.Pattern[str]:
    # ASCII 경계는 한글 조사 앞에서는 식별자를 허용하지만 영어 단어 내부는
    # 허용하지 않는다. 예: FDA가 보존되고 cost 안의 OS는 제거되지 않는다.
    return re.compile(r'(?<![A-Za-z0-9_])' + re.escape(identifier) + r'(?![A-Za-z0-9_])', re.I)


def protect_identifiers(text: str) -> tuple[str, dict[str, str]]:
    protected = text
    mapping: dict[str, str] = {}
    for index, identifier in enumerate(sorted(ALLOWED_IDENTIFIERS, key=len, reverse=True)):
        pattern = identifier_pattern(identifier)
        if not pattern.search(protected):
            continue
        marker = f'【고유명{index}】'
        match = pattern.search(protected)
        if not match:
            continue
        mapping[marker] = match.group(0)
        protected = pattern.sub(marker, protected)
    return protected, mapping


_MARKER_RE = re.compile(r'【\s*고유명\s*\d+\s*】')


def restore_identifiers(text: str, mapping: dict[str, str]) -> str:
    out = text
    for marker, value in mapping.items():
        index = re.search(r'\d+', marker)
        if not index:
            raise RuntimeError('고유명 보존 표식 형식 오류')
        pattern = r'【\s*고유명\s*' + index.group(0) + r'\s*】'
        out = re.sub(pattern, lambda _: value, out)
    if _MARKER_RE.search(out):
        raise RuntimeError('고유명 보존 표식 복원 실패 — Telegram 발송 차단')
    return out


def translate_to_korean(text: str) -> str:
    if not text.strip():
        return text
    pair = 'ja|ko' if re.search(r'[ぁ-んァ-ン]', text) else 'en|ko'
    protected, mapping = protect_identifiers(text)
    query = urllib.parse.urlencode({'q': protected[:480], 'langpair': pair, 'mt': '1'})
    req = urllib.request.Request(
        f'https://api.mymemory.translated.net/get?{query}',
        headers={'User-Agent': UA},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            payload = json.loads(response.read().decode('utf-8', errors='replace'))
        candidate = html.unescape(str((payload.get('responseData') or {}).get('translatedText') or '')).strip()
    except Exception as exc:
        raise RuntimeError(f'한국어 자동번역 실패: {type(exc).__name__}') from exc
    if not candidate or len(re.findall(r'[가-힣]', candidate)) < 2:
        raise RuntimeError('한국어 자동번역 결과가 비어 있거나 불완전함')
    return restore_identifiers(candidate, mapping)


def scrub_identifiers(text: str) -> str:
    out = text
    for identifier in sorted(ALLOWED_IDENTIFIERS, key=len, reverse=True):
        out = identifier_pattern(identifier).sub('', out)
    out = re.sub(r'https?://\S+', '', out)
    out = re.sub(r'\bNCT\d+\b', '', out, flags=re.I)
    return out


def general_english_words(text: str) -> list[str]:
    scrub = scrub_identifiers(text)
    return re.findall(r'\b[A-Za-z]{3,}\b', scrub)


def has_japanese(text: str) -> bool:
    # Kanji/Hanja alone does not identify Japanese. Japanese kana does.
    return bool(re.search(r'[ぁ-んァ-ン]', text))


def untranslated_hanja(text: str) -> list[str]:
    return sorted(set(re.findall(r'[一-龯]', text)))


def translate_line(line: str) -> str:
    stripped = line.strip()
    if not stripped:
        return line
    # URL 자체와 클릭 링크 목적지는 번역하지 않는다.
    if stripped.startswith('- 원문:') or '원문 뉴스보기' in stripped or re.fullmatch(r'https?://\S+', stripped):
        return line

    converted = apply_common_replacements(line)
    if has_japanese(converted) or untranslated_hanja(converted) or len(general_english_words(converted)) >= 2:
        converted = translate_to_korean(converted)
        converted = apply_common_replacements(converted)

    leftover = general_english_words(converted)
    kana = has_japanese(converted)
    hanja = untranslated_hanja(converted)
    if _MARKER_RE.search(converted):
        raise RuntimeError('고유명 보존 표식 복원 실패 — Telegram 발송 차단')
    if kana or hanja or len(leftover) >= 2:
        reasons = leftover[:8]
        if kana:
            reasons.append('일본어 가나')
        if hanja:
            reasons.append('번역되지 않은 한자: ' + ''.join(hanja[:8]))
        raise RuntimeError(
            '한국어 송출 검증 실패 — ' + ', '.join(reasons)
        )
    return converted


def ensure_korean_text(text: str) -> str:
    return '\n'.join(translate_line(line) for line in text.splitlines())


def main() -> int:
    import pathlib
    import sys

    if len(sys.argv) != 2:
        print('usage: bio_korean_guard.py FILE', file=sys.stderr)
        return 2
    path = pathlib.Path(sys.argv[1])
    original = path.read_text(encoding='utf-8')
    converted = ensure_korean_text(original)
    path.write_text(converted, encoding='utf-8')
    print('bio_korean_guard=ok')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())


