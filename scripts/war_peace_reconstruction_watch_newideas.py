#!/usr/bin/env python3
import argparse
import datetime as dt
import hashlib
import re
import urllib.parse

import war_peace_reconstruction_watch_allies as prev

watch = prev.watch
runner = prev.runner
base = prev.base

SUMMIT_SENTINEL = '__TRUMP_ZELENSKY_SUMMIT_BING__'
SUMMIT_BACKFILL_SENTINEL = '__TRUMP_ZELENSKY_AXIOS_BACKFILL__'
UNCONDITIONAL_CEASEFIRE_SENTINEL = '__ZELENSKY_UNCONDITIONAL_CEASEFIRE__'
UNCONDITIONAL_CEASEFIRE_BACKFILL = '__ZELENSKY_UNCONDITIONAL_CEASEFIRE_BACKFILL__'

NEW_IDEA_QUERIES = [
    SUMMIT_SENTINEL,
    SUMMIT_BACKFILL_SENTINEL,
    UNCONDITIONAL_CEASEFIRE_SENTINEL,
    UNCONDITIONAL_CEASEFIRE_BACKFILL,
    '__fnnews_international_rss__',
    'site:reuters.com Kyiv preparing talks resume October senior Ukrainian official when:72h',
    'site:reuters.com (Ukraine OR Kyiv OR Budanov) October (trilateral OR "three-way" OR talks) (resume OR preparing) (Russia OR US OR U.S.) when:72h',
    'site:fnnews.com (우크라 OR 우크라이나 OR 키이우 OR 부다노우) (3자협상 OR 3자 협상 OR 3자회담 OR 3자 회담) (10월 OR October) (재개 OR 준비 OR 가능성) when:72h',
    '(Ukraine OR Kyiv OR Budanov OR 우크라이나 OR 우크라 OR 키이우 OR 부다노우) (October OR 10월) (trilateral talks OR "three-way talks" OR 3자협상 OR 3자 협상 OR 3자회담 OR 3자 회담 OR 종전 협상) (preparing OR "prepare to resume" OR resume OR 재개 OR 준비) when:72h',
    'site:reuters.com Zelenskiy ("decent ideas" OR "worthwhile ideas") (Witkoff OR Kushner OR "US envoys") "peace talks" when:24h',
    'site:reuters.com Witkoff Kushner Zelenskiy Kyiv ("new ideas" OR "new proposal" OR "new trilateral talks" OR "encouraged" OR "decent ideas" OR "worthwhile ideas") when:24h',
    'site:reuters.com (Kremlin OR Peskov) ("does not rule out" OR "not rule out" OR restart OR resume) (trilateral OR "peace talks") Ukraine US when:48h',
    'site:fnnews.com (크렘린궁 OR 페스코프) (3자협상 OR 3자 협상 OR 3자회담 OR 3자 회담) (재개 OR 가능성 OR "배제 안해") when:48h',
    '(Kremlin OR Peskov OR 크렘린궁 OR 페스코프) ("restart peace talks" OR "resume peace talks" OR "trilateral talks" OR 3자협상 OR 3자 회담) (Ukraine OR 우크라이나) when:48h',
    '(Zelenskiy OR Zelensky OR 젤렌스키) ("resume negotiations" OR "resume peace talks" OR "ready for talks" OR "willing to resume" OR 협상 재개 OR 종전 협상 재개) when:48h',
    '(Zelenskiy OR Zelensky OR 젤렌스키) ("decent ideas" OR "worthwhile ideas" OR 합리적인 제안 OR 괜찮은 아이디어) (Witkoff OR Kushner OR 미국 특사 OR 미 특사) when:24h',
    '(Zelenskiy OR Zelensky OR 젤렌스키) (Turkey OR UAE OR Switzerland OR 터키 OR UAE OR 스위스) (trilateral OR 3자 OR 삼자) (peace OR 평화 OR 종전) when:24h',
    '(Zelenskiy OR Zelensky OR 젤렌스키) (grain OR energy infrastructure OR prisoner exchange OR 곡물 OR 에너지 인프라 OR 포로 교환) (peace talks OR 평화 회담 OR 종전 협상) when:24h',
    'site:yna.co.kr 젤렌스키 (윗코프 OR 위트코프 OR 쿠슈너) (새 아이디어 OR 합리적인 제안 OR 새로운 아이디어 OR 돌파구 OR 종전안 OR 추가 회의) when:24h',
    '(젤렌스키 OR Zelenskiy OR Zelensky) (윗코프 OR 위트코프 OR Witkoff OR 쿠슈너 OR Kushner OR 미국 특사) (새 아이디어 OR 새로운 아이디어 OR new ideas OR decent ideas OR worthwhile ideas OR 종전안 OR 돌파구 OR 추가 협상) when:24h',
    'site:cbc.ca (Zelensky OR Zelenskiy) ("unconditional ceasefire" OR "without conditions") (diplomacy OR negotiations) when:1d',
    'site:president.gov.ua (Zelensky OR Zelenskiy) ("unconditional ceasefire" OR "ceasefire without conditions") when:2d',
    '(Zelensky OR Zelenskiy OR 젤렌스키) ("unconditional ceasefire" OR "without conditions" OR 무조건적 휴전 OR 조건 없는 휴전 OR 조건없이 휴전) (diplomacy OR negotiations OR 외교 OR 협상) when:1d',
    'site:axios.com (Trump Zelensky OR Trump Zelenskiy) (Tuesday OR "UN General Assembly" OR New York) meeting when:1d',
    'site:reuters.com (Trump Zelensky OR Trump Zelenskiy) (New York OR "UN General Assembly") (meet OR meeting OR agreed) when:1d',
    '(Trump OR 트럼프) (Zelensky OR Zelenskiy OR 젤렌스키) (Tuesday OR 화요일 OR New York OR 뉴욕 OR "UN General Assembly" OR 유엔총회) (meet OR meeting OR 회담 OR 만나기로 OR 예정) when:1d',
]
watch.QUERIES = NEW_IDEA_QUERIES + list(watch.QUERIES)

