#!/usr/bin/env python3
"""Oracle Finance editorial-grade weekly filings intelligence.

This free edition is evidence-led and rules-based. It does not invent price moves,
financial metrics, catalysts or analyst forecasts absent from captured disclosures.
"""
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from email.utils import parsedate_to_datetime
import argparse, json, os, re, time, urllib.parse, urllib.request, urllib.error
import xml.etree.ElementTree as ET

BASE = Path(__file__).resolve().parent
FEED = BASE / "docs/oracle-global-filings.xml"
OUTDIR = BASE / "docs/weekly"
STATE = BASE / "docs/weekly-delivery-state.json"
LAGOS = ZoneInfo("Africa/Lagos")
MARKETS = ["Nigeria / NGX", "US", "China", "UK", "Germany"]
PRIORITY_ORDER = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}
CATEGORY_GUIDANCE = {
    "Dividends & corporate actions": "Capital allocation and shareholder-return decisions. Confirm qualification, register and payment dates directly from the issuer notice.",
    "Financial results": "Reported operating and financial performance. Compare revenue, profitability, cash flow and guidance only where the filing supplies those figures.",
    "Capital raising & offers": "Potential changes to funding, leverage and share count. Examine pricing, dilution, use of proceeds and timetable where disclosed.",
    "Mergers & acquisitions": "Potential changes to corporate structure, assets or strategic direction. Completion, approvals and consideration terms must be verified.",
    "Board & governance": "Changes in oversight, leadership or board composition. Assess the disclosed roles and effective dates; do not assume performance outcomes.",
    "Material developments": "Company-specific developments that may warrant heightened monitoring. Establish the precise facts, status and any stated financial exposure.",
    "Ownership & control disclosures": "Changes or disclosures concerning substantial ownership and control. Distinguish reported holdings from assumptions about future transactions.",
    "Insider transactions": "Reported dealings by directors or other insiders. A filing is a disclosure, not by itself proof of future share-price direction.",
    "Foreign issuer disclosures": "Cross-border issuer disclosures. Read the underlying filing for the event, jurisdiction and applicable reporting context.",
    "Regulatory & other": "Other formal disclosures. Their significance depends on the underlying document and issuer-specific context."
}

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
            "description": re.sub(r"\s+", " ", (node.findtext("description") or "")).strip()
        })
    return items

def clip(value, limit):
    value = re.sub(r"\s+", " ", value).strip()
    return value if len(value) <= limit else value[:limit-1].rstrip() + "…"

