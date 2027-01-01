from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import treasury_positioning_watch as watch  # noqa: E402


def test_select_week_reference_uses_calendar_week_not_observation_count():
    points = [
        ("2026-09-22", 100.0),
        ("2026-09-24", 110.0),
        ("2026-09-25", 120.0),
        ("2026-09-28", 130.0),
        ("2026-09-29", 140.0),
        ("2026-10-01", 150.0),
    ]
    assert watch.select_week_reference(points) == (
        "2026-10-01",
        150.0,
        "2026-09-24",
        110.0,
    )


def test_select_week_reference_fails_without_calendar_week_anchor():
    with pytest.raises(RuntimeError):
        watch.select_week_reference([
            ("2026-09-29", 140.0),
            ("2026-10-01", 150.0),
        ])


def _cftc_rows():
    return {
        label: {
            "oi": 1_000_000 + i,
            "long": 100_000 + i,
            "short": 200_000 + i,
            "net": -100_000,
            "net_change": -10_000,
        }
        for i, label in enumerate(watch.CONTRACTS, start=1)
    }


def test_cftc_crosscheck_accepts_exact_official_match():
    rows = _cftc_rows()
    html_rows = {
        label: {key: int(rows[label][key]) for key in ("oi", "long", "short")}
        for label in rows
    }
    assert watch.validate_cftc_crosscheck(
        "2026-09-29",
        rows,
        "2026-09-29",
        html_rows,
    ) is True


def test_cftc_crosscheck_fails_closed_on_mismatch():
    rows = _cftc_rows()
    html_rows = {
        label: {key: int(rows[label][key]) for key in ("oi", "long", "short")}
        for label in rows
    }
    html_rows["10년"]["short"] += 1
    with pytest.raises(RuntimeError, match="CFTC source mismatch"):
        watch.validate_cftc_crosscheck(
            "2026-09-29",
            rows,
            "2026-09-29",
            html_rows,
        )


@pytest.mark.parametrize("latest,previous,weekly", [
    ("2026-12-28", "2026-12-23", "2026-12-21"),
    ("2026-12-30", "2026-12-28", "2026-12-23"),
    ("2026-12-08", "2026-12-01", "2026-12-01"),
])
def test_cftc_semiweekly_reports_use_weekly_anchor(monkeypatch, latest, previous, weekly):
    # Report changes are relative to the previous publication, while the
    # displayed weekly changes are calculated from the weekly anchor.
    values = {weekly: (1000, 2000), previous: (1023, 2029), latest: (1030, 2040)}
    if previous == weekly:
        values[previous] = (1000, 2000)
    rows = []
    for meta in watch.CONTRACTS.values():
        for date, (lng, short) in values.items():
            rows.append({
                "report_date_as_yyyy_mm_dd": date,
                "cftc_contract_market_code": meta["code"],
                "lev_money_positions_long": str(lng), "lev_money_positions_short": str(short),
                "open_interest_all": "10000", "change_in_lev_money_long": "7",
                "change_in_lev_money_short": "11",
                "pct_of_oi_lev_money_long": str(lng / 100),
                "pct_of_oi_lev_money_short": str(short / 100),
            })

    class Response:
        def raise_for_status(self): pass
        def json(self): return rows

    monkeypatch.setattr(watch.requests, "get", lambda *a, **kw: Response())
    monkeypatch.setattr(watch, "ensure_recent_date", lambda *a: None)
    html = {label: {"long": 1030, "short": 2040, "oi": 10000} for label in watch.CONTRACTS}
    monkeypatch.setattr(watch, "get_cftc_official_html", lambda: (latest, html))
    if previous == weekly:
        # A single weekly publication reports the entire interval.
        for row in rows:
            if row["report_date_as_yyyy_mm_dd"] == latest:
                row.update(change_in_lev_money_long="30", change_in_lev_money_short="40")
    got, anchor, results = watch.get_cftc_positions()
    assert (got, anchor) == (latest, weekly)
    for row in results.values():
        assert (row["long_change"], row["short_change"], row["net_change"]) == (30, 40, -10)
        assert row["previous_report_date"] == previous
        assert row["published_previous_report_changes"]["net_change"] == (-10 if previous == weekly else -4)


