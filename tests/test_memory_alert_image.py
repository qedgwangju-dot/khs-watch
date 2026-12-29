import json
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"scripts"))
import memory_alert_image as m


class MemoryImageRouteTests(unittest.TestCase):
    def test_only_primary_is_image_even_with_apple_and_buds_without_markers(self):
        primary="<b>[메모리 수급]</b>\n• 가격 +10%"
        other="<b>[Apple 메모리 조달]</b>\n• 기존 텍스트\n"+m.BREAK+"\n<b>[Buds On]</b>"
        raw=primary+"\n\n"+other+"\n"
        canonical,image,tail,mode=m.split_guarded(raw,primary,lambda x:x)
        self.assertEqual(canonical,raw)
        self.assertEqual(image,primary)
        self.assertEqual(tail,other)
        self.assertEqual(mode,"mixed")
        self.assertNotIn("Apple",image)
        self.assertNotIn("Buds",image)

    def test_currency_canonical_unchanged_and_shared_basis_preserved(self):
        def enforce(x):
            return x.replace("10달러","10달러(약 13,000원)")+"\n환율 기준: USD/KRW 1300원\n"
        primary="■ 10달러"
        raw=primary+"\n\nApple 10달러\n"
        combined,image,other,mode=m.split_guarded(raw,primary,enforce)
        self.assertEqual(combined,enforce(raw))
        self.assertIn("10달러(약 13,000원)",image)
        self.assertIn("환율 기준:",image)
        self.assertIn("환율 기준:",other)
        self.assertNotIn(m.BOUNDARY,combined+image+other)

    def test_no_main_or_bad_boundary_never_converts_auxiliary(self):
        for primary in ("","different body"):
            combined,image,other,mode=m.split_guarded("Apple only\n",primary,lambda x:x)
            self.assertEqual(image,"")
            self.assertEqual(other,"Apple only")
            self.assertEqual(combined,"Apple only\n")

    def test_image_only(self):
        _,image,other,mode=m.split_guarded("■ GPU\n","■ GPU\n",lambda x:x)
        self.assertEqual((image,other,mode),("■ GPU","","image_only"))

    def test_plan_mixed_and_fallback_before_send(self):
        with tempfile.TemporaryDirectory() as td:
            root=pathlib.Path(td)
            text="main\n\nApple"
            (root/m.ROUTE.name).write_text(json.dumps({"digest":m.digest(text),"image_html":"main",
                "other_html":"Apple","route":"mixed"}),encoding="utf-8")
            def render(body,out):
                self.assertEqual(body,"main")
                return [{"path":"example.png","caption":"원문"}]
            result=m.build_plan(text,root,render)
            self.assertEqual([p["kind"] for p in result],["photo","text"])
            self.assertEqual(result[-1]["text"],"Apple")
            def fail(*args): raise OSError("no font")
            with self.assertRaisesRegex(RuntimeError,"PNG quality gate"):
                m.build_plan(text,root,fail)
            with self.assertRaisesRegex(RuntimeError,"PNG quality gate"):
                m.build_plan("changed",root,render)

    def test_legacy_text_split_unchanged(self):
        self.assertEqual(m.split_message("a\n"+m.BREAK+"\nb\nc"),["a","b\nc"])

    def test_photo_and_album_requests_and_receipts(self):
        with tempfile.TemporaryDirectory() as td:
            p=pathlib.Path(td)/"report.png"
            p.write_bytes(b"fake-image-test")
            one={"kind":"photo","pages":[{"path":str(p),"caption":"원문"}]}
            album={"kind":"photo","pages":one["pages"]*2}
            q=m.make_request("test-token","-123",one)
            self.assertTrue(q.full_url.endswith("/sendPhoto"))
            self.assertIn(b'name="photo"',q.data)
            q=m.make_request("test-token","-123",album)
            self.assertTrue(q.full_url.endswith("/sendMediaGroup"))
            self.assertIn(b"attach://p0",q.data)
            good={"chat":{"id":-123},"message_id":1,"photo":[{"file_id":"test"}]}
            self.assertEqual(m.validate_response({"ok":True,"result":good},one,"-123"),[1])
            self.assertEqual(m.validate_response({"ok":True,"result":[good,{**good,"message_id":2}]},album,"-123"),[1,2])
            for result in ({"ok":False},{"ok":True,"result":{**good,"chat":{"id":-456}}},
                           {"ok":True,"result":{**good,"photo":[]}},{"ok":True,"result":{**good,"message_id":0}}):
                with self.assertRaises(RuntimeError):
                    m.validate_response(result,one,"-123")
            with self.assertRaises(RuntimeError):
                m.validate_response({"ok":True,"result":[good]},album,"-123")
            self.assertEqual(m.validate_response({"ok":True,"result":good},one,"@name",-123),[1])
            self.assertEqual(m.validate_response({"ok":True,"result":{"chat":{"id":-123},"message_id":3}},
                             {"kind":"text","text":"Apple"},"-123"),[3])

    def test_html_source_labels_and_numeric_text_not_dropped(self):
        source='<b>[GPU]</b>\n• +19% → -8% 70억달러(약 9조원)\n• <a href="https://example.org/a?x=1&amp;y=2">원문 자료</a>'
        parsed=list(m.parsed_lines(source))
        self.assertEqual(parsed[1][0],"• +19% → -8% 70억달러(약 9조원)")
        self.assertEqual(parsed[2][1],[("원문 자료","https://example.org/a?x=1&y=2")])
        self.assertIn("https://example.org/a?x=1&amp;y=2",m._caption(parsed[2][1],1,1))


