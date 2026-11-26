"""
sec_edgar.py — SEC EDGAR acquisition (official free JSON APIs, no scraping hacks)
=================================================================================
Company Discovery  : company_tickers.json  (all ~10k registered tickers)
Filing Discovery   : data.sec.gov/submissions/CIK{10-digit}.json
Document Download  : sec.gov/Archives/edgar/data/{cik}/{accession}/{doc}

SEC fair-access rules implemented (mandatory or they will block you):
  * User-Agent header with a real contact email
  * <= 8 requests/second (their limit is 10; we stay under)
  * Retry with exponential backoff on 429/5xx

Forms supported: 10-K, 10-Q, 20-F, 8-K (per the requirements).
Industry comes from the SIC code in the submissions JSON; country from the
business address; fiscal year from the filing/report dates.

Run standalone:
    python -m data_pipeline.sec_edgar --companies 25 --forms 10-K 10-Q --per-form 3
"""

import json
import os
import re
import time

import requests

CONTACT = os.environ.get("SEC_CONTACT", "student-research jayendra@asiainc500.com")
HEADERS = {"User-Agent": CONTACT, "Accept-Encoding": "gzip, deflate"}
RATE_SLEEP = 0.13          # ~7.7 req/s, under SEC's 10/s limit
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:0>10}.json"
ARCHIVE_URL = ("https://www.sec.gov/Archives/edgar/data/"
               "{cik}/{accession}/{doc}")

# SIC major-group -> coarse industry (subset; extend freely)
SIC_INDUSTRY = {
    "10": "Mining", "13": "Oil & Gas", "20": "Food", "28": "Chemicals/Pharma",
    "35": "Industrial Machinery", "36": "Electronics", "37": "Automotive",
    "48": "Telecom", "49": "Utilities", "50": "Wholesale", "53": "Retail",
    "60": "Banking", "62": "Financial Services", "63": "Insurance",
    "73": "Software/Services", "80": "Healthcare", "87": "Engineering/R&D",
}


def _get(url, retries=4):
    """GET with rate limiting and exponential-backoff retry."""
    for attempt in range(retries):
        time.sleep(RATE_SLEEP)
        try:
            r = requests.get(url, headers=HEADERS, timeout=60)
            if r.status_code == 200:
                return r
            if r.status_code in (403, 429) or r.status_code >= 500:
                wait = 2 ** attempt
                print(f"    [retry {attempt+1}] HTTP {r.status_code}, "
                      f"waiting {wait}s: {url[:80]}")
                time.sleep(wait)
                continue
            r.raise_for_status()
        except requests.RequestException as e:
            if attempt == retries - 1:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError(f"gave up after {retries} retries: {url}")


# ---------------------- Company Discovery ----------------------
def discover_companies(limit=50):
    """Return [{cik, ticker, name}] for the first `limit` registrants.
    Order in company_tickers.json is roughly by market prominence, which
    conveniently yields large, well-known filers first."""
    data = _get(TICKERS_URL).json()
    out = []
    for _, row in list(data.items())[:limit]:
        out.append({"cik": int(row["cik_str"]),
                    "ticker": row["ticker"],
                    "name": row["title"]})
    return out


# ---------------------- Filing Discovery ----------------------
def list_filings(cik, forms=("10-K", "10-Q", "20-F", "8-K"),
                 per_form=3, min_year=2019):
    """List recent filings of the requested forms for one company, with
    the metadata needed downstream (industry, country, dates)."""
    sub = _get(SUBMISSIONS_URL.format(cik=cik)).json()
    sic = str(sub.get("sic", ""))[:2]
    industry = SIC_INDUSTRY.get(sic, f"SIC-{sub.get('sic', 'unknown')}")
    country = (sub.get("addresses", {}).get("business", {})
               .get("stateOrCountryDescription", "US")) or "US"
    recent = sub.get("filings", {}).get("recent", {})
    rows = list(zip(recent.get("form", []),
                    recent.get("accessionNumber", []),
                    recent.get("primaryDocument", []),
                    recent.get("filingDate", []),
                    recent.get("reportDate", [])))
    picked, count = [], {f: 0 for f in forms}
    for form, acc, doc, fdate, rdate in rows:
        if form not in forms or count[form] >= per_form or not doc:
            continue
        year = int((rdate or fdate)[:4])
        if year < min_year:
            continue
        picked.append({
            "cik": cik, "form": form, "accession": acc.replace("-", ""),
            "document": doc, "filing_date": fdate, "report_date": rdate,
            "fiscal_year": year, "industry": industry, "country": country,
            "url": ARCHIVE_URL.format(cik=cik,
                                      accession=acc.replace("-", ""),
                                      doc=doc),
        })
        count[form] += 1
    return picked


# ---------------------- Downloader ----------------------
def download_filing(filing, dest_dir):
    os.makedirs(dest_dir, exist_ok=True)
    safe_doc = re.sub(r"[^\w.\-]", "_", filing["document"])
    fname = (f"SEC_{filing['cik']}_{filing['form'].replace('/', '-')}_"
             f"{filing['fiscal_year']}_{safe_doc}")
    path = os.path.join(dest_dir, fname)
    if os.path.exists(path):
        return path, "cached"
    r = _get(filing["url"])
    with open(path, "wb") as f:
        f.write(r.content)
    return path, "downloaded"


def acquire(dest_dir, companies=50, forms=("10-K", "10-Q", "20-F", "8-K"),
            per_form=3, min_year=2019, log=print):
    """Full SEC acquisition: discovery -> listing -> download.
    Returns a list of source-side metadata dicts (one per file)."""
    log(f"Discovering {companies} companies from SEC EDGAR ...")
    comps = discover_companies(limit=companies)
    manifest = []
    for c in comps:
        try:
            filings = list_filings(c["cik"], forms=forms,
                                   per_form=per_form, min_year=min_year)
        except Exception as e:
            log(f"  [skip] {c['ticker']}: filing list failed ({e})")
            continue
        log(f"  {c['ticker']:<8} {c['name'][:40]:<42} {len(filings)} filings")
        for f in filings:
            try:
                path, status = download_filing(f, dest_dir)
                f.update({"local_path": path, "company": c["name"],
                          "ticker": c["ticker"], "source": "SEC",
                          "download_status": status})
                manifest.append(f)
            except Exception as e:
                log(f"    [fail] {f['form']} {f['fiscal_year']}: {e}")
    return manifest


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--companies", type=int, default=50)
    ap.add_argument("--forms", nargs="+",
                    default=["10-K", "10-Q", "20-F", "8-K"])
    ap.add_argument("--per-form", type=int, default=3)
    ap.add_argument("--dest", default=os.path.join(
        os.path.dirname(__file__), "..", "..", "data", "raw"))
    a = ap.parse_args()
    m = acquire(a.dest, companies=a.companies, forms=tuple(a.forms),
                per_form=a.per_form)
    out = os.path.join(a.dest, "_sec_manifest.json")
    with open(out, "w") as f:
        json.dump(m, f, indent=2)
    print(f"\n{len(m)} filings downloaded. Manifest -> {out}")