def test_cftc_weekly_anchor_uses_observed_dates_and_refuses_long_gaps():
    history = [{"date": "2026-12-28", "long": 100, "short": 200, "net": -100},
               {"date": "2026-12-21", "long": 90, "short": 210, "net": -120},
               {"date": "2026-12-16", "long": 80, "short": 220, "net": -140}]
    assert watch.cftc_weekly_anchor("2026-12-30", history)["date"] == "2026-12-21"
    assert watch.cftc_weekly_anchor("2027-01-15", history) is None


def test_treasury_new_year_uses_prior_published_year_only_on_404(monkeypatch):
    import datetime as dt
    import urllib.error

    def unavailable():
        raise urllib.error.HTTPError("https://example.org", 404, "not found", {}, None)

    records = [{"date": "2026-12-31", "2Y": 4.0, "10Y": 4.2, "30Y": 4.5, "source": "official"}]
    monkeypatch.setattr(watch, "fetch_ust_curve_with_history", unavailable)
    monkeypatch.setattr(watch, "_fetch_ust_curve_records", lambda year, key: records if year == 2026 else [])
    jan_first_kst = dt.datetime(2027, 1, 1, 2, tzinfo=watch.KST)
    curve, history, errors = watch.fetch_positioning_ust_curve_with_history(jan_first_kst)
    assert curve["ust30"].date == "2026-12-31" and history == records and errors == {}
    with pytest.raises(urllib.error.HTTPError):
        watch.fetch_positioning_ust_curve_with_history(dt.datetime(2027, 2, 1, tzinfo=watch.KST))

    def server_error():
        raise urllib.error.HTTPError("https://example.org", 503, "unavailable", {}, None)

    monkeypatch.setattr(watch, "fetch_ust_curve_with_history", server_error)
    with pytest.raises(urllib.error.HTTPError):
        watch.fetch_positioning_ust_curve_with_history(jan_first_kst)


def test_classify_three_short_expansions_and_repo_growth():
    rows = {
        "2년": {"net": -10, "net_change": +2},
        "5년": {"net": -10, "net_change": -2},
        "10년": {"net": -10, "net_change": -3},
        "30년": {"net": -10, "net_change": -4},
    }
    repo = {"state": "안정", "dvp_week_pct": 7.6}
    label, reason = watch.classify(rows, repo)
    assert label == "숏·레버리지 확대 가능성"
    assert "3개" in reason
    assert "+7.6%" in reason


def test_zb_and_ultra_bond_contracts_are_separated():
    assert watch.CONTRACTS["30년"]["code"] == "020601"
    assert watch.CONTRACTS["초장기(UB)"]["code"] == "020604"
    assert watch.CONTRACTS["30년"]["name"] == "UST BOND"
    assert watch.CONTRACTS["초장기(UB)"]["name"] == "ULTRA UST BOND"
    assert watch.CORE_CONTRACTS == ("2년", "5년", "10년", "30년")


def test_ultra_position_does_not_change_existing_core_regime_thresholds():
    rows = {
        "2년": {"net": -10, "net_change": 2},
        "5년": {"net": -10, "net_change": 2},
        "10년": {"net": -10, "net_change": -2},
        "30년": {"net": -10, "net_change": -2},
        "초장기(UB)": {"net": -10, "net_change": 400},
    }
    repo = {"state": "스트레스", "dvp_week_pct": 1.0}
    head, _ = watch.classify(rows, repo)
    assert head == "혼조·추가 확인"


def test_cftc_contract_name_anchor_blocks_ultra_substring_match():
    import re
    sample = "\nULTRA UST BOND - CHICAGO BOARD OF TRADE\nOpen Interest is 999\nUST BOND - CHICAGO BOARD OF TRADE\nOpen Interest is 123\n"
    pattern = r"(?m)^\s*" + re.escape(watch.CONTRACTS["30년"]["name"]) + r"\s*-\s*CHICAGO BOARD OF TRADE\b"
    match = re.search(pattern, sample, re.I)
    assert match is not None
    assert match.group(0).strip() == "UST BOND - CHICAGO BOARD OF TRADE"


