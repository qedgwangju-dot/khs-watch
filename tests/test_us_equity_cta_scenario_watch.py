from __future__ import annotations
import datetime as dt,json,sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import us_equity_cta_scenario_watch as cta
NOTE="""11월 17일 골드만삭스가 발간한 Eq Positioning and Key Levels에 따르면 CTA의 수급 전환 가능성을 제기했다.
향후 1주일 CTA 수급 전망: 상승할 경우 글로벌 주식 기준 약 308억 달러, 미국 주식에서는 약 161억 달러 매수.
횡보하는 상황에서도 글로벌 주식 약 230억 달러, 미국 주식 약 99억 달러 매수.
하락 시나리오에서는 글로벌 주식 약 61억 달러, 미국 주식 약 52억 달러 매도.
향후 1개월 시나리오: 주가 상승 시 글로벌 주식 약 891억 달러 매수,
하락 시에는 약 1,230억 달러 매도."""
PUB=dt.date(2026,11,17)

def test_model_and_periods_are_separate():
    x=cta.parse_note(NOTE,PUB)
    assert x["report"]=="2026-11-17"
    assert x["week"]=={"up":[30.8,16.1],"flat":[23.0,9.9],"down":[-6.1,-5.2]}
    assert x["month"]=={"up_global":89.1,"down_global":-123.0}


def test_english_date_and_decimal_month_amount():
    message="""Goldman Sachs on November 17, 2026 published Eq Positioning and Key Levels.
    Over the next 1 week, CTA scenarios:
    Up tape: Buyers $30.8bn worldwide ($16.1bn US).
    Flat tape: Buyers $23.0bn worldwide ($9.9bn US).
    Down tape: Sellers $6.1bn worldwide ($5.2bn US).
    Over the next 1 month:
    Up tape: Buyers $89.1bn in global equities.
    Down tape: Sellers $123bn in global equities."""
    p=cta.parse_note(message,PUB)
    assert p is not None
    assert p["week"]["flat"]==[23.0,9.9]
    assert p["month"]=={"up_global":89.1,"down_global":-123.0}

def test_dated_and_complete_fail_closed():
    assert cta.parse_note(NOTE,dt.date(2026,10,17)) is None
    assert cta.parse_note(NOTE.replace("11월 17일 골드만삭스","금융사"),PUB) is None
    assert cta.parse_note(NOTE.replace("99억 달러","미확인"),PUB) is None

def inputs(agree=True,verbatim=False):
    news=[("https://reuters.com/a",PUB,"Goldman CTA"),
          ("https://marketwatch.com/b",PUB,"CTA Goldman")]
    def fetch(url,timeout=9):
        body=NOTE
        if "marketwatch.com" in url:
            body=NOTE+("" if verbatim else " 별도 취재의 추가 설명.")
            if not agree:body=body.replace("161억","162억")
        return url,"<article>"+body+"</article>"
    return lambda:news,fetch

def test_two_independent_publishers_same_observation_only():
    news,read=inputs()
    found=cta.collect(today=PUB,discovery=news,reader=read)
    assert found["status"]=="verified_secondary"
    assert found["note"]["week"]["flat"][1]==9.9
    assert cta.collect(today=PUB,discovery=lambda:news()[:1],reader=read)["status"]=="reported_single"
    news,read=inputs(agree=False)
    assert cta.collect(today=PUB,discovery=news,reader=read)["status"]=="withheld"
    news,read=inputs(verbatim=True)
    # Duplicate syndicated text must not be accepted as independent research.
    assert cta.collect(today=PUB,discovery=news,reader=read)["status"]=="withheld"

def test_report_and_krw_are_explicitly_estimates():
    n,r=inputs()
    found=cta.collect(today=PUB,discovery=n,reader=r)
    text=cta.render(found,"1335.00","2026-11-17")
    assert "99억달러(약 13조 2,165억원)" in text
    assert "52억달러(약 6조 9,420억원)" in text
    assert "실제 체결된 CTA" in text
    assert "CFTC Leveraged Funds" in text


