import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import korea_energy_mix_solar as solar
from scripts import korea_energy_mix_visual as visual
from scripts import korea_energy_mix_delivery as delivery
from PIL import Image

BODY = """2026.12.09 기후에너지환경부 2026년도 제2차 태양광 고정가격계약 경쟁입찰.
현행 RPS 마지막 입찰. 이번 입찰에서는 공고물량에 상한을 두지 않는다.
선정용량은 적격 응찰규모를 기준으로 경쟁률이 1.1대 1이 되도록 정한다.
신규 설비의 입찰 상한가격은 올해 1차 태양광 경쟁입찰 평균 낙찰가격을 반영해 146.915원/kWh로 정했다.
설비 준공연도 ~2017 2018 2019 2020 2021~2026 상한가격(원/kWh) 172.197 167.931 162.504 155.219 146.915.
탄소검증모듈 1등급이면 16원/kWh, 2등급이면 7원/kWh를 선정가격에 더한다.
계약기간은 신규 설비의 경우 20년이며 기존 운영기간을 뺀 기간을 적용한다.
제출 서류는 기존 21종에서 5종으로 줄였다. 12월 16일 설명회를 개최한다.
2029년 12월 31일 REC 현물시장을 폐지한다. 2027년부터 2029년까지 계약 전환시장을 매년 개설한다."""
def facts():
    f=solar.parse_main_notice(BODY)
    assert f
    f.update(year="2026",round="2",phase="notice",prior={"price":147.686,"capacity":1000},deadline="2027-01-15 18:00",briefing_time="14:00~14:30")
    return f

def test_official_solar_numbers_and_dedupe():
    f=facts()
    assert f["price"]==146.915 and f["vintage"]==[172.197,167.931,162.504,155.219,146.915]
    assert f["premium1"]==16 and f["premium2"]==7 and f["old_docs"]==21 and f["new_docs"]==5
    assert round(100/f["ratio"],1)==90.9
    assert solar.key(f)==solar.key(dict(f,prior=None,deadline="미확인"))
    assert solar.key(f)!=solar.key(dict(f,premium1=17))
    assert solar.parse_main_notice(BODY.replace("167.931","미공개")) is None
    assert solar.parse_main_notice("태양광 입찰 물량 확대 계획") is None
    assert solar.generic_facts("2026년 제2차 태양광 경쟁입찰 선정 결과","태양광 경쟁입찰 결과는 첨부문서 확인") is None

def test_png_actual_bars_and_layout(tmp_path):
    row=solar.record(facts(),"태양광 경쟁입찰",solar.PRIMARY,"2026-12-09",BODY)
    result=visual.render(row,"\n".join(solar.lines(facts())),tmp_path/"solar","선정 용량")
    assert len(result)==2 and all(x["bars"]>=2 for x in result)
    for x in result:
        with Image.open(x["path"]) as im:
            assert im.format=="PNG" and im.width==1080 and im.height<4800
            im.load()

def test_comparison_not_fabricated(tmp_path):
    row={"title":"전력수요 전망","plan_stage":"전망","_original_body":"전력수요 10GW에서 12GW로 상향"}
    p=visual.render(row,"전력수요 10GW → 12GW",tmp_path/"grid","확정안")
    assert p[0]["bars"]==1
    assert not visual.verified_pairs("10GW → 99GW",row["_original_body"])
    p=visual.render({"title":"정책 검토","plan_stage":"검토"},"미확인",tmp_path/"qual","확정안")
    assert p[0]["bars"]==0 and p[0]["flows"]>0

def test_rollback_preserves_existing_events():
    old={"seen_events":{"a":1},"seen":["old"]}
    state={"seen_events":{"a":2,"b":1},"seen":["old","new","other"]}
    delivery.rollback(state,old,{"key":"a","member_ids":["old","new"]})
    assert state=={"seen_events":{"a":1,"b":1},"seen":["old","other"]}


