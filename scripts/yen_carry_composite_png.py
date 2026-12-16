#!/usr/bin/env python3
"""Data charts for the existing yen-carry composite lane; never fetch or invent observations."""
from __future__ import annotations

import json
import math
import pathlib
import re
import subprocess
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

OUT = pathlib.Path("out")
PNG = OUT / "yen_carry_composite_report.png"
MODEL = OUT / "yen_carry_composite_chart_data.json"
KST = ZoneInfo("Asia/Seoul")


def read(path):
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def optional(path):
    path = pathlib.Path(path)
    return read(path) if path.exists() else {}


def number(value):
    if isinstance(value, bool):
        return None
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


JPY_CONTRACT_SIZE = 12_500_000


def krw_label(trillion_yen, per_yen):
    amount, rate = number(trillion_yen), number(per_yen)
    if amount is None or rate is None or not 0 < rate < 100:
        return "(원화 미확인)"
    won = amount * rate
    if abs(won) >= 1:
        return f"(약 {won:+.3f}조원)"
    return f"(약 {won*10000:+,.0f}억원)"


def yen_label(trillion_yen, per_yen):
    amount = number(trillion_yen)
    if amount is None:
        return "미확인"
    return f"{amount:+.4f}조엔 {krw_label(amount, per_yen)}"


def short_notional_trillion(contracts):
    value = number(contracts)
    return value * JPY_CONTRACT_SIZE / 1e12 if value is not None and value >= 0 else None


def build_model(payload, pending, previous, structural, targets, daily, title, body):
    v = pending.get("values") or {}
    old = previous.get("values") or {}
    dates = pending.get("source_dates") or {}
    old_dates = previous.get("source_dates") or {}
    # Optional CFTC/MOF baselines can be carried over for comparisons in pending.
    # Use the current alert payload / current-run structural context instead.
    c = payload.get("cftc") or {}
    m = structural.get("mof_split") or {}
    a = structural.get("auction30") or {}
    ap = structural.get("auction30_previous") or {}
    j10 = structural.get("jgb10") or {}
    fresh = pending.get("fx_signal_eligible") is True
    fx = payload.get("fx") or {}
    observations = []
    if fresh:
        for horizon in (60, 30, 15):
            price, epoch = number(fx.get(f"reference_{horizon}m")), number(fx.get(f"reference_{horizon}m_epoch"))
            if price is not None and epoch is not None:
                observations.append([epoch, price])
        price, epoch = number(fx.get("latest_price")), number(fx.get("latest_epoch"))
        if price is not None and epoch is not None:
            observations.append([epoch, price])
    observations = sorted({t: p for t, p in observations}.items())
    rate_pairs = {}
    for key in ("jgb2", "ust2", "us_jp_2y_spread"):
        rate_pairs[key] = [number(old.get(key)), number(v.get(key))]
    prior_b, prior_e = number(m.get("prior_2w_lt_debt_trillion_yen")), number(m.get("prior_2w_equity_trillion_yen"))
    curr_b, curr_e = number(m.get("latest_2w_lt_debt_trillion_yen")), number(m.get("latest_2w_equity_trillion_yen"))
    flow = [[prior_b, prior_e, None if prior_b is None or prior_e is None else prior_b + prior_e],
            [curr_b, curr_e, None if curr_b is None or curr_e is None else curr_b + curr_e]]
    coverage = targets.get("available_count")
    # No invented zero for missing currencies or an unverified CFTC/MOF observation.
    target_codes = {str(x.get("code")): x for x in targets.get("moves", []) if isinstance(x, dict)}
    risk = payload.get("refined_risk") or {}
    verdict = payload.get("verdict") or {}
    net_short = number(c.get("net_short"))
    prior_short = number(c.get("previous_net_short"))
    lines = [x.strip() for x in body.splitlines()]
    def report_line(prefix):
        return next((x.split("│", 1)[-1].strip() for x in lines if x.startswith(prefix)), "")
    return {
        "checked_at": pending.get("updated_at_kst"),
        "previous_checked_at": previous.get("updated_at_kst"),
        "title": title,
        "direction": report_line("▶ 방향"),
        "risk": report_line("▶ 청산 위험"),
        "impact": report_line("▶ 위험자산"),
        "rebuild": str(verdict.get("rebuild_label") or pending.get("rebuild_label") or "미확인"),
        "risk_level": risk.get("level", verdict.get("unwind_level", pending.get("unwind_level"))),
        "fx_fresh": fresh,
        "fx_price": number(v.get("usdjpy")) if fresh else None,
        "previous_fx_price": number(old.get("usdjpy")) if previous.get("fx_signal_eligible") is True else None,
        "fx_returns": [number(v.get(f"usdjpy_{n}m_pct")) if fresh else None for n in (15, 30, 60)],
        "fx_observations": observations,
        "fx_vol_sigma": number(v.get("fx_12h_5m_sigma_bps")),
        "fx_vol_ratio": number(v.get("fx_vol_ratio")),
        "rates": rate_pairs, "dates": dates, "old_dates": old_dates,
        "jgb10": [str(j10.get("date") or ""), number(j10.get("value"))],
        "net_short": net_short, "prior_short": prior_short,
        "net_short_pct_oi": number(c.get("net_short_pct_oi")),
        "short_notional_trillion_yen": [short_notional_trillion(prior_short), short_notional_trillion(net_short)],
        "cftc_dates": [c.get("previous_report_date"), c.get("report_date")],
        "flow": flow, "flow_dates": [m.get("previous_week"), m.get("latest_week")],
        "flow_krw_trillion": [[value * rate if value is not None and rate is not None and 0 < rate < 100 else None for value in row] for row in flow for rate in [number((payload.get("krw_conversion") or {}).get("krw_per_yen"))]],
        "krw_per_yen": number((payload.get("krw_conversion") or {}).get("krw_per_yen")),
        "krw_date": (payload.get("krw_conversion") or {}).get("date"),
        "auction_dates": [ap.get("auction_date"), a.get("auction_date")],
        "auction_btc": [number(ap.get("bid_to_cover")), number(a.get("bid_to_cover"))],
        "auction_tail": [number(ap.get("tail_bp")), number(a.get("tail_bp"))],
        "coverage": coverage, "target_codes": target_codes,
        "target_errors": [str(e) for e in targets.get("errors", [])],
        "daily": {k: {"date": x.get("date"), "change_pct": number(x.get("change_pct"))}
                  for k, x in (daily.get("data") or {}).items() if isinstance(x, dict)},
        "reasons": [str(x) for x in payload.get("reasons", [])],
        "errors": [str(x) for x in payload.get("errors", [])] + [str(x) for x in structural.get("errors", [])],
    }


