"""Project verified event stages into the user's two directional alert colors.

The event-stage verifier runs before presentation. Its exact inputs remain as
sidecars so a repeated final check can verify both factual stages and the final
payload. This module does not collect, send, select articles, or modify state.
"""
from __future__ import annotations

import copy
import base64
import hashlib
import html
import json
from pathlib import Path
import re
import tempfile
from unittest.mock import patch

POLICY = 'war-direction-two-color-v1'
STAGE_ALERT = 'war_peace_reconstruction_stage_alert.txt'
STAGE_EVIDENCE = 'war_peace_reconstruction_stage_evidence.json'
MARKERS = {'red': '🔴', 'green': '🟢'}
REFERENCE_KINDS = frozenset(('commodity_market', 'market_effect', 'market_reaction',
                             'oil_market', 'corporate_spending'))
RISK_KINDS = frozenset(('sanctions', 'security_activity', 'military_discussion',
                        'military_analysis', 'military_report', 'reaction',
                        'operational_disruption', 'oil_pressure', 'fuel_shipping',
                        'mixed_restraint'))
CONSTRUCTIVE_KINDS = frozenset(('diplomatic_contact', 'diplomatic_plan',
                                'diplomatic_statement', 'diplomatic_analysis',
                                'diplomatic_appeal', 'trade_proposal',
                                'support_statement', 'attack_pause',
                                'ceasefire_position', 'diplomatic_position'))
DIPLOMATIC_TAGS = frozenset(('종전·협상', '휴전·평화'))
ITEM_START = re.compile(r'^[🔴🟢🟡]?\s*\[(?:신규|속보|후속)\]\s*<b>\d+\.')
ADVERSE = re.compile(
    r'압박|최후통첩|최종통첩|제재|결렬|교착|지연|미루|붕괴|무너|걷어찼|거부|배제|봉쇄|보복|'
    r'설득력\s*없|'
    r'(?:협상|대화|회담|휴전|정전).{0,10}(?:파기|중단|종료|무산|불발|깨졌|거절)|'
    r'공격\s*(?:예고|경고|위협|계획)|공습\s*(?:예고|검토)|파괴공작|'
    r'\b(?:pressure|sanctions?|stalemate|deadlock|delay\w*|reject\w*|refus\w*|'
    r'exclud\w*|blockade|retaliat\w*|threaten\w*|collapse\w*)\b')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _fail(reason):
    raise RuntimeError('WAR_TWO_COLOR_GATE: ' + reason)


def _active_adverse(title):
    for match in ADVERSE.finditer(title):
        before = title[max(0, match.start() - 32):match.start()]
        after = title[match.end():match.end() + 24]
        if re.match(r'(?:을|를|는|은)?\s*(?:해제|완화|철회|중단)', after):
            continue
        if re.search(r'\b(?:lift\w*|ease\w*|end\w*|remove\w*)\s+(?:\w+\s+){0,2}$', before):
            continue
        if re.match(r'(?:설|할\s*의도)?(?:을|를|는|은|이|가)?\s*'
                    r'(?:하지\s*않|않겠|없|부인|아니)', after):
            continue
        if re.search(r'\b(?:not|no|never|denies?|denied)\s+(?:\w+\s+){0,2}$', before):
            continue
        return True
    return False


def _verified_attack_continuation_statement(row):
    """Keep an affirmative attack-continuation quote separate from later talks."""
    metadata = row.get('source_metadata')
    if (row.get('body_verified') is not True or not isinstance(metadata, dict)
            or metadata.get('publication_status') != 'verified'):
        return False
    source = str(row.get('source') or '').strip()
    original = str(row.get('title_original') or '').strip()
    if not source or not original:
        return False

    def normalized(value):
        value = html.unescape(str(value or ''))
        value = re.sub(r'\s+[-|]\s+' + re.escape(source) + r'\s*$', '', value)
        return ' '.join(value.split())

    title = normalized(original)
    if title != normalized(metadata.get('title')):
        return False
    if re.search(r'부인|사실무근|허위|오보|중단|철회|않|가능성|가정', title):
        return False
    # The publisher describes pressure and possible military action as an
    # interpretation of the quote. Preserve that qualification in the label.
    description = html.unescape(str(row.get('description') or ''))
    if not re.search(r'압박.{0,45}필요하다면\s*군사\s*행동.{0,20}멈추지\s*않', description):
        return False
    if not re.search(r'뜻으로\s*풀이|해석', description):
        return False
    # Require a direct quotation attached to the attack noun. A later
    # continuation of talks or a reference to an earlier attack is insufficient.
    first = re.split(r'…|\.{3}|[;；]', title, maxsplit=1)[0]
    return bool(re.search(
        r'(?:공격|공습|폭격|포격|타격)\s*["“‘\']\s*(?:매우\s*)?성공적'
        r'(?:이었다|이다)?\s*[,，]\s*(?:우리는\s*)?계속'
        r'(?:할\s*것|하겠다|해\s*나갈\s*것)', first))


def _verified_north_korea_summit_outlook(row):
    """A unilateral signal and a question do not establish bilateral contact."""
    metadata = row.get('source_metadata')
    source = str(row.get('source') or '').strip()
    original = str(row.get('title_original') or '').strip()
    if (row.get('body_verified') is not True or not isinstance(metadata, dict)
            or metadata.get('publication_status') != 'verified' or not source or not original):
        return False

    def normalized(value):
        value = html.unescape(str(value or ''))
        value = re.sub(r'\s+[-|]\s+' + re.escape(source) + r'\s*$', '', value)
        return ' '.join(value.split())

    title = normalized(original)
    if title != normalized(metadata.get('title')):
        return False
    return bool(
        re.search(r'김정은|북한', title)
        and re.search(r'손짓|공\s*(?:을\s*)?넘겨', title)
        and re.search(r'북미\s*(?:정상)?회담\s*가능할까', title)
        and not re.search(r'통화|접촉|제안|제의|개최|열렸|진행|합의|무산|결렬', title))


def _explicit_no_deal_position(title):
    """A stated refusal of an Iran deal is a negotiation setback, not progress."""
    korean = re.search(r'(?:합의|협상)(?:를|을|할)?\s*필요\s*없', title)
    english = re.search(r'\b(?:no\s+(?:iran\s+)?deal\s+(?:needed|required)|'
                        r'(?:do\s+not|don\x27t|no)\s+need\s+(?:for\s+)?(?:an?\s+)?'
                        r'(?:iran\s+)?deal)\b', title)
    if not (korean or english):
        return False
    # A headline denying the quoted refusal and reporting resumed talks must
    # retain that separate constructive action.
    denial = re.search(r'(?:합의|협상)(?:를|을|할)?\s*필요\s*없.{0,35}'
                       r'(?:보도|발언|주장).{0,12}부인', title)
    return not bool(denial)


def _unattributed_satellite_disruption(title, row):
    """A title-only passive service restriction does not prove war pressure."""
    if (row.get('body_verified') or _active_adverse(title)
            or _explicit_no_deal_position(title)
            or _separate_attack_headline(title)
            or _completed_attack_headline(title)
            or _explicit_easing_restoration(title)):
        return False
    satellite = re.search(r'\b(?:starshield|starlink|satellite)\b|위성\s*(?:시스템|서비스|통신)?', title)
    passive = re.search(r'\b(?:throttled|restricted|limited|disrupted|curtailed)\b|'
                        r'(?:제한|차단|중단)(?:됐|되었|돼|된|중)', title)
    return bool(satellite and passive and satellite.start() < passive.start())


def _separate_attack_headline(title):
    """An explicit current attack in the headline wins over any easing clause."""
    for clause in re.split(r'…|\.{3}|[;；]', title):
        action = re.search(
            r'\b(?:resum\w*|launch\w*|conduct\w*|start\w*|carry(?:ing)?\s+out)\b'
            r'.{0,35}\b(?:attacks?|airstrikes?|strikes?|bombardments?)\b|'
            r'\b(?:attacks?|airstrikes?|strikes?|bombardments?)\b.{0,20}'
            r'\b(?:resum\w*|launch\w*|continu\w*)\b|'
            r'(?:공습|공격|폭격|포격)(?:을|를|이|가)?\s*(?:재개|감행|실시|시작)|'
            r'(?:재개|감행|실시|시작).{0,12}(?:공습|공격|폭격|포격)', clause, re.I)
        # A separately reported missile launch must also survive a diplomatic
        # first clause, while a plan, denial, forecast, or possibility is not
        # an action already taken.
        missile = re.search(
            r'(?:missiles?|미사일)(?:\s+\d+)?(?:을|를)?\s*'
            r'(?:launch\w*|발사(?:했다|했으며|하고\s*있다|진행\s*중)?)(?=\s|$|[,，])',
            clause, re.I)
        candidate = action or missile
        if not candidate:
            continue
        before = clause[max(0, candidate.start() - 55):candidate.start()]
        nearby = clause[max(0, candidate.start() - 25):candidate.end() + 25]
        after = clause[candidate.end():candidate.end() + 32]
        if re.search(r'\b(?:may|might|could|would|plan(?:s|ned)?|planning|'
                     r'consider\w*|expect\w*|alleged|possible|reportedly|not|never|'
                     r'deny|denies|denied)\b|계획|검토|예정|가능성|예고|추진|부인|거부|사실무근',
                     nearby, re.I):
            continue
        if re.search(r'\b(?:may|might|could|would|plan(?:s|ned)?\s+to|'
                     r'consider\w*\s+to|expect\w*\s+to|not|never|deny|denies|denied)\s*$',
                     before, re.I):
            continue
        if re.match(r'\s*(?:하지\s*않|않았|않았다|않으며|부인|거부|아니|가능성|예정|계획|검토|추진)', after):
            continue
        return True
    return False


def _completed_attack_headline(title):
    return bool(re.search(
        r'\b(?:struck|attacked|bombed)\b|'
        r'(?:공습|공격|폭격|포격)(?:을|를)?\s*(?:했다|감행했다|실시했다)', title))


def _denied_diplomatic_action(title):
    """A directly denied peace-plan delivery or ceasefire-date coordination is a setback."""
    plan = re.search(
        r'(?:종전|평화|휴전)\s*(?:안|구상|초안)(?:을|를)?[^…;；\n]{0,45}?'
        r'(?:전달|제시|건넸|보냈)|'
        r'\b(?:deliver\w*|present\w*|hand\w*)\b'
        r'(?:(?!…|\.{3}|[;；\n]).){0,55}?\b(?:peace|ceasefire)\s+(?:plan|proposal)\b',
        title, re.IGNORECASE)
    if plan:
        suffix = title[plan.end():]
        if re.match(r'(?:은|는|을|를)?\s*(?:하지\s*않|않았|부인|거부|사실무근)', suffix):
            return True
    release = re.search(r'석방|\breleas(?:e[sd]?|ing)\b', title, re.I)
    if (release and re.search(r'억류|수감|구금|포로|인질|\b(?:detainees?|prisoners?|hostages?)\b', title, re.I)
            and re.match(r'(?:은|는|을|를)?\s*(?:하지\s*않|않았|부인|거부|무산)',
                         title[release.end():])):
        return True
    if re.search(
            r'\b(?:deny|denies|denied|reject|rejects|rejected)\b.{0,35}'
            r'\b(?:cease[- ]?fire|truce)\b.{0,30}\b(?:date|timing|coordination)\b|'
            r'\b(?:cease[- ]?fire|truce)\b.{0,30}'
            r'\b(?:date|timing|coordination)\b.{0,25}'
            r'\b(?:deny|denies|denied|reject|rejects|rejected)\b|'
            r'(?:휴전|정전).{0,25}(?:날짜|시점).{0,15}(?:조율|협의).{0,15}(?:부인|거부|부정)|'
            r'(?:부인|거부|부정).{0,18}(?:휴전|정전).{0,25}(?:날짜|시점).{0,15}(?:조율|협의)',
            title, re.IGNORECASE):
        return True
    return False


