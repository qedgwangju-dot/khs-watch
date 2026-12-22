import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import korail_hangsin_solar_watch as w

KST = timezone(timedelta(hours=9))


def row(title, summary="", at="2026-11-04T10:00:00+09:00", official=False):
    return {
        "title": title, "summary": summary,
        "url": "https://example.com/story", "source": "테스트",
        "published": datetime.fromisoformat(at), "official": official,
    }


def test_original_negotiation_does_not_notify():
    title = "한수원, 지투파워·신한자산운용과 손잡고 철도 태양광 공략"
    body = (
        "행신역 20.1MW 태양광 사업을 위해 출자 방안을 마련했다. "
        "한수원 49%, 신한자산운용 10%, 지투파워 41%로 구상하지만 확정되지 않았다. "
        "오는 11월 24일 공모 마감일까지 사업제안서를 제출할 예정이다. "
        "우선협상대상자로 선정돼 약 1년 인허가를 마치면 운영에 돌입한다."
    )
    assert w.detect_events(title, body) == set()


def test_actual_proposal_submission_is_new_stage():
    assert w.detect_events(
        "한수원·지투파워, 행신역 태양광 사업제안서 제출 완료",
        "한국철도공사 수도권철도차량정비단 20.1MW 공모에 제안서를 제출했다.",
    ) == {"proposal_submitted"}


def test_future_submission_is_not_actual_stage():
    assert not w.detect_events(
        "한수원·지투파워, 행신역 태양광 사업제안서 제출 예정",
        "마감일 24일까지 제출할 계획이다.",
    )


def test_preferred_bidder_is_selected_only_when_consortium_named():
    assert w.detect_events(
        "한수원·지투파워, 행신역 태양광 우선협상대상자 선정",
        "한국철도공사가 선정 결과를 발표했다.",
        True,
    ) == {"preferred_selected"}
    assert not w.detect_events(
        "한국철도공사, 행신역 태양광 우선협상대상자 선정하면 건설 추진",
        "한수원은 선정되면 출자를 검토한다.",
    )


def test_agreement_and_equity_are_distinct():
    assert w.detect_events(
        "한수원·지투파워, 행신역 태양광 사업협약 체결 완료",
        "",
    ) == {"agreement_signed"}
    assert w.detect_events(
        "한수원, 행신역 태양광 특수목적법인 출자 확정",
        "",
    ) == {"equity_approved"}


def test_competitor_selected_does_not_mean_khnp_won():
    events = w.detect_events(
        "한수원 컨소시엄 탈락, 행신역 태양광 다른 사업자가 우선협상대상자로 선정됐다",
        "",
    )
    assert "other_selected" in events
    assert "preferred_selected" not in events


def test_other_rail_maintenance_contract_is_irrelevant():
    assert not w.detect_events(
        "수도권철도차량정비단 건축물 자동제어설비 개량 및 기타공사 낙찰",
        "2026년 11월 개찰 결과",
    )
    assert not w.detect_events(
        "부산 철도차량기지 16개소 태양광 발전사업",
        "한국철도공사 시범사업",
    )


def test_stale_and_duplicate_alerts_are_suppressed():
    s = w.initial_state()
    now = datetime(2026, 11, 25, 9, 0, tzinfo=KST)
    title = "한수원·지투파워, 행신역 태양광 사업제안서 제출 완료"
    rows = [
        row(title, "한국철도공사 공모 신청 완료", at="2026-11-24T17:00:00+09:00"),
        row(title, "한국철도공사 공모 신청 완료", at="2026-11-24T18:00:00+09:00"),
        row("한수원·지투파워 행신역 태양광 착공했다", "", at="2026-11-02T10:00:00+09:00"),
    ]
    selected = w.select_events(rows, s, now)
    assert len(selected) == 1
    assert selected[0]["event_type"] == "proposal_submitted"
    s["seen_event_types"].append("proposal_submitted")
    assert w.select_events(rows, s, now) == []


def test_article_and_official_sources_are_not_automatically_same():
    fake_xml = """
    <rss><channel><item><title>한수원 지투파워 행신역 태양광 사업제안서 제출 완료</title>
    <description>한국철도공사 입찰에 사업제안서 제출 완료</description>
    <link>https://news.google.com/story</link>
    <pubDate>Tue, 24 Nov 2026 05:00:00 GMT</pubDate></item></channel></rss>
    """
    parsed = w.rss_rows(fake_xml, "Google 뉴스 RSS")
    assert len(parsed) == 1
    assert parsed[0]["official"] is False


def test_deadline_change_and_spc_are_not_confused_with_plans():
    assert w.detect_events(
        "행신역 태양광 공모 접수 마감일 변경",
        "한국철도공사 11월 24일 마감에서 12월 1일로 변경 확정",
        True,
    ) == {"deadline_changed"}
    assert not w.detect_events(
        "지투파워·한수원, 행신역 태양광 SPC 설립 방안 마련",
        "신한자산운용과 아직 협의 중",
    )



CURRENT_BODY = (
    "지투파워는 한국철도공사의 수도권철도차량정비단 태양광 발전 시범사업의 우선협상대상자로 선정됐다고 22일 밝혔다. "
    "지투파워는 한국수력원자력, 에스에너지와 컨소시엄을 구성해 이번 공모에 참여했다. "
    "향후 특수목적법인(SPC)에 지분을 출자하고 태양광 발전 EPC 사업을 수행할 예정이다. "
    "이번 사업의 총투자비는 약 300억원 규모로 투자 재원은 지분투자 15%, 타인자본 85%로 구성된다. "
    "설치용량은 20MWp, 연간 발전량은 24.16GWh 규모다. "
    "사업협약 체결 이후 12개월 이내 준공 및 상업운전을 목표로 하며 SPC가 20년간 태양광 발전사업의 운영과 관리를 담당할 예정이다. "
    "지투파워는 내년 1월 SPC의 발주를 통해 태양광 발전설비 건설에 착수할 계획이다. "
)

