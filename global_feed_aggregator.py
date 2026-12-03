#!/usr/bin/env python3
"""Merge Oracle Finance US, China and NGX RSS feeds into one sorted global feed."""
from pathlib import Path
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
import html
import re

BASE=Path(__file__).resolve().parent
DOCS=BASE/"docs"
SOURCES=[
 ("US","oracle-us-filings.xml"),
 ("China","oracle-china-filings.xml"),
 ("Nigeria / NGX","oracle-ngx-filings.xml"),
]
OUT=DOCS/"oracle-global-filings.xml"

# Rules use only source-feed titles and descriptions. Specific event patterns
# take precedence over broad filing vocabulary to reduce false positives.
# CNINFO titles are commonly Chinese-only; NGX descriptions may be broad labels.
PRIORITY_RULES = [
    ("Material developments", [
        r"\b(share unlock|lock-up expiration|lockup expiration|unlocking of shares|shares becoming tradable)\b",
        r"解除限售|限售股上市流通|股份解禁|股票解禁|解禁|首次公开发行前已发行[^。；]*上市流通|上市流通提示性公告",
    ]),
]

CLASSIFICATION_RULES = [
    ("Dividends & corporate actions", [
        r"\b(dividend|cash dividend|distribution|bonus issue|share split|buyback|share repurchase|repurchase of shares|payment date|book closure)\b",
        r"分红|派息|利润分配|现金分红|股息|送股|转增|除权除息|股权登记日|回购股份|股份回购|回购股票|回购",
    ]),
    ("Mergers & acquisitions", [
        r"\b(merger|acquisition|takeover|scheme of arrangement|business combination|asset purchase|disposal)\b",
        r"重大资产重组|资产重组|重组报告书|并购|收购|购买资产|资产出售|吸收合并|合并",
    ]),
    ("Capital raising & offers", [
        r"\b(rights issue|public offer|private placement|prospectus|capital raise|fundraising|bond issuance|convertible bond|notes offering|coupon rate|completion of (the )?(series [0-9]+ )?offer|successful completion of (the )?(series [0-9]+ )?offer|series [0-9]+ offer)\b",
        r"配股|配售|公开发行|非公开发行|定向发行|定向增发|增发|募集资金|募资|可转换公司债券|可转债|公司债券|债券发行|债券|票面利率|发行股份",
    ]),
    ("Board & governance", [
        r"\b(appointment|resignation|director|board|chairman|company secretary|agm|egm|annual general meeting|extraordinary general meeting)\b",
        r"董事会|监事会|股东大会|股东会|董事|监事|高级管理人员|任职|聘任|选举|辞职|解聘|换届|股东会决议",
    ]),
    ("Financial results", [
        r"\b(financial results|audited|unaudited|quarterly results|annual results|earnings|revenue|profit|loss|annual report|interim report|financial statements)\b",
        r"年度报告|年报|半年度报告|半年报|季度报告|季报|一季报|三季报|财务报告|财务报表|业绩预告|业绩快报|经营业绩",
    ]),
    ("Material developments", [
        r"\b(material information|litigation|court|sanction|suspension|default|insolvency|regulatory inquiry|guarantee)\b",
        r"诉讼|仲裁|法院|处罚|监管措施|问询函|关注函|立案调查|风险警示|暂停上市|终止上市|违约|破产|担保|重大事项",
    ]),
]