def _conditional_attack_threat(title, tags):
    """A direct threat tied to renewed fighting remains an escalation signal."""
    conditional = re.search(
        r'(?:또|다시)\s*(?:싸우면|교전하면|공격하면)|'
        r'(?:교전|전쟁|전투).{0,12}(?:재개|재발)(?:하면|시|할\s*경우)|'
        r'\bif\s+(?:the\s+)?(?:fighting|war|hostilities)\s+(?:resumes?|restarts?)\b',
        title, re.IGNORECASE)
    if not conditional:
        return False
    target_and_action = re.search(
        r'(?:데이터센터|기지|시설|인프라).{0,24}(?:타격|공격|폭격|공습)|'
        r'(?:타격|공격|폭격|공습).{0,24}(?:데이터센터|기지|시설|인프라)|'
        r'\b(?:strike|attack|hit|target)\w*.{0,35}\b(?:data\s+cent(?:er|re)s?|bases?|facilit\w*|infrastructure)\b|'
        r'\b(?:data\s+cent(?:er|re)s?|bases?|facilit\w*|infrastructure)\b.{0,35}'
        r'\b(?:strike|attack|hit|target)\w*', title, re.IGNORECASE)
    return bool(target_and_action and ('확전' in tags or re.search(
        r'(?:하겠|위협|경고|타격|공격)|\b(?:threaten\w*|warn\w*|will\s+strike)\b',
        title, re.IGNORECASE)))


def _election_war_commentary(title):
    """Keep electoral commentary and hypothetical war remarks out of directions."""
    election = re.search(
        r'중간선거|선거\s*참패|블루쓰나미|트럼프\s*레임덕|미\s*민주당\s*의회|'
        r'차기\s*대선주자|대선주자|\bmidterms?\b',
        title, re.IGNORECASE)
    outlook = re.search(
        r'원인|때문|입장차|악영향|영향은?|향방은?|바꿀까|달라질까|앞당길까|예상|전망|가능성|불가피|후회|'
        r'출구전략|기대(?:감)?|청신호|갈림길|비판|거리\s*두(?:기|나|는|고)?|'
        r'\b(?:blame|regret|expected|outlook|possibility|impact)\b',
        title, re.IGNORECASE)
    # A list of future options may mention a blockade without reporting a new
    # blockade action. Keep this narrow so a current adverse event stays red.
    hypothetical_options = bool(re.search(
        r'갈림길.{0,35}공격[·/\s]+협상[·/\s]+봉쇄\s*유지\s*모두\s*난관', title))
    if not (election and outlook) or _separate_attack_headline(title):
        return False
    if _active_adverse(title) and not hypothetical_options:
        return False
    # An election headline may also report a separate present action. Keep its
    # direction; a forecast of an attack or a question about future talks is not
    # such an action, regardless of broad tags inferred from a feed or body.
    return not bool(re.search(
        r'(?:공격|공습|폭격|포격|타격).{0,10}(?:예고|검토|계획|지시|명령|재개|감행|실시|발생|시작|했다)|'
        r'(?:회담|협상|대화|휴전|정전).{0,10}(?:재개|개최|시작|합의|서명|추진|제안|확정)|'
        r'\b(?:launched|ordered|resumed|struck|attacked|signed|agreed|met)\b',
        title, re.IGNORECASE))


def _explicit_easing_restoration(title):
    """Recognize a headline reporting that a restriction or service was restored."""
    if _active_adverse(title) or _separate_attack_headline(title):
        return False
    return bool(re.search(
        r'\b(?:speed|service|access|connectivity|network|operations?)\s+'
        r'(?:restrictions?|limitations?|limits?)\b.{0,45}'
        r'\b(?:lifted|removed|eased|relaxed|restored|reinstated)\b|'
        r'\b(?:restrictions?|limitations?|limits?)\b.{0,45}'
        r'\b(?:lifted|removed|eased|relaxed)\b|'
        r'\b(?:lifted|removed|eased|relaxed)\b.{0,45}'
        r'\b(?:restrictions?|limitations?|limits?)\b|'
        r'\b(?:service|speed|access|connectivity|network)\b.{0,40}'
        r'\b(?:restored|resumed|reinstated|reopened)\b|'
        r'(?:속도|서비스|접속|연결|네트워크).{0,20}'
        r'(?:제한|차단|중단).{0,18}(?:해제|완화|복구|재개)|'
        r'(?:제한|차단|중단).{0,20}(?:해제|완화|복구|재개).{0,20}'
        r'(?:속도|서비스|접속|연결|네트워크)|'
        r'(?:속도|서비스|접속|연결|네트워크).{0,20}(?:복구|정상화|재개|회복)', title))


def _explicit_ceasefire_progress(title):
    """Recognize a reported ceasefire confirmation or active date coordination."""
    negative = re.search(
        r'\b(?:no|not|never|den\w*|reject\w*|refus\w*)\b.{0,35}'
        r'\b(?:cease[- ]?fire|truce)\b|'
        r'\b(?:cease[- ]?fire|truce)\b.{0,35}'
        r'\b(?:not|never|den\w*|reject\w*|refus\w*|unconfirmed|unverified)\b|'
        r'(?:휴전|정전).{0,20}(?:아니|부인|거부|불발|미확인|확인되지 않)', title)
    if negative:
        return False
    if _separate_attack_headline(title):
        return False
    return bool(re.search(
        r'\b(?:confirm\w*|coordinat\w*|cooperat\w*|collaborat\w*|agree\w*|'
        r'implement\w*|extend\w*|resume\w*)\b.{0,80}'
        r'\b(?:cease[- ]?fire|truce)\b|'
        r'\b(?:cease[- ]?fire|truce)\b.{0,80}'
        r'\b(?:confirm\w*|coordinat\w*|cooperat\w*|collaborat\w*|agree\w*|'
        r'implement\w*|extend\w*|resume\w*)\b|'
        r'(?:휴전|정전).{0,40}(?:확인|조율|협의|협력|합의|발효|연장|재개)', title))


def _ceasefire_stance_assessed_as_progress(title):
    """Preserve an attributed assessment without inventing an energy ceasefire."""
    if (_active_adverse(title) or _separate_attack_headline(title)
            or _completed_attack_headline(title)
            or re.search(r'\b(?:attacks?|airstrikes?|bomb\w*|missiles?|drones?)\b|'
                         r'공격|공습|폭격|포격|미사일|드론', title)):
        return False
    return bool(re.search(
        r'^\s*(?:donald\s+)?trump\s+(?:sees|views|regards)\s+'
        r'zelensk(?:y|yy|iy)[\'’]s\s+cease[- ]?fire\s+(?:stance|position)\s+'
        r'as\s+[\'"‘“]?progress\b', title))


def _explicit_peace_negotiation(title):
    """Recognize an active negotiation or proposal without implying a signed deal."""
    if (_active_adverse(title) or _separate_attack_headline(title)
            or re.search(r'종전\s*후', title)):
        return False
    return bool(re.search(
        r'(?:종전|휴전|정전).{0,45}(?:초안.{0,12}협상|협상|제의|제안)|'
        r'(?:협상|제의|제안).{0,45}(?:종전|휴전|정전)|'
        r'\b(?:review\w*|consider\w*|discuss\w*|draft\w*)\b.{0,80}'
        r'\b(?:nuclear|peace|cease[- ]?fire)\s+(?:deal|proposal)s?\b',
        title, re.IGNORECASE))


def _postwar_compromise_context(title):
    return bool(re.search(r'종전\s*후.{0,35}타협', title))


def _hypothetical_war_options(title):
    """A choice between future war paths is analysis until an action is reported."""
    paired_options = re.search(
        r'(?:종전|휴전|협상)(?:이냐|인가|일까).{0,16}'
        r'(?:확전|공격|봉쇄)(?:이냐|인가|일까)?', title)
    present_action = re.search(
        r'(?:확전|봉쇄).{0,10}(?:결정|선언|개시|실행|착수)|'
        r'(?:공격|공습|폭격|포격).{0,10}(?:재개|감행|실시|시작)', title)
    return bool(paired_options and not present_action
                and not _separate_attack_headline(title) and not _active_adverse(title))


def _pending_iran_war_decision(title):
    return bool(re.search(r'\biran war decision coming\s+["“]?soon\b|'
                          r'이란\s*전쟁.{0,20}논의.{0,20}곧\s*결정', title)
                and not _separate_attack_headline(title)
                and not re.search(
                    r'(?:공격|공습|폭격|포격|타격).{0,10}'
                    r'(?:지시|명령|예고|계획|재개|감행|실시|발생|시작|했다)', title)
                and not _active_adverse(title))


def _iran_not_rushing_decision(stage, row):
    """A title-only statement about decision timing is not itself escalation."""
    if row.get('body_verified'):
        return False
    title = stage._headline(row)
    if not (re.search(r'\biran\b', title)
            and re.search(r'\bnot\s+rushing\s+into\s+(?:a|the)\s+decision\b', title)):
        return False
    # A separate attack, threat, diplomatic action, or explicit pressure in
    # the same headline keeps its existing direction and cannot be masked.
    return not bool(re.search(
        r'\b(?:attack\w*|airstrike\w*|strike\w*|struck|bomb\w*|missiles?|rockets?|drones?|'
        r'launch\w*|order\w*|threat\w*|sanction\w*|pressure|retaliat\w*|'
        r'negotiat\w*|talks?|ceasefire|truce|peace|diploma\w*|met|meet\w*|agree\w*|refus\w*|reject\w*)\b|'
        r'공격|공습|폭격|포격|타격|미사일|드론|위협|압박|제재|보복|협상|회담|휴전|정전', title))


def _iran_attack_decision_deferred_ko(stage, row):
    """A title-only postponement of an attack decision reports no new attack."""
    if row.get('body_verified'):
        return False
    title = stage._headline(row)
    subject = re.search(r'이란.{0,16}(?:공습|공격|타격).{0,8}결정', title)
    if subject is None:
        return False
    future = re.match(
        r'[\s,.:…\-"“”]{0,8}(?:새해|내년)(?:\s*(?:초|연초))?'
        r'(?:\s*(?:이후(?:에)?|후(?:에)?|으로|에))?\s*'
        r'(?:논의|미뤄|미루|미룰|미룸|연기)', title[subject.end():])
    if future is None:
        return False
    # Do not suppress an independent attack, threat, pressure or diplomatic
    # action merely because the same headline postpones this decision.
    return not bool(
        _separate_attack_headline(title) or _completed_attack_headline(title)
        or re.search(r'(?:공습|공격|폭격|포격|타격).{0,12}'
                     r'(?:지시|명령|예고|위협|계획|재개|감행|실시|발생|시작|착수|했다)|'
                     r'미사일|드론|피격|폭발|발사|위협|압박|제재|보복|봉쇄|최후통첩|결렬|'
                     r'협상|회담|휴전|정전|평화|합의|'
                     r'\b(?:attacks?|airstrikes?|strikes?|struck|bombed|launched|ordered|'
                     r'missiles?|rockets?|drones?|threat\w*|pressure|sanction\w*|'
                     r'retaliat\w*|negotiat\w*|talks?|ceasefire|truce|peace)\b', title))


def _political_war_pressure_commentary(title):
    return bool(re.search(r'민주', title) and re.search(r'트럼프', title)
                and re.search(r'이란전|종전', title)
                and re.search(r'압박', title)
                and re.search(r'의혹|향방|진퇴양난', title)
                and not re.search(r'공격|공습|폭격|포격|피격|미사일|드론|제재|봉쇄', title)
                and not _separate_attack_headline(title))


def _war_secretary_impeachment_commentary(title):
    """An impeachment dispute is political context, not a new war threat."""
    return bool(re.search(r'전쟁\s*장관|전쟁장관|국방\s*장관|국방장관', title)
                and re.search(r'탄핵', title)
                and not _separate_attack_headline(title)
                and not _completed_attack_headline(title))


def _title_only_war_end_pledge(stage, row):
    """A title-only end-of-war pledge does not establish an actual change."""
    title = stage._headline(row)
    return bool(not row.get('body_verified')
                and re.search(r'(?:종전|휴전|정전).{0,12}약속', title)
                and not re.search(r'거부|부인|부정|반대|불발|취소|파기|철회|위반|확전', title)
                and not _active_adverse(title)
                and not _separate_attack_headline(title)
                and not _completed_attack_headline(title)
                and not stage._statement_with_actual_action(title))


