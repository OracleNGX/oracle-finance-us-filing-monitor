#!/usr/bin/env python3
"""Free, rules-based Oracle Finance weekly filings recap and week-ahead brief."""
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from email.utils import parsedate_to_datetime
import argparse, html, json, os, re, time, urllib.parse, urllib.request, urllib.error
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parent
FEED = BASE / "docs/oracle-global-filings.xml"
OUTDIR = BASE / "docs/weekly"
STATE = BASE / "docs/weekly-delivery-state.json"
LAGOS = ZoneInfo("Africa/Lagos")
CATEGORIES = [
    "Dividends & corporate actions", "Financial results", "Capital raising & offers",
    "Mergers & acquisitions", "Board & governance", "Material developments",
    "Ownership & control disclosures", "Insider transactions",
    "Foreign issuer disclosures", "Regulatory & other"
]
MARKETS = ["Nigeria / NGX", "US", "China", "UK", "Germany"]

def parse_date(value):
    try:
        dt = parsedate_to_datetime(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(LAGOS)
    except (TypeError, ValueError, OverflowError):
        return None

def load_items():
    if not FEED.exists():
        raise SystemExit("Global filings feed is missing. Run the global-feed workflow first.")
    root = ET.parse(FEED).getroot()
    items, seen = [], set()
    for node in root.findall("./channel/item"):
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        raw_date = (node.findtext("pubDate") or "").strip()
        if not title or not link or link in seen:
            continue
        seen.add(link)
        items.append({
            "title": title, "link": link, "date_raw": raw_date,
            "date": parse_date(raw_date),
            "market": (node.findtext("category") or "Other").strip(),
            "category": (node.findtext("classification") or "Regulatory & other").strip(),
            "priority": (node.findtext("priority") or "P4").strip(),
            "description": (node.findtext("description") or "").strip()
        })
    return items

def clip(value, limit):
    value = re.sub(r"\\s+", " ", value).strip()
    return value if len(value) <= limit else value[:limit-1].rstrip() + "…"

def event_dates(item, now, end):
    """Only surface explicit future dates found in the filing title/description."""
    text = item["title"] + " " + item["description"]
    patterns = [
        (r"\b(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(202\d)\b", "%d %B %Y"),
        (r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.?\s+(202\d)\b", "%d %b %Y"),
        (r"\b(202\d)-(\d{2})-(\d{2})\b", "%Y-%m-%d"),
        (r"\b(\d{1,2})/(\d{1,2})/(202\d)\b", "%d/%m/%Y"),
    ]
    found = set()
    for pattern, fmt in patterns:
        for match in re.finditer(pattern, text, re.I):
            raw = match.group(0).replace(".", "")
            try:
                dt = datetime.strptime(raw, fmt).replace(tzinfo=LAGOS)
            except ValueError:
                continue
            if now.date() < dt.date() <= end.date():
                found.add(dt.strftime("%a %d %b %Y"))
    return sorted(found)

def build_report(edition, items, now):
    start = now - timedelta(days=7)
    week_end = now + timedelta(days=7)
    if edition == "recap":
        selected = [x for x in items if x["date"] and start <= x["date"] <= now]
        heading = "WEEKLY FILINGS RECAP"
        period = f"{start.strftime('%d %b')} – {now.strftime('%d %b %Y')} (WAT)"
        intro = "A filings-based review of verified corporate disclosures captured by Oracle Finance. This is not a market-price performance report."
    else:
        selected = [x for x in items if x["date"] and x["date"] >= start]
        heading = "NEW-WEEK MARKET PREPARATION"
        period = f"Week ahead: {now.strftime('%d %b')} – {week_end.strftime('%d %b %Y')} (WAT)"
        intro = "A forward-looking watchlist built from disclosures already captured. Only explicit dates found in source filings are treated as confirmed; no event is inferred."
    counts = {m: sum(1 for x in selected if x["market"] == m) for m in MARKETS}
    cats = {c: sum(1 for x in selected if x["category"] == c) for c in CATEGORIES}
    ranked = sorted(selected, key=lambda x: ({"P1":1,"P2":2,"P3":3,"P4":4}.get(x["priority"],4), -(x["date"].timestamp() if x["date"] else 0)))
    highlights = ranked[:10] if edition == "recap" else ranked[:8]
    upcoming = []
    if edition == "prep":
        for item in selected:
            for date_label in event_dates(item, now, week_end):
                upcoming.append((date_label, item))
        upcoming.sort(key=lambda pair: pair[0])
    lines = [f"# Oracle Finance — {heading}", "", f"**{period}**", "", intro, "",
             "## Market coverage"]
    for market in MARKETS:
        lines.append(f"- {market}: {counts[market]} filing(s)")
    lines += ["", "## Filing activity by category"]
    for category, count in cats.items():
        if count:
            lines.append(f"- {category}: {count}")
    lines += ["", "## Key disclosures"]
    if highlights:
        for item in highlights:
            lines.append(f"- **[{item['priority']}] [{item['market']}] {item['title']}** — {item['category']}. [Source filing]({item['link']})")
    else:
        lines.append("- No dated filings were found in the selected reporting window.")
    if edition == "prep":
        lines += ["", "## Confirmed upcoming dates found in filings"]
        if upcoming:
            for date_label, item in upcoming[:15]:
                lines.append(f"- **{date_label}** — [{item['title']}]({item['link']}) ({item['market']})")
        else:
            lines.append("- No explicit upcoming event dates were identified in the captured filings for the next seven days. Check issuer and exchange notices for updates.")
    lines += ["", "## Editorial note",
              "Filing volume and disclosure categories indicate what companies have reported; they do not establish share-price direction or guarantee future performance.",
              "", "**Oracle Finance | Knowledge, Invest Smarter.**"]
    report = "\n".join(lines)
    top = highlights[:2]
    top_text = " | ".join(clip(x["title"], 115) for x in top) if top else "No major dated disclosures were identified in the reporting window."
    linkedin = (f"ORACLE FINANCE | {heading.title()}\n\n{period}. Across the monitored markets, "
                f"{len(selected)} dated filing(s) were captured.\n\nKey disclosures: {top_text}\n\n"
                "Our focus is on what companies have formally disclosed—not speculation about price direction. "
                "Review the source filings before drawing conclusions.\n\nKnowledge, Invest Smarter.")
    xpost = clip(f"Oracle Finance {heading.title()}: {len(selected)} dated filing(s) captured across monitored markets. "
                 f"Watch: {top_text}. Facts first; no price-direction assumptions. Knowledge, Invest Smarter.", 275)
    whatsapp = (f"*ORACLE FINANCE — {heading}*\n{period}\n\n"
                f"Filings captured: {len(selected)}\n"
                f"Markets: " + ", ".join(f"{m} ({counts[m]})" for m in MARKETS) +
                f"\n\n*Key disclosures*\n{top_text}\n\n"
                "This is a filings-based intelligence update, not a prediction of share-price performance.\n\n"
                "*Knowledge, Invest Smarter.*")
    drafts = "\n\n---\n\n## LinkedIn draft\n\n" + linkedin + "\n\n## X draft\n\n" + xpost + "\n\n## WhatsApp draft\n\n" + whatsapp
    return report + drafts, report, linkedin, xpost, whatsapp, len(selected), counts

def send_telegram(text):
    token = "".join(os.environ.get("TELEGRAM_BOT_TOKEN", "").split())
    chat = "".join(os.environ.get("TELEGRAM_CHAT_ID", "").split())
    if not token or not chat:
        raise SystemExit("Telegram secrets are missing.")
    # Convert Markdown links to visible URLs; Telegram sends this as plain text.
    text = re.sub(r"\\[([^\\]]+)\\]\\((https?://[^)]+)\\)", r"\\1 — \\2", text)
    text = text.replace("**", "").replace("## ", "").replace("# ", "")
    # Telegram message limit is 4096 characters; split on line boundaries.
    chunks, current = [], ""
    for line in text.splitlines():
        if len(current) + len(line) + 1 > 3800:
            if current: chunks.append(current)
            current = ""
        current += line + "\n"
    if current: chunks.append(current)
    for chunk in chunks:
        payload = urllib.parse.urlencode({"chat_id": chat, "text": chunk, "disable_web_page_preview": "true"}).encode()
        url = "https://api.telegram.org/bot" + token + "/sendMessage"
        for attempt, delay in enumerate((2, 4, 8, None)):
            try:
                req = urllib.request.Request(url, data=payload)
                with urllib.request.urlopen(req, timeout=30) as response:
                    result = json.loads(response.read().decode())
                if not result.get("ok"):
                    raise RuntimeError("Telegram rejected weekly report.")
                break
            except (urllib.error.URLError, TimeoutError, ConnectionError, urllib.error.HTTPError):
                if delay is None: raise
                time.sleep(delay)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--edition", choices=("recap", "prep"), default=os.environ.get("WEEKLY_EDITION"))
    args = parser.parse_args()
    now = datetime.now(LAGOS)
    edition = args.edition or ("recap" if now.weekday() == 4 else "prep" if now.weekday() == 6 else "")
    if not edition:
        raise SystemExit("Choose --edition recap or prep (scheduled runs are Friday and Sunday).")
    key = f"{edition}:{now.date().isoformat()}"
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if state.get("last_sent") == key and os.environ.get("ALLOW_WEEKLY_RESEND") != "1":
        print(f"{key} was already delivered; skipping duplicate.")
        return
    items = load_items()
    content, report, linkedin, xpost, whatsapp, total, counts = build_report(edition, items, now)
    OUTDIR.mkdir(parents=True, exist_ok=True)
    filename = OUTDIR / f"{now.date().isoformat()}-{edition}.md"
    filename.write_text(content + "\n", encoding="utf-8")
    telegram_text = (f"ORACLE FINANCE — {('WEEKLY RECAP' if edition == 'recap' else 'NEW-WEEK PREPARATION')}\n\n"
                     + report + "\n\nLINKEDIN DRAFT\n" + linkedin +
                     "\n\nX DRAFT\n" + xpost + "\n\nWHATSAPP DRAFT\n" + whatsapp)
    send_telegram(telegram_text)
    state["last_sent"] = key
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    print(f"Delivered {edition} report: {total} dated filings; market counts={json.dumps(counts)}")
    print(f"Saved: {filename}")

if __name__ == "__main__":
    main()