_prev_google_news = watch.google_news
_prev_score = watch.score_item
_prev_item_id = watch.item_id
_prev_build_alert = watch.build_alert


def _text(row):
    return ' '.join([
        row.get('title_ko', ''),
        row.get('title_original', ''),
        row.get('description', ''),
        ' '.join(row.get('signals_ko', [])),
        ' '.join(row.get('forced_tags', [])),
    ]).lower()


def _agenda_topics(row):
    """Require source text to connect each topic to negotiations."""
    source = "\n".join(str(row.get(k) or "") for k in
                       ("title_original", "description", "article_text"))
    sentences = re.split(r"(?<=[.!?。！？])\s+|[…\r\n;；]+", source.casefold())
    topics = (
        ("곡물 수송", r"grain (?:shipments?|exports?)|곡물\s*(?:수송|운송|수출)"),
        ("에너지 인프라", r"energy (?:infrastructure|facilit\w*)|에너지\s*(?:인프라|시설)"),
    )
    talk = r"협상|회담|\b(?:talks|negotiations)\b"
    relation = (r"의제|논의|포함|다루|협의|\b(?:agenda|discuss\w*|includ\w*|"
                r"cover\w*|address\w*|focus\w*)\b|"
                r"\b(?:talks|negotiations)\s+(?:on|about|over)\b")
    denied = (r"포함되지|논의하지|거론되지|의제.{0,12}(?:제외|아니|부인)|"
              r"\b(?:not|never)\s+(?:be\s+)?(?:includ\w*|discuss\w*|address\w*)\b|"
              r"\b(?:excluded|ruled out|denied)\b")
    return [label for label, topic in topics if any(
        len(sentence) <= 300 and re.search(topic, sentence) and
        re.search(talk, sentence) and re.search(relation, sentence) and
        not re.search(denied, sentence) for sentence in sentences)]