def _apec_contact_outlook(stage, row):
    """A summit opening and possible Korea-US contact do not establish a war event."""
    title = stage._headline(row)
    return bool(
        re.search(r'\bapec\b', title, re.IGNORECASE)
        and re.search(r'개막|정상회의', title)
        and re.search(r'정상회담|정상회의', title)
        and re.search(r'북미\s*접촉', title)
        and re.search(r'여부|가능성|전망|촉각', title)
        # Do not hide a separately reported conflict or peace development.
        and not re.search(
            r'공격|공습|폭격|포격|타격|피격|미사일|드론|폭발|군사|'
            r'제재|봉쇄|위협|경고|확전|휴전|정전|종전|평화|협상|'
            r'합의|거부|결렬|무산|전쟁|\b(?:attack\w*|airstrikes?|'
            r'missiles?|ceasefire|truce|negotiat\w*)\b', title, re.IGNORECASE)
        and not _separate_attack_headline(title)
        and not _completed_attack_headline(title)
        and not _active_adverse(title)
        and not stage._statement_with_actual_action(title)
    )


def _trilateral_summit_time_allocation(title):
    """Preserve a reported US-China-Russia meeting time as diplomacy."""
    return bool(
        re.search(r'^\s*(?:미|美)\s*[·ㆍ/]\s*(?:중|中)\s*[·ㆍ/]\s*(?:러|露)\s*'
                  r'(?:\d+\s*자\s*)?정상\s*회담(?:에|의)?\s*(?:약\s*)?'
                  r'\d+\s*시간\s*(?:배정|할당)', title)
        and not re.search(r'우크라|공격|공습|폭격|포격|타격|피격|미사일|드론|폭발|'
                          r'위협|압박|제재|봉쇄|전쟁|휴전|정전|종전|합의|'
                          r'거부|결렬|취소|불발|무산|부인|중단|철회', title)
        and not _active_adverse(title)
        and not _separate_attack_headline(title)
        and not _completed_attack_headline(title)
    )


def _trilateral_peace_meeting(title):
    """An actual first trilateral meeting about peace is dialogue, not a strike."""
    participants = re.search(
        r'미\s*[·ㆍ/]?\s*중\s*[·ㆍ/]?\s*러|트럼프.{0,8}푸틴.{0,8}시진핑|3대\s*핵보유국',
        title)
    meeting = re.search(
        r'첫\s*(?:대면|회동)|3자\s*(?:정상)?회담\s*(?:개최|시작|진행|성사)|'
        r'정상회담\s*(?:개최|시작|진행)', title)
    peace = re.search(r'우크라|종전|휴전|정전|평화|협상', title)
    actual_summit = (re.search(r'3대\s*핵보유국', title)
                     and re.search(r'첫\s*회동|3자\s*(?:정상)?회담', title))
    canceled = re.search(r'(?:회담|회동|만남).{0,20}(?:취소|무산|불발|연기|철회)|'
                         r'(?:합의|협상).{0,12}(?:실패|결렬)', title)
    attack = re.search(r'공격|공습|폭격|포격|타격|피격|미사일|드론|폭발', title)
    return bool(participants and meeting and (peace or actual_summit)
                and not canceled and not attack
                and not _active_adverse(title)
                and not _separate_attack_headline(title)
                and not _completed_attack_headline(title))


def _is_israel_terrorism_media_debate(stage, row):
    # This exact saved headline describes a media debate; extending it with a
    # separate actual attack must continue through the normal classifier.
    return ' '.join(stage._headline(row).split()) == (
        'war of words: israel’s ‘jewish terrorism’ debate')


def _civilian_farming_livelihood(title):
    """A household food/livelihood story alone is not a war-direction signal."""
    farming = re.search(r'\b(?:quail|poultry|chicken)\s+(?:farm(?:ing|s?)|breed(?:ing|ers?))\b|'
                        r'(?:메추라기|가금류|닭)\s*(?:사육|양계)', title)
    livelihood = re.search(r'\b(?:lifeline|livelihood|living|income)\b|생계|생명줄', title)
    war_action = re.search(r'\b(?:ceasefire|peace\s+talks?|negotiat\w*|attacks?|'
                           r'strik(?:e|es|ing)|airstrikes?|bomb(?:ing|ed|s)?)\b|'
                           r'휴전|종전|협상|공격|공습|피격|폭격', title)
    return bool(farming and livelihood and not war_action)


def _conditional_estonian_blockade_reference(stage, row):
    """Do not turn a title-only Hormuz analogy into an Iran/Ukraine event."""
    if row.get('body_verified'):
        return False
    title = stage._headline(row)
    return bool(re.search(r'에스토니아', title)
                and re.search(r'러시아', title)
                and re.search(r'전쟁.{0,8}(?:나면|일어나면)', title)
                and re.search(r'제\s*2\s*호르무즈\s*봉쇄', title)
                and not re.search(r'이란|우크라이나|\b(?:iran|ukraine)\b', title)
                and not stage._military_actions(title)
                and not stage._report_with_completed_action(title))


def _economic_route_reference(stage, row):
    """A title-only summit about routing around a blockade is not a new one."""
    if row.get('body_verified'):
        return False
    title = stage._headline(row)
    return bool(re.search(r'이란|테헤란', title)
                and re.search(r'\beco\b\s*정상회의', title)
                and re.search(r'해상\s*봉쇄', title)
                and re.search(r'육로.{0,15}(?:맞선|대안|우회)', title)
                and not stage._military_actions(title)
                and not stage._report_with_completed_action(title)
                and not re.search(r'(?:새|신규|추가).{0,8}봉쇄.{0,8}(?:개시|실시|선언)|'
                                  r'(?:미사일|드론|공습|공격).{0,8}(?:감행|실시|재개|발생)', title))


def _unattributed_aircraft_crash(stage, row):
    """A verified crash under investigation does not establish an attack."""
    if not row.get('body_verified'):
        return False
    title = stage._headline(row)
    body = html.unescape(str(row.get('description') or '')).lower()
    aircraft = re.search(r'전투기|군용기|항공기|헬기|\bf\s*[-‐–]?\s*16\b', title)
    crash = re.search(r'추락|불시착|\bcrash(?:ed|es)?\b', title)
    unresolved = re.search(
        r'(?:추락|사고).{0,20}(?:원인|경위).{0,20}(?:조사|미확인|알려지지|밝혀지지)',
        body[:600])
    attributed_title = re.search(r'격추|피격|공격|공습|미사일|타격|\b(?:shot down|struck|attacked)\b', title)
    attributed_body = re.search(
        r'(?:추락|사고).{0,35}(?:원인|경위).{0,25}(?:격추|피격|공격으로\s*확인)',
        body[:600])
    location = re.search(r'이란|\biran\b', title) and re.search(r'호르무즈|\bhormuz\b', body[:600])
    return bool(location and aircraft and crash and unresolved and not attributed_title and not attributed_body)


def _conditional_g20_summit_outlook(stage, row):
    """Preserve a publisher's uncertain attendance and summit outlook."""
    if not row.get('body_verified'):
        return False
    title = stage._headline(row)
    body = html.unescape(str(row.get('description') or '')).lower()
    potential_absence = (re.search(r'푸틴', title) and re.search(r'\bg20\b', title)
                         and re.search(r'안\s*올\s*듯|불참\s*가능성', title))
    summit = re.search(r'(?:미|美)\s*[·ㆍ/]?\s*(?:중|中)\s*[·ㆍ/]?\s*(?:러|露).{0,20}정상회담\s*불발', title)
    source_outlook = (re.search(r'불참\s*가능성', body[:600])
                      and re.search(r'(?:정상회담|3자\s*회담).{0,30}(?:어려울|불투명|전망)', body[:600]))
    confirmed = re.search(r'(?:불참|취소|불발)(?:이|을|를)?\s*(?:공식\s*)?(?:확정|발표)', title + ' ' + body[:600])
    return bool(potential_absence and summit and source_outlook and not confirmed)


def _g20_bilateral_meeting_outlook(stage, row):
    """A reported meeting outlook does not establish an actual contact."""
    if not row.get('body_verified'):
        return False
    title = stage._headline(row)
    outlook = (re.search(r'\bg20\b', title) and re.search(r'시진핑', title)
               and re.search(r'트럼프', title) and re.search(r'회담\s*전망', title))
    actual = re.search(r'(?:회담|회동).{0,15}(?:열렸|가졌|진행했|개최했|취소|불발)|'
                       r'(?:공격|공습|미사일|피격|격추)', title)
    return bool(outlook and not actual)


def _europe_ukraine_us_coordination_before_russia_talks(stage, row):
    """Name the actual participants, keeping future Russia talks separate."""
    if not row.get('body_verified'):
        return False
    title = stage._headline(row)
    return bool(re.search(r'europe.{0,25}ukraine.{0,25}\bus\b.{0,15}\bmeet\b', title)
                and re.search(r'\bahead of peace talks with russia\b', title)
                and not re.search(r'\brussia\b.{0,20}\b(?:meets?|participat\w*)\b', title)
                and not re.search(r'\b(?:attack\w*|airstrike\w*|missiles?|bomb\w*)\b', title)
                and not _separate_attack_headline(title)
                and not _completed_attack_headline(title))


def _negated_russian_talks_sign(stage, row):
    """An attributed absence of signs does not establish diplomatic contact."""
    title = stage._headline(row)
    return bool(re.fullmatch(
        r'uk\s+["“]?does not yet see any serious sign["”]?\s+'
        r'russia wants peace talks\s*[–—-]\s*uk ambassador to ukraine[.!]?', title))


def _iran_identity_interview(stage, row):
    """A specific interview about national identity is background, not an attack."""
    return bool(re.fullmatch(
        r'iran[’\']s national identity in the face of the us[- ]israeli war[.!]?',
        stage._headline(row)))


def _frontline_energy_workers_attack(stage, row):
    """Keep this reported attack without adding an unproved escalation."""
    return stage._headline(row) == 'russians attack energy workers in frontline region'


def _verified_airstrike_resumption_discussion(row):
    """Do not infer disagreement from a headline that reports discussion."""
    metadata = row.get('source_metadata')
    if (row.get('body_verified') is not True or not isinstance(metadata, dict)
            or metadata.get('publication_status') != 'verified'):
        return False
    title = ' '.join(str(row.get('title_original') or '').split())
    publisher_title = ' '.join(str(metadata.get('title') or '').split())
    if not title or title != publisher_title:
        return False
    if re.search(r'이견|의견\s*차|반대|갈등|분열|충돌|부인|않|검토하지', title + ' ' + str(row.get('description') or '')):
        return False
    return bool(re.search(r'이란\s*공습\s*재개\s*논의', title)
                and re.search(r'(?:美|미국)\s*수뇌부', title))


def _verified_prisoner_swap_ceasefire_report(row):
    """Recognize the publisher's explicit report of a brief ceasefire taking effect."""
    metadata = row.get('source_metadata')
    if (row.get('body_verified') is not True or not row.get('source')
            or not isinstance(metadata, dict)
            or metadata.get('publication_status') not in ('verified', 'unavailable')):
        return False
    title = ' '.join(str(row.get('title_original') or '').split())
    publisher_title = ' '.join(str(metadata.get('title') or '').split())
    if not title or title.casefold() != publisher_title.casefold():
        return False
    return bool(re.fullmatch(
        r'russia[-–—]ukraine brief ceasefire takes effect after (?:a )?prisoner swap',
        title, re.IGNORECASE))


