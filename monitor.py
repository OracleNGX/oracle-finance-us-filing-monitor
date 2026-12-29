
import os
import csv
import re
import json
import time
import hashlib
import html
from pathlib import Path
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime, parsedate_to_datetime

import requests
import feedparser


# ------------------------------------------------------------
# Oracle Finance — US Stock-Market Filing Monitor
# Sources: audited NYSE/Nasdaq universe + SEC Atom feed + SEC daily master indexes
# Output: docs/oracle-us-filings.xml
# State:  data/seen.json
# ------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DOCS_DIR = BASE_DIR / "docs"

STATE_FILE = DATA_DIR / "seen.json"
OUTPUT_FILE = DOCS_DIR / "oracle-us-filings.xml"

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers_exchange.json"

USER_AGENT = os.environ.get("SEC_USER_AGENT", "").strip()
RSS_URL = os.environ.get("SEC_LATEST_FILINGS_RSS", "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&CIK=&type=&company=&dateb=&owner=include&start=0&count=100&output=atom").strip()

DEFAULT_FORMS = (
    "8-K,10-Q,10-K,4,3,5,SC 13D,SC 13G,13D,13G,"
    "S-1,S-3,DEF 14A,6-K,20-F,40-F"
)

WATCH_FORMS = {
    item.strip().upper()
    for item in os.environ.get("WATCH_FORMS", DEFAULT_FORMS).split(",")
    if item.strip()
}

# Official SEC EDGAR closures; add dates only when confirmed by SEC notice.
SEC_CLOSURES = {
    "2026-12-24": "SEC EDGAR closed by official year-end announcement",
    "2026-12-25": "Christmas Day — SEC EDGAR closed",
}

DATA_DIR.mkdir(parents=True, exist_ok=True)
DOCS_DIR.mkdir(parents=True, exist_ok=True)

if not USER_AGENT:
    raise RuntimeError(
        "Missing SEC_USER_AGENT. Add it under GitHub Actions repository secrets."
    )

session = requests.Session()
session.headers.update({
    "User-Agent": USER_AGENT,
    "Accept-Encoding": "gzip, deflate",
    "Accept": "application/atom+xml, application/rss+xml, application/xml, text/xml, */*",
})


def normalize_cik(value):
    """Convert a CIK to the SEC's ten-digit format."""
    digits = re.sub(r"\D", "", str(value or ""))
    return digits.zfill(10) if digits else ""


