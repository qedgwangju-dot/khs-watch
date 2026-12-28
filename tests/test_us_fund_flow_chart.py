"""Offline chart, source parity and duplicate-safe Telegram receipt tests."""
from datetime import date
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont
import us_fund_flow_chart as chart
import us_fund_flow_chart_delivery as delivery


def sample():
    fp = "a" * 64
    jpm_fp = "b" * 64
    fed_fp = "c" * 64
    horizons = {"m1": {"value_bn": 87.983}, "m3": {"value_bn": None}}
    status = ("- ICI combined | November 24, 2026 | " + fp[:12]
              + "\n- JPMorganChase Institute household_withdrawals | February-April 2026 | " + jpm_fp[:12]
              + "\n- Federal Reserve Z.1 household_balance_sheet | 2026:Q3 | " + fed_fp[:12]
              + "\n- USD/KRW: 1324.7 (20261202)\n").encode()
    source = {
        "source": "ICI", "period": "November 24, 2026", "fingerprint": fp,
        "observations": [{"date": "2026-11-18", "value_bn": 38.241},
                         {"date": "2026-11-24", "value_bn": -0.775}],
        "horizons": horizons,
    }
    data = {"schema": "us-fund-flow-chart-v1", "run_id": "123",
            "checked_at_kst": "2026-12-03T01:56:00+09:00",
            "status_sha256": hashlib.sha256(status).hexdigest(),
            "fx": {"date": "20261202", "usdkrw": 1324.7}, "sources": {"combined": source},
            "context_sources": {
                "household_withdrawals": {
                    "source": "JPMorganChase Institute", "kind": "household_withdrawals",
                    "period": "February-April 2026", "fingerprint": jpm_fp,
                    "metrics": {"withdrawers_all_pct": 8.2, "withdrawers_top10_pct": 20.3,
                                "withdrawers_below_median_pct": 4.1, "spending_funded_pct": 6.8},
                },
                "household_balance_sheet": {
                    "source": "Federal Reserve Z.1", "kind": "household_balance_sheet",
                    "period": "2026:Q3", "fingerprint": fed_fp,
                    "metrics": {"equities_trillion": 74.8887, "financial_assets_trillion": 154.0369,
                                "total_assets_trillion": 218.3767, "net_worth_trillion": 196.2625,
                                "equities_share_total_assets_pct": 34.3,
                                "equities_share_financial_assets_pct": 48.6},
                },
            }}
    state = {"values": {"ICI|combined": {"period": source["period"], "fingerprint": fp,
                 "metrics": {"domestic": -0.775, "domestic_flow_horizons": horizons}},
        "JPMorganChase Institute|household_withdrawals": {
            "period": "February-April 2026", "fingerprint": jpm_fp,
            "metrics": json.loads(json.dumps(data["context_sources"]["household_withdrawals"]["metrics"]))},
        "Federal Reserve Z.1|household_balance_sheet": {
            "period": "2026:Q3", "fingerprint": fed_fp,
            "metrics": json.loads(json.dumps(data["context_sources"]["household_balance_sheet"]["metrics"]))},
    }}
    return data, status, state


