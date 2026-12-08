#!/usr/bin/env python3
"""Prepare the explicitly requested correction for the incomplete FCC alert."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from scripts import khs_policy_alert_router as router
    from scripts import khs_policy_watch as watch
except ImportError:
    import khs_policy_alert_router as router
    import khs_policy_watch as watch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = (
    "https://www.federalregister.gov/documents/2026/12/03/2026-24570/"
    "reforming-the-high-cost-program-for-an-all-ip-future-connect-america-fund-a-national-broadband-plan"
)


def build_correction(now: dt.datetime) -> tuple[str, str]:
    item = {
        "source": "Federal Register FCC",
        "title": "Reforming the High-Cost Program for an All-IP Future",
        "document_number": "2026-24570",
        "document_type": "Rule",
        "publication_date": "2026-12-03",
        "link": SOURCE,
    }
    profile = watch.enrich_fcc_acam_extension_notice(item)
    if not profile:
        raise RuntimeError("Official FCC A-CAM I notice could not be verified; correction withheld")
    item.update(profile)
    item["title_ko"] = "기존 알림 보완: FCC, 농촌 통신사 지원 2년 연장"
    return "정책 워치 보완: FCC 농촌 통신사 지원 연장", router.render_policy_report([item], now)


def main() -> int:
    title, body = build_correction(dt.datetime.now(ZoneInfo("Asia/Seoul")))
    output = ROOT / "out"
    output.mkdir(exist_ok=True)
    (output / "khs_fcc_acam_correction_title.txt").write_text(title + "\n", encoding="utf-8")
    (output / "khs_fcc_acam_correction_alert.md").write_text(body, encoding="utf-8")
    print("fcc_acam_correction=verified_official_body_and_prepared")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