class MemoryImageRenderingTests(unittest.TestCase):
    def test_real_png_long_korean_report_and_sources(self):
        try:
            from PIL import Image
            fonts=m._fonts()
        except (ImportError,FileNotFoundError):
            self.skipTest("optional renderer dependency unavailable; production will use text fallback")
        with tempfile.TemporaryDirectory() as td:
            primary=("<b>[GPU 실제 임대 거래지수 — 모델별 수급 변화]</b>\n"
                     "관측일: 2026-11-30\n"
                     "• B300: 10.81달러(약 14,000원) / -3.4% / -12.2%\n"
                     +"• 가격과 실제 주문을 구분합니다. 신규 계약은 추정이며 기존 수치는 유지합니다.\n"*45
                     +'• <a href="https://example.org/original">원문 자료</a>')
            pages=m.render_pages(primary,pathlib.Path(td))
            self.assertGreater(len(pages),1)
            for p in pages:
                with Image.open(p["path"]) as im:
                    self.assertEqual(im.format,"PNG")
                    self.assertEqual(im.width,m.WIDTH)
                    self.assertLessEqual(im.height,m.MAX_HEIGHT)
                    self.assertLess(im.width+im.height,10000)
                self.assertLess(pathlib.Path(p["path"]).stat().st_size,9500000)
            self.assertEqual(sum("https://example.org/original" in p["caption"] for p in pages),1)
            from PIL import ImageDraw
            draw=ImageDraw.Draw(Image.new("RGB",(m.WIDTH,10)))
            original="한글 숫자 1,580억달러(약 210조원) "+"x"*500
            wrapped=m._wrap(draw,original,fonts["body"],m.WIDTH-2*m.PAD-20)
            self.assertEqual("".join(wrapped),original)
            self.assertTrue(all(draw.textlength(x,font=fonts["body"])<=m.WIDTH-2*m.PAD-20 for x in wrapped))



