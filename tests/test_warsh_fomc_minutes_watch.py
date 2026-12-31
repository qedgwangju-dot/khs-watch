"""FOMC 의사록: 원문 근거·통계 표기·미래 회의·중복 송출 회귀검증."""
import html
import re
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import warsh_fomc_minutes_watch as watch

MINUTES = """Minutes of the Federal Open Market Committee September 15–16, 2026
Developments in Financial Markets and Open Market Operations
Nominal yields increased around 35 basis points across the 2- to 10-year segment
of the yield curve. Market commentary pointed to geopolitical developments and
competition for capital from heavy private debt issuance to finance the development
of artificial intelligence (AI) infrastructure as also contributing to higher term premiums
and Treasury yields.
Staff Review of the Economic Situation
Participants' Views on Current Conditions and the Economic Outlook
Participants noted that inflation remained elevated and that they had not seen
sufficient progress on lowering inflation in recent months.
They noted that ongoing geopolitical developments, which had pushed up prices for crude
oil and refined fuel products, and surging AI-related investments were contributing
to inflation pressures.
Several participants observed that the rate of price increases in core services
excluding housing remained elevated.
Several participants observed that the rate of price increases in the core goods
category also remained elevated, as effects of the AI buildout appeared to increase
while the effects of tariff increases waned.
A few participants noted that certain items in the PCE price index—software and portfolio
management fees in particular—had made relatively large contributions to recent
PCE inflation readings, and that those contributions would likely be reduced somewhat
with the upcoming changes to the BEA's methodology.
A few participants observed that the 3-month change measure of core PCE inflation
showed a material decline since the start of the year but cautioned that this measure
is more volatile than the 12-month change measure and has shown a strong tendency
to understate inflation in the second half of the year.
Participants judged that market- and survey-based indicators of medium- and longer-term
inflation expectations remained at levels consistent with the Committee's 2 percent objective.
Participants generally assessed inflation risk as skewed to the upside;
some participants remarked that those risks had become more skewed to the upside
in recent months.
Some participants expressed concerns that, after more than five years of inflation
above 2 percent, elevated inflation rates could begin to affect inflation expectations
and wage- and price-setting decisions.
Participants judged that labor market conditions were stable and generally viewed
the labor market as close to maximum employment.
A majority of participants assessed that the labor market had strengthened a bit
recently, pointing to developments such as employment gains modestly outpacing labor
force growth.
Several participants noted that dynamism in the labor market was unusually low,
as reflected by low rates of hiring and layoffs, a low job-finding rate, and a
persistently elevated long-term unemployment rate.
Some participants observed that strong demand for skilled workers in sectors related
to the ongoing AI buildout had been driving strong wage gains for these workers.
However, some participants also commented that aggregate wage growth was moderate.
Participants generally viewed the upside and downside risks to the labor market
as broadly balanced.
Many participants commented that, despite the recent rise in longer-term Treasury yields,
financial conditions appeared to be supportive of economic growth.
A few participants commented that housing was a sector in which financial conditions
did not appear supportive of activity, with mortgage rates remaining at elevated levels.
Participants generally assessed that economic activity was expanding at a solid pace.
Robust business investment and resilient consumer spending had supported economic activity.
Several participants commented that the underlying momentum in the economy appeared
to have increased.
Several participants commented that the scale and pace of the AI buildout had
continued to surprise to the upside.
Several participants observed that stock market gains had provided support to
consumer spending, particularly among higher-income households.
Several participants noted, however, that low- and moderate-income households faced
strains, with higher energy prices weighing disproportionately on their real disposable income.
Participants generally judged that AI-related investments would likely contribute to
stronger gains in productivity and potential output in the coming years but they
noted that there was substantial uncertainty over the magnitude or timing of the effects.
A few participants flagged emerging concerns regarding potential repercussions
associated with rapid adoption of AI, including cybersecurity.
In their consideration of monetary policy at this meeting, all participants
supported raising the target range for the federal funds rate 1/4 percentage point.
Almost all participants assessed that, while inflation risks were tilted to the upside,
risks to the labor market had diminished and were now broadly balanced.
Many participants emphasized that a higher path for the target range would be prudent
on risk-management grounds, providing insurance against inflation remaining
persistently above target.
A number of participants viewed a higher path for the target range as necessary
based on their modal outlooks rather than on risk-management grounds.
A couple of participants remarked on having increased their estimate of the neutral
federal funds rate and thus their view of the appropriate setting.
Several participants stated that they viewed the current policy rate as not restrictive
or only mildly restrictive.
With regard to the outlook for monetary policy beyond the current meeting, most
participants assessed that another increase in the target range for the federal
funds rate would likely be appropriate by year end.
Regarding balance sheet policy, a few participants observed that Treasury markets
had been functioning smoothly but noted the importance of planning for market stress.
They suggested strengthening the Federal Reserve's strategy, communications, and tools
for addressing market dysfunction, should it occur, while limiting the Federal Reserve's
footprint in the Treasury market.
Committee Policy Actions
All members agreed to raise the target range for the federal funds rate and reaffirmed
the FOMC's policy of maintaining ample reserves in the banking system.
Roll over at auction all principal payments from the Federal Reserve's holdings
of Treasury securities. Reinvest all principal payments from the Federal Reserve's
holdings of agency securities into Treasury bills.
At the conclusion, the Committee approved the following statement for release by a 12–0 vote.
"""