def _newidea_signals(row):
    # A generated summary is not source evidence for another event or actor.
    text = _text(dict(row, signals_ko=[]))
    signals, marks = [], []

    zelensky = any(k in text for k in ('zelensky','zelenskiy','젤렌스키','kyiv','키이우','키예프'))
    us_envoy = any(k in text for k in (
        'witkoff','윗코프','위트코프','kushner','쿠슈너',
        'us envoy','u.s. envoy','us envoys','u.s. envoys','미국 특사','미 특사',
    ))
    kremlin = any(k in text for k in ('kremlin','크렘린궁','크렘린','peskov','페스코프'))
    ukraine_side = any(k in text for k in (
        'ukraine','ukrainian','kyiv','키이우','키예프','우크라이나','우크라',
        'budanov','부다노우','head of the office of the president','대통령실 비서실장',
    ))
    trilateral = any(k in text for k in (
        'trilateral talks','trilateral meeting','trilateral negotiations',
        'three-way talks','three-way meeting','three-way negotiations',
        '3자 협상','3자협상','3자 회담','3자회담','삼자 협상','삼자 회담',
    ))
    restart = any(k in text for k in (
        'restart peace talks','restart talks','resume peace talks','resume talks','resume negotiations',
        'talks to resume','talks resume','does not rule out','not rule out','open to restarting','open to resuming',
        '협상 재개','회담 재개','재개 가능성','배제하지 않','배제 안해','열려 있',
    ))
    october = any(k in text for k in ('october','10월'))
    october_prepare = any(k in text for k in (
        'preparing for talks to resume','preparing for the resumption','preparing to resume','prepare to resume',
        'talks to resume in october','talks resume in october','kyiv preparing for talks to resume in october',
        '10월 재개 준비','10월 재개','10월 중 재개','재개를 준비','협상 재개를 준비','협상 준비 중',
    ))

    ua_context = zelensky and us_envoy

    unconditional = any(k in text for k in (
        'unconditional ceasefire','ceasefire without conditions','without conditions, just a ceasefire',
        'without conditions just a ceasefire','no conditions, just a ceasefire','no conditions just a ceasefire',
        '무조건적 휴전','조건 없는 휴전','조건없는 휴전','조건 없이 휴전','조건없이 휴전',
    ))
    diplomacy_ready = any(k in text for k in (
        'transition to diplomacy','move to diplomacy','shift to diplomacy','diplomatic track','diplomatic negotiations',
        'ceasefire and negotiations','ceasefire and talks','외교로 전환','외교 전환','외교적 해결','외교 트랙',
        '휴전과 협상','휴전 후 협상','협상으로 전환','외교 준비 완료',
    ))
    if zelensky and unconditional:
        signals.append('젤렌스키: 러시아가 동의하면 조건 없는 휴전 수용 — 기존 협상 재개 의사보다 한 단계 높은 공개 입장')
        marks.append('젤렌스키무조건휴전수용')
        if diplomacy_ready:
            signals.append('우크라이나는 휴전 뒤 외교·협상 단계로 전환할 준비가 됐다고 밝힘')
            marks.append('젤렌스키외교전환준비')


    if ukraine_side and october and (restart or october_prepare) and (
        trilateral
        or 'kyiv preparing for talks to resume in october' in text
        or '우크라 종전 3자 협상' in text
        or '우크라이나 종전 3자 협상' in text
    ):
        signals.append('우크라이나 대통령실 측: 러시아·미국과의 3자 종전협상을 10월 재개하는 방안을 준비 중')
        signals.append('정확한 회담 날짜·장소는 아직 확정되지 않음')
        marks.append('10월3자재개준비')

    if zelensky and any(k in text for k in (
        'ready to resume negotiations','ready for negotiations','willing to resume negotiations',
        'willing to resume talks','open to resuming talks','resume peace talks','resume negotiations',
        '종전 협상 재개 의사','종전협상 재개 의사','협상 재개 의사','협상 재개 준비',
        '평화 협상 재개','평화협상 재개','회담 재개 의사',
    )):
        signals.append('젤렌스키 측이 종전·평화 협상 재개 의사를 공개적으로 확인')
        marks.append('젤렌스키협상재개의사')

    if kremlin and trilateral and restart:
        signals.append('크렘린궁: 러시아·미국·우크라이나 3자 종전협상 재개 가능성을 배제하지 않음')
        marks.append('크렘린3자재개가능')

    if ua_context and any(k in text for k in (
        'decent ideas','worthwhile ideas','decent, worthwhile ideas',
        '합리적인 제안','합리적 제안','괜찮은 아이디어','검토할 가치가 있는','가치 있는 아이디어',
    )):
        signals.append('젤렌스키: 미국 특사들이 평화 회담을 위한 합리적·검토할 가치가 있는 제안을 제시')
        marks.append('합리적평화제안')

    if ua_context and any(k in text for k in ('new ideas','new idea','new proposal','진전된 새로운 아이디어','새 아이디어','새로운 아이디어','새로운 안')):
        signals.append('미국 특사단, 러시아·우크라이나 접촉 뒤 새 종전 아이디어를 제시')
        marks.append('새종전아이디어')

    if ua_context and any(k in text for k in ('very substantive','substantive and important','매우 실질적','실질적이고 중요한','중요한 논의')):
        signals.append('미·우 회담이 장시간 실질 협상 단계로 진행')
        marks.append('실질협상')

    if any(k in text for k in ('no breakthrough','no concrete breakthrough','돌파구 못 찾아','돌파구는 못','no breakthrough was reached')):
        signals.append('협상 재개에도 즉각적인 종전 돌파구는 아직 없음')
        marks.append('돌파구없음')

    if (ua_context or kremlin or zelensky) and any(k in text for k in (
        'new trilateral talks','trilateral talks','trilateral summit','3자 회담','삼자 회담',
        '새 회담','another meeting','회의를 또 열기로','다음 회의','prepare trilateral','preparing trilateral',
    )):
        signals.append('후속 3자 협상·회담이 실제 준비 단계로 이동하는지 확인')
        marks.append('3자회담준비')

    # 한 기사 안에서 우크라이나의 협상 재개 의사와 러시아의 3자 협상 개방이 함께 확인되면 단계 상승.
    if '젤렌스키협상재개의사' in marks and '크렘린3자재개가능' in marks:
        signals.append('협상 단계 상승: 우크라이나와 러시아 양측 모두 미국 중재 협상 재개 가능성을 열어둠')
        marks.append('양측협상의사확인')

    places = []
    for eng, ko in (('turkey','터키'),('uae','UAE'),('united arab emirates','UAE'),('switzerland','스위스')):
        if eng in text or ko.lower() in text:
            if ko not in places:
                places.append(ko)
    if places and any(k in text for k in ('trilateral','3자','삼자','summit','회담')):
        signals.append('차기 회담 후보지: ' + '·'.join(places))
        marks.append('회담후보지')

    agenda = _agenda_topics(row)
    if agenda:
        signals.append('후속 협상 실무 의제에 ' + '·'.join(agenda) + ' 포함')
        marks.append('실무의제')

    if any(k in text for k in ('prisoner exchange','prisoner exchanges','pow exchange','prisoners of war','포로 교환','포로교환')):
        signals.append('포로 교환 확대·가속도 후속 합의 가능성을 확인할 항목')
        marks.append('포로교환')

    trump = any(k in text for k in ('trump','donald trump','president trump','트럼프','도널드 트럼프'))
    trump_meeting = any(k in text for k in (
        'meet trump','meeting with trump','meet with president trump','trump will meet','set to meet','agreed to meet',
        '트럼프와 회동','트럼프 회동','트럼프와 만나','트럼프와 회담','회담 예정','만나기로 합의',
    ))
    tuesday = any(k in text for k in ('tuesday','화요일','9월 22일','september 22','sept. 22'))
    new_york_unga = any(k in text for k in (
        'new york','뉴욕','un general assembly','united nations general assembly','unga','유엔총회','유엔 총회'
    ))
    if zelensky and trump and trump_meeting and tuesday and new_york_unga:
        signals.append('Trump–Zelenskiy 정상회담이 화요일 뉴욕 유엔총회 계기로 일정화 — 종전 협상의 다음 고위급 촉발 요인')
        marks.append('트럼프젤렌스키화요일회담일정')
    elif zelensky and trump and trump_meeting and new_york_unga:
        signals.append('Trump–Zelenskiy 뉴욕 회동 합의·예정 — 정확한 시각 확정 여부를 후속 확인')
        marks.append('트럼프젤렌스키뉴욕회동합의')
    elif zelensky and trump and trump_meeting and any(k in text for k in (
        'meet trump','meeting with trump','meet with president trump','later in september','late september',
        '트럼프와 회동','트럼프 회동','9월 후반','9월 말',
    )):
        signals.append('젤렌스키의 9월 후반 Trump 회동이 다음 고위급 촉발 요인')
        marks.append('트럼프후속회동')

    if any(k in text for k in ('winter air defence','winter air defense','air defence package','air defense package','겨울 방공','방공 지원 패키지')):
        signals.append('평화 협상과 별개로 겨울철 방공 지원 패키지도 병행 논의')
        marks.append('겨울방공지원')

    if any(k in text for k in ('war could continue until winter','전쟁 겨울까지','겨울까지 전쟁')):
        signals.append('젤렌스키는 조기 종전에 여전히 신중 — 전쟁이 겨울까지 이어질 가능성 언급')
        marks.append('조기종전신중')

    return list(dict.fromkeys(signals)), sorted(set(marks))


