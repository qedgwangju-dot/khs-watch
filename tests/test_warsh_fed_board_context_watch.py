import datetime as dt
import io
import urllib.error
import urllib.parse
import json
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

import warsh_fed_board_context_watch as context
import warsh_speech_watch as original_speech
import warsh_policy_path_watch_v4 as futures


WALLER_POLICY = (
    "I would still support a 25 basis point increase at our December meeting. "
    "With core CPI inflation around 0.3 percent or even higher, a 50 basis point hike "
    "should be considered. Hiking only 25 basis points would put our credibility at risk. "
    "PCE rose 3.7 percent over the previous 12 months. Markets to price in some tightening. "
    "GDP rose 3.4 percent in the third quarter. Unemployment reached 4.1 percent in October. "
    "October gains of 165,000 jobs, average closer to 80,000 jobs a month. Low hire, low fire. "
    "The share of new labor force entrants in unemployment. More than 70 percent of the components of core PCE service prices."
    "Core inflation may be more responsive to energy shocks. Ship-to-ship transfer of oil. Reportedly boosting oil prices."
)
WALLER_RELEASES = {
    context.BLS_CPI: """
        CONSUMER PRICE INDEX - OCTOBER 2026
        The Consumer Price Index for All Urban Consumers (CPI-U) increased 0.4 percent
        on a seasonally adjusted basis in October after rising 0.6 percent in September.
        The index for all items less food and energy rose 0.3 percent in October, as it did in September and August.
        The Consumer Price Index news release for November 2026 is scheduled to be published on Thursday, December 10, 2026.
    """,
    context.BEA_PCE: """
        <h1>Personal Income and Outlays, September 2026</h1>
        <a>From the preceding month, the PCE price index for September increased 0.5 percent</a>.
        Excluding food and energy, the PCE price index increased 0.3 percent.
        <a>From the same month one year ago, the PCE price index for September increased 3.6 percent</a>.
        Excluding food and energy, the PCE price index increased 3.1 percent from one year ago.
    """,
    context.FOMC_CALENDAR: "<h4>2026 FOMC Meetings</h4><div>December</div><div>8-9*</div>",
}


def example_speech(speaker, day, body):
    name = "Christopher J. Waller" if speaker == "waller" else "Michelle W. Bowman"
    return f"<html><h1>{name}</h1><p>{day}</p><p>{body}</p></html>"