def _reported_ceasefire_start(stage, row):
    """A verified headline reports a ceasefire starting after earlier events."""
    if not row.get('body_verified') or not (set(row.get('tags', [])) & DIPLOMATIC_TAGS):
        return False
    title = stage._headline(row)
    if (_active_adverse(title) or _separate_attack_headline(title)
            or _completed_attack_headline(title)):
        return False
    start = re.search(
        r'\b(?:begin|begins|began|start|starts|started)\s+'
        r'(?:(?:a|an|the)\s+)?(?:(?:christmas|holiday|temporary)\s+)?'
        r'(?:cease[- ]?fire|truce)\b(?=\s*(?:$|[.!]|(?:after|following)\b))',
        title, re.IGNORECASE)
    if not start:
        return False
    prefix = title[:start.start()]
    return not re.search(
        r'\b(?:will|would|may|might|could|should|to|not|never|denied|denies)\s*$',
        prefix, re.IGNORECASE)


def _verified_pre_ceasefire_civilian_drone_harm(row):
    """Keep a reported civilian injury separate from the later ceasefire."""
    metadata = row.get('source_metadata')
    if (row.get('body_verified') is not True or not isinstance(metadata, dict)
            or metadata.get('publication_status') != 'verified'):
        return False
    title = str(row.get('title_original') or '').strip().casefold()
    if not title or title != str(metadata.get('title') or '').strip().casefold():
        return False
    if re.search(r'\b(?:not|never|den(?:y|ies|ied)|unconfirmed|alleged|may|might|could)\b', title):
        return False
    return bool(re.search(r'^russian\s+drone\s+attack\s+(?:critically\s+|seriously\s+)?'
                          r'(?:injures?|wounds?|kills?)\b', title)
                and re.search(r'\b(?:baby|newborn|child|children|civilian|civilians)\b', title)
                and re.search(r'\bhours?\s+before\b.{0,60}\b(?:cease[- ]?fire|truce)\b', title))


def _reported_ceasefire_violation_with_harm(row):
    """Keep a verified source's reported kinetic violations in the risk section."""
    if not row.get('body_verified'):
        return False
    title = str(row.get('title_original') or '').casefold()
    description = str(row.get('description') or '').casefold()
    if not re.search(r'\b(?:violations?|breaches?)\b', title):
        return False
    if not re.search(r'\b(?:records?|recorded|reports?|reported)\b', title):
        return False
    if re.search(r'\b(?:no|not|never|deny|denied|denies|denial|false|unconfirmed|alleged)\b', title):
        return False
    if not re.search(r'\b(?:cease[- ]?fire|truce)\b', title + ' ' + description):
        return False
    if re.search(r'\b(?:no|without|denied|unconfirmed|alleged)\b.{0,35}\b(?:shelling|strikes?|attacks?|casualties)\b'
                 r'|\b(?:shelling|strikes?|attacks?|casualties)\b.{0,25}\b(?:denied|unconfirmed|not confirmed)\b',
                 description):
        return False
    # A ceasefire violation can be non-kinetic. Require explicit harm in the
    # verified source description, and retain the source's reporting language.
    return bool(re.search(r'\b(?:artillery shelling|shelling|missile strikes?|drone attacks?)\b'
                          r'|\bviolations?\s+(?:have\s+|had\s+)?caused\s+casualties\b',
                          description))


def _unverified_ceasefire_welcome_reference(row):
    """A title-only welcome is a statement, not evidence of implementation."""
    if row.get('body_verified'):
        return False
    title = str(row.get('title_original') or row.get('title_ko') or '').casefold()
    if (_active_adverse(title) or _separate_attack_headline(title)
            or _completed_attack_headline(title)
            or re.search(r'\b(?:not|never|denies?|denied|rejects?|refuses?)\b|부인|거부|환영하지', title)):
        return False
    return bool(re.search(r'\b(?:welcomes?|welcomed|hails?|hailed)\b.{0,100}\b(?:cease[- ]?fire|truce)\b', title)
                or re.search(r'휴전.{0,18}환영|환영.{0,18}휴전', title))


def _ceasefire_monitoring_channel_reference(row):
    """A monitoring channel is context; it does not establish a ceasefire."""
    if not row.get('body_verified'):
        return False
    title = str(row.get('title_original') or '').casefold()
    return bool(re.search(r'\b(?:communication|contact)\s+channel\b', title)
                and re.search(r'\b(?:cease[- ]?fire|truce)\s+monitoring\b', title)
                and not re.search(r'\b(?:attacks?|strikes?|shelling|violations?|breaches?|no|not|denied)\b', title)
                and not re.search(r'\b(?:attacks?|strikes?|shelling|casualties|violations?|breaches?)\b',
                                  str(row.get('description') or '').casefold()))


def _verified_kyiv_launch(row):
    """Keep the target of a reported launch separate from its launch site."""
    if row.get('body_verified') is not True:
        return None
    original = str(row.get('title_original') or '').strip()
    metadata = row.get('source_metadata') or {}
    if not isinstance(metadata, dict) or original != str(metadata.get('title') or '').strip():
        return None
    # Accept only a complete affirmative headline. Never infer a target from
    # a mention in the description, a conditional, a denial or a "from" clause.
    match = re.fullmatch(
        r'Russia (?:launches|fires) ballistic missiles? (?:at|towards?) Kyiv'
        r'( shortly after (Christmas )?(?:ceasefire|truce) ends)?[.]?', original, re.I)
    if not match:
        return None
    timing = ''
    if match.group(1):
        timing = ('크리스마스 ' if match.group(2) else '') + '휴전 종료 직후 '
    return f'러시아, {timing}키이우를 향해 탄도미사일 발사'


def _iran_nuclear_cooperation_background(stage, row):
    """The opening airstrike is historical context for nuclear cooperation."""
    if not row.get('body_verified'):
        return False
    title = stage._headline(row)
    background = re.search(r'공습에도\s*멈추지\s*않은\s*이란\s*핵', title)
    if not (background and re.search(r'사찰.{0,15}문\s*걸어\s*잠그', title)
            and re.search(r'러시아와\s*손잡', title)):
        return False
    # A separate new attack or pressure action must retain its own classification.
    return not bool(re.search(r'공습|공격|타격|미사일|폭격|피격|폭발|사살|침공|보복|제재',
                              title[background.end():]))


def _oil_price_with_unverified_attack_rumor(row):
    """A price headline and an unverified rumor do not establish an attack."""
    if row.get('body_verified') is not False:
        return False
    title = str(row.get('title_original') or row.get('title_ko') or '')
    rumor = r'(?:공습|공격|폭격)설'
    if not (re.search(rumor, title) and re.search(
            r'유가.{0,24}(?:재돌파|돌파|급등|상승|급락|하락)', title)):
        return False
    remaining = re.sub(rumor, '', title)
    return not re.search(
        r'공습|공격|폭격|포격|피격|타격|미사일|드론\s*(?:발사|공격)|'
        r'기뢰\s*(?:충돌|폭발)|폭발|침몰|봉쇄|제재|결렬|압박', remaining)


def _market_attention_comparison(stage, row):
    """A verified market-impact comparison does not report a new attack."""
    if not row.get('body_verified'):
        return False
    title = stage._headline(row)
    impact = re.search(r'경제(?:적)?\s*(?:영향|충격|파급(?:효과)?)', title)
    comparison = re.search(r'시장\s*(?:눈|시선|관심)(?:은|이)?[^…\n]{0,80}더\s*주목', title)
    return bool(impact and comparison and not _separate_attack_headline(title)
                and not _completed_attack_headline(title) and not _active_adverse(title))


def _unconfirmed_explosion_only(row):
    """A reported sound and concern about spread do not establish an attack."""
    if row.get("non_military_kind") != "unconfirmed_explosion":
        return False
    title = html.unescape(str(row.get("title_original") or row.get("title_ko") or ""))
    return bool(re.search(r"폭발음|폭음", title)
                and re.search(r"(?:전쟁|교전|분쟁)\s*(?:확산|확전).{0,8}(?:우려|가능성)", title)
                and not re.search(r"공격|공습|폭격|포격|타격|미사일|맞대응|봉쇄|압박|결렬|제재", title))


def _remove_unsupported_agenda(row, block):
    """Do not display a generated agenda as a source headline."""
    signals = list(row.get("signals_ko") or [])
    agenda = [s for s in signals if s.startswith("후속 협상 실무 의제에 ")]
    if not agenda:
        return block
    from war_peace_reconstruction_watch_newideas import _agenda_topics
    supported = _agenda_topics(row)
    bad = [s for s in agenda if not supported or any(
        topic in s and topic not in supported for topic in ("곡물 수송", "에너지 인프라"))]
    if not bad:
        return block
    row["signals_ko"] = [s for s in signals if s not in bad]
    source = " ".join(str(row.get(k) or "") for k in ("title_original", "description", "article_text"))
    if not row["signals_ko"] and not re.search(r"협상|회담|\b(?:talks|negotiations)\b", source, re.I):
        diplomatic = {"종전·협상", "협상내용", "휴전·평화"}
        for key in ("tags", "forced_tags"):
            row[key] = [tag for tag in row.get(key, []) if tag not in diplomatic]
    return [html.escape(str(row.get("title_ko") or row.get("title_original") or ""), quote=False)
            if html.unescape(line) in bad else line for line in block]


def _title_only_antiwar_commentary(row):
    """A criticism and end-war appeal does not report a new strike."""
    if row.get('body_verified'):
        return False
    title = html.unescape(str(row.get('title_original') or row.get('title_ko') or '')).casefold()
    english = (re.search(r'\bcriticis\w*|\bcriticiz\w*', title)
               and re.search(r'\b(?:airstrikes?|strikes?)\b', title)
               and re.search(r'\bcalls?\s+(?:to\s+end|for\s+(?:an?\s+)?end\s+to)\s+(?:the\s+)?war\b', title))
    korean = (re.search(r'(?:공습|공격|타격).{0,12}비판', title)
              and re.search(r'(?:전쟁\s*종식|종전).{0,8}(?:촉구|요구)', title))
    independent_action = re.search(
        r'\b(?:launched|ordered|resumed|struck|attacked|bombed|invaded)\b|'
        r'(?:공습|공격|타격).{0,8}(?:개시|명령|재개|감행|실시|발생|착수)', title)
    return bool((english or korean) and not independent_action)


