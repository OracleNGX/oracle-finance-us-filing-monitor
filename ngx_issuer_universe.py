#!/usr/bin/env python3
"""Discover the NGX-listed issuer directory and create a review-first universe.

This is deliberately fail-closed: it refuses to publish a partial first page as
an exchange-wide register. No issuer is silently deemed eligible for financial
statement comparison; eligibility requires a human-reviewed status.
"""
from __future__ import annotations

import csv
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE = Path(__file__).resolve().parent
SOURCE_URL = "https://ngxgroup.com/listed-companies/"
RAW_CSV = BASE / "data/ngx-listed-directory-raw.csv"
REGISTER_CSV = BASE / "data/ngx-issuer-register.csv"
REPORT = BASE / "docs/weekly/ngx-issuer-universe-discovery.md"
MIN_EXPECTED_ROWS = 100
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFinanceIssuerRegister/1.0; +mailto:officialoraclefinance@gmail.com)",
    "Accept": "text/html,application/xhtml+xml",
}


def norm(value: str) -> str:
    return re.sub(r"\\s+", " ", value or "").strip()


def fetch_html() -> str:
    last_error = None
    for attempt in range(3):
        try:
            response = requests.get(SOURCE_URL, headers=HEADERS, timeout=(15, 45))
            response.raise_for_status()
            if len(response.text) < 5000:
                raise RuntimeError("NGX directory response was unexpectedly short.")
            return response.text
        except requests.RequestException as exc:
            last_error = exc
    raise RuntimeError(f"Could not retrieve official NGX listed-company directory: {last_error}")


def parse_directory(html: str) -> list[dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    matches: list[dict[str, str]] = []
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if not rows:
            continue
        header_cells = [norm(c.get_text(" ", strip=True)).lower() for c in rows[0].find_all(["th", "td"])]
        if not all(any(key in cell for cell in header_cells) for key in ("company", "ticker", "sector")):
            continue
        indexes = {}
        for i, cell in enumerate(header_cells):
            if "company" in cell:
                indexes["company_name"] = i
            elif "ticker" in cell:
                indexes["ticker"] = i
            elif "sector" in cell:
                indexes["sector"] = i
            elif "date listed" in cell:
                indexes["date_listed"] = i
            elif "date incorporated" in cell:
                indexes["date_incorporated"] = i
        required = {"company_name", "ticker", "sector"}
        if not required.issubset(indexes):
            continue
        for row in rows[1:]:
            cells = [norm(c.get_text(" ", strip=True)) for c in row.find_all(["th", "td"])]
            if len(cells) <= max(indexes.values()):
                continue
            item = {key: cells[index] for key, index in indexes.items()}
            if item.get("company_name") and item.get("ticker"):
                matches.append(item)
    # Preserve the first occurrence while de-duplicating by ticker.
    unique = {}
    for item in matches:
        unique[item["ticker"].upper()] = item
    return list(unique.values())


def classify_for_review(company: str) -> tuple[str, str]:
    # Only obvious pooled/investment-vehicle labels are flagged as exclusions.
    # All other instruments remain review-required until checked against NGX
    # security type and issuer profile; this avoids guessing from company names.
    if re.search(r"\\b(ETF|EXCHANGE TRADED FUND|REAL ESTATE INVESTMENT TRUST|REIT|INFRASTRUCTURE DEBT FUND|INVESTMENT FUND)\\b", company, re.I):
        return "EXCLUDE_CANDIDATE", "Name indicates a fund, ETF or REIT; human confirmation required."
    return "REVIEW_REQUIRED", "Issuer/security type not yet independently classified."


def write_csv(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    html = fetch_html()
    records = parse_directory(html)
    if len(records) < MIN_EXPECTED_ROWS:
        raise RuntimeError(
            f"Fail-closed: parsed only {len(records)} unique issuers; expected at least "
            f"{MIN_EXPECTED_ROWS}. The directory may be paginated or JavaScript-loaded. "
            "No partial exchange-wide register has been published."
        )

    retrieved = datetime.now(timezone.utc).isoformat()
    raw_rows = []
    register_rows = []
    for item in records:
        raw = {
            "company_name": item.get("company_name", ""),
            "ticker": item.get("ticker", "").upper(),
            "sector": item.get("sector", ""),
            "date_listed": item.get("date_listed", ""),
            "date_incorporated": item.get("date_incorporated", ""),
            "source_url": SOURCE_URL,
            "retrieved_at_utc": retrieved,
        }
        raw_rows.append(raw)
        status, reason = classify_for_review(raw["company_name"])
        register_rows.append({
            **raw,
            "eligibility_status": status,
            "eligibility_reason": reason,
            "human_review_status": "PENDING",
            "financial_coverage_status": "NOT_ASSESSED",
        })

    fields = list(raw_rows[0].keys())
    write_csv(RAW_CSV, raw_rows, fields)
    register_fields = fields + ["eligibility_status", "eligibility_reason", "human_review_status", "financial_coverage_status"]
    write_csv(REGISTER_CSV, register_rows, register_fields)

    excluded = sum(x["eligibility_status"] == "EXCLUDE_CANDIDATE" for x in register_rows)
    pending = len(register_rows) - excluded
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(
        "# ORACLE FINANCE | NGX ISSUER UNIVERSE — DISCOVERY\n\n"
        f"Retrieved: {retrieved}\n"
        f"Official source: {SOURCE_URL}\n\n"
        f"- Unique listed-directory entries parsed: {len(register_rows)}\n"
        f"- Fund/ETF/REIT exclusion candidates requiring confirmation: {excluded}\n"
        f"- Other issuers requiring eligibility review: {pending}\n"
        "- **No entry is yet approved for automated financial comparison.**\n"
        "- The register is a discovery snapshot, not a claim that all listed entities are operating companies.\n"
        "- Names, tickers and sectors are copied from the official directory; eligibility remains subject to human review.\n"
        "- Financial coverage has not yet been assessed.\n\n"
        "**Next control:** reconcile security type and active listing status, approve eligible operating issuers, "
        "then map each approved ticker to the latest official financial statement.\n",
        encoding="utf-8",
    )
    print(f"NGX directory discovery complete: {len(register_rows)} entries.")
    print(f"Eligibility review required: {len(register_rows)}; exclusion candidates to confirm: {excluded}.")
    print(f"Created: {RAW_CSV.relative_to(BASE)}, {REGISTER_CSV.relative_to(BASE)}, {REPORT.relative_to(BASE)}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"NGX issuer-universe discovery failed safely: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