class WarshFedBoardContextTests(unittest.TestCase):
    def test_speech_url_allowlist_rejects_other_hosts(self):
        self.assertIsNone(context._extract_pubday(
            "https://example.com/newsevents/speech/waller20261110a.htm"))
        self.assertEqual(
            context._extract_pubday(context.SEEDS[0]), dt.date(2026, 11, 10))

    def test_waller_december_25_50_is_conditional(self):
        with patch.object(context, "fetch", side_effect=WALLER_RELEASES.__getitem__):
            msg = context.speech_message(context.SEEDS[0],
                example_speech("waller", "November 10, 2026", WALLER_POLICY))
        self.assertIn("0.25%p", msg)
        self.assertIn("0.50%p", msg)
        self.assertIn("99.1%", msg)
        self.assertIn("발표 전 가격", msg)
        self.assertIn("0.3% 안팎", msg)
        self.assertIn("월러 연설문 3.7%, 미국 경제분석국 발표 3.6%", msg)
        self.assertIn("확정", msg)

    def test_waller_unverified_data_keeps_received_alert_for_retry(self):
        for url, original, changed in (
            (context.BLS_CPI, "0.3 percent", "0.2 percent"),
            (context.BLS_CPI, "OCTOBER 2026", "SEPTEMBER 2026"),
            (context.BEA_PCE, "3.6 percent", "3.7 percent"),
            (context.BEA_PCE, "3.1 percent", "3.0 percent"),
            (context.FOMC_CALENDAR, "December", "2027 FOMC Meetings December"),
        ):
            with self.subTest(url=url, changed=changed):
                documents = dict(WALLER_RELEASES)
                documents[context.SEEDS[0]] = example_speech("waller", "November 10, 2026", WALLER_POLICY)
                documents[url] = documents[url].replace(original, changed)
                state = {"sent": {context.WALLER_KEY: {"message_id": 148, "recipient_verified": True,
                                                       "source": context.SEEDS[0]}},
                         "formatted": {context.WALLER_KEY: {"message_id": 148, "version": 2}}}
                with (patch.object(context, "fetch", side_effect=documents.__getitem__),
                      patch.object(context, "edit_message") as edit, patch.object(context, "send") as send):
                    with self.assertRaises(RuntimeError):
                        context.upgrade_delivered_messages(state)
                edit.assert_not_called()
                send.assert_not_called()
                self.assertEqual(state["formatted"][context.WALLER_KEY]["version"], 2)

    def test_waller_blocked_releases_use_only_date_bound_sources(self):
        body = example_speech("waller", "November 10, 2026", WALLER_POLICY)
        def source(url):
            if url in (context.BLS_CPI, context.BEA_PCE):
                raise urllib.error.HTTPError(url, 403, "Access denied", {}, None)
            if url == context.BLS_CPI_LATEST:
                return rolling
            return WALLER_RELEASES[url]
        with patch.object(context, "fetch", side_effect=source):
            rolling = WALLER_RELEASES[context.BLS_CPI]
            msg = context.speech_message(context.SEEDS[0], body)
            self.assertIn("미 경제분석국 9월 PCE는 2026.11.17 확인·보관", msg)
            self.assertNotIn("미 노동통계국 10월 CPI, 미 경제분석국", msg)
            rolling = "CONSUMER PRICE INDEX - NOVEMBER 2026"
            msg = context.speech_message(context.SEEDS[0], body)
            self.assertIn("미 노동통계국 10월 CPI, 미 경제분석국 9월 PCE는 2026.11.17 확인·보관", msg)
            rolling = WALLER_RELEASES[context.BLS_CPI].replace("0.3 percent", "0.2 percent")
            with self.assertRaisesRegex(RuntimeError, "contents"):
                context.speech_message(context.SEEDS[0], body)

    def test_waller_refuses_corrupt_historical_excerpt(self):
        with (patch.object(context, "fetch", side_effect=TimeoutError),
              patch.dict(context.WALLER_RELEASE_HASHES, {context.BLS_CPI: ("source", "invalid")})):
            with self.assertRaisesRegex(RuntimeError, "checksum"):
                context.verify_waller_releases()

    def test_waller_logs_failed_public_stage_without_error_body_or_url(self):
        problem = urllib.error.HTTPError(context.BLS_CPI, 403, "upstream body", {}, None)
        log = io.StringIO()
        with (patch.object(context.urllib.request, "urlopen", side_effect=problem), redirect_stdout(log)):
            with self.assertRaises(urllib.error.HTTPError):
                context.fetch(context.BLS_CPI)
        self.assertEqual(json.loads(log.getvalue()), {
            "source_host": "www.bls.gov", "stage": "cpi_archive", "http_status": 403,
        })

    def test_bowman_credits_and_rate_costs_both_required(self):
        body = ("off-balance-sheet liabilities may be a concern if "
                "revenues from AI customers disappoint. The benefit of "
                "additional policy tightening must be carefully weighed. "
                "AI related debt will exceed $800 billion, and other obligations "
                "are more than three times the amount of debt.")
        msg = context.speech_message(context.SEEDS[1],
            example_speech("bowman", "November 10, 2026", body))
        self.assertIn("금융안정", msg)
        self.assertIn("인상", msg)
        self.assertIn("부채", msg)

    def test_unverified_speech_no_alert(self):
        self.assertIsNone(context.speech_message(
            "https://www.federalreserve.gov/newsevents/speech/waller20261111a.htm",
            example_speech("waller", "November 11, 2026", "A welcome at a conference.")))
        with self.assertRaises(RuntimeError):
            context.speech_message(context.SEEDS[0],
                example_speech("waller", "November 10, 2026", "Policy stance unclear."))

    def test_wrong_date_is_not_disguised_as_current(self):
        with self.assertRaisesRegex(RuntimeError, "date"):
            context.speech_message(context.SEEDS[0],
                example_speech("waller", "November 9, 2026",
                               "support a 25 basis point increase, 50 basis point hike, core CPI, December meeting"))

    def test_schedule_release_not_eight_rate_decisions(self):
        sample = ("Federal Reserve announces revised tentative schedule of Federal Open Market "
                  "Committee meetings in 2027. January 26-27 March 16-17 April 27-28 "
                  "June 8-9 July 27-28 September 14-15 October 26-27 "
                  "November 16-17. The October 26-27 meeting will be dedicated to "
                  "broad monetary policy strategy issues.")
        msg = context.schedule_message(sample)
        self.assertIn("7회", msg)
        self.assertIn("전략", msg)
        self.assertIn("11/17", msg)
        self.assertIn("2026년 12월", msg)

    def test_schedule_unverified_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "not fully verified"):
            context.schedule_message("2027 FOMC meetings are under discussion.")

    def test_unknown_delivery_does_not_retry(self):
        with tempfile.TemporaryDirectory() as p:
            fake = Path(p) / "state.json"
            state = {"sent": {}, "pending": {}, "skipped": {}}
            with (patch.object(context, "STATE_PATH", fake),
                  patch.object(context, "send", side_effect=TimeoutError("ambiguous")) as send):
                with self.assertRaises(TimeoutError):
                    context.deliver(state, "speech:waller:20261110a", "msg", context.SEEDS[0])
                self.assertFalse(context.deliver(state, "speech:waller:20261110a", "msg", context.SEEDS[0]))
                self.assertEqual(send.call_count, 1)
                self.assertEqual(json.loads(fake.read_text())["pending"]["speech:waller:20261110a"]["status"],
                                 "delivery_uncertain")

    def test_confirmed_delivery_is_idempotent(self):
        with tempfile.TemporaryDirectory() as p:
            state = {"sent": {}, "pending": {}, "skipped": {}}
            with (patch.object(context, "STATE_PATH", Path(p) / "state.json"),
                  patch.object(context, "send", return_value={"message_id": 205, "recipient_verified": True}) as send):
                self.assertTrue(context.deliver(state, "calendar:2027:monetary20261112a", "msg", context.SCHEDULE))
                self.assertFalse(context.deliver(state, "calendar:2027:monetary20261112a", "msg", context.SCHEDULE))
                self.assertEqual(send.call_count, 1)
                self.assertEqual(state["sent"][context.SCHEDULE_KEY]["message_id"], 205)

    def test_november_meeting_replaces_october_strategy_and_december_rate_date(self):
        calendar = ("2026 FOMC Meetings December 8-9 "
                    "2027 FOMC Meetings January 26-27 March 16-17 April 27-28 "
                    "June 8-9 July 27-28 September 14-15 October 26-27 December 7-8 ")
        with (patch.object(futures.v3.base, "fetch", return_value=(calendar, futures.v3.base.FED_CALENDAR)),
              patch.object(futures, "ny_today", return_value=dt.date(2026, 11, 14))):
            dates = futures.official_fomc_dates()
        self.assertIn(dt.date(2026, 12, 9), dates)
        self.assertIn(dt.date(2027, 11, 17), dates)
        self.assertNotIn(dt.date(2027, 10, 27), dates)
        self.assertNotIn(dt.date(2027, 12, 8), dates)

    def test_revised_calendar_is_used_without_duplicate_november(self):
        calendar = ("2026 FOMC Meetings December 8-9 "
                    "2027 FOMC Meetings January 26-27 March 16-17 April 27-28 "
                    "June 8-9 July 27-28 September 14-15 October 26-27 November 16-17 ")
        with (patch.object(futures.v3.base, "fetch", return_value=(calendar, futures.v3.base.FED_CALENDAR)),
              patch.object(futures, "ny_today", return_value=dt.date(2026, 11, 14))):
            dates = futures.official_fomc_dates()
        self.assertEqual(dates.count(dt.date(2027, 11, 17)), 1)
        self.assertNotIn(dt.date(2027, 10, 27), dates)