def event_dates(item, now, end):
    """Only surface explicit future dates found in the filing title/description."""
    source_text = item["title"] + " " + item["description"]
    patterns = [
        (r"\b(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(202\d)\b", "%d %B %Y"),
        (r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.?\s+(202\d)\b", "%d %b %Y"),
        (r"\b(202\d)-(\d{2})-(\d{2})\b", "%Y-%m-%d"),
        (r"\b(\d{1,2})/(\d{1,2})/(202\d)\b", "%d/%m/%Y"),
    ]
    found = set()
    for pattern, fmt in patterns:
        for match in re.finditer(pattern, source_text, re.I):
            try:
                dt = datetime.strptime(match.group(0).replace(".", ""), fmt).replace(tzinfo=LAGOS)
            except ValueError:
                continue
            if now.date() < dt.date() <= end.date():
                found.add(dt.strftime("%a %d %b %Y"))
    return sorted(found)

def market_counts(items):
    return {m: sum(1 for x in items if x["market"] == m) for m in MARKETS}

SOURCE_HOSTS = {
    "sec.gov": ("U.S. Securities and Exchange Commission / EDGAR", "Official regulator"),
    "www.sec.gov": ("U.S. Securities and Exchange Commission / EDGAR", "Official regulator"),
    "static.cninfo.com.cn": ("CNINFO disclosure document archive", "Official disclosure platform"),
    "www.cninfo.com.cn": ("CNINFO", "Official disclosure platform"),
    "cninfo.com.cn": ("CNINFO", "Official disclosure platform"),
    "doclib.ngxgroup.com": ("Nigerian Exchange Group document library", "Official exchange disclosure repository"),
}

def source_profile(link):
    """Classify provenance by hostname; this is not a live document-content check."""
    try:
        host = (urllib.parse.urlparse(link).hostname or "").lower()
    except ValueError:
        host = ""
    profile = SOURCE_HOSTS.get(host)
    if profile:
        return host, profile[0], profile[1]
    return host or "invalid URL", "Unclassified source", "Manual verification required"

def source_audit(items):
    """Summarise the domains behind captured disclosures and flag unknown hosts."""
    counts = {}
    for item in items:
        host, label, status = source_profile(item["link"])
        key = (host, label, status)
        counts[key] = counts.get(key, 0) + 1
    return sorted(counts.items(), key=lambda row: (-row[1], row[0][0]))

def cross_market_signals(items):
    """Find disclosure categories represented in at least two distinct markets."""
    grouped = {}
    for item in items:
        grouped.setdefault(item["category"], set()).add(item["market"])
    return [
        (category, sorted(markets))
        for category, markets in sorted(grouped.items())
        if len(markets) >= 2
    ]

def category_counts(items):
    result = {}
    for item in items:
        result[item["category"]] = result.get(item["category"], 0) + 1
    return dict(sorted(result.items(), key=lambda pair: (-pair[1], pair[0])))

def ranked_items(items):
    return sorted(items, key=lambda x: (
        PRIORITY_ORDER.get(x["priority"], 4),
        -(x["date"].timestamp() if x["date"] else 0)
    ))

def disclosure_line(item, include_description=False):
    date_label = item["date"].strftime("%d %b %Y") if item["date"] else "Date unavailable"
    line = f"- **{item['priority']} | {item['market']} | {date_label}** — {item['title']}. *Classification:* {item['category']}. [Original disclosure]({item['link']})"
    if include_description and item["description"]:
        line += "\n  - Source context: " + clip(item["description"], 360)
    return line

def build_recap(items, now):
    start = now - timedelta(days=7)
    selected = [x for x in items if x["date"] and start <= x["date"] <= now]
    ranked = ranked_items(selected)
    counts, cats = market_counts(selected), category_counts(selected)
    p1 = [x for x in ranked if x["priority"] == "P1"]
    p2 = [x for x in ranked if x["priority"] == "P2"]
    high = (p1 + p2)[:8]
    top = high[:3]
    period = f"{start.strftime('%d %b %Y')} – {now.strftime('%d %b %Y')} (WAT)"
    lines = [
        "# ORACLE FINANCE",
        "## GLOBAL MARKET INTELLIGENCE | WEEKLY REVIEW",
        f"**Reporting period:** {period}",
        "**Coverage:** NGX · United States · China (plus any additional exchanges explicitly represented in the source feed)",
        "",
        "## 1. Executive intelligence brief",
        f"Oracle Finance captured **{len(selected)} dated corporate disclosures** in the seven-day review window: **{len(p1)} P1 high-impact**, **{len(p2)} P2 significant**, and **{len(selected)-len(p1)-len(p2)} monitoring/routine** items.",
    ]
    if top:
        lines.append("The week's highest-priority disclosures were:")
        for item in top:
            lines.append(f"- **{item['market']} — {item['title']}** ({item['category']}; {item['priority']}). [Read filing]({item['link']})")
    else:
        lines.append("No P1 or P2 disclosures were identified in the captured reporting window. This describes the monitored feed, not the absence of all market-moving developments.")
    lines += ["", "## 2. Market activity dashboard"]
    active = [(m, n) for m, n in counts.items() if n]
    if active:
        for market, count in active:
            lines.append(f"- **{market}:** {count} disclosure(s)")
    else:
        lines.append("- No dated disclosures were captured in the reporting window.")
    lines += [
        "",
        "*Interpretation:* Disclosure counts measure activity in the monitored feeds. They are not comparable measures of market size, liquidity, investment attractiveness or market performance. Coverage availability differs by exchange.",
        "",
        "## 3. Corporate intelligence themes"
    ]
    if cats:
        for category, count in cats.items():
            guidance = CATEGORY_GUIDANCE.get(category, "Review the original filing to establish the event and its implications.")
            lines.append(f"- **{category} — {count}**: {guidance}")
    else:
        lines.append("- No classified activity was captured.")
    lines += ["", "## 4. Priority disclosure register"]
    if high:
        for item in high:
            lines.append(disclosure_line(item, include_description=True))
    else:
        lines.append("- No P1/P2 items. The complete feed remains available for routine and monitoring disclosures.")
    lines += ["", "## 5. Cross-market disclosure signals"]
    signals = cross_market_signals(selected)
    if signals:
        for category, markets in signals:
            lines.append(f"- **{category}:** disclosed in {', '.join(markets)} during the review window. This is a shared disclosure theme, not evidence of correlated returns or a common market catalyst.")
    else:
        lines.append("- No disclosure category appeared in two or more monitored markets during this review window.")
    lines += ["", "## 6. Source provenance audit (domain-level)"]
    audit = source_audit(selected)
    if audit:
        for (host, label, status), count in audit:
            lines.append(f"- **{label} ({host}):** {count} item(s) — {status}.")
    else:
        lines.append("- No source links were available to audit.")
    lines.append("The audit checks source hostnames against known official domains. It does not independently re-download or validate each filing's contents; the linked original document remains authoritative.")
    lines += [
        "",
        "## 7. Cross-market perspective",
        "Disclosure themes can identify where corporate events are appearing across monitored markets. They do not establish relative returns, valuation, liquidity or macroeconomic causation; those require separate aligned market and economic datasets.",
        "",
        "## 8. The Oracle verdict",
    ]
    if top:
        lead = top[0]
        lines.append(f"**The leading disclosed signal this week came from {lead['market']}: {lead['title']}** The significance to monitor is the underlying {lead['category'].lower()} event and the details in the issuer's original disclosure. Investors should verify the terms, effective dates and any conditions before drawing conclusions.")
    else:
        lines.append("The monitored disclosures did not produce a clear P1/P2 headline this week. The disciplined conclusion is to stay evidence-led: do not confuse a quiet filing window with a confirmed market trend.")
    lines += [
        "",
        "## 9. Intelligence gaps and watchpoints",
        "- Confirm any event dates, eligibility conditions and corporate-action terms against the original issuer or exchange notice.",
        "- Track subsequent amendments, approvals, completion notices and financial results; an initial announcement may not represent the final outcome.",
        "- Treat this review as corporate-disclosure intelligence, not a market-price or portfolio-performance report.",
        "",
        "**ORACLE FINANCE**",
        "*Beyond the headlines. Into the intelligence.*",
        "**Knowledge, Invest Smarter.**"
    ]
    report = "\n".join(lines)
    top_titles = [f"{x['market']}: {clip(x['title'], 150)}" for x in top[:3]]
    linkedin = (
        "ORACLE FINANCE | GLOBAL MARKET INTELLIGENCE\n"
        "WEEKLY CORPORATE DISCLOSURE REVIEW\n\n"
        f"{period}\n\n"
        f"Our monitoring captured {len(selected)} dated disclosures across the markets represented in our feed, including {len(p1)} high-impact and {len(p2)} significant-priority items.\n\n"
        "THE SIGNALS THAT MATTER\n" + ("\n".join(f"• {x}" for x in top_titles) if top_titles else "• No P1/P2 disclosure emerged from the captured feed this week.") +
        "\n\n"
        "THE ORACLE PERSPECTIVE\n"
        "The quality of market intelligence is not measured by how many headlines are repeated. It is measured by whether investors understand the corporate event, its conditions, its timetable and what still needs verification. Filing volume is not a proxy for market performance.\n\n"
        "Read the original disclosures. Separate confirmed facts from interpretation. Monitor what changes next.\n\n"
        "Beyond the headlines. Into the intelligence.\n"
        "Knowledge, Invest Smarter.\n\n"
        "#OracleFinance #GlobalMarkets #NGX #USMarkets #ChinaMarkets #MarketIntelligence #CorporateDisclosures #InvestorEducation"
    )
    xpost = clip(
        "ORACLE FINANCE | WEEKLY INTELLIGENCE\n"
        f"{len(selected)} dated disclosures captured; {len(p1)} P1 and {len(p2)} P2 priorities.\n"
        + ("Top signal: " + top_titles[0] + ". " if top_titles else "No P1/P2 headline in the captured feed. ")
        + "Facts first. Verify the filing; do not mistake disclosure activity for price direction. "
        "#OracleFinance #GlobalMarkets #NGX", 275)
    whatsapp = (
        "*ORACLE FINANCE | GLOBAL MARKET INTELLIGENCE*\n"
        "*WEEKLY CORPORATE DISCLOSURE REVIEW*\n"
        f"{period}\n\n"
        f"*Intelligence snapshot:* {len(selected)} dated disclosures | {len(p1)} P1 high-impact | {len(p2)} P2 significant.\n\n"
        "*Priority signals*\n" + ("\n".join(f"• {x}" for x in top_titles) if top_titles else "• No P1/P2 disclosure identified in the captured feed.") +
        "\n\n*The Oracle perspective*\n"
        "A filing is the starting point for analysis, not the conclusion. Verify the terms, dates, conditions and subsequent updates before assessing its implications. Disclosure counts do not measure share-price performance.\n\n"
        "Beyond the headlines. Into the intelligence.\n"
        "*Knowledge, Invest Smarter.*"
    )
    return report, linkedin, xpost, whatsapp, selected, counts

def build_prep(items, now):
    end = now + timedelta(days=7)
    start = now - timedelta(days=7)
    recent = [x for x in items if x["date"] and start <= x["date"] <= now]
    ranked = ranked_items(recent)
    counts = market_counts(recent)
    dates = []
    for item in items:
        if not item["date"] or item["date"] < start:
            continue
        for label in event_dates(item, now, end):
            dates.append((label, item))
    dates.sort(key=lambda pair: (pair[0], PRIORITY_ORDER.get(pair[1]["priority"], 4)))
    priority_watch = [x for x in ranked if x["priority"] in ("P1", "P2")][:8]
    period = f"{now.strftime('%d %b %Y')} – {end.strftime('%d %b %Y')} (WAT)"
    lines = [
        "# ORACLE FINANCE",
        "## GLOBAL MARKETS | WEEK-AHEAD INTELLIGENCE OUTLOOK",
        f"**Outlook period:** {period}",
        "",
        "## 1. Strategic opening",
        "The coming week's watchlist begins with corporate disclosures already captured by Oracle Finance. This is a document-led monitoring brief—not a prediction of index direction or a promise that an announced event will occur.",
        "",
        "## 2. Developments to carry forward",
    ]
    if priority_watch:
        for item in priority_watch:
            lines.append(disclosure_line(item, include_description=True))
    else:
        lines.append("- No P1/P2 disclosures from the latest seven-day capture window are available to carry forward.")
    lines += ["", "## 3. Confirmed dates found in source disclosures"]
    if dates:
        for label, item in dates[:15]:
            lines.append(f"- **{label} — {item['market']}**: {item['title']}. [Original disclosure]({item['link']})")
    else:
        lines.append("- No explicit future event dates were identified in the captured disclosures for the next seven days. This is not confirmation that no events are scheduled; check issuer and exchange notices for updates.")
    lines += ["", "## 4. Cross-market disclosure signals"]
    signals = cross_market_signals(recent)
    if signals:
        for category, markets in signals:
            lines.append(f"- **{category}:** recent disclosures appeared in {', '.join(markets)}. Treat this as a shared filing theme for monitoring—not a directional market signal.")
    else:
        lines.append("- No disclosure category was shared by two or more monitored markets in the recent capture window.")
    lines += ["", "## 5. Source provenance audit (domain-level)"]
    audit = source_audit(recent)
    if audit:
        for (host, label, status), count in audit:
            lines.append(f"- **{label} ({host}):** {count} item(s) — {status}.")
    else:
        lines.append("- No source links were available to audit.")
    lines.append("Hostname checks identify known official source domains but do not replace reading the underlying filing. The original linked document remains authoritative.")
    lines += ["", "## 6. Market monitoring priorities"]
    active = [(m, n) for m, n in counts.items() if n]
    if active:
        for market, count in active:
            lines.append(f"- **{market}:** carry forward {count} recent disclosure(s); monitor for amendments, results, approvals, effective dates and completion announcements.")
    else:
        lines.append("- No dated disclosures were captured in the recent seven-day window.")
    lines += [
        "",
        "## 7. What investors should verify",
        "- Corporate actions: qualification dates, register dates, payment dates, offer terms and regulatory approvals.",
        "- Results: reporting period, audited/unaudited status, cash flow, debt and management commentary where disclosed.",
        "- Capital raising: issue price, dilution, use of proceeds, timetable and conditions.",
        "- Governance and material events: effective dates, board responsibilities, regulatory status and subsequent company updates.",
        "",
        "## 8. The Oracle perspective",
        "Prepare around verifiable corporate events, not unsupported predictions. A watchlist is useful only when each item has a source, a timetable and a clear question to resolve. If the underlying disclosure changes, the analysis must change with it.",
        "",
        "## 9. Editorial discipline",
        "The captured feed does not provide a complete calendar of every exchange event, nor does it supply aligned market prices or valuation data. Absence from this report must not be interpreted as absence of an event or as a buy/sell signal.",
        "",
        "**ORACLE FINANCE**",
        "*Beyond the headlines. Into the intelligence.*",
        "**Knowledge, Invest Smarter.**"
    ]
    report = "\n".join(lines)
    upcoming_text = [f"{d}: {clip(x['title'], 125)}" for d, x in dates[:3]]
    watch_text = [f"{x['market']}: {clip(x['title'], 125)}" for x in priority_watch[:3]]
    linkedin = (
        "ORACLE FINANCE | GLOBAL MARKETS\n"
        "WEEK-AHEAD INTELLIGENCE OUTLOOK\n\n"
        f"{period}\n\n"
        "A new trading week calls for more than a list of headlines. It requires a disciplined view of the corporate events, disclosure conditions and dates that deserve attention.\n\n"
        "WHAT WE ARE MONITORING\n" + ("\n".join(f"• {x}" for x in watch_text) if watch_text else "• No P1/P2 item was identified in the recent captured feed.") +
        "\n\nCONFIRMED DATES IN THE CAPTURED FILINGS\n" + ("\n".join(f"• {x}" for x in upcoming_text) if upcoming_text else "• No explicit upcoming dates were identified in the captured filings. Check issuer and exchange notices for additions.") +
        "\n\nTHE ORACLE PERSPECTIVE\n"
        "The strongest preparation is evidence-led: know the source, understand the terms, verify the timetable and remain alert to amendments. This outlook is not a forecast of share-price direction.\n\n"
        "Beyond the headlines. Into the intelligence.\n"
        "Knowledge, Invest Smarter.\n\n"
        "#OracleFinance #MarketOutlook #GlobalMarkets #NGX #USMarkets #ChinaMarkets #InvestorEducation #MarketIntelligence"
    )
    xpost = clip(
        "ORACLE FINANCE | WEEK-AHEAD OUTLOOK\n"
        + ("Watch: " + watch_text[0] + ". " if watch_text else "No P1/P2 item in the captured feed. ")
        + ("Confirmed filing date: " + upcoming_text[0] + ". " if upcoming_text else "No explicit upcoming dates found in captured filings. ")
        + "Source-led preparation, not price prediction. #OracleFinance #GlobalMarkets", 275)
    whatsapp = (
        "*ORACLE FINANCE | WEEK-AHEAD INTELLIGENCE*\n"
        f"{period}\n\n"
        "*Priority watchlist*\n" + ("\n".join(f"• {x}" for x in watch_text) if watch_text else "• No P1/P2 item identified in the recent captured feed.") +
        "\n\n*Dates explicitly identified in filings*\n" + ("\n".join(f"• {x}" for x in upcoming_text) if upcoming_text else "• No explicit upcoming dates found. Check issuer and exchange notices for updates.") +
        "\n\n*The Oracle perspective*\n"
        "Track the source, terms, timetable and subsequent updates. A watchlist is not a price forecast or a personalised investment recommendation.\n\n"
        "Beyond the headlines. Into the intelligence.\n"
        "*Knowledge, Invest Smarter.*"
    )
    return report, linkedin, xpost, whatsapp, recent, counts

def build_midweek(items, now):
    """Three-calendar-day, Wednesday mid-week disclosure intelligence edition."""
    start = now - timedelta(days=3)
    selected = [x for x in items if x["date"] and start <= x["date"] <= now]
    ranked = ranked_items(selected)
    counts = market_counts(selected)
    cats = category_counts(selected)
    p1 = [x for x in ranked if x["priority"] == "P1"]
    p2 = [x for x in ranked if x["priority"] == "P2"]
    priority = (p1 + p2)[:8]
    period = f"{start.strftime('%d %b %Y')} – {now.strftime('%d %b %Y')} (WAT)"
    lines = [
        "# ORACLE FINANCE",
        "## GLOBAL MARKET INTELLIGENCE | MID-WEEK BRIEF",
        f"**Reporting window:** {period}",
        "**Coverage:** NGX · United States · China, plus other markets explicitly represented in the captured feed.",
        "",
        "## 1. Executive intelligence snapshot",
        f"Oracle Finance captured **{len(selected)} dated disclosures** in the monitored feed during this three-day window: **{len(p1)} P1 high-impact**, **{len(p2)} P2 significant**, and **{len(selected)-len(p1)-len(p2)} other monitoring items**.",
    ]
    active = [(m,n) for m,n in counts.items() if n]
    lines += ["", "## 2. Market-by-market activity"]
    if active:
        lines.extend([f"- **{m}:** {n} disclosure(s)" for m,n in active])
    else:
        lines.append("- No dated disclosures were captured in the monitored feed during this window.")
    lines += ["", "## 3. Developments requiring attention"]
    if priority:
        lines.extend([disclosure_line(x, include_description=True) for x in priority])
    else:
        lines.append("- No P1/P2 disclosures were identified in the captured feed. This does not establish that no important market developments occurred.")
    lines += ["", "## 4. Emerging corporate themes"]
    if cats:
        for category,count in cats.items():
            guidance = CATEGORY_GUIDANCE.get(category, "Review the original filing to establish the event and its implications.")
            lines.append(f"- **{category} — {count}:** {guidance}")
    else:
        lines.append("- No classified disclosure themes were captured.")
    lines += ["", "## 5. Cross-market signals"]
    signals = cross_market_signals(selected)
    if signals:
        lines.extend([f"- **{category}:** present in {', '.join(markets)}. This is a shared disclosure theme, not evidence of correlated returns or a common catalyst." for category,markets in signals])
    else:
        lines.append("- No disclosure category appeared in two or more monitored markets during this window.")
    lines += ["", "## 6. Source provenance"]
    audit = source_audit(selected)
    if audit:
        lines.extend([f"- **{label} ({host}):** {count} item(s) — {status}." for (host,label,status),count in audit])
    else:
        lines.append("- No source links were available to audit.")
    lines.append("This is a hostname-level provenance check, not independent validation of each document's contents. Original filings remain authoritative.")
    lines += ["", "## 7. The Oracle perspective"]
    if priority:
        lead = priority[0]
        lines.append(f"The most prominent captured signal is **{lead['market']} — {lead['title']}**. The next analytical step is to verify the event's terms, financial exposure, effective dates and any conditions in the original disclosure. Do not infer a share-price response from the filing alone.")
    else:
        lines.append("The captured feed has not produced a clear P1/P2 signal in this window. Maintain discipline: a quiet monitored feed is not proof of a quiet market.")
    lines += [
        "",
        "## 8. What to monitor into the close of the week",
        "- Subsequent issuer clarifications, amendments, approvals and completion notices.",
        "- Results, dividends, capital actions and regulatory deadlines explicitly disclosed by issuers.",
        "- Any new high-priority filings entering the monitored feeds after this report's cut-off.",
        "",
        "**ORACLE FINANCE**",
        "*Beyond the headlines. Into the intelligence.*",
        "**Knowledge, Invest Smarter.**"
    ]
    report = "\n".join(lines)
    headlines = [f"{x['market']}: {clip(x['title'], 145)}" for x in priority[:3]]
    linkedin = (
        "ORACLE FINANCE | GLOBAL MARKET INTELLIGENCE\n"
        "MID-WEEK CORPORATE DISCLOSURE BRIEF\n\n"
        f"{period}\n\n"
        f"Our monitored feeds captured {len(selected)} dated disclosures in the three-day review window, including {len(p1)} P1 and {len(p2)} P2 priorities.\n\n"
        "WHAT DESERVES ATTENTION\n" + ("\n".join("• " + x for x in headlines) if headlines else "• No P1/P2 disclosure emerged from the captured feed during this window.") +
        "\n\nTHE ORACLE PERSPECTIVE\n"
        "The mid-week assessment is not a headline count. It is an evidence check: what was disclosed, what is material, what remains conditional and what investors should verify next. Filing activity is not a proxy for market performance.\n\n"
        "Beyond the headlines. Into the intelligence.\nKnowledge, Invest Smarter.\n\n"
        "#OracleFinance #GlobalMarkets #NGX #USMarkets #ChinaMarkets #MarketIntelligence #CorporateDisclosures #InvestorEducation"
    )
    xpost = clip(
        "ORACLE FINANCE | MID-WEEK INTELLIGENCE\n"
        f"{len(selected)} dated disclosures captured; {len(p1)} P1 and {len(p2)} P2 priorities. "
        + ("Leading signal: " + headlines[0] + ". " if headlines else "No P1/P2 signal in the captured feed. ")
        + "Verify the filing; don't mistake disclosure activity for price direction. #OracleFinance #GlobalMarkets", 275)
    )
    whatsapp = (
        "*ORACLE FINANCE | MID-WEEK GLOBAL INTELLIGENCE*\n"
        f"{period}\n\n"
        f"*Snapshot:* {len(selected)} dated disclosures | {len(p1)} P1 | {len(p2)} P2.\n\n"
        "*Priority developments*\n" + ("\n".join("• " + x for x in headlines) if headlines else "• No P1/P2 disclosure identified in the captured feed.") +
        "\n\n*The Oracle perspective*\n"
        "Verify the original filing, terms, dates and conditions before drawing conclusions. Disclosure activity does not establish share-price direction.\n\n"
        "Beyond the headlines. Into the intelligence.\n*Knowledge, Invest Smarter.*"
    )
    return report, linkedin, xpost, whatsapp, selected, counts

