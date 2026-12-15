#!/usr/bin/env python3
"""Read-only diagnostic for NGX's publicly referenced equities data endpoint.

The endpoint URL is taken from the official NGX price-list page's own
JavaScript. This probe only tests the public GET response and reports schema
metadata; it does not publish, persist, or redistribute market data.
"""
from datetime import datetime, timezone
import json
import re
import requests

PAGE_URL = "https://ngxgroup.com/exchange/data/equities-price-list/"
DATA_URL = "https://doclib.ngxgroup.com/REST/api/statistics/equities/"
PARAMS = {"market": "", "sector": "", "orderby": "", "pageSize": 300, "pageNo": 0}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFinanceSourceValidation/1.2)",
    "Accept": "application/json, text/plain, */*",
    "Referer": PAGE_URL,
}
TIMEOUT = (15, 45)


def find_records(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key, value in payload.items():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value
        for value in payload.values():
            found = find_records(value)
            if found is not None:
                return found
    return None


def main():
    result = {
        "source_page": PAGE_URL,
        "data_endpoint": DATA_URL,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "http_status": None,
        "content_type": None,
        "response_type": None,
        "top_level_keys": [],
        "record_count": 0,
        "sample_record_keys": [],
        "sample_record": None,
        "pagination_metadata": {},
        "technical_status": "FAILED",
        "publication_rights_status": "NOT_ASSESSED",
        "notes": [],
    }
    response = requests.get(DATA_URL, params=PARAMS, headers=HEADERS, timeout=TIMEOUT)
    result["http_status"] = response.status_code
    result["content_type"] = response.headers.get("Content-Type", "")
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError:
        result["response_type"] = "non_json"
        result["notes"].append("Endpoint returned a non-JSON response; body not reproduced.")
        print(json.dumps(result, indent=2))
        return

    result["response_type"] = type(payload).__name__
    if isinstance(payload, dict):
        result["top_level_keys"] = list(payload.keys())[:40]
        for key, value in payload.items():
            if not isinstance(value, (dict, list)):
                result["pagination_metadata"][key] = value
    records = find_records(payload)
    if records is None:
        result["notes"].append("No list of record objects was identifiable in the JSON response.")
    else:
        result["record_count"] = len(records)
        if records:
            result["sample_record_keys"] = list(records[0].keys())[:80]
            # Limit sample to one record and avoid excessive output.
            result["sample_record"] = {
                key: value for key, value in list(records[0].items())[:30]
            }
        result["technical_status"] = "PASS" if records else "INCOMPLETE"

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