class ExistingWarshSpeechArchiveFallbackTests(unittest.TestCase):
    def test_archive_fallback_identifies_official_warsh_link(self):
        page = ('<html><a class="speech-item" '
                'href="/newsevents/speech/warsh20260828a.htm">In Our Time</a></html>')
        with patch.object(original_speech, "fetch", return_value=(
            page, "https://www.federalreserve.gov/newsevents/2026-speeches.htm"
        )):
            row = original_speech.latest_warsh_archive_item()
        self.assertIsNotNone(row)
        self.assertEqual(row[2], "https://www.federalreserve.gov/newsevents/speech/warsh20260828a.htm")
        self.assertEqual(row[1], "In Our Time")
        self.assertEqual(row[0].date(), dt.date(2026, 8, 28))

    def test_archive_fallback_does_not_pick_other_speakers(self):
        page = ('<html><a href="/newsevents/speech/waller20261110a.htm">'
                'Economic Outlook</a></html>')
        with patch.object(original_speech, "fetch", return_value=(page, original_speech.SPEECH_ARCHIVE_URL)):
            self.assertIsNone(original_speech.latest_warsh_archive_item())


class WarshClickableReadableAlertsTests(unittest.TestCase):
    def test_bowman_links_and_financing_numbers_are_readable(self):
        body = ("off-balance-sheet liabilities; revenues from AI customers disappoint; "
                "benefit of additional policy tightening; AI debt exceed $800 billion, "
                "long-term commitments more than three times the amount of debt")
        msg = context.speech_message(context.SEEDS[1],
            example_speech("bowman", "November 10, 2026", body))
        self.assertIn("<b>핵심 사실</b>", msg)
        self.assertIn("<b>쉽게 말하면</b>", msg)
        self.assertIn("8,000억달러", msg)
        self.assertIn("1,069조3,600억원", msg)
        self.assertIn("3배", msg)
        self.assertIn('<a href="https://www.federalreserve.gov/newsevents/speech/bowman20261110a.htm">연준 공식 연설</a>', msg)
        self.assertNotIn("연준 공식 원문: https://", msg)
        self.assertLess(len(msg), 3900)

    def test_waller_clickable_links_separate_quote_time_and_current_odds(self):
        with patch.object(context, "fetch", side_effect=WALLER_RELEASES.__getitem__):
            msg = context.speech_message(context.SEEDS[0],
                example_speech("waller", "November 10, 2026", WALLER_POLICY))
        self.assertIn("0.25%p", msg)
        self.assertIn("0.50%p", msg)
        self.assertIn("발표 전 가격", msg)
        self.assertIn("<b>쉽게 말하면</b>", msg)
        self.assertIn('NewsId=07216006645644408', msg)
        self.assertIn("Kind=257&amp;NewsId=", msg)
        self.assertIn(">당시 확률 보도</a>", msg)
        self.assertIn(">BLS 10월 CPI</a>", msg)
        self.assertIn(context.BLS_CPI, msg)
        self.assertIn(context.BEA_PCE, msg)
        self.assertLess(len(msg), 3900)

    def test_schedule_url_is_link_and_decision_year_is_clear(self):
        raw = ("Federal Reserve announces revised tentative schedule of Federal Open Market "
               "Committee meetings in 2027. January 26-27 March 16-17 April 27-28 "
               "June 8-9 July 27-28 September 14-15 October 26-27 "
               "November 16-17. The October 26-27 meeting will be dedicated to "
               "broad monetary policy strategy issues.")
        msg = context.schedule_message(raw)
        self.assertIn("8회 유지", msg)
        self.assertIn("7회만", msg)
        self.assertIn("2026년 12월 FOMC", msg)
        self.assertIn(">연준 일정 변경 발표</a>", msg)
        self.assertIn(">공식 FOMC 달력</a>", msg)
        self.assertLess(len(msg), 3900)

    def test_unapproved_external_url_rejected(self):
        with self.assertRaises(ValueError):
            context.shortlink("이동", "http://www.federalreserve.gov/fake")
        with self.assertRaises(ValueError):
            context.shortlink("이동", "https://www.federalreserve.gov.evil.net/")

    def test_actual_telegram_api_payload_uses_html_and_edit_id(self):
        calls = []
        def fake_urlopen(req, timeout=0):
            url = req.full_url if hasattr(req, "full_url") else req
            if url.endswith("/getMe"):
                response = {"ok": True, "result": {"username": "verified_test_bot"}}
            else:
                payload = urllib.parse.parse_qs(req.data.decode("utf-8"))
                calls.append((url, payload))
                response = {
                    "ok": True, "result": {"message_id": 147, "chat": {"id": -1001234567890}},
                }
            stream = MagicMock()
            stream.__enter__.return_value = stream
            stream.read.return_value = json.dumps(response).encode("utf-8")
            return stream
        with (patch.object(context, "BOT_TOKEN", "TEST_TOKEN"),
              patch.object(context, "EXPECTED_BOT", "verified_test_bot"),
              patch.object(context, "CHAT_ID", "-1001234567890"),
              patch.object(context.urllib.request, "urlopen", side_effect=fake_urlopen)):
            receipt = context.edit_message(
                147, context.shortlink("연준 공식 연설", context.SEEDS[1]))
        self.assertEqual(receipt["message_id"], 147)
        self.assertTrue(receipt["recipient_verified"])
        self.assertTrue(calls[0][0].endswith("/editMessageText"))
        self.assertEqual(calls[0][1]["parse_mode"], ["HTML"])
        self.assertEqual(calls[0][1]["message_id"], ["147"])
        self.assertIn('<a href="https://www.federalreserve.gov/newsevents/speech/',
                      calls[0][1]["text"][0])

    def test_existing_messages_edited_once_not_resent(self):
        with tempfile.TemporaryDirectory() as p:
            state = {
                "sent": {
                    "speech:bowman:20261110a": {
                        "message_id": 147,
                        "recipient_verified": True,
                        "source": context.SEEDS[1],
                    },
                    "speech:waller:20261110a": {
                        "message_id": 148,
                        "recipient_verified": True,
                        "source": context.SEEDS[0],
                    },
                    context.SCHEDULE_KEY: {
                        "message_id": 149,
                        "recipient_verified": True,
                        "source": context.SCHEDULE,
                    },
                },
                "pending": {}, "skipped": {},
            }
            with (patch.object(context, "STATE_PATH", Path(p)/"state.json"),
                  patch.object(context, "_upgrade_message",
                               side_effect=lambda key, receipt: "<b>갱신 확인</b>") as render,
                  patch.object(context, "edit_message",
                               side_effect=lambda mid, msg: {"message_id":mid,"recipient_verified":True}) as edited,
                  patch.object(context, "send") as sent):
                items = context.upgrade_delivered_messages(state)
                self.assertEqual(len(items), 3)
                self.assertEqual(edited.call_count, 3)
                self.assertEqual(len(state["formatted"]), 3)
                self.assertEqual(context.upgrade_delivered_messages(state), [])
                sent.assert_not_called()
                self.assertEqual(edited.call_count, 3)
                self.assertEqual(state["formatted"][context.WALLER_KEY]["version"], context.WALLER_FORMAT_VERSION)
                self.assertEqual(state["formatted"][context.SCHEDULE_KEY]["version"], context.FORMAT_VERSION)

    def test_only_delivered_waller_v2_is_edited_in_place_and_only_once(self):
        receipts = {
            context.WALLER_KEY: (148, context.SEEDS[0]),
            "speech:bowman:20261110a": (147, context.SEEDS[1]),
            context.DALY_KEY: (150, context.DALY_OFFICIAL),
            context.SCHEDULE_KEY: (149, context.SCHEDULE),
        }
        state = {
            "sent": {key: {"message_id": mid, "source": url, "recipient_verified": True}
                     for key, (mid, url) in receipts.items()},
            "formatted": {key: {"message_id": mid, "version": 2} for key, (mid, _) in receipts.items()},
        }
        documents = dict(WALLER_RELEASES)
        documents[context.SEEDS[0]] = example_speech("waller", "November 10, 2026", WALLER_POLICY)
        with (tempfile.TemporaryDirectory() as tmp,
              patch.object(context, "STATE_PATH", Path(tmp) / "state.json"),
              patch.object(context, "fetch", side_effect=documents.__getitem__),
              patch.object(context, "edit_message", return_value={"message_id": 148, "recipient_verified": True}) as edit,
              patch.object(context, "send") as send):
            self.assertEqual(context.upgrade_delivered_messages(state), [context.WALLER_KEY])
            self.assertEqual(context.upgrade_delivered_messages(state), [])
            self.assertEqual(edit.call_count, 1)
            self.assertEqual(edit.call_args.args[0], 148)
            self.assertIn("미국 경제분석국 발표 3.6%", edit.call_args.args[1])
            send.assert_not_called()

    def test_future_new_delivery_stores_format_version_with_original_dedup(self):
        with tempfile.TemporaryDirectory() as p:
            state = {"sent": {}, "pending": {}, "skipped": {}}
            with (patch.object(context, "STATE_PATH", Path(p)/"state.json"),
                  patch.object(context, "send", return_value={"message_id":151,"recipient_verified":True}) as sender):
                self.assertTrue(context.deliver(state, "speech:waller:20261116a", "<b>신규</b>", context.SEEDS[0]))
                self.assertEqual(state["formatted"]["speech:waller:20261116a"]["version"],
                                 context.FORMAT_VERSION)
                self.assertFalse(context.deliver(state, "speech:waller:20261116a", "<b>신규</b>", context.SEEDS[0]))
                self.assertEqual(sender.call_count, 1)




