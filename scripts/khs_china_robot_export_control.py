"""Identity and source checks for MOFCOM/GACC's legged-robot notice."""

from __future__ import annotations

import datetime as dt
import html
from html.parser import HTMLParser
import re
import unicodedata


RULE_KEY = "china_mofcom_2026_legged_robot_export_controls"
EVENT_KEY = "china-mofcom-gacc-2026-63-legged-robot-export-control-announced"
CONTEXT_EVENT_KEY = "china-mofcom-2026-63-tesla-supply-chain-reported-context"
CONTEXT_RECOVERY_URL = "https://zdnet.co.kr/view/?no=20261201140622"
CONTEXT_RECOVERY_TITLE = "테슬라 옵티머스 어쩌나…중국, 휴머노이드 로봇·관절·AI 수출 통제"
CONTEXT_PRESS_HOSTS = {"zdnet.co.kr", "www.zdnet.co.kr"}
OFFICIAL_URL = (
    "https://www.mofcom.gov.cn/zcfb/dwmygl/art/2026/"
    "art_4eb550b2111c437ba73954be696bd8f9.html"
)
ANNOUNCED = dt.date(2026, 11, 30)
EFFECTIVE = dt.date(2026, 12, 29)


class _MofcomArticleParser(HTMLParser):
    """Extract only MOFCOM's designated article, excluding navigation links."""

    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.depth and dict(attrs).get("ergodic") == "article":
            self.depth = 1
        elif self.depth and tag not in self.VOID_TAGS:
            self.depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self.depth and tag not in self.VOID_TAGS:
            self.depth -= 1

    def handle_data(self, data: str) -> None:
        if self.depth:
            self.parts.append(data)


def extract_mofcom_article(raw: str) -> str:
    parser = _MofcomArticleParser()
    parser.feed(raw or "")
    return "".join(parser.parts)


def is_notice_63_listing(title: str, link: str) -> bool:
    """The detailed trusted-policy lane owns this notice, including mirrors."""
    text = re.sub(r"\s+", "", html.unescape(title))
    return (
        "2026年第63号" in text
        and "腿式机器人" in text
        and "出口管制" in text
    ) or link.rstrip("/") == OFFICIAL_URL


def official_body_verified(raw: str) -> bool:
    """Verify identity and every material factual claim used in the alert."""
    title_match = re.search(r"<title[^>]*>(.*?)</title>", raw or "", re.I | re.S)
    title = re.sub(r"\s+", "", html.unescape(title_match.group(1) if title_match else ""))
    text = re.sub(r"\s+", "", extract_mofcom_article(raw))
    markers = (
        "腿式机器人", "2B905.a", "2B905.b",
        "2D905", "2E905", "2026年11月30日", "2026年12月29日",
        "关节最大扭矩大于200N·m", "关节最大扭矩密度大于100N·m/kg",
        "专门设计用于所有类型的腿式机器人", "不能拼接成2B905.a项所管制物项的单足或双足机器人",
        "申请许可",
    )
    return "2026年第63号" in title and "腿式机器人" in title and all(marker in text for marker in markers)


def detailed_scope_verified(raw: str) -> bool:
    """Verify each reported threshold and technology in its official section."""
    if not official_body_verified(raw):
        return False
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", extract_mofcom_article(raw))).lower()
    try:
        foot = text.split("2b905.a.1", 1)[1].split("2b905.a.2", 1)[0]
        wheel = text.split("2b905.a.2", 1)[1].split("2b905.b", 1)[0]
        joint = text.split("2b905.b", 1)[1].split("2d905", 1)[0]
        software = text.split("2d905", 1)[1].split("2e905", 1)[0]
        technology = text.split("2e905", 1)[1].split("出口经营者", 1)[0]
    except IndexError:
        return False
    shared = (
        "任一特性", "额定负载下设备总重(含电池)大于等于80kg",
        "设备总重(不含电池)大于等于65kg", "温度大于等于55°c或小于等于-30°c",
        "具备电台或卫星通讯能力",
    )
    checks = (
        (foot, shared + ("最大运动速度大于等于20km/h", "最大续航距离大于等于15km",
                         "最大跳跃长度大于等于60cm", "最大攀越高度大于等于30cm")),
        (wheel, shared + ("最大运动速度大于等于25km/h", "最大续航距离大于等于25km",
                          "最大跳跃长度大于等于100cm", "最大攀越高度大于等于80cm")),
        (joint, ("专门设计用于2b905.a项所管制物项", "关节最大扭矩大于200n·m", "关节最大扭矩密度大于100n·m/kg")),
        (software, ("专门设计用于所有类型的腿式机器人", "机器人操作系统", "虚拟仿真系统", "云-边-端协同平台", "数据采集与模型训练系统")),
        (technology, ("专门设计用于所有类型的腿式机器人", "机械臂设计技术", "灵巧手技术", "智能柔性关节技术", "多模态传感器技术",
                      "多模态感知融合技术", "运动与作业控制技术", "任务决策技术", "人机交互技术",
                      "定位导航技术", "多机协同集群作业技术", "不管制用于基础研究的运动与作业控制技术")),
    )
    return all(all(marker in section for marker in markers) for section, markers in checks)


