#!/usr/bin/env python3
"""Phase 2A: audit NGX universe data quality and stage controlled review batches.

This stage does not approve or exclude issuers. It detects extraction anomalies,
compares the snapshot count with NGX's official listed-companies directory count,
and stages records for later active-listing/security-type reconciliation.
"""
from __future__ import annotations

import csv
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
SOURCE = BASE / "data/ngx-issuer-register.csv"
AUDIT = BASE / "data/ngx-issuer-validation.csv"
BATCH_DIR = BASE / "data/ngx-issuer-review-batches"
REPORT = BASE / "docs/weekly/ngx-issuer-validation.md"
OFFICIAL_DIRECTORY_URL = "https://ngxgroup.com/listed-companies/"
OFFICIAL_DIRECTORY_COUNT = 147  # NGX directory page currently displays 147 entries.
BATCH_SIZE = 25


def read_rows() -> list[dict[str, str]]:
    if not SOURCE.exists():
        raise RuntimeError(f"Missing issuer register: {SOURCE}")
    with SOURCE.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise RuntimeError("Issuer register is empty.")
    required = {"ticker", "company_name", "sector", "source_page", "source_url"}
    if not required.issubset(rows[0]):
        raise RuntimeError("Issuer register schema is missing required fields.")
    return rows


def row_flags(row: dict[str, str]) -> list[str]:
    flags: list[str] = []
    ticker = re.sub(r"[^A-Z0-9.]", "", row.get("ticker", "").upper())
    name = re.sub(r"\s+", " ", row.get("company_name", "").upper()).strip()
    first = re.sub(r"[^A-Z]", "", name.split(" ")[0]) if name else ""

    if not ticker:
        flags.append("MISSING_TICKER")
    if not name:
        flags.append("MISSING_SECURITY_NAME")
    if first and len(first) > 2 and ticker.startswith(first[1:]) and not ticker.startswith(first):
        flags.append("POSSIBLE_COLUMN_SHIFT_IN_NAME")
    if ticker and name and ticker in {"ACCESSCOR", "FIRSTHOLDC"}:
        flags.append("KNOWN_PDF_EXTRACTION_ALIGNMENT_CHECK")
    if not row.get("sector", "").strip():
        flags.append("MISSING_SECTOR")
    if not row.get("source_page", "").strip():
        flags.append("MISSING_SOURCE_PAGE")
    if not row.get("source_url", "").startswith("https://doclib.ngxgroup.com/"):
        flags.append("UNEXPECTED_SOURCE_DOMAIN")
    return flags


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    rows = read_rows()
    audited: list[dict[str, str]] = []
    for row in rows:
        flags = row_flags(row)
        audited.append({
            **row,
            "data_quality_status": "REVIEW_REQUIRED" if flags else "STRUCTURE_CHECK_PASSED",
            "data_quality_flags": ";".join(flags),
            "active_listing_status": "NOT_VERIFIED",
            "security_type_status": "NOT_VERIFIED",
            "operating_issuer_eligibility": "PENDING",
            "financial_coverage_status": "NOT_ASSESSED",
        })

    tickers = [r.get("ticker", "").strip().upper() for r in rows]
    duplicate_tickers = sorted(t for t, count in Counter(tickers).items() if t and count > 1)
    flagged = [r for r in audited if r["data_quality_status"] == "REVIEW_REQUIRED"]
    difference = OFFICIAL_DIRECTORY_COUNT - len(rows)

    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    for old in BATCH_DIR.glob("ngx-issuer-review-batch-*.csv"):
        old.unlink()
    ordered = sorted(audited, key=lambda r: (r.get("sector", ""), r.get("company_name", "")))
    for start in range(0, len(ordered), BATCH_SIZE):
        batch_no = start // BATCH_SIZE + 1
        batch = ordered[start:start + BATCH_SIZE]
        write_csv(BATCH_DIR / f"ngx-issuer-review-batch-{batch_no:02d}.csv", batch)

    write_csv(AUDIT, audited)
    retrieved = datetime.now(timezone.utc).isoformat()
    lines = [
        "# ORACLE FINANCE | NGX ISSUER VALIDATION — PHASE 2A",
        "",
        f"- Audit generated (UTC): {retrieved}",
        f"- Source snapshot: NGX equities register dated 20 November 2026",
        f"- Securities extracted from PDF: {len(rows)}",
        f"- Entries shown by NGX listed-companies directory: {OFFICIAL_DIRECTORY_COUNT}",
        f"- Count difference (directory minus PDF): {difference:+d}",
        f"- Duplicate tickers in extracted register: {len(duplicate_tickers)}",
        f"- Entries flagged for data-quality review: {len(flagged)}",
        f"- Entries passing structural checks only: {len(audited) - len(flagged)}",
        f"- Review batches staged: {(len(ordered) + BATCH_SIZE - 1) // BATCH_SIZE} (up to {BATCH_SIZE} entries each)",
        "",
        "## Data-quality exceptions",
    ]
    if flagged:
        for row in flagged:
            lines.append(
                f"- {row.get('ticker')} — {row.get('company_name')}: "
                f"{row.get('data_quality_flags')}"
            )
    else:
        lines.append("- No structural exceptions detected.")
    if duplicate_tickers:
        lines += ["", "## Duplicate tickers", *[f"- {t}" for t in duplicate_tickers]]
    lines += [
        "",
        "## Mandatory limitations",
        "- The official directory and PDF counts differ; the PDF snapshot is not yet reconciled to the full directory.",
        "- Structural checks do not prove that a security is actively listed or that it is an operating-company issuer.",
        "- No issuer has been approved or excluded in this phase.",
        "- Funds, REITs, investment vehicles and operating holding companies require security-type review, not name-only assumptions.",
        "- Historical prices, shares outstanding and market capitalisation in the source PDF are not current market data.",
        "",
        "## Next validation gate",
        "Reconcile every PDF security against the official NGX directory by exact ticker and security name; resolve missing/extra records and extraction shifts; then validate active listing status and security type before approval.",
        "",
        f"Official directory: {OFFICIAL_DIRECTORY_URL}",
    ]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"NGX Phase 2A audit complete: {len(rows)} rows; {len(flagged)} flagged; {difference:+d} directory/PDF count difference.")
    print(f"Created {AUDIT}, {REPORT}, and review batches.")


if __name__ == "__main__":
    main()
