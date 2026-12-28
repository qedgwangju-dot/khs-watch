"""Exercise the collection-to-delivery path without network access or real messages."""
import datetime as dt
import json
import unittest
from unittest.mock import MagicMock, patch

from scripts import khs_policy_telegram_formatter as fmt
from scripts import khs_supply_policy_milestones as m
from scripts import khs_supply_policy_signals as signals
from scripts import khs_telegram_delivery_guard as guard
from scripts import khs_trusted_policy_news_watch as watch


NOW = dt.datetime(2026, 12, 24, 14, tzinfo=signals.KST)
RULE = next(rule for rule in watch.STORY_RULES if rule.key == signals.RULE_KEY)
DOCS = {
    m.OIRA: """Pending EO 12866 Regulatory Review RIN: 0694-AK63 Received Date: 12/16/2026
        Restricting Foreign Country of Concern Access to U.S. Data Centers DOC / BIS Stage: Interim Final Rule""",
    m.DFARS: """252.225-7052 North Korea China Russian Federation Iran
        Effective through December 31, 2026, the Contractor shall not deliver under this contract any covered material melted or produced
        Effective January 1, 2027, the Contractor shall not deliver under this contract any covered material mined, refined, separated, melted, or produced
        end item, manufactured in any covered country, that contains a covered material
        cobalt and samarium ore or feedstock, including recycled material
        mining of neodymium, iron, and boron through production of finished magnets
        50 percent or more covered material by weight effective January 1, 2027
        electronic device, unless otherwise specified milling of the recycled material and sintering nonavailability determination""",
    m.MOFCOM: "2025年第10号 2025年2月4日 3C004.a 磷化铟 申请许可 自发布之日起正式实施",
    m.GRID_ORDER: """August 26, 2026 acquisition, importation, transfer, or installation
        Covered Foreign Entity arms embargo or sanctions regime 22 C.F.R. 126.1 undue risk
        69,000 volts does not include facilities used in the local distribution capacitors
        substation transformers grid-connected inverters battery energy storage systems
        high voltage circuit breakers generation turbines software, firmware""",
    m.DOE: """December 23, 2026 Notice of Proposed Rulemaking transactions initiated after August 26, 2026
        does not prohibit the purchase or use of any specific equipment removal or replacement of existing equipment
        60 days after publication in the Federal Register""",
    m.GRID_PDF: """intended for publication on December 29, 2026 DOE-HQ-2026-1123 RIN 1901-AB79
        Notice of proposed rulemaking authorize it by license subject to mitigation
        60 DAYS AFTER DATE OF PUBLICATION January 27, 2027, at 2:00 PM EST""",
    **dict.fromkeys(m.REGISTER, '{"count":0}'),
}
ARTICLES = {
    m.DONGA: ("원격 클라우드", "중국 기업 미국 내 데이터센터 원격 클라우드 제3국 심사 Restricting Foreign Country of Concern Access", NOW.replace(day=22)),
    m.YAHOO: ("Magnets", "Pentagon NdFeB SmCo China Jan. 1", NOW.replace(day=22)),
    m.OPTICS: ("광트랜시버", "미국 의회 3대 칩 통제법 광트랜시버 인듐 인화물(InP) 수출통제 강화 가능성 오이솔루션 북미 공급 이력",
               NOW.replace(day=23)),
    m.INDIUM: ("고려아연", "고려아연 온산제련소 99.999% 이상 연간 약 150톤, 세계 수요의 약 11% 인듐", NOW.replace(day=9)),
}


def collect(seen=(), changes=None):
    raw = {**DOCS, **ARTICLES, **(changes or {})}
    with patch.object(signals, "_article", side_effect=lambda data, *args: data), \
            patch.object(signals, "_pdf", side_effect=raw.__getitem__):
        return signals.collect(NOW, lambda url, timeout: raw[url], seen.__contains__, feeds={})