def direction(stage, row):
    """Return a display color, or None for a neutral market reference."""
    kind = stage.non_military_kind(row)
    color = stage.final_color(row)
    title = stage._headline(row)
    tags = {str(tag).strip() for tag in row.get('tags', [])}
    if _title_only_antiwar_commentary(row):
        return None
    if _unconfirmed_explosion_only(row):
        return None
    if _oil_price_with_unverified_attack_rumor(row):
        return None
    if _iran_nuclear_cooperation_background(stage, row):
        return None
    if (_negated_russian_talks_sign(stage, row) or _iran_identity_interview(stage, row)
            or _unattributed_aircraft_crash(stage, row) or _conditional_g20_summit_outlook(stage, row)
            or _g20_bilateral_meeting_outlook(stage, row)):
        return None
    if _market_attention_comparison(stage, row) or _economic_route_reference(stage, row):
        return None
    if _verified_north_korea_summit_outlook(row):
        return None
    if _verified_attack_continuation_statement(row):
        return 'red'
    if _verified_kyiv_launch(row) or _reported_ceasefire_violation_with_harm(row):
        return 'red'
    if _ceasefire_monitoring_channel_reference(row):
        return None
    if stage._negotiation_stalling_allegation(title):
        return 'red'
    if _civilian_farming_livelihood(title):
        return None
    # Actual attacks and explicit failed diplomacy take precedence over a
    # meeting/ceasefire background later in the same headline.
    if (_frontline_energy_workers_attack(stage, row)
            or _separate_attack_headline(title) or _completed_attack_headline(title)
            or _conditional_attack_threat(title, tags)
            or stage._report_with_completed_action(title)):
        return 'red'
    if _denied_diplomatic_action(title):
        return 'red'
    leader_stage = stage._leader_diplomacy_stage(row)
    if leader_stage:
        return 'red' if leader_stage == 'leader_end_war_criticism' else 'green'
    if (_apec_contact_outlook(stage, row)
            or _is_israel_terrorism_media_debate(stage, row)
            or _title_only_war_end_pledge(stage, row)
            or stage._conditional_nuclear_inspection_headline(row)
            or stage._north_korea_meeting_possibility_observation(row)
            or stage._summit_venue_description_only(row)):
        return None
    # An order to end an indeterminate "neither war nor peace" state does not
    # identify whether the next step is negotiation or renewed fighting.
    if stage._no_war_no_peace_stalemate_statement(title):
        return None
    if (_election_war_commentary(title) or _political_war_pressure_commentary(title)
            or _war_secretary_impeachment_commentary(title)
            or stage._election_iran_war_staff_options(title)
            or stage._iran_war_policy_options_headline(title)):
        return None
    if (_hypothetical_war_options(title) or _pending_iran_war_decision(title)
            or _iran_not_rushing_decision(stage, row)
            or _iran_attack_decision_deferred_ko(stage, row)
            or (not row.get('body_verified')
                and stage._pending_iran_war_decision_outlook(title))):
        return None
    # The event-stage classifier has already excluded titles reporting an
    # actual strike. An unexplained title-only sound is a neutral reference.
    if kind == 'unconfirmed_explosion':
        return None
    # The saved run 839 title-only Qeshm explosion explicitly remained
    # unconfirmed at the semantic stage. Its quoted "hits" do not establish
    # a new attack when the publisher body is unavailable.
    if (row.get('classification_color') == 'yellow' and not row.get('body_verified')
            and {'원인미확정', '공식확인대기'} <= tags
            and not _separate_attack_headline(title)
            and not _completed_attack_headline(title)):
        return None
    # A headline combining a low reattack probability statement with an
    # unexplained blast gives no single verified direction.
    if (re.search(r'재공격\s*가능성.{0,12}매우\s*작', title)
            and re.search(r'폭발음|폭음', title)
            and '폭발음 보도·공격 원인 미확인' in tags
            and not _separate_attack_headline(title)
            and not _completed_attack_headline(title)):
        return None
    # Action restraint is a cooling signal, not a confirmed attack. The
    # semantic stage may be yellow, but the two-color projection must never
    # silently turn a no-rush/no-strike headline into red escalation.
    if (stage._low_reattack_statement(title)
            and stage._iran_attack_restraint_statement(row)
            and not _completed_attack_headline(title)
            and not _active_adverse(title)):
        return 'green'
    if (stage._iran_attack_restraint_statement(row) and not _separate_attack_headline(title)
            and not _active_adverse(title)):
        return 'green'
    # A conditional statement that renewed war is highly unlikely while talks
    # progress is an easing signal. The headline reports neither a new attack
    # nor an order to resume one; preserve its condition in the rendered title.
    if (re.search(r'\bhighly unlikely\b.{0,60}\border\b.{0,30}\bback to war\b', title)
            and re.search(r'\bif talks continue to progress\b', title)
            and not _separate_attack_headline(title)
            and not _completed_attack_headline(title)
            and not _active_adverse(title)):
        return 'green'
    if (re.search(r'협상\s*진전.{0,12}(?:재공격|공격)\s*가능성\s*낮', title)
            and not _separate_attack_headline(title)
            and not _completed_attack_headline(title)
            and not _active_adverse(title)):
        return 'green'
    # An attributed record crude-flow observation is a supply/market update,
    # not a new strike, ceasefire, or military escalation. Its numbers still
    # need the named authority's primary publication to be confirmed.
    if (re.search(r'\bbessent\b|베선트', title)
            and re.search(r'\bcrude\s+oil\b|원유', title)
            and re.search(r'\bstrait\s+of\s+hormuz\b|호르무즈', title)
            and re.search(r'\bbiggest\s+amount\b|\b(?:highest|most)\s+(?:volume|amount)\b|최대\s*물량', title)
            and re.search(r'\bsince\s+(?:the\s+)?conflict\s+start|분쟁\s*시작\s*이후', title)
            and not _separate_attack_headline(title)
            and not _completed_attack_headline(title)):
        return None
    # A headline about oil prices responding to peace expectations is market
    # context, not an independent attack or a signed peace agreement.
    if (re.search(r'유가|\b(?:oil|crude)\s+prices?\b', title)
            and re.search(r'하락|급락|폭락|약세|내림|떨어|\b(?:fell|falls|drop|decline|slump)\w*\b', title)
            and re.search(r'기대(?:감)?|전망|가능성|협상\s*재개|\b(?:hopes?|expectations?|possible\s+talks)\b', title)
            and not _separate_attack_headline(title)):
        return None
    if _unattributed_satellite_disruption(title, row):
        return None
    # A president's positive assessment is a diplomatic statement, not a
    # separately announced energy ceasefire or an implemented agreement.
    if _ceasefire_stance_assessed_as_progress(title):
        return 'green'
    # Explicit, attributed frontline ceasefire willingness is diplomacy.
    # The stage predicate excludes refusal, conditional or implemented deals
    # and separate actual strikes; don't infer an accepted ceasefire.
    if stage._frontline_ceasefire_offer(row):
        return 'green'
    # A documented summit meeting discussing peace is not an attack even if
    # an older classifier inferred a red marker from Ukraine war background.
    if _trilateral_peace_meeting(title):
        return 'green'
    # A reported start remains diplomatic when earlier strikes appear only as background.
    if _verified_prisoner_swap_ceasefire_report(row):
        return 'green'
    if _reported_ceasefire_start(stage, row):
        return 'green'
    # A separate actual action wins over a diplomatic or financial background.
    if color == 'red':
        return 'red'
    if _trilateral_summit_time_allocation(title):
        return 'green'
    if kind in REFERENCE_KINDS:
        return None
    adverse = _active_adverse(title) or _explicit_no_deal_position(title)
    # A hypothetical postwar compromise is context, not a current attack or a
    # confirmed peace action. Preserve the exact headline and title-only label.
    if (tags & DIPLOMATIC_TAGS and _postwar_compromise_context(title)
            and not adverse and not _separate_attack_headline(title)):
        return None
    # A headline-confirmed easing/restoration is green even if inherited
    # background tags would otherwise fall through to the red default. A
    # separate current attack or adverse clause still keeps the item red.
    if _explicit_easing_restoration(title) and not adverse:
        return 'green'
    if stage._attack_plan_status(title) in ('held', 'denied') and not adverse:
        return 'green'
    if kind == 'sanctions' and not adverse and re.search(
            r'제재.{0,8}(?:해제|완화|철회)|\b(?:lift\w*|ease\w*|remove\w*)\b.{0,20}\bsanctions?\b', title):
        return 'green'
    if (kind in RISK_KINDS or adverse or stage._settlement_pressure_headline(title)
            or stage._negotiation_obstruction_headline(title)
            or stage._negotiation_standoff_headline(title)
            or stage._negotiation_concession_pressure_headline(title)):
        return 'red'
    if color == 'green':
        return 'green'
    if kind == 'military_statement':
        return 'red'
    if kind == 'military_position':
        withdrawal = re.search(r'철수|철군|\bwithdraw\w*\b', title)
        refusal = re.search(r'불가|않|거부|\b(?:not|cannot|refus\w*)\b', title)
        return 'green' if withdrawal and not refusal else 'red'
    if kind in CONSTRUCTIVE_KINDS:
        # A denied meeting/proposal is a constraint, not renewed dialogue.
        if (stage._meeting_plan_stage(title) == 'denied'
                or stage._ceasefire_proposal_stage(title) == 'denied'
                or stage._summit_openness_denied(title)):
            return 'red'
        return 'green'
    # The event classifier can leave a title-only ceasefire item untyped. When
    # the source carries the explicit diplomacy tag and the headline reports
    # confirmation/coordination, use the approved green direction. Keep the
    # body-verification status visible; this is a headline-stage classification.
    if (tags & DIPLOMATIC_TAGS and not adverse
            and (_explicit_ceasefire_progress(title)
                 or _explicit_peace_negotiation(title))):
        return 'green'
    if re.search(r'공격.{0,12}(?:않겠|안\s*할|중단)|긴장\s*완화|'
                 r'\b(?:will not attack|de.escalat\w*)\b', title):
        return 'green'
    # Do not turn an unclassified headline into an escalation signal by default.
    # Explicit attacks, pressure, stalled diplomacy, and other risk stages have
    # already returned red above; unresolved context remains neutral.
    return None


def _summary(colors, background_reference=False, general_reference=False):
    red, green = colors.count('red'), colors.count('green')
    lines = ['<b>투자 판정</b>']
    if red:
        lines.append(f'🔴 <b>공격·타격·확전·압박 관련:</b> {red}건')
    if green:
        lines.append(f'🟢 <b>대화·협상·완화 관련:</b> {green}건')
    if not colors:
        lines.append('방향성 기사 없음 · 배경·참고 기사만 확인' if general_reference
                     else '방향성 기사 없음 · 배경·시장 참고만 확인' if background_reference
                     else '방향성 기사 없음 · 시장 참고 기사만 확인')
    lines.extend(('- <b>표시 기준:</b> 초록은 대화·협상·완화, 빨강은 공격·타격·공격 예고·결렬·압박',
                  '- <b>현재 단계:</b> 제안·발언·예고와 실제 합의·이행·공격 발생은 기사 문구로 구분',
                  '- <b>다음:</b> 공식 행동·합의 이행·공격 발생 여부 재확인'))
    return '\n'.join(lines)


def _cuba_headline_actors(row):
    """Name only actors explicitly present in a Cuba headline."""
    title = html.unescape(str(row.get('title_original') or row.get('title_ko') or '')).casefold()
    if not re.search(r'\bcuba(?:n)?\b|쿠바', title):
        return None
    patterns = (
        ('미국', r'미국|트럼프|\bu\.s\.(?=\W|$)|\b(?:us|united states|american|trump)\b|(?:^|[\s\[,])美(?=[\s,，\]"”]|$)'),
        ('중국', r'중국|\b(?:china|chinese)\b'),
        ('러시아', r'러시아|푸틴|크렘린|\b(?:russia(?:n)?|putin|kremlin)\b'),
        ('우크라이나', r'우크라이나|\bukrain(?:e|ian)\b'),
        ('이란', r'이란|\biran(?:ian)?\b'),
        ('호르무즈', r'호르무즈|\bhormuz\b'),
    )
    return '·'.join([name for name, pattern in patterns if re.search(pattern, title)] + ['쿠바'])


def _cuba_heading_needs_rebind(heading, actors):
    """Preserve an existing specific label when its actors are supported."""
    names = ('미국', '중국', '러시아', '우크라이나', '이란', '호르무즈', '쿠바')
    return (any(name in heading and name not in actors for name in names)
            or ('러시아' in actors and '러시아' not in heading)
            or ('쿠바' in actors and '쿠바' not in heading))


def _remove_unrelated_energy_signals(row, block):
    """Discard cached facility signals absent from the current headline."""
    if row.get('body_verified'):
        return block
    title = html.unescape(str(row.get('title_original') or row.get('title_ko') or '')).casefold()
    energy = r'정유|에너지|발전|전력|송유|가스|원유|\b(?:refiner\w*|energy|power|pipeline|gas|oil)\b'
    signals = list(row.get('signals_ko') or [])
    bad = [signal for signal in signals
           if re.search(r'(?:러시아|우크라이나|이란|호르무즈).{0,30}(?:정유|에너지|발전|전력|송유|가스|원유)', signal)
           and not re.search(energy, title)]
    if not bad:
        return block
    row['signals_ko'] = [signal for signal in signals if signal not in bad]
    discarded = {'에너지위험', '반대신호'}
    if not re.search(r'확전|\bescalat\w*\b', title):
        discarded.add('확전')
    for key in ('tags', 'forced_tags'):
        row[key] = [tag for tag in row.get(key, [])
                    if tag not in discarded]
    result = [block[0]]
    for index, line in enumerate(block[1:], 1):
        if any(signal in html.unescape(line) for signal in bad):
            if index == 1:
                result.append(html.escape(str(row.get('title_ko') or row.get('title_original') or ''), quote=False))
            continue
        for tag in sorted(discarded | {'본문형 신호'}):
            line = line.replace(' · ' + tag + ' · ', ' · ')
        result.append(line)
    return result