def test_single_source_prealert_is_labeled_and_stage_deduped():
    news,read=inputs()
    single=cta.collect(today=PUB,discovery=lambda:news()[:1],reader=read)
    checked=cta.collect(today=PUB,discovery=news,reader=read)
    assert single["status"]=="reported_single" and checked["status"]=="verified_secondary"
    assert single["key"]!=checked["key"]
    msg=cta.render(single,"1335.00","2026-11-17")
    assert "단일 보도 선행경보·미확정" in msg
    assert "골드만삭스 원본 미확인" in msg

def test_validate_only_preserves_delivery_and_duplicate_keys():
    n,r=inputs()
    with TemporaryDirectory() as tmp:
        state=Path(tmp)/"cta.json"
        sender=Mock(return_value={"message_id":991,"chat_id_returned":True,"chat_id_match":True})
        fx=lambda _day:("1335.00","2026-11-17")
        a=cta.run(validate_only=True,today=PUB,discovery=n,reader=r,
                  state_path=state,sender=sender,fx_reader=fx)
        assert a["status"]=="alert_due"
        assert sender.call_count==0 and not state.exists()
        b=cta.run(validate_only=False,today=PUB,discovery=n,reader=r,
                  state_path=state,sender=sender,fx_reader=fx)
        assert b["telegram_sent"] and sender.call_count==1
        state.write_text(cta.PENDING.read_text())
        c=cta.run(validate_only=False,today=PUB,discovery=n,reader=r,
                  state_path=state,sender=sender,fx_reader=fx)
        assert c["status"]=="duplicate_suppressed" and sender.call_count==1


# Sanitized paraphrased fixtures: same structures as independently published
# 2026-11-30 / 12-01 reports, never injected into live collection.
HEDGE_A="""Goldman Sachs prime brokerage data showed hedge funds were net buyers of U.S. equities
in the week through Nov. 26, with buying 0.7 standard deviations above the one-year average.
Index and ETF products were net bought for a fifth straight week.
Individual stocks also saw modest net buying.
Globally, hedge funds were net sellers for a fourth consecutive week, and single stocks
have now been net sold for 11 consecutive weeks. Continued ETF shorting indicates caution.
First time in a month."""
HEDGE_B="""According to a report from Goldman Sachs prime brokerage desk, hedge fund managers
were net buyers of US equities during the week ending on the 26th. Buying activity was 0.7
standard deviations above the one-year average. Index and ETF products recorded net
purchases for five consecutive weeks. On a global scale, hedge funds remained net sellers for a fourth
consecutive week. Global individual stocks were net sold for 11 consecutive weeks."""
SYSTEM="""Goldman Sachs: systematic strategies have unloaded an estimated $285 billion in global
equities ($210 billion from CTAs) since September. A rise of 2 standard deviations corresponds
to about $190 billion in potential buying, while a decline of the same magnitude leaves
about $30 billion available for sale."""
FORWARD="""Goldman Sachs estimates systematic macro strategies including CTAs: around $70 billion
of global equity sales in the last one week and $100 billion upcoming for the next one week
after which it turns into small repurchases in early December in the baseline scenario."""
DEC=dt.date(2026,12,1)

def test_weekly_hedge_us_direction_reference_rollover_and_scope():
    a=cta.parse_hedge_week(HEDGE_A,dt.date(2026,11,30))
    b=cta.parse_hedge_week(HEDGE_B,DEC)
    assert a["core"]==b["core"]=={"kind":"hedge_week","reference":"2026-11-26","direction":1,"z":0.7}
    assert a["metrics"]["index_etf_buy_weeks"]==5
    assert b["metrics"]["global_sell_weeks"]==4
    assert b["metrics"]["global_single_sell_weeks"]==11
    assert cta.parse_hedge_week(HEDGE_A.replace("U.S. equities","global equities"),DEC) is None
    assert cta.parse_hedge_week(HEDGE_A,dt.date(2026,12,12)) is None

