import re
from pathlib import Path
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

URL = "https://ngxwebsite-dc69c46e9b-hxcxhmabe6aubmg9.a03.azurefd.net/exchange/data/corporate-disclosures/"
s = requests.Session()
s.headers.update({"User-Agent":"Mozilla/5.0 (compatible; OracleFinanceNGXDiagnostics/2.0; +mailto:officialoraclefinance@gmail.com)"})
out = []
def add(label, value):
    out.append("\n--- " + label + " ---\n" + str(value)[:12000])

try:
    r = s.get(URL, timeout=40)
    add("PAGE RESPONSE", f"STATUS={r.status_code} FINAL={r.url} TYPE={r.headers.get('content-type')} LENGTH={len(r.text)}")
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    add("TABLE / WPDATATABLE MARKUP", "\n".join(str(x)[:5000] for x in soup.select("table, [id*=wpdatatable], [class*=wpdatatable], [data-wpdatatable_id], [data-wdt]")) or "No matching markup")
    add("INLINE SCRIPTS", "\n".join(x.get_text("\n", strip=True)[:12000] for x in soup.find_all("script") if not x.get("src")) or "No inline scripts")
    patterns = [
        r'.{0,180}(?:admin-ajax\\.php|wp-json|wdt_ajax|wpDataTable|wpdatatable|table_id|tableId|ajax_url|ajaxUrl|dataTable).{0,300}',
        r'https?://[^\\s"\'<>]+',
    ]
    for pat in patterns[:1]:
        matches = re.findall(pat, r.text, re.I)
        add("PAGE SOURCE MATCHES " + pat, "\n".join(matches[:100]) or "No matches")
    add("SCRIPT SOURCES", "\n".join(urljoin(r.url, x.get("src")) for x in soup.find_all("script", src=True)))
    for tag in soup.find_all("script", src=True):
        src = urljoin(r.url, tag["src"])
        if not any(k in src.lower() for k in ("wpdatatable", "datatables", "jquery.data", "ngx-data-widgets", "23615")):
            continue
        try:
            jsr = s.get(src, timeout=25)
            add("SCRIPT " + src, f"STATUS={jsr.status_code} LENGTH={len(jsr.text)}\n" + "\n".join(re.findall(patterns[0], jsr.text, re.I)[:100]))
        except Exception as e:
            add("SCRIPT ERROR " + src, repr(e))
    for endpoint in ("/wp-json/", "/wp-json/wp/v2/pages?slug=corporate-disclosures"):
        try:
            er = s.get(urljoin(r.url, endpoint), timeout=25)
            add("WORDPRESS REST " + endpoint, f"STATUS={er.status_code} TYPE={er.headers.get('content-type')}\n{er.text[:8000]}")
        except Exception as e:
            add("WORDPRESS REST ERROR " + endpoint, repr(e))
except Exception as e:
    add("FATAL ERROR", repr(e))

# Test the exact SharePoint REST endpoint embedded in NGX's official page.
api = "https://doclib.ngxgroup.com/_api/Web/Lists/GetByTitle('XFinancial_News')/items/"
params = {
    "$select": "URL,Modified,Created,CompanyName,CompanySymbol,InternationSecIN,Type_of_Submission",
    "$orderby": "Created desc",
    "$top": "10",
}
try:
    ar = s.get(api, params=params, headers={"Accept": "application/json;odata=verbose"}, timeout=45)
    add("OFFICIAL NGX DISCLOSURE API", f"STATUS={ar.status_code} FINAL={ar.url} TYPE={ar.headers.get('content-type')} LENGTH={len(ar.text)}\\n{ar.text[:30000]}")
except Exception as e:
    add("OFFICIAL NGX DISCLOSURE API ERROR", repr(e))

Path("ngx-source-diagnostic.txt").write_text("\n".join(out), encoding="utf-8")
print("Expanded NGX source diagnostic completed.")
