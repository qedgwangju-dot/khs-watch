import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import khs_domestic_telecom_policy_watch as telecom
import khs_policy_alert_guardrails as guard
import khs_policy_alert_router as router
import khs_policy_telegram_formatter as fmt
import khs_policy_watch as watch


NOW = dt.datetime(2026, 12, 19, 15, 30, tzinfo=fmt.KST)
HEAD = "미국, 전력망 장비 거래 심사안 공개"
CLOCK = "2026년 12월 19일 15:30 KST"


def section(index=1, headline=HEAD, status="공식 문서의 해당 단계 확인"):
    return (
        f"{index}. {headline}\n"
        f"- 확인 상태: {status}. 확인 소스: 공급기관.\n"
        "- 핵심: 거래 심사를 제안했습니다. 금지가 확정된 것은 아닙니다.\n"
        "  • 조건: 송전선 69kV 이상입니다.\n"
        "  • 예외: 지역 배전은 제외됩니다.\n"
        "- 타임라인:\n  • 2026년 12월 19일: 심사안 공개\n"
        "- 다음 확인: 최종 결정과 시행일을 확인합니다.\n"
        f'- 출처: <a href="https://example.com/{index}">원문</a> · 공급기관'
    )


class TelegramClarity(unittest.TestCase):
    def test_single_headline_then_action_with_full_evidence(self):
        title, body = fmt.format_policy_message(
            "정책 워치: " + HEAD, CLOCK + "\n공식 확인 정책 뉴스 1건 확인\n\n" + section(), now=NOW,
        )
        self.assertEqual(fmt.validate_final_policy_message(title, body), [])
        original = body
        message, = fmt.prepare_telegram_messages(title, body)
        self.assertEqual(message, fmt.prepare_telegram_html(title, original))
        self.assertTrue(message.startswith(f"<b>{HEAD}</b>\n<b>- 핵심:</b>"))
        self.assertEqual(message.count(HEAD), 1)
        for term in ("<b>조건:</b>", "69kV", "<b>예외:</b>", "지역 배전", "타임라인:", "최종 결정",
                     'href="https://example.com/1">원문</a>', CLOCK):
            self.assertIn(term, message)
        self.assertNotIn("뉴스 1건 확인", message)
        self.assertLess(message.index("다음 확인:"), message.index("출처:"))

    def test_mixed_items_checked_individually_and_split_intact(self):
        title = "신뢰외신 정책 워치: " + HEAD + " 외 1건"
        body = (CLOCK + "\n공식 확인·확인 전 혼합 정책 뉴스 2건 확인\n\n" + section() + "\n\n"
                + section(2, "수입 규제 가능성", "공식 확인 전 · 후속 보도 본문 확인"))
        missing = body.rsplit("- 타임라인:", 1)[0] + "\n- 출처:" + body.rsplit("- 출처:", 1)[1]
        self.assertIn("policy_timeline_missing:item_2", fmt.validate_final_policy_message(title, missing))
        first, second = fmt.prepare_telegram_messages(title, body, limit=455)
        self.assertTrue(first.startswith(f"<b>1. {HEAD}</b>"))
        self.assertNotIn("공식 확인 전", first)
        self.assertTrue(second.startswith("<b>2. [공식 확인 전] 수입 규제 가능성</b>"))
        self.assertLess(second.index("핵심:"), second.index("후속 보도"))
        for n, part in enumerate((first, second), 1):
            self.assertEqual(part.count("타임라인:"), 1)
            self.assertIn(f'href="https://example.com/{n}">원문</a>', part)
            self.assertLessEqual(len(part), 455)

    def test_unconfirmed_legacy_header_is_not_discarded(self):
        body = CLOCK + "\n공식 확인 전 정책 뉴스 1건 확인\n\n" + section(status="로이터 후속 보도 본문 확인")
        msg = fmt.prepare_telegram_html("정책 워치: " + HEAD, body)
        self.assertTrue(msg.startswith("<b>[공식 확인 전] "))
        self.assertIn("로이터 후속 보도 본문 확인", msg)

    def test_correction_and_numbered_facts_are_not_removed(self):
        body = section() + "\n1. 대상 품목 3개\n2. 시행일 미정"
        self.assertEqual(len(fmt._policy_item_blocks(body)[1]), 1)
        msg = fmt.prepare_telegram_html("정정: 기존 적용일을 취소합니다", body)
        self.assertIn("정정: 기존 적용일을 취소합니다", msg)
        self.assertIn("2. 시행일 미정", msg)


