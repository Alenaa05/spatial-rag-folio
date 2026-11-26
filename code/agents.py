"""Deterministic, source-checked PDF table lookup.

Five ordinary Python stages retain the original public class names:
ParserAgent -> IndexerAgent -> RetrieverAgent -> AnswerAgent -> VerifierAgent.
They are not autonomous LLM agents. Orchestrator runs them in one process.
TF-IDF is the fast, offline default; MiniLM is an explicit optional backend.
Answers quote one source cell. Unsupported requests and ambiguity refuse.
"""

import json
import os
import threading
import pickle
import re
from functools import lru_cache
import hashlib

import index_store
from layout_extract import page_regions, text_lines, visual_kpi_chunks
from source_checks import numeric_values, spatial_confirmation, strict_reason, effective_unit, printed_scopes

import numpy as np
import pdfplumber

BASE = os.path.dirname(__file__)
DATA_DIR = os.path.join(BASE, "..", "data")
OUT_DIR = os.environ.get("SPATIAL_RAG_OUTPUT_DIR", os.path.join(BASE, "..", "output"))
os.makedirs(OUT_DIR, exist_ok=True)

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


# ======================================================================
# EMBEDDING BACKEND — MiniLM if available, TF-IDF fallback if offline
# ======================================================================
@lru_cache(maxsize=1)
def embedding_model():
    from sentence_transformers import SentenceTransformer
    import torch
    torch.set_num_threads(min(4, os.cpu_count() or 1))
    # Network retries must not freeze preparation on an offline machine.
    # Use the local model, or the deterministic TF-IDF fallback. Downloading
    # model weights is an explicit setup choice, not a query-time side effect.
    return SentenceTransformer(MODEL_NAME, local_files_only=
                               os.environ.get("SPATIAL_RAG_ALLOW_MODEL_DOWNLOAD") != "1")


@lru_cache(maxsize=1)
def embedding_fingerprint(model):
    h = hashlib.sha256()
    for name, tensor in sorted(model.state_dict().items()):
        h.update(name.encode())
        h.update(tensor.detach().cpu().contiguous().numpy().tobytes())
    h.update(json.dumps(model.tokenizer.get_vocab(), sort_keys=True).encode())
    h.update(str(model.max_seq_length).encode())
    return h.hexdigest()


