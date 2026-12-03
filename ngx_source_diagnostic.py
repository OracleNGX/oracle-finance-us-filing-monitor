import re
from pathlib import Path
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

URLS = [
 "https://www.ngxgroup.com/",
 "https://www.ngxgroup.com/exchange/data/corporate-disclosures/",
 "https://ngxwebsite-dc69c46e9b-hxcxhmabe6aubmg9.a03.azurefd.net/exchange/data/corporate-disclosures/",
]
s = requests.Session()
s.headers.update({"User-Agent":"Mozilla/5.0 (compatible; OracleFinanceNGXDiagnostics/1.0; +mailto:officialoraclefinance@gmail.com)"})
out=[]
for url in URLS:
 out.append("\\n===== URL: "+url+" =====")
 try:
  r=s.get(url,timeout=30); out.append(f"STATUS: {r.status_code} FINAL_URL: {r.url} CONTENT_TYPE: {r.headers.get('content-type')}")
  r.raise_for_status()
  soup=BeautifulSoup(r.text,"html.parser")
  out.append("TITLE: "+(soup.title.get_text(" ",strip=True) if soup.title else ""))
  out.append("TEXT: "+soup.get_text(" ",strip=True)[:12000])
  out.append("SCRIPTS:")
  for tag in soup.find_all("script",src=True):
   src=urljoin(r.url,tag["src"]); out.append(src)
   try:
    js=s.get(src,timeout=20).text
    matches=re.findall(r"""["']([^"'\\s]*(?:api|disclos|corporate|filing)[^"'\\s]*)["']""",js,re.I)
    out.extend("  MATCH: "+m[:500] for m in matches[:100])
   except Exception as e: out.append("  SCRIPT_ERROR: "+repr(e))
  out.append("FORMS:")
  for form in soup.find_all("form"):
   out.append(str(form)[:2000])
 except Exception as e: out.append("ERROR: "+repr(e))
Path("ngx-source-diagnostic.txt").write_text("\\n".join(out),encoding="utf-8")
print("Diagnostic completed; report saved.")
