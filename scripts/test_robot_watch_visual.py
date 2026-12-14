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
        assert pages[0]['charts'][0]['values']==[42,54]
        assert [x.get('value') for x in pages[0]['charts'][1:]]==[45,80]
        assert pages[1]['charts'][0]['values']==[3.3,3.0,1.0,.3]
        assert all(x['width']==1080 and x['height']<4160 for x in pages)
        assert v.numbers('1,000대 → 2,000대')[0][0][1:4]==(1000.0,2000.0,'대')
        assert not v.numbers('2026년 → 2027년')[0]
        assert not v.numbers('1억원 → 2대')[0]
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
    print('ROBOTIS PNG regression: data, ratios, flow, exact bytes, complete text, no-send, ambiguous recovery PASS')
if __name__=='__main__':run()
