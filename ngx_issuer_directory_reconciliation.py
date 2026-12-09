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
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

BASE = Path(__file__).resolve().parent
SOURCE = BASE / "data/ngx-issuer-register.csv"
DIRECTORY_CSV = BASE / "data/ngx-official-listed-companies-directory.csv"
AUDIT = BASE / "data/ngx-issuer-phase2c-audit.csv"
BATCH_DIR = BASE / "data/ngx-issuer-phase2c-review-batches"
REPORT = BASE / "docs/weekly/ngx-issuer-phase2c.md"
DIRECTORY_URL = "https://ngxgroup.com/listed-companies/"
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
    diagnostics = {}
    rows = []
    total_entries = None
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        try:
            page.goto(DIRECTORY_URL, wait_until="domcontentloaded", timeout=60000)
            try:
                page.wait_for_function(
                    """() => [...document.querySelectorAll('table')].some(t => {
                      const h=[...t.querySelectorAll('thead th')].map(x=>x.innerText.toLowerCase());
                      return h.some(x=>x.includes('company')) && h.some(x=>x.includes('ticker'));
                    })""",
                    timeout=45000
                )
            except PlaywrightTimeoutError:
                page.wait_for_timeout(5000)

            # Use the rendered table (not the profile page's JavaScript shell).
            # If DataTables is present, retrieve all filtered row nodes, including
            # rows on hidden pagination pages. Otherwise traverse the Next control.
            table_info = page.evaluate("""() => {
              const tables=[...document.querySelectorAll('table')];
              for (const t of tables) {
                const h=[...t.querySelectorAll('thead th')].map(x=>x.innerText.trim());
                const low=h.map(x=>x.toLowerCase());
                const ci=low.findIndex(x=>x.includes('company'));
                const ti=low.findIndex(x=>x.includes('ticker'));
                if(ci<0 || ti<0) continue;
                const si=low.findIndex(x=>x.includes('sector'));
                const li=low.findIndex(x=>x.includes('date listed'));
                const ii=low.findIndex(x=>x.includes('date incorporated'));
                let all=null, plugin='dom', dtPages=null, dtTotal=null;
                if(window.jQuery && window.jQuery.fn && window.jQuery.fn.dataTable &&
                   window.jQuery.fn.dataTable.isDataTable(t)) {
                  const api=window.jQuery(t).DataTable();
                  const info=api.page.info();
                  dtPages=info.pages;
                  dtTotal=info.recordsDisplay;
                  all=api.rows({search:'applied'}).nodes().toArray().map(tr =>
                    [...tr.cells].map(td=>td.innerText.trim()));
                  plugin=api.settings()[0].oFeatures.bServerSide
                    ? 'datatables-server-side' : 'datatables-client-side';
                }
                const visible=[...t.querySelectorAll('tbody tr')].map(tr =>
                  [...tr.cells].map(td=>td.innerText.trim()));
                const wrapper=t.closest('.dataTables_wrapper') || t.parentElement;
                const info=(wrapper && wrapper.innerText) || document.body.innerText;
                return {headers:h, indices:{ci,ti,si,li,ii}, all, visible,
                        plugin, dtPages, dtTotal, tableId:t.id || '', info:info.slice(-1200)};
              }
              return {error:'No rendered company/ticker table found',
                      tables:tables.length, body:document.body.innerText.slice(0,2500)};
            }""")
            diagnostics["table"] = table_info
            if table_info.get("error"):
                raise RuntimeError("Official NGX directory table was not rendered: " + str(table_info))
            ix = table_info["indices"]

            def pack(raw):
                if len(raw) <= max(ix.values()):
                    return None
                return {
                    "company_name": raw[ix["ci"]].strip(),
                    "ticker": raw[ix["ti"]].strip().upper(),
                    "sector": raw[ix["si"]].strip() if ix["si"] >= 0 else "",
                    "date_listed": raw[ix["li"]].strip() if ix["li"] >= 0 else "",
                    "date_incorporated": raw[ix["ii"]].strip() if ix["ii"] >= 0 else "",
                }

            if table_info.get("all") is not None:
                raw_rows = table_info["all"]
                expected = table_info.get("dtTotal") or total_entries
                if expected and len(raw_rows) < expected and table_info.get("dtPages"):
                    # Server-side DataTables expose only the current page in the DOM.
                    # Visit every page and wait for the draw event before collecting rows.
                    raw_rows = []
                    for page_index in range(int(table_info["dtPages"])):
                        current = page.evaluate("""async (pageNo) => {
                          const t=[...document.querySelectorAll('table')].find(t => {
                            const h=[...t.querySelectorAll('thead th')].map(x=>x.innerText.toLowerCase());
                            return h.some(x=>x.includes('company')) && h.some(x=>x.includes('ticker'));
                          });
                          const api=window.jQuery(t).DataTable();
                          if(api.page.info().page !== pageNo) {
                            await new Promise(resolve => {
                              let finished=false;
                              const done=()=>{if(!finished){finished=true;resolve();}};
                              window.jQuery(t).one('draw.dt',done);
                              api.page(pageNo).draw('page');
                              setTimeout(done,12000);
                            });
                          }
                          return [...t.querySelectorAll('tbody tr')].map(tr =>
                            [...tr.cells].map(td=>td.innerText.trim()));
                        }""", page_index)
                        raw_rows.extend(current)
                rows = [r for r in (pack(x) for x in raw_rows) if r and r["ticker"]]
            else:
                # Traverse pages. The site's visible footer reports the total.
                for page_no in range(1, 20):
                    current = page.evaluate("""() => {
                      const t=[...document.querySelectorAll('table')].find(t => {
                        const h=[...t.querySelectorAll('thead th')].map(x=>x.innerText.toLowerCase());
                        return h.some(x=>x.includes('company')) && h.some(x=>x.includes('ticker'));
                      });
                      if(!t) return [];
                      return [...t.querySelectorAll('tbody tr')].map(tr =>
                        [...tr.cells].map(td=>td.innerText.trim()));
                    }""")
                    rows.extend(r for r in (pack(x) for x in current) if r and r["ticker"])
                    info = page.locator("body").inner_text()
                    m = re.search(r"Showing\s+\d+\s+to\s+\d+\s+of\s+(\d+)\s+entries", info, re.I)
                    if m:
                        total_entries = int(m.group(1))
                    next_btn = page.locator("li.next a, li.next button, a.next, button.next, .paginate_button.next, a[aria-label='Next'], button[aria-label='Next']").first
                    if next_btn.count() == 0:
                        break
                    cls = (next_btn.get_attribute("class") or "").lower()
                    aria = (next_btn.get_attribute("aria-disabled") or "").lower()
                    disabled = next_btn.is_disabled() if next_btn.evaluate("(e)=>e.tagName==='BUTTON'") else False
                    if "disabled" in cls or aria == "true" or disabled:
                        break
                    first_before = current[0] if current else None
                    next_btn.click(timeout=10000)
                    page.wait_for_timeout(900)
                    next_rows = page.evaluate("""() => {
                      const t=[...document.querySelectorAll('table')].find(t => {
                        const h=[...t.querySelectorAll('thead th')].map(x=>x.innerText.toLowerCase());
                        return h.some(x=>x.includes('company')) && h.some(x=>x.includes('ticker'));
                      });
                      return t ? [...t.querySelectorAll('tbody tr')].map(tr =>
                        [...tr.cells].map(td=>td.innerText.trim())) : [];
                    }""")
                    if not next_rows or next_rows[0] == first_before:
                        break

            body_text = page.locator("body").inner_text()
            m = re.search(r"Showing\s+\d+\s+to\s+\d+\s+of\s+(\d+)\s+entries", body_text, re.I)
            if m:
                total_entries = int(m.group(1))
            if total_entries is None and table_info.get("dtTotal") is not None:
                total_entries = int(table_info["dtTotal"])
            diagnostics["footer_total"] = total_entries
            diagnostics["table_plugin"] = table_info.get("plugin")
        finally:
            browser.close()

    # De-duplicate identical DOM rows while retaining conflicting duplicates for audit.
    unique = {}
    for row in rows:
        key=(row["ticker"], row["company_name"], row["sector"])
        unique[key]=row
    rows=list(unique.values())
    if not rows:
        raise RuntimeError("NGX directory extraction returned zero data rows.")
    if total_entries is not None and len(rows) != total_entries:
        raise RuntimeError(f"Directory extraction incomplete: collected {len(rows)} unique rows; footer reports {total_entries}.")
    if total_entries is None and len(rows) < 100:
        raise RuntimeError(f"Directory extraction incomplete: collected only {len(rows)} records and no total count was found.")
    tickers=[r["ticker"] for r in rows]
    if len(tickers) != len(set(tickers)):
        raise RuntimeError("Duplicate tickers detected in official directory response; manual review required.")
    return rows, diagnostics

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
