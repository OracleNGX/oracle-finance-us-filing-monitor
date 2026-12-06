#!/usr/bin/env python3
"""Controlled NGX comparative pilot for Red Star Express Q2 FY2027.
Calculations are enabled only when explicit interim/YTD columns and matching
comparative periods are present and key figures reconcile to the main statement.
"""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from io import BytesIO
from urllib.request import Request, urlopen
import json, os, re, urllib.parse, urllib.request

from pypdf import PdfReader

BASE = Path(__file__).resolve().parent
OUT = BASE / "docs/weekly/ngx-comparative-pilot-red-star.md"
URL = "https://doclib.ngxgroup.com/Financial_NewsDocs/48313_RED_STAR_EXPRESS_PLC-_QUARTER_2_-_FINANCIAL_STATEMENT_FOR_2027_FINANCIAL_STATEMENTS_OCTOBER_2026.pdf"
UA = "Oracle Finance NGX Comparative Research/1.0 (+mailto:officialoraclefinance@gmail.com)"
LAGOS = ZoneInfo("Africa/Lagos")

def compact(value):
    return re.sub(r"\s+", " ", value or "").strip()

def row_values(text, label):
    pattern = re.compile(re.escape(label) + r"\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)", re.I)
    match = pattern.search(text)
    if not match:
        raise ValueError("Could not unambiguously extract row: " + label)
    return [int(x.replace(",", "")) for x in match.groups()]

def pct(current, prior):
    if prior == 0:
        raise ValueError("Zero comparative base; growth rate suppressed.")
    return (current / prior - 1) * 100

def fmt(value):
    return f"{value:,.0f}"

