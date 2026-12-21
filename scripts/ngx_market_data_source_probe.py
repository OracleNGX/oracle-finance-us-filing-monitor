#!/usr/bin/env python3
"""Read-only quality audit of the NGX public equities statistics endpoint.

The endpoint is referenced by the official NGX equities price-list page's
JavaScript. This script fetches one 300-row page, audits the returned records,
and prints aggregate diagnostics only. It does not publish or redistribute data.
"""
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import json
import math
import requests

PAGE_URL = "https://ngxgroup.com/exchange/data/equities-price-list/"
DATA_URL = "https://doclib.ngxgroup.com/REST/api/statistics/equities/"
PARAMS = {"market": "", "sector": "", "orderby": "", "pageSize": 300, "pageNo": 0}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFinanceNGXQualityAudit/1.0)",
    "Accept": "application/json, text/plain, */*",
    "Referer": PAGE_URL,
}
TIMEOUT = (15, 45)
REQUIRED = ["Symbol", "TradeDate", "PrevClosingPrice", "ClosePrice",
            "Change", "PercChange", "Trades", "Volume", "Value"]
NUMERIC = ["PrevClosingPrice", "OpeningPrice", "HighPrice", "LowPrice",
           "ClosePrice", "Change", "PercChange", "Trades", "Volume", "Value"]


def find_records(payload):
    if isinstance(payload, list):
        if not payload or isinstance(payload[0], dict):
            return payload
    if isinstance(payload, dict):
        for value in payload.values():
            found = find_records(value)
            if found is not None:
                return found
    return None


