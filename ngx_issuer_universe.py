#!/usr/bin/env python3
"""Build a review-first NGX issuer universe from an official NGX equities PDF.

The live listed-companies page is JavaScript-rendered and its raw HTML did not
contain the directory table. This collector therefore uses NGX's downloadable
equities register, preserving board/sector and the document's as-of date.
Eligibility is never inferred solely from the company name.
"""
from __future__ import annotations

import csv
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber
import requests

BASE = Path(__file__).resolve().parent
SOURCE_URL = (
    "https://doclib.ngxgroup.com/DownloadsContent/"
    "SHARES%20OUTSTANDING%20FOR%2020-11-2026.pdf"
)
SOURCE_AS_OF = "2026-11-20"
RAW_CSV = BASE / "data/ngx-listed-directory-raw.csv"
REGISTER_CSV = BASE / "data/ngx-issuer-register.csv"
REPORT = BASE / "docs/weekly/ngx-issuer-universe-discovery.md"
MIN_EXPECTED_ROWS = 80
HEADERS = {
    "User-Agent": "Oracle Finance issuer research contact officialoraclefinance@gmail.com",
    "Accept": "application/pdf",
}


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def fetch_pdf() -> bytes:
    response = requests.get(SOURCE_URL, headers=HEADERS, timeout=(20, 60))
    response.raise_for_status()
    data = response.content
    if not data.startswith(b"%PDF") or len(data) < 20_000:
        raise RuntimeError("NGX source did not return a valid PDF document.")
    return data


def is_header(row: list[str]) -> bool:
    joined = " ".join(row).lower()
    return "symbol" in joined and "security name" in joined


def parse_pdf(data: bytes) -> list[dict[str, str]]:
    records: dict[str, dict[str, str]] = {}
    import io
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) < 15:
            raise RuntimeError(f"Official NGX PDF unexpectedly short: {len(pdf.pages)} pages.")
        for page_number, page in enumerate(pdf.pages, start=1):
            page_text = page.extract_text() or ""
            board = ""
            for line in page_text.splitlines():
                upper = clean(line).upper()
                if upper in {"PREMIUM BOARD", "PRIMARY EQUITY MARKET", "GROWTH BOARD"}:
                    board = upper
            sector = ""
            for line in page_text.splitlines():
                upper = clean(line).upper()
                if upper in {
                    "AGRICULTURE", "CONGLOMERATES", "CONSTRUCTION/REAL ESTATE",
                    "CONSUMER GOODS", "FINANCIAL SERVICES", "HEALTHCARE", "ICT",
                    "INDUSTRIAL GOODS", "INVESTMENT", "NATURAL RESOURCES",
                    "OIL AND GAS", "SERVICES", "UTILITIES"
                }:
                    sector = upper

            tables = page.extract_tables()
            for table in tables:
                if not table:
                    continue
                header_index = next((i for i, row in enumerate(table) if is_header([clean(x) for x in row])), None)
                if header_index is None:
                    continue
                header = [clean(x).lower() for x in table[header_index]]
                def idx(*needles: str) -> int | None:
                    return next((i for i, h in enumerate(header) if any(n in h for n in needles)), None)
                symbol_i = idx("symbol")
                name_i = idx("security name")
                nominal_i = idx("nominal value")
                price_i = idx("closing price")
                shares_i = idx("shares outstanding")
                cap_i = idx("market cap")
                if None in (symbol_i, name_i):
                    continue
                for row in table[header_index + 1:]:
                    cells = [clean(x) for x in row]
                    if len(cells) <= max(symbol_i, name_i):
                        continue
                    symbol = cells[symbol_i].upper().replace(" ", "")
                    name = cells[name_i].upper()
                    if not symbol or not name or symbol.lower() == "symbol":
                        continue
                    if not re.fullmatch(r"[A-Z0-9.\-]{1,20}", symbol):
                        continue
                    def cell(i: int | None) -> str:
                        return cells[i] if i is not None and i < len(cells) else ""
                    records[symbol] = {
                        "ticker": symbol,
                        "company_name": name,
                        "board": board,
                        "sector": sector,
                        "nominal_value": cell(nominal_i),
                        "closing_price_on_source_date": cell(price_i),
                        "shares_outstanding_on_source_date": cell(shares_i),
                        "market_cap_on_source_date": cell(cap_i),
                        "source_page": str(page_number),
                    }
    return list(records.values())


