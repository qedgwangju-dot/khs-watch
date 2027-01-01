"""Regression suite: U.S. Treasury official end-of-day 30Y threshold alerts."""
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import treasury_30y_jpm_threshold_watch as watch  # noqa: E402
import treasury_positioning_watch as weekly  # noqa: E402


@pytest.fixture(autouse=True)
def no_live_context_in_offline_tests(monkeypatch,tmp_path):
    monkeypatch.setattr(watch,"collect_context",lambda *a:{})
    monkeypatch.setattr(watch,"OUT",tmp_path)

PNG_FIXTURE=b"\x89PNG\r\n\x1a\nmock"

def test_bp_exact_and_float_precision():
    assert watch.bp_from_percent("5.59") == 559
    assert watch.bp_from_percent(5.78) == 578
    assert watch.pct(515) == "5.15%"
    with pytest.raises(RuntimeError, match="precision"):
        watch.bp_from_percent("5.591")


def test_bootstrap_above_level_does_not_report_historical_breakout():
    start = watch.initial_state("2026-10-08", 560)
    assert start["armed_up"]["559"] is False
    again, events = watch.evaluate(start, "2026-10-08", 560, "2026-10-07", 567)
    assert not events
    assert again == start


def test_upward_5_59_breakout_once_and_same_day_dedupe():
    state = watch.initial_state("2026-10-06", 553)
    updated, events = watch.evaluate(state, "2026-10-07", 559, "2026-10-06", 553)
    assert events == [("상향", 559)]
    assert updated["armed_up"]["559"] is False
    same, duplicate = watch.evaluate(updated, "2026-10-07", 559, "2026-10-06", 553)
    assert same == updated
    assert not duplicate


def test_large_gap_crosses_multiple_upward_levels_in_one_message():
    state = watch.initial_state("2026-10-06", 553)
    _, events = watch.evaluate(state, "2026-10-07", 605, "2026-10-06", 553)
    assert events == [("상향", 559), ("상향", 578), ("상향", 600)]
    msg = watch.crossing_message(
        "2026-10-07", 605, "2026-10-06", 553, events, "https://home.treasury.gov/"
    )
    for level in ("5.59%", "5.78%", "6.00%"):
        assert level in msg
    assert "장중 실시간 돌파가 아닌 공식 일별 관측치" in msg


def test_downward_levels_and_missing_middle_threshold():
    state = watch.initial_state("2026-10-06", 528)
    _, events = watch.evaluate(state, "2026-10-07", 514, "2026-10-06", 528)
    assert events == [("하향", 525), ("하향", 515)]


def test_5_bp_rearm_blocks_noise():
    state = watch.initial_state("2026-10-01", 553)
    state, ev = watch.evaluate(state, "2026-10-02", 561, "2026-10-01", 553)
    assert ev == [("상향", 559)]
    state, _ = watch.evaluate(state, "2026-10-05", 556, "2026-10-02", 561)
    state, ev = watch.evaluate(state, "2026-10-06", 561, "2026-10-05", 556)
    assert not ev
    state, _ = watch.evaluate(state, "2026-10-07", 554, "2026-10-06", 561)
    assert state["armed_up"]["559"] is True
    state, ev = watch.evaluate(state, "2026-10-08", 560, "2026-10-07", 554)
    assert ev == [("상향", 559)]


def test_down_rearm_blocks_noisy_reentry():
    state = watch.initial_state("2026-10-01", 530)
    state, ev = watch.evaluate(state, "2026-10-02", 525, "2026-10-01", 530)
    assert ev == [("하향", 525)]
    state, _ = watch.evaluate(state, "2026-10-05", 528, "2026-10-02", 525)
    state, ev = watch.evaluate(state, "2026-10-06", 524, "2026-10-05", 528)
    assert ev == []
    state, _ = watch.evaluate(state, "2026-10-07", 530, "2026-10-06", 524)
    state, ev = watch.evaluate(state, "2026-10-08", 524, "2026-10-07", 530)
    assert ev == [("하향", 525)]


