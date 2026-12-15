#!/usr/bin/env python3
"""Read-only diagnostic for the public NGX delayed equities price-list page.

This probe discovers whether rows are server-rendered or loaded by page scripts.
It does not bypass access controls, publish, persist, or redistribute prices.
Publication rights remain a separate review gate.
"""
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
import json
import re

import requests
from bs4 import BeautifulSoup

URL = "https://ngxgroup.com/exchange/data/equities-price-list/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFinanceSourceValidation/1.1)",
    "Accept": "text/html,application/xhtml+xml,application/javascript",
}
TIMEOUT = (15, 45)
DATE_FORMATS = ("%d %b %y", "%d %B %Y", "%Y-%m-%d", "%Y/%m/%d",
                "%d/%m/%Y", "%d-%m-%Y")


def parse_trade_date(value):
    value = re.sub(r"\s+", " ", value or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    return None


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
        "script_assets_checked": 0,
        "dynamic_data_clues": [],
        "technical_status": "FAILED",
        "publication_rights_status": "NOT_ASSESSED",
        "notes": [],
    }
    session = requests.Session()
    session.headers.update(HEADERS)
    response = session.get(URL, timeout=TIMEOUT)
    result["http_status"] = response.status_code
    result["content_type"] = response.headers.get("Content-Type", "")
    response.raise_for_status()
    if "html" not in result["content_type"].lower():
        raise RuntimeError("The NGX price-list endpoint did not return HTML.")

    soup = BeautifulSoup(response.text, "html.parser")
    page_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    result["page_delay_notice_found"] = bool(re.search(
        r"delayed\s+at\s+least\s+30\s+minutes|delayed\s+by\s+30\s+minutes",
        page_text, re.I))

    required = {"company", "previous closing price", "close", "change",
                "trades", "volume", "value", "trade date"}
    table = None
    for candidate in soup.find_all("table"):
        headers = [re.sub(r"\s+", " ", th.get_text(" ", strip=True)).strip().lower()
                   for th in candidate.find_all("th")]
        if {"company", "close", "trade date"}.issubset(set(headers)):
            table = candidate
            result["header_columns"] = headers
            break

    parsed = []
    if table is not None:
        result["table_found"] = True
        headers = result["header_columns"]
        company_idx = headers.index("company")
        date_idx = headers.index("trade date")
        for tr in table.find_all("tr"):
            cells = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)).strip()
                     for td in tr.find_all("td")]
            if len(cells) < len(headers):
                continue
            company = cells[company_idx]
            trade_date = parse_trade_date(cells[date_idx])
            if company and company.lower() not in {"company", "--"} and trade_date:
                parsed.append({"company": company, "trade_date": trade_date})

    result["parsed_rows"] = len(parsed)
    result["rows_with_trade_date"] = len(parsed)
    result["distinct_trade_dates"] = sorted({row["trade_date"] for row in parsed})
    result["pagination_detected"] = bool(
        soup.select_one(".dataTables_paginate, .paginate_button, a.next, li.next")
        or re.search(r"showing\s+\d+\s+to\s+\d+\s+of\s+\d+\s+entries", page_text, re.I)
    )

    # Inspect same-origin JavaScript assets for documented page-side data-loading
    # clues. This is discovery only: no guessed/private endpoint is called.
    clues = []
    script_urls = []
    for tag in soup.find_all("script", src=True):
        asset_url = urljoin(URL, tag["src"])
        if urlparse(asset_url).netloc == urlparse(URL).netloc:
            script_urls.append(asset_url)
    for script in soup.find_all("script"):
        if script.string:
            matches = re.findall(
                r".{0,100}(?:ajax|dataTable|fetch\(|\.getJSON|api/|price.?list).{0,140}",
                script.string, re.I)
            clues.extend(matches[:8])

    for asset_url in script_urls[:12]:
        try:
            asset = session.get(asset_url, timeout=TIMEOUT)
            asset.raise_for_status()
            if len(asset.content) > 1_000_000:
                continue
            result["script_assets_checked"] += 1
            matches = re.findall(
                r".{0,100}(?:ajax|dataTable|fetch\(|\.getJSON|api/|price.?list).{0,140}",
                asset.text, re.I)
            clues.extend(matches[:8])
        except requests.RequestException as exc:
            result["notes"].append(
                f"Could not inspect script asset {urlparse(asset_url).path}: {type(exc).__name__}")

    result["dynamic_data_clues"] = list(dict.fromkeys(
        re.sub(r"\s+", " ", clue).strip() for clue in clues))[:20]

    missing = sorted(required - set(result["header_columns"]))
    if table is None:
        result["notes"].append("No HTML table with Company, Close and Trade Date headers was detected.")
    if missing and table is not None:
        result["notes"].append("Expected columns absent: " + ", ".join(missing))
    if not result["page_delay_notice_found"]:
        result["notes"].append("Could not verify the 30-minute delay notice from retrieved page text.")
    if result["parsed_rows"] == 0:
        result["notes"].append(
            "No rows with a recognised trade date were present in the server response. "
            "Use the script clues to identify the page's public data-loading mechanism; "
            "do not infer or call an undocumented endpoint.")
    if table is not None and result["parsed_rows"] > 0 and not missing:
        result["technical_status"] = "PASS"

    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
