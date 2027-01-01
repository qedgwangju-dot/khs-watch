"""Compact addition to the existing single-page Treasury chart."""
from treasury_funding_liquidity import amount, signed_amount
from treasury_trend_plot import BLUE, GREEN, MARGIN, MUTED, NAVY, RED, WHITE, WIDTH, trend_plot


def liquidity_section(page, data, fx):
    source = data.get("liquidity") or {}
    page.para("단기자금 스트레스·연준 유동성", size=35, color=NAVY, bold=True, gap=1)
    spread = source.get("spread") or []
    if len(spread) >= 2:
        cur, prev = spread[-1], spread[-2]
        page.para(f"SOFR-IORB {cur['bps']:+.1f}bp  ·  직전 대비 {cur['bps']-prev['bps']:+.1f}bp  ·  {cur['date']}",
                  size=30, color=RED if cur["bps"] > 0 else GREEN, bold=True, gap=1)
        detail = f"SOFR {cur['sofr']:.2f}% - IORB {cur['iorb']:.2f}% · 같은 유효일 기준 · 추세 단위 bp"
        tgcr = source.get("tgcr")
        if tgcr:
            detail += f" · TGCR {tgcr['value']:.2f}% ({tgcr['date']})"
        page.para(detail, size=23, color=MUTED, gap=2)
        points = [(r["date"], r["bps"]) for r in spread]
        trend_plot(page, (MARGIN, page.y, WIDTH-MARGIN, page.y+240),
                   [(BLUE, points)], gap_days=5, precision=0, zero=True,
                   monthly_ticks=True, date_format="%y.%m", line_width=2, markers=False)
        page.y += 250
    else:
        page.para("SOFR-IORB 확인 불가 · 같은 유효일의 원천 자료 확인 필요", size=26, color=MUTED, gap=4)
    weekly = source.get("weekly") or {}
    if weekly:
        page.para(f"주간 유동성 · {weekly['date']} 수요일 기준, 주간 평균은 별도 표시",
                  size=25, color=NAVY, bold=True, gap=3)
    tiles = []
    for key, label in (("net", "순유동성 참고치"), ("assets", "연준 총자산"),
                       ("reserves", "지급준비금 · 주간 평균"), ("tga", "TGA · 주간 평균")):
        pair = weekly.get(key)
        if pair:
            tiles.append((label, amount(pair[0], fx), signed_amount(pair[0]-pair[1], fx), weekly["date"] + " 주"))
        else:
            tiles.append((label, "확인 불가", "", ""))
    rrp = source.get("rrp")
    tiles.append(("ON RRP", amount(rrp["value"], fx),
                  signed_amount(rrp["value"]-rrp["previous"], fx), rrp["date"]) if rrp
                 else ("ON RRP", "확인 불가", "", ""))
    hy = source.get("hy")
    tiles.append(("미 하이일드 OAS", f"{hy['value']:.2f}%", f"{hy['change_bps']:+.0f}bp",
                  hy["date"] + " · ICE BofA") if hy else ("미 하이일드 OAS", "확인 불가", "", ""))
    width = (WIDTH-2*MARGIN-32)//3
    for offset in range(0, len(tiles), 3):
        prepared = []
        for label, value, change, date in tiles[offset:offset+3]:
            rows = []
            for text, size, color, bold in ((label, 25, NAVY, True), (value, 24, NAVY, True),
                                            (change, 23, BLUE, False), (date, 21, MUTED, False)):
                if text:
                    rows.extend((line, size, color, bold) for line in page.wrap(text, width-32, size, bold))
            prepared.append(rows)
        height = max(sum(size+10 for _, size, _, _ in rows) for rows in prepared)+28
        for i, rows in enumerate(prepared):
            x = MARGIN+i*(width+16)
            page.draw.rounded_rectangle((x, page.y, x+width, page.y+height), radius=13, fill=WHITE)
            y = page.y+13
            for line, size, color, bold in rows:
                page.text(x+16, y, line, size, color, bold)
                y += size+10
        page.y += height+12
    page.para("순유동성 참고치 = WALCL 수요일 총자산 - WTREGEN 주간 평균 - 같은 수요일 ON RRP. "
              "ON RRP 타일은 최신 일간값. 주간 변화와 일간 변화의 기준이 다릅니다.",
              size=22, color=MUTED, gap=2)
    page.para("SOFR-IORB가 양수면 담보부 익일물 조달금리가 준비금 이자보다 높습니다. "
              "연말 수급도 영향을 줄 수 있어 단독으로 자금 경색을 판정하지 않습니다. "
              "하이일드 지수 OAS와 HYG 보유채권 OAS는 별도 지표입니다.",
              size=22, color=MUTED, gap=2)
    page.para("출처 · Fed H.4.1·IORB 시행문 / NY Fed SOFR·TGCR·ON RRP / FRED ICE BofA",
              size=22, color=MUTED, gap=3)
