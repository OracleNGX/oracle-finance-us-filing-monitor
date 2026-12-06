#!/usr/bin/env python3
"""Evidence-led SEC XBRL snapshot for issuers present in Oracle Finance's global feed.
Uses SEC companyfacts; reports only tagged facts returned by the SEC.
"""
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import json, os, re, time, urllib.parse, urllib.request, urllib.error
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parent
FEED = BASE / "docs/oracle-global-filings.xml"
OUT = BASE / "docs/weekly/sec-fundamentals-snapshot.md"
LAGOS = ZoneInfo("Africa/Lagos")
UA = os.environ.get("SEC_USER_AGENT", "Oracle Finance research contact officialoraclefinance@gmail.com")
TAGS = {
    "Revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"],
    "Net income": ["NetIncomeLoss", "ProfitLoss"],
    "Operating cash flow": ["NetCashProvidedByUsedInOperatingActivities"],
    "Total assets": ["Assets"],
    "Long-term debt": ["LongTermDebtCurrent", "LongTermDebtNoncurrent"],
}
def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.loads(response.read().decode("utf-8"))
def main():
    if not FEED.exists():
        raise SystemExit("Global feed missing; run global-feed workflow first.")
    root = ET.parse(FEED).getroot()
    cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    issuers = {}
    for node in root.findall("./channel/item"):
        link = (node.findtext("link") or "").strip()
        match = re.search(r"/Archives/edgar/data/(\d+)", link, re.I)
        if match:
            cik = str(int(match.group(1))).zfill(10)
            issuers[cik] = (node.findtext("title") or "SEC filing").strip()
    lines = [
        "# ORACLE FINANCE | U.S. FUNDAMENTAL DATA SNAPSHOT",
        f"Generated: {datetime.now(LAGOS).strftime('%d %b %Y, %H:%M WAT')}",
        "",
        "Source: SEC Company Facts XBRL API. This is a structured-data snapshot, not a full filing analysis. Values are reported as filed; tag availability and accounting contexts vary by issuer.",
        ""
    ]
    if not issuers:
        lines += ["No SEC issuer CIKs were identified in the current global feed.", "", "No financial metrics inferred."]
    else:
        for cik, filing_title in list(issuers.items())[:12]:
            try:
                data = get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
                entity = data.get("entityName", f"CIK {cik}")
                facts = data.get("facts", {}).get("us-gaap", {})
                lines += [f"## {entity}", f"Recent feed reference: {filing_title}", f"CIK: {cik}", ""]
                found = 0
                for label, candidates in TAGS.items():
                    selected = None
                    for tag in candidates:
                        if tag in facts:
                            units = facts[tag].get("units", {})
                            if units:
                                selected = (tag, next(iter(units.items())))
                                break
                    if not selected:
                        lines.append(f"- {label}: not available under the checked standard tags.")
                        continue
                    tag, (unit, records) = selected
                    eligible = [r for r in records if r.get("form") in ("10-K", "10-Q") and r.get("filed") and r.get("val") is not None]
                    eligible.sort(key=lambda r: (r.get("filed", ""), r.get("end", "")), reverse=True)
                    if not eligible:
                        lines.append(f"- {label}: no eligible 10-K/10-Q fact returned for tag {tag}.")
                        continue
                    rec = eligible[0]
                    value = rec["val"]
                    lines.append(f"- {label}: {value:,} {unit}; period end {rec.get('end','not stated')}; filed {rec.get('filed','not stated')}; form {rec.get('form','not stated')}; XBRL tag {tag}.")
                    found += 1
                if not found:
                    lines.append("No selected standard-tag financial metrics were available.")
                lines += ["", f"SEC companyfacts source: https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json", ""]
                time.sleep(0.2)
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, ValueError) as exc:
                lines += [f"## CIK {cik}", f"SEC data retrieval unavailable: {type(exc).__name__}. No metrics reported.", ""]
    lines += [
        "---",
        "Methodology and limitations:",
        "- Only SEC companyfacts standard us-gaap tags are checked; issuer-specific extensions may be omitted.",
        "- The latest returned 10-K/10-Q fact is shown; this is not necessarily the latest full-period comparative or a like-for-like growth calculation.",
        "- Debt tags are not summed because current/non-current classification and overlap require issuer-specific validation.",
        "- Currency and scale follow the SEC unit label; no currency conversion is performed.",
        "- Missing tags are reported as unavailable, never as zero.",
        "- Read the original filing and its notes before drawing conclusions.",
        "",
        "ORACLE FINANCE | Beyond the headlines. Into the intelligence. | Knowledge, Invest Smarter."
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    token = "".join(os.environ.get("TELEGRAM_BOT_TOKEN", "").split())
    chat = "".join(os.environ.get("TELEGRAM_CHAT_ID", "").split())
    if not token or not chat:
        raise SystemExit("Telegram secrets are missing.")
    text = "\n".join(lines)
    chunks = [text[i:i+3800] for i in range(0, len(text), 3800)]
    for chunk in chunks:
        payload = urllib.parse.urlencode({"chat_id": chat, "text": chunk, "disable_web_page_preview": "true"}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=payload)
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.loads(response.read().decode())
        if not result.get("ok"):
            raise RuntimeError("Telegram rejected SEC fundamental snapshot.")
    print(f"SEC fundamentals snapshot delivered for {min(len(issuers),12)} issuer(s).")
if __name__ == "__main__":
    main()