class SupplyMilestones(unittest.TestCase):
    def test_bad_video_attribute_cannot_drop_all_yonhap_articles(self):
        feed = "https://www.yna.co.kr/rss/international.xml"
        raw = ('<rss xmlns:media="http://search.yahoo.com/mrss/"><item>'
               '<media:content url="https://www.youtube.com/embed/watch?v=123&feature=youtu.be"/></item>'
               '<item><title>中, 광트랜시버 수출 제한</title>'
               '<link>https://www.yna.co.kr/view/ABC?a=b&amp;c=d</link></item></rss>')
        self.assertEqual(list(signals._candidates(feed, raw))[0][0], "https://www.yna.co.kr/view/ABC?a=b&c=d")
        with self.assertRaises(signals.ET.ParseError):
            list(signals._candidates(feed, raw.replace("&amp;", "&")))

    def test_drone_review_requires_both_a_current_story_and_the_matching_review(self):
        review = ("RIN: 2120-AL82 Received Date: 07/10/2026 "
                  "Title: Normalizing Unmanned Aircraft Systems Beyond Visual Line of Sight Operations "
                  "Agency/Subagency: DOT / FAA Stage: Final Rule Concluded Action: Consistent with Change "
                  "Concluded Date: 12/22/2026 Publication Date: ")
        body = "미 백악관 정보규제국(OIRA)은 지난 22일 연방항공청(FAA)의 비가시권 운항 심사를 완료했다. Part 108 관련이다."
        pub = NOW.replace(day=28)
        article = ("https://www.irobotnews.com/article/1", "로봇신문", body, pub)
        self.assertTrue(signals._supply_headline("미국 비가시권 드론 운항 개선안 심사 완료"))
        item = m.bvlos_review(signals._event, review, article, pub.date())
        self.assertEqual(item["supply_event"], "supply:" + m.BVLOS_KEY)
        self.assertTrue(item["official_direct_verified"])
        self.assertIn("운항 허가 아님", item["title"])
        self.assertFalse(m.bvlos_review(signals._event, review + "01/06/2027", article, pub.date()))
        self.assertFalse(m.bvlos_review(signals._event, review.replace("/22/", "/23/"), article, pub.date()))
        with self.assertRaises(ValueError):
            m.bvlos_review(signals._event, review.replace("FAA", "FCC"), article, pub.date())

    def test_new_supply_articles_use_verified_bodies_and_semantic_receipts(self):
        feed = "https://rss.donga.com/international.xml"
        raw = '<rss><channel>'
        pages = {}
        now = dt.datetime(2027, 3, 7, 10, tzinfo=signals.KST)
        scenario = "시장조사기관은 중국이 광트랜시버 수출을 제한할 수 있다고 전망했다."
        impact = "중국 업체들의 광트랜시버 시장 점유율은 62%로 집계됐다."
        restriction = "미국 FCC는 오텔 드론 일부 기종의 미국 내 판매 중단을 명령했다."
        limit = "해당 장비는 기존 재고에도 적용되며 관보 게재 45일 후 시행된다."
        for i, (title, body) in enumerate([
            ("中 광송수신기 반격 카드 가능성", scenario + " " + impact),
            ("중국 광트랜시버 보복 가능성", scenario + " " + impact),
            ("FCC, 드론 판매 금지 명령", restriction + " " + limit),
            ("FCC, 드론 판매 중단 검토", "미국 FCC는 드론 판매 중단을 검토하고 있다고 보도했다."),
        ]):
            link = "https://www.donga.com/news/Inter/article/all/20270307/12345678" + str(i) + "/1"
            raw += f"<item><title>{title}</title><link>{link}</link></item>"
            pages[link.replace("/Inter/article/", "/amp/")] = (title, body, now)
        pages[feed] = raw + "</channel></rss>"

        def scan(sent=()):
            def read(page, url, clock, listing):
                self.assertEqual(listing, page[0])
                return page
            def fetch(url, timeout):
                if url not in pages:
                    raise OSError("unrelated agency unavailable")
                return pages[url]
            with patch.object(signals, "_article", side_effect=read):
                return signals.collect(now, fetch, sent.__contains__, feeds={feed: signals.FEEDS[feed]})

        items = scan()
        self.assertEqual(len(items), 2)
        self.assertFalse(any(i["official_direct_verified"] for i in items))
        self.assertEqual(sum(bool(i.get("supply_analysis")) for i in items), 1)
        text = watch.render_alert_bundle([{"rule": RULE, "items": [i]} for i in items], now)
        for phrase in ("62%", "45일", "후속 분석", "공식 확인 전", "기존 재고", "판매 중단"):
            self.assertIn(phrase, text)
        self.assertEqual(text.count("타임라인:"), 2)
        self.assertFalse(scan({i["supply_event"] for i in items}))
        self.assertFalse(list(signals._candidates(feed, raw.replace("www.donga.com", "www.donga.com.example")
                                               + "</channel></rss>")))

    def test_new_dated_export_measure_is_neither_analysis_nor_a_fresh_copy_each_day(self):
        title = "중국, 흑연 수출 허가제 도입"
        line = "중국 상무부는 배터리용 흑연 수출 허가제를 3월 7일부터 시행했다."
        now = dt.datetime(2027, 3, 7, 10, tzinfo=signals.KST)
        def detect(body, clock=now):
            return signals._followup("url", "신문", title, body, clock, clock)
        item = detect(line)
        self.assertFalse(item["official_direct_verified"])
        self.assertNotIn("supply_analysis", item)
        self.assertEqual(item["supply_event"], detect(line, now + dt.timedelta(days=1))["supply_event"])
        self.assertEqual(item["supply_event"], detect("중국 상무부는 3월 7일부터 배터리용 흑연 수출 허가제를 시행했다.")["supply_event"])
        self.assertNotEqual(item["supply_event"], detect(line.replace("시행", "해제"))["supply_event"])
        for text in (line.replace("7일", "32일"), line.replace("시행했다", "검토했다"),
                     line.replace("흑연", "흑연이 아닌 철강"), line.replace("상무부", "제조사")):
            self.assertIsNone(detect(text))

    def test_watch_never_promotes_a_reprint_denial_or_forecast_to_a_decision(self):
        def find(title, text, hours=0):
            return signals._followup("url", "신문", title, text, NOW - dt.timedelta(hours=hours), NOW)
        title = "미 FCC, 드론 판매 금지"
        order = "미국 FCC는 DA 27-321 결정에서 신형 드론의 판매 금지를 명령했다."
        self.assertTrue(find(title, order))
        for text in (order.replace("27-321", "26-1374"), order + " 당국은 사실무근이라고 부인했다.",
                     order.replace("명령했다", "검토했다"), "미국 FCC는 DJI 리브랜딩 드론의 미국 판매 중단을 명령했다."):
            self.assertIsNone(find(title, text))
        self.assertIsNone(find(title, order, 49))
        title = "희토류 이어 光송수신기… 中, 새 반격카드 가능성"
        note = "외신은 중국이 광송수신기 수출을 통제할 수 있다고 전망했다."
        self.assertIsNone(find(title, note))
        self.assertIsNone(find(title, note + " 중국은 세계 로봇 공급량의 3분의 2를 차지하고 있다."))
        item = find(title, note + " 중국은 세계 광송수신기 공급량의 3분의 2를 차지하고 있다.")
        self.assertEqual(item["supply_event"], "supply:" + m.MODULE_RISK)

    def test_final_ua_notice_and_optics_analysis_do_not_mix_or_repeat(self):
        now = NOW.replace(day=29)
        day = NOW.replace(day=28, hour=4, minute=30)
        report = ("희토류 이어 光송수신기… 새 반격카드 가능성",
                  "카운터포인트리서치 25일 미국의소리 미국의 AI 인프라 세계 광송수신기 공급량의 3분의 2. "
                  "지난해 2월 인화인듐을 수출 허가 대상에 포함. 블룸버그는 광송수신기 수출을 통제하거나 "
                  "인화인듐의 공급을 줄일 수 있다고 21일 전망했다. 26일 동맹국의 참여 수준.", day)
        official = (
            "DA 26-1374 Released: December 22, 2026 PS Docket No. 26-184 "
            "prohibit the continued importation and marketing of certain previously authorized "
            "(rebranded) DJI communications and video surveillance equipment listed in section 1709 "
            "nine entities and their affiliates and subsidiaries Anzu Robotics Cogito Tech Fikaxo "
            "Lyno Dynamics Skyhigh Tech Spatial Hover SZ Knowact WaveGo Xtra Technology "
            "foreign-produced UAS and UAS critical components produced by Guangzhou Xaircraft Technology Co. Ltd (XAG) "
            "advertising, distribution, and sale use, operation, or repair on December 22, 2025 "
            "On July 17, 2026 On August 10, 2026 will take effect 60 days after the publication of this Public Notice in the Federal Register "
            "within 60 days after publication in the Federal Register held in inventory, or subject to existing commercial agreements "
            "does not affect the continued use or operation of already-purchased equipment "
            "exceptions for federal government use and commercial testing and product development"
        )
        raw = {m.MODULE_ARTICLE: "article", m.MODULE_PORTAL: "mirror", m.UAS_NOTICE: official,
               m.UAS_REGISTER: '{"count": 0}'}

        def read(sent=()):
            def seen(key):
                return key in sent or key not in {"supply:" + x for x in (m.UAS_ORDER, m.UAS_PUBLICATION, m.MODULE_RISK)}
            with patch.object(signals, "_article", return_value=report), patch.object(signals, "_pdf", return_value=""):
                return signals.collect(now, lambda url, timeout: raw[url], seen, feeds={})

        items = read()
        self.assertEqual([a["link"] for a in items], [m.MODULE_ARTICLE, m.UAS_PDF])
        self.assertTrue(items[0]["supply_analysis"])
        self.assertFalse(items[0]["official_direct_verified"])
        self.assertTrue(items[1]["official_direct_verified"])
        bundle = [{"rule": RULE, "items": [i]} for i in items]
        self.assertEqual(watch.select_currency_safe_general_alerts(bundle, now), bundle)
        text = watch.render_alert_bundle(bundle, now)
        for phrase in ("관보 게재 60일", "일괄 금지가 아닙니다", "재고", "제품 개발", "XAG",
                       "3분의 2", "인화인듐", "새 금지 발표는 아님", "관심 종목", "수혜를 확인한 것은 아닙니다"):
            self.assertIn(phrase, text)
        self.assertEqual(text.count("타임라인:"), 2)
        self.assertEqual(read({i["supply_event"] for i in items}), [])
        raw.pop(m.MODULE_ARTICLE)
        raw[m.UAS_NOTICE] = official.replace("60 days", "30 days")
        self.assertEqual([a["link"] for a in read()], [m.MODULE_PORTAL])
        with self.assertRaises(ValueError):
            m.module_risk(signals._event, {}, {m.MODULE_ARTICLE: (report[0], "제목만 반복", day)})

    def test_fcc_publication_requires_issuer_scope_and_matching_dates(self):
        day = dt.date(2027, 1, 4)
        row = dict(document_number="2027-00011", publication_date=day.isoformat(),
                   html_url="https://www.federalregister.gov/documents/2027/01/04/2027-00011/covered-uas",
                   agencies=[{"name": "Federal Communications Commission"}],
                   title="Covered UAS equipment", docket_ids=["PS 26-184", "DA 26-1374"],
                   effective_on=(day + dt.timedelta(days=60)).isoformat())

        def search(**kw):
            return m.uas_publication(signals._event, json.dumps({"results": [{**row, **kw}]}), day)

        self.assertEqual(search()["supply_event"], "supply:" + m.UAS_PUBLICATION)
        self.assertIsNone(search(docket_ids=["DA 26-1375"]))
        self.assertIsNone(search(agencies=[]))
        self.assertIsNone(search(action="Proposed rule"))
        self.assertIsNone(search(publication_date="2027-01-05"))
        with self.assertRaises(ValueError):
            search(effective_on="2027-01-12")

    def test_module_and_drone_changes_not_predictions_or_material_only(self):
        cases = [
            ("中, 光송수신기 수출 제한", "중국 상무부가 데이터센터용 광송수신기 완제품의 수출 통제를 강화했다."),
            ("FCC, DJI 장비 규제 유예", "미국 FCC는 DJI 리브랜딩 드론에 대한 판매 금지의 적용을 유예했다."),
        ]
        for title, line in cases:
            def signal(body):
                return signals._followup("https://example.org", "언론", title, body, NOW, NOW)
            self.assertTrue(signal(line))
            self.assertFalse(signal("앞서 " + line))
            self.assertFalse(signal(line[:-2] + "다는 전망이 나왔다."))
        self.assertFalse(signals._followup("url", "뉴스", cases[0][0],
                         "중국이 광송수신기 소재인 인화인듐 수출 통제를 강화했다.", NOW, NOW))

    def test_portal_timeout_or_wrong_body_uses_publisher_once(self):
        def cloud(items):
            return [item for item in items if item["supply_event"] == "supply:" + m.AI_REVIEW]

        article = ARTICLES[m.DONGA]
        with patch.dict(ARTICLES, {m.DONGA_ORIGINAL: article}):
            self.assertEqual(len(cloud(collect())), 1)
            del ARTICLES[m.DONGA]
            item, = cloud(collect())
            self.assertEqual(item["supply_profile"]["links"], [("동아일보", m.DONGA_ORIGINAL)])
            self.assertNotIn("중국 기업", item["title"])
            self.assertIn("동아일보는 중국 기업", str(item["supply_profile"]))
            self.assertIn("심사 기록은 특정 국가를 명시하지 않았습니다", str(item["supply_profile"]))
            self.assertFalse(cloud(collect({item["supply_event"]})))
            self.assertFalse(cloud(collect(changes={m.DONGA_ORIGINAL: ("제목", "관련 없는 본문", article[2])})))

    def test_six_inputs_four_topics_full_telegram_roundtrip(self):
        items = collect()
        self.assertEqual({i["supply_event"] for i in items},
                         {"supply:" + key for key in [m.AI_REVIEW, m.MAGNETS, m.INP, m.GRID_PROPOSAL]})
        self.assertEqual(len(watch.alert_item_groups(RULE, items + items)), 4)
        remaining = collect({item["supply_event"] for item in items[:3]})
        self.assertEqual(remaining, items[3:])
        self.assertFalse(collect({item["supply_event"] for item in items}))
        messages = []
        for batch in [items[:3], remaining]:
            alerts = [{"rule": RULE, "items": [i]} for i in batch]
            self.assertEqual(watch.select_currency_safe_general_alerts(alerts, NOW), alerts)
            body = watch.render_alert_bundle(alerts, NOW)
            lane = MagicMock()
            lane.name = "trusted_policy_news"
            with patch.object(guard, "read_pair", return_value=("정책 워치: " + batch[0]["title"], body)), \
                    patch.object(guard, "write_pair") as save, patch.object(guard, "delete_lane") as delete:
                guard.guard_lane(lane)
                delete.assert_not_called()
                _, title, converted = save.call_args.args
            self.assertFalse(fmt.validate_final_policy_message(title, converted))
            messages.extend(fmt.prepare_telegram_messages(title, converted))
        self.assertEqual(len(messages), 2)
        text = "\n".join(messages)
        self.assertEqual(text.count("타임라인:"), 4)
        self.assertNotIn("후속 일정: 원문 확인 필요", text)
        for term in [m.DFARS, m.GRID_ORDER, m.GRID_PDF, m.DOE, m.OIRA, m.INDIUM, m.OPTICS, m.YAHOO,
                     "동아일보", "신규 규제 확정 아님", "11%", "원격", "제3국", "2027년 1월 1일",
                     "채굴·정제·분리", "기성품", "2026년 8월 26일", "60일", "1월 28일 04:00"]:
            self.assertIn(term, text)

    def test_missing_or_changed_evidence_is_isolated(self):
        for url, phrase in [(m.GRID_PDF, "60 DAYS"), (m.GRID_ORDER, "69,000"), (m.DOE, "does not"),
                            (m.OIRA, "0694-AK63"), (m.DFARS, "January 1, 2027"), (m.MOFCOM, "磷化铟")]:
            with self.subTest(url=url):
                self.assertEqual(len(collect(changes={url: DOCS[url].replace(phrase, "other")})), 3)
        self.assertEqual(len(collect(changes={m.INDIUM: ARTICLES[m.OPTICS]})), 3)
        self.assertEqual(len(collect(changes={m.OPTICS: ("광트랜시버", "제목만", NOW.replace(day=23))})), 3)

    def test_wire_recap_is_not_a_second_grid_ban(self):
        title = "美, 중국산 변압기·전력망 핵심장비 수입규제 가속"
        old = "특정 외국산 대용량 전력망 전기 장비와 관련 소프트웨어의 미국 내 구매와 수입, 설치 등을 금지했지만 구체적인 시행 방안은 에너지부에 맡겼다."
        self.assertIsNone(signals._followup("url", "연합뉴스", title, old, NOW, NOW))

    def test_rss_confirmed_change_vs_reprint_forecast_or_stale(self):
        cases = [
            ("중국, 인화인듐 수출통제 강화", "중국 상무부는 광통신용 인화인듐의 대미 수출 통제를 강화했다."),
            ("미 국방부 희토류 자석 조달 유예", "미 국방부는 중국산 희토류 자석의 방산 납품 제한 시행을 연기했다."),
            ("미국, 클라우드 규제 철회", "미국 상무부는 중국 기업의 미국 내 클라우드 사용 제한안을 철회했다."),
            ("미국, 중국산 변압기 수입 승인", "미국 에너지부는 송전용 중국산 변압기의 수입을 조건부로 허가했다."),
        ]
        for title, line in cases:
            with self.subTest(title=title):
                feed = next(iter(signals.FEEDS))
                raw = f"<rss><item><title>{title}</title><link>https://www.newsis.com/test</link></item></rss>"
                self.assertEqual(len(list(signals._candidates(feed, raw))), 1)

                def report(url, sentence=line, stamp=NOW):
                    return signals._followup(url, "언론", title, sentence, stamp, NOW)

                self.assertEqual(report("one")["supply_event"], report("two")["supply_event"])
                self.assertIsNone(report("one", "과거 " + line))
                self.assertIsNone(report("one", line[:-1] + "는 보도를 부인했다."))
                self.assertIsNone(report("one", stamp=NOW - dt.timedelta(days=3)))

    def test_register_dates_require_document_agency_rin_and_publication(self):
        # Synthetic dates for a future milestone, not an inferred comment deadline.
        day = dt.date(2027, 3, 10)
        row = dict(publication_date=day.isoformat(), title="Securing the United States Bulk-Power System",
                   regulation_id_numbers=[m.GRID_RIN], agencies=[{"name": "Energy Department"}],
                   document_number="2027-12345", type="Proposed Rule", comments_close_on="2027-04-15",
                   html_url="https://www.federalregister.gov/documents/2027/03/10/2027-12345/grid")

        def parse(date=day, **changes):
            data = json.dumps({"results": [{**row, **changes}]})
            return list(m.register_events(signals._event, m.GRID_RIN, data, date))

        self.assertIn("2027-04-15", parse()[0]["supply_event"])
        self.assertFalse(parse(day - dt.timedelta(days=1)))
        self.assertFalse(parse(regulation_id_numbers=["0694-AK50"]))
        self.assertFalse(parse(agencies=[{"name": "Commerce Department"}]))
        self.assertFalse(parse(html_url="https://example.com/grid"))
        self.assertFalse(parse(comments_close_on=None))
        self.assertFalse(parse(abstract="Withdrawal of proposal"))
        self.assertFalse(parse(type="Rule"))
        self.assertIn("발효", parse(type="Rule", effective_on="2027-05-01")[0]["title"])
