#!/usr/bin/env python3
"""Evidence-preserving NGX financial statement extraction (phase 1).
Downloads official NGX statement PDFs and extracts exact statement lines.
No growth calculations are made until period, currency and column alignment
can be validated from each source document.
"""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlparse
import html, json, os, re, time, urllib.request, urllib.error
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
from pypdf import PdfReader

BASE = Path(__file__).resolve().parent
FEED = BASE / "docs/oracle-ngx-filings.xml"
OUT = BASE / "docs/weekly/ngx-financial-statement-extracts.md"
LAGOS = ZoneInfo("Africa/Lagos")
HOST = "doclib.ngxgroup.com"
MAX_REPORTS = 8
MAX_BYTES = 18 * 1024 * 1024
MAX_PAGES = 60
UA = "Oracle Finance NGX Financial Research/1.0 (+mailto:officialoraclefinance@gmail.com)"
LABELS = [
    "revenue", "turnover", "gross profit", "operating profit", "profit before tax",
    "profit before taxation", "profit after tax", "profit for the period",
    "profit/(loss) for the period", "earnings per share", "basic earnings",
    "net cash generated from operating activities", "net cash from operating activities",
    "net cash provided by operating activities", "total assets", "total liabilities",
    "total equity", "borrowings", "finance costs"
]

def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()

def safe_url(url):
    p = urlparse(url)
    return p.scheme == "https" and p.hostname == HOST and p.path.lower().startswith("/financial_newsdocs/") and p.path.lower().endswith(".pdf")

