# ORACLE FINANCE | NGX ISSUER VALIDATION — PHASE 2A

- Audit generated (UTC): 2026-12-06T14:40:53.842579+00:00
- Source snapshot: NGX equities register dated 20 November 2026
- Securities extracted from PDF: 146
- Entries shown by NGX listed-companies directory: 147
- Count difference (directory minus PDF): +1
- Duplicate tickers in extracted register: 0
- Entries flagged for data-quality review: 2
- Entries passing structural checks only: 144
- Review batches staged: 6 (up to 25 entries each)

## Data-quality exceptions
- ACCESSCOR — PACCESS HOLDINGS PLC: POSSIBLE_COLUMN_SHIFT_IN_NAME;KNOWN_PDF_EXTRACTION_ALIGNMENT_CHECK
- FIRSTHOLDC — OFIRST HOLDCO PLC: POSSIBLE_COLUMN_SHIFT_IN_NAME;KNOWN_PDF_EXTRACTION_ALIGNMENT_CHECK

## Mandatory limitations
- The official directory and PDF counts differ; the PDF snapshot is not yet reconciled to the full directory.
- Structural checks do not prove that a security is actively listed or that it is an operating-company issuer.
- No issuer has been approved or excluded in this phase.
- Funds, REITs, investment vehicles and operating holding companies require security-type review, not name-only assumptions.
- Historical prices, shares outstanding and market capitalisation in the source PDF are not current market data.

## Next validation gate
Reconcile every PDF security against the official NGX directory by exact ticker and security name; resolve missing/extra records and extraction shifts; then validate active listing status and security type before approval.

Official directory: https://ngxgroup.com/listed-companies/