def _unconditional_ceasefire_bing():
    """CBC 직접 색인이 늦어도 젤렌스키의 무조건 휴전·외교 전환 발언을 보조 검색으로 포착한다."""
    queries = (
        '"Zelensky" "unconditional ceasefire" diplomacy CBC',
        '"If the Russians are ready for a ceasefire" Zelensky',
        '"without conditions, just a ceasefire and negotiations" Zelensky',
        '젤렌스키 무조건적 휴전 외교 준비 CBC',
    )
    rows, seen, errors = [], set(), []
    for query in queries:
        try:
            url = 'https://www.bing.com/news/search?format=rss&q=' + urllib.parse.quote(query)
            root = watch.ET.fromstring(watch.req(url, 12))
        except Exception as e:
            errors.append(f'unconditional-bing: {type(e).__name__}')
            continue
        for item in root.findall('./channel/item')[:20]:
            title = watch.clean(item.findtext('title'))
            link = watch.clean(item.findtext('link'))
            pub = watch.clean(item.findtext('pubDate'))
            desc = watch.clean(item.findtext('description'))
            blob = f'{title} {desc}'.lower()
            if not any(k in blob for k in ('zelensky','zelenskiy','젤렌스키')):
                continue
            if not any(k in blob for k in (
                'unconditional ceasefire','without conditions','ceasefire without conditions',
                '무조건적 휴전','조건 없는 휴전','조건없이 휴전','조건 없이 휴전'
            )):
                continue
            try:
                p = urllib.parse.urlparse(link)
                if 'bing.com' in p.netloc.lower():
                    direct = (urllib.parse.parse_qs(p.query).get('url') or [''])[0]
                    if direct.startswith(('http://','https://')):
                        link = direct
            except Exception:
                pass
            key=(title.lower(),link)
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                'title': title,
                'title_original': title,
                'link': link,
                'published': pub,
                'source': 'Bing News',
                'description': desc,
                'feed': '무조건 휴전 Bing 보조검색',
            })
    return rows, '; '.join(errors) if errors else None


