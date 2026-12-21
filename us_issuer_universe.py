#!/usr/bin/env python3
"""Build a reconciled NYSE/Nasdaq listed-equity issuer universe from public directories.

Exchange directories define listing coverage; SEC's exchange mapping supplies CIKs.
Ambiguous/non-common instruments are retained in a review file, not silently discarded.
"""
import csv
import io
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)

NASDAQ_LISTED = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt"
OTHER_LISTED = "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt"
SEC_TICKERS = "https://www.sec.gov/files/company_tickers_exchange.json"
UA = os.getenv("SEC_USER_AGENT", "Oracle Finance issuer universe contact officialoraclefinance@gmail.com")

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": UA, "Accept-Encoding": "gzip, deflate", "Accept": "text/plain,application/json,*/*"})

EXCLUDE_TERMS = re.compile(
    r"\b(ETF|ETN|ETC|FUND|TRUST UNITS?|UNITS?|WARRANTS?|RIGHTS?|PREFERRED|"
    r"DEPOSITARY PREFERRED|PREFERENCE SHARES?|PFD|PREF|NOTES?|BONDS?|DEBENTURES?|SUBORDINATED DEBT|"
    r"CONVERTIBLE DEBT|SUBSCRIPTION RECEIPTS?|TANGIBLE EQUITY UNITS?)\b", re.I
)
COMMON_TERMS = re.compile(
    r"\b(COMMON STOCK|COMMON SHARES?|CLASS [A-Z0-9]+ COMMON|"
    r"ORDINARY SHARES?|ORDINARY SHARE|ORD SHARES?|CLASS [A-Z0-9]+ ORDINARY|"
    r"SUBORDINATE VOTING SHARES?|LIMITED VOTING SHARES?|REGISTERED SHARES?|"
    r"CAPITAL STOCK|CLASS [A-Z0-9]+ SHARES?|NEW YORK REGISTRY SHARES?)\b", re.I
)
DEPOSITARY_EQUITY = re.compile(r"\b(AMERICAN DEPOSITARY SHARES?|AMERICAN DEPOSITORY SHARES?|ADSs?|ADRs?|DEPOSITARY SHARES?)\b", re.I)
SPECIAL_REVIEW = re.compile(r"\b(LIMITED PARTNERSHIP|PARTNERSHIP UNITS?|BENEFICIAL INTEREST|"
                            r"DEPOSITARY RECEIPTS?|TRACKING STOCK|WHEN[- ]ISSUED)\b", re.I)

def get_text(url):
    r = SESSION.get(url, timeout=45)
    r.raise_for_status()
    return r.text

def get_json(url):
    r = SESSION.get(url, timeout=45)
    r.raise_for_status()
    return r.json()

def parse_pipe(text):
    lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("File Creation Time:")]
    if not lines:
        raise RuntimeError("Empty exchange directory")
    reader = csv.DictReader(io.StringIO("\n".join(lines)), delimiter="|")
    return [row for row in reader if row.get("Symbol") or row.get("ACT Symbol")]

def norm_symbol(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())

def sec_rows(raw):
    data = raw.get("data") if isinstance(raw, dict) else None
    if not isinstance(data, list):
        raise RuntimeError("Unexpected SEC company_tickers_exchange.json structure")
    out = {}
    for row in data:
        if not isinstance(row, list) or len(row) < 4:
            continue
        cik, name, ticker, exchange = row[:4]
        ex = str(exchange or "").strip().upper()
        if ex not in {"NYSE", "NASDAQ"}:
            continue
        key = (norm_symbol(ticker), ex)
        out[key] = {"cik": str(cik).zfill(10), "sec_name": str(name or "").strip()}
    return out

def classify_security(name, etf_flag="N"):
    label = str(name or "").strip()
    if str(etf_flag or "").upper() == "Y" or EXCLUDE_TERMS.search(label):
        return "EXCLUDE_NON_COMMON", "ETF/fund, preferred, debt, warrant, unit or rights instrument"
    if SPECIAL_REVIEW.search(label):
        return "REVIEW_REQUIRED", "Special equity structure requires manual classification"
    if COMMON_TERMS.search(label):
        return "INCLUDE_COMMON_EQUITY", "Exchange description explicitly identifies common/ordinary shares"
    if DEPOSITARY_EQUITY.search(label):
        return "INCLUDE_DEPOSITARY_EQUITY", "Listed ADS/ADR represents underlying foreign issuer equity"
    return "REVIEW_REQUIRED", "Security description does not establish common-stock status"

def main():
    retrieved = datetime.now(timezone.utc).isoformat(timespec="seconds")
    nasdaq = parse_pipe(get_text(NASDAQ_LISTED))
    other = parse_pipe(get_text(OTHER_LISTED))
    sec = sec_rows(get_json(SEC_TICKERS))

    listings = []
    for row in nasdaq:
        symbol = (row.get("Symbol") or "").strip()
        if not symbol or row.get("Test Issue", "N").upper() == "Y":
            continue
        listings.append({
            "symbol": symbol, "name": (row.get("Security Name") or "").strip(),
            "exchange": "NASDAQ", "market_tier": (row.get("Market Category") or "").strip(),
            "etf": (row.get("ETF") or "N").strip().upper(),
            "source": "Nasdaq Trader nasdaqlisted.txt",
        })

    for row in other:
        # Nasdaq's Other Listed directory identifies NYSE with Exchange=N.
        if (row.get("Exchange") or "").strip().upper() != "N":
            continue
        if (row.get("Test Issue") or "N").strip().upper() == "Y":
            continue
        symbol = (row.get("ACT Symbol") or "").strip()
        if not symbol:
            continue
        listings.append({
            "symbol": symbol, "name": (row.get("Security Name") or "").strip(),
            "exchange": "NYSE", "market_tier": "",
            "etf": (row.get("ETF") or "N").strip().upper(),
            "source": "Nasdaq Trader otherlisted.txt (NYSE exchange code N)",
        })

    # Deduplicate by exchange + normalized symbol, preserving source order.
    dedup = {}
    for item in listings:
        dedup[(item["exchange"], norm_symbol(item["symbol"]))] = item

    active, review, excluded = [], [], []
    for item in sorted(dedup.values(), key=lambda x: (x["exchange"], x["symbol"])):
        status, reason = classify_security(item["name"], item["etf"])
        sec_match = sec.get((norm_symbol(item["symbol"]), item["exchange"]), {})
        record = {
            "symbol": item["symbol"], "company_name": item["name"],
            "exchange": item["exchange"], "market_tier": item["market_tier"],
            "cik": sec_match.get("cik", ""),
            "sec_company_name": sec_match.get("sec_name", ""),
            "universe_status": status if sec_match else ("SEC_CIK_MISSING" if status in {"INCLUDE_COMMON_EQUITY", "INCLUDE_DEPOSITARY_EQUITY"} else status),
            "classification_reason": reason if sec_match else reason + ("; SEC CIK mapping not found" if status in {"INCLUDE_COMMON_EQUITY", "INCLUDE_DEPOSITARY_EQUITY"} else ""),
            "listing_source": item["source"], "sec_mapping_source": SEC_TICKERS,
            "retrieved_at_utc": retrieved,
        }
        if status in {"INCLUDE_COMMON_EQUITY", "INCLUDE_DEPOSITARY_EQUITY"} and sec_match:
            active.append(record)
        elif status == "EXCLUDE_NON_COMMON":
            excluded.append(record)
        else:
            review.append(record)

    fields = ["symbol","company_name","exchange","market_tier","cik","sec_company_name",
              "universe_status","classification_reason","listing_source","sec_mapping_source","retrieved_at_utc"]
    def write_csv(path, rows):
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)

    write_csv(DATA / "us-issuer-universe.csv", active)
    write_csv(DATA / "us-issuer-universe-review.csv", review)
    write_csv(DATA / "us-issuer-universe-excluded.csv", excluded)

    summary = {
        "retrieved_at_utc": retrieved,
        "source_directories": {"nasdaq_listed_rows": len(nasdaq), "other_listed_rows": len(other)},
        "listing_scope": "Nasdaq-listed directory plus NYSE rows from Nasdaq Other Listed directory (Exchange=N)",
        "deduplicated_nyse_nasdaq_listings": len(dedup),
        "active_listed_equity_with_sec_cik": len(active),
        "active_common_equity_with_sec_cik": sum(x["universe_status"] == "INCLUDE_COMMON_EQUITY" for x in active),
        "active_depositary_equity_with_sec_cik": sum(x["universe_status"] == "INCLUDE_DEPOSITARY_EQUITY" for x in active),
        "manual_review_rows": len(review),
        "excluded_non_common_rows": len(excluded),
        "active_by_exchange": dict(Counter(x["exchange"] for x in active)),
        "review_reasons": dict(Counter(x["classification_reason"] for x in review)),
        "coverage_warning": "Not a complete certified security master. Review unresolved instruments and SEC CIK gaps before declaring exhaustive coverage.",
    }
    (DATA / "us-issuer-universe-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if not active:
        raise SystemExit("No active issuer records generated; refusing to treat the universe build as successful.")

if __name__ == "__main__":
    main()