def test_ctd_switch_requires_delivery_basket_not_cash_bond_yield():
    assert "cmegroup.com" in watch.CME_CTD_EDUCATION_URL
    assert watch.CONTRACTS["초장기(UB)"]["name"] == "ULTRA UST BOND"
    assert "6.00%" in watch.jpm_30y_signal(6.0)


def test_us_rate_holiday_skips_columbus_day_2026():
    import datetime as dt
    from zoneinfo import ZoneInfo

    assert watch.nyfed_closed(dt.date(2026, 10, 12))
    assert not watch.nyfed_closed(dt.date(2026, 10, 9))
    before = dt.datetime(2026, 10, 13, 5, 22, tzinfo=ZoneInfo("America/New_York"))
    assert watch.completed_publication_days("2026-10-08", 8, before) == 1
    assert watch.ensure_recent_funding_date(
        "SOFR/TGCR", "2026-10-08", publish_hour=8, max_lag=1, now_ny=before
    ) == 1


def test_sofr_lag_becomes_stale_after_expected_publication():
    import datetime as dt
    from zoneinfo import ZoneInfo

    after = dt.datetime(2026, 10, 13, 8, 20, tzinfo=ZoneInfo("America/New_York"))
    assert watch.completed_publication_days("2026-10-08", 8, after) == 2
    with pytest.raises(RuntimeError, match="publication lag"):
        watch.ensure_recent_funding_date(
            "SOFR/TGCR", "2026-10-08", publish_hour=8, max_lag=1, now_ny=after
        )


def test_ofr_cutoff_is_3pm_ny_and_holidays_not_calendar_days():
    import datetime as dt
    from zoneinfo import ZoneInfo

    before = dt.datetime(2026, 10, 13, 14, 40, tzinfo=ZoneInfo("America/New_York"))
    after = dt.datetime(2026, 10, 13, 15, 20, tzinfo=ZoneInfo("America/New_York"))
    assert watch.completed_publication_days("2026-10-08", 15, before) == 1
    assert watch.completed_publication_days("2026-10-08", 15, after) == 2
    assert watch.ensure_recent_funding_date(
        "OFR DVP Repo", "2026-10-08", publish_hour=15, max_lag=2, now_ny=after
    ) == 2


def test_funding_freshness_fails_for_future_date_and_real_staleness():
    import datetime as dt
    from zoneinfo import ZoneInfo

    now = dt.datetime(2026, 10, 14, 16, 0, tzinfo=ZoneInfo("America/New_York"))
    with pytest.raises(RuntimeError, match="future-dated"):
        watch.completed_publication_days("2026-10-15", 8, now)
    with pytest.raises(RuntimeError, match="publication lag"):
        watch.ensure_recent_funding_date(
            "OFR DVP Repo", "2026-10-08", publish_hour=15, max_lag=2, now_ny=now
        )

def test_covering_candidate_requires_falling_gross_shorts_not_just_net_change():
    row={"net":-500000,"long_change":-10,"short_change":-110,"net_change":100}
    assert "숏 축소 우세" in watch.gross_position_driver(row)
    assert "신규 롱 증가 아님" in watch.position_note(row)


def test_new_long_addition_with_more_shorts_is_not_short_covering():
    row={"net":-1000,"long_change":150,"short_change":100,"net_change":50}
    assert watch.position_note(row)=="롱 증가 중심(숏 축소 아님)"


def test_simultaneous_long_addition_short_reduction_identified():
    row={"net":-1000,"long_change":20,"short_change":-100,"net_change":120}
    assert watch.position_note(row)=="숏 축소 우세·롱 증가 동반"


