"""Narrow LG UL 3115 reprint alias for the existing ROBOTIS watcher only.

Run 49208034727 confirmed four report keys in messages 477/481.
LG's 2026-12-14 newsroom and independent Yonhap reporting identify the same
industrial VLA software/process certificate, not four hardware milestones.
No prior key is removed; future explicit developments remain distinct.
"""
import datetime as dt
import re
KST=dt.timezone(dt.timedelta(hours=9))
KEY='66d885074173dbe100b29e01fdffa833120a1ea59048e1cc466c169568382109'
HISTORY=frozenset(["66d885074173dbe100b29e01fdffa833120a1ea59048e1cc466c169568382109","609bf0f9dad1a2a1c468a588cbb076bf90c5d2e2e09797b940abdbdd94ad1320","da7f27f2953d9ecfe6e4e873d27345855158fe944c68705850cb72382e73bb34","b766b6f2963bee0bdece1d5226c071e74ba948337c32b9eaee869ec3b1d6ac41"])
TITLES=(
"LG전자, 로봇 피지컬 AI 안전 인증 첫 획득..클로이드 美 공장 실증 데이터로 검증",
"LG전자 '클로이드' 두뇌 안전성 입증…로봇 상용화 청신호",
"LG전자, 피지컬 AI 로봇 안전 인증 세계 최초 획득…클로이드 상용화 탄력",
"LG전자 ‘클로이드’, 피지컬 AI 글로벌 안전 인증 획득",
)
OFFICIAL=('https://www.lge.co.kr/story/newsroom/236263','https://lg.co.kr/media/release/30888','https://www.lg.com/global/newsroom/news/corporate/lg-electronics-earns-world-s-first-ul-3115-certification-for-rob/','https://www.yna.co.kr/view/AKR20261214035000003')
def normalize(t):return re.sub(r'[^a-z0-9가-힣]+','',str(t or '').lower())
def is_reprint(item):
    title=str(item.get('title') or '')
    norm=normalize(title)
    if any(normalize(x) in norm for x in TITLES):return True
    if any(str(item.get(k) or '').split('?')[0].rstrip('/') in {u.rstrip('/') for u in OFFICIAL} for k in ('link','source_url','original_url')):return True
    if re.search(r'추가\s*인증|별도\s*인증|새로운\s*인증|신규\s*수주|공급계약|인증.{0,10}(?:취소|철회|변경|확대|만료)|하드웨어.{0,10}인증|추가\s*(?:고객|실증|출하)|양산\s*(?:개시|시작)',title,re.I):return False
    try:
        d=dt.datetime.fromisoformat(str(item.get('published') or '').replace('Z','+00:00'))
        if not d.tzinfo:return False
        day=d.astimezone(KST).date()
    except ValueError:return False
    if not dt.date(2026,12,14)<=day<dt.date(2026,12,21):return False
    return bool(re.search(r'LG\s*전자|LG\s+Electronics',title,re.I) and re.search(r'클로이드|CLOiD|피지컬\s*AI|physical\s*AI|UL\s*3115',title,re.I) and re.search(r'안전\s*인증.{0,16}(?:획득|입증)|안전성\s*입증|UL\s*3115.{0,20}인증|certification',title,re.I))
def install(base):
    if getattr(base,'_lg_ul3115_alias',False):return
    previous=base.key
    def key(item):
        # Only use a historical alias after its confirmed key actually exists.
        if is_reprint(item):return KEY
        return previous(item)
    base.key=key;base._lg_ul3115_alias=True