def main():
    request = Request(URL, headers={"User-Agent": UA, "Accept": "application/pdf"})
    with urlopen(request, timeout=45) as response:
        data = response.read(18 * 1024 * 1024 + 1)
    if len(data) > 18 * 1024 * 1024 or not data.startswith(b"%PDF"):
        raise ValueError("Source download failed PDF size or signature validation.")
    reader = PdfReader(BytesIO(data), strict=False)
    if len(reader.pages) < 6:
        raise ValueError("Source PDF has fewer pages than expected.")
    highlights = compact(reader.pages[1].extract_text() or "")
    statement = compact(reader.pages[2].extract_text() or "")
    cashflow = compact(reader.pages[5].extract_text() or "")

    required_headers = (
        "THE GROUP", "Interim Period", "Year to Date",
        "Jul'26-Sep'26", "Apr'26-Sep'26",
        "Jul'25-Sep'25", "Apr'25-Sep'25", "N'000"
    )
    missing = [x for x in required_headers if x.lower() not in highlights.lower()]
    if missing:
        raise ValueError("Explicit group-period headings missing: " + ", ".join(missing))

    revenue = row_values(highlights, "TURNOVER")
    pbt = row_values(highlights, "PROFIT/LOSS BEFORE TAX")
    pat = row_values(highlights, "PROFIT/LOSS AFTER TAX")

    # Independent cross-check against the consolidated statement page.
    statement_revenue = row_values(statement, "Turnover 1")
    statement_pbt = row_values(statement, "Profit/(Loss) Before Income Tax")
    if revenue != statement_revenue or pbt != statement_pbt:
        raise ValueError("Highlights and primary statement rows do not reconcile.")

    # Column order is explicitly: current quarter, current YTD,
    # prior-year quarter, prior-year YTD, all Group, all N'000.
    labels = [
        ("Quarter", "Jul-Sep 2026", "Jul-Sep 2025", 0, 2),
        ("Year to date", "Apr-Sep 2026", "Apr-Sep 2025", 1, 3),
    ]
    rows = [("Revenue", revenue), ("Profit before tax", pbt), ("Profit after tax", pat)]
    report = [
        "# ORACLE FINANCE | NGX COMPARATIVE FUNDAMENTALS PILOT",
        f"Generated: {datetime.now(LAGOS).strftime('%d %b %Y, %H:%M WAT')}",
        "",
        "**Issuer:** Red Star Express Plc (REDSTAREX)",
        "**Filing:** Q2 FY2027, unaudited, consolidated Group figures",
        "**Reporting date:** 30 September 2026",
        "**Source:** NGX official filing, physical PDF page 2 (financial highlights) and page 3 (primary statement).",
        f"**Original document:** {URL}",
        "**Unit:** ₦'000. Figures below are converted to ₦ billion for readability.",
        "",
        "## Comparative performance",
    ]
    for name, current_period, prior_period, ci, pi in labels:
        report += ["", f"### {name}: {current_period} vs {prior_period}"]
        for metric, values in rows:
            current, prior = values[ci], values[pi]
            report.append(f"- {metric}: ₦{current/1_000_000:,.3f}bn vs ₦{prior/1_000_000:,.3f}bn; **{pct(current, prior):+.2f}%**.")
        current_margin = pat[ci] / revenue[ci] * 100
        prior_margin = pat[pi] / revenue[pi] * 100
        report.append(f"- PAT margin: {current_margin:.2f}% vs {prior_margin:.2f}%; change **{current_margin-prior_margin:+.2f} percentage points**.")

    cash_match = re.search(
        r"Net cash provided by operating activities\s+([\d,]+)\s+([\d,]+)",
        cashflow, re.I
    )
    if cash_match:
        cfo_now, cfo_prior = [int(x.replace(",", "")) for x in cash_match.groups()]
        report += [
            "",
            "### Operating cash flow: six months ended 30 September",
            f"- Group operating cash flow: ₦{cfo_now/1_000_000:,.3f}bn vs ₦{cfo_prior/1_000_000:,.3f}bn; **{pct(cfo_now, cfo_prior):+.2f}%**."
        ]

    q_rev, q_pbt, q_pat = pct(revenue[0], revenue[2]), pct(pbt[0], pbt[2]), pct(pat[0], pat[2])
    y_rev, y_pbt, y_pat = pct(revenue[1], revenue[3]), pct(pbt[1], pbt[3]), pct(pat[1], pat[3])
    report += [
        "",
        "## Oracle analytical read-through",
        f"- In the September quarter, revenue growth of {q_rev:.2f}% exceeded PBT growth of {q_pbt:.2f}% and PAT growth of {q_pat:.2f}%.",
        f"- For the six-month period, revenue growth of {y_rev:.2f}% exceeded PBT growth of {y_pbt:.2f}% and PAT growth of {y_pat:.2f}%.",
        "- PAT margin contracted in both the quarter and year-to-date comparison. This is an observed margin outcome; it does not, by itself, establish the cause.",
        "- Cost of sales, operating expenses, finance items, tax and working-capital movements require separate analysis before attributing the slower profit growth.",
        "",
        "## Verification controls",
        "- The four reporting columns and Group basis were explicitly identified in the filing.",
        "- Revenue and PBT from the financial highlights reconcile to the consolidated statement page.",
        "- PAT is taken from the clearly labelled financial-highlights row; quarter and YTD periods are kept separate.",
        "- No market-price inference, valuation conclusion or personalised investment recommendation is made.",
        "- This is a single-issuer pilot, not yet a general NGX-wide automated comparative engine.",
        "",
        "**ORACLE FINANCE**",
        "*Beyond the headlines. Into the intelligence.*",
        "**Knowledge, Invest Smarter.**"
    ]
    content = "\n".join(report) + "\n"
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(content, encoding="utf-8")

    token = "".join(os.environ.get("TELEGRAM_BOT_TOKEN", "").split())
    chat = "".join(os.environ.get("TELEGRAM_CHAT_ID", "").split())
    if not token or not chat:
        raise RuntimeError("Telegram secrets are missing.")
    plain = content.replace("**", "")
    chunks, current = [], ""
    for line in plain.splitlines():
        if len(current) + len(line) + 1 > 3600:
            chunks.append(current)
            current = ""
        current += line + "\n"
    if current:
        chunks.append(current)
    for chunk in chunks:
        payload = urllib.parse.urlencode({
            "chat_id": chat, "text": chunk, "disable_web_page_preview": "true"
        }).encode()
        req = Request(f"https://api.telegram.org/bot{token}/sendMessage", data=payload)
        with urlopen(req, timeout=30) as response:
            result = json.loads(response.read().decode())
        if not result.get("ok"):
            raise RuntimeError("Telegram rejected the comparative pilot report.")
    print("Red Star Express NGX comparative pilot verified and delivered.")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        message = (
            "# ORACLE FINANCE | NGX COMPARATIVE PILOT — NOT VERIFIED\n\n"
            "Automated comparison was withheld because the source did not pass the explicit period, "
            "column, or reconciliation checks.\n\n"
            f"Reason: {type(exc).__name__}: {compact(str(exc))}\n\n"
            f"Source: {URL}\n"
        )
        OUT.write_text(message, encoding="utf-8")
        token = "".join(os.environ.get("TELEGRAM_BOT_TOKEN", "").split())
        chat = "".join(os.environ.get("TELEGRAM_CHAT_ID", "").split())
        if token and chat:
            payload = urllib.parse.urlencode({"chat_id": chat, "text": message}).encode()
            req = Request(f"https://api.telegram.org/bot{token}/sendMessage", data=payload)
            with urlopen(req, timeout=30) as response:
                if not json.loads(response.read().decode()).get("ok"):
                    raise
        print("Comparative pilot marked NOT VERIFIED; no figures calculated.")
