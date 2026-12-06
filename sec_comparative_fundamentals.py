#!/usr/bin/env python3
"""Like-for-like SEC fundamentals comparison for Oracle Finance.
Compares the latest reported quarterly or annual duration with the corresponding
period approximately one year earlier. It deliberately omits non-comparable facts.
"""
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import json, os, re, time, urllib.parse, urllib.request, urllib.error
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parent
FEED = BASE / "docs/oracle-global-filings.xml"
OUT = BASE / "docs/weekly/sec-comparative-fundamentals.md"
LAGOS = ZoneInfo("Africa/Lagos")
UA = os.environ.get("SEC_USER_AGENT", "Oracle Finance research contact officialoraclefinance@gmail.com")
LIMIT = 12
DURATION_TAGS = {
    "Revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"],
    "Net income": ["NetIncomeLoss", "ProfitLoss"],
    "Operating cash flow": ["NetCashProvidedByUsedInOperatingActivities"],
}
INSTANT_TAGS = {"Total assets": ["Assets"]}

def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.loads(response.read().decode("utf-8"))

def parse_day(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None

def unit_records(fact):
    units = fact.get("units", {})
    if "USD" in units:
        return "USD", units["USD"]
    if not units:
        return None, []
    unit = sorted(units)[0]
    return unit, units[unit]

def latest_record(records):
    return max(records, key=lambda r: (r.get("filed", ""), r.get("accn", "")))

def duration_pair(records, form):
    eligible = []
    for r in records:
        if r.get("form") != form or r.get("val") is None or not r.get("filed"):
            continue
        start, end = parse_day(r.get("start")), parse_day(r.get("end"))
        if not start or not end:
            continue
        days = (end - start).days + 1
        if (form == "10-Q" and 70 <= days <= 110) or (form == "10-K" and 330 <= days <= 400):
            eligible.append((r, start, end, days))
    if not eligible:
        return None
    current_end = max(row[2] for row in eligible)
    current_candidates = [row for row in eligible if row[2] == current_end]
    current = max(current_candidates, key=lambda row: (row[0].get("filed", ""), row[0].get("accn", "")))
    prior_candidates = [
        row for row in eligible
        if 350 <= (current[2] - row[2]).days <= 380 and abs(row[3] - current[3]) <= 5
    ]
    if not prior_candidates:
        return current[0], None
    prior = max(prior_candidates, key=lambda row: (row[2], row[0].get("filed", "")))
    return current[0], prior[0]

def instant_pair(records, form):
    eligible = []
    for r in records:
        if r.get("form") not in ("10-Q", "10-K") or r.get("val") is None or not r.get("filed"):
            continue
        end = parse_day(r.get("end"))
        if end and not r.get("start"):
            eligible.append((r, end))
    if not eligible:
        return None, None
    current_end = max(row[1] for row in eligible)
    current = max((row for row in eligible if row[1] == current_end),
                  key=lambda row: (row[0].get("filed", ""), row[0].get("accn", "")))
    prior_rows = [row for row in eligible if 350 <= (current[1] - row[1]).days <= 380]
    prior = max(prior_rows, key=lambda row: row[1]) if prior_rows else None
    return current[0], prior[0] if prior else None

def choose_fact(facts, candidates, kind, form):
    for tag in candidates:
        fact = facts.get(tag)
        if not fact:
            continue
        unit, records = unit_records(fact)
        if not records:
            continue
        if kind == "duration":
            pair = duration_pair(records, form)
        else:
            pair = instant_pair(records, form)
        if pair and pair[0]:
            return tag, unit, pair
    return None

def pct_change(current, prior):
    if prior is None or prior == 0:
        return None
    return (current - prior) / abs(prior) * 100

def fmt_value(value, unit):
    return f"{value:,.0f} {unit}"

def describe_metric(label, chosen, kind):
    if not chosen:
        return f"- **{label}:** comparable SEC facts unavailable for the selected reporting period."
    tag, unit, (current, prior) = chosen
    end = current.get("end", "not stated")
    filed = current.get("filed", "not stated")
    form = current.get("form", "not stated")
    line = f"- **{label}:** {fmt_value(current['val'], unit)}; period end {end}; filed {filed}; form {form}; tag `{tag}`."
    if prior:
        change = pct_change(current["val"], prior["val"])
        if change is not None:
            sign = "+" if change >= 0 else ""
            line += f" Comparable prior-year value: {fmt_value(prior['val'], unit)} (period end {prior.get('end','not stated')}); calculated change **{sign}{change:.1f}%**."
        else:
            line += " Prior-year value exists, but a percentage change is not meaningful because the prior value is zero."
    else:
        line += " No sufficiently aligned prior-year fact was found; no growth rate calculated."
    return line

def main():
    if not FEED.exists():
        raise SystemExit("Global feed missing; run global-feed workflow first.")
    root = ET.parse(FEED).getroot()
    issuers = {}
    for node in root.findall("./channel/item"):
        link = (node.findtext("link") or "").strip()
        match = re.search(r"/Archives/edgar/data/(\d+)", link, re.I)
        if match:
            cik = str(int(match.group(1))).zfill(10)
            issuers[cik] = (node.findtext("title") or "SEC filing").strip()
    now = datetime.now(LAGOS)
    lines = [
        "# ORACLE FINANCE | COMPARATIVE U.S. FUNDAMENTALS",
        f"Generated: {now.strftime('%d %b %Y, %H:%M WAT')}",
        "",
        "## Research scope",
        "SEC Company Facts standard US-GAAP tags for issuers identified in the current Oracle Finance global filing feed. The engine selects the latest comparable quarterly (10-Q) or annual (10-K) period available for each metric and searches for a matching period approximately one year earlier.",
        "",
        "**Interpretation rule:** calculated changes are arithmetic comparisons of reported XBRL values, not forecasts, valuation conclusions or investment recommendations. Metrics are not compared across companies in this report.",
        ""
    ]
    if not issuers:
        lines += ["No SEC issuer CIKs were identified in the global feed.", ""]
    for cik, filing_title in list(issuers.items())[:LIMIT]:
        try:
            data = get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
            entity = data.get("entityName", f"CIK {cik}")
            facts = data.get("facts", {}).get("us-gaap", {})
            lines += [f"## {entity}", f"CIK: {cik}", f"Recent filing reference: {filing_title}", ""]
            selected_form = None
            # Select the most recent reporting form for which at least one duration metric is available.
            for form in ("10-Q", "10-K"):
                if any(choose_fact(facts, tags, "duration", form) for tags in DURATION_TAGS.values()):
                    selected_form = form
                    break
            if not selected_form:
                lines += ["No suitable quarterly or annual duration facts were found under the checked standard tags.", ""]
                continue
            lines.append(f"**Comparison basis:** {selected_form} reporting periods.")
            for label, tags in DURATION_TAGS.items():
                lines.append(describe_metric(label, choose_fact(facts, tags, "duration", selected_form), "duration"))
            # Assets are a point-in-time measure; compare only with a prior-year balance date.
            lines.append(describe_metric("Total assets", choose_fact(facts, INSTANT_TAGS["Total assets"], "instant", selected_form), "instant"))
            lines += ["", f"SEC Company Facts source: https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json", ""]
            time.sleep(0.15)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, ValueError) as exc:
            lines += [f"## CIK {cik}", f"SEC retrieval unavailable ({type(exc).__name__}); no figures reported.", ""]
    lines += [
        "---",
        "## Methodology and limitations",
        "- Revenue, net income and operating cash flow use duration facts; quarterly comparisons require approximately 70–110-day periods, while annual comparisons require approximately 330–400-day periods.",
        "- Prior-year matching requires period ends approximately 350–380 days apart and duration within five days. If no match exists, the report does not calculate growth.",
        "- Total assets are point-in-time balances and are compared only with a prior-year balance date in the same approximate anniversary window.",
        "- The engine uses standard US-GAAP tags only; issuer-specific extensions, restatements, unusual fiscal calendars and accounting-policy differences may be missed or require manual review.",
        "- Units are kept as reported. No currency conversion, company-to-company ranking, debt aggregation or valuation calculation is performed.",
        "- A positive or negative percentage is a reported-data comparison, not by itself evidence of improving or deteriorating business quality. Review the original filing, notes and management discussion.",
        "",
        "**ORACLE FINANCE**",
        "*Beyond the headlines. Into the intelligence.*",
        "**Knowledge, Invest Smarter.**"
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    token = "".join(os.environ.get("TELEGRAM_BOT_TOKEN", "").split())
    chat = "".join(os.environ.get("TELEGRAM_CHAT_ID", "").split())
    if not token or not chat:
        raise SystemExit("Telegram secrets are missing.")
    message = "\n".join(lines)
    chunks, current = [], ""
    for line in message.splitlines():
        if len(current) + len(line) + 1 > 3800:
            if current:
                chunks.append(current)
            current = ""
        current += line + "\n"
    if current:
        chunks.append(current)
    for chunk in chunks:
        payload = urllib.parse.urlencode({"chat_id": chat, "text": chunk, "disable_web_page_preview": "true"}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=payload)
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.loads(response.read().decode())
        if not result.get("ok"):
            raise RuntimeError("Telegram rejected comparative fundamentals report.")
    print(f"Delivered comparative fundamentals report for {min(len(issuers), LIMIT)} SEC issuer(s).")

if __name__ == "__main__":
    main()
