#!/usr/bin/env python3
"""Send Telegram alerts for newly added items in the unified Oracle Finance RSS."""
import os, json, html, time, urllib.request, urllib.parse, urllib.error, xml.etree.ElementTree as ET
from pathlib import Path

BASE=Path(__file__).resolve().parent
FEED=BASE/"docs/oracle-global-filings.xml"
STATE=BASE/"docs/telegram-alert-state.json"
token="".join(os.environ.get("TELEGRAM_BOT_TOKEN","").split())
chat="".join(os.environ.get("TELEGRAM_CHAT_ID","").split())
if not token or not chat:
    raise SystemExit("Telegram secrets are missing.")
if not FEED.exists():
    raise SystemExit("Global RSS feed does not exist.")

root=ET.parse(FEED).getroot()
items=[]
for node in root.findall("./channel/item"):
    title=(node.findtext("title") or "").strip()
    link=(node.findtext("link") or "").strip()
    date=(node.findtext("pubDate") or "").strip()
    classification=(node.findtext("classification") or "Regulatory & other").strip()
    priority=(node.findtext("priority") or "P4").strip()
    priority_label=(node.findtext("priorityLabel") or "Routine").strip()
    market=(node.findtext("category") or "Other market").strip()
    if title and link: items.append({"title":title,"link":link,"date":date,"classification":classification,"priority":priority,"priority_label":priority_label,"market":market})
items=items[:1000]
ids=[x["link"] for x in items]

def send_telegram_message(data):
    url="https://api.telegram.org/bot"+token+"/sendMessage"
    retry_delays=(2,4,8)
    for attempt in range(len(retry_delays)+1):
        req=urllib.request.Request(url,data=data)
        try:
            with urllib.request.urlopen(req,timeout=30) as response:
                result=json.loads(response.read().decode())
            if not result.get("ok"):
                raise RuntimeError("Telegram API rejected a message.")
            return result
        except urllib.error.HTTPError as e:
            if e.code not in (429,500,502,503,504) or attempt==len(retry_delays):
                raise
            delay=retry_delays[attempt]
            print(f"Telegram returned HTTP {e.code}; retrying in {delay}s (attempt {attempt+2}/4).")
        except (urllib.error.URLError,TimeoutError,ConnectionError) as e:
            if attempt==len(retry_delays):
                raise
            delay=retry_delays[attempt]
            print(f"Telegram connection failed: {e}; retrying in {delay}s (attempt {attempt+2}/4).")
        time.sleep(delay)

if not STATE.exists():
    STATE.write_text(json.dumps(ids,indent=2)+"\n",encoding="utf-8")
    print(f"Baseline initialized with {len(ids)} feed items; no Telegram alert sent.")
    raise SystemExit(0)

try:
    prior=json.loads(STATE.read_text(encoding="utf-8"))
    if not isinstance(prior,list): raise ValueError("State file is not a list")
except (OSError,json.JSONDecodeError,ValueError) as e:
    raise SystemExit(f"Alert state file is unreadable; stopping to prevent duplicate alerts: {e}")
previous=set(prior)
new=[x for x in items if x["link"] not in previous]
# The feed is newest-first; stable sorting moves higher-impact tiers ahead of routine items.
priority_rank={"P1":1,"P2":2,"P3":3,"P4":4}
new.sort(key=lambda x: priority_rank.get(x["priority"], 4))
# Limit each run, but do not mark undelivered items as sent; they remain eligible next cycle.
batch=new[:15]
delivered=[]
for item in reversed(batch):
    market_headers={"US":("🇺🇸","U.S. MARKET"),"China":("🇨🇳","CHINA MARKET"),"Nigeria / NGX":("🇳🇬","NGX MARKET")}
    market_emoji,market_label=market_headers.get(item["market"],("🌐",item["market"].upper()+" MARKET"))
    msg=market_emoji+" <b>Oracle Finance — "+html.escape(market_label)+" ALERT</b>\n\n🚦 <b>Priority:</b> "+html.escape(item["priority"]+" — "+item["priority_label"])+"\n🏷 <b>Category:</b> "+html.escape(item["classification"])+"\n\n"+html.escape(item["title"])
    if item["date"]: msg+="\n\n🗓 "+html.escape(item["date"])
    msg+="\n\n<a href='"+html.escape(item["link"],quote=True)+"'>View filing</a>"
    data=urllib.parse.urlencode({"chat_id":chat,"text":msg,"parse_mode":"HTML","disable_web_page_preview":"true"}).encode()
    send_telegram_message(data)
    delivered.append(item["link"])
    # Persist after each successful send, so a failure midway won't resend delivered items.
    updated=list(previous.union(delivered))
    STATE.write_text(json.dumps(updated[-5000:],indent=2)+"\n",encoding="utf-8")
if delivered:
    delivered_set=set(delivered)
    delivered_by_market={}
    queued_by_market={}
    for item in new:
        target=delivered_by_market if item["link"] in delivered_set else queued_by_market
        target[item["market"]]=target.get(item["market"],0)+1
    print(f"Sent {len(delivered)} Telegram alert(s). {len(new)-len(delivered)} remain queued if still in the feed.")
    print("Delivered by market: "+json.dumps(delivered_by_market,ensure_ascii=False,sort_keys=True))
    if queued_by_market:
        print("Still queued by market: "+json.dumps(queued_by_market,ensure_ascii=False,sort_keys=True))
else:
    print("No new filing items to alert.")