class SourceClarity(unittest.TestCase):
    def test_misleading_subjects_are_rejected_but_real_policy_stays(self):
        wrong = {"source": "Korea Policy Briefing telecom policy", "telecom_policy_risk": True,
                 "original_title": "2030년까지 광역교통망에 149조 원 투입…지방권 대폭 늘려",
                 "title": "정부, 통신요금 개편", "summary": "통신요금 인하 압박"}
        self.assertTrue(guard.is_low_impact_false_positive(wrong))
        commemoration = {"source": "White House", "title": "관세 정책",
                         "link": "https://www.whitehouse.gov/briefings-statements/presidential-message-on-the-seventh-birthday-of-the-united-states-space-force/"}
        self.assertTrue(guard.is_low_impact_false_positive(commemoration))
        self.assertFalse(guard.is_low_impact_false_positive({
            "source": "White House", "title": "Adjusting imports of steel into the United States",
            "link": "https://www.whitehouse.gov/presidential-actions/adjusting-imports-of-steel/",
        }))

    def test_telecom_detail_not_neighbour_and_no_sentence_cut(self):
        title = "정부, 이동통신 요금제 개편안 발표"
        statement = "정부가 신규 이동통신 요금제를 다음 달부터 도입하기로 했습니다."
        page = f'<a href="/news/view">{title}</a> 이전 통신비 정책도 시행합니다.'
        date = "2026.12.19"
        for detail, error in ((None, "timeout"), (f"{date}<nav>{statement}</nav><article>교통망</article>", None)):
            with patch.object(telecom, "fetch_text", return_value=(detail, error)):
                self.assertFalse(telecom.parse_links(page, "Korea Policy", "https://www.korea.kr", NOW))
        html = f"{date}<article><p>{statement}</p><p>교통비 할인율을 변경합니다.</p></article>"
        with patch.object(telecom, "fetch_text", return_value=(html, None)):
            item, = telecom.parse_links(page, "Korea Policy", "https://www.korea.kr", NOW)
        self.assertEqual(guard.korean_title_for(item), title)
        self.assertFalse(guard.is_low_impact_false_positive(item))
        guard.ensure_explained(item)
        self.assertEqual(item["policy_plain_summary"], statement)
        long = "정부가 이동통신 요금제를 " + "가" * 230 + "로 변경합니다."
        self.assertEqual(telecom.policy_evidence_summary(title, long + " " + statement), long)

    def test_mofcom_extension_requires_matching_decision_not_prior_history(self):
        title = "商务部公告2026年第69号公布对原产于美国、韩国和欧盟的进口三元乙丙橡胶所适用反倾销措施的期终复审裁定"
        decision = "自2026年12月20日起，对原产于美国、韩国和欧盟的进口三元乙丙橡胶继续征收反倾销税，实施期限为5年。"
        for invalid in (decision.replace("韩国", "日本"), decision.replace("三元乙丙橡胶", "其他"),
                        decision.replace("2026", "2020"), decision.replace("继续征收", "停止征收"),
                        decision.replace("12月", "13月"), decision * 2):
            self.assertIsNone(watch.mofcom_duty_extension(title, invalid, "2026-12-19"))
        raw = f'<title>{title}</title><div ergodic="article">{title}。{decision}</div>'
        original = {"source": "China MOFCOM announcements", "published_kst": NOW.isoformat(),
                    "title": title, "link": "https://www.mofcom.gov.cn/notice"}
        with patch.object(watch, "fetch_text", return_value=(raw, None)):
            item, = watch.enrich_mofcom_items([original], NOW)
        guard.ensure_explained(item)
        report = router.render_policy_report([item], NOW)
        headline = router.safe_title(item)
        subject, body = fmt.format_policy_message("KHS 정책 워치: [상] " + headline, report, now=NOW)
        message, = fmt.prepare_telegram_messages(subject, body)
        self.assertIn("미국·한국·EU산 합성고무(EPDM) 반덤핑관세 5년 연장", headline)
        self.assertEqual(message.count(headline), 1)
        self.assertIn("2026년 12월 20일", message)
        self.assertIn("기존 반덤핑관세", message)
        self.assertIn("2026년 12월 19일", message)
        self.assertIn(title, message)
        self.assertFalse(fmt.validate_final_policy_message(subject, body))
