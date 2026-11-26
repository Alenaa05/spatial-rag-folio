"""
test_data_pipeline.py — unit tests for acquisition/validation/build stages
===========================================================================
Fixtures (small generated files) are used ONLY here, as the requirements
permit for unit testing. Network functions are tested against recorded
API shapes (no live calls), so the suite runs offline.

Run: python -m pytest test_data_pipeline.py -v
"""

import json
import os
import sys
from unittest import mock

import pytest

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from data_pipeline import sec_edgar, ir_scraper  # noqa: E402
from data_pipeline.validate_build import (DocumentValidator, Deduplicator,
                                          build_dataset, diversity_report,
                                          QUOTAS)  # noqa: E402


# ------------------------- fixture builders -------------------------
def make_valid_pdf(path, pages=2, text="Balance Sheet Risk Factors "
                                       "Revenue Rs. 12,450 crore FY2024"):
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, PageBreak
    from reportlab.lib.styles import getSampleStyleSheet
    s = getSampleStyleSheet()
    story = []
    for i in range(pages):
        story.append(Paragraph(text + f" page {i}", s["BodyText"]))
        if i < pages - 1:
            story.append(PageBreak())
    SimpleDocTemplate(str(path), pagesize=A4).build(story)


# ------------------------- SEC module (offline) -------------------------
def test_sec_archive_url_shape():
    url = sec_edgar.ARCHIVE_URL.format(cik=320193,
                                       accession="000032019323000106",
                                       doc="aapl-20230930.htm")
    assert url == ("https://www.sec.gov/Archives/edgar/data/320193/"
                   "000032019323000106/aapl-20230930.htm")

def test_sec_discover_parses_ticker_json():
    fake = {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
            "1": {"cik_str": 789019, "ticker": "MSFT",
                  "title": "Microsoft Corp"}}
    with mock.patch.object(sec_edgar, "_get") as g:
        g.return_value.json.return_value = fake
        out = sec_edgar.discover_companies(limit=2)
    assert out[0]["ticker"] == "AAPL" and out[1]["cik"] == 789019

def test_sec_list_filings_filters_forms_and_years():
    fake_sub = {"sic": "7372",
                "addresses": {"business":
                              {"stateOrCountryDescription": "CA"}},
                "filings": {"recent": {
                    "form": ["10-K", "4", "10-Q", "10-K"],
                    "accessionNumber": ["0001-23-1", "0001-23-2",
                                       "0001-23-3", "0001-18-4"],
                    "primaryDocument": ["a.htm", "b.htm", "c.htm", "d.htm"],
                    "filingDate": ["2023-10-01", "2023-09-01",
                                   "2023-06-01", "2018-10-01"],
                    "reportDate": ["2023-09-30", "", "2023-06-30",
                                   "2018-09-30"]}}}
    with mock.patch.object(sec_edgar, "_get") as g:
        g.return_value.json.return_value = fake_sub
        out = sec_edgar.list_filings(1, forms=("10-K", "10-Q"),
                                     per_form=2, min_year=2019)
    forms = [f["form"] for f in out]
    assert forms == ["10-K", "10-Q"]          # form '4' and 2018 excluded
    assert out[0]["industry"] == "Software/Services"

def test_sec_downloader_writes_file_and_caches(tmp_path):
    filing = {"cik": 1, "form": "10-K", "accession": "abc",
              "document": "x.htm", "fiscal_year": 2023,
              "url": "https://example/x.htm"}
    with mock.patch.object(sec_edgar, "_get") as g:
        g.return_value.content = b"<html>filing body</html>"
        p1, s1 = sec_edgar.download_filing(filing, str(tmp_path))
        p2, s2 = sec_edgar.download_filing(filing, str(tmp_path))
    assert s1 == "downloaded" and s2 == "cached" and p1 == p2
    assert open(p1, "rb").read().startswith(b"<html>")


# ------------------------- IR module (offline) -------------------------
def test_ir_pdf_discovery_filters_annual_links():
    html = ('<a href="/docs/annual-report-2023.pdf">AR</a>'
            '<a href="/docs/logo.pdf">logo</a>'
            '<a href="/docs/integrated-report-2022.pdf">IR22</a>'
            '<a href="/docs/random.pdf?x=1">rnd</a>')
    with mock.patch.object(ir_scraper, "_polite_get") as g:
        g.return_value.text = html
        out = ir_scraper.discover_pdfs("https://co.example/ir")
    urls = [o["url"] for o in out]
    assert any("annual-report-2023" in u for u in urls)
    assert any("integrated-report-2022" in u for u in urls)
    assert all("logo" not in u and "random" not in u for u in urls)
    years = {o["fiscal_year"] for o in out}
    assert years == {2023, 2022}

def test_ir_registry_has_required_diversity_axes():
    countries = {e["country"] for e in ir_scraper.REGISTRY}
    currencies = {e["currency"] for e in ir_scraper.REGISTRY}
    standards = {e["standard"] for e in ir_scraper.REGISTRY}
    assert len(countries) >= 5
    assert len(currencies) >= 5
    assert len(standards) >= 2


# ------------------------- Validator -------------------------
def test_validator_accepts_valid_pdf(tmp_path):
    p = tmp_path / "good.pdf"
    make_valid_pdf(p)
    ok, rec = DocumentValidator().validate(str(p))
    assert ok
    assert rec["pages"] == 2
    assert rec["has_financial_statements"] and rec["has_risk_factors"]
    assert rec["currency"] == "INR"
    assert rec["fiscal_year"] == 2024
    assert rec["needs_ocr"] is False