def review_classification(row: dict[str, str]) -> tuple[str, str]:
    name = row["company_name"]
    sector = row["sector"]
    if re.search(r"\b(ETF|EXCHANGE TRADED FUND|REAL ESTATE INVESTMENT TRUST|REIT|INFRASTRUCTURE DEBT FUND|INVESTMENT FUND)\b", name, re.I):
        return "EXCLUDE_CANDIDATE", "Name suggests a fund/REIT; verify legal security type before exclusion."
    if sector == "INVESTMENT":
        return "EXCLUDE_CANDIDATE", "Investment-sector classification requires security-type review."
    return "REVIEW_REQUIRED", "Confirm active listing, issuer status and operating-company eligibility."


def write_csv(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    records = parse_pdf(fetch_pdf())
    if len(records) < MIN_EXPECTED_ROWS:
        raise RuntimeError(
            f"Fail-closed: extracted {len(records)} unique securities from the official NGX PDF; "
            f"minimum expected is {MIN_EXPECTED_ROWS}. No register published."
        )

    retrieved = datetime.now(timezone.utc).isoformat()
    raw_rows = []
    register_rows = []
    for item in records:
        raw = {
            **item,
            "source_url": SOURCE_URL,
            "source_as_of": SOURCE_AS_OF,
            "retrieved_at_utc": retrieved,
        }
        raw_rows.append(raw)
        status, reason = review_classification(raw)
        register_rows.append({
            **raw,
            "eligibility_status": status,
            "eligibility_reason": reason,
            "human_review_status": "PENDING",
            "financial_coverage_status": "NOT_ASSESSED",
        })

    fields = list(raw_rows[0].keys())
    write_csv(RAW_CSV, raw_rows, fields)
    register_fields = fields + [
        "eligibility_status", "eligibility_reason",
        "human_review_status", "financial_coverage_status"
    ]
    write_csv(REGISTER_CSV, register_rows, register_fields)

    candidates = sum(r["eligibility_status"] == "EXCLUDE_CANDIDATE" for r in register_rows)
    report = (
        "# ORACLE FINANCE | NGX ISSUER UNIVERSE — OFFICIAL DIRECTORY DISCOVERY\n\n"
        f"- Source: [NGX List of Equities, as of 20 November 2026]({SOURCE_URL})\n"
        f"- Retrieved: {retrieved}\n"
        f"- Unique securities extracted: {len(register_rows)}\n"
        f"- Exclusion candidates requiring confirmation: {candidates}\n"
        f"- Remaining entries requiring eligibility review: {len(register_rows) - candidates}\n\n"
        "## Coverage and control notes\n"
        "- This is an official NGX equities snapshot, not a real-time active-listing check.\n"
        "- It contains securities, not exclusively operating companies; funds and other vehicles require classification.\n"
        "- Every entry remains PENDING human eligibility review. No entry is yet approved for automated comparative analysis.\n"
        "- Prices, shares outstanding and market capitalisation are retained only as source-date reference fields; they are not current quotes.\n"
        "- Financial-statement coverage has not yet been assessed.\n\n"
        "**Next control:** reconcile the register against current active listings and security types, approve eligible operating issuers, "
        "then map each approved ticker to its latest official financial statement.\n"
    )
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(report, encoding="utf-8")
    print(f"NGX official PDF discovery complete: {len(register_rows)} unique securities.")
    print(f"Eligibility review remains pending for all {len(register_rows)} entries.")
    print(f"Created {RAW_CSV}, {REGISTER_CSV}, {REPORT}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"NGX issuer-universe discovery failed safely: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