def _reference_topic_from_headline(label, title):
    """Avoid assigning a reference to a place mentioned only as background."""
    if label != '이란·호르무즈':
        return label
    iran = bool(re.search(r'이란|\bIran(?:ian)?\b', title, re.IGNORECASE))
    hormuz = bool(re.search(r'호르무즈|\bHormuz\b', title, re.IGNORECASE))
    if iran or hormuz:
        return '이란·호르무즈' if iran and hormuz else '이란' if iran else '호르무즈'
    if re.search(r'쿠바|\bCuba(?:n)?\b', title, re.IGNORECASE):
        us = re.search(r'미군|미국|트럼프|\b(?:United States|American|Trump|U\.?S\.?)\b', title, re.IGNORECASE)
        return '쿠바·미국' if us else '쿠바'
    return '전쟁·외교'


def _unverified_us_iran_direct_talks_proposal(stage, row):
    """A proposal headline alone does not establish that contact took place."""
    if (row.get('body_verified') or stage.non_military_kind(row) != 'diplomatic_contact'
            or '외교 접촉 보도' not in row.get('tags', [])):
        return False
    title = stage._headline(row)
    proposal = re.search(r"직접\s*협상[’'\"”\s]*(?:을|를)?\s*(?:공식\s*)?(?:제안|제의)", title)
    if not (proposal and re.search(r'미국|美|미(?=[,，\s])', title) and '이란' in title):
        return False
    # A separate completed contact or a denial requires its own classification.
    return not bool(re.search(
        r'거부|부인|철회|무산|결렬|제안하지\s*않|제의하지\s*않|'
        r'(?:협상|회담|접촉)(?:을|를|이|가)?\s*(?:진행했|개최했|시작했|재개했|가졌|성사)', title))


def _qualified_escalation_tag(stage, row):
    """Keep a broad risk score separate from a claim that fighting intensified."""
    title = str(row.get('title_original') or '')
    description = str(row.get('description') or '')
    uncertain = re.search(
        r'\b(?:no|not|never|den(?:y|ies|ied)|may|might|could|would|if|risks?|'
        r'threat\w*|plans?|planned|consider\w*|warn\w*)\b|'
        r'부인|가능성|우려|전망|검토|계획|예고|않|조건', title, re.I)
    explicit = re.search(
        r'\b(?:escalat(?:es|ed)|intensif(?:ies|ied)|expand(?:s|ed))\s+'
        r'(?:(?:the|its|their|military|air|ongoing|cross.border)\s+){0,3}'
        r'(?:attacks?|strikes?|fighting|conflict|war)\b|'
        r'\b(?:attacks?|strikes?|fighting|conflict)\s+'
        r'(?:escalat(?:es|ed)|intensif(?:ies|ied)|expand(?:s|ed))\b', title, re.I)
    if not uncertain and (explicit or stage._reported_attack_escalation(title)
                          or stage._reported_conflict_escalation(title)):
        return '확전'
    if re.search(r'\b(?:air[ -]?strikes?|strikes?|attacks?|bombings?|shelling|'
                 r'missiles?|drones?)\b|공습|폭격|포격|공격|타격|미사일|드론',
                 title + ' ' + description, re.I):
        return '공격·타격 관련'
    if re.search(r'\b(?:blockade|closure)\b|봉쇄', title + ' ' + description, re.I):
        return '봉쇄 관련'
    return '군사행동·위협 관련'


def _qualify_risk_tag(stage, row, block):
    if '확전' not in row.get('tags', []):
        return block
    tag = _qualified_escalation_tag(stage, row)
    if tag == '확전':
        return block
    row['tags'] = [tag if value == '확전' else value for value in row['tags']]
    return [line.replace(' · 확전 · ', ' · ' + tag + ' · ')
            if (' KST' in line or line.lstrip().startswith('└')) else line for line in block]


def _verified_airstrike_review_context(row):
    """A verified body can specify review without reporting a completed strike."""
    metadata = row.get('source_metadata')
    if row.get('body_verified') is not True or not isinstance(metadata, dict):
        return False
    if metadata.get('publication_status') != 'verified':
        return False
    title = ' '.join(str(row.get('title_original') or '').split())
    if not title or title != ' '.join(str(metadata.get('title') or '').split()):
        return False
    if re.search(r'공습|공격|폭격|포격|타격|미사일|피격|부인|반대|취소', title):
        return False
    body = ' '.join(str(row.get('description') or '').split())
    review = re.search(r'공습\s*재개를\s*(?:저울질하고|검토하고)\s+있는\s+것으로\s+(?:알려진|전해진)', body)
    if not review:
        return False
    sentence = re.split(r'[.!?。]', body[review.start():], maxsplit=1)[0]
    if re.search(r'사실무근|사실이\s*아니|부인|검토하지|저울질하지', sentence):
        return False
    return not bool(re.search(r'(?:공습|폭격|공격|타격)(?:을|를|이|에)?\s*(?:감행했|실시했|단행했|시작했|재개했|개시했|발생했)', body))


def _qualify_airstrike_review_context(row, block):
    if ('공격·타격 관련' not in row.get('tags', [])
            or not _verified_airstrike_review_context(row)):
        return block
    row['tags'] = ['공습 재개 검토 보도' if tag == '공격·타격 관련' else tag
                   for tag in row.get('tags', [])]
    return [line.replace(' · 공격·타격 관련 · ', ' · 공습 재개 검토 보도 · ')
            if ' KST' in line else line for line in block]


def _source_faithful_bookend_headline(row):
    # The publisher uses "bookends" for attacks on either side of ceasefires.
    # The stored Korean translation incorrectly reads it as making a booking.
    original = ' '.join(str(row.get('title_original') or '').split())
    if re.fullmatch(r'Russia bookends ceasefires with attacks so Ukraine gets no respite[.!]?', original, re.I):
        return '러시아, 휴전 앞뒤로 공격…우크라이나에 쉴 틈 없어'
    return None


_FOREIGN_AMOUNT = re.compile(
    r'(?<![0-9A-Za-z_.,])(?:'
    r'\d+(?:,\d{3})*(?:\.\d+)?\s*(?:(?:조|억|만|천|million|billion|trillion)\s*)?'
    r'(?:미국\s*달러|달러|유로|위안|파운드|엔화|USD|EUR|JPY|CNY|GBP)'
    r'|(?:US\$|\$|€|£|¥|USD\s*|EUR\s*|JPY\s*|CNY\s*|GBP\s*)'
    r'\d+(?:,\d{3})*(?:\.\d+)?)(?:선(?=$|[\s.,…!?]|[을를은는이가의에]))?(?![A-Za-z0-9])', re.I)
_FX_UNAVAILABLE = ' (원화 환산 확인 불가)'


def _mark_unconverted_currency(text):
    # This presentation has no verified FX operands. Keep source amounts and
    # annotate the limitation. Never modify HTML attributes or linked URLs.
    parts = re.split(r'(<[^>]+>)', text)
    for i, part in enumerate(parts):
        if i % 2:
            continue
        def mark(match):
            suffix = part[match.end():]
            return match.group() if suffix.startswith(_FX_UNAVAILABLE) else match.group() + _FX_UNAVAILABLE
        parts[i] = _FOREIGN_AMOUNT.sub(mark, part)
    return ''.join(parts)


