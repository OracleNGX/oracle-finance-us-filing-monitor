#!/usr/bin/env python3
"""Read-only validation of Kobo Terminal's free, delayed NGX API tier.

This probe checks market-summary and all-stocks endpoints. It emits metadata and
quality diagnostics only; it does not publish prices or send Telegram messages.
The free tier is documented for personal/internal use, not customer-facing
redistribution. Do not use this adapter for public reports without appropriate
display rights.
"""
from datetime import datetime, timezone
import json
import math
import os
import requests

BASE = "https://koboterminal.com/api/ngxdata"
TIMEOUT = (15, 45)


def get_json(path, api_key):
    response = requests.get(
        f"{BASE}/{path}",
        headers={"X-API-Key": api_key, "Accept": "application/json"},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return payload


def parse_date(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def main():
    api_key = os.environ.get("KOBO_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("KOBO_API_KEY secret is missing.")

    result = {
        "provider": "Kobo Terminal",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "plan_target": "Free / personal-internal use",
        "market_endpoint": "NOT_TESTED",
        "stocks_endpoint": "NOT_TESTED",
        "market_trade_date": None,
        "market_as_of": None,
        "market_stale_after": None,
        "market_status": None,
        "asi_present": False,
        "stock_count": 0,
        "unique_symbols": 0,
        "valid_price_rows": 0,
        "distinct_trade_dates": [],
        "sample_symbols": [],
        "technical_status": "FAILED",
        "publication_rights_status": "PERSONAL_INTERNAL_USE_ONLY",
        "notes": [],
    }

    market_payload = get_json("market", api_key)
    market = market_payload.get("data", market_payload)
    if not isinstance(market, dict):
        raise ValueError("Market endpoint returned no usable data object.")
    result["market_endpoint"] = "PASS"
    result["market_trade_date"] = parse_date(market.get("trade_date"))
    result["market_as_of"] = market.get("as_of") or market.get("updated_at")
    result["market_stale_after"] = market.get("stale_after")
    result["market_status"] = market.get("market_status")
    result["asi_present"] = isinstance(market.get("asi"), (int, float)) and math.isfinite(market["asi"])

    stocks_payload = get_json("stocks", api_key)
    stocks = stocks_payload.get("stocks")
    if not isinstance(stocks, list):
        raise ValueError("Stocks endpoint did not return a 'stocks' array.")
    result["stocks_endpoint"] = "PASS"
    result["stock_count"] = len(stocks)

    symbols = set()
    dates = set()
    valid = 0
    for stock in stocks:
        if not isinstance(stock, dict):
            continue
        symbol = str(stock.get("symbol") or "").strip().upper()
        price = stock.get("current_price")
        trade_date = parse_date(stock.get("trade_date"))
        if symbol:
            symbols.add(symbol)
        if (symbol and isinstance(price, (int, float)) and math.isfinite(price)
                and price >= 0 and trade_date):
            valid += 1
            dates.add(trade_date)

    result["unique_symbols"] = len(symbols)
    result["valid_price_rows"] = valid
    result["distinct_trade_dates"] = sorted(dates)
    result["sample_symbols"] = sorted(symbols)[:8]

    if not result["asi_present"]:
        result["notes"].append("Market summary is missing a valid ASI value.")
    if not result["market_trade_date"]:
        result["notes"].append("Market summary has no recognisable trade date.")
    if result["stock_count"] == 0 or valid == 0:
        result["notes"].append("No valid stock price rows were returned.")
    if len(dates) > 1:
        result["notes"].append("Stock rows contain multiple trade dates; investigate before reporting.")
    if result["market_stale_after"]:
        try:
            stale = datetime.fromisoformat(result["market_stale_after"].replace("Z", "+00:00"))
            if stale < datetime.now(timezone.utc):
                result["notes"].append("Provider marks the market snapshot as stale.")
        except ValueError:
            result["notes"].append("Provider stale_after timestamp is not parseable.")

    if (result["asi_present"] and result["market_trade_date"] and valid > 0
            and len(dates) == 1 and result["market_trade_date"] in dates
            and result["unique_symbols"] >= 100):
        result["technical_status"] = "PASS"
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