def get_pdf(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/pdf"})
    with urllib.request.urlopen(req, timeout=40) as response:
        ctype = response.headers.get("Content-Type", "").lower()
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("PDF exceeds 18 MB safety limit")
    if not data.startswith(b"%PDF"):
        raise ValueError(f"Response is not a PDF (content type: {ctype or 'unknown'})")
    return data

def extract_lines(data):
    from io import BytesIO
    reader = PdfReader(BytesIO(data), strict=False)
    lines = []
    for page_no, page in enumerate(reader.pages[:MAX_PAGES], start=1):
        text = page.extract_text() or ""
        for line in text.splitlines():
            line = clean(line)
            if line:
                lines.append((page_no, line))
    return lines, len(reader.pages)

def is_metric_line(line):
    low = line.lower().strip(" :.-")
    return any(re.match(r"^" + re.escape(label) + r"\b", low) for label in LABELS)

def main():
    if not FEED.exists():
        raise SystemExit("NGX RSS feed missing; run the NGX monitor first.")
    root = ET.parse(FEED).getroot()
    candidates, seen = [], set()
    for node in root.findall("./channel/item"):
        title = clean(node.findtext("title"))
        desc = clean(node.findtext("description"))
        link = clean(node.findtext("link"))
        if not title or not link or link in seen or not safe_url(link):
            continue
        seen.add(link)
        if not re.search(r"financial statement|financial statements|annual report|interim report", title + " " + desc, re.I):
            continue
        candidates.append((title, desc, link, clean(node.findtext("pubDate"))))
    latest = {}
    for record in candidates:
        title, desc, link, pubdate = record
        prefix = clean(title.split("|", 1)[0])
        match = re.search(r"\(([A-Z0-9.&-]{2,20})\)", prefix)
        issuer = match.group(1).upper() if match else re.sub(r"[^A-Z0-9]+", "", prefix.upper())
        try:
            published = parsedate_to_datetime(pubdate)
            if published.tzinfo is None:
                published = published.replace(tzinfo=ZoneInfo("UTC"))
        except Exception:
            published = datetime.min.replace(tzinfo=ZoneInfo("UTC"))
        previous = latest.get(issuer)
        if previous is None or published > previous[0]:
            latest[issuer] = (published, record)
    selected = [x[1] for x in sorted(latest.values(), key=lambda x: x[0], reverse=True)[:MAX_REPORTS]]
    lines = [
        "# ORACLE FINANCE | NGX FINANCIAL STATEMENT RESEARCH",
        f"Generated: {datetime.now(LAGOS).strftime('%d %b %Y, %H:%M WAT')}",
        "",
        "## Scope and evidence standard",
        "This engine selects the newest financial-statement filing per issuer from the current NGX feed, then extracts key statement lines from official NGX PDFs.",
        "",
        f"Eligible feed documents: {len(candidates)}; distinct issuers: {len(latest)}; selected latest issuer filings: {len(selected)} (maximum {MAX_REPORTS}).",
        "",
        "**Comparative calculations remain gated.** The report retains extracted interim-period, year-to-date, group/company and reporting-basis headings where available. It will not infer quarter-only figures from cumulative values. Growth and margin signals require verified period, basis, comparative columns, currency and scale.",
        ""
    ]
    processed = 0
    for title, desc, link, pubdate in selected:
        lines += [f"## {title}", f"NGX feed date: {pubdate or 'not stated'}", f"Disclosure type: {desc or 'not stated'}", f"Original NGX document: {link}", ""]
        try:
            data = get_pdf(link)
            extracted, page_count = extract_lines(data)
            inspected = min(page_count, MAX_PAGES)
            lines.append(f"PDF pages: {page_count}; text inspected: {inspected} page(s).")
            if page_count > MAX_PAGES:
                lines.append("**INCOMPLETE DOCUMENT REVIEW:** the PDF exceeds the 60-page inspection limit; no completeness claim is made.")
            context_markers = ("interim period", "year to date", "current period", "comparative period", "the group", "the company", "n'000", "n’000", "period ended", "unaudited", "audited", "three months", "six months", "nine months")
            context = [(page_no, value) for page_no, value in extracted if any(marker in value.lower() for marker in context_markers)]
            matched = [(page_no, value) for page_no, value in extracted if is_metric_line(value)]
            if context:
                lines.append("**Period / reporting-basis evidence extracted from PDF (confirm column alignment in original):**")
                lines.extend(f"- PDF p. {page_no}: {value}" for page_no, value in context[:30])
            if matched:
                lines.append("**Extracted statement lines (verbatim text; PDF page numbers retained):**")
                lines.extend(f"- PDF p. {page_no}: {value}" for page_no, value in matched[:45])
            else:
                lines.append("No recognised standard statement-line labels were extracted. The PDF may be image-based, use different labels, or require manual review.")
            processed += 1
        except (urllib.error.URLError, TimeoutError, ValueError, OSError, Exception) as exc:
            lines.append(f"Extraction unavailable: {type(exc).__name__}: {clean(exc)[:220]}")
        lines.append("")
        time.sleep(0.25)
    if not candidates:
        lines.append("No financial-statement PDFs were found in the current NGX feed.")
    lines += [
        "---",
        "## Metrics targeted for later comparison",
        "- Revenue / turnover",
        "- Gross profit and operating profit",
        "- Profit before tax and profit after tax",
        "- Earnings per share",
        "- Operating cash flow",
        "- Total assets, total liabilities and borrowings",
        "",
        "## Controls and limitations",
        "- Only HTTPS PDF links on doclib.ngxgroup.com under /Financial_NewsDocs/ are accepted.",
        "- The newest dated financial-statement PDF per issuer is selected from the current feed; maximum 8 issuers per run.",
        "- A Q2 filing may contain both interim-quarter and year-to-date figures. The engine does not infer or calculate quarter-only values from cumulative figures.",
        "- Maximum 18 MB and 60 pages inspected per document.",
        "- Extracted lines retain PDF page numbers. PDFs over 60 pages are explicitly flagged as incomplete.",
        "- Text extraction may omit table layout, scanned pages, column headings or footnotes; page-level visual verification remains mandatory.",
        "- No currency conversion, period inference, unit inference, growth calculation or investment conclusion is made.",
        "- No figure may be published as a comparative metric until reporting period, group/company basis, audit status, currency, scale and column alignment are verified against the source PDF.",
        "- Ambiguous or incomplete records must be labelled NOT VERIFIED and excluded from calculations and editorial conclusions.",
        "",
        f"Documents successfully processed: {processed} of {len(selected)} selected issuer filing(s).",
        "",
        "**ORACLE FINANCE**",
        "*Beyond the headlines. Into the intelligence.*",
        "**Knowledge, Invest Smarter.**"
    ]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    report = "\n".join(lines) + "\n"
    OUT.write_text(report, encoding="utf-8")
    token = "".join(os.environ.get("TELEGRAM_BOT_TOKEN", "").split())
    chat = "".join(os.environ.get("TELEGRAM_CHAT_ID", "").split())
    if not token or not chat:
        raise SystemExit("Telegram secrets are missing.")
    plain = re.sub(r"\*\*", "", report)
    chunks, current = [], ""
    for line in plain.splitlines():
        if len(current) + len(line) + 1 > 3800:
            if current:
                chunks.append(current)
            current = ""
        current += line + "\n"
    if current:
        chunks.append(current)
    for chunk in chunks:
        payload = __import__("urllib.parse", fromlist=["urlencode"]).urlencode({
            "chat_id": chat, "text": chunk, "disable_web_page_preview": "true"
        }).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=payload)
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.loads(response.read().decode())
        if not result.get("ok"):
            raise RuntimeError("Telegram rejected NGX financial statement research report.")
    print(f"Delivered NGX statement extraction report; processed {processed} document(s).")

if __name__ == "__main__":
    main()
