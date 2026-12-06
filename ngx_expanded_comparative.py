#!/usr/bin/env python3
"""Expanded NGX comparative pilot: MeCure Q3, Julius Berger Q3, University Press Q2.
Uses official NGX PDFs. A source-specific validation gate precedes every calculation.
"""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from io import BytesIO
from urllib.request import Request, urlopen
import json, os, re, urllib.parse

from pypdf import PdfReader

BASE = Path(__file__).resolve().parent
OUT = BASE / "docs/weekly/ngx-expanded-comparative-pilot.md"
UA = "Oracle Finance NGX Comparative Research/1.1 (+mailto:officialoraclefinance@gmail.com)"
LAGOS = ZoneInfo("Africa/Lagos")
MAX_BYTES = 18 * 1024 * 1024

SOURCES = [
    {
        "name": "MeCure Industries Plc", "ticker": "MECURE",
        "url": "https://doclib.ngxgroup.com/Financial_NewsDocs/48213_MECURE_INDUSTRIES_PLC-_QUARTER_3_-_FINANCIAL_STATEMENT_FOR_2026_FINANCIAL_STATEMENTS_OCTOBER_2026.pdf",
        "basis": "Company-only; unaudited; nine months ended 30 September 2026",
        "headers": ["July-Sept 2026", "Jan-Sept 2026", "July-Sept 2025", "Jan-Sept 2025", "N'000"],
        "rows": {
            "Revenue": [25392860,70237937,22746684,60008738],
            "Gross profit": [8758884,24128082,7788772,20408844],
            "Operating profit": [6583126,17485615,5287420,13017876],
            "Profit before tax": [3669936,8644836,2465369,6370221],
            "Profit after tax": [2568955,6051385,1725758,4459155],
        "labels": {"Profit after tax": "Profit for the period"},
        },
        "period": "Q3 and nine-month comparisons",
    },
    {
        "name": "Julius Berger Nigeria Plc", "ticker": "JBERGER",
        "url": "https://doclib.ngxgroup.com/Financial_NewsDocs/48201_JULIUS_BERGER_NIGERIA_PLC-_QUARTER_3_-_FINANCIAL_STATEMENT_FOR_2026_FINANCIAL_STATEMENTS_OCTOBER_2026.pdf",
        "basis": "Consolidated Group; unaudited; nine months ended 30 September 2026",
        "headers": ["3 months Jul - Sep", "9 months Jan - Sep", "3 months Jul - Sep", "9 months Jan - Sep", "N'000"],
        "rows": {
            "Revenue": [232588283,657150890,197371444,540818203],
            "Gross profit": [38386542,105205960,20151847,80154286],
            "Operating profit": [9990068,27367690,14786604,24219057],
            "Profit before tax": [12402886,35923232,16719698,29887692],
            "Profit after tax": [4129810,10193146,11143954,18251976],
        "labels": {"Profit before tax": "Profit/(loss) before tax", "Profit after tax": "Profit/(loss) after taxation"},
        },
        "period": "Q3 and nine-month comparisons",
    },
    {
        "name": "University Press Plc", "ticker": "UPL",
        "url": "https://doclib.ngxgroup.com/Financial_NewsDocs/48265_UNIVERSITY_PRESS_PLC.-_QUARTER_2_-_FINANCIAL_STATEMENT_FOR_2027_FINANCIAL_STATEMENTS_OCTOBER_2026.pdf",
        "basis": "Company-only; unaudited; six months ended 30 September 2026",
        "headers": ["Apr -Sept. 2026", "Apr -Sept. 2025", "N'000"],
        "rows": {
            "Revenue": [2665018,2762518],
            "Gross profit": [1658774,1678379],
            "Profit before tax": [747071,805174],
            "Profit after tax": [496967,537029],
        "labels": {"Profit before tax": "Profit/(Loss) before taxation", "Profit after tax": "Profit/(Loss) after tax from continuing operations"},
        },
        "period": "Six-month cumulative comparison only",
        "hold": "The filing states that the Board approved the financial statements on 23 September 2026, before the stated 30 September 2026 reporting date. Comparative calculations are withheld pending issuer clarification of this chronology.",
    },
]

def flat(text):
    return re.sub(r"\s+", " ", text or "").strip()

def download_pdf(url):
    request = Request(url, headers={"User-Agent": UA, "Accept": "application/pdf"})
    with urlopen(request, timeout=45) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES or not data.startswith(b"%PDF"):
        raise ValueError("PDF size or signature validation failed.")
    return PdfReader(BytesIO(data), strict=False)

def extract_numbers(text, label, expected):
    # Reports may repeat abbreviated highlights before the full statement.
    # Accept only a row whose extracted numeric columns match the expected sequence.
    pattern = re.compile(
        r"(?<![A-Za-z])" + re.escape(label) +
        r"(?:\s+\d+)?\s+((?:\(?-?[\d,]+\)?\s+){1,5}\(?-?[\d,]+\)?)",
        re.I
    )
    for match in pattern.finditer(text):
        nums = re.findall(r"\(?-?[\d,]+\)?", match.group(1))
        values = []
        for value in nums:
            negative = value.startswith("(") and value.endswith(")")
            n = int(value.strip("()").replace(",", ""))
            values.append(-n if negative else n)
        if values[:len(expected)] == expected:
            return values
    raise ValueError("No occurrence of the statement row reconciled to expected source columns: " + label)