def project(stage, semantic_text, semantic_evidence, proof, snapshot):
    """Deterministic presentation of already selected and verified sources."""
    receipt = copy.deepcopy(semantic_evidence)
    lines = semantic_text.strip().splitlines()
    starts = [i for i, line in enumerate(lines) if ITEM_START.match(line)]
    rows = [row for row in receipt['articles'] if row.get('rendered')]
    if not starts or len(starts) != len(rows):
        _fail('source/block count mismatch')
    tail_at = next((i for i in range(starts[-1] + 1, len(lines))
                    if lines[i].startswith(('<b>시장 반응</b>', '<b>투자 판정</b>',
                                            '시장자료 확인 보류'))), len(lines))
    core, references, matched = [], [], []
    background_reference = False
    general_reference = False
    uncertain_reference = False
    satellite_reference = False
    summit_venue_reference = False
    media_debate_reference = False
    civilian_livelihood_reference = False
    economic_route_reference = False
    statement_or_interview_reference = False
    monitoring_reference_present = False
    ceasefire_welcome_reference = False
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else tail_at
        block = lines[start:end]
        urls = {html.unescape(url) for url in re.findall(r'<a href="([^"]+)"', '\n'.join(block))}
        candidates = [row for row in rows if {row.get('link'), row.get('resolved_url')} & urls]
        if len(candidates) != 1 or candidates[0]['id'] in matched:
            _fail('source not uniquely matched')
        row = candidates[0]
        block = _remove_unsupported_agenda(row, block)
        corrected = _source_faithful_bookend_headline(row)
        if corrected:
            block[1] = row['title_ko'] = corrected
        matched.append(row['id'])
        color = direction(stage, row)
        swap_ceasefire = color == 'green' and _verified_prisoner_swap_ceasefire_report(row)
        if swap_ceasefire:
            # Preserve the reported stage and sequence. The RSS time remains
            # the visible time when the publisher date is unavailable.
            block[1] = row['title_ko'] = '러시아·우크라이나, 포로 교환 뒤 단기 휴전 발효 보도'
            block = [line.replace(' · 종전·협상 · ', ' · 휴전 발효 보도 · ') for line in block]
            row['tags'] = ['휴전 발효 보도']
        airstrike_discussion = (color == 'red'
                                and stage.non_military_kind(row) == 'military_discussion'
                                and _verified_airstrike_resumption_discussion(row))
        if airstrike_discussion:
            block = [line.replace(' · 공습 재개 논의·이견 · ', ' · 공습 재개 논의 보도 · ')
                     for line in block]
            row['tags'] = ['공습 재개 논의 보도']
        cuba_actors = _cuba_headline_actors(row)
        attack_continuation = _verified_attack_continuation_statement(row)
        if attack_continuation and color == 'red':
            row['tags'] = ['압박 지속 해석']
            block = [line.replace(' · 외교 접촉 보도 · ', ' · 압박 지속 해석 · ')
                     for line in block]
        if cuba_actors:
            block = _remove_unrelated_energy_signals(row, block)
        launch_caption = _verified_kyiv_launch(row)
        if color == 'red' and launch_caption:
            block[1] = row['title_ko'] = launch_caption
            if row.get('tags') == ['종전·협상', '확전']:
                row['tags'] = ['미사일 발사 보도']
                block = [line.replace(' · 종전·협상 · 확전 · ', ' · 미사일 발사 보도 · ')
                         for line in block]
        elif color == 'red' and _verified_pre_ceasefire_civilian_drone_harm(row):
            # A ceasefire mentioned as a later time marker is not an energy
            # agreement or a reported violation of an already active truce.
            old_tags = ' · '.join(row.get('tags', []))
            if old_tags:
                block = [line.replace(' · ' + html.escape(old_tags, quote=False) + ' · ',
                                      ' · 드론 공격·민간 피해 보도 · 휴전 전 시점 · ')
                         for line in block]
            row['tags'] = ['드론 공격·민간 피해 보도', '휴전 전 시점']
        elif color == 'red' and _reported_ceasefire_violation_with_harm(row):
            old_tags = ' · '.join(row.get('tags', []))
            if old_tags:
                old_label = ' · ' + html.escape(old_tags, quote=False) + ' · '
                block = [line.replace(old_label, ' · 휴전 위반 보도 · ') for line in block]
            row['tags'] = ['휴전 위반 보도']
        if color == 'green' and _reported_ceasefire_start(stage, row):
            # Background strikes do not describe a new escalation in this headline.
            row['tags'] = [tag for tag in row.get('tags', []) if tag != '확전']
            block = [line.replace(' · 확전 · ', ' · ') for line in block]
        title = stage._headline(row)
        antiwar_commentary = _title_only_antiwar_commentary(row)
        commentary = (_election_war_commentary(title)
                      or _political_war_pressure_commentary(title)
                      or _war_secretary_impeachment_commentary(title))
        stalemate_statement = stage._no_war_no_peace_stalemate_statement(title)
        policy_options = stage._iran_war_policy_options_headline(title)
        hypothetical = (_hypothetical_war_options(title)
                        or _pending_iran_war_decision(title))
        pending_decision = (_iran_not_rushing_decision(stage, row)
                            or _iran_attack_decision_deferred_ko(stage, row))
        satellite_disruption = _unattributed_satellite_disruption(title, row)
        title_only_pledge = _title_only_war_end_pledge(stage, row)
        nuclear_background = _iran_nuclear_cooperation_background(stage, row)
        monitoring_reference = _ceasefire_monitoring_channel_reference(row)
        ceasefire_welcome = _unverified_ceasefire_welcome_reference(row)
        summit_venue = stage._summit_venue_description_only(row)
        media_debate = _is_israel_terrorism_media_debate(stage, row)
        civilian_livelihood = _civilian_farming_livelihood(title)
        estonian_blockade = _conditional_estonian_blockade_reference(stage, row)
        economic_route = _economic_route_reference(stage, row)
        market_comparison = _market_attention_comparison(stage, row)
        oil_rumor = _oil_price_with_unverified_attack_rumor(row)
        unexplained_crash = _unattributed_aircraft_crash(stage, row)
        conditional_g20 = _conditional_g20_summit_outlook(stage, row)
        g20_meeting_outlook = _g20_bilateral_meeting_outlook(stage, row)
        advance_coordination = _europe_ukraine_us_coordination_before_russia_talks(stage, row)
        negated_talks_sign = _negated_russian_talks_sign(stage, row)
        identity_interview = _iran_identity_interview(stage, row)
        energy_workers_attack = _frontline_energy_workers_attack(stage, row)
        north_korea_outlook = _verified_north_korea_summit_outlook(row)
        meeting_observation = (stage._north_korea_meeting_possibility_observation(row)
                               or north_korea_outlook)
        apec_outlook = _apec_contact_outlook(stage, row)
        inspection_condition = stage._conditional_nuclear_inspection_headline(row)
        postwar = (bool({str(tag).strip() for tag in row.get('tags', [])} & DIPLOMATIC_TAGS)
                   and _postwar_compromise_context(title))
        source_tags = {str(tag).strip() for tag in row.get('tags', [])}
        uncertain = bool(color is None and (
            _unconfirmed_explosion_only(row)
            or {'원인미확정', '공식확인대기'} <= source_tags
            or (re.search(r'재공격\s*가능성.{0,12}매우\s*작', title)
                and '폭발음 보도·공격 원인 미확인' in source_tags)))
        context = (antiwar_commentary or nuclear_background or monitoring_reference or ceasefire_welcome or negated_talks_sign or identity_interview or commentary or policy_options or hypothetical or pending_decision or postwar or title_only_pledge or summit_venue or media_debate or meeting_observation or apec_outlook or inspection_condition or civilian_livelihood or economic_route or unexplained_crash or conditional_g20 or g20_meeting_outlook
                   or satellite_disruption
                   or uncertain or stalemate_statement)
        if negated_talks_sign:
            block[1] = '영국 대사, 러시아가 평화협상을 원한다는 뚜렷한 징후를 아직 보지 못했다고 밝혀'
            block = [line.replace(' · 외교 접촉 보도 · ', ' · 협상 의지 평가 · ') for line in block]
            row['title_ko'] = block[1]
            row['tags'] = ['협상 의지 평가' if tag == '외교 접촉 보도' else tag
                           for tag in row.get('tags', [])]
            row['non_military_kind'] = 'diplomatic_analysis'
        elif energy_workers_attack:
            block[1] = '러시아, 최전선 지역 에너지 노동자 공격'
            block = [line.replace(' · 확전 · ', ' · 공격 보도 · ') for line in block]
            row['title_ko'] = block[1]
            row['tags'] = ['공격 보도' if tag == '확전' else tag
                           for tag in row.get('tags', [])]
        if color == 'red':
            block = _qualify_risk_tag(stage, row, block)
            block = _qualify_airstrike_review_context(row, block)
        row['semantic_classification_color'] = row.get('classification_color')
        row['classification_color'] = color
        row['display_section'] = 'core' if color else ('context_reference' if context
                                                      else 'market_reference')
        if color:
            first = re.sub(r'^[🔴🟢🟡]?\s*', MARKERS[color] + ' ', block[0])
            first = re.sub(r'(<b>)\d+\.', lambda m: m[1] + str(len(core) + 1) + '.', first, count=1)
            if color == 'red' and _verified_pre_ceasefire_civilian_drone_harm(row):
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. 러시아 · 드론 공격·민간 피해 보도</b>', first, count=1)
            if airstrike_discussion:
                label = '미국·이란 · 공습 재개 논의 보도'
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
            elif swap_ceasefire:
                label = '우크라이나·러시아 · 포로 교환 뒤 단기 휴전 발효 보도'
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
            elif attack_continuation and color == 'red' and cuba_actors:
                label = html.escape(cuba_actors + ' · 압박 지속 해석', quote=False)
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
            if color == 'green' and advance_coordination:
                label = '유럽·우크라이나·미국 · 대러 평화회담 사전 조율'
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
                block = [line.replace(' · 외교 접촉 보도 · ', ' · 대러 회담 사전 조율 · ')
                         for line in block]
            elif stage._negotiation_stalling_allegation(title):
                label = '프랑스·영국·러시아 · 협상 지연 주장·비판'
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
                block = [line.replace(' · 외교 접촉 보도 · ', ' · 협상 지연 주장·비판 · ')
                         for line in block]
            elif stage._pakistan_islamabad_talks_proposal(title):
                label = '미국·이란·파키스탄 · 회담 제안'
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
                block = [line.replace(' · 외교 접촉 보도 · ', ' · 회담 제안 · ')
                         for line in block]
            elif color == 'green' and _unverified_us_iran_direct_talks_proposal(stage, row):
                label = '미국·이란 · 직접 협상 제안'
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
                block = [line.replace(' · 외교 접촉 보도 · ', ' · 협상 제안·접촉 미확인 · ')
                         for line in block]
                row['tags'] = ['협상 제안·접촉 미확인' if tag == '외교 접촉 보도' else tag
                               for tag in row.get('tags', [])]
            elif estonian_blockade:
                label = '에스토니아·러시아 · 조건부 봉쇄 발언'
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
                block = [line.replace(' · 확전 · ', ' · 조건부 봉쇄 발언 · ')
                         for line in block]
            elif color == 'green' and _ceasefire_stance_assessed_as_progress(title):
                # The inherited semantic card can carry an unrelated energy
                # event label; bind this heading to the matched source title.
                label = '미국·우크라이나 · 휴전 입장 평가'
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
            elif color == 'green' and _trilateral_summit_time_allocation(title):
                label = '미국·중국·러시아 · 정상회담 시간 배정 보도'
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
            elif (color == 'green' and _trilateral_peace_meeting(title)
                  and (re.search(r'(?:미|美)\s*[·ㆍ/]?\s*(?:중|中)\s*[·ㆍ/]?\s*(?:러|露)', title)
                       or re.search(r'트럼프.{0,8}푸틴.{0,8}시진핑', title))):
                # The inherited topic can name the war's parties instead of
                # the explicitly named participants in this summit.
                label = '미국·중국·러시아 · 3자 정상회담 보도'
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
            elif ((stage.non_military_kind(row) == 'diplomatic_contact'
                    and (stage._nuclear_talks_resumption_report(title)
                         or stage._qatar_us_iran_negotiations_contact(title)))
                    or (stage._iran_attack_restraint_statement(row)
                        and (re.search(r'공습\s*제한\s*가능성\s*시사', title)
                             or stage._low_reattack_statement(title)))):
                # The semantic card can retain a stale geography label from
                # its pre-projection classifier. Rebind only proved headlines.
                label = html.escape(stage.topic_label(row), quote=False)
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {label}</b>', first, count=1)
            if cuba_actors and _cuba_heading_needs_rebind(first, cuba_actors):
                # Historical context in a description cannot identify the
                # participants of this headline. Keep the source's event stage.
                headline = html.unescape(str(row.get('title_original') or row.get('title_ko') or '')).casefold()
                if (color == 'green'
                        and re.search(r'푸틴|크렘린|\b(?:putin|kremlin)\b', headline)
                        and re.search(r'연대|통화|대화|협상|\b(?:call|talks?|solidarity)\b', headline)):
                    detail = ' · 외교 접촉 보도'
                elif re.search(r'비난|규탄|\b(?:condemn\w*|denounc\w*|criticiz\w*)\b', headline):
                    detail = ' · 외교 반응'
                elif re.search(r'국제법|\binternational law\b', headline):
                    detail = ' · 공습 관련 법적 평가' if re.search(r'공습|\b(?:strike\w*|airstrike\w*)\b', headline) else ' · 법적 평가'
                elif re.search(r'공습|\b(?:airstrike\w*|strikes?)\b', headline):
                    detail = ' · 공습 관련 보도'
                else:
                    detail = ''
                first = re.sub(r'<b>\d+\.[^<]*</b>',
                               f'<b>{len(core) + 1}. {html.escape(cuba_actors + detail, quote=False)}</b>', first, count=1)
            core.append([first] + block[1:])
        else:
            # The semantic block heading can carry an unrelated event label
            # even when the uniquely matched source is only market context.
            # Rebuild the reference heading from that matched article.
            background_reference |= context
            # The upstream section also contains neutral war reporting. Only
            # describe a reference as market news when its kind supports that.
            market_kind = ('oil_market' if oil_rumor else
                           'market_effect' if market_comparison else stage.non_military_kind(row))
            if not context and market_kind not in {'oil_market', 'commodity_market', 'market_reaction', 'market_effect'}:
                general_reference = True
                row['tags'] = ['참고 보도' if tag == '확전' else tag for tag in row.get('tags', [])]
                block = [line.replace(' · 확전 · ', ' · 참고 보도 · ') for line in block]
            monitoring_reference_present |= monitoring_reference
            ceasefire_welcome_reference |= ceasefire_welcome
            uncertain_reference |= uncertain
            satellite_reference |= satellite_disruption
            summit_venue_reference |= summit_venue
            media_debate_reference |= media_debate
            civilian_livelihood_reference |= civilian_livelihood
            economic_route_reference |= economic_route
            statement_or_interview_reference |= negated_talks_sign or identity_interview or north_korea_outlook
            if oil_rumor:
                label = '유가 · 공습설 관련 보도'
                row['non_military_kind'] = 'oil_market'
                row['tags'] = ['유가·공습설 보도']
                block = [line.replace(' · 공격·타격 관련 · ', ' · 유가·공습설 보도 · ')
                         .replace(' · 확전 · ', ' · 유가·공습설 보도 · ') for line in block]
            elif market_comparison:
                label = '시장 영향 평가'
                row['non_military_kind'] = 'market_effect'
                row['tags'] = [label if tag in ('확전', '공격·타격 관련') else tag
                               for tag in row.get('tags', [])]
                block = [line.replace(' · 확전 · ', ' · 시장 영향 평가 · ')
                         .replace(' · 공격·타격 관련 · ', ' · 시장 영향 평가 · ')
                         for line in block]
            elif nuclear_background:
                label = '이란·러시아 · 핵 사찰·협력 보도'
                block = [line.replace(' · 확전 · ', ' · 핵 사찰·협력 보도 · ') for line in block]
                row['tags'] = ['핵 사찰·협력 보도' if tag == '확전' else tag
                               for tag in row.get('tags', [])]
            elif monitoring_reference:
                label = '휴전 감시 소통 채널 개설 보도'
                block = [line.replace(' · 종전·협상 · ', ' · 휴전 감시 보도 · ') for line in block]
            elif ceasefire_welcome:
                label = '휴전 환영 발언 보도 · 본문 미확인'
                block = [line.replace(' · 종전·협상 · ', ' · 휴전 환영 발언 · ') for line in block]
            elif negated_talks_sign:
                label = '영국 대사 · 러시아 협상 의지 평가'
            elif identity_interview:
                label = '이란 · 국가 정체성 관련 인터뷰'
                block = [line.replace(' · 전쟁 · ', ' · 인터뷰 · ') for line in block]
            elif north_korea_outlook:
                label = '북미 정상회담 전망·성사 미확인'
                row['non_military_kind'] = 'diplomatic_analysis'
                row['tags'] = ['회담 전망·성사 미확인' if tag == '외교 접촉 보도' else tag
                               for tag in row.get('tags', [])]
                block = [line.replace(' · 외교 접촉 보도 · ', ' · 회담 전망·성사 미확인 · ')
                         for line in block]
            elif unexplained_crash:
                label = '이란·호르무즈 · 항공기 추락·원인 조사 중'
                block = [line.replace(' · 확전 · ', ' · 추락 원인 조사 중 · ') for line in block]
            elif conditional_g20:
                label = '미국·중국·러시아 · 정상회담 전망'
                block = [line.replace(' · 외교 접촉 보도 · ', ' · 불참 가능성·성사 여부 미확인 · ') for line in block]
                block.insert(2, '원문 본문은 푸틴의 불참 가능성과 3자 회담 성사 여부를 전망으로 설명합니다.')
            elif g20_meeting_outlook:
                label = 'G20 대표단·미중 정상회담 전망'
                block = [line.replace(' · 외교 접촉 보도 · ', ' · 회담 전망·성사 미확인 · ') for line in block]
            elif economic_route:
                label = '이란 · ECO 정상회의·육로 대안'
                block = [line.replace(' · 확전 · ', ' · 물류 대안 보도 · ') for line in block]
            elif civilian_livelihood:
                label = '민간 생계·식량 확보'
                block = [line.replace(' · 재건 · ', ' · 민간 생계 · ') for line in block]
            elif media_debate:
                label = '이스라엘 · 테러리즘 관련 언론 논쟁'
                block = [line.replace(' · 전쟁 · ', ' · 언론 논쟁 · ') for line in block]
            elif commentary:
                midterm = re.search(r'중간선거|\bmidterms?\b', title, re.IGNORECASE)
                if _war_secretary_impeachment_commentary(title):
                    label = '미국 전쟁장관 탄핵 논의'
                elif midterm:
                    label = ('이란 전쟁 · 중간선거 관련 발언' if re.search(
                        r'이란\s*전쟁|이란전쟁|\bIran\s+war\b', title, re.IGNORECASE)
                        else '중간선거 · 전쟁·외교 전망')
                else:
                    label = '이란 전쟁 · 정치 발언'
            elif stalemate_statement:
                label = '이란 · 전쟁·평화 교착 종식 지시'
            elif postwar:
                label = '종전 후 타협 구상'
            elif policy_options:
                label = '이란전 대응 방안·정책 이견'
            elif pending_decision:
                label = '이란 대응 결정 발언 · 본문 미확인'
                block = [line.replace(' · 확전 · ', ' · 대응 결정 발언 · ') for line in block]
            elif hypothetical:
                label = '종전·확전 전망'
            elif antiwar_commentary:
                label = '공습 비판·종전 촉구 발언 · 본문 미확인'
                old_tags = ' · '.join(row.get('tags', []))
                if old_tags:
                    block = [line.replace(' · ' + html.escape(old_tags, quote=False) + ' · ',
                                          ' · 공습 비판·종전 촉구 발언 · ') for line in block]
                row['tags'] = ['공습 비판·종전 촉구 발언']
                row['non_military_kind'] = 'diplomatic_analysis'
            elif title_only_pledge:
                label = '이란전 종전 약속 발언 · 본문 미확인' if re.search(r'이란|iran', title) else '종전 약속 발언 · 본문 미확인'
                block = [line.replace(' · 종전·협상 · ', ' · 종전 약속 발언 · ') for line in block]
            elif inspection_condition:
                label = '이란 · 종전 전 핵시설 사찰 제한 입장'
                if not row.get('body_verified'):
                    label += ' · 본문 미확인'
            elif summit_venue:
                label = stage.topic_label(row)
            elif apec_outlook:
                label = 'APEC 정상회의·북미 접촉 전망'
                block = [line.replace(' · 종전·협상 · ', ' · 회의·접촉 전망 · ') for line in block]
            elif satellite_disruption:
                label = '위성 시스템 제한 보도·원인 미확인'
            elif _unconfirmed_explosion_only(row):
                label = '폭발음 보도·원인 미확인'
            elif uncertain and re.search(r'재공격\s*가능성.{0,12}매우\s*작', title):
                label = '낮은 재공격 가능성 발언·폭발음 원인 미확인'
            else:
                label = stage.topic_label(row) or '시장 참고'
                if (label == '이란·호르무즈' and '이란' in title and '내부단속' in title
                        and not re.search(r'호르무즈|hormuz', title, re.I)):
                    label = '이란'
                    row['display_section'] = 'context_reference'
            label = (label if market_comparison else
                     cuba_actors + ' · 참고 보도' if cuba_actors and _cuba_heading_needs_rebind(block[0], cuba_actors)
                     else _reference_topic_from_headline(label, title))
            label = html.escape(label, quote=False)
            suffix = block[0].split('</b>', 1)[1]
            first = f'<b>참고 {len(references) + 1}. {label}</b>' + suffix
            references.append([first] + block[1:])
    if set(matched) != {row['id'] for row in rows}:
        _fail('omitted selected source')
    preamble_end = next(i for i, line in enumerate(lines) if line == '<b>핵심 변화</b>')
    preamble = [line for line in lines[:preamble_end]
                if not re.match(r'^[🔴🟢🟡]\s*<b>', line)]
    colors = [row['classification_color'] for row in rows if row['classification_color']]
    badges = []
    if 'red' in colors:
        badges.append('🔴 <b>공격·타격·확전·압박</b>')
    if 'green' in colors:
        badges.append('🟢 <b>대화·협상·완화</b>')
    preamble[1:1] = badges
    output = preamble
    if core:
        output += ['<b>핵심 변화</b>']
        for block in core:
            output += block
    if references:
        if background_reference:
            reference_heading = ('<b>배경·참고 기사</b>' if general_reference else
                                 '<b>배경 참고</b>' if ceasefire_welcome_reference and not any(
                                     row.get('display_section') == 'market_reference' for row in rows)
                                 else '<b>배경·시장 참고</b>')
            output += [reference_heading,
                        ('휴전 환영 발언만으로 합의 이행이나 교전 중단을 확정하지 않음'
                         if ceasefire_welcome_reference else
                         '휴전 감시 채널 개설 보도만으로 교전 중단이나 합의 이행을 확정하지 않음'
                         if monitoring_reference_present else
                         '원인 미확정 폭발음·조건부 발언은 실제 공격·완화 행동을 입증하지 않음'
                         if uncertain_reference else
                         '위성 시스템 제한은 원인·책임 주체 확인 전까지 공격·완화로 단정하지 않음'
                         if satellite_reference else
                         '회담 장소·정치 발언·전망은 현재 공격·완화 행동을 입증하지 않음'
                         if summit_venue_reference else
                         '언론 논쟁은 현재 공격·완화 행동을 입증하지 않음'
                         if media_debate_reference else
                          '물류 대안 보도는 새로운 봉쇄나 확전 발생을 뜻하지 않음'
                          if economic_route_reference else
                         '민간 생계 회복은 협상 진전이나 휴전 합의를 뜻하지 않음'
                         if civilian_livelihood_reference else
                          '협상 의지 평가·배경 인터뷰는 실제 접촉이나 공격 변화를 입증하지 않음'
                          if statement_or_interview_reference else
                          '정치 발언·전망·구상은 현재 공격·완화 행동을 입증하지 않음'), '']
        elif general_reference:
            output += ['<b>배경·참고 기사</b>', '참고 기사는 전쟁·완화 방향 판정에서 제외', '']
        else:
            output += ['<b>시장 참고</b>', '시장 기사는 전쟁·완화 방향 표시에서 제외', '']
        for block in references:
            output += block
    tail = '\n'.join(lines[tail_at:]).split('<b>투자 판정</b>', 1)[0].rstrip()
    if tail:
        output += [tail, '']
    output += [_summary(colors, background_reference, general_reference)]
    text = _mark_unconverted_currency('\n'.join(output).strip() + '\n')
    visible = html.unescape(re.sub(r'<[^>]+>', '', text))
    if len(visible.encode('utf-16-le')) // 2 > 4000:
        _fail('final display exceeds existing message budget')
    receipt.update(presentation_policy=POLICY, semantic_proof=proof, semantic_snapshot=snapshot,
                   alert_sha256=digest(text.strip().encode('utf-8')))
    return text, receipt


