"""Run 1039 regression: unresolved diplomatic and retrospective headlines must not default to red."""
import copy
import unittest

import war_peace_reconstruction_watch_integrity as stage
import war_peace_reconstruction_watch_two_color as presentation


RUN_1039_NEUTRAL_ARTICLES = (
    {
        "id": "c425f8ab4cabd5a135dc",
        "title_original": "Accused fraudster used as conduit to Iran met with Vance and Bessent",
        "title_ko": "이란으로의 전달 수단으로 이용된 사기꾼이 Vance와 Bessent를 만났습니다.",
        "description": (
            "The administration pursued a diplomatic breakthrough. Regional sources discussed Iran negotiations."
        ),
        "tags": ["종전·협상"],
        "body_verified": False,
        "classification_color": "",
    },
    {
        "id": "b7c8b7f7b860a06d7071",
        "title_original": "[2026결산] 이란전쟁부터 중간선거 패배까지…올해도 세계 뒤흔든 트럼프",
        "title_ko": "[2026결산] 이란전쟁부터 중간선거 패배까지…올해도 세계 뒤흔든 트럼프",
        "description": "",
        "tags": ["정치일정"],
        "body_verified": True,
        "classification_color": "green",
    },
    {
        "id": "cd9d6b108dc3bd1dd904",
        "title_original": "이란전쟁 장기화에 중간선거 참패…트럼프식 질주 제동",
        "title_ko": "이란전쟁 장기화에 중간선거 참패…트럼프식 질주 제동",
        "description": "",
        "tags": ["정치일정"],
        "body_verified": False,
        "classification_color": "",
    },
)


class Run1039DirectionChecks(unittest.TestCase):
    def test_unresolved_diplomatic_and_retrospective_items_are_not_red(self):
        for source in RUN_1039_NEUTRAL_ARTICLES:
            with self.subTest(article=source["id"]):
                self.assertIsNone(presentation.direction(stage, copy.deepcopy(source)))

    def test_explicit_blockade_pressure_and_shelling_remain_red(self):
        blockade = {
            "title_original": "트럼프의 대이란 해상 봉쇄, 연말 분수령…이란 경제 압박 본격화",
            "title_ko": "트럼프의 대이란 해상 봉쇄, 연말 분수령…이란 경제 압박 본격화",
            "description": "",
            "tags": ["확전"],
            "body_verified": False,
            "classification_color": "",
        }
        shelling = {
            "title_original": "Israeli shelling of UN position in Syria kills and wounds peacekeepers",
            "title_ko": "이스라엘의 포격으로 시리아 유엔 주둔지 평화유지군 사망 및 부상",
            "description": "",
            "tags": ["확전"],
            "body_verified": False,
            "classification_color": "red",
        }
        self.assertEqual(presentation.direction(stage, blockade), "red")
        self.assertEqual(presentation.direction(stage, shelling), "red")

    def test_conditional_retaliation_threat_remains_red(self):
        threat = {
            "title_original": '이란 안보 수장, 또 싸우면 "美 데이터센터 타격, 대공황 초래"',
            "title_ko": '이란 안보 수장, 또 싸우면 "美 데이터센터 타격, 대공황 초래"',
            "description": "이란 안보 수장이 교전 재개 시 미국 데이터센터를 공격하겠다고 위협했다.",
            "tags": ["확전"],
            "body_verified": True,
            "classification_color": "",
        }
        self.assertEqual(presentation.direction(stage, threat), "red")


if __name__ == "__main__":
    unittest.main()