class TestMinutes(unittest.TestCase):
    def test_calendar_release_requires_explicit_posting(self):
        cal = '<a href="/monetarypolicy/fomcminutes20260916.htm">HTML</a> (Released October 07, 2026)'
        self.assertEqual(watch.official_release_date(cal,'2026-09-16'),'2026-10-07')
        self.assertIsNone(watch.official_release_date(
            '<a href="/monetarypolicy/fomcminutes20260916.htm">HTML</a>',
            '2026-09-16'))

    def test_participant_categories_are_anchored_and_complete(self):
        sig = watch.extract_signals(MINUTES,'2026-09-16')
        for name in ('all_support','unanimous_vote','most_yearend','many_risk','number_modal',
                     'few_treasury','treasury_stress','strengthen_tools','limit_footprint',
                     'core_services_ex_housing','ai_core_goods','pce_3m_warning','pce_methodology',
                     'inflation_upside_more','employment_majority','employment_low_dynamism',
                     'employment_low_hire_layoff_find','employment_ai_skilled_wages',
                     'employment_moderate_wages','employment_outlook_balanced',
                     'growth_solid','financial_supportive','housing_exception',
                     'consumer_high_income','consumer_low_income','productivity_future_uncertain',
                     'ai_private_debt_term_premium','yields_2y10y_35bp'):
            self.assertTrue(sig[name],name)

    def test_missing_most_is_not_silently_substituted(self):
        mutated=MINUTES.replace('most\nparticipants assessed that another increase',
                                'several\nparticipants assessed that another increase')
        with self.assertRaisesRegex(RuntimeError,'필수 근거'):
            watch.extract_signals(mutated,'2026-09-16')

    def test_full_alert_is_korean_and_fits_telegram(self):
        sig=watch.extract_signals(MINUTES,'2026-09-16')
        with patch.object(watch,'load',return_value={}):
            msg=watch.message('2026-09-16',watch.minutes_url('2026-09-16'),
                              'https://www.federalreserve.gov/newsevents/pressreleases/monetary20261007a.htm',
                              '2026-10-07',sig,upgraded=True)
        for txt in ('연말 경로','대차대조표','물가 · 공급과 수요','고용 · 전체와 AI',
                    '성장 · AI','저·중소득층','시장보고','근원 PCE','2~10년',
                    '사이버보안','10월 27~28일','FOMC 표결'):
            self.assertIn(txt,msg)
        self.assertNotIn('Many participants',msg)
        self.assertNotIn('A majority of participants',msg)
        self.assertLessEqual(len(re.sub(r'<[^>]+>', '',html.unescape(msg))),3900)

    def test_future_meeting_is_not_labeled_as_september(self):
        sig={key:False for key in watch.extract_signals(OCT_MINUTES,'2026-10-28')}
        with patch.object(watch,'load',return_value={}):
            msg=watch.message('2026-10-28','https://example.com/minutes',
                              'https://example.com/press','2026-11-18',sig)
        self.assertNotIn('10월 27~28일 FOMC',msg)
        self.assertNotIn('3.75~4.00%',msg)
        self.assertIn('12월 8~9일 FOMC',msg)

    def test_format_upgrade_only_once(self):
        today = datetime.now(watch.ET)
        rel=today.date().isoformat()
        cal = ('<a href="/monetarypolicy/fomcminutes20260916.htm">HTML</a> '
               '(Released '+today.strftime('%B %d, %Y')+')')
        key='2026-09-16|'+rel
        state={'last_minutes_url':watch.minutes_url('2026-09-16'),
               'last_sent_key':key,'sent':True,'last_sent_format_version':2,
               'message_id':64,'delivery_status':'confirmed'}
        def load(path):
            return dict(state) if path==watch.STATE else {}
        def save(payload):
            state.clear();state.update(payload)
        def fetch(url,timeout=18):
            return (cal if url==watch.FED_CAL else MINUTES),url
        with patch.object(watch,'load',side_effect=load), \
             patch.object(watch,'save',side_effect=save), \
             patch.object(watch,'fetch',side_effect=fetch), \
             patch.object(watch,'latest_statement_date',return_value='2026-09-16'), \
             patch.object(watch,'verify_official_publication',return_value=(MINUTES,'https://example.com/press')), \
             patch.object(watch,'send',return_value=101) as sender:
            watch.main()
            watch.main()
        self.assertEqual(sender.call_count,1)
        self.assertEqual(state['message_id'],101)
        self.assertEqual(state['previous_message_id'],64)
        self.assertEqual(state['last_sent_format_version'],3)
        self.assertIsNone(state['pending_key'])
        self.assertEqual(state['delivery_status'],'confirmed')

    def test_failed_or_ambiguous_delivery_does_not_repeat(self):
        today=datetime.now(watch.ET)
        rel=today.date().isoformat()
        cal='<a href="/monetarypolicy/fomcminutes20260916.htm">HTML</a> (Released '+today.strftime('%B %d, %Y')+')'
        key='2026-09-16|'+rel
        state={'last_sent_key':key,'sent':False,'pending_key':key,
               'delivery_status':'sending'}
        with patch.object(watch,'load',return_value=state), \
             patch.object(watch,'fetch',return_value=(cal,'https://example.com/page')), \
             patch.object(watch,'latest_statement_date',return_value='2026-09-16'), \
             patch.object(watch,'verify_official_publication',return_value=(MINUTES,'https://example.com/press')), \
             patch.object(watch,'send') as sender:
            with self.assertRaisesRegex(RuntimeError,'재전송 중단'):
                watch.main()
            sender.assert_not_called()