class ChartTests(unittest.TestCase):
    def test_recent_direction_distinguishes_flow_from_balance(self):
        def item(a, b, days=7):
            from datetime import timedelta
            end = date(2026, 12, 23)
            return {"observations": [(end - timedelta(days=days), a), (end, b)]}

        state = {"values": {
            "ICI|mmf": {"metrics": {"weekly_change_bn": 13.45}},
            "FINRA|margin": {"metrics": {"margin_debt_mom_bn": -87.646}},
        }}
        flow = chart.recent_comparison("combined", item(1.8, -3.586), state)
        self.assertEqual(flow["label"], "↓ 순유출 전환")
        self.assertAlmostEqual(flow["delta"], -5.386)
        mmf = chart.recent_comparison("mmf", item(8067.564, 8081.018), state)
        self.assertEqual(mmf["label"], "↑ 잔액 증가")
        self.assertAlmostEqual(mmf["delta"], 13.454)
        margin = {"observations": [(date(2026, 10, 1), 1448.360),
                                    (date(2026, 11, 1), 1360.714)]}
        debt = chart.recent_comparison("margin", margin, state)
        self.assertEqual(debt["label"], "↓ 잔액 감소")
        self.assertAlmostEqual(debt["delta"], -87.646)
        self.assertEqual(chart._won_label(debt["delta"], 1338.2, signed=True), "-117.3조")

    def test_recent_comparison_withholds_gaps_and_disagreements(self):
        from datetime import timedelta
        end = date(2026, 12, 23)
        points = {"observations": [(end - timedelta(days=14), 10), (end, 20)]}
        self.assertIsNone(chart.recent_comparison("combined", points, {}))
        points["observations"][0] = (end - timedelta(days=7), 10)
        self.assertIsNone(chart.recent_comparison("mmf", points,
            {"values": {"ICI|mmf": {"metrics": {"weekly_change_bn": 100}}}}))
        self.assertIsNone(chart.recent_comparison("margin", points, {}))
        self.assertIsNone(chart.recent_comparison("combined", {"observations": []}, {}))
        self.assertEqual(chart._won_label(0, 1338.2, signed=True), "0.0조")

    def test_mmf_and_margin_explanations_are_explicitly_parenthetical(self):
        self.assertIn("(단기 국채 등에 투자하는 현금성 펀드)", chart.SPECS["mmf"][2])
        self.assertIn("(증권사에서 빌린 투자자금)", chart.SPECS["margin"][2])
        expected = {
            "mmf": ("주식 매수세에 부담", "주식으로 옮겨갈 경우 매수세에 힘"),
            "margin": ("주식 매수가 늘 수 있고, 주가 급락 때 강제 매도 위험", "주식 매도가 단기 부담"),
        }
        regular, _ = chart._fonts()
        font = ImageFont.truetype(regular, 23)
        draw = ImageDraw.Draw(Image.new("RGB", (1440, 75)))
        for kind, (rise, fall) in expected.items():
            with self.subTest(kind=kind):
                note = chart.DIRECTION_NOTES[kind]
                increase, decrease = note.splitlines()
                self.assertTrue(increase.startswith("(늘면 "))
                self.assertIn(rise, increase)
                self.assertTrue(decrease.startswith(" 줄면 "))
                self.assertIn(fall, decrease)
                self.assertTrue(decrease.endswith(")"))
                _, _, right, bottom = draw.multiline_textbbox((15, 7), note, font=font, spacing=5)
                self.assertLessEqual(right, 1310)
                self.assertLessEqual(bottom, 68)

    def test_source_notice_does_not_hide_unavailable_bofa(self):
        status = b'- error: BofA/EPFR Reuters: missing\n- error: ICI MMF: timeout\n- error: LSEG: missing\n'
        notice = chart._source_notice(status)
        self.assertEqual(notice, '원천 확인 대기: BofA/EPFR Reuters · ICI MMF · LSEG')
        self.assertIn('카드에 표시', chart._source_notice(b'- parsed sources: 3\n'))

    def test_current_source_parity_and_missing_is_not_zero(self):
        data, status, state = sample()
        rate, _, _, verified, context = chart.validate(data, status, state, "123")
        self.assertEqual(rate, 1324.7)
        self.assertEqual(verified["combined"]["observations"][-1], (date(2026, 11, 24), -0.775))
        self.assertNotIn("mmf", verified)
        self.assertNotIn("margin", verified)
        self.assertEqual(context["household_withdrawals"]["metrics"]["withdrawers_top10_pct"], 20.3)
        self.assertEqual(context["household_balance_sheet"]["metrics"]["equities_trillion"], 74.8887)
        data["sources"]["combined"]["fingerprint"] = "b" * 64
        self.assertNotIn("combined", chart.validate(data, status, state, "123")[3])

    def test_context_is_omitted_when_period_fingerprint_or_metrics_do_not_match(self):
        for mutation in ("fingerprint", "period", "metric"):
            data, status, state = sample()
            if mutation == "fingerprint":
                data["context_sources"]["household_withdrawals"]["fingerprint"] = "d" * 64
            elif mutation == "period":
                data["context_sources"]["household_balance_sheet"]["period"] = "2026:Q2"
            else:
                data["context_sources"]["household_withdrawals"]["metrics"]["withdrawers_all_pct"] = 99
            context = chart.validate(data, status, state, "123")[4]
            with self.subTest(mutation=mutation):
                if mutation in ("fingerprint", "metric"):
                    self.assertNotIn("household_withdrawals", context)
                else:
                    self.assertNotIn("household_balance_sheet", context)

    def test_bad_status_fx_period_or_value_fails_closed(self):
        for mutation in ("hash", "fx", "period", "value", "horizon", "run"):
            data, status, state = sample()
            if mutation == "hash": data["status_sha256"] = "bad"
            if mutation == "fx": data["fx"]["usdkrw"] = 1300.0
            if mutation == "period": data["sources"]["combined"]["observations"][-1]["date"] = "2026-11-23"
            if mutation == "value": data["sources"]["combined"]["observations"][-1]["value_bn"] = 100.0
            if mutation == "horizon": data["sources"]["combined"]["horizons"] = {"m1": {"value_bn": 0}}
            if mutation == "run": data["run_id"] = "other"
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                chart.validate(data, status, state, "123")

    def test_one_png_includes_flow_and_household_charts_with_partial_sources(self):
        data, status, state = sample()
        with TemporaryDirectory() as tmp:
            result = chart.render(data, status, state, "123", Path(tmp))
            self.assertEqual(list(Path(tmp).glob("*.png")), [result])
            self.assertEqual(result.name, "us_fund_flow_chart.png")
            with Image.open(result) as image:
                self.assertEqual(image.width, 1080)
                self.assertLess(image.height, 2000)
                self.assertEqual(image.format, "PNG")
                self.assertNotEqual(image.getpixel((100, 60)), image.getpixel((100, 240)))
                # Both signs have visible bars. Household metrics stay on the same sheet.
                palette = image.crop((40, 350, 1040, 440)).getcolors(99999)
                counts = {rgb: n for n, rgb in palette}
                self.assertGreater(counts[(0, 116, 95)], 1000)
                self.assertGreater(counts[(180, 61, 73)], 60)
                self.assertGreater(sum(n for n, rgb in image.crop((0, 820, 1080, image.height)).getcolors(99999)
                                       if rgb == (19, 95, 169)), 5000)

    def test_full_report_keeps_all_sections_and_warning_on_one_photo(self):
        data, status, state = sample()
        for kind, source, period, dates, values, latest, delta in (
                ("mmf", "ICI", "December 23, 2026", ("2026-12-16", "2026-12-23"),
                 (8067.564, 8081.018), "assets_bn", "weekly_change_bn"),
                ("margin", "FINRA", "Nov-26", ("2026-10-01", "2026-11-01"),
                 (1448.36, 1360.714), "margin_debt_bn", "margin_debt_mom_bn")):
            identity = {"period": period, "fingerprint": "d"*64}
            data["sources"][kind] = dict(identity, source=source, observations=[
                {"date": d, "value_bn": v} for d, v in zip(dates, values)])
            state["values"][f"{source}|{kind}"] = dict(identity, metrics={
                latest: values[-1], delta: values[-1] - values[0]})
            status += f"- {source} {kind} | {period} | dddddddddddd\n".encode()
        status += b"- error: BofA/EPFR Reuters: missing\n- error: LSEG: missing\n"
        data["status_sha256"] = hashlib.sha256(status).hexdigest()
        labels = []
        draw_label = chart._Report.label

        def record(report, x, y, text, *args, **kwargs):
            labels.append(text)
            return draw_label(report, x, y, text, *args, **kwargs)

        with TemporaryDirectory() as tmp, patch.object(chart._Report, "label", record):
            path = chart.render(data, status, state, "123", Path(tmp))
            self.assertEqual(list(Path(tmp).glob("*.png")), [path])
            with Image.open(path) as image:
                self.assertLessEqual(image.height, 2560)
                for top in (797, 1369):
                    region = image.crop((40, top, 1040, top+80))
                    self.assertGreater(sum(n for n, rgb in region.getcolors(99999)
                                           if rgb == (19, 95, 169)), 1500)
        text = "\n".join(labels)
        for expected in ("↓ 순유출 전환", "↑ 잔액 증가", "↓ 잔액 감소", "12/16", "12/23",
                         "26.10", "26.11", "20.3%", "74.8887조달러", "48.6%",
                         "BofA/EPFR Reuters", "LSEG", "주식 매수세에 부담", "강제 매도 위험"):
            self.assertIn(expected, text)
        self.assertNotIn("3장", text)

    def test_chart_continuity_excludes_missing_calendar_observations(self):
        self.assertFalse(chart._adjacent("mmf", date(2026, 11, 18), date(2026, 12, 2)))
        self.assertTrue(chart._adjacent("mmf", date(2026, 11, 24), date(2026, 12, 2)))
        self.assertFalse(chart._adjacent("margin", date(2026, 1, 1), date(2026, 3, 1)))
        self.assertTrue(chart._adjacent("margin", date(2025, 12, 1), date(2026, 1, 1)))


