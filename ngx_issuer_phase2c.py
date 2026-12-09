#!/usr/bin/env python3
"""Phase 2C: issuer-by-issuer cross-check against NGX official company profiles.

A profile match is identity evidence only. It does NOT prove current active
listing status, legal security type, or operating-company eligibility.
Unmatched/ambiguous records remain pending; this script never auto-approves.
"""
from __future__ import annotations
import csv, re, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, date
from pathlib import Path
from urllib.parse import urlencode
import requests
from bs4 import BeautifulSoup

BASE = Path(__file__).resolve().parent
SOURCE = BASE / "data/ngx-issuer-register.csv"
AUDIT = BASE / "data/ngx-issuer-phase2c-audit.csv"
BATCH_DIR = BASE / "data/ngx-issuer-phase2c-review-batches"
REPORT = BASE / "docs/weekly/ngx-issuer-phase2c.md"
PROFILE_BASE = "https://ngxgroup.com/exchange/data/company-profile/"
DIRECTORY_URL = "https://ngxgroup.com/listed-companies/"
BATCH_SIZE = 25
MAX_WORKERS = 5
TIMEOUT = 25
HEADERS = {"User-Agent": "OracleFinanceIssuerResearch/1.0 (issuer identity verification)"}

def read_rows():
    with SOURCE.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != 146:
        raise RuntimeError(f"Fail-closed: expected 146 source rows from the reconciled snapshot; found {len(rows)}.")
    required = {"ticker", "company_name", "sector"}
    if not required.issubset(rows[0]):
        raise RuntimeError("Issuer register missing required columns.")
    tickers = [r["ticker"].strip().upper() for r in rows]
    if len(set(tickers)) != len(tickers):
        raise RuntimeError("Duplicate ticker detected in source register.")
    return rows

def norm(value):
    value = value.upper().replace("&", " AND ")
    value = re.sub(r"[^A-Z0-9 ]", " ", value)
    value = re.sub(r"\b(PLC|LIMITED|LTD)\b", " ", value)
    return " ".join(value.split())

def check_profile(row):
    ticker = row["ticker"].strip().upper()
    company = row["company_name"].strip()
    # NGX profile pages use tdate to render the selected company profile.
    profile_date = date.today().isoformat() + "T00:00:00"
    url = PROFILE_BASE + "?" + urlencode({"directory":"companydirectory", "symbol":ticker, "tdate":profile_date})
    result = {
        "official_profile_url": url,
        "official_profile_http_status": "",
        "official_profile_identity_result": "NOT_VERIFIED",
        "official_profile_checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "official_profile_evidence": "",
    }
    try:
        response = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        result["official_profile_http_status"] = str(response.status_code)
        if response.status_code != 200:
            result["official_profile_identity_result"] = "PENDING_HTTP_ERROR"
            result["official_profile_evidence"] = f"HTTP {response.status_code}; no identity conclusion."
            return result
        soup = BeautifulSoup(response.text, "html.parser")
        body = " ".join(soup.stripped_strings)
        body_norm = norm(body)
        ticker_present = ticker in body_norm.split()
        company_norm = norm(company)
        company_present = bool(company_norm) and company_norm in body_norm
        if ticker_present and company_present:
            result["official_profile_identity_result"] = "MATCH"
            result["official_profile_evidence"] = "Official NGX profile response contains both the requested ticker and normalized issuer name."
        elif ticker_present or company_present:
            result["official_profile_identity_result"] = "PARTIAL_MATCH_REVIEW"
            result["official_profile_evidence"] = f"Only one identity element found (ticker_present={ticker_present}; company_name_present={company_present})."
        else:
            result["official_profile_identity_result"] = "NO_MATCH_REVIEW"
            result["official_profile_evidence"] = "Requested ticker and normalized issuer name were not both found in the official profile response."
    except requests.RequestException as exc:
        result["official_profile_identity_result"] = "PENDING_NETWORK_ERROR"
        result["official_profile_evidence"] = f"Request failed: {type(exc).__name__}; no identity conclusion."
    return result