OCT_MINUTES = """Minutes of the Federal Open Market Committee October 27–28, 2026
Staff Review and Policymakers' Discussion of Financial Stability
The staff also highlighted the rapid growth of debt associated with artificial intelligence (AI)
off-balance-sheet leasing commitments and circular financing arrangements among AI-related firms.
Almost all participants commented on risks associated with a scenario in which the returns on AI investment
turned out to be disappointing to investors. Elevated asset valuations and leverage at hedge funds.
Developments in Financial Markets and Open Market Operations
High probabilities assigned to a 25 basis point hike by year-end. High-yield bonds issued to finance
data center construction experiencing an especially notable widening in spreads.
Staff Review of the Economic Situation
PCE inflation rose to 3.6 percent in September; core PCE rose to 3.1 percent in September.
Staff Review of the Financial Situation
Policymakers' Discussion of Current Conditions, the Economic Outlook, and Monetary Policy Considerations
Several participants noted that the annual revision to the national accounts had led to a reduction in measured inflation.
Most remarked that inflation pressures in the economy were broad based.
The vast majority noted that high energy prices continued to contribute.
Price pressures were increasingly extending beyond industries directly affected by data center construction.
In their consideration of monetary policy at this meeting, most participants expressed support for maintaining the target range.
With regard to the outlook for monetary policy in the months ahead, almost all participants judged that,
under their baseline outlooks for inflation and the labor market, further action to raise the target range for the
federal funds rate—broadly consistent with the September Summary of Economic Projections—would likely be appropriate.
A couple of participants noted that an increase of more than 25 basis points could warrant consideration at the next meeting if incoming inflation data were unfavorable.
Committee Policy Actions
The FOMC is maintaining ample reserves in the banking system.
The Federal Open Market Committee approved the following statement for release by a 10 — 2 vote.
Voting against this action: Lisa D. Cook and Beth M. Hammack, who preferred an increase.
"""