def test_official_date_regression_and_revision_fail_closed():
    state = watch.initial_state("2026-10-08", 560)
    with pytest.raises(RuntimeError, match="regressed"):
        watch.evaluate(state, "2026-10-07", 540, "2026-10-06", 550)
    with pytest.raises(RuntimeError, match="revised"):
        watch.evaluate(state, "2026-10-08", 561, "2026-10-07", 550)
    with pytest.raises(RuntimeError, match="gap/revision"):
        watch.evaluate(state, "2026-10-09", 540, "2026-10-07", 550)


def test_freshness_weekend_and_future_observation():
    import datetime as dt
    assert watch.days_since_business_date("2026-10-09", dt.date(2026, 10, 12)) == 1
    with pytest.raises(RuntimeError, match="future"):
        watch.days_since_business_date("2026-10-13", dt.date(2026, 10, 12))


def test_weekly_report_distinguishes_holding_above_from_fresh_crossing():
    assert "유지" in weekly.jpm_30y_signal(5.60)
    assert "신규 돌파 여부는" in weekly.jpm_30y_signal(5.60)


def test_bootstrap_does_not_send_or_replay_earlier_spike(tmp_path):
    data = [
        ("2026-10-06", 553),
        ("2026-10-07", 560),
        ("2026-10-08", 561),
    ]
    state_path = tmp_path / "state.json"
    with patch.object(watch, "STATE", state_path), \
         patch.object(watch, "fetch_official_observations", return_value=(data, "https://home.treasury.gov/")), \
         patch.object(watch, "send_telegram", side_effect=AssertionError("Unexpected send")):
        watch.main()
    payload = json.loads(state_path.read_text())
    assert payload["last_processed_date"] == "2026-10-08"
    assert payload["last_message_id"] is None


def test_missed_official_dates_replay_without_false_stale_alert(tmp_path):
    data = [
        ("2026-10-06", 553),
        ("2026-10-07", 560),
        ("2026-10-08", 561),
    ]
    state_path = tmp_path / "state.json"
    state_path.write_text(json.dumps(watch.initial_state("2026-10-06", 553)))
    with patch.object(watch, "STATE", state_path), \
         patch.object(watch, "fetch_official_observations", return_value=(data, "https://home.treasury.gov/")), \
         patch.object(watch, "send_telegram", side_effect=AssertionError("Should not replay old signal")):
        watch.main()
    st = json.loads(state_path.read_text())
    assert st["last_processed_date"] == "2026-10-08"
    assert st["armed_up"]["559"] is False
    assert st["last_message_id"] is None
    assert st["recovery_review"] == [{
        "date": "2026-10-07", "bp": 560, "previous_date": "2026-10-06",
        "previous_bp": 553, "direction_and_levels": [["상향", 559]],
        "status": "delivery_history_review_required",
    }]


def test_validation_never_sends_or_advances_delivery_state(tmp_path, monkeypatch):
    data = [("2026-10-07", 553), ("2026-10-08", 560)]
    state_path = tmp_path / "state.json"
    initial = watch.initial_state("2026-10-07", 553)
    state_path.write_text(json.dumps(initial))
    monkeypatch.setenv("TREASURY_30Y_VALIDATE_ONLY", "1")
    with patch.object(watch, "STATE", state_path), \
         patch.object(watch, "OUT", tmp_path), \
         patch.object(watch, "fetch_official_observations", return_value=(data, "https://home.treasury.gov/")), \
         patch.object(watch, "send_telegram", side_effect=AssertionError("Audit must not send")):
        watch.main()
    assert json.loads(state_path.read_text()) == initial
    assert (tmp_path / "treasury_30y_jpm_crossing_preview.txt").exists()