class DashboardChartTests(unittest.TestCase):
    def test_qualitative_alert_only_dated_reference_no_fabricated_trend(self):
        source="<b>[메모리 수급 변화 감지]</b>\n조회 2026-12-02 12:57 KST · 핵심 변화 1건\n한눈에: NAND/eSSD 공급 변화\n• NAND·기업용 SSD 가격·수급 변화\n검증: 보도"
        state={"trendforce_3q4q_pace":{"source":"TrendForce","as_of":"2026-09",
            "source_url":"https://www.trendforce.com/presscenter/news/20260930-13258.html",
            "q3_total_nand_min_pct":18,"q3_total_nand_max_pct":23,
            "q4_total_nand_min_pct":15,"q4_total_nand_max_pct":20,
            "q4_enterprise_ssd_min_pct":23,"q4_enterprise_ssd_max_pct":28}}
        self.assertEqual(m.dashboard_charts(source,{}),[])
        charts=m.dashboard_charts(source,state)
        self.assertEqual(len(charts),1)
        self.assertEqual(charts[0]["kind"],"range")
        self.assertIn("신규 실측 아님",charts[0]["basis"])
        self.assertEqual(charts[0]["rows"],[("전체 NAND · 3Q",18,23),("전체 NAND · 4Q",15,20),("기업용 SSD · 4Q",23,28)])
        self.assertEqual(m.dashboard_charts("일반 뉴스",state),[])
        with tempfile.TemporaryDirectory() as td:
            try:
                from PIL import Image
                m._fonts()
            except (ImportError,FileNotFoundError):
                self.skipTest("optional renderer dependency unavailable")
            with patch.object(m,"dashboard_charts",return_value=charts):
                pages=m.render_pages(source,pathlib.Path(td))
            self.assertTrue(any("trendforce.com" in p["caption"] for p in pages))
            for p in pages:
                with Image.open(p["path"]) as im:
                    self.assertEqual(im.format,"PNG")
                    self.assertLessEqual(im.height,m.MAX_HEIGHT)

    def test_gpu_exact_same_basis_rows_only(self):
        source=("<b>[GPU 실제 임대 거래지수 — 모델별 수급 변화]</b>\n"
                "관측일: 2026-11-30\n"
                "• H200: 6.70달러(약 9,000원) / +9.5% / +18.8%\n"
                "• B300: 10.81달러(약 14,000원) / -3.4% / -12.2%")
        charts=m.dashboard_charts(source,{})
        self.assertEqual(len(charts),1)
        self.assertEqual(charts[0]["kind"],"gpu")
        self.assertEqual(charts[0]["rows"][0],("H200","6.70달러(약 9,000원)",9.5,18.8))
        self.assertEqual(charts[0]["rows"][1][2:],(-3.4,-12.2))
        self.assertEqual(m.dashboard_charts("B300: -12.2%",{}),[])



    def test_dec4_chart_all_six_rows_and_market_share(self):
        rows=[(2023,1180,34.6,"과거값"),(2024,1723,46.0,"과거값"),(2025,2138,24.1,"과거값"),
              (2026,2816,31.7,"추정"),(2027,3645,29.5,"전망"),(2028,4020,10.3,"전망")]
        source="<b>[TrendForce AI 서버 출하·설비투자 전망 하향 — 12/4]</b>\n"+"\n".join(
            f"• {year}: {units:,}천 대 / +{growth:.1f}% / {phase}" for year,units,growth,phase in rows)
        source+="\n"+m.BREAK+"\n<b>[샌디스크 NAND 수요·기업용 SSD 계약 — 12/2 UBS]</b>\n한눈에: <b>데이터센터 NAND 시장 비중 약 50% → 1~2년 내 약 60% 전망</b>"
        charts=m.dashboard_charts(source,{})
        self.assertEqual(charts[0]["kind"],"shipments")
        self.assertEqual(charts[0]["rows"],rows)
        self.assertEqual(charts[1]["kind"],"nand_share")
        self.assertEqual(charts[1]["rows"],[("현재 추정",50),("1~2년 전망",60)])
        self.assertNotIn("shipments",[x["kind"] for x in m.dashboard_charts(source.replace("4,020천 대","9,020천 대"),{})])
        try:
            from PIL import Image
            m._fonts()
        except (ImportError,FileNotFoundError):
            self.skipTest("optional renderer dependency unavailable")
        with tempfile.TemporaryDirectory() as td:
            with patch.object(m,"dashboard_charts",return_value=charts):
                pages=m.render_pages(source,pathlib.Path(td))
            for p in pages:
                with Image.open(p["path"]) as im:
                    self.assertEqual(im.format,"PNG")
                    self.assertLessEqual(im.height,m.MAX_HEIGHT)



    def test_nomura_signed_annual_forecast_chart(self):
        source=("<b>[노무라 범용 D램 평균판매단가·장기계약 상하한 — 12/3]</b>\n"
                "• 범용 D램 ASP 2026F: +317%\n• 범용 D램 ASP 2027F: +35%\n• 범용 D램 ASP 2028F: -4%")
        charts=m.dashboard_charts(source,{})
        self.assertEqual(charts[0]["kind"],"nomura_asp")
        self.assertEqual(charts[0]["rows"],[("2026F",317),("2027F",35),("2028F",-4)])
        self.assertIn("원본 리서치 미확인",charts[0]["basis"])
        self.assertEqual(m.dashboard_charts(source.replace("• 범용 D램 ASP 2027F: +35%",""),{}),[])
        try:
            from PIL import Image
            m._fonts()
        except (ImportError,FileNotFoundError):
            self.skipTest("optional renderer dependency unavailable")
        with tempfile.TemporaryDirectory() as td:
            with patch.object(m,"dashboard_charts",return_value=charts):
                pages=m.render_pages(source,pathlib.Path(td))
            for p in pages:
                with Image.open(p["path"]) as im:
                    self.assertEqual(im.format,"PNG")
                    self.assertLessEqual(im.height,m.MAX_HEIGHT)



    def test_weekly_radar_all_seven_comparison(self):
        source=("<b>[TrendForce 주간 AI 부품 수급·납기 변화]</b>\n"
                "• GPU: 30~45주 → 30~40주 / 균형\n• CPU: 25~30주 → 25주 / 부족\n"
                "• DRAM: 18주 → 16주 / 부족\n• eSSD: 16주 → 12주 / 완화\n"
                "• HDD: 50주 → 50주 / 심각한 부족\n• ABF: 48~56주 → 48~56주 / 심각한 부족\n"
                "• MLCC: 40주 → 40주 / 심각한 부족")
        charts=m.dashboard_charts(source,{})
        self.assertEqual(charts[0]["kind"],"radar_weeks")
        self.assertEqual(len(charts[0]["rows"]),7)
        self.assertEqual(charts[0]["rows"][2],("DRAM",18,18,16,16,"부족"))
        self.assertIn("유료 원표 미확인",charts[0]["basis"])
        self.assertNotIn("radar_weeks",[x["kind"] for x in m.dashboard_charts(source.replace("• MLCC: 40주 → 40주 / 심각한 부족",""),{})])
        try:
            from PIL import Image
            m._fonts()
        except (ImportError,FileNotFoundError):
            self.skipTest("optional renderer dependency unavailable")
        with tempfile.TemporaryDirectory() as td:
            with patch.object(m,"dashboard_charts",return_value=charts):
                pages=m.render_pages(source,pathlib.Path(td))
            for p in pages:
                with Image.open(p["path"]) as im:self.assertLessEqual(im.height,m.MAX_HEIGHT)



    def test_jpm_current_values_and_bounds(self):
        source=("<b>[JP모건 메모리 가격 정점·LTA·HBM 수익성 — 12/12]</b>\n"
                "• 범용 DRAM 연간 ASP: 2027년 +38% → 2028년 -10% (-48%p).\n"
                "• HBM 연간 ASP: 2027년 +96% → 2028년 +15% (-81%p).\n"
                "• NAND 연간 ASP: 2027년 +24% → 2028년 -23% (-47%p).\n"
                "• 장기계약 비트 출하 비중: DRAM 50% 초과 / NAND 40% 초과(시장 추정).\n"
                "• NAND 2028년 ASP: 장기계약 -14% / 비장기계약 -31%(전망).\n"
                "• 5개사 현금배분 비율: 2024~2026년 40% → 2027~2028년 60%(약).")
        charts=m.dashboard_charts(source,{})
        self.assertEqual(charts[0]["rows"],[("범용 DRAM",38,-10),("HBM",96,15),("NAND",24,-23)])
        self.assertEqual(charts[1]["rows"],[("NAND ASP",-14,-31)])
        self.assertTrue(charts[2]["lower"])
        self.assertFalse(charts[2]["delta"])
        self.assertEqual(charts[3]["rows"],[("현금배분 비율",40,60)])
        with self.assertRaisesRegex(ValueError,"incomplete"):
            m.dashboard_charts(source.replace("• NAND 연간 ASP: 2027년 +24% → 2028년 -23% (-47%p).\n",""),{})
        with self.assertRaisesRegex(ValueError,"delta_mismatch"):
            m.dashboard_charts(source.replace("-48%p","-40%p"),{})
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            with patch.object(m,"dashboard_charts",return_value=charts):
                pages=m.render_pages(source,pathlib.Path(td))
            self.assertTrue(pages)
            for p in pages:
                with Image.open(p["path"]) as im:
                    self.assertEqual(im.format,"PNG")
                    self.assertLessEqual(im.height,m.MAX_HEIGHT)
                    im.verify()

    def test_generic_pairs_no_fabricated_values(self):
        source="• HBM 가격 상승률: +19% → -8%.\n• DRAM 탑재량: 19GB → 39GB.\n• 시나리오 20% → 30%.\n• 서로 다른 단위: 10GB → 20TB."
        charts=m.current_comparison_charts(source)
        self.assertEqual([c["rows"] for c in charts],[[("HBM 가격 상승률",19,-8)],[("DRAM 탑재량",19,39)]])
        self.assertEqual(m.current_comparison_charts("• 신규 자료 없음"),[])
        ranges=m.current_comparison_charts("• NAND 계약가: +15~20% → +8~13%.")
        self.assertEqual(ranges[0]["kind"],"comparison_range")
        self.assertEqual(ranges[0]["rows"],[("NAND 계약가",15,20,8,13)])


    def test_nand_dec12_charts_require_complete_source_rows(self):
        source=("<b>[NAND 증설 검토·웨이퍼 투입량·현물가격 — 12/12 보강]</b>\n"
                "<b>① 512Gb TLC 현물 호가 — 공식 관측</b>\n"
                "• NAND 현물 호가 11/30: 12.659달러(약 16,780원)\n"
                "• NAND 현물 호가 12/07: 10.069달러(약 13,346원)\n"
                "<b>② 웨이퍼 투입량 — 분기당 장수</b>\n"
                "• YMTC 분기 투입량: 2026년 1Q 345,000장 → 2027년 4Q 666,000장(+93.0%).\n"
                "• SK하이닉스 분기 투입량: 2024년 1Q 525,000장 → 2026년 1Q 450,000장(-14.3%).\n"
                "• SK하이닉스 분기 전망: 2026년 1Q 450,000장 → 2027년 4Q 450,000장(0.0%).\n"
                "• 2027년 4Q 투입량 비교: SK하이닉스 450,000장 / YMTC 666,000장(+48.0%).\n"
                "<b>③ 2026년 3Q NAND 비트 출하·매출 점유율</b>\n"
                "• 비트 출하 점유율: 삼성전자 24% / SK하이닉스 21% / YMTC 16%.\n"
                "• 매출 점유율: 삼성전자 28% / SK하이닉스 19% / YMTC 13%.")
        charts=m.nand_dec12_charts(source)
        self.assertEqual(len(charts),5)
        self.assertEqual(charts[0]["rows"],[("512Gb TLC",12.659,10.069)])
        self.assertEqual(charts[1]["rows"][0],("YMTC  +93.0%",345000,666000))
        self.assertEqual(charts[3]["rows"],[("2027년 4Q 전망",450000,666000)])
        self.assertEqual(charts[4]["rows"],[("삼성전자",24,28),("SK하이닉스",21,19),("YMTC",16,13)])
        for bad in (source.replace("666,000장(+93.0%)","666,000장(+91.0%)"),
                    source.replace("• NAND 현물 호가 12/07: 10.069달러(약 13,346원)\n","")):
            with self.assertRaises(ValueError):m.nand_dec12_charts(bad)
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            with patch.object(m,"dashboard_charts",return_value=charts):
                pages=m.render_pages(source,pathlib.Path(td))
            for p in pages:
                with Image.open(p["path"]) as im:
                    self.assertEqual(im.format,"PNG");self.assertLessEqual(im.height,m.MAX_HEIGHT);im.verify()


    def test_dec13_revision_price_flow_strict(self):
        source=("<b>[메모리 전망 하향·가격·지역별 주문 — 12/13 보강]</b>\n"
                "<b>① JP모건 기존 전망 대비 하향 — 재전달 자료</b>\n"
                "• 2028년 범용 DRAM 수정: +7% → -10% (-17%p).\n"
                "• 2028년 NAND 수정: -4% → -23% (-19%p).\n"
                "<b>② DDR4 8Gb 현물 호가 — 공식 관측</b>\n"
                "• DDR4 현물 호가 12/02: 41.57달러(약 55,000원)\n"
                "• DDR4 현물 호가 12/08: 40.80달러(약 54,000원)\n"
                "• DDR4 주간 변동률: -1.85%. 12/9 발표.\n"
                "<b>③ 128Gb MLC 고정거래가격 — 월간 비교</b>\n"
                "• MLC 계약가격 10월: 30.61달러(약 40,000원)\n"
                "• MLC 계약가격 11월: 28.17달러(약 37,000원)\n"
                "• MLC 월간 변동률: -7.97%.\n"
                "<b>④ 지역별 주문 흡수 차이 — 11/25 공식 조사</b>\n"
                "• 서버 DRAM: 중국 일부 CSP의 2027년 비장기계약 비트 수요 축소 → 북미 CSP가 잔여 공급 흡수.\n"
                "• 기업용 SSD: 중국 CSP의 2027년 주문 감소 → 북미 CSP 추가 주문이 감소분에 미달.\n"
                "<b>⑤ 번스타인 12/7 전망·목표주가 보강</b>\n"
                "• 삼성전자 목표주가: 440,000원 → 230,000원 (-47.7%). 시장수익률 상회 유지.\n"
                "• SK하이닉스 목표주가: 2,700,000원 → 1,600,000원 (-40.7%). 시장수익률 상회 유지.\n"
                "• 마이크론 목표주가 기존: 1,300달러(약 170만원)\n"
                "• 마이크론 목표주가 수정: 760달러(약 100만원)\n"
                "• 마이크론 목표주가 하향률: -41.5%.")
        charts=m.dec13_detail_charts(source)
        self.assertEqual(len(charts),6)
        self.assertEqual(charts[0]["rows"],[("2028년 범용 DRAM",7,-10),("2028년 NAND",-4,-23)])
        self.assertEqual(charts[1]["rows"],[("DDR4 8Gb 3200",41.57,40.80)])
        self.assertEqual(charts[2]["rows"],[("메모리카드·USB용",30.61,28.17)])
        self.assertEqual(charts[3]["kind"],"order_split")
        self.assertEqual(charts[5]["rows"],[("마이크론",1300,760)])
        for bad in (source.replace("-17%p","-10%p"),source.replace("40.80달러","40.08달러"),
                    source.replace("<b>② DDR4 8Gb 현물 호가 — 공식 관측</b>\n",""),
                    source.replace("북미 CSP 추가 주문이 감소분에 미달","북미 CSP 전량 흡수")):
            with self.assertRaises(ValueError):m.dec13_detail_charts(bad)
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            with patch.object(m,"dashboard_charts",return_value=charts):
                pages=m.render_pages(source,pathlib.Path(td))
            self.assertTrue(pages)
            for p in pages:
                with Image.open(p["path"]) as img:
                    self.assertEqual(img.format,"PNG");self.assertLessEqual(img.height,m.MAX_HEIGHT);img.verify()


