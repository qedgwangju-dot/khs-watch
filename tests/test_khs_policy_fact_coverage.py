import datetime as dt
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from scripts import khs_policy_alert_router as router
from scripts import khs_policy_alert_explainer as explainer
from scripts import khs_policy_telegram_formatter as formatter
from scripts import khs_telegram_delivery_guard as guard


NOW = dt.datetime(2026, 12, 1, 12, 0, tzinfo=ZoneInfo("Asia/Seoul"))
SOURCE = "https://www.example.gov/policy/test"


class PolicyFactCoverageTests(unittest.TestCase):
    def test_baaja_fact_sheet_uses_statute_specific_dates_and_subject(self):
        item = {
            "link": explainer.BAAJA_WHITEHOUSE_FACTSHEET,
            "body_verified": True,
            "title": "Congressional Bill H.R. 2347 Signed into Law",
            "source_body": (
                "H.R. 2347, the Bipartisan American Affordability and Jobs Act of 2026, "
                "expands federal authority over interstate electricity transmission and expedites energy projects. "
                "The Act includes a FERC transmission pricing policy deadline, computational load cost allocation, "
                "an integrated generation and transmission planning rule, and a DOE data center community assistance program."
            ),
        }
        explained = explainer.ensure_explained(item)
        self.assertEqual(explained["title_ko"], "미국, BAAJA 인허가 개혁법 서명: 송전·데이터센터 비용 규정")
        self.assertIn("computational load", explained["policy_plain_summary"])
        self.assertIn("송전요금", explained["policy_plain_summary"])
        self.assertNotIn("원전 인허가", explained["policy_plain_summary"])
        timeline = explained["policy_timeline"]
        dates = {event["date"] for event in timeline}
        self.assertEqual(dates, {"2026-12-03", "2027-03-03", "2027-06-01", "2027-12-03", "2028-06-03", "2028-12-03"})
        self.assertIn("최종규칙 아님", timeline[1]["detail"])
        self.assertIn("NPRM 발행일로부터 1년", explained["policy_timeline_note"])

    def test_generic_permits_do_not_become_fda_news(self):
        for text in ("장비 수출 허가", "export license approval", "wireless approval"):
            self.assertFalse(explainer.is_fda_clinical_policy(text))
        for text in ("FDA drug approval", "신약 허가", "바이오 기업의 허가", "임상 결과"):
            self.assertTrue(explainer.is_fda_clinical_policy(text))

    def test_structured_timeline_keeps_details_and_unknown_dates(self):
        alert = {
            "source": "공식 기관",
            "policy_timeline": [
                {"date": "2026-12-01", "stage": "공개", "detail": "의견수렴안 공개"},
                {"date": "2026-12-01", "stage": "의견수렴 시작", "detail": "미국 현지 기준"},
                {"date": "2027-01-15", "stage": "시행 예정", "detail": "기존 계약은 별도 심사"},
                {"date": "미정", "stage": "준수 기한", "detail": "추후 공고"},
                {"date": "2027-02-01", "stage": "확인", "detail": "확인"},
            ],
            "policy_timeline_note": "실제 시행일은 후속 고시 확인 필요",
        }
        timeline = "\n".join(formatter.policy_document_source_timeline_lines(alert))
        for expected in (
            "2026년 12월 1일: 공개 · 의견수렴안 공개",
            "2026년 12월 1일: 의견수렴 시작 · 미국 현지 기준",
            "2027년 1월 15일: 시행 예정 · 기존 계약은 별도 심사",
            "날짜 확인 필요: 준수 기한 · 추후 공고",
            "2027년 2월 1일: 확인",
            "후속 일정: 실제 시행일은 후속 고시 확인 필요",
        ):
            self.assertIn(expected, timeline)
        self.assertNotIn("확인 · 확인", timeline)

    def test_presidential_timeline_has_no_eight_event_cutoff(self):
        events = [
            {"date": f"2027-01-{day:02d}", "stage": f"단계 {day}", "detail": f"세부 조건 {day}"}
            for day in range(1, 13)
        ]
        events.append({"date": "미정", "stage": "준수기한", "detail": "추후 확인"})
        timeline = "\n".join(formatter.policy_document_source_timeline_lines({
            "document_type": "executive order",
            "policy_timeline": events,
            "policy_timeline_note": "법적 효력은 관보에서 재확인",
        }))
        for day in range(1, 13):
            self.assertIn(f"2027년 1월 {day}일: 단계 {day} · 세부 조건 {day}", timeline)
        self.assertIn("날짜 확인 필요: 준수기한 · 추후 확인", timeline)
        self.assertIn("법적 효력은 관보에서 재확인", timeline)

    def test_router_does_not_shorten_verified_summary(self):
        summary = (
            "해당 기관은 특정 장비에 대한 허가제를 제안했습니다. "
            "단, 기존 계약은 즉시 금지되지 않으며 별도의 유예 규정과 시행 예정일이 적용됩니다."
        )
        alert = {"title": "장비 허가제 제안", "policy_plain_summary": summary}
        with patch.object(router, "apply_router_overrides"), \
             patch.object(router, "explanation_lines", return_value=[]), \
             patch.object(router, "safe_title", return_value="장비 허가제 제안"):
            lines = router.compact_explanation_lines(alert)
        self.assertIn(f"- 핵심: {summary}", lines)

    def test_delivery_guard_preserves_long_core_and_exception(self):
        summary = "정부는 지정 장비에 허가제를 적용합니다. " * 22 + "단, 기존 계약은 이번 조치에서 제외됩니다."
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            lane = guard.Lane("trusted_policy_news", folder / "title.txt", folder / "body.md")
            lane.title.write_text("정책 워치: 장비 허가제", encoding="utf-8")
            lane.body.write_text("\n".join([
                "2026년 12월 1일 12:00 KST",
                "1. [상·예비] 장비 허가제",
                f"- 핵심: {summary}",
                "- 타임라인:",
                "  • 2026년 12월 1일: 제안 공개",
                f"- 출처: [원문]({SOURCE}) · 조회 12:00 KST",
            ]), encoding="utf-8")
            guard.guard_lane(lane)
            self.assertTrue(lane.body.exists(), "검증 단계에서 알림이 삭제됨")
            rendered = lane.body.read_text(encoding="utf-8")
            self.assertIn(summary, rendered)
            self.assertIn(f'<a href="{SOURCE}">원문</a>', rendered)

    def test_general_router_through_delivery_keeps_structured_facts(self):
        summary = (
            "해당 기관은 지정 물품의 허가 절차 변경안을 공개했습니다. "
            "기존 계약에는 별도의 심사 기준이 적용되며 최종 시행 여부는 아직 확정되지 않았습니다."
        )
        alert = {
            "source": "공식 기관",
            "title": "지정 물품 허가 절차 변경안",
            "title_ko": "지정 물품 허가 절차 변경안",
            "importance": "상",
            "status": "예비",
            "link": SOURCE,
            "policy_plain_summary": summary,
            "policy_timeline": [
                {"date": "2026-12-01", "stage": "제안 공개", "detail": "의견수렴 시작"},
                {"date": "2027-01-15", "stage": "의견 마감 예정", "detail": "현지 기준"},
            ],
        }
        body = router.render_policy_report([alert], NOW)
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            lane = guard.Lane("policy", folder / "title.txt", folder / "body.md")
            lane.title.write_text("정책 워치: 지정 물품 허가 절차 변경안", encoding="utf-8")
            lane.body.write_text(body, encoding="utf-8")
            guard.guard_lane(lane)
            self.assertTrue(lane.body.exists(), "일반 정책 알림이 검증 단계에서 삭제됨")
            delivered = lane.body.read_text(encoding="utf-8")
            self.assertIn(summary, delivered)
            self.assertIn("제안 공개 · 의견수렴 시작", delivered)
            self.assertIn("의견 마감 예정 · 현지 기준", delivered)
            self.assertIn(f'<a href="{SOURCE}">원문</a>', delivered)

    def test_telegram_split_preserves_all_fields_and_link(self):
        details = [f"  • 2027년 1월 {day}일: 단계 {day} · " + "세부 적용 조건 확인. " * 12 for day in range(1, 29)]
        body = "\n".join([
            "2026년 12월 1일 12:00 KST",
            "1. [상·예비] 장비 허가제",
            "- 핵심: 제안 단계이며 구체적인 적용 범위와 예외는 원문을 확인합니다.",
            "- 타임라인:",
            *details,
            f"- 출처: [원문]({SOURCE}) · 조회 12:00 KST",
        ])
        title, formatted = formatter.format_policy_message("정책 워치: 장비 허가제", body, now=NOW)
        self.assertEqual(formatter.validate_final_policy_message(title, formatted), [])
        messages = formatter.prepare_telegram_messages(title, formatted)
        self.assertGreater(len(messages), 1)
        self.assertTrue(all(len(message) <= 4096 for message in messages))
        delivered = "\n".join(messages)
        for day in range(1, 29):
            self.assertIn(f"2027년 1월 {day}일: 단계 {day}", delivered)
        self.assertIn(f'<a href="{SOURCE}">원문</a>', delivered)


if __name__ == "__main__":
    unittest.main()