def test_send_failure_does_not_consume_event_and_retry_sends_once(tmp_path, monkeypatch):
    data = [("2026-10-07", 553), ("2026-10-08", 560)]
    state_path = tmp_path / "state.json"
    state_path.write_text(json.dumps(watch.initial_state("2026-10-07", 553)))
    monkeypatch.delenv("TREASURY_30Y_VALIDATE_ONLY", raising=False)
    with patch.object(watch, "STATE", state_path), \
         patch.object(watch, "OUT", tmp_path), \
         patch.object(watch, "fetch_official_observations", return_value=(data, "https://home.treasury.gov/")):
        with patch.object(watch, "send_telegram", side_effect=RuntimeError("telegram unavailable")):
            with pytest.raises(RuntimeError, match="telegram unavailable"):
                watch.main()
        assert json.loads(state_path.read_text())["last_processed_date"] == "2026-10-07"
        with patch.object(watch, "send_telegram", return_value=988) as sender:
            watch.main()
            watch.main()
            sender.assert_called_once()
    st = json.loads(state_path.read_text())
    assert st["last_processed_date"] == "2026-10-08"
    assert st["last_message_id"] == 988


def test_architecture_one_jpm30_sender_and_no_global_rate_duplicate():
    """One event owner prevents both same-level duplicate Telegram alerts
    and conflicting state-schema writes in the shared GitHub repository."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    workflows = root / ".github" / "workflows"
    dedicated = []
    for path in workflows.glob("*.yml"):
        content = path.read_text(encoding="utf-8")
        if (
            "treasury_30y_jpm_threshold_watch.py" in content
            and "\n  schedule:" in content
        ):
            dedicated.append(path.name)
    assert dedicated == ["treasury-30y-jpm-crossing.yml"], dedicated
    assert not (root / "scripts" / "treasury_30y_jpm_level_alert.py").exists()

    # The global rate dashboard can still display JPM technical levels,
    # but only the standalone Treasury crossing watcher can emit new JPM events.
    source = (root / "scripts" / "global_rates_watch.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    calls = [
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"eval_jpm30_up", "eval_jpm30_down"}
    ]
    assert calls == [], calls


def test_state_schema_guard_matches_saved_confirmed_baseline():
    """Reject stale second-watcher incompatible state formats."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    state_path = root / "data" / "treasury_30y_jpm_level_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert state["version"] == 1
    assert isinstance(state["last_processed_bp"], int)
    assert "last_processed_date" in state
    assert sorted(state["armed_up"]) == ["559", "578", "600"]
    assert sorted(state["armed_down"]) == ["515", "525"]
    assert "last_date" not in state and "last_rate" not in state


def test_ctd_warning_does_not_claim_actual_switch_from_six_percent():
    state=watch.initial_state("2026-10-08", 578)
    updated, events=watch.evaluate(state,"2026-10-09",600,"2026-10-08",578)
    assert events == [("상향",600)]
    msg=watch.crossing_message("2026-10-09",600,"2026-10-08",578,events,"https://home.treasury.gov/")
    assert "CTD" in msg and "자동 교체되는 것은 아닙니다" in msg
    assert "CTD 채권과 DV01" in msg and "확인 불가" in msg
    assert "CFTC 순숏 감소만으로" in msg
    assert "100계약은 80계약" in msg
    assert updated["last_processed_bp"] == 600


def test_ctd_message_also_applies_on_5_78_risk_entry():
    msg=watch.crossing_message("2026-10-09",578,"2026-10-08",570,[("상향",578)],"https://home.treasury.gov/")
    assert "CTD(최저비용 인도채권)" in msg
    assert "확인 불가" in msg
    assert watch.ROUTE=="khs8879887988798879_bot"


