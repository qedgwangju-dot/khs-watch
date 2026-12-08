"""Offline PNG, mixed-delivery and acknowledgement regression tests."""
import copy
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hbm_delivery as delivery
import leadtime_photo as photo

COMPONENTS={
    "CPU":{"status":"Tight","current":"25-30","balanced":"16-20"},
    "GPU":{"status":"Tightening","current":"30-45","balanced":"30-40"},
    "DRAM":{"status":"Very Tight","current":"18","balanced":"8"},
    "NAND(eSSD)":{"status":"Tight","current":"16","balanced":"8"},
    "HDD":{"status":"Very Tight","current":"50","balanced":"16"},
    "ABF":{"status":"Very Tight","current":"48-56","balanced":"12"},
    "MLCC":{"status":"Very Tight","current":"40","balanced":"12"},
}
def sample():
    a={"as_of":"2026-11-23","components":copy.deepcopy(COMPONENTS),
       "source":"https://insights.trendforce.com/p/weekly-radar-011",
       "source_kind":"사용자 원본 표와 공개 요약",
       "last_checked_at_kst":"2026-11-26T16:02:45+09:00",
       "source_health":{"source_observation":"checked"}}
    b=copy.deepcopy(a); b["as_of"]="2026-12-07"
    b["components"]["GPU"]["current"]="35-50"
    b["components"]["MLCC"]["current"]="38"
    b["source_kind"]="발행사 직접 조회 구조화 표"
    b["source"]="https://insights.trendforce.com/p/weekly-radar-013"
    b["last_checked_at_kst"]="2026-12-07T21:00:00+09:00"
    text='<b>신규 공급망 변화</b>\n• 일부 FC-BGA 제조장비 6개월 → 30개월.\n• 일부 일본산 부품 조달 6개월.\n<a href="https://example.com/source?a=1&amp;b=2">원문</a>'
    return a,b,text


class MemoryRepo:
    def __init__(self,state): self.state=copy.deepcopy(state)
    def checkpoint(self,path,expected,desired):
        if self.state!=expected: raise RuntimeError("stale")
        self.state=copy.deepcopy(desired)


