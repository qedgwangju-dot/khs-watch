#!/usr/bin/env python3
"""Use the exact production workflow narrative Python and a separate final-message
semantic validator on synthetic KOFIA states. No live Telegram or state mutation."""
import json
import hashlib
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

from kofia_liquidity_semantic_guard import validate

WORKFLOW = Path(".github/workflows/kofia-liquidity-telegram-watch.yml")
MMF_GROWTH_NOTE = "설정원본이 크게 늘었지만 자금의 출처와 투자 목적은 확인되지 않았습니다."
UNSUPPORTED_MMF_NOTE = "기업과 기관이 당장 주식에 투자하지 않고 단기 금융상품에 맡겨둔 자금이 크게 늘었다는 뜻입니다."
START = "      - name: Build detailed current interpretation"
HEREDOC = "          python - <<'PY'\n"
END = "\n          PY"

BASE = {
    "deposit": {"date": "20261007", "value": 100379607, "d1": -669020, "d5": -7346063},
    "mmf": {"date": "20261007", "value": 262894698, "d1": 4928506, "d5": 24445118},
    "cma": {"date": "20261007", "value": 105624312, "d1": 2628244, "d5": -949377},
    "credit": {"date": "20261007", "value": 33516739, "d1": -42404, "d5": 596734},
    "receivable": {"date": "20261007", "value": 931602},
    "forced": {"date": "20261007", "value": 19220, "ratio": 2},
}


def production_python():
    return Path("scripts/kofia_liquidity_interpretation.py").read_text(encoding="utf-8")


SCRIPT = production_python()


def saved_delivery_trial():
    fixture = json.loads(Path('tests/fixtures/kofia_summary_direction_39386470663.json').read_text(encoding='utf-8'))
    original = fixture['original_alert_html']
    state = fixture['pending']
    assert hashlib.sha256(original.rstrip('\n').encode()).hexdigest() == fixture['provenance']['request_body_sha256']
    try:
        validate(original, state)
    except RuntimeError as error:
        assert 'summary daily/five-period relationship' in str(error)
    else:
        raise AssertionError('saved ID893 wrong summary accepted unchanged')
    with tempfile.TemporaryDirectory(prefix='kofia_saved_delivery_') as root:
        out = Path(root) / 'out'
        out.mkdir()
        (out / 'kofia_liquidity_alert.html').write_text(original, encoding='utf-8')
        pending = json.dumps(state, ensure_ascii=False)
        (out / 'kofia_liquidity_pending_state.json').write_text(pending, encoding='utf-8')
        done = subprocess.run([sys.executable, '-X', 'utf8', '-c', SCRIPT], cwd=root,
                              text=True, encoding='utf-8', capture_output=True)
        assert done.returncode == 0, done.stderr
        corrected = (out / 'kofia_liquidity_alert.html').read_text(encoding='utf-8')
        assert fixture['expected_period_summary'] in corrected
        assert '방향이 아직 완전히 일치하지 않습니다' not in corrected
        assert (out / 'kofia_liquidity_pending_state.json').read_text(encoding='utf-8') == pending
        assert validate(corrected, state)
    print('PASS saved ID893 source-bound summary repair and same-body rejection')


