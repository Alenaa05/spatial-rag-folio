"""
STEP 1: DATA GATHERING (100% FREE)
====================================
We need real financial documents that contain MULTIPLE TABLES per page,
because the whole point of the project is: "when many tables sit close
together, normal RAG mixes them up and hallucinates numbers."

Best free sources:
  1. Indian listed companies' Annual Reports (PDF) - Infosys, TCS, HDFC Bank,
     Reliance. All are public and free on the companies' investor pages.
  2. SEC EDGAR (https://www.sec.gov/cgi-bin/browse-edgar) - US 10-K filings.
  3. RBI / SEBI public reports.

HOW TO RUN:
  pip install requests
  python 01_download_data.py

If a link stops working (companies move files), just download 3-5 annual
report PDFs manually from any company's "Investor Relations" page and put
them inside the data/ folder. The rest of the pipeline does not care where
the PDF came from.
"""

import os
import requests

# Folder where all PDFs will be stored
DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "real_reports")
os.makedirs(DATA_DIR, exist_ok=True)

# Public annual-report PDFs (replace/add any you like)
PDF_URLS = {
    "infosys_ar_2024.pdf":
        "https://www.infosys.com/investors/reports-filings/annual-report/annual/documents/infosys-ar-24.pdf",
    "tcs_ar_2024.pdf":
        "https://www.tcs.com/content/dam/tcs/investor-relations/financial-statements/2023-24/ar/annual-report-2023-2024.pdf",
    "wipro_ar_2024.pdf":
        "https://www.wipro.com/content/dam/nexus/en/investor/annual-reports/2023-2024/integrated-annual-report-2023-24.pdf",
    "hcltech_ar_2024.pdf":
        "https://www.hcltech.com/sites/default/files/documents/resources/pdf-landing-page/files/2024/11/13/HCLTech_Annual_Report2023-24.pdf",
    "hdfc_bank_ar_2024.pdf":
        "https://www.hdfc.bank.in/content/dam/hdfcbankpws/in/en/pdf/annual-reports/2023-24/integrated-annual-report-2023-24.pdf",
}

HEADERS = {
    # Some servers block requests without a browser-like User-Agent
    "User-Agent": "Mozilla/5.0 (student project; educational use)"
}


def download(name: str, url: str) -> None:
    """Download one PDF file with basic error handling."""
    path = os.path.join(DATA_DIR, name)
    if os.path.exists(path):
        print(f"[skip] {name} already downloaded")
        return
    print(f"[get ] {name} ...")
    part = path + ".part"
    try:
        r = requests.get(url, headers=HEADERS, timeout=240, stream=True)
        r.raise_for_status()
        with open(part, "wb") as f:
            for chunk in r.iter_content(1024 * 1024):
                if chunk:
                    f.write(chunk)
        with open(part, "rb") as f:
            if f.read(5) != b"%PDF-":
                raise ValueError("server response is not a PDF")
        os.replace(part, path)
        print(f"[ok  ] saved {os.path.getsize(path)/1e6:.1f} MB -> {path}")
    except Exception as e:
        if os.path.exists(part):
            os.remove(part)
        print(f"[fail] {name}: {e}")
        print("       -> download it manually and place it in the data/ folder")


if __name__ == "__main__":
    for fname, url in PDF_URLS.items():
        download(fname, url)
    print("\nDone. PDFs are in:", os.path.abspath(DATA_DIR))
