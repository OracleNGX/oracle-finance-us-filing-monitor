# Oracle Finance Global Market Data Source Register
**Status:** Initial source assessment — 15 December 2026  
**Purpose:** Establish a defensible source, access, freshness and licensing basis before the EOD market-performance engine is enabled.

## 1. Publication rule
No market figure may be published unless the pipeline records its source, instrument/index identity, session date, observation timestamp, currency, delay status and retrieval time. A public webpage is not automatically an API, a redistribution licence, or permission for systematic extraction. Do not scrape or redistribute data where the provider's terms prohibit it.

## 2. Initial source assessment

| Market | Primary source / route | What is publicly established | Current implementation decision |
|---|---|---|---|
| NGX | NGX X-DataPortal and NGX Data Library | NGX advertises free access to seven days of historical price data; additional end-of-day and historical products are available. NGX states that market-data use and distribution are governed by its Market Data Agreement. | Investigate the public daily official list and portal access first. Confirm terms and whether programmatic retrieval and Telegram publication are permitted before production use. |
| United States | Nasdaq Data Link / exchange data products; official index providers | Nasdaq Data Link advertises APIs for U.S. equity bars and index data. Nasdaq's 2026 policy updates state that index data use and external distribution are subject to contractual terms; delayed GIDS is no longer offered to new clients from September 2026. | Separate U.S. listed-equity price access from index benchmark access. Do not assume a free Nasdaq/S&P/Dow Jones redistribution feed. Obtain a compliant source and document entitlements. |
| China — Shanghai | Shanghai Stock Exchange / China Investment Information Services (CIIS) | SSE describes official historical end-of-day data and directs overseas subscribers to CIIS. CIIS lists an annual subscription price for SSE and China index end-of-day historical data. | Treat historical data as subscription-based unless a specific permitted public source is verified. No production collector until access and redistribution rights are confirmed. |
| China — Shenzhen | Shenzhen Securities Information Co. (SSIC), authorised data distributor | SZSE states SSIC is exclusively authorised to manage and distribute SZSE securities information, with end-of-day and delayed data services. | Request/verify public access terms and permitted usage. Do not infer that the exchange website's visible figures constitute a redistributable bulk feed. |
| United Kingdom | London Stock Exchange index pages; LSEG Delayed Market Data | LSE index pages state data is delayed at least 15 minutes. LSEG publishes delayed pre-trade and post-trade files 15 minutes after initial publication for specified venues, subject to stated terms and data quality disclaimers. | Assess LSEG delayed files for permitted use and instrument coverage. Treat index values and individual-stock close data as separate entitlements until proven otherwise. |

## 3. Official references
- NGX data services: https://www.ngxgroup.com/exchange/data/
- NGX X-DataPortal: https://www.ngxgroup.com/exchange/data/x-dataportal/
- NGX historical data: https://ngxgroup.com/exchange/data/historical-data/
- NGX Data Library: https://www.ngxgroup.com/exchange/data/data-library/
- Nasdaq Data Link APIs: https://www.nasdaq.com/products/data/data-link/api
- Nasdaq Data News 2026-5: https://www.nasdaqtrader.com/TraderNews.aspx?id=DN2026-5
- Nasdaq index data policy: https://assets.ctfassets.net/mx0rke14e5yt/6HcbUEVbkBsdmwwe4ekxgV/67a77206836f5005e609ecec4e05103f/Nasdaq_Global_Index_Data_Policies_08032026_Updates.pdf
- Shanghai Stock Exchange data products: https://english.sse.com.cn/markets/dataservice/products/
- CIIS historical data: https://www.ciis.com.hk/hongkong/en/historicaldata1/index.shtml
- Shenzhen Stock Exchange data services: https://www.szse.cn/www/English/services/dataServices/
- London Stock Exchange indices: https://www.londonstockexchange.com/en/indices
- LSEG delayed market data: https://dmd.lseg.com/
- LSE market data access and licensing: https://www.londonstockexchange.com/en/markets-products/market-data

## 4. Required source qualification before coding
For each selected source, record:
1. Legal provider and authoritative source URL.
2. Available instruments and exact benchmark definitions.
3. Fields supplied: close, previous close, change, volume, value, breadth, sector and constituent data.
4. Timestamp, timezone, delay and final-close publication time.
5. Historical depth and correction/revision policy.
6. API, file, portal or manual delivery method; authentication and rate limits.
7. Licence, permitted internal use, external display, redistribution and automated publication terms.
8. Reliability monitoring and fallback source, if one is legally and technically usable.

## 5. Data model and quality controls
Normalise observations into a common schema without altering source values:
- market, exchange, MIC, instrument type, ticker/index code, instrument name
- session_date, observed_at_utc, retrieved_at_utc, timezone
- open, high, low, close, previous_close, absolute_change, percentage_change
- volume, traded_value, trades, advancers, decliners, unchanged, currency
- source_name, source_url, source_timestamp, delay_status, licence_status
- validation_status, exception_reason, raw_payload_reference

Store raw source responses alongside normalised records. Never overwrite a raw observation. Preserve revisions and corrections as new observations with provenance.

## 6. Publication gates
A market section may be published only if:
- The session date and exchange calendar are verified.
- The source is permitted for the intended use.
- The instrument and benchmark identities are validated.
- Price fields and percentage changes reconcile within source precision.
- Currency, units, timestamps and delay status are explicit.
- Stale, duplicate, missing or conflicting observations are rejected or visibly flagged.

If the data is unavailable or rights are unclear, mark the relevant metric **Data unavailable / not verified** and do not substitute an unofficial figure silently.

## 7. Scope and limitations
This register is an initial desk assessment, not a legal opinion, a completed vendor due-diligence review, or confirmation of live API access. It does not establish that all four markets can be covered comprehensively at zero cost. The EOD engine must remain in test mode until a compliant source is confirmed for each published data field.

## 8. Next engineering sequence
1. Validate NGX public daily official-list access and permitted publication use.
2. Identify compliant U.S. benchmark and equity-close sources, including licensing requirements.
3. Confirm CIIS/SSIC China data access and terms.
4. Test LSEG/LSE delayed files and index data access/terms.
5. Implement source adapters only after each route passes technical and usage qualification.
6. Run a shadow EOD report, compare figures with provider pages, and publish only after QA sign-off.

### NGX endpoint discovery — technical finding (15 December 2026)
The official NGX equities price-list page's JavaScript references the following JSON endpoint:
`https://doclib.ngxgroup.com/REST/api/statistics/equities/`
The request observed in the page source uses `market`, `sector`, `orderby`, `pageSize` and `pageNo` parameters. A manual diagnostic run returned HTTP 200 and 147 equity records with fields including Symbol, PrevClosingPrice, OpeningPrice, HighPrice, LowPrice, ClosePrice, Change, PercChange, Trades, Volume, Value, Market, Sector and TradeDate.

This establishes technical accessibility at the time tested, not a documented public API commitment, guaranteed completeness, service-level agreement, or permission for systematic extraction or redistribution. The endpoint must remain a test source until NGX terms and the Market Data Agreement are reviewed. A mid-session sample contained a null ClosePrice despite positive Trades and Volume; therefore intraday snapshots cannot be used as final closing data. The quality-audit script checks nulls, duplicates, trade dates, numeric validity, OHLC consistency and arithmetic reconciliation. No Telegram publication is enabled.