def test_validation_without_crossing_does_not_mutate_baseline(tmp_path, monkeypatch):
    data = [("2026-10-07", 533), ("2026-10-08", 531)]
    state_path = tmp_path / "state.json"
    initial = watch.initial_state("2026-10-07", 533)
    state_path.write_text(json.dumps(initial))
    monkeypatch.setenv("TREASURY_30Y_VALIDATE_ONLY", "1")
    with patch.object(watch, "STATE", state_path), \
         patch.object(watch, "fetch_official_observations", return_value=(data, "https://home.treasury.gov/")), \
         patch.object(watch, "send_telegram", side_effect=AssertionError("No send")):
        watch.main()
        assert json.loads(state_path.read_text()) == initial
        state_path.unlink()
        watch.main()
        assert not state_path.exists()


def test_unresolved_delivery_intent_blocks_retries(tmp_path):
    data = [("2026-10-07", 553), ("2026-10-08", 560)]
    state_path = tmp_path / "state.json"
    initial = watch.initial_state("2026-10-07", 553)
    initial["pending_delivery"] = {"date": "2026-10-08"}
    state_path.write_text(json.dumps(initial))
    with patch.object(watch, "STATE", state_path), \
         patch.object(watch, "fetch_official_observations", return_value=(data, "https://home.treasury.gov/")), \
         patch.object(watch, "send_telegram", side_effect=AssertionError("No duplicate send")):
        with pytest.raises(RuntimeError, match="Unresolved Telegram delivery intent"):
            watch.main()
    assert json.loads(state_path.read_text()) == initial


@pytest.mark.parametrize("configured_chat", ["1234", "@verified_test_chat"])
def test_delivery_response_checks_verified_numeric_chat(monkeypatch, configured_chat):
    import io
    from unittest.mock import Mock
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", configured_chat)
    def response(value):
        return io.BytesIO(json.dumps(value).encode())
    before = Mock()
    replies = [
        response({"ok": True, "result": {"username": watch.ROUTE}}),
        response({"ok": True, "result": {"id": 1234, "username": "verified_test_chat"}}),
        response({"ok": True, "result": {"message_id": 12, "chat": {"id": 1234}, "photo":[{"file_id":"mock"}]}}),
    ]
    with patch.object(watch.urllib.request, "urlopen", side_effect=replies) as request:
        assert watch.send_telegram("test", before_send=before,photo=PNG_FIXTURE) == 12
        before.assert_called_once()
        req=request.call_args.args[0]
        assert req.full_url.endswith("/sendPhoto")
        assert b'name="chat_id"\r\n\r\n1234' in req.data
        assert b'filename="treasury30y.png"' in req.data


def test_delivery_response_mismatch_or_timeout_leaves_intent_unconfirmed(monkeypatch):
    import io
    from unittest.mock import Mock
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1234")
    def response(value):
        return io.BytesIO(json.dumps(value).encode())
    for outcome in (
        response({"ok": True, "result": {"message_id": 12, "chat": {"id": 9999}, "photo":[{"file_id":"mock"}]}}),
        response({"ok": True, "result": {"message_id": 12, "chat": {"id": 1234}}}),
        TimeoutError("private URL must not be logged"),
    ):
        before = Mock()
        with patch.object(watch.urllib.request, "urlopen", side_effect=[
            response({"ok": True, "result": {"username": watch.ROUTE}}),
            response({"ok": True, "result": {"id": 1234}}),
            outcome,
        ]):
            with pytest.raises(RuntimeError, match="unconfirmed|unknown"):
                watch.send_telegram("test", before_send=before,photo=PNG_FIXTURE)
        before.assert_called_once()