def test_bing_wrapper_and_clean_clickable_link():
    url="http://www.bing.com/news/apiclick.aspx?url=https%3a%2f%2fwww.newspim.com%2fnews%2fview%2f20261222000495&c=123"
    expected="https://www.newspim.com/news/view/20261222000495"
    assert w.canonical_url(url)==expected
    assert w.canonical_url("https://news.google.com/rss/articles/opaque")==""
    assert w.canonical_url("https://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2Fevil.invalid")==""
    assert w.source_link({"url":url})==f'<a href="{expected}">뉴스핌 원문</a>'

def test_actual_publisher_time_and_fact_recovery():
    at=datetime(2026,12,22,10,29,tzinfo=KST)
    assert w.original_stamp("<div>기사입력 : 2026년12월22일 10:29</div>")==at
    facts=w.selection_facts(CURRENT_BODY,at)
    assert facts["partners"]==["한수원","지투파워","에스에너지"]
    assert facts["capacity_mwp"]==20 and facts["annual_gwh"]==24.16
    assert facts["investment_eok"]==300 and facts["equity_pct"]==15 and facts["debt_pct"]==85
    assert facts["completion_months"]==12 and facts["operation_years"]==20
    assert facts["start_plan"]=="2027년 1월"
    assert facts["spc"] and facts["epc"]
    assert w.detect_events("",CURRENT_BODY)=={"preferred_selected"}
    assert w.selection_facts(CURRENT_BODY.replace("85%","80%"),at)=={}

def test_supplement_does_not_repeat_old_selection():
    at=datetime(2026,12,22,10,29,tzinfo=KST)
    f=w.selection_facts(CURRENT_BODY,at)
    a=dict(row("우선협상대상자 선정",CURRENT_BODY,at=at.isoformat()),original_verified=True,
           source_domain="newspim.com",publisher="뉴스핌",url=w.DIRECT_SELECTION_SOURCES[0],
           body_events=["preferred_selected"],selection_facts=f)
    b=dict(a,source_domain="edaily.co.kr",publisher="이데일리",url=w.DIRECT_SELECTION_SOURCES[1])
    state=w.initial_state()
    state["seen_event_types"].append("preferred_selected")
    assert not w.select_events([a],state,at)
    selected=w.select_events([a,b],state,at)
    assert [r["event_type"] for r in selected]==["preferred_details_verified"]
    report=w.build_report(selected,{"errors":[]})
    assert "45억원" in report and "255억원" in report and "24.16GWh" in report
    assert "2027년 1월" in report and "원문 게시일: 2026-12-22 10:29" in report
    assert "동일 선정 재발송 아님" in report and '<a href=' in report
    assert "bing.com/news/apiclick" not in report
    state["seen_event_types"].append("preferred_details_verified")
    assert not w.select_events([a,b],state,at)

def test_unrelated_project_body_cannot_restore_details():
    at=datetime(2026,12,22,10,29,tzinfo=KST)
    assert not w.selection_facts(CURRENT_BODY.replace("수도권철도차량정비단","시흥시 공영주차장"),at)

def test_non_rss_is_source_failure():
    import pytest
    import xml.etree.ElementTree as ET
    with pytest.raises(ET.ParseError):
        w.rss_rows("<html><body>접근 제한</body></html>","테스트")


def test_delivery_exact_receipt_and_ambiguous_hold():
    import copy
    from unittest.mock import Mock
    from scripts import korail_hangsin_solar_delivery as d
    class FakeJournal:
        def __init__(self): self.doc={}
        def read(self): return copy.deepcopy(self.doc)
        def write(self,key,entry): self.doc[key]=copy.deepcopy(entry)
    j=FakeJournal()
    session=Mock()
    reply=Mock(ok=True,status_code=200)
    reply.json.return_value={"ok":True,"result":{"message_id":101,"chat":{"id":99}}}
    session.post.return_value=reply
    assert d.deliver(j,session,"test","99",99,["preferred_details_verified"],"<b>정정</b>")==[101]
    assert d.deliver(j,session,"test","99",99,["preferred_details_verified"],"<b>정정</b>")==[101]
    assert session.post.call_count==1
    session.post.side_effect=TimeoutError
    import pytest
    with pytest.raises(RuntimeError):
        d.deliver(j,session,"test","99",99,["agreement_signed"],"<b>계약</b>")
    count=session.post.call_count
    with pytest.raises(RuntimeError):
        d.deliver(j,session,"test","99",99,["agreement_signed"],"<b>계약</b>")
    assert session.post.call_count==count

def test_delivery_wrong_chat_is_not_confirmed():
    from unittest.mock import Mock
    from scripts import korail_hangsin_solar_delivery as d
    import pytest
    class FakeJournal:
        doc={}
        def read(self):return self.doc
        def write(self,k,e):self.doc[k]=e
    session=Mock()
    reply=Mock(ok=True,status_code=200)
    reply.json.return_value={"ok":True,"result":{"message_id":101,"chat":{"id":100}}}
    session.post.return_value=reply
    j=FakeJournal()
    with pytest.raises(RuntimeError):
        d.deliver(j,session,"test","99",99,["permit_approved"],"확인")
    assert next(iter(j.doc.values()))["parts"][0]["status"]=="uncertain"