class LeadtimePhotoTests(unittest.TestCase):
    def test_ratio_scope_and_history(self):
        a,b,text=sample(); spec=photo.make_spec(a,b,text)
        self.assertTrue(photo.valid_spec(spec,b))
        self.assertEqual(photo.ratio("48-56","12"),"4~4.67배")
        self.assertEqual(photo.ratio("30-45","30-40"),"0.75~1.5배")
        self.assertEqual(photo.change(a["components"]["GPU"],b["components"]["GPU"])[0],"악화")
        self.assertEqual(photo.change(a["components"]["MLCC"],b["components"]["MLCC"])[0],"개선")
        self.assertEqual([x["as_of"] for x in spec["history"]],["2026-11-23","2026-12-07"])
        self.assertFalse(photo.valid_spec(spec,a))
        self.assertEqual(len(photo.remember_history(a,a)),1)

    def test_actual_korean_png_and_all_lines(self):
        # Only the approved HBM production workflow requires image dependencies;
        # unrelated runners must not be forced to install them.
        try:
            from PIL import Image
        except ImportError:
            if os.environ.get("GITHUB_WORKFLOW")=="Rubin HBM Telegram Watch": raise
            self.skipTest("Pillow not installed on unrelated runner")
        if not Path(photo.FONT_PATH).is_file():
            if os.environ.get("GITHUB_WORKFLOW")=="Rubin HBM Telegram Watch":
                self.fail("required Korean font unavailable")
            self.skipTest("Korean font not installed on unrelated runner")
        a,b,text=sample(); spec=photo.make_spec(a,b,text)
        pages=photo.prepare_pages(spec,text)
        self.assertGreaterEqual(len(pages),2)
        details=" ".join(" ".join(p["lines"]) for p in pages if p["type"]=="details")
        self.assertIn("6개월 → 30개월",details)
        self.assertIn("일본산 부품 조달 6개월",details)
        self.assertTrue(any("https://example.com/source?a=1&amp;b=2" in photo.caption(p) for p in pages))
        for p in pages:
            blob=photo.render(p)
            self.assertTrue(blob.startswith(b"\x89PNG\r\n\x1a\n"))
            im=Image.open(io.BytesIO(blob)); im.verify()
            self.assertLess(len(blob),9_500_000)

    def test_price_volume_only_png_keeps_original_links_no_unrelated_overview(self):
        try:
            from PIL import Image
        except ImportError:
            if os.environ.get("GITHUB_WORKFLOW")=="Rubin HBM Telegram Watch": raise
            self.skipTest("Pillow not installed")
        if not Path(photo.FONT_PATH).is_file():
            if os.environ.get("GITHUB_WORKFLOW")=="Rubin HBM Telegram Watch":
                self.fail("required Korean font unavailable")
            self.skipTest("Korean font not installed")
        a,b,_=sample()
        notice=('<b>[HBM 가격·실제 구매량] 삼성전자 · HBM4 · 2027년</b>\n'
                '• 가격: +121% | 혼합 평균판매단가 전망\n'
                '• 주문·물량: +20% | 구매물량 회사 발표\n'
                '• 메모리 절약: 288GB→192GB | 설계 검토\n'
                '• 보조 계산: 동일 총용량 유지에 필요한 가속기 출하 +50%.\n'
                '<a href="https://example.com/original">원문</a>')
        spec=photo.make_spec(a,b,notice)
        spec["include_leadtime_overview"]=False
        self.assertTrue(photo.valid_spec(spec,b))
        pages=photo.prepare_pages(spec,notice)
        self.assertTrue(pages)
        self.assertTrue(all(x["type"]=="details" for x in pages))
        self.assertIn("HBM 가격·구매량 이미지 보고",photo.caption(pages[0]))
        self.assertTrue(any("https://example.com/original" in photo.caption(x) for x in pages))
        self.assertIn("288GB→192GB"," ".join(" ".join(x["lines"]) for x in pages))
        for page in pages:
            blob=photo.render(page)
            Image.open(io.BytesIO(blob)).verify()
            self.assertLess(len(blob),9_500_000)
        # A normal lead-time report still starts with its existing overview.
        normal=photo.make_spec(a,b,sample()[2])
        self.assertEqual(photo.prepare_pages(normal,normal["notice"])[0]["type"],"overview")

    def test_mixed_route_photo_ack_only_after_photo_and_text(self):
        path=delivery.ROUTES["rubin"][0]; before={"value":1}; repo=MemoryRepo(before)
        pages=[{"type":"details","lines":["actual"],"page":1,"total":1,"links":[],"as_of":"2026-11-30"}]
        send=Mock(side_effect=[{"message_id":101,"chat":{"id":1234}},
                               {"message_id":102,"chat":{"id":1234},"photo":[{"file_id":"sample"}]}])
        with patch.dict(os.environ,{"TELEGRAM_CHAT_ID":"1234"}),patch.object(delivery,"verify_rubin_recipient"),patch.object(photo,"render",return_value=b"\x89PNG\r\n\x1a\n"),patch.object(photo,"caption",return_value="report"):
            result=delivery.transact(repo,path,before,{"value":2},"unrelated text",send,photo_pages=pages)
        self.assertEqual([x.args[0] for x in send.call_args_list],["sendMessage","sendPhoto"])
        self.assertEqual(send.call_args_list[0].args[1]["text"],"unrelated text")
        self.assertEqual(result["leadtime_photo_message_ids"],[102])
        self.assertEqual(repo.state["value"],2)
        self.assertNotIn("_delivery",repo.state)

    def test_missing_photo_ack_holds_no_duplicate(self):
        path=delivery.ROUTES["rubin"][0];before={"value":1};repo=MemoryRepo(before)
        send=Mock(return_value={"message_id":100,"chat":{"id":1234}})
        with patch.dict(os.environ,{"TELEGRAM_CHAT_ID":"1234"}),patch.object(delivery,"verify_rubin_recipient"),patch.object(photo,"render",return_value=b"\x89PNG\r\n\x1a\n"),patch.object(photo,"caption",return_value="report"):
            with self.assertRaisesRegex(RuntimeError,"delivery not acknowledged"):
                delivery.transact(repo,path,before,{"value":2},"",send,photo_pages=[{}])
            self.assertEqual(repo.state["value"],1)
            self.assertEqual(repo.state["_delivery"]["status"],"uncertain")
            with self.assertRaisesRegex(RuntimeError,"duplicate prevention"):
                delivery.resume_one(repo,path,repo.state,send)
        self.assertEqual(send.call_count,1)

    def test_scope_and_no_message(self):
        path=delivery.ROUTES["samsung"][0];before={"value":1};repo=MemoryRepo(before);send=Mock()
        with self.assertRaisesRegex(RuntimeError,"only allowed"):
            delivery.transact(repo,path,before,{"value":2},"",send,photo_pages=[{}])
        self.assertEqual(repo.state,before)
        result=delivery.transact(repo,path,before,{"value":2},"",send)
        self.assertEqual(result["status"],"no_message_due")
        send.assert_not_called()

    def test_resume_only_pending_photo(self):
        path=delivery.ROUTES["rubin"][0]
        state={"value":1,"_delivery":{"status":"partial","next_chunk":1,
            "chunks":["already sent","<<<LEADTIME_PNG_1>>>"],"message_ids":[101],
            "candidate":{"value":2},"photo_pages":{"1":{}}}}
        repo=MemoryRepo(state);send=Mock(return_value={"message_id":102,"chat":{"id":1234},"photo":[{"file_id":"sample"}]})
        with patch.dict(os.environ,{"TELEGRAM_CHAT_ID":"1234"}),patch.object(delivery,"verify_rubin_recipient"),patch.object(photo,"render",return_value=b"\x89PNG\r\n\x1a\n"),patch.object(photo,"caption",return_value="report"):
            result=delivery.resume_one(repo,path,state,send)
        self.assertEqual(send.call_count,1)
        self.assertEqual(send.call_args.args[0],"sendPhoto")
        self.assertEqual(result["leadtime_photo_message_ids"],[102])

    def test_api_upload_is_multipart_without_network(self):
        response=Mock();response.__enter__=Mock(return_value=io.BytesIO(json.dumps({"ok":True,"result":{"message_id":101,"photo":[{"file_id":"sample"}]}}).encode()));response.__exit__=Mock(return_value=False)
        with patch.dict(os.environ,{"TELEGRAM_BOT_TOKEN":"unit-test-token"}),patch.object(delivery.urllib.request,"urlopen",return_value=response) as request:
            result=delivery.api("sendPhoto",{"chat_id":"1234","caption":"보고","parse_mode":"HTML","photo":b"\x89PNG\r\n\x1a\n"})
        req=request.call_args.args[0]
        self.assertTrue(req.get_header("Content-type").startswith("multipart/form-data; boundary="))
        self.assertIn(b'filename="leadtime.png"',req.data)
        self.assertIn(b"\x89PNG\r\n\x1a\n",req.data)
        self.assertEqual(result["message_id"],101)



