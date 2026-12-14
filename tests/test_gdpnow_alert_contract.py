#!/usr/bin/env python3
"""Offline contracts for GDPNow rate alerts, data validation and outage detection."""
import datetime as dt
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
import gdpnow_long_rates_watch as watch
import gdpnow_long_rates_reformat as formatter
import gdpnow_watch_health as health
import gdpnow_intraday_rate_reaction as intraday
import gdpnow_state_merge_guard as state_merge
import gdpnow_history_recovery as recovery

SERIES=[
    "GDPNOW","PCECONTRIBNOW","EQUIPCONTRIBNOW","IPPCONTRIBNOW",
    "STRUCTCONTRIBNOW","RESCONTRIBNOW","GOVCONTRIBNOW",
    "CHNGNETEXPORTSCONTRIBNOW","CHNGNETINVENTCONTRIBNOW",
]

class WatchContractTests(unittest.TestCase):
    def row(self, date, gdp, cipi, pce=2., equipment=1., ipp=.4, nonres=.2, residential=-.1, govt=.3, net_exports=-.6):
        return watch.GdpRow(date,"test",gdp,pce,equipment,ipp,nonres,residential,govt,net_exports,cipi)


    def test_actual_prior_release_not_last_stored_date(self):
        current = recovery.ROWS[2]
        old, actual = recovery.ROWS[:2]
        current.release = "FRED/Atlanta Fed 공식 GDPNow"
        meta = {"year":"2026","quarter":"Q4","headline":"1.6","commentary_date":"December 8","previous_commentary_date":"December 1","previous_headline":"3.1"}
        with patch.object(watch,"fetch_contrib_rows",return_value=[old,actual,current]):
            prev, note, gaps = watch.resolve_release_history([old,current],meta,old.date)
        self.assertEqual(prev.date,"2026-12-01")
        self.assertEqual(gaps[0]["date"],"2026-12-01")
        self.assertIn("하락",formatter.rate_signal(current,prev)[0])
        self.assertIn("12-01",note)

    def test_unverified_actual_prior_never_uses_stale_saved_comparison(self):
        old, current = recovery.ROWS[0], recovery.ROWS[2]
        current.release = "FRED/Atlanta Fed 공식 GDPNow"
        meta = {"year":"2026","quarter":"Q4","headline":"1.6","commentary_date":"December 8","previous_commentary_date":"December 1"}
        with patch.object(watch,"fetch_contrib_rows",side_effect=TimeoutError):
            prev,note,gaps = watch.resolve_release_history([old,current],meta,old.date)
        self.assertIsNone(prev)
        self.assertIn("유보",formatter.rate_signal(current,prev)[0])
        self.assertIn("2026-12-01",note)
        self.assertEqual(gaps[0]["expected_previous_date"],"2026-12-01")

    def test_normal_adjacent_release_uses_confirmed_prior_without_extra_history_request(self):
        old,current = recovery.ROWS[1:]
        current.release = "FRED/Atlanta Fed 공식 GDPNow"
        meta = {"year":"2026","quarter":"Q4","headline":"1.6","commentary_date":"December 8","previous_commentary_date":"December 1"}
        with patch.object(watch,"fetch_contrib_rows") as fetch:
            prev,note,gaps = watch.resolve_release_history([old,current],meta,old.date)
        self.assertEqual(prev.date,old.date)
        self.assertEqual(gaps,[])
        fetch.assert_not_called()

    def test_historical_correction_preserves_actual_dates_and_directions(self):
        message = recovery.render_message()
        self.assertIn("2026-12-01",message)
        self.assertIn("2026-12-08",message)
        self.assertIn("상승 압력 강",message)
        self.assertIn("하락 압력 강",message)
        self.assertIn("-1.2810%p",message)
        self.assertLessEqual(len(message.encode("utf-16-le"))//2,3900)

    def test_recovery_rejects_mismatched_chat_or_missing_message_id(self):
        self.assertEqual(recovery.confirmed_message_id({"chat":{"id":42},"message_id":7},42),7)
        with self.assertRaises(RuntimeError):
            recovery.confirmed_message_id({"chat":{"id":43},"message_id":7},42)
        with self.assertRaises(RuntimeError):
            recovery.confirmed_message_id({"chat":{"id":42}},42)

    def test_existing_attempt_or_receipt_never_resends_historical_message(self):
        for status in ("attempted","confirmed"):
            with patch.object(recovery,"remote_head",return_value="test"), patch.object(recovery,"read_ledger",return_value={recovery.KEY:{"status":status}}), patch.object(recovery,"telegram") as send:
                self.assertEqual(recovery.main(),0)
                send.assert_not_called()

    def test_net_growth_boost_increases_rate_pressure(self):
        a=self.row("2026-10-01",3.,.5,pce=2,equipment=.4)
        b=self.row("2026-10-08",4.,.5,pce=2.8,equipment=.7)
        label, _, reasons=formatter.rate_signal(b,a)
        self.assertIn("상승",label)
        self.assertTrue(reasons)

    def test_weak_private_demand_lowers_rate_pressure(self):
        a=self.row("2026-10-01",4.,.5,pce=2.6,equipment=.9)
        b=self.row("2026-10-08",3.,.5,pce=1.6,equipment=.3)
        label, _, _=formatter.rate_signal(b,a)
        self.assertIn("하락",label)

    def test_missing_private_data_must_not_be_certain(self):
        a=self.row("2026-10-01",4.,1.,pce=None,equipment=None,ipp=None,nonres=None,residential=None)
        b=self.row("2026-10-08",3.,1.,pce=None,equipment=None,ipp=None,nonres=None,residential=None)
        label, _, _=formatter.rate_signal(b,a)
        self.assertNotIn("압력 강",label)

    def test_empty_history_neutral(self):
        label,_,_=formatter.rate_signal(self.row("2026-10-08",3.,1.),None)
        self.assertIn("유보",label)

    def test_fred_component_crosscheck_and_date(self):
        # Synthetic complete official-via-FRED data with exact component sum 3.6.
        vals={"GDPNOW":3.6,"PCECONTRIBNOW":2.0,"EQUIPCONTRIBNOW":.6,
              "IPPCONTRIBNOW":.3,"STRUCTCONTRIBNOW":.1,"RESCONTRIBNOW":-.1,
              "GOVCONTRIBNOW":.2,"CHNGNETEXPORTSCONTRIBNOW":-.9,
              "CHNGNETINVENTCONTRIBNOW":1.4}
        self.assertAlmostEqual(sum(v for k,v in vals.items() if k!="GDPNOW"),3.6)
        head="observation_date,"+",".join(SERIES)+"\n"
        # Use a rolling fixture date. Historical canned dates must not cause
        # an otherwise healthy production pipeline to fail its preflight tests.
        today=dt.datetime.now(watch.KST).date()
        qmonth=((today.month-1)//3)*3+1
        quarter_date=f"{today.year}-{qmonth:02d}-01"
        data=quarter_date+","+",".join(str(vals[x]) for x in SERIES)+"\n"
        zone=dt.datetime.now(intraday.CHICAGO).tzname()
        page=f"<p>Q{(qmonth-1)//3+1} {today.year}: 3.6000</p><p>Updated: {today.strftime('%b')} {today.day}, {today.year} 11:02 AM {zone}</p>"
        def fake_get(url,timeout=30):
            return (page if "/series/GDPNOW" in url else head+data).encode("utf-8")
        with patch.object(watch,"http_get",side_effect=fake_get),patch.object(watch,"load_state",return_value={}):
            row=watch.fetch_contrib_rows_fred()[-1]
        self.assertAlmostEqual(row.gdp,3.6)
        self.assertEqual(row.date,today.isoformat())
        self.assertEqual(row.quarter,f"{today.year}-Q{(qmonth-1)//3+1}")
        self.assertAlmostEqual(row.cipi,1.4)

    def test_stale_fred_timestamp_is_rejected_as_a_separate_test(self):
        # Verify the REAL staleness guard with a deliberately old fixture,
        # rather than allowing the normal success fixture to age and break CI.
        old_date=dt.datetime.now(watch.KST).date()-dt.timedelta(days=20)
        qmonth=((old_date.month-1)//3)*3+1
        quarter_date=f"{old_date.year}-{qmonth:02d}-01"
        values=["3.6","2.0",".6",".3",".1","-.1",".2","-.9","1.4"]
        csv="observation_date,"+",".join(SERIES)+"\n"+quarter_date+","+",".join(values)+"\n"
        page=f"<p>Q{(qmonth-1)//3+1} {old_date.year}: 3.6000</p><p>Updated: {old_date.strftime('%b')} {old_date.day}, {old_date.year} 11:02 AM CDT</p>"
        def fake_get(url,timeout=30):
            return (page if "/series/GDPNOW" in url else csv).encode("utf-8")
        with patch.object(watch,"http_get",side_effect=fake_get),patch.object(watch,"load_state",return_value={}):
            with self.assertRaisesRegex(RuntimeError,"stale"):
                watch.fetch_contrib_rows_fred()

    def test_inconsistent_component_vintages_refused(self):
        values=["3.6","2.0",".6",".3",".1","-.1",".2","-.9",".1"]
        txt="observation_date,"+",".join(SERIES)+"\n"+"2026-07-01,"+",".join(values)+"\n"
        with patch.object(watch,"http_get",return_value=txt.encode()),patch.object(watch,"load_state",return_value={}):
            with self.assertRaisesRegex(RuntimeError,"reconciliation"):
                watch.fetch_contrib_rows_fred()

    def test_health_no_spam_same_day(self):
        with tempfile.TemporaryDirectory() as t:
            state=pathlib.Path(t)/"prior.json"
            p=pathlib.Path(t)/"pending.json"
            with patch.object(health,"STATE",state),patch.object(health,"PENDING",p),patch.dict("os.environ",{"SOURCE_OUTCOME":"failure","SEND_OUTCOME":"skipped"}),patch.object(health,"send_message",return_value=981) as send:
                self.assertEqual(health.main(),0)
                first=json.loads(p.read_text(encoding="utf-8"))
                self.assertTrue(first["failing"])
                state.write_text(json.dumps(first),encoding="utf-8")
                self.assertEqual(health.main(),0)
                self.assertEqual(send.call_count,1)


    def test_same_gdpnow_headline_with_changed_consumption_not_repeated(self):
        old=self.row("2026-10-20",3.50,1.90,pce=2.0)
        state={"observation_key":"2026-10-20|3.5000|1.9000",
               "latest":old.__dict__}
        self.assertTrue(watch.equivalent_gdpnow_observation(
            state,old,formatter.private_final_contribution(old)))
        changed=self.row("2026-10-20",3.50,1.90,pce=2.25)
        self.assertFalse(watch.equivalent_gdpnow_observation(
            state,changed,formatter.private_final_contribution(changed)))
        # Once the component update has been sent and persisted, a 15-minute
        # scheduled recheck must not re-send the same observation.
        updated={"observation_key":state["observation_key"],"latest":changed.__dict__}
        self.assertTrue(watch.equivalent_gdpnow_observation(
            updated,changed,formatter.private_final_contribution(changed)))

    def test_source_name_change_does_not_trigger_false_alert(self):
        row=self.row("2026-10-20",3.50,1.90)
        state={"observation_key":"2026-10-20|3.5000|1.9000|legacy source",
               "latest":row.__dict__}
        rerouted=self.row("2026-10-20",3.50,1.90)
        rerouted.release="FRED restored"
        self.assertTrue(watch.equivalent_gdpnow_observation(
            state,rerouted,formatter.private_final_contribution(rerouted)))

    def test_health_alert_identifies_preflight_failure_not_atlanta_data(self):
        with tempfile.TemporaryDirectory() as t:
            state=pathlib.Path(t)/"prior.json"; pending=pathlib.Path(t)/"pending.json"
            env={"VALIDATION_OUTCOME":"failure","SOURCE_OUTCOME":"skipped",
                 "HAS_ALERT":"no","SEND_OUTCOME":"skipped"}
            with patch.object(health,"STATE",state),patch.object(health,"PENDING",pending),patch.dict("os.environ",env),patch.object(health,"send_message",return_value=541) as send:
                self.assertEqual(health.main(),0)
                self.assertEqual(send.call_count,1)
                self.assertIn("자동 회귀검증 실패",send.call_args.args[0])
                self.assertNotIn("상태: GDPNow 공식 자료 조회 단계 실패",send.call_args.args[0])
                self.assertEqual(json.loads(pending.read_text())["last_validation_outcome"],"failure")

    def test_quarter_rollover_does_not_create_false_rate_pressure(self):
        old=self.row("2026-10-28",3.6,1.8,pce=2.7)
        new=self.row("2026-10-29",1.2,0.3,pce=0.8)
        old.quarter="2026-Q3"; new.quarter="2026-Q4"
        label, thesis, _=formatter.rate_signal(new, old)
        self.assertIn("분기 전환",label)
        self.assertIn("서로 다른 경제기간",thesis)
        self.assertNotIn("하락 압력 강",label)

    def test_same_quarter_change_is_still_classified(self):
        old=self.row("2026-10-15",3.2,1.7,pce=2.2)
        new=self.row("2026-10-20",3.7,1.7,pce=2.9)
        old.quarter=new.quarter="2026-Q3"
        label, _, _=formatter.rate_signal(new, old)
        self.assertIn("상승",label)

    def test_monotonic_gdp_state_prevents_regression(self):
        current={"latest":{"date":"2026-10-20"},"checked_at_kst":"2026-10-26T01:55:00+09:00"}
        older={"latest":{"date":"2026-10-15"},"checked_at_kst":"2026-10-26T01:59:00+09:00"}
        self.assertFalse(state_merge.should_replace("gdp",older,current))
        current_same_date_older_check={"latest":{"date":"2026-10-20"},"checked_at_kst":"2026-10-26T01:54:00+09:00"}
        self.assertFalse(state_merge.should_replace("gdp",current_same_date_older_check,current))
        newer={"latest":{"date":"2026-10-27"},"checked_at_kst":"2026-10-27T01:50:00+09:00"}
        self.assertTrue(state_merge.should_replace("gdp",newer,current))

    def test_monotonic_health_prevents_stale_failed_status(self):
        healthy={"failing":False,"last_status_change_kst":"2026-10-26T01:56:30+09:00"}
        old_failed={"failing":True,"last_status_change_kst":"2026-10-26T01:55:00+09:00"}
        self.assertFalse(state_merge.should_replace("health",old_failed,healthy))
        self.assertTrue(state_merge.should_replace("health",healthy,old_failed))

    def test_yield_units_cboe_and_yahoo_normalized(self):
        self.assertAlmostEqual(intraday.normalize_yahoo_yield(52.94), 5.294)
        self.assertAlmostEqual(intraday.normalize_yahoo_yield(5.294), 5.294)
        with self.assertRaises(ValueError):
            intraday.normalize_yahoo_yield(0.0)
        with self.assertRaises(ValueError):
            intraday.normalize_yahoo_yield(-2.)

    def test_event_quotes_cannot_use_two_minutes_later(self):
        base=dt.datetime(2026,10,8,16,2,tzinfo=dt.timezone.utc)
        points=[(base+dt.timedelta(minutes=3),5.34),
                (base+dt.timedelta(minutes=1),5.31)]
        self.assertIsNone(intraday.point_nearest(points,base,max_gap_min=0))
        self.assertAlmostEqual(intraday.point_nearest(points,base,max_gap_min=1)[1],5.31)

    def test_health_when_alert_exists_and_sender_skipped_is_failure(self):
        with tempfile.TemporaryDirectory() as t:
            state=pathlib.Path(t)/"prior.json"; p=pathlib.Path(t)/"pending.json"
            env={"SOURCE_OUTCOME":"success","HAS_ALERT":"yes",
                "EVENT_OUTCOME":"success","FORMAT_OUTCOME":"success",
                "ENRICH_OUTCOME":"success","ROUTE_OUTCOME":"success",
                "SEND_OUTCOME":"skipped"}
            with patch.object(health,"STATE",state),patch.object(health,"PENDING",p),patch.dict("os.environ",env),patch.object(health,"send_message",return_value=999):
                self.assertEqual(health.main(),0)
                self.assertTrue(json.loads(p.read_text())["failing"])

    def test_health_nominal_poll_does_not_commit_churn(self):
        with tempfile.TemporaryDirectory() as t:
            state=pathlib.Path(t)/"prior.json"; p=pathlib.Path(t)/"pending.json"
            state.write_text('{"failing":false}')
            env={"SOURCE_OUTCOME":"success","HAS_ALERT":"no","SEND_OUTCOME":"skipped"}
            with patch.object(health,"STATE",state),patch.object(health,"PENDING",p),patch.dict("os.environ",env),patch.object(health,"send_message") as sender:
                self.assertEqual(health.main(),0)
                self.assertFalse(p.exists())
                sender.assert_not_called()

    def test_market_timestamp_timeout_preserves_gdp_delivery(self):
        with tempfile.TemporaryDirectory() as t:
            result=pathlib.Path(t)/"reaction.json"
            with patch.object(intraday,"RESULT",result),patch.object(intraday,"load_event_date",return_value="2026-12-08"),patch.object(intraday,"fetch_fred_updated_at",side_effect=TimeoutError("test")):
                self.assertEqual(intraday.main(),0)
                report=json.loads(result.read_text())
                self.assertIn("TimeoutError",report["error"])
                self.assertNotIn("ten_year",report)

    def test_failed_one_market_does_not_discard_other_quotes(self):
        with tempfile.TemporaryDirectory() as t:
            result=pathlib.Path(t)/"reaction.json"
            stamp=dt.datetime(2026,12,8,16,30,tzinfo=dt.timezone.utc)
            with patch.object(intraday,"RESULT",result),patch.object(intraday,"load_event_date",return_value="2026-12-08"),patch.object(intraday,"fetch_fred_updated_at",return_value=(stamp,None)),patch.object(intraday,"analyze_yield",side_effect=[TimeoutError("test"),{"change_30m_bp":2.0}]),patch.object(intraday,"analyze_oil",return_value={"day_change_at_pct":1.0}):
                self.assertEqual(intraday.main(),0)
                report=json.loads(result.read_text())
                self.assertNotIn("ten_year",report)
                self.assertIn("thirty_year",report)
                self.assertIn("brent",report)
                self.assertIn("wti",report)

if __name__=="__main__":
    unittest.main()
