#!/usr/bin/env python3
"""Run the existing Warsh safety suite once; quarantine only known failing scopes.

Never skip tests or turn a failed check into a successful workflow. A new or
unclassifiable failed test and a suite-load error are reported separately and
fail closed. The output is per-run only, not a delivery/deduplication journal.
"""
import argparse
import importlib
import json
from pathlib import Path
import tempfile
import unittest

PATH = "scripts/warsh_policy_path_watch_v4.py"
BALANCE = "scripts/warsh_balance_sheet_watch_v2.py"
SEP = "scripts/warsh_sep_path_watch_v2.py"
ENERGY = "scripts/warsh_energy_shock_watch.py"
POST_IB = "scripts/warsh_post_fomc_ib_reaction_watch.py"
GARTNER = "scripts/warsh_ai_taskforce_watch_v2.py"
EVENT = "scripts/warsh_fomc_event_watch_v4.py"
PRESS = "scripts/warsh_press_conference_watch_v3.py"
REACTION = "scripts/warsh_reaction_watch_v4.py"
MINUTES = "scripts/warsh_fomc_minutes_watch.py"
INFLATION = "scripts/warsh_inflation_market_watch.py"
INTERNAL = "scripts/market_internal_strength_watch.py"
MARKET_GUARD = {SEP, ENERGY, POST_IB}
# Test IDs are mapped explicitly. Never infer the affected scope from a log's
# prose, and never treat an unknown test failure as harmless.
METHOD_GROUPS = [
    ({PATH}, """
        test_network_failure_is_bounded
        test_futures_are_not_mislabeled_as_official_fedwatch_probabilities
        test_old_effr_must_not_generate_new_signal
        test_implausible_month_end_extrapolation_fails_closed
        test_initial_market_outage_preserves_safe_state
        test_existing_stale_market_payload_is_quarantined
        test_official_cme_ftp_csv_parser_requires_settlement_header
        test_effr_outside_official_target_range_is_rejected
        test_missing_year_end_contract_never_becomes_year_end_forecast
        test_cme_outage_does_not_retry_many_contract_dates
        test_cme_csv_fallback_checks_prior_business_dates_within_bound
        test_cme_unpublished_today_tries_prior_settlement
        test_previous_year_sep_never_matches_next_year_futures
        test_legacy_alerted_outage_without_timestamp_does_not_duplicate_immediately
        test_source_failure_warning_is_throttled_72_hours
        test_missing_probability_api_fails_closed_without_scraping_or_guessing
        test_probability_api_failure_does_not_promote_public_settlement_to_fedwatch
        test_official_api_probability_is_from_target_ranges_not_avg_price
        test_official_api_rejects_stale_future_and_duplicate_odds
        test_official_api_path_uses_auth_and_official_forecast_payload
        test_settlement_fallback_message_never_calls_expected_rate_a_probability
        test_oauth_request_requires_client_credentials_without_printing_password
        test_cme_source_health_message_never_mislabels_public_archive_as_discontinued
        test_api_entitlement_notice_only_once_and_state_streak_is_bounded
        test_newer_repo_delivery_blocks_repeated_source_warning
        test_unverifiable_git_state_fails_closed
    """),
    ({BALANCE}, """
        test_balance_sheet_composition_is_not_automatic_qt
        test_balance_sheet_same_date_rerun_keeps_previous_week_reference
        test_missing_weekly_reserve_change_cannot_trigger_weekly_qt
        test_operational_instructions_not_navigation_control_qt
        test_ambiguous_qt_wording_never_means_qt_is_confirmed
    """),
    (MARKET_GUARD, """
        test_stale_market_state_is_rejected_for_ib_and_sep
        test_valid_market_state_can_be_used_by_ib
        test_recovery_requires_new_validated_timestamp_and_trade_date
        test_percent_and_basis_points_are_never_the_same_unit
        test_third_party_source_can_never_be_fresh_market_state
        test_settlement_only_state_rejects_embedded_probability
    """),
    ({PATH} | MARKET_GUARD, "test_official_api_scope_is_explicitly_validated_before_market_recovery"),
    ({GARTNER}, "test_gartner_official_archive_is_used_before_rss test_gartner_source_failure_suppresses_reposting"),
]
METHOD_SCOPES = {}
for paths, methods in METHOD_GROUPS:
    for method in methods.split():
        if method in METHOD_SCOPES:
            raise RuntimeError("duplicate regression scope: " + method)
        METHOD_SCOPES[method] = paths
CLASS_SCOPES = {
    "WarshBalanceAddendumRegressionTests": {PRESS},
    "WarshKoreaQAFollowupTests": {PRESS},
    "WarshBalanceDeliveryReceiptTests": {BALANCE},
    "MarketInternalFinalCloseStaggerTests": {INTERNAL},
    "WarshFOMCCalendarSectionRegressionTests": {REACTION, EVENT},
    "WarshFOMCPreDecisionCaptureTests": {EVENT},
    "WarshFOMCHeadlineAndProjectionSafetyTests": {EVENT},
    "WarshPressConferenceTranscriptLinkTests": {PRESS},
    "WarshFOMCOfficialClockRegressionTests": {EVENT},
    "WarshInflationMissingBaselineTests": {INFLATION},
}
OCTOBER_PRESS = {
    "test_october_structural_supplement_requires_official_and_reports",
    "test_existing_press_and_structural_delivery_are_not_repeated",
    "test_rss_classification_churn_does_not_resend_press_release",
}
OCTOBER_EVENT = {
    "test_october_vote_and_full_dissent_names_from_official_statement",
    "test_old_meeting_followup_market_is_scrubbed_without_new_alert",
    "test_pre_event_market_capture_requires_fresh_quote",
    "test_2y_down_10y_up_is_not_mislabeled_as_easing",
    "test_fomc_telegram_receipt_must_match_numeric_chat",
}
COMPILE_SCOPES = {
    "scripts/warsh_policy_source_guard.py": MARKET_GUARD,
    "scripts/warsh_policy_state_sync.py": {PATH},
    "scripts/warsh_cme_fedwatch_api.py": {PATH},
    "scripts/warsh_policy_path_watch_v3.py": {PATH},
    PATH: {PATH},
    EVENT: {EVENT},
    "scripts/warsh_fomc_persistence_watch.py": {EVENT},
    MINUTES: {MINUTES},
    PRESS: {PRESS},
}


