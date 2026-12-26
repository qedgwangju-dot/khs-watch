import contextlib
import datetime as dt
import json
import pathlib
import ssl
import sys
import tempfile
import unittest
import urllib.error
from email.utils import format_datetime
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import optogenetics_translation_watch as mod


class MapLightSourceHealthTest(unittest.TestCase):

    def test_independent_lane_partial_coverage_preserves_old_maplight_and_receipt(self):
        import bio_optogenetics_runner as lane
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            root = pathlib.Path(tmp)
            for name, path in (("OUT", root / "out"), ("STATE", root / "state.json"),
                               ("HEALTH", root / "health.json"), ("PENDING", root / "out/pending.json"),
                               ("ALERT", root / "out/alert.md"), ("PROOF", root / "out/proof.json")):
                stack.enter_context(patch.object(lane, name, path))
            old = {"initialized": True, "seen_event_keys": ["old"],
                   "maplight_trial_snapshots": {"trial": {}}, "maplight_seen_milestone_keys": ["old-map"],
                   "maplight_last_successful_check_kst": "2026-12-18T00:09:59+09:00"}
            lane.write_object(lane.STATE, old)
            def collect(cmd, timeout=240):
                stamp = dt.datetime.now(lane.base.KST).isoformat(timespec="seconds")
                lane.write_object(lane.PENDING, dict(old, last_checked_kst=stamp, maplight_health_ok=False,
                                                     source_errors=["source unavailable"], maplight_source_errors=["HTTP 403"]))
                return 0, "fixture"
            stack.enter_context(patch.object(lane.base, "run", side_effect=collect))
            route = stack.enter_context(patch.object(lane.base, "verify_route", side_effect=AssertionError("no report to send")))
            self.assertEqual(lane.main(), 2)
            route.assert_not_called()
            health = lane.read_object(lane.HEALTH)
            self.assertEqual(health["source_status"], "partial")
            self.assertEqual(health["execution_status"], "completed")
            self.assertEqual(health["delivery_status"], "not_needed")
            self.assertTrue(health["checkpoint_written"])
            self.assertEqual(lane.read_object(lane.STATE)["maplight_trial_snapshots"], old["maplight_trial_snapshots"])

    def test_independent_lane_ambiguous_receipt_never_promotes_new_events(self):
        import hashlib
        import os
        import bio_optogenetics_runner as lane
        for valid in (False, True):
            with self.subTest(valid=valid), tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
                root = pathlib.Path(tmp)
                for name, path in (("OUT", root / "out"), ("STATE", root / "state.json"),
                                   ("HEALTH", root / "health.json"), ("PENDING", root / "out/pending.json"),
                                   ("ALERT", root / "out/alert.md"), ("PROOF", root / "out/proof.json")):
                    stack.enter_context(patch.object(lane, name, path))
                old = {"initialized": True, "seen_event_keys": ["old"]}
                lane.write_object(lane.STATE, old)
                def run(cmd, timeout=240):
                    if "scripts/optogenetics_translation_watch.py" in cmd:
                        stamp = dt.datetime.now(lane.base.KST).isoformat(timespec="seconds")
                        report = "새 공식 임상 변화"
                        lane.ALERT.write_text(report)
                        reservation = {"status": "delivery_unconfirmed", "run_id": os.getenv("GITHUB_RUN_ID", ""),
                                       "report_digest": hashlib.sha256(report.encode()).hexdigest()[:24]}
                        lane.write_object(lane.STATE, dict(old, optogenetics_delivery_pending=reservation))
                        lane.write_object(lane.PENDING, dict(old, seen_event_keys=["old", "new"],
                                                             last_checked_kst=stamp, maplight_health_ok=True,
                                                             source_errors=[], maplight_source_errors=[]))
                        return 0, "collected"
                    return (0, "telegram_delivery_confirmed=true chat_verified=true message_ids=[31]") if valid else (1, "delivery unconfirmed")
                stack.enter_context(patch.object(lane.base, "run", side_effect=run))
                stack.enter_context(patch.object(lane.base, "verify_route", return_value=("offline", "123", "test")))
                self.assertEqual(lane.main(), 0 if valid else 1)
                saved = lane.read_object(lane.STATE)
                self.assertEqual(saved["seen_event_keys"], ["old", "new"] if valid else ["old"])
                self.assertEqual(lane.read_object(lane.HEALTH)["delivery_status"], "confirmed" if valid else "unconfirmed")
                self.assertEqual("optogenetics_delivery_pending" in saved, not valid)


    def test_rv001_falls_back_to_official_government_portal_without_guessing_date(self):
        original = "<html>Trial ID jRCT2033240611 RV-001 Restore Vision Inc. Recruitment status Recruiting Target sample size 45</html>"
        blocked = urllib.error.HTTPError(mod.JRCT_RV001, 403, "fixture", {}, None)
        with patch.object(mod, "fetch_text", side_effect=[blocked, original]) as fetch:
            snap = mod.rv001_registry_snapshot()
        self.assertEqual(snap["status"], "Recruiting")
        self.assertEqual(snap["target_sample_size"], 45)
        self.assertEqual(snap["registry_source"], mod.JRCT_RV001_PORTAL)
        self.assertFalse(snap["last_modified_verified"])
        self.assertEqual(fetch.call_count, 2)
        with self.assertRaises(ValueError):
            mod.parse_rv001_registry(original.replace("Recruitment status Recruiting", "Help: Recruiting"), mod.JRCT_RV001_PORTAL)
        with self.assertRaises(ValueError):
            mod.parse_rv001_registry(original.replace("jRCT2033240611", "jRCT2033240612"), mod.JRCT_RV001_PORTAL)

    def test_historical_issuer_dates_are_not_new_source_failures(self):
        url = "https://www.augeluxtherapeutics.com/en/news/press/2026-05-14-asgct-2026-clinical-translation/"
        self.assertEqual(mod.url_publication_day(url), "2026-05-14")
        self.assertEqual(mod.url_publication_day("https://example.com/news/press/2026-05-14-article/"), "")
        title = "Restore Vision Announces First-in-Human Clinical Interim Results for RV-001"
        body = "May. 01 2026 " + title + " " + ("This clinical article reports the original trial results. " * 3)
        day, _ = mod.press_detail_fields(body, "https://restore-vis.com/en/news/3241674.html", title)
        self.assertEqual(day, "2026-05-01")
        self.assertFalse(mod.fresh_publication(day, dt.date(2026, 12, 27)))
        with self.assertRaises(ValueError):
            mod.press_detail_fields('<meta property="article:published_time" content="2026-12-26">' + body,
                                    "https://restore-vis.com/en/news/3241674.html", title)

    def error(self, code, headers=None):
        return urllib.error.HTTPError(mod.MAPLIGHT_RSS, code, "fixture", headers or {}, None)

    def test_403_is_classified_and_never_retried(self):
        with patch.object(mod, "fetch_text", side_effect=self.error(403)) as fetch, patch.object(mod.time, "sleep") as sleep:
            with self.assertRaisesRegex(mod.MapLightFetchError, "status=403 retryable=false attempts=1"):
                mod.fetch_maplight_rss()
        fetch.assert_called_once_with(mod.MAPLIGHT_RSS, timeout=35)
        sleep.assert_not_called()

    def test_transient_503_recovers_without_changing_source(self):
        with patch.object(mod, "fetch_text", side_effect=[self.error(503), "<rss/>"]) as fetch, patch.object(mod.time, "sleep") as sleep:
            self.assertEqual(mod.fetch_maplight_rss(), "<rss/>")
        self.assertEqual(fetch.call_count, 2)
        self.assertTrue(all(c.args == (mod.MAPLIGHT_RSS,) for c in fetch.call_args_list))
        sleep.assert_called_once_with(1.0)

    def test_exhaustion_is_bounded_and_preserves_status(self):
        with patch.object(mod, "fetch_text", side_effect=self.error(502)) as fetch, patch.object(mod.time, "sleep") as sleep:
            with self.assertRaisesRegex(mod.MapLightFetchError, "status=502 retryable=true attempts=3"):
                mod.fetch_maplight_rss()
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_retry_after_is_honored_not_capped_earlier(self):
        with patch.object(mod, "fetch_text", side_effect=[self.error(429, {"Retry-After": "10"}), "ok"]), patch.object(mod.time, "sleep") as sleep:
            self.assertEqual(mod.fetch_maplight_rss(), "ok")
        sleep.assert_called_once_with(10.0)
        for header in ("120", "invalid", format_datetime(dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10))):
            with self.subTest(header=header), patch.object(mod, "fetch_text", side_effect=self.error(429, {"Retry-After": header})) as fetch, patch.object(mod.time, "sleep") as sleep:
                with self.assertRaises(mod.MapLightFetchError):
                    mod.fetch_maplight_rss()
                self.assertEqual(fetch.call_count, 1)
                sleep.assert_not_called()

    def test_timeout_retries_but_tls_certificate_failure_does_not(self):
        with patch.object(mod, "fetch_text", side_effect=[TimeoutError(), "ok"]), patch.object(mod.time, "sleep"):
            self.assertEqual(mod.fetch_maplight_rss(), "ok")
        error = urllib.error.URLError(ssl.SSLCertVerificationError("fixture"))
        with patch.object(mod, "fetch_text", side_effect=error) as fetch, patch.object(mod.time, "sleep") as sleep:
            with self.assertRaisesRegex(mod.MapLightFetchError, "SSLCertVerificationError"):
                mod.fetch_maplight_rss()
            self.assertEqual(fetch.call_count, 1)
            sleep.assert_not_called()

    def test_xml_parse_failure_is_not_retried_or_treated_as_success(self):
        with patch.object(mod, "fetch_text", return_value="not XML") as fetch, patch.object(mod.time, "sleep") as sleep:
            with self.assertRaises(mod.ET.ParseError):
                mod.validate_maplight_bridge_and_events()
        self.assertEqual(fetch.call_count, 1)
        sleep.assert_not_called()

    def test_discovery_rejects_malformed_or_paginated_payload(self):
        for value in ({}, {"studies": None}, {"studies": [] , "nextPageToken": "more"}, {"studies": [{}]}):
            with self.subTest(value=value), patch.object(mod, "fetch_json", return_value=value):
                with self.assertRaises(ValueError):
                    mod.discover_maplight_trials()

    def test_corrupt_or_truncated_existing_state_is_not_an_initial_baseline(self):
        for payload in ("{truncated", "{}", json.dumps({"initialized": True, "seen_event_keys": []})):
            with tempfile.TemporaryDirectory() as directory:
                state = pathlib.Path(directory) / "state.json"
                state.write_text(payload)
                with patch.object(mod, "STATE", state):
                    with self.assertRaisesRegex(RuntimeError, "refusing rebaseline"):
                        mod.load_state()
                self.assertEqual(state.read_text(), payload)

    def test_failed_source_preserves_all_maplight_baselines_and_checkpoint(self):
        real_discovery = mod.discover_maplight_trials
        with tempfile.TemporaryDirectory() as directory, contextlib.ExitStack() as stack:
            root = pathlib.Path(directory)
            (root / "out").mkdir()
            (root / "data").mkdir()
            old = {
                "initialized": True, "source_version": 9, "seen_event_keys": [],
                "maplight_track_version": 2,
                "maplight_seen_milestone_keys": ["existing-milestone", "maplight|ml007|vista-results"],
                "maplight_trial_snapshots": {"NCT-maplight": {"overall_status": "RECRUITING"}},
                "maplight_last_successful_check_kst": "2026-10-10T09:00:00+09:00",
                "trial_snapshots": {nct: {} for nct in mod.TRIALS},
            }
            state = root / "data/state.json"
            state.write_text(json.dumps(old))
            for name, value in {"ROOT": root, "STATE": state, "PENDING": root / "out/pending.json", "ALERT": root / "out/alert.md", "STATUS": root / "out/status.md"}.items():
                stack.enter_context(patch.object(mod, name, value))
            stack.enter_context(patch.object(mod.urllib.request, "urlopen", side_effect=AssertionError("network prohibited")))
            stack.enter_context(patch.object(mod, "validate_nobel", return_value=True))
            stack.enter_context(patch.object(mod, "validate_maplight_bridge_and_events", side_effect=self.error(403)))
            stack.enter_context(patch.object(mod, "meaningful_press_links", return_value=[]))
            stack.enter_context(patch.object(mod, "meaningful_google_official_links", return_value=[]))
            stack.enter_context(patch.object(mod, "trial_snapshot", side_effect=lambda nct: (nct, {})))
            stack.enter_context(patch.object(mod, "rv001_registry_snapshot", return_value={}))
            stack.enter_context(patch.object(mod, "discover_maplight_trials", return_value=[{"nct": "NEW", "program": "ML-007C-MA", "snapshot": {}}]))
            stack.enter_context(patch.object(mod, "discover_nonretinal_trials", return_value=[]))
            self.assertEqual(mod.main(), 0)
            pending = json.loads(mod.PENDING.read_text())
            for key in ("maplight_track_version", "maplight_seen_milestone_keys", "maplight_trial_snapshots", "maplight_last_successful_check_kst"):
                self.assertEqual(pending[key], old[key], key)
            self.assertFalse(pending["maplight_health_ok"])
            self.assertFalse(mod.ALERT.exists())
            self.assertEqual(json.loads(state.read_text()), old)
            self.assertIn("status=403", mod.STATUS.read_text())
            # Healthy RSS must not rescue a malformed/empty trial discovery.
            for payload in ({}, {"studies": []}):
                with patch.object(mod, "validate_maplight_bridge_and_events", return_value=(True, [])), patch.object(mod, "discover_maplight_trials", side_effect=real_discovery), patch.object(mod, "fetch_json", return_value=payload):
                    self.assertEqual(mod.main(), 0)
                pending = json.loads(mod.PENDING.read_text())
                self.assertFalse(pending["maplight_health_ok"])
                for key in ("maplight_track_version", "maplight_seen_milestone_keys", "maplight_trial_snapshots", "maplight_last_successful_check_kst"):
                    self.assertEqual(pending[key], old[key], key)
                self.assertFalse(mod.ALERT.exists())


    def test_maplight_official_html_fallback_after_403_is_complete_and_verifiable(self):
        titles = [
            "MapLight Therapeutics Celebrates Co-Founder Dr. Karl Deisseroth on Receipt of 2026 Nobel Prize",
            "MapLight Therapeutics Announces Positive Topline Results from Phase 2 ZEPHYR Trial of ML-007C-MA",
            "MapLight Announces Topline Results from Phase 2 IRIS Study for ML-004",
        ]
        urls = [mod.MAPLIGHT_NEWS.replace("/news-events/news-releases", "/news-releases/news-release-details/") + f"fixture-{i}" for i in range(3)]
        def index(first, last, total):
            entries = "".join(f'<a href="{urls[i]}">{titles[i]}</a>' for i in range(first - 1, last))
            return f"<html><p>Displaying {first} - {last} of {total}</p>{entries}</html>"
        bodies = [
            "Karl Deisseroth co-founded MapLight; the Nobel Prize recognized optogenetics and circuit mapping, foundational to the company's circuit-based drug discovery research. The research helps discover therapies.",
            "ML-007C-MA ZEPHYR trial reported positive topline results and met its primary endpoint in schizophrenia. The reported Phase 2 clinical efficacy and safety results will support the next registrational development step.",
            "The ML-004 IRIS Phase 2 trial did not meet its primary endpoint in social communication. The company is considering further development options after the trial results and safety assessment.",
        ]
        pages = {
            mod.MAPLIGHT_NEWS: index(1, 2, 3),
            mod.MAPLIGHT_NEWS + "?page=1": index(3, 3, 3),
            **{u: f"<main><h1>{t}</h1><p>{b}</p></main>" for u, t, b in zip(urls, titles, bodies)},
        }
        def fetch(url, timeout=25):
            return pages[url]
        with patch.object(mod, "fetch_maplight_rss", side_effect=mod.MapLightFetchError("HTTPError status=403 retryable=false")), patch.object(mod, "fetch_text", side_effect=fetch) as mocked:
            bridge, events = mod.validate_maplight_bridge_and_events()
        self.assertTrue(bridge)
        self.assertEqual(len(events), 2)
        self.assertTrue(all(e["source"] == "MapLight Therapeutics 공식 보도자료" for e in events))
        self.assertEqual({e["url"] for e in events}, set(urls[1:]))
        self.assertTrue(any("zephyr-phase2-positive" in e["milestone_keys"][0] for e in events))
        self.assertGreaterEqual(mocked.call_count, 5)

    def test_maplight_official_html_incomplete_pagination_never_passes(self):
        title = "MapLight Therapeutics Reports Significant Clinical Results in its 2026 Trial"
        url = "https://ir.maplightrx.com/news-releases/news-release-details/one"
        index = f'<html><p>Displaying 1 - 1 of 2</p><a href="{url}">{title}</a></html>'
        with patch.object(mod, "fetch_text", return_value=index):
            with self.assertRaisesRegex(mod.MapLightFetchError, "pagination"):
                mod.fetch_maplight_official_html_as_rss()

    def test_maplight_official_html_failure_identifies_both_blocked_sources(self):
        blocked = mod.MapLightFetchError("HTTPError status=403 retryable=false")
        with patch.object(mod, "fetch_maplight_rss", side_effect=blocked), patch.object(
            mod, "fetch_maplight_official_html_as_rss", side_effect=self.error(403)
        ):
            with self.assertRaisesRegex(mod.MapLightFetchError, "official newsroom fallback: HTTPError status=403"):
                mod.validate_maplight_bridge_and_events()

    def test_maplight_future_plans_are_not_completed_clinical_or_signed_deals(self):
        planned = (
            "ML-007C-MA ZEPHYR completed enrollment. VISTA enrollment remains ongoing; "
            "the company plans to meet FDA at an End-of-Phase 2 meeting. "
            "ZEPHYR-2 is planned to begin in 2028. "
            "ML-004 may seek potential strategic collaborations in the future."
        )
        keys = mod.maplight_milestone_keys("MapLight Therapeutics reports clinical plan", planned)
        for forbidden in ("fda-eop2-completed", "zephyr2-started", "vista-enrollment-complete", "partnering"):
            self.assertFalse(any(forbidden in key for key in keys), forbidden)
        actual = (
            "MapLight Therapeutics held its End-of-Phase 2 meeting. "
            "VISTA completed enrollment after the final patient was enrolled. "
            "ZEPHYR-2 initiated enrollment with its first patient dosed. "
            "MapLight entered into a strategic collaboration for ML-004."
        )
        keys = mod.maplight_milestone_keys("MapLight Therapeutics reports ML-007C-MA and ML-004 update", actual)
        for required in ("fda-eop2-completed", "zephyr2-started", "vista-enrollment-complete", "partnering"):
            self.assertTrue(any(required in key for key in keys), required)


if __name__ == "__main__":
    unittest.main()