def _unconditional_ceasefire_backfill():
    """2026-09-21 CBC 인터뷰 누락 복구용. 9월 23일 이후 자동 비활성화."""
    today = dt.datetime.now(watch.KST).date()
    if today > dt.date(2026, 9, 23):
        return [], None
    return [{
        'title': 'Ukraine ready for unconditional ceasefire with Russia and transition to diplomacy – Zelenskyy',
        'title_original': 'Ukraine ready for unconditional ceasefire with Russia and transition to diplomacy – Zelenskyy',
        'link': 'https://censor.net/en/news/4024553/ukraine-ready-for-unconditional-ceasefire-with-russia',
        'published': '',
        'source': 'Censor.NET · CBC News 인용',
        'description': 'Zelenskyy said in an interview with CBC News that if Russia is ready for a ceasefire, Ukraine is ready without conditions, just a ceasefire and negotiations, and to move the situation to the diplomatic track.',
        'article_text': 'Ukraine is ready for an unconditional ceasefire and transition to diplomacy if Russia agrees: without conditions, just a ceasefire and negotiations.',
        'feed': '검증된 CBC 인터뷰 누락 복구',
        'deep_signal': True,
    }], None


def _summit_backfill():
    """2026-09-22 Trump–Zelenskiy UNGA 회담 누락 복구용. 일정이 지나면 자동 비활성화."""
    today = dt.datetime.now(watch.KST).date()
    if today > dt.date(2026, 9, 22):
        return [], None
    return [{
        'title': 'Trump to meet with Zelensky as Russia-Ukraine attacks intensify',
        'title_original': 'Trump to meet with Zelensky as Russia-Ukraine attacks intensify',
        'link': 'https://www.axios.com/2026/09/20/trump-zelensky-meeting-russia-ukraine-war-talks',
        'published': '',
        'source': 'Axios',
        'description': 'President Donald Trump and Ukrainian President Volodymyr Zelensky are set to meet Tuesday in New York on the sidelines of the UN General Assembly.',
        'article_text': 'Axios reports Trump and Zelensky are set to meet Tuesday in New York on the sidelines of the UN General Assembly.',
        'feed': '검증된 Axios 일정 누락 복구',
        'deep_signal': True,
    }], None


