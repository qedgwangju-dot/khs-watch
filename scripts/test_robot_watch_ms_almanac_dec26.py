"""No-network tests for the MS almanac lane and its actual quantitative PNG plan."""
import datetime as dt
import hashlib
import html
import json
import tempfile
import types
from pathlib import Path
from unittest.mock import patch
import robot_watch_ms_almanac_dec26 as ms
import robot_watch_visual_send as send
import robot_watch_delivery as delivery
import robot_watch_visual as visual

def fixture(seen=(),when="2026-12-26T11:44:00+09:00"):
    return types.SimpleNamespace(NOW=dt.datetime.fromisoformat(when),QUERIES=[],
      load_state=lambda:{"seeded":True,"seen":list(seen)},query_news=lambda q:[],
      topic_group=lambda t:"prior",score=lambda x:12,key=lambda x:"prior:"+x["title"],
      category=lambda t,g:"old",meaning=lambda c:"old",risk=lambda c:"old",verification=lambda x,g,t:"old",
      tag_for=lambda g:"old",select_diverse=lambda items,seen,force,limit:[x for x in items if x["key"] not in seen][:limit],
      clean_title=lambda t,s:t)
def run():
    b=fixture();ms.install(b);ms.install(b)
    assert len(b.QUERIES)==4
    row=b.query_news(ms.RECOVERY)[0]
    assert row["published"] is None and "12/20" in row["description"] and "12/22" in row["description"]
    assert b.key(row)==ms.KEY and b.score(row)==88 and b.topic_group(row["description"])==ms.GROUP
    assert not ms.reviewed(fixture([ms.KEY])) and not ms.reviewed(fixture(when="2027-01-02T00:00:00+09:00"))
    for t in ("모건스탠리 2027년 로봇 연감 제1권: 하드웨어 25조달러 전망",
              "大摩2027机器人年鉴（一）：25万亿美元硬件盛宴开启",
              "Morgan Stanley 2027 Robot Almanac Volume 1: Intro, Robot Brains & Manufacturing"):
        item={"title":t,"published":"2026-12-22T00:00:00+09:00","link":"https://example.com"}
        assert ms.known(item) and b.key(item)==ms.KEY and b.score(item)==0,t
    for t in ("모건스탠리 2027년 로봇 연감 제3권 55조달러 전망",
              "Morgan Stanley 2027 Robot Almanac Volume 2: Drones",
              "모건스탠리 2027 로봇 연감 제1권 전망 하향 20조달러"):
        item={"title":t,"published":"2026-12-26T01:00:00+00:00","source_url":"https://www.morganstanley.com","link":"https://www.morganstanley.com/new"}
        assert not ms.known(item) and ms.discovered(item) and b.key(item)!=ms.KEY,t
    assert ms.krw("24.55")=="3경 2,784조 700억원"
    assert round(ms.MULT,1)==208.1 and round(ms.CAGR,1)==24.9
    with tempfile.TemporaryDirectory(prefix="robot-ms-almanac-") as tmp:
        root=Path(tmp)
        text='<b>1. '+html.escape(ms.TITLE)+'</b>\n💡 <b>핵심</b>  '+html.escape(ms.DETAIL,quote=False)+'\n⚠️ <b>체크</b>  '+html.escape(ms.RISK,quote=False)+'\n<a href="'+ms.MEDIA+'"><b>원문</b></a>'
        p={"last_selected":[ms.KEY],"last_selected_events":[{"key":ms.KEY,"link":ms.MEDIA,"title":ms.TITLE,"source":"검토자료"}]}
        b.ALERT_PATH=root/"alert.txt";b.PENDING_PATH=root/"pending.json"
        b.ALERT_PATH.write_text(text,encoding="utf-8");b.PENDING_PATH.write_text(json.dumps(p,ensure_ascii=False),encoding="utf-8")
        ms.enrich_rendered(b);text=b.ALERT_PATH.read_text(encoding="utf-8")
        assert ms.OFFICIAL in text and ms.REPORT in text and ms.OLD in text
        assert visual.plain(text).count("2026년: 1,180억달러")==1
        import robot_watch_ms_523_edit as correction
        synthetic='<b>1. 모건스탠리 연감</b>\n25조달러(약 33,368조7,500억원)(3경 3,385조)\n3,290억달러(약 439조1,328억원)(439조 <b>3,466억원</b>)(보도상 <b>166배</b>)\n<a href="'+ms.MEDIA+'"><b>원문</b></a>\n환율 기준: USD/KRW 1,334.7500원\n'
        with patch.object(correction,"ORIGINAL_TEXT_SHA",delivery._digest(synthetic.strip())):
            corrected=correction.replacement(synthetic,p)
        assert "25조달러(3경 3,385조원)" in corrected and "3,290억달러(439조 3,466억원)(보도상 <b>166배</b>)" in corrected
        assert "33,368" not in corrected and "1,334.7500" not in corrected
        assert ms.OFFICIAL in corrected and ms.REPORT in corrected
        assert ms.normalize_report(corrected,p,remove_auto_footer=True)==corrected
        assert ms.krw(25)=="3경 3,385조원"
        assert ms.normalize_report(synthetic,{"last_selected":[]})==synthetic
        text=ms.normalize_report(text,p)
        plan=send.prepare(text,p,root)
        pages=plan["chunks"][0]["pages"]
        assert len(pages)==2 and all(x["width"]==1080 and x["height"]<4160 for x in pages)
        assert pages[0]["charts"][0]["years"]==[2026,2030,2035,2040,2045,2050]
        assert pages[0]["charts"][0]["values"]==[157.5772,602.2654,3445.332,11497.794,22474.782,32784.07]
        assert pages[0]["charts"][0]["unit"]=="KRW trillion"
        assert pages[0]["charts"][0]["source_values_usd_trillion"]==[.118,.451,2.58,8.61,16.83,24.55]
        assert pages[0]["charts"][1]["values"]==[13354.0,33385.0,52080.6]
        assert pages[0]["charts"][1]["source_values_usd_trillion"]==[10,25,39]
        assert pages[1]["charts"][0]["values"]==[76,241,210,229,323,192,502,1160]
        assert all(any(c["type"] in ("line","bar") for c in x["charts"]) for x in pages)
        files={};calls=[];mid=[100]
        def upload(path,caption):
            mid[0]+=1;files[path.name]=path.read_bytes();calls.append("PNG")
            return {"ok":True,"result":{"message_id":mid[0],"chat":{"id":123},"document":{"file_id":path.name}}}
        def api(method,payload=None):
            if method=="getMe":return {"ok":True,"result":{"username":delivery.EXPECTED_BOT}}
            calls.append("text");mid[0]+=1
            return {"ok":True,"result":{"message_id":mid[0],"chat":{"id":123},"text":visual.plain(payload["text"])}}
        t=send.Transport(text,p,root,"test","123",api=api,upload=upload,download=lambda f:files[f])
        with patch.dict("os.environ",{"GITHUB_RUN_ATTEMPT":"1"}):
            confirmed=delivery.send_alert(text,p,"test","123",run_id=100,transport=t,receipt_path=root/"receipt.json",attempt_path=root/"attempt.json")
        assert confirmed=={ms.KEY} and calls==["PNG","PNG","text"]
        # No comparable values in a qualitative report still means text-only.
        assert send.image_count(hashlib.sha256(b"certification").hexdigest(),"UL 3115 안전 인증 완료")==0
        broken=json.loads(json.dumps(plan));broken["chunks"][0]["pages"].pop()
        try:send.validate(broken,text,p,root)
        except delivery.DeliveryError:pass
        else:raise AssertionError("missing required chart accepted")
    print("MS almanac regression: dated evidence, bounded one-time recovery, edition aliases, separate new reports, 6-point line + 3 scenarios + 8 component values, full text, text-only policy, exact-byte receipts PASS")
if __name__=="__main__":run()