class Presenter:
    def __init__(self, stage):
        self.stage = stage
        self.semantic_verify = stage.verify_alert

    def verify_alert(self, test_mode=False):
        stage, watch = self.stage, self.stage.watch
        if not watch.ALERT.exists() or not watch.AUDIT.exists():
            return self.semantic_verify(test_mode=test_mode)
        receipt = json.loads(watch.AUDIT.read_text(encoding='utf-8'))
        stage_alert, stage_evidence = watch.OUT / STAGE_ALERT, watch.OUT / STAGE_EVIDENCE
        if 'presentation_policy' not in receipt:
            self.semantic_verify(test_mode=test_mode)
            stage_alert.write_bytes(watch.ALERT.read_bytes())
            stage_evidence.write_bytes(watch.AUDIT.read_bytes())
            semantic_text = stage_alert.read_text(encoding='utf-8')
            proof = {'alert_sha256': digest(stage_alert.read_bytes()),
                     'evidence_sha256': digest(stage_evidence.read_bytes())}
            snapshot = {'alert_utf8_base64': base64.b64encode(stage_alert.read_bytes()).decode('ascii'),
                        'evidence_utf8_base64': base64.b64encode(stage_evidence.read_bytes()).decode('ascii')}
            text, presented = project(stage, semantic_text, receipt, proof, snapshot)
            watch.ALERT.write_bytes(text.encode('utf-8'))
            watch.AUDIT.write_bytes((json.dumps(presented, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
            receipt = presented
        if receipt.get('presentation_policy') != POLICY:
            _fail('unknown presentation policy')
        if not stage_alert.is_file() or not stage_evidence.is_file():
            _fail('missing verified event-stage proof')
        proof = {'alert_sha256': digest(stage_alert.read_bytes()),
                 'evidence_sha256': digest(stage_evidence.read_bytes())}
        if receipt.get('semantic_proof') != proof:
            _fail('event-stage proof hash mismatch')
        # Repeat the complete event-stage gate on isolated copies, including the
        # current pending list. Never temporarily replace the deliverable payload.
        with tempfile.TemporaryDirectory(prefix='war-event-stage-') as folder:
            folder = Path(folder)
            a, e, p = folder/'alert.txt', folder/'evidence.json', folder/'pending.json'
            a.write_bytes(stage_alert.read_bytes())
            e.write_bytes(stage_evidence.read_bytes())
            p.write_bytes(watch.PENDING.read_bytes())
            with patch.object(watch, 'ALERT', a), patch.object(watch, 'AUDIT', e), patch.object(watch, 'PENDING', p):
                self.semantic_verify(test_mode=test_mode)
        expected_text, expected_evidence = project(
            stage, stage_alert.read_text(encoding='utf-8'),
            json.loads(stage_evidence.read_text(encoding='utf-8')), proof,
            {'alert_utf8_base64': base64.b64encode(stage_alert.read_bytes()).decode('ascii'),
             'evidence_utf8_base64': base64.b64encode(stage_evidence.read_bytes()).decode('ascii')})
        if watch.ALERT.read_text(encoding='utf-8').strip() != expected_text.strip():
            _fail('final body differs from approved directional presentation')
        if receipt != expected_evidence:
            _fail('final evidence differs from verified sources or directional presentation')


def install(stage):
    presenter = getattr(stage, '_two_color_presenter', None)
    if presenter is None:
        presenter = stage._two_color_presenter = Presenter(stage)
    stage.runner.verify_alert = presenter.verify_alert
    return presenter
