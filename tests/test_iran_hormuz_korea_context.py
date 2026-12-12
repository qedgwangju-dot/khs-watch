import copy, datetime as dt, json, tempfile, unittest
from pathlib import Path
from scripts import iran_hormuz_korea_context as k
from scripts import iran_hormuz_visual as v

class KoreaContextTests(unittest.TestCase):
    def test_scope_and_calculation(self):
        self.assertEqual(len(k.SECTORS),13)
        for name in ("신라교역","동원수산","동양고속","천일고속","HC보광산업","대한유화","S-OIL"):
            if name=="S-OIL":continue # existing global renderer already covers it
            self.assertTrue(any(name in x[2] for x in k.SECTORS))
        self.assertAlmostEqual(k.savings(353.34406,20),70.668812)
        self.assertEqual(k.savings(1000,15),150)
        self.assertAlmostEqual(k.pct(178,127),-28.6516853933)
    def test_logistics_scopes_and_sensitivity(self):
        a=k.LOGISTICS_EVIDENCE
        self.assertAlmostEqual(k.savings(a["cj"]["cost_eok"][1],10),2.373)
        self.assertEqual(a["sebang"]["period"],"2026.06")
        self.assertEqual(a["hanjin"]["land_oil_eok"],12.24)
        self.assertAlmostEqual(k.pct(*a["intergis"]["prices"]),17.1979,places=3)
    def test_policy_parse(self):
        raw="<h1>13 차 최고가격</h1> 등록일 2026-12-11 산업통상부 12 월 12 일(토) 00 시부터 적용 13 차 석유 최고가격 휘발유 1,724 원, 경유 1,713 원, 등유 1,320 원 향후 2 주간 적용 휘발유의 수출 허용한도는 기존 100%에서 110%로, 경유는 110%에서 120%"
        a=k.policy_parse(raw,k.POLICY13,dt.date(2026,12,13))
        self.assertEqual(a["caps"],[1724,1713,1320]);self.assertEqual(a["effective"],"2026-12-12")
        self.assertEqual(a["export"],[[100,110],[110,120]])
        with self.assertRaises(ValueError):k.policy_parse(raw,"https://example.com/x",dt.date(2026,12,13))
    def test_silla_units(self):
        raw="SILLA CO.,LTD 3. 원재료 및 생산설비 (단위 : 천원) 원양어업 재료 유류 선박용연료 35,334,406 96% (단위 : 천원) 디젤오일 1,468/KL 919/KL 1,005/KL 3) 생산능력"
        a=k.parse_cost(raw,"silla","2026.09",k.SILLA)
        self.assertEqual(a["prices"],[919,1468]);self.assertAlmostEqual(a["purchase_eok"],353.34406)
        with self.assertRaises(ValueError):k.parse_cost(raw,"silla","2027.03",k.SILLA)
    def test_future_filing_not_invented(self):
        now=dt.datetime(2027,5,15,tzinfo=dt.timezone.utc)
        raw='<a href="/filings/silla-coltd/interim-quarterly-report/2027/99/">분기보고서 (2027.03)</a>'
        self.assertEqual(k.discover_filings(raw,"silla-coltd",now)[0][0],"2027.03")
    def test_three_pages_preserve_original_manifest(self):
        context={"policy":{**k.BASE_POLICY,"discovery":"목록 미확인","within_stated_window":True},"costs":copy.deepcopy(k.BASE_COSTS),"ytd":{"memo_pct":36.91},"international_reference":k.INTERNATIONAL}
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);v.make_pages("기존 경보","<b>기존 경보</b>",[v.series("테스트","원",["a","b"],[1,2],"fixture")],[],root)
            old=json.loads((root/(v.PREFIX+"_manifest.json")).read_text())["pages"][0]
            k.append_pages(context,root)
            data=json.loads((root/(v.PREFIX+"_manifest.json")).read_text())
            self.assertEqual(old,data["pages"][0])
            self.assertEqual([x["korea_sections"][0] for x in data["pages"][1:]],["policy","cost","sectors"])
            self.assertTrue(all((root/x["file"]).exists() for x in data["pages"]))
            self.assertEqual(len(data["pages"]),4)
