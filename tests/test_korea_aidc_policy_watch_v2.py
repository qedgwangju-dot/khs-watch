"""AIDC 알림은 기사 발행이 아니라 검증된 정책·사업 상태 변화로 판정한다."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import korea_aidc_policy_watch as base
from scripts import korea_aidc_policy_watch_v2 as v2


def row(title, *, official=False, url="https://www.mt.co.kr/test", day="Wed, 21 Oct 2026 07:00:00 GMT"):
    return {
        "title": title,
        "publisher": "과학기술정보통신부" if official else "머니투데이",
        "source": "과학기술정보통신부" if official else "국내 주요 언론",
        "official": official,
        "url": url,
        "published": day,
        "category": "AIDC 특별법",
        "stage": 2,
    }


BODY = (
    "인공지능 데이터센터 AIDC 산업의 세액공제 실효성 논란이 제기됐다. "
    "자가 소비 조건에 의해 코로케이션 임대형 사업자가 제외될 수 있다는 산업계 의견이 나왔다. "
    "발표에서는 15% 세액공제를 언급했고, 이는 기업이 요구한 개선안으로 아직 정부가 세법을 바꾼 것은 아니다. "
    "인공지능 데이터센터 시설 인정 기준은 가속기 랙 전력밀도와 냉각 전력, "
    "데이터센터 시설 내 AI 장비 전력 비중을 반영할 가능성이 있다고 설명했다. "
    "업계는 전력 계통 연결 요건과 실제 착공 시점을 함께 개선해야 한다고 주장했다. "
    "또한 사업자는 설계전력과 냉각설비를 갖추고 실제 전원 인가 및 인허가를 확보해야 한다. "
    "정부의 하위법령 제정 단계와 산업계 개선 요청은 서로 다른 상태로 구분해 판단해야 한다. "
)


class AIDCSemanticRegression(unittest.TestCase):
    def test_ulsan_presidential_site_visit_requires_official_progress(self):
        source = dict(v2.AIDC_ULSAN_PRESIDENTIAL_BRIEFING)
        source["event_key"] = v2.semantic_key(source)
        source["article_body"] = (
            "2026년 11월 21일 이재명 대통령은 울산 SK AI데이터센터 건설 현장을 방문했다. "
            "SK에코플랜트 현장소장은 공정률 71%라고 설명했으며 대통령이 전력 공급과 "
            "전문인력 부족 문제를 확인했다. 울산 SK AI데이터센터는 2027년 말 운영 개시를 "
            "목표로 추진 중이다. 한국 정부는 인공지능 인프라가 지역 균형발전에 기여할 수 "
            "있다는 점에 주목했고, 재생에너지를 통한 저렴하고 안정적인 전력 공급을 강조했다. "
            "정전 이후 비상발전기로 바뀌는 약 3초 사이에는 무정전 전원장치 UPS가 가동된다. "
            "현장 방문은 사업 진행 확인이며 신규 예산 확정이나 전력공급계약 체결을 의미하지 않는다. "
        )
        self.assertEqual(source["event_key"], "aidc|ulsan-sk|presidential-progress|20261121")
        self.assertEqual(v2.event_level(source), 45)
        self.assertTrue(v2.verify_change(source)[0])
        report = v2.render(source)
        self.assertIn("공정률 71%", report)
        self.assertIn("2027년 말", report)
        self.assertIn("추가 지원정책", v2.verify_change(source)[1])
        self.assertIn("사업 실행 새 변화", report)
        for altered in (
            dict(source, official=False, url="https://www.yna.co.kr/test"),
            dict(source, url="https://www.president.go.kr/briefings/unrelated"),
            dict(source, article_body=source["article_body"].replace("71%", "17%")),
        ):
            self.assertFalse(v2.verify_change(altered)[0])

    def test_ulsan_headline_reprints_collapse_to_one_event(self):
        a = dict(v2.AIDC_ULSAN_PRESIDENTIAL_BRIEFING)
        b = dict(a, title="대통령 울산 SK AI데이터센터 현장 방문 71% 공정률")
        self.assertEqual(v2.semantic_key(a), v2.semantic_key(b))
        self.assertEqual(len(v2.collapse([a, b])), 1)

    def test_tax_policy_articles_group_by_topic_not_headline_or_date(self):
        a = row("AIDC 특별법 실효성 논란 세액공제 의미 살펴야")
        b = row("AIDC 세액공제 자가소비 인정 범위 논란",
                day="Thu, 22 Oct 2026 07:00:00 GMT")
        self.assertEqual(v2.semantic_key(a), "aidc|tax-credit|eligibility")
        self.assertEqual(v2.semantic_key(a), v2.semantic_key(b))

    def test_unknown_news_is_not_a_new_policy_event(self):
        a = row("AIDC 산업에 새로운 관심 집중")
        a["event_key"] = v2.semantic_key(a)
        a["article_body"] = BODY
        self.assertEqual(a["event_key"], "aidc|unclassified")
        self.assertEqual(v2.event_level(a), 0)
        self.assertFalse(v2.verify_change(a)[0])
        self.assertNotIn("새로 확인된 변화:", "\n".join(v2.fact_lines(a)[0]))

    def test_article_body_is_required_for_notification(self):
        a = row("AIDC 특별법 세액공제 실효성 논란")
        a["event_key"] = v2.semantic_key(a)
        a["article_body"] = ""
        ok, reason = v2.verify_change(a)
        self.assertFalse(ok)
        self.assertIn("본문", reason)

    def test_industry_tax_request_is_not_automatic_law_change(self):
        a = row("AIDC 특별법 세액공제 실효성 논란")
        a["event_key"] = v2.semantic_key(a)
        a["article_body"] = BODY
        self.assertTrue(v2.verify_change(a)[0])
        self.assertEqual(v2.event_level(a), 20)
        output = v2.render(a)
        self.assertIn("산업계 세제 개선 요구", output)
        self.assertIn("15%", output)
        self.assertIn("정부의 공식 적용대상 변경", output)
        self.assertNotIn("새로 확인된 변화: AIDC", output)

    def test_legal_stage_requires_official_verified_domain(self):
        title = "AIDC 특별법 시행령 확정"
        a = row(title, official=True, url="https://news.google.com/rss/articles/id")
        a["event_key"] = v2.semantic_key(a)
        a["article_body"] = BODY + " 정부는 시행령을 공포했다."
        self.assertFalse(v2.verify_change(a)[0])
        a["url"] = "https://www.msit.go.kr/bbs/view.do?foo=123"
        self.assertTrue(v2.verify_change(a)[0])

    def test_anti_hoarding_requires_actual_numeric_evidence(self):
        a = row("AIDC 알박기 논란 93%가 데이터센터")
        a["event_key"] = v2.semantic_key(a)
        a["article_body"] = BODY
        self.assertFalse(v2.verify_change(a)[0])
        a["article_body"] = BODY + " 신청 67.4GW, 데이터센터 62.8GW, 신청 비중 93%."
        self.assertTrue(v2.verify_change(a)[0])

    def test_timeline_does_not_call_rss_reindex_a_publication(self):
        a = row("AIDC 특별법 하위법령 논의")
        a["event_key"] = "aidc|subordinate-rules-design"
        a["timeline_evidence"] = {
            "published": "2026-09-09T09:00:00+09:00",
            "modified": "2026-09-10T09:00:00+09:00",
            "effective": "2027-03-10T00:00:00+09:00",
            "published_source": "원문 메타정보",
        }
        a["rss_published"] = "Wed, 21 Oct 2026 07:00:00 GMT"
        rendered = v2.render(a)
        self.assertIn("원문 게시일</b>  2026년 9월 9일", rendered)
        self.assertIn("원문 수정일</b>  2026년 9월 10일", rendered)
        self.assertIn("법령 시행일</b>  2027년 3월 10일", rendered)
        self.assertIn("검색 노출일(게시일과 다름)", rendered)
        self.assertNotIn("<b>발표일</b>  2026년 10월 21일", rendered)

    def test_project_plan_does_not_become_automatic_groundbreaking(self):
        a = row("SGC에너지 군산 AIDC 최대 300MW 계획")
        a["event_key"] = v2.semantic_key(a)
        a["article_body"] = BODY + " SGC에너지는 군산에서 1단계 60MW 시설 투자 계획을 발표했다."
        self.assertTrue(v2.verify_change(a)[0])
        new, _, _ = v2.fact_lines(a)
        self.assertIn("계획", new[0])
        self.assertNotIn("착공을 시작점", new[0])

    def test_multiple_verified_events_are_not_marked_sent_in_one_run(self):
        first = row("AIDC 알박기 법 개정 매매 제한")
        second = row("AIDC 알박기 93% 신청물량")
        first["id"] = "first"
        second["id"] = "second"
        # This regression tests queue isolation, not the 2026-10-21 news age.
        # Keep synthetic events inside the current 21-day live collection window.
        from datetime import datetime, timezone
        from email.utils import format_datetime
        current_publication = format_datetime(datetime.now(timezone.utc), usegmt=True)
        first["published"] = current_publication
        second["published"] = current_publication
        mock_session = Mock()
        mock_session.get.return_value.text = "<rss/>"
        mock_session.get.return_value.raise_for_status.return_value = None
        with tempfile.TemporaryDirectory() as td, \
             patch.object(v2, "OUT", Path(td)), \
             patch.object(v2, "ALERT", Path(td) / "alert.txt"), \
             patch.object(v2, "PENDING", Path(td) / "pending.json"), \
             patch.object(v2, "META", Path(td) / "meta.json"), \
             patch.object(v2, "STATUS", Path(td) / "status.md"), \
             patch.object(v2.base, "RSS_SOURCES", (("언론", False, "https://example.com/rss"),)), \
             patch.object(v2, "EXTRA_RSS_SOURCES", ()), \
             patch.object(v2, "AIDC_ECOSYSTEM_OFFICIAL_BASELINE", {"published": "Fri, 23 Oct 2020 05:00:00 GMT"}), \
             patch.object(v2, "AIDC_POWER_DEMAND_MEDIA_BASELINE", {"published": "Fri, 23 Oct 2020 05:00:00 GMT"}), \
             patch.object(v2, "AIDC_POWER_DEMAND_MEDIA_BASELINE_ALT", {"published": "Fri, 23 Oct 2020 05:00:00 GMT"}), \
             patch.object(v2, "AIDC_ULSAN_PRESIDENTIAL_BRIEFING", {"published": "2020-11-21"}), \
             patch.object(v2, "AIDC_NOV20_OFFICIAL_SOURCES", ()), \
             patch.object(v2, "AIDC_MINISTRY_DIRECT_RSS", ()), \
             patch.object(v2.base, "load_state", return_value={
                 "initialized": True, "dedupe_version": 4,
                 "updated_at": "2026-10-20T09:00:00+00:00", "seen_events": {},
             }), \
             patch.object(v2.requests, "Session", return_value=mock_session), \
             patch.object(v2.base, "parse_rss", return_value=[first, second]), \
             patch.object(v2, "enrich", side_effect=lambda r, sess: {**r, "article_body": BODY}), \
             patch.object(v2, "verify_change", return_value=(True, "verified")):
            self.assertEqual(v2.main(), 0)
            pending = json.loads((Path(td) / "pending.json").read_text(encoding="utf-8"))
            self.assertEqual(pending["eligible_backlog_count"], 1)
            self.assertEqual(len(pending["seen_events"]), 1)
            self.assertTrue((Path(td) / "alert.txt").exists())


    def test_20261023_ecosystem_source_titles_share_one_event(self):
        a = row("AIDC 생태계 지원 방안 발표…인허가 간소화와 2000억원 신규사업")
        b = row("막히던 인허가 한꺼번에…정부 AIDC 규제 완화·2000억원 투입",
                day="Sat, 24 Oct 2026 07:00:00 GMT")
        a["official"] = True
        a["url"] = "https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786291"
        self.assertEqual(v2.semantic_key(a), "aidc|ecosystem-support|government-proposal")
        self.assertEqual(v2.semantic_key(a), v2.semantic_key(b))
        self.assertEqual(v2.event_level(a), v2.event_level(b))
        self.assertEqual(v2.event_level(a), 30)

    def test_ecosystem_policy_requires_full_evidence_and_not_budget_approval(self):
        a = row("인공지능 데이터센터(AIDC) 생태계 지원 방안 발표", official=True,
                url="https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786291")
        a["event_key"] = v2.semantic_key(a)
        a["article_body"] = (
            "2026년 10월 23일 대통령 주재 제2차 규제합리화위원회가 AIDC 인공지능 데이터센터 "
            "생태계 지원방안을 발표하였다. 2027년 정부안으로 2,000억원 신규 국산화 연구개발·실증을 "
            "추진하며 과학기술정보통신부가 인허가 일괄처리와 전담 창구 개선을 추진한다. "
            "2027년 상반기 AIDC 특구 지정을 추진하고 주민 상생계획을 필수요건으로 포함할 예정이다. "
            "전산실·냉각·전력 무인설비 규제 완화를 추진하나 예산안은 아직 국회 최종 확정 단계가 아니다. "
            "AIDC 구축 사업자의 지역 인허가를 간소화하고 국산 소부장 기술의 검증·실증을 도울 계획이다."
        )
        self.assertTrue(v2.verify_change(a)[0])
        news, delta, invest = v2.fact_lines(a)
        self.assertIn("정부 예산안", " ".join(news))
        self.assertIn("전원 인가", " ".join(delta))
        self.assertIn("2,000억원", v2.render(a))

        b = dict(a, article_body="AIDC 사업 지원이 활발하다." * 3)
        self.assertFalse(v2.verify_change(b)[0])

    def test_zone_future_plan_never_equals_real_designation(self):
        a = row("AIDC 특구 지정 계획 발표", official=True,
                url="https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786291")
        a["event_key"] = v2.semantic_key(a)
        a["article_body"] = BODY + " 정부는 2027년 상반기 AIDC 특구를 지정할 예정이다."
        self.assertEqual(a["event_key"], "aidc|special-zone")
        self.assertFalse(v2.verify_change(a)[0])
        a["article_body"] = BODY + " 정부는 전남 지역을 AIDC 특구로 지정했다. 지정 고시를 공표했다."
        self.assertTrue(v2.verify_change(a)[0])

    def test_original_source_precedes_google_news_reindex_for_power_demand(self):
        original = row(
            "AIDC 전력수요 3~4GW 축소 검토",
            url="https://www.mk.co.kr/news/business/12184442",
        )
        rss = row(
            "AIDC 전력수요 3~4GW 축소 검토",
            url="https://news.google.com/rss/articles/opaque",
        )
        key = "aidc|power-demand|revision-review"
        self.assertGreater(v2.candidate_priority(original, key),
                           v2.candidate_priority(rss, key))
        self.assertEqual(v2.AIDC_POWER_DEMAND_MEDIA_BASELINE["url"],
                         "https://www.mk.co.kr/news/business/12184442")

    def test_two_policy_tracks_never_share_one_event_key(self):
        support = row("정부 AIDC 생태계 지원 방안 발표…인허가 간소화·2000억원")
        demand = row("정부 AIDC 전력수요 3~4GW 축소 검토…12차 전기본")
        self.assertEqual(v2.semantic_key(support), "aidc|ecosystem-support|government-proposal")
        self.assertEqual(v2.semantic_key(demand), "aidc|power-demand|revision-review")
        self.assertNotEqual(v2.semantic_key(support), v2.semantic_key(demand))

    def test_power_demand_reporting_is_review_not_final(self):
        case = row("정부 AIDC 전력수요 3~4GW 축소 검토…12차 전기본")
        case["event_key"] = v2.semantic_key(case)
        case["article_body"] = (
            "12차 전력수급기본계획에서 AI 데이터센터 AIDC 전력수요를 재검토하고 있다. "
            "2040년 AIDC 추가 전력수요 전망치 7.9GW에서 3~4GW가량 축소하는 안을 논의 중이다. "
            "정부는 3대 메가프로젝트 1단계 8.4GW 중 7.9GW를 잠정 반영했고 "
            "2단계 10GW는 아직 반영하지 않았다. 최종안은 확정되지 않았다. "
            "사업 실현 가능성과 전력사용계약 등 근거를 다시 확인하고 있으며 "
            "기업의 확정 수요와 기대 수요를 분리해 조정할 방침이다. "
            "기업별 투자확약·전력사용계약·지역별 전력접속 상태를 다시 확인한 뒤 "
            "추가 전력수요를 국가계획에 반영하는 범위를 판단할 예정이며 "
            "확정되지 않은 사업은 차기 계획에서 재검토할 수 있다고 설명했다."
        )
        self.assertTrue(v2.verify_change(case)[0])
        self.assertEqual(v2.event_level(case), 30)
        body = v2.render(case)
        self.assertIn("3.9~4.9GW", body)
        self.assertIn("최종 확정 전", body)
        self.assertIn("2,000억원 정부안", body)

    def test_unverified_headline_or_wrong_number_does_not_notify(self):
        case = row("정부 AIDC 전력수요 3~4GW 축소 검토…12차 전기본")
        case["event_key"] = v2.semantic_key(case)
        case["article_body"] = "AIDC 전력수요가 축소될 수 있다는 기사다." * 25
        self.assertFalse(v2.verify_change(case)[0])
        case["article_body"] = (
            "제12차 전력수급기본계획에서 AI 데이터센터 AIDC 전력수요 7.9GW "
            "반영이 논의됐다. 그러나 이번 발표는 인허가 절차만 개선하며 "
            "발전 전력 공급용량이 줄어들 것이라는 확정 결정은 없다. " * 5
        )
        self.assertFalse(v2.verify_change(case)[0])

    def test_review_level_does_not_increase_with_newspaper_reprints(self):
        a = row("AIDC 전기본 전력수요 7.9GW에서 3~4GW 축소 검토")
        b = row("AIDC 전력수요 3∼4GW 하향 검토", day="Sun, 01 Nov 2026 03:00:00 GMT")
        self.assertEqual(v2.semantic_key(a), v2.semantic_key(b))
        self.assertEqual(v2.event_level(a), v2.event_level(b))

    def test_ecosystem_original_official_reference_is_corrected(self):
        self.assertIn("156786535", v2.AIDC_ECOSYSTEM_OFFICIAL_BASELINE["url"])

    def test_budget_draft_not_misclassified_as_enacted(self):
        draft = row("AIDC 국산화 2000억 예산안 추진")
        self.assertNotEqual(v2.semantic_key(draft), "aidc|ecosystem-support|budget-enacted")
        enacted = row("AIDC 국산화 2000억 예산 국회 확정", official=True,
                      url="https://www.korea.kr/briefing/pressReleaseView.do?newsId=156786291")
        enacted["event_key"] = v2.semantic_key(enacted)
        enacted["article_body"] = BODY + " 국회 본회의 통과 및 예산 확정으로 AIDC 국산화 사업비 2000억원이 최종 확정됐다."
        self.assertEqual(enacted["event_key"], "aidc|ecosystem-support|budget-enacted")
        self.assertTrue(v2.verify_change(enacted)[0])


    def test_nov20_direct_sources_keep_two_policy_tracks(self):
        drafts = [r for r in v2.AIDC_NOV20_OFFICIAL_SOURCES if v2.semantic_key(r) == "aidc|decree-preannouncement"]
        power = [r for r in v2.AIDC_NOV20_OFFICIAL_SOURCES if v2.semantic_key(r) == "aidc|power-special"]
        self.assertEqual(len(drafts), 2)
        self.assertEqual(len(power), 3)
        self.assertEqual(len(v2.collapse(drafts + power)), 2)
        for item in drafts + power:
            self.assertTrue(v2.verified_official_url(item))
            key = v2.semantic_key(item)
            rss = dict(item, url="https://news.google.com/rss/articles/opaque", stage=6)
            self.assertGreater(v2.candidate_priority(item, key), v2.candidate_priority(rss, key))
        fake = dict(power[-1], url=power[-1]["url"].replace("baf11bb23e6b4363a2349bf57800dcec", "unrelated"))
        self.assertFalse(v2.verified_official_url(fake))

    def test_nov20_decree_report_requires_draft_evidence(self):
        item = dict(v2.AIDC_NOV20_OFFICIAL_SOURCES[0])
        item["event_key"] = v2.semantic_key(item)
        item["article_body"] = (
            "인공지능 데이터센터 AIDC 특별법 시행령 및 시행규칙 제정안 입법예고. "
            "12월 30일까지 의견을 수렴하고 2027년 3월 10일 시행을 목표로 한다. "
            "비수도권 AIDC 계약전력 50MW 이하 전력계통영향평가 면제 및 "
            "인허가 일괄처리 시한, 신고제와 특구 지정을 구체화한다. "
            "사업자는 필요한 설비와 전력 공급을 확보해야 하며, "
            "정부는 최종 심사에 앞서 의견을 수렴할 예정이다. " * 2
        )
        self.assertTrue(v2.verify_change(item)[0])
        report = v2.render(item)
        self.assertIn("50MW", report)
        self.assertIn("12월 30일", report)
        self.assertIn("최종 확정 전", report)
        self.assertFalse(v2.verify_change(dict(item, article_body=item["article_body"].replace("50MW", "100MW")))[0])

    def test_nov20_power_proposal_is_not_effective_and_dedup_is_stable(self):
        item = dict(v2.AIDC_NOV20_OFFICIAL_SOURCES[2])
        item["event_key"] = v2.semantic_key(item)
        item["article_body"] = (
            "인공지능 데이터센터 AIDC 전력계통영향평가 제도 개선 추진. "
            "비수도권 신축 시설의 계약전력 50㎿ 이하 평가 면제안 입법예고. "
            "AIDC 특구 내 비기술적 평가 면제 및 기술적 평가 유지. "
            "메가프로젝트와 인허가 일괄처리 신청 AIDC는 우선 평가 추진. "
            "관련 고시를 개정할 예정이며 최종 적용 전이다. "
            "실제 전력 계통의 안정성과 공급 가능성은 별도 심사한다. " * 2
        )
        self.assertTrue(v2.verify_change(item)[0])
        sig = v2.material_signature(item)
        self.assertIn("nonmetro=50mw", sig)
        self.assertEqual(sig, v2.material_signature(dict(item, article_body=item["article_body"] + " 검토 대안은 100MW였다.")))
        self.assertNotEqual(sig, v2.material_signature(dict(item, article_body=item["article_body"].replace("50㎿", "75MW"))))
        report = v2.render(item)
        self.assertIn("50MW", report)
        self.assertIn("기술적 평가는 유지", report)
        self.assertIn("최종 적용 전", report)
        self.assertFalse(v2.verify_change(dict(item, article_body=item["article_body"].replace("비기술적", "기술적")))[0])


    def test_direct_ministry_feed_filters_scope_and_preserves_publisher_links(self):
        source, feed_url = v2.AIDC_MINISTRY_DIRECT_RSS[0]
        xml = (
            '<rss version="2.0"><channel>'
            '<item><title>AI데이터센터 특별법 시행령 제정안 입법예고</title>'
            '<link>/bbs/view.do?test=123</link><pubDate>Fri, 20 Nov 2026 03:00:00 GMT</pubDate></item>'
            '<item><title>AIDC 일반 현장 방문</title><link>/bbs/view.do?test=456</link>'
            '<pubDate>Fri, 20 Nov 2026 03:00:00 GMT</pubDate></item>'
            '<item><title>AIDC 특별법 시행령 제정안 입법예고</title><link>https://other.invalid/test</link>'
            '<pubDate>Fri, 20 Nov 2026 03:00:00 GMT</pubDate></item>'
            '</channel></rss>'
        )
        rows = v2.parse_ministry_policy_rss(xml, source, feed_url)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["official"])
        self.assertEqual(rows[0]["url"], "https://www.msit.go.kr/bbs/view.do?test=123")
        self.assertEqual(v2.semantic_key(rows[0]), "aidc|decree-preannouncement")
        self.assertEqual(v2.parse_ministry_policy_rss("<rss><channel/></rss>", source, feed_url), [])
        with self.assertRaises(ValueError):
            v2.parse_ministry_policy_rss("<html/>", source, feed_url)


if __name__ == "__main__":
    unittest.main()
