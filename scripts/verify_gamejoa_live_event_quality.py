"""Offline controls from the live receipt review. No requests, secrets or sends."""
import datetime as dt
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gamejoa_preopen_news_radar_fda_quality_runner as prod
from merge_gamejoa_preopen_news_radar_seen import merge_entry

q, tg = prod.runner, prod.telegram
m = q.market_materiality
INVENTORY = Path(__file__).resolve().parents[1] / "data/gamejoa_live_event_quality_fixtures_20261226.json"
NOW = dt.datetime.fromisoformat("2026-12-26T17:00:00+09:00")
DAY = NOW.date().isoformat()
FLOW = (
    "서학개미, 알파테크 한 주간 순매수",
    "예탁결제원 통계상 국내 투자자는 지난 18∼24일 알파테크를 2억5천875만달러 순매수했다.",
)
FLOW_ALT = (
    "국내 투자자 알파테크 순매수 규모 공개",
    "예탁결제원의 자료를 보면 국내 투자자는 12월 18일~24일 알파테크를 2억5,875만 달러어치 순매수했다.",
)
SHARE = (
    "삼성 HBM 내년 점유율 전망",
    "카운터포인트리서치는 삼성전자의 2027년 HBM 출하량 점유율이 40%에 달할 것으로 전망했다.",
)
SHARE_ALT = (
    "삼성전자 HBM 반등 기대",
    "카운터포인트는 삼성전자 HBM 출하량 기준 점유율을 내년 40.0%로 예상했다.",
)
STRIKE = (
    "러시아, 크리스마스 휴전 끝나고 키이우 공격",
    "러시아가 성탄절 휴전 종료 직후 우크라이나 수도 키이우에 미사일 공격을 가했다.",
)
WARNING = (
    "中, 미국의 반도체 수출통제 방침에 경고",
    "중국은 26일 미국이 반도체 수출통제 법안을 시행하면 공급 차질이 발생할 것이라고 경고했다.",
)


def item(pair, link="https://news.example/a"):
    title, body = pair
    return dict(source_title=title, original_news=title, news=title, source_body=body,
                body_verified=True, telegram_core_fact=body, link=link, published=NOW.isoformat())