def _summit_bing_rss():
    """정상회담 날짜·장소가 Google News/Axios RSS에 늦게 잡히는 경우 Bing News RSS로 보완한다."""
    queries = (
        '"Trump" "Zelensky" Tuesday "New York" "UN General Assembly"',
        '"Trump to meet with Zelensky" Tuesday Axios',
        '"Zelenskiy" Trump "New York" "UN General Assembly" meet',
        '트럼프 젤렌스키 화요일 뉴욕 유엔총회 회담',
    )
    rows = []
    seen = set()
    errors = []
    for query in queries:
        try:
            url = 'https://www.bing.com/news/search?format=rss&q=' + urllib.parse.quote(query)
            root = watch.ET.fromstring(watch.req(url, 12))
        except Exception as e:
            errors.append(f'summit-bing: {type(e).__name__}')
            continue
        for item in root.findall('./channel/item')[:20]:
            title = watch.clean(item.findtext('title'))
            link = watch.clean(item.findtext('link'))
            pub = watch.clean(item.findtext('pubDate'))
            desc = watch.clean(item.findtext('description'))
            blob = f'{title} {desc}'.lower()
            if not (('trump' in blob or '트럼프' in blob) and any(k in blob for k in ('zelensky','zelenskiy','젤렌스키'))):
                continue
            if not any(k in blob for k in ('meet','meeting','agreed to meet','set to meet','회담','만나기로','예정')):
                continue
            try:
                p = urllib.parse.urlparse(link)
                if 'bing.com' in p.netloc.lower():
                    direct = (urllib.parse.parse_qs(p.query).get('url') or [''])[0]
                    if direct.startswith(('http://','https://')):
                        link = direct
            except Exception:
                pass
            key = (title.lower(), link)
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                'title': title,
                'title_original': title,
                'link': link,
                'published': pub,
                'source': 'Bing News',
                'description': desc,
                'feed': '정상회담 Bing 보조검색',
            })
    return rows, '; '.join(errors) if errors else None


def _fnnews_international_rss():
    url = 'https://www.fnnews.com/rss/r20/fn_realnews_international.xml'
    try:
        root = watch.ET.fromstring(watch.req(url, 20))
    except Exception as e:
        return [], f'fnnews-rss: {type(e).__name__}'
    rows = []
    crisis_terms = (
        '우크라','러시아','이란','호르무즈','이스라엘','가자','중동',
        'ukraine','russia','iran','hormuz','israel','gaza',
    )
    event_terms = (
        '종전','휴전','평화','협상','회담','공습','공격','전쟁','재건','제재',
        'peace','ceasefire','talks','negotiation','summit','strike','attack','war','reconstruction','sanction',
    )
    for item in root.findall('./channel/item')[:120]:
        title = watch.clean(item.findtext('title'))
        link = watch.clean(item.findtext('link'))
        pub = watch.clean(item.findtext('pubDate'))
        desc = watch.clean(item.findtext('description'))
        blob = f'{title} {desc}'.lower()
        if not (any(k in blob for k in crisis_terms) and any(k in blob for k in event_terms)):
            continue
        rows.append({
            'title': title,
            'title_original': title,
            'link': link,
            'published': pub,
            'source': '파이낸셜뉴스',
            'description': desc,
        })
    return rows, None