def pct(now, prior):
    if prior == 0:
        raise ValueError("Zero comparative base; growth calculation suppressed.")
    return (now / prior - 1) * 100

def naira_bn(n):
    return f"₦{n / 1_000_000:,.3f}bn"

def build_one(source):
    reader = download_pdf(source["url"])
    if len(reader.pages) > 60:
        raise ValueError("PDF exceeds the 60-page validation limit.")
    all_text = flat(" ".join((p.extract_text() or "") for p in reader.pages))
    for header in source["headers"]:
        if header.lower() not in all_text.lower():
            raise ValueError("Required source heading missing: " + header)
    for metric, expected in source["rows"].items():
        extract_numbers(all_text, source.get("labels", {}).get(metric, metric), expected)
    if source.get("hold"):
        return [
            f"## {source['name']} ({source['ticker']}) — NOT VERIFIED",
            f"**Basis:** {source['basis']}",
            f"**Source:** {source['url']}",
            "**Reason for hold:** " + source["hold"],
            "Source values were matched to the filing, but calculations are withheld until the chronology is clarified.",
            ""
        ]

    rows = source["rows"]
    if source["ticker"] == "UPL":
        # A single comparative pair: six-month cumulative only.
        labels = [("Six months ended 30 September 2026", 0, 1)]
    else:
        labels = [
            ("Quarter ended 30 September 2026", 0, 2),
            ("Nine months ended 30 September 2026", 1, 3)
        ]
    output = [
        f"## {source['name']} ({source['ticker']}) — VERIFIED COMPARATIVE PILOT",
        f"**Basis:** {source['basis']}",
        f"**Comparison scope:** {source['period']}",
        f"**Source:** {source['url']}",
        "**Unit:** ₦'000 in source; converted below to ₦ billion.",
        ""
    ]
    for title, current_i, prior_i in labels:
        output += [f"### {title} vs corresponding 2025 period"]
        for metric in ("Revenue", "Gross profit", "Operating profit", "Profit before tax", "Profit after tax"):
            if metric not in rows:
                continue
            current, prior = rows[metric][current_i], rows[metric][prior_i]
            output.append(f"- {metric}: {naira_bn(current)} vs {naira_bn(prior)}; **{pct(current, prior):+.2f}%**.")
        if "Revenue" in rows and "Profit after tax" in rows:
            rev_now, rev_prior = rows["Revenue"][current_i], rows["Revenue"][prior_i]
            pat_now, pat_prior = rows["Profit after tax"][current_i], rows["Profit after tax"][prior_i]
            margin_now, margin_prior = pat_now/rev_now*100, pat_prior/rev_prior*100
            output.append(f"- PAT margin: {margin_now:.2f}% vs {margin_prior:.2f}%; change **{margin_now-margin_prior:+.2f} percentage points**.")
        output.append("")
    return output

def main():
    report = [
        "# ORACLE FINANCE | EXPANDED NGX COMPARATIVE FUNDAMENTALS",
        f"Generated: {datetime.now(LAGOS).strftime('%d %b %Y, %H:%M WAT')}",
        "",
        "This is a controlled three-issuer expansion. Calculations are source-specific and require exact row-value and period-heading checks. A failed check is reported as NOT VERIFIED; it is never silently repaired.",
        ""
    ]
    verified = held = failed = 0
    for source in SOURCES:
        try:
            block = build_one(source)
            report.extend(block)
            if any("VERIFIED COMPARATIVE PILOT" in line for line in block):
                verified += 1
            else:
                held += 1
        except Exception as exc:
            failed += 1
            report += [
                f"## {source['name']} ({source['ticker']}) — NOT VERIFIED",
                f"**Source:** {source['url']}",
                f"**Reason:** {type(exc).__name__}: {flat(str(exc))}",
                "No comparative calculations published for this issuer.",
                ""
            ]
    report += [
        "---",
        "## Run control",
        f"- Verified comparative issuers: {verified}",
        f"- Issuers held for source clarification: {held}",
        f"- Issuers failing extraction or reconciliation: {failed}",
        "- Quarterly and cumulative periods are never mixed.",
        "- No cross-company ranking, currency conversion, valuation or price inference is made.",
        "- Figures are unaudited where the source filing is unaudited.",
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
    chunks, current = [], ""
    for line in content.splitlines():
        if len(current) + len(line) + 1 > 3500:
            chunks.append(current)
            current = ""
        current += line + "\n"
    if current:
        chunks.append(current)
    for chunk in chunks:
        payload = urllib.parse.urlencode({
            "chat_id": chat, "text": chunk, "disable_web_page_preview": "true"
        }).encode()
        request = Request(f"https://api.telegram.org/bot{token}/sendMessage", data=payload)
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode())
        if not result.get("ok"):
            raise RuntimeError("Telegram rejected expanded NGX comparative report.")
    print(f"Expanded NGX comparative report delivered: {verified} verified, {held} held, {failed} failed.")

if __name__ == "__main__":
    main()