class LiveQuality(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, RADAR_RUN_MODE="live", SEND_TELEGRAM="false"))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(tg, "SEEN_PATH", Path(folder) / "history.json"))
        self.enterContext(patch.object(q.base, "kst_now", return_value=NOW))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("offline only")))

    def test_inventory(self):
        entries = json.loads(INVENTORY.read_text(encoding="utf8"))["articles"]
        self.assertEqual(len(entries), 85)
        self.assertEqual(len({r["id"][:-1] for r in entries}), 53)
        by_id = {r["id"]: r for r in entries}
        self.assertEqual(len(by_id), len(entries))
        for r in entries:
            self.assertRegex(r["source_sha256"], "^[a-f0-9]{64}$")
            self.assertTrue(r["topic"])
            self.assertIn(r["decision"], {"retain", "repeat", "exclude"})
            if r["decision"] == "repeat":
                self.assertLess(r["original"], r["id"])
                self.assertEqual(by_id[r["original"]]["decision"], "retain")

    def test_event_equivalence_and_changes(self):
        controls = [
            (FLOW, FLOW_ALT, ["2억", "18∼", "달러"], ["3억", "17∼", "유로"]),
            (SHARE, SHARE_ALT, ["40%", "2027년", "출하량", "카운터포인트리서치"], ["39%", "2028년", "매출액", "옴디아"]),
            (STRIKE, ("성탄 휴전 만료한 뒤 러시아 재공격", STRIKE[1] + " 부상자는 18명이다."),
             ["키이우에", "공격을", "공격을"], ["키이우 항만에", "추가 공격을", "공격으로 전력망 피해를"]),
            (WARNING, ("중국, 반도체 수출 규제에 반발", WARNING[1] + " 책임은 미국에 있다고 밝혔다."),
             ["경고했다", "법안을", "시행하면"], ["경고했다. 수출금지를 결정했다", "법안 H.R. 1234를", "시행했다"]),
        ]
        for before, after, old, new in controls:
            with self.subTest(topic=before[0]):
                first = m.source_event_identity(item(before))
                self.assertTrue(first.startswith(m.REPORTED_MARKET_PREFIXES), first)
                self.assertEqual(first, m.source_event_identity(item(after)))
                for left, right in zip(old, new):
                    changed = (before[0], before[1].replace(left, right))
                    self.assertNotEqual(first, m.source_event_identity(item(changed)), changed)
                self.assertNotEqual(first, m.source_event_identity({**item(before), "body_verified": False}))
                self.assertNotEqual(first, m.source_event_identity(item(("정정 " + before[0], before[1]))))
        self.assertFalse(m.reported_market_event(*FLOW, ""))
        self.assertFalse(m.reported_market_event(FLOW[0], FLOW[1].replace("24일", "35일"), DAY))
        self.assertFalse(m.reported_market_event(SHARE[0], "AI 분석\n" + SHARE[1] + "\n원문은 다르다.", DAY))

    def test_receipt_across_runs_and_legacy_upgrade(self):
        original = item(FLOW)
        later = item(FLOW_ALT, "https://other.example/news")
        def counts(alert):
            fresh, skipped = tg.filter_previously_seen_alerts([alert], NOW)
            return len(fresh), len(skipped)

        self.assertEqual(counts(original), (1, 0))
        self.assertEqual(counts(later), (1, 0))  # selection isn't an acknowledgement
        with patch.object(tg, "canonical_alert_for_seen", wraps=tg.canonical_alert_for_seen) as normalise:
            tg.record_seen_alerts([original], NOW)
            self.assertEqual(normalise.call_count, 1)
        self.assertEqual(counts(later), (0, 1))
        updated = item((FLOW[0], FLOW[1].replace("2억", "3억")))
        self.assertEqual(counts(updated), (1, 0))
        history = tg.load_seen_state()
        old = dict(next(iter(history["seen"].values())))
        old["source_event_identity"] = ""
        old["lanes"] = {"preopen": NOW.isoformat()}
        history["seen"] = {"link:old": old}
        tg.save_seen_state(history, NOW)
        self.assertEqual(counts(later), (0, 1))
        self.assertEqual(counts(updated), (1, 0))

    def test_last_success_survives_archive_merge_and_expired_title_collision(self):
        old = (NOW - dt.timedelta(days=30)).isoformat()
        recent = (NOW - dt.timedelta(hours=13)).isoformat()
        legacy = dict(title=FLOW[0], first_seen_kst=old, last_seen_kst=old, link="https://old.example/news")
        new = dict(title=FLOW[0], first_seen_kst=recent, last_seen_kst=recent, link="https://new.example/news")
        merged = merge_entry(legacy, new)
        self.assertEqual(merged["first_seen_kst"], old)
        tg.save_seen_state({"seen": {"prior": legacy, "merged": merged}}, NOW)
        state = tg.load_seen_state()
        self.assertIn("prior", state["seen"])  # deriving aliases must not delete archived receipts
        tg.prune_seen_state(state, NOW)
        self.assertNotIn("prior", state["seen"])
        self.assertIn("merged", state["seen"])
        self.assertEqual(state["seen"]["title:" + tg.digest_seen(FLOW[0])]["link"], new["link"])
        tg.prune_seen_state(state, NOW + dt.timedelta(days=15))
        self.assertFalse(state["seen"])

    def test_identical_wire_lead_does_not_hide_material_updates(self):
        fact = "해외 반도체 장비 회사는 지난 분기 수출 계약 금액이 700억원으로 집계됐다고 밝혔다."
        base = m.reported_lead_claim("장비 업체 수출 실적", fact)
        self.assertTrue(base)
        self.assertEqual(base, m.reported_lead_claim("반도체 수출 계약 규모", fact + " 시장이 주목하는 대목이다."))
        for extra in (" 추가로 납품을 계약했다.", " 다음 분기 전망치는 9%다.", " 해당 공시는 정정됐다."):
            self.assertFalse(m.reported_lead_claim("장비 업체 수출 실적", fact + extra))
        self.assertFalse(m.reported_lead_claim("장비 회사 900억원 계약", fact))
        self.assertFalse(m.reported_lead_claim("정정: 업체 수출", fact))
        self.assertTrue(m.reported_lead_claim("Orders rise", "A chip supplier reported global orders of 12 billion dollars."))

    def test_background_is_not_material(self):
        cases = (
            ("배우의 빌딩 투자 승률은", "연예인 개인 투자 사례를 살폈다."),
            ("시민 연대, 화재 유가족 애도", "유가족이 화재 희생자를 추모했다."),
            ("AI 활용 영화 시사회", "관련 기업이 다른 제작사를 인수한 적이 있다."),
            ("개인 피고인 면소", "법원이 과거 회사 인수를 언급했다."),
            ("시즌 굿즈 인기", "쇼핑 행사에서 인기를 끌었다."),
            ("지역 선거 후보 홍보 논란", "과거 투자 유치를 내세웠다."),
            ("일본 명품 투어 인기", "쇼핑을 다녀온 개인 인터뷰다."),
            ("미국 관세 방침 강조", "장관은 방침을 재차 강조했다. 앞서 대통령은 해당 문서에 서명했다."),
            ("앱 이용료 면제 실험", "주간 스타트업 소식이다. 별도 회사가 시리즈A 자금을 확보했다."),
            ("연말 AI 경기 향방", "해마다 시장에 관심이 쏠린다."),
        )
        for title, body in cases:
            a = item((title, body))
            a["market_materiality"] = {"evidence": [{"kind": "capital_or_shareholder_action"}]}
            self.assertTrue(q.live_foreground_reason(a), title)
        bad = m.assess("화재 희생자 애도", "유가족에게 위로를 전했다. 주택에서 화재가 발생했다.", published=DAY)
        self.assertNotIn("energy_geopolitics_or_supply_risk", {e["kind"] for e in bad["evidence"]})
        for text in ("국제유가", "유가 상승", "고유가"):
            self.assertRegex(text, m.OIL_PRICE)
        for text in ("유가족", "유가증권"):
            self.assertNotRegex(text, m.OIL_PRICE)
        for title, body in (
            ("정유 공장 화재로 생산 중단", "공장이 정지했다. 회사가 유가족 지원을 약속했다."),
            ("수출 장비 60대 확보", "공급처가 장비 인수를 최종 완료했다."),
            ("주간 IPO 시장", "이달 상장을 앞둔 회사가 공모 일정을 내년으로 미루기로 했다."),
            ("금리 향방의 새 변수", "중앙은행이 기준금리를 인하했다."),
            ("미국 관세 강조", "기존 입장을 재차 강조했다. 정부가 적용 확대를 결정했다."),
            ("지역 축제 중 공장 화재", "생산라인의 공급 차질이 발생했다."),
        ):
            a = item((title, body))
            self.assertFalse(q.live_foreground_reason(a), title)
        for title in ["중앙은행 기준금리 동결", "공장 공급계약 수주"]:
            self.assertFalse(q.live_foreground_reason(item((title, "주간 스타트업 소식이다."))))

    def test_scope_and_sentence_boundaries(self):
        brokers = ["가증권은 목표주가를 3만원에서 3만7000원으로 상향했다.",
                   "나증권은 목표주가를 4만 1000원에서 4만 5000원으로 상향했다."]
        self.assertEqual(q.headline_population_core("목표주가 4.5만원까지?", brokers), brokers[1])
        self.assertFalse(q.headline_population_core("목표주가 4.1만원까지?", brokers))
        merger = "신규 운송사와 자회사의 합병 절차가 모두 완료됐다."
        full = q.headline_population_core("항공사 합병에 4.5만원까지?", [merger] + brokers)
        self.assertEqual(full, merger + " " + brokers[1])
        self.assertTrue(m.core_focus_aligned("항공사 합병에 4.5만원까지?", full))
        cases = (
            ("유조선 4척 기뢰 충돌", ["당국은 항행을 경고했다.", "유조선 4척이 기뢰와 충돌해 항로에 위험이 발생했다고 외신이 현지 방송에 나온 해군 관계자 발언을 인용해 보도했다.",
                              "하지만 기뢰와 충돌했다는 주장을 입증할 근거가 부족하다는 지적도 있다."]),
            ("미국 물가 상승", ["금리 인상 전망이 나왔다.", "미 상무부는 9월 개인소비지출 물가지수가 전년 대비 3% 올랐다고 발표했다.",
                            "근원 개인소비지출 지수도 2% 상승했다."]),
            ("계열사 상장폐지와 청산", ["정관상 상장폐지는 해산 사유다.", "회사는 상장폐지 이후 청산 일정을 공시했다.",
                                "예치자금은 공모 주주에게 지분율에 따라 분배된다."]),
            ("장비 조건부 승인", ["해외 진출이 기대된다.", "업체는 해외 장비 판매에 필요한 조건부 승인을 획득했다.",
                            "업체의 A-1 모델은 커버드 리스트에서 제외됐다."]),
            ("휴전 협상 진전과 제재", ["협상 분위기에 관심이 쏠린다.", "외무장관은 휴전 협상이 지연되고 있다고 밝혔다.",
                               "장관은 경제 제재를 지속한 상대국을 비판했다."]),
        )
        for title, rows in cases:
            self.assertEqual(q.headline_population_core(title, rows), " ".join(rows[1:]), title)
        with patch.dict(os.environ, RADAR_RUN_MODE="preopen"):
            self.assertFalse(q.headline_population_core(cases[0][0], cases[0][1]))
            self.assertFalse(q.live_foreground_reason(item(("연예인 투자 승률", "개인 계좌 보도"))))


if __name__ == "__main__":
    unittest.main(verbosity=2)