def send_telegram(message):
    token = "".join(os.environ.get("TELEGRAM_BOT_TOKEN", "").split())
    chat = "".join(os.environ.get("TELEGRAM_CHAT_ID", "").split())
    if not token or not chat:
        raise SystemExit("Telegram secrets are missing.")
    message = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 — \2", message)
    message = message.replace("**", "").replace("## ", "").replace("# ", "")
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
                if delay is None:
                    raise
                time.sleep(delay)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--edition", choices=("recap", "prep", "midweek"), default=os.environ.get("WEEKLY_EDITION"))
    args = parser.parse_args()
    now = datetime.now(LAGOS)
    edition = args.edition or ("recap" if now.weekday() == 4 else "prep" if now.weekday() == 6 else "midweek" if now.weekday() == 2 else "")
    if not edition:
        raise SystemExit("Choose --edition recap, prep or midweek (scheduled runs are Wednesday, Friday and Sunday).")
    key = f"{edition}:{now.date().isoformat()}:editorial-v4"
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if state.get("last_sent") == key and os.environ.get("ALLOW_WEEKLY_RESEND") != "1":
        print(f"{key} was already delivered; skipping duplicate.")
        return
    items = load_items()
    if edition == "recap":
        report, linkedin, xpost, whatsapp, selected, counts = build_recap(items, now)
        label = "WEEKLY INTELLIGENCE REVIEW"
    else:
        report, linkedin, xpost, whatsapp, selected, counts = build_prep(items, now)
        label = "WEEK-AHEAD INTELLIGENCE OUTLOOK"
    OUTDIR.mkdir(parents=True, exist_ok=True)
    filename = OUTDIR / f"{now.date().isoformat()}-{edition}.md"
    complete = report + "\n\n---\n\n## LinkedIn editorial draft\n\n" + linkedin + "\n\n## X editorial draft\n\n" + xpost + "\n\n## WhatsApp editorial draft\n\n" + whatsapp
    filename.write_text(complete + "\n", encoding="utf-8")
    telegram_text = f"ORACLE FINANCE — {label}\n\n{report}\n\nLINKEDIN DRAFT\n{linkedin}\n\nX DRAFT\n{xpost}\n\nWHATSAPP DRAFT\n{whatsapp}"
    send_telegram(telegram_text)
    state["last_sent"] = key
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    print(f"Delivered {edition} report: {len(selected)} dated disclosures; market counts={json.dumps(counts)}")
    print(f"Saved: {filename}")

if __name__ == "__main__":
    main()