def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(dict.fromkeys(k for row in rows for k in row.keys()))
    with path.open("w", newline="", encoding="utf-8") as f:
        w=csv.DictWriter(f, fieldnames=fields)
        w.writeheader(); w.writerows(rows)

def main():
    source_rows=read_rows()
    results={}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures={pool.submit(check_profile,row): row["ticker"] for row in source_rows}
        for future in as_completed(futures):
            results[futures[future]]=future.result()
    audited=[]
    for row in source_rows:
        extra=results[row["ticker"]]
        identity=extra["official_profile_identity_result"]
        audited.append({
            **row, **extra,
            "active_listing_status":"NOT_VERIFIED",
            "security_type_status":"NOT_VERIFIED",
            "operating_issuer_eligibility":"PENDING",
            "financial_coverage_status":"NOT_ASSESSED",
            "phase2c_disposition":"IDENTITY_PROFILE_MATCH_ONLY" if identity=="MATCH" else "MANUAL_REVIEW_REQUIRED",
        })
    write_csv(AUDIT,audited)
    BATCH_DIR.mkdir(parents=True,exist_ok=True)
    for old in BATCH_DIR.glob("ngx-issuer-phase2c-batch-*.csv"):
        old.unlink()
    for i in range(0,len(audited),BATCH_SIZE):
        write_csv(BATCH_DIR/f"ngx-issuer-phase2c-batch-{i//BATCH_SIZE+1:02d}.csv",audited[i:i+BATCH_SIZE])
    counts={}
    for row in audited:
        key=row["official_profile_identity_result"]
        counts[key]=counts.get(key,0)+1
    lines=[
        "# ORACLE FINANCE | NGX ISSUER VERIFICATION — PHASE 2C",
        "",
        f"- Generated (UTC): {datetime.now(timezone.utc).isoformat()}",
        f"- Source universe: {len(source_rows)} securities from NGX equities snapshot dated 20 November 2026.",
        f"- Official NGX profile endpoint: {PROFILE_BASE}",
        f"- Official listed-companies directory: {DIRECTORY_URL}",
        f"- Individual profile checks attempted: {len(audited)}",
        f"- Identity profile matches: {counts.get('MATCH',0)}",
        f"- Partial matches requiring review: {counts.get('PARTIAL_MATCH_REVIEW',0)}",
        f"- No-match responses requiring review: {counts.get('NO_MATCH_REVIEW',0)}",
        f"- HTTP errors: {counts.get('PENDING_HTTP_ERROR',0)}",
        f"- Network errors: {counts.get('PENDING_NETWORK_ERROR',0)}",
        f"- Manual review batches: {(len(audited)+BATCH_SIZE-1)//BATCH_SIZE} (maximum {BATCH_SIZE} records each)",
        "",
        "## Interpretation and controls",
        "- A MATCH means the official NGX company-profile response contained both the requested ticker and normalized issuer name. It is identity evidence only.",
        "- A partial match, no-match, HTTP error or network error is not an exclusion; it remains pending manual review.",
        "- Active listing status is NOT_VERIFIED for every row in this phase.",
        "- Security type is NOT_VERIFIED for every row in this phase. Funds, REITs, debt funds and other investment vehicles must be classified from authoritative evidence.",
        "- Operating-issuer eligibility remains PENDING for every row. No issuer is automatically approved or excluded.",
        "- Financial statement coverage remains NOT_ASSESSED. This phase does not start comparative financial analysis.",
        "",
        "## Output files",
        "- data/ngx-issuer-phase2c-audit.csv",
        "- data/ngx-issuer-phase2c-review-batches/ (six batches, up to 25 records each)",
        "",
        "## Next gate",
        "Review all identity exceptions and independently establish active listing and security type from NGX/issuer primary evidence before assigning operating-issuer eligibility.",
    ]
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(f"Phase 2C profile checks complete: {len(audited)} issuers; {counts.get('MATCH',0)} profile identity matches; no eligibility approvals.")
if __name__=="__main__":
    main()
