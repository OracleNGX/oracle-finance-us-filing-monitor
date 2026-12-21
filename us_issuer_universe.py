#!/usr/bin/env python3
"""Build NYSE/Nasdaq listed-equity universe with independent SEC coverage status."""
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
SEC_ALL_TICKERS = "https://www.sec.gov/files/company_tickers.json"
UA = os.getenv("SEC_USER_AGENT", "Oracle Finance issuer universe contact officialoraclefinance@gmail.com")

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": UA, "Accept-Encoding": "gzip, deflate", "Accept": "text/plain,application/json,*/*"})

EXCLUDE_TERMS = re.compile(
    r"\b(ETF|ETN|ETC|FUND|WARRANTS?|RIGHTS?|PREFERRED|PREFERENCE SHARES?|PFD|PREF|"
    r"NOTES?|BONDS?|DEBENTURES?|SUBORDINATED DEBT|CONVERTIBLE DEBT|SUBSCRIPTION RECEIPTS?|"
    r"TANGIBLE EQUITY UNITS?|STRATS|CORTS|TRUST PREFERENCE|DEPOSITARY PREFERRED)\b", re.I
)
COMMON_TERMS = re.compile(
    r"\b(COMMON STOCK|COMMON SHARES?|CLASS [A-Z0-9]+ COMMON|ORDINARY SHARES?|ORDINARY SHARE|"
    r"ORD SHARES?|CLASS [A-Z0-9]+ ORDINARY|SUBORDINATE VOTING SHARES?|LIMITED VOTING SHARES?|"
    r"REGISTERED SHARES?|CAPITAL STOCK|CLASS [A-Z0-9]+ SHARES?|NEW YORK REGISTRY SHARES?)\b", re.I
)
DEPOSITARY_EQUITY = re.compile(r"\b(AMERICAN DEPOSITARY SHARES?|AMERICAN DEPOSITORY SHARES?|ADSs?|ADRs?)\b", re.I)
SPECIAL_REVIEW = re.compile(r"\b(LIMITED PARTNERSHIP|PARTNERSHIP UNITS?|LIMITED PARTNER INTERESTS?|COMMON UNITS?|TRACKING STOCK|WHEN[- ]ISSUED)\b", re.I)

# Explicit review-queue decisions. These are security-type decisions, not CIK assertions.
EXPLICIT_INCLUDE = {
    "CODI": "Listed holding-company common shares of beneficial interest",
    "DHC": "REIT common shares of beneficial interest",
    "ILPT": "REIT common shares of beneficial interest",
    "OPI": "REIT common shares of beneficial interest",
    "STHO": "Listed common-equity shares of beneficial interest",
    "SVC": "REIT common shares of beneficial interest",
    "AMH": "REIT common shares of beneficial interest",
    "CLDT": "REIT common shares of beneficial interest",
    "CDP": "REIT common shares of beneficial interest",
    "NLOP": "REIT common shares of beneficial interest",
    "PEB": "REIT common shares of beneficial interest",
    "PMT": "Mortgage REIT common shares of beneficial interest",
    "RLJ": "REIT common shares of beneficial interest",
    "UE": "REIT common shares of beneficial interest",
    "VMRK": "REIT common shares of beneficial interest",
    "GAIN": "BDC listed common equity",
    "GOOD": "REIT listed common equity",
    "ORGO": "Class A listed common equity; SEC issuer mapping present",
    "AAP": "Operating-company listed equity; SEC issuer mapping present",
    "ACEL": "Operating-company listed equity; SEC issuer mapping present",
    "AME": "Operating-company listed equity; SEC issuer mapping present",
    "AMN": "Operating-company listed equity; SEC issuer mapping present",
    "AZZ": "Operating-company listed equity; SEC issuer mapping present",
    "BBWI": "Operating-company listed equity; SEC issuer mapping present",
    "BRSL": "Listed ordinary equity; SEC issuer mapping present",
    "BVN": "Foreign issuer listed equity; SEC issuer mapping present",
    "CCK": "Operating-company listed equity; SEC issuer mapping present",
    "CHE": "Operating-company listed equity; SEC issuer mapping present",
    "CPF": "Operating-company listed equity; SEC issuer mapping present",
    "DHT": "Foreign issuer listed equity; SEC issuer mapping present",
    "EQNR": "Foreign issuer listed equity; SEC issuer mapping present",
    "FNV": "Foreign issuer listed equity; SEC issuer mapping present",
    "GEO": "REIT listed common equity",
    "GPK": "Operating-company listed equity; SEC issuer mapping present",
    "HMY": "Foreign issuer listed equity; SEC issuer mapping present",
    "HTH": "Operating-company listed equity; SEC issuer mapping present",
    "KB": "Foreign issuer listed equity; SEC issuer mapping present",
    "KMPR": "Operating-company listed equity; SEC issuer mapping present",
    "KMX": "Operating-company listed equity; SEC issuer mapping present",
    "KNX": "Operating-company listed equity; SEC issuer mapping present",
    "KODK": "Operating-company listed equity; SEC issuer mapping present",
    "LCII": "Operating-company listed equity; SEC issuer mapping present",
    "LEN.B": "Class B listed common equity",
    "MFA": "Mortgage REIT listed common equity",
    "MO": "Operating-company listed equity; SEC issuer mapping present",
    "MT": "Foreign issuer NY registry shares",
    "MTRN": "Operating-company listed equity; SEC issuer mapping present",
    "NBR": "Foreign issuer listed equity; SEC issuer mapping present",
    "NEM": "Operating-company listed equity; SEC issuer mapping present",
    "ORN": "Operating-company listed common equity",
    "OVV": "Foreign issuer listed equity; SEC issuer mapping present",
    "PAC": "Foreign issuer listed equity represented by listed depositary interests",
    "PAM": "Foreign issuer listed equity; SEC issuer mapping present",
    "PHG": "Foreign issuer NY registry shares",
    "REX": "Operating-company listed equity; SEC issuer mapping present",
    "RHP": "REIT listed common equity",
    "SAR": "BDC listed common equity",
    "SFL": "Foreign issuer listed equity; SEC issuer mapping present",
    "SRL": "Foreign issuer listed equity; SEC issuer mapping present",
    "STWD": "Mortgage REIT listed common equity",
    "T": "Operating-company listed equity; SEC issuer mapping present",
    "TEO": "Foreign issuer listed equity; SEC issuer mapping present",
    "THG": "Operating-company listed equity; SEC issuer mapping present",
    "TLK": "Foreign issuer listed equity; SEC issuer mapping present",
    "TNK": "Foreign issuer listed equity; SEC issuer mapping present",
    "TNL": "Operating-company listed equity; SEC issuer mapping present",
    "TSM": "Foreign issuer listed equity; SEC issuer mapping present",
    "TT": "Operating-company listed equity; SEC issuer mapping present",
    "V": "Operating-company listed equity; SEC issuer mapping present",
    "VET": "Foreign issuer listed equity; SEC issuer mapping present",
    "WPC": "REIT listed common equity",
    "YUM": "Operating-company listed equity; SEC issuer mapping present",
    "CHT": "Foreign issuer listed equity; SEC issuer mapping present",
    "CIG.C": "Listed depositary receipt representing foreign issuer equity",
    "IRS": "Global depositary shares representing ten ordinary common shares",
    "ARR": "Mortgage REIT listed common equity",
}
EXPLICIT_EXCLUDE = {
    "BCAT","BCX","BDJ","BGR","BGT","BGY","BIT","BKT","BLW","BME","BMEZ","BMN","BOE",
    "BST","BSTZ","BTT","BTX","BTZ","BUI","EARN","ECAT","ECC","EFT","EIC","EOT","ETX",
    "FINS","GDV","GGZ","GNT","GRX","HQH","HQL","PIM","PMM","PMO","PPT","SOR","VLT",
    "CCZ","GJH","GJO","GJP","GJR","GJS","GJT","JBK","KTN","PYT","XFLT","ASA",
    "EQH$A","MET$E","MS$F","NLY$F","SCE$L","SCE$M","SCE$N","STT$G","TFC$I","CDZIP","MNSBP","WAFDP","TVE","HESM","NRP",
}
EXPLICIT_REVIEW = {
    "XFLT": "Closed-end alternative-income fund; excluded from common-equity universe",
    "CEG": "When-issued common stock; listing lifecycle requires confirmation",
    "SNDK": "When-issued common stock; listing lifecycle requires confirmation",
}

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
        out[(norm_symbol(ticker), ex)] = {"cik": str(cik).zfill(10), "sec_name": str(name or "").strip()}
    return out


def sec_all_ticker_rows(raw):
    """Build a ticker index from SEC's broader company_tickers.json directory."""
    if not isinstance(raw, dict):
        raise RuntimeError("Unexpected SEC company_tickers.json structure")
    out = {}
    for row in raw.values():
        if not isinstance(row, dict):
            continue
        ticker = norm_symbol(row.get("ticker"))
        cik = str(row.get("cik_str") or "").zfill(10)
        name = str(row.get("title") or "").strip()
        if ticker and cik and name:
            out.setdefault(ticker, []).append({"cik": cik, "sec_name": name})
    return out


def name_tokens(value):
    text = re.sub(r"[^A-Z0-9 ]", " ", str(value or "").upper())
    ignored = {"THE", "INC", "INCORPORATED", "CORP", "CORPORATION", "LTD", "LIMITED",
               "NA", "NATIONAL", "ASSOCIATION", "COMPANY", "CO"}
    return {token for token in text.split() if token and token not in ignored}


def fallback_sec_match(symbol, listing_name, all_tickers):
    """Use a unique exact-ticker SEC directory match only when issuer names agree."""
    candidates = all_tickers.get(norm_symbol(symbol), [])
    listing_tokens = name_tokens(listing_name)
    matched = []
    for candidate in candidates:
        sec_tokens = name_tokens(candidate["sec_name"])
        overlap = len(listing_tokens & sec_tokens) / max(1, len(listing_tokens))
        if overlap >= 0.5:
            matched.append(candidate)
    unique = {item["cik"]: item for item in matched}
    if len(unique) == 1:
        item = next(iter(unique.values())).copy()
        item["mapping_source"] = SEC_ALL_TICKERS
        return item
    return {}

# Primary securities-disclosure channel overrides for federally regulated banks.
# CIK presence is an identifier, not proof that periodic reports are filed in EDGAR.
CURATED_ISSUER_CHANNELS = {
    "FRBA": {"cik":"0000710507","sec_name":"FIRST BANK","channel":"FDIC"},
    "HIFS": {"cik":"0002044671","sec_name":"HINGHAM INSTITUTION FOR SAVINGS","channel":"FDIC"},
    "NBN": {"cik":"0000811831","sec_name":"NORTHEAST BANK","channel":"FDIC"},
    "RCBC": {"cik":"","sec_name":"RIVER CITY BANK","channel":"FDIC"},
    "SSBI": {"cik":"0000354204","sec_name":"SUMMIT STATE BANK","channel":"FDIC"},
    "TOWN": {"cik":"0001092058","sec_name":"TOWNEBANK","channel":"SEC_EDGAR"},
    "ASBH": {"cik":"","sec_name":"AMERICAN SAVINGS BANK, N.A.","channel":"OCC"},
}

def classify_security(symbol, name, etf_flag="N", sec_match=None):
    label = str(name or "").strip()
    sym = str(symbol or "").upper()
    sec_match = sec_match or {}
    if str(etf_flag or "").upper() == "Y" or EXCLUDE_TERMS.search(label) or sym in EXPLICIT_EXCLUDE:
        return "INELIGIBLE", "EXCLUDED_NON_COMMON", "ETF, fund, preferred, debt, structured product or other excluded instrument"
    if sym in EXPLICIT_REVIEW:
        return "REVIEW", "REVIEW_REQUIRED", EXPLICIT_REVIEW[sym]
    if re.search(r"\b(UNITS?|CORPORATE UNITS?)\b", label, re.I):
        if re.search(r"\b(LIMITED PARTNER|PARTNERSHIP)\b", label, re.I):
            return "INELIGIBLE", "EXCLUDED_NON_COMMON", "Limited-partnership unit; outside ordinary common-equity universe"
        return "INELIGIBLE", "EXCLUDED_NON_COMMON", "Unit security (including SPAC or corporate units), not common or ordinary shares"
    if re.search(r"\bDEPOSITARY SHARES?\b", label, re.I) and not DEPOSITARY_EQUITY.search(label):
        return "REVIEW", "REVIEW_REQUIRED", "Depositary shares do not identify the underlying common-equity class; verify underlying security"
    if sym in EXPLICIT_INCLUDE:
        return "ELIGIBLE", ("DEPOSITARY_EQUITY" if sym in {"CIG.C","PAC"} else "COMMON_EQUITY"), EXPLICIT_INCLUDE[sym]
    if SPECIAL_REVIEW.search(label):
        return "REVIEW", "REVIEW_REQUIRED", "Partnership or when-issued structure requires instrument-level confirmation"
    if DEPOSITARY_EQUITY.search(label):
        return "ELIGIBLE", "DEPOSITARY_EQUITY", "Listed depositary security represents underlying issuer equity"
    if COMMON_TERMS.search(label):
        return "ELIGIBLE", "COMMON_EQUITY", "Exchange description explicitly identifies common or ordinary equity"
    # Most exchange directory rows omit the words 'common stock'. A mapped SEC registrant
    # with a plain issuer name is treated as common equity unless the name indicates a fund.
    if sec_match and not re.search(r"\b(TRUST|FUND|INCOME|MUNICIPAL|TERM TRUST|CAPITAL ALLOCATION)\b", label, re.I):
        return "ELIGIBLE", "LISTED_EQUITY_UNSPECIFIED", "Plain issuer description with matching SEC-listed issuer record; exact common-share versus depositary form not stated in directory"
    return "REVIEW", "REVIEW_REQUIRED", "Security type not established by exchange description or issuer mapping"

def main():
    retrieved = datetime.now(timezone.utc).isoformat(timespec="seconds")
    nasdaq = parse_pipe(get_text(NASDAQ_LISTED))
    other = parse_pipe(get_text(OTHER_LISTED))
    sec = sec_rows(get_json(SEC_TICKERS))
    sec_all = sec_all_ticker_rows(get_json(SEC_ALL_TICKERS))
    listings = []
    for row in nasdaq:
        symbol = (row.get("Symbol") or "").strip()
        if symbol and row.get("Test Issue", "N").upper() != "Y":
            listings.append({"symbol":symbol,"name":(row.get("Security Name") or "").strip(),"exchange":"NASDAQ",
                "market_tier":(row.get("Market Category") or "").strip(),"etf":(row.get("ETF") or "N").strip().upper(),
                "source":"Nasdaq Trader nasdaqlisted.txt"})
    for row in other:
        if (row.get("Exchange") or "").strip().upper() == "N" and (row.get("Test Issue") or "N").strip().upper() != "Y":
            symbol=(row.get("ACT Symbol") or "").strip()
            if symbol:
                listings.append({"symbol":symbol,"name":(row.get("Security Name") or "").strip(),"exchange":"NYSE",
                    "market_tier":"","etf":(row.get("ETF") or "N").strip().upper(),
                    "source":"Nasdaq Trader otherlisted.txt (NYSE exchange code N)"})
    dedup={}
    for item in listings: dedup[(item["exchange"],norm_symbol(item["symbol"]))]=item

    eligible, review, excluded = [], [], []
    for item in sorted(dedup.values(),key=lambda x:(x["exchange"],x["symbol"])):
        sec_match=sec.get((norm_symbol(item["symbol"]),item["exchange"]),{})
        if not sec_match:
            sec_match=fallback_sec_match(item["symbol"],item["name"],sec_all)
        channel_info=CURATED_ISSUER_CHANNELS.get(item["symbol"].upper(),{})
        if channel_info:
            sec_match={**sec_match,**{k:v for k,v in channel_info.items() if k in {"cik","sec_name"}}}
        eligibility, instrument, reason=classify_security(item["symbol"],item["name"],item["etf"],sec_match)
        coverage="SEC_CIK_AVAILABLE" if sec_match.get("cik") else "NO_SEC_CIK_MAPPING"
        reporting_channel=channel_info.get("channel","SEC_EDGAR")
        record={"symbol":item["symbol"],"company_name":item["name"],"exchange":item["exchange"],
            "market_tier":item["market_tier"],"cik":sec_match.get("cik",""),
            "sec_company_name":sec_match.get("sec_name",""),"equity_eligibility":eligibility,
            "instrument_class":instrument,"sec_coverage_status":coverage,
            "universe_status":("ELIGIBLE_SEC_COVERED" if eligibility=="ELIGIBLE" and coverage=="SEC_CIK_AVAILABLE"
                else "ELIGIBLE_NON_SEC_MAPPED" if eligibility=="ELIGIBLE" else "REVIEW_REQUIRED" if eligibility=="REVIEW" else "EXCLUDED"),
            "classification_reason":reason,"classification_method":("CURATED_OVERRIDE" if item["symbol"].upper() in EXPLICIT_INCLUDE or item["symbol"].upper() in EXPLICIT_EXCLUDE or item["symbol"].upper() in EXPLICIT_REVIEW else "RULE_BASED"),"listing_source":item["source"],"sec_mapping_source":("CURATED_REGULATORY_OVERRIDE" if channel_info else sec_match.get("mapping_source",SEC_TICKERS) if sec_match else ""),
            "primary_filing_channel":reporting_channel,
            "retrieved_at_utc":retrieved}
        if eligibility=="ELIGIBLE": eligible.append(record)
        elif eligibility=="REVIEW": review.append(record)
        else: excluded.append(record)

    fields=["symbol","company_name","exchange","market_tier","cik","sec_company_name","equity_eligibility",
        "instrument_class","sec_coverage_status","universe_status","classification_reason","classification_method","listing_source",
        "sec_mapping_source","primary_filing_channel","retrieved_at_utc"]
    def write_csv(path,rows):
        with path.open("w",newline="",encoding="utf-8") as f:
            w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
    write_csv(DATA/"us-issuer-universe.csv",eligible)
    write_csv(DATA/"us-issuer-universe-review.csv",review)
    write_csv(DATA/"us-issuer-universe-excluded.csv",excluded)
    summary={"retrieved_at_utc":retrieved,"source_directories":{"nasdaq_listed_rows":len(nasdaq),"other_listed_rows":len(other)},
        "listing_scope":"Nasdaq-listed directory plus NYSE rows from Nasdaq Other Listed directory (Exchange=N)",
        "deduplicated_nyse_nasdaq_listings":len(dedup),"eligible_listed_equity":len(eligible),
        "eligible_with_sec_cik":sum(x["sec_coverage_status"]=="SEC_CIK_AVAILABLE" for x in eligible),
        "eligible_without_sec_cik":sum(x["sec_coverage_status"]=="NO_SEC_CIK_MAPPING" for x in eligible),
        "eligible_common_equity":sum(x["instrument_class"]=="COMMON_EQUITY" for x in eligible),
        "eligible_depositary_equity":sum(x["instrument_class"]=="DEPOSITARY_EQUITY" for x in eligible),
        "manual_review_rows":len(review),"excluded_non_common_rows":len(excluded),
        "eligibility_by_exchange":dict(Counter(x["exchange"] for x in eligible)),
        "sec_coverage_by_status":dict(Counter(x["sec_coverage_status"] for x in eligible)),
        "sec_mapping_source_counts":dict(Counter(x["sec_mapping_source"] for x in eligible)),
        "primary_filing_channel_counts":dict(Counter(x["primary_filing_channel"] for x in eligible)),
        "review_reasons":dict(Counter(x["classification_reason"] for x in review)),
        "coverage_warning":"Exchange-directory universe is not a certified security master. SEC coverage is reported separately; non-SEC-mapped listed equities remain eligible but cannot be monitored through EDGAR until an issuer filing identity is verified."}
    (DATA/"us-issuer-universe-summary.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(summary,indent=2))
    if not eligible: raise SystemExit("No eligible listed equity records generated; refusing to treat the universe build as successful.")

if __name__=="__main__": main()
