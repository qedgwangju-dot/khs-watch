import datetime as dt
import importlib.util
import pathlib
import tempfile
import unittest
from zoneinfo import ZoneInfo
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("credit",pathlib.Path(__file__).parents[1]/"scripts/korea_credit_spread_watch.py")
c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)

def sample(cp_cd=20,credit=60,n=12):
    rows=[]; day=dt.date(2026,9,1)
    for _ in range(n):
        while day.weekday()>=5: day+=dt.timedelta(days=1)
        rates={"cp":3+cp_cd/100,"cd":3,"corp":3.5+credit/100,"gov":3.5}
        rows.append({"date":day.strftime('%Y%m%d'),"rates":rates,"cp_cd":cp_cd,
                     "credit":credit,"rank":c.level(cp_cd,credit)})
        day+=dt.timedelta(days=1)
    return rows

def year_sample(end=dt.date(2026,11,16)):
    """연초부터 지정일까지의 가상 영업일: 공식 수치를 가장하지 않는 테스트 자료."""
    rows=[]
    day=dt.date(2026,1,1)
    while day<=end:
        if day.weekday()<5 and day!=dt.date(2026,1,1):
            rates={"cp":3.88,"cd":3.37,"corp":4.434,"gov":3.741}
            rows.append({"date":day.strftime("%Y%m%d"),"rates":rates,
                         "cp_cd":51.0,"credit":69.3,"rank":2})
        day+=dt.timedelta(days=1)
    return rows

