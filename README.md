# Oracle Finance — U.S. Listed-Equity Filing Monitor

## Scope and issuer universe
The universe covers eligible listed equity securities in the Nasdaq Trader Nasdaq-listed directory and the NYSE rows in its Other Listed directory. It is an operational coverage universe, not a certified security master.

Latest successful refresh: 21 December 2026.

| Audit measure | Count |
|---|---:|
| Deduplicated NYSE/Nasdaq listing records | 8,408 |
| Eligible listed-equity records | 5,263 |
| Common equity | 4,949 |
| Depositary equity | 314 |
| Excluded non-common instruments | 3,145 |
| Manual review queue | 0 |

The automatic inclusion policy is common/ordinary shares and depositary interests representing ordinary/common equity. ETFs, closed-end funds, preferred securities, warrants, rights, debt, SPAC/corporate units, limited-partnership units/interests, and unsettled when-issued listings are excluded from the approved common-equity universe. A later refresh can admit an excluded when-issued security after the exchange directory identifies its settled common-share class.

## Regulatory-channel reconciliation
Issuer identity and filing-channel coverage are separate dimensions. The latest universe assigns:

| Primary filing channel | Eligible listings |
|---|---:|
| SEC EDGAR | 5,257 |
| FDIC Securities Exchange Act Filings | 5 |
| OCC Securities Filings / Reading Room | 1 |

Two listed bank issuers have no confirmed SEC CIK mapping in the exchange-directory/SEC issuer sources, but their primary regulator channel is identified. The seven bank issuers reconciled are recorded in `data/us-alternative-regulator-register.csv`:

- FDIC: FRBA, HIFS, NBN, RCBC, SSBI.
- SEC EDGAR: TOWN.
- OCC: ASBH.

The FDIC eFR system is the official source for Forms 3/4/5 and other securities disclosures by FDIC-supervised depository institutions. The OCC Reading Room is the official source for national-bank and federal-savings-association securities filings. The register currently documents the correct sources, but FDIC/OCC collection is **not yet automated**. Those six FDIC/OCC listings must not be represented as fully monitored by the SEC collector.

## SEC EDGAR collection
The SEC monitor loads only eligible listings whose `primary_filing_channel` is `SEC_EDGAR` and whose CIK is confirmed. It uses:
1. SEC current-filings Atom feed as a near-real-time supplementary discovery source.
2. SEC daily master indexes for the current date and previous seven calendar dates.
3. Accession-URL deduplication and a bounded seen-state.
4. Published U.S. RSS feed at `docs/oracle-us-filings.xml`.

The monitor writes `data/sec-index-coverage.json` with a date-by-date status, HTTP status and matched filing count. A 403 for the current UTC date is recorded as `PENDING_PUBLICATION` because the daily index may not yet have been published; a 403 for an earlier date is recorded as `ACCESS_DENIED`; HTTP 404 is recorded as `NOT_PUBLISHED`; weekends are `NON_BUSINESS_DAY`. A successful workflow run is not proof of complete index coverage if any prior business date remains unavailable. Review this audit before claiming full daily coverage.

## Filing forms
The SEC collector watches 8-K, 10-Q, 10-K, Forms 3/4/5, Schedules 13D/13G (including amendments), S-1, S-3, DEF 14A, 6-K, 20-F and 40-F.

## Telegram-only delivery
The U.S. monitor sends no email. It publishes the U.S. feed; `.github/workflows/global-feed.yml` aggregates the market feeds and sends new items through the configured Telegram bot.

Required GitHub Actions secrets:
- `SEC_USER_AGENT`: descriptive application name and monitored contact email for SEC fair-access identification.
- `TELEGRAM_BOT_TOKEN`: filing-alert bot token.
- `TELEGRAM_CHAT_ID`: destination Telegram chat ID.

No SMTP credentials are required by the U.S. monitor.

## Automation
- U.S. issuer universe refresh: weekdays, plus code-triggered and manual runs.
- U.S. SEC EDGAR monitor: every 15 minutes on weekdays, plus code-triggered and manual runs.
- Global feed aggregation and Telegram delivery: every 15 minutes on weekdays, and triggered when a market feed changes.

## Remaining coverage limitation
The SEC EDGAR component is operational, but U.S. filing coverage is not yet fully complete until the FDIC and OCC channels are automated and tested. The current source register is explicit about this limitation. RSS/Atom is supplementary and is not a completeness guarantee. The published U.S. RSS feed is capped at 500 items; seen-state retains filing identifiers to prevent repeat processing.

Filing alerts identify disclosures. They do not infer price impact or constitute personalized investment advice.