def test_official_fallback_checks_all_material_terms():
    assert solar.matches_dec9_core(BODY)
    assert solar.matches_dec9_full(BODY)
    assert not solar.matches_dec9_full(BODY.replace("167.931","미공개"))
    assert not solar.matches_dec9_core(BODY.replace("21종","22종"))
    assert solar.auction_title("정부, 태양광 경쟁입찰 물량 상한 폐지")
    a=solar.generic_facts("'26년 제2차 태양광 경쟁입찰 선정 결과","태양광 경쟁입찰 선정용량 900MW, 평균 낙찰가격 140.000원/kWh")
    assert a and a["year"]=="2026" and a["phase"]=="result"
    assert solar.key(a)==solar.key(dict(a,metrics={"선정용량 (MW)":900}))

def test_exact_comparison_and_official_result_chart(tmp_path):
    assert not visual.verified_pairs("전력 10GW → 12GW","전력 100GW와 120GW")
    assert not visual.verified_pairs("전력 10GW → 12GW","10MW에서 12GW")
    assert visual.verified_pairs("전력 10GW → 12GW","10GW에서 12GW로 상향")
    row={"title":"선정 결과","plan_stage":"선정","_solar_facts":{"metrics":{"응찰용량 (MW)":990,"선정용량 (MW)":900}}}
    result=visual.render(row,"공식 자료",tmp_path/"result","실제 계약")
    assert result[0]["bars"]>=1


def test_png_preflight_and_receipt_resume(tmp_path):
    import hashlib
    import pytest
    row={"title":"정책 검토","plan_stage":"검토"}
    chart=visual.render(row,"검토",tmp_path/"receipt","정부안")[0]
    chart["sha256"]=hashlib.sha256(Path(chart["path"]).read_bytes()).hexdigest()
    entry={"key":"resume","level":1,"report":"<b>정책</b>\n검토","charts":[chart]}
    bundle=delivery.parts(entry)
    assert [x[0] for x in bundle]==["text","photo"]
    signature=delivery.digest(json.dumps([(kind,delivery.digest(data)) for kind,data in bundle]).encode())
    key=delivery.digest(b"resume|1")
    class J:
        def __init__(self):self.doc={key:{"fingerprint":signature,"event":"resume","level":1,"complete":False,
            "parts":[{"kind":kind,"status":"confirmed","receipt_digest":"verified","receiver_verified":True} for kind,_ in bundle]}}
        def refresh(self):return self.doc
        def write(self,k,v):self.doc[k]=v
    class NoSend:
        def post(self,*a,**kw):raise AssertionError("confirmed parts must not be resent")
    journal=J()
    assert delivery.deliver_event(journal,NoSend(),"test","test",1,entry)
    assert journal.doc[key]["complete"] and entry["_archive_verified"]
    journal.doc[key]["complete"]=False
    journal.doc[key]["parts"][1]["status"]="sending"
    assert not delivery.deliver_event(journal,NoSend(),"test","test",1,entry)
    assert journal.doc[key]["parts"][1]["status"]=="sending"
    bad=dict(chart,sha256="wrong")
    with pytest.raises(ValueError,match="manifest"):
        delivery.parts(dict(entry,charts=[bad]))
    with pytest.raises(ValueError,match="chart or flow"):
        delivery.parts(dict(entry,charts=[dict(chart,bars=0,flows=0)]))
    Path(chart["path"]).write_bytes(b"\x89PNG\r\n\x1a\nbroken")
    with pytest.raises(Exception):delivery.parts(dict(entry,charts=[dict(chart,sha256=None)]))

def test_semantic_chunking_preserves_all_lines():
    report="\n".join("<b>항목 "+str(i)+"</b> "+"정확한 내용 "*90 for i in range(16))
    parts=delivery.chunks(report)
    assert len(parts)>1 and all(len(x)<=3400 for x in parts)
    assert "\n".join(parts)==report.strip()