def test_oct20_ultra_public_cftc_does_not_imply_jpm_client_neutrality():
    row={"net":-804808,"long_change":6234,"short_change":95313,"net_change":-89079}
    assert watch.gross_position_driver(row)=="숏 증가가 롱 증가 앞섬"
    assert "중립" not in watch.gross_position_driver(row)


def test_bad_gross_net_arithmetic_fails_closed():
    row={"long_change":30,"short_change":-20,"net_change":100}
    with pytest.raises(ValueError,match="gross long/short"):
        watch.gross_position_driver(row)


def test_telegram_ack_requires_correct_chat_and_positive_message_id(monkeypatch):
    import json

    class FakeResponse:
        def __init__(self,payload): self.raw=json.dumps(payload).encode("utf-8")
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def read(self): return self.raw

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN","test-fixture-only")
    monkeypatch.setenv("TELEGRAM_CHAT_ID","-10012345")
    correct={"ok":True,"result":{"message_id":488,"chat":{"id":-10012345}}}
    monkeypatch.setattr(
        watch.urllib.request,"urlopen",
        lambda *args,**kwargs: FakeResponse(correct)
    )
    assert watch.send_telegram("CFTC fixture") == 488
    invalid=[
        {"ok":False,"result":correct["result"]},
        {"ok":True,"result":{"chat":{"id":-10012345}}},
        {"ok":True,"result":{"message_id":True,"chat":{"id":-10012345}}},
        {"ok":True,"result":{"message_id":488,"chat":{"id":-10098765}}},
        {"ok":True,"result":{"message_id":488,"chat":{}}},
    ]
    for bad in invalid:
        monkeypatch.setattr(
            watch.urllib.request,"urlopen",
            lambda *args,_bad=bad,**kwargs: FakeResponse(_bad)
        )
        with pytest.raises(RuntimeError):
            watch.send_telegram("CFTC fixture")


def test_contracts_and_observation_scope_stay_separate():
    assert watch.CONTRACTS["30년"]["code"] == "020601"
    assert watch.CONTRACTS["초장기(UB)"]["code"] == "020604"
    row={"net":-100000,"long_change":0,"short_change":-200,"net_change":200}
    assert watch.position_note(row)=="숏 축소 우세(신규 롱 증가 아님)"



def test_photo_receipt_and_no_duplicate_request(monkeypatch,tmp_path):
    image=tmp_path/"test.png"
    image.write_bytes(b"test-fixture")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN","fixture-only")
    monkeypatch.setenv("TELEGRAM_CHAT_ID","-10012345")
    calls=[]
    class Response:
        status_code=200
        def __init__(self,payload):self.payload=payload
        def json(self):return self.payload
    correct={"ok":True,"result":{"message_id":55,"chat":{"id":-10012345},"photo":[{"file_id":"fixture"}]}}
    def post(url,**kwargs):
        assert url.endswith("/sendPhoto")
        assert kwargs["data"]["chat_id"]=="-10012345"
        assert kwargs["files"]["photo"][1].read()==b"test-fixture"
        calls.append(url)
        return Response(correct)
    monkeypatch.setattr(watch.requests,"post",post)
    receipt=watch.send_telegram_photo(image,"image caption")
    assert receipt=={"message_id":55,"chat_id_returned":True,"chat_id_match":True,
                     "delivery_type":"photo","photo_returned":True}
    assert len(calls)==1
    for bad in (
        {"ok":True,"result":{"message_id":55,"chat":{"id":-10098765},"photo":[{"file_id":"x"}]}},
        {"ok":True,"result":{"message_id":True,"chat":{"id":-10012345},"photo":[{"file_id":"x"}]}},
        {"ok":True,"result":{"message_id":55,"chat":{"id":-10012345}}},
    ):
        monkeypatch.setattr(watch.requests,"post",lambda *a,_bad=bad,**kw:Response(_bad))
        with pytest.raises(RuntimeError):
            watch.send_telegram_photo(image,"image caption")


