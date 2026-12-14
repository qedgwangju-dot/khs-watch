"""No-send regression for verified same-event aliases."""
import json
import robot_watch_lg_cert_alias_dec14 as a
import physical_ai_watch_airan_guard as entry
def run():
    state=json.loads(entry.base.STATE_PATH.read_text(encoding='utf-8'))
    assert a.HISTORY<=set(state['seen']), 'Missing previously confirmed keys'
    for t in a.TITLES:
        x={'title':t,'published':'2026-12-14T01:00:00+00:00'}
        assert a.is_reprint(x) and entry.base.key(x)==a.KEY
    x={'title':'LG전자, 피지컬 AI 기술 글로벌 안전 인증 획득','published':'2026-12-14T01:00:00+00:00'}
    assert entry.base.key(x)==a.KEY
    for t in ('LG전자 클로이드 신규 공급계약 체결','LG전자 클로이드 하드웨어 안전 인증 획득','LG전자 클로이드 UL 3115 인증 확대','LG전자 클로이드 양산 개시'):
        x={'title':t,'published':'2026-12-15T01:00:00+00:00'}
        assert not a.is_reprint(x)
    print('ROBOTIS LG UL 3115: four delivered aliases preserved, same-event reprints mapped, new milestones distinct PASS')
if __name__=='__main__':run()
