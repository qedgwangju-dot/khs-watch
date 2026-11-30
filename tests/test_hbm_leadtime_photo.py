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


if __name__=="__main__":
    unittest.main()