def test_photo_render_exact_rows_and_anchor_dates(tmp_path):
    import hashlib
    # This shared suite also runs under the separate JPM threshold workflow.
    # The dedicated photo-report workflow installs Pillow and Noto CJK.
    pytest.importorskip("PIL")
    from PIL import Image
    import treasury_positioning_image as report
    if not report.REGULAR.is_file() or not report.BOLD.is_file():
        pytest.skip("Dedicated photo-report Korean font dependency not installed")
    from market_time_windows import select_monthly_anchors
    rows={}
    for i,label in enumerate(watch.CONTRACTS):
        rows[label]={"long":1000+i,"short":2000+i,"net":-1000,"oi":10000,
                     "net_oi_pct":-10.0,"previous_net":-1100,
                     "net_change":100,"long_change":20,"short_change":-80}
    history=[
        {"date":"2026-08-28","10Y":4.73,"30Y":5.22,"SOFR":3.64,"TGCR":3.62},
        {"date":"2026-09-30","10Y":5.29,"30Y":5.64,"SOFR":3.9,"TGCR":3.89},
        {"date":"2026-10-30","10Y":4.94,"30Y":5.31,"SOFR":3.95,"TGCR":3.94},
    ]
    anchors=select_monthly_anchors(history,"2026-11-30")
    assert report.rate_cells(anchors,"10Y",4.93,3)[2]==[
        "4.730%","+20.0bp","목표 2026-08-30","관측 2026-08-28"]
    v={"checked_at_kst":"2026-12-01T18:00:00+09:00",
       "cftc":{"latest":"2026-11-24","previous":"2026-11-17","rows":rows},
       "repo":{"date":"2026-11-27","state":"안정","sofr":3.98,"tgcr":3.95,
               "spread_bp":3,"move_bp":3,"dvp_date":"2026-11-27","dvp_value":3.12e12,
               "dvp_old_date":"2026-11-20","dvp_week_pct":2.4,
               "monthly_comparisons":{"sofr":anchors,"tgcr":anchors}},
       "treasury_10y":{"date":"2026-11-30","yield":4.93},
       "treasury_30y":{"date":"2026-11-30","yield":5.31},
       "treasury_curve_monthly_comparisons":{"10Y":anchors,"30Y":anchors},
       "position_drivers":{k:watch.position_note(x) for k,x in rows.items()},
       "jpm_30y_signal":"5.59% 아래·5.25% 위 → 반전 미확인",
       "classification":{"overall":"질서 있는 숏·베이시스 축소 가능성","reason":"핵심 만기 축소 + 레포 안정",
                         "technical":"기술·포지셔닝 혼조","technical_reason":"30년물 5.31%"},
       "dvp_fx":None}
    image=tmp_path/"report.png"
    meta=report.render_image(v,"베이시스 해석: 직접 확인 전\nCTD·금리 민감도 확인:\n다음 확인: CFTC",image)
    with Image.open(image) as photo:
        assert photo.format=="PNG" and photo.width==1440 and photo.height>1000
        assert photo.width+photo.height<=10000
    assert meta["sha256"]==hashlib.sha256(image.read_bytes()).hexdigest()
    assert "CTD·DV01" in watch.image_caption(v)
    assert len(watch.image_caption(v))<=1024
    assert report.repo_krw(v["repo"],None) is None
    rows["2년"]["net_change"]+=1
    with pytest.raises(ValueError,match="arithmetic mismatch"):
        report.render_image(v,"베이시스 해석: 직접 확인 전",image)


def test_state_corruption_refuses_duplicate_reset(monkeypatch,tmp_path):
    state=tmp_path/"broken.json"
    state.write_text("{broken")
    monkeypatch.setattr(watch,"STATE",state)
    with pytest.raises(RuntimeError,match="do not reset or resend"):
        watch.load_state()


def test_gross_short_increase_does_not_claim_long_increase():
    assert watch.gross_position_driver({"long_change":-10,"short_change":20,"net_change":-30})=="숏 증가·롱 축소 동반"
    assert watch.gross_position_driver({"long_change":0,"short_change":20,"net_change":-20})=="숏 증가(롱 변화 없음)"