class JPM2027ImageRegressionTests(unittest.TestCase):
    SOURCE = ("<b>[메모리 전망 하향·가격·지역별 주문 — 12/13 보강]</b>\n"
              "한눈에: <b>2027 DRAM +29% → +38% (+9%p)</b>\n"
              "<b>⑧ JP모건 2027년 ASP 상향·수급 전환 — 12/12 전망 보충</b>\n"
              "• 2027년 범용 DRAM 수정: +29% → +38% (+9%p).\n"
              "• DRAM 수급 방향: 2026~2027년 공급 부족 → 2028년 수급 균형 전망.\n"
              "• NAND 수급 방향: 2026~2027년 공급 부족 → 2028년 소폭 공급과잉 전망.\n"
              "• 은행 원본 미확인; 수급률·비트 물량 원표 미확보.")

    def test_revision_and_flow_required_and_rendered(self):
        from PIL import Image
        charts=m.dec13_detail_charts(self.SOURCE)
        self.assertEqual([c["kind"] for c in charts],["comparison","order_split"])
        self.assertEqual(charts[0]["rows"],[("2027년 범용 DRAM",29,38)])
        self.assertEqual(charts[1]["rows"][1][2],"2028년 소폭 공급과잉 전망")
        for bad in (self.SOURCE.replace("(+9%p).","(+8%p)."),
                    self.SOURCE.replace("+29% → +38% (+9%p).","+28% → +38% (+10%p)."),
                    self.SOURCE.replace("2028년 소폭 공급과잉 전망.","2028년 수급 부족 전망.")):
            with self.assertRaises(ValueError):m.dec13_detail_charts(bad)
        with tempfile.TemporaryDirectory() as td:
            with patch.object(m,"dashboard_charts",return_value=charts):
                pages=m.render_pages(self.SOURCE,pathlib.Path(td))
            self.assertTrue(pages)
            for p in pages:
                with Image.open(p["path"]) as im:
                    self.assertEqual(im.format,"PNG")
                    self.assertEqual(im.width,m.WIDTH)
                    self.assertLessEqual(im.height,m.MAX_HEIGHT)
                    im.verify()

    def test_explicit_comparison_cannot_degrade_to_text_only(self):
        value="<b>[메모리 수급 변화 감지]</b>\n• 계약가격: 100원 → 120원."
        self.assertTrue(m._requires_explicit_numeric_chart(value))
        self.assertEqual(m.current_comparison_charts(value)[0]["rows"],[("계약가격",100,120)])
        self.assertFalse(m._requires_explicit_numeric_chart("• 예시: 100원 → 120원."))
        with tempfile.TemporaryDirectory() as td:
            with patch.object(m,"dashboard_charts",return_value=[]):
                with self.assertRaisesRegex(ValueError,"explicit_numeric_comparison_missing_chart"):
                    m.render_pages(value,pathlib.Path(td))