def trial(name, overrides=None, expected=None, forbidden=(), bad_dates=False, corrupt=None):
    with tempfile.TemporaryDirectory(prefix="kofia_narrative_") as root:
        base = Path(root)
        (base / "out").mkdir()
        (base / "out/kofia_liquidity_alert.html").write_text(
            "<b>[국내 증시 대기자금 추적]</b>\n"
            "• 핵심 4개 지표 기준일 동기화: <b>10/7</b>\n"
            "<b>무엇이 달라졌나</b>\n"
            "• 투자자예탁금 <b>100.38조</b> (10/7) | 1D -0.67조 | 5D -7.35조\n"
            "• MMF 설정원본 <b>262.89조</b> (10/7) | 1D +4.93조 | 5D +24.45조\n"
            "• CMA 잔고 <b>105.62조</b> (10/7) | 1D +2.63조 | 5D -0.95조\n"
            "• 신용융자 <b>33.52조</b> (10/7) | 1D -0.04조 | 5D +0.60조\n"
            "• 위탁매매 미수금 0.93조 | 미수거래 반대매매 192억원\n"
            "<b>현재 판정</b>\n• 원본 간략 판정\n\n"
            "<b>검증</b>\n• MMF 1D는 공식 전일대비증감과 재계산값 일치 확인\n",
            encoding="utf-8",
        )
        values = json.loads(json.dumps(BASE))
        for k, changes in (overrides or {}).items():
            values[k].update(changes)
        dates = {k: "20261007" for k in BASE}
        if bad_dates:
            dates["mmf"] = "20261006"
        state = {
            "values": values,
            "dates": dates,
            "alignment_ready": True,
            "snapshot_date": "20261007",
            "reference_dates": ["20261007","20261006","20261002","20261001","20260930","20260929"],
            "message_version": "kofia-balances-v4",
        }
        (base / "out/kofia_liquidity_pending_state.json").write_text(json.dumps(state), encoding="utf-8")
        done = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", SCRIPT],
            cwd=base, text=True, encoding="utf-8", capture_output=True,
        )
        if bad_dates:
            assert done.returncode != 0, (name, done.stdout, done.stderr)
            assert "date quality gate failed" in done.stderr, (name, done.stderr)
            print(f"PASS {name}: mismatched dates block interpretation")
            return
        assert done.returncode == 0, (name, done.stdout, done.stderr)
        text = (base / "out/kofia_liquidity_alert.html").read_text(encoding="utf-8")
        if expected:
            assert expected in text, (name, expected, text)
        for phrase in forbidden:
            assert phrase not in text, (name, phrase, text)
        if corrupt:
            bad_text = corrupt(text)
            try:
                validate(bad_text, state)
            except RuntimeError:
                print(f"PASS {name}: tampered output blocked")
                return
            raise AssertionError(f"{name}: semantic guard accepted corrupted output")
        # Rebuild the synthetic headline numbers for the overridden state
        # without changing the real production narrative generator.
        for k, full in (
            ("deposit", "투자자예탁금"),
            ("mmf", "MMF 설정원본"),
            ("cma", "CMA 잔고"),
            ("credit", "신용융자"),
        ):
            v = values[k]
            import re
            pattern = rf"^• {re.escape(full)}(?:\([^\n)]*\))? <b>[\d.]+조</b> \(10/7\) \| 1D [+-]?\d+\.\d{{2}}조 \| 5D [+-]?\d+\.\d{{2}}조$"
            row = (
                f"• {full}"
                + (
                    "(단기금융상품에 투자하는 펀드의 투자원금 기준 규모"
                    + ("; " + MMF_GROWTH_NOTE if v["d1"] >= 3_000_000 else "")
                    + ")"
                    if k == "mmf"
                    else "(증권사 현금관리계좌에 머무는 단기자금)" if k == "cma" else ""
                )
                + f" <b>{v['value']/1_000_000:.2f}조</b> (10/7)"
                + f" | 1D {v['d1']/1_000_000:+.2f}조 | 5D {v['d5']/1_000_000:+.2f}조"
            )
            text = re.sub(pattern, lambda _: row, text, flags=re.M)
        assert validate(text, state), (name, text)
        print(f"PASS {name}")


