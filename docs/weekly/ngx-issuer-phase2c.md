# ORACLE FINANCE | NGX ISSUER VERIFICATION — PHASE 2C

- Generated (UTC): 2026-12-09T00:42:32.678380+00:00
- Source universe: 146 securities from NGX equities snapshot dated 20 November 2026.
- Official NGX profile endpoint: https://ngxgroup.com/exchange/data/company-profile/
- Official listed-companies directory: https://ngxgroup.com/listed-companies/
- Individual profile checks attempted: 146
- Identity profile matches: 0
- Partial matches requiring review: 1
- No-match responses requiring review: 145
- HTTP errors: 0
- Network errors: 0
- Manual review batches: 6 (maximum 25 records each)

## Interpretation and controls
- A MATCH means the official NGX company-profile response contained both the requested ticker and normalized issuer name. It is identity evidence only.
- A partial match, no-match, HTTP error or network error is not an exclusion; it remains pending manual review.
- Active listing status is NOT_VERIFIED for every row in this phase.
- Security type is NOT_VERIFIED for every row in this phase. Funds, REITs, debt funds and other investment vehicles must be classified from authoritative evidence.
- Operating-issuer eligibility remains PENDING for every row. No issuer is automatically approved or excluded.
- Financial statement coverage remains NOT_ASSESSED. This phase does not start comparative financial analysis.

## Output files
- data/ngx-issuer-phase2c-audit.csv
- data/ngx-issuer-phase2c-review-batches/ (six batches, up to 25 records each)

## Next gate
Review all identity exceptions and independently establish active listing and security type from NGX/issuer primary evidence before assigning operating-issuer eligibility.
