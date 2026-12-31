#!/usr/bin/env python3
"""Read-only SEC 2026-Q3 regression: prove 13F highlights emerge WITHOUT news."""
import thirteenf_sector_watch_entry as entry

def main():
    w=entry.watch
    cik="0001536411"
    docs=w.recent_13f(cik)
    q3=next((x for x in docs if x["report_date"]=="2026-09-30"
             and x["accession"]=="0001536411-26-000011"),None)
    q2=next((x for x in docs if x["report_date"]=="2026-06-30"
             and x["accession"]=="0001536411-26-000006"),None)
    if not q3 or not q2:
        raise RuntimeError("Q3/Q2 actual SEC 13F filing not accessible")
    current,source=w.parse_holdings(cik,q3["accession"])
    previous,_=w.parse_holdings(cik,q2["accession"])
    if len(current)<55 or len(previous)<80:
        raise RuntimeError("SEC holdings truncated: refuse false liquidation")
    # Distinguish issuer name from CUSIP/title: both can change between
    # filings, so an apparent exit+new position may be a security ID change.
    for when,positions in (("current",current),("previous",previous)):
        evidence=[(k,r["issuer"],r["title"],int(r["shares"]))
                  for k,r in positions.items()
                  if "YPF" in str(r.get("issuer") or "").upper()]
        print(f"SEC_ISSUER_IDENTITY_DIAGNOSTIC period={when} rows={evidence}")
    changes=w.classify_changes(current,previous)
    # Diagnostic: apparent exit/new pairs for the same issuer can be SEC
    # identifier or share-class changes, not independent portfolio actions.
    entrants=[x for x in changes if x["action"]=="신규 매수"]
    departures=[x for x in changes if x["action"]=="전량 청산"]
    candidate_pairs=[
        (e.get("issuer"),e.get("cusip"),e.get("title"),int(e.get("shares") or 0),
         d.get("cusip"),d.get("title"),int(d.get("shares") or 0))
        for e in entrants for d in departures
        if str(e.get("issuer") or "").strip().upper()
            ==str(d.get("issuer") or "").strip().upper()
        and str(e.get("putcall") or "").upper()==str(d.get("putcall") or "").upper()
    ]
    print(f"SEC_POTENTIAL_ID_RECLASSIFICATION_PAIRED rows={candidate_pairs}")
    # Same CUSIP, revised SEC security title: not two offsetting trades.
    ypf=[x for x in changes if "YPF" in str(x.get("issuer") or "").upper()]
    if (len(ypf)!=1 or ypf[0]["action"]!="보유 확대"
            or int(ypf[0]["delta_shares"])!=403000):
        raise AssertionError(f"YPF false new+exit from title change: {ypf}")
    old_rate,old_basis=entry.FX_RATE,entry.FX_BASIS
    try:
        entry.FX_RATE=1334.87  # historical test rate, NOT live FX
        entry.FX_BASIS="2026-11-16 기준 SEC 자동발굴 회귀 검증"
        summary=entry.build_message_with_owner(
            "Duquesne Family Office",q3,q2,changes,source,
            current_holdings=current,previous_holdings=previous)
    finally:
        entry.FX_RATE,entry.FX_BASIS=old_rate,old_basis
    # These examples must emerge from the whole SEC holdings comparison;
    # no article is read, and no output is sent to Telegram.
    for needle in (
        "스페이스X","팔란티어(PLTR)","앱러빈(APP)",
        "AMD(AMD)","샌디스크(SNDK)","알파벳 A(GOOGL)",
        "유니티(U)","시게이트(STX)","아마존(AMZN)",
        "TSMC(TSM)","나테라(NTRA)","29.2%",
        "신규 편입","신고상 보유 종료",
    ):
        if needle not in summary:
            raise AssertionError(f"Important 13F fact omitted from automatic digest: {needle}")
    if "Ypf Sociedad Anonima 신고상 종료" in summary or "Ypf Sociedad Anonima 신규" in summary:
        raise AssertionError("Same-CUSIP title change still classified as liquidation/new entry")
    if not summary.startswith("[13F 핵심 변화 자동 추출]"):
        raise AssertionError("Old sector-only template still active")
    if len(summary)>3700:
        raise AssertionError("Automatic highlights exceed one Telegram message")
    print(f"13F_AUTO_OFFICIAL_REGRESSION_PASS source=SEC filings_current={len(current)}"
          f" filings_prior={len(previous)} changes={len(changes)}"
          f" report_chars={len(summary)} article_input=false telegram_sent=false")
    print("13F_AUTO_PREVIEW_BEGIN\n"+summary+"\n13F_AUTO_PREVIEW_END")
    # General history algorithm must recover the PLTR re-entry from real tables,
    # without using articles or a ticker allowlist.
    import thirteenf_history_watch as history
    series=history.collect_history(docs,q3)
    facts=history.detect(series)
    pltr=[x for x in facts if x["cusip"]=="69608A108" and x["kind"]=="reentry"]
    if len(pltr)!=1 or pltr[0]["shares"]!=80100 or pltr[0]["old_shares"]!=41710 or pltr[0]["old_period"]!="2024-12-31" or pltr[0]["absent_since"]!="2025-03-31" or pltr[0]["gap"]!=6:
        raise AssertionError(f"PLTR historical reentry not recovered from SEC: {pltr}")
    print(f"13F_HISTORY_LIVE_PASS coverage={sum(x is not None for x in series)}/{len(series)} all_facts={len(facts)} PLTR={pltr[0]['old_period']}:{pltr[0]['old_shares']} -> {pltr[0]['absent_since']}:absent -> {pltr[0]['shares']} telegram_sent=false")
    # Actual source-based full sector arithmetic; no send in regression.
    import thirteenf_industry_overview as industry
    report=industry.collect("Duquesne Family Office",docs,q3,resolve=True)
    groups=report["groups"]
    for sector in ("메모리·저장장치","반도체·장비","금·귀금속","기업용 소프트웨어·AI","바이오·제약"):
        if sector not in groups:
            raise AssertionError("Missing industry "+sector)
    mem=groups["메모리·저장장치"]
    if not mem["up"] or not mem["down"] or not any("SEAGATE" in x["issuer"].upper() for x in mem["up"]) or not any("SANDISK" in x["issuer"].upper() for x in mem["down"]):
        raise AssertionError("Storage mixed direction lost")
    bycusip={x["cusip"]:x for g in groups.values() for side in ("up","down") for x in g[side]}
    for cusip,qty in {"G7997R103":219790,"958102105":80960,"80004C200":-34900,
                      "861012102":-1487500,"23306J309":-210335}.items():
        if bycusip.get(cusip,{}).get("qty")!=qty:
            raise AssertionError("Verified SEC position delta mismatch "+cusip)
    if bycusip["861012102"] not in groups["반도체·장비"]["down"]:
        raise AssertionError("NY registry common shares excluded")
    if any(k in bycusip for k in ("Y95308105","94352A104")) or not report.get("corporate_actions"):
        raise AssertionError("Wave 1:1 corporate action classified as trade")
    if sum(len(g["up"])+len(g["down"]) for g in groups.values())!=report["count"]:
        raise AssertionError("Industry coverage accounting mismatch")
    pages=industry.pages("Duquesne Family Office",q3,report,1334.87,"테스트 환율",entry.PORTFOLIO_OWNER_KR["Duquesne Family Office"],"검증")
    for page in pages:
        entry.format_13f_telegram_html(page)
    print("13F_INDUSTRY_LIVE_PASS "+industry.audit(report))
    print("13F_INDUSTRY_PREVIEW_BEGIN\\n"+"\\n---\\n".join(pages)+"\\n13F_INDUSTRY_PREVIEW_END")
    # Real previously blocked 13G/A XML examples: exact reporting entity,
    # including joint filers with omitted cover-page CIK. No Telegram sends.
    import thirteenf_ownership_watch as ownership
    from decimal import Decimal
    for cik,acc,issuer_hint,shares,pct in (
        ("0000019617","0000019617-26-000417","0002065708",184545,"0.9"),
        ("0002012383","0002012383-26-004003","0000752714",3658917,"15.0"),
        ("0000895421","0000895421-26-000361","0002080023",919791,"2.2"),
    ):
        payload=w.http_json(w.SEC_DATA+"/submissions/CIK"+cik+".json")
        row=next((r for r in ownership.rows_from_submissions(payload,cik) if r["accession"]==acc),None)
        if not row or ownership.norm_cik(payload.get("cik"))!=cik or not payload.get("name"):
            raise AssertionError("Official ownership filing/name unavailable "+acc)
        root,_,_=ownership.read_xml(dict(row,issuer_hint=issuer_hint))
        owner=ownership.parse_document(root,cik,payload["name"])
        if not owner or owner["issuer_cik"]!=issuer_hint or owner["shares"]!=Decimal(shares) or owner["pct"]!=Decimal(pct):
            raise AssertionError("Real 13G/A identity or values mismatch "+acc)
        if not owner["security"] or not owner["event_date"]:
            raise AssertionError("Real 13G/A date or security missing "+acc)
        print("13DG_REAL_RECOVERY_REGRESSION_PASS "+acc+" shares="+str(owner["shares"])+" pct="+str(owner["pct"])+" method="+owner["identity_method"]+" telegram_sent=false")
    # Real Blackstone Q3 source and Q2 supplemental filings: no Telegram send.
    bx=w.recent_13f("0001393818")
    bx_q3=next((r for r in bx if r["accession"]=="0001193125-26-463513"),None)
    if not bx_q3:
        raise RuntimeError("Blackstone SEC Q3 original unavailable")
    prior,positions=w.previous_quarter_holdings(bx,bx_q3)
    current,_=w.parse_holdings(bx_q3["cik"],bx_q3["accession"])
    if not prior or len(prior.get("effective_accessions",[]))<4 or len(positions)<300 or len(current)<250:
        raise RuntimeError("Blackstone complete prior report and supplemental holdings not verified")
    print(f"BLACKSTONE_SEC_REGRESSION_PASS prior_filings={len(prior['effective_accessions'])} prior_positions={len(positions)} current_positions={len(current)} telegram_sent=false")

if __name__=="__main__":
    main()