def run_all():
    saved_delivery_trial()
    matching = {
        'deposit': {'d1': -2_306_346, 'd5': -8_342_259},
        'mmf': {'d1': 1_325_786, 'd5': 4_936_821},
        'cma': {'d1': 413_591, 'd5': 1_657_980},
        'credit': {'d1': -1_144_564, 'd5': -3_180_441},
    }
    trial('four matching period directions', overrides=matching,
          expected='네 지표의 1D와 5D 방향은 각 항목별로 일치합니다.',
          forbidden=('아직 완전히 일치하지 않습니다',))
    trial('all four flat is not a trend', overrides={key: {'d1': 0, 'd5': 0} for key in matching},
          expected='네 지표 모두 1D와 5D 기준으로 보합입니다.',
          forbidden=('네 지표의 1D와 5D 방향은 각 항목별로 일치합니다.',))
    trial('materially flat day is not an opposite direction', overrides={
        **matching, 'cma': {'d1': 49_999, 'd5': 1_657_980}},
        expected='1D와 5D의 보합 여부가 다른 항목은 CMA입니다.',
        forbidden=('방향이 반대인 항목은 CMA',))
    trial('actual reversal names only that series', overrides={
        **matching, 'cma': {'d1': -413_591, 'd5': 1_657_980}},
        expected='1D와 5D의 방향이 반대인 항목은 CMA입니다.',
        forbidden=('네 지표의 1D와 5D 방향은 각 항목별로 일치합니다.',))
    trial('matching cash improvement does not claim unproven reversal', overrides={
        'deposit': {'d1': 3_000_000, 'd5': 5_000_000},
        'mmf': {'d1': -4_000_000, 'd5': -8_000_000},
        'cma': {'d1': 3_000_000, 'd5': 5_000_000},
        'credit': {'d1': -1_000_000, 'd5': -3_000_000}},
        expected='네 지표의 1D와 5D 방향은 각 항목별로 일치합니다.',
        forbidden=('전체 추세가 완전히 반전됐다고 보기는 이릅니다',))
    trial('tampered period relationship rejected', overrides=matching,
          corrupt=lambda text: text.replace('네 지표의 1D와 5D 방향은 각 항목별로 일치합니다.',
                                            '1D와 5D의 방향이 반대인 항목은 CMA입니다.', 1))
    trial('stale mismatch appended after matching claim rejected', overrides=matching,
          corrupt=lambda text: text.replace('각 항목별로 일치합니다.',
                                            '각 항목별로 일치합니다. 당일과 5개 공표구간의 방향이 아직 완전히 일치하지 않습니다.', 1))
    trial("large positive MMF note appears in parentheses",
          expected=f"MMF 설정원본(단기금융상품에 투자하는 펀드의 투자원금 기준 규모; {MMF_GROWTH_NOTE})")
    trial("unsupported investor intent rejected",
          corrupt=lambda text: text.replace(MMF_GROWTH_NOTE, UNSUPPORTED_MMF_NOTE, 1))
    trial("exact large-increase threshold", overrides={"mmf": {"d1": 3_000_000}},
          expected=MMF_GROWTH_NOTE)
    trial("below large-increase threshold is not called large", overrides={"mmf": {"d1": 2_999_999}},
          forbidden=(MMF_GROWTH_NOTE,))
    trial("flat MMF does not claim large increase", overrides={"mmf": {"d1": 0}},
          forbidden=(MMF_GROWTH_NOTE,))
    trial("declining MMF does not claim large increase", overrides={"mmf": {"d1": -4_000_000}},
          forbidden=(MMF_GROWTH_NOTE,))
    trial("tampered flat-MMF growth explanation blocked", overrides={"mmf": {"d1": 0}},
          corrupt=lambda text: text.replace(
              "MMF 설정원본(단기금융상품에 투자하는 펀드의 투자원금 기준 규모)",
              f"MMF 설정원본(단기금융상품에 투자하는 펀드의 투자원금 기준 규모; {MMF_GROWTH_NOTE})", 1
          ))
    trial("large-growth note must stay inside MMF parentheses",
          corrupt=lambda text: text.replace(
              f"MMF 설정원본(단기금융상품에 투자하는 펀드의 투자원금 기준 규모; {MMF_GROWTH_NOTE})",
              "MMF 설정원본(단기금융상품에 투자하는 펀드의 투자원금 기준 규모)", 1
          ).replace(
              "<b>현재 판정</b>",
              f"• {MMF_GROWTH_NOTE}\\n<b>현재 판정</b>", 1
          ))
    trial(
        "2026-10-07 real positive MMF", expected="당일에도 MMF가 증가해 5개 공표구간 누적 증가 방향과 일치합니다.",
        forbidden=("당일 MMF 급감", "당일 MMF는 감소", "당일 MMF 감소"),
    )

    # Each MMF sign is checked against all three possible five-day trend states.
    for d1, day_word in (
        (4_928_506, "증가"),
        (-6_007_744, "감소"),
        (0, "보합"),
    ):
        for d5 in (24_445_118, -24_445_118, 0):
            expected = (
                "당일에도 MMF가 증가" if d1 > 0 and d5 > 0 else
                "당일 MMF가 증가했으나" if d1 > 0 and d5 < 0 else
                "당일 MMF가 증가했지만" if d1 > 0 else
                "당일 MMF는 감소" if d1 < 0 and d5 >= 0 else
                "당일 MMF도 감소" if d1 < 0 else
                "당일 MMF는 유의미한 증감 없이 보합"
            )
            trial(f"MMF day={day_word}, five={d5}", overrides={"mmf":{"d1":d1,"d5":d5}}, expected=expected)

    # Cash-direction branches, higher leverage/lower cash despite a positive MMF day,
    # materiality boundary and the high-quality cash-day override.
    trial("deposit/cma increase with MMF decrease and credit decrease", overrides={
        "deposit":{"d1":3_000_000}, "mmf":{"d1":-4_000_000},
        "cma":{"d1":3_000_000}, "credit":{"d1":-100_000},
    }, expected="당일 현금성 잔액 개선 조합")
    trial("deposit decrease with MMF decrease and CMA increase", overrides={
        "deposit":{"d1":-3_000_000}, "mmf":{"d1":-4_000_000},
        "cma":{"d1":3_000_000},
    }, expected="MMF 설정원본이 감소했지만")
    trial("five-day low cash and high leverage", expected="신용거래 확대 부담을 점검할 조합")
    trial("five-day improving cash", overrides={
        "deposit":{"d5":5_000_000}, "credit":{"d5":-150_000}
    }, expected="5D 기준 투자자예탁금 +5.00조는 증가, 신용융자 -0.15조는 감소입니다.")
    trial("five-day credit is flat", overrides={
        "deposit":{"d5":5_000_000}, "credit":{"d5":0}
    }, expected="5D 기준 투자자예탁금 +5.00조는 증가, 신용융자 +0.00조는 보합입니다.")
    trial("five-day summary cannot omit its horizon", overrides={
        "deposit":{"d5":5_000_000}, "credit":{"d5":-150_000}
    }, corrupt=lambda text: text.replace('5D 기준 투자자예탁금 +5.00조는 증가',
                                         '투자자예탁금 +5.00조는 증가', 1))
    trial("MMF smaller-than-material movement", overrides={
        "mmf":{"d1":125_000}
    }, expected="당일 MMF는 유의미한 증감 없이 보합")
    trial("MMF just-above-material movement", overrides={
        "mmf":{"d1":200_000}
    }, expected="당일에도 MMF가 증가")
    trial("CMA one-day flat and five-day drop", overrides={
        "cma":{"d1":0, "d5":-2_000_000}
    }, expected="CMA</b>: 1D +0.00조≈")
    trial("MMF five-day decline cannot claim MMF inflow", overrides={
        "mmf":{"d1":-4_000_000, "d5":-8_000_000}
    }, expected="MMF의 변화분을 주식시장 자금과 동일 자금의 직접 이동으로 단정하지 않습니다.",
       forbidden=("MMF 증가분이 주식에서",))
    trial("MMF five-day flat cannot claim matching daily direction", overrides={
        "mmf":{"d1":-4_000_000, "d5":0}
    }, expected="당일 MMF는 감소했지만 5개 공표구간 기준으로는 보합입니다.",
       forbidden=("5개 공표구간 흐름과 같은 방향",))

    # This catches mutations after the narrative builder has completed.
    trial("tampered MMF narrative", corrupt=lambda text: text.replace(
        "당일에도 MMF가 증가", "당일 MMF는 감소", 1
    ))
    trial("tampered MMF cash-direction arrow", corrupt=lambda text: text.replace(
        "MMF +4.93조↑", "MMF +4.93조↓", 1
    ))
    trial("tampered signed MMF headline", corrupt=lambda text: text.replace(
        "1D +4.93조 | 5D +24.45조", "1D -4.93조 | 5D +24.45조", 1
    ))
    trial("tampered actual forced-sale amount", corrupt=lambda text: text.replace(
        "미수거래 반대매매 192억원", "미수거래 반대매매 291억원", 1
    ))
    trial("tampered forced-sale scope label", corrupt=lambda text: text.replace(
        "위탁매매 미수금 0.93조 | 미수거래 반대매매 192억원",
        "미수금 0.93조 | 실제 반대매매 192억원", 1
    ))
    trial("mismatched KOFIA dates", bad_dates=True)
    trial("unsupported risk-asset transfer claim", corrupt=lambda text: text.replace(
        "<b>자금 방향</b>:", "<b>자금 방향</b>: 위험자산 쪽 이동 가능성이 커진 조합", 1))
    trial("incorrect comparison date", corrupt=lambda text: text.replace(
        "1D 10/6 → 10/7", "1D 10/2 → 10/7", 1))
    trial("incorrect large-move verdict", corrupt=lambda text: text.replace(
        "MMF +4.93조(경보 기준 ±3조 이상)", "MMF 변동 없음", 1))
    print("PASS all KOFIA directional and final-message regression scenarios")


if __name__ == "__main__":
    run_all()
