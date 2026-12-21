# Oracle Finance — U.S. SEC Filing Monitor

## Scope
Monitors eligible listed equity issuers on the Nasdaq and NYSE directories. The approved universe is generated from Nasdaq Trader's listed-security directories and matched to SEC issuer identifiers.

## Current audited universe
- 8,408 deduplicated Nasdaq/NYSE listing records.
- 5,262 eligible listed-equity records: 4,949 common equity and 313 depositary equity.
- 5,255 eligible records have an SEC CIK mapping; 7 eligible listed equities remain without a confirmed mapping.
- 32 instruments remain in manual review.
- 3,114 non-common instruments are excluded.

The exchange-directory output is an operational universe, not a certified security master. Partnership units, ambiguous depositary shares, when-issued listings and other unresolved structures remain outside the automatically approved coverage set.

## Collection method
1. The monitor loads only eligible, SEC-mapped records from `data/us-issuer-universe.csv`.
2. It polls the SEC current-filings Atom feed as a near-real-time supplement.
3. It reconciles the last eight calendar dates against SEC daily master indexes when those files are available.
4. It deduplicates filings by accession URL, retains a bounded seen-state, and publishes `docs/oracle-us-filings.xml`.
5. The global feed aggregator classifies the U.S. records alongside the other market feeds. Telegram delivery is handled by the unified Telegram workflow.

SEC daily indexes can be temporarily unavailable while a date's index is being published or when SEC access is restricted. The monitor skips a temporarily unavailable date and continues with the remaining dates and the current-filings feed. A successful run therefore does not imply that every daily index was accessible; review the run log for skipped dates.

## Filing forms monitored
8-K, 10-Q, 10-K, Forms 3/4/5, Schedules 13D/13G (including amendments), S-1, S-3, DEF 14A, 6-K, 20-F and 40-F.

## Telegram-only delivery
The U.S. monitor does not send email. It publishes the U.S. feed; `.github/workflows/global-feed.yml` aggregates the market feeds and sends new items through the Telegram bot.

Required GitHub Actions secrets:
- `SEC_USER_AGENT`: a descriptive application name and monitored contact email.
- `TELEGRAM_BOT_TOKEN`: the bot token used by the global filing-alert bot.
- `TELEGRAM_CHAT_ID`: the destination chat ID.

No SMTP credentials are required by the U.S. monitor.

## Automation
- U.S. issuer universe refresh: weekdays, plus code-triggered and manual runs.
- U.S. filing monitor: every 15 minutes on weekdays, plus code-triggered and manual runs.
- Global feed aggregation and Telegram delivery: every 15 minutes on weekdays.

## Operational limitations
- SEC CIK coverage is separate from equity eligibility. The 7 eligible securities without a confirmed CIK are not yet covered by EDGAR monitoring.
- RSS/Atom is a supplementary discovery channel, not a completeness guarantee.
- SEC daily-index availability and publication timing can vary.
- The published RSS feed is capped at the most recent 500 items; the seen-state retains filing identifiers to prevent repeat processing.
- Filing alerts identify disclosures; they do not infer price impact or constitute personalized investment advice.