class TestOctober2026(unittest.TestCase):
    def test_october_headings_and_unique_evidence_are_accepted(self):
        sig = watch.extract_signals(OCT_MINUTES, '2026-10-28')
        for k in ('oct_almost_all_hikes','oct_gt25_conditional','oct_10_2','oct_dissent',
                  'oct_ai_financing','oct_ai_repricing','oct_broad_inflation','oct_ai_spillover'):
            self.assertTrue(sig[k],k)
        text = watch.message('2026-10-28',watch.minutes_url('2026-10-28'),
                             'https://www.federalreserve.gov/newsevents/pressreleases/monetary20261118a.htm',
                             '2026-11-18',sig)
        self.assertIn('거의 모든 참가자',text)
        self.assertIn('두어 명',text)
        self.assertIn('찬성 10·반대 2',text)
        self.assertIn('장부 밖 임대',text)
        self.assertIn('12월 8~9일',text)
        self.assertNotIn('참가자 전원 25bp 인상',text)
        self.assertLessEqual(len(re.sub(r'<[^>]+>', '',html.unescape(text))),3900)

    def test_october_missing_key_or_changed_quantifier_blocks_delivery(self):
        for needle in (
            "Policymakers' Discussion of Current Conditions, the Economic Outlook, and Monetary Policy Considerations",
            "almost all participants judged", "A couple of participants noted",
            "10 — 2 vote", "off-balance-sheet leasing commitments",
        ):
            with self.subTest(needle=needle):
                with self.assertRaises(RuntimeError):
                    watch.extract_signals(OCT_MINUTES.replace(needle,'REDACTED'), '2026-10-28')

    def test_corrupt_send_receipt_state_is_not_reset_to_empty(self):
        import tempfile
        with tempfile.TemporaryDirectory() as p:
            bad = Path(p) / 'bad.json'
            bad.write_text('{',encoding='utf-8')
            with patch.object(watch,'STATE',bad):
                with self.assertRaisesRegex(RuntimeError,'상태 파일 손상'):
                    watch.load(bad)

    def test_send_must_match_original_recipient(self):
        import json
        from unittest.mock import MagicMock
        class Fake:
            def __init__(self,result):
                self.result=result
            def __enter__(self):return self
            def __exit__(self,*args):return False
            def read(self):return json.dumps(self.result).encode()
        def io(req,timeout=18):
            name=req if isinstance(req,str) else req.full_url
            if name.endswith('/getMe'):
                return Fake({'ok':True,'result':{'username':'testbot'}})
            return Fake({'ok':True,'result':{'message_id':987,'chat':{'id':-100123}}})
        with patch.object(watch,'TOKEN','123:TEST'),patch.object(watch,'CHAT','-100456'),patch.object(watch,'BOT','testbot'),patch.object(watch.urllib.request,'urlopen',side_effect=io):
            with self.assertRaisesRegex(RuntimeError,'수신 채팅 ID 불일치'):
                watch.send('의사록 검증')


# December source fixture: official meeting text excerpts, never live data.
DEC_MINUTES = """Minutes of the Federal Open Market Committee December 8–9, 2026
Developments in Financial Markets and Open Market Operations
The Federal Reserve's reserve management purchases (RMPs) had been held at zero over the preceding four monthly purchasing periods.
Staff Review of the Economic Situation
Total price inflation—as measured by the 12-month change in the price index for personal consumption expenditures (PCE)—moved up to 3.8 percent in October.
Core PCE price inflation, which excludes changes in consumer energy prices and many consumer food prices, stepped up to 3.3 percent in October.
The unemployment rate moved down to 4.0 percent in November.
Staff Review of the Financial Situation
The rise in nominal yields was more than accounted for by an increase in real yields.
Equity prices for firms in the hyperscaler, semiconductor, and data center sectors fell notably.
Spreads for the lowest-rated firms widened notably.
Staff Economic Outlook
The staff's inflation forecast was higher than the one prepared for the October meeting.
Total inflation was expected to step down sharply in 2027 as consumer energy prices decelerated, while the boost to inflation from tariff increases and the data center buildout was expected to mostly fade over the next couple of years. Inflation was expected to be about 2 percent in 2029.
Policymakers' Discussion of Current Conditions, the Economic Outlook, and Monetary Policy Considerations
Participants generally observed that the demand for inputs used in the data center buildout was driving up prices for related goods and services.
With global energy markets still not normalized, AI investment demand still strong, and new tariffs announced over the intermeeting period, participants generally assessed that the inflationary pressures would likely continue in the near term.
Almost all participants viewed inflation risks as elevated and tilted to the upside.
Participants emphasized the exceptional strength of investment in data centers, power generation, and related equipment and construction.
A couple of participants observed that higher financing costs and investor scrutiny had led firms to reconsider some marginal or speculative AI-related projects.
Nonetheless, several participants remarked that projects already under construction or already permitted would continue to sustain investment demand for some time.
In their consideration of monetary policy at this meeting, all participants supported raising the target range for the federal funds rate 1/4 percentage point to 4 to 4-1/4 percent.
Most participants assessed that progress on lowering inflation toward the Committee's 2 percent goal had stalled.
With regard to the outlook for monetary policy beyond the current meeting, almost all participants judged that further increases in the target range for the federal funds rate would likely be appropriate under their baseline outlooks.
A couple of participants judged that increases in the target range larger than 25 basis points could become appropriate if inflation failed to show convincing progress toward 2 percent.
Committee Policy Actions
The Federal Open Market Committee approved the following statement for release by a 12 – 0 vote:
The Committee decided to raise the target range for the federal funds rate by 1/4 percentage point to 4 to 4-1/4 percent. The Committee is continuing its policy of maintaining ample reserves in the banking system.
"""