def test_durable_intent_is_recorded_before_send_and_success_clears_it(tmp_path, monkeypatch):
    data = [("2026-10-07", 553), ("2026-10-08", 560)]
    state_path = tmp_path / "state.json"
    initial = watch.initial_state("2026-10-07", 553)
    state_path.write_text(json.dumps(initial))
    monkeypatch.setenv("TREASURY_30Y_DURABLE_SEND", "1")
    monkeypatch.delenv("TREASURY_30Y_VALIDATE_ONLY", raising=False)

    def record(state, event):
        assert state["last_processed_date"] == "2026-10-07"
        watch.save_state(dict(state, pending_delivery=event))

    def deliver(report, before_send=None, *, photo=None):
        assert photo.startswith(b"\x89PNG")
        before_send()
        assert json.loads(state_path.read_text())["pending_delivery"]["date"] == "2026-10-08"
        return 12

    with patch.object(watch, "STATE", state_path), \
         patch.object(watch, "OUT", tmp_path), \
         patch.object(watch, "fetch_official_observations", return_value=(data, "https://home.treasury.gov/")), \
         patch.object(watch, "persist_delivery_intent", side_effect=record), \
         patch.object(watch, "send_telegram", side_effect=deliver) as sender:
        watch.main()
        watch.main()
        sender.assert_called_once()
    saved = json.loads(state_path.read_text())
    assert saved["last_processed_date"] == "2026-10-08"
    assert saved["last_message_id"] == 12
    assert saved["last_delivery_format"] == "photo" and saved["last_photo_verified"] is True
    assert "pending_delivery" not in saved


@pytest.mark.parametrize("history,events,context",[
    ([("2026-12-30",547),("2026-12-31",559)],[("상향",559)],{"nominal":[[483,506,547],[498,521,559]],"real30":[331,340]}),
    ([("2026-12-30",528),("2026-12-31",514)],[("하향",525),("하향",515)],{"nominal":[[483,506,528],[478,492,514]],"real30":[331,325]}),
    ([("2026-12-30",553),("2026-12-31",605)],[("상향",559),("상향",578),("상향",600)],{}),
])
def test_png_actual_and_scenarios(history,events,context):
    import io
    from PIL import Image
    from treasury_30y_jpm_chart import render_png
    png=render_png(history,events,context)
    im=Image.open(io.BytesIO(png))
    assert im.size==(1200,1780)
    im.verify()
    assert len(png)>10000
    (prev,p),(date,v)=history
    caption=watch.photo_caption(date,v,prev,p,events,"https://home.treasury.gov/",context)
    assert f"{v-p:+d}bp" in caption
    assert "자동 교체 기준 아님" in caption and "100계약→80계약" in caption
    if "real30" in context and v==559:
        assert "명목 +12bp = 실질 +9bp + 물가 보상 +3bp" in caption
        assert "30년−2년 +64→+61bp" in caption
    if not context:
        assert "미확인" in caption


def test_bad_context_and_photo_never_sent(monkeypatch):
    from treasury_30y_jpm_chart import render_png
    with pytest.raises(ValueError,match="context mismatch"):
        render_png([("2026-12-30",547),("2026-12-31",559)],[("상향",559)],{"nominal":[[483,506,548],[498,521,559]]})
    with patch.object(watch.urllib.request,"urlopen",side_effect=AssertionError("No attempted send")):
        with pytest.raises(RuntimeError,match="Valid PNG required"):
            watch.send_telegram("test")


def test_repeated_actual_crossing_preview_no_resend(tmp_path,monkeypatch):
    initial=watch.initial_state("2026-12-31",559)
    initial["last_sent_event"]={"date":"2026-12-31","direction_and_levels":[["상향",559]]}
    initial["last_message_id"]=99
    state=tmp_path/"state.json"; state.write_text(json.dumps(initial))
    monkeypatch.setenv("TREASURY_30Y_VALIDATE_ONLY","1")
    with patch.object(watch,"STATE",state),patch.object(watch,"OUT",tmp_path), \
         patch.object(watch,"fetch_official_observations",return_value=([("2026-12-30",547),("2026-12-31",559)],"https://home.treasury.gov/")), \
         patch.object(watch,"send_telegram",side_effect=AssertionError("No repeat")):
        watch.main()
    assert json.loads(state.read_text())==initial
    assert (tmp_path/"treasury_30y_jpm_crossing.png").is_file()
