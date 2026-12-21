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
    lines += ["", "## 5. Event dates and corporate-action follow-through"]
    upcoming = []
    for item in selected:
        for label in event_dates(item, now, now + timedelta(days=30)):
            upcoming.append((label, item))
    upcoming.sort(key=lambda pair: (pair[0], PRIORITY_ORDER.get(pair[1]["priority"], 4)))
    if upcoming:
        for label, item in upcoming[:20]:
            lines.append(f"- **{label} — {item['market']} ({item['priority']})**: {item['title']}. [Original disclosure]({item['link']})")
    else:
        lines.append("- No explicit future dates within 30 days were extracted from feed titles/descriptions. This is not confirmation that no dates exist; inspect original filings.")
    lines += ["", "## 6. Analytical verification priorities"]
    verification = {
        "Dividends & corporate actions": "Separate announcement, qualification, register, ex-dividend and payment dates; confirm amount, approvals and conditions.",
        "Financial results": "Align reporting period, audited/interim status, group/company basis, units and comparative periods before interpreting performance.",
        "Capital raising & offers": "Verify offer size, price, dilution, use of proceeds, underwriting, approvals and completion status.",
        "Mergers & acquisitions": "Check consideration, conditions precedent, regulatory approvals, timetable and whether completion is confirmed.",
        "Board & governance": "Confirm role, effective date, committee responsibilities and whether the notice is an appointment, resignation or nomination.",
        "Material developments": "Establish confirmed facts, stated financial exposure, operational impact, legal status and remaining conditions."
    }
    for category, count in cats.items():
        if category in verification:
            lines.append(f"- **{category} ({count}):** {verification[category]}")
    lines += ["", "## 7. Cross-market disclosure signals"]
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
    lines += ["", "## 4. Strategic watchlist and decision gates"]
    prep_checks = {
        "Dividends & corporate actions": "Track qualification, register and payment dates separately; verify declared amounts and outstanding approvals.",
        "Financial results": "Check reporting calendars and compare only aligned periods, units and group/company bases; review cash generation alongside earnings.",
        "Capital raising & offers": "Monitor offer timetable, subscription/acceptance deadlines, pricing, dilution and regulatory approvals.",
        "Mergers & acquisitions": "Track conditions precedent, regulatory review, shareholder approvals and confirmed completion notices.",
        "Board & governance": "Monitor effective dates, leadership transitions and any subsequent clarification of responsibilities.",
        "Material developments": "Look for quantified financial impact, operational milestones, legal/regulatory decisions and issuer updates."
    }
    carried_categories = category_counts(recent)
    if carried_categories:
        for category, count in carried_categories.items():
            if category in prep_checks:
                lines.append(f"- **{category} ({count} recent disclosure(s)):** {prep_checks[category]}")
    else:
        lines.append("- No classified corporate themes were captured in the recent feed window. Maintain routine issuer and exchange monitoring.")
    lines.append("A watch item remains open until its stated date passes or the issuer/regulator confirms its status. Do not treat a proposed event as completed.")
    lines += ["", "## 5. Cross-market disclosure signals"]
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
    """Evidence-led three-day Wednesday corporate intelligence edition."""
    start = now - timedelta(days=3)
    selected = [x for x in items if x["date"] and start <= x["date"] <= now]
    ranked = ranked_items(selected)
    counts = market_counts(selected)
    cats = category_counts(selected)
    priorities = {p: sum(1 for x in selected if x["priority"] == p) for p in ("P1", "P2", "P3", "P4")}
    p1 = [x for x in ranked if x["priority"] == "P1"]
    p2 = [x for x in ranked if x["priority"] == "P2"]
    priority = (p1 + p2)[:10]
    period = f"{start.strftime('%d %b %Y')} – {now.strftime('%d %b %Y')} (WAT)"
    checks = {
        "Dividends & corporate actions": "Confirm declared amount, qualification date, register date, payment date, approvals and conditions. Do not confuse announcement, ex-dividend and payment dates.",
        "Financial results": "Check reporting period, audited/interim status, group versus company basis, units, revenue, operating profit, profit after tax, cash flow and comparatives before calculating growth.",
        "Capital raising & offers": "Verify offer size, issue price, discount, dilution, use of proceeds, underwriting, approvals, timetable and whether the offer is completed or only proposed.",
        "Mergers & acquisitions": "Establish transaction structure, consideration, conditions precedent, regulatory approvals, timetable and whether completion has actually occurred.",
        "Board & governance": "Verify appointee role, effective date, committee responsibilities, tenure and whether the notice describes an appointment, resignation or nomination.",
        "Material developments": "Separate confirmed event from management expectation; identify stated financial exposure, operational impact, legal status, conditions and next required disclosure.",
        "Ownership & control disclosures": "Check reporting threshold, before/after holdings, transaction date, beneficial versus registered ownership and whether a change of control is actually disclosed.",
        "Insider transactions": "Verify reporting person, transaction type, date, quantity, price and whether the filing records a completed trade or intended transaction.",
        "Foreign issuer disclosures": "Confirm issuer identity, home jurisdiction, reporting framework, filing date and whether the source is the issuer or an official filing repository.",
        "Regulatory & other": "Identify regulator or authority, operative requirement, affected entity, effective date, response deadline and any appeal or approval conditions."
    }
    lines = [
        "# ORACLE FINANCE",
        "## GLOBAL MARKET INTELLIGENCE | MID-WEEK CORPORATE INTELLIGENCE",
        f"**Reporting window:** {period}",
        "**Coverage:** NGX · United States · China; other markets only where explicitly present in the captured global feed.",
        "",
        "## 1. Executive intelligence assessment",
        f"The monitored global feed captured **{len(selected)} dated disclosures** in this three-day window. Priority distribution: **P1 {priorities['P1']} · P2 {priorities['P2']} · P3 {priorities['P3']} · P4 {priorities['P4']}**.",
        "These are monitored-feed counts, not a census of all exchange announcements and not a measure of market performance.",
        "",
        "## 2. Market activity and coverage"
    ]
    active = [(m, n) for m, n in counts.items() if n]
    lines.extend([f"- **{m}:** {n} disclosure(s)" for m, n in active] or ["- No dated disclosures were captured in the monitored feed during this window."])
    other_markets = sorted({x["market"] for x in selected if x["market"] not in MARKETS})
    if other_markets:
        lines.append("- **Other feed labels:** " + ", ".join(other_markets) + ".")
    lines.extend([
        "",
        "Coverage qualification: the report can analyse only items present in the global filings feed and dated inside this reporting window. Feed silence must not be interpreted as proof that an exchange or issuer made no announcement.",
        "",
        "## 3. Priority corporate developments"
    ])
    if priority:
        for item in priority:
            lines.append(disclosure_line(item, include_description=True))
            lens = checks.get(item["category"], "Verify the event, status, dates, financial exposure and conditions against the original filing.")
            lines.append("  - **Investor verification:** " + lens)
    else:
        lines.append("- No P1/P2 disclosures were identified in the captured feed. P3/P4 items remain part of the monitoring record.")
    lines.extend(["", "## 4. Corporate themes and analytical tests"])
    if cats:
        for category, count in cats.items():
            lines.append(f"- **{category} — {count} item(s).** {CATEGORY_GUIDANCE.get(category, 'Review the original filing to establish the event and its implications.')}")
            lines.append("  - **Test:** " + checks.get(category, "Verify the underlying event, its status, effective dates, financial exposure and conditions."))
    else:
        lines.append("- No classified disclosure themes were captured.")
    lines.extend(["", "## 5. Cross-market signals"])
    signals = cross_market_signals(selected)
    lines.extend([f"- **{category}:** captured in {', '.join(markets)}. This identifies a shared disclosure category only; it does not establish correlated returns, common causation or relative attractiveness." for category, markets in signals] or ["- No disclosure category appeared in two or more monitored markets during this window."])
    lines.extend(["", "## 6. Confirmed dates and follow-through"])
    dated = []
    for item in selected:
        for label in event_dates(item, now, now + timedelta(days=30)):
            dated.append((label, item))
    dated.sort(key=lambda pair: (pair[0], PRIORITY_ORDER.get(pair[1]["priority"], 4)))
    if dated:
        for label, item in dated[:20]:
            lines.append(f"- **{label} — {item['market']} ({item['priority']})**: {item['title']}. [Original disclosure]({item['link']})")
    else:
        lines.append("- No explicit future dates within the next 30 days were extracted from captured titles/descriptions. This is not confirmation that no deadlines or events exist; inspect the source documents.")
    lines.extend(["", "## 7. Source provenance and evidence quality"])
    audit = source_audit(selected)
    lines.extend([f"- **{label} ({host}):** {count} item(s) — {status}." for (host, label, status), count in audit] or ["- No source links were available to audit."])
    lines.append("This is a hostname-level check. It does not independently open, authenticate or validate every linked document. The original issuer/exchange filing remains authoritative.")
    lines.extend(["", "## 8. The Oracle perspective"])
    if priority:
        lead = priority[0]
        lines.append(f"The leading captured signal is **{lead['market']} — {lead['title']}** ({lead['category']}). Judge its importance by the disclosed terms, financial exposure, implementation status and conditions—not by the headline alone. The next decisive evidence is any issuer clarification, approval, financial quantification or completion notice.")
    else:
        lines.append("The captured feed contains no P1/P2 signal in this window. The responsible conclusion is limited: no high-priority item was identified in the feed reviewed. That is not a market-wide all-clear.")
    lines.extend([
        "",
        "## 9. What could change the assessment",
        "- A revised filing, issuer clarification or regulator/exchange notice that changes the event's terms or status.",
        "- Verified financial figures, quantified exposure, approvals, conditions precedent or a confirmed completion notice.",
        "- A newly disclosed effective date, qualification date, payment date, deadline or material operational consequence.",
        "",
        "## 10. Editorial and analytical limitations",
        "- This is corporate-disclosure intelligence, not a live market-price, valuation, macroeconomic or portfolio-performance report.",
        "- P1–P4 labels are feed screening priorities; they are not analyst ratings or forecasts.",
        "- No price direction, causal market reaction or investment recommendation is inferred from filing volume.",
        "",
        "**ORACLE FINANCE**",
        "*Beyond the headlines. Into the intelligence.*",
        "**Knowledge, Invest Smarter.**"
    ])
    report = "\n".join(lines)
    headlines = [f"{x['market']}: {clip(x['title'], 135)}" for x in priority[:3]]
    lead_text = "\n".join("• " + x for x in headlines) if headlines else "• No P1/P2 disclosure identified in the captured feed during this window."
    linkedin = "\n".join([
        "ORACLE FINANCE | GLOBAL MARKET INTELLIGENCE",
        "MID-WEEK CORPORATE INTELLIGENCE", "",
        period, "",
        f"Our monitored global feed captured {len(selected)} dated disclosures in the three-day review window. Priority distribution: P1 {priorities['P1']} | P2 {priorities['P2']} | P3 {priorities['P3']} | P4 {priorities['P4']}.",
        "", "THE DEVELOPMENTS TO EXAMINE", lead_text,
        "", "BEYOND THE HEADLINE",
        "The analytical question is not simply what was announced. It is whether the event is proposed or completed, what financial exposure is disclosed, which approvals or conditions remain, and what subsequent evidence could change the assessment.",
        "", "THE ORACLE PERSPECTIVE",
        "Disclosure intelligence is an evidence discipline. Feed counts are not market performance, and a quiet feed is not proof of a quiet market. Original issuer and exchange documents remain the controlling source.",
        "", "Beyond the headlines. Into the intelligence.",
        "Knowledge, Invest Smarter.", "",
        "#OracleFinance #GlobalMarkets #NGX #USMarkets #ChinaMarkets #CorporateIntelligence #MarketDisclosure #InvestorEducation"
    ])
    xpost = clip(
        f"ORACLE FINANCE | MID-WEEK INTELLIGENCE\n{len(selected)} dated disclosures captured: P1 {priorities['P1']} | P2 {priorities['P2']}. "
        + ("Lead: " + headlines[0] + ". " if headlines else "No P1/P2 signal in the captured feed. ")
        + "Verify terms, conditions and status in original filings. Feed activity is not price direction. #OracleFinance", 275
    )
    whatsapp = "\n".join([
        "*ORACLE FINANCE | MID-WEEK GLOBAL INTELLIGENCE*",
        period, "",
        f"*Feed snapshot:* {len(selected)} dated disclosures | P1 {priorities['P1']} | P2 {priorities['P2']} | P3 {priorities['P3']} | P4 {priorities['P4']}.",
        "", "*Priority developments*", lead_text,
        "", "*The Oracle perspective*",
        "Assess disclosed terms, financial exposure, conditions and implementation status. Look for subsequent clarifications or completion notices. Feed activity does not establish share-price direction.",
        "", "Beyond the headlines. Into the intelligence.", "*Knowledge, Invest Smarter.*"
    ])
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
    edition_version = "editorial-v6" if edition in ("recap", "prep") else "editorial-v5"
    key = f"{edition}:{now.date().isoformat()}:{edition_version}"
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if state.get("last_sent") == key and os.environ.get("ALLOW_WEEKLY_RESEND") != "1":
        print(f"TELEGRAM DELIVERY SKIPPED: {key} was already delivered. Set ALLOW_WEEKLY_RESEND=1 only for an intentional resend.")
        return
    items = load_items()
    if edition == "recap":
        report, linkedin, xpost, whatsapp, selected, counts = build_recap(items, now)
        label = "WEEKLY INTELLIGENCE REVIEW"
    elif edition == "prep":
        report, linkedin, xpost, whatsapp, selected, counts = build_prep(items, now)
        label = "WEEK-AHEAD INTELLIGENCE OUTLOOK"
    else:
        report, linkedin, xpost, whatsapp, selected, counts = build_midweek(items, now)
        label = "MID-WEEK GLOBAL INTELLIGENCE BRIEF"
    OUTDIR.mkdir(parents=True, exist_ok=True)
    filename = OUTDIR / f"{now.date().isoformat()}-{edition}.md"
    complete = report + "\n\n---\n\n## LinkedIn editorial draft\n\n" + linkedin + "\n\n## X editorial draft\n\n" + xpost + "\n\n## WhatsApp editorial draft\n\n" + whatsapp
    filename.write_text(complete + "\n", encoding="utf-8")
    telegram_text = (\n        "ORACLE FINANCE | FINANCIAL INTELLIGENCE\\n"\n        "EDITORIAL EDITION\\n\\n"\n        + linkedin.strip()\n    )
    send_telegram(telegram_text)
    state["last_sent"] = key
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    print(f"Delivered {edition} report: {len(selected)} dated disclosures; market counts={json.dumps(counts)}")
    print(f"Saved: {filename}")

if __name__ == "__main__":
    main()