def detailed_scope_bullets() -> list[str]:
    return [
        "족식 완제품: 정격하중에서 배터리 포함 80kg 이상 또는 제외 65kg 이상, 55°C 이상·-30°C 이하 안정 작동, 무선·위성통신, 시속 20km 이상, 주행 15km 이상, 도약 60cm 이상, 장애물 30cm 이상 중 하나라도 해당하면 성능 기준에 듭니다.",
        "바퀴결합형: 무게·온도·통신은 같고 속도 시속 25km 이상, 주행 25km 이상, 도약 100cm 이상, 장애물 80cm 이상 중 하나라도 해당하면 성능 기준에 듭니다.",
        "통제 완제품 전용 통합관절은 최대 토크 200N·m 초과와 토크 밀도 100N·m/kg 초과를 모두 충족해야 합니다.",
        "별도 통제 소프트웨어는 보행 로봇 전용 운영체제·가상시뮬레이션·클라우드 협업·데이터 수집 및 모델 훈련 시스템입니다.",
        "보행 로봇 전용으로 설계된 기술 중 로봇 팔·정교한 손·유연관절·센서·인지융합·동작 제어·의사결정·인간-컴퓨터 상호작용·항법·다중 로봇 협업도 별도로 통제됩니다.",
        "통제품으로 결합할 수 없는 외다리·두다리 완제품은 완제품 항목에서 제외되지만, 그 예외를 소프트웨어·기술로 넓힐 수 없습니다. 동작·작업 제어의 기초연구에만 별도 예외가 있습니다.",
    ]


def is_baseline_reprint(item: dict) -> bool:
    """Identify only contemporaneous reports of the announced base notice."""
    title = re.sub(r"\s+", " ", str(item.get("title") or "")).lower()
    day = str(item.get("published_kst") or "")[:10]
    if not "2026-11-30" <= day <= "2026-12-02":
        return False
    if any(term in title for term in ("amend", "amendment", "lift", "waiver", "suspend", "denies license", "license denied", "撤销", "暂停", "연기", "철회", "유예", "변경", "허가 거부", "허가 발급", "추가 제재")):
        return False
    robot_context = any(term in title for term in ("legged", "leg", "wheel", "walking", "humanoid", "보행", "휴머노이드", "29", "腿式", "足式", "人形"))
    market_reprint = (
        any(term in title for term in ("unitree", "ubtech", "유니트리", "유비테크"))
        and any(term in title for term in ("shares", "share", "stock", "주가", "주식"))
    )
    return (
        any(term in title for term in ("china", "chinese", "중국", "中,", "中，", "中 ", "中国"))
        and any(term in title for term in ("robot", "로봇", "机器人"))
        and any(term in title for term in ("export", "수출", "出口"))
        and (robot_context or market_reprint)
    )


def tesla_context_evidence(title: str, body: str) -> bool:
    """Accept only body-supported reporting about this notice and Tesla exposure."""
    title = re.sub(r"\s+", " ", html.unescape(title or "")).lower()
    body = re.sub(r"\s+", " ", html.unescape(body or "")).lower()
    return all((
        any(term in title for term in ("중국", "中", "china")),
        "로봇" in title,
        "수출" in title,
        "2026년 12월 29일" in body,
        "상무부" in body,
        "아스테크니카" in body,
        "테슬라" in body and "옵티머스" in body,
        "중국산 부품" in body,
        "수출" in body and ("허가" in body or "통제" in body),
        bool(re.search(r"(?:영향|타격|부담).{0,35}(?:수 있|가능성|우려)", body)),
    ))