def newidea_google_news(query):
    if query == UNCONDITIONAL_CEASEFIRE_BACKFILL:
        rows, err = _unconditional_ceasefire_backfill()
    elif query == UNCONDITIONAL_CEASEFIRE_SENTINEL:
        rows, err = _unconditional_ceasefire_bing()
    elif query == SUMMIT_BACKFILL_SENTINEL:
        rows, err = _summit_backfill()
    elif query == SUMMIT_SENTINEL:
        rows, err = _summit_bing_rss()
    elif query == '__fnnews_international_rss__':
        rows, err = _fnnews_international_rss()
    else:
        rows, err = _prev_google_news(query)
    for row in rows:
        signals, marks = _newidea_signals(row)
        if not marks:
            continue
        row['signals_ko'] = list(dict.fromkeys(signals + list(row.get('signals_ko', []))))
        row['newidea_marks'] = marks
        row['forced_tags'] = list(dict.fromkeys(list(row.get('forced_tags', [])) + ['종전·협상','협상내용','휴전·평화']))
        row['deep_signal'] = True
    return rows, err


watch.google_news = newidea_google_news


def newidea_score_item(x, now):
    score, tags = _prev_score(x, now)
    signals, marks = _newidea_signals(x)
    if marks:
        if '젤렌스키무조건휴전수용' in marks and '젤렌스키외교전환준비' in marks:
            score += 92
        elif '젤렌스키무조건휴전수용' in marks:
            score += 86
        elif '양측협상의사확인' in marks:
            score += 72
        elif '10월3자재개준비' in marks:
            score += 66
        elif '크렘린3자재개가능' in marks:
            score += 58
        elif '젤렌스키협상재개의사' in marks:
            score += 54
        elif '합리적평화제안' in marks:
            score += 50
        elif '새종전아이디어' in marks:
            score += 36
        else:
            score += 20
        if '3자회담준비' in marks:
            score += 16
        if '실무의제' in marks:
            score += 10
        if '포로교환' in marks:
            score += 8
        if '트럼프젤렌스키화요일회담일정' in marks:
            score += 72
        elif '트럼프젤렌스키뉴욕회동합의' in marks:
            score += 58
        elif '트럼프후속회동' in marks:
            score += 8
        if '돌파구없음' in marks:
            score += 8
        src = (x.get('source') or '').lower()
        if any(k in src for k in ('reuters','axios','president of ukraine','president.gov.ua','whitehouse','kremlin','크렘린','연합뉴스','yonhap','뉴스1','news1','파이낸셜뉴스','fnnews')):
            score += 10
        tags = sorted(set(tags + ['종전·협상','협상내용','휴전·평화']))
        x['newidea_marks'] = marks
        if signals:
            x['signals_ko'] = list(dict.fromkeys(signals + list(x.get('signals_ko', []))))
            x['deep_signal'] = True
    return score, tags


watch.score_item = newidea_score_item


def newidea_item_id(x):
    base_id = _prev_item_id(x)
    _, marks = _newidea_signals(x)
    if not marks:
        return base_id
    # 제안→우크라이나 재개의사→러시아 3자협상 개방→양측 확인 순으로 단계가 높아지면 후속 알림 허용.
    important = [m for m in marks if m in (
        '합리적평화제안','새종전아이디어','젤렌스키무조건휴전수용','젤렌스키외교전환준비','젤렌스키협상재개의사','크렘린3자재개가능','양측협상의사확인',
        '10월3자재개준비','3자회담준비','회담후보지','실무의제','포로교환','트럼프젤렌스키화요일회담일정','트럼프젤렌스키뉴욕회동합의','트럼프후속회동','겨울방공지원','돌파구없음','조기종전신중',
    )]
    key = base_id + '|newideas-v3|' + '|'.join(important)
    return hashlib.sha256(key.encode('utf-8')).hexdigest()[:20]


