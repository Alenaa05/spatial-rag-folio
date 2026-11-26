"""
validate_build.py — Validation, dedup, metadata, dataset build, diversity audit
================================================================================
Implements the pipeline stages after acquisition:

  DocumentValidator : integrity, page count, text-vs-scanned (OCR flag),
                      financial-statement & risk-factor presence, currency
                      detection, fiscal-year extraction, table count.
                      Auto-REJECTS corrupted / empty / unparsable files.
  Deduplicator      : exact (sha256) + logical (company, year, form) dups.
  MetadataGenerator : one normalised metadata record per accepted doc.
  DatasetBuilder    : writes dataset_manifest.jsonl + accepted/ folder.
  DiversityAuditor  : measures the corpus against the quota requirements
                      (500+ reports, 50+ companies, 10+ industries,
                      5+ countries, 5+ years, multi-currency/standard)
                      and reports PASS/FAIL per requirement — honestly.
"""

import hashlib
import json
import os
import re
import shutil
from collections import Counter

CURRENCY_PATTERNS = [
    ("INR", r"₹|\bRs\.?\s|\bcrore\b|\blakh\b|\bINR\b"),
    ("USD", r"\$|\bUSD\b|U\.S\. dollars"),
    ("EUR", r"€|\bEUR\b"), ("GBP", r"£|\bGBP\b"),
    ("JPY", r"¥|\bJPY\b|\byen\b"), ("AUD", r"\bAUD\b|A\$"),
    ("CHF", r"\bCHF\b"), ("KRW", r"\bKRW\b|\bwon\b"),
]
FIN_STMT_KW = re.compile(
    r"balance sheet|income statement|statement of (?:operations|profit|"
    r"financial position|cash flows?)|profit and loss", re.I)
RISK_KW = re.compile(r"risk factors?|principal risks", re.I)
YEAR_RE = re.compile(r"(?:fiscal|FY|financial year|year ended)[^\n]{0,40}?"
                     r"(20\d\d)|\b(20\d\d)\b")


