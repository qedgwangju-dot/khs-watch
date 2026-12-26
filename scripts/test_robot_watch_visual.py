"""Offline chart and dual-delivery regression; never contacts Telegram."""
import hashlib, json, tempfile
from pathlib import Path
from unittest.mock import patch
import robot_watch_delivery as d
import robot_watch_visual as v
import robot_watch_visual_send as s
import robot_watch_market_dec14 as m
def run():
    with tempfile.TemporaryDirectory(prefix='robot-png-test-') as tmp:
        root=Path(tmp)
        key=m.KEY;url=m.GARTNER
        text='<b>1. 로봇 시장 전망</b>\n💡 <b>핵심</b>  420억달러 → 540억달러\n<a href="'+url+'"><b>원문</b></a>'
        pending={'last_selected':[key],'last_selected_events':[{'key':key,'link':url,'title':m.TITLE,'source':'Gartner'}]}
        plan=s.prepare(text,pending,root)
        pages=plan['chunks'][0]['pages']
        assert len(pages)==2
        assert pages[0]['charts'][0]['source_values_usd_billion']==[42,54]
        assert pages[0]['charts'][0]['unit']=='KRW trillion'
        assert pages[0]['charts'][0]['values']==[55.7634,71.6958]
        assert [x.get('value') for x in pages[0]['charts'][1:]]==[45,80]
        assert pages[1]['charts'][0]['source_values_usd_billion']==[3.3,3.0,1.0,.3]
        assert pages[1]['charts'][0]['values']==[4.38141,3.9831,1.3277,.39831]
        assert all(x['width']==1080 and x['height']<4160 for x in pages)
        assert v.numbers('1,000대 → 2,000대')[0][0][1:4]==(1000.0,2000.0,'대')
        assert not v.numbers('2026년 → 2027년')[0]
        assert not v.numbers('1억원 → 2대')[0]
        assert not v.numbers('100억달러 → 200억달러')[0]
        assert v.parse_krw('약 3경 2,784조 700억원')==32784070000000000
        money=v.numbers('시장 1,000억달러(약 133조5,400억원) → 2,000억달러(267조800억원)')[0]
        assert len(money)==1 and money[0][1:4]==(133.54,267.08,'조원') and '1,000억달러' in money[0][0]
        assert not v.numbers('10억달러(1조원) → 20억유로(2조원)')[0]
        monetary=v.generic(root/'monetary.png',{'title':'시장 전망','source':'공식 자료'},'시장 1,000억달러(133조5,400억원) → 2,000억달러(267조800억원)')
        assert monetary['charts'][0]['values']==[133.54,267.08]
        generic=v.generic(root/'generic.png',{'title':'실제 수치 비교','source':'공식 제목'},'가격 1,000원 → 900원. 가동률 45%.')
        assert [x['type'] for x in generic['charts']]==['bar','ratio']
        assert generic['charts'][0]['values']==[1000,900]
        flow=v.generic(root/'flow.png',{'title':'연구 단계','source':'공식 제목'},'정량 수치 없음')
        assert flow['charts'][0]['type']=='flow'
        assert '근거 수준:' in flow['charts'][0]['steps'][0]
        assert '확인 가능한 세부 근거 부족' in flow['charts'][0]['steps'][1]
        enriched=v.generic(root/'specific_flow.png',{'title':'인증 발표','source':'공식 자료','published':'2026-12-14T01:00:00+00:00'},'확인  공식 자료에서 모델 안전 인증 확인\n💡 핵심\nVLA 소프트웨어 검증 완료. 하드웨어 인증 아님.\n⚠️ 체크\n실제 고객 검증과 양산 여부 확인.')
        steps=enriched['charts'][0]['steps']
        assert '모델 안전 인증 확인' in steps[0] and 'VLA 소프트웨어 검증 완료' in steps[1] and '실제 고객 검증' in steps[2]
        assert '71조6,958억원' in m.TITLE

        assert s.prepare('',{'last_selected':[],'last_selected_events':[]},root/'empty')['chunks']==[]
        files={};calls=[];counter=[100]
        def upload(path,caption):
            counter[0]+=1;fid=path.name;files[fid]=path.read_bytes();calls.append('PNG')
            return {'ok':True,'result':{'message_id':counter[0],'chat':{'id':123},'document':{'file_id':fid}}}
        def api(method,payload=None):
            if method=='getMe':return {'ok':True,'result':{'username':d.EXPECTED_BOT}}
            calls.append('text');counter[0]+=1
            return {'ok':True,'result':{'message_id':counter[0],'chat':{'id':123},'text':v.plain(payload['text'])}}
        t=s.Transport(text,pending,root,'test','123',api=api,upload=upload,download=lambda f:files[f])
        with patch.dict('os.environ',{'GITHUB_RUN_ATTEMPT':'1'}):
            assert d.send_alert(text,pending,'test','123',run_id=100,transport=t,receipt_path=root/'receipts.json',attempt_path=root/'attempts.json')=={key}
        assert calls==['PNG','PNG','text'] and t.rows[0]['status']=='verified'
        root2=root/'failure';s.prepare(text,pending,root2)
        bad=s.Transport(text,pending,root2,'test','123',api=api,upload=upload,download=lambda f:b'wrong')
        try:
            with patch.dict('os.environ',{'GITHUB_RUN_ATTEMPT':'1'}):
                d.send_alert(text,pending,'test','123',run_id=101,transport=bad,receipt_path=root2/'receipts.json',attempt_path=root2/'attempts.json')
        except d.DeliveryError:pass
        else:raise AssertionError('Bad remote PNG falsely accepted')
        assert json.loads((root2/'receipts.json').read_text())==[]
        assert json.loads((root2/'attempts.json').read_text())[-1]['status']=='ambiguous'
        assert calls[-1]=='PNG'

        # Three previously delivered LG certification-style headlines must
        # remain full text and create zero PNGs. Keep their distinct fixture
        # keys here to test the media policy independently of deduplication.
        titles=[
            'LG전자, 피지컬 AI 로봇 안전 인증 세계 최초 획득…클로이드 상용화 탄력',
            "LG전자 '클로이드' 두뇌 안전성 입증…로봇 상용화 청신호",
            'LG전자 클로이드, 피지컬 AI 글로벌 안전 인증 획득',
        ]
        narrative=[];articles=[]
        for i,title in enumerate(titles,1):
            k=hashlib.sha256(('qualitative-'+str(i)).encode()).hexdigest()
            u='https://example.com/lg-certificate/'+str(i)
            narrative.append({'key':k,'link':u,'title':title,'source':'독립 보도','published':'2026-12-14T01:00:00+00:00'})
            articles.append(f'<b>{i}. {title}</b>\n확인  UL 3115 인증 보도\n💡 <b>핵심</b>  안전 인증 확인. 양산 및 고객 주문 미확인.\n⚠️ <b>체크</b>  실제 인증 범위와 고객 검증 확인.\n<a href="{u}"><b>원문</b></a>')
        nt='\n\n'.join(articles)
        np={'last_selected':[x['key'] for x in narrative],'last_selected_events':narrative}
        nr=root/'text_only';nplan=s.prepare(nt,np,nr)
        assert not list(nr.glob('*.png'))
        assert all(not c['pages'] and c['text_only_event_keys']==c['event_keys'] for c in nplan['chunks'])
        calls.clear()
        transport=s.Transport(nt,np,nr,'test','123',api=api,upload=upload,download=lambda f:files[f])
        with patch.dict('os.environ',{'GITHUB_RUN_ATTEMPT':'1'}):
            assert d.send_alert(nt,np,'test','123',run_id=102,transport=transport,receipt_path=nr/'receipts.json',attempt_path=nr/'attempts.json')==set(np['last_selected'])
        assert calls==['text']*len(nplan['chunks'])
        assert all(x['status']=='verified' and not x['pages'] for x in transport.rows)
        # Mixed report: real data still produces a chart, narrative event
        # remains text-only, and neither article may disappear from receipt.
        qkey=hashlib.sha256(b'quantitative-example').hexdigest()
        qurl='https://example.com/market/price'
        qt=f'<b>1. 판매가격 변화</b>\n💡 <b>핵심</b>  판매가격 1,000원 → 900원. 가동률 45%.\n<a href="{qurl}"><b>원문</b></a>'
        mixed=qt+'\n\n'+articles[0].replace('<b>1. ','<b>2. ',1)
        mp={'last_selected':[qkey,narrative[0]['key']],'last_selected_events':[{'key':qkey,'link':qurl,'title':'판매가격 변화','source':'공식 자료'},narrative[0]]}
        mr=root/'mixed';mixplan=s.prepare(mixed,mp,mr)
        assert sum(len(c['pages']) for c in mixplan['chunks'])==1
        assert [k for c in mixplan['chunks'] for k in c['text_only_event_keys']]==[narrative[0]['key']]
        assert next(p for c in mixplan['chunks'] for p in c['pages'])['charts'][0]['values']==[1000,900]
        # Missing quantitative image must fail preflight, not get silently
        # reclassified as a qualitative event.
        broken=json.loads(json.dumps(mixplan))
        next(c for c in broken['chunks'] if c['pages'])['pages']=[]
        try:s.validate(broken,mixed,mp,mr)
        except d.DeliveryError:pass
        else:raise AssertionError('Missing required quantitative chart accepted')
        calls.clear()
        mt=s.Transport(mixed,mp,mr,'test','123',api=api,upload=upload,download=lambda f:files[f])
        with patch.dict('os.environ',{'GITHUB_RUN_ATTEMPT':'1'}):
            assert d.send_alert(mixed,mp,'test','123',run_id=103,transport=mt,receipt_path=mr/'receipts.json',attempt_path=mr/'attempts.json')==set(mp['last_selected'])
        assert calls.count('PNG')==1 and calls.count('text')==len(mixplan['chunks'])
        print('ROBOTIS selective-media regression: three qualitative examples 0 PNG; mixed quantitative chart retained; receipts and missing-chart guard PASS')
    print('ROBOTIS PNG regression: data, ratios, flow, exact bytes, complete text, no-send, ambiguous recovery PASS')
if __name__=='__main__':run()
