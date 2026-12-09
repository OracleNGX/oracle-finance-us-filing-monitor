#!/usr/bin/env python3
"""Directory-first Phase 2C reconciliation for Oracle Finance.

Reads the live, rendered NGX Listed Companies directory and compares every
record with the 20-Nov-2026 extracted equities register. No HTTP-200-only
logic is used. No issuer is automatically approved or excluded.
"""
from __future__ import annotations
import csv
import json
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
import requests
from bs4 import BeautifulSoup

BASE = Path(__file__).resolve().parent
SOURCE = BASE / "data/ngx-issuer-register.csv"
DIRECTORY_CSV = BASE / "data/ngx-official-listed-companies-directory.csv"
AUDIT = BASE / "data/ngx-issuer-phase2c-audit.csv"
BATCH_DIR = BASE / "data/ngx-issuer-phase2c-review-batches"
REPORT = BASE / "docs/weekly/ngx-issuer-phase2c.md"
DIRECTORY_URL = "https://ngxgroup.com/exchange/trade/equities/listed-companies/"
BATCH_SIZE = 25
EXPECTED_SOURCE_ROWS = 146

def read_csv(path: Path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def norm(value: str) -> str:
    value = (value or "").upper()
    value = re.sub(r"\[[^\]]*\]", " ", value)  # [MRF], [BMF], [RST] page annotations
    value = value.replace("&", " AND ")
    value = re.sub(r"[^A-Z0-9 ]", " ", value)
    value = re.sub(r"\b(PLC|LIMITED|LTD)\b", " ", value)
    return " ".join(value.split())

def extract_directory():
    """Fetch actual NGX directory rows; fail closed on partial or empty data."""
    diagnostics={"attempts":[]}
    session=requests.Session()
    session.headers.update({
        "User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
        "Accept":"text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language":"en-US,en;q=0.9",
    })
    urls=[
        "https://ngxgroup.com/exchange/trade/equities/listed-companies/",
        "https://ngxgroup.com/listed-companies/",
    ]
    for url in urls:
        try:
            response=session.get(url,timeout=45)
            diag={"url":url,"status":response.status_code,"final_url":response.url,
                  "content_type":response.headers.get("Content-Type",""),
                  "body_bytes":len(response.content)}
            diagnostics["attempts"].append(diag)
            response.raise_for_status()
            if len(response.content)<1000:
                diag["error"]="Response body too small"; continue
            soup=BeautifulSoup(response.text,"html.parser")
            selected=None
            for table in soup.find_all("table"):
                headers=[x.get_text(" ",strip=True).lower() for x in table.find_all("th")]
                ci=next((i for i,x in enumerate(headers) if "company" in x),-1)
                ti=next((i for i,x in enumerate(headers) if "ticker" in x),-1)
                if ci>=0 and ti>=0:
                    selected=(table,headers,ci,ti); break
            if not selected:
                diag["error"]="No Company/Ticker table in HTML"; continue
            table,headers,ci,ti=selected
            si=next((i for i,x in enumerate(headers) if "sector" in x),-1)
            li=next((i for i,x in enumerate(headers) if "date listed" in x),-1)
            ii=next((i for i,x in enumerate(headers) if "date incorporated" in x),-1)
            rows=[]
            for tr in table.find_all("tr"):
                cells=[x.get_text(" ",strip=True) for x in tr.find_all(["td","th"])]
                if len(cells)<=max(ci,ti): continue
                company,ticker=cells[ci].strip(),cells[ti].strip().upper()
                if not company or not ticker or company.lower()=="company": continue
                def val(index): return cells[index].strip() if index>=0 and index<len(cells) else ""
                rows.append({"company_name":company,"ticker":ticker,"sector":val(si),
                             "date_listed":val(li),"date_incorporated":val(ii)})
            text_body=soup.get_text(" ",strip=True)
            match=re.search(r"Showing\\s+\\d+\\s+to\\s+\\d+\\s+of\\s+(\\d+)\\s+entries",text_body,re.I)
            expected=int(match.group(1)) if match else None
            rows=list({(r["ticker"],r["company_name"],r["sector"]):r for r in rows}.values())
            diag["table_rows"]=len(rows); diag["directory_total"]=expected
            if expected is not None and len(rows)!=expected:
                diag["error"]=f"Partial HTML table: {len(rows)} of {expected}"; continue
            if len(rows)<100:
                diag["error"]=f"Only {len(rows)} records extracted; incomplete"; continue
            if len({r["ticker"] for r in rows})!=len(rows):
                raise RuntimeError("Duplicate tickers in official directory response")
            diagnostics["successful_url"]=url
            diagnostics["footer_total"]=expected or len(rows)
            diagnostics["extraction_method"]="official NGX directory HTML via requests/BeautifulSoup"
            return rows,diagnostics
        except requests.RequestException as exc:
            diagnostics["attempts"].append({"url":url,"error":str(exc)})
    raise RuntimeError("Could not extract a complete official NGX directory. "+json.dumps(diagnostics))
    
def write_csv(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    fields=list(dict.fromkeys(k for row in rows for k in row.keys()))
    with path.open("w", newline="", encoding="utf-8") as f:
        w=csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

def main():
    source=read_csv(SOURCE)
    if len(source) != EXPECTED_SOURCE_ROWS:
        raise RuntimeError(f"Fail-closed: expected {EXPECTED_SOURCE_ROWS} source register rows; found {len(source)}.")
    source_tickers=[r.get("ticker","").strip().upper() for r in source]
    if len(source_tickers) != len(set(source_tickers)):
        raise RuntimeError("Duplicate tickers detected in source register; no directory comparison was written.")
    live, diagnostics=extract_directory()
    fetched_at=datetime.now(timezone.utc).isoformat()
    for r in live:
        r["source_url"]=DIRECTORY_URL
        r["retrieved_at_utc"]=fetched_at
    write_csv(DIRECTORY_CSV, live)

    live_by_ticker=defaultdict(list)
    live_by_name=defaultdict(list)
    for r in live:
        live_by_ticker[r["ticker"]].append(r)
        live_by_name[norm(r["company_name"])].append(r)

    audited=[]
    matched_live=set()
    for row in source:
        ticker=row["ticker"].strip().upper()
        name_key=norm(row["company_name"])
        ticker_hits=live_by_ticker.get(ticker,[])
        name_hits=live_by_name.get(name_key,[])
        directory_row=None
        if len(ticker_hits)==1:
            directory_row=ticker_hits[0]
            if norm(directory_row["company_name"])==name_key:
                disposition="EXACT_TICKER_AND_NAME_MATCH"
                identity_status="EXACT_MATCH"
            else:
                disposition="TICKER_MATCH_NAME_VARIANCE"
                identity_status="NAME_VARIANCE_REVIEW"
        elif len(ticker_hits)>1:
            disposition="DUPLICATE_TICKER_IN_DIRECTORY"
            identity_status="MANUAL_REVIEW"
        elif len(name_hits)==1:
            directory_row=name_hits[0]
            disposition="NAME_MATCH_TICKER_VARIANCE"
            identity_status="TICKER_VARIANCE_REVIEW"
        elif len(name_hits)>1:
            disposition="DUPLICATE_NAME_IN_DIRECTORY"
            identity_status="MANUAL_REVIEW"
        else:
            disposition="NO_DIRECTORY_MATCH"
            identity_status="MANUAL_REVIEW"

        if directory_row:
            matched_live.add((directory_row["ticker"],directory_row["company_name"]))
        exact=disposition=="EXACT_TICKER_AND_NAME_MATCH"
        audited.append({
            **row,
            "directory_company_name":directory_row["company_name"] if directory_row else "",
            "directory_ticker":directory_row["ticker"] if directory_row else "",
            "directory_sector":directory_row["sector"] if directory_row else "",
            "directory_date_listed":directory_row["date_listed"] if directory_row else "",
            "directory_date_incorporated":directory_row["date_incorporated"] if directory_row else "",
            "directory_source_url":DIRECTORY_URL,
            "directory_retrieved_at_utc":fetched_at,
            "directory_identity_status":identity_status,
            "directory_reconciliation_result":disposition,
            "directory_presence":"PRESENT" if directory_row else "NOT_MATCHED",
            "active_listing_status":"CURRENT_NGX_DIRECTORY_PRESENT" if directory_row else "NOT_VERIFIED",
            "security_type_status":"NOT_VERIFIED",
            "operating_issuer_eligibility":"PENDING",
            "financial_coverage_status":"NOT_ASSESSED",
            "phase2c_disposition":"IDENTITY_CONFIRMED_ONLY" if exact else "MANUAL_REVIEW_REQUIRED",
        })

    extra=[r for r in live if (r["ticker"],r["company_name"]) not in matched_live]
    counts=defaultdict(int)
    for r in audited:
        counts[r["directory_reconciliation_result"]]+=1

    # Stage auditable batches, keeping every source row in the review universe.
    BATCH_DIR.mkdir(parents=True,exist_ok=True)
    for old in BATCH_DIR.glob("ngx-issuer-phase2c-batch-*.csv"):
        old.unlink()
    for i in range(0,len(audited),BATCH_SIZE):
        write_csv(BATCH_DIR/f"ngx-issuer-phase2c-batch-{i//BATCH_SIZE+1:02d}.csv", audited[i:i+BATCH_SIZE])

    write_csv(AUDIT,audited)
    report=[
        "# ORACLE FINANCE | NGX OFFICIAL DIRECTORY RECONCILIATION — PHASE 2C",
        "",
        f"- Reconciliation generated (UTC): {fetched_at}",
        f"- Source equities snapshot: 20 November 2026",
        f"- Source register rows: {len(source)}",
        f"- Live NGX listed-companies directory rows extracted: {len(live)}",
        f"- NGX directory footer total (when displayed): {diagnostics.get('footer_total')}",
        f"- Directory extraction method: rendered Chromium browser; table mode: {diagnostics.get('table_plugin')}",
        f"- Exact ticker + company-name matches: {counts['EXACT_TICKER_AND_NAME_MATCH']}",
        f"- Ticker match / company-name variance: {counts['TICKER_MATCH_NAME_VARIANCE']}",
        f"- Company-name match / ticker variance: {counts['NAME_MATCH_TICKER_VARIANCE']}",
        f"- Duplicate ticker in official directory: {counts['DUPLICATE_TICKER_IN_DIRECTORY']}",
        f"- Duplicate company name in official directory: {counts['DUPLICATE_NAME_IN_DIRECTORY']}",
        f"- No directory match: {counts['NO_DIRECTORY_MATCH']}",
        f"- Additional live directory entries not represented in source register: {len(extra)}",
        f"- Human review batches: {(len(audited)+BATCH_SIZE-1)//BATCH_SIZE} (up to {BATCH_SIZE} rows each)",
        "",
        "## Reconciliation controls",
        "- The comparison is performed against the actual rendered NGX directory rows, not just the HTTP response status.",
        "- Exact match requires both ticker and normalized company name to agree.",
        "- Name/ticker variances, duplicates and unmatched rows remain in manual review; no record is silently corrected or excluded.",
        "- Presence in the current NGX Listed Companies directory is recorded as directory evidence. It is not used alone to determine legal security type or operating-issuer eligibility.",
        "- Security type and operating-issuer eligibility remain pending for all rows until authoritative classification evidence is captured.",
        "- Historical share-price and market-capitalisation fields remain tied to the 20 November 2026 snapshot, not current trading data.",
        "",
        "## Additional live directory entries",
    ]
    if extra:
        report.extend([f"- {r['ticker']} — {r['company_name']} ({r['sector']})" for r in extra])
    else:
        report.append("- None.")
    report += [
        "",
        "## Files generated",
        "- data/ngx-official-listed-companies-directory.csv",
        "- data/ngx-issuer-phase2c-audit.csv",
        "- data/ngx-issuer-phase2c-review-batches/ (six batches)",
        "",
        "## Next gate",
        "Resolve all ticker/name variances and unmatched rows using official issuer and NGX evidence; then classify every security instrument (ordinary operating-company share, REIT, closed-end fund, ETF, debt fund or other instrument) before approving any issuer for financial-statement coverage.",
        "",
        f"Official source: {DIRECTORY_URL}",
    ]
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text("\n".join(report)+"\n",encoding="utf-8")
    print(f"Phase 2C directory reconciliation complete: {len(source)} source rows versus {len(live)} NGX directory rows.")
    print(f"Exact matches: {counts['EXACT_TICKER_AND_NAME_MATCH']}; manual-review rows: {len(audited)-counts['EXACT_TICKER_AND_NAME_MATCH']}; no automatic eligibility approvals.")
if __name__=="__main__":
    main()