class TestDecember2026(unittest.TestCase):
    def test_discovery_uses_calendar_not_old_statement_receipt(self):
        from datetime import datetime as RealDateTime
        class Clock(RealDateTime):
            @classmethod
            def now(cls,tz=None):return cls(2026,12,31,10,tzinfo=tz)
        cal=('<a href="/monetarypolicy/fomcminutes20261028.htm">HTML</a> (Released November 18, 2026)'
             '<a href="/monetarypolicy/fomcminutes20261209.htm">HTML</a> (Released December 30, 2026)'
             '<a href="/monetarypolicy/fomcminutes20270127.htm">HTML</a> (Released February 17, 2027)')
        with patch.object(watch,'datetime',Clock),patch.object(watch,'load',return_value={'current_statement':{'date':'2026-10-28'}}),patch.object(watch,'fetch',return_value=(cal,watch.FED_CAL)):
            self.assertEqual(watch.latest_statement_date(),'2026-12-09')

    def test_modern_header_verified_without_october_financial_stability_header(self):
        from datetime import datetime as RealDateTime
        class Clock(RealDateTime):
            @classmethod
            def now(cls,tz=None):return cls(2026,12,31,10,tzinfo=tz)
        press='Minutes of the Federal Open Market Committee, December 8–9, 2026'
        u='https://www.federalreserve.gov/newsevents/pressreleases/monetary20261230a.htm'
        with patch.object(watch,'datetime',Clock),patch.object(watch,'fetch',return_value=(press,u)):
            body,final=watch.verify_official_publication('',DEC_MINUTES,'2026-12-30','2026-12-09')
        self.assertEqual(final,u)
        self.assertIn('Staff Economic Outlook',body)

    def test_numeric_and_attribution(self):
        import warsh_fomc_minutes_visual as vis
        v=vis.extract(DEC_MINUTES,'2026-12-09')
        self.assertEqual((v['lo'],v['hi'],v['move'],v['vote']),(4.0,4.25,.25,[12,0]))
        self.assertEqual(v['prices'],{'month':'October','headline':3.8,'core':3.3})
        self.assertEqual(v['forecast'],{'value':2.0,'year':2029})
        for k in ('hikes','larger','dc_inputs','near_term','reconsider','pipeline','fade','tech_down','real_yield'):
            self.assertTrue(v['flags'][k],k)
        for needle in ('almost all participants judged','Participants generally observed','A couple of participants judged','Staff Economic Outlook'):
            with self.subTest(needle=needle),self.assertRaises(ValueError):
                vis.extract(DEC_MINUTES.replace(needle,'UNVERIFIED'),'2026-12-09')

    def test_treasury_missing_release_is_not_last_value(self):
        import warsh_fomc_minutes_visual as vis
        xml='<feed><properties><NEW_DATE>2026-12-09T00:00:00</NEW_DATE><BC_10YEAR>5.02</BC_10YEAR></properties></feed>'
        with patch.object(watch,'fetch',return_value=(xml,vis.TREASURY+'2026')):
            self.assertEqual(vis.market(watch,'2026-12-09','2026-12-30'),{'meeting':5.02,'release':None})

    def test_existing_confirmed_and_pending_are_not_replayed(self):
        import warsh_fomc_minutes_visual as vis
        key='2026-12-09|2026-12-30'
        args=(DEC_MINUTES,'2026-12-09','2026-12-30',watch.minutes_url('2026-12-09'),'https://example.invalid','')
        with patch('warsh_visual_reports.deliver') as sender,patch.object(watch,'save') as saver:
            vis.run(watch,{'sent':True,'last_sent_key':key,'delivery_status':'confirmed','message_id':1},*args)
            with self.assertRaises(RuntimeError):vis.run(watch,{'pending_key':key,'delivery_status':'sending'},*args)
            sender.assert_not_called();saver.assert_not_called()



if __name__ == '__main__':
    unittest.main()