def scope(test_id):
    fields = test_id.split(".")
    if len(fields) < 3:
        return None
    cls, method = fields[-2:]
    if cls == "WarshSafetyTests":
        return METHOD_SCOPES.get(method)
    if cls == "WarshOctoberFOMCRegressionTests":
        if method in OCTOBER_PRESS:
            return {PRESS}
        if method in OCTOBER_EVENT:
            return {EVENT}
        return None
    return CLASS_SCOPES.get(cls)


def classify(failed_ids, compile_failures=()):
    blocked, unknown = set(), []
    for test_id in failed_ids:
        paths = scope(test_id)
        if paths is None:
            unknown.append(test_id)
        else:
            blocked.update(paths)
    for path in compile_failures:
        paths = COMPILE_SCOPES.get(path)
        if paths is None:
            unknown.append(path)
        else:
            blocked.update(paths)
    return sorted(blocked), sorted(unknown)


def self_test():
    bank = "scripts/warsh_fed_board_context_watch.py"
    # The actual Dec 11 failing test must only hold its owning watcher.
    blocked, unknown = classify([
        "test_warsh_policy_safety.WarshKoreaQAFollowupTests.test_korea_sent_once_and_previous_receipts_preserved"])
    assert blocked == [PRESS] and not unknown and bank not in blocked
    b,u=classify(["test_warsh_policy_safety.WarshSafetyTests.test_old_effr_must_not_generate_new_signal"])
    assert b == [PATH] and not u
    b,u=classify(["test_warsh_policy_safety.WarshSafetyTests.test_stale_market_state_is_rejected_for_ib_and_sep"])
    assert set(b) == MARKET_GUARD and not u
    b,u=classify([], ["scripts/warsh_policy_state_sync.py"])
    assert b == [PATH] and not u
    b,u=classify(["test_warsh_policy_safety.FutureTests.test_unclassified_failure"])
    assert u and not b
    b,u=classify(["unittest.loader._FailedTest.test_warsh_policy_safety"])
    assert u
    assert not classify([])[0]
    print("warsh_gate_self_test=passed", flush=True)


def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


def write_result(path, data):
    path = Path(path)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=True)
        f.write("\n")
        temp = Path(f.name)
    temp.replace(path)


def run(path):
    import py_compile
    self_test()
    # Retain every old compile check; quarantine affected consumers instead of
    # allowing one unrelated module's syntax error to abort all monitoring.
    compile_failures = []
    for source in COMPILE_SCOPES:
        try:
            py_compile.compile(source, doraise=True)
        except Exception as exc:
            compile_failures.append(source)
            print("::error::Warsh dependency compile failed: " + source + " (" + type(exc).__name__ + ")", flush=True)
    loader = unittest.TestLoader()
    module = importlib.import_module("test_warsh_policy_safety")
    suite = loader.loadTestsFromModule(module)
    ids = [t.id() for t in flatten(suite)]
    if not ids or loader.errors or len(ids) != len(set(ids)):
        raise RuntimeError("Warsh safety suite missing or invalid")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    failed = [t.id() for t,_ in result.failures + result.errors]
    failed += [t.id() for t in result.unexpectedSuccesses]
    blocked, unknown = classify(failed, compile_failures)
    if result.testsRun != len(ids):
        unknown.append("incomplete_safety_suite")
    if result.skipped:
        # These tests were not exercised; do not promote a skip to a pass.
        skipped = [t.id() for t,_ in result.skipped]
        b,u=classify(skipped)
        blocked = sorted(set(blocked) | set(b))
        unknown += u
    data = {"version":1,"tests_expected":len(ids),"tests_run":result.testsRun,
            "failed":failed,"compile_failures":compile_failures,
            "skipped":[t.id() for t,_ in result.skipped],
            "blocked":blocked,"unknown":sorted(set(unknown)),
            "failed_gate":bool(failed or compile_failures or result.skipped or unknown)}
    write_result(path,data)
    print(json.dumps({"warsh_safety_gate":data},ensure_ascii=False),flush=True)
    return 2 if unknown else 1 if data["failed_gate"] else 0


def check(path, watcher):
    data=json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("version") != 1 or not isinstance(data.get("blocked"),list) or not isinstance(data.get("unknown"),list):
        return 2
    if data["unknown"]:
        return 2
    return 1 if watcher in data["blocked"] else 0


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--output")
    p.add_argument("--check", nargs=2, metavar=("RESULT", "WATCHER"))
    p.add_argument("--self-test", action="store_true")
    a=p.parse_args()
    if a.self_test:
        self_test()
    elif a.check:
        raise SystemExit(check(*a.check))
    elif a.output:
        raise SystemExit(run(a.output))
    else:
        p.error("select --output, --check or --self-test")
