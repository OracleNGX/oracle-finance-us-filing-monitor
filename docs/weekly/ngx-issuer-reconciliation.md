# ORACLE FINANCE | NGX OFFICIAL DIRECTORY RECONCILIATION — PHASE 2B

- Reconciliation time (UTC): 2026-12-09T00:31:44.047660+00:00
- Official NGX directory: https://ngxgroup.com/exchange/trade/equities/listed-companies/
- Official equities register: https://doclib.ngxgroup.com/DownloadsContent/SHARES%20OUTSTANDING%20FOR%2020-11-2026.pdf
- NGX directory count: 146
- PDF extracted register count: 146
- Count difference: +0
- Identity corrections newly applied: 1
- Exception identities resolved (including already-correct rows): 2

## Confirmed corrections
- **FIRSTHOLDC — FIRST HOLDCO PLC → FIRSTHOLDC — FIRST HOLDCO PLC**
  - NGX official listed-companies directory and equities register confirm FIRSTHOLDC — FIRST HOLDCO PLC; the PDF extraction inserted a leading O in the name.
- **ACCESSCORP — ACCESS HOLDINGS PLC** (already corrected; verified against the configured official-directory mapping)

## Reconciliation outcome
- The prior 147-entry benchmark was incorrect. NGX's official directory search result reports 146 entries (1–25 of 146); the official 20 November 2026 equities PDF extraction also contains 146 securities.
- The earlier apparent one-security gap is therefore removed; no missing security is indicated by these two counts.
- This count match does not establish one-to-one identity matching for all 146 records. Full exact-ticker/name reconciliation remains a separate task.
- Both corrected records remain pending active-listing and security-type review.
- No issuer is approved for financial-statement comparison by this phase.

## Next gate
Complete a row-by-row match against all pages of the official NGX directory, resolve all unmatched names/tickers, then classify security type and active listing status. Only verified operating issuers proceed to the financial coverage register.