watch.item_id = newidea_item_id


def _inject_newideas(text, items):
    marks = set()
    for x in items:
        _, m = _newidea_signals(x)
        marks.update(m)
    if not marks:
        return text

    rows = []
    if '젤렌스키무조건휴전수용' in marks:
        rows.append('- <b>무조건적 휴전:</b> 젤렌스키가 러시아가 동의하면 조건 없는 휴전을 수용할 준비가 됐다고 공개 확인')
        if '젤렌스키외교전환준비' in marks:
            rows.append('- <b>외교 전환:</b> 휴전 뒤 외교·협상 단계로 즉시 이동할 준비가 됐다고 밝힘')
    if '양측협상의사확인' in marks or ('젤렌스키협상재개의사' in marks and '크렘린3자재개가능' in marks):
        rows.append('- <b>단계 상승:</b> 우크라이나와 러시아 양측 모두 미국 중재 협상 재개 가능성을 열어둠')
    else:
        if '젤렌스키협상재개의사' in marks:
            rows.append('- <b>우크라이나:</b> 젤렌스키 측이 종전·평화 협상 재개 의사를 확인')
        if '크렘린3자재개가능' in marks:
            rows.append('- <b>러시아:</b> 크렘린궁이 러·미·우 3자 협상 재개 가능성을 배제하지 않음')
    if '합리적평화제안' in marks:
        rows.append('- <b>제안:</b> 젤렌스키가 미국 특사단의 평화회담 아이디어를 합리적·검토할 가치가 있다고 평가')
    elif '새종전아이디어' in marks:
        rows.append('- <b>제안:</b> 미국 특사단이 새 종전 아이디어를 제시')
    if '10월3자재개준비' in marks:
        rows.append('- <b>시간표:</b> 우크라이나 대통령실 측이 미·러·우 3자 종전협상 10월 재개를 준비 중 — 정확한 날짜·장소는 아직 미확정')
    if '3자회담준비' in marks:
        rows.append('- <b>현재 단계:</b> 후속 3자 협상 준비 가능성 — 개최 확정·합의 문안은 아직 별개')
    if '회담후보지' in marks:
        rows.append('- <b>후보지:</b> 터키·UAE·스위스 등 실제 개최지 확정 여부 확인')
    if '실무의제' in marks:
        rows.append('- <b>의제:</b> 곡물 수송·에너지 인프라 등 실무 합의 가능성 확인')
    if '포로교환' in marks:
        rows.append('- <b>인도주의:</b> 포로 교환 확대·가속 여부 확인')
    if '트럼프젤렌스키화요일회담일정' in marks:
        rows.append('- <b>정상회담:</b> Trump–Zelenskiy, 화요일 뉴욕 유엔총회 계기로 회담 예정 — 날짜가 잡힌 고위급 촉발 요인')
    elif '트럼프젤렌스키뉴욕회동합의' in marks:
        rows.append('- <b>정상회담:</b> Trump–Zelenskiy 뉴욕 회동 합의·예정 — 정확한 시각·의제 확정 여부 확인')
    elif '트럼프후속회동' in marks:
        rows.append('- <b>다음:</b> 9월 후반 Zelenskiy–Trump 회동이 다음 고위급 촉발 요인')
    if '돌파구없음' in marks:
        rows.append('- <b>제약:</b> 즉각적인 종전 돌파구는 아직 확인되지 않음')

    marker = '<b>투자 판정</b>\n'
    pos = text.find(marker)
    if pos != -1:
        insert = pos + len(marker)
        return text[:insert] + '\n'.join(rows[:8]) + '\n' + text[insert:]
    return text


def newidea_build_alert(items, markets, now):
    text = _prev_build_alert(items, markets, now)
    return _inject_newideas(text, items).strip()[:4000] + '\n'


watch.build_alert = newidea_build_alert


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--finalize', action='store_true')
    ap.add_argument('--telegram-test', action='store_true')
    args = ap.parse_args()
    if args.finalize:
        watch.finalize(); return
    if args.telegram_test:
        base._write_inline_test()
    else:
        watch.run(test=False)
    runner.verify_alert(test_mode=False)


if __name__ == '__main__':
    main()