def load_issuer_map():
    """Load only eligible, SEC-mapped issuers from the audited NYSE/Nasdaq universe."""
    universe_file = DATA_DIR / "us-issuer-universe.csv"
    if not universe_file.exists():
        raise RuntimeError("Missing audited U.S. issuer universe CSV.")
    issuers = {}
    with universe_file.open("r", newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row.get("equity_eligibility") != "ELIGIBLE":
                continue
            if row.get("sec_coverage_status") != "SEC_CIK_AVAILABLE":
                continue
            if row.get("primary_filing_channel", "SEC_EDGAR") != "SEC_EDGAR":
                continue
            cik = normalize_cik(row.get("cik"))
            ticker = str(row.get("symbol") or "").strip().upper()
            if not cik or not ticker:
                continue
            issuer = issuers.setdefault(cik, {
                "ticker": "",
                "tickers": [],
                "name": str(row.get("sec_company_name") or row.get("company_name") or "").strip(),
                "exchange": "",
                "exchanges": [],
            })
            if ticker not in issuer["tickers"]:
                issuer["tickers"].append(ticker)
            exchange = str(row.get("exchange") or "").strip().upper()
            if exchange and exchange not in issuer["exchanges"]:
                issuer["exchanges"].append(exchange)
    for issuer in issuers.values():
        issuer["ticker"] = ", ".join(issuer["tickers"])
        issuer["exchange"] = ", ".join(issuer["exchanges"])
    if not issuers:
        raise RuntimeError("The audited universe contains no SEC-mapped eligible issuers.")
    return issuers

def fetch_sec_feed():
    """Fetch the SEC RSS/Atom feed using the declared SEC User-Agent."""
    if not RSS_URL:
        print("SEC RSS supplement not configured; relying on SEC daily master indexes.")
        return []
    response = session.get(RSS_URL, timeout=30)
    response.raise_for_status()
    parsed = feedparser.parse(response.content)
    if parsed.bozo and not parsed.entries:
        raise RuntimeError(f"SEC RSS feed could not be parsed: {parsed.bozo_exception}")
    return parsed.entries


def fetch_sec_master_indexes(issuers, lookback_days=7):
    """Collect watched filings from SEC daily master indexes for recent dates."""
    today = datetime.now(timezone.utc).date()
    results = []
    coverage = []
    visited = set()
    for offset in range(lookback_days + 1):
        day = today - timedelta(days=offset)
        if day.weekday() >= 5:
            coverage.append({"date": day.isoformat(), "status": "NON_BUSINESS_DAY", "http_status": None, "matched_filings": 0})
            continue
        closure_reason = SEC_CLOSURES.get(day.isoformat())
        if closure_reason:
            coverage.append({"date": day.isoformat(), "status": "SEC_CLOSED", "http_status": None, "matched_filings": 0, "reason": closure_reason})
            print(f"SEC EDGAR officially closed: {day.isoformat()} ({closure_reason}); index request skipped.")
            continue
        quarter = ((day.month - 1) // 3) + 1
        index_url = (
            f"https://www.sec.gov/Archives/edgar/daily-index/{day.year}/"
            f"QTR{quarter}/master.{day:%Y%m%d}.idx"
        )
        try:
            response = session.get(index_url, timeout=45)
            if response.status_code in (403, 404):
                status = ("PENDING_PUBLICATION" if day == today else "ACCESS_DENIED") if response.status_code == 403 else "NOT_PUBLISHED"
                coverage.append({"date": day.isoformat(), "status": status, "http_status": response.status_code, "matched_filings": 0})
                print(
                    f"Daily master index unavailable ({response.status_code}): "
                    f"{day.isoformat()} [{status}]; continuing to the next date."
                )
                continue
            response.raise_for_status()
        except requests.RequestException as exc:
            raise RuntimeError(
                f"SEC daily master index request failed for {day.isoformat()}: {exc}"
            ) from exc

        matched_before = len(results)
        for line in response.text.splitlines():
            parts = line.strip().split("|")
            if len(parts) != 5 or not parts[0].strip().isdigit():
                continue
            cik, company, form, filed, filename = [part.strip() for part in parts]
            cik = normalize_cik(cik)
            form = form.upper()
            base_form = re.sub(r"/A$", "", form)
            if cik not in issuers or (form not in WATCH_FORMS and base_form not in WATCH_FORMS):
                continue
            link = "https://www.sec.gov/Archives/" + filename.lstrip("/")
            if link in visited:
                continue
            visited.add(link)
            try:
                filed_dt = datetime.strptime(filed, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                published = format_datetime(filed_dt)
            except ValueError:
                published = format_datetime(datetime.now(timezone.utc))
            results.append({
                "id": link,
                "link": link,
                "title": f"{form} - {company} ({cik})",
                "published": published,
            })
        coverage.append({"date": day.isoformat(), "status": "SUCCESS", "http_status": response.status_code, "matched_filings": len(results) - matched_before})
    coverage_path = DATA_DIR / "sec-index-coverage.json"
    coverage_path.write_text(json.dumps({
        "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "lookback_calendar_days": lookback_days + 1,
        "dates": coverage,
        "successful_dates": sum(x["status"] == "SUCCESS" for x in coverage),
        "access_denied_dates": sum(x["status"] == "ACCESS_DENIED" for x in coverage),
        "not_published_dates": sum(x["status"] == "NOT_PUBLISHED" for x in coverage),
        "pending_publication_dates": sum(x["status"] == "PENDING_PUBLICATION" for x in coverage),
        "sec_closed_dates": sum(x["status"] == "SEC_CLOSED" for x in coverage),
        "non_business_dates": sum(x["status"] == "NON_BUSINESS_DAY" for x in coverage),
        "matched_filings": len(results),
    }, indent=2), encoding="utf-8")
    print(f"SEC daily master-index filings matched to the U.S. EDGAR issuer universe: {len(results)}")
    print(f"SEC daily-index coverage: {sum(x['status'] == 'SUCCESS' for x in coverage)}/{len(coverage)} dates successful; audit saved to {coverage_path}")
    return results


def extract_cik(entry):
    """Extract the issuer CIK from the filing link or feed text."""
    candidates = [
        entry.get("link", ""),
        entry.get("id", ""),
        entry.get("summary", ""),
        entry.get("title", ""),
    ]

    patterns = [
        r"/data/0*(\d{1,10})/",
        r"\bCIK\s*=?\s*0*(\d{1,10})\b",
    ]

    for candidate in candidates:
        for pattern in patterns:
            match = re.search(pattern, str(candidate), re.IGNORECASE)
            if match:
                return normalize_cik(match.group(1))

    return ""


def extract_form(entry):
    """Identify a watched filing form from feed metadata or title."""
    text = " ".join([
        str(entry.get("form") or ""),
        str(entry.get("title") or ""),
        str(entry.get("summary") or ""),
    ])

    # Match longer form names first, avoiding partial matches.
    forms = sorted(WATCH_FORMS, key=len, reverse=True)

    for form in forms:
        pattern = (
            r"(?<![A-Z0-9])"
            + re.escape(form)
            + r"(?:/[A-Z])?"
            + r"(?![A-Z0-9])"
        )
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return match.group(0).upper()

    return ""


def get_entry_date(entry):
    """Return a valid RFC 2822 date for the RSS item."""
    published = entry.get("published") or entry.get("updated")

    if published:
        try:
            dt = parsedate_to_datetime(published)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return format_datetime(dt.astimezone(timezone.utc))
        except (TypeError, ValueError, OverflowError):
            pass

    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if parsed:
        try:
            dt = datetime(*parsed[:6], tzinfo=timezone.utc)
            return format_datetime(dt)
        except (TypeError, ValueError, OverflowError):
            pass

    return format_datetime(datetime.now(timezone.utc))


def load_seen_state():
    """Read prior filing IDs; tolerate a missing or older state file."""
    if not STATE_FILE.exists():
        return []

    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        print("WARNING: Could not read previous seen.json; starting a new state.")
        return []

    if isinstance(data, list):
        return [str(item) for item in data]

    if isinstance(data, dict):
        values = data.get("seen", [])
        if isinstance(values, list):
            return [str(item) for item in values]

    return []


def entry_identifier(entry):
    """Create a stable identifier to prevent repeat notifications."""
    value = entry.get("id") or entry.get("link")

    if not value:
        value = (
            str(entry.get("title", ""))
            + "|"
            + str(entry.get("published", ""))
        )

    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def escape_xml(value):
    return html.escape(str(value or ""), quote=True)


def load_existing_rss_items(issuers):
    """Preserve prior feed entries and enrich them from the SEC issuer directory."""
    if not OUTPUT_FILE.exists():
        return []

    try:
        parsed = feedparser.parse(OUTPUT_FILE.read_bytes())
    except OSError:
        return []

    items = []

    for entry in parsed.entries:
        link = str(entry.get("link", "") or "").strip()
        title = str(entry.get("title", "SEC filing") or "SEC filing").strip()
        title = re.sub(
            r"^(?:Previously published\s*\|\s*)+",
            "",
            title,
            flags=re.IGNORECASE,
        ).strip(" |")

        cik = extract_cik({"link": link})
        issuer = issuers.get(cik, {})

        # Recover metadata from older formatted titles where available.
        prefix = re.match(r"^\s*[^|]+\|\s*([^|]+)\|\s*(.*)$", title)
        form = ""
        if prefix:
            candidate_form = prefix.group(1).strip().upper()
            if candidate_form in WATCH_FORMS:
                form = candidate_form
                title = prefix.group(2).strip()

        if not form:
            form = extract_form({"title": title})

        items.append({
            "title": title or "SEC filing",
            "link": link,
            "date": entry.get("published", ""),
            "form": form,
            "ticker": issuer.get("ticker", ""),
            "name": issuer.get("name", ""),
            "exchange": issuer.get("exchange", ""),
        })

    return items


def write_rss_feed(new_items, issuers):
    """Write a valid RSS 2.0 feed, keeping recent items first."""
    old_items = load_existing_rss_items(issuers)

    combined = []
    seen_links = set()

    for item in new_items + old_items:
        link = item.get("link", "").strip()

        if link and link in seen_links:
            continue

        if link:
            seen_links.add(link)

        combined.append(item)

    combined = combined[:500]

    now = format_datetime(datetime.now(timezone.utc))

    xml = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0">',
        "<channel>",
        "<title>Oracle Finance — US Market Filings</title>",
        "<link>https://www.sec.gov/</link>",
        (
            "<description>SEC filing alerts for SEC-mapped "
            "NYSE and Nasdaq issuers monitored by Oracle Finance.</description>"
        ),
        f"<lastBuildDate>{escape_xml(now)}</lastBuildDate>",
    ]

    for item in combined:
        title = (
            f"{item.get('ticker', )} | "
            f"{item.get('form', '')} | "
            f"{item.get('title', 'SEC filing')}"
        ).strip(" |")

        issuer_name = item.get("name", "").strip()
        ticker = item.get("ticker", "").strip()
        exchange = item.get("exchange", "").strip()
        form = item.get("form", "").strip()

        issuer_identity = issuer_name or ticker or "SEC-mapped issuer"
        market_identity = " / ".join(value for value in [ticker, exchange] if value)
        description_parts = [f"Issuer: {issuer_identity}"]
        if market_identity:
            description_parts.append(f"Listing: {market_identity}")
        if form:
            description_parts.append(f"Filing type: SEC Form {form}")
        description = ". ".join(description_parts) + "."

        xml.extend([
            "<item>",
            f"<title>{escape_xml(title)}</title>",
            f"<link>{escape_xml(item.get('link', ''))}</link>",
            f"<description>{escape_xml(description)}</description>",
            f"<pubDate>{escape_xml(item.get('date', now))}</pubDate>",
            "</item>",
        ])

    xml.extend(["</channel>", "</rss>"])

    OUTPUT_FILE.write_text("\n".join(xml), encoding="utf-8")


def main():
    print("Starting Oracle Finance US filing monitor...")

    issuers = load_issuer_map()
    print(f"Loaded {len(issuers)} SEC EDGAR issuers from the audited U.S. universe.")
    print("FDIC and OCC issuers are deliberately excluded from this EDGAR collector and tracked in the alternative-regulator register.")

    entries = fetch_sec_feed()
    print(f"SEC RSS supplement entries received: {len(entries)}")
    master_entries = fetch_sec_master_indexes(issuers)
    entries = list(entries) + master_entries

    seen_ids = load_seen_state()
    seen_set = set(seen_ids)

    new_ids = []
    fresh_items = []

    for entry in entries:
        cik = extract_cik(entry)
        if not cik:
            continue

        issuer = issuers.get(cik)
        if not issuer:
            continue

        form = extract_form(entry)
        if not form:
            continue

        link = str(entry.get("link") or "").strip()
        title = str(entry.get("title") or "SEC filing").strip()

        identifier = entry_identifier(entry)
        if identifier in seen_set:
            continue

        item = {
            "title": title,
            "link": link,
            "date": get_entry_date(entry),
            "form": form,
            **issuer,
        }

        fresh_items.append(item)
        new_ids.append(identifier)
        seen_set.add(identifier)

    # Keep a bounded, deterministic duplicate-protection history.
    updated_ids = (seen_ids + new_ids)[-20000:]
    STATE_FILE.write_text(
        json.dumps(updated_ids, indent=2),
        encoding="utf-8",
    )

    write_rss_feed(fresh_items, issuers)

    if fresh_items:
        print(
            f"Prepared {len(fresh_items)} new U.S. filing item(s) for the unified "
            "Telegram delivery workflow. No email is sent by this monitor."
        )
    else:
        print("No new matched U.S. filings found in this check.")

    print(
        "Completed. "
        f"New matched filings: {len(fresh_items)}. "
        f"RSS output: {OUTPUT_FILE}"
    )


if __name__ == "__main__":
    main()
    