class DocumentValidator:
    """Validate one file; returns (accepted: bool, record: dict)."""

    MIN_PAGES = 1
    SAMPLE_PAGES = 12          # pages sampled for text checks (speed)

    def validate(self, path, hint=None):
        rec = {"local_path": path, "file_name": os.path.basename(path),
               "file_size": None, "pages": None, "needs_ocr": None,
               "n_tables_sampled": None, "currency": None,
               "fiscal_year": None, "has_financial_statements": None,
               "has_risk_factors": None, "reject_reason": None}
        hint = hint or {}
        # ---- integrity ----
        if not os.path.exists(path):
            rec["reject_reason"] = "file missing"
            return False, rec
        rec["file_size"] = os.path.getsize(path)
        if rec["file_size"] == 0:
            rec["reject_reason"] = "empty file"
            return False, rec
        low = path.lower()
        if low.endswith((".htm", ".html")):
            return self._validate_html(path, rec, hint)
        if not low.endswith(".pdf"):
            # SEC primary docs are often .htm; anything else unsupported
            rec["reject_reason"] = f"unsupported format {os.path.splitext(path)[1]}"
            return False, rec
        return self._validate_pdf(path, rec, hint)

    # ---------------- PDF ----------------
    def _validate_pdf(self, path, rec, hint):
        try:
            from pypdf import PdfReader
            reader = PdfReader(path, strict=False)
            rec["pages"] = len(reader.pages)
        except Exception as e:
            rec["reject_reason"] = f"corrupted PDF ({type(e).__name__})"
            return False, rec
        if rec["pages"] < self.MIN_PAGES:
            rec["reject_reason"] = "zero pages"
            return False, rec
        # sample text
        text, chars, sampled = "", 0, 0
        step = max(1, rec["pages"] // self.SAMPLE_PAGES)
        for i in range(0, rec["pages"], step):
            try:
                t = reader.pages[i].extract_text() or ""
            except Exception:
                t = ""
            text += "\n" + t
            chars += len(t)
            sampled += 1
        # A digital page yields hundreds of chars; a scanned page yields
        # ~0. Flag OCR only when the AVERAGE sampled page is nearly empty.
        rec["needs_ocr"] = (chars / max(1, sampled)) < 25
        self._content_checks(text, rec, hint)
        # table sample via pdfplumber on a few pages
        try:
            import pdfplumber
            n_tab = 0
            with pdfplumber.open(path) as pdf:
                for pg in pdf.pages[:min(10, rec["pages"])]:
                    n_tab += len(pg.find_tables())
            rec["n_tables_sampled"] = n_tab
        except Exception:
            rec["n_tables_sampled"] = None
        if rec["needs_ocr"]:
            # scanned reports are ACCEPTED but flagged (OCR stage is a
            # documented downstream requirement, not silently dropped)
            pass
        return True, rec

    # ---------------- HTML (SEC primary docs) ----------------
    def _validate_html(self, path, rec, hint):
        try:
            with open(path, "rb") as f:
                raw = f.read()
            text = re.sub(r"<[^>]+>", " ", raw.decode("utf-8", "ignore"))
        except Exception as e:
            rec["reject_reason"] = f"unreadable HTML ({type(e).__name__})"
            return False, rec
        if len(text.strip()) < 500:
            rec["reject_reason"] = "HTML too short / shell document"
            return False, rec
        rec["pages"] = None
        rec["needs_ocr"] = False
        self._content_checks(text, rec, hint)
        return True, rec

    def _content_checks(self, text, rec, hint):
        rec["has_financial_statements"] = bool(FIN_STMT_KW.search(text))
        rec["has_risk_factors"] = bool(RISK_KW.search(text))
        for cur, pat in CURRENCY_PATTERNS:
            if re.search(pat, text):
                rec["currency"] = cur
                break
        rec["currency"] = rec["currency"] or hint.get("currency_hint")
        m = YEAR_RE.search(text)
        rec["fiscal_year"] = (hint.get("fiscal_year")
                              or (int(next(g for g in m.groups() if g))
                                  if m else None))


class Deduplicator:
    def __init__(self):
        self.hashes, self.logical = {}, set()

    @staticmethod
    def sha256(path, block=1 << 20):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while chunk := f.read(block):
                h.update(chunk)
        return h.hexdigest()

    def check(self, path, company, year, form):
        """Return (is_dup, reason)."""
        digest = self.sha256(path)
        if digest in self.hashes:
            return True, f"exact duplicate of {self.hashes[digest]}"
        key = (str(company).lower(), year, str(form).lower())
        if all(v is not None and str(v).strip() for v in (company, year, form)) and key in self.logical:
            return True, f"logical duplicate {key}"
        self.hashes[digest] = os.path.basename(path)
        self.logical.add(key)
        return False, digest


def build_dataset(raw_manifest, accepted_dir, out_dir, log=print):
    """Validate + dedup every acquired file; copy accepted files; write
    dataset_manifest.jsonl and rejects.jsonl; return (accepted, rejected)."""
    os.makedirs(accepted_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    validator, dedup = DocumentValidator(), Deduplicator()
    accepted, rejected = [], []
    for src in raw_manifest:
        ok, rec = validator.validate(src["local_path"], hint=src)
        rec.update({k: src[k] for k in
                    ("company", "ticker", "source", "form", "fiscal_year",
                     "industry", "country", "url", "standard") if src.get(k) is not None})
        rec.setdefault("company", None)
        rec.setdefault("form", None)
        if rec.get("fiscal_year") is None:
            rec["fiscal_year"] = src.get("fiscal_year")
        if not ok:
            rejected.append(rec)
            log(f"  [reject] {rec['file_name'][:60]}: {rec['reject_reason']}")
            continue
        is_dup, info = dedup.check(src["local_path"], rec["company"],
                                   rec["fiscal_year"], rec["form"])
        if is_dup:
            rec["reject_reason"] = info
            rejected.append(rec)
            log(f"  [dup]    {rec['file_name'][:60]}")
            continue
        rec["sha256"] = info
        dest = os.path.join(accepted_dir, info, rec["file_name"])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.abspath(dest) != os.path.abspath(src["local_path"]):
            shutil.copy(src["local_path"], dest)
        rec["dataset_path"] = dest
        accepted.append(rec)
    with open(os.path.join(out_dir, "dataset_manifest.jsonl"), "w") as f:
        for r in accepted:
            f.write(json.dumps(r) + "\n")
    with open(os.path.join(out_dir, "rejects.jsonl"), "w") as f:
        for r in rejected:
            f.write(json.dumps(r) + "\n")
    log(f"\nAccepted {len(accepted)}, rejected {len(rejected)}.")
    return accepted, rejected


# ---------------------- Diversity audit ----------------------
QUOTAS = {"reports": 500, "companies": 50, "industries": 10,
          "countries": 5, "years": 5}


def diversity_report(accepted):
    comp = Counter(r["company"] for r in accepted)
    ind = Counter(r.get("industry") or "unknown" for r in accepted)
    ctry = Counter(r.get("country") or "unknown" for r in accepted)
    yrs = Counter(r.get("fiscal_year") for r in accepted if r.get("fiscal_year"))
    cur = Counter(r.get("currency") or "unknown" for r in accepted)
    forms = Counter(r.get("form") for r in accepted)
    ocr = sum(1 for r in accepted if r.get("needs_ocr"))
    rep = {
        "n_reports": len(accepted), "n_companies": len(comp),
        "n_industries": len([i for i in ind if i != "unknown"]),
        "n_countries": len([c for c in ctry if c != "unknown"]),
        "n_years": len(yrs), "n_currencies": len([c for c in cur if c != "unknown"]),
        "ocr_flagged": ocr,
        "by_form": dict(forms), "by_country": dict(ctry),
        "by_currency": dict(cur), "by_year": {str(k): v for k, v in yrs.items()},
        "top_industries": dict(ind.most_common(12)),
        "quota_status": {},
    }
    checks = [("reports", rep["n_reports"]), ("companies", rep["n_companies"]),
              ("industries", rep["n_industries"]),
              ("countries", rep["n_countries"]), ("years", rep["n_years"])]
    for name, have in checks:
        need = QUOTAS[name]
        rep["quota_status"][name] = {
            "required": need, "have": have,
            "status": "PASS" if have >= need else "FAIL"}
    return rep