def render(model, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager, ft2font
    from matplotlib.ticker import MaxNLocator

    # Verify that the selected font really supports Hangul rather than emitting tofu.
    font_path = subprocess.check_output(["fc-match", "-f", "%{file}", "Noto Sans CJK KR"], text=True).strip()
    if not font_path or 0xD55C not in ft2font.FT2Font(font_path).get_charmap():
        raise RuntimeError("Korean font missing; refusing unreadable PNG")
    font_manager.fontManager.addfont(font_path)
    plt.rcParams.update({"font.family": font_manager.FontProperties(fname=font_path).get_name(),
                         "axes.unicode_minus": False, "font.size": 11})
    bg, fg, muted, grid, blue, orange = "#F3F6FA", "#142B40", "#526579", "#D9E1EB", "#1B79AE", "#C66A26"
    green, red = "#197A62", "#B54444"
    risk_color = {0: green, 1: "#9A7010", 2: orange, 3: red}.get(model["risk_level"], muted)
    fig = plt.figure(figsize=(14, 17), facecolor=bg)
    gs = fig.add_gridspec(3, 2, left=.075, right=.96, top=.683, bottom=.205, hspace=.52, wspace=.28)
    axs = [fig.add_subplot(gs[i, j]) for i in range(3) for j in range(2)]
    title = re.sub(r"^[🟢🟡🟠🔴]\s*", "", model["title"])
    fig.text(.06, .970, "엔캐리 수급 · 실측 데이터 보고", fontsize=25, weight="bold", color=fg)
    fig.text(.06, .935, title, fontsize=20, weight="bold", color=risk_color)
    fig.text(.06, .909, f"조회 {model['checked_at'] or '미확인'}  |  직전 운영 관측 {model['previous_checked_at'] or '미확인'}", color=muted, fontsize=11)

    def clean(s):
        return re.sub(r"[🟢🟡🟠🔴⚪✅⬜]", "", str(s)).strip()

    fig.text(.06, .883, clean(model["direction"] or "현재 방향 확인 제한"), fontsize=13, color=fg)
    fig.text(.06, .859, clean(model["risk"]) + "  |  " + clean(model["impact"]), fontsize=11.5, color=risk_color)
    fig.text(.06, .837, "구조적 압력: " + clean(model["rebuild"]), fontsize=13, weight="bold", color=orange)

    def f(x, spec=".3f"):
        return "미확인" if x is None else format(x, spec)

    def pair(old, cur, spec=".3f", multiplier=1, unit=""):
        if cur is None:
            return "미확인", "이번 실행 자료 없음"
        delta = "" if old is None else f" ({(cur-old)*multiplier:+.2f}{unit})"
        return f(cur, spec), ("직전 " + f(old, spec) + " → " + f(cur, spec) + delta) if old is not None else "직전 비교 미확인"

    short, short_old = model["net_short"], model["prior_short"]
    flow_old, flow_new = model["flow"][0][2], model["flow"][1][2]
    fx_value, fx_note = pair(model["previous_fx_price"], model["fx_price"])
    if model["previous_fx_price"] and model["fx_price"] is not None:
        fx_note = f"직전 관측 {model['previous_fx_price']:.3f} → {model['fx_price']:.3f}\n({(model['fx_price']/model['previous_fx_price']-1)*100:+.3f}%)"
    if model["fx_returns"][-1] is not None:
        fx_note += f" / 60분 {model['fx_returns'][-1]:+.3f}%"
    spread_old, spread_now = model["rates"]["us_jp_2y_spread"]
    s_val, s_note = pair(spread_old, spread_now, ".3f", 100, "bp")
    c_val, c_note = pair(short_old, short, ",.0f", 1, "계약")
    if short is not None and short_old:
        c_note = f"{short_old:,.0f} → {short:,.0f} ({(short/short_old-1)*100:+.2f}%)"
    rate = model["krw_per_yen"]
    flow_val = f(flow_new, "+.4f")
    flow_note = "직전 " + yen_label(flow_old, rate)
    if flow_old is not None and flow_new is not None:
        flow_note += "\n증감 " + yen_label(flow_new-flow_old, rate)
    short_krw = krw_label(model["short_notional_trillion_yen"][1], rate)
    flow_krw = krw_label(flow_new, rate)
    for x, label, value, note, extra in [(0.06,"달러/엔",fx_value,fx_note,""),(.29,"미·일 2년 금리차 (%p)",s_val,s_note,""),
                                  (.52,"엔화 순숏 (계약)",c_val,c_note,short_krw+" 명목액"),(.75,"해외증권 순매수 (조엔)",flow_val,flow_note,flow_krw)]:
        fig.text(x,.808,label,color=muted,fontsize=11)
        fig.text(x,.784,value,color=fg,fontsize=22,weight="bold")
        if extra:
            fig.text(x,.765,extra,color=fg,fontsize=11,weight="bold")
        fig.text(x,.735,note,color=muted,fontsize=8.6,linespacing=1.35)
    if rate is not None:
        fig.text(.06,.710,f"공통 환산: 1엔={rate:.4f}원 ({model['krw_date'] or '기준일 미확인'}) · 선물 금액은 계약 명목액, 실제 차입·현금흐름 아님",fontsize=9.5,color=muted)

    def axis(ax, label, unit=""):
        ax.set_facecolor("white")
        ax.set_title(label, loc="left", fontsize=14, weight="bold", color=fg, pad=13)
        ax.set_ylabel(unit, color=muted)
        ax.grid(axis="y", color=grid, linewidth=.6)
        ax.set_axisbelow(True)
        for spine in ("top","right","left"):
            ax.spines[spine].set_visible(False)
        ax.spines["bottom"].set_color(grid)
        ax.tick_params(colors=muted, labelsize=10, length=0)
        ax.yaxis.set_major_locator(MaxNLocator(5))

    def bars(ax, labels, values, colors=None, spec="+.2f"):
        ax.set_xticks(range(len(labels)), labels)
        valid = [(i,v) for i,v in enumerate(values) if v is not None]
        if not valid:
            ax.text(.5,.5,"이번 실행 비교자료 미확인",transform=ax.transAxes,ha="center",color=muted)
            return
        for i,v in valid:
            ax.bar(i,v,color=(colors[i] if colors else blue if v>=0 else orange),width=.6)
            ax.annotate(format(v,spec),(i,v),xytext=(0,5 if v>=0 else -6),textcoords="offset points",
                        ha="center",va="bottom" if v>=0 else "top",fontsize=10,color=fg)
        ax.axhline(0,color=muted,linewidth=.8)
        ax.margins(y=.27)

    ax=axs[0]; axis(ax,"01  달러/엔 · 실제 관측점","엔/달러")
    obs=model["fx_observations"]
    if len(obs)>=2:
        xs=[datetime.fromtimestamp(t,timezone.utc).astimezone(KST) for t,_ in obs]
        ax.plot(xs,[p for _,p in obs],marker="o",linestyle=":",color=blue,markersize=6)
        ax.set_xticks(xs,[t.strftime("%H:%M:%S") for t in xs],rotation=22,ha="right")
        ax.ticklabel_format(useOffset=False,style="plain",axis="y")
        ax.text(.02,.02,"실제 기준점만 연결 · 구간 내 미관측",transform=ax.transAxes,fontsize=9,color=muted)
    else:
        bars(ax,["15분","30분","60분"],model["fx_returns"],spec="+.3f")
        ax.set_ylabel("변동률 (%)")
    ax=axs[1]; axis(ax,"02  단기 금리·금리차","% / %p")
    names=["일본 2년","미국 2년","미·일 차이"]
    keys=["jgb2","ust2","us_jp_2y_spread"]
    for i,key in enumerate(keys):
        for j,value in enumerate(model["rates"][key]):
            if value is not None:
                ax.bar(i+(-.19 if j==0 else .19),value,width=.33,color=grid if j==0 else blue,
                       label=("직전" if j==0 else "최신") if i==0 else None)
                ax.annotate(f"{value:.3f}",(i+(-.19 if j==0 else .19),value),xytext=(0,4),textcoords="offset points",ha="center",fontsize=9)
    ax.set_xticks(range(3),names); ax.margins(y=.22)
    if ax.get_legend_handles_labels()[0]: ax.legend(loc="upper left",frameon=False,fontsize=9)
    ax=axs[2]; axis(ax,"03  CFTC 레버리지 엔화 순숏","계약")
    bars(ax,[str(x or "미확인") for x in model["cftc_dates"]],[short_old,short],[grid,orange],",.0f")
    ax.text(.02,.98,"순숏 비중: "+f(model["net_short_pct_oi"],".2f")+"% (미결제약정 대비)",transform=ax.transAxes,va="top",fontsize=9,color=muted)
    for i, contracts in enumerate((short_old, short)):
        if contracts is not None:
            ax.annotate(krw_label(model["short_notional_trillion_yen"][i],rate),(i,contracts),
                        xytext=(0,-14 if contracts>0 else -5),textcoords="offset points",ha="center",va="top",fontsize=9,color=fg)
    ax.set_xlabel("선물 명목금액 · 실제 차입액 아님",fontsize=9,color=muted)
    ax=axs[3]; axis(ax,"04  일본 거주자 해외증권 순매수","조엔 (최근 2주)")
    for i in range(3):
        for j in (0,1):
            value=model["flow"][j][i]
            if value is not None:
                x=i+(-.19 if j==0 else .19)
                ax.bar(x,value,width=.33,color=grid if j==0 else blue if value>=0 else orange,
                       label=("직전 2주" if j==0 else "최근 2주") if i==0 else None)
                ax.annotate(f"{value:+.4f}\n"+krw_label(value,rate),(x,value),xytext=(0,5 if value>=0 else -5),textcoords="offset points",ha="center",va="bottom" if value>=0 else "top",fontsize=8.2,linespacing=1.25)
    ax.set_xticks(range(3),["장기채","주식","합계"]); ax.axhline(0,color=muted,linewidth=.8); ax.margins(y=.38)
    if ax.get_legend_handles_labels()[0]: ax.legend(loc="upper left",frameon=False,fontsize=9)
    ax=axs[4]; axis(ax,"05  30년 국채 응찰배율","배")
    bars(ax,[str(x or "미확인") for x in model["auction_dates"]],model["auction_btc"],[grid,blue],".2f")
    ax.text(.02,.96,"수익률 꼬리: "+" → ".join(f(x,".1f") for x in model["auction_tail"])+"bp",transform=ax.transAxes,va="top",fontsize=10,color=muted)
    ax=axs[5]; axis(ax,"06  투자통화 교차확인 · 60분 변동률","%")
    codes=["MXN","BRL","ZAR"]
    bars(ax,codes,[number((model["target_codes"].get(x) or {}).get("change_60m_pct")) for x in codes],spec="+.3f")
    missing=[x for x in codes if x not in model["target_codes"]]
    ax.text(.02,.96,f"확인 {model['coverage'] if model['coverage'] is not None else '?'} / 3 · "+("누락: "+", ".join(missing) if missing else "자료 확보"),
            transform=ax.transAxes,va="top",fontsize=10,color=orange if missing else muted)
    for i,code in enumerate(codes):
        if code in missing: ax.annotate("미확인",(i,.03),xycoords=("data","axes fraction"),ha="center",fontsize=9,color=orange)

    def shorten(s,n=118):
        return s if len(s)<=n else s[:n-1]+"…"

    fig.text(.06,.171,"이번 변화 · 경제와 증시에 미치는 의미",fontsize=15,weight="bold",color=fg)
    reason_text=clean(" / ".join(model["reasons"])) or "신규 변화 비교자료 미확인"
    if short is not None and short_old is not None and short != short_old:
        reason_text += f" / 엔화 순숏 {short-short_old:+,.0f}계약"
    fig.text(.06,.150,shorten(reason_text),fontsize=11,color=fg)
    fig.text(.06,.130,"엔화 급등·금리차 축소·변동성 상승이 함께 나타나면 차입 포지션 정리와 위험자산 매도 압력이 커질 수 있습니다.",fontsize=10.5,color=muted)
    fig.text(.06,.113,"반대로 엔화 약세·금리차 유지·변동성 안정은 재구축을 뒷받침할 수 있으나 실제 자금 이동 확인이 필요합니다.",fontsize=10.5,color=muted)
    fig.text(.06,.096,"다음 확인: USD/JPY 급락 + 환율 변동성 / 미·일 2년 금리차 축소 + 일본 2년 금리 상승 / 주식·투자통화 동반 약세",fontsize=10,color=muted)
    daily=" · ".join(f"{k} {f(x.get('change_pct'),'+.2f')}% ({x.get('date') or '미확인'})" for k,x in model["daily"].items())
    fig.text(.06,.077,shorten("위험자산 일간 확인(시점별 차이): "+daily,130),fontsize=9,color=muted)
    limits=" / ".join(model["target_errors"]+model["errors"])
    fig.text(.06,.059,shorten("자료 제한: "+(limits or "기록된 자료 오류 없음"),145),fontsize=9,color=orange if limits else muted)
    fig.text(.06,.041,"자료: 일본 재무성·미국 재무부·CFTC·Yahoo 환율·공식 지수 / 금리·주간통계는 표시된 관측기간 기준, 실제 엔화 환류 미확인",fontsize=9,color=muted)
    fig.text(.06,.026, f"2년 금리 기준일 {model['dates'].get('jgb2','미확인')} · 해외투자 최근주 {model['flow_dates'][1] or '미확인'} · 10년 JGB {f(model['jgb10'][1])}% ({model['jgb10'][0] or '미확인'})",fontsize=9,color=muted)
    if model["krw_per_yen"] is not None and flow_new is not None:
        fig.text(.06,.012, f"해외증권 순매수 {flow_new:+.4f}조엔 (약 {flow_new*model['krw_per_yen']:+.3f}조원) / 1엔={model['krw_per_yen']:.4f}원 ({model['krw_date'] or '기준일 미확인'})", fontsize=8.5,color=muted)
    output=pathlib.Path(output); output.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(output,dpi=145,facecolor=bg,format="png",metadata={"Software":"yen-carry composite data chart"})
    plt.close(fig)


def main():
    pending=read(OUT/"yen_carry_composite_pending_state.json")
    previous=optional("data/yen_carry_composite_state.json")
    payload=optional(OUT/"yen_carry_composite_alert.json")
    structural=optional(OUT/"yen_carry_structural_context.json")
    targets=optional(OUT/"yen_carry_target_currency_context.json")
    daily=optional(OUT/"yen_carry_confirmation.json")
    title_path=OUT/"yen_carry_composite_alert_title.txt"
    body_path=OUT/"yen_carry_composite_alert.md"
    if not title_path.exists() or not body_path.exists():
        raise RuntimeError("no new composite alert to chart")
    model=build_model(payload,pending,previous,structural,targets,daily,
                      title_path.read_text(encoding="utf-8").strip(),body_path.read_text(encoding="utf-8"))
    render(model,PNG)
    MODEL.write_text(json.dumps(model,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("yen_carry_composite_data_png=created")


if __name__=="__main__":
    main()