def parse_date(value):
    if value is None:
        return None
    raw = str(value).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d %b %y"):
        try:
            return datetime.strptime(raw[:19] if "T" in fmt else raw, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def number(value):
    if value is None or value == "":
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def main():
    response = requests.get(DATA_URL, params=PARAMS, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    records = find_records(payload)
    if records is None:
        raise RuntimeError("No record array found in NGX endpoint response")

    symbols = []
    dates = []
    missing_by_field = Counter()
    invalid_numeric = Counter()
    exceptions = []
    duplicate_symbols = []
    date_counter = Counter()
    valid_close_count = 0
    null_close_with_trades = 0
    null_close_without_trades = 0
    reconciled_change = 0
    reconciled_pct = 0
    checked_change = 0
    checked_pct = 0
    pct_mismatch_samples = []
    change_mismatch_samples = []
    invalid_ohlc = 0
    traded_rows_missing_volume = 0
    traded_rows_missing_value = 0
    moved_rows_missing_change = 0
    moved_rows_missing_percentage = 0
    ambiguous_breadth_rows = 0

    for index, row in enumerate(records):
        symbol = str(row.get("Symbol") or "").strip().upper()
        if symbol:
            symbols.append(symbol)
        trade_date = parse_date(row.get("TradeDate"))
        if trade_date:
            dates.append(trade_date)
            date_counter[trade_date] += 1
        else:
            missing_by_field["TradeDate_invalid_or_missing"] += 1
            if len(exceptions) < 20:
                exceptions.append({"row": index, "symbol": symbol or None,
                                   "issue": "invalid_or_missing_trade_date",
                                   "raw_trade_date": row.get("TradeDate")})

        # Treat optional activity fields according to trading semantics below.
        # A blank Change/PercChange on an unchanged or non-traded security is not
        # automatically a missing-data defect; blank Volume/Value is expected
        # when Trades is zero.
        if not symbol:
            missing_by_field["Symbol"] += 1
        if not trade_date:
            missing_by_field["TradeDate"] += 1

        nums = {field: number(row.get(field)) for field in NUMERIC}
        for field in NUMERIC:
            raw = row.get(field)
            if raw not in (None, "") and nums[field] is None:
                invalid_numeric[field] += 1

        close = nums["ClosePrice"]
        prev = nums["PrevClosingPrice"]
        trades = nums["Trades"]
        if close is not None:
            valid_close_count += 1
        elif trades is not None and trades > 0:
            null_close_with_trades += 1
            if len(exceptions) < 20:
                exceptions.append({"row": index, "symbol": symbol or None,
                                   "issue": "null_close_despite_positive_trade_count",
                                   "trades": trades, "volume": nums["Volume"]})
        else:
            null_close_without_trades += 1

        if trades is not None and trades > 0:
            if nums["Volume"] is None:
                traded_rows_missing_volume += 1
            if nums["Value"] is None:
                traded_rows_missing_value += 1

        price_moved = close is not None and prev is not None and abs(close - prev) > 0.0000001
        if price_moved and row.get("Change") in (None, ""):
            moved_rows_missing_change += 1
        if price_moved and row.get("PercChange") in (None, ""):
            moved_rows_missing_percentage += 1

        if close is not None and prev is not None:
            # A source-reported percentage can diverge from the percentage
            # calculated from displayed rounded prices. Preserve both values;
            # flag the row for review rather than silently rewriting either.
            # Such rows are excluded from any derived breadth calculation.
            if (row.get("PercChange") not in (None, "") and
                    nums["PercChange"] is not None and prev != 0 and
                    abs(((close - prev) / prev) * 100 - nums["PercChange"]) > 0.02):
                ambiguous_breadth_rows += 1
            if row.get("Change") not in (None, "") and nums["Change"] is not None:
                checked_change += 1
                difference = (close - prev) - nums["Change"]
                if abs(difference) <= 0.011:
                    reconciled_change += 1
                elif len(change_mismatch_samples) < 20:
                    change_mismatch_samples.append({"symbol": symbol, "trade_date": trade_date, "previous_close": prev, "opening_price": nums["OpeningPrice"], "high": nums["HighPrice"], "low": nums["LowPrice"], "close": close, "reported_change": nums["Change"], "calculated_change": round(close-prev, 6), "reported_percentage": nums["PercChange"], "trades": trades, "volume": nums["Volume"], "value": nums["Value"], "market": row.get("Market"), "sector": row.get("Sector"), "difference": round(difference, 6)})
            if nums["PercChange"] is not None and prev != 0:
                checked_pct += 1
                expected_pct = ((close - prev) / prev) * 100
                difference_pct = expected_pct - nums["PercChange"]
                if abs(difference_pct) <= 0.02:
                    reconciled_pct += 1
                elif len(pct_mismatch_samples) < 20:
                    pct_mismatch_samples.append({"symbol": symbol, "trade_date": trade_date, "previous_close": prev, "opening_price": nums["OpeningPrice"], "high": nums["HighPrice"], "low": nums["LowPrice"], "close": close, "reported_change": nums["Change"], "reported_percentage": nums["PercChange"], "calculated_percentage": round(expected_pct, 6), "trades": trades, "volume": nums["Volume"], "value": nums["Value"], "market": row.get("Market"), "sector": row.get("Sector"), "close_equals_previous_close": close == prev, "difference_percentage_points": round(difference_pct, 6)})

        high, low = nums["HighPrice"], nums["LowPrice"]
        if high is not None and low is not None and high < low:
            invalid_ohlc += 1
            if len(exceptions) < 20:
                exceptions.append({"row": index, "symbol": symbol or None,
                                   "issue": "high_below_low", "high": high, "low": low})
        if close is not None and high is not None and close > high + 0.011:
            invalid_ohlc += 1
        if close is not None and low is not None and close < low - 0.011:
            invalid_ohlc += 1

    counts = Counter(symbols)
    duplicate_symbols = sorted([s for s, count in counts.items() if count > 1])
    local_now = datetime.now(ZoneInfo("Africa/Lagos"))
    local_time = local_now.time()
    if local_time < datetime.strptime("14:30", "%H:%M").time():
        session_phase = "INTRADAY"
    elif local_time < datetime.strptime("16:00", "%H:%M").time():
        session_phase = "POST_SESSION_PRE_FINAL_CAPTURE"
    else:
        session_phase = "POST_CLOSE_CANDIDATE_REQUIRES_OFFICIAL_RECONCILIATION"

    result = {
        "source_page": PAGE_URL,
        "endpoint": DATA_URL,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "retrieved_at_lagos": local_now.isoformat(),
        "session_phase": session_phase,
        "is_confirmed_eod_dataset": False,
        "http_status": response.status_code,
        "content_type": response.headers.get("Content-Type", ""),
        "requested_page_size": PARAMS["pageSize"],
        "record_count": len(records),
        "unique_nonblank_symbols": len(counts),
        "blank_symbol_rows": len(records) - len(symbols),
        "duplicate_symbols": duplicate_symbols[:30],
        "trade_date_counts": dict(sorted(date_counter.items())),
        "distinct_trade_dates": len(date_counter),
        "missing_or_invalid_by_field": dict(missing_by_field),
        "invalid_numeric_by_field": dict(invalid_numeric),
        "valid_close_records": valid_close_count,
        "null_close_with_positive_trades": null_close_with_trades,
        "null_close_without_positive_trades": null_close_without_trades,
        "change_reconciliation": {"checked": checked_change, "matched": reconciled_change},
        "percentage_reconciliation": {"checked": checked_pct, "matched": reconciled_pct, "mismatched": checked_pct - reconciled_pct, "tolerance_percentage_points": 0.02, "mismatch_samples": pct_mismatch_samples},
        "activity_completeness": {
            "traded_rows_missing_volume": traded_rows_missing_volume,
            "traded_rows_missing_value": traded_rows_missing_value,
            "moved_rows_missing_change": moved_rows_missing_change,
            "moved_rows_missing_percentage": moved_rows_missing_percentage,
        },
        "ambiguous_breadth_rows_due_to_percentage_divergence": ambiguous_breadth_rows,
        "change_reconciliation_mismatches": change_mismatch_samples,
        "ohlc_consistency_violations": invalid_ohlc,
        "exception_samples": exceptions,
        "technical_status": "PASS" if len(records) > 0 else "FAILED",
        "data_quality_status": "PASS" if (
            checked_change == reconciled_change and
            checked_pct > 0 and checked_pct == reconciled_pct and
            invalid_ohlc == 0 and not duplicate_symbols and
            not missing_by_field and not invalid_numeric and
            null_close_with_trades == 0 and traded_rows_missing_volume == 0 and
            traded_rows_missing_value == 0 and moved_rows_missing_change == 0 and
            moved_rows_missing_percentage == 0
        ) else "REVIEW_REQUIRED",
        "percentage_integrity_status": (
            "NOT_VERIFIABLE" if checked_pct == 0 else
            "PASS" if checked_pct == reconciled_pct else
            "SOURCE_REPORTED_DIVERGENCES_REVIEW"
        ),
        "publication_rights_status": "NOT_ASSESSED",
        "publication_status": "DO_NOT_PUBLISH_PENDING_RIGHTS_AND_CLOSE_VALIDATION",
        "notes": [
            "Null closing prices are not treated as zero or replaced with previous close.",
            "Intraday and post-session pre-final-capture observations must not be represented as final closing prices.",
            "A post-close candidate is not an approved EOD dataset until its session date, security universe and relevant activity fields are cross-checked against NGX's same-date official documents; do not assume Daily Official List Current Market Price or Business Done Price is identical to the price-list Close field.",
            "This diagnostic audits the returned page; confirm total-count/pagination semantics before asserting universe completeness.",
            "NGX market-data redistribution terms have not been assessed.",
            "Technical retrieval PASS does not mean publication approval; data-quality checks, official-session reconciliation and redistribution rights are separate gates.",
            "Percentage reconciliation ignores blank or non-numeric source values safely; if no numeric percentage values can be checked, percentage integrity is NOT_VERIFIABLE and data quality cannot PASS.",
            "Any percentage reconciliation mismatch is a hard data-quality failure (REVIEW_REQUIRED); a successful HTTP fetch must never produce a data-quality PASS while percentage integrity is unresolved.",
            "Percentage mismatches are retained with full price, activity and session fields for diagnosis; do not suppress or silently overwrite them.",
            "Blank Change/PercChange fields are treated as potentially normal for unchanged securities; they are required only where the displayed close differs from previous close.",
            "Blank Volume/Value fields are treated as expected only when Trades is zero; missing activity values on traded rows remain hard exceptions.",
            "Rows where source-reported percentage differs from the calculation using displayed rounded prices are marked ambiguous and must be excluded from derived breadth until resolved."
        ],
    }
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