class Dec21EvidenceImageTests(unittest.TestCase):
    def test_data_integrity_and_render(self):
        from scripts import memory_spot_cycle_watch as w
        from PIL import Image
        tf="\n".join(w._dec21_report("trend_id"))
        spot="\n".join(w._dec21_report("spot_id"))
        omdia="\n".join(w._dec21_report("omdia_id"))
        charts=m.dec21_evidence_charts(tf+m.BREAK+spot)
        self.assertEqual(len(charts),5)
        self.assertEqual(charts[0]["risk_rows"],[0,1])
        self.assertEqual(charts[2]["rows"][0],("DDR5 16Gb",-14.6))
        self.assertEqual(charts[2]["rows"][-1],("RDIMM 32GB · 주간",-12.78))
        self.assertEqual(charts[3]["rows"][0][1:],(61.5,52.5))
        for bad in (tf.replace("소폭 공급과잉(목차)","심각한 공급 부족"),spot.replace("52.5달러","52.0달러"),omdia.replace("12,748억달러","12,478억달러")):
            with self.assertRaises(ValueError):m.dec21_evidence_charts(bad)
        c=m.dec21_evidence_charts(omdia)
        self.assertEqual(len(c),6)
        self.assertEqual(c[-3]["rows"][-1],("2030",12748.0))
        with tempfile.TemporaryDirectory() as td:
            for body in (tf+m.BREAK+spot,omdia):
                pages=m.render_pages(body,pathlib.Path(td))
                self.assertTrue(pages)
                for p in pages:
                    with Image.open(p["path"]) as im:
                        self.assertEqual(im.format,"PNG")
                        self.assertEqual(im.width,m.WIDTH)
                        self.assertLessEqual(im.height,m.MAX_HEIGHT)
                        im.verify()