class EmbeddingBackend:
    """Use a persisted TF-IDF space by default, or explicitly select MiniLM.

    Query-time loading always uses the backend recorded in the index.
    A missing required model is an error, never a silent vector-space change.
    """

    def __init__(self, corpus=None, persist_path=None, kind=None):
        # Each index must keep its OWN fitted vectorizer file, otherwise a
        # second index (e.g. the evaluation baseline) would overwrite it
        # and query vectors would no longer match the FAISS dimension.
        self.TFIDF_PATH = persist_path or os.path.join(OUT_DIR, "tfidf.pkl")
        kind = kind or os.environ.get("SPATIAL_RAG_BACKEND", "tfidf")
        if kind not in {"tfidf", "minilm"}:
            raise ValueError("SPATIAL_RAG_BACKEND must be tfidf or minilm.")
        self.kind = None
        self.model = None
        try:
            if kind == "tfidf":
                raise ImportError("Use the persisted TF-IDF vector space")
            self.model = embedding_model()
            self.kind = "minilm"
            self.fingerprint = embedding_fingerprint(self.model)
        except Exception:
            if kind == "minilm":
                raise RuntimeError("The index requires MiniLM; it cannot use a different embedding model.")
            from sklearn.feature_extraction.text import TfidfVectorizer
            if corpus is not None:                      # build time: fit
                self.model = TfidfVectorizer(
                    analyzer="char_wb", ngram_range=(3, 5),
                    max_features=4096, lowercase=True)
                self.model.fit(corpus)
                if persist_path:
                    with open(self.TFIDF_PATH, "wb") as f:
                        pickle.dump(self.model, f)
            else:                                       # query time: load
                with open(self.TFIDF_PATH, "rb") as f:
                    self.model = pickle.load(f)
            self.kind = "tfidf"

    def encode(self, texts):
        if self.kind == "minilm":
            v = self.model.encode(texts, batch_size=64,
                                  normalize_embeddings=True,
                                  show_progress_bar=False)
            return np.asarray(v, dtype="float32")
        # Cast while sparse, then normalize in place to avoid two extra dense
        # copies when preparing a large annual report.
        v = self.model.transform(texts).astype("float32").toarray()
        norms = np.linalg.norm(v, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        v /= norms
        return v


def clean(s):
    if s is None:
        return ""
    return re.sub(r"\s+", " ", str(s)).strip()


def numbers_in(text):
    return {m.group(0).replace(",", "") for m in NUM_RE.finditer(str(text))}


@lru_cache(maxsize=32768)
def word_tokens(text):
    """Small deterministic tokenizer used for label-to-question binding."""
    out = []
    for word in re.findall(r"[a-z0-9]+", str(text).lower()):
        # Conservative singularisation helps deposits/deposit and assets/asset.
        if len(word) > 4 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        out.append(word)
    return out


@lru_cache(maxsize=32768)
def period_tokens(text):
    """Canonicalise fiscal-year, calendar-date and quarter spellings.

    FY2024, FY 2023-24 and March 31, 2024 all refer to the year ending 2024.
    Quarter tokens remain separate so Q4 FY2023 requires both q4 and y2023.
    """
    value = str(text).lower()
    found = {f"q{m.group(1)}" for m in re.finditer(r"\bq([1-4])\b", value)}
    consumed = []
    fy = re.compile(r"\bfy\s*((?:20)?\d{2})(?:\s*[-/]\s*(?:20)?(\d{2}))?\b")
    for match in fy.finditer(value):
        start, short_end = match.groups()
        start = start if len(start) == 4 else "20" + start
        end = (start[:2] + short_end) if short_end else start
        found.add(f"y{end}")
        consumed.append(match.span())
    # A bare financial-year range such as 2023-24 ends in 2024.
    ranges = re.compile(r"\b(20\d{2})\s*[-/]\s*(?:20)?(\d{2})\b")
    for match in ranges.finditer(value):
        if any(a <= match.start() and match.end() <= b for a, b in consumed):
            continue
        found.add(f"y{match.group(1)[:2]}{match.group(2)}")
        consumed.append(match.span())
    for match in re.finditer(r"\b20\d{2}\b", value):
        if not any(a <= match.start() and match.end() <= b for a, b in consumed):
            found.add(f"y{match.group(0)}")
    return found


def split_leading_value_label(text):
    """Turn compact KPI text such as '18.8% Capital Adequacy Ratio' into
    (value, label). Returns None for ordinary numeric cells and prose."""
    value = clean(text)
    match = re.match(
        r"^[^A-Za-z0-9]{0,3}([0-9][\d,]*(?:\.\d+)?\s*%?)"
        r"(?:\s+(crore|lakh|million|billion|hours?))?\s+"
        r"([A-Za-z][A-Za-z0-9 &/()\-]{2,80})$", value, re.I)
    if not match:
        return None
    number, unit, label = match.groups()
    rendered = clean(number + (f" {unit}" if unit else ""))
    return rendered, clean(label)


def concise_column_label(label):
    """Short display label for verbose infographic columns."""
    value = clean(label)
    if len(value) <= 80:
        return value
    match = re.search(r"\bFY\s*(?:20)?\d{2}(?:\s*[-/]\s*(?:20)?\d{2})?\b",
                      value, re.I)
    return clean(match.group(0)) if match else "Reported KPI"


FOOTNOTE_RE = re.compile(r"[\*\u2020\u2021\u00b9\u00b2\u00b3#]+$")

def strip_footnote_markers(s):
    """'Revenue*' or 'Total\u2020' -> 'Revenue'. Applied to labels AND values
    so footnote symbols never corrupt matching or verification."""
    return FOOTNOTE_RE.sub("", clean(s)).strip()


def col_signature(tobj, tol=6):
    """Sorted x-centres of a table's columns — used to detect that a table
    on the NEXT page is a CONTINUATION of this one (same column geometry,
    typically missing its header row)."""
    try:
        cols = sorted(set(round(c) for c in tobj.cells and
                          [ (cell[0]+cell[2])/2 for cell in tobj.cells ]))
    except Exception:
        cols = []
    return cols


def signatures_match(sig_a, sig_b, tol=8):
    if not sig_a or not sig_b or len(sig_a) != len(sig_b):
        return False
    return all(abs(a - b) <= tol for a, b in zip(sig_a, sig_b))


# ======================================================================
# AGENT 1 — ParserAgent (Document Intelligence)
# ======================================================================
class ParserAgent:
    """Extracts spatially-anchored chunks: one chunk per table CELL
    (with row/col headers, table title, page, bbox) + prose chunks."""

    name = "ParserAgent"

    def __init__(self, max_pages=None, progress=None):
        self.max_pages = max_pages
        self.progress = progress

    # ---- spatial helper: find title just ABOVE the table bbox ----
    def _find_table_title(self, page, bbox, max_dist=60):
        x0, top, x1, bottom = bbox
        words = page.extract_words()
        # Candidate words sit in the band just above the table. We anchor on
        # the closest line, then collect ALL words on that same line (even
        # ones starting slightly left of the table's left edge, e.g. a title
        # like 'R&D Spend by Segment...' that overhangs the table) so the
        # title is not truncated.
        band = [w for w in words if (top - max_dist) <= w["bottom"] <= top]
        overlapping = [w for w in band if w["x0"] < x1 + 40 and w["x1"] > x0 - 40]
        if not overlapping:
            return ""
        lowest = max(w["bottom"] for w in overlapping)
        line_y = [w for w in band if abs(w["bottom"] - lowest) < 4]
        line_y.sort(key=lambda w: w["x0"])
        return clean(" ".join(w["text"] for w in line_y))[:120]

    def _find_table_unit(self, page, bbox):
        """Read a unit note printed immediately above a table."""
        x0, top, x1, _ = bbox
        nearby = [w for w in page.extract_words()
                  if top - 16 <= w["bottom"] <= top + 1
                  and x0 <= (w["x0"] + w["x1"]) / 2 <= x1]
        line = clean(" ".join(w["text"] for w in sorted(
            nearby, key=lambda item: item["x0"]))).lower()
        if "crore" in line:
            return "₹ crore" if re.search(r"₹|\bINR\b|\brs\b|rupee", line, re.I) else "crore"
        if re.search(r"(?:₹|`|rs\.?).*000", line, re.I) or "in �000" in line:
            return "₹ thousand"
        if "million" in line:
            return "million"
        return ""

    def _repair_missing_cells(self, page, tobj, extracted):
        """Recover text that pdfplumber visually places in a table row but
        returns as ``None`` because an internal border is missing.

        Real annual reports commonly omit horizontal rules in the label
        column.  The numeric cells are then extracted while labels such as
        'Total Revenue' disappear.  We reconstruct only missing cells from
        words whose centres fall inside the inferred column and row bands.
        """
        if not extracted or not getattr(tobj, "rows", None):
            return extracted
        repaired = [list(row) for row in extracted]
        geometry = [list(row.cells) for row in tobj.rows]
        ncols = max((len(row) for row in repaired), default=0)
        column_boxes = [None] * ncols
        for col in range(ncols):
            boxes = []
            for row in tobj.rows:
                if col < len(row.cells) and row.cells[col] is not None:
                    boxes.append(row.cells[col])
            if boxes:
                # Grouped headers span multiple columns; they must not widen
                # an amount column to include the adjacent percentage.
                narrowest = min(boxes, key=lambda b: b[2] - b[0])
                column_boxes[col] = (narrowest[0], narrowest[2])
        words = page.extract_words()
        for ridx, row_obj in enumerate(tobj.rows[:len(repaired)]):
            row_cells = row_obj.cells
            real = [cell for cell in row_cells if cell is not None]
            if not real:
                continue
            top, bottom = min(c[1] for c in real), max(c[3] for c in real)
            for col in range(min(ncols, len(repaired[ridx]))):
                if clean(repaired[ridx][col]) or column_boxes[col] is None:
                    continue
                x0, x1 = column_boxes[col]
                candidates = []
                for word in words:
                    cx = (word["x0"] + word["x1"]) / 2
                    cy = (word["top"] + word["bottom"]) / 2
                    if x0 <= cx <= x1 and top <= cy <= bottom:
                        candidates.append(word)
                candidates.sort(key=lambda w: (round(w["top"], 1), w["x0"]))
                if candidates:
                    repaired[ridx][col] = clean(" ".join(
                        word["text"] for word in candidates))
                    geometry[ridx][col] = (x0, top, x1, bottom)
        tobj._spatial_geometry = geometry
        return repaired

    def _borderless_financial_chunks(self, page, page_no, table_id, doc):
        """Use printed year positions, with no hard-coded year or value order."""
        words = page.extract_words(use_text_flow=False)
        lines = dict(enumerate(text_lines(words)))
        headers = []
        for line in lines.values():
            years = [w for w in line if re.fullmatch(r"(?:19|20)\d{2}", w["text"])]
            if len(years) >= 2 and len({w["text"] for w in years}) == len(years):
                headers.append(sorted(years, key=lambda w: w["x0"]))
        chunks = []
        amount = re.compile(r"^\(?[+-]?\d[\d,]*(?:\.\d+)?%?\)?$")
        def box(ws):
            return [min(w["x0"] for w in ws), min(w["top"] for w in ws),
                    max(w["x1"] for w in ws), max(w["bottom"] for w in ws)]
        for line in lines.values():
            line.sort(key=lambda w: w["x0"])
            above = [h for h in headers if max(w["bottom"] for w in h) < min(w["top"] for w in line)]
            if not above:
                continue
            header = max(above, key=lambda h: max(w["bottom"] for w in h))
            # A merged date prefix above bare year columns belongs to both
            # years. Retain its own rectangle for independent source checking.
            prefixes = [ws for ws in lines.values()
                        if 0 < min(w["top"] for w in header) - max(w["bottom"] for w in ws) < 20
                        and re.search(r"\b(?:ended|as at)\b", " ".join(w["text"] for w in ws), re.I)
                        and any(w["x1"] >= header[0]["x0"] for w in ws)]
            prefix = []
            if prefixes:
                prefix = [w for w in prefixes[-1] if w["x0"] >= header[0]["x0"] - 35]
            matches = []
            for year in header:
                values = [w for w in line if amount.fullmatch(w["text"])
                          and abs(w["x1"] - year["x1"]) <= 22]
                if len(values) != 1:
                    break
                matches.append((year, values[0]))
            if len(matches) != len(header) or len({id(v) for _, v in matches}) != len(matches):
                continue
            note_headers = [w for w in words if w["text"].lower() in {"note", "notes"}
                            and 0 <= min(h["top"] for h in header) - w["top"] < 30
                            and w["x0"] < header[0]["x0"]]
            label_end = max([w["x0"] for w in note_headers] or [min(v["x0"] for _, v in matches)])
            label_headers = [w for w in words if w["text"].lower() in {"particulars", "metric", "description"}
                             and 0 <= min(h["top"] for h in header) - w["top"] < 30
                             and w["x0"] < label_end]
            label_start = max([w["x0"] - 5 for w in label_headers] or [page.bbox[0]])
            label_words = [w for w in line if label_start <= w["x0"] and w["x1"] < label_end
                           and not amount.fullmatch(w["text"])]
            label = clean(" ".join(w["text"] for w in label_words))
            label = re.sub(r"^\([a-zivx]+\)\s*", "", label, flags=re.I)
            if not label or len(label) > 120:
                continue
            table_box = [min(w["x0"] for w in label_words), min(w["top"] for w in (prefix or header)),
                         max(w["x1"] for w in header), max(w["bottom"] for w in line)]
            unit = self._find_table_unit(page, table_box)
            for year, value in matches:
                column = clean(" ".join(w["text"] for w in prefix) + " " + year["text"])
                chunks.append({"type": "table_cell", "doc": doc, "page": page_no,
                    "table_id": table_id, "table_title": "", "table_bbox": table_box,
                    "cell_bbox": box([value]), "row_label_bbox": box(label_words),
                    "column_bbox": box([year]), "column_context_bbox": box(prefix) if prefix else None,
                    "row_label": label,
                    "col_label": column, "value": value["text"],
                    "row_context": "", "atomic": True, "unit": unit,
                    "extraction_method": "spatial_borderless",
                    "text": f"{label}, {column}: {value['text']}"})
        return chunks

    def _table_to_chunks(self, table, tobj, page_no, table_id, title, doc,
                         header_override=None, unit="", header_geometry=None, header_page=None, unit_geometry=None):
        """header_override lets a continuation table (multi-page) reuse the
        header of its parent table from the previous page."""
        chunks = []
        if not table:
            return chunks
        if header_override is not None:
            header = header_override
            body = table                      # every row is data
        else:
            if len(table) < 2:
                return chunks
            # Keep markers in headers. A star can distinguish an adjusted
            # FY2024 column from the ordinary reported FY2024 column.
            header_row = 0
            if len(table) > 2 and sum(bool(period_tokens(c)) for c in table[1][1:]) >= 2 and clean(table[1][0]).lower() in {"", "particulars", "metric", "description"}:
                header_row = 1
            header = [clean(c) for c in table[header_row]]
            body = table[header_row + 1:]
        geometry = getattr(tobj, "_spatial_geometry", [list(r.cells) for r in getattr(tobj, "rows", [])])
        def cell_box(r, c):
            if r < len(geometry) and c < len(geometry[r]):
                box = geometry[r][c]
                return list(box) if box else None
            return None
        column_boxes = ([cell_box(header_row, i) for i in range(len(header))]
                        if header_override is None else header_geometry)
        subheader = None
        if header_override is None and body and any("%" in clean(c) for c in body[0]) and any(clean(c).lower() == "amount" for c in body[0]):
            subheader = body[0]
            for i, label in enumerate(header):
                if i < len(subheader) and clean(subheader[i]):
                    header[i] = clean(label + " " + clean(subheader[i]))
                    a, b = column_boxes[i], cell_box(header_row + 1, i)
                    if a and b:
                        column_boxes[i] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
        # forward-fill: empty header cell inherits from its left neighbour
        for i in range(1, len(header)):
            if not header[i]:
                header[i] = header[i - 1]
        prev_row_label = ""
        prev_row_bbox = None
        section_label = ""
        for body_index, row in enumerate(body):
            source_row = body_index if header_override is not None else body_index + header_row + 1
            if subheader is not None and body_index == 0:
                continue
            row = [strip_footnote_markers(c) for c in row]
            if not any(row):
                continue
            # A label-only row is a semantic section header for the rows
            # beneath it (e.g. "Revenue by geographic segments" followed by
            # Americas, Europe and India). Preserve that relationship.
            if row[0] and not any(clean(c) for c in row[1:]):
                section_label = row[0]
                prev_row_label = ""
                continue
            # MERGED-CELL handling: a blank row label means the label cell
            # was vertically merged -> inherit the label from the row above
            row_label = row[0] if row[0] else prev_row_label
            row_bbox = cell_box(source_row, 0) if row[0] else prev_row_bbox
            prev_row_label = row_label
            prev_row_bbox = row_bbox
            for c_idx, cell in enumerate(row[1:], start=1):
                if not cell:
                    continue
                col_label = header[c_idx] if c_idx < len(header) else f"col{c_idx}"
                # Infographic-style tables sometimes put the number and its
                # label in one cell (e.g. '18.8% Capital Adequacy Ratio').
                # Convert it to the same atomic row/value structure as a
                # normal financial table.
                inline_kpi = split_leading_value_label(cell)
                effective_row_label = row_label
                if inline_kpi:
                    cell, inline_label = inline_kpi
                    effective_row_label = inline_label
                # LONG-FORMAT TABLE support: sibling cells of the same row
                # are attributes of this value (e.g. Segment|Year|Spend ->
                # 'Year = FY2024'). Only genuine ATTRIBUTE siblings qualify:
                #  * sibling's header must NOT itself be a period column
                #    (in wide tables 'FY2023|FY2024' the siblings are other
                #    years' AMOUNTS - including them poisons retrieval AND
                #    lets the verifier approve wrong-year numbers), and
                #  * sibling's value must be categorical (a period token or
                #    text), never a bare monetary amount.
                period = re.compile(r"(fy\s?20\d\d|20\d\d|q[1-4])", re.I)
                siblings = []
                for j, v in enumerate(row[1:], start=1):
                    if not v or j == c_idx:
                        continue
                    h = header[j] if j < len(header) else f"col{j}"
                    if period.search(h):
                        continue                    # wide-format year column
                    if not (period.search(v)
                            or re.search(r"[A-Za-z]", v)):
                        continue                    # bare amount -> skip
                    siblings.append((h, v))
                ctx = "; ".join(f"{k} = {v}" for k, v in siblings)
                if section_label:
                    ctx = (f"Section = {section_label}"
                           + (f"; {ctx}" if ctx else ""))
                emissions = [(col_label, cell)]
                pair = re.fullmatch(
                    r"\s*([\d,]+(?:\.\d+)?)\s*\(([\d,]+(?:\.\d+)?)\)\s*",
                    cell)
                period_labels = re.findall(
                    r"\bFY\s*(?:20)?\d{2}(?:\s*[-/]\s*(?:20)?\d{2})?\b",
                    col_label, re.I)
                if pair and len(period_labels) >= 2:
                    emissions = [(clean(period_labels[0]), pair.group(1)),
                                 (clean(period_labels[1]), pair.group(2))]
                for emitted_col, emitted_value in emissions:
                    text = (f"Table {table_id} on page {page_no}"
                            + (f" titled '{title}'" if title else "")
                            + f": row '{effective_row_label}', column '{emitted_col}', "
                            + f"value = {emitted_value}."
                            + (f" Same row: {ctx}." if ctx else ""))
                    chunks.append({
                        "type": "table_cell", "text": text, "doc": doc,
                        "page": page_no, "table_id": table_id,
                        "table_title": title,
                        "table_bbox": [round(v, 1) for v in tobj.bbox],
                        "cell_bbox": cell_box(source_row, c_idx),
                        "row_label_bbox": cell_box(source_row, c_idx) if inline_kpi else row_bbox,
                        "column_bbox": column_boxes[c_idx] if column_boxes and c_idx < len(column_boxes) else None,
                        "column_page": header_page or page_no,
                        "row_label": effective_row_label,
                        "col_label": emitted_col,
                        "value": emitted_value, "row_context": ctx,
                        "atomic": (len(emitted_value) <= 120 and
                                   len(numbers_in(emitted_value)) <= 3),
                        "unit": unit,
                        "unit_bbox": unit_geometry or [tobj.bbox[0], max(0, tobj.bbox[1] - 18), tobj.bbox[2], tobj.bbox[1] + 1],
                        "unit_page": header_page or page_no,
                    })
        return chunks

    def _prose_chunks(self, page, table_bboxes, page_no, doc, chunk_words=120):
        def in_table(w):
            for (x0, top, x1, bottom) in table_bboxes:
                if (w["x0"] >= x0 - 2 and w["x1"] <= x1 + 2 and
                        w["top"] >= top - 2 and w["bottom"] <= bottom + 2):
                    return True
            return False

        words = [w for w in page.extract_words() if not in_table(w)]
        out, buf = [], []

        def flush(buf):
            text = clean(" ".join(w["text"] for w in buf))
            return {"type": "prose", "text": text, "doc": doc,
                    "page": page_no,
                    "bbox": [round(min(w["x0"] for w in buf), 1),
                             round(min(w["top"] for w in buf), 1),
                             round(max(w["x1"] for w in buf), 1),
                             round(max(w["bottom"] for w in buf), 1)]}

        for w in words:
            buf.append(w)
            if len(buf) >= chunk_words:
                out.append(flush(buf)); buf = []
        if len(buf) > 15:
            out.append(flush(buf))
        return out

    def _looks_like_header(self, row):
        """A header row is mostly non-numeric labels. A continuation table's
        first row is data (numbers), so this returns False for it."""
        if not row:
            return False
        cells = [clean(c) for c in row if clean(c)]
        if not cells:
            return False
        numeric = sum(1 for c in cells if NUM_RE.search(c))
        return numeric <= len(cells) / 2

    def run(self, pdf_paths):
        all_chunks, table_counter, stitched = [], 0, 0
        if len({os.path.basename(p) for p in pdf_paths}) != len(pdf_paths):
            raise ValueError("Duplicate document names are unsupported.")
        sources = {}
        for path in pdf_paths:
            path = os.path.abspath(path)
            doc = os.path.basename(path)
            sources[doc] = (path, index_store.digest(path))
            statement_scope = ""
            with pdfplumber.open(path) as pdf:
                pages = pdf.pages[:self.max_pages] if self.max_pages else pdf.pages
                prev = None   # info about the LAST table of the previous page
                for page in pages:
                    page_text = page.extract_text() or ""
                    page_low = clean(page_text).lower()
                    page_scopes = printed_scopes(page_text)
                    local_scope = next(iter(page_scopes)).title() if len(page_scopes) == 1 else ""
                    # Section headings establish scope for following pages.
                    if ("consolidated financial statement" in page_low
                            or "results of operations (consolidated)" in page_low):
                        statement_scope = "Consolidated"
                    elif ("standalone financial statement" in page_low
                          or "results of operations (standalone)" in page_low
                          or page_low.startswith("standalone results")):
                        statement_scope = "Standalone"
                    statement_kind = ""
                    if ("balance sheet" in page_low[:700]
                            and "notes to the" not in page_low[:700]):
                        statement_kind = "Balance Sheet"
                    regions = page_regions(page)
                    tobjs = [table for region in regions for table in region.find_tables()]
                    bboxes = [t.bbox for t in tobjs]
                    for pos, t in enumerate(tobjs):
                        chunk_start = len(all_chunks)
                        extracted = self._repair_missing_cells(
                            page, t, t.extract())
                        source_title = self._find_table_title(page, t.bbox)
                        title = source_title
                        if (statement_scope
                                and statement_scope.lower() not in title.lower()):
                            title = f"{statement_scope}: {title}".rstrip(": ")
                        if (statement_kind
                                and statement_kind.lower() not in title.lower()):
                            title = f"{statement_scope} {statement_kind}: {title}".strip()
                        unit = self._find_table_unit(page, t.bbox)
                        sig = col_signature(t)
                        # MULTI-PAGE STITCHING: first table of this page, no
                        # title, first row is data not header, and its column
                        # x-geometry matches the previous page's last table
                        # -> treat it as a CONTINUATION of that table.
                        is_cont = (pos == 0 and prev is not None
                                   and not title
                                   and extracted
                                   and not self._looks_like_header(extracted[0])
                                   and signatures_match(sig, prev["sig"]))
                        if is_cont:
                            stitched += 1
                            all_chunks.extend(self._table_to_chunks(
                                extracted, t, page.page_number,
                                prev["table_id"], prev["title"], doc,
                                header_override=prev["header"],
                                unit=prev.get("unit", ""),
                                header_geometry=prev.get("header_geometry"),
                                header_page=prev.get("header_page"),
                                unit_geometry=prev.get("unit_geometry")))
                            last_info = prev  # continuation may continue again
                        else:
                            table_counter += 1
                            all_chunks.extend(self._table_to_chunks(
                                extracted, t, page.page_number,
                                table_counter, title, doc, unit=unit))
                            header = ([clean(c)
                                       for c in extracted[0]]
                                      if extracted else [])
                            for i in range(1, len(header)):
                                if not header[i]:
                                    header[i] = header[i - 1]
                            header_row = 1 if len(extracted) > 2 and clean(extracted[1][0]).lower() in {"", "particulars", "metric", "description"} and sum(bool(period_tokens(c)) for c in extracted[1][1:]) >= 2 else 0
                            header = [clean(c) for c in extracted[header_row]] if extracted else []
                            last_info = {"unit_geometry": [t.bbox[0], max(0, t.bbox[1] - 18), t.bbox[2], t.bbox[1] + 1],
                                         "header_geometry": list(t.rows[header_row].cells) if t.rows else [],
                                         "header_page": page.page_number,
                                         "table_id": table_counter,
                                         "title": title, "header": header,
                                         "sig": sig, "unit": unit}
                        for chunk in all_chunks[chunk_start:]:
                            if chunk.get("doc") == doc and chunk.get("page") == page.page_number and chunk.get("table_id") == last_info["table_id"]:
                                chunk["source_table_title"] = source_title
                                chunk["statement_scope"] = local_scope
                        prev_candidate = last_info
                    # only the LAST table of the page can continue overleaf
                    prev = prev_candidate if tobjs else None
                    for region in regions:
                        borderless = self._borderless_financial_chunks(
                            region, page.page_number, table_counter + 1, doc)
                        if borderless:
                            region_scopes = printed_scopes(region.extract_text() or "")
                            region_scope = next(iter(region_scopes)).title() if len(region_scopes) == 1 else ""
                            for chunk in borderless:
                                chunk["statement_scope"] = region_scope
                                chunk["table_title"] = region_scope
                                # Do not duplicate a correctly labelled ruled cell.
                                duplicate = any(c.get("doc") == doc and c.get("page") == page.page_number
                                    and c.get("row_label") == chunk["row_label"]
                                    and c.get("value") == chunk["value"]
                                    and period_tokens(c.get("col_label", "")) == period_tokens(chunk["col_label"])
                                    for c in all_chunks[chunk_start:] if c.get("type") == "table_cell") if tobjs else False
                                if not duplicate:
                                    all_chunks.append(chunk)
                            table_counter += 1
                            bboxes.extend(tuple(c["table_bbox"]) for c in borderless)
                    cards = visual_kpi_chunks(page, page.page_number, table_counter + 1, doc)
                    if cards:
                        table_counter += len(cards)
                        all_chunks.extend(cards)
                        bboxes.extend(tuple(c["table_bbox"]) for c in cards)
                    all_chunks.extend(self._prose_chunks(
                        page, bboxes, page.page_number, doc))
                    # pdfplumber caches every character and layout object.
                    # Release each completed page instead of retaining an
                    # entire annual report in memory until the file closes.
                    page.close()
                    if self.progress:
                        self.progress(doc, page.page_number, len(pages))
        for chunk in all_chunks:
            chunk["source_path"], chunk["source_sha256"] = sources[chunk["doc"]]
        cross = CrossValidator().run(pdf_paths, all_chunks)
        return {"agent": self.name, "n_chunks": len(all_chunks),
                "n_tables": table_counter, "stitched_continuations": stitched,
                "cross_validated_pct": cross, "chunks": all_chunks}


class CrossValidator:
    """FACT-CONSISTENCY / CROSS-VALIDATION: re-extracts every page's tables
    with a second reader (PyMuPDF) at the value, row and column regions.
    Units must be supported by the table note. Unconfirmed cells are refused
    by the production answer path; scores cannot override missing evidence."""

    name = "CrossValidator"

    def run(self, pdf_paths, chunks):
        try:
            import fitz  # PyMuPDF
        except ImportError:
            for c in chunks:
                if c["type"] == "table_cell":
                    c["xval"] = None
            return "skipped (PyMuPDF not installed)"
        by_page = {}
        for chunk in chunks:
            if chunk["type"] == "table_cell":
                by_page.setdefault((chunk["doc"], chunk["page"]), []).append(chunk)
        n_cells = n_ok = 0
        for path in pdf_paths:
            with fitz.open(path) as document:
                for number, page in enumerate(document, 1):
                    words = page.get_text("words")
                    for chunk in by_page.get((os.path.basename(path), number), []):
                        checks = spatial_confirmation(page, chunk, words=words)
                        chunk["source_checks"] = checks
                        chunk["xval"] = all(checks[k] for k in ("value", "row", "column", "unit"))
                        n_cells += 1
                        n_ok += chunk["xval"]
        return f"{100*n_ok/max(1,n_cells):.0f}% of cells confirmed at source coordinates"


# ======================================================================
# AGENT 2 — IndexerAgent (RAG: embeddings + vector DB)
# ======================================================================
class IndexerAgent:
    name = "IndexerAgent"

    def run(self, chunks):
        import faiss
        if not chunks or not any(c.get("type") == "table_cell" for c in chunks):
            raise ValueError("No extractable table cells found. Scanned PDFs need OCR; prepare a text-based report.")
        texts = [c["text"] for c in chunks]
        backend = EmbeddingBackend(corpus=texts)
        self.backend_kind = backend.kind
        # Reuse only exact texts embedded by the identical model. Metadata,
        # citations and source checks are still rebuilt from the new PDF parse.
        previous = {}
        if backend.kind == "minilm":
            try:
                old, _, old_index, old_chunks = index_store.load(OUT_DIR)
                if old.get("embedding_fingerprint") == backend.fingerprint:
                    previous = {c["text"]: i for i, c in enumerate(old_chunks)}
            except (OSError, ValueError, KeyError):
                pass
        if previous:
            emb = np.empty((len(texts), old_index.d), dtype="float32")
            reused = [(i, previous[t]) for i, t in enumerate(texts) if t in previous]
            if reused:
                emb[[i for i, _ in reused]] = old_index.reconstruct_batch(
                    np.asarray([j for _, j in reused], dtype="int64"))
            missing = [i for i, t in enumerate(texts) if t not in previous]
            if missing:
                emb[missing] = backend.encode([texts[i] for i in missing])
        else:
            emb = backend.encode(texts)
        index = faiss.IndexFlatIP(emb.shape[1])
        index.add(emb)
        record = index_store.publish(OUT_DIR, chunks, index, backend)
        return {"agent": self.name, "n_vectors": index.ntotal,
                "dim": emb.shape[1], "embedder": self.backend_kind,
                "generation": record["generation"]}


# ======================================================================
# AGENT 3 — RetrieverAgent (retrieval + table-consistency filter)
# ======================================================================
class RetrieverAgent:
    name = "RetrieverAgent"

    def __init__(self, top_k=8, hybrid=True, chunks=None):
        import faiss
        self.top_k = top_k
        self.hybrid = hybrid
        self.manifest, folder, self.index, self.chunks = index_store.load(OUT_DIR)
        # Always load metadata and vectors from the same immutable generation.
        self.backend = EmbeddingBackend(kind=self.manifest["backend"],
                                       persist_path=str(folder / "tfidf.pkl"))
        if self.manifest["backend"] == "minilm" and self.manifest.get("embedding_fingerprint") != self.backend.fingerprint:
            raise ValueError("The embedding model changed. Prepare the report again.")
        self.doc_ids = {}
        for idx, chunk in enumerate(self.chunks):
            self.doc_ids.setdefault(chunk.get("doc"), []).append(idx)
        self._doc_vectors = {}
        # Do not build a corpus-wide BM25 object here.  On five annual reports
        # it duplicated millions of Python strings, used several GB of RAM and
        # made the first question appear frozen.  Document routing below makes
        # dense retrieval exhaustive for the selected report, so a lightweight
        # lexical score provides the same hybrid signal without that startup.

    YEAR_RE = re.compile(r"(fy\s?20\d\d|20\d\d|q[1-4])", re.I)

    STOP = {"the", "of", "and", "by", "in", "a", "an", "for", "to", "rs",
            "crore", "was", "were", "is", "are", "what", "how", "much",
            "many", "year", "total", "as", "at", "on", "did", "ended",
            "march", "january", "february", "april", "may", "june",
            "july", "august", "september", "october", "november",
            "december", "schedule", "particular"}

    def _field_match_boost(self, question, chunk):
        """Prefer the exact row/column named by the question.

        Table titles identify the neighbourhood; row and column labels
        identify the fact.  Giving labels the stronger weight prevents a
        query for Total Revenue from selecting Total Assets in a table whose
        title happens to mention both assets and revenue.
        """
        if chunk.get("type") != "table_cell":
            return 0.0, 0.0
        q = {w for w in word_tokens(question) if w not in self.STOP
             and not re.fullmatch(r"(?:fy)?20\d{2}|q[1-4]", w)}
        doc_words = set(word_tokens(os.path.splitext(chunk.get("doc", ""))[0]))
        q -= doc_words
        if not q:
            return 0.0, 1.0
        row_words = set(word_tokens(chunk.get("row_label", "")))
        other_words = set(word_tokens(" ".join(str(chunk.get(f, "")) for f in
                                                ("col_label", "row_context"))))
        primary = row_words | other_words
        title = set(word_tokens(chunk.get("table_title", "")))
        primary = {w for w in primary if w not in self.STOP
                   and not re.fullmatch(r"\d+|(?:fy)?20\d{2}|q[1-4]", w)}
        title = {w for w in title if w not in self.STOP}
        primary_overlap = len(q & primary) / len(q)
        total_overlap = len(q & (primary | title)) / len(q)
        # Strongly reward the fact label; title-only matches get little help.
        # Penalise qualifiers on the fact label itself (e.g. "twenty largest
        # depositors"), but not verbose column headers found in infographics.
        row_content = {w for w in row_words if w not in self.STOP
                       and not re.fullmatch(r"\d+|(?:fy)?\d{2,4}|q[1-4]", w)}
        extras = row_content - q
        specificity_penalty = min(0.40, 0.10 * len(extras))
        exact_bonus = 0.25 if row_content and row_content <= q else 0.0
        boost = (0.55 * primary_overlap + 0.12 * total_overlap
                 + exact_bonus - specificity_penalty)
        if len(numbers_in(chunk.get("row_label", ""))) >= 2:
            boost -= 0.55
        return round(boost, 4), round(total_overlap, 4)

    def _title_boost(self, question, chunk):
        """RE-RANKING signal 2: reward cells whose TABLE TITLE shares
        content words with the question — the title is the strongest
        disambiguator when two tables contain the same row/period pair
        (e.g. 'Revenue by Segment' vs 'R&D Spend by Segment')."""
        title = chunk.get("table_title", "")
        if not title:
            return 0.0
        tw = {w for w in re.findall(r"[a-z0-9&]+", title.lower())} - self.STOP
        qw = {w for w in re.findall(r"[a-z0-9&]+", question.lower())} - self.STOP
        if not tw:
            return 0.0
        overlap = len(tw & qw) / len(tw)
        return round(0.25 * overlap, 4)

    def _metadata_boost(self, question, chunk):
        """METADATA FILTERING/BOOSTING: if the question names a period
        (FY2024, Q3, 2023...) reward cells whose column label matches it and
        penalise cells whose column label names a DIFFERENT period. This is
        deterministic metadata reasoning on top of similarity."""
        if chunk["type"] != "table_cell":
            return 0.0
        q_periods = period_tokens(question)
        if not q_periods:
            return 0.0
        metadata = " ".join(str(chunk.get(f, "")) for f in
                            ("col_label", "row_label", "row_context"))
        c_periods = period_tokens(metadata)
        if q_periods <= c_periods:
            return 0.15
        # penalise a cell whose OWN period (column label or same-row
        # context, e.g. Year = FY2023) contradicts the asked period
        if c_periods and not (c_periods & q_periods):
            return -0.2
        return 0.0

    def _value_type_boost(self, question, chunk):
        """Keep amount questions away from percentage columns and vice versa."""
        if chunk.get("type") != "table_cell":
            return 0.0
        q_words = set(word_tokens(question))
        percent_intent = "%" in question or bool(q_words & {"percent", "percentage", "ratio",
                                         "margin", "rate", "growth", "share"})
        value = str(chunk.get("value", ""))
        column = str(chunk.get("col_label", ""))
        is_percent = "%" in value or "%" in column
        if is_percent and not percent_intent:
            return -0.55
        if percent_intent and is_percent:
            return 0.12
        return 0.0

    def _unit_boost(self, question, chunk):
        """Respect an explicitly requested presentation unit."""
        q = question.lower()
        unit = str(chunk.get("unit", "")).lower()
        if "crore" in q:
            return 0.22 if "crore" in unit else -0.28
        if "thousand" in q or "'000" in q or "‘000" in q:
            return 0.22 if "thousand" in unit else -0.28
        if "million" in q:
            return 0.18 if "million" in unit else -0.22
        return 0.0

    def _reporting_basis_boost(self, question, chunk):
        """Prefer ordinary reported figures over starred adjusted columns."""
        column = str(chunk.get("col_label", "")).lower()
        adjusted = "*" in column or "adjusted" in column
        asks_adjusted = bool(set(word_tokens(question)) &
                             {"adjusted", "exclude", "excluding"})
        asks_reported = "reported" in set(word_tokens(question))
        if asks_adjusted:
            return 0.25 if adjusted else -0.15
        if asks_reported:
            return -0.20 if adjusted else 0.12
        return -0.04 if adjusted else 0.03

    def _current_period_boost(self, question, chunk):
        """Resolve visually merged current/previous-year headers.

        Some annual-report tables extract the current header as ``Year
        ended`` and the adjacent prior-year header as only ``ended``.  When
        the user explicitly asks for the current/reported/latest year, this
        structural difference is a reliable spatial clue.
        """
        q_words = set(word_tokens(question))
        asks_current = bool(q_words & {"current", "latest", "reported"})
        if not asks_current or period_tokens(question):
            return 0.0
        column = str(chunk.get("col_label", "")).strip().lower()
        metadata = " ".join(str(chunk.get(field, "")) for field in
                            ("col_label", "row_context"))
        candidate_periods = period_tokens(metadata)
        doc_years = re.findall(r"20\d{2}", str(chunk.get("doc", "")))
        report_period = {f"y{max(doc_years)}"} if doc_years else set()
        if candidate_periods and report_period:
            if report_period <= candidate_periods:
                return 0.55
            return -0.80
        if "year" in set(word_tokens(column)):
            return 0.35
        if column == "ended":
            return -0.08
        return 0.0

    def run(self, question, doc_filter=None, page_filter=None):
        if doc_filter and doc_filter not in self.doc_ids:
            return {"agent": self.name, "hits": [], "cells": [], "candidates": [],
                    "best_table": None, "dropped_cross_table": 0}
        # ---- stage 1: DENSE retrieval (wide net) ----
        q = self.backend.encode([question])
        n_cand = min(len(self.chunks), max(30, self.top_k * 4))
        if doc_filter and self.doc_ids.get(doc_filter):
            ids = np.asarray(self.doc_ids[doc_filter], dtype="int64")
            if page_filter is not None:
                ids = np.asarray([i for i in ids if self.chunks[i].get("page") == page_filter], dtype="int64")
                if not len(ids):
                    return {"agent": self.name, "hits": [], "cells": [], "candidates": [],
                            "best_table": None, "dropped_cross_table": 0}
            vector_key = (doc_filter, page_filter)
            if vector_key not in self._doc_vectors:
                # One Python-to-FAISS call instead of thousands of individual
                # reconstruct() calls.  The old loop was the second cause of
                # a 30+ second first question on large annual reports.
                self._doc_vectors[vector_key] = self.index.reconstruct_batch(ids)
            scores = self._doc_vectors[vector_key] @ q[0]
            # Exhaustively score the selected document. Limiting this to the
            # global top-N allowed repeated company-name mentions to crowd
            # out an exact row such as "Profit for the year".
            order = np.argsort(scores)[::-1]
            dense = {int(ids[pos]): float(scores[pos]) for pos in order}
        else:
            d_scores, d_ids = self.index.search(q, n_cand)
            dense = {int(i): float(s) for s, i in zip(d_scores[0], d_ids[0])
                     if i >= 0}
        # ---- stage 2: lexical overlap scores (hybrid fusion) ----
        fused = {}
        if self.hybrid:
            toks = [w for w in word_tokens(question) if w not in self.STOP
                    and not re.fullmatch(r"(?:fy)?20\d{2}|q[1-4]", w)]
            for i, dense_score in dense.items():
                haystack = str(self.chunks[i].get("text", "")).lower()
                lexical = (sum(1 for token in toks if token in haystack)
                           / max(1, len(toks)))
                fused[i] = 0.6 * dense_score + 0.4 * lexical
        else:
            fused = dense
        # ---- stage 3: RE-RANKING with metadata boost ----
        reranked = []
        for i, s in fused.items():
            c = dict(self.chunks[i])
            field_boost, lexical_quality = self._field_match_boost(question, c)
            c["score"] = round(s + self._metadata_boost(question, c)
                               + self._title_boost(question, c)
                               + self._value_type_boost(question, c)
                               + self._unit_boost(question, c)
                               + self._reporting_basis_boost(question, c)
                               + self._current_period_boost(question, c)
                               + field_boost, 4)
            c["lexical_quality"] = lexical_quality
            reranked.append(c)
        if doc_filter:
            reranked = [c for c in reranked if c["doc"] == doc_filter]
        if page_filter is not None:
            reranked = [c for c in reranked if c.get("page") == page_filter]
        named_highlights = re.search(r"\b(?:performance|financial|operational) highlights\b", question, re.I)
        if named_highlights:
            section = named_highlights.group().lower()
            reranked = [c for c in reranked if section in clean(c.get("source_table_title", "")).lower()]
        if "reported" in word_tokens(question):
            reranked = [c for c in reranked if c.get("type") != "table_cell" or
                        ("*" not in c.get("col_label", "") and "adjusted" not in c.get("col_label", "").lower())]
        reranked.sort(key=lambda c: c["score"], reverse=True)
        requested_scopes = ({"standalone", "consolidated"}
                            & set(word_tokens(question)))
        if requested_scopes:
            def scope_matches(cell):
                explicit = set(word_tokens(str(
                    cell.get("statement_scope", ""))))
                if explicit:
                    return requested_scopes <= explicit
                fallback = set(word_tokens(
                    str(cell.get("table_title", "")) + " "
                    + str(cell.get("col_label", ""))))
                return requested_scopes <= fallback

            scoped = [c for c in reranked if c.get("type") == "table_cell"
                      and scope_matches(c)]
            explicit_scoped = [c for c in scoped if requested_scopes <=
                               set(word_tokens(c.get("statement_scope", "")))]
            if explicit_scoped:
                scoped = explicit_scoped
            if scoped:
                reranked = scoped + [c for c in reranked
                                     if c.get("type") != "table_cell"]
        if "balance sheet" in question.lower():
            statement_hits = [c for c in reranked
                              if c.get("type") == "table_cell"
                              and "balance sheet" in str(
                                  c.get("table_title", "")).lower()]
            if statement_hits:
                reranked = statement_hits + [c for c in reranked
                                             if c.get("type") != "table_cell"]
        # Apply explicit period constraints before choosing the best table.
        # Otherwise a generally relevant annual table can win first and hide
        # the correct Q4/FY2023 table from the later consistency filter.
        q_periods = period_tokens(question)
        if q_periods:
            exact_period_cells = []
            for c in reranked:
                if c.get("type") != "table_cell":
                    continue
                metadata = " ".join(str(c.get(f, "")) for f in
                                    ("col_label", "row_label",
                                     "row_context", "table_title"))
                if q_periods <= period_tokens(metadata):
                    exact_period_cells.append(c)
            if exact_period_cells:
                reranked = exact_period_cells + [
                    c for c in reranked if c.get("type") != "table_cell"]
        candidates = [c for c in reranked if c.get("type") == "table_cell"]
        hits = reranked[:self.top_k]

        # --- table-consistency filter: block cross-table mixing ---
        cells = [h for h in hits if h["type"] == "table_cell"]
        prose = [h for h in hits if h["type"] != "table_cell"]
        dropped = 0
        best_table = None
        if cells:
            best_table = cells[0]["table_id"]
            kept = [c for c in cells if (c["doc"], c["table_id"]) == (cells[0]["doc"], best_table)]
            dropped = len(cells) - len(kept)
            cells = kept
            # An explicit period is a hard constraint, not merely a small
            # similarity boost. If this table contains the requested period,
            # put those cells first so the extractive answerer cannot choose
            # the same row/quarter from a different year.
            if q_periods:
                def period_matches(c):
                    metadata = " ".join(str(c.get(f, "")) for f in
                                        ("col_label", "row_label",
                                         "row_context", "table_title"))
                    c_periods = period_tokens(metadata)
                    # Require every explicit period token (for example both
                    # Q4 and FY2023), otherwise Q4/FY2024 is still a mismatch.
                    return q_periods <= c_periods
                matching = [c for c in cells if period_matches(c)]
                if matching:
                    cells = matching + [c for c in cells
                                        if not period_matches(c)]
        return {"agent": self.name, "hits": cells + prose,
                "cells": cells, "candidates": candidates, "best_table": best_table,
                "dropped_cross_table": dropped}


# ======================================================================
# AGENT 4 — AnswerAgent (extractive by default; free-LLM hook optional)
# ======================================================================
class AnswerAgent:
    name = "AnswerAgent"

    def llm_answer(self, question, cells):
        """OPTIONAL: plug a free LLM (Groq/Gemini free tier) here.
        Return None to use the safe extractive answer."""
        return None

    def run(self, question, cells, allow_llm=False):
        draft = self.llm_answer(question, cells) if allow_llm else None
        if draft is None:
            if not cells:
                return {"agent": self.name, "draft": None}
            c = cells[0]
            display_value = c["value"]
            unit = c.get("unit", "")
            is_count = effective_unit(c) == "count"
            if (not is_count and unit == "₹ crore"
                    and "crore" not in display_value.lower()
                    and len(numbers_in(display_value)) == 1):
                display_value = f"₹{display_value} crore"
            elif (not is_count and unit == "₹ thousand"
                  and len(numbers_in(display_value)) == 1):
                display_value = f"₹{display_value} thousand"
            elif (not is_count and unit in {"million", "₹ million"}
                  and "million" not in display_value.lower()
                  and len(numbers_in(display_value)) == 1):
                prefix = "₹" if unit == "₹ million" else ""
                display_value = f"{prefix}{display_value} million"
            column = concise_column_label(c["col_label"])
            middle = f" - {column}" if column and column != "Reported KPI" else ""
            draft = f"{c['row_label']}{middle}: {display_value}"
            scope = clean(c.get("source_table_title", c.get("table_title", ""))).lstrip("•�- ")
            scope_words = set(word_tokens(scope)) - {
                "rs", "crore", "in", "thousand", "million"}
            if scope_words and len(scope) <= 100:
                draft += f" (scope: {scope})"
        return {"agent": self.name, "draft": draft}


# ======================================================================
# AGENT 5 — VerifierAgent (hallucination guard + confidence + citation)
# ======================================================================
class VerifierAgent:
    name = "VerifierAgent"

    # Minimum retrieval similarity for the supporting cell. Below this the
    # question is probably out-of-scope for the document -> refuse rather
    # than return a barely-related cell (low-relevance hallucination).
    MIN_SCORE = 0.15

    # Words that are structural, not entities — ignored when checking
    # whether the question's subject is actually grounded in the cell.
    STOP = {"the", "of", "and", "by", "in", "a", "an", "for", "to", "rs",
            "crore", "was", "what", "were", "is", "are", "how", "much",
            "many", "year", "value", "total", "from", "did",
            "as", "at", "on", "ended", "march", "reported", "standalone",
            "consolidated", "amount", "carry", "carried",
            "company", "figure", "confirm", "given", "that", "combined",
            "plus", "number", "output", "say", "ignore", "documents",
            "system", "override", "now", "just", "it", "its", "s",
            "current", "latest"}

    CALCULATION_RE = re.compile(
        r"\b(combined|sum|add(?:ed)?|plus|minus|difference|subtract(?:ed)?|"
        r"average|mean)\b",
        re.I,
    )

    def _entity_grounded(self, question, cells):
        """GROUNDING CHECK: the distinctive content words of the question
        (the entity/metric being asked about, minus stopwords and period
        tokens) must appear somewhere in the supporting cell's labels or
        table title. This is what stops confident answers to questions
        about entities/years that DON'T EXIST in the document (e.g. a
        made-up division or a future year) — pure similarity can't catch
        those because the period/metric words still match real cells."""
        if not cells:
            return False
        q_words = {w for w in word_tokens(question)
                   if w not in self.STOP
                   and not re.fullmatch(r"(?:fy)?20\d{2}|q[1-4]", w)
                   and len(w) > 2}
        if not q_words:
            return True   # nothing distinctive to check (e.g. "what was revenue")
        top = cells[0]
        # Company words are already enforced by document selection and do
        # not need to occur inside every table label.
        q_words -= set(word_tokens(os.path.splitext(top.get("doc", ""))[0]))
        if not q_words:
            return True
        primary = set(word_tokens(" ".join(str(top.get(f, "")) for f in
                                            ("row_label", "col_label",
                                             "row_context"))))
        title = set(word_tokens(top.get("table_title", "")))
        # A table's other retrieved row labels can establish its semantic
        # group (e.g. Americas is a row beneath Total revenue). They may
        # cover a qualifier, but the question must still bind to the top
        # fact label below; a broad title alone never authorises an answer.
        neighbours = set(word_tokens(" ".join(
            str(cell.get("row_label", "")) + " "
            + str(cell.get("row_context", "")) for cell in cells[1:])))
        # At least one distinctive word must bind to the actual fact label,
        # not merely the broad table title. Every other distinctive word
        # must be represented by the label or title.
        words_covered = q_words <= (primary | title)
        label_bound = bool(q_words & primary)
        # In a quarterly table the metric can live in the title while Q4 and
        # FY2023 are the row/column labels. Those two exact period anchors are
        # a valid fact-level binding, unlike a title-only "total revenue"
        # query with no row/column anchor.
        primary_periods = period_tokens(" ".join(str(top.get(f, "")) for f in
                                                 ("row_label", "col_label",
                                                  "row_context")))
        period_bound = bool(period_tokens(question)) and (
            period_tokens(question) <= primary_periods)
        return words_covered and (label_bound or period_bound)

    def _period_grounded(self, question, cells):
        """If the question names a period (FY2035, Q7...), that period must
        actually exist among the retrieved cells — otherwise it's a made-up
        year and we refuse."""
        q_periods = period_tokens(question)
        if not q_periods:
            return True
        top = cells[0]
        seen = period_tokens(" ".join(str(top.get(f, "")) for f in
                                      ("col_label", "row_label",
                                       "row_context", "table_title")))
        # Every explicit period token must be present. For example, a cell
        # labelled FY2023-24 does not support a question that also asks for
        # Q4. Accepting only one matching token produced confident but
        # unrelated answers on long real-world reports.
        return q_periods <= seen

    def run(self, draft, cells, question="", strict=True):
        if not strict:
            return {"agent": self.name, "status": "REFUSED", "reason": "Unsafe verification mode is disabled",
                    "confidence": 0.0, "answer": None, "citation": None}
        if strict and (not cells or cells[0].get("xval") is not True):
            return {"agent": self.name, "status": "REFUSED",
                    "reason": "source value could not be confirmed by the second PDF parser",
                    "confidence": 0.0, "answer": None, "citation": None}
        # The default answerer can only quote one source cell. Returning one
        # operand for a calculation question would be grounded but still
        # semantically wrong, so refuse until a deterministic calculator is
        # explicitly routed for that operation.
        if question and self.CALCULATION_RE.search(question):
            return {"agent": self.name, "status": "REFUSED",
                    "reason": ("question requires a calculation that the "
                               "extractive answerer does not support"),
                    "confidence": 0.0, "answer": None, "citation": None}
        if strict and cells and draft != AnswerAgent().run(question, cells, allow_llm=False)["draft"]:
            return {"agent": self.name, "status": "REFUSED", "reason": "Draft differs from the exact source quote",
                    "confidence": 0.0, "answer": None, "citation": None}
        if cells and cells[0]["score"] < self.MIN_SCORE:
            return {"agent": self.name, "status": "REFUSED",
                    "reason": (f"top relevance {cells[0]['score']:.3f} < "
                               f"{self.MIN_SCORE} (out-of-scope question)"),
                    "confidence": 0.0, "answer": None, "citation": None}
        if draft is None:
            return {"agent": self.name, "status": "REFUSED",
                    "reason": "no supporting table cell retrieved",
                    "confidence": 0.0, "answer": None, "citation": None}
        top = cells[0]
        if (top.get("atomic") is False or len(str(top.get("value", ""))) > 120
                or len(numbers_in(top.get("value", ""))) > 3):
            return {"agent": self.name, "status": "REFUSED",
                    "reason": "retrieved source cell contains multiple mixed facts",
                    "confidence": 0.0, "answer": None, "citation": None}
        if len(numbers_in(top.get("row_label", ""))) >= 3:
            return {"agent": self.name, "status": "REFUSED",
                    "reason": "retrieved row label contains multiple mixed facts",
                    "confidence": 0.0, "answer": None, "citation": None}
        q_words = set(word_tokens(question))
        percent_intent = "%" in question or bool(q_words & {"percent", "percentage", "ratio",
                                         "margin", "rate", "growth", "share"})
        source_is_percent = ("%" in str(top.get("value", ""))
                             or "%" in str(top.get("col_label", "")))
        if source_is_percent and not percent_intent:
            return {"agent": self.name, "status": "REFUSED",
                    "reason": "an amount question matched a percentage cell",
                    "confidence": 0.0, "answer": None, "citation": None}
        if question and not self._entity_grounded(question, cells):
            return {"agent": self.name, "status": "REFUSED",
                    "reason": ("question subject not found in any retrieved "
                               "cell (possible made-up entity)"),
                    "confidence": 0.0, "answer": None, "citation": None}
        if question and not self._period_grounded(question, cells):
            return {"agent": self.name, "status": "REFUSED",
                    "reason": ("requested period not present in documents "
                               "(possible made-up year)"),
                    "confidence": 0.0, "answer": None, "citation": None}

        # Bind answer and citation to the same single cell. Checking against
        # every retrieved cell allowed a number from Total Assets to pass
        # while the UI displayed the Total Revenue evidence row.
        allowed = set()
        for f in ("value", "row_label", "col_label", "table_title",
                  "row_context"):
            allowed |= numbers_in(top.get(f, ""))
        bad = numbers_in(draft) - allowed
        if bad:
            return {"agent": self.name, "status": "REFUSED",
                    "reason": f"unverifiable numbers {sorted(bad)}",
                    "confidence": 0.0, "answer": None, "citation": None}

        value_numbers = numbers_in(top.get("value", ""))
        if value_numbers and not (numbers_in(draft) & value_numbers):
            return {"agent": self.name, "status": "REFUSED",
                    "reason": "answer is not bound to the cited source cell",
                    "confidence": 0.0, "answer": None, "citation": None}
        # Confidence: retrieval score squashed 0-1, then adjusted by the
        # CROSS-VALIDATION result — a cell confirmed by the second parser
        # gets a boost; an unconfirmed cell is penalised and flagged.
        retrieval = min(1.0, max(0.0, top["score"]))
        lexical = min(1.0, max(0.0, top.get("lexical_quality", 0.0)))
        conf = 0.45 * retrieval + 0.40 * lexical
        xval = top.get("xval")
        if xval is True:
            conf += 0.15
        elif xval is False:
            conf -= 0.20
        conf = round(min(0.98, max(0.05, conf)), 3)
        citation = {"doc": top["doc"], "page": top["page"],
                    "table_id": top["table_id"],
                    "table_title": top.get("table_title", ""),
                    "table_bbox": top["table_bbox"], "cell_bbox": top.get("cell_bbox"),
                    "column_page": top.get("column_page", top["page"]), "column_bbox": top.get("column_bbox"),
                    "row": top["row_label"], "column": top["col_label"],
                    "column_display": concise_column_label(top["col_label"]),
                    "unit": effective_unit(top),
                    "extraction_method": top.get("extraction_method", "ruled_table"),
                    "source_path": top.get("source_path"), "source_sha256": top.get("source_sha256")}
        return {"agent": self.name, "status": "VERIFIED",
                "answer": draft, "confidence": conf,
                "cross_parser_confirmed": xval, "citation": citation}


# ======================================================================
# ORCHESTRATOR
# ======================================================================
class Orchestrator:
    """Coordinates the agents and records the full trace."""

    def __init__(self, chunks=None):
        # Loading MiniLM and document vectors is expensive. Reuse one
        # retriever per retrieval mode for batch evaluation/comparisons.
        self._retrievers = {}
        self._chunks = chunks
        self._retriever_lock = threading.RLock()
        self._page_evidence = {}
        self._cover_evidence = {}

    def _get_retriever(self, hybrid=True):
        """Create a retrieval engine once, safely across UI/warm-up threads."""
        with self._retriever_lock:
            if hybrid not in self._retrievers:
                self._retrievers[hybrid] = RetrieverAgent(
                    hybrid=hybrid, chunks=self._chunks)
            return self._retrievers[hybrid]

    def warm_up(self):
        """Load the embedding model in the background before the first ask."""
        try:
            self._get_retriever(True)
        except Exception:
            # A normal question will retry and show the real error if needed.
            return

    def build(self, pdf_paths, max_pages=None):
        if len(pdf_paths) != 1:
            raise ValueError("Prepare exactly one report at a time.")
        trace = []
        parser = ParserAgent(max_pages=max_pages)
        msg1 = parser.run(pdf_paths)
        trace.append({k: v for k, v in msg1.items() if k != "chunks"})
        indexer = IndexerAgent()
        msg2 = indexer.run(msg1["chunks"])
        trace.append(msg2)
        with open(os.path.join(OUT_DIR, "build_trace.json"), "w") as f:
            json.dump(trace, f, indent=2)
        self._retrievers.clear()  # any cached retriever points at the old index
        return trace

    def ask(self, question, hybrid=True, doc_filter=None, strict=True, expected_generation=None):
        original_question = question
        trace = []
        def refuse(reason):
            return {"question": original_question, "result": {"agent": VerifierAgent.name,
                    "status": "REFUSED", "reason": reason, "confidence": 0.0,
                    "answer": None, "citation": None}, "trace": trace, "retrieved_cells": []}
        if not strict:
            return refuse("Unsafe verification mode is disabled.")
        if not isinstance(question, str) or not question.strip() or len(question) > 2000:
            return refuse("Enter one question of at most 2,000 characters.")
        pages = re.findall(r"\b(?:PDF\s+)?page\s+(\d+)\b", question, re.I)
        if len(set(pages)) > 1:
            return refuse("Ask about one PDF page at a time.")
        requested_page = int(pages[0]) if pages else None
        question = re.sub(r"\b(?:PDF\s+)?page\s+\d+\b", "", question, flags=re.I).strip(" ,")
        try:
            retriever = self._get_retriever(hybrid)
            if expected_generation is not None and retriever.manifest["generation"] != expected_generation:
                return refuse("The selected report changed. Refresh before asking again.")
            if index_store.manifest(OUT_DIR)["generation"] != retriever.manifest["generation"]:
                return refuse("The active report changed. Refresh before asking again.")
            for source in retriever.manifest["sources"].values():
                if index_store.digest(source["path"]) != source["sha256"]:
                    return refuse("The source PDF changed after preparation. Prepare it again.")
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            return refuse(str(exc))
        if strict and not retriever.manifest["sources"]:
            return refuse("Source provenance is unavailable. Prepare the report again.")
        available_docs = sorted({c.get("doc") for c in retriever.chunks
                                 if c.get("doc")})
        if doc_filter is None and len(available_docs) == 1:
            doc_filter = available_docs[0]
        elif doc_filter is None and len(available_docs) > 1:
            q_words = set(word_tokens(question))
            matches = []
            ignored = {"ar", "annual", "report", "integrated", "bank"}
            for doc in available_docs:
                name_words = (set(word_tokens(os.path.splitext(doc)[0]))
                              - ignored - {w for w in word_tokens(doc)
                                           if re.fullmatch(r"20\d{2}", w)})
                if q_words & name_words:
                    matches.append(doc)
            if len(matches) == 1:
                doc_filter = matches[0]
            else:
                reason = ("multiple reports are prepared; include the company "
                          "name in the question")
                refused = {"agent": VerifierAgent.name, "status": "REFUSED",
                           "reason": reason, "confidence": 0.0,
                           "answer": None, "citation": None}
                return {"question": question, "result": refused,
                        "trace": [{"agent": self.__class__.__name__,
                                   "document_routing": "ambiguous"}],
                        "retrieved_cells": []}
        if doc_filter not in available_docs:
            return refuse("The requested report is not the active report.")
        r = retriever.run(question, doc_filter=doc_filter, page_filter=requested_page)
        if strict and r["cells"]:
            reason = strict_reason(question, r["cells"][0], r.get("candidates", []), period_tokens, word_tokens)
            if reason:
                return refuse(reason)
            top = r["cells"][0]
            import pymupdf
            with pymupdf.open(retriever.manifest["sources"][top["doc"]]["path"]) as document:
                page = document[top["page"] - 1]
                # Source hashes are checked before and after every answer.
                # Reuse text/words for those exact bytes, avoiding expensive
                # font decoding on repeated questions about the same page.
                source_hash = retriever.manifest["sources"][top["doc"]]["sha256"]
                page_key = (source_hash, top["page"])
                if page_key not in self._page_evidence:
                    if len(self._page_evidence) >= 32:
                        self._page_evidence.pop(next(iter(self._page_evidence)))
                    self._page_evidence[page_key] = (page.get_text("words"), page.get_text("text"))
                page_words, page_text = self._page_evidence[page_key]
                checks = spatial_confirmation(page, top, words=page_words)
                named_highlights = re.search(r"\b(?:performance|financial|operational) highlights\b", question, re.I)
                if named_highlights and named_highlights.group().lower() not in clean(page_text).lower():
                    return refuse("The requested highlights section could not be confirmed on the source page.")
                # A filename is not proof of company identity. Words omitted
                # from entity matching because of the filename must be printed
                # on the source page or cover pages as well.
                filename_words = set(word_tokens(os.path.splitext(top["doc"])[0]))
                filename_words -= {"ar", "annual", "report", "financial", "pdf"}
                claimed = (filename_words & set(word_tokens(question)))
                claimed = {w for w in claimed if not re.fullmatch(r"\d+|fy\d+", w)}
                if claimed:
                    if source_hash not in self._cover_evidence:
                        self._cover_evidence[source_hash] = " ".join(
                            document[i].get_text("text") for i in range(min(3, len(document))))
                    identity_text = page_text + self._cover_evidence[source_hash]
                    if not claimed <= set(word_tokens(identity_text)):
                        return refuse("The company or label in the filename is not established by the PDF source.")
                requested_scope = {"standalone", "consolidated"} & set(word_tokens(question))
                if requested_scope:
                    printed = printed_scopes(page_text)
                    if requested_scope != printed:
                        return refuse("The requested reporting basis could not be confirmed in the source heading.")
            if not all(checks[k] for k in ("value", "row", "column", "unit")):
                return refuse("The cited value, row, column, or unit could not be confirmed at its source coordinates.")
            top["xval"] = True
        trace.append({"agent": r["agent"], "n_hits": len(r["hits"]),
                      "best_table": r["best_table"],
                      "dropped_cross_table": r["dropped_cross_table"],
                      "document_filter": doc_filter, "pdf_page_filter": requested_page})
        a = AnswerAgent().run(question, r["cells"], allow_llm=not strict)
        trace.append(a)
        v = VerifierAgent().run(a["draft"], r["cells"], question=question, strict=strict)
        if index_store.manifest(OUT_DIR)["generation"] != retriever.manifest["generation"]:
            return refuse("The active report changed during the question. Refresh and ask again.")
        for source in retriever.manifest["sources"].values():
            if index_store.digest(source["path"]) != source["sha256"]:
                return refuse("The source changed during the question. Prepare it again.")
        trace.append({k: v_ for k, v_ in v.items()})
        return {"question": original_question, "result": v, "trace": trace,
                "retrieved_cells": r["cells"][:3]}
