"""
ir_scraper.py — Global investor-relations acquisition (non-US listed companies)
================================================================================
Two mechanisms:

1. CURATED REGISTRY — a hand-verified list of investor-relations /
   annual-report index pages across exchanges (NSE, BSE, LSE, ASX, TSE,
   Euronext...). Curation is the honest, reproducible way to guarantee
   the diversity quotas (countries, currencies, standards); a blind
   crawler cannot verify listing status or report type. Extend the
   registry to grow the corpus — each entry is one line.

2. GENERIC DISCOVERER — given any IR index page, finds candidate annual
   report PDF links (anchors whose text/href mention annual/integrated
   report + a year), so new companies can be added with just a URL.

Politeness: custom User-Agent, per-domain delay, retry with backoff.
"""

import os
import re
import time
from urllib.parse import urljoin, urlparse

import requests

HEADERS = {"User-Agent":
           "Mozilla/5.0 (academic research; contact jayendra@asiainc500.com)"}
DELAY = 1.5   # seconds between requests to the same domain

# exchange, country, currency, reporting standard, IR/annual-report index page
REGISTRY = [
    {"company": "Infosys", "exchange": "NSE", "country": "India",
     "currency": "INR", "standard": "Ind-AS",
     "index": "https://www.infosys.com/investors/reports-filings/annual-report.html"},
    {"company": "Tata Consultancy Services", "exchange": "NSE",
     "country": "India", "currency": "INR", "standard": "Ind-AS",
     "index": "https://www.tcs.com/investor-relations"},
    {"company": "Reliance Industries", "exchange": "BSE", "country": "India",
     "currency": "INR", "standard": "Ind-AS",
     "index": "https://www.ril.com/investors/financial-reporting"},
    {"company": "HDFC Bank", "exchange": "NSE", "country": "India",
     "currency": "INR", "standard": "Ind-AS",
     "index": "https://www.hdfcbank.com/personal/about-us/investor-relations/annual-reports"},
    {"company": "Unilever", "exchange": "LSE", "country": "UK",
     "currency": "GBP", "standard": "IFRS",
     "index": "https://www.unilever.com/investors/annual-report-and-accounts/"},
    {"company": "Shell", "exchange": "LSE", "country": "UK",
     "currency": "USD", "standard": "IFRS",
     "index": "https://www.shell.com/investors/results-and-reporting/annual-reports.html"},
    {"company": "BHP", "exchange": "ASX", "country": "Australia",
     "currency": "USD", "standard": "IFRS",
     "index": "https://www.bhp.com/investors/annual-reporting"},
    {"company": "Commonwealth Bank", "exchange": "ASX", "country": "Australia",
     "currency": "AUD", "standard": "IFRS",
     "index": "https://www.commbank.com.au/about-us/investors/annual-reports.html"},
    {"company": "Toyota", "exchange": "TSE", "country": "Japan",
     "currency": "JPY", "standard": "IFRS",
     "index": "https://global.toyota/en/ir/library/annual/"},
    {"company": "SAP", "exchange": "XETRA", "country": "Germany",
     "currency": "EUR", "standard": "IFRS",
     "index": "https://www.sap.com/investors/en/reports.html"},
    {"company": "Nestle", "exchange": "SIX", "country": "Switzerland",
     "currency": "CHF", "standard": "IFRS",
     "index": "https://www.nestle.com/investors/publications"},
    {"company": "Samsung Electronics", "exchange": "KRX",
     "country": "South Korea", "currency": "KRW", "standard": "K-IFRS",
     "index": "https://www.samsung.com/global/ir/reports-disclosures/annual-reports/"},
]

_last_hit = {}


def _polite_get(url, retries=3):
    dom = urlparse(url).netloc
    since = time.time() - _last_hit.get(dom, 0)
    if since < DELAY:
        time.sleep(DELAY - since)
    for attempt in range(retries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=90)
            _last_hit[dom] = time.time()
            if r.status_code == 200:
                return r
            time.sleep(2 ** attempt)
        except requests.RequestException:
            if attempt == retries - 1:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError(f"failed after {retries} tries: {url}")


PDF_LINK = re.compile(r'href=["\']([^"\']+\.pdf[^"\']*)["\']', re.I)
YEARISH = re.compile(r"20(1[5-9]|2[0-9])")
ANNUALISH = re.compile(r"annual|integrated|10-k|ar[-_ ]?20", re.I)


def discover_pdfs(index_url, max_links=6):
    """Find candidate annual-report PDF links on an IR index page."""
    html = _polite_get(index_url).text
    seen, out = set(), []
    for m in PDF_LINK.finditer(html):
        href = urljoin(index_url, m.group(1))
        if href in seen:
            continue
        seen.add(href)
        blob = href.lower()
        if ANNUALISH.search(blob) and YEARISH.search(blob):
            ym = YEARISH.search(blob)
            out.append({"url": href,
                        "fiscal_year": int("20" + ym.group(1))})
        if len(out) >= max_links:
            break
    return out


def acquire(dest_dir, registry=None, per_company=3, log=print):
    """Download annual reports for every registry entry. Returns metadata
    rows compatible with the SEC manifest."""
    os.makedirs(dest_dir, exist_ok=True)
    registry = registry or REGISTRY
    manifest = []
    for entry in registry:
        log(f"  {entry['company']} ({entry['exchange']}, {entry['country']})")
        try:
            pdfs = discover_pdfs(entry["index"])[:per_company]
        except Exception as e:
            log(f"    [skip] index fetch failed: {e}")
            continue
        if not pdfs:
            log("    [warn] no annual-report PDFs discovered on index page")
        for p in pdfs:
            safe = re.sub(r"[^\w.\-]", "_",
                          os.path.basename(urlparse(p["url"]).path))[:80]
            fname = f"IR_{entry['company'].replace(' ', '')}_{p['fiscal_year']}_{safe}"
            path = os.path.join(dest_dir, fname)
            try:
                if not os.path.exists(path):
                    r = _polite_get(p["url"])
                    with open(path, "wb") as f:
                        f.write(r.content)
                manifest.append({
                    "local_path": path, "company": entry["company"],
                    "ticker": entry["company"][:6].upper(),
                    "source": entry["exchange"], "form": "Annual Report",
                    "fiscal_year": p["fiscal_year"],
                    "country": entry["country"],
                    "currency_hint": entry["currency"],
                    "standard": entry["standard"],
                    "industry": "", "url": p["url"],
                    "download_status": "downloaded"})
                log(f"    [ok] {fname[:70]}")
            except Exception as e:
                log(f"    [fail] {p['url'][:60]}: {e}")
    return manifest