class LeadtimeVisualReportRegression(unittest.TestCase):
    def actual_report(self):
        a,_,_=sample()
        b=copy.deepcopy(a)
        b["last_checked_at_kst"]="2026-12-01T06:38:11+09:00"
        b["fcbga_equipment_watch"]={"observations":{
            "equipment":{"normal_months":6,"reported_months":30,"as_of":"2026-11-25"},
            "japanese_parts":{"prior":"immediate_purchase","reported_months":6,"as_of":"2026-11-25"},
        }}
        history=[
            {"date":"2026-10-13","kind":"nvidia_quote","value":{"B300_weeks":32,"B200_weeks":[20,22]}},
            {"date":"2026-10-16","kind":"quick_ship","value":{"status":"closed","prior_weeks":[8,12],"reported_weeks":[30,32]}},
            {"date":"2026-10-22","kind":"price_direction","value":{"direction":"up","q2_2027_material_cost_quote":True}},
            {"date":"2026-11-03","kind":"oem_deposit","value":{"pct":50}},
        ]
        b["upstation_procurement_watch"]={"history":{x["kind"]:x for x in history}}
        notice=("\n".join([
            "<b>FC-BGA 생산장비 납기 급등 — 11/25 전자신문 보도</b>",
            "• 일부 가공장비: 약 6개월 → 약 30개월(+24개월, 5배). 전체 장비 평균·기판 납기 아님.",
            "• 구매의향서·선급금으로 장비 선점 시도. 정식 발주·실제 인도와 구분.",
            '<a href="https://www.etnews.com/20261125000352">보도 근거</a>',
            "",
            "<b>FC-BGA 상류 부품 조달 병목 — 동일 보도</b>",
            "• 일부 일본산 장비 부품: 즉시 구매 가능 → 약 6개월 조달.",
            "• 정밀모터·서보모터·제어기 등, 특정 부품사 미확인.",
            '<a href="https://www.etnews.com/20261125000352">보도 근거</a>',
            "",
            "<b>B300 조달 조건·납기 선행경보 — UpStation 날짜별 조사 보강</b>",
            "• 2026-10-13: 공급망 조사상 B300 약 32주, B200 20~22주.",
            "• 2026-10-16: 기존 8~12주 → 30~32주.",
            "• 2026-10-22: B200·B300 가격 상승, 원재료비 반영 견적.",
            "• 2026-11-03: OEM GPU 주문 선급금 약 50%.",
            "• 공급망 조사 기준, 모든 최종 고객 결제조건 아님.",
            '<a href="https://ai.upstation.io/">UpStation 원문</a>',
        ]))
        return a,b,notice

    def require_renderer(self):
        try:
            from PIL import Image
        except ImportError:
            if os.environ.get("GITHUB_WORKFLOW")=="Rubin HBM Telegram Watch":raise
            self.skipTest("Pillow unavailable on unrelated runner")
        if not Path(photo.FONT_PATH).is_file():
            if os.environ.get("GITHUB_WORKFLOW")=="Rubin HBM Telegram Watch":
                self.fail("required Korean font unavailable")
            self.skipTest("Korean font unavailable on unrelated runner")

    def test_actual_report_structured_charts_not_prose_only(self):
        self.require_renderer()
        a,b,notice=self.actual_report()
        spec=photo.make_spec(a,b,notice)
        self.assertTrue(photo.valid_spec(spec,b))
        changed=copy.deepcopy(b)
        changed["fcbga_equipment_watch"]["observations"]["equipment"]["reported_months"]=36
        self.assertFalse(photo.valid_spec(spec,changed))
        pages=photo.prepare_pages(spec,notice)
        cards=[c for p in pages[1:] for c in p["cards"]]
        by_title={c["title"]:c for c in cards}
        self.assertEqual(by_title["일부 FC-BGA 제조장비"]["rows"],[
            {"label":"통상 납기","values":[6,6]},{"label":"이번 보도","values":[30,30]}])
        self.assertEqual(by_title["일부 FC-BGA 제조장비"]["unit"],"개월")
        self.assertEqual(by_title["일부 일본산 장비 부품"]["right"],"약 6개월")
        self.assertEqual(by_title["일부 일본산 장비 부품"]["left"],"즉시 구매")
        self.assertEqual(by_title["공급업체 견적"]["rows"][0]["values"],[32,32])
        self.assertEqual(by_title["B300 신속 출하 경로"]["rows"][0]["values"],[8,12])
        self.assertEqual(by_title["B300 신속 출하 경로"]["rows"][1]["values"],[30,32])
        self.assertEqual(by_title["B200 · B300 가격 방향"]["value"],"가격 상승")
        self.assertEqual(by_title["OEM GPU 주문 선급금"]["value"],50)
        self.assertEqual(by_title["OEM GPU 주문 선급금"]["kind"],"percent")
        self.assertTrue(any("https://ai.upstation.io/" in photo.caption(p) for p in pages[1:]))
        self.assertTrue(any("모든 최종 고객 결제조건 아님" in " ".join(p["lines"]) for p in pages[1:]))
        # Every actual page renders with its own cards and facts, not a fake image acknowledgement.
        from PIL import Image
        for p in pages:
            blob=photo.render(p)
            im=Image.open(io.BytesIO(blob))
            self.assertLess(im.height,8800)
            im.verify()

    def test_overview_labels_each_bar_and_same_date_comparison(self):
        self.require_renderer()
        from PIL import ImageDraw
        a,b,notice=self.actual_report()
        page=photo.prepare_pages(photo.make_spec(a,b,notice),notice)[0]
        drawn=[]
        original=ImageDraw.ImageDraw.text
        def spy(draw,xy,value,*args,**kwargs):
            drawn.append(str(value))
            return original(draw,xy,value,*args,**kwargs)
        with patch.object(ImageDraw.ImageDraw,"text",spy):
            photo.render(page)
        self.assertGreaterEqual(drawn.count("현재 납기"),8)
        self.assertGreaterEqual(drawn.count("균형 납기"),8)
        self.assertIn("공통 축 0~60주",drawn)
        self.assertIn("동일 수치 기준일 · 주간 비교 보류",drawn)
        self.assertNotIn("악화 0  ·  개선 0  ·  유지 7  ·  기타 0",drawn)
        self.assertIn("56주",drawn)
        self.assertIn("12주",drawn)

    def test_no_mismatched_later_equipment_value_or_fake_zero(self):
        a,b,notice=self.actual_report()
        b["fcbga_equipment_watch"]["observations"]["equipment"]["reported_months"]=36
        sections=photo.notice_sections(notice)
        charts=photo.section_charts(sections[0],photo.detail_data(b))
        self.assertFalse(any(c.get("kind")=="bars" and c.get("rows",[])[-1]["values"]==[36,36] for c in charts))
        part_charts=photo.section_charts(sections[1],photo.detail_data(b))
        self.assertEqual(part_charts[0]["kind"],"transition")
        self.assertNotIn("0개월",str(part_charts))


if __name__=="__main__":
    unittest.main()
