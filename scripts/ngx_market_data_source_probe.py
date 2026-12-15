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

URL = "https://www.ngxgroup.com/exchange/data/equities-price-list/"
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
    page_text = re.sub(r"\\s+", " ", soup.get_text(" ", strip=True))
    result["page_delay_notice_found"] = bool(
        re.search(r"delayed\\s+at\\s+least\\s+30\\s+minutes|delayed\\s+by\\s+30\\s+minutes", page_text, re.I)
    )

    table = None
    required = {"company", "previous closing price", "close", "change", "trades", "volume", "value", "trade date"}
    for candidate in soup.find_all("table"):
        headers = [re.sub(r"\\s+", " ", th.get_text(" ", strip=True)).strip().lower()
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
    for tr in rows:
        cells = [re.sub(r"\\s+", " ", td.get_text(" ", strip=True)).strip()
                 for td in tr.find_all(["td", "th"])]
        if len(cells) >= len(result["header_columns"]) and cells:
            parsed.append(cells)
    result["parsed_rows"] = len(parsed)
    header_map = {name: i for i, name in enumerate(result["header_columns"])}
    trade_idx = header_map.get("trade date")
    if trade_idx is not None:
        dates = sorted({row[trade_idx] for row in parsed
                        if len(row) > trade_idx and row[trade_idx] and row[trade_idx] != "--"})
        result["distinct_trade_dates"] = dates
        result["rows_with_trade_date"] = sum(
            1 for row in parsed if len(row) > trade_idx and row[trade_idx] and row[trade_idx] != "--"
        )
    result["pagination_detected"] = bool(
        soup.select_one(".dataTables_paginate, .paginate_button, a.next, li.next")
    )
    missing = sorted(required - set(result["header_columns"]))
    if missing:
        result["notes"].append("Expected columns absent: " + ", ".join(missing))
    if not result["page_delay_notice_found"]:
        result["notes"].append("Could not verify the 30-minute delay notice from retrieved page text.")
    if result["parsed_rows"] == 0:
        result["notes"].append("No data rows were parsed.")
    if result["parsed_rows"] > 0 and result["rows_with_trade_date"] > 0 and not missing:
        result["technical_status"] = "PASS"
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    main()