class WarshRegionalFedDalyTests(unittest.TestCase):
    OFFICIAL = ("<html><h1>A Conversation with Mary C. Daly at UNLV's 2026 Economic "
                "Forecast</h1>Date Friday, Nov 13, 2026. University of Nevada, "
                "Las Vegas Center for Business and Economic Research. "
                "Mary C. Daly, president and CEO of the San Francisco Fed.</html>")
    REUTERS = ("Nov 13 (Reuters) - San Francisco Fed President Mary Daly said at "
               "the University of Nevada, Las Vegas event she would in all "
               "likelihood raise rates. services inflation excluding housing "
               "was not moving in the correct direction and producers "
               "want to pass on costs to consumers.")

    def test_official_event_date_venue_speaker_required(self):
        self.assertTrue(context.verify_daly_official_event(self.OFFICIAL))
        self.assertFalse(context.verify_daly_official_event(
            self.OFFICIAL.replace("Nov 13, 2026", "Nov 13, 2022")))
        self.assertFalse(context.verify_daly_official_event(
            self.OFFICIAL.replace("Mary C. Daly", "Someone Else")))

    def test_report_requires_quotes_and_specific_venue(self):
        self.assertTrue(context.verify_daly_report(self.REUTERS))
        self.assertFalse(context.verify_daly_report(self.REUTERS.replace(
            "not moving in the correct direction", "moving in the correct direction")))
        self.assertFalse(context.verify_daly_report(self.REUTERS.replace(
            "Nov 13", "Nov 12")))
        self.assertFalse(context.verify_daly_report(self.REUTERS.replace(
            "pass on costs", "absorb costs")))

    def test_official_and_reuters_source_fallback(self):
        def fetch(url):
            if url == context.DALY_OFFICIAL: return self.OFFICIAL
            if url == context.DALY_REUTERS: raise TimeoutError("origin not accessible")
            if url == context.DALY_NEWS_SOURCES[1]: return self.REUTERS
            raise AssertionError("unexpected source "+url)
        with patch.object(context, "fetch_public_event", side_effect=fetch):
            official, report = context.daly_event_sources()
        self.assertEqual(official, context.DALY_OFFICIAL)
        self.assertEqual(report, context.DALY_NEWS_SOURCES[1])

    def test_reuters_quote_missing_does_not_create_fake_event(self):
        with patch.object(context, "fetch_public_event",
                          side_effect=lambda url: self.OFFICIAL if url==context.DALY_OFFICIAL
                          else "<h1>Fed policy</h1>"):
            with self.assertRaisesRegex(RuntimeError, "lack a directly verified Reuters"):
                context.daly_event_sources()

    def test_daly_alert_explains_services_costs_consumption_and_decision(self):
        msg = context.daly_event_message(context.DALY_OFFICIAL,
                                         context.DALY_NEWS_SOURCES[1])
        self.assertIn("주거비 제외 서비스 물가", msg)
        self.assertIn("+0.3%", msg)
        self.assertIn("PCE", msg)
        self.assertIn("1~3개월", msg)
        self.assertIn("확정하지", msg)
        self.assertIn("스탠퍼드", msg)
        self.assertIn('>샌프란시스코 연은 행사</a>', msg)
        self.assertIn('>로이터 현장 보도</a>', msg)
        self.assertIn('>연합인포맥스 기사</a>', msg)
        self.assertLess(len(msg), 3900)

    def test_no_unverified_host(self):
        with self.assertRaises(ValueError):
            context.fetch_public_event("https://frbsf.org.attacker.example/speech")

    def test_same_event_new_key_is_never_resent(self):
        with tempfile.TemporaryDirectory() as p:
            st={"sent":{}, "pending":{}, "skipped":{}}
            with (patch.object(context, "STATE_PATH", Path(p)/"state.json"),
                  patch.object(context, "send", return_value={
                      "message_id": 155, "recipient_verified": True}) as snd):
                self.assertTrue(context.deliver(
                    st, context.DALY_KEY, "msg", context.DALY_OFFICIAL))
                self.assertFalse(context.deliver(
                    st, context.DALY_KEY, "msg", context.DALY_OFFICIAL))
                self.assertEqual(snd.call_count,1)
                self.assertEqual(st["sent"][context.DALY_KEY]["message_id"],155)
                self.assertEqual(st["formatted"][context.DALY_KEY]["version"],
                                 context.FORMAT_VERSION)


    def test_daly_format_upgrade_keeps_original_message_id(self):
        with tempfile.TemporaryDirectory() as p:
            state = {
                "sent": {context.DALY_KEY:{
                    "message_id":155, "recipient_verified":True,
                    "source":context.DALY_OFFICIAL,
                }},
                "pending":{}, "skipped":{}, "formatted":{},
            }
            with (patch.object(context,"STATE_PATH",Path(p)/"state.json"),
                  patch.object(context,"daly_event_sources",return_value=(
                      context.DALY_OFFICIAL,context.DALY_NEWS_SOURCES[1])),
                  patch.object(context,"edit_message",return_value={
                      "message_id":155,"recipient_verified":True}) as edit):
                changed=context.upgrade_delivered_messages(state)
                self.assertEqual(changed,[context.DALY_KEY])
                self.assertEqual(edit.call_count,1)
                self.assertEqual(state["formatted"][context.DALY_KEY]["message_id"],155)
                self.assertEqual(context.upgrade_delivered_messages(state),[])
                self.assertEqual(edit.call_count,1)