class TFAIRevisionImageTests(unittest.TestCase):
    @staticmethod
    def fixture():
        from scripts import memory_spot_cycle_watch as w
        return w._tf_ai_report({"date":w.TF_AI_DATE,"prior_date":"2026-12-04","rates":w.TF_AI_FIRST,
            "initial":True,"grade":"회귀검사 자료 · 실제 송출 아님","sources":[w.TF_AI_EN,w.TF_AI_CHART]},w.TF_AI_BASE)
    def test_numeric_bands_and_render(self):
        from PIL import Image
        body=self.fixture()
        charts=m.tf_ai_revision_charts(body)
        self.assertEqual(len(charts),2)
        self.assertEqual(charts[0]["rows"][2],("2027 신규",28,29,False,True))
        self.assertEqual(charts[1]["rows"][0],("2026",31,32,False,False))
        for bad in (body.replace("2027년 신규 전망: +28~29%.","2027년 신규 전망: +28~30%."),
                    body.replace("2027년 수정폭: 약 -2~-1%p.","2027년 수정폭: -3~-1%p."),
                    body.replace("2026년 신규 추정: +31~32%.",""),
                    body.replace("2027년 최초 비교 전망: 약 +36%.","")):
            with self.assertRaises(ValueError):m.tf_ai_revision_charts(bad)
        with tempfile.TemporaryDirectory() as td:
            pages=m.render_pages(body,pathlib.Path(td))
            self.assertTrue(pages)
            for p in pages:
                with Image.open(p["path"]) as im:
                    self.assertEqual(im.format,"PNG")
                    self.assertEqual(im.width,m.WIDTH)
                    self.assertLessEqual(im.height,m.MAX_HEIGHT)
                    im.verify()



