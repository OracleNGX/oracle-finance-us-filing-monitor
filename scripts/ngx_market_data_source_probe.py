#!/usr/bin/env python3
"""Read-only technical probe for the public NGX delayed equities price-list page.

This is a source-access test only. It does not publish, redistribute, persist or
send market prices. A separate NGX market-data agreement review is required
before any data is sent to Telegram or otherwise republished.
"""
from datetime import datetime, timezone
import json
import re
import requests
from bs4 import BeautifulSoup

URL = "https://ngxgroup.com/exchange/data/equities-price-list/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFinanceSourceValidation/1.0)",
    "Accept": "text/html,application/xhtml+xml",
}

def main():
    result = {
        "source": URL,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "http_status": None,
        "content_type": None,
        "page_delay_notice_found": False,
        "table_found": False,
        "header_columns": [],
        "parsed_rows": 0,
        "rows_with_trade_date": 0,
        "distinct_trade_dates": [],
        "pagination_detected": False,
        "technical_status": "FAILED",
        "publication_rights_status": "NOT_ASSESSED",
        "notes": [],
    }
    response = requests.get(URL, headers=HEADERS, timeout=(15, 45))
    result["http_status"] = response.status_code
    result["content_type"] = response.headers.get("Content-Type", "")
    response.raise_for_status()
    if "html" not in result["content_type"].lower():
        raise RuntimeError("The NGX price-list endpoint did not return HTML.")

    soup = BeautifulSoup(response.text, "html.parser")
    page_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    result["page_delay_notice_found"] = bool(
        re.search(r"delayed\s+at\s+least\s+30\s+minutes|delayed\s+by\s+30\s+minutes", page_text, re.I)
    )

    table = None
    required = {"company", "previous closing price", "close", "change", "trades", "volume", "value", "trade date"}
    for candidate in soup.find_all("table"):
        headers = [re.sub(r"\s+", " ", th.get_text(" ", strip=True)).strip().lower()
                   for th in candidate.find_all("th")]
        joined = " ".join(headers)
        if "company" in joined and "trade date" in joined and "close" in joined:
            table = candidate
            result["header_columns"] = headers
            break

    if table is None:
        result["notes"].append("No HTML table with Company, Close and Trade Date headers was detected.")
        raise RuntimeError(json.dumps(result, indent=2))

    result["table_found"] = True
    rows = table.find_all("tr")
    parsed = []
    header_map = {name: i for i, name in enumerate(result["header_columns"])}
    trade_idx = header_map.get("trade date")
    company_idx = header_map.get("company")
    # Accept common displayed date formats; never count the header label.
    date_pattern = re.compile(r"^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4})$")
    for tr in rows:
        cells = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)).strip()
                 for td in tr.find_all("td")]
        if len(cells) < len(result["header_columns"]):
            continue
        if trade_idx is None or company_idx is None or len(cells) <= max(trade_idx, company_idx):
            continue
        trade_date = cells[trade_idx]
        company = cells[company_idx]
        if not company or company.strip().lower() in {"company", "--"}:
            continue
        if not date_pattern.match(trade_date):
            continue
        parsed.append(cells)
    result["parsed_rows"] = len(parsed)
    if trade_idx is not None:
        dates = sorted({row[trade_idx] for row in parsed})
        result["distinct_trade_dates"] = dates
        result["rows_with_trade_date"] = len(parsed)
    result["pagination_detected"] = bool(
        soup.select_one(".dataTables_paginate, .paginate_button, a.next, li.next")
    )
    missing = sorted(required - set(result["header_columns"]))
    if missing:
        result["notes"].append("Expected columns absent: " + ", ".join(missing))
    if not result["page_delay_notice_found"]:
        result["notes"].append("Could not verify the 30-minute delay notice from retrieved page text.")
    if result["parsed_rows"] == 0:
        result["notes"].append("No valid market data rows with a company name and recognisable trade date were parsed. The page may populate rows dynamically or use a different date format.")
    if result["parsed_rows"] > 0 and result["rows_with_trade_date"] == result["parsed_rows"] and not missing:
        result["technical_status"] = "PASS"
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    main()
