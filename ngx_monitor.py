#!/usr/bin/env python3
"""Oracle Finance NGX monitor using NGX's official SharePoint disclosures API."""
import os, json, hashlib, smtplib, html, re, time
from pathlib import Path
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from urllib.parse import urlparse
import requests

BASE = Path(__file__).resolve().parent
DATA, DOCS = BASE / "data", BASE / "docs"
STATE, FEED = DATA / "ngx_seen.json", DOCS / "oracle-ngx-filings.xml"
BASELINE_MARKER = DATA / "ngx_baseline_v4.json"
API = "https://doclib.ngxgroup.com/_api/Web/Lists/GetByTitle('XFinancial_News')/items/"
API_HOST = "doclib.ngxgroup.com"
# NGX's published page script requests 500 records; retain a hard ceiling for safe runs.
PAGE_SIZE = 500
MAX_PAGES = 100
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; OracleFinanceNGXMonitor/3.0; +mailto:officialoraclefinance@gmail.com)",
    "Accept": "application/json;odata=verbose",
}
DATA.mkdir(exist_ok=True)
DOCS.mkdir(exist_ok=True)
SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def iso_datetime(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def rss_date(value):
    dt = iso_datetime(value)
    return format_datetime(dt) if dt else format_datetime(datetime.now(timezone.utc))


def valid_document_url(value):
    try:
        parsed = urlparse(value)
        return (
            parsed.scheme == "https"
            and parsed.hostname == API_HOST
            and parsed.path.lower().startswith("/financial_newsdocs/")
            and parsed.path.lower().endswith((".pdf", ".doc", ".docx", ".xls", ".xlsx"))
        )
    except Exception:
        return False


def fetch_disclosures():
    params = {
        "$select": "URL,Modified,Created,CompanyName,CompanySymbol,InternationSecIN,Type_of_Submission",
        "$orderby": "Created desc",
        "$top": str(PAGE_SIZE),
    }
    next_url = API
    records, visited = [], set()

    for page in range(MAX_PAGES):
        if next_url in visited:
            break
        parsed = urlparse(next_url)
        if parsed.scheme != "https" or parsed.hostname != API_HOST:
            raise RuntimeError(f"NGX API returned an unexpected pagination host: {parsed.hostname}")
        visited.add(next_url)

        last_error = None
        response = None
        for attempt in range(3):
            try:
                response = SESSION.get(
                    next_url,
                    params=params if page == 0 else None,
                    timeout=(15, 45),
                )
                response.raise_for_status()
                break
            except requests.RequestException as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(2 ** attempt)
        if response is None or not response.ok:
            raise RuntimeError(f"Official NGX API request failed: {last_error}")

        try:
            payload = response.json()
            rows = payload.get("d", {}).get("results", [])
        except (ValueError, AttributeError) as exc:
            raise RuntimeError(f"Official NGX API returned invalid JSON: {exc}") from exc
        if not isinstance(rows, list):
            raise RuntimeError("Official NGX API response did not contain a results list.")

        for row in rows:
            url_field = row.get("URL") or {}
            link = clean(url_field.get("Url") if isinstance(url_field, dict) else "")
            title = clean(url_field.get("Description") if isinstance(url_field, dict) else "")
            company = clean(row.get("CompanyName"))
            symbol = clean(row.get("CompanySymbol"))
            submitted = clean(row.get("Created"))
            modified = clean(row.get("Modified"))
            submission_type = clean(row.get("Type_of_Submission"))
            isin = clean(row.get("InternationSecIN"))

            if not (company and title and link and submitted and valid_document_url(link)):
                continue
            records.append({
                "company": company,
                "symbol": symbol,
                "title": title,
                "type": submission_type,
                "isin": isin,
                "submitted": submitted,
                "modified": modified or submitted,
                "link": link,
            })

        next_url = payload.get("d", {}).get("__next")
        if not next_url:
            break
    else:
        print(f"Reached safety limit of {MAX_PAGES} API pages.")

    unique, links = [], set()
    for item in records:
        if item["link"] not in links:
            links.add(item["link"])
            unique.append(item)
    if not unique:
        raise RuntimeError("Official NGX API returned no valid issuer filing documents.")
    print(f"Official NGX SharePoint API: {len(unique)} valid disclosures across {len(visited)} page(s).")
    return unique


def record_key(item):
    fields = (item["company"], item["title"], item["modified"], item["link"])
    return hashlib.sha256("|".join(fields).encode("utf-8")).hexdigest()


def load_seen():
    try:
        value = json.loads(STATE.read_text(encoding="utf-8"))
        return set(value) if isinstance(value, list) else set()
    except (OSError, json.JSONDecodeError):
        return set()


def oldfeed():
    if not FEED.exists():
        return []
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(FEED.read_text(encoding="utf-8"))
    except (OSError, ET.ParseError):
        return []
    items = []
    for node in root.findall("./channel/item"):
        link = clean(node.findtext("link"))
        if not valid_document_url(link):
            continue
        title = clean(node.findtext("title"))
        desc = clean(node.findtext("description"))
        pubdate = clean(node.findtext("pubDate"))
        items.append({"title": title, "link": link, "description": desc, "pubDate": pubdate})
    return items


def writefeed(items):
    merged, seen_links = [], set()
    for item in items:
        link = item["link"]
        if link and link not in seen_links:
            seen_links.add(link)
            merged.append({
                "title": f'{item["company"]} ({item["symbol"]}) | {item["title"]}' if item["symbol"] else f'{item["company"]} | {item["title"]}',
                "link": link,
                "description": f'{item["type"]} | ISIN: {item["isin"]}' if item["isin"] else item["type"],
                "pubDate": rss_date(item["modified"]),
            })
    for item in oldfeed():
        if item["link"] not in seen_links:
            seen_links.add(item["link"])
            merged.append(item)

    now = format_datetime(datetime.now(timezone.utc))
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0"><channel>',
        '<title>Oracle Finance — NGX Corporate Disclosures</title>',
        '<link>https://www.ngxgroup.com/exchange/data/corporate-disclosures/</link>',
        '<description>Verified issuer filings from the official Nigerian Exchange Group disclosures API.</description>',
        f'<lastBuildDate>{html.escape(now)}</lastBuildDate>',
    ]
    for item in merged[:500]:
        lines.extend([
            '<item>',
            f'<title>{html.escape(item["title"], quote=True)}</title>',
            f'<link>{html.escape(item["link"], quote=True)}</link>',
            f'<description>{html.escape(item["description"], quote=True)}</description>',
            f'<pubDate>{html.escape(item["pubDate"], quote=True)}</pubDate>',
            '</item>',
        ])
    lines.extend(['</channel></rss>'])
    FEED.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"NGX RSS feed updated with {min(len(merged), 500)} verified items.")