def test_systematic_total_subset_and_conditional_estimates_are_distinct():
    values={x["core"]["kind"]:x["core"] for x in cta.parse_systematic(SYSTEM,DEC)}
    assert values["systematic_cumulative"]=={"kind":"systematic_cumulative","since":"2026-09","total_bn":285,"cta_bn":210}
    assert values["systematic_asymmetry"]=={"kind":"systematic_asymmetry","up_bn":190,"down_bn":30,"shock_sd":2}
    assert not any(x["core"]["kind"]=="systematic_cumulative" for x in
                   cta.parse_systematic(SYSTEM.replace("$210 billion","$310 billion"),DEC))
    assert cta.parse_systematic(FORWARD,dt.date(2026,11,27))[0]["core"]=={
        "kind":"systematic_forward","last_week_sell_bn":70,"next_week_sell_bn":100,
        "baseline_buy_month":"2026-12"}

def test_news_fingerprints_and_production_receipt():
    articles=[("https://hedgeweek.com/a",dt.date(2026,11,30),""),
              ("https://en.infomaxai.com/b",DEC,""),
              ("https://tickmill.com/c",DEC,"")]
    bodies={articles[0][0]:HEDGE_A,articles[1][0]:HEDGE_B,articles[2][0]:SYSTEM}
    def read(url,timeout=9):return url,"<article>"+bodies[url]+"</article>"
    events,counts=cta.collect_flow_news(today=DEC,discovery=lambda:articles,reader=read)
    kinds={e["core"]["kind"]:e for e in events}
    assert kinds["hedge_week"]["stage"]=="multiple_reports"
    assert kinds["systematic_cumulative"]["stage"]=="single_report"
    assert len(kinds)==3
    with TemporaryDirectory() as tmp:
        state=Path(tmp)/"state.json"
        sender=Mock(return_value={"message_id":995,"chat_id_match":True,"chat_id_returned":True})
        args=dict(today=DEC,discovery=lambda:articles,reader=read,state_path=state,
                  sender=sender,fx_reader=lambda day:("1326.10","2026-12-01"))
        result=cta.run(validate_only=True,**args)
        assert result["status"]=="alert_due" and not state.exists() and sender.call_count==0
        result=cta.run(validate_only=False,**args)
        assert result["telegram_sent"] and sender.call_count==1
        state.write_text(cta.PENDING.read_text())
        result=cta.run(validate_only=False,**args)
        assert result["status"]=="duplicate_suppressed" and sender.call_count==1
        assert len(json.loads(state.read_text())["sent_keys"])==3

def test_news_same_week_conflict_withheld():
    urls=[("https://hedgeweek.com/a",DEC,""),("https://en.infomaxai.com/b",DEC,"")]
    def read(url,timeout=9):
        return url,"<article>"+(HEDGE_A if "hedgeweek" in url else
                              HEDGE_B.replace("0.7","0.9"))+"</article>"
    result,_=cta.collect_flow_news(today=DEC,discovery=lambda:urls,reader=read)
    assert result==[]


def test_rss_search_budget_includes_hedge_headlines_and_distinct_queries():
    from email.utils import format_datetime
    from urllib.parse import unquote
    now=dt.datetime.now(cta.NY)
    when=format_datetime(now)
    def feed(url,timeout=7):
        query=unquote(url)
        if "prime brokerage hedge funds" in query:
            headlines=[("https://hedgeweek.com/new-hedge-flow","Hedge funds turn net buyers of US equities")]
        else:
            axis=sum(ord(c) for c in query)%100000
            headlines=[(f"https://marketwatch.com/story/cta-{axis}-{i}",f"Goldman CTA scenario {i}") for i in range(12)]
        xml="<rss><channel>"+"".join("<item><title>"+title+"</title><link>"+link+
            "</link><pubDate>"+when+"</pubDate></item>" for link,title in headlines)+"</channel></rss>"
        return url,xml
    items=cta.rss_discovery(reader=feed)
    assert len(items)<=30
    assert any(url=="https://hedgeweek.com/new-hedge-flow" for url,_,_ in items)