class DeliveryTests(unittest.TestCase):
    def test_parent_receipt_must_match_current_run_and_saved_state(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            state = root / "state.json"
            daily = root / "daily.json"
            state.write_text('{"values": {}}', encoding="utf-8")
            receipt = {"topic": "us", "run_id": "123", "message_id": 7}
            (out / "us_fund_flow_daily_status_receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
            daily.write_text(json.dumps(receipt), encoding="utf-8")
            with patch.object(delivery, "OUT", out), patch.object(delivery, "STATE", state), patch.object(delivery, "DAILY_STATE", daily):
                self.assertEqual(delivery.acknowledged_parent("123", "skipped", "success", "skipped")[0]["message_ids"], [7])
                self.assertIsNone(delivery.acknowledged_parent("124", "skipped", "success", "skipped")[0])
                self.assertIsNone(delivery.acknowledged_parent("123", "skipped", "failure", "skipped")[0])
                daily.write_text('{}', encoding="utf-8")
                self.assertIsNone(delivery.acknowledged_parent("123", "skipped", "success", "skipped")[0])

    def test_factual_parent_requires_same_committed_receipt_and_alert(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            state, daily = root / "state.json", root / "daily.json"
            receipt = {"message_ids": [8, 9], "bot_username": "ExampleBot"}
            state.write_text(json.dumps({"values": {}, "factual_delivery_receipt": receipt}), encoding="utf-8")
            (out / "us_fund_flow_pending_state.json").write_text(json.dumps({"factual_delivery_receipt": receipt}), encoding="utf-8")
            with patch.object(delivery, "OUT", out), patch.object(delivery, "STATE", state), patch.object(delivery, "DAILY_STATE", daily):
                self.assertIsNone(delivery.acknowledged_parent("123", "success", "skipped", "success")[0])
                (out / "us_fund_flow_alert.html").write_text("actual alert", encoding="utf-8")
                self.assertEqual(delivery.acknowledged_parent("123", "success", "skipped", "success")[0]["message_ids"], [8, 9])
                self.assertIsNone(delivery.acknowledged_parent("123", "failure", "skipped", "success")[0])
                self.assertIsNone(delivery.acknowledged_parent("123", "success", "skipped", "failure")[0])
                state.write_text('{"values": {}}', encoding="utf-8")
                self.assertIsNone(delivery.acknowledged_parent("123", "success", "skipped", "success")[0])

    def test_no_parent_does_not_call_the_network(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            with patch.object(delivery, "OUT", out), patch.object(delivery, "STATE", out / "missing"), \
                 patch.object(delivery, "DAILY_STATE", out / "daily"), patch.object(delivery.requests, "post") as send, \
                 patch.dict(os.environ, {"GITHUB_RUN_ID": "123"}):
                delivery.main()
                send.assert_not_called()

    def test_chart_signature_tracks_historical_observations(self):
        data, status, state = sample()
        first, sources, context_sources = delivery.chart_signature(data, status, state, "123")
        self.assertEqual(sources["combined"]["observations"][-1],
                         {"date": "2026-11-24", "value_bn": -0.775})
        self.assertIn("household_withdrawals", context_sources)
        revised = json.loads(json.dumps(data))
        revised["sources"]["combined"]["observations"][0]["value_bn"] = 40.0
        second, _, _ = delivery.chart_signature(revised, status, state, "123")
        self.assertNotEqual(first, second)
        changed_context = json.loads(json.dumps(data))
        changed_context["context_sources"]["household_withdrawals"]["metrics"]["withdrawers_all_pct"] = 9.0
        state_changed = json.loads(json.dumps(state))
        state_changed["values"]["JPMorganChase Institute|household_withdrawals"]["metrics"]["withdrawers_all_pct"] = 9.0
        third, _, _ = delivery.chart_signature(changed_context, status, state_changed, "123")
        self.assertNotEqual(first, third)

    def test_natural_mmf_recovery_and_image_dedup_decisions(self):
        mmf = {"period": "December 02, 2026", "fingerprint": "a" * 64}
        sources = {"mmf": mmf}
        signature = "sig-1"
        self.assertEqual(delivery.delivery_decision(None, True, signature, sources, None),
                         ("source_recovery", None))
        self.assertEqual(delivery.delivery_decision(None, False, signature, sources, None),
                         (None, "no_parent_outside_natural_schedule"))
        self.assertEqual(delivery.delivery_decision(None, True, signature, {}, None),
                         (None, "current_mmf_not_verified"))
        acknowledged = {"status": "acknowledged", "signature_sha256": signature,
                        "sources": sources}
        self.assertEqual(delivery.delivery_decision(None, True, signature, sources, acknowledged),
                         (None, "chart_content_unchanged"))
        self.assertEqual(delivery.delivery_decision(None, True, "sig-2", sources, acknowledged),
                         ("verified_source_update", None))
        self.assertEqual(delivery.delivery_decision({"message_ids": [7]}, False, signature, sources, acknowledged),
                         ("acknowledged_report", None))
        uncertain = dict(acknowledged, status="attempted_unconfirmed")
        self.assertEqual(delivery.delivery_decision(None, True, signature, sources, uncertain),
                         (None, "previous_photo_attempt_unconfirmed"))
        missing_source = dict(acknowledged, sources={"mmf": mmf, "combined": {"fingerprint": "b" * 64}})
        self.assertEqual(delivery.delivery_decision(None, True, "sig-2", sources, missing_source),
                         (None, "validated_source_set_shrank"))

    def _photo_setup(self, root, mutate=None):
        from unittest.mock import Mock
        archive = root / "us_fund_flow_chart.png"
        Image.new("RGB", (80, 100), "navy").save(archive)
        bot = {"username": "ExampleBot", "id": 42, "is_bot": True}
        session = Mock()
        session.get.return_value.status_code = 200
        session.get.return_value.json.return_value = {"ok": True, "result": bot}

        def respond(url, *, data, files, **params):
            self.assertTrue(url.endswith("/sendPhoto"))
            self.assertEqual(set(data), {"chat_id", "caption"})
            self.assertEqual(data["chat_id"], "-12")
            self.assertFalse(params["allow_redirects"])
            attempt = delivery.read_json(delivery.chart_state_path())
            self.assertEqual(attempt["status"], "attempted_unconfirmed")
            self.assertEqual(attempt["method"], "sendPhoto")
            self.assertIn("미국 증시 자금흐름", data["caption"])
            self.assertNotIn("③", data["caption"])
            self.assertEqual(files, {"photo": (archive.name, archive.read_bytes(), "image/png")})
            self.assertEqual(attempt["sha256"], hashlib.sha256(files["photo"][1]).hexdigest())
            message = {"message_id": 17, "date": 100, "from": dict(bot), "chat": {"id": -12},
                       "caption": data["caption"],
                       "photo": [{"width": 80, "height": 100, "file_id": "file1",
                                  "file_unique_id": "unique1"}]}
            payload = {"ok": True, "result": message}
            if mutate:
                mutate(payload)
            response = Mock(status_code=200)
            response.json.return_value = payload
            return response
        session.post.side_effect = respond
        return archive, session

    def test_single_photo_with_durable_receipt_and_legacy_album_dedup(self):
        with TemporaryDirectory() as tmp, patch.object(delivery, "OUT", Path(tmp)):
            root = Path(tmp)
            archive, session = self._photo_setup(root)
            # Stale files on a reused runner must never be uploaded.
            (root / "us_fund_flow_chart_1.png").write_bytes(b"stale")
            parent = {"message_ids": [7]}
            receipt = delivery.send_photo("secret", "-12", "ExampleBot", archive, parent,
                                          signature="sig", session=session)
            session.post.assert_called_once()
            self.assertEqual(receipt["method"], "sendPhoto")
            self.assertEqual(receipt["status"], "acknowledged")
            self.assertEqual(receipt["message_ids"], [17])
            self.assertEqual(receipt["telegram_dates"], [100])
            self.assertEqual(receipt["message_id"], 17)
            self.assertEqual(receipt["telegram_date"], 100)
            self.assertNotIn("media_group_id", receipt)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            self.assertEqual(receipt["sha256"], digest)
            self.assertEqual(receipt, delivery.read_json(delivery.chart_state_path()))
            self.assertEqual(receipt, delivery.read_json(root / "us_fund_flow_chart_receipt.json"))
            self.assertEqual(receipt["pages"], [{
                "page": 1, "filename": archive.name, "sha256": digest,
                "message_id": 17, "telegram_date": 100,
            }])
            legacy = {"status": "acknowledged", "signature_sha256": "sig", "parent": parent, "message_id": 17}
            album = dict(legacy, method="sendMediaGroup", message_ids=[17, 18, 19], media_group_id="group1")
            for previous in (legacy, album, receipt):
                self.assertEqual(delivery.delivery_decision(parent, True, "sig", {}, previous),
                                 (None, "parent_already_acknowledged"))
                self.assertEqual(delivery.delivery_decision({"message_ids": [8]}, True, "sig", {}, previous),
                                 ("acknowledged_report", None))
                self.assertEqual(delivery.delivery_decision(
                    parent, True, "sig", {}, dict(previous, status="attempted_unconfirmed")),
                    (None, "previous_photo_attempt_unconfirmed"))

    def test_incomplete_or_ambiguous_photo_never_retried(self):
        cases = {
            "denial": lambda p: p.update(ok=False),
            "album": lambda p: p.update(result=[p["result"]]),
            "group": lambda p: p["result"].update(media_group_id="group1"),
            "invalid_id": lambda p: p["result"].update(message_id=True),
            "invalid_date": lambda p: p["result"].update(date=0),
            "wrong_chat": lambda p: p["result"]["chat"].update(id=-13),
            "wrong_sender": lambda p: p["result"]["from"].update(id=43),
            "wrong_caption": lambda p: p["result"].update(caption="wrong"),
            "missing_photo": lambda p: p["result"].update(photo=[]),
            "invalid_photo": lambda p: p["result"]["photo"][0].update(file_unique_id=""),
            "timeout": None,
        }
        for case, mutate in cases.items():
            with self.subTest(case=case), TemporaryDirectory() as tmp, patch.object(delivery, "OUT", Path(tmp)):
                archive, session = self._photo_setup(Path(tmp), mutate)
                if case == "timeout":
                    session.post.side_effect = delivery.requests.Timeout("ambiguous response")
                with self.assertRaises(RuntimeError):
                    delivery.send_photo("secret", "-12", "ExampleBot", archive, None,
                                        reason="source_recovery", signature="sig", session=session)
                session.post.assert_called_once()
                self.assertFalse((Path(tmp) / "us_fund_flow_chart_receipt.json").exists())
                attempt = delivery.read_json(delivery.chart_state_path())
                self.assertEqual(attempt["status"], "attempted_unconfirmed")
                self.assertEqual(attempt, delivery.read_json(Path(tmp) / "us_fund_flow_chart_attempt.json"))
                for parent in (None, {"message_ids": [7]}):
                    self.assertEqual(delivery.delivery_decision(parent, True, "sig", {"mmf": {}}, attempt),
                                     (None, "previous_photo_attempt_unconfirmed"))

    def test_bad_files_or_bot_do_not_start_photo(self):
        with TemporaryDirectory() as tmp, patch.object(delivery, "OUT", Path(tmp)):
            archive, session = self._photo_setup(Path(tmp))
            with self.assertRaises(RuntimeError):
                delivery.send_photo("secret", "-12", "OtherBot", archive, None, session=session)
            for size, fmt in (((80, 100), "JPEG"), ((1, 21), "PNG")):
                Image.new("RGB", size).save(archive, format=fmt)
                with self.assertRaises(RuntimeError):
                    delivery.send_photo("secret", "-12", "ExampleBot", archive, None, session=session)
            archive.unlink()
            with self.assertRaises(FileNotFoundError):
                delivery.send_photo("secret", "-12", "ExampleBot", archive, None, session=session)
            session.post.assert_not_called()
            self.assertFalse(delivery.chart_state_path().exists())


if __name__ == "__main__":
    unittest.main()