def classify(title, description):
    raw_title = str(title or "")
    text = (raw_title + " " + str(description or "")).lower()

    # SEC filing forms are useful classification signals when RSS titles
    # contain little subject detail. Specific event text takes precedence.
    form_match = re.search(
        r"(?<![A-Z0-9])(10-K|10-Q|20-F|40-F|S-1|S-3|S-4|F-1|F-3|DEF\s*14A|DEFA14A|8-K|6-K|SC\s*13D|SC\s*13G|13D|13G)(?![A-Z0-9])",
        raw_title,
        re.I,
    )
    form = re.sub(r"\s+", "", form_match.group(1)).upper() if form_match else ""

    # SEC ownership filings use numeric form labels in the pipe-delimited
    # accession title (for example: TICKER | 4 | 4 - COMPANY).
    numeric_form_match = re.search(r"\|\s*(3|4|5)\s*\|", raw_title)
    numeric_form = numeric_form_match.group(1) if numeric_form_match else ""

    for label, patterns in PRIORITY_RULES:
        if any(re.search(pattern, text, re.I) for pattern in patterns):
            return label

    if form in {"10-K", "10-Q", "20-F", "40-F"}:
        return "Financial results"
    if form in {"S-1", "S-3", "S-4", "F-1", "F-3"}:
        return "Capital raising & offers"
    if form in {"DEF14A", "DEFA14A"}:
        return "Board & governance"
    if form == "8-K":
        return "Material developments"
    if form == "6-K":
        return "Foreign issuer disclosures"
    if form in {"SC13D", "SC13G", "13D", "13G"}:
        return "Ownership & control disclosures"
    if numeric_form in {"3", "4", "5"}:
        return "Insider transactions"

    for label, patterns in CLASSIFICATION_RULES:
        if any(re.search(pattern, text, re.I) for pattern in patterns):
            return label
    return "Regulatory & other"

def priority_for(classification):
    if classification in {"Dividends & corporate actions", "Material developments", "Mergers & acquisitions"}:
        return ("P1", "High impact")
    if classification in {"Financial results", "Capital raising & offers"}:
        return ("P2", "Significant")
    if classification in {"Insider transactions", "Board & governance", "Ownership & control disclosures", "Foreign issuer disclosures"}:
        return ("P3", "Monitoring")
    return ("P4", "Routine")

def read_items(market, filename):
 path=DOCS/filename
 if not path.exists():
  print(f"Missing source feed: {filename}; skipping")
  return []
 try: root=ET.fromstring(path.read_text(encoding="utf-8"))
 except (ET.ParseError,OSError) as e:
  print(f"Invalid source feed {filename}: {e}; skipping")
  return []
 out=[]
 for node in root.findall("./channel/item"):
  title=(node.findtext("title") or "").strip()
  link=(node.findtext("link") or "").strip()
  date=(node.findtext("pubDate") or "").strip()
  desc=(node.findtext("description") or "").strip()
  if not title or not link: continue
  classification=classify(title, desc)
  priority,priority_label=priority_for(classification)
  out.append({"market":market,"title":title,"link":link,"date":date,"desc":desc,"classification":classification,"priority":priority,"priority_label":priority_label})
 return out

def date_key(item):
 try:
  dt=parsedate_to_datetime(item.get("date",""))
  if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
  return dt.timestamp()
 except (TypeError,ValueError,OverflowError):
  return 0

items=[]
for market,filename in SOURCES: items.extend(read_items(market,filename))
unique=[]; links=set()
for item in items:
 if item["link"] in links: continue
 links.add(item["link"]); unique.append(item)
unique.sort(key=date_key, reverse=True)
unique=unique[:1000]

def escape(v): return html.escape(str(v or ""), quote=True)
lines=['<?xml version="1.0" encoding="UTF-8"?>','<rss version="2.0"><channel>',
'<title>Oracle Finance — Global Filings Intelligence</title>',
'<link>https://github.com/OracleNGX/oracle-finance-us-filing-monitor</link>',
'<description>Unified corporate filings stream from US SEC, China CNINFO and Nigeria NGX monitored by Oracle Finance.</description>',
f'<lastBuildDate>{escape(datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000"))}</lastBuildDate>']
for item in unique:
 lines.append('<item>')
 lines.append(f'<title>[{escape(item["market"])}] {escape(item["title"])}</title>')
 lines.append(f'<link>{escape(item["link"])}</link>')
 lines.append(f'<description>{escape(item["desc"])}</description>')
 if item["date"]: lines.append(f'<pubDate>{escape(item["date"])}</pubDate>')
 lines.append(f'<category>{escape(item["market"])}</category>')
 lines.append(f'<classification>{escape(item["classification"])}</classification>')
 lines.append(f'<priority>{escape(item["priority"])}</priority>')
 lines.append(f'<priorityLabel>{escape(item["priority_label"])}</priorityLabel>')
 lines.append('</item>')
lines.extend(['</channel></rss>'])
OUT.write_text("\n".join(lines)+"\n",encoding="utf-8")
print(f"Global feed built: {len(unique)} unique items from {len(items)} source items, sorted newest first.")
print(f"Output: {OUT}")