class BankCapitalWatchTests(unittest.TestCase):
    near_body = ("<html><title>Federal Reserve Board - Supervision and Regulation</title>"
                 "<h1>Testimony</h1><p>December 1, 2026</p>"
                 "<p>Vice Chair for Supervision Michelle W. Bowman</p>"
                 "<p>Before the Committee on Financial Services, U.S. House of Representatives.</p>"
                 "<p>Finally, we expect to finalize the Basel III proposal and the GSIB surcharge framework shortly.</p>"
                 "<p>Finalizing these proposals would provide regulatory certainty for long-term capital planning.</p></html>")
    final_url = context.ROOT + "/newsevents/pressreleases/bcreg20261202a.htm"
    final_body = ("<html><title>Federal Reserve Board issues final rules on Basel III and G-SIB surcharge</title>"
                  "<h1>Joint Press Release</h1><p>December 2, 2026</p>"
                  "<p>The federal bank regulatory agencies today issued final rules implementing Basel III "
                  "and revising the G-SIB capital surcharge. The rules are effective on July 1, 2027.</p>"
                  "<p>The rules align capital requirements with risk and provide transition arrangements.</p></html>")

    def test_near_final_is_not_final(self):
        e = context.capital_event(context.CAPITAL_SEED, self.near_body)
        self.assertEqual(e["stage"], "near_final")
        self.assertEqual(e["topics"], {"basel", "gsib"})
        with patch.object(context, "fetch", return_value="<p>March 19, 2026. Basel III. In aggregate, the proposals would modestly reduce capital requirements for large banks.</p>"):
            msg = context.capital_message(e, e["topics"])
        self.assertIn("최종 규정 확정 전", msg)
        self.assertIn("기준금리 인하", msg)
        self.assertIn(context.CAPITAL_SEED, msg)
        with patch.object(context, "fetch", return_value="proposal unavailable"):
            with self.assertRaises(RuntimeError):
                context.capital_message(e, e["topics"])

    def test_date_speaker_and_source_guards(self):
        for url, raw in (
            (context.CAPITAL_SEED, self.near_body.replace("December 1", "November 30")),
            (context.CAPITAL_SEED, self.near_body.replace("Michelle W. Bowman", "Michael S. Barr")),
            (context.CAPITAL_SEED.replace("www.federalreserve.gov", "example.org"), self.near_body),
        ):
            with self.assertRaises((ValueError, RuntimeError)):
                context.capital_event(url, raw)
        for old in (
            "We expect to finalize the stress testing framework shortly. Basel III implementation remains important.",
            "We do not expect to finalize the Basel III proposal shortly.",
            "Finalizing Basel III is important to provide certainty.",
        ):
            self.assertIsNone(context.capital_event(context.CAPITAL_SEED,
                self.near_body.replace("Finally, we expect to finalize the Basel III proposal and the GSIB surcharge framework shortly.", old)))

    def test_actual_final_release_and_false_positives(self):
        e = context.capital_event(self.final_url, self.final_body)
        self.assertEqual(e["stage"], "final")
        self.assertEqual(e["topics"], {"basel", "gsib"})
        self.assertEqual(e["effective"], ["July 1, 2027"])
        self.assertIsNone(context.capital_event(self.final_url, self.final_body.replace(
            "issues final rules on Basel III and G-SIB surcharge", "requests comment on proposed Basel III and G-SIB surcharge changes")))
        unrelated = self.final_body.replace(
            "issues final rules on Basel III and G-SIB surcharge", "finalizes changes to annual stress testing").replace(
            "issued final rules implementing Basel III and revising the G-SIB capital surcharge",
            "issued final rules revising annual stress tests. We expect to finalize Basel III shortly")
        stress = context.capital_event(self.final_url, unrelated)
        self.assertEqual(stress["stage"], "final")
        self.assertEqual(stress["topics"], {"stress"})
        self.assertTrue(stress["supplement"])

    def test_catalog_seed_and_host_validation(self):
        xml = ('<rss><channel><item><title>Bowman on supervision and regulation</title><link>'
               +context.CAPITAL_SEED+'</link></item><item><title>fake</title><link>'
               +context.CAPITAL_SEED.replace("www.federalreserve.gov","example.org")+
               '</link></item></channel></rss>')
        self.assertEqual(context.capital_links(xml, True), {context.CAPITAL_SEED})
        with self.assertRaises(RuntimeError):
            context.capital_links("<rss><channel/></rss>", True)
        with (patch.object(context, "fetch", side_effect=TimeoutError),
              patch.object(context, "capital_safe_fetch", side_effect=TimeoutError)):
            urls, groups, problems = context.capital_catalog(context.CAPITAL_START)
        self.assertEqual(urls, [context.CAPITAL_SEED])
        self.assertEqual(groups, set())
        self.assertTrue(problems)

    def test_delivery_stage_dedup_and_uncertainty(self):
        import copy, hashlib
        state = {"version":1, "sent":{}, "pending":{}}
        e = context.capital_event(context.CAPITAL_SEED, self.near_body)
        verified = {"message_id": 71, "recipient_verified": True, "photo_verified": True,
                    "recipient_id_hash": hashlib.sha256(b"-100").hexdigest()}
        def tx(change):
            return change(state)[1]
        def reader():
            return "test", copy.deepcopy(state)
        def accepted(message, recipient, png=None):
            self.assertEqual(recipient, -100)
            self.assertEqual(png,b"fixture-png")
            self.assertEqual(len(state["pending"]), 1)
            self.assertFalse(state["sent"])
            return verified
        with (patch.object(context, "capital_remote", side_effect=reader),
              patch.object(context, "capital_tx", side_effect=tx),
              patch.object(context, "capital_message", return_value="verified"),
              patch("warsh_bank_capital_visual.prepare",return_value=("verified",b"fixture-png",{"chart_groups":2})),
              patch.object(context, "capital_recipient", return_value=-100),
              patch.object(context, "capital_send", side_effect=accepted) as send):
            first = context.capital_deliver(e)
            self.assertEqual(first["message_id"], 71)
            self.assertIsNone(context.capital_deliver(e))
            self.assertEqual(send.call_count, 1)
            self.assertFalse(state["pending"])
            self.assertEqual(context.capital_covered(state, "near_final"), {"basel","gsib"})
            self.assertFalse(context.capital_covered(state, "final"))
            final = context.capital_event(self.final_url, self.final_body)
            send.side_effect = TimeoutError("ambiguous")
            with self.assertRaises(TimeoutError):
                context.capital_deliver(final)
            self.assertIsNone(context.capital_deliver(final))
            self.assertEqual(send.call_count, 2)
            self.assertEqual(next(iter(state["pending"].values()))["status"], "delivery_uncertain")
            self.assertEqual(len(state["sent"]), 1)

    def test_durable_git_journal_preserves_other_paths(self):
        import os, subprocess
        def git(cwd, *args):
            return subprocess.check_output(["git", *args], cwd=cwd,
                stderr=subprocess.DEVNULL, text=True).strip()
        with tempfile.TemporaryDirectory() as p:
            root = Path(p); origin = root/"origin.git"; work = root/"work"
            git(root, "init", "--bare", str(origin))
            git(root, "init", "-b", "main", str(work))
            git(work, "config", "user.name", "Regression")
            git(work, "config", "user.email", "regression@example.invalid")
            (work/"keep.txt").write_text("preserved")
            git(work, "add", "keep.txt")
            git(work, "commit", "-m", "initial")
            git(work, "remote", "add", "origin", str(origin))
            git(work, "push", "-u", "origin", "main")
            current = Path.cwd()
            try:
                os.chdir(work)
                (work/"keep.txt").write_text("local dirty, do not overwrite")
                def set_lock(s):
                    s["pending"]["test"] = {"status":"inflight"}
                    return True, True
                self.assertTrue(context.capital_tx(set_lock))
                _, state = context.capital_remote()
                self.assertEqual(state["pending"]["test"]["status"], "inflight")
                self.assertEqual(git(work, "show", "origin/main:keep.txt"), "preserved")
                self.assertEqual((work/"keep.txt").read_text(), "local dirty, do not overwrite")
                self.assertEqual(git(work, "diff", "--cached", "--name-only"), "")
            finally:
                os.chdir(current)


    def test_real_zero_padded_testimony_date_and_context(self):
        # Actual official heading is December 01, not December 1.
        body=self.near_body.replace("December 1, 2026","December 01, 2026").replace("</html>",
            "<p>In September the agencies expanded 18-month exam cycle eligibility from $3 billion to $6 billion.</p>"
            "<p>On September 30, the Board finalized reforms, averaging the two most recent annual tests for stress capital buffer requirements.</p>"
            "<p>We are developing a proposal to update fixed-dollar asset thresholds every five years.</p>"
            "<p>CAMELS management no longer singularly drives a bank's composite rating.</p>"
            "<p>In July the Board requested comment on Regulation O.</p>"
            "<p>Starling's second report identified fragmented responsibility. We have begun to reorganize supervision.</p>"
            "<p>The Board recently published two GENIUS Act proposals for stablecoin issuers.</p>"
            "<p>Supervision of cybersecurity, frontier models and agentic tools continues.</p></html>")
        event=context.capital_event(context.CAPITAL_SEED,body)
        self.assertEqual(event["stage"],"near_final")
        self.assertEqual(set(event["context_topics"]),set(context.CAPITAL_EXTRA_NAMES))
        docs={
            context.CAPITAL_PROPOSAL: "March 19, 2026. Basel III. In aggregate the proposals would modestly reduce capital requirements for large banks.",
            context.CAPITAL_SUPP_SOURCES["stress"]:"September 30, 2026. Averaging begins in 2028. Approximately 50 percent. Not expected to materially affect aggregate capital requirements.",
            context.CAPITAL_SUPP_SOURCES["exam_cycle"]:"September 14, 2026. $3 billion to $6 billion. Well capitalized."
        }
        with patch.object(context,"fetch",side_effect=docs.__getitem__):
            msg=context.capital_message(event,event["topics"])
        self.assertIn("2028년부터",msg)
        self.assertIn("50%",msg)
        self.assertIn("3조9,783억원",msg)
        self.assertIn("7조9,566억원",msg)
        self.assertIn("5년마다",msg)
        self.assertIn("GENIUS Act",msg)
        self.assertIn("2차 독립검토",msg)
        self.assertLess(len(msg),3900)
        self.assertFalse(context.capital_date_matches("December 10, 2026",context.CAPITAL_START))

    def test_supplement_stages_do_not_misclassify_prior_proposal(self):
        head="Federal Reserve Board requests comment on a proposal to update fixed-dollar asset thresholds"
        raw=("<html><title>"+head+"</title><h1>"+head+"</h1><p>December 02, 2026</p>"
             "<p>The Federal Reserve Board today requested comment on a proposal to update fixed-dollar asset thresholds in its regulations. The proposed rule would index such thresholds to inflation.</p></html>")
        e=context.capital_event(self.final_url,raw)
        self.assertEqual(e["stage"],"proposal")
        self.assertEqual(e["topics"],{"asset_threshold"})
        self.assertTrue(e["supplement"])
        self.assertIn("규제안·의견수렴",context.capital_message(e,e["topics"]))
        raw2=raw.replace("requests comment on a proposal to update","finalizes changes to").replace("requested comment on a proposal to update","finalized changes to")
        self.assertEqual(context.capital_event(self.final_url,raw2)["stage"],"final")

    def test_ffiec_camels_final_and_no_generic_crypto_or_ai_alert(self):
        url=context.FFIEC_ROOT+"/news/press-releases/2026/pr-12-02"
        title="Agencies finalize revisions to the Financial Institutions Rating System"
        raw=("<html><title>"+title+"</title><p>December 2, 2026</p>"
             "<p>The Federal Financial Institutions Examination Council finalized revisions to the uniform financial institutions rating system, commonly known as CAMELS. The changes address material financial risks.</p></html>")
        e=context.capital_event(url,raw)
        self.assertEqual(e["topics"],{"camels"})
        self.assertEqual(e["stage"],"final")
        self.assertIn(url,context.capital_message(e,e["topics"]))
        self.assertFalse(context.capital_extra_topics("AI developments at a university"))
        self.assertFalse(context.capital_extra_topics("stablecoin issuers and digital assets"))
        self.assertIsNone(context.capital_event(self.final_url,self.final_body.replace(
            "issues final rules on Basel III and G-SIB surcharge","announces an appointment").replace(
            "issued final rules implementing Basel III and revising the G-SIB capital surcharge","announced a staff appointment")))

    def test_supplement_same_document_is_idempotent_but_new_annual_cycle_allowed(self):
        import copy, hashlib
        journal={"version":1,"sent":{},"pending":{}}
        verified={"message_id":91,"recipient_verified":True,"recipient_id_hash":hashlib.sha256(b"-100").hexdigest()}
        def tx(change):
            return change(journal)[1]
        e={"stage":"annual_update","topics":{"stress"},"date":"2027-01-10","source":context.ROOT+"/newsevents/pressreleases/bcreg20270110a.htm",
           "supplement":True,"headline":"Stress test scenarios"}
        e2={**e,"date":"2028-01-10","source":context.ROOT+"/newsevents/pressreleases/bcreg20280110a.htm"}
        with (patch.object(context,"capital_remote",side_effect=lambda:("test",copy.deepcopy(journal))),
              patch.object(context,"capital_tx",side_effect=tx),
              patch.object(context,"capital_message",return_value="verified"),
              patch.object(context,"capital_recipient",return_value=-100),
              patch.object(context,"capital_send",return_value=verified) as send):
            self.assertTrue(context.capital_deliver(e))
            self.assertIsNone(context.capital_deliver(e))
            self.assertTrue(context.capital_deliver(e2))
            self.assertEqual(send.call_count,2)
            self.assertFalse(context.capital_covered(journal,"final"))
            self.assertFalse(journal["pending"])

    def test_december_10_broad_title_final_and_effective_date(self):
        # Fixture transcribed from the official publication; not a live fetch.
        url=context.CAPITAL_FINAL_SEED
        raw=("<html><title>Federal Reserve Board - Agencies issue final rules to modernize the regulatory capital framework</title>"
             "<h1>Agencies issue final rules to modernize the regulatory capital framework and maintain the strength of the banking system</h1>"
             "<p>December 10, 2026</p>"
             "<p>The federal bank regulatory agencies today finalized a rule to modernize the regulatory capital framework for banks of all sizes.</p>"
             "<p>The final rule improves the risk-based capital framework as well as implementing the final components of the Basel III standards.</p>"
             "<p>The Federal Reserve Board today issued a second final rule to improve the measurement of systemic risk used to determine the additional capital requirement for the largest and most complex bank holding companies.</p>"
             "<p>The rules will take effect on January 1, 2028, with transition periods for certain provisions.</p>"
             '<a href="/aboutthefed/boardmeetings/files/frn-gsib-20261210.pdf">G-SIB final rule</a></html>')
        e=context.capital_event(url,raw)
        self.assertEqual(e["stage"],"final")
        self.assertEqual(e["topics"],{"basel","gsib"})
        self.assertEqual(e["effective"],["January 1, 2028"])
        no_gsib=raw.replace('/aboutthefed/boardmeetings/files/frn-gsib-20261210.pdf','/other.pdf')
        self.assertEqual(context.capital_event(url,no_gsib)["topics"],{"basel"})
        future=raw.replace("issue final rules","request comment on proposals").replace("today finalized a rule","today proposed a rule")
        self.assertIsNone(context.capital_event(url,future))

    def test_numeric_package_fixture(self):
        from warsh_bank_capital_visual import parse_package
        base="Table 1 - Cumulative Change in Aggregate CET1 Capital Requirements Basel III GSIB surcharge revised standardized approach stress test Total "
        gsib=("ACTION: Final Rule. Table 8: Estimated GSIB Surcharges Applicable in 2026 "
              "Baseline 1.0% 2.7% 4.5% 0 235 — Final rule 1.0% 2.3% 4.3% 2 212 −10.0%. "
              "$23 billion (10 percent) reduction in the aggregate dollar amount of GSIB surcharges. "
              "1.2-to-1.6-percent increase in commercial and industrial lending by GSIBs. "
              "Surcharges will not be fully based on the revised rule and the amended FR Y-15 report until 2031. "
              "With regard to surcharges effective in 2027, the Board intends to take action, outside of this rulemaking, to cap the method 2 surcharges for GSIBs at their 2026 levels.")
        docs={"march":base+"-4.8% -5.2% -7.8%",
              "final":base+"-4.1% -5.2% -7.9% The final rules will take effect on January 1, 2028",
              "gsib":gsib,
              "cook":"requirements for the entire banking system are projected to decrease by more than five percent, or about $82 billion. The projected decline is 4.1 percent of their current CET1 requirements, or about $35 billion"}
        d=parse_package(docs)
        self.assertEqual((d["bp"],d["relief"],d["loans"],d["total"]),(40,23,[1.2,1.6],82))
        with self.assertRaises(RuntimeError):
            parse_package({**docs,"gsib":gsib.replace("$23 billion","$24 billion")})
        with self.assertRaises(RuntimeError):
            parse_package({**docs,"final":docs["final"].replace("2028","2027")})

    def test_cap_order_is_separate_followup_not_intention(self):
        raw=("<html><title>Federal Reserve Board issues orders to cap GSIB surcharges</title>"
             "<p>December 11, 2026</p><p>The Federal Reserve Board today issued orders to cap GSIB surcharges "
             "in 2027 at their 2026 levels. These orders apply to the transitional capital framework for the largest banks.</p></html>")
        url=context.ROOT+"/newsevents/pressreleases/bcreg20261211a.htm"
        e=context.capital_event(url,raw)
        self.assertEqual(e["topics"],{"gsib_transition"})
        self.assertTrue(e["supplement"])
        self.assertIsNone(context.capital_event(url,raw.replace("issues orders","intends to issue orders").replace("issued orders","intends to issue orders")))


if __name__ == "__main__":
    unittest.main()