class CreditWatchTests(unittest.TestCase):
    def test_exact_boundary_levels(self):
        for p in ((29.99,69.99,0),(30,0,1),(0,70,1),(49.9,79.9,1),
                  (50,0,2),(0,80,2),(70,0,3),(0,90,3),(100,0,4),(0,120,4)):
            self.assertEqual(c.level(p[0],p[1]),p[2])
    def test_first_baseline(self):
        x=c.decide(sample(),{})
        self.assertTrue(x['send']);self.assertEqual(x['transition'],'최초 기준선')
        y=c.decide(sample(),{'notified_rank':0,'last_alert_signature':x['signature']})
        self.assertFalse(y['send'])
    def test_worsening_immediately(self):
        rows=sample();rows[-1]['rank']=4;rows[-1]['cp_cd']=100
        x=c.decide(rows,{'notified_rank':0})
        self.assertEqual((x['rank'],x['transition']),(4,'위험 상승'))
    def test_severe_three_consecutive(self):
        rows=sample(110,125)
        for i in (1,2): rows[-i].update(cp_cd=70,credit=95,rank=3)
        self.assertEqual(c.recovery(4,rows),4)
        rows[-3].update(cp_cd=70,credit=95,rank=3)
        self.assertEqual(c.recovery(4,rows),3)
    def test_stable_five_days(self):
        rows=sample(45,74)
        for i in range(1,5): rows[-i].update(cp_cd=20,credit=60,rank=0)
        self.assertEqual(c.recovery(1,rows),1)
        rows[-5].update(cp_cd=20,credit=60,rank=0)
        self.assertEqual(c.recovery(1,rows),0)
    def test_both_spreads_must_recover(self):
        self.assertEqual(c.recovery(3,sample(20,85)),3)
    def test_early_signal_once(self):
        rows=sample();rows[-1]['cp_cd']=31
        self.assertTrue(any('10bp' in s for s in c.early(rows)))
        rows[-2]['cp_cd']=32
        self.assertFalse(any('10bp' in s for s in c.early(rows)))
    def test_cp_absolute_threshold(self):
        rows=sample();rows[-2]['rates']['cp']=3.79;rows[-1]['rates']['cp']=4.0
        self.assertTrue(any('4.00%' in s for s in c.early(rows)))
    def test_unique_four_series_only(self):
        rows=[{'ITEM_NAME1':name,'ITEM_CODE1':code} for name,code in
              [('CP(91일)','a1'),('CD(91일)','cd1'),('회사채(3년, AA-)','aa'),('국고채(3년)','gov')]]
        with self.assertRaises(ValueError): c.codes_for(rows)
        for i,r in enumerate(rows): r['ITEM_CODE1']=str(i+1)
        self.assertEqual(set(c.codes_for(rows)),{'cp','cd','corp','gov'})
        with self.assertRaises(ValueError):c.codes_for(rows+[{'ITEM_NAME1':'CP(91일)','ITEM_CODE1':'999'}])
    def test_no_misaligned_dates(self):
        rates={k:{f'202610{d:02d}':3 for d in range(1,12)} for k in c.KINDS}
        rates['cp']={'20261016':4}
        with self.assertRaises(ValueError):
            c.aligned(rates,dt.datetime(2026,10,19,18,tzinfo=ZoneInfo('Asia/Seoul')))
    def test_stale_source(self):
        rates={k:{f'202609{d:02d}':3 for d in range(1,13)} for k in c.KINDS}
        with self.assertRaises(ValueError):
            c.aligned(rates,dt.datetime(2026,10,19,18,tzinfo=ZoneInfo('Asia/Seoul')))
    def test_message_includes_all_and_status(self):
        rows=sample(60,85)
        decision=c.decide(rows,{})
        msg=c.render(rows,decision,dt.datetime(2026,10,19,18,tzinfo=ZoneInfo('Asia/Seoul')))
        for word in ('CP–CD','회사채','국고채','하향:','다음 경계','817Y002'):
            self.assertIn(word,msg)

    def test_exact_oct19_actual_values_and_direction(self):
        rows=sample(36,68.1)
        rows[-6].update(date="20261012",rates={"cp":3.600,"cd":3.240,"corp":4.602,"gov":3.921},
                        cp_cd=36.0,credit=68.1,rank=1)
        rows[-2].update(date="20261016",rates={"cp":3.710,"cd":3.250,"corp":4.541,"gov":3.854},
                        cp_cd=46.0,credit=68.7,rank=1)
        rows[-1].update(date="20261019",rates={"cp":3.720,"cd":3.250,"corp":4.560,"gov":3.877},
                        cp_cd=47.0,credit=68.3,rank=1)
        d=c.direction_overview(rows)
        self.assertEqual(d['summary'],'단기 악화↑ · 회사채 보합→')
        self.assertAlmostEqual(d['cp_delta'],11.0)
        self.assertAlmostEqual(d['aa_delta'],0.2)
        a=c.decide(rows,{})
        m=c.render(rows,a,dt.datetime(2026,10,19,19,46,tzinfo=ZoneInfo('Asia/Seoul')))
        for text in ('방향: 단기 악화↑ · 회사채 보합→',
                     'CP–CD <b>47.0bp</b> [관찰: 30 이상·50 미만] ↑ 확대',
                     'AA- 회사채–국고채 <b>68.3bp</b> [안정: 70 미만] → 보합',
                     '전일 +1.0 / 5일 +11.0bp',
                     '전일 -0.4 / 5일 +0.2bp',
                     'CP 91일 3.720% | +1.0/+12.0bp',
                     'CD 91일 3.250% | +0.0/+1.0bp',
                     '회사채 AA- 3년 4.560% | +1.9/-4.2bp',
                     '국고채 3년 3.877% | +2.3/-4.4bp',
                     '50bp(+3.0bp)','80bp(+11.7bp)',
                     '확산은 아직 확인되지 않음'):
            self.assertIn(text,m)
        self.assertNotIn('CP(A1',m)
        self.assertLess(len(m),c.MAX_MESSAGE_CHARS)
        self.assertEqual(m.count('<b>'),m.count('</b>'))
        self.assertNotIn('<br',m)
        self.assertIn('단계는 자체 감시 기준',m)
        # CP와 CD의 뜻은 누구나 한눈에 읽을 수 있도록 핵심 지표 바로 아래에 각각 괄호로 표시한다.
        cp_explain='CP(기업어음: 기업의 단기 자금조달)'
        cd_explain='CD(양도성예금증서: 은행의 단기 자금조달)'
        self.assertIn(cp_explain,m)
        self.assertIn(cd_explain,m)
        self.assertEqual(m.count(cp_explain),1)
        self.assertEqual(m.count(cd_explain),1)
        self.assertLess(m.index('① 핵심 신용스프레드'),m.index(cp_explain))
        self.assertLess(m.index(cp_explain),m.index(cd_explain))
        self.assertLess(m.index(cd_explain),m.index('CP–CD <b>47.0bp</b>'))
        self.assertLess(len(m),c.MAX_MESSAGE_CHARS)

    def test_direction_not_confused_with_absolute_rate(self):
        self.assertEqual(c.direction(1.99)[0],'보합')
        self.assertEqual(c.direction(-1.99)[0],'보합')
        self.assertEqual(c.direction(2)[0],'악화')
        self.assertEqual(c.direction(-2)[0],'개선')
        self.assertEqual(c.direction_overview(sample(20,60))['summary'],'단기 보합→ · 회사채 보합→')
        rows=sample(20,60)
        rows[-1]['cp_cd']=15
        rows[-1]['credit']=55
        self.assertEqual(c.direction_overview(rows)['summary'],'단기 개선↓ · 회사채 개선↓')

    def test_message_hysteresis_clearly_separates_observed_and_notified(self):
        rows=sample(80,95)
        # 실측은 관찰 단계로 낮아졌지만 3영업일 회복 확인에는 아직 이르다.
        for i,(cp,aa) in zip((2,1),((20,60),(35,65))):
            rows[-i].update(cp_cd=cp,credit=aa,rank=c.level(cp,aa),
                            rates={"cp":3+cp/100,"cd":3,"corp":3.5+aa/100,"gov":3.5})
        action=c.decide(rows,{"notified_rank":3})
        self.assertEqual(action["rank"],3)
        self.assertEqual(action["transition"],"유지")
        msg=c.render(rows,action,dt.datetime(2026,10,19,19,tzinfo=ZoneInfo("Asia/Seoul")))
        self.assertIn("실측 관찰 / 경보 악화(회복 연속 확인 중)",msg)
        self.assertIn("현재 2/3",msg)

    def test_number_display_no_negative_zero(self):
        self.assertEqual(c.signed(-0.001),'+0.0')
        self.assertEqual(c.signed(0),'+0.0')
        self.assertEqual(c.signed(-1.234),'-1.2')
        self.assertEqual(c.telegram_plaintext('<b>알림</b> <b>47bp</b>'),'알림 47bp')
        with self.assertRaises(ValueError):
            c.telegram_plaintext('<script>broken</script>')

    def test_sample_is_explicit_not_a_live_alert(self):
        rows=sample(47,68.3)
        action=c.decide(rows,{'notified_rank':1})
        msg=c.render(rows,action,dt.datetime(2026,10,19,20,tzinfo=ZoneInfo('Asia/Seoul')),sample=True)
        self.assertIn('[양식 검증 · 새 경보가 아닙니다]',msg)
        self.assertIn('단계',msg)
        self.assertIn('방향:',msg)
        self.assertLess(len(msg),c.MAX_MESSAGE_CHARS)

    def test_daily_reversal_not_mistaken_for_five_day_trend(self):
        rows=sample(36,60)
        rows[-2].update(cp_cd=50,rates={"cp":3.50,"cd":3,"corp":4.10,"gov":3.5})
        rows[-1].update(cp_cd=47,rates={"cp":3.47,"cd":3,"corp":4.10,"gov":3.5},rank=1)
        msg=c.render(rows,c.decide(rows,{}),
                     dt.datetime(2026,10,19,20,4,tzinfo=ZoneInfo("Asia/Seoul")))
        self.assertIn("5영업일 방향: 단기 악화↑ · 회사채 보합→",msg)
        self.assertIn("전일: CP–CD -3.0bp 축소 / AA-금리차 +0.0bp 불변",msg)
        self.assertLessEqual(len(msg.splitlines()),28)
        self.assertIn("5영업일 방향",msg.splitlines()[1])
        self.assertIn("전일:",msg.splitlines()[2])

    def test_mixed_official_publication_dates_are_never_silently_used(self):
        base={f'202610{d:02d}':3.0 for d in range(8,20) if dt.date(2026,10,d).weekday()<5}
        series={k:dict(base) for k in c.KINDS}
        series['cp']['20261020']=3.2
        with self.assertRaisesRegex(ValueError,"최신 공식 기준일 불일치"):
            c.aligned(series,dt.datetime(2026,10,20,20,tzinfo=ZoneInfo('Asia/Seoul')))

    def test_successful_source_health_snapshot_is_deterministic(self):
        rows=sample(52,68.7)
        now=dt.datetime(2026,10,27,7,37,tzinfo=ZoneInfo("Asia/Seoul"))
        act=c.decide(rows,{"notified_rank":2})
        codes={"cp":"010503000","cd":"010502000","corp":"010300000","gov":"010200000"}
        a=c.verified_health_snapshot(rows,codes,now,act)
        b=c.verified_health_snapshot(rows,codes,now+dt.timedelta(hours=1),act)
        self.assertEqual(a["fingerprint"],b["fingerprint"])
        self.assertEqual(a["official_date"],rows[-1]["date"])
        self.assertEqual(a["rate_values"]["cp_cd_bp"],52)
        self.assertEqual(a["rate_values"]["aa_spread_bp"],68.7)
        self.assertEqual(a["alert_rank"],2)
        self.assertNotEqual(a["verified_at_kst"],b["verified_at_kst"])

    def test_weekday_close_does_not_reuse_yesterday_as_today(self):
        end=dt.date(2026,10,23)
        days=[end-dt.timedelta(days=i) for i in range(15,-1,-1)
              if (end-dt.timedelta(days=i)).weekday()<5]
        series={kind:{day.strftime("%Y%m%d"):3.0 for day in days} for kind in c.KINDS}
        with self.assertRaisesRegex(ValueError,"공식 금리 기준일 지연"):
            c.aligned(series,dt.datetime(2026,10,26,19,0,tzinfo=ZoneInfo("Asia/Seoul")))
        good=c.aligned(series,dt.datetime(2026,10,26,7,37,tzinfo=ZoneInfo("Asia/Seoul")))
        self.assertEqual(good[-1]["date"],"20261023")

    def test_authorization_probe_does_not_send_a_message(self):
        calls=[]
        def fake(url,params=None):
            action=url.rsplit("/",1)[-1]
            calls.append(action)
            if action=="getMe":
                return {"ok":True,"result":{"username":c.BOT}}
            if action=="getChat":
                self.assertEqual(params,{"chat_id":"-1234567"})
                return {"ok":True,"result":{"id":-1234567}}
            raise AssertionError("Unauthorized Telegram API operation: "+action)
        with patch.dict(c.os.environ,{"TELEGRAM_BOT_TOKEN":"TESTONLY","TELEGRAM_CHAT_ID":"-1234567"}):
            with patch.object(c,"telegram",side_effect=fake):
                c.verify_telegram_route()
        self.assertEqual(calls,["getMe","getChat"])

    def test_auth_probe_rejects_wrong_bot_or_wrong_chat(self):
        with patch.dict(c.os.environ,{"TELEGRAM_BOT_TOKEN":"TESTONLY","TELEGRAM_CHAT_ID":"12345"}):
            with patch.object(c,"telegram",return_value={"ok":True,"result":{"username":"bad_bot"}}):
                with self.assertRaisesRegex(RuntimeError,"예상 텔레그램 봇"):
                    c.verify_telegram_route()
            seq=[{"ok":True,"result":{"username":c.BOT}},
                 {"ok":True,"result":{"id":67890}}]
            with patch.object(c,"telegram",side_effect=seq):
                with self.assertRaisesRegex(RuntimeError,"대화방 ID 불일치"):
                    c.verify_telegram_route()

    def test_individual_spread_worsening_alerts_without_aggregate_rank_change(self):
        # 2026-11-06: CP–CD는 주의 53bp 유지, AA-만 안정 68.9→관찰 70bp.
        rows=sample(53,68.9)
        latest=rows[-1]
        latest.update(credit=70.0,rank=c.level(53,70.0))
        action=c.decide(rows,{"notified_rank":2})
        self.assertEqual((action["rank"],action["transition"]),(2,"유지"))
        self.assertTrue(action["send"])
        self.assertIn("AA- 회사채–국고채 개별 구간 안정→관찰 상향(선행경보)",action["events"])
        message=c.render(rows,action,dt.datetime(2026,11,6,21,10,tzinfo=ZoneInfo("Asia/Seoul")))
        self.assertIn("AA- 회사채–국고채 개별 구간 안정→관찰 상향(선행경보)",message)
        self.assertLess(len(message),c.MAX_MESSAGE_CHARS)
        # 같은 위험 구간에서 재실행해도 선행경보를 반복 발송하지 않는다.
        rows[-2].update(credit=70.0,rank=2)
        again=c.decide(rows,{"notified_rank":2})
        self.assertFalse(again["send"])
        # AA-가 이미 악화된 동안 CP–CD만 다음 구간으로 가도 별도로 인지한다.
        rows=sample(49,95)
        rows[-1].update(cp_cd=50,rank=c.level(50,95))
        action=c.decide(rows,{"notified_rank":3})
        self.assertTrue(action["send"])
        self.assertIn("CP–CD 개별 구간 관찰→주의 상향(선행경보)",action["events"])

    def test_daily_report_once_per_new_official_day_without_alert(self):
        rows=sample(52,68.3)
        state={"notified_rank":2,"last_alert_signature":"confirmed-old-risk",
               "delivery_receipt":{"message_id":509},"last_daily_report_date":rows[-2]["date"]}
        action=c.decide(rows,state)
        self.assertFalse(action["send"])
        kind,due=c.delivery_plan(rows,state,action,dt.datetime(2026,11,16,20,tzinfo=ZoneInfo("Asia/Seoul")))
        self.assertEqual((kind,due),("daily",True))
        msg=c.render(rows,action,dt.datetime(2026,11,16,20,tzinfo=ZoneInfo("Asia/Seoul")),daily=True)
        self.assertIn("국내 신용금리 일일 보고 | 주의",msg)
        self.assertIn("CP–CD",msg)
        self.assertIn("AA- 회사채–국고채",msg)
        self.assertIn("CP 91일",msg)
        self.assertLess(len(msg),c.MAX_MESSAGE_CHARS)
        pending=c.pending_delivery_state(state,action,rows[-1],
            dt.datetime(2026,11,16,20,tzinfo=ZoneInfo("Asia/Seoul")),kind,due)
        self.assertEqual(pending["delivery_receipt"],state["delivery_receipt"])
        self.assertEqual(pending["last_alert_signature"],state["last_alert_signature"])
        self.assertEqual(pending["notified_rank"],2)
        self.assertEqual(pending["last_daily_report_date"],rows[-1]["date"])
        # 동일 기준일·보합 자료는 재발송하지 않는다.
        self.assertEqual(c.delivery_plan(rows,pending,action,dt.datetime(2026,11,16,20,tzinfo=ZoneInfo("Asia/Seoul"))),(None,False))
        # 이전보다 오래된 기준일도 다시 보내지 않는다.
        older=rows[:-1]
        self.assertEqual(c.delivery_plan(older,pending,c.decide(older,pending),dt.datetime(2026,11,16,20,tzinfo=ZoneInfo("Asia/Seoul"))),(None,False))

    def test_confirmed_daily_receipt_keeps_prior_alert_receipt(self):
        rows=sample(52,68.3)
        prior={"notified_rank":2,"delivery_receipt":{"message_id":509},
               "last_alert_signature":"original-alert-signature"}
        action=c.decide(rows,prior)
        kind,due=c.delivery_plan(rows,prior,action,dt.datetime(2026,11,16,20,tzinfo=ZoneInfo("Asia/Seoul")))
        self.assertEqual((kind,due),("daily",True))
        pending=c.pending_delivery_state(prior,action,rows[-1],
            dt.datetime(2026,11,16,20,tzinfo=ZoneInfo("Asia/Seoul")),kind,due)
        message="<b>국내 신용금리 일일 보고 | 종합 위험: 주의</b>"
        with tempfile.TemporaryDirectory() as directory:
            root=pathlib.Path(directory)
            alert=root/"daily.html"; statefile=root/"pending.json"; ack=root/"confirmed.json"
            chart=root/"daily_chart.png"
            alert.write_text(message,encoding="utf-8")
            chart.write_bytes(b"\x89PNG\r\n\x1a\n"+b"img"*90)
            statefile.write_text(__import__("json").dumps(pending),encoding="utf-8")
            def fake(url,params=None,photo=None):
                if url.endswith("/getMe"): return {"ok":True,"result":{"username":c.BOT}}
                if url.endswith("/sendPhoto"):
                    self.assertEqual(params["chat_id"],"-1234567")
                    self.assertEqual(params["parse_mode"],"HTML")
                    self.assertEqual(params["show_caption_above_media"],"true")
                    self.assertTrue(photo.startswith(b"\x89PNG\r\n\x1a\n"))
                    return {"ok":True,"result":{"message_id":510,
                        "caption":c.telegram_plaintext(message),"chat":{"id":-1234567},
                        "photo":[{"file_id":"TEST_PHOTO_ID"}]}}
                raise AssertionError("Unexpected Telegram call")
            with patch.dict(c.os.environ,{"TELEGRAM_BOT_TOKEN":"TESTONLY",
                        "TELEGRAM_CHAT_ID":"-1234567","FORMAT_SAMPLE_SEND":"false"}):
                with patch.object(c,"ALERT",alert),patch.object(c,"CHART",chart),patch.object(c,"PENDING",statefile),patch.object(c,"ACK",ack):
                    with patch.object(c,"telegram",side_effect=fake):
                        c.send(dt.datetime(2026,11,16,7,1,tzinfo=ZoneInfo("Asia/Seoul")),require_reservation=False)
            done=__import__("json").loads(statefile.read_text(encoding="utf-8"))
            self.assertNotIn("_pending_message_kind",done)
            self.assertNotIn("_pending_daily_due",done)
            self.assertEqual(done["delivery_receipt"]["message_id"],509)
            self.assertEqual(done["last_daily_report_receipt"]["message_id"],510)
            self.assertEqual(done["last_delivery_receipt"]["message_id"],510)
            self.assertEqual(done["last_alert_signature"],"original-alert-signature")

    def test_risk_after_daily_report_same_kst_day_is_not_resent(self):
        rows=sample(52,68.3)
        state={"notified_rank":2,"last_daily_report_date":rows[-1]["date"],
               "last_sent_kst_date":"2026-11-16"}
        rows[-1].update(cp_cd=70,rank=c.level(70,68.3))
        action=c.decide(rows,state)
        self.assertTrue(action["send"])
        same_day=dt.datetime(2026,11,16,21,tzinfo=ZoneInfo("Asia/Seoul"))
        self.assertEqual(c.delivery_plan(rows,state,action,same_day),(None,False))
        next_day=dt.datetime(2026,11,17,7,37,tzinfo=ZoneInfo("Asia/Seoul"))
        kind,due=c.delivery_plan(rows,state,action,next_day)
        self.assertEqual((kind,due),("alert",False))
        pending=c.pending_delivery_state(state,action,rows[-1],next_day,kind,due)
        self.assertEqual(pending["last_daily_report_date"],state["last_daily_report_date"])
        self.assertEqual(pending["last_alert_signature"],action["signature"])
        self.assertEqual(pending["notified_rank"],3)
        self.assertEqual(pending["last_sent_kst_date"],"2026-11-17")

    def test_risk_and_daily_merged_when_both_due(self):
        rows=sample(52,68.3)
        rows[-1].update(cp_cd=70,rank=3)
        action=c.decide(rows,{"notified_rank":2})
        kind,due=c.delivery_plan(rows,{"notified_rank":2},action,dt.datetime(2026,11,16,20,tzinfo=ZoneInfo("Asia/Seoul")))
        self.assertEqual((kind,due),("alert",True))
        pending=c.pending_delivery_state({"notified_rank":2},action,rows[-1],
            dt.datetime(2026,11,16,20,tzinfo=ZoneInfo("Asia/Seoul")),kind,due)
        self.assertEqual(pending["last_daily_report_date"],rows[-1]["date"])


    def test_one_message_per_kst_calendar_day_across_new_official_dates(self):
        rows=sample(52,68.3)
        now=dt.datetime(2026,11,16,19,10,tzinfo=ZoneInfo("Asia/Seoul"))
        decision=c.decide(rows,{"notified_rank":2})
        kind,due=c.delivery_plan(rows,{"notified_rank":2},decision,now)
        self.assertEqual((kind,due),("daily",True))
        pending=c.pending_delivery_state({"notified_rank":2},decision,rows[-1],now,kind,due)
        self.assertEqual(pending["last_sent_kst_date"],"2026-11-16")
        next_rows=list(rows)+[dict(rows[-1],date="20261116")]
        next_decision=c.decide(next_rows,pending)
        later=dt.datetime(2026,11,16,22,37,tzinfo=ZoneInfo("Asia/Seoul"))
        self.assertEqual(c.delivery_plan(next_rows,pending,next_decision,later),(None,False))
        tomorrow=dt.datetime(2026,11,17,8,37,tzinfo=ZoneInfo("Asia/Seoul"))
        self.assertEqual(c.delivery_plan(next_rows,pending,next_decision,tomorrow),("daily",True))

    def test_existing_telegram_receipt_prevents_duplicate_on_migration_day(self):
        rows=sample(52,68.3)
        state={"notified_rank":2,"delivery_receipt":{
            "status":"confirmed","delivered_at_kst":"2026-11-16T07:37:01+09:00",
            "message_id":509}}
        now=dt.datetime(2026,11,16,20,37,tzinfo=ZoneInfo("Asia/Seoul"))
        action=c.decide(rows,state)
        self.assertEqual(c.last_delivery_kst_date(state),"2026-11-16")
        self.assertEqual(c.delivery_plan(rows,state,action,now),(None,False))

    def test_midnight_rollover_blocks_old_pending_send(self):
        rows=sample(52,68.3)
        now=dt.datetime(2026,11,16,23,58,tzinfo=ZoneInfo("Asia/Seoul"))
        action=c.decide(rows,{"notified_rank":2})
        kind,due=c.delivery_plan(rows,{"notified_rank":2},action,now)
        pending=c.pending_delivery_state({"notified_rank":2},action,rows[-1],now,kind,due)
        message="<b>일일 보고</b>"
        with tempfile.TemporaryDirectory() as directory:
            root=pathlib.Path(directory)
            alert=root/"daily.html"; statefile=root/"pending.json"; ack=root/"confirmed.json"
            alert.write_text(message,encoding="utf-8")
            statefile.write_text(__import__("json").dumps(pending),encoding="utf-8")
            with patch.dict(c.os.environ,{"TELEGRAM_BOT_TOKEN":"TESTONLY",
                "TELEGRAM_CHAT_ID":"-1234567","FORMAT_SAMPLE_SEND":"false"}):
                with patch.object(c,"ALERT",alert),patch.object(c,"PENDING",statefile),patch.object(c,"ACK",ack):
                    with patch.object(c,"telegram",side_effect=AssertionError("Telegram not allowed")):
                        with self.assertRaisesRegex(RuntimeError,"자정 경과"):
                            c.send(dt.datetime(2026,11,17,0,1,tzinfo=ZoneInfo("Asia/Seoul")))
            self.assertFalse(ack.exists())

    def test_exact_nov16_risk_vs_direction_caption(self):
        rows=year_sample()
        rows[-6].update(cp_cd=51.0,credit=69.3)
        rows[-2].update(cp_cd=51.0,credit=67.5)
        rows[-1].update(date="20261116",cp_cd=50.0,credit=67.3,rank=2,
                        rates={"cp":3.880,"cd":3.380,"corp":4.416,"gov":3.743})
        act=c.decide(rows,{"notified_rank":2})
        now=dt.datetime(2026,11,17,4,35,tzinfo=ZoneInfo("Asia/Seoul"))
        caption=c.photo_caption(rows,act,now,daily=True)
        self.assertIn("종합 위험: 주의",caption)
        self.assertIn("최근 방향: 부분 개선 (단기 보합 / 회사채 개선)",caption)
        self.assertIn("CP–CD 50.0bp [주의]",caption)
        self.assertIn("AA- 회사채 차이 67.3bp [안정]",caption)
        self.assertIn("공식 기준일 2026-11-16",caption)
        self.assertLessEqual(len(c.telegram_plaintext(caption)),1024)
        with tempfile.TemporaryDirectory() as d:
            target=pathlib.Path(d)/"chart.png"
            c.render_chart(rows,act,now,target)
            self.assertGreater(target.stat().st_size,100)
            self.assertLessEqual(target.stat().st_size,9_000_000)
            from PIL import Image
            with Image.open(target) as img:
                self.assertEqual(img.format,"PNG")
                self.assertEqual(img.size,(1440,1580))
                img.verify()

    def test_photo_delivery_rejects_missing_photo_in_telegram_reply(self):
        rows=sample(52,68.3)
        now=dt.datetime(2026,11,16,7,1,tzinfo=ZoneInfo("Asia/Seoul"))
        act=c.decide(rows,{"notified_rank":2})
        pending=c.pending_delivery_state({"notified_rank":2},act,rows[-1],now,"daily",True)
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d)
            alert=root/"caption.html"; chart=root/"chart.png"; ack=root/"ack.json"; statefile=root/"state.json"
            alert.write_text("<b>일일 보고</b>",encoding="utf-8")
            chart.write_bytes(b"\x89PNG\r\n\x1a\n"+b"img"*90)
            statefile.write_text(__import__("json").dumps(pending),encoding="utf-8")
            def bad(url,params=None,photo=None):
                if url.endswith("/getMe"): return {"ok":True,"result":{"username":c.BOT}}
                if url.endswith("/sendPhoto"):
                    return {"ok":True,"result":{"message_id":511,
                        "caption":"일일 보고","chat":{"id":-1234567},"photo":[]}}
                raise AssertionError("Unexpected network request")
            with patch.dict(c.os.environ,{"TELEGRAM_BOT_TOKEN":"TESTONLY",
                                   "TELEGRAM_CHAT_ID":"-1234567","FORMAT_SAMPLE_SEND":"false"}):
                with patch.object(c,"ALERT",alert),patch.object(c,"CHART",chart),patch.object(c,"ACK",ack),patch.object(c,"PENDING",statefile):
                    with patch.object(c,"telegram",side_effect=bad):
                        with self.assertRaisesRegex(RuntimeError,"사진 실제 첨부 확인 실패"):
                            c.send(now,require_reservation=False)
            self.assertFalse(ack.exists())
            self.assertNotIn("last_delivery_receipt",__import__("json").loads(statefile.read_text()))

    def test_multipart_upload_is_one_photo_request(self):
        # 실제 네트워크를 사용하지 않고 multipart 요청 본문·PNG 첨부를 검사한다.
        from unittest.mock import MagicMock
        class FakeHTTP:
            def __enter__(self): return self
            def __exit__(self,*args): return False
            def read(self): return b'{"ok":true,"result":{"message_id":1}}'
        def check_request(req,timeout):
            self.assertEqual(req.get_method(),"POST")
            self.assertIn("multipart/form-data",req.headers["Content-type"])
            payload=req.data
            self.assertIn(b'name="photo"; filename="credit_spread.png"',payload)
            self.assertIn(b'Content-Type: image/png',payload)
            self.assertIn(b"\\x89PNG",payload.replace(b"\x89PNG",b"\\x89PNG"))
            self.assertIn(b'name="caption"',payload)
            return FakeHTTP()
        with patch.object(c.urllib.request,"urlopen",side_effect=check_request):
            response=c.telegram("https://api.telegram.org/botTEST/sendPhoto",
                    {"chat_id":"-1234567","caption":"주의","parse_mode":"HTML"},
                    photo=b"\x89PNG\r\n\x1a\n"+b"123")
        self.assertTrue(response["ok"])


    def test_ytd_chart_all_2026_trading_days_month_labels(self):
        rows=year_sample(dt.date(2026,11,17))
        history=c.ytd_history(rows)
        self.assertEqual(history[0]["date"],"20260102")
        self.assertEqual(history[-1]["date"],"20261117")
        self.assertGreater(len(history),210)
        labels=[d.strftime("%Y-%m-%d") for d in c.ytd_month_ticks(history)]
        self.assertEqual(labels[0],"2026-01-01")
        self.assertEqual(labels[-1],"2026-11-01")
        self.assertEqual(len(labels),11)
        # 직전 연도의 비교 기초값은 연도별 차트에서만 제외한다.
        baseline={"date":"20251230","cp_cd":52.0,"credit":69.5}
        self.assertEqual(c.ytd_history([baseline]+rows),rows)

    def test_ytd_missing_january_is_a_failure_not_short_chart(self):
        rows=sample(52,68.3,n=18)
        rows[-1].update(date="20261117")
        with self.assertRaisesRegex(ValueError,"1월 금리 자료 누락"):
            c.ytd_history(rows)

    def test_fetch_rates_requests_complete_ytd_with_prior_december(self):
        series=[
            ("010503000","CP(91일)"),
            ("010502000","CD(91일)"),
            ("010300000","회사채(3년, AA-)"),
            ("010200000","국고채(3년)"),
        ]
        calls=[]
        def fake(key,start,end,code=""):
            calls.append((start,end,code))
            if not code:
                return [{"ITEM_CODE1":k,"ITEM_NAME1":name} for k,name in series]
            name=next(n for k,n in series if k==code)
            return [{"ITEM_CODE1":code,"ITEM_NAME1":name,"TIME":"20261117",
                     "UNIT_NAME":"연%","DATA_VALUE":"3.880"}]
        with patch.object(c,"ecos",side_effect=fake):
            now=dt.datetime(2026,11,18,8,tzinfo=ZoneInfo("Asia/Seoul"))
            values,codes=c.fetch_rates("test-key",now)
        self.assertEqual(len(codes),4)
        self.assertTrue(all(values[x] for x in c.KINDS))
        self.assertEqual(len(calls),5)
        self.assertEqual(calls[0][0],dt.date(2026,11,9))
        self.assertEqual({q[0] for q in calls[1:]},{dt.date(2025,12,11)})
        self.assertEqual({q[1] for q in calls[1:]},{dt.date(2026,11,18)})
        calls.clear()
        with patch.object(c,"ecos",side_effect=fake):
            now=dt.datetime(2027,1,7,8,tzinfo=ZoneInfo("Asia/Seoul"))
            c.fetch_rates("test-key",now)
        # 연도 첫 주에는 직전 연도 연간 데이터도 유지하여 잘못된 짧은 차트를 방지.
        self.assertEqual({q[0] for q in calls[1:]},{dt.date(2025,12,11)})

    def test_morning_schedule_monday_friday_and_utc_conversion(self):
        zone=ZoneInfo("Asia/Seoul")
        for day in (30,):
            self.assertFalse(c.morning_delivery_window(dt.datetime(2026,11,day,6,59,tzinfo=zone)))
            self.assertTrue(c.morning_delivery_window(dt.datetime(2026,11,day,7,0,tzinfo=zone)))
            self.assertTrue(c.morning_delivery_window(dt.datetime(2026,11,day,11,59,tzinfo=zone)))
            self.assertFalse(c.morning_delivery_window(dt.datetime(2026,11,day,12,0,tzinfo=zone)))
            self.assertFalse(c.morning_delivery_window(dt.datetime(2026,11,day,18,10,tzinfo=zone)))
        self.assertTrue(c.morning_delivery_window(dt.datetime(2026,11,29,22,0,tzinfo=dt.timezone.utc)))
        self.assertTrue(c.morning_delivery_window(dt.datetime(2026,11,27,7,0,tzinfo=zone)))
        self.assertFalse(c.morning_delivery_window(dt.datetime(2026,11,28,7,0,tzinfo=zone)))
        self.assertFalse(c.morning_delivery_window(dt.datetime(2026,11,29,7,0,tzinfo=zone)))

    def test_monday_morning_uses_friday_close_and_retry_is_deduped(self):
        rows=year_sample(dt.date(2026,11,27))
        z=ZoneInfo("Asia/Seoul")
        state={"notified_rank":2,"last_daily_report_date":"20261126",
               "last_sent_kst_date":"2026-11-27"}
        action=c.decide(rows,state)
        now=dt.datetime(2026,11,30,7,tzinfo=z)
        self.assertEqual(rows[-1]["date"],"20261127")
        self.assertEqual(c.morning_delivery_plan(rows,state,action,now),("daily",True))
        pending=c.pending_delivery_state(state,action,rows[-1],now,"daily",True)
        self.assertEqual(c.morning_delivery_plan(rows,pending,action,
                         dt.datetime(2026,11,30,8,17,tzinfo=z)),(None,False))
        self.assertEqual(c.morning_delivery_plan(rows,state,action,
                         dt.datetime(2026,11,28,7,tzinfo=z)),(None,False))
        self.assertEqual(c.morning_delivery_plan(rows,state,action,
                         dt.datetime(2026,11,30,18,10,tzinfo=z)),(None,False))
        # 기존 토요일 발송이 확인된 전환일에는 동일 공식 자료 재발송 없음.
        old=dict(state,last_daily_report_date="20261127",last_sent_kst_date="2026-11-28")
        self.assertEqual(c.morning_delivery_plan(rows,old,action,now),(None,False))
        # 오전에 오늘 마감 수치를 잘못 받아도 전송하지 않는다.
        self.assertEqual(c.morning_delivery_plan(rows+[dict(rows[-1],date="20261130")],
                         state,action,now),(None,False))

    def test_ecos_transient_network_retry_then_success(self):
        from unittest.mock import MagicMock
        payload=b'{"StatisticSearch":{"list_total_count":1,"row":[{"DATA_VALUE":"3.91"}]}}'
        response=MagicMock()
        response.__enter__.return_value.read.return_value=payload
        secret="TEST_PRIVATE_KEY"
        transient=c.urllib.error.URLError("temporary connection failure")
        with patch.object(c.urllib.request,"urlopen",side_effect=[transient,response]) as call:
            with patch.object(c.time,"sleep") as pause:
                rows=c.ecos(secret,dt.date(2026,11,26),dt.date(2026,11,27),"010503000")
        self.assertEqual(rows,[{"DATA_VALUE":"3.91"}])
        self.assertEqual(call.call_count,2)
        pause.assert_called_once_with(2)

    def test_ecos_auth_error_not_retried_and_secret_redacted(self):
        secret="TEST_PRIVATE_KEY"
        error=c.urllib.error.HTTPError("https://ecos.bok.or.kr/"+secret,403,"Forbidden",None,None)
        with patch.object(c.urllib.request,"urlopen",side_effect=error) as call:
            with patch.object(c.time,"sleep") as pause:
                with self.assertRaisesRegex(RuntimeError,"ECOS HTTP 403") as failure:
                    c.ecos(secret,dt.date(2026,11,26),dt.date(2026,11,27),"010503000")
        self.assertNotIn(secret,str(failure.exception))
        self.assertEqual(call.call_count,1)
        pause.assert_not_called()

    def test_ecos_truncated_result_is_rejected(self):
        from unittest.mock import MagicMock
        response=MagicMock()
        response.__enter__.return_value.read.return_value=b'{"StatisticSearch":{"list_total_count":2,"row":[{}]}}'
        with patch.object(c.urllib.request,"urlopen",return_value=response):
            with self.assertRaisesRegex(RuntimeError,"페이지 잘림"):
                c.ecos("test-key",dt.date(2026,11,26),dt.date(2026,11,27),"010503000")

    def test_recent_missing_series_day_does_not_silently_shift_comparison(self):
        rows=year_sample(dt.date(2026,11,27))
        series={kind:{row["date"]:row["rates"][kind] for row in rows} for kind in c.KINDS}
        missing=rows[-3]["date"]
        del series["cd"][missing]
        now=dt.datetime(2026,11,30,7,tzinfo=ZoneInfo("Asia/Seoul"))
        with self.assertRaisesRegex(ValueError,"최근 공식 공표일 금리 4종 누락"):
            c.aligned(series,now)

    def test_fetch_rates_rejects_unapproved_official_item_mapping(self):
        wrong=dict(c.EXPECTED_ITEM_CODES,corp="010310000")
        with patch.object(c,"ecos",return_value=[]):
            with patch.object(c,"codes_for",return_value=wrong):
                with self.assertRaisesRegex(ValueError,"기존 공식 금리 항목코드 불일치"):
                    c.fetch_rates("test-key",dt.datetime(2026,11,30,7,tzinfo=ZoneInfo("Asia/Seoul")))

    def test_fetch_rates_rejects_out_of_range_date_and_wrong_table(self):
        now=dt.datetime(2026,11,30,7,tzinfo=ZoneInfo("Asia/Seoul"))
        rows=[{"ITEM_CODE1":"010503000","ITEM_NAME1":"CP(91일)","TIME":"20261201",
               "UNIT_NAME":"연%","DATA_VALUE":"3.91"}]
        with patch.object(c,"codes_for",return_value=c.EXPECTED_ITEM_CODES):
            with patch.object(c,"ecos",return_value=rows):
                with self.assertRaisesRegex(ValueError,"요청 기간 밖의 날짜"):
                    c.fetch_rates("test-key",now)
            rows[0].update(TIME="20261127",STAT_CODE="000Y000")
            with patch.object(c,"ecos",return_value=rows):
                with self.assertRaisesRegex(ValueError,"원천 통계표 코드 불일치"):
                    c.fetch_rates("test-key",now)

    def test_late_recovery_only_for_unsent_prior_official_report(self):
        rows=year_sample(dt.date(2026,11,27))
        zone=ZoneInfo("Asia/Seoul")
        state={"notified_rank":2,"last_daily_report_date":"20261126",
               "last_sent_kst_date":"2026-11-27"}
        action=c.decide(rows,state)
        now=dt.datetime(2026,11,30,12,28,tzinfo=zone)
        self.assertFalse(c.morning_delivery_window(now))
        self.assertTrue(c.report_delivery_window(now))
        self.assertEqual(c.morning_delivery_plan(rows,state,action,now),("daily",True))
        self.assertIn("오전 미발송 복구 보고",c.photo_caption(rows,action,now,daily=True))
        pending=c.pending_delivery_state(state,action,rows[-1],now,"daily",True)
        self.assertEqual(c.morning_delivery_plan(rows,pending,action,
                         dt.datetime(2026,11,30,16,23,tzinfo=zone)),(None,False))
        self.assertEqual(c.morning_delivery_plan(rows,state,action,
                         dt.datetime(2026,11,30,18,0,tzinfo=zone)),(None,False))
        self.assertEqual(c.morning_delivery_plan(rows+[dict(rows[-1],date="20261130")],
                         state,action,now),(None,False))
        self.assertFalse(c.report_delivery_window(dt.datetime(2026,11,28,13,0,tzinfo=zone)))

    def test_fallback_is_trusted_schedule_and_read_only_gate_before_monitor(self):
        path=pathlib.Path(__file__).parents[1]/".github/workflows/korea-credit-spread-telegram-watch.yml"
        workflow=path.read_text(encoding="utf-8")
        self.assertIn('workflows: ["BOK MPC Telegram Watch", "Korea Market Stress and Global Wave Telegram Watch"]',workflow)
        self.assertIn("github.event.workflow_run.event == 'schedule'",workflow)
        self.assertIn("github.event.workflow_run.conclusion == 'success'",workflow)
        self.assertIn("github.event.workflow_run.head_repository.full_name == github.repository",workflow)
        self.assertIn('cron: "23 3,5,7 * * 1-5"',workflow)
        self.assertIn("last_sent_kst_date",workflow)
        self.assertIn("needs: [admission, offline-tests]",workflow)
        self.assertIn("needs.admission.outputs.mode == 'live'",workflow)
        self.assertIn("dt.date(2026,12,1)",workflow)

    def _guarded_delivery_case(self,outcome):
        import json
        from contextlib import ExitStack
        z=ZoneInfo("Asia/Seoul")
        now=dt.datetime(2026,11,30,7,10,tzinfo=z)
        rows=year_sample(dt.date(2026,11,27))
        state={"notified_rank":2,"last_daily_report_date":"20261126",
               "last_sent_kst_date":"2026-11-27",
               "last_delivery_receipt":{"status":"confirmed","message_id":509,
                   "delivered_at_kst":"2026-11-27T07:03:00+09:00"}}
        action=c.decide(rows,state)
        kind,due=c.morning_delivery_plan(rows,state,action,now)
        self.assertEqual((kind,due),("daily",True))
        pending=c.pending_delivery_state(state,action,rows[-1],now,kind,due)
        policy={"id":"synthetic-policy-id","date":"2026-11-27","title":"채권시장 안정조치",
                "url":"https://www.fsc.go.kr/no010101/123","verification":"test fixture"}
        pending=c.attach_policy_pending(pending,[policy],now)
        self.assertNotIn("policy_reported",state)
        message="<b>국내 신용금리 일일 보고</b>"
        with tempfile.TemporaryDirectory() as directory:
            root=pathlib.Path(directory)
            with ExitStack() as stack:
                for name in ("STATE","ALERT","CHART","PENDING","ACK","RESOLUTION"):
                    stack.enter_context(patch.object(c,name,root/(name.lower()+".dat")))
                stack.enter_context(patch.dict(c.os.environ,{"TELEGRAM_BOT_TOKEN":"TESTONLY",
                    "TELEGRAM_CHAT_ID":"-1234567","FORMAT_SAMPLE_SEND":"false",
                    "GITHUB_RUN_ID":"123","GITHUB_RUN_ATTEMPT":"1"}))
                c.STATE.write_text(json.dumps(state),encoding="utf-8")
                c.PENDING.write_text(json.dumps(pending),encoding="utf-8")
                c.ALERT.write_text(message,encoding="utf-8")
                c.CHART.write_bytes(b"\x89PNG\r\n\x1a\n"+b"img"*90)
                with patch.object(c,"telegram",side_effect=AssertionError("premature Telegram call")):
                    with self.assertRaisesRegex(RuntimeError,"전송 예약 없음"):
                        c.send(now)
                c.reserve_delivery(now)
                reserved=json.loads(c.STATE.read_text())
                entry=reserved["delivery_attempts"]["2026-11-30"]
                self.assertEqual(entry["status"],"unconfirmed")
                self.assertEqual(entry["policy_ids"],["synthetic-policy-id"])
                self.assertNotIn("policy_reported",reserved)
                self.assertEqual(reserved["last_delivery_receipt"],state["last_delivery_receipt"])
                c.reserve_delivery(now)
                with patch.dict(c.os.environ,{"GITHUB_RUN_ATTEMPT":"2"}):
                    with self.assertRaisesRegex(RuntimeError,"자동 재전송 금지"):
                        c.reserve_delivery(now)
                self.assertEqual(c.morning_delivery_plan(rows,reserved,action,now),(None,False))
                photo_calls=[]
                def fake(url,params=None,photo=None):
                    if url.endswith("/getMe"): return {"ok":True,"result":{"username":c.BOT}}
                    if url.endswith("/sendPhoto"):
                        photo_calls.append(1)
                        if outcome=="unknown": raise TimeoutError("unknown delivery")
                        if outcome=="rejected": return {"ok":False,"error_code":429}
                        return {"ok":True,"result":{"message_id":510,"caption":c.telegram_plaintext(message),
                                   "chat":{"id":-1234567},"photo":[{"file_id":"photo"}]}}
                    raise AssertionError("unexpected Telegram call")
                with patch.object(c,"telegram",side_effect=fake):
                    if outcome=="confirmed": c.send(now)
                    elif outcome=="rejected":
                        with self.assertRaises(c.TelegramRejected): c.send(now)
                    else:
                        with self.assertRaisesRegex(RuntimeError,"결과 미확인"): c.send(now)
                self.assertEqual(len(photo_calls),1)
                if outcome=="unknown":
                    self.assertFalse(c.ACK.exists())
                    self.assertFalse(c.RESOLUTION.exists())
                    current=json.loads(c.STATE.read_text())
                    self.assertEqual(current["delivery_attempts"]["2026-11-30"]["status"],"unconfirmed")
                    self.assertNotIn("policy_reported",current)
                    tomorrow=dt.datetime(2026,12,1,7,0,tzinfo=z)
                    self.assertEqual(c.morning_delivery_plan(rows,current,action,tomorrow),(None,False))
                    newer=year_sample(dt.date(2026,11,30))
                    self.assertEqual(c.morning_delivery_plan(newer,current,c.decide(newer,current),tomorrow),("daily",True))
                else:
                    self.assertTrue(c.RESOLUTION.exists())
                    with patch.object(c,"telegram",side_effect=AssertionError("state only")):
                        c.apply_delivery_resolution(c.RESOLUTION)
                        c.apply_delivery_resolution(c.RESOLUTION)
                    current=json.loads(c.STATE.read_text())
                    self.assertEqual(current["delivery_attempts"]["2026-11-30"]["status"],outcome)
                    if outcome=="confirmed":
                        self.assertTrue(c.ACK.exists())
                        self.assertEqual(current["last_sent_kst_date"],"2026-11-30")
                        self.assertEqual(current["last_delivery_receipt"]["message_id"],510)
                        self.assertTrue(current["last_delivery_receipt"]["chat_match_verified"])
                        self.assertIn("synthetic-policy-id",current["policy_reported"])
                        self.assertNotIn("_pending_policy_ids",current)
                        self.assertEqual(c.morning_delivery_plan(rows,current,action,now),(None,False))
                    else:
                        self.assertFalse(c.ACK.exists())
                        self.assertNotIn("policy_reported",current)
                        self.assertEqual(current["last_delivery_receipt"],state["last_delivery_receipt"])
                        self.assertEqual(c.morning_delivery_plan(rows,current,action,now),("daily",True))

    def test_reserved_delivery_confirmed_then_idempotent_state_save(self):
        self._guarded_delivery_case("confirmed")

    def test_ambiguous_delivery_is_durable_and_not_automatically_retried(self):
        self._guarded_delivery_case("unknown")

    def test_explicit_telegram_rejection_preserves_success_and_allows_retry(self):
        self._guarded_delivery_case("rejected")

    def test_recovery_uses_previous_official_day_even_when_current_day_has_new_quotes(self):
        rows=year_sample(dt.date(2026,11,30))
        values={k:{r["date"]:r["rates"][k] for r in rows} for k in c.KINDS}
        del values["cd"]["20261130"]
        now=dt.datetime(2026,11,30,16,23,tzinfo=ZoneInfo("Asia/Seoul"))
        filtered=c.prior_report_rates(values,now)
        aligned=c.aligned(filtered,now)
        self.assertEqual(aligned[-1]["date"],"20261127")
        self.assertTrue(all("20261130" not in x for x in filtered.values()))

    def test_live_workflow_reserves_before_send_and_persists_result_after_failure(self):
        path=pathlib.Path(__file__).parents[1]/".github/workflows/korea-credit-spread-telegram-watch.yml"
        workflow=path.read_text(encoding="utf-8")
        self.assertLess(workflow.index("Reserve uncertain delivery before Telegram request"),
                        workflow.index("Send one verified Korean risk-chart photo"))
        self.assertIn("steps.reserve_delivery.conclusion == 'success'",workflow)
        self.assertIn("--apply-resolution",workflow)
        self.assertIn("korea_credit_spread_watch_delivery_resolution.json",workflow)
        self.assertIn("!cancelled()",workflow)

    def test_policy_index_filters_relevant_official_links_and_dates(self):
        p=c.CreditPolicyHTML()
        p.feed('''<ul><li><a href="/briefing/pressReleaseView.do?newsId=156791893">｢채권·자금시장 안정프로그램｣ 관련 관계기관 회의 개최 금융위원회는 회의를 개최하였다. 2026-12-02 금융위원회</a></li>
        <li><a href="/briefing/pressReleaseView.do?newsId=9876">청년미래적금 가입 안내 2026-12-03 금융위원회</a></li>
        <li><a href="https://bad.example/briefing/pressReleaseView.do?newsId=555">회사채 매입 확대 2026-12-03</a></li></ul>''')
        entries=c.policy_index(p,c.POLICY_PORTAL)
        self.assertEqual(len(entries),2)
        chosen=[e for e in entries if e["candidate"]]
        self.assertEqual(len(chosen),1)
        self.assertEqual(chosen[0]["hint"],"2026-12-02")
        self.assertEqual(chosen[0]["url"],c.POLICY_BACKFILL["url"])
        self.assertEqual(c.policy_key(chosen[0]["hint"],chosen[0]["title"]),
                         c.policy_key(c.POLICY_BACKFILL["date"],c.POLICY_BACKFILL["title"]))

    def test_policy_extracts_actual_amounts_and_preserves_decision_vs_preparation(self):
        p=c.CreditPolicyHTML()
        p.feed('''<h3>채권·자금시장 안정프로그램 관련 관계기관 회의 개최</h3>
        <div>2026.12.02 금융위원회</div>
        <p>금융위원회는 정책 유관기관과 함께 올해(1~11월) 약 20.0조원 규모의 회사채·CP·전자단기사채 등을 매입하였다.</p>
        <p>특히 3월 이후 채권시장의 변동성이 확대됨에 따라 회사채 등을 총 17.9조원 매입하였다.</p>
        <p>시장안정프로그램을 2027년에도 연장하여 운영하기로 결정하였다.</p>
        <p>채권·자금시장 안정프로그램(총 37.6조원) + 부동산PF 관련 지원(67.1조원)</p>
        <p>시장 상황에 따라 필요한 경우 시장안정프로그램의 규모와 매입 대상을 적기에 확대할 수 있도록 사전에 준비할 것을 당부하였다.</p>
        <p>국고채와 회사채 시장의 변동성이 확대되면 차환 부담이 커질 수 있으므로 유동성 위험 점검에 유의할 필요가 있다.</p>''')
        now=dt.datetime(2026,12,3,7,tzinfo=ZoneInfo("Asia/Seoul"))
        entry={"title":c.POLICY_BACKFILL["title"],"url":c.POLICY_BACKFILL["url"],"hint":"2026-12-02"}
        event=c.policy_detail(entry,now,p)
        facts=" ".join(event["facts"])
        for amount in ("20.0조원","17.9조원","37.6조원","67.1조원"):
            self.assertIn(amount,facts)
        self.assertIn("결정하였다",facts)
        self.assertIn("당부하였다",facts)
        self.assertEqual(event["verification"],"공식 보도자료 본문 직접 조회")
        with self.assertRaisesRegex(ValueError,"공표일 불일치"):
            c.policy_detail(dict(entry,hint="2026-12-03"),now,p)

    def test_policy_failure_does_not_claim_no_news_and_recovers_known_event(self):
        now=dt.datetime(2026,12,3,7,tzinfo=ZoneInfo("Asia/Seoul"))
        ident=c.policy_key(c.POLICY_BACKFILL["date"],c.POLICY_BACKFILL["title"])
        with patch.object(c,"policy_scan_index",return_value=([],["listing_failed"])),patch.object(c,"policy_detail",side_effect=TimeoutError):
            events,status,count=c.policy_events(now,{})
            self.assertEqual((status,count),("partial_or_failed",1))
            self.assertEqual(events[0]["id"],ident)
            self.assertIn("복구 스냅샷",events[0]["verification"])
            events,status,count=c.policy_events(now,{"policy_reported":{ident:{"date":"2026-12-02"}}})
            self.assertEqual((events,status,count),([],"partial_or_failed",0))
            events,status,count=c.policy_events(now,{"delivery_attempts":{
               "2026-12-03":{"status":"unconfirmed","policy_ids":[ident]}}})
            self.assertEqual((events,count),([],0))

    def test_policy_new_event_dedupes_official_mirror_and_preserves_separate_new_event(self):
        now=dt.datetime(2026,12,4,7,tzinfo=ZoneInfo("Asia/Seoul"))
        title="부동산 PF 상황 점검회의 개최"
        ident=c.policy_key("2026-12-03",title)
        back_id=c.policy_key(c.POLICY_BACKFILL["date"],c.POLICY_BACKFILL["title"])
        a={"url":"https://www.fsc.go.kr/no010101/100","title":title,"hint":"2026-12-03","candidate":True}
        b=dict(a,url="https://www.korea.kr/briefing/pressReleaseView.do?newsId=100")
        def scan(kind,now):return ([a] if kind=="fsc" else [b],[])
        def detail(e,now):return {"id":ident,"date":"2026-12-03","title":title,"url":e["url"],
                                  "facts":["부동산 PF 지원 한도를 확대하기로 결정하였다."],
                                  "verification":"공식 보도자료 본문 직접 조회","context":"별도 판단"}
        state={"policy_reported":{back_id:{}}}
        with patch.object(c,"policy_scan_index",side_effect=scan),patch.object(c,"policy_detail",side_effect=detail):
            events,status,count=c.policy_events(now,state)
            self.assertEqual((status,count),("new_policy",1))
            self.assertEqual(events[0]["id"],ident)
            state["policy_reported"][ident]={}
            self.assertEqual(c.policy_events(now,state),([],"no_new_matching_policy",0))

    def test_policy_append_chart_keeps_original_and_caption_budget(self):
        from PIL import Image
        now=dt.datetime(2026,12,4,7,tzinfo=ZoneInfo("Asia/Seoul"))
        rows=year_sample(dt.date(2026,12,3))
        act=c.decide(rows,{"notified_rank":2})
        event=dict(c.POLICY_BACKFILL,id=c.policy_key(c.POLICY_BACKFILL["date"],c.POLICY_BACKFILL["title"]))
        with tempfile.TemporaryDirectory() as directory:
            path=pathlib.Path(directory)/"chart.png"
            c.render_chart(rows,act,now,path)
            with Image.open(path) as im:orig=im.copy()
            c.append_policy_chart(path,[event],"new_policy",1)
            with Image.open(path) as im:
                self.assertEqual(im.width,orig.width)
                self.assertGreater(im.height,orig.height)
                self.assertEqual(im.crop((0,0,orig.width,orig.height)).tobytes(),orig.tobytes())
                self.assertLess(im.width+im.height,10000)
            cap=c.photo_caption(rows,act,now,daily=True)
            amended=c.add_policy_caption(cap,[event],"new_policy",1)
            self.assertTrue(amended.startswith(cap))
            self.assertIn("신규 신용시장 정책",amended)
            self.assertLessEqual(len(c.telegram_plaintext(amended)),1024)

    def test_utc_cron_mapping_and_health_persistence_declared(self):
        path=pathlib.Path(__file__).parents[1]/".github/workflows/korea-credit-spread-telegram-watch.yml"
        workflow=path.read_text(encoding="utf-8")
        self.assertIn('cron: "0 22 * * 0-4"',workflow)
        self.assertIn('cron: "17,37 22 * * 0-4"',workflow)
        self.assertIn('cron: "17 23 * * 0-4"',workflow)
        self.assertIn('cron: "17 1-2 * * 1-5"',workflow)
        self.assertNotIn('cron: "10 9-12 * * 1-5"',workflow)
        self.assertNotIn('cron: "37 13 * * 1-5"',workflow)
        self.assertNotIn('cron: "37 22 * * 1-5"',workflow)
        self.assertNotIn('timezone: "Asia/Seoul"',workflow)
        self.assertIn("credit_spread_watch_health_pending.json",workflow)
        self.assertIn("--probe",workflow)
        self.assertIn("DRY_RUN != 'true'",workflow)

    def test_spread_band_at_all_10_boundaries(self):
        cases=[
            ("cp_cd",29.999,"안정","30 미만"),
            ("cp_cd",30.0,"관찰","30 이상·50 미만"),
            ("cp_cd",49.999,"관찰","30 이상·50 미만"),
            ("cp_cd",50.0,"주의","50 이상·70 미만"),
            ("cp_cd",69.999,"주의","50 이상·70 미만"),
            ("cp_cd",70.0,"악화","70 이상·100 미만"),
            ("cp_cd",99.999,"악화","70 이상·100 미만"),
            ("cp_cd",100.0,"심각","100 이상"),
            ("credit",69.999,"안정","70 미만"),
            ("credit",70.0,"관찰","70 이상·80 미만"),
            ("credit",79.999,"관찰","70 이상·80 미만"),
            ("credit",80.0,"주의","80 이상·90 미만"),
            ("credit",89.999,"주의","80 이상·90 미만"),
            ("credit",90.0,"악화","90 이상·120 미만"),
            ("credit",119.999,"악화","90 이상·120 미만"),
            ("credit",120.0,"심각","120 이상"),
        ]
        for metric,value,label,span in cases:
            with self.subTest(metric=metric,value=value):
                got_label,got_span=c.spread_bucket(metric,value)
                self.assertEqual((got_label,got_span),(label,span))
                other=-1
                actual=c.level(value,other) if metric=="cp_cd" else c.level(other,value)
                self.assertEqual(c.LEVELS[actual],label)
        with self.assertRaises(ValueError):
            c.spread_bucket("unknown",52.0)
        with self.assertRaises(ValueError):
            c.spread_bucket("cp_cd",float("nan"))

    def test_user_oct26_warning_and_stable_company_yield_are_both_visible(self):
        rows=sample(47,68.3)
        rows[-1].update(date="20261026",rates={"cp":3.780,"cd":3.260,"corp":4.476,"gov":3.789},
                        cp_cd=52.0,credit=68.7,rank=2)
        action=c.decide(rows,{"notified_rank":2})
        message=c.render(rows,action,dt.datetime(2026,10,27,16,24,tzinfo=ZoneInfo("Asia/Seoul")),sample=True)
        self.assertIn("CP–CD <b>52.0bp</b> [주의: 50 이상·70 미만]",message)
        self.assertIn("AA- 회사채–국고채 <b>68.7bp</b> [안정: 70 미만]",message)
        self.assertIn("국내 신용금리 경보 | 주의",message)
        self.assertIn("CP–CD 구간(bp): 안정:30미만 · 관찰:30~50미만 · 주의:50~70미만 · 악화:70~100미만 · 심각:100이상",message)
        self.assertIn("AA- 구간(bp): 안정:70미만 · 관찰:70~80미만 · 주의:80~90미만 · 악화:90~120미만 · 심각:120이상",message)
        self.assertNotIn("<30",message)
        self.assertLessEqual(len(message.splitlines()),29)
        self.assertLess(len(message),c.MAX_MESSAGE_CHARS)
        self.assertIn("[양식 검증 · 새 경보가 아닙니다]",message)

    def test_all_rendered_bands_come_from_policy_table(self):
        for metric in ("cp_cd","credit"):
            legend=c.spread_legend(metric)
            for rank in range(5):
                self.assertIn(c.LEVELS[rank]+":",legend)
            self.assertNotIn("<",legend)
            self.assertNotIn(">",legend)

    def test_policy_numeric_details_not_displaced_by_repeated_headlines(self):
        title="증권사 유동성 관리 강화를 위한 ｢금융투자업규정｣ 개정안 의결"
        body="\n".join([title]*9+[
            "기존 유동성 규제는 종투사(10개사)와 파생결합증권 발행사(13개사)에 적용.",
            "금번 개정으로 전체 49개 증권사를 대상으로 유동성 규제를 적용한다.",
            "기존 종투사등은 '27년 85% → '28년 95% → '29년 100%로 적용한다.",
            "신규 중소형사는 '27년 75% → '28년 85% → '29년 90% → '30년 95% → '31년 100%로 적용한다.",
            "대출·출자약정 유출률은 기존 100%에서 50%로 변경한다.",
            "담보제공증권 유출률 하한을 예고안 15%에서 8%로 완화한다.",
            "고시를 거쳐 2027년 1월 1일부터 시행한다.",
            "※ 5.18일 보도자료 참고"])
        facts=" ".join(c.policy_facts(body,title))
        for value in ("49개 증권사","85%","95%","75%","90%","100%에서 50%","15%에서 8%","2027년 1월 1일"):
            self.assertIn(value,facts)
        self.assertNotIn("5.18일 보도자료",facts)
        self.assertNotIn("｢",c.policy_display_text(title))

    def test_liquidity_correction_requires_verified_source_and_separate_id(self):
        day=c.LIQUIDITY_CORRECTION_DATE
        original=c.policy_key(day,c.LIQUIDITY_CORRECTION_TITLE)
        now=dt.datetime(2026,12,21,7,tzinfo=ZoneInfo("Asia/Seoul"))
        reported={original:{"date":day}}
        parser=c.CreditPolicyHTML()
        parser.feed("""<p>전체 49개 증권사. 종투사 85% → 95% → 100%.
            중소형사 75% → 85% → 90% → 95% → 100%.
            유출률 100%에서 50%, 하한 15%에서 8%로 조정.
            2027년 1월 1일부터 시행.</p>""")
        with patch.object(c,"policy_fetch",return_value=parser),patch.object(c,"policy_detail",return_value={"id":original}):
            event=c.liquidity_correction(now,reported,set())
            self.assertNotEqual(event["id"],original)
            self.assertIn("수치 보완",event["title"])
            self.assertIn("49개사"," ".join(event["facts"]))
            self.assertIsNone(c.liquidity_correction(now,reported,{event["id"]}))
            self.assertIsNone(c.liquidity_correction(now,{**reported,event["id"]:{"date":day}},set()))
        with patch.object(c,"policy_fetch",side_effect=TimeoutError):
            with self.assertRaisesRegex(ValueError,"원문 재확인 미완료"):
                c.liquidity_correction(now,reported,set())


if __name__=='__main__':unittest.main()