class Dec29ImageTests(unittest.TestCase):
    def test_ranges_and_mix_denominator(self):
        from scripts import memory_spot_cycle_watch as w
        from PIL import Image
        price="\n".join(w._dec29_report("price"))
        mix="\n".join(w._dec29_report("mix"))
        cs=m.dec29_evidence_charts(price+m.BREAK+mix)
        self.assertEqual(len(cs),3)
        self.assertEqual(cs[0]["rows"][-1],("전체 NAND",8,13,-8,-3))
        self.assertEqual(cs[2]["rows"][-2],("샌디스크",43.5))
        self.assertEqual(cs[2]["maximum"],100)
        stale={"trendforce_3q4q_pace":{"source":"TrendForce","as_of":"2026-09","source_url":"https://www.trendforce.com/presscenter/news/20260930-13258.html","q4_total_nand_min_pct":15,"q4_total_nand_max_pct":20}}
        self.assertFalse(any(c["kind"]=="range" for body in (price,mix) for c in m.dashboard_charts(body,state=stale)))
        for bad in (price.replace("-8~-3%","-7~-3%"),mix.replace("비중 43.5%.","비중 54.5%."),mix.replace("110.31억달러","110.13억달러")):
            with self.assertRaises(ValueError):m.dec29_evidence_charts(bad)
        with tempfile.TemporaryDirectory() as td:
            for body in (price,mix):
                pages=m.render_pages(body,pathlib.Path(td))
                self.assertTrue(pages)
                for page in pages:
                    with Image.open(page["path"]) as im:
                        self.assertEqual(im.format,"PNG")
                        self.assertEqual(im.width,m.WIDTH)
                        self.assertLessEqual(im.height,m.MAX_HEIGHT)
                        im.verify()

if __name__=="__main__":
    unittest.main()