def email_alert(items):
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_APP_PASSWORD", "").strip()
    recipient = os.getenv("ALERT_TO", "").strip()
    if not (user and password and recipient):
        print("WARNING: SMTP settings missing; email skipped.")
        return
    message = EmailMessage()
    message["Subject"] = f"[ORACLE FINANCE NGX DISCLOSURES] {len(items)} new filing(s)"
    message["From"], message["To"] = user, recipient
    body = ["ORACLE FINANCE — NEW NGX CORPORATE DISCLOSURES", "Source: Official Nigerian Exchange Group API", "", f"New or updated disclosures: {len(items)}", ""]
    for item in items:
        body.extend([
            item["company"] + (f' ({item["symbol"]})' if item["symbol"] else ""),
            item["title"],
            f'Type: {item["type"] or "Not specified"}',
            f'Date submitted: {item["submitted"]}',
            f'Last modified: {item["modified"]}',
            item["link"],
            "",
        ])
    message.set_content("\n".join(body))
    with smtplib.SMTP_SSL(os.getenv("SMTP_HOST", "smtp.gmail.com"), int(os.getenv("SMTP_PORT", "465")), timeout=30) as server:
        server.login(user, password)
        server.send_message(message)
    print("NGX disclosure email sent.")


def main():
    print("Starting Oracle Finance NGX monitor v4 (official SharePoint API)...")
    records = fetch_disclosures()
    seen = load_seen()
    now = datetime.now(timezone.utc)
    # A rolling 48-hour window catches recent filings while preventing a historical
    # first-run backlog. Re-baseline any older records discovered on later pages.
    cutoff = now.timestamp() - (48 * 60 * 60)
    recent = []
    historical_count = 0
    recent_keys = set()
    for item in records:
        key = record_key(item)
        modified_dt = iso_datetime(item["modified"])
        if modified_dt and modified_dt.timestamp() >= cutoff:
            recent.append(item)
            recent_keys.add(key)
        else:
            seen.add(key)
            historical_count += 1

    # One-time migration: earlier runs may have marked recent records as seen
    # while importing historical data. Reconsider those recent keys only once.
    if not BASELINE_MARKER.exists():
        seen.difference_update(recent_keys)
        BASELINE_MARKER.write_text(
            json.dumps({"version": 4, "created_at": now.isoformat(), "window_hours": 48}, indent=2) + "\n",
            encoding="utf-8",
        )
    fresh = []
    for item in recent:
        key = record_key(item)
        if key not in seen:
            fresh.append(item)
            seen.add(key)

    STATE.write_text(json.dumps(sorted(seen)[-50000:], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    writefeed(sorted(fresh, key=lambda x: iso_datetime(x["modified"]) or datetime.min.replace(tzinfo=timezone.utc), reverse=True))
    print(f"Verified issuer documents retrieved: {len(records)}")
    print(f"Historical disclosures baselined (outside 48-hour window): {historical_count}")
    print(f"Disclosures inside 48-hour monitoring window: {len(recent)}")
    if fresh:
        print(f"New or updated disclosures in monitoring window: {len(fresh)}")
        email_alert(fresh)
    else:
        print("No new or updated disclosures in the 48-hour monitoring window.")
    print(f"Completed. NGX RSS: {FEED}")


if __name__ == "__main__":
    main()