def test_validator_rejects_empty_file(tmp_path):
    p = tmp_path / "empty.pdf"; p.write_bytes(b"")
    ok, rec = DocumentValidator().validate(str(p))
    assert not ok and rec["reject_reason"] == "empty file"

def test_validator_rejects_corrupted_pdf(tmp_path):
    p = tmp_path / "corrupt.pdf"; p.write_bytes(b"%PDF-1.4 garbage\x00")
    ok, rec = DocumentValidator().validate(str(p))
    assert not ok and "corrupted" in rec["reject_reason"]

def test_validator_rejects_unsupported_format(tmp_path):
    p = tmp_path / "report.docx"; p.write_bytes(b"PK\x03\x04 something")
    ok, rec = DocumentValidator().validate(str(p))
    assert not ok and "unsupported" in rec["reject_reason"]

def test_validator_accepts_sec_html(tmp_path):
    p = tmp_path / "filing.htm"
    p.write_text("<html><body>" + "Income Statement Risk Factors "
                 "USD $ fiscal year 2023 " * 60 + "</body></html>")
    ok, rec = DocumentValidator().validate(str(p))
    assert ok and rec["has_financial_statements"]
    assert rec["currency"] == "USD" and rec["fiscal_year"] == 2023

def test_validator_flags_scanned_pdf_for_ocr(tmp_path):
    """An image-only (no-text) PDF must be ACCEPTED but flagged needs_ocr."""
    from reportlab.pdfgen import canvas
    p = tmp_path / "scan.pdf"
    c = canvas.Canvas(str(p))
    c.rect(50, 50, 400, 600, fill=1)   # a page with only a drawn shape
    c.showPage(); c.save()
    ok, rec = DocumentValidator().validate(str(p))
    assert ok and rec["needs_ocr"] is True


# ------------------------- Dedup -------------------------
def test_dedup_exact_and_logical(tmp_path):
    a = tmp_path / "a.pdf"; make_valid_pdf(a)
    b = tmp_path / "b.pdf"; b.write_bytes(a.read_bytes())   # exact copy
    c = tmp_path / "c.pdf"; make_valid_pdf(c, text="different content "
                                                   "Balance Sheet 2024")
    d = Deduplicator()
    dup, _ = d.check(str(a), "Infosys", 2024, "Annual Report")
    assert not dup
    dup, why = d.check(str(b), "SomeoneElse", 2020, "10-K")
    assert dup and "exact duplicate" in why
    dup, why = d.check(str(c), "Infosys", 2024, "Annual Report")
    assert dup and "logical duplicate" in why


# ------------------------- Build + diversity -------------------------
def test_build_dataset_end_to_end(tmp_path):
    raw_dir = tmp_path / "raw"; raw_dir.mkdir()
    files = []
    specs = [("InfyAR.pdf", "Infosys", "India", 2024, "Annual Report"),
             ("TcsAR.pdf", "TCS", "India", 2023, "Annual Report"),
             ("Apple10K.htm", "Apple", "US", 2023, "10-K")]
    for fname, comp, ctry, yr, form in specs:
        p = raw_dir / fname
        if fname.endswith(".pdf"):
            make_valid_pdf(p, text=f"Balance Sheet Risk Factors {comp} "
                                    f"fiscal year {yr} Rs. crore")
        else:
            p.write_text("<html>" + f"Income Statement Risk Factors USD "
                         f"fiscal year {yr} " * 60 + "</html>")
        files.append({"local_path": str(p), "company": comp, "ticker": comp,
                      "source": "SEC" if form == "10-K" else "NSE",
                      "form": form, "fiscal_year": yr, "industry": "Tech",
                      "country": ctry, "url": "https://x/" + fname})
    # add one corrupt + one duplicate
    bad = raw_dir / "bad.pdf"; bad.write_bytes(b"%PDF corrupt")
    files.append({"local_path": str(bad), "company": "Bad", "form": "AR",
                  "fiscal_year": 2024, "country": "US", "industry": "",
                  "source": "NSE", "ticker": "BAD", "url": ""})
    dup = raw_dir / "InfyAR_copy.pdf"
    dup.write_bytes((raw_dir / "InfyAR.pdf").read_bytes())
    files.append({"local_path": str(dup), "company": "Infosys",
                  "form": "Annual Report", "fiscal_year": 2024,
                  "country": "India", "industry": "Tech", "source": "NSE",
                  "ticker": "INFY", "url": ""})

    accepted, rejected = build_dataset(files, str(tmp_path / "acc"),
                                       str(tmp_path / "out"),
                                       log=lambda *a: None)
    assert len(accepted) == 3
    assert len(rejected) == 2
    reasons = " ".join(r["reject_reason"] for r in rejected)
    assert "corrupted" in reasons and "duplicate" in reasons
    manifest = (tmp_path / "out" / "dataset_manifest.jsonl").read_text()
    assert manifest.count("\n") == 3

    rep = diversity_report(accepted)
    assert rep["n_reports"] == 3 and rep["n_companies"] == 3
    assert rep["n_countries"] == 2
    # quotas honestly FAIL on a 3-doc fixture corpus:
    assert rep["quota_status"]["reports"]["status"] == "FAIL"
    assert rep["quota_status"]["reports"]["required"] == QUOTAS["reports"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
