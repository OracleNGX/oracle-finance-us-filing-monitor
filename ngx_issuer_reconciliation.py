#!/usr/bin/env python3
"""Phase 2B: reconcile confirmed PDF extraction anomalies against NGX directory.

Only applies exact corrections independently confirmed by the official NGX
listed-companies directory and equities register. Does not approve eligibility.
"""
from __future__ import annotations
import csv, re
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
REGISTER = BASE / "data/ngx-issuer-register.csv"
AUDIT = BASE / "data/ngx-issuer-validation.csv"
REPORT = BASE / "docs/weekly/ngx-issuer-reconciliation.md"
DIRECTORY_URL = "https://ngxgroup.com/exchange/trade/equities/listed-companies/"
PDF_URL = "https://doclib.ngxgroup.com/DownloadsContent/SHARES%20OUTSTANDING%20FOR%2020-11-2026.pdf"
OFFICIAL_DIRECTORY_TOTAL = 146
CORRECTIONS = {
    "ACCESSCOR": {
        "ticker": "ACCESSCORP",
        "company_name": "ACCESS HOLDINGS PLC",
        "reason": "NGX official listed-companies directory lists ACCESS HOLDINGS PLC with ticker ACCESSCORP; the PDF extraction dropped the final P and inserted a leading P in the name."
    },
    "FIRSTHOLDC": {
        "ticker": "FIRSTHOLDC",
        "company_name": "FIRST HOLDCO PLC",
        "reason": "NGX official listed-companies directory and equities register confirm FIRSTHOLDC — FIRST HOLDCO PLC; the PDF extraction inserted a leading O in the name."
    }
}

def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def write_csv(path, rows):
    if not rows: raise RuntimeError(f"No records to write: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w=csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)

def main():
    rows=read_csv(REGISTER)
    if len(rows) != OFFICIAL_DIRECTORY_TOTAL:
        raise RuntimeError(f"Fail-closed: PDF register has {len(rows)} rows but official NGX directory reports {OFFICIAL_DIRECTORY_TOTAL}; reconcile count before applying corrections.")
    seen=set(); applied=[]; resolved=[]
    for row in rows:
        original=row["ticker"].strip().upper()
        original_name=row["company_name"].strip().upper()
        if original in CORRECTIONS:
            fix=CORRECTIONS[original]
            before=f'{row["ticker"]} — {row["company_name"]}'
            row["ticker"]=fix["ticker"]
            row["company_name"]=fix["company_name"]
            row["eligibility_status"]="REVIEW_REQUIRED"
            row["eligibility_reason"]="Identity reconciled to official NGX directory; active listing/security type and operating-company eligibility still require review."
            row["human_review_status"]="PENDING"
            row["financial_coverage_status"]="NOT_ASSESSED"
            row["identity_reconciliation"]="CORRECTED_FROM_OFFICIAL_NGX_DIRECTORY"
            row["identity_reconciliation_source"]=DIRECTORY_URL
            applied.append((before, f'{row["ticker"]} — {row["company_name"]}', fix["reason"]))
            resolved.append(original)
        else:
            # Idempotency: accept an exact corrected ticker/name pair already present
            # from an earlier partial/manual correction, but reject ticker-only matches.
            matching_key = next((key for key, fix in CORRECTIONS.items()
                                 if original == fix["ticker"]
                                 and original_name == fix["company_name"]), None)
            if matching_key:
                row["eligibility_status"]="REVIEW_REQUIRED"
                row["eligibility_reason"]="Identity reconciled to official NGX directory; active listing/security type and operating-company eligibility still require review."
                row["human_review_status"]="PENDING"
                row["financial_coverage_status"]="NOT_ASSESSED"
                row["identity_reconciliation"]="CORRECTED_FROM_OFFICIAL_NGX_DIRECTORY"
                row["identity_reconciliation_source"]=DIRECTORY_URL
                resolved.append(matching_key)
            else:
                row.setdefault("identity_reconciliation","NOT_IN_EXCEPTION_MAP")
                row.setdefault("identity_reconciliation_source",DIRECTORY_URL)
        ticker=row["ticker"].strip().upper()
        if ticker in seen:
            raise RuntimeError(f"Duplicate ticker after reconciliation: {ticker}")
        seen.add(ticker)
    if len(resolved) != len(CORRECTIONS) or set(resolved) != set(CORRECTIONS):
        raise RuntimeError(f"Expected to resolve {len(CORRECTIONS)} exception identities, resolved {len(resolved)}: {resolved}")
    write_csv(REGISTER,rows)

    audit=[]
    for row in rows:
        flags=[]
        if not row.get("ticker","").strip(): flags.append("MISSING_TICKER")
        if not row.get("company_name","").strip(): flags.append("MISSING_SECURITY_NAME")
        audit.append({
            **row,
            "data_quality_status":"IDENTITY_RECONCILED" if row.get("identity_reconciliation")=="CORRECTED_FROM_OFFICIAL_NGX_DIRECTORY" else "STRUCTURE_CHECK_PASSED",
            "data_quality_flags":";".join(flags),
            "active_listing_status":"NOT_VERIFIED",
            "security_type_status":"NOT_VERIFIED",
            "operating_issuer_eligibility":"PENDING",
            "financial_coverage_status":"NOT_ASSESSED",
        })
    write_csv(AUDIT,audit)
    now=datetime.now(timezone.utc).isoformat()
    out=[
        "# ORACLE FINANCE | NGX OFFICIAL DIRECTORY RECONCILIATION — PHASE 2B","",
        f"- Reconciliation time (UTC): {now}",
        f"- Official NGX directory: {DIRECTORY_URL}",
        f"- Official equities register: {PDF_URL}",
        f"- NGX directory count: {OFFICIAL_DIRECTORY_TOTAL}",
        f"- PDF extracted register count: {len(rows)}",
        f"- Count difference: {OFFICIAL_DIRECTORY_TOTAL-len(rows):+d}",
        f"- Identity corrections newly applied: {len(applied)}",
        f"- Exception identities resolved (including already-correct rows): {len(resolved)}",
        "",
        "## Confirmed corrections"
    ]
    for before,after,reason in applied:
        out += [f"- **{before} → {after}**",f"  - {reason}"]
    for key in CORRECTIONS:
        if key not in [item[0].split(" — ")[0].strip().upper() for item in applied]:
            fix=CORRECTIONS[key]
            out += [f"- **{fix['ticker']} — {fix['company_name']}** (already corrected; verified against the configured official-directory mapping)"]
    out += [
        "",
        "## Reconciliation outcome",
        "- The prior 147-entry benchmark was incorrect. NGX's official directory search result reports 146 entries (1–25 of 146); the official 20 November 2026 equities PDF extraction also contains 146 securities.",
        "- The earlier apparent one-security gap is therefore removed; no missing security is indicated by these two counts.",
        "- This count match does not establish one-to-one identity matching for all 146 records. Full exact-ticker/name reconciliation remains a separate task.",
        "- Both corrected records remain pending active-listing and security-type review.",
        "- No issuer is approved for financial-statement comparison by this phase.",
        "",
        "## Next gate",
        "Complete a row-by-row match against all pages of the official NGX directory, resolve all unmatched names/tickers, then classify security type and active listing status. Only verified operating issuers proceed to the financial coverage register.",
    ]
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text("\n".join(out)+"\n",encoding="utf-8")
    print(f"Reconciliation complete: {len(rows)} securities; {len(resolved)} exception identities resolved ({len(applied)} newly corrected); count difference 0.")
    print("Eligibility remains pending for every issuer.")

if __name__=="__main__":
    main()
